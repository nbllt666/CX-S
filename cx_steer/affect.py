"""T4：情绪/需要 → 方向候选映射、候选执行制品与 A10 绑定校验（纯逻辑）。

口径来源：
- `contracts/design/t4_affect_mapping.md`：稀疏矩阵、G0–G10 确定性门控管线、canonical decision、A10 绑定；
- `contracts/core/canonicalization.md`：§3 精确 pointer 排除、§4 规范化（binary32 → float64 最短往返）、§5 hash 与 A10 关系。

约束（写死）：
- **不 import** `cx_serve` / `cx_calib`；不读全局状态；同一输入 + 同一 `matrix_version` 必得同一输出；
- 映射层只产出 `{dir_id, polarity, weight}`，**不产出任何系数**（`alpha_norm/g_raw/kappa` 一律由
  `SteerCompiler` + `presets.mapping_GA` 生成，对应 `adapter.FORBIDDEN_STEER_FIELDS`）；
- `candidate_execution_hash` **只**用 `canonicalization.md` §4 的 binary32 提升编码，
  **不得**复用 `canonical.hash_canonical`（`"f32:<hex>"` 编码），否则 A10 必然对不上。
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import struct
from dataclasses import dataclass
from typing import Any, Mapping

from .compiler import CompileRequest, DirCoeff, LayerDirs, SteerCompiler
from .errors import ContractError
from .opposition import effective_vector, normalize_opposition_config, vector_sha256
from .presets import MappingGAConfig, mapping_ga
from .types import CalibData, IdRegistry, ModelProfile, Preset

# --------------------------------------------------------------------------
# 常量（draft-v1）
# --------------------------------------------------------------------------
#: 矩阵版本；任何阈值/权重覆盖都必须升版（升版即旧 A10 不复用）
MATRIX_VERSION = "draft-v1"

#: 首版只允许 6 个已登记方向；矩阵指向其余方向 → 装载期 fail-closed
DIRECTION_ALLOWLIST: tuple[str, ...] = (
    "valence_pos",
    "valence_neg",
    "calm_pos",
    "calm_neg",
    "focus_pos",
    "focus_neg",
)

#: (axis, positive, negative)：正反互斥的硬约束来源是 independent 对的 derived 单元
POLARITY_AXES: tuple[tuple[str, str, str], ...] = (
    ("valence", "valence_pos", "valence_neg"),
    ("calm", "calm_pos", "calm_neg"),
    ("focus", "focus_pos", "focus_neg"),
)

#: 首版层集固定为 QSA 层（显式下发，不在映射里算步长）
DEFAULT_LAYER_SET: tuple[int, ...] = (7, 11, 15, 19, 23, 27, 31, 35)

#: independent 对每层每方向产 primary(role=0) + derived(role=1) 两个 unit
UNITS_PER_LAYER_DIR = 2

#: 首版映射可处理的模型档案（Qwen4 多流不得借 q36 方向与标定）
AFFECT_SUPPORTED_MODEL_TAGS: frozenset[str] = frozenset({"qwen3.6:35a3b", "qwen3.6-35b-a3b"})

DEFAULT_LIMITS: dict[str, float] = {
    "confidence_min": 0.6,
    "max_total_gain": 1.0,
    "max_single_weight": 1.0,
    "max_dirs_per_candidate": 3,
    "max_candidates": 3,
    "max_units_per_candidate": 64,
    "intent_ttl_s": 30,
    "intent_max_delta_per_min": 0.5,
}

#: 首版规则表（9 条）：单条只表达一个方向，稀疏性来自「不写就没有」
DEFAULT_RULES: tuple[dict[str, Any], ...] = (
    {
        "rule_id": "affect.calm.neg",
        "family": "affect",
        "all_of": ({"feature": "episode.arousal", "op": "ge", "value": 0.75},),
        "axis": "calm",
        "dir_id": "calm_neg",
        "polarity": "negative",
        "weight": 0.8,
        "min_confidence": 0.6,
    },
    {
        "rule_id": "affect.calm.pos",
        "family": "affect",
        "all_of": (
            {"feature": "episode.arousal", "op": "le", "value": 0.35},
            {"feature": "episode.control", "op": "ge", "value": 0.5},
        ),
        "axis": "calm",
        "dir_id": "calm_pos",
        "polarity": "positive",
        "weight": 0.8,
        "min_confidence": 0.6,
    },
    {
        "rule_id": "affect.focus.neg",
        "family": "affect",
        "all_of": ({"feature": "episode.certainty", "op": "le", "value": 0.35},),
        "axis": "focus",
        "dir_id": "focus_neg",
        "polarity": "negative",
        "weight": 0.7,
        "min_confidence": 0.6,
    },
    {
        "rule_id": "affect.focus.pos",
        "family": "affect",
        "all_of": (
            {"feature": "episode.certainty", "op": "ge", "value": 0.6},
            {"feature": "episode.control", "op": "ge", "value": 0.6},
        ),
        "axis": "focus",
        "dir_id": "focus_pos",
        "polarity": "positive",
        "weight": 0.7,
        "min_confidence": 0.6,
    },
    {
        "rule_id": "affect.valence.neg",
        "family": "affect",
        "all_of": ({"feature": "episode.valence", "op": "le", "value": -0.35},),
        "axis": "valence",
        "dir_id": "valence_neg",
        "polarity": "negative",
        "weight": 1.0,
        "min_confidence": 0.6,
    },
    {
        "rule_id": "affect.valence.pos",
        "family": "affect",
        "all_of": ({"feature": "episode.valence", "op": "ge", "value": 0.35},),
        "axis": "valence",
        "dir_id": "valence_pos",
        "polarity": "positive",
        "weight": 1.0,
        "min_confidence": 0.6,
    },
    {
        "rule_id": "needs.belonging.high",
        "family": "needs",
        "all_of": ({"feature": "need.belonging", "op": "ge", "value": 0.65},),
        "axis": "valence",
        "dir_id": "valence_pos",
        "polarity": "positive",
        "weight": 0.4,
        "min_confidence": 0.6,
    },
    {
        "rule_id": "needs.creative.high",
        "family": "needs",
        "all_of": ({"feature": "need.creative_drive", "op": "ge", "value": 0.7},),
        "axis": "focus",
        "dir_id": "focus_pos",
        "polarity": "positive",
        "weight": 0.3,
        "min_confidence": 0.6,
    },
    {
        "rule_id": "needs.curiosity.high",
        "family": "needs",
        "all_of": ({"feature": "need.curiosity", "op": "ge", "value": 0.65},),
        "axis": "focus",
        "dir_id": "focus_pos",
        "polarity": "positive",
        "weight": 0.5,
        "min_confidence": 0.6,
    },
)

#: `steer_mappable=false` 的 needs：只产出 unavailable 说明，**永不产出方向**
DEFAULT_BLOCKED_NEEDS: tuple[dict[str, Any], ...] = (
    {
        "rule_id": "needs.fatigue.high",
        "feature": "need.fatigue",
        "op": "ge",
        "value": 0.7,
        "need_id": "fatigue",
        "reason": "need_not_steer_mappable",
    },
    {
        "rule_id": "needs.safety.low",
        "feature": "need.safety",
        "op": "le",
        "value": 0.5,
        "need_id": "safety",
        "reason": "need_not_steer_mappable",
    },
)

# --------------------------------------------------------------------------
# canonicalization.md §3 / §4（candidate_execution_hash 唯一口径）
# --------------------------------------------------------------------------
#: 只排除以下精确 JSON Pointer，禁止按字段名递归删除
EXCLUDED_POINTERS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("prepared_at",),
        ("sent_at",),
        ("audit_created_at",),
        ("non_semantic_reason",),
        ("evidence_display",),
        ("steer", "request_id"),
    }
)

#: JSON null 只允许这 4 处线路语义（其中 derived 单元占三处）
NULL_WHITELIST: frozenset[tuple[str, ...]] = frozenset(
    {
        ("model", "vision_weights_sha256"),
        ("steer", "units", "g_raw"),
        ("steer", "units", "clamp_lo"),
        ("steer", "units", "clamp_hi"),
    }
)

#: unit 的 15 个执行字段（`dir_id` 只在 `directions[]` 里，不进 unit）
UNIT_FIELDS: tuple[str, ...] = (
    "layer",
    "dir_slot",
    "layer_group",
    "alpha_abs",
    "g",
    "g_raw",
    "p_bar",
    "inv_sigma",
    "clamp_lo",
    "clamp_hi",
    "write_weight",
    "unit_role",
    "flags",
    "pair_mode",
    "opp_unit_index",
)

_REQUIRED_FIELDS: dict[tuple[str, ...], tuple[str, ...]] = {
    (): ("schema_version", "model", "sources", "steer", "directions"),
    ("model",): (
        "tag",
        "engine",
        "engine_patch_sha256",
        "main_weights_sha256",
        "vision_weights_sha256",
        "compat_sha256",
    ),
    ("sources",): (
        "dir_registry_sha256",
        "calib_sha256",
        "preset_sha256",
        "mapping_ga_sha256",
        "a10_probe_set_sha256",
    ),
    ("steer",): (
        "v",
        "enabled",
        "n_streams",
        "hidden",
        "epsilon",
        "omega_tilde_layer",
        "tau_layer",
        "units",
    ),
    ("steer", "units"): UNIT_FIELDS,
    ("directions",): ("dir_id", "dir_slot", "vector_table_sha256"),
}


# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class DirectionChoice:
    """单方向选择（映射层输出；**不含任何系数**）。"""

    dir_id: str
    polarity: str
    weight: float
    axis: str
    p_valence: float

    def to_dict(self) -> dict[str, Any]:
        """转 `directionChoice` 线路形态（只含映射层有权决定的三个字段）。"""
        return {"dir_id": self.dir_id, "polarity": self.polarity, "weight": self.weight}


@dataclass(frozen=True)
class Candidate:
    """前缀候选：`top-k` 个方向（k=1..3），每个候选独立编译 + 独立 A10。"""

    candidate_id: str
    directions: tuple[DirectionChoice, ...]
    units: int
    mode: str
    unavailable: tuple[str, ...]
    gain_scaled: bool
    rate_limited: bool


@dataclass(frozen=True)
class SelectionResult:
    """一次映射的完整结果（含无方向存活时的显式理由）。"""

    mode: str
    directions: tuple[DirectionChoice, ...]
    unavailable: tuple[str, ...]
    gain_scaled: bool
    gain_factor: float
    rate_limited: bool
    candidates: tuple[Candidate, ...]
    matrix_version: str
    rejected_code: str | None = None
    matched_rules: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExecutionArtifact:
    """候选执行制品：`payload` 参与 hash，hash 单独存放（避免自指）。"""

    payload: dict[str, Any]
    candidate_execution_hash: str

    def recompute(self) -> str:
        """从 payload 重算 `candidate_execution_hash`。"""
        return execution_hash(self.payload)

    def matches(self) -> bool:
        """payload 与自身记录的 hash 是否仍一致（被改写即 False）。"""
        return self.recompute() == self.candidate_execution_hash


@dataclass(frozen=True)
class SteeringContext:
    """编译候选所需的只读上下文（由调用方装配，本模块不读全局状态）。"""

    profile: ModelProfile
    registry: IdRegistry
    calib: CalibData
    preset: Preset
    model: Mapping[str, Any]
    sources: Mapping[str, str]
    vector_table_sha256: Mapping[str, str]
    compat: Any = None
    agent_id: int = 1
    rules_version: int = 1
    request_id: int = 0
    kappa: float = 1.0
    mapping_ga: MappingGAConfig | Mapping[str, Any] | None = None
    layer_set: tuple[int, ...] = DEFAULT_LAYER_SET
    schema_version: int = 1
    #: AC-18：方向向量（dir_id → 一维向量）；显式传入时执行零向量守卫
    direction_vectors: Mapping[str, Any] | None = None
    #: AC-18：对立抑制配置（`opposition_pairs.json` 形状或归一化配置）；None=关闭，保持旧行为
    opposition: Mapping[str, Any] | None = None


# --------------------------------------------------------------------------
# 矩阵装配（装载期 fail-closed）
# --------------------------------------------------------------------------
def default_matrix() -> dict[str, Any]:
    """首版稀疏矩阵（draft-v1）：规则列表 + blocked needs + limits + 层集。"""
    return {
        "matrix_version": MATRIX_VERSION,
        "direction_allowlist": list(DIRECTION_ALLOWLIST),
        "polarity_axes": [
            {"axis": axis, "positive": pos, "negative": neg}
            for axis, pos, neg in POLARITY_AXES
        ],
        "limits": dict(DEFAULT_LIMITS),
        "layer_set": list(DEFAULT_LAYER_SET),
        "units_per_layer_dir": UNITS_PER_LAYER_DIR,
        "rules": [copy.deepcopy(rule) for rule in DEFAULT_RULES],
        "blocked_needs": [copy.deepcopy(rule) for rule in DEFAULT_BLOCKED_NEEDS],
    }


def build_matrix(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """装配矩阵：默认表 + `config["matrix"]`（可选基底）+ `config["matrix_override"]`（追加规则）。"""
    cfg = config or {}
    base = cfg.get("matrix")
    matrix = copy.deepcopy(dict(base)) if isinstance(base, Mapping) else default_matrix()
    override = cfg.get("matrix_override") or ()
    if override:
        matrix["rules"] = list(matrix.get("rules") or []) + [copy.deepcopy(dict(r)) for r in override]
    if cfg.get("limits"):
        matrix["limits"] = {**DEFAULT_LIMITS, **dict(matrix.get("limits") or {}), **dict(cfg["limits"])}
    return matrix


def allowlist_offenders(matrix: Mapping[str, Any]) -> list[str]:
    """返回矩阵中指向 allowlist 之外的方向 id（升序去重）。"""
    allow = {str(x) for x in (matrix.get("direction_allowlist") or DIRECTION_ALLOWLIST)}
    offenders = {
        str(rule["dir_id"])
        for rule in (matrix.get("rules") or ())
        if rule.get("dir_id") is not None and str(rule["dir_id"]) not in allow
    }
    return sorted(offenders)


def load_matrix(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """装载矩阵；含 allowlist 之外方向即整份拒绝（不静默降级、不逐条跳过）。"""
    matrix = build_matrix(config)
    offenders = allowlist_offenders(matrix)
    if offenders:
        raise ContractError(
            f"矩阵含 affect allowlist 之外的方向: {offenders}",
            status=422,
            code="direction_not_in_affect_allowlist",
        )
    return matrix


# --------------------------------------------------------------------------
# 映射（G0–G10）
# --------------------------------------------------------------------------
def select_directions(
    episode: Mapping[str, Any],
    needs: Mapping[str, Any] | None,
    config: Mapping[str, Any] | None = None,
) -> SelectionResult:
    """episode + needs → 方向候选（G0–G9），并给出 unavailable 原因与 mode。"""
    cfg = config or {}
    gate = dict(cfg.get("gate") or {})
    now_ts = _now_ts(cfg, gate)

    rejection = _capability_rejection(cfg)
    if rejection is not None:
        return _rejected(rejection)

    _validate_episode(episode)

    matrix = build_matrix(cfg)
    limits = {**DEFAULT_LIMITS, **dict(matrix.get("limits") or {})}
    matrix_version = str(matrix.get("matrix_version") or MATRIX_VERSION)

    # G1 过期：旧 decision version / 旧 state_version 不得执行
    ttl_s = float(gate.get("intent_ttl_s", limits["intent_ttl_s"]))
    issued_at = gate.get("issued_at_ts")
    if issued_at is not None and now_ts >= float(issued_at) + ttl_s:
        return _rejected("intent_expired", matrix_version=matrix_version)
    current_state = gate.get("current_state_version")
    if current_state is not None:
        if int(episode.get("state_version", 0)) < int(current_state):
            return _rejected("intent_state_version_stale", matrix_version=matrix_version)

    # G3 前置：装载期 allowlist fail-closed
    offenders = allowlist_offenders(matrix)
    if offenders:
        return SelectionResult(
            mode="none",
            directions=(),
            unavailable=tuple(f"direction_not_in_affect_allowlist:{dir_id}" for dir_id in offenders),
            gain_scaled=False,
            gain_factor=1.0,
            rate_limited=False,
            candidates=(),
            matrix_version=matrix_version,
            rejected_code="direction_not_in_affect_allowlist",
        )

    # G2 全局置信度
    confidence = float(episode.get("confidence", 0.0))
    if confidence < float(limits["confidence_min"]):
        return _rejected(
            "low_confidence",
            matrix_version=matrix_version,
        )

    registry = dict(cfg.get("registry") or {})
    slots = {str(k): int(v) for k, v in dict(registry.get("slots") or {}).items()}
    calibrated = {str(k): list(v or ()) for k, v in dict(registry.get("calibrated") or {}).items()}
    need_values = dict(needs or {})

    weights: dict[str, float] = {}
    families: dict[str, set[str]] = {}
    matched: list[str] = []
    unavailable: list[str] = []
    seen: set[tuple[str, str | None]] = set()

    def add_unavailable(code: str, target: str | None = None) -> None:
        key = (code, target)
        if key in seen:
            return
        seen.add(key)
        unavailable.append(code if target is None else f"{code}:{target}")

    # G3 规则求值（按 rule_id 升序，determinism 的来源）；G4 只对命中项查登记/标定
    for rule in _sorted_rules(matrix):
        conditions = rule.get("all_of") or (
            {"feature": rule.get("feature"), "op": rule.get("op"), "value": rule.get("value")},
        )
        hit, absent_needs = _eval_all_of(conditions, episode, need_values)
        for need_id in absent_needs:
            add_unavailable("need_absent", need_id)
        if not hit:
            continue

        if rule.get("dir_id") is None:
            # blocked need：只产出说明，永不产出方向
            need_id = str(rule.get("need_id") or "")
            add_unavailable(str(rule.get("reason") or "need_not_steer_mappable"), need_id)
            continue

        dir_id = str(rule["dir_id"])
        if confidence < float(rule.get("min_confidence", limits["confidence_min"])):
            continue
        if dir_id not in slots:
            add_unavailable("direction_unregistered", dir_id)
            continue
        if not calibrated.get(dir_id):
            add_unavailable("direction_uncalibrated", dir_id)
            continue

        rule_weight = float(rule["weight"])
        if not math.isfinite(rule_weight) or rule_weight < 0.0:
            raise ContractError(
                f"规则 {rule.get('rule_id')!r} 的权重 c={rule['weight']!r} 必须非负"
                f"（负 c 禁止冒充对立抑制）",
                status=422,
                code="knob_out_of_range",
            )
        weights[dir_id] = weights.get(dir_id, 0.0) + rule_weight
        families.setdefault(dir_id, set()).add(str(rule.get("family") or "affect"))
        matched.append(str(rule.get("rule_id")))

    # G5 正反互斥：同一 axis 只允许一侧存活
    for axis, positive, negative in POLARITY_AXES:
        pos_w = weights.get(positive, 0.0)
        neg_w = weights.get(negative, 0.0)
        if pos_w <= 0.0 and neg_w <= 0.0:
            continue
        if pos_w > 0.0 and neg_w > 0.0:
            if abs(pos_w - neg_w) <= _TIE_EPS:
                for dir_id in (positive, negative):
                    weights.pop(dir_id, None)
                    families.pop(dir_id, None)
                add_unavailable("polarity_conflict", axis)
                continue
            loser = negative if pos_w > neg_w else positive
            weights.pop(loser, None)
            families.pop(loser, None)

    # G6 总增益：超限整体等比缩放（不做二次截断）
    total = float(sum(weights.values()))
    gain_factor = 1.0
    gain_scaled = False
    max_total_gain = float(limits["max_total_gain"])
    if total > max_total_gain and total > 0.0:
        gain_factor = max_total_gain / total
        weights = {dir_id: value * gain_factor for dir_id, value in weights.items()}
        gain_scaled = True

    # G7 变化率：按轴对称限速（无 last_committed 时不裁）
    max_delta = float(gate.get("intent_max_delta_per_min", limits["intent_max_delta_per_min"]))
    last_committed = gate.get("last_committed") or {}
    rate_limited = False
    for dir_id in list(weights):
        axis = _axis_of(dir_id)
        previous = last_committed.get(axis) if isinstance(last_committed, Mapping) else None
        if not isinstance(previous, Mapping):
            continue
        prev_weight = float(previous.get("weight", 0.0))
        prev_ts = float(previous.get("ts", now_ts))
        allowed = max_delta * max(0.0, (now_ts - prev_ts) / 60.0)
        weight = weights[dir_id]
        if weight > prev_weight + allowed:
            weights[dir_id] = prev_weight + allowed
            rate_limited = True
        elif weight < prev_weight - allowed:
            weights[dir_id] = prev_weight - allowed
            rate_limited = True
        weights[dir_id] = max(0.0, _f32(weights[dir_id]))

    weights = {dir_id: _f32(value) for dir_id, value in weights.items()}

    # G8 排序/裁剪：(weight desc, dir_id asc)，取前 max_dirs_per_candidate
    cap = int(limits["max_dirs_per_candidate"])
    ordered = sorted(weights.items(), key=lambda item: (-item[1], item[0]))[:cap]

    if not ordered and not unavailable:
        # 中性 episode 的显式理由
        add_unavailable("no_rule_matched")

    mode = _mode_of([dir_id for dir_id, _ in ordered], families)
    directions = tuple(
        DirectionChoice(
            dir_id=dir_id,
            polarity=_polarity_of(dir_id),
            weight=weight,
            axis=_axis_of(dir_id),
            p_valence=_project(episode, _axis_of(dir_id)),
        )
        for dir_id, weight in ordered
    )

    # G9 units 上界：层集 × 每层每方向 2 unit × 方向数（上限 3）远小于 max_units_per_candidate
    layer_set = tuple(int(x) for x in (matrix.get("layer_set") or DEFAULT_LAYER_SET))
    per_dir = len(layer_set) * int(matrix.get("units_per_layer_dir", UNITS_PER_LAYER_DIR))
    max_units = int(limits["max_units_per_candidate"])
    if len(directions) * per_dir > max_units:
        raise ContractError(
            f"units {len(directions) * per_dir} 超过 max_units_per_candidate={max_units}"
            f"（层集 {len(layer_set)} × 每层每方向 {UNITS_PER_LAYER_DIR} unit）",
            status=422,
            code="units_exceeded",
        )

    # 4.1 候选生成：取排好序方向序列的前缀
    max_candidates = int(limits["max_candidates"])
    candidates = tuple(
        Candidate(
            candidate_id=f"c{k}",
            directions=directions[:k],
            units=per_dir * k,
            mode=mode,
            unavailable=tuple(unavailable),
            gain_scaled=gain_scaled,
            rate_limited=rate_limited,
        )
        for k in range(1, min(len(directions), max_candidates) + 1)
    )

    return SelectionResult(
        mode=mode,
        directions=directions,
        unavailable=tuple(unavailable),
        gain_scaled=gain_scaled,
        gain_factor=gain_factor,
        rate_limited=rate_limited,
        candidates=candidates,
        matrix_version=matrix_version,
        matched_rules=tuple(matched),
    )


def map_episode_to_candidates(
    episode: Mapping[str, Any],
    needs: Mapping[str, Any] | None,
    config: Mapping[str, Any] | None = None,
) -> list[Candidate]:
    """episode + needs → 前缀候选列表（无方向存活时为空列表，理由见 `select_directions`）。"""
    return list(select_directions(episode, needs, config).candidates)


# --------------------------------------------------------------------------
# canonical decision：候选 → 执行制品 → candidate_execution_hash
# --------------------------------------------------------------------------
def compile_candidate(candidate: Candidate, steering_ctx: SteeringContext) -> ExecutionArtifact:
    """候选 + 标定/档案/预设 → 执行制品（15 字段 unit + omega/tau + 来源），并算 hash。"""
    if not candidate.directions:
        raise ContractError("候选方向为空，无法编译执行制品", status=422, code="candidate_empty")

    ctx = steering_ctx
    profile = ctx.profile
    kappa = float(ctx.kappa)
    layer_set = tuple(int(x) for x in (ctx.layer_set or DEFAULT_LAYER_SET))
    dir_ids = tuple(direction.dir_id for direction in candidate.directions)
    missing = [dir_id for dir_id in dir_ids if not ctx.vector_table_sha256.get(dir_id)]
    if missing:
        raise ContractError(
            f"方向 {missing} 缺少 vector_table_sha256，无法构造 directions[]",
            status=422,
            code="direction_vector_missing",
        )

    # AC-18：负强度系数 c 稳定拒绝（复用旋钮内部词 knob_out_of_range，不造新码）
    for direction in candidate.directions:
        weight = float(direction.weight)
        if not math.isfinite(weight) or weight < 0.0:
            raise ContractError(
                f"方向 {direction.dir_id!r} 的 c={direction.weight!r} 必须非负"
                f"（负 c 禁止冒充对立抑制）",
                status=422,
                code="knob_out_of_range",
            )

    # AC-18：对立抑制 `v_eff = normalize(v_pos − λ·v_opp)` + 零向量守卫。
    # 默认 None → 不读向量、不改 sha、不加审计字段，旧制品逐字节不变。
    opposition_cfg = (
        normalize_opposition_config(ctx.opposition) if ctx.opposition is not None else None
    )
    check_vectors = ctx.direction_vectors is not None or bool(
        opposition_cfg is not None and opposition_cfg.get("enabled")
    )
    opposition_rows: list[dict[str, Any]] = []
    effective_vectors: dict[str, list[float]] = {}
    effective_changed = False
    changed_ids: set[str] = set()
    if check_vectors:
        vector_map = ctx.direction_vectors or {}
        for direction in candidate.directions:
            dir_id = direction.dir_id
            if dir_id not in vector_map:
                raise ContractError(
                    f"方向 {dir_id!r} 缺少方向向量（无法执行零向量校验/对立抑制）",
                    status=422,
                    code="direction_vector_missing",
                )
            outcome = effective_vector(
                dir_id, vector_map[dir_id], vector_map, opposition_cfg
            )
            effective_vectors[dir_id] = list(outcome["v_eff"])
            opposition_rows.append(dict(outcome["audit"]))
            if outcome["changed"]:
                effective_changed = True
                changed_ids.add(dir_id)
    if effective_changed:
        # A10/审计按 v_eff 绑定：仅被对立抑制改动的方向替换为 v_eff 的向量 sha，
        # 未改动方向保留原 vector_table_sha256（避免混合候选时未改动方向绑定漂移）
        vector_shas = {
            dir_id: (
                vector_sha256(effective_vectors[dir_id])
                if dir_id in changed_ids
                else str(ctx.vector_table_sha256[dir_id])
            )
            for dir_id in dir_ids
        }
    else:
        vector_shas = {
            dir_id: str(ctx.vector_table_sha256[dir_id]) for dir_id in dir_ids
        }

    # 系数唯一路径：服务端 mapping_GA（映射层不施加 κ，也不产出 alpha_norm/g_raw）
    coeffs = {
        direction.dir_id: _coeff_of(direction, kappa, ctx.mapping_ga)
        for direction in candidate.directions
    }
    request = CompileRequest(
        layers=[LayerDirs(layer=layer, dirs=dir_ids) for layer in layer_set],
        coeffs=coeffs,
        kappa=kappa,
        source="decider",
    )
    compiler = SteerCompiler(profile, ctx.registry, ctx.calib, ctx.preset, ctx.compat)
    compiled = compiler.compile(
        request,
        request_id=int(ctx.request_id),
        agent_id=int(ctx.agent_id),
        rules_version=int(ctx.rules_version),
    )

    payload: dict[str, Any] = {
        "schema_version": int(ctx.schema_version),
        "agent_id": int(ctx.agent_id),
        "kappa": kappa,
        "preset_version": int(ctx.preset.version),
        "rules_version": int(ctx.rules_version),
        "model": dict(ctx.model),
        "sources": dict(ctx.sources),
        "steer": {
            "v": 1,
            "enabled": True,
            "request_id": int(ctx.request_id),
            "n_streams": int(profile.n_streams),
            "hidden": int(profile.hidden_size),
            "epsilon": [float(ctx.preset.epsilon_gdn), float(ctx.preset.epsilon_qsa)],
            "omega_tilde_layer": [list(row) for row in compiled.omega_tilde_layer],
            "tau_layer": [float(tau) for tau in compiled.tau_layer],
            "units": [_unit_payload(unit) for unit in compiled.units],
        },
        "directions": [
            {
                "dir_id": direction.dir_id,
                "dir_slot": int(ctx.registry.slot(direction.dir_id)),
                "vector_table_sha256": vector_shas[direction.dir_id],
            }
            for direction in candidate.directions
        ],
    }
    if effective_changed:
        payload["opposition"] = {
            "version": str(opposition_cfg.get("version") or ""),
            "lambda_default": float(opposition_cfg.get("lambda_default", 0.0)),
            "source": str(opposition_cfg.get("source") or ""),
            "directions": [dict(row) for row in opposition_rows],
        }
    return ExecutionArtifact(payload=payload, candidate_execution_hash=execution_hash(payload))


def verify_a10(artifact: ExecutionArtifact | Mapping[str, Any], attestation: Mapping[str, Any]) -> bool:
    """重算执行制品 hash 并与 A10 attestation 比对；任一执行字段被篡改即 False。"""
    try:
        recomputed = execution_hash(_payload_of(artifact))
    except (ContractError, TypeError, ValueError):
        return False
    if recomputed != str(attestation.get("candidate_execution_hash") or ""):
        return False
    coverage = attestation.get("coverage") or {}
    if not isinstance(coverage, Mapping):
        return False
    # 首版只做精确匹配：不得用包络覆盖不同执行制品
    if coverage.get("mode") != "exact" or _as_int(coverage.get("spec_count"), 0) != 1:
        return False
    # verdict→a10_status 由 schema allOf 强制一致，这里做运行时同等核对
    if attestation.get("verdict") != "pass" or attestation.get("a10_status") != "passed":
        return False
    if not isinstance(artifact, Mapping) and artifact.candidate_execution_hash != recomputed:
        return False
    return True


def validate_execution_artifact(payload: Mapping[str, Any]) -> None:
    """进入规范化前的结构校验（必填字段、白名单 null、write_weight 长度按 profile 口径）。"""
    _require_object(payload, "(root)")
    _require_fields(payload, _REQUIRED_FIELDS[()], "(root)")
    for pointer in (("model",), ("sources",), ("steer",)):
        where = "/".join(pointer)
        _require_object(payload[pointer[0]], where)
        _require_fields(payload[pointer[0]], _REQUIRED_FIELDS[pointer], where)

    steer = payload["steer"]
    units = steer["units"]
    if not isinstance(units, list) or not units:
        raise ContractError("steer/units 必须是非空数组", status=422, code="units_empty")

    # R5 缺口：canonicalizer 按 profile 校验 write_weight 长度（q36=1、q4=4），必须先于 hash
    streams = _as_int(steer.get("n_streams"), 0)
    for index, unit in enumerate(units):
        where = f"steer/units[{index}]"
        _require_object(unit, where)
        _require_fields(unit, UNIT_FIELDS, where)
        weights = unit["write_weight"]
        if not isinstance(weights, list):
            raise ContractError(f"{where}.write_weight 必须是数组", status=422, code="write_weight_invalid")
        if streams and len(weights) != streams:
            raise ContractError(
                f"{where}.write_weight 长度 {len(weights)} != n_streams {streams}"
                f"（canonicalization.md §4.5：长度由模型 profile 校验）",
                status=422,
                code="write_weight_length_mismatch",
            )

    directions = payload["directions"]
    if not isinstance(directions, list) or not directions:
        raise ContractError("directions 必须是非空数组", status=422, code="directions_empty")
    for index, direction in enumerate(directions):
        where = f"directions[{index}]"
        _require_object(direction, where)
        _require_fields(direction, _REQUIRED_FIELDS[("directions",)], where)

    _reject_extra_null(payload)


def strip_excluded(node: Any, path: tuple[str, ...] = ()) -> Any:
    """仅按精确 pointer 剔除（数组下标不参与匹配，顺序不变）。"""
    if isinstance(node, dict):
        return {
            key: strip_excluded(value, path + (key,))
            for key, value in node.items()
            if path + (key,) not in EXCLUDED_POINTERS
        }
    if isinstance(node, list):
        return [strip_excluded(value, path) for value in node]
    return node


def normalize(node: Any) -> Any:
    """浮点 binary32 无损提升、`-0.0` 归一、拒绝 NaN/±Infinity；int 保持 int。"""
    if isinstance(node, bool) or node is None or isinstance(node, (int, str)):
        return node
    if isinstance(node, float):
        if not math.isfinite(node):
            raise ContractError("NaN/Infinity 不得进入 execution hash", status=422, code="non_finite_value")
        value = _f32(node)
        return 0.0 if value == 0.0 else value
    if isinstance(node, dict):
        return {key: normalize(value) for key, value in node.items()}
    if isinstance(node, list):
        return [normalize(value) for value in node]
    raise ContractError(f"不支持的类型: {type(node)!r}", status=422, code="unsupported_type")


def canonical_text(payload: Mapping[str, Any]) -> str:
    """`candidate_execution_hash` 的规范文本（canonicalization.md §4）。"""
    validate_execution_artifact(payload)
    normalized = normalize(strip_excluded(payload))
    return json.dumps(
        normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def execution_hash(payload: Mapping[str, Any]) -> str:
    """`candidate_execution_hash = sha256(canonical(execution_artifact))`（小写 hex）。"""
    return hashlib.sha256(canonical_text(payload).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# 内部工具
# --------------------------------------------------------------------------
_TIE_EPS = 1e-9
_F32 = struct.Struct("!f")


def _f32(value: float) -> float:
    """IEEE-754 binary32 → 无损提升 float64。"""
    return _F32.unpack(_F32.pack(float(value)))[0]


def _as_int(value: Any, default: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return default


def _now_ts(cfg: Mapping[str, Any], gate: Mapping[str, Any]) -> float:
    for source in (cfg.get("now_ts"), gate.get("now_ts")):
        if source is not None:
            return float(source)
    return 0.0


def _capability_rejection(cfg: Mapping[str, Any]) -> str | None:
    """能力闸门：Qwen4 多流不得借用 q36 方向与标定（编译前即拒）。"""
    profile = cfg.get("profile") or {}
    tag = profile.get("model_tag")
    if tag is not None and str(tag) not in AFFECT_SUPPORTED_MODEL_TAGS:
        return "unsupported_model_for_affect"
    streams = profile.get("n_streams")
    if streams is not None and _as_int(streams, 1) != 1:
        return "unsupported_model_for_affect"
    return None


def _validate_episode(episode: Mapping[str, Any]) -> None:
    """G0：有限值 + 取值范围 + state_version 整型。"""
    if not isinstance(episode, Mapping):
        raise ContractError("episode 必须是对象", status=422, code="episode_invalid")
    ranges = {
        "valence": (-1.0, 1.0),
        "arousal": (0.0, 1.0),
        "control": (0.0, 1.0),
        "certainty": (0.0, 1.0),
        "confidence": (0.0, 1.0),
    }
    for key, (low, high) in ranges.items():
        if key not in episode:
            raise ContractError(f"episode 缺少 {key}", status=422, code="episode_invalid")
        raw = episode[key]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ContractError(f"episode.{key} 必须是数值", status=422, code="episode_invalid")
        value = float(raw)
        if not math.isfinite(value) or not low <= value <= high:
            raise ContractError(
                f"episode.{key}={value!r} 越界（允许 [{low},{high}]）",
                status=422,
                code="episode_invalid",
            )
    if "state_version" in episode:
        raw_state = episode["state_version"]
        if isinstance(raw_state, bool) or not isinstance(raw_state, int) or raw_state < 0:
            raise ContractError("episode.state_version 必须是非负整数", status=422, code="episode_invalid")


def _rejected(code: str, *, matrix_version: str = MATRIX_VERSION) -> SelectionResult:
    return SelectionResult(
        mode="none",
        directions=(),
        unavailable=(code,),
        gain_scaled=False,
        gain_factor=1.0,
        rate_limited=False,
        candidates=(),
        matrix_version=matrix_version,
        rejected_code=code,
    )


def _sorted_rules(matrix: Mapping[str, Any]) -> list[dict[str, Any]]:
    rules = [dict(rule) for rule in (matrix.get("rules") or ())]
    rules.extend(dict(rule) for rule in (matrix.get("blocked_needs") or ()))
    return sorted(rules, key=lambda rule: str(rule.get("rule_id")))


def _eval_all_of(
    conditions: Any,
    episode: Mapping[str, Any],
    needs: Mapping[str, Any],
) -> tuple[bool, list[str]]:
    """`all_of` 为 AND；返回 (是否命中, 条件里缺值的 need_id 列表)。"""
    absent: list[str] = []
    for condition in conditions:
        feature = str(condition.get("feature") or "")
        operator = str(condition.get("op") or "")
        threshold = float(condition.get("value", 0.0))
        if feature.startswith("episode."):
            actual = episode.get(feature.split(".", 1)[1])
            if isinstance(actual, bool) or not isinstance(actual, (int, float)):
                return False, absent
            actual_value = float(actual)
        elif feature.startswith("need."):
            need_id = feature.split(".", 1)[1]
            if need_id not in needs or needs.get(need_id) is None:
                # 缺项视为 NO_VALUE（不是 0、也不是默认值）
                absent.append(need_id)
                return False, absent
            actual_value = float(needs[need_id])
        else:
            raise ContractError(
                f"未知特征 {feature!r}（只允许 episode.* / need.*）",
                status=422,
                code="matrix_invalid",
            )
        if operator == "ge":
            hit = actual_value >= threshold
        elif operator == "le":
            hit = actual_value <= threshold
        else:
            raise ContractError(f"未知算子 {operator!r}（只允许 ge/le）", status=422, code="matrix_invalid")
        if not hit:
            return False, absent
    return True, absent


def _axis_of(dir_id: str) -> str:
    for axis, positive, negative in POLARITY_AXES:
        if dir_id in (positive, negative):
            return axis
    raise ContractError(f"方向 {dir_id!r} 不属于任何已登记极性轴", status=422, code="direction_unregistered")


def _polarity_of(dir_id: str) -> str:
    for _axis, positive, negative in POLARITY_AXES:
        if dir_id == positive:
            return "positive"
        if dir_id == negative:
            return "negative"
    raise ContractError(f"方向 {dir_id!r} 不属于任何已登记极性轴", status=422, code="direction_unregistered")


def _project(episode: Mapping[str, Any], axis: str) -> float:
    """逐轴语义投影（gain 语义先验，见设计 §10-C）：valence→(v+1)/2、calm→1−arousal、focus→certainty。"""
    if axis == "valence":
        return (float(episode["valence"]) + 1.0) / 2.0
    if axis == "calm":
        return 1.0 - float(episode["arousal"])
    if axis == "focus":
        return float(episode["certainty"])
    raise ContractError(f"未知轴 {axis!r}", status=422, code="matrix_invalid")


def _mode_of(dir_ids: list[str], families: Mapping[str, set[str]]) -> str:
    if not dir_ids:
        return "none"
    used: set[str] = set()
    for dir_id in dir_ids:
        used |= set(families.get(dir_id) or ())
    if {"affect", "needs"} <= used:
        return "hybrid"
    if used == {"needs"}:
        return "needs"
    return "affect"


def _coeff_of(
    direction: DirectionChoice,
    kappa: float,
    cfg: MappingGAConfig | Mapping[str, Any] | None,
) -> DirCoeff:
    """单方向系数：`mu = G7 后的 weight`、`p_valence` 走该轴语义投影。"""
    mapped = mapping_ga(mu=float(direction.weight), kappa=kappa, p_valence=float(direction.p_valence), cfg=cfg)
    return DirCoeff(alpha_norm=float(mapped["alpha_norm"]), g_raw=float(mapped["g_raw"]))


def _unit_payload(unit: Any) -> dict[str, Any]:
    """`InjectUnit` → 15 字段线路形态（derived 的 NaN/±Inf 落为 null）。"""
    return {
        "layer": int(unit.layer),
        "dir_slot": int(unit.dir_slot),
        "layer_group": int(unit.layer_group),
        "alpha_abs": float(unit.alpha_abs),
        "g": float(unit.g),
        "g_raw": _nan_to_null(unit.g_raw),
        "p_bar": float(unit.p_bar),
        "inv_sigma": float(unit.inv_sigma),
        "clamp_lo": _nan_to_null(unit.clamp_lo),
        "clamp_hi": _nan_to_null(unit.clamp_hi),
        "write_weight": [float(x) for x in unit.write_weight],
        "unit_role": int(unit.unit_role),
        "flags": int(unit.flags),
        "pair_mode": int(unit.pair_mode),
        "opp_unit_index": int(unit.opp_unit_index),
    }


def _nan_to_null(value: float) -> float | None:
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def _payload_of(artifact: ExecutionArtifact | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(artifact, ExecutionArtifact):
        return artifact.payload
    if isinstance(artifact, Mapping):
        return artifact
    raise ContractError(f"执行制品必须是对象或 ExecutionArtifact，实际 {type(artifact)!r}")


def _require_object(value: Any, where: str) -> None:
    if not isinstance(value, Mapping):
        raise ContractError(
            f"{where} 必须是 JSON object，实际 {type(value).__name__}",
            status=422,
            code="artifact_invalid",
        )


def _require_fields(obj: Mapping[str, Any], keys: tuple[str, ...], where: str) -> None:
    missing = [key for key in keys if key not in obj]
    if missing:
        raise ContractError(
            f"{where} 缺失必填执行字段（canonicalization.md §4.6：不得由 canonicalizer 补默认值）: {missing}",
            status=422,
            code="artifact_invalid",
        )


def _reject_extra_null(node: Any, path: tuple[str, ...] = ()) -> None:
    """白名单之外的 null 一律拒绝；被排除的精确 pointer 整棵子树不参与 hash。"""
    if isinstance(node, dict):
        for key, value in node.items():
            child = path + (key,)
            if child in EXCLUDED_POINTERS:
                continue
            if value is None:
                if child in NULL_WHITELIST:
                    continue
                raise ContractError(
                    f"null 仅允许 {sorted('/'.join(p) for p in NULL_WHITELIST)}"
                    f"（canonicalization.md §4.4）: 违规 /{'/'.join(child)}",
                    status=422,
                    code="artifact_invalid",
                )
            _reject_extra_null(value, child)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if value is None:
                raise ContractError(
                    f"null 不允许作为数组元素（canonicalization.md §4.4）: /{'/'.join(path)}[{index}]",
                    status=422,
                    code="artifact_invalid",
                )
            _reject_extra_null(value, path)


__all__ = [
    "AFFECT_SUPPORTED_MODEL_TAGS",
    "DEFAULT_BLOCKED_NEEDS",
    "DEFAULT_LAYER_SET",
    "DEFAULT_LIMITS",
    "DEFAULT_RULES",
    "DIRECTION_ALLOWLIST",
    "EXCLUDED_POINTERS",
    "MATRIX_VERSION",
    "NULL_WHITELIST",
    "POLARITY_AXES",
    "UNIT_FIELDS",
    "UNITS_PER_LAYER_DIR",
    "Candidate",
    "DirectionChoice",
    "ExecutionArtifact",
    "SelectionResult",
    "SteeringContext",
    "allowlist_offenders",
    "build_matrix",
    "canonical_text",
    "compile_candidate",
    "default_matrix",
    "execution_hash",
    "load_matrix",
    "map_episode_to_candidates",
    "normalize",
    "select_directions",
    "strip_excluded",
    "validate_execution_artifact",
    "verify_a10",
]
