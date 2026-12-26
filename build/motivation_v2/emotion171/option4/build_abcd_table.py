#!/usr/bin/env python3
"""ABCD 联合覆盖实验：由 2×2 的 Q4 同精度 dump 向量构造多层方向与方向表。

* 输入：cot_source_2x2_q4.npz（192×40×2048）、cot_source_2x2_bf16.npz（192×5×2048）、selection.json
* 对 engine layers [9,14,19,24,29]（对应 HF hidden_states [10,15,20,25,30]）分别算
  target−control 配对差均值方向：12 个方向（3 词 × 4 cell）；
* 另构造每个词的两种融合方向：fusion_all（4 cell 平均）与 fusion_dec（decision_off + decision_thinking 平均）；
* BF16 交差核对：逐层报告 cos(Q4方向, BF16方向)；
* 方向表 steer_vectors_loadable_abcd.json：slots 242–253 为 12 个 cell 方向（5 层非零），
  slots 230–235 为 fusion_all / fusion_dec（5 层非零），status=draft_diag_abcd / test_only=true。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
OUT = GEN / "option4"
Q4_NPZ = OUT / "cot_source_2x2_q4.npz"
BF16_NPZ = OUT / "cot_source_2x2_bf16.npz"
SEL_JSON = OUT / "cot_source_2x2" / "selection.json"
BASE_TABLE = GEN / "steer_vectors_loadable.json"
TABLE_OUT = OUT / "steer_vectors_loadable_abcd.json"
DIRS_NPZ = OUT / "abcd_directions.npz"
STATS_JSON = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "abcd_directions_stats.json"
WORDS = ("angry", "jealous", "happy")
CELLS = ("rp_off", "rp_thinking", "decision_off", "decision_thinking")
ENGINE_LAYERS = (9, 14, 19, 24, 29)
EXTRA_Q4_LAYERS = (34, 36, 39)
ALL_TABLE_LAYERS = ENGINE_LAYERS + EXTRA_Q4_LAYERS
HF_LAYERS = (10, 15, 20, 25, 30)
HF_BY_ENGINE = dict(zip(ENGINE_LAYERS, HF_LAYERS))
CELL_SLOT_BASE = {"angry": 242, "jealous": 246, "happy": 250}   # 242..253
FUSION_SLOTS = {"fusion_all": {"angry": 230, "jealous": 231, "happy": 232},
                "fusion_dec": {"angry": 233, "jealous": 234, "happy": 235}}
MIN_PAIRS = 6


def unit(x):
    """L2 归一化（最后一维）。"""
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def directions_for_layer(vec: np.ndarray, words, cells, pair_index, variants):
    """对 [N, D] 逐 (word, cell) 计算 target−control 配对差均值方向。"""
    out = {}
    for w in WORDS:
        for cell in CELLS:
            mask = (words == w) & (cells == cell)
            vecs = vec[mask]
            pidx = pair_index[mask]
            var = variants[mask]
            diffs = []
            for p in range(8):
                it = [k for k in range(len(pidx)) if int(pidx[k]) == p and var[k] == "target"]
                ic = [k for k in range(len(pidx)) if int(pidx[k]) == p and var[k] == "control"]
                if not it or not ic:
                    continue
                diffs.append(vecs[it[0]] - vecs[ic[0]])
            if len(diffs) < MIN_PAIRS:
                out[(w, cell)] = {"direction": None, "valid_pairs": len(diffs)}
                continue
            D = np.stack(diffs)
            md = D.mean(axis=0)
            dr = unit(md)
            cos_each = [float(np.dot(unit(x), dr)) for x in D]
            out[(w, cell)] = {"direction": dr.astype(np.float32), "valid_pairs": len(diffs),
                              "pair_cos_mean": round(float(np.mean(cos_each)), 4),
                              "pair_cos_min": round(float(np.min(cos_each)), 4),
                              "diff_norm": round(float(np.linalg.norm(md)), 4)}
    return out


def main() -> None:
    """计算方向、BF16 核对并写出方向表。"""
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    sel_by_key = {it["key"]: it for it in sel["items"]}
    q4 = np.load(Q4_NPZ, allow_pickle=False)
    bf = np.load(BF16_NPZ, allow_pickle=False)
    qkeys = [str(x) for x in q4["keys"]]
    bkeys = [str(x) for x in bf["keys"]]
    if qkeys != bkeys:
        raise SystemExit("Q4/BF16 keys 顺序不一致")
    words = np.array([str(x) for x in q4["words"]])
    cells = np.array([str(x) for x in q4["cells"]])
    pair_index = np.asarray(q4["pair_index"], dtype="int32")
    variants = np.array([str(x) for x in q4["variants"]])
    valid = np.array([sel_by_key[k]["valid"] for k in qkeys])
    q4v = np.asarray(q4["vectors"], dtype=np.float64)     # [N,40,D]
    bfv = np.asarray(bf["vectors"], dtype=np.float64)     # [N,5,D]
    wv, cv, pv, vv = words[valid], cells[valid], pair_index[valid], variants[valid]
    qv = q4v[valid]
    bv = bfv[valid]

    dirs = {}       # (engine_layer, word, cell) -> unit dir
    stats = {}
    for eng_l in ENGINE_LAYERS:
        hf_l = HF_BY_ENGINE[eng_l]
        hf_idx = list(HF_LAYERS).index(hf_l)
        dq = directions_for_layer(qv[:, eng_l, :], wv, cv, pv, vv)
        db = directions_for_layer(bv[:, hf_idx, :], wv, cv, pv, vv)
        for w in WORDS:
            for cell in CELLS:
                k = f"L{eng_l}:{w}:{cell}"
                a, b = dq[(w, cell)], db[(w, cell)]
                if a["direction"] is None or b["direction"] is None:
                    stats[k] = {"insufficient": True, "q4_pairs": a["valid_pairs"], "bf_pairs": b["valid_pairs"]}
                    continue
                dirs[(eng_l, w, cell)] = a["direction"]
                stats[k] = {"cos_q4_bf16": round(float(np.dot(a["direction"], b["direction"])), 5),
                            "q4_valid_pairs": a["valid_pairs"], "bf_valid_pairs": b["valid_pairs"],
                            "q4_pair_cos_mean": a["pair_cos_mean"], "q4_pair_cos_min": a["pair_cos_min"],
                            "q4_diff_norm": a["diff_norm"], "bf_pair_cos_mean": b["pair_cos_mean"]}
    # 额外晚期层（34/36/39）只用 Q4 同精度方向（BF16 未抓这些层；仅作 C 晚层配置覆盖）
    for l in EXTRA_Q4_LAYERS:
        dq = directions_for_layer(qv[:, l, :], wv, cv, pv, vv)
        for w in WORDS:
            for cell in CELLS:
                k = f"L{l}:{w}:{cell}"
                a = dq[(w, cell)]
                if a["direction"] is None:
                    stats[k] = {"insufficient": True, "q4_pairs": a["valid_pairs"]}
                    continue
                dirs[(l, w, cell)] = a["direction"]
                stats[k] = {"q4_valid_pairs": a["valid_pairs"], "q4_pair_cos_mean": a["pair_cos_mean"],
                            "q4_pair_cos_min": a["pair_cos_min"], "q4_diff_norm": a["diff_norm"],
                            "bf16_cross_check": "not_captured_for_extra_layers"}

    # 层间方向余弦（同词同 cell，19 与其他层）
    cross_layer = {}
    for w in WORDS:
        for cell in CELLS:
            if not all((l, w, cell) in dirs for l in ALL_TABLE_LAYERS):
                continue
            for l in ALL_TABLE_LAYERS:
                if l == 19:
                    continue
                cross_layer[f"L{l}_vs_L19:{w}:{cell}"] = round(
                    float(np.dot(dirs[(l, w, cell)], dirs[(19, w, cell)])), 4)

    # 融合方向（每层先归一化再平均，再归一化）
    fusion = {}
    for w in WORDS:
        for kind, use_cells in (("fusion_all", CELLS), ("fusion_dec", ("decision_off", "decision_thinking"))):
            for l in ALL_TABLE_LAYERS:
                vecs = [unit(dirs[(l, w, c)].astype(np.float64)) for c in use_cells if (l, w, c) in dirs]
                if len(vecs) < 2:
                    continue
                fusion[(l, w, kind)] = unit(np.mean(np.stack(vecs), axis=0)).astype(np.float32)

    # 保存方向数组
    payload = {}
    for l in ALL_TABLE_LAYERS:
        for w in WORDS:
            for cell in CELLS:
                if (l, w, cell) in dirs:
                    payload[f"L{l}:{w}:{cell}"] = dirs[(l, w, cell)]
            for kind in ("fusion_all", "fusion_dec"):
                if (l, w, kind) in fusion:
                    payload[f"L{l}:{w}:{kind}"] = fusion[(l, w, kind)]
    np.savez(DIRS_NPZ, **payload)

    # 方向表
    table = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    zero = [0.0] * 2048
    slots_meta = {}
    for w in WORDS:
        base = CELL_SLOT_BASE[w]
        slots_meta[w] = {}
        for ci, cell in enumerate(CELLS):
            slot = base + ci
            slot_id = str(slot)
            row = {}
            for l in range(1, 40):
                if l in ALL_TABLE_LAYERS and (l, w, cell) in dirs:
                    row[str(l)] = dirs[(l, w, cell)].astype(np.float32).tolist()
                else:
                    row[str(l)] = zero
            table["directions"][slot_id] = row
            slots_meta[w][cell] = slot
    fusion_slots = {}
    for kind, m in FUSION_SLOTS.items():
        fusion_slots[kind] = {}
        for w, slot in m.items():
            row = {}
            for l in range(1, 40):
                if l in ALL_TABLE_LAYERS and (l, w, kind) in fusion:
                    row[str(l)] = fusion[(l, w, kind)].astype(np.float32).tolist()
                else:
                    row[str(l)] = zero
            table["directions"][str(slot)] = row
            fusion_slots[kind][w] = slot
    table["source"] = "ABCD combined pre-registered diagnostic: Q4 same-precision per-layer directions (5 layers) + fusion"
    table["status"] = "draft_diag_abcd"
    table["test_only"] = True
    table["warning"] = "ABCD 联合覆盖诊断专用方向表（slots 230-235, 242-253），不得用于生产注入"
    table["diag_abcd"] = {"words": list(WORDS), "cells": list(CELLS), "engine_layers": list(ENGINE_LAYERS),
                          "hf_layers": list(HF_LAYERS), "slots": slots_meta, "fusion_slots": fusion_slots}
    TABLE_OUT.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sha = hashlib.sha256(TABLE_OUT.read_bytes()).hexdigest()

    # 逐层 gate 摘要
    layer_gate = {}
    for l in ENGINE_LAYERS:
        vals = [stats[f"L{l}:{w}:{c}"]["cos_q4_bf16"] for w in WORDS for c in CELLS
                if not stats[f"L{l}:{w}:{c}"].get("insufficient")]
        layer_gate[f"L{l}"] = {"n": len(vals), "mean": round(float(np.mean(vals)), 5) if vals else None,
                               "min": round(float(np.min(vals)), 5) if vals else None}
    summary = {"task": "ABCD 方向构造（Q4 同精度多层 + 融合）+ BF16 交叉核对",
               "prereg": "data/reports/motivation_v2/etests/diag_preregistration_abcd_v1.md",
               "engine_layers": list(ENGINE_LAYERS), "extra_q4_layers": list(EXTRA_Q4_LAYERS), "hf_layers": list(HF_LAYERS),
               "layer_cos_q4_bf16": layer_gate, "direction_stats": stats,
               "cos_vs_L19_by_layer": cross_layer, "table_sha256": sha,
               "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
               "slots": slots_meta, "fusion_slots": fusion_slots}
    STATS_JSON.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("dirs:", len(payload), "table bytes:", TABLE_OUT.stat().st_size, "sha:", sha[:16])
    print("layer cos Q4↔BF16:", json.dumps(layer_gate, ensure_ascii=False))


if __name__ == "__main__":
    main()
