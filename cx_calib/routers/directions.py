"""方向列表与详情（Task 1）：`GET /v1/directions`、`GET /v1/directions/{dir_id}`。

- 列表：`{"count": N, "active": "<id>|null", "directions": [entry, ...]}`
- 详情：直接返回该条目对象（缺失 → `404 {"error": {"code": "direction_not_found", ...}}`）

条目字段（写入方是 Task 2 的作业完成回调）：
`id / name / created_at / pos_count / neg_count / slot / layers /
metrics{d_prime,auc,tau_gdn,tau_qsa} / dir / compat_sha256`。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import error_response

router = APIRouter(tags=["directions"])


@router.get("/v1/directions")
async def list_directions(request: Request) -> dict[str, Any]:
    """列出全部已注册方向（按注册顺序）。"""
    state = request.app.state.cx_calib
    document = state.registry.load()
    rows = document["directions"]
    return {"count": len(rows), "active": document["active"], "directions": rows}


@router.get("/v1/directions/{dir_id}")
async def get_direction(request: Request, dir_id: str) -> Any:
    """按 `dir_id` 取单个方向条目；不存在 → 404。"""
    state = request.app.state.cx_calib
    entry = state.registry.get(dir_id)
    if entry is None:
        return error_response(
            404, "direction_not_found", f"方向 {dir_id!r} 不在注册表中"
        )
    return JSONResponse(status_code=200, content=entry)


__all__ = ["router"]
