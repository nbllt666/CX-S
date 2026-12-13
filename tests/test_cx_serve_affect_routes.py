"""T6d/T7 端点装配：`/v1/affect/*` 六端点的 HTTP 契约（ASGITransport，不启真实端口）。

覆盖（对齐 `design/t7_precheck_service.md` §1.1 端点清单、§6 错误码、§8-3 管理鉴权）：

| 组 | 用例 | 数量 |
|---|---|---|
| 预检 | 形状 / 请求体非法 / A10 全过滤 / agent 未映射 | 4 |
| 绑定 | 提交成功 + 重放 / binding 不属于该 id / 篡改 payload | 3 |
| 只读 | ack 摘要 + 单 binding / ack 未签发 / capabilities | 3 |
| 判定 | 正向 / 负向 / 中性三组 / 0 档与 shadow / 旋钮越界 | 5 |
| 删除 | 未授权 / 两侧确认回执 / 对端未确认 / 同 id 重复 | 4 |
| 鉴权 | 非 loopback 四管理端点 403 / 带 Key 放行 | 2 |

判定口径：
- 成功体 `precheckResponse` 用 `public/schema/motivation_v2.schema.json#/definitions/precheckResponse`
  校验（形状由 T7 冻结，不在测试里另立形状）；
- 错误体一律 `errors.md` §4 版本化信封，`retry` 只取六值枚举；
- 事件循环用 `asyncio.run` + `httpx.ASGITransport`，不监听端口、不需要 pytest-asyncio。

运行：``$env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q tests/test_cx_serve_affect_routes.py``
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Mapping

import httpx
import pytest

from cx_serve import affect
from cx_serve.app import create_app
from cx_steer import affect as steer_affect
from cx_steer.ids import load_pairs
from cx_steer.types import CalibData, CalibLayer, Preset

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "public" / "schema" / "motivation_v2.schema.json"

#: 六值 retry 枚举（`errors.md` §2）
RETRY_VALUES = frozenset(
    {"no", "same_request_limited", "after_repair", "rearbitrate", "safe_restart_once", "poll"}
)

#: q36 实测 registry（与 T7 服务层用例同一份 pairs 口径）
PAIRS = {
    "slots": {
        "valence_pos": 3,
        "valence_neg": 7,
        "calm_pos": 1,
        "calm_neg": 11,
        "focus_pos": 5,
        "focus_neg": 9,
    },
    "valence_pair": {"a": "valence_pos", "b": "valence_neg", "cos": -0.42,
                     "mode": "independent", "layer_group": "QSA"},
    "calm_pair": {"a": "calm_pos", "b": "calm_neg", "cos": -0.33,
                  "mode": "independent", "layer_group": "QSA"},
    "focus_pair": {"a": "focus_pos", "b": "focus_neg", "cos": -0.27,
                   "mode": "independent", "layer_group": "QSA"},
}

PRESET = Preset(name="t7-draft", version=7, k_add=1.0, epsilon_gdn=0.05, epsilon_qsa=0.07)

SOURCES = {
    "dir_registry_sha256": "4" * 64,
    "calib_sha256": "5" * 64,
    "preset_sha256": "6" * 64,
    "mapping_ga_sha256": "7" * 64,
    "a10_probe_set_sha256": "8" * 64,
}

VECTOR_TABLE = {
    dir_id: hashlib.sha256(dir_id.encode("utf-8")).hexdigest()
    for dir_id in steer_affect.DIRECTION_ALLOWLIST
}

#: 三个方向同时命中（valence_neg / calm_neg / focus_neg）→ 3 个候选 / 3 个 binding
EPISODE = {
    "valence": -0.6,
    "arousal": 0.9,
    "control": 0.4,
    "certainty": 0.2,
    "confidence": 0.9,
    "state_version": 7,
}

INTENT = {
    "intent_id": "intent-routes-1",
    "intent_version": 3,
    "state_version": 7,
    "cxo_agent_id": "agent-1",
    "ttl_s": 30,
    "trace_id": "trace-precheck-1",
}

MAPPING_CONFIG = {
    "registry": {
        "slots": dict(PAIRS["slots"]),
        "calibrated": {dir_id: [1, 2] for dir_id in steer_affect.DIRECTION_ALLOWLIST},
    },
    "gate": {"now_ts": 0.0},
}

#: 判定三组的 episode（正向 / 负向 / 中性）
POSITIVE_EPISODE = {"valence": 0.6, "arousal": 0.2, "confidence": 0.9}
NEGATIVE_EPISODE = {"valence": -0.7, "arousal": 0.9, "confidence": 0.9}
NEUTRAL_EPISODE = {"valence": 0.0, "arousal": 0.5, "confidence": 0.9}

LOOPBACK = ("127.0.0.1", 51234)
REMOTE = ("10.1.2.3", 40100)


# --------------------------------------------------------------------------
# 夹具
# --------------------------------------------------------------------------
class Clock:
    """可推进的确定性时钟（TTL 判定不依赖 sleep）。"""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.value = float(start)

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> float:
        self.value += float(seconds)
        return self.value


def model_block(profile, *, engine: str = "strata_q36", compat: str = "3" * 64) -> dict[str, Any]:
    """执行制品里的 `model` 段（与 T7 服务层用例同口径）。"""
    return {
        "tag": profile.model_tag,
        "engine": engine,
        "engine_patch_sha256": "1" * 64,
        "main_weights_sha256": "2" * 64,
        "vision_weights_sha256": None,
        "compat_sha256": compat,
    }


def make_calib(profile) -> CalibData:
    """铺满全部层的标定量（编译候选需要）。"""
    layers = {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=0.1,
            h_norm=1.1,
            sigma=0.5,
        )
        for layer in range(profile.num_layers)
    }
    return CalibData(layers=layers, tau_gdn=2.2952701745209176, tau_qsa=4.673939163447486)


def make_ctx(profile) -> steer_affect.SteeringContext:
    """编译上下文（agent 11 / kappa 0.8，与映射表一致）。"""
    return steer_affect.SteeringContext(
        profile=profile,
        registry=load_pairs(PAIRS),
        calib=make_calib(profile),
        preset=PRESET,
        model=model_block(profile),
        sources=dict(SOURCES),
        vector_table_sha256=dict(VECTOR_TABLE),
        agent_id=11,
        rules_version=3,
        request_id=0,
        kappa=0.8,
    )


def compiler_for(profile) -> Callable[[Any], steer_affect.ExecutionArtifact]:
    """真实候选编译器（按 payload 现算 hash）。"""
    ctx = make_ctx(profile)
    return lambda candidate: steer_affect.compile_candidate(candidate, ctx)


class Attestations:
    """按实际 payload 现算"通过态" A10 报告（负向用例可换成 `lambda payload: None`）。"""

    def __init__(self, *, verdict: str = "pass", a10_status: str = "passed") -> None:
        self.verdict = verdict
        self.a10_status = a10_status

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        sources = dict(payload.get("sources") or {})
        model = dict(payload.get("model") or {})
        return {
            "a10_attestation_id": "a10-routes",
            "candidate_execution_hash": steer_affect.execution_hash(payload),
            "report_sha256": "a" * 64,
            "verdict": self.verdict,
            "a10_status": self.a10_status,
            "coverage": {"mode": "exact", "spec_count": 1, "probe_count": 4},
            "model_tag": model.get("tag"),
            "engine": model.get("engine"),
            "dir_registry_sha256": sources.get("dir_registry_sha256"),
            "calib_sha256": sources.get("calib_sha256"),
            "a10_probe_set_sha256": sources.get("a10_probe_set_sha256"),
        }


def make_services(
    profile,
    *,
    attestations: Any = None,
    mapping: Mapping[str, Any] | None = None,
    config: Mapping[str, Any] | None = None,
) -> affect.AffectServices:
    """按端点装配口径构造 affect 服务（真实 PrecheckService + 真实删除 store）。"""
    settings: dict[str, Any] = {
        "compiler": compiler_for(profile),
        "attestations": Attestations() if attestations is None else attestations,
        "cx_agent_mapping": {"agent-1": 11} if mapping is None else dict(mapping),
        "mapping_config": MAPPING_CONFIG,
        "precheck_epoch": 3,
        "intent_ttl_s": 30,
        "a10_cache_ttl_s": 300,
        "decision_config": {"top_k": 1},
    }
    settings.update(dict(config or {}))
    return affect.build_services(
        config=settings,
        model_tag=profile.model_tag,
        engine="strata_q36",
        n_streams=1,
        bind_ack=False,
        clock=Clock(),
    )


def make_app(
    profile,
    *,
    services: affect.AffectServices | None = None,
    **service_config: Any,
) -> tuple[Any, affect.AffectServices]:
    """构造应用并注入 affect 服务（覆写 `app.state.cx_affect`，不走真实端口）。"""
    settings = {"allow_non_loopback": False}
    settings.update(dict(service_config))
    app = create_app(
        settings,
        {"profile": profile, "model_tag": profile.model_tag},
        SimpleNamespace(name="strata_q36"),
        None,
    )
    app.state.cx_affect = services if services is not None else make_services(profile)
    return app, app.state.cx_affect


def call(
    app,
    method: str,
    path: str,
    *,
    client: tuple[str, int] = LOOPBACK,
    **kwargs: Any,
) -> httpx.Response:
    """用 ASGITransport 发一次请求（每个用例独立事件循环，不启真实端口）。"""

    async def _run() -> httpx.Response:
        """在独立事件循环里完成一次 ASGI 调用。"""
        transport = httpx.ASGITransport(app=app, client=client)
        async with httpx.AsyncClient(transport=transport, base_url="http://cx-serve") as http:
            return await http.request(method, path, **kwargs)

    return asyncio.run(_run())


def first_candidate() -> Any:
    """EPISODE 命中后的首个候选（与预检编译的候选同源）。"""
    selection = steer_affect.select_directions(dict(EPISODE), None, MAPPING_CONFIG)
    assert selection.candidates
    return selection.candidates[0]


def compiled_payload(profile) -> dict[str, Any]:
    """与预检同一编译器产出的 payload（用于 bind 的 R2 校验）。"""
    return copy.deepcopy(compiler_for(profile)(first_candidate()).payload)


def precheck(app, *, intent: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """走一次成功预检，返回响应体。"""
    response = call(
        app,
        "POST",
        "/v1/affect/precheck",
        json={
            "intent": dict(intent or INTENT),
            "episode": dict(EPISODE),
            "state_version": 7,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def assert_envelope(body: Mapping[str, Any], code: str) -> None:
    """版本化信封的形状与取值（`errors.md` §4）。"""
    assert body["error_code"] == code, body
    assert body["schema_version"] == 1
    assert isinstance(body["message"], str) and body["message"]
    assert body["retry"] in RETRY_VALUES, body["retry"]
    assert isinstance(body["trace_id"], str)
    if "parent_code" in body:
        assert body["parent_code"] == "model_incompatible"


def validate_precheck_response(response: Mapping[str, Any]) -> list[str]:
    """用 `motivation_v2.schema.json#/definitions/precheckResponse` 校验响应形状。"""
    return _validate_definition(response, "precheckResponse")


def validate_deletion_receipt(receipt: Mapping[str, Any]) -> list[str]:
    """用 `motivation_v2.schema.json#/definitions/deletionReceipt` 校验回执形状。"""
    return _validate_definition(receipt, "deletionReceipt")


def _validate_definition(payload: Mapping[str, Any], definition: str) -> list[str]:
    """按指定 definition 校验（冻结 schema 是唯一形状真相源）。"""
    jsonschema = pytest.importorskip("jsonschema")
    document = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    root = dict(document)
    root["$ref"] = f"#/definitions/{definition}"
    validator = jsonschema.Draft7Validator(root)
    return [error.message for error in validator.iter_errors(payload)]


@pytest.fixture()
def app_client(qwen36):
    """默认装配（loopback / 管理映射 agent-1）的应用与服务。"""
    return make_app(qwen36)


# --------------------------------------------------------------------------
# 预检
# --------------------------------------------------------------------------
def test_precheck_returns_frozen_precheck_response_shape(app_client):
    """预检 200：`precheckResponse` 形状合规，`bindings` 与 `candidates` 一一对应。"""
    app, services = app_client

    body = precheck(app)

    assert validate_precheck_response(body) == []
    assert body["precheck"]["steer_request_id"] == 3 * affect.REQUEST_ID_STRIDE + 1
    assert len(body["bindings"]) == len(body["precheck"]["candidates"]) == 3
    for candidate, binding in zip(body["precheck"]["candidates"], body["bindings"]):
        assert candidate["a10_status"] == "passed"
        assert binding["candidate_execution_hash"] == candidate["candidate_execution_hash"]
        assert binding["status"] == "prepared"
        assert binding["cxo_agent_id"] == "agent-1"
        assert binding["engine_slot"] == 0
        assert binding["binding_id"].startswith(f"bind-{body['precheck']['steer_request_id']}-")
    assert len(services.bindings) == 3


def test_precheck_invalid_body_uses_versioned_envelope(app_client):
    """非对象字段 / 非 JSON 体：422 `motivation_event_invalid`（信封，不是旧 `{error:{}}`）。"""
    app, _ = app_client

    response = call(
        app,
        "POST",
        "/v1/affect/precheck",
        json={"intent": "not-an-object", "episode": dict(EPISODE), "state_version": 7},
    )
    assert response.status_code == 422
    body = response.json()
    assert_envelope(body, "motivation_event_invalid")
    assert body["details"]["field"] == "intent"
    assert "error" not in body  # 不得落到旧 direct 形态

    broken = call(
        app,
        "POST",
        "/v1/affect/precheck",
        content=b"{not json",
        headers={"content-type": "application/json"},
    )
    assert broken.status_code == 422
    assert_envelope(broken.json(), "motivation_event_invalid")
    assert broken.json()["details"]["reason"] == "invalid_json_body"


def test_precheck_all_candidates_filtered_is_409_without_precheck_response(qwen36):
    """A10 全过滤：409 `a10_unavailable`，响应体**不含** `precheckResponse`，清单走 details。"""
    services = make_services(qwen36, attestations=lambda payload: None)
    app, _ = make_app(qwen36, services=services)

    response = call(
        app,
        "POST",
        "/v1/affect/precheck",
        json={"intent": dict(INTENT), "episode": dict(EPISODE), "state_version": 7},
    )

    assert response.status_code == 409
    body = response.json()
    assert_envelope(body, "a10_unavailable")
    assert "precheck" not in body and "bindings" not in body
    assert body["details"]["chat_continues_null"] is True
    assert body["details"]["filtered_candidates"][0]["error_code"] == "a10_unavailable"
    assert body["trace_id"] == "trace-precheck-1"
    assert len(services.bindings) == 0


def test_precheck_unmapped_agent_is_422_after_repair(qwen36):
    """agent 未映射：422 `agent_mapping_missing`（`retry=after_repair`，不落 agent 1）。"""
    app, services = make_app(qwen36, services=make_services(qwen36, mapping={}))

    response = call(
        app,
        "POST",
        "/v1/affect/precheck",
        json={"intent": dict(INTENT), "episode": dict(EPISODE), "state_version": 7},
    )

    assert response.status_code == 422
    body = response.json()
    assert_envelope(body, "agent_mapping_missing")
    assert body["retry"] == "after_repair"
    assert body["details"]["cxo_agent_id"] == "agent-1"
    assert len(services.allocator) == 0  # 未签发任何 request id


# --------------------------------------------------------------------------
# 绑定
# --------------------------------------------------------------------------
def test_bind_commits_binding_and_burns_request_id(app_client):
    """bind 200：`status=committed` + 9 字段上下文；同 id 重放一律 409。"""
    app, services = app_client
    prechecked = precheck(app)
    binding = prechecked["bindings"][0]
    request_id = prechecked["precheck"]["steer_request_id"]
    payload = {"binding_id": binding["binding_id"], "steer_request_id": request_id,
               "candidate_execution_hash": binding["candidate_execution_hash"]}

    response = call(app, "POST", "/v1/affect/bind", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "committed"
    assert body["binding_id"] == binding["binding_id"]
    for name in affect.BINDING_CONTEXT_FIELDS:
        assert body[name] == binding[name]
    assert services.allocator.lookup(request_id).consumed is True

    replay = call(app, "POST", "/v1/affect/bind", json=payload)
    assert replay.status_code == 409
    assert_envelope(replay.json(), "decision_binding_rejected")


def test_bind_foreign_binding_id_is_request_id_not_issued(app_client):
    """binding 不属于该 request id：409 `request_id_not_issued`。"""
    app, _ = app_client
    prechecked = precheck(app)

    response = call(
        app,
        "POST",
        "/v1/affect/bind",
        json={
            "binding_id": "bind-other-1",
            "steer_request_id": prechecked["precheck"]["steer_request_id"],
        },
    )

    assert response.status_code == 409
    assert_envelope(response.json(), "request_id_not_issued")


def test_bind_tampered_payload_is_candidate_hash_mismatch(qwen36):
    """R2：join 前重算 hash 不等（layer 被改）→ 409 `candidate_hash_mismatch`。"""
    app, _ = make_app(qwen36)
    prechecked = precheck(app)
    binding = prechecked["bindings"][0]
    tampered = compiled_payload(qwen36)
    tampered["steer"]["units"][0]["layer"] = 6

    response = call(
        app,
        "POST",
        "/v1/affect/bind",
        json={
            "binding_id": binding["binding_id"],
            "steer_request_id": prechecked["precheck"]["steer_request_id"],
            "payload": tampered,
        },
    )

    assert response.status_code == 409
    body = response.json()
    assert_envelope(body, "candidate_hash_mismatch")
    assert body["details"]["binding_id"] == binding["binding_id"]


# --------------------------------------------------------------------------
# 只读（ack / capabilities）
# --------------------------------------------------------------------------
def test_ack_returns_summary_and_single_binding(app_client):
    """ack 200：摘要含全部 binding；带 `binding_id` 时返回 `issuedBinding`（只读免 Key）。"""
    app, _ = app_client
    prechecked = precheck(app)
    request_id = prechecked["precheck"]["steer_request_id"]

    summary = call(app, "GET", f"/v1/affect/ack?steer_request_id={request_id}", client=REMOTE)
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["steer_request_id"] == request_id
    assert body["consumed"] is False
    assert [item["binding_id"] for item in body["bindings"]] == [
        item["binding_id"] for item in prechecked["bindings"]
    ]

    single = call(
        app,
        "GET",
        f"/v1/affect/ack?steer_request_id={request_id}&binding_id={body['bindings'][0]['binding_id']}",
        client=REMOTE,
    )
    assert single.status_code == 200
    assert single.json()["status"] == "prepared"
    assert single.json()["steer_request_id"] == request_id


def test_ack_unknown_request_id_is_409(app_client):
    """未签发的 request id：409 `request_id_not_issued`（伪造 id 不认区间）。"""
    app, _ = app_client

    response = call(app, "GET", f"/v1/affect/ack?steer_request_id={2 ** 62}")

    assert response.status_code == 409
    assert_envelope(response.json(), "request_id_not_issued")


def test_capabilities_reports_model_and_bind_ack_false(app_client, qwen36):
    """capabilities 200：模型档 / 单流 / `bind_ack=false` ⇒ `ac14_proven=false`（只读）。"""
    app, _ = app_client

    response = call(app, "GET", "/v1/affect/capabilities", client=REMOTE)

    assert response.status_code == 200
    body = response.json()
    assert body["model"]["tag"] == qwen36.model_tag
    assert body["model"]["n_streams"] == 1
    assert body["affect"]["q36"] is True and body["affect"]["q4"] is False
    assert body["decision"]["bind_ack"] is False
    assert body["decision"]["ac14_proven"] is False
    assert body["agent_mapping"]["entries"] == {"agent-1": 11}
    assert body["unsupported_model_for_affect"] is None


# --------------------------------------------------------------------------
# 判定（三组）
# --------------------------------------------------------------------------
def _decide(app, episode: Mapping[str, Any], *, knob: Any = 0.6) -> dict[str, Any]:
    """走一次判定端点，返回响应体（成功时）。"""
    response = call(
        app,
        "POST",
        "/v1/affect/decision",
        json={
            "state": {"curiosity": 0.4, "fatigue": 0.3},
            "episode": dict(episode),
            "knob": knob,
            "context": {"trace_id": "trace-decision-1", "cxo_agent_id": "agent-1",
                        "state_version": 7, "intent_id": "intent-routes-1",
                        "intent_version": 3},
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_decision_positive_group(app_client):
    """判定正向组：词非空、`polarity=positive`、字段齐全且 `intent` 可校验。"""
    app, _ = app_client

    body = _decide(app, POSITIVE_EPISODE)

    assert body["polarity"] == "positive"
    assert body["emotion_word"] and body["dir_id"]
    assert isinstance(body["dir_slot"], int) and 0 <= body["dir_slot"] < 256
    assert 0.0 <= body["intensity"] <= 1.0
    assert body["trace_id"] == "trace-decision-1"
    assert body["config_version"] and body["rule_id"].startswith("emotion.")
    assert body["inject"] is True
    intent = body["intent"]
    assert intent["direction_selection"]["mode"] == "affect"
    assert intent["direction_selection"]["directions"][0]["dir_id"] == body["dir_id"]
    assert intent["intent_id"] == "intent-routes-1"


def test_decision_negative_group(app_client):
    """判定负向组：高唤醒负效价 → `polarity=negative` 且强度高于正向组。"""
    app, _ = app_client

    negative = _decide(app, NEGATIVE_EPISODE)
    positive = _decide(app, POSITIVE_EPISODE)

    assert negative["polarity"] == "negative"
    assert negative["emotion_word"] != positive["emotion_word"]
    assert negative["intensity"] > positive["intensity"]
    assert negative["valence"] < 0.0 < negative["arousal"]


def test_decision_neutral_group(app_client):
    """判定中性组：中性 episode 仍给出可解释的词，且与正负两组不同。"""
    app, _ = app_client

    neutral = _decide(app, NEUTRAL_EPISODE)
    positive = _decide(app, POSITIVE_EPISODE)
    negative = _decide(app, NEGATIVE_EPISODE)

    assert len({neutral["emotion_word"], positive["emotion_word"],
                negative["emotion_word"]}) == 3
    assert neutral["intensity"] <= max(positive["intensity"], negative["intensity"])
    assert neutral["catalog_version"] and neutral["catalog_sha256"]


def test_decision_knob_zero_and_shadow_do_not_inject(app_client):
    """旋钮 0 档 `c=0` 不注入；`mode=shadow` 只出影子（`inject=false`）。"""
    app, _ = app_client

    zero = _decide(app, POSITIVE_EPISODE, knob={"emotion_intensity": 0.0})
    assert zero["c"] == 0.0
    assert zero["inject"] is False
    assert zero["knob"]["inject"] is False

    shadow = _decide(app, POSITIVE_EPISODE, knob={"emotion_intensity": 0.6, "mode": "shadow"})
    assert shadow["shadow_only"] is True
    assert shadow["inject"] is False
    assert shadow["c"] > 0.0


def test_decision_knob_out_of_range_is_422(app_client):
    """旋钮越界：422 `motivation_event_invalid`，内部词只进 `details.code`。"""
    app, _ = app_client

    response = call(
        app,
        "POST",
        "/v1/affect/decision",
        json={"state": {}, "episode": dict(POSITIVE_EPISODE), "knob": 1.5},
    )

    assert response.status_code == 422
    body = response.json()
    assert_envelope(body, "motivation_event_invalid")
    assert body["details"]["code"] == "knob_out_of_range"
    assert body["error_code"] not in {"knob_out_of_range", "knob_rate_limited"}


# --------------------------------------------------------------------------
# 删除
# --------------------------------------------------------------------------
def test_delete_without_authorization_is_403(app_client):
    """删除未授权：403 `privacy_authorization_required`，不建回执。"""
    app, services = app_client

    response = call(
        app,
        "POST",
        "/v1/affect/delete",
        json={"deletion_id": "del-1", "authorized": False, "scope": "session"},
    )

    assert response.status_code == 403
    assert_envelope(response.json(), "privacy_authorization_required")
    assert services.deletions._receipts == {}


def test_delete_receipt_marks_old_refs_unreadable(app_client):
    """删除 200：两侧确认 → `deleted`（回执合规）+ 旧 ref 立即不可读。"""
    app, services = app_client
    ref = services.deletions.retention.put(
        "request_cache", request_id="req-1", trace_id="trace-1", payload={"text": "sensitive"}
    )
    assert services.deletions.retention.readable(ref) is True

    response = call(
        app,
        "POST",
        "/v1/affect/delete",
        json={
            "deletion_id": "del-2",
            "authorized": True,
            "cxo_delete_ok": True,
            "scope": "session",
            "trace_id": "trace-1",
            "refs": [ref],
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert validate_deletion_receipt(body) == []
    assert body["deletion_id"] == "del-2"
    assert body["status"] == "deleted"
    assert body["cxo_delete_ok"] is True
    assert body["cx_s_delete_ok"] is True
    assert body["all_old_refs_unreadable"] is True
    assert body["cx_s_deleted"] == 1
    assert body["failures"] == []
    assert services.deletions.retention.readable(ref) is False


def test_delete_without_counterpart_ack_is_pending_retry(app_client):
    """对端未确认删净（缺 `cxo_delete_ok`）：503 `deletion_failed`，回执只到 `pending_retry`。"""
    app, services = app_client

    response = call(
        app,
        "POST",
        "/v1/affect/delete",
        json={"deletion_id": "del-4", "authorized": True, "scope": "agent"},
    )

    assert response.status_code == 503
    body = response.json()
    assert_envelope(body, "deletion_failed")
    assert body["retry"] == "poll"
    assert body["details"]["status"] == "pending_retry"
    assert body["details"]["failures"] == ["cxo_delete_ok_false"]
    assert body["details"]["next_retry_at"]
    receipt = services.deletions.get("del-4")
    assert receipt.status == "pending_retry"
    assert receipt.cxo_delete_ok is False


def test_delete_duplicate_id_is_409(app_client):
    """同 `deletion_id` 重复提交：409 `deletion_in_progress`（回执不重写）。"""
    app, _ = app_client
    payload = {"deletion_id": "del-3", "authorized": True, "cxo_delete_ok": True,
               "scope": "agent"}

    first = call(app, "POST", "/v1/affect/delete", json=payload)
    assert first.status_code == 200
    epoch = first.json()["deletion_epoch"]

    second = call(app, "POST", "/v1/affect/delete", json=payload)
    assert second.status_code == 409
    body = second.json()
    assert_envelope(body, "deletion_in_progress")
    assert body["details"]["deletion_epoch"] == epoch


# --------------------------------------------------------------------------
# 鉴权（管理端点 vs 只读端点）
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/v1/affect/precheck", {"intent": dict(INTENT), "episode": dict(EPISODE),
                                 "state_version": 7}),
        ("/v1/affect/bind", {"binding_id": "bind-1", "steer_request_id": 1}),
        ("/v1/affect/decision", {"state": {}, "episode": dict(POSITIVE_EPISODE)}),
        ("/v1/affect/delete", {"deletion_id": "del-x", "authorized": True}),
    ],
)
def test_management_endpoints_require_admin_key_from_non_loopback(app_client, path, payload):
    """非 loopback 且未授权：四个管理端点一律 403（判定先于请求体校验）。"""
    app, _ = app_client

    response = call(app, "POST", path, client=REMOTE, json=payload)

    assert response.status_code == 403, response.text
    body = response.json()
    assert_envelope(body, "privacy_authorization_required")
    assert body["details"]["reason"] == "admin_key_required"
    assert body["details"]["allow_non_loopback"] is False
    assert "secret" not in response.text


def test_non_loopback_with_admin_key_is_allowed(qwen36, monkeypatch):
    """`allow_non_loopback=true` + 正确管理 Key：非 loopback 放行；错误 Key 仍 403。"""
    monkeypatch.setenv("CX_S_TEST_ADMIN_KEY", "s3cret-key")
    app, _ = make_app(
        qwen36,
        allow_non_loopback=True,
        cx_s_admin_api_key_env="CX_S_TEST_ADMIN_KEY",
    )
    body = {"state": {}, "episode": dict(POSITIVE_EPISODE), "knob": 0.6}

    allowed = call(
        app,
        "POST",
        "/v1/affect/decision",
        client=REMOTE,
        json=body,
        headers={"Authorization": "Bearer s3cret-key"},
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["emotion_word"]

    denied = call(
        app,
        "POST",
        "/v1/affect/decision",
        client=REMOTE,
        json=body,
        headers={"X-Admin-Key": "wrong"},
    )
    assert denied.status_code == 403
    assert "s3cret-key" not in denied.text
