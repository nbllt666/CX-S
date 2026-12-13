"""Step 8（堆叠矩阵运算 + A10 + ε 归约）与 §5.2 / §5.4.1 Step 8 契约的测试。

全部维度来自 `ModelProfile`（qwen3.6 单流 / qwen4 四流），不硬编码 48 / 2560 / 4。
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from cx_steer.errors import ContractError
from cx_steer.profiles import get_profile
from cx_steer.scalar import compose_step
from cx_steer.step8 import (
    A10_TOL,
    EPS_MIN_BITS_ONE,
    Step8Input,
    a10_violation,
    apply_step8,
    assert_positive_float_bit_order,
    float_to_uint_bits,
    merge_two_devices,
    reduce_eps,
    reduce_eps_device,
    uint_bits_to_float,
)
from cx_steer.types import InjectUnit

QWEN36 = get_profile("qwen3.6-35b-a3b")
QWEN4 = get_profile("qwen4-35b-a3b")


def unit_vec(v: np.ndarray) -> np.ndarray:
    return np.asarray(v, dtype=np.float64) / float(np.linalg.norm(v))


def mk_unit(
    *,
    layer: int = 12,
    dir_slot: int,
    write_weight: tuple[float, ...],
    alpha_abs: float,
    g: float = 1.0,
    p_bar: float = 0.5,
    sigma: float = 100.0,
    group: int = 0,
) -> InjectUnit:
    return InjectUnit(
        layer=layer,
        dir_slot=dir_slot,
        layer_group=group,
        alpha_abs=alpha_abs,
        g=g,
        g_raw=1.0,
        p_bar=p_bar,
        inv_sigma=1.0 / sigma,
        clamp_lo=p_bar - 3.0 * sigma,
        clamp_hi=p_bar + 3.0 * sigma,
        write_weight=write_weight,
    )


def row_norms(mat: np.ndarray) -> np.ndarray:
    return np.linalg.norm(mat, axis=(1, 2))


@pytest.fixture(scope="module")
def skew_case() -> Step8Input:
    """qwen4 四流 + 偏斜层级 ω̃ + τ>0：capping 使 ‖Y‖ 增大，只有收尾 λ 能兜住 A10。"""
    S, D = QWEN4.n_streams, QWEN4.hidden_size
    rng = np.random.default_rng(2026)
    v1 = unit_vec(rng.normal(size=D))
    v2 = unit_vec(rng.normal(size=D))
    axis = unit_vec(0.8 * v1 - 0.65 * v2)          # v1 与轴正相关、v2 负相关
    H = rng.normal(size=(3, S, D)) * 6.0

    units = [
        mk_unit(dir_slot=3, write_weight=(0.88, 0.04, 0.04, 0.04), alpha_abs=200.0, g=1.6),
        mk_unit(dir_slot=5, write_weight=(0.04, 0.32, 0.32, 0.32), alpha_abs=100.0, g=1.0),
    ]
    return Step8Input(
        H=H,
        units=units,
        dir_vectors={3: v1, 5: v2},
        p_dev=np.full((3, 2), 0.5),
        assistant_axis=axis,
        omega_layer=np.array([0.02, 0.3267, 0.3267, 0.3266]),
        tau=5.0,
        epsilon=0.05,
        layer=12,
    )


def test_a10_holds_under_skewed_omega_and_tau(skew_case: Step8Input) -> None:
    res = apply_step8(skew_case)
    limit = skew_case.epsilon * res.norm_H
    final = row_norms(res.dH_final)

    assert np.all(final <= limit + 1e-6)
    assert np.all(res.a10_slack >= -A10_TOL)

    # τ>0 且 q>0 ⇒ δ>0（capping 真的执行）
    assert np.all(res.delta > 0.0)
    # 偏斜 ω̃ 下 capping 使 ‖Y‖ > ‖X‖：A10 只能由收尾 λ 兜底
    norm_X = res.s * row_norms(res.dH_pre)
    norm_Y = final / res.lam
    assert np.all(norm_Y > norm_X)
    assert np.all(res.lam < 1.0)
    assert np.all(np.abs(final - limit) <= 1e-9)


def test_per_stream_projection_breaks_a10(skew_case: Step8Input) -> None:
    """禁止写法「逐流各做 Projε」会被 A10 拒绝（‖ΔH_final‖_F 可达 √S·ε‖H‖）。"""
    bad = a10_violation(skew_case)
    assert bad["violates_a10"] is True
    assert bad["max_ratio"] > 1.0
    assert bad["max_ratio"] <= math.sqrt(QWEN4.n_streams) + 1e-6
    # 合法写法同时刻满足 A10，二者结论相反
    good = apply_step8(skew_case)
    assert np.all(row_norms(good.dH_final) <= 0.05 * good.norm_H + 1e-6)


def test_single_stream_profile_degenerates(qwen36) -> None:
    """qwen3.6 无 hc：S=1、ω̃={1.0}，堆叠退化为单流但仍走同一公式。"""
    D = qwen36.hidden_size
    rng = np.random.default_rng(11)
    v = unit_vec(rng.normal(size=D))
    axis = unit_vec(0.7 * v + 0.3 * rng.normal(size=D))
    H = rng.normal(size=(2, 1, D)) * 4.0

    inp = Step8Input(
        H=H,
        units=[mk_unit(dir_slot=1, write_weight=(1.0,), alpha_abs=150.0, g=1.8, sigma=80.0)],
        dir_vectors={1: v},
        p_dev=np.full((2, 1), 0.5),
        assistant_axis=axis,
        omega_layer=np.array([1.0]),
        tau=0.5,
        epsilon=0.05,
        layer=12,
    )
    res = apply_step8(inp)

    assert res.dH_pre.shape == (2, 1, D)
    assert np.all(res.s <= 1.0) and np.all(res.s > 0.0)
    assert np.all(row_norms(res.dH_final) <= 0.05 * res.norm_H + 1e-6)
    assert np.allclose(res.h_out, H + res.dH_final)
    # 单流时 ΔH_pre 与 v̂ 共线（ω̃=1、Δp_eff>0）
    assert np.allclose(res.dH_pre[0, 0] / np.linalg.norm(res.dH_pre[0, 0]), v)


def test_delta_and_layer_omega_manual() -> None:
    """S=2 / D=2 手算：ΔH_pre 用 `write_weight`（逐 unit），capping 用层级 ω̃_s。"""
    axis = np.array([1.0, 0.0])
    v = np.array([1.0, 0.0])
    H = np.array([[[5.0, 0.0], [5.0, 0.0]]])
    inp = Step8Input(
        H=H,
        units=[mk_unit(layer=5, dir_slot=0, write_weight=(0.75, 0.25), alpha_abs=2.0,
                       p_bar=0.0, sigma=1.0)],
        dir_vectors={0: v},
        p_dev=np.zeros((1, 1)),
        assistant_axis=axis,
        omega_layer=np.array([0.5, 0.5]),
        tau=0.0,
        epsilon=0.05,
        layer=5,
    )
    res = apply_step8(inp)

    # ‖H‖=√50、ε‖H‖=0.353553…；ΔH_pre 行 = (0.75·2, 0.25·2) = (1.5, 0.5)
    assert np.allclose(res.dH_pre[0, :, 0], [1.5, 0.5])
    assert np.allclose(res.dH_pre[0, :, 1], 0.0)

    s_expected = 0.05 * math.sqrt(50.0) / math.sqrt(1.5**2 + 0.5**2)
    assert res.s[0] == pytest.approx(s_expected, rel=0, abs=1e-12)

    x = s_expected * np.array([1.5, 0.5])
    delta_expected = x.sum() - 0.0
    assert res.delta[0] == pytest.approx(delta_expected, rel=0, abs=1e-12)

    y = x - delta_expected * np.array([0.5, 0.5])
    assert np.allclose(res.dH_final[0, :, 0], y, atol=1e-12)
    assert res.lam[0] == pytest.approx(1.0)
    assert np.allclose(res.h_out, H + res.dH_final)


def test_tau_zero_with_positive_q_still_caps() -> None:
    """D5：`triggerable=false` 不是「不触发」——τ=0 且 q>0 时 δ>0、capping 照常执行。"""
    axis = np.array([1.0, 0.0])
    v = np.array([1.0, 0.0])
    H = np.array([[[5.0, 0.0], [5.0, 0.0]]])
    inp = Step8Input(
        H=H,
        units=[mk_unit(layer=5, dir_slot=0, write_weight=(0.5, 0.5), alpha_abs=2.0,
                       p_bar=0.0, sigma=1.0)],
        dir_vectors={0: v},
        p_dev=np.zeros((1, 1)),
        assistant_axis=axis,
        omega_layer=np.array([0.5, 0.5]),
        tau=0.0,
        epsilon=0.05,
        layer=5,
    )
    res = apply_step8(inp)

    q_unscaled = float(np.sum(res.dH_pre[0] @ axis))
    assert q_unscaled > 0.0
    assert res.delta[0] > 0.0
    assert not np.allclose(res.dH_final[0], res.s[0] * res.dH_pre[0])


def test_zero_injection_gives_identity_stack() -> None:
    """Δp_eff≡0 ⇒ ‖ΔH_pre‖=0 ⇒ s=1（分母 0 的约定），ΔH_final≡0。"""
    D = 4
    v = np.array([1.0, 0.0, 0.0, 0.0])
    H = np.ones((2, 2, D))
    inp = Step8Input(
        H=H,
        units=[
            mk_unit(layer=3, dir_slot=0, write_weight=(0.5, 0.5), alpha_abs=0.0, g=1.0,
                    p_bar=0.0, sigma=1.0)
        ],
        dir_vectors={0: v},
        p_dev=np.full((2, 1), 0.0),
        assistant_axis=v,
        omega_layer=np.array([0.5, 0.5]),
        tau=1.0,
        epsilon=0.05,
        layer=3,
    )
    res = apply_step8(inp)

    assert np.allclose(res.dH_pre, 0.0)
    assert np.allclose(res.s, 1.0)
    assert np.allclose(res.delta, 0.0)
    assert np.allclose(res.lam, 1.0)
    assert np.allclose(res.dH_final, 0.0)
    assert np.allclose(res.h_out, H)
    assert set(res.stack) == {"s", "delta", "lambda", "dH_pre", "dH_final", "h_out"}


def test_step7_reuses_compose_step() -> None:
    """Δp_eff 必须来自 compose_step（Step 6 clamp 命中直接反映到 ΔH_pre）。"""
    v = np.array([1.0, 0.0])
    unit = mk_unit(layer=5, dir_slot=0, write_weight=(1.0,), alpha_abs=5.0, p_bar=0.0, sigma=1.0)
    expected = compose_step(0.0, unit.p_bar, unit.inv_sigma, unit.alpha_abs, unit.g,
                            unit.clamp_lo, unit.clamp_hi)
    assert expected.p_tgt == 3.0 and expected.hit_hi is True

    inp = Step8Input(
        H=np.array([[[5.0, 0.0]]]),
        units=[unit],
        dir_vectors={0: v},
        p_dev=np.zeros((1, 1)),
        assistant_axis=v,
        omega_layer=np.array([1.0]),
        tau=0.0,
        epsilon=0.05,
        layer=5,
    )
    res = apply_step8(inp)
    assert np.allclose(res.dH_pre[0, 0], expected.dp_eff * v)


def test_float_bits_roundtrip_and_positive_order() -> None:
    assert float_to_uint_bits(1.0) == EPS_MIN_BITS_ONE == 0x3F800000
    assert uint_bits_to_float(EPS_MIN_BITS_ONE) == 1.0
    assert float_to_uint_bits(0.25) == 0x3E800000

    values = [0.05, 0.25, 0.5, 1.0]
    assert_positive_float_bit_order(values)
    bits = [float_to_uint_bits(v) for v in values]
    assert bits == sorted(bits)
    assert uint_bits_to_float(float_to_uint_bits(0.05)) == pytest.approx(0.05, rel=0, abs=1e-9)

    with pytest.raises(ContractError):
        assert_positive_float_bit_order([0.5, 0.0])
    with pytest.raises(ContractError):
        assert_positive_float_bit_order([-0.5])
    with pytest.raises(ContractError):
        assert_positive_float_bit_order([float("nan")])


def test_reduce_eps_two_devices_merge() -> None:
    d0 = reduce_eps_device([0.5, 1.0, 0.25])
    d1 = reduce_eps_device([0.9, 1.0])
    assert d0 == {"eps_min_bits": float_to_uint_bits(0.25), "eps_trigger_count": 2}
    assert d1 == {"eps_min_bits": float_to_uint_bits(0.9), "eps_trigger_count": 1}

    merged = merge_two_devices(d0, d1)
    assert merged["epsilon_scale_factor"] == pytest.approx(0.25, rel=0, abs=1e-9)
    assert merged["epsilon_scale_triggered_count"] == 3
    assert 0.0 < merged["epsilon_scale_factor"] <= 1.0

    # 两卡归约视图与逐卡合并一致（min / 求和，禁止只读单卡）
    view = reduce_eps([[0.5, 1.0, 0.25], [0.9, 1.0]])
    assert view["eps_min_bits"] == min(d0["eps_min_bits"], d1["eps_min_bits"])
    assert view["eps_trigger_count"] == 3

    # 全 1.0（未缩放）→ factor=1.0、count=0
    idle = merge_two_devices(reduce_eps_device([1.0]), reduce_eps_device([1.0]))
    assert idle == {"epsilon_scale_factor": 1.0, "epsilon_scale_triggered_count": 0}
    assert reduce_eps([]) == {"eps_min_bits": EPS_MIN_BITS_ONE, "eps_trigger_count": 0}


def test_reduce_eps_rejects_illegal_s() -> None:
    for bad in (0.0, -0.5, float("nan"), 1.5):
        with pytest.raises(ContractError):
            reduce_eps_device([bad])
    with pytest.raises(ContractError):  # factor > 1（位模式被越权写入）
        merge_two_devices({"eps_min_bits": float_to_uint_bits(2.0), "eps_trigger_count": 0},
                          {"eps_min_bits": float_to_uint_bits(2.0), "eps_trigger_count": 0})
    with pytest.raises(ContractError):
        merge_two_devices({"eps_min_bits": float_to_uint_bits(float("nan")), "eps_trigger_count": 0},
                          {"eps_min_bits": float_to_uint_bits(float("nan")), "eps_trigger_count": 0})


def _valid_tiny() -> Step8Input:
    v = np.array([1.0, 0.0])
    return Step8Input(
        H=np.array([[[5.0, 0.0], [5.0, 0.0]]]),
        units=[mk_unit(dir_slot=0, write_weight=(0.5, 0.5), alpha_abs=2.0, p_bar=0.0, sigma=1.0)],
        dir_vectors={0: v},
        p_dev=np.zeros((1, 1)),
        assistant_axis=v,
        omega_layer=np.array([0.5, 0.5]),
        tau=0.0,
        epsilon=0.05,
        layer=5,
    )


def test_contract_validation_rejects_malformed_input() -> None:
    base = _valid_tiny()

    with pytest.raises(ContractError):  # Σ_s ω̃_s ≠ 1
        apply_step8(Step8Input(**{**base.__dict__, "omega_layer": np.array([0.5, 0.2])}))
    with pytest.raises(ContractError):  # τ < 0
        apply_step8(Step8Input(**{**base.__dict__, "tau": -1.0}))
    with pytest.raises(ContractError):  # â 未单位化
        apply_step8(Step8Input(**{**base.__dict__, "assistant_axis": np.array([1.0, 1.0])}))
    with pytest.raises(ContractError):  # p_dev 形状对不上 U
        apply_step8(Step8Input(**{**base.__dict__, "p_dev": np.zeros((1, 2))}))
    with pytest.raises(ContractError):  # 方向缺失
        apply_step8(Step8Input(**{**base.__dict__, "dir_vectors": {}}))
    with pytest.raises(ContractError):  # ε ≤ 0
        apply_step8(Step8Input(**{**base.__dict__, "epsilon": 0.0}))

    other_layer = mk_unit(layer=9, dir_slot=7, write_weight=(0.5, 0.5), alpha_abs=2.0,
                          p_bar=0.0, sigma=1.0)
    with pytest.raises(ContractError):  # units 跨层
        apply_step8(Step8Input(**{
            **base.__dict__,
            "units": [base.units[0], other_layer],
            "dir_vectors": {0: np.array([1.0, 0.0]), 7: np.array([1.0, 0.0])},
        }))

    bad_weight = mk_unit(dir_slot=0, write_weight=(-0.1, 1.1), alpha_abs=2.0, p_bar=0.0, sigma=1.0)
    with pytest.raises(ContractError):  # write_weight 负值
        apply_step8(Step8Input(**{**base.__dict__, "units": [bad_weight]}))
