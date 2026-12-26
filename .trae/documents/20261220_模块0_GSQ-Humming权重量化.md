---
timestamp: "2026-12-20 10:40:00"
issue_id: "模块0-20261220-03"
status: "已完成"
related_files:
  - "c:/CX-S/build/weight_quant/README_pipeline.md"
  - "c:/CX-S/build/weight_quant/env_manifest.json"
  - "c:/CX-S/build/weight_quant/configs/qwen3_06b_gsq4.yaml"
  - "c:/CX-S/build/weight_quant/qwen36_35b/"
  - "c:/CX-S/data/reports/weight_quant/gsq_small.md"
  - "c:/CX-S/data/reports/weight_quant/gsq_small.json"
  - "c:/CX-S/data/reports/weight_quant/gsq_small_dequant_eval.json"
  - "c:/CX-S/data/reports/weight_quant/humming_eval.md"
  - "c:/CX-S/data/reports/weight_quant/humming_eval.json"
affected_modules: ["模块0"]
---

# 模块0 ISTA GSQ-RCO 权重自动量化 + Humming 内核（T6–T8）

> 对应 spec：`.trae/specs/execute-seal4-kv-compression/`（Task 6–8，工作流 C）。授权：2026-12-20 AskUserQuestion（允许联网 clone/安装 IST-DASLab GSQ/RCO 与 Humming 相关依赖；vLLM 先行 + vendor 后补；W4A16/W4A8/W4A4；小模型端到端 + 35B 脚本；不改 `/opt/vv`）。
> 状态说明：**已完成**（T10 总交付 GN-004 终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` 警示放行、AC-10 4/5；W1–W2 已修、W3–W5 已登记）。

## 第一章：问题分析

- 人类要求在 seal4 之外加入「ISTA 方式（GSQ + RCO）自动量化权重」并允许反量化路径，支持 W4A16/W4A8/W4A4，使用蚂蚁 Humming 内核；落点 vLLM 先行 + vendor 后补（本轮登记后补条件）；本地 2×RTX 3080 (sm86, 20 GB) 只能小模型端到端 + 35B 脚本就绪（GSQ README：Qwen3.5-35B-A3B 需 4×H200 级）。
- 环境既有 WSL `/opt/vv`（vLLM 0.34.0 wheel + `humming-kernels 0.1.19` + `vllm_gguf_plugin 0.0.5` + `cxs_residual_hook 0.0.1` + `.pth`）不得修改；需要隔离环境 clone GSQ/RCO、下载小模型与数据。

## 第二章：方案

- **T6 环境/模型/数据**：WSL `/root/quant` clone GSQ（`03fc16484c369e3127225615d5e03e8d3a6043e3`）与 RCO（`9a1e09c07d468109cbe60a1b87d5036034a79d10`）；`/opt/vv` 只读快照；隔离 venv `/root/quant/venv`（uv 0.14 + GSQ `scripts/setup_env.sh`，torch 2.11.0+cu130、transformers 5.8.1、compressed-tensors 0.15.0.1、humming-kernels `[cu13]==0.1.19`、vllm 0.20.2）；小模型 `Qwen/Qwen3-0.6B`（rev `c1899de2…`，1.52 GB）；数据 wikitext-2 + c4 切片（hf-mirror，sha 记录）。
- **T7 GSQ 4-bit + 反量化 + 35B**：配置 `qwen3_06b_gsq4.yaml`（`gsq_bits=4`、gptq init wbits=4、group 128、sym、num_epochs=1、32/8/16 samples、max_length 512、batch 8；仅 MLP 84 Linear 量化）；`save_model.py` 产出 compressed-tensors checkpoint；反量化路径（CT decompress→bf16 dense matmul）对比 BF16 基线 logits MSE/cosine/top-1 与 PPL；`build/weight_quant/qwen36_35b/` 脚本/配置/资源需求（4×H200，不本地执行）。
- **T8 Humming 内核**：`convert_to_humming.py` 转默认（FP zero-point，W4A16）与 `--symmetric`（W4A8/W4A4）两份布局；`--verify-one` 单层对拍；按 Humming 0.1.19 支持矩阵在 sm86 选型：W4A16=BF16、W4A8=INT8 dynamic per-token、W4A4=INT4 dynamic per-token；FP8 需 SM89+、FP4 需 SM100+/SM120 在 sm86 blocked；评测脚本按 `--verify-one` 同路径构建 `HummingLayer`（绕开 `-:<regex>` 语义差异，转换产物未改）。

## 第三章：实现步骤

- [x] **T6**（subagent `a7d55ce5-df37-4c23-9054-cc244e215fc9`）：clone/快照/venv/模型/数据/pipeline 文档/复现脚本落地；`env_manifest.json`、`env_check.json`、`small_model_manifest.json`、`dataset_manifest.json`；偏差：HF 直连超时改 hf-mirror、flash-attn 跳过、humming 0.1.0→0.1.19、RCO 无 `rco-allocation.txt`、c4 validation oid 未核、无 RCO 独立 venv。
- [x] **T7**（subagent `f82cdde0-6db9-4859-80e5-824885faa235`）：GSQ 4-bit 量化 28/28 层完成（run `20261220-092252_a67a2f`，537.52 s，GPU0）→ `/root/quant/checkpoints/qwen3_06b_gsq4`（1,127,008,437 B、29 shards、479 tensor、84 `weight_packed`；config sha `ee089ecc…2e67`）；反量化评测（`eval_prompts_v1.json` 8 条/130 positions；wikitext 8191 / c4 4088 targets）：**logits MSE 1.410553、cosine mean 0.937612（median 0.966586/min 0.514467/max 0.988755）、top-1 101/130=0.776923、max abs 12.707、0 NaN/Inf（各 19,751,680 元素）**；PPL wikitext 34.2395→39.6902（+15.92%）、c4 29.6566→33.4185（+12.68%）；`gsq_small.md/.json`；35B 脚本 `build/weight_quant/qwen36_35b/`（`not_run_local_hw_limit`）；**RCO 未运行**（与 GSQ 无自动集成，多 bit GPTQ 码本与 GSQ uint4 分组标量格式不同，无适配器）。
- [x] **T8**（subagent `2a7bc037-8d74-47a7-8211-349f24b98594`）：转换 `/root/quant/checkpoints/qwen3_06b_gsq4_humming`（默认，1,131,153,778 B）与 `_humming_sym`（1,127,009,025 B）；`--verify-one layers.0.mlp.gate_proj`：`effective_bits=4, ct_offset=8, zero_fp_value=8.0, max_abs=4.883e-04, rel_max=1.111e-03`（阈值 5e-2 **OK**）；`humming-kernels 0.1.19`（venv；`/opt/vv` 未改）；首次 JIT 缺 `libnvrtc-builtins.so.13.0` → 设 `LD_LIBRARY_PATH=.../nvidia/cu13/lib` 后成功（缓存 `/root/.humming/cache`）；**W4A16（BF16 激活）pass**：84/84 MLP 经 Humming 内核端到端 finite；vs BF16 logits MSE 1.410879/cosine 0.937495/top-1 0.7923/PPL wikitext 39.7327（+16.04%）；vs T7 反量化 MSE 0.004262/cosine 0.999876/top-1 0.9846/PPL +0.11%/−0.10%；**W4A8（INT8 dynamic per-token）内核路径 pass**：`--symmetric` + `dynamic_token`；vs BF16 MSE 1.740163/cosine 0.928180/top-1 0.7692；vs 反量化 MSE 0.175957/cosine 0.992774/top-1 0.8923；PPL wikitext 40.2023（+1.29% vs 反量化）/c4 33.6840（+0.80%）；退路证据：默认 FP-zero-point + INT8 激活 sm86 JIT 失败 `loader_bzp.cuh:64 static_assert(ElementA::kBits == 16)`；**W4A4（INT4 dynamic per-token）质量 fail**：84/84 层 finite 但 vs BF16 MSE **24.043864**/cosine **0.439046**/top-1 **0.0**/PPL 133,593.98；逐层 rel_max 0.1204~0.1793（vs 模拟 per-token INT4 参考 0.0230~0.0488，激活量化单独误差 0.1124~0.1818 → 内核语义基本一致，naive INT4 激活量化过粗被 84 层放大）；FP8/FP4 sm86 schema 不兼容/blocked；Unblock：group-wise/Hadamard/校准激活量化 或 Blackwell FP4；报告 `data/reports/weight_quant/{humming_eval.json,humming_eval.md,humming_e2e_eval.json,humming_layer_metrics.json}`；`vendor/strata` 后补条件 V-1..V-5 已登记（本轮不实现）。

## 第四章：预期效果与验证

- 验证方式：`build/weight_quant/README_pipeline.md` 命令；`env_check.json` 记录版本与可用性；`gsq_small.json`（反量化指标）；`humming_eval.json`（逐组合结论/指标/日志/Unblock）；35B 脚本静态校验；复算入口：`build/weight_quant/eval_quant_model.py`、`eval_humming_model.py`、`eval_humming_layers.py`。
- 预期（如实）：GSQ 4-bit + 反量化路径有损但可用（vs BF16 PPL +15.9% wikitext，为 verify/smoke 规模且仅 MLP 量化）；Humming W4A16 与反量化路径几乎一致（cosine 0.999876），W4A8 轻度下降（PPL +1.29% vs 反量化），W4A4 naive 激活量化不可用（质量 fail，已列 Unblock）；35B 未测（硬件限制）。
- 回退：删除 `/root/quant/`、`build/weight_quant/` 新增产物与 `data/reports/weight_quant/` 报告即可，不影响 `/opt/vv`、seal4、public；若补装依赖只在隔离 venv 内。

## 第五章：最终结果与经验

- **最终结果**：T6–T8 全部有实体产物与读数；GSQ 4-bit 小模型 checkpoint 存在可加载；反量化路径 0 NaN/Inf 并给出 MSE/cosine/PPL；Humming 转换 + `--verify-one` OK；W4A16 pass；W4A8 内核 pass（质量轻度下降）；W4A4 质量 fail 如实登记 + Unblock Condition；RCO 未运行/产物名不一致/无自动集成登记偏差；35B 脚本就绪未执行；`vendor/strata` 后补条件 V-1..V-5 已登记。
- **经验**：GSQ 仓库 verify 配置直接改 `gsq_bits=4` 可快速端到端；Humming JIT 依赖 `nvidia/cu13/lib` 的 `LD_LIBRARY_PATH`；`convert_to_humming` 的 `dynamic` 规则 `-:<regex>` 与 humming 0.1.19 `layer.py` 语义不符需绕开；sm86 上 INT4 激活 naive per-token 量化质量崩溃，需要 group-wise/Hadamard 或大卡 FP4 才可能可用；小模型验证不能替代 35B 结论。

## 三段交接

### (1) 工程过程

2026-12-20：T6（`a7d55ce5`：clone GSQ/RCO、`/opt/vv` 快照、隔离 venv、Qwen3-0.6B、数据集、`README_pipeline.md`）→ T7（`f82cdde0`：GSQ 4-bit 28/28 层 → CT checkpoint 1.13 GB；反量化评测；35B 脚本；`gsq_small.md/.json`）→ T8（`2a7bc037`：Humming 转换/verify-one/JIT；W4A16 pass；W4A8 内核 pass；W4A4 质量 fail + Unblock；`humming_eval.json/.md`；vendor 后补条件）→ 本文件锚点；待 T10 总交付 GN-004 终审。

### (2) 交接状态

- T6：**已闭合**（环境/模型/数据/pipeline 文档齐全；`/opt/vv` 未改）。
- T7：**已闭合**（checkpoint 存在；反量化路径读数落盘；35B 脚本就绪未执行；RCO 未运行偏差登记）。
- T8：**已闭合**（verify-one OK；W4A16 pass；W4A8 内核 pass 质量 +1.29% PPL vs 反量化；W4A4 质量 fail 带证据与 Unblock；版本/日志/命令落盘）。
- 未闭合：T10 总交付 + GN-004 终审；35B 大卡执行（环境限制）；W4A4 改良方案（如人类立项）。

### (3) 最终结果

- 产出物：`build/weight_quant/{README_pipeline.md,env_manifest.json,configs/qwen3_06b_gsq4.yaml,run_gsq_small.sh,run_gsq_small.py,eval_quant_model.py,eval_prompts_v1.json,convert_humming_checkpoint.sh,eval_humming_model.py,eval_humming_layers.py,qwen36_35b/,vendor_src/}`；`data/reports/weight_quant/{env_check.json,small_model_manifest.json,dataset_manifest.json,gsq_small.md,gsq_small.json,gsq_small_dequant_eval.json,gsq_small_checkpoint_manifest.json,humming_eval.md,humming_eval.json,humming_e2e_eval.json,humming_layer_metrics.json,*.log}`；checkpoint `/root/quant/checkpoints/qwen3_06b_gsq4{,_humming,_humming_sym}`。
- 验证结论：GSQ 4-bit（仅 MLP 84 Linear）反量化 vs BF16 logits cosine 0.9376/PPL wikitext +15.92%，0 NaN/Inf；Humming verify-one rel_max 1.111e-3 OK；W4A16 pass（vs 反量化 cosine 0.999876）；W4A8 内核 pass（PPL +1.29% vs 反量化）；W4A4 质量 fail（cosine 0.439）；35B 未执行 `not_run_local_hw_limit`；RCO 未运行偏差已登记。
- 未闭合项：T10 总交付与 GN-004 终审；35B 大卡执行；W4A4 改良立项（如需）。
