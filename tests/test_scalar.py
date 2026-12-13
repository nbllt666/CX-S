"""clamp_step / compose_step 的 float32 位级 golden 用例。"""

from __future__ import annotations

import math

import numpy as np
import pytest

from cx_steer.scalar import clamp_step, compose_step, f32_bits, inv_sigma_from_sigma

INF = math.inf


def _reference(p_dev, p_bar, inv_sigma, alpha_abs, g, clamp_lo, clamp_hi):
    """numpy float32 手算镜像（逐运算独立 round，禁 FMA）。"""
    f = np.float32
    p_bar_f, inv_f = f(p_bar), f(inv_sigma)
    three_over = f(f(3.0) / inv_f)
    lo_safe = f(p_bar_f - three_over)
    hi_safe = f(p_bar_f + three_over)

    x = f(p_dev)
    p_in = lo_safe if x < lo_safe else (hi_safe if x > hi_safe else x)
    dm = f(p_in - p_bar_f)
    gm1 = f(f(g) - f(1.0))
    dp = f(f(alpha_abs) + f(gm1 * dm))
    p_pre = f(p_bar_f + dp)

    lo_f, hi_f = f(clamp_lo), f(clamp_hi)
    p_tgt = lo_f if p_pre < lo_f else (hi_f if p_pre > hi_f else p_pre)
    dp_eff = f(p_tgt - p_bar_f)
    return p_pre, p_tgt, dp_eff, bool(p_pre < lo_f), bool(p_pre > hi_f)


def test_g_one_and_p_dev_at_p_bar_adds_alpha_exactly():
    p_bar = 0.3125          # 二进制精确
    alpha_abs = 0.0731
    result = compose_step(p_bar, p_bar, 1.0, alpha_abs, 1.0, -INF, INF)

    expected_p_pre = np.float32(p_bar) + np.float32(alpha_abs)
    assert f32_bits(result.p_pre) == f32_bits(expected_p_pre)
    assert f32_bits(result.p_tgt) == f32_bits(expected_p_pre)
    assert f32_bits(result.dp_eff) == f32_bits(np.float32(alpha_abs))
    assert result.hit_lo is False and result.hit_hi is False


def test_g_two_damping_term_sign():
    p_bar, inv_sigma, alpha_abs = 0.25, 2.0, 0.05
    p_dev = p_bar + 0.2

    amplified = compose_step(p_dev, p_bar, inv_sigma, alpha_abs, 2.0, -INF, INF)
    damped = compose_step(p_dev, p_bar, inv_sigma, alpha_abs, 0.5, -INF, INF)
    neutral = compose_step(p_dev, p_bar, inv_sigma, alpha_abs, 1.0, -INF, INF)

    # Δp = α + (g−1)(p_dev−p̄)：g>1 抬升、g<1 压低、g=1 只剩 α
    assert amplified.p_pre > neutral.p_pre > damped.p_pre
    assert f32_bits(amplified.p_pre) == f32_bits(_reference(p_dev, p_bar, inv_sigma, alpha_abs, 2.0, -INF, INF)[0])
    assert f32_bits(damped.p_pre) == f32_bits(_reference(p_dev, p_bar, inv_sigma, alpha_abs, 0.5, -INF, INF)[0])
    assert f32_bits(neutral.p_pre) == f32_bits(np.float32(p_bar) + np.float32(alpha_abs))


def test_clamp_step_with_inf_bounds_never_hits():
    for value in (-1e9, -1.0, 0.0, 1.0, 1e9):
        p_tgt, hit_lo, hit_hi = clamp_step(value, -INF, INF)
        assert p_tgt == float(np.float32(value))
        assert hit_lo is False and hit_hi is False


def test_clamp_step_hit_judgement_is_strict():
    p_tgt, hit_lo, hit_hi = clamp_step(1.5, 0.0, 1.0)
    assert p_tgt == 1.0 and hit_lo is False and hit_hi is True

    p_tgt, hit_lo, hit_hi = clamp_step(-0.5, 0.0, 1.0)
    assert p_tgt == 0.0 and hit_lo is True and hit_hi is False

    # 边界值本身不算命中（严格 < / >）
    p_tgt, hit_lo, hit_hi = clamp_step(0.0, 0.0, 1.0)
    assert p_tgt == 0.0 and hit_lo is False and hit_hi is False


