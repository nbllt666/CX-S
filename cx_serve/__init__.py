"""独立推理服务 `cx_serve`（v4.0 §5）：OpenAI 兼容 API + 引擎托管 + 双引擎后端。"""

from __future__ import annotations

from cx_serve.backends.strata import (
    BackendError,
    SteerUnsupported,
    StrataBackend,
    build_steer_payload,
)
from cx_serve.config import (
    ModelConfig,
    ServiceConfig,
    load_model_config,
    load_service_config,
)
from cx_serve.engine.line_protocol import (
    EngineDied,
    EngineError,
    EngineEvent,
    EngineLineProtocol,
    EngineRequestError,
    EngineStartTimeout,
    EngineSteerError,
    EngineTimeout,
    encode_gen,
    parse_line,
)
from cx_serve.engine.supervisor import EngineStartError, EngineState, EngineSupervisor

__all__ = [
    "BackendError",
    "EngineDied",
    "EngineError",
    "EngineEvent",
    "EngineLineProtocol",
    "EngineRequestError",
    "EngineStartError",
    "EngineStartTimeout",
    "EngineState",
    "EngineSteerError",
    "EngineSupervisor",
    "EngineTimeout",
    "ModelConfig",
    "ServiceConfig",
    "SteerUnsupported",
    "StrataBackend",
    "build_steer_payload",
    "encode_gen",
    "load_model_config",
    "load_service_config",
    "parse_line",
]
