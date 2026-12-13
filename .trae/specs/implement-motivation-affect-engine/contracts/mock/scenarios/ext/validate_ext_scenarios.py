r"""校验 mock/scenarios/ext 下的 ext 场景夹具：JSON 可解析 + 内嵌契约对象通过 jsonschema。

用法（在仓库根 c:\CX-S 执行）：

    python .trae\specs\implement-motivation-affect-engine\contracts\mock\scenarios\ext\validate_ext_scenarios.py

与 ../validate_scenarios.py 的分工：本脚本只校验 index.json 的 `ext_scenarios` 分组，
resolver 同时挂载 main 与 ext 两份 schema，供跨文件 $ref 解析。

时间戳（F-11）：校验器构造统一走 `contracts/fixtures/_validator.py::make_format_checker()`，
令 `format: date-time` 真正可执行（原生 `FormatChecker()` 未注册该格式，会静默放行非法值）；
另用 `find_invalid_timestamps()` 兜住 schema 未声明 format 的位置（如 `expected` 里的时间戳）。
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

import jsonschema

HERE = Path(__file__).resolve().parent
SCENARIOS = HERE.parent
CONTRACTS = HERE.parents[2]
CORE = CONTRACTS / "core"


def load_validator_helper():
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

MAIN = json.loads((CORE / "motivation_v2.schema.json").read_text(encoding="utf-8"))
EXT = json.loads((CORE / "motivation_v2_ext.schema.json").read_text(encoding="utf-8"))
BASE = MAIN["$id"].rsplit("/", 1)[0] + "/"
DOCS = {"main": MAIN, "ext": EXT}
STORE = {
    BASE + "motivation_v2.schema.json": MAIN,
    BASE + "motivation_v2_ext.schema.json": EXT,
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


def validator_for(schema_key: str, definition: str) -> jsonschema.Draft7Validator:
    """以完整文档为 resolver 根，并挂载另一份 schema，供跨文件 $ref 解析。

    `format_checker` 用 helper 自建实例（F-11）：原生 `FormatChecker()` 不注册 `date-time`，
    会让非法时间戳静默通过；此处换成能真正强制 RFC3339 的实例，断言未放宽。
    """
    document = DOCS[schema_key]
    return jsonschema.Draft7Validator(
        {"$ref": f"#/definitions/{definition}"},
        resolver=jsonschema.RefResolver(base_uri=document["$id"], referrer=document, store=STORE),
        format_checker=make_format_checker(),
    )


def expect_rejected(instance: object, schema_key: str, definition: str) -> bool:
    """返回 True 表示确实被拒绝。"""
    return not validator_for(schema_key, definition).is_valid(instance)


def negative_control() -> int:
    """反向对照：证明 ext 侧校验确实生效（而非空转通过）。"""
    cases = (
        ("main", "episode", {"episode_id": "episode-1", "cxo_agent_id": "agent-default"}),
        ("main", "precheckResult", {"steer_request_id": 1, "candidates": []}),
        ("ext", "observationTextPayload", {}),
        ("ext", "observationAsrPayload", {"text": "x", "confidence": 1.5}),
        ("ext", "intent", {"intent_id": "i", "intent_version": 1, "state_version": 0,
                           "cxo_agent_id": "a", "ttl_s": 30, "status": "rejected"}),
        ("ext", "needsCatalog", {"catalog_version": "draft-v1", "needs": []}),
        ("ext", "a10Attestation", {"report_sha256": "0" * 64, "verdict": "pass",
                                   "coverage": {"mode": "exact", "spec_count": 1, "probe_count": 0}}),
        # 证明 main.event 已跨文档 $ref 到 ext.observationTextPayload（绑定生效，非空转）
        ("main", "event", {"schema_version": 1, "event_id": "e", "cxo_agent_id": "a", "session_id": "s",
                           "seq": 0, "ts": "2026-12-12T12:00:00Z", "type": "observation.text",
                           "privacy_class": "ephemeral", "payload": {}}),
        # 正向覆盖的反向对照：deletion.tombstone 缺 deletion_epoch 必须被联合拒绝
        ("ext", "eventPayload", {"type": "deletion.tombstone",
                                 "payload": {"deletion_id": "del-1", "scope": "session",
                                             "redacted_counts": {"cxo": 1, "cx_s": 1},
                                             "failed_counts": {"cxo": 0, "cx_s": 0},
                                             "next_retry_at": None}}),
        # 判别唯一性：合法 lifecycle payload 不能借 observation.text 的 type 通过联合
        ("ext", "eventPayload", {"type": "observation.text",
                                 "payload": {"event": "started", "component": "c1",
                                             "state_version": 0, "ts": "2026-12-12T12:00:00Z"}}),
        # deletion_epoch 必须 ≥1
        ("ext", "deletionTombstonePayload", {"deletion_id": "del-1", "deletion_epoch": 0,
                                             "scope": "session",
                                             "redacted_counts": {"cxo": 1, "cx_s": 0},
                                             "failed_counts": {"cxo": 0, "cx_s": 0},
                                             "next_retry_at": None}),
        # observation.visual 的 fusion_delta=0 不变量非空转：uncalibrated + 非 0 必须被联合拒绝
        ("ext", "observationVisualPayload", {"visual_evidence": {"visual_status": "uncalibrated"},
                                             "fusion_delta": 0.2}),
    )
    failures = 0
    for schema_key, definition, instance in cases:
        if expect_rejected(instance, schema_key, definition):
            _log("INFO", f"PASS negative-control {definition}({schema_key}) 拒绝了不完整对象")
        else:
            _log("ERROR", f"FAIL negative-control {definition}({schema_key}) 未拒绝不完整对象（校验空转）")
            failures += 1
    return failures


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
    if expect_rejected(event, "main", "event"):
        _log("ERROR", "FAIL timestamp-gate 合法 ts 的基线与事件被判拒绝（对照基线本身不合法）")
        failures += 1
    if expect_rejected({**event, "ts": "2026-12-12T16:45:44"}, "main", "event"):
        _log("INFO", "PASS timestamp-gate 缺时区的本地时间被 date-time 检查器拒绝")
    else:
        _log("ERROR", "FAIL timestamp-gate 缺时区时间仍通过（format: date-time 未生效）")
        failures += 1
    if expect_rejected({**event, "ts": "2026-02-30T00:00:00Z"}, "main", "event"):
        _log("INFO", "PASS timestamp-gate 形状对但日期非法的时间被拒绝")
    else:
        _log("ERROR", "FAIL timestamp-gate 非法日期仍通过（format: date-time 空转）")
        failures += 1
    return failures


def main() -> int:
    started = time.perf_counter()
    failures = negative_control()
    failures += timestamp_gate_control()

    index = json.loads((SCENARIOS / "index.json").read_text(encoding="utf-8"))
    entries = index["ext_scenarios"]
    on_disk = {p.stem for p in HERE.glob("*.json")}
    indexed = set(entries)

    for missing in sorted(indexed - on_disk):
        _log("ERROR", f"index.json 指向不存在的 ext 夹具: {missing}")
        failures += 1
    for extra in sorted(on_disk - indexed):
        _log("ERROR", f"ext/{extra}.json 未登记在 index.json 的 ext_scenarios")
        failures += 1

    matched = 0
    for stem in sorted(entries):
        entry = entries[stem]
        path = HERE / entry["file"].rsplit("/", 1)[-1]
        detail: list[str] = []
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            if not REQUIRED_KEYS.issubset(document):
                raise AssertionError(f"缺少必需顶层键: {sorted(REQUIRED_KEYS - set(document))}")
            invalid_timestamps = find_invalid_timestamps(document)
            if invalid_timestamps:
                raise AssertionError(f"非法 RFC3339 时间戳（含 schema 未声明 format 的位置）: {invalid_timestamps}")
            if document["scenario"] != stem:
                raise AssertionError(f"scenario={document['scenario']} 与文件名不一致")
            for check in entry.get("checks", ()):
                instance = resolve(document, check["pointer"])
                validator_for(check["schema"], check["definition"]).validate(instance)
                matched += 1
                detail.append(f"{check['pointer']}->{check['definition']}({check['schema']})")

            projection = entry.get("event_payload_projection")
            if projection:
                if projection != "required":
                    raise AssertionError(f"event_payload_projection 只接受 required，实际 {projection!r}")
                event = resolve(document, "input/event")
                union_instance = {"type": event["type"], "payload": event["payload"]}
                validator_for("ext", "eventPayload").validate(union_instance)
                matched += 1
                detail.append("projection->eventPayload(ext)")

            equals_default = entry.get("equals_schema_default")
            if equals_default:
                expected_default = EXT["definitions"][equals_default]["default"]
                if resolve(document, "input/needs_catalog") != expected_default:
                    raise AssertionError(f"input/needs_catalog 与 ext {equals_default}.default 不一致")
                matched += 1
                detail.append(f"equals ext {equals_default}.default")
        except (AssertionError, jsonschema.ValidationError, KeyError, IndexError) as exc:
            _log("ERROR", f"FAIL ext/{path.name}: {exc}")
            failures += 1
            continue
        _log("INFO", f"PASS ext/{path.name}  [{', '.join(detail) if detail else 'parse+structure'}]")

    _log("INFO", f"files={len(on_disk)} indexed={len(indexed)} matched={matched}")
    _log("INFO" if failures == 0 else "ERROR",
         f"failures={failures} elapsed={(time.perf_counter() - started) * 1000:.1f}ms")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
