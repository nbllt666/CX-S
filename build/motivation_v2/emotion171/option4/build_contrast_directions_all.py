#!/usr/bin/env python3
"""Option4 全量：从 all-106 对比语料 token 残差计算方向并生成可加载表（单层 L20/多层 5 层）。"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
OUT = GEN / "option4"
DIR = OUT / "token_level_contrast_all"
BASE_TABLE = GEN / "steer_vectors_loadable.json"
T5_TABLE = GEN / "steer_vectors.json"
REG = GEN / "registration.json"
HF_LAYERS = (10, 15, 20, 25, 30)
HIDDEN = 2048
NUM_LAYERS = 40


def unit(x: np.ndarray) -> np.ndarray:
    """归一化。"""
    return x / max(float(np.linalg.norm(x)), 1e-12)


def main() -> None:
    """加载 chunks -> 计算每词方向 -> 写候选表与统计。"""
    chunks = sorted(DIR.glob("chunk_*.npz"))
    if not chunks:
        raise SystemExit(f"没有 chunks: {DIR}")
    story_vec: dict[str, dict[int, np.ndarray]] = {}
    story_word: dict[str, str] = {}
    for p in chunks:
        z = np.load(p, allow_pickle=False)
        off = z["offsets"]; ids = [str(x) for x in z["story_ids"]]; words = [str(x) for x in z["words"]]
        for li in HF_LAYERS:
            arr = z[f"tok_L{li}"]
            for i, sid in enumerate(ids):
                a, b = int(off[i]), int(off[i + 1])
                story_vec.setdefault(sid, {})[li] = arr[a:b].astype(np.float64).mean(axis=0)
                story_word[sid] = words[i]
    print("stories loaded", len(story_vec), "layers", HF_LAYERS)
    reg = json.loads(REG.read_text(encoding="utf-8"))
    words_all = [w for w, _ in sorted(reg["slots"]["positive"].items(), key=lambda x: int(x[1]))]
    t5 = json.loads(T5_TABLE.read_text(encoding="utf-8"))
    base_dirs19 = {}
    for w in words_all:
        slot = str(int(reg["slots"]["positive"][w]))
        v = np.asarray(t5["directions"][slot]["19"], dtype=np.float64)
        base_dirs19[w] = v / max(np.linalg.norm(v), 1e-12)
    layer_dirs: dict[int, dict[str, np.ndarray]] = {li: {} for li in HF_LAYERS}
    stats = {"n_words": 0, "n_pairs_missing": [], "cosine_vs_t5_layer19_raw": {}, "pair_cos_mean": {}}
    raw_layer_dirs: dict[int, dict[str, np.ndarray]] = {li: {} for li in HF_LAYERS}
    cos_raw_l20 = []; pc_l20 = []
    for w in words_all:
        ids_A = sorted(s for s in story_vec if s.startswith(f"{w}_p") and s.endswith("_A"))
        if len(ids_A) < 2:
            stats["n_pairs_missing"].append(w)
            continue
        for li in HF_LAYERS:
            diffs = []
            for sa in ids_A:
                sb = sa[:-2] + "_B"
                if sb not in story_vec:
                    continue
                diffs.append(story_vec[sa][li] - story_vec[sb][li])
            if not diffs:
                continue
            diffs = np.stack(diffs)
            md = diffs.mean(axis=0)
            dvec = unit(md).astype(np.float32)
            raw_layer_dirs[li][w] = dvec
            if li == 20:
                c = float(np.dot(base_dirs19[w], dvec))
                cos_raw_l20.append(c)
                stats["cosine_vs_t5_layer19_raw"][w] = round(c, 4)
                pcs = [float(np.dot(unit(x), dvec)) for x in diffs]
                pc_l20.append(float(np.mean(pcs)))
                stats["pair_cos_mean"][w] = round(float(np.mean(pcs)), 4)
        stats["n_words"] += 1
    # 关键：与 T5 同口径，减 106 词全局均值（去除模板共享的泛情绪方向），保留词特异方向
    for li in HF_LAYERS:
        words_here = sorted(raw_layer_dirs[li].keys())
        if not words_here:
            continue
        M = np.mean(np.stack([raw_layer_dirs[li][w] for w in words_here]), axis=0)
        stats[f"common_mean_norm_L{li}"] = round(float(np.linalg.norm(M)), 4)
        for w in words_here:
            layer_dirs[li][w] = unit(raw_layer_dirs[li][w].astype(np.float64) - M).astype(np.float32)
    cos_c = [float(np.dot(base_dirs19[w], layer_dirs[20][w])) for w in words_all if w in layer_dirs[20]]
    stats["cosine_vs_t5_layer19_centered"] = {w: round(float(np.dot(base_dirs19[w], layer_dirs[20][w])), 4) for w in words_all if w in layer_dirs[20]}
    stats["cosine_vs_t5_layer19_raw_mean"] = round(float(np.mean(cos_raw_l20)), 4) if cos_raw_l20 else None
    stats["cosine_vs_t5_layer19_centered_mean"] = round(float(np.mean(cos_c)), 4) if cos_c else None
    stats["pair_cos_mean_L20_mean"] = round(float(np.mean(pc_l20)), 4) if pc_l20 else None
    # 词间区分度（中心化后 L20 两两余弦）
    if len(layer_dirs[20]) > 1:
        V = np.stack([layer_dirs[20][w] for w in words_all if w in layer_dirs[20]])
        V = V / np.linalg.norm(V, axis=1, keepdims=True)
        C = V @ V.T; np.fill_diagonal(C, 0.0)
        stats["centered_pairwise_cos_L20"] = {"mean": round(float(C.mean()), 4), "max": round(float(C.max()), 4),
                                              "frac_gt_0_5": round(float((C > 0.5).mean()), 4)}
    (OUT / "candidates_contrast_all_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print("stats cos_raw", stats["cosine_vs_t5_layer19_raw_mean"], "cos_centered", stats["cosine_vs_t5_layer19_centered_mean"], "pair_cos_L20", stats["pair_cos_mean_L20_mean"], "centered_pairwise", stats.get("centered_pairwise_cos_L20"), "missing", len(stats["n_pairs_missing"]))
    # 生成单层和 5 层表
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    zero = [0.0] * HIDDEN
    for cid, layers in (("full106_contrast_single", [20]), ("full106_contrast_multi", list(HF_LAYERS))):
        table = copy.deepcopy(base)
        dirs = {}
        for word in words_all:
            slot = str(int(reg["slots"]["positive"][word]))
            row_map = {str(l): zero for l in range(1, NUM_LAYERS)}
            for li in layers:
                dvec = layer_dirs.get(li, {}).get(word)
                if dvec is None:
                    # 缺对比方向时退回 T5 layer19（保持可用性）
                    row_map["19"] = base_dirs19[word].astype(np.float32).tolist()
                else:
                    row_map[str(li - 1)] = dvec.tolist()
            dirs[slot] = row_map
        table["directions"] = dirs
        active = sorted({int(l) for row in dirs.values() for l, v in row.items() if isinstance(v, list) and any(abs(x) > 0 for x in v)})
        table["calibrated_layers"] = active
        table["zero_filled_layers"] = [l for l in range(1, NUM_LAYERS) if l not in active]
        table["layer"] = active[0] if len(active) == 1 else active
        table["source"] = f"option4 all-106 contrast pair source: {cid}"
        table["layer_mapping_note"] = "HF hidden_states[L] -> engine layer L-1; " + ", ".join(str(l) for l in active)
        table["status"] = "draft_option4_all106_contrast"
        table["test_only"] = True
        table["warning"] = "option4 全量对比源文本候选方向表（阶段 B 探索专用），不得用于生产注入"
        table["option4_candidate"] = {"candidate_id": cid, "engine_layers": active, "kind": "contrast_pair_all106",
                                      "targets": words_all, "note": table["source"],
                                      "source_candidates": "data/generated/emotion171/option4/token_level_contrast_all"}
        out = OUT / f"steer_vectors_loadable_{cid}.json"
        out.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("table", out.name, "bytes", out.stat().st_size, "layers", active, "slots", len(dirs),
              "sha", hashlib.sha256(out.read_bytes()).hexdigest()[:16])


if __name__ == "__main__":
    main()
