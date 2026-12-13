#!/usr/bin/env python3
"""T3 复算校验：独立重跑一次残差提取，与 directions_12.npz 逐词比对 cosine。

为什么单独成脚本：提取（extract_directions.py）会写出 per-story 残差向量。本脚本重新
加载模型、按**不同的 batch 划分**（默认 2，而提取默认 4）重新前向，得到一套独立的
story 向量与 v_word；因此比对不是"重放同一段算术"，而是"同一批故事、不同 batching /
不同 padding 下的重算"。

判定：逐词 cosine >= 0.999（口径同 TR-3.2）；同时给出逐篇余弦的最小值作为辅助证据。

输出（默认 data/generated/emotion171/directions_12_verify.json）。

示例
----
  python verify_repeat.py --dry-run
  python verify_repeat.py --batch-size 2
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
NPZ_DEFAULT = REPO_ROOT / "data" / "generated" / "emotion171" / "directions_12.npz"
OUT_DEFAULT = REPO_ROOT / "data" / "generated" / "emotion171" / "directions_12_verify.json"
THRESHOLD = 0.999

T0 = time.perf_counter()


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} "
          f"(elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


def err(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} "
          f"(elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


def load_extractor():
    """复用 extract_directions.py 的模型加载/前向/方向构建，避免重复实现。"""
    path = HERE / "extract_directions.py"
    spec = importlib.util.spec_from_file_location("extract_directions", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def cosine(a, b, np) -> float:
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    return float(a.astype("float64") @ b.astype("float64") / (na * nb)) if na and nb else 0.0


def main() -> int:
    ap = argparse.ArgumentParser(description="T3 repeat check: per-word cosine of a re-extraction")
    ap.add_argument("--npz", type=Path, default=NPZ_DEFAULT)
    ap.add_argument("--out", type=Path, default=OUT_DEFAULT)
    ap.add_argument("--stories-dir", type=Path, default=HERE / "stories")
    ap.add_argument("--catalog", type=Path, default=REPO_ROOT / "data/generated/emotion171/catalog.json")
    ap.add_argument("--tokenizer", type=Path, default=REPO_ROOT / "data/models/tokenizer_qwen36")
    ap.add_argument("--shards", type=Path, default=REPO_ROOT / "data/models/motivation_v2/native-bf16")
    ap.add_argument("--batch-size", type=int, default=2, help="刻意不同于提取时的 batch=4")
    ap.add_argument("--gpus", default="0,1")
    ap.add_argument("--gpu-max-memory", default="17GiB")
    ap.add_argument("--cpu-max-memory", default="96GiB")
    ap.add_argument("--time-budget-s", type=float, default=1800.0)
    ap.add_argument("--dry-run", action="store_true", help="只读 npz 并报告元信息")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    os.environ.setdefault("USE_HUB_KERNELS", "NO")

    import numpy as np

    if not args.npz.is_file():
        log(f"npz not found: {args.npz} -> blocked (先跑 extract_directions.py)")
        return 2
    ref = np.load(args.npz, allow_pickle=False)
    words = [str(w) for w in ref["words"]]
    ref_dirs = ref["directions"]
    layer = int(ref["layer"][0])
    token_start = int(ref["token_start"][0])
    ref_ids = [str(s) for s in ref["story_ids"]]
    ref_vecs = ref["story_vectors"]
    log(f"reference: words={len(words)} stories={len(ref_ids)} "
        f"directions={ref_dirs.shape} layer={layer} token_start={token_start}")

    report = {
        "task": "T3 复算校验（逐词 cosine）",
        "script": str(Path(__file__).resolve()),
        "reference_npz": str(args.npz),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "layer": layer, "token_start": token_start,
        "n_words": len(words), "n_stories": len(ref_ids),
        "threshold": THRESHOLD,
        "batch_size_repeat": args.batch_size,
        "blocked": False, "blocked_reason": None,
        "pass_ge_0.999": None,
    }
    if args.dry_run:
        report["dry_run"] = True
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0

    ed = load_extractor()
    import torch

    if not torch.cuda.is_available():
        report.update({"blocked": True, "blocked_reason": "torch.cuda.is_available() == False"})
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        err("no GPU -> blocked")
        return 2

    class Args:  # 给 build_model 提供同名参数
        pass

    a = Args()
    a.tokenizer, a.shards = args.tokenizer, args.shards
    a.gpus, a.gpu_max_memory, a.cpu_max_memory = args.gpus, args.gpu_max_memory, args.cpu_max_memory
    model, tok, load_meta = ed.build_model(a)
    report["model_load"] = load_meta
    if model is None:
        report.update({"blocked": True, "blocked_reason": f"model load failed: {load_meta['load_error']}"})
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2

    # 只重算参考 npz 里已有的故事（同 story_id 集合），保证可比
    word_records = ed.load_stories(args.stories_dir, words, 0)
    want = set(ref_ids)
    word_records = {w: [r for r in recs if r["story_id"] in want] for w, recs in word_records.items()}
    word_records = {w: v for w, v in word_records.items() if v}
    n_repeat = sum(len(v) for v in word_records.values())
    log(f"repeat set: words={len(word_records)} stories={n_repeat}")

    deadline = T0 + args.time_budget_s
    rows, skipped, budget_hit, timing = ed.extract_all(
        model, tok, word_records, layer, token_start, args.batch_size, torch, deadline)
    used, mu_word, mu_global, dirs, delta_norms = ed.build_directions(rows, words)
    report["timing"] = timing
    report["time_budget_exhausted"] = bool(budget_hit)
    report["n_stories_repeat"] = n_repeat

    idx_ref = {w: i for i, w in enumerate(words)}
    per_word = {}
    for w in used:
        if w not in idx_ref:
            continue
        per_word[w] = round(cosine(dirs[used.index(w)], ref_dirs[idx_ref[w]], np), 8)
    vals = list(per_word.values())
    report["per_word_cosine"] = per_word
    report["min_cosine"] = min(vals) if vals else None
    report["mean_cosine"] = round(float(np.mean(vals)), 8) if vals else None
    report["pass_ge_0.999"] = bool(vals) and min(vals) >= THRESHOLD
    report["words_missing_in_repeat"] = [w for w in words if w not in used]

    # 逐篇余弦（辅助证据）
    ref_map = {sid: ref_vecs[i] for i, sid in enumerate(ref_ids)}
    story_cos = []
    missing = []
    for w in used:
        for r in rows[w]:
            ref_v = ref_map.get(r["story_id"])
            if ref_v is None:
                missing.append(r["story_id"])
                continue
            story_cos.append(cosine(r["vec"], ref_v, np))
    report["per_story_cosine"] = {
        "n": len(story_cos),
        "min": round(min(story_cos), 8) if story_cos else None,
        "mean": round(float(np.mean(story_cos)), 8) if story_cos else None,
        "n_below_0.9999": int(sum(1 for c in story_cos if c < 0.9999)),
        "missing_in_reference": missing,
    }
    report["skipped_short"] = {w: v for w, v in skipped.items() if v}
    report["timing"]["total_seconds"] = round(time.perf_counter() - T0, 1)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"min_cosine={report['min_cosine']} pass={report['pass_ge_0.999']} -> {args.out}")
    return 0 if report["pass_ge_0.999"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
