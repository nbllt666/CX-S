r"""校验 mock/scenarios 下的场景夹具：JSON 可解析 + 内嵌契约对象通过 jsonschema。

覆盖范围：
1. 主目录 JSON 夹具的内嵌对象——定义名可落在 main 或 ext 任一份 schema（`ext/` 分组夹具
   由 `ext/validate_ext_scenarios.py` 负责，本脚本不重复扫描该子目录）；
2. `provider.py` 中未落 JSON 夹具的场景（`binding.precheck` / `binding.tool_round`），
   直接对 `provider.get_scenario()` 的返回值做一次 definition 校验（冻结清单 C43）；
3. `index.json` 声明的 definition 必须逐个真的被执行（防止"声明已覆盖、实际空转"，C39 根因）。

时间戳（F-11）：校验器构造统一走 `contracts/fixtures/_validator.py::make_format_checker()`，
令 `format: date-time` 真正可执行（原生 `FormatChecker()` 未注册该格式，会静默放行非法值）；
另用 `find_invalid_timestamps()` 兜住 schema 未声明 format 的位置（如 `expected` 里的时间戳）。

用法（在仓库根 c:\CX-S 执行）：

    python .trae\specs\implement-motivation-affect-engine\contracts\mock\scenarios\validate_scenarios.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

import jsonschema

HERE = Path(__file__).resolve().parent
CONTRACTS = HERE.parents[1]
CORE = CONTRACTS / "core"


def load_validator_helper() -> Any:
    """按文件路径加载 contracts/fixtures/_validator.py，避免污染 sys.path 或引入包导入副作用。"""
    path = CONTRACTS / "fixtures" / "_validator.py"
    spec = importlib.util.spec_from_file_location("contracts_validator_helper", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


_HELPER = load_validator_helper()
make_format_checker = _HELPER.make_format_checker
find_invalid_timestamps = _HELPER.find_invalid_timestamps

SCHEMA_PATH = CORE / "motivation_v2.schema.json"
MAIN = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
EXT = json.loads((CORE / "motivation_v2_ext.schema.json").read_text(encoding="utf-8"))
# main 与 ext 互为对方的 $ref 目标（event.payload→payload 定义、issuedBinding.ack→steerAck），
# resolver 必须同时挂载两份文档的 $id，否则跨文档 $ref 会退化到联网解析并抛 _RefResolutionError。
STORE = {MAIN["$id"]: MAIN, EXT["$id"]: EXT}
DOCS = {"main": MAIN, "ext": EXT}

# 场景内嵌对象 -> 应通过的 (pointer, schema, definition)。未列出的场景只做结构解析校验。
DEFINITION_CHECKS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "event.duplicate": (("input/events/0", "main", "event"), ("input/events/1", "main", "event")),
    "event.seq_conflict": (("input/stored_event", "main", "event"), ("input/incoming_event", "main", "event")),
    "event.gap": (("input/events/0", "main", "event"), ("input/events/1", "main", "event")),
    "appraisal.timeout": (("input/question", "main", "jevQuestion"), ("expected/appraisal_event", "main", "event")),
    "appraisal.invalid_json": (("input/question", "main", "jevQuestion"),),
    "vision.shadow": (("input/visual_evidence", "ext", "visualEvidence"),),
    "vision.missing": (("input/visual_evidence", "ext", "visualEvidence"),),
    "vision.calibrated": (("input/visual_evidence", "ext", "visualEvidence"),),
    "vision.missing_reason": (("input/visual_evidence", "ext", "visualEvidence"),),
    "intent.expired": (("input/intent", "ext", "intent"),),
    "intent.state_stale": (("input/intent", "ext", "intent"),),
    "a10.ok": (("input/report", "ext", "a10Attestation"), ("input/binding", "main", "issuedBinding")),
    "a10.tampered": (("input/report", "ext", "a10Attestation"), ("input/binding", "main", "issuedBinding")),
    "steer.applied": (("input/binding", "main", "issuedBinding"), ("input/binding/ack", "ext", "steerAck")),
    "steer.join_timeout": (("input/binding", "main", "issuedBinding"),),
    "steer.bind_uncertain": (("input/binding", "main", "issuedBinding"),),
}

# provider.py 已实现但未落 JSON 夹具的场景 -> (schema, definition, 反向对照要删掉的必填字段)。
# binding.precheck 返回的是预检响应信封 precheckResponse（precheck 内联 precheckResult + 初始 bindings），
# 不是平铺的 precheckResult——后者不含 binding，用它做正向校验等于把契约理解回落到了已废弃口径。
# binding.tool_round 的形态是裸 9 字段上下文（无 binding_id 等 5 个签发字段），因此应过
# bindingContext 而非 issuedBinding——后者对它是必然拒绝，用它做正向校验等于把契约理解错。
PROVIDER_CHECKS: dict[str, tuple[str, str, str]] = {
    "binding.precheck": ("main", "precheckResponse", "bindings"),
    "binding.tool_round": ("main", "bindingContext", "intent_version"),
}

REQUIRED_KEYS = {"scenario", "input", "expected"}


def _log(tag: str, message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{tag}] {message}")


def resolve(document: object, pointer: str) -> object:
    node = document
    for part in pointer.split("/"):
        if not part:
            continue
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def _forbid_remote(uri: str) -> object:
    """http(s) handler：任何未在 STORE 中的 URI 都直接失败，禁止联网解析。"""
    raise AssertionError(f"禁止联网解析 $ref（未挂载到本地 store）: {uri}")


def make_resolver(schema_key: str = "main") -> jsonschema.RefResolver:
    """双文档 store resolver：base_uri 取所选文档的 $id，跨文档 $ref 只走本地文档。"""
    document = DOCS[schema_key]
    return jsonschema.RefResolver(
        base_uri=document["$id"],
        referrer=document,
        store=dict(STORE),
        handlers={"http": _forbid_remote, "https": _forbid_remote},
    )


def validate_definition(instance: object, definition: str, schema_key: str = "main") -> None:
    """以完整文档为 resolver 根校验 definitions，避免脱离根后 $ref 失效。

    `format_checker` 用 helper 自建实例（F-11）：原生 `FormatChecker()` 不注册 `date-time`，
    会让非法时间戳静默通过；此处换成能真正强制 RFC3339 的实例，断言未放宽。
    """
    validator = jsonschema.Draft7Validator(
        {"$ref": f"#/definitions/{definition}"},
        resolver=make_resolver(schema_key),
        format_checker=make_format_checker(),
    )
    errors = sorted(validator.iter_errors(instance), key=str)
    if errors:
        raise errors[0]


def check_vision_calibrated(document: dict) -> None:
    """fixture 夹具不得被生产信任：必须显式标注测试来源与占位签名。"""
    if document["input"].get("fixture") is not True:
        raise AssertionError("vision.calibrated 必须带 input.fixture=true")
    signature = document["input"].get("registration_signature", {})
    if signature.get("key_scope") != "test_only":
        raise AssertionError("vision.calibrated 签名必须标注 key_scope=test_only")
    if "PLACEHOLDER" not in str(signature.get("value", "")):
        raise AssertionError("vision.calibrated 必须使用测试专用签名占位值")
    if document["expected"].get("fixture") is not True or document["expected"].get("production_trusted") is not False:
        raise AssertionError("vision.calibrated 期望必须声明 fixture=true 且 production_trusted=false")


def timestamp_gate_control() -> int:
    """F-11 接线非空转：同一合法事件，只把 `ts` 换成缺时区的本地时间，必须被拒绝。

    原生 `FormatChecker()` 不含 `date-time` 检查器，未接线时这个事件会被判为合法；
    因此本对照同时证明"接线确实接上了"与"没有放宽其它断言"。
    """
    event = {
        "schema_version": 1,
        "event_id": "evt-ts-control",
        "cxo_agent_id": "agent-default",
        "session_id": "session-1",
        "seq": 0,
        "ts": "2026-12-12T12:00:00Z",
        "type": "observation.text",
        "privacy_class": "ephemeral",
        "state_version": 0,
        "payload": {"text": "ts-gate", "lang": "zh", "is_final": True},
    }
    failures = 0
    try:
        validate_definition(event, "event", "main")
    except jsonschema.ValidationError as exc:
        _log("ERROR", f"FAIL timestamp-gate 合法 ts 的基线与事件被判拒绝（对照基线本身不合法）: {exc}")
        failures += 1
    for bad_ts, label in (("2026-12-12T16:45:44", "缺时区的本地时间"),
                          ("2026-02-30T00:00:00Z", "形状对但日期非法")):
        try:
            validate_definition({**event, "ts": bad_ts}, "event", "main")
        except jsonschema.ValidationError:
            _log("INFO", f"PASS timestamp-gate {label} 被 date-time 检查器拒绝")
        else:
            _log("ERROR", f"FAIL timestamp-gate {label} 仍通过（format: date-time 未生效）")
            failures += 1
    return failures


def negative_control() -> int:
    """反向对照：证明 main / ext 两侧的 definition 校验都确实生效（而非空转通过）。"""
    cases = (
        ("event", "main", {"schema_version": 1}),
        ("issuedBinding", "main", {"cxo_agent_id": "agent-default"}),
        ("jevQuestion", "main", {"question_id": "q", "type": "choice", "instructions": "x", "candidates": []}),
        ("precheckResult", "main", {"steer_request_id": 1, "candidates": []}),
        ("visualEvidence", "ext", {"visual_status": "calibrated", "calibration_passed": True}),
        ("a10Attestation", "ext", {"report_sha256": "0" * 64, "verdict": "pass",
                                   "coverage": {"mode": "exact", "spec_count": 1, "probe_count": 0}}),
        ("steerAck", "ext", {"applied": True}),
    )
    failures = 0
    for definition, schema_key, instance in cases:
        try:
            validate_definition(instance, definition, schema_key)
        except jsonschema.ValidationError:
            _log("INFO", f"PASS negative-control {definition}({schema_key}) 拒绝了不完整对象")
        else:
            _log("ERROR", f"FAIL negative-control {definition}({schema_key}) 未拒绝不完整对象（校验空转）")
            failures += 1
    return failures


def check_index_coverage(index: dict) -> int:
    """index.json 声明的 definition 必须逐个真的被本脚本执行。

    C39 的根因是 index.json 已声明 `ext_schema_definitions`，而脚本只登记 main 定义，
    声明与实际校验脱节却无人报错。这里做双向一致断言，令同类缺口在下次改动时立即失败。
    """
    failures = 0
    for stem, entry in sorted(index["scenarios"].items()):
        checks = DEFINITION_CHECKS.get(stem, ())
        for schema_key, field in (("main", "schema_definitions"), ("ext", "ext_schema_definitions")):
            declared = set(entry.get(field, ()))
            actual = {definition for _, key, definition in checks if key == schema_key}
            if declared != actual:
                _log("ERROR", f"FAIL {stem} 的 index {field} 与脚本校验不一致：declared={sorted(declared)} actual={sorted(actual)}")
                failures += 1
    return failures


def load_provider() -> Any:
    """按文件路径加载 mock/provider.py，避免污染 sys.path 或引入包导入副作用。"""
    path = CONTRACTS / "mock" / "provider.py"
    spec = importlib.util.spec_from_file_location("mock_provider_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def check_provider(index: dict) -> int:
    """provider 的输出必须被校验一次（C43）：precheckResponse / bindingContext + 反向对照。"""
    failures = 0
    provider = load_provider()
    implemented = set(provider.SCENARIOS)
    declared = set(index.get("already_implemented_in_provider", ()))
    if implemented != declared:
        _log("ERROR", "FAIL index.json 的 already_implemented_in_provider 与 provider.SCENARIOS 不一致："
                      f"仅 provider={sorted(implemented - declared)} 仅 index={sorted(declared - implemented)}")
        failures += 1

    missing = sorted(set(PROVIDER_CHECKS) - implemented)
    if missing:
        _log("ERROR", f"FAIL PROVIDER_CHECKS 登记了 provider.SCENARIOS 中不存在的场景: {missing}")
        failures += 1

    # index.json 的 provider_checks 必须是脚本实际执行的 definition 的另一份声明：任一侧改定义
    # （例如 binding.precheck 退回平铺 precheckResult）而不改另一侧，同 C39 一样立即 FAIL。
    declared_checks = index.get("provider_checks", {})
    script_checks = {
        name: {"schema": schema_key, "definition": definition, "negative_control_drop": drop_field}
        for name, (schema_key, definition, drop_field) in PROVIDER_CHECKS.items()
    }
    if declared_checks != script_checks:
        _log("ERROR", "FAIL index.json 的 provider_checks 与脚本 PROVIDER_CHECKS 不一致："
                      f"declared={declared_checks} script={script_checks}")
        failures += 1

    for name, (schema_key, definition, drop_field) in sorted(PROVIDER_CHECKS.items()):
        try:
            scenario = provider.get_scenario(name)
            validate_definition(scenario, definition, schema_key)
        except (AssertionError, jsonschema.ValidationError, KeyError) as exc:
            _log("ERROR", f"FAIL provider.get_scenario({name!r}) 未通过 {definition}({schema_key}): {exc}")
            failures += 1
            continue
        _log("INFO", f"PASS provider.get_scenario({name!r})  [{definition}({schema_key})]")

        broken = {key: value for key, value in scenario.items() if key != drop_field}
        try:
            validate_definition(broken, definition, schema_key)
        except jsonschema.ValidationError:
            _log("INFO", f"PASS negative-control provider.{name} 删掉 {drop_field} 后被 {definition} 拒绝")
        else:
            _log("ERROR", f"FAIL negative-control provider.{name} 删掉 {drop_field} 后仍通过（校验空转）")
            failures += 1
    return failures


def main() -> int:
    started = time.perf_counter()
    failures = negative_control()
    failures += timestamp_gate_control()
    files = sorted(p for p in HERE.glob("*.json") if p.name != "index.json")

    index = json.loads((HERE / "index.json").read_text(encoding="utf-8"))
    indexed = {name: entry["file"] for name, entry in index["scenarios"].items()}
    on_disk = {p.stem for p in files}

    failures += check_index_coverage(index)
    failures += check_provider(index)

    for missing in sorted(set(indexed) - on_disk):
        _log("ERROR", f"index.json 指向不存在的文件: {missing}")
        failures += 1
    for extra in sorted(on_disk - set(indexed)):
        _log("ERROR", f"{extra}.json 未登记在 index.json")
        failures += 1

    for path in files:
        document = json.loads(path.read_text(encoding="utf-8"))
        stem = path.stem
        try:
            if not REQUIRED_KEYS.issubset(document):
                raise AssertionError(f"缺少必需顶层键: {sorted(REQUIRED_KEYS - set(document))}")
            if document["scenario"] != stem:
                raise AssertionError(f"scenario={document['scenario']} 与文件名不一致")
            if indexed.get(stem) != path.name:
                raise AssertionError("index.json 文件名不一致")
            invalid_timestamps = find_invalid_timestamps(document)
            if invalid_timestamps:
                raise AssertionError(f"非法 RFC3339 时间戳（含 schema 未声明 format 的位置）: {invalid_timestamps}")
            for pointer, schema_key, definition in DEFINITION_CHECKS.get(stem, ()):
                validate_definition(resolve(document, pointer), definition, schema_key)
            if stem == "vision.calibrated":
                check_vision_calibrated(document)
        except (AssertionError, jsonschema.ValidationError, KeyError, IndexError) as exc:
            _log("ERROR", f"FAIL {path.name}: {exc}")
            failures += 1
            continue
        checks = ", ".join(
            f"{pointer}->{definition}({schema_key})" for pointer, schema_key, definition in DEFINITION_CHECKS.get(stem, ())
        )
        _log("INFO", f"PASS {path.name}{('  [' + checks + ']') if checks else '  [parse+structure]'}")

    _log("INFO", f"files={len(files)} indexed={len(indexed)} schema={SCHEMA_PATH.name}")
    _log("INFO" if failures == 0 else "ERROR", f"failures={failures} elapsed={(time.perf_counter() - started) * 1000:.1f}ms")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
