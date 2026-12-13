"""compat 哈希链：生成 → 校验往返、任一篡改必抛 CompatMismatch。"""

from __future__ import annotations

import copy

import numpy as np
import pytest

from cx_steer.compat import (
    PROJECTION_PATHS,
    build_compat,
    compute_assistant_axis_sha256,
    compute_compat_self_sha256,
    compute_omega_tilde_layer_sha256,
    compute_tau_calib_meta_sha256,
    load_compat,
    save_compat,
    validate_compat,
)
from cx_steer.errors import CompatMismatch, ContractError

_TAU_GDN = 0.25
_TAU_QSA = 0.5


def _meta(sample_size: int = 1000) -> dict:
    return {
        "schema_version": 1,
        "model_key": "qwen4-35b-a3b",
        "quantile_method": "linear",
        "sample_floor": 10,
        "g_a_coverage": {"gt1": 300, "eq1": 200, "lt1": 500},
        "groups": {
            "GDN": {"sample_size": sample_size, "p99": 0.25, "tau": 0.25, "triggerable": True},
            "QSA": {"sample_size": sample_size, "p99": 0.50, "tau": 0.50, "triggerable": True},
        },
    }


def _axis(profile, seed: int = 0) -> list[np.ndarray]:
    rng = np.random.default_rng(seed)
    return [rng.standard_normal(profile.hidden_size) for _ in range(profile.num_layers - 1)]


def _build(profile, *, axis=None, meta=None, tau_gdn=_TAU_GDN, tau_qsa=_TAU_QSA):
    axis = _axis(profile) if axis is None else axis
    meta = _meta() if meta is None else meta
    meta_sha = compute_tau_calib_meta_sha256(meta)
    compat = build_compat(
        profile,
        projection_path="A",
        chat_template_sha256="1" * 64,
        dir_registry_sha256="2" * 64,
        mapping_GA_sha256="3" * 64,
        axis_tensors=axis,
        tau_gdn=tau_gdn,
        tau_qsa=tau_qsa,
        tau_calib_meta_sha256=meta_sha,
    )
    ctx = {
        "dir_registry_sha256": "2" * 64,
        "mapping_GA_sha256": "3" * 64,
        "axis_tensors": axis,
        "tau_gdn": tau_gdn,
        "tau_qsa": tau_qsa,
        "tau_calib_meta_sha256": meta_sha,
    }
    return compat, ctx


def _check(profile, compat, ctx) -> None:
    validate_compat(compat, profile, **ctx)


def test_build_validate_roundtrip(profiles):
    for key in ("qwen36", "qwen4", "legacy"):
        profile = profiles[key]
        compat, ctx = _build(profile)
        _check(profile, compat, ctx)
        # 架构字段全来自 profile
        for field, want in profile.compat_fields().items():
            assert compat[field] == want
        assert compat["projection_path"] == "A"
        assert compat["sha256"] == compute_compat_self_sha256(compat)


def test_projection_path_enum(qwen36):
    for path in PROJECTION_PATHS:
        compat, ctx = _build(qwen36)
        compat["projection_path"] = path
        compat["sha256"] = compute_compat_self_sha256(compat)
        _check(qwen36, compat, ctx)


def test_build_rejects_bad_projection_path(qwen36):
    with pytest.raises(ContractError, match="projection_path"):
        build_compat(
            qwen36,
            projection_path="C",
            chat_template_sha256="1" * 64,
            dir_registry_sha256="2" * 64,
            mapping_GA_sha256="3" * 64,
            assistant_axis_sha256="4" * 64,
        )


def test_validate_rejects_bad_projection_path(qwen36):
    compat, ctx = _build(qwen36)
    bad = copy.deepcopy(compat)
    bad["projection_path"] = "B_whatever"
    bad["sha256"] = compute_compat_self_sha256(bad)
    with pytest.raises(CompatMismatch, match="projection_path"):
        _check(qwen36, bad, ctx)


def test_validate_rejects_tampered_hidden_size(qwen36):
    compat, ctx = _build(qwen36)
    bad = copy.deepcopy(compat)
    bad["hidden_size"] = qwen36.hidden_size + 1
    bad["sha256"] = compute_compat_self_sha256(bad)
    with pytest.raises(CompatMismatch, match="hidden_size"):
        _check(qwen36, bad, ctx)


def test_validate_rejects_missing_architecture_field(qwen4):
    compat, ctx = _build(qwen4)
    bad = copy.deepcopy(compat)
    del bad["hc_count"]
    bad["sha256"] = compute_compat_self_sha256(bad)
    with pytest.raises(CompatMismatch, match="hc_count"):
        _check(qwen4, bad, ctx)


def test_validate_rejects_stream_count_mismatch(qwen36):
    """qwen3.6 单流档案不得用 qwen4 的四流 compat（禁止静默兼容）。"""
    compat4, _ = _build(qwen36)
    bad = copy.deepcopy(compat4)
    bad["hc_count"] = 4
    bad["sha256"] = compute_compat_self_sha256(bad)
    with pytest.raises(CompatMismatch, match="hc_count"):
        _check(qwen36, bad, {})


def test_validate_rejects_tampered_axis_hash(qwen36):
    compat, ctx = _build(qwen36)
    bad = copy.deepcopy(compat)
    bad["assistant_axis_sha256"] = "0" * 64
    bad["sha256"] = compute_compat_self_sha256(bad)
    with pytest.raises(CompatMismatch, match="assistant_axis_sha256"):
        _check(qwen36, bad, ctx)


