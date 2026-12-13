"""`cx_serve` HTTP 层契约（FakeBackend，不依赖 GPU / 引擎）+ vLLM 骨架（httpx MockTransport）。

覆盖：/v1/models、非流式 usage 加总、SSE、steer 省略 400、系数类字段 400、
/v1/debug/steer 404/200、引擎不可用 503、后端不支持注入的恒等回退、指标与审计端点。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from cx_steer.adapter import SteerAdapter
from cx_steer.audit import check_ttft_breakdown
from cx_steer.compiler import SteerCompiler
from cx_steer.ids import load_pairs
from cx_steer.presets import load_presets
from cx_steer.types import CalibData, CalibLayer
from cx_serve.app import create_app
from cx_serve.backends.vllm import SteerUnsupported, VLLMBackend, VLLMUnavailable
from cx_serve.steering import SteeringOrchestrator
from cx_serve.types import (
    ChatMessage,
    EngineStatus,
    GenRequest,
    GenResult,
    SteerPlan,
    Timings,
    TokenChunk,
)

PAIRS = {
    "valence_pair": {
        "a": "valence_pos",
        "b": "valence_neg",
        "cos": -0.42,
        "mode": "independent",
        "layer_group": "QSA",
    },
    "calm_pair": {
        "a": "calm",
        "b": "tense",
        "cos": -0.97,
        "mode": "bipolar",
        "layer_group": "GDN",
    },
}

PRESET_DOC = {
    "presets": [
        {"name": "cat_daily", "version": 12, "k_add": 1.0,
         "epsilon": {"GDN": 0.05, "QSA": 0.07}},
    ],
    "agents": [{"agent_id": 1, "preset": "cat_daily", "auto_authorize": False}],
}

COEFFS = {"kappa": 0.8, "dirs": {"valence_pos": {"alpha_norm": 0.012, "g_raw": 2.0}}}

LAYER = 31

COMPAT = {
    "model_id": "Qwen/Qwen4-35B-A3B",
    "sha256": "c" * 64,
    "chat_template_sha256": "0" * 64,
    "dir_registry_sha256": "d" * 64,
    "mapping_GA_sha256": "a" * 64,
    "assistant_axis_sha256": "b" * 64,
    "tau_calib_meta_sha256": "e" * 64,
    "projection_path": "A",
    "revision": "rev-1",
    "directions_gguf": "data/generated/demo/cx-o-vectors.gguf",
}


class EngineDied(RuntimeError):
    """引擎进程崩溃 / 重启窗口（服务层须映射 503）。"""


class FakeBackend:
    """`EngineBackend` 测试替身：固定文本、固定首 token 时延、可注入失败。"""

    name = "fake"

    def __init__(
        self,
        *,
        text: str = "hello",
        chat_error: Exception | None = None,
        steer_error: Exception | None = None,
        health_ok: bool = True,
    ) -> None:
        self.text = text
        self.chat_error = chat_error
        self.steer_error = steer_error
        self.health_ok = health_ok
        self.steer_calls: list[tuple[int, int]] = []
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def health(self) -> EngineStatus:
        return EngineStatus(
            ok=self.health_ok,
            state="READY" if self.health_ok else "CRASHED",
            model="qwen4:35a3b",
        )

    async def chat(self, req: GenRequest) -> GenResult:
        if self.chat_error is not None:
            raise self.chat_error
        return GenResult(
            text=self.text,
            prompt_tokens=7,
            completion_tokens=3,
            timings=Timings(engine_first_token_ms=12.5),
            finish_reason="stop",
        )

    def chat_stream(self, req: GenRequest):
        return self._stream()

    async def _stream(self):
        for index, piece in enumerate(("he", "llo")):
            yield TokenChunk(
                index=index,
                text=piece,
                finish_reason=("stop" if index == 1 else None),
            )

    async def steer(self, plan: SteerPlan, request_id: int) -> dict:
        if self.steer_error is not None:
            raise self.steer_error
        self.steer_calls.append((request_id, len(plan.units)))
        return {"request_id": request_id, "units": len(plan.units), "loaded_dirs": 1}

    async def metrics(self) -> dict:
        return {"steer_supported": True, "backend": self.name}


# ---------------------------------------------------------------------------
# 装配
# ---------------------------------------------------------------------------
def make_calib(profile) -> CalibData:
    def stats(streams: int) -> dict[str, float]:
        if streams == 1:
            return {"w0": 1.0}
        return {f"w{i}": float(streams - i) for i in range(streams)}

    layers = {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=0.1,
            h_norm=2.0,
            sigma=0.5,
            write_gate_stats=stats(profile.n_streams),
        )
        for layer in range(profile.num_layers)
    }
    return CalibData(layers=layers, tau_gdn=0.7, tau_qsa=1.3)


def make_orchestrator(profile, tmp_path, *, debug_mode=False, coeffs=COEFFS):
    registry = load_pairs(PAIRS)
    calib = make_calib(profile)
    presets = load_presets(PRESET_DOC)
    compiler = SteerCompiler(
        profile, registry, calib, presets["cat_daily"], SimpleNamespace(projection_path="A")
    )
    adapter = SteerAdapter(
        profile,
        registry,
        calib,
        presets,
        {int(presets["cat_daily"].version): compiler},
        debug_mode=debug_mode,
    )
    return SteeringOrchestrator(
        profile,
        registry,
        calib,
        presets,
        COMPAT,
        adapter,
        audit_path=tmp_path / "audit_logs.jsonl",
        debug_mode=debug_mode,
        coeffs=coeffs,
    )


def make_client(
    profile,
    tmp_path,
    *,
    debug_mode: bool = False,
    backend: FakeBackend | None = None,
    coeffs=COEFFS,
):
    orch = make_orchestrator(profile, tmp_path, debug_mode=debug_mode, coeffs=coeffs)
    service_config = {
        "debug_mode": debug_mode,
        "audit_path": str(tmp_path / "audit_logs.jsonl"),
        "host": "127.0.0.1",
        "port": 8080,
        # 隔离仓库里的持久化 override，测试只读 tmp
        "gain_override_path": str(tmp_path / "gain_override.json"),
    }
    model_config = {"profile": profile, "model_tag": profile.model_tag}
    backend = backend if backend is not None else FakeBackend()
    return TestClient(create_app(service_config, model_config, backend, orch)), backend, orch


def chat_body(profile, steer: object = "__default__", **extra) -> dict:
    payload: dict = {
        "model": profile.model_tag,
        "messages": [{"role": "user", "content": "hi"}],
        "steer": (
            {
                "request_id": 88421,
                "agent_id": 1,
                "enabled": True,
                "layers": [{"layer": LAYER, "layer_group": "QSA", "dirs": ["valence_pos"]}],
            }
            if steer == "__default__"
            else steer
        ),
    }
    payload.update(extra)
    return payload


@pytest.fixture(params=["qwen4", "qwen36"], ids=["qwen4", "qwen36"])
def profile(request):
    return request.getfixturevalue(request.param)


# ---------------------------------------------------------------------------
# 元信息 / 健康
# ---------------------------------------------------------------------------
def test_models_endpoint(profile, tmp_path):
    client, _, _ = make_client(profile, tmp_path)
    response = client.get("/v1/models")

    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "list"
    card = body["data"][0]
    assert card["id"] == profile.model_tag
    assert card["object"] == "model"
    assert card["owned_by"] == "cx-serve"
    assert card["context_length"] == profile.max_position_embeddings
    assert card["n_streams"] == profile.n_streams


def test_healthz_reports_backend_and_compat(profile, tmp_path):
    client, _, orch = make_client(profile, tmp_path)
    body = client.get("/healthz").json()

    assert body["status"] == "ok"
    assert body["backend"] == "fake"
    assert body["engine"]["state"] == "READY"
    assert body["model"] == profile.model_tag
    assert body["compat_sha256"] == COMPAT["sha256"]
    assert body["n_streams"] == profile.n_streams
    assert body["debug_mode"] is False
    assert body["state_epoch"] == orch.state_epoch


# ---------------------------------------------------------------------------
# 非流式
# ---------------------------------------------------------------------------
def test_non_stream_200_and_usage_contract(profile, tmp_path):
    client, backend, orch = make_client(profile, tmp_path)
    response = client.post("/v1/chat/completions", json=chat_body(profile))

    assert response.status_code == 200
    payload = response.json()
    assert payload["object"] == "chat.completion"
    assert payload["model"] == profile.model_tag
    assert payload["choices"][0]["message"] == {"role": "assistant", "content": "hello"}
    assert payload["choices"][0]["finish_reason"] == "stop"

    usage = payload["usage"]
    assert usage["steer_ack"]["applied"] is True
    assert usage["steer_ack"]["units"] == 2
    assert usage["steer_ack"]["layers"] == 1
    assert usage["steer_ack"]["kappa"] == pytest.approx(0.8)
    assert usage["steer_ack"]["device_flag"] is True
    assert usage["restore_calls"] == 0
    assert usage["state_epoch"] == 1
    assert usage["degraded"] is False
    assert usage["degraded_reason"] == ""
    assert usage["audit_truncated"] is False
    assert usage["incremental_tokens"] == 0
    assert usage["prefix_tokens_total"] == 0
    assert usage["graph"] == "engine"
    assert usage["ttft_breakdown_basis"] == "critical"
    assert set(usage["ttft_breakdown_ms"]) == {"queue", "compile", "engine_first_token"}
    check_ttft_breakdown(
        usage["ttft_breakdown_ms"], usage["ttft_ms"], usage["ttft_breakdown_basis"]
    )
    assert sum(usage["ttft_breakdown_ms"].values()) == pytest.approx(usage["ttft_ms"], abs=1e-6)
    assert usage["ttft_breakdown_ms"]["engine_first_token"] == pytest.approx(12.5)
    assert backend.steer_calls == [(1, 2)]                 # GEN 前已下发 STEER
    assert orch.state_epoch == 1


def test_ttft_metrics_and_audit_recent(profile, tmp_path):
    client, _, _ = make_client(profile, tmp_path)
    client.post("/v1/chat/completions", json=chat_body(profile))

    metrics = client.get("/v1/metrics/ttft").json()
    assert metrics["basis"] == "critical"
    assert metrics["window"] == 200
    assert metrics["rounds"] == 1
    assert metrics["ttft_ms"]["p50"] is not None
    assert metrics["ttft_ms"]["p95"] is not None
    assert set(metrics["breakdown_ms"]) == {"queue", "compile", "engine_first_token"}

    recent = client.get("/v1/audit/recent", params={"limit": 5}).json()
    assert recent["count"] == 1
    row = recent["rows"][0]
    assert row["request_id"] == 88421
    assert row["steer_ack"]["applied"] is True
    assert row["restore_calls"] == 0
    assert row["state_epoch"] == 1


# ---------------------------------------------------------------------------
# SSE
# ---------------------------------------------------------------------------
def test_stream_sse_chunks_and_done(profile, tmp_path):
    client, _, _ = make_client(profile, tmp_path)
    response = client.post(
        "/v1/chat/completions", json=chat_body(profile, stream=True)
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    text = response.text
    assert text.endswith("data: [DONE]\n\n")

    events = [
        line[len("data: "):]
        for line in text.split("\n\n")
        if line.startswith("data: ")
    ]
    assert events[-1] == "[DONE]"

    chunks = [json.loads(item) for item in events[:-1]]
    assert [chunk["choices"][0]["delta"]["content"] for chunk in chunks[:-1]] == ["he", "llo"]
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"

    usage = chunks[-1]["usage"]
    assert chunks[-1]["choices"] == []
    assert usage["steer_ack"]["applied"] is True
    assert usage["restore_calls"] == 0
    assert usage["state_epoch"] == 1
    assert sum(usage["ttft_breakdown_ms"].values()) == pytest.approx(usage["ttft_ms"], abs=1e-6)


# ---------------------------------------------------------------------------
# 400 / 503
# ---------------------------------------------------------------------------
def test_missing_steer_is_400(profile, tmp_path):
    client, backend, _ = make_client(profile, tmp_path)
    body = {"model": profile.model_tag, "messages": [{"role": "user", "content": "hi"}]}
    response = client.post("/v1/chat/completions", json=body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "contract_error"
    assert "steer" in response.json()["error"]["message"]
    assert backend.steer_calls == []


@pytest.mark.parametrize("field", ["alpha_norm", "g_raw", "kappa", "coeff_override"])
def test_coeff_fields_are_400(profile, tmp_path, field):
    client, backend, _ = make_client(profile, tmp_path, debug_mode=True)
    steer = {
        "enabled": True,
        "layers": [{"layer": LAYER, "dirs": [{"id": "valence_pos", field: 0.5}]}],
    }
    response = client.post("/v1/chat/completions", json=chat_body(profile, steer=steer))

    assert response.status_code == 400
    assert field in response.json()["error"]["message"]
    assert backend.steer_calls == []


def test_model_mismatch_is_400(profile, tmp_path):
    client, _, _ = make_client(profile, tmp_path)
    body = chat_body(profile)
    body["model"] = "not-my-model"
    response = client.post("/v1/chat/completions", json=body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "model_mismatch"


def test_engine_died_maps_to_503(profile, tmp_path):
    backend = FakeBackend(chat_error=EngineDied("engine crashed"))
    client, _, _ = make_client(profile, tmp_path, backend=backend)
    response = client.post("/v1/chat/completions", json=chat_body(profile))

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "engine_unavailable"
    assert "engine crashed" in error["message"]


def test_backend_without_steer_falls_back_to_identity(profile, tmp_path):
    backend = FakeBackend(steer_error=SteerUnsupported("vLLM 无注入"))
    client, _, _ = make_client(profile, tmp_path, backend=backend)
    response = client.post("/v1/chat/completions", json=chat_body(profile))

    assert response.status_code == 200
    usage = response.json()["usage"]
    assert usage["steer_ack"]["applied"] is False
    assert usage["steer_ack"]["units"] == 0
    assert usage["degraded"] is True
    assert usage["degraded_reason"].startswith("steer_unsupported:")
    audit_path = tmp_path / "audit_logs.jsonl"
    row = json.loads(audit_path.read_text(encoding="utf-8").splitlines()[-1])
    assert row["degraded_reason"].startswith("steer_unsupported:")


class ChatInBackend(FakeBackend):
    """模拟 Strata：`steers_in_chat=True`，STEER 回执随 chat 结果/流首块返回。"""

    steers_in_chat = True

    def __init__(self, *, steer_ack: dict, **kwargs):
        super().__init__(**kwargs)
        self._steer_ack = steer_ack

    async def chat(self, req):
        result = await super().chat(req)
        result.steer_ack = dict(self._steer_ack)
        return result

    def chat_stream(self, req):
        ack = dict(self._steer_ack)

        async def generate():
            yield TokenChunk(index=0, text="", steer_ack=ack)
            async for chunk in FakeBackend.chat_stream(self, req):
                yield chunk

        return generate()


def test_chat_in_backend_degrade_is_visible_non_stream(profile, tmp_path):
    """GN-004 R1：Strata 后端返回 degraded ack 时，plan/usage/审计必须同步。"""
    ack = {"applied": False, "degraded": True, "reason": "STEER rejected: boom", "units": 0}
    backend = ChatInBackend(steer_ack=ack)
    client, _, _ = make_client(profile, tmp_path, backend=backend)

    response = client.post("/v1/chat/completions", json=chat_body(profile))

    assert response.status_code == 200
    usage = response.json()["usage"]
    assert usage["degraded"] is True
    assert usage["degraded_reason"].startswith("steer_unsupported:")
    assert usage["steer_ack"]["applied"] is False
    assert usage["steer_ack"]["units"] == 0
    row = json.loads((tmp_path / "audit_logs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert row["degraded"] is True
    assert row["degraded_reason"].startswith("steer_unsupported:")


def test_chat_in_backend_degrade_is_visible_stream(profile, tmp_path):
    """GN-004 R1（流式）：流首 ack 被吸收，末 usage 仍带 degraded/reason，且不发空内容分片。"""
    ack = {"applied": False, "degraded": True, "reason": "STEER rejected: boom", "units": 0}
    backend = ChatInBackend(steer_ack=ack)
    client, _, _ = make_client(profile, tmp_path, backend=backend)

    with client.stream(
        "POST", "/v1/chat/completions", json={**chat_body(profile), "stream": True}
    ) as response:
        assert response.status_code == 200
        documents = []
        for line in response.iter_lines():
            if line.startswith("data:") and line[5:].strip() != "[DONE]":
                documents.append(json.loads(line[5:].strip()))

    content = "".join(
        (doc.get("choices") or [{}])[0].get("delta", {}).get("content", "")
        for doc in documents
        if doc.get("choices")
    )
    assert content == "hello"
    usage_doc = next(doc for doc in documents if not doc.get("choices"))
    usage = usage_doc["usage"]
    assert usage["degraded"] is True
    assert usage["degraded_reason"].startswith("steer_unsupported:")
    assert usage["steer_ack"]["applied"] is False


def test_units_exceeded_returns_422_and_skips_engine(profile, tmp_path):
    """D1：全层请求超 64 unit → 422 units_exceeded，不再 200 + 零注入。"""
    client, backend, orch = make_client(profile, tmp_path)
    payload = chat_body(
        profile,
        steer={
            "enabled": True,
            "layers": [
                {"layer": layer, "dirs": [{"id": "valence_pos"}]}
                for layer in range(1, profile.num_layers)
            ],
        },
    )

    response = client.post("/v1/chat/completions", json=payload)

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "units_exceeded"
    assert "max_units=64" in error["message"]
    assert backend.steer_calls == []
    assert not (tmp_path / "audit_logs.jsonl").exists()


# ---------------------------------------------------------------------------
# /v1/debug/steer
# ---------------------------------------------------------------------------
def test_debug_route_absent_without_debug_mode(profile, tmp_path):
    client, _, _ = make_client(profile, tmp_path, debug_mode=False)
    response = client.post(
        "/v1/debug/steer", json={"enabled": False}
    )
    assert response.status_code == 404


def test_debug_override_route_returns_ack(profile, tmp_path):
    client, _, orch = make_client(profile, tmp_path, debug_mode=True)
    body = {
        "request_id": 90001,
        "agent_id": 1,
        "enabled": True,
        "layers": [
            {
                "layer": LAYER,
                "dirs": [
                    {
                        "id": "valence_pos",
                        "coeff_override": {"alpha_norm": 0.012, "g_raw": 1.5},
                    }
                ],
            }
        ],
    }
    response = client.post("/v1/debug/steer", json=body)

    assert response.status_code == 200
    payload = response.json()
    ack = payload["steer_ack"]
    assert ack["applied"] is True
    assert ack["units"] == 2
    assert ack["layers"] == 1
    assert ack["kappa"] == 1.0                            # coeff_override.kappa 缺省 1.0
    assert ack["device_flag"] is True
    assert payload["degraded"] is False
    assert len(payload["units"]) == 2
    assert orch.state_epoch == 0                          # debug 通道不落审计、不推进 epoch


# ---------------------------------------------------------------------------
# 真实配置 / 产物装配（ServiceConfig + ModelConfig + data/generated/demo）
# ---------------------------------------------------------------------------
def test_app_assembles_from_real_configs_and_demo_artifacts(qwen4, tmp_path):
    from pathlib import Path

    from cx_serve.config import load_model_config, load_service_config

    root = Path(__file__).resolve().parents[1]
    service = load_service_config("configs/service.yaml")
    model_config = load_model_config("configs/models/qwen4.yaml")
    orch = SteeringOrchestrator.from_paths(
        qwen4,
        pairs_path=root / "data/generated/demo/pairs.json",
        calib_path=root / "data/generated/demo/calib.json",
        presets_doc=PRESET_DOC,
        compat_path=root / "data/generated/demo/compat.json",
        audit_path=tmp_path / "audit_logs.jsonl",
        coeffs=COEFFS,
    )
    client = TestClient(create_app(service, model_config, FakeBackend(), orch))

    assert client.get("/v1/models").json()["data"][0]["id"] == "qwen4:35a3b"

    body = {
        "model": "qwen4:35a3b",
        "messages": [{"role": "user", "content": "hi"}],
        "steer": {
            "enabled": True,
            "layers": [{"layer": LAYER, "layer_group": "GDN", "dirs": ["valence_pos"]}],
        },
    }
    response = client.post("/v1/chat/completions", json=body)
    assert response.status_code == 200
    usage = response.json()["usage"]
    assert usage["steer_ack"]["applied"] is True
    assert usage["steer_ack"]["units"] == 2
    assert usage["degraded"] is False
    assert sum(usage["ttft_breakdown_ms"].values()) == pytest.approx(usage["ttft_ms"], abs=1e-6)

    row = client.get("/v1/audit/recent", params={"limit": 1}).json()["rows"][0]
    assert row["compat_sha256"] == "c5e376f37fc5d0f00ac14ce898a782b3936f76b52655529bd0eaec54bbadf9b4"
    assert row["layer_group_requested"] == {str(LAYER): "GDN"}
    assert row["layer_group_resolved"] == {str(LAYER): "QSA"}     # profile 权威覆写
    assert row["restore_calls"] == 0
    assert row["state_epoch"] == 1


# ---------------------------------------------------------------------------
# vLLM 骨架（httpx MockTransport）
# ---------------------------------------------------------------------------
def _vllm_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/health":
        return httpx.Response(200, json={"status": "ok"})
    if request.url.path == "/v1/chat/completions":
        payload = json.loads(request.content.decode("utf-8"))
        if payload.get("stream"):
            body = (
                'data: {"choices":[{"delta":{"content":"hi"},"finish_reason":null}]}\n\n'
                'data: {"choices":[{"delta":{"content":"!"},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(
                200, content=body.encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "pong"}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            },
        )
    return httpx.Response(404, json={"detail": "not found"})


def _vllm_backend(**kwargs) -> VLLMBackend:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(_vllm_handler), base_url="http://vllm.local"
    )
    return VLLMBackend(base_url="http://vllm.local", model="qwen4:35a3b", client=client, **kwargs)


def _gen_request() -> GenRequest:
    return GenRequest(
        model="qwen4:35a3b", messages=[ChatMessage(role="user", content="hi")]
    )


def test_vllm_start_health_and_chat():
    import asyncio

    backend = _vllm_backend()

    async def run():
        await backend.start()
        status = await backend.health()
        result = await backend.chat(_gen_request())
        return status, result

    status, result = asyncio.run(run())
    assert status.ok is True
    assert status.state == "READY"
    assert result.text == "pong"
    assert result.prompt_tokens == 5
    assert result.completion_tokens == 2
    assert result.timings.engine_first_token_ms >= 0.0


def test_vllm_chat_stream_yields_chunks():
    import asyncio

    backend = _vllm_backend()

    async def run():
        return [chunk async for chunk in backend.chat_stream(_gen_request())]

    chunks = asyncio.run(run())
    assert [chunk.text for chunk in chunks] == ["hi", "!"]
    assert chunks[-1].finish_reason == "stop"
    assert [chunk.index for chunk in chunks] == [0, 1]


def test_vllm_steer_is_unsupported_and_metrics_flag_false():
    import asyncio

    backend = _vllm_backend()
    with pytest.raises(SteerUnsupported):
        asyncio.run(backend.steer(SteerPlan(enabled=False), 1))
    metrics = asyncio.run(backend.metrics())
    assert metrics["steer_supported"] is False
    assert metrics["backend"] == "vllm"


def test_vllm_transport_failure_is_unavailable():
    import asyncio

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(boom), base_url="http://vllm.local"
    )
    backend = VLLMBackend(base_url="http://vllm.local", client=client)

    with pytest.raises(VLLMUnavailable):
        asyncio.run(backend.chat(_gen_request()))
