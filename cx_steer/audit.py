"""审计组装（`audit_logs.jsonl` 每轮一行）与 Step 6 审计派生物。

契约来源：文档 v3.18 §10.5（字段命名唯一表）/ §11（审计）/ §5.4.1 Step 6（缓冲账本）/
§10.3（TTFT 分项按 critical 精确加总）/ §12 A10（饱和统计恒等式）。

口径要点：
- `clamp_side` 是**派生审计量**（由 `clamp_lo/hi` 有限性推出），不是 `InjectUnit` 字段、kernel 不读；
- `clamp_hit_sat = clamp_hit_neg + clamp_hit_pos + clamp_hit_both` 严格成立；
- `clamp_hit_pos_upper = clamp_hit_pos + #{both 档 hit_hi}`（`neg_finite` 档 `clamp_hi=+INF`，hit_hi 恒 False）；
- `d_neg` 只统计 `neg_finite` 单元、`d_pos` 只统计 `pos_finite` 单元，`both` 档**不参与**；
- 审计缓冲溢出**不静默截断**：`audit_truncated=true` + `audit_overflow_tokens`。
"""

from __future__ import annotations

import json
import math
from typing import Any, Mapping, Sequence

import numpy as np

from .errors import ContractError
from .types import ClampSide, InjectUnit

CLAMP_SIDES: tuple[str, ...] = (
    ClampSide.NEG_FINITE,
    ClampSide.POS_FINITE,
    ClampSide.BOTH,
)

AUDIT_BYTES_PER_UNIT_TOKEN = 8
"""Step 6 缓冲每 token 每 unit：1×float(p_pre) + 2×bool，对齐 8B。"""

AUDIT_FIELDS: tuple[str, ...] = (
    "ts",
    "request_id",
    "agent_id",
    "preset_version",
    "rules_version",
    "dynamics_model_id",
    "dynamics_adapter_version",
    "compat_sha256",
    "chat_template_sha256",
    "dir_registry_sha256",
    "mapping_GA_sha256",
    "assistant_axis_sha256",
    "tau_gdn",
    "tau_qsa",
    "omega_tilde_layer_sha256",
    "tau_calib_meta_sha256",
    "projection_path",
    "coeff_source",
    "override_kappa",
    "steer_ack",
    "preset_patch_auto_authorize",
    "layer_group_requested",
    "layer_group_resolved",
    "pair_declared_group",
    "RSV_hash",
    "c_vector",
    "validity_mask",
    "P_q",
    "u_q",
    "mu",
    "kappa",
    "alpha_norm_set",
    "g_raw_set",
    "inject_units",
    "clamp_side",
    "d_neg",
    "d_pos",
    "replay_ref",
    "clamp_hit_neg",
    "clamp_hit_pos",
    "clamp_hit_both",
    "clamp_hit_sat",
    "clamp_hit_pos_upper",
    "epsilon_clamp_applied",
    "epsilon_group",
    "epsilon_scale_factor",
    "epsilon_scale_triggered_count",
    "audit_truncated",
    "audit_overflow_tokens",
    "graph",
    "ttft_breakdown_ms",
    "ttft_breakdown_basis",
    "restore_calls",
    "state_epoch",
    "incremental_tokens",
    "prefix_tokens_total",
    "expert_hit_rate",
    "prefetch_hit_rate",
    "redundant_transfer_rate",
    "window_spill_rate",
    "consistency_level",
    "shadow_decode_kl",
    "preset_switch_seq",
    "switch_settle_rounds",
    "output_token_ids_hash",
)


def derive_clamp_side(clamp_lo: float, clamp_hi: float) -> str:
    """由 `clamp_lo/hi` 有限性派生 `clamp_side`（§10.5 / §11）。

    `neg_finite`：`clamp_lo` 有限、`clamp_hi=+INF`（`g_a>1` 放大档）；
    `pos_finite`：`clamp_lo=−INF`、`clamp_hi` 有限（`g_a<1` 阻尼档）；
    `both`：两侧有限（independent / `g_a=1` 两支）。
    两侧 ±INF（`none`）非法，由 §5.5 Step 3 编译期拦截。
    """
    lo_fin = math.isfinite(float(clamp_lo))
    hi_fin = math.isfinite(float(clamp_hi))
    if lo_fin and hi_fin:
        return ClampSide.BOTH
    if lo_fin:
        return ClampSide.NEG_FINITE
    if hi_fin:
        return ClampSide.POS_FINITE
    raise ValueError(
        f"clamp_lo/clamp_hi 两侧均为 ±INF（none）非法: ({clamp_lo!r}, {clamp_hi!r})"
    )


