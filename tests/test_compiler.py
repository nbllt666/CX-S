"""SteerCompiler（Step 0–6）契约：单元展开、clamp 档、write_weight、A1–A4、审计。"""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from cx_steer.compiler import CompileRequest, DirCoeff, LayerDirs, SteerCompiler
from cx_steer.errors import ContractError
from cx_steer.ids import load_pairs
from cx_steer.scalar import compose_step
from cx_steer.types import CalibData, CalibLayer, LayerGroup, PairMode, Preset, UnitRole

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

COEFFS = {
    "valence_pos": {"alpha_norm": 0.012, "g_raw": 2.0},
    "valence_neg": {"alpha_norm": -0.02, "g_raw": 0.5},
    "calm": {"alpha_norm": 0.03, "g_raw": 1.5},
    "tense": {"alpha_norm": -0.03, "g_raw": 0.5},
}

PRESET = Preset(name="test", version=12, k_add=1.0, epsilon_gdn=0.05, epsilon_qsa=0.07)


def make_calib(
    profile,
    *,
    write_stats: bool = True,
    tau_gdn: float = 0.7,
    tau_qsa: float = 1.3,
    sigma: float = 0.5,
    p_bar: float = 0.1,
    h_norm: float = 2.0,
) -> CalibData:
    def stats(_layer: int):
        if not write_stats:
            return None
        streams = profile.n_streams
        if streams == 1:
            return {"w0": 1.0}
        return {f"w{i}": float(streams - i) for i in range(streams)}   # 4,3,2,1

    layers = {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=p_bar,
            h_norm=h_norm,
            sigma=sigma,
            write_gate_stats=stats(layer),
        )
        for layer in range(profile.num_layers)
    }
    return CalibData(layers=layers, tau_gdn=tau_gdn, tau_qsa=tau_qsa)


def make_compiler(profile, *, compat_path: str = "A", write_stats: bool = True, pairs=None):
    return SteerCompiler(
        profile,
        load_pairs(pairs or PAIRS),
        make_calib(profile, write_stats=write_stats),
        PRESET,
        SimpleNamespace(projection_path=compat_path),
    )


def compile_req(compiler, layers, coeffs=None, kappa=1.0, source="decider", **kwargs):
    request = CompileRequest(
        layers=layers,
        coeffs=coeffs if coeffs is not None else COEFFS,
        kappa=kappa,
        source=source,
    )
    return compiler.compile(
        request, request_id=88421, agent_id=1, rules_version=7, **kwargs
    )


# ------------------------------------------------------------------ 单元展开
def test_independent_pair_generates_two_units(qwen4):
    compiler = make_compiler(qwen4)
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)

    assert out.spec.n_units == 2
    a, b = out.units
    assert a.layer == b.layer == 32
    assert a.dir_slot == compiler.registry.slot("valence_pos")
    assert b.dir_slot == compiler.registry.slot("valence_neg")
    assert a.unit_role == int(UnitRole.PRIMARY) and b.unit_role == int(UnitRole.DERIVED_OPPOSITE)
    assert a.pair_mode == b.pair_mode == int(PairMode.INDEPENDENT)
    assert a.opp_unit_index == 1 and b.opp_unit_index == 0

    # Step 1/2：g_a = 1 + κ(g_raw−1)、α_a = κ·α_norm·h_norm
    assert a.g == pytest.approx(1.8, rel=1e-6)
    assert a.alpha_abs == pytest.approx(0.8 * 0.012 * 2.0, rel=1e-6)

    # derived B：A3 / A4 + NaN 哨兵
    assert a.g * b.g == pytest.approx(1.0, abs=1e-6)
    assert b.alpha_abs == pytest.approx(-PRESET.k_add * a.alpha_abs, rel=1e-6)
    assert math.isnan(b.g_raw)
    assert b.to_audit()["g_raw"] is None
    assert out.audit["units"][1]["g_raw"] is None

    # 双侧有限、bit0=0
    assert a.flags & 0b1 == 0 and b.flags & 0b1 == 0
    assert a.clamp_side == b.clamp_side == "both"
    assert a.clamp_lo == pytest.approx(0.1 - 1.5, abs=1e-6)
    assert a.clamp_hi == pytest.approx(0.1 + 1.5, abs=1e-6)

    # 审计只记 primary 的 alpha_norm/g_raw
    assert set(out.audit["alpha_norm_set"]) == {"valence_pos"}
    assert set(out.audit["g_raw_set"]) == {"valence_pos"}


