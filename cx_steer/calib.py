"""τ 标定与 calib.json 产物（文档 v3.18 §9.1 / §9.5 #7 / §10.5 / A14 / A17）。

口径（写死，不得自行放宽）：
- `tau_g = max(0, p99(Q_g))`，`Q_g = {q_ℓ,t | group_resolved(ℓ)=g}`，
  g ∈ {GDN(0), QSA(1)} 两桶各自独立取 p99，**不跨组混合、不逐层出 τ**；
- `p99(Q_g) ≤ 0 → tau_g = 0`，meta 记 `triggerable=false`；**该标记只表示标定样本
  高分位非正，不是「capping 不触发」**：线上 `δ = max(s·q − τ, 0)`，τ=0 且 `q>0`
  （`s>0`）时 `δ>0`、capping 照常执行，且此时线上触发率 = `P(q>0)`；
- 样本量 < `sample_floor` 时 `triggerable` 强制 False 并记 `insufficient=true`
  （不 fail-fast：τ 照算但标注）；
- `tau_calib_meta_sha256 = sha256(规范化序列化 tau_calib_meta)`，作为第 4 项输入进
  `assistant_axis_sha256`（见 compat.py）；
- `tau_layer[num_layers]` 全索引：每层按 `profile.group_of(l)` 取组值，`U_ℓ=0`
  空行照填（kernel 不读，但表必须全索引、可被全局 layer 直接索引）。

注意：`tau_calib_meta` 里的浮点经 `canonical` 的 float32 语义编码，`p99` 的原始值
若与 τ 同值可复算；meta 变更（样本量 / 三档配比 / 分位数）→ meta 哈希变 → 轴哈希变
→ 全量重标（A17）。
"""

from __future__ import annotations

import json
import math
import numbers
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from .compat import compute_tau_calib_meta_sha256
from .errors import ContractError
from .types import GROUP_NAME, CalibData, CalibLayer, LayerGroup, ModelProfile, as_group

#: calib.json 结构版本（meta 结构变更时递增）
CALIB_SCHEMA_VERSION = 1
#: 默认分位数方法（numpy.percentile 的线性插值，与文档 p99 口径一致）
DEFAULT_QUANTILE_METHOD = "linear"
#: 默认最小样本量（低于此值只标注 insufficient，不 fail-fast）
DEFAULT_SAMPLE_FLOOR = 10

_MISSING = object()

# g_a 三档覆盖的键别名（外部预统计 dict 与逐样本序列两种输入）
_GA_KEYS: dict[str, str] = {
    "gt1": "gt1",
    ">1": "gt1",
    "gt": "gt1",
    "eq1": "eq1",
    "=1": "eq1",
    "eq": "eq1",
    "lt1": "lt1",
    "<1": "lt1",
    "lt": "lt1",
}


# --------------------------------------------------------------------------
# 分位数
# --------------------------------------------------------------------------
def p99(
    values: Iterable[float], method: str = DEFAULT_QUANTILE_METHOD
) -> float:
    """第 99 百分位（numpy.percentile，默认 linear 插值）。空样本抛 `ContractError`。"""
    arr = np.asarray(list(values), dtype=np.float64).ravel()
    if arr.size == 0:
        raise ContractError("p99: 样本为空")
    if not np.all(np.isfinite(arr)):
        raise ContractError("p99: 样本含 NaN/±INF，无法标定 τ")
    try:
        return float(np.percentile(arr, 99, method=method))
    except (TypeError, ValueError) as exc:
        raise ContractError(f"p99: 非法分位数方法 {method!r}") from exc


# --------------------------------------------------------------------------
# 标定
# --------------------------------------------------------------------------
def _ga_coverage(g_a_by_sample: Any) -> dict[str, int]:
    """g_a 三档覆盖计数（`gt1` / `eq1` / `lt1`），缺省全 0。"""
    cov = {"gt1": 0, "eq1": 0, "lt1": 0}
    if g_a_by_sample is None:
        return cov
    if isinstance(g_a_by_sample, Mapping):
        if not g_a_by_sample:
            return cov
        for key, count in g_a_by_sample.items():
            norm = _GA_KEYS.get(str(key).strip().lower())
            if norm is None:
                raise ContractError(
                    f"g_a 覆盖统计出现未知档位键 {key!r}；允许 {sorted(_GA_KEYS)}"
                )
            cov[norm] += int(count)
        return cov
    for value in g_a_by_sample:
        g = float(value)
        if not math.isfinite(g):
            raise ContractError(f"g_a 样本非法（NaN/INF）: {value!r}")
        if g > 1.0:
            cov["gt1"] += 1
        elif g == 1.0:
            cov["eq1"] += 1
        else:
            cov["lt1"] += 1
    return cov


