"""T9b：`cx_serve.decision_runtime`（stub 运行时 + 首 token 闸 + 引擎行占位）。

覆盖任务点名的状态机分支（`design/t9_bind_ack.md` §3.3 / §4.2 / §5）：

| 组 | 场景 | 对应判据 |
|---|---|---|
| A | prepare / join / bind 正常链路 | b4、b7 |
| B | 超时 identity release | §3.2「deadline 内无 GBIND → 恒等继续」 |
| C | bind 拒绝 → abandon + **一次** null 重启 | §3.2「拒绝必须 abort，不得假定恒等」 |
| D | 流开始（t6）后禁止 abandon / 重启 / 取消 | `decision_stream_started`（retry=no） |
| E | 迟到 / 取消结果不得绑定下一轮 | 三元组 `(request_id, turn_id, generation_round)` |
| F | 单活动锁排队 | G3（引擎无 per-request 副本） |
| G | capabilities 标注 `bind_ack=false` | §5 红线 5（stub 不得写成 AC-14 通过） |
| H | `EngineLineDecisionRuntime` 未实现 | T9a 依赖 |

证据口径：本文件**不**断言任何 `t4_ms` / `t5_ms` 数值——它们是引擎自有字段
（§5 红线 1），stub 模式下必须恒为 `None`，故断言只落在"不可得"与
`bind_status=not_attempted` 上。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from cx_serve import decision_runtime as dr

HASH_A = "a" * 64
HASH_B = "b" * 64


# --------------------------------------------------------------------------
# 夹具
# --------------------------------------------------------------------------
def _candidates(*, digest: str = HASH_A, status: str = "passed", count: int = 1) -> list[dict[str, Any]]:
    """候选执行制品（hash 由上游搬运，本层不重算）。"""
    return [
        {
            "candidate_id": f"cand-{index}",
            "candidate_execution_hash": digest,
            "a10_status": status,
        }
        for index in range(count)
    ]


def _ctx(
    *,
    turn_id: str = "turn-1",
    generation_round: int = 1,
    latency_ms: int | None = None,
    deadline_ms: int | None = None,
    engine_slot: int = 0,
) -> dict[str, Any]:
    """`prepare` 的 context（`latency_ms` 为 stub 注入的引擎延迟）。"""
    context: dict[str, Any] = {
        "turn_id": turn_id,
        "generation_round": generation_round,
        "engine_slot": engine_slot,
    }
    if latency_ms is not None:
        context["latency_ms"] = latency_ms
    if deadline_ms is not None:
        context["deadline_ms"] = deadline_ms
    return context


def _join(runtime: dr.StubDecisionRuntime, request_id: int, deadline_ms: int = 100) -> dict[str, Any]:
    """同步跑 `join`（与 `test_line_protocol.py` 同风格，不引入 asyncio 插件）。"""
    return asyncio.run(runtime.join(request_id, deadline_ms))


def _bound(deadline_ms: int = 100, **ctx: Any) -> tuple[dr.StubDecisionRuntime, int]:
    """prepare + join 到 `joined` 态；返回 (runtime, request_id)。"""
    runtime = dr.StubDecisionRuntime()
    request_id = runtime.prepare(_candidates(), _ctx(**ctx))["request_id"]
    _join(runtime, request_id, deadline_ms)
    return runtime, request_id


# --------------------------------------------------------------------------
# A 组：正常链路（3）
# --------------------------------------------------------------------------
def test_prepare_records_candidates_and_deadline():
    """prepare 固化候选、deadline 与身份，并独占单活动锁。"""
    runtime = dr.StubDecisionRuntime(join_budget_ms=100)
    result = runtime.prepare(_candidates(), _ctx(turn_id="turn-a", generation_round=3))

    assert result["request_ids"] == [result["request_id"]]
    assert result["candidate_count"] == 1
    assert result["candidates"][0]["candidate_execution_hash"] == HASH_A
    assert result["candidates"][0]["authenticated"] is True
    assert result["deadline_ms"] == 100
    assert result["turn_id"] == "turn-a"
    assert result["generation_round"] == 3
    assert result["active"] is True and result["queued"] is False
    assert result["bind_status"] == "not_attempted"
    assert runtime.active_request_id == result["request_id"]


def test_join_then_bind_happy_path():
    """join 返回已认证候选；bind 接受后闸门放行，但 bind_status 仍为 not_attempted。"""
    runtime = dr.StubDecisionRuntime()
    request_id = runtime.prepare(_candidates(), _ctx(turn_id="turn-a"))["request_id"]

    joined = _join(runtime, request_id)
    assert joined["joined"] is True
    assert joined["candidate_execution_hash"] == HASH_A
    assert joined["gate"]["state"] == "hold"  # bind 未决前不得放行首 token

    with pytest.raises(dr.DecisionRuntimeError) as twice:
        _join(runtime, request_id)
    assert twice.value.details["reason"] == "join_requires_prepared"
    bound = runtime.bind(
        request_id,
        HASH_A,
        {"binding_id": "bind-1", "turn_id": "turn-a", "generation_round": 1},
    )
    assert bound["bound"] is True and bound["accepted"] is True
    assert bound["binding_id"] == "bind-1"
    assert bound["candidate_execution_hash"] == HASH_A
    # 红线 1：t4/t5 只取引擎行，stub 不得伪造
    assert bound["t4_ms"] is None and bound["t5_ms"] is None
    assert bound["applied"] is False
    assert bound["bind_status"] == "not_attempted"
    assert bound["t4_source"] == "engine_owned_unavailable"
    assert bound["gate"]["state"] == "released" and bound["gate"]["reason"] == "bind_applied"
    assert runtime.snapshot()["requests"][0]["state"] == "bound"


def test_join_returns_first_authenticated_candidate():
    """多候选时只取已认证的第一个，未认证候选不参与 join。"""
    runtime = dr.StubDecisionRuntime()
    candidates = _candidates(digest=HASH_B, status="failed") + _candidates(
        digest=HASH_A, status="passed"
    )
    candidates[1]["candidate_id"] = "cand-pass"
    request_id = runtime.prepare(candidates, _ctx())["request_id"]

    joined = _join(runtime, request_id)
    assert joined["joined"] is True
    assert joined["candidate_execution_hash"] == HASH_A
    assert joined["candidate_id"] == "cand-pass"
    assert joined["authenticated_candidate_ids"] == ["cand-pass"]
    assert joined["t4_ms"] is None and joined["t5_ms"] is None


# --------------------------------------------------------------------------
# B 组：超时 identity release（2）
# --------------------------------------------------------------------------
def test_join_timeout_releases_identity():
    """预算内等不到结果 → identity release（不假定任何绑定生效）。"""
    runtime = dr.StubDecisionRuntime()
    request_id = runtime.prepare(_candidates(), _ctx(latency_ms=250))["request_id"]

    result = _join(runtime, request_id, 100)

    assert result["timed_out"] is True and result["joined"] is False
    assert result["identity_release"] is True
    assert result["error_code"] == "decision_deadline_exceeded"
    assert result["retry"] == "safe_restart_once"
    assert result["bind_status"] == "not_attempted"
    assert result["t4_ms"] is None and result["t5_ms"] is None
    assert result["gate"]["state"] == "released"
    assert result["gate"]["reason"] == "identity_release"
    assert runtime.snapshot()["requests"][0]["state"] == "timed_out"
    # 单活动锁已释放
    assert runtime.active_request_id is None


def test_join_without_authenticated_candidate_is_identity_release():
    """全候选未认证 → 无需注入，identity release 且不产生错误码。"""
    runtime = dr.StubDecisionRuntime()
    request_id = runtime.prepare(_candidates(status="filtered"), _ctx())["request_id"]

    result = _join(runtime, request_id)

    assert result["joined"] is False and result["timed_out"] is False
    assert result["identity_release"] is True
    assert result["error_code"] is None
    assert result["degraded_reason"] == "no_authenticated_candidate"
    assert result["bind_status"] == "not_attempted"


# --------------------------------------------------------------------------
# C 组：bind 拒绝 → abandon + 一次 null 重启（3）
# --------------------------------------------------------------------------
def test_bind_rejected_abandons_and_restarts_null_once():
    """模拟 BIND_ERR：整轮放弃（不假定恒等）+ 一次 null 重启（新 generation_round）。"""
    runtime, request_id = _bound(turn_id="turn-r")

    with pytest.raises(dr.DecisionRuntimeError) as excinfo:
        runtime.bind(request_id, HASH_A, {"binding_id": "bind-x", "engine_reject_code": "bind_busy"})

    error = excinfo.value
    assert error.code == "decision_binding_rejected"
    assert error.retry == "safe_restart_once"
    assert error.details["engine_code"] == "bind_busy"
    assert error.details["restart_allowed"] is True
    assert error.details["restart_generation_round"] == 2
    assert error.details["gate"]["state"] == "abandoned"

    restarted = error.details["restart_request_id"]
    assert restarted is not None and restarted != request_id

    snapshot = {row["request_id"]: row for row in runtime.snapshot()["requests"]}
    assert snapshot[request_id]["state"] == "rejected"
    assert snapshot[restarted]["state"] == "prepared"
    assert snapshot[restarted]["generation_round"] == 2
    assert snapshot[restarted]["candidate_count"] == 0
    assert snapshot[restarted]["gate"]["reason"] == "null_restart"

    # null 重启轮无候选 → join 直接 identity release，不需要（也不再允许）bind
    null_join = _join(runtime, restarted)
    assert null_join["identity_release"] is True
    assert null_join["degraded_reason"] == "no_authenticated_candidate"


def test_second_bind_rejection_cannot_restart_again():
    """同一 turn 的第二次拒绝不得再重启（仅一次 null 重启）。"""
    runtime, request_id = _bound(turn_id="turn-r")
    with pytest.raises(dr.DecisionRuntimeError) as first:
        runtime.bind(request_id, HASH_A, {"engine_reject_code": "late"})
    _join(runtime, first.value.details["restart_request_id"])  # 放掉 null 重启轮的活动锁

    retry_id = runtime.prepare(_candidates(), _ctx(turn_id="turn-r", generation_round=2))["request_id"]
    _join(runtime, retry_id)
    with pytest.raises(dr.DecisionRuntimeError) as second:
        runtime.bind(retry_id, HASH_A, {"engine_reject_code": "late"})

    error = second.value
    assert error.code == "decision_binding_rejected"
    assert error.details["restart_allowed"] is False
    assert error.details["restart_request_id"] is None
    assert error.retry == "no"


def test_bind_hash_mismatch_rejects_without_restart():
    """hash 与已 join 候选不一致 → `candidate_hash_mismatch`，且不占用 null 重启名额。"""
    runtime, request_id = _bound(turn_id="turn-h")

    with pytest.raises(dr.DecisionRuntimeError) as excinfo:
        runtime.bind(request_id, HASH_B, {"binding_id": "bind-y"})

    error = excinfo.value
    assert error.code == "candidate_hash_mismatch"
    assert error.details["expected"] == HASH_A
    assert error.details["actual"] == HASH_B
    assert error.details["restart_allowed"] is False
    assert runtime.snapshot()["requests"][0]["state"] == "rejected"
    assert runtime.active_request_id is None


def test_bind_context_mismatch_rejected():
    """binding 的 turn / round / steer_request_id 必须与本轮一致。"""
    runtime, request_id = _bound(turn_id="turn-c")

    with pytest.raises(dr.DecisionRuntimeError) as excinfo:
        runtime.bind(request_id, HASH_A, {"binding_id": "bind-z", "generation_round": 7})

    assert excinfo.value.code == "decision_binding_rejected"
    assert excinfo.value.details["reason"] == "context_mismatch"
    assert excinfo.value.details["fields"] == ["generation_round"]


# --------------------------------------------------------------------------
# D 组：流开始后禁止 abandon / 重启 / 取消（2）
# --------------------------------------------------------------------------
def test_gate_forbids_abandon_and_restart_after_stream_started():
    """t6 之后（首 token 已可见）一律禁止 abandon / 重启。"""
    runtime = dr.StubDecisionRuntime()
    request_id = runtime.prepare(_candidates(), _ctx())["request_id"]
    gate = runtime.first_token_gate(request_id)
    gate.release(reason="identity_release")
    gate.mark_stream_started()

    with pytest.raises(dr.DecisionRuntimeError) as abandon:
        gate.abandon(reason="binding_rejected")
    assert abandon.value.code == "decision_stream_started"
    assert abandon.value.retry == "no"

    with pytest.raises(dr.DecisionRuntimeError) as restart:
        gate.restart_once()
    assert restart.value.code == "decision_stream_started"
    assert restart.value.retry == "no"


def test_gate_restart_once_counts_and_resets_round():
    """`abandon → restart_once` 只允许一次，并把 generation_round 推进。"""
    gate = dr.FirstTokenGate(request_id=9, turn_id="turn-g", generation_round=1)
    gate.abandon(reason="bind_err:late")

    snapshot = gate.restart_once(generation_round=2)
    assert snapshot["state"] == "hold" and snapshot["restarts"] == 1
    assert snapshot["generation_round"] == 2
    assert gate.accepts(request_id=9, turn_id="turn-g", generation_round=2) is True
    assert gate.accepts(request_id=9, turn_id="turn-g", generation_round=1) is False

    gate.abandon(reason="bind_err:late")
    with pytest.raises(dr.DecisionRuntimeError) as excinfo:
        gate.restart_once(generation_round=3)
    assert excinfo.value.details["reason"] == "restart_exhausted"
    assert excinfo.value.retry == "no"


def test_cancel_after_stream_started_is_forbidden():
    """流已开始后取消只能按流错误中断，不得整轮重试。"""
    runtime = dr.StubDecisionRuntime()
    request_id = runtime.prepare(_candidates(), _ctx())["request_id"]
    runtime.first_token_gate(request_id).mark_stream_started()

    with pytest.raises(dr.DecisionRuntimeError) as excinfo:
        runtime.cancel(request_id, reason="client_disconnect")

    assert excinfo.value.code == "decision_stream_started"
    assert excinfo.value.retry == "no"
    assert runtime.snapshot()["requests"][0]["state"] == "prepared"


# --------------------------------------------------------------------------
# E 组：迟到 / 取消结果不得绑定下一轮（3）
# --------------------------------------------------------------------------
def test_late_result_cannot_bind_next_round():
    """超时轮的结果不得绑定到下一轮（request_id + turn + generation_round 三重校验）。"""
    runtime = dr.StubDecisionRuntime()
    stale_id = runtime.prepare(_candidates(), _ctx(turn_id="turn-l", latency_ms=250))["request_id"]
    assert _join(runtime, stale_id, 100)["timed_out"] is True

    fresh_id = runtime.prepare(_candidates(), _ctx(turn_id="turn-l", generation_round=2))["request_id"]
    assert runtime.prepare(_candidates(), _ctx(turn_id="turn-l", generation_round=2))["queued"] is True
    assert _join(runtime, fresh_id)["joined"] is True

    with pytest.raises(dr.DecisionRuntimeError) as late_join:
        _join(runtime, stale_id)
    assert late_join.value.code == "decision_deadline_exceeded"
    assert late_join.value.details["reason"] == "late_result"

    with pytest.raises(dr.DecisionRuntimeError) as late_bind:
        runtime.bind(stale_id, HASH_A, {"binding_id": "bind-late"})
    assert late_bind.value.details["reason"] == "late_result"

    # 迟到结果未污染本轮
    bound = runtime.bind(fresh_id, HASH_A, {"binding_id": "bind-fresh", "generation_round": 2})
    assert bound["bound"] is True and bound["generation_round"] == 2


def test_cancelled_request_cannot_be_joined_or_bound():
    """取消后的 request 为终态：join / bind / 重复取消一律拒绝。"""
    runtime, request_id = _bound(turn_id="turn-x")

    cancelled = runtime.cancel(request_id, reason="client_disconnect")
    assert cancelled["cancelled"] is True
    assert cancelled["cancel_reason"] == "client_disconnect"
    assert cancelled["residual_confirmed_identity"] is True
    assert cancelled["gate"]["state"] == "abandoned"
    assert runtime.active_request_id is None

    with pytest.raises(dr.DecisionRuntimeError) as late_join:
        _join(runtime, request_id)
    assert late_join.value.details["reason"] == "late_result"

    with pytest.raises(dr.DecisionRuntimeError) as late_bind:
        runtime.bind(request_id, HASH_A, {"binding_id": "bind-c"})
    assert late_bind.value.details["reason"] == "late_result"

    with pytest.raises(dr.DecisionRuntimeError) as twice:
        runtime.cancel(request_id, reason="client_disconnect")
    assert twice.value.details["reason"] in {"already_terminal", "late_result"}


def test_unknown_request_and_bad_reason_are_rejected():
    """未知 request id / 非法 cancel_reason / 非法 deadline 都是契约错误。"""
    runtime = dr.StubDecisionRuntime()
    with pytest.raises(dr.DecisionRuntimeError) as unknown:
        _join(runtime, 424242)
    assert unknown.value.details["reason"] == "request_not_found"

    request_id = runtime.prepare(_candidates(), _ctx())["request_id"]
    with pytest.raises(dr.DecisionRuntimeError) as bad_reason:
        runtime.cancel(request_id, reason="whatever")
    assert bad_reason.value.code == "motivation_event_invalid"
    assert bad_reason.value.status == 422

    with pytest.raises(dr.DecisionRuntimeError) as bad_budget:
        _join(runtime, request_id, 0)
    assert bad_budget.value.code == "motivation_event_invalid"


# --------------------------------------------------------------------------
# F 组：单活动锁排队（2）
# --------------------------------------------------------------------------
def test_single_active_lock_queues_second_request():
    """已有活动请求时，第二个 prepare 排队且不得 join。"""
    runtime = dr.StubDecisionRuntime()
    first_id = runtime.prepare(_candidates(), _ctx(turn_id="turn-q", generation_round=1))["request_id"]
    second = runtime.prepare(_candidates(), _ctx(turn_id="turn-q", generation_round=1))

    assert second["active"] is False and second["queued"] is True
    assert second["queue_position"] == 1
    assert runtime.active_request_id == first_id
    assert runtime.queue == (second["request_id"],)

    with pytest.raises(dr.DecisionRuntimeError) as queued:
        _join(runtime, second["request_id"])
    assert queued.value.details["reason"] == "request_not_active"


def test_queue_promotes_after_bind_releases_lock():
    """活动请求 bind 完成后，排队请求被晋升为活动并可 join。"""
    runtime = dr.StubDecisionRuntime()
    first_id = runtime.prepare(_candidates(), _ctx(turn_id="turn-q"))["request_id"]
    second_id = runtime.prepare(_candidates(), _ctx(turn_id="turn-q2"))["request_id"]
    _join(runtime, first_id)

    bound = runtime.bind(first_id, HASH_A, {"binding_id": "bind-p"})
    assert bound["promoted_request_id"] == second_id
    assert runtime.active_request_id == second_id
    assert runtime.queue == ()

    joined = _join(runtime, second_id)
    assert joined["joined"] is True


def test_prepare_validation_and_round_regression():
    """候选缺 hash / 缺 turn_id / generation_round 回退都在 prepare 期拒绝。"""
    runtime = dr.StubDecisionRuntime()
    with pytest.raises(dr.DecisionRuntimeError) as no_hash:
        runtime.prepare([{"candidate_id": "c"}], _ctx())
    assert no_hash.value.code == "motivation_event_invalid"

    with pytest.raises(dr.DecisionRuntimeError) as no_turn:
        runtime.prepare(_candidates(), {"generation_round": 1})
    assert no_turn.value.details["field"] == "turn_id"

    runtime.prepare(_candidates(), _ctx(turn_id="turn-v", generation_round=2))
    with pytest.raises(dr.DecisionRuntimeError) as regressed:
        runtime.prepare(_candidates(), _ctx(turn_id="turn-v", generation_round=1))
    assert regressed.value.code == "motivation_event_invalid"
    assert regressed.value.details["current_generation_round"] == 2


# --------------------------------------------------------------------------
# G 组：capabilities 与 AC-14 边界（2）
# --------------------------------------------------------------------------
def test_stub_capabilities_declare_bind_ack_false():
    """stub 模式必须自报 `bind_ack=false` / `ac14_proven=false`（红线 5）。"""
    caps = dr.StubDecisionRuntime().capabilities()

    assert caps["runtime"] == "stub"
    assert caps["bind_ack"] is False
    assert caps["ac14_proven"] is False
    assert caps["ac14_status"] == "not_proven_requires_t9a"
    assert caps["engine_line_implemented"] is False
    assert caps["bind_status_values"] == list(dr.BIND_STATUSES)
    assert caps["cancel_reasons"] == list(dr.CANCEL_REASONS)
    assert any("GBIND" in line for line in caps["t9a_required_engine_lines"])
    assert "T9a" in caps["t9a_dependency"]


def test_null_runtime_still_claims_no_ack():
    """T7 的 no-op 运行时语义未变（返回 not_attempted + implemented=false）。"""
    null_runtime = dr.NullDecisionRuntime(bind_ack=False)
    assert null_runtime.capabilities()["ac14_proven"] is False
    assert null_runtime.capabilities()["implemented"] is False
    assert asyncio.run(null_runtime.join(1, 100))["bind_status"] == "not_attempted"


# --------------------------------------------------------------------------
# H 组：EngineLineDecisionRuntime（T9a 依赖）（1）
# --------------------------------------------------------------------------
def test_engine_line_runtime_is_placeholder_until_t9a():
    """引擎行实现是占位：四个动作方法未实现，能力集如实标注。"""
    runtime = dr.EngineLineDecisionRuntime()
    caps = runtime.capabilities()
    assert caps["runtime"] == "engine_lines"
    assert caps["bind_ack"] is False and caps["ac14_proven"] is False
    assert caps["engine_line_implemented"] is False
    assert any("BIND_OK" in line for line in caps["t9a_required_engine_lines"])

    with pytest.raises(NotImplementedError) as prepare:
        runtime.prepare(_candidates(), _ctx())
    assert "T9a" in str(prepare.value)

    with pytest.raises(NotImplementedError):
        asyncio.run(runtime.join(1, 100))
    with pytest.raises(NotImplementedError):
        runtime.bind(1, HASH_A, {"binding_id": "bind-e"})
    with pytest.raises(NotImplementedError):
        runtime.cancel(1, reason="client_disconnect")

