"""接口契约：`cx_serve.affect_decision`（T6c 情绪判定服务，CX-S 侧纯同步层）。

只声明签名，零实现。判定入口 `decide()` 不启动 HTTP、不读 wall clock：
同输入（含显式 `trace_id`）逐字段一致；未命中 / 未标定 / 无方向一律返回
`unavailable` + 原因，不伪造方向。
"""

from pathlib import Path
from typing import Any, Mapping

class KnobRejection(ValueError):
    """旋钮 / 判定配置被拒（内部码，不写入 `errors.md` 的 38 码表）。"""

    code: str
    details: dict[str, Any]
    def __init__(
        self, code: str, message: str, *, details: Mapping[str, Any] | None = None
    ) -> None: ...

class Direction:
    """目录中的单个情绪方向（`catalog.json` 一行，只读）。"""

    dir_id: str
    label_zh: str
    category: str
    dir_slot: int
    valence: float
    arousal: float
    status: str
    prior: bool
    layer: int
    def to_dict(self) -> dict[str, Any]: ...

class EmotionCatalog:
    """106 词情绪方向目录（`sha256` 可复算）。"""

    catalog_version: str
    layer: int
    max_dirs: int
    directions: tuple[Direction, ...]
    sha256: str
    def get(self, dir_id: str) -> Direction | None: ...
    def by_slot(self, dir_slot: int) -> Direction | None: ...
    def to_dict(self) -> dict[str, Any]: ...

def catalog_from_mapping(raw: Mapping[str, Any]) -> EmotionCatalog: ...
def load_catalog(path: str | Path | None = None) -> EmotionCatalog: ...
def coefficient(
    intensity: float, *, c_max: float = ..., gamma: float = ...
) -> float: ...
def resolve_knob(
    knob: float | int | Mapping[str, Any] | None = None,
    *,
    layer: int | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]: ...
def decide(
    state: Mapping[str, float] | Any | None,
    episode: Mapping[str, Any] | None,
    knob: float | int | Mapping[str, Any] | None = None,
    catalog: EmotionCatalog | Mapping[str, Any] | None = None,
    directions: Mapping[str, Any] | str | Path | None = None,
    *,
    context: Mapping[str, Any] | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]: ...
