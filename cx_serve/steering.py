"""Steer 编排（v4.0 §5 / §6）：请求 `steer` 字段 → `SteerPlan` → 引擎 → 审计行。

口径（写死）：
- 唯一编译链 `SteerAdapter.parse → apply → SteerCompiler.compile`，本文件不重算 κ / 系数；
- `steer` 为 `null` / `enabled=false` → **disabled plan**（`applied=false`，不是降级）；
- 系数缺失 → **degraded plan**（恒等继续、不抛错，`degraded=true`）；
- `parse` 阶段的 `ContractError`（形态 / 未知方向 / 禁止字段）**原样上抛**（400/409/422）；
  `compile` 阶段中请求可修正的 `units_exceeded` 同样上抛（422），其余 `ContractError`
  （τ 非法 / 断言失败）→ degraded plan（A9：恒等继续）；
- `record_audit` 落 `data/reports/audit_logs.jsonl`（追加、UTF-8、`ensure_ascii=False`），
  降级时额外写 `degraded_reason`（正常请求为 `""`）；
  `ttft_breakdown_ms` 三分项（queue / compile / engine_first_token）加总严格等于 `ttft_ms`；
- `restore_calls` 恒 0（本服务不主动 restore）；`state_epoch` 由本类单调计数器维护（服务级，每轮 +1）。
"""

from __future__ import annotations

import json
import time
from collections import deque
from pathlib import Path
from typing import Any, Mapping

from cx_steer.adapter import AdapterResult, SteerAdapter
from cx_steer.audit import build_audit_row, check_ttft_breakdown, dump_audit_jsonl
from cx_steer.calib import load_calib
from cx_steer.compat import compute_omega_tilde_layer_sha256, load_compat
from cx_steer.compiler import SteerCompiler
from cx_steer.errors import ContractError
from cx_steer.ids import dir_registry_sha256, load_pairs
from cx_steer.presets import default_mapping_ga, load_presets, mapping_ga_sha256
from cx_steer.types import CalibData, CalibLayer

from .types import GenResult, SteerPlan, Timings

#: 审计落盘默认路径（相对工程根，无绝对路径依赖）
DEFAULT_AUDIT_PATH = Path("data/reports/audit_logs.jsonl")

#: TTFT 分项口径（§5.3：唯一合法 basis）
TTFT_BREAKDOWN_BASIS = "critical"

#: 响应 `graph` 选路（真实引擎）
GRAPH_ENGINE = "engine"

#: `/v1/audit/recent` 单次最多返回行数
RECENT_AUDIT_MAX = 200

#: `SteerPlan.audit` 里 steer_ack 的键（由 adapter 组装）
_ACK_KEY = "steer_ack"

#: 编译期哪些错误必须返回给调用方（而不是 A9 恒等降级）。
#: 只收"改请求就能消除"的客户端错误；τ/A1–A4 等服务端产物问题继续降级保对话。
_RAISE_COMPILE_CODES: frozenset[str] = frozenset(
    {
        "units_exceeded",
        "bipolar_both_sides",
        "independent_layer_mismatch",
        "derived_g_zero",
        "kappa_mismatch",
        "invalid_kappa",
    }
)


