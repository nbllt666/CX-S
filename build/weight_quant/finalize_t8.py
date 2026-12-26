#!/usr/bin/env python3
"""Assemble T8 Humming evaluation report: humming_eval.json + humming_eval.md.

Reads the entity artifacts produced by T8:
  - data/reports/weight_quant/humming_e2e_eval.json (end-to-end W4A16/W4A8/W4A4)
  - data/reports/weight_quant/humming_layer_metrics.json (per-layer probe + sm86 support matrix)
  - data/reports/weight_quant/humming_verify_one_{default,symmetric}.log
  - data/reports/weight_quant/humming_convert_{default,symmetric}.log
  - data/reports/weight_quant/humming_jit_initial_failure.log
  - data/reports/weight_quant/humming_env_check.log
and writes the final T8 report JSON + Markdown.

Run inside WSL (paths /root/quant/... are read):
  /root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/finalize_t8.py
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path("/mnt/c/CX-S")
OUT_DIR = REPO / "data" / "reports" / "weight_quant"
CKPT_BASE = Path("/root/quant/checkpoints")
VENV_HUMMING = Path("/root/quant/venv/lib/python3.12/site-packages/humming")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fmt(v: Any, nd: int = 6) -> str:
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if v != 0 and (abs(v) < 1e-4 or abs(v) >= 1e6):
            return f"{v:.4e}"
        return f"{v:.{nd}f}"
    return str(v)


def parse_verify_log(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    out: dict[str, Any] = {"path": str(path.relative_to(REPO)), "ok": bool(re.search(r"^\s*OK\s*$", text, re.M))}
    m = re.search(r"verifying\s+(\S+)\s+\(symmetric_out=(\w+)\)", text)
    if m:
        out["layer"] = m.group(1)
        out["symmetric_out"] = m.group(2) == "True"
    m = re.search(r"info:\s*(\{.*\})", text)
    if m:
        try:
            out["info"] = ast.literal_eval(m.group(1))
        except Exception:
            out["info_raw"] = m.group(1)
    m = re.search(r"schema:\s*(\{.*\})", text)
    if m:
        try:
            out["schema"] = ast.literal_eval(m.group(1))
        except Exception:
            out["schema_raw"] = m.group(1)
    m = re.search(
        r"forward:\s*max_abs=([0-9.eE+-]+)\s+mean=([0-9.eE+-]+)\s+rel_max=([0-9.eE+-]+)",
        text,
    )
    if m:
        out["forward"] = {
            "max_abs": float(m.group(1)),
            "mean_abs": float(m.group(2)),
            "rel_max": float(m.group(3)),
        }
        out["threshold_rel_max"] = 5e-2
        out["passed_threshold"] = bool(out["ok"] and out["forward"]["rel_max"] <= 5e-2)
    return out


def parse_convert_log(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    out: dict[str, Any] = {"path": str(path.relative_to(REPO))}
    m = re.search(r"found (\d+) quantized Linear modules", text)
    if m:
        out["quantized_linear_count"] = int(m.group(1))
    m = re.search(r"effective-bit histogram:\s*(\{.*\})", text)
    if m:
        try:
            out["effective_bit_histogram"] = {str(k): int(v) for k, v in ast.literal_eval(m.group(1)).items()}
        except Exception:
            out["effective_bit_histogram_raw"] = m.group(1)
    m = re.search(r"streaming (\d+) shards", text)
    if m:
        out["shards"] = int(m.group(1))
    m = re.search(r"wrote (\d+) quantized layers, ~([0-9.]+) GB total", text)
    if m:
        out["layers_written"] = int(m.group(1))
        out["approx_total_gb"] = float(m.group(2))
    m = re.search(r"output:\s*(\S+)", text)
    if m:
        out["output"] = m.group(1)
    out["success"] = "traceback" not in text.lower() and m is not None
    return out


def compact_cmp(c: dict[str, Any]) -> dict[str, Any]:
    keys = [
        "query", "reference", "prompt_count", "total_positions", "vocab_size",
        "logits_mse", "logits_rmse", "logits_mean_abs", "logits_max_abs",
        "logits_cosine_per_position", "top1_agreement", "top1_same_positions",
    ]
    return {k: c.get(k) for k in keys}


def ppl_compact(row: dict[str, Any], names: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = (row.get("baseline") or {}).get("ppl")
    for name in ["baseline", "dequant"] + names:
        item = row.get(name)
        if not item:
            continue
        ppl = item.get("ppl")
        entry = {
            "ppl": ppl,
            "mean_nll": item.get("mean_nll"),
            "tokens": item.get("tokens"),
            "windows_or_chunks": item.get("windows", item.get("chunks")),
            "nonfinite_logits": item.get("nonfinite_logits"),
        }
        if name != "baseline" and base is not None and ppl is not None:
            entry["abs_delta_vs_baseline"] = abs(ppl - base)
            entry["rel_delta_vs_baseline"] = abs(ppl - base) / base
        out[name] = entry
    deq = (row.get("dequant") or {}).get("ppl")
    for name in names:
        hp = (row.get(name) or {}).get("ppl")
        if deq is not None and hp is not None:
            out[name]["abs_delta_vs_dequant"] = abs(hp - deq)
            out[name]["rel_delta_vs_dequant"] = abs(hp - deq) / deq
    return out


def main() -> int:
    e2e = json.loads((OUT_DIR / "humming_e2e_eval.json").read_text(encoding="utf-8"))
    layers = json.loads((OUT_DIR / "humming_layer_metrics.json").read_text(encoding="utf-8"))
    verify_default = parse_verify_log(OUT_DIR / "humming_verify_one_default.log")
    verify_sym = parse_verify_log(OUT_DIR / "humming_verify_one_symmetric.log")
    conv_default = parse_convert_log(OUT_DIR / "humming_convert_default.log")
    conv_sym = parse_convert_log(OUT_DIR / "humming_convert_symmetric.log")
    jit_fail_text = (OUT_DIR / "humming_jit_initial_failure.log").read_text(encoding="utf-8", errors="replace")
    env_text = (OUT_DIR / "humming_env_check.log").read_text(encoding="utf-8", errors="replace")

    # ---------- checkpoints metadata ----------
    ckpts = {}
    for key, name in [
        ("humming_default", "qwen3_06b_gsq4_humming"),
        ("humming_symmetric", "qwen3_06b_gsq4_humming_sym"),
        ("gsq_source", "qwen3_06b_gsq4"),
    ]:
        d = CKPT_BASE / name
        cfg_p = d / "config.json"
        idx_p = d / "model.safetensors.index.json"
        qc = json.loads(cfg_p.read_text(encoding="utf-8")).get("quantization_config", {})
        ckpts[key] = {
            "path": str(d),
            "total_bytes": sum(f.stat().st_size for f in d.iterdir() if f.is_file()),
            "file_count": sum(1 for f in d.iterdir() if f.is_file()),
            "config_sha256": sha256_file(cfg_p),
            "index_sha256": sha256_file(idx_p) if idx_p.exists() else None,
            "quant_method": qc.get("quant_method"),
            "format": qc.get("format"),
            "config_groups": qc.get("config_groups"),
            "dynamic_entry_count": len(qc.get("dynamic", {})),
        }

    # ---------- e2e summaries ----------
    comps = e2e["comparisons"]
    names = ["humming_bf16", "humming_int8", "humming_int4"]
    ppl_summary = {ds: ppl_compact(row, names) for ds, row in e2e["ppl_comparison"].items()}
    for mode in ["bf16", "int8", "int4"]:
        pass

    # ---------- layer summaries ----------
    layer_summary = {}
    for combo in ["W4A16", "W4A8_int8", "W4A4_int4", "W4A8_int8_fp_zeropoint"]:
        rows = [r for r in layers["results"] if r["combo"] == combo]
        ok = [r for r in rows if r["status"] == "ok"]
        fail = [r for r in rows if r["status"] != "ok"]
        entry: dict[str, Any] = {
            "n_layers": len(rows),
            "n_ok": len(ok),
            "n_failed": len(fail),
        }
        if ok:
            rels = [r["vs_weight_only_ref"]["rel_max"] for r in ok]
            coss = [r["vs_weight_only_ref"]["cosine_mean"] for r in ok]
            entry["rel_max_vs_weight_ref"] = {
                "min": min(rels),
                "max": max(rels),
                "max_layer": ok[rels.index(max(rels))]["layer"],
            }
            entry["cosine_mean_vs_weight_ref"] = {"min": min(coss), "max": max(coss)}
            entry["all_finite"] = all(r["vs_weight_only_ref"]["finite"] for r in ok)
            if "vs_sim_aq_ref" in ok[0]:
                aqs = [r["vs_sim_aq_ref"]["rel_max"] for r in ok]
                aq_only = [r["activation_quant_only_rel_vs_ref"] for r in ok]
                entry["rel_max_vs_sim_aq_ref"] = {"min": min(aqs), "max": max(aqs)}
                entry["activation_quant_only_rel"] = {"min": min(aq_only), "max": max(aq_only)}
            entry["layers"] = [r["layer"] for r in ok]
            entry["layer_config_sample"] = ok[0]["layer_config"]
        if fail:
            entry["failures"] = [
                {
                    "layer": r["layer"],
                    "status": r["status"],
                    "error_type": r.get("error_type"),
                    "error": r.get("error"),
                    "traceback_tail": r.get("traceback_tail"),
                }
                for r in fail
            ]
        layer_summary[combo] = entry

    # ---------- per-combo conclusions ----------
    def combo_block(mode: str, label: str) -> dict[str, Any]:
        hp = e2e["humming_paths"].get(mode, {})
        cb = comps.get(f"humming_{mode}_vs_baseline")
        cd = comps.get(f"humming_{mode}_vs_dequant")
        return {
            "status": hp.get("status"),
            "humming_checkpoint": hp.get("info", {}).get("humming_dir") if hp.get("status") == "completed" else hp.get("humming_dir"),
            "humming_info": hp.get("info"),
            "load_time_s": hp.get("load_time_s"),
            "eval_time_s": hp.get("eval_time_s"),
            "memory": hp.get("memory"),
            "logits_finite": hp.get("logits_finite"),
            "vs_baseline": compact_cmp(cb) if cb else None,
            "vs_dequant": compact_cmp(cd) if cd else None,
            "ppl": ppl_summary,
            "label": label,
        }

    combos = {
        "W4A16": {
            **combo_block("bf16", "4-bit GSQ 权重 + BF16 激活"),
            "conclusion": "pass",
            "weight_format": "GSQ 4-bit (uint4 effective_bits=4, group_size=128, symmetric codes) 转为 Humming 布局（FP zero-point，has_zero_point=true, is_fp_zero_point=true）",
            "activation_format": "BF16 (bfloat16)；FP16 为同矩阵备选（未做端到端评测）",
            "sm86_schema_compatible": layers["support_matrix_sm86"].get("W4A16_bf16_fp_zeropoint", {}).get("compatible_on_sm86"),
            "verify_one": verify_default,
            "layer_probe": layer_summary["W4A16"],
            "notes": [
                "端到端 logits 与 T7 CT 反量化路径高度一致（vs dequant MSE 0.004262、cosine mean 0.999876、top-1 一致 0.9846）。",
                "与 BF16 基线的差异主要来自 GSQ 4-bit 量化本身（MSE 1.4109 vs T7 反量化 1.4106；PPL +16.04% vs +15.92%），Humming 内核路径未引入额外可见精度损失。",
                "Humming 路径 PPL 相对反量化路径：wikitext2 -0.107%、c4 -0.096%（同一量级，属内核累加顺序/舍入差异，不宣称无损）。",
            ],
        },
        "W4A8": {
            **combo_block("int8", "4-bit GSQ 权重 + INT8 动态 per-token 激活"),
            "conclusion": "pass_kernel_path_quality_mild_degradation",
            "weight_format": "GSQ 4-bit uint4，--symmetric 转换（offset-binary，无 zero_point）",
            "activation_format": "INT8，InputQuantizationMode.dynamic_token（per-token absmax scale，as_dtype=float32）",
            "sm86_schema_compatible": layers["support_matrix_sm86"].get("W4A8_int8_symmetric", {}).get("compatible_on_sm86"),
            "layer_probe": layer_summary["W4A8_int8"],
            "notes": [
                "内核路径在 sm86 上端到端跑通（84/84 MLP Linear），输出有限无 NaN/Inf；LayerConfig 走 use_ldmatrix_dequant=True, use_flat_weight=True。",
                "质量相对 BF16 基线：logits MSE 1.7402、cosine mean 0.9282、PPL wikitext 40.202（+17.42%）、c4 33.684（+13.58%）；相对反量化路径：MSE 0.1760、cosine 0.9928、PPL +1.29%/+0.80%。",
                "INT8 激活需使用 --symmetric 检查点；默认 FP-zero-point 检查点 + INT8 激活在本机 JIT 失败（loader_bzp.cuh:64 static_assert(ElementA::kBits == 16)），已作为 blocked 证据记录。",
                "逐层：8 个代表性 Linear rel_max vs 权重参考 7.03e-3 ~ 1.40e-2，cosine >= 0.999957；vs 模拟动态量化参考 rel_max 2.6e-3 ~ 5.8e-3。",
            ],
        },
        "W4A4": {
            **combo_block("int4", "4-bit GSQ 权重 + INT4 动态 per-token 激活"),
            "conclusion": "kernel_ran_quality_fail",
            "weight_format": "GSQ 4-bit uint4，--symmetric 转换（offset-binary，无 zero_point）",
            "activation_format": "INT4，InputQuantizationMode.dynamic_token（per-token absmax scale，as_dtype=float32）",
            "sm86_schema_compatible": layers["support_matrix_sm86"].get("W4A4_int4_symmetric", {}).get("compatible_on_sm86"),
            "layer_probe": layer_summary["W4A4_int4"],
            "notes": [
                "内核路径在 sm86 上可执行：84/84 MLP Linear 端到端前向完成，输出有限无 NaN/Inf（finite_all=true）。",
                "但质量严重崩溃（不可用）：logits MSE 24.0439、cosine mean 0.4390、top-1 一致率 0.0；PPL wikitext 133593.98、c4 54646.55。",
                "逐层原因：8 个代表性 Linear 的激活量化本身（模拟对称 per-token absmax/7）相对权重参考 rel_max 约 11.2%~18.2%，内核输出与模拟量化参考的一致性 rel_max 2.30e-2~4.88e-2，说明不是内核算错而是 naive per-token INT4 激活量化过粗，经 84 个 MLP Linear 累积放大。",
                "结论：W4A4（INT4 dynamic per-token）在 sm86 上内核可运行但质量 fail；不得视为通过。未用 b_eff/离线量化冒充端到端。",
            ],
        },
    }

    blocked_alternatives = {
        "note": "Humming 0.1.19 支持矩阵对照本机 RTX 3080 sm86：FP8 激活需 SM89+，FP4 激活需 SM100+（UMMA）或 SM120（MMA）。以上格式在 sm86 上 schema 兼容性检查返回 False（未启动 kernel）。",
        "source_refs": {
            "schema_dtype_min_sm": f"{VENV_HUMMING}/schema/humming.py:473-513（is_humming_schema_compatible；dtype_min_sm_version_map float8e4m3/e5m2:89, float4e2m1/e0m3:100）",
            "kernel_check_dtype": f"{VENV_HUMMING}/kernel/humming.py:427-445（float4e2m1: 100 if UMMA else 120; float8e4m3: 89）",
            "ldmatrix_dequant_path": f"{VENV_HUMMING}/config/config.py:137-147（use_ldmatrix_dequant 需无 zero_point 且 sm>=75；int4 weight 条件）",
            "bz_static_assert": f"{VENV_HUMMING}/include/humming/memory/s2r_loader/loader_bzp.cuh:64（static_assert(ElementA::kBits == 16)）",
            "from_safetensors_dynamic": f"{VENV_HUMMING}/layer.py:478-485（'-:' 为排除、'+:' 为覆盖；GSQ 转换器写出 '-:'）",
        },
        "items": {
            "W4A8_FP8_e4m3": {
                **layers["support_matrix_sm86"].get("W4A8_fp8e4m3_symmetric", {}),
                "status": "blocked_unsupported_on_sm86",
                "required_hardware": "SM89+（Ada / Hopper）",
            },
            "W4A8_FP8_e5m2": {
                **layers["support_matrix_sm86"].get("W4A8_fp8e5m2_symmetric", {}),
                "status": "blocked_unsupported_on_sm86",
                "required_hardware": "SM89+（Ada / Hopper）",
            },
            "W4A4_FP4_e2m1": {
                **layers["support_matrix_sm86"].get("W4A4_fp4e2m1_symmetric", {}),
                "status": "blocked_unsupported_on_sm86",
                "required_hardware": "SM100+（UMMA，Blackwell 数据中心）或 SM120（Blackwell 消费/工作站）",
            },
            "W4A4_FP4_e0m3": {
                **layers["support_matrix_sm86"].get("W4A4_fp4e0m3_symmetric", {}),
                "status": "blocked_unsupported_on_sm86",
                "required_hardware": "SM100+（UMMA）或 SM120",
            },
            "W4A8_INT8_with_FP_zero_point_layout": {
                "status": "blocked_jit_compile_error",
                "evidence": "humming_layer_metrics.json -> results[combo=W4A8_int8_fp_zeropoint]；编译错误原文见 humming_layer_metrics.log（loader_bzp.cuh(64): error: static assertion failed / static_assert(ElementA::kBits == 16)）",
                "workaround": "使用 --symmetric 转换检查点（无 FP zero-point），已在 W4A8/W4A4 中使用",
                "layer_probe_failure": (
                    layer_summary.get("W4A8_int8_fp_zeropoint", {}).get("failures", [{}])[0]
                    if layer_summary.get("W4A8_int8_fp_zeropoint", {}).get("failures")
                    else None
                ),
            },
        },
    }

    issues = [
        {
            "id": "T8-I1",
            "issue": "首次 JIT 编译失败：nvrtc 找不到 libnvrtc-builtins.so.13.0（NVRTC_ERROR_BUILTIN_OPERATION_FAILURE）",
            "evidence": "data/reports/weight_quant/humming_jit_initial_failure.log",
            "cause": "venv 内 nvidia cu13 wheel 提供 libnvrtc-builtins.so.13.0 于 /root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib，默认动态库搜索路径未包含该目录",
            "resolution": "设置 LD_LIBRARY_PATH=/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib（已封装进 convert_humming_checkpoint.sh 与运行命令）；未修改 /opt/vv 或系统 CUDA",
            "status": "resolved",
        },
        {
            "id": "T8-I2",
            "issue": "GSQ convert_to_humming.py（commit 03fc1648）写出的 quantization_config.dynamic 使用 '-:<regex>' 前缀，但 humming-kernels 0.1.19 layer.py:478-485 将 '-:' 视为排除断言、'+:' 才作为覆盖",
            "evidence": f"{VENV_HUMMING}/layer.py:478-485；/root/quant/checkpoints/qwen3_06b_gsq4_humming/config.json（dynamic 共 84 项，均 '-:' 前缀）",
            "resolution": "评测脚本 eval_humming_model.py / eval_humming_layers.py 手动构建 HummingLayer（从转换后 tensor + config_groups 构造 HummingWeightSchema，显式指定输入 schema），未调用 from_safetensors；转换检查点保持原样未手工改配置",
            "status": "workaround_used（若需 from_safetensors 直接加载，需把 dynamic key 的 '-:' 改为 '+:' 或升级/固定兼容版本）",
        },
        {
            "id": "T8-I3",
            "issue": "INT8 激活 + 默认 FP-zero-point 权重布局在 sm86 上 JIT 编译失败：loader_bzp.cuh:64 static_assert(ElementA::kBits == 16)",
            "evidence": "data/reports/weight_quant/humming_layer_metrics.json（combo=W4A8_int8_fp_zeropoint, layer=0.mlp.gate_proj, status=blocked_error）；编译错误原文见 data/reports/weight_quant/humming_layer_metrics.log（loader_bzp.cuh(64): static_assert(ElementA::kBits == 16)）",
            "resolution": "INT8/INT4 激活改用 --symmetric 转换检查点（无 zero_point，offset-binary；且 GSQ codebook 0..15 满足对称约束）；W4A16 仍用默认 FP-zero-point 检查点",
            "status": "resolved_by_symmetric_checkpoint",
        },
        {
            "id": "T8-I4",
            "issue": "W4A4（INT4 dynamic per-token）质量严重崩溃",
            "evidence": "data/reports/weight_quant/humming_e2e_eval.json（humming_int4）；humming_layer_metrics.json（W4A4_int4 逐层）",
            "detail": "内核正确性通过近似复核（vs 模拟动态量化 rel_max 2.3e-2~4.9e-2），但 naive per-token INT4 激活量化在真实模型上逐层 ~11-18% 相对误差，经 84 个 MLP Linear 累积导致 PPL 1.3e5",
            "status": "measured_quality_fail（不是内核 blocked，但不可作为可用 W4A4 交付）",
        },
    ]

    unblock_conditions = [
        {
            "item": "W4A4（FP4 激活，e2m1/e0m3）",
            "condition": "需要 Blackwell 级 GPU：SM100+（UMMA 路径，如 B200/GB200 数据中心 Blackwell）或 SM120（消费/工作站 Blackwell），并确认 humming-kernels 0.1.19 FP4 内核可编译/通过精度验证；本机 sm86 不可用。",
        },
        {
            "item": "W4A8（FP8 激活，e4m3/e5m2）",
            "condition": "需要 SM89+ GPU（Ada / Hopper，如 L40S/H100）；本机 sm86 不支持。",
        },
        {
            "item": "W4A4（INT4 激活）可用质量",
            "condition": "需改进激活量化方案（如 group-wise 动态量化 / Hadamard 旋转 / 校准静态 scale，参考权重侧 group 128 或 GSQ 的平滑思路），并在本机/目标卡验证；当前 naive per-token INT4 不可用。",
        },
        {
            "item": "W4A8 + 默认 FP-zero-point 布局",
            "condition": "使用 --symmetric 检查点即可在本机通过（已实现 W4A8）；或等待 Humming 支持 8-bit 激活的 zero-point BZP loader（解除 loader_bzp.cuh:64 kBits==16 限制）。",
        },
        {
            "item": "from_safetensors 直接加载转换产物",
            "condition": "GSQ 转换器改为写出 '+:' dynamic 前缀，或使用与 converter 匹配的 humming 版本；当前用显式 schema 手动构造替代。",
        },
        {
            "item": "NVRTC builtins 缺失",
            "condition": "运行环境设置 LD_LIBRARY_PATH 包含 venv 的 nvidia/cu13/lib（或安装系统级 CUDA NVRTC builtins）；已解决。",
        },
        {
            "item": "35B（Qwen3.6-35B-A3B）GSQ + Humming",
            "condition": "GSQ 4-bit 自动量化需 4×H200 级（见 T7 35B 脚本）；之后可按本 T8 流程转换与评测（W4A16 首选，W4A8 INT8 次选；W4A4 视激活方案/FP4 硬件）。本机未执行。",
        },
    ]

    vendor_adaptation = {
        "scope_note": "本轮不实现 vendor/strata（GGUF C++ 引擎）的 GSQ/Humming 适配；GGUF 引擎不依赖 Humming。以下为后续适配条件登记（T10/后续任务引用）。",
        "conditions": [
            {
                "id": "V-1",
                "item": "权重格式接入路径",
                "detail": "GSQ 产物是 compressed-tensors pack-quantized（uint4 group 128 symmetric + per-group scale），Humming 布局为 int32 packed weight + weight_scale + (零或 FP) zero_point。vendor/strata 当前仅读 GGUF 量化格式；需新增 weight provider/adapter（转换器或加载期转换），最小可行方案是加载期反量化到 BF16/FP16（对应 W4A16 语义），但会失去 4-bit 显存/带宽收益。",
            },
            {
                "id": "V-2",
                "item": "内核调用 vs 反量化路径决策",
                "detail": "两条路线需人类/架构决策：(a) dequant-on-load（不引入 Humming 依赖，vendor 内部按 BF16 权重运行）；(b) 引入 humming-kernels 0.1.19 内核（需处理 C++/CUDA 调用封装、JIT/NVRTC 缓存与 LD_LIBRARY_PATH、Apache-2.0 许可随包声明）。",
            },
            {
                "id": "V-3",
                "item": "W4A8/W4A4 激活量化",
                "detail": "若 vendor 支持 W4A8（INT8 dynamic per-token），需在引擎 MLP 前向接线激活量化与反量化/组合内核；当前 T8 仅在 PyTorch/Python 层验证（INT8 可用、质量 +1.3% PPL vs dequant）；W4A4 因 naive INT4 质量 fail 不建议在 vendor 适配前投入。",
            },
            {
                "id": "V-4",
                "item": "构建/分发与默认路径不变",
                "detail": "新特性必须 opt-in（如 --weight-quant gsq4_humming），默认 GGUF 路径逐字节不变；JIT 缓存/NVRTC 依赖需在安装说明中交代（或预编译 cubin）；不得修改 public/ 契约。",
            },
            {
                "id": "V-5",
                "item": "模型/层映射与验证口径",
                "detail": "Qwen3-0.6B GSQ 只量化 MLP 84 个 Linear（gate/up/down），attention/embed/norm/lm_head 保持 BF16；Qwen3.6-35B-A3B 为 MoE 混合架构，GSQ 需 4×H200 级，vendor 适配需另行设计 MoE 路由层权重加载与验证口径（复用 T8 的 logits MSE/cosine/PPL 口径），并保留回退路径（反量化或原 GGUF）。",
            },
        ],
    }

    artifacts = {}
    rel_files = [
        "build/weight_quant/convert_humming_checkpoint.sh",
        "build/weight_quant/eval_humming_model.py",
        "build/weight_quant/eval_humming_layers.py",
        "build/weight_quant/finalize_t8.py",
        "data/reports/weight_quant/humming_verify_one_default.log",
        "data/reports/weight_quant/humming_verify_one_symmetric.log",
        "data/reports/weight_quant/humming_convert_default.log",
        "data/reports/weight_quant/humming_convert_symmetric.log",
        "data/reports/weight_quant/humming_jit_initial_failure.log",
        "data/reports/weight_quant/humming_env_check.log",
        "data/reports/weight_quant/humming_e2e_eval.log",
        "data/reports/weight_quant/humming_e2e_eval.json",
        "data/reports/weight_quant/humming_layer_metrics.log",
        "data/reports/weight_quant/humming_layer_metrics.json",
    ]
    for rel in rel_files:
        p = REPO / rel
        if p.exists():
            artifacts[rel] = {"path": str(p), "bytes": p.stat().st_size, "sha256": sha256_file(p)}

    result = {
        "schema_version": 1,
        "task": "T8 Humming 内核路径（W4A16 / W4A8 / W4A4）",
        "generated_at_utc": _utc_now(),
        "status": "completed_with_w4a4_quality_fail",
        "summary": {
            "W4A16": {
                "outcome": "pass",
                "selected_format": "uint4 权重 (GSQ 4-bit, group 128, FP zero-point) + BF16 激活",
                "logits_mse_vs_baseline": comps["humming_bf16_vs_baseline"]["logits_mse"],
                "cosine_mean_vs_baseline": comps["humming_bf16_vs_baseline"]["logits_cosine_per_position"]["mean"],
                "logits_mse_vs_dequant": comps["humming_bf16_vs_dequant"]["logits_mse"],
                "cosine_mean_vs_dequant": comps["humming_bf16_vs_dequant"]["logits_cosine_per_position"]["mean"],
                "ppl_wikitext2": ppl_summary["wikitext2"]["humming_bf16"]["ppl"],
                "ppl_c4": ppl_summary["c4_validation_8x512"]["humming_bf16"]["ppl"],
            },
            "W4A8": {
                "outcome": "pass_kernel_path_quality_mild_degradation",
                "selected_format": "uint4 权重 (--symmetric) + INT8 dynamic per-token 激活",
                "logits_mse_vs_baseline": comps["humming_int8_vs_baseline"]["logits_mse"],
                "cosine_mean_vs_baseline": comps["humming_int8_vs_baseline"]["logits_cosine_per_position"]["mean"],
                "logits_mse_vs_dequant": comps["humming_int8_vs_dequant"]["logits_mse"],
                "cosine_mean_vs_dequant": comps["humming_int8_vs_dequant"]["logits_cosine_per_position"]["mean"],
                "ppl_wikitext2": ppl_summary["wikitext2"]["humming_int8"]["ppl"],
                "ppl_c4": ppl_summary["c4_validation_8x512"]["humming_int8"]["ppl"],
            },
            "W4A4": {
                "outcome": "kernel_ran_quality_fail",
                "selected_format": "uint4 权重 (--symmetric) + INT4 dynamic per-token 激活",
                "logits_mse_vs_baseline": comps["humming_int4_vs_baseline"]["logits_mse"],
                "cosine_mean_vs_baseline": comps["humming_int4_vs_baseline"]["logits_cosine_per_position"]["mean"],
                "logits_mse_vs_dequant": comps["humming_int4_vs_dequant"]["logits_mse"],
                "cosine_mean_vs_dequant": comps["humming_int4_vs_dequant"]["logits_cosine_per_position"]["mean"],
                "ppl_wikitext2": ppl_summary["wikitext2"]["humming_int4"]["ppl"],
                "ppl_c4": ppl_summary["c4_validation_8x512"]["humming_int4"]["ppl"],
            },
        },
        "environment": {
            "wsl": env_text.splitlines()[2] if len(env_text.splitlines()) > 2 else None,
            "venv": "/root/quant/venv",
            "opt_vv_modified": False,
            "opt_vv_note": "未使用/未修改 /opt/vv；使用隔离 venv 的 humming-kernels 0.1.19；/opt/vv 与 venv 的 humming/layer.py sha256 相同（只读核对）",
            "humming_kernels": e2e["environment"]["humming_kernels"],
            "humming_file": e2e["environment"]["humming_file"],
            "torch": e2e["environment"]["torch"],
            "transformers": e2e["environment"]["transformers"],
            "compressed_tensors": e2e["environment"]["compressed_tensors"],
            "cuda_device_name": e2e["environment"]["cuda_device_name"],
            "cuda_capability": e2e["environment"]["cuda_capability"],
            "cuda_visible_devices": e2e["environment"]["cuda_visible_devices"],
            "gsq_commit": "03fc16484c369e3127225615d5e03e8d3a6043e3",
            "rco_commit": "9a1e09c07d468109cbe60a1b87d5036034a79d10（未使用）",
            "jit": {
                "cache_root": "/root/.humming/cache",
                "kernel_cache_dirs": 119,
                "with_cubin": 100,
                "failed_dirs": 19,
                "launcher_build_dir": "/root/.humming/cache/launcher/py312_torch211_stable/7f505c95d2150083",
                "ld_library_path_required": "/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib",
                "initial_failure_log": "data/reports/weight_quant/humming_jit_initial_failure.log",
                "initial_failure_excerpt": next(
                    (ln for ln in jit_fail_text.splitlines() if "libnvrtc-builtins" in ln),
                    "libnvrtc-builtins.so.13.0 missing (see log)",
                ),
                "guards": "cuobjpatch/cubin 本地缓存目录 /root/.humming/cache；19 个 failed_dirs 对应首次 NVRTC builtins 缺失与 W4A8 FP-zero-point JIT 编译失败（保留作为证据）",
            },
            "env_check_log": "data/reports/weight_quant/humming_env_check.log",
        },
        "inputs": {
            "base_model": e2e["args"]["base_model"],
            "ct_checkpoint": str(CKPT_BASE / "qwen3_06b_gsq4"),
            "converted_checkpoints": ckpts,
            "prompt_set": e2e["prompt_set"],
            "ppl_protocol": {
                "wikitext2": f"T6 wikitext2_test_ids_8192.json, ppl_tokens={e2e['args']['ppl_tokens']}, stride={e2e['args']['ppl_stride']}",
                "c4": f"T6 c4_val_8x512.json ({e2e['args']['c4_val']})",
            },
        },
        "conversion": {
            "tool": "/root/quant/GSQ/convert_to_humming.py（GSQ commit 03fc1648）",
            "commands": [
                "CUDA_VISIBLE_DEVICES=0 LD_LIBRARY_PATH=/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib:$LD_LIBRARY_PATH /root/quant/venv/bin/python convert_to_humming.py --in-dir /root/quant/checkpoints/qwen3_06b_gsq4 --out-dir /root/quant/checkpoints/qwen3_06b_gsq4_humming --verify-one '.*\\.layers\\.0\\.mlp\\.gate_proj'",
                "CUDA_VISIBLE_DEVICES=0 LD_LIBRARY_PATH=... /root/quant/venv/bin/python convert_to_humming.py --in-dir /root/quant/checkpoints/qwen3_06b_gsq4 --out-dir /root/quant/checkpoints/qwen3_06b_gsq4_humming_sym --verify-one '.*\\.layers\\.0\\.mlp\\.gate_proj' --symmetric",
            ],
            "script": "build/weight_quant/convert_humming_checkpoint.sh",
            "verify_one_default": verify_default,
            "verify_one_symmetric": verify_sym,
            "convert_default": conv_default,
            "convert_symmetric": conv_sym,
            "notes": [
                "存储 4-bit (uint4 容器) 推算 effective bits=4（code_min=0, code_max=15, ct_offset=8, zero_fp_value=8.0），84/84 层 effective-bit histogram {4:84}。",
                "默认转换保留 FP zero-point（has_zero_point=true, is_fp_zero_point=true）；--symmetric 转换去掉 zero_point 并依赖 offset-binary（has_zero_point=false）。",
                "转换日志与 config sha256 见 artifacts / converted_checkpoints；未修改 GSQ 仓库（git status 干净）。",
            ],
        },
        "combos": combos,
        "layer_probe_summary": layer_summary,
        "blocked_alternatives": blocked_alternatives,
        "issues_and_workarounds": issues,
        "unblock_conditions": unblock_conditions,
        "vendor_strata_adaptation": vendor_adaptation,
        "limits": [
            "本机 2×RTX 3080（sm86，20GB），仅使用 GPU0；未验证 Hopper/Blackwell（SM89+/SM100+/SM120 格式）与 FP8/FP4 内核。",
            "GSQ 4-bit 模型为 smoke/verify 规模（T7：num_epochs=1、32 样本、仅 MLP 84 Linear），指标只用于路径验证，不代表生产质量。",
            "端到端评测固定 prompt 8 条/130 positions；PPL 使用 wikitext-2 8192 tokens 与 c4 val 8×512；不是基准复现。",
            "W4A16 激活选 BF16；FP16 未做端到端评测（同支持矩阵可用）。",
            "W4A8/W4A4 激活量化按 Humming 0.1.19 的 dynamic per-token 语义；未测 group-wise/静态校准/Hadamard 变体。",
            "逐层探针使用确定性随机激活（x~N(0,0.05²)，同 GSQ --verify-one），非真实隐藏状态；真实端到端指标以 humming_e2e_eval.json 为准。",
            "显存/耗时仅单次诊断（例如 humming bf16 load 8.20s / eval 9.58s / max alloc 2047.4 MiB），不作效果结论。",
            "反量化路径与 Humming 路径均属有损量化路径，不宣称无损；W4A4 不得视为通过。",
            "subagent 上下文无法拉起 GN-004 独立审查；请主线程在合适时机对 T8 产出执行 GN-004 审查或人工替代审查。",
        ],
        "artifacts": artifacts,
        "next_entry": "主线程：T8 结果回填 tasks.md/checklist I 段；T9（代码发布）可引用本报告 W4A16/W4A8 结论；T10 总交付整合时可引用 vendor_strata_adaptation 与 unblock_conditions。",
    }

    json_path = OUT_DIR / "humming_eval.json"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # ------------------------- Markdown report -------------------------
    def c_line(label, key, c):
        if not c:
            return f"| {label} | — | — | — | — | — |"
        cos = c["logits_cosine_per_position"]
        return (
            f"| {label} | {fmt(c['logits_mse'], 6)} | {fmt(cos['mean'], 6)} | "
            f"{fmt(cos['min'], 6)} | {fmt(c['logits_max_abs'], 4)} | {fmt(c['top1_agreement'], 4)} |"
        )

    ppl_lines = []
    for ds in ["wikitext2", "c4_validation_8x512"]:
        row = ppl_summary[ds]
        b = row["baseline"]
        d = row.get("dequant", {})
        parts = [f"BF16 {fmt(b['ppl'], 4)}"]
        if d:
            parts.append(f"dequant {fmt(d['ppl'], 4)} ({fmt((d.get('rel_delta_vs_baseline') or 0) * 100, 2)}%)")
        for nm, lab in [("humming_bf16", "W4A16"), ("humming_int8", "W4A8"), ("humming_int4", "W4A4")]:
            it = row.get(nm)
            if it:
                parts.append(f"{lab} {fmt(it['ppl'], 4)} ({fmt((it.get('rel_delta_vs_baseline') or 0) * 100, 2)}%)")
        ppl_lines.append(f"- **{ds}**：" + "；".join(parts))

    md = []
    md.append("# T8 Humming 内核路径（W4A16 / W4A8 / W4A4）评测报告\n")
    md.append(f"> 生成日期：{result['generated_at_utc']}（UTC）  ")
    md.append("> 任务：T8（依赖 T7 的 GSQ 4-bit compressed-tensors checkpoint 与环境/数据）。  ")
    md.append("> 说明：本报告只记录本机实测；不伪造通过；W4A4 内核可运行但质量 fail 已如实标注；subagent 无法拉起 GN-004，需主线程审查。\n")
    md.append("## 1. 结论摘要\n")
    md.append("| 组合 | 选定格式（权重 + 激活） | 结论 | 关键读数 |")
    md.append("|---|---|---|---|")
    w4a16 = result["summary"]["W4A16"]
    w4a8 = result["summary"]["W4A8"]
    w4a4 = result["summary"]["W4A4"]
    md.append(
        "| **W4A16** | uint4（GSQ 4-bit，group 128，FP zero-point）+ **BF16** | **pass** | vs BF16：MSE 1.4109、cos 0.9375、PPL wt 39.733（+16.04%）；vs 反量化：MSE 0.00426、cos 0.99988、PPL +0.11% |"
    )
    md.append(
        "| **W4A8** | uint4（`--symmetric`）+ **INT8 dynamic per-token** | **pass（内核路径；质量轻度下降）** | vs BF16：MSE 1.7402、cos 0.9282、PPL wt 40.202（+17.42%）；vs 反量化：MSE 0.1760、cos 0.9928、PPL +1.29% |"
    )
    md.append(
        "| **W4A4** | uint4（`--symmetric`）+ **INT4 dynamic per-token** | **kernel ran / quality fail（不可用）** | 输出有限但 PPL wt 133593.98、MSE 24.04、cos 0.4390、top-1 0.0；naive per-token INT4 逐层误差 11–18% 累积 |"
    )
    md.append(
        "| FP8 / FP4 激活 | 备选 | **blocked（sm86 不支持）** | FP8 需 SM89+；FP4 需 SM100+/SM120；schema 兼容检查 False（未启动 kernel） |"
    )
    md.append("")
    md.append("- Humming 转换（默认 + `--symmetric`）与 `--verify-one` 单层对拍均完成：rel_max **1.111e-3**（阈值 5e-2，OK）。")
    md.append("- `humming-kernels` 版本：隔离 venv `/root/quant/venv` 的 **0.1.19**（`/opt/vv` 未修改）。")
    md.append("- 产物：`data/reports/weight_quant/humming_eval.json`（本报告结构化）、`humming_eval.md`（本文件）、`humming_e2e_eval.json`、`humming_layer_metrics.json`、日志 `data/reports/weight_quant/humming_*.log`。\n")

    md.append("## 2. 环境与版本\n")
    md.append("| 项 | 值 |")
    md.append("|---|---|")
    md.append("| 运行环境 | WSL Ubuntu-24.04，隔离 venv `/root/quant/venv`（未改 `/opt/vv`） |")
    md.append("| GPU | NVIDIA GeForce RTX 3080（sm86 / capability (8,6)），`CUDA_VISIBLE_DEVICES=0` |")
    md.append("| torch / CUDA | 2.11.0+cu130（cuda 13.0） |")
    md.append("| transformers / compressed-tensors | 5.8.1 / 0.15.0.1 |")
    md.append("| humming-kernels | **0.1.19**（`/root/quant/venv/lib/python3.12/site-packages/humming`）；与 `/opt/vv` 的 `layer.py` sha256 相同（只读核对） |")
    md.append("| GSQ / RCO commit | GSQ `03fc16484c369e3127225615d5e03e8d3a6043e3`（git status 干净）；RCO `9a1e09c0…`（未使用） |")
    md.append("| 模型 / 输入 checkpoint | `/root/quant/models/Qwen3-0.6B`（BF16 基线）；CT checkpoint `/root/quant/checkpoints/qwen3_06b_gsq4` |")
    md.append("| 环境检查日志 | `data/reports/weight_quant/humming_env_check.log` |")
    md.append("")
    md.append("### 2.1 JIT 日志与缓存\n")
    md.append("- 缓存根路径：`/root/.humming/cache`；当前 kernel cache 目录 **119** 个（**100** 个含 `kernel.cubin`，**19** 个失败目录保留作证据）；launcher 构建目录 `/root/.humming/cache/launcher/py312_torch211_stable/7f505c95d2150083`。")
    md.append("- **首次 JIT 失败（已留真实日志）**：`nvrtc: error: failed to open libnvrtc-builtins.so.13.0.` → `NVRTC_ERROR_BUILTIN_OPERATION_FAILURE`（日志 `humming_jit_initial_failure.log`）。")
    md.append("- 解决：设置 `LD_LIBRARY_PATH=/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib`（venv 内 nvidia-cuda-nvrtc cu13 wheel 的 builtins 库），不修改 `/opt/vv` 或系统 CUDA。")
    md.append("- 首次成功后 kernel 进缓存；后续 `--verify-one` / 评测 / 逐层探针均从缓存或重新成功编译。\n")

    md.append("## 3. Humming 转换与单层对拍\n")
    md.append("### 3.1 转换命令\n")
    md.append("```bash")
    md.append("# 默认（保留 FP zero-point，用于 W4A16）")
    md.append("CUDA_VISIBLE_DEVICES=0 LD_LIBRARY_PATH=/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib:$LD_LIBRARY_PATH \\")
    md.append("  /root/quant/venv/bin/python convert_to_humming.py \\")
    md.append("  --in-dir /root/quant/checkpoints/qwen3_06b_gsq4 \\")
    md.append("  --out-dir /root/quant/checkpoints/qwen3_06b_gsq4_humming \\")
    md.append("  --verify-one '.*\\.layers\\.0\\.mlp\\.gate_proj'")
    md.append("# 对称（去掉 zero_point，用于 W4A8/W4A4 的 int8/int4 激活）")
    md.append("... --out-dir /root/quant/checkpoints/qwen3_06b_gsq4_humming_sym --symmetric --verify-one '.*\\.layers\\.0\\.mlp\\.gate_proj'")
    md.append("```")
    md.append("- 一键脚本：`build/weight_quant/convert_humming_checkpoint.sh {default|symmetric|verify-only}`。")
    md.append("- 转换日志：`humming_convert_default.log`、`humming_convert_symmetric.log`（均 29 shards、84/84 层、effective-bit histogram `{4: 84}`，exit 0）。")
    md.append("")
    md.append("### 3.2 转换产物与 config\n")
    md.append("| 检查点 | 路径 | 字节 | config sha256 | quant_method | zero_point |")
    md.append("|---|---|---|---|---|---|")
    for key, lab in [("humming_default", "默认布局"), ("humming_symmetric", "对称布局")]:
        c = ckpts[key]
        zc = c["config_groups"]["group_0"]["weights"]
        md.append(
            f"| {lab} | `{c['path']}` | {c['total_bytes']} | `{c['config_sha256'][:16]}…` | {c['quant_method']} | has={zc['has_zero_point']} / fp={zc['is_fp_zero_point']} |"
        )
    md.append("")
    md.append("### 3.3 `--verify-one` 单层对拍\n")
    md.append("| 模式 | symmetric_out | 层 | info | forward max_abs | mean | rel_max | 阈值 5e-2 |")
    md.append("|---|---|---|---|---|---|---|---|")
    for lab, v in [("默认", verify_default), ("--symmetric", verify_sym)]:
        fwd = v.get("forward", {})
        md.append(
            f"| {lab} | {v.get('symmetric_out')} | `{v.get('layer')}` | effective_bits={v.get('info',{}).get('effective_bits')}, code {v.get('info',{}).get('code_min')}..{v.get('info',{}).get('code_max')}, zero_fp={v.get('info',{}).get('zero_fp_value')} | {fmt(fwd.get('max_abs'))} | {fmt(fwd.get('mean_abs'))} | **{fmt(fwd.get('rel_max'))}** | {'OK' if v.get('passed_threshold') else 'FAIL'} |"
        )
    md.append("")
    md.append("### 3.4 关键版本差异（如实记录）\n")
    md.append("- GSQ `convert_to_humming.py` 写出的 `dynamic` 映射键为 `-:<regex>`（注释称其为 per-layer override）；但 **humming 0.1.19** `layer.py:478-485` 把 `-:` 当排除断言、`+:` 才当 override。因此 **未** 使用 `HummingLayer.from_safetensors` 直接加载转换产物；评测脚本按 `--verify-one` 同路径手动构建 `HummingLayer`（`HummingWeightSchema` + `HummingInputSchema` + 直接读 tensor）。")
    md.append("- 转换检查点保持 convert_to_humming.py 原样未修改；如需直接 `from_safetensors`，需把 `dynamic` key 前缀改为 `+:`（Issue T8-I2）。\n")

    md.append("## 4. 端到端评测（同 T7 口径）\n")
    md.append("- Prompt：`build/weight_quant/eval_prompts_v1.json`（8 条中英，130 token positions，vocab 151,936）。")
    md.append("- PPL：wikitext-2 test 8191 targets（8192 tokens，stride 512，16 窗）+ c4 validation 8×512（4088 tokens）。")
    md.append("- logits 以 float32 比较；MSE = `mean((logits_q - logits_ref)^2)`（全部 130×151936 元素）；cosine = 逐 token 位置余弦。")
    md.append("- 脚本：`build/weight_quant/eval_humming_model.py`；日志 `humming_e2e_eval.log`；明细 `humming_e2e_eval.json`。\n")
    md.append("### 4.1 logits 对比\n")
    md.append("| 对比 | MSE | cosine mean | cosine min | max abs | top-1 一致 |")
    md.append("|---|---|---|---|---|---|")
    md.append(c_line("CT 反量化 vs BF16 基线（复核 T7）", "dq", comps.get("dequant_vs_baseline")))
    md.append(c_line("W4A16 (Humming bf16) vs BF16 基线", "h16b", comps.get("humming_bf16_vs_baseline")))
    md.append(c_line("W4A16 vs CT 反量化", "h16d", comps.get("humming_bf16_vs_dequant")))
    md.append(c_line("W4A8 (INT8 dyn per-token) vs BF16 基线", "h8b", comps.get("humming_int8_vs_baseline")))
    md.append(c_line("W4A8 vs CT 反量化", "h8d", comps.get("humming_int8_vs_dequant")))
    md.append(c_line("W4A4 (INT4 dyn per-token) vs BF16 基线", "h4b", comps.get("humming_int4_vs_baseline")))
    md.append(c_line("W4A4 vs CT 反量化", "h4d", comps.get("humming_int4_vs_dequant")))
    md.append("")
    md.append("### 4.2 PPL\n")
    md.extend(ppl_lines)
    md.append("")
    md.append("### 4.3 有限性与显存/耗时（仅诊断）\n")
    md.append(f"- 有限性：`finite_all={result['combos']['W4A16']['logits_finite']['finite'] and result['combos']['W4A8']['logits_finite']['finite'] and result['combos']['W4A4']['logits_finite']['finite']}`（W4A16/W4A8/W4A4 全部 logits / PPL 前向 NaN/Inf 计数为 0；W4A4 虽有限但质量 fail）。")
    md.append("| 路径 | load_s | eval_s | max alloc MiB | max reserved MiB |")
    md.append("|---|---|---|---|---|")
    md.append(f"| BF16 基线 | {fmt(e2e['baseline']['load_time_s'],2)} | {fmt(e2e['baseline']['eval_time_s'],2)} | {e2e['baseline']['memory']['max_memory_allocated_mib']} | {e2e['baseline']['memory']['max_memory_reserved_mib']} |")
    md.append(f"| CT 反量化 | {fmt(e2e['dequant_path']['load_time_s'],2)} | {fmt(e2e['dequant_path']['eval_time_s'],2)} | {e2e['dequant_path']['memory']['max_memory_allocated_mib']} | {e2e['dequant_path']['memory']['max_memory_reserved_mib']} |")
    for mode, lab in [("bf16", "W4A16"), ("int8", "W4A8"), ("int4", "W4A4")]:
        hp = e2e["humming_paths"][mode]
        if hp.get("status") == "completed":
            md.append(
                f"| Humming {lab} | {fmt(hp['load_time_s'],2)} | {fmt(hp['eval_time_s'],2)} | {hp['memory']['max_memory_allocated_mib']} | {hp['memory']['max_memory_reserved_mib']} |"
            )
    md.append("")
    md.append("> 说明：Humming 路径 load 时间包含 84 个 Linear 的 tensor 转换 / transform（首次运行还含 JIT 编译时间，后续缓存命中会更快）；单次测量仅诊断。\n")

    md.append("## 5. 逐组合结论与逐层探针\n")
    md.append("逐层探针：`build/weight_quant/eval_humming_layers.py` → `humming_layer_metrics.json`。8 个代表性 MLP Linear（layer 0/7/14/21/27，覆盖 gate/up [3072×1024] 与 down [1024×3072]），输入 `x ~ N(0, 0.05²)` [16, K] bf16（与 GSQ `--verify-one` 一致）；参考 `W_deq` 为 CT 反量化参考，`y_ref = x @ W_deq^T`，`y_aq = sim_aq(x) @ W_deq^T`（模拟对称 per-token absmax/qmax，qmax=127/7）。\n")
    md.append("### 5.1 W4A16（4-bit 权重 + BF16 激活）— pass\n")
    md.append("- 选定格式：uint4 权重（GSQ 4-bit，group_size=128，effective bits=4，默认 FP zero-point 布局）+ BF16 激活。")
    md.append("- 端到端：相对 BF16 基线 MSE 1.4109 / cosine 0.9375 / PPL wikitext 39.733（+16.04%）、c4 33.386（+12.58%）；相对 T7 反量化路径 MSE 0.004262 / cosine 0.999876 / top-1 一致 0.9846 / PPL +0.11%（wikitext）、-0.10%（c4）。")
    md.append("- 逐层：rel_max vs 权重参考 2.10e-3 ~ 5.79e-3（cosine ≥ 0.999995），全部 finite；与 verify-one 量级一致。")
    md.append("- 显存/耗时诊断：load 8.20 s / eval 9.58 s / max alloc 2047.4 MiB（含首次 JIT 与 84 层 transform）。")
    md.append("- 限制：FP16 激活未做端到端评测；仅 MLP 84 个 Linear 为 4-bit（attention/embed/norm/lm_head BF16）；不宣称无损。\n")

    md.append("### 5.2 W4A8（4-bit 权重 + INT8 激活）— 内核路径 pass（质量轻度下降）\n")
    md.append("- 选定格式：INT8 激活，`InputQuantizationMode.dynamic_token`（per-token absmax scale，as_dtype=float32）；权重使用 `--symmetric` 检查点（uint4 offset-binary，无 zero_point）。")
    md.append("- 支持性：`is_humming_schema_compatible` on sm86 = True；LayerConfig：`a_dtype=int8, b_dtype=uint4, use_ldmatrix_dequant=True, use_flat_weight=True`。")
    md.append("- 端到端：相对 BF16 基线 MSE 1.7402 / cosine 0.9282 / top-1 0.7692；相对反量化路径 MSE 0.1760 / cosine 0.9928 / top-1 0.8923；PPL wikitext 40.202（+17.42% vs 基线，+1.29% vs 反量化）、c4 33.684（+13.58% vs 基线，+0.80% vs 反量化）；finite=true（0 NaN/Inf）。")
    md.append("- 逐层：rel_max vs 权重参考 7.03e-3 ~ 1.40e-2（cosine ≥ 0.999957）；vs 模拟动态量化参考 2.62e-3 ~ 5.83e-3；模拟激活量化单独误差 6.55e-3 ~ 1.04e-2。")
    md.append("- **blocked 证据（替换布局）**：默认 FP-zero-point 检查点 + INT8 激活在 sm86 JIT 编译失败：`loader_bzp.cuh(64): static_assert(ElementA::kBits == 16)` → `NVRTC_ERROR_COMPILATION`（`humming_layer_metrics.json` combo `W4A8_int8_fp_zeropoint`；编译错误原文见 `humming_layer_metrics.log`）。回退：使用 `--symmetric` 检查点（已采用）。")
    md.append("- 限制：只测 naive dynamic per-token；未测 per-group/静态校准/Hadamard；不宣称无损。\n")

    md.append("### 5.3 W4A4（4-bit 权重 + INT4 激活）— 内核可运行但质量 fail（不可用）\n")
    md.append("- 选定格式：INT4 激活，`InputQuantizationMode.dynamic_token`；权重 `--symmetric` 检查点；sm86 schema 兼容=True；LayerConfig：`a_dtype=int4, b_dtype=int4`（同 4-bit 时 KernelConfig 选择 signed int4），`use_ldmatrix_dequant=False, use_flat_weight=True`。")
    md.append("- 端到端：84/84 MLP Linear 前向完成，logits/PPL 无 NaN/Inf；但 **logits MSE 24.0439 vs BF16、cosine mean 0.4390、top-1 一致率 0.0**；**PPL wikitext 133,593.98（mean_nll ~11.80）、c4 54,646.55**。")
    md.append("- 逐层：rel_max vs 权重参考 0.1204 ~ 0.1793（cosine ~0.988–0.990）；vs 模拟 per-token absmax/7 INT4 参考 0.0230 ~ 0.0488；模拟激活量化单独误差本身 0.1124 ~ 0.1818。说明内核与动态 INT4 语义基本一致，质量崩溃来自 naive per-token INT4 激活量化过粗，经 84 层累积放大。")
    md.append("- 结论：**W4A4（INT4 dynamic per-token）内核端到端可运行但质量 fail，不得作为通过交付**；未用 b_eff/离线量化冒充。")
    md.append("- 备选 FP4（e2m1/e0m3）在 sm86 上 schema 兼容=False（需 SM100+ UMMA 或 SM120）；FP8 需 SM89+。Unblock Condition 见 §6。\n")

    md.append("## 6. 支持矩阵、Blocked / Unblock Condition\n")
    md.append("| 激活格式 | sm86 schema 兼容 | 需最低 SM | 本机结论 |")
    md.append("|---|---|---|---|")
    sm = layers["support_matrix_sm86"]
    md.append(f"| BF16（W4A16） | {sm['W4A16_bf16_fp_zeropoint']['compatible_on_sm86']} / sym {sm['W4A16_bf16_symmetric']['compatible_on_sm86']} | SM80+ | **pass** |")
    md.append(f"| INT8（W4A8） | {sm['W4A8_int8_symmetric']['compatible_on_sm86']} | SM75+ | **pass（内核路径）**；需 symmetric 检查点 |")
    md.append(f"| INT4（W4A4） | {sm['W4A4_int4_symmetric']['compatible_on_sm86']} | SM75+ | 内核可运行，**质量 fail** |")
    md.append(f"| FP8 e4m3 / e5m2 | {sm['W4A8_fp8e4m3_symmetric']['compatible_on_sm86']} / {sm['W4A8_fp8e5m2_symmetric']['compatible_on_sm86']} | **SM89+**（Ada/Hopper） | blocked（本机 sm86） |")
    md.append(f"| FP4 e2m1 / e0m3 | {sm['W4A4_fp4e2m1_symmetric']['compatible_on_sm86']} / {sm['W4A4_fp4e0m3_symmetric']['compatible_on_sm86']} | **SM100+（UMMA）/ SM120（MMA）** | blocked（本机 sm86） |")
    md.append("")
    md.append("**Unblock Condition：**")
    for u in unblock_conditions:
        md.append(f"- **{u['item']}**：{u['condition']}")
    md.append("")
    md.append("**源码证据位置（只读检查，venv 0.1.19 与 /opt/vv 相同）：**")
    for k, v in blocked_alternatives["source_refs"].items():
        md.append(f"- `{k}`：`{v}`")
    md.append("")

    md.append("## 7. 限制与诚实边界\n")
    for lim in result["limits"]:
        md.append(f"- {lim}")
    md.append("")

    md.append("## 8. vendor/strata 后续适配条件登记（本轮不实现）\n")
    md.append(f"> {vendor_adaptation['scope_note']}\n")
    for c in vendor_adaptation["conditions"]:
        md.append(f"- **{c['id']} {c['item']}**：{c['detail']}")
    md.append("")

    md.append("## 9. 证据索引与复现\n")
    md.append("| 文件 | 字节 | sha256（前 16） |")
    md.append("|---|---|---|")
    for rel, info in artifacts.items():
        md.append(f"| `{rel}` | {info['bytes']} | `{info['sha256'][:16]}…` |")
    md.append("")
    md.append("复现命令（WSL，root）：")
    md.append("```bash")
    md.append("export LD_LIBRARY_PATH=/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib:$LD_LIBRARY_PATH")
    md.append("bash /mnt/c/CX-S/build/weight_quant/convert_humming_checkpoint.sh default")
    md.append("bash /mnt/c/CX-S/build/weight_quant/convert_humming_checkpoint.sh symmetric")
    md.append("CUDA_VISIBLE_DEVICES=0 /root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/eval_humming_model.py \\")
    md.append("  --ct-dir /root/quant/checkpoints/qwen3_06b_gsq4 \\")
    md.append("  --base-model /root/quant/models/Qwen3-0.6B \\")
    md.append("  --act-modes bf16 int8 int4 \\")
    md.append("  --out /mnt/c/CX-S/data/reports/weight_quant/humming_e2e_eval.json")
    md.append("CUDA_VISIBLE_DEVICES=0 /root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/eval_humming_layers.py \\")
    md.append("  --out /mnt/c/CX-S/data/reports/weight_quant/humming_layer_metrics.json")
    md.append("/root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/finalize_t8.py")
    md.append("```")
    md.append("")
    md.append("## 三段交接（rules-5）\n")
    md.append("### (1) 工程过程\n")
    md.append("读取 T8 任务定义（tasks.md T8 / checklist I 段 / spec 工作流 C / AC-13）与 T6/T7 落盘产物（env_manifest.json、env_check.json、gsq_small.json/.md、gsq_small_dequant_eval.json、README_pipeline.md）→ 只读检查 `/root/quant/venv` 的 humming 0.1.19 支持矩阵与图层 API（schema/humming.py、config/config.py、kernel/humming.py、layer.py、transform.py、loader_bzp.cuh）→ 确认 GPU0 空闲（~1.1 GiB 已用）→ 首次 `--verify-only` 暴露 NVRTC builtins 缺失并定位到 venv nvidia cu13 wheel，设置 LD_LIBRARY_PATH 后 `--verify-one` 默认/`--symmetric` 均通过（rel_max 1.111e-3）→ 运行 `convert_to_humming.py` 生成 `/root/quant/checkpoints/qwen3_06b_gsq4_humming`（默认 FP zero-point）与 `..._humming_sym`（`--symmetric`），84/84 层 effective bits=4 → 发现 0.1.19 `from_safetensors` 的 `-:`/`+:` dynamic 语义与 GSQ 转换器不一致 → 编写 `eval_humming_model.py`（手动构建 HummingLayer；BF16 基线 + CT 反量化 + W4A16/W4A8/W4A4 端到端，同 T7 的 logits MSE/cosine/top1 与 PPL 口径）并在 GPU0 跑通三模式 → 编写 `eval_humming_layers.py` 做 8 个代表性 Linear 的逐层误差与 sm86 支持矩阵检查（同时留下 FP-zero-point + INT8 的 JIT 失败证据与 FP8/FP4 不兼容证据）→ 捕获真实 NVRTC 首次失败日志与 env check 日志 → 编写 `finalize_t8.py` 生成 `humming_eval.json` + `humming_eval.md`（含 Unblock Condition 与 vendor/strata 后补条件）。\n")
    md.append("### (2) 交接状态\n")
    md.append("- T8 各项状态：转换与 `--verify-one` = **已闭合**；`humming-kernels` 版本/JIT 日志 = **已闭合**；W4A16 端到端 = **已闭合（pass）**；W4A8（INT8 dynamic per-token）= **已闭合（内核路径 pass，质量轻度下降）**；W4A4（INT4 dynamic per-token）= **已闭合（kernel ran / quality fail，不计为通过；FP4/FP8 在 sm86 blocked 已记录）**；报告与 JSON = **已闭合**（`humming_eval.json/.md`）；vendor 后补条件 = **已登记（未实现，按授权）**。")
    md.append("- 未闭合/待主线程：GN-004 独立审查（本 subagent 无法拉起）；T9 发布可引用本报告；GPU0 结束后无残留进程（见交接结果）。")
    md.append("- 上下文：无未落盘临时状态；所有数字来自 `data/reports/weight_quant/` 落盘 JSON 与日志。\n")
    md.append("### (3) 最终结果\n")
    md.append("- 转换：`/root/quant/checkpoints/qwen3_06b_gsq4_humming`（1,131,153,778 B，config sha `cc663c99…`）、`/root/quant/checkpoints/qwen3_06b_gsq4_humming_sym`（1,127,009,025 B，config sha `3b86ffd9…`）；`--verify-one` rel_max **1.111e-3**（两次均 OK）。")
    md.append("- W4A16：vs BF16 MSE 1.410879 / cos 0.937495 / PPL wt 39.7327（+16.04%）/ c4 33.3864；vs 反量化 MSE 0.004262 / cos 0.999876 / top-1 0.9846 / PPL +0.11%；finite=true。")
    md.append("- W4A8（INT8 dyn per-token，symmetric）：vs BF16 MSE 1.740163 / cos 0.928180 / PPL wt 40.2023（+17.42%）/ c4 33.6840；vs 反量化 MSE 0.175957 / cos 0.992774 / top-1 0.8923 / PPL +1.29%；finite=true。")
    md.append("- W4A4（INT4 dyn per-token，symmetric）：内核端到端可运行且 finite=true，但 vs BF16 MSE 24.043864 / cos 0.439046 / top-1 0.0 / PPL wt 133,593.98 / c4 54,646.55 → **质量 fail**；FP8/FP4 在 sm86 blocked（SM89+/SM100+/SM120）。")
    md.append("- 版本/JIT：`humming-kernels 0.1.19`；首次 JIT 因缺 `libnvrtc-builtins.so.13.0` 失败，已通过 LD_LIBRARY_PATH 解决；缓存 119 目录/100 cubin/19 failed dirs。")
    md.append("- 报告/JSON：`data/reports/weight_quant/humming_eval.json`、`humming_eval.md`；精细化读数：`humming_e2e_eval.json`、`humming_layer_metrics.json`；脚本：`build/weight_quant/{convert_humming_checkpoint.sh,eval_humming_model.py,eval_humming_layers.py,finalize_t8.py}`；日志：`data/reports/weight_quant/humming_*.log`。")
    md.append("- 结论：W4A16 pass；W4A8 内核路径 pass（质量可控）；W4A4 诚实标质量 fail + 硬件/方案 Unblock；vendor/strata 后补条件已登记；未伪造通过；`/opt/vv` 未改。")

    md_path = OUT_DIR / "humming_eval.md"
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[T8] wrote {json_path}")
    print(f"[T8] wrote {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
