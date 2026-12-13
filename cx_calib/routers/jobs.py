"""标定作业端点（Task 2）：`POST /v1/jobs`、`GET /v1/jobs/{job_id}`。

- `POST /v1/jobs` → `202 {job_id, state}`；样本校验失败按 `error.code` 区分：
  `insufficient_samples` / `duplicate_samples` / `too_many_tokens` → 400，
  `slot_conflict` → 409，`invalid_request` / `invalid_layers` → 400；
- `GET /v1/jobs/{job_id}` → 直接返回该作业的 `job.json` 全文
  （`state` 依次为 `queued → probing → calibrating → validating → done|failed`；不存在 → 404）。

错误响应统一形状：`{"error": {"code": "...", "message": "..."}}`。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..jobs import JobRejected
from . import calib_state, error_response

router = APIRouter(tags=["jobs"])


@router.post("/v1/jobs", status_code=202)
async def create_job(request: Request) -> Any:
    """提交标定作业（校验通过即入队，异步推进状态机）。"""
    state = calib_state(request)
    manager = state.jobs
    if manager is None:
        return error_response(
            503, "jobs_unavailable", "作业管理器未启动（app.state.cx_calib.jobs 为空）"
        )
    try:
        payload = await request.json()
    except ValueError:
        return error_response(400, "invalid_json", "请求体必须是合法 JSON 对象")
    try:
        job = manager.submit(payload)
    except JobRejected as exc:
        return error_response(exc.status, exc.code, exc.message)
    return JSONResponse(status_code=202, content={"job_id": job["id"], "state": job["state"]})


@router.get("/v1/jobs/{job_id}")
async def get_job(request: Request, job_id: str) -> Any:
    """查询作业状态（返回 `job.json` 全文；不存在 → 404）。"""
    state = calib_state(request)
    manager = state.jobs
    if manager is None:
        return error_response(
            503, "jobs_unavailable", "作业管理器未启动（app.state.cx_calib.jobs 为空）"
        )
    job = manager.get(job_id)
    if job is None:
        return error_response(404, "job_not_found", f"作业 {job_id!r} 不存在")
    return JSONResponse(status_code=200, content=job)


__all__ = ["router"]
