"""CX-S 公共接口契约：`cx_calib.config`（零实现）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

DEFAULT_CONFIG: Path
REPO_ROOT: Path

def resolve_path(path: str | Path, root: str | Path | None = None) -> Path: ...

class CalibConfig:
    host: str
    port: int
    model_config: Path
    inference_base_url: str
    directions_dir: Path
    reports_dir: Path
    tokenizer: Path
    engine_exe: Path
    engine_args: list[str]
    probe_timeout_s: float
    max_jobs: int
    root: Path
    def resolve(self) -> CalibConfig: ...
    def summary(self) -> dict[str, Any]: ...

def load_config(
    path: str | Path = ..., root: str | Path | None = None
) -> CalibConfig: ...
