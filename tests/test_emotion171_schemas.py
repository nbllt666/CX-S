"""171 情绪方向体系 T0 契约草案的可执行校验：目录 schema + 动力学 schema。

被测契约（草案，位于 spec 目录，**不在 `public/`**）：
- `.trae/specs/expand-emotion-directions-171/drafts/emotion_direction_catalog.schema.json`
- `.trae/specs/expand-emotion-directions-171/drafts/motivation_dynamics.schema.json`

口径（写死）：
1. **目录**：`data/generated/emotion171/catalog.json` 必须 106 项、slot 0..105 唯一连续、
   14 个情绪类 + `special`、valence ∈[-1,1]、arousal ∈[0,1]、status ∈{draft,calibrated,retired}；
   draft-07 无法按字段去重，故 slot/dir_id 唯一与连续性由 `validate_catalog()` 语义层补齐（与
   `cx_serve/affect_decision.py::catalog_from_mapping` 同口径），反向对照（重复 slot / 越界
   valence）必须被拒；
2. **动力学**：`motivation_dynamics.schema.json` 是冻结 `needsCatalog` 的**超集**——旧
   `needsCatalog.default.json` 原样可校验，非线性/耦合/冲量/episode 字段为可选补充；
   曲线、耦合模式、冲量模式、top-k、γ / c_max / global_c_max / max_delta_per_min 的界必须与
   `cx_serve/affect_decision.py` 的常量一致，防契约与实现各写一套。

用法::

    python -m pytest tests/test_emotion171_schemas.py -q
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Mapping

import pytest
from jsonschema import Draft7Validator, FormatChecker
from jsonschema.exceptions import ValidationError

from cx_serve import affect_decision

ROOT = Path(__file__).resolve().parents[1]
DRAFTS = ROOT / ".trae" / "specs" / "expand-emotion-directions-171" / "drafts"

CATALOG_SCHEMA_PATH = DRAFTS / "emotion_direction_catalog.schema.json"
DYNAMICS_SCHEMA_PATH = DRAFTS / "motivation_dynamics.schema.json"
CATALOG_PATH = ROOT / "data" / "generated" / "emotion171" / "catalog.json"
FROZEN_NEEDS_PATH = (
    ROOT / "public" / "pre_generated_mock" / "motivation_v2" / "ext" / "needsCatalog.default.json"
)

#: 首版目录规模（105 情绪词 + 1「奶茶」）
CATALOG_SIZE = 106

#: 情绪类别（不含 special）
EMOTION_CATEGORIES = (
    "高兴",
    "平静",
    "爱",
    "骄傲",
    "期待",
    "怀念",
    "难过",
    "自责",
    "嫉妒",
    "生气",
    "讨厌",
    "害怕",
    "拿不准",
    "累",
)


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _validator(path: Path) -> Draft7Validator:
    """构造带 format 校验的 draft-07 校验器（schema 本身非法会在这里就抛错）。"""
    return Draft7Validator(_load(path), format_checker=FormatChecker())


# --------------------------------------------------------------------------
# 目录 schema
# --------------------------------------------------------------------------
def validate_catalog(document: Mapping[str, Any]) -> None:
    """目录校验：schema 层 + draft-07 表达不了的语义层（唯一/连续/上界）。

    Args:
        document: 待校验的目录文档。

    Raises:
        ValidationError: schema 层失败（字段类型/范围/枚举）。
        ValueError: 语义层失败（slot 或 dir_id 重复、slot 不连续、slot ≥ max_dirs）。
    """
    _validator(CATALOG_SCHEMA_PATH).validate(document)
    rows = document["directions"]
    slots = [int(row["dir_slot"]) for row in rows]
    ids = [str(row["dir_id"]) for row in rows]
    limit = int(document["max_dirs"])
    if len(set(slots)) != len(slots):
        duplicated = sorted({slot for slot in slots if slots.count(slot) > 1})
        raise ValueError(f"dir_slot 重复: {duplicated}")
    if len(set(ids)) != len(ids):
        duplicated = sorted({name for name in ids if ids.count(name) > 1})
        raise ValueError(f"dir_id 重复: {duplicated}")
    if max(slots) >= limit:
        raise ValueError(f"dir_slot={max(slots)} 越界（max_dirs={limit}）")
    if sorted(slots) != list(range(len(slots))):
        raise ValueError(f"dir_slot 不连续: {sorted(slots)[:3]}…{sorted(slots)[-3:]}")


def test_catalog_schema_is_valid_draft7() -> None:
    """两份 schema 必须是合法 draft-07（`jsonschema` 可加载）。"""
    for path in (CATALOG_SCHEMA_PATH, DYNAMICS_SCHEMA_PATH):
        Draft7Validator.check_schema(_load(path))
        assert path.is_file()


def test_real_catalog_passes_schema_and_semantics() -> None:
    """真实目录（106 项）必须通过 schema + 语义校验，且统计口径与 spec AC-1 一致。"""
    document = _load(CATALOG_PATH)
    validate_catalog(document)
    rows = document["directions"]
    assert len(rows) == CATALOG_SIZE
    assert sorted(row["dir_slot"] for row in rows) == list(range(CATALOG_SIZE))
    assert {row["category"] for row in rows} == {*EMOTION_CATEGORIES, "special"}
    assert {row["status"] for row in rows} == {"draft"}
    assert all(-1.0 <= row["valence"] <= 1.0 for row in rows)
    assert all(0.0 <= row["arousal"] <= 1.0 for row in rows)
    bubble_tea = next(row for row in rows if row["dir_id"] == "bubble_tea")
    assert bubble_tea["category"] == "special", "奶茶必须是 special 类（TR-0.2）"


def test_catalog_matches_runtime_loader() -> None:
    """同一份目录喂给运行期 loader 必须装配成功（schema 与实现不各写一套口径）。"""
    catalog = affect_decision.catalog_from_mapping(_load(CATALOG_PATH))
    assert len(catalog) == CATALOG_SIZE
    assert catalog.max_dirs == 256 == affect_decision.MAX_DIR_SLOTS


def test_catalog_rejects_duplicate_slot() -> None:
    """反向对照 1：slot 重复必须被拒（draft-07 不表达，语义层收口）。"""
    document = _load(CATALOG_PATH)
    document["directions"][1]["dir_slot"] = document["directions"][0]["dir_slot"]
    with pytest.raises(ValueError, match="dir_slot 重复"):
        validate_catalog(document)


def test_catalog_rejects_valence_out_of_range() -> None:
    """反向对照 2：valence 越界必须被 schema 直接拒（[-1,1]）。"""
    document = _load(CATALOG_PATH)
    document["directions"][0]["valence"] = 1.35
    with pytest.raises(ValidationError) as excinfo:
        validate_catalog(document)
    assert "valence" in str(excinfo.value.absolute_path)


def test_catalog_rejects_unknown_category_and_status() -> None:
    """类别 / 状态枚举必须收口（新增类别要走契约变更，不得静默通过）。"""
    document = _load(CATALOG_PATH)
    document["directions"][0]["category"] = "未知情绪"
    with pytest.raises(ValidationError):
        validate_catalog(document)
    document = _load(CATALOG_PATH)
    document["directions"][0]["status"] = "ready"
    with pytest.raises(ValidationError):
        validate_catalog(document)


def test_catalog_rejects_slot_beyond_max_dirs() -> None:
    """`dir_slot ≥ max_dirs` 必须被拒（声明 16 时不得放行 slot 16）。"""
    document = _load(CATALOG_PATH)
    document["max_dirs"] = 16
    with pytest.raises(ValueError, match="越界"):
        validate_catalog(document)


# --------------------------------------------------------------------------
# 动力学 schema
# --------------------------------------------------------------------------
def _nonlinear_config() -> dict[str, Any]:
    """一份满足 spec「非线性动力学」全要素的正例配置（与 affect_decision 常量同值）。"""
    return {
        "schema_version": 1,
        "config_version": "dynamics-nonlinear-v1-draft",
        "preset": "nonlinear",
        "needs": [
            {
                "need_id": "curiosity",
                "initial_value": 0.2,
                "min_value": 0.02,
                "max_value": 1.0,
                "setpoint": 0.4,
                "decay_rate_per_hour": 0.08,
                "growth_rate_per_hour": 0.05,
                "growth_curve": "logistic",
                "time_evolution_per_hour": 0.05,
                "success_feedback_ratio": 0.3,
                "success_feedback_delta": None,
                "failure_feedback_delta": None,
                "manual_offset_max": 0.2,
                "cooldown_s": 60,
                "max_delta_per_min": 0.2,
                "legacy_field": "curiosity",
                "steer_mappable": True,
            },
            {
                "need_id": "social_need",
                "initial_value": 0.2,
                "min_value": 0.02,
                "max_value": 1.0,
                "growth_curve": "exponential",
                "time_evolution_per_hour": 0.04,
                "cooldown_s": 60,
                "max_delta_per_min": 0.2,
                "legacy_field": "social_need",
                "steer_mappable": True,
            },
            {
                "need_id": "creative_drive",
                "initial_value": 0.2,
                "min_value": 0.02,
                "max_value": 1.0,
                "time_evolution_per_hour": -0.02,
                "growth_rate_per_hour": -0.02,
                "success_feedback_ratio": 0.5,
                "success_feedback_delta": 0.1,
                "cooldown_s": 60,
                "max_delta_per_min": 0.2,
                "legacy_field": "creative_drive",
                "steer_mappable": True,
            },
            {
                "need_id": "fatigue",
                "initial_value": 0.02,
                "min_value": 0.02,
                "max_value": 1.0,
                "time_evolution_per_hour": -0.1,
                "success_feedback_delta": 0.15,
                "cooldown_s": 60,
                "max_delta_per_min": 0.2,
                "legacy_field": "fatigue",
                "steer_mappable": False,
            },
            {
                "need_id": "belonging",
                "initial_value": 0.2,
                "min_value": 0.02,
                "max_value": 1.0,
                "time_evolution_per_hour": 0.01,
                "cooldown_s": 60,
                "max_delta_per_min": 0.2,
                "legacy_field": None,
                "steer_mappable": True,
            },
            {
                "need_id": "competence",
                "initial_value": 0.2,
                "min_value": 0.02,
                "max_value": 1.0,
                "time_evolution_per_hour": 0.0,
                "success_feedback_delta": 0.05,
                "failure_feedback_delta": -0.02,
                "cooldown_s": 30,
                "max_delta_per_min": 0.2,
                "legacy_field": None,
                "steer_mappable": True,
            },
            {
                "need_id": "autonomy",
                "initial_value": 0.2,
                "min_value": 0.02,
                "max_value": 1.0,
                "time_evolution_per_hour": 0.0,
                "success_feedback_delta": 0.03,
                "cooldown_s": 60,
                "max_delta_per_min": 0.2,
                "legacy_field": None,
                "steer_mappable": True,
            },
            {
                "need_id": "safety",
                "initial_value": 0.8,
                "min_value": 0.02,
                "max_value": 1.0,
                "time_evolution_per_hour": 0.0,
                "cooldown_s": 30,
                "max_delta_per_min": 0.2,
                "legacy_field": None,
                "steer_mappable": False,
                "homeostasis_target": 0.8,
                "homeostasis_rate_per_hour": 0.02,
            },
        ],
        "coupling": {
            "mode": "tanh",
            "scale": 1.5,
            "matrix": {
                "curiosity": {"competence": 0.2, "fatigue": -0.1},
                "fatigue": {"curiosity": -0.3},
            },
        },
        "impulse": {
            "mode": "tanh",
            "saturation": 2.0,
            "matrix": {
                "action.result": {"competence": 0.1, "autonomy": 0.05},
                "feedback": {"social_need": 0.08},
                "tick": {"fatigue": 0.02},
            },
        },
        "nonlinear": {
            "logistic_capacity": 1.0,
            "logistic_steepness": 8.0,
            "tanh_scale": 1.0,
            "impulse_saturation": 1.0,
            "softening_epsilon": 0.01,
            "gamma": affect_decision.DEFAULT_GAMMA,
            "c_max": affect_decision.DEFAULT_C_MAX,
            "global_c_max": affect_decision.MAX_C_MAX,
            "max_delta_per_min": affect_decision.DEFAULT_MAX_DELTA_PER_MIN,
        },
        "episode": {
            "trigger_threshold": 0.35,
            "peak": 0.8,
            "half_life_s": 90,
            "merge_rule": "weighted",
            "override_rule": "keep_max",
            "weight": 0.7,
            "max_duration_s": 1800,
        },
        "emotion_mapping": {
            "mode": "softmax",
            "temperature": 0.5,
            "exponent": 1.0,
            "top_k": affect_decision.MAX_TOP_K,
            "prior_bonus": 0.02,
            "category_bonus": 0.05,
            "exclude_special": True,
        },
        "plugins": {
            "on_event_impulse": "cx_o.affect.hooks:impulse",
            "on_decay": None,
            "on_emotion_map": None,
            "failure_policy": "fallback_default",
        },
    }


def validate_dynamics(document: Mapping[str, Any]) -> None:
    """动力学配置校验（纯 schema 层；曲线枚举/矩阵边界/必填 need 全部由 schema 收口）。"""
    _validator(DYNAMICS_SCHEMA_PATH).validate(document)


def test_dynamics_accepts_nonlinear_preset() -> None:
    """正例：linear + nonlinear 两套预设都必须通过（spec 要求两套可一键切换）。"""
    validate_dynamics(_nonlinear_config())
    linear = copy.deepcopy(_nonlinear_config())
    linear["preset"] = "linear"
    linear["coupling"] = {"mode": "linear", "matrix": {"curiosity": {"competence": 0.2}}}
    linear["impulse"] = {"mode": "linear", "matrix": {"action.result": {"competence": 0.1}}}
    for need in linear["needs"]:
        need["growth_curve"] = "linear"
    validate_dynamics(linear)


def test_dynamics_accepts_frozen_needs_catalog() -> None:
    """兼容：冻结的 `needsCatalog.default.json` 原样作为 needs 段必须通过（schema 是超集）。"""
    frozen = _load(FROZEN_NEEDS_PATH)["input"]["needs_catalog"]
    document = {
        "schema_version": 1,
        "config_version": frozen["catalog_version"],
        "preset": "linear",
        "needs": frozen["needs"],
        "coupling": {"mode": "linear", "matrix": {"curiosity": {"competence": 0.1}}},
        "impulse": {"mode": "linear", "matrix": {"action.result": {"competence": 0.05}}},
    }
    validate_dynamics(document)


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (lambda doc: doc["needs"][0].__setitem__("growth_curve", "sigmoid"), "曲线枚举外的值"),
        (
            lambda doc: doc["coupling"]["matrix"]["curiosity"].__setitem__("competence", 1.5),
            "耦合权重越界",
        ),
        (
            lambda doc: doc["impulse"]["matrix"].__setitem__("unknown.event", {"competence": 0.1}),
            "未知事件类型",
        ),
        (lambda doc: doc["episode"].__setitem__("half_life_s", 0), "半衰期必须 >0"),
        (lambda doc: doc["emotion_mapping"].__setitem__("top_k", 3), "top_k 上界 2"),
        (lambda doc: doc["nonlinear"].__setitem__("gamma", 0.01), "γ 下界 0.1"),
        (lambda doc: doc["plugins"].__setitem__("failure_policy", "raise"), "钩子失败策略硬锁"),
        (lambda doc: doc["needs"].pop(7), "缺 safety（8 项固定）"),
    ],
)
def test_dynamics_rejects_invalid(mutate: Any, reason: str) -> None:
    """反例：越界/枚举外/缺项/非线性参数越界都必须被拒（不得静默回落默认值）。"""
    document = _nonlinear_config()
    mutate(document)
    with pytest.raises(ValidationError):
        validate_dynamics(document)


def test_dynamics_linear_preset_requires_linear_curves() -> None:
    """`preset=linear` 但带非线性曲线/coupling 必须被拒（否则「一键回退」名不副实）。"""
    document = copy.deepcopy(_nonlinear_config())
    document["preset"] = "linear"
    with pytest.raises(ValidationError):
        validate_dynamics(document)


def test_dynamics_rejects_duplicate_need_id() -> None:
    """need_id 重复必须被拒（8 条 contains 的鸽巢口径；与冻结 needsCatalog 同法）。"""
    document = _nonlinear_config()
    document["needs"][1]["need_id"] = document["needs"][0]["need_id"]
    with pytest.raises(ValidationError):
        validate_dynamics(document)


def test_dynamics_bounds_match_runtime_constants() -> None:
    """契约与实现同界：γ / c_max / global_c_max / max_delta_per_min / top_k 的界不得各写一套。"""
    schema = _load(DYNAMICS_SCHEMA_PATH)
    nonlinear = schema["definitions"]["nonlinearParams"]["properties"]
    assert nonlinear["gamma"]["minimum"] == affect_decision.MIN_GAMMA
    assert nonlinear["gamma"]["maximum"] == affect_decision.MAX_GAMMA
    assert nonlinear["gamma"]["default"] == affect_decision.DEFAULT_GAMMA
    assert nonlinear["c_max"]["default"] == affect_decision.DEFAULT_C_MAX
    assert nonlinear["global_c_max"]["default"] == affect_decision.MAX_C_MAX
    assert nonlinear["global_c_max"]["maximum"] == affect_decision.MAX_C_MAX
    assert nonlinear["max_delta_per_min"]["default"] == affect_decision.DEFAULT_MAX_DELTA_PER_MIN
    mapping = schema["definitions"]["emotionMapping"]["properties"]
    assert mapping["top_k"]["default"] == affect_decision.DEFAULT_TOP_K
    assert mapping["top_k"]["maximum"] == affect_decision.MAX_TOP_K
    assert mapping["exclude_special"]["default"] is True
    assert mapping["prior_bonus"]["default"] == affect_decision.DEFAULT_CONFIG["prior_bonus"]
    assert mapping["category_bonus"]["default"] == affect_decision.DEFAULT_CONFIG["category_bonus"]
