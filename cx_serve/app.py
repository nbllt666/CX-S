"""独立推理服务 HTTP 层（v4.0 §5.2 / §5.3 / §5.4）：OpenAI 兼容 + steer 编排 + 审计。

端点：
- `GET  /v1/models`             模型档案（`id=profile.model_tag`、`context_length`、`n_streams`）
- `POST /v1/chat/completions`   非流式 / SSE（`data: {...}\\n\\n`，末 `data: [DONE]\\n\\n`）
- `GET  /healthz`               服务 + `backend.health()`
- `GET  /v1/metrics/ttft`       最近 200 轮 TTFT 与分项 p50/p95（`basis="critical"`）
- `GET  /v1/audit/recent`       最近审计行（脱敏前原文，条数可配）
- `POST /v1/debug/steer`        仅 `debug_mode=true` 注册（否则 404），体 = `steer` 字段内容
- `POST /v1/admin/steer/reload` 仅 `admin_enabled=true` 注册（否则 404）：换 steer 产物目录 + 重启引擎 + 等 READY
- `POST /v1/admin/steer/gain`   仅 `admin_enabled=true` 注册：白名单覆盖注入强度，先跑 A10 复算，越界拒绝
- `GET  /v1/admin/steer/gain`   仅 `admin_enabled=true` 注册：当前 override 与生效值
- `POST /v1/affect/precheck`    预检签发 request id + binding（`precheckResponse`）
- `POST /v1/affect/bind`        `prepared → selected → committed`（返回 `issuedBinding`）
- `GET  /v1/affect/ack`         按 `steer_request_id`（+ 可选 `binding_id`）只读查询
- `GET  /v1/affect/capabilities` 能力协商快照
- `POST /v1/affect/decision`    `state/episode/knob` → `Decision`（纯判定，不驱动引擎）
- `POST /v1/affect/jev`         类 JEV 单题判定（`jevQuestion` + `observation_text` → `jevResult`）
- `POST /v1/affect/appraise`    类 JEV 24 题库编排（`observation_text` → 受限 `appraisal` + `jev`）
- `POST /v1/affect/delete`      删除作业 + `deletionReceipt`

口径（写死）：
- `steer` 必须**顶层**显式下发（省略 → 400）；系数类字段 400 由 `cx_steer.adapter` 负责；
- `usage`（§5.3）：`steer_ack` / `ttft_ms` / `ttft_breakdown_basis="critical"` /
  `ttft_breakdown_ms`（queue + compile + engine_first_token，**加总等于 ttft_ms**）/
  `restore_calls=0` / `state_epoch` / `degraded` / `audit_truncated`；
- 错误映射：`ContractError` → 原 status（400/409/422）；后端 `EngineDied` 类错误 → 503 结构化；
  **不注册兜底 handler**（未捕获异常照常 500，不吞）；
- `/v1/affect/*`：错误一律走 `errors.md` §4 版本化信封（`affect.ServiceError`），
  管理端点（precheck/bind/decision/delete）**loopback 免鉴权、非 loopback 需管理 Key**
  （`cx_s_admin_api_key_env`，默认 `CX_S_ADMIN_API_KEY`，且 `allow_non_loopback=true`）；
  `ack` / `capabilities` 为只读，不做该鉴权。
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import sys
import tempfile
import time
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, AsyncIterator, Mapping, MutableMapping, Sequence

import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from cx_steer._atomic import replace_with_retry
from cx_steer.adapter import extract_steer
from cx_steer.errors import ContractError
from cx_steer.presets import PresetTable
from cx_steer.profiles import get_profile, resolve_profile
from cx_steer.types import ModelProfile

from . import affect, affect_config, vision
from .config import REPO_ROOT, resolve_path
from .steering import (
    GRAPH_ENGINE,
    RECENT_AUDIT_MAX,
    TTFT_BREAKDOWN_BASIS,
    SteeringOrchestrator,
)
from .types import (
    ChatMessage,
    EngineBackend,
    GenRequest,
    GenResult,
    ImageSource,
    Timings,
)

#: TTFT 指标窗口（§5.2 "最近 N 轮"）
TTFT_WINDOW = 200

#: 服务侧 `owned_by`（§5.2 / OpenAI 兼容）
OWNED_BY = "cx-serve"

#: 管理面 gain 白名单（写死：其余字段一律 `422 field_not_allowed`）
GAIN_FIELDS: tuple[str, ...] = ("kappa", "alpha_norm", "g_raw", "epsilon")

#: gain override 默认落盘位置（相对仓库根；测试可经服务配置的同名键覆盖）
DEFAULT_GAIN_OVERRIDE = "configs/gain_override.json"

#: gain 审计默认落盘位置（相对仓库根；追加写，每行一次变更）
DEFAULT_GAIN_AUDIT = "data/reports/gain_audit.jsonl"

#: gain 的默认门控策略：无法复算 A10 时**拒绝**（fail-closed）；配置 `gain_require_a10=false` 回到旧行为
DEFAULT_GAIN_REQUIRE_A10 = True

#: A10 复算默认优先用方向目录自己的 `.dump`（与作业同源），缺失时回落固定 dump
DEFAULT_A10_PREFER_DIRECTION_DUMP = True

#: A10 复算用的残差 dump 默认目录（相对仓库根）
DEFAULT_A10_DUMP = "data/generated/calib_dump_qwen36"

#: A10 复算报告落盘位置（相对仓库根）
DEFAULT_A10_OUT = "data/reports/gain_a10_check.json"

#: 默认层组 ε（与 `cx_steer.a10` 的 CLI 默认一致）
DEFAULT_EPSILON: dict[str, float] = {"GDN": 0.05, "QSA": 0.07}

#: 重启后等引擎 READY 的上限（秒）与轮询间隔
RELOAD_READY_TIMEOUT_S = 900.0
RELOAD_POLL_INTERVAL_S = 0.5

#: `/v1/admin/steer/reload` 必须齐备的 steer 产物
RELOAD_REQUIRED_FILES: tuple[str, ...] = (
    "pairs.json",
    "calib.json",
    "presets.json",
    "compat.json",
)

#: 后端抛错时按类名识别（`EngineDied` 定义在 backend/engine 侧，由另一实现方提供）
_ENGINE_ERROR_NAMES = frozenset(
    {"EngineDied", "EngineCrashed", "EngineUnavailable", "VLLMUnavailable"}
)

#: 后端不支持真注入（vLLM gate）时按类名识别
_STEER_UNSUPPORTED_NAMES = frozenset({"SteerUnsupported", "SteerNotSupported"})

#: 管理 Key 的默认环境变量名（配置键 `cx_s_admin_api_key_env` 可改名）
ADMIN_KEY_ENV = "CX_S_ADMIN_API_KEY"

#: loopback 判定白名单（`127.*` 与 `::ffff:127.*` 另按前缀判定）
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


@dataclass
class _Runtime:
    """服务级可变状态（单会话常驻；`state_epoch` 由 orchestrator 单调维护）。"""

    backend: EngineBackend
    orchestrator: SteeringOrchestrator | None
    profile: ModelProfile
    debug_mode: bool = False
    admin_enabled: bool = False
    #: 最近一次 reload 成功装载的 steer 产物目录（A10 复算的 `calib_dir` 来源）
    steer_dir: str = ""
    #: A10 无法复算时是否拒绝（默认 fail-closed）
    gain_require_a10: bool = DEFAULT_GAIN_REQUIRE_A10
    #: A10 是否优先用方向目录自己的 `.dump`
    a10_prefer_direction_dump: bool = DEFAULT_A10_PREFER_DIRECTION_DUMP
    request_seq: int = 0
    ttft: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=TTFT_WINDOW))

    def next_request_id(self) -> int:
        self.request_seq += 1
        return self.request_seq


# --------------------------------------------------------------------------
# create_app
# --------------------------------------------------------------------------
def create_app(
    service_config: Any,
    model_config: Any,
    backend: EngineBackend,
    orchestrator: SteeringOrchestrator | None = None,
) -> FastAPI:
    """构造服务应用（`backend` 需已 `start()`；进程托管由 `__main__` 负责）。"""
    profile = _resolve_profile(model_config, orchestrator)
    runtime = _Runtime(
        backend=backend,
        orchestrator=orchestrator,
        profile=profile,
        debug_mode=bool(_cfg(service_config, "debug_mode", False)),
        admin_enabled=bool(_cfg(service_config, "admin_enabled", False)),
        # 启动时经 `--steer-dir` 装配的目录（非 reload 才记录的旧口径 → gain 的 A10 静默 skipped）
        steer_dir=str(getattr(orchestrator, "steer_dir", "") or ""),
        gain_require_a10=bool(
            _cfg(service_config, "gain_require_a10", DEFAULT_GAIN_REQUIRE_A10)
        ),
        a10_prefer_direction_dump=bool(
            _cfg(
                service_config,
                "a10_prefer_direction_dump",
                DEFAULT_A10_PREFER_DIRECTION_DUMP,
            )
        ),
    )

    app = FastAPI(title="cx-serve", version="0.1.0")
    app.state.cx_service = runtime
    app.state.cx_config = service_config
    app.state.cx_model_config = model_config
    #: affect 六端点的服务装配（测试可直接覆写该属性注入替身）
    app.state.cx_affect = _build_affect_services(service_config, runtime, profile)

    # 持久化 override：重启后仍生效（旧口径只在内存里，重启回 `--coeffs` 基线）
    gain_override_path = _path_cfg(service_config, "gain_override_path", DEFAULT_GAIN_OVERRIDE)
    gain_audit_path = _path_cfg(service_config, "gain_audit_path", DEFAULT_GAIN_AUDIT)
    startup_override: dict[str, Any] = {}
    try:
        startup_override = _read_json_doc(gain_override_path)
    except Exception as exc:                              # noqa: BLE001 - 坏文件不阻断启动
        print(f"[cx_serve] gain override 读取失败（忽略）: {exc}", file=sys.stderr)
    if startup_override and runtime.admin_enabled and runtime.orchestrator is not None:
        try:
            applied = _apply_gain(runtime, startup_override)
            _append_jsonl(
                gain_audit_path,
                {
                    "ts": round(time.time(), 3),
                    "source": "startup",
                    "rejected": False,
                    "error_code": None,
                    "message": "",
                    "fields": sorted(startup_override),
                    "old": {},
                    "new": startup_override,
                    "a10_ratio": None,
                    "a10_ratio_pre": None,
                    "a10_lambda_min": None,
                    "a10_lambda_ratio": None,
                    "a10_skipped": None,
                    "a10_reason": "startup_replay",
                    "a10_dump": None,
                    "applied": applied,
                },
            )
        except Exception as exc:                          # noqa: BLE001 - 应用失败保留基线
            print(f"[cx_serve] gain override 启动应用失败（保留基线）: {exc}", file=sys.stderr)
            _append_jsonl(
                gain_audit_path,
                {
                    "ts": round(time.time(), 3),
                    "source": "startup",
                    "rejected": True,
                    "error_code": "startup_apply_failed",
                    "message": str(exc),
                    "fields": sorted(startup_override),
                    "old": {},
                    "new": startup_override,
                    "applied": None,
                },
            )
    elif startup_override:
        print(
            "[cx_serve] 检测到 gain_override.json，但管理面未开启（admin_enabled=false），未应用",
            file=sys.stderr,
        )

    @app.exception_handler(ContractError)
    async def _contract_error_handler(_: Request, exc: ContractError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content=exc.to_dict())

    @app.exception_handler(affect.ServiceError)
    async def _affect_error_handler(request: Request, exc: affect.ServiceError) -> JSONResponse:
        """新域端点错误：`errors.md` §4 版本化信封（旧 `ContractError` 形态不变）。"""
        return JSONResponse(
            status_code=exc.status, content=exc.to_envelope(_request_trace_id(request))
        )

    # ------------------------------------------------------------ /v1/models
    @app.get("/v1/models")
    async def list_models() -> dict[str, Any]:
        return {"object": "list", "data": [_model_card(profile)]}

    # ------------------------------------------------------------- /healthz
    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        status = None
        message = ""
        try:
            status = await backend.health()
        except Exception as exc:                          # noqa: BLE001 - 健康探测不抛
            if not _named(exc, _ENGINE_ERROR_NAMES):
                raise
            message = str(exc)
        ok = bool(status.ok) if status is not None else False
        return {
            "status": "ok" if ok else "down",
            "model": profile.model_tag,
            "backend": str(getattr(backend, "name", "")),
            "engine": {
                "ok": ok,
                "state": (status.state if status is not None else "UNKNOWN"),
                "message": (status.message if status is not None else message),
                "model": (status.model if status is not None else ""),
                "pid": (status.pid if status is not None else None),
                "extra": (dict(status.extra) if status is not None else {}),
            },
            "n_streams": int(profile.n_streams),
            "compat_sha256": _compat_sha(runtime.orchestrator),
            "debug_mode": runtime.debug_mode,
            "state_epoch": _state_epoch(runtime.orchestrator),
        }

    # --------------------------------------------------- /v1/chat/completions
    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):  # noqa: ANN201 - JSON or SSE
        t_enter = time.perf_counter()
        body = await _json_body(request)
        _check_model(body, profile)
        messages = _check_messages(body)
        images = _collect_images(messages)               # parts 顺序；空 = 无图旧路径
        _preflight_vision(backend, images)                # 有图但不支持 → 503 主视觉不可用
        steer_payload = extract_steer(body)              # 省略 / 嵌套 → ContractError(400)

        orch = runtime.orchestrator
        if orch is None:
            raise ContractError(
                "服务未装配 steer 编排器（cx_steer 契约产物缺失）",
                status=500,
                code="steering_unavailable",
            )

        request_id = runtime.next_request_id()
        queued_ms = round((time.perf_counter() - t_enter) * 1000.0, 3)

        t_compile = time.perf_counter()
        plan = orch.prepare(
            steer_payload, request_id=request_id, debug=False
        )
        compile_ms = round((time.perf_counter() - t_compile) * 1000.0, 3)

        await _apply_steer(backend, plan, request_id, orch=orch)

        gen_req = GenRequest(
            model=profile.model_tag,
            messages=messages,
            max_tokens=_int_field(body, "max_tokens", 256),
            temperature=_float_field(body, "temperature", 0.7),
            top_p=_float_field(body, "top_p", 0.95),
            stop=_stop_field(body),
            request_id=request_id,
            steer=plan,
            images=images,
        )
        response_id = f"chatcmpl-cx-{request_id}"

        if bool(body.get("stream", False)):
            return StreamingResponse(
                _stream(
                    runtime,
                    orch,
                    plan,
                    gen_req,
                    response_id=response_id,
                    queued_ms=queued_ms,
                    compile_ms=compile_ms,
                ),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

        t_engine = time.perf_counter()
        result = await _backend_call(backend.chat(gen_req))
        measured_ms = round((time.perf_counter() - t_engine) * 1000.0, 3)
        timings = _timings(
            queued_ms, compile_ms, result.timings.engine_first_token_ms, measured_ms
        )
        orch.apply_backend_steer_ack(plan, getattr(result, "steer_ack", None))
        row = orch.record_audit(plan, result, timings)
        runtime.ttft.append(
            {"ttft_ms": timings.ttft_ms, "breakdown": dict(row["ttft_breakdown_ms"])}
        )
        usage = _usage(orch, plan, timings, row)

        return JSONResponse(
            status_code=200,
            content={
                "id": response_id,
                "object": "chat.completion",
                "created": int(time.time()),
                "model": profile.model_tag,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": result.text},
                        "finish_reason": result.finish_reason,
                    }
                ],
                "usage": usage,
            },
        )

    # ------------------------------------------------------ /v1/metrics/ttft
    @app.get("/v1/metrics/ttft")
    async def metrics_ttft() -> dict[str, Any]:
        rounds = list(runtime.ttft)
        return {
            "basis": TTFT_BREAKDOWN_BASIS,
            "window": TTFT_WINDOW,
            "rounds": len(rounds),
            "ttft_ms": _percentiles([item["ttft_ms"] for item in rounds]),
            "breakdown_ms": {
                key: _percentiles([item["breakdown"][key] for item in rounds])
                for key in ("queue", "compile", "engine_first_token")
            },
        }

    # ----------------------------------------------------- /v1/audit/recent
    @app.get("/v1/audit/recent")
    async def audit_recent(limit: int = 20) -> dict[str, Any]:
        orch = runtime.orchestrator
        if orch is None:
            raise ContractError(
                "服务未装配 steer 编排器（cx_steer 契约产物缺失）",
                status=500,
                code="steering_unavailable",
            )
        count = max(1, min(int(limit), RECENT_AUDIT_MAX))
        rows = orch.recent_audit(count)
        return {"count": len(rows), "limit": count, "rows": rows}

    # ------------------------------------------------------ /v1/admin/steer/*
    if runtime.admin_enabled:
        a10_dump_dir = _path_cfg(service_config, "calib_dump_dir", DEFAULT_A10_DUMP)
        a10_out_path = _path_cfg(service_config, "gain_a10_out", DEFAULT_A10_OUT)

        @app.post("/v1/admin/steer/reload")
        async def admin_steer_reload(request: Request) -> Any:
            """换 steer 产物目录 → 重启引擎 → 等 READY；失败回滚编排器并 502。"""
            body = await _json_body(request)
            raw_dir = body.get("steer_dir")
            if not isinstance(raw_dir, str) or not raw_dir.strip():
                return _admin_error(
                    400, "invalid_steer_dir", "steer_dir 必须是非空字符串（绝对路径或仓库相对路径）"
                )
            steer_dir = _as_repo_path(raw_dir)
            if not steer_dir.is_dir():
                return _admin_error(400, "invalid_steer_dir", f"steer_dir 不是目录: {steer_dir}")
            missing = [
                name for name in RELOAD_REQUIRED_FILES if not (steer_dir / name).is_file()
            ]
            if missing:
                return _admin_error(
                    400,
                    "steer_artifacts_missing",
                    f"steer_dir {steer_dir} 缺少产物 {missing}",
                )

            restart = bool(body.get("restart", True))
            old_orch = runtime.orchestrator
            old_dir = runtime.steer_dir
            old_arg = _current_steer_arg(backend)
            _set_steer_arg(backend, _repo_relative(steer_dir / "steer_vectors.json"))
            try:
                new_orch = SteeringOrchestrator.from_paths(
                    profile,
                    pairs_path=steer_dir / "pairs.json",
                    calib_path=steer_dir / "calib.json",
                    presets_doc=steer_dir / "presets.json",
                    compat_path=steer_dir / "compat.json",
                    audit_path=_cfg(service_config, "audit_path", None),
                    debug_mode=runtime.debug_mode,
                    coeffs=getattr(old_orch, "coeffs", None),
                )
                runtime.orchestrator = new_orch
                runtime.steer_dir = str(steer_dir)
                if restart:
                    await _restart_backend(backend)
                status = await _wait_engine_ready(backend, RELOAD_READY_TIMEOUT_S)
            except Exception as exc:                      # noqa: BLE001 - 统一 502 并回滚
                runtime.orchestrator = old_orch
                runtime.steer_dir = old_dir
                _set_steer_arg(backend, old_arg)
                await _safe_restart(backend)
                return _admin_error(
                    502,
                    "steer_reload_failed",
                    f"steer 重载失败（编排器已回滚、已尝试重启一次）: {exc}",
                )
            return {
                "ok": True,
                "compat_sha256": _compat_sha(new_orch),
                "engine": {
                    "state": str(getattr(status, "state", "UNKNOWN")),
                    "pid": getattr(status, "pid", None),
                },
                "reloaded": True,
            }

        @app.post("/v1/admin/steer/gain")
        async def admin_steer_gain(request: Request) -> Any:
            """白名单覆盖注入强度：合并 override → A10 离线复算 → 落盘 → 重建编排器。

            拒绝路径（422/409）也写审计（`rejected=true` + `error_code`）；A10 无法复算时
            默认 fail-closed（`gain_require_a10=false` 可显式回到放行）。
            """
            body = await _json_body(request)

            def audit(
                *,
                rejected: bool,
                error_code: str | None = None,
                message: str = "",
                patch: Mapping[str, Any] | None = None,
                old: Mapping[str, Any] | None = None,
                new: Mapping[str, Any] | None = None,
                a10: Mapping[str, Any] | None = None,
                applied: Mapping[str, Any] | None = None,
            ) -> None:
                """追加一行 gain 审计（成功与拒绝同构，便于消费方过滤）。"""
                if old is None:
                    try:
                        old = _read_json_doc(gain_override_path)
                    except Exception:                     # noqa: BLE001 - 审计不阻断主流程
                        old = {}
                info = dict(a10 or {})
                _append_jsonl(
                    gain_audit_path,
                    {
                        "ts": round(time.time(), 3),
                        "source": "admin",
                        "rejected": bool(rejected),
                        "error_code": error_code,
                        "message": message,
                        "fields": (
                            sorted(patch)
                            if patch is not None
                            else sorted(set(body) & set(GAIN_FIELDS))
                        ),
                        "old": old,
                        "new": new,
                        "a10_ratio": info.get("ratio"),
                        "a10_ratio_pre": info.get("ratio_pre"),
                        "a10_lambda_min": info.get("lambda_min"),
                        "a10_lambda_ratio": info.get("lambda_ratio"),
                        "a10_skipped": (bool(info.get("skipped")) if info else None),
                        "a10_reason": info.get("reason") or info.get("reason_gate"),
                        "a10_dump": info.get("dump"),
                        "applied": applied,
                    },
                )

            unknown = sorted(set(body) - set(GAIN_FIELDS))
            if unknown:
                message = (
                    f"非白名单字段 {unknown}；只允许 {list(GAIN_FIELDS)}；参数未改动"
                )
                audit(rejected=True, error_code="field_not_allowed", message=message)
                return _admin_error(422, "field_not_allowed", message)
            if not body:
                message = f"至少提供一个白名单字段 {list(GAIN_FIELDS)}；参数未改动"
                audit(rejected=True, error_code="field_not_allowed", message=message)
                return _admin_error(422, "field_not_allowed", message)

            try:
                patch = _normalize_gain_patch(body)
                old_override = _read_json_doc(gain_override_path)
                merged = _merge_gain(old_override, patch)
                merged_coeffs = _merge_coeffs(getattr(runtime.orchestrator, "coeffs", None), merged)
                known_dirs = (
                    set(merged_coeffs.get("dirs") or {})
                    if isinstance(merged_coeffs, Mapping)
                    else set()
                )
                unknown_dirs = sorted(
                    {
                        dir_id
                        for key in ("alpha_norm", "g_raw")
                        if isinstance(patch.get(key), Mapping)
                        for dir_id in patch[key]
                    }
                    - known_dirs
                )
                if unknown_dirs:
                    message = (
                        f"方向级覆盖含未登记方向 {unknown_dirs}（coeffs 里没有这些 id）；参数未改动"
                    )
                    audit(
                        rejected=True,
                        error_code="unknown_direction",
                        message=message,
                        patch=patch,
                        old=old_override,
                        new=merged,
                    )
                    return _admin_error(422, "unknown_direction", message)
                direction_dump = (
                    str(Path(runtime.steer_dir) / ".dump") if runtime.steer_dir else ""
                )
                a10 = _a10_check(
                    merged,
                    dump_dir=a10_dump_dir,
                    steer_dir=runtime.steer_dir,
                    out_path=a10_out_path,
                    merged_coeffs=merged_coeffs,
                    direction_dump_dir=direction_dump,
                    prefer_direction_dump=runtime.a10_prefer_direction_dump,
                )
                if a10["skipped"] and runtime.gain_require_a10:
                    message = (
                        f"A10 无法复算（{a10['reason']}）；strict 模式拒绝，"
                        "gain_require_a10=false 可放行"
                    )
                    audit(
                        rejected=True,
                        error_code="a10_unavailable",
                        message=message,
                        patch=patch,
                        old=old_override,
                        new=merged,
                        a10=a10,
                    )
                    return _admin_error(
                        409,
                        "a10_unavailable",
                        message,
                        a10_skipped=True,
                        a10_skip_reason=a10["reason"],
                        a10_dump=a10.get("dump"),
                    )
                if not a10["skipped"] and a10["violation"]:
                    message = f"A10 复算越界：{a10['reason_gate'] or 'verdict=FAIL'}；参数未改动"
                    audit(
                        rejected=True,
                        error_code="a10_violation",
                        message=message,
                        patch=patch,
                        old=old_override,
                        new=merged,
                        a10=a10,
                    )
                    return _admin_error(
                        422,
                        "a10_violation",
                        message,
                        a10_ratio=a10["ratio"],
                        a10_ratio_pre=a10["ratio_pre"],
                        a10_lambda_min=a10["lambda_min"],
                        a10_lambda_ratio=a10["lambda_ratio"],
                        a10_skipped=False,
                        a10_dump=a10.get("dump"),
                        epsilon=a10["epsilon"],
                    )
                _write_json_atomic(gain_override_path, merged)
                try:
                    applied = _apply_gain(runtime, merged)
                except Exception:
                    _write_json_atomic(gain_override_path, old_override)   # 落盘后应用失败 → 回滚文件
                    raise
            except _GainError as exc:
                audit(rejected=True, error_code=exc.code, message=str(exc))
                return _admin_error(exc.status, exc.code, str(exc))
            except Exception as exc:                      # noqa: BLE001 - 统一 500（未应用任何变更）
                audit(rejected=True, error_code="gain_apply_failed", message=str(exc))
                return _admin_error(500, "gain_apply_failed", f"注入强度调整失败: {exc}")

            audit(
                rejected=False,
                patch=patch,
                old=old_override,
                new=merged,
                a10=a10,
                applied=applied,
            )
            payload: dict[str, Any] = {
                "applied": applied,
                "a10_ratio": a10["ratio"],
                "a10_ratio_pre": a10["ratio_pre"],
                "a10_lambda_min": a10["lambda_min"],
                "a10_lambda_ratio": a10["lambda_ratio"],
                "a10_skipped": bool(a10["skipped"]),
                "a10_dump": a10.get("dump"),
            }
            if a10["skipped"]:
                payload["a10_skip_reason"] = a10["reason"]
            return payload

        @app.get("/v1/admin/steer/gain")
        async def admin_get_gain() -> dict[str, Any]:
            """当前 override 文件内容与编排器里真正生效的值。"""
            return {
                "override": _read_json_doc(gain_override_path),
                "applied": _effective_gain(runtime),
            }

    # ------------------------------------------------------ /v1/debug/steer
    if runtime.debug_mode:

        @app.post("/v1/debug/steer")
        async def debug_steer(request: Request) -> dict[str, Any]:
            orch = runtime.orchestrator
            if orch is None:
                raise ContractError(
                    "服务未装配 steer 编排器（cx_steer 契约产物缺失）",
                    status=500,
                    code="steering_unavailable",
                )
            body = await _json_body(request)
            request_id = runtime.next_request_id()
            t_compile = time.perf_counter()
            plan = orch.prepare(
                body, request_id=request_id, debug=True
            )
            compile_ms = round((time.perf_counter() - t_compile) * 1000.0, 3)
            return {
                "steer_ack": orch.annotate_ack(plan),
                "degraded": bool(plan.degraded),
                "degraded_reason": plan.degraded_reason,
                "units": [unit.to_audit() for unit in plan.units],
                "compile_ms": compile_ms,
            }

    # ------------------------------------------------------ /v1/affect/*
    @app.post("/v1/affect/precheck")
    async def affect_precheck(request: Request) -> dict[str, Any]:
        """E1：预检签发 `steer_request_id` + `prepared` binding（不驱动引擎）。"""
        _require_admin(request, service_config)
        body = await _affect_body(request)
        intent = body.get("intent")
        if not isinstance(intent, Mapping):
            raise _affect_invalid("intent", "precheck 请求体缺 intent 对象")
        episode = body.get("episode", {})
        if not isinstance(episode, Mapping):
            raise _affect_invalid("episode", "episode 必须是对象")
        needs = body.get("needs")
        if needs is not None and not isinstance(needs, Mapping):
            raise _affect_invalid("needs", "needs 必须是对象")
        state_version = body.get("state_version", intent.get("state_version"))
        if isinstance(state_version, bool) or not isinstance(state_version, int):
            raise _affect_invalid("state_version", "state_version 必须是整数")
        _set_request_trace(request, intent.get("trace_id") or body.get("trace_id"))
        return _affect_services(app).prepare(
            dict(intent), dict(episode), int(state_version),
            needs=needs, knob=body.get("knob"),
        )

    @app.post("/v1/affect/bind")
    async def affect_bind(request: Request) -> dict[str, Any]:
        """E2：`prepared → selected → committed`（join 前重算 hash）。"""
        _require_admin(request, service_config)
        body = await _affect_body(request)
        binding_id = body.get("binding_id")
        if not isinstance(binding_id, str) or not binding_id:
            raise _affect_invalid("binding_id", "binding_id 必须是非空字符串")
        steer_request_id = body.get("steer_request_id")
        if isinstance(steer_request_id, bool) or not isinstance(steer_request_id, int):
            raise _affect_invalid("steer_request_id", "steer_request_id 必须是整数")
        context = _optional_object(body, "context")
        payload = _optional_object(body, "payload")
        ack = _optional_object(body, "ack")
        submitted_hash = body.get("candidate_execution_hash")
        if submitted_hash is not None and not isinstance(submitted_hash, str):
            raise _affect_invalid(
                "candidate_execution_hash", "candidate_execution_hash 必须是字符串"
            )
        _set_request_trace(request, body.get("trace_id"))
        return _affect_services(app).bind(
            binding_id,
            int(steer_request_id),
            context=context,
            payload=payload,
            candidate_execution_hash=submitted_hash,
            ack=ack,
        )

    @app.get("/v1/affect/ack")
    async def affect_ack(request: Request) -> dict[str, Any]:
        """E3：只读查询 binding 状态与引擎 ack（loopback 与非 loopback 均可读）。"""
        raw = request.query_params.get("steer_request_id")
        if raw is None or not str(raw).strip():
            raise _affect_invalid("steer_request_id", "查询参数 steer_request_id 必填")
        try:
            steer_request_id = int(str(raw).strip())
        except ValueError as exc:
            raise _affect_invalid("steer_request_id", "steer_request_id 必须是整数") from exc
        binding_id = request.query_params.get("binding_id") or None
        return _affect_services(app).ack(steer_request_id, binding_id=binding_id)

    @app.get("/v1/affect/capabilities")
    async def affect_capabilities() -> dict[str, Any]:
        """E4：能力协商快照（只读）。"""
        return _affect_services(app).capabilities()

    @app.post("/v1/affect/jev")
    async def affect_jev(request: Request) -> dict[str, Any]:
        """类 JEV 单题判定：`question` + `observation_text` → `jevResult`。"""
        _require_admin(request, service_config)
        body = await _affect_body(request)
        question = body.get("question")
        if not isinstance(question, Mapping):
            raise _affect_invalid("question", "jev 请求体缺 question 对象")
        observation_text = body.get("observation_text")
        if not isinstance(observation_text, str) or not observation_text.strip():
            raise _affect_invalid("observation_text", "observation_text 必须是非空字符串")
        vision_handle = body.get("vision_handle")
        if vision_handle is not None and not isinstance(vision_handle, str):
            raise _affect_invalid("vision_handle", "vision_handle 必须是字符串或 null")
        _set_request_trace(request, body.get("trace_id"))
        return await _affect_services(app).jev(
            dict(question), observation_text, vision_handle=vision_handle
        )

    @app.post("/v1/affect/appraise")
    async def affect_appraise(request: Request) -> dict[str, Any]:
        """类 JEV 24 题库编排：`observation_text` → 受限 `appraisal` + `jev`。"""
        _require_admin(request, service_config)
        body = await _affect_body(request)
        observation_text = body.get("observation_text")
        if not isinstance(observation_text, str) or not observation_text.strip():
            raise _affect_invalid("observation_text", "observation_text 必须是非空字符串")
        include_decision = body.get("include_decision", False)
        if not isinstance(include_decision, bool):
            raise _affect_invalid("include_decision", "include_decision 必须是布尔值")
        state = _optional_object(body, "state")
        context = _optional_object(body, "context")
        config = _optional_object(body, "config")
        _set_request_trace(
            request, (context or {}).get("trace_id"), body.get("trace_id")
        )
        return await _affect_services(app).appraise(
            observation_text,
            include_decision=include_decision,
            state=state,
            knob=body.get("knob"),
            context=context,
            config=config,
        )

    @app.post("/v1/affect/decision")
    async def affect_decision(request: Request) -> dict[str, Any]:
        """判定端点：`state/episode/knob` → `Decision`（纯函数，不写盘、不驱动引擎）。"""
        _require_admin(request, service_config)
        body = await _affect_body(request)
        state = _optional_object(body, "state")
        episode = _optional_object(body, "episode")
        context = _optional_object(body, "context")
        config = _optional_object(body, "config")
        _set_request_trace(
            request, (context or {}).get("trace_id"), body.get("trace_id")
        )
        return _affect_services(app).decide(
            state, episode, body.get("knob"), context=context, config=config
        )

    @app.post("/v1/affect/delete")
    async def affect_delete(request: Request) -> dict[str, Any]:
        """E5：提交删除作业并返回 `deletionReceipt`（未授权 403）。"""
        _require_admin(request, service_config)
        body = await _affect_body(request)
        deletion_id = body.get("deletion_id")
        if not isinstance(deletion_id, str) or not deletion_id:
            raise _affect_invalid("deletion_id", "deletion_id 必须是非空字符串")
        authorized = body.get("authorized")
        if not isinstance(authorized, bool):
            raise _affect_invalid("authorized", "authorized 必须是布尔值（空授权即 403）")
        cxo_delete_ok = body.get("cxo_delete_ok", False)
        if not isinstance(cxo_delete_ok, bool):
            raise _affect_invalid("cxo_delete_ok", "cxo_delete_ok 必须是布尔值")
        scope = body.get("scope", "agent")
        if not isinstance(scope, str):
            raise _affect_invalid("scope", "scope 必须是字符串")
        target_id = body.get("target_id")
        if target_id is not None and not isinstance(target_id, str):
            raise _affect_invalid("target_id", "target_id 必须是字符串")
        include_history = body.get("include_history", False)
        if not isinstance(include_history, bool):
            raise _affect_invalid("include_history", "include_history 必须是布尔值")
        request_ids = _string_list(body.get("request_ids"), "request_ids")
        refs = _string_list(body.get("refs"), "refs")
        trace_id = body.get("trace_id")
        _set_request_trace(request, trace_id)
        return _affect_services(app).delete(
            deletion_id,
            authorized=authorized,
            cxo_delete_ok=cxo_delete_ok,
            scope=scope,
            target_id=target_id,
            trace_id=str(trace_id) if trace_id else None,
            request_ids=request_ids,
            refs=refs,
            include_history=include_history,
        )

    return app


# --------------------------------------------------------------------------
# /v1/affect/*：鉴权、服务装配与请求体校验（协议转换，判定权在 `cx_serve.affect`）
# --------------------------------------------------------------------------
def _affect_services(app: FastAPI) -> affect.AffectServices:
    """取当前应用的 affect 服务装配（测试可覆写 `app.state.cx_affect`）。"""
    services = getattr(app.state, "cx_affect", None)
    if not isinstance(services, affect.AffectServices):
        raise affect.ServiceError(
            "cx_s_unavailable",
            "服务未装配 affect 端点依赖",
            status=503,
            details={"reason": "affect_services_unavailable"},
        )
    return services


def _map_affect_file_config(
    config: Mapping[str, Any], explicit: frozenset[str]
) -> dict[str, Any]:
    """把 `motivation_v2_config.json` 的显式键映射为 `build_services` 配置。

    只映射显式出现的键（schema default 补全值不参与），且不映射任何隐私授权开关：
    `visual_latent_retention_h` 只映射时长，不置 `visual_latent_enabled=true`。
    """
    mapped: dict[str, Any] = {}
    if "cx_agent_mapping" in explicit:
        mapped["cx_agent_mapping"] = dict(config.get("cx_agent_mapping") or {})
    if "intent_ttl_s" in explicit:
        mapped["intent_ttl_s"] = float(config["intent_ttl_s"])
    if "a10_cache_ttl_s" in explicit:
        mapped["a10_cache_ttl_s"] = float(config["a10_cache_ttl_s"])
    if "decision_join_budget_ms" in explicit:
        mapped["join_budget_ms"] = int(config["decision_join_budget_ms"])
    if "intent_max_delta_per_min" in explicit:
        mapped["knob_policy"] = {
            "max_delta_per_min": float(config["intent_max_delta_per_min"])
        }
    retention: dict[str, Any] = {}
    if "request_cache_ttl_s" in explicit:
        retention["request_cache_ttl_s"] = float(config["request_cache_ttl_s"])
    if "visual_latent_retention_h" in explicit:
        retention["visual_latent_ttl_s"] = (
            float(config["visual_latent_retention_h"]) * 3600.0
        )
    if retention:
        mapped["retention"] = retention
    return mapped


def _build_affect_services(
    service_config: Any, runtime: _Runtime, profile: ModelProfile
) -> affect.AffectServices:
    """按 `motivation_v2_config.json` + `service.yaml.affect` 装配 affect 服务。"""
    raw = _cfg(service_config, "affect", None)
    service_affect = dict(raw) if isinstance(raw, Mapping) else {}
    try:
        file_config, explicit = affect_config.load_affect_config_explicit()
    except affect_config.AffectConfigError as exc:
        raise affect.ServiceError(
            "cx_s_unavailable",
            f"affect 配置非法: {exc}",
            status=503,
            details={"reason": "affect_config_invalid"},
        ) from exc
    config = _map_affect_file_config(file_config, explicit)
    config.update(service_affect)
    return affect.build_services(
        config=config,
        model_tag=profile.model_tag,
        engine=str(getattr(runtime.backend, "name", "") or "strata_q36"),
        n_streams=int(profile.n_streams),
        weights_sha256=config.get("weights_sha256"),
        bind_ack=bool(config.get("bind_ack", False)),
        jev_tolerance=affect_config.probability_sum_tolerance(file_config),
    )


def _affect_invalid(field: str, message: str) -> affect.ServiceError:
    """新端点的请求体校验失败（422 `motivation_event_invalid`，字段进 `details.field`）。"""
    return affect.ServiceError(
        "motivation_event_invalid", message, status=422, details={"field": field}
    )


async def _affect_body(request: Request) -> dict[str, Any]:
    """新端点请求体：非 JSON / 非对象一律 422（不落到旧 `{error:{code,message}}` 形态）。"""
    try:
        body = await request.json()
    except Exception as exc:                              # noqa: BLE001 - 统一 422
        raise affect.ServiceError(
            "motivation_event_invalid",
            f"请求体不是合法 JSON: {exc}",
            status=422,
            details={"reason": "invalid_json_body"},
        ) from exc
    if not isinstance(body, dict):
        raise affect.ServiceError(
            "motivation_event_invalid",
            f"请求体必须是 JSON 对象，实际 {type(body).__name__}",
            status=422,
            details={"reason": "body_not_object"},
        )
    return body


def _optional_object(body: Mapping[str, Any], key: str) -> dict[str, Any] | None:
    """可选对象字段（缺省 None；存在但非对象 → 422）。"""
    value = body.get(key)
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise _affect_invalid(key, f"{key} 必须是对象")
    return dict(value)


def _string_list(value: Any, key: str) -> tuple[str, ...]:
    """可选的字符串数组字段（缺省空表；非数组 / 含非字符串 → 422）。"""
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
        raise _affect_invalid(key, f"{key} 必须是字符串数组")
    return tuple(str(item) for item in value)


def _request_trace_id(request: Request) -> str:
    """请求上下文里的 `trace_id`（错误信封回填；缺省空串）。"""
    return str(getattr(request.state, "trace_id", "") or "")


def _set_request_trace(request: Request, *candidates: Any) -> str:
    """按候选顺序取第一个非空 `trace_id` 写进 `request.state`（错误信封与响应同源）。"""
    for value in candidates:
        if isinstance(value, str) and value.strip():
            request.state.trace_id = value.strip()
            return request.state.trace_id
    return _request_trace_id(request)


def _is_loopback_host(host: str | None) -> bool:
    """来源是否 loopback（`127.*` / `::1` / `localhost` / `::ffff:127.*`；空值视为非 loopback）。"""
    text = str(host or "").strip().lower()
    if not text:
        return False
    if text.startswith("::ffff:"):
        text = text[len("::ffff:"):]
    return text in LOOPBACK_HOSTS or text.startswith("127.")


def _provided_admin_key(request: Request) -> str:
    """请求携带的管理 Key（`Authorization: Bearer …` 或 `X-Admin-Key`）。"""
    header = str(request.headers.get("authorization") or "")
    if header.lower().startswith("bearer "):
        return header[len("bearer "):].strip()
    return str(request.headers.get("x-admin-key") or "").strip()


def _require_admin(request: Request, config: Any) -> None:
    """管理端点鉴权：loopback 免鉴权；非 loopback 必须 `allow_non_loopback` + 管理 Key。

    Key 只从环境变量读取（`cx_s_admin_api_key_env`，默认 `CX_S_ADMIN_API_KEY`），
    不进响应 / 日志 / `details`。

    Raises:
        affect.ServiceError: `privacy_authorization_required`（403）。
    """
    host = getattr(request.client, "host", None) if request.client is not None else None
    if _is_loopback_host(host):
        return
    allow = bool(_cfg(config, "allow_non_loopback", False))
    env_name = str(_cfg(config, "cx_s_admin_api_key_env", ADMIN_KEY_ENV) or ADMIN_KEY_ENV)
    expected = os.environ.get(env_name, "")
    provided = _provided_admin_key(request)
    if allow and expected and provided and hmac.compare_digest(provided, expected):
        return
    raise affect.ServiceError(
        "privacy_authorization_required",
        "非 loopback 来源的判定/写/删除端点必须携带管理 Key 且 allow_non_loopback=true",
        status=403,
        details={
            "reason": "admin_key_required",
            "allow_non_loopback": allow,
            "admin_key_env": env_name,
        },
    )


# --------------------------------------------------------------------------
# 管理面（/v1/admin/steer/*）：重启、就绪等待、gain override 存取与 A10 复算
# --------------------------------------------------------------------------
class _GainError(Exception):
    """管理面 gain 请求的客户端错误（默认 422，`code` 进 `error.code`）。"""

    def __init__(self, code: str, message: str, *, status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status = int(status)


def _admin_error(status_code: int, code: str, message: str, **extra: Any) -> JSONResponse:
    """管理面错误响应：`{"error": {code, message}, ...extra}`。"""
    content: dict[str, Any] = {"error": {"code": code, "message": message}}
    content.update(extra)
    return JSONResponse(status_code=status_code, content=content)


def _as_repo_path(raw: str | Path) -> Path:
    """绝对路径原样返回；相对路径按仓库根解析（与配置装载同口径）。"""
    path = Path(str(raw)).expanduser()
    return path if path.is_absolute() else resolve_path(path)


def _path_cfg(config: Any, key: str, default: str) -> Path:
    """从服务配置取路径键（缺省用仓库相对默认值）；相对路径按仓库根解析。"""
    raw = _cfg(config, key, default)
    return _as_repo_path(raw if isinstance(raw, (str, Path)) else default)


async def _restart_backend(backend: EngineBackend) -> None:
    """调用后端的 `restart()`（没有该能力的后端保持原样，不报错）。"""
    restart = getattr(backend, "restart", None)
    if callable(restart):
        await restart()


def _engine_args(backend: EngineBackend) -> list[str] | None:
    """取后端持有的引擎参数表（`ModelConfig.args`）；测试替身没有就返回 None。"""
    model = getattr(backend, "model", None)
    args = getattr(model, "args", None)
    return args if isinstance(args, list) else None


def _current_steer_arg(backend: EngineBackend) -> str | None:
    """当前 `--steer-vectors` 的取值（换表失败时回滚用）。"""
    args = _engine_args(backend)
    if args is None:
        return None
    try:
        index = args.index("--steer-vectors")
    except ValueError:
        return None
    return args[index + 1] if index + 1 < len(args) else None


def _set_steer_arg(backend: EngineBackend, value: str | None) -> None:
    """改写引擎参数里的 `--steer-vectors`（缺该开关则追加；`value=None` 表示还原为“没有”）。"""
    args = _engine_args(backend)
    if args is None or value is None:
        return
    try:
        index = args.index("--steer-vectors")
    except ValueError:
        args.extend(["--steer-vectors", value])
        return
    if index + 1 < len(args):
        args[index + 1] = value
    else:
        args.append(value)


def _repo_relative(path: Path) -> str:
    """仓库内路径写成 POSIX 相对形态（引擎参数与模型档风格一致）。"""
    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


async def _safe_restart(backend: EngineBackend) -> None:
    """回滚路径的重启：吞掉异常（回滚本身不能再抛，避免掩盖原始错误）。"""
    try:
        await _restart_backend(backend)
    except Exception:                                     # noqa: BLE001 - 回滚尽力而为
        return


async def _wait_engine_ready(backend: EngineBackend, timeout_s: float) -> Any:
    """轮询 `backend.health()` 直到 `ok=True`；超时抛 `TimeoutError`（健康探测异常直接上抛）。"""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + float(timeout_s)
    last_state = "UNKNOWN"
    while True:
        status = await backend.health()
        last_state = str(getattr(status, "state", "UNKNOWN"))
        if bool(getattr(status, "ok", False)):
            return status
        if loop.time() >= deadline:
            raise TimeoutError(
                f"引擎在 {timeout_s:g}s 内未 READY（最后状态 {last_state}）"
            )
        await asyncio.sleep(RELOAD_POLL_INTERVAL_S)


def _as_number(value: Any) -> float | None:
    """数值化（`None` / 非数值 → `None`）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _normalize_gain_patch(body: Mapping[str, Any]) -> dict[str, Any]:
    """白名单字段的取值校验与归一化（非法 → `_GainError`，不改动任何现状）。

    `alpha_norm` / `g_raw` 支持两种形态：标量（覆盖全部方向）或 `{dir_id: value}`
    映射（只覆盖点名方向，其余方向保留原系数）。
    """
    patch: dict[str, Any] = {}
    for key in ("kappa", "alpha_norm", "g_raw"):
        if key not in body:
            continue
        raw = body[key]
        if key != "kappa" and isinstance(raw, Mapping):
            if not raw:
                raise _GainError("invalid_gain_value", f"{key} 的方向映射不能为空")
            per_dir: dict[str, float] = {}
            for dir_id, value in raw.items():
                number = _as_number(value)
                if number is None or not np.isfinite(number) or number <= 0.0:
                    raise _GainError(
                        "invalid_gain_value",
                        f"{key}[{dir_id!r}] 必须是正的有限数值，实际 {value!r}",
                    )
                per_dir[str(dir_id)] = number
            patch[key] = per_dir
            continue
        number = _as_number(raw)
        if number is None or not np.isfinite(number):
            raise _GainError("invalid_gain_value", f"{key} 必须是有限数值，实际 {raw!r}")
        if key == "kappa":
            if not 0.0 <= number <= 1.0:
                raise _GainError("invalid_gain_value", f"kappa 必须在 [0,1] 内，实际 {number}")
        elif number <= 0.0:
            raise _GainError("invalid_gain_value", f"{key} 必须为正，实际 {number}")
        patch[key] = number

    if "epsilon" in body:
        raw = body["epsilon"]
        if not isinstance(raw, Mapping) or not raw:
            raise _GainError("invalid_gain_value", "epsilon 必须是非空的 {GDN,QSA} 对象")
        eps: dict[str, float] = {}
        for key, value in raw.items():
            group = str(key).upper()
            if group not in DEFAULT_EPSILON:
                raise _GainError(
                    "invalid_gain_value", f"epsilon 只允许 GDN / QSA，实际 {key!r}"
                )
            number = _as_number(value)
            if number is None or not np.isfinite(number) or number <= 0.0:
                raise _GainError(
                    "invalid_gain_value", f"epsilon[{group}] 必须是正的有限数值，实际 {value!r}"
                )
            eps[group] = number
        patch["epsilon"] = eps

    if not patch:
        raise _GainError("field_not_allowed", f"至少提供一个白名单字段 {list(GAIN_FIELDS)}")
    return patch


