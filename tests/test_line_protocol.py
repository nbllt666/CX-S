"""行协议（`EngineLineProtocol`）与 Strata 后端的编码约定测试。

引擎一律用 `python -c` 假引擎（无 GPU、无真实权重）：
- 正常 / JSON token / 纯文本 token / 超时 / 崩溃 / 取消 / 未知行；
- 后端用 `FakeProtocol` 覆盖 `GEN` 与 `STEER` 的编码（STEER 字段严格按 v4.0 §7.1）。
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
from pathlib import Path

import pytest

from cx_serve.backends.strata import (
    SteerUnsupported,
    StrataBackend,
    build_gen_payload,
    build_steer_payload,
)
from cx_serve.config import ModelConfig, ServiceConfig
from cx_serve.engine.line_protocol import (
    EngineDied,
    EngineLineProtocol,
    EngineStartTimeout,
    EngineSteerError,
    EngineTimeout,
    encode_gen,
    parse_line,
)
from cx_serve.types import ChatMessage, GenRequest, SteerPlan, TokenChunk
from cx_steer.types import InjectUnit

ROOT = Path(__file__).resolve().parents[1]

# 假引擎：`python -u -c <本脚本> <mode>`；stdin 行协议，stdout 回 READY / PP / T / DONE / STEER_OK
FAKE_ENGINE = r"""
import json, queue, sys, threading, time

mode = sys.argv[1] if len(sys.argv) > 1 else "ok"

def out(text):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()

if mode == "hang":
    time.sleep(30)
    sys.exit(0)

stop = threading.Event()
lines = queue.Queue()

def reader():
    for raw in sys.stdin:
        line = raw.strip()
        if line == "STOP":
            stop.set()
            continue
        if line == "QUIT":
            lines.put("__QUIT__")
            return
        if line:
            lines.put(line)

threading.Thread(target=reader, daemon=True).start()

out("INFO engine=fake-serve arch=fake backend=cuda model=fake layers=40 vocab=248320 session_reuse=1")
out("READY 8192 stop")

while True:
    line = lines.get()
    if line == "__QUIT__":
        break
    if line.startswith("STEER "):
        if mode == "no_steer":
            out("ERR expected: GEN <max_new> [key=value ...] <id,id,...>")
            continue
        try:
            obj = json.loads(line[len("STEER "):])
        except ValueError:
            out('STEER_ERR {"code":1,"message":"bad json"}')
            continue
        out("STEER_OK " + json.dumps({"request_id": obj.get("request_id"),
                                      "units": len(obj.get("units") or []),
                                      "loaded_dirs": 2}))
        continue
    if not line.startswith("GEN "):
        out("WHAT " + line)
        continue
    if mode == "crash":
        sys.exit(1)
    if mode == "slow":
        time.sleep(5)
        continue
    if mode == "noisy":
        out("NOISE not-a-protocol-line")
        out("some free text that is not a protocol line")
    words = line.split(" ")
    max_new = int(words[1])
    ids = [x for x in words[-1].split(",") if x]
    out("PP 0 %d 1.2 1234.5" % len(ids))
    n = min(max_new, 200) if mode == "stream" else min(max_new, 3)
    made = 0
    finish = "stop"
    for i in range(n):
        if stop.is_set():
            finish = "cancel"
            break
        if mode == "json":
            out("T " + json.dumps({"text": "t%d" % i, "token_id": 100 + i}))
        elif mode == "text":
            out("T word%d" % i)
        else:
            out("T %d" % (100 + i))
        made += 1
        if mode == "stream":
            time.sleep(0.01)
    out("STAT prefetch_hit=0 h2d_mb_per_tok=0.00 ssd_mb_per_tok=0 decode_tps=42.50 prefill_tps=100.0")
    out("DONE %d %d 1.2 3.4 %s 0 0 5 0 0" % (made, len(ids), finish))
