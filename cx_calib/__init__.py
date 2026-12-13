"""自定义方向标定服务 `cx_calib`（独立可运行，不与 CX-O 集成）。

链路：提交样本 → 独立引擎 probe → 离线标定 → 注册方向 → 激活 → 调整注入强度 → 出实验报告。
本包只依赖标准库 + `fastapi` / `pydantic` / `PyYAML`；契约语义复用 `cx_steer`。

模块：
- `config`   `CalibConfig` / `load_config`（路径相对仓库根解析）
- `registry` `registry.json` 读写（JSON + 原子写）
- `state`    `CalibState`（`app.state.cx_calib`）
- `app`      `create_app(config)`（6 个 router 的装配）
- `routers/` health / directions（Task 1）+ jobs / activate / injection / reports（骨架）
"""

from __future__ import annotations

__version__ = "0.1.0"

from .app import create_app  # noqa: F401
from .config import CalibConfig, load_config, resolve_path  # noqa: F401
from .registry import Registry, RegistryCorrupt  # noqa: F401
from .state import CalibState  # noqa: F401

__all__ = [
    "CalibConfig",
    "CalibState",
    "Registry",
    "RegistryCorrupt",
    "create_app",
    "load_config",
    "resolve_path",
]
