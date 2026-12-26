#!/usr/bin/env python3
"""T5b 注入轨迹块级自洽性分析（离线，复用 T2/T3 编解码器与 T4 实验 dump）。

输入：data/generated/seal4/t5b/{base,steer}/{q,k,v}_layer{3,15,27,39}.bin（T=637：prompt 337 未注入 + decode 300 已注入）。
输出：data/reports/seal4/t5b_injection_consistency.json + .md

度量：
  1) Δ 空间保真（seal4_q4 4-bit / seal4_lossless）：Δ = steer − base，比较 Δ̂ = x̂_steer − x̂_base；
     报告相对 L2、逐 token 相对误差、cosine；分 sealed-decode [337,400) 与 raw-decode [400,637)（raw 应精确）。
  2) BMS 均值通道分解（块 2 [272,400) 跨 prompt→decode 边界=天然 W1→W2 混合块）：
     mean 通道能量占比、mean 通道重建误差、dev 通道重建误差；逐 token 误差与 scale。
  3) 混合块扫描（m=0..63 个尾部 token 替换为 steer 版本）：误差随混合比例曲线。
  4) attention ΔO 保真：用 steer Q 跑 fp32 参考注意力，ΔO = O(steer KV) − O(base KV) 与 ΔÔ 对比。
  5) 异常 token / escape：lossless 页 escape/RAW 统计（steer vs base、边界页）；q4 每 token scale/误差。
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import kvseal_ref as QL  # noqa: E402
import sealkv_ref as Q4  # noqa: E402
import metrics as M  # noqa: E402

ROOT = HERE.parents[1]
DUMP = ROOT / "data" / "generated" / "seal4" / "t5b"
REPORTS = ROOT / "data" / "reports" / "seal4"
LAYERS = (3, 15, 27, 39)
AFFECTED = (27, 39)
T_PROMPT = 337
T_DECODE = 300
T_TOTAL = T_PROMPT + T_DECODE
P, W, B, DELTA = 16, 256, 128, 192
SEAL_BLOCKS = [(P + j * B, P + (j + 1) * B) for j in range(max(0, (T_TOTAL - P - DELTA) // B))]
BOUNDARY_BLOCK = next((i for i, (s, e) in enumerate(SEAL_BLOCKS) if s < T_PROMPT < e), None)

KINDS = ("k", "v")


def log(msg: str) -> None:
    """日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def load_raw(tag: str, layer: int, kind: str) -> np.ndarray:
    """加载 fp16 原始位型（uint16 [T,HKV,HD]）。"""
    p = DUMP / tag / f"{kind}_layer{layer}.bin"
    return np.fromfile(p, dtype="<u2").reshape(T_TOTAL, 2, 256)


def load_q(tag: str, layer: int) -> np.ndarray:
    """加载 Q（float32 [T,H,HD]）。"""
    return np.fromfile(DUMP / tag / f"q_layer{layer}.bin", dtype="<f4").reshape(T_TOTAL, 16, 256)


def f16(bits: np.ndarray) -> np.ndarray:
    """fp16 位型 → float32。"""
    return bits.view("<f2").astype(np.float32)


def rel_l2(a: np.ndarray, b: np.ndarray) -> float:
    """||a-b||2 / ||b||2（float64 累加）。"""
    num = np.linalg.norm((a - b).astype(np.float64))
    den = np.linalg.norm(b.astype(np.float64))
    return float(num / max(den, 1e-30))


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    """展平 cosine。"""
    af = a.astype(np.float64).ravel()
    bf = b.astype(np.float64).ravel()
    return float(af @ bf / max(np.linalg.norm(af) * np.linalg.norm(bf), 1e-30))