def _group_layer_coverage(profile: ModelProfile) -> dict[str, Any]:
    """标定覆盖的层集合（由 profile 权威层型推导：layer 0 无方向，不在集合内）。"""
    injectable = [int(l) for l in profile.injectable_layers]
    by_bucket: dict[str, list[int]] = {GROUP_NAME[0]: [], GROUP_NAME[1]: []}
    for layer in injectable:
        by_bucket[GROUP_NAME[int(profile.group_of(layer))]].append(layer)
    return {"injectable": injectable, "by_bucket": by_bucket}


def calibrate_tau(
    profile: ModelProfile,
    q_by_group: Mapping[int, Sequence[float]],
    g_a_by_sample: Any = None,
    *,
    sample_floor: int = DEFAULT_SAMPLE_FLOOR,
    model_key: str | None = None,
) -> tuple[float, float, dict[str, Any], str]:
    """按 GDN / QSA 两桶标定 τ（`max(0, p99(Q_g))`）。

    返回 `(tau_gdn, tau_qsa, tau_calib_meta, tau_calib_meta_sha256)`。
    """
    if sample_floor < 0:
        raise ContractError(f"sample_floor 必须 ≥0，实际 {sample_floor}")
    method = DEFAULT_QUANTILE_METHOD

    groups: dict[str, dict[str, Any]] = {}
    taus: dict[int, float] = {}
    for group in (0, 1):
        name = GROUP_NAME[group]
        samples = list(q_by_group.get(group, ()))
        if not samples:
            raise ContractError(f"τ 标定缺少 {name} 组 q 样本（q_by_group[{group}] 为空）")
        size = len(samples)
        raw_p99 = p99(samples, method=method)
        tau = max(0.0, raw_p99)
        insufficient = size < sample_floor
        groups[name] = {
            "group": group,
            "bucket": name,
            "sample_size": size,
            "p99": raw_p99,
            "tau": tau,
            "triggerable": bool(raw_p99 > 0.0) and not insufficient,
            "insufficient": insufficient,
            "quantile_method": method,
            "sample_floor": sample_floor,
        }
        taus[group] = tau

    meta: dict[str, Any] = {
        "schema_version": CALIB_SCHEMA_VERSION,
        "model_key": model_key or profile.key,
        "quantile_method": method,
        "sample_floor": sample_floor,
        "g_a_coverage": _ga_coverage(g_a_by_sample),
        "layers": _group_layer_coverage(profile),
        "groups": groups,
    }
    return taus[0], taus[1], meta, compute_tau_calib_meta_sha256(meta)


# --------------------------------------------------------------------------
# 产物
# --------------------------------------------------------------------------
def build_calib_json(
    profile: ModelProfile,
    layers: Mapping[int, CalibLayer],
    tau_gdn: float,
    tau_qsa: float,
    meta: Mapping[str, Any],
    meta_sha256: str,
) -> dict[str, Any]:
    """构造 calib.json 负载（每层标定量 + 两组 τ + τ meta 与其哈希）。"""
    out_layers: dict[str, dict[str, Any]] = {}
    for raw_layer in sorted(layers):
        layer = int(raw_layer)
        if not 0 <= layer < profile.num_layers:
            raise ContractError(
                f"标定层号 {layer} 越界（num_layers={profile.num_layers}）"
            )
        item = layers[raw_layer]
        out_layers[str(layer)] = {
            "p_bar": float(item.p_bar),
            "h_norm": float(item.h_norm),
            "sigma": float(item.sigma),
            "layer_group": GROUP_NAME[int(profile.group_of(layer))],
            "read_gate_stats": (
                None
                if item.read_gate_stats is None
                else {str(k): float(v) for k, v in item.read_gate_stats.items()}
            ),
            "write_gate_stats": (
                None
                if item.write_gate_stats is None
                else {str(k): float(v) for k, v in item.write_gate_stats.items()}
            ),
        }
    return {
        "schema_version": CALIB_SCHEMA_VERSION,
        "model_key": profile.key,
        "num_layers": profile.num_layers,
        "hidden_size": profile.hidden_size,
        "layers": out_layers,
        "tau_gdn": float(tau_gdn),
        "tau_qsa": float(tau_qsa),
        "tau_calib_meta": dict(meta),
        "tau_calib_meta_sha256": str(meta_sha256),
    }


