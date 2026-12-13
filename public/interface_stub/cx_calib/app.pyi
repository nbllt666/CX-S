"""CX-S 公共接口契约：`cx_calib.app`（零实现）。"""

from __future__ import annotations

from typing import Any

from cx_calib.config import CalibConfig

def create_app(config: CalibConfig) -> Any: ...
