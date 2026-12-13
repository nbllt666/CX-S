"""`DecisionRuntime` 接口骨架（T7）+ cx_serve 侧运行时实现（T9b，stub 模式）。

口径来源（只读）：
- `core/motivation_v2.pyi::DecisionRuntime`（L165-206）：`prepare / join / bind / cancel /
  capabilities` 五个方法与各自的 Raises 段；
- `design/t9_bind_ack.md` §2.1（方案 A：`GBIND` / `BIND_OK` / `BIND_ERR` + `INFO prefill_done`
  / `INFO decode_start`）、§3.3 三条不变式 INV-B1/B2/B3、§4.2 T9b b1–b7、§5 红线 1–6；
- `contracts/runtime/engine_timing.schema.json`：t0–t6、`bind_status`、`cancel_reason`、
  `stream_started` 与两条 `allOf` 约束；
- `T2b真机事实`（事实 2）：`GENI`+`STEER` 可行，但**请求级 ack 缺失**；
- `cx_serve/affect.py::BindingStore`：14 条迁移的判定权在 T7，本模块只产出引擎侧拒绝原因
  （`bind_busy` / `bind_duplicate` / `late`），由调用方转写为 `selected→rejected`（B05）。

本模块分三层：
1. `NullDecisionRuntime`（T7）：显式"未接入引擎"的 no-op，不产生任何 ack 假象；
2. `StubDecisionRuntime`（T9b）：单活动锁 + 队列的**离线**运行时，用于打通状态机与单测，
   不驱动引擎、不下发 `GBIND`；
3. `EngineLineDecisionRuntime`（T9b 占位）：引擎行实现的接口预留，**依赖 T9a 的 vendor 原语**，
   当前四个动作方法一律 `NotImplementedError`，`capabilities()` 如实标注 `bind_ack=false`。

首 token 受控缓冲由 `FirstTokenGate` 承担（hold / released / abandoned 三态，最多一次 null 重启）。

T6c/T6d 接口扩展（本批不接 HTTP）：`decision_context()` 把
`cx_serve.affect_decision.decide()` 的输出收敛为 `prepare(context=...)` 的片段，
使 `trace_id` / `config_version` / 情绪词 / `c` 随请求全链路携带；既有五个方法签名不变。

诚实边界（`t9_bind_ack.md` §5 红线 5）：stub 模式下 `bind_status` 恒为 `not_attempted`，
`bind_ack=false`、`ac14_proven=false`，`t4_ms`/`t5_ms` 恒 None（引擎自有字段，禁止本地计时顶替）。
**不得**把 stub 运行结果写成 AC-14 通过。

未实现（T9a）：`line_protocol` 锁拆分与 `GBIND` 下发、`BIND_OK/BIND_ERR` 解析、
`INFO prefill_done` / `INFO decode_start` 解析、`t4_ms < t5_ms` 引擎证据。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, Sequence

from cx_serve.affect import DEFAULT_JOIN_BUDGET_MS, RETRY_BY_CODE, ServiceError

#: 引擎侧 bind 四态（`t9_bind_ack.md` §6 U-E 与 AC14 判据）
BIND_STATUSES: tuple[str, ...] = (
    "not_attempted",
    "applied",
    "rejected_before_first_token",
    "late",
)

#: `steerAck` 里必须**取引擎值**、不得用本地计时的字段（§5 红线 1）
ENGINE_OWNED_ACK_FIELDS: tuple[str, ...] = ("t4_ms", "t5_ms", "engine_request_id", "applied", "units")

#: 首 token 闸三态（`hold` = 未放行；`released` = 已放行；`abandoned` = 整轮作废）
GATE_STATES: tuple[str, ...] = ("hold", "released", "abandoned")

#: 请求槽状态机（stub 与引擎行实现共用；终态不可复活，防 INV-B1 泄漏）
REQUEST_STATES: tuple[str, ...] = (
    "prepared",
    "joined",
    "bound",
    "released",
    "timed_out",
    "rejected",
    "cancelled",
)

#: 终态集合：不得被唤醒、不得重放、其结果不得绑定下一轮
TERMINAL_REQUEST_STATES: frozenset[str] = frozenset(
    {"bound", "released", "timed_out", "rejected", "cancelled"}
)

#: 合法状态迁移（其余一律 `decision_binding_rejected`）
REQUEST_TRANSITIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("prepared", "joined"),
        ("prepared", "released"),
        ("prepared", "timed_out"),
        ("prepared", "cancelled"),
        ("joined", "bound"),
        ("joined", "released"),
        ("joined", "rejected"),
        ("joined", "cancelled"),
    }
)

#: `engine_timing.schema.json#/properties/cancel_reason` 的五个非 null 取值
CANCEL_REASONS: tuple[str, ...] = (
    "deadline_exceeded",
    "binding_rejected",
    "client_disconnect",
    "vision_unavailable",
    "host_shutdown",
)

#: T9a（vendor 引擎原语）未实现前，引擎行运行时缺的全部上下行行
T9A_REQUIRED_ENGINE_LINES: tuple[str, ...] = (
    'GBIND <request_id> <hash|-> <deadline_ms> <json>  # 下行，本层待实现',
    'BIND_OK {"request_id":R,"hash":"…","applied":true,"t4_ms":b,…}  # 上行 t4',
    'BIND_ERR {"request_id":R,"code":"late|bind_busy|bind_duplicate|…"}  # 上行拒绝',
    "INFO prefill_done request_id=R t2_ms=a  # t2 触发点",
    "INFO decode_start request_id=R t5_ms=e  # t5 = 首个 decode kernel",
    "GEN <max_new> request_id=<R> [keys] ids…  # P0：GEN 与 STEER/GBIND 配对",
)

#: 引擎行运行时的依赖说明（`capabilities()` 原样回显，供上层做能力协商）
T9A_DEPENDENCY_NOTE = (
    "T9a 未实现：vendor 引擎缺 GBIND/BIND_OK/BIND_ERR 与 INFO prefill_done/decode_start，"
    "故 runtime 只能跑 stub 模式，AC-14 不得视为通过"
)

#: T6c/T6d 判定结果进入 `prepare` context 的字段白名单（`decision_context` 的唯一产出键）
DECISION_CONTEXT_KEYS: tuple[str, ...] = (
    "affect_decision",
    "emotion_intensity",
    "c",
    "layer",
    "trace_id",
    "config_version",
)

#: `decision_context` 要求判定结果必带的键（其余为可选/可空）
DECISION_REQUIRED_KEYS: tuple[str, ...] = (
    "emotion_word",
    "dir_id",
    "valence",
    "arousal",
    "intensity",
    "c",
    "trace_id",
    "config_version",
)


class DecisionRuntime(Protocol):
    """决策运行时接口（`core/motivation_v2.pyi::DecisionRuntime` 的落地骨架）。"""

    def prepare(
        self,
        candidates: Sequence[Mapping[str, Any]],
        context: Mapping[str, Any],
    ) -> dict[str, Any]:
        """下发候选执行制品，产出可 join 的 request 集合。

        Raises:
            MotivationV2Error: `units_exceeded`（422）、`kappa_mismatch`（422）、
                `model_incompatible`（409）。
        """
        ...

    async def join(self, request_id: int, deadline_ms: int) -> dict[str, Any]:
        """在预算内 join 引擎结果并重算执行 hash。

        Raises:
            MotivationV2Error: `decision_deadline_exceeded`（join 取消，仅可 `safe_restart_once`）、
                `candidate_hash_mismatch`（409）。
        """
        ...

    def bind(
        self,
        request_id: int,
        candidate_execution_hash: str,
        binding: Mapping[str, Any],
    ) -> dict[str, Any]:
        """把已 join 的 request 与候选执行 hash 绑定为 committed binding。

        Raises:
            MotivationV2Error: `candidate_hash_mismatch`（409）、`a10_coverage_mismatch`（409）、
                `decision_binding_rejected`（binding 不可提交）。
        """
        ...

    def cancel(self, request_id: int, *, reason: str) -> dict[str, Any]:
        """取消一轮决策并释放引擎侧占位。

        Raises:
            MotivationV2Error: `decision_stream_started`（禁止整轮重试）、
                `motivation_persist_error`（503）。
        """
        ...

    def capabilities(self) -> dict[str, Any]:
        """返回当前引擎/模型的能力集合（是否支持 affect、visual tap、A10、bind_ack）。"""
        ...


class NullDecisionRuntime:
    """no-op 实现：不驱动引擎，只回显式"未接入"标记（T9b 替换本类）。

    `capabilities()` 恒返回 `bind_ack=false` / `ac14_proven=false`：未接入引擎时
    AC-14 不得被视为通过（`t9_bind_ack.md` §5 红线 5）。
    """

    def __init__(
        self,
        *,
        bind_ack: bool = False,
        join_budget_ms: int = DEFAULT_JOIN_BUDGET_MS,
        reason: str = "t9_not_wired",
    ) -> None:
        self.bind_ack = bool(bind_ack)
        self.join_budget_ms = int(join_budget_ms)
        self.reason = str(reason)

    def prepare(
        self,
        candidates: Sequence[Mapping[str, Any]],
        context: Mapping[str, Any],
    ) -> dict[str, Any]:
        """no-op：不分配引擎 request，只回显候选数与"未接入"。"""
        return {
            "request_ids": [],
            "candidate_count": len(list(candidates)),
            "bind_status": "not_attempted",
            "implemented": False,
            "reason": self.reason,
            "context_keys": sorted(str(key) for key in context),
        }

    async def join(self, request_id: int, deadline_ms: int) -> dict[str, Any]:
        """no-op：不等待引擎，直接回 `not_attempted`（不得据此声称 AC-14）。"""
        return {
            "request_id": int(request_id),
            "deadline_ms": int(deadline_ms),
            "bind_status": "not_attempted",
            "candidate_execution_hash": None,
            "t4_ms": None,
            "t5_ms": None,
            "implemented": False,
            "reason": self.reason,
        }

    def bind(
        self,
        request_id: int,
        candidate_execution_hash: str,
        binding: Mapping[str, Any],
    ) -> dict[str, Any]:
        """no-op：不下发 `GBIND`，不产生 `BIND_OK` 假象。"""
        return {
            "request_id": int(request_id),
            "candidate_execution_hash": str(candidate_execution_hash),
            "binding_id": str((binding or {}).get("binding_id") or ""),
            "bind_status": "not_attempted",
            "applied": False,
            "implemented": False,
            "reason": self.reason,
        }

    def cancel(self, request_id: int, *, reason: str) -> dict[str, Any]:
        """no-op：引擎侧无占位可释放，只记录取消理由。"""
        return {
            "request_id": int(request_id),
            "cancelled": False,
            "reason": str(reason),
            "implemented": False,
        }

    def capabilities(self) -> dict[str, Any]:
        """能力集合：未接入引擎时 `bind_ack` / `ac14_proven` 恒 false。"""
        return {
            "decision_runtime": True,
            "bind_ack": self.bind_ack,
            #: 未接入引擎 → AC-14 一律不得视为通过（红线 5）
            "ac14_proven": False,
            "join_budget_ms": self.join_budget_ms,
            "bind_status_values": list(BIND_STATUSES),
            "engine_owned_ack_fields": list(ENGINE_OWNED_ACK_FIELDS),
            "implemented": False,
            "reason": self.reason,
        }


class DecisionRuntimeError(ServiceError):
    """决策运行时错误（错误码只取 `core/errors.md` 的 `decision_*` 三码与既有契约码）。

    复用 `affect.ServiceError` 的版本化信封与 `retry` 六值枚举，**不新增错误码**；
    引擎侧拒绝原因（`late` / `bind_busy` / `bind_duplicate`）只进 `details.engine_code`，
    由调用方按 `affect.BindingStore` 的 B05 转写为 `selected→rejected`。
    """


def _is_int(value: Any) -> bool:
    """排除 `bool` 的整数判定（`True` 不得冒充 1）。"""
    return isinstance(value, int) and not isinstance(value, bool)


def decision_context(
    decision: Mapping[str, Any],
    *,
    knob: Mapping[str, Any] | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """把 T6c 判定结果收敛成 `prepare(context=...)` 的片段（接口扩展，不驱动引擎）。

    `cx_serve.affect_decision.decide()` 的输出经本函数归一后，由 T7 编排层放进
    `prepare` 的 `context`，从而在 `prepare` / `join` / `bind` 全链路随请求携带
    `trace_id` 与 `config_version`。本函数**只搬运**判定服务有权决定的字段：
    不分配 request id、不重算 hash、不判断 A10、不接触系数/标定字段。

    Args:
        decision: `decide()` 的返回 dict（必带 :data:`DECISION_REQUIRED_KEYS`）。
        knob: 旋钮快照（缺省取 `decision["knob"]`）。
        trace_id: 显式覆盖（缺省取 `decision["trace_id"]`）。

    Returns:
        只含 :data:`DECISION_CONTEXT_KEYS` 六个键的 context 片段。

    Raises:
        DecisionRuntimeError: `motivation_event_invalid`（422，非对象 / 缺必填键 /
            数值不可转 float）。
    """
    if not isinstance(decision, Mapping):
        raise DecisionRuntimeError(
            "motivation_event_invalid",
            f"affect_decision 必须是对象，实际 {type(decision).__name__}",
            status=422,
            details={"field": "affect_decision"},
        )
    missing = [key for key in DECISION_REQUIRED_KEYS if key not in decision]
    if missing:
        raise DecisionRuntimeError(
            "motivation_event_invalid",
            f"affect_decision 缺必填键: {missing}",
            status=422,
            details={"field": "affect_decision", "missing": missing},
        )
    knob_state = dict(knob or decision.get("knob") or {})
    try:
        summary = {
            "emotion_word": decision.get("emotion_word"),
            "dir_id": decision.get("dir_id"),
            "dir_slot": decision.get("dir_slot"),
            "valence": float(decision["valence"]),
            "arousal": float(decision["arousal"]),
            "intensity": float(decision["intensity"]),
            "confidence": float(decision.get("confidence") or 0.0),
            "category": decision.get("category"),
            "calibration_status": decision.get("calibration_status"),
            #: 未标定方向由 T7 预检拒绝（AC-10），本层只如实搬运可注入标记
            "injectable": bool(decision.get("injectable", False)),
            "unavailable": decision.get("unavailable"),
            "c": float(decision["c"]),
        }
        intensity = float(knob_state.get("emotion_intensity", 0.0))
        coefficient_value = float(decision["c"])
    except (TypeError, ValueError) as exc:
        raise DecisionRuntimeError(
            "motivation_event_invalid",
            f"affect_decision 含不可转数值字段: {exc}",
            status=422,
            details={"field": "affect_decision"},
        ) from exc
    return {
        "affect_decision": summary,
        "emotion_intensity": intensity,
        "c": coefficient_value,
        "layer": decision.get("layer"),
        "trace_id": str(trace_id or decision["trace_id"]),
        "config_version": str(decision["config_version"]),
    }


class FirstTokenGate:
    """首 token 受控缓冲（`t9_bind_ack.md` §4.2 b6 的 t6 闸，三态 + 一次 null 重启）。

    - `hold`：bind 未决，**不**向客户端放行首 token（初态）；
    - `released`：放行首 token（`bind_applied` / `identity_release` / `null_restart`）；
    - `abandoned`：整轮作废（bind 被拒/取消），此后只允许 `restart_once()` 一次。

    闸门自带 `(request_id, turn_id, generation_round)` 身份：`accepts()` 用于拒绝
    "迟到结果绑定下一轮"（`restart_once` 会推进 `generation_round`，旧结果自动失效）。
    `mark_stream_started()`（t6 已发生）之后**禁止** abandon 与重启，一律
    `decision_stream_started`（retry=`no`，禁止整轮重试）。
    """

    def __init__(
        self,
        *,
        request_id: int,
        turn_id: str,
        generation_round: int,
        max_restarts: int = 1,
    ) -> None:
        self.request_id = int(request_id)
        self.turn_id = str(turn_id)
        self.generation_round = int(generation_round)
        self.max_restarts = int(max_restarts)
        self.state = "hold"
        self.reason = "bind_pending"
        self.restarts = 0
        self.stream_started = False

    # ------------------------------------------------------------ 三态迁移
    def hold(self, *, reason: str = "bind_pending") -> dict[str, Any]:
        """回到 `hold`（仅 `prepared` 阶段的显式等待；不改变身份）。"""
        self.state = "hold"
        self.reason = str(reason)
        return self.snapshot()

    def release(self, *, reason: str) -> dict[str, Any]:
        """`hold → released`：放行首 token（首 token 是否已对外可见由 `mark_stream_started()` 记）。"""
        if self.state != "hold":
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                f"首 token 闸只能从 hold 释放，实际 {self.state}",
                status=409,
                details={"request_id": self.request_id, "reason": "illegal_gate_transition",
                         "from_state": self.state, "to_state": "released"},
            )
        self.state = "released"
        self.reason = str(reason)
        return self.snapshot()

    def abandon(self, *, reason: str) -> dict[str, Any]:
        """`hold|released → abandoned`：整轮作废；流已开始则禁止（`decision_stream_started`）。"""
        if self.stream_started:
            raise DecisionRuntimeError(
                "decision_stream_started",
                "首 token 已对外可见，禁止 abandon / 整轮重试（只能按流错误中断）",
                status=409,
                retry="no",
                details={"request_id": self.request_id, "reason": "stream_started", "abandon_reason": str(reason)},
            )
        self.state = "abandoned"
        self.reason = str(reason)
        return self.snapshot()

    def mark_stream_started(self) -> dict[str, Any]:
        """记录 t6（首 token 已对外可见）：此后不可 abandon、不可重启。"""
        if self.state == "abandoned":
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                "本轮已 abandon（未产出 token），不得声称首 token 已可见",
                status=409,
                retry="no",
                details={"request_id": self.request_id, "reason": "stream_started_after_abandon"},
            )
        self.stream_started = True
        return self.snapshot()

    def restart_once(self, *, generation_round: int | None = None) -> dict[str, Any]:
        """`abandoned → hold` 的**一次** null 重启；座次用尽或流已开始即拒绝。"""
        if self.stream_started:
            raise DecisionRuntimeError(
                "decision_stream_started",
                "首 token 已对外可见，禁止 null 重启",
                status=409,
                retry="no",
                details={"request_id": self.request_id, "reason": "stream_started"},
            )
        if self.state != "abandoned":
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                f"null 重启只允许在 abandoned 之后，实际 {self.state}",
                status=409,
                details={"request_id": self.request_id, "reason": "restart_requires_abandon",
                         "from_state": self.state},
            )
        if self.restarts >= self.max_restarts:
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                f"本轮已用尽 null 重启次数（{self.restarts}/{self.max_restarts}）",
                status=409,
                retry="no",
                details={"request_id": self.request_id, "reason": "restart_exhausted",
                         "restart_count": self.restarts},
            )
        self.restarts += 1
        if generation_round is not None:
            self.generation_round = int(generation_round)
        self.state = "hold"
        self.reason = "null_restart"
        return self.snapshot()

    # ------------------------------------------------------------ 身份校验
    def accepts(self, *, request_id: int, turn_id: str, generation_round: int) -> bool:
        """只接受同 `(request_id, turn_id, generation_round)` 三元组的结果。"""
        return (
            int(request_id) == self.request_id
            and str(turn_id) == self.turn_id
            and int(generation_round) == self.generation_round
        )

    def snapshot(self) -> dict[str, Any]:
        """闸门只读快照（审计/测试用，不含任何时刻字段）。"""
        return {
            "request_id": self.request_id,
            "turn_id": self.turn_id,
            "generation_round": self.generation_round,
            "state": self.state,
            "reason": self.reason,
            "restarts": self.restarts,
            "max_restarts": self.max_restarts,
            "stream_started": self.stream_started,
        }


@dataclass(frozen=True)
class _CandidateView:
    """prepare 期固化的候选视图（hash 只搬运，本层不重算、不认证）。"""

    candidate_id: str
    candidate_execution_hash: str
    authenticated: bool

    def to_public(self) -> dict[str, Any]:
        """线路形态（不含系数/标定字段）。"""
        return {
            "candidate_id": self.candidate_id,
            "candidate_execution_hash": self.candidate_execution_hash,
            "authenticated": self.authenticated,
        }


@dataclass
class _RequestSlot:
    """单轮请求槽：`(request_id, turn_id, generation_round)` 是唯一合法身份。"""

    request_id: int
    turn_id: str
    generation_round: int
    engine_slot: int
    deadline_ms: int
    candidates: tuple[_CandidateView, ...]
    context: dict[str, Any]
    gate: FirstTokenGate
    latency_ms: int | None = None
    state: str = "prepared"
    joined_hash: str | None = None
    joined_candidate_id: str | None = None
    binding_id: str | None = None
    #: 引擎自有字段：stub 恒 None（禁止本地计时顶替，§5 红线 1）
    t4_ms: int | None = None
    t5_ms: int | None = None
    t4_source: str = "engine_owned_unavailable"
    cancel_reason: str | None = None
    #: T9a：引擎行运行时写入（stub 恒 `not_attempted`）；`engine_ack` 是 `BIND_OK`/`BIND_ERR` 原文
    bind_status: str = "not_attempted"
    engine_ack: dict[str, Any] = field(default_factory=dict)

    def identity(self) -> dict[str, Any]:
        """身份三元组（迟到校验用）。"""
        return {
            "request_id": self.request_id,
            "turn_id": self.turn_id,
            "generation_round": self.generation_round,
        }


class StubDecisionRuntime:
    """`StubDecisionRuntime`（T9b）：单活动锁 + 队列的**离线**运行时。

    职责与边界：
    - `prepare` 固化候选与 `deadline_ms`，按单活动锁激活或排队（单流引擎无 per-request 副本，
      `t9_bind_ack.md` G3，故"单活动"必须显式化并可观测）；
    - `join` 在预算内返回已认证候选；超时 → **identity release**（`bind_status=not_attempted`，
      错误码 `decision_deadline_exceeded`，retry `safe_restart_once`）；
    - `bind` 校验 hash 与绑定上下文并记录 t4 槽位；**stub 不伪造 t4**（`t4_ms` 恒 None，
      `t4_source=engine_owned_unavailable`）；被拒 → abandon + **一次** null 重启；
    - `cancel` 标记失效并释放单活动锁；流已开始（t6）则 `decision_stream_started` 且不得重试；
    - `capabilities()` 恒 `bind_ack=false` / `ac14_proven=false`（红线 5：stub 结果不得写成 AC-14 通过）。

    线程模型：单进程内 `RLock` 保护槽表与活动锁；`join` 不阻塞等待（延迟由 `context.latency_ms`
    注入，便于确定性单测），真实等待留给 `EngineLineDecisionRuntime`（T9a）。
    """

    def __init__(
        self,
        *,
        join_budget_ms: int = DEFAULT_JOIN_BUDGET_MS,
        max_restarts_per_turn: int = 1,
    ) -> None:
        self.join_budget_ms = int(join_budget_ms)
        self.max_restarts_per_turn = int(max_restarts_per_turn)
        self._lock = threading.RLock()
        self._slots: dict[int, _RequestSlot] = {}
        self._queue: list[int] = []
        self._active: int | None = None
        self._next_request_id = 0
        self._turn_round: dict[str, int] = {}
        self._restarts: dict[str, int] = {}
        self._audit: list[dict[str, Any]] = []

    # ------------------------------------------------------------ 只读
    @property
    def active_request_id(self) -> int | None:
        """当前持单活动锁的 request id（None = 空闲）。"""
        with self._lock:
            return self._active

    @property
    def queue(self) -> tuple[int, ...]:
        """排队中的 request id（升序即入队顺序）。"""
        with self._lock:
            return tuple(self._queue)

    def first_token_gate(self, request_id: int) -> FirstTokenGate:
        """取某轮的 t6 闸（t6 发生时由调用方 `mark_stream_started()`）。"""
        with self._lock:
            slot = self._slots.get(int(request_id))
            if slot is None:
                raise DecisionRuntimeError(
                    "decision_binding_rejected",
                    f"request_id={request_id} 不存在",
                    status=409,
                    details={"request_id": int(request_id), "reason": "request_not_found"},
                )
            return slot.gate

    def snapshot(self) -> dict[str, Any]:
        """运行时只读快照（审计/测试用；不含本地计时）。"""
        with self._lock:
            return {
                "active_request_id": self._active,
                "queue": list(self._queue),
                "requests": [
                    {
                        **slot.identity(),
                        "state": slot.state,
                        "deadline_ms": slot.deadline_ms,
                        "candidate_count": len(slot.candidates),
                        "binding_id": slot.binding_id,
                        "cancel_reason": slot.cancel_reason,
                        "gate": slot.gate.snapshot(),
                    }
                    for slot in sorted(self._slots.values(), key=lambda item: item.request_id)
                ],
                "audit": [dict(row) for row in self._audit],
            }

    # ------------------------------------------------------------ prepare
    def prepare(
        self,
        candidates: Sequence[Mapping[str, Any]],
        context: Mapping[str, Any],
    ) -> dict[str, Any]:
        """固化候选与 `deadline_ms`，激活或排队；返回可 join 的 request 集合。

        Raises:
            DecisionRuntimeError: `motivation_event_invalid`（422，候选缺 `candidate_execution_hash`、
                `context.turn_id` 缺失、`generation_round` 回退等）。
        """
        with self._lock:
            meta = self._context_meta(context)
            views = self._candidate_views(candidates)
            slot = self._new_slot(meta, views)
            return self._prepare_result(slot)

    def _prepare_result(self, slot: _RequestSlot) -> dict[str, Any]:
        return {
            "request_ids": [slot.request_id],
            "request_id": slot.request_id,
            "candidate_count": len(slot.candidates),
            "candidates": [view.to_public() for view in slot.candidates],
            "deadline_ms": slot.deadline_ms,
            "turn_id": slot.turn_id,
            "generation_round": slot.generation_round,
            "engine_slot": slot.engine_slot,
            "active": slot.request_id == self._active,
            "queued": slot.request_id in self._queue,
            "queue_position": (
                self._queue.index(slot.request_id) + 1 if slot.request_id in self._queue else None
            ),
            "bind_status": "not_attempted",
            "bind_ack": False,
            "ac14_proven": False,
            "runtime": "stub",
            "gate": slot.gate.snapshot(),
        }

    def _new_slot(self, meta: Mapping[str, Any], views: tuple[_CandidateView, ...]) -> _RequestSlot:
        request_id = self._allocate()
        gate = FirstTokenGate(
            request_id=request_id,
            turn_id=meta["turn_id"],
            generation_round=meta["generation_round"],
            max_restarts=self.max_restarts_per_turn,
        )
        slot = _RequestSlot(
            request_id=request_id,
            turn_id=meta["turn_id"],
            generation_round=meta["generation_round"],
            engine_slot=meta["engine_slot"],
            deadline_ms=meta["deadline_ms"],
            candidates=views,
            context=dict(meta["context"]),
            gate=gate,
            latency_ms=meta["latency_ms"],
        )
        self._slots[request_id] = slot
        if self._active is None:
            self._active = request_id
        else:
            self._queue.append(request_id)
        self._record(slot, "prepare", active=slot.request_id == self._active)
        return slot

    def _allocate(self) -> int:
        self._next_request_id += 1
        return self._next_request_id

    def _context_meta(self, context: Mapping[str, Any]) -> dict[str, Any]:
        """校验并规范化 `context`（`turn_id` / `generation_round` / `engine_slot` / 预算 / 延迟）。"""
        if not isinstance(context, Mapping):
            raise DecisionRuntimeError(
                "motivation_event_invalid", "context 必须是对象", status=422, details={"field": "context"}
            )
        turn_id = context.get("turn_id")
        if not isinstance(turn_id, str) or not turn_id:
            raise DecisionRuntimeError(
                "motivation_event_invalid",
                f"context.turn_id 必须是非空字符串，实际 {turn_id!r}",
                status=422,
                details={"field": "turn_id"},
            )
        generation_round = context.get("generation_round", 1)
        if not _is_int(generation_round) or int(generation_round) < 1:
            raise DecisionRuntimeError(
                "motivation_event_invalid",
                f"context.generation_round 必须是 ≥1 的整数，实际 {generation_round!r}",
                status=422,
                details={"field": "generation_round"},
            )
        engine_slot = context.get("engine_slot", 0)
        if not _is_int(engine_slot) or int(engine_slot) < 0:
            raise DecisionRuntimeError(
                "motivation_event_invalid",
                f"context.engine_slot 必须是非负整数，实际 {engine_slot!r}",
                status=422,
                details={"field": "engine_slot"},
            )
        deadline_ms = context.get("deadline_ms", self.join_budget_ms)
        if not _is_int(deadline_ms) or int(deadline_ms) <= 0:
            raise DecisionRuntimeError(
                "motivation_event_invalid",
                f"context.deadline_ms 必须是正整数，实际 {deadline_ms!r}",
                status=422,
                details={"field": "deadline_ms"},
            )
        latency_ms = context.get("latency_ms")
        if latency_ms is not None and (not _is_int(latency_ms) or int(latency_ms) < 0):
            raise DecisionRuntimeError(
                "motivation_event_invalid",
                f"context.latency_ms 必须是非负整数，实际 {latency_ms!r}",
                status=422,
                details={"field": "latency_ms"},
            )
        current = self._turn_round.get(turn_id)
        if current is not None and int(generation_round) < current:
            raise DecisionRuntimeError(
                "motivation_event_invalid",
                f"turn={turn_id} 的 generation_round={generation_round} 落后于当前 {current}"
                "（迟到请求不得入队）",
                status=422,
                details={"field": "generation_round", "current_generation_round": current},
            )
        self._turn_round[turn_id] = max(current or 0, int(generation_round))
        return {
            "turn_id": str(turn_id),
            "generation_round": int(generation_round),
            "engine_slot": int(engine_slot),
            "deadline_ms": int(deadline_ms),
            "latency_ms": None if latency_ms is None else int(latency_ms),
            "context": dict(context),
        }

    @staticmethod
    def _candidate_views(candidates: Sequence[Mapping[str, Any]]) -> tuple[_CandidateView, ...]:
        """只搬运候选 hash 与认证标记，**不**重算 hash、**不**判断 A10 覆盖。"""
        views: list[_CandidateView] = []
        for index, item in enumerate(list(candidates)):
            if not isinstance(item, Mapping):
                raise DecisionRuntimeError(
                    "motivation_event_invalid",
                    f"candidates[{index}] 必须是对象",
                    status=422,
                    details={"field": f"candidates[{index}]"},
                )
            digest = item.get("candidate_execution_hash")
            if not isinstance(digest, str) or not digest:
                raise DecisionRuntimeError(
                    "motivation_event_invalid",
                    f"candidates[{index}] 缺 candidate_execution_hash（本层只搬运，不重算）",
                    status=422,
                    details={"field": f"candidates[{index}].candidate_execution_hash"},
                )
            views.append(
                _CandidateView(
                    candidate_id=str(item.get("candidate_id") or f"cand-{index}"),
                    candidate_execution_hash=digest,
                    authenticated=bool(item.get("authenticated", item.get("a10_status") == "passed")),
                )
            )
        return tuple(views)

    # ------------------------------------------------------------ join
    async def join(self, request_id: int, deadline_ms: int) -> dict[str, Any]:
        """在预算内 join 已认证候选；超时 → identity release（不假定任何绑定生效）。

        Raises:
            DecisionRuntimeError: `decision_binding_rejected`（未持单活动锁/已 join/已终态/
                `generation_round` 已推进）、`decision_deadline_exceeded`（迟到 join 已超时轮次）。
        """
        with self._lock:
            slot = self._require_active(request_id, action="join")
            if slot.state != "prepared":
                raise DecisionRuntimeError(
                    "decision_binding_rejected",
                    f"join 只接受 prepared 状态，request_id={request_id} 实际 {slot.state}",
                    status=409,
                    details={"request_id": slot.request_id, "reason": "join_requires_prepared",
                             "state": slot.state},
                )
            budget = self._validate_budget(deadline_ms)
            latency = 0 if slot.latency_ms is None else int(slot.latency_ms)
            if latency > budget:
                self._transition(slot, "timed_out")
                gate = self._release_if_holding(slot, reason="identity_release")
                promoted = self._release_active()
                self._record(slot, "join_timeout", promoted=promoted)
                return {
                    **slot.identity(),
                    "deadline_ms": budget,
                    "latency_ms": latency,
                    "joined": False,
                    "timed_out": True,
                    "identity_release": True,
                    "bind_status": "not_attempted",
                    "candidate_execution_hash": None,
                    "candidate_id": None,
                    "engine_request_id": None,
                    "t4_ms": None,
                    "t5_ms": None,
                    "degraded": True,
                    "error_code": "decision_deadline_exceeded",
                    "retry": RETRY_BY_CODE["decision_deadline_exceeded"],
                    "promoted_request_id": promoted,
                    "gate": gate,
                    "bind_ack": False,
                    "ac14_proven": False,
                    "runtime": "stub",
                }
            authenticated = [view for view in slot.candidates if view.authenticated]
            if not authenticated:
                self._transition(slot, "released")
                gate = self._release_if_holding(slot, reason="identity_release")
                promoted = self._release_active()
                self._record(slot, "join_identity", promoted=promoted)
                return {
                    **slot.identity(),
                    "deadline_ms": budget,
                    "latency_ms": latency,
                    "joined": False,
                    "timed_out": False,
                    "identity_release": True,
                    "bind_status": "not_attempted",
                    "candidate_execution_hash": None,
                    "candidate_id": None,
                    "engine_request_id": None,
                    "t4_ms": None,
                    "t5_ms": None,
                    "degraded": True,
                    "degraded_reason": "no_authenticated_candidate",
                    "error_code": None,
                    "promoted_request_id": promoted,
                    "gate": gate,
                    "bind_ack": False,
                    "ac14_proven": False,
                    "runtime": "stub",
                }
            selected = authenticated[0]
            self._transition(slot, "joined")
            slot.joined_hash = selected.candidate_execution_hash
            slot.joined_candidate_id = selected.candidate_id
            self._record(slot, "join_ok", candidate_id=selected.candidate_id)
            return {
                **slot.identity(),
                "deadline_ms": budget,
                "latency_ms": latency,
                "joined": True,
                "timed_out": False,
                "identity_release": False,
                "bind_status": "not_attempted",
                "candidate_execution_hash": selected.candidate_execution_hash,
                "candidate_id": selected.candidate_id,
                "authenticated_candidate_ids": [view.candidate_id for view in authenticated],
                "engine_request_id": None,
                "t4_ms": None,
                "t5_ms": None,
                "degraded": False,
                "error_code": None,
                "gate": slot.gate.snapshot(),
                "bind_ack": False,
                "ac14_proven": False,
                "runtime": "stub",
            }

    # ------------------------------------------------------------ bind
    def bind(
        self,
        request_id: int,
        candidate_execution_hash: str,
        binding: Mapping[str, Any],
    ) -> dict[str, Any]:
        """把已 join 的候选 hash 与 binding 绑定；被拒 → abandon + 一次 null 重启。

        `t4_ms` 属于引擎自有字段（§5 红线 1），stub 只记录"槽位已就绪但引擎值不可得"。

        Raises:
            DecisionRuntimeError: `candidate_hash_mismatch`（409，hash 与已 join 候选不一致）、
                `decision_binding_rejected`（上下文不符 / 引擎拒绝 / 非法迁移）、
                `decision_stream_started`（首 token 已可见）。
        """
        with self._lock:
            slot = self._require_active(request_id, action="bind")
            if slot.gate.stream_started:
                raise DecisionRuntimeError(
                    "decision_stream_started",
                    "首 token 已对外可见，bind 结果不得再改变本轮（只能按流错误中断）",
                    status=409,
                    retry="no",
                    details={"request_id": slot.request_id, "reason": "stream_started"},
                )
            if slot.state != "joined":
                raise DecisionRuntimeError(
                    "decision_binding_rejected",
                    f"bind 只接受 joined 状态，request_id={request_id} 实际 {slot.state}",
                    status=409,
                    details={"request_id": slot.request_id, "reason": "bind_requires_joined",
                             "state": slot.state},
                )
            digest = str(candidate_execution_hash or "")
            if digest != (slot.joined_hash or ""):
                self._transition(slot, "rejected")
                gate = slot.gate.abandon(reason="candidate_hash_mismatch")
                promoted = self._release_active()
                self._record(slot, "bind_hash_mismatch", promoted=promoted)
                raise DecisionRuntimeError(
                    "candidate_hash_mismatch",
                    "bind 的 candidate_execution_hash 与已 join 候选不一致（不得改写 units 后重绑）",
                    status=409,
                    details={
                        **slot.identity(),
                        "expected": slot.joined_hash,
                        "actual": digest,
                        "restart_allowed": False,
                        "gate": gate,
                    },
                )
            payload = dict(binding or {})
            expected = {
                "turn_id": slot.turn_id,
                "generation_round": slot.generation_round,
                "steer_request_id": slot.request_id,
                "request_id": slot.request_id,
            }
            mismatch = sorted(
                name for name, value in expected.items() if name in payload and payload[name] != value
            )
            if mismatch:
                self._transition(slot, "rejected")
                gate = slot.gate.abandon(reason="binding_context_mismatch")
                promoted = self._release_active()
                self._record(slot, "bind_context_mismatch", fields=mismatch, promoted=promoted)
                raise DecisionRuntimeError(
                    "decision_binding_rejected",
                    f"binding 上下文与请求不一致: {mismatch}",
                    status=409,
                    details={
                        **slot.identity(),
                        "reason": "context_mismatch",
                        "fields": mismatch,
                        "restart_allowed": False,
                        "gate": gate,
                    },
                )
            engine_reject = str(payload.get("engine_reject_code") or "")
            if engine_reject:
                self._transition(slot, "rejected")
                gate = slot.gate.abandon(reason=f"bind_err:{engine_reject}")
                restart = self._consume_restart(slot)
                promoted = self._release_active()
                null_slot = self._start_null_restart(slot) if restart["restart_allowed"] else None
                self._record(slot, "bind_rejected", engine_code=engine_reject, promoted=promoted)
                raise DecisionRuntimeError(
                    "decision_binding_rejected",
                    f"引擎拒绝 binding（模拟 BIND_ERR code={engine_reject}）；不得假定恒等，须整轮放弃",
                    status=409,
                    retry=("safe_restart_once" if restart["restart_allowed"] else "no"),
                    details={
                        **slot.identity(),
                        "reason": "engine_rejected",
                        "engine_code": engine_reject,
                        "restart_allowed": restart["restart_allowed"],
                        "restart_count": restart["restart_count"],
                        "restart_generation_round": restart["restart_generation_round"],
                        "restart_request_id": None if null_slot is None else null_slot.request_id,
                        "gate": gate,
                        "promoted_request_id": promoted,
                    },
                )
            self._transition(slot, "bound")
            slot.binding_id = str(payload.get("binding_id") or "")
            slot.t4_ms = None
            slot.t5_ms = None
            gate = slot.gate.release(reason="bind_applied")
            promoted = self._release_active()
            self._record(slot, "bind_ok", binding_id=slot.binding_id, promoted=promoted)
            return {
                **slot.identity(),
                "binding_id": slot.binding_id,
                "bound": True,
                "accepted": True,
                "bind_status": "not_attempted",
                "applied": False,
                "units": None,
                "engine_request_id": None,
                "t4_ms": None,
                "t5_ms": None,
                "t4_source": slot.t4_source,
                "candidate_execution_hash": slot.joined_hash,
                "gate": gate,
                "promoted_request_id": promoted,
                "bind_ack": False,
                "ac14_proven": False,
                "runtime": "stub",
            }

    def _consume_restart(self, slot: _RequestSlot) -> dict[str, Any]:
        """计一次 null 重启名额（按 turn 计；用尽即 `restart_allowed=false`）。"""
        used = self._restarts.get(slot.turn_id, 0)
        allowed = used < self.max_restarts_per_turn
        if allowed:
            self._restarts[slot.turn_id] = used + 1
        return {
            "restart_allowed": allowed,
            "restart_count": self._restarts.get(slot.turn_id, 0),
            "restart_generation_round": slot.generation_round + 1,
        }

    def _start_null_restart(self, slot: _RequestSlot) -> _RequestSlot | None:
        """按同一 turn 的 `generation_round+1` 开一轮空候选请求（无 binding，直接放行首 token）。"""
        meta = {
            "turn_id": slot.turn_id,
            "generation_round": slot.generation_round + 1,
            "engine_slot": slot.engine_slot,
            "deadline_ms": slot.deadline_ms,
            "latency_ms": 0,
            "context": dict(slot.context),
        }
        if meta["generation_round"] < self._turn_round.get(slot.turn_id, 1):
            return None
        self._turn_round[slot.turn_id] = meta["generation_round"]
        null_slot = self._new_slot(meta, ())
        null_slot.gate.release(reason="null_restart")
        return null_slot

    # ------------------------------------------------------------ cancel
    def cancel(self, request_id: int, *, reason: str) -> dict[str, Any]:
        """取消一轮并释放单活动锁；流已开始（t6）则拒绝（`decision_stream_started`，retry=no）。

        Raises:
            DecisionRuntimeError: `motivation_event_invalid`（422，`reason` 不在
                `engine_timing.schema.json#cancel_reason` 枚举内）、`decision_binding_rejected`
                （已终态 / 不存在）、`decision_stream_started`（首 token 已可见）。
        """
        with self._lock:
            slot = self._require(request_id, action="cancel")
            if not isinstance(reason, str) or reason not in CANCEL_REASONS:
                raise DecisionRuntimeError(
                    "motivation_event_invalid",
                    f"cancel_reason 必须是 {list(CANCEL_REASONS)} 之一，实际 {reason!r}",
                    status=422,
                    details={"field": "cancel_reason"},
                )
            if slot.state in TERMINAL_REQUEST_STATES:
                raise DecisionRuntimeError(
                    "decision_binding_rejected",
                    f"request_id={request_id} 已终态 {slot.state}，不可重复取消",
                    status=409,
                    details={"request_id": slot.request_id, "reason": "already_terminal",
                             "state": slot.state},
                )
            if slot.gate.stream_started:
                raise DecisionRuntimeError(
                    "decision_stream_started",
                    "首 token 已对外可见，禁止整轮重试；只能按既有中断处理",
                    status=409,
                    retry="no",
                    details={"request_id": slot.request_id, "reason": "stream_started"},
                )
            queued = slot.request_id in self._queue
            if queued:
                self._queue.remove(slot.request_id)
            self._transition(slot, "cancelled")
            slot.cancel_reason = reason
            gate = slot.gate.abandon(reason=f"cancel:{reason}")
            promoted = None if queued else self._release_active()
            self._record(slot, "cancel", reason=reason, promoted=promoted)
            return {
                **slot.identity(),
                "cancelled": True,
                "cancel_reason": reason,
                "bind_status": "not_attempted",
                "residual_confirmed_identity": True,
                "promoted_request_id": promoted,
                "gate": gate,
                "bind_ack": False,
                "ac14_proven": False,
                "runtime": "stub",
            }

    # ------------------------------------------------------------ capabilities
    def capabilities(self) -> dict[str, Any]:
        """能力集合：stub 模式恒 `bind_ack=false` / `ac14_proven=false`（红线 5）。"""
        return {
            "decision_runtime": True,
            "runtime": "stub",
            "bind_ack": False,
            #: stub 不接触引擎行 → AC-14 一律不得视为通过（红线 5）
            "ac14_proven": False,
            "ac14_status": "not_proven_requires_t9a",
            "join_budget_ms": self.join_budget_ms,
            "max_restarts_per_turn": self.max_restarts_per_turn,
            "bind_status_values": list(BIND_STATUSES),
            "engine_owned_ack_fields": list(ENGINE_OWNED_ACK_FIELDS),
            "gate_states": list(GATE_STATES),
            "request_states": list(REQUEST_STATES),
            "cancel_reasons": list(CANCEL_REASONS),
            "t9a_required_engine_lines": list(T9A_REQUIRED_ENGINE_LINES),
            "t9a_dependency": T9A_DEPENDENCY_NOTE,
            "engine_line_implemented": False,
            "affect_decision_context_keys": list(DECISION_CONTEXT_KEYS),
        }

    # ------------------------------------------------------------ 内部
    def _require(self, request_id: int, *, action: str) -> _RequestSlot:
        """取槽位；不存在/已终态/往返轮次已推进一律拒绝（迟到结果不得落账）。"""
        slot = self._slots.get(int(request_id))
        if slot is None:
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                f"{action}: request_id={request_id} 不存在（只接受本进程 prepare 分配的 id）",
                status=409,
                details={"request_id": int(request_id), "reason": "request_not_found"},
            )
        if slot.state in TERMINAL_REQUEST_STATES:
            code = (
                "decision_deadline_exceeded"
                if slot.state == "timed_out"
                else "decision_binding_rejected"
            )
            raise DecisionRuntimeError(
                code,
                f"{action}: request_id={request_id} 已终态 {slot.state}，迟到结果不得绑定下一轮",
                status=409,
                retry=RETRY_BY_CODE[code],
                details={"request_id": slot.request_id, "reason": "late_result", "state": slot.state,
                         **slot.identity()},
            )
        return slot

    def _require_active(self, request_id: int, *, action: str) -> _RequestSlot:
        """在 `_require` 之上再校验单活动锁与 `generation_round` 未推进。"""
        slot = self._require(request_id, action=action)
        if self._active != slot.request_id:
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                f"{action}: request_id={request_id} 未持单活动锁（排队中不得 join/bind）",
                status=409,
                details={"request_id": slot.request_id, "reason": "request_not_active",
                         "active_request_id": self._active},
            )
        current = self._turn_round.get(slot.turn_id, slot.generation_round)
        if slot.generation_round != current:
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                f"{action}: turn={slot.turn_id} 已推进到 generation_round={current}，"
                f"round={slot.generation_round} 的结果不得绑定",
                status=409,
                details={
                    **slot.identity(),
                    "reason": "generation_round_stale",
                    "current_generation_round": current,
                },
            )
        return slot

    @staticmethod
    def _release_if_holding(slot: _RequestSlot, *, reason: str) -> dict[str, Any]:
        """仅在 `hold` 态放行首 token（null 重启槽已放行时不重复迁移）。"""
        if slot.gate.state != "hold":
            return slot.gate.snapshot()
        return slot.gate.release(reason=reason)

    @staticmethod
    def _validate_budget(deadline_ms: int) -> int:
        if not _is_int(deadline_ms) or int(deadline_ms) <= 0:
            raise DecisionRuntimeError(
                "motivation_event_invalid",
                f"deadline_ms 必须是正整数，实际 {deadline_ms!r}",
                status=422,
                details={"field": "deadline_ms"},
            )
        return int(deadline_ms)

    def _transition(self, slot: _RequestSlot, to_state: str) -> None:
        """强制状态机（终态不可复活；非法迁移一律 `decision_binding_rejected`）。"""
        if (slot.state, to_state) not in REQUEST_TRANSITIONS:
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                f"非法 request 状态迁移 {slot.state}→{to_state}",
                status=409,
                details={**slot.identity(), "reason": "illegal_transition",
                         "from_state": slot.state, "to_state": to_state},
            )
        slot.state = to_state

    def _release_active(self) -> int | None:
        """释放单活动锁并把队首晋升为活动；返回晋升的 request id。"""
        self._active = None
        if not self._queue:
            return None
        promoted = self._queue.pop(0)
        self._active = promoted
        return promoted

    def _record(self, slot: _RequestSlot, event: str, **extra: Any) -> None:
        """追加审计行（只增不改；不含本地计时字段）。"""
        self._audit.append({"event": event, **slot.identity(), **extra})


class EngineLineDecisionRuntime:
    """引擎行实现（T9a）：`GBIND` 下发 + `BIND_OK/BIND_ERR` 与 `INFO prefill_done/decode_start` 解析。

    与 `StubDecisionRuntime` 的对外契约一致（五个方法、同样的 `bind_status` 取值），差别只在数据来源：
    `t2` / `t4` / `t5` 全部来自引擎行（`INFO prefill_done` / `BIND_OK` / `INFO decode_start`），
    本类只搬运，**不做本地计时**（`t9_bind_ack.md` §5 红线 1）。

    注入方式：构造时给一个引擎行协议对象（`cx_serve.engine.line_protocol.EngineLineProtocol`），
    它必须提供 `bind_blocking(body, rid, hash, deadline_ms, timeout_s)`、`wait_prefill_done(rid, timeout_s)`
    与 `timing(rid)` 三个方法；没有注入时本类保持 T9a 之前的占位语义（四个动作方法 `NotImplementedError`、
    `bind_ack=false`），**不得**用 stub 结果冒名 AC-14 通过。
    """

    def __init__(
        self,
        *,
        protocol: Any | None = None,
        join_budget_ms: int = DEFAULT_JOIN_BUDGET_MS,
        bind_timeout_ms: int | None = None,
    ) -> None:
        self.join_budget_ms = int(join_budget_ms)
        self.bind_timeout_ms = int(bind_timeout_ms if bind_timeout_ms is not None else max(1000, join_budget_ms))
        self.protocol = protocol
        self._lock = threading.RLock()
        self._slots: dict[int, _RequestSlot] = {}
        self._next_request_id = 1
        #: 引擎自有时间戳（t2/t4/t5）与绑定结论：按 request_id 归档，只存引擎行给出的值
        self.engine_timing: dict[int, dict[str, Any]] = {}
        self._audit: list[dict[str, Any]] = []

    # ---- 内部 -----------------------------------------------------------
    def _require_protocol(self, action: str) -> Any:
        if self.protocol is None:
            raise NotImplementedError(self._missing(action))
        return self.protocol

    def _slot(self, request_id: int) -> _RequestSlot:
        with self._lock:
            slot = self._slots.get(int(request_id))
        if slot is None:
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                f"未知的 request {request_id}（未经 prepare）",
                status=409,
                details={"request_id": int(request_id), "reason": "unknown_request"},
            )
        return slot

    def _record(self, slot: _RequestSlot, event: str, **extra: Any) -> None:
        """追加审计行（只增不改；不含任何本地计时字段）。"""
        self._audit.append({"event": event, **slot.identity(), **extra})

    @staticmethod
    def _abandon_quietly(slot: _RequestSlot, reason: str) -> None:
        """`late` / 超时这类"引擎未应用"的路径：能 abandon 就 abandon，流已开始则只记录。"""
        try:
            slot.gate.abandon(reason=reason)
        except DecisionRuntimeError as exc:
            slot.context["gate_abandon_error"] = str(exc)

    # ---- DecisionRuntime 五方法 -----------------------------------------
    def prepare(
        self,
        candidates: Sequence[Mapping[str, Any]],
        context: Mapping[str, Any],
    ) -> dict[str, Any]:
        """固化候选与 request_id；`GEN request_id=` 用同一个值与引擎配对（P0）。"""
        self._require_protocol("prepare")
        items = [dict(c) for c in candidates]
        ctx = dict(context)
        with self._lock:
            rid = int(ctx.get("request_id") or 0)
            if rid <= 0:
                rid = self._next_request_id
            self._next_request_id = max(self._next_request_id + 1, rid + 1)
            views = tuple(
                _CandidateView(
                    candidate_id=str(item.get("candidate_id") or f"cand{i}"),
                    candidate_execution_hash=str(item.get("candidate_execution_hash") or ""),
                    authenticated=bool(item.get("authenticated", False)),
                )
                for i, item in enumerate(items)
            )
            turn_id = str(ctx.get("turn_id") or f"turn-{rid}")
            gate = FirstTokenGate(
                request_id=rid,
                turn_id=turn_id,
                generation_round=int(ctx.get("generation_round") or 0),
            )
            slot = _RequestSlot(
                request_id=rid,
                turn_id=turn_id,
                generation_round=gate.generation_round,
                engine_slot=int(ctx.get("engine_slot") or 0),
                deadline_ms=int(ctx.get("deadline_ms") or self.join_budget_ms),
                candidates=views,
                context=ctx,
                gate=gate,
            )
            self._slots[rid] = slot
            self._record(slot, "prepare", candidates=len(views))
            return {
                "request_ids": [rid],
                "candidate_count": len(views),
                "bind_status": "not_attempted",
                "engine_request_id": rid,
                "join_deadline_ms": slot.deadline_ms,
                "gate": slot.gate.snapshot(),
                "implemented": True,
                "runtime": "engine_lines",
            }

    async def join(self, request_id: int, deadline_ms: int) -> dict[str, Any]:
        """等引擎的 `INFO prefill_done`（t2）；超时 = identity release（`bind_status=not_attempted`）。"""
        self._require_protocol("join")
        slot = self._slot(request_id)
        budget = int(deadline_ms or slot.deadline_ms or self.join_budget_ms)
        budget = max(1, min(budget, self.join_budget_ms))
        wait = getattr(self.protocol, "wait_prefill_done", None)
        timing = await wait(slot.request_id, budget / 1000.0) if callable(wait) else None
        with self._lock:
            if slot.state != "prepared":
                raise DecisionRuntimeError(
                    "decision_binding_rejected",
                    f"join 只能作用于 prepared 状态（当前 {slot.state}）",
                    status=409,
                    details={"request_id": slot.request_id, "reason": "illegal_join_state", "state": slot.state},
                )
            if not timing or "t2_ms" not in timing:
                slot.state = "timed_out"
                slot.cancel_reason = "deadline_exceeded"
                self._record(slot, "join_timeout", bind_status="not_attempted")
                self._abandon_quietly(slot, "deadline_exceeded")
                raise DecisionRuntimeError(
                    "decision_deadline_exceeded",
                    "join 超时：引擎未给出 INFO prefill_done（t2）——按 identity release 处理，不得视为已绑定",
                    status=504,
                    retry="safe_restart_once",
                    details={
                        "request_id": slot.request_id,
                        "bind_status": "not_attempted",
                        "t2_source": "engine_owned_unavailable",
                    },
                )
            slot.state = "joined"
            if slot.candidates:
                slot.joined_hash = slot.candidates[0].candidate_execution_hash
                slot.joined_candidate_id = slot.candidates[0].candidate_id
            rec = self.engine_timing.setdefault(slot.request_id, {"request_id": slot.request_id})
            rec["t2_ms"] = timing.get("t2_ms")
            rec["t2_source"] = timing.get("t2_source", "engine_info_prefill_done")
            self._record(slot, "join", t2_ms=timing.get("t2_ms"))
            return {
                "request_id": slot.request_id,
                "t2_ms": timing.get("t2_ms"),
                "engine_request_id": slot.request_id,
                "bind_status": "not_attempted",
                "candidate_execution_hash": slot.joined_hash,
                "candidate_id": slot.joined_candidate_id,
                "gate": slot.gate.snapshot(),
                "implemented": True,
                "runtime": "engine_lines",
            }

    def bind(
        self,
        request_id: int,
        candidate_execution_hash: str,
        binding: Mapping[str, Any],
    ) -> dict[str, Any]:
        """下发 `GBIND`（同步签名 → 协议侧 `bind_blocking` 投递到引擎事件循环）并映射 ack。

        - `BIND_OK{applied:true}` → `bind_status=applied`，首 token 闸 `hold→released`；
        - `BIND_OK{state:identity_release}` → `bind_status=not_attempted`（不得记成 applied）；
        - `BIND_ERR{late|bind_busy|deadline_exceeded}` → 引擎未应用：本轮按 identity 继续；
        - `BIND_ERR{bind_rejected|bind_partial}` → **abort**：abandon 首 token 闸并抛
          `decision_binding_rejected`（`on_fail` 由引擎决定，不给客户端选择）。
        """
        self._require_protocol("bind")
        slot = self._slot(request_id)
        payload = dict(binding or {})
        body = payload.get("steer")
        if not isinstance(body, Mapping):
            body = payload.get("body")
        with self._lock:
            if slot.state != "joined":
                raise DecisionRuntimeError(
                    "decision_binding_rejected",
                    f"bind 只能在 joined 之后（当前 {slot.state}）",
                    status=409,
                    details={"request_id": slot.request_id, "reason": "illegal_bind_state", "state": slot.state},
                )
            known = {view.candidate_execution_hash for view in slot.candidates}
            if candidate_execution_hash not in known:
                raise DecisionRuntimeError(
                    "candidate_hash_mismatch",
                    "candidate_execution_hash 不在 prepare 固化的候选集合里",
                    status=409,
                    details={"request_id": slot.request_id, "reason": "hash_not_prepared"},
                )
            if not isinstance(body, Mapping):
                raise DecisionRuntimeError(
                    "decision_binding_rejected",
                    "binding 缺 steer body（GBIND 的 json 与 STEER body 逐字段相同）",
                    status=422,
                    details={"request_id": slot.request_id, "reason": "missing_steer_body"},
                )
            identity = bool(payload.get("identity_release", False))
            deadline = int(payload.get("deadline_ms", slot.deadline_ms) or 0)
            hash_field = "-" if identity else str(candidate_execution_hash)
            call = getattr(self.protocol, "bind_blocking", None)
            if not callable(call):
                raise NotImplementedError(self._missing("bind"))
        try:
            ack = call(dict(body), slot.request_id, hash_field, deadline, max(0.05, self.bind_timeout_ms / 1000.0))
        except Exception as exc:  # noqa: BLE001 - EngineBindRejected / EngineDied / EngineTimeout
            code = str(getattr(exc, "code", "bind_rejected") or "bind_rejected")
            engine_payload = dict(getattr(exc, "payload", {}) or {})
            return self._on_bind_error(slot, code, engine_payload, str(exc))
        with self._lock:
            rec = self.engine_timing.setdefault(slot.request_id, {"request_id": slot.request_id})
            for key in ("t2_ms", "t4_ms", "wait_ms", "units", "loaded_dirs", "state", "applied", "hash",
                        "deadline_ms"):
                if key in ack:
                    rec[key] = ack[key]
            rec["t4_source"] = "engine_bind_ok"
            probe = getattr(self.protocol, "timing", None)
            if callable(probe):
                timing_now = dict(probe(slot.request_id) or {})
                # t5 只可能来自引擎的 `INFO decode_start`（本层不本地计时）
                for key in ("t5_ms", "t5_source", "bind_window_state"):
                    if key in timing_now:
                        rec[key] = timing_now[key]
            slot.engine_ack = dict(ack)
            applied = bool(ack.get("applied", False))
            slot.t4_ms = ack.get("t4_ms")
            if applied:
                slot.state = "bound"
                slot.bind_status = "applied"
                slot.gate.release(reason="bind_applied")
            else:
                slot.state = "released"
                slot.bind_status = "not_attempted"
                slot.gate.release(reason="identity_release")
            self._record(slot, "bind", bind_status=slot.bind_status, applied=applied, t4_ms=ack.get("t4_ms"))
            return {
                "request_id": slot.request_id,
                "candidate_execution_hash": str(candidate_execution_hash),
                "binding_id": str(payload.get("binding_id") or ""),
                "bind_status": slot.bind_status,
                "applied": applied,
                "state": ack.get("state"),
                "units": ack.get("units"),
                "loaded_dirs": ack.get("loaded_dirs"),
                "t2_ms": ack.get("t2_ms"),
                "t4_ms": ack.get("t4_ms"),
                "wait_ms": ack.get("wait_ms"),
                "engine_request_id": slot.request_id,
                "gate": slot.gate.snapshot(),
                "implemented": True,
                "runtime": "engine_lines",
            }

    def _on_bind_error(
        self,
        slot: _RequestSlot,
        code: str,
        engine_payload: Mapping[str, Any],
        message: str,
    ) -> dict[str, Any]:
        """`BIND_ERR` 的三类走向（`t9_bind_ack.md` §2.3 / GBIND_DESIGN §6）。"""
        with self._lock:
            rec = self.engine_timing.setdefault(slot.request_id, {"request_id": slot.request_id})
            rec["bind_error_code"] = code
            if "t2_ms" in engine_payload:
                rec["t2_ms"] = engine_payload["t2_ms"]
            if "phase" in engine_payload:
                rec["bind_error_phase"] = engine_payload["phase"]
            slot.engine_ack = dict(engine_payload)
            if code == "late":
                slot.state = "rejected"
                slot.bind_status = "late"
            elif code in ("deadline_exceeded", "timeout"):
                slot.state = "timed_out"
                slot.bind_status = "not_attempted"
                slot.cancel_reason = "deadline_exceeded"
            else:
                slot.state = "rejected"
                slot.bind_status = "rejected_before_first_token"
            self._record(slot, "bind_error", engine_code=code, bind_status=slot.bind_status)
        if slot.bind_status == "rejected_before_first_token":
            # 拒绝 ≠ 恒等：abort（流已开始则 decision_stream_started，禁止整轮重试）
            slot.gate.abandon(reason="binding_rejected")
            raise DecisionRuntimeError(
                "decision_binding_rejected",
                f"GBIND 被引擎拒绝：{code}（{message}）",
                status=409,
                details={
                    "request_id": slot.request_id,
                    "engine_code": code,
                    "bind_status": slot.bind_status,
                    "phase": engine_payload.get("phase"),
                },
            )
        self._abandon_quietly(slot, code if code == "late" else "deadline_exceeded")
        return {
            "request_id": slot.request_id,
            "bind_status": slot.bind_status,
            "applied": False,
            "engine_code": code,
            "engine_message": message,
            "t2_ms": engine_payload.get("t2_ms"),
            "engine_request_id": slot.request_id,
            "gate": slot.gate.snapshot(),
            "implemented": True,
            "runtime": "engine_lines",
        }

    def cancel(self, request_id: int, *, reason: str) -> dict[str, Any]:
        """取消一轮决策：abandon 首 token 闸；流已开始则 `decision_stream_started`（retry=no）。"""
        self._require_protocol("cancel")
        slot = self._slot(request_id)
        with self._lock:
            if reason not in CANCEL_REASONS:
                reason = "client_disconnect"
            if slot.state != "cancelled":
                slot.gate.abandon(reason=reason)
                slot.state = "cancelled"
                slot.cancel_reason = reason
                self._record(slot, "cancel", cancel_reason=reason)
            return {
                "request_id": slot.request_id,
                "cancelled": True,
                "reason": reason,
                "bind_status": slot.bind_status,
                "gate": slot.gate.snapshot(),
                "implemented": True,
                "runtime": "engine_lines",
            }

    def capabilities(self) -> dict[str, Any]:
        """能力集合：只有注入了引擎行协议且引擎自述 `INFO gbind=1` 时 `bind_ack` 才为真。"""
        wired = self.protocol is not None
        info = getattr(self.protocol, "engine_info", {}) if wired else {}
        gbind_on = bool(int((info or {}).get("gbind", 0) or 0))
        ac14_proven = any(
            isinstance(rec.get("t4_ms"), (int, float))
            and isinstance(rec.get("t5_ms"), (int, float))
            and float(rec["t4_ms"]) < float(rec["t5_ms"])
            for rec in self.engine_timing.values()
        )
        return {
            "decision_runtime": True,
            "runtime": "engine_lines",
            "bind_ack": bool(wired and gbind_on),
            #: 只有引擎自有 t4<t5 同时出现才为真（本类不做本地计时，也不自证 AC-14）
            "ac14_proven": bool(ac14_proven),
            "ac14_status": "proven_by_engine_timing" if ac14_proven else (
                "pending_live_evidence" if wired else "not_proven_requires_t9a"
            ),
            "join_budget_ms": self.join_budget_ms,
            "bind_timeout_ms": self.bind_timeout_ms,
            "bind_status_values": list(BIND_STATUSES),
            "engine_owned_ack_fields": list(ENGINE_OWNED_ACK_FIELDS),
            "gate_states": list(GATE_STATES),
            "request_states": list(REQUEST_STATES),
            "cancel_reasons": list(CANCEL_REASONS),
            "t9a_required_engine_lines": list(T9A_REQUIRED_ENGINE_LINES),
            "t9a_dependency": (
                "T9a 已注入引擎行协议（GBIND/BIND_OK/BIND_ERR + INFO prefill_done/decode_start）" if wired
                else T9A_DEPENDENCY_NOTE
            ),
            "engine_line_implemented": bool(wired),
        }

    @staticmethod
    def _missing(action: str) -> str:
        return (
            f"EngineLineDecisionRuntime.{action} 未注入引擎行协议（protocol=None）：T9a 的 "
            f"GBIND/BIND_OK/BIND_ERR 与 INFO prefill_done/decode_start 需要一个引擎行协议对象才能驱动"
        )


__all__ = [
    "BIND_STATUSES",
    "CANCEL_REASONS",
    "DECISION_CONTEXT_KEYS",
    "DECISION_REQUIRED_KEYS",
    "ENGINE_OWNED_ACK_FIELDS",
    "GATE_STATES",
    "REQUEST_STATES",
    "REQUEST_TRANSITIONS",
    "T9A_DEPENDENCY_NOTE",
    "T9A_REQUIRED_ENGINE_LINES",
    "TERMINAL_REQUEST_STATES",
    "DecisionRuntime",
    "DecisionRuntimeError",
    "EngineLineDecisionRuntime",
    "FirstTokenGate",
    "NullDecisionRuntime",
    "StubDecisionRuntime",
    "decision_context",
]
