#!/usr/bin/env python3
"""measure_v2 B6（方向解剖诊断批）：RP×decision 分量拆解的方向表 + 条件清单。

依据 B5 后的方向几何（abcd 表 5 层拼接余弦）：
  - rp_off/rp_thinking 跨词共享（跨词 cos 0.62–0.82；6 向量共享轴与各词 rp_mean cos 0.90–0.92）
  - decision_off/decision_thinking 词特异（跨词 cos ≈0–0.41）
  - fusion_all（4 格平均）与 rp_mean cos 0.75–0.78（cos² 0.57–0.60）、与 decision_mean cos 0.76–0.81

本批构造 4 个探针方向（layers 9/14/19/24/29，逐层单位化；其余层 0）：
  240 shared_RP_axis        := normalize(mean_{w∈3词, c∈{rp_off,rp_thinking}} v_{w,c})
  241 happy_rp_mean         := normalize(mean(rp_off(happy), rp_thinking(happy)))
  242 happy_decision_mean   := normalize(mean(decision_off(happy), decision_thinking(happy)))
  243 happy_fusion_orth_rp   := normalize(fusion_all(happy) − (fusion_all·shared_RP) shared_RP)
相位反向 −v：244=−240、245=−241、246=−242、247=−243。
随机对照：slots 150/151/152（abcd4，seeds 2026122601/02/03）。
输出：
  - data/generated/emotion171/option4/steer_vectors_loadable_measure_v2_b6.json（draft_diag_measure_v2_b6）
  - data/reports/motivation_v2/etests/measure_v2_b6_conditions.json
  - data/reports/motivation_v2/etests/measure_v2_b6_table_stats.json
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
TABLE_OUT = OPT / "steer_vectors_loadable_measure_v2_b6.json"
ETESTS = ROOT / "data" / "reports" / "motivation_v2" / "etests"
CONDS_OUT = ETESTS / "measure_v2_b6_conditions.json"
STATS_OUT = ETESTS / "measure_v2_b6_table_stats.json"
PREREG = "data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b6.md"
LAYERS = (9, 14, 19, 24, 29)
C = 0.31
DIM = 2048
WORDS = ("angry", "jealous", "happy")
CELL_SLOTS = {
    "angry": {"rp_off": 242, "rp_thinking": 243, "decision_off": 244, "decision_thinking": 245},
    "jealous": {"rp_off": 246, "rp_thinking": 247, "decision_off": 248, "decision_thinking": 249},
    "happy": {"rp_off": 250, "rp_thinking": 251, "decision_off": 252, "decision_thinking": 253},
}
FUSION_SLOT = {"angry": 230, "jealous": 231, "happy": 232}
PROBE_SLOTS = {"shared_rp_axis": 240, "happy_rp_mean": 241, "happy_decision_mean": 242,
               "happy_fusion_orth_rp": 243}
REV_SLOT = {240: 244, 241: 245, 242: 246, 243: 247}
RAND_SEEDS = {2026122601: 150, 2026122602: 151, 2026122603: 152}


def unit(x: np.ndarray) -> np.ndarray:
    """L2 归一化。"""
    return x / max(float(np.linalg.norm(x)), 1e-12)


def cell_dir(abcd: dict, word: str, cell: str, layer: int) -> np.ndarray:
    """取某词某格某层的单位方向。"""
    v = np.asarray(abcd["directions"][str(CELL_SLOTS[word][cell])][str(layer)], dtype=np.float64)
    return unit(v)


def fusion_dir(abcd: dict, word: str, layer: int) -> np.ndarray:
    """取某词 fusion_all 某层的单位方向。"""
    v = np.asarray(abcd["directions"][str(FUSION_SLOT[word])][str(layer)], dtype=np.float64)
    return unit(v)


def main() -> None:
    """构建 B6 表、条件与统计。"""
    t0 = time.time()
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    abcd = json.loads(ABCD_TABLE.read_text(encoding="utf-8"))
    abcd4 = json.loads(ABCD4_TABLE.read_text(encoding="utf-8"))
    zero = [0.0] * DIM
    probes: dict[str, dict[int, np.ndarray]] = {k: {} for k in PROBE_SLOTS}
    cos_meta = {}
    for l in LAYERS:
        rp_all = [cell_dir(abcd, w, c, l) for w in WORDS for c in ("rp_off", "rp_thinking")]
        shared = unit(np.mean(rp_all, axis=0))
        h_rp = unit(np.mean([cell_dir(abcd, "happy", "rp_off", l), cell_dir(abcd, "happy", "rp_thinking", l)], axis=0))
        h_dec = unit(np.mean([cell_dir(abcd, "happy", "decision_off", l),
                              cell_dir(abcd, "happy", "decision_thinking", l)], axis=0))
        h_fus = fusion_dir(abcd, "happy", l)
        resid = h_fus - float(np.dot(h_fus, shared)) * shared
        resid_norm = float(np.linalg.norm(resid))
        h_orth = unit(resid)
        probes["shared_rp_axis"][l] = shared
        probes["happy_rp_mean"][l] = h_rp
        probes["happy_decision_mean"][l] = h_dec
        probes["happy_fusion_orth_rp"][l] = h_orth
        cos_meta[str(l)] = {
            "fusion_cos_shared_rp": round(float(np.dot(h_fus, shared)), 4),
            "fusion_orth_residual_norm": round(resid_norm, 4),
            "fusion_orth_cos_shared_rp": round(float(np.dot(h_orth, shared)), 6),
            "happy_rp_cos_shared": round(float(np.dot(h_rp, shared)), 4),
            "happy_dec_cos_shared": round(float(np.dot(h_dec, shared)), 4),
            "happy_dec_cos_rp": round(float(np.dot(h_dec, h_rp)), 4),
            "happy_fusion_cos_rp": round(float(np.dot(h_fus, h_rp)), 4),
            "happy_fusion_cos_dec": round(float(np.dot(h_fus, h_dec)), 4),
        }
    # 写表：探针 240–243、反向 244–247
    for name, slot in PROBE_SLOTS.items():
        row = {}
        for l in range(1, 40):
            row[str(l)] = (probes[name][l].astype(np.float32).tolist() if l in LAYERS else zero)
        base["directions"][str(slot)] = row
        rev = {k: (-np.asarray(v, dtype=np.float64)).astype(np.float32).tolist() for k, v in row.items()}
        base["directions"][str(REV_SLOT[slot])] = rev
    for seed, slot in RAND_SEEDS.items():
        base["directions"][str(slot)] = abcd4["directions"][str(slot)]
    base["source"] = "measure_v2 B6 direction-dissection probes: shared RP axis / happy RP mean / happy decision mean / happy fusion orthogonalized against shared RP (+reverses+randoms)"
    base["status"] = "draft_diag_measure_v2_b6"
    base["test_only"] = True
    base["warning"] = "measure_v2 B6 方向解剖诊断表（slots 240-247, 150-152），不得用于生产注入"
    base["diag_measure_v2_b6"] = {"layers": list(LAYERS), "c": C, "probe_slots": PROBE_SLOTS,
                                  "reverse_slots": {str(k): v for k, v in REV_SLOT.items()},
                                  "random_slots": {str(k): v for k, v in RAND_SEEDS.items()},
                                  "cos_meta": cos_meta}
    TABLE_OUT.write_text(json.dumps(base, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sha = hashlib.sha256(TABLE_OUT.read_bytes()).hexdigest()
    slot_stats = {}
    for s in list(PROBE_SLOTS.values()) + list(REV_SLOT.values()) + list(RAND_SEEDS.values()):
        row = base["directions"][str(s)]
        nz = sorted(int(l) for l, v in row.items() if any(abs(x) > 1e-9 for x in v))
        slot_stats[str(s)] = {"nonzero_layers": nz}
    for p, v in probes.items():
        row = base["directions"][str(PROBE_SLOTS[p])]
        slot_stats[str(PROBE_SLOTS[p])]["layer_norms"] = {str(l): round(float(np.linalg.norm(np.asarray(row[str(l)]))), 4) for l in LAYERS}
    units = [{"layer": l, "c": C} for l in LAYERS]
    conds = []
    for name, slot in PROBE_SLOTS.items():
        conds.append({"name": f"b6_{name}_multi5_c0.31", "word": "probe", "kind": "diagnostic_probe",
                      "probe_family": name, "a_variant": name, "slot": slot, "c_config": "multi5_c0.31",
                      "units": units})
        conds.append({"name": f"b6_reverse_{name}_multi5_c0.31", "word": "probe", "kind": "reverse_control",
                      "probe_family": name + "_reversed", "a_variant": name + "_reversed", "slot": REV_SLOT[slot],
                      "c_config": "multi5_c0.31", "units": units,
                      "base_condition": f"b6_{name}_multi5_c0.31"})
    for seed, slot in RAND_SEEDS.items():
        conds.append({"name": f"b6_random_s{seed}_multi5_c0.31", "word": f"control_r{seed}",
                      "kind": "random_control", "a_variant": "random_control", "slot": slot,
                      "c_config": "multi5_c0.31", "units": units})
    doc = {"version": "measure_v2_b6_conditions", "prereg": PREREG,
           "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
           "prompts_file": "data/reports/motivation_v2/behavior_prompts_v3.json",
           "layers": list(LAYERS), "c": C, "n_conditions": len(conds), "conditions": conds,
           "baseline_reuse": "measure_v2_b5_raw.json (same prompts_v3/engine/protocol; deterministic greedy; 90 rows)"}
    CONDS_OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stats = {"task": "measure_v2 B6 direction-dissection table", "table_sha256": sha,
             "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
             "abcd_table_sha256": hashlib.sha256(ABCD_TABLE.read_bytes()).hexdigest(),
             "abcd4_table_sha256": hashlib.sha256(ABCD4_TABLE.read_bytes()).hexdigest(),
             "n_conditions": len(conds), "cos_meta": cos_meta, "slot_stats": slot_stats,
             "c": C, "layers": list(LAYERS), "elapsed_s": round(time.time() - t0, 1)}
    STATS_OUT.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[INFO] B6 table sha={sha[:16]} conds={len(conds)} ({time.time()-t0:.1f}s)")
    print("[INFO] cos_meta L19:", json.dumps(cos_meta["19"]))


if __name__ == "__main__":
    main()