def test_validate_rejects_tampered_self_hash(qwen36):
    compat, ctx = _build(qwen36)
    bad = copy.deepcopy(compat)
    bad["sha256"] = "f" * 64
    with pytest.raises(CompatMismatch, match="sha256"):
        _check(qwen36, bad, ctx)


def test_validate_rejects_dir_registry_mismatch(qwen36):
    compat, ctx = _build(qwen36)
    ctx2 = dict(ctx, dir_registry_sha256="9" * 64)
    with pytest.raises(CompatMismatch, match="dir_registry_sha256"):
        _check(qwen36, compat, ctx2)


def test_validate_rejects_missing_hash_field(qwen4):
    compat, ctx = _build(qwen4)
    bad = copy.deepcopy(compat)
    bad["chat_template_sha256"] = ""
    bad["sha256"] = compute_compat_self_sha256(bad)
    with pytest.raises(CompatMismatch, match="chat_template_sha256"):
        _check(qwen4, bad, ctx)


def test_axis_tensor_count_is_num_layers_minus_one(qwen4):
    """layer 0 零行不在输入内：张量数恒为 num_layers−1。"""
    axis = _axis(qwen4)
    assert len(axis) == qwen4.num_layers - 1
    meta_sha = compute_tau_calib_meta_sha256(_meta())
    ok = compute_assistant_axis_sha256(qwen4, axis, _TAU_GDN, _TAU_QSA, meta_sha)
    with pytest.raises(ContractError, match="num_layers"):
        compute_assistant_axis_sha256(
            qwen4, axis + [np.zeros(qwen4.hidden_size)], _TAU_GDN, _TAU_QSA, meta_sha
        )
    with pytest.raises(ContractError, match="num_layers"):
        compute_assistant_axis_sha256(qwen4, axis[:-1], _TAU_GDN, _TAU_QSA, meta_sha)
    # 层序敏感：改 layer 1 张量 → 换哈希
    changed = [np.array(row) for row in axis]
    changed[0][0] += 0.5
    assert compute_assistant_axis_sha256(qwen4, changed, _TAU_GDN, _TAU_QSA, meta_sha) != ok


def test_axis_hash_rejects_wrong_hidden_dim(qwen36):
    axis = _axis(qwen36)
    axis[0] = np.zeros(qwen36.hidden_size - 1)
    with pytest.raises(ContractError, match="hidden_size"):
        compute_assistant_axis_sha256(
            qwen36, axis, _TAU_GDN, _TAU_QSA, compute_tau_calib_meta_sha256(_meta())
        )


def test_tau_and_meta_change_propagate_to_axis_hash(qwen36):
    axis = _axis(qwen36, seed=7)
    meta_sha_a = compute_tau_calib_meta_sha256(_meta(1000))
    meta_sha_b = compute_tau_calib_meta_sha256(_meta(900))
    assert meta_sha_a != meta_sha_b, "样本量变更必须换 meta 哈希"

    axis_sha_a = compute_assistant_axis_sha256(qwen36, axis, _TAU_GDN, _TAU_QSA, meta_sha_a)
    axis_sha_b = compute_assistant_axis_sha256(qwen36, axis, _TAU_GDN, _TAU_QSA, meta_sha_b)
    assert axis_sha_a != axis_sha_b, "meta 变更 → 轴哈希变更（第 4 项输入）"

    # τ 数值变更同样换轴哈希
    assert (
        compute_assistant_axis_sha256(qwen36, axis, 0.251, _TAU_QSA, meta_sha_a) != axis_sha_a
    )
    assert (
        compute_assistant_axis_sha256(qwen36, axis, _TAU_GDN, 0.501, meta_sha_a) != axis_sha_a
    )


def test_validate_detects_meta_sha_drift(qwen4):
    compat, ctx = _build(qwen4)
    drifted = dict(ctx, tau_calib_meta_sha256=compute_tau_calib_meta_sha256(_meta(10)))
    with pytest.raises(CompatMismatch, match="tau_calib_meta_sha256"):
        _check(qwen4, compat, drifted)


def test_omega_hash_covers_all_rows_including_uniform_sentinel(qwen4):
    n = qwen4.n_streams
    table = [[1.0 / n] * n for _ in range(qwen4.num_layers)]
    base = compute_omega_tilde_layer_sha256(table)
    assert compute_omega_tilde_layer_sha256([list(row) for row in table]) == base
    for layer in (0, 1, qwen4.num_layers - 1):
        tampered = [list(row) for row in table]
        tampered[layer][0] += 0.25
        assert compute_omega_tilde_layer_sha256(tampered) != base, f"layer {layer} 行未参与哈希"


def test_omega_hash_rejects_ragged_table(qwen4):
    with pytest.raises(ContractError, match="omega_tilde_layer"):
        compute_omega_tilde_layer_sha256([[1.0], [1.0, 0.0]])
    with pytest.raises(ContractError, match="omega_tilde_layer"):
        compute_omega_tilde_layer_sha256([])


def test_save_load_compat_roundtrip(tmp_path, qwen4):
    compat, ctx = _build(qwen4)
    path = tmp_path / "compat.json"
    save_compat(path, compat)
    text = path.read_text(encoding="utf-8")
    assert '"hidden_size": 2048' in text, "indent=2 落盘"
    assert "\\u" not in text, "ensure_ascii=False"
    loaded = load_compat(path)
    assert loaded == compat
    _check(qwen4, loaded, ctx)
