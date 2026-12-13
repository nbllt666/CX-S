"""T7：CX-S 侧 precheck/binding 服务层（38 项）。

分组与计数（对齐 `.trae/specs/implement-motivation-affect-engine/contracts/design/
t7_precheck_service.md` §7.1）：

| 组 | 用例 | 数量 |
|---|---|---|
| 双轨 | A1–A4 | 4 |
| request id | B1–B6 | 6 |
| agent 映射 | C1–C4 | 4 |
| A10 / hash | D1–D6 | 6 |
| 状态机 | E1–E6 | 6 |
| 能力 | F1–F4 | 4 |
| 删除 | G1–G3 | 3 |
| 边界 | H1–H5 | 5 |

覆盖任务点名的负向场景：未映射 / 过期 / 重放 / 冲突 / 超增益 / 未标定 / A10 失效 /
模型不符 / 伪造 request id。

期望 hash 一律取自 `fixtures/golden/*.sha256`（禁手写），A10 报告按 payload 现算，
负向用例只**钉住旧值**（不构造假的"通过"结论）。
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Mapping

import pytest

from cx_serve import affect
from cx_serve import decision_runtime
from cx_steer import affect as steer_affect
from cx_steer.ids import load_pairs
from cx_steer.types import CalibData, CalibLayer, Preset

ROOT = Path(__file__).resolve().parents[1]
SPEC_ROOT = ROOT / ".trae" / "specs" / "implement-motivation-affect-engine"
GOLDEN_DIR = SPEC_ROOT / "contracts" / "fixtures" / "golden"
SCHEMA_PATH = ROOT / "public" / "schema" / "motivation_v2.schema.json"

#: q36 实测 registry（与 T4 向量同一份 pairs.json 口径）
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

PRESET = Preset(name="t7-draft", version=7, k_add=1.0, epsilon_gdn=0.05, epsilon_qsa=0.07)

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

#: 三个方向同时命中（valence_neg / calm_neg / focus_neg），总增益 2.5 → 等比缩放
EPISODE = {
    "valence": -0.6,
    "arousal": 0.9,
    "control": 0.4,
    "certainty": 0.2,
    "confidence": 0.9,
    "state_version": 7,
}

#: 中性 episode：无规则命中（H5 零候选）
NEUTRAL_EPISODE = {
    "valence": 0.0,
    "arousal": 0.5,
    "control": 0.5,
    "certainty": 0.5,
    "confidence": 0.9,
    "state_version": 7,
}

INTENT = {
    "intent_id": "intent-1",
    "intent_version": 3,
    "state_version": 7,
    "cxo_agent_id": "agent-1",
    "ttl_s": 30,
}

MAPPING_CONFIG = {
    "registry": {
        "slots": dict(PAIRS["slots"]),
        "calibrated": {dir_id: [1, 2] for dir_id in steer_affect.DIRECTION_ALLOWLIST},
    },
    "gate": {"now_ts": 0.0},
}


# --------------------------------------------------------------------------
# 夹具
# --------------------------------------------------------------------------
class Clock:
    """可推进的确定性时钟（不用 sleep 就能测 TTL）。"""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.value = float(start)

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> float:
        self.value += float(seconds)
        return self.value


def model_block(profile, *, engine: str = "strata_q36", compat: str = "3" * 64) -> dict[str, Any]:
    return {
        "tag": profile.model_tag,
        "engine": engine,
        "engine_patch_sha256": "1" * 64,
        "main_weights_sha256": "2" * 64,
        "vision_weights_sha256": None,
        "compat_sha256": compat,
    }


def make_calib(profile) -> CalibData:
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


def make_ctx(profile, *, engine: str = "strata_q36", kappa: float = 0.8,
             agent_id: int = 11, compat: str = "3" * 64) -> steer_affect.SteeringContext:
    return steer_affect.SteeringContext(
        profile=profile,
        registry=load_pairs(PAIRS),
        calib=make_calib(profile),
        preset=PRESET,
        model=model_block(profile, engine=engine, compat=compat),
        sources=dict(SOURCES),
        vector_table_sha256=dict(VECTOR_TABLE),
        agent_id=agent_id,
        rules_version=3,
        request_id=0,
        kappa=kappa,
    )


def compiler_for(profile, **kwargs) -> Callable[[Any], steer_affect.ExecutionArtifact]:
    ctx = make_ctx(profile, **kwargs)
    return lambda candidate: steer_affect.compile_candidate(candidate, ctx)


class Attestations:
    """按实际 payload 现算"通过态" A10 报告；负向用例用 pin_* 钉住旧值。"""

    def __init__(
        self,
        *,
        verdict: str = "pass",
        a10_status: str = "passed",
        coverage: Mapping[str, Any] | None = None,
        report_sha256: str = "a" * 64,
        model_tag: str | None = None,
        engine: str | None = None,
        source_overrides: Mapping[str, str] | None = None,
        pin_hash: str | None = None,
    ) -> None:
        self.verdict = verdict
        self.a10_status = a10_status
        self.coverage = dict(coverage) if coverage else {"mode": "exact", "spec_count": 1,
                                                         "probe_count": 4}
        self.report_sha256 = report_sha256
        self.model_tag = model_tag
        self.engine = engine
        self.source_overrides = dict(source_overrides or {})
        self.pin_hash = pin_hash

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        sources = dict(payload.get("sources") or {})
        model = dict(payload.get("model") or {})
        digest = self.pin_hash or steer_affect.execution_hash(payload)
        attestation = {
            "a10_attestation_id": "a10-test",
            "candidate_execution_hash": digest,
            "report_sha256": self.report_sha256,
            "verdict": self.verdict,
            "a10_status": self.a10_status,
            "coverage": dict(self.coverage),
            "model_tag": model.get("tag") if self.model_tag is None else self.model_tag,
            "engine": model.get("engine") if self.engine is None else self.engine,
            "dir_registry_sha256": sources.get("dir_registry_sha256"),
            "calib_sha256": sources.get("calib_sha256"),
            "a10_probe_set_sha256": sources.get("a10_probe_set_sha256"),
        }
        attestation.update(self.source_overrides)
        return attestation


class Harness:
    """一次装配的全部部件（供用例分别断言服务层 / store / allocator）。"""

    def __init__(self, profile, *, mapping=None, attestations=None, compiler=None,
                 config=None, persist=None, mapping_config=None, clock=None, epoch=3):
        self.clock = clock or Clock()
        self.allocator = affect.RequestIdAllocator(epoch=epoch, clock=self.clock)
        self.agents = affect.AgentMapper(
            {"agent-1": 11} if mapping is None else mapping
        )
        self.store = affect.BindingStore(persist=persist, clock=self.clock)
        self.a10_cache = affect.AttestationCache(clock=self.clock)
        self.service = affect.PrecheckService(
            allocator=self.allocator,
            agents=self.agents,
            compiler=compiler or compiler_for(profile),
            attestations=attestations or Attestations(),
            store=self.store,
            a10_cache=self.a10_cache,
            mapping_config=mapping_config or MAPPING_CONFIG,
            config={"intent_ttl_s": 30, "a10_cache_ttl_s": 300, **dict(config or {})},
            clock=self.clock,
        )

    # ------------------------------------------------------------ 便捷入口
    def prepare(self, intent: Mapping[str, Any] | None = None,
                episode: Mapping[str, Any] | None = None, state_version: int = 7,
                **kwargs) -> dict[str, Any]:
        return self.service.prepare(
            dict(intent or INTENT), dict(episode or EPISODE), state_version, **kwargs
        )

    def binding_id(self, response: Mapping[str, Any], index: int = 0) -> str:
        return str(response["bindings"][index]["binding_id"])


def expect_error(code: str, status: int | None = None):
    """断言 `ServiceError` 的错误码（可选同时断言 HTTP 数值）。"""
    return _ErrorChecker(code, status)


class _ErrorChecker:
    def __init__(self, code: str, status: int | None) -> None:
        self.code = code
        self.status = status
        self._ctx = None

    def __enter__(self):
        self._ctx = pytest.raises(affect.ServiceError)
        excinfo = self._ctx.__enter__()
        self._info = excinfo
        return excinfo

    def __exit__(self, exc_type, exc, tb):
        handled = self._ctx.__exit__(exc_type, exc, tb)
        error = self._info.value
        assert error.code == self.code, f"期望 {self.code}，实际 {error.code}: {error.message}"
        if self.status is not None:
            assert error.status == self.status, f"期望 HTTP {self.status}，实际 {error.status}"
        assert error.retry in {
            "no",
            "same_request_limited",
            "after_repair",
            "rearbitrate",
            "safe_restart_once",
            "poll",
        }, f"retry 未命中六值枚举: {error.retry!r}"
        return handled


@pytest.fixture()
def harness(qwen36):
    return Harness(qwen36)


# --------------------------------------------------------------------------
# A 组：双轨（4）
# --------------------------------------------------------------------------
def test_a1_legacy_body_has_no_binding_id_and_keeps_runtime_request_id(harness):
    """A1：旧轨（无 `binding_id`）不进入新代码路径，request_id 仍由 runtime 分配。"""
    body = {"model": "cx-serve", "messages": [{"role": "user", "content": "hi"}],
            "steer": {"units": []}}

    decision = affect.resolve_track(body, allocator=harness.allocator, agents=harness.agents)

    assert decision.track == "legacy"
    # 旧轨的 request_id 来自 `_Runtime.next_request_id()`，本模块不得代填
    assert decision.request_id is None
    assert decision.cx_agent_id is None
    assert decision.binding_id is None
    assert len(harness.allocator) == 0


def test_a2_legacy_client_request_id_override_is_not_consumed(harness):
    """A2：旧轨 `steer.request_id=7` 覆盖仍成立，但服务层不读取、不改写。"""
    body = {"model": "cx-serve", "messages": [], "steer": {"request_id": 7}}

    decision = affect.resolve_track(body, allocator=harness.allocator, agents=harness.agents)

    assert decision.track == "legacy"
    assert body["steer"]["request_id"] == 7  # 原样保留（steering.prepare 的 eff_request 口径）
    assert decision.request_id is None
    with expect_error("request_id_not_issued", 409):
        harness.allocator.lookup(7)


def test_a3_old_request_id_cannot_be_exchanged_for_binding(harness):
    """A3：用旧 direct request id 构造的 binding_id 调 E2 → 409 `request_id_not_issued`。"""
    body = {"binding_id": "bind-7-c1", "steer_request_id": 7}

    with expect_error("request_id_not_issued", 409):
        affect.resolve_track(body, allocator=harness.allocator, agents=harness.agents)


def test_a4_precheck_body_must_not_carry_steer_request_id(harness):
    """A4：E1 请求体自带 `steer_request_id` → 409 `request_id_not_issued`。"""
    intent = dict(INTENT, steer_request_id=1002)

    with expect_error("request_id_not_issued", 409):
        harness.prepare(intent=intent)
    assert len(harness.allocator) == 0


# --------------------------------------------------------------------------
# B 组：request id（6）
# --------------------------------------------------------------------------
def test_b1_first_request_id_equals_epoch_stride_plus_one(harness):
    """B1：首签 = `epoch*1e9+1`，且响应是合法 `precheckResponse`。"""
    response = harness.prepare()

    expected = 3 * affect.REQUEST_ID_STRIDE + 1
    assert response["precheck"]["steer_request_id"] == expected
    assert response["bindings"][0]["steer_request_id"] == expected
    assert _validate_precheck_response(response) == []

    again = harness.prepare()
    assert again["precheck"]["steer_request_id"] == expected + 1


def test_b2_restart_bumps_epoch_and_never_reissues(tmp_path):
    """B2：重启换代次 → 新 id > 旧 id 且 epoch+1（旧 id 不再可签）。"""
    epoch_path = tmp_path / "precheck_epoch.json"
    epoch_path.write_text(json.dumps({"epoch": 9}), encoding="utf-8")

    first = affect.RequestIdAllocator(epoch_path)
    old_id = first.next_request_id()
    assert first.epoch == 10
    assert old_id == 10 * affect.REQUEST_ID_STRIDE + 1

    second = affect.RequestIdAllocator(epoch_path)
    new_id = second.next_request_id()
    assert second.epoch == 11
    assert new_id > old_id
    assert new_id == 11 * affect.REQUEST_ID_STRIDE + 1
    with expect_error("request_id_not_issued", 409):
        second.lookup(old_id)


def test_b3_same_binding_replay_is_rejected(harness):
    """B3：同一条 binding 二次提交（重放）→ 409 `decision_binding_rejected`。"""
    response = harness.prepare()
    binding_id = harness.binding_id(response)
    request_id = response["precheck"]["steer_request_id"]

    harness.store.select(binding_id)
    harness.store.commit(binding_id)
    with expect_error("decision_binding_rejected", 409):
        harness.store.commit(binding_id)

    harness.allocator.consume(request_id)
    with expect_error("decision_binding_rejected", 409):
        harness.allocator.consume(request_id)


def test_b4_stale_state_version_is_rejected(harness):
    """B4：旧 `state_version` 重放 → 409 `intent_state_version_stale`。"""
    harness.prepare()  # state_version=7 正常

    with expect_error("intent_state_version_stale", 409):
        harness.prepare(intent=dict(INTENT, state_version=6), state_version=7)


def test_b5_bind_after_issued_ttl_expired(harness):
    """B5：issued 缓存过期后 bind → 409 `intent_expired`。"""
    response = harness.prepare()
    request_id = response["precheck"]["steer_request_id"]

    harness.clock.advance(31)
    with expect_error("intent_expired", 409):
        harness.allocator.consume(request_id)
    assert len(harness.allocator) == 0  # 过期项已惰性清理


def test_b6_forged_huge_request_id_is_not_issued(harness):
    """B6：伪造超大 id（落在合法数值区间也无效）→ 409 `request_id_not_issued`。"""
    with expect_error("request_id_not_issued", 409):
        harness.allocator.lookup(2**62)
    with expect_error("request_id_not_issued", 409):
        affect.resolve_track(
            {"binding_id": "bind-x", "steer_request_id": 2**62},
            allocator=harness.allocator,
            agents=harness.agents,
        )


# --------------------------------------------------------------------------
# C 组：agent 映射（4）
# --------------------------------------------------------------------------
def test_c1_unmapped_agent_is_rejected(harness):
    """C1：映射表不含该 id → 422 `agent_mapping_missing`（retry=after_repair）。"""
    with expect_error("agent_mapping_missing", 422) as excinfo:
        harness.prepare(intent=dict(INTENT, cxo_agent_id="agent-unknown"))

    error = excinfo.value
    assert error.retry == "after_repair"
    assert error.details == {
        "cxo_agent_id": "agent-unknown",
        "mapping_version": harness.agents.mapping_version,
    }


def test_c2_empty_mapping_never_falls_back_to_agent_one(qwen36):
    """C2：映射表为空 `{}` → 422，**不得**落 1。"""
    harness = Harness(qwen36, mapping={})

    with expect_error("agent_mapping_missing", 422):
        harness.prepare()
    assert harness.agents.snapshot()["entries"] == {}
    assert len(harness.allocator) == 0


def test_c3_mapping_hit_records_audit_and_version(harness):
    """C3：映射命中 → 审计含 `cxo→cx` 与 `mapping_version`。"""
    response = harness.prepare()

    request_id = response["precheck"]["steer_request_id"]
    record = harness.allocator.lookup(request_id)
    assert record.cxo_agent_id == "agent-1"
    assert record.cx_agent_id == 11

    loaded = harness.agents.audit[0]
    assert loaded["event"] == "loaded"
    assert loaded["mapping_version"] == harness.agents.mapping_version
    assert len(loaded["mapping_version"]) == 16


def test_c4_mapping_replace_audits_from_to_and_drops_old_value(harness):
    """C4：映射变更 → 审计 `from/to` 两条，旧值不再生效。"""
    harness.prepare()
    before = len(harness.agents.audit)

    version = harness.agents.replace({"agent-1": 12, "agent-2": 13})

    rows = harness.agents.audit[before:]
    changed = [row for row in rows if row["event"] == "changed"]
    added = [row for row in rows if row["event"] == "added"]
    assert changed and changed[0]["cxo_agent_id"] == "agent-1"
    assert changed[0]["from_cx_agent_id"] == 11
    assert changed[0]["to_cx_agent_id"] == 12
    assert added and added[0]["cxo_agent_id"] == "agent-2"
    assert changed[0]["mapping_version"] == version != harness.agents.audit[0]["mapping_version"]
    assert harness.agents.resolve("agent-1") == 12  # 旧值 11 不再生效


# --------------------------------------------------------------------------
# D 组：A10 / hash（6）
# --------------------------------------------------------------------------
def test_d1_golden_q36_hash_is_reproduced(qwen36):
    """D1：hash 复算一致（期望值取 `fixtures/golden/*.sha256`，禁手写）。"""
    payload = json.loads((GOLDEN_DIR / "candidate_execution.q36_minimal.json").read_text("utf-8"))
    expected = (GOLDEN_DIR / "candidate_execution.q36_minimal.sha256").read_text("utf-8").strip()
    artifact = steer_affect.ExecutionArtifact(payload=payload, candidate_execution_hash=expected)
    harness = Harness(
        qwen36,
        compiler=lambda candidate: artifact,
        attestations=Attestations(pin_hash=expected),
    )

    response = harness.prepare()

    candidate = response["precheck"]["candidates"][0]
    assert candidate["candidate_execution_hash"] == expected
    assert candidate["a10_status"] == "passed"
    assert response["bindings"][0]["candidate_execution_hash"] == expected
    assert response["bindings"][0]["a10_attestation_id"] == "a10-test"


def test_d2_tampered_layer_with_unchanged_report_is_rejected(qwen36):
    """D2：报告不变、执行字段变（layer）→ 409 `candidate_hash_mismatch`。"""
    base = compiler_for(qwen36)(_first_candidate(qwen36))
    reported = base.candidate_execution_hash
    tampered = copy.deepcopy(base.payload)
    tampered["steer"]["units"][0]["layer"] = 6
    artifact = steer_affect.ExecutionArtifact(payload=tampered, candidate_execution_hash=reported)
    harness = Harness(
        qwen36,
        compiler=lambda candidate: artifact,
        attestations=Attestations(pin_hash=reported),
    )

    # 单点：报告不变、执行字段变 → hash 比对失败（篡改只能由 hash 发现）
    with expect_error("candidate_hash_mismatch", 409) as direct:
        affect.verify_attestation(tampered, Attestations(pin_hash=reported)(tampered))
    assert direct.value.details["reported"] == reported
    assert direct.value.details["recomputed"] != reported

    with expect_error("candidate_hash_mismatch", 409) as excinfo:
        harness.prepare()

    details = excinfo.value.details
    assert details["filtered_candidates"][0]["error_code"] == "candidate_hash_mismatch"
    assert len(harness.store) == 0  # 全过滤 → 不签发任何 binding


def test_d3_missing_attestation_is_unavailable(qwen36):
    """D3：attestation 缺失（删报告）→ 409 `a10_unavailable`。"""
    harness = Harness(qwen36, attestations=lambda payload: None)

    with expect_error("a10_unavailable", 409) as excinfo:
        harness.prepare()

    assert excinfo.value.details["filtered_candidates"][0]["error_code"] == "a10_unavailable"
    assert len(harness.store) == 0


def test_d4_coverage_envelope_is_rejected(qwen36):
    """D4：`spec_count=2` 的包络覆盖 → 409 `a10_coverage_mismatch`。"""
    harness = Harness(
        qwen36,
        attestations=Attestations(
            coverage={"mode": "exact", "spec_count": 2, "candidate_ids": ["c1", "c2"],
                      "probe_count": 4}
        ),
    )

    with expect_error("a10_coverage_mismatch", 409) as excinfo:
        harness.prepare()

    detail = excinfo.value.details["filtered_candidates"][0]
    assert detail["error_code"] == "a10_coverage_mismatch"
    assert detail["coverage"]["spec_count"] == 2


def test_d5_four_stream_write_weight_length_mismatch(qwen36, qwen4):
    """D5：q4 `write_weight` 截为 1 → 422 `motivation_event_invalid`（R5 缺口显式化）。"""
    base = compiler_for(qwen4, engine="strata_q4", kappa=0.5)(_first_candidate(qwen4))
    truncated = copy.deepcopy(base.payload)
    assert len(truncated["steer"]["units"][0]["write_weight"]) == 4
    truncated["steer"]["units"][0]["write_weight"] = [0.25]
    artifact = steer_affect.ExecutionArtifact(payload=truncated, candidate_execution_hash="")
    harness = Harness(
        qwen4,
        compiler=lambda candidate: artifact,
        attestations=Attestations(pin_hash=base.candidate_execution_hash),
    )

    with expect_error("motivation_event_invalid", 422) as excinfo:
        harness.prepare()

    assert excinfo.value.details["code"] == "write_weight_length_mismatch"


def test_d6_cache_hit_then_sources_change_invalidates(qwen36):
    """D6：缓存命中可复用；sources（calib）变 → 缓存失效且重算不匹配 → `a10_unavailable`。"""
    harness = Harness(qwen36)
    first = harness.prepare()
    assert harness.a10_cache.hits == 0

    second = harness.prepare()
    assert harness.a10_cache.hits == first["precheck"]["candidates"].__len__()
    assert second["precheck"]["candidates"][0]["candidate_execution_hash"] == (
        first["precheck"]["candidates"][0]["candidate_execution_hash"]
    )

    # 换标定来源：报告未更新（仍钉旧 calib_sha256）→ 缓存失效 + 重算不匹配
    old_sources = dict(SOURCES)
    new_sources = dict(SOURCES, calib_sha256="9" * 64)
    ctx = make_ctx(qwen36)
    new_ctx = steer_affect.SteeringContext(
        profile=qwen36,
        registry=ctx.registry,
        calib=ctx.calib,
        preset=ctx.preset,
        model=ctx.model,
        sources=new_sources,
        vector_table_sha256=ctx.vector_table_sha256,
        agent_id=ctx.agent_id,
        rules_version=ctx.rules_version,
        request_id=ctx.request_id,
        kappa=ctx.kappa,
    )
    changed = steer_affect.compile_candidate(_first_candidate(qwen36), new_ctx)
    assert changed.candidate_execution_hash != first["precheck"]["candidates"][0][
        "candidate_execution_hash"
    ]

    harness.service.compiler = lambda candidate: changed
    harness.service.attestations = Attestations(
        pin_hash=changed.candidate_execution_hash,
        source_overrides={"calib_sha256": old_sources["calib_sha256"]},
    )
    before_misses = harness.a10_cache.misses
    with expect_error("a10_unavailable", 409):
        harness.prepare()
    assert harness.a10_cache.misses > before_misses  # 新 hash + 新指纹 → 自然 miss
    # 失效后不留命中项：失败候选的摘要不得留在缓存里
    fingerprint = affect.source_fingerprint(changed.payload)
    assert harness.a10_cache.get(changed.candidate_execution_hash, fingerprint) is None


# --------------------------------------------------------------------------
# E 组：状态机（6）
# --------------------------------------------------------------------------
def test_e1_prepared_to_committed_skip_is_rejected(harness):
    """E1：prepared→committed 跳级（B07）→ 409 `decision_binding_rejected`。"""
    response = harness.prepare()

    with expect_error("decision_binding_rejected", 409) as excinfo:
        harness.store.commit(harness.binding_id(response))

    assert excinfo.value.details["from_status"] == "prepared"
    assert excinfo.value.details["to_status"] == "committed"


def test_e2_terminal_and_regressive_edges_are_locked(harness):
    """E2：8 条非法迁移逐行锁定（B07–B14，含 committed 回退）。"""
    for (from_status, to_status), code in affect.BINDING_ILLEGAL_CODES.items():
        with expect_error(code, 409):
            harness.store.assert_transition(from_status, to_status)
    # 合法 6 条（B01–B06）不得被误判
    for edge in affect.BINDING_TRANSITIONS:
        harness.store.assert_transition(*edge)
    assert len(affect.BINDING_TRANSITIONS) + len(affect.BINDING_ILLEGAL_CODES) == 14

    # committed 回退（B10）在真实记录上同样被拒
    response = harness.prepare()
    binding_id = harness.binding_id(response)
    harness.store.select(binding_id)
    harness.store.commit(binding_id)
    assert harness.store.get(binding_id).status == "committed"
    with expect_error("decision_binding_rejected", 409):
        harness.store.cancel(binding_id)


def test_e3_expired_to_committed_is_intent_expired(harness):
    """E3：expired→committed（B13）→ 409 `intent_expired`。"""
    response = harness.prepare()
    binding_id = harness.binding_id(response)

    harness.clock.advance(31)
    assert binding_id in harness.store.sweep()
    with expect_error("intent_expired", 409):
        harness.store.commit(binding_id)


def test_e4_single_active_conflict_lets_one_win(harness):
    """E4：单活动冲突 → 一成一败（409 `single_active_violation`）。"""
    first = harness.binding_id(harness.prepare())
    second = harness.binding_id(harness.prepare())

    assert harness.store.select(first).status == "selected"
    with expect_error("decision_binding_rejected", 409) as excinfo:
        harness.store.select(second)

    assert excinfo.value.details["reason"] == "single_active_violation"
    assert excinfo.value.details["active_binding_id"] == first
    assert harness.store.get(second).status == "prepared"  # 不排队、不覆盖


def test_e5_ttl_sweep_expires_and_audits(harness):
    """E5：TTL 清扫 → `status=expired` + 审计 `sweep` 行。"""
    response = harness.prepare()
    binding_id = harness.binding_id(response)

    harness.clock.advance(31)
    expired = harness.store.sweep()

    assert set(expired) == {binding["binding_id"] for binding in response["bindings"]}
    assert harness.store.get(binding_id).status == "expired"
    sweeps = [row for row in harness.store.audit if row["event"] == "expire"]
    assert sweeps and sweeps[0]["from_status"] == "prepared"
    assert sweeps[0]["to_status"] == "expired"


def test_e6_cancel_then_bind_is_rejected(harness):
    """E6：cancel 后再 bind（B12）→ 409 `decision_binding_rejected`。"""
    response = harness.prepare()
    binding_id = harness.binding_id(response)

    assert harness.store.cancel(binding_id, reason="client_cancel").status == "cancelled"
    with expect_error("decision_binding_rejected", 409):
        harness.store.select(binding_id)
    assert harness.store.get(binding_id).status == "cancelled"
    assert any(row.get("reason") == "client_cancel" for row in harness.store.audit)


# --------------------------------------------------------------------------
# F 组：能力（4）
# --------------------------------------------------------------------------
def test_f1_qwen4_is_unsupported_for_affect(qwen36):
    """F1：Qwen4 档（四流）→ 409 `unsupported_model_for_affect`。"""
    harness = Harness(
        qwen36,
        mapping_config={
            "registry": MAPPING_CONFIG["registry"],
            "gate": {"now_ts": 0.0},
            "profile": {"model_tag": "qwen4-35b-a3b", "n_streams": 4},
        },
    )

    with expect_error("unsupported_model_for_affect", 409):
        harness.prepare()
    assert len(harness.store) == 0


def test_f2_model_tag_mismatch_carries_parent_code(harness):
    """F2：`model_tag` 不符 → 409 `model_mismatch` + `parent_code=model_incompatible`。"""
    harness.service.attestations = Attestations(model_tag="qwen3.8-flash-next")

    with expect_error("model_mismatch", 409) as excinfo:
        harness.prepare()

    error = excinfo.value
    assert error.parent_code == "model_incompatible"
    envelope = error.to_envelope("trace-f2")
    assert envelope["error_code"] == "model_mismatch"
    assert envelope["parent_code"] == "model_incompatible"
    assert envelope["retry"] == "after_repair"
    assert set(envelope) >= {"schema_version", "error_code", "message", "retry", "trace_id"}


def test_f3_compat_mismatch_carries_parent_code(harness):
    """F3：`compat_sha256` 不符 → 409 `compat_mismatch` + 父码。"""
    harness.service.config["compat_sha256"] = "9" * 64

    with expect_error("compat_mismatch", 409) as excinfo:
        harness.prepare()

    assert excinfo.value.parent_code == "model_incompatible"
    assert excinfo.value.to_envelope()["parent_code"] == "model_incompatible"


def test_f4_capabilities_report_bind_ack_and_ac14(qwen36):
    """F4：能力查询 `bind_ack=false` 时 `ac14_proven=false`；开启后才为 true。"""
    off = affect.capabilities(agent_mapping=Harness(qwen36).agents)
    assert off["decision"]["bind_ack"] is False
    assert off["decision"]["ac14_proven"] is False
    assert off["vllm"]["status"] == "planned"
    assert off["tap"]["supported"] is True
    assert off["visual"]["supported"] is True
    assert off["affect"]["q36"] is True and off["affect"]["q4"] is False

    on = affect.capabilities(n_streams=4, bind_ack=True)
    assert on["affect"]["q4"] is True and on["affect"]["q36"] is False
    assert on["decision"]["bind_ack"] is True and on["decision"]["ac14_proven"] is True

    null_runtime = decision_runtime.NullDecisionRuntime(bind_ack=True)
    caps = null_runtime.capabilities()
    assert caps["bind_ack"] is True
    assert caps["ac14_proven"] is False  # 未接入引擎时不得声称 AC-14
    assert caps["bind_status_values"] == list(decision_runtime.BIND_STATUSES)


# --------------------------------------------------------------------------
# G 组：删除（3）
# --------------------------------------------------------------------------
def test_g1_delete_without_authorization_is_forbidden():
    """G1：删除无授权（空授权范围）→ 403 `privacy_authorization_required`。"""
    store = affect.DeletionStore()

    with expect_error("privacy_authorization_required", 403):
        store.submit("del-1", authorized=False)
    assert store._receipts == {}  # 未授权不得建回执


def test_g2_duplicate_deletion_id_is_in_progress_and_receipt_unchanged():
    """G2：同 `deletion_id` 重复提交 → 409 `deletion_in_progress`，回执不被改写。"""
    store = affect.DeletionStore()
    receipt = store.submit("del-2", authorized=True)
    store.start("del-2")
    snapshot = receipt.to_public()

    with expect_error("deletion_in_progress", 409):
        store.submit("del-2", authorized=True)

    assert store.get("del-2").to_public() == snapshot
    assert snapshot["status"] == "propagating"
    assert snapshot["deletion_epoch"] == 1


def test_g3_one_side_failure_is_deletion_failed_with_retry_at():
    """G3：一侧删除失败 → 503 `deletion_failed` + `next_retry_at` 非空。"""
    store = affect.DeletionStore()
    store.submit("del-3", authorized=True)
    store.start("del-3")

    with expect_error("deletion_failed", 503) as excinfo:
        store.fail("del-3", failures=["cxo_timeout"], retry_at="2026-12-12T12:00:05Z")

    details = excinfo.value.details
    assert details["status"] == "pending_retry"
    assert details["next_retry_at"] == "2026-12-12T12:00:05Z"
    assert store.get("del-3").status == "pending_retry"
    # 失败后不得跳级到 deleted（D11）
    with expect_error("deletion_failed", 503):
        store.finish("del-3", cx_s_delete_ok=True, all_old_refs_unreadable=True)
    for (from_status, to_status), code in affect.DELETION_ILLEGAL_CODES.items():
        with expect_error(code, 409 if code == "deletion_in_progress" else 503):
            store.assert_transition(from_status, to_status)
    assert len(affect.DELETION_TRANSITIONS) + len(affect.DELETION_ILLEGAL_CODES) == 14


# --------------------------------------------------------------------------
# H 组：边界（5）
# --------------------------------------------------------------------------
def test_h1_uncalibrated_direction_is_filtered_with_internal_reason(qwen36):
    """H1：方向未标定 → 200，该方向被过滤，内部原因**不外泄为错误码**。"""
    calibrated = {dir_id: [1, 2] for dir_id in steer_affect.DIRECTION_ALLOWLIST}
    calibrated.pop("valence_neg")
    harness = Harness(
        qwen36,
        mapping_config={
            "registry": {"slots": dict(PAIRS["slots"]), "calibrated": calibrated},
            "gate": {"now_ts": 0.0},
        },
    )

    response = harness.prepare()

    selection = harness.service.last_selection
    assert selection is not None
    assert "direction_uncalibrated:valence_neg" in selection.unavailable
    assert all("valence_neg" not in cand["direction_ids"]
               for cand in response["precheck"]["candidates"])
    assert response["bindings"]  # 其余方向仍可注入
    # 内部原因不进 error_code（也不出现在响应体）
    assert "error_code" not in json.dumps(response)
    assert "direction_uncalibrated" in affect.INTERNAL_REASONS
    assert "direction_uncalibrated" not in affect.RETRY_BY_CODE


def test_h2_gain_over_limit_is_scaled_not_an_error(harness):
    """H2：超增益（Σweight=2.5）→ 200，等比缩放，**非错误**。"""
    response = harness.prepare()

    selection = harness.service.last_selection
    assert selection is not None and selection.gain_scaled is True
    assert selection.gain_factor < 1.0
    assert sum(direction.weight for direction in selection.directions) <= 1.0 + 1e-9
    assert len(response["precheck"]["candidates"]) == len(response["bindings"]) == 3


def test_h3_client_supplied_coefficients_are_rejected(harness):
    """H3：客户端下发 `alpha_abs`/`g_raw` → 422 `motivation_event_invalid`（禁止字段）。"""
    intent = dict(
        INTENT,
        direction_selection={
            "mode": "affect",
            "directions": [{"dir_id": "calm_neg", "alpha_abs": 0.4, "g_raw": 1.2}],
        },
    )

    with expect_error("motivation_event_invalid", 422) as excinfo:
        harness.prepare(intent=intent)

    forbidden = excinfo.value.details["forbidden_fields"]
    assert "direction_selection.directions[].alpha_abs" in forbidden
    assert "direction_selection.directions[].g_raw" in forbidden


def test_h4_persist_failure_is_503(qwen36):
    """H4：binding 落盘失败 → 503 `motivation_persist_error`。"""

    def boom(event: str, row: Mapping[str, Any]) -> None:
        raise OSError("read-only filesystem")

    harness = Harness(qwen36, persist=boom)

    with expect_error("motivation_persist_error", 503):
        harness.prepare()
    assert len(harness.store) == 1  # 已写入内存但未落盘 → 调用方不得当作已提交


def test_h5_zero_candidates_returns_empty_bindings(harness):
    """H5：零候选（中性 episode）→ 200，`bindings=[]`，chat 可 null 继续。"""
    response = harness.prepare(episode=NEUTRAL_EPISODE)

    assert response["precheck"]["candidates"] == []
    assert response["bindings"] == []
    assert response["precheck"]["steer_request_id"] == 3 * affect.REQUEST_ID_STRIDE + 1
    assert harness.service.last_selection is not None
    assert harness.service.last_selection.candidates == ()
    assert len(harness.store) == 0


# --------------------------------------------------------------------------
# 辅助
# --------------------------------------------------------------------------
def _first_candidate(profile) -> Any:
    """取一个真实候选（用于构造篡改制品）。"""
    selection = steer_affect.select_directions(dict(EPISODE), None, MAPPING_CONFIG)
    assert selection.candidates
    return selection.candidates[0]


def _validate_precheck_response(response: Mapping[str, Any]) -> list[str]:
    """用 `public/schema/motivation_v2.schema.json#/definitions/precheckResponse` 校验响应。"""
    jsonschema = pytest.importorskip("jsonschema")
    document = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    root = dict(document)
    root["$ref"] = "#/definitions/precheckResponse"
    validator = jsonschema.Draft7Validator(root)
    return [error.message for error in validator.iter_errors(response)]
