"""`/v1/affect/jev` 与 `/v1/affect/appraise` HTTP 契约测试（ASGITransport，不启端口）。

覆盖：200 形状（jevResult/受限 appraisal/覆盖 24/15/3/6）、422/409/503 错误信封、
include_decision 闭环、非 loopback 鉴权 403。

运行：`python -m pytest -q tests/test_cx_serve_jev_routes.py`
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping

import httpx
import pytest

from cx_serve import affect, affect_config, jev
from cx_serve.app import create_app

ROOT = Path(__file__).resolve().parents[1]
CORE_SCHEMA_PATH = ROOT / "public" / "schema" / "motivation_v2.schema.json"
LOOPBACK = ("127.0.0.1", 51234)
REMOTE = ("10.1.2.3", 40100)


def _validate_definition(payload: Mapping[str, Any], definition: str) -> list[str]:
    jsonschema = pytest.importorskip("jsonschema")
    document = json.loads(CORE_SCHEMA_PATH.read_text(encoding="utf-8"))
    root = dict(document)
    root["$ref"] = f"#/definitions/{definition}"
    validator = jsonschema.Draft7Validator(root)
    return [error.message for error in validator.iter_errors(payload)]


def _call(app, method: str, path: str, *, client=LOOPBACK, **kwargs: Any) -> httpx.Response:
    async def _run() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, client=client)
        async with httpx.AsyncClient(transport=transport, base_url="http://cx-serve") as http:
            return await http.request(method, path, **kwargs)

    return asyncio.run(_run())


def _make_app(profile, *, services: affect.AffectServices | None = None):
    app = create_app(
        {"allow_non_loopback": False},
        {"profile": profile, "model_tag": profile.model_tag},
        SimpleNamespace(name="strata_q36"),
        None,
    )
    if services is None:
        services = affect.build_services(
            config={"cx_agent_mapping": {}, "decision_config": {"top_k": 1}},
            model_tag=profile.model_tag,
            engine="strata_q36",
            n_streams=1,
        )
    app.state.cx_affect = services
    return app, services


@pytest.fixture(scope="module")
def bank() -> jev.QuestionBank:
    return jev.load_question_bank()


@pytest.fixture()
def app_client(qwen36):
    return _make_app(qwen36)


def _assert_envelope(body: Mapping[str, Any], code: str) -> None:
    assert body["error_code"] == code, body
    assert body["schema_version"] == 1
    assert isinstance(body["message"], str) and body["message"]
    assert isinstance(body["trace_id"], str)


# --------------------------------------------------------------------------
# /v1/affect/jev
# --------------------------------------------------------------------------
def test_jev_endpoint_returns_schema_valid_result(app_client, bank: jev.QuestionBank) -> None:
    app, _ = app_client
    response = _call(
        app,
        "POST",
        "/v1/affect/jev",
        json={
            "question": bank.question("q-c01"),
            "observation_text": "我们继续深入讨论这个细节吧，我想多了解一些",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert _validate_definition(body, "jevResult") == []
    assert body["question_id"] == "q-c01"
    assert body["choice"] == "继续深入"
    assert body["degraded"] is False
    assert body["probabilities_source"] == "rule"
    tol = affect_config.probability_sum_tolerance()
    assert abs(sum(body["probabilities"].values()) - 1.0) <= tol


def test_jev_endpoint_missing_observation_is_422(app_client, bank: jev.QuestionBank) -> None:
    app, _ = app_client
    response = _call(
        app, "POST", "/v1/affect/jev", json={"question": bank.question("q-c01")}
    )
    assert response.status_code == 422, response.text
    body = response.json()
    _assert_envelope(body, "motivation_event_invalid")
    assert body["details"]["field"] == "observation_text"


def test_jev_endpoint_missing_question_is_422(app_client) -> None:
    app, _ = app_client
    response = _call(
        app, "POST", "/v1/affect/jev", json={"observation_text": "观测文本"}
    )
    assert response.status_code == 422, response.text
    _assert_envelope(response.json(), "motivation_event_invalid")


def test_jev_endpoint_image_question_and_vision_handle_are_409(
    app_client, bank: jev.QuestionBank
) -> None:
    app, _ = app_client
    image = _call(
        app,
        "POST",
        "/v1/affect/jev",
        json={"question": bank.question("q-c03"), "observation_text": "观测文本"},
    )
    assert image.status_code == 409, image.text
    body = image.json()
    _assert_envelope(body, "visual_tap_unsupported")
    assert body["retry"] == "no"

    vision = _call(
        app,
        "POST",
        "/v1/affect/jev",
        json={
            "question": bank.question("q-c01"),
            "observation_text": "观测文本",
            "vision_handle": "vis-1",
        },
    )
    assert vision.status_code == 409, vision.text
    _assert_envelope(vision.json(), "visual_tap_unsupported")


def test_jev_endpoint_missing_bank_is_503(qwen36, tmp_path: Path) -> None:
    services = affect.build_services(
        config={"cx_agent_mapping": {}},
        model_tag=qwen36.model_tag,
        engine="strata_q36",
        n_streams=1,
        jev_bank_path=tmp_path / "absent_bank.json",
    )
    app, _ = _make_app(qwen36, services=services)
    response = _call(
        app,
        "POST",
        "/v1/affect/jev",
        json={
            "question": {
                "question_id": "q-x01",
                "type": "choice",
                "instructions": "候选：{candidate_block}",
                "candidates": [
                    {"value": "甲", "description": "甲说明"},
                    {"value": "乙", "description": "乙说明"},
                ],
            },
            "observation_text": "观测文本",
        },
    )
    assert response.status_code == 503, response.text
    body = response.json()
    _assert_envelope(body, "jev_unavailable")
    assert body["retry"] == "same_request_limited"


# --------------------------------------------------------------------------
# /v1/affect/appraise
# --------------------------------------------------------------------------
def test_appraise_endpoint_coverage_and_appraisal_schema(
    app_client, bank: jev.QuestionBank
) -> None:
    app, _ = app_client
    response = _call(
        app,
        "POST",
        "/v1/affect/appraise",
        json={"observation_text": "我累了，想休息，先暂停一下吧"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is False
    assert body["jev"]["coverage"] == {
        "total": 24,
        "executed_direct": 15,
        "surrogate": 3,
        "skipped": 6,
    }
    assert len(body["jev"]["results"]) == 15
    assert len(body["jev"]["surrogates"]) == 3
    assert len(body["jev"]["skipped"]) == 6
    for item in body["jev"]["results"]:
        assert _validate_definition(item, "jevResult") == []
    for item in body["jev"]["surrogates"]:
        assert _validate_definition(item["result"], "jevResult") == []
        assert item["result"]["degraded"] is True

    jsonschema = pytest.importorskip("jsonschema")
    validator = jsonschema.Draft7Validator(dict(bank.restricted_schema))
    assert [e.message for e in validator.iter_errors(body["appraisal"])] == []
    assert body["appraisal"]["goal_state"] == "obstructed"
    assert body["appraisal"]["need_relevance"]["fatigue"] > 0.0
    projection = body["projection"]
    tol = affect_config.probability_sum_tolerance()
    assert abs(
        projection["positive"] + projection["negative"] + projection["neutral"] - 1.0
    ) <= tol
    assert "decision" not in body


def test_appraise_endpoint_include_decision_closes_loop(app_client) -> None:
    app, _ = app_client
    response = _call(
        app,
        "POST",
        "/v1/affect/appraise",
        json={
            "observation_text": "今天太开心了，非常愉快，很满意",
            "include_decision": True,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["degraded"] is False
    assert isinstance(body["decision"], dict)
    assert body["decision"].get("intent")


def test_appraise_endpoint_empty_observation_is_422(app_client) -> None:
    app, _ = app_client
    response = _call(app, "POST", "/v1/affect/appraise", json={"observation_text": " "})
    assert response.status_code == 422, response.text
    body = response.json()
    _assert_envelope(body, "motivation_event_invalid")
    assert body["details"]["field"] == "observation_text"


def test_appraise_endpoint_include_decision_must_be_bool(app_client) -> None:
    app, _ = app_client
    response = _call(
        app,
        "POST",
        "/v1/affect/appraise",
        json={"observation_text": "观测文本", "include_decision": "yes"},
    )
    assert response.status_code == 422, response.text
    _assert_envelope(response.json(), "motivation_event_invalid")


# --------------------------------------------------------------------------
# 鉴权
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/v1/affect/jev", {"question": {}, "observation_text": "观测"}),
        ("/v1/affect/appraise", {"observation_text": "观测"}),
    ],
)
def test_jev_routes_require_admin_key_from_non_loopback(app_client, path, payload) -> None:
    app, _ = app_client
    response = _call(app, "POST", path, client=REMOTE, json=payload)
    assert response.status_code == 403, response.text
    body = response.json()
    _assert_envelope(body, "privacy_authorization_required")
    assert body["details"]["reason"] == "admin_key_required"
