"""CX-S 公共接口契约：`cx_steer.a10`（A10 范数上界复算，零实现）。

返回 summary 至少含：`row_count` / `pass_count` / `max_ratio_final` /
`max_ratio_layer` / `margin` / `verdict`，并由调用方附加 `out`。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

DEFAULT_DUMP: str
DEFAULT_CALIB: str
DEFAULT_STEER: str
DEFAULT_OUT: str

def check(
    dump_dir: str | Path,
    calib_dir: str | Path,
    steer_json: str | Path,
    *,
    model: str = "qwen3.6:35a3b",
    eps_gdn: float = 0.05,
    eps_qsa: float = 0.07,
    probe: str | None = None,
    out_path: str | Path = ...,
) -> dict[str, Any]: ...
