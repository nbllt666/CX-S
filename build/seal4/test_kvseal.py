#!/usr/bin/env python3
"""T2 KVSeal 式无损页格式：Python 参考自测 + 向量导出 + CUDA 交叉校验 + 压缩率读数落盘。

执行内容（全部落盘留证据）：
  1. Python 参考 `kvseal_ref.py`：真实 KV（fp16->bf16 RNE 转换后）+ 合成 Gaussian BF16 + 均匀随机 BF16
     的逐页/逐值 100% bit-exact 重建；边界用例（n_esc=512/513、特殊值、部分页、全零、强制 RAW）；
     损坏页/越界/截断错误路径；重复编码一致。
  2. 导出向量套件 `build/seal4/kvseal_vectors/`（cases.tsv + input/page bin + manifest），供 C++/CUDA 测试
     逐字节交叉校验。
  3. 调用 WSL 独立编译/运行 `build/seal4/kv_seal4_lossless_test`（不接入 CMake），日志：
     `data/reports/seal4/kvseal_cuda_build.log` / `kvseal_cuda_test.log`；Python 再独立校验 C++ 输出页。
  4. 压缩率读数：真实 KV 与随机 BF16 分开；fp16->bf16 转换误差单列参考；全部汇总写入
     `data/reports/seal4/kvseal_codec.json`，Python 日志写入 `data/reports/seal4/kvseal_test.log`。

运行：`/c/Python314/python.exe build/seal4/test_kvseal.py`（Windows Python；CUDA 经 WSL Ubuntu-24.04 调用）。
可选 `--skip-cuda`（仅调 Python 测试；最终交付为完整运行）。
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
import traceback
from pathlib import Path

import numpy as np

SEAL4_DIR = Path(__file__).resolve().parent
ROOT = SEAL4_DIR.parents[1]
if str(SEAL4_DIR) not in sys.path:
    sys.path.insert(0, str(SEAL4_DIR))

import kvseal_ref as ref  # noqa: E402
import metrics as t1_metrics  # noqa: E402  (T1 指标实现，复用 reconstruction_metrics 一致公式)

DUMP_ROOT = ROOT / "data" / "generated" / "seal4" / "kv_dump"
GOLDEN_ROOT = ROOT / "data" / "generated" / "seal4" / "golden"
REPORT_DIR = ROOT / "data" / "reports" / "seal4"
TEST_LOG = REPORT_DIR / "kvseal_test.log"
CUDA_BUILD_LOG = REPORT_DIR / "kvseal_cuda_build.log"
CUDA_TEST_LOG = REPORT_DIR / "kvseal_cuda_test.log"
CUDA_RESULT_JSON = REPORT_DIR / "kvseal_cuda_result.json"
CODEC_JSON = REPORT_DIR / "kvseal_codec.json"
VECTORS_DIR = SEAL4_DIR / "kvseal_vectors"
CPP_OUT_DIR = VECTORS_DIR / "cpp_out"
CUDA_BIN = SEAL4_DIR / "kv_seal4_lossless_test"

REAL_KV_TARGET_RATIO = 1.20
UNIFORM_SEED = 20261220


class Logger:
    """终端 + 日志文件双写（带时间戳/级别/耗时）。"""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._f = path.open("w", encoding="utf-8")
        self._t0 = time.time()
        self._last = self._t0

    def _write(self, level: str, msg: str) -> None:
        now = time.time()
        line = (f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} "
                f"(elapsed={now - self._t0:.3f}s, step={now - self._last:.3f}s)")
        self._last = now
        print(line, flush=True)
        self._f.write(line + "\n")
        self._f.flush()

    def info(self, msg: str) -> None:
        """信息日志。"""
        self._write("INFO", msg)

    def error(self, msg: str) -> None:
        """错误日志。"""
        self._write("ERROR", msg)

    def close(self) -> None:
        """关闭日志文件。"""
        self._f.close()


def sha256_bytes(data: bytes) -> str:
    """bytes sha256。"""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """文件 sha256（分块读取）。"""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fp16_bits_to_f32(u16: np.ndarray) -> np.ndarray:
    """FP16 原始位型（uint16） -> float32 数值（精确）。"""
    return np.ascontiguousarray(u16, dtype=np.uint16).view(np.float16).astype(np.float32)


def input_escape_fraction(vals_u16: np.ndarray) -> float:
    """输入 BF16 位型中指数不在 EXP_TABLE（0..14）的比例（即需要逃逸的值比例）。"""
    arr = np.asarray(vals_u16, dtype=np.uint16)
    exp = (arr >> np.uint16(7)) & np.uint16(0xFF)
    in_table = np.isin(exp, np.array(ref.EXP_TABLE, dtype=np.uint16))
    return float(np.count_nonzero(~in_table)) / float(arr.size) if arr.size else 0.0


def load_real_bf16(run: str, layer: int, part: str) -> tuple[np.ndarray, int, np.ndarray]:
    """读取真实 KV dump 并转换：返回 (bf16 uint16 [T,HKV,HD], T, fp16 原始位型 uint16 [T,HKV,HD])。"""
    run_dir = DUMP_ROOT / run
    meta = json.loads((run_dir / "engine_meta.json").read_text(encoding="utf-8"))
    T = int(meta["tokens"])
    hkv = int(meta["geometry"]["n_head_kv"])
    hd = int(meta["geometry"]["head_dim"])
    if hkv != ref.KV_HEADS or hd != ref.HEAD_DIM:
        raise RuntimeError(f"unexpected geometry {hkv}/{hd}")
    bits = np.fromfile(run_dir / f"{part}_layer{layer}.bin", dtype="<u2").reshape(T, hkv, hd).astype(np.uint16)
    bf = ref.fp16_bits_to_bf16_bits(bits)
    return bf, T, bits


def encode_and_check_sequence(
    tokens_bf16: np.ndarray, layer: int, kv: int, token_start_base: int = 0, force_raw: bool = False
) -> dict:
    """逐页编码+解码校验；返回页列表与逐页/逐值 bit-exact 证据。"""
    T = int(tokens_bf16.shape[0])
    pages: list[bytes] = []
    decoded_chunks: list[np.ndarray] = []
    mismatched_pages = 0
    mismatched_values = 0
    headers_ok = True
    values_checked = 0
    t0 = 0
    while t0 < T:
        n = min(ref.PAGE_CELLS, T - t0)
        exp_vals = ref.token_slice_to_page_values(tokens_bf16[t0:t0 + n])
        page = ref.encode_page(
            exp_vals, layer=layer, kv=kv, token_start=token_start_base + t0, n_cells=n, force_raw=force_raw)
        pages.append(page)
        vals, hdr = ref.decode_page(page)
        if not np.array_equal(vals, exp_vals):
            mismatched_pages += 1
            mismatched_values += int(np.count_nonzero(vals != exp_vals))
        if not (
            hdr.layer == layer and hdr.kv == kv and hdr.token_start == token_start_base + t0
            and hdr.n_cells == n and hdr.total_bytes == len(page) and hdr.n_values == exp_vals.size
        ):
            headers_ok = False
        decoded_chunks.append(ref.page_values_to_token_slice(vals, n))
        values_checked += int(exp_vals.size)
        t0 += n
    if decoded_chunks:
        dec = np.ascontiguousarray(np.concatenate(decoded_chunks, axis=0))
        seq_equal = bool(np.array_equal(dec, tokens_bf16))
    else:
        seq_equal = True
    return {
        "pages": pages,
        "pages_checked": len(pages),
        "values_checked": values_checked,
        "mismatched_pages": mismatched_pages,
        "mismatched_values": mismatched_values,
        "headers_ok": headers_ok,
        "sequence_equal": seq_equal,
    }


def aggregate_entries(entries: list[dict]) -> dict:
    """把多层（或单层）kv 统计合并为加权汇总（token-layer 单位）。"""
    total_bytes = sum(int(e["kv"]["total_bytes"]) for e in entries)
    total_values = sum(int(e["kv"]["n_values"]) for e in entries)
    total_tokens_layer = sum(int(e["kv"]["n_tokens"]) for e in entries)
    total_escapes = sum(int(e["kv"]["total_escapes"]) for e in entries)
    n_pages = sum(int(e["kv"]["n_pages"]) for e in entries)
    n_pages_full = sum(int(e["kv"]["n_pages_full"]) for e in entries)
    n_pages_compressed = sum(int(e["kv"]["n_pages_compressed"]) for e in entries)
    n_pages_raw = sum(int(e["kv"]["n_pages_raw"]) for e in entries)
    n_pages_raw_full = sum(int(e["kv"]["n_pages_raw_full"]) for e in entries)
    raw_bytes = sum(int(e["kv"]["raw_bytes"]) for e in entries)
    page_sizes = []
    for e in entries:
        pb = e["kv"]["page_bytes"]
        if pb.get("min") is not None:
            page_sizes.extend([int(pb["min"]), int(pb["max"])])
    bpt = float(total_bytes) / float(total_tokens_layer) if total_tokens_layer else 0.0
    ratio = float(ref.REF_BYTES_PER_TOKEN_LAYER) / bpt if bpt > 0 else 0.0
    return {
        "n_layers": len(entries),
        "n_tokens_layer": total_tokens_layer,
        "n_values": total_values,
        "n_pages": n_pages,
        "n_pages_full": n_pages_full,
        "n_pages_compressed": n_pages_compressed,
        "n_pages_raw": n_pages_raw,
        "n_pages_raw_full": n_pages_raw_full,
        "raw_page_ratio_full_only": float(n_pages_raw_full) / float(n_pages_full) if n_pages_full else 0.0,
        "page_count_ratio_compressed": float(n_pages_compressed) / float(n_pages) if n_pages else 0.0,
        "page_count_ratio_raw": float(n_pages_raw) / float(n_pages) if n_pages else 0.0,
        "raw_bytes_ratio": float(raw_bytes) / float(total_bytes) if total_bytes else 0.0,
        "total_bytes": total_bytes,
        "total_escapes": total_escapes,
        "escape_ratio_per_value": float(total_escapes) / float(total_values) if total_values else 0.0,
        "input_escape_ratio_per_value": float(
            sum(int(e.get("input_escape_values", 0)) for e in entries)) / float(total_values) if total_values else 0.0,
        "bytes_per_token_layer": bpt,
        "ref_bytes_per_token_layer": float(ref.REF_BYTES_PER_TOKEN_LAYER),
        "compression_ratio": ratio,
        "page_bytes_min": int(min(page_sizes)) if page_sizes else None,
        "page_bytes_max": int(max(page_sizes)) if page_sizes else None,
        "page_bytes_mean": float(total_bytes) / float(n_pages) if n_pages else None,
    }


# ---------------------------------------------------------------------------------------------------- Python tests
def run_python_tests(log: Logger) -> dict:
    """执行 Python 参考的自测、重建、统计与错误路径测试；返回结构化结果。"""
    checks: list[dict] = []

    def record(name: str, ok: bool, detail: str = "") -> bool:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            log.error(f"check FAIL {name}: {detail}")
        return bool(ok)

    # ---- constants / tables / CRC
    tinfo = ref.tables_info()
    record("tables_json_consistent", bool(tinfo.get("present") and tinfo.get("consistent")),
           json.dumps(tinfo, ensure_ascii=False))
    record("header_size_32", ref.HEADER_STRUCT.size == 32 and ref.HEADER_BYTES == 32, f"struct={ref.HEADER_STRUCT.size}")
    record("crc32_vector", ref.crc32_bytes(b"123456789") == 0xCBF43926 and ref.crc32_bytes(b"") == 0,
           f"crc={ref.crc32_bytes(b'123456789'):#010x}")
    sizes_ok = (
        ref.compressed_payload_bytes(0) == 12288 and ref.compressed_page_bytes(0) == 12320
        and ref.compressed_page_bytes(1) == 12324 and ref.compressed_page_bytes(512) == 13344
        and ref.raw_page_bytes(16) == 16416 and ref.raw_page_bytes(5) == 5152
        and ref.bf16_bytes_per_token_part() == 1024.0 and ref.bf16_bytes_per_token_layer() == 2048.0
    )
    record("sizes_and_billing", sizes_ok, "compressed/raw page sizes + 1024/2048 B/token/layer")
    record("magic_ascii", ref.MAGIC_BYTES == b"S4L1" and ref.MAGIC == 0x314C3453, f"magic={ref.MAGIC:#010x}")

    # ---- BF16 conversion helpers vs T1 golden
    gauss_kf32 = np.load(GOLDEN_ROOT / "gauss_k_f32.npy")
    gauss_vf32 = np.load(GOLDEN_ROOT / "gauss_v_f32.npy")
    gauss_kbf = np.load(GOLDEN_ROOT / "gauss_k_bf16_bits.npy")
    gauss_vbf = np.load(GOLDEN_ROOT / "gauss_v_bf16_bits.npy")
    conv_k_ok = bool(np.array_equal(ref.f32_to_bf16_bits(gauss_kf32), gauss_kbf))
    conv_v_ok = bool(np.array_equal(ref.f32_to_bf16_bits(gauss_vf32), gauss_vbf))
    record("f32_to_bf16_matches_golden_k", conv_k_ok, "gauss_k_f32 -> gauss_k_bf16_bits exact")
    record("f32_to_bf16_matches_golden_v", conv_v_ok, "gauss_v_f32 -> gauss_v_bf16_bits exact")
    # fp16 -> bf16 spot values
    f16_cases = np.array([0x3C00, 0xC000, 0x3C01, 0x7BFF, 0x0000, 0x8000, 0x7C00, 0xFC00, 0x7E00], dtype=np.uint16)
    bf_cases = ref.fp16_bits_to_bf16_bits(f16_cases)
    # 1.0->0x3F80, -2.0->0xC000, 1.0009765625->1.0(0x3F80 RNE down), fp16max 65504->0x4780 (nearest bf16 65536), 0->0, -0->0x8000, +inf->0x7F80, -inf->0xFF80, NaN->0x7FC0
    expected_bf = np.array([0x3F80, 0xC000, 0x3F80, 0x4780, 0x0000, 0x8000, 0x7F80, 0xFF80, 0x7FC0], dtype=np.uint16)
    record("fp16_to_bf16_spot_cases", bool(np.array_equal(bf_cases, expected_bf)),
           f"got={[hex(int(x)) for x in bf_cases]}")
    nan_f32 = np.array([np.nan], dtype=np.float32)
    record("f32_to_bf16_nan_preserved", int(ref.f32_to_bf16_bits(nan_f32)[0]) == 0x7FC0,
           f"nan_bf16={hex(int(ref.f32_to_bf16_bits(nan_f32)[0]))}")

    # ---- real KV all runs/layers: conversion error (separate) + bit-exact + compression stats
    index = json.loads((DUMP_ROOT / "index.json").read_text(encoding="utf-8"))
    real_runs_out: list[dict] = []
    conv_per_layer: list[dict] = []
    conv_orig_parts: list[np.ndarray] = []
    conv_recon_parts: list[np.ndarray] = []
    real_pages_checked = 0
    real_values_checked = 0
    real_mismatched_pages = 0
    real_mismatched_values = 0
    real_headers_ok = True
    real_seq_ok = True
    real_hash = hashlib.sha256()
    all_layer_entries: list[dict] = []

    for run_entry in index["runs"]:
        run = run_entry["run"]
        run_dir = DUMP_ROOT / run
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        meta = json.loads((run_dir / "engine_meta.json").read_text(encoding="utf-8"))
        T = int(meta["tokens"])
        layers = [int(x) for x in manifest["layers"]]
        run_layer_entries: list[dict] = []
        for layer in layers:
            bf_k, _, bits_k = load_real_bf16(run, layer, "k")
            bf_v, _, bits_v = load_real_bf16(run, layer, "v")
            assert bf_k.shape[0] == T and bf_v.shape[0] == T
            # ---- fp16 -> bf16 conversion error (lossy, separate; NOT part of codec lossless guarantee)
            orig_k_f32 = fp16_bits_to_f32(bits_k)
            orig_v_f32 = fp16_bits_to_f32(bits_v)
            rec_k_f32 = ref.bf16_bits_to_f32(bf_k)
            rec_v_f32 = ref.bf16_bits_to_f32(bf_v)
            m_k = t1_metrics.reconstruction_metrics(orig_k_f32, rec_k_f32)
            m_v = t1_metrics.reconstruction_metrics(orig_v_f32, rec_v_f32)
            orig_kv = np.concatenate([orig_k_f32.ravel(), orig_v_f32.ravel()])
            rec_kv = np.concatenate([rec_k_f32.ravel(), rec_v_f32.ravel()])
            m_kv = t1_metrics.reconstruction_metrics(orig_kv, rec_kv)
            for m, o, r in ((m_k, orig_k_f32, rec_k_f32), (m_v, orig_v_f32, rec_v_f32), (m_kv, orig_kv, rec_kv)):
                m["changed_value_fraction"] = float(np.count_nonzero(o != r)) / float(o.size)
            conv_orig_parts.append(orig_kv)
            conv_recon_parts.append(rec_kv)
            conv_per_layer.append({"run": run, "layer": layer, "tokens": T, "k": m_k, "v": m_v, "kv": m_kv})

            # ---- codec bit-exact on BF16 inputs (K and V separately)
            ek = encode_and_check_sequence(bf_k, layer=layer, kv=0)
            ev = encode_and_check_sequence(bf_v, layer=layer, kv=1)
            for seq_res in (ek, ev):
                real_pages_checked += int(seq_res["pages_checked"])
                real_values_checked += int(seq_res["values_checked"])
                real_mismatched_pages += int(seq_res["mismatched_pages"])
                real_mismatched_values += int(seq_res["mismatched_values"])
                real_headers_ok = real_headers_ok and bool(seq_res["headers_ok"])
                real_seq_ok = real_seq_ok and bool(seq_res["sequence_equal"])
                for p in seq_res["pages"]:
                    real_hash.update(p)
            # ---- stats
            ks = ref.analyze_pages(ek["pages"], T, ref_bytes_per_token=ref.REF_BYTES_PER_TOKEN_PART)
            vs = ref.analyze_pages(ev["pages"], T, ref_bytes_per_token=ref.REF_BYTES_PER_TOKEN_PART)
            kv = ref.combine_kv_stats(ks, vs)
            # input escape fractions (honest: for RAW pages stored n_esc=0, input fraction still reported)
            esc_in_k = int(round(input_escape_fraction(bf_k) * bf_k.size))
            esc_in_v = int(round(input_escape_fraction(bf_v) * bf_v.size))
            ks["input_escape_ratio_per_value"] = input_escape_fraction(bf_k)
            vs["input_escape_ratio_per_value"] = input_escape_fraction(bf_v)
            kv["input_escape_ratio_per_value"] = float(esc_in_k + esc_in_v) / float(bf_k.size + bf_v.size)
            kv["input_escape_values"] = esc_in_k + esc_in_v
            entry = {
                "run": run,
                "layer": layer,
                "tokens": T,
                "bit_exact": {
                    "pages_checked": ek["pages_checked"] + ev["pages_checked"],
                    "values_checked": ek["values_checked"] + ev["values_checked"],
                    "mismatched_pages": ek["mismatched_pages"] + ev["mismatched_pages"],
                    "mismatched_values": ek["mismatched_values"] + ev["mismatched_values"],
                    "headers_ok": bool(ek["headers_ok"] and ev["headers_ok"]),
                    "sequence_equal": bool(ek["sequence_equal"] and ev["sequence_equal"]),
                },
                "input_escape_values": esc_in_k + esc_in_v,
                "input_escape_ratio_per_value": kv["input_escape_ratio_per_value"],
                "k": ks,
                "v": vs,
                "kv": kv,
            }
            run_layer_entries.append(entry)
            all_layer_entries.append(kv)
            log.info(
                f"real {run} L{layer} T={T}: bf16 codec bit-exact pages={ek['pages_checked'] + ev['pages_checked']} "
                f"ratio={kv['compression_ratio']:.4f} bpt={kv['bytes_per_token']:.2f} "
                f"esc_ratio={kv['escape_ratio_per_value']:.5f} input_esc={kv['input_escape_ratio_per_value']:.5f} "
                f"raw_full_ratio={kv['raw_page_ratio_full_only']:.4f} pages={kv['n_pages']}"
            )
        run_agg = aggregate_entries(run_layer_entries)
        real_runs_out.append({
            "run": run,
            "prompt_id": manifest.get("prompt_id"),
            "lang": manifest.get("lang"),
            "tokens": T,
            "layers": run_layer_entries,
            "aggregate": run_agg,
        })
        log.info(f"real run {run}: weighted_ratio={run_agg['compression_ratio']:.4f} "
                 f"bpt={run_agg['bytes_per_token_layer']:.2f} raw_ratio={run_agg['page_count_ratio_raw']:.4f}")

    # aggregate conversion error (all values)
    conv_orig_all = np.concatenate(conv_orig_parts)
    conv_recon_all = np.concatenate(conv_recon_parts)
    conv_agg = t1_metrics.reconstruction_metrics(conv_orig_all, conv_recon_all)
    conv_agg["changed_value_fraction"] = float(np.count_nonzero(conv_orig_all != conv_recon_all)) / float(conv_orig_all.size)
    conv_agg["n_values"] = int(conv_orig_all.size)
    conv_note = (
        "fp16->bf16 经 float32 精确转换 + RNE（u = f32 bits; bf16 = (u + 0x7FFF + ((u>>16)&1)) >> 16; NaN 保留）。"
        "该转换有损（fp16 10-bit 尾数 -> bf16 7-bit 尾数），单列参考，不计入 codec 对 BF16 位型的 bit-exact 承诺。"
    )

    real_bit_exact = {
        "pass": bool(real_mismatched_pages == 0 and real_mismatched_values == 0 and real_headers_ok and real_seq_ok),
        "runs_checked": len(real_runs_out),
        "layers_checked": sum(len(r["layers"]) for r in real_runs_out),
        "pages_checked": real_pages_checked,
        "values_checked": real_values_checked,
        "mismatched_pages": real_mismatched_pages,
        "mismatched_values": real_mismatched_values,
        "headers_ok": bool(real_headers_ok),
        "sequence_equal": bool(real_seq_ok),
        "all_pages_sha256": real_hash.hexdigest(),
    }
    record("real_kv_bit_exact_100pct", real_bit_exact["pass"], json.dumps(real_bit_exact, ensure_ascii=False))

    # ---- golden Gaussian BF16 (4 layers x 128 tokens x 2 heads x 256)
    gauss_runs_out: list[dict] = []
    gauss_pages_checked = 0
    gauss_values_checked = 0
    gauss_mismatch_pages = 0
    gauss_mismatch_values = 0
    gauss_entries: list[dict] = []
    gauss_hash = hashlib.sha256()
    for gl in range(int(gauss_kbf.shape[0])):
        k_arr = gauss_kbf[gl]
        v_arr = gauss_vbf[gl]
        T = int(k_arr.shape[0])
        ek = encode_and_check_sequence(k_arr, layer=gl, kv=0)
        ev = encode_and_check_sequence(v_arr, layer=gl, kv=1)
        for seq_res in (ek, ev):
            gauss_pages_checked += int(seq_res["pages_checked"])
            gauss_values_checked += int(seq_res["values_checked"])
            gauss_mismatch_pages += int(seq_res["mismatched_pages"])
            gauss_mismatch_values += int(seq_res["mismatched_values"])
            for p in seq_res["pages"]:
                gauss_hash.update(p)
        ks = ref.analyze_pages(ek["pages"], T, ref_bytes_per_token=ref.REF_BYTES_PER_TOKEN_PART)
        vs = ref.analyze_pages(ev["pages"], T, ref_bytes_per_token=ref.REF_BYTES_PER_TOKEN_PART)
        kv = ref.combine_kv_stats(ks, vs)
        esc_k = int(round(input_escape_fraction(k_arr) * k_arr.size))
        esc_v = int(round(input_escape_fraction(v_arr) * v_arr.size))
        kv["input_escape_values"] = esc_k + esc_v
        kv["input_escape_ratio_per_value"] = float(esc_k + esc_v) / float(k_arr.size + v_arr.size)
        ks["input_escape_ratio_per_value"] = input_escape_fraction(k_arr)
        vs["input_escape_ratio_per_value"] = input_escape_fraction(v_arr)
        gauss_entries.append({"kv": kv, "input_escape_values": esc_k + esc_v})
        gauss_runs_out.append({"golden_layer": gl, "tokens": T, "k": ks, "v": vs, "kv": kv})
    gauss_agg = aggregate_entries(gauss_entries)
    gauss_bit_exact = {
        "pass": bool(gauss_mismatch_pages == 0 and gauss_mismatch_values == 0),
        "layers_checked": len(gauss_runs_out),
        "pages_checked": gauss_pages_checked,
        "values_checked": gauss_values_checked,
        "mismatched_pages": gauss_mismatch_pages,
        "mismatched_values": gauss_mismatch_values,
        "all_pages_sha256": gauss_hash.hexdigest(),
    }
    record("golden_gauss_bf16_bit_exact_100pct", gauss_bit_exact["pass"], json.dumps(gauss_bit_exact))
    log.info(f"golden gauss BF16: ratio={gauss_agg['compression_ratio']:.4f} "
             f"bpt={gauss_agg['bytes_per_token_layer']:.2f} esc_ratio={gauss_agg['escape_ratio_per_value']:.5f}")

    # ---- uniform random BF16 bit patterns (stress: expect RAW fallback / ratio < 1 honestly)
    rng = np.random.default_rng(UNIFORM_SEED)
    rand_k = rng.integers(0, 65536, size=(128, ref.KV_HEADS, ref.HEAD_DIM), dtype=np.uint16)
    rand_v = rng.integers(0, 65536, size=(128, ref.KV_HEADS, ref.HEAD_DIM), dtype=np.uint16)
    rand_T = int(rand_k.shape[0])
    ek = encode_and_check_sequence(rand_k, layer=40, kv=0)
    ev = encode_and_check_sequence(rand_v, layer=40, kv=1)
    rand_ks = ref.analyze_pages(ek["pages"], rand_T, ref_bytes_per_token=ref.REF_BYTES_PER_TOKEN_PART)
    rand_vs = ref.analyze_pages(ev["pages"], rand_T, ref_bytes_per_token=ref.REF_BYTES_PER_TOKEN_PART)
    rand_kv = ref.combine_kv_stats(rand_ks, rand_vs)
    rand_esc_k = int(round(input_escape_fraction(rand_k) * rand_k.size))
    rand_esc_v = int(round(input_escape_fraction(rand_v) * rand_v.size))
    rand_kv["input_escape_values"] = rand_esc_k + rand_esc_v
    rand_kv["input_escape_ratio_per_value"] = float(rand_esc_k + rand_esc_v) / float(rand_k.size + rand_v.size)
    rand_bit_exact = {
        "pass": bool(
            ek["mismatched_pages"] == 0 and ek["mismatched_values"] == 0
            and ev["mismatched_pages"] == 0 and ev["mismatched_values"] == 0
        ),
        "seed": UNIFORM_SEED,
        "tokens": rand_T,
        "shape": [rand_T, ref.KV_HEADS, ref.HEAD_DIM],
        "pages_checked": ek["pages_checked"] + ev["pages_checked"],
        "values_checked": ek["values_checked"] + ev["values_checked"],
        "mismatched_pages": ek["mismatched_pages"] + ev["mismatched_pages"],
        "mismatched_values": ek["mismatched_values"] + ev["mismatched_values"],
    }
    record("uniform_random_bf16_bit_exact_100pct", rand_bit_exact["pass"], json.dumps(rand_bit_exact))
    log.info(f"uniform random BF16: ratio={rand_kv['compression_ratio']:.4f} bpt={rand_kv['bytes_per_token']:.2f} "
             f"raw_pages={rand_kv['n_pages_raw']}/{rand_kv['n_pages']} input_esc={rand_kv['input_escape_ratio_per_value']:.4f}")

    # ---- boundary / synthetic cases
    def base_table_values(n: int = ref.VALUES_PER_FULL_PAGE, exp: int = 124) -> np.ndarray:
        """生成指数固定（在表内）且带不同尾数/符号的 BF16 位型。"""
        idx = np.arange(n, dtype=np.uint32)
        mant = (idx % 128).astype(np.uint32)
        sign = ((idx // 128) % 2).astype(np.uint32)
        return ((sign << 31) >> 16 | (np.uint32(exp) << 7) | mant).astype(np.uint16)

    base = base_table_values()
    v512 = base.copy(); v512[:512] = 0x0000
    v513 = base.copy(); v513[:513] = 0x0000
    special_list = [
        0x0000, 0x8000, 0x7F80, 0xFF80, 0x7FC1, 0xFFC5, 0x7FBF, 0x0001, 0x0040, 0x007F,
        0x3F80, 0xBF80, 0x7F7F, 0xFF7F, 0x0080, 0x8080,
    ]
    specials = np.array((special_list * 13)[:200], dtype=np.uint16)
    vspecial = base.copy(); vspecial[:200] = specials
    special_esc = int(np.count_nonzero(
        ~np.isin(((vspecial >> np.uint16(7)) & np.uint16(0xFF)), np.array(ref.EXP_TABLE, dtype=np.uint16))))
    vzero = np.zeros(ref.VALUES_PER_FULL_PAGE, dtype=np.uint16)
    vpartial = base[: 7 * ref.VALUES_PER_CELL].copy()
    vforced = gauss_kbf[0, 0:16].reshape(-1)  # token-major flatten; just canonical input for forced RAW test
    boundary_specs = [
        {"name": "boundary_esc512_compressed", "values": v512, "layer": 3, "kv": 0, "token_start": 0,
         "n_cells": 16, "force_raw": False, "expect_raw": False, "expect_n_esc": 512,
         "expect_page_bytes": 13344, "desc": "exactly ESC_CAP=512 escapes -> compressed max page 13344 B"},
        {"name": "boundary_esc513_raw", "values": v513, "layer": 3, "kv": 0, "token_start": 0,
         "n_cells": 16, "force_raw": False, "expect_raw": True, "expect_n_esc": 0,
         "expect_page_bytes": 16416, "desc": "513 escapes > ESC_CAP -> RAW full page 16416 B"},
        {"name": "boundary_special_values_compressed", "values": vspecial, "layer": 39, "kv": 1,
         "token_start": 160, "n_cells": 16, "force_raw": False, "expect_raw": False, "expect_n_esc": special_esc,
         "expect_page_bytes": ref.compressed_page_bytes(special_esc),
         "desc": "NaN/Inf/-0/subnormal/sign bit preservation via escape table"},
        {"name": "boundary_partial_7cells_raw", "values": vpartial, "layer": 1, "kv": 0, "token_start": 16,
         "n_cells": 7, "force_raw": False, "expect_raw": True, "expect_n_esc": 0,
         "expect_page_bytes": 32 + 7 * 1024, "desc": "partial tail page n_cells=7 -> RAW per design §2.2"},
        {"name": "boundary_all_zero_raw", "values": vzero, "layer": 2, "kv": 1, "token_start": 0,
         "n_cells": 16, "force_raw": False, "expect_raw": True, "expect_n_esc": 0,
         "expect_page_bytes": 16416, "desc": "all zeros -> 8192 escapes -> RAW"},
        {"name": "boundary_all_table_no_escape", "values": base, "layer": 0, "kv": 0, "token_start": 32,
         "n_cells": 16, "force_raw": False, "expect_raw": False, "expect_n_esc": 0,
         "expect_page_bytes": 12320, "desc": "all exponents in EXP_TABLE -> min compressed page 12320 B"},
        {"name": "boundary_forced_raw_full", "values": vforced, "layer": 15, "kv": 0, "token_start": 0,
         "n_cells": 16, "force_raw": True, "expect_raw": True, "expect_n_esc": 0,
         "expect_page_bytes": 16416, "desc": "force_raw=True on compressible values -> RAW"},
    ]
    boundary_out: list[dict] = []
    boundary_pass = True
    for spec in boundary_specs:
        vals = np.ascontiguousarray(spec["values"], dtype=np.uint16)
        page = ref.encode_page(
            vals, layer=spec["layer"], kv=spec["kv"], token_start=spec["token_start"], n_cells=spec["n_cells"],
            force_raw=spec["force_raw"])
        dec, hdr = ref.decode_page(page)
        exact = bool(np.array_equal(dec, vals))
        hdr_ok = (
            hdr.is_raw == spec["expect_raw"] and hdr.n_esc == spec["expect_n_esc"]
            and len(page) == spec["expect_page_bytes"] and hdr.n_cells == spec["n_cells"]
            and hdr.layer == spec["layer"] and hdr.kv == spec["kv"] and hdr.token_start == spec["token_start"]
        )
        # deterministic repeat
        page2 = ref.encode_page(
            vals, layer=spec["layer"], kv=spec["kv"], token_start=spec["token_start"], n_cells=spec["n_cells"],
            force_raw=spec["force_raw"])
        repeat_equal = (page == page2)
        ok = bool(exact and hdr_ok and repeat_equal)
        boundary_pass = boundary_pass and ok
        boundary_out.append({
            "name": spec["name"], "description": spec["desc"], "n_cells": spec["n_cells"],
            "layer": spec["layer"], "kv": spec["kv"], "token_start": spec["token_start"],
            "force_raw": spec["force_raw"], "values": int(vals.size), "is_raw": hdr.is_raw,
            "n_esc": int(hdr.n_esc), "page_bytes": len(page), "payload_len": int(hdr.payload_len),
            "bit_exact": exact, "header_ok": bool(hdr_ok), "repeat_encode_equal": bool(repeat_equal),
            "page_sha256": sha256_bytes(page), "pass": ok,
        })
        # keep arrays for vector export
        spec["_page"] = page
        if not ok:
            log.error(f"boundary {spec['name']} FAIL: exact={exact} hdr_ok={hdr_ok} len={len(page)} "
                      f"raw={hdr.is_raw} n_esc={hdr.n_esc}")
    record("boundary_cases_pass", boundary_pass, f"{sum(1 for b in boundary_out if b['pass'])}/{len(boundary_out)}")
    for b in boundary_out:
        log.info(f"boundary {b['name']}: pass={b['pass']} bytes={b['page_bytes']} raw={b['is_raw']} n_esc={b['n_esc']}")

    # ---- error paths (Python exceptions)
    err_results: list[dict] = []

    def expect_exc(name: str, fn, exc_type: type) -> None:
        try:
            fn()
            err_results.append({"name": name, "expected": exc_type.__name__, "actual": None,
                                "pass": False, "message": "no exception raised"})
            log.error(f"error-path FAIL {name}: no exception (expected {exc_type.__name__})")
        except Exception as e:  # noqa: BLE001
            ok = isinstance(e, exc_type)
            err_results.append({"name": name, "expected": exc_type.__name__,
                                "actual": type(e).__name__, "pass": bool(ok),
                                "message": str(e)[:240]})
            if not ok:
                log.error(f"error-path FAIL {name}: expected {exc_type.__name__} got {type(e).__name__}: {e}")

    p_valid = boundary_specs[5]["_page"]  # all_table_no_escape (n_esc=0 compressed, 12320)
    vals_one_esc = np.concatenate([np.zeros(1, dtype=np.uint16), base[1:]])
    p_one_esc = ref.encode_page(vals_one_esc, layer=3, kv=0, token_start=0, n_cells=16)
    p_raw = boundary_specs[4]["_page"]

    def mutate(page: bytes, offset: int, value: int | None = None, xor: int | None = None) -> bytes:
        b = bytearray(page)
        if value is not None:
            b[offset] = value
        if xor is not None:
            b[offset] ^= xor
        return bytes(b)

    expect_exc("corrupt_magic", lambda: ref.decode_page(mutate(p_valid, 0, xor=1)), ref.PageCorruptionError)
    expect_exc("corrupt_version", lambda: ref.decode_page(mutate(p_valid, 4, value=2)), ref.PageCorruptionError)
    expect_exc("corrupt_flags", lambda: ref.decode_page(mutate(p_valid, 5, xor=2)), ref.PageCorruptionError)
    expect_exc("corrupt_reserved0", lambda: ref.decode_page(mutate(p_valid, 9, value=1)), ref.PageCorruptionError)
    expect_exc("corrupt_pad", lambda: ref.decode_page(mutate(p_valid, 26, value=1)), ref.PageCorruptionError)
    expect_exc("corrupt_reserved1", lambda: ref.decode_page(mutate(p_valid, 30, value=1)), ref.PageCorruptionError)
    expect_exc("bad_kv", lambda: ref.decode_page(mutate(p_valid, 8, value=2)), ref.PageFormatError)
    expect_exc("bad_n_cells_zero", lambda: ref.decode_page(mutate(p_valid, 14, value=0)), ref.PageFormatError)
    expect_exc("bad_n_cells_17", lambda: ref.decode_page(mutate(p_valid, 14, value=17)), ref.PageFormatError)
    expect_exc("partial_compressed_invalid", lambda: ref.decode_page(mutate(p_valid, 14, value=5)), ref.PageFormatError)
    expect_exc("payload_len_mismatch", lambda: ref.decode_page(mutate(p_valid, 18, xor=1)), ref.PageFormatError)
    expect_exc("crc_mismatch", lambda: ref.decode_page(mutate(p_valid, 32, xor=1)), ref.PageCorruptionError)
    expect_exc("truncated_header", lambda: ref.decode_page(p_valid[:31]), ref.PageTruncatedError)
    expect_exc("truncated_payload", lambda: ref.decode_page(p_valid[:-1]), ref.PageTruncatedError)
    expect_exc("truncated_after_header", lambda: ref.decode_page(p_valid[:32]), ref.PageTruncatedError)
    expect_exc("trailing_bytes", lambda: ref.decode_page(p_valid + b"\x00"), ref.PageFormatError)
    expect_exc("bad_padding", lambda: ref.decode_page(mutate(p_one_esc, len(p_one_esc) - 1, xor=1)), ref.PageFormatError)
    # escape count mismatch: n_esc 1 -> 2 (payload_len stays 12292), recompute crc
    p_bad_esc = bytearray(p_one_esc)
    h_esc = ref.parse_header_bytes(bytes(p_bad_esc[:32]))
    payload_esc = bytes(p_bad_esc[32:])
    h_esc2 = dataclasses.replace(h_esc, n_esc=2, crc32=ref.crc32_bytes(payload_esc))
    p_bad_esc = ref.pack_header(h_esc2) + payload_esc
    expect_exc("escape_count_mismatch", lambda: ref.decode_page(p_bad_esc), ref.PageFormatError)
    expect_exc("raw_with_n_esc", lambda: ref.decode_page(mutate(p_raw, 16, value=1)), ref.PageFormatError)
    # reader / bounds
    cat = p_valid + p_one_esc
    expect_exc("decode_at_negative", lambda: ref.decode_page_at(cat, -1), ref.PageBoundsError)
    expect_exc("decode_at_eof", lambda: ref.decode_page_at(cat, len(cat)), ref.PageBoundsError)
    expect_exc("decode_at_past_eof", lambda: ref.decode_page_at(cat, len(cat) + 7), ref.PageBoundsError)
    expect_exc("decode_at_mid_header", lambda: ref.decode_page_at(cat, len(cat) - 4), ref.PageTruncatedError)
    # encode arg errors
    expect_exc("encode_bad_dtype", lambda: ref.encode_page(np.zeros(ref.VALUES_PER_FULL_PAGE, dtype=np.float32)),
               ref.KvSealArgumentError)
    expect_exc("encode_bad_len", lambda: ref.encode_page(np.zeros(100, dtype=np.uint16)), ref.KvSealArgumentError)
    expect_exc("encode_bad_ndim", lambda: ref.encode_page(np.zeros((8192, 1), dtype=np.uint16)),
               ref.KvSealArgumentError)
    expect_exc("encode_bad_n_cells", lambda: ref.encode_page(np.zeros(ref.VALUES_PER_FULL_PAGE, dtype=np.uint16),
                                                             n_cells=0), ref.KvSealArgumentError)
    expect_exc("encode_bad_kv", lambda: ref.encode_page(base, kv=2), ref.KvSealArgumentError)
    expect_exc("encode_bad_layer", lambda: ref.encode_page(base, layer=70000), ref.KvSealArgumentError)
    expect_exc("encode_bad_token_start", lambda: ref.encode_page(base, token_start=2 ** 32),
               ref.KvSealArgumentError)
    # decode_page_at positive path on concatenated pages
    vals0, hdr0, next0 = ref.decode_page_at(cat, 0)
    vals1, hdr1, next1 = ref.decode_page_at(cat, next0)
    at_ok = bool(
        next0 == len(p_valid) and next1 == len(cat) and hdr0.layer == 0 and hdr1.layer == 3
        and np.array_equal(vals0, base) and np.array_equal(vals1, vals_one_esc)
    )
    record("decode_page_at_positive", at_ok, f"next0={next0} next1={next1} total={len(cat)}")

    err_pass = all(e["pass"] for e in err_results) and at_ok
    record("error_paths_pass", err_pass, f"{sum(1 for e in err_results if e['pass'])}/{len(err_results)}")
    log.info(f"python error paths: pass={err_pass} n={len(err_results)}")

    # ---- determinism: full real KV re-encode hash
    rehash = hashlib.sha256()
    for run_entry in index["runs"]:
        run = run_entry["run"]
        manifest = json.loads((DUMP_ROOT / run / "manifest.json").read_text(encoding="utf-8"))
        for layer in [int(x) for x in manifest["layers"]]:
            for part_idx, part in ((0, "k"), (1, "v")):
                bf, _, _ = load_real_bf16(run, layer, part)
                pages = ref.encode_sequence(bf, layer=layer, kv=part_idx)
                for p in pages:
                    rehash.update(p)
    repeat_hash_ok = (rehash.hexdigest() == real_hash.hexdigest())
    record("real_kv_repeat_encode_identical", repeat_hash_ok,
           f"first={real_hash.hexdigest()[:16]} second={rehash.hexdigest()[:16]}")
    log.info(f"repeat encode hash equal={repeat_hash_ok} sha={real_hash.hexdigest()[:16]}")

    # ---- compression summary objects
    # aggregate over all run/layer kv entries
    flat_entries = []
    for run in real_runs_out:
        for le in run["layers"]:
            e = {"kv": le["kv"]}
            e["input_escape_values"] = le.get("input_escape_values", 0)
            flat_entries.append(e)
    real_global = aggregate_entries(flat_entries)
    real_global["target_ratio_min"] = REAL_KV_TARGET_RATIO
    real_global["target_ratio_pass"] = bool(real_global["compression_ratio"] >= REAL_KV_TARGET_RATIO)
    layer_ratios = [le["kv"]["compression_ratio"] for run in real_runs_out for le in run["layers"]]
    real_global["compression_ratio_min_over_run_layers"] = float(min(layer_ratios)) if layer_ratios else None
    real_global["compression_ratio_max_over_run_layers"] = float(max(layer_ratios)) if layer_ratios else None
    real_global["compression_ratio_mean_over_run_layers"] = float(np.mean(layer_ratios)) if layer_ratios else None
    record("real_kv_compression_target_ge_1.20x", real_global["target_ratio_pass"],
           f"weighted_ratio={real_global['compression_ratio']:.4f} min={real_global['compression_ratio_min_over_run_layers']:.4f}")

    gauss_agg_flat = []
    for run in gauss_runs_out:
        e = {"kv": run["kv"]}
        e["input_escape_values"] = int(round(run["kv"]["input_escape_ratio_per_value"] * run["kv"]["n_values"]))
        gauss_agg_flat.append(e)
    gauss_agg = aggregate_entries(gauss_agg_flat)

    # ---- vector export
    vectors = export_vectors(boundary_specs, gauss_kbf, gauss_vbf, rand_k, rand_v)
    record("vector_export", vectors["pass"], f"n_cases={len(vectors['cases'])}")

    py_tests = {
        "checks": checks,
        "all_checks_pass": all(c["pass"] for c in checks),
        "n_checks": len(checks),
        "n_checks_pass": sum(1 for c in checks if c["pass"]),
        "bit_exact": {
            "real_kv": real_bit_exact,
            "golden_gauss_bf16": gauss_bit_exact,
            "uniform_random_bf16": rand_bit_exact,
            "boundary_cases": boundary_out,
        },
        "error_paths": {"pass": bool(err_pass), "n_cases": len(err_results), "results": err_results,
                        "decode_page_at_positive": bool(at_ok)},
        "determinism": {
            "real_kv_repeat_encode_identical": bool(repeat_hash_ok),
            "real_kv_all_pages_sha256": real_hash.hexdigest(),
            "boundary_repeat_encode_all_equal": all(b["repeat_encode_equal"] for b in boundary_out),
        },
    }
    conversion = {
        "note": conv_note,
        "formula": "fp16 bits -> float32 exact -> bf16 RNE: ((u + 0x7FFF + ((u>>16)&1)) >> 16); NaN preserved",
        "lossy": True,
        "included_in_codec_lossless_claim": False,
        "per_run_layer": conv_per_layer,
        "aggregate": {
            **conv_agg,
            "changed_value_fraction": conv_agg["changed_value_fraction"],
        },
    }
    compression = {
        "reference_bytes_per_token_layer": float(ref.REF_BYTES_PER_TOKEN_LAYER),
        "reference_bytes_per_token_part": float(ref.REF_BYTES_PER_TOKEN_PART),
        "real_kv": {
            "target_ratio_min": REAL_KV_TARGET_RATIO,
            "target_pass": bool(real_global["target_ratio_pass"]),
            "runs": real_runs_out,
            "aggregate_weighted": real_global,
        },
        "random_gauss_bf16": {
            "source": "data/generated/seal4/golden/gauss_{k,v}_bf16_bits.npy (T1 golden rules, seed 20261220)",
            "layer_note": "golden slice index 0..3, not model layer ids",
            "layers": gauss_runs_out,
            "aggregate_weighted": gauss_agg,
            "compression_ratio_floor": None,
        },
        "random_uniform_bits_bf16": {
            "source": "numpy.random.default_rng(20261220).integers(0,65536,size=(128,2,256),dtype=uint16)",
            "seed": UNIFORM_SEED,
            "tokens": rand_T,
            "k": rand_ks,
            "v": rand_vs,
            "kv": rand_kv,
            "compression_ratio_floor": None,
            "note": "均匀随机 16-bit 位型，逃逸率约 94%，触发整页 RAW；压缩率 <1 如实记录（不设下限）。",
        },
        "boundary_pages": boundary_out,
    }
    return {
        "py_tests": py_tests,
        "conversion": conversion,
        "compression": compression,
        "vectors": vectors,
        "tables_info": tinfo,
        "real_global": real_global,
    }


# ---------------------------------------------------------------------------------------------------- vector export
def export_vectors(boundary_specs: list[dict], gauss_kbf: np.ndarray, gauss_vbf: np.ndarray,
                   rand_k: np.ndarray, rand_v: np.ndarray) -> dict:
    """导出 Python 参考向量到 build/seal4/kvseal_vectors/（cases.tsv + input/page bin + manifest）。"""
    VECTORS_DIR.mkdir(parents=True, exist_ok=True)
    CPP_OUT_DIR.mkdir(parents=True, exist_ok=True)
    cases: list[dict] = []

    def add_case(name: str, values: np.ndarray, layer: int, kv: int, token_start: int, n_cells: int,
                 force_raw: bool, desc: str) -> None:
        vals = np.ascontiguousarray(values, dtype=np.uint16).reshape(-1)
        if vals.size != n_cells * ref.VALUES_PER_CELL:
            raise RuntimeError(f"vector case {name}: size {vals.size} != {n_cells * ref.VALUES_PER_CELL}")
        page = ref.encode_page(vals, layer=layer, kv=kv, token_start=token_start, n_cells=n_cells, force_raw=force_raw)
        dec, hdr = ref.decode_page(page)
        if not np.array_equal(dec, vals):
            raise RuntimeError(f"vector case {name}: python reference decode mismatch")
        in_name = f"input_{name}.bin"
        pg_name = f"page_{name}.bin"
        (VECTORS_DIR / in_name).write_bytes(vals.astype("<u2").tobytes())
        (VECTORS_DIR / pg_name).write_bytes(page)
        cases.append({
            "name": name, "n_cells": int(n_cells), "layer": int(layer), "kv": int(kv),
            "token_start": int(token_start), "force_raw": bool(force_raw),
            "input_file": in_name, "page_file": pg_name, "description": desc,
            "input_values": int(vals.size), "input_sha256": sha256_bytes(vals.astype("<u2").tobytes()),
            "page_bytes": len(page), "page_sha256": sha256_bytes(page),
            "is_raw": bool(hdr.is_raw), "n_esc": int(hdr.n_esc),
        })

    # real KV sample pages (from dumps, fp16 -> bf16 RNE)
    real_samples = [
        ("p01_zh_moon", 3, "k", 0, "real_p01_l3_k_page0"),
        ("p01_zh_moon", 3, "v", 3, "real_p01_l3_v_page3"),
        ("p05_zh_river_long", 39, "k", 10, "real_p05_l39_k_page10"),
        ("p05_zh_river_long", 39, "v", 20, "real_p05_l39_v_page20"),
        ("p06_en_recipe_long", 15, "k", 5, "real_p06_l15_k_page5"),
        ("p03_en_network", 27, "v", 1, "real_p03_l27_v_page1"),
        ("p01_zh_moon", 3, "k", 8, "real_p01_l3_k_tail2"),
    ]
    for run, layer, part, page_idx, name in real_samples:
        bf, T, _ = load_real_bf16(run, layer, part)
        t0 = page_idx * ref.PAGE_CELLS
        if t0 >= T:
            raise RuntimeError(f"sample {name}: page_idx {page_idx} out of range for T={T}")
        n = min(ref.PAGE_CELLS, T - t0)
        vals = ref.token_slice_to_page_values(bf[t0:t0 + n])
        add_case(name, vals, layer=layer, kv=(0 if part == "k" else 1), token_start=t0, n_cells=n,
                 force_raw=False, desc=f"real KV {run} L{layer} {part.upper()} tokens[{t0}:{t0+n}] (fp16->bf16 RNE)")

    # golden Gaussian BF16 pages
    add_case("gauss_l0_k_page0", ref.token_slice_to_page_values(gauss_kbf[0, 0:16]), layer=0, kv=0,
             token_start=0, n_cells=16, force_raw=False, desc="golden Gaussian BF16 K layer0 tokens[0:16]")
    add_case("gauss_l3_v_page7", ref.token_slice_to_page_values(gauss_vbf[3, 112:128]), layer=3, kv=1,
             token_start=112, n_cells=16, force_raw=False, desc="golden Gaussian BF16 V layer3 tokens[112:128]")

    # uniform random bits pages (expect RAW)
    add_case("rand_uniform_k_page0", ref.token_slice_to_page_values(rand_k[0:16]), layer=40, kv=0,
             token_start=0, n_cells=16, force_raw=False, desc="uniform random BF16 bits K tokens[0:16] (RAW stress)")
    add_case("rand_uniform_v_page1", ref.token_slice_to_page_values(rand_v[16:32]), layer=40, kv=1,
             token_start=16, n_cells=16, force_raw=False, desc="uniform random BF16 bits V tokens[16:32] (RAW stress)")

    # boundary cases export (reuse encoded pages)
    for spec in boundary_specs:
        add_case(spec["name"], spec["values"], layer=spec["layer"], kv=spec["kv"],
                 token_start=spec["token_start"], n_cells=spec["n_cells"], force_raw=spec["force_raw"],
                 desc=spec["desc"])

    # write cases.tsv + manifest
    lines = ["# name\tn_cells\tlayer\tkv\ttoken_start\tforce_raw\tinput_file\tpage_file"]
    for c in cases:
        lines.append("\t".join([
            c["name"], str(c["n_cells"]), str(c["layer"]), str(c["kv"]), str(c["token_start"]),
            "1" if c["force_raw"] else "0", c["input_file"], c["page_file"],
        ]))
    (VECTORS_DIR / "cases.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    manifest = {
        "schema": "seal4.kvseal_vectors/1",
        "description": "Python reference vectors for C++/CUDA bit-exact cross-check (cases.tsv + input/page bin)",
        "n_cases": len(cases),
        "cases": cases,
        "cases_tsv_sha256": sha256_file(VECTORS_DIR / "cases.tsv"),
    }
    (VECTORS_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    n_raw = sum(1 for c in cases if c["is_raw"])
    n_comp = len(cases) - n_raw
    return {
        "pass": True,
        "dir": str(VECTORS_DIR),
        "n_cases": len(cases),
        "n_raw_cases": n_raw,
        "n_compressed_cases": n_comp,
        "manifest": str(VECTORS_DIR / "manifest.json"),
        "manifest_sha256": sha256_file(VECTORS_DIR / "manifest.json"),
        "cases": cases,
    }


# ---------------------------------------------------------------------------------------------------- CUDA orchestration
def _sanitize_wsl_output(raw: bytes) -> str:
    """解码 WSL 输出并去掉 wsl.exe 自身的 localhost/NAT/autoMemory 提示行。"""
    if not raw:
        return ""
    if raw.count(b"\x00") > max(1, len(raw) // 4):
        text = raw.decode("utf-16-le", errors="replace")
    else:
        text = raw.decode("utf-8", errors="replace")
    out_lines = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("wsl:") or "wsl2.autoMemoryReclaim" in s:
            continue
        if "localhost" in s or "检测到" in s:
            continue
        if "\ufffd" in s:
            continue
        out_lines.append(line.rstrip("\r"))
    return "\n".join(out_lines)


def get_nvcc_info() -> dict:
    """通过 WSL 获取 nvcc 版本（用于 JSON 记录）。"""
    try:
        proc = subprocess.run(
            ["wsl", "-d", "Ubuntu-24.04", "--", "bash", "-lc", "/usr/local/cuda/bin/nvcc --version"],
            capture_output=True, timeout=60,
        )
        text = _sanitize_wsl_output(proc.stdout) + "\n" + _sanitize_wsl_output(proc.stderr)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        release = next((ln for ln in lines if "release" in ln), "")
        return {"available": proc.returncode == 0, "release_line": release, "raw_lines": lines,
                "path": "/usr/local/cuda/bin/nvcc", "wsl_distro": "Ubuntu-24.04"}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "error": str(e)}


def run_cuda_step(log: Logger, step: str, log_path: Path) -> dict:
    """调用 WSL 脚本执行 build/test，写日志。"""
    cmd = ["wsl", "-d", "Ubuntu-24.04", "--", "bash", "/mnt/c/CX-S/build/seal4/run_kvseal_cuda.sh", step]
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=300)
        out = _sanitize_wsl_output(proc.stdout)
        err = _sanitize_wsl_output(proc.stderr)
        rc = proc.returncode
    except Exception as e:  # noqa: BLE001
        out = ""
        err = f"{type(e).__name__}: {e}"
        rc = -1
    elapsed = time.time() - t0
    start_ts = time.strftime("%H:%M:%S", time.localtime(t0))
    lines = [
        f"[{start_ts}] [INFO] command: {' '.join(cmd)}",
        out,
    ]
    if err.strip():
        lines.append("[stderr]\n" + err)
    lines.append(f"[{time.strftime('%H:%M:%S')}] [{'INFO' if rc == 0 else 'ERROR'}] step={step} exit={rc} elapsed={elapsed:.3f}s")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log.info(f"cuda {step}: exit={rc} elapsed={elapsed:.3f}s log={log_path.name}")
    return {"step": step, "exit": rc, "elapsed_s": elapsed, "log": str(log_path), "stdout": out, "stderr": err}


def run_cuda_and_crosscheck(log: Logger, vectors: dict, skip_cuda: bool) -> dict:
    """编译/运行 C++ CUDA 测试并做 Python 独立交叉校验。"""
    if skip_cuda:
        return {"run": False, "build_pass": False, "test_pass": False, "skipped": True,
                "reason": "--skip-cuda", "result_json": None}
    build = run_cuda_step(log, "build", CUDA_BUILD_LOG)
    out = {"run": True, "build": {k: build[k] for k in ("step", "exit", "elapsed_s", "log")},
           "build_pass": build["exit"] == 0, "test": None, "test_pass": False,
           "result_json": str(CUDA_RESULT_JSON), "result_sha256": None,
           "python_cross_verify": None, "logs": {"build": str(CUDA_BUILD_LOG), "test": str(CUDA_TEST_LOG)}}
    if not out["build_pass"]:
        log.error("CUDA build failed; see kvseal_cuda_build.log")
        return out
    test = run_cuda_step(log, "test", CUDA_TEST_LOG)
    out["test"] = {k: test[k] for k in ("step", "exit", "elapsed_s", "log")}
    out["test_pass"] = test["exit"] == 0 and CUDA_RESULT_JSON.is_file()
    cuda_result = None
    if CUDA_RESULT_JSON.is_file():
        out["result_sha256"] = sha256_file(CUDA_RESULT_JSON)
        try:
            cuda_result = json.loads(CUDA_RESULT_JSON.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            log.error(f"cannot parse CUDA result json: {e}")
    out["summary"] = cuda_result.get("summary") if isinstance(cuda_result, dict) else None
    out["device"] = cuda_result.get("device") if isinstance(cuda_result, dict) else None
    out["cuda"] = cuda_result.get("cuda") if isinstance(cuda_result, dict) else None
    out["selftests"] = cuda_result.get("selftests") if isinstance(cuda_result, dict) else None
    out["error_path_tests_cpu"] = cuda_result.get("error_path_tests_cpu") if isinstance(cuda_result, dict) else None
    out["error_path_tests_cuda"] = cuda_result.get("error_path_tests_cuda") if isinstance(cuda_result, dict) else None
    out["cases"] = cuda_result.get("cases") if isinstance(cuda_result, dict) else None
    if test["exit"] != 0:
        log.error(f"CUDA test failed exit={test['exit']}; see kvseal_cuda_test.log")

    # independent Python verification of C++-written page bytes + decode
    cross_cases = []
    n_byte_equal = 0
    n_decode_equal = 0
    all_present = True
    for case in vectors["cases"]:
        name = case["name"]
        cpp_page_path = CPP_OUT_DIR / f"{name}.page.bin"
        exp_page = (VECTORS_DIR / case["page_file"]).read_bytes()
        inp = (VECTORS_DIR / case["input_file"]).read_bytes()
        ok_present = cpp_page_path.is_file()
        all_present = all_present and ok_present
        cpp_page = cpp_page_path.read_bytes() if ok_present else b""
        byte_equal = ok_present and (cpp_page == exp_page)
        n_byte_equal += int(byte_equal)
        decode_equal = False
        if ok_present and len(cpp_page) > 0:
            try:
                vals, hdr = ref.decode_page(cpp_page)
                exp_vals = np.frombuffer(inp, dtype="<u2").astype(np.uint16, copy=True)
                decode_equal = bool(np.array_equal(vals, exp_vals))
            except Exception:  # noqa: BLE001
                decode_equal = False
        n_decode_equal += int(decode_equal)
        cross_cases.append({
            "name": name, "cpp_page_present": bool(ok_present), "cpp_page_bytes": len(cpp_page),
            "page_byte_equal_to_python": bool(byte_equal),
            "python_decode_of_cpp_page_equal_input": bool(decode_equal),
            "cpp_page_sha256": sha256_bytes(cpp_page) if ok_present else None,
        })
        if not (byte_equal and decode_equal):
            log.error(f"CUDA cross-verify FAIL case={name} present={ok_present} byte_eq={byte_equal} dec_eq={decode_equal}")
    cross_pass = bool(all_present and n_byte_equal == len(vectors["cases"]) and n_decode_equal == len(vectors["cases"]))
    out["python_cross_verify"] = {
        "pass": cross_pass,
        "n_cases": len(vectors["cases"]),
        "n_page_byte_equal": n_byte_equal,
        "n_python_decode_equal": n_decode_equal,
        "cases": cross_cases,
    }
    log.info(f"CUDA cross-verify: pass={cross_pass} byte_equal={n_byte_equal}/{len(vectors['cases'])} "
             f"decode_equal={n_decode_equal}/{len(vectors['cases'])}")
    return out


# ---------------------------------------------------------------------------------------------------- main/report
def file_info(rel_paths: list[str]) -> dict:
    """收集实现文件 sha256/bytes。"""
    out = {}
    for rel in rel_paths:
        p = ROOT / rel
        if p.is_file():
            out[rel] = {"sha256": sha256_file(p), "bytes": p.stat().st_size}
        else:
            out[rel] = {"sha256": None, "bytes": None, "missing": True}
    return out


def main() -> int:
    """主入口：运行全部测试、CUDA 交叉校验并落盘 kvseal_codec.json。"""
    ap = argparse.ArgumentParser(description="T2 KVSeal lossless page codec test")
    ap.add_argument("--skip-cuda", action="store_true", help="skip WSL CUDA build/test (debug only)")
    args = ap.parse_args()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    log = Logger(TEST_LOG)
    log.info(f"start T2 kvseal test python={platform.python_version()} numpy={np.__version__} exe={sys.executable}")
    try:
        py = run_python_tests(log)
        log.info("python tests done")
        cuda = run_cuda_and_crosscheck(log, py["vectors"], skip_cuda=args.skip_cuda)
        nvcc = get_nvcc_info() if not args.skip_cuda else {"available": False, "skipped": True}
        tables_doc = json.loads((SEAL4_DIR / "kvseal_tables.json").read_text(encoding="utf-8"))

        impl_paths = [
            "build/seal4/kvseal_ref.py",
            "build/seal4/test_kvseal.py",
            "build/seal4/kvseal_tables.json",
            "build/seal4/kv_seal4_lossless_test.cpp",
            "build/seal4/run_kvseal_cuda.sh",
            "vendor/strata/engine/include/strata/kernels/kv_seal4_lossless.hpp",
            "vendor/strata/engine/src/qwen35/q36_seal4_lossless.cu",
        ]
        impl_files = file_info(impl_paths)
        binary_info = None
        if CUDA_BIN.is_file():
            # nvcc output embeds build metadata, so its sha256 may vary across rebuilds; keep the sha in the build
            # log and only record stable path/size here so kvseal_codec.json is deterministic across reruns.
            binary_info = {"path": "build/seal4/kv_seal4_lossless_test", "bytes": CUDA_BIN.stat().st_size,
                           "sha256_note": "recorded in data/reports/seal4/kvseal_cuda_build.log (nvcc build metadata)"}

        page_format = {
            "format_name": "KVSeal-style lossless BF16 page format",
            "logical_version": 1,
            "geometry": {"n_kv_heads": ref.KV_HEADS, "head_dim": ref.HEAD_DIM,
                         "values_per_cell": ref.VALUES_PER_CELL, "page_cells": ref.PAGE_CELLS,
                         "values_per_full_page": ref.VALUES_PER_FULL_PAGE,
                         "value_order": "[kvh][cell_in_page][head_dim] (q36 contiguous pool slice order)"},
            "header_bytes": ref.HEADER_BYTES,
            "header_fields": tables_doc["header"]["fields"],
            "magic_ascii": "S4L1",
            "magic_u32_le": ref.MAGIC,
            "version": ref.VERSION,
            "flags": {"bit0": "RAW"},
            "exp_table": list(ref.EXP_TABLE),
            "escape_code": ref.ESCAPE_CODE,
            "esc_cap": ref.ESC_CAP,
            "value_code_bits": tables_doc["value_code_bits"],
            "crc32": "IEEE 802.3 (zlib) over payload, poly 0xEDB88320 init 0xFFFFFFFF xorout 0xFFFFFFFF",
            "payload": tables_doc["payload"],
            "billing": tables_doc["billing"],
            "tables_json_sha256": py["tables_info"].get("sha256"),
            "design_consistency_notes": [
                "设计文档 §2.1.1 声明页头固定 32 B，但列出字段合计 30 B：实现保留全部字段类型/偏移不变，末尾补 reserved1(u16=0) 达 32 B，解码校验 reserved1==0。",
                "设计文档未给出 12-bit code 位序：实现固定为 code12=(sign<<11)|(mantissa<<4)|exp_code，按小端位流 LSB-first 打包（每 2 值 3 字节），Python/C++/CUDA 三端一致。",
                "设计文档称尾部未满页 RAW 暂存：实现支持 n_cells=1..16 的 RAW 页（payload_len=n_cells*1024，页头带 n_cells/token_start），满页压缩页固定 n_cells=16；压缩页若 n_cells!=16 视为格式错误。",
                "CRC32 算法统一为标准 zlib CRC32（设计文档未指明初值/异或，按通用 IEEE 802.3 实现）。",
            ],
        }
        lossless_scope = {
            "statement": (
                "codec 对 BF16 位型输入（uint16 数组）逐 bit 完整重建（100% bit-exact，逐页/逐值）；真实 KV 为引擎 "
                "--kv fp16 dump 的 FP16 位型，经显式 fp16->bf16(RNE) 转换后作为 codec 输入；该转换有损，单列于 "
                "fp16_to_bf16_conversion，不计入 codec 无损承诺。不得把真实 KV 全链路称为无损。"
            ),
            "codec_bf16_input_bit_exact": bool(
                py["py_tests"]["bit_exact"]["real_kv"]["pass"]
                and py["py_tests"]["bit_exact"]["golden_gauss_bf16"]["pass"]
                and py["py_tests"]["bit_exact"]["uniform_random_bf16"]["pass"]
            ),
            "fp16_to_bf16_lossy": True,
            "fp16_to_bf16_reported_separately": True,
        }

        python_bitexact_all = bool(
            py["py_tests"]["bit_exact"]["real_kv"]["pass"]
            and py["py_tests"]["bit_exact"]["golden_gauss_bf16"]["pass"]
            and py["py_tests"]["bit_exact"]["uniform_random_bf16"]["pass"]
            and all(b["pass"] for b in py["py_tests"]["bit_exact"]["boundary_cases"])
        )
        cuda_bitexact_all = bool(
            cuda.get("build_pass") and cuda.get("test_pass")
            and cuda.get("python_cross_verify") and cuda["python_cross_verify"].get("pass")
            and cuda.get("summary") and cuda["summary"].get("all_pass")
        )
        overall_pass = bool(
            py["py_tests"]["all_checks_pass"]
            and python_bitexact_all
            and py["compression"]["real_kv"]["target_pass"]
            and cuda_bitexact_all
        )

        codec_doc = {
            "schema": "seal4.kvseal_codec/1",
            "task": "T2 KVSeal 式无损页格式（参考实现 + 独立 CUDA/C++ 实现 + 读数）",
            "generated_by": "build/seal4/test_kvseal.py",
            "scope": "BF16 bit-pattern lossless page codec; real KV fp16->bf16 conversion is lossy and reported separately",
            "interpreter": {
                "executable": sys.executable,
                "python": platform.python_version(),
                "numpy": np.__version__,
                "platform": platform.platform(),
                "machine": platform.machine(),
            },
            "nvcc": nvcc,
            "implementation_files": impl_files,
            "cuda_test_binary": binary_info,
            "page_format": page_format,
            "lossless_scope": lossless_scope,
            "bit_exact_python": py["py_tests"],
            "bit_exact_cuda": {
                "run": cuda.get("run", False),
                "skipped": cuda.get("skipped", False),
                "build_pass": bool(cuda.get("build_pass")),
                "test_pass": bool(cuda.get("test_pass")),
                "result_json": "data/reports/seal4/kvseal_cuda_result.json" if CUDA_RESULT_JSON.is_file() else None,
                "result_sha256": cuda.get("result_sha256"),
                "device": cuda.get("device"),
                "cuda": cuda.get("cuda"),
                "selftests": cuda.get("selftests"),
                "summary": cuda.get("summary"),
                "error_path_tests_cpu": cuda.get("error_path_tests_cpu"),
                "error_path_tests_cuda": cuda.get("error_path_tests_cuda"),
                "cases": cuda.get("cases"),
                "python_cross_verify": cuda.get("python_cross_verify"),
                "logs": {"build": "data/reports/seal4/kvseal_cuda_build.log",
                         "test": "data/reports/seal4/kvseal_cuda_test.log"},
                "build": ({k: cuda["build"][k] for k in ("step", "exit", "log")}
                          if isinstance(cuda.get("build"), dict) else None),
                "test": ({k: cuda["test"][k] for k in ("step", "exit", "log")}
                         if isinstance(cuda.get("test"), dict) else None),
            },
            "fp16_to_bf16_conversion": py["conversion"],
            "compression": py["compression"],
            "vectors": {
                "dir": "build/seal4/kvseal_vectors",
                "manifest": "build/seal4/kvseal_vectors/manifest.json",
                "manifest_sha256": py["vectors"]["manifest_sha256"],
                "n_cases": py["vectors"]["n_cases"],
                "n_raw_cases": py["vectors"]["n_raw_cases"],
                "n_compressed_cases": py["vectors"]["n_compressed_cases"],
                "cases": py["vectors"]["cases"],
            },
            "logs": {
                "python_test": "data/reports/seal4/kvseal_test.log",
                "cuda_build": "data/reports/seal4/kvseal_cuda_build.log",
                "cuda_test": "data/reports/seal4/kvseal_cuda_test.log",
                "cuda_result": "data/reports/seal4/kvseal_cuda_result.json",
            },
            "summary": {
                "python_checks_pass": bool(py["py_tests"]["all_checks_pass"]),
                "python_checks": f"{py['py_tests']['n_checks_pass']}/{py['py_tests']['n_checks']}",
                "python_bit_exact_all": python_bitexact_all,
                "python_error_paths_pass": bool(py["py_tests"]["error_paths"]["pass"]),
                "python_determinism_pass": bool(py["py_tests"]["determinism"]["real_kv_repeat_encode_identical"]),
                "cuda_build_pass": bool(cuda.get("build_pass")),
                "cuda_test_pass": bool(cuda.get("test_pass")),
                "cuda_bit_exact_all": cuda_bitexact_all,
                "real_kv_target_ratio_min": REAL_KV_TARGET_RATIO,
                "real_kv_target_pass": bool(py["compression"]["real_kv"]["target_pass"]),
                "real_kv_weighted_compression_ratio": py["real_global"]["compression_ratio"],
                "real_kv_weighted_bytes_per_token_layer": py["real_global"]["bytes_per_token_layer"],
                "overall_pass": overall_pass,
            },
        }
        CODEC_JSON.write_text(json.dumps(codec_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        codec_sha = sha256_file(CODEC_JSON)
        log.info(f"codec json -> {CODEC_JSON} bytes={CODEC_JSON.stat().st_size} sha256={codec_sha}")
        log.info(
            f"SUMMARY python_checks={py['py_tests']['n_checks_pass']}/{py['py_tests']['n_checks']} "
            f"py_bit_exact={python_bitexact_all} cuda_build={cuda.get('build_pass')} cuda_test={cuda.get('test_pass')} "
            f"cuda_cross={bool(cuda.get('python_cross_verify') and cuda['python_cross_verify'].get('pass'))} "
            f"real_kv_ratio={py['real_global']['compression_ratio']:.4f} "
            f"target_pass={py['compression']['real_kv']['target_pass']} overall={overall_pass}"
        )
        print(f"[INFO] kvseal_codec_sha256={codec_sha}")
        rc = 0 if overall_pass else 1
        if not overall_pass:
            log.error(f"overall_pass=false rc={rc}")
        return rc
    except Exception as e:  # noqa: BLE001
        log.error(f"unhandled exception: {type(e).__name__}: {e}")
        log.error(traceback.format_exc())
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    raise SystemExit(main())
