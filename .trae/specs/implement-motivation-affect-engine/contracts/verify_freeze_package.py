r"""FREEZE_PACKAGE §1 冻结文件 sha256 三向比对（FREEZE_PACKAGE ↔ 磁盘 ↔ SNAPSHOT.json）。

问题：`FREEZE_PACKAGE.md` §1 的 68 条 sha256 是**手抄**进表格的，而 `SNAPSHOT.json` 是
`snapshot.py --write` 实测生成的。两者会漂移——快照重算后表格仍是旧字节指纹，人类按表格
签字时看到的是过期读数。本脚本把"表格读数"变成可机械复核的三向比对：

    表格 §1 的 sha256  ==  磁盘当前文件 sha256  ==  SNAPSHOT.json 对应 entry 的 sha256

用法（任意 cwd 均可，路径按 `__file__` 解析）：

    python .trae\specs\implement-motivation-affect-engine\contracts\verify_freeze_package.py           # 默认只读比对
    python .trae\specs\implement-motivation-affect-engine\contracts\verify_freeze_package.py --write   # 用磁盘实测值重写 §1 的 sha 列

    --check（默认）：只读。逐条比对上述三方，打印差异清单；差异数 > 0 退出码 1。
    --write       ：只改 `FREEZE_PACKAGE.md` §1 表格行内的 sha256 单元格（路径集合不动、
                    不改任何契约字节、不改 `SNAPSHOT.json`）。写前要求"磁盘 == 快照"，
                    否则拒绝写入（避免把非快照字节固化进冻结包）。

比对口径：
- 路径集合取自 §1 表格本身（`| 序号 | `path` | `sha256` | ...`），本脚本只读不改路径集合；
  表格行数 ≠ 68 即报错（防止静默丢行）。
- 磁盘缺文件 → 单独报"磁盘缺失"，不臆造 sha。
- `SNAPSHOT.json` 缺该 path → 报"快照未覆盖"。`FREEZE_PACKAGE.md` 自身不在 §1 的 68 条内
  （它属 §3 排除项，但同时被快照扫描），故本脚本不比对它自身的指纹。

退出码：0 = 三方零差异；1 = 存在差异；2 = 用法或环境错误。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent  # contracts/
FREEZE_PATH = ROOT / "FREEZE_PACKAGE.md"
SNAPSHOT_PATH = ROOT / "SNAPSHOT.json"

EXPECTED_ROWS = 68
ROW_RE = re.compile(r"^\|\s*(\d+)\s*\|\s*`([^`]+)`\s*\|\s*`([0-9a-fA-F]{64})`\s*\|")


def _log(tag: str, message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{tag}] {message}")


def parse_rows() -> list[dict]:
    """解析 §1 的四张表（core / fixtures / mock / 根目录），按出现顺序返回行。"""
    rows: list[dict] = []
    for lineno, line in enumerate(FREEZE_PATH.read_text(encoding="utf-8").splitlines(), start=1):
        match = ROW_RE.match(line)
        if match:
            rows.append(
                {
                    "num": int(match.group(1)),
                    "path": match.group(2),
                    "sha256": match.group(3).lower(),
                    "lineno": lineno,
                }
            )
    return rows


def load_snapshot() -> dict[str, str]:
    payload = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    return {entry["path"]: entry["sha256"].lower() for entry in payload.get("entries", [])}


def disk_sha256(rel_path: str) -> str | None:
    path = ROOT / rel_path
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_rows(rows: list[dict]) -> int:
    """把磁盘实测 sha256 写回 §1 表格（仅 sha 单元格，行号定位，不动其它列）。"""
    changed = [row for row in rows if row["table_sha"] != row["disk_sha"]]
    if not changed:
        _log("INFO", "§1 表格已与磁盘一致，无需重写")
        return 0

    lines = FREEZE_PATH.read_text(encoding="utf-8").splitlines(keepends=True)
    for row in changed:
        index = row["lineno"] - 1
        original = lines[index]
        updated = original.replace(f"`{row['table_sha']}`", f"`{row['disk_sha']}`", 1)
        if updated == original:
            _log("ERROR", f"第 {row['lineno']} 行未找到待替换的 sha 单元格：{row['path']}")
            return 2
        lines[index] = updated
        _log("INFO", f"重写 #{row['num']} {row['path']}  {row['table_sha'][:12]}… → {row['disk_sha'][:12]}…")
    FREEZE_PATH.write_text("".join(lines), encoding="utf-8")
    _log("INFO", f"wrote {FREEZE_PATH.name} 更新 {len(changed)} 条 sha256")
    return 0


def main(argv: list[str]) -> int:
    started = time.perf_counter()
    parser = argparse.ArgumentParser(description="FREEZE_PACKAGE §1 与磁盘、SNAPSHOT.json 三向 sha256 比对")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="用磁盘实测值重写 §1 的 sha 列（要求磁盘==快照）")
    mode.add_argument("--check", action="store_true", help="只读比对（默认行为）")
    args = parser.parse_args(argv)

    if not FREEZE_PATH.is_file():
        _log("ERROR", f"缺少 {FREEZE_PATH.name}")
        return 2
    if not SNAPSHOT_PATH.is_file():
        _log("ERROR", f"缺少 {SNAPSHOT_PATH.name}：先运行 snapshot.py --write 生成基线")
        return 2

    rows = parse_rows()
    snapshot = load_snapshot()
    failures = 0

    if len(rows) != EXPECTED_ROWS:
        _log("ERROR", f"§1 表格行数 {len(rows)} != {EXPECTED_ROWS}：路径集合与冻结范围不一致")
        failures += 1
    nums = [row["num"] for row in rows]
    if nums != list(range(1, len(rows) + 1)):
        _log("ERROR", f"§1 序号不连续或重复：{nums}")
        failures += 1

    for row in rows:
        row["table_sha"] = row["sha256"]
        row["disk_sha"] = disk_sha256(row["path"])
        row["snapshot_sha"] = snapshot.get(row["path"])

    if args.write:
        blocked = [
            row for row in rows
            if row["disk_sha"] is None or row["snapshot_sha"] is None or row["disk_sha"] != row["snapshot_sha"]
        ]
        if blocked:
            for row in blocked:
                _log(
                    "ERROR",
                    f"#{row['num']} {row['path']} 磁盘与快照不一致，拒绝重写："
                    f"磁盘={row['disk_sha']} 快照={row['snapshot_sha']}",
                )
            _log("ERROR", "先按 §5.2 重跑 snapshot.py --write（并确认无并发改写）再来重写本表")
            elapsed = (time.perf_counter() - started) * 1000
            _log("ERROR", f"mode=write failures={len(blocked)} elapsed={elapsed:.1f}ms")
            return 1
        code = write_rows(rows)
        elapsed = (time.perf_counter() - started) * 1000
        _log("INFO" if code == 0 else "ERROR", f"mode=write rows={len(rows)} elapsed={elapsed:.1f}ms")
        return code

    missing_disk: list[str] = []
    missing_snapshot: list[str] = []
    drift_disk: list[str] = []
    drift_snapshot: list[str] = []

    for row in rows:
        label = f"#{row['num']} {row['path']}"
        if row["disk_sha"] is None:
            _log("ERROR", f"{label} 磁盘缺失（§1 登记的路径不存在）")
            missing_disk.append(row["path"])
        if row["snapshot_sha"] is None:
            _log("ERROR", f"{label} 快照未覆盖（SNAPSHOT.json 无此路径）")
            missing_snapshot.append(row["path"])
        if row["disk_sha"] and row["table_sha"] != row["disk_sha"]:
            _log("ERROR", f"{label} 表格≠磁盘  表格={row['table_sha']} 磁盘={row['disk_sha']}")
            drift_disk.append(row["path"])
        if row["snapshot_sha"] and row["table_sha"] != row["snapshot_sha"]:
            _log("ERROR", f"{label} 表格≠快照  表格={row['table_sha']} 快照={row['snapshot_sha']}")
            drift_snapshot.append(row["path"])
        if (
            row["disk_sha"]
            and row["snapshot_sha"]
            and row["table_sha"] == row["disk_sha"] == row["snapshot_sha"]
        ):
            _log("INFO", f"{label} PASS {row['disk_sha'][:12]}…")

    failures += len(missing_disk) + len(missing_snapshot) + max(len(drift_disk), len(drift_snapshot))
    total_drift = len(set(drift_disk) | set(drift_snapshot) | set(missing_disk) | set(missing_snapshot))

    if total_drift == 0:
        _log("INFO", f"PASS 三方一致 rows={len(rows)} 差异=0（表格 == 磁盘 == SNAPSHOT.entries）")
    else:
        _log(
            "ERROR",
            f"FAIL rows={len(rows)} 差异={total_drift} "
            f"(表格≠磁盘 {len(drift_disk)} / 表格≠快照 {len(drift_snapshot)} / "
            f"磁盘缺失 {len(missing_disk)} / 快照缺失 {len(missing_snapshot)})",
        )
    elapsed = (time.perf_counter() - started) * 1000
    _log("INFO" if failures == 0 else "ERROR", f"mode=check failures={failures} elapsed={elapsed:.1f}ms")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
