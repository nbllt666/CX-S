r"""校验 runtime/runtime_fixtures 下的样例：JSON 可解析 + 通过对应 JSON Schema + 跨字段不变量。

用法（在仓库根 c:\CX-S 执行）：

    python .trae\specs\implement-motivation-affect-engine\contracts\runtime\runtime_fixtures\validate_runtime_fixtures.py

退出码 0 = 全部 PASS；1 = 有 FAIL。
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import jsonschema

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parent
SCHEMAS = {
    "visual_handle.ok.json": RUNTIME / "visual_handle.schema.json",
    "engine_timing.server_applied.json": RUNTIME / "engine_timing.schema.json",
    "engine_timing.bind_rejected_after_first_token.json": RUNTIME / "engine_timing.schema.json",
}
TIMING_FIELDS = ("t0", "t1", "t2", "t3", "t4", "t5", "t6")


def _log(tag: str, message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{tag}] {message}")


def _reject_constant(name: str):
    raise ValueError(f"数值必须有限，发现 {name}")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)


def validate(schema: dict, instance: object) -> None:
    validator = jsonschema.Draft7Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(instance), key=str)
    if errors:
        raise errors[0]


def _ts(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def check_visual_handle(document: dict) -> None:
    """draft-07 无法表达的派生关系与几何自洽。"""
    sha = document["content_sha256"]
    handle = document["vision_handle"]
    key = document["engine_img_key"]
    if handle != sha[:32]:
        raise AssertionError("vision_handle 必须等于 content_sha256[:32]")
    if key != handle[:16]:
        raise AssertionError("engine_img_key 必须等于 vision_handle[:16]")
    if document["nx"] * document["ny"] != document["n_rows"]:
        raise AssertionError("nx * ny 必须等于 n_rows")
    if not _ts(document["created_at"]) < _ts(document["expires_at"]):
        raise AssertionError("created_at 必须早于 expires_at")
    if " " in document["sve_path_ref"]:
        raise AssertionError("sve_path_ref 不得含空格（引擎按空格切分路径与 ids）")


def check_engine_timing(document: dict) -> None:
    """单调时钟非递减；已可见即流开始。"""
    stamps = [document[name] for name in TIMING_FIELDS if document[name] is not None]
    if stamps != sorted(stamps):
        raise AssertionError(f"t0～t6 必须非递减，实际 {stamps}")
    if document["stream_started"] and document["t6"] is None:
        raise AssertionError("stream_started=true 必须有 t6（已可见即流开始）")
    if document["bind_status"] == "rejected_after_first_token" and not document["stream_started"]:
        raise AssertionError("rejected_after_first_token 必须 stream_started=true，禁止整轮重试")
    if (document["bind_status"] == "rejected_after_first_token") != (document["cancel_reason"] == "binding_rejected"):
        raise AssertionError("bind_status=rejected_after_first_token 必须与 cancel_reason=binding_rejected 同时出现")


def negative_control() -> int:
    """反向对照：证明校验确实生效（而非空转通过）。"""
    handle_schema = load(SCHEMAS["visual_handle.ok.json"])
    timing_schema = load(SCHEMAS["engine_timing.server_applied.json"])
    good_handle = load(HERE / "visual_handle.ok.json")
    good_timing = load(HERE / "engine_timing.server_applied.json")

    def dropped(base: dict, name: str) -> dict:
        clone = dict(base)
        clone.pop(name)
        return clone

    cases = (
        ("visual_handle 缺 content_sha256", handle_schema, dropped(good_handle, "content_sha256"), None),
        ("visual_handle 路径含空格", handle_schema, {**good_handle, "sve_path_ref": "/mnt/c/CX-S/data/vision cache/a.sve"}, None),
        ("visual_handle handle 与 sha 不匹配", handle_schema, {**good_handle, "vision_handle": "0" * 32}, check_visual_handle),
        ("engine_timing 多出未知字段", timing_schema, {**good_timing, "retry": "no"}, None),
        ("engine_timing 已可见但 t6 为空", timing_schema, {**good_timing, "t6": None}, None),
        (
            "engine_timing 首token后拒绝却 stream_started=false",
            timing_schema,
            {**good_timing, "bind_status": "rejected_after_first_token", "stream_started": False},
            None,
        ),
    )

    failures = 0
    for label, schema, instance, extra_check in cases:
        try:
            validate(schema, instance)
            if extra_check is not None:
                extra_check(instance)
        except (jsonschema.ValidationError, AssertionError):
            _log("INFO", f"PASS negative-control {label} 被拒绝")
        else:
            _log("ERROR", f"FAIL negative-control {label} 未被拒绝（校验空转）")
            failures += 1

    try:
        check_engine_timing({**good_timing, "t2": good_timing["t1"] - 1})
    except AssertionError:
        _log("INFO", "PASS negative-control t0～t6 逆序被拒绝")
    else:
        _log("ERROR", "FAIL negative-control t0～t6 逆序未被拒绝")
        failures += 1
    return failures


def main() -> int:
    started = time.perf_counter()
    failures = negative_control()

    for name, schema_path in SCHEMAS.items():
        path = HERE / name
        schema = load(schema_path)
        try:
            document = load(path)
            validate(schema, document)
            if schema_path.name == "visual_handle.schema.json":
                check_visual_handle(document)
            else:
                check_engine_timing(document)
        except (AssertionError, jsonschema.ValidationError, KeyError, ValueError) as exc:
            _log("ERROR", f"FAIL {name}: {exc}")
            failures += 1
            continue
        _log("INFO", f"PASS {name}  [{schema_path.name} + 跨字段不变量]")

    _log("INFO", f"files={len(SCHEMAS)} schemas={len(set(SCHEMAS.values()))}")
    _log("INFO" if failures == 0 else "ERROR", f"failures={failures} elapsed={(time.perf_counter() - started) * 1000:.1f}ms")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