def _merge_gain(
    old: Mapping[str, Any], patch: Mapping[str, Any]
) -> dict[str, Any]:
    """把 patch 深度合并进 override 文档（`epsilon` 与方向映射按 key 合并，其余覆盖）。"""
    merged = json.loads(json.dumps(old)) if old else {}
    for key, value in patch.items():
        if key == "epsilon":
            eps = dict(merged.get("epsilon") or {})
            eps.update({str(k): float(v) for k, v in value.items()})
            merged["epsilon"] = eps
        elif isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            sub = dict(merged[key])
            sub.update(value)
            merged[key] = sub
        else:
            merged[key] = value
    return merged


def _read_json_doc(path: Path) -> dict[str, Any]:
    """读 JSON 文档（缺失/空文件 → `{}`；坏 JSON → `_GainError(500)`）。"""
    path = Path(path)
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        return {}
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise _GainError(
            "gain_override_corrupt", f"gain override 不是合法 JSON: {path}（{exc}）", status=500
        ) from exc
    if not isinstance(doc, dict):
        raise _GainError(
            "gain_override_corrupt",
            f"gain override 顶层必须是对象，实际 {type(doc).__name__}: {path}",
            status=500,
        )
    return doc


def _write_json_atomic(path: Path, document: Mapping[str, Any]) -> None:
    """同目录临时文件 + `os.replace` 原子落盘（失败不改目标文件）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(dict(document), ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        replace_with_retry(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _append_jsonl(path: Path, row: Mapping[str, Any]) -> None:
    """追加一行审计 JSONL（`ensure_ascii=False`，一次变更一行）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(dict(row), ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)


