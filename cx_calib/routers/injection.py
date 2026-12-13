"""注入强度端点（Task 4）：`POST /v1/injection`、`GET /v1/injection`。

口径：
- 两个端点都是**代理**：白名单、A10 复算、越界拒绝都在推理服务侧裁决，这里只透传；
- `POST` 回 `{applied, a10_ratio, a10_skipped}`（推理侧 `422` 时错误体原样透传）；
- `GET` 回推理侧当前 override 与生效值；
- 推理服务不可达 → `502 {"error": {"code": "inference_unavailable", ...}}`。
"""

from __future__ import annotations

from typing import Any, Mapping

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import http_client, injection as injection_service
from . import calib_state, error_response

router = APIRouter(tags=["injection"])


def _proxy(state: Any) -> Any:
    """取注入代理实现（`app.state.cx_calib.injection` 可注入替身，缺省用本模块实现）。"""
    return getattr(state, "injection", None) or injection_service


@router.post("/v1/injection")
async def set_injection(request: Request) -> Any:
    """调整注入强度（透传给推理服务 `/v1/admin/steer/gain`）。"""
    state = calib_state(request)
    try:
        body = await request.json()
    except Exception as exc:                              # noqa: BLE001 - 统一 400
        return error_response(400, "invalid_json", f"请求体不是合法 JSON: {exc}")
    if not isinstance(body, Mapping):
        return error_response(400, "invalid_json", "请求体必须是 JSON 对象")

    try:
        result = await _proxy(state).set_injection(state.config, dict(body))
    except http_client.HttpError as exc:
        if exc.payload is not None and exc.status not in (None, 500, 502, 503):
            return JSONResponse(status_code=int(exc.status), content=dict(exc.payload))
        return error_response(
            502,
            "inference_unavailable",
            f"推理服务不可用（{exc.status or '无响应'}）：{exc}",
        )
    return JSONResponse(status_code=200, content=result)


@router.get("/v1/injection")
async def get_injection(request: Request) -> Any:
    """读取当前生效的注入强度（透传推理服务 `/v1/admin/steer/gain`）。"""
    state = calib_state(request)
    try:
        result = await _proxy(state).get_injection(state.config)
    except http_client.HttpError as exc:
        if exc.payload is not None and exc.status not in (None, 500, 502, 503):
            return JSONResponse(status_code=int(exc.status), content=dict(exc.payload))
        return error_response(
            502,
            "inference_unavailable",
            f"推理服务不可用（{exc.status or '无响应'}）：{exc}",
        )
    return JSONResponse(status_code=200, content=result)


__all__ = ["router"]
