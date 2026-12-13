"""τ 标定：p99 口径、max(0,·)、triggerable / insufficient、tau_layer 展开、calib 校验。"""

from __future__ import annotations

import math

import numpy as np
import pytest

from cx_steer.calib import (
    build_calib_json,
    calibrate_tau,
    load_calib,
    p99,
    save_calib,
    tau_layer_array,
    validate_calib,
)
from cx_steer.compat import compute_tau_calib_meta_sha256
from cx_steer.errors import ContractError
from cx_steer.types import CalibData, CalibLayer, LayerGroup


# --------------------------------------------------------------------------
# p99
# --------------------------------------------------------------------------
def test_p99_linear_default():
    values = list(range(1, 101))
    assert p99(values) == pytest.approx(float(np.percentile(values, 99)))
    assert p99([5.0]) == 5.0
    assert p99([-3.0, -2.0, -1.0]) < 0.0


def test_p99_empty_raises():
    with pytest.raises(ContractError):
        p99([])


def test_p99_rejects_non_finite():
    with pytest.raises(ContractError):
        p99([1.0, float("nan")])
    with pytest.raises(ContractError):
        p99([1.0, float("inf")])


# --------------------------------------------------------------------------
# calibrate_tau
# --------------------------------------------------------------------------
def _positive_samples(n: int = 100) -> list[float]:
    return [0.1 + 0.01 * i for i in range(n)]


def _negative_samples(n: int = 100) -> list[float]:
    return [-0.1 - 0.01 * i for i in range(n)]


def test_negative_q_gives_zero_tau_and_not_triggerable(qwen36):
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        qwen36, {0: _negative_samples(), 1: _negative_samples(60)}
    )
    assert tau_gdn == 0.0 and tau_qsa == 0.0
    gdn = meta["groups"]["GDN"]
    assert gdn["bucket"] == "GDN" and gdn["group"] == 0
    assert gdn["p99"] < 0.0, "meta 记 p99 原始值"
    assert gdn["tau"] == 0.0, "tau = max(0, p99)"
    assert gdn["triggerable"] is False
    assert gdn["insufficient"] is False
    assert meta["groups"]["QSA"]["bucket"] == "QSA"
    assert meta_sha == compute_tau_calib_meta_sha256(meta)

    # D5 行为语义：triggerable=false 只表高分位非正，不是「capping 不触发」
    q, tau, s = 0.5, 0.0, 0.8
    assert max(s * q - tau, 0.0) > 0.0, "τ=0 时线上 q>0 仍触发 capping"


def test_positive_samples_give_positive_tau(qwen4):
    samples = _positive_samples()
    tau_gdn, tau_qsa, meta, _ = calibrate_tau(
        qwen4, {0: samples, 1: [2.0 * v for v in samples]}
    )
    assert tau_gdn > 0.0 and tau_qsa > tau_gdn
    assert tau_gdn == pytest.approx(max(0.0, p99(samples)))
    assert meta["groups"]["GDN"]["triggerable"] is True
    assert meta["groups"]["QSA"]["triggerable"] is True
    assert meta["quantile_method"] == "linear"
    assert meta["sample_floor"] == 10
    assert meta["schema_version"] >= 1
    assert meta["model_key"] == qwen4.key


def test_group_buckets_are_independent(qwen36):
    """不跨组混合：QSA 组样本全负 → tau_qsa=0，GDN 组全正 → tau_gdn>0。"""
    tau_gdn, tau_qsa, meta, _ = calibrate_tau(
        qwen36, {0: _positive_samples(), 1: _negative_samples()}
    )
    assert tau_gdn > 0.0 and tau_qsa == 0.0
    assert meta["groups"]["QSA"]["triggerable"] is False
    assert meta["groups"]["GDN"]["triggerable"] is True


def test_insufficient_samples_are_flagged_not_failed(qwen36):
    few = _positive_samples(5)
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        qwen36, {0: few, 1: few}, sample_floor=10
    )
    gdn = meta["groups"]["GDN"]
    assert gdn["sample_size"] == 5
    assert gdn["insufficient"] is True
    assert gdn["triggerable"] is False, "样本不足时 triggerable 强制 False"
    assert tau_gdn == pytest.approx(max(0.0, p99(few))), "τ 照算，不 fail-fast"
    assert tau_gdn > 0.0
    assert meta_sha == compute_tau_calib_meta_sha256(meta)


def test_missing_group_samples_raise(qwen36):
    with pytest.raises(ContractError, match="QSA"):
        calibrate_tau(qwen36, {0: _positive_samples()})


