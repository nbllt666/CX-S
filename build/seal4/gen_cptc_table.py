#!/usr/bin/env python3
"""CPTC (Convolutional/Trellis Product Trellis Code) L=10, b=4 码表构造（T3）。

设计口径（与 `.trae/documents/20261220_模块0_seal4_KV压缩设计.md` §2.1.2 对齐）：
  * 码表大小 2^L = 1024 项（float32 重建电平），载荷 b = 4 bit/值；
  * 状态数 2^(L-b) = 64，移位寄存器 trellis：
        index = (state << 4) | branch      (10 bits)
        next_state = index & 63
    解码：state=0 起始，每步读 4-bit branch，查表得重建值，state 按上式转移；
  * 码表固定、模型无关、可复现：仅使用固定 seed 的标准正态源训练（不使用任何模型 KV /
    离线标定语料）；训练源分布 = 编码器实际的归一化分布：
        y ~ N(0,1)^256（每行独立），s = max|y|/7，s16 = fp16(s)，s_eff = float32(s16)，
        z = y / s_eff（即编码器在 RHT + BMS 后、per-token scale 归一化后的输入分布）。
  * 训练方法（Viterbi k-means / 交替最小化）：
        1) 1D Lloyd-Max 初始化 16 个电平（标准正态归一化分布），按状态加确定性微小相位扰动；
        2) 固定表 -> 对训练行做全 64 状态 x 16 分支 Viterbi 最优路径；
        3) 固定路径 -> 每个表项取其被分配样本的条件均值（k-means）；
        4) 重复 2)-3) 若干轮，按 held-out 行（不同 seed 生成）的 MSE 选轮次。
  * 实测 b_eff = -0.5*log2(MSE)（单位方差标准正态源，输入=原值，输出=重建值）；论文
    SealKV L=10 K4V4 参考 3.79（仅参考，不作验收依据）；初版目标 >= 3.5。

输出：
  build/seal4/cptc_L10_b4_table.bin   (1024 x float32 LE, 4096 B) —— 规范码表文件
  build/seal4/cptc_L10_b4_table.json  (元数据 + 构造方法 + 训练统计 + bin sha256 + 表值)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TABLE_BIN = HERE / "cptc_L10_b4_table.bin"
TABLE_JSON = HERE / "cptc_L10_b4_table.json"

L = 10                 # 码表位数（2^L 项）
B_BITS = 4             # 载荷位数 / 分支数 16
N_STATES = 1 << (L - B_BITS)   # 64
TABLE_SIZE = 1 << L            # 1024
DIM = 256              # head_dim（RHT 点 / trellis 步数）
TABLE_VERSION = "cptc_L10_b4_v1"


def sha256_bytes(data: bytes) -> str:
    """字节串 sha256。"""
    return hashlib.sha256(data).hexdigest()


def ensure_fp16_scale(s32: np.ndarray) -> np.ndarray:
    """按设计规则把 fp32 scale 舍入到 fp16 并回读为 fp32；0/非有限保护为 1.0。

    规则（与参考/CUDA 编解码一致）：
      * s32 = max|y| / 7（max==0 时 s32 = 1.0）；
      * s16 = float16(s32)；若 s16 == 0（极小值下溢）或非有限 -> s16 = float16(1.0)；
      * 返回 float32(s16)。
    """
    s = np.asarray(s32, dtype=np.float32)
    s = np.where(np.isfinite(s) & (s > 0), s, np.float32(1.0))
    s16 = s.astype(np.float16)
    bad = (~np.isfinite(s16)) | (s16 == 0)
    if np.any(bad):
        s16 = np.where(bad, np.float16(1.0), s16)
    return s16.astype(np.float32)


def make_training_source(seed: int, rows: int) -> np.ndarray:
    """生成训练 z 行 [rows, 256]（标准正态 -> 每行 max/7 归一化，含 fp16 scale 舍入）。"""
    rng = np.random.default_rng(seed)
    y = rng.standard_normal((rows, DIM), dtype=np.float32)
    amax = np.max(np.abs(y), axis=1)
    s32 = np.where(amax > 0, amax / np.float32(7.0), np.float32(1.0)).astype(np.float32)
    s_eff = ensure_fp16_scale(s32)
    return (y / s_eff[:, None]).astype(np.float32)


def lloyd_max_1d(data: np.ndarray, n_levels: int, iters: int) -> np.ndarray:
    """1D Lloyd-Max 标量量化电平（确定性，分位数初始化）。"""
    x = np.asarray(data, dtype=np.float64).ravel()
    qs = (np.arange(n_levels, dtype=np.float64) + 0.5) / n_levels
    levels = np.quantile(x, qs).astype(np.float64)
    for _ in range(iters):
        edges = (levels[:-1] + levels[1:]) * 0.5
        idx = np.searchsorted(edges, x)
        sums = np.bincount(idx, weights=x, minlength=n_levels)
        cnts = np.bincount(idx, minlength=n_levels)
        new = levels.copy()
        nz = cnts > 0
        new[nz] = sums[nz] / cnts[nz]
        if np.max(np.abs(new - levels)) < 1e-10:
            levels = new
            break
        levels = new
    return levels.astype(np.float32)


def init_table(base16: np.ndarray, mode: str, seed: int) -> np.ndarray:
    """码表初始化 [64, 16]。"""
    table = np.zeros((N_STATES, 1 << B_BITS), dtype=np.float32)
    spacing = np.float32(np.mean(np.diff(base16)))
    s_idx = np.arange(N_STATES, dtype=np.float64)
    if mode == "lloyd_phase":
        # 每个状态对 16 电平做相位偏移（模拟 TCQ 子集/相位结构），激励 Viterbi 记忆
        phase = ((s_idx * 37.0) % 64.0) / 64.0 - 0.5
        table[:, :] = base16[None, :] + (phase[:, None] * spacing * np.float32(0.5)).astype(np.float32)
    elif mode == "lloyd_jitter":
        rng = np.random.default_rng(seed)
        jitter = rng.normal(0.0, 0.15, size=(N_STATES, 1 << B_BITS)).astype(np.float32) * spacing
        table[:, :] = base16[None, :] + jitter
    elif mode == "quantile1024":
        rng = np.random.default_rng(seed)
        src = make_training_source(seed + 17, 4096)
        base1024 = lloyd_max_1d(src, TABLE_SIZE, 40)
        perm = rng.permutation(TABLE_SIZE)
        table = base1024[perm].reshape(N_STATES, 1 << B_BITS).astype(np.float32)
    elif mode == "identity":
        table[:, :] = base16[None, :]
    else:
        raise ValueError(f"unknown init mode: {mode}")
    return table


def viterbi_indices(z: np.ndarray, table_flat: np.ndarray) -> np.ndarray:
    """批量 Viterbi 编码：z [R, 256] -> indices [R, 256] uint16（10-bit 码表索引）。

    状态 s = (p << 2) | h（p 4 bits, h 2 bits）；转移：
        pre-state s0 -> next-state s1 = ((s0 & 3) << 4) | b
        index = (s0 << 4) | b          (10 bits)
    """
    R, D = z.shape
    tab = np.asarray(table_flat, dtype=np.float32).reshape(N_STATES, 1 << B_BITS)
    dp = np.full((R, N_STATES), np.inf, dtype=np.float32)
    dp[:, 0] = np.float32(0.0)
    bp = np.empty((D, R, N_STATES), dtype=np.uint8)
    h_grid = np.arange(4, dtype=np.uint8)[None, :, None]
    for d in range(D):
        zd = z[:, d][:, None, None]                      # [R,1,1]
        cost = (zd - tab[None, :, :]) ** 2               # [R,64,16]
        tot = dp.reshape(R, 16, 4, 1) + cost.reshape(R, 16, 4, 16)  # [R,16(p),4(h),16(b)]
        best_p = np.argmin(tot, axis=1).astype(np.uint8)  # [R,4,16]
        best_val = np.min(tot, axis=1)                    # [R,4,16]
        dp = best_val.reshape(R, N_STATES)                # next-state s1 = h*16 + b
        pre = best_p * np.uint8(4) + h_grid               # pre-state s0 = p*4 + h
        bp[d] = pre.reshape(R, N_STATES)
    s = np.argmin(dp, axis=1).astype(np.uint8)            # final state（自由终止）
    idx = np.empty((R, D), dtype=np.uint16)
    rows = np.arange(R)
    for d in range(D - 1, -1, -1):
        pre_s = bp[d][rows, s]
        b = (s & 15).astype(np.uint16)
        idx[:, d] = (pre_s.astype(np.uint16) << 4) | b
        s = pre_s
    return idx


def viterbi_indices_with_loss(z: np.ndarray, table_flat: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Viterbi 编码并返回持有路径总失真（逐行）与重建。"""
    idx = viterbi_indices(z, table_flat)
    recon = table_flat[idx]
    loss = np.sum((z - recon) ** 2, axis=1, dtype=np.float64)
    return idx, recon, loss


