"""服务入口：`python -m cx_serve --config configs/service.yaml --model qwen4|qwen36`。

职责（只做装配，不做业务）：
1. 装载配置：`cx_serve.config`（`ServiceConfig` / `ModelConfig`，路径相对仓库根解析）；
2. 模型档案：`--model qwen4|qwen36` → `configs/models/*.yaml` → `cx_steer` `ModelProfile`；
3. 后端：默认 `StrataBackend`（`ModelConfig.backend`），`--backend vllm` → `VLLMBackend`；
4. steer 编排：读 `cx_steer` 产物目录（pairs / calib / compat / presets），缺失即显式告警
   （steer 请求返回 500 `steering_unavailable`，不静默假装注入）；
5. 视觉编码器：按模型档 `vision:` 段构造 `ImageEncoder` 注入 strata 后端；缺段/关闭 →
   不装配（带图请求 503 `main_visual_unavailable`，fail-closed）；
6. `backend.start()` + 编码器预热 → `uvicorn` serve → 编码器 `stop()` → `backend.stop()`。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any, Sequence

from cx_steer.errors import ContractError
from cx_steer.profiles import get_profile, resolve_profile
from cx_steer.types import ModelProfile

from .app import create_app
from .config import (
    DEFAULT_SERVICE_CONFIG,
    REPO_ROOT,
    ModelConfig,
    ServiceConfig,
    load_model_config,
    load_service_config,
    resolve_path,
)
from .steering import SteeringOrchestrator

#: `--model` 简写 → 模型档文件（相对仓库根）
MODEL_FILES: dict[str, str] = {
    "qwen4": "configs/models/qwen4.yaml",
    "qwen4:35a3b": "configs/models/qwen4.yaml",
    "qwen4-35b-a3b": "configs/models/qwen4.yaml",
    "qwen36": "configs/models/qwen36.yaml",
    "qwen3.6": "configs/models/qwen36.yaml",
    "qwen3.6:35a3b": "configs/models/qwen36.yaml",
    "qwen3.6-35b-a3b": "configs/models/qwen36.yaml",
}

#: 默认 steer 产物目录（相对仓库根；`--steer-dir` / `CX_SERVE_STEER_DIR` 可覆盖）
DEFAULT_STEER_DIRS: dict[str, str] = {
    "qwen4-35b-a3b": "data/generated/demo",
    "qwen3.6-35b-a3b": "data/generated/demo_qwen36",
}

#: vLLM 骨架的远端地址（`ServiceConfig` 无该段，用环境变量注入）
ENV_VLLM_BASE_URL = "CX_SERVE_VLLM_BASE_URL"
ENV_VLLM_API_KEY = "CX_SERVE_VLLM_API_KEY"
ENV_STEER_DIR = "CX_SERVE_STEER_DIR"
ENV_PRESETS = "CX_SERVE_PRESETS"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cx_serve",
        description="CX-S 独立推理服务（OpenAI 兼容 + steer 注入）",
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_SERVICE_CONFIG),
        help=f"服务配置文件（默认 {DEFAULT_SERVICE_CONFIG}）",
    )
    parser.add_argument(
        "--model",
        default=None,
        help=f"模型档简写（{sorted(MODEL_FILES)}；默认取配置的 model_config_path）",
    )
    parser.add_argument(
        "--model-config", default=None, help="模型档文件（覆盖 --model 与配置）"
    )
    parser.add_argument(
        "--backend",
        default=None,
        choices=("strata", "vllm"),
        help="推理后端（默认取模型档 backend 字段）",
    )
    parser.add_argument("--host", default=None, help="监听地址（覆盖配置）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（覆盖配置）")
    parser.add_argument("--log-level", default=None, help="uvicorn 日志级别")
    parser.add_argument(
        "--steer-dir",
        default=None,
        help="cx_steer 产物目录（pairs/calib/compat[/presets].json）",
    )
    parser.add_argument("--presets", default=None, help="预设表文件（presets[] + agents[]）")
    parser.add_argument(
        "--coeffs",
        default=None,
        help="本机联调用静态系数文件（decider 不在环时的替代；生产不传）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        service = load_service_config(args.config)
        model_config = load_model_config(_model_config_path(args, service))
        profile = resolve_model_profile(model_config.tag)
        backend_name = str(args.backend or model_config.backend)
        # 单一真相源：仅当显式给 `--steer-dir` / `CX_SERVE_STEER_DIR` 时，才把引擎参数
        # `--steer-vectors` 对齐到同一目录；未显式指定则沿用 yaml 里已激活的值
        explicit_steer = args.steer_dir or os.environ.get(ENV_STEER_DIR)
        _align_steer_vectors(
            model_config, _steer_dir(profile, args) if explicit_steer else None
        )
        encoder = build_vision_encoder(model_config)
        backend = build_backend(backend_name, model_config, service, encoder)
        orchestrator = build_orchestrator(profile, service, args)
        app = create_app(service, model_config, backend, orchestrator)
    except (ContractError, FileNotFoundError, ValueError) as exc:
        print(f"[cx_serve] 配置错误: {exc}", file=sys.stderr)
        return 2

    host = args.host or service.host
    port = int(args.port or service.port)
    log_level = args.log_level or "info"
    try:
        return asyncio.run(
            _serve(app, backend, encoder, host=host, port=port, log_level=log_level)
        )
    except Exception as exc:                              # noqa: BLE001 - CLI 出口
        print(f"[cx_serve] 启动/运行失败: {exc}", file=sys.stderr)
        return 1


async def _serve(
    app: Any, backend: Any, encoder: Any = None, *, host: str, port: int, log_level: str
) -> int:
    """起引擎 → 预热视觉编码器（失败只告警）→ serve → 收编码器 → 停引擎。"""
    import uvicorn

    await backend.start()
    if encoder is not None:
        await encoder.start()
    try:
        server = uvicorn.Server(
            uvicorn.Config(app, host=host, port=port, log_level=log_level)
        )
        await server.serve()
    finally:
        if encoder is not None:
            await encoder.stop()
        await backend.stop()
    return 0


# --------------------------------------------------------------------------
# 装配
# --------------------------------------------------------------------------
def _model_config_path(args: argparse.Namespace, service: ServiceConfig) -> Path:
    """`--model-config` > `--model` > 服务配置的 `model_config_path`。"""
    if args.model_config:
        return resolve_path(args.model_config)
    if args.model:
        path = resolve_path(MODEL_FILES.get(str(args.model), str(args.model)))
        if not path.is_file():
            raise ContractError(
                f"未知模型档 {args.model!r}（可用 {sorted(MODEL_FILES)} 或 .yaml 路径）",
                code="unknown_model",
            )
        return path
    return service.model_config_path


def resolve_model_profile(tag: str) -> ModelProfile:
    """模型档 `tag`（`qwen4:35a3b`）→ `cx_steer` `ModelProfile`。"""
    try:
        return get_profile(tag)
    except KeyError:
        found = resolve_profile(tag)
        if found is None:
            raise ContractError(f"未知模型 tag {tag!r}", code="unknown_model") from None
        return found


def build_vision_encoder(model_config: ModelConfig) -> Any | None:
    """按模型档 `vision:` 段构造 `ImageEncoder`；缺段 / `enabled=false` → `None`。

    `None` 即「未装配视觉编码器」：`app._preflight_vision` 对带图请求返回 503
    `main_visual_unavailable`（fail-closed），**不会**静默降级成纯文本。
    """
    cfg = getattr(model_config, "vision", None)
    if cfg is None or not cfg.enabled:
        return None

    from .vision import DEFAULT_ENCODER_EXE, DEFAULT_MMPROJ, DEFAULT_WORKDIR, ImageEncoder
    from .vision import VisionConfig

    vision_cfg = VisionConfig(
        encoder_exe=cfg.encoder_path or DEFAULT_ENCODER_EXE,
        mmproj=cfg.mmproj_path or DEFAULT_MMPROJ,
        workdir=cfg.workdir or DEFAULT_WORKDIR,
        launcher=tuple(cfg.launcher),
        threads=int(cfg.threads),
        max_tokens=int(cfg.max_tokens),
        cache_ttl_s=float(cfg.ttl_s),
        images_per_request_max=int(cfg.max_images),
    )
    return ImageEncoder(vision_cfg)


def build_backend(
    backend_name: str,
    model_config: ModelConfig,
    service: ServiceConfig,
    vision_encoder: Any | None = None,
) -> Any:
    """构造后端：默认 Strata（行协议），`vllm` 走 OpenAI 兼容转发骨架。"""
    if backend_name == "vllm":
        from .backends.vllm import VLLMBackend

        return VLLMBackend(
            base_url=os.environ.get(ENV_VLLM_BASE_URL, "http://127.0.0.1:8000"),
            model=model_config.tag,
            api_key=os.environ.get(ENV_VLLM_API_KEY, ""),
            timeout_s=float(service.engine_timeout_s),
        )

    from .backends.strata import StrataBackend

    return StrataBackend(model_config, service, vision_encoder=vision_encoder)


def build_orchestrator(
    profile: ModelProfile, service: ServiceConfig, args: argparse.Namespace
) -> SteeringOrchestrator | None:
    """按 `cx_steer` 产物目录装配编排器；产物缺失 → None（steer 请求 500 明确报错）。"""
    steer_dir = _steer_dir(profile, args)
    if steer_dir is None:
        print(
            f"[cx_serve] 未找到 steer 产物目录（模型 {profile.model_tag}）："
            "steer 请求将返回 500 steering_unavailable",
            file=sys.stderr,
        )
        return None

    presets_path = _presets_path(steer_dir, args)
    missing = [
        name
        for name, path in (
            ("pairs.json", steer_dir / "pairs.json"),
            ("calib.json", steer_dir / "calib.json"),
            ("presets", presets_path),
        )
        if path is None or not path.is_file()
    ]
    if missing:
        print(
            f"[cx_serve] steer 产物 {steer_dir} 缺 {missing}："
            "steer 请求将返回 500 steering_unavailable",
            file=sys.stderr,
        )
        return None

    compat_path = steer_dir / "compat.json"
    coeffs = None
    if getattr(args, "coeffs", None):
        import json

        coeffs = json.loads(Path(args.coeffs).read_text(encoding="utf-8"))
    return SteeringOrchestrator.from_paths(
        profile,
        pairs_path=steer_dir / "pairs.json",
        calib_path=steer_dir / "calib.json",
        presets_doc=presets_path,
        compat_path=(compat_path if compat_path.is_file() else None),
        audit_path=service.audit_path,
        debug_mode=bool(service.debug_mode),
        coeffs=coeffs,
    )


def _steer_dir(profile: ModelProfile, args: argparse.Namespace) -> Path | None:
    raw = args.steer_dir or os.environ.get(ENV_STEER_DIR)
    if raw:
        return resolve_path(raw)
    default = DEFAULT_STEER_DIRS.get(profile.key)
    if default is None:
        return None
    path = resolve_path(default)
    return path if path.is_dir() else None


def _align_steer_vectors(model_config: ModelConfig, steer_dir: Path | None) -> None:
    """把引擎参数 `--steer-vectors` 对齐到 `--steer-dir/<steer_vectors.json>`。

    双真相源（yaml 的引擎参数 vs CLI 的编排器目录）在手工启动时容易错配；这里以
    `--steer-dir` 为准：参数缺失则补上，指向别处则改写并打印修正日志。
    """
    if steer_dir is None:
        return
    target = steer_dir / "steer_vectors.json"
    try:
        rel = target.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        rel = str(target)
    argv = list(getattr(model_config, "args", []) or [])
    if "--steer-vectors" in argv:
        index = argv.index("--steer-vectors")
        if index + 1 < len(argv) and argv[index + 1] == rel:
            return
        old = argv[index + 1] if index + 1 < len(argv) else ""
        if index + 1 < len(argv):
            argv[index + 1] = rel
        else:
            argv.append(rel)
        print(
            f"[cx_serve] --steer-vectors 对齐 --steer-dir：{old or '（缺值）'} → {rel}",
            file=sys.stderr,
        )
    else:
        argv.extend(["--steer-vectors", rel])
        print(f"[cx_serve] 补 --steer-vectors {rel}（按 --steer-dir）", file=sys.stderr)
    model_config.args = argv


def _presets_path(steer_dir: Path, args: argparse.Namespace) -> Path | None:
    raw = args.presets or os.environ.get(ENV_PRESETS)
    if raw:
        return resolve_path(raw)
    candidate = steer_dir / "presets.json"
    return candidate if candidate.is_file() else None


if __name__ == "__main__":
    raise SystemExit(main())