def test_ga_coverage_counts(qwen36):
    _, _, meta, _ = calibrate_tau(
        qwen36,
        {0: _positive_samples(), 1: _positive_samples()},
        g_a_by_sample=[1.5, 2.0, 1.0, 0.5, 0.9, 1.0],
    )
    assert meta["g_a_coverage"] == {"gt1": 2, "eq1": 2, "lt1": 2}

    _, _, meta_empty, _ = calibrate_tau(
        qwen36, {0: _positive_samples(), 1: _positive_samples()}
    )
    assert meta_empty["g_a_coverage"] == {"gt1": 0, "eq1": 0, "lt1": 0}

    _, _, meta_pre, _ = calibrate_tau(
        qwen36,
        {0: _positive_samples(), 1: _positive_samples()},
        g_a_by_sample={"gt1": 7, "eq1": 3, "lt1": 11},
    )
    assert meta_pre["g_a_coverage"] == {"gt1": 7, "eq1": 3, "lt1": 11}


def test_meta_layers_coverage_follows_profile(qwen36):
    _, _, meta, _ = calibrate_tau(
        qwen36, {0: _positive_samples(), 1: _positive_samples()}
    )
    layers = meta["layers"]
    assert layers["injectable"] == list(range(1, qwen36.num_layers))
    assert 0 not in layers["injectable"], "layer 0 无方向、不在覆盖集合内"
    assert layers["by_bucket"]["QSA"] == list(range(3, qwen36.num_layers, 4))


# --------------------------------------------------------------------------
# tau_layer_array
# --------------------------------------------------------------------------
def test_tau_layer_array_fills_every_layer_by_group(qwen4):
    calib = {"tau_gdn": 0.25, "tau_qsa": 0.5, "layers": {}}
    arr = tau_layer_array(qwen4, calib)
    assert len(arr) == qwen4.num_layers
    for layer in range(qwen4.num_layers):
        expected = 0.5 if int(qwen4.group_of(layer)) == int(LayerGroup.QSA) else 0.25
        assert arr[layer] == expected
    assert arr[0] == 0.25, "layer 0 空行照填（kernel 不读、表必须全索引）"


def test_tau_layer_array_accepts_calib_data(qwen36):
    calib = CalibData(tau_gdn=0.0, tau_qsa=1.5)
    arr = tau_layer_array(qwen36, calib)
    assert len(arr) == qwen36.num_layers
    assert arr[0] == 0.0
    assert arr[3] == 1.5


def test_tau_layer_array_requires_tau(qwen36):
    with pytest.raises(ContractError, match="tau"):
        tau_layer_array(qwen36, {"layers": {}})


# --------------------------------------------------------------------------
# build_calib_json / validate_calib
# --------------------------------------------------------------------------
def _layers(profile, indices) -> dict[int, CalibLayer]:
    return {
        int(l): CalibLayer(
            layer=int(l),
            group=int(profile.group_of(int(l))),
            p_bar=0.01 * int(l),
            h_norm=1.0 + 0.1 * int(l),
            sigma=0.5,
            read_gate_stats={"mean": 0.2},
            write_gate_stats={"mean": 0.3},
        )
        for l in indices
    }


def test_build_calib_json_shape(qwen4):
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        qwen4, {0: _positive_samples(), 1: _positive_samples()}
    )
    layers = _layers(qwen4, [4, 5, 7])
    payload = build_calib_json(qwen4, layers, tau_gdn, tau_qsa, meta, meta_sha)

    assert payload["tau_gdn"] == tau_gdn
    assert payload["tau_qsa"] == tau_qsa
    assert payload["tau_calib_meta"] == meta
    assert payload["tau_calib_meta_sha256"] == meta_sha
    assert set(payload["layers"]) == {"4", "5", "7"}
    assert payload["layers"]["7"]["layer_group"] == "QSA"
    assert payload["layers"]["4"]["layer_group"] == "GDN"
    for item in payload["layers"].values():
        assert set(item) == {
            "p_bar",
            "h_norm",
            "sigma",
            "layer_group",
            "read_gate_stats",
            "write_gate_stats",
        }
    validate_calib(qwen4, payload)


def test_validate_calib_allows_tau_zero(qwen4):
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        qwen4, {0: _negative_samples(), 1: _negative_samples()}
    )
    assert tau_gdn == 0.0 and tau_qsa == 0.0
    payload = build_calib_json(qwen4, _layers(qwen4, [4, 7]), 0.0, 0.0, meta, meta_sha)
    # τ=0 合法，不得当缺值
    validate_calib(qwen4, payload)


def test_validate_calib_allows_layer_subset(qwen4):
    payload = {
        "tau_gdn": 0.1,
        "tau_qsa": 0.2,
        "layers": {"4": {"p_bar": 0.0, "h_norm": 1.0, "sigma": 0.5, "layer_group": "GDN"}},
    }
    validate_calib(qwen4, payload)


