"""CX-S 低延迟动机注入（qwen3.6 / qwen4 35B-A3B 适配）。

本包是「动机向量注入」契约的 CPU 侧参考实现：
- 模型档案与 compat 哈希链
- SteerCompiler（Step 0–6）与 flat InjectUnit[]
- clamp_step / compose_step 纯标量核（与 CUDA 单一 header 位级镜像）
- Step 8 堆叠矩阵运算与审计
- 离线标量回放器 steer_replay（A9b 唯一数据源）
- HTTP 适配层与会话状态机（mock 引擎，可替换为 Strata）

设计约束：所有架构常数来自 ModelProfile，禁止硬编码层数 / hidden / 流数。
"""

from __future__ import annotations

__version__ = "0.1.0"

from .errors import CompatMismatch, ContractError, FailFast  # noqa: F401
from .types import (  # noqa: F401
    CalibData,
    CalibLayer,
    ClampSide,
    CompiledSteer,
    InjectUnit,
    LayerGroup,
    ModelProfile,
    PairMode,
    Preset,
    ReplayRow,
    SteeringSpec,
    UnitRole,
)
