r"""contracts 统一校验器 helper：双文档 store + 禁网 + 可强制 `format: date-time` 的 FormatChecker。

为什么需要这个文件（F-19 / F-11）
--------------------------------
1. **双文档 store**：`motivation_v2.schema.json`（main）与 `motivation_v2_ext.schema.json`（ext）
   互为对方的 `$ref` 目标（`event.payload` 按 type 分支 → ext 的 8 类 payload；`issuedBinding.ack`
   → ext 的 `steerAck`；ext 的 4 个公共原语 → main）。校验任一文档的 definition 时，resolver 必须
   同时挂载两份文档，否则跨文档 `$ref` 会退化到联网解析并抛 `_RefResolutionError`。
2. **禁网**：resolver 的 `http`/`https` handler 一律抛错，未挂载的 URI 立刻失败而不是出网解析。
3. **`format: date-time` 可执行**：见下。

当前环境的格式校验缺口（2026-12-12 实测，jsonschema 4.26.0 / Windows）
---------------------------------------------------------------------
`jsonschema.FormatChecker()` 只注册了 10 个检查器：
`color / date / email / idn-email / idn-hostname / ipv4 / ipv6 / regex / time / uuid`，
**不包含 `date-time`**——因为环境未安装 `rfc3339-validator`（也未安装 `strict_rfc3339`）。
后果是 `{"type": "string", "format": "date-time"}` 被**静默忽略**：

    Draft7Validator({"type": "string", "format": "date-time"},
                    format_checker=FormatChecker()).is_valid("not-a-timestamp")  # -> True（0 error）

因此本模块用 `datetime.fromisoformat` + 显式 RFC3339 语法自校验，并把检查器注册进**本模块自建**的
FormatChecker 实例（`make_format_checker()`），不改 jsonschema 全局状态。

边界
----
* 本文件**只提供 helper**，不改写任何校验脚本的断言。已接入本 helper 的入口（F-11 第一批）：
  `mock/scenarios/validate_scenarios.py`、`mock/scenarios/ext/validate_ext_scenarios.py`——两者只把
  "校验器构造"换成 `make_format_checker()`，并额外用 `find_invalid_timestamps()` 兜住未被 schema
  覆盖的时间戳字段，断言一条未放宽。
* 尚未接入（第二批）：`runtime/runtime_fixtures/validate_runtime_fixtures.py`、
  `fixtures/test_contract_drafts.py`、`fixtures/check_root_dispatch.py`、`fixtures/golden/*`。
  迁移方式见 `contracts/README_verify.md` §六。
* **不自动安装** `rfc3339-validator`：是否安装由人类决定，见 `contracts/README_verify.md` §五。
  即使将来安装，本模块的 `check_timestamp()` 仍然有效（自校验不依赖第三方包）。

用法
----
    from _validator import validate, is_valid, check_timestamp, find_invalid_timestamps

    validate(instance, "main", "issuedBinding")   # 不通过抛首个 ValidationError
    is_valid(instance, "ext", "steerAck")          # -> bool
    check_timestamp("2026-12-12T12:00:00Z")        # 不合法抛 ValueError
    find_invalid_timestamps(fixture)               # -> [] 或 [(json_pointer, 非法值)]

命令行自检（不写任何文件）：

    python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\_validator.py --self-test
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

import jsonschema

CONTRACTS = Path(__file__).resolve().parents[1]  # contracts/
CORE = CONTRACTS / "core"

# schema_key -> 文件名。config / cx_o 也登记：cx_o 的 9 个共享键以相对文件名 $ref 到 config，
# 只有把 config 一起挂进 store，这些 $ref 才能离线解析。
SCHEMA_FILES: dict[str, str] = {
    "main": "motivation_v2.schema.json",
    "ext": "motivation_v2_ext.schema.json",
    "config": "motivation_v2_config.schema.json",
    "cx_o": "cx_o_autonomy_motivation_v2.schema.json",
}

DOCUMENTS: dict[str, dict] = {
    key: json.loads((CORE / name).read_text(encoding="utf-8")) for key, name in SCHEMA_FILES.items()
}

# main 的 $id 去掉文件名即为同目录基址；ext 的 $id 与之同前缀。
BASE = DOCUMENTS["main"]["$id"].rsplit("/", 1)[0] + "/"

# 同一份文档按 $id / 基址+文件名 / 纯文件名三种别名登记，兼顾绝对 $ref 与相对 $ref。
# 四份文档（main / ext / config / cx_o）的 $id 均已齐备，且同前缀：
#   config.$id == BASE + "motivation_v2_config.schema.json"（实测 True，见 README_verify.md §6.3）
#   cx_o.$id   == BASE + "cx_o_autonomy_motivation_v2.schema.json"
# 因此 config / cx_o 的"$id"别名与"基址+文件名"别名去重，四种别名登记后 store 实际 8 个键。
STORE: dict[str, dict] = {}
for _key, _name in SCHEMA_FILES.items():
    _doc = DOCUMENTS[_key]
    for _alias in (_doc.get("$id"), BASE + _name, _name):
        if _alias:
            STORE[_alias] = _doc


def forbid_remote(uri: str) -> object:
    """http(s) handler：任何未挂载到本地 store 的 URI 直接失败，禁止联网解析。"""
    raise AssertionError(f"禁止联网解析 $ref（未挂载到本地 store）: {uri}")


def _base_uri(schema_key: str) -> str:
    doc = DOCUMENTS[schema_key]
    return doc.get("$id") or (BASE + SCHEMA_FILES[schema_key])


def make_resolver(schema_key: str = "main") -> jsonschema.RefResolver:
    """双/多文档 store resolver：base_uri 取所选文档的 $id（缺省时取基址+文件名）。"""
    return jsonschema.RefResolver(
        base_uri=_base_uri(schema_key),
        referrer=DOCUMENTS[schema_key],
        store=dict(STORE),
        handlers={"http": forbid_remote, "https": forbid_remote},
    )


# RFC3339 date-time：必须带日期、时间、可选小数秒与**必需**的偏移（Z 或 ±HH:MM）。
# 不接受无偏移的本地时间（契约口径是 UTC）。
RFC3339_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})$"
)


def check_timestamp(value: str) -> str:
    """校验 RFC3339 date-time 字符串，返回原值；不合法抛 ValueError。

    两层校验：
    1. 语法层——必须形如 `YYYY-MM-DDTHH:MM:SS[.ffffff](Z|±HH:MM)`，拒绝无时区、缺秒、空格分隔；
    2. 语义层——用 `datetime.fromisoformat` 实际解析，拒绝 `2026-13-45T99:99:99Z`、
       `2026-02-30T00:00:00Z` 这类"形状对但日期非法"的值。
    """
    if not isinstance(value, str):
        raise ValueError(f"时间戳必须是字符串，收到 {type(value).__name__}: {value!r}")
    if not RFC3339_PATTERN.match(value):
        raise ValueError(
            f"非法 RFC3339 date-time: {value!r}"
            "（要求 YYYY-MM-DDTHH:MM:SS[.ffffff](Z|±HH:MM)，不接受无时区的本地时间）"
        )
    normalized = value.replace("Z", "+00:00").replace("z", "+00:00")
    try:
        datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"非法 RFC3339 date-time: {value!r}（{exc}）") from exc
    return value


def is_timestamp(value: str) -> bool:
    """check_timestamp 的布尔封装。"""
    try:
        check_timestamp(value)
    except ValueError:
        return False
    return True


# 形似时间戳的字符串：以 YYYY-MM-DD 开头且紧跟 T/空格（纯日期 YYYY-MM-DD 是 `format: date`，不受本规则管）。
TIMESTAMP_LIKE = re.compile(r"^\d{4}-\d{2}-\d{2}[Tt ]")


def find_invalid_timestamps(document: object, pointer: str = "") -> list[tuple[str, str]]:
    """递归找出文档中"形似时间戳但不是合法 RFC3339"的字符串，返回 [(json_pointer, 原值)]。

    存在的理由：schema 的 `format: date-time` 只覆盖声明了该 format 的字段，而夹具里的时间戳
    还散落在 `expected`、诊断字段等**未被 schema 覆盖**的位置——这些值一旦非法，下游按字符串
    直接拼装就会拿到不可解析的时间。本函数把这些位置一并纳入 `check_timestamp` 的强制口径。
    """
    if isinstance(document, dict):
        found: list[tuple[str, str]] = []
        for key, value in document.items():
            found.extend(find_invalid_timestamps(value, f"{pointer}/{key}"))
        return found
    if isinstance(document, list):
        found = []
        for index, value in enumerate(document):
            found.extend(find_invalid_timestamps(value, f"{pointer}/{index}"))
        return found
    if isinstance(document, str) and TIMESTAMP_LIKE.match(document) and not is_timestamp(document):
        return [(pointer, document)]
    return []


def make_format_checker(enforce_timestamps: bool = True) -> jsonschema.FormatChecker:
    """返回本模块自建的 FormatChecker；`enforce_timestamps=True` 时补注册 date-time。

    只改这个实例的检查器表（`FormatChecker.checks` 的实例级注册），不动 jsonschema 全局表。
    `["string", "null"]` 型的 `next_retry_at` 传 `None` 时不会被本检查器触达——
    格式检查只作用于字符串实例。
    """
    checker = jsonschema.FormatChecker()
    if enforce_timestamps:

        @checker.checks("date-time", raises=ValueError)
        def _date_time(value: object) -> bool:  # noqa: D401 - 检查器内部函数
            if not isinstance(value, str):
                return True  # 非字符串由 type 分支负责
            return is_timestamp(value)

    return checker


def validator_for(
    schema_key: str = "main",
    definition: str | None = None,
    *,
    enforce_timestamps: bool = True,
) -> jsonschema.Draft7Validator:
    """构造以完整文档为 resolver 根的 Draft7Validator。

    `definition=None` 时校验根 schema（含根 `oneOf` 分流）；给 definition 名时校验
    `#/definitions/<name>`——注意仍以**完整文档**为根，否则文档内的相对 `$ref` 会失效。
    """
    schema: object = (
        {"$ref": f"#/definitions/{definition}"} if definition else DOCUMENTS[schema_key]
    )
    return jsonschema.Draft7Validator(
        schema,
        resolver=make_resolver(schema_key),
        format_checker=make_format_checker(enforce_timestamps),
    )


def iter_errors(
    instance: object,
    schema_key: str = "main",
    definition: str | None = None,
    *,
    enforce_timestamps: bool = True,
) -> list[jsonschema.ValidationError]:
    """返回排序后的全部错误（便于稳定输出首条）。"""
    validator = validator_for(schema_key, definition, enforce_timestamps=enforce_timestamps)
    return sorted(validator.iter_errors(instance), key=str)


def is_valid(
    instance: object,
    schema_key: str = "main",
    definition: str | None = None,
    *,
    enforce_timestamps: bool = True,
) -> bool:
    return not iter_errors(instance, schema_key, definition, enforce_timestamps=enforce_timestamps)


def validate(
    instance: object,
    schema_key: str = "main",
    definition: str | None = None,
    *,
    enforce_timestamps: bool = True,
) -> None:
    """校验通过则返回 None，否则抛首个错误。"""
    errors = iter_errors(instance, schema_key, definition, enforce_timestamps=enforce_timestamps)
    if errors:
        raise errors[0]


# ---------------------------------------------------------------------------
# 自检：不改任何文件，只用内联对象证明 helper 的四条能力
# ---------------------------------------------------------------------------
GOOD_TIMESTAMPS = (
    "2026-12-12T12:00:00Z",
    "2026-12-12T16:45:44+08:00",
    "2026-12-12T12:00:00.123456Z",
)
BAD_TIMESTAMPS = (
    "not-a-timestamp",            # 完全不是时间
    "2026-12-12T16:45:44",        # 缺时区（本地时间不算 RFC3339 UTC）
    "2026-13-45T99:99:99Z",       # 形状对、日期非法
    "2026-02-30T00:00:00Z",       # 2 月没有 30 日
    "2026-12-12 12:00:00Z",       # 空格分隔而非 T
)

EPISODE = {
    "episode_id": "ep-1",
    "cxo_agent_id": "agent-default",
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

BINDING = {
    "cxo_agent_id": "agent-default",
    "session_id": "session-1",
    "turn_id": "turn-1",
    "generation_round": 1,
    "steer_request_id": 1001,
    "state_version": 7,
    "intent_id": "intent-lineage",
    "intent_version": 1,
    "engine_slot": 0,
    "binding_id": "binding-1",
    "candidate_execution_hash": "a" * 64,
    "a10_attestation_id": "a10-1",
    "expires_at": "2026-12-12T12:00:30Z",
    "status": "committed",
    "ack": {
        "applied": True,
        "units": 2,
        "engine_request_id": "engine-req-1",
        "binding_id": "binding-1",
        "degraded": False,
    },
}


def _log(tag: str, message: str) -> None:
    print(f"[{tag}] {message}")


def self_test() -> int:
    """返回失败项数；0 表示 helper 行为符合文档承诺。"""
    failures = 0

    def check(name: str, condition: bool, detail: str = "") -> None:
        nonlocal failures
        if condition:
            _log("PASS", f"{name}{('  ' + detail) if detail else ''}")
        else:
            failures += 1
            _log("FAIL", f"{name}{('  ' + detail) if detail else ''}")

    # 1. 环境证据：原生 FormatChecker 确实不拦 date-time（本 helper 的存在理由）
    native = jsonschema.Draft7Validator(
        {"type": "string", "format": "date-time"}, format_checker=jsonschema.FormatChecker()
    )
    check(
        "环境缺口：原生 FormatChecker 把 'not-a-timestamp' 判为合法（date-time 未注册）",
        native.is_valid("not-a-timestamp"),
        "-> 本 helper 必须自行强制",
    )

    # 2. 本 helper 强制 date-time
    check(
        "helper 强制 date-time：'not-a-timestamp' 被拒",
        not is_valid(EPISODE | {"started_at": "not-a-timestamp"}, "main", "episode"),
        "（episode.started_at）",
    )
    check(
        "helper 严格口径：缺时区的本地时间被拒",
        not is_valid(EPISODE | {"started_at": "2026-12-12T16:45:44"}, "main", "episode"),
    )
    check(
        "helper 不误伤：合法 episode 通过",
        is_valid(EPISODE, "main", "episode"),
    )
    check(
        "关闭开关时退回 jsonschema 原生行为（便于对拍）",
        is_valid(EPISODE | {"started_at": "not-a-timestamp"}, "main", "episode",
                 enforce_timestamps=False),
    )

    # 3. check_timestamp 正反样本
    for value in GOOD_TIMESTAMPS:
        check(f"check_timestamp 接受 {value!r}", is_timestamp(value))
    for value in BAD_TIMESTAMPS:
        check(f"check_timestamp 拒绝 {value!r}", not is_timestamp(value))
    try:
        check_timestamp(20261212)
    except ValueError:
        check("check_timestamp 拒绝非字符串入参", True)
    else:
        check("check_timestamp 拒绝非字符串入参", False)

    # 4. 跨文档 $ref 离线解析（main.issuedBinding.ack -> ext.steerAck）
    check(
        "跨文档 $ref：main.issuedBinding.ack 解析到 ext.steerAck（离线）",
        is_valid(BINDING, "main", "issuedBinding"),
    )
    broken = dict(BINDING)
    broken["ack"] = {"applied": True, "engine_request_id": "engine-req-1"}  # 缺 units/binding_id
    check(
        "跨文档 $ref 非空转：ack 缺必填字段被拒",
        not is_valid(broken, "main", "issuedBinding"),
    )
    check(
        "跨文档 $ref：ext.steerAck 独立校验同一对象",
        is_valid(BINDING["ack"], "ext", "steerAck"),
    )

    # 5. 禁网 handler
    try:
        forbid_remote("https://example.invalid/x.json")
    except AssertionError:
        check("未挂载 URI 被禁网 handler 拒绝（不发起真实请求）", True)
    else:
        check("未挂载 URI 被禁网 handler 拒绝（不发起真实请求）", False)

    # 6. 根 oneOf 分流仍可用（definition=None）
    check("根 oneOf：episode 唯一命中", is_valid(EPISODE, "main", None))

    _log("INFO", f"failures={failures}")
    return failures


def main(argv: list[str]) -> int:
    if argv and argv[0] not in ("--self-test", "-h", "--help"):
        _log("ERROR", f"未知参数 {argv[0]}；只支持 --self-test")
        return 2
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    return 1 if self_test() else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
