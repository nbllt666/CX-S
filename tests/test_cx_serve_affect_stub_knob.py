"""接口存根补全：`PrecheckService.prepare` 的 `knob` 参数与实现逐参数一致。

口径：T6d 给实现加了可选 `knob`，但 `public/interface_stub/cx_serve/affect.pyi` 未声明；
`tools/check_public_contracts.py` 只把"实现侧额外可选参数"视为兼容（不报错），
因此契约文本会静默落后于实现。本文件钉住三件事：

| 用例 | 断言 |
|---|---|
| 签名一致 | 存根声明的 `prepare` 参数（名称 / 种类 / 默认值有无）与实现逐项相等 |
| knob 可选 | `knob` 为 keyword-only、默认 `None`；`DEFAULT_KNOB_POLICY` 已在存根声明 |
| 旧调用 | 不传 `knob` 走既有路径：有 binding、hash 未缩放、无旋钮审计行 |
"""

from __future__ import annotations

import ast
import hashlib
import inspect
from pathlib import Path
from typing import Any, Callable, Mapping

from cx_serve import affect
from cx_steer import affect as steer_affect
from cx_steer.ids import load_pairs
from cx_steer.types import CalibData, CalibLayer, Preset

ROOT = Path(__file__).resolve().parents[1]
STUB = ROOT / "public" / "interface_stub" / "cx_serve" / "affect.pyi"


# --------------------------------------------------------------------------
# 存根 ↔ 实现签名比对
# --------------------------------------------------------------------------
def _stub_tree() -> ast.Module:
    return ast.parse(STUB.read_text(encoding="utf-8"), filename=str(STUB))


def _stub_prepare() -> ast.FunctionDef:
    """取存根里 `PrecheckService.prepare` 的 AST 节点。"""
    for node in _stub_tree().body:
        if isinstance(node, ast.ClassDef) and node.name == "PrecheckService":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "prepare":
                    return item
    raise AssertionError("存根缺少 PrecheckService.prepare")


def _declared() -> list[tuple[str, str, bool]]:
    """存根 AST → [(名称, 参数种类, 是否有默认值)]（`self` / `cls` 除外）。"""
    args = _stub_prepare().args
    params: list[tuple[str, str, bool]] = []
    for arg in args.posonlyargs:
        params.append((arg.arg, "POSITIONAL_ONLY", False))
    first_default = len(args.args) - len(args.defaults)
    for index, arg in enumerate(args.args):
        if arg.arg in ("self", "cls"):
            continue
        params.append((arg.arg, "POSITIONAL_OR_KEYWORD", index >= first_default))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        params.append((arg.arg, "KEYWORD_ONLY", default is not None))
    return params


def _implemented() -> list[tuple[str, str, bool]]:
    signature = inspect.signature(affect.PrecheckService.prepare)
    return [
        (p.name, p.kind.name, p.default is not inspect.Parameter.empty)
        for p in signature.parameters.values()
        if p.name not in ("self", "cls")
    ]


def test_stub_prepare_signature_matches_implementation():
    """存根与实现逐参数一致（名称 / 种类 / 默认值有无），不只满足"兼容"。"""
    assert _declared() == _implemented()


