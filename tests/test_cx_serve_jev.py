"""类 JEV 推理层单测（`cx_serve/jev.py`）。

覆盖：
- 题库 24 问 / 3 替代句通过 `public/schema/motivation_v2.schema.json#/definitions/jevQuestion`；
- 问题构造（占位符展开 + `[观测]`）、输入校验与错误码分层（入口 422 / decide 缺观测 503）；
- 三型判定（choice/score/noul）、平局规则、归一化按配置容差、score E 的 ROUND_HALF_UP 6 位；
- 确定性（构造注入时钟）、图像题/vision 409、内部不变量失败转 D-15 内部层降级；
- `appraise()` 覆盖 24/15/3/6、受限 schema、禁止键、无证据分支与 projection。

运行：`python -m pytest -q tests/test_cx_serve_jev.py`
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
from pathlib import Path
from typing import Any, Mapping

import pytest

from cx_serve import affect_config, jev

ROOT = Path(__file__).resolve().parents[1]
CORE_SCHEMA_PATH = ROOT / "public" / "schema" / "motivation_v2.schema.json"


def _validate_definition(payload: Mapping[str, Any], definition: str) -> list[str]:
    """用 public 主 schema 的指定 definition 校验（与既有路由测试同口径）。"""
    jsonschema = pytest.importorskip("jsonschema")
    document = json.loads(CORE_SCHEMA_PATH.read_text(encoding="utf-8"))
    root = dict(document)
    root["$ref"] = f"#/definitions/{definition}"
    validator = jsonschema.Draft7Validator(root)
    return [error.message for error in validator.iter_errors(payload)]


def _validate_restricted(appraisal: Mapping[str, Any], bank: jev.QuestionBank) -> list[str]:
    jsonschema = pytest.importorskip("jsonschema")
    validator = jsonschema.Draft7Validator(dict(bank.restricted_schema))
    return [error.message for error in validator.iter_errors(appraisal)]


@pytest.fixture(scope="module")
def bank() -> jev.QuestionBank:
    return jev.load_question_bank()


@pytest.fixture(scope="module")
def tolerance() -> float:
    return affect_config.probability_sum_tolerance()


def _built(bank: jev.QuestionBank, qid: str, obs: str) -> dict[str, Any]:
    question = bank.question(qid)
    assert question is not None
    return jev.build_jev_question(question, obs, prompt_contracts=bank.prompt_contracts)


def _judge(bank: jev.QuestionBank, qid: str, obs: str) -> dict[str, Any]:
    return jev.judge_question(_built(bank, qid, obs), clock=lambda: 0.0)


# --------------------------------------------------------------------------
# 题库与问题构造
# --------------------------------------------------------------------------
def test_question_bank_has_24_questions_and_all_validate(bank: jev.QuestionBank) -> None:
    """24 问（choice/noul/score 各 8）与 3 替代句均通过 jevQuestion 契约。"""
    assert len(bank.questions) == 24
    assert len(bank.surrogates) == 3
    kinds = [q["type"] for q in bank.questions]
    for kind in ("choice", "noul", "score"):
        assert kinds.count(kind) == 8
    for question in list(bank.questions) + list(bank.surrogates.values()):
        assert _validate_definition(question, "jevQuestion") == [], question.get("question_id")
        jev.validate_jev_question(question)


def test_build_question_expands_templates_and_appends_observation(bank: jev.QuestionBank) -> None:
    """占位符展开 + 末尾 `[观测]` 段可被 extract_observation 取回。"""
    obs = "我们继续深入讨论这个细节吧"
    built = _built(bank, "q-c01", obs)
    assert "{candidate_block}" not in built["instructions"]
    assert "{output_contract_choice}" not in built["instructions"]
    assert built["instructions"].rstrip().endswith("[观测]\n" + obs)
    assert jev.extract_observation(built) == obs


def test_build_question_rejects_invalid_inputs(bank: jev.QuestionBank) -> None:
    """非法 question / 空观测 / 展开后超长一律 422 motivation_event_invalid。"""
    raw = bank.question("q-c01")

    bad_extra = dict(raw)
    bad_extra["unexpected"] = 1
    with pytest.raises(jev.JevError) as excinfo:
        jev.validate_jev_question(bad_extra)
    assert (excinfo.value.code, excinfo.value.status) == ("motivation_event_invalid", 422)

    bad_noul = copy.deepcopy(bank.question("q-n01"))
    bad_noul["candidates"][0]["value"] = "maybe"
    with pytest.raises(jev.JevError) as excinfo2:
        jev.validate_jev_question(bad_noul)
    assert excinfo2.value.code == "motivation_event_invalid"

    with pytest.raises(jev.JevError) as excinfo3:
        jev.build_jev_question(raw, "   ")
    assert (excinfo3.value.code, excinfo3.value.status) == ("motivation_event_invalid", 422)
    assert excinfo3.value.details["field"] == "observation_text"

    too_long = copy.deepcopy(raw)
    too_long["instructions"] = "甲" * jev.MAX_INSTRUCTIONS_LENGTH
    with pytest.raises(jev.JevError) as excinfo4:
        jev.build_jev_question(too_long, "观测")
    assert (excinfo4.value.code, excinfo4.value.status) == ("motivation_event_invalid", 422)


def test_missing_observation_marker_is_jev_unavailable(bank: jev.QuestionBank) -> None:
    """decide 内部缺 `[观测]`（未构造问题）→ 503 jev_unavailable（分层口径）。"""
    with pytest.raises(jev.JevError) as excinfo:
        jev.judge_question(bank.question("q-c01"))
    assert (excinfo.value.code, excinfo.value.status) == ("jev_unavailable", 503)
    assert excinfo.value.details["reason"] == "observation_missing"


# --------------------------------------------------------------------------
# 三型判定与数值口径
# --------------------------------------------------------------------------
def test_choice_result_matches_jev_result_schema(bank: jev.QuestionBank, tolerance: float) -> None:
    """choice 结果通过 jevResult schema；概率键==候选短语；和=1（按配置容差）。"""
    obs = "我们继续深入讨论这个细节吧，我想多了解一些"
    result = _judge(bank, "q-c01", obs)
    assert _validate_definition(result, "jevResult") == [], result
    question = bank.question("q-c01")
    values = [c["value"] for c in question["candidates"]]
    assert set(result["probabilities"].keys()) == set(values)
    assert abs(sum(result["probabilities"].values()) - 1.0) <= tolerance
    assert result["choice"] in values
    assert result["choice"] == "继续深入"
    assert result["degraded"] is False
    assert result["probabilities_source"] == "rule"
    assert result["model_revision"] == jev.MODEL_REVISION
    assert result["head_version"] == jev.HEAD_VERSION
    assert result["calibration_version"] is None


def test_score_expected_uses_round_half_up_6(bank: jev.QuestionBank, tolerance: float) -> None:
    """score 期望分用 Decimal ROUND_HALF_UP 保留 6 位；正向观测给出偏高分。"""
    assert jev.expected_score([0.1234565, 0.8765435]) == 0.876544
    result = _judge(bank, "q-s01", "今天太开心了，非常愉快，很满意")
    assert _validate_definition(result, "jevResult") == []
    assert abs(sum(result["probabilities"].values()) - 1.0) <= tolerance
    assert result["score_expected"] >= 3.0
    assert result["score_expected"] == jev.expected_score(list(result["probabilities"].values()))


def test_noul_probabilities_keys_and_tie_takes_no(bank: jev.QuestionBank, tolerance: float) -> None:
    """noul 概率键恒 yes/no；无特征时平局取 no；置信度与 provenance 合规。"""
    result = _judge(bank, "q-n01", "嗯")
    assert _validate_definition(result, "jevResult") == []
    assert set(result["probabilities"].keys()) == {"yes", "no"}
    assert result["probabilities"]["yes"] == pytest.approx(result["probabilities"]["no"])
    assert abs(sum(result["probabilities"].values()) - 1.0) <= tolerance
    assert result["choice"] == "no"
    assert result["degraded"] is False
    assert result["confidence"] == 0.0


def test_judge_is_deterministic_with_injected_clock(bank: jev.QuestionBank) -> None:
    """同问题 + 同观测 + 固定时钟：两次输出逐字段相等。"""
    first = _judge(bank, "q-c02", "请帮我看看这个报错怎么解决，我试了好几次都失败了")
    second = _judge(bank, "q-c02", "请帮我看看这个报错怎么解决，我试了好几次都失败了")
    assert first == second
    assert first["elapsed_ms"] == 0.0


def test_image_question_and_vision_handle_are_rejected(bank: jev.QuestionBank) -> None:
    """图像题与 vision_handle 一律 409 visual_tap_unsupported（不伪造视觉）。"""
    with pytest.raises(jev.JevError) as excinfo:
        jev.judge_question(bank.question("q-c03"), clock=lambda: 0.0)
    assert (excinfo.value.code, excinfo.value.status) == ("visual_tap_unsupported", 409)

    with pytest.raises(jev.JevError) as excinfo2:
        jev.judge_question(
            _built(bank, "q-c01", "观测"), vision_handle="vis-1", clock=lambda: 0.0
        )
    assert (excinfo2.value.code, excinfo2.value.status) == ("visual_tap_unsupported", 409)


def test_internal_invariant_failure_degrades_to_fallback(bank: jev.QuestionBank, monkeypatch) -> None:
    """内部不变量失败 → D-15 内部层 200 语义：degraded=true + fallback（不伪造 model）。"""

    def _boom(_text: Any) -> jev.Features:
        raise RuntimeError("injected")

    monkeypatch.setattr(jev, "extract_features", _boom)
    built = jev.build_jev_question(
        bank.question("q-c01"), "观测文本", prompt_contracts=bank.prompt_contracts
    )
    result = jev.judge_question(built, clock=lambda: 0.0)
    assert _validate_definition(result, "jevResult") == []
    assert result["degraded"] is True
    assert result["degraded_reason"] == "schema_mismatch"
    assert result["probabilities_source"] == "fallback"
    assert abs(sum(result["probabilities"].values()) - 1.0) <= affect_config.probability_sum_tolerance()


def test_rule_judge_protocol_shape() -> None:
    """`RuleJevJudge.decide` 为 async，签名匹配 JevJudge Protocol。"""
    judge = jev.RuleJevJudge(clock=lambda: 0.0)
    assert inspect.iscoroutinefunction(judge.decide)
    params = inspect.signature(judge.decide).parameters
    assert list(params) == ["question", "vision_handle"]
    assert params["vision_handle"].kind is inspect.Parameter.KEYWORD_ONLY
    assert judge.tolerance == affect_config.probability_sum_tolerance()


# --------------------------------------------------------------------------
# appraise 编排
# --------------------------------------------------------------------------
def test_appraise_coverage_schema_and_forbidden_keys(bank: jev.QuestionBank, tolerance: float) -> None:
    """24/15/3/6 固定覆盖；15 直判 + 3 替代结果通过 jevResult；受限评价无禁止键。"""
    obs = "我们继续深入讨论这个细节吧，我想多了解一些"
    out = jev.appraise(obs, bank=bank, clock=lambda: 0.0)
    assert out["degraded"] is False
    jev_block = out["jev"]
    assert jev_block["coverage"] == {
        "total": 24,
        "executed_direct": 15,
        "surrogate": 3,
        "skipped": 6,
    }
    assert len(jev_block["results"]) == 15
    assert len(jev_block["surrogates"]) == 3
    assert len(jev_block["skipped"]) == 6
    for item in jev_block["results"]:
        assert _validate_definition(item, "jevResult") == [], item["question_id"]
        assert item["degraded"] is False
    for item in jev_block["surrogates"]:
        assert item["excluded_from_24"] is True
        assert item["question_id"].endswith("-t")
        assert _validate_definition(item["result"], "jevResult") == []
        assert item["result"]["degraded"] is True
        assert item["result"]["degraded_reason"] == "schema_mismatch"
        assert item["result"]["probabilities_source"] == "rule"
    assert {item["question_id"] for item in jev_block["skipped"]} == {
        "q-c03", "q-c04", "q-n03", "q-n07", "q-s03", "q-s07",
    }
    assert all(item["reason"] == "visual_evidence_absent" for item in jev_block["skipped"])

    appraisal = out["appraisal"]
    assert _validate_restricted(appraisal, bank) == []
    assert set(appraisal["need_relevance"].keys()) == set(jev.NEED_IDS)
    jev._check_forbidden_keys(appraisal, bank.forbidden_keys)
    projection = out["projection"]
    assert abs(projection["positive"] + projection["negative"] + projection["neutral"] - 1.0) <= tolerance
    assert appraisal["reason"] and not any(ch.isdigit() for ch in appraisal["reason"])


def test_appraise_no_evidence_is_unknown_not_neutral(bank: jev.QuestionBank) -> None:
    """无词法证据：goal_state=unknown / confidence=0 / projection=None / need 全 8 键。"""
    out = jev.appraise("嗯", bank=bank, clock=lambda: 0.0)
    appraisal = out["appraisal"]
    assert out["degraded"] is False
    assert _validate_restricted(appraisal, bank) == []
    assert appraisal["goal_state"] == "unknown"
    assert appraisal["confidence"] == 0.0
    assert appraisal["valence"] == 0.0 and appraisal["arousal"] == 0.0
    assert out["projection"] is None
    assert set(appraisal["need_relevance"].keys()) == set(jev.NEED_IDS)
    assert all(value == 0.0 for value in appraisal["need_relevance"].values())
    assert appraisal["reason"]


def test_appraise_empty_observation_is_422(bank: jev.QuestionBank) -> None:
    with pytest.raises(jev.JevError) as excinfo:
        jev.appraise("   ", bank=bank)
    assert (excinfo.value.code, excinfo.value.status) == ("motivation_event_invalid", 422)


def test_punctuation_only_observation_is_not_evidence(bank: jev.QuestionBank) -> None:
    """纯标点只作强度参考，不得单独构成证据（不落成中性评价）。"""
    out = jev.appraise("，，？？", bank=bank, clock=lambda: 0.0)
    assert out["appraisal"]["goal_state"] == "unknown"
    assert out["appraisal"]["confidence"] == 0.0
    assert out["projection"] is None


def test_appraise_is_deterministic(bank: jev.QuestionBank) -> None:
    obs = "我累了，想休息，先暂停一下吧"
    first = jev.appraise(obs, bank=bank, clock=lambda: 0.0)
    second = jev.appraise(obs, bank=bank, clock=lambda: 0.0)
    assert first == second
    assert first["appraisal"]["goal_state"] == "obstructed"
    assert first["appraisal"]["need_relevance"]["fatigue"] > 0.0
    assert first["projection"]["negative"] > 0.0


def test_load_bank_missing_path_is_503(tmp_path: Path) -> None:
    with pytest.raises(jev.JevError) as excinfo:
        jev.load_question_bank(tmp_path / "absent.json")
    assert (excinfo.value.code, excinfo.value.status) == ("jev_unavailable", 503)


def test_appraisal_to_episode_shape(bank: jev.QuestionBank) -> None:
    out = jev.appraise("今天太开心了，非常愉快", bank=bank, clock=lambda: 0.0)
    episode = jev.appraisal_to_episode(out["appraisal"])
    assert set(episode.keys()) == {"valence", "arousal", "confidence", "speaker"}
    assert episode["speaker"] == "ai"
    assert episode["valence"] > 0.0


def test_rule_judge_decide_is_awaitable(bank: jev.QuestionBank) -> None:
    """通过 async decide 调用（与 JevJudge Protocol 一致）。"""
    judge = jev.RuleJevJudge(clock=lambda: 0.0)
    built = _built(bank, "q-c06", "目标已经全部达成，顺利完成了所有步骤")
    result = asyncio.run(judge.decide(built))
    assert _validate_definition(result, "jevResult") == []
    assert result["question_id"] == "q-c06"