def _pick_steer_json(steer_dir: Path) -> Path | None:
    """A10 复算用的 steer json：优先层 31 valence 重放，其次任意 `steer_*.json`。"""
    preferred = Path(steer_dir) / "steer_replay_layer31_valence_pos.json"
    if preferred.is_file():
        return preferred
    for candidate in sorted(Path(steer_dir).glob("steer_*.json")):
        return candidate
    return None


#: A10 门控的两个可失败判据（`ratio_final` 因 λ 收缩恒 ≤ ε，不能单独作为越界判据）
#:
#: 量纲说明：`λ_t = min(1, ε_row‖H_t‖/‖Y_t‖)`，正常注入下 `‖Y‖≈‖H‖`，故 `λ/ε ≈ 1`
#: （基线 α=0.05 实测 λ∈[0.0682, 0.0691]、ε=0.07 → λ/ε≈0.97）。判据必须用**每行自己的 ε**
#: 归一（GDN/QSA 两组的 ε 不同，白名单还能单独抬某一组），不能拿 `max(eps)` 统一当分母。
A10_LAMBDA_FLOOR = 0.5          # λ/ε_row < 0.5 ⇔ ‖Y‖ 已被压到 >2‖H‖ → 越界
A10_RATIO_PRE_MAX = 0.5         # λ 前比值 > 0.5（ΔH 范数超 H 的一半）→ 越界


