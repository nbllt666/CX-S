"""标定服务 HTTP 装配：`create_app(config)` → `FastAPI`。

职责（只做装配，不做业务）：
1. 解析配置路径（`CalibConfig.resolve()`）；
2. 构造注册表 `Registry(<directions_dir>/registry.json)` 并**预读一次**：
   文件损坏时抛 `RegistryCorrupt` → 拒绝启动（不静默重建，避免覆盖人工恢复线索）；
3. 组装 `CalibState` 挂到 `app.state.cx_calib`；
4. 注册 6 个 router（health / directions 由 Task 1 实现，其余为 Task 2/3/4/5 的骨架）。

端点总览：

===============================  ======  ==================================
路径                             方法    归属
===============================  ======  ==================================
`/healthz`                       GET     Task 1
`/v1/directions`                 GET     Task 1
`/v1/directions/{dir_id}`        GET     Task 1
`/v1/jobs`                       POST    Task 2
`/v1/jobs/{job_id}`              GET     Task 2
`/v1/directions/{dir_id}/activate` POST  Task 3（骨架 501）
`/v1/injection`                  POST    Task 4（骨架 501）
`/v1/injection`                  GET     Task 4（骨架 501）
`/v1/directions/{dir_id}/report` GET     Task 5
===============================  ======  ==================================
"""

from __future__ import annotations

from fastapi import FastAPI

from .config import CalibConfig
from .jobs import JobManager
from .registry import Registry
from .routers import activate, directions, health, injection, jobs, reports
from .state import CalibState

#: 服务版本（与 `cx_calib.__version__` 同步）
API_VERSION = "0.1.0"


def create_app(config: CalibConfig) -> FastAPI:
    """构造标定服务应用。

    Args:
        config: 服务配置（路径字段未解析也可，内部会 `resolve()`）。

    Raises:
        RegistryCorrupt: `registry.json` 存在但损坏（拒绝启动，附恢复提示）。
    """
    resolved = config.resolve()
    registry = Registry.in_directions_dir(resolved.directions_dir)
    registry.load()                                        # 启动期校验，损坏即抛

    app = FastAPI(
        title="cx-calib",
        version=API_VERSION,
        description="自定义方向标定服务（提交样本 → 标定 → 注册 → 激活 → 调整注入强度）",
    )
    app.state.cx_calib = CalibState(config=resolved, registry=registry)
    # Task 2：作业管理器（单卡串行，max_jobs=1），router 统一按 `state.jobs` 取用
    app.state.cx_calib.jobs = JobManager(resolved, registry)

    for module in (health, directions, jobs, activate, injection, reports):
        app.include_router(module.router)
    return app


__all__ = ["API_VERSION", "create_app"]
