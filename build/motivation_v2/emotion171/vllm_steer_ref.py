"""vLLM W4A16 注入插件的纯数学参考镜像（numpy float32，口径同 strata steer path-B）。

与 `cx_steer.scalar.compose_step`（float32 位级镜像）和
`vendor/strata/engine/src/steer/steer_apply.cu`（path-B）逐式对应：
  Step 4/5/6  compose_step -> Δp_eff；
  Step 7      ΔH_pre = Σ_j ω_{j,s}·Δp_eff_j·v̂_j（单流 ω=1）；
  Step 8      s=min(1, ε‖H‖/‖ΔH_pre‖)；δ=max(⟨s·ΔH_pre,â⟩−τ,0)；
              Y=s·ΔH_pre−δ·ω·â；λ=min(1, ε‖H‖/‖Y‖)；
  Step 9      H' = H + λ·Y。
以及 `steer_protocol.cpp::aggregate_audit` 的审计聚合（两条恒等式 + overflow）。

仅用于单元测试与离线复核；GPU 插件 `vllm_steer_hook.py` 用 torch 实现同式。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import numpy as np

F32 = np.float32
ONE = F32(1.0)
THREE = F32(3.0)
PATHB_GUARD_DELTA = F32(1e-6)

_SIDE_INVALID = -1
_SIDE_NEG = 0
_SIDE_POS = 1
_SIDE_BOTH = 2


@dataclass(frozen=True)
class ComposeResult:
    """compose_step 的 float32 镜像结果（与 cx_steer.scalar.ComposeResult 同名同义）。"""

    p_pre: float
    p_tgt: float
    dp_eff: float
    hit_lo: bool
    hit_hi: bool


def _clamp_f32(x: F32, lo: F32, hi: F32) -> F32:
    """纯 IEEE 比较钳位（禁 min/max；±INF 边界天然正确）。"""
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def compose_step_f32(
    p_dev: float,
    p_bar: float,
    inv_sigma: float,
    alpha_abs: float,
    g: float,
    clamp_lo: float,
    clamp_hi: float,
) -> ComposeResult:
    """compose_step 的 float32 标量镜像（与 `cx_steer.scalar.compose_step` 逐 bit 一致）。"""
    pb = F32(p_bar)
    iv = F32(inv_sigma)
    if not np.isfinite(pb):
        raise ValueError(f"p_bar 必须有限，实际 {p_bar!r}")
    if not np.isfinite(iv) or iv <= F32(0.0):
        raise ValueError(f"inv_sigma 必须为正有限值，实际 {inv_sigma!r}")

    three_over = F32(THREE / iv)
    lo_safe = F32(pb - three_over)
    hi_safe = F32(pb + three_over)

    p_in = _clamp_f32(F32(p_dev), lo_safe, hi_safe)

    dm = F32(p_in - pb)
    gm1 = F32(F32(g) - ONE)
    prod = F32(gm1 * dm)
    dp = F32(F32(alpha_abs) + prod)
    pre = F32(pb + dp)

    lo = F32(clamp_lo)
    hi = F32(clamp_hi)
    hit_lo = bool(pre < lo)
    hit_hi = bool(pre > hi)
    tgt = _clamp_f32(pre, lo, hi)
    eff = F32(tgt - pb)
    return ComposeResult(
        p_pre=float(pre), p_tgt=float(tgt), dp_eff=float(eff), hit_lo=hit_lo, hit_hi=hit_hi
    )


def compose_step_vec(
    p_dev: np.ndarray,
    p_bar: float,
    inv_sigma: float,
    alpha_abs: float,
    g: float,
    clamp_lo: float,
    clamp_hi: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """按 token 向量化的 compose_step（float32；与标量镜像逐元素同式）。

    返回 (p_pre, p_tgt, dp_eff, hit_lo, hit_hi)，形状均 `[T]`。
    """
    p = np.asarray(p_dev, dtype=np.float32)
    pb = F32(p_bar)
    iv = F32(inv_sigma)
    if not np.isfinite(pb):
        raise ValueError(f"p_bar 必须有限，实际 {p_bar!r}")
    if not np.isfinite(iv) or iv <= F32(0.0):
        raise ValueError(f"inv_sigma 必须为正有限值，实际 {inv_sigma!r}")

    three_over = F32(THREE / iv)
    lo_safe = F32(pb - three_over)
    hi_safe = F32(pb + three_over)

    p_in = np.where(p < lo_safe, lo_safe, np.where(p > hi_safe, hi_safe, p)).astype(np.float32)
    dm = (p_in - pb).astype(np.float32)
    gm1 = F32(F32(g) - ONE)
    prod = (gm1 * dm).astype(np.float32)
    dp = (F32(alpha_abs) + prod).astype(np.float32)
    pre = (pb + dp).astype(np.float32)

    lo = F32(clamp_lo)
    hi = F32(clamp_hi)
    hit_lo = pre < lo
    hit_hi = pre > hi
    tgt = np.where(pre < lo, lo, np.where(pre > hi, hi, pre)).astype(np.float32)
    eff = (tgt - pb).astype(np.float32)
    return pre, tgt, eff, hit_lo, hit_hi


def steer_step_f32(
    h: np.ndarray,
    dirs: np.ndarray,
    axis: np.ndarray,
    units: Sequence[Mapping[str, Any]],
    epsilon: float = 0.05,
    tau: float = 0.0,
    omega: float = 1.0,
) -> tuple[np.ndarray, dict[str, Any]]:
    """单层一次注入（Step 3–9 路径 B），输入输出均为 float32。

    Args:
        h: `[T, D]` 残差流（combined hidden）。
        dirs: `[U, D]` 该层各 unit 的单位方向 v̂_j。
        axis: `[D]` 该层 assistant_axis（单位向量）。
        units: 每个 unit 的标定/配置字典（`p_bar, inv_sigma, alpha_abs, g, clamp_lo, clamp_hi`）。
        epsilon: 请求 epsilon[0]（engine path-B 固定取 pair[0]）。
        tau: capping 阈值（默认 0）。
        omega: 写门（单流默认 1）。

    Returns:
        `(h_new, detail)`；detail 含逐 token×unit 的 `p_pre/hit_lo/hit_hi/dp_eff` 与 `s/delta/lam/dh`。
    """
    h32 = np.asarray(h, dtype=np.float32)
    if h32.ndim != 2:
        raise ValueError(f"h 必须是 [T,D]，实际 {h32.shape}")
    t, d = h32.shape
    v = np.asarray(dirs, dtype=np.float32)
    a = np.asarray(axis, dtype=np.float32)
    if v.ndim != 2 or v.shape[0] != len(units) or v.shape[1] != d:
        raise ValueError(f"dirs 形状 {v.shape} 与 units(hidden={d}) 不一致")
    if a.shape != (d,):
        raise ValueError(f"axis 形状 {a.shape} 与 hidden={d} 不一致")
    if not units:
        return h32.copy(), {"p_pre": np.zeros((t, 0), np.float32), "hit_lo": np.zeros((t, 0), bool),
                            "hit_hi": np.zeros((t, 0), bool), "dp_eff": np.zeros((t, 0), np.float32),
                            "s": np.ones(t, np.float32), "delta": np.zeros(t, np.float32),
                            "lam": np.ones(t, np.float32), "dh": np.zeros_like(h32)}

    p_raw = (h32 @ v.T).astype(np.float32)
    p = (p_raw / (ONE + PATHB_GUARD_DELTA)).astype(np.float32)

    pre = np.empty((t, len(units)), np.float32)
    tgt = np.empty((t, len(units)), np.float32)
    eff = np.empty((t, len(units)), np.float32)
    hit_lo = np.empty((t, len(units)), bool)
    hit_hi = np.empty((t, len(units)), bool)
    for j, u in enumerate(units):
        pj_pre, pj_tgt, pj_eff, hj_lo, hj_hi = compose_step_vec(
            p[:, j], u["p_bar"], u["inv_sigma"], u["alpha_abs"], u.get("g", 1.0),
            u["clamp_lo"], u["clamp_hi"],
        )
        pre[:, j] = pj_pre
        tgt[:, j] = pj_tgt
        eff[:, j] = pj_eff
        hit_lo[:, j] = hj_lo
        hit_hi[:, j] = hj_hi

    dh_pre = (eff @ v).astype(np.float32)
    norm_h = np.sqrt(np.sum(h32.astype(np.float64) ** 2, axis=1)).astype(np.float32)
    norm_pre = np.sqrt(np.sum(dh_pre.astype(np.float64) ** 2, axis=1)).astype(np.float32)

    s = np.ones(t, np.float32)
    m = (norm_pre > 0.0) & (norm_h > 0.0)
    if np.any(m):
        s[m] = np.minimum(F32(1.0), (F32(epsilon) * norm_h[m] / norm_pre[m]).astype(np.float32))
    x = (s[:, None] * dh_pre).astype(np.float32)
    proj = (x.astype(np.float64) @ a.astype(np.float64)).astype(np.float32)
    delta = np.maximum((proj - F32(tau)).astype(np.float32), F32(0.0)).astype(np.float32)
    y = (x - (delta * F32(omega))[:, None] * a[None, :]).astype(np.float32)
    norm_y = np.sqrt(np.sum(y.astype(np.float64) ** 2, axis=1)).astype(np.float32)

    lam = np.ones(t, np.float32)
    my = (norm_y > 0.0) & (norm_h > 0.0)
    if np.any(my):
        lam[my] = np.minimum(F32(1.0), (F32(epsilon) * norm_h[my] / norm_y[my]).astype(np.float32))
    dh = (lam[:, None] * y).astype(np.float32)
    h_new = (h32 + dh).astype(np.float32)
    detail = {
        "p_pre": pre, "p_tgt": tgt, "dp_eff": eff, "hit_lo": hit_lo, "hit_hi": hit_hi,
        "s": s, "delta": delta, "lam": lam, "dh": dh,
    }
    return h_new, detail


def _clamp_side_of(clamp_lo: float, clamp_hi: float) -> int:
    """与 steer_protocol.cpp::clamp_side_of 同口径。"""
    lo_f = math.isfinite(float(clamp_lo))
    hi_f = math.isfinite(float(clamp_hi))
    if math.isnan(float(clamp_lo)) or math.isnan(float(clamp_hi)):
        return _SIDE_INVALID
    if lo_f and hi_f:
        return _SIDE_BOTH
    if lo_f:
        return _SIDE_NEG
    if hi_f:
        return _SIDE_POS
    return _SIDE_INVALID


def aggregate_audit_ref(
    units: Sequence[Mapping[str, Any]],
    hit_lo: np.ndarray,
    hit_hi: np.ndarray,
    n_tokens: int,
    max_tokens: int,
) -> dict[str, Any]:
    """镜像 `steer_protocol.cpp::aggregate_audit`（两条恒等式 + overflow 标记）。

    Args:
        units: 含 `clamp_lo/clamp_hi` 的 unit 序列。
        hit_lo/hit_hi: `[n_tokens, U]` bool（逐 token 行 × unit）。
        n_tokens: 总 token 行数（审计缓冲容量语义下的写入行数）。
        max_tokens: 审计容量（`audit.max_tokens`）。

    Returns:
        与 engine `SteerAuditSummary` 同键的字典（含 `identity_ok`、`message`、`audit_truncated`）。
    """
    lo = np.asarray(hit_lo, dtype=bool)
    hi = np.asarray(hit_hi, dtype=bool)
    u = len(units)
    if lo.shape != hi.shape or lo.ndim != 2 or lo.shape[1] != u or lo.shape[0] < n_tokens:
        raise ValueError(f"hit 数组形状非法：{lo.shape}/{hi.shape} vs n_tokens={n_tokens}, U={u}")
    summary: dict[str, Any] = {
        "samples": 0, "clamp_hit_neg": 0, "clamp_hit_pos": 0, "clamp_hit_both": 0,
        "clamp_hit_sat": 0, "clamp_hit_pos_upper": 0, "both_hit_hi": 0,
        "audit_truncated": False, "audit_overflow_tokens": 0,
        "identity_ok": False, "message": "",
    }
    if n_tokens < 0 or max_tokens < 0:
        summary["message"] = "aggregate_audit: negative token count"
        return summary
    if n_tokens > max_tokens:
        summary["audit_truncated"] = True
        summary["audit_overflow_tokens"] = int(n_tokens - max_tokens)
    rows = min(int(n_tokens), int(max_tokens))
    for j, unit in enumerate(units):
        side = _clamp_side_of(unit["clamp_lo"], unit["clamp_hi"])
        if side == _SIDE_INVALID:
            summary["message"] = f"aggregate_audit: unit {j} has no clamp side"
            return summary
        col_lo = lo[:rows, j]
        col_hi = hi[:rows, j]
        n_lo = int(np.count_nonzero(col_lo))
        n_hi = int(np.count_nonzero(col_hi))
        n_any = int(np.count_nonzero(col_lo | col_hi))
        if side == _SIDE_NEG:
            summary["clamp_hit_neg"] += n_lo
        elif side == _SIDE_POS:
            summary["clamp_hit_pos"] += n_hi
        else:
            summary["clamp_hit_both"] += n_any
            summary["both_hit_hi"] += n_hi
        summary["clamp_hit_sat"] += n_any
        summary["clamp_hit_pos_upper"] += n_hi
        summary["samples"] += rows
    if summary["clamp_hit_sat"] != summary["clamp_hit_neg"] + summary["clamp_hit_pos"] + summary["clamp_hit_both"]:
        summary["message"] = (
            f"clamp_hit_sat={summary['clamp_hit_sat']} != clamp_hit_neg({summary['clamp_hit_neg']}) + "
            f"clamp_hit_pos({summary['clamp_hit_pos']}) + clamp_hit_both({summary['clamp_hit_both']})"
        )
        return summary
    if summary["clamp_hit_pos_upper"] != summary["clamp_hit_pos"] + summary["both_hit_hi"]:
        summary["message"] = (
            f"clamp_hit_pos_upper={summary['clamp_hit_pos_upper']} != clamp_hit_pos({summary['clamp_hit_pos']}) + "
            f"both hit_hi({summary['both_hit_hi']})"
        )
        return summary
    summary["identity_ok"] = True
    return summary


def build_unit_f32(calib_layer: Mapping[str, Any], layer: int, slot: int, c: float) -> dict[str, Any]:
    """按 REQ-2b 固定公式构造 unit（与 measure_v2_behavior.build_unit / t7_inject.build_unit 同形）。

    `alpha_abs = c·h_norm`；`g = g_raw = 1.0`；`inv_sigma = 1/σ`；
    `clamp_lo/hi = p_bar ∓ 3/inv_sigma`（binary32 独立除法）；`write_weight=[1.0]`；`flags=2`（path B）。
    """
    pb = F32(calib_layer["p_bar"])
    inv_sigma = F32(ONE / F32(calib_layer["sigma"]))
    three_over = F32(THREE / inv_sigma)
    clamp_lo = F32(pb - three_over)
    clamp_hi = F32(pb + three_over)
    alpha_abs = F32(F32(c) * F32(calib_layer["h_norm"]))
    return {
        "layer": int(layer),
        "dir_slot": int(slot),
        "alpha_abs": float(alpha_abs),
        "g": 1.0,
        "g_raw": 1.0,
        "p_bar": float(pb),
        "inv_sigma": float(inv_sigma),
        "clamp_lo": float(clamp_lo),
        "clamp_hi": float(clamp_hi),
        "write_weight": [1.0],
        "unit_role": 0,
        "flags": 2,
        "pair_mode": 0,
        "opp_unit_index": -1,
    }
