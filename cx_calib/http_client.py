"""标定服务 → 推理服务的极简 HTTP 客户端（标准库 `urllib`，不走系统代理）。

口径（与 Task 3/4 的联调环境一致）：
- 只用标准库：`urllib.request` + `asyncio.to_thread`（不引入 httpx/requests）；
- **不走系统代理**：每次请求都用 `ProxyHandler({})` 构造 opener，直连 `127.0.0.1`
  （等价于 `curl -NoProxy`，避免公司代理劫持本机回环）；
- 超时默认 60s（`DEFAULT_TIMEOUT_S`），调用方可按端点放宽（如 reload 的 900s）；
- 非 2xx → `HttpError(status=<code>, payload=<响应体>)`，网络不可达 → `HttpError(status=None)`，
  错误体若是 `{"error": {"code", ...}}` 原样带出，路由层据此透传错误码。
"""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import Any, Mapping

#: 默认单次请求超时（秒）
DEFAULT_TIMEOUT_S = 60.0


class HttpError(RuntimeError):
    """推理服务不可达或返回非 2xx。

    Attributes:
        status: HTTP 状态码；网络层失败（连不上 / 超时）为 `None`。
        payload: 解析后的响应体（能解析成 JSON 对象时）；否则为 `None`。
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        payload: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.payload = dict(payload) if isinstance(payload, Mapping) else None


def _opener() -> urllib.request.OpenerDirector:
    """不带任何代理的 opener（直连回环地址）。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _parse(raw: str) -> Any:
    """响应体 → JSON 值；解析失败返回 `None`。"""
    try:
        return json.loads(raw) if raw.strip() else None
    except json.JSONDecodeError:
        return None


def _call(
    base_url: str,
    path: str,
    *,
    method: str,
    payload: Mapping[str, Any] | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """同步发一次请求并把响应解析成对象（内部实现，异步侧用 `to_thread` 包一层）。"""
    url = base_url.rstrip("/") + path
    data = None if payload is None else json.dumps(dict(payload), ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json")
    try:
        with _opener().open(request, timeout=float(timeout_s)) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace") if exc.fp is not None else ""
        parsed = _parse(body)
        raise HttpError(
            f"{method} {url} 返回 HTTP {exc.code}",
            status=int(exc.code),
            payload=parsed if isinstance(parsed, Mapping) else None,
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise HttpError(f"{method} {url} 不可达: {reason}") from exc

    parsed = _parse(raw)
    if not isinstance(parsed, dict):
        raise HttpError(
            f"{method} {url} 响应不是 JSON 对象: {raw[:200]!r}",
            status=200,
        )
    return parsed


def post_json(
    base_url: str,
    path: str,
    payload: Mapping[str, Any],
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """同步 POST JSON（`activate` 在 `asyncio.to_thread` 里调用，不阻塞事件循环）。"""
    return _call(base_url, path, method="POST", payload=payload, timeout_s=timeout_s)


def get_json(
    base_url: str,
    path: str,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """同步 GET JSON。"""
    return _call(base_url, path, method="GET", timeout_s=timeout_s)


async def apost_json(
    base_url: str,
    path: str,
    payload: Mapping[str, Any],
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """异步 POST JSON（`asyncio.to_thread` 包同步实现）。"""
    return await asyncio.to_thread(post_json, base_url, path, payload, timeout_s=timeout_s)


async def aget_json(
    base_url: str,
    path: str,
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """异步 GET JSON（`asyncio.to_thread` 包同步实现）。"""
    return await asyncio.to_thread(get_json, base_url, path, timeout_s=timeout_s)


__all__ = [
    "DEFAULT_TIMEOUT_S",
    "HttpError",
    "aget_json",
    "apost_json",
    "get_json",
    "post_json",
]
