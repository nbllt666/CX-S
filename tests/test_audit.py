"""审计组装（§10.5 / §11）与 Step 6 缓冲账本 / TTFT 加总契约的测试。"""

from __future__ import annotations

import json

import numpy as np
import pytest

from cx_steer.audit import (
    AUDIT_FIELDS,
    account_audit_buffer,
    build_audit_row,
    check_ttft_breakdown,
    clamp_hit_counts,
    d_offsets,
    derive_clamp_side,
    dump_audit_jsonl,
)
from cx_steer.errors import ContractError
from cx_steer.types import ClampSide, InjectUnit


def mk_unit(*, layer=12, slot=3, role=0, g_raw=1.5, g=1.2,
            clamp_lo=-3.0, clamp_hi=3.0) -> InjectUnit:
    return InjectUnit(
        layer=layer, dir_slot=slot, layer_group=0,
        alpha_abs=1.5, g=g, g_raw=g_raw, p_bar=0.5, inv_sigma=1.0,
        clamp_lo=clamp_lo, clamp_hi=clamp_hi,
        write_weight=(0.25, 0.25, 0.25, 0.25),
        unit_role=role,
    )


def test_derive_clamp_side() -> None:
    assert derive_clamp_side(-3.0, float("inf")) == ClampSide.NEG_FINITE
    assert derive_clamp_side(float("-inf"), 3.0) == ClampSide.POS_FINITE
    assert derive_clamp_side(-3.0, 3.0) == ClampSide.BOTH
    with pytest.raises(ValueError):
        derive_clamp_side(float("-inf"), float("inf"))
    # 与 InjectUnit.clamp_side 派生口径一致
    assert mk_unit(clamp_lo=-3.0, clamp_hi=float("inf")).clamp_side == ClampSide.NEG_FINITE


def test_clamp_hit_counts_identities() -> None:
    records = [
        {"clamp_side": "neg_finite", "hit_lo": True, "hit_hi": False},
        {"clamp_side": "neg_finite", "hit_lo": False, "hit_hi": False},
        {"clamp_side": "pos_finite", "hit_hi": True, "hit_lo": False},
        {"clamp_side": "pos_finite", "hit_hi": False, "hit_lo": False},
        {"clamp_side": "both", "hit_lo": True, "hit_hi": False},
        {"clamp_side": "both", "hit_lo": False, "hit_hi": True},
        {"clamp_side": "both", "hit_lo": True, "hit_hi": True},
        {"clamp_side": "both", "hit_lo": False, "hit_hi": False},
    ]
    counts = clamp_hit_counts(records)
    assert counts == {
        "clamp_hit_neg": 1,
        "clamp_hit_pos": 1,
        "clamp_hit_both": 3,
        "clamp_hit_sat": 5,
        "clamp_hit_pos_upper": 3,
    }
    assert counts["clamp_hit_sat"] == (
        counts["clamp_hit_neg"] + counts["clamp_hit_pos"] + counts["clamp_hit_both"]
    )
    # pos_upper = pos + both 档 hit_hi(2)
    assert counts["clamp_hit_pos_upper"] == counts["clamp_hit_pos"] + 2

    assert clamp_hit_counts([]) == {
        "clamp_hit_neg": 0, "clamp_hit_pos": 0, "clamp_hit_both": 0,
        "clamp_hit_sat": 0, "clamp_hit_pos_upper": 0,
    }


def test_clamp_hit_counts_rejects_inconsistent_records() -> None:
    # neg_finite 档 clamp_hi=+INF，hit_hi 不可能为真；若声称命中则 sat 恒等式必破
    with pytest.raises(ContractError):
        clamp_hit_counts([{"clamp_side": "neg_finite", "hit_lo": False, "hit_hi": True}])
    with pytest.raises(ContractError):
        clamp_hit_counts([{"clamp_side": "none", "hit_lo": True, "hit_hi": False}])


