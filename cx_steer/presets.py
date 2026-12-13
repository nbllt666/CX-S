"""预设注册表（§10.1 `agents[]`）与 G/A 映射（§8 / §9.1 / spec D7）。

口径（写死）：
- `presets[]` → `Preset`（`name` / `version` / `k_add` / `epsilon{GDN,QSA}`）；
  `k_add` 是**纯 preset 参数**（§5.5），客户端与 pairs.json 不得覆盖；
  `epsilon` 两档都必须 > 0（`SteeringSpec.epsilon=[GDN,QSA]` 的唯一来源）；
- `agents[]` → `AgentConfig`（`auto_authorize` 是 **agent 级**落点，不进请求体）；
  `load_presets` 的返回仍是 `dict[str, Preset]`，agents 挂在 `PresetTable.agents`；
- `mapping_GA`：v2.0 §8.2 的原始映射**未随文档提供**（spec D7），此处定义**服务端闭环的
  确定性默认映射**（`version=1`）并落 `mapping_GA.json`、进 `compat.mapping_GA_sha256`；
  **改版必须换哈希**（`mapping_ga_sha256`）以触发重放；
- κ **不在本映射内施加**（`SteerCompiler` 唯一一处施加，§8）；`mapping_ga()` 的 `kappa`
  形参只做范围校验，不改变 `alpha_norm` / `g_raw`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from .canonical import hash_canonical
from .errors import ContractError
from .types import GROUP_NAME, Preset, as_group

#: `mapping_GA.json` 结构版本（映射语义变更时递增 → 哈希变 → 全量重放）
MAPPING_GA_SCHEMA_VERSION = 1

_EPSILON_GROUPS: tuple[int, ...] = (0, 1)


# --------------------------------------------------------------------------
# agents[]
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class AgentConfig:
    """`agents[]` 一项：preset 绑定 + agent 级 `auto_authorize`（§10.1 / §3.5）。"""

    agent_id: int
    preset: str
    auto_authorize: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": int(self.agent_id),
            "preset": self.preset,
            "auto_authorize": bool(self.auto_authorize),
        }


class PresetTable(dict):
    """`name → Preset` 映射，并携带 `agent_id → AgentConfig`。

    `load_presets()` 的契约返回类型是 `dict[str, Preset]`（预设表本体），而
    `agents[]` 的 `preset` / `auto_authorize` 落点是 agent 级；用 dict 子类挂
    `.agents`，避免出现第二套并行注册表。
    """

    def __init__(
        self,
        presets: Mapping[str, Preset],
        agents: Mapping[int, AgentConfig] | None = None,
    ) -> None:
        super().__init__(presets)
        self.agents: dict[int, AgentConfig] = dict(agents or {})

    def agent(self, agent_id: int) -> AgentConfig:
        key = int(agent_id)
        if key not in self.agents:
            raise ContractError(
                f"agent_id={key} 未在 agents[] 注册；已注册: {sorted(self.agents)}",
                code="unknown_agent",
            )
        return self.agents[key]

    def preset_of(self, agent_id: int) -> Preset:
        return self[self.agent(agent_id).preset]

    def by_version(self, version: int) -> Preset | None:
        want = int(version)
        for name in sorted(self):
            if int(self[name].version) == want:
                return self[name]
        return None


# --------------------------------------------------------------------------
# load_presets
# --------------------------------------------------------------------------
def load_presets(doc: Mapping[str, Any]) -> PresetTable:
    """解析 `{"presets": [...], "agents": [...]}` → `PresetTable`（`dict[str, Preset]`）。

    校验：`epsilon > 0`、`k_add > 0`、`name` 唯一、`agents[].preset` 必须已定义、
    `agent_id` 唯一且 ≥1。
    """
    if not isinstance(doc, Mapping):
        raise ContractError(f"预设文档必须是 JSON 对象，实际 {type(doc).__name__}")

    raw_presets = doc.get("presets")
    if not isinstance(raw_presets, (list, tuple)) or not raw_presets:
        raise ContractError("预设文档缺少非空的 presets 列表")

    presets: dict[str, Preset] = {}
    for i, item in enumerate(raw_presets):
        preset = _parse_preset(item, i)
        if preset.name in presets:
            raise ContractError(f"preset 名称重复: {preset.name!r}")
        presets[preset.name] = preset

    agents = _parse_agents(doc.get("agents"), presets)
    return PresetTable(presets, agents)


def _parse_preset(item: Any, index: int) -> Preset:
    where = f"presets[{index}]"
    if not isinstance(item, Mapping):
        raise ContractError(f"{where} 必须是对象")

    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ContractError(f"{where}.name 必须是非空字符串")
    name = name.strip()

    version = _require_int(item.get("version", 0), f"{where}.version")
    if version < 0:
        raise ContractError(f"{where}.version 必须 ≥0，实际 {version}")

    k_add = _require_positive(item.get("k_add", 1.0), f"{where}.k_add")

    raw_eps = item.get("epsilon")
    if not isinstance(raw_eps, Mapping):
        raise ContractError(f"{where}.epsilon 必须是 {{GDN, QSA}} 对象")

    eps: dict[int, float] = {}
    for key, value in raw_eps.items():
        group = _group_of(key, f"{where}.epsilon")
        if group not in _EPSILON_GROUPS:
            raise ContractError(f"{where}.epsilon 含未知层组 {key!r}；只允许 GDN / QSA")
        eps[group] = _require_positive(value, f"{where}.epsilon[{key}]")
    for group in _EPSILON_GROUPS:
        if group not in eps:
            raise ContractError(f"{where}.epsilon 缺少 {GROUP_NAME[group]} 档")

    return Preset(
        name=name,
        version=version,
        k_add=k_add,
        epsilon_gdn=eps[0],
        epsilon_qsa=eps[1],
    )


def _parse_agents(raw: Any, presets: Mapping[str, Preset]) -> dict[int, AgentConfig]:
    if raw is None:
        return {}
    if not isinstance(raw, (list, tuple)):
        raise ContractError("agents 必须是数组")

    agents: dict[int, AgentConfig] = {}
    for i, item in enumerate(raw):
        where = f"agents[{i}]"
        if not isinstance(item, Mapping):
            raise ContractError(f"{where} 必须是对象")
        agent_id = _require_int(item.get("agent_id"), f"{where}.agent_id")
        if agent_id < 1:
            raise ContractError(f"{where}.agent_id 必须 ≥1，实际 {agent_id}")
        if agent_id in agents:
            raise ContractError(f"{where}.agent_id={agent_id} 重复")
        preset_name = item.get("preset")
        if not isinstance(preset_name, str) or preset_name not in presets:
            raise ContractError(
                f"{where}.preset 未在 presets 中定义: {preset_name!r}；已定义 {sorted(presets)}"
            )
        auto = item.get("auto_authorize", False)
        if not isinstance(auto, bool):
            raise ContractError(f"{where}.auto_authorize 必须是布尔值，实际 {auto!r}")
        agents[agent_id] = AgentConfig(
            agent_id=agent_id, preset=preset_name, auto_authorize=auto
        )
    return agents


def epsilon_pair(preset: Preset) -> list[float]:
    """`SteeringSpec.epsilon` 的 `[GDN, QSA]` 两档（顺序即层组枚举）。"""
    return [float(preset.epsilon_gdn), float(preset.epsilon_qsa)]


def first_preset(presets: Any) -> Preset:
    """从预设表取一个确定性预设（agent 1 优先，其次按名字排序取首个）。"""
    if isinstance(presets, Preset):
        return presets
    if isinstance(presets, Mapping) and presets:
        if isinstance(presets, PresetTable) and presets.agents:
            return presets.preset_of(min(presets.agents))
        return presets[sorted(presets, key=str)[0]]
    raise ContractError("预设表为空，无法解析 preset", status=500, code="presets_empty")


# --------------------------------------------------------------------------
# mapping_GA（§8 / §9.1）
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class MappingGAConfig:
    """`mapping_GA.json` 的确定性参数（服务端闭环默认映射，spec D7）。"""

    version: int = MAPPING_GA_SCHEMA_VERSION
    alpha_scale: float = 0.02
    mu_ref: float = 0.0
    gain_scale: float = 0.30
    p_ref_valence: float = 1.0 / 3.0
    g_raw_floor: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": int(self.version),
            "alpha_scale": float(self.alpha_scale),
            "mu_ref": float(self.mu_ref),
            "gain_scale": float(self.gain_scale),
            "p_ref_valence": float(self.p_ref_valence),
            "g_raw_floor": float(self.g_raw_floor),
        }

    @classmethod
    def from_dict(cls, doc: Any) -> MappingGAConfig:
        if isinstance(doc, cls):
            return doc
        if not isinstance(doc, Mapping):
            raise ContractError(
                f"mapping_GA 必须是对象或 MappingGAConfig，实际 {type(doc).__name__}"
            )
        version = _require_int(
            doc.get("version", MAPPING_GA_SCHEMA_VERSION), "mapping_GA.version"
        )
        if version < 1:
            raise ContractError(f"mapping_GA.version 必须 ≥1，实际 {version}")
        floor = _require_finite(doc.get("g_raw_floor", 0.0), "mapping_GA.g_raw_floor")
        if floor < 0.0:
            raise ContractError(
                f"mapping_GA.g_raw_floor 必须 ≥0（A9b g_raw≥0 约定），实际 {floor}"
            )
        return cls(
            version=version,
            alpha_scale=_require_finite(
                doc.get("alpha_scale", 0.02), "mapping_GA.alpha_scale"
            ),
            mu_ref=_require_finite(doc.get("mu_ref", 0.0), "mapping_GA.mu_ref"),
            gain_scale=_require_finite(
                doc.get("gain_scale", 0.30), "mapping_GA.gain_scale"
            ),
            p_ref_valence=_require_finite(
                doc.get("p_ref_valence", 1.0 / 3.0), "mapping_GA.p_ref_valence"
            ),
            g_raw_floor=floor,
        )


DEFAULT_MAPPING_GA = MappingGAConfig()


def default_mapping_ga() -> dict[str, Any]:
    """默认 `mapping_GA.json` 内容（`version=1`，服务端闭环默认映射）。"""
    return DEFAULT_MAPPING_GA.to_dict()


def mapping_ga_sha256(doc: Any) -> str:
    """`mapping_GA_sha256 = sha256(规范化序列化 mapping_GA)`（canonical 编码）。"""
    if isinstance(doc, MappingGAConfig):
        doc = doc.to_dict()
    if not isinstance(doc, Mapping):
        raise ContractError(f"mapping_GA 必须是对象，实际 {type(doc).__name__}")
    return hash_canonical(dict(doc))


def mapping_ga(
    mu: float,
    kappa: float,
    p_valence: float,
    cfg: MappingGAConfig | Mapping[str, Any] | None = None,
) -> dict[str, float]:
    """decider 输出 `(μ, κ, p_valence)` → `{alpha_norm, g_raw}`（服务端闭环）。

    `alpha_norm = alpha_scale · (μ − μ_ref)`、`g_raw = 1 + gain_scale · (p_valence − p_ref_valence)`，
    两者按 **binary32** 取值；`g_raw` 下限 clamp 到 `g_raw_floor`（默认 0.0，与 A9b 约定一致）。
    `kappa` 只做范围校验（`[0,1]`），**不在映射内施加**——κ 由 `SteerCompiler` 唯一一处施加。
    """
    config = MappingGAConfig.from_dict(cfg) if cfg is not None else DEFAULT_MAPPING_GA

    kappa_value = _require_finite(kappa, "mapping_GA.kappa")
    if not 0.0 <= kappa_value <= 1.0:
        raise ContractError(f"kappa 必须在 [0,1] 内，实际 {kappa_value!r}")

    mu_value = _require_finite(mu, "mapping_GA.mu")
    p_value = _require_finite(p_valence, "mapping_GA.p_valence")

    alpha_norm = _f32(float(config.alpha_scale) * (mu_value - float(config.mu_ref)))
    g_raw = _f32(
        1.0 + float(config.gain_scale) * (p_value - float(config.p_ref_valence))
    )
    floor = _f32(config.g_raw_floor)
    if g_raw < floor:
        g_raw = floor
    return {"alpha_norm": alpha_norm, "g_raw": g_raw}


# --------------------------------------------------------------------------
# 内部工具
# --------------------------------------------------------------------------
def _f32(x: float) -> float:
    """binary32 语义取值（kernel 只读 float32）。"""
    return float(np.float32(x))


def _require_int(value: Any, where: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ContractError(f"{where} 必须是整数，实际 {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise ContractError(f"{where} 必须是整数，实际 {value!r}")


def _require_finite(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(f"{where} 必须是数值，实际 {value!r}")
    out = float(value)
    if not np.isfinite(out):
        raise ContractError(f"{where} 必须是有限值，实际 {value!r}")
    return out


def _require_positive(value: Any, where: str) -> float:
    out = _require_finite(value, where)
    if out <= 0.0:
        raise ContractError(f"{where} 必须 > 0，实际 {out!r}")
    return out


def _group_of(key: Any, where: str) -> int:
    text = str(key).strip()
    for candidate in (text, text.upper()):
        try:
            return as_group(candidate)
        except (ValueError, KeyError):
            continue
    raise ContractError(f"{where} 含未知层组 {key!r}；允许 GDN / QSA")


__all__ = [
    "DEFAULT_MAPPING_GA",
    "MAPPING_GA_SCHEMA_VERSION",
    "AgentConfig",
    "MappingGAConfig",
    "PresetTable",
    "default_mapping_ga",
    "epsilon_pair",
    "first_preset",
    "load_presets",
    "mapping_ga",
    "mapping_ga_sha256",
]
