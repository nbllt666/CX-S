"""T2a 契约草案自检：只验证 schema 与规范化设计，不依赖尚未实现的业务模块。"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import sys
import urllib.request
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[1]  # contracts/
REPO_ROOT = ROOT.parents[3]  # c:\CX-S
sys.path.insert(0, str(ROOT))
from mock.provider import get_scenario  # noqa: E402

SCHEMA = json.loads((ROOT / "core" / "motivation_v2.schema.json").read_text(encoding="utf-8"))
EXT_SCHEMA = json.loads((ROOT / "core" / "motivation_v2_ext.schema.json").read_text(encoding="utf-8"))
CONFIG = json.loads((ROOT / "core" / "motivation_v2_config.schema.json").read_text(encoding="utf-8"))
# main 与 ext 互为对方的 $ref 目标（bindingContext.ack→steerAck、event.payload→payload 定义），
# 校验器必须同时挂载两份文档；禁止把 ext 定义复制进 main 来规避解析。
DOCUMENTS = {SCHEMA["$id"]: SCHEMA, EXT_SCHEMA["$id"]: EXT_SCHEMA}


def _event() -> dict:
    return {
        "schema_version": 1,
        "event_id": "evt-1",
        "cxo_agent_id": "default",
        "session_id": "session-1",
        "turn_id": "turn-1",
        "generation_round": 1,
        "seq": 1,
        "ts": "2026-12-12T12:00:00Z",
        "type": "observation.text",
        "privacy_class": "sensitive_content",
        "causation_id": None,
        "evidence_refs": [],
        "state_version": 1,
        "payload": {"text": "仅测试"},
    }


def _resolver(base: dict) -> jsonschema.RefResolver:
    """双文档 store：base 提供 base_uri，另一份文档用于解析跨文档 $ref。"""
    return jsonschema.RefResolver.from_schema(base, store=dict(DOCUMENTS))


def _validate(instance: dict, schema: dict, base: dict | None = None) -> None:
    validator = jsonschema.Draft7Validator(schema, resolver=_resolver(base or SCHEMA))
    errors = sorted(validator.iter_errors(instance), key=str)
    if errors:
        raise errors[0]


def _validate_definition(instance: dict, name: str, doc: str = "main") -> None:
    """以完整文档为 resolver 根校验 definitions，避免脱离根后 $ref 失效。"""
    if name == "root":
        _validate(instance, SCHEMA)
        return
    _validate(instance, {"$ref": f"#/definitions/{name}"}, SCHEMA if doc == "main" else EXT_SCHEMA)


def test_event_valid_and_bad_seq_rejected() -> None:
    _validate_definition(_event(), "event")
    bad = _event()
    bad["seq"] = -1
    try:
        _validate_definition(bad, "event")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("negative seq must fail")


def test_config_defaults_and_no_agent_fallback() -> None:
    config = {
        "mode": "shadow",
        "steer_enabled": False,
        "visual_single_weight_max": 0.2,
        "visual_total_weight_max": 0.3,
        "cx_agent_mapping": {},
    }
    jsonschema.validate(config, CONFIG)
    assert config["cx_agent_mapping"] == {}
    assert CONFIG["properties"]["cx_agent_mapping"]["default"] == {}
    assert CONFIG["properties"]["decision_join_budget_ms"]["default"] == 100


def test_binding_requires_intent_version_and_request_id() -> None:
    binding = {
        "cxo_agent_id": "default",
        "session_id": "s",
        "turn_id": "t",
        "generation_round": 2,
        "steer_request_id": 42,
        "state_version": 9,
        "intent_id": "intent-lineage",
        "intent_version": 3,
        "engine_slot": 0,
        "binding_id": "binding-1",
        "candidate_execution_hash": "a" * 64,
    }
    binding["a10_attestation_id"] = "a10-1"
    binding["expires_at"] = "2026-12-12T12:00:30Z"
    binding["status"] = "prepared"
    _validate_definition(binding, "issuedBinding")
    del binding["intent_version"]
    try:
        _validate_definition(binding, "issuedBinding")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("intent_version must be required")


def _canonical(value):
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite")
        value = float(__import__("struct").unpack("!f", __import__("struct").pack("!f", value))[0])
        if value == 0:
            value = 0.0
    if isinstance(value, dict):
        return {k: _canonical(value[k]) for k in sorted(value)}
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    return value


# canonicalization.md §3：只排除以下精确 JSON Pointer，禁止按字段名递归删除。
# 与 fixtures/golden/gen_golden.py::EXCLUDED_POINTERS 逐项一致，由
# test_excluded_pointers_mirror_gen_golden 双向锁定（两套实现的口径不得分叉）。
EXCLUDED_POINTERS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("prepared_at",),
        ("sent_at",),
        ("audit_created_at",),
        ("non_semantic_reason",),
        ("evidence_display",),
        ("steer", "request_id"),
    }
)


def _without_transport(node, path: tuple[str, ...] = ()):
    """仅按精确 pointer 剔除（canonicalization.md §3）；数组下标不参与匹配，顺序保持不变。"""
    if isinstance(node, dict):
        return {
            k: _without_transport(v, path + (k,))
            for k, v in node.items()
            if path + (k,) not in EXCLUDED_POINTERS
        }
    if isinstance(node, list):
        return [_without_transport(v, path) for v in node]
    return node


def _hash(value) -> str:
    raw = json.dumps(_canonical(_without_transport(value)), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _load_gen_golden():
    """按文件路径加载 fixtures/golden/gen_golden.py，避免污染 sys.path。"""
    import importlib.util

    path = ROOT / "fixtures" / "golden" / "gen_golden.py"
    spec = importlib.util.spec_from_file_location("gen_golden_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _artifact() -> dict:
    return {
        "agent_id": 1,
        "kappa": 1.0,
        "prepared_at": "2026-12-12T12:00:00Z",
        "model": {"tag": "qwen3.6:35a3b", "compat_sha256": "b" * 64},
        "sources": {"a10_probe_set_sha256": "e" * 64},
        "steer": {
            "v": 1,
            "enabled": True,
            "request_id": 999,
            "epsilon": [0.0, 0.0],
            "omega_tilde_layer": [0.0],
            "tau_layer": [1.0],
            "units": [{
                "layer": 31,
                "dir_slot": 3,
                "layer_group": 0,
                "alpha_abs": 0.221,
                "g": 0.2,
                "g_raw": None,
                "p_bar": 0.5,
                "inv_sigma": 2.0,
                "clamp_lo": None,
                "clamp_hi": None,
                "write_weight": [1.0],
                "unit_role": 0,
                "pair_mode": 0,
                "opp_unit_index": -1,
                "flags": 0,
            }],
        },
        "directions": [{"dir_id": "valence_pos", "vector_table_sha256": "c" * 64}],
    }


def test_execution_hash_excludes_only_transport_fields() -> None:
    a = _artifact()
    b = copy.deepcopy(a)
    b["steer"]["request_id"] = 1000
    b["prepared_at"] = "2026-12-13T12:00:00Z"
    assert _hash(a) == _hash(b)
    changed = copy.deepcopy(a)
    changed["steer"]["units"][0]["layer"] = 30
    assert _hash(a) != _hash(changed)
    # 排除只认精确 pointer：根级 request_id 不在 §3 清单（只有 /steer/request_id），必须参与 hash
    root_request_id = copy.deepcopy(a)
    root_request_id["request_id"] = 1000
    assert _hash(root_request_id) != _hash(a)


def test_excluded_pointers_mirror_gen_golden() -> None:
    """C49：测试内排除集合必须与 gen_golden.EXCLUDED_POINTERS 逐项一致（两套 canonicalizer 同口径）。"""
    gen_golden = _load_gen_golden()
    assert EXCLUDED_POINTERS == gen_golden.EXCLUDED_POINTERS
    assert len(EXCLUDED_POINTERS) == 6


def test_hash_helper_is_cross_consistent_with_gen_golden() -> None:
    """C49 交叉一致性：同一 artifact 在测试 helper 与 gen_golden 下必须得到同一 canonical 字节与 sha256。"""
    gen_golden = _load_gen_golden()
    for stem in gen_golden.FIXTURES:
        artifact = json.loads((ROOT / "fixtures" / "golden" / f"{stem}.json").read_text(encoding="utf-8"))
        canonical = json.dumps(
            _canonical(_without_transport(artifact)),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        assert canonical == gen_golden.canonical_text(artifact), stem
        assert _hash(artifact) == gen_golden.execution_hash(artifact), stem


def test_nested_same_name_fields_are_not_excluded() -> None:
    """C49 反证：嵌套同名异位字段（非精确 pointer）必须改变 hash，且两套实现结论一致。"""
    gen_golden = _load_gen_golden()
    base = gen_golden.q36_minimal()
    gen_golden.validate_artifact(base)
    baseline = _hash(base)
    mutations = (
        (("request_id",), 1000),  # 根级 request_id 不是排除项
        (("steer", "created_at"), "2026-12-12T12:00:00Z"),
        (("directions", 0, "request_id"), 1024),
        (("directions", 0, "prepared_at"), "2026-12-12T12:00:00Z"),
        (("steer", "units", 0, "sent_at"), "2026-12-12T12:00:01Z"),
    )
    for path, value in mutations:
        changed = copy.deepcopy(base)
        target = changed
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        assert _hash(changed) != baseline, path
        assert _hash(changed) == gen_golden.execution_hash(changed), path


def test_execution_hash_covers_each_semantic_field() -> None:
    paths = [
        ("agent_id",),
        ("kappa",),
        ("steer", "epsilon", 0),
        ("steer", "units", 0, "layer"),
        ("steer", "units", 0, "dir_slot"),
        ("steer", "units", 0, "layer_group"),
        ("steer", "units", 0, "alpha_abs"),
        ("steer", "units", 0, "g"),
        ("steer", "units", 0, "p_bar"),
        ("steer", "units", 0, "inv_sigma"),
        ("steer", "units", 0, "clamp_lo"),
        ("steer", "units", 0, "clamp_hi"),
        ("steer", "units", 0, "write_weight", 0),
        ("steer", "units", 0, "unit_role"),
        ("steer", "units", 0, "pair_mode"),
        ("steer", "units", 0, "opp_unit_index"),
        ("steer", "units", 0, "flags"),
        ("steer", "omega_tilde_layer", 0),
        ("steer", "tau_layer", 0),
        ("directions", 0, "vector_table_sha256"),
        ("sources", "a10_probe_set_sha256"),
    ]
    original = _hash(_artifact())
    for path in paths:
        changed = copy.deepcopy(_artifact())
        target = changed
        for key in path[:-1]:
            target = target[key]
        old = target[path[-1]]
        if isinstance(old, str):
            target[path[-1]] = "d" * 64 if old != "d" * 64 else "e" * 64
        elif isinstance(old, bool):
            target[path[-1]] = not old
        elif isinstance(old, (int, float)):
            target[path[-1]] = old + 2
        else:  # None -> 非 null 语义必须改变 hash
            target[path[-1]] = 0
        assert _hash(changed) != original, path


def test_deleted_requires_both_repos_and_unreadable_refs() -> None:
    receipt = get_scenario("deletion.deleted")
    _validate_definition(receipt, "deletionReceipt")
    bad = copy.deepcopy(receipt)
    bad["all_old_refs_unreadable"] = False
    try:
        _validate_definition(bad, "deletionReceipt")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("deleted must require all refs unreadable")
    partial = get_scenario("deletion.partial")
    _validate_definition(partial, "deletionReceipt")


def test_jev_type_requirements() -> None:
    for kind in ("choice", "score", "noul"):
        _validate_definition(get_scenario(f"jev.{kind}_ok"), "jevResult")
    bad = get_scenario("jev.noul_ok")
    del bad["probabilities"]["yes"]
    try:
        _validate_definition(bad, "jevResult")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("noul must include yes")


def _fill_defaults(schema: dict, value: dict) -> dict:
    for key, prop in schema.get("properties", {}).items():
        if key not in value and "default" in prop:
            value[key] = copy.deepcopy(prop["default"])
        if key in value and prop.get("type") == "object" and "properties" in prop:
            value[key] = _fill_defaults(prop, value[key])
    return value


def test_config_default_fill_is_safe_and_complete() -> None:
    config = _fill_defaults(CONFIG, {})
    jsonschema.validate(config, CONFIG)
    assert config["mode"] == "shadow"
    assert config["steer_enabled"] is False
    assert config["cx_agent_mapping"] == {}
    assert config["policy_benchmark"]["iterations"] == 1000
    assert config["policy_benchmark"]["rounds"] == 3


def test_config_hard_limits() -> None:
    for key, value in (("request_cache_ttl_s", 301), ("visual_latent_retention_h", 25), ("temporary_file_ttl_h", 2), ("decision_join_budget_ms", 99), ("deletion_slo_target_s", 61)):
        config = {key: value}
        try:
            jsonschema.validate(config, CONFIG)
        except jsonschema.ValidationError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"{key}={value} must fail")


def test_negative_zero_and_null_rules() -> None:
    a = _artifact()
    b = copy.deepcopy(a)
    a["steer"]["epsilon"][0] = -0.0
    b["steer"]["epsilon"][0] = 0.0
    assert _hash(a) == _hash(b)
    b["steer"]["units"][0]["g_raw"] = 0.0
    assert _hash(a) != _hash(b)
    bad = _artifact()
    bad["steer"]["epsilon"][0] = float("nan")
    try:
        _hash(bad)
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("NaN must fail")


ROOT_BRANCHES = (
    "event",
    "episode",
    "jevQuestion",
    "jevResult",
    "bindingContext",
    "issuedBinding",
    "precheckResult",
    "deletionReceipt",
    "precheckResponse",
)


def _bare_binding_context() -> dict:
    """裸 bindingContext：只给上下文必填项，不含 issuedBinding 的五个判别字段。"""
    return {
        "cxo_agent_id": "default",
        "session_id": "s",
        "turn_id": "t",
        "generation_round": 1,
        "steer_request_id": 42,
        "state_version": 0,
        "intent_id": "intent-lineage",
        "intent_version": 1,
        "engine_slot": 0,
    }


def _issued_binding() -> dict:
    binding = _bare_binding_context()
    binding.update(
        {
            "binding_id": "binding-1",
            "candidate_execution_hash": "a" * 64,
            "a10_attestation_id": "a10-1",
            "expires_at": "2026-12-12T12:00:30Z",
            "status": "prepared",
        }
    )
    return binding


def _steer_ack() -> dict:
    return {
        "applied": True,
        "units": 2,
        "engine_request_id": "req-1",
        "binding_id": "binding-1",
        "stream_started": True,
        "t4_ms": 2.0,
        "t5_ms": 3.0,
    }


def _precheck_result() -> dict:
    return {
        "steer_request_id": 42,
        "candidates": [{"candidate_id": "cand-1", "candidate_execution_hash": "b" * 64, "a10_status": "passed"}],
        "expires_at": "2026-12-12T12:00:30Z",
    }


def _precheck_response() -> dict:
    """预检响应信封：候选（precheckResult）+ 本次签发的初始 binding 列表。"""
    return {"precheck": _precheck_result(), "bindings": [_issued_binding()]}


def _episode() -> dict:
    return {
        "episode_id": "ep-1",
        "cxo_agent_id": "default",
        "state_version": 0,
        "started_at": "2026-12-12T12:00:00Z",
        "valence": 0.0,
        "arousal": 0.5,
        "control": 0.5,
        "certainty": 0.5,
        "confidence": 0.5,
        "evidence_refs": [],
        "status": "active",
    }


def _jev_question() -> dict:
    return {
        "question_id": "q-1",
        "type": "choice",
        "instructions": "择一",
        "candidates": [{"value": "a", "description": "A"}, {"value": "b", "description": "B"}],
    }


def _root_branch_hits(instance: dict) -> list[str]:
    """逐分支独立校验，返回命中的定义名；用于证明根 oneOf 分流互斥。"""
    hits = []
    for name, branch in zip(ROOT_BRANCHES, SCHEMA["oneOf"]):
        if not list(jsonschema.Draft7Validator(branch, resolver=_resolver(SCHEMA)).iter_errors(instance)):
            hits.append(name)
    return hits


BINDING_SHAPE_DEFINITIONS = ("bindingCore", "bindingContext", "issuedBinding", "precheckResult", "precheckResponse", "episode")


def _definition_valid(instance: dict, name: str, doc: str = "main") -> bool:
    try:
        _validate_definition(instance, name, doc)
    except jsonschema.ValidationError:
        return False
    return True


def _config_valid(instance: dict) -> bool:
    """配置片段是否通过 config 契约（含 additionalProperties=false 的旧名拒绝）。"""
    try:
        jsonschema.validate(instance, CONFIG)
    except jsonschema.ValidationError:
        return False
    return True


def _definition_hits(instance: dict) -> list[str]:
    """逐定义独立校验（不经根分支），返回命中定义名；用于证明定义级互斥。"""
    return [name for name in BINDING_SHAPE_DEFINITIONS if _definition_valid(instance, name)]


def test_binding_shape_definitions_are_mutually_exclusive() -> None:
    """定义级互斥：裸上下文 / 完整签发态 / precheck / episode 各自只命中自己的定义。"""
    # 裸上下文：通过 bindingCore 及其语义等价别名 bindingContext，不得通过 issuedBinding / precheckResult
    assert _definition_hits(_bare_binding_context()) == ["bindingCore", "bindingContext"]
    # 完整签发态：只通过 issuedBinding（bindingCore 收口 additionalProperties=false 拒绝 5 个签发字段）
    assert _definition_hits(_issued_binding()) == ["issuedBinding"]
    # precheckResult 与 episode 亦不得误命中任何 binding 定义
    assert _definition_hits(_precheck_result()) == ["precheckResult"]
    assert _definition_hits(_precheck_response()) == ["precheckResponse"]
    assert _definition_hits(_episode()) == ["episode"]


def test_bare_context_rejects_issue_fields_and_ack() -> None:
    """裸上下文收口：签发字段与 ack（steerAck 自身必填 binding_id）都不得出现在裸上下文。"""
    for extra in ({"binding_id": "binding-1"}, {"status": "prepared"}, {"ack": _steer_ack()}):
        assert not _definition_valid({**_bare_binding_context(), **extra}, "bindingContext"), extra


def test_issued_binding_reuses_binding_core_field_table() -> None:
    """issuedBinding 在 draft-07 下无法收口 allOf 复用 bindingCore，用结构一致性守护防漂移。"""
    core = SCHEMA["definitions"]["bindingCore"]
    issued = SCHEMA["definitions"]["issuedBinding"]
    issue_fields = ["binding_id", "candidate_execution_hash", "a10_attestation_id", "expires_at", "status"]
    assert core["additionalProperties"] is False and issued["additionalProperties"] is False
    assert issued["required"] == [*core["required"], *issue_fields]
    assert set(issued["properties"]) == set(core["properties"]) | set(issue_fields) | {"ack"}
    for name in core["properties"]:
        assert issued["properties"][name] == core["properties"][name], name
    # bindingContext 是 bindingCore 的纯别名：不得自带 required / properties 扩写
    alias = SCHEMA["definitions"]["bindingContext"]
    assert set(alias) <= {"allOf", "description"}
    assert alias["allOf"] == [{"$ref": "#/definitions/bindingCore"}]


def test_root_one_of_has_no_not_patch() -> None:
    """根 oneOf 互斥必须来自定义本身，不得再依赖 not() 补丁。"""

    def walk(node: object) -> None:
        if isinstance(node, dict):
            assert "not" not in node, f"根 oneOf 分支中不得出现 not(): {node}"
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(SCHEMA["oneOf"])


def _load_scenario_validator():
    """按文件路径加载 mock/scenarios/validate_scenarios.py，避免污染 sys.path。"""
    import importlib.util

    path = ROOT / "mock" / "scenarios" / "validate_scenarios.py"
    spec = importlib.util.spec_from_file_location("validate_scenarios_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_validate_scenarios_resolves_cross_document_refs_offline(monkeypatch) -> None:
    """validate_scenarios.py 必须挂 main+ext 双文档 store，跨文档 $ref 不得联网解析。"""

    def _no_network(*args, **kwargs):
        raise AssertionError("禁止联网解析 $ref：resolver 未同时挂载 main / ext 文档")

    monkeypatch.setattr(jsonschema.RefResolver, "resolve_remote", _no_network)
    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    module = _load_scenario_validator()
    assert set(module.STORE) == {module.MAIN["$id"], module.EXT["$id"]}
    assert module.main() == 0


def test_root_dispatch_hits_exactly_one_definition() -> None:
    """裸 context / 完整 issuedBinding / precheckResult（高严重度三项）+ 其余分支必须各自只命中一处。"""
    samples = (
        ("event", _event()),
        ("episode", _episode()),
        ("jevQuestion", _jev_question()),
        ("jevResult", get_scenario("jev.choice_ok")),
        ("bindingContext", _bare_binding_context()),
        ("issuedBinding", _issued_binding()),
        ("precheckResult", _precheck_result()),
        ("deletionReceipt", get_scenario("deletion.deleted")),
        ("precheckResponse", _precheck_response()),
    )
    assert len(SCHEMA["oneOf"]) == len(ROOT_BRANCHES)
    for expected, instance in samples:
        hits = _root_branch_hits(instance)
        assert hits == [expected], (expected, hits)
        _validate_definition(instance, "root")


def test_binding_context_ack_is_bound_to_ext_steer_ack() -> None:
    binding = _issued_binding()
    binding["ack"] = _steer_ack()
    _validate_definition(binding, "issuedBinding")
    for broken in ({"engine_request_id": "req-1"}, {**_steer_ack(), "ack_state": "applied"}):
        bad = copy.deepcopy(binding)
        bad["ack"] = broken
        try:
            _validate_definition(bad, "issuedBinding")
        except jsonschema.ValidationError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"ack 已绑定 steerAck，必须拒绝 {broken}")


def test_event_payload_is_bound_to_ext_payload_definitions() -> None:
    visual = _event()
    visual["type"] = "observation.visual"
    visual["payload"] = {"mode": "observe"}
    try:
        _validate_definition(visual, "event")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("observation.visual 缺 visual_evidence 必须被拒")

    action = _event()
    action["type"] = "action.result"
    action["payload"] = {"action_id": "act-1", "outcome": "success"}
    _validate_definition(action, "event")

    wrong = _event()
    wrong["payload"] = {"action_id": "act-1", "outcome": "success"}
    try:
        _validate_definition(wrong, "event")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("observation.text 的 payload 必须含 text")


def test_episode_minimal_required_fields() -> None:
    _validate_definition(_episode(), "episode")
    for key in SCHEMA["definitions"]["episode"]["required"]:
        bad = _episode()
        del bad[key]
        try:
            _validate_definition(bad, "episode")
        except jsonschema.ValidationError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"episode.{key} 必须必填")
    out_of_range = _episode()
    out_of_range["valence"] = 1.5
    try:
        _validate_definition(out_of_range, "episode")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("episode.valence 必须在 [-1,1]")


def test_precheck_result_minimal_required_fields() -> None:
    _validate_definition(_precheck_result(), "precheckResult")
    for key in SCHEMA["definitions"]["precheckResult"]["required"]:
        bad = _precheck_result()
        del bad[key]
        try:
            _validate_definition(bad, "precheckResult")
        except jsonschema.ValidationError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"precheckResult.{key} 必须必填")
    bad_candidate = _precheck_result()
    del bad_candidate["candidates"][0]["a10_status"]
    try:
        _validate_definition(bad_candidate, "precheckResult")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("precheckResult.candidates[].a10_status 必须必填")


A10_STATUS_ENUM = ["passed", "unavailable", "coverage_mismatch"]


def _a10_report() -> dict:
    return {
        "a10_attestation_id": "a10-1",
        "candidate_execution_hash": "a" * 64,
        "report_sha256": "b" * 64,
        "verdict": "pass",
        "a10_status": "passed",
        "coverage": {"mode": "exact", "spec_count": 1, "probe_count": 8},
    }


def test_a10_attestation_status_uses_precheck_vocabulary() -> None:
    """D-12：a10Attestation.a10_status 与 precheckResult 同词表，verdict→a10_status 映射受 allOf 强制。"""
    assert EXT_SCHEMA["definitions"]["a10Attestation"]["properties"]["a10_status"]["enum"] == A10_STATUS_ENUM
    assert A10_STATUS_ENUM == SCHEMA["definitions"]["precheckResult"]["properties"]["candidates"]["items"]["properties"]["a10_status"]["enum"]
    _validate_definition(_a10_report(), "a10Attestation", doc="ext")
    missing = _a10_report()
    del missing["a10_status"]
    try:
        _validate_definition(missing, "a10Attestation", doc="ext")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("a10Attestation.a10_status 必须必填")
    for stem in ("a10.ok", "a10.tampered"):
        report = json.loads((ROOT / "mock" / "scenarios" / f"{stem}.json").read_text(encoding="utf-8"))["input"]["report"]
        _validate_definition(report, "a10Attestation", doc="ext")
    for verdict, status in (("fail", "unavailable"), ("unavailable", "unavailable"), ("coverage_mismatch", "coverage_mismatch")):
        report = _a10_report()
        report["verdict"] = verdict
        report["a10_status"] = status
        _validate_definition(report, "a10Attestation", doc="ext")
        report["a10_status"] = "unavailable" if status != "unavailable" else "passed"
        try:
            _validate_definition(report, "a10Attestation", doc="ext")
        except jsonschema.ValidationError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"verdict={verdict} 与 a10_status 不一致必须被拒")


def test_expired_intent_does_not_match_active() -> None:
    """过期 intent 不得匹配 active，也不得靠删除 expires_at 伪装成 active。"""
    fixture = json.loads((ROOT / "mock" / "scenarios" / "intent.expired.json").read_text(encoding="utf-8"))
    expired = fixture["input"]["intent"]
    _validate_definition(expired, "intent", doc="ext")
    active_only = {
        "allOf": [
            {"$ref": "#/definitions/intent"},
            {"properties": {"status": {"const": "active"}}, "required": ["status"]},
        ]
    }
    active = copy.deepcopy(expired)
    active["status"] = "active"
    _validate(active, active_only, EXT_SCHEMA)
    try:
        _validate(expired, active_only, EXT_SCHEMA)
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("status=expired 的 intent 不得匹配 active")
    no_expiry = copy.deepcopy(active)
    no_expiry.pop("expires_at", None)
    try:
        _validate_definition(no_expiry, "intent", doc="ext")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("active intent 必须保留 ttl_s 或 expires_at")


# ---------------------------------------------------------------- 冻结清单 §4.1 的 C02 / C35 落点守护
#
# 两项此前的形态是「文档未回收、测试侧登记 expected-missing」。文档侧现已回收：
# C02 的过期 pytest 目标从 contracts/README.md 移除并改为 run_all_contracts.py 单一入口；
# C35 的 §7 由「待 T2a 冻结」四项清单改为带归属/状态的表格。登记随之退役，
# 改为正向守护：文档不得再回退到过期形态，且 §7 的四项归属不得静默漂移。

C02_RETIRED_TARGET = "tests/test_motivation_contracts.py"
C02_REAL_ENTRY = ROOT / "run_all_contracts.py"

# C35：§7 表格的归属/状态列口径（状态为三值标记，`当前不可判定` 不得被降级为"默认完成"）
C35_T2B_FRAGMENTS = ("真实线路 JSON", "Python/C++ 两侧的一致性", "canonical.py")
C35_CLOSED_FRAGMENTS = ("coverage",)


def test_c02_readme_verify_command_is_not_silently_broken() -> None:
    """C02：README 不得把 pytest 指向不存在的路径；真实入口必须是可执行的 run_all_contracts.py。"""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for target in re.findall(r"python -m pytest -q (\S+)", readme):
        assert (REPO_ROOT / target).exists(), f"contracts/README.md 验证命令指向不存在的 {target}（C02 回退）"
    # 已退役的占位路径：README 若仍提到它，只能是以"从未存在"的口径出现，且文件确实不存在
    assert not (REPO_ROOT / C02_RETIRED_TARGET).exists()
    assert "run_all_contracts.py" in readme, "contracts/README.md 必须给出单一验证入口（C02）"
    assert C02_REAL_ENTRY.is_file(), "contracts/run_all_contracts.py 必须存在且可执行"


def _c35_items() -> list[tuple[str, str, str]]:
    """解析 canonicalization.md §7 的表格行：(未冻结项, 归属, 状态)。"""
    doc = (ROOT / "core" / "canonicalization.md").read_text(encoding="utf-8")
    assert "## 7." in doc, "canonicalization.md 缺少 §7"
    section7 = doc.split("## 7.", 1)[1]
    items: list[tuple[str, str, str]] = []
    for line in section7.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 4 or not cells[0].isdigit():
            continue
        items.append((cells[1], cells[2], cells[3]))
    return items


def test_c35_canonicalization_section7_items_are_registered() -> None:
    """C35：§7 四项必须逐条有归属与三值状态——①②③ 归 T2b，④ 由 ext schema 闭合。"""
    items = _c35_items()
    assert len(items) == 4, items
    t2b = [item for item in items if "T2b" in item[1]]
    closed = [item for item in items if "已闭合" in item[2]]
    assert len(t2b) == 3 and len(closed) == 1, items
    # ①②③ 必须有 T2b 条目对应（不得静默消失）
    for fragment in C35_T2B_FRAGMENTS:
        assert any(fragment in item[0] for item in t2b), (fragment, items)
    # ③ 的归属不得被写成"已闭合"：三项均为当前不可判定（三值标记，不得降级为完成）
    for item in t2b:
        assert "当前不可判定" in item[2], item
    # ④ 的契约事实：coverage 只允许单 spec 精确匹配，且 verdict=pass 时 allOf 强制 mode=exact
    assert any(fragment in closed[0][0] for fragment in C35_CLOSED_FRAGMENTS), closed
    assert EXT_SCHEMA["definitions"]["a10Coverage"]["properties"]["mode"] == {"enum": ["exact"]}
    assert any(
        rule.get("then", {}).get("properties", {}).get("coverage", {}).get("properties", {}).get("mode", {}).get("const") == "exact"
        for rule in EXT_SCHEMA["definitions"]["a10Attestation"]["allOf"]
    )


# ---------------------------------------------------------------- GN-004 预审硬冲突回归（F-01/F-12/F-13/F-14/F-18）
#
# 五条冲突的共同形态是「契约比实现更严/更松」或「同一语义存在两处真相」：
# F-01 units 上限 16 < 实现 64；F-12 needs 8 项可全填同一 need_id；
# F-13 单权重可大于总权重；F-14 spec_count 与 candidate_ids 长度可不一致；
# F-18 视觉上限在 ext 与 config 两份契约里各写一遍。以下测试逐条做正反守门。


def test_steer_ack_units_bound_matches_compiler_max_units() -> None:
    """F-01/D-13：steerAck.units 契约上界必须 ≥ 实现上界，且不得比实现更严。

    实现上界不 import `cx_steer`，改读契约侧常量文件 `fixtures/implemented_limits.json`
    （值锁定自 `cx_steer/compiler.py:38`），使本测试文件在两仓都可独立执行。
    """
    MAX_UNITS = json.loads((ROOT / "fixtures" / "implemented_limits.json").read_text(encoding="utf-8"))["MAX_UNITS"]

    limit = EXT_SCHEMA["definitions"]["steerAck"]["properties"]["units"]
    assert limit["maximum"] >= MAX_UNITS, (limit, MAX_UNITS)
    # 与实现一致（同一次改动内两边同值）；写死等号防止只调一侧
    assert limit["maximum"] == MAX_UNITS
    assert limit["minimum"] == 0

    def _ack(units: int) -> dict:
        return {"applied": True, "units": units, "engine_request_id": "req-1", "binding_id": "binding-1"}

    for units in (0, 20, 64):
        ack = _ack(units)
        if units == 0:  # units=0 必须显式降级，与本项上限无关
            ack.update({"degraded": True, "degraded_reason": "no_unit"})
        _validate_definition(ack, "steerAck", doc="ext")
    for units in (65, 78):  # 39 层 × 2 unit = 78 是真实越界场景（units_exceeded）
        try:
            _validate_definition(_ack(units), "steerAck", doc="ext")
        except jsonschema.ValidationError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"steerAck.units={units} 必须被拒（> MAX_UNITS={MAX_UNITS}）")


def test_needs_catalog_rejects_duplicate_need_ids() -> None:
    """F-12：needs 固定 8 项且 need_id 必须两两互异；8 项全 curiosity 必须被拒。"""
    catalog = EXT_SCHEMA["definitions"]["needsCatalog"]
    assert catalog["properties"]["needs"]["uniqueItems"] is True
    # uniqueItems 只拦完全相同的对象，need_id 唯一性由「每个枚举值至少出现一次」+ 8 项容量承载
    contains_ids = {
        rule["properties"]["needs"]["contains"]["properties"]["need_id"]["const"] for rule in catalog["allOf"]
    }
    assert contains_ids == set(EXT_SCHEMA["definitions"]["needDescriptor"]["properties"]["need_id"]["enum"])

    default = copy.deepcopy(catalog["default"])
    _validate_definition(default, "needsCatalog", doc="ext")

    curiosity = default["needs"][0]
    all_curiosity = {"catalog_version": "draft-v1", "needs": [dict(curiosity, cooldown_s=i + 1) for i in range(8)]}
    # 先证明这条反例不是被 uniqueItems 顺手拒掉：8 个对象两两不同
    assert len({json.dumps(item, sort_keys=True) for item in all_curiosity["needs"]}) == 8
    try:
        _validate_definition(all_curiosity, "needsCatalog", doc="ext")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("8 项全 curiosity 的 needs 目录必须被拒")

    swapped = copy.deepcopy(default)  # 用第二条 curiosity 顶掉 safety：仍是 8 项、无重复对象
    swapped["needs"][7] = copy.deepcopy(swapped["needs"][0])
    swapped["needs"][7]["cooldown_s"] = 120
    try:
        _validate_definition(swapped, "needsCatalog", doc="ext")
    except jsonschema.ValidationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("need_id 重复（缺 safety）的 needs 目录必须被拒")


def test_visual_single_weight_must_not_exceed_total() -> None:
    """F-13：visual_single_weight ≤ visual_total_weight（阶梯 if-then，粒度 0.05）。"""
    rules = [
        rule
        for rule in EXT_SCHEMA["definitions"]["visualEvidence"]["allOf"]
        if rule.get("if", {}).get("properties", {}).get("visual_total_weight")
    ]
    assert rules, "visualEvidence 缺少 single ≤ total 的 if-then 阶梯"
    assert all(
        rule["then"]["properties"]["visual_single_weight"]["maximum"]
        == rule["if"]["properties"]["visual_total_weight"]["maximum"]
        for rule in rules
    )

    def _evidence(single: float, total: float) -> dict:
        return {"visual_status": "observed", "visual_single_weight": single, "visual_total_weight": total}

    _validate_definition(_evidence(0.125, 0.25), "visualEvidence", doc="ext")
    _validate_definition(_evidence(0.2, 0.2), "visualEvidence", doc="ext")
    for single, total in ((0.2, 0.05), (0.15, 0.1), (0.2, 0.15)):
        try:
            _validate_definition(_evidence(single, total), "visualEvidence", doc="ext")
        except jsonschema.ValidationError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"single={single} > total={total} 必须被拒")


def test_a10_coverage_spec_count_matches_candidate_ids() -> None:
    """F-14：coverage.spec_count 必须与 candidate_ids 数量一致（1..8 档位，超出档位归 T7）。"""
    rules = EXT_SCHEMA["definitions"]["a10Coverage"]["allOf"]
    assert [rule["if"]["properties"]["spec_count"]["const"] for rule in rules] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert rules[0]["then"]["properties"]["candidate_ids"] == {"maxItems": 1}
    assert rules[-1]["then"]["properties"]["candidate_ids"] == {"minItems": 8, "maxItems": 8}

    def _report(spec_count: int, candidate_ids: list[str] | None) -> dict:
        coverage = {"mode": "exact", "spec_count": spec_count, "probe_count": 8}
        if candidate_ids is not None:
            coverage["candidate_ids"] = candidate_ids
        return {**_a10_report(), "coverage": coverage}

    _validate_definition(_report(1, None), "a10Attestation", doc="ext")  # 既有夹具形态
    _validate_definition(_report(1, ["cand-1"]), "a10Attestation", doc="ext")
    _validate_definition(_report(2, ["cand-1", "cand-2"]), "a10Attestation", doc="ext")
    _validate_definition(_report(8, [f"cand-{i}" for i in range(8)]), "a10Attestation", doc="ext")
    for spec_count, candidate_ids in (
        (1, ["cand-1", "cand-2"]),
        (2, ["cand-1"]),
        (3, ["cand-1", "cand-2"]),
        (2, None),
        (8, [f"cand-{i}" for i in range(7)]),
    ):
        try:
            _validate_definition(_report(spec_count, candidate_ids), "a10Attestation", doc="ext")
        except jsonschema.ValidationError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"spec_count={spec_count} 与 candidate_ids={candidate_ids} 不一致必须被拒")


def test_visual_weight_limits_mirror_config() -> None:
    """F-18：视觉三档上限在 ext 与 config 两处必须逐值相等，禁止两处真相漂移。"""
    evidence = EXT_SCHEMA["definitions"]["visualEvidence"]["properties"]
    pairs = (
        ("visual_single_weight", "visual_single_weight_max"),
        ("visual_total_weight", "visual_total_weight_max"),
        ("half_life_s", "visual_half_life_s"),
    )
    for evidence_key, config_key in pairs:
        field = evidence[evidence_key]
        config = CONFIG["properties"][config_key]
        assert field["maximum"] == config["maximum"], (evidence_key, field, config)
        assert config["default"] == field["maximum"], (config_key, config)
        assert field.get("exclusiveMinimum") == config.get("exclusiveMinimum"), (evidence_key, field, config)
    # 上限被放宽时两侧必须同批改：断言两处上限就是本轮冻结值
    assert evidence["visual_single_weight"]["maximum"] == 0.2
    assert evidence["visual_total_weight"]["maximum"] == 0.3
    assert evidence["half_life_s"]["maximum"] == 30


# ---------------------------------------------------------------- GN-004 预审契约形状（F-02 / F-09 / F-15）

COMPAT_MATRIX = ROOT / "core" / "compatibility_matrix.md"
# 迁移表的行前缀 -> 该表的状态枚举（直接取自 schema，禁止在测试里另写一份状态表）
TRANSITION_STATUSES = {
    "B": SCHEMA["definitions"]["issuedBinding"]["properties"]["status"]["enum"],
    "D": SCHEMA["definitions"]["deletionReceipt"]["properties"]["status"]["enum"],
}
BINDING_TERMINAL = ("committed", "rejected", "cancelled", "expired")
DELETION_TERMINAL = ("deleted",)


def _transition_rows(marker: str) -> list[tuple[str, str, str, str, str, str]]:
    """解析 compatibility_matrix.md 的状态迁移表：编号 / from / to / 触发方 / 合法性 / 错误码。"""
    rows: list[tuple[str, str, str, str, str, str]] = []
    for line in COMPAT_MATRIX.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 6 or not cells[0].startswith(marker):
            continue
        rows.append(tuple(cells))  # type: ignore[arg-type]
    return rows


def _transition_matrix(marker: str) -> tuple[dict[tuple[str, str], str], dict[tuple[str, str], str]]:
    """把迁移表解析成 (合法迁移, 非法迁移) 两张 {(from, to): 错误码} 表，并做自洽校验。"""
    statuses = TRANSITION_STATUSES[marker]
    legal: dict[tuple[str, str], str] = {}
    illegal: dict[tuple[str, str], str] = {}
    for row_id, frm, to, actor, verdict, code in _transition_rows(marker):
        assert frm in statuses and to in statuses, f"{row_id}: 未定义状态 {frm}->{to}"
        assert verdict in ("合法", "非法"), f"{row_id}: 合法性列只能取合法/非法，实际 {verdict}"
        assert actor, f"{row_id}: 缺少触发方"
        target, other = (legal, illegal) if verdict == "合法" else (illegal, legal)
        assert (frm, to) not in target and (frm, to) not in other, f"{row_id}: 迁移重复或既合法又非法"
        target[(frm, to)] = code
    return legal, illegal


def test_precheck_response_envelope_is_distinct_from_precheck_result() -> None:
    """F-02：预检返回 precheckResponse（precheck + 初始 bindings），与 precheckResult 互不误命中。"""
    response = _precheck_response()
    _validate_definition(response, "precheckResponse")
    _validate_definition(response, "root")
    assert _root_branch_hits(response) == ["precheckResponse"]
    assert _root_branch_hits(_precheck_result()) == ["precheckResult"]
    assert not _definition_valid(response, "precheckResult")
    assert not _definition_valid(_precheck_result(), "precheckResponse")
    # precheckResult 自身不得平铺 bindings（唯一口径：结果归 precheck，binding 归 bindings）
    assert "bindings" not in SCHEMA["definitions"]["precheckResult"]["properties"]

    # bindings 逐项受 issuedBinding 约束，不是任意 object
    broken = copy.deepcopy(response)
    del broken["bindings"][0]["binding_id"]
    assert not _definition_valid(broken, "precheckResponse")
    assert not _definition_valid({**response, "bindings": None}, "precheckResponse")
    # 零候选 -> 空数组（不得用缺字段表达空）
    empty = _precheck_response()
    empty["precheck"]["candidates"] = []
    empty["bindings"] = []
    _validate_definition(empty, "precheckResponse")
    assert not _definition_valid({"precheck": _precheck_result()}, "precheckResponse")


def test_precheck_response_bindings_status_is_prepared_only() -> None:
    """P-06：预检信封的 bindings 逐项只允许初始签发态 prepared，后置状态必须被拒。

    反向对照不能省：selected/committed/rejected/cancelled/expired 都是 issuedBinding 的合法枚举值，
    若 precheckResponse 少了 status=prepared 的 const 约束，这些后置态会静默混入预检响应。
    """
    response = _precheck_response()
    _validate_definition(response, "precheckResponse")
    assert response["bindings"][0]["status"] == "prepared"
    for status in ("selected", "committed", "rejected", "cancelled", "expired"):
        late = copy.deepcopy(response)
        late["bindings"][0]["status"] = status
        assert _definition_valid(late["bindings"][0], "issuedBinding"), f"issuedBinding 本身必须接受 {status}（证明拒绝来自信封约束）"
        assert not _definition_valid(late, "precheckResponse"), f"bindings[].status={status} 必须被 precheckResponse 拒绝"


def test_precheck_shape_is_synchronized_in_pyi_and_matrix() -> None:
    """F-02：pyi 的 precheck 返回类型与兼容矩阵必须描述同一个信封，禁止只改一侧。"""
    pyi = (ROOT / "core" / "motivation_v2.pyi").read_text(encoding="utf-8")
    precheck = pyi.split("async def precheck", 1)[1].split("async def submit_binding", 1)[0]
    assert "precheckResponse" in precheck, "pyi precheck 必须声明返回 precheckResponse 信封"
    assert "bindings" in precheck and "issuedBinding" in precheck, precheck
    assert "初始 binding" in precheck

    matrix = COMPAT_MATRIX.read_text(encoding="utf-8")
    assert "`main#/definitions/precheckResponse`" in matrix
    assert "bindings: issuedBinding[]" in matrix
    assert "不含 binding" in matrix


def test_event_state_version_is_required_and_reducer_assigned() -> None:
    """F-09：event.state_version 必填，且只能由 reducer 赋值（客户端不得提供）。"""
    assert "state_version" in SCHEMA["definitions"]["event"]["required"]
    description = SCHEMA["definitions"]["event"]["properties"]["state_version"]["description"]
    assert "由 reducer 赋值" in description and "客户端不得提供" in description

    _validate_definition(_event(), "event")
    missing = _event()
    del missing["state_version"]
    assert not _definition_valid(missing, "event")
    negative = _event()
    negative["state_version"] = -1
    assert not _definition_valid(negative, "event")  # 必填不等于放松下界

    pyi = (ROOT / "core" / "motivation_v2.pyi").read_text(encoding="utf-8")
    append = pyi.split("def append", 1)[1].split("def replay", 1)[0]
    assert "reducer" in append and "state_version" in append, append


def test_mock_event_fixtures_carry_state_version() -> None:
    """F-09 夹具同步：scenarios 与 provider 里每个事件形状对象都必须带 state_version。"""
    module = _load_scenario_validator()
    checked = 0
    for stem, checks in sorted(module.DEFINITION_CHECKS.items()):
        document = json.loads((module.HERE / f"{stem}.json").read_text(encoding="utf-8"))
        for pointer, schema_key, definition in checks:
            if (schema_key, definition) != ("main", "event"):
                continue
            instance = module.resolve(document, pointer)
            assert "state_version" in instance, f"{stem}:{pointer} 缺 state_version"
            checked += 1
    assert checked >= 6, checked  # event.duplicate×2 / event.gap×2 / event.seq_conflict×2 / appraisal...
    provider = module.load_provider()
    for name, scenario in provider.SCENARIOS.items():
        if "event_id" in scenario:  # 事件形状的对象一律要求 state_version
            assert "state_version" in scenario, name


def test_binding_and_deletion_transition_tables_are_closed() -> None:
    """F-15：两张迁移表必须与 schema 枚举闭合（全覆盖 / 终态无合法出边 / 非法行带拒绝码）。"""
    for marker, terminal in (("B", BINDING_TERMINAL), ("D", DELETION_TERMINAL)):
        statuses = set(TRANSITION_STATUSES[marker])
        legal, illegal = _transition_matrix(marker)
        # 全覆盖：每个状态都必须出现在 from 列（否则该状态的出边未定义）
        assert {frm for frm, _ in legal} | {frm for frm, _ in illegal} == statuses
        # 终态：不得有合法出边，且必须显式登记至少一条非法出边
        for state in terminal:
            assert not [to for (frm, to) in legal if frm == state], f"{state} 是终态，不得有合法出边"
            assert any(frm == state for frm, _ in illegal), f"{state} 必须显式登记非法出边"
        # 非法迁移必须给出真实拒绝码（不得留空或写成合法）
        for (frm, to), code in illegal.items():
            assert code not in ("", "—"), f"{frm}->{to} 非法迁移必须给拒绝错误码"

    doc = COMPAT_MATRIX.read_text(encoding="utf-8")
    declared = re.search(
        r"issuedBinding 合法 (\d+) 条 / 非法 (\d+) 条；deletionReceipt 合法 (\d+) 条 / 非法 (\d+) 条", doc
    )
    assert declared, "compatibility_matrix.md 缺少条目数声明行"
    binding_legal, binding_illegal = _transition_matrix("B")
    deletion_legal, deletion_illegal = _transition_matrix("D")
    assert tuple(int(value) for value in declared.groups()) == (
        len(binding_legal),
        len(binding_illegal),
        len(deletion_legal),
        len(deletion_illegal),
    )


def test_illegal_transitions_are_rejected_by_interface_contract() -> None:
    """F-15：非法迁移必须由业务拒绝（真实错误码 + pyi 声明），不得静默改写状态。"""
    doc = COMPAT_MATRIX.read_text(encoding="utf-8")
    for rule in (
        "旧 binding 不得唤醒",
        "唯一可执行态",
        "propagating 必须有推进凭据",
        "deleted 只能由 propagating 迁入",
        "回执不得改写",
        "非法迁移一律业务拒绝",
    ):
        assert rule in doc, rule
    assert "next_retry_at" in doc and "failures" in doc

    # 拒绝码不得自造：必须存在于 errors.md 错误码表
    errors = (ROOT / "core" / "errors.md").read_text(encoding="utf-8")
    for marker in ("B", "D"):
        _, illegal = _transition_matrix(marker)
        for (frm, to), code in illegal.items():
            assert code in errors, f"{frm}->{to} 的拒绝码 {code} 不在 errors.md 错误码表"

    # 接口契约：pyi 必须声明「非法迁移被拒」的返回语义
    pyi = (ROOT / "core" / "motivation_v2.pyi").read_text(encoding="utf-8")
    submit = pyi.split("async def submit_binding", 1)[1].split("async def delete", 1)[0]
    delete = pyi.split("async def delete", 1)[1].split("class DecisionRuntime", 1)[0]
    assert "非法状态迁移" in submit and "decision_binding_rejected" in submit
    assert "非法迁移" in delete and "deletion_failed" in delete and "deletion_in_progress" in delete
    assert "为终态" in delete

    # 具体判定：终态重放 / 跳级 / 回退全部落在非法集，正向路径不得被判非法
    _, binding_illegal = _transition_matrix("B")
    _, deletion_illegal = _transition_matrix("D")
    for frm, to in (("committed", "selected"), ("prepared", "committed"), ("expired", "committed")):
        assert (frm, to) in binding_illegal, (frm, to)
    for frm, to in (("accepted", "deleted"), ("failed", "deleted"), ("pending_retry", "deleted")):
        assert (frm, to) in deletion_illegal, (frm, to)
    legal, _ = _transition_matrix("D")
    assert ("propagating", "deleted") in legal


# ---------------------------------------------------------------- effectiveMode 求交载体（GN-004 终复审 P-04）
#
# 背景：人类裁决「`mode` 与 CX-O `enabled` / `auto_start` 求交 + fail-closed」，但冻结标的原先无载体——
# pyi 的 arbitrate 仍收配置原文 `mode`，ext 也没有承载求交结果的定义。以下四组测试把裁决钉进契约：
# ① `ext#/definitions/effectiveMode`（含 `forced_off=true ⇒ effective_mode=off`）；
# ② compatibility_matrix.md §5 的 8 组求交表（逐行按 §2.2 口径独立复算，禁止抄表）；
# ③ pyi 不再出现裸 `mode: str`；④ CX-S 主 config 侧只读、不求交。

MODE_VOCABULARY = ("off", "observe", "shadow", "enabled")
EFFECTIVE_MODE_CAUSES = ("enabled_false", "auto_start_false", "mode_off", "ok")
GATE_CAUSES = ("enabled_false", "auto_start_false")


def _resolve_effective_mode(enabled: bool, auto_start: bool, mode: str) -> tuple[str, str, bool]:
    """design/t8_arbitration.md §2.2 求交口径的测试侧独立实现：优先级 enabled > auto_start > mode，只压不上抬。"""
    if not enabled:
        return "off", "enabled_false", True
    if not auto_start:
        return "off", "auto_start_false", True
    if mode == "off":
        return "off", "mode_off", False
    return mode, "ok", False


def _effective_mode_instance(effective_mode: str, configured_mode: str, cause: str, forced_off: bool) -> dict:
    return {
        "effective_mode": effective_mode,
        "configured_mode": configured_mode,
        "cause": cause,
        "forced_off": forced_off,
    }


def _effective_mode_rows() -> list[dict]:
    """解析 compatibility_matrix.md §5 求交表：编号 / enabled / auto_start / configured_mode / effective_mode / cause / forced_off / 说明。"""
    doc = COMPAT_MATRIX.read_text(encoding="utf-8")
    assert "## 5." in doc, "compatibility_matrix.md 缺少 §5（effective_mode 求交表）"
    section = doc.split("## 5.", 1)[1]
    rows: list[dict] = []
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 8 or not re.fullmatch(r"E\d+", cells[0]):
            continue
        for index in (1, 2, 6):
            assert cells[index] in ("true", "false"), f"{cells[0]}: 第 {index} 列必须是裸 true/false，实际 {cells[index]!r}"
        rows.append(
            {
                "id": cells[0],
                "enabled": cells[1] == "true",
                "auto_start": cells[2] == "true",
                "configured_mode": cells[3],
                "effective_mode": cells[4],
                "cause": cells[5],
                "forced_off": cells[6] == "true",
            }
        )
    return rows


def test_effective_mode_definition_matches_ruling() -> None:
    """P-04：ext 必须承载求交结果（四键全必填、additionalProperties=false、枚举与裁决一致）。"""
    definition = EXT_SCHEMA["definitions"]["effectiveMode"]
    assert definition["additionalProperties"] is False
    assert set(definition["required"]) == {"effective_mode", "configured_mode", "cause", "forced_off"}
    assert tuple(definition["properties"]["effective_mode"]["enum"]) == MODE_VOCABULARY
    assert tuple(definition["properties"]["configured_mode"]["enum"]) == MODE_VOCABULARY
    assert tuple(definition["properties"]["cause"]["enum"]) == EFFECTIVE_MODE_CAUSES
    assert definition["properties"]["forced_off"]["type"] == "boolean"
    # 缺条件即 fail-open：forced_off=true 必须被压到 off
    assert any(
        rule.get("then", {}).get("properties", {}).get("effective_mode", {}).get("const") == "off"
        and rule.get("if", {}).get("properties", {}).get("forced_off", {}).get("const") is True
        for rule in definition["allOf"]
    ), "effectiveMode 缺少 forced_off=true ⇒ effective_mode=off 的 if-then"


def test_effective_mode_rejects_forced_off_with_non_off_mode() -> None:
    """P-04 反向：forced_off=true 而 effective_mode≠off 必须被拒；cause / forced_off 不得自相矛盾。"""
    forced = _effective_mode_instance("enabled", "enabled", "enabled_false", True)
    assert not _definition_valid(forced, "effectiveMode", doc="ext")
    for mode in ("observe", "shadow", "enabled"):
        assert not _definition_valid({**forced, "effective_mode": mode}, "effectiveMode", doc="ext"), mode
    # 正向：同一 cause 下沉到 off 合法（configured_mode 保留原值便于审计）
    assert _definition_valid({**forced, "effective_mode": "off", "configured_mode": "shadow"}, "effectiveMode", doc="ext")
    # cause=ok 不得带 forced_off=true（ok 的语义是"未被压平"）
    assert not _definition_valid(_effective_mode_instance("shadow", "shadow", "ok", True), "effectiveMode", doc="ext")
    # gate cause 不得漏声明 forced_off=true，也不得停在非 off
    for cause in GATE_CAUSES:
        assert not _definition_valid(_effective_mode_instance("off", "off", cause, False), "effectiveMode", doc="ext"), cause
        assert not _definition_valid(_effective_mode_instance("enabled", "enabled", cause, True), "effectiveMode", doc="ext"), cause
    # mode_off 是用户显式关档（非 gate 强制），必须 off 且 forced_off=false
    assert not _definition_valid(_effective_mode_instance("enabled", "off", "mode_off", False), "effectiveMode", doc="ext")
    assert not _definition_valid(_effective_mode_instance("off", "off", "mode_off", True), "effectiveMode", doc="ext")
    # 收口：多余键 / 非法 cause / 缺键全部拒绝（不得靠默认值补齐）
    good = _effective_mode_instance("off", "off", "mode_off", False)
    assert _definition_valid(good, "effectiveMode", doc="ext")
    assert not _definition_valid({**good, "reason": "x"}, "effectiveMode", doc="ext")
    assert not _definition_valid({**good, "cause": "shadow"}, "effectiveMode", doc="ext")
    for key in good:
        partial = dict(good)
        del partial[key]
        assert not _definition_valid(partial, "effectiveMode", doc="ext"), key


def test_effective_mode_intersection_table_matches_schema() -> None:
    """P-04：§5 求交表 8 行必须与 effectiveMode 定义一致，且输出列等于按 §2.2 口径重算的结果。"""
    rows = _effective_mode_rows()
    assert len(rows) == 8, f"§5 求交表必须 8 行（关键组合），实际 {len(rows)}"
    assert len({(row["enabled"], row["auto_start"], row["configured_mode"]) for row in rows}) == 8, "8 行入参三元组必须两两互异"
    for row in rows:
        assert row["configured_mode"] in MODE_VOCABULARY, row
        assert row["effective_mode"] in MODE_VOCABULARY, row
        assert row["cause"] in EFFECTIVE_MODE_CAUSES, row
        expected = _resolve_effective_mode(row["enabled"], row["auto_start"], row["configured_mode"])
        actual = (row["effective_mode"], row["cause"], row["forced_off"])
        assert actual == expected, f"{row['id']}: 表内输出 {actual} 与求交口径 {expected} 不一致"
        instance = _effective_mode_instance(
            row["effective_mode"], row["configured_mode"], row["cause"], row["forced_off"]
        )
        _validate_definition(instance, "effectiveMode", doc="ext")

    # 覆盖闭合：4 个 cause 与 4 个 effective_mode 都必须出现
    assert {row["cause"] for row in rows} == set(EFFECTIVE_MODE_CAUSES)
    assert {row["effective_mode"] for row in rows} == set(MODE_VOCABULARY)
    # 出站三条全关的两种来源都必须在表内：gate 强制（forced_off=true）与用户显式 mode=off（forced_off=false）
    off_rows = [row for row in rows if row["effective_mode"] == "off"]
    assert len(off_rows) == 5, off_rows
    assert {row["forced_off"] for row in off_rows} == {True, False}
    assert {"enabled_false", "auto_start_false", "mode_off"} == {row["cause"] for row in off_rows}


def test_arbitrate_takes_effective_mode_not_raw_mode() -> None:
    """P-04：pyi 的 arbitrate 入参必须是求交结果，不得再收配置原文 `mode`；两份 pyi 同口径。"""
    # 两份 pyi 都必须用 effective_mode + mode_cause（GN-004 第三轮 F-04a：CX-O 侧原先仍是裸 `mode: str`）
    pyi_files = (
        (ROOT / "core" / "motivation_v2.pyi", "class JevJudge"),
        (ROOT / "core" / "cx_o_interface_stub.pyi", "class CxoAffectClient"),
    )
    for path, boundary in pyi_files:
        text = path.read_text(encoding="utf-8")
        arbitrate = text.split("def arbitrate", 1)[1].split(boundary, 1)[0]
        assert "*, " in arbitrate or "*,\n" in arbitrate, f"{path.name}：arbitrate 必须是 keyword-only"
        assert "effective_mode: str" in arbitrate and "mode_cause: str" in arbitrate, f"{path.name}：缺 effective_mode / mode_cause"
        assert (
            arbitrate.index("effective_mode: str")
            < arbitrate.index("mode_cause: str")
            < arbitrate.index("grants: Mapping[str, bool]")
        ), f"{path.name}：入参顺序必须与主 pyi 一致"
        assert not re.search(r"(?<![\w_])mode: str", text), (
            f"{path.name}：pyi 不得再出现裸 `mode: str` 参数（配置原文不是仲裁入参）"
        )

    pyi = (ROOT / "core" / "motivation_v2.pyi").read_text(encoding="utf-8")
    arbitrate = pyi.split("def arbitrate", 1)[1].split("class JevJudge", 1)[0]
    assert "不得直接传配置原文" in arbitrate and "求交" in arbitrate
    assert "forced_off" in arbitrate or "mode_cause != \"ok\"" in arbitrate
    # CX-O 侧存根必须指认同源口径，不得自成第二套说法
    cx_o_arbitrate = (ROOT / "core" / "cx_o_interface_stub.pyi").read_text(encoding="utf-8").split(
        "def arbitrate", 1
    )[1].split("class CxoAffectClient", 1)[0]
    assert "求交" in cx_o_arbitrate, "CX-O pyi 必须写明入参取求交结果"
    # 文档侧同步：矩阵 §5 与 pyi 必须描述同一个求交口径
    matrix = COMPAT_MATRIX.read_text(encoding="utf-8")
    assert "effective_mode 求交表" in matrix
    assert "AffectPolicy.arbitrate" in matrix and "effective_mode" in matrix


def test_config_declares_effective_mode_comes_from_cxo() -> None:
    """P-04：CX-S 主 config 不计算求交；只读展示键不得带 default（不参与默认值补全）。"""
    props = CONFIG["properties"]
    for key in ("enabled_ref", "auto_start_ref"):
        assert key in props, key
        assert props[key]["type"] == "boolean"
        assert "default" not in props[key], f"{key} 是只读展示键，不得带 default"
        assert "只读" in props[key]["description"] and "不参与" in props[key]["description"]
    filled = _fill_defaults(CONFIG, {})
    jsonschema.validate(filled, CONFIG)
    assert "enabled_ref" not in filled and "auto_start_ref" not in filled
    assert "effective_mode" not in filled, "CX-S 侧不落 effective_mode 默认值（求交结果只能由 CX-O 传入）"
    assert "不计算" in props["mode"]["description"] and "effective_mode" in props["mode"]["description"]
    assert "enabled_ref" in CONFIG["description"] and "不计算" in CONFIG["description"]


# ---------------------------------------------------------------- 人类裁决 2026-12-12（D-09 / D-15 / D-22 / D-23）
#
# 四条裁决的共同形态是「诊断/原因没有机器可读载体」「同一码在两层各有一套说法」「判据常量散落在正文」。
# 以下测试把每条裁决钉进契约，并对每条都给出至少一个反例，防止「字段加了但约束没接上」。

VISUAL_MISSING_REASONS = ("no_image", "encode_failed", "expired", "handle_missing")
LATENT_SHAPE_FIELDS = ("n_rows", "nx", "ny", "n_embd", "dtype")


def _latent_shape() -> dict:
    return {"n_rows": 729, "nx": 27, "ny": 27, "n_embd": 4096, "dtype": "f32"}


def test_visual_evidence_carries_missing_reason_and_latent_shape() -> None:
    """D-09：失败分类从夹具 `expected` 升格为契约字段，且 status 与 missing_reason 双向收口。"""
    definition = EXT_SCHEMA["definitions"]["visualEvidence"]
    assert definition["additionalProperties"] is False
    assert tuple(definition["properties"]["missing_reason"]["enum"]) == VISUAL_MISSING_REASONS
    shape = definition["properties"]["latent_shape"]
    assert shape["additionalProperties"] is False
    assert set(shape["required"]) == set(LATENT_SHAPE_FIELDS)
    for field in ("n_rows", "nx", "ny", "n_embd"):
        assert shape["properties"][field] == {"type": "integer", "minimum": 1}, field
    assert shape["properties"]["dtype"] == {"enum": ["f32"]}, "dtype 只允许 f32（AC-5 的 float32 对拍口径）"
    # 两个字段都是可选（未进 required）——不得因为新增诊断而抬高既有夹具的门槛
    assert not {"latent_shape", "missing_reason"} & set(definition["required"])

    rules = definition["allOf"]
    implies = next(rule for rule in rules if rule.get("if") == {"required": ["missing_reason"]})
    assert implies["then"]["properties"]["visual_status"]["enum"] == ["missing", "unknown"]
    forbids = next(rule for rule in rules if rule.get("then") == {"properties": {"missing_reason": False}})
    assert forbids["if"]["properties"]["visual_status"]["enum"] == ["observed", "calibrated"]

    # 正向：missing/unknown × 四个原因全部合法；observed 可带 latent_shape 但不带 missing_reason
    for status in ("missing", "unknown"):
        for reason in VISUAL_MISSING_REASONS:
            _validate_definition({"visual_status": status, "missing_reason": reason}, "visualEvidence", doc="ext")
    _validate_definition(
        {"visual_status": "missing", "missing_reason": "expired", "latent_shape": _latent_shape()},
        "visualEvidence",
        doc="ext",
    )
    _validate_definition({"visual_status": "observed", "latent_shape": _latent_shape()}, "visualEvidence", doc="ext")

    # 反向①：observed/calibrated 出现 missing_reason 必须被拒（不得声称有证据又声称没图）
    for status in ("observed", "calibrated"):
        assert not _definition_valid(
            {"visual_status": status, "missing_reason": "no_image"}, "visualEvidence", doc="ext"
        ), status
    # 反向②：missing_reason 落在 missing/unknown 之外的档位（uncalibrated）也必须被拒
    assert not _definition_valid(
        {"visual_status": "uncalibrated", "missing_reason": "no_image"}, "visualEvidence", doc="ext"
    )
    # 反向③：自由文本/越界枚举值一律拒绝
    for reason in ("decode_failed", "", "NO_IMAGE", "no_image "):
        assert not _definition_valid(
            {"visual_status": "missing", "missing_reason": reason}, "visualEvidence", doc="ext"
        ), reason
    # 反向④：latent_shape 收口与下界
    for broken in (
        {k: v for k, v in _latent_shape().items() if k != "n_embd"},
        {**_latent_shape(), "dtype": "f64"},
        {**_latent_shape(), "n_rows": 0},
        {**_latent_shape(), "layout": "BSNH"},
    ):
        assert not _definition_valid(
            {"visual_status": "observed", "latent_shape": broken}, "visualEvidence", doc="ext"
        ), broken


def test_visual_missing_reason_fixture_variant_is_registered_and_valid() -> None:
    """D-09 夹具变体：新场景必须同时落盘、登记 index 与 DEFINITION_CHECKS，且内嵌证据可校验。"""
    fixture = json.loads((ROOT / "mock" / "scenarios" / "vision.missing_reason.json").read_text(encoding="utf-8"))
    evidence = fixture["input"]["visual_evidence"]
    _validate_definition(evidence, "visualEvidence", doc="ext")
    assert evidence["missing_reason"] == fixture["expected"]["missing_reason"] == "expired"
    assert evidence["latent_shape"] == fixture["expected"]["latent_shape_echo"]
    assert fixture["expected"]["fusion_delta"] == 0, "unknown 视觉证据必须零融合增量"
    index = json.loads((ROOT / "mock" / "scenarios" / "index.json").read_text(encoding="utf-8"))
    assert index["scenarios"]["vision.missing_reason"]["ext_schema_definitions"] == ["visualEvidence"]
    module = _load_scenario_validator()
    assert module.DEFINITION_CHECKS["vision.missing_reason"] == (
        ("input/visual_evidence", "ext", "visualEvidence"),
    )


JEV_DEGRADED_REASONS = ("invalid_json", "out_of_range", "timeout", "schema_mismatch")
JEV_PROBABILITY_SOURCES = ("model", "rule", "fallback")


def test_jev_result_degraded_requires_reason_and_source() -> None:
    """D-15：jevResult 的 degraded=true 必须带 degraded_reason + probabilities_source（对齐事件层口径）。"""
    props = SCHEMA["definitions"]["jevResult"]["properties"]
    assert tuple(props["degraded_reason"]["enum"]) == JEV_DEGRADED_REASONS
    assert tuple(props["probabilities_source"]["enum"]) == JEV_PROBABILITY_SOURCES
    assert not {"degraded_reason", "probabilities_source"} & set(SCHEMA["definitions"]["jevResult"]["required"])

    degraded = get_scenario("jev.choice_ok")
    degraded.update({"degraded": True, "degraded_reason": "invalid_json", "probabilities_source": "rule"})
    _validate_definition(degraded, "jevResult")
    # 必填收紧：缺任一字段即拒（原缺陷正是 jevResult 侧缺这条收紧）
    for missing in ("degraded_reason", "probabilities_source"):
        partial = {key: value for key, value in degraded.items() if key != missing}
        assert not _definition_valid(partial, "jevResult"), missing
    # 词表分层：不得套用事件投影层的 deterministic_rule / manual，也不得自造原因
    for bad in ("decode_failed", "schema_error", "TIMEOUT", ""):
        assert not _definition_valid({**degraded, "degraded_reason": bad}, "jevResult"), bad
    for bad in ("deterministic_rule", "manual", "MODEL"):
        assert not _definition_valid({**degraded, "probabilities_source": bad}, "jevResult"), bad
    # 只收紧 degraded=true 一侧：degraded=false / 缺省仍可缺这两字段
    _validate_definition(get_scenario("jev.choice_ok"), "jevResult")
    undeclared = get_scenario("jev.score_ok")
    undeclared["degraded"] = False
    _validate_definition(undeclared, "jevResult")


def test_errors_md_documents_jev_invalid_output_dual_track() -> None:
    """D-15：errors.md 必须把 jev_invalid_output 写成双轨（内部 200+degraded / 对外 502）+ 映射表。"""
    errors = (ROOT / "core" / "errors.md").read_text(encoding="utf-8")
    rows = [line for line in errors.splitlines() if line.startswith("| `jev_invalid_output`")]
    assert len(rows) == 1, rows
    row = rows[0]
    for token in ("200", "degraded", "502", "§1.1", "jevResult"):
        assert token in row, (token, row)
    assert "### 1.1" in errors, "缺少双轨映射小节"
    section = errors.split("### 1.1", 1)[1].split("## 2.", 1)[0]
    for token in ("内部评价层", "对外 provider 层", "200", "502", "degraded=true"):
        assert token in section, token
    for token in (*JEV_DEGRADED_REASONS, *JEV_PROBABILITY_SOURCES):
        assert token in section, token
    assert "不得双向混用" in section and "不得互相套用" in section
    # 错误码总数不因双轨说明而减少（38 码表仍完整）
    table_rows = [
        line for line in errors.split("## 2.", 1)[0].splitlines()
        if line.startswith("| `") and line.count("|") == 6
    ]
    assert len(table_rows) == 38, len(table_rows)


def test_config_watermark_and_buffer_are_const_with_legacy_alias_only() -> None:
    """D-22：两键 const 化（2000 / 1000），旧名 event_watermark_ms 只作读入别名。

    别名策略取「旧名写入必须被拒」而非「按别名归一」：schema 由 additionalProperties=false 天然
    拒绝旧名，归一动作留在加载层（契约层不承认第二个键名），这样契约只有一套真相、且写入路径
    不会因为静默归一而让配置文件长期停在旧名上。
    """
    props = CONFIG["properties"]
    assert "out_of_order_watermark_ms" in props and "event_watermark_ms" not in props
    watermark = props["out_of_order_watermark_ms"]
    assert watermark["const"] == 2000 and watermark["default"] == 2000
    assert "minimum" not in watermark and "maximum" not in watermark, "const 化后不得再留区间（两处真相）"
    assert "别名" in watermark["description"] and "event_watermark_ms" in watermark["description"]
    assert "写入必须用新名" in watermark["description"]
    buffer_max = props["event_buffer_max"]
    assert buffer_max["const"] == 1000 and buffer_max["default"] == 1000
    assert "minimum" not in buffer_max and "maximum" not in buffer_max

    assert _config_valid({"out_of_order_watermark_ms": 2000, "event_buffer_max": 1000})
    for legacy in (
        {"event_watermark_ms": 2000},
        {"event_watermark_ms": 2000, "out_of_order_watermark_ms": 2000},
    ):
        assert not _config_valid(legacy), legacy
    for key, value in (("out_of_order_watermark_ms", 1999), ("event_buffer_max", 999), ("event_buffer_max", 1001)):
        assert not _config_valid({key: value}), (key, value)

    # 夹具 / 基准负载中的旧名同步：写入侧 JSON（mock / bench / fixtures）里不得再出现旧键。
    # core/*.json 自身除外——config schema 的 description 需要把旧名登记为"读入别名"。
    write_side = sorted((ROOT / "mock").rglob("*.json")) + sorted((ROOT / "bench").rglob("*.json")) + sorted((ROOT / "fixtures").rglob("*.json"))
    assert write_side, "写入侧 JSON 夹具集合不得为空（否则本断言空转）"
    for path in write_side:
        if "__pycache__" in path.parts:
            continue
        assert "event_watermark_ms" not in path.read_text(encoding="utf-8"), path
    gap = json.loads((ROOT / "mock" / "scenarios" / "event.gap.json").read_text(encoding="utf-8"))
    assert gap["input"]["out_of_order_watermark_ms"] == 2000
    bench = json.loads((ROOT / "bench" / "bench_inputs.json").read_text(encoding="utf-8"))
    assert bench["policy"]["out_of_order_watermark_ms"] == 2000
    jsonschema.validate(bench["policy"], CONFIG)


D23_CONST_TOLERANCES = {"probability_sum_tolerance": 1e-5, "visual_cosine_min": 0.99999, "visual_nrmse_max": 0.001}
D23_RANGED_KEYS = {"a10_cache_ttl_s": (300, 1, 3600), "deletion_retry_interval_s": (5, 1, 300)}


def test_config_carries_acceptance_tolerances_and_intervals() -> None:
    """D-23：AC-5/AC-12 的判据常量入 config（const），两个运营间隔键入 config（硬区间）。"""
    props = CONFIG["properties"]
    for key, value in D23_CONST_TOLERANCES.items():
        spec = props[key]
        assert spec["const"] == value, (key, spec)
        assert spec["default"] == value, (key, spec)
        assert "验收判据参数" in spec["description"], key
        assert _config_valid({key: value}), key
        assert not _config_valid({key: value * 10}), f"{key} 是 const，改值必须被拒"
    for key, (default, lo, hi) in D23_RANGED_KEYS.items():
        spec = props[key]
        assert spec["default"] == default, key
        assert spec["minimum"] == lo and spec["maximum"] == hi, key
        assert "const" not in spec, f"{key} 是运营可调键，不得 const 化"
        assert _config_valid({key: default}), key
        for bad in (lo - 1, hi + 1):
            assert not _config_valid({key: bad}), (key, bad)
    # D-23 同时消掉 deletion_slo_target_s 的自指缺口（原先写"重试间隔另行配置"）
    slo = props["deletion_slo_target_s"]["description"]
    assert "deletion_retry_interval_s" in slo and "另行配置" not in slo
    assert "验收判据参数" in CONFIG["description"]
    filled = _fill_defaults(CONFIG, {})
    jsonschema.validate(filled, CONFIG)
    for key, value in D23_CONST_TOLERANCES.items():
        assert filled[key] == value, key
    for key, (default, _, _) in D23_RANGED_KEYS.items():
        assert filled[key] == default, key


# ---------------------------------------------------------------- AC-3 载体扩展（P1–P4，人类已批准 ASK-31）
#
# 四项全部 MINOR（纯新增）：P1 四个可选字段、P2 枚举扩值、P3/P4 两个新事件类型 + 新 payload 定义。
# 本组测试对每项都给出正例与至少一个反例，并锁定「event.type 10 值 / eventPayload.oneOf 10 分支 /
# event.allOf 11 段」的四方一致性，防止出现「枚举接受但 payload 不绑定」的半生效态。

AC3_EVENT_TYPES = (
    "observation.text",
    "observation.asr",
    "observation.visual",
    "action.result",
    "appraisal.created",
    "calibration.manual",
    "lifecycle",
    "deletion.tombstone",
    "feedback",
    "calibration.affect",
)
AC3_NEED_IDS = ("curiosity", "social_need", "creative_drive", "fatigue", "belonging", "competence", "autonomy", "safety")
AC3_FEEDBACK_RATINGS = ("appropriate", "too_strong", "uncomfortable")


def _appraisal_payload() -> dict:
    """冻结夹具 payload.appraisal_created 的最小形状（P1 的向后兼容基线）。"""
    return {
        "source": "jev",
        "degraded": False,
        "reason": None,
        "question_id": "q-appraisal-1",
        "probabilities": {"curious": 0.6, "bored": 0.4},
        "probabilities_source": "model",
        "confidence": 0.72,
        "intent_created": True,
        "episode_id": "episode-1",
        "model_revision": "qwen3-4b-instruct@2026-11",
        "head_version": "head-v1",
        "prompt_version": "prompt-v3",
        "calibration_version": None,
    }


def test_appraisal_carriers_are_optional_and_sign_consistent() -> None:
    """P1：四个新字段全部可选；need_relevance 键锁 8 needs；goal_state 与 target_relevance 符号由 allOf 强制。"""
    definition = EXT_SCHEMA["definitions"]["appraisalCreatedPayload"]
    assert definition["additionalProperties"] is False
    assert not {"control", "target_relevance", "goal_state", "need_relevance"} & set(definition["required"])
    assert definition["properties"]["need_relevance"]["minProperties"] == 1
    assert definition["properties"]["need_relevance"]["maxProperties"] == 8
    assert definition["properties"]["need_relevance"]["propertyNames"]["enum"] == list(AC3_NEED_IDS)
    assert definition["properties"]["goal_state"]["enum"] == ["promote", "hinder", "neutral", "unknown"]

    # 正向：冻结夹具原样（不带新字段）仍合法 —— 向后兼容的核心断言
    _validate_definition(_appraisal_payload(), "appraisalCreatedPayload", doc="ext")
    # 正向：四字段齐全且自洽
    _validate_definition(
        {
            **_appraisal_payload(),
            "control": 0.35,
            "target_relevance": 0.5,
            "goal_state": "promote",
            "need_relevance": {"competence": 0.8, "social_need": 0.2},
        },
        "appraisalCreatedPayload",
        doc="ext",
    )
    # 正向：unknown 只能 null（不得把「不知道」写成 0）
    _validate_definition(
        {**_appraisal_payload(), "goal_state": "unknown", "target_relevance": None},
        "appraisalCreatedPayload",
        doc="ext",
    )

    # 反向：刻意不加 arousal（与 t5 §5.2 派生规则形成双真相）
    assert not _definition_valid(
        {**_appraisal_payload(), "arousal": 0.7}, "appraisalCreatedPayload", doc="ext"
    )
    # 反向：越界与键集
    for broken in (
        {"control": 1.2},
        {"target_relevance": -1.4},
        {"need_relevance": {"libido": 0.5}},
        {"need_relevance": {"curiosity": 1.5}},
        {"need_relevance": {}},
    ):
        assert not _definition_valid(
            {**_appraisal_payload(), **broken}, "appraisalCreatedPayload", doc="ext"
        ), broken
    # 反向：goal_state 与 target_relevance 符号自相矛盾（4 档各一条）
    for goal_state, value in (
        ("promote", -0.4),
        ("hinder", 0.4),
        ("neutral", 0.3),
        ("unknown", 0.0),
    ):
        assert not _definition_valid(
            {**_appraisal_payload(), "goal_state": goal_state, "target_relevance": value},
            "appraisalCreatedPayload",
            doc="ext",
        ), (goal_state, value)
    # 反向：degraded=true 的既有收紧不得因扩字段而放松
    assert not _definition_valid(
        {"source": "jev", "degraded": True, "confidence": 0.3}, "appraisalCreatedPayload", doc="ext"
    )


def test_appraisal_source_accepts_independent_llm_only() -> None:
    """P2：source 枚举 4 → 5（+independent_llm）；旧值全保留，自造名仍非法。"""
    enum = EXT_SCHEMA["definitions"]["appraisalCreatedPayload"]["properties"]["source"]["enum"]
    assert enum == ["jev", "deterministic_fallback", "rule", "manual", "independent_llm"]
    _validate_definition({**_appraisal_payload(), "source": "independent_llm"}, "appraisalCreatedPayload", doc="ext")
    for legacy in ("jev", "deterministic_fallback", "rule", "manual"):
        _validate_definition({**_appraisal_payload(), "source": legacy}, "appraisalCreatedPayload", doc="ext")
    for bad in ("llm_appraisal", "independent", ""):
        assert not _definition_valid(
            {**_appraisal_payload(), "source": bad}, "appraisalCreatedPayload", doc="ext"
        ), bad


def test_event_type_enum_and_payload_union_cover_ten_classes() -> None:
    """P3/P4 落点：event.type 10 值、event.allOf 11 段、eventPayload.oneOf 10 分支，四方逐字一致。"""
    main_types = SCHEMA["definitions"]["event"]["properties"]["type"]["enum"]
    ext_types = EXT_SCHEMA["definitions"]["eventPayload"]["properties"]["type"]["enum"]
    assert tuple(main_types) == AC3_EVENT_TYPES
    assert tuple(ext_types) == AC3_EVENT_TYPES

    branches = SCHEMA["definitions"]["event"]["allOf"]
    assert len(branches) == 11, branches  # 1 条 generation_round + 10 条 payload 绑定
    bound = [branch for branch in branches if branch.get("if", {}).get("properties", {}).get("type")]
    assert len(bound) == 10
    for branch in bound:
        event_type = branch["if"]["properties"]["type"]["const"]
        ref = branch["then"]["properties"]["payload"]["$ref"]
        assert event_type in AC3_EVENT_TYPES, event_type
        target = ref.split("#/definitions/", 1)[1]
        assert target in EXT_SCHEMA["definitions"], (event_type, target)

    union = EXT_SCHEMA["definitions"]["eventPayload"]["oneOf"]
    assert len(union) == 10
    assert [branch["properties"]["type"]["const"] for branch in union] == list(AC3_EVENT_TYPES)
    # 定义数 20 → 22（feedbackPayload / calibrationAffectPayload）
    assert len(EXT_SCHEMA["definitions"]) == 22


def test_feedback_payload_contract() -> None:
    """P3：feedback 三档闭集 + 必绑 intent 版本；不得夹带 need/情绪数值。"""
    definition = EXT_SCHEMA["definitions"]["feedbackPayload"]
    assert definition["required"] == ["rating", "intent_id", "intent_version"]
    assert tuple(definition["properties"]["rating"]["enum"]) == AC3_FEEDBACK_RATINGS
    assert definition["properties"]["intent_version"]["minimum"] == 1

    _validate_definition(
        {"rating": "appropriate", "intent_id": "intent-7", "intent_version": 3, "episode_id": "e-1",
         "reason": None, "state_version": 41},
        "feedbackPayload",
        doc="ext",
    )
    for bad in (
        {"rating": "too_weak", "intent_id": "intent-7", "intent_version": 3},  # 第四档未裁决
        {"rating": "too_strong", "intent_id": "intent-7"},  # 缺版本
        {"rating": "too_strong", "intent_id": "intent-7", "intent_version": 0},  # 版本下界
        {"rating": "too_strong", "intent_id": "", "intent_version": 2},  # 空 intent_id
        {"rating": "too_strong", "intent_id": "intent-7", "intent_version": 2,
         "need_id": "safety", "after": 0.1},  # 冒充 calibration
    ):
        assert not _definition_valid(bad, "feedbackPayload", doc="ext"), bad

    event = _event()
    event["type"] = "feedback"
    event["payload"] = {"rating": "uncomfortable", "intent_id": "intent-7", "intent_version": 3}
    _validate_definition(event, "event")
    event["payload"] = {"rating": "uncomfortable", "intent_id": "intent-7"}
    assert not _definition_valid(event, "event")


def test_calibration_affect_payload_contract() -> None:
    """P4：只允许 valence/arousal；arousal 拒负值（不夹取）；confirmed_by_human 硬锁 const true。"""
    definition = EXT_SCHEMA["definitions"]["calibrationAffectPayload"]
    assert definition["required"] == ["target", "before", "after", "confirmed_by_human"]
    assert definition["properties"]["target"]["enum"] == ["valence", "arousal"]
    assert definition["properties"]["confirmed_by_human"]["const"] is True

    _validate_definition(
        {"target": "valence", "before": 0.4, "after": -0.2, "reason": "人工确认：本轮情绪过亮",
         "confirmed_by_human": True, "cooldown_s": 60, "state_version": 42},
        "calibrationAffectPayload",
        doc="ext",
    )
    _validate_definition(
        {"target": "arousal", "before": 0.8, "after": 0.3, "confirmed_by_human": True},
        "calibrationAffectPayload",
        doc="ext",
    )
    for bad in (
        {"target": "arousal", "before": -0.5, "after": 0.3, "confirmed_by_human": True},  # 负值必须拒收
        {"target": "arousal", "before": 0.5, "after": 1.5, "confirmed_by_human": True},  # 上界
        {"target": "valence", "before": 0.1, "after": 0.6, "confirmed_by_human": False},  # 自报人工确认
        {"target": "control", "before": 0.3, "after": 0.9, "confirmed_by_human": True},  # 污染证据链
        {"target": "certainty", "before": 0.3, "after": 0.9, "confirmed_by_human": True},
        {"target": "valence", "before": 0.1, "confirmed_by_human": True},  # 缺 after
        {"target": "valence", "before": 0.1, "after": 0.2, "confirmed_by_human": True,
         "need_id": "safety"},  # 混用 calibration.manual
        {"target": "valence", "before": 0.1, "after": 0.2, "confirmed_by_human": True,
         "cooldown_s": 3601},  # 冷却上界
    ):
        assert not _definition_valid(bad, "calibrationAffectPayload", doc="ext"), bad

    event = _event()
    event["type"] = "calibration.affect"
    event["payload"] = {"target": "arousal", "before": 0.8, "after": 0.3, "confirmed_by_human": True}
    _validate_definition(event, "event")
    event["payload"] = {"target": "arousal", "before": -0.1, "after": 0.3, "confirmed_by_human": True}
    assert not _definition_valid(event, "event")


def test_ac3_fixtures_are_registered_and_project_to_event_payload_union() -> None:
    """新夹具必须同时落盘、登记 index.ext_scenarios、并过 main.event + ext.payload + 联合投影三层。"""
    index = json.loads((ROOT / "mock" / "scenarios" / "index.json").read_text(encoding="utf-8"))
    cases = (
        ("payload.appraisal_carriers", "appraisalCreatedPayload", "appraisal.created"),
        ("payload.feedback", "feedbackPayload", "feedback"),
        ("payload.calibration_affect", "calibrationAffectPayload", "calibration.affect"),
    )
    for stem, definition, event_type in cases:
        entry = index["ext_scenarios"][stem]
        assert entry["file"] == f"ext/{stem}.json"
        assert entry["event_payload_projection"] == "required"
        assert entry["checks"] == [
            {"schema": "main", "definition": "event", "pointer": "input/event"},
            {"schema": "ext", "definition": definition, "pointer": "input/event/payload"},
        ]
        document = json.loads((ROOT / "mock" / "scenarios" / "ext" / f"{stem}.json").read_text(encoding="utf-8"))
        event = document["input"]["event"]
        assert event["type"] == event_type
        _validate_definition(event, "event")
        _validate_definition(event["payload"], definition, doc="ext")
        _validate({"type": event["type"], "payload": event["payload"]}, {"$ref": "#/definitions/eventPayload"}, EXT_SCHEMA)



