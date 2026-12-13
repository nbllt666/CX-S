"""服务与模型配置：pydantic 模型 + YAML 装载 + `CX_SERVE_` 环境变量覆盖。

约定（v4.0 §1.1 可搬移）：
- 配置里的路径一律相对仓库根书写（如 `data/models/...`、`configs/models/qwen4.yaml`）；
  装载时统一解析为绝对路径，代码与配置中都不出现写死的绝对路径。
- 环境变量覆盖只作用于 `ServiceConfig` 的顶层字段（`CX_SERVE_PORT`、`CX_SERVE_RESTART_MAX` 等）；
  切换模型用 `CX_SERVE_MODEL_CONFIG_PATH`，模型档内部字段不参与环境覆盖（避免 `CX_SERVE_NAME` 这类歧义）。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

# 仓库根：cx_serve/config.py -> cx_serve -> <root>
REPO_ROOT: Path = Path(__file__).resolve().parents[1]
ENV_PREFIX = "CX_SERVE_"
DEFAULT_SERVICE_CONFIG = Path("configs/service.yaml")

_KNOWN_BACKENDS = frozenset({"strata", "vllm"})


def resolve_path(path: str | Path) -> Path:
    """相对路径按仓库根解析；绝对路径原样返回（仅用于外部注入，配置里不写）。"""
    p = Path(path).expanduser()
    return p if p.is_absolute() else (REPO_ROOT / p)


class ServiceConfig(BaseModel):
    """服务级配置（`configs/service.yaml`）。"""

    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    host: str = "127.0.0.1"
    port: int = 8080
    engine_timeout_s: float = 120.0
    restart_max: int = 3
    audit_path: Path = Path("data/reports/audit_logs.jsonl")
    reports_dir: Path = Path("data/reports")
    debug_mode: bool = False
    #: 管理面开关（`/v1/admin/steer/*`）；默认 **关闭**（安全默认，只有联调/标定链路才打开）
    admin_enabled: bool = False
    #: gain 门控：A10 无法复算时默认拒绝（fail-closed）；`false` 回到旧的放行行为
    gain_require_a10: bool = True
    #: A10 复算优先方向目录自己的 `.dump`（与作业同源），缺失时回落 `calib_dump_dir`
    a10_prefer_direction_dump: bool = True
    model_config_path: Path = Path("configs/models/qwen4.yaml")

    @field_validator("host")
    @classmethod
    def _check_host(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("host 不能为空")
        return v

    @field_validator("port")
    @classmethod
    def _check_port(cls, v: int) -> int:
        if not 1 <= int(v) <= 65535:
            raise ValueError(f"port 超出 [1,65535]: {v}")
        return int(v)

    @field_validator("engine_timeout_s")
    @classmethod
    def _check_timeout(cls, v: float) -> float:
        if not float(v) > 0:
            raise ValueError(f"engine_timeout_s 必须为正: {v}")
        return float(v)

    @field_validator("restart_max")
    @classmethod
    def _check_restart_max(cls, v: int) -> int:
        if int(v) < 0:
            raise ValueError(f"restart_max 不能为负: {v}")
        return int(v)

    def resolved(self) -> "ServiceConfig":
        """把三个路径字段解析为绝对路径。"""
        return self.model_copy(
            update={
                "audit_path": resolve_path(self.audit_path),
                "reports_dir": resolve_path(self.reports_dir),
                "model_config_path": resolve_path(self.model_config_path),
            }
        )


class VisionModelConfig(BaseModel):
    """模型档的 `vision:` 段（T10 视觉编码器装配，`t10_vision.md` §8）。

    缺该段（或 `enabled=false`）时服务**照常启动**，但带图请求一律 503
    `main_visual_unavailable`（fail-closed，不得静默降级为纯文本）。
    """

    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    #: 装配开关；缺段等价于关闭
    enabled: bool = True
    #: `strata-vision` 可执行文件（相对仓库根；空 = 用 `cx_serve.vision` 的默认档）
    encoder_path: str = ""
    #: mmproj 权重（相对仓库根；空 = 默认档）
    mmproj_path: str = ""
    #: 启动前缀（WSL 档需 `["wsl.exe","-d","Ubuntu-24.04","-u","root","--"]`）
    launcher: list[str] = Field(default_factory=list)
    #: 编码器工作目录 / SVE 缓存目录（相对仓库根；**不得含空格**）
    workdir: str = ""
    #: 每请求图数上限
    max_images: int = 4
    #: 单图 SVE 缓存 TTL（秒）
    ttl_s: float = 3600.0
    #: 编码线程数（CPU 档默认 16）
    threads: int = 16
    #: 单图 image token 上限（CPU 档 300 / GPU 档 1024，U1 未构建）
    max_tokens: int = 300

    @field_validator("max_images")
    @classmethod
    def _check_max_images(cls, v: int) -> int:
        if int(v) < 1:
            raise ValueError(f"max_images 必须 >= 1: {v}")
        return int(v)

    @field_validator("ttl_s")
    @classmethod
    def _check_ttl(cls, v: float) -> float:
        if float(v) <= 0:
            raise ValueError(f"ttl_s 必须为正: {v}")
        return float(v)

    @field_validator("threads", "max_tokens")
    @classmethod
    def _check_positive(cls, v: int) -> int:
        if int(v) <= 0:
            raise ValueError(f"必须为正: {v}")
        return int(v)

    @field_validator("workdir")
    @classmethod
    def _check_workdir(cls, v: str) -> str:
        if v and any(ch.isspace() for ch in v):
            raise ValueError(f"workdir 不得含空格（引擎按空格切分 SVE 路径）: {v!r}")
        return v

    def resolved(self) -> "VisionModelConfig":
        """把三个路径字段解析为绝对路径（已是 POSIX 绝对路径的原样保留）。"""
        return self.model_copy(
            update={
                "encoder_path": _resolve_vision_path(self.encoder_path),
                "mmproj_path": _resolve_vision_path(self.mmproj_path),
                "workdir": _resolve_vision_path(self.workdir),
            }
        )


def _resolve_vision_path(value: str) -> str:
    """`vision:` 路径按仓库根解析；空值保持空（由 `cx_serve.vision` 的默认档兜底）。"""
    text = str(value or "").strip()
    if not text:
        return ""
    return text if text.startswith("/") else str(resolve_path(text))


class ModelConfig(BaseModel):
    """单个模型档配置（`configs/models/*.yaml`）。"""

    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    name: str
    tag: str
    backend: str = "strata"
    exe: Path
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    gpu: list[int] = Field(default_factory=list)
    pack_paths: dict[str, Path] = Field(default_factory=dict)
    context_length: int = 32768
    n_streams: int = 1
    ttft_target_ms: float = 0.0
    tokenizer: str = ""
    #: 视觉编码器档；`None` = 未配置（带图请求 503 fail-closed）
    vision: VisionModelConfig | None = None

    @field_validator("name", "tag")
    @classmethod
    def _check_non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("不能为空")
        return v.strip()

    @field_validator("backend")
    @classmethod
    def _check_backend(cls, v: str) -> str:
        key = v.strip().lower()
        if key not in _KNOWN_BACKENDS:
            raise ValueError(f"backend 必须是 {sorted(_KNOWN_BACKENDS)} 之一: {v}")
        return key

    @field_validator("context_length")
    @classmethod
    def _check_context(cls, v: int) -> int:
        if int(v) <= 0:
            raise ValueError(f"context_length 必须为正: {v}")
        return int(v)

    @field_validator("n_streams")
    @classmethod
    def _check_streams(cls, v: int) -> int:
        if int(v) < 1:
            raise ValueError(f"n_streams 必须 >= 1: {v}")
        return int(v)

    @field_validator("ttft_target_ms")
    @classmethod
    def _check_ttft(cls, v: float) -> float:
        if float(v) < 0:
            raise ValueError(f"ttft_target_ms 不能为负: {v}")
        return float(v)

    @field_validator("gpu")
    @classmethod
    def _check_gpu(cls, v: list[int]) -> list[int]:
        seen: list[int] = []
        for g in v:
            if int(g) < 0:
                raise ValueError(f"gpu 索引不能为负: {g}")
            if int(g) not in seen:
                seen.append(int(g))
        return seen

    def resolved(self) -> "ModelConfig":
        """exe / pack_paths / vision 段路径解析为绝对路径；args 保持相对（引擎 cwd = 仓库根）。"""
        return self.model_copy(
            update={
                "exe": resolve_path(self.exe),
                "pack_paths": {k: resolve_path(p) for k, p in self.pack_paths.items()},
                "vision": self.vision.resolved() if self.vision is not None else None,
            }
        )

    def argv(self) -> list[str]:
        return [str(self.exe), *[str(a) for a in self.args]]

    def pack_path(self, role: str, default: str = "") -> str:
        p = self.pack_paths.get(role)
        return str(p) if p is not None else default

    def process_env(self, base: Mapping[str, str] | None = None) -> dict[str, str]:
        """引擎进程环境：继承 + 模型 env；`gpu` 落为 CUDA_VISIBLE_DEVICES。"""
        env = dict(os.environ if base is None else base)
        env.update({str(k): str(v) for k, v in self.env.items()})
        if self.gpu:
            env.setdefault("CUDA_DEVICE_ORDER", "PCI_BUS_ID")
            env["CUDA_VISIBLE_DEVICES"] = ",".join(str(g) for g in self.gpu)
        return env


def _read_yaml(path: str | Path) -> dict[str, Any]:
    p = resolve_path(path)
    if not p.is_file():
        raise FileNotFoundError(f"配置文件不存在: {p}")
    with p.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"配置文件顶层必须是映射: {p}")
    return data


def _apply_env_overrides(data: Mapping[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    """`CX_SERVE_<FIELD>` 覆盖同名顶层字段（值保持字符串，交给 pydantic 转换）。"""
    out = dict(data)
    for name in fields:
        raw = os.environ.get(ENV_PREFIX + name.upper())
        if raw is not None and raw != "":
            out[name] = raw
    return out


_SERVICE_FIELDS: tuple[str, ...] = (
    "host", "port", "engine_timeout_s", "restart_max",
    "audit_path", "reports_dir", "debug_mode", "admin_enabled", "model_config_path",
)


def load_service_config(path: str | Path = DEFAULT_SERVICE_CONFIG) -> ServiceConfig:
    data = _apply_env_overrides(_read_yaml(path), _SERVICE_FIELDS)
    return ServiceConfig.model_validate(data).resolved()


def load_model_config(path: str | Path) -> ModelConfig:
    return ModelConfig.model_validate(_read_yaml(path)).resolved()


__all__ = [
    "DEFAULT_SERVICE_CONFIG",
    "ENV_PREFIX",
    "ModelConfig",
    "REPO_ROOT",
    "ServiceConfig",
    "VisionModelConfig",
    "load_model_config",
    "load_service_config",
    "resolve_path",
]
