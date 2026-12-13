"""标定服务运行时状态（挂在 `app.state.cx_calib`）。

Task 1 只装配 `config` 与 `registry`；`jobs` 是**为 Task 2 预留的占位字段**：
Task 2 在启动时把 `JobManager`（单作业串行，`max_jobs=1`）注入进来，
router 层始终按 `state.jobs` 取用，因此骨架期与实现期的调用写法一致。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import CalibConfig
from .registry import Registry


@dataclass
class CalibState:
    """服务级常驻状态（单会话，无多租户）。

    Attributes:
        config: 已解析为绝对路径的服务配置。
        registry: 方向注册表（`registry.json`）。
        jobs: 标定作业管理器；Task 1 为 `None`，Task 2 注入 `JobManager`。
        injection: 注入强度代理；`None` 表示用 `cx_calib.injection` 模块实现
            （测试可注入替身，路由层按 `state.injection` 取用）。
    """

    config: CalibConfig
    registry: Registry
    jobs: Any = None
    #: 注入强度代理；`None` 时路由层直接用 `cx_calib.injection` 模块（测试可注入替身）
    injection: Any = None


__all__ = ["CalibState"]
