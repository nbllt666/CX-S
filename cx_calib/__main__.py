"""标定服务入口：`python -m cx_calib --config configs/calibration_service.yaml [--host H] [--port P]`。

启动流程：
1. 装载配置（`load_config`，路径相对仓库根解析）；
2. `--host` / `--port` 覆盖监听地址；
3. `create_app(config)`：注册表损坏 → 打印恢复提示并以退出码 3 拒绝启动；
4. 打印启动摘要（端口 / 方向目录 / 推理地址）；
5. `uvicorn.run` 常驻。
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from datetime import datetime
from typing import Sequence

from .app import create_app
from .config import DEFAULT_CONFIG, load_config
from .registry import RegistryCorrupt

#: 退出码：配置错误 / 注册表损坏 / 运行失败
EXIT_CONFIG = 2
EXIT_REGISTRY = 3
EXIT_RUNTIME = 1


def build_parser() -> argparse.ArgumentParser:
    """命令行参数（与 spec 的冷启动自检命令一致）。"""
    parser = argparse.ArgumentParser(
        prog="cx_calib",
        description="自定义方向标定服务（FastAPI，默认 127.0.0.1:8090）",
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG),
        help=f"服务配置文件（默认 {DEFAULT_CONFIG}）",
    )
    parser.add_argument("--host", default=None, help="监听地址（覆盖配置）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（覆盖配置）")
    parser.add_argument("--log-level", default=None, help="uvicorn 日志级别")
    return parser


def _log(level: str, message: str) -> None:
    """终端输出：`[时间戳] [级别] 内容`。"""
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [{level}] {message}", flush=True)


def main(argv: Sequence[str] | None = None) -> int:
    """入口：返回进程退出码（0 正常退出）。"""
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
    except (FileNotFoundError, ValueError) as exc:
        _log("ERROR", f"配置错误: {exc}")
        return EXIT_CONFIG

    if args.host or args.port:
        config = replace(
            config,
            host=args.host or config.host,
            port=int(args.port or config.port),
        )

    try:
        app = create_app(config)
    except RegistryCorrupt as exc:
        _log("ERROR", f"注册表损坏，拒绝启动: {exc}")
        return EXIT_REGISTRY

    _log(
        "INFO",
        f"启动 cx_calib: 端口={config.port} 方向目录={config.directions_dir} "
        f"推理地址={config.inference_base_url} max_jobs={config.max_jobs}",
    )
    try:
        import uvicorn

        uvicorn.run(
            app,
            host=config.host,
            port=int(config.port),
            log_level=args.log_level or "info",
        )
    except Exception as exc:                              # noqa: BLE001 - CLI 出口
        _log("ERROR", f"启动/运行失败: {exc}")
        return EXIT_RUNTIME
    return 0


if __name__ == "__main__":
    sys.exit(main())
