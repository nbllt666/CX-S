#!/usr/bin/env python3
"""measure_v2 B4（B3 prefill 线索确认批）：方向表 + 条件清单 + stats。

- 词：angry(230)/jealous(231)/happy(232) 的 fusion_all（取自 abcd 表），layers 9/14/19/24/29，c=0.30，g=1.0。
- 反向 −v：slot 236=−230、237=−231、238=−232（每词一条，同层同 c）。
- 随机：seeds 2026122601/02/03 → slots 150/151/152（取自 abcd4 表，与 A/B1/B2/B3 同随机种子清单），c=0.30。
- 强度上限：c=0.30 使每层 alpha_abs = c·h_norm = 2.05–2.66σ ≤ 2.8σ 上限（calib: 3σ/h_norm = 0.339–0.439；c=0.40 在层 9/19/29 会 3.17–3.54σ 触 clamp，故不用统一 0.40）。
输出：
  - data/generated/emotion171/option4/steer_vectors_loadable_measure_v2_b4.json（draft_diag_measure_v2_b4）
  - data/reports/motivation_v2/etests/measure_v2_b4_conditions.json
  - data/reports/motivation_v2/etests/measure_v2_b4_table_stats.json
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
ABCD4_TABLE = OPT / "steer_vectors_loadable_abcd4.json"
TABLE_OUT = OPT / "steer_vectors_loadable_measure_v2_b4.json"
ETESTS = ROOT / "data" / "reports" / "motivation_v2" / "etests"
CONDS_OUT = ETESTS / "measure_v2_b4_conditions.json"
STATS_OUT = ETESTS / "measure_v2_b4_table_stats.json"
PREREG = "data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b4.md"
LAYERS = (9, 14, 19, 24, 29)
C = 0.30
WORDS = {"angry": 230, "jealous": 231, "happy": 232}
REV = {230: 236, 231: 237, 232: 238}
RAND_SEEDS = {2026122601: 150, 2026122602: 151, 2026122603: 152}


def main() -> None:
    """构建表、条件与统计元数据。"""
    t0 = time.time()
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    abcd = json.loads(ABCD_TABLE.read_text(encoding="utf-8"))
    abcd4 = json.loads(ABCD4_TABLE.read_text(encoding="utf-8"))
    for s in WORDS.values():
        base["directions"][str(s)] = abcd["directions"][str(s)]
    for src, dst in REV.items():
        base["directions"][str(dst)] = {
            str(l): (-np.asarray(abcd["directions"][str(src)][str(l)], dtype=np.float64)).astype(np.float32).tolist()
            for l in range(1, 40)}
    for seed, slot in RAND_SEEDS.items():
        base["directions"][str(slot)] = abcd4["directions"][str(slot)]
    base["source"] = "measure_v2 B4 confirmation: 3 word fusion_all + reverses + 3 random seeds (prefill engine)"
    base["status"] = "draft_diag_measure_v2_b4"
    base["test_only"] = True
    base["warning"] = "measure_v2 B4 确认批诊断表（slots 230/231/232/236/237/238/150-152），不得用于生产注入"
    base["diag_measure_v2_b4"] = {"layers": list(LAYERS), "c": C, "words": WORDS,
                                  "reverse_slots": {str(k): f"-{k}" for k in REV},
                                  "random_slots": {str(k): v for k, v in RAND_SEEDS.items()}}
    TABLE_OUT.write_text(json.dumps(base, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sha = hashlib.sha256(TABLE_OUT.read_bytes()).hexdigest()
    slot_stats = {}
    for s in list(WORDS.values()) + list(REV.values()) + list(RAND_SEEDS.values()):
        row = base["directions"][str(s)]
        nz = sorted(int(l) for l, v in row.items() if any(abs(x) > 1e-9 for x in v))
        slot_stats[str(s)] = {"nonzero_layers": nz}
    for src, dst in REV.items():
        a = np.asarray(abcd["directions"][str(src)]["9"], dtype=np.float64)
        b = np.asarray(base["directions"][str(dst)]["9"], dtype=np.float64)
        slot_stats[f"reverse_check_{dst}"] = {"max_abs_sum": float(np.max(np.abs(a + b))),
                                              "cos": float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))}
    units = [{"layer": l, "c": C} for l in LAYERS]
    conds = []
    for w, s in WORDS.items():
        cand = f"b4_{w}_fusion_all_multi5_c0.3"
        conds.append({"name": cand, "word": w, "kind": "emotion_candidate", "a_variant": "fusion_all",
                      "slot": s, "c_config": "multi5_c0.3", "units": units})
        conds.append({"name": f"b4_reverse_{w}_fusion_all_multi5_c0.3", "word": w, "kind": "reverse_control",
                      "a_variant": "fusion_all_reversed", "slot": REV[s], "c_config": "multi5_c0.3",
                      "units": units, "base_condition": cand})
    for seed, slot in RAND_SEEDS.items():
        conds.append({"name": f"b4_random_s{seed}_multi5_c0.3", "word": f"control_r{seed}",
                      "kind": "random_control", "a_variant": "random_control", "slot": slot,
                      "c_config": "multi5_c0.3", "units": units})
    doc = {"version": "measure_v2_b4_conditions", "prereg": PREREG,
           "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
           "prompts_file": "data/reports/motivation_v2/behavior_prompts_v2.json",
           "layers": list(LAYERS), "n_conditions": len(conds), "conditions": conds,
           "baseline_note": "本批在新引擎上重新生成 45 prompt baseline（R_base=1）；前 30 条 tokens 须与 A 批 baseline 逐 token 一致"}
    CONDS_OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stats = {"task": "measure_v2 B4 merged table", "table_sha256": sha,
             "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
             "abcd_table_sha256": hashlib.sha256(ABCD_TABLE.read_bytes()).hexdigest(),
             "abcd4_table_sha256": hashlib.sha256(ABCD4_TABLE.read_bytes()).hexdigest(),
             "n_conditions": len(conds), "slot_stats": slot_stats, "c": C, "layers": list(LAYERS),
             "elapsed_s": round(time.time() - t0, 1)}
    STATS_OUT.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[INFO] B4 table sha={sha[:16]} size={TABLE_OUT.stat().st_size} conds={len(conds)} ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
