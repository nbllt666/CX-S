"""HTTP 端到端测试（Task 9）：真实件装配 `Components` + `create_app` + `TestClient`。

与 `tests/test_api.py` 的差别：这里不用手搓 calib/compat 占位值，而是走**真实链路**
（`load_pairs` / `calibrate_tau` + `build_calib_json` / `build_compat` + `validate_compat`）
装配 `Components`，再验证 `/healthz`、`/v1/chat/completions` 的 400/200/降级路径、
`/v1/debug/steer` 的 404 与 `coeff_override` 回显，以及 `usage` 的度量口径。
"""

from __future__ import annotations

import hashlib

import numpy as np
import pytest
from fastapi.testclient import TestClient

from cx_steer.api import Components, create_app
from cx_steer.audit import check_ttft_breakdown
from cx_steer.calib import build_calib_json, calibrate_tau, validate_calib
from cx_steer.compat import build_compat, validate_compat
from cx_steer.ids import dir_registry_sha256, load_pairs
from cx_steer.presets import default_mapping_ga, load_presets, mapping_ga_sha256
from cx_steer.session import PersistentSession
from cx_steer.types import CalibData, CalibLayer

SEED = 20261205
KAPPA = 0.8
LAYER = 31                     # full attention（QSA 组）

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
        {
            "name": "cat_daily",
            "version": 12,
            "k_add": 1.0,
            "epsilon": {"GDN": 0.05, "QSA": 0.07},
        }
    ],
    "agents": [{"agent_id": 1, "preset": "cat_daily", "auto_authorize": False}],
}

#: decider 系数（经 `components.coeffs` 注入；请求体里出现任何一个都会 400）
COEFFS = {
    "kappa": KAPPA,
    "dirs": {
        "valence_pos": {"alpha_norm": 0.012, "g_raw": 2.0},
        "calm": {"alpha_norm": 0.03, "g_raw": 1.5},
    },
}


# ---------------------------------------------------------------------------
# 真实件装配
# ---------------------------------------------------------------------------
def _write_stats(streams: int) -> dict[str, float]:
    if streams == 1:
        return {"w0": 1.0}
    return {f"w{i}": float(streams - i) for i in range(streams)}


def _calib_layers(profile) -> dict[int, CalibLayer]:
    return {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=0.1,
            h_norm=2.0,
            sigma=0.5,
            write_gate_stats=_write_stats(profile.n_streams),
        )
        for layer in range(profile.num_layers)
    }


def _real_calib(profile) -> CalibData:
    layers = _calib_layers(profile)
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        profile,
        {0: [0.2 + 0.01 * i for i in range(60)], 1: [0.5 + 0.01 * i for i in range(40)]},
    )
    payload = build_calib_json(profile, layers, tau_gdn, tau_qsa, meta, meta_sha)
    validate_calib(profile, payload)
    return CalibData(
        layers=layers,
        tau_gdn=tau_gdn,
        tau_qsa=tau_qsa,
        tau_calib_meta=dict(meta),
        tau_calib_meta_sha256=meta_sha,
    )


def _real_compat(profile, registry, calib) -> dict:
    rng = np.random.default_rng(SEED)
    axis_tensors = rng.standard_normal((profile.num_layers - 1, profile.hidden_size)) * 0.01
    compat = build_compat(
        profile,
        projection_path="A",
        chat_template_sha256=hashlib.sha256(b"chatml-v1").hexdigest(),
        dir_registry_sha256=dir_registry_sha256(registry),
        mapping_GA_sha256=mapping_ga_sha256(default_mapping_ga()),
        axis_tensors=axis_tensors,
        tau_gdn=calib.tau_gdn,
        tau_qsa=calib.tau_qsa,
        tau_calib_meta_sha256=calib.tau_calib_meta_sha256,
    )
    validate_compat(
        compat,
        profile,
        dir_registry_sha256=dir_registry_sha256(registry),
        mapping_GA_sha256=mapping_ga_sha256(default_mapping_ga()),
        axis_tensors=axis_tensors,
        tau_gdn=calib.tau_gdn,
        tau_qsa=calib.tau_qsa,
        tau_calib_meta_sha256=calib.tau_calib_meta_sha256,
    )
    return compat


