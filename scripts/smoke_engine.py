"""引擎冒烟：真实启动 Strata 引擎并完成一次 chat（可带 steer）。

用法：
    python scripts/smoke_engine.py --model qwen36 --prompt "你好，用一句话介绍你自己" --max-new 24
    python scripts/smoke_engine.py --model qwen4  --steer data/generated/demo --max-new 16

说明：
- 走 `cx_serve` 的正式链路（配置 → StrataBackend → 行协议），不绕过契约；
- 需要 data/models 下权重已就绪；
- 失败非零退出，便于 verify_all 判定。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cx_serve.backends.strata import StrataBackend  # noqa: E402
from cx_serve.config import load_model_config, load_service_config  # noqa: E402
from cx_serve.types import ChatMessage, GenRequest  # noqa: E402


async def run(args: argparse.Namespace) -> int:
    service = load_service_config(ROOT / "configs" / "service.yaml")
    if args.model_config:
        model_config = load_model_config(Path(args.model_config))
    else:
        model_config = load_model_config(ROOT / "configs" / "models" / f"{args.model}.yaml")
    backend = StrataBackend(model_config, service)
    await backend.start()
    try:
        status = await backend.health()
        print(f"[engine] {status.state} model={status.model} pid={status.pid}", flush=True)
        req = GenRequest(
            model=model_config.tag,
            messages=[ChatMessage(role="user", content=args.prompt)],
            max_tokens=args.max_new,
            temperature=args.temperature,
            request_id=1,
        )
        result = await backend.chat(req)
        print("[text]", result.text, flush=True)
        print("[timings]", json.dumps(result.timings.__dict__, ensure_ascii=False), flush=True)
        print("[steer_ack]", json.dumps(result.steer_ack, ensure_ascii=False), flush=True)
        return 0
    finally:
        await backend.stop()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Strata 引擎冒烟（真实权重）")
    ap.add_argument("--model", default="qwen36", choices=["qwen4", "qwen36"])
    ap.add_argument("--model-config", default=None, help="模型档文件（覆盖 --model）")
    ap.add_argument("--prompt", default="你好，用一句话介绍你自己。")
    ap.add_argument("--max-new", type=int, default=16)
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--steer", default=None, help="steer 产物目录（当前脚本仅透传，占位）")
    args = ap.parse_args(argv)
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
