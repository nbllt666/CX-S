#!/usr/bin/env python3
"""Train the offline Pointer/Score heads on the frozen hidden states.

Nothing here touches the 35B backbone: inputs are the cached hidden states written by
pointer_extract_hidden.py. Three readout heads, one per T6 question type:

  choice head : JevAny-style pointer  z_k = <W_k h_opt_k, W_q h_decide> / sqrt(dp)   K=4
  noul   head : same pointer structure                                              K=2
  score  head : MLP d -> dp -> 5 logits (expectation E = sum k*p_k is computed at eval)

Split is inherited from the dataset (group split: question for text, scene family for
images) and re-asserted here, so no question/scene appears on both sides.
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
HEADS = CACHE / "heads.pt"
DATASET = ROOT / "data/reports/motivation_v2/pointer_dataset.json"
OUT_DIR = ROOT / "data/reports/motivation_v2"
SEED = 20261212
T0 = time.perf_counter()


def log(level, msg):
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} (elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


class PointerHead(torch.nn.Module):
    """JevAny PointerHead structure replica (q/k projections + inner product)."""

    def __init__(self, d, dp):
        super().__init__()
        self.q = torch.nn.Linear(d, dp)
        self.k = torch.nn.Linear(d, dp)
        self.scale = 1.0 / (dp ** 0.5)

    def forward(self, h_decide, h_opts):
        q = self.q(h_decide)                 # [B, dp]
        k = self.k(h_opts)                   # [B, K, dp]
        return (k * q.unsqueeze(1)).sum(-1) * self.scale


class ScoreHead(torch.nn.Module):
    """Ordinal readout: MLP over the decision vector, K=5 level logits."""

    def __init__(self, d, dp, k=5):
        super().__init__()
        self.net = torch.nn.Sequential(
            torch.nn.Linear(d, dp), torch.nn.GELU(), torch.nn.Dropout(0.1),
            torch.nn.Linear(dp, k))

    def forward(self, h_decide):
        return self.net(h_decide)


def nparams(m):
    return sum(p.numel() for p in m.parameters())


def build_tensor(npz, idx, opts_source):
    h = torch.tensor(npz["h_decide"][idx], dtype=torch.float32)
    opts = torch.tensor(npz["h_opts_prompt" if opts_source == "prompt" else "h_opts_embed"][idx],
                        dtype=torch.float32)
    mask = torch.tensor(npz["mask"][idx], dtype=torch.bool)
    y = torch.tensor(npz["label"][idx], dtype=torch.long)
    return h, opts, mask, y


def masked_ce(logits, y, mask=None):
    if mask is not None:
        logits = logits.masked_fill(~mask, torch.finfo(logits.dtype).min)
    return torch.nn.functional.cross_entropy(logits, y)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--opts-source", choices=["embed", "prompt"], default="embed")
    ap.add_argument("--dp", type=int, default=256)
    ap.add_argument("--epochs", type=int, default=300)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--wd", type=float, default=1e-2)
    ap.add_argument("--tag", default="main")
    args = ap.parse_args()

    torch.manual_seed(SEED)
    np.random.seed(SEED)
    npz = np.load(NPZ, allow_pickle=True)
    dset = json.loads(DATASET.read_text(encoding="utf-8"))
    group_of = {s["sample_id"]: s["group_key"] for s in dset["samples"]}

    names = [str(x) for x in npz["type_names"]]
    type_idx = npz["type_idx"]
    split = np.array([str(x) for x in npz["split"]])
    sids = np.array([str(x) for x in npz["sample_id"]])
    qids = np.array([str(x) for x in npz["question_id"]])

    if args.opts_source == "prompt":
        usable = npz["has_prompt_opts"].astype(bool)
    else:
        usable = np.ones(len(type_idx), dtype=bool)

    groups = {"train": set(), "holdout": set()}
    for i in np.where(usable)[0]:
        groups[split[i]].add(group_of.get(sids[i], qids[i]))
    overlap = groups["train"] & groups["holdout"]
    assert not overlap, f"leakage: group(s) on both sides: {sorted(overlap)[:5]}"

    result = {
        "artifact": "pointer_train_result",
        "tag": args.tag,
        "generated_at_local": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "inputs": {"npz": str(NPZ.relative_to(ROOT)), "rows_total": int(len(type_idx)),
                   "rows_used": int(usable.sum()), "opts_source": args.opts_source,
                   "hidden_size": int(npz["hidden_size"]), "backbone_trained": False},
        "split": {"mode": "group(question|scene) inherited from dataset",
                  "train_groups": len(groups["train"]), "holdout_groups": len(groups["holdout"]),
                  "overlap": sorted(overlap)},
        "hyperparams": {"dp": args.dp, "epochs": args.epochs, "lr": args.lr,
                        "weight_decay": args.wd, "seed": SEED, "optimizer": "AdamW"},
        "heads": {},
        "claim": {
            "generalization_claim": False,
            "statement": ("标签来自构造（cue 表 / T10a 合成场景参数），训练在冻结 BF16 主干导出的隐藏态上只发生一次；"
                          "下面任何准确率只描述这份合成数据，不代表真实提示词或真实照片上的泛化。"),
        },
    }

    state = {}
    for t, name in enumerate(names):
        tr = np.where(usable & (type_idx == t) & (split == "train"))[0]
        te = np.where(usable & (type_idx == t) & (split == "holdout"))[0]
        if len(tr) == 0:
            result["heads"][name] = {"status": "skipped", "reason": "no_train_rows"}
            continue
        K = int(npz["K"][tr].max())
        head = (PointerHead(int(npz["hidden_size"]), args.dp) if name != "score"
                else ScoreHead(int(npz["hidden_size"]), args.dp, k=K))
        opt = torch.optim.AdamW(head.parameters(), lr=args.lr, weight_decay=args.wd)

        h_tr, o_tr, m_tr, y_tr = build_tensor(npz, tr, args.opts_source)
        curve = []
        for ep in range(args.epochs):
            head.train()
            opt.zero_grad()
            logits = head(h_tr, o_tr) if name != "score" else head(h_tr)
            loss = masked_ce(logits, y_tr, m_tr if name != "score" else None)
            loss.backward()
            opt.step()
            if ep % 25 == 0 or ep == args.epochs - 1:
                curve.append({"epoch": ep, "train_loss": round(float(loss), 6)})

        head.eval()
        with torch.no_grad():
            entry = {
                "status": "trained",
                "K": K,
                "params": nparams(head),
                "param_bytes_fp32": nparams(head) * 4,
                "train_rows": int(len(tr)), "holdout_rows": int(len(te)),
                "train_loss_curve": curve,
                "train_loss_final": curve[-1]["train_loss"],
            }
            ltr = head(h_tr, o_tr) if name != "score" else head(h_tr)
            if name != "score":
                ltr = ltr.masked_fill(~m_tr, torch.finfo(ltr.dtype).min)
            ptr = ltr.argmax(-1)
            entry["train_accuracy"] = round(float((ptr == y_tr).float().mean()), 4)
            entry["train_chance_level"] = round(1.0 / K, 4)
            entry["train_label_histogram"] = np.bincount(y_tr.numpy(), minlength=K).tolist()

            if len(te):
                h_te, o_te, m_te, y_te = build_tensor(npz, te, args.opts_source)
                lte = head(h_te, o_te) if name != "score" else head(h_te)
                if name != "score":
                    lte = lte.masked_fill(~m_te, torch.finfo(lte.dtype).min)
                p = torch.softmax(lte, -1)
                pte = lte.argmax(-1)
                entry["holdout_accuracy"] = round(float((pte == y_te).float().mean()), 4)
                entry["holdout_nll"] = round(
                    float(torch.nn.functional.cross_entropy(lte, y_te)), 4)
                entry["holdout_label_histogram"] = np.bincount(y_te.numpy(), minlength=K).tolist()
                entry["holdout_pred_histogram"] = np.bincount(pte.numpy(), minlength=K).tolist()
                if name == "score":
                    ks = torch.arange(K, dtype=torch.float32)
                    e = (p * ks).sum(-1)
                    entry["holdout_expected_mae"] = round(float((e - y_te.float()).abs().mean()), 4)
        state[name] = head.state_dict()
        result["heads"][name] = entry
        log("INFO", f"{name}: params={entry['params']} train_acc={entry.get('train_accuracy')} "
                    f"holdout_acc={entry.get('holdout_accuracy')} (n={entry['holdout_rows']})")

    total = sum(v.get("params", 0) for v in result["heads"].values())
    result["total_params"] = total
    result["param_budget_note"] = ("单个 pointer 头 1.05M 与 T1 探针（JevAny PointerHead d=2048,dp=256）一致；"
                                   "三头合计见 total_params。")
    HEADS.parent.mkdir(parents=True, exist_ok=True)
    heads_path = HEADS if args.tag == "main" else HEADS.with_name(f"heads_{args.tag}.pt")
    torch.save({"state_dict": state, "meta": {"dp": args.dp, "opts_source": args.opts_source,
                                             "d": int(npz["hidden_size"]), "type_names": names}}, heads_path)
    result["weights"] = {"path": str(heads_path.relative_to(ROOT)),
                         "sha256_note": "torch.save state_dict, fp32"}
    out = OUT_DIR / f"pointer_train_result{'' if args.tag == 'main' else '_' + args.tag}.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"wrote {out} total_params={total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