def make_components(profile, **overrides) -> Components:
    registry = load_pairs(PAIRS)
    calib = _real_calib(profile)
    compat = _real_compat(profile, registry, calib)
    components = Components(
        profile=profile,
        registry=registry,
        calib=calib,
        presets=load_presets(PRESET_DOC),
        session=PersistentSession(),
        compat=compat,
        compat_sha256=compat["sha256"],
        mapping_ga=default_mapping_ga(),
        coeffs=COEFFS,
    )
    for key, value in overrides.items():
        setattr(components, key, value)
    return components


def make_client(profile, *, debug_mode: bool = False, **overrides):
    components = make_components(profile, **overrides)
    return TestClient(create_app(components, debug_mode=debug_mode)), components


def chat_body(steer: object = "__default__", **extra) -> dict:
    payload: dict = {
        "model": "qwen4:35a3b",
        "messages": [{"role": "user", "content": "hi"}],
        "steer": (
            {
                "request_id": 88421,
                "agent_id": 1,
                "enabled": True,
                "layers": [
                    {"layer": LAYER, "layer_group": "QSA", "dirs": [{"id": "valence_pos"}]}
                ],
            }
            if steer == "__default__"
            else steer
        ),
    }
    payload.update(extra)
    return payload


@pytest.fixture(params=["qwen4", "qwen36"], ids=["qwen4-4streams", "qwen36-1stream"])
def profile(request):
    return request.getfixturevalue(request.param)


# ---------------------------------------------------------------------------
# 健康检查
# ---------------------------------------------------------------------------
def test_healthz(profile):
    client, components = make_client(profile)
    response = client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "status": "ok",
        "model": profile.model_tag,
        "compat_sha256": components.compat_sha256,
    }
    assert len(body["compat_sha256"]) == 64


