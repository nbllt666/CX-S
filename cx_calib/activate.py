"""方向激活与回滚（`POST /v1/directions/{dir_id}/activate` 的业务实现）。

激活语义（spec「激活新方向 / 激活失败回滚」+ Task 3）：
1. 校验 `<directions_dir>/<dir_id>/` 下 8 件产物齐全（缺一即拒，不动任何文件）；
2. 备份 `configs/models/qwen36_wsl.yaml` 里 `--steer-vectors` 的原值到
   `<directions_dir>/.active_prev.json`（含上一 active 方向，供人工复盘）；
3. 原子改写该 yaml 的 `--steer-vectors` 为 `<dir>/steer_vectors.json`（保留注释与缩进，
   不走 `yaml.safe_dump`，避免把整份手写注释配置冲掉）；
4. 调推理服务 `POST /v1/admin/steer/reload`（`steer_dir` 显式传该目录，`restart=true`）；
5. 校验 `GET /healthz` 的 `compat_sha256` 等于 `compat.json` 的 `sha256`；
6. 全部通过才 `registry.set_active(dir_id)`；任一步失败 → 恢复 yaml 原值、`active` 回到
   上一个方向、再 reload 一次，抛 `ActivateError(rolled_back=True)`。

本模块是**同步实现**（`urllib`）；路由层用 `asyncio.to_thread` 调用，不阻塞事件循环。
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping

from . import http_client
from cx_steer._atomic import replace_with_retry
from .config import CalibConfig

#: 方向产物目录里必须齐备的 8 件产物（缺任一即拒激活）
ARTIFACT_FILES: tuple[str, ...] = (
    "pairs.json",
    "calib.json",
    "axes.json",
    "compat.json",
    "steer_vectors.json",
    "presets.json",
    "report.json",
    "manifest.json",
)

#: 模型档里的注入方向表开关
STEER_FLAG = "--steer-vectors"

#: 上一 active 状态备份文件名（位于 `directions_dir` 下，点文件不参与方向扫描）
PREV_BACKUP_NAME = ".active_prev.json"

#: 推理侧管理端点路径
RELOAD_PATH = "/v1/admin/steer/reload"
HEALTH_PATH = "/healthz"

#: reload 等待上限（引擎重启 + 加载 steer 表；与 `cx_serve` 侧 900s 对齐）
RELOAD_TIMEOUT_S = 900.0

#: `/healthz` 探活超时（轻量请求，不跟随引擎重启窗口）
HEALTH_TIMEOUT_S = 60.0


class ActivateError(RuntimeError):
    """激活失败（带机器码与「是否已回滚」标记，路由层据此回 502）。"""

    def __init__(
        self,
        message: str,
        *,
        code: str = "activate_failed",
        rolled_back: bool = False,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.rolled_back = bool(rolled_back)
        self.detail = dict(detail) if isinstance(detail, Mapping) else {}


# --------------------------------------------------------------------------
# 模型档 `--steer-vectors` 的定位 / 读出 / 改写（行级编辑，保留注释与缩进）
# --------------------------------------------------------------------------
def _locate_steer_line(text: str) -> tuple[list[str], int]:
    """定位 `--steer-vectors` 的**取值行**，返回 `(lines, index)`。

    Raises:
        ActivateError: 模型档里没有该参数（`code="model_config_invalid"`）。
    """
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        body = line.strip()
        if body.startswith("-"):
            body = body[1:].strip()
        if body in (STEER_FLAG, f"'{STEER_FLAG}'", f'"{STEER_FLAG}"'):
            if index + 1 < len(lines):
                return lines, index + 1
            break
        if body.startswith(f"{STEER_FLAG}:"):
            return lines, index
    raise ActivateError(
        f"模型配置里找不到 {STEER_FLAG} 参数（激活需要显式方向表路径）",
        code="model_config_invalid",
    )


def _line_value(line: str) -> str:
    """从取值行里剥出裸值（去掉 `- ` 前缀、参数名与引号）。"""
    body = line.strip()
    if body.startswith("-"):
        body = body[1:].strip()
    if body.startswith(STEER_FLAG):
        body = body[len(STEER_FLAG):].strip()
        if body.startswith((":", "=")):
            body = body[1:].strip()
    return body.strip().strip("'\"")


def _format_scalar(value: str) -> str:
    """YAML 标量输出：无特殊字符原样，否则用双引号安全转义。"""
    if value and not any(ch in value for ch in " #\t:'\"{}[],&*?|>%@`"):
        return value
    return json.dumps(value, ensure_ascii=False)


def _read_steer_value(text: str) -> str:
    """读出模型档当前的 `--steer-vectors` 值（裸字符串）。"""
    lines, index = _locate_steer_line(text)
    return _line_value(lines[index])


def _replace_steer_value(text: str, value: str) -> str:
    """把 `--steer-vectors` 的取值行替换为 `value`（保留缩进与换行风格）。"""
    lines, index = _locate_steer_line(text)
    line = lines[index]
    newline = line[len(line.rstrip("\r\n")):] or "\n"
    indent = line[: len(line) - len(line.lstrip())]
    is_item = line.strip().startswith("-")
    prefix = f"{indent}- " if is_item else f"{indent}{STEER_FLAG}: "
    lines[index] = f"{prefix}{_format_scalar(value)}{newline}"
    return "".join(lines)


# --------------------------------------------------------------------------
# 文件工具
# --------------------------------------------------------------------------
def _atomic_write_text(path: Path, text: str) -> None:
    """同目录临时文件 + `os.replace` 原子写（失败不改目标文件）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        replace_with_retry(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _write_json_atomic(path: Path, document: Mapping[str, Any]) -> None:
    """原子写 JSON（`ensure_ascii=False`，中文不转义）。"""
    _atomic_write_text(path, json.dumps(dict(document), ensure_ascii=False, indent=2) + "\n")


def _read_json(path: Path) -> dict[str, Any]:
    """读 JSON 对象；解析失败抛 `ActivateError(code="artifacts_corrupt")`。"""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ActivateError(f"产物无法解析: {path}（{exc}）", code="artifacts_corrupt") from exc
    if not isinstance(payload, dict):
        raise ActivateError(
            f"产物顶层必须是对象: {path}（实际 {type(payload).__name__}）",
            code="artifacts_corrupt",
        )
    return payload


def _display_path(path: Path, root: str | Path) -> str:
    """模型档里写入的路径形态：能相对仓库根就写相对路径（与现有 yaml 一致）。"""
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


# --------------------------------------------------------------------------
# 激活
# --------------------------------------------------------------------------
def activate(config: CalibConfig, registry: Any, dir_id: str) -> dict[str, Any]:
    """激活 `dir_id` 对应的方向产物目录。

    Args:
        config: 标定服务配置（`model_config` / `directions_dir` / `inference_base_url` / `root`）。
        registry: 方向注册表（`cx_calib.registry.Registry`）。
        dir_id: 方向目录名（同时是注册表 `id`）。

    Returns:
        `{"activated": dir_id, "compat_sha256": <sha>, "rolled_back": False}`

    Raises:
        ActivateError: 产物缺失 / 模型档无 `--steer-vectors` / reload 失败 / compat 不匹配 /
            引擎未 READY；此时配置与 `active` 已回滚，`rolled_back=True`（前置校验阶段失败为 `False`，
            因为尚未改动任何文件）。
    """
    directions_dir = Path(config.directions_dir)
    direction_dir = directions_dir / dir_id
    if not direction_dir.is_dir():
        raise ActivateError(f"方向产物目录不存在: {direction_dir}", code="artifacts_missing")
    missing = [name for name in ARTIFACT_FILES if not (direction_dir / name).is_file()]
    if missing:
        raise ActivateError(
            f"方向产物不齐（缺 {missing}）: {direction_dir}",
            code="artifacts_missing",
            detail={"missing": missing},
        )

    entry = registry.get(dir_id)
    if entry is None:
        raise ActivateError(f"方向 {dir_id!r} 不在注册表中", code="direction_not_found")

    compat = _read_json(direction_dir / "compat.json")
    want_sha = str(compat.get("sha256") or entry.get("compat_sha256") or "")

    model_config = Path(config.model_config)
    if not model_config.is_file():
        raise ActivateError(f"模型配置不存在: {model_config}", code="model_config_missing")
    original_text = model_config.read_text(encoding="utf-8")

    # 先做「能否定位并改写」的纯文本试算：失败时尚未写任何文件，也无从产生半激活状态
    new_value = _display_path(direction_dir / "steer_vectors.json", config.root)
    new_text = _replace_steer_value(original_text, new_value)
    previous_value = _read_steer_value(original_text)
    previous_active = registry.active()

    _write_json_atomic(
        directions_dir / PREV_BACKUP_NAME,
        {
            "ts": round(time.time(), 3),
            "target": dir_id,
            "previous_active": previous_active,
            "previous_steer_vectors": previous_value,
        },
    )
    _atomic_write_text(model_config, new_text)

    try:
        http_client.post_json(
            config.inference_base_url,
            RELOAD_PATH,
            {"steer_dir": str(direction_dir), "restart": True},
            timeout_s=RELOAD_TIMEOUT_S,
        )
        health = http_client.get_json(
            config.inference_base_url, HEALTH_PATH, timeout_s=HEALTH_TIMEOUT_S
        )
        observed = str(health.get("compat_sha256") or "")
        if want_sha and observed != want_sha:
            raise ActivateError(
                f"compat 校验失败：healthz.compat_sha256={observed!r} "
                f"!= {direction_dir / 'compat.json'} 的 {want_sha!r}",
                code="compat_mismatch",
            )
        registry.set_active(dir_id)
    except Exception as exc:                              # noqa: BLE001 - 统一回滚后上抛
        rolled_back = _rollback(config, registry, previous_active, original_text)
        code = exc.code if isinstance(exc, ActivateError) else "activate_failed"
        raise ActivateError(
            f"激活 {dir_id!r} 失败: {exc}",
            code=code,
            rolled_back=rolled_back,
            detail={"target": dir_id, "previous_active": previous_active},
        ) from exc

    return {"activated": dir_id, "compat_sha256": want_sha or observed, "rolled_back": False}


def _rollback(
    config: CalibConfig,
    registry: Any,
    previous_active: str | None,
    original_text: str,
) -> bool:
    """恢复模型档原值 + `active` 指回上一方向 + 再 reload 一次；返回 yaml 是否恢复成功。"""
    restored = True
    try:
        _atomic_write_text(Path(config.model_config), original_text)
    except OSError:
        restored = False

    if previous_active:
        try:
            registry.set_active(previous_active)
        except Exception:                                 # noqa: BLE001 - 回滚尽力而为
            restored = False
        previous_dir = Path(config.directions_dir) / previous_active
        if previous_dir.is_dir():
            try:
                http_client.post_json(
                    config.inference_base_url,
                    RELOAD_PATH,
                    {"steer_dir": str(previous_dir), "restart": True},
                    timeout_s=RELOAD_TIMEOUT_S,
                )
            except Exception:                             # noqa: BLE001 - 回滚 reload 失败不掩盖原始错误
                pass
    return restored


__all__ = [
    "ARTIFACT_FILES",
    "ActivateError",
    "HEALTH_PATH",
    "PREV_BACKUP_NAME",
    "RELOAD_PATH",
    "RELOAD_TIMEOUT_S",
    "STEER_FLAG",
    "activate",
]
