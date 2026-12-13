"""方向注册表：`<directions_dir>/registry.json` 的读写（JSON + 原子写，崩溃不留半个文件）。

文档形状（`version` 固定 1）::

    {
      "version": 1,
      "active": "<dir_id>|null",
      "directions": [
        {
          "id": "calm_v1",              # 目录名，同 `directions_dir` 下的子目录
          "name": "平静",                # 人类可读名
          "created_at": "2026-12-05T10:30:08+00:00",
          "pos_count": 8,                # 正极样本条数
          "neg_count": 8,                # 负极样本条数
          "slot": "mid",                 # 注入槽位（与 `cx_steer` 契约一致）
          "layers": [1, 3, 7],           # 参与标定的层号
          "metrics": {"d_prime": 3.1, "auc": 0.97, "tau_gdn": 2.29, "tau_qsa": 4.67},
          "dir": "data/generated/directions/calm_v1",   # 产物目录（相对仓库根）
          "compat_sha256": "..."        # 该目录 `compat.json` 的 sha256
        }
      ]
    }

写入口径：
- 临时文件与目标文件同目录 → `flush` + `os.fsync` + `os.replace`，再 `fsync` 目录项；
- 写失败保留旧文件（`os.replace` 之前任何异常都不改目标），并清理临时文件；
- 进程内用 `RLock` 串行化读改写，保证并发读永远不会看到半截 JSON。

损坏口径：`load()` 只在**文件存在但无法解析 / 形状不符**时抛 `RegistryCorrupt`，
并附「删掉或从备份恢复」的提示；文件缺失视为空注册表（首次启动即合法状态）。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Mapping

from cx_steer._atomic import replace_with_retry

#: 注册表文档版本（结构变更时递增）
REGISTRY_VERSION = 1

#: 注册表文件名（位于 `directions_dir` 下）
REGISTRY_FILENAME = "registry.json"

#: 单条目必填字段（其余字段原样透传，避免把 Task 2/5 的扩展写死）
ENTRY_REQUIRED_KEYS: tuple[str, ...] = ("id", "name")


class RegistryCorrupt(RuntimeError):
    """`registry.json` 无法解析或形状不符（启动期应拒绝起服务）。"""


def empty_document() -> dict[str, Any]:
    """空注册表文档（首次启动 / 全部方向被清空后的合法状态）。"""
    return {"version": REGISTRY_VERSION, "active": None, "directions": []}


def _fsync_dir(directory: Path) -> None:
    """目录项落盘（Windows 不允许以普通方式打开目录 → 静默跳过）。"""
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _atomic_write_json(path: Path, document: Mapping[str, Any]) -> None:
    """同目录临时文件 + `os.replace` 原子落盘（失败不改目标文件）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        replace_with_retry(tmp, path)
        _fsync_dir(path.parent)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _validate_document(document: Mapping[str, Any], *, source: Path) -> dict[str, Any]:
    """形状校验（调用方写入前自检；`load()` 命中时转成 `RegistryCorrupt`）。"""
    if not isinstance(document, Mapping):
        raise ValueError(f"注册表顶层必须是对象，实际 {type(document).__name__}: {source}")
    version = document.get("version", REGISTRY_VERSION)
    if not isinstance(version, int) or isinstance(version, bool):
        raise ValueError(f"注册表 version 必须是整数: {source}")
    if int(version) != REGISTRY_VERSION:
        raise ValueError(
            f"注册表 version={version} 与当前实现 {REGISTRY_VERSION} 不符: {source}"
        )
    active = document.get("active")
    if active is not None and not isinstance(active, str):
        raise ValueError(f"注册表 active 必须是字符串或 null: {source}")
    directions = document.get("directions", [])
    if not isinstance(directions, list):
        raise ValueError(f"注册表 directions 必须是数组: {source}")
    for index, row in enumerate(directions):
        if not isinstance(row, Mapping):
            raise ValueError(f"注册表 directions[{index}] 必须是对象: {source}")
        for key in ENTRY_REQUIRED_KEYS:
            value = row.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"注册表 directions[{index}].{key} 必须是非空字符串: {source}")
    return {
        "version": int(version),
        "active": active,
        "directions": [dict(row) for row in directions],
    }