def test_k_add_comes_from_preset(qwen4):
    preset = Preset(name="k_add_test", version=2, k_add=1.5)
    compiler = SteerCompiler(
        qwen4, load_pairs(PAIRS), make_calib(qwen4), preset, SimpleNamespace(projection_path="A")
    )
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)
    a, b = out.units
    assert b.alpha_abs == pytest.approx(-1.5 * a.alpha_abs, rel=1e-6)


def test_pair_both_sides_same_layer_produces_single_pair(qwen4):
    compiler = make_compiler(qwen4)
    out = compile_req(
        compiler,
        [{"layer": 32, "dirs": ["valence_pos", "valence_neg"]}],
        kappa=0.8,
    )
    assert out.spec.n_units == 2
    assert out.units[0].dir_id == "valence_pos"
    assert out.units[1].dir_id == "valence_neg"
    assert out.units[1].unit_role == int(UnitRole.DERIVED_OPPOSITE)


def test_unpaired_direction_is_single_primary(qwen4):
    pairs = dict(PAIRS, slots={"focus": 5})
    compiler = make_compiler(qwen4, pairs=pairs)
    out = compile_req(
        compiler,
        [{"layer": 32, "dirs": ["focus"]}],
        coeffs={"focus": {"alpha_norm": 0.01, "g_raw": 1.2}},
    )
    unit, = out.units
    assert unit.unit_role == int(UnitRole.PRIMARY)
    assert unit.opp_unit_index == -1
    assert unit.dir_slot == 5
    assert unit.clamp_side == "both"
    assert unit.flags & 0b1 == 0


# ---------------------------------------------------------------- bipolar 档
def _bipolar_out(qwen4, g_raw: float):
    compiler = make_compiler(qwen4)
    return compile_req(
        compiler,
        [{"layer": 32, "dirs": ["calm"]}],
        coeffs={"calm": {"alpha_norm": 0.03, "g_raw": g_raw}},
        kappa=1.0,
    )


def test_bipolar_gain_above_one_is_neg_finite(qwen4):
    out = _bipolar_out(qwen4, 1.5)
    unit, = out.units
    assert unit.pair_mode == int(PairMode.BIPOLAR)
    assert unit.unit_role == int(UnitRole.PRIMARY)
    assert unit.opp_unit_index == -1
    assert unit.g == pytest.approx(1.5, rel=1e-6)
    assert math.isfinite(unit.clamp_lo) and unit.clamp_hi == math.inf
    assert unit.flags & 0b1 == 1
    assert unit.clamp_side == "neg_finite"


def test_bipolar_gain_below_one_is_pos_finite(qwen4):
    out = _bipolar_out(qwen4, 0.5)
    unit, = out.units
    assert math.isinf(unit.clamp_lo) and unit.clamp_lo < 0
    assert math.isfinite(unit.clamp_hi)
    assert unit.flags & 0b1 == 1
    assert unit.clamp_side == "pos_finite"


def test_bipolar_gain_equal_one_is_both_finite(qwen4):
    out = _bipolar_out(qwen4, 1.0)
    unit, = out.units
    assert unit.g == 1.0
    assert math.isfinite(unit.clamp_lo) and math.isfinite(unit.clamp_hi)
    assert unit.flags & 0b1 == 0
    assert unit.clamp_side == "both"
    # 支①：g_raw=1 且 κ>0 → α 侧仍生效（仅 gain 侧恒等）
    assert unit.alpha_abs != 0.0
    assert out.audit["g_a_branch"]["calm"] == "one"


# ---------------------------------------------------------------- κ = 0 恒等
def test_kappa_zero_is_full_identity(qwen4):
    compiler = make_compiler(qwen4)
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.0)

    assert out.spec.kappa == 0.0
    for unit in out.units:
        assert unit.g == 1.0
        assert unit.alpha_abs == 0.0
        result = compose_step(
            unit.p_bar,
            unit.p_bar,
            unit.inv_sigma,
            unit.alpha_abs,
            unit.g,
            unit.clamp_lo,
            unit.clamp_hi,
        )
        assert result.dp_eff == 0.0
        assert result.p_pre == unit.p_bar
    assert out.audit["g_a_branch"]["valence_pos"] == "identity"


