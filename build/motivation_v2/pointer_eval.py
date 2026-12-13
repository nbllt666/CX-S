#!/usr/bin/env python3
"""Evaluate the trained offline Pointer/Score heads on the grouped holdout.

Also prints a same-question contrast against the label-token readout captured from the
same forward passes. That readout is the BF16 *replica* of the online choice-token route
(space A-D ids [357,417,351,414] / bare [34..] see npz label_token_ids_*), not the Strata
GGUF engine. Differences are recorded only; nothing here claims which route is better.
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "build/motivation_v2/pointer_cache"
NPZ = CACHE / "hidden_states.npz"
DATASET = ROOT / "data/reports/motivation_v2/pointer_dataset.json"
OUT_DIR = ROOT / "data/reports/motivation_v2"
T0 = time.perf_counter()


def log(level, msg):
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} (elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


class PointerHead(torch.nn.Module):
    def __init__(self, d, dp):
        super().__init__()
        self.q = torch.nn.Linear(d, dp)
        self.k = torch.nn.Linear(d, dp)
        self.scale = 1.0 / (dp ** 0.5)

    def forward(self, h_decide, h_opts):
        q = self.q(h_decide)
        k = self.k(h_opts)
        return (k * q.unsqueeze(1)).sum(-1) * self.scale


class ScoreHead(torch.nn.Module):
    def __init__(self, d, dp, k=5):
        super().__init__()
        self.net = torch.nn.Sequential(
            torch.nn.Linear(d, dp), torch.nn.GELU(), torch.nn.Dropout(0.1),
            torch.nn.Linear(dp, k))

    def forward(self, h_decide):
        return self.net(h_decide)


def ece_binary(conf, correct, n_bins=10):
    """Equal-frequency ECE: sum_m |B_m|/n * |acc_m - conf_m|."""
    order = np.argsort(conf)
    conf, correct = conf[order], correct[order]
    n = len(conf)
    if n == 0:
        return None, []
    bins = np.array_split(np.arange(n), min(n_bins, n))
    rows, ece = [], 0.0
    for b in bins:
        if len(b) == 0:
            continue
        a = float(correct[b].mean())
        c = float(conf[b].mean())
        ece += len(b) / n * abs(a - c)
        rows.append({"n": int(len(b)), "conf_mean": round(c, 4), "acc": round(a, 4)})
    return round(ece, 6), rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="main")
    args = ap.parse_args()
    heads_path = CACHE / ("heads.pt" if args.tag == "main" else f"heads_{args.tag}.pt")

    npz = np.load(NPZ, allow_pickle=True)
    ckpt = torch.load(heads_path, weights_only=False)
    meta = ckpt["meta"]
    d, dp = int(meta["d"]), int(meta["dp"])
    opts_key = "h_opts_prompt" if meta["opts_source"] == "prompt" else "h_opts_embed"
    names = [str(x) for x in npz["type_names"]]
    dset = json.loads(DATASET.read_text(encoding="utf-8"))
    rec_of = {s["sample_id"]: s for s in dset["samples"]}

    out = {
        "artifact": "pointer_eval_result",
        "tag": args.tag,
        "generated_at_local": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "weights": str(heads_path.relative_to(ROOT)),
        "opts_source": meta["opts_source"],
        "holdout_definition": "group split inherited from dataset (holdout questions + holdout scenes)",
        "per_type": {},
        "per_question": [],
        "online_choice_token_contrast": {},
        "claim": {
            "generalization_claim": False,
            "accuracy_claimed": False,
            "statement": ("受限于合成构造标签（labeling_mode=rule / synthetic_constructed），以下指标不代表真实泛化；"
                          "ECE 只说明该合成留出集上的概率校准状态。"),
        },
    }

    all_conf, all_correct = [], []
    for t, name in enumerate(names):
        mask_rows = np.where((npz["type_idx"] == t) & (np.array([str(x) for x in npz["split"]]) == "holdout"))[0]
        if meta["opts_source"] == "prompt":
            # image rows have no exact candidate-position slice; evaluating them on zero
            # vectors would be meaningless, so they are excluded from this ablation
            mask_rows = mask_rows[npz["has_prompt_opts"][mask_rows].astype(bool)]
        if name not in ckpt["state_dict"]:
            out["per_type"][name] = {"status": "no_head"}
            continue
        K = int(npz["K"][mask_rows].max()) if len(mask_rows) else int(npz["K"].max())
        head = (PointerHead(d, dp) if name != "score" else ScoreHead(d, dp, k=K))
        head.load_state_dict(ckpt["state_dict"][name])
        head.eval()
        if len(mask_rows) == 0:
            out["per_type"][name] = {"status": "no_holdout_rows"}
            continue
        h = torch.tensor(npz["h_decide"][mask_rows], dtype=torch.float32)
        o = torch.tensor(npz[opts_key][mask_rows], dtype=torch.float32)
        m = torch.tensor(npz["mask"][mask_rows], dtype=torch.bool)
        y = torch.tensor(npz["label"][mask_rows], dtype=torch.long)
        with torch.no_grad():
            logits = head(h, o) if name != "score" else head(h)
        if name != "score":
            logits = logits.masked_fill(~m, torch.finfo(logits.dtype).min)
        p = torch.softmax(logits, -1).numpy()
        pred = p.argmax(-1)
        conf = p.max(-1)
        correct = (pred == y.numpy()).astype(float)
        ece, bins = ece_binary(conf, correct)
        all_conf.extend(conf.tolist())
        all_correct.extend(correct.tolist())
        entry = {
            "status": "evaluated",
            "K": K, "rows": int(len(mask_rows)),
            "accuracy": round(float(correct.mean()), 4),
            "chance_level": round(1.0 / K, 4),
            "mean_nll": round(float(torch.nn.functional.cross_entropy(logits, y)), 4),
            "mean_confidence": round(float(conf.mean()), 4),
            "ece_10bin_equal_frequency": ece,
            "ece_bins": bins,
        }
        if name == "score":
            ks = torch.arange(K, dtype=torch.float32).numpy()
            e = (p * ks).sum(-1)
            entry["expected_mae"] = round(float(np.abs(e - y.numpy()).mean()), 4)
            entry["expected"] = [round(float(x), 4) for x in e]
            entry["labels"] = y.numpy().tolist()
        out["per_type"][name] = entry

        for j, i in enumerate(mask_rows):
            sid = str(npz["sample_id"][i])
            rec = rec_of.get(sid, {})
            space = npz["label_probs_space"][i][:4]
            bare = npz["label_probs_bare"][i][:4]
            K_row = int(npz["K"][i])          # 4/2 for choice/noul, 5 for score
            pj = p[j][:K_row]
            has_online = (K_row <= 4)          # score (K=5) has no choice-token distribution
            online_pred = int(np.nanargmax(space[:K_row])) if has_online else None
            out["per_question"].append({
                "sample_id": sid,
                "question_id": str(npz["question_id"][i]),
                "type": name,
                "modality": str(rec.get("modality")),
                "provenance": str(npz["provenance"][i]),
                "labeling_mode": str(npz["labeling_mode"][i]),
                "K": K_row,
                "candidate_values": rec.get("candidate_values"),
                "label_index": int(y[j]),
                "label_phrase": rec.get("label_phrase"),
                "pointer_probs": [round(float(x), 6) for x in pj],
                "pointer_argmax": int(np.argmax(pj)),
                "pointer_argmax_phrase": (rec.get("candidate_values") or [None] * K_row)[int(np.argmax(pj))],
                "correct": bool(np.argmax(pj) == int(y[j])),
                "confidence": round(float(np.max(pj)), 6),
                "online_label_token_probs_space": [round(float(x), 6) for x in space],
                "online_label_token_probs_bare": [round(float(x), 6) for x in bare],
                "online_argmax_space": online_pred,
                "online_argmax_bare": (int(np.nanargmax(bare[:K_row])) if has_online else None),
                "argmax_agree_pointer_vs_online": (bool(online_pred == int(np.argmax(pj)))
                                                   if has_online else None),
                "delta_p_max_pointer_vs_online": (round(float(np.max(np.abs(pj - space[:K_row]))), 6)
                                                  if has_online else None),
                "online_correct_space": (bool(online_pred == int(y[j])) if has_online else None),
                "online_absent_reason": None if has_online else "online_score_unsupported",
                "held_out_group": rec.get("group_key"),
            })

    ece_all, bins_all = ece_binary(np.array(all_conf), np.array(all_correct))
    out["overall_holdout"] = {"rows": len(all_conf),
                              "accuracy": round(float(np.mean(all_correct)), 4) if all_correct else None,
                              "ece_10bin_equal_frequency": ece_all, "ece_bins": bins_all}

    # ---- contrast against the label-token (online-route replica) readout
    pq = [r for r in out["per_question"] if r["type"] in ("choice", "noul")]
    if pq:
        dp_max = [r["delta_p_max_pointer_vs_online"] for r in pq]
        agree = [r["argmax_agree_pointer_vs_online"] for r in pq]
        out["online_choice_token_contrast"] = {
            "online_reference": "label-token readout from the same BF16 forward (space A-D ids), "
                                "i.e. a replica of the online choice-token route, NOT the Strata GGUF engine",
            "samples": len(pq),
            "delta_p_max": {"min": round(float(np.min(dp_max)), 6),
                            "median": round(float(np.median(dp_max)), 6),
                            "max": round(float(np.max(dp_max)), 6)},
            "argmax_agreement_rate": round(float(np.mean(agree)), 4),
            "pointer_correct_rate": round(float(np.mean([r["correct"] for r in pq])), 4),
            "online_correct_rate": round(float(np.mean([r["online_correct_space"] for r in pq])), 4),
            "score_questions": "absent_reason=online_score_unsupported (在线 choice-token 无 E=Σk·p_k 路径)",
            "note": "只记录差异；两侧都对着同一份合成构造标签，正确率不是准确率结论，也不用于判定谁更准。",
        }
    else:
        out["online_choice_token_contrast"] = {"status": "no_choice_or_noul_holdout_rows"}

    out["per_question"].sort(key=lambda r: (r["type"], r["question_id"], r["sample_id"]))
    path = OUT_DIR / f"pointer_eval_result{'' if args.tag == 'main' else '_' + args.tag}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"wrote {path} rows={len(out['per_question'])} overall_ece={ece_all}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