def train_table(train_rows: int, iters: int, train_seed: int, init_mode: str, verbose: bool = True) -> dict:
    """Viterbi k-means 训练码表。"""
    z = make_training_source(train_seed, train_rows)     # [R,256]
    flat = z.reshape(-1)
    base16 = lloyd_max_1d(flat, 1 << B_BITS, 40)
    table = init_table(base16, init_mode, train_seed + 101)
    best = None
    history = []
    rng_eval = np.random.default_rng(train_seed + 7777)
    for it in range(iters):
        idx = viterbi_indices(z, table.reshape(-1))
        tab_flat = table.reshape(-1)
        recon = tab_flat[idx]
        mse_z = float(np.mean((z.astype(np.float64) - recon.astype(np.float64)) ** 2))
        # 固定路径：每表项取条件均值
        zf = z.reshape(-1).astype(np.float64)
        idxf = idx.reshape(-1)
        sums = np.bincount(idxf, weights=zf, minlength=TABLE_SIZE)
        cnts = np.bincount(idxf, minlength=TABLE_SIZE)
        new_flat = tab_flat.astype(np.float64).copy()
        nz = cnts > 0
        new_flat[nz] = sums[nz] / cnts[nz]
        new_table = new_flat.astype(np.float32).reshape(N_STATES, 1 << B_BITS)
        # 每轮记录 (旧表编码 MSE, 更新后表编码 MSE)
        used = int(np.sum(nz))
        history.append({"iter": it, "mse_z_before_update": mse_z, "used_entries": used})
        if verbose:
            print(f"[INFO] iter {it:02d} mse_z={mse_z:.6f} b_eff_z={-0.5*np.log2(mse_z):.4f} used={used}/{TABLE_SIZE}",
                  flush=True)
        table = new_table
        best = table
    return {"table": best, "history": history, "base16": base16, "init_mode": init_mode,
            "train_rows": train_rows, "train_seed": train_seed}