def tau_layer_array(profile: ModelProfile, calib: CalibData | Mapping[str, Any]) -> list[float]:
    """展开 `tau_layer[num_layers]`：每层按 `profile.group_of(l)` 取组值（layer 0 也照填）。"""
    taus = {group: _tau_value(calib, group) for group in (0, 1)}
    return [taus[int(profile.group_of(layer))] for layer in range(profile.num_layers)]


def validate_calib(profile: ModelProfile, calib: CalibData | Mapping[str, Any]) -> None:
    """校验 calib：τ 必须存在且有限非负；每层标定量有限、σ>0；层组与 profile 一致。"""
    for group in (0, 1):
        field = "tau_gdn" if group == 0 else "tau_qsa"
        tau = _tau_value(calib, group)
        if not _is_finite_number(tau):
            raise ContractError(
                f"calib.{field}（{GROUP_NAME[group]} 组）必须为有限浮点，实际 {tau!r}"
            )
        if float(tau) < 0.0:
            raise ContractError(
                f"calib.{field}（{GROUP_NAME[group]} 组）必须 ≥0"
                f"（max(0, p99) 口径；τ=0 合法），实际 {tau!r}"
            )

    layers = _layers_mapping(calib)
    for raw_layer, item in layers.items():
        try:
            layer = int(raw_layer)
        except (TypeError, ValueError) as exc:
            raise ContractError(f"calib 层键必须为整数层号，实际 {raw_layer!r}") from exc
        if not 0 <= layer < profile.num_layers:
            raise ContractError(
                f"calib 含越界层号 {layer}（num_layers={profile.num_layers}）"
            )
        for field in ("p_bar", "h_norm"):
            value = _layer_field(item, field, layer)
            if not _is_finite_number(value):
                raise ContractError(f"layer {layer}: {field} 必须为有限浮点，实际 {value!r}")
        sigma = _layer_field(item, "sigma", layer)
        if not _is_finite_number(sigma) or float(sigma) <= 0.0:
            raise ContractError(f"layer {layer}: sigma 必须为正有限值，实际 {sigma!r}")
        group_value = _layer_field(item, "layer_group", layer, required=False)
        if group_value is not None:
            want = GROUP_NAME[int(profile.group_of(layer))]
            got = _group_name(group_value, layer)
            if got != want:
                raise ContractError(
                    f"layer {layer}: layer_group={got} 与 profile 权威组 {want} 不一致"
                )

    meta = _calib_meta(calib)
    meta_sha = _calib_meta_sha(calib)
    if meta_sha:
        if not isinstance(meta, Mapping) or not meta:
            raise ContractError(
                "calib 有 tau_calib_meta_sha256 但缺 tau_calib_meta，无法溯源标定口径"
            )
        expect = compute_tau_calib_meta_sha256(dict(meta))
        if expect != meta_sha:
            raise ContractError(
                f"calib.tau_calib_meta_sha256 与 tau_calib_meta 规范化序列化不匹配："
                f"重算 {expect} 实得 {meta_sha}"
            )


def save_calib(path: str | Path, calib: Mapping[str, Any] | CalibData) -> None:
    payload = _as_payload(calib)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    p.write_text(text + "\n", encoding="utf-8")


