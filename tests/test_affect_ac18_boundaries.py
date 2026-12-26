"""AC-18：对立抑制、零向量拒绝与负 c 拒绝（Qwen3.6 单卡线边界）。

口径（只读来源）：
- `.trae/specs/expand-emotion-directions-171/spec.md` AC-18 与「对立方向抑制与符号约定」：
  - 单卡线 `v_eff = normalize(v_pos − λ·v_opp)`，λ 默认 0.3；注入与 A10 均按 `v_eff`；
  - `‖v‖₂ < 1e-6` 拒绝并记 `direction_degenerate`；
  - `c ≥ 0`，负 c 禁止；`c=0` 显式短路不注入。
- `data/generated/emotion171/opposition_pairs.json`（pairs / lambda_default / zero_guard）。
- Qwen4 δ 限幅 / `w_s ∈ [0.2,1.8]` 属 Qwen4 线（AC-11 本轮不实现），本文件不测/不实现。

覆盖：
| 用例 | 断言 |
|---|---|
| 对立抑制 | cos(v_eff, v_pos) < 1；A10/审计按 v_eff 绑定（sha + hash + δH） |
| λ=0 / 关闭 | 原向量与执行制品逐字节恒等 |
| 零向量 | 原向量 / v_eff 退化 → `direction_degenerate`（编译 + 预检） |
| 负 c | 旋钮 / 编译 / 映射规则三条路径稳定拒绝（`knob_out_of_range`） |
| c=0 | 旋钮 / 判定 / 预检均不注入 |
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pytest

from cx_serve import affect, affect_decision
from cx_serve.affect_decision import (
    KnobRejection,
    decide,
    load_catalog,
    resolve_knob,
)
from cx_steer import a10
from cx_steer import affect as steer_affect
from cx_steer.errors import ContractError
from cx_steer.ids import load_pairs
from cx_steer.opposition import (
    DEGENERATE_REASON,
    apply_opposition_table,
    effective_vector,
    load_opposition_config,
    normalize_opposition_config,
    vector_sha256,
)
from cx_steer.types import CalibData, CalibLayer, Preset

ROOT = Path(__file__).resolve().parents[1]
CATALOG = load_catalog(ROOT / "data" / "generated" / "emotion171" / "catalog.json")

#: 仓库内对立对配置（happy↔sad 等，lambda_default=0.3）
OPPOSITION = load_opposition_config()

#: 非共线基向量（e0 / e1）
V_HAPPY = [1.0, 0.0, 0.0, 0.0]
V_SAD = [0.0, 1.0, 0.0, 0.0]

#: 测试用方向表（happy / sad 仅占 slot，无 pair 声明 → 编译为单 primary 单元）
SLOTS = {"happy": 0, "sad": 18}
REGISTRY = load_pairs({"slots": SLOTS})
VECTOR_SHA = {"happy": "0" * 64, "sad": "1" * 64}

PRESET = Preset(name="ac18-draft", version=7, k_add=1.0, epsilon_gdn=0.05, epsilon_qsa=0.07)
SOURCES = {
    "dir_registry_sha256": "4" * 64,
    "calib_sha256": "5" * 64,
    "preset_sha256": "6" * 64,
    "mapping_ga_sha256": "7" * 64,
    "a10_probe_set_sha256": "8" * 64,
}


# --------------------------------------------------------------------------
# 夹具
# --------------------------------------------------------------------------
def _model_block(profile) -> dict[str, Any]:
    return {
        "tag": profile.model_tag,
        "engine": "strata_q36",
        "engine_patch_sha256": "1" * 64,
        "main_weights_sha256": "2" * 64,
        "vision_weights_sha256": None,
        "compat_sha256": "3" * 64,
    }


def _calib(profile) -> CalibData:
    layers = {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=0.1,
            h_norm=1.1,
            sigma=0.5,
        )
        for layer in range(profile.num_layers)
    }
    return CalibData(layers=layers, tau_gdn=2.2952701745209176, tau_qsa=4.673939163447486)


def _ctx(profile, *, registry=None, vector_table_sha256=None, **overrides):
    values: dict[str, Any] = {
        "profile": profile,
        "registry": registry or REGISTRY,
        "calib": _calib(profile),
        "preset": PRESET,
        "model": _model_block(profile),
        "sources": dict(SOURCES),
        "vector_table_sha256": dict(vector_table_sha256 or VECTOR_SHA),
        "agent_id": 11,
        "rules_version": 3,
        "request_id": 0,
        "kappa": 0.8,
    }
    values.update(overrides)
    return steer_affect.SteeringContext(**values)


def _happy_candidate(weight: float = 0.5) -> steer_affect.Candidate:
    direction = steer_affect.DirectionChoice(
        dir_id="happy", polarity="positive", weight=weight, axis="valence", p_valence=0.75
    )
    return steer_affect.Candidate(
        candidate_id="c1",
        directions=(direction,),
        units=8,
        mode="affect",
        unavailable=(),
        gain_scaled=False,
        rate_limited=False,
    )


def _attestation(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "candidate_execution_hash": steer_affect.execution_hash(payload),
        "report_sha256": "a" * 64,
        "verdict": "pass",
        "a10_status": "passed",
        "coverage": {"mode": "exact", "spec_count": 1, "probe_count": 4},
    }


# precheck 夹具（legacy 六方向，与 test_affect_knob 同口径）
PAIRS = {
    "slots": {
        "valence_pos": 3,
        "valence_neg": 7,
        "calm_pos": 1,
        "calm_neg": 11,
        "focus_pos": 5,
        "focus_neg": 9,
    },
    "valence_pair": {"a": "valence_pos", "b": "valence_neg", "cos": -0.42,
                     "mode": "independent", "layer_group": "QSA"},
    "calm_pair": {"a": "calm_pos", "b": "calm_neg", "cos": -0.33,
                  "mode": "independent", "layer_group": "QSA"},
    "focus_pair": {"a": "focus_pos", "b": "focus_neg", "cos": -0.27,
                   "mode": "independent", "layer_group": "QSA"},
}
LEGACY_REGISTRY = load_pairs(PAIRS)
LEGACY_SHA = {
    dir_id: hashlib.sha256(dir_id.encode("utf-8")).hexdigest()
    for dir_id in steer_affect.DIRECTION_ALLOWLIST
}
LEGACY_VECTORS = {
    "valence_pos": [1.0, 0.0, 0.0, 0.0],
    "valence_neg": [0.0, 1.0, 0.0, 0.0],
    "calm_pos": [0.0, 0.0, 1.0, 0.0],
    "calm_neg": [0.0, 0.0, 0.0, 1.0],
    "focus_pos": [1.0, 1.0, 0.0, 0.0],
    "focus_neg": [1.0, 0.0, 1.0, 0.0],
}
EPISODE = {
    "valence": -0.6,
    "arousal": 0.9,
    "control": 0.4,
    "certainty": 0.2,
    "confidence": 0.9,
    "state_version": 7,
}
POSITIVE_EPISODE = {
    "valence": 0.6,
    "arousal": 0.5,
    "control": 0.5,
    "certainty": 0.5,
    "confidence": 0.9,
    "state_version": 7,
}
INTENT = {
    "intent_id": "intent-ac18",
    "intent_version": 3,
    "state_version": 7,
    "cxo_agent_id": "agent-1",
    "ttl_s": 30,
    "trace_id": "trace-ac18",
}
MAPPING_CONFIG = {
    "registry": {
        "slots": dict(PAIRS["slots"]),
        "calibrated": {dir_id: [1, 2] for dir_id in steer_affect.DIRECTION_ALLOWLIST},
    },
    "gate": {"now_ts": 0.0},
}


class Clock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.value = float(start)

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> float:
        self.value += float(seconds)
        return self.value


class Attestations:
    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        sources = dict(payload.get("sources") or {})
        model = dict(payload.get("model") or {})
        return {
            "a10_attestation_id": "a10-ac18",
            "candidate_execution_hash": steer_affect.execution_hash(payload),
            "report_sha256": "a" * 64,
            "verdict": "pass",
            "a10_status": "passed",
            "coverage": {"mode": "exact", "spec_count": 1, "probe_count": 4},
            "model_tag": model.get("tag"),
            "engine": model.get("engine"),
            "dir_registry_sha256": sources.get("dir_registry_sha256"),
            "calib_sha256": sources.get("calib_sha256"),
            "a10_probe_set_sha256": sources.get("a10_probe_set_sha256"),
        }


def _legacy_compiler(profile, *, direction_vectors=None, opposition=None):
    ctx = _ctx(
        profile,
        registry=LEGACY_REGISTRY,
        vector_table_sha256=LEGACY_SHA,
        direction_vectors=direction_vectors,
        opposition=opposition,
    )
    return lambda candidate: steer_affect.compile_candidate(candidate, ctx)


class Harness:
    def __init__(self, profile, *, compiler=None) -> None:
        self.clock = Clock()
        self.allocator = affect.RequestIdAllocator(epoch=3, clock=self.clock)
        self.agents = affect.AgentMapper({"agent-1": 11})
        self.store = affect.BindingStore(clock=self.clock)
        self.a10_cache = affect.AttestationCache(clock=self.clock)
        self.compiler = compiler or _legacy_compiler(profile)
        self.service = affect.PrecheckService(
            allocator=self.allocator,
            agents=self.agents,
            compiler=self.compiler,
            attestations=Attestations(),
            store=self.store,
            a10_cache=self.a10_cache,
            mapping_config=MAPPING_CONFIG,
            config={"intent_ttl_s": 30, "a10_cache_ttl_s": 300},
            clock=self.clock,
        )

    def prepare(self, *, knob=None, episode=None) -> dict[str, Any]:
        return self.service.prepare(dict(INTENT), dict(episode or EPISODE), 7, knob=knob)


# --------------------------------------------------------------------------
# 1. 对立抑制：v_eff 与 A10 绑定
# --------------------------------------------------------------------------
def test_opposition_pairs_file_is_the_configured_source():
    """配置来自 `opposition_pairs.json`：λ 默认 0.3，happy↔sad 在册，零阈值 1e-6。"""
    assert OPPOSITION["enabled"] is True
    assert OPPOSITION["lambda_default"] == pytest.approx(0.3)
    assert OPPOSITION["min_norm"] == pytest.approx(1e-6)
    assert OPPOSITION["degenerate_code"] == DEGENERATE_REASON == "direction_degenerate"
    assert any(
        pair["pos"] == "happy" and pair["neg"] == "sad" and pair["lambda"] == pytest.approx(0.3)
        for pair in OPPOSITION["pairs"]
    )


def test_effective_vector_is_unit_and_cosine_below_one():
    """`v_eff = normalize(v_happy − 0.3·v_sad)`：单位范数，与 v_happy cosine < 1。"""
    vectors = {"happy": V_HAPPY, "sad": V_SAD}
    outcome = effective_vector("happy", V_HAPPY, vectors, OPPOSITION)

    v_eff = np.asarray(outcome["v_eff"], dtype=np.float64)
    assert outcome["changed"] is True
    assert outcome["opp_ids"] == ["sad"]
    assert outcome["lambda_applied"] == pytest.approx(0.3)
    assert np.linalg.norm(v_eff) == pytest.approx(1.0, rel=1e-12)

    cosine = float(np.dot(v_eff, V_HAPPY) / np.linalg.norm(V_HAPPY))
    assert cosine < 1.0
    assert cosine == pytest.approx(1.0 / math.sqrt(1.0 + 0.3 ** 2), rel=1e-12)
    assert outcome["cosine_vs_pos"] == pytest.approx(cosine, rel=1e-12)
    assert outcome["audit"]["cosine_vs_pos"] < 1.0


def test_compile_candidate_binds_v_eff_to_a10_sha_and_hash(qwen36):
    """编译制品 `directions[].vector_table_sha256` 取 v_eff；A10 按 v_eff 的 hash 绑定。"""
    vectors = {"happy": V_HAPPY, "sad": V_SAD}
    outcome = effective_vector("happy", V_HAPPY, vectors, OPPOSITION)
    expected_sha = vector_sha256(outcome["v_eff"])

    baseline = steer_affect.compile_candidate(_happy_candidate(), _ctx(qwen36))
    suppressed = steer_affect.compile_candidate(
        _happy_candidate(),
        _ctx(qwen36, direction_vectors=vectors, opposition=dict(OPPOSITION)),
    )

    assert baseline.payload["directions"][0]["vector_table_sha256"] == VECTOR_SHA["happy"]
    assert suppressed.payload["directions"][0]["vector_table_sha256"] == expected_sha
    assert expected_sha != VECTOR_SHA["happy"]
    assert expected_sha != vector_sha256(V_HAPPY)
    assert suppressed.payload["opposition"]["directions"][0]["cosine_vs_pos"] < 1.0
    assert suppressed.payload["opposition"]["directions"][0]["v_eff_sha256"] == expected_sha

    # A10 按 v_eff 绑定：v_eff 制品通过；用 v_pos（未抑制）制品的 attestation 不能通过
    assert steer_affect.verify_a10(suppressed, _attestation(suppressed.payload)) is True
    assert steer_affect.verify_a10(suppressed, _attestation(baseline.payload)) is False
    assert suppressed.candidate_execution_hash != baseline.candidate_execution_hash

    # 把 sha 篡改回 v_pos → hash 与 A10 拒绝
    tampered = steer_affect.ExecutionArtifact(
        payload=json.loads(json.dumps(suppressed.payload)),
        candidate_execution_hash="",
    )
    tampered.payload["directions"][0]["vector_table_sha256"] = vector_sha256(V_HAPPY)
    assert steer_affect.verify_a10(tampered, _attestation(suppressed.payload)) is False


def test_mixed_candidate_keeps_unchanged_direction_sha(qwen36):
    """混合候选（一个有对立抑制、一个无配对）：仅被改动方向替换 sha，未改动方向保留原 sha。"""
    slots = {"happy": 0, "jealous": 71}
    registry = load_pairs({"slots": slots})
    vectors = {"happy": V_HAPPY, "sad": V_SAD, "jealous": [0.0, 0.0, 1.0, 0.0]}
    original_sha = {"happy": "0" * 64, "jealous": "b" * 64}
    candidate = steer_affect.Candidate(
        candidate_id="c-mixed",
        directions=(
            steer_affect.DirectionChoice(
                dir_id="happy", polarity="positive", weight=0.5, axis="valence", p_valence=0.75
            ),
            steer_affect.DirectionChoice(
                dir_id="jealous", polarity="positive", weight=0.5, axis="valence", p_valence=0.6
            ),
        ),
        units=8,
        mode="affect",
        unavailable=(),
        gain_scaled=False,
        rate_limited=False,
    )
    artifact = steer_affect.compile_candidate(
        candidate,
        _ctx(
            qwen36,
            registry=registry,
            vector_table_sha256=original_sha,
            direction_vectors=vectors,
            opposition=dict(OPPOSITION),
        ),
    )
    by_id = {row["dir_id"]: row for row in artifact.payload["directions"]}
    happy_eff = effective_vector("happy", V_HAPPY, vectors, OPPOSITION)
    assert by_id["happy"]["vector_table_sha256"] == vector_sha256(happy_eff["v_eff"])
    assert by_id["jealous"]["vector_table_sha256"] == original_sha["jealous"]
    assert by_id["jealous"]["vector_table_sha256"] != vector_sha256(vectors["jealous"])


def test_a10_delta_h_uses_v_eff_vectors(qwen36):
    """A10 的 ΔH 计算输入是 v_eff 表：与 v_pos 表结果不同，且与手工 v_eff 一致。"""
    vectors = {"happy": V_HAPPY, "sad": V_SAD}
    outcome = effective_vector("happy", V_HAPPY, vectors, OPPOSITION)
    v_eff = outcome["v_eff"]

    artifact = steer_affect.compile_candidate(
        _happy_candidate(),
        _ctx(qwen36, direction_vectors=vectors, opposition=dict(OPPOSITION)),
    )
    units = artifact.payload["steer"]["units"]
    rng = np.random.default_rng(11)
    h = rng.normal(size=(3, len(V_HAPPY)))

    dh_pos, _ = a10.delta_h(h, units, {"0": V_HAPPY})
    dh_eff, _ = a10.delta_h(h, units, {"0": v_eff})
    dh_manual, _ = a10.delta_h(h, units, {"0": np.asarray(v_eff)})

    assert not np.allclose(dh_pos, dh_eff)
    assert np.allclose(dh_eff, dh_manual)


def test_a10_check_applies_opposition_table(tmp_path):
    """`a10.check(opposition=...)` 按 v_eff 表复算，结果与预转换表逐项一致。"""
    hidden, num_layers, tokens = 2048, 40, 2
    rng = np.random.default_rng(7)
    data = np.zeros((num_layers, tokens, hidden), dtype=np.float32)
    data[19] = rng.normal(scale=0.5, size=(tokens, hidden)).astype(np.float32)
    dump = tmp_path / "dump"
    dump.mkdir()
    data.tofile(dump / "probe0.bin")
    (dump / "probe0.json").write_text(
        json.dumps({"magic": "cx-residual-dump", "hidden": hidden,
                    "num_layers": num_layers, "tokens": tokens}),
        encoding="utf-8",
    )

    v_happy = np.zeros(hidden, dtype=np.float32)
    v_happy[0] = 1.0
    v_sad = np.zeros(hidden, dtype=np.float32)
    v_sad[1] = 1.0
    table = {
        "0": {"19": [float(x) for x in v_happy]},
        "18": {"19": [float(x) for x in v_sad]},
    }
    slot_by_dir = {"happy": 0, "sad": 18}
    eff_table, _ = apply_opposition_table(table, slot_by_dir, OPPOSITION)

    calib = tmp_path / "calib"
    calib.mkdir()
    (calib / "calib.json").write_text("{}", encoding="utf-8")
    (calib / "steer_vectors.json").write_text(
        json.dumps({"directions": table}), encoding="utf-8"
    )
    manual_calib = tmp_path / "calib_manual"
    manual_calib.mkdir()
    (manual_calib / "calib.json").write_text("{}", encoding="utf-8")
    (manual_calib / "steer_vectors.json").write_text(
        json.dumps({"directions": eff_table}), encoding="utf-8"
    )

    unit = {
        "layer": 19,
        "dir_slot": 0,
        "layer_group": 1,
        "alpha_abs": 0.5,
        "g": 1.0,
        "g_raw": 1.0,
        "p_bar": 0.0,
        "inv_sigma": 2.0,
        "clamp_lo": -1e9,
        "clamp_hi": 1e9,
        "write_weight": [1.0],
        "unit_role": 0,
        "flags": 0,
        "pair_mode": 1,
        "opp_unit_index": -1,
    }
    steer_path = tmp_path / "steer.json"
    steer_path.write_text(json.dumps({"units": [unit]}), encoding="utf-8")

    base = a10.check(dump, calib, steer_path, out_path=tmp_path / "base.json")
    effective = a10.check(
        dump,
        calib,
        steer_path,
        out_path=tmp_path / "eff.json",
        opposition=OPPOSITION,
        slot_by_dir=slot_by_dir,
    )
    manual = a10.check(dump, manual_calib, steer_path, out_path=tmp_path / "manual.json")

    assert effective["max_ratio_final"] == pytest.approx(manual["max_ratio_final"], rel=1e-12)
    assert effective["max_ratio_final"] != pytest.approx(base["max_ratio_final"], rel=1e-9)
    report = json.loads((tmp_path / "eff.json").read_text(encoding="utf-8"))
    assert report["opposition"]["enabled"] is True
    rows = report["opposition"]["directions"]
    assert any(row["dir_id"] == "happy" and row["changed"] is True for row in rows)
    happy_row = next(row for row in rows if row["dir_id"] == "happy")
    assert happy_row["cosine_vs_pos"] < 1.0


# --------------------------------------------------------------------------
# 2. λ=0 / 未配置：恒等
# --------------------------------------------------------------------------
def test_lambda_zero_keeps_original_vector_and_payload(qwen36):
    """λ=0 保持原向量；执行制品与未启用对立抑制逐字节一致（相同 hash）。"""
    zero_cfg = normalize_opposition_config(
        {"version": "lambda-zero", "lambda_default": 0.0,
         "pairs": [{"pos": "happy", "neg": "sad", "lambda": 0.0}]}
    )
    outcome = effective_vector(
        "happy", [2.0, 0.0, 0.0, 0.0], {"happy": [2.0, 0.0, 0.0, 0.0], "sad": V_SAD}, zero_cfg
    )
    assert outcome["changed"] is False
    assert outcome["v_eff"] == [2.0, 0.0, 0.0, 0.0]
    assert outcome["cosine_vs_pos"] == 1.0
    assert outcome["lambda_applied"] == 0.0

    vectors = {"happy": V_HAPPY, "sad": V_SAD}
    baseline = steer_affect.compile_candidate(_happy_candidate(), _ctx(qwen36))
    identity = steer_affect.compile_candidate(
        _happy_candidate(),
        _ctx(qwen36, direction_vectors=vectors, opposition=zero_cfg),
    )
    assert identity.payload == baseline.payload
    assert identity.candidate_execution_hash == baseline.candidate_execution_hash
    assert "opposition" not in identity.payload
    assert identity.payload["directions"][0]["vector_table_sha256"] == VECTOR_SHA["happy"]


def test_disabled_opposition_config_is_identity(qwen36):
    """`enabled=false`：不计算 v_eff（但显式传入向量时仍做零向量守卫）。"""
    disabled = normalize_opposition_config(
        {"enabled": False, "pairs": [{"pos": "happy", "neg": "sad", "lambda": 0.3}]}
    )
    outcome = effective_vector(
        "happy", V_HAPPY, {"happy": V_HAPPY, "sad": V_SAD}, disabled
    )
    assert outcome["changed"] is False
    assert outcome["v_eff"] == V_HAPPY

    baseline = steer_affect.compile_candidate(_happy_candidate(), _ctx(qwen36))
    same = steer_affect.compile_candidate(
        _happy_candidate(),
        _ctx(qwen36, direction_vectors={"happy": V_HAPPY, "sad": V_SAD}, opposition=disabled),
    )
    assert same.candidate_execution_hash == baseline.candidate_execution_hash


# --------------------------------------------------------------------------
# 3. 零向量拒绝（direction_degenerate）
# --------------------------------------------------------------------------
def test_zero_vector_is_rejected_even_without_opposition():
    """原向量即零向量 → 拒绝并记 `direction_degenerate`（即使 λ=0/未配置）。"""
    with pytest.raises(ContractError) as excinfo:
        effective_vector("happy", [0.0, 0.0, 0.0, 0.0], {"happy": V_HAPPY}, None)
    assert excinfo.value.code == DEGENERATE_REASON == "direction_degenerate"
    assert excinfo.value.status == 422

    # 同样的零阈值在 λ=0 配置下仍生效（不因关闭抑制而放过零向量）
    zero_cfg = normalize_opposition_config({"lambda_default": 0.0, "pairs": []})
    with pytest.raises(ContractError) as excinfo:
        effective_vector("happy", [0.0, 0.0, 0.0, 0.0], {"happy": V_HAPPY}, zero_cfg)
    assert excinfo.value.code == "direction_degenerate"


def test_effective_vector_degenerate_after_suppression():
    """`v_pos − λ·v_opp ≈ 0`（v_eff 退化）→ 同样拒绝 `direction_degenerate`。"""
    cfg = normalize_opposition_config(
        {"pairs": [{"pos": "happy", "neg": "sad", "lambda": 1.0}]}
    )
    vectors = {"happy": [1.0, 0.0, 0.0, 0.0], "sad": [1.0, 0.0, 0.0, 0.0]}
    with pytest.raises(ContractError) as excinfo:
        effective_vector("happy", vectors["happy"], vectors, cfg)
    assert excinfo.value.code == "direction_degenerate"
    assert excinfo.value.status == 422


def test_compile_candidate_rejects_zero_vector(qwen36):
    """编译路径：零向量方向 → ContractError `direction_degenerate`（不静默注入）。"""
    ctx = _ctx(
        qwen36,
        direction_vectors={"happy": [0.0, 0.0, 0.0, 0.0], "sad": V_SAD},
        opposition=dict(OPPOSITION),
    )
    with pytest.raises(ContractError) as excinfo:
        steer_affect.compile_candidate(_happy_candidate(), ctx)
    assert excinfo.value.code == "direction_degenerate"


def test_precheck_rejects_zero_vector_and_records_reason(qwen36):
    """预检路径：零向量 → 422（`details.code=direction_degenerate`），内部原因已登记。"""
    vectors = {dir_id: list(vec) for dir_id, vec in LEGACY_VECTORS.items()}
    vectors["valence_neg"] = [0.0, 0.0, 0.0, 0.0]  # EPISODE 首个候选方向
    harness = Harness(
        qwen36,
        compiler=_legacy_compiler(qwen36, direction_vectors=vectors),
    )

    with pytest.raises(affect.ServiceError) as excinfo:
        harness.prepare()

    error = excinfo.value
    assert error.status == 422
    assert error.code == "motivation_event_invalid"
    assert error.details["code"] == "direction_degenerate"
    assert "direction_degenerate" in affect.INTERNAL_REASONS
    assert len(harness.allocator) == 0
    assert len(harness.store) == 0


# --------------------------------------------------------------------------
# 4. 负 c 拒绝（旋钮 / 直连系数 / 映射规则）
# --------------------------------------------------------------------------
def test_negative_knob_is_rejected_by_resolve_and_precheck(qwen36):
    """已有旋钮负值拒绝：`resolve_knob(-0.1)` 与预检负 knob 都稳定拒绝。"""
    with pytest.raises(KnobRejection) as excinfo:
        resolve_knob(-0.1)
    assert excinfo.value.code == "knob_out_of_range"

    with pytest.raises(KnobRejection) as excinfo:
        affect_decision.coefficient(-0.1)
    assert excinfo.value.code == "knob_out_of_range"

    harness = Harness(qwen36)
    with pytest.raises(affect.ServiceError) as excinfo:
        harness.prepare(knob=-0.1)
    error = excinfo.value
    assert error.status == 422
    assert error.code == "motivation_event_invalid"
    assert error.details["code"] == "knob_out_of_range"
    assert len(harness.allocator) == 0
    assert harness.service.knob_audit[-1]["rejected"] is True


def test_compile_path_rejects_negative_c(qwen36):
    """直连系数/编译路径：候选方向 weight<0 → 拒绝（复用 `knob_out_of_range`）。"""
    with pytest.raises(ContractError) as excinfo:
        steer_affect.compile_candidate(_happy_candidate(weight=-0.5), _ctx(qwen36))
    assert excinfo.value.status == 422
    assert excinfo.value.code == "knob_out_of_range"


def test_mapping_rule_rejects_negative_weight():
    """映射规则携带负权重 c → 拒绝（同一内部词 `knob_out_of_range`）。"""
    negative_rule = {
        "rule_id": "aaa.negative.weight",
        "family": "affect",
        "all_of": ({"feature": "episode.valence", "op": "ge", "value": 0.35},),
        "axis": "valence",
        "dir_id": "valence_pos",
        "polarity": "positive",
        "weight": -0.5,
        "min_confidence": 0.6,
    }
    config = dict(MAPPING_CONFIG, matrix_override=[negative_rule])
    with pytest.raises(ContractError) as excinfo:
        steer_affect.select_directions(POSITIVE_EPISODE, None, config)
    assert excinfo.value.status == 422
    assert excinfo.value.code == "knob_out_of_range"


# --------------------------------------------------------------------------
# 5. c=0 显式短路不注入
# --------------------------------------------------------------------------
def test_c_zero_short_circuits_without_injection(qwen36):
    """c=0：旋钮/判定/预检均不注入（`inject=false`、零候选、零绑定）。"""
    knob = resolve_knob(0.0)
    assert knob["c"] == 0.0
    assert knob["inject"] is False

    decision = decide(
        {"curiosity": 0.2},
        {"valence": 0.8, "arousal": 0.7},
        0.0,
        CATALOG,
        context={"trace_id": "trace-ac18-zero"},
    )
    assert decision["c"] == 0.0
    assert decision["inject"] is False

    harness = Harness(qwen36)
    response = harness.prepare(knob=0.0)
    assert response["precheck"]["candidates"] == []
    assert response["bindings"] == []
    row = harness.service.knob_audit[-1]
    assert row["c"] == 0.0
    assert row["inject"] is False
