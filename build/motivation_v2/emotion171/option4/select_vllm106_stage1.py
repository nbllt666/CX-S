#!/usr/bin/env python3
"""vLLM 106 两阶段筛查：Stage1 → Top-K 晋级（预注册 §四确定性规则）+ Stage2 条件生成。

规则（预注册 `diag_preregistration_vllm106_two_stage.md` §四，写定后不可改）：
  * 前提：Stage1 raw `status=="complete"`、`stop_checks.triggered is None`、分析 `hard_all_pass is True`；
  * 候选：`kind=="screen_candidate"`；有效 = `condition_valid=true` ∧ `missing_prompt_count/n<=5%`
    ∧ `missing_score_rate<=5%`；
  * 排序：best-axis `abs_mean_delta` 降序 → best-axis `n_same_sign` 降序 → slot 升序；
  * 取前 K=10；不设「Stage1 必须超过随机 max」门槛（随机 max 仅报告参照）；
  * 输出 `measure_v2_vllm106_stage1_selection.json`（全部 106 候选排行可复核）与
    `measure_v2_vllm106_stage2_conditions.json`（s60：baseline 另计；K 候选 + K 反向 c=-0.31 + 3 随机）。

用法：
  C:\\Python314\\python.exe select_vllm106_stage1.py   # 默认路径，K=10
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "etests"
DEFAULT_STAGE1_JSON = OUT_DIR / "measure_v2_vllm106_stage1.json"
DEFAULT_STAGE1_RAW = OUT_DIR / "measure_v2_vllm106_stage1_raw.json"
DEFAULT_CONDITIONS = OUT_DIR / "measure_v2_vllm106_stage1_conditions.json"
DEFAULT_OUT_SELECTION = OUT_DIR / "measure_v2_vllm106_stage1_selection.json"
DEFAULT_OUT_STAGE2_COND = OUT_DIR / "measure_v2_vllm106_stage2_conditions.json"
S60_REL = "data/reports/motivation_v2/behavior_prompts_v3_s60.json"
RANDOM_SLOTS = (
    (150, "control_r2026122601", "2026122601"),
    (151, "control_r2026122602", "2026122602"),
    (152, "control_r2026122603", "2026122603"),
)


def rel(path: Path) -> str:
    """相对 ROOT 的 POSIX 路径（ROOT 外路径原样返回，便于单测临时文件）。"""
    try:
        return str(path.resolve().relative_to(ROOT.resolve())).replace("\\", "/")
    except Exception:  # noqa: BLE001
        return str(path.resolve()).replace("\\", "/")


def sha256_file(path: Path) -> str:
    """文件 sha256。"""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_iso() -> str:
    """当前本地时间 ISO8601。"""
    from datetime import datetime

    return datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


def write_json_atomic(path: Path, doc) -> None:
    """原子写 JSON（indent=2；优先 cx_steer._atomic，失败重试后回退 replace）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        from cx_steer._atomic import replace_with_retry

        replace_with_retry(tmp, path)
        return
    except Exception:  # noqa: BLE001
        pass
    for _ in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.5)
    tmp.replace(path)


def _same_sign_n(r: dict) -> int:
    """由 best-axis mean_delta 符号与 n_pos/n_neg 计算同向条数（与 analyze 的 same_sign_ratio 一致）。"""
    md = r.get("mean_delta")
    if md is None:
        return 0
    if md > 0:
        return int(r.get("n_pos") or 0)
    if md < 0:
        return int(r.get("n_neg") or 0)
    return 0


