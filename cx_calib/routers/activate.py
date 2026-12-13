"""方向激活端点（Task 3）：`POST /v1/directions/{dir_id}/activate`。

口径：
- 成功 → `200 {"activated": <id>, "compat_sha256": <sha>, "rolled_back": false}`；
- 失败 → `502 {"error": {"code": "activate_failed", "message"}, "rolled_back": true,
  "detail": {...}}`（`error.code` 保留 `ActivateError` 的具体机器码，如 `artifacts_missing` /
  `compat_mismatch`，便于排障）；
- 激活链路是同步 IO（改 yaml + HTTP + 引擎重启），用 `asyncio.to_thread` 放到线程里跑，
  避免阻塞标定服务的其它端点。
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import activate as activate_service
from ..activate import ActivateError
from . import calib_state

router = APIRouter(tags=["activate"])


@router.post("/v1/directions/{dir_id}/activate")
async def activate_direction(request: Request, dir_id: str) -> Any:
    """激活指定方向：改写模型档 `--steer-vectors` → reload → 校验 compat → 落 `active`。"""
    state = calib_state(request)
    try:
        result = await asyncio.to_thread(
            activate_service.activate, state.config, state.registry, dir_id
        )
    except ActivateError as exc:
        return JSONResponse(
            status_code=502,
            content={
                "error": {"code": exc.code, "message": str(exc)},
                "rolled_back": bool(exc.rolled_back),
                "detail": exc.detail or {"target": dir_id},
            },
        )
    except Exception as exc:                              # noqa: BLE001 - 兜底映射 502
        return JSONResponse(
            status_code=502,
            content={
                "error": {"code": "activate_failed", "message": f"激活 {dir_id!r} 失败: {exc}"},
                "rolled_back": True,
                "detail": {"target": dir_id},
            },
        )
    return JSONResponse(status_code=200, content=result)


__all__ = ["router"]
