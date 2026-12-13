"""CLI 兼容入口：A10 范数上界复算（实现已移至 `cx_steer.a10`）。

用法保持不变：
    python tools/check_norm_bound.py --dump-dir ... --calib-dir ... --steer-json ...
新代码请直接依赖 `cx_steer.a10.check`，不要反向依赖 tools。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cx_steer.a10 import build_parser, check, clamp, delta_h, main  # noqa: E402,F401

if __name__ == "__main__":
    raise SystemExit(main())
