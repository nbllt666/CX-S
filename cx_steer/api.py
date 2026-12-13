"""FastAPI 契约层（§10.0 / §10.2 / §10.2.1 / §10.3 / §11）。

口径（写死）：
- `POST /v1/chat/completions`：`steer` 必须**顶层**（省略 → 400）；adapter 每轮**无条件**下发，
  `steer_ack` 回显；与常驻 session 的 `begin_round` / `post_write` 严格配对；
- `POST /v1/debug/steer`：`debug_mode=false` 时**不注册**（404）；体 = 标准体 `steer` 字段内容，
  走同一 `SteerAdapter`（`debug=True`），只回 `{"steer_ack": ...}`；
- `GET /healthz`：`status` / `model` / `compat_sha256`；
- 错误：`ContractError` → 原 status + `err.to_dict()`；未捕获异常交给框架 500（**不吞**）；
- `usage.ttft_breakdown_ms` 分项按 **critical** 口径**精确加总**到 `ttft_ms`
  （`audit.check_ttft_breakdown` 校验；默认分项/`ttft_ms` 仅演示，不绑定旧硬件数字）；
- 度量：`restore_calls`（恒 0）/ `state_epoch` / `incremental_tokens` / `prefix_tokens_total`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .adapter import AdapterResult, ParsedSteer, SteerAdapter
from .audit import check_ttft_breakdown
from .compiler import SteerCompiler
from .errors import ContractError
from .presets import default_mapping_ga, first_preset
from .session import PersistentSession, SessionState

#: 响应 `graph` 选路（t2 增量走 `G_fast`，spec=0）
GRAPH_FAST = "G_fast"

#: mock 引擎的 TTFT 分项默认值（**仅演示**；改配置必须加总等于 `ttft_ms`）
DEFAULT_TTFT_BREAKDOWN_MS: dict[str, float] = {
    "decider": 0.4,
    "steer_parse": 0.5,
    "incremental": 11.2,
    "first_decode": 24.6,
    "ple": 0.2,
    "expert": 0.5,
    "predictor": 0.9,
    "clamp": 0.4,
}

#: mock 引擎默认增量 token 数（个位数新 token）
DEFAULT_INCREMENTAL_TOKENS = 4


@dataclass
class Components:
    """依赖装配（各项可空：`adapter` / `session` 缺省时按其余组件现构造）。"""

    profile: Any = None
    registry: Any = None
    calib: Any = None
    presets: Any = None
    adapter: SteerAdapter | None = None
    session: PersistentSession | None = None
    compat: Any = None
    compat_sha256: str = ""
    mapping_ga: Any = None
    #: decider mock：`ParsedSteer -> {kappa, dirs:{dir_id:{alpha_norm,g_raw}}}`（None → 降级恒等）
    coeffs_provider: Callable[[ParsedSteer], Mapping[str, Any] | None] | None = None
    #: 静态系数（无 provider 时使用）
    coeffs: Mapping[str, Any] | None = None
    ttft_breakdown_ms: Mapping[str, float] | None = None
    ttft_ms: float | None = None
    incremental_tokens: int = DEFAULT_INCREMENTAL_TOKENS
    mock_content: str = "mock"


@dataclass
class _Runtime:
    """mock 引擎的轮次账本（只用于响应里的度量字段）。"""

    requests: int = 0
    prefix_tokens_total: int = 0


def create_app(components: Components, *, debug_mode: bool = False) -> FastAPI:
    """构造 FastAPI 应用（`debug_mode=true` 才注册 `/v1/debug/steer`）。"""
    adapter = _ensure_adapter(components, debug_mode)
    session = _ensure_session(components)

    breakdown = {
        str(k): float(v)
        for k, v in (components.ttft_breakdown_ms or DEFAULT_TTFT_BREAKDOWN_MS).items()
    }
    ttft_ms = (
        round(float(sum(breakdown.values())), 3)
        if components.ttft_ms is None
        else float(components.ttft_ms)
    )
    check_ttft_breakdown(breakdown, ttft_ms, "critical")     # 启动即 fail-fast

    incremental_tokens = int(components.incremental_tokens)
    runtime = _Runtime()

    app = FastAPI(title="CX-S steer contract", version="0.1.0")
    app.state.cx_components = components
    app.state.cx_session = session
    app.state.cx_adapter = adapter

    @app.exception_handler(ContractError)
    async def _contract_error_handler(_: Request, exc: ContractError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content=exc.to_dict())

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        profile = components.profile or getattr(adapter, "profile", None)
        return {
            "status": "ok",
            "model": getattr(profile, "model_tag", "") if profile is not None else "",
            "compat_sha256": components.compat_sha256,
        }

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> JSONResponse:
        body = await _json_body(request)

        parsed = adapter.parse(body, nested=True, debug=False)
        ticket = session.begin_round(parsed)
        if ticket["force_identity"]:
            result = adapter.identity(parsed, reason=ticket["reason"] or "session_identity")
        else:
            result = adapter.apply(parsed, coeffs=_coeffs_for(components, parsed))
        snapshot = session.post_write()

        runtime.requests += 1
        runtime.prefix_tokens_total += incremental_tokens
        check_ttft_breakdown(breakdown, ttft_ms, "critical")

        usage = {
            "steer_ack": result.ack,
            "ttft_ms": ttft_ms,
            "ttft_breakdown_basis": "critical",
            "ttft_breakdown_ms": dict(breakdown),
            "restore_calls": snapshot["restore_calls"],
            "state_epoch": snapshot["state_epoch"],
            "incremental_tokens": incremental_tokens,
            "prefix_tokens_total": runtime.prefix_tokens_total,
            "graph": GRAPH_FAST,
            "audit_truncated": False,
        }
        payload = {
            "id": _response_id(parsed, runtime),
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": _mock_reply(components, result),
                    }
                }
            ],
            "usage": usage,
        }
        return JSONResponse(status_code=200, content=payload)

    if debug_mode:

        @app.post("/v1/debug/steer")
        async def debug_steer(request: Request) -> JSONResponse:
            body = await _json_body(request)

            parsed = adapter.parse(body, nested=False, debug=True)
            ticket = session.begin_round(parsed)
            if ticket["force_identity"]:
                result = adapter.identity(parsed, reason=ticket["reason"] or "session_identity")
            else:
                result = adapter.apply(parsed, coeffs=_coeffs_for(components, parsed))
            session.post_write()

            runtime.requests += 1
            return JSONResponse(status_code=200, content={"steer_ack": result.ack})

    return app


# --------------------------------------------------------------------------
# 内部工具
# --------------------------------------------------------------------------
async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception as exc:                      # noqa: BLE001 - JSON 解析失败统一 400
        raise ContractError(f"请求体不是合法 JSON: {exc}") from exc
    if not isinstance(body, dict):
        raise ContractError(f"请求体必须是 JSON 对象，实际 {type(body).__name__}")
    return body


def _coeffs_for(components: Components, parsed: ParsedSteer) -> Any:
    if components.coeffs_provider is not None:
        return components.coeffs_provider(parsed)
    return components.coeffs


def _ensure_adapter(components: Components, debug_mode: bool) -> SteerAdapter:
    if components.adapter is not None:
        if debug_mode:
            components.adapter.debug_mode = True
        return components.adapter

    missing = [
        name
        for name in ("profile", "registry", "calib", "presets")
        if getattr(components, name) is None
    ]
    if missing:
        raise ContractError(
            f"create_app 缺少依赖 {missing}（需 adapter，或 profile/registry/calib/presets 全套）",
            status=500,
            code="components_incomplete",
        )
    preset = first_preset(components.presets)
    mapping_ga = components.mapping_ga
    # 每个 preset 版本各一份 compiler（多 agent 多 preset 时不得错配版本）
    compilers: dict[int, SteerCompiler] = {}
    for item in components.presets.values():
        compilers[int(item.version)] = SteerCompiler(
            components.profile,
            components.registry,
            components.calib,
            item,
            components.compat,
        )
    if int(preset.version) not in compilers:
        compilers[int(preset.version)] = SteerCompiler(
            components.profile,
            components.registry,
            components.calib,
            preset,
            components.compat,
        )
    return SteerAdapter(
        components.profile,
        components.registry,
        components.calib,
        components.presets,
        compilers,
        debug_mode=debug_mode,
        mapping_ga=default_mapping_ga() if mapping_ga is None else mapping_ga,
    )


def _ensure_session(components: Components) -> PersistentSession:
    session = components.session
    if session is None:
        session = PersistentSession()
    if session.state is SessionState.COLD:
        session.cold_start()
    return session


def _response_id(parsed: ParsedSteer, runtime: _Runtime) -> str:
    seed = parsed.request_id or runtime.requests
    return f"chatcmpl-cx-{seed}"


def _mock_reply(components: Components, result: AdapterResult) -> str:
    suffix = "steer" if result.applied else "identity"
    return f"{components.mock_content}:{suffix}"


__all__ = [
    "DEFAULT_INCREMENTAL_TOKENS",
    "DEFAULT_TTFT_BREAKDOWN_MS",
    "GRAPH_FAST",
    "Components",
    "create_app",
]
