#!/usr/bin/env python3
"""Extract candidate-position hidden states from the frozen BF16 35B backbone.

Load path is the same one proven by build/motivation_v2/bf16_load_probe.py:
  Qwen3_5MoeForConditionalGeneration.from_pretrained(native-bf16, bf16,
  device_map="auto", max_memory={0:17GiB,1:17GiB,cpu:96GiB}), USE_HUB_KERNELS=NO.

The backbone is NEVER trained here: this script only runs forward passes and caches
  * h_decide        : hidden state at the final prompt position            [d]
  * h_opts_prompt   : hidden state at each candidate phrase's last token   [K,d] (text only)
  * h_opts_embed    : mean-pooled input embedding of each candidate phrase [K,d]
  * label_probs_*   : choice-token readout (space/bare A-D label ids) at the last position

Time box: --time-budget-s (default 2100 = 35 min). When the next forward would overrun,
the run stops and writes a partial cache plus a stage report; it never fabricates samples.
"""
import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
os.environ.setdefault("USE_HUB_KERNELS", "NO")  # fla kernel needs triton (no Windows/py3.14 wheel)

import numpy as np  # noqa: E402
import torch  # noqa: E402
from transformers import (AutoImageProcessor, AutoTokenizer,  # noqa: E402
                          Qwen3_5MoeForConditionalGeneration)

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "data/models/motivation_v2"
SHARDS = MODELS / "native-bf16"
TOKENIZER_DIR = ROOT / "data/models/tokenizer_qwen36"
PROCESSOR_DIR = MODELS / "visual-processor"
DATASET = ROOT / "data/reports/motivation_v2/pointer_dataset.json"
CACHE_DIR = ROOT / "build/motivation_v2/pointer_cache"
NPZ = CACHE_DIR / "hidden_states.npz"
REPORT = ROOT / "data/reports/motivation_v2/pointer_extract_report.json"

MAX_MEMORY = {0: "17GiB", 1: "17GiB", "cpu": "96GiB"}
LABEL_IDS = {"space": [357, 417, 351, 414], "bare": [32, 33, 34, 35]}
VISION_START, VISION_END, IMAGE_PAD = 248053, 248054, 248056
TYPE_NAMES = ["choice", "noul", "score"]
T0 = time.perf_counter()


