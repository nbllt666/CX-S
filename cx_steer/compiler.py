"""SteerCompiler（§5.5 Step 0–6）：CPU 侧每轮编译出 flat `InjectUnit[]`。

写死口径：
- Step 0 层组权威解析只看 `profile.layer_types`（`profile.group_of`）；
  pairs.json 的 `layer_group` 与请求体 `layer_group` 只进审计。
- Step 1/2 κ 只施加一次：`g_a = 1 + κ(g_raw−1)`、`α_a = κ·α_norm·h_norm`。
- Step 3 按 pair `mode` 展开单元：bipolar → 1 个单轴单元；independent → A + derived B。
  derived B 的 `g_raw` 是 NaN 哨兵（不参与 A1/A2）。
- Step 4/5 `write_weight[n_streams]`（Σ=1、≥0）、层级 `omega_tilde_layer`、`tau_layer`。
- Step 6 A1–A4（float64，容差 1e-5），失败抛 `ContractError(code="assertion_failed")`。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

import numpy as np

from .errors import ContractError
from .ids import MAX_DIRS, IdRegistry
from .scalar import clamp_bounds_from_inv_sigma, inv_sigma_from_sigma
from .types import (
    GROUP_NAME,
    CalibData,
    CalibLayer,
    CompiledSteer,
    InjectUnit,
    ModelProfile,
    PairMode,
    Preset,
    SteeringSpec,
    UnitRole,
)

#: graph-safe 期定死的 unit 上界（§5.4.0）
MAX_UNITS = 64

#: A1–A4 / Σω̃ / τ 的浮点容差
ASSERT_TOL = 1e-5

_SOURCES = ("decider", "debug_override")


@dataclass(frozen=True)
class DirCoeff:
    """decider（或 debug 覆盖通道）下发的单方向原始系数（不含 κ）。"""

    alpha_norm: float
    g_raw: float


@dataclass(frozen=True)
class LayerDirs:
    """一层要挂的方向集；`layer_group` 仅审计（Step 0 由 profile 覆写）。"""

    layer: int
    dirs: tuple[str, ...] = ()
    layer_group: str | None = None


@dataclass
class CompileRequest:
    """编译输入（§10.2 P2 的简化形态；系数全部服务端生成）。"""

    layers: list[LayerDirs]
    coeffs: dict[str, DirCoeff]
    kappa: float
    source: str = "decider"
    mu: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.layers = [_coerce_layer(x) for x in self.layers]
        self.coeffs = {
            str(k): (v if isinstance(v, DirCoeff) else _coerce_coeff(k, v))
            for k, v in self.coeffs.items()
        }


class SteerCompiler:
    """Step 0–6。`profile` 是唯一架构真相源；`compat` 只需带 `projection_path`。"""

    def __init__(
        self,
        profile: ModelProfile,
        registry: IdRegistry,
        calib: CalibData,
        preset: Preset,
        compat: Any = None,
        *,
        max_units: int = MAX_UNITS,
    ) -> None:
        self.profile = profile
        self.registry = registry
        self.calib = calib
        self.preset = preset
        self.compat = compat
        self.max_units = int(max_units)
        self.projection_path = _projection_path(compat)
        if int(registry.max_dirs) > MAX_DIRS:
            raise ContractError(
                f"registry.max_dirs={registry.max_dirs} 超过协议上界 MAX_DIRS={MAX_DIRS}"
                f"（dir_slot 必须落在 [0,{MAX_DIRS})）",
                status=422,
                code="dir_slot_out_of_range",
            )

    # ------------------------------------------------------------------ 入口
    def compile(
        self,
        req: CompileRequest,
        *,
        request_id: int,
        agent_id: int,
        rules_version: int,
        axis_table: list[list[float]] | None = None,
    ) -> CompiledSteer:
        kappa = float(req.kappa)
        if not math.isfinite(kappa) or not 0.0 <= kappa <= 1.0:
            raise ContractError(f"kappa 必须是 [0,1] 内的有限值，实际 {req.kappa!r}")
        source = str(req.source)
        if source not in _SOURCES:
            raise ContractError(f"source 必须是 {list(_SOURCES)}，实际 {source!r}")

        ordered_layers, per_layer_dirs, requested_group = self._collect_layers(req)
        dir_layer: dict[str, int] = {
            dir_id: layer for layer, dirs in per_layer_dirs.items() for dir_id in dirs
        }

        bit1 = 0 if self.projection_path == "A" else 0b10
        units: list[InjectUnit] = []
        h_norm_by_layer: dict[int, float] = {}
        fallback_layers: list[int] = []
        alpha_norm_set: dict[str, float] = {}
        g_raw_set: dict[str, float] = {}
        g_a_branch: dict[str, str | None] = {}
        pair_declared_group: dict[str, str] = {}

        for layer in ordered_layers:
            cal = self._calib_layer(layer)
            group = int(self.profile.group_of(layer))
            h_norm = float(cal.h_norm)
            h_norm_by_layer[layer] = h_norm
            p_bar = _f32(cal.p_bar)
            inv_sigma = _f32(inv_sigma_from_sigma(cal.sigma))
            # Step 6 边界与 compose_step / 回放器同式（A19 逐 bit 一致，禁 float64 先算 3σ）
            lo_fin, hi_fin = clamp_bounds_from_inv_sigma(p_bar, inv_sigma)
            weights, fell_back = self._write_weight(layer, cal)
            if fell_back:
                fallback_layers.append(layer)

            planned: set[str] = set()

            def build_primary(
                dir_id: str,
                *,
                pair_mode: int,
                one_sided: bool,
                _layer: int = layer,
                _group: int = group,
                _p_bar: float = p_bar,
                _inv_sigma: float = inv_sigma,
                _lo_fin: float = lo_fin,
                _hi_fin: float = hi_fin,
                _weights: tuple[float, ...] = weights,
                _h_norm: float = h_norm,
            ) -> InjectUnit:
                coeff = self._coeff(req, dir_id, source)
                g_a = _f32(1.0 + kappa * (float(coeff.g_raw) - 1.0))
                alpha_a = _f32(kappa * float(coeff.alpha_norm) * _h_norm)
                clamp_lo, clamp_hi, bit0 = _lo_fin, _hi_fin, 0
                if one_sided and g_a > 1.0:
                    clamp_lo, clamp_hi, bit0 = _lo_fin, math.inf, 1
                elif one_sided and g_a < 1.0:
                    clamp_lo, clamp_hi, bit0 = -math.inf, _hi_fin, 1

                alpha_norm_set[dir_id] = float(coeff.alpha_norm)
                g_raw_set[dir_id] = float(coeff.g_raw)
                g_a_branch[dir_id] = _branch(float(coeff.g_raw), kappa)
                decl = self.registry.pair_of(dir_id)
                if decl is not None:
                    pair_declared_group[decl.pair_id] = decl.layer_group
                return InjectUnit(
                    layer=_layer,
                    dir_slot=int(self.registry.slot(dir_id)),
                    layer_group=_group,
                    alpha_abs=alpha_a,
                    g=g_a,
                    g_raw=float(coeff.g_raw),
                    p_bar=_p_bar,
                    inv_sigma=_inv_sigma,
                    clamp_lo=clamp_lo,
                    clamp_hi=clamp_hi,
                    write_weight=_weights,
                    unit_role=int(UnitRole.PRIMARY),
                    flags=bit0 | bit1,
                    pair_mode=int(pair_mode),
                    opp_unit_index=-1,
                    dir_id=dir_id,
                )

            for dir_id in per_layer_dirs[layer]:
                if dir_id in planned:
                    continue
                decl = self.registry.pair_of(dir_id)
                if decl is None:
                    # 无配对声明：单单元 primary，双侧有限（bit0=0）
                    units.append(
                        build_primary(dir_id, pair_mode=int(PairMode.INDEPENDENT), one_sided=False)
                    )
                    planned.add(dir_id)
                    continue

                other = decl.b if dir_id == decl.a else decl.a
                if decl.mode is PairMode.BIPOLAR:
                    # 【拍板 A】bipolar 只保留单轴：两侧同时请求即违约
                    if other in dir_layer:
                        raise ContractError(
                            f"bipolar 对 {decl.pair_id!r} 同时请求两侧 "
                            f"{decl.a!r}/{decl.b!r}（单轴单侧）",
                            status=422,
                            code="bipolar_both_sides",
                        )
                    units.append(
                        build_primary(dir_id, pair_mode=int(PairMode.BIPOLAR), one_sided=True)
                    )
                    planned.add(dir_id)
                    continue

                # independent：A(role=0) + derived B(role=1)
                if other in dir_layer and dir_layer[other] != layer:
                    raise ContractError(
                        f"independent 对 {decl.pair_id!r} 的两侧必须同层："
                        f"{dir_id}@{layer} vs {other}@{dir_layer[other]}",
                        status=422,
                        code="independent_layer_mismatch",
                    )
                a_unit = build_primary(
                    dir_id, pair_mode=int(PairMode.INDEPENDENT), one_sided=False
                )
                b_unit = self._build_derived(a_unit, other, bit1=bit1, weights=weights)
                idx_a = len(units)
                units.append(a_unit)
                idx_b = len(units)
                units.append(b_unit)
                a_unit.opp_unit_index = idx_b
                b_unit.opp_unit_index = idx_a
                planned.add(dir_id)
                planned.add(other)

        if len(units) > self.max_units:
            raise ContractError(
                f"unit 数 {len(units)} 超过 max_units={self.max_units}"
                f"（每个方向在 independent 对里会额外编译一个反向 unit）；"
                f"请减少每层方向数或层数（当前请求 {len(units)} > {self.max_units}）",
                status=422,
                code="units_exceeded",
            )

        self._assert_units(units, req, kappa, h_norm_by_layer)
        omega_tilde_layer = self._omega_tilde_layer(units)
        tau_layer = self._tau_layer()

        spec = SteeringSpec(
            request_id=int(request_id),
            agent_id=int(agent_id),
            preset_version=int(self.preset.version),
            rules_version=int(rules_version),
            n_units=len(units),
            enabled=True,
            epsilon=[float(self.preset.epsilon_gdn), float(self.preset.epsilon_qsa)],
            kappa=kappa,
        )
        audit = self._audit(
            req=req,
            source=source,
            kappa=kappa,
            units=units,
            requested_group=requested_group,
            alpha_norm_set=alpha_norm_set,
            g_raw_set=g_raw_set,
            g_a_branch=g_a_branch,
            pair_declared_group=pair_declared_group,
            fallback_layers=fallback_layers,
        )
        return CompiledSteer(
            spec=spec,
            units=units,
            omega_tilde_layer=omega_tilde_layer,
            tau_layer=tau_layer,
            assistant_axis=axis_table,
            audit=audit,
        )

    # -------------------------------------------------------------- Step 0
    def _collect_layers(
        self, req: CompileRequest
    ) -> tuple[list[int], dict[int, list[str]], dict[int, str | None]]:
        per_layer_dirs: dict[int, list[str]] = {}
        requested_group: dict[int, str | None] = {}
        for entry in req.layers:
            layer = int(entry.layer)
            if layer not in self.profile.injectable_layers:
                raise ContractError(
                    f"layer {layer} 不可注入（允许 1..{self.profile.num_layers - 1}）"
                )
            dirs = per_layer_dirs.setdefault(layer, [])
            requested_group.setdefault(layer, entry.layer_group)
            if entry.layer_group is not None and requested_group[layer] is None:
                requested_group[layer] = entry.layer_group
            for raw_id in entry.dirs:
                dir_id = str(raw_id)
                if dir_id in dirs:
                    raise ContractError(f"layer {layer} 重复请求方向 {dir_id!r}")
                if dir_id not in self.registry.slots:
                    raise ContractError(f"未知方向 id: {dir_id!r}")
                dirs.append(dir_id)
        ordered = sorted(per_layer_dirs)
        return ordered, per_layer_dirs, {layer: requested_group[layer] for layer in ordered}

    def _calib_layer(self, layer: int) -> CalibLayer:
        cal = self.calib.layers.get(layer)
        if cal is None:
            raise ContractError(f"calib 缺少 layer {layer} 的标定量（p̄/h_norm/σ）")
        return cal

    def _coeff(self, req: CompileRequest, dir_id: str, source: str) -> DirCoeff:
        coeff = req.coeffs.get(dir_id)
        if coeff is None:
            raise ContractError(f"缺少方向 {dir_id!r} 的系数 alpha_norm/g_raw")
        if source == "decider":
            # 线上链路只接受有限系数；debug 覆盖通道按原值注入，交给 Step 6 断言拦截
            if not (math.isfinite(coeff.alpha_norm) and math.isfinite(coeff.g_raw)):
                raise ContractError(
                    f"方向 {dir_id!r} 系数非有限（alpha_norm={coeff.alpha_norm!r}, "
                    f"g_raw={coeff.g_raw!r}）"
                )
        return coeff

    # --------------------------------------------------------- Step 3 derived
    def _build_derived(
        self,
        a_unit: InjectUnit,
        dir_id: str,
        *,
        bit1: int,
        weights: tuple[float, ...],
    ) -> InjectUnit:
        g_a = a_unit.g
        if g_a == 0.0:
            raise ContractError(
                f"independent 对的方向 {dir_id!r} 推导 g_b=1/g_a 时 g_a=0",
                status=422,
                code="derived_g_zero",
            )
        return InjectUnit(
            layer=a_unit.layer,
            dir_slot=int(self.registry.slot(dir_id)),
            layer_group=a_unit.layer_group,
            alpha_abs=_f32(-float(self.preset.k_add) * a_unit.alpha_abs),
            g=_f32(1.0 / g_a),
            g_raw=float("nan"),
            p_bar=a_unit.p_bar,
            inv_sigma=a_unit.inv_sigma,
            clamp_lo=a_unit.clamp_lo,
            clamp_hi=a_unit.clamp_hi,
            write_weight=weights,
            unit_role=int(UnitRole.DERIVED_OPPOSITE),
            flags=bit1,          # derived 恒双侧有限 → bit0=0
            pair_mode=int(PairMode.INDEPENDENT),
            opp_unit_index=-1,
            dir_id=dir_id,
        )

    # ------------------------------------------------------------ Step 4/5
    def _write_weight(self, layer: int, cal: CalibLayer) -> tuple[tuple[float, ...], bool]:
        streams = int(self.profile.n_streams)
        uniform = tuple(_f32(1.0 / streams) for _ in range(streams))
        if self.projection_path == "B_uniform":
            # CPU 直接把 write_weight 填成 {1/S}，kernel 不做 fallback（配置口径，非降级）
            return uniform, False

        values = _gate_values(cal.write_gate_stats, streams)
        if values is None:
            return uniform, True

        total = float(sum(values))
        if not math.isfinite(total) or total == 0.0:
            raise ContractError(f"layer {layer}: write_gate_stats 归一化分母非法（{total!r}）")
        weight = tuple(_f32(v / total) for v in values)
        _check_weight(weight, f"layer {layer}")
        return weight, False

    def _omega_tilde_layer(self, units: list[InjectUnit]) -> list[list[float]]:
        streams = int(self.profile.n_streams)
        uniform = [_f32(1.0 / streams) for _ in range(streams)]
        table: list[list[float]] = []
        for layer in range(self.profile.num_layers):
            layer_units = [u for u in units if u.layer == layer]
            if layer_units:
                count = len(layer_units)
                row = [
                    _f32(sum(float(u.write_weight[s]) for u in layer_units) / count)
                    for s in range(streams)
                ]
            else:
                row = list(uniform)      # U_l = 0 → uniform 哨兵，不写 0/0
            _check_weight(row, f"omega_tilde_layer[{layer}]")
            table.append(row)
        return table

    def _tau_layer(self) -> list[float]:
        table: list[float] = []
        for layer in range(self.profile.num_layers):
            tau = float(self.calib.tau_for(int(self.profile.group_of(layer))))
            if not math.isfinite(tau) or tau < 0.0:
                raise _assert_error(
                    f"tau_layer[{layer}]={tau!r} 必须 ≥0 且有限"
                )
            table.append(tau)
        return table

    # -------------------------------------------------------------- Step 6
    def _assert_units(
        self,
        units: Iterable[InjectUnit],
        req: CompileRequest,
        kappa: float,
        h_norm_by_layer: Mapping[int, float],
    ) -> None:
        unit_list = list(units)
        for unit in unit_list:
            if int(unit.unit_role) == int(UnitRole.DERIVED_OPPOSITE):
                # derived 豁免 A1/A2，但 g_raw 必须是 NaN 哨兵
                if not math.isnan(unit.g_raw):
                    raise _assert_error(
                        f"layer {unit.layer} derived 单元 g_raw 必须为 NaN，实际 {unit.g_raw!r}"
                    )
                continue
            coeff = req.coeffs[unit.dir_id]
            _assert_close(
                abs(float(unit.g) - 1.0),
                kappa * abs(float(coeff.g_raw) - 1.0),
                f"A1 layer {unit.layer} dir {unit.dir_id}",
            )
            _assert_close(
                abs(float(unit.alpha_abs)),
                kappa * abs(float(coeff.alpha_norm)) * h_norm_by_layer[unit.layer],
                f"A2 layer {unit.layer} dir {unit.dir_id}",
            )

        k_add = float(self.preset.k_add)
        for unit in unit_list:
            if int(unit.unit_role) != int(UnitRole.PRIMARY):
                continue
            if int(unit.pair_mode) != int(PairMode.INDEPENDENT) or unit.opp_unit_index < 0:
                continue
            other = unit_list[unit.opp_unit_index]
            _assert_close(
                float(unit.g) * float(other.g),
                1.0,
                f"A3 layer {unit.layer} pair {unit.dir_id}",
            )
            _assert_close(
                float(other.alpha_abs),
                -k_add * float(unit.alpha_abs),
                f"A4 layer {unit.layer} pair {unit.dir_id}",
            )

    # ---------------------------------------------------------------- 审计
    def _audit(
        self,
        *,
        req: CompileRequest,
        source: str,
        kappa: float,
        units: list[InjectUnit],
        requested_group: Mapping[int, str | None],
        alpha_norm_set: Mapping[str, float],
        g_raw_set: Mapping[str, float],
        g_a_branch: Mapping[str, str | None],
        pair_declared_group: Mapping[str, str],
        fallback_layers: list[int],
    ) -> dict[str, Any]:
        raw: dict[str, Any] = {"kappa": kappa}
        if req.mu is not None:
            raw["mu"] = float(req.mu)
        raw.update(req.raw)

        audit: dict[str, Any] = {
            "coeff_source": source,
            "raw": raw,
            "alpha_norm_set": dict(alpha_norm_set),
            "g_raw_set": dict(g_raw_set),
            "g_a_branch": dict(g_a_branch),
            "layer_group_requested": {
                str(layer): requested_group[layer] for layer in requested_group
            },
            "layer_group_resolved": {
                str(layer): GROUP_NAME[int(self.profile.group_of(layer))]
                for layer in requested_group
            },
            "pair_declared_group": dict(pair_declared_group),
            "units": [u.to_audit() for u in units],
        }
        if fallback_layers:
            audit["write_weight_fallback"] = {
                "mode": "uniform",
                "layers": sorted(fallback_layers),
            }
        return audit


# ---------------------------------------------------------------- helpers
def _coerce_layer(value: Any) -> LayerDirs:
    if isinstance(value, LayerDirs):
        return value
    if isinstance(value, Mapping):
        dirs = value.get("dirs") or ()
        return LayerDirs(
            layer=int(value["layer"]),
            dirs=tuple(_dir_id(x) for x in dirs),
            layer_group=value.get("layer_group"),
        )
    return LayerDirs(
        layer=int(getattr(value, "layer")),
        dirs=tuple(_dir_id(x) for x in getattr(value, "dirs", ())),
        layer_group=getattr(value, "layer_group", None),
    )


def _dir_id(value: Any) -> str:
    if isinstance(value, Mapping):
        if "id" not in value:
            raise ContractError(f"dirs 元素缺少 id: {value!r}")
        return str(value["id"])
    return str(value)


def _coerce_coeff(dir_id: str, value: Any) -> DirCoeff:
    if isinstance(value, Mapping):
        if "alpha_norm" not in value or "g_raw" not in value:
            raise ContractError(f"方向 {dir_id!r} 的系数缺少 alpha_norm/g_raw: {value!r}")
        return DirCoeff(alpha_norm=float(value["alpha_norm"]), g_raw=float(value["g_raw"]))
    return DirCoeff(
        alpha_norm=float(getattr(value, "alpha_norm")), g_raw=float(getattr(value, "g_raw"))
    )


def _projection_path(compat: Any) -> str:
    if compat is None:
        return "A"
    if isinstance(compat, Mapping):
        path = compat.get("projection_path", "A")
    else:
        path = getattr(compat, "projection_path", "A")
    return str(path) if path else "A"


def _gate_values(stats: Any, streams: int) -> list[float] | None:
    """从 write_gate_stats 取逐流写 gate（"w0..wS-1" 或 "write_weight" 列表）。"""
    if not stats:
        return None
    if "write_weight" in stats:
        raw = stats["write_weight"]
        if not isinstance(raw, (list, tuple)):
            return None
        values = [float(v) for v in raw]
    else:
        values = []
        for i in range(streams):
            key = f"w{i}"
            if key not in stats:
                return None
            values.append(float(stats[key]))
    return values if len(values) == streams else None


def _check_weight(weight: Iterable[float], where: str) -> None:
    values = list(weight)
    if not values:
        raise ContractError(f"{where}: write_weight 为空")
    if any((not math.isfinite(v)) or v < 0.0 for v in values):
        raise ContractError(f"{where}: write_weight 必须非负有限，实际 {values}")
    total = float(sum(values))
    if abs(total - 1.0) > ASSERT_TOL:
        raise ContractError(f"{where}: Σ write_weight={total!r} ≠ 1（容差 {ASSERT_TOL}）")


def _branch(g_raw: float, kappa: float) -> str | None:
    if kappa == 0.0:
        return "identity"
    if g_raw == 1.0:
        return "one"
    return None


def _assert_error(message: str) -> ContractError:
    return ContractError(message, status=422, code="assertion_failed")


def _assert_close(lhs: float, rhs: float, what: str) -> None:
    if not (math.isfinite(lhs) and math.isfinite(rhs)) or abs(lhs - rhs) > ASSERT_TOL:
        raise _assert_error(f"{what} 失败：{lhs!r} != {rhs!r}（容差 {ASSERT_TOL}）")


def _f32(x: float) -> float:
    """binary32 语义取值（kernel 只读 float32）。"""
    return float(np.float32(x))
