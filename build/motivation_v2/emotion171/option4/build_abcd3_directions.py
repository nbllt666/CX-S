#!/usr/bin/env python3
"""ABCD v3（Stage 3）：跨词中心化方向（去除 3 词共享成分）+ 条件清单。

依据：ABCD v1 fusion_all 的 3 词方向 pairwise cos 0.38–0.61、mean_vec_norm≈0.81 → 共享成分强；
按 T5 口径减去 3 词平均方向后重归一化，测试去共享成分后的词特异方向在 multi5_c0.5 / L19_c0.3 下的效应。
slots：140–142 centered_fusion_all；143–145 centered_fusion_dec（base 表 128–139 已占用，140+ 空闲）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
OUT = ROOT / "data" / "generated" / "emotion171" / "option4"
BASE_TABLE = ROOT / "data" / "generated" / "emotion171" / "steer_vectors_loadable.json"
D1_TABLE = OUT / "steer_vectors_loadable_abcd.json"
TABLE_OUT = OUT / "steer_vectors_loadable_abcd3.json"
CONDS_OUT = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "abcd_conditions_v3.json"
STATS_OUT = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "abcd3_directions_stats.json"
WORDS = ("angry", "jealous", "happy")
LAYERS = (9, 14, 19, 24, 29)
SLOTS = {"centered_fusion_all": {"angry": 140, "jealous": 141, "happy": 142},
         "centered_fusion_dec": {"angry": 143, "jealous": 144, "happy": 145}}


def unit(x):
    """L2 归一化。"""
    return x / max(float(np.linalg.norm(x)), 1e-12)


def main() -> None:
    """构建中心化方向表与条件。"""
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    d1 = json.loads(D1_TABLE.read_text(encoding="utf-8"))
    zero = [0.0] * 2048
    meta = {"source": "ABCD v3 Stage3: word-centered directions (3-word mean removed)",
            "status": "draft_diag_abcd3", "test_only": True,
            "warning": "ABCD v3 Stage3 诊断专用表（slots 140-145），不得用于生产注入"}
    cos_stats = {}
    for kind in ("centered_fusion_all", "centered_fusion_dec"):
        src_kind = "fusion_all" if kind.endswith("all") else "fusion_dec"
        fslots = d1["diag_abcd"]["fusion_slots"][src_kind]
        vecs = {w: np.stack([np.asarray(d1["directions"][str(fslots[w])][str(l)], dtype=np.float64) for l in LAYERS]) for w in WORDS}
        centered = {}
        for li, l in enumerate(LAYERS):
            vs = {w: vecs[w][li] for w in WORDS}
            units = {w: unit(vs[w]) for w in WORDS}
            mean_u = np.mean(np.stack([units[w] for w in WORDS]), axis=0)
            centered[l] = {w: unit(units[w] - mean_u) for w in WORDS}
        for w in WORDS:
            row = {}
            for l in range(1, 40):
                if l in LAYERS:
                    li = LAYERS.index(l)
                    row[str(l)] = centered[l][w].astype(np.float32).tolist()
                else:
                    row[str(l)] = zero
            base["directions"][str(SLOTS[kind][w])] = row
        for l in LAYERS:
            c = centered[l]
            cos_stats[f"{kind}:L{l}"] = {"angry-jealous": round(float(c["angry"] @ c["jealous"]), 4),
                                         "angry-happy": round(float(c["angry"] @ c["happy"]), 4),
                                         "jealous-happy": round(float(c["jealous"] @ c["happy"]), 4)}
    base.update(meta)
    base["diag_abcd3"] = {"words": list(WORDS), "layers": list(LAYERS), "slots": SLOTS}
    TABLE_OUT.write_text(json.dumps(base, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sha = hashlib.sha256(TABLE_OUT.read_bytes()).hexdigest()
    c_multi = [{"layer": l, "c": 0.5} for l in LAYERS]
    conds = []
    for w in WORDS:
        conds.append({"name": f"{w}_centered_fusion_all_multi5_c0.5", "word": w, "a_variant": "centered_fusion_all",
                      "slot": SLOTS["centered_fusion_all"][w], "c_config": "multi5_c0.5", "units": c_multi})
        conds.append({"name": f"{w}_centered_fusion_dec_multi5_c0.5", "word": w, "a_variant": "centered_fusion_dec",
                      "slot": SLOTS["centered_fusion_dec"][w], "c_config": "multi5_c0.5", "units": c_multi})
        conds.append({"name": f"{w}_centered_fusion_all_L19_c0.3", "word": w, "a_variant": "centered_fusion_all",
                      "slot": SLOTS["centered_fusion_all"][w], "c_config": "L19_c0.3", "units": [{"layer": 19, "c": 0.3}]})
    cond_doc = {"version": "abcd_conditions_v3", "prereg": "data/reports/motivation_v2/etests/diag_preregistration_abcd_v3.md",
                "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"), "layers": list(LAYERS),
                "n_conditions": len(conds), "conditions": conds}
    CONDS_OUT.write_text(json.dumps(cond_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stats = {"task": "ABCD v3 centered directions", "table_sha256": sha,
             "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"), "condition_count": len(conds),
             "centered_pairwise_cos": cos_stats}
    STATS_OUT.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("table bytes", TABLE_OUT.stat().st_size, "sha", sha[:16], "conds", len(conds))
    print(json.dumps(cos_stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