class SteeringOrchestrator:
    """持有 profile / registry / calib / presets / compat / adapter，产出 plan 与审计行。"""

    def __init__(
        self,
        profile: Any,
        registry: Any,
        calib: Any,
        presets: Any,
        compat: Any = None,
        adapter: SteerAdapter | None = None,
        *,
        audit_path: str | Path | None = None,
        debug_mode: bool = False,
        coeffs: Any = None,
        axis_ref: str | None = None,
        mapping_ga: Any = None,
    ) -> None:
        self.profile = profile
        self.registry = registry
        self.calib = calib
        self.presets = presets
        self.compat = compat
        self.debug_mode = bool(debug_mode)
        #: decider 系数（服务端合成；None → 每轮降级恒等）
        self.coeffs = coeffs
        self.mapping_ga_sha256 = mapping_ga_sha256(
            default_mapping_ga() if mapping_ga is None else mapping_ga
        )
        self.adapter = adapter if adapter is not None else self._build_adapter(mapping_ga)
        self.dir_registry_sha256 = dir_registry_sha256(registry)
        self.axis_ref = str(axis_ref) if axis_ref is not None else self._default_axis_ref()
        self.audit_path = Path(audit_path) if audit_path is not None else DEFAULT_AUDIT_PATH
        self.state_epoch = 0
        self.restore_calls = 0
        #: 产物目录（`from_paths` 回填；直接构造时为空串，管理面 A10 复算按空处理）
        self.steer_dir = ""

    # ------------------------------------------------------------ 装配入口
    @classmethod
    def from_paths(
        cls,
        profile: Any,
        *,
        pairs_path: str | Path,
        calib_path: str | Path,
        presets_doc: Mapping[str, Any] | str | Path,
        compat_path: str | Path | None = None,
        compat: Mapping[str, Any] | None = None,
        audit_path: str | Path | None = None,
        debug_mode: bool = False,
        coeffs: Any = None,
        mapping_ga: Any = None,
        axis_ref: str | None = None,
    ) -> "SteeringOrchestrator":
        """按产物路径装配（`__main__` 用）：pairs / calib / presets / compat。"""
        registry = load_pairs(_read_json(pairs_path))
        calib = calib_from_payload(profile, load_calib(calib_path))
        presets = load_presets(_load_presets_doc(presets_doc))
        if compat is None and compat_path is not None:
            compat = load_compat(compat_path)
        orchestrator = cls(
            profile,
            registry,
            calib,
            presets,
            compat,
            audit_path=audit_path,
            debug_mode=debug_mode,
            coeffs=coeffs,
            mapping_ga=mapping_ga,
            axis_ref=axis_ref,
        )
        #: 产物目录（A10 复算的 `calib_dir` 来源；直接构造的编排器为空串）
        orchestrator.steer_dir = str(Path(calib_path).resolve().parent)
        return orchestrator

    # ---------------------------------------------------------------- 编译
    def prepare(
        self,
        steer_payload: Any,
        *,
        request_id: int,
        agent_id: int = 1,
        rules_version: int = 0,
        coeffs: Any = None,
        debug: bool | None = None,
    ) -> SteerPlan:
        """`steer` 字段内容 → `SteerPlan`（parse 契约违约上抛，compile 失败降级恒等）。"""
        parsed = self.adapter.parse(steer_payload, nested=False, debug=debug)
        eff_request = int(parsed.request_id) or int(request_id)
        eff_agent = int(parsed.agent_id) if parsed.agent_id is not None else int(agent_id)
        eff_rules = (
            int(parsed.rules_version) if parsed.rules_version is not None else int(rules_version)
        )
        use_coeffs = self.coeffs if coeffs is None else coeffs
        try:
            result = self.adapter.apply(
                parsed,
                request_id=eff_request,
                agent_id=eff_agent,
                rules_version=eff_rules,
                coeffs=use_coeffs,
            )
        except ContractError as exc:
            # 请求可修正的编译期违约（当前只有 unit 超限）必须原样返回，不能静默降级：
            # 否则用户按"全层注入"配置会得到 200 + 零注入，且无从得知原因（实测 D1）。
            # 其余失败（τ 非法 / A1–A4 断言 / 服务端系数问题）仍按 A9 恒等继续，不阻塞对话。
            if exc.code in _RAISE_COMPILE_CODES:
                # `derived_g_zero` 在标准链路可能来自服务端 decider/gain 配置，
                # 不能一概当成客户端错误；只有 debug 覆盖（调用方自己给的系数）才上抛。
                if exc.code != "derived_g_zero" or parsed.coeff_overrides():
                    raise
            result = self.adapter.identity(
                parsed,
                reason=f"compile_failed:{exc.code}",
                request_id=eff_request,
                agent_id=eff_agent,
                rules_version=eff_rules,
            )
        return self._to_plan(result)

    def _to_plan(self, result: AdapterResult) -> SteerPlan:
        audit = dict(result.audit)
        audit[_ACK_KEY] = dict(result.ack)
        spec = result.spec
        epsilon = (
            float(spec.epsilon[0]),
            float(spec.epsilon[1]),
        )
        compiled = result.compiled
        if compiled is not None and result.applied:
            return SteerPlan(
                enabled=True,
                spec=compiled.spec,
                units=list(compiled.units),
                epsilon=epsilon,
                omega_tilde_layer=compiled.omega_tilde_layer,
                tau_layer=compiled.tau_layer,
                axis_ref=self.axis_ref,
                audit=audit,
                degraded=False,
            )
        return SteerPlan(
            enabled=False,
            spec=spec,
            units=[],
            epsilon=epsilon,
            omega_tilde_layer=None,
            tau_layer=None,
            axis_ref=self.axis_ref,
            audit=audit,
            degraded=bool(result.degraded),
            degraded_reason=(str(result.reason) if result.degraded and result.reason else ""),
        )

    # ---------------------------------------------------------------- 回显
    def annotate_ack(self, plan: SteerPlan) -> dict[str, Any]:
        """`usage.steer_ack` 的唯一出口（恒 6 字段，顺序固定）。"""
        applied = bool(plan.enabled and plan.units)
        return {
            "applied": applied,
            "units": len(plan.units),
            "layers": len({int(unit.layer) for unit in plan.units}),
            "kappa": float(plan.spec.kappa) if plan.spec is not None else 0.0,
            "dir_registry_sha256": self.dir_registry_sha256,
            "device_flag": applied,
        }

    def apply_backend_steer_ack(self, plan: SteerPlan, ack: Mapping[str, Any] | None) -> None:
        """把后端（`steers_in_chat` 路径）的降级回执并入 plan。

        非流式：`GenResult.steer_ack`；流式：由首个携带回执的 `TokenChunk` 传入。
        此前 Strata 的 `SteerUnsupported` 只进 ack/meta，plan 仍显示 applied=true，
        `degraded_reason` 也为空（GN-004 R1）。
        """
        if not isinstance(ack, Mapping) or not ack.get("degraded"):
            return
        if not plan.enabled:
            # 编译期已降级（如 coeffs_unavailable）：后端只是原样回传 plan.degraded，
            # 不能用空的后端 reason 覆盖更准确的原始原因（GN-004 B1）。
            return
        plan.enabled = False
        plan.units = []
        plan.degraded = True
        if plan.spec is not None:
            plan.spec.enabled = False
            plan.spec.n_units = 0
        reason = str(ack.get("reason") or ack.get("error") or "backend_steer_degraded")
        plan.degraded_reason = (
            reason if reason.startswith("steer_") else f"steer_unsupported:{reason}"
        )

    # ---------------------------------------------------------------- 审计
    def record_audit(
        self, plan: SteerPlan, gen_result: GenResult, timings: Timings
    ) -> dict[str, Any]:
        """组装并追加一行 `audit_logs.jsonl`，返回该行（`state_epoch` 已 +1）。"""
        breakdown = {
            "queue": round(float(timings.queued_ms), 3),
            "compile": round(float(timings.compile_ms), 3),
            "engine_first_token": round(float(timings.engine_first_token_ms), 3),
        }
        ttft_ms = round(sum(breakdown.values()), 3)
        check_ttft_breakdown(breakdown, ttft_ms, TTFT_BREAKDOWN_BASIS)

        self.state_epoch += 1
        audit = dict(plan.audit or {})
        meta = dict(getattr(gen_result, "audit", None) or {})
        ack = self.annotate_ack(plan)
        tau_gdn, tau_qsa = self._taus()

        row = build_audit_row(
            ts=round(time.time(), 3),
            request_id=_as_int(audit.get("request_id")),
            agent_id=_as_int(audit.get("agent_id")),
            preset_version=_as_int(audit.get("preset_version")),
            rules_version=_as_int(audit.get("rules_version")),
            dynamics_model_id=self._dynamics_model_id(),
            dynamics_adapter_version=self._compat_field("revision") or "",
            compat_sha256=self._compat_field("sha256"),
            chat_template_sha256=self._compat_field("chat_template_sha256"),
            dir_registry_sha256=self.dir_registry_sha256,
            mapping_GA_sha256=self._mapping_sha(),
            assistant_axis_sha256=self._compat_field("assistant_axis_sha256"),
            tau_gdn=tau_gdn,
            tau_qsa=tau_qsa,
            omega_tilde_layer_sha256=self._omega_sha(plan),
            tau_calib_meta_sha256=self._tau_calib_meta_sha(),
            projection_path=self._projection_path(),
            coeff_source=audit.get("coeff_source"),
            override_kappa=_as_float(audit.get("override_kappa")),
            steer_ack=ack,
            preset_patch_auto_authorize=_as_bool(audit.get("preset_patch_auto_authorize")),
            layer_group_requested=audit.get("layer_group_requested"),
            layer_group_resolved=audit.get("layer_group_resolved"),
            pair_declared_group=audit.get("pair_declared_group"),
            mu=_as_float((audit.get("raw") or {}).get("mu")),
            kappa=_as_float(audit.get("kappa")),
            alpha_norm_set=_floats(audit.get("alpha_norm_set")),
            g_raw_set=_floats(audit.get("g_raw_set")),
            inject_units=plan.units,
            clamp_side=_clamp_side(plan, meta),
            d_neg=_as_float(meta.get("d_neg")),
            d_pos=_as_float(meta.get("d_pos")),
            clamp_hit_neg=_as_int(meta.get("clamp_hit_neg")),
            clamp_hit_pos=_as_int(meta.get("clamp_hit_pos")),
            clamp_hit_both=_as_int(meta.get("clamp_hit_both")),
            clamp_hit_sat=_as_int(meta.get("clamp_hit_sat")),
            clamp_hit_pos_upper=_as_int(meta.get("clamp_hit_pos_upper")),
            epsilon_clamp_applied=_as_bool(meta.get("epsilon_clamp_applied")),
            epsilon_group=meta.get("epsilon_group"),
            epsilon_scale_factor=_as_float(meta.get("epsilon_scale_factor")),
            epsilon_scale_triggered_count=_as_int(meta.get("epsilon_scale_triggered_count")),
            audit_truncated=bool(meta.get("audit_truncated", False)),
            audit_overflow_tokens=int(meta.get("audit_overflow_tokens", 0) or 0),
            graph=str(meta.get("graph") or GRAPH_ENGINE),
            ttft_breakdown_ms=breakdown,
            ttft_breakdown_basis=TTFT_BREAKDOWN_BASIS,
            restore_calls=0,
            state_epoch=self.state_epoch,
            incremental_tokens=0,
            prefix_tokens_total=0,
            expert_hit_rate=_as_float(meta.get("expert_hit_rate")),
            prefetch_hit_rate=_as_float(meta.get("prefetch_hit_rate")),
            redundant_transfer_rate=_as_float(meta.get("redundant_transfer_rate")),
            window_spill_rate=_as_float(meta.get("window_spill_rate")),
            consistency_level=meta.get("consistency_level"),
            shadow_decode_kl=_as_float(meta.get("shadow_decode_kl")),
            output_token_ids_hash=meta.get("output_token_ids_hash"),
        )
        row["degraded"] = bool(plan.degraded or meta.get("degraded", False))
        # 原因只在降级时有值（如 coeffs_unavailable / compile_failed:tau_invalid /
        # steer_unsupported:...）；正常请求为 ""，便于审计直接筛选。
        row["degraded_reason"] = (
            str(getattr(plan, "degraded_reason", "") or "")
            if row["degraded"]
            else ""
        )
        self._append(row)
        return row

    def recent_audit(self, limit: int = 20) -> list[dict[str, Any]]:
        """最近 `limit` 行审计（文件尾读，坏行跳过，不抛错）。"""
        count = max(1, min(int(limit), RECENT_AUDIT_MAX))
        path = Path(self.audit_path)
        if not path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as fh:
            for line in deque(fh, maxlen=count):
                text = line.strip()
                if not text:
                    continue
                try:
                    item = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    rows.append(item)
        return rows

    # -------------------------------------------------------------- 内部装配
    def _build_adapter(self, mapping_ga: Any) -> SteerAdapter:
        compilers: dict[int, SteerCompiler] = {}
        for preset in self.presets.values():
            compilers[int(preset.version)] = SteerCompiler(
                self.profile, self.registry, self.calib, preset, self.compat
            )
        if not compilers:
            raise ContractError(
                "预设表为空，无法装配 SteerCompiler", status=500, code="presets_empty"
            )
        return SteerAdapter(
            self.profile,
            self.registry,
            self.calib,
            self.presets,
            compilers,
            debug_mode=self.debug_mode,
            mapping_ga=default_mapping_ga() if mapping_ga is None else mapping_ga,
        )

    def _default_axis_ref(self) -> str:
        for key in ("directions_gguf", "direction_table", "axis_ref"):
            value = self._compat_field(key)
            if value:
                return str(value)
        return ""

    # -------------------------------------------------------------- 审计派生
    def _append(self, row: Mapping[str, Any]) -> None:
        path = Path(self.audit_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = dump_audit_jsonl([row])
        with path.open("a", encoding="utf-8") as fh:
            fh.write(text)

    def _compat_field(self, key: str) -> Any:
        if isinstance(self.compat, Mapping):
            return self.compat.get(key)
        return getattr(self.compat, key, None) if self.compat is not None else None

    def _mapping_sha(self) -> str:
        value = self._compat_field("mapping_GA_sha256")
        return str(value) if value else str(self.mapping_ga_sha256)

    def _projection_path(self) -> str:
        value = self._compat_field("projection_path")
        return str(value) if value else "A"

    def _dynamics_model_id(self) -> str:
        value = self._compat_field("model_id") or getattr(self.profile, "model_id", "")
        return str(value or "")

    def _taus(self) -> tuple[float | None, float | None]:
        tau_gdn = tau_qsa = None
        try:
            tau_gdn = float(self.calib.tau_for(0))
            tau_qsa = float(self.calib.tau_for(1))
        except (AttributeError, TypeError, KeyError):
            payload = self.calib if isinstance(self.calib, Mapping) else {}
            tau_gdn = _as_float(payload.get("tau_gdn"))
            tau_qsa = _as_float(payload.get("tau_qsa"))
        return tau_gdn, tau_qsa

    def _tau_calib_meta_sha(self) -> str | None:
        value = self._compat_field("tau_calib_meta_sha256")
        if value:
            return str(value)
        raw = getattr(self.calib, "tau_calib_meta_sha256", None)
        return str(raw) if raw else None

    def _omega_sha(self, plan: SteerPlan) -> str | None:
        if plan.omega_tilde_layer:
            return compute_omega_tilde_layer_sha256(plan.omega_tilde_layer)
        value = self._compat_field("omega_tilde_layer_sha256")
        return str(value) if value else None


# --------------------------------------------------------------------------
# 产物装配工具
# --------------------------------------------------------------------------
def calib_from_payload(profile: Any, payload: Mapping[str, Any]) -> CalibData:
    """`calib.json` → `CalibData`（层组由 profile 权威覆写，不信产物里的 layer_group）。"""
    raw_layers = payload.get("layers")
    if not isinstance(raw_layers, Mapping):
        raise ContractError("calib 缺少 layers 映射")
    layers: dict[int, CalibLayer] = {}
    for key, item in raw_layers.items():
        layer = int(key)
        layers[layer] = CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=float(item["p_bar"]),
            h_norm=float(item["h_norm"]),
            sigma=float(item["sigma"]),
            read_gate_stats=item.get("read_gate_stats"),
            write_gate_stats=item.get("write_gate_stats"),
        )
    return CalibData(
        layers=layers,
        tau_gdn=float(payload.get("tau_gdn", 0.0)),
        tau_qsa=float(payload.get("tau_qsa", 0.0)),
        tau_calib_meta=dict(payload.get("tau_calib_meta") or {}),
        tau_calib_meta_sha256=str(payload.get("tau_calib_meta_sha256") or ""),
    )


