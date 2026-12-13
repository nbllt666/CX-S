"""T4：情绪→方向映射、候选执行制品与 A10 绑定（22 个确定性向量 + gen_golden 交叉一致）。

向量来源：`.trae/specs/implement-motivation-affect-engine/contracts/design/t4_mapping_vectors.json`
（V01–V22：13 映射 + 2 canonical + 6 attestation + 1 capability）。
"""

from __future__ import annotations

import copy
import functools
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from cx_steer import affect
from cx_steer.errors import ContractError
from cx_steer.ids import load_pairs
from cx_steer.types import CalibData, CalibLayer, Preset

ROOT = Path(__file__).resolve().parents[1]
SPEC_ROOT = ROOT / ".trae" / "specs" / "implement-motivation-affect-engine"
VECTORS_PATH = SPEC_ROOT / "contracts" / "design" / "t4_mapping_vectors.json"
GOLDEN_DIR = SPEC_ROOT / "contracts" / "fixtures" / "golden"

#: 向量权重只给 6 位小数（输出按 binary32 取值）
TOL = 1e-6

_DOC = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
VECTORS: dict[str, dict[str, Any]] = {vector["id"]: vector for vector in _DOC["vectors"]}

#: q36 实测 registry（pairs.json）：三对 affective 方向均为 mode=independent
PAIRS = {
    "slots": {
        "valence_pos": 3,
        "valence_neg": 7,
        "calm_pos": 1,
        "calm_neg": 11,
        "focus_pos": 5,
        "focus_neg": 9,
    },
    "valence_pair": {
        "a": "valence_pos",
        "b": "valence_neg",
        "cos": -0.42,
        "mode": "independent",
        "layer_group": "QSA",
    },
    "calm_pair": {
        "a": "calm_pos",
        "b": "calm_neg",
        "cos": -0.33,
        "mode": "independent",
        "layer_group": "QSA",
    },
    "focus_pair": {
        "a": "focus_pos",
        "b": "focus_neg",
        "cos": -0.27,
        "mode": "independent",
        "layer_group": "QSA",
    },
}

PRESET = Preset(name="t4-draft", version=7, k_add=1.0, epsilon_gdn=0.05, epsilon_qsa=0.07)

SOURCES = {
    "dir_registry_sha256": "4" * 64,
    "calib_sha256": "5" * 64,
    "preset_sha256": "6" * 64,
    "mapping_ga_sha256": "7" * 64,
    "a10_probe_set_sha256": "8" * 64,
}

VECTOR_TABLE = {
    dir_id: hashlib.sha256(dir_id.encode("utf-8")).hexdigest()
    for dir_id in affect.DIRECTION_ALLOWLIST
}


# --------------------------------------------------------------------------
# 夹具
# --------------------------------------------------------------------------
def model_block(profile, engine: str) -> dict[str, Any]:
    """执行制品的 model 块（测试用固定 hash，不触真实权重）。"""
    return {
        "tag": profile.model_tag,
        "engine": engine,
        "engine_patch_sha256": "1" * 64,
        "main_weights_sha256": "2" * 64,
        "vision_weights_sha256": None,
        "compat_sha256": "3" * 64,
    }


def make_calib(profile) -> CalibData:
    """全层标定（p̄/h_norm/σ）；无 write_gate_stats → write_weight 走 uniform 哨兵。"""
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


def make_ctx(profile, *, engine: str = "strata_q36", **overrides) -> affect.SteeringContext:
    values: dict[str, Any] = {
        "profile": profile,
        "registry": load_pairs(PAIRS),
        "calib": make_calib(profile),
        "preset": PRESET,
        "model": model_block(profile, engine),
        "sources": dict(SOURCES),
        "vector_table_sha256": dict(VECTOR_TABLE),
        "agent_id": 11,
        "rules_version": 3,
        "request_id": 1024,
        "kappa": 0.8,
    }
    values.update(overrides)
    return affect.SteeringContext(**values)


def run_mapping(vector: dict[str, Any]) -> affect.SelectionResult:
    """用向量 input 直接驱动映射（input 自带 registry/profile/gate/now_ts）。"""
    inp = vector["input"]
    return affect.select_directions(inp["episode"], inp["needs"], inp)


