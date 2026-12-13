"""多 prompt × 多 decode 步的 logits 对拍矩阵（恒等 vs 注入）。

用途：把「1 条 prompt × 8 步」的抽样证据扩成矩阵证据，回答"注入是否只在某一句话上
偶然无感"。每个 prompt 跑两次独立引擎（恒等 / 带 `--steer-json`），复用
`cx_calib.probe_runner.run_logits` 与 `cx_calib.jobs.diff_logits`，输出：

    {"prompts":[{name, text, rows, summary}], "summary":{...}}

用法::

    python tools/logits_diff_matrix.py --n 16 --out data/reports/logits_matrix_serene.json \
        --steer-line data/generated/directions/serene_20261205193635/steer_line_layer31_serene.txt

默认读 `configs/calibration_service.yaml` 的 `engine_exe` / `engine_args`（WSL 启动器与
模型路径都在里面），tokenizer 用 `data/models/tokenizer_qwen36`。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cx_calib import probe_runner  # noqa: E402
from cx_calib.config import load_config  # noqa: E402
from cx_calib.jobs import diff_logits  # noqa: E402
from cx_steer.profiles import get_profile  # noqa: E402

#: 默认 prompt 集（中英混合、长短不一；覆盖叙事/问答/指令/代码）
DEFAULT_PROMPTS: tuple[tuple[str, str], ...] = (
    ("p0", "用一句话介绍你自己。"),
    ("p1", "把这句话翻译成英文：今天天气很好，我们出去走走吧。"),
    ("p2", "列出三种让房间安静下来的方法，每条不超过 15 个字。"),
    ("p3", "Write a two-sentence story about a lighthouse at dawn."),
    ("p4", "解释一下什么是残差流（residual stream），用初学者能听懂的话。"),
    ("p5", "Given the list [3, 1, 4, 1, 5], write a short Python snippet that sorts it."),
    ("p6", "如果要安慰一个刚失败的朋友，你会先说哪一句话？"),
    ("p7", "Summarize the main trade-off between latency and throughput in one sentence."),
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="多 prompt × 多步 logits 对拍矩阵")
    parser.add_argument("--config", default="configs/calibration_service.yaml")
    parser.add_argument("--engine-exe", default=None, help="覆盖配置里的引擎路径")
    parser.add_argument(
        "--engine-args", nargs="*", default=None, help="覆盖配置里的引擎参数（空格分隔）"
    )
    parser.add_argument(
        "--steer-line",
        default="data/generated/directions/serene_20261205193635/steer_line_layer31_serene.txt",
        help="单行 STEER 文件（同目录需有 steer_vectors.json）",
    )
    parser.add_argument("--tokenizer", default="data/models/tokenizer_qwen36")
    parser.add_argument("--model-key", default="qwen3.6-35b-a3b")
    parser.add_argument("--n", type=int, default=16, help="decode 步数")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条 prompt（0=全部）")
    parser.add_argument("--prompts", default=None, help="JSON 文件：[{name,text},...]")
    parser.add_argument("--out", default="data/reports/logits_matrix_serene.json")
    parser.add_argument("--timeout-s", type=float, default=600.0)
    return parser


def _load_prompts(path: str | None, limit: int) -> list[tuple[str, str]]:
    if path:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        prompts = [(str(row["name"]), str(row["text"])) for row in raw]
    else:
        prompts = list(DEFAULT_PROMPTS)
    return prompts[:limit] if limit > 0 else prompts


async def run(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config(args.config)
    engine_exe = args.engine_exe or config.engine_exe
    engine_args = list(args.engine_args) if args.engine_args else list(config.engine_args)
    # 固定专家槽位：identity 与 steered 是两次独立进程，固定槽位避免换槽污染逐位比较
    if "--fixed-experts" not in engine_args:
        engine_args.append("--fixed-experts")
    steer_line = Path(args.steer_line)
    if not steer_line.is_file():
        print(f"steer 文件不存在: {steer_line}", file=sys.stderr)
        return 2
    tokenizer = Path(args.tokenizer)
    if not tokenizer.is_dir():
        print(f"tokenizer 目录不存在: {tokenizer}", file=sys.stderr)
        return 2
    prompts = _load_prompts(args.prompts, args.limit)
    profile = get_profile(args.model_key)
    work = ROOT / "data/generated/logits_matrix"
    work.mkdir(parents=True, exist_ok=True)

    encoded = probe_runner.encode_samples(
        [text for _, text in prompts], [], tokenizer
    )
    rows_out: list[dict[str, Any]] = []
    started = time.time()
    for (name, text), (_, ids) in zip(prompts, encoded):
        base = work / f"{name}_identity.bin"
        steered = work / f"{name}_steered.bin"
        await probe_runner.run_logits(
            engine_exe, engine_args, ids, args.n, base, None, timeout_s=args.timeout_s
        )
        await probe_runner.run_logits(
            engine_exe, engine_args, ids, args.n, steered, steer_line,
            timeout_s=args.timeout_s,
        )
        diff = diff_logits(
            base.read_bytes(), steered.read_bytes(),
            vocab=int(profile.vocab_size), steps=int(args.n),
        )
        rows_out.append(
            {"name": name, "text": text, "tokens": len(ids), "rows": diff["rows"],
             "summary": diff["summary"]}
        )
        print(
            f"[{name}] tokens={len(ids)} KL={diff['summary']['max_kl_decode']:.3e} "
            f"max|d|={diff['summary']['max_abs_dlogit_decode']:.4f} "
            f"flips={diff['summary']['top1_flips']}",
            flush=True,
        )

    summary = {
        "prompts": len(rows_out),
        "steps": int(args.n),
        "max_kl": max((r["summary"]["max_kl_decode"] for r in rows_out), default=0.0),
        "max_js": max((r["summary"]["max_js_decode"] for r in rows_out), default=0.0),
        "max_abs_dlogit": max(
            (r["summary"]["max_abs_dlogit_decode"] for r in rows_out), default=0.0
        ),
        "total_top1_flips": sum(r["summary"]["top1_flips"] for r in rows_out),
        "pos0_all_bitwise_identical": all(
            r["summary"]["pos0_bitwise_identical"] for r in rows_out
        ),
        "elapsed_s": round(time.time() - started, 1),
    }
    doc = {
        "schema_version": 1,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "engine": str(engine_exe),
        "engine_args": [str(a) for a in engine_args],
        "steer_line": str(steer_line),
        "tokenizer": str(tokenizer),
        "n": int(args.n),
        "prompts": rows_out,
        "summary": summary,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("saved", out, json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
