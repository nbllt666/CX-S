"""CX-S 公共接口契约：`cx_calib.jobs`（零实现）。

错误码：invalid_request / insufficient_samples / duplicate_samples / too_many_tokens /
invalid_layers / slot_conflict / encode_failed（提交期，HTTP 400 或 409）；
运行期：probe_failed / contract_error / internal_error（job.state=failed）。
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from cx_calib.config import CalibConfig
from cx_calib.registry import Registry
from cx_steer.types import ModelProfile

MAX_DIRS: int

class JobRejected(Exception):
    code: str
    message: str
    status: int
    def __init__(self, code: str, message: str, status: int = 400) -> None: ...

class JobError(Exception):
    code: str
    def __init__(self, code: str, message: str) -> None: ...

def resolve_layers(profile: ModelProfile, layers: Any) -> list[int]: ...

class JobManager:
    def __init__(
        self,
        config: CalibConfig,
        registry: Registry,
        *,
        profile: ModelProfile | None = None,
        encoder: Callable[[list[str], list[str]], list[tuple[str, list[int]]]] | None = None,
        max_jobs: int | None = None,
    ) -> None: ...
    def submit(self, spec: Mapping[str, Any]) -> dict[str, Any]: ...
    def get(self, job_id: str) -> dict[str, Any] | None: ...
    def list(self) -> list[dict[str, Any]]: ...
    def wait(
        self, job_id: str, timeout: float = 60.0, interval: float = 0.05
    ) -> dict[str, Any]: ...