# ------------------------------------------------------- Step 0 层组权威解析
def test_group_resolved_overrides_request(qwen4):
    compiler = make_compiler(qwen4)
    out = compile_req(
        compiler,
        [{"layer": 32, "layer_group": "QSA", "dirs": ["valence_pos"]}],
        kappa=0.8,
    )
    assert qwen4.group_of(32) is LayerGroup.GDN
    assert out.units[0].layer_group == int(LayerGroup.GDN)
    assert out.audit["layer_group_requested"] == {"32": "QSA"}
    assert out.audit["layer_group_resolved"] == {"32": "GDN"}
    # pair 声明（QSA）只作审计对照
    assert out.audit["pair_declared_group"] == {"valence_pair": "QSA"}
    # ε 按 group_resolved 取（GDN = 首项）
    assert out.spec.epsilon == [PRESET.epsilon_gdn, PRESET.epsilon_qsa]
    assert out.spec.epsilon[out.units[0].layer_group] == PRESET.epsilon_gdn

    out_qsa = compile_req(
        compiler, [{"layer": 31, "dirs": ["valence_pos"]}], kappa=0.8
    )
    assert out_qsa.units[0].layer_group == int(LayerGroup.QSA)
    assert out_qsa.audit["layer_group_resolved"] == {"31": "QSA"}


# ------------------------------------------------------------- Step 4/5 表
def test_write_weight_per_unit_sums_to_one(qwen4):
    compiler = make_compiler(qwen4)
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)

    assert "write_weight_fallback" not in out.audit
    for unit in out.units:
        assert len(unit.write_weight) == qwen4.n_streams
        assert sum(unit.write_weight) == pytest.approx(1.0, abs=1e-6)
        assert all(v >= 0.0 for v in unit.write_weight)
        assert unit.write_weight == pytest.approx((0.4, 0.3, 0.2, 0.1))


def test_write_weight_missing_stats_falls_back_to_uniform(qwen4):
    compiler = make_compiler(qwen4, write_stats=False)
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)

    for unit in out.units:
        assert unit.write_weight == pytest.approx((0.25, 0.25, 0.25, 0.25))
    assert out.audit["write_weight_fallback"]["mode"] == "uniform"
    assert out.audit["write_weight_fallback"]["layers"] == [32]


def _calib_with_stats(profile, stats) -> CalibData:
    layers = {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=0.1,
            h_norm=2.0,
            sigma=0.5,
            write_gate_stats=stats,
        )
        for layer in range(profile.num_layers)
    }
    return CalibData(layers=layers, tau_gdn=0.7, tau_qsa=1.3)


def test_write_weight_list_form_is_normalized(qwen4):
    calib = _calib_with_stats(qwen4, {"write_weight": [2.0, 2.0, 1.0, 0.0]})
    compiler = SteerCompiler(
        qwen4, load_pairs(PAIRS), calib, PRESET, SimpleNamespace(projection_path="A")
    )
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)

    for unit in out.units:
        assert unit.write_weight == pytest.approx((0.4, 0.4, 0.2, 0.0))
        assert sum(unit.write_weight) == pytest.approx(1.0, abs=1e-6)
    assert "write_weight_fallback" not in out.audit


def test_write_weight_negative_stats_rejected(qwen4):
    calib = _calib_with_stats(qwen4, {"w0": 2.0, "w1": 1.0, "w2": -1.0, "w3": 0.0})
    compiler = SteerCompiler(
        qwen4, load_pairs(PAIRS), calib, PRESET, SimpleNamespace(projection_path="A")
    )
    with pytest.raises(ContractError):
        compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)


def test_omega_tilde_layer_empty_rows_are_uniform(qwen4):
    compiler = make_compiler(qwen4)
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)

    assert len(out.omega_tilde_layer) == qwen4.num_layers
    assert out.omega_tilde_layer[0] == pytest.approx([0.25] * 4)
    assert out.omega_tilde_layer[31] == pytest.approx([0.25] * 4)
    assert out.omega_tilde_layer[32] == pytest.approx([0.4, 0.3, 0.2, 0.1])
    for row in out.omega_tilde_layer:
        assert len(row) == qwen4.n_streams
        assert sum(row) == pytest.approx(1.0, abs=1e-5)
        assert all(v >= 0.0 for v in row)


