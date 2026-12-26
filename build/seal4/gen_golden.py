#!/usr/bin/env python3
"""T1 合成标准正态黄金数据（固定 seed、尺寸、dtype、sha256、规则落盘）。

规则（v1）：
  - numpy.random.default_rng(20261220)（PCG64）；先抽 K 再抽 V，各 shape (4, 128, 2, 256) = 262144 个 float32；
  - 文件为该 generator 的 standard_normal(shape, dtype=np.float32)；
  - 另存 float16（RNE，numpy astype）与 bf16 原始位型（float32 -> bf16 RNE：u = bits,
    return ((u + 0x7FFF + ((u >> 16) & 1)) >> 16).astype(uint16)），供 T2/T3 离线测试；
  - C 顺序、小端；npy 文件 sha256 记入 manifest.json 与 rules.json。

输出目录：data/generated/seal4/golden/
"""
from __future__ import annotations

import hashlib
import json
import platform
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "generated" / "seal4" / "golden"
SEED = 20261220
SHAPE = (4, 128, 2, 256)   # [layer, token, kv_head, head_dim]（4 层 = dump 所选层数；HKV=2, HD=256）


def log(msg: str) -> None:
    """带时间戳日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def sha256_file(p: Path) -> str:
    """文件 sha256。"""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def f32_to_bf16_bits(x: np.ndarray) -> np.ndarray:
    """float32 -> bf16 原始位型（round-to-nearest-even）。"""
    u = np.ascontiguousarray(x, dtype=np.float32).view(np.uint32)
    bias = np.uint32(0x7FFF) + ((u >> np.uint32(16)) & np.uint32(1))
    return ((u + bias) >> np.uint32(16)).astype(np.uint16)


def main() -> None:
    """生成并落盘。"""
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    k32 = rng.standard_normal(SHAPE, dtype=np.float32)
    v32 = rng.standard_normal(SHAPE, dtype=np.float32)
    k16 = k32.astype(np.float16)
    v16 = v32.astype(np.float16)
    kbf = f32_to_bf16_bits(k32)
    vbf = f32_to_bf16_bits(v32)
    arrays = {
        "gauss_k_f32.npy": k32,
        "gauss_v_f32.npy": v32,
        "gauss_k_f16.npy": k16,
        "gauss_v_f16.npy": v16,
        "gauss_k_bf16_bits.npy": kbf,
        "gauss_v_bf16_bits.npy": vbf,
    }
    files = {}
    for name, arr in arrays.items():
        p = OUT / name
        np.save(p, arr, allow_pickle=False)
        files[name] = {
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
            "shape": list(arr.shape),
            "dtype": str(arr.dtype),
        }
        log(f"{name}: shape={arr.shape} dtype={arr.dtype} bytes={p.stat().st_size} sha={files[name]['sha256'][:16]}…")

    rules = {
        "version": 1,
        "seed": SEED,
        "rng": "numpy.random.Generator(PCG64) via numpy.random.default_rng(seed)",
        "draw_order": ["K: standard_normal(shape, dtype=float32)", "V: standard_normal(shape, dtype=float32)"],
        "shape": list(SHAPE),
        "shape_axes": ["layer", "token", "kv_head", "head_dim"],
        "order": "C",
        "endian": "little",
        "derived_dtypes": {
            "float16": "numpy float32 -> float16 (RNE) astype",
            "bf16_bits": "uint16: float32 bits u -> ((u + 0x7FFF + ((u>>16)&1)) >> 16)",
        },
        "unit_variance_source": True,
        "note": "b_eff = -0.5*log2(MSE) 仅在单位方差源（本数据集）上有直接比特语义；真实 KV 不套用该解释。",
    }
    (OUT / "rules.json").write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")

    stats = {
        "k_f32_mean": float(k32.mean(dtype=np.float64)),
        "k_f32_std": float(k32.std(dtype=np.float64)),
        "v_f32_mean": float(v32.mean(dtype=np.float64)),
        "v_f32_std": float(v32.std(dtype=np.float64)),
        "k_f16_vs_f32_mse": float(np.mean((k16.astype(np.float32) - k32) ** 2, dtype=np.float64)),
        "v_f16_vs_f32_mse": float(np.mean((v16.astype(np.float32) - v32) ** 2, dtype=np.float64)),
    }
    manifest = {
        "schema": "seal4.golden/1",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "script": "build/seal4/gen_golden.py",
        "script_sha256": sha256_file(Path(__file__)),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "rules": rules,
        "stats": stats,
        "files": files,
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"stats: {json.dumps(stats)}")
    log(f"写入 {OUT / 'manifest.json'}")


if __name__ == "__main__":
    main()