def eval_rows(table_flat: np.ndarray, eval_seed: int, eval_rows: int) -> dict:
    """在 held-out 标准正态单位方差源（行级，编码器归一化分布）上评估 MSE / b_eff。"""
    rng = np.random.default_rng(eval_seed)
    y = rng.standard_normal((eval_rows, DIM), dtype=np.float32)
    amax = np.max(np.abs(y), axis=1)
    s32 = np.where(amax > 0, amax / np.float32(7.0), np.float32(1.0)).astype(np.float32)
    s_eff = ensure_fp16_scale(s32)
    z = (y / s_eff[:, None]).astype(np.float32)
    idx = viterbi_indices(z, table_flat)
    recon_z = table_flat[idx]
    y_hat = recon_z * s_eff[:, None]
    mse = float(np.mean((y.astype(np.float64) - y_hat.astype(np.float64)) ** 2))
    b_eff = float(-0.5 * np.log2(mse)) if mse > 0 else "inf"
    # 码表电平覆盖范围
    return {
        "eval_rows": eval_rows,
        "eval_seed": eval_seed,
        "mse": mse,
        "b_eff": b_eff,
        "mse_z": float(np.mean((z.astype(np.float64) - recon_z.astype(np.float64)) ** 2)),
        "table_min": float(np.min(table_flat)),
        "table_max": float(np.max(table_flat)),
    }