def test_tau_layer_filled_per_layer_group(qwen4):
    compiler = make_compiler(qwen4)
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)

    assert len(out.tau_layer) == qwen4.num_layers
    assert out.tau_layer[0] == pytest.approx(0.7)      # layer 0 属 GDN
    assert out.tau_layer[32] == pytest.approx(0.7)     # GDN
    assert out.tau_layer[31] == pytest.approx(1.3)     # QSA
    for layer, tau in enumerate(out.tau_layer):
        expected = 0.7 if qwen4.group_of(layer) is LayerGroup.GDN else 1.3
        assert tau == pytest.approx(expected)


def test_single_stream_profile_degrades_to_one(qwen36):
    compiler = make_compiler(qwen36)
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)

    assert qwen36.n_streams == 1
    assert out.units[0].write_weight == (1.0,)
    for row in out.omega_tilde_layer:
        assert row == [1.0]


def test_b_uniform_projection_path_sets_bit1(qwen4):
    compiler = make_compiler(qwen4, compat_path="B_uniform")
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)

    for unit in out.units:
        assert unit.flags & 0b10 == 0b10
        assert unit.path_b is True
        assert unit.write_weight == pytest.approx((0.25, 0.25, 0.25, 0.25))
    # B_uniform 是配置口径，不是「缺失降级」
    assert "write_weight_fallback" not in out.audit

    compiler_b = make_compiler(qwen4, compat_path="B_write_weight")
    out_b = compile_req(compiler_b, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)
    assert out_b.units[0].path_b is True
    assert out_b.units[0].write_weight == pytest.approx((0.4, 0.3, 0.2, 0.1))


# ---------------------------------------------------------------- Step 6 A1–A4
def test_assertion_failure_on_debug_override(qwen4):
    compiler = make_compiler(qwen4)
    broken = {"valence_pos": {"alpha_norm": float("nan"), "g_raw": 2.0}}
    with pytest.raises(ContractError) as exc:
        compile_req(
            compiler,
            [{"layer": 32, "dirs": ["valence_pos"]}],
            coeffs=broken,
            kappa=0.8,
            source="debug_override",
        )
    assert exc.value.code == "assertion_failed"

    # A1 也可被非有限 g_raw 破坏
    broken_g = {"valence_pos": {"alpha_norm": 0.012, "g_raw": float("inf")}}
    with pytest.raises(ContractError) as exc:
        compile_req(
            compiler,
            [{"layer": 32, "dirs": ["valence_pos"]}],
            coeffs=broken_g,
            kappa=0.8,
            source="debug_override",
        )
    assert exc.value.code == "assertion_failed"


def test_decider_source_rejects_non_finite_coeffs(qwen4):
    compiler = make_compiler(qwen4)
    with pytest.raises(ContractError) as exc:
        compile_req(
            compiler,
            [{"layer": 32, "dirs": ["valence_pos"]}],
            coeffs={"valence_pos": {"alpha_norm": float("nan"), "g_raw": 2.0}},
        )
    assert exc.value.code == "contract_error"


def test_tau_layer_rejects_negative_calibration(qwen4):
    compiler = SteerCompiler(
        qwen4,
        load_pairs(PAIRS),
        make_calib(qwen4, tau_qsa=-0.1),
        PRESET,
        SimpleNamespace(projection_path="A"),
    )
    with pytest.raises(ContractError) as exc:
        compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)
    assert exc.value.code == "assertion_failed"


# ------------------------------------------------------------ 契约类错误场景
@pytest.mark.parametrize(
    "layers,coeffs",
    [
        pytest.param([{"layer": 32, "dirs": ["nope"]}], None, id="unknown-dir"),
        pytest.param(
            [{"layer": 32, "dirs": ["valence_pos", "valence_pos"]}], None, id="duplicate-dir"
        ),
        pytest.param([{"layer": 0, "dirs": ["valence_pos"]}], None, id="layer-zero"),
        pytest.param([{"layer": 40, "dirs": ["valence_pos"]}], None, id="layer-oob"),
        pytest.param(
            [{"layer": 32, "dirs": ["calm", "tense"]}], None, id="bipolar-both-sides"
        ),
        pytest.param(
            [
                {"layer": 30, "dirs": ["valence_pos"]},
                {"layer": 32, "dirs": ["valence_neg"]},
            ],
            None,
            id="independent-cross-layer",
        ),
        pytest.param(
            [{"layer": 32, "dirs": ["valence_pos"]}],
            {"valence_neg": {"alpha_norm": 0.1, "g_raw": 1.0}},
            id="missing-coeffs",
        ),
    ],
)
def test_contract_error_cases(qwen4, layers, coeffs):
    compiler = make_compiler(qwen4)
    with pytest.raises(ContractError):
        compile_req(compiler, layers, coeffs=coeffs, kappa=0.8)


