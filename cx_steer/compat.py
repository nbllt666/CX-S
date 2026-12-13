"""compat.json：架构档案 → 兼容性哈希链（生成 / 校验 / 落盘）。

口径（文档 v3.18 §9.1 / §9.3 / §9.5 #7 / §10.5 / A14 / A17）：
- `compat.json` 含 profile 决定的全部架构字段 + `projection_path` 三值枚举 + 五项哈希；
- `assistant_axis_sha256 = sha256(按层序 (num_layers−1) 个 â_ℓ 张量 ++ f32(τ_gdn) ++
  f32(τ_qsa) ++ ascii(tau_calib_meta_sha256))`，**layer 0 零行不进哈希**；τ 数值与
  标定口径 meta 都进哈希 → 任一漂移即换哈希、触发全量重标；
- `omega_tilde_layer_sha256` 取 CPU 侧 `[num_layers][n_streams]` 全索引权威全表，
  含 `U_ℓ=0` 的 uniform 哨兵行（口径单一、无排除逻辑）；
- 自哈希 `sha256` = 对 `sha256=""` 的整表做规范化哈希；
- 任一不匹配 → `CompatMismatch`，禁止静默兼容。

流数 / 层数 / hidden 一律取自 `ModelProfile`，本文件不含架构魔法数。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .canonical import f32_bytes, hash_canonical, hash_tensors
from .errors import CompatMismatch, ContractError
from .types import ModelProfile

#: `projection_path` 三值枚举（含降级口径，§9.3）
PROJECTION_PATHS: tuple[str, ...] = ("A", "B_write_weight", "B_uniform")

#: 哈希类字段（缺失 / 空串一律视为契约违约）
HASH_FIELDS: tuple[str, ...] = (
    "chat_template_sha256",
    "dir_registry_sha256",
    "mapping_GA_sha256",
    "assistant_axis_sha256",
    "tau_calib_meta_sha256",
    "sha256",
)


# --------------------------------------------------------------------------
# 哈希链
# --------------------------------------------------------------------------
def compute_tau_calib_meta_sha256(meta: Mapping[str, Any]) -> str:
    """τ 标定口径 meta 的规范化哈希（键排序 + float32 hex 规范化，§9.5 #7）。"""
    if not isinstance(meta, Mapping):
        raise ContractError(f"tau_calib_meta 必须是映射，实际 {type(meta)!r}")
    return hash_canonical(dict(meta))


def compute_assistant_axis_sha256(
    profile: ModelProfile,
    axis_tensors: Sequence[Sequence[float]],
    tau_gdn: float,
    tau_qsa: float,
    tau_calib_meta_sha256: str,
) -> str:
    """Assistant Axis 轴版本哈希（第 4 项输入 = τ 标定 meta 哈希）。

    `axis_tensors` 长度必须为 `num_layers − 1`（layer 1..num_layers−1，按层序），
    每个隐藏维 float；layer 0 零行不参与。
    """
    expect = profile.num_layers - 1
    if len(axis_tensors) != expect:
        raise ContractError(
            f"assistant_axis 张量数必须为 num_layers−1={expect}"
            f"（layer 1..{profile.num_layers - 1}；layer 0 零行不进哈希），实际 {len(axis_tensors)}"
        )
    h = hashlib.sha256()
    for layer, row in enumerate(axis_tensors, start=1):
        if len(row) != profile.hidden_size:
            raise ContractError(
                f"assistant_axis layer {layer} 维度 {len(row)} != hidden_size {profile.hidden_size}"
            )
        for v in row:
            h.update(f32_bytes(v))
    h.update(f32_bytes(tau_gdn))
    h.update(f32_bytes(tau_qsa))
    h.update(str(tau_calib_meta_sha256).encode("ascii"))
    return h.hexdigest()


def compute_omega_tilde_layer_sha256(table: Sequence[Sequence[float]]) -> str:
    """层级 gate 表哈希：`[num_layers][n_streams]` 全表（含空行 uniform 哨兵）。"""
    if not len(table):
        raise ContractError("omega_tilde_layer 表为空（必须为 [num_layers][n_streams]）")
    n_streams = len(table[0])
    for layer, row in enumerate(table):
        if len(row) != n_streams:
            raise ContractError(
                f"omega_tilde_layer 第 {layer} 行长度 {len(row)} != {n_streams}"
                "（表必须为 [num_layers][n_streams] 矩形全表）"
            )
    return hash_tensors(table)


def compute_compat_self_sha256(compat: Mapping[str, Any]) -> str:
    """compat 自哈希：把 `sha256` 置空串后对整表做规范化哈希。"""
    payload = dict(compat)
    payload["sha256"] = ""
    return hash_canonical(payload)


