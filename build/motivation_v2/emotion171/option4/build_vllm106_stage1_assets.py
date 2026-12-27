#!/usr/bin/env python3
"""构建 vLLM W4A16 106 方向两阶段行为筛查的 Stage1 派生资产（确定性、可复核）。

产物（均落 data/ 下，不动 public/ 与原始 106 表）：
  1. data/reports/motivation_v2/behavior_prompts_v3_s30.json   Stage1 n=30（每类 10）
  2. data/reports/motivation_v2/behavior_prompts_v3_s60.json   Stage2 held-out n=60（每类 20）
  3. data/generated/emotion171/option4/steer_vectors_loadable_full106_random3_vllm_w4a16.json
        vLLM full106 表副本 + 随机对照 slots 150/151/152（逐值取自 b4 表，未改候选 0..105）
  4. data/reports/motivation_v2/etests/measure_v2_vllm106_stage1_conditions.json  109 注入条件
  5. data/reports/motivation_v2/etests/measure_v2_vllm106_stage1_assets_stats.json  核验统计

分割规则（预注册）：按类别 life/work/social，分别按
sha256(f"vllm106-split-20261227:{prompt_id}") 升序排序，前 10 入 s30、后 20 入 s60；
两集合保持 v3 原始相对顺序。全 90 条均来自 behavior_prompts_v3.json，不新增/改写文本。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
V3_PATH = ROOT / "data" / "reports" / "motivation_v2" / "behavior_prompts_v3.json"
S30_PATH = ROOT / "data" / "reports" / "motivation_v2" / "behavior_prompts_v3_s30.json"
S60_PATH = ROOT / "data" / "reports" / "motivation_v2" / "behavior_prompts_v3_s60.json"
VLLM_TABLE = ROOT / "data" / "generated" / "emotion171" / "option4" / "steer_vectors_loadable_full106_contrast_multi_vllm_w4a16.json"
B4_TABLE = ROOT / "data" / "generated" / "emotion171" / "option4" / "steer_vectors_loadable_measure_v2_b4.json"
DERIVED_TABLE = ROOT / "data" / "generated" / "emotion171" / "option4" / "steer_vectors_loadable_full106_random3_vllm_w4a16.json"
COND_PATH = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "measure_v2_vllm106_stage1_conditions.json"
STATS_PATH = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "measure_v2_vllm106_stage1_assets_stats.json"
REG_PATH = ROOT / "data" / "generated" / "emotion171" / "registration.json"
SPLIT_TAG = "vllm106-split-20261227"
RANDOM_SLOTS = {
    150: {"word": "control_r2026122601", "seed": "2026122601"},
    151: {"word": "control_r2026122602", "seed": "2026122602"},
    152: {"word": "control_r2026122603", "seed": "2026122603"},
}
LAYERS = (9, 14, 19, 24, 29)
C_VALUE = 0.31


def sha256_bytes(data: bytes) -> str:
    """字节串 sha256。"""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """文件字节 sha256。"""
    return sha256_bytes(path.read_bytes())


def canonical_sha(obj) -> str:
    """canonical JSON（ensure_ascii=False, 无空格）sha256（与 load_prompts_custom 同式）。"""
    return sha256_bytes(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def split_key(prompt_id: str) -> str:
    """预注册分割键：sha256(f'{SPLIT_TAG}:{prompt_id}')。"""
    return hashlib.sha256(f"{SPLIT_TAG}:{prompt_id}".encode("utf-8")).hexdigest()


def write_json_atomic(path: Path, doc, *, compact: bool = False) -> None:
    """原子写 JSON（compact 用于 50MB+ 大表，避免缩进膨胀）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    if compact:
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def build_prompt_subset(v3: dict, name: str, tag_note: str) -> tuple[dict, list[dict]]:
    """按预注册规则从 v3 选子集并写文件，返回 (doc, prompts)。"""
    prompts = v3["prompts"]
    s30: list[dict] = []
    s60: list[dict] = []
    for cat in ("life", "work", "social"):
        sub = sorted([p for p in prompts if p["category"] == cat], key=lambda p: split_key(p["prompt_id"]))
        s30.extend(sub[:10])
        s60.extend(sub[10:])
    order = {p["prompt_id"]: i for i, p in enumerate(prompts)}
    s30.sort(key=lambda p: order[p["prompt_id"]])
    s60.sort(key=lambda p: order[p["prompt_id"]])
    chosen = s30 if name.endswith("s30") else s60
    other = s60 if name.endswith("s30") else s30
    counts = {c: sum(1 for p in chosen if p["category"] == c) for c in ("life", "work", "social")}
    # 用 v3 自带 5 词族 lexicon 复扫（子集继承 v3 原文本）
    lex = (v3.get("leak_scan") or {}).get("lexicon") or {}
    hits = []
    for p in chosen:
        text_l = p["text"].lower()
        for word, terms in lex.items():
            for term in terms:
                if term.lower() in text_l:
                    hits.append({"prompt_id": p["prompt_id"], "word": word, "term": term})
    doc = {
        "version": f"measure_v2_v3_{name.split('_')[-1] if '_' in name else name}",
        "name": name,
        "constructed_from": str(V3_PATH.relative_to(ROOT)).replace("\\", "/"),
        "source_file_sha256_bytes": sha256_file(V3_PATH),
        "source_canonical_file_sha256": v3.get("file_sha256"),
        "n": len(chosen),
        "category_counts": counts,
        "format": v3.get("format"),
        "split_rule": {
            "tag": SPLIT_TAG,
            "method": "per category (life/work/social) sort by sha256(f'{tag}:{prompt_id}') ascending; "
                      "first 10 -> s30; remaining 20 -> s60; both keep v3 original relative order",
            "s30_ids": [p["prompt_id"] for p in (s30 if name.endswith("s30") else s60)],
            "complement_ids": [p["prompt_id"] for p in other],
        },
        "design_notes": tag_note,
        "leak_scan": {
            "pass": len(hits) == 0,
            "hits": hits,
            "scan_scope": ["base_text", "text"],
            "lexicon": lex,
            "note": "子集逐条复用 behavior_prompts_v3.json 原始文本与 sha256；用同一 5 词族 lexicon 复扫。",
        },
        "file_sha256": canonical_sha(chosen),
        "prompts": chosen,
    }
    # 与 measure_v2_behavior.load_prompts_custom 相同的校验
    assert doc["n"] == len(chosen)
    assert len(set(counts.values())) == 1 and sum(counts.values()) == len(chosen)
    assert doc["leak_scan"]["pass"] is True and not hits
    for p in chosen:
        assert sha256_bytes(p["text"].encode("utf-8")) == p["sha256"], p["prompt_id"]
    assert canonical_sha(chosen) == doc["file_sha256"]
    assert not (set(p["prompt_id"] for p in s30) & set(p["prompt_id"] for p in s60))
    return doc, chosen