"""


def fake_argv(mode: str = "ok") -> list[str]:
    return [sys.executable, "-u", "-c", FAKE_ENGINE, mode]


async def _start(mode: str = "ok", **kwargs) -> EngineLineProtocol:
    params = {"name": "fake", "ready_timeout_s": 20.0, "request_timeout_s": 10.0}
    params.update(kwargs)
    proto = EngineLineProtocol(**params)
    await proto.start(fake_argv(mode))
    return proto


# --------------------------------------------------------------------------- 纯解析


def test_parse_ready_info_progress_stat():
    ev = parse_line("READY 8192 stop")
    assert ev.kind == "ready"
    assert ev.payload["max_context"] == 8192
    assert ev.payload["capabilities"] == ["stop"]

    info = parse_line("INFO engine=strata-q4-lite-serve-0 arch=qwen4exp_q4_lite layers=40 vocab=248320")
    assert info.kind == "info"
    assert info.payload["kv"]["layers"] == 40
    assert info.payload["kv"]["engine"] == "strata-q4-lite-serve-0"

    pp = parse_line("PP 256 256 812.0 315.1")
    assert pp.kind == "progress"
    assert (pp.payload["done"], pp.payload["total"]) == (256, 256)
    assert pp.payload["ms"] == pytest.approx(812.0)

    stat = parse_line("STAT prefetch_hit=0 decode_tps=42.50 prefill_tps=100.0")
    assert stat.kind == "stat"
    assert stat.payload["kv"]["decode_tps"] == pytest.approx(42.5)


def test_parse_token_three_shapes():
    assert parse_line("T 248046").payload["token_id"] == 248046
    assert parse_line("T 248046").payload["text"] == ""

    js = parse_line('T {"text": "你好", "token_id": 7}')
    assert js.kind == "token"
    assert js.payload["token_id"] == 7
    assert js.payload["text"] == "你好"

    plain = parse_line("T 你好世界")
    assert plain.kind == "token"
    assert plain.payload["text"] == "你好世界"
    assert plain.payload["token_id"] is None

    # JSON 解析失败 → 按纯文本，不抛
    broken = parse_line('T {"text": broken')
    assert broken.kind == "token"
    assert broken.payload["text"] == '{"text": broken'


def test_parse_done_positional_and_json():
    ev = parse_line("DONE 3 12 45.6 78.9 stop 0 0 5 0 0")
    assert ev.kind == "done"
    payload = ev.payload
    assert payload["made"] == 3
    assert payload["prompt_tokens"] == 12
    assert payload["prompt_ms"] == pytest.approx(45.6)
    assert payload["decode_ms"] == pytest.approx(78.9)
    assert payload["finish"] == "stop"
    assert payload["reused"] == 5

    js = parse_line('DONE {"made": 2, "finish": "length", "prompt_tokens": 4}')
    assert js.payload["made"] == 2
    assert js.payload["finish"] == "length"


def test_parse_gen_json_and_space_form():
    space = parse_line("GEN 64 temperature=0.7 top_p=0.9 1,2,3")
    assert space.kind == "gen"
    assert space.payload["max_new"] == 64
    assert space.payload["sampling"]["temperature"] == pytest.approx(0.7)
    assert space.payload["ids"] == [1, 2, 3]

    js = parse_line('GEN {"max_new": 8, "ids": [5, 6]}')
    assert js.payload["max_new"] == 8
    assert js.payload["ids"] == [5, 6]


def test_parse_unknown_and_control_lines():
    assert parse_line("STEER_OK {\"units\": 1}").kind == "steer_ok"
    assert parse_line('STEER_ERR {"code": 3}').payload["payload"]["code"] == 3
    err = parse_line("ERR unsupported key min_p")
    assert err.kind == "error"
    assert "unsupported key" in err.payload["message"]
    assert parse_line("").kind == "unknown"
    assert parse_line("totally free text").kind == "unknown"


def test_encode_gen_matches_vendor_schema():
    line = encode_gen(
        {
            "max_new": 64,
            "ids": [1, 2, 3],
            "sampling": {"temperature": 0.7, "top_p": 1.0, "top_k": 999, "min_p": 0.0, "seed": 42},
        }
    )
    # 中性值不写（top_p=1.0 / min_p=0.0）；top_k 截到 64；末尾是逗号分隔 ids
    assert line == "GEN 64 temperature=0.7 top_k=64 seed=42 1,2,3"

    with pytest.raises(ValueError):
        encode_gen({"max_new": 4, "ids": []})
    with pytest.raises(ValueError):
        encode_gen({"max_new": -1, "ids": [1]})


# --------------------------------------------------------------------------- 异步协议


def test_request_streams_tokens_and_done():
    async def scenario():
        proto = await _start("ok")
        try:
            chunks: list[TokenChunk] = []

            async def on_token(chunk: TokenChunk) -> None:
                chunks.append(chunk)

            done = await proto.request(1, {"max_new": 3, "ids": [11, 12], "sampling": {}}, on_token)
            assert [c.token_id for c in chunks] == [100, 101, 102]
            assert [c.index for c in chunks] == [0, 1, 2]
            assert done["made"] == 3
            assert done["prompt_tokens"] == 2
            assert done["finish"] == "stop"
            assert done["reused"] == 5
            assert done["first_token_ms"] >= 0.0
            assert proto.state == "READY"
            assert proto.max_context == 8192
            assert proto.engine_info["layers"] == 40
        finally:
            await proto.stop(grace_s=5.0)

    asyncio.run(scenario())


def test_token_json_and_plain_text_shapes():
    async def scenario():
        for mode, expected in (("json", ["t0", "t1"]), ("text", ["word0", "word1"])):
            proto = await _start(mode)
            try:
                chunks: list[TokenChunk] = []

                async def on_token(chunk: TokenChunk) -> None:
                    chunks.append(chunk)

                await proto.request(7, {"max_new": 2, "ids": [1]}, on_token)
                assert [c.text for c in chunks] == expected
            finally:
                await proto.stop(grace_s=5.0)

    asyncio.run(scenario())


def test_start_timeout_raises_and_cleans_up():
    async def scenario():
        proto = EngineLineProtocol(name="hang", ready_timeout_s=0.4, request_timeout_s=1.0)
        with pytest.raises(EngineStartTimeout):
            await proto.start(fake_argv("hang"))
        assert not proto.is_alive
        assert proto.state == "CRASHED"

    asyncio.run(scenario())


def test_request_timeout_raises_engine_timeout():
    async def scenario():
        proto = await _start("slow", request_timeout_s=0.5)
        try:
            with pytest.raises(EngineTimeout):
                await proto.request(2, {"max_new": 4, "ids": [1, 2]})
        finally:
            await proto.stop(grace_s=5.0)

    asyncio.run(scenario())


def test_engine_death_wakes_waiter():
    async def scenario():
        proto = await _start("crash")
        try:
            with pytest.raises(EngineDied):
                await proto.request(3, {"max_new": 4, "ids": [1]})
            assert proto.state == "CRASHED"
            assert not proto.is_alive
        finally:
            await proto.stop(grace_s=5.0)

    asyncio.run(scenario())


def test_cancel_sends_stop_and_done_is_cancel():
    async def scenario():
        proto = await _start("stream", request_timeout_s=20.0)
        try:
            first = asyncio.Event()
            chunks: list[TokenChunk] = []

            async def on_token(chunk: TokenChunk) -> None:
                chunks.append(chunk)
                first.set()

            task = asyncio.create_task(proto.request(4, {"max_new": 200, "ids": [1]}, on_token))
            await asyncio.wait_for(first.wait(), timeout=10.0)
            assert await proto.cancel(4) is True
            done = await asyncio.wait_for(task, timeout=10.0)
            assert done["finish"] == "cancel"
            assert len(chunks) < 200
            # 同一连接可以继续用
            assert await proto.cancel(4) is False
        finally:
            await proto.stop(grace_s=5.0)

    asyncio.run(scenario())


def test_unknown_lines_do_not_break_request():
    async def scenario():
        proto = await _start("noisy")
        try:
            done = await proto.request(5, {"max_new": 2, "ids": [1, 2]})
            assert done["made"] == 2
            assert proto.unknown_lines, "未知行应被记录而不是崩溃"
        finally:
            await proto.stop(grace_s=5.0)

    asyncio.run(scenario())


def test_protocol_steer_ok_and_rejected():
    async def scenario():
        proto = await _start("ok")
        try:
            ack = await proto.steer({"v": 1, "request_id": 9, "enabled": True, "units": [{}]}, 9)
            assert ack["units"] == 1
            assert ack["loaded_dirs"] == 2
        finally:
            await proto.stop(grace_s=5.0)

        stock = await _start("no_steer")
        try:
            with pytest.raises(EngineSteerError):
                await stock.steer({"v": 1, "request_id": 10, "enabled": True}, 10)
        finally:
            await stock.stop(grace_s=5.0)

    asyncio.run(scenario())


# --------------------------------------------------------------------------- 后端编码


class FakeTokenizer:
    """最小 tokenizer：编码可预期，便于断言 GEN 的 ids 字段。"""

    def encode(self, text: str) -> list[int]:
        return [1000 + (ord(ch) % 100) for ch in text]

    def decode(self, ids) -> str:
        return "".join(chr(int(i) % 100) for i in ids)


class FakeProtocol:
    """替身：记录 GEN / STEER 行，按需回 token/DONE 或抛 STEER 错误。"""

    def __init__(self, *, answer_tokens=(100, 101, 102), steer_ack=None, steer_error=None):
        self.lines: list[str] = []
        self.answer_tokens = list(answer_tokens)
        self.steer_ack = steer_ack
        self.steer_error = steer_error
        self.requests: list[dict] = []

    async def request(self, req_id, payload, on_token=None, timeout_s=None):
        self.lines.append(encode_gen(payload))
        self.requests.append({"req_id": req_id, "payload": payload})
        for i, tok in enumerate(self.answer_tokens):
            if on_token is not None:
                await on_token(TokenChunk(index=i, text="", token_id=tok))
        return {
            "made": len(self.answer_tokens),
            "prompt_tokens": len(payload["ids"]),
            "prompt_ms": 1.0,
            "decode_ms": 2.0,
            "finish": "stop",
            "reused": 0,
            "first_token_ms": 3.5,
        }

    async def steer(self, payload, request_id, timeout_s=None):
        self.lines.append("STEER " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        if self.steer_error is not None:
            raise self.steer_error
        ack = dict(self.steer_ack or {})
        ack.setdefault("units", len(payload.get("units") or []))
        ack.setdefault("loaded_dirs", 1)
        return {**ack, "request_id": request_id}


def _model(tmp_path: Path, **overrides) -> ModelConfig:
    params = dict(
        name="qwen4",
        tag="qwen4:35a3b",
        backend="strata",
        exe=tmp_path / "strata-q4-lite",
        args=[],
        env={},
        gpu=[],
        pack_paths={},
        context_length=32768,
        n_streams=4,
    )
    params.update(overrides)
    return ModelConfig(**params)


def _service(tmp_path: Path) -> ServiceConfig:
    return ServiceConfig(
        host="127.0.0.1",
        port=8080,
        engine_timeout_s=5.0,
        restart_max=1,
        audit_path=tmp_path / "audit.jsonl",
        reports_dir=tmp_path,
        debug_mode=False,
        model_config_path=tmp_path / "model.yaml",
    )


def _plan(enabled: bool = True) -> SteerPlan:
    unit = InjectUnit(
        layer=31,
        dir_slot=3,
        layer_group=1,
        alpha_abs=0.12,
        g=1.18,
        g_raw=math.nan,
        p_bar=0.10,
        inv_sigma=2.0,
        clamp_lo=-1.40,
        clamp_hi=float("inf"),
        write_weight=(0.3, 0.4, 0.2, 0.1),
        unit_role=0,
        flags=1,
        pair_mode=0,
        opp_unit_index=-1,
        dir_id="d3",
    )
    return SteerPlan(
        enabled=enabled,
        units=[unit] if enabled else [],
        epsilon=(0.05, 0.05),
        omega_tilde_layer=[[0.25, 0.25, 0.25, 0.25] for _ in range(40)],
        tau_layer=[0.5 for _ in range(40)],
        audit={"enabled": True, "max_units": 64, "max_tokens": 4096},
    )


def test_backend_chat_encodes_gen_line(tmp_path):
    proto = FakeProtocol()
    backend = StrataBackend(_model(tmp_path), _service(tmp_path), protocol=proto, tokenizer=FakeTokenizer())
    req = GenRequest(
        model="qwen4:35a3b",
        messages=[ChatMessage(role="user", content="hi")],
        max_tokens=3,
        temperature=0.0,
        top_p=1.0,
        request_id=11,
    )

    result = asyncio.run(backend.chat(req))

    assert proto.lines[0].startswith("GEN 3 ")
    assert proto.lines[0].split(" ")[-1] == ",".join(str(t) for t in backend._encode_prompt(req.messages))
    assert result.prompt_tokens == len(backend._encode_prompt(req.messages))
    assert result.completion_tokens == 3
    assert result.timings.engine_first_token_ms == pytest.approx(3.5)
    assert result.finish_reason == "stop"
    assert result.steer_ack == {}          # 无 steer 不发 STEER 行
    assert len(proto.lines) == 1


def test_backend_chat_stream_yields_chunks(tmp_path):
    proto = FakeProtocol(answer_tokens=(7, 8))
    backend = StrataBackend(_model(tmp_path), _service(tmp_path), protocol=proto, tokenizer=FakeTokenizer())
    req = GenRequest(model="qwen4:35a3b", messages=[ChatMessage("user", "hi")], max_tokens=2)

    async def scenario():
        return [chunk async for chunk in backend.chat_stream(req)]

    chunks = asyncio.run(scenario())
    assert [c.token_id for c in chunks] == [7, 8]


def test_backend_steer_payload_matches_v4_section_7_1(tmp_path):
    proto = FakeProtocol()
    backend = StrataBackend(_model(tmp_path), _service(tmp_path), protocol=proto, tokenizer=FakeTokenizer())
    plan = _plan(enabled=True)

    ack = asyncio.run(backend.steer(plan, 88421))

    assert ack["units"] == 1
    assert ack["loaded_dirs"] == 1
    assert proto.lines[0].startswith("STEER ")
    payload = json.loads(proto.lines[0][len("STEER "):])

    # 顶层字段与顺序（v4.0 §7.1）
    assert list(payload) == [
        "v", "request_id", "enabled", "n_streams", "hidden",
        "epsilon", "units", "omega_tilde_layer", "tau_layer", "audit",
    ]
    assert payload["v"] == 1
    assert payload["request_id"] == 88421
    assert payload["enabled"] is True
    assert payload["n_streams"] == 4
    assert payload["hidden"] == 2048
    assert payload["epsilon"] == [0.05, 0.05]
    assert len(payload["omega_tilde_layer"]) == 40
    assert len(payload["tau_layer"]) == 40
    assert payload["audit"] == {"enabled": True, "max_units": 64, "max_tokens": 4096}

    unit = payload["units"][0]
    assert list(unit) == [
        "layer", "dir_slot", "layer_group", "alpha_abs", "g", "g_raw", "p_bar", "inv_sigma",
        "clamp_lo", "clamp_hi", "write_weight", "unit_role", "flags", "pair_mode", "opp_unit_index",
    ]
    assert unit["layer"] == 31
    assert unit["dir_slot"] == 3
    assert unit["layer_group"] == 1
    assert unit["write_weight"] == [0.3, 0.4, 0.2, 0.1]
    assert unit["g_raw"] is None                       # NaN → null（derived 单元）
    assert unit["clamp_lo"] == pytest.approx(-1.40)
    assert unit["clamp_hi"] is None                     # inf → null（单侧 clamp）


def test_backend_steer_disabled_only_sends_switch(tmp_path):
    proto = FakeProtocol()
    backend = StrataBackend(_model(tmp_path), _service(tmp_path), protocol=proto, tokenizer=FakeTokenizer())

    asyncio.run(backend.steer(_plan(enabled=False), 5))

    payload = json.loads(proto.lines[0][len("STEER "):])
    assert payload == {
        "v": 1,
        "request_id": 5,
        "enabled": False,
        "n_streams": 4,
        "hidden": 2048,
        "epsilon": [0.05, 0.05],
        "units": [],
    }


def test_backend_steer_unsupported_degrades(tmp_path):
    proto = FakeProtocol(steer_error=EngineSteerError("引擎拒绝 STEER: unsupported line"))
    backend = StrataBackend(_model(tmp_path), _service(tmp_path), protocol=proto, tokenizer=FakeTokenizer())
    req = GenRequest(
        model="qwen4:35a3b",
        messages=[ChatMessage("user", "hi")],
        max_tokens=2,
        request_id=12,
        steer=_plan(enabled=True),
    )

    with pytest.raises(SteerUnsupported):
        asyncio.run(backend.steer(_plan(enabled=True), 12))

    result = asyncio.run(backend.chat(req))
    assert result.steer_ack["applied"] is False
    assert result.steer_ack["degraded"] is True
    assert "STEER" in result.steer_ack["reason"]
    # 降级后仍继续推理：STEER 行 + GEN 行
    assert len(proto.lines) == 3
    assert proto.lines[-1].startswith("GEN 2 ")

    metrics = asyncio.run(backend.metrics())
    assert metrics["steer"]["degraded"] == 1
    assert metrics["steer"]["last_error"]


def test_backend_metrics_aggregate(tmp_path):
    proto = FakeProtocol()
    backend = StrataBackend(_model(tmp_path, ttft_target_ms=900.0), _service(tmp_path),
                            protocol=proto, tokenizer=FakeTokenizer())
    req = GenRequest(model="qwen4:35a3b", messages=[ChatMessage("user", "hi")], max_tokens=2)
    asyncio.run(backend.chat(req))

    metrics = asyncio.run(backend.metrics())
    assert metrics["backend"] == "strata"
    assert metrics["requests"] == 1
    assert metrics["tokens"] == 3
    assert metrics["ttft_ms"]["count"] == 1
    assert metrics["ttft_ms"]["p50"] == pytest.approx(3.5)
    assert metrics["ttft_ms"]["basis"] == "critical"
    assert metrics["ttft_ms"]["target"] == pytest.approx(900.0)
    assert metrics["decode_tps"] > 0
    assert metrics["engine"]["state"] in {"STOPPED", "READY", "STARTING", "CRASHED"}


def test_build_gen_payload_requires_ids_from_tokenizer():
    req = GenRequest(model="qwen4:35a3b", messages=[ChatMessage("user", "hi")], max_tokens=4)
    payload = build_gen_payload(req, [1, 2, 3])
    assert payload["max_new"] == 4
    assert payload["ids"] == [1, 2, 3]
    assert payload["sampling"] == {"temperature": 0.7, "top_p": 0.95}


def test_build_steer_payload_shape_helper():
    payload = build_steer_payload(_plan(enabled=True), 1, hidden=2048, n_streams=4)
    assert payload["units"][0]["write_weight"] == [0.3, 0.4, 0.2, 0.1]
    assert payload["omega_tilde_layer"][0] == [0.25, 0.25, 0.25, 0.25]
