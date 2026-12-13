#!/usr/bin/env python3
"""T3: 单层残差提取（locally computed emotion directions, layer 20).

Method (spec `expand-emotion-directions-171` / Requirement: 单层残差提取):
  * one story -> residual stream of layer 20 (hidden_states[20]), token mean over
    positions >= token_start (default 50, i.e. skip the first 50 tokens);
  * per word: mean over its stories -> mu_word;
  * mu_global = unweighted mean of the per-word means (cross-emotion mean);
  * v_word = normalize(mu_word - mu_global).

Load path is the one proven by build/motivation_v2/bf16_load_probe.py:
  Qwen3_5MoeForConditionalGeneration.from_pretrained(native-bf16, bf16,
  device_map="auto", max_memory={0:18GiB,cpu:96GiB}), USE_HUB_KERNELS=NO,
  but with CUDA_VISIBLE_DEVICES pointed at GPU1 so the compute GPU is GPU1.

Outputs (default: this directory)
  directions.npz        directions (n_words x 2048 f32, unit rows) + mu_word + mu_global
                        + per-story train/hold-out residual vectors (for T4 validation)
  residual_stats.json   n_stories, token_start, residual_norm_typical, repeat cosine, ...

Read-only to sources / public / vendor. Never invents samples: short stories that
cannot reach token_start are skipped and counted, time-budget exhaustion is reported.

Examples
--------
  python extract_residuals.py --dry-run
  python extract_residuals.py --holdout-per-word 1            # smoke (24 stories)
  python extract_residuals.py --max-stories-per-word 8 --holdout-per-word 2
  python extract_residuals.py --words all --time-budget-s 2100   # pilot scale
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_STORIES = HERE / "stories"
DEFAULT_TOKENIZER = REPO_ROOT / "data" / "models" / "tokenizer_qwen36"
DEFAULT_SHARDS = REPO_ROOT / "data" / "models" / "motivation_v2" / "native-bf16"
DEFAULT_OUT = HERE
MODEL_REVISION = "Qwen3.6-35B-A3B-native-bf16"

T0 = time.perf_counter()


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} "
          f"(elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


def err(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} "
          f"(elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


# --------------------------------------------------------------------------- #
# catalog / stories
# --------------------------------------------------------------------------- #
def load_catalog(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {d["dir_id"]: d for d in data["directions"]}


def load_story_records(stories_dir: Path, words: list[str], max_per_word: int) -> dict:
    """word -> list[record], sorted by story_id, capped at max_per_word (0 = all)."""
    out = {}
    for word in words:
        path = stories_dir / f"{word}.jsonl"
        if not path.is_file():
            err(f"missing story file for '{word}': {path}")
            continue
        recs = []
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue  # tolerate a torn final line
                if rec.get("text"):
                    recs.append(rec)
        recs.sort(key=lambda r: r["story_id"])
        if max_per_word > 0:
            recs = recs[:max_per_word]
        out[word] = recs
    return out


def split_holdout(recs: list[dict], k: int) -> tuple[list[dict], list[dict]]:
    """Deterministic stratified split: every `step`-th story (by sorted order) is held out."""
    if k <= 0 or len(recs) < 2:
        return recs, []
    k = min(k, len(recs) - 1)  # keep at least one training story
    step = max(1, len(recs) // k)
    holdout = [r for i, r in enumerate(recs) if i % step == 0][:k]
    held = {r["story_id"] for r in holdout}
    train = [r for r in recs if r["story_id"] not in held]
    return train, holdout


# --------------------------------------------------------------------------- #
# residual extraction
# --------------------------------------------------------------------------- #
def build_loader(args):
    import torch
    from transformers import AutoTokenizer, Qwen3_5MoeForConditionalGeneration

    tok = AutoTokenizer.from_pretrained(str(args.tokenizer))
    max_memory = {0: args.gpu_max_memory, "cpu": args.cpu_max_memory}
    cfg = None
    model = None
    load_error = None
    t0 = time.perf_counter()
    try:
        from transformers import AutoConfig

        cfg = AutoConfig.from_pretrained(str(args.shards), trust_remote_code=False)
        model = Qwen3_5MoeForConditionalGeneration.from_pretrained(
            str(args.shards),
            dtype=torch.bfloat16,
            device_map="auto",
            max_memory=max_memory,
            low_cpu_mem_usage=True,
            trust_remote_code=False,
        )
        model.eval()
    except torch.cuda.OutOfMemoryError as exc:
        load_error = f"OOM: {exc}"
    except Exception as exc:  # pragma: no cover
        load_error = f"{type(exc).__name__}: {exc}"
        err(traceback.format_exc()[-2000:])
    load_seconds = time.perf_counter() - t0
    meta = {
        "load_seconds": round(load_seconds, 3),
        "load_error": load_error,
        "visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
        "max_memory": {str(k): v for k, v in max_memory.items()},
        "use_hub_kernels": os.environ.get("USE_HUB_KERNELS"),
        "num_hidden_layers": getattr(getattr(cfg, "text_config", None), "num_hidden_layers", None),
        "hidden_size": getattr(getattr(cfg, "text_config", None), "hidden_size", None),
        "vocab_size": getattr(getattr(cfg, "text_config", None), "vocab_size", None),
    }
    if model is not None:
        meta["num_parameters"] = int(sum(p.numel() for p in model.parameters()))
        meta["param_dtype"] = str(next(model.parameters()).dtype)
        if hasattr(model, "hf_device_map"):
            hm = model.hf_device_map
            meta["hf_device_map_entries"] = len(hm)
            meta["hf_device_map_devices"] = sorted({str(v) for v in hm.values()})
            meta["hf_device_map_layer20"] = hm.get("model.language_model.layers.20") or hm.get(
                "language_model.layers.20")
    return model, tok, meta


def story_residual(model, tok, text: str, layer_index: int, token_start: int, torch):
    """Return (vector f32 numpy, n_tokens, median token L2 norm) or None if too short."""
    import numpy as np

    ids = tok(text, add_special_tokens=False)["input_ids"]
    n_tok = len(ids)
    if n_tok <= token_start:
        return None, n_tok, None
    embed_dev = model.get_input_embeddings().weight.device
    input_ids = torch.tensor([ids], dtype=torch.long, device=embed_dev)
    with torch.no_grad():
        out = model(input_ids=input_ids, use_cache=False, output_hidden_states=True)
    h = out.hidden_states[layer_index][0]  # [T, D] on whatever device that layer lives
    h = h.float()
    if torch.cuda.is_available():
        h = h.cpu()
    seg = h[token_start:]
    vec = seg.mean(dim=0)
    token_norm_median = float(seg.norm(dim=-1).median())
    del out, h, seg, input_ids
    return vec.numpy().astype("float32"), n_tok, token_norm_median


def run_pass(model, tok, word_records: dict, layer_index: int, token_start: int,
             torch, deadline: float | None, existing: dict | None = None):
    """One full sweep over all stories. Returns word -> list of (rec, vec, n_tok, norm)."""
    results: dict[str, list] = {}
    skipped: dict[str, list] = {}
    budget_hit = False
    for word, recs in word_records.items():
        results[word] = []
        skipped[word] = []
        for rec in recs:
            if deadline is not None and time.perf_counter() > deadline:
                budget_hit = True
                log(f"time budget exhausted before {rec['story_id']}; stopping sweep")
                break
            if existing is not None and rec["story_id"] not in existing:
                continue  # repeat pass restricted to already-extracted stories
            vec, n_tok, tok_norm = story_residual(model, tok, rec["text"],
                                                  layer_index, token_start, torch)
            if vec is None:
                skipped[word].append({"story_id": rec["story_id"], "n_tokens": n_tok})
                log(f"skip {rec['story_id']}: {n_tok} tokens <= token_start {token_start}")
                continue
            results[word].append({"story_id": rec["story_id"], "vec": vec,
                                  "n_tokens": n_tok, "token_norm_median": tok_norm,
                                  "topic": rec.get("topic"), "topic_index": rec.get("topic_index")})
        if budget_hit:
            break
    return results, skipped, budget_hit


def build_directions(per_story: dict):
    """mu_word (train stories) -> mu_global -> unit directions. Returns arrays + meta."""
    import numpy as np

    words = [w for w, rows in per_story.items() if rows]
    mu_word = np.stack([np.mean([r["vec"] for r in per_story[w]], axis=0) for w in words])
    mu_global = mu_word.mean(axis=0)  # unweighted cross-emotion mean (per-word balanced)
    delta = mu_word - mu_global
    norms = np.linalg.norm(delta, axis=1, keepdims=True)
    bad = (norms[:, 0] == 0) | ~np.isfinite(norms[:, 0])
    directions = np.zeros_like(delta)
    directions[~bad] = delta[~bad] / norms[~bad]
    return words, mu_word, mu_global, directions, norms[:, 0], bad


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="T3 residual extraction (layer 20, from token 50)")
    ap.add_argument("--words", default="all", help="comma dir_ids, or 'all' (default)")
    ap.add_argument("--stories-dir", type=Path, default=DEFAULT_STORIES)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--tokenizer", type=Path, default=DEFAULT_TOKENIZER)
    ap.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--layer", type=int, default=20,
                    help="hidden_states index (0=embeddings); 20 = after the 20th block")
    ap.add_argument("--token-start", type=int, default=50)
    ap.add_argument("--max-stories-per-word", type=int, default=0, help="0 = all")
    ap.add_argument("--holdout-per-word", type=int, default=0, help="held-out stories per word")
    ap.add_argument("--repeat-check", choices=["full", "off"], default="full",
                    help="second full sweep -> per-word cosine (TR-3.2)")
    ap.add_argument("--gpu", type=int, default=1)
    ap.add_argument("--gpu-max-memory", default="18GiB")
    ap.add_argument("--cpu-max-memory", default="96GiB")
    ap.add_argument("--time-budget-s", type=float, default=2100.0)
    ap.add_argument("--dry-run", action="store_true", help="tokenize only, no model")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    os.environ.setdefault("USE_HUB_KERNELS", "NO")  # fla kernel needs triton (no win/py3.14 wheel)
    os.environ["CUDA_VISIBLE_DEVICES"] = str(args.gpu)  # hard-pin compute to GPU1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    npz_path = args.out_dir / "directions.npz"
    stats_path = args.out_dir / "residual_stats.json"
    command = "python " + " ".join(sys.argv)
    catalog = load_catalog(args.catalog)
    words = list(catalog.keys()) if args.words.strip() == "all" else [
        w.strip() for w in args.words.split(",") if w.strip()]
    unknown = [w for w in words if w not in catalog]
    if unknown:
        raise SystemExit(f"unknown dir_id(s): {unknown}")

    word_records = load_story_records(args.stories_dir, words, args.max_stories_per_word)
    if not word_records:
        raise SystemExit(f"no stories found under {args.stories_dir}")

    n_total = sum(len(v) for v in word_records.values())
    n_holdout_planned = sum(len(split_holdout(v, args.holdout_per_word)[1])
                            for v in word_records.values())
    log(f"words={len(word_records)} stories={n_total} holdout_planned={n_holdout_planned}")

    stats = {
        "task": "T3 单层残差提取",
        "script": str(Path(__file__).resolve()),
        "command": command,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model_revision": MODEL_REVISION,
        "model_path": str(args.shards),
        "layer": args.layer,
        "hidden_states_index": args.layer,
        "index_meaning": "hidden_states[0]=embeddings, hidden_states[20]=residual stream output "
                         "of the 20th decoder block (1-indexed)",
        "token_start": args.token_start,
        "token_start_meaning": f"positions 0..{args.token_start - 1} dropped, mean taken over "
                               f"positions >= {args.token_start}",
        "n_words": len(word_records),
        "n_stories_total": n_total,
        "n_stories_per_word": {w: len(v) for w, v in word_records.items()},
        "holdout_per_word_requested": args.holdout_per_word,
        "smoke": n_total < 120 or len(word_records) < 106,
        "blocked": False,
        "blocked_reason": None,
        "unblock_condition": None,
    }

    if args.dry_run:
        from transformers import AutoTokenizer

        tok = AutoTokenizer.from_pretrained(str(args.tokenizer))
        preview = {}
        for word, recs in word_records.items():
            lens = [len(tok(r["text"], add_special_tokens=False)["input_ids"]) for r in recs]
            preview[word] = {"stories": len(recs), "token_lens": lens,
                             "usable": sum(1 for n in lens if n > args.token_start)}
        stats.update({"dry_run": True, "tokenizer": str(args.tokenizer), "preview": preview})
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        log("dry-run complete (no model, no directions.npz written)")
        return 0

    import numpy as np
    import torch

    if not torch.cuda.is_available():
        stats.update({
            "blocked": True,
            "blocked_reason": "torch.cuda.is_available() == False after CUDA_VISIBLE_DEVICES="
                              f"{args.gpu}; no GPU -> 72GB BF16 forward on CPU was not attempted",
            "unblock_condition": "free one 20GB GPU (nvidia-smi) and rerun with --gpu <index>",
        })
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        err("GPU unavailable -> blocked (no partial directions written)")
        return 2

    deadline = T0 + args.time_budget_s
    try:
        model, tok, load_meta = build_loader(args)
    except Exception as exc:  # pragma: no cover
        stats.update({"blocked": True, "blocked_reason": f"model load raised: {exc}",
                      "unblock_condition": "inspect traceback in log, ensure 96GB free RAM"})
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2
    stats["model_load"] = load_meta
    if model is None:
        stats.update({"blocked": True, "blocked_reason": f"model load failed: {load_meta['load_error']}",
                      "unblock_condition": "free VRAM/RAM or lower --max-stories-per-word"})
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2
    n_layers = load_meta.get("num_hidden_layers")
    if n_layers is not None and args.layer > n_layers:
        stats.update({"blocked": True,
                      "blocked_reason": f"layer {args.layer} > num_hidden_layers {n_layers}"})
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2
    log(f"model ready: layers={n_layers} hidden={load_meta.get('hidden_size')}")

    # ---- sweep 1: train (and hold-out) stories
    train_records, holdout_records = {}, {}
    for word, recs in word_records.items():
        tr, ho = split_holdout(recs, args.holdout_per_word)
        train_records[word] = tr
        holdout_records[word] = ho
    all_train = dict(train_records)
    all_hold = {w: v for w, v in holdout_records.items() if v}
    # extract both splits in one sweep (single model load)
    sweep_records = {w: train_records[w] + holdout_records.get(w, []) for w in word_records}
    t0 = time.perf_counter()
    per_story, skipped, budget_hit = run_pass(model, tok, sweep_records, args.layer,
                                             args.token_start, torch, deadline)
    sweep_seconds = time.perf_counter() - t0
    log(f"sweep1 done in {sweep_seconds:.1f}s")

    # split the extracted vectors back into train / holdout
    hold_ids = {w: {r["story_id"] for r in holdout_records.get(w, [])} for w in sweep_records}
    train_vecs, hold_vecs = {}, {}
    for word, rows in per_story.items():
        train_vecs[word] = [r for r in rows if r["story_id"] not in hold_ids[word]]
        hold_vecs[word] = [r for r in rows if r["story_id"] in hold_ids[word]]

    words_used, mu_word, mu_global, directions, delta_norms, bad = build_directions(train_vecs)
    usable_words = [w for w, b in zip(words_used, bad) if not b]
    if bad.any():
        err(f"degenerate delta vectors (kept at zeros): "
            f"{[w for w, b in zip(words_used, bad) if b]}")

    # ---- repeat check (TR-3.2)
    repeat = {"mode": args.repeat_check, "per_word_cosine": {}, "min_cosine": None,
              "pass_ge_0.999": None}
    if args.repeat_check == "full" and usable_words:
        t1 = time.perf_counter()
        per_story_b, skipped_b, budget_hit_b = run_pass(
            model, tok, sweep_records, args.layer, args.token_start, torch, deadline)
        log(f"repeat sweep done in {time.perf_counter() - t1:.1f}s")
        train_b = {w: [r for r in rows if r["story_id"] not in hold_ids[w]]
                   for w, rows in per_story_b.items()}
        words_b, mu_b, _, dir_b, _, bad_b = build_directions(train_b)
        idx = {w: i for i, w in enumerate(words_b)}
        for w in usable_words:
            if w not in idx:
                continue
            a = directions[words_used.index(w)].astype("float64")
            b = dir_b[idx[w]].astype("float64")
            na, nb = np.linalg.norm(a), np.linalg.norm(b)
            cos = float(a @ b / (na * nb)) if na > 0 and nb > 0 else None
            repeat["per_word_cosine"][w] = cos
        vals = [v for v in repeat["per_word_cosine"].values() if v is not None]
        repeat["min_cosine"] = min(vals) if vals else None
        repeat["pass_ge_0.999"] = bool(vals) and repeat["min_cosine"] >= 0.999
        repeat["pass_threshold"] = 0.999
        repeat["repeat_budget_exhausted"] = bool(budget_hit_b)

    # ---- stats
    all_norms = [r["token_norm_median"] for rows in per_story.values() for r in rows
                 if r["token_norm_median"]]
    all_norms_sorted = sorted(all_norms)
    median_norm = float(np.median(all_norms)) if all_norms else None
    stats.update({
        "n_stories_used": sum(len(v) for v in train_vecs.values()),
        "n_stories_holdout": sum(len(v) for v in hold_vecs.values()),
        "n_stories_skipped_short": sum(len(v) for v in skipped.values()),
        "skipped_short": skipped,
        "n_words_used": len(usable_words),
        "words_used": usable_words,
        "per_word": {
            w: {
                "n_stories": len(train_vecs[w]),
                "n_holdout": len(hold_vecs[w]),
                "mean_tokens": round(float(np.mean([r["n_tokens"] for r in train_vecs[w]])), 1),
                "mu_norm": round(float(np.linalg.norm(mu_word[words_used.index(w)])), 4),
                "delta_norm": round(float(delta_norms[words_used.index(w)]), 4),
            }
            for w in usable_words
        },
        "residual_norm_typical": None if median_norm is None else round(median_norm, 4),
        "residual_norm_typical_definition":
            "median over stories of the median per-token L2 norm of the layer-20 residual "
            "(token positions >= token_start); used as the injection scale reference",
        "token_norm_p10_p90": [round(float(np.percentile(all_norms, 10)), 4),
                               round(float(np.percentile(all_norms, 90)), 4)] if all_norms else None,
        "directions": {
            "shape": list(directions.shape),
            "dtype": str(directions.dtype),
            "row_norms_min": round(float(np.linalg.norm(directions, axis=1).min()), 6),
            "row_norms_max": round(float(np.linalg.norm(directions, axis=1).max()), 6),
            "nan_count": int(np.isnan(directions).sum()),
            "inf_count": int(np.isinf(directions).sum()),
        },
        "repeat_check": repeat,
        "mu_global_norm": round(float(np.linalg.norm(mu_global)), 4),
        "timings": {"sweep1_seconds": round(sweep_seconds, 2),
                    "total_seconds": round(time.perf_counter() - T0, 1)},
        "time_budget_s": args.time_budget_s,
        "time_budget_exhausted": bool(budget_hit),
    })

    # ---- outputs
    slots = np.array([catalog[w]["dir_slot"] for w in usable_words], dtype="int32")
    np.savez(
        npz_path,
        directions=directions[[words_used.index(w) for w in usable_words]].astype("float32"),
        words=np.array(usable_words, dtype="U64"),
        slots=slots,
        mu_word=mu_word.astype("float32"),
        mu_global=mu_global.astype("float32"),
        layer=np.array([args.layer], dtype="int32"),
        token_start=np.array([args.token_start], dtype="int32"),
        train_vectors=np.stack([r["vec"] for w in usable_words for r in train_vecs[w]]).astype("float32")
        if any(train_vecs[w] for w in usable_words) else np.zeros((0, directions.shape[1]), "float32"),
        train_ids=np.array([r["story_id"] for w in usable_words for r in train_vecs[w]], dtype="U64"),
        train_words=np.array([w for w in usable_words for _ in train_vecs[w]], dtype="U64"),
        holdout_vectors=np.stack([r["vec"] for w in usable_words for r in hold_vecs[w]]).astype("float32")
        if any(hold_vecs[w] for w in usable_words) else np.zeros((0, directions.shape[1]), "float32"),
        holdout_ids=np.array([r["story_id"] for w in usable_words for r in hold_vecs[w]], dtype="U64"),
        holdout_words=np.array([w for w in usable_words for _ in hold_vecs[w]], dtype="U64"),
    )
    stats["outputs"] = {"directions_npz": str(npz_path), "residual_stats_json": str(stats_path)}
    stats["timings"]["total_seconds"] = round(time.perf_counter() - T0, 1)
    stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"directions {directions.shape} -> {npz_path}")
    log(f"stats -> {stats_path}")
    if budget_hit:
        err("time budget exhausted; partial data written (see time_budget_exhausted)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
