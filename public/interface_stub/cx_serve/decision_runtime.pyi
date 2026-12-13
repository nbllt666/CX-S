"""`cx_serve.decision_runtime` 接口契约（T7 骨架，T9b 接入）。

来源：`.trae/specs/implement-motivation-affect-engine/contracts/core/motivation_v2.pyi`
的 `DecisionRuntime`（`prepare / join / bind / cancel / capabilities` 五方法与其 Raises 段），
文件名与实现模块 `cx_serve/decision_runtime.py` 一致。

约定（`design/t9_bind_ack.md` §5 红线）：
- `t4_ms` / `t5_ms` / `engine_request_id` / `applied` / `units` **只取引擎行**，
  本地计时不得写入 `steerAck` / `EngineTiming`；
- `bind_ack` 能力缺失时**不得**把 AC-14 标为通过（`capabilities()["ac14_proven"]` 恒 false）。
"""

from __future__ import annotations

from typing import Any, Mapping, Protocol, Sequence

#: 引擎侧 bind 四态（`not_attempted` / `applied` / `rejected_before_first_token` / `late`）
BIND_STATUSES: tuple[str, ...]
#: 必须取引擎值、不得用本地计时的 ack 字段
ENGINE_OWNED_ACK_FIELDS: tuple[str, ...]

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

    async def join(self, request_id: int, deadline_ms: int) -> dict[str, Any]:
        """在预算内 join 引擎结果并重算执行 hash。

        Raises:
            MotivationV2Error: `decision_deadline_exceeded`（join 取消，仅可 `safe_restart_once`）；
                `candidate_hash_mismatch`（409）。
        """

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

    def cancel(self, request_id: int, *, reason: str) -> dict[str, Any]:
        """取消一轮决策并释放引擎侧占位。

        Raises:
            MotivationV2Error: `decision_stream_started`（禁止整轮重试）、
                `motivation_persist_error`（503）。
        """

    def capabilities(self) -> dict[str, Any]:
        """返回当前引擎/模型的能力集合（affect / visual tap / A10 / bind_ack）。"""

class NullDecisionRuntime:
    """no-op 实现：不驱动引擎，只回显式"未接入"标记（T9b 替换本类）。"""

    def prepare(
        self,
        candidates: Sequence[Mapping[str, Any]],
        context: Mapping[str, Any],
    ) -> dict[str, Any]:
        """no-op：不分配引擎 request，回 `bind_status=not_attempted` + `implemented=false`。"""

    async def join(self, request_id: int, deadline_ms: int) -> dict[str, Any]:
        """no-op：不等待引擎（`t4_ms`/`t5_ms` 恒 None），不得据此声称 AC-14。"""

    def bind(
        self,
        request_id: int,
        candidate_execution_hash: str,
        binding: Mapping[str, Any],
    ) -> dict[str, Any]:
        """no-op：不下发 `GBIND`，不产生 `BIND_OK` 假象。"""

    def cancel(self, request_id: int, *, reason: str) -> dict[str, Any]:
        """no-op：引擎侧无占位可释放，只记录取消理由。"""

    def capabilities(self) -> dict[str, Any]:
        """能力集合：未接入引擎时 `ac14_proven` 恒 false。"""

class FirstTokenGate:
    """首 token 受控缓冲（hold / released / abandoned 三态，最多一次 null 重启）。"""

    def __init__(
        self,
        *,
        request_id: int,
        turn_id: str,
        generation_round: int,
        max_restarts: int = ...,
    ) -> None: ...

    def release(self, *, reason: str) -> dict[str, Any]:
        """`hold → released`：放行首 token（非法迁移抛 `decision_binding_rejected`）。"""

    def abandon(self, *, reason: str) -> dict[str, Any]:
        """`hold|released → abandoned`；流已开始抛 `decision_stream_started`。"""

    def mark_stream_started(self) -> dict[str, Any]:
        """记录 t6（首 token 已对外可见）。"""

    def restart_once(self, *, generation_round: int | None = ...) -> dict[str, Any]:
        """`abandoned → hold` 的一次 null 重启。"""

    def accepts(self, *, request_id: int, turn_id: str, generation_round: int) -> bool: ...

class StubDecisionRuntime:
    """单活动锁 + 队列的离线运行时（不驱动引擎、不下发 `GBIND`）。"""

    def prepare(
        self,
        candidates: Sequence[Mapping[str, Any]],
        context: Mapping[str, Any],
    ) -> dict[str, Any]: ...

    async def join(self, request_id: int, deadline_ms: int) -> dict[str, Any]: ...

    def bind(
        self,
        request_id: int,
        candidate_execution_hash: str,
        binding: Mapping[str, Any],
    ) -> dict[str, Any]: ...

    def cancel(self, request_id: int, *, reason: str) -> dict[str, Any]: ...

    def capabilities(self) -> dict[str, Any]: ...

class EngineLineDecisionRuntime:
    """引擎行实现（T9a）：`GBIND` 下发 + `BIND_OK/BIND_ERR` 与 `INFO prefill_done/decode_start`。

    `protocol` 必须是引擎行协议对象（`EngineLineProtocol`），提供
    `bind_blocking(body, rid, hash, deadline_ms, timeout_s)`、`wait_prefill_done(rid, timeout_s)`
    与 `timing(rid)`；未注入时保持占位语义（四个动作方法 `NotImplementedError`、`bind_ack=false`）。

    `t2_ms` / `t4_ms` / `t5_ms` 只取自引擎行，本地计时不得写入；`ac14_proven` 只在引擎自有
    `t4_ms < t5_ms` 同时出现后为真。
    """

    def __init__(
        self,
        *,
        protocol: Any | None = ...,
        join_budget_ms: int = ...,
        bind_timeout_ms: int | None = ...,
    ) -> None: ...

    def prepare(
        self,
        candidates: Sequence[Mapping[str, Any]],
        context: Mapping[str, Any],
    ) -> dict[str, Any]: ...

    async def join(self, request_id: int, deadline_ms: int) -> dict[str, Any]: ...

    def bind(
        self,
        request_id: int,
        candidate_execution_hash: str,
        binding: Mapping[str, Any],
    ) -> dict[str, Any]: ...

    def cancel(self, request_id: int, *, reason: str) -> dict[str, Any]: ...

    def capabilities(self) -> dict[str, Any]: ...
