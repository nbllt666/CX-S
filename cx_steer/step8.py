"""Step 8：堆叠矩阵运算（首次 ε 缩放 → 全局轴 capping → 收尾 ε 投影）+ A10。

契约来源：文档 v3.18 §5.2 / §5.4.1 Step 8 / §10.5 / §11 / §12 A10 / 附录 B「堆叠口径」。

硬约束（不得改写）：
- `ΔH_pre / H / A / X / Y / ΔH_final ∈ ℝ^{S×D}`（S = profile.n_streams、D = profile.hidden_size），
  `s / δ / λ` 是**共享标量**；禁止把 `ΔH_pre` 折成 `Σ_s Δh_pre_s` 单向量，
  也禁止写 `Σ_s Y_s = Y`（唯一合法关系是 `‖Y‖_F = sqrt(Σ_s‖Y_s‖²)`）；
- `Δh_pre_{j,s} = ω̃_{j,s}·Δp_eff_j·v̂_j`，`ω̃_{j,s}` 取 `InjectUnit.write_weight`（逐 unit），
  而 Step 8 capping 的 `ω̃_s` 取层级 `omega_layer = (1/U_ℓ)Σ_j ω̃_{j,s}`，两者**不同源**；
- `Δp_eff_j` 只来自 `cx_steer.scalar.compose_step()`，本模块**不另写** clamp / Δp / p_pre 公式；
- 收尾 `λ` 无条件兜底 A10：`‖ΔH_final‖_F = λ‖Y‖_F ≤ ε‖H‖_F`，不依赖 capping 的非增性；
- 归约只计**首次 ε 缩放比 `s`**，不含收尾 `λ`（`λ` 不归约、不记字段、仅诊断）。

数值口径：`compose_step()` 内部为 binary32 位级语义；本模块的堆叠累加 / Frobenius 范数 /
A10 断言用 float64 计算（对外返回 float64），避免 float32 范数舍入把 A10 的
`+1e-6` 余量吃掉。
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import numpy as np

from .errors import ContractError
from .scalar import compose_step
from .types import InjectUnit

A10_TOL = 1e-6
"""A10 数值余量：`‖ΔH_final‖_F ≤ ε‖H‖_F + A10_TOL`。"""

OMEGA_SUM_TOL = 1e-5
"""`Σ_s ω̃_s ≡ 1` 的校验容差（unit 级与本层 `omega_tilde_layer` 级同口径）。"""

UNIT_DIR_TOL = 1e-3
"""`v̂_j` / `â_ℓ` 单位化校验容差。"""

EPS_MIN_BITS_ONE = 0x3F800000
"""`__float_as_uint(1.0f)`：每轮 set_spec 的重置值（未缩放 = 1.0）。"""

_U32 = struct.Struct("<I")
_F32 = struct.Struct("<f")


@dataclass(frozen=True)
class Step8Input:
    """Step 8 单层单次调用的全部输入（同层所有 unit）。

    - `H`：`[T][S][D]` 残差流堆叠（行 s = `h_{ℓ,s}`）
    - `units`：同一层的 flat `InjectUnit[]`
    - `dir_vectors`：`dir_slot → v̂_j`（单位方向，形状 `[D]`）
    - `p_dev`：`[T][U]`（Step 4 已钳位的输入绝对投影）
    - `assistant_axis`：`â_ℓ`（`‖â‖=1`）
    - `omega_layer`：层级 `ω̃_s`（`Σ_s ≡ 1`、`ω̃_s ≥ 0`）
    - `tau`：`tau_layer[l]`（`≥ 0` 且有限；`τ=0` 合法）
    - `epsilon`：`epsilon[group_resolved]`（`> 0`）
    """

    H: np.ndarray
    units: Sequence[InjectUnit]
    dir_vectors: Mapping[int, np.ndarray]
    p_dev: np.ndarray
    assistant_axis: np.ndarray
    omega_layer: np.ndarray
    tau: float
    epsilon: float
    layer: int | None = None


@dataclass(frozen=True)
class Step8Result:
    """Step 8 输出（全部 float64；`s/delta/lam` 每 token 一个共享标量）。"""

    s: np.ndarray            # [T] 首次 ε 缩放比
    delta: np.ndarray        # [T] 全局轴总投影 capping 量
    lam: np.ndarray          # [T] 收尾 ε 投影比（仅诊断，不归约）
    dH_pre: np.ndarray       # [T][S][D] Step 7 堆叠（未缩放）
    dH_final: np.ndarray     # [T][S][D] 收尾投影后
    h_out: np.ndarray        # [T][S][D] h' = h + ΔH_final
    norm_H: np.ndarray       # [T] ‖H‖_F
    a10_slack: np.ndarray    # [T] ε‖H‖_F − ‖ΔH_final‖_F（≥ −A10_TOL）

    @property
    def stack(self) -> dict[str, np.ndarray]:
        """§5.2 堆叠中间量视图（键名即契约字段名，lambda 用保留字别名）。"""
        return {
            "s": self.s,
            "delta": self.delta,
            "lambda": self.lam,
            "dH_pre": self.dH_pre,
            "dH_final": self.dH_final,
            "h_out": self.h_out,
        }


@dataclass(frozen=True)
class _Ctx:
    H: np.ndarray            # [T][S][D] float64
    p_dev: np.ndarray        # [T][U] float64
    dirs: np.ndarray         # [U][D] float64
    omega_unit: np.ndarray   # [U][S] float64（InjectUnit.write_weight）
    omega_layer: np.ndarray  # [S] float64
    axis: np.ndarray         # [D] float64
    tau: float
    epsilon: float
    T: int
    S: int
    D: int
    U: int


def _fail(msg: str) -> ContractError:
    return ContractError(f"Step 8 契约违约: {msg}")


def _prepare(inp: Step8Input) -> _Ctx:
    H = np.asarray(inp.H, dtype=np.float64)
    if H.ndim != 3:
        raise _fail(f"H 必须是 [T][S][D] 三维数组，实际 ndim={H.ndim}")
    T, S, D = (int(x) for x in H.shape)
    if T < 1 or S < 1 or D < 1:
        raise _fail(f"H 形状非法: {H.shape}")
    if not np.all(np.isfinite(H)):
        raise _fail("H 含 NaN/Inf")

    units = list(inp.units)
    if not units:
        raise _fail("units 为空（本层无 unit 时不应调用 Step 8）")
    layers = {int(u.layer) for u in units}
    if len(layers) != 1:
        raise _fail(f"units 必须同层，实际 layer={sorted(layers)}")
    layer = next(iter(layers))
    if inp.layer is not None and int(inp.layer) != layer:
        raise _fail(f"Step8Input.layer={inp.layer} 与 unit.layer={layer} 不一致")

    U = len(units)
    dirs = np.empty((U, D), dtype=np.float64)
    omega_unit = np.empty((U, S), dtype=np.float64)
    for j, u in enumerate(units):
        if u.dir_slot not in inp.dir_vectors:
            raise _fail(f"unit[{j}] dir_slot={u.dir_slot} 缺方向向量")
        v = np.asarray(inp.dir_vectors[u.dir_slot], dtype=np.float64).reshape(-1)
        if v.shape != (D,):
            raise _fail(f"unit[{j}] 方向维度 {v.shape} != [D]={D}")
        if not np.all(np.isfinite(v)):
            raise _fail(f"unit[{j}] 方向含 NaN/Inf")
        nrm = float(np.linalg.norm(v))
        if abs(nrm - 1.0) > UNIT_DIR_TOL:
            raise _fail(f"unit[{j}] 方向未单位化: ‖v̂‖={nrm!r}")
        dirs[j] = v

        ww = np.asarray(u.write_weight, dtype=np.float64).reshape(-1)
        if ww.shape != (S,):
            raise _fail(f"unit[{j}] write_weight 长度 {ww.shape} != n_streams={S}")
        if not np.all(np.isfinite(ww)):
            raise _fail(f"unit[{j}] write_weight 含 NaN/Inf")
        if float(ww.min()) < 0.0:
            raise _fail(f"unit[{j}] write_weight 含负值: {ww.tolist()}")
        if abs(float(ww.sum()) - 1.0) > OMEGA_SUM_TOL:
            raise _fail(f"unit[{j}] Σ_s ω̃_(j,s)={float(ww.sum())!r} ≠ 1")
        omega_unit[j] = ww

    p_dev = np.asarray(inp.p_dev, dtype=np.float64)
    if p_dev.shape != (T, U):
        raise _fail(f"p_dev 形状 {p_dev.shape} != [T][U]=[{T}][{U}]")
    if not np.all(np.isfinite(p_dev)):
        raise _fail("p_dev 含 NaN/Inf")

    axis = np.asarray(inp.assistant_axis, dtype=np.float64).reshape(-1)
    if axis.shape != (D,):
        raise _fail(f"assistant_axis 维度 {axis.shape} != [D]={D}")
    nrm_a = float(np.linalg.norm(axis))
    if abs(nrm_a - 1.0) > UNIT_DIR_TOL:
        raise _fail(f"assistant_axis 未单位化: ‖â‖={nrm_a!r}")

    omega_layer = np.asarray(inp.omega_layer, dtype=np.float64).reshape(-1)
    if omega_layer.shape != (S,):
        raise _fail(f"omega_layer 长度 {omega_layer.shape} != n_streams={S}")
    if not np.all(np.isfinite(omega_layer)):
        raise _fail("omega_layer 含 NaN/Inf")
    if float(omega_layer.min()) < 0.0:
        raise _fail(f"omega_layer 含负值: {omega_layer.tolist()}")
    if abs(float(omega_layer.sum()) - 1.0) > OMEGA_SUM_TOL:
        raise _fail(f"Σ_s ω̃_s={float(omega_layer.sum())!r} ≠ 1")

    tau = float(inp.tau)
    if not math.isfinite(tau) or tau < 0.0:
        raise _fail(f"tau 必须为有限非负值，实际 {inp.tau!r}")

    eps = float(inp.epsilon)
    if not math.isfinite(eps) or eps <= 0.0:
        raise _fail(f"epsilon 必须为正有限值，实际 {inp.epsilon!r}")

    return _Ctx(
        H=H, p_dev=p_dev, dirs=dirs, omega_unit=omega_unit,
        omega_layer=omega_layer, axis=axis, tau=tau, epsilon=eps,
        T=T, S=S, D=D, U=U,
    )


def _compute_delta_h_pre(ctx: _Ctx, units: Sequence[InjectUnit]) -> np.ndarray:
    """Step 7：`ΔH_pre[t][s] = Σ_j ω̃_{j,s}·Δp_eff_j·v̂_j`（只按 unit 累加进第 s 行）。

    `Δp_eff_j` 只能由 `compose_step()` 一次产出，禁止内联 Δp / p_pre / clamp 公式。
    """
    dH = np.zeros((ctx.T, ctx.S, ctx.D), dtype=np.float64)
    for t in range(ctx.T):
        row = dH[t]
        for j, u in enumerate(units):
            res = compose_step(
                float(ctx.p_dev[t, j]),
                u.p_bar,
                u.inv_sigma,
                u.alpha_abs,
                u.g,
                u.clamp_lo,
                u.clamp_hi,
            )
            dp_eff = float(res.dp_eff)
            if dp_eff == 0.0:
                continue
            v = ctx.dirs[j]
            for s in range(ctx.S):
                row[s] += ctx.omega_unit[j, s] * dp_eff * v
    return dH


def _row_norms(mat: np.ndarray) -> np.ndarray:
    """堆叠矩阵的逐 token Frobenius 范数（`sqrt(Σ_s‖行_s‖²)`）。"""
    return np.sqrt(np.sum(mat * mat, axis=(1, 2)))


def apply_step8(inp: Step8Input) -> Step8Result:
    """执行 §5.4.1 Step 8：首次 ε 缩放 → 全局轴 capping → 收尾 ε 投影。

    返回 `Step8Result`，并逐 token 断言 A10（float64 计算，失败抛 `ContractError`）。
    """
    ctx = _prepare(inp)
    units = list(inp.units)
    dH_pre = _compute_delta_h_pre(ctx, units)

    norm_H = _row_norms(ctx.H)
    norm_pre = _row_norms(dH_pre)

    scale = np.ones(ctx.T, dtype=np.float64)
    nz = norm_pre > 0.0
    scale[nz] = np.minimum(1.0, ctx.epsilon * norm_H[nz] / norm_pre[nz])

    s_arr = np.empty(ctx.T, dtype=np.float64)
    delta_arr = np.empty(ctx.T, dtype=np.float64)
    lam_arr = np.empty(ctx.T, dtype=np.float64)
    dH_final = np.empty_like(dH_pre)
    h_out = np.empty_like(ctx.H)
    a10_slack = np.empty(ctx.T, dtype=np.float64)

    for t in range(ctx.T):
        h = ctx.H[t]
        nH = float(norm_H[t])
        s = float(scale[t])

        X = s * dH_pre[t]
        proj = float(np.sum(X @ ctx.axis))          # ⟨X,A⟩_F = Σ_s⟨X_s,â_ℓ⟩
        delta = max(proj - ctx.tau, 0.0)
        Y = X - (delta * ctx.omega_layer)[:, None] * ctx.axis
        nY = float(np.linalg.norm(Y))

        lam = 1.0 if nY == 0.0 else min(1.0, ctx.epsilon * nH / nY)
        final = lam * Y
        n_final = float(np.linalg.norm(final))

        limit = ctx.epsilon * nH
        if n_final > limit + A10_TOL:
            raise ContractError(
                f"A10 违约（layer={inp.layer if inp.layer is not None else units[0].layer}, "
                f"token={t}）: ‖ΔH_final‖_F={n_final!r} > ε‖H‖_F={limit!r} + {A10_TOL}"
            )

        s_arr[t] = s
        delta_arr[t] = delta
        lam_arr[t] = lam
        dH_final[t] = final
        h_out[t] = h + final
        a10_slack[t] = limit - n_final

    return Step8Result(
        s=s_arr,
        delta=delta_arr,
        lam=lam_arr,
        dH_pre=dH_pre,
        dH_final=dH_final,
        h_out=h_out,
        norm_H=norm_H,
        a10_slack=a10_slack,
    )


def a10_violation(inp: Step8Input) -> dict[str, Any]:
    """测试辅助：**禁止写法**「逐流各做 Projε」的违规幅度。

    逐流各以 `ε‖H‖_F` 为界会得到 `‖ΔH_final‖_F ≤ sqrt(S)·ε‖H‖_F`（4 流即 `2ε‖H‖_F`），
    A10 直接破。本函数返回每 token 的比值 `‖ΔH_final‖_F / (ε‖H‖_F)`，
    供测试证明该写法被 A10 拒绝。比值 `> 1` 即已违约。
    """
    ctx = _prepare(inp)
    units = list(inp.units)
    dH_pre = _compute_delta_h_pre(ctx, units)
    norm_H = _row_norms(ctx.H)

    dH_final = np.zeros_like(dH_pre)
    for t in range(ctx.T):
        limit = ctx.epsilon * float(norm_H[t])
        X = np.array(dH_pre[t], dtype=np.float64)
        for s in range(ctx.S):
            n = float(np.linalg.norm(X[s]))
            if n > 0.0:
                X[s] *= min(1.0, limit / n)
        proj_s = X @ ctx.axis                              # 逐流投影
        delta_s = np.maximum(proj_s - ctx.tau, 0.0)        # 逐流 cap（禁止）
        Y = X - (delta_s * ctx.omega_layer)[:, None] * ctx.axis
        for s in range(ctx.S):
            n = float(np.linalg.norm(Y[s]))
            if n > 0.0:
                Y[s] *= min(1.0, limit / n)                # 逐流 Projε（禁止）
        dH_final[t] = Y

    n_final = _row_norms(dH_final)
    denom = ctx.epsilon * norm_H
    ratio = np.zeros(ctx.T, dtype=np.float64)
    nz = denom > 0.0
    ratio[nz] = n_final[nz] / denom[nz]
    max_ratio = float(ratio.max()) if ctx.T else 0.0
    return {
        "dH_final": dH_final,
        "ratio": ratio,
        "max_ratio": max_ratio,
        "violates_a10": max_ratio > 1.0 + A10_TOL,
        "violates_2eps": max_ratio > 2.0 + A10_TOL,
    }


# ---------------------------------------------------------------------------
# IEEE754 正数位序工具 + Step 8 ε 归约模拟（§5.4.1 Step 8 / §10.5 / §11）
# ---------------------------------------------------------------------------


def float_to_uint_bits(x: float) -> int:
    """`__float_as_uint`：float32 位模式（小端 4B → uint32）。"""
    return int(_U32.unpack(_F32.pack(float(x)))[0])


def uint_bits_to_float(bits: int) -> float:
    """`__uint_as_float`：uint32 位模式 → float32 值。"""
    return float(_F32.unpack(_U32.pack(int(bits)))[0])


def assert_positive_float_bit_order(values: Sequence[float]) -> None:
    """断言「IEEE754 正浮点位序与数值序一致」——`atomicMin` 直接比 uint 的前提。"""
    vals = [float(v) for v in values]
    for v in vals:
        if not math.isfinite(v) or v <= 0.0:
            raise ContractError(
                f"IEEE754 uint 位序仅在正有限值上与数值序一致，收到 {v!r}"
            )
    by_val = sorted(vals)
    bits_by_val = [float_to_uint_bits(v) for v in by_val]
    if any(b2 < b1 for b1, b2 in zip(bits_by_val, bits_by_val[1:])):
        raise ContractError(f"正浮点位序与数值序不一致: {by_val!r}")
    if sorted(vals, key=float_to_uint_bits) != by_val:
        raise ContractError(f"按 uint 位序排序与按数值排序不一致: {vals!r}")


def reduce_eps_device(s_values: Sequence[float]) -> dict[str, int]:
    """单卡 Step 8 归约：每 `(layer,token)` 1 次必做 `atomicMin` + 仅 `s<1` 时 1 次 `atomicAdd`。

    重置后 `eps_min_bits = __float_as_uint(1.0f) = 0x3F800000`、`eps_trigger_count = 0`。
    `s ∉ (0,1]`（0 / NaN / 负 / >1）直接拒绝：`s∈(0,1]` 是 uint `atomicMin` 的前提。
    """
    bits = EPS_MIN_BITS_ONE
    count = 0
    for v in s_values:
        s = float(v)
        if not math.isfinite(s) or s <= 0.0 or s > 1.0:
            raise ContractError(f"s(l,t) 必须 ∈(0,1]，实际 {v!r}")
        bits = min(bits, float_to_uint_bits(s))   # atomicMin
        if s < 1.0:
            count += 1                            # 仅 s<1 时 atomicAdd
    return {"eps_min_bits": int(bits), "eps_trigger_count": int(count)}


def reduce_eps(s_values_by_device: Sequence[Sequence[float]]) -> dict[str, int]:
    """多卡归约视图（等价于 `t4` 读回两卡后按 `min` / 求和合并）。

    逐卡的原始 `eps_min_bits` / `eps_trigger_count` 由 `reduce_eps_device()` 产出；
    本函数把它们按 §10.5 的口径合并：位模式取 `min`（= float 取最小）、计数求和。
    """
    per_device = [reduce_eps_device(vals) for vals in s_values_by_device]
    if not per_device:
        return {"eps_min_bits": EPS_MIN_BITS_ONE, "eps_trigger_count": 0}
    return {
        "eps_min_bits": min(p["eps_min_bits"] for p in per_device),
        "eps_trigger_count": sum(p["eps_trigger_count"] for p in per_device),
    }


def merge_two_devices(
    d0: Mapping[str, Any], d1: Mapping[str, Any]
) -> dict[str, Any]:
    """`t4` post-write 两卡合并（§10.5 / §11）。

    `epsilon_scale_factor = min(卡0, 卡1)`（未缩放 = 1.0，禁止只读单卡）；
    `epsilon_scale_triggered_count = 卡0 + 卡1`；只计首次 `s`，不含收尾 `λ`。
    """
    f0 = uint_bits_to_float(int(d0["eps_min_bits"]))
    f1 = uint_bits_to_float(int(d1["eps_min_bits"]))
    factor = min(f0, f1)
    count = int(d0["eps_trigger_count"]) + int(d1["eps_trigger_count"])
    if not (math.isfinite(factor) and 0.0 < factor <= 1.0):
        raise ContractError(f"epsilon_scale_factor 必须 ∈(0,1]，实际 {factor!r}")
    if count < 0:
        raise ContractError(f"epsilon_scale_triggered_count 必须 ≥0，实际 {count}")
    return {
        "epsilon_scale_factor": float(factor),
        "epsilon_scale_triggered_count": count,
    }