def _check_side(side: Any) -> str:
    if side not in CLAMP_SIDES:
        raise ContractError(f"未知 clamp_side: {side!r}；合法值 {list(CLAMP_SIDES)}")
    return str(side)


def clamp_hit_counts(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """由 Step 6 同一组 `2×bool` 汇总五个钳位命中字段，并校验两个集合恒等式。

    `records` 每项：`{clamp_side, hit_lo, hit_hi}`（一条 = 一个 unit×token 样本）。
    恒等式不成立抛 `ContractError`（禁止三套计数互相对不上）。
    """
    neg = pos = both = sat = pos_upper = 0
    both_hi = 0
    for rec in records:
        side = _check_side(rec["clamp_side"])
        hit_lo = bool(rec["hit_lo"])
        hit_hi = bool(rec["hit_hi"])
        if side == ClampSide.NEG_FINITE:
            if hit_lo:
                neg += 1
        elif side == ClampSide.POS_FINITE:
            if hit_hi:
                pos += 1
        else:  # both
            if hit_lo or hit_hi:
                both += 1
            if hit_hi:
                both_hi += 1
        if hit_lo or hit_hi:
            sat += 1
        if hit_hi:
            pos_upper += 1

    if sat != neg + pos + both:
        raise ContractError(
            f"clamp_hit_sat={sat} != clamp_hit_neg({neg}) + clamp_hit_pos({pos}) "
            f"+ clamp_hit_both({both})"
        )
    if pos_upper != pos + both_hi:
        raise ContractError(
            f"clamp_hit_pos_upper={pos_upper} != clamp_hit_pos({pos}) "
            f"+ both 档 hit_hi({both_hi})"
        )
    return {
        "clamp_hit_neg": neg,
        "clamp_hit_pos": pos,
        "clamp_hit_both": both,
        "clamp_hit_sat": sat,
        "clamp_hit_pos_upper": pos_upper,
    }


def d_offsets(rows_by_unit: Sequence[Mapping[str, Any]]) -> dict[str, float | None]:
    """Step 6 目标绝对投影偏离量的轮内均值（§11 / A9 ① / A9b ①）。

    `d_neg = max(0, p̄ − p_tgt)` **仅 `neg_finite`**；`d_pos = max(0, p_tgt − p̄)` **仅 `pos_finite`**；
    `both` 档二者都不参与。无该类样本时返回 `None`（不是 0，避免把「没样本」读成「无偏离」）。
    """
    neg_vals: list[float] = []
    pos_vals: list[float] = []
    for i, row in enumerate(rows_by_unit):
        side = _check_side(row["clamp_side"])
        p_bar = float(row["p_bar"])
        p_tgt = float(row["p_tgt"])
        if not (math.isfinite(p_bar) and math.isfinite(p_tgt)):
            raise ContractError(f"rows_by_unit[{i}] p_bar/p_tgt 非有限: {row!r}")
        if side == ClampSide.NEG_FINITE:
            neg_vals.append(max(0.0, p_bar - p_tgt))
        elif side == ClampSide.POS_FINITE:
            pos_vals.append(max(0.0, p_tgt - p_bar))
    return {
        "d_neg": (math.fsum(neg_vals) / len(neg_vals)) if neg_vals else None,
        "d_pos": (math.fsum(pos_vals) / len(pos_vals)) if pos_vals else None,
    }


def _nan_to_none(x: Any) -> Any:
    if isinstance(x, float) and math.isnan(x):
        return None
    return x


def _jsonable(value: Any) -> Any:
    """递归转 JSON 安全值：NaN → None、±INF → 字符串哨兵；numpy 类型 → Python 内建。

    `clamp_lo/clamp_hi` 的 `±INF` 是契约内的合法值（单侧有限钳位），必须能被审计行承载，
    故不抛错、也不用 `null` 与 `NaN` 混淆，而是写成 `"inf"` / `"-inf"`。
    """
    if isinstance(value, InjectUnit):
        return {k: _jsonable(v) for k, v in value.to_audit().items()}
    if isinstance(value, np.ndarray):
        return [_jsonable(v) for v in value.tolist()]
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return _jsonable(float(value))
    if isinstance(value, float):
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return _nan_to_none(value)
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def build_audit_row(
    *,
    ts: float | int | str | None = None,
    request_id: int | None = None,
    agent_id: int | None = None,
    preset_version: int | None = None,
    rules_version: int | None = None,
    dynamics_model_id: str | None = None,
    dynamics_adapter_version: str | None = None,
    compat_sha256: str | None = None,
    chat_template_sha256: str | None = None,
    dir_registry_sha256: str | None = None,
    mapping_GA_sha256: str | None = None,
    assistant_axis_sha256: str | None = None,
    tau_gdn: float | None = None,
    tau_qsa: float | None = None,
    omega_tilde_layer_sha256: str | None = None,
    tau_calib_meta_sha256: str | None = None,
    projection_path: str | None = None,
    coeff_source: str | None = None,
    override_kappa: float | None = None,
    steer_ack: Mapping[str, Any] | None = None,
    preset_patch_auto_authorize: bool | None = None,
    layer_group_requested: str | int | None = None,
    layer_group_resolved: str | int | None = None,
    pair_declared_group: str | int | None = None,
    RSV_hash: str | None = None,
    c_vector: Sequence[float] | None = None,
    validity_mask: Sequence[Any] | None = None,
    P_q: Sequence[float] | None = None,
    u_q: float | None = None,
    mu: float | None = None,
    kappa: float | None = None,
    alpha_norm_set: Sequence[float] | None = None,
    g_raw_set: Sequence[float] | None = None,
    inject_units: Sequence[InjectUnit | Mapping[str, Any]] | None = None,
    clamp_side: str | None = None,
    d_neg: float | None = None,
    d_pos: float | None = None,
    replay_ref: Mapping[str, Any] | str | None = None,
    clamp_hit_neg: int | None = None,
    clamp_hit_pos: int | None = None,
    clamp_hit_both: int | None = None,
    clamp_hit_sat: int | None = None,
    clamp_hit_pos_upper: int | None = None,
    epsilon_clamp_applied: bool | float | None = None,
    epsilon_group: str | int | None = None,
    epsilon_scale_factor: float | None = None,
    epsilon_scale_triggered_count: int | None = None,
    audit_truncated: bool | None = None,
    audit_overflow_tokens: int | None = None,
    graph: str | None = None,
    ttft_breakdown_ms: Mapping[str, float] | None = None,
    ttft_breakdown_basis: str | None = None,
    restore_calls: int | None = None,
    state_epoch: int | None = None,
    incremental_tokens: int | None = None,
    prefix_tokens_total: int | None = None,
    expert_hit_rate: float | None = None,
    prefetch_hit_rate: float | None = None,
    redundant_transfer_rate: float | None = None,
    window_spill_rate: float | None = None,
    consistency_level: str | int | None = None,
    shadow_decode_kl: float | None = None,
    preset_switch_seq: Sequence[Any] | None = None,
    switch_settle_rounds: int | None = None,
    output_token_ids_hash: str | None = None,
) -> dict[str, Any]:
    """组装 §11 全字段审计行（键序即 §11 顺序，未提供的可空字段填 `None`）。

    `inject_units` 可传 `InjectUnit`（走 `to_audit()`，derived 的 `g_raw=NaN → null`）或已序列化 dict。
    `g_raw_set` / `alpha_norm_set` 只记 primary 单元的服务端合成结果。
    """
    if clamp_side is not None:
        _check_side(clamp_side)

    row: dict[str, Any] = {
        "ts": ts,
        "request_id": request_id,
        "agent_id": agent_id,
        "preset_version": preset_version,
        "rules_version": rules_version,
        "dynamics_model_id": dynamics_model_id,
        "dynamics_adapter_version": dynamics_adapter_version,
        "compat_sha256": compat_sha256,
        "chat_template_sha256": chat_template_sha256,
        "dir_registry_sha256": dir_registry_sha256,
        "mapping_GA_sha256": mapping_GA_sha256,
        "assistant_axis_sha256": assistant_axis_sha256,
        "tau_gdn": tau_gdn,
        "tau_qsa": tau_qsa,
        "omega_tilde_layer_sha256": omega_tilde_layer_sha256,
        "tau_calib_meta_sha256": tau_calib_meta_sha256,
        "projection_path": projection_path,
        "coeff_source": coeff_source,
        "override_kappa": override_kappa,
        "steer_ack": steer_ack,
        "preset_patch_auto_authorize": preset_patch_auto_authorize,
        "layer_group_requested": layer_group_requested,
        "layer_group_resolved": layer_group_resolved,
        "pair_declared_group": pair_declared_group,
        "RSV_hash": RSV_hash,
        "c_vector": c_vector,
        "validity_mask": validity_mask,
        "P_q": P_q,
        "u_q": u_q,
        "mu": mu,
        "kappa": kappa,
        "alpha_norm_set": alpha_norm_set,
        "g_raw_set": g_raw_set,
        "inject_units": inject_units,
        "clamp_side": clamp_side,
        "d_neg": d_neg,
        "d_pos": d_pos,
        "replay_ref": replay_ref,
        "clamp_hit_neg": clamp_hit_neg,
        "clamp_hit_pos": clamp_hit_pos,
        "clamp_hit_both": clamp_hit_both,
        "clamp_hit_sat": clamp_hit_sat,
        "clamp_hit_pos_upper": clamp_hit_pos_upper,
        "epsilon_clamp_applied": epsilon_clamp_applied,
        "epsilon_group": epsilon_group,
        "epsilon_scale_factor": epsilon_scale_factor,
        "epsilon_scale_triggered_count": epsilon_scale_triggered_count,
        "audit_truncated": audit_truncated,
        "audit_overflow_tokens": audit_overflow_tokens,
        "graph": graph,
        "ttft_breakdown_ms": ttft_breakdown_ms,
        "ttft_breakdown_basis": ttft_breakdown_basis,
        "restore_calls": restore_calls,
        "state_epoch": state_epoch,
        "incremental_tokens": incremental_tokens,
        "prefix_tokens_total": prefix_tokens_total,
        "expert_hit_rate": expert_hit_rate,
        "prefetch_hit_rate": prefetch_hit_rate,
        "redundant_transfer_rate": redundant_transfer_rate,
        "window_spill_rate": window_spill_rate,
        "consistency_level": consistency_level,
        "shadow_decode_kl": shadow_decode_kl,
        "preset_switch_seq": preset_switch_seq,
        "switch_settle_rounds": switch_settle_rounds,
        "output_token_ids_hash": output_token_ids_hash,
    }
    if tuple(row) != AUDIT_FIELDS:
        raise ContractError(
            f"审计行键序与 AUDIT_FIELDS 不一致：{tuple(row)}",
            status=500,
            code="audit_field_order",
        )
    return {k: _jsonable(v) for k, v in row.items()}


def dump_audit_jsonl(rows: Sequence[Mapping[str, Any]]) -> str:
    """每行一条紧凑 JSON（`ensure_ascii=False`、无多余空格），末尾带换行。"""
    out: list[str] = []
    for row in rows:
        out.append(
            json.dumps(
                _jsonable(dict(row)),
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            )
        )
    return "".join(line + "\n" for line in out)


def account_audit_buffer(
    max_units: int, max_tokens: int, produced_tokens: int
) -> dict[str, Any]:
    """Step 6 固定地址审计缓冲账本（§5.4.1 Step 6 / §11 / A14）。

    容量 = `max_units × max_tokens × 8B` **每卡**（1×float(p_pre) + 2×bool，对齐 8B）；
    `produced_tokens > max_tokens` 时置 `audit_truncated=true` + `audit_overflow_tokens`
    （溢出 token 不写入、只计数，**严禁静默截断**，该轮不进 A9/A9b / A1）。
    """
    max_units = int(max_units)
    max_tokens = int(max_tokens)
    produced_tokens = int(produced_tokens)
    if max_units <= 0 or max_tokens <= 0:
        raise ContractError(f"max_units/max_tokens 必须为正: {max_units}/{max_tokens}")
    if produced_tokens < 0:
        raise ContractError(f"produced_tokens 必须 ≥0: {produced_tokens}")

    overflow = max(0, produced_tokens - max_tokens)
    return {
        "audit_truncated": overflow > 0,
        "audit_overflow_tokens": overflow,
        "written_tokens": min(produced_tokens, max_tokens),
        "buffer_bytes_per_token": max_units * AUDIT_BYTES_PER_UNIT_TOKEN,
        "buffer_bytes_per_device": max_units * max_tokens * AUDIT_BYTES_PER_UNIT_TOKEN,
    }


def check_ttft_breakdown(
    breakdown: Mapping[str, float], ttft_ms: float, basis: str = "critical"
) -> None:
    """校验 `ttft_breakdown_ms` 分项按 **critical** 口径精确加总到 `ttft_ms`（§10.3）。

    分项加总与 `ttft_ms` 均 round 到 3 位小数后差 ≤ 1e-6，否则 `ContractError`。
    """
    if basis != "critical":
        raise ContractError(f"ttft_breakdown_basis 必须为 'critical'，实际 {basis!r}")
    if not breakdown:
        raise ContractError("ttft_breakdown_ms 为空")
    total = 0.0
    for k, v in breakdown.items():
        fv = float(v)
        if not math.isfinite(fv):
            raise ContractError(f"ttft_breakdown_ms[{k}] 非有限: {v!r}")
        total += fv
    got = round(total, 3)
    want = round(float(ttft_ms), 3)
    if abs(got - want) > 1e-6:
        raise ContractError(
            f"ttft_breakdown_ms 分项加总 {got} != ttft_ms {want}"
            f"（原始加总 {total!r}）"
        )
