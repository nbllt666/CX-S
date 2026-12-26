#!/usr/bin/env python3
"""ABCD v4（Stage 4 诊断复制）：多随机方向零假设对照（5 种子 × L19_c0.3 / multi5_c0.5）。

用于估计“任意扰动”造成的通用行为偏移分布（回应 GN-004 W-2：随机对照仅 2 条件/单种子）。
不改变 Q2-A 判据；诊断条件不作为情绪方向成功；表 status=draft_diag_abcd4 / test_only=true。
slots 150–154（每 seed 一个 slot；layers 9/14/19/24/29 随机单位向量）。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
BASE_TABLE = GEN / "steer_vectors_loadable.json"
TABLE_OUT = GEN / "option4" / "steer_vectors_loadable_abcd4.json"
CONDS_OUT = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "abcd_conditions_v4.json"
STATS_OUT = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "abcd4_random_stats.json"
LAYERS = (9, 14, 19, 24, 29)
SEEDS = [2026122601, 2026122602, 2026122603, 2026122604, 2026122605]


def unit(x):
    """L2 归一化。"""
    return x / max(float(np.linalg.norm(x)), 1e-12)


def main() -> None:
    """写表、条件与元数据。"""
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    zero = [0.0] * 2048
    slots = {}
    for si, seed in enumerate(SEEDS):
        slot = 150 + si
        rng = np.random.default_rng(seed)
        arr = rng.standard_normal((len(LAYERS), 2048)).astype(np.float64)
        arr = np.stack([unit(v) for v in arr])
        row = {}
        for l in range(1, 40):
            if l in LAYERS:
                row[str(l)] = arr[LAYERS.index(l)].astype(np.float32).tolist()
            else:
                row[str(l)] = zero
        base["directions"][str(slot)] = row
        slots[str(seed)] = slot
    base["source"] = "ABCD v4 diagnostic replication: 5 random unit directions (multi-layer) for null calibration"
    base["status"] = "draft_diag_abcd4"
    base["test_only"] = True
    base["warning"] = "ABCD v4 随机方向诊断对照表（slots 150-154），不得用于生产注入"
    base["diag_abcd4"] = {"seeds": SEEDS, "slots": slots, "layers": list(LAYERS)}
    TABLE_OUT.write_text(json.dumps(base, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sha = hashlib.sha256(TABLE_OUT.read_bytes()).hexdigest()
    c_multi = [{"layer": l, "c": 0.5} for l in LAYERS]
    conds = []
    for seed in SEEDS:
        slot = slots[str(seed)]
        conds.append({"name": f"random_s{seed}_L19_c0.3", "word": f"control_r{seed}", "a_variant": "random_control",
                      "slot": slot, "c_config": "L19_c0.3", "units": [{"layer": 19, "c": 0.3}]})
        conds.append({"name": f"random_s{seed}_multi5_c0.5", "word": f"control_r{seed}", "a_variant": "random_control",
                      "slot": slot, "c_config": "multi5_c0.5", "units": c_multi})
    doc = {"version": "abcd_conditions_v4", "prereg": "data/reports/motivation_v2/etests/diag_preregistration_abcd_v4.md",
           "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"), "layers": list(LAYERS),
           "n_conditions": len(conds), "conditions": conds}
    CONDS_OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    STATS_OUT.write_text(json.dumps({"task": "ABCD v4 random-direction null calibration", "seeds": SEEDS,
                                     "slots": slots, "table_sha256": sha,
                                     "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
                                     "n_conditions": len(conds)}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("table", TABLE_OUT.stat().st_size, "sha", sha[:16], "conds", len(conds))


if __name__ == "__main__":
    main()
