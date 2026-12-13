"""`EngineSupervisor` 进程托管测试：启动重试、状态迁移、崩溃自动重启、日志落盘。

引擎一律用 `python -c` 假引擎（无 GPU）：`die_after_ready` / `die_once` / `crash_on_command`。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from cx_serve.config import ModelConfig, ServiceConfig
from cx_serve.engine.supervisor import EngineStartError, EngineState, EngineSupervisor

FAKE_ENGINE = r"""
import os, sys

mode = sys.argv[1]
marker = sys.argv[2] if len(sys.argv) > 2 else ""

def out(text):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()

out("INFO engine=fake-serve arch=fake backend=cuda layers=40 voice=0")

if mode == "die_before_ready":
    sys.exit(3)

out("READY 4096 stop")

if mode == "die_after_ready":
    sys.exit(3)

if mode == "die_once" and marker and not os.path.exists(marker):
    open(marker, "w").close()
    sys.exit(3)

for raw in sys.stdin:
    line = raw.strip()
    if line == "QUIT":
        break
    if line == "CRASHNOW":
        sys.exit(4)
    if line.startswith("GEN "):
        out("T 100")
        out("DONE 1 1 1.0 1.0 stop 0 0 0 0 0")
"""


def _model(tmp_path: Path, mode: str, extra: list[str] | None = None) -> ModelConfig:
    args = ["-u", "-c", FAKE_ENGINE, mode]
    if extra:
        args.extend(extra)
    return ModelConfig(
        name="fake",
        tag="qwen4:35a3b",
        backend="strata",
        exe=Path(sys.executable),
        args=args,
        env={"FAKE_TEST_ENV": "1"},
        gpu=[0],
        pack_paths={"main": "data/models/fake.strata"},
        context_length=4096,
        n_streams=4,
    )


def _service(tmp_path: Path, restart_max: int = 2) -> ServiceConfig:
    return ServiceConfig(
        host="127.0.0.1",
        port=8080,
        engine_timeout_s=5.0,
        restart_max=restart_max,
        audit_path=tmp_path / "audit_logs.jsonl",
        reports_dir=tmp_path,
        debug_mode=False,
        model_config_path=tmp_path / "model.yaml",
    )


def _supervisor(tmp_path: Path, mode: str, *, restart_max: int = 2, extra: list[str] | None = None,
                on_ready=None) -> EngineSupervisor:
    return EngineSupervisor(
        _model(tmp_path, mode, extra),
        _service(tmp_path, restart_max=restart_max),
        on_ready=on_ready,
        ready_timeout_s=15.0,
        restart_backoff_s=0.02,
        restart_backoff_max_s=0.2,
        poll_interval_s=0.02,
    )


async def _wait_for(predicate, timeout: float = 15.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("等待条件超时")


def test_start_failure_retries_until_restart_max(tmp_path):
    sup = _supervisor(tmp_path, "die_before_ready", restart_max=2)

    async def scenario():
        with pytest.raises(EngineStartError):
            await sup.start()
        status = sup.status()
        assert status.ok is False
        assert status.state == EngineState.CRASHED.value
        assert status.extra["attempts"] == 3          # 首次 + restart_max 次重试
        assert status.message
        await sup.stop()

    asyncio.run(scenario())


def test_start_ready_callback_status_and_stop(tmp_path):
    ready_calls: list[object] = []
    sup = _supervisor(tmp_path, "ok", on_ready=lambda proto: ready_calls.append(proto))

    async def scenario():
        await sup.start()
        assert sup.state is EngineState.READY
        status = sup.status()
        assert status.ok is True
        assert status.state == EngineState.READY.value
        assert status.model == "fake"
        assert status.pid is not None
        assert status.extra["max_context"] == 4096
        assert status.extra["attempts"] == 1
        assert status.extra["restarts"] == 0
        assert ready_calls and ready_calls[0] is sup.protocol
        log_path = Path(status.extra["log_path"])
        assert log_path.is_file()
        assert log_path.parent == tmp_path
        assert log_path.name.startswith("engine-fake-")
        assert "READY" in log_path.read_text(encoding="utf-8", errors="replace")

        await sup.stop()
        assert sup.state is EngineState.STOPPED
        assert sup.status().ok is False
        assert sup.protocol is not None and sup.protocol.state == "STOPPED"
        assert sup.protocol.is_alive is False
        assert sup.protocol.process is not None and sup.protocol.process.returncode is not None

    asyncio.run(scenario())


def test_watchdog_restarts_crashed_engine(tmp_path):
    sup = _supervisor(tmp_path, "ok", restart_max=2)

    async def scenario():
        await sup.start()
        proto = sup.protocol
        await proto.send("CRASHNOW")
        await _wait_for(lambda: not proto.is_alive)
        await _wait_for(lambda: sup.state is EngineState.READY and sup.restarts == 1)
        status = sup.status()
        assert status.ok is True
        assert status.extra["restarts"] == 1
        assert status.pid != proto.pid
        await sup.stop()

    asyncio.run(scenario())


def test_watchdog_respects_restart_max_zero(tmp_path):
    sup = _supervisor(tmp_path, "ok", restart_max=0)

    async def scenario():
        await sup.start()
        proto = sup.protocol
        await proto.send("CRASHNOW")
        await _wait_for(lambda: sup.state is EngineState.CRASHED)
        await asyncio.sleep(0.2)
        assert sup.restarts == 0
        assert sup.state is EngineState.CRASHED
        assert sup.status().ok is False
        await sup.stop()

    asyncio.run(scenario())


def test_restart_reloads_engine(tmp_path):
    sup = _supervisor(tmp_path, "ok", restart_max=1)

    async def scenario():
        await sup.start()
        first = sup.protocol.pid
        await sup.restart()
        assert sup.state is EngineState.READY
        assert sup.protocol.pid != first
        assert sup.status().extra["attempts"] == 1
        await sup.stop()

    asyncio.run(scenario())


def test_status_before_start_is_stopped(tmp_path):
    sup = _supervisor(tmp_path, "ok")

    async def scenario():
        status = sup.status()
        assert status.ok is False
        assert status.state == EngineState.STOPPED.value
        assert status.pid is None

    asyncio.run(scenario())
