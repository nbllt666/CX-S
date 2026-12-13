"""常驻会话状态机契约（§3.1 / §3.4 / §3.5 / §12 A2）。"""

from __future__ import annotations

import pytest

from cx_steer.errors import ContractError
from cx_steer.session import SETTLE_ROUNDS_DEFAULT, PersistentSession, SessionState
from cx_steer.types import Preset

PRESET = Preset(name="cat_daily", version=12)


def cold_session(**kwargs) -> PersistentSession:
    session = PersistentSession(**kwargs)
    session.cold_start()
    return session


def test_cold_start_resets_epoch_and_restore_calls():
    session = PersistentSession()
    assert session.state is SessionState.COLD

    snapshot = session.cold_start()
    assert session.state is SessionState.READY
    assert snapshot == {
        "state": "READY",
        "state_epoch": 0,
        "restore_calls": 0,
        "settle_remaining": 0,
        "preset_switch_seq": [],
    }


def test_round_cycle_bumps_epoch_and_keeps_restore_calls_zero():
    session = cold_session()
    for i in range(3):
        ticket = session.begin_round()
        assert session.state is SessionState.STEERED
        assert ticket["force_identity"] is False
        assert ticket["state_epoch"] == i
        snapshot = session.post_write()
        assert session.state is SessionState.READY
        assert snapshot["state_epoch"] == i + 1
        assert snapshot["restore_calls"] == 0

    assert session.state_epoch == 3
    assert session.restore_calls == 0


def test_degrade_round_is_identity_then_recovers():
    session = cold_session()
    snapshot = session.degrade("decider_timeout")
    assert session.state is SessionState.DEGRADED
    assert snapshot["state"] == "DEGRADED"
    assert snapshot["restore_calls"] == 0

    ticket = session.begin_round()
    assert ticket["force_identity"] is True
    assert ticket["reason"] == "decider_timeout"
    assert session.state is SessionState.STEERED

    snapshot = session.post_write()
    assert session.state is SessionState.READY
    assert snapshot["state_epoch"] == 1
    assert session.begin_round()["force_identity"] is False


def test_switch_preset_settles_eight_rounds():
    session = cold_session()
    assert session.switch_preset(PRESET, 7) is True
    assert SETTLE_ROUNDS_DEFAULT == 8
    assert session.settle_remaining == 8
    assert session.preset_version == 12

    seen = []
    for _ in range(SETTLE_ROUNDS_DEFAULT):
        ticket = session.begin_round()
        assert ticket["force_identity"] is True
        assert ticket["reason"] == "preset_switch_settle"
        assert ticket["switch_settle_rounds"] == SETTLE_ROUNDS_DEFAULT
        assert ticket["preset_switch_seq"] == [7]
        seen.append(ticket["settle_remaining"])
        session.post_write()

    assert seen == [7, 6, 5, 4, 3, 2, 1, 0]
    assert session.settle_remaining == 0

    ticket = session.begin_round()
    assert ticket["force_identity"] is False
    assert ticket["reason"] is None
    session.post_write()
    assert session.snapshot()["preset_switch_seq"] == [7]
    assert session.restore_calls == 0


def test_settle_rounds_configurable():
    session = cold_session(settle_rounds=2)
    assert session.switch_preset(PRESET.version, 1) is True
    assert session.settle_remaining == 2
    assert session.begin_round()["force_identity"] is True
    session.post_write()
    assert session.begin_round()["force_identity"] is True
    session.post_write()
    assert session.begin_round()["force_identity"] is False


def test_zero_settle_rounds_returns_false():
    session = cold_session(settle_rounds=0)
    assert session.switch_preset(PRESET, 1) is False
    assert session.settle_remaining == 0


@pytest.mark.parametrize(
    "action",
    [
        pytest.param("cold_start_twice", id="cold-start-from-ready"),
        pytest.param("begin_round_cold", id="begin-round-from-cold"),
        pytest.param("post_write_ready", id="post-write-from-ready"),
        pytest.param("post_write_steered_twice", id="post-write-twice"),
        pytest.param("degrade_cold", id="degrade-from-cold"),
        pytest.param("switch_preset_cold", id="switch-preset-from-cold"),
    ],
)
def test_illegal_transitions_raise_session_state(action):
    with pytest.raises(ContractError) as exc:
        if action == "cold_start_twice":
            cold_session().cold_start()
        elif action == "begin_round_cold":
            PersistentSession().begin_round()
        elif action == "post_write_ready":
            cold_session().post_write()
        elif action == "post_write_steered_twice":
            session = cold_session()
            session.begin_round()
            session.post_write()
            session.post_write()
        elif action == "degrade_cold":
            PersistentSession().degrade("x")
        else:
            PersistentSession().switch_preset(PRESET, 1)
    assert exc.value.status == 500
    assert exc.value.code == "session_state"


def test_snapshot_shape_and_immutability():
    session = cold_session()
    session.switch_preset(PRESET, 3)
    snapshot = session.snapshot()
    assert set(snapshot) == {
        "state",
        "state_epoch",
        "restore_calls",
        "settle_remaining",
        "preset_switch_seq",
    }
    snapshot["preset_switch_seq"].append(99)
    assert session.preset_switch_seq == [3]


def test_restore_calls_never_change():
    session = cold_session()
    assert session.restore_calls == 0
    for _ in range(5):
        session.begin_round()
        session.post_write()
        session.degrade("calib_unavailable")
    assert session.restore_calls == 0
    assert session.snapshot()["restore_calls"] == 0


def test_negative_settle_rounds_rejected():
    with pytest.raises(ContractError):
        PersistentSession(settle_rounds=-1)
