#!/usr/bin/env python3
"""ABCD v2（Stage 2）：从现有 2×2 Q4 dump 构造替代 A 聚合方向 + 诊断对照 + 条件清单。

A 聚合模式（每层 engine 9/14/19/24/29）：
  last1         : 提取段最后一个内容 token（selection[-1]）
  tailslice32   : 提取段最后 32 个内容 token
  alltokens     : 提取段全部非特殊 token（不做 content/stopword 过滤）
  topnorm10     : 提取段按 L19 残差范数 top-10 内容 token
  以上四模式对 4 个 cell（rp_off/rp_thinking/decision_off/decision_thinking）逐层单位方向平均融合（fusion），
  即 A=聚合方式×四 cell 融合；C 统一 multi5_c0.5（layers 9/14/19/24/29，每层 c=0.5）。
  prompt_last_decision : real_decision off 序列最后一个 prompt token 的残差方向（target−control）。
诊断：
  control_random（1 个随机单位方向）在 L19_c0.3 与 multi5_c0.5 下各 1 条件；
  reverse_fusion_{word}（fusion_all 方向取负）在 multi5_c0.5 下 3 条件。
输出：steer_vectors_loadable_abcd2.json、abcd_conditions_v2.json、abcd2_directions_stats.json。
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
OUT = ROOT / "data" / "generated" / "emotion171" / "option4"
GEN_DIR = OUT / "cot_source_2x2"
DUMP_DIR = OUT / "q4_dump_2x2"
BASE_TABLE = ROOT / "data" / "generated" / "emotion171" / "steer_vectors_loadable.json"
D1_TABLE = OUT / "steer_vectors_loadable_abcd.json"
TABLE_OUT = OUT / "steer_vectors_loadable_abcd2.json"
CONDS_OUT = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "abcd_conditions_v2.json"
STATS_OUT = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "abcd2_directions_stats.json"
VECS_OUT = OUT / "abcd2_vectors.npz"
WORDS = ("angry", "jealous", "happy")
CELLS = ("rp_off", "rp_thinking", "decision_off", "decision_thinking")
ENGINE_LAYERS = (9, 14, 19, 24, 29)
MODES = ("last1", "tailslice32", "alltokens", "topnorm10")
SLOTS_FUSION = {m: {w: 100 + mi * 3 + wi for wi, w in enumerate(WORDS)} for mi, m in enumerate(MODES)}
SLOTS_PROMPT_LAST = {"decision": {w: 112 + wi for wi, w in enumerate(WORDS)}}
SLOT_RANDOM = 115
SLOTS_REVERSE = {w: 116 + wi for wi, w in enumerate(WORDS)}
THINK_START, THINK_END = 248068, 248069


def unit(x):
    """L2 归一化。"""
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def main() -> None:
    """主流程。"""
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(str(ROOT / "data" / "models" / "tokenizer_qwen36"))
    specials = set(int(x) for x in tok.all_special_ids) | {THINK_START, THINK_END}
    gen = json.loads((GEN_DIR / "generated.json").read_text(encoding="utf-8"))
    sel = json.loads((GEN_DIR / "selection.json").read_text(encoding="utf-8"))
    sel_by_key = {it["key"]: it for it in sel["items"]}
    recs = gen["records"]
    # 预计算每个记录各模式的全局位置
    pos_by_mode: dict[str, dict[str, list[int]]] = {m: {} for m in MODES}
    pos_by_mode["prompt_last"] = {}
    for r in recs:
        key = r["key"]; pids = r["prompt_ids"]; gids = r["gen_ids"]; end = r.get("think_end_pos_in_gen")
        selpos = sel_by_key[key]["selected_positions"]
        pos_by_mode["last1"][key] = selpos[-1:] if selpos else []
        pos_by_mode["tailslice32"][key] = selpos[-32:] if selpos else []
        if r["cot_mode"] == "off":
            a = (end + 1) if end is not None else 0; b = len(gids)
        else:
            a = 0; b = end if end is not None else len(gids)
            if b > 0 and gids[0] == THINK_START:
                a = 1
        allpos = [len(pids) + a + k for k in range(b - a) if gids[a + k] not in specials]
        pos_by_mode["alltokens"][key] = allpos
        pos_by_mode["prompt_last"][key] = [len(pids) - 1] if pids else []

    # 逐 probe 读取 dump；计算各模式 5 层均值向量
    all_modes = list(MODES) + ["prompt_last"]
    vecs: dict[str, dict[str, np.ndarray]] = {m: {} for m in all_modes}
    t0 = time.time()
    for i, r in enumerate(recs):
        key = r["key"]
        meta = json.loads((DUMP_DIR / f"{key}.json").read_text(encoding="utf-8"))
        T = int(meta["tokens"])
        arr = np.memmap(str(DUMP_DIR / f"{key}.bin"), dtype="float32", mode="r", shape=(40, T, 2048))
        selpos = pos_by_mode["topnorm10"].get(key)
        # topnorm10 需要按 L19 范数从 selection 中选 top10
        base_sel = sel_by_key[key]["selected_positions"]
        if base_sel:
            norms = np.linalg.norm(np.asarray(arr[19, base_sel, :], dtype=np.float32), axis=1)
            order = np.argsort(-norms)[:10]
            pos_by_mode["topnorm10"][key] = [base_sel[j] for j in sorted(order.tolist())]
        else:
            pos_by_mode["topnorm10"][key] = []
        for m in all_modes:
            pos = pos_by_mode[m].get(key) or []
            if not pos:
                vecs[m][key] = np.zeros((len(ENGINE_LAYERS), 2048), dtype=np.float32)
                continue
            v = np.stack([np.asarray(arr[l, pos, :], dtype=np.float32).mean(axis=0) for l in ENGINE_LAYERS])
            vecs[m][key] = v.astype(np.float32)
        del arr
        if (i + 1) % 24 == 0 or i + 1 == len(recs):
            print(f"[{time.strftime('%H:%M:%S')}] read {i+1}/{len(recs)} ({time.time()-t0:.1f}s)", flush=True)

    # 组织记录索引
    meta_rows = [(r["word"], r["source"], r["cot_mode"], r["pair_index"], r["variant"], r["key"]) for r in recs]
    def cell_of(source: str, cot: str) -> str:
        return ("rp" if source == "rp_story" else "decision") + "_" + cot

    def direction_of(mode: str, cell: str, word: str, layer_idx: int):
        """按 target−control 配对差均值计算单位方向；返回 (dir, valid_pairs, pair_cos_mean)。"""
        diffs = []
        selmap = {}
        for w, src, cot, pi, var, key in meta_rows:
            if w != word or cell_of(src, cot) != cell:
                continue
            v = vecs[mode][key][layer_idx].astype(np.float64)
            selmap[(pi, var)] = v
        for pi in range(8):
            if (pi, "target") in selmap and (pi, "control") in selmap:
                diffs.append(selmap[(pi, "target")] - selmap[(pi, "control")])
        if len(diffs) < 6:
            return None, len(diffs), None
        D = np.stack(diffs); md = D.mean(axis=0); dr = unit(md)
        cos_each = [float(np.dot(unit(d), dr)) for d in D]
        return dr.astype(np.float32), len(diffs), round(float(np.mean(cos_each)), 4)

    # 计算方向与融合
    dirs_fused: dict[str, dict[str, np.ndarray]] = {m: {} for m in MODES}  # mode -> word -> [5,2048]
    stats = {}
    for mi, m in enumerate(MODES):
        for word in WORDS:
            per_layer = []
            for li, l in enumerate(ENGINE_LAYERS):
                cells_dirs = []
                for cell in CELLS:
                    d, npairs, pc = direction_of(m, cell, word, li)
                    k = f"{m}:L{l}:{word}:{cell}"
                    stats[k] = {"valid_pairs": npairs, "pair_cos_mean": pc, "insufficient": d is None}
                    if d is not None:
                        cells_dirs.append(unit(d.astype(np.float64)))
                if len(cells_dirs) >= 2:
                    per_layer.append(unit(np.mean(np.stack(cells_dirs), axis=0)).astype(np.float32))
                else:
                    per_layer.append(np.zeros(2048, dtype=np.float32))
            dirs_fused[m][word] = np.stack(per_layer)
            stats[f"fused:{m}:{word}"] = {"layers": list(ENGINE_LAYERS),
                                           "pair_cos_means": [stats[f"{m}:L{l}:{word}:{c}"]["pair_cos_mean"]
                                                              for l in ENGINE_LAYERS for c in CELLS][:5]}
    # prompt_last_decision: cell decision_off，仅 prompt 最后一 token
    pl: dict[str, np.ndarray] = {}
    for word in WORDS:
        per_layer = []
        for li, l in enumerate(ENGINE_LAYERS):
            d, npairs, pc = direction_of("prompt_last", "decision_off", word, li)
            stats[f"prompt_last_decision:L{l}:{word}"] = {"valid_pairs": npairs, "pair_cos_mean": pc,
                                                          "insufficient": d is None}
            per_layer.append(unit(d.astype(np.float64)).astype(np.float32) if d is not None else np.zeros(2048, dtype=np.float32))
        pl[word] = np.stack(per_layer)
    # 保存向量
    payload = {}
    for m in MODES:
        for word in WORDS:
            payload[f"{m}:{word}"] = dirs_fused[m][word]
    for word in WORDS:
        payload[f"prompt_last_decision:{word}"] = pl[word]
    np.savez(VECS_OUT, **payload)

    # 构建表
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    zero = [0.0] * 2048
    def set_slot(slot: int, arr5: np.ndarray):
        row = {}
        for l in range(1, 40):
            if l in ENGINE_LAYERS:
                li = ENGINE_LAYERS.index(l)
                row[str(l)] = arr5[li].astype(np.float32).tolist()
            else:
                row[str(l)] = zero
        base["directions"][str(slot)] = row

    for m in MODES:
        for word in WORDS:
            set_slot(SLOTS_FUSION[m][word], dirs_fused[m][word])
    for word in WORDS:
        set_slot(SLOTS_PROMPT_LAST["decision"][word], pl[word])
    rng = np.random.default_rng(20261226)
    rnd = rng.standard_normal((len(ENGINE_LAYERS), 2048)).astype(np.float32)
    rnd = unit(rnd.astype(np.float64)).astype(np.float32)
    set_slot(SLOT_RANDOM, rnd)
    # 反向：取 ABCD v1 表 fusion_all 的 5 层向量取负
    t1 = json.loads(D1_TABLE.read_text(encoding="utf-8"))
    for word in WORDS:
        src_slot = str(t1["diag_abcd"]["fusion_slots"]["fusion_all"][word])
        arr5 = np.stack([np.asarray(t1["directions"][src_slot][str(l)], dtype=np.float32) for l in ENGINE_LAYERS])
        set_slot(SLOTS_REVERSE[word], (-arr5).astype(np.float32))
    base["source"] = "ABCD v2 Stage2: alternative A aggregations (last1/tailslice32/alltokens/topnorm10 fusion) + prompt_last_decision + random/reverse controls"
    base["status"] = "draft_diag_abcd2"
    base["test_only"] = True
    base["warning"] = "ABCD v2 Stage2 诊断专用表（slots 100-118），不得用于生产注入"
    base["diag_abcd2"] = {"words": list(WORDS), "layers": list(ENGINE_LAYERS), "slots_fusion": SLOTS_FUSION,
                          "slots_prompt_last_decision": SLOTS_PROMPT_LAST["decision"], "slot_random": SLOT_RANDOM,
                          "slots_reverse": SLOTS_REVERSE}
    TABLE_OUT.write_text(json.dumps(base, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sha = hashlib.sha256(TABLE_OUT.read_bytes()).hexdigest()

    # 条件清单：20 条件
    c_multi = [{"layer": l, "c": 0.5} for l in ENGINE_LAYERS]
    conds = []
    for word in WORDS:
        for m in MODES:
            conds.append({"name": f"{word}_{m}_multi5_c0.5", "word": word, "a_variant": f"agg_{m}",
                          "slot": SLOTS_FUSION[m][word], "c_config": "multi5_c0.5", "units": c_multi})
        conds.append({"name": f"{word}_prompt_last_decision_multi5_c0.5", "word": word, "a_variant": "prompt_last_decision",
                      "slot": SLOTS_PROMPT_LAST["decision"][word], "c_config": "multi5_c0.5", "units": c_multi})
    conds.append({"name": "control_random_L19_c0.3", "word": "control", "a_variant": "random_control",
                  "slot": SLOT_RANDOM, "c_config": "L19_c0.3", "units": [{"layer": 19, "c": 0.3}]})
    conds.append({"name": "control_random_multi5_c0.5", "word": "control", "a_variant": "random_control",
                  "slot": SLOT_RANDOM, "c_config": "multi5_c0.5", "units": c_multi})
    for word in WORDS:
        conds.append({"name": f"reverse_fusion_{word}_multi5_c0.5", "word": f"reverse_{word}", "a_variant": "reverse_control",
                      "slot": SLOTS_REVERSE[word], "c_config": "multi5_c0.5", "units": c_multi})
    doc = {"version": "abcd_conditions_v2", "prereg": "data/reports/motivation_v2/etests/diag_preregistration_abcd_v2.md",
           "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"), "layers": list(ENGINE_LAYERS),
           "n_conditions": len(conds), "conditions": conds}
    CONDS_OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stats_doc = {"task": "ABCD v2 Stage2 alternative A directions + controls", "table_sha256": sha,
                 "table": str(TABLE_OUT.relative_to(ROOT)).replace("\\", "/"),
                 "conditions": str(CONDS_OUT.relative_to(ROOT)).replace("\\", "/"),
                 "n_conditions": len(conds), "slots": {"fusion": SLOTS_FUSION, "prompt_last_decision": SLOTS_PROMPT_LAST["decision"],
                                                        "random": SLOT_RANDOM, "reverse": SLOTS_REVERSE},
                 "direction_stats": stats}
    STATS_OUT.write_text(json.dumps(stats_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("table", TABLE_OUT.stat().st_size, "sha", sha[:16], "conds", len(conds), "elapsed", round(time.time()-t0, 1))


if __name__ == "__main__":
    main()