def _gate_a10(ratio_pre: float, lambda_ratio: float) -> tuple[bool, str]:
    """A10 门控（纯函数）：返回 `(是否越界, 原因)`。

    背景：kernel 的 `λ = min(1, ε‖H‖/‖Y‖)` 会把任意强度压回 ε 以内，所以
    `ratio_final ≤ ε` 恒成立、单看它永远拒绝不了。真正能判"请求强度是否离谱"的是
    λ 前比值与 `λ/ε`：后者太小说明 ε 上限在强行截断，前者过大说明请求已远超包络
    （基线 α=0.05 实测 ratio_pre∈[0.135, 0.142]、λ/ε≈0.97，两个判据都留有余量）。
    注：`λ/ε ≥ 1/(1+ratio_pre)`，ratio 判据通过（≤0.5）时 λ/ε≥0.667>0.5，故 λ 判据
    是冗余保护，用于 ratio 未超但 ε 被单独抬高/行级异常的场合。
    """
    if lambda_ratio < A10_LAMBDA_FLOOR:
        return True, (
            f"λ/ε={lambda_ratio:.4f} < {A10_LAMBDA_FLOOR}"
            "（ε 上限要把 ‖Y‖ 压掉一半以上）"
        )
    if ratio_pre > A10_RATIO_PRE_MAX:
        return True, (
            f"λ 前比值 {ratio_pre:.6f} > {A10_RATIO_PRE_MAX}（ΔH 范数已超过 H 的一半）"
        )
    return False, ""


