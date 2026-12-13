"""实验报告端点（Task 5）：`GET /v1/directions/{dir_id}/report` → Markdown。

报告由作业完成时生成：`<reports_dir>/custom_direction_<dir_id>.md`（+ 同名 `.json`）；
本端点只读 Markdown 原文，不代生成、不改写。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse

from .. import reports
from . import calib_state, error_response

router = APIRouter(tags=["reports"])


@router.get("/v1/directions/{dir_id}/report")
async def get_report(request: Request, dir_id: str) -> Any:
    """返回该方向的实验报告 Markdown（不存在 → 404）。"""
    state = calib_state(request)
    try:
        markdown = reports.read_report(state.config, dir_id)
    except FileNotFoundError:
        return error_response(404, "report_not_found", f"方向 {dir_id!r} 没有实验报告")
    return PlainTextResponse(markdown, media_type="text/markdown")


__all__ = ["router"]
