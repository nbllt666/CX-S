"""T6c/T6d：情绪判定服务（CX-S 侧）——动力学状态 + appraisal → 情绪词 → 方向 → intent。

口径来源（只读）：
- `.trae/specs/expand-emotion-directions-171/spec.md` 的 ADDED Requirements：
  「动机派生情绪与方向选择」（(valence, arousal) 最近邻 + 类别先验 + top-k）、
  「判定与推理归 CX-S」（输入 state/episode/knob，输出情绪词/方向/强度/intent，
  带 `trace_id` / `config_version`）、「注入强度旋钮」（`c = c_max × knob^γ`，γ 默认 2.0，
  每层 `c_max`、全局上限、变化率限制，0 档不注入，shadow 只影响影子，归零立即 0）、
  「说话者区分」「旧三对兼容」；
- `data/generated/emotion171/catalog.json`：106 词目录（`dir_id` / `label_zh` / `category` /
  `dir_slot` / `valence` / `arousal` / `status` / `prior`），**只读输入**，本模块不改写；
- `data/generated/emotion171/directions_12.npz`（若存在）：方向向量来源，经 `directions`
  入参注入为 `direction_ref`；来源缺失/缺词一律 `unavailable` + 原因，不伪造；
- `cx_serve/affect.py`（T7 预检）：本模块只产出 `intent` 形状的 dict，A10 / binding / 端点
  装配仍由 T7 负责；
- `public/schema/motivation_v2_ext.schema.json#/definitions/intent`：`intent` 必填字段口径；
- CX-O `server/autonomy/core/affect/dynamics.py`（T6a）：`DynamicsState.needs` 的消费口径。
  本模块**只吃普通 mapping**（`{need_id: value}` 或带 `.needs` / `.values` 的对象），
  不 import CX-O —— 符合「判定在 CX-S、CX-O 不跑判定模型」。

边界（写死）：
- **纯函数、无 HTTP**：`decide` 不读 wall clock（时间只来自 `knob.elapsed_s`）、不写盘、
  不发网络请求；同输入（含显式 `trace_id`）逐字段相同。
- **不新增错误码**：旋钮/配置被拒一律抛 :class:`KnobRejection`，其 `code` 仅本模块内部词
  （`knob_out_of_range` / `knob_rate_limited` / `c_max_above_max` / `gamma_invalid` /
  `top_k_invalid`），HTTP 层映射 422，**不写入** `errors.md`。
- **未标定方向**：`status != "calibrated"` 时仍给出可解释的词（T6c 需要三组对照），但输出
  `injectable=false` + `unavailable="direction_uncalibrated"`；`config.require_calibrated=True`
  时直接降级为 unavailable（AC-10 的预检口径）。
- **「奶茶」**（`category="special"`）语义未定（spec Open Questions 2），默认排除出情绪选择。
- `intent.direction_selection.directions[].dir_slot` 取值 0–105：现行
  `motivation_v2_ext.schema.json#/definitions/directionChoice` 已放宽到 `0..255`
  （槽位上限 256 = 引擎 `kMaxDirs`，旧 16 槽仅作兼容路径），故本模块按目录输出真实
  `dir_slot`，不在此处截断。
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------
#: 仓库根（AGENTS.md §三-1：禁止相对路径与 `..` 逃逸）
ROOT = Path(__file__).resolve().parents[1]

#: 情绪方向目录默认路径（只读输入）
DEFAULT_CATALOG_PATH = ROOT / "data" / "generated" / "emotion171" / "catalog.json"

#: 判定服务规则版本（写入 `config_version`，与目录版本正交）
DECISION_VERSION = "emotion-decision-v1.0.0-draft"

#: 旋钮映射规则版本
KNOB_VERSION = "emotion-intensity-knob-v1.0.0-draft"

#: 方向槽位硬上限（spec「槽位扩展」：`kMaxDirs` 16 → 256）
MAX_DIR_SLOTS = 256

#: `c_max` 缺省与硬上限（spec Open Question 9 建议 0.3；本模块不允许静默超限）
DEFAULT_C_MAX = 0.3
MAX_C_MAX = 1.0

#: 非线性指数 γ（默认 2.0：低档更理性）
DEFAULT_GAMMA = 2.0
MIN_GAMMA = 0.1
MAX_GAMMA = 10.0

#: 变化率上限缺省（与 `motivation_v2_config.schema.json#intent_max_delta_per_min` 同口径）
DEFAULT_MAX_DELTA_PER_MIN = 0.5

#: intent TTL（`motivation_v2_ext.schema.json#intent.ttl_s` 上限 30s）
DEFAULT_INTENT_TTL_S = 30.0
MAX_INTENT_TTL_S = 30.0

#: top-k 缺省与上限（spec：默认 1，可配 2）
DEFAULT_TOP_K = 1
MAX_TOP_K = 2

#: 「奶茶」类别（语义未定，默认不参与情绪词选择）
SPECIAL_CATEGORY = "special"

#: 旧三对轴（`cx_steer/affect.py::POLARITY_AXES` 同口径）
LEGACY_AXES: tuple[str, ...] = ("valence", "calm", "focus")

#: 旧三对 → (正向 dir_id, 负向 dir_id)
LEGACY_DIRS: Mapping[str, tuple[str, str]] = {
    "valence": ("valence_pos", "valence_neg"),
    "calm": ("calm_pos", "calm_neg"),
    "focus": ("focus_pos", "focus_neg"),
}

#: 八维 need 的缺省设定点（与 T6a `_PRESET_NEEDS` 同值；CX-S 不 import CX-O，故在此登记）
DEFAULT_NEED_SETPOINTS: Mapping[str, float] = {
    "curiosity": 0.20,
    "social_need": 0.20,
    "creative_drive": 0.20,
    "fatigue": 0.02,
    "belonging": 0.20,
    "competence": 0.20,
    "autonomy": 0.20,
    "safety": 0.80,
}

#: need 取值域（`needsCatalog` unitInterval 同口径）
DEFAULT_NEED_LO = 0.02
DEFAULT_NEED_HI = 1.0

#: 判定服务的缺省配置（全部可被 `config` 覆盖，禁止业务代码硬编码）
DEFAULT_CONFIG: Mapping[str, Any] = {
    "episode_weight": 0.85,
    "needs_weight": 0.15,
    "intensity_valence_weight": 0.55,
    "intensity_arousal_weight": 0.45,
    "distance_norm": 0.75,
    "prior_bonus": 0.02,
    "category_bonus": 0.05,
    "top_k": DEFAULT_TOP_K,
    "gamma": DEFAULT_GAMMA,
    "c_max": DEFAULT_C_MAX,
    "global_c_max": MAX_C_MAX,
    "layer_c_max": {},
    "max_delta_per_min": DEFAULT_MAX_DELTA_PER_MIN,
    "other_emotion_weight": 0.15,
    "exclude_special": True,
    "exclude_categories": (),
    "legacy_enabled": False,
    "legacy_axes": (),
    "legacy_weight": 0.5,
    "legacy_valence_threshold": 0.15,
    "legacy_calm_arousal": 0.35,
    "legacy_tense_arousal": 0.75,
    "legacy_focus_control": 0.5,
    "legacy_dir_slots": {},
    "require_calibrated": False,
    "intent_ttl_s": DEFAULT_INTENT_TTL_S,
    "config_version": "",
}

#: 说话者取值：只有 `ai` / `self` / `assistant` 的 appraisal 直接进注入
SELF_SPEAKERS: frozenset[str] = frozenset({"ai", "self", "assistant"})

#: 判定结果类型别名（`decide` 的返回形状，键集见 :func:`decide` 文档）
Decision = dict[str, Any]

#: 旋钮生效档位（`policy.MODES` 同口径；本模块不改写档位，只决定"是否注入"）
KNOB_MODES: tuple[str, ...] = ("enabled", "shadow", "observe", "off")


class KnobRejection(ValueError):
    """旋钮/判定配置被拒（纯逻辑层错误，不是服务错误码）。

    Attributes:
        code: 内部词（`knob_out_of_range` / `knob_rate_limited` / `c_max_above_max` /
            `gamma_invalid` / `top_k_invalid` / `catalog_invalid`）。HTTP 层映射 422，
            **不得**写入 `errors.md` 的 38 码表。
        details: 审计用明细（不含原文/原图/密钥）。
    """

    def __init__(self, code: str, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = str(code)
        self.details: dict[str, Any] = dict(details or {})


# --------------------------------------------------------------------------
# 目录
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Direction:
    """目录中单个情绪方向（`catalog.json` 的一行，只读）。"""

    dir_id: str
    label_zh: str
    category: str
    dir_slot: int
    valence: float
    arousal: float
    status: str
    prior: bool
    layer: int

    @property
    def polarity(self) -> str:
        """由 valence 派生的极性（`positive` / `negative` / `none`）。"""
        if self.valence > 0.1:
            return "positive"
        if self.valence < -0.1:
            return "negative"
        return "none"

    def to_dict(self) -> dict[str, Any]:
        """目录行线路形态（与 `catalog.json` 同字段）。"""
        return {
            "dir_id": self.dir_id,
            "label_zh": self.label_zh,
            "category": self.category,
            "dir_slot": self.dir_slot,
            "valence": self.valence,
            "arousal": self.arousal,
            "status": self.status,
            "prior": self.prior,
            "layer": self.layer,
        }


@dataclass(frozen=True)
class EmotionCatalog:
    """情绪方向目录（106 词 / 14 类 + special；`sha256` 可复算）。"""

    catalog_version: str
    layer: int
    max_dirs: int
    directions: tuple[Direction, ...]
    sha256: str
    _by_id: Mapping[str, Direction] = field(default_factory=dict, repr=False)
    _categories: Mapping[str, tuple[Direction, ...]] = field(default_factory=dict, repr=False)

    def __len__(self) -> int:
        return len(self.directions)

    @property
    def categories(self) -> Mapping[str, tuple[Direction, ...]]:
        """`{category: 该类别全部方向}`（按 `dir_slot` 升序）。"""
        return self._categories

    def get(self, dir_id: str) -> Direction | None:
        """按 `dir_id` 取方向（未知即 None，不猜测）。"""
        return self._by_id.get(str(dir_id))

    def by_slot(self, dir_slot: int) -> Direction | None:
        """按 `dir_slot` 取方向（未知即 None）。"""
        for direction in self.directions:
            if direction.dir_slot == int(dir_slot):
                return direction
        return None

    def to_dict(self) -> dict[str, Any]:
        """目录快照（审计/回放用，不含向量本体）。"""
        return {
            "catalog_version": self.catalog_version,
            "layer": self.layer,
            "max_dirs": self.max_dirs,
            "sha256": self.sha256,
            "count": len(self.directions),
            "categories": sorted(self._categories),
        }


def catalog_from_mapping(raw: Mapping[str, Any]) -> EmotionCatalog:
    """把目录 JSON 装配为 :class:`EmotionCatalog`（逐字段校验，非法即拒）。

    Raises:
        KnobRejection: `catalog_invalid`（缺字段 / slot 重复或越界 / valence-arousal 越界）。
    """
    if not isinstance(raw, Mapping):
        raise KnobRejection("catalog_invalid", "catalog 必须是对象")
    rows = raw.get("directions")
    if not isinstance(rows, list) or not rows:
        raise KnobRejection("catalog_invalid", "catalog.directions 必须是非空数组")
    layer = int(raw.get("layer") or 0)
    max_dirs = int(raw.get("max_dirs") or MAX_DIR_SLOTS)
    if not 0 < max_dirs <= MAX_DIR_SLOTS:
        raise KnobRejection(
            "catalog_invalid",
            f"catalog.max_dirs={max_dirs} 必须落在 (0, {MAX_DIR_SLOTS}]",
            details={"max_dirs": max_dirs},
        )
    directions: list[Direction] = []
    seen_slots: dict[int, str] = {}
    seen_ids: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise KnobRejection("catalog_invalid", f"directions[{index}] 必须是对象")
        dir_id = str(row.get("dir_id") or "")
        label = str(row.get("label_zh") or "")
        category = str(row.get("category") or "")
        if not dir_id or not label or not category:
            raise KnobRejection(
                "catalog_invalid",
                f"directions[{index}] 缺 dir_id / label_zh / category",
                details={"index": index},
            )
        if dir_id in seen_ids:
            raise KnobRejection("catalog_invalid", f"dir_id 重复: {dir_id}", details={"dir_id": dir_id})
        slot = _number(row.get("dir_slot"), f"directions[{index}].dir_slot")
        if slot != int(slot):
            raise KnobRejection("catalog_invalid", f"directions[{index}].dir_slot 必须是整数")
        slot_int = int(slot)
        if not 0 <= slot_int < max_dirs:
            raise KnobRejection(
                "catalog_invalid",
                f"directions[{index}].dir_slot={slot_int} 越界 [0, {max_dirs})",
                details={"dir_id": dir_id, "dir_slot": slot_int},
            )
        if slot_int in seen_slots:
            raise KnobRejection(
                "catalog_invalid",
                f"dir_slot 重复: {slot_int}（{seen_slots[slot_int]} / {dir_id}）",
                details={"dir_slot": slot_int},
            )
        valence = _number(row.get("valence"), f"directions[{index}].valence")
        arousal = _number(row.get("arousal"), f"directions[{index}].arousal")
        if not -1.0 <= valence <= 1.0:
            raise KnobRejection("catalog_invalid", f"{dir_id}.valence={valence} 越界 [-1, 1]")
        if not 0.0 <= arousal <= 1.0:
            raise KnobRejection("catalog_invalid", f"{dir_id}.arousal={arousal} 越界 [0, 1]")
        seen_slots[slot_int] = dir_id
        seen_ids.add(dir_id)
        directions.append(
            Direction(
                dir_id=dir_id,
                label_zh=label,
                category=category,
                dir_slot=slot_int,
                valence=valence,
                arousal=arousal,
                status=str(row.get("status") or "draft"),
                prior=bool(row.get("prior", False)),
                layer=int(row.get("layer") or layer),
            )
        )
    directions.sort(key=lambda item: item.dir_slot)
    ordered = tuple(directions)
    categories: dict[str, tuple[Direction, ...]] = {}
    for direction in ordered:
        categories[direction.category] = (*categories.get(direction.category, ()), direction)
    return EmotionCatalog(
        catalog_version=str(raw.get("catalog_version") or "unknown"),
        layer=layer,
        max_dirs=max_dirs,
        directions=ordered,
        sha256=_catalog_sha256(ordered),
        _by_id={item.dir_id: item for item in ordered},
        _categories=categories,
    )


def load_catalog(path: str | Path | None = None) -> EmotionCatalog:
    """从 JSON 文件装载目录（缺省 :data:`DEFAULT_CATALOG_PATH`）。

    Raises:
        FileNotFoundError: 目录文件缺失（不静默回落到内置表）。
        KnobRejection: `catalog_invalid`。
    """
    target = Path(path) if path is not None else DEFAULT_CATALOG_PATH
    if not target.is_file():
        raise FileNotFoundError(f"情绪方向目录不存在: {target}")
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise KnobRejection("catalog_invalid", f"目录不是合法 JSON: {target}") from exc
    return catalog_from_mapping(raw)


def _catalog_sha256(directions: tuple[Direction, ...]) -> str:
    """目录指纹（只覆盖影响判定的字段，逐字节可复算）。"""
    material = [
        {
            "dir_id": item.dir_id,
            "label_zh": item.label_zh,
            "category": item.category,
            "dir_slot": item.dir_slot,
            "valence": item.valence,
            "arousal": item.arousal,
            "status": item.status,
            "prior": item.prior,
        }
        for item in directions
    ]
    payload = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _coerce_catalog(catalog: EmotionCatalog | Mapping[str, Any] | None) -> EmotionCatalog:
    """把 `EmotionCatalog` / 目录 mapping / None 统一为目录对象（None 走默认文件）。"""
    if isinstance(catalog, EmotionCatalog):
        return catalog
    if isinstance(catalog, Mapping):
        return catalog_from_mapping(catalog)
    return load_catalog()


# --------------------------------------------------------------------------
# 配置
# --------------------------------------------------------------------------
def _config(config: Mapping[str, Any] | None) -> dict[str, Any]:
    """合并缺省配置并校验（非法即 `KnobRejection`，不做静默纠正）。"""
    cfg = dict(DEFAULT_CONFIG)
    if config:
        if not isinstance(config, Mapping):
            raise KnobRejection("knob_out_of_range", "config 必须是映射")
        cfg.update(dict(config))
    top_k = cfg.get("top_k")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= MAX_TOP_K:
        raise KnobRejection(
            "top_k_invalid",
            f"top_k 必须是 1..{MAX_TOP_K} 的整数，实际 {top_k!r}",
            details={"top_k": top_k},
        )
    for name in (
        "episode_weight",
        "needs_weight",
        "intensity_valence_weight",
        "intensity_arousal_weight",
        "distance_norm",
        "prior_bonus",
        "category_bonus",
        "other_emotion_weight",
        "legacy_weight",
    ):
        cfg[name] = _number(cfg.get(name), name)
    if cfg["distance_norm"] <= 0:
        raise KnobRejection("knob_out_of_range", "distance_norm 必须大于 0")
    ttl = _number(cfg.get("intent_ttl_s"), "intent_ttl_s")
    if not 0 < ttl <= MAX_INTENT_TTL_S:
        raise KnobRejection(
            "knob_out_of_range",
            f"intent_ttl_s={ttl} 必须落在 (0, {MAX_INTENT_TTL_S}]",
            details={"intent_ttl_s": ttl},
        )
    cfg["intent_ttl_s"] = ttl
    cfg["legacy_enabled"] = bool(cfg.get("legacy_enabled"))
    axes = tuple(cfg.get("legacy_axes") or ())
    if cfg["legacy_enabled"] and not axes:
        # `legacy_enabled=true` 且未显式列轴 = 旧三对全部共存
        axes = LEGACY_AXES
    unknown = [axis for axis in axes if axis not in LEGACY_AXES]
    if unknown:
        raise KnobRejection(
            "knob_out_of_range",
            f"legacy_axes 含未知轴 {unknown}，可选 {list(LEGACY_AXES)}",
            details={"legacy_axes": list(axes)},
        )
    cfg["legacy_axes"] = axes
    cfg["exclude_categories"] = tuple(str(item) for item in (cfg.get("exclude_categories") or ()))
    layer_table: dict[int, float] = {}
    for layer, value in dict(cfg.get("layer_c_max") or {}).items():
        layer_table[int(layer)] = _validate_c_max(value, f"layer_c_max[{layer}]")
    cfg["layer_c_max"] = layer_table
    cfg["legacy_dir_slots"] = dict(cfg.get("legacy_dir_slots") or {})
    cfg["need_setpoints"] = {
        str(need_id): _number(value, f"need_setpoints[{need_id}]")
        for need_id, value in dict(cfg.get("need_setpoints") or {}).items()
    }
    cfg["require_calibrated"] = bool(cfg.get("require_calibrated"))
    cfg["exclude_special"] = bool(cfg.get("exclude_special"))
    cfg["top_k"] = int(top_k)
    return cfg


def _config_version(cfg: Mapping[str, Any], catalog: EmotionCatalog) -> str:
    """`config_version`：显式配置优先，否则由服务版本 + 目录版本派生。"""
    explicit = str(cfg.get("config_version") or "")
    if explicit:
        return explicit
    return f"{DECISION_VERSION}+{catalog.catalog_version}"


# --------------------------------------------------------------------------
# 强度旋钮（c = c_max × knob^γ）
# --------------------------------------------------------------------------
def coefficient(intensity: float, *, c_max: float = DEFAULT_C_MAX, gamma: float = DEFAULT_GAMMA) -> float:
    """纯函数：`c = c_max × knob^γ`（0 档恒 0；参数越界即拒）。

    Raises:
        KnobRejection: `knob_out_of_range` / `gamma_invalid`。
    """
    knob = _number(intensity, "emotion_intensity")
    if not 0.0 <= knob <= 1.0:
        raise KnobRejection(
            "knob_out_of_range",
            f"emotion_intensity 必须落在 [0, 1]，实际 {knob}",
            details={"emotion_intensity": knob},
        )
    exponent = _number(gamma, "gamma")
    if not MIN_GAMMA <= exponent <= MAX_GAMMA:
        raise KnobRejection(
            "gamma_invalid",
            f"gamma 必须落在 [{MIN_GAMMA}, {MAX_GAMMA}]，实际 {exponent}",
            details={"gamma": exponent},
        )
    ceiling = _validate_c_max(c_max, "c_max")
    if knob <= 0.0:
        return 0.0
    return ceiling * (knob ** exponent)


def resolve_knob(
    knob: float | int | Mapping[str, Any] | None = None,
    *,
    layer: int | None = None,
    config: Mapping[str, Any] | None = None,
    trace_id: str = "",
) -> dict[str, Any]:
    """解析旋钮输入并算出本轮 `c`（纯函数，不做任何 I/O）。

    Args:
        knob: `float`（只看 `emotion_intensity`）或映射；映射键：`emotion_intensity` /
            `intensity` / `knob`（三选一）、`c_max`、`gamma`、`layer`、`layer_c_max`、
            `global_c_max`、`mode`（:data:`KNOB_MODES`）、`zeroed`（一键理性）、
            `previous` + `elapsed_s` + `max_delta_per_min`（变化率限制，缺 `elapsed_s`
            时按 60s 计）。
        layer: 缺省层号（`knob.layer` 优先）。
        config: 判定配置（提供 `c_max` / `gamma` / `layer_c_max` / `global_c_max` /
            `max_delta_per_min` 的缺省值）。
        trace_id: 调用链标识（原样写入审计字段，不参与 `c` 计算）。

    Returns:
        `{emotion_intensity, c_max, c_max_effective, gamma, layer, mode, zeroed, shadow,
        c, inject, previous, rate_limit_applied, knob_version, config_version, trace_id}`。

    Raises:
        KnobRejection: `knob_out_of_range`（越界 NaN）、`knob_rate_limited`（变化过快）、
            `c_max_above_max`（`c_max` / `global_c_max` / 层 `c_max` 超过硬上限）、`gamma_invalid`。
    """
    cfg = _config(config)
    data = _knob_mapping(knob)
    raw = data.get("emotion_intensity", data.get("intensity", data.get("knob")))
    intensity = 0.0 if raw is None else _number(raw, "emotion_intensity")
    if not 0.0 <= intensity <= 1.0:
        raise KnobRejection(
            "knob_out_of_range",
            f"emotion_intensity 必须落在 [0, 1]，实际 {intensity}",
            details={"emotion_intensity": intensity},
        )
    gamma = _number(data.get("gamma", cfg["gamma"]), "gamma")
    if not MIN_GAMMA <= gamma <= MAX_GAMMA:
        raise KnobRejection(
            "gamma_invalid",
            f"gamma 必须落在 [{MIN_GAMMA}, {MAX_GAMMA}]，实际 {gamma}",
            details={"gamma": gamma},
        )
    base_c_max = _validate_c_max(data.get("c_max", cfg["c_max"]), "c_max")
    global_c_max = _validate_c_max(data.get("global_c_max", cfg["global_c_max"]), "global_c_max")
    layer_table = dict(cfg["layer_c_max"])
    layer_table.update(dict(data.get("layer_c_max") or {}))
    raw_layer = data.get("layer", layer)
    layer_no = -1 if raw_layer is None else int(_number(raw_layer, "layer"))
    layer_c_max = layer_table.get(layer_no)
    ceiling = min(base_c_max, global_c_max)
    if layer_c_max is not None:
        ceiling = min(ceiling, _validate_c_max(layer_c_max, f"layer_c_max[{layer_no}]"))

    mode = str(data.get("mode") or "enabled")
    if mode not in KNOB_MODES:
        raise KnobRejection(
            "knob_out_of_range",
            f"mode 必须是 {list(KNOB_MODES)} 之一，实际 {mode!r}",
            details={"mode": mode},
        )
    zeroed = bool(data.get("zeroed", False))
    previous = data.get("previous")
    rate_limit_applied = False
    if previous is not None:
        prev = _number(previous, "previous")
        elapsed = _number(data.get("elapsed_s", 60.0), "elapsed_s")
        limit = _number(data.get("max_delta_per_min", cfg["max_delta_per_min"]), "max_delta_per_min")
        if elapsed < 0:
            raise KnobRejection("knob_out_of_range", f"elapsed_s 必须非负，实际 {elapsed}")
        allowed = limit * elapsed / 60.0
        delta = abs(intensity - prev)
        if delta > allowed + 1e-12:
            raise KnobRejection(
                "knob_rate_limited",
                f"旋钮变化 {delta:.4f} 超过 {elapsed:.1f}s 内允许的 {allowed:.4f}"
                f"（max_delta_per_min={limit}）",
                details={"previous": prev, "requested": intensity, "allowed": allowed,
                         "elapsed_s": elapsed},
            )
        rate_limit_applied = True

    c = 0.0 if zeroed else coefficient(intensity, c_max=ceiling, gamma=gamma)
    shadow = mode == "shadow"
    return {
        "emotion_intensity": intensity,
        "c_max": base_c_max,
        "c_max_effective": ceiling,
        "gamma": gamma,
        "layer": layer_no,
        "mode": mode,
        "zeroed": zeroed,
        "shadow": shadow,
        "c": c,
        "inject": bool(c > 0.0 and mode == "enabled" and not zeroed),
        "previous": None if previous is None else _number(previous, "previous"),
        "rate_limit_applied": rate_limit_applied,
        "knob_version": KNOB_VERSION,
        "config_version": str(cfg.get("config_version") or f"{KNOB_VERSION}+{DECISION_VERSION}"),
        "trace_id": str(trace_id or ""),
    }


def knob_audit_fields(knob: Mapping[str, Any] | None) -> dict[str, Any]:
    """旋钮审计最小字段集（spec「注入强度旋钮」：`knob / c / c_max / gamma / config_version / trace_id`）。

    缺失字段一律 `None`（不伪造 0），供 precheck / API 原样落审计行。
    """
    info = dict(knob or {})
    return {
        "knob": info.get("emotion_intensity"),
        "c": info.get("c"),
        "c_max": info.get("c_max_effective"),
        "gamma": info.get("gamma"),
        "config_version": info.get("config_version"),
        "trace_id": str(info.get("trace_id") or ""),
    }


def _knob_mapping(knob: float | int | Mapping[str, Any] | None) -> dict[str, Any]:
    """把旋钮入参归一为映射（`None` = 0 档理性）。"""
    if knob is None:
        return {}
    if isinstance(knob, Mapping):
        return dict(knob)
    if isinstance(knob, bool):
        raise KnobRejection("knob_out_of_range", "knob 不得为布尔值")
    if isinstance(knob, (int, float)):
        return {"emotion_intensity": float(knob)}
    raise KnobRejection("knob_out_of_range", f"knob 类型不受支持: {type(knob).__name__}")


def _validate_c_max(value: Any, label: str) -> float:
    """`c_max` 校验：有限、非负、不超过硬上限（超限即拒，不就近截断）。"""
    number = _number(value, label)
    if number < 0.0:
        raise KnobRejection(
            "knob_out_of_range", f"{label} 必须非负，实际 {number}", details={"field": label}
        )
    if number > MAX_C_MAX:
        raise KnobRejection(
            "c_max_above_max",
            f"{label}={number} 超过全局硬上限 {MAX_C_MAX}",
            details={"field": label, "value": number, "max": MAX_C_MAX},
        )
    return number


# --------------------------------------------------------------------------
# 判定
# --------------------------------------------------------------------------
def _ref_of(value: Any, dir_id: str) -> str | None:
    """把一条方向来源条目归一为 `direction_ref` 字符串（不可解析返回 None）。"""
    if isinstance(value, str):
        return value or None
    if isinstance(value, Mapping):
        for key in ("direction_ref", "vector_ref", "ref"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate:
                return candidate
        for key in ("path", "file"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate:
                return candidate if "#" in candidate else f"{candidate}#{dir_id}"
    return None


def _direction_refs(
    directions: Mapping[str, Any] | str | Path | None,
) -> tuple[dict[str, str] | None, str | None]:
    """解析方向向量来源 → `({dir_id: direction_ref}, 不可用原因)`。

    - `None` → `(None, None)`：未提供来源，调用方回落到目录 `dir_id`；
    - `{dir_id: ref}` 映射 → 逐条归一；空表 / 全不可解析 → `direction_ref_unavailable`；
    - `.npz` 路径 → 以成员名为 `dir_id`、`"<path>#<key>"` 为引用；文件缺失 /
      不可读 / 空表分别返回 `direction_source_missing` / `direction_source_unreadable` /
      `direction_source_empty`（**不得**伪造引用）。
    """
    if directions is None:
        return None, None
    if isinstance(directions, Mapping):
        refs: dict[str, str] = {}
        for dir_id, value in directions.items():
            ref = _ref_of(value, str(dir_id))
            if ref is not None:
                refs[str(dir_id)] = ref
        return (refs, None if refs else "direction_ref_unavailable")
    if isinstance(directions, (str, Path)):
        path = Path(directions)
        if not path.is_file():
            return None, "direction_source_missing"
        try:
            import numpy as np  # 惰性导入：纯判定路径不依赖 numpy

            with np.load(path, allow_pickle=False) as data:
                keys = [str(key) for key in data.files]
        except (OSError, ValueError, ImportError):
            return None, "direction_source_unreadable"
        if not keys:
            return None, "direction_source_empty"
        return {key: f"{path.as_posix()}#{key}" for key in sorted(keys)}, None
    return None, "direction_source_invalid"


def decide(
    state: Mapping[str, float] | Any | None,
    episode: Mapping[str, Any] | None,
    knob: float | int | Mapping[str, Any] | None = None,
    catalog: EmotionCatalog | Mapping[str, Any] | None = None,
    directions: Mapping[str, Any] | str | Path | None = None,
    *,
    context: Mapping[str, Any] | None = None,
    config: Mapping[str, Any] | None = None,
) -> Decision:
    """把动力学状态 + appraisal + 旋钮判定为一个情绪方向与 `intent`（纯函数）。

    Args:
        state: 动力学状态。支持三种形状：
            `{need_id: value}`（旧形状，按 AI 自身处理）、带 `.needs` / `.values` 的对象、
            或显式分说话者的 `{"self_<need>": v, "user_valence": v, "user_arousal": v,
            "user_confidence": c}`。**只有 `self_*` / 无前缀 need 进方向选择**；
            `user_*` 只作 appraisal 输入并标 `user_emotion_confidence`。
        episode: `episode` 形状的只读快照（`valence` / `arousal` / `confidence` /
            `episode_id` / `speaker` / `other_emotion` / `self_emotion`）。
        knob: 强度旋钮（语义见 :func:`resolve_knob`）。
        catalog: 目录对象 / 目录 JSON mapping / None（None 走默认目录文件）。
        directions: 方向向量来源（`directions_12.npz` / `{dir_id: ref}` 映射 / None）。
            提供后 `direction_ref` 指向该来源内的条目；**未提供时缺省为目录 `dir_id`**
            （不伪造向量）；来源存在但缺该词 → `unavailable="direction_ref_unavailable"`。
        context: 调用上下文（`cxo_agent_id` / `state_version` / `intent_id` /
            `intent_version` / `trace_id` / `episode_id`）。
        config: 判定配置（见 :data:`DEFAULT_CONFIG`；`legacy_enabled=True` 时旧三对共存）。

    Returns:
        `Decision`（dict）：必含 `emotion_word` / `dir_slot` / `direction_ref` /
        `intensity` / `confidence` / `rule_id` / `trace_id` / `config_version`，
        另含 `dir_id` / `valence` / `arousal` / `c` / `candidates` / `intent` /
        `legacy` / `unavailable` / `user_emotion_confidence` 等审计字段；
        `intent` 逐字段对齐 `motivation_v2_ext.schema.json#/definitions/intent`
        （`trace_id` / `config_version` 放在顶层，不污染 intent 的 `additionalProperties:false`）。

    Raises:
        KnobRejection: 旋钮/配置/目录非法。
    """
    cfg = _config(config)
    cat = _coerce_catalog(catalog)
    episode_map = dict(episode or {})
    ctx = dict(context or {})
    trace_id = str(ctx.get("trace_id") or uuid.uuid4().hex)
    config_version = _config_version(cfg, cat)

    values, user_state = _split_state(state)
    split = _speaker_split(episode_map, cfg, user_state=user_state)
    needs_valence, needs_arousal = _needs_affect(values, cfg)
    valence, arousal = _blend(split, needs_valence, needs_arousal, cfg, has_state=bool(values))
    intensity = _intensity(valence, arousal, cfg)

    knob_info = resolve_knob(knob, layer=cat.layer, config=cfg, trace_id=trace_id)
    knob_info["config_version"] = config_version

    ranked = _rank(valence, arousal, cat, cfg)
    limit = cfg["top_k"]
    if cfg["require_calibrated"]:
        calibratable = [row for row in ranked if row["status"] == "calibrated"]
        ranked = calibratable
        unavailable = None if calibratable else "direction_uncalibrated"
    else:
        unavailable = None
    if not ranked:
        unavailable = unavailable or "no_direction_available"

    top = ranked[:limit]
    _assign_weights(top, intensity)
    top_word = top[0] if top else None
    confidence = _confidence(top_word, cfg) if top_word else 0.0

    refs, refs_unavailable = _direction_refs(directions)
    if top_word is None:
        direction_ref = None
    elif refs is not None:
        direction_ref = refs.get(top_word["dir_id"])
        if direction_ref is None:
            unavailable = unavailable or "direction_ref_unavailable"
    elif refs_unavailable:
        # 提供了方向来源但不可用：不伪造引用
        direction_ref = None
        unavailable = unavailable or refs_unavailable
    else:
        # 未提供向量来源：引用目录条目（不伪造向量 / 不声称已标定）
        direction_ref = top_word["dir_id"]

    legacy = _legacy_rows(valence, arousal, episode_map, cfg, intensity)
    intensity_value = intensity if top_word else 0.0
    injectable = bool(top_word) and unavailable is None
    inject = bool(injectable and knob_info["inject"] and intensity_value > 0.0)

    decision: Decision = {
        "emotion_word": None if top_word is None else top_word["label_zh"],
        "dir_id": None if top_word is None else top_word["dir_id"],
        "dir_slot": None if top_word is None else top_word["dir_slot"],
        "direction_ref": direction_ref,
        "valence": round(valence, 6),
        "arousal": round(arousal, 6),
        "intensity": round(intensity_value, 6),
        "c": knob_info["c"],
        "intent": _build_intent(
            rows=top,
            legacy=legacy,
            cfg=cfg,
            meta=_meta(ctx, episode_map, trace_id),
            confidence=confidence,
        ),
        # ---- 以下为审计/接线用的附加字段（不进入 intent） ----
        "category": None if top_word is None else top_word["category"],
        "polarity": "none" if top_word is None else top_word["polarity"],
        "confidence": round(confidence, 6),
        "candidates": [
            {
                "dir_id": row["dir_id"],
                "label_zh": row["label_zh"],
                "category": row["category"],
                "dir_slot": row["dir_slot"],
                "direction_ref": (
                    refs.get(row["dir_id"]) if refs is not None
                    else (None if refs_unavailable else row["dir_id"])
                ),
                "valence": row["valence"],
                "arousal": row["arousal"],
                "status": row["status"],
                "distance": round(row["distance"], 6),
                "weight": row["weight"],
            }
            for row in top
        ],
        "legacy": [dict(row) for row in legacy],
        "legacy_enabled": bool(cfg["legacy_enabled"]),
        "top_k": limit,
        "rule_id": _rule_id(top_word, cfg),
        "trace_id": trace_id,
        "config_version": config_version,
        "catalog_version": cat.catalog_version,
        "catalog_sha256": cat.sha256,
        "layer": cat.layer,
        "knob": knob_info,
        "inject": inject,
        "injectable": injectable,
        "calibration_status": None if top_word is None else top_word["status"],
        "shadow_only": bool(knob_info["shadow"]),
        "unavailable": unavailable,
        "speaker": split,
        "user_emotion_confidence": split["perceived_confidence"],
        "state_version": _meta(ctx, episode_map, trace_id)["state_version"],
        "needs": {need_id: round(value, 6) for need_id, value in sorted(values.items())},
        "user_state": {key: round(value, 6) for key, value in sorted(user_state.items())},
    }
    return decision



# --------------------------------------------------------------------------
# 内部：状态与 appraisal
# --------------------------------------------------------------------------
def _state_raw_mapping(state: Mapping[str, float] | Any | None) -> Mapping[str, Any]:
    """把动力学状态归一为原始 mapping（未知形状返回空表，不猜测）。"""
    if state is None:
        return {}
    if isinstance(state, Mapping):
        return state
    source = getattr(state, "needs", None)
    if not isinstance(source, Mapping):
        source = getattr(state, "values", None)
    return source if isinstance(source, Mapping) else {}


def _split_state(
    state: Mapping[str, float] | Any | None,
) -> tuple[dict[str, float], dict[str, float]]:
    """把状态拆成 `(AI 自身 needs, 用户观测)`——说话者区分的第一道闸。

    - `user_*` 键 → 用户观测（`valence` / `arousal` / `confidence`），**不进方向选择**；
    - `self_*` 键 → AI 自身 needs（去前缀）；
    - 无前缀键按 AI 自身处理（旧形状向后兼容）。
    """
    raw = _state_raw_mapping(state)
    needs: dict[str, float] = {}
    user: dict[str, float] = {}
    for key in sorted(raw):
        try:
            value = float(raw[key])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(value):
            continue
        name = str(key)
        if name.startswith("user_"):
            user[name[len("user_"):]] = value
        elif name.startswith("self_"):
            needs[name[len("self_"):]] = value
        else:
            needs[name] = value
    return needs, user


def _needs_affect(values: Mapping[str, float], cfg: Mapping[str, Any]) -> tuple[float, float]:
    """由 needs 偏差推 `(valence, arousal)`：低于设定点 = 需求被满足 = 正效价。"""
    if not values:
        return 0.0, 0.0
    setpoints = dict(DEFAULT_NEED_SETPOINTS)
    setpoints.update(dict(cfg.get("need_setpoints") or {}))
    span = DEFAULT_NEED_HI - DEFAULT_NEED_LO
    deviations: list[float] = []
    for need_id in sorted(setpoints):
        value = values.get(need_id)
        if value is None:
            continue
        deviation = (float(setpoints[need_id]) - _clamp(value, DEFAULT_NEED_LO, DEFAULT_NEED_HI)) / span
        deviations.append(deviation)
    if not deviations:
        return 0.0, 0.0
    mean = sum(deviations) / len(deviations)
    tension = sum(abs(item) for item in deviations) / len(deviations)
    valence = _clamp(2.0 * mean, -1.0, 1.0)
    arousal = _clamp(2.0 * tension, 0.0, 1.0)
    return valence, arousal


def _speaker_split(
    episode: Mapping[str, Any],
    cfg: Mapping[str, Any],
    *,
    user_state: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """区分「AI 自身情绪」与「用户情绪」：后者只按置信度折算进 appraisal，不进注入源。

    `episode.speaker` 缺省按 `ai`（向后兼容旧 episode 形状）；`speaker="user"` 时
    episode 的 valence/arousal 视为**用户**情绪，AI 自身取值只来自 `self_emotion`。
    `state.user_*`（已由 :func:`_split_state` 拆出）优先级高于 episode 的他人情绪字段，
    其置信度写入 `user_emotion_confidence`。
    """
    speaker = str(episode.get("speaker") or episode.get("source_speaker") or "ai").lower()
    is_self = speaker in SELF_SPEAKERS
    if is_self:
        own_valence = _clamp(_episode_number(episode.get("valence"), "episode.valence"), -1.0, 1.0)
        own_arousal = _clamp(_episode_number(episode.get("arousal"), "episode.arousal"), 0.0, 1.0)
        other_raw: Any = episode.get("other_emotion") or episode.get("user_emotion") or {}
        other_conf = other_raw.get("confidence", episode.get("other_confidence")) if isinstance(
            other_raw, Mapping
        ) else None
    else:
        self_raw: Any = episode.get("self_emotion") or {}
        own_valence = _clamp(
            _episode_number(self_raw.get("valence") if isinstance(self_raw, Mapping) else None,
                            "self_emotion.valence"),
            -1.0,
            1.0,
        )
        own_arousal = _clamp(
            _episode_number(self_raw.get("arousal") if isinstance(self_raw, Mapping) else None,
                            "self_emotion.arousal"),
            0.0,
            1.0,
        )
        other_raw = {"valence": episode.get("valence"), "arousal": episode.get("arousal")}
        other_conf = episode.get("confidence")
    if user_state:
        # 显式 state.user_* 覆盖 episode 的他人情绪（仅作 appraisal 输入）
        other_raw = {
            "valence": user_state.get("valence"),
            "arousal": user_state.get("arousal"),
        }
        other_conf = user_state.get("confidence")
    perceived_valence = 0.0
    perceived_arousal = 0.0
    perceived_confidence = 0.0
    if isinstance(other_raw, Mapping) and other_raw:
        perceived_valence = _clamp(
            _episode_number(other_raw.get("valence"), "other.valence"), -1.0, 1.0
        )
        perceived_arousal = _clamp(
            _episode_number(other_raw.get("arousal"), "other.arousal"), 0.0, 1.0
        )
        perceived_confidence = _clamp(_episode_number(other_conf, "other.confidence"), 0.0, 1.0)
    applied = _clamp(cfg["other_emotion_weight"] * perceived_confidence, 0.0, 1.0)
    return {
        "speaker": "ai" if is_self else speaker,
        "own_valence": round(own_valence, 6),
        "own_arousal": round(own_arousal, 6),
        "perceived_valence": round(perceived_valence, 6),
        "perceived_arousal": round(perceived_arousal, 6),
        "perceived_confidence": round(perceived_confidence, 6),
        "user_emotion_confidence": round(perceived_confidence, 6),
        "applied_weight": round(applied, 6),
        "copied_user_emotion": False,
    }


def _blend(
    split: Mapping[str, Any],
    needs_valence: float,
    needs_arousal: float,
    cfg: Mapping[str, Any],
    *,
    has_state: bool,
) -> tuple[float, float]:
    """appraisal（含他人情绪折算）+ needs 两通道加权（权重按可用通道归一）。"""
    applied = float(split["applied_weight"])
    appraisal_valence = (1.0 - applied) * float(split["own_valence"]) + applied * float(
        split["perceived_valence"]
    )
    appraisal_arousal = (1.0 - applied) * float(split["own_arousal"]) + applied * float(
        split["perceived_arousal"]
    )
    channels: list[tuple[float, float, float]] = [
        (cfg["episode_weight"], appraisal_valence, appraisal_arousal)
    ]
    if has_state:
        channels.append((cfg["needs_weight"], needs_valence, needs_arousal))
    total = sum(weight for weight, _, _ in channels)
    if total <= 0:
        return 0.0, 0.0
    valence = sum(weight * value for weight, value, _ in channels) / total
    arousal = sum(weight * value for weight, _, value in channels) / total
    return _clamp(valence, -1.0, 1.0), _clamp(arousal, 0.0, 1.0)


def _intensity(valence: float, arousal: float, cfg: Mapping[str, Any]) -> float:
    """情绪强度：`|valence|` 与 `arousal` 的加权和（0..1）。"""
    value = cfg["intensity_valence_weight"] * abs(valence) + cfg["intensity_arousal_weight"] * arousal
    return _clamp(value, 0.0, 1.0)


# --------------------------------------------------------------------------
# 内部：词选择
# --------------------------------------------------------------------------
def _category_centroids(directions: tuple[Direction, ...]) -> dict[str, tuple[float, float]]:
    """类别重心（类别先验的第一阶段：先选类，再在类内选词）。"""
    buckets: dict[str, list[Direction]] = {}
    for direction in directions:
        buckets.setdefault(direction.category, []).append(direction)
    return {
        category: (
            sum(item.valence for item in members) / len(members),
            sum(item.arousal for item in members) / len(members),
        )
        for category, members in buckets.items()
    }


def _rank(
    valence: float,
    arousal: float,
    catalog: EmotionCatalog,
    cfg: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """最近邻 + 类别先验排序：`score = -欧氏距离 + 类别奖励 + prior 奖励`。"""
    excluded = set(cfg["exclude_categories"])
    if cfg["exclude_special"]:
        excluded.add(SPECIAL_CATEGORY)
    pool = tuple(item for item in catalog.directions if item.category not in excluded)
    if not pool:
        return []
    centroids = _category_centroids(pool)
    best_category = min(
        centroids,
        key=lambda category: (
            math.hypot(valence - centroids[category][0], arousal - centroids[category][1]),
            category,
        ),
    )
    rows: list[dict[str, Any]] = []
    for direction in pool:
        distance = math.hypot(valence - direction.valence, arousal - direction.arousal)
        bonus = cfg["category_bonus"] if direction.category == best_category else 0.0
        if direction.prior:
            bonus += cfg["prior_bonus"]
        rows.append(
            {
                "dir_id": direction.dir_id,
                "label_zh": direction.label_zh,
                "category": direction.category,
                "dir_slot": direction.dir_slot,
                "valence": direction.valence,
                "arousal": direction.arousal,
                "status": direction.status,
                "polarity": direction.polarity,
                "distance": distance,
                "score": -distance + bonus,
                "weight": 0.0,
            }
        )
    rows.sort(key=lambda row: (-row["score"], row["dir_slot"]))
    return rows


def _assign_weights(rows: list[dict[str, Any]], intensity: float) -> None:
    """按距离反比把情绪强度分配到 top-k（权重和 ≤ intensity ≤ 1）。"""
    if not rows:
        return
    shares = [1.0 / (row["distance"] + 0.05) for row in rows]
    total = sum(shares) or 1.0
    for row, share in zip(rows, shares):
        row["weight"] = round(_clamp(intensity * share / total, 0.0, 1.0), 6)


def _confidence(row: Mapping[str, Any] | None, cfg: Mapping[str, Any]) -> float:
    """命中置信度：距最近邻越近越高（`distance_norm` 处为 0）。"""
    if row is None:
        return 0.0
    return _clamp(1.0 - float(row["distance"]) / cfg["distance_norm"], 0.0, 1.0)


def _rule_id(row: Mapping[str, Any] | None, cfg: Mapping[str, Any]) -> str:
    """可复现的规则 id（`category` + `top_k` 口径，不含随机量）。"""
    if row is None:
        return "emotion.none"
    return f"emotion.nearest.{row['category']}.top{cfg['top_k']}"


def _legacy_rows(
    valence: float,
    arousal: float,
    episode: Mapping[str, Any],
    cfg: Mapping[str, Any],
    intensity: float,
) -> list[dict[str, Any]]:
    """旧三对（valence/calm/focus）共存：按轴阈值追加为次级候选。"""
    rows: list[dict[str, Any]] = []
    weight = round(_clamp(cfg["legacy_weight"] * intensity, 0.0, 1.0), 6)
    slots = cfg["legacy_dir_slots"]
    for axis in cfg["legacy_axes"]:
        positive, negative = LEGACY_DIRS[axis]
        chosen: tuple[str, str] | None = None
        if axis == "valence":
            if valence >= cfg["legacy_valence_threshold"]:
                chosen = (positive, "positive")
            elif valence <= -cfg["legacy_valence_threshold"]:
                chosen = (negative, "negative")
        elif axis == "calm":
            if arousal <= cfg["legacy_calm_arousal"]:
                chosen = (positive, "positive")
            elif arousal >= cfg["legacy_tense_arousal"]:
                chosen = (negative, "negative")
        else:
            control = _clamp(
                _episode_number(episode.get("control"), "episode.control"), 0.0, 1.0
            )
            if control >= cfg["legacy_focus_control"]:
                chosen = (positive, "positive")
            elif control <= 1.0 - cfg["legacy_focus_control"]:
                chosen = (negative, "negative")
        if chosen is None:
            continue
        entry: dict[str, Any] = {"dir_id": chosen[0], "axis": axis, "polarity": chosen[1], "weight": weight}
        slot = slots.get(chosen[0])
        if slot is not None:
            entry["dir_slot"] = int(slot)
        rows.append(entry)
    return rows


# --------------------------------------------------------------------------
# 内部：intent
# --------------------------------------------------------------------------
def _meta(ctx: Mapping[str, Any], episode: Mapping[str, Any], trace_id: str) -> dict[str, Any]:
    """组装 intent 的身份字段（缺省值写死，避免 schema 必填项为空）。"""
    intent_version = ctx.get("intent_version", 1)
    if isinstance(intent_version, bool) or not isinstance(intent_version, int) or intent_version < 1:
        raise KnobRejection(
            "knob_out_of_range",
            f"intent_version 必须是 ≥1 的整数，实际 {intent_version!r}",
            details={"field": "intent_version"},
        )
    state_version = ctx.get("state_version", episode.get("state_version") or 0)
    if isinstance(state_version, bool) or not isinstance(state_version, int) or state_version < 0:
        raise KnobRejection(
            "knob_out_of_range",
            f"state_version 必须是非负整数，实际 {state_version!r}",
            details={"field": "state_version"},
        )
    return {
        "intent_id": str(ctx.get("intent_id") or f"intent-{trace_id}"),
        "intent_version": int(intent_version),
        "state_version": int(state_version),
        "cxo_agent_id": str(ctx.get("cxo_agent_id") or "cxo-unknown"),
        "episode_id": ctx.get("episode_id", episode.get("episode_id")),
        "trace_id": trace_id,
    }


def _build_intent(
    *,
    rows: list[dict[str, Any]],
    legacy: list[dict[str, Any]],
    cfg: Mapping[str, Any],
    meta: Mapping[str, Any],
    confidence: float,
) -> dict[str, Any]:
    """`intent` 线路形态（`motivation_v2_ext.schema.json#/definitions/intent`）。"""
    directions: list[dict[str, Any]] = []
    for row in rows:
        directions.append(
            {
                "dir_id": row["dir_id"],
                "dir_slot": row["dir_slot"],
                "polarity": row["polarity"],
                "weight": row["weight"],
            }
        )
    for row in legacy:
        entry: dict[str, Any] = {
            "dir_id": row["dir_id"],
            "polarity": row["polarity"],
            "weight": row["weight"],
        }
        if "dir_slot" in row:
            entry["dir_slot"] = row["dir_slot"]
        directions.append(entry)
    return {
        "intent_id": meta["intent_id"],
        "intent_version": meta["intent_version"],
        "state_version": meta["state_version"],
        "cxo_agent_id": meta["cxo_agent_id"],
        "episode_id": meta["episode_id"],
        "direction_selection": {
            "mode": "affect" if rows else "none",
            "directions": directions,
        },
        "confidence": round(confidence, 6),
        "ttl_s": cfg["intent_ttl_s"],
        "status": "active",
    }


# --------------------------------------------------------------------------
# 工具
# --------------------------------------------------------------------------
def _number(value: Any, label: str) -> float:
    """取有限实数（`bool` / 非数值 / NaN / Inf 一律拒）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise KnobRejection(
            "knob_out_of_range", f"{label} 必须是数值，实际 {value!r}", details={"field": label}
        )
    number = float(value)
    if not math.isfinite(number):
        raise KnobRejection(
            "knob_out_of_range", f"{label} 必须是有限值，实际 {value!r}", details={"field": label}
        )
    return number