def test_d_offsets_only_single_sided() -> None:
    rows = [
        {"clamp_side": "neg_finite", "p_bar": 1.0, "p_tgt": 0.8},   # 0.2
        {"clamp_side": "neg_finite", "p_bar": 1.0, "p_tgt": 1.1},   # 0（不出界）
        {"clamp_side": "pos_finite", "p_bar": 1.0, "p_tgt": 1.3},   # 0.3
        {"clamp_side": "pos_finite", "p_bar": 1.0, "p_tgt": 0.9},   # 0
        # both 档数值再大也不得污染 d_neg / d_pos
        {"clamp_side": "both", "p_bar": 1.0, "p_tgt": -50.0},
        {"clamp_side": "both", "p_bar": 1.0, "p_tgt": 50.0},
    ]
    out = d_offsets(rows)
    assert out["d_neg"] == pytest.approx((0.2 + 0.0) / 2)
    assert out["d_pos"] == pytest.approx((0.3 + 0.0) / 2)


def test_d_offsets_none_when_no_single_sided_unit() -> None:
    out = d_offsets([{"clamp_side": "both", "p_bar": 1.0, "p_tgt": 9.0}])
    assert out == {"d_neg": None, "d_pos": None}


def test_build_audit_row_covers_all_fields() -> None:
    derived = mk_unit(slot=5, role=1, g_raw=float("nan"), g=0.5)
    row = build_audit_row(
        ts=1730000000.5,
        request_id=7,
        agent_id=2,
        preset_version=3,
        rules_version=4,
        dynamics_model_id="dyn-v1",
        dynamics_adapter_version="adapter-9",
        compat_sha256="a" * 64,
        chat_template_sha256="b" * 64,
        dir_registry_sha256="c" * 64,
        mapping_GA_sha256="d" * 64,
        assistant_axis_sha256="e" * 64,
        tau_gdn=0.0,
        tau_qsa=1.25,
        omega_tilde_layer_sha256="f" * 64,
        tau_calib_meta_sha256="0" * 64,
        projection_path="A",
        coeff_source="decider",
        override_kappa=None,
        steer_ack={"applied": True, "units": 2, "layers": 1, "kappa": 0.83,
                   "dir_registry_sha256": "c" * 64, "device_flag": True},
        preset_patch_auto_authorize=False,
        layer_group_requested="QSA",
        layer_group_resolved="GDN",
        pair_declared_group="QSA",
        RSV_hash="1" * 16,
        c_vector=[0.1, -0.2, float("nan")],
        validity_mask=[True, False],
        P_q=[0.5, -0.5],
        u_q=0.25,
        mu=0.0,
        kappa=0.83,
        alpha_norm_set=[0.7],
        g_raw_set=[float("nan"), 1.5],
        inject_units=[mk_unit(), derived],
        clamp_side="neg_finite",
        d_neg=0.42,
        d_pos=None,
        replay_ref={"path": "replay_p_pre.jsonl", "sha256": "2" * 64},
        clamp_hit_neg=3,
        clamp_hit_pos=0,
        clamp_hit_both=1,
        clamp_hit_sat=4,
        clamp_hit_pos_upper=1,
        epsilon_clamp_applied=True,
        epsilon_group="GDN",
        epsilon_scale_factor=0.62,
        epsilon_scale_triggered_count=12,
        audit_truncated=False,
        audit_overflow_tokens=0,
        graph="G_fast",
        ttft_breakdown_ms={"decider": 0.4, "clamp": 0.4},
        ttft_breakdown_basis="critical",
        restore_calls=0,
        state_epoch=12052,
        incremental_tokens=4,
        prefix_tokens_total=12048,
        expert_hit_rate=0.983,
        prefetch_hit_rate=0.71,
        redundant_transfer_rate=0.09,
        window_spill_rate=0.02,
        consistency_level="L0",
        shadow_decode_kl=None,
        preset_switch_seq=[],
        switch_settle_rounds=0,
        output_token_ids_hash="3" * 64,
    )

    assert tuple(row) == AUDIT_FIELDS
    assert len(row) == 65
    # derived 单元 g_raw 是 NaN 哨兵 → JSON null（禁止回填 0 / 1.0）
    assert row["inject_units"][1]["g_raw"] is None
    assert row["inject_units"][0]["g_raw"] == 1.5
    assert row["g_raw_set"] == [None, 1.5]
    assert row["c_vector"] == [0.1, -0.2, None]
    assert row["d_pos"] is None
    # 未提供的可空字段填 None
    empty = build_audit_row()
    assert tuple(empty) == AUDIT_FIELDS
    assert all(v is None for v in empty.values())

    # numpy 标量 / 数组也要能序列化
    np_row = build_audit_row(ts=np.float64(1.5), state_epoch=np.int64(3),
                             c_vector=np.array([1.0, np.nan]))
    assert np_row["ts"] == 1.5 and np_row["state_epoch"] == 3
    assert np_row["c_vector"] == [1.0, None]


