#!/usr/bin/env python3
"""T7 GSQ 4-bit 小模型启动器（不修改 GSQ 仓库源码）。

做两件事：
1. 向 `src.data.dataset` 注入 `c4_slices` 数据集函数，读取 T6 准备的确定性 c4 切片
   （/root/quant/data/processed/c4_calib_32x512.json / c4_val_8x512.json / c4_gptq_16x512.json）；
2. 以 `__main__` 方式运行 /root/quant/GSQ/main.py（等价 `python main.py --config ...`）。
"""
from __future__ import annotations

import argparse
import json
import os
import runpy
import sys
from pathlib import Path

import torch
from torch.utils.data import DataLoader

PROCESSED = Path("/root/quant/data/processed")


def _load_chunks(name: str) -> list[torch.Tensor]:
    path = PROCESSED / name
    with path.open("r", encoding="utf-8") as fh:
        obj = json.load(fh)
    return [torch.tensor(ids, dtype=torch.long) for ids in obj["samples"]]


def c4_slices(
    tokenizer,
    batch_size,
    train_samples,
    val_samples,
    gpt_samples,
    num_workers,
    max_length,
    **_kwargs,
):
    """返回 (train_loader, val_loader, gpt_loader)，样本来自 T6 确定性 c4 切片。"""
    train_all = _load_chunks("c4_calib_32x512.json")
    val_all = _load_chunks("c4_val_8x512.json")
    gpt_all = _load_chunks("c4_gptq_16x512.json")

    train_tokens = train_all[:train_samples]
    val_tokens = val_all[:val_samples]
    gpt_tokens = gpt_all[:gpt_samples]

    if len(train_tokens) < train_samples or len(val_tokens) < val_samples or len(gpt_tokens) < gpt_samples:
        raise ValueError(
            f"c4 slice too small: train {len(train_tokens)}/{train_samples}, "
            f"val {len(val_tokens)}/{val_samples}, gpt {len(gpt_tokens)}/{gpt_samples}"
        )
    if max_length != train_tokens[0].numel():
        raise ValueError(f"max_length={max_length} != slice length {train_tokens[0].numel()}")

    print(
        f"[c4_slices] train={len(train_tokens)} val={len(val_tokens)} gpt={len(gpt_tokens)} "
        f"len={max_length} batch_size={batch_size}",
        flush=True,
    )
    train_loader = DataLoader(train_tokens, batch_size=batch_size, shuffle=False, num_workers=num_workers)
    val_loader = DataLoader(val_tokens, batch_size=batch_size, shuffle=False, num_workers=num_workers)
    gpt_loader = DataLoader(gpt_tokens, batch_size=batch_size, shuffle=False, num_workers=num_workers)
    return train_loader, val_loader, gpt_loader


def main() -> int:
    parser = argparse.ArgumentParser(description="GSQ 4-bit small-model launcher with local c4 slices")
    parser.add_argument("--config", required=True, help="GSQ YAML config path")
    parser.add_argument("--gsq-repo", default="/root/quant/GSQ", help="GSQ clone root")
    args, rest = parser.parse_known_args()

    gsq_repo = Path(args.gsq_repo).resolve()
    if not (gsq_repo / "main.py").is_file():
        raise FileNotFoundError(f"GSQ main.py not found under {gsq_repo}")

    os.chdir(gsq_repo)
    sys.path.insert(0, str(gsq_repo))

    import src.data.dataset as dataset_mod

    dataset_mod.c4_slices = c4_slices

    sys.argv = [str(gsq_repo / "main.py"), "--config", str(Path(args.config).resolve())] + rest
    runpy.run_path(str(gsq_repo / "main.py"), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