def _scaled_steer_json(
    steer_json: Path,
    steer_dir: Path,
    merged_coeffs: Any,
    out_path: Path,
) -> Path | None:
    """按 override 后的系数重标 `alpha_abs`/`g`，产出 A10 复算用的临时 steer json。

    口径与 compiler 一致：`alpha_abs = κ·α_norm·h_norm`（符号沿用原单元）、`g = 1 + κ(g_raw−1)`；
    `h_norm` 取自该目录 `calib.json`；`dir_slot → dir_id` 取自 `pairs.json`。
    无法重标（缺 calib/pairs/系数）时返回 `None`，由调用方标 `a10_skipped`。
    """
    try:
        calib = json.loads((Path(steer_dir) / "calib.json").read_text(encoding="utf-8"))
        pairs = json.loads((Path(steer_dir) / "pairs.json").read_text(encoding="utf-8"))
        doc = json.loads(Path(steer_json).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(merged_coeffs, Mapping):
        return None
    kappa = _as_number(merged_coeffs.get("kappa"))
    dirs = merged_coeffs.get("dirs") if isinstance(merged_coeffs.get("dirs"), Mapping) else {}
    if kappa is None or not dirs:
        return None
    slots = pairs.get("slots") if isinstance(pairs.get("slots"), Mapping) else {}
    slot_to_dir = {int(slot): str(name) for name, slot in slots.items()}
    layers = calib.get("layers") if isinstance(calib.get("layers"), Mapping) else {}
    units = doc.get("units") if isinstance(doc.get("units"), list) else []
    if not units:
        return None
    for unit in units:
        if not isinstance(unit, MutableMapping):
            return None
        dir_id = slot_to_dir.get(int(unit.get("dir_slot", -1)))
        coeff = dirs.get(dir_id) if dir_id is not None else None
        if not isinstance(coeff, Mapping):
            return None
        alpha_norm = _as_number(coeff.get("alpha_norm"))
        g_raw = _as_number(coeff.get("g_raw"))
        h_norm = _as_number((layers.get(str(unit.get("layer"))) or {}).get("h_norm"))
        if alpha_norm is None or g_raw is None or h_norm is None:
            return None
        old_alpha = float(unit.get("alpha_abs") or 0.0)
        sign = -1.0 if old_alpha < 0 else 1.0
        unit["alpha_abs"] = sign * float(kappa) * alpha_norm * h_norm
        unit["g"] = 1.0 + float(kappa) * (g_raw - 1.0)
        unit["g_raw"] = float(g_raw)
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def _a10_check(
    override: Mapping[str, Any],
    *,
    dump_dir: Path,
    steer_dir: str,
    out_path: Path,
    merged_coeffs: Any = None,
    direction_dump_dir: str = "",
    prefer_direction_dump: bool = True,
) -> dict[str, Any]:
    """离线复算 A10（`max‖ΔH_final‖/‖H‖ ≤ ε`）；条件不足则标记 skipped 并给出原因。

    复算前先用 `merged_coeffs`（override 后的 κ/α_norm/g_raw）**重标单元**，否则算的是
    冻结的旧强度。门控用 `_gate_a10()`（λ/ε 与 λ 前比值），因为 `ratio_final` 恒 ≤ ε。

    dump 选择：默认优先方向目录自己的 `.dump`（与作业同源），缺失时回落 `dump_dir`
    （固定 124 条 probe 集）；实际使用的目录写在返回值的 `dump` 字段并进审计。

    返回 `{skipped, reason, ratio, ratio_pre, lambda_min, lambda_ratio, violation,
    reason_gate, epsilon, dump}`；`skipped=True` 时由调用方按 `gain_require_a10` 决定放行或拒绝。
    """
    raw_eps = override.get("epsilon") if isinstance(override.get("epsilon"), Mapping) else {}
    eps = {
        "GDN": float((raw_eps or {}).get("GDN", DEFAULT_EPSILON["GDN"])),
        "QSA": float((raw_eps or {}).get("QSA", DEFAULT_EPSILON["QSA"])),
    }
    result: dict[str, Any] = {
        "skipped": True,
        "reason": "",
        "ratio": None,
        "ratio_pre": None,
        "lambda_min": None,
        "lambda_ratio": None,
        "violation": False,
        "reason_gate": "",
        "epsilon": eps,
        "dump": "",
    }

    base = Path(steer_dir) if steer_dir else None
    if base is None or not (base / "calib.json").is_file():
        result["reason"] = "当前没有已激活的 steer 目录（calib.json 缺失），无法复算 A10"
        return result
    steer_json = _pick_steer_json(base)
    if steer_json is None:
        result["reason"] = f"steer 目录 {base} 里没有可复算的 steer_*.json"
        return result
    scaled = _scaled_steer_json(
        steer_json, base, merged_coeffs, Path(out_path).with_name("gain_a10_steer.json")
    )
    if scaled is None:
        result["reason"] = "无法按 override 重标单元（缺 pairs/calib/方向级系数），只能跳过"
        return result
    dump = Path(dump_dir)
    candidates: list[tuple[str, Path]] = []
    if prefer_direction_dump and direction_dump_dir:
        direction_dump = Path(direction_dump_dir)
        if direction_dump.is_dir() and any(direction_dump.glob("*.bin")):
            candidates.append(("direction", direction_dump))
    candidates.append(("global", Path(dump_dir)))
    chosen: Path | None = None
    for _label, candidate in candidates:
        if candidate.is_dir() and any(candidate.glob("*.bin")):
            chosen = candidate
            break
    if chosen is None:
        result["reason"] = f"残差 dump 目录不存在或为空: {[str(c) for _, c in candidates]}"
        return result
    dump = chosen
    result["dump"] = str(dump)
    try:
        from cx_steer.a10 import check as norm_check  # noqa: PLC0415 - 测试需可 monkeypatch
    except Exception as exc:                              # noqa: BLE001 - 缺依赖即跳过
        result["reason"] = f"cx_steer.a10 不可导入: {exc}"
        return result
    try:
        summary = norm_check(
            dump,
            base,
            scaled,
            eps_gdn=eps["GDN"],
            eps_qsa=eps["QSA"],
            out_path=out_path,
        )
    except Exception as exc:                              # noqa: BLE001 - 复算失败即跳过
        result["reason"] = f"A10 复算失败: {exc}"
        return result
    if not isinstance(summary, Mapping) or summary.get("max_ratio_final") is None:
        result["reason"] = "A10 复算未返回 max_ratio_final"
        return result

    ratio = float(summary["max_ratio_final"])
    rows: list[Mapping[str, Any]] = []
    try:
        rows = json.loads(Path(str(summary.get("out"))).read_text(encoding="utf-8")).get("rows", [])
    except (OSError, json.JSONDecodeError, TypeError):
        rows = []
    ratio_pre = max((float(row.get("ratio_pre_lambda", 0.0)) for row in rows), default=0.0)
    lambda_min = min((float(row.get("lambda_min", 1.0)) for row in rows), default=1.0)
    if not rows and summary.get("verdict") != "FAIL":
        # 复算报告没有行 = 无法判定；不能当成"通过"（避免默认 0.0/1.0 的假放行）
        result["reason"] = "A10 复算报告没有 rows（无法判定，按不可用处理）"
        return result
    # λ 与**该行自己的 ε** 归一：GDN/QSA 的 ε 不同，白名单还能单独抬某一组
    lambda_ratio = min(
        (
            float(row.get("lambda_min", 1.0))
            / max(float(row.get("epsilon") or max(eps.values())), 1e-12)
            for row in rows
        ),
        default=1.0,
    )
    verdict = summary.get("verdict")
    violation = verdict == "FAIL"
    reason_gate = ""
    if not violation:
        violation, reason_gate = _gate_a10(ratio_pre, lambda_ratio)
    return {
        "skipped": False,
        "reason": "",
        "ratio": ratio,
        "ratio_pre": ratio_pre,
        "lambda_min": lambda_min,
        "lambda_ratio": lambda_ratio,
        "violation": bool(violation),
        "reason_gate": reason_gate,
        "epsilon": eps,
        "dump": str(dump),
        "out": summary.get("out"),
    }


def _presets_with_epsilon(presets: Any, override: Mapping[str, Any]) -> Any:
    """把 override 的 `epsilon` 合进预设表（无 epsilon 覆盖则原样返回）。"""
    if not isinstance(presets, Mapping) or not presets:
        raise _GainError("presets_unavailable", "预设表缺失，无法应用注入强度", status=500)
    raw = override.get("epsilon")
    if not isinstance(raw, Mapping) or not raw:
        return presets
    gdn = raw.get("GDN")
    qsa = raw.get("QSA")
    rows: dict[str, Any] = {}
    for name, preset in presets.items():
        rows[str(name)] = replace(
            preset,
            epsilon_gdn=float(gdn) if gdn is not None else float(preset.epsilon_gdn),
            epsilon_qsa=float(qsa) if qsa is not None else float(preset.epsilon_qsa),
        )
    agents = dict(getattr(presets, "agents", {}) or {})
    return PresetTable(rows, agents)


def _merge_coeffs(base: Any, override: Mapping[str, Any]) -> Any:
    """把 override 的 `kappa/alpha_norm/g_raw` 合进 decider 系数（无方向级系数则保持原状）。"""
    base_kappa = 1.0
    dirs: dict[str, dict[str, float]] = {}
    if isinstance(base, Mapping):
        base_kappa = _as_number(base.get("kappa")) or 1.0
        raw_dirs = base.get("dirs")
        if isinstance(raw_dirs, Mapping):
            for dir_id, item in raw_dirs.items():
                if not isinstance(item, Mapping):
                    continue
                alpha = _as_number(item.get("alpha_norm"))
                g_raw = _as_number(item.get("g_raw"))
                if alpha is not None and g_raw is not None:
                    dirs[str(dir_id)] = {"alpha_norm": alpha, "g_raw": g_raw}
    if "kappa" in override:
        base_kappa = float(override["kappa"])
    if not dirs:
        # 没有方向级系数可施加（原值本来就是 None/空表）：只改 kappa 也无从生效，保持原状
        return base
    for dir_id, item in dirs.items():
        for key in ("alpha_norm", "g_raw"):
            if key not in override:
                continue
            value = override[key]
            if isinstance(value, Mapping):
                if dir_id in value:                     # 方向级覆盖：只改点名方向
                    item[key] = float(value[dir_id])
            else:                                       # 标量：覆盖全部方向（旧语义）
                item[key] = float(value)
    # `source` 只能是 decider：gain 是"管理面替 decider 改系数"，不是第三个通道。
    # 若写成 "gain_override"，`_normalize_coeffs` 会拒绝 → prepare 走 A9 恒等降级，
    # 表现为"调完 gain 后所有注入静默失效"（2026-12-06 实测 D2）。
    return {"kappa": float(base_kappa), "dirs": dirs, "source": "decider"}


def _apply_gain(runtime: _Runtime, override: Mapping[str, Any]) -> dict[str, Any]:
    """把 override 合进 coeffs/preset epsilon 并重建编排器（不重启引擎），返回生效值。"""
    old = runtime.orchestrator
    if old is None:
        raise _GainError("steering_unavailable", "服务未装配 steer 编排器", status=500)
    presets = _presets_with_epsilon(getattr(old, "presets", None), override)
    coeffs = _merge_coeffs(getattr(old, "coeffs", None), override)
    new_orch = SteeringOrchestrator(
        old.profile,
        old.registry,
        old.calib,
        presets,
        getattr(old, "compat", None),
        audit_path=getattr(old, "audit_path", None),
        debug_mode=bool(getattr(old, "debug_mode", False)),
        coeffs=coeffs,
        axis_ref=getattr(old, "axis_ref", None),
    )
    new_orch.state_epoch = int(getattr(old, "state_epoch", 0) or 0)   # epoch 不回退
    new_orch.steer_dir = str(getattr(old, "steer_dir", "") or "")      # 产物目录随编排器传递
    # 先算生效值（失败则不切换内存状态），再挂载新编排器
    applied = _effective_gain(runtime, new_orch)
    runtime.orchestrator = new_orch
    return applied


def _effective_gain(runtime: _Runtime, orch: Any = None) -> dict[str, Any]:
    """编排器里真正生效的注入强度（kappa / 逐方向 alpha_norm、g_raw / 逐预设 epsilon）。"""
    orch = orch if orch is not None else runtime.orchestrator
    kappa: float | None = None
    alphas: dict[str, float | None] = {}
    gs: dict[str, float | None] = {}
    epsilons: dict[str, dict[str, float]] = {}
    if orch is not None:
        coeffs = getattr(orch, "coeffs", None)
        if isinstance(coeffs, Mapping):
            kappa = _as_number(coeffs.get("kappa"))
            raw_dirs = coeffs.get("dirs")
            if isinstance(raw_dirs, Mapping):
                for dir_id, item in raw_dirs.items():
                    if isinstance(item, Mapping):
                        alphas[str(dir_id)] = _as_number(item.get("alpha_norm"))
                        gs[str(dir_id)] = _as_number(item.get("g_raw"))
        presets = getattr(orch, "presets", None)
        if isinstance(presets, Mapping):
            for name, preset in presets.items():
                epsilons[str(name)] = {
                    "GDN": float(getattr(preset, "epsilon_gdn", 0.0)),
                    "QSA": float(getattr(preset, "epsilon_qsa", 0.0)),
                }
    return {"kappa": kappa, "alpha_norm": alphas, "g_raw": gs, "epsilon": epsilons}


# --------------------------------------------------------------------------
# SSE 流式
# --------------------------------------------------------------------------
async def _stream(
    runtime: _Runtime,
    orch: SteeringOrchestrator,
    plan: Any,
    gen_req: GenRequest,
    *,
    response_id: str,
    queued_ms: float,
    compile_ms: float,
) -> AsyncIterator[str]:
    """SSE 分块：`data: {...}` 逐块，末 usage 块 + `data: [DONE]`（§5.2）。"""
    created = int(time.time())
    t_engine = time.perf_counter()
    first_ms: float | None = None
    first_chunk = True
    backend_ack: dict[str, Any] = {}

    async for chunk in runtime.backend.chat_stream(gen_req):
        if getattr(chunk, "steer_ack", None):
            backend_ack = dict(chunk.steer_ack)
        # 后端可能用空文本 chunk 传 steer 回执：只吸收元数据，不向客户端发空分片
        if not chunk.text and chunk.finish_reason is None and chunk.steer_ack:
            continue
        if first_ms is None:
            first_ms = (time.perf_counter() - t_engine) * 1000.0
        delta: dict[str, Any] = {"content": chunk.text}
        if first_chunk:
            delta["role"] = "assistant"
            first_chunk = False
        yield _sse(
            {
                "id": response_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": gen_req.model,
                "choices": [
                    {
                        "index": int(chunk.index),
                        "delta": delta,
                        "finish_reason": chunk.finish_reason,
                    }
                ],
            }
        )

    measured_ms = round((time.perf_counter() - t_engine) * 1000.0, 3)
    timings = _timings(queued_ms, compile_ms, first_ms or 0.0, measured_ms)
    orch.apply_backend_steer_ack(plan, backend_ack)
    row = orch.record_audit(plan, _stream_result(measured_ms), timings)
    runtime.ttft.append(
        {"ttft_ms": timings.ttft_ms, "breakdown": dict(row["ttft_breakdown_ms"])}
    )
    yield _sse(
        {
            "id": response_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": gen_req.model,
            "choices": [],
            "usage": _usage(orch, plan, timings, row),
        }
    )
    yield "data: [DONE]\n\n"


def _sse(payload: Mapping[str, Any]) -> str:
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


# --------------------------------------------------------------------------
# usage / timings
# --------------------------------------------------------------------------
def _timings(
    queued_ms: float, compile_ms: float, engine_ms: float, measured_ms: float
) -> Timings:
    """三分项按 binary 3 位小数定死，保证加总 == `ttft_ms`。"""
    engine = round(float(engine_ms) or float(measured_ms), 3)
    return Timings(
        queued_ms=round(float(queued_ms), 3),
        compile_ms=round(float(compile_ms), 3),
        engine_first_token_ms=engine,
    )


def _usage(
    orch: SteeringOrchestrator,
    plan: Any,
    timings: Timings,
    row: Mapping[str, Any],
) -> dict[str, Any]:
    """§5.3 `usage`（`ttft_breakdown_ms` 加总 == `ttft_ms`；`restore_calls` 恒 0）。"""
    epoch = int(row.get("state_epoch", orch.state_epoch))
    return {
        "steer_ack": orch.annotate_ack(plan),
        "ttft_ms": timings.ttft_ms,
        "ttft_breakdown_basis": TTFT_BREAKDOWN_BASIS,
        "ttft_breakdown_ms": {
            "queue": timings.queued_ms,
            "compile": timings.compile_ms,
            "engine_first_token": timings.engine_first_token_ms,
        },
        "restore_calls": 0,
        "state_epoch": epoch,
        "incremental_tokens": 0,
        "prefix_tokens_total": 0,
        "graph": str(row.get("graph") or GRAPH_ENGINE),
        "audit_truncated": bool(row.get("audit_truncated", False)),
        "degraded": bool(row.get("degraded", False)),
        # 降级原因对用户可见（正常为 ""）；此前只有 debug 端点返回，排查只能靠猜。
        "degraded_reason": str(row.get("degraded_reason") or ""),
    }


# --------------------------------------------------------------------------
# 后端调用
# --------------------------------------------------------------------------
async def _apply_steer(
    backend: EngineBackend, plan: Any, request_id: int, *, orch: Any = None
) -> None:
    """`GEN` 前下发 `STEER`（`enabled=false` 也下发，显式清除 sticky）。"""
    if getattr(backend, "steers_in_chat", False):
        return                                            # 后端在 chat 内部已按 request_id 下发
    try:
        response = await backend.steer(plan, request_id)
    except Exception as exc:                              # noqa: BLE001 - 分类后重抛
        if _named(exc, _STEER_UNSUPPORTED_NAMES):
            if plan.enabled:
                # A12：后端不支持真注入 → 恒等回退（不阻塞对话）。
                # 与 steers_in_chat 路径共用同一降级入口（同步 spec），避免两处语义漂移。
                runtime_orch = orch
                if runtime_orch is not None:
                    runtime_orch.apply_backend_steer_ack(
                        plan,
                        {
                            "degraded": True,
                            "reason": f"steer_unsupported:{type(exc).__name__}",
                        },
                    )
                else:
                    plan.enabled = False
                    plan.units = []
                    plan.degraded = True
                    if plan.spec is not None:
                        plan.spec.enabled = False
                        plan.spec.n_units = 0
                    plan.degraded_reason = f"steer_unsupported:{type(exc).__name__}"
            return
        if _named(exc, _ENGINE_ERROR_NAMES):
            raise ContractError(
                f"引擎不可用：{exc}", status=503, code="engine_unavailable"
            ) from exc
        raise
    if isinstance(response, Mapping):
        plan.audit["engine_steer"] = dict(response)


async def _backend_call(awaitable: Any) -> Any:
    """后端 awaitable → 结果；引擎类错误统一映射 503（§5.2 / A6）。"""
    try:
        return await awaitable
    except ContractError:
        raise
    except Exception as exc:                              # noqa: BLE001 - 分类后重抛
        if _named(exc, _ENGINE_ERROR_NAMES):
            raise ContractError(
                f"引擎不可用：{exc}", status=503, code="engine_unavailable"
            ) from exc
        raise


# --------------------------------------------------------------------------
# 请求校验
# --------------------------------------------------------------------------
async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception as exc:                              # noqa: BLE001 - 统一 400
        raise ContractError(f"请求体不是合法 JSON: {exc}") from exc
    if not isinstance(body, dict):
        raise ContractError(f"请求体必须是 JSON 对象，实际 {type(body).__name__}")
    return body


def _check_model(body: Mapping[str, Any], profile: ModelProfile) -> None:
    model = body.get("model")
    if not isinstance(model, str) or not model:
        raise ContractError("缺少 model 字段（必须是本服务模型 tag）", code="model_missing")
    if model != profile.model_tag:
        raise ContractError(
            f"model={model!r} 不匹配本服务模型 {profile.model_tag!r}",
            code="model_mismatch",
        )


def _check_messages(body: Mapping[str, Any]) -> list[ChatMessage]:
    """`messages` → `ChatMessage` 列表；`content` 支持旧字符串与 parts 两种形态。

    parts 形态的结构约束（`vision_protocol.md §1.1`）：`type` 只允许 `text` / `image_url`
    （其它 → `images_unsupported`）。图的全部数值校验由 `_check_images` 负责。
    """
    raw = body.get("messages")
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ContractError("messages 必须是非空数组")
    messages: list[ChatMessage] = []
    image_parts: list[Mapping[str, Any]] = []
    counts: list[int] = []                            # 每条消息的图数（与 messages 对齐）
    for i, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ContractError(f"messages[{i}] 必须是对象")
        role = item.get("role")
        content = item.get("content")
        if not isinstance(role, str) or not role:
            raise ContractError(f"messages[{i}].role 必须是非空字符串")
        if isinstance(content, str):
            messages.append(ChatMessage(role=role, content=content))
            counts.append(0)
            continue
        if not isinstance(content, (list, tuple)):
            raise ContractError(f"messages[{i}].content 必须是字符串或 parts 数组")
        if not content:
            raise ContractError(f"messages[{i}].content 是空数组", code="image_invalid")
        texts: list[str] = []
        mine = 0
        for j, part in enumerate(content):
            where = f"messages[{i}].content[{j}]"
            if not isinstance(part, Mapping):
                raise ContractError(f"{where} 必须是对象", code="images_unsupported")
            ptype = part.get("type")
            if ptype == "text":
                text = part.get("text")
                if not isinstance(text, str):
                    raise ContractError(f"{where}.text 必须是字符串")
                texts.append(text)
                continue
            if ptype == "image_url":
                image_parts.append({**part, "_where": where})
                mine += 1
                continue
            raise ContractError(
                f"{where}.type={ptype!r} 不受支持（只允许 text / image_url）",
                code="images_unsupported",
            )
        if not texts and not mine:
            raise ContractError(
                f"messages[{i}].content 没有任何 text 或图", code="image_invalid"
            )
        messages.append(ChatMessage(role=role, content="".join(texts)))
        counts.append(mine)

    sources = _check_images(image_parts)              # 图数上限 + 逐图校验（顺序 = parts 顺序）
    cursor = 0
    for message, count in zip(messages, counts):
        message.images = sources[cursor:cursor + count]
        cursor += count
    return messages


def _decode_image_url(part: Mapping[str, Any], *, where: str) -> ImageSource:
    """一个 `image_url` part → `ImageSource`；顺序为"先按长度预判，再解码，再归一化"。"""
    image_url = part.get("image_url")
    url = image_url.get("url") if isinstance(image_url, Mapping) else None
    raw, mime = vision.decode_data_url(url, where=where)
    normalized, out_mime = vision.normalize_image(raw, mime)
    content_sha256, _, _ = vision.content_identity(normalized)
    return ImageSource(data=normalized, mime=out_mime, content_sha256=content_sha256)


def _check_images(parts: Sequence[Mapping[str, Any]]) -> list[ImageSource]:
    """全部 `image_url` parts → `ImageSource` 列表（顺序即 parts 顺序）。

    按任务口径在这里一次做完四件事：**图数 ≤ 4**（`images_unsupported`）、
    **base64 长度预判**（超 44,739,244 未解码即拒，`image_too_large`）、
    **原始字节 ≤ 32 MiB**、**MIME 白名单**（`image_unsupported_type`），随后归一化。
    """
    if len(parts) > vision.IMAGES_PER_REQUEST_MAX:
        raise ContractError(
            f"每请求图数 {len(parts)} 超过上限 {vision.IMAGES_PER_REQUEST_MAX}",
            code="images_unsupported",
        )
    return [
        _decode_image_url(part, where=str(part.get("_where") or "image_url"))
        for part in parts
    ]


def _collect_images(messages: Sequence[ChatMessage]) -> list[ImageSource]:
    """按消息顺序摊平所有图（= `_check_images` 的返回顺序）。"""
    return [src for m in messages for src in (m.images or [])]


def _preflight_vision(backend: EngineBackend, images: Sequence[ImageSource]) -> None:
    """有图 → 后端必须支持视觉；不支持时**不得**静默降级为纯文本（`main_visual_unavailable`）。"""
    if not images:
        return
    if getattr(backend, "supports_vision", False):
        return
    raise ContractError(
        "主视觉不可用：后端未装配视觉编码器（不得静默降级为纯文本）",
        status=503,
        code="main_visual_unavailable",
    )


def _int_field(body: Mapping[str, Any], key: str, default: int) -> int:
    value = body.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ContractError(f"{key} 必须是正整数，实际 {value!r}")
    return value


def _float_field(body: Mapping[str, Any], key: str, default: float) -> float:
    value = body.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(f"{key} 必须是数值，实际 {value!r}")
    return float(value)


def _stop_field(body: Mapping[str, Any]) -> list[str]:
    value = body.get("stop")
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
        return list(value)
    raise ContractError(f"stop 必须是字符串或字符串数组，实际 {value!r}")


# --------------------------------------------------------------------------
# 模型卡片 / 配置读取
# --------------------------------------------------------------------------
def _model_card(profile: ModelProfile) -> dict[str, Any]:
    context_length = int(
        getattr(profile, "context_length", 0) or profile.max_position_embeddings
    )
    return {
        "id": profile.model_tag,
        "object": "model",
        "created": 0,
        "owned_by": OWNED_BY,
        "context_length": context_length,
        "n_streams": int(profile.n_streams),
    }


def _cfg(config: Any, key: str, default: Any = None) -> Any:
    if config is None:
        return default
    if isinstance(config, Mapping):
        return config.get(key, default)
    return getattr(config, key, default)


def _resolve_profile(model_config: Any, orchestrator: Any) -> ModelProfile:
    if isinstance(model_config, ModelProfile):
        return model_config
    candidate = _cfg(model_config, "profile")
    if isinstance(candidate, ModelProfile):
        return candidate
    if isinstance(candidate, str):
        return get_profile(candidate)
    for key in ("tag", "model_tag", "model", "model_key", "name"):
        value = _cfg(model_config, key)
        if isinstance(value, str):
            found = resolve_profile(value)
            if found is not None:
                return found
    profile = getattr(orchestrator, "profile", None)
    if isinstance(profile, ModelProfile):
        return profile
    raise ContractError(
        "无法从 model_config 解析 ModelProfile（需 tag / model_tag / model 之一）",
        status=500,
        code="model_config_invalid",
    )


def _compat_sha(orchestrator: Any) -> str:
    compat = getattr(orchestrator, "compat", None)
    if isinstance(compat, Mapping):
        return str(compat.get("sha256") or "")
    return str(getattr(compat, "sha256", "") or "") if compat is not None else ""


def _state_epoch(orchestrator: Any) -> int:
    return int(getattr(orchestrator, "state_epoch", 0) or 0)


def _percentiles(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"p50": None, "p95": None, "mean": None}
    arr = np.asarray(values, dtype=np.float64)
    return {
        "p50": round(float(np.percentile(arr, 50)), 3),
        "p95": round(float(np.percentile(arr, 95)), 3),
        "mean": round(float(arr.mean()), 3),
    }


def _stream_result(engine_ms: float) -> GenResult:
    """流式轮次的 `GenResult` 占位（token 已即时下发，引擎只在 DONE 回审计汇总）。"""
    return GenResult(
        text="",
        prompt_tokens=0,
        completion_tokens=0,
        timings=Timings(engine_first_token_ms=engine_ms),
    )


def _named(exc: BaseException, names: frozenset[str]) -> bool:
    """按类名识别跨模块错误（`EngineDied` / `SteerUnsupported` 由后端实现方定义）。"""
    return any(klass.__name__ in names for klass in type(exc).__mro__)


__all__ = ["TTFT_WINDOW", "create_app"]