def load_calib(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContractError(f"calib 文件不存在: {p}") from exc
    if not isinstance(payload, dict):
        raise ContractError(f"calib 文件顶层必须是对象: {p}")
    return payload


# --------------------------------------------------------------------------
# 内部工具
# --------------------------------------------------------------------------
def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return False
    return math.isfinite(float(value))


def _layers_mapping(calib: CalibData | Mapping[str, Any]) -> Mapping[Any, Any]:
    if isinstance(calib, CalibData):
        return calib.layers
    if isinstance(calib, Mapping):
        layers = calib.get("layers", {})
        if not isinstance(layers, Mapping):
            raise ContractError("calib.layers 必须是 {层号: 标定量} 映射")
        return layers
    raise ContractError(f"不支持的 calib 类型: {type(calib)!r}")


def _tau_value(calib: CalibData | Mapping[str, Any], group: int) -> float:
    field = "tau_gdn" if int(group) == 0 else "tau_qsa"
    if isinstance(calib, CalibData):
        return float(calib.tau_for(group))
    if isinstance(calib, Mapping):
        if field not in calib:
            raise ContractError(f"calib 缺字段 {field}（τ 必须存在，0 合法）")
        value = calib[field]
        if isinstance(value, bool) or not isinstance(value, numbers.Real):
            raise ContractError(f"calib.{field} 必须是数值，实际 {value!r}")
        return float(value)
    raise ContractError(f"不支持的 calib 类型: {type(calib)!r}")


def _calib_meta(calib: CalibData | Mapping[str, Any]) -> Any:
    if isinstance(calib, CalibData):
        return calib.tau_calib_meta
    return calib.get("tau_calib_meta", {}) if isinstance(calib, Mapping) else {}


def _calib_meta_sha(calib: CalibData | Mapping[str, Any]) -> str:
    if isinstance(calib, CalibData):
        return str(calib.tau_calib_meta_sha256 or "")
    if isinstance(calib, Mapping):
        return str(calib.get("tau_calib_meta_sha256") or "")
    return ""


def _layer_field(item: Any, field: str, layer: int, *, required: bool = True) -> Any:
    if isinstance(item, CalibLayer):
        return getattr(item, field)
    if isinstance(item, Mapping):
        value = item.get(field, _MISSING)
        if value is _MISSING:
            if required:
                raise ContractError(f"layer {layer}: calib 缺字段 {field}")
            return None
        return value
    raise ContractError(f"layer {layer}: 标定量必须是 CalibLayer 或映射，实际 {type(item)!r}")


def _group_name(value: Any, layer: int) -> str:
    if isinstance(value, str):
        normalized = value.strip()
        if normalized in GROUP_NAME.values():
            return normalized
    try:
        return GROUP_NAME[as_group(value)]
    except (ValueError, KeyError, TypeError) as exc:
        raise ContractError(f"layer {layer}: 非法 layer_group {value!r}") from exc


def _as_payload(calib: Mapping[str, Any] | CalibData) -> dict[str, Any]:
    if isinstance(calib, CalibData):
        out_layers: dict[str, dict[str, Any]] = {}
        for raw_layer in sorted(calib.layers):
            item = calib.layers[raw_layer]
            out_layers[str(int(raw_layer))] = {
                "p_bar": float(item.p_bar),
                "h_norm": float(item.h_norm),
                "sigma": float(item.sigma),
                "layer_group": GROUP_NAME[int(LayerGroup(int(item.group)))],
                "read_gate_stats": (
                    None
                    if item.read_gate_stats is None
                    else {str(k): float(v) for k, v in item.read_gate_stats.items()}
                ),
                "write_gate_stats": (
                    None
                    if item.write_gate_stats is None
                    else {str(k): float(v) for k, v in item.write_gate_stats.items()}
                ),
            }
        return {
            "schema_version": CALIB_SCHEMA_VERSION,
            "layers": out_layers,
            "tau_gdn": float(calib.tau_gdn),
            "tau_qsa": float(calib.tau_qsa),
            "tau_calib_meta": dict(calib.tau_calib_meta),
            "tau_calib_meta_sha256": str(calib.tau_calib_meta_sha256),
        }
    if isinstance(calib, Mapping):
        return dict(calib)
    raise ContractError(f"不支持的 calib 类型: {type(calib)!r}")


__all__ = [
    "CALIB_SCHEMA_VERSION",
    "DEFAULT_QUANTILE_METHOD",
    "DEFAULT_SAMPLE_FLOOR",
    "build_calib_json",
    "calibrate_tau",
    "load_calib",
    "p99",
    "save_calib",
    "tau_layer_array",
    "validate_calib",
]
