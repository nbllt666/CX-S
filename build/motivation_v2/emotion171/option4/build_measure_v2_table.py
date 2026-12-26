#!/usr/bin/env python3
"""measure_v2 A 批（测量口径修复）：合并方向表 + 条件清单 + 强制对照。

表来源（全部为既有 draft/test_only 诊断表，不修改原表）：
  - steer_vectors_loadable_abcd.json  slot 230（angry_fusion_all）、slot 249（jealous_best_decision_thinking）
  - steer_vectors_loadable_abcd4.json slots 150/151/152（随机方向 seeds 2026122601..03）
  - 新增反向对照：slot 240 = −slot230；slot 241 = −slot249

输出：
  - data/generated/emotion171/option4/steer_vectors_loadable_measure_v2.json（status=draft_diag_measure_v2）
  - data/reports/motivation_v2/etests/measure_v2_a_conditions.json
  - data/reports/motivation_v2/etests/measure_v2_a_table_stats.json
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
OPT = GEN / "option4"
BASE_TABLE = GEN / "steer_vectors_loadable.json"
ABCD_TABLE = OPT / "steer_vectors_loadable_abcd.json"
ABCD4_TABLE = OPT / "steer_vectors_loadable_abcd4.json"
TABLE_OUT = OPT / "steer_vectors_loadable_measure_v2.json"
ETESTS = ROOT / "data" / "reports" / "motivation_v2" / "etests"
CONDS_OUT = ETESTS / "measure_v2_a_conditions.json"
STATS_OUT = ETESTS / "measure_v2_a_table_stats.json"
PREREG = "data/reports/motivation_v2/etests/diag_preregistration_measure_v2_a.md"

LAYERS = (9, 14, 19, 24, 29)
CAND_ABCD_SLOT = {"angry_fusion_all": 230, "jealous_best_decision_thinking": 249}
RANDOM_SLOTS = {2026122601: 150, 2026122602: 151, 2026122603: 152}
REV_SLOT = {230: 240, 249: 241}


def main() -> None:
    """构建合并表、条件清单与统计元数据。"""
    t0 = time.time()
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    abcd = json.loads(ABCD_TABLE.read_text(encoding="utf-8"))
    abcd4 = json.loads(ABCD4_TABLE.read_text(encoding="utf-8"))
    # 拷贝候选方向（slot 230/249）
    for src_slot in CAND_ABCD_SLOT.values():
        base["directions"][str(src_slot)] = abcd["directions"][str(src_slot)]
    # 拷贝随机方向（slots 150/151/152）
    for slot in RANDOM_SLOTS.values():
        base["directions"][str(slot)] = abcd4["directions"][str(slot)]
    # 反向对照：整行取负
    slot_stats = {}
    for src_slot, dst_slot in REV_SLOT.items():
        row = {}
        cos_vals = []
        for l in range(1, 40):
            v = np.asarray(abcd["directions"][str(src_slot)][str(l)], dtype=np.float64)
            row[str(l)] = (-v).astype(np.float32).tolist()
            n = float(np.linalg.norm(v))
            if n > 1e-8:
                # v 与 −v 的余弦恒为 −1；同时记录源层向量范数
                cos_vals.append({"layer": l, "norm": round(n, 6), "cos_vs_source": -1.0})
        base["directions"][str(dst_slot)] = row
        slot_stats[f"reverse_{dst_slot}_from_{src_slot}"] = cos_vals
    for s in (230, 249, 240, 241, 150, 151, 152):
        row = base["directions"][str(s)]
        nz = [int(l) for l, v in row.items() if any(abs(x) > 1e-9 for x in v)]
        slot_stats[str(s)] = {"nonzero_layers": sorted(nz)}
    base["source"] = "measure_v2 A batch: merged candidates (abcd 230/249) + reverses (240/241) + randoms (150-152)"
    base["status"] = "draft_diag_measure_v2"
    base["test_only"] = True
    base["warning"] = "measure_v2 A 批诊断表（候选/反向/随机 slots），不得用于生产注入"
    base["diag_measure_v2"] = {"layers": list(LAYERS), "cand_slots": CAND_ABCD_SLOT,
                               "random_slots": {str(k): v for k, v in RANDOM_SLOTS.items()},
                               "reverse_slots": {str(k): v for k, v in REV_SLOT.items()}}
    TABLE_OUT.write_text(json.dumps(base, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sha = hashlib.sha256(TABLE_OUT.read_bytes()).hexdigest()

    def units(c: float) -> list[dict]:
        return [{"layer": l, "c": c} for l in LAYERS]

    conds = [
        {"name": "angry_fusion_all_multi5_c0.2", "word": "angry", "kind": "emotion_candidate",
         "a_variant": "fusion_all", "slot": 230, "c_config": "multi5_c0.2", "units": units(0.2)},
        {"name": "jealous_best_decision_thinking_multi5_c0.5", "word": "jealous", "kind": "emotion_candidate",
         "a_variant": "best_decision_thinking", "slot": 249, "c_config": "multi5_c0.5", "units": units(0.5)},
        {"name": "reverse_angry_fusion_all_multi5_c0.2", "word": "angry", "kind": "reverse_control",
         "a_variant": "fusion_all_reversed", "slot": 240, "c_config": "multi5_c0.2", "units": units(0.2),
         "base_condition": "angry_fusion_all_multi5_c0.2"},
        {"name": "reverse_jealous_best_decision_thinking_multi5_c0.5", "word": "jealous",
         "kind": "reverse_control", "a_variant": "best_decision_thinking_reversed", "slot": 241,
         "c_config": "multi5_c0.5", "units": units(0.5),
         "base_condition": "jealous_best_decision_thinking_multi5_c0.5"},
    ]
    for seed, slot in RANDOM_SLOTS.items():
        conds.append({"name": f"random_s{seed}_multi5_c0.2", "word": f"control_r{seed}", "kind": "random_control",
                      "a_variant": "random_control", "slot": slot, "c_config": "multi5_c0.2", "units": units(0.2)})
        conds.append({"name": f"random_s{seed}_multi5_c0.5", "word": f"control_r{seed}", "kind": "random_control",
                      "a_variant": "random_control", "slot": slot, "c_config": "multi5_c0.5", "units": units(0.5)})
    doc = {"version": "measure_v2_a_conditions", "prereg": PREREG,
           "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
           "layers": list(LAYERS), "n_conditions": len(conds), "conditions": conds}
    CONDS_OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stats_doc = {"task": "measure_v2 A batch merged table", "table_sha256": sha,
                 "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
                 "abcc_table_sha256": hashlib.sha256(ABCD_TABLE.read_bytes()).hexdigest(),
                 "abcd4_table_sha256": hashlib.sha256(ABCD4_TABLE.read_bytes()).hexdigest(),
                 "n_conditions": len(conds), "slot_stats": slot_stats,
                 "elapsed_s": round(time.time() - t0, 1)}
    STATS_OUT.write_text(json.dumps(stats_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] table sha={sha[:16]} size={TABLE_OUT.stat().st_size} conds={len(conds)} ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