def check_mapping(vector: dict[str, Any]) -> affect.SelectionResult:
    """逐字段核对映射类向量的 expect 段。"""
    expect = vector["expect"]
    result = run_mapping(vector)

    assert result.mode == expect["mode"]
    assert [item.dir_id for item in result.directions] == [e["dir_id"] for e in expect["directions"]]
    for got, want in zip(result.directions, expect["directions"]):
        assert got.polarity == want["polarity"]
        assert abs(got.weight - want["weight"]) <= TOL
    assert list(result.unavailable) == expect["unavailable"]
    if "gain_scaled" in expect:
        assert result.gain_scaled is expect["gain_scaled"]
    if "rate_limited" in expect:
        assert result.rate_limited is expect["rate_limited"]
    assert result.matrix_version == affect.MATRIX_VERSION

    observed = [
        {
            "candidate_id": candidate.candidate_id,
            "dir_ids": [item.dir_id for item in candidate.directions],
            "units": candidate.units,
        }
        for candidate in result.candidates
    ]
    assert observed == expect["candidates"]

    if "gain_factor" in expect:
        assert abs(result.gain_factor - expect["gain_factor"]) <= TOL
    if "rejected_code" in expect:
        assert result.rejected_code == expect["rejected_code"]
    if expect["mode"] == "none":
        assert result.directions == ()
    # AC-3：单方向强度上界；未限速时总增益也不得超限（限速可能把总权重顶过总增益，见 V10）
    assert all(0.0 <= item.weight <= 1.0 + TOL for item in result.directions)
    if not result.rate_limited:
        assert sum(item.weight for item in result.directions) <= 1.0 + TOL
    # 正反互斥：同一 axis 只能出现一侧
    axes = [item.axis for item in result.directions]
    assert len(axes) == len(set(axes))
    return result


def load_artifact(vector: dict[str, Any]) -> dict[str, Any]:
    """读取向量指向的 golden 执行制品。"""
    path = (VECTORS_PATH.parent / vector["input"]["base_artifact"]).resolve()
    return json.loads(path.read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=1)