def test_validate_calib_rejects_negative_tau(qwen4):
    payload = {
        "tau_gdn": -0.1,
        "tau_qsa": 0.2,
        "layers": {"4": {"p_bar": 0.0, "h_norm": 1.0, "sigma": 0.5, "layer_group": "GDN"}},
    }
    with pytest.raises(ContractError, match="tau_gdn"):
        validate_calib(qwen4, payload)


def test_validate_calib_rejects_missing_tau(qwen4):
    with pytest.raises(ContractError, match="tau_gdn"):
        validate_calib(qwen4, {"tau_qsa": 0.2, "layers": {}})


def test_validate_calib_rejects_non_finite_tau(qwen4):
    with pytest.raises(ContractError, match="tau_qsa"):
        validate_calib(qwen4, {"tau_gdn": 0.0, "tau_qsa": math.inf, "layers": {}})


def test_validate_calib_rejects_nan_sigma(qwen4):
    payload = {
        "tau_gdn": 0.1,
        "tau_qsa": 0.2,
        "layers": {"7": {"p_bar": 0.0, "h_norm": 1.0, "sigma": float("nan"), "layer_group": "QSA"}},
    }
    with pytest.raises(ContractError, match="sigma"):
        validate_calib(qwen4, payload)


def test_validate_calib_rejects_non_positive_sigma(qwen4):
    payload = {
        "tau_gdn": 0.1,
        "tau_qsa": 0.2,
        "layers": {"7": {"p_bar": 0.0, "h_norm": 1.0, "sigma": 0.0, "layer_group": "QSA"}},
    }
    with pytest.raises(ContractError, match="sigma"):
        validate_calib(qwen4, payload)


def test_validate_calib_rejects_non_finite_p_bar(qwen4):
    payload = {
        "tau_gdn": 0.1,
        "tau_qsa": 0.2,
        "layers": {"4": {"p_bar": math.inf, "h_norm": 1.0, "sigma": 0.5}},
    }
    with pytest.raises(ContractError, match="p_bar"):
        validate_calib(qwen4, payload)


def test_validate_calib_rejects_layer_group_mismatch(qwen4):
    """层组以 profile.layer_types 为权威（layer 7 是 QSA，不得标 GDN）。"""
    payload = {
        "tau_gdn": 0.1,
        "tau_qsa": 0.2,
        "layers": {"7": {"p_bar": 0.0, "h_norm": 1.0, "sigma": 0.5, "layer_group": "GDN"}},
    }
    with pytest.raises(ContractError, match="layer_group"):
        validate_calib(qwen4, payload)


def test_validate_calib_rejects_out_of_range_layer(qwen4):
    payload = {
        "tau_gdn": 0.1,
        "tau_qsa": 0.2,
        "layers": {
            str(qwen4.num_layers): {"p_bar": 0.0, "h_norm": 1.0, "sigma": 0.5}
        },
    }
    with pytest.raises(ContractError, match="越界"):
        validate_calib(qwen4, payload)


def test_validate_calib_rejects_meta_sha_drift(qwen4):
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        qwen4, {0: _positive_samples(), 1: _positive_samples()}
    )
    payload = build_calib_json(qwen4, _layers(qwen4, [4]), tau_gdn, tau_qsa, meta, meta_sha)
    payload["tau_calib_meta"]["groups"]["GDN"]["sample_size"] += 1
    with pytest.raises(ContractError, match="tau_calib_meta_sha256"):
        validate_calib(qwen4, payload)


# --------------------------------------------------------------------------
# 落盘
# --------------------------------------------------------------------------
def test_save_load_calib_roundtrip(tmp_path, qwen4):
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        qwen4, {0: _positive_samples(), 1: _positive_samples()}
    )
    payload = build_calib_json(qwen4, _layers(qwen4, [4, 7]), tau_gdn, tau_qsa, meta, meta_sha)
    path = tmp_path / "calib.json"
    save_calib(path, payload)
    loaded = load_calib(path)
    assert loaded == payload
    validate_calib(qwen4, loaded)
    assert "\\u" not in path.read_text(encoding="utf-8")


def test_save_calib_accepts_calib_data(tmp_path, qwen4):
    calib = CalibData(
        layers={4: CalibLayer(layer=4, group=0, p_bar=0.1, h_norm=1.0, sigma=0.5)},
        tau_gdn=0.0,
        tau_qsa=0.0,
    )
    path = tmp_path / "calib.json"
    save_calib(path, calib)
    loaded = load_calib(path)
    assert loaded["layers"]["4"]["layer_group"] == "GDN"
    assert loaded["tau_gdn"] == 0.0
    validate_calib(qwen4, loaded)