def test_one_sided_upper_bound_clamps_and_saturates_dp_eff():
    p_bar, sigma = 0.1, 0.5
    inv_sigma = inv_sigma_from_sigma(sigma)
    clamp_hi = p_bar + 3.0 * sigma

    result = compose_step(
        p_dev=p_bar + 10.0,      # 远超输入安全界 → Step 4 幂等钳到 +3σ
        p_bar=p_bar,
        inv_sigma=inv_sigma,
        alpha_abs=0.05,
        g=4.0,                   # Δp = 0.05 + 3·(3σ) → p_pre 越过 clamp_hi
        clamp_lo=-INF,
        clamp_hi=clamp_hi,
    )
    assert result.hit_hi is True and result.hit_lo is False
    assert f32_bits(result.p_tgt) == f32_bits(clamp_hi)
    assert f32_bits(result.dp_eff) == f32_bits(np.float32(clamp_hi) - np.float32(p_bar))


def test_compose_step_idempotent_when_p_dev_already_safe():
    p_bar, inv_sigma = 0.1, 2.0
    p_dev = p_bar + 0.3          # 在 [p̄−3σ, p̄+3σ] 内
    args = (p_dev, p_bar, inv_sigma, 0.05, 1.3, -INF, INF)

    first = compose_step(*args)
    second = compose_step(*args)
    for name in ("p_pre", "p_tgt", "dp_eff"):
        assert f32_bits(getattr(first, name)) == f32_bits(getattr(second, name))
    assert (first.hit_lo, first.hit_hi) == (second.hit_lo, second.hit_hi)

    # 界内时 Step 4 的 safe clamp 是恒等 → 与未钳的解析式逐 bit 一致
    assert f32_bits(first.p_pre) == f32_bits(_reference(*args)[0])
    assert f32_bits(first.p_tgt) == f32_bits(_reference(*args)[1])


@pytest.mark.parametrize("bad", [0.0, -0.0, -1.0, -1e-9, float("nan"), float("inf")])
def test_inv_sigma_must_be_positive_finite(bad):
    with pytest.raises(ValueError):
        compose_step(0.0, 0.0, bad, 0.0, 1.0, -INF, INF)


@pytest.mark.parametrize("bad", [0.0, -0.5, float("nan"), float("inf")])
def test_inv_sigma_from_sigma_rejects_non_positive(bad):
    with pytest.raises(ValueError):
        inv_sigma_from_sigma(bad)


@pytest.mark.parametrize(
    "args",
    [
        (0.30, 0.3, 2.0, 0.05, 1.0, -INF, INF),
        (0.42, 0.3, 2.0, 0.05, 1.8, -INF, INF),
        (0.25, 0.3, 2.0, 0.05, 0.5, -INF, INF),
        (0.30, 0.3, 2.0, 0.05, 1.0, 0.3 - 1.5, 0.3 + 1.5),
        (5.00, 0.3, 2.0, 0.05, 1.5, -INF, 0.3 + 1.5),
        (-5.00, 0.3, 2.0, 0.05, 0.7, 0.3 - 1.5, +INF),
        (9.87, -1.25, 0.75, -0.013, 2.5, -2.0, 2.0),
        (0.30, 0.3, 2.0, 0.0, 1.0, 0.29, 0.31),
        (0.30, 0.3, 2.0, 0.05, 1.0, 0.3, 0.3),
    ],
)
def test_bitwise_matches_numpy_float32_reference(args):
    result = compose_step(*args)
    p_pre, p_tgt, dp_eff, hit_lo, hit_hi = _reference(*args)
    assert f32_bits(result.p_pre) == f32_bits(p_pre)
    assert f32_bits(result.p_tgt) == f32_bits(p_tgt)
    assert f32_bits(result.dp_eff) == f32_bits(dp_eff)
    assert result.hit_lo is hit_lo
    assert result.hit_hi is hit_hi