def _check_stage1_consistency(report: dict, raw: dict, cond_doc: dict, k: int) -> dict:
    """校验 Stage1 分析/raw/条件一致性与晋级前提。"""
    errs: list[str] = []
    n_prompts = int(report.get("n_prompts") or 0)
    if raw.get("status") != "complete":
        errs.append(f"raw status={raw.get('status')!r} != 'complete'")
    trig = (raw.get("stop_checks") or {}).get("triggered")
    if trig is not None:
        errs.append(f"stop_checks.triggered={trig!r}")
    if report.get("hard_all_pass") is not True:
        errs.append(f"hard_all_pass={report.get('hard_all_pass')!r}")
    if n_prompts != 30:
        errs.append(f"n_prompts={n_prompts} != 30")
    cond_names = [c["name"] for c in cond_doc["conditions"]]
    ranked = report.get("ranked") or []
    ranked_names = [r["name"] for r in ranked]
    if sorted(cond_names) != sorted(ranked_names):
        errs.append("conditions 与 ranked 名称集合不一致")
    if len(cond_doc["conditions"]) != 109:
        errs.append(f"conditions 数={len(cond_doc['conditions'])} != 109")
    if report.get("prereg") != raw.get("prereg"):
        errs.append("report.prereg 与 raw.prereg 不一致")
    # W-3：逐行结构不变量纳入晋级硬门槛（与预注册「硬约束失败不进入 Stage2」合流）
    ss = raw.get("structural_checks") or {}
    ac = raw.get("audit_checks") or {}
    inv_total = int(ac.get("injected_total") or -1)
    if int(ss.get("rows") if ss.get("rows") is not None else -1) != inv_total:
        errs.append(f"structural_checks.rows={ss.get('rows')!r} != injected_total={inv_total}")
    if int(ss.get("rows_structural_fail") if ss.get("rows_structural_fail") is not None else -1) != 0:
        errs.append(f"structural_checks.rows_structural_fail={ss.get('rows_structural_fail')!r} != 0")
    if int(ss.get("rows_structural_ok") if ss.get("rows_structural_ok") is not None else -1) != inv_total:
        errs.append(f"structural_checks.rows_structural_ok={ss.get('rows_structural_ok')!r} != injected_total={inv_total}")
    if (raw.get("hard_checks_local") or {}).get("rows_structural_all_ok") is not True:
        errs.append("hard_checks_local.rows_structural_all_ok is not True")
    return {"eligible": not errs, "errors": errs, "n_prompts": n_prompts, "k": int(k)}


