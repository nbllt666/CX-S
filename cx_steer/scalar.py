"""clamp_step / compose_step 的 float32 位级镜像。

对应 CUDA 单一 header `include/cx_steer/scalar_step.hpp`：
- clamp 一律 IEEE 比较实现（禁 fmin/fmax）；
- 禁止 FMA 收缩：每个乘 / 加 / 除都独立 round 到 binary32；
- 纯标量、无张量依赖、无 libm。
三处调用点（kernel / post-write / 回放器）在 C++ 侧共用同一份源码；
Python 侧与 C++ host 编译产物做 golden 位级对拍。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

F32 = np.float32
ONE = F32(1.0)
THREE = F32(3.0)


@dataclass(frozen=True)
class ComposeResult:
    p_pre: float
    p_tgt: float
    dp_eff: float
    hit_lo: bool
    hit_hi: bool


def clamp_f32(x: float, lo: float, hi: float) -> F32:
    xv, lv, hv = F32(x), F32(lo), F32(hi)
    if xv < lv:
        return lv
    if xv > hv:
        return hv
    return xv


def clamp_bounds_from_inv_sigma(p_bar: float, inv_sigma: float) -> tuple[float, float]:
    """Step 6 clamp 边界 `p̄∓3σ` 的唯一 CPU 算法（与 `compose_step` 的 lo/hi_safe 同式）。

    以 `inv_sigma` 为权威、`3/inv_sigma` 走一次 binary32 除法，保证：
    - compiler 下发到 kernel 的 `clamp_lo/hi`；
    - 回放器按 `g_a` 重算的边界；
    - `compose_step()` 内部的 `lo_safe/hi_safe`
    三处逐 bit 一致（A19），禁止在调用方用 float64 先算 `3*sigma` 再一次性 round。
    """
    pb = F32(p_bar)
    iv = F32(inv_sigma)
    if not np.isfinite(pb):
        raise ValueError(f"p_bar 必须有限，实际 {p_bar}")
    if not np.isfinite(iv) or iv <= F32(0.0):
        raise ValueError(f"inv_sigma 必须为正有限值，实际 {inv_sigma}")
    three_over = F32(THREE / iv)
    return float(F32(pb - three_over)), float(F32(pb + three_over))


def clamp_step(p_pre: float, clamp_lo: float, clamp_hi: float) -> tuple[float, bool, bool]:
    """3 参：钳位 + 两侧命中判定（严格 < / >）。"""
    p = F32(p_pre)
    lo = F32(clamp_lo)
    hi = F32(clamp_hi)
    p_tgt = clamp_f32(p, lo, hi)
    hit_lo = bool(p < lo)
    hit_hi = bool(p > hi)
    return float(p_tgt), hit_lo, hit_hi


def compose_step(
    p_dev: float,
    p_bar: float,
    inv_sigma: float,
    alpha_abs: float,
    g: float,
    clamp_lo: float,
    clamp_hi: float,
) -> ComposeResult:
    """7 参：Step 4 安全边界幂等 → Δp 合成（禁 FMA）→ Step 6 钳位。"""
    p_bar_f = F32(p_bar)
    inv_sigma_f = F32(inv_sigma)
    if not np.isfinite(inv_sigma_f) or inv_sigma_f <= F32(0.0):
        raise ValueError(f"inv_sigma 必须为正有限值，实际 {inv_sigma}")

    # lo_safe = p_bar − 3/inv_sigma ; hi_safe = p_bar + 3/inv_sigma（各自独立 round）
    three_over = F32(THREE / inv_sigma_f)
    lo_safe = F32(p_bar_f - three_over)
    hi_safe = F32(p_bar_f + three_over)

    p_dev_f = clamp_f32(p_dev, lo_safe, hi_safe)

    dm = F32(p_dev_f - p_bar_f)                 # (p_dev − p̄)
    gm1 = F32(F32(g) - ONE)                     # (g − 1)
    prod = F32(gm1 * dm)                        # 独立乘法，禁止收缩成 FMA
    dp = F32(F32(alpha_abs) + prod)             # 独立加法
    p_pre = F32(p_bar_f + dp)
    p_tgt, hit_lo, hit_hi = clamp_step(float(p_pre), clamp_lo, clamp_hi)
    dp_eff = F32(F32(p_tgt) - p_bar_f)
    return ComposeResult(
        p_pre=float(p_pre),
        p_tgt=float(p_tgt),
        dp_eff=float(dp_eff),
        hit_lo=hit_lo,
        hit_hi=hit_hi,
    )


def f32_bits(x: float) -> str:
    """binary32 位模式（小端 4B hex），golden 对拍用。"""
    return np.float32(x).tobytes().hex()


def inv_sigma_from_sigma(sigma: float) -> float:
    """1/σ（binary32 语义）。"""
    s = F32(sigma)
    if s <= F32(0.0) or not np.isfinite(s):
        raise ValueError(f"sigma 必须为正有限值，实际 {sigma}")
    return float(F32(ONE / s))
