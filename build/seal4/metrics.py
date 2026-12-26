#!/usr/bin/env python3
"""seal4 指标框架（T1）：压缩率、K/V 重建 MSE/cosine、b_eff、注意力输出相对误差。

指标定义（固定，见 .trae/documents/20261220_模块0_seal4_KV压缩设计.md §2.6）：
  * 压缩率：compression_ratio = bytes_ref_per_token / bytes_impl_per_token（K+V 合计，含全部元数据）；
  * 重建：MSE = mean((x - x_hat)^2)，cosine = <x,x_hat>/(||x||*||x_hat||)（K、V 分开）；
  * b_eff = -0.5*log2(MSE)（仅标准正态单位方差源；MSE==0 时返回字符串 "inf"）；
  * 注意力输出相对误差（fp32 参考，因果掩码，GQA）：
      O[t,h] = sum_{p<=t} softmax_p(Q[t,h]·K[p,kvh]/sqrt(D)) V[p,kvh], kvh = h // (H/HKV)
      rel_err(t,h) = ||O - O_hat||_2 / max(||O||_2, eps)
    汇总 mean / p95 / max（全局、按层、按 head）。

子命令：
  selftest  -> data/reports/seal4/metrics_selftest.json（合成已知误差用例；复跑逐位一致）
  baseline  -> data/reports/seal4/metrics_baseline.json（真实 dump 的 fp16 基线 + q4_0 模拟参照锚点）

依赖：numpy（Windows /c/Python314/python.exe 或 WSL python 均可运行）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DUMP_ROOT = ROOT / "data" / "generated" / "seal4" / "kv_dump"
SELFTEST_OUT = ROOT / "data" / "reports" / "seal4" / "metrics_selftest.json"
BASELINE_OUT = ROOT / "data" / "reports" / "seal4" / "metrics_baseline.json"

# 设计默认参数（用于 q4 压缩率公式估算；T3 以实际编解码字节为准）
SEAL4_Q4_DEFAULTS = {"P": 16, "W": 256, "B": 128, "delta": 192}
# 每块每 K/V 元数据字节：codes 32768 + block_mean 1024 + scale 512 + header 16 = 34320（q36: HKV=2, HD=256, B=128）
SEAL4_Q4_BLOCK_BYTES = {"codes": 32768, "block_mean": 1024, "per_token_scale": 512, "header": 16}

FORMULAS = {
    "compression_ratio": "bytes_ref_per_token / bytes_impl_per_token",
    "bytes_ref_per_token": "HKV * HD * 2(K,V) * 2(bytes/16bit) = 2048 (q36: HKV=2, HD=256)",
    "mse": "mean((x - x_hat)^2)",
    "cosine": "<x, x_hat> / (||x||_2 * ||x_hat||_2); 0/0 -> 1.0, one side 0 -> 0.0",
    "b_eff": "-0.5 * log2(MSE)  (仅标准正态单位方差源；MSE==0 -> 'inf')",
    "attention_rel_err": "||O - O_hat||_2 / max(||O||_2, 1e-12), O = causal softmax(Q K^T/sqrt(D)) V (fp32, kvh = h // (H/HKV))",
    "aggregate": "mean / p95 (numpy linear) / max",
}


def sha256_file(p: Path) -> str:
    """文件 sha256。"""
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def compression_ratio(bytes_ref_per_token: float, bytes_impl_per_token: float) -> float:
    """压缩率：参考每 token 字节 / 实现每 token 字节（>1 表示更小）。"""
    if bytes_impl_per_token <= 0:
        raise ValueError("bytes_impl_per_token must be > 0")
    return float(bytes_ref_per_token) / float(bytes_impl_per_token)


def b_eff_from_mse(mse: float):
    """b_eff = -0.5*log2(MSE)（标准正态单位方差源）。"""
    if mse < 0 or not math.isfinite(mse):
        raise ValueError(f"bad mse: {mse}")
    if mse == 0.0:
        return "inf"
    return float(-0.5 * math.log2(float(mse)))


def reconstruction_metrics(ref: np.ndarray, recon: np.ndarray) -> dict:
    """K/V 重建指标：MSE / cosine / max_abs_err / rel_l2 / 样本数（float64 统计）。"""
    r = np.asarray(ref)
    x = np.asarray(recon)
    if r.shape != x.shape:
        raise ValueError(f"shape mismatch: ref {r.shape} vs recon {x.shape}")
    rf = r.astype(np.float64).ravel()
    xf = x.astype(np.float64).ravel()
    diff = rf - xf
    mse = float(np.mean(diff * diff)) if rf.size else 0.0
    dot = float(np.dot(rf, xf))
    nr = float(np.linalg.norm(rf))
    nx = float(np.linalg.norm(xf))
    if mse == 0.0:
        cos = 1.0
    elif nr == 0.0 or nx == 0.0:
        cos = 0.0
    else:
        cos = float(dot / (nr * nx))
    norm_diff = float(np.linalg.norm(diff))
    rel_l2 = float(norm_diff / nr) if nr > 0.0 else (0.0 if norm_diff == 0.0 else "inf")
    return {
        "mse": mse,
        "cosine": cos,
        "max_abs_err": float(np.max(np.abs(diff))) if rf.size else 0.0,
        "rel_l2": rel_l2,
        "n": int(rf.size),
    }


def attention_output(Q: np.ndarray, K: np.ndarray, V: np.ndarray, causal: bool = True) -> np.ndarray:
    """fp32 参考注意力输出（因果、GQA）。Q [T,H,D]；K,V [T,HKV,D]；H % HKV == 0；返回 [T,H,D] fp32。"""
    Qf = np.asarray(Q, dtype=np.float32)
    Kf = np.asarray(K, dtype=np.float32)
    Vf = np.asarray(V, dtype=np.float32)
    if Qf.ndim != 3 or Kf.ndim != 3 or Vf.ndim != 3:
        raise ValueError(f"attention expects 3-D shapes, got {Qf.shape}/{Kf.shape}/{Vf.shape}")
    T, H, D = Qf.shape
    if Kf.shape[0] != T or Vf.shape != Kf.shape or Kf.shape[2] != D:
        raise ValueError(f"attention shape mismatch Q{Qf.shape} K{Kf.shape} V{Vf.shape}")
    HKV = Kf.shape[1]
    if HKV <= 0 or H % HKV != 0:
        raise ValueError(f"H {H} not divisible by HKV {HKV}")
    G = H // HKV
    scale = np.float32(1.0 / math.sqrt(float(D)))
    out = np.zeros((T, H, D), dtype=np.float32)
    mask = np.triu(np.ones((T, T), dtype=bool), 1) if causal else None
    for kh in range(HKV):
        Kh = Kf[:, kh, :]
        Vh = Vf[:, kh, :]
        for gi in range(G):
            h = kh * G + gi
            S = (Qf[:, h, :] @ Kh.T) * scale
            if mask is not None:
                S = np.where(mask, np.float32(-np.inf), S)
            Smax = np.max(S, axis=1, keepdims=True)
            E = np.exp(S - Smax).astype(np.float32)
            P = E / np.sum(E, axis=1, keepdims=True)
            out[:, h, :] = (P @ Vh).astype(np.float32)
    return out


def rel_err_stats(rel: np.ndarray) -> dict:
    """对 rel_err 数组（[T,H] 或 [N]）计算 mean/p95/max 与按 head 汇总。"""
    arr = np.asarray(rel, dtype=np.float64)
    flat = arr.ravel()
    res = {
        "mean": float(np.mean(flat)),
        "p95": float(np.percentile(flat, 95, method="linear")),
        "max": float(np.max(flat)),
        "n_rows": int(flat.size),
    }
    if arr.ndim == 2:
        res["per_head"] = {
            "mean": [float(x) for x in np.mean(arr, axis=0)],
            "p95": [float(x) for x in np.percentile(arr, 95, axis=0, method="linear")],
            "max": [float(x) for x in np.max(arr, axis=0)],
        }
    return res


def attention_rel_err_rows(Q: np.ndarray, K: np.ndarray, V: np.ndarray, K_hat: np.ndarray, V_hat: np.ndarray,
                           ref_out: np.ndarray | None = None) -> np.ndarray:
    """每 (t,h) 的注意力输出相对误差 [T,H]（fp32 参考）。"""
    O = attention_output(Q, K, V) if ref_out is None else np.asarray(ref_out, dtype=np.float32)
    Oh = attention_output(Q, K_hat, V_hat)
    T, H, D = O.shape
    num = np.linalg.norm((O - Oh).astype(np.float64).reshape(T * H, D), axis=1)
    den = np.maximum(np.linalg.norm(O.astype(np.float64).reshape(T * H, D), axis=1), 1e-12)
    return (num / den).reshape(T, H)


def seal4_q4_expected_bytes_per_token(tokens: int, hkv: int = 2, hd: int = 256, params: dict | None = None,
                                       block_bytes: dict | None = None) -> float:
    """按 seal4_q4 帧布局估算每 token 每层 K+V 字节数（设计公式；T3 以实际编码字节为准）。"""
    p = dict(SEAL4_Q4_DEFAULTS, **(params or {}))
    bb = dict(SEAL4_Q4_BLOCK_BYTES, **(block_bytes or {}))
    P, B, delta = int(p["P"]), int(p["B"]), int(p["delta"])
    if not (B < delta <= int(p["W"]) and P < delta and B > 0):
        raise ValueError(f"invalid frame params: {p}")
    if tokens <= 0:
        raise ValueError("tokens must be > 0")
    raw_bytes_kv = hkv * hd * 2 * 2   # K + V of one token, 16-bit
    k_blocks = max(0, (tokens - P - delta) // B)
    raw_tail = tokens - P - k_blocks * B
    if raw_tail < 0:
        raw_tail = 0
    per_block_kv = sum(int(bb[k]) for k in ("codes", "block_mean", "per_token_scale", "header"))
    total = (P + raw_tail) * raw_bytes_kv + k_blocks * 2 * per_block_kv
    return float(total) / float(tokens)


def fwht256_rows(x: np.ndarray) -> np.ndarray:
    """正交 256 点 Fast Walsh-Hadamard 变换（归一化 1/16，自逆）。x [..., 256] -> float32。"""
    y = np.array(x, dtype=np.float32, copy=True)
    if y.shape[-1] != 256:
        raise ValueError(f"fwht256 needs last dim 256, got {y.shape}")
    orig = y.shape
    n = 256
    h = 1
    while h < n:
        y = y.reshape(orig[:-1] + (n // (2 * h), 2 * h))
        a = y[..., :h].copy()
        b = y[..., h:2 * h].copy()
        y[..., :h] = a + b
        y[..., h:2 * h] = a - b
        y = y.reshape(orig)
        h *= 2
    return (y / np.float32(16.0)).astype(np.float32)


def q4_sim_encode_decode(x: np.ndarray) -> np.ndarray:
    """模拟 q36 `--kv fp4`（q4_0 + FWHT256）：每 32 值一个 fp16 scale，对称 4-bit 码 [-8,7] 舍入后再逆 FWHT。

    x: [..., 256]（K 或 V 的 head 行）float32；返回同形 fp32（已反旋转）。明确是 Python 模拟，不是引擎 kernel。
    """
    xf = np.asarray(x, dtype=np.float32)
    if xf.shape[-1] != 256:
        raise ValueError(f"q4_sim expects head_dim 256, got {xf.shape}")
    y = fwht256_rows(xf)
    lead = y.shape[:-1]
    yb = y.reshape(lead + (256 // 32, 32)).astype(np.float32)
    amax = np.max(np.abs(yb), axis=-1)                       # [...]
    scale = np.where(amax > 0, amax / np.float32(7.0), np.float32(1.0)).astype(np.float32)
    scale16 = scale.astype(np.float16).astype(np.float32)
    q = np.rint(yb / scale[..., None])                       # round-to-nearest-even
    q = np.clip(q, -8.0, 7.0).astype(np.float32)
    deq = (q * scale16[..., None]).reshape(lead + (256,))
    return fwht256_rows(deq)


# ------------------------------------------------------------------------------------------------ selftest
def run_selftest() -> dict:
    """合成已知误差自测（确定性；返回 JSON 可序列化 dict）。"""
    cases = []

    # 用例 1：零误差（重建 = 原值，attention 同参）→ MSE=0、cosine=1、b_eff="inf"、rel_err=0
    ref = np.array([[1.0, -2.0, 3.0], [0.5, 0.25, -1.5]], dtype=np.float32)
    m0 = reconstruction_metrics(ref, ref.copy())
    be0 = b_eff_from_mse(m0["mse"])
    q0 = np.ones((4, 2, 8), dtype=np.float32)
    k0 = np.zeros((4, 1, 8), dtype=np.float32)
    v0 = np.linspace(-1.0, 1.0, 4 * 8, dtype=np.float32).reshape(4, 1, 8)
    rel0 = attention_rel_err_rows(q0, k0, v0, k0.copy(), v0.copy())
    checks0 = {
        "mse_zero": m0["mse"] == 0.0,
        "cosine_one": m0["cosine"] == 1.0,
        "b_eff_inf": be0 == "inf",
        "attention_rel_err_zero": bool(np.all(rel0 == 0.0)),
    }
    cases.append({
        "name": "zero_error",
        "input": "ref=[[1,-2,3],[0.5,0.25,-1.5]] f32; recon=ref; Q=1, K=0, V=linspace",
        "metrics": {"k_recon": m0, "b_eff": be0, "attention": rel_err_stats(rel0)},
        "checks": checks0,
        "pass": all(checks0.values()),
    })

    # 用例 2：已知高斯噪声 sigma=2^-3（期望 MSE≈sigma^2=0.015625，期望 b_eff≈3.0）
    rng = np.random.default_rng(12345)
    shape_k = (64, 2, 256)
    k_ref = rng.standard_normal(shape_k, dtype=np.float32)
    sigma = 0.125
    noise = rng.standard_normal(shape_k, dtype=np.float32) * np.float32(sigma)
    k_noisy = k_ref + noise
    m2 = reconstruction_metrics(k_ref, k_noisy)
    expected_mse = float(np.mean(noise.astype(np.float64) ** 2))
    be2 = b_eff_from_mse(m2["mse"])
    checks2 = {
        "mse_matches_noise_mean_sq": abs(m2["mse"] - expected_mse) < 1e-9,
        "mse_near_sigma_sq": abs(m2["mse"] - sigma * sigma) < 2e-4,
        "b_eff_near_3": abs(float(be2) - 3.0) < 0.01,
        "cosine_between_0_and_1": 0.0 < m2["cosine"] < 1.0,
    }
    cases.append({
        "name": "known_gaussian_noise_sigma_0.125",
        "input": f"K ref standard_normal{shape_k}; recon = ref + noise (sigma={sigma})",
        "expected": {"mse_theory": sigma * sigma, "b_eff_theory": 3.0, "mse_from_noise": expected_mse},
        "metrics": {"k_recon": m2, "b_eff": be2},
        "checks": checks2,
        "pass": all(checks2.values()),
    })

    # 用例 3：注意力精确可解误差。Q=0（softmax 均匀），V_hat = V + delta*e0（每行输出整体 +delta*e0）
    #   O[t] = mean_{p<=t} V[p];  ||O - O_hat|| = |delta|;  rel_err(t,h) = |delta| / ||O[t]||（h 维相同）
    T3, H3, HKV3, D3 = 4, 4, 2, 8
    q3 = np.zeros((T3, H3, D3), dtype=np.float32)
    k3 = np.zeros((T3, HKV3, D3), dtype=np.float32)
    v3 = np.arange(T3 * HKV3 * D3, dtype=np.float32).reshape(T3, HKV3, D3) / 10.0 + 0.5
    delta = 0.25
    v3h = v3.copy()
    v3h[:, :, 0] += np.float32(delta)
    rel3 = attention_rel_err_rows(q3, k3, v3, k3.copy(), v3h)
    o3 = attention_output(q3, k3, v3)
    expected3 = np.zeros((T3, H3), dtype=np.float64)
    for t in range(T3):
        for h in range(H3):
            expected3[t, h] = abs(delta) / max(float(np.linalg.norm(o3[t, h].astype(np.float64))), 1e-12)
    max_diff3 = float(np.max(np.abs(rel3.astype(np.float64) - expected3)))
    st3 = rel_err_stats(rel3)
    checks3 = {
        "matches_closed_form": max_diff3 < 1e-6,
        "mean_positive": st3["mean"] > 0.0,
        "max_ge_p95_ge_mean": st3["max"] >= st3["p95"] >= st3["mean"],
        "n_rows": st3["n_rows"] == T3 * H3,
        "per_head_len": len(st3["per_head"]["mean"]) == H3,
    }
    cases.append({
        "name": "attention_closed_form_perturbation",
        "input": f"Q=0 f32 [T={T3},H={H3},D={D3}], K=0 [T,{HKV3},D], V=arange/10+0.5, V_hat=V+{delta}*e0",
        "expected": {"rel_err_formula": "|delta| / ||O[t,h]||_2", "max_abs_diff": max_diff3},
        "metrics": {"attention": st3},
        "checks": checks3,
        "pass": all(checks3.values()),
    })

    # 用例 4：随机 GQA 形状（Q/T/H/HKV/HD 非方阵）+ 已知 K 扰动 → 误差有限；相同输入 → 0
    rng4 = np.random.default_rng(20261220)
    T4, H4, HKV4, D4 = 16, 8, 2, 256
    q4 = rng4.standard_normal((T4, H4, D4), dtype=np.float32)
    k4 = rng4.standard_normal((T4, HKV4, D4), dtype=np.float32)
    v4 = rng4.standard_normal((T4, HKV4, D4), dtype=np.float32)
    rel4_zero = attention_rel_err_rows(q4, k4, v4, k4.copy(), v4.copy())
    k4h = k4 + rng4.standard_normal(k4.shape, dtype=np.float32) * np.float32(0.05)
    rel4_pert = attention_rel_err_rows(q4, k4, v4, k4h, v4)
    st4 = rel_err_stats(rel4_pert)
    checks4 = {
        "same_kv_zero_err": bool(np.all(rel4_zero == 0.0)),
        "perturbed_finite_nonneg": bool(np.all(np.isfinite(rel4_pert)) and np.all(rel4_pert >= 0.0)),
        # t=0 只有单个 key（softmax=1，K 扰动不影响输出）；t>=1 各行对 K 扰动严格敏感
        "perturbed_t_gt_0_positive": bool(np.all(rel4_pert[1:] > 0.0)),
        "stats_ordered": st4["max"] >= st4["p95"] >= st4["mean"] > 0.0,
    }
    cases.append({
        "name": "gqa_random_shapes_and_perturbation",
        "input": f"Q{T4,H4,D4} f32, K/V{T4,HKV4,D4} f32 (G=4); K_hat = K + 0.05*noise",
        "metrics": {"attention": st4, "mean_abs_err_k_plus_noise": float(np.mean(np.abs(k4h - k4)))},
        "checks": checks4,
        "pass": all(checks4.values()),
    })

    # 用例 5：压缩率公式与 q4 帧字节估算
    b_ref = 2 * 256 * 2 * 2  # 2048
    cr = compression_ratio(b_ref, b_ref / 2.0)
    q4_short = seal4_q4_expected_bytes_per_token(150)          # T=150 < 336: 无 sealed block → 2048 B/token
    q4_long337 = seal4_q4_expected_bytes_per_token(337)        # 1 sealed block
    q4_long355 = seal4_q4_expected_bytes_per_token(355)
    checks5 = {
        "ratio_half_bytes_is_2": abs(cr - 2.0) < 1e-12,
        "short_prompt_raw_only": abs(q4_short - 2048.0) < 1e-9,
        "long337_one_block_ratio_gt_1": compression_ratio(b_ref, q4_long337) > 1.0,
        "long355_one_block_ratio_gt_1": compression_ratio(b_ref, q4_long355) > 1.0,
    }
    cases.append({
        "name": "compression_and_frame_bytes",
        "input": "bytes_ref=2048 B/token/layer; seal4_q4 defaults P=16,W=256,B=128,delta=192",
        "metrics": {
            "compression_ratio_ref_over_half": cr,
            "q4_bytes_per_token_T150": q4_short,
            "q4_bytes_per_token_T337": q4_long337,
            "q4_compression_T337": compression_ratio(b_ref, q4_long337),
            "q4_bytes_per_token_T355": q4_long355,
            "q4_compression_T355": compression_ratio(b_ref, q4_long355),
        },
        "checks": checks5,
        "pass": all(checks5.values()),
    })

    # 用例 6：fwht256 自逆 + q4_sim 误差有限（模拟参照函数正确性）
    rng6 = np.random.default_rng(777)
    x6 = rng6.standard_normal((32, 256), dtype=np.float32)
    inv_err = float(np.max(np.abs(fwht256_rows(fwht256_rows(x6)) - x6)))
    x6q = q4_sim_encode_decode(x6)
    re6 = reconstruction_metrics(x6, x6q)
    checks6 = {
        "fwht_self_inverse": inv_err < 1e-5,
        "q4_sim_finite": bool(np.all(np.isfinite(x6q))),
        "q4_sim_cosine_high": re6["cosine"] > 0.9,
        "q4_sim_b_eff": isinstance(b_eff_from_mse(re6["mse"]), float) and float(b_eff_from_mse(re6["mse"])) > 1.0,
    }
    cases.append({
        "name": "fwht256_and_q4_sim",
        "input": "x standard_normal(32,256) f32",
        "metrics": {"fwht_inverse_max_abs_err": inv_err, "q4_sim_recon": re6, "q4_sim_b_eff": b_eff_from_mse(re6["mse"])},
        "checks": checks6,
        "pass": all(checks6.values()),
    })

    doc = {
        "schema": "seal4.metrics_selftest/1",
        "task": "T1 metrics.py 合成已知误差自测",
        "formulas": FORMULAS,
        "cases": cases,
        "summary": {
            "n_cases": len(cases),
            "n_pass": sum(1 for c in cases if c["pass"]),
            "all_pass": all(c["pass"] for c in cases),
        },
    }
    return doc


# ------------------------------------------------------------------------------------------------ baseline
def load_dump_arrays(run_dir: Path, meta: dict, layer: int) -> dict:
    """读取某层 dump：Q f32 [T,H,HD]，K/V f16（或 f32）位型 -> float32 [T,HKV,HD]。"""
    T = int(meta["tokens"])
    H = int(meta["geometry"]["n_head"])
    HKV = int(meta["geometry"]["n_head_kv"])
    HD = int(meta["geometry"]["head_dim"])
    q = np.fromfile(run_dir / f"q_layer{layer}.bin", dtype="<f4").reshape(T, H, HD)
    kv_dtype = meta.get("kv_dtype", "float16")
    kv_np = "<f2" if kv_dtype == "float16" else "<f4"
    k = np.fromfile(run_dir / f"k_layer{layer}.bin", dtype=kv_np).reshape(T, HKV, HD).astype(np.float32)
    v = np.fromfile(run_dir / f"v_layer{layer}.bin", dtype=kv_np).reshape(T, HKV, HD).astype(np.float32)
    return {"q": q, "k": k, "v": v, "k_dtype": kv_dtype, "shape_q": [T, H, HD], "shape_kv": [T, HKV, HD]}


def run_baseline() -> dict:
    """真实 dump 基线：fp16 重编码/读取对照（≈0 误差）+ q4_0 模拟参照锚点。"""
    idx_p = DUMP_ROOT / "index.json"
    if not idx_p.is_file():
        raise SystemExit(f"缺少 {idx_p}（先运行 collect_kv_dump.py）")
    index = json.loads(idx_p.read_text(encoding="utf-8"))
    results = []
    agg_fp16 = {"rel": [], "k_mse": [], "k_cos": [], "v_mse": [], "v_cos": []}
    agg_q4 = {"rel": [], "k_mse": [], "k_cos": [], "v_mse": [], "v_cos": [], "b_eff_k": [], "b_eff_v": []}

    for run_entry in index["runs"]:
        run = run_entry["run"]
        run_dir = DUMP_ROOT / run
        manifest_p = run_dir / "manifest.json"
        manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
        meta = json.loads((run_dir / "engine_meta.json").read_text(encoding="utf-8"))
        # manifest 文件 sha256 完整性核对（逐文件重算）
        bad = []
        for f in manifest["files"]:
            fp = run_dir / f["name"]
            if not fp.is_file() or sha256_file(fp) != f["sha256"]:
                bad.append(f["name"])
        run_res = {
            "run": run,
            "prompt_id": manifest.get("prompt_id"),
            "lang": manifest.get("lang"),
            "tokens": int(meta["tokens"]),
            "chunks": int(meta["chunks"]),
            "manifest_sha256": sha256_file(manifest_p),
            "manifest_files_verified": len(bad) == 0,
            "manifest_bad_files": bad,
            "layers": [],
            "compression": {
                "fp16_bytes_per_token_layer_ref": 2048.0,
                "fp16_baseline_ratio": 1.0,
                "q4_sim_frame_bytes_per_token_est": seal4_q4_expected_bytes_per_token(int(meta["tokens"])),
                "q4_sim_frame_ratio_est": compression_ratio(
                    2048.0, seal4_q4_expected_bytes_per_token(int(meta["tokens"]))),
            },
        }
        T = int(meta["tokens"])
        for layer in manifest["layers"]:
            arr = load_dump_arrays(run_dir, meta, int(layer))
            q, k, v = arr["q"], arr["k"], arr["v"]
            # ---- fp16 基线：重编码到 fp16 再读回（与 dump 的 fp16 原值逐位一致）
            k16 = k.astype(np.float16).astype(np.float32)
            v16 = v.astype(np.float16).astype(np.float32)
            identical = bool(np.array_equal(k16, k) and np.array_equal(v16, v))
            ref_out = attention_output(q, k, v)
            rel16 = attention_rel_err_rows(q, k, v, k16, v16, ref_out=ref_out)
            fp16_m = {
                "reencode_identical": identical,
                "k_recon": reconstruction_metrics(k, k16),
                "v_recon": reconstruction_metrics(v, v16),
                "attention": rel_err_stats(rel16),
            }
            agg_fp16["rel"].append(rel16.ravel())
            agg_fp16["k_mse"].append(fp16_m["k_recon"]["mse"])
            agg_fp16["k_cos"].append(fp16_m["k_recon"]["cosine"])
            agg_fp16["v_mse"].append(fp16_m["v_recon"]["mse"])
            agg_fp16["v_cos"].append(fp16_m["v_recon"]["cosine"])
            # ---- q4 参照（模拟 --kv fp4 算法：FWHT256 + 每 32 值 fp16 scale + 对称 4-bit [-8,7] 舍入）
            kq = q4_sim_encode_decode(k)
            vq = q4_sim_encode_decode(v)
            relq = attention_rel_err_rows(q, k, v, kq, vq, ref_out=ref_out)
            kq_m = reconstruction_metrics(k, kq)
            vq_m = reconstruction_metrics(v, vq)
            q4_m = {
                "k_recon": kq_m,
                "v_recon": vq_m,
                "k_b_eff": b_eff_from_mse(kq_m["mse"]),
                "v_b_eff": b_eff_from_mse(vq_m["mse"]),
                "attention": rel_err_stats(relq),
            }
            if isinstance(q4_m["k_b_eff"], float):
                agg_q4["b_eff_k"].append(q4_m["k_b_eff"])
            if isinstance(q4_m["v_b_eff"], float):
                agg_q4["b_eff_v"].append(q4_m["v_b_eff"])
            agg_q4["rel"].append(relq.ravel())
            agg_q4["k_mse"].append(kq_m["mse"])
            agg_q4["k_cos"].append(kq_m["cosine"])
            agg_q4["v_mse"].append(vq_m["mse"])
            agg_q4["v_cos"].append(vq_m["cosine"])
            run_res["layers"].append({
                "layer": int(layer),
                "shape_q": arr["shape_q"],
                "shape_kv": arr["shape_kv"],
                "kv_dtype": arr["k_dtype"],
                "fp16_baseline": fp16_m,
                "q4_sim_reference": q4_m,
            })
        results.append(run_res)

    def _agg(rel_list, k_mse, k_cos, v_mse, v_cos) -> dict:
        rel = np.concatenate(rel_list) if rel_list else np.zeros(0)
        return {
            "k_recon": {
                "mse_mean": float(np.mean(k_mse)) if k_mse else 0.0,
                "mse_max": float(np.max(k_mse)) if k_mse else 0.0,
                "cosine_mean": float(np.mean(k_cos)) if k_cos else 0.0,
                "cosine_min": float(np.min(k_cos)) if k_cos else 0.0,
            },
            "v_recon": {
                "mse_mean": float(np.mean(v_mse)) if v_mse else 0.0,
                "mse_max": float(np.max(v_mse)) if v_mse else 0.0,
                "cosine_mean": float(np.mean(v_cos)) if v_cos else 0.0,
                "cosine_min": float(np.min(v_cos)) if v_cos else 0.0,
            },
            "attention_pooled": rel_err_stats(rel),
        }

    doc = {
        "schema": "seal4.metrics_baseline/1",
        "task": "T1 真实 dump 基线（fp16 重编码对照 + q4_0 模拟参照锚点）",
        "formulas": FORMULAS,
        "dump_index": str(idx_p),
        "dump_index_sha256": sha256_file(idx_p),
        "design_defaults_q4": SEAL4_Q4_DEFAULTS,
        "q4_block_bytes": SEAL4_Q4_BLOCK_BYTES,
        "note_q4_sim": "q4_sim_reference 是 Python 模拟 q36 --kv fp4（q4_0+FWHT256）算法，不是引擎 kernel 读数，仅作对照锚点。",
        "runs": results,
        "aggregate": {
            "fp16_baseline": _agg(agg_fp16["rel"], agg_fp16["k_mse"], agg_fp16["k_cos"], agg_fp16["v_mse"],
                                  agg_fp16["v_cos"]),
            "q4_sim_reference": {
                **_agg(agg_q4["rel"], agg_q4["k_mse"], agg_q4["k_cos"], agg_q4["v_mse"], agg_q4["v_cos"]),
                "k_b_eff_mean_over_layers": float(np.mean(agg_q4["b_eff_k"])) if agg_q4["b_eff_k"] else None,
                "v_b_eff_mean_over_layers": float(np.mean(agg_q4["b_eff_v"])) if agg_q4["b_eff_v"] else None,
            },
            "n_runs": len(results),
            "n_layers": sum(len(r["layers"]) for r in results),
        },
    }
    return doc


def dumps_json(obj: dict) -> str:
    """确定性 JSON 文本（固定 indent、ensure_ascii=False、不写时间戳）。"""
    return json.dumps(obj, ensure_ascii=False, indent=2)


def main() -> None:
    """命令行入口。"""
    ap = argparse.ArgumentParser(description="seal4 metrics")
    ap.add_argument("cmd", choices=["selftest", "baseline"])
    args = ap.parse_args()
    if args.cmd == "selftest":
        a = run_selftest()
        b = run_selftest()
        ta, tb = dumps_json(a), dumps_json(b)
        a["determinism"] = {"repeat_equal": ta == tb, "bytes": len(ta.encode("utf-8")),
                            "sha256": hashlib.sha256(ta.encode("utf-8")).hexdigest()}
        a["summary"]["all_pass"] = bool(a["summary"]["all_pass"] and a["determinism"]["repeat_equal"])
        SELFTEST_OUT.parent.mkdir(parents=True, exist_ok=True)
        text = dumps_json(a)
        SELFTEST_OUT.write_text(text, encoding="utf-8")
        print(f"[INFO] selftest all_pass={a['summary']['all_pass']} n_pass={a['summary']['n_pass']}/{a['summary']['n_cases']} "
              f"deterministic={a['determinism']['repeat_equal']} -> {SELFTEST_OUT}")
        if not a["summary"]["all_pass"]:
            raise SystemExit(1)
    elif args.cmd == "baseline":
        doc = run_baseline()
        BASELINE_OUT.parent.mkdir(parents=True, exist_ok=True)
        text = dumps_json(doc)
        BASELINE_OUT.write_text(text, encoding="utf-8")
        agg = doc["aggregate"]
        print(f"[INFO] baseline n_runs={agg['n_runs']} n_layers={agg['n_layers']} -> {BASELINE_OUT}")
        print(f"[INFO] fp16 baseline: k_mse_mean={agg['fp16_baseline']['k_recon']['mse_mean']} "
              f"att_mean={agg['fp16_baseline']['attention_pooled']['mean']}")
        print(f"[INFO] q4 sim ref: k_mse_mean={agg['q4_sim_reference']['k_recon']['mse_mean']:.6g} "
              f"k_cos_mean={agg['q4_sim_reference']['k_recon']['cosine_mean']:.4f} "
              f"att_mean={agg['q4_sim_reference']['attention_pooled']['mean']:.4f} "
              f"att_p95={agg['q4_sim_reference']['attention_pooled']['p95']:.4f} "
              f"att_max={agg['q4_sim_reference']['attention_pooled']['max']:.4f}")


if __name__ == "__main__":
    main()
