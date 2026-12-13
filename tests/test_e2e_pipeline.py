"""端到端真链路集成测试（Task 9）：不 mock 核心数学，全链路真跑。

链路：
`profiles` → `pairs(load_pairs)` → `calib(合成层标定 + calibrate_tau + build_calib_json)`
→ `compat(build_compat + validate_compat)` → `compiler.compile`（independent 对 +
bipolar 单轴三档：`g_a>1` / `<1` / `==1`）→ `step8.apply_step8`（编译器产出的 units 与
`write_weight`、确定性随机方向向量与 `H`）→ `audit(clamp_hit_counts + d_offsets +
build_audit_row + dump_audit_jsonl)` → 由编译器 units 反推 probe →
`replay.run_replay`（17 字段）→ `a9b_stats`。

参数化 qwen4（`n_streams=4`）与 qwen3.6（`n_streams=1`）；整条链路不导入 `build/`
产物、不触碰 CUDA。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from cx_steer.audit import (
    AUDIT_FIELDS,
    build_audit_row,
    clamp_hit_counts,
    check_ttft_breakdown,
    d_offsets,
    dump_audit_jsonl,
)
from cx_steer.calib import build_calib_json, calibrate_tau, validate_calib
from cx_steer.compat import (
    build_compat,
    compute_compat_self_sha256,
    compute_omega_tilde_layer_sha256,
    validate_compat,
)
from cx_steer.compiler import CompileRequest, SteerCompiler
from cx_steer.ids import dir_registry_sha256, load_pairs
from cx_steer.presets import default_mapping_ga, first_preset, load_presets, mapping_ga_sha256
from cx_steer.probe import (
    CONTROL_TAG,
    DAMPED_TAG,
    ProbeRound,
    ProbeSet,
    load_activations,
)
from cx_steer.replay import run_replay
from cx_steer.scalar import compose_step, f32_bits
from cx_steer.step8 import A10_TOL, Step8Input, apply_step8
from cx_steer.types import CalibData, CalibLayer, ReplayRow

ROOT = Path(__file__).resolve().parents[1]
CX_STEER = ROOT / "cx_steer"

SEED = 20261205
KAPPA = 0.8

INDEPENDENT_LAYER = 31          # full attention（QSA 组）
GAIN_UP_LAYER = 30              # bipolar、g_a>1 → neg_finite
GAIN_DOWN_LAYER = 28            # bipolar、g_a<1 → pos_finite
GAIN_ONE_LAYER = 27             # bipolar、g_a==1 → both

STEP8_TOKENS = 3
STEP8_DEVS = (1.5, 0.0, -1.5)   # 相对 p̄ 的 p_dev 偏差（±3σ）
AUDIT_DEVS = (-1.5, 0.0, 1.5)

REPLAY_TOKENS = 20

PAIRS = {
    "valence_pair": {
        "a": "valence_pos",
        "b": "valence_neg",
        "cos": -0.42,
        "mode": "independent",
        "layer_group": "QSA",
    },
    "up_pair": {
        "a": "gain_up",
        "b": "gain_up_neg",
        "cos": -0.98,
        "mode": "bipolar",
        "layer_group": "GDN",
    },
    "down_pair": {
        "a": "gain_down",
        "b": "gain_down_neg",
        "cos": -0.98,
        "mode": "bipolar",
    },
    "one_pair": {
        "a": "gain_one",
        "b": "gain_one_neg",
        "cos": -0.98,
        "mode": "bipolar",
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

#: 三档 g_a 各自需要不同的系数来源（coeffs 按 dir_id 取，不按层）
COEFFS = {
    "valence_pos": {"alpha_norm": 0.012, "g_raw": 2.0},
    "gain_up": {"alpha_norm": -0.7, "g_raw": 1.5},
    "gain_down": {"alpha_norm": 0.8, "g_raw": 0.5},
    "gain_one": {"alpha_norm": 0.05, "g_raw": 1.0},
}

COMPILE_LAYERS = [
    {"layer": INDEPENDENT_LAYER, "dirs": ["valence_pos"], "layer_group": "QSA"},
    {"layer": GAIN_UP_LAYER, "dirs": ["gain_up"], "layer_group": "GDN"},
    {"layer": GAIN_DOWN_LAYER, "dirs": ["gain_down"]},
    {"layer": GAIN_ONE_LAYER, "dirs": ["gain_one"]},
]

CHAT_TEMPLATE_SHA = hashlib.sha256(b"chatml-v1").hexdigest()

P_BAR = 0.1
SIGMA = 0.5
H_NORM = 2.0


# ---------------------------------------------------------------------------
# 合成件
# ---------------------------------------------------------------------------
def _write_stats(streams: int) -> dict[str, float]:
    if streams == 1:
        return {"w0": 1.0}
    return {f"w{i}": float(streams - i) for i in range(streams)}      # 4,3,2,1 → (0.4,0.3,0.2,0.1)


def _synthetic_layers(profile) -> dict[int, CalibLayer]:
    return {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=P_BAR,
            h_norm=H_NORM,
            sigma=SIGMA,
            write_gate_stats=_write_stats(profile.n_streams),
        )
        for layer in range(profile.num_layers)
    }


def _q_samples(n: int) -> list[float]:
    """p99 落在 ~0.05：让 Step 8 的 capping 分支在合成量级下真的被走到。"""
    return [0.02 + 0.0005 * i for i in range(n)]


# ---------------------------------------------------------------------------
# 全链路
# ---------------------------------------------------------------------------
def _run_pipeline(profile, out_dir: Path) -> SimpleNamespace:
    # ---- pairs ---------------------------------------------------------
    registry = load_pairs(PAIRS)
    dir_sha = dir_registry_sha256(registry)
    mapping_sha = mapping_ga_sha256(default_mapping_ga())

    # ---- calib ---------------------------------------------------------
    layers = _synthetic_layers(profile)
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        profile,
        {0: _q_samples(60), 1: _q_samples(40)},
        g_a_by_sample=[0.6, 1.0, 1.4, 2.0],
    )
    calib_json = build_calib_json(profile, layers, tau_gdn, tau_qsa, meta, meta_sha)
    validate_calib(profile, calib_json)

    # ---- compat --------------------------------------------------------
    rng = np.random.default_rng(SEED)
    axis_tensors = rng.standard_normal((profile.num_layers - 1, profile.hidden_size)) * 0.01
    compat = build_compat(
        profile,
        projection_path="A",
        chat_template_sha256=CHAT_TEMPLATE_SHA,
        dir_registry_sha256=dir_sha,
        mapping_GA_sha256=mapping_sha,
        axis_tensors=axis_tensors,
        tau_gdn=tau_gdn,
        tau_qsa=tau_qsa,
        tau_calib_meta_sha256=meta_sha,
    )
    validate_compat(
        compat,
        profile,
        dir_registry_sha256=dir_sha,
        mapping_GA_sha256=mapping_sha,
        axis_tensors=axis_tensors,
        tau_gdn=tau_gdn,
        tau_qsa=tau_qsa,
        tau_calib_meta_sha256=meta_sha,
    )

    # ---- compiler ------------------------------------------------------
    preset = first_preset(load_presets(PRESET_DOC))
    calib = CalibData(
        layers=layers,
        tau_gdn=tau_gdn,
        tau_qsa=tau_qsa,
        tau_calib_meta=dict(meta),
        tau_calib_meta_sha256=meta_sha,
    )
    compiler = SteerCompiler(profile, registry, calib, preset, compat)
    compiled = compiler.compile(
        CompileRequest(layers=COMPILE_LAYERS, coeffs=COEFFS, kappa=KAPPA, source="decider"),
        request_id=88421,
        agent_id=1,
        rules_version=7,
    )

    # ---- Step 8（真 units / 真 write_weight / 确定性随机向量与 H）-------
    layer_units = compiled.units_at(INDEPENDENT_LAYER)
    assert len(layer_units) == 2, "independent 对必须产出 2 个单元"
    dim = profile.hidden_size
    axis = rng.standard_normal(dim)
    axis /= float(np.linalg.norm(axis))
    near = axis + 0.2 * rng.standard_normal(dim)
    near /= float(np.linalg.norm(near))
    dir_vectors = {
        layer_units[0].dir_slot: axis,
        layer_units[1].dir_slot: near,
    }
    H = rng.standard_normal((STEP8_TOKENS, profile.n_streams, dim))
    p_dev = np.asarray(
        [[unit.p_bar + dev for unit in layer_units] for dev in STEP8_DEVS], dtype=np.float64
    )
    group = int(profile.group_of(INDEPENDENT_LAYER))
    step8_input = Step8Input(
        H=H,
        units=layer_units,
        dir_vectors=dir_vectors,
        p_dev=p_dev,
        assistant_axis=axis,
        omega_layer=np.asarray(compiled.omega_tilde_layer[INDEPENDENT_LAYER], dtype=np.float64),
        tau=float(compiled.tau_layer[INDEPENDENT_LAYER]),
        epsilon=float(compiled.spec.epsilon[group]),
        layer=INDEPENDENT_LAYER,
    )
    step8_result = apply_step8(step8_input)

    # ---- 审计 ----------------------------------------------------------
    records: list[dict] = []
    offset_rows: list[dict] = []
    for unit in compiled.units:
        for dev in AUDIT_DEVS:
            res = compose_step(
                unit.p_bar + dev,
                unit.p_bar,
                unit.inv_sigma,
                unit.alpha_abs,
                unit.g,
                unit.clamp_lo,
                unit.clamp_hi,
            )
            records.append(
                {"clamp_side": unit.clamp_side, "hit_lo": res.hit_lo, "hit_hi": res.hit_hi}
            )
            offset_rows.append(
                {"clamp_side": unit.clamp_side, "p_bar": unit.p_bar, "p_tgt": res.p_tgt}
            )
    hit_counts = clamp_hit_counts(records)
    d_offset = d_offsets(offset_rows)

    omega_sha = compute_omega_tilde_layer_sha256(compiled.omega_tilde_layer)
    audit_row = build_audit_row(
        ts=1770000000.0,
        request_id=compiled.spec.request_id,
        agent_id=compiled.spec.agent_id,
        preset_version=compiled.spec.preset_version,
        rules_version=compiled.spec.rules_version,
        compat_sha256=compat["sha256"],
        chat_template_sha256=compat["chat_template_sha256"],
        dir_registry_sha256=compat["dir_registry_sha256"],
        mapping_GA_sha256=compat["mapping_GA_sha256"],
        assistant_axis_sha256=compat["assistant_axis_sha256"],
        tau_gdn=tau_gdn,
        tau_qsa=tau_qsa,
        omega_tilde_layer_sha256=omega_sha,
        tau_calib_meta_sha256=compat["tau_calib_meta_sha256"],
        projection_path=compat["projection_path"],
        coeff_source=compiled.audit["coeff_source"],
        override_kappa=None,
        steer_ack={"applied": True, "units": compiled.spec.n_units, "kappa": KAPPA},
        kappa=KAPPA,
        alpha_norm_set=list(compiled.audit["alpha_norm_set"].values()),
        g_raw_set=list(compiled.audit["g_raw_set"].values()),
        inject_units=compiled.units,
        clamp_side="both",
        d_neg=d_offset["d_neg"],
        d_pos=d_offset["d_pos"],
        replay_ref={"sha256": "0" * 64},
        clamp_hit_neg=hit_counts["clamp_hit_neg"],
        clamp_hit_pos=hit_counts["clamp_hit_pos"],
        clamp_hit_both=hit_counts["clamp_hit_both"],
        clamp_hit_sat=hit_counts["clamp_hit_sat"],
        clamp_hit_pos_upper=hit_counts["clamp_hit_pos_upper"],
        epsilon_clamp_applied=True,
        epsilon_group="QSA",
        epsilon_scale_factor=float(step8_result.s.min()),
        epsilon_scale_triggered_count=int(np.sum(step8_result.s < 1.0)),
        audit_truncated=False,
        audit_overflow_tokens=0,
        graph="G_fast",
        ttft_breakdown_ms={"decider": 0.4, "first_decode": 24.6},
        ttft_breakdown_basis="critical",
        restore_calls=0,
        state_epoch=1,
        incremental_tokens=4,
        prefix_tokens_total=4,
    )
    audit_text = dump_audit_jsonl([audit_row])

    # ---- 由编译器 units 反推 probe → replay ----------------------------
    primary = layer_units[0]
    unit_key = f"L{primary.layer}#{primary.dir_slot}#0"
    probe_path = out_dir / "probe_set.json"
    act_path = out_dir / "probe_activations.jsonl"
    replay_path = out_dir / "replay_p_pre.jsonl"

    probe = ProbeSet(
        unit_key=unit_key,
        layer=primary.layer,
        dir_slot=primary.dir_slot,
        unit_role=0,
        alpha_abs=primary.alpha_abs,
        kappa=KAPPA,
        p_bar=primary.p_bar,
        inv_sigma=primary.inv_sigma,
        rounds={
            CONTROL_TAG: ProbeRound(CONTROL_TAG, 1.0),
            DAMPED_TAG: ProbeRound(DAMPED_TAG, 0.5),        # g_a = 1+0.8(0.5−1) = 0.6 ≤ g_scan_max
        },
        source_path=str(probe_path),
    )
    probe_path.write_text(
        json.dumps({"units": [probe.to_dict()]}, ensure_ascii=False), encoding="utf-8"
    )
    lines = [
        json.dumps(
            {
                "unit_key": unit_key,
                "token_idx": i,
                "p_dev": primary.p_bar - 1.0 + 0.001 * i,
                "p_bar": primary.p_bar,
                "inv_sigma": primary.inv_sigma,
            },
            ensure_ascii=False,
        )
        for i in range(REPLAY_TOKENS)
    ]
    act_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    replay = run_replay(
        [probe],
        load_activations(act_path),
        replay_path,
        profile=profile,
    )
    replay_rows = [
        json.loads(line) for line in replay_path.read_text(encoding="utf-8").splitlines() if line
    ]

    return SimpleNamespace(
        profile=profile,
        registry=registry,
        dir_sha=dir_sha,
        mapping_sha=mapping_sha,
        layers=layers,
        calib=calib,
        calib_json=calib_json,
        meta=meta,
        meta_sha=meta_sha,
        tau=(tau_gdn, tau_qsa),
        compat=compat,
        axis_tensors=axis_tensors,
        preset=preset,
        compiled=compiled,
        H=H,
        step8=step8_result,
        hit_counts=hit_counts,
        offset_rows=offset_rows,
        d_offset=d_offset,
        audit_row=audit_row,
        audit_text=audit_text,
        omega_sha=omega_sha,
        replay=replay,
        replay_rows=replay_rows,
        unit_key=unit_key,
    )


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory):
    cache: dict[str, SimpleNamespace] = {}

    def build(profile):
        if profile.key not in cache:
            out_dir = tmp_path_factory.mktemp(profile.key)
            cache[profile.key] = _run_pipeline(profile, out_dir)
        return cache[profile.key]

    return build


@pytest.fixture(params=["qwen4", "qwen36"], ids=["qwen4-4streams", "qwen36-1stream"])
def ctx(request, pipeline):
    profile = request.getfixturevalue(request.param)
    return pipeline(profile)


# ---------------------------------------------------------------------------
# 链路前段：compat 自哈希 / 标定产物
# ---------------------------------------------------------------------------
def test_compat_self_hash_and_profile_fields(ctx):
    compat = ctx.compat
    profile = ctx.profile

    assert compat["sha256"] == compute_compat_self_sha256(compat)
    assert compat["num_layers"] == profile.num_layers
    assert compat["hidden_size"] == profile.hidden_size
    assert compat["hc_count"] == profile.n_streams
    assert compat["full_attention_layer_indices"] == list(profile.full_attention_indices)
    assert compat["tau_calib_meta_sha256"] == ctx.meta_sha
    assert len(compat["assistant_axis_sha256"]) == 64

    # τ meta 进第 4 项输入：改 meta 即换轴哈希（A17）
    other_meta_sha = hashlib.sha256(b"other-meta").hexdigest()
    rebuilt = build_compat(
        profile,
        projection_path="A",
        chat_template_sha256=compat["chat_template_sha256"],
        dir_registry_sha256=compat["dir_registry_sha256"],
        mapping_GA_sha256=compat["mapping_GA_sha256"],
        axis_tensors=ctx.axis_tensors,
        tau_gdn=ctx.tau[0],
        tau_qsa=ctx.tau[1],
        tau_calib_meta_sha256=other_meta_sha,
    )
    assert rebuilt["assistant_axis_sha256"] != compat["assistant_axis_sha256"]


def test_calib_json_round_trip(ctx):
    calib_json = ctx.calib_json
    assert calib_json["model_key"] == ctx.profile.key
    assert calib_json["num_layers"] == ctx.profile.num_layers
    assert calib_json["tau_gdn"] == pytest.approx(ctx.tau[0])
    assert calib_json["tau_qsa"] == pytest.approx(ctx.tau[1])
    assert calib_json["tau_calib_meta_sha256"] == ctx.meta_sha
    # 每层都填（全索引表，kernel 可被全局 layer 直接索引）
    assert set(calib_json["layers"]) == {str(l) for l in range(ctx.profile.num_layers)}
    validate_calib(ctx.profile, calib_json)


# ---------------------------------------------------------------------------
# compiler：流数参数化 / ω̃ 表 / 三档 g_a
# ---------------------------------------------------------------------------
def test_compiler_units_follow_n_streams(ctx):
    profile = ctx.profile
    compiled = ctx.compiled
    streams = profile.n_streams

    assert compiled.spec.n_units == len(compiled.units) == 5      # 2 independent + 3 bipolar
    for unit in compiled.units:
        assert len(unit.write_weight) == streams, "write_weight 长度必须由 n_streams 决定"
        assert sum(unit.write_weight) == pytest.approx(1.0, abs=1e-6)
        assert all(w >= 0.0 for w in unit.write_weight)
    if streams == 1:
        # 单流模型不得补齐 4 流
        assert all(unit.write_weight == (1.0,) for unit in compiled.units)

    # omega_tilde_layer：[num_layers][n_streams]，每行 Σ≈1
    table = compiled.omega_tilde_layer
    assert len(table) == profile.num_layers
    for layer, row in enumerate(table):
        assert len(row) == streams, f"omega_tilde_layer[{layer}] 行宽 != n_streams"
        assert sum(row) == pytest.approx(1.0, abs=1e-5)
        assert all(v >= 0.0 for v in row)
    assert table[0] == pytest.approx([1.0 / streams] * streams)   # 空行 uniform 哨兵

    # tau_layer 全索引
    assert len(compiled.tau_layer) == profile.num_layers
    for layer, tau in enumerate(compiled.tau_layer):
        assert tau == pytest.approx(ctx.calib.tau_for(int(profile.group_of(layer))))

    # 三档 g_a 覆盖：>1 / <1 / ==1
    by_dir = {unit.dir_id: unit for unit in compiled.units if unit.dir_id}
    assert by_dir["valence_pos"].g > 1.0
    assert by_dir["gain_up"].g > 1.0 and by_dir["gain_up"].clamp_side == "neg_finite"
    assert by_dir["gain_down"].g < 1.0 and by_dir["gain_down"].clamp_side == "pos_finite"
    assert by_dir["gain_one"].g == 1.0 and by_dir["gain_one"].clamp_side == "both"

    # A3/A4：independent 对的 derived 单元
    pair = compiled.units_at(INDEPENDENT_LAYER)
    a, b = pair
    assert a.unit_role == 0 and b.unit_role == 1
    assert a.g * b.g == pytest.approx(1.0, abs=1e-6)
    assert b.alpha_abs == pytest.approx(-ctx.preset.k_add * a.alpha_abs, rel=1e-6)
    assert math.isnan(b.g_raw)


# ---------------------------------------------------------------------------
# Step 8 / A10
# ---------------------------------------------------------------------------
def test_step8_satisfies_a10(ctx):
    profile = ctx.profile
    result = ctx.step8
    units = ctx.compiled.units_at(INDEPENDENT_LAYER)
    epsilon = float(ctx.compiled.spec.epsilon[int(profile.group_of(INDEPENDENT_LAYER))])

    # 形状：ΔH ∈ ℝ^{T×S×D}，s/δ/λ 是逐 token 共享标量
    T, S, D = result.dH_pre.shape
    assert (T, S, D) == (STEP8_TOKENS, profile.n_streams, profile.hidden_size)
    assert result.dH_final.shape == result.h_out.shape == result.dH_pre.shape
    assert result.s.shape == result.delta.shape == result.lam.shape == (T,)
    assert np.all((result.s > 0.0) & (result.s <= 1.0))
    assert np.all(np.isfinite(result.delta)) and np.all(result.delta >= 0.0)

    # A10：‖ΔH_final‖_F ≤ ε‖H‖_F（逐 token）
    norm_final = np.sqrt(np.sum(result.dH_final * result.dH_final, axis=(1, 2)))
    limit = epsilon * result.norm_H
    assert np.all(norm_final <= limit + A10_TOL)
    assert np.all(result.a10_slack >= -A10_TOL)

    # capping 分支真的被走到（τ 来自 calib、q = 全局轴投影 > τ）
    assert np.any(result.delta > 0.0)
    assert ctx.compiled.tau_layer[INDEPENDENT_LAYER] >= 0.0

    # 收尾 λ 兜底：h_out = H + ΔH_final
    assert result.h_out == pytest.approx(ctx.H + result.dH_final)
    assert len(units) == 2


# ---------------------------------------------------------------------------
# 审计
# ---------------------------------------------------------------------------
def test_audit_identities_and_jsonl(ctx):
    counts = ctx.hit_counts
    assert counts["clamp_hit_sat"] == (
        counts["clamp_hit_neg"] + counts["clamp_hit_pos"] + counts["clamp_hit_both"]
    )
    assert counts["clamp_hit_pos_upper"] >= counts["clamp_hit_pos"]
    # neg_finite 档 `g_a>1` 会在下界命中；pos_finite 档 `g_a<1` 会在上界命中
    assert counts["clamp_hit_neg"] >= 1
    assert counts["clamp_hit_pos"] >= 1
    assert counts["clamp_hit_sat"] >= counts["clamp_hit_neg"] + counts["clamp_hit_pos"]

    # d_neg 只统计 neg_finite、d_pos 只统计 pos_finite（both 档不参与）
    neg = [
        max(0.0, r["p_bar"] - r["p_tgt"])
        for r in ctx.offset_rows
        if r["clamp_side"] == "neg_finite"
    ]
    pos = [
        max(0.0, r["p_tgt"] - r["p_bar"])
        for r in ctx.offset_rows
        if r["clamp_side"] == "pos_finite"
    ]
    assert neg and pos
    assert ctx.d_offset["d_neg"] == pytest.approx(math.fsum(neg) / len(neg), rel=1e-9)
    assert ctx.d_offset["d_pos"] == pytest.approx(math.fsum(pos) / len(pos), rel=1e-9)
    assert 0.0 < ctx.d_offset["d_neg"] <= 3.0 * SIGMA + 1e-6
    assert 0.0 < ctx.d_offset["d_pos"] <= 3.0 * SIGMA + 1e-6

    # 审计行：字段齐备、可 JSON 序列化（NaN→null、±INF→字符串哨兵）
    row = ctx.audit_row
    assert tuple(row) == AUDIT_FIELDS
    assert row["tau_calib_meta_sha256"] == ctx.meta_sha
    assert row["omega_tilde_layer_sha256"] == ctx.omega_sha
    assert row["assistant_axis_sha256"] == ctx.compat["assistant_axis_sha256"]
    assert row["compat_sha256"] == ctx.compat["sha256"]
    assert row["clamp_hit_sat"] == counts["clamp_hit_sat"]
    # derived 单元的 g_raw 是 NaN 哨兵 → 序列化为 null
    derived = [u for u in row["inject_units"] if u["unit_role"] == 1]
    assert derived and all(u["g_raw"] is None for u in derived)

    lines = [line for line in ctx.audit_text.splitlines() if line]
    assert len(lines) == 1
    decoded = json.loads(lines[0])
    assert tuple(decoded) == AUDIT_FIELDS
    assert decoded["clamp_hit_sat"] == counts["clamp_hit_sat"]
    assert "NaN" not in lines[0]

    # TTFT 分项按 critical 精确加总
    check_ttft_breakdown(
        row["ttft_breakdown_ms"], sum(row["ttft_breakdown_ms"].values()), "critical"
    )


# ---------------------------------------------------------------------------
# 回放 / A9b
# ---------------------------------------------------------------------------
def test_replay_17_fields_and_a9b(ctx):
    profile = ctx.profile
    replay = ctx.replay
    rows = ctx.replay_rows

    assert replay["row_fields"] == list(ReplayRow.FIELDS)
    assert len(ReplayRow.FIELDS) == 17
    assert replay["n_units"] == 1
    # 单 unit × tokens × 两轮（control / damped）
    assert replay["n_rows"] == REPLAY_TOKENS * 2
    assert len(rows) == replay["n_rows"]

    for row in rows:
        assert list(row) == list(ReplayRow.FIELDS)
        assert len(row) == 17
        assert row["unit_key"] == ctx.unit_key
        assert row["unit_role"] == 0
        # A19：g ≡ g_a 逐 bit 相等
        assert f32_bits(row["g"]) == f32_bits(row["g_a"])
    assert [r["g_tag"] for r in rows[:REPLAY_TOKENS]] == [CONTROL_TAG] * REPLAY_TOKENS
    assert [r["g_tag"] for r in rows[REPLAY_TOKENS:]] == [DAMPED_TAG] * REPLAY_TOKENS
    # 两轮各自按本轮 g_a 重算 clamp 档位
    control = rows[:REPLAY_TOKENS]
    damped = rows[REPLAY_TOKENS:]
    assert all(math.isfinite(r["clamp_lo"]) and math.isfinite(r["clamp_hi"]) for r in control)
    assert all(r["clamp_lo"] == -math.inf for r in damped)
    assert all(math.isfinite(r["clamp_hi"]) for r in damped)

    # A9b：结构齐备（显著性不作硬断言）
    a9b = replay["a9b"]
    group = a9b["units"][ctx.unit_key]
    for key in (
        "unit_key",
        "dev",
        "threshold",
        "verdict",
        "passed",
        "insufficient",
        "aligned_samples",
        "c_j",
        "p_bar",
        "alpha_abs",
        "sigma",
        "sigma_source",
        "g_control",
        "g_damped",
        "control_point_mass",
        "ks_stat",
        "p_value",
        "ks_method",
        "significant",
        "warnings",
        "note",
    ):
        assert key in group, f"a9b unit 统计缺字段 {key}"
    for key in (
        "n_units",
        "dev",
        "passed",
        "insufficient",
        "ks_all_significant",
        "units_passed",
        "units_insufficient",
        "warnings",
        "note",
    ):
        assert key in a9b["overall"], f"a9b overall 缺字段 {key}"
    assert group["verdict"] in ("passed", "insufficient")
    assert group["aligned_samples"] == REPLAY_TOKENS
    assert group["sigma_source"] == "probe_set"
    assert group["sigma"] == pytest.approx(1.0 / ctx.compiled.units_at(INDEPENDENT_LAYER)[0].inv_sigma, rel=1e-6)
    assert group["g_control"] == pytest.approx(1.0)
    assert group["g_damped"] < 1.0
    assert a9b["overall"]["n_units"] == 1
    assert replay["replay_ref"]["sha256"] == hashlib.sha256(
        (Path(replay["replay_ref"]["path"]).read_bytes())
    ).hexdigest()


# ---------------------------------------------------------------------------
# 链路纯净度：不导入 build/ 产物、不触碰 CUDA
# ---------------------------------------------------------------------------
def test_pipeline_imports_neither_build_artifacts_nor_cuda(ctx):
    build_dir = (ROOT / "build").resolve()
    offenders: list[str] = []
    for name, module in list(sys.modules.items()):
        if name == "cuda" or name.startswith(("cuda.", "cx_steer.cuda")):
            offenders.append(name)
        location = getattr(module, "__file__", None)
        if not location:
            continue
        try:
            path = Path(location).resolve()
        except OSError:                                    # pragma: no cover - 防御性
            continue
        if path.is_relative_to(build_dir):
            offenders.append(name)
    assert not offenders, f"链路导入了 build/ 或 CUDA 模块: {sorted(set(offenders))}"

    # 静态侧：cx_steer 不得 import build 包 / cuda 模块
    for path in sorted(CX_STEER.glob("*.py")):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(?:from|import)\s+build\b", source, re.M), path.name
        assert not re.search(r"^\s*(?:from|import)\s+cuda\b", source, re.M), path.name

    assert ctx.profile.n_streams in (1, 4)
