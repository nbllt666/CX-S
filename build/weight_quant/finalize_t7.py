#!/usr/bin/env python3
"""T7 汇总脚本：读取 T6/T7 实体产物，写出 data/reports/weight_quant/gsq_small.json。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # C:/CX-S (or /mnt/c/CX-S)
REPORT_DIR = ROOT / "data" / "reports" / "weight_quant"
WQ_DIR = ROOT / "build" / "weight_quant"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def info(path: Path) -> dict:
    return {"path": str(path), "size": path.stat().st_size, "sha256": sha256_file(path)} if path.exists() else {"path": str(path), "exists": False}


def main() -> int:
    manifest = json.loads((REPORT_DIR / "gsq_small_checkpoint_manifest.json").read_text(encoding="utf-8"))
    eval_obj = json.loads((REPORT_DIR / "gsq_small_dequant_eval.json").read_text(encoding="utf-8"))
    env_manifest = json.loads((WQ_DIR / "env_manifest.json").read_text(encoding="utf-8"))
    dataset_manifest = json.loads((REPORT_DIR / "dataset_manifest.json").read_text(encoding="utf-8"))

    cfg_path = WQ_DIR / "configs" / "qwen3_06b_gsq4.yaml"
    cmp = eval_obj["comparison"]
    base = eval_obj["baseline"]
    deq = eval_obj["dequant_path"]

    report = {
        "schema_version": 1,
        "task": "T7 GSQ 4-bit automatic quantization (small model) + dequantized path + 35B scripts",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": {
            "gsq_4bit_small_model": "completed",
            "dequant_path_eval": "completed",
            "qwen36_35b_scripts": "ready_not_run_local_hw_limit",
            "rco_integration": "not_run_no_automatic_integration",
            "honesty_note": "smoke/verify-scale GSQ (num_epochs=1, 32 train/8 val/16 GPTQ, len 512); only MLP linears quantized; dequant path is lossy vs BF16; 35B not executed locally.",
        },
        "environment": {
            "wsl_paths": {
                "gsq_repo": "/root/quant/GSQ",
                "rco_repo": "/root/quant/RCO",
                "venv": "/root/quant/venv",
                "model": "/root/quant/models/Qwen3-0.6B",
                "processed_data": "/root/quant/data/processed",
                "run_dir": manifest.get("run_dir"),
                "checkpoint": manifest.get("checkpoint_dir"),
            },
            "clones": {
                "GSQ": env_manifest["clones"]["GSQ"],
                "RCO": env_manifest["clones"]["RCO"],
            },
            "venv_key_packages": env_manifest["isolated_venv"]["installed_key_packages"],
            "opt_vv_modified_by_t7": False,
            "flash_attn": "not installed (T6 SKIP_FLASH_ATTN=1); GSQ training/eval did not import it",
            "gpu_policy": "GPU0 only (CUDA_VISIBLE_DEVICES=0); GPU1 used concurrently by another task (T5) and was not touched; training/eval processes exited and GPU0 released after runs",
        },
        "inputs": {
            "model": {
                "model_id": "Qwen/Qwen3-0.6B",
                "revision": "c1899de289a04d12100db370d81485cdf75e47ca",
                "local_path": "/root/quant/models/Qwen3-0.6B",
                "model_safetensors_sha256": "f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b",
                "manifest": "data/reports/weight_quant/small_model_manifest.json",
            },
            "calibration_data": {
                "source": "T6 processed c4 slices from allenai/c4 (en/c4-train.00000-of-01024.json.gz / validation.00000-of-00008.json.gz)",
                "train_slice": dataset_manifest["slices"]["c4_calib_32x512"],
                "val_slice": dataset_manifest["slices"]["c4_val_8x512"],
                "gptq_slice": dataset_manifest["slices"]["c4_gptq_16x512"],
                "manifest": "data/reports/weight_quant/dataset_manifest.json",
                "usage": "run_gsq_small.py injects dataset_name=c4_slices loader reading these exact token chunks; GSQ source repo is not modified",
            },
        },
        "gsq_config": {
            "path": str(cfg_path.relative_to(ROOT)).replace("\\", "/"),
            "sha256": sha256_file(cfg_path),
            "derived_from": "GSQ configs/local/verify_qwen3_06b_humming.yaml (2-bit verify) with gsq_bits 2->4, gptq.wbits 2->4, local model path, c4_slices dataset, /root/quant output dirs",
            "scale": "smoke/verify scale (NOT production: production uses 4096 samples, max_length 4096, num_epochs 10, gptq nsamples 512)",
            "values": {
                "model": {"name": "/root/quant/models/Qwen3-0.6B", "device": "cuda", "dtype": "bfloat16", "dummy": False},
                "data": {"dataset_name": "c4_slices", "batch_size": 8, "num_samples": 32, "val_samples": 8, "max_length": 512, "num_workers": 0},
                "quantization": {"gsq_bits": 4, "init_method": "gptq", "gsq_enabled": True, "start_layer": 0, "self_attn": False, "std": 0.01, "temperature": [2, 0.5], "scale": [10, 50], "groupsize": 128, "strength": 6, "logits_dtype": "bfloat16"},
                "training": {"num_epochs": 1, "device_microbatch_size": 4, "lr1": 0.0002, "lr2": 0.0001, "weight_decay": 1.0, "checkpoint_dir": "/root/quant/gsq_ckpt/qwen3-06b-gsq4", "log_dir": "/root/quant/gsq_logs/qwen3-06b-gsq4", "act_cache_dir": "/root/quant/gsq_ckpt/act_cache_gsq4", "eval_baseline": False, "ppl_eval_every_n_layers": 0},
                "gptq": {"nsamples": 16, "wbits": 4, "sym": True, "trits": False, "percdamp": 0.1, "blocksize": 128, "groupsize": 128, "static_groups": False, "prunen": 0, "prunem": 0},
                "wandb": False,
            },
        },
        "commands": [
            {
                "stage": "train",
                "cmd": "cd /root/quant/GSQ && CUDA_VISIBLE_DEVICES=0 HF_HUB_OFFLINE=1 /root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/run_gsq_small.py --config /mnt/c/CX-S/build/weight_quant/configs/qwen3_06b_gsq4.yaml",
                "log": "data/reports/weight_quant/gsq_small_train.log",
                "logger_log": "data/reports/weight_quant/gsq_small_train_logger.log",
                "exit_code": 0,
                "wall_time_s": 537.5246322154999,
                "run_id": "20261220-092252_a67a2f",
                "completed_layers": "28/28 (last_completed_layer=27)",
            },
            {
                "stage": "assemble_compressed_tensors",
                "cmd": "cd /root/quant/GSQ && CUDA_VISIBLE_DEVICES='' HF_HUB_OFFLINE=1 /root/quant/venv/bin/python save_model.py --config /mnt/c/CX-S/build/weight_quant/configs/qwen3_06b_gsq4.yaml --out-dir /root/quant/checkpoints/qwen3_06b_gsq4",
                "log": "data/reports/weight_quant/gsq_small_save.log",
                "exit_code": 0,
            },
            {
                "stage": "dequant_eval",
                "cmd": "CUDA_VISIBLE_DEVICES=0 HF_HUB_OFFLINE=1 /root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/eval_quant_model.py --ct-dir /root/quant/checkpoints/qwen3_06b_gsq4 --base-model /root/quant/models/Qwen3-0.6B --prompts /mnt/c/CX-S/build/weight_quant/eval_prompts_v1.json --out /mnt/c/CX-S/data/reports/weight_quant/gsq_small_dequant_eval.json",
                "log": "data/reports/weight_quant/gsq_small_eval.log",
                "exit_code": 0,
            },
            {
                "stage": "full_repro_script",
                "cmd": "wsl -u root -d Ubuntu-24.04 -e bash /mnt/c/CX-S/build/weight_quant/run_gsq_small.sh",
                "note": "orchestrates preflight/train/save+manifest/eval with same commands and logs",
            },
        ],
        "checkpoint": {
            "path": manifest["checkpoint_dir"],
            "manifest": "data/reports/weight_quant/gsq_small_checkpoint_manifest.json",
            "run_dir": manifest["run_dir"],
            "progress_json": manifest.get("progress_json"),
            "config_json_sha256": "ee089eccf8d3cd278fe57b9297b9e48aba403c87fc2a6c95113d22b1f7622e67",
            "index_json_sha256": "c59ae6c880046265b64566cdafd9c716413862fa14844742393ef5f5be536999",
            "file_count": manifest["file_count"],
            "total_bytes": manifest["total_bytes"],
            "total_mib": manifest["total_mib"],
            "shards": 29,
            "tensor_count_in_index": manifest["tensor_count_in_index"],
            "weight_packed_tensor_count": manifest["weight_packed_tensor_count"],
            "quantized_modules": "84 MLP linears (28 layers x gate_proj/up_proj/down_proj); attention/embedding/norm/lm_head remain BF16 (per GSQ self_attn=false default and save_model ignore list)",
            "quantization_config": manifest["quantization_config"],
            "run_dir_size": "467M",
            "checkpoint_dir_size": "1.1G",
        },
        "dequant_eval": {
            "json": "data/reports/weight_quant/gsq_small_dequant_eval.json",
            "log": "data/reports/weight_quant/gsq_small_eval.log",
            "prompts_file": "build/weight_quant/eval_prompts_v1.json",
            "method": deq["checkpoint_info"]["dequant_method"],
            "checkpoint_info": deq["checkpoint_info"],
            "compute_dtype": deq["compute_dtype"],
            "prompt_count": cmp["prompt_count"],
            "total_positions": cmp["total_positions"],
            "vocab_size": cmp["vocab_size"],
            "logits_mse": cmp["logits_mse"],
            "logits_rmse": cmp["logits_rmse"],
            "logits_mean_abs": cmp["logits_mean_abs"],
            "logits_max_abs": cmp["logits_max_abs"],
            "logits_cosine_per_position": cmp["logits_cosine_per_position"],
            "top1_agreement": cmp["top1_agreement"],
            "top1_same_positions": cmp["top1_same_positions"],
            "finite_all": cmp["finite_all"],
            "baseline_logits_finite": base["logits_finite"],
            "dequant_logits_finite": deq["logits_finite"],
            "ppl": cmp["ppl"],
            "diagnostics": {
                "baseline": {"load_time_s": base["load_time_s"], "eval_time_s": base["eval_time_s"], "memory": base["memory"]},
                "dequant": {"load_time_s": deq["load_time_s"], "eval_time_s": deq["eval_time_s"], "memory": deq["memory"]},
                "total_script_time_s": eval_obj["total_script_time_s"],
            },
            "per_prompt": cmp["per_prompt"],
            "notes": eval_obj["notes"],
        },
        "rco": {
            "status": "not_run_no_automatic_integration",
            "commit": "9a1e09c07d468109cbe60a1b87d5036034a79d10",
            "why_not_run": "GSQ uniform 4-bit does not require RCO bitwidth allocation; RCO has no automatic integration into GSQ; RCO 4-bit/GPTQ codebook differs from GSQ GumbelQuantizerInt uint4 format; no adapter exists in either repo",
            "spec_wording_deviation": "RCO commit 9a1e09c0 has no rco-allocation.txt; actual outputs are <layer-dir>/projected_gumbel_<objective>_bw<bw_tag>_target<avg>_<calibration>_<samples>s_grp<hash>.txt/.json (each line '<layer>: <bitwidth>')",
            "adapter_exists": False,
            "execution": "not executed locally (only command skeleton for 35B in build/weight_quant/qwen36_35b/rco_commands.sh)",
        },
        "qwen36_35b": {
            "status": "not_run_local_hw_limit",
            "executed_locally": False,
            "dir": "build/weight_quant/qwen36_35b/",
            "files": [
                "build/weight_quant/qwen36_35b/README.md",
                "build/weight_quant/qwen36_35b/qwen36_35b_gsq4.yaml",
                "build/weight_quant/qwen36_35b/run_gsq_qwen36_35b.sh",
                "build/weight_quant/qwen36_35b/rco_commands.sh",
                "build/weight_quant/qwen36_35b/resource_requirements.md",
                "build/weight_quant/qwen36_35b/validation_checklist.md",
            ],
            "resources": {
                "recommended": "4xH200 (141GB-class), NPROC=4; GSQ README: 4 GPU ~12h / 8 GPU ~6h / 16 GPU ~3h for 40 layers",
                "local_hardware": "2xRTX 3080 20GB (sm86) -> insufficient (35B BF16 ~70GB weights)",
                "storage_note": "suggest >=300GB scratch for ${GSQ_RUNTIME} (act cache 4096x4096x2048x2B ~68.7GB train + ~10.7GB gpt/val; checkpoints extra)",
                "model_download": "not downloaded locally (per authorization: no 35B large weights)",
            },
            "config_key_values": {"gsq_bits": 4, "gptq_wbits": 4, "groupsize": 128, "init_method": "gptq", "gsq_enabled": True, "self_attn": False, "dataset_name": "open_thoughts", "num_samples": 4096, "max_length": 4096, "num_epochs": 10, "gptq_nsamples": 512, "wandb": False},
        },
        "limitations_and_deviations": [
            "规模：GSQ 训练采用仓库 verify/smoke 规模（num_epochs=1、32 train、8 val、16 GPTQ、max_length=512），非生产规模（4096/4096/10 epochs/512 GPTQ）；量化质量指标仅作路径验证，不代表 GSQ 论文/生产效果。",
            "量化范围：仓库默认 self_attn=false 且 save_model 的 ignore 列表忽略 self_attn/embedding/norm/lm_head，因此仅 MLP(gate/up/down) 84 个 Linear 为 4-bit 分组对称量化，其余保持 BF16。",
            "校准数据：使用 T6 准备好的 c4 确定性切片（已 tokenize）；通过 run_gsq_small.py 注入 c4_slices 数据集，未修改 GSQ 仓库（git status dirty=0）；未走 GSQ 原生 c4 在线加载（避免重新下载/随机切分差异）。",
            "RCO 未运行且无自动集成；产物命名与 spec 措辞差异已如实登记；未声称端到端 RCO+GSQ。",
            "反量化路径为 4-bit 权重解压为 bf16 dense matmul，属有损路径，不宣称无损；PPL 评测切片较小（wikitext 8192 tokens/stride 512、c4 val 8x512），不是基准复现。",
            "GPU：仅使用 GPU0；训练/评测期间 GPU1 被并行任务使用，未触碰；进程均正常退出（exit_code=0）。",
            "flash-attn 未安装（T6 偏差延续）；GSQ 训练/eval 未导入。",
            "/opt/vv、public/、vendor/strata、cx_*、tests/、data/generated/、本 spec 三件套均未修改；无密钥输出。",
            "35B 配置/脚本/资源/校验清单已就绪但本地未执行（not_run_local_hw_limit）；未下载 35B 权重。",
        ],
        "evidence_files": {
            "report_md": "data/reports/weight_quant/gsq_small.md",
            "report_json": "data/reports/weight_quant/gsq_small.json",
            "config": "build/weight_quant/configs/qwen3_06b_gsq4.yaml",
            "launcher": "build/weight_quant/run_gsq_small.py",
            "run_script": "build/weight_quant/run_gsq_small.sh",
            "eval_script": "build/weight_quant/eval_quant_model.py",
            "prompts": "build/weight_quant/eval_prompts_v1.json",
            "summarizer": "build/weight_quant/summarize_gsq_checkpoint.py",
            "finalizer": "build/weight_quant/finalize_t7.py",
            "checkpoint_manifest": "data/reports/weight_quant/gsq_small_checkpoint_manifest.json",
            "dequant_eval_json": "data/reports/weight_quant/gsq_small_dequant_eval.json",
            "train_log": info(REPORT_DIR / "gsq_small_train.log"),
            "train_logger_log": info(REPORT_DIR / "gsq_small_train_logger.log"),
            "save_log": info(REPORT_DIR / "gsq_small_save.log"),
            "eval_log": info(REPORT_DIR / "gsq_small_eval.log"),
        },
    }

    out = REPORT_DIR / "gsq_small.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    print("summary:", json.dumps({
        "status": report["status"],
        "checkpoint": {k: report["checkpoint"][k] for k in ("path", "total_mib", "shards", "weight_packed_tensor_count")},
        "logits_mse": report["dequant_eval"]["logits_mse"],
        "cosine_mean": report["dequant_eval"]["logits_cosine_per_position"]["mean"],
        "top1_agreement": report["dequant_eval"]["top1_agreement"],
        "ppl": {k: {"baseline": v["baseline"]["ppl"], "dequant": v["dequant"]["ppl"]} for k, v in report["dequant_eval"]["ppl"].items()},
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
