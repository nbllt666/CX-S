#!/usr/bin/env python3
"""CPU 单测：vLLM 106 两阶段 runner 的构造/审计校验/汇总与 selector 规则（不加载 GPU/vllm）。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[0]
OPT = ROOT / "build" / "motivation_v2" / "emotion171" / "option4"
EMO = ROOT / "build" / "motivation_v2" / "emotion171"
for p in (str(OPT), str(EMO)):
    if p not in sys.path:
        sys.path.insert(0, p)

import measure_v2_vllm106_behavior as R  # noqa: E402
import select_vllm106_stage1 as S  # noqa: E402
from vllm_steer_ref import build_unit_f32  # noqa: E402

CALIB = ROOT / "data" / "generated" / "emotion171" / "vllm_w4a16_calib" / "calib.json"
COND = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "measure_v2_vllm106_stage1_conditions.json"


def _calib_layers() -> dict:
    """读取 W4A16 calib layers。"""
    return json.loads(CALIB.read_text(encoding="utf-8"))["layers"]


def test_baseline_stop_triggered_v2_rule() -> None:
    """预注册 v2：baseline 崩坏率严格 >5% 才停损（1/30=3.33% 允许并隔离）。"""
    assert R.baseline_stop_triggered(0, 30, 0.05) is False
    assert R.baseline_stop_triggered(1, 30, 0.05) is False
    assert R.baseline_stop_triggered(2, 30, 0.05) is True
    assert R.baseline_stop_triggered(3, 60, 0.05) is False
    assert R.baseline_stop_triggered(4, 60, 0.05) is True
    assert R.baseline_stop_triggered(5, 30, 0.0) is False


def test_quarantine_helpers_v2() -> None:
    """W-3：隔离行占位/待评判定/复评跳过 helper 的语义。"""
    rows = [
        {"item_id": "baseline:p00:r0", "quarantine": False},
        {"item_id": "baseline:p13:r0", "quarantine": True},
        {"item_id": "c1:p00:r0"},
    ]
    assert R.is_quarantined_row(rows[0]) is False and R.is_quarantined_row(rows[1]) is True
    assert R.is_quarantined_row(rows[2]) is False
    n = R.apply_quarantine_judge(rows)
    assert n == 1
    j = rows[1]["judge"]
    assert j == {"judge_idx": None, "scores": None, "parse_ok": None, "attempts": 0,
                 "attempts_raw": [], "quarantined": True}
    # pending 判定（与 runner 主循环同式）：有 parse_ok 键即视为已处理 → 隔离行不送盲评
    pending = [r for r in rows if not (isinstance(r.get("judge"), dict) and "parse_ok" in r["judge"])]
    assert all(r["item_id"] != "baseline:p13:r0" for r in pending)
    # 隔离后 is_quarantined_row 仍为 True（复评循环据此跳过且不发起 judge 调用）
    assert R.is_quarantined_row(rows[1]) is True
    # 预置占位不会把隔离行变成普通 parse 失败（P3.rec_scores 语义：parse_ok is not True → None）
    assert j["parse_ok"] is None and j["scores"] is None


def test_condition_stop_triggered_v3_rule() -> None:
    """预注册 v3：单条件崩坏率严格 >10% 才整批停损（2/30 或 3/30 不停，4/30 停；6/60 不停，7/60 停）。"""
    assert R.condition_stop_triggered(2, 30, 0.10) is False
    assert R.condition_stop_triggered(3, 30, 0.10) is False
    assert R.condition_stop_triggered(4, 30, 0.10) is True
    assert R.condition_stop_triggered(6, 60, 0.10) is False
    assert R.condition_stop_triggered(7, 60, 0.10) is True
    assert R.condition_stop_triggered(10, 30, 0.0) is False


def test_cumulative_stop_triggered_v4_rule() -> None:
    """预注册 v4：累计阈值需累计行数≥min_rows 才生效（避免单条件尖峰误停），且严格大于阈值。"""
    assert R.cumulative_stop_triggered(2, 30, 0.05, 120) is False   # 行数不足
    assert R.cumulative_stop_triggered(4, 60, 0.05, 120) is False   # 行数不足
    assert R.cumulative_stop_triggered(6, 120, 0.05, 120) is False  # 6/120=5% 不>5%
    assert R.cumulative_stop_triggered(7, 120, 0.05, 120) is True   # 7/120=5.83% >5%
    assert R.cumulative_stop_triggered(164, 3270, 0.05, 120) is True
    assert R.cumulative_stop_triggered(163, 3270, 0.05, 120) is False
    assert R.cumulative_stop_triggered(100, 200, 0.0, 120) is False


def test_make_spec_disabled_and_enabled() -> None:
    """spec 构造：禁用时 units=[]，启用时带 5 units 与审计配置。"""
    d = R.make_spec("/mnt/c/CX-S/t.json", [], enabled=False, audit_max_tokens=1024)
    assert d["enabled"] is False and d["table"] == "/mnt/c/CX-S/t.json"
    assert d["epsilon"] == [0.05, 0.07] and d["tau"] == 0.0 and d["omega"] == 1.0
    assert d["audit"] == {"enabled": True, "max_units": 64, "max_tokens": 1024}
    assert d["units"] == [] and isinstance(d["nonce"], int)
    units = [{"layer": 9, "dir_slot": 0}]
    d2 = R.make_spec("/t", units, enabled=True, audit_max_tokens=1024)
    assert d2["enabled"] is True and d2["units"] == units


def test_build_units_five_layers_and_reverse() -> None:
    """5 层 units：alpha_abs=±0.31*h_norm、g=1、clamp=p_bar∓3σ、layer_group 0/1。"""
    calib_layers = _calib_layers()
    cond_c = {"slot": 0, "units": [{"layer": L, "c": 0.31} for L in (9, 14, 19, 24, 29)]}
    units = R.build_units(calib_layers, cond_c)
    assert [u["layer"] for u in units] == [9, 14, 19, 24, 29]
    for u in units:
        L = u["layer"]
        ref = build_unit_f32(calib_layers[str(L)], L, 0, 0.31)
        assert u["alpha_abs"] == ref["alpha_abs"]
        assert u["g"] == 1.0 and u["g_raw"] == 1.0
        assert u["p_bar"] == ref["p_bar"] and u["clamp_lo"] == ref["clamp_lo"] and u["clamp_hi"] == ref["clamp_hi"]
        assert u["inv_sigma"] == ref["inv_sigma"]
        ratio = abs(u["alpha_abs"]) / float(calib_layers[str(L)]["sigma"])
        assert ratio < 3.0
        assert u["layer_group"] == (1 if calib_layers[str(L)]["layer_group"] == "QSA" else 0)
        assert u["dir_slot"] == 0
    rev = R.build_units(calib_layers, {"slot": 0, "units": [{"layer": L, "c": -0.31} for L in (9, 14, 19, 24, 29)]})
    for a, b in zip(units, rev):
        assert b["alpha_abs"] == -a["alpha_abs"]
        assert b["clamp_lo"] == a["clamp_lo"] and b["clamp_hi"] == a["clamp_hi"]


def test_structural_check_row() -> None:
    """逐行审计结构不变量：合法 dict 通过；缺字段/越界/公式不符分别报错。"""
    good = {
        "request_id": "10-deadbeef", "enabled": True, "units": 5, "loaded_dirs": 1,
        "injected_layers": 150, "tokens": 36, "samples": 180, "clamp_hit_neg": 0,
        "clamp_hit_pos": 0, "clamp_hit_both": 0, "clamp_hit_sat": 0,
        "clamp_hit_pos_upper": 0, "audit_truncated": False, "audit_overflow_tokens": 0,
        "identity_ok": True, "message": "", "inject_failures": 0,
    }
    assert R.structural_check_row(good, 1024) == []
    assert R.structural_check_row(None, 1024) == ["audit_missing"]
    bad = dict(good, clamp_hit_both=1, inject_failures=2, audit_truncated=True, samples=179)
    errs = R.structural_check_row(bad, 1024)
    for e in ("clamp_hit_both_nonzero", "inject_failures_nonzero", "audit_truncated", "samples_formula_mismatch"):
        assert e in errs
    bad2 = dict(good, units=4, loaded_dirs=2, injected_layers=149, identity_ok=False, enabled=False)
    errs2 = R.structural_check_row(bad2, 1024)
    for e in ("enabled_not_true", "units_ne_5", "loaded_dirs_ne_1", "injected_layers_bad", "identity_not_true"):
        assert e in errs2
    # 截断边界：tokens > max_tokens 时 samples=min(tokens,max)*5
    tr = dict(good, tokens=1200, samples=1024 * 5, audit_truncated=True)
    assert "samples_formula_mismatch" not in R.structural_check_row(tr, 1024)


def test_audit_checks_and_structural_summary() -> None:
    """汇总字段与 analyze_measure_v2 兼容键一致。"""
    good_audit = {"enabled": True, "units": 5, "loaded_dirs": 1, "injected_layers": 10, "tokens": 10,
                  "samples": 50, "identity_ok": True, "inject_failures": 0, "clamp_hit_both": 0,
                  "audit_truncated": False}
    raw = {
        "records": {
            "baseline": [{"item_id": "baseline:p00:r0"}],
            "c1": [
                {"item_id": "c1:p00:r0", "audit": good_audit, "identity_ok": True, "inject_failures": 0},
                {"item_id": "c1:p01:r0", "audit": None, "identity_ok": None, "inject_failures": None},
            ],
            "c2": [
                {"item_id": "c2:p00:r0", "audit": dict(good_audit, inject_failures=1, clamp_hit_both=2),
                 "identity_ok": True, "inject_failures": 1},
            ],
        },
        "audit_checks": {"injected_total": 0, "injected_identity_ok_count": 0,
                         "injected_inject_failures_sum": 0, "injected_audit_missing_count": 0},
    }
    R.update_audit_checks(raw)
    ac = raw["audit_checks"]
    assert ac["injected_total"] == 3
    assert ac["injected_identity_ok_count"] == 2
    assert ac["injected_inject_failures_sum"] == 1
    assert ac["injected_audit_missing_count"] == 1
    ss = R.structural_summary(raw, 1024)
    assert ss["rows"] == 3 and ss["rows_structural_ok"] == 1 and ss["rows_structural_fail"] == 2
    assert ss["rows_clamp_hit_both_gt0"] == 1
    assert ss["failure_histogram"].get("audit_missing") == 1
    assert ss["failure_histogram"].get("clamp_hit_both_nonzero") == 1


def _synthetic_stage1(tmp: Path) -> tuple[Path, Path, Path]:
    """构造 109 条件/106 候选 + 3 随机的合成 Stage1 产物（测试 selector 规则）。"""
    layers = [9, 14, 19, 24, 29]
    conds = []
    for slot in range(106):
        conds.append({"name": f"s1_slot{slot:03d}_w{slot}_multi5_c0.31", "word": f"w{slot}", "kind": "screen_candidate",
                      "a_variant": "full106", "c_config": "multi5_c0.31", "slot": slot,
                      "units": [{"layer": L, "c": 0.31} for L in layers]})
    for seed, slot in (("2026122601", 150), ("2026122602", 151), ("2026122603", 152)):
        conds.append({"name": f"s1_random_s{seed}_multi5_c0.31", "word": f"control_r{seed}", "kind": "random_control",
                      "a_variant": "random_control", "c_config": "multi5_c0.31", "slot": slot,
                      "units": [{"layer": L, "c": 0.31} for L in layers]})
    cond_doc = {"version": "test", "prereg": "p.md", "table": "t.json", "calib": "c.json",
                "prompts_file": "s30.json", "layers": layers, "c": 0.31, "n_conditions": 109, "conditions": conds}
    ranked = []
    cond_results = {}
    # 默认值：slot>=10 的值依次下降；slot 5 与 7 并列 1.5（7 同向更多应排前）；slot 3 invalid（missing 10%）
    special = {0: (1.30, 12), 1: (1.20, 11), 2: (1.10, 10), 4: (1.40, 13), 5: (1.50, 12), 6: (1.35, 12),
               7: (1.50, 18), 8: (1.25, 9), 9: (1.15, 8), 3: (2.00, 15)}
    for slot in range(106):
        name = f"s1_slot{slot:03d}_w{slot}_multi5_c0.31"
        if slot in special:
            absv, nsame = special[slot]
        else:
            absv = max(0.0, 1.0 - slot * 0.001)
            nsame = 8
        md = round(absv, 4)
        n_pos = nsame if md > 0 else 0
        n_neg = 0
        invalid = (slot == 3)
        r = {"name": name, "kind": "screen_candidate", "word": f"w{slot}", "slot": slot,
             "c_config": "multi5_c0.31", "layers": layers, "c_values": [0.31] * 5, "g": 1.0,
             "best_axis": "warmth", "mean_delta": md, "abs_mean_delta": abs(md),
             "same_sign": f"{nsame}/30", "n_pos": n_pos, "n_neg": n_neg, "n_zero": 30 - n_pos - n_neg,
             "paired_sem_best_axis": 0.3, "condition_passed": False,
             "condition_valid": not invalid, "axes_hit": [], "confirm_same_sign_needed": 40, "confirm_passed": None}
        ranked.append(r)
        cond_results[name] = {"condition_passed": False, "condition_valid": not invalid, "n_axes_hit": 0,
                              "axes_hit": [], "missing_prompt_count": (3 if invalid else 0),
                              "missing_rate": (0.1 if invalid else 0.0), "missing_score_count": 0,
                              "missing_score_rate": (0.0 if not invalid else 0.0)}
    for i, (name, absv) in enumerate((("s1_random_s2026122601_multi5_c0.31", 0.40),
                                      ("s1_random_s2026122602_multi5_c0.31", 0.55),
                                      ("s1_random_s2026122603_multi5_c0.31", 0.30))):
        ranked.append({"name": name, "kind": "random_control", "word": "control", "slot": 150 + i,
                       "c_config": "multi5_c0.31", "layers": layers, "c_values": [0.31] * 5, "g": 1.0,
                       "best_axis": "warmth", "mean_delta": absv, "abs_mean_delta": absv,
                       "same_sign": "10/30", "n_pos": 10, "n_neg": 5, "n_zero": 15,
                       "paired_sem_best_axis": 0.3, "condition_passed": False, "condition_valid": True,
                       "axes_hit": [], "confirm_same_sign_needed": 40, "confirm_passed": None})
        cond_results[name] = {"condition_passed": False, "condition_valid": True, "n_axes_hit": 0,
                              "axes_hit": [], "missing_prompt_count": 0, "missing_rate": 0.0,
                              "missing_score_count": 0, "missing_score_rate": 0.0}
    report = {"task": "t", "prereg": "p.md", "n_prompts": 30, "hard_all_pass": True, "pass": False,
              "table": "t.json", "ranked": ranked, "condition_results": cond_results,
              "random_zero_distribution": {}}
    raw = {"prereg": "p.md", "status": "complete", "stop_checks": {"triggered": None},
           "audit_checks": {"injected_total": 60},
           "structural_checks": {"rows": 60, "rows_structural_ok": 60, "rows_structural_fail": 0},
           "hard_checks_local": {"rows_structural_all_ok": True}}
    p_cond = tmp / "conditions.json"
    p_rep = tmp / "stage1.json"
    p_raw = tmp / "stage1_raw.json"
    p_cond.write_text(json.dumps(cond_doc, ensure_ascii=False), encoding="utf-8")
    p_rep.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    p_raw.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return p_cond, p_rep, p_raw


def test_selector_rule_and_stage2_conditions(tmp_path: Path) -> None:
    """selector：排序/并列/无效排除/K=10/随机 max 参照/Stage2 conditions（候选+反向+随机）。"""
    p_cond, p_rep, p_raw = _synthetic_stage1(tmp_path)
    out_sel = tmp_path / "selection.json"
    out_s2 = tmp_path / "stage2_conditions.json"
    s60 = tmp_path / "behavior_prompts_v3_s60.json"
    s60.write_text(json.dumps({"n": 60, "prompts": []}), encoding="utf-8")
    cmd = [sys.executable, str(OPT / "select_vllm106_stage1.py"),
           "--stage1-json", str(p_rep), "--stage1-raw", str(p_raw), "--conditions", str(p_cond),
           "--k", "10", "--out-selection", str(out_sel), "--out-stage2-conditions", str(out_s2),
           "--s60-file", str(s60)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr + r.stdout
    sel = json.loads(out_sel.read_text(encoding="utf-8"))
    assert sel["check"]["eligible"] is True
    assert sel["n_candidates_total"] == 106
    assert sel["n_candidates_valid"] == 105
    assert sel["random_reference"]["max_abs_mean_delta"] == 0.55
    names = [x["name"] for x in sel["top_k"]]
    assert len(names) == 10
    assert all("slot003" not in n for n in names)  # invalid excluded
    assert names[0].startswith("s1_slot007_") and names[1].startswith("s1_slot005_")  # tie 1.5: same_sign 18>12
    assert names[2].startswith("s1_slot004_") and names[3].startswith("s1_slot006_")
    assert names[4].startswith("s1_slot000_")  # 1.30
    s2 = json.loads(out_s2.read_text(encoding="utf-8"))
    assert s2["n_conditions"] == 10 + 10 + 3
    kinds = [c["kind"] for c in s2["conditions"]]
    assert kinds.count("emotion_candidate") == 10 and kinds.count("reverse_control") == 10 and kinds.count("random_control") == 3
    assert s2["prompts_file"].endswith("behavior_prompts_v3_s60.json")
    cands = {c["name"]: c for c in s2["conditions"] if c["kind"] == "emotion_candidate"}
    revs = [c for c in s2["conditions"] if c["kind"] == "reverse_control"]
    for rv in revs:
        assert rv["base_condition"] in cands
        assert rv["slot"] == cands[rv["base_condition"]]["slot"]
        assert all(u["c"] == -0.31 for u in rv["units"])
        assert all(u["c"] == 0.31 for u in cands[rv["base_condition"]]["units"])
        assert rv["name"].endswith("_rev_multi5_c-0.31")


def test_selector_ineligible_when_hard_fail(tmp_path: Path) -> None:
    """Stage1 hard_all_pass=False：不可晋级、top_k=[]、不写 Stage2 conditions。"""
    p_cond, p_rep, p_raw = _synthetic_stage1(tmp_path)
    rep = json.loads(p_rep.read_text(encoding="utf-8"))
    rep["hard_all_pass"] = False
    p_rep.write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    out_sel = tmp_path / "selection.json"
    out_s2 = tmp_path / "stage2_conditions.json"
    cmd = [sys.executable, str(OPT / "select_vllm106_stage1.py"),
           "--stage1-json", str(p_rep), "--stage1-raw", str(p_raw), "--conditions", str(p_cond),
           "--k", "10", "--out-selection", str(out_sel), "--out-stage2-conditions", str(out_s2),
           "--s60-file", str(tmp_path / "s60.json")]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 3
    sel = json.loads(out_sel.read_text(encoding="utf-8"))
    assert sel["check"]["eligible"] is False and sel["top_k"] == []
    assert not out_s2.exists()


def test_selector_ineligible_when_structural_fail(tmp_path: Path) -> None:
    """W-3：raw structural_checks.rows_structural_fail>0 时不可晋级（硬门槛）。"""
    p_cond, p_rep, p_raw = _synthetic_stage1(tmp_path)
    raw = json.loads(p_raw.read_text(encoding="utf-8"))
    raw["structural_checks"]["rows_structural_fail"] = 1
    raw["structural_checks"]["rows_structural_ok"] = 59
    p_raw.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    out_sel = tmp_path / "selection.json"
    out_s2 = tmp_path / "stage2_conditions.json"
    cmd = [sys.executable, str(OPT / "select_vllm106_stage1.py"),
           "--stage1-json", str(p_rep), "--stage1-raw", str(p_raw), "--conditions", str(p_cond),
           "--k", "10", "--out-selection", str(out_sel), "--out-stage2-conditions", str(out_s2),
           "--s60-file", str(tmp_path / "s60.json")]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 3
    sel = json.loads(out_sel.read_text(encoding="utf-8"))
    assert sel["check"]["eligible"] is False
    assert any("rows_structural_fail" in e for e in sel["check"]["errors"])
    assert sel["top_k"] == [] and not out_s2.exists()


def test_output_order_check() -> None:
    """_check_outputs_order：顺序/请求 id/prompt ids 校验正常与异常路径。"""
    from types import SimpleNamespace

    def _o(rid, ids):
        return SimpleNamespace(request_id=rid, prompt_token_ids=list(ids))

    assert R._check_outputs_order([_o("5", [1, 2]), _o("6-abcdef12", [3])], [[1, 2], [3]]) is None
    for outs, ids in (
        ([_o("5", [1, 2])], [[1, 2], [3]]),                 # 数量不一致
        ([_o("5", [9, 2])], [[1, 2]]),                      # prompt ids 不匹配
        ([_o("6", [1]), _o("5", [2])], [[1], [2]]),         # 非升序
        ([_o("bad", [1])], [[1]]),                          # 非数字前缀
    ):
        try:
            R._check_outputs_order(outs, ids)
            raise AssertionError("expected RuntimeError")
        except RuntimeError:
            pass


def test_stage_context_smoke_tag_guard() -> None:
    """smoke 不能使用正式 tag（避免污染正式 raw）。"""
    import argparse

    args = argparse.Namespace(stage="smoke", tag="measure_v2_vllm106_stage1", conditions="")
    try:
        R._stage_context(args)
        raise AssertionError("expected SystemExit")
    except SystemExit:
        pass