def token_rel(a: np.ndarray, b: np.ndarray, idx0: int, idx1: int) -> dict:
    """逐 token 相对 L2 误差（区间 [idx0, idx1)）统计。"""
    num = np.linalg.norm((a[idx0:idx1] - b[idx0:idx1]).astype(np.float64).reshape(idx1 - idx0, -1), axis=1)
    den = np.linalg.norm(b[idx0:idx1].astype(np.float64).reshape(idx1 - idx0, -1), axis=1)
    rel = num / np.maximum(den, 1e-30)
    cos = np.sum(a[idx0:idx1].astype(np.float64) * b[idx0:idx1].astype(np.float64), axis=(1, 2)) / np.maximum(
        np.linalg.norm(a[idx0:idx1].astype(np.float64), axis=(1, 2)) *
        np.linalg.norm(b[idx0:idx1].astype(np.float64), axis=(1, 2)), 1e-30)
    return {"n": int(idx1 - idx0), "rel_mean": float(rel.mean()), "rel_p95": float(np.percentile(rel, 95)),
            "rel_max": float(rel.max()), "cos_mean": float(cos.mean()), "cos_min": float(cos.min())}


def q4_sim_seq(x_f32: np.ndarray, table: np.ndarray) -> dict:
    """K4V4 全序列模拟（默认帧 P/W/B/Δ）：返回重建、块信息。"""
    x_hat = x_f32.copy()
    blocks = []
    for j, (s, e) in enumerate(SEAL_BLOCKS):
        blk = x_f32[s:e]
        enc = Q4.encode_block(blk, table)
        dec = Q4.decode_block(enc["codes"], enc["scale_fp16"], enc["mean_fp16"], table)
        x_hat[s:e] = dec
        mu_f32 = enc["mean_fp16"].astype(np.float32)
        blocks.append({
            "start": s, "end": e,
            "mu_fp16": mu_f32,
            "scale_fp16": enc["scale_fp16"].astype(np.float32),
            # x_hat = FWHT(y_hat + mu) → y_hat = FWHT(x_hat) − mu（FWHT 自逆）
            "y_hat_rot": (Q4.fwht256(dec.astype(np.float32)) - mu_f32[None, :, :]).astype(np.float32),
            "enc": enc,
        })
    raw_mask = np.ones(T_TOTAL, dtype=bool)
    for s, e in SEAL_BLOCKS:
        raw_mask[s:e] = False
    return {"x_hat": x_hat, "blocks": blocks, "raw_mask": raw_mask}


def lossless_sim_seq(bits_u16: np.ndarray, layer: int, kv: int) -> dict:
    """KVSeal 无损页全序列模拟（16 token/页，BF16 位型）。"""
    x_bf16 = QL.fp16_bits_to_bf16_bits(bits_u16.astype(np.uint16))
    pages = QL.encode_sequence(x_bf16, layer=layer, kv=kv)
    dec_bf16, headers = QL.decode_sequence(pages)
    pages_info = []
    total_bytes = 0
    for h, page in zip(headers, pages):
        total_bytes += len(page)
        pages_info.append({
            "token_start": int(h.token_start), "n_cells": int(h.n_cells), "n_esc": int(h.n_esc),
            "raw": bool(h.flags & 0x1), "page_bytes": int(len(page)),
        })
    return {
        "decoded_bf16_bits": dec_bf16,
        "decoded_f32": QL.bf16_bits_to_f32(dec_bf16),
        "input_bf16_f32": QL.bf16_bits_to_f32(x_bf16),
        "input_bf16_bits": x_bf16,
        "pages": pages_info,
        "headers": headers,
        "total_bytes": int(total_bytes),
        "n_esc_total": int(sum(p["n_esc"] for p in pages_info)),
        "n_raw_pages": int(sum(1 for p in pages_info if p["raw"])),
        "n_pages": len(pages_info),
    }


def fmt_stats(d: dict) -> dict:
    """四舍五入用于 JSON。"""
    out = {}
    for k, v in d.items():
        if isinstance(v, float):
            out[k] = float(f"{v:.8g}")
        elif isinstance(v, dict):
            out[k] = fmt_stats(v)
        elif isinstance(v, list):
            out[k] = [float(f"{x:.8g}") if isinstance(x, float) else x for x in v]
        else:
            out[k] = v
    return out


