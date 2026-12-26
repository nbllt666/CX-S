#!/usr/bin/env python3
"""TR-3.2 重复性校验（vLLM W4A16 全量路线）。

对两次独立提取产出的逐篇残差向量 npz：
  1) 各自按 T3 公式（每词均值 → 106 词等权全局均值 → 归一化差值）构建 106×2048 方向；
  2) 逐词计算两次方向的 cosine（判定阈值 0.999）；
  3) 逐篇计算同一 story_id 在两次运行中的残差向量 cosine（辅助证据）。

用法:
  python verify_repeat_w4a16.py \
    --run1 .../w4a16_story_vectors_127200.npz \
    --run2 .../w4a16_story_vectors_127200_repeat.npz \
    --out  .../directions_repeat_verify.json
"""
from __future__ import annotations

import argparse
import json
import os
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
GEN = os.path.join(REPO, "data", "generated", "emotion171")
THRESHOLD = 0.999


def load_run(path: str, cat_words: list[str]):
    z = np.load(path, allow_pickle=True)
    V = z["vectors"].astype("float64")
    sids = [str(x) for x in z["story_ids"]]
    words = [str(x) for x in z["words"]]
    w_arr = np.array(words)
    mu_word = np.stack([V[w_arr == w].mean(axis=0) for w in cat_words])
    mu_global = mu_word.mean(axis=0)
    delta = mu_word - mu_global
    norms = np.linalg.norm(delta, axis=1)
    dirs = delta / norms[:, None]
    return {"V": V, "sids": sids, "mu_word": mu_word, "delta": delta, "dirs": dirs, "delta_norm": norms}


def cos_rows(A, B):
    a = np.linalg.norm(A, axis=1)
    b = np.linalg.norm(B, axis=1)
    return (A * B).sum(axis=1) / (a * b)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run1", default=os.path.join(GEN, "w4a16_story_vectors_127200.npz"))
    ap.add_argument("--run2", default=os.path.join(GEN, "w4a16_story_vectors_127200_repeat.npz"))
    ap.add_argument("--out", default=os.path.join(GEN, "directions_repeat_verify.json"))
    ap.add_argument("--catalog", default=os.path.join(GEN, "catalog.json"))
    args = ap.parse_args()

    cat = json.load(open(args.catalog, encoding="utf-8"))
    cat_words = [d["dir_id"] for d in cat["directions"]]

    t0 = time.time()
    r1 = load_run(args.run1, cat_words)
    r2 = load_run(args.run2, cat_words)

    # 逐词方向 cos
    dcos = cos_rows(r1["dirs"], r2["dirs"])
    per_word = {w: round(float(c), 8) for w, c in zip(cat_words, dcos)}
    worst_i = int(np.argmin(dcos))
    n_below = int((dcos < THRESHOLD).sum())

    # 逐篇向量 cos（按 story_id 对齐）
    map1 = {sid: i for i, sid in enumerate(r1["sids"])}
    map2 = {sid: i for i, sid in enumerate(r2["sids"])}
    common = [s for s in r1["sids"] if s in map2]
    only1 = [s for s in r1["sids"] if s not in map2]
    only2 = [s for s in r2["sids"] if s not in map1]
    I1 = np.array([map1[s] for s in common])
    I2 = np.array([map2[s] for s in common])
    A, B = r1["V"][I1], r2["V"][I2]
    scos = (A * B).sum(axis=1) / (np.linalg.norm(A, axis=1) * np.linalg.norm(B, axis=1))
    worst_s = int(np.argmin(scos))

    report = {
        "purpose": "TR-3.2 重复提取 cosine（两次独立全量 vLLM W4A16 提取）",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "n_words": len(cat_words),
        "n_stories_run1": len(r1["sids"]),
        "n_stories_run2": len(r2["sids"]),
        "n_stories_common": len(common),
        "only_run1": only1[:20],
        "only_run2": only2[:20],
        "threshold": THRESHOLD,
        "direction_cosine": {
            "min": round(float(dcos[worst_i]), 8),
            "mean": round(float(dcos.mean()), 8),
            "max": round(float(dcos.max()), 8),
            "worst_word": cat_words[worst_i],
            "n_words_below_threshold": n_below,
            "words_below_threshold": [w for w, c in zip(cat_words, dcos) if c < THRESHOLD],
        },
        "pass_ge_0.999": bool(n_below == 0),
        "story_vector_cosine": {
            "n": len(common),
            "min": round(float(scos.min()), 8),
            "mean": round(float(scos.mean()), 8),
            "max": round(float(scos.max()), 8),
            "worst_story": common[worst_s],
        },
        "delta_norm": {
            "run1_min": round(float(r1["delta_norm"].min()), 4),
            "run1_max": round(float(r1["delta_norm"].max()), 4),
            "run2_min": round(float(r2["delta_norm"].min()), 4),
            "run2_max": round(float(r2["delta_norm"].max()), 4),
        },
        "per_word_cosine": per_word,
        "runs": {"run1": args.run1, "run2": args.run2},
        "elapsed_s": round(time.time() - t0, 1),
    }
    json.dump(report, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[verify_repeat] n_words={len(cat_words)} common_stories={len(common)} "
          f"dir_cos min={report['direction_cosine']['min']:.6f} mean={report['direction_cosine']['mean']:.6f} "
          f"worst={cat_words[worst_i]} below_0.999={n_below} pass={report['pass_ge_0.999']}")
    print(f"[verify_repeat] story_cos min={report['story_vector_cosine']['min']:.6f} "
          f"mean={report['story_vector_cosine']['mean']:.6f} -> {args.out}")
    return 0 if report["pass_ge_0.999"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