def main() -> int:
    """读 Stage1 分析 → 排序取 Top-K → 写 selection 与 Stage2 conditions。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage1-json", default=str(DEFAULT_STAGE1_JSON))
    ap.add_argument("--stage1-raw", default=str(DEFAULT_STAGE1_RAW))
    ap.add_argument("--conditions", default=str(DEFAULT_CONDITIONS))
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--out-selection", default=str(DEFAULT_OUT_SELECTION))
    ap.add_argument("--out-stage2-conditions", default=str(DEFAULT_OUT_STAGE2_COND))
    ap.add_argument("--s60-file", default=S60_REL)
    args = ap.parse_args()
    stage1_json_path = Path(args.stage1_json).resolve()
    stage1_raw_path = Path(args.stage1_raw).resolve()
    cond_path = Path(args.conditions).resolve()
    report = json.loads(stage1_json_path.read_text(encoding="utf-8"))
    raw = json.loads(stage1_raw_path.read_text(encoding="utf-8"))
    cond_doc = json.loads(cond_path.read_text(encoding="utf-8"))
    check = _check_stage1_consistency(report, raw, cond_doc, args.k)
    n_prompts = check["n_prompts"]
    cond_results = report.get("condition_results") or {}
    ranked = report.get("ranked") or []

    cand_rows = []
    for r in ranked:
        if r.get("kind") != "screen_candidate":
            continue
        cr = cond_results.get(r["name"]) or {}
        miss_p = cr.get("missing_prompt_count", 999)
        miss_sr = cr.get("missing_score_rate")
        valid = bool(
            r.get("condition_valid") is True and cr.get("condition_valid") is True
            and n_prompts > 0 and (int(miss_p or 0) / n_prompts) <= 0.05
            and miss_sr is not None and float(miss_sr) <= 0.05
        )
        cand_rows.append({
            "name": r["name"], "slot": int(r["slot"]), "word": r.get("word"),
            "best_axis": r.get("best_axis"), "mean_delta": r.get("mean_delta"),
            "abs_mean_delta": r.get("abs_mean_delta"), "same_sign": r.get("same_sign"),
            "n_same_sign": _same_sign_n(r), "n_pos": r.get("n_pos"), "n_neg": r.get("n_neg"),
            "n_zero": r.get("n_zero"), "paired_sem_best_axis": r.get("paired_sem_best_axis"),
            "condition_valid": bool(valid), "condition_valid_raw": r.get("condition_valid"),
            "missing_prompt_count": miss_p, "missing_score_rate": miss_sr,
            "condition_passed_stage1_diagnostic": r.get("condition_passed"),
        })
    # 排序：abs_mean_delta 降序 → n_same_sign 降序 → slot 升序
    cand_sorted = sorted(
        cand_rows,
        key=lambda x: (-(float(x["abs_mean_delta"]) if x["abs_mean_delta"] is not None else -1.0),
                       -int(x["n_same_sign"]), int(x["slot"])),
    )
    valid_sorted = [x for x in cand_sorted if x["condition_valid"]]
    for i, x in enumerate(cand_sorted, 1):
        x["rank_all"] = i
    for i, x in enumerate(valid_sorted, 1):
        x["rank_valid"] = i

    rnd_rows = [
        {"name": r["name"], "slot": int(r["slot"]), "word": r.get("word"),
         "best_axis": r.get("best_axis"), "mean_delta": r.get("mean_delta"),
         "abs_mean_delta": r.get("abs_mean_delta"), "same_sign": r.get("same_sign")}
        for r in ranked if r.get("kind") == "random_control"
    ]
    random_max = max((float(x["abs_mean_delta"]) for x in rnd_rows if x["abs_mean_delta"] is not None), default=None)
    for x in cand_sorted:
        x["exceed_random_max_stage1_reference"] = bool(
            random_max is not None and x["abs_mean_delta"] is not None
            and float(x["abs_mean_delta"]) > float(random_max)
        )

    k = int(args.k)
    top_k = valid_sorted[:k] if check["eligible"] else []
    selection = {
        "task": "vllm106 stage1 -> top-k selection (pre-registered rule)",
        "generated_at": now_iso(),
        "prereg": report.get("prereg"),
        "rule": {
            "k": k,
            "eligibility": "kind=screen_candidate; condition_valid=true; missing_prompt_count/n<=5%; missing_score_rate<=5%; raw structural rows_structural_fail==0 (hard gate)",
            "sort": "abs_mean_delta(best axis) desc -> n_same_sign(best axis) desc -> slot asc",
            "random_max_gate": False,
            "note": "Stage1 不设必须超过随机 max 的硬门槛；随机零分布证据在 Stage2 同批 3 随机上作词特异判据（预注册 §四）。",
        },
        "inputs": {
            "stage1_json": rel(stage1_json_path), "stage1_json_sha256": sha256_file(stage1_json_path),
            "stage1_raw": rel(stage1_raw_path), "stage1_raw_sha256": sha256_file(stage1_raw_path),
            "stage1_raw_status": raw.get("status"),
            "stage1_raw_runner_sha256": raw.get("runner_sha256"),
            "stage1_stop_triggered": (raw.get("stop_checks") or {}).get("triggered"),
            "stage1_structural_checks": raw.get("structural_checks"),
            "conditions_doc": rel(cond_path), "conditions_doc_sha256": sha256_file(cond_path),
            "selection_script": rel(Path(__file__)), "selection_script_sha256": sha256_file(Path(__file__)),
        },
        "check": check,
        "n_prompts": n_prompts,
        "n_candidates_total": len(cand_rows),
        "n_candidates_valid": len(valid_sorted),
        "random_reference": {"n": len(rnd_rows), "max_abs_mean_delta": random_max, "rows": rnd_rows},
        "top_k": [
            {**{kk: x[kk] for kk in ("name", "slot", "word", "best_axis", "mean_delta", "abs_mean_delta",
                                      "same_sign", "n_same_sign", "n_pos", "n_neg", "n_zero",
                                      "paired_sem_best_axis", "condition_valid",
                                      "exceed_random_max_stage1_reference", "rank_valid")}}
            for x in top_k
        ],
        "all_candidates_ranked": cand_sorted,
    }
    out_sel = Path(args.out_selection).resolve()
    write_json_atomic(out_sel, selection)

    stage2_path = None
    if check["eligible"] and top_k:
        s60_path = (ROOT / args.s60_file).resolve()
        if not s60_path.is_file():
            raise SystemExit(f"缺少 Stage2 prompt 集：{s60_path}")
        layers = [int(x) for x in cond_doc.get("layers") or [9, 14, 19, 24, 29]]
        conds = []
        for x in top_k:
            slot = int(x["slot"])
            word = x["word"]
            cand_name = f"s2_slot{slot:03d}_{word}_multi5_c0.31"
            rev_name = f"s2_slot{slot:03d}_{word}_rev_multi5_c-0.31"
            conds.append({
                "name": cand_name, "word": word, "kind": "emotion_candidate", "a_variant": "full106",
                "c_config": "multi5_c0.31", "slot": slot,
                "units": [{"layer": L, "c": 0.31} for L in layers],
            })
            conds.append({
                "name": rev_name, "word": word, "kind": "reverse_control", "a_variant": "reverse_c_neg",
                "c_config": "multi5_c-0.31", "slot": slot, "base_condition": cand_name,
                "units": [{"layer": L, "c": -0.31} for L in layers],
            })
        for slot, word, seed in RANDOM_SLOTS:
            conds.append({
                "name": f"s2_random_s{seed}_multi5_c0.31", "word": word, "kind": "random_control",
                "a_variant": "random_control", "c_config": "multi5_c0.31", "slot": int(slot),
                "units": [{"layer": L, "c": 0.31} for L in layers],
            })
        names = [c["name"] for c in conds]
        if len(names) != len(set(names)):
            raise SystemExit("Stage2 条件名重复")
        stage2_doc = {
            "version": "measure_v2_vllm106_stage2_conditions",
            "prereg": report.get("prereg"),
            "selection": rel(out_sel),
            "table": report.get("table"),
            "calib": cond_doc.get("calib", "data/generated/emotion171/vllm_w4a16_calib/calib.json"),
            "prompts_file": args.s60_file,
            "layers": layers,
            "c": 0.31,
            "n_conditions": len(conds),
            "k": k,
            "conditions": conds,
            "baseline_note": "Stage2 baseline 在 vLLM W4A16 同批新生成（s60 n=60；spec enabled=false；r_base=1；贪婪）",
            "reverse_note": "反向=同 slot 同 5 层 c=-0.31（alpha_abs<0）；g=1 时 ΔH_pre=alpha·v 等价于方向取 -v 的正向 alpha；verify (d) 已实测 dot(Δh,v)<0",
        }
        stage2_path = Path(args.out_stage2_conditions).resolve()
        write_json_atomic(stage2_path, stage2_doc)

    sel_printed = {
        "eligible": check["eligible"], "errors": check["errors"],
        "n_candidates_valid": len(valid_sorted), "k": k, "top_k": [
            {"rank": i + 1, "name": x["name"], "slot": x["slot"], "word": x["word"],
             "best_axis": x["best_axis"], "mean_delta": x["mean_delta"],
             "abs_mean_delta": x["abs_mean_delta"], "same_sign": x["same_sign"],
             "exceed_random_max": x["exceed_random_max_stage1_reference"]}
            for i, x in enumerate(top_k)
        ],
        "random_max": random_max,
        "selection_out": rel(out_sel),
        "stage2_conditions_out": (rel(stage2_path) if stage2_path else None),
    }
    print(json.dumps(sel_printed, ensure_ascii=False, indent=1))
    return 0 if check["eligible"] else 3


if __name__ == "__main__":
    sys.exit(main())
