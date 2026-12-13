"""probe 契约测试（§9.6）：合法样本放行、各失败档 fail-fast、快照分组与 clamp 档位。"""

from __future__ import annotations

import json
import math

import pytest

from cx_steer.errors import FailFast
from cx_steer.probe import (
    CONTROL_TAG,
    DAMPED_TAG,
    clamp_plan_for_g,
    gain_from_raw,
    load_activations,
    load_probe_set,
    sigma_from_inv_sigma,
    validate_probe_set,
)

UNIT_KEY = "L24#3#0"


def probe_doc(**over):
    """合法基线：κ=0.8、control g_raw=1、damped g_raw=0.75 → g_a=0.8（扫描集上界）。"""
    doc = {
        "unit_key": UNIT_KEY,
        "layer": 24,
        "dir_slot": 3,
        "unit_role": 0,
        "alpha_abs": 0.3,
        "kappa": 0.8,
        "p_bar": 2.0,
        "inv_sigma": 2.0,
        "rounds": {"control": {"g_raw": 1.0}, "damped": {"g_raw": 0.75}},
    }
    doc.update(over)
    return doc


def write_probe(tmp_path, doc, name="probe_set.json"):
    path = tmp_path / name
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def write_activations(tmp_path, rows, name="probe_activations.jsonl"):
    path = tmp_path / name
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    return path


def act_rows(n=5, unit_key=UNIT_KEY, p_dev=1.0, p_bar=2.0, inv_sigma=2.0):
    return [
        {
            "unit_key": unit_key,
            "token_idx": i,
            "p_dev": p_dev,
            "p_bar": p_bar,
            "inv_sigma": inv_sigma,
        }
        for i in range(n)
    ]


# --------------------------------------------------------------------------
# 合法样本
# --------------------------------------------------------------------------
def test_valid_probe_passes(tmp_path):
    units = load_probe_set(write_probe(tmp_path, probe_doc()))
    assert len(units) == 1
    ps = units[0]
    assert ps.unit_key == UNIT_KEY
    assert ps.rounds[CONTROL_TAG].g_raw == 1.0
    validate_probe_set(ps)  # 不抛
    assert ps.gain(CONTROL_TAG) == 1.0
    assert ps.gain(DAMPED_TAG) == pytest.approx(0.8, abs=1e-7)   # binary32 语义
    assert ps.sigma == pytest.approx(0.5, abs=1e-12)
    assert ps.source_path == str(tmp_path / "probe_set.json")


def test_valid_probe_with_profile(tmp_path, qwen36):
    units = load_probe_set(write_probe(tmp_path, probe_doc(layer=39)))
    validate_probe_set(units[0], profile=qwen36)


def test_multi_unit_documents_are_independent(tmp_path):
    doc = {
        "units": [
            probe_doc(),
            probe_doc(unit_key="L31#5#0", layer=31, dir_slot=5, p_bar=1.5),
        ]
    }
    units = load_probe_set(write_probe(tmp_path, doc))
    assert [u.unit_key for u in units] == [UNIT_KEY, "L31#5#0"]
    for unit in units:
        validate_probe_set(unit)


def test_duplicate_unit_key_fails_fast(tmp_path):
    doc = {"units": [probe_doc(), probe_doc()]}
    with pytest.raises(FailFast, match="重复"):
        load_probe_set(write_probe(tmp_path, doc))


# --------------------------------------------------------------------------
# fail-fast 档位
# --------------------------------------------------------------------------
def test_kappa_equal_min_fails_fast(tmp_path):
    # κ=0.2 等号：g_raw∈(−4,0]，g_raw≥0 只剩 g_raw=0 → g_a=0.8 单点、无跨度
    doc = probe_doc(kappa=0.2, rounds={"control": {"g_raw": 1.0}, "damped": {"g_raw": 0.0}})
    ps = load_probe_set(write_probe(tmp_path, doc))[0]
    with pytest.raises(FailFast, match="kappa"):
        validate_probe_set(ps)


def test_kappa_equal_min_allowed_in_negative_gain_mode(tmp_path):
    doc = probe_doc(
        kappa=0.2,
        negative_gain=True,
        rounds={"control": {"g_raw": 1.0}, "damped": {"g_raw": -0.5}},
    )
    ps = load_probe_set(write_probe(tmp_path, doc))[0]
    validate_probe_set(ps)  # 下界改 0、g_raw 下界仍按 1−1/κ
    assert ps.gain(DAMPED_TAG) == pytest.approx(0.7, abs=1e-7)


def test_negative_gain_requires_flag(tmp_path):
    doc = probe_doc(rounds={"control": {"g_raw": 1.0}, "damped": {"g_raw": -0.5}})
    ps = load_probe_set(write_probe(tmp_path, doc))[0]
    with pytest.raises(FailFast, match="negative_gain"):
        validate_probe_set(ps)


def test_g_a_above_scan_max_fails_fast(tmp_path):
    # κ=0.83, g_raw=0.8 → g_a≈0.834 > 0.8
    doc = probe_doc(kappa=0.83, rounds={"control": {"g_raw": 1.0}, "damped": {"g_raw": 0.8}})
    ps = load_probe_set(write_probe(tmp_path, doc))[0]
    assert gain_from_raw(0.8, 0.83) > 0.8
    with pytest.raises(FailFast, match="扫描集"):
        validate_probe_set(ps)


