r"""contracts 目录内容快照：把"冻结的是哪些字节"变成可复核的指纹（F-03）。

问题：`verify_report.json` 只记录"跑过哪些步骤、是否 PASS"，不记录"跑的是哪一版契约字节"。
因此报告 overall=PASS 与"当前 contracts/ 内容"之间没有可验证的绑定——任何人在报告生成后
改动契约文件，报告仍然显示 PASS。本脚本提供这个绑定的一端：目录内容的 sha256 快照。

用法（任意 cwd 均可）：

    python .trae\specs\implement-motivation-affect-engine\contracts\snapshot.py            # 默认 --check
    python .trae\specs\implement-motivation-affect-engine\contracts\snapshot.py --check
    python .trae\specs\implement-motivation-affect-engine\contracts\snapshot.py --write    # 生成/刷新 SNAPSHOT.json

    --check（默认）：只读。把磁盘当前内容与 SNAPSHOT.json 逐文件比对，并核对内容总指纹；
                    不写任何文件。少了/多了/改了任一文件即失败（退出码 1）。
    --write       ：显式写 SNAPSHOT.json（唯一会落盘的入口）。不写契约本体，只写快照文件。

指纹口径（可被第三方独立复算）：

    content_fingerprint = SHA256( 逐行拼接 "<相对路径>\t<文件内容 sha256>\n"，按路径 code point 升序 )

    注意：`mtime_utc` 只作为"生成时刻的证据"记录在快照里，**不参与** content_fingerprint，
    也不参与 --check 比对——否则任何 checkout / 复制都会制造假漂移。

扫描范围：contracts/ 递归下所有 .md / .py / .json / .pyi / .sql / .sha256 文件；
排除 `__pycache__/`、`.pytest_cache/`、`verify_report.json`、`SNAPSHOT.json` 自身
（前两者是工具产物，后两者不属于待冻结的契约字节）。

退出码：0 = 一致；1 = 漂移/缺少绑定；2 = 用法或环境错误。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent  # contracts/
SNAPSHOT_PATH = ROOT / "SNAPSHOT.json"
VERIFY_REPORT_PATH = ROOT / "verify_report.json"

FORMAT = "contracts-snapshot/v1"
ALGORITHM = "sha256 over lines '<rel_path>\\t<file_sha256>\\n' sorted by rel_path codepoint asc (mtime excluded)"

EXTENSIONS: tuple[str, ...] = (".md", ".py", ".json", ".pyi", ".sql", ".sha256")
EXCLUDED_DIR_NAMES: frozenset[str] = frozenset({"__pycache__", ".pytest_cache"})
EXCLUDED_FILE_NAMES: frozenset[str] = frozenset({"verify_report.json", "SNAPSHOT.json"})


def _log(tag: str, message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{tag}] {message}")


def _iter_files() -> list[Path]:
    """按相对路径 code point 升序返回待纳入快照的文件。"""
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in EXCLUDED_DIR_NAMES for part in rel.parts[:-1]):
            continue
        if rel.name in EXCLUDED_FILE_NAMES:
            continue
        if path.suffix.lower() not in EXTENSIONS:
            continue
        files.append(path)
    return sorted(files, key=lambda item: item.relative_to(ROOT).as_posix())


def _entry(path: Path) -> dict:
    stat = path.stat()
    return {
        "path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "size_bytes": stat.st_size,
        "mtime_utc": datetime.fromtimestamp(stat.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def scan() -> list[dict]:
    return [_entry(path) for path in _iter_files()]


def content_fingerprint(entries: list[dict]) -> str:
    lines = "".join(f"{entry['path']}\t{entry['sha256']}\n" for entry in entries)
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


def _verify_report_summary() -> dict | None:
    """读取 run_all_contracts.py 的报告摘要（只读，运行报告本身不进入快照指纹）。"""
    if not VERIFY_REPORT_PATH.exists():
        return None
    raw = VERIFY_REPORT_PATH.read_bytes()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {}
    return {
        "path": VERIFY_REPORT_PATH.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "overall": payload.get("overall"),
        "generated_at": payload.get("generated_at"),
    }


def write_snapshot() -> int:
    entries = scan()
    payload = {
        "format": FORMAT,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "contracts_root": str(ROOT),
        "algorithm": ALGORITHM,
        "extensions": list(EXTENSIONS),
        "excluded_dir_names": sorted(EXCLUDED_DIR_NAMES),
        "excluded_file_names": sorted(EXCLUDED_FILE_NAMES),
        "file_count": len(entries),
        "content_fingerprint": content_fingerprint(entries),
        "verify_report": _verify_report_summary(),
        "entries": entries,
    }
    SNAPSHOT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _log("INFO", f"wrote {SNAPSHOT_PATH.name} files={len(entries)} fingerprint={payload['content_fingerprint']}")
    report = payload["verify_report"]
    if report is None:
        _log("INFO", "未找到 verify_report.json：先跑 run_all_contracts.py 再 --write 才能完成冻结证据绑定")
    else:
        _log("INFO", f"绑定 run_all 报告 overall={report['overall']} generated_at={report['generated_at']}")
    return 0


def _check_verify_report_binding(recorded: dict | None) -> int:
    current = _verify_report_summary()
    if recorded is None and current is None:
        _log("INFO", "verify_report.json 不存在：快照未绑定 run_all 报告（冻结证据不完整）")
        return 0
    if recorded is None:
        _log("ERROR", "SNAPSHOT 未记录 run_all 报告，但磁盘存在 verify_report.json：请重新 --write 建立绑定")
        return 1
    if current is None:
        _log("ERROR", "SNAPSHOT 已记录 run_all 报告，但磁盘 verify_report.json 已消失")
        return 1

    failures = 0
    if current["overall"] != recorded.get("overall"):
        _log("ERROR", f"verify_report overall 变化: 快照 {recorded.get('overall')} -> 现在 {current['overall']}")
        failures += 1
    elif current["overall"] != "PASS":
        _log("ERROR", f"verify_report overall={current['overall']}：冻结证据要求 PASS")
        failures += 1
    else:
        _log("INFO", f"PASS verify_report overall=PASS 与快照记录一致（report sha256={current['sha256'][:16]}…）")

    if current["sha256"] != recorded.get("sha256"):
        _log("INFO", "verify_report.json 已重新生成（内容 sha 变化）；契约字节未变即为同一快照上的有效复跑")
    return failures


def check_snapshot() -> int:
    if not SNAPSHOT_PATH.exists():
        _log("ERROR", f"缺少 {SNAPSHOT_PATH.name}：先运行 snapshot.py --write 生成基线")
        return 1
    try:
        recorded = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        _log("ERROR", f"{SNAPSHOT_PATH.name} 不是合法 JSON: {exc}")
        return 1

    failures = 0
    if recorded.get("format") != FORMAT:
        _log("ERROR", f"快照格式不符: {recorded.get('format')!r} != {FORMAT!r}")
        failures += 1

    entries = scan()
    old = {entry["path"]: entry["sha256"] for entry in recorded.get("entries", [])}
    new = {entry["path"]: entry["sha256"] for entry in entries}

    for path in sorted(old.keys() - new.keys()):
        _log("ERROR", f"快照中存在但磁盘已删除: {path}")
        failures += 1
    for path in sorted(new.keys() - old.keys()):
        _log("ERROR", f"磁盘新增但快照未覆盖: {path}")
        failures += 1
    for path in sorted(old.keys() & new.keys()):
        if old[path] != new[path]:
            _log("ERROR", f"内容变化: {path} 快照={old[path]} 现在={new[path]}")
            failures += 1

    actual_fingerprint = content_fingerprint(entries)
    if recorded.get("content_fingerprint") == actual_fingerprint:
        _log("INFO", f"PASS fingerprint {actual_fingerprint} files={len(entries)}")
    else:
        _log("ERROR", f"FAIL fingerprint 快照={recorded.get('content_fingerprint')} 现在={actual_fingerprint}")
        failures += 1

    if recorded.get("file_count") != len(entries):
        _log("ERROR", f"FAIL file_count 快照={recorded.get('file_count')} 现在={len(entries)}")
        failures += 1

    failures += _check_verify_report_binding(recorded.get("verify_report"))
    return failures


def main(argv: list[str]) -> int:
    started = time.perf_counter()
    parser = argparse.ArgumentParser(description="contracts 内容快照：--write 生成基线，--check（默认）只读复核")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="显式写入 SNAPSHOT.json（唯一落盘入口）")
    mode.add_argument("--check", action="store_true", help="只读比对磁盘内容与 SNAPSHOT.json（默认行为）")
    args = parser.parse_args(argv)

    failures = write_snapshot() if args.write else check_snapshot()
    elapsed = (time.perf_counter() - started) * 1000
    tag = "INFO" if failures == 0 else "ERROR"
    _log(tag, f"mode={'write' if args.write else 'check'} failures={failures} elapsed={elapsed:.1f}ms")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
