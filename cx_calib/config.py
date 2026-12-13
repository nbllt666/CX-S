"""标定服务配置：`CalibConfig` dataclass + `load_config()` 装载（路径一律相对仓库根解析）。

约定（与 `cx_serve.config` 保持同一口径）：
- 配置里的路径一律相对仓库根书写（如 `data/generated/directions`、`build/engine/strata-q36`），
  装载时统一解析为绝对路径；绝对路径只为外部注入保留，配置文件里不写；
- 解析只做 `root / <相对路径>`：出现 `..` 段或结果逃逸出 `root` 一律报错，不做跨目录拼接；
- 引擎侧参数（`engine_exe` / `engine_args`）只描述「怎么起一个独立 probe 引擎进程」，
  与在线推理引擎（`cx_serve` + `configs/models/*.yaml`）互不影响。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any

import yaml

#: 仓库根：`cx_calib/config.py` -> `cx_calib` -> `<root>`
REPO_ROOT: Path = Path(__file__).resolve().parents[1]

#: 默认配置文件（相对仓库根）
DEFAULT_CONFIG: Path = Path("configs/calibration_service.yaml")

#: 需要按 `root` 解析的相对路径字段
PATH_FIELDS: tuple[str, ...] = (
    "model_config",
    "directions_dir",
    "reports_dir",
    "tokenizer",
    "engine_exe",
)


def resolve_path(path: str | Path, root: str | Path | None = None) -> Path:
    """相对路径按 `root`（默认仓库根）解析为绝对路径；绝对路径原样返回。

    Raises:
        ValueError: 路径含 `..` 段，或解析结果逃逸出 `root`。
    """
    base = Path(root) if root is not None else REPO_ROOT
    p = Path(path).expanduser()
    if p.is_absolute():
        return p
    if ".." in p.parts:
        raise ValueError(f"配置路径禁止出现 '..' 段: {str(path)!r}")
    resolved = Path(os.path.normpath(base / p))
    if resolved != base and base not in resolved.parents:
        raise ValueError(f"配置路径逃逸出根目录: {str(path)!r}（root={base}）")
    return resolved


@dataclass
class CalibConfig:
    """自定义方向标定服务配置（`configs/calibration_service.yaml`）。

    字段口径：
    - `host` / `port`：本服务监听地址（默认 `127.0.0.1:8090`，单用户、无鉴权）；
    - `model_config`：在线推理的模型档（激活时改写其 `--steer-vectors`，由 Task 3 使用）；
    - `inference_base_url`：在线推理服务地址（`cx_serve`，`/healthz` 探活与 reload 调用的目标）；
    - `directions_dir`：方向产物根目录（每个方向一个子目录 + `registry.json`）；
    - `reports_dir`：实验报告落盘目录（`custom_direction_<id>.{md,json}`）；
    - `tokenizer`：probe 阶段样本编码用的 tokenizer 目录；
    - `engine_exe` / `engine_args`：独立 probe 引擎进程的可执行文件与参数（**不含** `--serve`）；
    - `probe_timeout_s`：单个 probe 作业的等待上限（秒）；
    - `max_jobs`：并发作业上限，单卡环境固定 1（串行）；
    - `root`：仓库根，用于相对路径解析（装载时自动填充）。
    """

    host: str = "127.0.0.1"
    port: int = 8090
    model_config: Path = Path("configs/models/qwen36_wsl.yaml")
    inference_base_url: str = "http://127.0.0.1:8088"
    directions_dir: Path = Path("data/generated/directions")
    reports_dir: Path = Path("data/reports")
    tokenizer: Path = Path("data/models/tokenizer_qwen36")
    engine_exe: Path = Path("build/engine/strata-q36")
    engine_args: list[str] = field(default_factory=list)
    probe_timeout_s: float = 600.0
    max_jobs: int = 1
    root: Path = REPO_ROOT

    def summary(self) -> dict[str, Any]:
        """启动摘要（`__main__` 打印 / `/healthz` 排障用）。"""
        return {
            "host": self.host,
            "port": self.port,
            "directions_dir": str(self.directions_dir),
            "reports_dir": str(self.reports_dir),
            "inference_base_url": self.inference_base_url,
            "model_config": str(self.model_config),
            "max_jobs": self.max_jobs,
        }

    def resolve(self) -> "CalibConfig":
        """把路径字段解析为绝对路径（幂等：已解析的绝对路径原样返回）。"""
        update = {name: resolve_path(getattr(self, name), self.root) for name in PATH_FIELDS}
        return replace(self, **update)


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"配置文件不存在: {path}")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"配置文件顶层必须是映射: {path}")
    return dict(data)


def _check(config: CalibConfig) -> None:
    """字段取值校验（越界即报错，启动期暴露而不是运行期）。"""
    if not config.host.strip():
        raise ValueError("host 不能为空")
    if not 1 <= int(config.port) <= 65535:
        raise ValueError(f"port 超出 [1,65535]: {config.port}")
    if not config.inference_base_url.startswith(("http://", "https://")):
        raise ValueError(f"inference_base_url 必须以 http(s):// 开头: {config.inference_base_url!r}")
    if float(config.probe_timeout_s) <= 0:
        raise ValueError(f"probe_timeout_s 必须为正: {config.probe_timeout_s}")
    if int(config.max_jobs) < 1:
        raise ValueError(f"max_jobs 必须 >= 1: {config.max_jobs}")
    if not all(isinstance(arg, str) for arg in config.engine_args):
        raise ValueError("engine_args 必须是字符串数组")


def load_config(path: str | Path = DEFAULT_CONFIG, root: str | Path | None = None) -> CalibConfig:
    """装载配置：YAML → `CalibConfig`（路径已解析为绝对路径）。

    Args:
        path: 配置文件路径；相对路径按 `root`（默认仓库根）解析。
        root: 解析根目录（默认仓库根，测试可注入临时目录）。

    Raises:
        FileNotFoundError: 配置文件不存在。
        ValueError: 未知字段或字段取值越界。
    """
    base = Path(root) if root is not None else REPO_ROOT
    config_path = resolve_path(path, base)
    data = _read_yaml(config_path)

    known = {item.name for item in fields(CalibConfig)} - {"root"}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ValueError(f"配置文件出现未知字段 {unknown}: {config_path}")

    raw: dict[str, Any] = dict(data)
    for name in PATH_FIELDS:
        raw[name] = Path(raw[name]) if name in raw else getattr(CalibConfig, name)
    config = CalibConfig(**raw, root=base)
    _check(config)
    return config.resolve()


__all__ = [
    "CalibConfig",
    "DEFAULT_CONFIG",
    "PATH_FIELDS",
    "REPO_ROOT",
    "load_config",
    "resolve_path",
]