# --------------------------------------------------------------------------
# 生成
# --------------------------------------------------------------------------
def build_compat(
    profile: ModelProfile,
    *,
    projection_path: str,
    chat_template_sha256: str,
    dir_registry_sha256: str,
    mapping_GA_sha256: str,
    assistant_axis_sha256: str | None = None,
    axis_tensors: Sequence[Sequence[float]] | None = None,
    tau_gdn: float | None = None,
    tau_qsa: float | None = None,
    tau_calib_meta_sha256: str = "",
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """生成 compat 字典（架构字段一律以 profile 为准，`extra` 不得覆盖）。"""
    if projection_path not in PROJECTION_PATHS:
        raise ContractError(
            f"projection_path 必须为 {PROJECTION_PATHS} 之一，实际 {projection_path!r}"
        )
    meta_sha = "" if tau_calib_meta_sha256 is None else str(tau_calib_meta_sha256)

    axis_sha = assistant_axis_sha256
    if not axis_sha:
        if axis_tensors is None:
            raise ContractError(
                "build_compat 需要 assistant_axis_sha256，或给 axis_tensors（+ tau_gdn/tau_qsa）现算"
            )
        if tau_gdn is None or tau_qsa is None:
            raise ContractError("由 axis_tensors 现算 assistant_axis_sha256 时必须给 tau_gdn / tau_qsa")
        axis_sha = compute_assistant_axis_sha256(
            profile, axis_tensors, tau_gdn, tau_qsa, meta_sha
        )

    compat: dict[str, Any] = dict(extra or {})
    compat.update(profile.compat_fields())
    compat["projection_path"] = projection_path
    compat["chat_template_sha256"] = str(chat_template_sha256)
    compat["dir_registry_sha256"] = str(dir_registry_sha256)
    compat["mapping_GA_sha256"] = str(mapping_GA_sha256)
    compat["assistant_axis_sha256"] = str(axis_sha)
    compat["tau_calib_meta_sha256"] = meta_sha
    compat["sha256"] = compute_compat_self_sha256(compat)
    return compat


# --------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------
def validate_compat(
    compat: Mapping[str, Any],
    profile: ModelProfile,
    *,
    dir_registry_sha256: str | None = None,
    mapping_GA_sha256: str | None = None,
    axis_tensors: Sequence[Sequence[float]] | None = None,
    tau_gdn: float | None = None,
    tau_qsa: float | None = None,
    tau_calib_meta_sha256: str | None = None,
) -> None:
    """校验 compat 与 profile / 标定产物一致；任一不符抛 `CompatMismatch`。"""
    if not isinstance(compat, Mapping):
        raise CompatMismatch(f"compat 必须是映射，实际 {type(compat)!r}")

    for key, want in profile.compat_fields().items():
        if key not in compat:
            raise CompatMismatch(f"compat 缺字段 {key}（profile {profile.model_tag}）")
        got = compat[key]
        if got != want:
            raise CompatMismatch(
                f"compat 字段 {key} 不匹配：profile={want!r} compat={got!r}"
            )

    pp = compat.get("projection_path")
    if pp not in PROJECTION_PATHS:
        raise CompatMismatch(
            f"compat 字段 projection_path 非法：{pp!r}，必须为 {PROJECTION_PATHS} 之一"
        )

    for field in HASH_FIELDS:
        value = compat.get(field)
        if not isinstance(value, str) or not value:
            raise CompatMismatch(f"compat 字段 {field} 缺失或为空")

    if dir_registry_sha256 is not None and compat["dir_registry_sha256"] != dir_registry_sha256:
        raise CompatMismatch(
            f"compat 字段 dir_registry_sha256 不匹配：期望 {dir_registry_sha256}"
            f" 实得 {compat['dir_registry_sha256']}"
        )
    if mapping_GA_sha256 is not None and compat["mapping_GA_sha256"] != mapping_GA_sha256:
        raise CompatMismatch(
            f"compat 字段 mapping_GA_sha256 不匹配：期望 {mapping_GA_sha256}"
            f" 实得 {compat['mapping_GA_sha256']}"
        )
    if tau_calib_meta_sha256 is not None and compat["tau_calib_meta_sha256"] != str(
        tau_calib_meta_sha256
    ):
        raise CompatMismatch(
            f"compat 字段 tau_calib_meta_sha256 不匹配：期望 {tau_calib_meta_sha256}"
            f" 实得 {compat['tau_calib_meta_sha256']}"
        )

    if axis_tensors is not None:
        if tau_gdn is None or tau_qsa is None:
            raise ContractError("校验 assistant_axis_sha256 需要 tau_gdn / tau_qsa")
        meta_sha = (
            compat["tau_calib_meta_sha256"]
            if tau_calib_meta_sha256 is None
            else str(tau_calib_meta_sha256)
        )
        want_axis = compute_assistant_axis_sha256(
            profile, axis_tensors, tau_gdn, tau_qsa, meta_sha
        )
        if want_axis != compat["assistant_axis_sha256"]:
            raise CompatMismatch(
                f"compat 字段 assistant_axis_sha256 不匹配：重算 {want_axis}"
                f" 实得 {compat['assistant_axis_sha256']}"
            )

    self_sha = compute_compat_self_sha256(compat)
    if self_sha != compat["sha256"]:
        raise CompatMismatch(
            f"compat 字段 sha256 自哈希不匹配：重算 {self_sha} 实得 {compat['sha256']}"
        )


# --------------------------------------------------------------------------
# 落盘
# --------------------------------------------------------------------------
def save_compat(path: str | Path, compat: Mapping[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(dict(compat), ensure_ascii=False, indent=2)
    p.write_text(text + "\n", encoding="utf-8")


def load_compat(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContractError(f"compat 文件不存在: {p}") from exc
    if not isinstance(payload, dict):
        raise ContractError(f"compat 文件顶层必须是对象: {p}")
    return payload


__all__ = [
    "HASH_FIELDS",
    "PROJECTION_PATHS",
    "build_compat",
    "compute_assistant_axis_sha256",
    "compute_compat_self_sha256",
    "compute_omega_tilde_layer_sha256",
    "compute_tau_calib_meta_sha256",
    "load_compat",
    "save_compat",
    "validate_compat",
]
