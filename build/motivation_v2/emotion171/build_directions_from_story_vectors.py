#!/usr/bin/env python3
"""由逐篇残差向量 npz 汇总 T3 方向（106 × 2048 单位向量）。

公式（与 spec T3 一致）:
  mu_word(w) = mean over stories of word w 的残差向量
  mu_global  = 106 词 mu_word 的等权均值
  v_word     = normalize(mu_word − mu_global)
"""
from __future__ import annotations

import argparse
import json
import os
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
DEFAULT_CATALOG = os.path.join(REPO, "data", "generated", "emotion171", "catalog.json")
GEN = os.path.join(REPO, "data", "generated", "emotion171")


def _describe_selection(per_word: dict, words: list[str], n_total: int) -> str:
    """按实际每词篇数生成选择口径描述（避免硬编码篇数）。"""
    counts = [per_word[w]["n_stories"] for w in words]
    lo, hi = min(counts), max(counts)
    base = f"{len(words)} 词 × 100 主题（每词每主题取排序前 N 篇，跨词共用同一 100 主题集合）"
    if lo == hi:
        return f"{base}；每词 {hi} 篇，共 {n_total} 篇"
    low_words = {w: per_word[w]["n_stories"] for w in words if per_word[w]["n_stories"] < hi}
    return f"{base}；每词 {lo}-{hi} 篇，共 {n_total} 篇；低于上限的词: {low_words}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vectors", default=os.path.join(GEN, "w4a16_story_vectors.npz"))
    ap.add_argument("--out", default=os.path.join(GEN, "directions.npz"))
    ap.add_argument("--stats", default=os.path.join(GEN, "directions_stats.json"))
    ap.add_argument("--catalog", default=DEFAULT_CATALOG)
    ap.add_argument("--report", default=None, help="optional w4a16 provenance json to merge into stats")
    args = ap.parse_args()

    cat = json.load(open(args.catalog, encoding="utf-8"))
    cat_words = [d["dir_id"] for d in cat["directions"]]
    slot_of = {d["dir_id"]: int(d["dir_slot"]) for d in cat["directions"]}

    z = np.load(args.vectors, allow_pickle=True)
    V = z["vectors"].astype("float64")
    w_arr = np.array([str(x) for x in z["words"]])
    n_tok = z["n_prompt_tokens"].astype("float64")
    tnorm = z["token_norm_median"].astype("float64")

    words = [w for w in cat_words if np.any(w_arr == w)]
    missing = [w for w in cat_words if w not in words]
    if missing:
        raise SystemExit(f"missing words in vectors: {missing[:10]} (total {len(missing)})")

    mu_word = np.stack([V[w_arr == w].mean(axis=0) for w in words])
    mu_global = mu_word.mean(axis=0)
    delta = mu_word - mu_global
    norms = np.linalg.norm(delta, axis=1)
    bad = (norms == 0) | ~np.isfinite(norms)
    dirs = np.zeros_like(delta)
    dirs[~bad] = delta[~bad] / norms[~bad, None]
    D = dirs.astype("float32")

    row_norms = np.linalg.norm(D.astype("float64"), axis=1)
    nan_cnt = int(np.isnan(D).sum())
    inf_cnt = int(np.isinf(D).sum())
    per_word = {}
    for i, w in enumerate(words):
        m = w_arr == w
        per_word[w] = {
            "n_stories": int(m.sum()),
            "mu_norm": round(float(np.linalg.norm(mu_word[i])), 4),
            "delta_norm": round(float(norms[i]), 4),
            "mean_prompt_tokens": round(float(n_tok[m].mean()), 1),
        }

    src_stats_path = os.path.splitext(args.vectors)[0] + "_stats.json"
    src_stats = json.load(open(src_stats_path, encoding="utf-8")) if os.path.isfile(src_stats_path) else {}
    stats = {
        "task": "T3 单层残差方向汇总（106 词）",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source_vectors": args.vectors,
        "source_model_revision": src_stats.get("model_revision"),
        "source_generator": src_stats.get("generator"),
        "source_layer_idx": int(z["layer_idx"][0]) if "layer_idx" in z else None,
        "layer": 20,
        "hidden_states_index": 20,
        "index_meaning": "HF hidden_states[20]（第 20 个 decoder block 之后、final norm 之前）；"
                         "vLLM 实现中对应 layers[19] 输出 hidden_states+residual 合并（engine layer 19）",
        "token_start": int(z["token_start"][0]) if "token_start" in z else 50,
        "formula": "mu_word(w)=mean_k x_k; mu_global=unweighted_mean_w mu_word(w); v(w)=normalize(mu_word(w)-mu_global)",
        "selection": _describe_selection(per_word, words, int(V.shape[0])),
        "n_stories_per_word_min": int(min(per_word[w]["n_stories"] for w in words)),
        "n_stories_per_word_max": int(max(per_word[w]["n_stories"] for w in words)),
        "words_below_max": {
            w: per_word[w]["n_stories"]
            for w in words
            if per_word[w]["n_stories"] < max(per_word[x]["n_stories"] for x in words)
        },
        "source_n_selected": src_stats.get("n_selected"),
        "source_n_captured": src_stats.get("n_captured"),
        "source_n_missing": src_stats.get("n_missing"),
        "n_words": len(words),
        "n_stories_total": int(V.shape[0]),
        "n_stories_per_word": {w: per_word[w]["n_stories"] for w in words},
        "per_word": per_word,
        "residual_norm_typical": round(float(np.median(tnorm)), 4),
        "residual_norm_typical_definition": "每篇故事 token 位置>=token_start 的残差 L2 范数中位数，再对全部故事取中位数",
        "token_norm_p10_p90": [round(float(np.percentile(tnorm, 10)), 4), round(float(np.percentile(tnorm, 90)), 4)],
        "mu_global_norm": round(float(np.linalg.norm(mu_global)), 4),
        "directions": {
            "shape": list(D.shape),
            "dtype": str(D.dtype),
            "row_norms_min": round(float(row_norms.min()), 6),
            "row_norms_max": round(float(row_norms.max()), 6),
            "nan_count": nan_cnt,
            "inf_count": inf_cnt,
            "degenerate_words": [w for w, b in zip(words, bad) if b],
        },
    }
    if args.report and os.path.isfile(args.report):
        stats["validation"] = json.load(open(args.report, encoding="utf-8"))

    np.savez(
        args.out,
        directions=D,
        words=np.array(words, dtype="U64"),
        slots=np.array([slot_of[w] for w in words], dtype="int32"),
        mu_word=mu_word.astype("float32"),
        mu_global=mu_global.astype("float32"),
        layer=np.array([20], dtype="int32"),
        token_start=np.array([stats["token_start"]], dtype="int32"),
    )
    json.dump(stats, open(args.stats, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[build_dirs] words={len(words)} directions={D.shape} row_norms=[{row_norms.min():.6f},{row_norms.max():.6f}] "
          f"nan={nan_cnt} inf={inf_cnt} residual_norm_typical={stats['residual_norm_typical']}")
    print(f"[build_dirs] -> {args.out}")
    print(f"[build_dirs] -> {args.stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
