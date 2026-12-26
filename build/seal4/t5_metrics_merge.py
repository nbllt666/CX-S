#!/usr/bin/env python3
"""T5 指标汇总：合并 T1/T2/T3 读数 + T5 真机对照结果，计算 seal4_lossless 的 fp16→bf16 输入转换离线 attention 误差，
输出 data/reports/seal4/seal4_metrics.json。

离线计算说明（seal4_lossless 行）：
- codec 对 BF16 位型输入 100% bit-exact（T2 单测，重建误差 0）；
- 引擎真实 KV 为 FP16，写入 lossless 前经 fp16→bf16(RNE)，读回 bf16→fp16；误差来自该输入转换与引擎内舍入/顺序差异；
- 本脚本用 T1 dump 的 fp16 KV 位型，经 kvseal_ref.fp16_bits_to_bf16_bits → bf16_bits_to_f32 后与 Q 做离线 fp32 注意力，
  得「fp16→bf16 输入转换」的 attention rel_err（不含引擎 kernel 顺序差异，也不含引擎 bf16→fp16 回写舍入）。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "data" / "reports" / "seal4"
DUMP_ROOT = ROOT / "data" / "generated" / "seal4" / "kv_dump"
sys.path.insert(0, str(ROOT / "build" / "seal4"))
import kvseal_ref  # noqa: E402
import metrics as M  # noqa: E402


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_gen_line(log_path: Path) -> list[int]:
    """从 T4/T5 日志读取 gen: 行的 token 序列。"""
    text = log_path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        if line.startswith("gen:"):
            return [int(x) for x in line.split()[1:]]
    return []


def rel(p: str) -> dict:
    fp = ROOT / p
    return {"path": p, "bytes": fp.stat().st_size, "sha256": sha256_file(fp)}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def compute_lossless_conversion_offline() -> dict:
    """fp16→bf16(RNE) 输入转换的离线 K/V 重建与 attention 相对误差（T1 真实 dump 全 6 runs × 4 layers）。"""
    idx = json.loads((DUMP_ROOT / "index.json").read_text(encoding="utf-8"))
    rel_all = []
    k_ref_all, k_hat_all, v_ref_all, v_hat_all = [], [], [], []
    per_layer = {}
    for run in idx["runs"]:
        run_name = run["run"]
        run_dir = DUMP_ROOT / run_name
        meta = json.loads((run_dir / "engine_meta.json").read_text(encoding="utf-8"))
        for layer in run["layers"]:
            T = int(meta["tokens"])
            H = int(meta["geometry"]["n_head"])
            HKV = int(meta["geometry"]["n_head_kv"])
            HD = int(meta["geometry"]["head_dim"])
            q = np.fromfile(run_dir / f"q_layer{layer}.bin", dtype="<f4").reshape(T, H, HD)
            k_bits = np.fromfile(run_dir / f"k_layer{layer}.bin", dtype="<u2").reshape(T, HKV, HD)
            v_bits = np.fromfile(run_dir / f"v_layer{layer}.bin", dtype="<u2").reshape(T, HKV, HD)
            k_ref = k_bits.view(np.float16).astype(np.float32)
            v_ref = v_bits.view(np.float16).astype(np.float32)
            k_hat = kvseal_ref.bf16_bits_to_f32(kvseal_ref.fp16_bits_to_bf16_bits(k_bits))
            v_hat = kvseal_ref.bf16_bits_to_f32(kvseal_ref.fp16_bits_to_bf16_bits(v_bits))
            O = M.attention_output(q, k_ref, v_ref)
            rel_rows = M.attention_rel_err_rows(q, k_ref, v_ref, k_hat, v_hat, ref_out=O)
            rel_all.append(rel_rows.ravel())
            k_ref_all.append(k_ref.ravel())
            k_hat_all.append(k_hat.ravel())
            v_ref_all.append(v_ref.ravel())
            v_hat_all.append(v_hat.ravel())
            per_layer.setdefault(str(layer), []).append(rel_rows.ravel())
            log(f"offline lossless conversion: {run_name} layer {layer} done")
    k_ref_c = np.concatenate(k_ref_all)
    k_hat_c = np.concatenate(k_hat_all)
    v_ref_c = np.concatenate(v_ref_all)
    v_hat_c = np.concatenate(v_hat_all)
    rel_c = np.concatenate(rel_all)
    per_layer_stats = {L: M.rel_err_stats(np.concatenate(v)) for L, v in sorted(per_layer.items(), key=lambda x: int(x[0]))}
    return {
        "scope": "全 6 runs × 4 层（layers 3,15,27,39）= 24 layer entries；fp32 离线参考注意力（causal GQA）；"
                 "K_hat/V_hat = bf16(fp16 KV)（fp16→bf16 RNE 后以 bf16 值转 fp32）；Q 为 T1 dump 原值",
        "n_layer_entries": len(rel_all),
        "n_rows": int(rel_c.size),
        "k_recon_vs_fp16": M.reconstruction_metrics(k_ref_c, k_hat_c),
        "v_recon_vs_fp16": M.reconstruction_metrics(v_ref_c, v_hat_c),
        "attention_rel_err_pooled": M.rel_err_stats(rel_c),
        "per_layer_attention_rel_err": per_layer_stats,
        "note": "该误差是 seal4_lossless 的 fp16→bf16 输入转换造成的（不是 codec 重建误差；codec 对 BF16 位型重建为 0）。"
                "未包含引擎内 bf16→fp16 回写舍入（多数正常 fp16 值精确）及 prompt-GEMM/kernel 顺序差异。",
    }


def main() -> None:
    accept = json.loads((REPORTS / "accept_summary.json").read_text(encoding="utf-8"))
    t1 = json.loads((REPORTS / "metrics_baseline.json").read_text(encoding="utf-8"))
    t2 = json.loads((REPORTS / "kvseal_codec.json").read_text(encoding="utf-8"))
    t3 = json.loads((REPORTS / "sealkv_codec.json").read_text(encoding="utf-8"))
    idx = json.loads((DUMP_ROOT / "index.json").read_text(encoding="utf-8"))

    log("computing offline fp16->bf16 conversion attention metrics ...")
    lossless_conv = compute_lossless_conversion_offline()

    # T2/T3 关键读数摘要（原样引用，保留来源）
    t2_agg = t2["compression"]["real_kv"]["aggregate_weighted"]
    t2_gauss = t2["compression"]["random_gauss_bf16"]["aggregate_weighted"]
    t2_unif_kv = t2["compression"]["random_uniform_bits_bf16"]["kv"]
    t2_conv = t2["fp16_to_bf16_conversion"]["aggregate"]
    t3_rk = t3["real_kv"]
    t3_agg = t3_rk["aggregate"]
    t3_targets = t3["targets"]

    t1_agg = t1["aggregate"]
    q4_per_prompt = []
    for r in t1["runs"]:
        q4_per_prompt.append({
            "run": r["run"], "tokens": r["tokens"],
            "q4_sim_frame_bytes_per_token_layer_est": r["compression"]["q4_sim_frame_bytes_per_token_est"],
            "q4_sim_frame_ratio_est": r["compression"]["q4_sim_frame_ratio_est"],
        })
    t3_per_prompt = t3_rk["run_summaries"]

    def real_machine(kv: str) -> dict:
        m = accept["modes"][kv]
        r0 = m["runs"][0]
        return {
            "log": m["log"],
            "log_sha256": sha256_file(ROOT / m["log"]),
            "banner_kv": r0["banner_kv"],
            "detail_lines": r0["detail"],
            "kib_per_token_per_attention_layer": r0["kib_per_token_layer"],
            "capacity_tokens": r0["capacity_tokens"],
            "detail_capacity_tokens": r0["detail_capacity_tokens"],
            "runs": [{
                "run": r["run"], "prompt_tokens": r["prompt_tokens"], "exit": r["exit"],
                "gen_count": r["gen_count"], "gen_tokens": r["gen_tokens"],
                "timing_diagnostic": r["timing"], "wsl_elapsed_s": r["wsl_elapsed_s"],
                "no_nan_or_crash": r["no_nan_or_crash"], "suspicious_lines": r["suspicious_lines"],
                "vs_fp16": r["vs_fp16"],
            } for r in m["runs"]],
        }

    modes = {
        "fp16": {
            "role": "baseline（--kv fp16，既有模式，2.00 KiB/token/层）",
            "compression": {
                "bytes_per_token_per_attention_layer": 2048.0,
                "ratio_vs_fp16": 1.0,
                "banner_kib_per_token": 2.0,
                "capacity_tokens": 2048,
                "source": "T1 metrics_baseline.json fp16_baseline + T5 banner",
            },
            "reconstruction": {
                "k": t1_agg["fp16_baseline"]["k_recon"],
                "v": t1_agg["fp16_baseline"]["v_recon"],
                "scope": "T1 dump fp16 原值重编码（reencode_identical=true，全部 24 layer entries）",
            },
            "attention_rel_err": t1_agg["fp16_baseline"]["attention_pooled"],
            "attention_scope": "all 6 runs × 4 layers full sequence（n_rows=78016）；基线对自身为 0",
            "source_json": rel("data/reports/seal4/metrics_baseline.json"),
        },
        "seal4_lossless": {
            "role": "KVSeal 式无损页格式（--kv seal4_lossless；banner 1.64 KiB/token/层，pool 计费）",
            "compression": {
                "real_kv_weighted_bytes_per_token_layer": t2_agg["bytes_per_token_layer"],
                "real_kv_weighted_ratio": t2_agg["compression_ratio"],
                "ratio_min_over_run_layers": t2_agg["compression_ratio_min_over_run_layers"],
                "ratio_max_over_run_layers": t2_agg["compression_ratio_max_over_run_layers"],
                "ratio_mean_over_run_layers": t2_agg["compression_ratio_mean_over_run_layers"],
                "n_pages": t2_agg["n_pages"],
                "n_pages_compressed": t2_agg["n_pages_compressed"],
                "n_pages_raw": t2_agg["n_pages_raw"],
                "raw_bytes_ratio": t2_agg["raw_bytes_ratio"],
                "escape_ratio_per_value": t2_agg["escape_ratio_per_value"],
                "total_escapes": t2_agg["total_escapes"],
                "target_ratio_min": t2_agg["target_ratio_min"],
                "target_pass": t2_agg["target_ratio_pass"],
                "scope": "真实 KV（6 runs × 4 layers = 4,876 token-layer，K+V 合计，含 32 B 页头/逃逸表/对齐/尾部 RAW 页）",
                "engine_banner_pool_bytes_per_token_layer": 1724448.0 * 2 / 2048.0,
                "engine_banner_kib_per_token_layer": 1.64,
                "engine_banner_note": "banner 按 ctx=2048 的页 arena 池容量计费（ceil(2048/16)*13344+16416 = 1724448 B per K or V per layer），"
                                      "高于实测实际编码 1572.43 B/token/层；两者口径不同，均如实记录",
                "random_gauss_bf16": {
                    "bytes_per_token_layer": t2_gauss["bytes_per_token_layer"],
                    "ratio": t2_gauss["compression_ratio"],
                    "n_pages_raw": t2_gauss["n_pages_raw"],
                    "note": "随机 BF16 不设压缩率下限（T1/spec 口径）",
                },
                "random_uniform_bits_bf16": {
                    "bytes_per_token_layer_kv": t2_unif_kv["bytes_per_token"],
                    "ratio": t2_unif_kv["compression_ratio"],
                    "n_pages_raw": t2_unif_kv["n_pages_raw"],
                    "n_pages": t2_unif_kv["n_pages"],
                    "note": "均匀随机 16-bit 位型触发整页 RAW，ratio<1 如实记录",
                },
                "source_json": rel("data/reports/seal4/kvseal_codec.json"),
            },
            "codec_reconstruction_bf16_input": {
                "bit_exact": True,
                "python_checks": t2["summary"]["python_checks"],
                "python_bit_exact_all": t2["summary"]["python_bit_exact_all"],
                "real_kv_pages_checked": t2["bit_exact_python"]["bit_exact"]["real_kv"]["pages_checked"],
                "real_kv_values_checked": t2["bit_exact_python"]["bit_exact"]["real_kv"]["values_checked"],
                "real_kv_mismatched_pages": t2["bit_exact_python"]["bit_exact"]["real_kv"]["mismatched_pages"],
                "real_kv_mismatched_values": t2["bit_exact_python"]["bit_exact"]["real_kv"]["mismatched_values"],
                "mse": 0.0, "cosine": 1.0,
                "cuda_test_pass": t2["summary"]["cuda_test_pass"],
                "cuda_bit_exact_all": t2["summary"]["cuda_bit_exact_all"],
                "scope": "codec 对 BF16 位型输入逐 bit 重建（100%）；真实 KV fp16→bf16 输入转换单列于下",
            },
            "fp16_to_bf16_input_conversion": {
                **t2_conv,
                "scope": "T1 真实 dump fp16 位型经 fp16→bf16(RNE) 的有损转换（不是 codec 误差；不计入无损承诺）",
                "source": "T2 kvseal_codec.json fp16_to_bf16_conversion.aggregate",
            },
            "attention_rel_err_from_fp16_to_bf16_conversion_offline": lossless_conv,
            "disclosure": "lossless 指 codec 对 BF16 位型 bit-exact；引擎侧 fp16→bf16→fp16 舍入与 kernel 顺序差异导致真机输出"
                          "不一定与 fp16 逐 token 一致（逐 prompt 对比见 real_machine_acceptance）",
            "source_json": rel("data/reports/seal4/kvseal_codec.json"),
        },
        "seal4_q4": {
            "role": "SealKV 式 4-bit sealed-block trellis K4V4（--kv seal4_q4；banner 0.79 KiB/token/层，pool 计费）",
            "frame": t3["algorithm"]["frame"],
            "compression": {
                "steady_state_bytes_per_token_layer": t3_rk["compression_summary"]["steady_state"],
                "steady_state_ratio": t3_rk["compression_summary"]["steady_state_ratio"],
                "per_prompt_actual": t3_per_prompt,
                "engine_banner_pool_bytes_per_token_layer": 1649088.0 / 2048.0,
                "engine_banner_kib_per_token_layer": 0.79,
                "engine_banner_note": "banner 按 ctx=2048 的池容量计费（raw ring 2×344064 B + 14 块×34320 B×2/层 = 1649088 B/层），"
                                      "短上下文（T<336）实际全 raw 为 2048 B/token/层；长上下文 p05 实际 1473.80、p06 实际 1502.92 B/token/层",
                "source": "T3 sealkv_codec.json real_kv.compression_summary",
            },
            "reconstruction": {
                "sealed_region_pooled": t3_agg["sealed_region_pooled"],
                "runs_with_sealed_full_sequence": {
                    "k": t3_agg["runs_with_sealed"]["k_recon_full_sequence"],
                    "v": t3_agg["runs_with_sealed"]["v_recon_full_sequence"],
                    "scope": "仅含 sealed block 的 runs（p05/p06）× 4 层 = 8 条（全序列含 raw sink/tail，误差被稀释）",
                },
                "all_runs_full_sequence": {
                    "k": t3_agg["all_runs"]["k_recon_full_sequence"],
                    "v": t3_agg["all_runs"]["v_recon_full_sequence"],
                    "scope": "全部 6 runs × 4 层 = 24 条；4 条短 prompt 无 sealed block（全 raw，误差 0）",
                },
                "per_layer_summary": t3_agg["per_layer_summary"],
                "raw_region_identical_all": t3_agg["raw_region_identical_all"],
                "scope_note": "sealed 区 pooled：p05/p06 的 tokens [16,144) × 4 层 × K/V = 1,048,576 值；"
                              "其余口径见对应 scope",
                "source_json": rel("data/reports/seal4/sealkv_codec.json"),
            },
            "attention_rel_err": {
                "all_runs_full_sequence": t3_agg["attention_pooled_by_scope"]["all_runs_full_sequence"],
                "runs_with_sealed_full_sequence": t3_agg["attention_pooled_by_scope"]["runs_with_sealed_full_sequence"],
                "runs_with_sealed_sealed_token_queries": t3_agg["attention_pooled_by_scope"]["runs_with_sealed_sealed_token_queries"],
                "runs_with_sealed_sealed_prefix_context": t3_agg["attention_pooled_by_scope"]["runs_with_sealed_sealed_prefix_context"],
                "scope_note": "runs_with_sealed_full_sequence 为 T3 targets 的 primary scope（mean≤0.10 / p95≤0.25 通过）",
            },
            "b_eff_gaussian": {
                "block_pipeline_kv_pooled_f32": t3["gaussian_b_eff"]["f32_source"]["pooled"],
                "heldout_row": t3["gaussian_b_eff"]["codebook_row_heldout"],
                "paper_reference": 3.79,
                "target_ge_3.5": t3_targets["b_eff_ge_3.5"],
            },
            "coverage": t3["coverage"],
            "targets": t3_targets,
            "cuda_cross_check": t3["cuda_cross_check"]["summary"],
            "source_json": rel("data/reports/seal4/sealkv_codec.json"),
        },
        "fp4_reference": {
            "role": "可选参照：既有 --kv fp4（q4_0 + FWHT256，banner 0.56 KiB/token/层，576 B/token/层）",
            "engine_compression": {
                "bytes_per_token_per_attention_layer": 576.0,
                "kib_per_token_per_attention_layer": 0.5625,
                "ratio_vs_fp16": 2048.0 / 576.0,
                "source": "T5 accept_fp4.log banner（0.56 KiB per token, per attention layer）",
            },
            "offline_q4_sim_reference": {
                "k_recon": t1_agg["q4_sim_reference"]["k_recon"],
                "v_recon": t1_agg["q4_sim_reference"]["v_recon"],
                "attention_pooled": t1_agg["q4_sim_reference"]["attention_pooled"],
                "k_b_eff_mean_over_layers": t1_agg["q4_sim_reference"]["k_b_eff_mean_over_layers"],
                "v_b_eff_mean_over_layers": t1_agg["q4_sim_reference"]["v_b_eff_mean_over_layers"],
                "note": t1["note_q4_sim"],
                "per_prompt_frame_estimate": q4_per_prompt,
                "source_json": rel("data/reports/seal4/metrics_baseline.json"),
            },
        },
    }

    doc = {
        "schema": "seal4.metrics/1",
        "task": "T5 seal4 对照验收 + 指标汇总（fp16 / seal4_lossless / seal4_q4 + fp4 参照）",
        "generated_by": "build/seal4/t5_metrics_merge.py",
        "generated_by_sha256": sha256_file(Path(__file__)),
        "generated_at": accept["ended"],
        "protocol": accept["protocol"],
        "inputs": {
            "model": {"path": accept["model"]["path"], "sha256": idx["model"]["sha256"]},
            "engine": rel("build/engine/strata-q36"),
            "prompt_set": rel("build/seal4/prompts_golden_v1.json"),
            "tokenizer": "data/models/tokenizer_qwen36（AutoTokenizer.encode, add_special_tokens=False）",
            "kv_dump_index": rel("data/generated/seal4/kv_dump/index.json"),
            "kv_dump_layers": idx["layers"],
            "kv_dump_runs": [{"run": r["run"], "tokens": r["token_count"], "chunks": r["chunks"],
                              "manifest_sha256": r["manifest_sha256"]} for r in idx["runs"]],
            "metrics_selftest": rel("data/reports/seal4/metrics_selftest.json"),
            "t1_metrics_baseline": rel("data/reports/seal4/metrics_baseline.json"),
            "t2_kvseal_codec": rel("data/reports/seal4/kvseal_codec.json"),
            "t3_sealkv_codec": rel("data/reports/seal4/sealkv_codec.json"),
            "cptc_table_bin": rel("build/seal4/cptc_L10_b4_table.bin"),
            "cptc_table_json": rel("build/seal4/cptc_L10_b4_table.json"),
            "design_doc": rel(".trae/documents/20261220_模块0_seal4_KV压缩设计.md"),
            "vendor_patch": rel("engine_patch/vendor_seal4_20261220.patch"),
            "vendor_changes": rel("engine_patch/VENDOR_CHANGES.md"),
            "build_log": rel("data/reports/motivation_v2/strata_q36_build_seal4_20261220.log"),
            "accept_summary": rel("data/reports/seal4/accept_summary.json"),
            "accept_logs": {kv: rel(m["log"]) for kv, m in accept["modes"].items()},
            "t4_smoke_logs": {
                "seal4_lossless_tokens": rel("data/reports/seal4/smoke_seal4_lossless.log"),
                "seal4_q4_tokens": rel("data/reports/seal4/smoke_seal4_q4.log"),
                "long_fp16": rel("data/reports/seal4/smoke_long_fp16.log"),
                "long_seal4_lossless": rel("data/reports/seal4/smoke_long_seal4_lossless.log"),
                "long_seal4_q4": rel("data/reports/seal4/smoke_long_seal4_q4.log"),
                "errors": rel("data/reports/seal4/smoke_errors.log"),
                "fp16_compare": rel("data/reports/seal4/smoke_fp16_compare.json"),
                "summary": rel("data/reports/seal4/smoke_summary.json"),
            },
        },
        "modes": modes,
        "real_machine_acceptance": {
            "protocol": accept["protocol"],
            "prompts": [{"run": p["run"], "id": p["id"], "lang": p["lang"], "tokens": p["tokens"]} for p in accept["prompts"]],
            "modes": {
                kv: real_machine(kv) for kv in accept["modes"]
            },
            "gpu_before_note": "启动前手动检查（09:21 nvidia-smi）：GPU0 1160 MiB（T7 使用中）、GPU1 17 MiB 空闲；无残留 strata-q36",
            "gpu_after": accept["gpu_after"],
            "cross_check_with_t4_smoke": {
                "note": "T5 p05_zh_river_long 64-token greedy 序列与 T4 smoke_long_{fp16,seal4_lossless,seal4_q4}.log 逐 token 比较",
                "t4_p05_equal_t5_p05": {
                    kv: (parse_gen_line(REPORTS / f"smoke_long_{kv}.log") ==
                         [r for r in accept["modes"][kv]["runs"] if r["run"] == "p05_zh_river_long"][0]["gen_tokens"])
                    for kv in ["fp16", "seal4_lossless", "seal4_q4"]
                },
            },
        },
        "lossless_vs_fp16": {
            "root_cause": "seal4_lossless codec 对 BF16 位型重建 100% bit-exact（T2）；但引擎真实 KV 为 FP16，写入前 fp16→bf16(RNE) "
                          "丢失 3 个尾数位（T2 转换层 MSE 4.177e-06、cosine 0.99999857、changed 87.47%），读取后 bf16→fp16 回写，"
                          "并在注意力 GEMM/kernel 顺序上与 fp16 路径不同；因此真机输出与 fp16 不保证逐 token 一致。",
            "per_prompt": {
                kv: [{ "run": r["run"], "identical": r["vs_fp16"]["identical"],
                       "common_prefix": r["vs_fp16"]["common_prefix"],
                       "first_divergence_index_0based": r["vs_fp16"]["first_divergence_index_0based"],
                       "equal_positions": r["vs_fp16"]["equal_positions"],
                       "compared": r["vs_fp16"]["compared"]}
                     for r in m["runs"]]
                for kv, m in accept["modes"].items()
            },
        },
        "three_part_delivery": {
            "verified_entities": [
                "T1 dump 6 runs × 4 layers 金标准索引 all_pass=true（sha256 见表）",
                "T2 kvseal codec Python 18/18 + CUDA 单测通过；真实 KV BF16 位型 648 页/4,993,024 值 100% bit-exact；真实 KV 压缩比 1.3024×（≥1.20× 目标 pass）",
                "T3 sealkv codec Python 11/11 + CUDA 97 checks/6 cases pass；b_eff 3.7443（≥3.5 pass）；sealed 区 cosine K 0.998668/V 0.999382（≥0.98 pass）；attention mean 0.017670/p95 0.055456（primary scope ≤0.10/≤0.25 pass）",
                "T5 真机：fp16 / seal4_lossless / seal4_q4 / fp4 各 6 prompts × 64 greedy tokens 全部 exit 0、无 NaN/异常；两 seal4 模式 READY banner 报告 KiB/token 与 capacity 2048；p05 与 T4 日志逐 token 一致",
                "T4 fp16 回归 64/64 token 一致、16 例错误路径 exit 2（既有 T4 证据，T5 引用）",
            ],
            "diagnostic_only": [
                "T5 逐 prompt prompt/gen 耗时与 tok/s（随机器与 CPU 专家池波动，仅诊断，不作闸门）",
                "T5 真机生成 token 与 fp16 的逐 token 对比（greedy 输出一致性不是数学保证，仅作行为观测；lossless 差异来源已知）",
                "offline fp16→bf16 转换 attention 误差（离线 fp32 模拟，非引擎 kernel 读数）",
            ],
            "untested_or_blocked": [
                "非 sm86 架构（如 Hopper/Blackwell）未测",
                "非 q36 GGUF Q4_K_XL 模型未测（仅本地该模型）",
                "样本量限制：6 prompts / 4 attention 层（3,15,27,39，共 10 个 QSA 层中选 4）/ 1 次 greedy 运行；未做统计显著性检验",
                "长上下文 64K 吞吐/容量未测（max-context 固定 2048）",
                "CUDA graph、多会话（--batch>1）、MTP（--mtp>0）、vision 被 seal4 v1 拒绝/未实现（fail-fast 已测）",
                "seal4_q4 码表文件外置（build/seal4/cptc_L10_b4_table.bin，未内嵌二进制）",
                "seal4_lossless 的 RAW 页溢出场景仅在 T2 离线/单测覆盖，未在真实模型长上下文触发",
                "性能优化（融合 kernel / 与 GEMM 融合）未做，首版每层重建 FP16 scratch",
            ],
        },
        "limitations": [
            "所有真机对照在本机 RTX 3080 20GB（sm86）×2 之一（GPU1）上运行，GPU0 并行有其它任务；模型 Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf",
            "KV dump 为 T1 --kv fp16 原值；seal4_q4 评测为离线全序列帧模拟（T3），真机 stdout 未 dump 内部 KV",
            "b_eff 仅对标准正态单位方差源定义；真实 KV 的 b_eff 仅作数值参考",
        ],
        "artifacts": {
            "report": {"path": "data/reports/seal4/seal4_impl_report.md"},
            "metrics_json": {"path": "data/reports/seal4/seal4_metrics.json"},
            "accept_summary": rel("data/reports/seal4/accept_summary.json"),
            "accept_logs": {kv: rel(m["log"]) for kv, m in accept["modes"].items()},
        },
    }
    out = REPORTS / "seal4_metrics.json"
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"wrote {out} sha256={sha256_file(out)} bytes={out.stat().st_size}")


if __name__ == "__main__":
    main()