def build_derived_table(vllm_doc: dict, b4_doc: dict) -> tuple[dict, dict]:
    """在 vLLM 表副本上追加随机槽 150/151/152（取自 b4 表），返回 (derived_doc, check_stats)。"""
    derived = json.loads(json.dumps(vllm_doc))
    dirs = derived["directions"]
    b4_dirs = b4_doc["directions"]
    before = {k: canonical_sha(v) for k, v in dirs.items()}
    for slot in RANDOM_SLOTS:
        src = b4_dirs.get(str(slot))
        if not isinstance(src, dict):
            raise SystemExit(f"b4 表缺少随机槽 {slot}")
        dirs[str(slot)] = json.loads(json.dumps(src))
    derived["stage1_derivation"] = {
        "purpose": "vllm W4A16 106 方向两阶段行为筛查（Stage1 随机对照）；仅 test_only 诊断，不注册新方向",
        "base_table": str(VLLM_TABLE.relative_to(ROOT)).replace("\\", "/"),
        "base_table_sha256": sha256_file(VLLM_TABLE),
        "random_source_table": str(B4_TABLE.relative_to(ROOT)).replace("\\", "/"),
        "random_source_table_sha256": sha256_file(B4_TABLE),
        "random_slots": {str(k): {"word": v["word"], "seed": v["seed"], "note": "copied verbatim from b4 table"}
                         for k, v in RANDOM_SLOTS.items()},
        "candidate_slots_unchanged": "0..105 directions 与 base_table 逐值一致",
        "assistant_axis_unchanged": "5 层 W4A16 重标定 assistant_axis 沿用 base_table（未改）",
    }
    # 写后重新读取校验：0..105 逐槽 canonical 一致；随机槽与 b4 逐槽一致
    tmp_check = json.loads(json.dumps(derived))
    after = {k: canonical_sha(v) for k, v in tmp_check["directions"].items() if k not in {str(s) for s in RANDOM_SLOTS}}
    candidates_equal = before == after
    random_equal = all(tmp_check["directions"][str(s)] == b4_dirs[str(s)] for s in RANDOM_SLOTS)
    if not (candidates_equal and random_equal):
        raise SystemExit("派生表校验失败：候选/随机槽一致性不满足")
    stats = {
        "derived_table": str(DERIVED_TABLE.relative_to(ROOT)).replace("\\", "/"),
        "derived_table_sha256": None,  # 写盘后回填
        "base_table_sha256": derived["stage1_derivation"]["base_table_sha256"],
        "random_source_table_sha256": derived["stage1_derivation"]["random_source_table_sha256"],
        "candidate_slots_unchanged_0_105": bool(candidates_equal),
        "random_slots_equal_source": bool(random_equal),
        "n_directions": len(dirs),
        "candidate_slot_range": [0, 105],
        "random_slots": sorted(RANDOM_SLOTS),
    }
    return derived, stats


