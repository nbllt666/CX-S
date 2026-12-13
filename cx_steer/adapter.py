"""SteerAdapter（§10.0 / §10.2 / §10.2.1 / §10.3）：请求体 `steer` → ParsedSteer → 编译产物。

契约（写死）：
- `steer` **必须在请求体顶层**，每轮显式下发；省略 → 400；`steer: null` ≡ `{"enabled": false}`；
  嵌套在 `sampling` 里的 `steer` **不认**（顶层缺失即 400）。
- 标准链路**禁止任何系数类字段**（`FORBIDDEN_STEER_FIELDS`），`steer` 顶层 / `layers[]` /
  `dirs[]` 三层都查；`coeff_override` 只在 `debug=True` 的 dirs 项里合法，标准端点恒 400。
- `layer` / `dirs[].id` 是**选择符**（客户端可传）；`enabled=false` 时 `layers` 宽松忽略但记审计
  （`ignored_layers=true`），不因形态不合法而 400。
- `layer_group` 只是子集筛选提示：不参与 `‖h̄‖` 取值，`group_resolved` 由 `profile.layer_types`
  权威覆写（`SteerCompiler` Step 0），审计同时记 `layer_group_requested` / `layer_group_resolved`；
  **不合法取值仍 400**（枚举校验）。
- 系数全部服务端合成：`coeffs` 缺失 → **降级恒等**（不抛错、`applied=false`、审计
  `degraded=true` / `reason="coeffs_unavailable"`），与 DEGRADED 语义一致。
- debug 覆盖：系数直接取 `coeff_override`（`source="debug_override"`，审计 `override_kappa`），
  `coeff_override.kappa` 缺省 1.0、范围 `[0,1]`。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

from .compiler import CompileRequest, DirCoeff, LayerDirs, SteerCompiler
from .errors import ContractError
from .ids import IdRegistry, dir_registry_sha256
from .presets import MappingGAConfig, PresetTable, default_mapping_ga, mapping_ga_sha256
from .types import CompiledSteer, ModelProfile, Preset, SteeringSpec, as_group

#: 标准链路禁止出现的系数 / 覆写类字段（顶层、layers 项、dirs 项都查）
FORBIDDEN_STEER_FIELDS: tuple[str, ...] = (
    "alpha_norm",
    "g_raw",
    "alpha_abs",
    "g",
    "kappa",
    "coeff_override",
    "mode",
    "k_add",
    "opposite",
    "opposite_id",
)

#: `coeff_override` 内部合法键（debug 通道唯一例外）
_OVERRIDE_KEYS: frozenset[str] = frozenset({"alpha_norm", "g_raw", "kappa"})

#: `coeff_override.kappa` 缺省值（不做收缩；绕过 decider 时 κ 无来源）
DEFAULT_OVERRIDE_KAPPA = 1.0

_DEFAULT_AGENT_ID = 1
_DEFAULT_RULES_VERSION = 0


# --------------------------------------------------------------------------
# 解析产物
# --------------------------------------------------------------------------
@dataclass
class ParsedSteer:
    """`steer` 字段的解析结果（`layers` 已合并去重、层组枚举已校验）。"""

    request_id: int = 0
    agent_id: int | None = None
    preset_version: int | None = None
    rules_version: int | None = None
    enabled: bool = False
    layers: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] | None = None
    debug: bool = False
    ignored_layers: bool = False

    @property
    def dir_ids(self) -> list[str]:
        seen: list[str] = []
        for item in self.layers:
            if item["dir_id"] not in seen:
                seen.append(item["dir_id"])
        return seen

    @property
    def layer_ids(self) -> list[int]:
        return sorted({int(item["layer"]) for item in self.layers})

    @property
    def has_override(self) -> bool:
        return any(item.get("coeff_override") for item in self.layers)

    def coeff_overrides(self) -> dict[str, dict[str, float]]:
        return {
            str(item["dir_id"]): dict(item["coeff_override"])
            for item in self.layers
            if item.get("coeff_override")
        }

    def to_layer_dirs(self) -> list[LayerDirs]:
        grouped: dict[int, list[str]] = {}
        groups: dict[int, str | None] = {}
        for item in self.layers:
            layer = int(item["layer"])
            grouped.setdefault(layer, []).append(str(item["dir_id"]))
            groups.setdefault(layer, item.get("layer_group_requested"))
        return [
            LayerDirs(
                layer=layer, dirs=tuple(grouped[layer]), layer_group=groups[layer]
            )
            for layer in sorted(grouped)
        ]


@dataclass
class AdapterResult:
    """一轮 adapter 产物：spec + `steer_ack` + 审计 + （可选）编译结果。"""

    spec: SteeringSpec
    ack: dict[str, Any]
    audit: dict[str, Any]
    parsed: ParsedSteer
    compiled: CompiledSteer | None = None
    degraded: bool = False
    reason: str | None = None

    @property
    def applied(self) -> bool:
        return bool(self.ack.get("applied"))


# --------------------------------------------------------------------------
# parse
# --------------------------------------------------------------------------
def extract_steer(payload: Any) -> Any:
    """取请求体**顶层** `steer`；缺失 → 400（嵌套在 `sampling` 里不认）。"""
    if not isinstance(payload, Mapping):
        raise ContractError(f"请求体必须是 JSON 对象，实际 {type(payload).__name__}")
    if "steer" not in payload:
        raise ContractError(
            "缺少顶层 steer 字段（每轮必须显式下发；steer 嵌套在 sampling 等子对象里不认）"
        )
    return payload["steer"]


def parse_steer(
    payload: Mapping[str, Any],
    *,
    profile: ModelProfile,
    registry: IdRegistry,
    debug: bool = False,
) -> ParsedSteer:
    """解析请求体 `steer` → `ParsedSteer`（不编译、不下发）。"""
    steer = extract_steer(payload)
    if steer is None:
        return ParsedSteer(enabled=False, layers=[], raw=None, debug=bool(debug))
    if not isinstance(steer, Mapping):
        raise ContractError(
            f"steer 必须是对象或 null，实际 {type(steer).__name__}"
        )

    _check_forbidden(steer, where="steer")

    enabled = steer.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ContractError(f"steer.enabled 必须是布尔值，实际 {enabled!r}")

    request_id = _opt_int(steer.get("request_id"), "steer.request_id") or 0
    agent_id = _opt_int(steer.get("agent_id"), "steer.agent_id")
    preset_version = _opt_int(steer.get("preset_version"), "steer.preset_version")
    rules_version = _opt_int(steer.get("rules_version"), "steer.rules_version")
    raw = dict(steer)

    if not enabled:
        layers_raw = steer.get("layers")
        return ParsedSteer(
            request_id=request_id,
            agent_id=agent_id,
            preset_version=preset_version,
            rules_version=rules_version,
            enabled=False,
            layers=[],
            raw=raw,
            debug=bool(debug),
            ignored_layers=bool(layers_raw),
        )

    layers = _parse_layers(
        steer.get("layers"), profile=profile, registry=registry, debug=bool(debug)
    )
    return ParsedSteer(
        request_id=request_id,
        agent_id=agent_id,
        preset_version=preset_version,
        rules_version=rules_version,
        enabled=True,
        layers=layers,
        raw=raw,
        debug=bool(debug),
        ignored_layers=False,
    )


def _parse_layers(
    layers_raw: Any,
    *,
    profile: ModelProfile,
    registry: IdRegistry,
    debug: bool,
) -> list[dict[str, Any]]:
    if not isinstance(layers_raw, (list, tuple)) or not layers_raw:
        raise ContractError("steer.enabled=true 时 layers 必须是非空数组")

    parsed: list[dict[str, Any]] = []
    seen: dict[tuple[int, str], dict[str, Any]] = {}
    for i, entry in enumerate(layers_raw):
        where = f"steer.layers[{i}]"
        if not isinstance(entry, Mapping):
            raise ContractError(f"{where} 必须是对象")
        _check_forbidden(entry, where=where)

        if "layer" not in entry:
            raise ContractError(f"{where} 缺少 layer")
        layer = _require_int(entry["layer"], f"{where}.layer")
        if layer not in profile.injectable_layers:
            raise ContractError(
                f"{where}.layer={layer} 不可注入（允许 1..{profile.num_layers - 1}）"
            )

        group = entry.get("layer_group")
        group_name = None if group is None else _group_name(group, f"{where}.layer_group")

        dirs = entry.get("dirs")
        if not isinstance(dirs, (list, tuple)) or not dirs:
            raise ContractError(f"{where}.dirs 必须是非空数组")

        for j, item in enumerate(dirs):
            dir_where = f"{where}.dirs[{j}]"
            dir_id, override = _parse_dir(
                item, where=dir_where, registry=registry, debug=debug
            )
            key = (layer, dir_id)
            prev = seen.get(key)
            if prev is not None:
                if prev.get("coeff_override") != override:
                    raise ContractError(
                        f"{dir_where} 重复方向 {dir_id!r}@layer {layer} 且 coeff_override 冲突"
                    )
                continue                                   # 层重复 / dir 重复 → 合并
            record = {
                "layer": layer,
                "dir_id": dir_id,
                "layer_group_requested": group_name,
                "coeff_override": override,
            }
            seen[key] = record
            parsed.append(record)

    parsed.sort(key=lambda item: item["layer"])
    return parsed


def _parse_dir(
    item: Any, *, where: str, registry: IdRegistry, debug: bool
) -> tuple[str, dict[str, float] | None]:
    override: dict[str, float] | None = None
    if isinstance(item, str):
        dir_id = item.strip()
    elif isinstance(item, Mapping):
        _check_forbidden(
            item,
            where=where,
            allow=frozenset({"coeff_override"}) if debug else frozenset(),
        )
        if "id" not in item:
            raise ContractError(f"{where} 缺少 id")
        dir_id = str(item["id"]).strip()
        if "coeff_override" in item:
            if not debug:
                raise ContractError(
                    f"{where}.coeff_override 仅 /v1/debug/steer（debug_mode=true）允许；标准端点恒 400"
                )
            override = _parse_override(item["coeff_override"], where=f"{where}.coeff_override")
    else:
        raise ContractError(f"{where} 必须是字符串 id 或 {{id: ...}} 对象")

    if not dir_id:
        raise ContractError(f"{where} 方向 id 不能为空")
    if dir_id not in registry.slots:
        raise ContractError(f"{where} 未知方向 id: {dir_id!r}")
    return dir_id, override


def _parse_override(raw: Any, *, where: str) -> dict[str, float]:
    if not isinstance(raw, Mapping):
        raise ContractError(f"{where} 必须是对象")
    _check_forbidden(raw, where=where, allow=_OVERRIDE_KEYS)
    for key in ("alpha_norm", "g_raw"):
        if key not in raw:
            raise ContractError(f"{where} 缺少 {key}")
    alpha_norm = _require_finite(raw["alpha_norm"], f"{where}.alpha_norm")
    g_raw = _require_finite(raw["g_raw"], f"{where}.g_raw")
    kappa = _require_finite(raw.get("kappa", DEFAULT_OVERRIDE_KAPPA), f"{where}.kappa")
    if not 0.0 <= kappa <= 1.0:
        raise ContractError(f"{where}.kappa 必须在 [0,1] 内，实际 {kappa!r}")
    return {"alpha_norm": alpha_norm, "g_raw": g_raw, "kappa": kappa}


# --------------------------------------------------------------------------
# SteerAdapter
# --------------------------------------------------------------------------
class SteerAdapter:
    """`steer` 字段 → `SteeringSpec` + `steer_ack` + 审计（唯一 `set_enabled` 出口）。"""

    def __init__(
        self,
        profile: ModelProfile,
        registry: IdRegistry,
        calib: Any,
        presets: Any,
        compiler: SteerCompiler | Mapping[int, SteerCompiler],
        *,
        debug_mode: bool = False,
        mapping_ga: Any = None,
    ) -> None:
        self.profile = profile
        self.registry = registry
        self.calib = calib
        self.presets = presets
        self.compiler = compiler
        if isinstance(compiler, Mapping):
            self.compilers: dict[int, SteerCompiler] = {
                int(k): v for k, v in compiler.items()
            }
        else:
            preset = getattr(compiler, "preset", None)
            version = int(getattr(preset, "version", 0))
            self.compilers = {version: compiler}
        self.debug_mode = bool(debug_mode)
        doc = default_mapping_ga() if mapping_ga is None else mapping_ga
        self.mapping_ga_config = MappingGAConfig.from_dict(doc)
        self.mapping_ga_sha256 = mapping_ga_sha256(doc)

    # ------------------------------------------------------------------ 入口
    def parse(
        self,
        payload: Mapping[str, Any],
        *,
        nested: bool = True,
        debug: bool | None = None,
    ) -> ParsedSteer:
        """`nested=True` 收标准请求体（顶层 `steer`）；`False` 收 debug 端点体（即 steer 内容）。"""
        use_debug = self.debug_mode if debug is None else bool(debug)
        doc = payload if nested else {"steer": payload}
        return parse_steer(
            doc, profile=self.profile, registry=self.registry, debug=use_debug
        )

    def apply_steer_field(self, payload: Mapping[str, Any], **kwargs: Any) -> AdapterResult:
        """便捷入口：先 `parse`（debug 由 `adapter.debug_mode` 决定），再 `apply`。"""
        nested = kwargs.pop("nested", True)
        debug = kwargs.pop("debug", None)
        parsed = self.parse(payload, nested=nested, debug=debug)
        return self.apply(parsed, **kwargs)

    def apply(
        self,
        parsed: ParsedSteer,
        *,
        request_id: int | None = None,
        agent_id: int = _DEFAULT_AGENT_ID,
        rules_version: int = _DEFAULT_RULES_VERSION,
        coeffs: Any = None,
    ) -> AdapterResult:
        eff_request = (
            int(parsed.request_id) if request_id is None else _require_int(request_id, "request_id")
        )
        eff_agent = (
            int(parsed.agent_id)
            if parsed.agent_id is not None
            else _require_int(agent_id, "agent_id")
        )
        eff_rules = (
            int(parsed.rules_version)
            if parsed.rules_version is not None
            else _require_int(rules_version, "rules_version")
        )
        preset = self._resolve_preset(eff_agent, parsed.preset_version)
        compiler = self._compiler_for(preset)

        if not parsed.enabled:
            return self._identity(
                parsed,
                request_id=eff_request,
                agent_id=eff_agent,
                rules_version=eff_rules,
                preset=preset,
                kappa=0.0,
                reason="steer_disabled",
                degraded=False,
            )

        overrides = parsed.coeff_overrides()
        if overrides:
            kappa = _shared_kappa(overrides)
            source = "debug_override"
            dir_coeffs = {
                dir_id: DirCoeff(alpha_norm=item["alpha_norm"], g_raw=item["g_raw"])
                for dir_id, item in overrides.items()
            }
        else:
            kappa, dir_coeffs, source = _normalize_coeffs(coeffs)

        missing = [dir_id for dir_id in parsed.dir_ids if dir_id not in dir_coeffs]
        if missing or not dir_coeffs:
            # DEGRADED 语义：不抛错、恒等降级、绝不等待
            return self._identity(
                parsed,
                request_id=eff_request,
                agent_id=eff_agent,
                rules_version=eff_rules,
                preset=preset,
                kappa=kappa,
                reason="coeffs_unavailable",
                degraded=True,
            )

        request = CompileRequest(
            layers=parsed.to_layer_dirs(),
            coeffs=dir_coeffs,
            kappa=kappa,
            source=source,
            raw={"kappa": float(kappa)},
        )
        compiled = compiler.compile(
            request,
            request_id=eff_request,
            agent_id=eff_agent,
            rules_version=eff_rules,
        )

        ack = {
            "applied": True,
            "units": int(compiled.spec.n_units),
            "layers": len({int(u.layer) for u in compiled.units}),
            "kappa": float(compiled.spec.kappa),
            "dir_registry_sha256": self._dir_sha(),
            "device_flag": True,
        }
        audit = dict(compiled.audit)
        audit.update(
            self._adapter_audit(
                parsed,
                request_id=eff_request,
                agent_id=eff_agent,
                preset_version=compiled.spec.preset_version,
                rules_version=eff_rules,
                preset=preset,
                kappa=float(compiled.spec.kappa),
                ack=ack,
                source=source,
                override_kappa=(float(kappa) if source == "debug_override" else None),
                degraded=False,
                reason=None,
            )
        )
        return AdapterResult(
            spec=compiled.spec,
            ack=ack,
            audit=audit,
            parsed=parsed,
            compiled=compiled,
        )

    def identity(
        self,
        parsed: ParsedSteer,
        *,
        reason: str = "degraded",
        request_id: int | None = None,
        agent_id: int = _DEFAULT_AGENT_ID,
        rules_version: int = _DEFAULT_RULES_VERSION,
    ) -> AdapterResult:
        """显式恒等轮（会话 DEGRADED / settle 软着陆）：`applied=false`，不抛错。"""
        eff_request = (
            int(parsed.request_id) if request_id is None else _require_int(request_id, "request_id")
        )
        eff_agent = (
            int(parsed.agent_id)
            if parsed.agent_id is not None
            else _require_int(agent_id, "agent_id")
        )
        eff_rules = (
            int(parsed.rules_version)
            if parsed.rules_version is not None
            else _require_int(rules_version, "rules_version")
        )
        preset = self._resolve_preset(eff_agent, parsed.preset_version)
        return self._identity(
            parsed,
            request_id=eff_request,
            agent_id=eff_agent,
            rules_version=eff_rules,
            preset=preset,
            kappa=0.0,
            reason=reason,
            degraded=True,
        )

    # -------------------------------------------------------------- 内部组装
    def _identity(
        self,
        parsed: ParsedSteer,
        *,
        request_id: int,
        agent_id: int,
        rules_version: int,
        preset: Preset,
        kappa: float,
        reason: str,
        degraded: bool,
    ) -> AdapterResult:
        spec = SteeringSpec(
            request_id=int(request_id),
            agent_id=int(agent_id),
            preset_version=int(preset.version),
            rules_version=int(rules_version),
            n_units=0,
            enabled=False,
            epsilon=[float(preset.epsilon_gdn), float(preset.epsilon_qsa)],
            kappa=float(kappa),
        )
        ack = {
            "applied": False,
            "units": 0,
            "layers": 0,
            "kappa": float(kappa),
            "dir_registry_sha256": self._dir_sha(),
            "device_flag": False,
        }
        audit: dict[str, Any] = {
            "raw": {"kappa": float(kappa)},
            "alpha_norm_set": {},
            "g_raw_set": {},
            "g_a_branch": {},
            "layer_group_requested": {},
            "layer_group_resolved": {},
            "pair_declared_group": {},
            "units": [],
        }
        audit.update(
            self._adapter_audit(
                parsed,
                request_id=request_id,
                agent_id=agent_id,
                preset_version=spec.preset_version,
                rules_version=rules_version,
                preset=preset,
                kappa=float(kappa),
                ack=ack,
                source="decider",
                override_kappa=None,
                degraded=degraded,
                reason=reason,
            )
        )
        return AdapterResult(
            spec=spec,
            ack=ack,
            audit=audit,
            parsed=parsed,
            compiled=None,
            degraded=bool(degraded),
            reason=reason,
        )

    def _adapter_audit(
        self,
        parsed: ParsedSteer,
        *,
        request_id: int,
        agent_id: int,
        preset_version: int,
        rules_version: int,
        preset: Preset,
        kappa: float,
        ack: Mapping[str, Any],
        source: str,
        override_kappa: float | None,
        degraded: bool,
        reason: str | None,
    ) -> dict[str, Any]:
        return {
            "request_id": int(request_id),
            "agent_id": int(agent_id),
            "preset_version": int(preset_version),
            "rules_version": int(rules_version),
            "coeff_source": source,
            "override_kappa": override_kappa,
            "kappa": float(kappa),
            "steer_ack": dict(ack),
            "raw_steer": parsed.raw,
            "degraded": bool(degraded),
            "degrade_reason": reason,
            "debug": bool(parsed.debug),
            "ignored_layers": bool(parsed.ignored_layers),
            "dir_registry_sha256": self._dir_sha(),
            "mapping_GA_sha256": self.mapping_ga_sha256,
            "epsilon": [float(preset.epsilon_gdn), float(preset.epsilon_qsa)],
        }

    # ------------------------------------------------------------------ 解析
    def _resolve_preset(self, agent_id: int, declared_version: int | None) -> Preset:
        table = self.presets
        preset: Preset | None = None
        if isinstance(table, PresetTable):
            if agent_id in table.agents:
                preset = table[table.agents[agent_id].preset]
            elif declared_version is not None:
                preset = table.by_version(declared_version)
            elif len(table) == 1:
                preset = next(iter(table.values()))
            else:
                raise ContractError(
                    f"agent_id={agent_id} 未在 agents[] 注册（已定义 preset: {sorted(table)}）",
                    code="unknown_agent",
                )
        elif isinstance(table, Preset):
            preset = table
        elif isinstance(table, Mapping) and table:
            if declared_version is not None:
                for name in sorted(table, key=str):
                    if int(table[name].version) == int(declared_version):
                        preset = table[name]
                        break
            if preset is None:
                preset = table[sorted(table, key=str)[0]]
        if preset is None:
            raise ContractError("无法解析 preset（预设表为空）", status=500, code="presets_empty")

        if declared_version is not None and int(declared_version) != int(preset.version):
            raise ContractError(
                f"steer.preset_version={declared_version} 与 agent {agent_id} 绑定的 preset "
                f"版本 {preset.version} 不一致"
            )
        return preset

    def _compiler_for(self, preset: Preset) -> SteerCompiler:
        """按 preset 版本取 compiler（多 agent 多 preset 时逐个版本隔离，禁止错配）。"""
        compiler = self.compilers.get(int(preset.version))
        if compiler is not None:
            return compiler
        raise ContractError(
            f"没有与 preset 版本 {preset.version} 绑定的 SteerCompiler（per-agent 预设必须在服务端合成）",
            status=500,
            code="preset_mismatch",
        )

    def _dir_sha(self) -> str:
        return dir_registry_sha256(self.registry)


# --------------------------------------------------------------------------
# 系数归一
# --------------------------------------------------------------------------
def _normalize_coeffs(coeffs: Any) -> tuple[float, dict[str, DirCoeff], str]:
    """`coeffs` → `(kappa, {dir_id: DirCoeff}, source)`；缺失即空表（走降级）。"""
    if coeffs is None:
        return 0.0, {}, "decider"
    if isinstance(coeffs, Mapping):
        source = str(coeffs.get("source", "decider"))
        if source != "decider":
            raise ContractError(
                f"decider 通道 source 必须为 'decider'，实际 {source!r}"
                f"（debug 覆盖请用 dirs[].coeff_override）"
            )
        kappa = _require_finite(coeffs.get("kappa", 1.0), "coeffs.kappa")
        if not 0.0 <= kappa <= 1.0:
            raise ContractError(f"coeffs.kappa 必须在 [0,1] 内，实际 {kappa!r}")
        if "dirs" in coeffs:
            raw_dirs = coeffs["dirs"]
        else:
            raw_dirs = {
                key: value
                for key, value in coeffs.items()
                if key not in ("kappa", "source", "dirs", "mu")
            }
        if not isinstance(raw_dirs, Mapping):
            raise ContractError("coeffs.dirs 必须是 {dir_id: {alpha_norm, g_raw}} 对象")
        dir_coeffs: dict[str, DirCoeff] = {}
        for dir_id, item in raw_dirs.items():
            if not isinstance(item, Mapping):
                raise ContractError(f"coeffs[{dir_id!r}] 必须是对象")
            for key in ("alpha_norm", "g_raw"):
                if key not in item:
                    raise ContractError(f"coeffs[{dir_id!r}] 缺少 {key}")
            dir_coeffs[str(dir_id)] = DirCoeff(
                alpha_norm=_require_finite(item["alpha_norm"], f"coeffs[{dir_id!r}].alpha_norm"),
                g_raw=_require_finite(item["g_raw"], f"coeffs[{dir_id!r}].g_raw"),
            )
        return float(kappa), dir_coeffs, "decider"
    raise ContractError(f"coeffs 必须是对象或 None，实际 {type(coeffs).__name__}")


def _shared_kappa(overrides: Mapping[str, Mapping[str, float]]) -> float:
    kappas = {float(item.get("kappa", DEFAULT_OVERRIDE_KAPPA)) for item in overrides.values()}
    if len(kappas) != 1:
        raise ContractError(
            f"同一轮内各 dir 的 coeff_override.kappa 必须一致（κ 只在 SteerCompiler 施加一次），"
            f"实际 {sorted(kappas)}",
            status=422,
            code="kappa_mismatch",
        )
    kappa = kappas.pop()
    if not 0.0 <= kappa <= 1.0:
        raise ContractError(
            f"coeff_override.kappa 必须在 [0,1] 内，实际 {kappa!r}",
            status=422,
            code="invalid_kappa",
        )
    return kappa


# --------------------------------------------------------------------------
# 内部工具
# --------------------------------------------------------------------------
def _check_forbidden(
    obj: Any, *, where: str, allow: frozenset[str] = frozenset()
) -> None:
    if not isinstance(obj, Mapping):
        return
    for key in obj:
        if key in FORBIDDEN_STEER_FIELDS and key not in allow:
            raise ContractError(
                f"{where} 出现系数/覆写类字段 {key!r}（标准链路禁止 {list(FORBIDDEN_STEER_FIELDS)}；"
                "系数由 decider → mapping_GA → SteerCompiler 服务端闭环合成）"
            )


def _group_name(value: Any, where: str) -> str:
    text = str(value).strip()
    for candidate in (text, text.upper()):
        try:
            group = as_group(candidate)
            return "GDN" if group == 0 else "QSA"
        except (ValueError, KeyError):
            continue
    raise ContractError(f"{where} 非法层组 {value!r}；允许 GDN / QSA")


def _opt_int(value: Any, where: str) -> int | None:
    if value is None:
        return None
    return _require_int(value, where)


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
    if not math.isfinite(out):
        raise ContractError(f"{where} 必须是有限值，实际 {value!r}")
    return out


__all__ = [
    "DEFAULT_OVERRIDE_KAPPA",
    "FORBIDDEN_STEER_FIELDS",
    "AdapterResult",
    "ParsedSteer",
    "SteerAdapter",
    "extract_steer",
    "parse_steer",
]