def _episode_number(value: Any, label: str) -> float:
    """appraisal 字段取值：`None` 按 0.0（缺证据 ≠ 非法），其余走 :func:`_number`。"""
    return 0.0 if value is None else _number(value, label)


def _clamp(value: float, lo: float, hi: float) -> float:
    """统一收拢到 `[lo, hi]`。"""
    return max(float(lo), min(float(hi), float(value)))


__all__ = [
    "DEFAULT_C_MAX",
    "DEFAULT_CATALOG_PATH",
    "DEFAULT_CONFIG",
    "DEFAULT_GAMMA",
    "DEFAULT_INTENT_TTL_S",
    "DEFAULT_MAX_DELTA_PER_MIN",
    "DEFAULT_TOP_K",
    "DECISION_VERSION",
    "Decision",
    "Direction",
    "EmotionCatalog",
    "KNOB_MODES",
    "KNOB_VERSION",
    "KnobRejection",
    "LEGACY_AXES",
    "LEGACY_DIRS",
    "MAX_C_MAX",
    "MAX_DIR_SLOTS",
    "MAX_GAMMA",
    "MAX_TOP_K",
    "SPECIAL_CATEGORY",
    "catalog_from_mapping",
    "coefficient",
    "decide",
    "knob_audit_fields",
    "load_catalog",
    "resolve_knob",
]
