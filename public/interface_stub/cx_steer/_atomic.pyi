"""CX-S 公共接口契约：`cx_steer._atomic`（中性共享原子写，零实现）。"""

from __future__ import annotations

from pathlib import Path

def replace_with_retry(src: str | Path, dst: str | Path) -> None: ...