def test_dump_audit_jsonl_compact_and_utf8() -> None:
    rows = [
        build_audit_row(ts=1.0, graph="G_fast", consistency_level="L0"),
        build_audit_row(ts=2.0, coeff_source="debug_override", d_neg=None),
    ]
    text = dump_audit_jsonl(rows)
    lines = text.splitlines()
    assert len(lines) == 2
    assert text.endswith("\n")
    assert ", " not in lines[0] and '": ' not in lines[0]
    for line, row in zip(lines, rows):
        assert json.loads(line) == {k: v for k, v in row.items()}
    assert "G_fast" in lines[0]

    cn = dump_audit_jsonl([build_audit_row(graph="快速")])
    assert "快速" in cn and "\\u" not in cn


def test_dump_audit_jsonl_serializes_inf_clamp_bounds() -> None:
    """单侧有限钳位的 `±INF` 必须能落进 JSON 行（用字符串哨兵，不与 null/NaN 混淆）。"""
    row = build_audit_row(inject_units=[mk_unit(clamp_lo=-3.0, clamp_hi=float("inf"))])
    text = dump_audit_jsonl([row])
    data = json.loads(text)
    unit = data["inject_units"][0]
    assert unit["clamp_hi"] == "inf"
    assert unit["clamp_lo"] == -3.0
    assert unit["clamp_side"] == ClampSide.NEG_FINITE
    assert "Infinity" not in text and "NaN" not in text


def test_account_audit_buffer() -> None:
    ok = account_audit_buffer(max_units=64, max_tokens=4096, produced_tokens=4096)
    assert ok["audit_truncated"] is False
    assert ok["audit_overflow_tokens"] == 0
    assert ok["buffer_bytes_per_token"] == 64 * 8
    assert ok["buffer_bytes_per_device"] == 64 * 4096 * 8 == 2 * 1024 * 1024
    assert ok["written_tokens"] == 4096

    over = account_audit_buffer(max_units=64, max_tokens=4096, produced_tokens=5000)
    assert over["audit_truncated"] is True
    assert over["audit_overflow_tokens"] == 904
    assert over["written_tokens"] == 4096  # 溢出 token 不写入，但显式计数，不静默

    with pytest.raises(ContractError):
        account_audit_buffer(max_units=0, max_tokens=4096, produced_tokens=1)
    with pytest.raises(ContractError):
        account_audit_buffer(max_units=64, max_tokens=4096, produced_tokens=-1)


def test_check_ttft_breakdown_critical_sum() -> None:
    breakdown = {
        "decider": 0.4, "steer_parse": 0.5, "incremental": 11.2,
        "first_decode": 24.6, "ple": 0.2, "expert": 0.5,
        "predictor": 0.9, "clamp": 0.4,
    }
    check_ttft_breakdown(breakdown, 38.7)          # §10.3 典型样本
    check_ttft_breakdown(breakdown, 38.7000001)    # round 到 3 位后相等

    with pytest.raises(ContractError):
        check_ttft_breakdown(breakdown, 38.8)
    with pytest.raises(ContractError):
        check_ttft_breakdown(breakdown, 38.7, basis="wall")
    with pytest.raises(ContractError):
        check_ttft_breakdown({}, 0.0)
    with pytest.raises(ContractError):
        check_ttft_breakdown({"a": float("nan")}, 0.0)