# ---------------------------------------------------------------------------
# 400 契约
# ---------------------------------------------------------------------------
def test_missing_steer_is_400(profile):
    client, _ = make_client(profile)
    response = client.post(
        "/v1/chat/completions",
        json={"model": profile.model_tag, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "contract_error"
    assert "steer" in error["message"]


def test_alpha_norm_in_standard_body_is_400(profile):
    client, _ = make_client(profile)
    steer = {
        "enabled": True,
        "layers": [{"layer": LAYER, "dirs": [{"id": "valence_pos", "alpha_norm": 0.012}]}],
    }
    response = client.post("/v1/chat/completions", json=chat_body(steer=steer))

    assert response.status_code == 400
    assert "alpha_norm" in response.json()["error"]["message"]


def test_nested_steer_is_400(profile):
    client, _ = make_client(profile)
    body = {
        "model": profile.model_tag,
        "messages": [{"role": "user", "content": "hi"}],
        "sampling": {"steer": {"enabled": False}},
    }
    assert client.post("/v1/chat/completions", json=body).status_code == 400


# ---------------------------------------------------------------------------
# steer=null / 正常轮 / 降级
# ---------------------------------------------------------------------------
def test_null_steer_is_identity_200(profile):
    client, _ = make_client(profile)
    response = client.post("/v1/chat/completions", json=chat_body(steer=None))

    assert response.status_code == 200
    usage = response.json()["usage"]
    assert usage["steer_ack"]["applied"] is False
    assert usage["steer_ack"]["units"] == 0
    assert usage["steer_ack"]["device_flag"] is False
    assert usage["restore_calls"] == 0
    assert usage["state_epoch"] == 1
    assert response.json()["choices"][0]["message"]["content"].endswith(":identity")


def test_steer_applied_round(profile):
    client, components = make_client(profile)
    response = client.post("/v1/chat/completions", json=chat_body())

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"id", "choices", "usage"}
    assert payload["choices"][0]["message"]["content"].endswith(":steer")

    usage = payload["usage"]
    ack = usage["steer_ack"]
    assert ack["applied"] is True
    assert ack["units"] == 2                       # independent 对 → A + derived B
    assert ack["layers"] == 1
    assert ack["kappa"] == KAPPA
    assert ack["device_flag"] is True
    assert ack["dir_registry_sha256"] == components.compat["dir_registry_sha256"]

    # TTFT 分项按 critical 精确加总
    assert usage["ttft_breakdown_basis"] == "critical"
    check_ttft_breakdown(
        usage["ttft_breakdown_ms"], usage["ttft_ms"], usage["ttft_breakdown_basis"]
    )
    assert sum(usage["ttft_breakdown_ms"].values()) == pytest.approx(usage["ttft_ms"], abs=1e-6)

    # 常驻会话：不做跨请求 restore；state_epoch 单调递增
    assert usage["restore_calls"] == 0
    assert usage["state_epoch"] == 1
    assert usage["graph"] == "G_fast"
    assert usage["audit_truncated"] is False

    epochs = [usage["state_epoch"]]
    for _ in range(2):
        again = client.post("/v1/chat/completions", json=chat_body()).json()["usage"]
        epochs.append(again["state_epoch"])
        assert again["restore_calls"] == 0
        assert again["steer_ack"]["applied"] is True
    assert epochs == sorted(set(epochs)), "state_epoch 必须严格单调递增"
    assert components.session.state_epoch == epochs[-1]


def test_missing_coeffs_degrades_to_identity(profile):
    client, _ = make_client(profile, coeffs=None, coeffs_provider=None)
    response = client.post("/v1/chat/completions", json=chat_body())

    # DEGRADED 语义：不抛错、恒等降级、绝不等待
    assert response.status_code == 200
    usage = response.json()["usage"]
    assert usage["steer_ack"]["applied"] is False
    assert usage["steer_ack"]["units"] == 0
    assert usage["state_epoch"] == 1


# ---------------------------------------------------------------------------
# /v1/debug/steer
# ---------------------------------------------------------------------------
def test_debug_route_absent_without_debug_mode(profile):
    client, _ = make_client(profile, debug_mode=False)
    response = client.post(
        "/v1/debug/steer",
        json={"enabled": True, "layers": [{"layer": LAYER, "dirs": ["valence_pos"]}]},
    )
    assert response.status_code == 404


def test_debug_override_kappa_defaults_to_one(profile):
    client, _ = make_client(profile, debug_mode=True)
    body = {
        "request_id": 90001,
        "agent_id": 1,
        "enabled": True,
        "layers": [
            {
                "layer": LAYER,
                "layer_group": "QSA",
                "dirs": [
                    {
                        "id": "valence_pos",
                        "coeff_override": {"alpha_norm": 0.012, "g_raw": 1.5},
                    }
                ],
            }
        ],
    }
    response = client.post("/v1/debug/steer", json=body)

    assert response.status_code == 200
    assert set(response.json()) == {"steer_ack"}
    ack = response.json()["steer_ack"]
    assert ack["applied"] is True
    assert ack["units"] == 2
    assert ack["kappa"] == 1.0                     # coeff_override.kappa 缺省 1.0
    assert ack["device_flag"] is True


def test_debug_override_kappa_echoes_override(profile):
    client, _ = make_client(profile, debug_mode=True)
    body = {
        "enabled": True,
        "layers": [
            {
                "layer": LAYER,
                "dirs": [
                    {
                        "id": "valence_pos",
                        "coeff_override": {"alpha_norm": 0.012, "g_raw": 2.0, "kappa": 0.25},
                    }
                ],
            }
        ],
    }
    response = client.post("/v1/debug/steer", json=body)

    assert response.status_code == 200
    ack = response.json()["steer_ack"]
    assert ack["applied"] is True
    assert ack["kappa"] == 0.25                    # 回显覆盖值，不取 decider 的 0.8
    # κ 单次收缩：g_a = 1 + 0.25(2.0 − 1) = 1.25
    assert ack["units"] == 2
    assert ack["layers"] == 1


def test_standard_route_rejects_coeff_override_even_in_debug_mode(profile):
    client, _ = make_client(profile, debug_mode=True)
    steer = {
        "enabled": True,
        "layers": [
            {
                "layer": LAYER,
                "dirs": [
                    {
                        "id": "valence_pos",
                        "coeff_override": {"alpha_norm": 0.012, "g_raw": 1.5},
                    }
                ],
            }
        ],
    }
    response = client.post("/v1/chat/completions", json=chat_body(steer=steer))
    assert response.status_code == 400
    assert "coeff_override" in response.json()["error"]["message"]