def test_single_scan_point_fails_fast(tmp_path):
    # 两轮 g_raw 相同 → control/damped 无跨度、有效扫描点数 <2
    doc = probe_doc(rounds={"control": {"g_raw": 1.0}, "damped": {"g_raw": 1.0}})
    ps = load_probe_set(write_probe(tmp_path, doc))[0]
    with pytest.raises(FailFast, match="扫描"):
        validate_probe_set(ps)


def test_missing_damped_round_fails_fast(tmp_path):
    doc = probe_doc(rounds={"control": {"g_raw": 1.0}})
    ps = load_probe_set(write_probe(tmp_path, doc))[0]
    with pytest.raises(FailFast, match="damped"):
        validate_probe_set(ps)


def test_control_round_must_be_gain_one(tmp_path):
    doc = probe_doc(rounds={"control": {"g_raw": 0.9}, "damped": {"g_raw": 0.75}})
    ps = load_probe_set(write_probe(tmp_path, doc))[0]
    with pytest.raises(FailFast, match="control"):
        validate_probe_set(ps)


def test_unit_role_derived_fails_fast(tmp_path):
    ps = load_probe_set(write_probe(tmp_path, probe_doc(unit_role=1)))[0]
    with pytest.raises(FailFast, match="unit_role"):
        validate_probe_set(ps)


def test_layer_zero_fails_fast(tmp_path):
    ps = load_probe_set(write_probe(tmp_path, probe_doc(layer=0)))[0]
    with pytest.raises(FailFast, match="layer"):
        validate_probe_set(ps)


def test_layer_outside_profile_fails_fast(tmp_path, qwen36):
    ps = load_probe_set(write_probe(tmp_path, probe_doc(layer=qwen36.num_layers)))[0]
    with pytest.raises(FailFast, match="可注入层"):
        validate_probe_set(ps, profile=qwen36)


def test_missing_probe_field_fails_fast(tmp_path):
    doc = probe_doc()
    del doc["inv_sigma"]
    with pytest.raises(FailFast, match="inv_sigma"):
        load_probe_set(write_probe(tmp_path, doc))


# --------------------------------------------------------------------------
# probe_activations
# --------------------------------------------------------------------------
def test_activations_grouped_and_sorted(tmp_path):
    rows = act_rows(n=3)
    rows.reverse()
    rows.append(
        {"unit_key": "L31#5#0", "token_idx": 7, "p_dev": 0.1, "p_bar": 1.5, "inv_sigma": 4.0}
    )
    acts = load_activations(write_activations(tmp_path, rows))
    assert acts.unit_keys() == [UNIT_KEY, "L31#5#0"]
    assert [r.token_idx for r in acts[UNIT_KEY]] == [0, 1, 2]
    assert acts["L31#5#0"][0].p_bar == 1.5
    assert acts.path.endswith("probe_activations.jsonl")


def test_activations_missing_field_fails_fast(tmp_path):
    rows = act_rows(n=2)
    del rows[0]["p_dev"]
    with pytest.raises(FailFast, match="p_dev"):
        load_activations(write_activations(tmp_path, rows))


def test_activations_nan_fails_fast(tmp_path):
    rows = act_rows(n=2)
    rows[0]["p_dev"] = float("nan")
    with pytest.raises(FailFast, match="p_dev"):
        load_activations(write_activations(tmp_path, rows))


def test_activations_duplicate_token_fails_fast(tmp_path):
    rows = act_rows(n=2)
    rows[1]["token_idx"] = rows[0]["token_idx"]
    with pytest.raises(FailFast, match="重复"):
        load_activations(write_activations(tmp_path, rows))


def test_activations_missing_file_fails_fast(tmp_path):
    with pytest.raises(FailFast):
        load_activations(tmp_path / "nope.jsonl")


# --------------------------------------------------------------------------
# clamp 档位（§5.5 Step 3）
# --------------------------------------------------------------------------
def test_clamp_plan_per_gain_branch():
    sigma = sigma_from_inv_sigma(2.0)
    assert sigma == pytest.approx(0.5, abs=1e-12)

    lo, hi = clamp_plan_for_g(1.8, 2.0, sigma)  # g_a>1 → neg_finite
    assert lo == pytest.approx(0.5, abs=1e-12) and math.isfinite(lo)
    assert hi == math.inf

    lo, hi = clamp_plan_for_g(0.8, 2.0, sigma)  # g_a<1 → pos_finite
    assert lo == -math.inf
    assert hi == pytest.approx(3.5, abs=1e-12) and math.isfinite(hi)

    lo, hi = clamp_plan_for_g(1.0, 2.0, sigma)  # g_a==1 → both 双侧有限
    assert lo == pytest.approx(0.5, abs=1e-12)
    assert hi == pytest.approx(3.5, abs=1e-12)


def test_clamp_plan_rejects_bad_sigma():
    with pytest.raises(FailFast):
        clamp_plan_for_g(0.8, 2.0, 0.0)
