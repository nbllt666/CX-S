"""probe 契约：`probe_set` / `probe_activations` 的 schema、分组与入口 fail-fast 校验。

对应 §9.1 产物目录 / §9.6 离线标量回放器输入 / §12 A9b：

- `probe_set.json`：单 unit 单层、两轮（`control` / `damped`）、同 `alpha_abs` 同 `κ>0`；
  顶层也接受 `{"units": [...]}` 多单元列表（每个 unit 独立回放，`unit_key` 全局唯一）。
- `probe_activations.jsonl`：P1 标定期 `probe_dump` 跑【一次】forward 冻结的逐 token 标量
  快照 `(unit_key, token_idx, p_dev, p_bar, inv_sigma)`；两轮【共用】同一份（两轮 `p_dev`
  逐 token 一致由构造保证）；**不含 `clamp_lo/hi`**——边界是 `g_a` 的函数，由回放器按本轮
  `g_a` 重算（§5.5.1）。

入口校验口径（不满足直接 `FailFast`，不静默构造）：

- `unit_role` 必须为 0（选 derived B 单元直接 fail-fast：`g_b=1/g_a`、`g_raw=NaN`）；
- `κ > a9b_kappa_min`（严格，排除 `κ=0.2` 等号单点）；`negative_gain=true` 时下界改 0、
  仍要求 `κ>0`，且 `g_raw` 下界仍按 `1−1/κ`；
- 扫描轮 `g_a = 1+κ(g_raw−1) ∈ (0, g_scan_max]`（`control` 轮 `g_a=1` 是点质量基线、
  不进扫描集），即 `1−1/κ < g_raw ≤ 1−(1−g_scan_max)/κ`，区间必须非空；
- 两轮 `g_raw` 必须不同、`control` 轮 `g_raw==1`、去重后的实际 `g_a` 点数 ≥2。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import numpy as np

from .errors import FailFast
from .scalar import clamp_bounds_from_inv_sigma
from .types import ModelProfile

F32 = np.float32
ONE = F32(1.0)
THREE = F32(3.0)

CONTROL_TAG = "control"
DAMPED_TAG = "damped"
ROUND_TAGS: tuple[str, str] = (CONTROL_TAG, DAMPED_TAG)

# `g_a ≤ g_scan_max` 的比较容差：`1+κ(g_raw−1)` 在二进制浮点下可能比上界高 1 ULP。
# 该容差只吃舍入误差，不放宽「实际 g_a ∈ (0, g_scan_max]」的口径。
_GA_UPPER_TOL = 1e-6


# --------------------------------------------------------------------------
# 标量口径（g_a / σ / clamp 边界）
# --------------------------------------------------------------------------
def gain_from_raw(g_raw: float, kappa: float) -> float:
    """`g_a = 1 + κ(g_raw − 1)`（binary32 语义：每步独立 round，禁 FMA 收缩）。"""
    gm1 = F32(F32(g_raw) - ONE)
    prod = F32(F32(kappa) * gm1)
    return float(F32(ONE + prod))


def sigma_from_inv_sigma(inv_sigma: float) -> float:
    """`σ = 1/inv_sigma`（binary32 值；probe_activations 只给 inv_sigma）。"""
    iv = F32(inv_sigma)
    if not np.isfinite(iv) or iv <= F32(0.0):
        raise FailFast(f"inv_sigma={inv_sigma!r} 必须为正有限值")
    return float(F32(ONE / iv))


def clamp_plan_for_inv_sigma(
    g_a: float, p_bar: float, inv_sigma: float
) -> tuple[float, float]:
    """§5.5 Step 3：按本轮 `g_a` 重算 clamp 边界（**inv_sigma 权威**）。

    与 `SteerCompiler` 下发值、`compose_step()` 内部 `lo_safe/hi_safe` 同一份
    `clamp_bounds_from_inv_sigma()` 算法，保证 A19 三处逐 bit 一致。

    - `g_a > 1` → `neg_finite`：`(p̄−3σ, +INF)`；
    - `g_a < 1` → `pos_finite`：`(−INF, p̄+3σ)`；
    - `g_a == 1` → `both`：双侧有限 `(p̄−3σ, p̄+3σ)`。
    """
    lo, hi = clamp_bounds_from_inv_sigma(p_bar, inv_sigma)
    ga = F32(g_a)
    if ga > ONE:
        return lo, math.inf
    if ga < ONE:
        return -math.inf, hi
    return lo, hi


def clamp_plan_for_g(g_a: float, p_bar: float, sigma: float) -> tuple[float, float]:
    """兼容入口：`sigma → inv_sigma` 后走权威口径（回放器优先用 inv_sigma 版本）。"""
    s = F32(sigma)
    if not np.isfinite(s) or s <= F32(0.0):
        raise FailFast(f"sigma={sigma!r} 必须为正有限值")
    return clamp_plan_for_inv_sigma(g_a, p_bar, float(F32(ONE / s)))


# --------------------------------------------------------------------------
# probe_set
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class ProbeRound:
    """一轮的 `g_raw`（`g_a` 由 `1+κ(g_raw−1)` 现算，不落盘重复值）。"""

    g_tag: str
    g_raw: float


@dataclass(frozen=True)
class ProbeSet:
    """单 unit 单层 probe 集（`unit_key = (layer, dir_slot, unit_role)` 唯一）。"""

    unit_key: str
    layer: int
    dir_slot: int
    unit_role: int
    alpha_abs: float
    kappa: float
    p_bar: float
    inv_sigma: float
    rounds: dict[str, ProbeRound]
    negative_gain: bool = False
    source_path: str = ""

    @property
    def sigma(self) -> float:
        return sigma_from_inv_sigma(self.inv_sigma)

    def gain(self, g_tag: str) -> float:
        """该轮实际 `g_a`（= 回放落盘的 `g`）。"""
        return gain_from_raw(self.rounds[g_tag].g_raw, self.kappa)

    def g_raw_of(self, g_tag: str) -> float:
        return self.rounds[g_tag].g_raw

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit_key": self.unit_key,
            "layer": self.layer,
            "dir_slot": self.dir_slot,
            "unit_role": self.unit_role,
            "alpha_abs": self.alpha_abs,
            "kappa": self.kappa,
            "p_bar": self.p_bar,
            "inv_sigma": self.inv_sigma,
            "rounds": {t: {"g_raw": r.g_raw} for t, r in self.rounds.items()},
            "negative_gain": self.negative_gain,
        }


def _need(rec: Mapping[str, Any], key: str, where: str) -> Any:
    if key not in rec:
        raise FailFast(f"{where}: 缺少字段 {key!r}")
    return rec[key]


def _need_int(rec: Mapping[str, Any], key: str, where: str) -> int:
    v = _need(rec, key, where)
    if isinstance(v, bool) or not isinstance(v, int):
        raise FailFast(f"{where}: 字段 {key!r} 必须是整数，实际 {v!r}")
    return int(v)


def _need_float(rec: Mapping[str, Any], key: str, where: str) -> float:
    v = _need(rec, key, where)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise FailFast(f"{where}: 字段 {key!r} 必须是数值，实际 {v!r}")
    return float(v)


def _need_str(rec: Mapping[str, Any], key: str, where: str) -> str:
    v = _need(rec, key, where)
    if not isinstance(v, str) or not v:
        raise FailFast(f"{where}: 字段 {key!r} 必须是非空字符串，实际 {v!r}")
    return v


def _parse_rounds(raw: Any, where: str) -> dict[str, ProbeRound]:
    if not isinstance(raw, Mapping):
        raise FailFast(f"{where}: rounds 必须是 object")
    rounds: dict[str, ProbeRound] = {}
    for g_tag, item in raw.items():
        if not isinstance(g_tag, str) or not g_tag:
            raise FailFast(f"{where}: rounds 的键必须是非空字符串")
        if not isinstance(item, Mapping):
            raise FailFast(f"{where}: rounds.{g_tag} 必须是 object")
        g_raw = _need_float(item, "g_raw", f"{where}.rounds.{g_tag}")
        rounds[g_tag] = ProbeRound(g_tag=g_tag, g_raw=g_raw)
    return rounds


def _parse_probe_unit(raw: Any, *, where: str, source: str) -> ProbeSet:
    if not isinstance(raw, Mapping):
        raise FailFast(f"{where}: 必须是 object")
    return ProbeSet(
        unit_key=_need_str(raw, "unit_key", where),
        layer=_need_int(raw, "layer", where),
        dir_slot=_need_int(raw, "dir_slot", where),
        unit_role=_need_int(raw, "unit_role", where),
        alpha_abs=_need_float(raw, "alpha_abs", where),
        kappa=_need_float(raw, "kappa", where),
        p_bar=_need_float(raw, "p_bar", where),
        inv_sigma=_need_float(raw, "inv_sigma", where),
        rounds=_parse_rounds(_need(raw, "rounds", where), where),
        negative_gain=bool(raw.get("negative_gain", False)),
        source_path=source,
    )


def load_probe_set(path: str | Path) -> list[ProbeSet]:
    """读 `probe_set.json`，返回 unit 列表（单 unit 文档返回长度 1 的列表）。

    顶层 `{"units": [...]}` 支持多单元；每个 unit 独立回放，`unit_key` 必须全局唯一。
    """
    p = Path(path)
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except OSError as exc:
        raise FailFast(f"probe_set 读取失败: {p}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise FailFast(f"probe_set 非法 JSON: {p}: {exc}") from exc
    if not isinstance(doc, Mapping):
        raise FailFast(f"probe_set 顶层必须是 object: {p}")

    raw_units = doc["units"] if "units" in doc else [doc]
    if not isinstance(raw_units, list) or not raw_units:
        raise FailFast(f"probe_set.units 必须是非空数组: {p}")

    units: list[ProbeSet] = []
    for idx, raw in enumerate(raw_units):
        units.append(_parse_probe_unit(raw, where=f"probe_set[{p}].units[{idx}]", source=str(p)))

    seen: set[str] = set()
    for u in units:
        if u.unit_key in seen:
            raise FailFast(f"probe_set[{p}]: unit_key {u.unit_key!r} 重复（unit_key 必须唯一）")
        seen.add(u.unit_key)
    return units


def validate_probe_set(
    ps: ProbeSet,
    *,
    a9b_kappa_min: float = 0.2,
    g_scan_max: float = 0.8,
    profile: ModelProfile | None = None,
) -> None:
    """A9b 回放入口校验：任一不满足直接 `FailFast`（不静默构造）。"""
    where = f"probe_set[{ps.unit_key}]"

    if int(ps.unit_role) != 0:
        raise FailFast(
            f"{where}: unit_role={ps.unit_role} 非法——probe_set 只接受 unit_role=0 的 primary 单元"
            "（derived B 单元 g_b=1/g_a、g_raw=NaN，选 derived 直接 fail-fast）"
        )

    if profile is not None:
        injectable = set(profile.injectable_layers)
        if ps.layer not in injectable:
            lo, hi = profile.injectable_layers.start, profile.injectable_layers.stop - 1
            raise FailFast(f"{where}: layer={ps.layer} 不在 {profile.key} 的可注入层 [{lo},{hi}]")
    elif ps.layer < 1:
        raise FailFast(f"{where}: layer={ps.layer} 非法——layer 0 无方向、不可注入")

    for name, val in (("alpha_abs", ps.alpha_abs), ("p_bar", ps.p_bar)):
        if not math.isfinite(val):
            raise FailFast(f"{where}: {name}={val!r} 必须有限")
    if not math.isfinite(ps.inv_sigma) or ps.inv_sigma <= 0.0:
        raise FailFast(f"{where}: inv_sigma={ps.inv_sigma!r} 必须为正有限值")

    # ---- κ 下界（严格） --------------------------------------------------
    if not math.isfinite(ps.kappa) or ps.kappa <= 0.0:
        raise FailFast(f"{where}: kappa={ps.kappa!r} 必须为正有限值")
    lower = 0.0 if ps.negative_gain else float(a9b_kappa_min)
    if not ps.kappa > lower:
        hint = (
            "（negative_gain=true：下界为 0、仍要求 κ>0）"
            if ps.negative_gain
            else "（严格大于，排除 κ=a9b_kappa_min 等号单点）"
        )
        raise FailFast(f"{where}: kappa={ps.kappa!r} 必须 > {lower!r} 严格{hint}")

    if not math.isfinite(g_scan_max) or not 0.0 < g_scan_max < 1.0:
        raise FailFast(f"a9b_g_scan_max={g_scan_max!r} 非法：必须在 (0,1) 内")

    # ---- 两轮定义 --------------------------------------------------------
    for required in ROUND_TAGS:
        if required not in ps.rounds:
            raise FailFast(f"{where}: rounds 缺少 {required!r} 轮（必须定义 control/damped 两轮）")
    control = ps.rounds[CONTROL_TAG]
    damped = ps.rounds[DAMPED_TAG]
    if F32(control.g_raw) != ONE:
        raise FailFast(
            f"{where}: control 轮 g_raw 必须 == 1（→ g_a=1、clamp_side=both 的点质量基线），"
            f"实际 {control.g_raw!r}"
        )
    if F32(damped.g_raw) == F32(control.g_raw):
        raise FailFast(
            f"{where}: control/damped 两轮 g_raw 相同（{control.g_raw!r}），"
            "扫描集退化为单点（有效扫描点数 <2）"
        )

    # ---- 每轮 g_a 与扫描集 ----------------------------------------------
    gains: dict[str, float] = {}
    for g_tag, rnd in ps.rounds.items():
        if not math.isfinite(rnd.g_raw):
            raise FailFast(f"{where}: {g_tag} 轮 g_raw={rnd.g_raw!r} 必须有限")
        if not ps.negative_gain and rnd.g_raw < 0.0:
            raise FailFast(
                f"{where}: {g_tag} 轮 g_raw={rnd.g_raw!r} < 0 需显式标 negative_gain=true"
                "（负增益模式：a9b_kappa_min:=0，g_raw 下界仍按 1−1/κ）"
            )
        ga = gain_from_raw(rnd.g_raw, ps.kappa)
        if not math.isfinite(ga) or ga <= 0.0:
            raise FailFast(
                f"{where}: {g_tag} 轮 g_a={ga!r} 必须 >0（g_raw 下界 1−1/κ={1.0 - 1.0 / ps.kappa!r}）"
            )
        if g_tag != CONTROL_TAG and ga - g_scan_max > _GA_UPPER_TOL:
            raise FailFast(
                f"{where}: {g_tag} 轮 g_a={ga!r} 超出扫描集 (0, {g_scan_max!r}]"
                f"（g_raw 上界 1−(1−g_scan_max)/κ={1.0 - (1.0 - g_scan_max) / ps.kappa!r}）"
            )
        gains[g_tag] = ga

    # ---- g_raw 区间非空 + 声明值落在区间内 ------------------------------
    lo_raw = 1.0 - 1.0 / ps.kappa
    hi_raw = 1.0 - (1.0 - g_scan_max) / ps.kappa
    if not hi_raw > lo_raw:
        raise FailFast(f"{where}: g_raw 扫描区间 ({lo_raw!r}, {hi_raw!r}] 为空")
    damped_raw = float(F32(damped.g_raw))
    if not (lo_raw < damped_raw <= hi_raw + _GA_UPPER_TOL):
        raise FailFast(
            f"{where}: damped 轮 g_raw={damped_raw!r} 必须落在 ({lo_raw!r}, {hi_raw!r}]"
        )

    # ---- 有效扫描点数（去重后的实际 g_a） -------------------------------
    distinct = {F32(g).tobytes() for g in gains.values()}
    if len(distinct) < 2:
        raise FailFast(f"{where}: 有效扫描点数 {len(distinct)} <2（实际 g_a={gains}）")


# --------------------------------------------------------------------------
# probe_activations
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class ActivationRow:
    """`probe_dump` 冻结的单 token 标量快照（不含 clamp_lo/hi）。"""

    unit_key: str
    token_idx: int
    p_dev: float
    p_bar: float
    inv_sigma: float


class ActivationSet:
    """`probe_activations.jsonl` 的分组视图（按 `unit_key` 分组、`token_idx` 升序）。"""

    __slots__ = ("path", "by_unit")

    def __init__(self, path: str, by_unit: dict[str, list[ActivationRow]]):
        self.path = path
        self.by_unit = by_unit

    def __getitem__(self, unit_key: str) -> list[ActivationRow]:
        return self.by_unit[unit_key]

    def get(
        self, unit_key: str, default: list[ActivationRow] | None = None
    ) -> list[ActivationRow] | None:
        return self.by_unit.get(unit_key, default)

    def __contains__(self, unit_key: object) -> bool:
        return unit_key in self.by_unit

    def __iter__(self):
        return iter(self.by_unit)

    def __len__(self) -> int:
        return len(self.by_unit)

    def unit_keys(self) -> list[str]:
        return list(self.by_unit)


def load_activations(path: str | Path) -> ActivationSet:
    """读 `probe_activations.jsonl`：缺字段 / NaN / 重复 token_idx 一律 `FailFast`。"""
    p = Path(path)
    if not p.exists():
        raise FailFast(f"probe_activations 不存在: {p}")

    by_unit: dict[str, list[ActivationRow]] = {}
    with p.open("r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            text = line.strip()
            if not text:
                continue
            where = f"{p}:{lineno}"
            try:
                rec = json.loads(text)
            except json.JSONDecodeError as exc:
                raise FailFast(f"{where}: 非法 JSON 行: {exc}") from exc
            if not isinstance(rec, Mapping):
                raise FailFast(f"{where}: 每行必须是 object")
            unit_key = _need_str(rec, "unit_key", where)
            token_idx = _need_int(rec, "token_idx", where)
            p_dev = _need_float(rec, "p_dev", where)
            p_bar = _need_float(rec, "p_bar", where)
            inv_sigma = _need_float(rec, "inv_sigma", where)
            for name, val in (("p_dev", p_dev), ("p_bar", p_bar)):
                if not math.isfinite(val):
                    raise FailFast(f"{where}: {name}={val!r} 必须有限（NaN/INF 拒绝）")
            if not math.isfinite(inv_sigma) or inv_sigma <= 0.0:
                raise FailFast(f"{where}: inv_sigma={inv_sigma!r} 必须为正有限值")
            by_unit.setdefault(unit_key, []).append(
                ActivationRow(
                    unit_key=unit_key,
                    token_idx=token_idx,
                    p_dev=p_dev,
                    p_bar=p_bar,
                    inv_sigma=inv_sigma,
                )
            )

    if not by_unit:
        raise FailFast(f"{p}: 空快照（无任何 token 行）")

    for unit_key, rows in by_unit.items():
        rows.sort(key=lambda r: r.token_idx)
        seen: set[int] = set()
        for r in rows:
            if r.token_idx in seen:
                raise FailFast(f"{p}: unit_key={unit_key!r} 的 token_idx={r.token_idx} 重复")
            seen.add(r.token_idx)

    return ActivationSet(str(p), by_unit)
