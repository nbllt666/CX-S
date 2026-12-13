"""回归测试：端到端代理发现的三个缺陷修复后的固化断言。

1. clamp 边界在 compiler / 回放器 / compose_step 三处逐 bit 一致（A19）；
2. `ModelProfile.validate()` 不再硬编码 `layer%4==3` 取模规则（层型唯一真相源 = layer_types）；
3. 多 preset 文档下 HTTP 服务按 preset 版本取 compiler，不再 500 preset_mismatch。
"""

from __future__ import annotations

import dataclasses
import math

import pytest
from fastapi.testclient import TestClient

from cx_steer.api import Components, create_app
from cx_steer.compiler import CompileRequest, SteerCompiler
from cx_steer.ids import load_pairs
from cx_steer.presets import load_presets
from cx_steer.probe import clamp_plan_for_inv_sigma
from cx_steer.scalar import f32_bits
from cx_steer.session import PersistentSession
from cx_steer.types import CalibData, CalibLayer, Preset

PAIRS = {
    "calm_pair": {
        "a": "calm",
        "b": "tense",
        "cos": -0.97,
        "mode": "bipolar",
        "layer_group": "GDN",
    },
    "valence_pair": {
        "a": "valence_pos",
        "b": "valence_neg",
        "cos": -0.42,
        "mode": "independent",
        "layer_group": "QSA",
    },
}


def _calib(profile, *, sigma: float = 0.7, p_bar: float = 0.1) -> CalibData:
    layers = {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=p_bar,
            h_norm=1.3,
            sigma=sigma,
            write_gate_stats={"w0": 1.0}
            if profile.n_streams == 1
            else {f"w{i}": float(profile.n_streams - i) for i in range(profile.n_streams)},
        )
        for layer in range(profile.num_layers)
    }
    return CalibData(layers=layers, tau_gdn=0.7, tau_qsa=1.3)


@pytest.mark.parametrize("g_raw", [1.0, 0.4, 1.6])
def test_compiler_and_replay_clamp_bounds_bitwise(qwen4, g_raw):
    """σ=0.7（非 2^-k）时 compiler 下发边界必须与回放器重算边界逐 bit 相同。"""
    compiler = SteerCompiler(
        qwen4,
        load_pairs(PAIRS),
        _calib(qwen4, sigma=0.7, p_bar=0.1),
        Preset(name="cat_daily", version=1),
        {"projection_path": "B_uniform"},
    )
    compiled = compiler.compile(
        CompileRequest(
            layers=[{"layer": 31, "dirs": ["calm"]}],
            coeffs={"calm": {"alpha_norm": 0.08, "g_raw": g_raw}},
            kappa=0.9,
            source="decider",
        ),
        request_id=1,
        agent_id=1,
        rules_version=1,
    )
    unit = compiled.units[0]
    plan_lo, plan_hi = clamp_plan_for_inv_sigma(unit.g, unit.p_bar, unit.inv_sigma)

    assert f32_bits(unit.clamp_lo) == f32_bits(plan_lo)
    assert f32_bits(unit.clamp_hi) == f32_bits(plan_hi)
    # 结构口径：g>1 → 负侧有限；g<1 → 正侧有限；g==1 → 双侧有限
    if unit.g > 1.0:
        assert math.isfinite(unit.clamp_lo) and math.isinf(unit.clamp_hi)
    elif unit.g < 1.0:
        assert math.isinf(unit.clamp_lo) and math.isfinite(unit.clamp_hi)
    else:
        assert math.isfinite(unit.clamp_lo) and math.isfinite(unit.clamp_hi)


def test_profile_validate_uses_layer_types_not_modulo(qwen4):
    """层型布局改成非 4k+3 时 validate() 不得报错（唯一真相源是 layer_types）。"""
    custom = dataclasses.replace(
        qwen4,
        layer_types=("full",) + ("linear",) * (qwen4.num_layers - 2) + ("full",),
        gdn_scan_set=(),
        qsa_scan_set=(),
    )
    assert custom.validate() == []
    assert custom.full_attention_indices == (0, qwen4.num_layers - 1)


def test_http_multi_preset_agents(qwen4):
    """agents 绑不同 preset 版本时，HTTP 层按版本路由 compiler（不得 500）。"""
    preset_doc = {
        "presets": [
            {"name": "cat_daily", "version": 12, "k_add": 1.0,
             "epsilon": {"GDN": 0.05, "QSA": 0.07}},
            {"name": "cat_focus", "version": 13, "k_add": 1.5,
             "epsilon": {"GDN": 0.04, "QSA": 0.06}},
        ],
        "agents": [
            {"agent_id": 1, "preset": "cat_daily", "auto_authorize": False},
            {"agent_id": 2, "preset": "cat_focus", "auto_authorize": False},
        ],
    }
    coeffs = {"kappa": 0.8, "dirs": {"valence_pos": {"alpha_norm": 0.01, "g_raw": 2.0}}}
    components = Components(
        profile=qwen4,
        registry=load_pairs(PAIRS),
        calib=_calib(qwen4),
        presets=load_presets(preset_doc),
        session=PersistentSession(),
        compat_sha256="c0ffee",
        coeffs_provider=lambda parsed: coeffs,
    )
    client = TestClient(create_app(components))
    body = {
        "model": qwen4.model_tag,
        "messages": [{"role": "user", "content": "hi"}],
        "steer": {
            "request_id": 90002,
            "agent_id": 2,
            "preset_version": 13,
            "enabled": True,
            "layers": [{"layer": 31, "dirs": [{"id": "valence_pos"}]}],
        },
    }
    response = client.post("/v1/chat/completions", json=body)
    assert response.status_code == 200, response.text
    ack = response.json()["usage"]["steer_ack"]
    assert ack["applied"] is True
    # valence_pair 是 independent 对：A 单元 + derived B 单元 = 2
    assert ack["units"] == 2
