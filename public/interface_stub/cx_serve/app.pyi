"""CX-S 公共接口契约：`cx_serve.app`（零实现）。

管理面 HTTP 契约（非 Python 签名）：
- `POST /v1/admin/steer/gain`：200 生效；422 `a10_violation` / `unknown_direction`；
  409 `a10_unavailable`（`gain_require_a10=true` 时）；拒绝也写 `gain_audit.jsonl`。
"""

from __future__ import annotations

from typing import Any

def create_app(
    service_config: Any,
    model_config: Any,
    backend: Any,
    orchestrator: Any | None = None,
) -> Any: ...
