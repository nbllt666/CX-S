"""SteeringOrchestrator：enabled / disabled / degraded / debug override / 审计行字段。

不加载 GPU、不跑引擎：只用 `cx_steer` 的确定性产物（pairs / calib / presets / compat）。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from cx_steer.adapter import SteerAdapter
from cx_steer.audit import AUDIT_FIELDS, check_ttft_breakdown
from cx_steer.compiler import SteerCompiler
from cx_steer.compat import compute_omega_tilde_layer_sha256
from cx_steer.errors import ContractError
from cx_steer.ids import dir_registry_sha256, load_pairs
from cx_steer.presets import load_presets
from cx_steer.types import CalibData, CalibLayer
from cx_serve.steering import SteeringOrchestrator
from cx_serve.types import GenResult, Timings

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

LAYER = 31                      # full attention（QSA 组）

COMPAT = {
    "model_id": "Qwen/Qwen4-35B-A3B",
    "sha256": "c" * 64,
    "chat_template_sha256": "0" * 64,
    "dir_registry_sha256": "d" * 64,
    "mapping_GA_sha256": "a" * 64,
    "assistant_axis_sha256": "b" * 64,
    "tau_calib_meta_sha256": "e" * 64,
    "projection_path": "A",
    "revision": "rev-1",
    "directions_gguf": "data/generated/demo/cx-o-vectors.gguf",
}

STEER_ENABLED = {
    "request_id": 88421,
    "agent_id": 1,
    "enabled": True,
    "layers": [{"layer": LAYER, "layer_group": "QSA", "dirs": [{"id": "valence_pos"}]}],
}


@pytest.fixture(params=["qwen4", "qwen36"], ids=["qwen4", "qwen36"])
def profile(request):
    return request.getfixturevalue(request.param)


def make_calib(profile) -> CalibData:
    def stats(streams: int) -> dict[str, float]:
        if streams == 1:
            return {"w0": 1.0}
        return {f"w{i}": float(streams - i) for i in range(streams)}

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


def make_orchestrator(profile, tmp_path, *, debug_mode=False, coeffs=COEFFS):
    registry = load_pairs(PAIRS)
    calib = make_calib(profile)
    presets = load_presets(PRESET_DOC)
    compiler = SteerCompiler(
        profile, registry, calib, presets["cat_daily"], SimpleNamespace(projection_path="A")
    )
    adapter = SteerAdapter(
        profile,
        registry,
        calib,
        presets,
        {int(presets["cat_daily"].version): compiler},
        debug_mode=debug_mode,
    )
    return SteeringOrchestrator(
        profile,
        registry,
        calib,
        presets,
        COMPAT,
        adapter,
        audit_path=tmp_path / "audit_logs.jsonl",
        debug_mode=debug_mode,
        coeffs=coeffs,
    )


# ---------------------------------------------------------------------------
# plan 语义
# ---------------------------------------------------------------------------
def test_enabled_plan_compiles_units_and_tables(profile, tmp_path):
    orch = make_orchestrator(profile, tmp_path)
    plan = orch.prepare(STEER_ENABLED, request_id=1)

    assert plan.enabled is True
    assert plan.degraded is False
    assert len(plan.units) == 2                       # independent 对 → A + derived B
    assert {unit.layer for unit in plan.units} == {LAYER}
    assert plan.epsilon == (0.05, 0.07)               # preset [GDN, QSA]
    assert len(plan.omega_tilde_layer) == profile.num_layers
    assert all(len(row) == profile.n_streams for row in plan.omega_tilde_layer)
    assert len(plan.tau_layer) == profile.num_layers
    assert all(tau >= 0.0 for tau in plan.tau_layer)
    assert plan.n_streams == profile.n_streams
    assert plan.axis_ref == COMPAT["directions_gguf"]
    assert plan.spec.n_units == 2
    assert plan.spec.enabled is True


def test_annotate_ack_is_six_fixed_fields(profile, tmp_path):
    orch = make_orchestrator(profile, tmp_path)
    plan = orch.prepare(STEER_ENABLED, request_id=1)

    ack = orch.annotate_ack(plan)
    assert list(ack) == [
        "applied",
        "units",
        "layers",
        "kappa",
        "dir_registry_sha256",
        "device_flag",
    ]
    assert ack["applied"] is True
    assert ack["units"] == 2
    assert ack["layers"] == 1
    assert ack["kappa"] == pytest.approx(0.8)
    assert ack["dir_registry_sha256"] == dir_registry_sha256(orch.registry)
    assert ack["device_flag"] is True


def test_disabled_plan_is_identity_not_degraded(profile, tmp_path):
    orch = make_orchestrator(profile, tmp_path)
    plan = orch.prepare({"enabled": False}, request_id=2)

    assert plan.enabled is False
    assert plan.units == []
    assert plan.degraded is False
    assert plan.degraded_reason == ""

    ack = orch.annotate_ack(plan)
    assert ack["applied"] is False
    assert ack["units"] == 0
    assert ack["layers"] == 0
    assert ack["kappa"] == 0.0
    assert ack["device_flag"] is False


def test_null_steer_is_identity(profile, tmp_path):
    orch = make_orchestrator(profile, tmp_path)
    plan = orch.prepare(None, request_id=3)

    assert plan.enabled is False
    assert plan.units == []
    assert plan.degraded is False
    assert orch.annotate_ack(plan)["applied"] is False


def test_missing_coeffs_degrades_without_raising(profile, tmp_path):
    orch = make_orchestrator(profile, tmp_path, coeffs=None)
    plan = orch.prepare(STEER_ENABLED, request_id=4)

    assert plan.enabled is False
    assert plan.degraded is True
    assert plan.degraded_reason == "coeffs_unavailable"
    assert plan.audit["degraded"] is True
    assert orch.annotate_ack(plan)["applied"] is False


def test_parse_stage_contract_error_propagates(profile, tmp_path):
    orch = make_orchestrator(profile, tmp_path)
    payload = {
        "enabled": True,
        "layers": [{"layer": LAYER, "dirs": [{"id": "no_such_dir"}]}],
    }
    with pytest.raises(ContractError) as exc:
        orch.prepare(payload, request_id=5)
    assert exc.value.status == 400


def _all_layers_payload(profile) -> dict:
    """每层都请求同一方向：`num_layers-1` 层 × 2 unit（independent 对）。"""
    return {
        "enabled": True,
        "layers": [
            {"layer": layer, "dirs": [{"id": "valence_pos"}]}
            for layer in range(1, profile.num_layers)
        ],
    }


def test_units_exceeded_propagates_instead_of_silent_identity(profile, tmp_path):
    """D1：unit 超限是请求可修正错误，prepare 必须原样上抛（422/units_exceeded）。"""
    orch = make_orchestrator(profile, tmp_path)
    with pytest.raises(ContractError) as exc:
        orch.prepare(_all_layers_payload(profile), request_id=6)
    assert exc.value.status == 422
    assert exc.value.code == "units_exceeded"


def test_request_fixable_pair_errors_propagate(profile, tmp_path):
    """R2：bipolar 双侧 / independent 跨层同样是请求可修正错误，不能静默降级。"""
    orch = make_orchestrator(
        profile,
        tmp_path,
        coeffs={
            "kappa": 0.8,
            "dirs": {
                dir_id: {"alpha_norm": 0.012, "g_raw": 2.0}
                for dir_id in ("valence_pos", "valence_neg", "calm", "tense")
            },
        },
    )
    gdn_layer = next(layer for layer in profile.injectable_layers if profile.group_of(layer) == 0)
    qsa_layers = [layer for layer in profile.injectable_layers if profile.group_of(layer) == 1]
    cases = [
        (
            [{"layer": gdn_layer, "dirs": [{"id": "calm"}, {"id": "tense"}]}],
            "bipolar_both_sides",
        ),
        (
            [
                {"layer": qsa_layers[0], "dirs": [{"id": "valence_pos"}]},
                {"layer": qsa_layers[-1], "dirs": [{"id": "valence_neg"}]},
            ],
            "independent_layer_mismatch",
        ),
    ]
    for layers, code in cases:
        with pytest.raises(ContractError) as exc:
            orch.prepare({"enabled": True, "layers": layers}, request_id=9)
        assert exc.value.status == 422
        assert exc.value.code == code


def test_derived_g_zero_debug_override_raises_but_decider_degrades(profile, tmp_path):
    """B2/W3：debug 系数 g_a=0 → 422；decider 配置导致的 g_a=0 仍按 A9 降级。"""
    orch = make_orchestrator(
        profile,
        tmp_path,
        coeffs={
            "kappa": 0.8,
            "dirs": {"valence_pos": {"alpha_norm": 0.012, "g_raw": -0.25}},
        },
    )
    plan = orch.prepare(STEER_ENABLED, request_id=11)
    assert plan.degraded is True
    assert plan.degraded_reason == "compile_failed:derived_g_zero"

    debug_orch = make_orchestrator(profile, tmp_path, debug_mode=True, coeffs=None)
    payload = {
        "enabled": True,
        "layers": [
            {
                "layer": LAYER,
                "dirs": [
                    {
                        "id": "valence_pos",
                        "coeff_override": {"alpha_norm": 0.012, "g_raw": 0.0},
                    }
                ],
            }
        ],
    }
    with pytest.raises(ContractError) as exc:
        debug_orch.prepare(payload, request_id=12, debug=True)
    assert exc.value.status == 422
    assert exc.value.code == "derived_g_zero"


def test_debug_kappa_mismatch_propagates(profile, tmp_path):
    """B2：同一轮 debug 覆盖的 kappa 不一致 → 422 kappa_mismatch，不降级。"""
    orch = make_orchestrator(profile, tmp_path, debug_mode=True, coeffs=None)
    gdn_layer = next(layer for layer in profile.injectable_layers if profile.group_of(layer) == 0)

    def override(kappa):
        return {"alpha_norm": 0.012, "g_raw": 2.0, "kappa": kappa}

    payload = {
        "enabled": True,
        "layers": [
            {"layer": LAYER, "dirs": [{"id": "valence_pos", "coeff_override": override(0.2)}]},
            {"layer": gdn_layer, "dirs": [{"id": "calm", "coeff_override": override(0.3)}]},
        ],
    }
    with pytest.raises(ContractError) as exc:
        orch.prepare(payload, request_id=12, debug=True)
    assert exc.value.status == 422
    assert exc.value.code == "kappa_mismatch"


def test_backend_degraded_ack_does_not_overwrite_compile_reason(profile, tmp_path):
    """B1：编译期已降级的 plan 被后端原样回传 degraded=true 时，原原因必须保留。"""
    orch = make_orchestrator(profile, tmp_path, coeffs=None)
    plan = orch.prepare(STEER_ENABLED, request_id=10)
    assert plan.degraded_reason == "coeffs_unavailable"

    orch.apply_backend_steer_ack(
        plan, {"applied": False, "degraded": True, "reason": "", "units": 0}
    )

    assert plan.enabled is False
    assert plan.degraded is True
    assert plan.degraded_reason == "coeffs_unavailable"


def test_record_audit_persists_degraded_reason(profile, tmp_path):
    """降级原因必须进审计行（此前只有 debug 响应可见，审计/chat usage 都没有）。"""
    orch = make_orchestrator(profile, tmp_path, coeffs=None)
    plan = orch.prepare(STEER_ENABLED, request_id=7)
    timings = Timings(queued_ms=0.5, compile_ms=0.25, engine_first_token_ms=10.0)

    row = orch.record_audit(plan, _gen_result(), timings)

    assert row["degraded"] is True
    assert row["degraded_reason"] == "coeffs_unavailable"
    # 正常请求原因恒为 ""，便于审计筛选
    healthy = make_orchestrator(profile, tmp_path).prepare(STEER_ENABLED, request_id=8)
    assert orch.record_audit(healthy, _gen_result(), timings)["degraded_reason"] == ""


@pytest.mark.parametrize("override,kappa", [({}, 1.0), ({"kappa": 0.25}, 0.25)])
def test_debug_override_sets_coeff_source_and_kappa(profile, tmp_path, override, kappa):
    orch = make_orchestrator(profile, tmp_path, debug_mode=True, coeffs=None)
    payload = {
        "enabled": True,
        "layers": [
            {
                "layer": LAYER,
                "dirs": [
                    {
                        "id": "valence_pos",
                        "coeff_override": {
                            "alpha_norm": 0.012,
                            "g_raw": 1.5,
                            **override,
                        },
                    }
                ],
            }
        ],
    }
    plan = orch.prepare(payload, request_id=6, debug=True)

    assert plan.enabled is True
    assert plan.audit["coeff_source"] == "debug_override"
    assert plan.audit["override_kappa"] == pytest.approx(kappa)
    assert orch.annotate_ack(plan)["kappa"] == pytest.approx(kappa)


# ---------------------------------------------------------------------------
# 审计行
# ---------------------------------------------------------------------------
def _gen_result(**audit) -> GenResult:
    return GenResult(
        text="ok",
        prompt_tokens=7,
        completion_tokens=3,
        timings=Timings(engine_first_token_ms=840.2),
        audit=dict(audit),
        finish_reason="stop",
    )


def test_record_audit_row_fields_and_file_append(profile, tmp_path):
    orch = make_orchestrator(profile, tmp_path)
    plan = orch.prepare(STEER_ENABLED, request_id=88421)
    timings = Timings(queued_ms=1.23456, compile_ms=0.8123, engine_first_token_ms=840.2504)
    result = _gen_result(
        clamp_hit_neg=1, clamp_hit_pos=0, clamp_hit_both=0,
        clamp_hit_sat=1, clamp_hit_pos_upper=0, epsilon_clamp_applied=True,
    )

    row = orch.record_audit(plan, result, timings)

    # 契约字段（build_audit_row 全表 + 服务字段 degraded）
    assert set(AUDIT_FIELDS) <= set(row)
    assert row["degraded"] is False
    assert row["request_id"] == 88421
    assert row["agent_id"] == 1
    assert row["preset_version"] == 12
    assert row["compat_sha256"] == COMPAT["sha256"]
    assert row["dir_registry_sha256"] == orch.dir_registry_sha256
    assert row["mapping_GA_sha256"] == COMPAT["mapping_GA_sha256"]
    assert row["assistant_axis_sha256"] == COMPAT["assistant_axis_sha256"]
    assert row["tau_calib_meta_sha256"] == COMPAT["tau_calib_meta_sha256"]
    assert row["omega_tilde_layer_sha256"] == compute_omega_tilde_layer_sha256(
        plan.omega_tilde_layer
    )
    assert row["tau_gdn"] == pytest.approx(0.7)
    assert row["tau_qsa"] == pytest.approx(1.3)
    assert row["coeff_source"] == "decider"
    assert row["kappa"] == pytest.approx(0.8)
    assert row["alpha_norm_set"] == [0.012]
    assert row["g_raw_set"] == [2.0]
    assert len(row["inject_units"]) == 2
    assert row["steer_ack"]["applied"] is True
    assert row["graph"] == "engine"
    assert row["restore_calls"] == 0
    assert row["state_epoch"] == 1
    assert row["incremental_tokens"] == 0
    assert row["prefix_tokens_total"] == 0
    assert row["audit_truncated"] is False
    assert row["clamp_hit_sat"] == 1

    # TTFT：三分项加总严格等于 ttft_ms
    assert tuple(row["ttft_breakdown_ms"]) == ("queue", "compile", "engine_first_token")
    assert sum(row["ttft_breakdown_ms"].values()) == pytest.approx(timings.ttft_ms, abs=1e-6)
    check_ttft_breakdown(row["ttft_breakdown_ms"], timings.ttft_ms, row["ttft_breakdown_basis"])

    path = tmp_path / "audit_logs.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["state_epoch"] == 1

    second = orch.record_audit(plan, result, timings)
    assert second["state_epoch"] == 2
    assert orch.state_epoch == 2
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2
    assert orch.recent_audit(1)[0]["state_epoch"] == 2


def test_record_audit_marks_degraded(profile, tmp_path):
    orch = make_orchestrator(profile, tmp_path, coeffs=None)
    plan = orch.prepare(STEER_ENABLED, request_id=7)
    timings = Timings(queued_ms=0.5, compile_ms=0.25, engine_first_token_ms=10.0)

    row = orch.record_audit(plan, _gen_result(), timings)

    assert row["degraded"] is True
    assert row["steer_ack"]["applied"] is False
    assert row["inject_units"] == []
    assert row["omega_tilde_layer_sha256"] is None
    assert row["restore_calls"] == 0


def test_recent_audit_empty_when_file_missing(profile, tmp_path):
    orch = make_orchestrator(profile, tmp_path)
    assert orch.recent_audit(5) == []
    assert not (tmp_path / "audit_logs.jsonl").exists()
