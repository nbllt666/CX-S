"""FastAPI 契约层：`/v1/chat/completions` / `/v1/debug/steer` / `/healthz`（§10.0 / §10.2 / §10.3）。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from cx_steer.api import (
    DEFAULT_TTFT_BREAKDOWN_MS,
    Components,
    create_app,
)
from cx_steer.audit import check_ttft_breakdown
from cx_steer.errors import ContractError
from cx_steer.ids import load_pairs
from cx_steer.presets import load_presets
from cx_steer.session import PersistentSession
from cx_steer.types import CalibData, CalibLayer, Preset

PAIRS = {
    "valence_pair": {
        "a": "valence_pos",
        "b": "valence_neg",
        "cos": -0.42,
        "mode": "independent",
        "layer_group": "QSA",
    },
    "calm_pair": {
        "a": "calm",
        "b": "tense",
        "cos": -0.97,
        "mode": "bipolar",
        "layer_group": "GDN",
    },
}

PRESET_DOC = {
    "presets": [
        {"name": "cat_daily", "version": 12, "k_add": 1.0,
         "epsilon": {"GDN": 0.05, "QSA": 0.07}},
    ],
    "agents": [{"agent_id": 1, "preset": "cat_daily", "auto_authorize": False}],
}

COEFFS = {"kappa": 0.8, "dirs": {"valence_pos": {"alpha_norm": 0.012, "g_raw": 2.0}}}

PRESET = Preset(name="cat_daily", version=12)

USAGE_KEYS = {
    "steer_ack",
    "ttft_ms",
    "ttft_breakdown_basis",
    "ttft_breakdown_ms",
    "restore_calls",
    "state_epoch",
    "incremental_tokens",
    "prefix_tokens_total",
    "graph",
    "audit_truncated",
}


def make_calib(profile) -> CalibData:
    def stats(streams: int):
        return {"w0": 1.0} if streams == 1 else {f"w{i}": float(streams - i) for i in range(streams)}

    layers = {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=0.1,
            h_norm=2.0,
            sigma=0.5,
            write_gate_stats=stats(profile.n_streams),
        )
        for layer in range(profile.num_layers)
    }
    return CalibData(layers=layers, tau_gdn=0.7, tau_qsa=1.3)


def make_components(profile, **overrides) -> Components:
    components = Components(
        profile=profile,
        registry=load_pairs(PAIRS),
        calib=make_calib(profile),
        presets=load_presets(PRESET_DOC),
        session=PersistentSession(),
        compat_sha256="c0ffee",
        coeffs_provider=lambda parsed: COEFFS,
    )
    for key, value in overrides.items():
        setattr(components, key, value)
    return components


def make_client(profile, *, debug_mode: bool = False, **overrides):
    components = make_components(profile, **overrides)
    app = create_app(components, debug_mode=debug_mode)
    return TestClient(app), components


def chat_body(steer=None, **extra) -> dict:
    payload = {
        "model": "qwen4:35a3b",
        "messages": [{"role": "user", "content": "hi"}],
        "steer": steer
        if steer is not None
        else {
            "request_id": 88421,
            "agent_id": 1,
            "enabled": True,
            "layers": [{"layer": 32, "layer_group": "QSA", "dirs": [{"id": "valence_pos"}]}],
        },
    }
    payload.update(extra)
    return payload


# --------------------------------------------------------------------- healthz
def test_healthz(qwen4):
    client, _ = make_client(qwen4)
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "model": qwen4.model_tag,
        "compat_sha256": "c0ffee",
    }


# --------------------------------------------------------------- 正常链路 200
def test_chat_completions_ok(qwen4):
    client, components = make_client(qwen4)
    response = client.post("/v1/chat/completions", json=chat_body())

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"id", "choices", "usage"}
    assert payload["id"].startswith("chatcmpl-")
    assert payload["choices"][0]["message"]["role"] == "assistant"
    assert isinstance(payload["choices"][0]["message"]["content"], str)

    usage = payload["usage"]
    assert set(usage) == USAGE_KEYS
    check_ttft_breakdown(usage["ttft_breakdown_ms"], usage["ttft_ms"], usage["ttft_breakdown_basis"])

    assert usage["ttft_breakdown_basis"] == "critical"
    assert usage["ttft_breakdown_ms"] == pytest.approx(DEFAULT_TTFT_BREAKDOWN_MS)
    assert usage["ttft_ms"] == pytest.approx(sum(DEFAULT_TTFT_BREAKDOWN_MS.values()), abs=1e-3)
    assert usage["graph"] == "G_fast"
    assert usage["audit_truncated"] is False
    assert usage["restore_calls"] == 0
    assert usage["state_epoch"] == 1
    assert usage["incremental_tokens"] == 4
    assert usage["prefix_tokens_total"] == 4

    ack = usage["steer_ack"]
    assert ack["applied"] is True
    assert ack["units"] == 2
    assert ack["layers"] == 1
    assert ack["kappa"] == 0.8
    assert ack["device_flag"] is True
    assert len(ack["dir_registry_sha256"]) == 64

    # 会话：每轮 post_write → epoch 单调
    assert components.session.state_epoch == 1
    second = client.post("/v1/chat/completions", json=chat_body()).json()["usage"]
    assert second["state_epoch"] == 2
    assert second["prefix_tokens_total"] == 8
    assert second["restore_calls"] == 0


def test_custom_ttft_breakdown_sums_to_ttft_ms(qwen4):
    breakdown = {"decider": 1.0, "first_decode": 2.5}
    client, _ = make_client(qwen4, ttft_breakdown_ms=breakdown)
    usage = client.post("/v1/chat/completions", json=chat_body()).json()["usage"]

    assert usage["ttft_breakdown_ms"] == breakdown
    assert usage["ttft_ms"] == pytest.approx(3.5)
    check_ttft_breakdown(usage["ttft_breakdown_ms"], usage["ttft_ms"], "critical")


def test_inconsistent_ttft_budget_fails_fast(qwen4):
    with pytest.raises(ContractError):
        make_client(qwen4, ttft_ms=99.0)


# ------------------------------------------------------------------- 400 契约
def test_missing_steer_is_400(qwen4):
    client, _ = make_client(qwen4)
    response = client.post(
        "/v1/chat/completions", json={"model": "qwen4:35a3b", "messages": []}
    )
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "contract_error"
    assert "steer" in error["message"]


def test_forbidden_coeff_field_is_400(qwen4):
    client, _ = make_client(qwen4)
    steer = {
        "enabled": True,
        "layers": [{"layer": 32, "dirs": [{"id": "valence_pos", "g_raw": 2.0}]}],
    }
    response = client.post("/v1/chat/completions", json=chat_body(steer=steer))
    assert response.status_code == 400
    assert "g_raw" in response.json()["error"]["message"]


def test_non_json_body_is_400(qwen4):
    client, _ = make_client(qwen4)
    response = client.post(
        "/v1/chat/completions",
        content="not-json",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400


# ------------------------------------------------------------------ DEGRADED
def test_degraded_round_is_not_applied(qwen4):
    client, components = make_client(qwen4)
    components.session.degrade("decider_timeout")

    usage = client.post("/v1/chat/completions", json=chat_body()).json()["usage"]
    assert usage["steer_ack"]["applied"] is False
    assert usage["steer_ack"]["units"] == 0
    assert usage["steer_ack"]["device_flag"] is False
    assert usage["state_epoch"] == 1

    recovered = client.post("/v1/chat/completions", json=chat_body()).json()["usage"]
    assert recovered["steer_ack"]["applied"] is True
    assert recovered["state_epoch"] == 2


def test_settle_round_forces_identity(qwen4):
    client, components = make_client(qwen4)
    assert components.session.switch_preset(PRESET, 1) is True

    usage = client.post("/v1/chat/completions", json=chat_body()).json()["usage"]
    assert usage["steer_ack"]["applied"] is False
    assert components.session.settle_remaining == 7


def test_missing_decider_coeffs_degrades_not_errors(qwen4):
    client, _ = make_client(qwen4, coeffs_provider=None, coeffs=None)
    response = client.post("/v1/chat/completions", json=chat_body())
    assert response.status_code == 200
    assert response.json()["usage"]["steer_ack"]["applied"] is False


# ------------------------------------------------------------- /v1/debug/steer
def test_debug_steer_not_registered_without_debug_mode(qwen4):
    client, _ = make_client(qwen4, debug_mode=False)
    response = client.post(
        "/v1/debug/steer",
        json={"enabled": True, "layers": [{"layer": 32, "dirs": ["valence_pos"]}]},
    )
    assert response.status_code == 404


def test_debug_steer_accepts_coeff_override(qwen4):
    client, _ = make_client(qwen4, debug_mode=True)
    body = {
        "request_id": 90001,
        "agent_id": 1,
        "enabled": True,
        "layers": [{"layer": 32, "layer_group": "QSA", "dirs": [
            {"id": "valence_pos",
             "coeff_override": {"alpha_norm": 0.012, "g_raw": 1.22}}
        ]}],
    }
    response = client.post("/v1/debug/steer", json=body)

    assert response.status_code == 200
    assert set(response.json()) == {"steer_ack"}
    ack = response.json()["steer_ack"]
    assert ack["applied"] is True
    assert ack["units"] == 2
    assert ack["kappa"] == 1.0            # coeff_override.kappa 缺省 1.0
    assert ack["device_flag"] is True


def test_debug_only_route_keeps_forbidden_mode(qwen4):
    client, _ = make_client(qwen4, debug_mode=True)
    response = client.post(
        "/v1/debug/steer",
        json={"enabled": True, "k_add": 2.0, "layers": [{"layer": 32, "dirs": ["valence_pos"]}]},
    )
    assert response.status_code == 400