# --------------------------------------------------------------------------
# 内部工具
# --------------------------------------------------------------------------
def _read_json(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContractError(f"文件不存在: {p}") from exc
    if not isinstance(payload, dict):
        raise ContractError(f"文件顶层必须是对象: {p}")
    return payload


def _load_presets_doc(presets_doc: Mapping[str, Any] | str | Path) -> Mapping[str, Any]:
    if isinstance(presets_doc, Mapping):
        return presets_doc
    path = Path(presets_doc)
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml  # 局部导入：仅配置装配路径需要

        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise ContractError(f"预设文件顶层必须是对象: {path}")
        return payload
    return _read_json(path)


def _clamp_side(plan: SteerPlan, meta: Mapping[str, Any]) -> str | None:
    if plan.units:
        sides = {unit.clamp_side for unit in plan.units}
        return sides.pop() if len(sides) == 1 else "both"
    value = meta.get("clamp_side")
    return str(value) if value else None


def _floats(raw: Any) -> list[float] | None:
    if isinstance(raw, Mapping):
        return [float(value) for _, value in sorted(raw.items(), key=lambda kv: str(kv[0]))]
    if isinstance(raw, (list, tuple)):
        return [float(value) for value in raw]
    return None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _as_bool(value: Any) -> bool | None:
    return bool(value) if isinstance(value, bool) else None


__all__ = [
    "DEFAULT_AUDIT_PATH",
    "GRAPH_ENGINE",
    "RECENT_AUDIT_MAX",
    "SteeringOrchestrator",
    "TTFT_BREAKDOWN_BASIS",
    "calib_from_payload",
]
