"""T6d：注入强度旋钮（`emotion_intensity ∈ [0,1]`）的单元测试。

口径（只读来源）：`.trae/specs/expand-emotion-directions-171/spec.md` 的
「注入强度旋钮（理性 ↔ 情绪化）」与 AC-13；`tasks.md` Task 6d / TR-6d.1～6d.3。

| 组 | 用例 | 对应 |
|---|---|---|
| 五档 | 0 / 0.25 / 0.5 / 0.75 / 1 的 `c` 单调且符合 `c_max × knob^γ` | TR-6d.1 |
| 上限 | 全局上限 / 每层 `c_max` / 硬上限拒绝 | TR-6d.3 |
| 0 档 | 0 档不注入；一键归零立即置 0 且下一轮不注入 | TR-6d.2 |
| 拒绝 | 越界、`c_max` 超限、变化过快 → 422 且先落审计 | TR-6d.3 |
| precheck | 旋钮在预检前确定、进执行制品 α 字段、A10 按实际值绑定 | Task 6d |
| shadow | 只写影子报告、不出站 | AC-13 |
| 审计 | `knob / c / c_max / gamma / config_version / trace_id` | AC-13 |
| 确定性 | 同输入旋钮审计与 hash 逐字段相同 | AC-13 |

旋钮是纯函数（`c` 只来自输入 + 配置）；变化率账本在 precheck 服务内按
`(cxo_agent_id, engine_slot)` 累计，只拦上调（降档与归零不受限）。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Mapping

import pytest

from cx_serve import affect, affect_decision
from cx_serve.affect_decision import (
    DEFAULT_C_MAX,
    DEFAULT_GAMMA,
    KnobRejection,
    coefficient,
    decide,
    load_catalog,
    resolve_knob,
)
from cx_steer import affect as steer_affect
from cx_steer.ids import load_pairs
from cx_steer.types import CalibData, CalibLayer, Preset

ROOT = Path(__file__).resolve().parents[1]
CATALOG = load_catalog(ROOT / "data" / "generated" / "emotion171" / "catalog.json")

#: AC-13 点名的五档
LEVELS = (0.0, 0.25, 0.5, 0.75, 1.0)

# --------------------------------------------------------------------------
# precheck 夹具（q36 实测 registry + 确定性标定，与 T7 单测同口径）
# --------------------------------------------------------------------------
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
    "calm_pair": {"a": "calm_pos", "b": "calm_neg", "cos": -0.33, "mode": "independent",
                  "layer_group": "QSA"},
    "focus_pair": {"a": "focus_pos", "b": "focus_neg", "cos": -0.27, "mode": "independent",
                   "layer_group": "QSA"},
}

PRESET = Preset(name="t6d-draft", version=7, k_add=1.0, epsilon_gdn=0.05, epsilon_qsa=0.07)

SOURCES = {
    "dir_registry_sha256": "4" * 64,
    "calib_sha256": "5" * 64,
    "preset_sha256": "6" * 64,
    "mapping_ga_sha256": "7" * 64,
    "a10_probe_set_sha256": "8" * 64,
}

VECTOR_TABLE = {
    dir_id: hashlib.sha256(dir_id.encode("utf-8")).hexdigest()
    for dir_id in steer_affect.DIRECTION_ALLOWLIST
}

#: 三个方向同时命中（valence_neg / calm_neg / focus_neg）
EPISODE = {
    "valence": -0.6,
    "arousal": 0.9,
    "control": 0.4,
    "certainty": 0.2,
    "confidence": 0.9,
    "state_version": 7,
}

INTENT = {
    "intent_id": "intent-6d",
    "intent_version": 3,
    "state_version": 7,
    "cxo_agent_id": "agent-1",
    "ttl_s": 30,
    "trace_id": "trace-6d-001",
}

MAPPING_CONFIG = {
    "registry": {
        "slots": dict(PAIRS["slots"]),
        "calibrated": {dir_id: [1, 2] for dir_id in steer_affect.DIRECTION_ALLOWLIST},
    },
    "gate": {"now_ts": 0.0},
}


class Clock:
    """可推进的确定性时钟（变化率用例不需要 sleep）。"""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.value = float(start)

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> float:
        self.value += float(seconds)
        return self.value


def _model_block(profile, *, engine: str = "strata_q36", compat: str = "3" * 64) -> dict[str, Any]:
    return {
        "tag": profile.model_tag,
        "engine": engine,
        "engine_patch_sha256": "1" * 64,
        "main_weights_sha256": "2" * 64,
        "vision_weights_sha256": None,
        "compat_sha256": compat,
    }


def _calib(profile) -> CalibData:
    layers = {
        layer: CalibLayer(layer=layer, group=int(profile.group_of(layer)),
                          p_bar=0.1, h_norm=1.1, sigma=0.5)
        for layer in range(profile.num_layers)
    }
    return CalibData(layers=layers, tau_gdn=2.2952701745209176, tau_qsa=4.673939163447486)


def _compiler(profile) -> Callable[[Any], steer_affect.ExecutionArtifact]:
    ctx = steer_affect.SteeringContext(
        profile=profile,
        registry=load_pairs(PAIRS),
        calib=_calib(profile),
        preset=PRESET,
        model=_model_block(profile),
        sources=dict(SOURCES),
        vector_table_sha256=dict(VECTOR_TABLE),
        agent_id=11,
        rules_version=3,
        request_id=0,
        kappa=0.8,
    )
    return lambda candidate: steer_affect.compile_candidate(candidate, ctx)


class Attestations:
    """按实际（已按旋钮缩放）payload 现算"通过态" A10 报告。"""

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        sources = dict(payload.get("sources") or {})
        model = dict(payload.get("model") or {})
        return {
            "a10_attestation_id": "a10-6d",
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


class Harness:
    """旋钮 + precheck 的最小装配（真实 compiler，其余替身）。"""

    def __init__(self, profile, *, compiler=None, config=None) -> None:
        self.clock = Clock()
        self.allocator = affect.RequestIdAllocator(epoch=3, clock=self.clock)
        self.agents = affect.AgentMapper({"agent-1": 11})
        self.store = affect.BindingStore(clock=self.clock)
        self.a10_cache = affect.AttestationCache(clock=self.clock)
        self.compiler = compiler or _compiler(profile)
        self.service = affect.PrecheckService(
            allocator=self.allocator,
            agents=self.agents,
            compiler=self.compiler,
            attestations=Attestations(),
            store=self.store,
            a10_cache=self.a10_cache,
            mapping_config=MAPPING_CONFIG,
            config={"intent_ttl_s": 30, "a10_cache_ttl_s": 300, **dict(config or {})},
            clock=self.clock,
        )

    def prepare(self, *, knob=None, episode=None) -> dict[str, Any]:
        return self.service.prepare(
            dict(INTENT), dict(episode or EPISODE), 7, knob=knob
        )

    def raw_payload(self, index: int = 0) -> dict[str, Any]:
        """本次预检第 index 个候选的**未缩放**执行制品 payload（独立复算用）。"""
        selection = self.service.last_selection
        assert selection is not None and selection.candidates
        return self.compiler(selection.candidates[index]).payload


def _scale_payload(payload: Mapping[str, Any], scale: float) -> dict[str, Any]:
    """测试侧独立复算：把 α 字段按 `knob^γ` 缩放（与实现同一口径）。"""
    body = json.loads(json.dumps(payload))
    for unit in body["steer"]["units"]:
        unit["alpha_abs"] = float(unit["alpha_abs"]) * scale
    return body


def _alphas(payload: Mapping[str, Any]) -> list[float]:
    return [float(unit["alpha_abs"]) for unit in payload["steer"]["units"]]


# --------------------------------------------------------------------------
# 五档：c 单调且符合 c_max × knob^γ（TR-6d.1）
# --------------------------------------------------------------------------
def test_five_levels_follow_power_law():
    """0/0.25/0.5/0.75/1 五档：`c = c_max × knob^γ`，严格递增，1 档取满 c_max。"""
    values = [coefficient(level, c_max=DEFAULT_C_MAX, gamma=DEFAULT_GAMMA) for level in LEVELS]

    assert values[0] == 0.0
    assert values[-1] == pytest.approx(DEFAULT_C_MAX)
    for level, value in zip(LEVELS, values):
        assert value == pytest.approx(DEFAULT_C_MAX * level ** DEFAULT_GAMMA)
    assert values == sorted(values)
    assert all(later > earlier for earlier, later in zip(values, values[1:]))


def test_five_levels_through_decide_record_c():
    """判定链路逐档记录 `c`（AC-13「逐档注入并记录 c」）。"""
    recorded = []
    for level in LEVELS:
        decision = decide(
            {"curiosity": 0.2},
            {"valence": 0.8, "arousal": 0.7},
            level,
            CATALOG,
            context={"trace_id": "trace-6d-levels"},
        )
        recorded.append(decision["c"])
        assert decision["knob"]["emotion_intensity"] == level
        assert decision["knob"]["gamma"] == DEFAULT_GAMMA
        assert decision["knob"]["c_max_effective"] == pytest.approx(DEFAULT_C_MAX)
        assert decision["knob"]["trace_id"] == "trace-6d-levels"

    assert recorded[0] == 0.0
    assert recorded == sorted(recorded)
    for level, value in zip(LEVELS, recorded):
        assert value == pytest.approx(DEFAULT_C_MAX * level ** DEFAULT_GAMMA)


def test_global_and_layer_ceiling_cap_the_coefficient():
    """全局上限与每层 `c_max` 都参与取最小：`c_max_effective = min(c_max, global, layer)`。"""
    global_capped = resolve_knob(
        {"emotion_intensity": 1.0, "c_max": 0.8, "global_c_max": 0.5, "layer": 20}
    )
    assert global_capped["c_max_effective"] == pytest.approx(0.5)
    assert global_capped["c"] == pytest.approx(0.5)

    layered = resolve_knob(
        {"emotion_intensity": 1.0, "layer": 20},
        config={"c_max": 0.3, "global_c_max": 0.5, "layer_c_max": {20: 0.1}},
    )
    assert layered["c_max_effective"] == pytest.approx(0.1)
    assert layered["c"] == pytest.approx(0.1)

    other_layer = resolve_knob(
        {"emotion_intensity": 1.0, "layer": 21},
        config={"c_max": 0.3, "global_c_max": 0.5, "layer_c_max": {20: 0.1}},
    )
    assert other_layer["c_max_effective"] == pytest.approx(0.3)


def test_gamma_changes_curve_but_keeps_endpoints():
    """γ 可配：端点（0/1）不变，中间档更弯（默认 2.0 使低档更理性）。"""
    linear = [coefficient(level, gamma=1.0) for level in LEVELS]
    default = [coefficient(level, gamma=DEFAULT_GAMMA) for level in LEVELS]

    assert linear[0] == default[0] == 0.0
    assert linear[-1] == pytest.approx(default[-1])
    assert default[1] < linear[1]


# --------------------------------------------------------------------------
# 0 档与归零（TR-6d.2）
# --------------------------------------------------------------------------
def test_zero_level_never_injects():
    """0 档 = 理性：`c=0` 且 `inject=false`，方向仍可解释。"""
    knob = resolve_knob(0.0)
    assert knob["c"] == 0.0
    assert knob["inject"] is False

    decision = decide({"curiosity": 0.2}, {"valence": 0.9, "arousal": 0.9}, 0.0, CATALOG,
                      context={"trace_id": "trace-6d-zero"})
    assert decision["emotion_word"]
    assert decision["injectable"] is True
    assert decision["inject"] is False
    assert decision["c"] == 0.0


def test_zeroed_forces_zero_immediately():
    """一键归零：即使旋钮在 0.9 档，`zeroed=true` 立即把有效强度置 0。"""
    knob = resolve_knob({"emotion_intensity": 0.9, "zeroed": True})
    assert knob["zeroed"] is True
    assert knob["c"] == 0.0
    assert knob["inject"] is False
    assert knob["emotion_intensity"] == pytest.approx(0.9)  # 记录的是用户设定，不静默改写


def test_shadow_keeps_c_but_never_injects():
    """shadow：`c` 照算（影子报告用），但不产生实际注入。"""
    knob = resolve_knob({"emotion_intensity": 0.5, "mode": "shadow"})
    assert knob["shadow"] is True
    assert knob["c"] == pytest.approx(DEFAULT_C_MAX * 0.25)
    assert knob["inject"] is False


# --------------------------------------------------------------------------
# 拒绝（TR-6d.3）
# --------------------------------------------------------------------------
@pytest.mark.parametrize("level", [-0.1, 1.1])
def test_knob_out_of_range_is_rejected(level):
    with pytest.raises(KnobRejection) as excinfo:
        coefficient(level)
    assert excinfo.value.code == "knob_out_of_range"


def test_c_max_and_gamma_bounds_are_rejected():
    """`c_max` 超硬上限不是"就近截断"，γ 越界同理。"""
    with pytest.raises(KnobRejection) as excinfo:
        resolve_knob({"emotion_intensity": 0.5, "c_max": 1.5})
    assert excinfo.value.code == "c_max_above_max"

    with pytest.raises(KnobRejection) as excinfo:
        resolve_knob({"emotion_intensity": 0.5, "gamma": 0.0})
    assert excinfo.value.code == "gamma_invalid"


def test_rate_limit_rejects_fast_rise():
    """变化率限制：60s 内从 0.1 跳到 0.9（限 0.2/分钟）必须被拒。"""
    with pytest.raises(KnobRejection) as excinfo:
        resolve_knob(
            {"emotion_intensity": 0.9, "previous": 0.1, "elapsed_s": 60.0,
             "max_delta_per_min": 0.2}
        )
    assert excinfo.value.code == "knob_rate_limited"
    assert excinfo.value.details["allowed"] == pytest.approx(0.2)

    # 同一 elapsed 内的合规上调仍放行
    ok = resolve_knob(
        {"emotion_intensity": 0.3, "previous": 0.1, "elapsed_s": 60.0,
         "max_delta_per_min": 0.2}
    )
    assert ok["rate_limit_applied"] is True


# --------------------------------------------------------------------------
# precheck 打通：旋钮在预检前确定，进 α 字段，A10 按实际值绑定
# --------------------------------------------------------------------------
def test_precheck_scales_alpha_and_binds_actual_hash(qwen36):
    """knob=0.5 → α 缩放 `0.5²=0.25`，候选 hash/绑定 hash 都是缩放后的实际值。"""
    harness = Harness(qwen36)

    response = harness.prepare(knob=0.5)

    expected_payload = _scale_payload(harness.raw_payload(), 0.25)
    expected_hash = steer_affect.execution_hash(expected_payload)
    candidate = response["precheck"]["candidates"][0]
    assert candidate["candidate_execution_hash"] == expected_hash
    assert response["bindings"][0]["candidate_execution_hash"] == expected_hash

    # 同方向同名单元的 α 恰好是原来的 0.25
    original = _alphas(harness.raw_payload())
    scaled = _alphas(expected_payload)
    assert [value * 0.25 for value in original] == pytest.approx(scaled)

    # A10 按实际值绑定：用缩放后的 payload 才能提交
    binding_id = response["bindings"][0]["binding_id"]
    harness.store.select(binding_id)
    harness.store.commit(binding_id, payload=expected_payload)
    assert harness.store.get(binding_id).status == "committed"


def test_precheck_unscaled_payload_is_rejected_at_join(qwen36):
    """把未缩放制品当作待发 payload → join 前重算 hash 不等（禁止绕过旋钮）。"""
    harness = Harness(qwen36)
    response = harness.prepare(knob=0.5)

    binding_id = response["bindings"][0]["binding_id"]
    harness.store.select(binding_id)
    with pytest.raises(affect.ServiceError) as excinfo:
        harness.store.commit(binding_id, payload=harness.raw_payload())

    assert excinfo.value.code == "candidate_hash_mismatch"
    assert harness.store.get(binding_id).status == "rejected"


def test_precheck_full_knob_keeps_unscaled_hash(qwen36):
    """knob=1 → `c=c_max`，α 不缩放，hash 与未缩放制品逐字节一致。"""
    harness = Harness(qwen36)

    response = harness.prepare(knob=1.0)

    assert response["precheck"]["candidates"][0]["candidate_execution_hash"] == (
        steer_affect.execution_hash(harness.raw_payload())
    )
    assert harness.service.knob_audit[-1]["c"] == pytest.approx(DEFAULT_C_MAX)


def test_precheck_zero_knob_issues_no_binding(qwen36):
    """0 档不注入：仍返回合法信封（含 request id），但零候选、零 binding。"""
    harness = Harness(qwen36)

    response = harness.prepare(knob=0.0)

    assert response["precheck"]["candidates"] == []
    assert response["bindings"] == []
    assert len(harness.allocator) == 1  # request id 仍签发（信封可回放）
    assert len(harness.store) == 0      # 但没有任何可注入绑定
    row = harness.service.knob_audit[-1]
    assert row["c"] == 0.0
    assert row["inject"] is False
    assert row["candidates"] == []


def test_precheck_shadow_writes_shadow_report_only(qwen36):
    """shadow：候选只进影子报告（带 c 与缩放后 hash），不出站。"""
    harness = Harness(qwen36)

    response = harness.prepare(knob={"emotion_intensity": 0.5, "mode": "shadow"})

    assert response["precheck"]["candidates"] == []
    assert response["bindings"] == []
    assert len(harness.store) == 0
    row = harness.service.knob_audit[-1]
    assert row["shadow"] is True
    assert row["inject"] is False
    assert row["c"] == pytest.approx(DEFAULT_C_MAX * 0.25)
    assert row["shadow_report"], "shadow 必须留下影子报告"
    shadow = row["shadow_report"][0]
    assert shadow["candidate_execution_hash"] == steer_affect.execution_hash(
        _scale_payload(harness.raw_payload(), 0.25)
    )
    assert shadow["alpha_scale"] == pytest.approx(0.25)


def test_precheck_knob_rejection_happens_before_request_id(qwen36):
    """旋钮被拒 → 422（原码在 details.code），不签发 request id、不落 binding，且先写审计。"""
    harness = Harness(qwen36)

    with pytest.raises(affect.ServiceError) as excinfo:
        harness.prepare(knob={"emotion_intensity": 0.5, "c_max": 2.0})

    error = excinfo.value
    assert error.status == 422
    assert error.code == "motivation_event_invalid"
    assert error.details["code"] == "c_max_above_max"
    assert len(harness.allocator) == 0
    assert len(harness.store) == 0

    row = harness.service.knob_audit[-1]
    assert row["rejected"] is True
    assert row["error_code"] == "c_max_above_max"
    assert row["trace_id"] == INTENT["trace_id"]
    assert row["knob"] == pytest.approx(0.5)
    assert row["config_version"]


def test_precheck_rate_limit_across_rounds(qwen36):
    """服务端变化率：同 agent/slot 一轮内跳档必须 422；按分钟预算放开后放行。"""
    harness = Harness(qwen36)
    harness.prepare(knob=0.1)

    harness.clock.advance(1.0)
    with pytest.raises(affect.ServiceError) as excinfo:
        harness.prepare(knob=0.9)
    assert excinfo.value.code == "motivation_event_invalid"
    assert excinfo.value.details["code"] == "knob_rate_limited"
    assert harness.service.knob_audit[-1]["error_code"] == "knob_rate_limited"

    harness.clock.advance(30.0)  # 30s × 0.2/分钟 = 0.1 预算
    response = harness.prepare(knob=0.2)
    assert response["bindings"], "合规上调必须放行"


def test_zero_then_next_round_not_injected(qwen36):
    """归零后：当轮与下一轮都不注入；不能在同一窗口瞬间拉满。"""
    harness = Harness(qwen36)
    assert harness.prepare(knob=0.6)["bindings"]

    assert harness.prepare(knob={"zeroed": True})["bindings"] == []
    assert harness.prepare(knob=0.0)["bindings"] == []

    with pytest.raises(affect.ServiceError) as excinfo:
        harness.prepare(knob=0.6)
    assert excinfo.value.details["code"] == "knob_rate_limited"

    harness.clock.advance(180.0)  # 180s × 0.2/分钟 = 0.6 预算
    resumed = harness.prepare(knob=0.6)
    assert resumed["bindings"]
    assert harness.service.knob_audit[-1]["c"] == pytest.approx(DEFAULT_C_MAX * 0.36)


# --------------------------------------------------------------------------
# 审计与确定性
# --------------------------------------------------------------------------
def test_audit_row_carries_knob_contract_fields(qwen36):
    """审计行必须有 `knob / c / c_max / gamma / config_version / trace_id` 六个口径字段。"""
    harness = Harness(qwen36, config={"knob": {"global_c_max": 0.5, "gamma": 2.0}})

    harness.prepare(knob=0.5)

    row = harness.service.knob_audit[-1]
    for key in ("knob", "c", "c_max", "gamma", "config_version", "trace_id"):
        assert key in row, key
    assert row["knob"] == pytest.approx(0.5)
    assert row["c"] == pytest.approx(DEFAULT_C_MAX * 0.25)
    assert row["c_max"] == pytest.approx(DEFAULT_C_MAX)
    assert row["gamma"] == pytest.approx(DEFAULT_GAMMA)
    assert row["trace_id"] == INTENT["trace_id"]
    assert row["config_version"] == (
        f"{affect_decision.KNOB_VERSION}+{affect_decision.DECISION_VERSION}"
    )
    assert row["inject"] is True
    assert row["candidates"][0]["candidate_id"]
    assert row["steer_request_id"] == harness.allocator.epoch * affect.REQUEST_ID_STRIDE + 1


def test_audit_property_returns_copies(qwen36):
    """`knob_audit` 返回副本：外部改写不得污染服务内部审计链。"""
    harness = Harness(qwen36)
    harness.prepare(knob=0.5)

    snapshot = harness.service.knob_audit
    snapshot[-1]["c"] = -1.0

    assert harness.service.knob_audit[-1]["c"] != -1.0


def test_knob_path_is_deterministic(qwen36):
    """同旋钮 + 同输入 → 审计行与候选 hash 逐字段相同（无 wall clock 依赖）。"""
    first = Harness(qwen36)
    second = Harness(qwen36)

    one = first.prepare(knob={"emotion_intensity": 0.4, "layer": 20, "mode": "enabled"})
    two = second.prepare(knob={"emotion_intensity": 0.4, "layer": 20, "mode": "enabled"})

    assert one["precheck"]["candidates"] == two["precheck"]["candidates"]
    assert first.service.knob_audit == second.service.knob_audit


def test_knob_audit_fields_helper_matches_resolve(qwen36):
    """`knob_audit_fields` 是审计六字段的单一来源（precheck 与判定共用口径）。"""
    knob = resolve_knob({"emotion_intensity": 0.75, "layer": 20}, trace_id="trace-helper")

    fields = affect_decision.knob_audit_fields(knob)

    assert set(fields) == {"knob", "c", "c_max", "gamma", "config_version", "trace_id"}
    assert fields["knob"] == pytest.approx(0.75)
    assert fields["c"] == pytest.approx(knob["c"])
    assert fields["c_max"] == pytest.approx(knob["c_max_effective"])
    assert fields["trace_id"] == "trace-helper"
