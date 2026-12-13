"""T6c：CX-S 侧情绪判定服务（`cx_serve.affect_decision`）的单元测试。

覆盖 spec `expand-emotion-directions-171` 的「动机派生情绪与方向选择」「说话者区分」
「旧三对兼容」「判定与推理归 CX-S」四条要求：

| 组 | 用例 |
|---|---|
| 三组对照 | 高正 / 高负 / 中性 episode 产生不同方向 |
| 说话者区分 | `state.user_*` 只作 appraisal 输入，不覆盖 `self_*` needs |
| top-k | 默认 1、可配 2、非法 k 被拒 |
| 未标定 / 无方向 | `require_calibrated` 与空候选池返回 `unavailable` |
| 旧三对 | `legacy_enabled` 下 valence/calm/focus 共存 |
| 方向引用 | 缺省目录引用 / 注入映射 / 缺条目 / 来源缺失 |
| 审计与确定性 | `trace_id`、`config_version`、同输入逐字段一致 |

判定是纯同步函数：不启 HTTP、不读 wall clock（时间只来自旋钮的 `elapsed_s`）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from cx_serve.affect_decision import (
    DECISION_VERSION,
    KnobRejection,
    decide,
    load_catalog,
)

ROOT = Path(__file__).resolve().parents[1]
CATALOG = load_catalog(ROOT / "data" / "generated" / "emotion171" / "catalog.json")

#: 平衡 needs（全部落在设定点 → needs 通道贡献 0，只让 episode 起作用）
NEUTRAL_STATE = {"curiosity": 0.2}

#: 判定结果必含键（任务点名的输出契约）
REQUIRED_KEYS = (
    "emotion_word",
    "dir_slot",
    "direction_ref",
    "intensity",
    "confidence",
    "rule_id",
    "trace_id",
    "config_version",
)


def _decide(state=NEUTRAL_STATE, episode=None, knob=0.5, directions=None, config=None,
            context=None):
    """统一入口：固定 catalog，只让被测参数变化。"""
    ctx = {"trace_id": "trace-test", "cxo_agent_id": "cxo-test"}
    ctx.update(context or {})
    return decide(state, episode or {}, knob, CATALOG, directions, context=ctx, config=config)


# --------------------------------------------------------------------------
# 三组对照（TR-6c.1）
# --------------------------------------------------------------------------
def test_three_episodes_yield_distinct_directions():
    """高正 / 高负 / 中性三组产生互不相同且可解释的方向。"""
    positive = _decide(episode={"valence": 0.9, "arousal": 0.85})
    negative = _decide(episode={"valence": -0.9, "arousal": 0.8})
    neutral = _decide(episode={"valence": 0.0, "arousal": 0.1})

    words = {positive["dir_id"], negative["dir_id"], neutral["dir_id"]}
    assert len(words) == 3, (positive["dir_id"], negative["dir_id"], neutral["dir_id"])
    for decision in (positive, negative, neutral):
        assert decision["unavailable"] is None
        assert decision["emotion_word"]
        assert 0 <= decision["dir_slot"] < CATALOG.max_dirs
        # 三组强度可解释：正/负显著高于中性
        assert positive["intensity"] > neutral["intensity"]
        assert negative["intensity"] > neutral["intensity"]
    # 极性跟随 episode 效价（不反向）
    assert positive["valence"] > 0
    assert negative["valence"] < 0


def test_required_output_keys_present():
    """输出含任务点名的 8 个键，且类型/取值可核对。"""
    decision = _decide(episode={"valence": 0.7, "arousal": 0.6})
    for key in REQUIRED_KEYS:
        assert key in decision, key
    assert isinstance(decision["rule_id"], str) and decision["rule_id"].startswith("emotion.")
    assert isinstance(decision["config_version"], str) and decision["config_version"]
    assert DECISION_VERSION in decision["config_version"]
    assert 0.0 <= decision["confidence"] <= 1.0
    assert 0.0 <= decision["intensity"] <= 1.0


# --------------------------------------------------------------------------
# 说话者区分（TR-6c.2）
# --------------------------------------------------------------------------
def test_user_state_does_not_enter_self_needs():
    """`state.user_*` 与 `self_*` 分开：只有 self 进 needs / 方向选择。"""
    decision = _decide(
        state={
            "self_curiosity": 0.2,
            "user_valence": -0.95,
            "user_arousal": 0.95,
            "user_confidence": 0.9,
        },
        episode={"valence": 0.6, "arousal": 0.5},
    )
    assert decision["needs"] == {"curiosity": 0.2}
    assert set(decision["user_state"]) == {"valence", "arousal", "confidence"}
    assert not any(key.startswith("user_") for key in decision["needs"])


def test_strong_user_negative_does_not_copy_into_self_direction():
    """用户强负面 + AI 自身平稳偏正：注入方向仍来自 AI 自身状态。"""
    calm_positive = _decide(
        state={"self_curiosity": 0.2, "user_valence": -0.95,
               "user_arousal": 0.95, "user_confidence": 0.9},
        episode={"valence": 0.6, "arousal": 0.5},
    )
    self_only = _decide(
        state={"self_curiosity": 0.2},
        episode={"valence": 0.6, "arousal": 0.5},
    )
    assert calm_positive["user_emotion_confidence"] == 0.9
    assert calm_positive["speaker"]["copied_user_emotion"] is False
    # 自身效价仍为正（未被用户强负面整体拉负）
    assert calm_positive["valence"] > 0.2
    assert calm_positive["dir_slot"] > 0
    assert calm_positive["unavailable"] is None
    # 用户情绪只按置信度折算（0.15 × 0.9），方向仍落在正效价词上
    assert calm_positive["valence"] > self_only["valence"] - 0.2
    assert calm_positive["valence"] > 0


# --------------------------------------------------------------------------
# top-k（spec：默认 1，可配 2）
# --------------------------------------------------------------------------
def test_top_k_defaults_to_one():
    decision = _decide(episode={"valence": 0.8, "arousal": 0.7})
    assert decision["top_k"] == 1
    assert len(decision["candidates"]) == 1


def test_top_k_two_returns_two_weighted_candidates():
    decision = _decide(
        episode={"valence": 0.8, "arousal": 0.7},
        config={"top_k": 2},
    )
    assert decision["top_k"] == 2
    assert len(decision["candidates"]) == 2
    slots = {row["dir_slot"] for row in decision["candidates"]}
    assert len(slots) == 2
    weights = [row["weight"] for row in decision["candidates"]]
    assert all(weight >= 0 for weight in weights)
    assert sum(weights) <= decision["intensity"] + 1e-6
    # top-1 与单值字段一致
    assert decision["candidates"][0]["dir_id"] == decision["dir_id"]
    assert decision["candidates"][0]["dir_slot"] == decision["dir_slot"]


def test_top_k_above_limit_is_rejected():
    with pytest.raises(KnobRejection) as excinfo:
        _decide(episode={"valence": 0.5, "arousal": 0.5}, config={"top_k": 3})
    assert excinfo.value.code == "top_k_invalid"


# --------------------------------------------------------------------------
# 未标定 / 无方向（AC-10 口径：不伪造）
# --------------------------------------------------------------------------
def test_uncalibrated_catalog_returns_unavailable():
    """目录全部 draft + require_calibrated → 明确 unavailable，不给可注入方向。"""
    decision = _decide(
        episode={"valence": 0.9, "arousal": 0.8},
        config={"require_calibrated": True},
    )
    assert decision["unavailable"] == "direction_uncalibrated"
    assert decision["emotion_word"] is None
    assert decision["dir_slot"] is None
    assert decision["direction_ref"] is None
    assert decision["injectable"] is False
    assert decision["inject"] is False
    assert decision["confidence"] == 0.0


def test_empty_candidate_pool_returns_unavailable():
    """类别全被排除 + special 排除 → 无候选池，返回 no_direction_available。"""
    decision = _decide(
        episode={"valence": 0.5, "arousal": 0.5},
        config={"exclude_categories": tuple(CATALOG.categories)},
    )
    assert decision["unavailable"] == "no_direction_available"
    assert decision["emotion_word"] is None
    assert decision["candidates"] == []
    assert decision["injectable"] is False


# --------------------------------------------------------------------------
# 旧三对共存（TR-6c.3）
# --------------------------------------------------------------------------
def test_legacy_axes_coexist_when_enabled():
    """`legacy_enabled=true` 时 valence/calm/focus 与 106 词方向共存。"""
    episode = {"valence": 0.8, "arousal": 0.2, "control": 0.9}
    legacy = _decide(episode=episode, config={"legacy_enabled": True})
    modern_only = _decide(episode=episode)

    assert legacy["legacy_enabled"] is True
    legacy_ids = {row["dir_id"] for row in legacy["legacy"]}
    assert {"valence_pos", "calm_pos", "focus_pos"} <= legacy_ids
    assert legacy["dir_id"] is not None
    assert legacy["dir_id"] not in legacy_ids

    intent_ids = {
        row["dir_id"]
        for row in legacy["intent"]["direction_selection"]["directions"]
    }
    assert {"valence_pos", "calm_pos", "focus_pos"} <= intent_ids

    assert modern_only["legacy_enabled"] is False
    assert modern_only["legacy"] == []
    assert modern_only["intent"]["direction_selection"]["mode"] == "affect"


def test_legacy_axes_unknown_rejected():
    with pytest.raises(KnobRejection) as excinfo:
        _decide(episode={"valence": 0.5}, config={"legacy_enabled": True,
                                                  "legacy_axes": ("valence", "unknown")})
    assert excinfo.value.code == "knob_out_of_range"


# --------------------------------------------------------------------------
# 方向引用（directions 入参，不伪造）
# --------------------------------------------------------------------------
def test_direction_ref_defaults_to_catalog_dir_id():
    decision = _decide(episode={"valence": 0.8, "arousal": 0.7})
    assert decision["direction_ref"] == decision["dir_id"]


def test_direction_ref_resolved_from_mapping():
    base = _decide(episode={"valence": 0.8, "arousal": 0.7})
    ref = "vectors_12.npz#3"
    decision = _decide(
        episode={"valence": 0.8, "arousal": 0.7},
        directions={base["dir_id"]: ref},
    )
    assert decision["dir_id"] == base["dir_id"]
    assert decision["direction_ref"] == ref
    assert decision["candidates"][0]["direction_ref"] == ref
    assert decision["unavailable"] is None


def test_direction_ref_missing_entry_is_unavailable():
    base = _decide(episode={"valence": 0.8, "arousal": 0.7})
    decision = _decide(
        episode={"valence": 0.8, "arousal": 0.7},
        directions={f"{base['dir_id']}-other": "vectors_12.npz#0"},
    )
    assert decision["direction_ref"] is None
    assert decision["unavailable"] == "direction_ref_unavailable"
    assert decision["injectable"] is False


def test_direction_source_missing_is_unavailable():
    decision = _decide(
        episode={"valence": 0.8, "arousal": 0.7},
        directions=ROOT / "data" / "generated" / "emotion171" / "__absent__.npz",
    )
    assert decision["direction_ref"] is None
    assert decision["unavailable"] == "direction_source_missing"
    assert decision["injectable"] is False


# --------------------------------------------------------------------------
# 审计与确定性
# --------------------------------------------------------------------------
def test_trace_id_and_config_version_propagate():
    decision = _decide(
        episode={"valence": 0.6, "arousal": 0.5},
        config={"config_version": "cfg-emotion-test"},
        context={"trace_id": "trace-6c-001", "cxo_agent_id": "cxo-6c",
                 "state_version": 7, "intent_id": "intent-6c"},
    )
    assert decision["trace_id"] == "trace-6c-001"
    assert decision["config_version"] == "cfg-emotion-test"
    assert decision["state_version"] == 7
    intent = decision["intent"]
    assert intent["intent_id"] == "intent-6c"
    assert intent["state_version"] == 7
    assert intent["cxo_agent_id"] == "cxo-6c"
    # trace_id / config_version 只在顶层（intent 是 additionalProperties:false）
    assert "trace_id" not in intent
    assert "config_version" not in intent


def test_decide_is_deterministic():
    kwargs = dict(
        state={"self_curiosity": 0.4, "user_valence": -0.3, "user_confidence": 0.2},
        episode={"valence": 0.5, "arousal": 0.6, "control": 0.7},
        knob=0.6,
        directions=None,
        config={"top_k": 2, "legacy_enabled": True},
        context={"trace_id": "trace-deterministic"},
    )
    first = _decide(**kwargs)
    second = _decide(**kwargs)
    assert first == second


def test_knob_zero_disables_injection():
    """旋钮 0 档 = 理性：方向仍可解释，但不注入（下一轮不产生 steer）。"""
    decision = _decide(episode={"valence": 0.9, "arousal": 0.9}, knob=0.0)
    assert decision["emotion_word"]
    assert decision["c"] == 0.0
    assert decision["inject"] is False
    assert decision["injectable"] is True