def build_stage1_conditions(reg: dict) -> dict:
    """构造 Stage1 注入条件（106 候选 + 3 随机；不含 baseline）。"""
    pos = reg["slots"]["positive"]
    word_by_slot = {int(v): k for k, v in pos.items()}
    if sorted(word_by_slot) != list(range(106)):
        raise SystemExit("registration.json slots.positive 不是 0..105")
    conds = []
    for slot in range(106):
        word = word_by_slot[slot]
        conds.append({
            "name": f"s1_slot{slot:03d}_{word}_multi5_c0.31",
            "word": word,
            "kind": "screen_candidate",
            "a_variant": "full106",
            "c_config": "multi5_c0.31",
            "slot": slot,
            "units": [{"layer": L, "c": C_VALUE} for L in LAYERS],
        })
    for slot, meta in RANDOM_SLOTS.items():
        conds.append({
            "name": f"s1_random_s{meta['seed']}_multi5_c0.31",
            "word": meta["word"],
            "kind": "random_control",
            "a_variant": "random_control",
            "c_config": "multi5_c0.31",
            "slot": int(slot),
            "units": [{"layer": L, "c": C_VALUE} for L in LAYERS],
        })
    names = [c["name"] for c in conds]
    if len(names) != len(set(names)):
        raise SystemExit("Stage1 条件名重复")
    return {
        "version": "measure_v2_vllm106_stage1_conditions",
        "prereg": "data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage.md",
        "table": str(DERIVED_TABLE.relative_to(ROOT)).replace("\\", "/"),
        "calib": "data/generated/emotion171/vllm_w4a16_calib/calib.json",
        "prompts_file": str(S30_PATH.relative_to(ROOT)).replace("\\", "/"),
        "layers": list(LAYERS),
        "c": C_VALUE,
        "n_conditions": len(conds),
        "conditions": conds,
        "baseline_note": "Stage1 baseline 在 vLLM W4A16 同批新生成（spec enabled=false，n=30，r_base=1，贪婪 temp=0/seed=0）",
    }


