#!/usr/bin/env python3
"""NFR-2 本地策略基准脚本骨架（纯标准库，无第三方依赖，无网络）。

口径（spec NFR-2 / AC-16）：
    CX-O 本地确定性评价/仲裁，纯内存 reducer+仲裁；不含网络、JEV、视觉、
    CX-S 编译与持久化。固定负载 1 agent/1 session/1 episode、8 needs、
    16 待评价事件、4 候选；预热 100 次后测 1000 次，完整重复 3 轮，
    每轮 P95（nearest_rank）≤ 20ms。

为什么默认是 STUB：
    当前仓库尚无真实 reducer+仲裁实现（T5/T8 未落地）。此时若测出一个好看的
    数字并声称达标，就是伪造实现结果。因此未指定 --impl 时本脚本只测量一个
    显式标注的空操作，并把 status 固定为 stub_not_benchmark；stub 数值不得
    作为 NFR-2 证据，conformance.pass 恒为 null。

接入真实实现（T5/T8 完成后）：
    python bench_policy.py --impl <module>:<function>
    被测函数签名：func(case: dict) -> Any
      case 为 bench_inputs.json 解析后的完整字典（只读；实现不得就地修改，
      否则脚本判定 input_integrity=mutated 并置 status=impl_error）。
      返回值不参与判定，仅用于阻止空调用被优化掉。

退出码：0=stub 正常产出或 measured 达标；1=measured 但未达标；2=实现加载/调用失败。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import importlib
import json
import math
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

BENCH_DIR = Path(__file__).resolve().parent
DEFAULT_INPUTS = BENCH_DIR / "bench_inputs.json"

STATUS_STUB = "stub_not_benchmark"
STATUS_MEASURED = "measured"
STATUS_ERROR = "impl_error"

STUB_LABEL = "STUB::noop（空操作，非 reducer/仲裁实现）"
STUB_NOTE = (
    "未提供 --impl：已测量的对象是一个显式空操作，仅用于证明计时与统计链路可运行；"
    "该数值不是 NFR-2 证据，不得计为 P95 达标。"
)

_STARTED = time.perf_counter()


def _log(level: str, message: str) -> None:
    """机器可读 JSON 走 stdout，日志走 stderr。"""
    stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    elapsed = (time.perf_counter() - _STARTED) * 1000.0
    print(f"[{stamp}] [{level}] {message} ({elapsed:.1f}ms)", file=sys.stderr)


def nearest_rank(samples: Sequence[float], pct: float) -> float:
    """nearest_rank 分位数：升序后取第 ceil(pct/100*n) 个样本（1 基），pct=0 取最小。

    Args:
        samples: 非空样本序列（单位任意，调用方保证同单位）。
        pct: 百分位，取值 [0, 100]。

    Returns:
        该百分位对应的原始样本值（不做插值）。
    """
    if not samples:
        raise ValueError("samples must not be empty")
    if not 0.0 <= pct <= 100.0:
        raise ValueError(f"pct out of range: {pct}")
    ordered = sorted(samples)
    if pct <= 0.0:
        return ordered[0]
    if pct >= 100.0:
        return ordered[-1]
    rank = math.ceil(pct / 100.0 * len(ordered))
    index = min(max(rank - 1, 0), len(ordered) - 1)
    return ordered[index]


def summarize(samples: Sequence[float]) -> Dict[str, Any]:
    """对一轮样本给出分布摘要（nearest_rank，无插值）。"""
    return {
        "count": len(samples),
        "p50_ms": nearest_rank(samples, 50),
        "p90_ms": nearest_rank(samples, 90),
        "p95_ms": nearest_rank(samples, 95),
        "p99_ms": nearest_rank(samples, 99),
        "min_ms": min(samples),
        "max_ms": max(samples),
        "mean_ms": sum(samples) / len(samples),
    }


def machine_info() -> Dict[str, Any]:
    """记录机器信息，用于判断基准数字是否可横向比较。"""
    total_ram: Optional[int] = None
    try:  # POSIX 可用；Windows 上 sysconf 不存在，保持 null 而不是猜一个值
        total_ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, ValueError, OSError):
        total_ram = None
    return {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "total_ram_bytes": total_ram,
    }


def python_info() -> Dict[str, Any]:
    """记录解释器信息；python 版本变化会让同机器的数字不可直接对比。"""
    return {
        "version": platform.python_version(),
        "implementation": platform.python_implementation(),
        "executable": sys.executable,
        "compiler": platform.python_compiler(),
    }


def load_inputs(path: Path) -> Dict[str, Any]:
    """读取固定负载包，不做任何补全或随机化。"""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def stub_noop(case: Dict[str, Any]) -> None:
    """STUB：显式空操作。不读状态、不做评价、不做仲裁。

    Args:
        case: 固定负载（本实现刻意不读取其内容）。
    """
    return None


def resolve_impl(spec: str) -> Callable[[Dict[str, Any]], Any]:
    """按 `module:function` 解析被测实现；不允许空实现或非可调用对象。"""
    if ":" not in spec:
        raise ValueError(f"--impl 需为 module:function，实际收到 {spec!r}")
    module_name, func_name = spec.split(":", 1)
    if not module_name or not func_name:
        raise ValueError(f"--impl 需为 module:function，实际收到 {spec!r}")
    cwd = str(Path.cwd())
    if cwd not in sys.path:
        sys.path.insert(0, cwd)
    module = importlib.import_module(module_name)
    func = getattr(module, func_name, None)
    if not callable(func):
        raise TypeError(f"{spec} 不是可调用对象")
    return func


def run_round(
    func: Callable[[Dict[str, Any]], Any],
    case: Dict[str, Any],
    warmup: int,
    iterations: int,
) -> tuple[List[float], Any]:
    """执行一轮：先预热再逐次计时，返回每次调用的毫秒样本与最后的返回值。"""
    for _ in range(warmup):
        func(case)
    samples: List[float] = []
    sink: Any = None
    counter = time.perf_counter_ns
    for _ in range(iterations):
        begin = counter()
        sink = func(case)
        samples.append((counter() - begin) / 1_000_000.0)
    return samples, sink


def build_report(
    *,
    status: str,
    inputs_path: Path,
    case: Optional[Dict[str, Any]],
    impl_spec: Optional[str],
    protocol: Dict[str, Any],
    frozen: Optional[Dict[str, Any]],
    rounds: List[Dict[str, Any]],
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """组装输出文档；stub 与 measured 共用同一形状，靠 status 区分效力。"""
    p95_max = protocol["p95_max_ms"]
    if status == STATUS_MEASURED:
        per_round = [item["p95_ms"] for item in rounds]
        conformance: Dict[str, Any] = {
            "measured": True,
            "criterion": "3 轮每轮 P95(nearest_rank) ≤ p95_max_ms",
            "p95_max_ms": p95_max,
            "per_round_p95_ms": per_round,
            "pass": all(value <= p95_max for value in per_round) and len(per_round) == protocol["rounds"],
        }
    else:
        conformance = {
            "measured": False,
            "criterion": "3 轮每轮 P95(nearest_rank) ≤ p95_max_ms",
            "p95_max_ms": p95_max,
            "per_round_p95_ms": None,
            "pass": None,
            "note": STUB_NOTE,
        }
    report: Dict[str, Any] = {
        "status": status,
        "bench_version": (case or {}).get("bench_version"),
        "generated_at": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inputs_path": str(inputs_path),
        "impl": impl_spec,
        "protocol": protocol,
        "protocol_matches_frozen": protocol == frozen,
        "machine": machine_info(),
        "python": python_info(),
        "rounds": rounds,
        "conformance": conformance,
    }
    if status != STATUS_MEASURED:
        report["impl_note"] = STUB_NOTE if status == STATUS_STUB else None
    if extra:
        report.update(extra)
    return report


def _protocol_from(case: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    """以冻结负载为基线，允许命令行覆盖（覆盖会被标记为偏离冻结协议）。"""
    benchmark = case["benchmark"]
    return {
        "agents": benchmark["agents"],
        "sessions": benchmark["sessions"],
        "episodes": benchmark["episodes"],
        "needs": benchmark["needs"],
        "events": benchmark["events"],
        "candidates": benchmark["candidates"],
        "warmup": benchmark["warmup"] if args.warmup is None else args.warmup,
        "iterations": benchmark["iterations"] if args.iterations is None else args.iterations,
        "rounds": benchmark["rounds"] if args.rounds is None else args.rounds,
        "p95_max_ms": benchmark["p95_max_ms"] if args.p95_max_ms is None else args.p95_max_ms,
        "method": benchmark["method"],
        "timer": "time.perf_counter_ns",
    }


def _frozen_protocol(case: Dict[str, Any]) -> Dict[str, Any]:
    benchmark = case["benchmark"]
    return {
        "agents": benchmark["agents"],
        "sessions": benchmark["sessions"],
        "episodes": benchmark["episodes"],
        "needs": benchmark["needs"],
        "events": benchmark["events"],
        "candidates": benchmark["candidates"],
        "warmup": benchmark["warmup"],
        "iterations": benchmark["iterations"],
        "rounds": benchmark["rounds"],
        "p95_max_ms": benchmark["p95_max_ms"],
        "method": benchmark["method"],
        "timer": "time.perf_counter_ns",
    }


def _parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="NFR-2 本地策略基准（纯标准库）")
    parser.add_argument("--inputs", default=str(DEFAULT_INPUTS), help="固定负载包路径")
    parser.add_argument("--impl", default=None, help="被测实现 module:function；缺省则只测 STUB 空操作")
    parser.add_argument("--warmup", type=int, default=None, help="覆盖预热次数（仅调试用）")
    parser.add_argument("--iterations", type=int, default=None, help="覆盖每轮计时次数（仅调试用）")
    parser.add_argument("--rounds", type=int, default=None, help="覆盖轮数（仅调试用）")
    parser.add_argument("--p95-max-ms", type=float, default=None, help="覆盖 P95 阈值（仅调试用）")
    parser.add_argument("--json-out", default=None, help="另存一份 JSON 报告")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """入口：stub 模式或 measured 模式，结果以 JSON 打印到 stdout。"""
    args = _parse_args(argv)
    inputs_path = Path(args.inputs).resolve()
    try:
        case = load_inputs(inputs_path)
    except (OSError, json.JSONDecodeError) as exc:
        _log("ERROR", f"读取负载包失败: {exc}")
        return 2

    protocol = _protocol_from(case, args)
    frozen = _frozen_protocol(case)
    if args.warmup is not None or args.iterations is not None or args.rounds is not None or args.p95_max_ms is not None:
        _log("WARN", "已覆盖冻结协议参数，本次结果仅用于调试，不能作为 NFR-2 证据")

    if args.impl is None:
        func: Callable[[Dict[str, Any]], Any] = stub_noop
        impl_spec: Optional[str] = None
        status = STATUS_STUB
        _log("WARN", "未指定 --impl：进入 STUB 模式，输出 status=stub_not_benchmark")
    else:
        try:
            func = resolve_impl(args.impl)
        except Exception as exc:  # noqa: BLE001 - 加载失败必须显式报告而非静默降级
            _log("ERROR", f"实现加载失败 {args.impl}: {exc}")
            report = build_report(
                status=STATUS_ERROR,
                inputs_path=inputs_path,
                case=case,
                impl_spec=args.impl,
                protocol=protocol,
                frozen=frozen,
                rounds=[],
                extra={"error": {"stage": "resolve_impl", "type": type(exc).__name__, "message": str(exc)}},
            )
            _emit(report, args)
            return 2
        impl_spec = args.impl
        status = STATUS_MEASURED
        _log("INFO", f"被测实现 {args.impl}")

    snapshot = json.dumps(case, sort_keys=True, ensure_ascii=False)
    rounds: List[Dict[str, Any]] = []
    error: Optional[Dict[str, Any]] = None
    for round_index in range(protocol["rounds"]):
        try:
            samples, _sink = run_round(func, case, protocol["warmup"], protocol["iterations"])
        except Exception as exc:  # noqa: BLE001 - 被测实现异常必须记录下来
            error = {"stage": "run_round", "round": round_index + 1, "type": type(exc).__name__, "message": str(exc)}
            _log("ERROR", f"第 {round_index + 1} 轮调用失败: {exc}")
            break
        summary = summarize(samples)
        rounds.append(
            {
                "round": round_index + 1,
                "warmup": protocol["warmup"],
                "iterations": protocol["iterations"],
                **summary,
                "samples_ms": samples,
            }
        )
        _log("INFO", f"第 {round_index + 1} 轮 P50={summary['p50_ms']:.4f}ms P95={summary['p95_ms']:.4f}ms")

    integrity = "unchanged" if json.dumps(case, sort_keys=True, ensure_ascii=False) == snapshot else "mutated"
    if integrity == "mutated" and error is None:
        error = {"stage": "input_integrity", "type": "MutationDetected", "message": "被测实现修改了固定负载"}
        _log("ERROR", "被测实现就地修改了固定负载，拒绝给出基准结论")

    extra: Dict[str, Any] = {"input_integrity": integrity}
    if error is not None:
        status = STATUS_ERROR
        extra["error"] = error
    report = build_report(
        status=status,
        inputs_path=inputs_path,
        case=case,
        impl_spec=impl_spec,
        protocol=protocol,
        frozen=frozen,
        rounds=rounds,
        extra=extra,
    )
    _emit(report, args)
    if status == STATUS_ERROR:
        return 2
    if status == STATUS_MEASURED and not report["conformance"]["pass"]:
        _log("ERROR", "P95 未达标：不能只报平均值，需优化后重测")
        return 1
    return 0


def _emit(report: Dict[str, Any], args: argparse.Namespace) -> None:
    """stdout 输出单个 JSON 文档；可选写盘。"""
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False)
    print(payload)
    if args.json_out:
        target = Path(args.json_out).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload + "\n", encoding="utf-8")
        _log("INFO", f"报告已写入 {target}")


if __name__ == "__main__":
    raise SystemExit(main())
