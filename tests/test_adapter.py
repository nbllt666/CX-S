"""SteerAdapter 契约：顶层 steer、系数类字段 400、层组合并、debug 覆盖、降级。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from cx_steer.adapter import (
    DEFAULT_OVERRIDE_KAPPA,
    FORBIDDEN_STEER_FIELDS,
    SteerAdapter,
    extract_steer,
)
from cx_steer.compiler import SteerCompiler
from cx_steer.errors import ContractError
from cx_steer.ids import dir_registry_sha256, load_pairs
from cx_steer.presets import load_presets
from cx_steer.types import CalibData, CalibLayer, LayerGroup, UnitRole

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


def make_calib(profile) -> CalibData:
    def stats(streams: int):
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


def make_adapter(profile, *, debug_mode: bool = False) -> SteerAdapter:
    registry = load_pairs(PAIRS)
    calib = make_calib(profile)
    presets = load_presets(PRESET_DOC)
    compiler = SteerCompiler(
        profile, registry, calib, presets["cat_daily"], SimpleNamespace(projection_path="A")
    )
    return SteerAdapter(
        profile, registry, calib, presets, compiler, debug_mode=debug_mode
    )


def body(**steer) -> dict:
    return {"model": "qwen4:35a3b", "messages": [{"role": "user", "content": "hi"}], "steer": steer}


def basic_steer(**overrides) -> dict:
    steer = {
        "request_id": 88421,
        "agent_id": 1,
        "enabled": True,
        "layers": [{"layer": 32, "dirs": [{"id": "valence_pos"}]}],
    }
    steer.update(overrides)
    return steer


# ------------------------------------------------------------------- 顶层 steer
def test_missing_steer_is_400(qwen4):
    adapter = make_adapter(qwen4)
    with pytest.raises(ContractError) as exc:
        adapter.apply_steer_field({"model": "x", "messages": []})
    assert exc.value.status == 400


def test_steer_nested_in_sampling_is_not_recognized(qwen4):
    adapter = make_adapter(qwen4)
    with pytest.raises(ContractError) as exc:
        adapter.apply_steer_field({"sampling": {"steer": basic_steer()}})
    assert exc.value.status == 400


def test_extract_steer_requires_mapping():
    with pytest.raises(ContractError):
        extract_steer(["not", "a", "mapping"])
    assert extract_steer({"steer": None}) is None


def test_steer_must_be_object_or_null(qwen4):
    adapter = make_adapter(qwen4)
    with pytest.raises(ContractError):
        adapter.apply_steer_field(body(enabled=True))


def test_steer_null_is_identity(qwen4):
    adapter = make_adapter(qwen4)
    result = adapter.apply_steer_field(body())

    assert result.applied is False
    assert result.spec.enabled is False
    assert result.spec.n_units == 0
    assert result.spec.kappa == 0.0
    assert result.spec.epsilon == [0.05, 0.07]
    assert result.ack == {
        "applied": False,
        "units": 0,
        "layers": 0,
        "kappa": 0.0,
        "dir_registry_sha256": dir_registry_sha256(adapter.registry),
        "device_flag": False,
    }
    assert result.audit["coeff_source"] == "decider"
    assert result.audit["degraded"] is False


def test_steer_enabled_false_with_layers_is_leniently_ignored(qwen4):
    adapter = make_adapter(qwen4)
    steer = {"enabled": False, "layers": [{"layer": 32, "dirs": ["valence_pos"]}]}
    parsed = adapter.parse({"steer": steer})
    assert parsed.enabled is False
    assert parsed.layers == []
    assert parsed.ignored_layers is True

    result = adapter.apply(parsed)
    assert result.applied is False
    assert result.audit["ignored_layers"] is True


def test_steer_enabled_must_be_bool(qwen4):
    adapter = make_adapter(qwen4)
    with pytest.raises(ContractError):
        adapter.apply_steer_field(body(enabled="true", layers=[]))


# ---------------------------------------------------------- 系数类字段（三层查）
@pytest.mark.parametrize("field", FORBIDDEN_STEER_FIELDS)
def test_forbidden_field_at_steer_top_level_is_400(qwen4, field):
    adapter = make_adapter(qwen4)
    steer = basic_steer(**{field: 0.5})
    with pytest.raises(ContractError) as exc:
        adapter.apply_steer_field({"steer": steer})
    assert exc.value.status == 400
    assert field in exc.value.message


@pytest.mark.parametrize("field", FORBIDDEN_STEER_FIELDS)
def test_forbidden_field_in_dirs_is_400(qwen4, field):
    adapter = make_adapter(qwen4)
    steer = basic_steer(
        layers=[{"layer": 32, "dirs": [{"id": "valence_pos", field: 1.0}]}]
    )
    with pytest.raises(ContractError) as exc:
        adapter.apply_steer_field({"steer": steer})
    assert exc.value.status == 400
    assert field in exc.value.message


@pytest.mark.parametrize("field", ["mode", "k_add", "opposite", "opposite_id", "alpha_norm"])
def test_forbidden_field_in_layer_entry_is_400(qwen4, field):
    adapter = make_adapter(qwen4)
    steer = basic_steer(
        layers=[{"layer": 32, "dirs": ["valence_pos"], field: 1.0}]
    )
    with pytest.raises(ContractError):
        adapter.apply_steer_field({"steer": steer})


# ------------------------------------------------------------------- layers 形态
def test_enabled_requires_non_empty_layers(qwen4):
    adapter = make_adapter(qwen4)
    for layers in ([], None):
        with pytest.raises(ContractError):
            adapter.apply_steer_field({"steer": basic_steer(layers=layers)})


def test_layer_out_of_injectable_range_is_400(qwen4):
    adapter = make_adapter(qwen4)
    for layer in (0, qwen4.num_layers, -1):
        steer = basic_steer(layers=[{"layer": layer, "dirs": ["valence_pos"]}])
        with pytest.raises(ContractError):
            adapter.apply_steer_field({"steer": steer})


def test_unknown_dir_is_400(qwen4):
    adapter = make_adapter(qwen4)
    steer = basic_steer(layers=[{"layer": 32, "dirs": ["nope"]}])
    with pytest.raises(ContractError) as exc:
        adapter.apply_steer_field({"steer": steer})
    assert "nope" in exc.value.message


def test_duplicate_layer_and_dir_are_merged(qwen4):
    adapter = make_adapter(qwen4)
    steer = basic_steer(
        layers=[
            {"layer": 32, "dirs": [{"id": "valence_pos"}]},
            {"layer": 32, "dirs": ["valence_pos"]},
        ]
    )
    parsed = adapter.parse({"steer": steer})
    assert len(parsed.layers) == 1
    assert parsed.layer_ids == [32]

    result = adapter.apply(parsed, coeffs=COEFFS)
    assert result.applied is True
    assert result.spec.n_units == 2          # independent 对 → A + derived B


def test_duplicate_dir_with_conflicting_override_is_400(qwen4):
    adapter = make_adapter(qwen4, debug_mode=True)
    steer = basic_steer(
        layers=[
            {"layer": 32, "dirs": [{"id": "valence_pos",
                                    "coeff_override": {"alpha_norm": 0.01, "g_raw": 1.2}}]},
            {"layer": 32, "dirs": [{"id": "valence_pos",
                                    "coeff_override": {"alpha_norm": 0.02, "g_raw": 1.2}}]},
        ]
    )
    with pytest.raises(ContractError):
        adapter.parse({"steer": steer})


def test_invalid_layer_group_is_400(qwen4):
    adapter = make_adapter(qwen4)
    steer = basic_steer(layers=[{"layer": 32, "layer_group": "FOO", "dirs": ["valence_pos"]}])
    with pytest.raises(ContractError):
        adapter.apply_steer_field({"steer": steer})


def test_layer_group_is_hint_and_resolved_from_profile(qwen4):
    adapter = make_adapter(qwen4)
    steer = basic_steer(
        layers=[{"layer": 32, "layer_group": "QSA", "dirs": ["valence_pos"]}]
    )
    parsed = adapter.parse({"steer": steer})
    assert parsed.layers[0]["layer_group_requested"] == "QSA"

    result = adapter.apply(parsed, coeffs=COEFFS)
    assert qwen4.group_of(32) is LayerGroup.GDN
    assert result.audit["layer_group_requested"] == {"32": "QSA"}
    assert result.audit["layer_group_resolved"] == {"32": "GDN"}
    assert result.compiled.units[0].layer_group == int(LayerGroup.GDN)
    # ε 按 group_resolved 取（GDN 档）
    assert result.spec.epsilon[result.compiled.units[0].layer_group] == 0.05


# ---------------------------------------------------------------- debug 覆盖通道
def test_coeff_override_rejected_on_standard_endpoint(qwen4):
    adapter = make_adapter(qwen4)          # debug_mode=False
    steer = basic_steer(
        layers=[{"layer": 32, "dirs": [{"id": "valence_pos",
                                        "coeff_override": {"alpha_norm": 0.01, "g_raw": 1.2}}]}]
    )
    with pytest.raises(ContractError) as exc:
        adapter.apply_steer_field({"steer": steer})
    assert exc.value.status == 400
    assert "coeff_override" in exc.value.message


def test_debug_override_applies_and_defaults_kappa_to_one(qwen4):
    adapter = make_adapter(qwen4, debug_mode=True)
    steer = basic_steer(
        layers=[{"layer": 32, "dirs": [{"id": "valence_pos",
                                        "coeff_override": {"alpha_norm": 0.012, "g_raw": 1.22}}]}]
    )
    result = adapter.apply_steer_field(steer, nested=False)

    assert result.applied is True
    assert result.ack["kappa"] == DEFAULT_OVERRIDE_KAPPA == 1.0
    assert result.audit["coeff_source"] == "debug_override"
    assert result.audit["override_kappa"] == 1.0
    assert result.audit["debug"] is True
    primary = next(u for u in result.compiled.units if u.unit_role == int(UnitRole.PRIMARY))
    assert primary.g == pytest.approx(1.22, rel=1e-6)


def test_debug_override_kappa_is_echoed_and_applied(qwen4):
    adapter = make_adapter(qwen4, debug_mode=True)
    steer = basic_steer(
        layers=[{"layer": 32, "dirs": [{"id": "valence_pos",
                                        "coeff_override": {"alpha_norm": 0.012, "g_raw": 2.0,
                                                           "kappa": 0.5}}]}]
    )
    result = adapter.apply_steer_field(steer, nested=False)
    assert result.ack["kappa"] == 0.5
    assert result.audit["override_kappa"] == 0.5
    primary = next(u for u in result.compiled.units if u.unit_role == int(UnitRole.PRIMARY))
    assert primary.g == pytest.approx(1.5, rel=1e-6)          # 1 + 0.5·(2.0−1)


def test_debug_override_kappa_out_of_range_is_400(qwen4):
    adapter = make_adapter(qwen4, debug_mode=True)
    steer = basic_steer(
        layers=[{"layer": 32, "dirs": [{"id": "valence_pos",
                                        "coeff_override": {"alpha_norm": 0.012, "g_raw": 2.0,
                                                           "kappa": 1.5}}]}]
    )
    with pytest.raises(ContractError):
        adapter.apply_steer_field(steer, nested=False)


def test_debug_override_still_forbids_mode_and_k_add(qwen4):
    adapter = make_adapter(qwen4, debug_mode=True)
    steer = basic_steer(
        layers=[{"layer": 32, "dirs": [{"id": "valence_pos",
                                        "coeff_override": {"alpha_norm": 0.012, "g_raw": 2.0}}]}],
        k_add=2.0,
    )
    with pytest.raises(ContractError):
        adapter.apply_steer_field(steer, nested=False)


# ------------------------------------------------------------------------ 降级
def test_missing_coeffs_degrades_without_raising(qwen4):
    adapter = make_adapter(qwen4)
    result = adapter.apply(adapter.parse({"steer": basic_steer()}))

    assert result.applied is False
    assert result.degraded is True
    assert result.reason == "coeffs_unavailable"
    assert result.spec.enabled is False
    assert result.spec.n_units == 0
    assert result.ack["device_flag"] is False
    assert result.audit["degraded"] is True
    assert result.audit["degrade_reason"] == "coeffs_unavailable"
    assert result.audit["coeff_source"] == "decider"


def test_partial_coeffs_degrade(qwen4):
    adapter = make_adapter(qwen4)
    steer = basic_steer(
        layers=[{"layer": 32, "dirs": ["valence_pos", "calm"]}],
    )
    result = adapter.apply(adapter.parse({"steer": steer}), coeffs=COEFFS)
    assert result.applied is False
    assert result.reason == "coeffs_unavailable"


def test_explicit_coeff_source_other_than_decider_is_400(qwen4):
    adapter = make_adapter(qwen4)
    with pytest.raises(ContractError):
        adapter.apply(
            adapter.parse({"steer": basic_steer()}),
            coeffs={"source": "client", "kappa": 1.0, "dirs": {}},
        )


def test_identity_helper_is_not_applied(qwen4):
    adapter = make_adapter(qwen4)
    parsed = adapter.parse({"steer": basic_steer()})
    result = adapter.identity(parsed, reason="session_degraded")
    assert result.applied is False
    assert result.degraded is True
    assert result.audit["degrade_reason"] == "session_degraded"


# ------------------------------------------------------------------------ 正常链路
def test_apply_with_decider_coeffs(qwen4):
    adapter = make_adapter(qwen4)
    result = adapter.apply(adapter.parse({"steer": basic_steer()}), coeffs=COEFFS)

    assert result.applied is True
    assert result.degraded is False
    assert result.spec.enabled is True
    assert result.spec.kappa == 0.8
    assert result.spec.agent_id == 1
    assert result.spec.request_id == 88421
    assert result.spec.rules_version == 0
    assert result.spec.preset_version == 12
    assert result.ack == {
        "applied": True,
        "units": 2,
        "layers": 1,
        "kappa": 0.8,
        "dir_registry_sha256": dir_registry_sha256(adapter.registry),
        "device_flag": True,
    }
    assert result.audit["coeff_source"] == "decider"
    assert result.audit["override_kappa"] is None
    assert result.audit["steer_ack"] == result.ack
    assert result.audit["dir_registry_sha256"] == dir_registry_sha256(adapter.registry)
    assert len(result.audit["mapping_GA_sha256"]) == 64
    assert result.compiled is not None
    assert len(result.compiled.units) == 2


def test_flat_coeffs_default_kappa_is_one(qwen4):
    adapter = make_adapter(qwen4)
    result = adapter.apply(
        adapter.parse({"steer": basic_steer()}),
        coeffs={"valence_pos": {"alpha_norm": 0.012, "g_raw": 2.0}},
    )
    assert result.applied is True
    assert result.ack["kappa"] == 1.0


def test_preset_version_mismatch_is_400(qwen4):
    adapter = make_adapter(qwen4)
    steer = basic_steer(preset_version=99)
    with pytest.raises(ContractError):
        adapter.apply(adapter.parse({"steer": steer}), coeffs=COEFFS)
