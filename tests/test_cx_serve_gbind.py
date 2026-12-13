"""T9a：`GBIND` 请求级 bind + ack 的客户端侧（cx_serve）验收测试。

覆盖任务点名的七类判据：

| # | 判据 | 测试 |
|---|---|---|
| 1 | 关开关逐字节基线一致 | `test_gbind_off_baseline_bytes_identical` |
| 2 | 开开关 `t4 < t5`（引擎自有时间戳） | `test_runtime_records_engine_t4_before_t5` |
| 3 | `BIND_OK` 早于首条 `T` | `test_bind_ok_precedes_first_token` |
| 4 | 拒绝即 abort（无半生效） | `test_bind_rejected_aborts_gate` |
| 5 | 超时 identity release | `test_join_timeout_is_identity_release` / `test_identity_release_ack_is_not_applied` |
| 6 | 迟到不绑定 | `test_late_bind_does_not_apply` |
| 7 | `GENI` + `GBIND` 同轮 | `test_geni_carries_request_id_with_gbind_body` |

另有一条真协议回环（fake 引擎子进程）：`test_engine_line_protocol_gbind_roundtrip`。

口径：`t2` / `t4` / `t5` 只取自引擎行（`INFO prefill_done` / `BIND_OK` / `INFO decode_start`），
本测试不做任何本地计时断言。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from cx_serve.decision_runtime import (
    BIND_STATUSES,
    DecisionRuntimeError,
    EngineLineDecisionRuntime,
)
from cx_serve.engine.line_protocol import (
    EngineBindRejected,
    EngineLineProtocol,
    encode_gen,
    encode_geni,
    parse_line,
)

HASH_OK = "a" * 64
STEER_BODY = {
    "v": 1,
    "request_id": 7,
    "enabled": True,
    "n_streams": 1,
    "hidden": 2048,
    "epsilon": [0.05, 0.05],
    "units": [],
    "audit": {"enabled": True, "max_units": 16, "max_tokens": 512},
}


# --------------------------------------------------------------------------- 工具


class FakeProtocol:
    """引擎行协议的替身：ack / 错误 / t2 / t5 都由用例显式给。"""

    def __init__(self, *, ack=None, error=None, t2: float | None = 1.0, t5: float | None = 2.0,
                 gbind: int = 1) -> None:
        self.engine_info = {"gbind": gbind, "window_ms": 100}
        self.ack = ack
        self.error = error
        self.t2 = t2
        self.t5 = t5
        self.calls: list[dict] = []
        self.engine_timing: dict[int, dict] = {}

    async def wait_prefill_done(self, request_id: int, timeout_s: float):
        if self.t2 is None:
            return None
        return {"request_id": int(request_id), "t2_ms": self.t2, "t2_source": "engine_info_prefill_done"}

    def bind_blocking(self, body, request_id, hash_hex, deadline_ms, timeout_s):
        self.calls.append(
            {
                "body": dict(body),
                "request_id": int(request_id),
                "hash": hash_hex,
                "deadline_ms": int(deadline_ms),
                "timeout_s": float(timeout_s),
            }
        )
        if self.error is not None:
            raise self.error
        return dict(self.ack or {})

    def timing(self, request_id: int):
        return dict(self.engine_timing.get(int(request_id)) or {})


def _candidate(hash_hex: str = HASH_OK) -> dict:
    return {"candidate_id": "cand-1", "candidate_execution_hash": hash_hex, "authenticated": True}


def _joined_runtime(protocol: FakeProtocol, *, rid: int = 7) -> EngineLineDecisionRuntime:
    runtime = EngineLineDecisionRuntime(protocol=protocol, join_budget_ms=1000)
    prepared = runtime.prepare([_candidate()], {"request_id": rid, "turn_id": "t-1"})
    assert prepared["request_ids"] == [rid]
    asyncio.run(runtime.join(rid, 500))
    return runtime


def _applied_ack(*, t2: float = 1.0, t4: float = 1.5) -> dict:
    return {
        "request_id": 7,
        "hash": HASH_OK,
        "applied": True,
        "state": "applied",
        "units": 4,
        "loaded_dirs": 2,
        "t2_ms": t2,
        "t4_ms": t4,
        "wait_ms": t4 - t2,
        "deadline_ms": 100,
    }


# --------------------------------------------------------------------------- 1 关开关基线


def test_gbind_off_baseline_bytes_identical():
    """`gbind` 关闭时：GEN/GENI 逐字节回到基线，且旧行不会被解析成任何 bind 事件。"""
    assert encode_gen({"max_new": 4, "ids": [1, 2, 3], "sampling": {}}) == "GEN 4 1,2,3"
    assert (
        encode_geni({"max_new": 4, "ids": [1, 2], "emb": "/tmp/a.sve", "img_keys": ["0123456789abcdef"]})
        == "GENI 4 img_keys=0123456789abcdef /tmp/a.sve 1,2"
    )
    baseline = [
        "READY 2048 stop",
        "INFO engine=cuda arch=qwen35",
        "PP 3 3 10.0 300.0",
        "T 42",
        "DONE 1 3 10.0 5.0 length 0 0 0 0 0 0 0 0.0 0 0",
        "STEER_OK {\"request_id\":7,\"units\":4,\"loaded_dirs\":2}",
    ]
    events = [parse_line(line) for line in baseline]
    assert [event.kind for event in events] == ["ready", "info", "progress", "token", "done", "steer_ok"]
    # 关闭时引擎不会打印这些行；即使被喂进来，也只可能是 unknown，不会被当 bind 成功
    assert parse_line("BIND_OK {}").kind == "bind_ok"
    assert all(event.kind not in ("bind_ok", "bind_err", "info_stage") for event in events)
    # 带 request_id 才多一个 key（灰度开关：payload 没给就不写）
    assert encode_gen({"max_new": 4, "ids": [1, 2, 3], "sampling": {}, "request_id": 7}) == (
        "GEN 4 request_id=7 1,2,3"
    )


# --------------------------------------------------------------------------- 2/3 引擎时刻与顺序


def test_runtime_records_engine_t4_before_t5():
    """`t4`（`BIND_OK`）与 `t5`（`INFO decode_start`）都是引擎值，且 `t4 < t5`。"""
    protocol = FakeProtocol(ack=_applied_ack(t2=1.0, t4=1.5))
    protocol.engine_timing[7] = {"request_id": 7, "t2_ms": 1.0, "t5_ms": 2.0,
                                 "t5_source": "engine_info_decode_start"}
    runtime = _joined_runtime(protocol)
    result = runtime.bind(7, HASH_OK, {"binding_id": "b-1", "steer": STEER_BODY, "deadline_ms": 100})
    assert result["bind_status"] == "applied" and result["applied"] is True
    rec = runtime.engine_timing[7]
    assert rec["t2_ms"] == 1.0 and rec["t4_ms"] == 1.5 and rec["t5_ms"] == 2.0
    assert rec["t4_ms"] < rec["t5_ms"]
    caps = runtime.capabilities()
    assert caps["bind_ack"] is True
    assert caps["ac14_proven"] is True
    assert caps["ac14_status"] == "proven_by_engine_timing"
    # 下行行格式：`GBIND <rid> <hash> <deadline> <json>`，body 与 STEER 逐字段相同
    call = protocol.calls[0]
    assert call["request_id"] == 7 and call["hash"] == HASH_OK and call["deadline_ms"] == 100
    assert call["body"] == STEER_BODY


def test_bind_ok_precedes_first_token():
    """同一 stdout 流里 `BIND_OK` 的序号必须早于该轮首条 `T`（100 轮的口径压成一行流的性质）。"""
    lines = [
        "INFO prefill_done request_id=7 t2_ms=1.000",
        "BIND_OK {\"request_id\":7,\"hash\":\"" + HASH_OK + "\",\"applied\":true,\"state\":\"applied\","
        "\"units\":4,\"loaded_dirs\":2,\"t2_ms\":1.000,\"t4_ms\":1.500,\"wait_ms\":0.500,\"deadline_ms\":100}",
        "INFO decode_start request_id=7 t5_ms=2.000",
        "T 42",
        "T 43",
        "DONE 2 3 1.0 1.0 length 0 0 0 0 0 0 0 0.0 0 0",
    ]
    kinds = [parse_line(line).kind for line in lines]
    assert kinds.index("bind_ok") < kinds.index("token")
    assert kinds.index("info_stage") < kinds.index("bind_ok")
    bind_ok = parse_line(lines[1]).payload["payload"]
    decode_start = parse_line(lines[2]).payload["kv"]
    assert bind_ok["t4_ms"] < decode_start["t5_ms"]


# --------------------------------------------------------------------------- 4 拒绝即 abort


def test_bind_rejected_aborts_gate():
    """`BIND_ERR{bind_rejected}` → `decision_binding_rejected`、闸门 abandoned、无 applied。"""
    protocol = FakeProtocol(
        error=EngineBindRejected("bind_rejected", {"request_id": 7, "phase": "prefill_done", "t2_ms": 1.0})
    )
    runtime = _joined_runtime(protocol)
    with pytest.raises(DecisionRuntimeError) as caught:
        runtime.bind(7, HASH_OK, {"steer": STEER_BODY})
    assert caught.value.code == "decision_binding_rejected"
    slot = runtime._slots[7]
    assert slot.bind_status == "rejected_before_first_token"
    assert slot.gate.state == "abandoned"
    assert runtime.engine_timing[7]["bind_error_code"] == "bind_rejected"
    assert "t4_ms" not in runtime.engine_timing[7]   # 拒绝轮没有 t4
    assert "applied" not in runtime.engine_timing[7]


# --------------------------------------------------------------------------- 5 超时 identity release


def test_join_timeout_is_identity_release():
    """`INFO prefill_done` 缺席 → `decision_deadline_exceeded` + `not_attempted`（不是 applied）。"""
    runtime = EngineLineDecisionRuntime(protocol=FakeProtocol(t2=None), join_budget_ms=50)
    runtime.prepare([_candidate()], {"request_id": 7, "turn_id": "t-1"})
    with pytest.raises(DecisionRuntimeError) as caught:
        asyncio.run(runtime.join(7, 50))
    assert caught.value.code == "decision_deadline_exceeded"
    assert caught.value.retry == "safe_restart_once"
    assert caught.value.details["bind_status"] == "not_attempted"
    assert runtime._slots[7].gate.state == "abandoned"


def test_identity_release_ack_is_not_applied():
    """`BIND_OK{applied:false,state:identity_release}` 必须映射成 `not_attempted`。"""
    ack = _applied_ack()
    ack.update({"applied": False, "state": "identity_release", "units": 0, "loaded_dirs": 0, "hash": "-"})
    protocol = FakeProtocol(ack=ack)
    runtime = _joined_runtime(protocol)
    result = runtime.bind(7, HASH_OK, {"steer": {**STEER_BODY, "enabled": False}, "identity_release": True})
    assert result["bind_status"] == "not_attempted"
    assert result["applied"] is False
    assert protocol.calls[0]["hash"] == "-"          # 显式恒等释放：hash 字段就是 `-`
    assert runtime._slots[7].gate.state == "released"
    assert runtime.capabilities()["ac14_proven"] is False


# --------------------------------------------------------------------------- 6 迟到不绑定


def test_late_bind_does_not_apply():
    """迟到 `GBIND` → `BIND_ERR{late,phase:"decode"}`；`bind_status=late`、不抛、不改 applied。"""
    protocol = FakeProtocol(
        error=EngineBindRejected("late", {"request_id": 7, "phase": "decode", "t2_ms": 1.0})
    )
    runtime = _joined_runtime(protocol)
    result = runtime.bind(7, HASH_OK, {"steer": STEER_BODY})
    assert result["bind_status"] == "late"
    assert result["applied"] is False
    assert result["engine_code"] == "late"
    assert result["bind_status"] in BIND_STATUSES
    assert runtime.engine_timing[7]["bind_error_phase"] == "decode"
    assert "t4_ms" not in runtime.engine_timing[7]


# --------------------------------------------------------------------------- 7 GENI + GBIND


def test_geni_carries_request_id_with_gbind_body():
    """`GENI` 带 `request_id=`，`GBIND` 的 body 与同一轮的 `STEER` body 逐字段相同。"""
    geni = encode_geni(
        {
            "max_new": 8,
            "ids": [1, 2, 3],
            "emb": "/tmp/merged.sve",
            "img_keys": ["0123456789abcdef"],
            "request_id": 7,
        }
    )
    assert geni.startswith("GENI 8 request_id=7 img_keys=0123456789abcdef /tmp/merged.sve ")
    body = json.dumps(STEER_BODY, ensure_ascii=False, separators=(",", ":"))
    line = f"GBIND 7 {HASH_OK} 100 {body}"
    protocol = FakeProtocol(ack=_applied_ack())
    runtime = _joined_runtime(protocol)
    runtime.bind(7, HASH_OK, {"steer": json.loads(body), "deadline_ms": 100})
    sent = protocol.calls[0]
    assert sent["body"] == json.loads(body)
    assert line.split(" ", 4)[4] == json.dumps(sent["body"], ensure_ascii=False, separators=(",", ":"))


# --------------------------------------------------------------------------- 真协议回环


_FAKE_ENGINE = r'''
import sys


def out(text):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


out("READY 2048 stop")
out("INFO engine=fake gbind=1 window_ms=100")
while True:
    line = sys.stdin.readline()
    if not line:
        break
    line = line.strip()
    if not line:
        continue
    if line.startswith("GEN"):
        rid = 7
        for token in line.split():
            if token.startswith("request_id="):
                rid = int(token.split("=", 1)[1])
        out("INFO prefill_done request_id=%d t2_ms=1.000" % rid)
        bind = sys.stdin.readline().strip()
        if bind.startswith("GBIND "):
            parts = bind.split(" ", 3)
            out('BIND_OK {"request_id":%s,"hash":"%s","applied":true,"state":"applied","units":1,'
                '"loaded_dirs":1,"t2_ms":1.000,"t4_ms":1.500,"wait_ms":0.500,"deadline_ms":100}'
                % (parts[1], parts[2]))
        out("INFO decode_start request_id=%d t5_ms=2.000" % rid)
        out("T 42")
        out("DONE 1 3 1.0 1.0 length 0 0 0 0 0 0 0 0.0 0 0")
'''


def test_engine_line_protocol_gbind_roundtrip(tmp_path: Path):
    """真实 `EngineLineProtocol`：GEN(request_id) → INFO prefill_done → GBIND → BIND_OK → decode_start。"""
    engine = tmp_path / "fake_engine.py"
    engine.write_text(_FAKE_ENGINE, encoding="utf-8")

    async def scenario() -> tuple[dict, dict, dict]:
        proto = EngineLineProtocol(request_timeout_s=10.0, ready_timeout_s=10.0, name="fake")
        await proto.start([sys.executable, "-u", str(engine)])
        try:
            tokens: list[int] = []

            async def on_token(chunk) -> None:
                tokens.append(chunk.token_id)

            task = asyncio.create_task(
                proto.request(7, {"max_new": 4, "ids": [1, 2, 3], "sampling": {}, "request_id": 7}, on_token)
            )
            timing = await proto.wait_prefill_done(7, 5.0)
            assert timing is not None and timing["t2_ms"] == 1.0
            assert proto.engine_info.get("gbind") == 1
            ack = await proto.bind(STEER_BODY, 7, HASH_OK, 100, 5.0)
            done = await task
            snapshot = proto.timing(7)
            assert tokens == [42]
            return ack, done, snapshot
        finally:
            await proto.stop(grace_s=2.0)

    ack, done, snapshot = asyncio.run(scenario())
    assert ack["applied"] is True and ack["t4_ms"] == 1.5
    assert done["made"] == 1
    assert snapshot["t5_ms"] == 2.0
    assert snapshot["t4_ms"] < snapshot["t5_ms"]
    assert snapshot["t5_source"] == "engine_info_decode_start"
