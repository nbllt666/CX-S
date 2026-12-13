"""路由层：每个文件一个 `APIRouter`，统一挂在 `cx_calib.app.create_app()` 下。

错误响应统一形状（与 spec 的错误码口径一致）::

    {"error": {"code": "<机器码>", "message": "<中文说明>"}}

路由归属：
- `health.py`     Task 1（`GET /healthz`）
- `directions.py` Task 1（`GET /v1/directions`、`GET /v1/directions/{dir_id}`）
- `jobs.py`       Task 2（`POST /v1/jobs`、`GET /v1/jobs/{job_id}`，骨架期 501）
- `activate.py`   Task 3（`POST /v1/directions/{dir_id}/activate`，骨架期 501）
- `injection.py`  Task 4（`POST /v1/injection`、`GET /v1/injection`，骨架期 501）
- `reports.py`    Task 5（`GET /v1/directions/{dir_id}/report`，骨架期 501）
"""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse

#: 未实现端点的统一错误码（骨架期占位，实现后由各 Task 替换为真实语义）
NOT_IMPLEMENTED_CODE = "not_implemented"


def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    """构造 `{"error": {"code", "message"}}` 形状的错误响应。"""
    return JSONResponse(
        status_code=status_code, content={"error": {"code": code, "message": message}}
    )


def not_implemented(message: str) -> JSONResponse:
    """骨架期占位响应：`501 {"error": {"code": "not_implemented", ...}}`。"""
    return error_response(501, NOT_IMPLEMENTED_CODE, message)


def calib_state(request: Any) -> Any:
    """从 `Request` 取服务状态（`app.state.cx_calib`，类型 `CalibState`）。"""
    return request.app.state.cx_calib


__all__ = ["NOT_IMPLEMENTED_CODE", "calib_state", "error_response", "not_implemented"]
