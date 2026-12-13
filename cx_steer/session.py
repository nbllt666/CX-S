"""常驻会话状态机（§3.1 / §3.4 / §3.5 / §12 A2）。

口径（写死）：
- 状态集 `COLD / READY / STEERED / POST_WRITE / DEGRADED`；**不做跨请求 restore**，
  `restore_calls` 恒 0（唯一可观测口径替代假 `prefix_hit`）；
- `state_epoch` **单调递增、永不回退**；每次 `post_write()` +1；
- `DEGRADED`（decider 超时 / 系数未就绪 / 标定不达标）→ 本轮**恒等**、绝不等待、不抛错，
  下一轮可回到 `READY`；
- preset 切换（§3.5）走 `preset_switch_settle_rounds`（默认 8）轮 **steer 恒等 + 系数 ramp**
  软着陆，`switch_preset()` 返回该轮强制恒等标记；每轮递减并审计
  `switch_settle_rounds` / `preset_switch_seq`；
- 非法状态迁移抛 `ContractError(status=500, code="session_state")`。
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from .errors import ContractError

#: preset 切换软着陆轮数（yaml `preset_switch_settle_rounds`，§10.1）
SETTLE_ROUNDS_DEFAULT = 8

_SESSION_STATUS = 500


class SessionState(Enum):
    COLD = "COLD"
    READY = "READY"
    STEERED = "STEERED"
    POST_WRITE = "POST_WRITE"
    DEGRADED = "DEGRADED"


class PersistentSession:
    """进程生命周期内不销毁的常驻 session（单调 append，无回滚）。"""

    def __init__(self, *, settle_rounds: int = SETTLE_ROUNDS_DEFAULT) -> None:
        if isinstance(settle_rounds, bool) or not isinstance(settle_rounds, int):
            raise ContractError(f"settle_rounds 必须是整数，实际 {settle_rounds!r}")
        if settle_rounds < 0:
            raise ContractError(f"settle_rounds 必须 ≥0，实际 {settle_rounds}")
        self.settle_rounds = settle_rounds
        self._state = SessionState.COLD
        self.state_epoch = 0
        self.restore_calls = 0
        self.settle_remaining = 0
        self.preset_switch_seq: list[int] = []
        self.preset_version = 0
        self.degrade_reason: str | None = None
        self.round_index = 0
        self.last_steer: dict[str, Any] | None = None

    # ------------------------------------------------------------------ 状态
    @property
    def state(self) -> SessionState:
        return self._state

    def cold_start(self) -> dict[str, Any]:
        """`COLD → READY`：`state_epoch=0`、`restore_calls=0`（COLD 不进 TTFT）。"""
        if self._state is not SessionState.COLD:
            self._fail("cold_start", [SessionState.COLD])
        self._state = SessionState.READY
        self.state_epoch = 0
        self.restore_calls = 0
        self.settle_remaining = 0
        return self.snapshot()

    def begin_round(self, parsed: Any = None) -> dict[str, Any]:
        """`READY / DEGRADED → STEERED`；返回本轮强制恒等标记与审计字段。"""
        if self._state not in (SessionState.READY, SessionState.DEGRADED):
            self._fail("begin_round", [SessionState.READY, SessionState.DEGRADED])

        was_degraded = self._state is SessionState.DEGRADED
        settling = self.settle_remaining > 0
        force_identity = bool(was_degraded or settling)

        self._state = SessionState.STEERED
        self.round_index += 1
        if settling:
            self.settle_remaining -= 1
        self.last_steer = _steer_summary(parsed)

        if was_degraded:
            reason: str | None = self.degrade_reason or "session_degraded"
        elif settling:
            reason = "preset_switch_settle"
        else:
            reason = None

        return {
            "force_identity": force_identity,
            "reason": reason,
            "state_epoch": self.state_epoch,
            "settle_remaining": self.settle_remaining,
            "switch_settle_rounds": self.settle_rounds,
            "preset_switch_seq": list(self.preset_switch_seq),
            "round_index": self.round_index,
        }

    def post_write(self) -> dict[str, Any]:
        """`STEERED / POST_WRITE → READY`，`state_epoch + 1`（`restore_calls` 恒 0）。"""
        if self._state not in (SessionState.STEERED, SessionState.POST_WRITE):
            self._fail("post_write", [SessionState.STEERED, SessionState.POST_WRITE])
        self._state = SessionState.READY
        self.state_epoch += 1
        return self.snapshot()

    def degrade(self, reason: str = "degraded") -> dict[str, Any]:
        """`→ DEGRADED`：本轮恒等、不阻塞（COLD 期非法）。"""
        allowed = (
            SessionState.READY,
            SessionState.STEERED,
            SessionState.POST_WRITE,
            SessionState.DEGRADED,
        )
        if self._state not in allowed:
            self._fail("degrade", list(allowed))
        self._state = SessionState.DEGRADED
        self.degrade_reason = str(reason)
        return self.snapshot()

    def switch_preset(self, preset: Any, seq: int) -> bool:
        """preset 切换：设 `settle_remaining=settle_rounds`，返回该轮强制恒等标记。"""
        allowed = (SessionState.READY, SessionState.DEGRADED)
        if self._state not in allowed:
            self._fail("switch_preset", list(allowed))
        if isinstance(seq, bool) or not isinstance(seq, int):
            raise ContractError(f"preset_switch_seq 必须是整数，实际 {seq!r}")
        version = preset if isinstance(preset, int) else getattr(preset, "version", None)
        if version is None:
            raise ContractError(f"switch_preset 需要 Preset 或 preset 版本号，实际 {preset!r}")
        self.settle_remaining = self.settle_rounds
        self.preset_version = int(version)
        self.preset_switch_seq.append(seq)
        return self.settle_rounds > 0

    # ------------------------------------------------------------------ 观测
    def snapshot(self) -> dict[str, Any]:
        return {
            "state": self._state.value,
            "state_epoch": self.state_epoch,
            "restore_calls": self.restore_calls,
            "settle_remaining": self.settle_remaining,
            "preset_switch_seq": list(self.preset_switch_seq),
        }

    # ------------------------------------------------------------------ 内部
    def _fail(self, action: str, allowed: list[SessionState]) -> None:
        raise ContractError(
            f"{action} 非法状态迁移：当前 {self._state.value}，"
            f"允许 {[s.value for s in allowed]}",
            status=_SESSION_STATUS,
            code="session_state",
        )


def _steer_summary(parsed: Any) -> dict[str, Any] | None:
    if parsed is None:
        return None
    return {
        "request_id": getattr(parsed, "request_id", None),
        "agent_id": getattr(parsed, "agent_id", None),
        "preset_version": getattr(parsed, "preset_version", None),
        "rules_version": getattr(parsed, "rules_version", None),
        "enabled": bool(getattr(parsed, "enabled", False)),
        "layers": list(getattr(parsed, "layer_ids", []) or []),
        "dirs": list(getattr(parsed, "dir_ids", []) or []),
    }


__all__ = ["SETTLE_ROUNDS_DEFAULT", "PersistentSession", "SessionState"]
