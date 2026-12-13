"""CX-S 公共接口契约：`cx_serve.config`（零实现）。"""

from __future__ import annotations

from pathlib import Path

ENV_PREFIX: str
DEFAULT_SERVICE_CONFIG: Path

class ServiceConfig:
    host: str
    port: int
    engine_timeout_s: float
    restart_max: int
    audit_path: Path
    reports_dir: Path
    debug_mode: bool
    admin_enabled: bool
    gain_require_a10: bool
    a10_prefer_direction_dump: bool
    model_config_path: Path
    def resolved(self) -> ServiceConfig: ...

class ModelConfig:
    name: str
    tag: str
    backend: str
    exe: Path
    args: list[str]
    env: dict[str, str]
    gpu: list[int]
    pack_paths: dict[str, Path]
    context_length: int
    n_streams: int
    ttft_target_ms: float
    tokenizer: str
    def resolved(self) -> ModelConfig: ...

def resolve_path(path: str | Path) -> Path: ...
def load_service_config(path: str | Path = ...) -> ServiceConfig: ...
def load_model_config(path: str | Path) -> ModelConfig: ...