def gen_golden():
    """加载 contracts/fixtures/golden/gen_golden.py（交叉一致性的独立实现）。"""
    spec = importlib.util.spec_from_file_location("t4_gen_golden", GOLDEN_DIR / "gen_golden.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tamper(artifact: dict[str, Any], pointer: str, value: Any) -> dict[str, Any]:
    """按 JSON Pointer 改写单个执行字段（报告文件不变）。"""
    node: Any = artifact
    parts = [part for part in pointer.split("/") if part]
    for part in parts[:-1]:
        node = node[int(part)] if isinstance(node, list) else node[part]
    last = parts[-1]
    if isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value
    return artifact


# --------------------------------------------------------------------------
# 映射向量 V01–V13
# --------------------------------------------------------------------------
def test_v01_high_positive_valence():
    result = check_mapping(VECTORS["V01"])
    assert [item.dir_id for item in result.directions] == ["valence_pos", "calm_pos", "focus_pos"]
    assert all(item.polarity == "positive" for item in result.directions)


def test_v02_high_negative_valence():
    result = check_mapping(VECTORS["V02"])
    assert all(item.polarity == "negative" for item in result.directions)
    # 高正与高负必须产生不同 intent（AC-7）
    positive = run_mapping(VECTORS["V01"])
    assert {item.dir_id for item in result.directions}.isdisjoint(
        {item.dir_id for item in positive.directions}
    )


def test_v03_neutral_episode():
    result = check_mapping(VECTORS["V03"])
    assert result.unavailable == ("no_rule_matched",)
    assert result.candidates == ()


def test_v04_needs_fatigue_high_blocked():
    result = check_mapping(VECTORS["V04"])
    assert result.directions == ()
    # 疲劳高绝不映射为负面注入
    assert not any("neg" in item.dir_id for item in result.directions)


def test_v05_direction_unregistered():
    check_mapping(VECTORS["V05"])


def test_v06_direction_uncalibrated():
    result = check_mapping(VECTORS["V06"])
    assert result.candidates == ()


def test_v07_polarity_conflict_tie():
    result = check_mapping(VECTORS["V07"])
    assert result.unavailable == ("polarity_conflict:calm",)


def test_v08_polarity_conflict_resolved_by_score():
    result = check_mapping(VECTORS["V08"])
    assert [item.dir_id for item in result.directions] == ["calm_neg"]
    assert result.unavailable == ()


def test_v09_total_gain_scaled_hybrid():
    result = check_mapping(VECTORS["V09"])
    assert result.mode == "hybrid"
    assert abs(sum(item.weight for item in result.directions) - 1.0) <= TOL


def test_v10_rate_limited_symmetric():
    result = check_mapping(VECTORS["V10"])
    assert result.rate_limited is True
    assert result.gain_scaled is True


def test_v11_intent_expired():
    result = check_mapping(VECTORS["V11"])
    assert result.rejected_code == "intent_expired"
    assert result.candidates == ()


def test_v12_needs_only_mode():
    result = check_mapping(VECTORS["V12"])
    assert result.mode == "needs"
    assert result.matched_rules == ("needs.curiosity.high",)


def test_v13_direction_not_in_affect_allowlist():
    result = check_mapping(VECTORS["V13"])
    assert result.rejected_code == "direction_not_in_affect_allowlist"
    # 装载期 fail-closed：外部调用等价路径必须抛 ContractError
    with pytest.raises(ContractError) as excinfo:
        affect.load_matrix(VECTORS["V13"]["input"])
    assert excinfo.value.code == "direction_not_in_affect_allowlist"


# --------------------------------------------------------------------------
# canonical 向量 V14–V15（与 gen_golden 交叉一致）
# --------------------------------------------------------------------------
def test_v14_canonical_hash_reproduces_q36_golden():
    vector = VECTORS["V14"]
    expect = vector["expect"]
    artifact = load_artifact(vector)

    digest = affect.execution_hash(artifact)
    assert digest == expect["execution_hash"]
    assert digest == gen_golden().execution_hash(artifact)  # 交叉一致（独立实现）

    steer = artifact["steer"]
    unit = steer["units"][0]
    assert len(steer["units"]) == expect["units"]
    assert len(unit) == expect["unit_field_count"] == 15
    assert set(unit) == set(affect.UNIT_FIELDS)
    assert steer["n_streams"] == expect["n_streams"] == 1
    assert len(unit["write_weight"]) == expect["write_weight_len"] == 1
    assert unit["g_raw"] is None and unit["clamp_lo"] is None and unit["clamp_hi"] is None


def test_v15_canonical_hash_reproduces_q4_four_stream_golden():
    vector = VECTORS["V15"]
    expect = vector["expect"]
    artifact = load_artifact(vector)

    digest = affect.execution_hash(artifact)
    assert digest == expect["execution_hash"]
    assert digest == gen_golden().execution_hash(artifact)

    steer = artifact["steer"]
    assert len(steer["units"]) == expect["units"]
    assert steer["n_streams"] == expect["n_streams"] == 4
    for unit in steer["units"]:
        assert len(unit) == expect["unit_field_count"] == 15
        assert len(unit["write_weight"]) == expect["write_weight_len"] == 4
    # derived 单元：g_raw 为 NaN 哨兵 → 线路 null
    assert steer["units"][1]["unit_role"] == 1
    assert steer["units"][1]["g_raw"] is None


# --------------------------------------------------------------------------
# attestation 向量 V16–V21
# --------------------------------------------------------------------------
def _attestation_of(vector: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(vector["input"]["attestation"])


def _assert_tamper_rejected(vector_id: str) -> None:
    vector = VECTORS[vector_id]
    expect = vector["expect"]
    artifact = load_artifact(vector)
    attestation = _attestation_of(vector)
    report_before = attestation["report_sha256"]

    # 未篡改基线：hash 与 attestation 匹配
    assert affect.verify_a10(artifact, attestation) is True

    tampered = tamper(artifact, vector["input"]["tamper"]["pointer"], vector["input"]["tamper"]["to"])
    assert affect.execution_hash(tampered) == expect["recomputed_execution_hash"]
    assert affect.verify_a10(tampered, attestation) is False
    # 报告文件不变不构成复用理由
    assert attestation["report_sha256"] == report_before
    assert expect["report_sha256_unchanged"] is True


def test_v16_tamper_alpha_abs_rejected():
    _assert_tamper_rejected("V16")


def test_v17_tamper_layer_rejected():
    _assert_tamper_rejected("V17")


def test_v18_tamper_g_rejected():
    _assert_tamper_rejected("V18")


def test_v19_tamper_write_weight_rejected():
    _assert_tamper_rejected("V19")


def test_v20_write_weight_length_mismatch_four_stream():
    vector = VECTORS["V20"]
    expect = vector["expect"]
    artifact = load_artifact(vector)
    attestation = {
        "candidate_execution_hash": affect.execution_hash(artifact),
        "report_sha256": "a" * 64,
        "verdict": "pass",
        "a10_status": "passed",
        "coverage": {"mode": "exact", "spec_count": 1, "probe_count": 4},
    }
    assert affect.verify_a10(artifact, attestation) is True

    tampered = tamper(artifact, vector["input"]["tamper"]["pointer"], vector["input"]["tamper"]["to"])
    with pytest.raises(ContractError) as excinfo:
        affect.execution_hash(tampered)
    assert excinfo.value.code == expect["code"] == "write_weight_length_mismatch"
    assert affect.verify_a10(tampered, attestation) is False
    # 缺口证据：不经 profile 长度校验的 canonicalizer 仍会给它一个「合法」hash
    assert gen_golden().execution_hash(tampered) == expect["canonical_hash_if_unchecked"]


def test_v21_a10_coverage_mismatch_drops_candidate():
    vector = VECTORS["V21"]
    artifact = load_artifact(VECTORS["V14"])
    digest = affect.execution_hash(artifact)

    def attestation_of(index: int) -> dict[str, Any]:
        item = copy.deepcopy(vector["input"]["attestations"][index])
        item.pop("candidate_id", None)
        item["candidate_execution_hash"] = digest
        item["report_sha256"] = "a" * 64
        return item

    assert affect.verify_a10(artifact, attestation_of(0)) is True
    # hash 相等也不能覆盖 coverage：spec_count=2 的包络必须丢弃
    assert affect.verify_a10(artifact, attestation_of(1)) is False


# --------------------------------------------------------------------------
# capability 向量 V22
# --------------------------------------------------------------------------
def test_v22_qwen4_unsupported_for_affect():
    result = check_mapping(VECTORS["V22"])
    assert result.rejected_code == "unsupported_model_for_affect"
    assert result.unavailable == ("unsupported_model_for_affect",)


# --------------------------------------------------------------------------
# 接口与 canonical decision 的补充断言
# --------------------------------------------------------------------------
def test_map_episode_to_candidates_returns_prefix_candidates():
    vector = VECTORS["V01"]
    inp = vector["input"]
    candidates = affect.map_episode_to_candidates(inp["episode"], inp["needs"], inp)
    result = run_mapping(vector)

    assert [candidate.candidate_id for candidate in candidates] == ["c1", "c2", "c3"]
    assert [len(candidate.directions) for candidate in candidates] == [1, 2, 3]
    assert candidates[-1].directions == result.directions
    assert [candidate.units for candidate in candidates] == [16, 32, 48]
    assert candidates[0].mode == result.mode


def test_map_episode_to_candidates_empty_when_none():
    vector = VECTORS["V03"]
    inp = vector["input"]
    assert affect.map_episode_to_candidates(inp["episode"], inp["needs"], inp) == []


def test_select_directions_is_deterministic():
    assert run_mapping(VECTORS["V09"]) == run_mapping(VECTORS["V09"])


def test_select_directions_rejects_invalid_episode():
    vector = VECTORS["V01"]
    episode = dict(vector["input"]["episode"], valence=1.5)
    with pytest.raises(ContractError) as excinfo:
        affect.select_directions(episode, vector["input"]["needs"], vector["input"])
    assert excinfo.value.code == "episode_invalid"


def test_select_directions_rejects_stale_state_version():
    inp = copy.deepcopy(VECTORS["V01"]["input"])
    inp["gate"]["current_state_version"] = inp["episode"]["state_version"] + 1
    result = affect.select_directions(inp["episode"], inp["needs"], inp)
    assert result.rejected_code == "intent_state_version_stale"


def test_compile_candidate_q36_single_stream(qwen36):
    candidate = run_mapping(VECTORS["V01"]).candidates[-1]
    artifact = affect.compile_candidate(candidate, make_ctx(qwen36))
    steer = artifact.payload["steer"]
    units = steer["units"]

    assert len(units) == candidate.units == 48
    assert all(set(unit) == set(affect.UNIT_FIELDS) for unit in units)
    assert {len(unit["write_weight"]) for unit in units} == {1}
    assert steer["n_streams"] == 1
    assert steer["epsilon"] == [PRESET.epsilon_gdn, PRESET.epsilon_qsa]
    assert len(steer["omega_tilde_layer"]) == qwen36.num_layers
    assert len(steer["tau_layer"]) == qwen36.num_layers
    assert [item["dir_id"] for item in artifact.payload["directions"]] == [
        item.dir_id for item in candidate.directions
    ]
    # agent_id / kappa / sources 参与执行 → 必须在制品里
    assert artifact.payload["agent_id"] == 11
    assert artifact.payload["kappa"] == 0.8
    assert artifact.payload["sources"] == SOURCES
    assert artifact.matches() is True

    again = affect.compile_candidate(candidate, make_ctx(qwen36))
    assert again.candidate_execution_hash == artifact.candidate_execution_hash


def test_compile_candidate_q4_four_stream(qwen36, qwen4):
    candidate = run_mapping(VECTORS["V01"]).candidates[0]
    four_stream = affect.compile_candidate(candidate, make_ctx(qwen4, engine="strata_q4", kappa=0.5))
    single_stream = affect.compile_candidate(candidate, make_ctx(qwen36))
    units = four_stream.payload["steer"]["units"]

    assert four_stream.payload["steer"]["n_streams"] == 4
    assert {len(unit["write_weight"]) for unit in units} == {4}
    assert four_stream.payload["model"]["tag"] == qwen4.model_tag
    assert four_stream.matches() is True
    # 单流与四流制品的 hash 必不相同（write_weight 全长度进 hash）
    assert four_stream.candidate_execution_hash != single_stream.candidate_execution_hash


def test_compile_candidate_requires_vector_table(qwen36):
    candidate = run_mapping(VECTORS["V01"]).candidates[0]
    ctx = make_ctx(qwen36, vector_table_sha256={})
    with pytest.raises(ContractError) as excinfo:
        affect.compile_candidate(candidate, ctx)
    assert excinfo.value.code == "direction_vector_missing"


def test_verify_a10_accepts_self_consistent_artifact(qwen36):
    artifact = affect.compile_candidate(run_mapping(VECTORS["V01"]).candidates[-1], make_ctx(qwen36))
    attestation = {
        "candidate_execution_hash": artifact.candidate_execution_hash,
        "report_sha256": "b" * 64,
        "verdict": "pass",
        "a10_status": "passed",
        "coverage": {"mode": "exact", "spec_count": 1, "probe_count": 4},
    }
    assert affect.verify_a10(artifact, attestation) is True

    # 任一执行字段被改写 → 拒绝
    artifact.payload["steer"]["units"][0]["g"] = 1.5
    assert artifact.matches() is False
    assert affect.verify_a10(artifact, attestation) is False


def test_execution_hash_ignores_transport_fields(qwen36):
    artifact = affect.compile_candidate(run_mapping(VECTORS["V01"]).candidates[0], make_ctx(qwen36))
    payload = copy.deepcopy(artifact.payload)
    payload["prepared_at"] = "2026-12-12T12:00:00Z"
    payload["sent_at"] = "2026-12-12T12:00:01Z"
    payload["non_semantic_reason"] = "展示用"
    payload["evidence_display"] = {"summary": "changed"}
    payload["steer"]["request_id"] = 9999
    assert affect.execution_hash(payload) == artifact.candidate_execution_hash


def test_affect_module_does_not_import_serve_or_calib():
    source = Path(affect.__file__).read_text(encoding="utf-8")
    imports = [line.strip() for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert imports, "affect.py 应至少有包内依赖"
    forbidden = [line for line in imports if "cx_serve" in line or "cx_calib" in line]
    assert forbidden == [], f"T4 不得依赖 cx_serve / cx_calib: {forbidden}"
    # 也不得靠动态导入绕过（importlib / __import__）
    assert "__import__" not in source
    assert "importlib" not in source