def test_stub_declares_knob_as_optional_keyword_only():
    """`knob` 在存根里是 keyword-only 且有默认值；实现同一参数默认 `None`。"""
    declared = {name: (kind, has_default) for name, kind, has_default in _declared()}
    assert declared["knob"] == ("KEYWORD_ONLY", True)

    parameter = inspect.signature(affect.PrecheckService.prepare).parameters["knob"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is None


def test_stub_declares_default_knob_policy():
    """实现导出的 `DEFAULT_KNOB_POLICY` 必须在存根声明为 `Mapping[str, Any]`。"""
    annotated = {
        item.target.id: item
        for item in _stub_tree().body
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
    }
    assert "DEFAULT_KNOB_POLICY" in annotated
    annotation = annotated["DEFAULT_KNOB_POLICY"].annotation
    assert isinstance(annotation, ast.Subscript)
    assert isinstance(annotation.value, ast.Name) and annotation.value.id == "Mapping"

    assert "DEFAULT_KNOB_POLICY" in affect.__all__
    assert isinstance(affect.DEFAULT_KNOB_POLICY, Mapping)


# --------------------------------------------------------------------------
# 旧调用不传 knob 仍工作（真实 PrecheckService，q36 确定性标定）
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

PRESET = Preset(name="stub-knob", version=7, k_add=1.0, epsilon_gdn=0.05, epsilon_qsa=0.07)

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

EPISODE = {
    "valence": -0.6,
    "arousal": 0.9,
    "control": 0.4,
    "certainty": 0.2,
    "confidence": 0.9,
    "state_version": 7,
}

INTENT = {
    "intent_id": "intent-stub-knob",
    "intent_version": 3,
    "state_version": 7,
    "cxo_agent_id": "agent-1",
    "ttl_s": 30,
    "trace_id": "trace-stub-knob",
}

MAPPING_CONFIG = {
    "registry": {
        "slots": dict(PAIRS["slots"]),
        "calibrated": {dir_id: [1, 2] for dir_id in steer_affect.DIRECTION_ALLOWLIST},
    },
    "gate": {"now_ts": 0.0},
}


class Clock:
    """确定性时钟（与其它 affect 用例同口径）。"""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.value = float(start)

    def __call__(self) -> float:
        return self.value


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
    """按实际 payload 现算"通过态" A10 报告（本文件不测 A10 负向路径）。"""

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        sources = dict(payload.get("sources") or {})
        model = dict(payload.get("model") or {})
        return {
            "a10_attestation_id": "a10-stub-knob",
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
    """最小装配：真实 compiler，其余替身；`prepare()` 刻意不暴露 knob（旧调用口径）。"""

    def __init__(self, profile) -> None:
        self.clock = Clock()
        self.allocator = affect.RequestIdAllocator(epoch=3, clock=self.clock)
        self.agents = affect.AgentMapper({"agent-1": 11})
        self.store = affect.BindingStore(clock=self.clock)
        self.a10_cache = affect.AttestationCache(clock=self.clock)
        self.compiler = _compiler(profile)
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

    def prepare(self) -> dict[str, Any]:
        return self.service.prepare(dict(INTENT), dict(EPISODE), 7)

    def raw_payload(self, index: int = 0) -> dict[str, Any]:
        """第 index 个候选**未缩放**的执行制品 payload（独立复算用）。"""
        selection = self.service.last_selection
        assert selection is not None and selection.candidates
        return self.compiler(selection.candidates[index]).payload


def test_prepare_without_knob_keeps_legacy_path(qwen36):
    """旧调用（不传 knob）仍签发 binding，hash 取未缩放制品，审计行不记强度。"""
    harness = Harness(qwen36)

    response = harness.prepare()

    assert response["bindings"], "不传 knob 时应照旧签发 binding"
    expected = steer_affect.execution_hash(harness.raw_payload())
    assert response["precheck"]["candidates"][0]["candidate_execution_hash"] == expected
    assert response["bindings"][0]["candidate_execution_hash"] == expected

    # 未启用旋钮：审计行保留（可回溯），但强度/系数一律为空、未拒绝
    row = harness.service.knob_audit[-1]
    assert row["knob"] is None
    assert row["c"] is None
    assert row["rejected"] is False


def test_explicit_none_knob_matches_omitted(qwen36):
    """显式 `knob=None` 与省略等价：候选 hash 逐项相同，审计行强度均为空。"""
    omitted = Harness(qwen36)
    explicit = Harness(qwen36)

    without = omitted.prepare()
    with_none = explicit.service.prepare(dict(INTENT), dict(EPISODE), 7, knob=None)

    assert [c["candidate_execution_hash"] for c in without["precheck"]["candidates"]] == [
        c["candidate_execution_hash"] for c in with_none["precheck"]["candidates"]
    ]
    assert omitted.service.knob_audit[-1]["knob"] is None
    assert explicit.service.knob_audit[-1]["knob"] is None
