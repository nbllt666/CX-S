"""健康检查（Task 1）：`GET /healthz`。

口径：只读注册表内存/磁盘快照，**不触碰引擎、不发耗时请求**（rules-0 §三 health_check）。
返回::

    {"status": "ok", "active_direction": "<id>|null",
     "directions_count": 3, "inference_url": "http://127.0.0.1:8088"}

推理侧引擎状态（`engine.state` / `compat_sha256`）由 Task 3 在激活链路里补齐，
本端点不代答引擎信息，避免健康检查被引擎重启窗口拖慢。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz(request: Request) -> dict[str, Any]:
    """服务自检：进程存活 + 方向注册表概览 + 推理服务地址。"""
    state = request.app.state.cx_calib
    document = state.registry.load()
    return {
        "status": "ok",
        "active_direction": document["active"],
        "directions_count": len(document["directions"]),
        "inference_url": state.config.inference_base_url,
    }


__all__ = ["router"]
