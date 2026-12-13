"""cx_serve 与引擎后端共享的数据类型（稳定接口，禁止下游各自发明字段）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal, Protocol, TypedDict, runtime_checkable

from cx_steer.types import InjectUnit, SteeringSpec


# --------------------------------------------------------------------------- content parts
#: OpenAI `content` parts 的两种形态（其它 `type` → `images_unsupported`）。
#: 只扩数据类，**不扩 `EngineBackend` 协议**（改协议会破契约）。


class ImageUrl(TypedDict):
    """`image_url` part 的载荷：只接受 `data:<mime>;base64,<payload>`。"""

    url: str


class TextPart(TypedDict):
    type: Literal["text"]
    text: str


class ImageUrlPart(TypedDict):
    type: Literal["image_url"]
    image_url: ImageUrl


ContentPart = TextPart | ImageUrlPart


@dataclass
class ImageSource:
    """一张已归一化的图（`data`/`mime` 由 `app.py` 校验后填入，不来自客户端）。"""

    data: bytes
    mime: str
    #: 归一化字节的 sha256（64 hex；`app.py` 归一化后填入，空串表示未计算）
    content_sha256: str = ""
    #: 客户端可传但**忽略**（不参与预处理与编码，不得据此改变 token 数）
    detail: str | None = None


@dataclass
class VisionOptions:
    """每请求视觉覆盖项（默认取 `VisionConfig`）。"""

    max_image_tokens: int = 300
    images_per_request_max: int = 4
    total_image_tokens_max: int = 1024


@dataclass
class ChatMessage:
    role: str
    #: 旧字符串形态必须逐字节等价；parts 形态为 `list[ContentPart]`
    content: str | list[dict[str, Any]]
    #: 本条消息的图（按 parts 顺序；由 `app.py` 解析后填入）
    images: list[ImageSource] = field(default_factory=list)


@dataclass
class SteerPlan:
    """一次请求的注入计划（由 cx_steer 编译产出，后端只消费）。"""

    enabled: bool
    spec: SteeringSpec | None = None
    units: list[InjectUnit] = field(default_factory=list)
    epsilon: tuple[float, float] = (0.05, 0.05)
    omega_tilde_layer: list[list[float]] | None = None
    tau_layer: list[float] | None = None
    axis_ref: str = ""                    # 方向表 GGUF 路径（引擎 COLD 期加载）
    audit: dict[str, Any] = field(default_factory=dict)
    degraded: bool = False
    degraded_reason: str = ""

    @property
    def n_streams(self) -> int:
        if self.units:
            return len(self.units[0].write_weight)
        if self.omega_tilde_layer:
            return len(self.omega_tilde_layer[0])
        return 1


@dataclass
class GenRequest:
    model: str
    messages: list[ChatMessage]
    max_tokens: int = 256
    temperature: float = 0.7
    top_p: float = 0.95
    stop: list[str] = field(default_factory=list)
    request_id: int = 0
    steer: SteerPlan | None = None
    #: 本请求的图（按 parts 顺序；空 = 无图，走旧 `GEN` 路径，字节不变）
    images: list[ImageSource] = field(default_factory=list)
    vision: VisionOptions | None = None


@dataclass
class TokenChunk:
    index: int
    text: str
    token_id: int | None = None
    finish_reason: str | None = None
    #: 仅后端在流首/流尾传递 steer 回执；空文本元数据块不会转发给客户端
    steer_ack: dict[str, Any] = field(default_factory=dict)


@dataclass
class Timings:
    queued_ms: float = 0.0
    compile_ms: float = 0.0
    engine_first_token_ms: float = 0.0

    @property
    def ttft_ms(self) -> float:
        return round(self.queued_ms + self.compile_ms + self.engine_first_token_ms, 3)


@dataclass
class GenResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    timings: Timings
    steer_ack: dict[str, Any] = field(default_factory=dict)
    audit: dict[str, Any] = field(default_factory=dict)
    finish_reason: str = "stop"
    #: 带图请求的视觉元数据；无图请求保持 `{}`（有图却为 `{}` 属实现缺陷）
    vision: dict[str, Any] = field(default_factory=dict)


@dataclass
class EngineStatus:
    ok: bool
    state: str                    # READY / STARTING / CRASHED / STOPPED
    message: str = ""
    model: str = ""
    pid: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class EngineBackend(Protocol):
    """后端统一接口：Strata 默认，vLLM gate 后启用。"""

    name: str

    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def health(self) -> EngineStatus: ...
    async def chat(self, req: GenRequest) -> GenResult: ...
    def chat_stream(self, req: GenRequest) -> Any: ...   # AsyncIterator[TokenChunk]
    async def steer(self, plan: SteerPlan, request_id: int) -> dict[str, Any]: ...
    async def metrics(self) -> dict[str, Any]: ...


TokenCallback = Callable[[TokenChunk], Awaitable[None]]