def test_kappa_out_of_range_rejected(qwen4):
    compiler = make_compiler(qwen4)
    for bad in (-0.1, 1.2, float("nan")):
        with pytest.raises(ContractError):
            compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=bad)


def test_unknown_source_rejected(qwen4):
    compiler = make_compiler(qwen4)
    with pytest.raises(ContractError):
        compile_req(
            compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8, source="client"
        )


def test_max_units_enforced(qwen4):
    compiler = make_compiler(qwen4)
    ok_layers = [{"layer": layer, "dirs": ["valence_pos"]} for layer in range(1, 33)]
    out = compile_req(compiler, ok_layers, kappa=0.8)
    assert out.spec.n_units == 64
    assert len(out.units) == 64

    too_many = [{"layer": layer, "dirs": ["valence_pos"]} for layer in range(1, 34)]
    with pytest.raises(ContractError) as exc:
        compile_req(compiler, too_many, kappa=0.8)
    # D1：超限必须带稳定错误码，供服务层区分"请求可修正"与"服务端断言失败"
    assert exc.value.status == 422
    assert exc.value.code == "units_exceeded"
    assert "max_units=64" in str(exc.value)


# ------------------------------------------------------------------- spec/审计
def test_spec_and_audit_fields(qwen4):
    compiler = make_compiler(qwen4)
    axis = [[0.0] * qwen4.hidden_size for _ in range(qwen4.num_layers)]
    out = compile_req(
        compiler,
        [{"layer": 32, "dirs": ["valence_pos"]}],
        kappa=0.8,
        axis_table=axis,
    )

    spec = out.spec
    assert spec.request_id == 88421
    assert spec.agent_id == 1
    assert spec.rules_version == 7
    assert spec.preset_version == PRESET.version
    assert spec.enabled is True
    assert spec.n_units == len(out.units) == 2
    assert spec.kappa == 0.8
    assert spec.epsilon == [PRESET.epsilon_gdn, PRESET.epsilon_qsa]

    assert out.assistant_axis is axis
    assert compile_req(
        compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8
    ).assistant_axis is None

    audit = out.audit
    assert audit["coeff_source"] == "decider"
    assert audit["raw"]["kappa"] == 0.8
    assert set(audit["units"][0]) >= {
        "layer",
        "dir_slot",
        "dir_id",
        "layer_group",
        "unit_role",
        "alpha_abs",
        "g",
        "g_raw",
        "p_bar",
        "inv_sigma",
        "clamp_lo",
        "clamp_hi",
        "write_weight",
        "flags",
        "pair_mode",
        "opp_unit_index",
        "clamp_side",
    }
    assert audit["units"][0]["clamp_side"] == "both"
    assert audit["g_a_branch"]["valence_pos"] is None


def test_debug_override_source_recorded(qwen4):
    compiler = make_compiler(qwen4)
    out = compile_req(
        compiler,
        [{"layer": 32, "dirs": ["valence_pos"]}],
        kappa=0.8,
        source="debug_override",
    )
    assert out.audit["coeff_source"] == "debug_override"


def test_compiled_steer_units_at(qwen4):
    compiler = make_compiler(qwen4)
    out = compile_req(compiler, [{"layer": 32, "dirs": ["valence_pos"]}], kappa=0.8)
    assert [u.layer for u in out.units_at(32)] == [32, 32]
    assert out.units_at(31) == []


def test_layers_are_sorted_and_coerced_from_objects(qwen4):
    compiler = make_compiler(qwen4)
    request = CompileRequest(
        layers=[
            LayerDirs(layer=33, dirs=("valence_pos",)),
            LayerDirs(layer=30, dirs=("valence_pos",), layer_group="QSA"),
        ],
        coeffs={k: DirCoeff(alpha_norm=v["alpha_norm"], g_raw=v["g_raw"]) for k, v in COEFFS.items()},
        kappa=0.8,
    )
    out = compiler.compile(request, request_id=1, agent_id=2, rules_version=3)
    assert [u.layer for u in out.units] == [30, 30, 33, 33]
    assert out.audit["layer_group_requested"] == {"30": "QSA", "33": None}
