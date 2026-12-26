#!/usr/bin/env python3
"""Option4 方案 4：从强对比源文本 token 级残差计算候选方向（A 情绪场景 − B 中性对照）。"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
OUT = GEN / "option4"
CONTRAST_DIR = OUT / "token_level_contrast"
BASE_TABLE = GEN / "steer_vectors_loadable.json"
TARGETS = ("jealous", "afraid", "nostalgic")
HF_LAYERS = (10, 15, 20, 25, 30)


def unit(x: np.ndarray) -> np.ndarray:
    """归一化。"""
    return x / max(float(np.linalg.norm(x)), 1e-12)


def main() -> None:
    """计算对比方向并生成候选表。"""
    chunks = sorted(CONTRAST_DIR.glob("chunk_*.npz"))
    if not chunks:
        raise SystemExit(f"没有 extraction chunks：{CONTRAST_DIR}")
    story_vec: dict[str, dict[int, np.ndarray]] = {}
    story_word: dict[str, str] = {}
    for p in chunks:
        z = np.load(p, allow_pickle=False)
        off = z["offsets"]
        ids = [str(x) for x in z["story_ids"]]
        words = [str(x) for x in z["words"]]
        for li in HF_LAYERS:
            arr = z[f"tok_L{li}"]
            for i, sid in enumerate(ids):
                a, b = int(off[i]), int(off[i + 1])
                story_vec.setdefault(sid, {})[li] = arr[a:b].astype(np.float64).mean(axis=0)
                story_word[sid] = words[i]
    print("stories loaded:", len(story_vec), "layers", HF_LAYERS)
    layer_dirs: dict[int, dict[str, np.ndarray]] = {li: {} for li in HF_LAYERS}
    pair_stats: dict[str, dict[int, dict]] = {w: {} for w in TARGETS}
    for w in TARGETS:
        ids_A = sorted(s for s in story_vec if s.startswith(f"{w}_p") and s.endswith("_A"))
        for li in HF_LAYERS:
            diffs = []
            for sa in ids_A:
                sb = sa[:-2] + "_B"
                if sb not in story_vec:
                    raise SystemExit(f"缺少配对 B：{sb}")
                d = story_vec[sa][li] - story_vec[sb][li]
                diffs.append(d)
            diffs = np.stack(diffs)
            mean_d = diffs.mean(axis=0)
            layer_dirs[li][w] = unit(mean_d).astype(np.float32)
            # 配对稳定性：每对差向量与平均差方向余弦
            cos_each = [float(np.dot(unit(x), layer_dirs[li][w])) for x in diffs]
            pair_stats[w][li] = {"n_pairs": len(diffs), "mean_pair_cos": round(float(np.mean(cos_each)), 4),
                                 "min_pair_cos": round(float(np.min(cos_each)), 4), "diff_norm_mean": round(float(np.linalg.norm(mean_d)), 4)}
    # 与既有基线方向余弦
    base = np.load(GEN / "directions.npz", allow_pickle=True)
    bwords = [str(x) for x in base["words"]]
    base_dirs = {w: base["directions"][bwords.index(w)].astype(np.float64) for w in TARGETS}
    cos_base = {w: {f"L{li}": round(float(np.dot(base_dirs[w], layer_dirs[li][w])), 4) for li in HF_LAYERS} for w in TARGETS}
    cands = {
        "contrast_L20_layer19": {"kind": "contrast_pair_L20", "hf_layer": 20, "engine_layer": "19",
                                 "layers": {"19": {w: layer_dirs[20][w].tolist() for w in TARGETS}},
                                 "note": "强对比源文本（12 对/词 A 情绪场景 vs B 中性对照）token 内容均值差，HF L20→engine 19"},
        "contrast_multilayer": {"kind": "contrast_pair_multilayer", "hf_layers": list(HF_LAYERS),
                                "engine_layers": [li - 1 for li in HF_LAYERS],
                                "layers": {str(li - 1): {w: layer_dirs[li][w].tolist() for w in TARGETS} for li in HF_LAYERS},
                                "note": "强对比源文本 5 层 token 内容均值差同时注入（engine 9/14/19/24/29）"},
    }
    (OUT / "candidates_contrast.json").write_text(json.dumps({"targets": list(TARGETS), "candidates": cands}, ensure_ascii=False), encoding="utf-8")
    stats = {"cosine_vs_existing_baseline": cos_base, "pair_stats": pair_stats,
             "source_chunks": [str(p.relative_to(ROOT)).replace("\\", "/") for p in chunks]}
    (OUT / "candidates_contrast_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print("cos_base", json.dumps(cos_base, ensure_ascii=False))
    print("pair_stats", json.dumps(pair_stats, ensure_ascii=False)[:1200])

    # 生成候选方向表
    tmpl = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    reg = json.loads((GEN / "registration.json").read_text(encoding="utf-8"))
    pos_slots = {w: int(s) for w, s in reg["slots"]["positive"].items()}
    neg_slots = {w: int(s) for w, s in reg["slots"].get("negative", {}).items()}
    for cid, c in cands.items():
        table = copy.deepcopy(tmpl)
        layers = sorted(int(x) for x in c["layers"].keys())
        for layer in layers:
            for w, vec in c["layers"][str(layer)].items():
                slot = str(pos_slots[w])
                if slot not in table["directions"]:
                    table["directions"][slot] = {str(l): [0.0] * 2048 for l in range(1, 40)}
                table["directions"][slot][str(layer)] = [float(x) for x in vec]
                ns = str(neg_slots.get(w, -1))
                if ns in table["directions"]:
                    table["directions"][ns][str(layer)] = [-float(x) for x in vec]
        table["layer"] = layers[0] if len(layers) == 1 else layers
        table["source"] = f"option4 contrast candidate {cid}: {c['note']}"
        table["layer_mapping_note"] = "option4 contrast：token_level 内容 token 均值 A-B 差方向；" + "; ".join(f"HF L{int(l)+1}->engine {l}" for l in layers)
        table["calibrated_layers"] = layers
        table["zero_filled_layers"] = [l for l in range(1, 40) if l not in layers]
        table["status"] = "draft_option4_contrast_candidate"
        table["test_only"] = True
        table["warning"] = "option4 强对比源文本候选方向表（行为验收专用），不得用于生产注入"
        table["option4_candidate"] = {"candidate_id": cid, "kind": c["kind"], "engine_layers": layers,
                                      "targets": list(TARGETS), "note": c["note"],
                                      "source_candidates": "data/generated/emotion171/option4/candidates_contrast.json"}
        out = OUT / f"steer_vectors_loadable_{cid}.json"
        out.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print("table", cid, layers, "bytes", out.stat().st_size, "sha", hashlib.sha256(out.read_bytes()).hexdigest()[:16])


if __name__ == "__main__":
    main()