def main() -> None:
    """跑完整 T5b 分析并写 JSON/MD。"""
    t0 = time.time()
    table = Q4.load_table(ROOT / "build" / "seal4" / "cptc_L10_b4_table.bin", verify=True)
    meta = json.loads((DUMP / "manifest.json").read_text(encoding="utf-8"))
    res: dict = {
        "schema": "cx-t5b-injection-consistency-v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "dump_manifest": "data/generated/seal4/t5b/manifest.json",
        "engine_sha256": meta["engine_sha256"],
        "note": "实验构建 = Strata 1b8cdc44 + 仅 dump 用 STRATA_KV_DUMP_DECODE 钩子（本地未发布；prompt 部分与 T1 p05 金标准逐字节一致、层 3/15 逐位一致，数值路径未变）",
        "frame": {"P": P, "W": W, "B": B, "delta": DELTA, "T_prompt": T_PROMPT, "T_decode": T_DECODE,
                  "T_total": T_TOTAL, "sealed_blocks": [[s, e] for s, e in SEAL_BLOCKS],
                  "boundary_block_index": BOUNDARY_BLOCK},
        "control": {},
        "layers": {},
        "mixed_block_scan": {},
    }
    # ---- 对照：层 3/15 全序列逐位一致；27/39 prompt 段一致、decode 段全部变化 ----
    for layer in LAYERS:
        row = {}
        for kind in KINDS:
            b = load_raw("base", layer, kind)
            s = load_raw("steer", layer, kind)
            row[kind] = {
                "all_bit_equal": bool(np.array_equal(b, s)),
                "prompt_bit_equal": bool(np.array_equal(b[:T_PROMPT], s[:T_PROMPT])),
                "decode_bit_equal": bool(np.array_equal(b[T_PROMPT:], s[T_PROMPT:])),
                "n_decode_tokens_changed": int(np.any(b[T_PROMPT:] != s[T_PROMPT:], axis=(1, 2)).sum()),
                "max_abs_diff_decode": float(np.max(np.abs(f16(s[T_PROMPT:]) - f16(b[T_PROMPT:])))),
            }
        res["control"][str(layer)] = row
    # 与 T1 p05 金标准 prompt 段比对（仅 base）
    ref_dir = ROOT / "data" / "generated" / "seal4" / "kv_dump" / "p05_zh_river_long"
    t1cmp = {}
    for layer in LAYERS:
        ok = {}
        for kind in KINDS:
            ref = np.fromfile(ref_dir / f"{kind}_layer{layer}.bin", dtype="<u2").reshape(T_PROMPT, 2, 256)
            ok[kind] = bool(np.array_equal(ref, load_raw("base", layer, kind)[:T_PROMPT]))
        t1cmp[str(layer)] = ok
    res["control"]["base_prompt_equals_T1_p05"] = t1cmp

    # ---- 主分析：受影响层 27/39 ----
    for layer in AFFECTED:
        q_steer = load_q("steer", layer)
        q_base = load_q("base", layer)
        layer_out: dict = {"q_steer_vs_base_prompt_bit_equal": bool(np.array_equal(q_base[:T_PROMPT], q_steer[:T_PROMPT])),
                          "kv": {}}
        for kind in KINDS:
            kb_u16 = load_raw("base", layer, kind)
            ks_u16 = load_raw("steer", layer, kind)
            kbf = f16(kb_u16)
            ksf = f16(ks_u16)
            delta_true = ksf - kbf
            d_seq = {"delta_true_norm_mean_decode": float(np.linalg.norm(delta_true[T_PROMPT:].reshape(T_DECODE, -1), axis=1).mean()),
                     "base_norm_mean_decode": float(np.linalg.norm(kbf[T_PROMPT:].reshape(T_DECODE, -1), axis=1).mean())}
            # --- q4 ---
            sim_b = q4_sim_seq(kbf, table)
            sim_s = q4_sim_seq(ksf, table)
            xhb, xhs = sim_b["x_hat"], sim_s["x_hat"]
            delta_hat = xhs - xhb
            q4_out = {
                "delta_fidelity_decode_all": {
                    "rel_l2": rel_l2(delta_hat[T_PROMPT:], delta_true[T_PROMPT:]),
                    "cosine": cosine(delta_hat[T_PROMPT:], delta_true[T_PROMPT:]),
                    "token": token_rel(delta_hat, delta_true, T_PROMPT, T_TOTAL),
                },
                "delta_fidelity_decode_sealed": {
                    "rel_l2": rel_l2(delta_hat[T_PROMPT:SEAL_BLOCKS[-1][1]], delta_true[T_PROMPT:SEAL_BLOCKS[-1][1]]),
                    "cosine": cosine(delta_hat[T_PROMPT:SEAL_BLOCKS[-1][1]], delta_true[T_PROMPT:SEAL_BLOCKS[-1][1]]),
                    "token": token_rel(delta_hat, delta_true, T_PROMPT, SEAL_BLOCKS[-1][1]),
                },
                "delta_fidelity_decode_raw_tail": {
                    "rel_l2": rel_l2(delta_hat[SEAL_BLOCKS[-1][1]:], delta_true[SEAL_BLOCKS[-1][1]:]),
                    "cosine": cosine(delta_hat[SEAL_BLOCKS[-1][1]:], delta_true[SEAL_BLOCKS[-1][1]:]),
                },
                "recon_abs_base_decode": token_rel(xhb, kbf, T_PROMPT, T_TOTAL),
                "recon_abs_steer_decode": token_rel(xhs, ksf, T_PROMPT, T_TOTAL),
                "sealed_block_stats": [],
            }
            # per-block recon + BMS 分解
            for j, (s, e) in enumerate(SEAL_BLOCKS):
                blk_b = kbf[s:e]
                blk_s = ksf[s:e]
                dt = blk_s - blk_b
                # true block mean (original domain) & decomposition
                dmu = dt.mean(axis=0)                                # [HKV,HD]
                dev = dt - dmu[None, :, :]
                e_total = float(np.sum(dt.astype(np.float64) ** 2))
                e_mean = float((e - s) * np.sum(dmu.astype(np.float64) ** 2))
                e_dev = float(np.sum(dev.astype(np.float64) ** 2))
                # reconstructed mean/dev components (from q4 encode info)
                sb, ss = sim_b["blocks"][j], sim_s["blocks"][j]
                mu_s_f32 = ss["mu_fp16"]
                mu_b_f32 = sb["mu_fp16"]
                dmu_hat = Q4.fwht256(mu_s_f32 - mu_b_f32)           # original-domain mean-diff reconstruction
                mean_err_rel = float(np.linalg.norm(dmu_hat - dmu) / max(np.linalg.norm(dmu), 1e-30))
                dev_hat = np.stack([Q4.fwht256(ss["y_hat_rot"][t] - sb["y_hat_rot"][t]) for t in range(e - s)], axis=0)
                dev_err_rel = float(np.linalg.norm((dev_hat - dev).astype(np.float64)) /
                                    max(np.linalg.norm(dev.astype(np.float64)), 1e-30))
                rec_total_check = float(np.linalg.norm((dmu_hat[None, :, :] + dev_hat - delta_hat[s:e])))
                q4_out["sealed_block_stats"].append({
                    "block": j, "start": s, "end": e,
                    "n_steered_tokens": int(max(0, e - max(s, T_PROMPT))),
                    "delta_energy_total": e_total,
                    "delta_energy_mean_channel": e_mean,
                    "delta_energy_dev_channel": e_dev,
                    "mean_channel_energy_fraction": e_mean / max(e_total, 1e-30),
                    "delta_true_block_mean_norm": float(np.linalg.norm(dmu)),
                    "mean_channel_err_rel": mean_err_rel,
                    "dev_channel_err_rel": dev_err_rel,
                    "recon_sum_check": rec_total_check,
                    "steer_scale_fp16_max": float(ss["scale_fp16"].max()),
                    "base_scale_fp16_max": float(sb["scale_fp16"].max()),
                    "steer_recon_token_rel_mean": token_rel(xhs, ksf, s, e)["rel_mean"],
                    "base_recon_token_rel_mean": token_rel(xhb, kbf, s, e)["rel_mean"],
                })
            # 异常/scale：块2 中 prompt 段(272..336) vs 纯块1(144..272) 误差、decode sealed 段 337..400 误差
            if BOUNDARY_BLOCK is not None:
                bb = SEAL_BLOCKS[BOUNDARY_BLOCK]
                q4_out["boundary_block_prompt_tokens"] = token_rel(xhs, ksf, bb[0], T_PROMPT)
                q4_out["boundary_block_steered_tokens"] = token_rel(xhs, ksf, T_PROMPT, bb[1])
                q4_out["pure_block1_prompt_tokens_steer"] = token_rel(xhs, ksf, *SEAL_BLOCKS[1])
            # --- lossless ---
            lb = lossless_sim_seq(kb_u16, layer, 0 if kind == "k" else 1)
            ls = lossless_sim_seq(ks_u16, layer, 0 if kind == "k" else 1)
            dl_bf = ls["input_bf16_f32"] - lb["input_bf16_f32"]
            dlh = ls["decoded_f32"] - lb["decoded_f32"]
            d_fp16 = ksf - kbf
            loss_out = {
                "codec_bit_exact_bf16": bool(np.array_equal(ls["decoded_bf16_bits"], ls["input_bf16_bits"]) and
                                             np.array_equal(lb["decoded_bf16_bits"], lb["input_bf16_bits"])),
                "delta_fidelity_vs_bf16_input_decode": {
                    "rel_l2": rel_l2(dlh[T_PROMPT:], dl_bf[T_PROMPT:]),
                    "cosine": cosine(dlh[T_PROMPT:], dl_bf[T_PROMPT:]),
                },
                "delta_fidelity_vs_fp16_engine_decode": {
                    "rel_l2": rel_l2(dlh[T_PROMPT:], d_fp16[T_PROMPT:]),
                    "cosine": cosine(dlh[T_PROMPT:], d_fp16[T_PROMPT:]),
                    "token": token_rel(dlh, d_fp16, T_PROMPT, T_TOTAL),
                },
                "fp16_to_bf16_conversion_delta": {
                    "rel_l2": rel_l2(dl_bf[T_PROMPT:], d_fp16[T_PROMPT:]),
                    "cosine": cosine(dl_bf[T_PROMPT:], d_fp16[T_PROMPT:]),
                },
                "pages_base": {"n_pages": lb["n_pages"], "n_raw_pages": lb["n_raw_pages"],
                               "n_esc_total": lb["n_esc_total"], "total_bytes": lb["total_bytes"]},
                "pages_steer": {"n_pages": ls["n_pages"], "n_raw_pages": ls["n_raw_pages"],
                                "n_esc_total": ls["n_esc_total"], "total_bytes": ls["total_bytes"]},
                "boundary_page": [],
            }
            for pgi, h in enumerate(ls["headers"]):
                if h.token_start < T_PROMPT < h.token_start + h.n_cells:
                    hb = lb["headers"][pgi]
                    loss_out["boundary_page"].append({
                        "page_idx": pgi, "token_start": int(h.token_start), "n_cells": int(h.n_cells),
                        "steer_n_esc": int(h.n_esc), "steer_raw": bool(h.flags & 1),
                        "base_n_esc": int(hb.n_esc), "base_raw": bool(hb.flags & 1),
                    })
            # escape 保真：escaped tokens 在 BF16 输入上 bit-exact，非 escaped 4-bit 主码有损
            esc_idx = set()
            for pgi, h in enumerate(ls["headers"]):
                if h.n_esc > 0 and not (h.flags & 1):
                    esc_idx.add(pgi)
            loss_out["pages_with_escapes"] = sorted(esc_idx)
            # --- attention ΔO（q4 与 lossless 各自；用 steer Q）---
            qf = q_steer.astype(np.float32)
            att_out = {}
            for codec, kb_hat, vb_hat, ks_hat, vs_hat in [
                ("q4", None, None, None, None),  # filled below
            ]:
                pass
            # 收集 K/V 两 kind 需在循环外汇总；先保存单 kind 结果
            layer_out["kv"][kind] = {"q4": fmt_stats(q4_out), "lossless": fmt_stats(loss_out), "delta_true": d_seq}
        # attention 汇总（需要 K 与 V 同时）
        att = {}
        for codec in ("q4", "lossless"):
            kq_b = load_raw("base", layer, "k")
            kq_s = load_raw("steer", layer, "k")
            vq_b = load_raw("base", layer, "v")
            vq_s = load_raw("steer", layer, "v")
            if codec == "q4":
                bk = q4_sim_seq(f16(kq_b), table)["x_hat"]
                bk_s = q4_sim_seq(f16(kq_s), table)["x_hat"]
                bv = q4_sim_seq(f16(vq_b), table)["x_hat"]
                bv_s = q4_sim_seq(f16(vq_s), table)["x_hat"]
            else:
                bk = lossless_sim_seq(kq_b, layer, 0)["decoded_f32"]
                bk_s = lossless_sim_seq(kq_s, layer, 0)["decoded_f32"]
                bv = lossless_sim_seq(vq_b, layer, 1)["decoded_f32"]
                bv_s = lossless_sim_seq(vq_s, layer, 1)["decoded_f32"]
            qf = q_steer.astype(np.float32)
            o_b = M.attention_output(qf, f16(kq_b), f16(vq_b))
            o_s = M.attention_output(qf, f16(kq_s), f16(vq_s))
            o_bh = M.attention_output(qf, bk, bv)
            o_sh = M.attention_output(qf, bk_s, bv_s)
            dO = o_s - o_b
            dOh = o_sh - o_bh
            # rows decode [T_PROMPT, T_TOTAL)
            def rows_stats(a, b, r0, r1):
                """行区间内 ΔO 保真与绝对误差。"""
                aa = a[r0:r1].astype(np.float64).reshape(r1 - r0, -1)
                bb = b[r0:r1].astype(np.float64).reshape(r1 - r0, -1)
                num = np.linalg.norm(aa - bb, axis=1)
                den = np.maximum(np.linalg.norm(bb, axis=1), 1e-30)
                rel = num / den
                cos = np.sum(aa * bb, axis=1) / np.maximum(np.linalg.norm(aa, axis=1) * np.linalg.norm(bb, axis=1), 1e-30)
                return {"n_rows": int(r1 - r0), "rel_mean": float(rel.mean()), "rel_p95": float(np.percentile(rel, 95)),
                        "rel_max": float(rel.max()), "cos_mean": float(cos.mean()), "cos_min": float(cos.min())}
            seg = {}
            for label, r0, r1 in [("decode_all", T_PROMPT, T_TOTAL), ("decode_sealed", T_PROMPT, SEAL_BLOCKS[-1][1]),
                                  ("tail_raw", SEAL_BLOCKS[-1][1], T_TOTAL)]:
                seg[label] = {
                    "delta_O_fidelity": rows_stats(dOh, dO, r0, r1),
                    "abs_O_steer_rel": rows_stats(o_sh, o_s, r0, r1),
                    "delta_O_mag_rel_mean": float(np.linalg.norm(dO[r0:r1].astype(np.float64).reshape(r1 - r0, -1), axis=1).mean() /
                                                   max(np.linalg.norm(o_s[r0:r1].astype(np.float64).reshape(r1 - r0, -1), axis=1).mean(), 1e-30)),
                }
            att[codec] = seg
        layer_out["attention"] = fmt_stats(att)
        res["layers"][str(layer)] = layer_out
        log(f"layer {layer} done ({time.time()-t0:.1f}s)")

    # ---- 混合块扫描：块 2 尾部 m 个 token 替换为 steer 版本（m=0..63）----
    scan = {}
    for layer in AFFECTED:
        scan[str(layer)] = {}
        for kind in KINDS:
            kbf = f16(load_raw("base", layer, kind))
            ksf = f16(load_raw("steer", layer, kind))
            s, e = SEAL_BLOCKS[BOUNDARY_BLOCK]
            blk_b = kbf[s:e].copy()
            blk_s = ksf[s:e].copy()
            arr = []
            for m in (0, 16, 32, 48, 63):
                blk = blk_b.copy()
                if m > 0:
                    blk[128 - m:] = blk_s[128 - m:]
                enc = Q4.encode_block(blk, table)
                dec = Q4.decode_block(enc["codes"], enc["scale_fp16"], enc["mean_fp16"], table)
                rel_tok = np.linalg.norm((dec - blk).reshape(128, -1), axis=1) / np.maximum(
                    np.linalg.norm(blk.reshape(128, -1), axis=1), 1e-30)
                arr.append({
                    "m_steered_tail_tokens": m,
                    "total_rel_l2": rel_l2(dec, blk),
                    "w1_part_rel_l2": rel_l2(dec[:128 - m], blk[:128 - m]) if m < 128 else 0.0,
                    "w2_part_rel_l2": rel_l2(dec[128 - m:], blk[128 - m:]) if m > 0 else 0.0,
                    "token_rel_mean": float(rel_tok.mean()),
                    "token_rel_max": float(rel_tok.max()),
                    "scale_fp16_max": float(enc["scale_fp16"].astype(np.float32).max()),
                    "scale_fp16_mean": float(enc["scale_fp16"].astype(np.float32).mean()),
                })
            scan[str(layer)][kind] = arr
    res["mixed_block_scan"] = scan
    res["elapsed_s"] = round(time.time() - t0, 1)
    REPORTS.mkdir(parents=True, exist_ok=True)
    out_json = REPORTS / "t5b_injection_consistency.json"
    out_json.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"wrote {out_json} ({out_json.stat().st_size} B) elapsed={time.time()-t0:.1f}s")
    write_md(res)