class Registry:
    """方向注册表（`registry.json`）。

    Args:
        path: 注册表文件路径（通常是 `<directions_dir>/registry.json`）。
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._lock = threading.RLock()

    # -------------------------------------------------------------- 基础属性
    @property
    def path(self) -> Path:
        """注册表文件绝对路径。"""
        return self._path

    @classmethod
    def in_directions_dir(cls, directions_dir: str | Path) -> "Registry":
        """按方向产物根目录构造（`<directions_dir>/registry.json`）。"""
        return cls(Path(directions_dir) / REGISTRY_FILENAME)

    # ------------------------------------------------------------------ 读写
    def load(self) -> dict[str, Any]:
        """读取注册表；缺失 → 空文档，损坏 → `RegistryCorrupt`。

        Raises:
            RegistryCorrupt: 文件存在但不是合法 JSON，或形状不符（附恢复提示）。
        """
        with self._lock:
            if not self._path.is_file():
                return empty_document()
            try:
                raw = self._path.read_text(encoding="utf-8")
            except OSError as exc:
                raise RegistryCorrupt(f"注册表无法读取: {self._path}（{exc}）") from exc
            try:
                document = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise RegistryCorrupt(
                    f"注册表 JSON 解析失败: {self._path}（第 {exc.lineno} 行 {exc.msg}）。"
                    f"恢复方式：删除该文件后重启（注册表会重建为空），"
                    f"或从同名备份恢复；损坏文件不会被自动覆盖。"
                ) from exc
            try:
                return _validate_document(document, source=self._path)
            except ValueError as exc:
                raise RegistryCorrupt(
                    f"注册表结构不符: {exc}。恢复方式：删除该文件后重启，"
                    f"或从同名备份恢复；损坏文件不会被自动覆盖。"
                ) from exc

    def save(self, document: Mapping[str, Any]) -> None:
        """原子写回注册表（临时文件 + `os.replace`，崩溃不产生半个 JSON）。"""
        with self._lock:
            _atomic_write_json(self._path, _validate_document(document, source=self._path))

    # ------------------------------------------------------------------ 语义
    def register(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        """注册（或按 `id` 覆盖）一个方向条目，返回落盘的条目副本。

        同 `id` 重注册保留原位置（重跑标定不改变列表顺序）。
        """
        if not isinstance(entry, Mapping):
            raise ValueError(f"方向条目必须是对象，实际 {type(entry).__name__}")
        for key in ENTRY_REQUIRED_KEYS:
            value = entry.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"方向条目字段 {key} 必须是非空字符串")
        row = dict(entry)
        with self._lock:
            document = self.load()
            rows: list[dict[str, Any]] = document["directions"]
            for index, existing in enumerate(rows):
                if existing.get("id") == row["id"]:
                    rows[index] = row
                    break
            else:
                rows.append(row)
            self.save(document)
        return dict(row)

    def get(self, dir_id: str) -> dict[str, Any] | None:
        """按 `id` 取条目；不存在返回 `None`。"""
        for row in self.load()["directions"]:
            if row.get("id") == dir_id:
                return dict(row)
        return None

    def list(self) -> list[dict[str, Any]]:
        """全部方向条目（注册顺序）。"""
        return [dict(row) for row in self.load()["directions"]]

    def set_active(self, dir_id: str) -> dict[str, Any]:
        """把 `active` 指向 `dir_id` 并落盘。

        Raises:
            KeyError: `dir_id` 不在注册表中。
        """
        with self._lock:
            document = self.load()
            known = {row.get("id") for row in document["directions"]}
            if dir_id not in known:
                raise KeyError(dir_id)
            document["active"] = dir_id
            self.save(document)
        return dict(document)

    def active(self) -> str | None:
        """当前 `active` 指针（无激活方向时为 `None`）。"""
        return self.load()["active"]


__all__ = [
    "ENTRY_REQUIRED_KEYS",
    "REGISTRY_FILENAME",
    "REGISTRY_VERSION",
    "Registry",
    "RegistryCorrupt",
    "empty_document",
]