def log(level, msg):
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} (elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


def vram():
    out = []
    for i in range(torch.cuda.device_count()):
        p = torch.cuda.get_device_properties(i)
        out.append({"gpu": i, "name": p.name, "total_gib": round(p.total_memory / 2**30, 3),
                    "allocated_gib": round(torch.cuda.memory_allocated(i) / 2**30, 3),
                    "peak_allocated_gib": round(torch.cuda.max_memory_allocated(i) / 2**30, 3)})
    return out


def spans_to_token_indices(offsets, char_spans):
    """Last token whose char range is entirely inside each candidate char span."""
    idx = []
    for (cs, ce) in char_spans:
        hit = -1
        for t, (ts, te) in enumerate(offsets):
            if te <= cs:
                continue
            if ts >= ce:
                break
            if ts >= cs and te <= ce and te > ts:
                hit = t
        idx.append(hit)
    return idx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--time-budget-s", type=float, default=2100.0)
    ap.add_argument("--limit", type=int, default=0, help="0 = all usable samples")
    ap.add_argument("--modality", choices=["all", "text", "image"], default="all")
    args = ap.parse_args()

    data = json.loads(DATASET.read_text(encoding="utf-8"))
    samples = [s for s in data["samples"] if s["usable_for_training"]]
    if args.modality != "all":
        samples = [s for s in samples if s["modality"] == args.modality]
    # text first: cheapest and most numerous; images only if the budget still allows
    samples.sort(key=lambda s: (s["modality"] != "text", s["question_id"], s["sample_id"]))
    if args.limit:
        samples = samples[:args.limit]

    report = {
        "probe": "pointer_hidden_state_extraction",
        "generated_at_local": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "backbone": {"source_dir": str(SHARDS), "dtype": "bfloat16", "device_map": "auto",
                     "max_memory": {str(k): v for k, v in MAX_MEMORY.items()},
                     "use_hub_kernels": os.environ.get("USE_HUB_KERNELS"),
                     "frozen": True, "trainable_params": 0},
        "dataset": {"path": str(DATASET.relative_to(ROOT)), "total": len(data["samples"]),
                    "usable": data["usable_sample_count"],
                    "planned_for_this_run": len(samples),
                    "labeling_mode": data["labeling_mode"],
                    "generalization_claim": data["generalization_claim"]},
        "time_budget_s": args.time_budget_s,
        "stages": {},
        "timeline": [],
        "per_sample": [],
    }

    def flush():
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    def mark(tag, **kw):
        e = {"tag": tag, "t_plus_s": round(time.perf_counter() - T0, 3), **kw}
        report["timeline"].append(e)
        log("INFO", f"{tag} {json.dumps(kw, ensure_ascii=False)}")

    # ---------------------------------------------------------------- load
    mark("load_start")
    t_load = time.perf_counter()
    try:
        model = Qwen3_5MoeForConditionalGeneration.from_pretrained(
            SHARDS, dtype=torch.bfloat16, device_map="auto", max_memory=MAX_MEMORY,
            low_cpu_mem_usage=True, trust_remote_code=False)
        model.eval()
    except Exception as exc:
        report["stages"]["load"] = {"status": "error", "error": f"{type(exc).__name__}: {exc}",
                                    "traceback": traceback.format_exc()[-2500:]}
        report["verdict"] = {"status": "blocked", "reason": "backbone_load_failed"}
        flush()
        log("ERROR", "backbone load failed")
        return 2
    load_s = time.perf_counter() - t_load
    report["stages"]["load"] = {"status": "success", "load_seconds": round(load_s, 3),
                                "num_parameters": sum(p.numel() for p in model.parameters()),
                                "vram_after_load": vram()}
    mark("load_done", seconds=round(load_s, 3))

    tok = AutoTokenizer.from_pretrained(TOKENIZER_DIR, trust_remote_code=False)
    proc = AutoImageProcessor.from_pretrained(PROCESSOR_DIR, trust_remote_code=False)
    embed = model.get_input_embeddings()
    embed_dev = embed.weight.device
    D = int(model.config.text_config.hidden_size)
    K_max = max(s["K"] for s in samples)

    # ------------------------------------------------------------- forwards
    merge = int(getattr(proc, "merge_size", 2) or 2)
    plan = []
    for s in samples:
        kwargs = {}
        enc_text = s["prompt_text"]
        cand_tok = [-1] * s["K"]
        if s["modality"] == "image":
            from PIL import Image
            img = Image.open(ROOT / s["image"]["path"]).convert("RGB")
            pin = proc(images=[img], return_tensors="pt")
            grid = pin["image_grid_thw"]
            n_img_tok = int(torch.prod(grid).item()) // (merge ** 2)
            pad = "<|image_pad|>" * n_img_tok
            enc_text = s["prompt_text"].replace(
                "<|im_start|>user\n",
                f"<|im_start|>user\n<|vision_start|>{pad}<|vision_end|>\n", 1)
            kwargs = {"pixel_values": pin["pixel_values"],
                      "image_grid_thw": grid,
                      "mm_token_type_ids": None}  # filled after tokenisation
        enc = tok(enc_text, return_offsets_mapping=True, add_special_tokens=False)
        ids = enc["input_ids"]
        if s["modality"] == "text":
            cand_tok = spans_to_token_indices(enc["offset_mapping"], s["candidate_spans_char"])
        else:
            n_pad = sum(1 for t in ids if t == IMAGE_PAD)
            assert n_pad == n_img_tok, f"image pad token count {n_pad} != {n_img_tok}"
            # mm_token_type_ids: text=0, image=1 (see get_rope_index in the modelling code)
            kwargs["mm_token_type_ids"] = torch.tensor(
                [[1 if t == IMAGE_PAD else 0 for t in ids]], dtype=torch.long)
        plan.append((s, ids, cand_tok, kwargs))

    n = len(plan)
    h_decide = np.zeros((n, D), dtype=np.float32)
    h_opts_prompt = np.zeros((n, K_max, D), dtype=np.float32)
    h_opts_embed = np.zeros((n, K_max, D), dtype=np.float32)
    mask = np.zeros((n, K_max), dtype=bool)
    has_prompt = np.zeros(n, dtype=bool)
    label = np.zeros(n, dtype=np.int64)
    K_arr = np.zeros(n, dtype=np.int64)
    type_arr = np.zeros(n, dtype=np.int64)
    split_arr = np.array(["" for _ in range(n)], dtype=object)
    sid_arr = np.array(["" for _ in range(n)], dtype=object)
    qid_arr = np.array(["" for _ in range(n)], dtype=object)
    prov_arr = np.array(["" for _ in range(n)], dtype=object)
    lmode_arr = np.array(["" for _ in range(n)], dtype=object)
    sha_arr = np.array(["" for _ in range(n)], dtype=object)
    seq_len = np.zeros(n, dtype=np.int64)
    lp_space = np.full((n, 4), np.nan, dtype=np.float64)
    lp_bare = np.full((n, 4), np.nan, dtype=np.float64)
    lat = np.zeros(n, dtype=np.float32)
    ok = np.zeros(n, dtype=bool)

    done = 0
    failures = []
    truncated = False
    est_per_fwd = None
    mark("forward_start", samples=n)

    for i, (s, ids, cand_tok, kwargs) in enumerate(plan):
        elapsed = time.perf_counter() - T0
        need = est_per_fwd if est_per_fwd else 20.0
        if elapsed + need > args.time_budget_s:
            truncated = True
            mark("budget_stop", i=i, elapsed_s=round(elapsed, 1), est_next_s=round(need, 1))
            break
        try:
            input_ids = torch.tensor([ids], dtype=torch.long).to(embed_dev)
            if kwargs:
                kwargs = {k: (v.to(device=embed_dev, dtype=torch.bfloat16) if v.is_floating_point()
                              else v.to(embed_dev)) for k, v in kwargs.items() if v is not None}
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            t_f = time.perf_counter()
            with torch.no_grad():
                out = model(input_ids=input_ids, use_cache=False, output_hidden_states=True, **kwargs)
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            dt = time.perf_counter() - t_f
            lat[i] = dt
            est_per_fwd = max(dt, 5.0) if est_per_fwd is None else max(est_per_fwd, dt)

            hs_full = out.hidden_states[-1][0]
            T = hs_full.shape[0]
            h_decide[i] = hs_full[T - 1].float().cpu().numpy()

            if s["modality"] == "text":
                idxs = [t if t < T else T - 1 for t in cand_tok]
                for k, t in enumerate(idxs):
                    h_opts_prompt[i, k] = hs_full[t].float().cpu().numpy()
                has_prompt[i] = True

            for k in range(s["K"]):
                toks = tok(s["candidate_values"][k], add_special_tokens=False)["input_ids"]
                with torch.no_grad():
                    emb = embed(torch.tensor(toks, dtype=torch.long, device=embed_dev)).float().mean(0)
                h_opts_embed[i, k] = emb.cpu().numpy()
            mask[i, :s["K"]] = True

            logits = out.logits[0, -1].detach().float().cpu()
            for nm, tids, arr in (("space", LABEL_IDS["space"], lp_space), ("bare", LABEL_IDS["bare"], lp_bare)):
                sub = logits[torch.tensor(tids)].double()
                arr[i] = torch.softmax(sub, dim=-1).numpy()

            label[i] = s["label_index"]
            K_arr[i] = s["K"]
            type_arr[i] = TYPE_NAMES.index(s["type"])
            split_arr[i] = s["split"]
            sid_arr[i] = s["sample_id"]
            qid_arr[i] = s["question_id"]
            prov_arr[i] = s["provenance"]
            lmode_arr[i] = s["labeling_mode"]
            sha_arr[i] = s["prompt_sha256"]
            seq_len[i] = T
            ok[i] = True
            done += 1
            report["per_sample"].append({
                "sample_id": s["sample_id"], "question_id": s["question_id"], "type": s["type"],
                "modality": s["modality"], "K": s["K"], "label_index": s["label_index"],
                "seq_len": int(T), "forward_s": round(dt, 3),
                "candidate_token_positions": (cand_tok if s["modality"] == "text" else None),
                "argmax_choice_token_space": int(np.nanargmax(lp_space[i])),
                "argmax_choice_token_bare": int(np.nanargmax(lp_bare[i])),
            })
            if done % 5 == 0:
                mark("forward_progress", done=done, of=n, last=s["sample_id"],
                     last_forward_s=round(dt, 3))
        except Exception as exc:
            failures.append({"sample_id": s["sample_id"], "error": f"{type(exc).__name__}: {exc}",
                             "traceback": traceback.format_exc()[-1200:]})
            log("ERROR", f"forward failed {s['sample_id']}: {type(exc).__name__}: {exc}")
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    report["stages"]["forward"] = {
        "status": "success" if done else "failed",
        "requested": n, "extracted": int(done), "failed": len(failures),
        "truncated_by_budget": truncated,
        "elapsed_s": round(time.perf_counter() - T0, 1),
        "mean_forward_s": round(float(lat[ok].mean()), 3) if done else None,
        "max_forward_s": round(float(lat[ok].max()), 3) if done else None,
        "hidden_size": D, "hidden_layer": "last",
        "vram_after": vram(),
        "failures": failures[:10],
    }
    mark("forward_done", extracted=int(done), failed=len(failures), truncated=truncated)
    flush()

    if done == 0:
        report["verdict"] = {"status": "blocked", "reason": "no_forward_succeeded"}
        flush()
        return 3

    keep = np.where(ok)[0]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        NPZ,
        h_decide=h_decide[keep], h_opts_prompt=h_opts_prompt[keep],
        h_opts_embed=h_opts_embed[keep], mask=mask[keep], has_prompt_opts=has_prompt[keep],
        label=label[keep], K=K_arr[keep], type_idx=type_arr[keep],
        split=split_arr[keep].astype(str), sample_id=sid_arr[keep].astype(str),
        question_id=qid_arr[keep].astype(str), provenance=prov_arr[keep].astype(str),
        labeling_mode=lmode_arr[keep].astype(str), prompt_sha256=sha_arr[keep].astype(str),
        seq_len=seq_len[keep], label_probs_space=lp_space[keep], label_probs_bare=lp_bare[keep],
        latency_s=lat[keep], type_names=np.array(TYPE_NAMES),
        label_token_ids_space=np.array(LABEL_IDS["space"]), label_token_ids_bare=np.array(LABEL_IDS["bare"]),
        hidden_size=np.array(D),
    )
    report["cache"] = {"path": str(NPZ.relative_to(ROOT)), "rows": int(len(keep)),
                       "size_bytes": NPZ.stat().st_size}
    report["verdict"] = {
        "status": "ok" if not truncated and not failures else "partial",
        "extracted": int(done), "planned": n,
        "note": "backbone frozen; no gradient step ran in this stage",
    }
    mark("cache_written", rows=int(len(keep)), path=str(NPZ.relative_to(ROOT)))
    flush()
    log("INFO", f"npz={NPZ} rows={len(keep)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
