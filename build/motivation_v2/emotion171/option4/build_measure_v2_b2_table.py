#!/usr/bin/env python3
"""measure_v2 B2 批（同层多方向/多头）：方向表 + 条件清单 + 统计元数据。

候选（同层 2 方向，多头）：
  - slot 230 angry_fusion_all（取自 abcd 表）
  - slot 245 angry_best_decision_thinking（取自 abcd 表）
  每层 layers 9/14/19/24/29 各挂 2 个 unit（各 c=0.2），共 10 unit。
对照：
  - 反向 −v：slot 240 = −230、slot 241 = −245（每层 2 个 unit，各 c=0.2）
  - 随机：3 新种子 2026122621/22/23 → 6 个新随机方向 slot 160–165
          （每种子 2 个方向：160/161、162/163、164/165；每层 2 个 unit 各 c=0.2，匹配 2 方向配置）
输出：
  - data/generated/emotion171/option4/steer_vectors_loadable_measure_v2_b2.json（draft_diag_measure_v2_b2）
  - data/reports/motivation_v2/etests/measure_v2_b2_conditions.json
  - data/reports/motivation_v2/etests/measure_v2_b2_table_stats.json
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
OPT = GEN / "option4"
BASE_TABLE = GEN / "steer_vectors_loadable.json"
ABCD_TABLE = OPT / "steer_vectors_loadable_abcd.json"
TABLE_OUT = OPT / "steer_vectors_loadable_measure_v2_b2.json"
ETESTS = ROOT / "data" / "reports" / "motivation_v2" / "etests"
CONDS_OUT = ETESTS / "measure_v2_b2_conditions.json"
STATS_OUT = ETESTS / "measure_v2_b2_table_stats.json"
PREREG = "data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b2.md"
LAYERS = (9, 14, 19, 24, 29)
SEEDS = (2026122621, 2026122622, 2026122623)


def unit(x: np.ndarray) -> np.ndarray:
    """L2 归一化。"""
    return x / max(float(np.linalg.norm(x)), 1e-12)


def main() -> None:
    """构造 B2 表与条件。"""
    t0 = time.time()
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    abcd = json.loads(ABCD_TABLE.read_text(encoding="utf-8"))
    zero = [0.0] * 2048
    for s in (230, 245):
        base["directions"][str(s)] = abcd["directions"][str(s)]
    # 反向 −v：整行取负
    for src, dst in ((230, 240), (245, 241)):
        base["directions"][str(dst)] = {
            str(l): (-np.asarray(abcd["directions"][str(src)][str(l)], dtype=np.float64)).astype(np.float32).tolist()
            for l in range(1, 40)}
    # 6 个新随机方向（3 种子 × 2 方向）
    rand_slots = {}
    for si, seed in enumerate(SEEDS):
        for k in range(2):
            slot = 160 + si * 2 + k
            rng = np.random.default_rng(seed * 10 + k)
            arr = rng.standard_normal((len(LAYERS), 2048)).astype(np.float64)
            arr = np.stack([unit(v) for v in arr])
            row = {str(l): (arr[LAYERS.index(l)].astype(np.float32).tolist() if l in LAYERS else zero)
                   for l in range(1, 40)}
            base["directions"][str(slot)] = row
            rand_slots.setdefault(str(seed), []).append(slot)
    base["source"] = "measure_v2 B2 batch: multi-head (2 directions per layer) candidate + reverse + 2-dir random controls"
    base["status"] = "draft_diag_measure_v2_b2"
    base["test_only"] = True
    base["warning"] = "measure_v2 B2 同层多方向/多头诊断表（slots 230/245/240/241/160-165），不得用于生产注入"
    base["diag_measure_v2_b2"] = {"layers": list(LAYERS), "cand_slots": [230, 245], "reverse_slots": {"240": "-230", "241": "-245"},
                                  "random_slots": rand_slots, "seeds": list(SEEDS)}
    TABLE_OUT.write_text(json.dumps(base, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sha = hashlib.sha256(TABLE_OUT.read_bytes()).hexdigest()
    slot_stats = {}
    for s in (230, 245, 240, 241, 160, 161, 162, 163, 164, 165):
        row = base["directions"][str(s)]
        nz = sorted(int(l) for l, v in row.items() if any(abs(x) > 1e-9 for x in v))
        slot_stats[str(s)] = {"nonzero_layers": nz}
    for src, dst in ((230, 240), (245, 241)):
        a = np.asarray(abcd["directions"][str(src)]["9"], dtype=np.float64)
        b = np.asarray(base["directions"][str(dst)]["9"], dtype=np.float64)
        slot_stats[f"reverse_check_{dst}"] = {"max_abs_sum": float(np.max(np.abs(a + b))),
                                              "cos": float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))}

    def two_dir_units(slots: list[int], c: float) -> list[dict]:
        return [{"layer": l, "c": c, "slot": s, "g": 1.0} for l in LAYERS for s in slots]

    cand = "b2_angry_fusion_all+best_decision_thinking_multi5_c0.2"
    conds = [
        {"name": cand, "word": "angry", "kind": "emotion_candidate", "a_variant": "multi_head_2dir",
         "slot": 230, "c_config": "multi5_2dir_c0.2", "units": two_dir_units([230, 245], 0.2)},
        {"name": f"reverse_{cand}", "word": "angry", "kind": "reverse_control",
         "a_variant": "multi_head_2dir_reversed", "slot": 240, "c_config": "multi5_2dir_c0.2",
         "units": two_dir_units([240, 241], 0.2), "base_condition": cand},
    ]
    for seed in SEEDS:
        slots = rand_slots[str(seed)]
        conds.append({"name": f"random_s{seed}_multi5_2dir_c0.2", "word": f"control_r{seed}",
                      "kind": "random_control", "a_variant": "random_control_2dir", "slot": slots[0],
                      "c_config": "multi5_2dir_c0.2", "units": two_dir_units(slots, 0.2)})
    doc = {"version": "measure_v2_b2_conditions", "prereg": PREREG,
           "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
           "layers": list(LAYERS), "n_conditions": len(conds), "conditions": conds,
           "baseline_reuse": "measure_v2_a_raw_s0of2.json (A 批新 baseline，同协议)"}
    CONDS_OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stats = {"task": "measure_v2 B2 merged table", "table_sha256": sha,
             "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
             "abcd_table_sha256": hashlib.sha256(ABCD_TABLE.read_bytes()).hexdigest(),
             "n_conditions": len(conds), "slot_stats": slot_stats, "seeds": list(SEEDS),
             "elapsed_s": round(time.time() - t0, 1)}
    STATS_OUT.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[INFO] B2 table sha={sha[:16]} size={TABLE_OUT.stat().st_size} conds={len(conds)} ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
