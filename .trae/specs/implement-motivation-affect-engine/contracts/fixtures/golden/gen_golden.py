r"""生成并校验候选执行制品 golden vectors（canonicalization.md §3/§4）。

**默认只读**：不带 `--write` 时绝不落盘，行为等价于 `--check`（F-07）。
写操作必须由调用者显式声明 `--write`，避免"跑一次脚本就把夹具与 hash 覆盖掉"。

用法（在仓库根 c:\\CX-S 执行）：

    python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py
    python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py --check
    python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py --selftest
    python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py --check --selftest
    python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py --write

| 参数 | 落盘 | 行为 |
|---|---|---|
| （无参数） | 否 | 等价 `--check`：复算两份夹具的 hash 并与 `.sha256` 比对 |
| `--check` | 否 | 同上，显式写法（`run_all_contracts.py` 用这一条） |
| `--selftest` | 否 | 排除语义 + 敏感性自检 |
| `--check --selftest` | 否 | 两者串跑 |
| `--write` | **是** | 重写本目录内 4 个文件，再从磁盘回读复核 |

`--write` 与 `--check` 互斥。只写本目录内的 4 个文件，不触碰 contracts/core 与其它目录。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# canonicalization.md §3：只排除以下精确 JSON Pointer，禁止按字段名递归删除。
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

# canonicalization.md §4.4：JSON null 只允许以下线路语义，白名单之外一律拒绝。
# 路径按「字段名链」比较，数组下标不参与（与 strip_excluded 的口径一致）。
NULL_WHITELIST: frozenset[tuple[str, ...]] = frozenset(
    {
        # §2 输入对象示例中显式声明：无视觉权重的模型此字段为 null（结构性可空，非执行字段）。
        ("model", "vision_weights_sha256"),
        # derived unit 三处线路语义 null：g_raw（原值 NaN）、clamp_lo（该侧 -Infinity）、clamp_hi（该侧 +Infinity）。
        ("steer", "units", "g_raw"),
        ("steer", "units", "clamp_lo"),
        ("steer", "units", "clamp_hi"),
    }
)

# canonicalization.md §2/§4.6：必填执行字段。缺失即拒绝，canonicalizer 不得补默认值。
REQUIRED_FIELDS: dict[tuple[str, ...], tuple[str, ...]] = {
    (): ("schema_version", "model", "sources", "steer", "directions"),
    ("model",): (
        "tag",
        "engine",
        "engine_patch_sha256",
        "main_weights_sha256",
        "vision_weights_sha256",
        "compat_sha256",
    ),
    ("sources",): (
        "dir_registry_sha256",
        "calib_sha256",
        "preset_sha256",
        "mapping_ga_sha256",
        "a10_probe_set_sha256",
    ),
    ("steer",): ("v", "enabled", "n_streams", "hidden", "epsilon", "omega_tilde_layer", "tau_layer", "units"),
    ("steer", "units"): (
        "layer",
        "dir_slot",
        "layer_group",
        "alpha_abs",
        "g",
        "g_raw",
        "p_bar",
        "inv_sigma",
        "clamp_lo",
        "clamp_hi",
        "write_weight",
        "unit_role",
        "flags",
        "pair_mode",
        "opp_unit_index",
    ),
    ("directions",): ("dir_id", "dir_slot", "vector_table_sha256"),
}

FIXTURES = ("candidate_execution.q36_minimal", "candidate_execution.q4_bipolar")


def _log(tag: str, message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{tag}] {message}")


def _f32(value: float) -> float:
    """IEEE-754 binary32 -> 无损提升为 float64（canonicalization.md §4.3）。"""
    return struct.unpack("!f", struct.pack("!f", value))[0]


def strip_excluded(node: object, path: tuple[str, ...] = ()) -> object:
    """仅按精确 pointer 剔除；数组下标不参与 pointer 匹配，顺序保持不变。"""
    if isinstance(node, dict):
        return {k: strip_excluded(v, path + (k,)) for k, v in node.items() if path + (k,) not in EXCLUDED_POINTERS}
    if isinstance(node, list):
        return [strip_excluded(v, path) for v in node]
    return node


def _require_object(value: object, where: str) -> None:
    if not isinstance(value, dict):
        raise TypeError(f"{where} 必须是 JSON object，实际为 {type(value).__name__}")


def _require_fields(obj: dict, keys: tuple[str, ...], where: str) -> None:
    missing = [key for key in keys if key not in obj]
    if missing:
        raise ValueError(f"{where} 缺失必填执行字段（canonicalization.md §4.6，不得由 canonicalizer 补默认值）: {missing}")


def _reject_extra_null(node: object, path: tuple[str, ...] = ()) -> None:
    """白名单之外的 null 一律拒绝；被排除的精确 pointer 整棵子树不参与 hash，故跳过。"""
    if isinstance(node, dict):
        for key, value in node.items():
            child = path + (key,)
            if child in EXCLUDED_POINTERS:
                continue
            if value is None:
                if child in NULL_WHITELIST:
                    continue
                raise ValueError(f"null 仅允许 {sorted('/'.join(p) for p in NULL_WHITELIST)}（canonicalization.md §4.4）: 违规 /{'/'.join(child)}")
            _reject_extra_null(value, child)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if value is None:
                raise ValueError(f"null 不允许作为数组元素（canonicalization.md §4.4）: /{'/'.join(path)}[{index}]")
            _reject_extra_null(value, path)


def validate_artifact(artifact: object) -> None:
    """进入规范化前的结构校验：必填字段缺失、白名单外 null 均拒绝。"""
    _require_object(artifact, "(root)")
    _require_fields(artifact, REQUIRED_FIELDS[()], "(root)")
    for pointer in (("model",), ("sources",), ("steer",)):
        where = "/".join(pointer)
        _require_object(artifact[pointer[0]], where)
        _require_fields(artifact[pointer[0]], REQUIRED_FIELDS[pointer], where)
    units = artifact["steer"]["units"]
    if not isinstance(units, list) or not units:
        raise ValueError("steer/units 必须是非空数组")
    for index, unit in enumerate(units):
        where = f"steer/units[{index}]"
        _require_object(unit, where)
        _require_fields(unit, REQUIRED_FIELDS[("steer", "units")], where)
    directions = artifact["directions"]
    if not isinstance(directions, list) or not directions:
        raise ValueError("directions 必须是非空数组")
    for index, direction in enumerate(directions):
        where = f"directions[{index}]"
        _require_object(direction, where)
        _require_fields(direction, REQUIRED_FIELDS[("directions",)], where)
    _reject_extra_null(artifact)


def normalize(node: object) -> object:
    """浮点二进制32往返、-0.0 归一、拒绝 NaN/Infinity；整数保持整数。"""
    if isinstance(node, bool) or node is None or isinstance(node, (int, str)):
        return node
    if isinstance(node, float):
        if not math.isfinite(node):
            raise ValueError("NaN/Infinity 不得进入 execution hash")
        value = _f32(node)
        return 0.0 if value == 0.0 else value
    if isinstance(node, dict):
        return {k: normalize(v) for k, v in node.items()}
    if isinstance(node, list):
        return [normalize(v) for v in node]
    raise TypeError(f"不支持的类型: {type(node)!r}")


def canonical_text(artifact: dict) -> str:
    validate_artifact(artifact)
    payload = normalize(strip_excluded(artifact))
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def execution_hash(artifact: dict) -> str:
    return hashlib.sha256(canonical_text(artifact).encode("utf-8")).hexdigest()


def _sha(fill: str) -> str:
    return fill * 64


def q36_minimal() -> dict:
    """q36 单流最小执行制品：n_streams=1、write_weight 长度 1、derived unit 三处 null。"""
    return {
        "schema_version": 1,
        "agent_id": 1,
        "kappa": 1.0,
        "preset_version": "preset-q36-v1",
        "rules_version": "rules-v1",
        "prepared_at": "2026-12-12T12:00:00Z",
        "sent_at": "2026-12-12T12:00:01Z",
        "audit_created_at": "2026-12-12T12:00:02Z",
        "non_semantic_reason": "golden 夹具：展示用非语义字段，不参与 hash",
        "evidence_display": {"summary": "q36 minimal / 1 unit", "units_label": "valence_pos"},
        "model": {
            "tag": "qwen3.6:35a3b",
            "engine": "strata_q36",
            "engine_patch_sha256": _sha("1"),
            "main_weights_sha256": _sha("2"),
            "vision_weights_sha256": None,
            "compat_sha256": _sha("3"),
        },
        "sources": {
            "dir_registry_sha256": _sha("4"),
            "calib_sha256": _sha("5"),
            "preset_sha256": _sha("6"),
            "mapping_ga_sha256": _sha("7"),
            "a10_probe_set_sha256": _sha("8"),
        },
        "steer": {
            "v": 1,
            "enabled": True,
            "request_id": 1024,
            "n_streams": 1,
            "hidden": 2048,
            "epsilon": [0.0, 0.0],
            "omega_tilde_layer": [0.5],
            "tau_layer": [0.25],
            "units": [
                {
                    "layer": 31,
                    "dir_slot": 3,
                    "layer_group": 0,
                    "alpha_abs": 0.25,
                    "g": 0.5,
                    "g_raw": None,
                    "p_bar": 0.75,
                    "inv_sigma": 2.0,
                    "clamp_lo": None,
                    "clamp_hi": None,
                    "write_weight": [1.0],
                    "unit_role": 0,
                    "flags": 0,
                    "pair_mode": 0,
                    "opp_unit_index": -1,
                }
            ],
        },
        "directions": [{"dir_id": "valence_pos", "dir_slot": 3, "vector_table_sha256": _sha("9")}],
    }


def q4_bipolar() -> dict:
    """q4-lite 四流双极执行制品：n_streams=4、write_weight 长度 4、每侧单边 clamp。"""
    return {
        "schema_version": 1,
        "agent_id": 2,
        "kappa": 0.5,
        "preset_version": "preset-q4lite-v1",
        "rules_version": "rules-v1",
        "prepared_at": "2026-12-12T12:05:00Z",
        "sent_at": "2026-12-12T12:05:01Z",
        "audit_created_at": "2026-12-12T12:05:02Z",
        "non_semantic_reason": "golden 夹具：展示用非语义字段，不参与 hash",
        "evidence_display": {"summary": "q4-lite bipolar / 2 units", "units_label": "valence_pos + valence_neg"},
        "model": {
            "tag": "qwen3.5:4b-lite",
            "engine": "strata_q4",
            "engine_patch_sha256": _sha("a"),
            "main_weights_sha256": _sha("b"),
            "vision_weights_sha256": _sha("c"),
            "compat_sha256": _sha("d"),
        },
        "sources": {
            "dir_registry_sha256": _sha("e"),
            "calib_sha256": _sha("f"),
            "preset_sha256": _sha("0"),
            "mapping_ga_sha256": _sha("1"),
            "a10_probe_set_sha256": _sha("2"),
        },
        "steer": {
            "v": 1,
            "enabled": True,
            "request_id": 2048,
            "n_streams": 4,
            "hidden": 2560,
            "epsilon": [0.0, 0.125, 0.0, 0.125],
            "omega_tilde_layer": [0.5, 0.25],
            "tau_layer": [0.25, 0.75],
            "units": [
                {
                    "layer": 12,
                    "dir_slot": 5,
                    "layer_group": 0,
                    "alpha_abs": 0.375,
                    "g": 0.375,
                    "g_raw": 0.375,
                    "p_bar": 0.5,
                    "inv_sigma": 1.5,
                    "clamp_lo": None,
                    "clamp_hi": 1.25,
                    "write_weight": [1.0, 0.5, 0.25, 0.0],
                    "unit_role": 0,
                    "flags": 1,
                    "pair_mode": 1,
                    "opp_unit_index": 1,
                },
                {
                    "layer": 12,
                    "dir_slot": 6,
                    "layer_group": 0,
                    "alpha_abs": 0.25,
                    "g": -0.25,
                    "g_raw": None,
                    "p_bar": 0.5,
                    "inv_sigma": 1.5,
                    "clamp_lo": -1.25,
                    "clamp_hi": None,
                    "write_weight": [0.5, 0.5, 0.5, 0.5],
                    "unit_role": 1,
                    "flags": 1,
                    "pair_mode": 1,
                    "opp_unit_index": 0,
                },
            ],
        },
        "directions": [
            {"dir_id": "valence_pos", "dir_slot": 5, "vector_table_sha256": _sha("3")},
            {"dir_id": "valence_neg", "dir_slot": 6, "vector_table_sha256": _sha("4")},
        ],
    }


BUILDERS = {"candidate_execution.q36_minimal": q36_minimal, "candidate_execution.q4_bipolar": q4_bipolar}


def write_fixtures() -> None:
    for stem in FIXTURES:
        artifact = BUILDERS[stem]()
        path = ROOT / f"{stem}.json"
        # 先落盘，再从磁盘回读计算 hash：保证被 hash 的就是文件里的内容。
        path.write_bytes((json.dumps(artifact, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))
        digest = execution_hash(json.loads(path.read_text(encoding="utf-8")))
        (ROOT / f"{stem}.sha256").write_bytes(f"{digest}\n".encode("utf-8"))
        _log("INFO", f"wrote {path.name} -> {digest}")


def check_fixtures() -> int:
    failures = 0
    for stem in FIXTURES:
        json_path = ROOT / f"{stem}.json"
        sha_path = ROOT / f"{stem}.sha256"
        if not json_path.exists() or not sha_path.exists():
            _log("ERROR", f"missing fixture: {stem}")
            failures += 1
            continue
        expected = sha_path.read_text(encoding="utf-8").strip()
        actual = execution_hash(json.loads(json_path.read_text(encoding="utf-8")))
        if actual == expected:
            _log("INFO", f"PASS {stem}.json == {actual}")
        else:
            _log("ERROR", f"FAIL {stem}.json expected {expected} actual {actual}")
            failures += 1
    return failures


def selftest() -> int:
    """排除语义与敏感性自检：证明 hash 覆盖全部语义字段且不按字段名递归删除。"""
    base = q36_minimal()
    baseline = execution_hash(base)
    failures = 0

    def expect_same(label: str, mutate) -> None:
        nonlocal failures
        candidate = copy.deepcopy(base)
        mutate(candidate)
        if execution_hash(candidate) == baseline:
            _log("INFO", f"PASS same  {label}")
        else:
            _log("ERROR", f"FAIL same  {label}")
            failures += 1

    def expect_diff(label: str, mutate) -> None:
        nonlocal failures
        candidate = copy.deepcopy(base)
        mutate(candidate)
        if execution_hash(candidate) != baseline:
            _log("INFO", f"PASS diff  {label}")
        else:
            _log("ERROR", f"FAIL diff  {label}")
            failures += 1

    def expect_raise(label: str, mutate) -> None:
        nonlocal failures
        candidate = copy.deepcopy(base)
        mutate(candidate)
        try:
            execution_hash(candidate)
        except (TypeError, ValueError):
            _log("INFO", f"PASS reject {label}")
        else:
            _log("ERROR", f"FAIL reject {label}")
            failures += 1

    expect_same("prepared_at 变更不影响 hash", lambda a: a.__setitem__("prepared_at", "2026-12-13T00:00:00Z"))
    expect_same("sent_at 变更不影响 hash", lambda a: a.__setitem__("sent_at", "2026-12-13T00:00:00Z"))
    expect_same("audit_created_at 变更不影响 hash", lambda a: a.__setitem__("audit_created_at", "2026-12-13T00:00:00Z"))
    expect_same("non_semantic_reason 变更不影响 hash", lambda a: a.__setitem__("non_semantic_reason", "另一段展示文案"))
    expect_same("evidence_display 变更不影响 hash", lambda a: a.__setitem__("evidence_display", {"summary": "changed"}))
    expect_same("/steer/request_id 变更不影响 hash", lambda a: a["steer"].__setitem__("request_id", 4096))
    expect_same("-0.0 归一为 0.0", lambda a: a["steer"]["epsilon"].__setitem__(0, -0.0))
    expect_same("键顺序无关", lambda a: a.update({"agent_id": a.pop("agent_id")}))

    expect_diff("steer 内新增 created_at 字段（禁止按名递归删除）", lambda a: a["steer"].__setitem__("created_at", "2026-12-12T12:00:00Z"))
    expect_diff("agent_id 变化", lambda a: a.__setitem__("agent_id", 3))
    expect_diff("kappa 变化", lambda a: a.__setitem__("kappa", 0.75))
    expect_diff("unit layer 变化", lambda a: a["steer"]["units"][0].__setitem__("layer", 30))
    expect_diff("dir_slot 变化", lambda a: a["steer"]["units"][0].__setitem__("dir_slot", 4))
    expect_diff("alpha_abs 变化", lambda a: a["steer"]["units"][0].__setitem__("alpha_abs", 0.5))
    expect_diff("g_raw null -> 0.0", lambda a: a["steer"]["units"][0].__setitem__("g_raw", 0.0))
    expect_diff("clamp_hi null -> 1.0", lambda a: a["steer"]["units"][0].__setitem__("clamp_hi", 1.0))
    expect_diff("write_weight[0] 变化", lambda a: a["steer"]["units"][0]["write_weight"].__setitem__(0, 0.5))
    expect_diff("flags 变化", lambda a: a["steer"]["units"][0].__setitem__("flags", 2))
    expect_diff("opp_unit_index 变化", lambda a: a["steer"]["units"][0].__setitem__("opp_unit_index", 0))
    expect_diff("omega_tilde_layer[0] 变化", lambda a: a["steer"]["omega_tilde_layer"].__setitem__(0, 1.0))
    expect_diff("tau_layer[0] 变化", lambda a: a["steer"]["tau_layer"].__setitem__(0, 0.5))
    expect_diff("方向向量 hash 变化", lambda a: a["directions"][0].__setitem__("vector_table_sha256", _sha("a")))
    expect_diff("a10_probe_set_sha256 变化", lambda a: a["sources"].__setitem__("a10_probe_set_sha256", _sha("b")))
    expect_diff("数组顺序敏感（units 顺序）", lambda a: a["steer"]["units"].append(copy.deepcopy(a["steer"]["units"][0])))
    expect_diff("directions 内出现 prepared_at（排除项只在根级精确匹配）", lambda a: a["directions"][0].__setitem__("prepared_at", "2026-12-12T12:00:00Z"))

    expect_raise("units[0].g 为 null（非白名单）", lambda a: a["steer"]["units"][0].__setitem__("g", None))
    expect_raise("units[0].p_bar 为 null（非白名单）", lambda a: a["steer"]["units"][0].__setitem__("p_bar", None))
    expect_raise("steer.epsilon[0] 为 null（非白名单）", lambda a: a["steer"]["epsilon"].__setitem__(0, None))
    expect_raise("model.tag 为 null（非白名单）", lambda a: a["model"].__setitem__("tag", None))
    expect_raise("缺失必填字段 units[0].p_bar", lambda a: a["steer"]["units"][0].pop("p_bar"))
    expect_raise("缺失必填字段 units[0].g_raw（不得补默认值）", lambda a: a["steer"]["units"][0].pop("g_raw"))
    expect_raise("缺失必填字段 sources", lambda a: a.pop("sources"))
    expect_raise("Infinity", lambda a: a["steer"]["epsilon"].__setitem__(0, float("inf")))

    try:
        bad = copy.deepcopy(base)
        bad["steer"]["epsilon"][0] = float("nan")
        execution_hash(bad)
    except ValueError:
        _log("INFO", "PASS reject NaN")
    else:
        _log("ERROR", "FAIL reject NaN")
        failures += 1
    return failures


def main(argv: list[str]) -> int:
    started = time.perf_counter()
    parser = argparse.ArgumentParser(
        description="golden vectors 复算/自检（默认只读：不带 --write 绝不落盘）",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只读复算并与 .sha256 比对（默认行为）")
    mode.add_argument("--write", action="store_true", help="显式重写 4 个 golden 文件（唯一落盘入口）")
    parser.add_argument("--selftest", action="store_true", help="排除语义与敏感性自检（只读）")
    args = parser.parse_args(argv)

    failures = 0
    if args.write:
        write_fixtures()
    failures += check_fixtures()
    if args.selftest:
        failures += selftest()
    elapsed = (time.perf_counter() - started) * 1000
    mode_label = "write" if args.write else "check"
    _log("INFO" if failures == 0 else "ERROR", f"mode={mode_label} failures={failures} elapsed={elapsed:.1f}ms")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
