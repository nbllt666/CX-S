r"""验证 motivation_v2.schema.json 根 oneOf 的分流互斥（裸 bindingContext / 完整 issuedBinding / precheckResult / precheckResponse 信封等）。

用法（在仓库根 c:\CX-S 执行）：

    python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\check_root_dispatch.py

判据（两段，任一不符即 failures+1）：
1. 根分支段：每个样例必须「只命中一个」oneOf 分支，且根校验 0 error。
   样例数必须等于根 oneOf 分支数（当前 9：event / episode / jevQuestion / jevResult / bindingContext /
   issuedBinding / precheckResult / precheckResponse / deletionReceipt），即每个分支都有样例覆盖。
2. 定义级段：裸 context / 完整 binding / precheck / precheckResponse / episode 在新定义（bindingCore /
   bindingContext / issuedBinding / precheckResult / precheckResponse / episode）下各自只命中自己的定义——
   互斥来自定义本身，根 oneOf 不得再出现 not() 补丁。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from test_contract_drafts import (  # noqa: E402
    ROOT_BRANCHES,
    SCHEMA,
    _bare_binding_context,
    _definition_hits,
    _episode,
    _event,
    _issued_binding,
    _jev_question,
    _precheck_response,
    _precheck_result,
    _root_branch_hits,
    _validate_definition,
    get_scenario,
)

# 定义级互斥样例：(标签, 实例, 期望命中的定义序列)
DEFINITION_SAMPLES = (
    ("裸 context", _bare_binding_context(), ["bindingCore", "bindingContext"]),
    ("完整 binding", _issued_binding(), ["issuedBinding"]),
    ("precheck", _precheck_result(), ["precheckResult"]),
    ("precheckResponse", _precheck_response(), ["precheckResponse"]),
    ("episode", _episode(), ["episode"]),
)


def _log(tag: str, message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{tag}] {message}")


def _has_not_patch(node: object) -> bool:
    if isinstance(node, dict):
        return "not" in node or any(_has_not_patch(value) for value in node.values())
    if isinstance(node, list):
        return any(_has_not_patch(value) for value in node)
    return False


def main() -> int:
    started = time.perf_counter()
    failures = 0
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
    _log("INFO", f"root oneOf branches={len(ROOT_BRANCHES)} samples={len(samples)}")
    if [label for label, _ in samples] != list(ROOT_BRANCHES):
        _log(
            "ERROR",
            f"FAIL 样例覆盖不完整：样例 {[label for label, _ in samples]} != 根分支 {list(ROOT_BRANCHES)}",
        )
        failures += 1
    else:
        _log("INFO", f"PASS 根 {len(ROOT_BRANCHES)} 个分支全部有样例覆盖（顺序与根 oneOf 一致）")
    for expected, instance in samples:
        hits = _root_branch_hits(instance)
        if hits != [expected]:
            _log("ERROR", f"FAIL {expected}: 期望唯一命中，实际命中 {hits}")
            failures += 1
            continue
        try:
            _validate_definition(instance, "root")
        except Exception as exc:  # noqa: BLE001 - 报告任意校验异常
            _log("ERROR", f"FAIL {expected}: 根校验报错 {exc.__class__.__name__}")
            failures += 1
            continue
        _log("INFO", f"PASS {expected}: 唯一命中 {expected}，根校验 0 error")

    if _has_not_patch(SCHEMA["oneOf"]):
        _log("ERROR", "FAIL 根 oneOf 仍含 not() 补丁，互斥未落在定义级")
        failures += 1
    else:
        _log("INFO", "PASS 根 oneOf 无 not() 补丁（互斥来自 required 集 + additionalProperties=false）")

    for label, instance, expected in DEFINITION_SAMPLES:
        hits = _definition_hits(instance)
        if hits != expected:
            _log("ERROR", f"FAIL 定义级 {label}: 期望命中 {expected}，实际命中 {hits}")
            failures += 1
            continue
        _log("INFO", f"PASS 定义级 {label}: 唯一命中 {expected}")

    _log(
        "INFO" if failures == 0 else "ERROR",
        f"failures={failures} elapsed={(time.perf_counter() - started) * 1000:.1f}ms",
    )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