def write_md(res: dict) -> None:
    """写可读 Markdown 摘要。"""
    L: list[str] = []
    L.append("# T5b 注入轨迹块级自洽性测量（真实 STEER 轨迹 + seal4 编解码离线分析）")
    L.append("")
    L.append("> 生成时间：" + res["generated_at"])
    L.append("> 数据：`data/generated/seal4/t5b/{base,steer}/`（p05 337-token prompt + 300 个 forced decode tokens；"
             "base 无 STEER / steer=layer 19 slot 71 c=0.3；层 3/15/27/39；实验构建=Strata `1b8cdc44` + 本地仅 dump 用的 "
             "`STRATA_KV_DUMP_DECODE` 钩子，未发布；prompt 段与 T1 p05 金标准逐字节一致）。")
    L.append("> 帧：P=16, W=256, B=128, Δ=192；T=637 → sealed blocks = [16,144), [144,272), [272,400)，"
             "block 2 跨 prompt→decode 边界（272..336 未注入 + 337..399 已注入）= 天然 W1→W2 混合块；tail [400,637) 保持 FP16 raw。")
    L.append("")
    c = res["control"]
    L.append("## 1. 对照与真实性")
    for layer in ("3", "15", "27", "39"):
        r = c[layer]
        L.append(f"- 层 {layer}：K/V all_equal={r['k']['all_bit_equal']}/{r['v']['all_bit_equal']} "
                 f"prompt_eq={r['k']['prompt_bit_equal']}/{r['v']['prompt_bit_equal']} "
                 f"decode_eq={r['k']['decode_bit_equal']}/{r['v']['decode_bit_equal']} "
                 f"变化 token 数 K/V={r['k']['n_decode_tokens_changed']}/{r['v']['n_decode_tokens_changed']} "
                 f"max|Δ| K/V={r['k']['max_abs_diff_decode']}/{r['v']['max_abs_diff_decode']}")
    L.append(f"- base prompt 段与 T1 金标准 p05 逐字节一致：{c['base_prompt_equals_T1_p05']}")
    L.append("")
    L.append("## 2. Δ 空间保真（decode 区间 337..636；`rel_l2 = ||Δ̂−Δ||/||Δ||`）")
    L.append("")
    L.append("| 层 | KV | 编码 | decode-all rel_l2 | cosine | token rel mean/p95/max | sealed-decode rel_l2 | raw-tail rel_l2 |")
    L.append("|---|---|---|---:|---:|---|---:|---:|")
    for layer in ("27", "39"):
        for kind in ("k", "v"):
            q4 = res["layers"][layer]["kv"][kind]["q4"]
            df = q4["delta_fidelity_decode_all"]
            t = df["token"]
            sd = q4["delta_fidelity_decode_sealed"]
            rt = q4["delta_fidelity_decode_raw_tail"]
            L.append(f"| {layer} | {kind.upper()} | seal4_q4 | {df['rel_l2']:.4g} | {df['cosine']:.4g} | "
                     f"{t['rel_mean']:.4g}/{t['rel_p95']:.4g}/{t['rel_max']:.4g} | {sd['rel_l2']:.4g} | {rt['rel_l2']:.3g} |")
            lo = res["layers"][layer]["kv"][kind]["lossless"]
            df2 = lo["delta_fidelity_vs_fp16_engine_decode"]
            t2 = df2["token"]
            L.append(f"| {layer} | {kind.upper()} | seal4_lossless | {df2['rel_l2']:.4g} | {df2['cosine']:.4g} | "
                     f"{t2['rel_mean']:.4g}/{t2['rel_p95']:.4g}/{t2['rel_max']:.4g} | — | — |")
    L.append("")
    L.append("## 3. BMS 均值通道分解（block 2 [272,400)，天然混合块）")
    L.append("")
    L.append("| 层 | KV | Δ 能量 mean 通道占比 | mean 通道 err_rel | dev 通道 err_rel | steer/base scale max | recon 和自洽 |")
    L.append("|---|---|---:|---:|---:|---|---:|")
    for layer in ("27", "39"):
        for kind in ("k", "v"):
            st = res["layers"][layer]["kv"][kind]["q4"]["sealed_block_stats"][BOUNDARY_BLOCK]
            L.append(f"| {layer} | {kind.upper()} | {st['mean_channel_energy_fraction']:.4g} | "
                     f"{st['mean_channel_err_rel']:.4g} | {st['dev_channel_err_rel']:.4g} | "
                     f"{st['steer_scale_fp16_max']:.4g}/{st['base_scale_fp16_max']:.4g} | {st['recon_sum_check']:.2e} |")
    L.append("")
    L.append("## 4. attention ΔO 保真（Q=steer Q，fp32 参考；decode rows）")
    L.append("")
    L.append("| 层 | 编码 | decode-all ΔO rel_l2 | cos mean/min | |ΔO|/|O| mean | sealed-decode ΔO rel_l2 |")
    L.append("|---|---|---:|---|---:|---:|")
    for layer in ("27", "39"):
        for codec in ("q4", "lossless"):
            s = res["layers"][layer]["attention"][codec]["decode_all"]
            f = s["delta_O_fidelity"]
            sd = res["layers"][layer]["attention"][codec]["decode_sealed"]["delta_O_fidelity"]
            L.append(f"| {layer} | {codec} | {f['rel_mean']:.4g} | {f['cos_mean']:.4g}/{f['cos_min']:.4g} | "
                     f"{s['delta_O_mag_rel_mean']:.4g} | {sd['rel_mean']:.4g} |")
    L.append("")
    L.append("## 5. 混合块扫描（block2 尾部 m 个 token 替换为 steer 值；seal4_q4）")
    L.append("")
    L.append("| 层 | KV | m | total rel_l2 | W1 段 | W2 段 | scale max |")
    L.append("|---|---|---:|---:|---:|---:|---:|")
    for layer in ("27", "39"):
        for kind in ("k", "v"):
            for row in res["mixed_block_scan"][layer][kind]:
                L.append(f"| {layer} | {kind.upper()} | {row['m_steered_tail_tokens']} | {row['total_rel_l2']:.4g} | "
                         f"{row['w1_part_rel_l2']:.4g} | {row['w2_part_rel_l2']:.4g} | {row['scale_fp16_max']:.4g} |")
    L.append("")
    L.append("## 6. 异常 token / escape 对比（lossless）")
    L.append("")
    for layer in ("27", "39"):
        for kind in ("k", "v"):
            lo = res["layers"][layer]["kv"][kind]["lossless"]
            L.append(f"- 层 {layer} {kind.upper()}：codec bit-exact(BF16)={lo['codec_bit_exact_bf16']}；"
                     f"base pages={lo['pages_base']['n_pages']} raw={lo['pages_base']['n_raw_pages']} esc={lo['pages_base']['n_esc_total']}；"
                     f"steer pages={lo['pages_steer']['n_pages']} raw={lo['pages_steer']['n_raw_pages']} esc={lo['pages_steer']['n_esc_total']}；"
                     f"边界页={lo['boundary_page']}；有 escape 页={lo['pages_with_escapes']}")
    L.append("")
    L.append("## 7. 结论口径")
    L.append("- 这是**离线**对真实注入轨迹 KV 的编解码/注意力复算（dump 来自本地实验构建）；未在 `--kv seal4_q4` 真机内直接读取解码后 KV，真机 4-bit 路径与离线模拟的差异（如 fp16 staging）仅由 T3/T5 已测边界覆盖。")
    L.append("- 不先设硬阈值；阈值/是否纳入门控由人类裁决。")
    L.append(f"- 耗时 {res.get('elapsed_s')} s。")
    (REPORTS / "t5b_injection_consistency.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
