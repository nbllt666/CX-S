r"""contracts 全量契约验证单一入口（T2a/T2b 冻结与 T16 共用）。

依次运行 8 个验证步骤，逐步捕获 returncode、耗时与关键计数行；任一步非 0 即整体失败
（不跳过、不忽略，失败步会继续跑完其余步骤以便一次看清全部问题）。

用法（任意 cwd 均可）：

    python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py
    python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py --only gen_golden_check
    python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py --json-out D:\tmp\report.json

产出：
    默认写 <本目录>/verify_report.json（机器可读汇总）+ 控制台汇总表
    退出码 0 = overall PASS；1 = 有失败步；2 = 用法/环境错误

禁止联网：子进程的 http(s)/all_proxy 被指向不可达回环地址 127.0.0.1:9，任何真实外联都会
快速失败；同时扫描输出中的联网特征（RefResolutionError / Connection refused / ProxyError 等），
一旦命中即把该步判为失败并提示——即使其 returncode 为 0。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent  # contracts/
DEFAULT_JSON_OUT = HERE / "verify_report.json"
STEP_TIMEOUT_S = 600
DEAD_PROXY = "http://127.0.0.1:9"

# 步骤定义：name 为 --only 使用的稳定标识；rel 相对本目录解析，保证任意 cwd 可运行。
STEPS: tuple[dict, ...] = (
    {
        "name": "pytest_contract_drafts",
        "title": "契约草稿 pytest",
        "runner": "pytest",
        "rel": "fixtures/test_contract_drafts.py",
        "args": (),
        "desc": "core schema / pyi / 错误码 / canonicalization 的正反样例（含 offline $ref 断言）",
    },
    {
        "name": "pytest_golden",
        "title": "golden 向量 pytest",
        "runner": "pytest",
        "rel": "fixtures/golden/test_gen_golden.py",
        "args": (),
        "desc": "gen_golden 生成器的 canonical 字节与 sha256 稳定性",
    },
    {
        "name": "pytest_bench",
        "title": "bench 契约 pytest",
        "runner": "pytest",
        "rel": "bench/test_bench_contract.py",
        "args": (),
        "desc": "bench 输入/策略契约、CLI 子进程路径、标准库与禁联网静态检查",
    },
    {
        "name": "check_root_dispatch",
        "title": "根 oneOf 分流",
        "runner": "script",
        "rel": "fixtures/check_root_dispatch.py",
        "args": (),
        "desc": "根 oneOf 每个样例唯一命中且无 not() 补丁（定义级互斥）",
    },
    {
        "name": "validate_scenarios",
        "title": "mock 场景夹具",
        "runner": "script",
        "rel": "mock/scenarios/validate_scenarios.py",
        "args": (),
        "desc": "mock/scenarios 全量夹具解析 + 内嵌对象过 main schema，含反向对照",
    },
    {
        "name": "validate_ext_scenarios",
        "title": "ext 场景夹具",
        "runner": "script",
        "rel": "mock/scenarios/ext/validate_ext_scenarios.py",
        "args": (),
        "desc": "ext 夹具按 index.json ext_scenarios 校验，跨文档 $ref 只走本地 store",
    },
    {
        "name": "validate_runtime_fixtures",
        "title": "runtime 夹具",
        "runner": "script",
        "rel": "runtime/runtime_fixtures/validate_runtime_fixtures.py",
        "args": (),
        "desc": "visual_handle / engine_timing 样例 + 跨字段不变量（派生关系、单调时钟）",
    },
    {
        "name": "gen_golden_check",
        "title": "golden hash 校验",
        "runner": "script",
        "rel": "fixtures/golden/gen_golden.py",
        "args": ("--check",),
        "desc": "现有 golden 文件与其 .sha256 是否仍然自洽（--check，不写文件）",
    },
)

# 联网特征：命中即视为该步尝试联网 → 判失败（即使 returncode 为 0）。
NETWORK_SIGNATURES: tuple[str, ...] = (
    "_RefResolutionError",
    "RefResolutionError",
    "urlopen error",
    "ConnectionRefusedError",
    "NewConnectionError",
    "Failed to establish a new connection",
    "Max retries exceeded",
    "getaddrinfo failed",
    "Name or service not known",
    "Temporary failure in name resolution",
    "Network is unreachable",
    "Connection refused",
    "ProxyError",
)


def _log(tag: str, message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{tag}] {message}")


def _child_env() -> dict[str, str]:
    """子进程环境：UTF-8 输出 + 代理指向死端口，任何外联快速失败而非静默出网。"""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    for key in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[key] = DEAD_PROXY
    env["NO_PROXY"] = env["no_proxy"] = ""
    return env


def _build_cmd(step: dict) -> list[str]:
    target = HERE / step["rel"]
    if step["runner"] == "pytest":
        return [sys.executable, "-m", "pytest", "-q", str(target), *step["args"]]
    return [sys.executable, str(target), *step["args"]]


def _last_int(pattern: str, text: str) -> int | None:
    matches = re.findall(pattern, text)
    return int(matches[-1]) if matches else None


def _summarize_pytest(text: str) -> str:
    fields = {
        "passed": _last_int(r"(\d+) passed", text),
        "failed": _last_int(r"(\d+) failed", text),
        "errors": _last_int(r"(\d+) error", text),
        "skipped": _last_int(r"(\d+) skipped", text),
    }
    if all(value is None for value in fields.values()):
        return "无 pytest 计数行（可能收集失败或全部用例未执行）"
    return " ".join(f"{key}={0 if value is None else value}" for key, value in fields.items())


def _summarize_script(text: str) -> str:
    parts: list[str] = []
    failures = _last_int(r"failures=(\d+)", text)
    if failures is not None:
        parts.append(f"failures={failures}")
    passes = len(re.findall(r"\[INFO\] PASS", text))
    errors = len(re.findall(r"\[ERROR\]", text))
    parts.append(f"PASS行={passes}")
    if errors:
        parts.append(f"ERROR行={errors}")
    for key in ("files", "indexed", "matched", "branches"):
        value = _last_int(rf"{key}=(\d+)", text)
        if value is not None:
            parts.append(f"{key}={value}")
    if not text.strip():
        return "无输出"
    return " ".join(parts)


def _network_hits(text: str) -> list[str]:
    return [signature for signature in NETWORK_SIGNATURES if signature in text]


def _run_step(step: dict, env: dict[str, str]) -> dict:
    cmd = _build_cmd(step)
    started = time.perf_counter()
    timed_out = False
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(HERE),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=STEP_TIMEOUT_S,
        )
        rc = proc.returncode
        output = (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        rc = -9
        partial = exc.stdout or ""
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", "replace")
        output = partial + f"\n[run_all_contracts] 超时 {STEP_TIMEOUT_S}s，已中止该步"
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

    hits = _network_hits(output)
    summary = (
        _summarize_pytest(output) if step["runner"] == "pytest" else _summarize_script(output)
    )

    reasons: list[str] = []
    if timed_out:
        reasons.append(f"超时 {STEP_TIMEOUT_S}s")
    elif rc != 0:
        reasons.append(f"returncode={rc}")
    if hits:
        reasons.append(f"疑似联网尝试（命中特征: {', '.join(hits)}）")

    status = "PASS" if not reasons else "FAIL"
    tag = "INFO" if status == "PASS" else "ERROR"
    _log(tag, f"{status} {step['name']} rc={rc} elapsed={elapsed_ms}ms  {summary}")
    for reason in reasons:
        _log("ERROR", f"  └─ {step['name']}: {reason}")

    return {
        "name": step["name"],
        "title": step["title"],
        "cmd": " ".join(cmd),
        "rc": rc,
        "elapsed_ms": elapsed_ms,
        "summary": summary,
        "status": status,
        "network_hits": hits,
        "reasons": reasons,
    }


def _print_table(results: list[dict]) -> None:
    header = ("#", "状态", "步骤", "rc", "耗时ms", "计数摘要")
    rows = [
        (str(index), item["status"], item["name"], str(item["rc"]), f"{item['elapsed_ms']:.1f}", item["summary"])
        for index, item in enumerate(results, start=1)
    ]
    widths = [len(column) for column in header]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))

    def line(row: tuple[str, ...]) -> str:
        return "  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row))

    print()
    print(line(header))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print(line(row))
    print()


def _write_report(report: dict, json_out: Path) -> None:
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _log("INFO", f"机器可读汇总已写入 {json_out}")


def _select_steps(only: list[str]) -> list[dict]:
    if not only:
        return list(STEPS)
    valid = {step["name"] for step in STEPS}
    unknown = [name for name in only if name not in valid]
    if unknown:
        _log("ERROR", f"--only 含未知步骤: {', '.join(unknown)}")
        _log("INFO", f"可选步骤: {', '.join(step['name'] for step in STEPS)}")
        raise SystemExit(2)
    return [step for step in STEPS if step["name"] in only]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="contracts 全量契约验证单一入口（任一步非 0 即整体失败）",
    )
    parser.add_argument(
        "--json-out",
        default=str(DEFAULT_JSON_OUT),
        help=f"机器可读汇总输出路径（默认 {DEFAULT_JSON_OUT.name}）",
    )
    parser.add_argument(
        "--only",
        action="append",
        default=[],
        help="只运行指定步骤，可重复或用逗号分隔；不传则跑全量",
    )
    args = parser.parse_args(argv)

    only: list[str] = []
    for chunk in args.only:
        only.extend(name.strip() for name in chunk.split(",") if name.strip())

    steps = _select_steps(only)
    json_out = Path(args.json_out)
    if not json_out.is_absolute():
        json_out = (HERE / json_out).resolve()

    started = time.perf_counter()
    _log("INFO", f"contracts 验证开始：{len(steps)}/{len(STEPS)} 步，cwd={HERE}")
    _log("INFO", f"python={sys.version.split()[0]} 联网策略=代理置死({DEAD_PROXY})+输出特征扫描")

    env = _child_env()
    results = [_run_step(step, env) for step in steps]

    total_elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    failures = [
        {
            "name": item["name"],
            "rc": item["rc"],
            "summary": item["summary"],
            "reasons": item["reasons"],
        }
        for item in results
        if item["status"] != "PASS"
    ]
    overall = "PASS" if not failures else "FAIL"

    _print_table(results)
    if failures:
        for failure in failures:
            _log("ERROR", f"失败步 {failure['name']}: {'; '.join(failure['reasons'])}  ({failure['summary']})")
    _log(
        "INFO" if overall == "PASS" else "ERROR",
        f"overall={overall} steps={len(results)} failed={len(failures)} elapsed={total_elapsed_ms}ms",
    )

    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "contracts_root": str(HERE),
        "network_policy": f"proxy={DEAD_PROXY} + signature-scan({len(NETWORK_SIGNATURES)} patterns)",
        "total_elapsed_ms": total_elapsed_ms,
        "steps": results,
        "overall": overall,
        "failures": failures,
    }
    _write_report(report, json_out)

    return 0 if overall == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