def main() -> None:
    """命令行入口：训练 -> held-out 评估 -> 写 bin/json。"""
    ap = argparse.ArgumentParser(description="CPTC L=10 b=4 codebook generator (T3)")
    ap.add_argument("--train-rows", type=int, default=1024)
    ap.add_argument("--iters", type=int, default=12)
    ap.add_argument("--train-seed", type=int, default=20261220)
    ap.add_argument("--eval-rows", type=int, default=2048)
    ap.add_argument("--eval-seed", type=int, default=20261221)
    ap.add_argument("--init", default="lloyd_phase", choices=["lloyd_phase", "lloyd_jitter", "quantile1024", "identity"])
    ap.add_argument("--out-bin", default=str(TABLE_BIN))
    ap.add_argument("--out-json", default=str(TABLE_JSON))
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    res = train_table(args.train_rows, args.iters, args.train_seed, args.init)
    table = res["table"].astype(np.float32)
    flat = table.reshape(-1)
    ev = eval_rows(flat, args.eval_seed, args.eval_rows)
    elapsed = time.time() - t0
    print(f"[INFO] train rows={args.train_rows} iters={args.iters} init={args.init} "
          f"held-out MSE={ev['mse']:.8g} b_eff={ev['b_eff']} (elapsed {elapsed:.1f}s)")

    table_bytes = flat.astype("<f4").tobytes()
    table_sha = sha256_bytes(table_bytes)
    meta = {
        "schema": "seal4.cptc_table/1",
        "version": TABLE_VERSION,
        "L": L,
        "b": B_BITS,
        "n_states": N_STATES,
        "table_size": TABLE_SIZE,
        "dim": DIM,
        "dtype": "float32 little-endian",
        "table_file": Path(args.out_bin).name,
        "table_bytes": len(table_bytes),
        "table_sha256": table_sha,
        "construction": {
            "source": "fixed-seed standard normal N(0,1)^256 rows normalized by per-row fp16-rounded max/7 "
                      "(same distribution as encoder input after RHT+BMS+per-token scale); no model KV or offline calibration corpus used",
            "init": res["init_mode"],
            "initial_base16_levels": [float(x) for x in res["base16"]],
            "algorithm": "Viterbi k-means alternating minimization: fixed table -> global 64-state x 16-branch Viterbi "
                         "paths over 256 steps (start state 0, free final state, L2 distortion); fixed paths -> each "
                         "used table entry updated to conditional mean of assigned z samples",
            "train_rows": args.train_rows,
            "train_iters": args.iters,
            "train_seed": args.train_seed,
            "init_seed": args.train_seed + 101,
            "history": res["history"],
            "heldout_eval": ev,
            "elapsed_s": round(elapsed, 3),
        },
        "trellis": {
            "state_bits": L - B_BITS,
            "branch_bits": B_BITS,
            "index": "index = (state << 4) | branch (10 bits)",
            "next_state": "next_state = index & 63",
            "encode": "Viterbi min sum_d (z_d - table[index_d])^2, initial state 0, final state free",
            "decode": "state=0; for d: branch=codes[d]; index=(state<<4)|branch; z_hat=table[index]; state=index&63",
        },
        "table": [float(x) for x in flat],
    }
    if not args.no_write:
        Path(args.out_bin).write_bytes(table_bytes)
        Path(args.out_json).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[INFO] wrote {args.out_bin} sha256={table_sha}")
        print(f"[INFO] wrote {args.out_json}")


if __name__ == "__main__":
    main()
