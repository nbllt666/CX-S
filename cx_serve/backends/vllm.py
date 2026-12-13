"""vLLM 后端（`EngineBackend` 骨架，gate 后启用；v4.0 §5.1 / §11 A12）。

口径（写死）：
- 只做 **OpenAI 兼容转发**：`chat` / `chat_stream` 打 vLLM `/v1/chat/completions`；
- 进程形态二选一：配置了 `base_url` → 纯转发（远端/他进程 vLLM）；
  配置了 `launch{exe,args}` → 由本后端托管子进程（`start` / `stop`）；
- **不支持残差流注入**：`steer()` 抛 `SteerUnsupported`，`metrics()` 恒标 `steer_supported=false`，
  服务侧据此恒等回退（A12：不阻塞主线验收）；
- 传输层失败抛 `VLLMUnavailable`（服务层按引擎不可用映射 503）。

本文件只交付骨架与可注入 `httpx.AsyncClient` 的单测路径（不要求安装 vLLM）。
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator, Mapping

import httpx

from ..types import EngineStatus, GenRequest, GenResult, SteerPlan, Timings, TokenChunk

#: 单次生成默认超时（秒）
DEFAULT_TIMEOUT_S = 300.0

#: 子进程就绪轮询（秒）
DEFAULT_STARTUP_TIMEOUT_S = 180.0
DEFAULT_POLL_INTERVAL_S = 1.0


class SteerUnsupported(RuntimeError):
    """后端无残差流注入能力（vLLM gate 未通过）：服务侧恒等回退（A12）。"""


class VLLMUnavailable(RuntimeError):
    """vLLM 不可达 / 传输失败（服务层映射 503 结构化错误）。"""


class VLLMBackend:
    """vLLM OpenAI 兼容后端骨架（默认 Strata 之后的次引擎）。"""

    name = "vllm"
    steer_supported = False

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8000",
        model: str = "",
        api_key: str = "",
        timeout_s: float = DEFAULT_TIMEOUT_S,
        launch: Mapping[str, Any] | None = None,
        client: httpx.AsyncClient | None = None,
        startup_timeout_s: float = DEFAULT_STARTUP_TIMEOUT_S,
        poll_interval_s: float = DEFAULT_POLL_INTERVAL_S,
    ) -> None:
        self.base_url = str(base_url).rstrip("/")
        self.model = str(model)
        self.api_key = str(api_key)
        self.timeout_s = float(timeout_s)
        self.launch = dict(launch) if launch else None
        self.startup_timeout_s = float(startup_timeout_s)
        self.poll_interval_s = float(poll_interval_s)
        self._client = client
        self._owns_client = client is None
        self._proc: asyncio.subprocess.Process | None = None

    # ------------------------------------------------------------- 生命周期
    async def start(self) -> None:
        """有 `launch` 则拉起子进程并等到 `/health` 就绪；否则只做一次可达性探测。"""
        if self._proc is not None:
            return
        if self.launch:
            await self._spawn()
            return
        status = await self.health()
        if not status.ok:
            raise VLLMUnavailable(f"vLLM 不可达（{self.base_url}）：{status.message}")

    async def stop(self) -> None:
        """优雅停机：先关客户端，再 terminate 子进程（超时后 kill）。"""
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None
        proc = self._proc
        self._proc = None
        if proc is None or proc.returncode is not None:
            return
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=10.0)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()

    async def health(self) -> EngineStatus:
        """`GET /health`：ok → READY；进程已退出 → CRASHED；不可达 → DOWN。"""
        if self._proc is not None and self._proc.returncode is not None:
            return EngineStatus(
                ok=False,
                state="CRASHED",
                message=f"vLLM 进程退出 code={self._proc.returncode}",
                model=self.model,
                pid=self._proc.pid,
            )
        try:
            response = await self._http().get("/health")
        except Exception as exc:                          # noqa: BLE001 - 探测不抛
            return EngineStatus(ok=False, state="DOWN", message=str(exc), model=self.model)
        ok = response.status_code == 200
        return EngineStatus(
            ok=ok,
            state="READY" if ok else "UNHEALTHY",
            message="" if ok else f"GET /health → {response.status_code}",
            model=self.model,
            pid=(self._proc.pid if self._proc is not None else None),
            extra={"base_url": self.base_url},
        )

    # ------------------------------------------------------------------ 推理
    async def chat(self, req: GenRequest) -> GenResult:
        payload = self._payload(req, stream=False)
        started = time.perf_counter()
        try:
            response = await self._http().post("/v1/chat/completions", json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise VLLMUnavailable(f"vLLM chat 失败：{exc}") from exc
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)

        data = response.json()
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage") or {}
        return GenResult(
            text=str((choice.get("message") or {}).get("content") or ""),
            prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
            completion_tokens=int(usage.get("completion_tokens", 0) or 0),
            # vLLM 非流式不回报首 token 时刻：以端到端时延标注（口径记录在 metrics）
            timings=Timings(engine_first_token_ms=elapsed_ms),
            steer_ack={},
            audit={},
            finish_reason=str(choice.get("finish_reason") or "stop"),
        )

    def chat_stream(self, req: GenRequest) -> AsyncIterator[Any]:
        """SSE 转发（`AsyncIterator[TokenChunk]`）。"""
        return self._stream(req)

    async def _stream(self, req: GenRequest) -> AsyncIterator[TokenChunk]:
        payload = self._payload(req, stream=True)
        index = 0
        async with self._http().stream(
            "POST", "/v1/chat/completions", json=payload
        ) as response:
            if response.status_code != 200:
                await response.aread()
                raise VLLMUnavailable(
                    f"vLLM stream → {response.status_code}: {response.text[:200]}"
                )
            async for line in response.aiter_lines():
                text = line.strip()
                if not text or not text.startswith("data:"):
                    continue
                chunk = text[len("data:"):].strip()
                if chunk == "[DONE]":
                    break
                try:
                    data = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                choice = (data.get("choices") or [{}])[0]
                delta = choice.get("delta") or {}
                yield TokenChunk(
                    index=index,
                    text=str(delta.get("content") or ""),
                    finish_reason=choice.get("finish_reason"),
                )
                index += 1

    # ------------------------------------------------------------------ steer
    async def steer(self, plan: SteerPlan, request_id: int) -> dict[str, Any]:
        """vLLM 无残差流注入：恒等回退（A12 gate）。"""
        raise SteerUnsupported(
            "vLLM 后端不支持残差流注入（steer_supported=false）；服务侧恒等回退"
        )

    async def metrics(self) -> dict[str, Any]:
        return {
            "backend": self.name,
            "steer_supported": False,
            "base_url": self.base_url,
            "model": self.model,
            "managed": bool(self.launch),
        }

    # ---------------------------------------------------------------- 内部
    def _payload(self, req: GenRequest, *, stream: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": req.model or self.model,
            "messages": [
                {"role": msg.role, "content": msg.content} for msg in req.messages
            ],
            "max_tokens": int(req.max_tokens),
            "temperature": float(req.temperature),
            "top_p": float(req.top_p),
            "stream": bool(stream),
        }
        if req.stop:
            payload["stop"] = list(req.stop)
        return payload

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            headers = {"Accept": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            self._client = httpx.AsyncClient(
                base_url=self.base_url, timeout=self.timeout_s, headers=headers
            )
        return self._client

    async def _spawn(self) -> None:
        launch = self.launch or {}
        exe = launch.get("exe")
        if not isinstance(exe, str) or not exe:
            raise VLLMUnavailable("launch.exe 缺失（托管 vLLM 子进程必须给可执行文件）")
        args = [str(arg) for arg in (launch.get("args") or [])]
        self._proc = await asyncio.create_subprocess_exec(
            exe,
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        deadline = time.monotonic() + self.startup_timeout_s
        while time.monotonic() < deadline:
            if self._proc.returncode is not None:
                code = self._proc.returncode
                self._proc = None
                raise VLLMUnavailable(f"vLLM 启动即退出（code={code}）")
            if (await self.health()).ok:
                return
            await asyncio.sleep(self.poll_interval_s)
        raise VLLMUnavailable(f"vLLM 启动超时（>{self.startup_timeout_s}s）")


__all__ = ["SteerUnsupported", "VLLMBackend", "VLLMUnavailable"]
