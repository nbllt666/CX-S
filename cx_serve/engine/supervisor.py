"""引擎进程托管：启动 / 健康状态机 / 崩溃自动重启 / 优雅停机。

状态机（`EngineStatus.state` 取值）：

    STARTING ──READY──▶ READY ──崩溃──▶ CRASHED ──重启──▶ STARTING ...
       │                                  │
       └──重试用尽 / stop()──▶ CRASHED/STOPPED ◀──stop()

- 启动失败按指数退避重试，重试次数上限 = `ServiceConfig.restart_max`。
- 运行期崩溃由 watchdog 发现，同样受 `restart_max` 上限约束。
- 每次启动一份 `data/reports/engine-<model>-<时间戳>.log`（引擎 stderr + 协议行）。
- `on_ready(protocol)` 在每次 READY 之后调用，供后端加载方向表 / 校验 compat。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable

from cx_serve.config import REPO_ROOT, ModelConfig, ServiceConfig
from cx_serve.engine.line_protocol import EngineError, EngineLineProtocol
from cx_serve.types import EngineStatus

LOG = logging.getLogger("cx_serve.engine.supervisor")

ReadyHook = Callable[[EngineLineProtocol], Awaitable[None] | None]
ProtocolFactory = Callable[..., EngineLineProtocol]


class EngineState(str, Enum):
    STARTING = "STARTING"
    READY = "READY"
    CRASHED = "CRASHED"
    STOPPED = "STOPPED"


class EngineStartError(RuntimeError):
    """重试用尽仍无法启动 / 恢复引擎。"""


class EngineSupervisor:
    """一个模型引擎子进程的生命周期托管。"""

    def __init__(
        self,
        model: ModelConfig,
        service: ServiceConfig | None = None,
        *,
        protocol_factory: ProtocolFactory | None = None,
        on_ready: ReadyHook | None = None,
        ready_timeout_s: float | None = None,
        restart_backoff_s: float = 1.0,
        restart_backoff_max_s: float = 30.0,
        poll_interval_s: float = 0.05,
        cwd: Path | str | None = None,
        log_dir: Path | str | None = None,
    ) -> None:
        self.model = model
        self.service = service
        self.restart_max = int(service.restart_max if service is not None else 3)
        self.request_timeout_s = float(service.engine_timeout_s if service is not None else 120.0)
        self.debug_mode = bool(service.debug_mode if service is not None else False)
        reports_dir = Path(log_dir) if log_dir is not None else (
            Path(service.reports_dir) if service is not None else REPO_ROOT / "data" / "reports"
        )
        self.reports_dir = reports_dir
        self.cwd = Path(cwd) if cwd is not None else REPO_ROOT
        self.ready_timeout_s = float(ready_timeout_s) if ready_timeout_s is not None else 900.0
        self.restart_backoff_s = float(restart_backoff_s)
        self.restart_backoff_max_s = float(restart_backoff_max_s)
        self.poll_interval_s = float(poll_interval_s)

        self._protocol_factory: ProtocolFactory = protocol_factory or EngineLineProtocol
        self._on_ready = on_ready
        self._protocol: EngineLineProtocol | None = None
        self._state = EngineState.STOPPED
        self._attempts = 0          # 本次 start() 的启动尝试次数
        self._restarts = 0          # 运行期自动重启次数
        self._last_error = ""
        self._watchdog: asyncio.Task[None] | None = None
        self._restart_lock = asyncio.Lock()
        self._stop_requested = False

    # ---- 只读状态 -------------------------------------------------------
    @property
    def protocol(self) -> EngineLineProtocol | None:
        return self._protocol

    @property
    def state(self) -> EngineState:
        return self._state

    @property
    def restarts(self) -> int:
        return self._restarts

    def status(self) -> EngineStatus:
        proto = self._protocol
        alive = proto is not None and proto.is_alive
        protocol_state = proto.state if proto is not None else EngineState.STOPPED.value
        if self._state is EngineState.READY and not alive:
            state = EngineState.CRASHED.value
        else:
            state = self._state.value
        ok = state == EngineState.READY.value and alive and protocol_state == "READY"
        extra: dict[str, Any] = {
            "attempts": self._attempts,
            "restarts": self._restarts,
            "restart_max": self.restart_max,
            "protocol_state": protocol_state,
            "log_path": str(proto.log_path) if proto is not None and proto.log_path else "",
            "max_context": int(proto.max_context) if proto is not None else 0,
            "backend": self.model.backend,
            "gpu": list(self.model.gpu),
        }
        if proto is not None and proto.engine_info:
            extra["engine_info"] = dict(proto.engine_info)
        return EngineStatus(
            ok=ok,
            state=state,
            message=self._last_error if not ok else "",
            model=self.model.name,
            pid=proto.pid if proto is not None else None,
            extra=extra,
        )

    # ---- 生命周期 -------------------------------------------------------
    async def start(self) -> None:
        """启动引擎；启动失败按指数退避重试，重试用尽抛 `EngineStartError`。"""
        current = self._state
        proto = self._protocol
        if current is EngineState.READY and proto is not None and proto.is_alive:
            return
        self._stop_requested = False
        self._last_error = ""
        self._attempts = 0
        self._restarts = 0
        last_exc: BaseException | None = None
        while True:
            self._attempts += 1
            self._state = EngineState.STARTING
            try:
                await self._spawn()
            except (EngineError, OSError) as exc:
                last_exc = exc
                self._last_error = str(exc)
                LOG.warning("%s: 启动失败（第 %d 次）: %s", self.model.name, self._attempts, exc)
                if self._stop_requested:
                    self._state = EngineState.STOPPED
                    raise EngineStartError(f"{self.model.name}: 启动被中止") from exc
                if self._attempts > self.restart_max:
                    self._state = EngineState.CRASHED
                    raise EngineStartError(
                        f"{self.model.name}: 启动失败 {self._attempts} 次（restart_max={self.restart_max}）: {exc}"
                    ) from exc
                await asyncio.sleep(self._backoff(self._attempts))
                continue
            self._state = EngineState.READY
            self._ensure_watchdog()
            return

    async def stop(self) -> None:
        """优雅停机：停 watchdog、关引擎、状态置 STOPPED。"""
        self._stop_requested = True
        task = self._watchdog
        self._watchdog = None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        proto = self._protocol
        if proto is not None:
            with contextlib.suppress(Exception):
                await proto.stop(grace_s=5.0)
        self._state = EngineState.STOPPED
        LOG.info("%s: 引擎已停止", self.model.name)

    async def restart(self) -> None:
        """显式重启（不动 restart_max 配额，用于配置切换后的重新加载）。"""
        self._restarts = 0
        await self.stop()
        await self.start()

    # ---- 内部 -----------------------------------------------------------
    def _backoff(self, attempt: int) -> float:
        delay = self.restart_backoff_s * (2 ** max(0, attempt - 1))
        return min(delay, self.restart_backoff_max_s)

    def _log_path(self) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = self.reports_dir / f"engine-{self.model.name}-{stamp}.log"
        if path.exists():
            path = self.reports_dir / f"engine-{self.model.name}-{stamp}-{int(time.time() * 1000) % 1000}.log"
        return path

    async def _spawn(self) -> None:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        proto = self._protocol_factory(
            request_timeout_s=self.request_timeout_s,
            ready_timeout_s=self.ready_timeout_s,
            log_path=self._log_path(),
            name=self.model.name,
        )
        await proto.start(
            self.model.argv(),
            cwd=self.cwd,
            env=self.model.process_env(),
        )
        self._protocol = proto
        if self._on_ready is not None:
            result = self._on_ready(proto)
            if asyncio.iscoroutine(result):
                await result
        LOG.info("%s: READY (pid=%s, log=%s)", self.model.name, proto.pid, proto.log_path)

    def _ensure_watchdog(self) -> None:
        if self._watchdog is not None and not self._watchdog.done():
            return
        self._watchdog = asyncio.get_running_loop().create_task(
            self._watch(), name=f"cx-serve-watchdog-{self.model.name}"
        )

    async def _watch(self) -> None:
        while not self._stop_requested:
            await asyncio.sleep(self.poll_interval_s)
            if self._stop_requested:
                return
            proto = self._protocol
            if proto is None:
                continue
            if proto.is_alive and proto.state == "READY":
                if self._state is not EngineState.READY:
                    self._state = EngineState.READY
                continue
            if proto.is_alive and proto.state == "STARTING":
                continue
            # 引擎死亡
            self._state = EngineState.CRASHED
            self._last_error = f"引擎异常退出（pid={proto.pid}, state={proto.state}）"
            LOG.warning("%s: %s", self.model.name, self._last_error)
            if self._restarts >= self.restart_max:
                self._last_error = f"{self._last_error}；重启次数已达上限 {self.restart_max}"
                LOG.error("%s: %s", self.model.name, self._last_error)
                return
            async with self._restart_lock:
                if self._stop_requested:
                    return
                self._restarts += 1
                delay = self._backoff(self._restarts)
                LOG.info("%s: %.2fs 后第 %d 次重启", self.model.name, delay, self._restarts)
                await asyncio.sleep(delay)
                if self._stop_requested:
                    return
                self._state = EngineState.STARTING
                try:
                    await self._spawn()
                except (EngineError, OSError) as exc:
                    self._last_error = str(exc)
                    self._state = EngineState.CRASHED
                    LOG.warning("%s: 重启失败: %s", self.model.name, exc)
                    continue
                self._state = EngineState.READY
                LOG.info("%s: 重启完成", self.model.name)

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"EngineSupervisor(model={self.model.name!r}, state={self._state.value})"


__all__ = ["EngineStartError", "EngineState", "EngineSupervisor"]