def main() -> None:
    """生成全部 Stage1 派生资产并落统计 JSON。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-only", action="store_true", help="只校验现有产物与统计一致，不重写")
    args = ap.parse_args()
    v3 = json.loads(V3_PATH.read_text(encoding="utf-8"))
    if args.check_only:
        stats = json.loads(STATS_PATH.read_text(encoding="utf-8"))
        p = ROOT / stats["table"]["derived_table"]
        assert sha256_file(p) == stats["table"]["derived_table_sha256"], "derived_table_sha256 不一致"
        for k in ("s30", "s60"):
            p = ROOT / stats[f"{k}_path"]
            assert sha256_file(p) == stats[f"{k}_file_sha256"], f"{k}_file_sha256 不一致"
        assert sha256_file(ROOT / stats["conditions_path"]) == stats["conditions_file_sha256"]
        assert stats["overlap_s30_s60"] == []
        assert canonical_sha(json.loads(S30_PATH.read_text(encoding="utf-8"))["prompts"]) == \
            json.loads(S30_PATH.read_text(encoding="utf-8"))["file_sha256"]
        assert canonical_sha(json.loads(S60_PATH.read_text(encoding="utf-8"))["prompts"]) == \
            json.loads(S60_PATH.read_text(encoding="utf-8"))["file_sha256"]
        print("[check-only] assets OK")
        return

    s30_doc, s30 = build_prompt_subset(
        v3, "behavior_prompts_v3_s30",
        "Stage1 筛查集：v3 的 90 条中按预注册哈希规则分层抽取（life/work/social 各 10），供 106 方向筛查；"
        "不用于单独确认。",
    )
    s60_doc, s60 = build_prompt_subset(
        v3, "behavior_prompts_v3_s60",
        "Stage2 held-out 确认集：v3 剩余 60 条（life/work/social 各 20），与 Stage1 无重叠；"
        "仅用于对 Stage1 Top-K 做独立确认。",
    )
    write_json_atomic(S30_PATH, s30_doc)
    write_json_atomic(S60_PATH, s60_doc)

    vllm_doc = json.loads(VLLM_TABLE.read_text(encoding="utf-8"))
    b4_doc = json.loads(B4_TABLE.read_text(encoding="utf-8"))
    derived, tstats = build_derived_table(vllm_doc, b4_doc)
    write_json_atomic(DERIVED_TABLE, derived, compact=True)
    tstats["derived_table_sha256"] = sha256_file(DERIVED_TABLE)
    # 独立重读派生表复核候选槽逐值一致（防写入环节破坏）
    reloaded = json.loads(DERIVED_TABLE.read_text(encoding="utf-8"))
    cand_slots = [str(i) for i in range(106)]
    equal_after_write = all(
        canonical_sha(reloaded["directions"][s]) == canonical_sha(vllm_doc["directions"][s]) for s in cand_slots
    )
    axis_equal = canonical_sha(reloaded["assistant_axis"]) == canonical_sha(vllm_doc["assistant_axis"])
    if not (equal_after_write and axis_equal):
        raise SystemExit("派生表写盘后复核失败")
    tstats["candidate_slots_unchanged_after_write"] = bool(equal_after_write)
    tstats["assistant_axis_unchanged_after_write"] = bool(axis_equal)

    reg = json.loads(REG_PATH.read_text(encoding="utf-8"))
    cond_doc = build_stage1_conditions(reg)
    write_json_atomic(COND_PATH, cond_doc)

    stats = {
        "task": "vllm106 Stage1 derived assets (pre-registration)",
        "split_tag": SPLIT_TAG,
        "layers": list(LAYERS),
        "c": C_VALUE,
        "s30_path": str(S30_PATH.relative_to(ROOT)).replace("\\", "/"),
        "s30_file_sha256": sha256_file(S30_PATH),
        "s30_canonical_sha256": s30_doc["file_sha256"],
        "s30_n": s30_doc["n"],
        "s30_ids": [p["prompt_id"] for p in s30],
        "s30_category_counts": s30_doc["category_counts"],
        "s60_path": str(S60_PATH.relative_to(ROOT)).replace("\\", "/"),
        "s60_file_sha256": sha256_file(S60_PATH),
        "s60_canonical_sha256": s60_doc["file_sha256"],
        "s60_n": s60_doc["n"],
        "s60_ids": [p["prompt_id"] for p in s60],
        "s60_category_counts": s60_doc["category_counts"],
        "overlap_s30_s60": sorted(set(p["prompt_id"] for p in s30) & set(p["prompt_id"] for p in s60)),
        "conditions_path": str(COND_PATH.relative_to(ROOT)).replace("\\", "/"),
        "conditions_file_sha256": sha256_file(COND_PATH),
        "n_conditions": cond_doc["n_conditions"],
        "table": tstats,
        "registration_status": reg.get("status"),
        "registration_injectable_directions": reg.get("injectable_directions"),
    }
    write_json_atomic(STATS_PATH, stats)
    print(json.dumps({
        "s30_n": stats["s30_n"], "s60_n": stats["s60_n"],
        "s30_file_sha256": stats["s30_file_sha256"][:16],
        "s60_file_sha256": stats["s60_file_sha256"][:16],
        "derived_table_sha256": stats["table"]["derived_table_sha256"][:16],
        "derived_table_size": DERIVED_TABLE.stat().st_size,
        "conditions_file_sha256": stats["conditions_file_sha256"][:16],
        "n_conditions": stats["n_conditions"],
        "candidate_unchanged": tstats["candidate_slots_unchanged_after_write"],
        "axis_unchanged": tstats["assistant_axis_unchanged_after_write"],
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.exit(main())
