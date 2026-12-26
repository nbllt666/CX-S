# T7 GSQ 4-bit 自动量化（小模型）+ 反量化路径验证 + 35B 脚本就绪报告

> 生成日期：2026-12-20（UTC）  
> 范围：工作流 C / T7（依赖 T6 环境与 Qwen3-0.6B 小模型/数据）。本报告只陈述本机实测；**35B 未在本地执行**（`not_run_local_hw_limit`），RCO 未运行且与 GSQ 无自动集成（如实登记）。
> 证据索引：`data/reports/weight_quant/gsq_small.json`（结构化汇总）、`gsq_small_checkpoint_manifest.json`、`gsq_small_dequant_eval.json`、日志与脚本见 §8。

## 1. 结论摘要

| 项目 | 结果 | 状态 |
|---|---|---|
| GSQ 4-bit 自动量化（Qwen3-0.6B） | 28/28 层完成；`GumbelQuantizerInt(bits=4)` + GPTQ 初始化；group_size=128；训练 537.5 s（~8.96 min）；exit_code=0 | **completed**（smoke/verify 规模，见 §7 偏差） |
| compressed-tensors checkpoint | `/root/quant/checkpoints/qwen3_06b_gsq4`；29 shards；84 个 `weight_packed`（仅 MLP 3×28 Linear）；36 文件 / 1,074.799 MiB；可被 compressed-tensors 解包加载 | **completed** |
| 反量化路径评测（bf16 dense） | 8 prompts / 130 positions / vocab 151,936：logits MSE **1.4106**、cosine mean **0.9376**、top-1 一致率 **0.7769**；wikitext PPL 34.24→39.69（+15.92%）；c4 val PPL 29.66→33.42（+12.68%）；logits 有限性 0 NaN/Inf | **completed**（有损路径，不宣称无损） |
| 35B 脚本就绪（Qwen3.6-35B-A3B） | `build/weight_quant/qwen36_35b/` 配置/脚本/资源/校验清单已落盘；本地未执行、未下载权重 | **not_run_local_hw_limit** |
| RCO 位宽分配 | 未运行；GSQ 无自动集成；RCO 实际产物为 `projected_gumbel_*.txt/.json`（非 `rco-allocation.txt`）；统一 4-bit GSQ 不依赖 RCO | **如实登记（未使用/未集成）** |

## 2. 环境与输入（以 T6 落盘为准）

- 运行环境：WSL Ubuntu-24.04（`/root/quant`），隔离 venv `/root/quant/venv`（Python 3.12.3、torch 2.11.0+cu130、transformers 5.8.1、compressed-tensors 0.15.0.1、datasets 4.8.5、humming-kernels 0.1.19；flash-attn 未装，GSQ 训练/评测未导入）。`/opt/vv` 未修改（T6 快照记录见 `env_manifest.json`）。
- GSQ：`/root/quant/GSQ`，remote `https://github.com/IST-DASLab/GSQ.git`，commit **`03fc16484c369e3127225615d5e03e8d3a6043e3`**（训练前后 `git status --porcelain` 为空，仓库未被修改）。
- RCO：`/root/quant/RCO`，commit **`9a1e09c07d468109cbe60a1b87d5036034a79d10`**（本任务未运行 RCO）。
- 模型：`Qwen/Qwen3-0.6B` rev `c1899de289a04d12100db370d81485cdf75e47ca`，本地 `/root/quant/models/Qwen3-0.6B`，`model.safetensors` sha256 `f47f7117…96874b`（=HF LFS oid）。
- 校准/评测数据（T6 确定性切片，`/root/quant/data/processed/`）：
  - `c4_calib_32x512.json`（32×512 tokens，sha256 `71609104…b70984`）→ train；
  - `c4_gptq_16x512.json`（16×512 tokens，sha256 `1512007c…db5c8d`）→ GPTQ 校准；
  - `c4_val_8x512.json`（8×512 tokens，sha256 `cbe68469…dd2253`）→ validation / c4 PPL；
  - `wikitext2_test_ids_8192.json`（8192 tokens，sha256 `6c8690b8…2e7583`）→ wikitext PPL。
- GPU：**仅使用 GPU0**（`CUDA_VISIBLE_DEVICES=0`）；训练/评测运行前 GPU0 约 1.2 GB 已用、约 19 GB 空闲；GPU1 被并行任务（T5）占用，未触碰。训练与评测进程均正常退出，GPU0 结束后约 1.24 GB（其他常驻进程基线），无残留本任务进程。

## 3. GSQ 4-bit 配置与命令

### 3.1 配置（`build/weight_quant/configs/qwen3_06b_gsq4.yaml`，sha256 `6d9e1f52…f924105`）

派生自 GSQ 仓库自带 `configs/local/verify_qwen3_06b_humming.yaml`（2-bit verify），关键改动与最终值：

| 配置段 | 键/值 |
|---|---|
| model | `name=/root/quant/models/Qwen3-0.6B`，`device=cuda`，`dtype=bfloat16`，`dummy=false` |
| data | `dataset_name=c4_slices`（由 `run_gsq_small.py` 注入，读取 T6 上述切片）；`batch_size=8`，`num_samples=32`，`val_samples=8`，`max_length=512`，`num_workers=0` |
| quantization | **`gsq_bits=4`**，`init_method=gptq`，`gsq_enabled=true`，`start_layer=0`，**`self_attn=false`**（仓库默认），`std=0.01`，`temperature=[2,0.5]`，`scale=[10,50]`，**`groupsize=128`**，`strength=6`，`logits_dtype=bfloat16` |
| training | `num_epochs=1`，`device_microbatch_size=4`，`lr1=0.0002`，`lr2=0.0001`，`weight_decay=1.0`，`checkpoint_dir=/root/quant/gsq_ckpt/qwen3-06b-gsq4`，`log_dir=/root/quant/gsq_logs/qwen3-06b-gsq4`，`act_cache_dir=/root/quant/gsq_ckpt/act_cache_gsq4`，`eval_baseline=false`，`ppl_eval_every_n_layers=0` |
| gptq | `nsamples=16`，**`wbits=4`**，`sym=true`，`trits=false`，`percdamp=0.1`，`blocksize=128`，**`groupsize=128`**，`static_groups=false`，`prunen=0`，`prunem=0` |
| wandb | `false`（不联网/不写密钥） |

4-bit 实现依据：`src/trainer.py:50-51` 在 `gsq_bits∈{3,4}` 时选择 `GumbelQuantizerInt(bits=4)`（`min_grid=-8, max_grid=7`，5 个候选偏移 `{-2,-1,0,1,2}`，学习 per-group scale；`src/quantization/gumbel_quantizer_int.py`）；`save_model.py` 固定写入 `num_bits: 4` 的 compressed-tensors `pack-quantized` 配置。

### 3.2 执行命令（可复现；亦可一键 `build/weight_quant/run_gsq_small.sh`）

```bash
# 1) 训练（GPU0；c4_slices 注入器不修改 GSQ 源码）
cd /root/quant/GSQ
CUDA_VISIBLE_DEVICES=0 HF_HUB_OFFLINE=1 /root/quant/venv/bin/python \
  /mnt/c/CX-S/build/weight_quant/run_gsq_small.py \
  --config /mnt/c/CX-S/build/weight_quant/configs/qwen3_06b_gsq4.yaml \
  > /mnt/c/CX-S/data/reports/weight_quant/gsq_small_train.log 2>&1

# 2) 组装 compressed-tensors checkpoint（纯 CPU）
cd /root/quant/GSQ
CUDA_VISIBLE_DEVICES='' HF_HUB_OFFLINE=1 /root/quant/venv/bin/python save_model.py \
  --config /mnt/c/CX-S/build/weight_quant/configs/qwen3_06b_gsq4.yaml \
  --out-dir /root/quant/checkpoints/qwen3_06b_gsq4 \
  > /mnt/c/CX-S/data/reports/weight_quant/gsq_small_save.log 2>&1

# 3) 反量化路径评测（GPU0）
CUDA_VISIBLE_DEVICES=0 HF_HUB_OFFLINE=1 /root/quant/venv/bin/python \
  /mnt/c/CX-S/build/weight_quant/eval_quant_model.py \
  --ct-dir /root/quant/checkpoints/qwen3_06b_gsq4 \
  --base-model /root/quant/models/Qwen3-0.6B \
  --prompts /mnt/c/CX-S/build/weight_quant/eval_prompts_v1.json \
  --out /mnt/c/CX-S/data/reports/weight_quant/gsq_small_dequant_eval.json \
  > /mnt/c/CX-S/data/reports/weight_quant/gsq_small_eval.log 2>&1
```

- 训练日志：`data/reports/weight_quant/gsq_small_train.log`（stdout/stderr，sha256 `594d6bd5…0db9426`）与 `gsq_small_train_logger.log`（GSQ `QuantizationLogger`，21,486 B）；保存日志 `gsq_small_save.log`；评测日志 `gsq_small_eval.log`。
- `run_gsq_small.py` 的作用：向 `src.data.dataset` 注入 `c4_slices` 数据集函数（读取 T6 切片）后以 `__main__` 运行 `main.py`；**未修改 GSQ 仓库**（`git status --porcelain` 为空）。
- 说明：本次实际按上述三条命令逐条执行并落盘日志；一键脚本 `run_gsq_small.sh` 封装同一组命令，已通过 `bash -n` 语法校验。

### 3.3 训练过程关键读数

- 运行 ID：`20261220-092252_a67a2f`；run 目录：`/root/quant/gsq_ckpt/qwen3-06b-gsq4/20261220-092252_a67a2f`（113 个文件，467 MB）；`progress.json`：`last_completed_layer=27`、`timestamp=2026-12-20T09:31:52`。
- 总耗时 **537.52 s**（约 8.96 min），平均 **18.9 s/层**（GPTQ ~18 s + Gumbel ~0.4 s，每层 4 个 GSQ steps，batch 8/micro 4）；`exit_code=0`。
- 每层 MLP 的 GPTQ 初始化 + 4 个 Gumbel steps（样例：layer0 train loss 1.07e-3、val hard loss 3.84e-4；layer27 train loss 1.49e+2、val hard loss 8.12 —— 逐层数值完整记录在训练日志，未作筛选）。
- GSQ 量化范围：仅 `model.layers.*.mlp.{gate_proj,up_proj,down_proj}`（28×3=84 个 Linear）；attention、embedding、norm、lm_head 保持 BF16（`self_attn=false` 且 `save_model.py` ignore 列表排除）。

## 4. compressed-tensors checkpoint 产物

- 路径：**`/root/quant/checkpoints/qwen3_06b_gsq4`**（`du -sh` 约 1.1 GB）。
- Manifest（36 文件逐项 size/sha256）：`data/reports/weight_quant/gsq_small_checkpoint_manifest.json`。
- 关键数字与 sha256：
  - 文件数 **36**（29 个 `model-xxxxx-of-00029.safetensors` + `model.safetensors.index.json` + `config.json` + 4 个 tokenizer/generation 文件）；总字节 **1,127,008,437 B（1,074.799 MiB）**；`index.metadata.total_size=1,111,033,152`。
  - index：479 个 tensor，其中 **84 个 `weight_packed`**（84 个量化 Linear）；`model.safetensors.index.json` sha256 **`c59ae6c880046265b64566cdafd9c716413862fa14844742393ef5f5be536999`**。
  - `config.json` sha256 **`ee089eccf8d3cd278fe57b9297b9e48aba403c87fc2a6c95113d22b1f7622e67`**；`quantization_config`：
    - `quant_method="compressed-tensors"`、`format="pack-quantized"`、`quantization_status="compressed"`；
    - `weights`: `num_bits=4`、`strategy="group"`、`group_size=128`、`symmetric=true`、`type="int"`；
    - `ignore`: `lm_head`、`re:.*embed_tokens.*`、`re:.*self_attn.*`、`re:.*input_layernorm.*`、`re:.*post_attention_layernorm.*`、`re:.*\.norm$`。
  - 首个 shard `model-00001-of-00029.safetensors`（622,332,192 B）sha256 `19bfd363…f629775`；其余 28 个 shard 及 tokenizer 文件的 sha256 全部在 manifest 中。
- `save_model.py` 读数：base tensors 311；quantized entries 476；overriding 224 base tensors；dropping 84 base float weights；29 shards；`Done. Total model size: ~1.03 GB`。

## 5. 反量化计算路径验证（对 BF16 基线）

### 5.1 方法

- 用 `compressed_tensors.PackedQuantizationCompressor.decompress`（按 `config.json` 的 `quantization_config` 构造 `QuantizationScheme`）把 84 个 `weight_packed/weight_scale/weight_shape` 解包并反量化到 **bfloat16**，装回 `nn.Linear.weight`，走常规 dense bf16 matmul；非量化张量（embedding/attention/norm/lm_head）同样从 CT checkpoint 直接加载（skipped keys = 0，无 meta 残留）。对照基线为原始 BF16 模型 `/root/quant/models/Qwen3-0.6B`。
- 脚本：`build/weight_quant/eval_quant_model.py`；固定 prompt 集：`build/weight_quant/eval_prompts_v1.json`（8 条中英混合，共 **130 token positions**）；vocab **151,936**。PPL：wikitext-2 test 前 8192 tokens（stride 512，16 窗，8191 个 target tokens）+ T6 `c4_val_8x512.json`（8 chunks，4088 tokens）。
- 口径：logits 转 float32 比较；MSE 为全部 130×151,936=19,751,680 个元素均值；cosine 为逐 token 位置余弦（130 个位置）。

### 5.2 指标读数

| 指标 | 值 |
|---|---|
| logits MSE | **1.410553** |
| logits RMSE | 1.187667 |
| logits mean abs / max abs | 0.908100 / 12.707031 |
| 逐位置 cosine（mean / median / min / max） | **0.937612** / 0.966586 / 0.514467 / 0.988755 |
| top-1 token 一致率 | **0.776923**（101/130） |
| 有限性（baseline / dequant） | NaN/Inf = **0 / 0**（各 19,751,680 元素；`finite_all=true`） |
| wikitext-2 PPL（8192 tok, stride 512） | BF16 **34.2395**（mean NLL 3.5334）→ dequant **39.6902**（3.6811）；Δ +5.4507（**+15.92%**） |
| c4 validation PPL（8×512，4088 tok） | BF16 **29.6566**（3.3897）→ dequant **33.4185**（3.5091）；Δ +3.7618（**+12.68%**） |

逐 prompt 读数（tokens、MSE、cosine mean、max abs、top1 一致率）：p01 19/1.492/0.934/11.781/0.895；p02 19/1.041/0.945/9.404/0.737；p03 26/1.621/0.945/12.707/0.769；p04 18/1.181/0.938/10.840/0.889；p05 11/1.145/0.940/10.695/0.636；p06 8/1.562/0.929/9.183/0.625；p07 13/0.916/0.948/9.569/0.615；p08 16/2.176/0.914/11.996/0.875（完整精度见 `gsq_small_dequant_eval.json`）。

### 5.3 显存/耗时（仅诊断）

| 阶段 | load_time | eval_time | max_memory_allocated | max_memory_reserved |
|---|---|---|---|---|
| BF16 基线 | 4.931 s | 4.272 s | 1,896.17 MiB | 2,010.0 MiB |
| CT dequant → bf16 | 1.544 s | 3.392 s | 2,221.47 MiB | 2,452.0 MiB |

- 评测脚本总耗时 22.576 s（GPU0，RTX 3080 20GB；单次测量，不作效果结论）。
- 说明：反量化路径把 4-bit 权重解压回 bf16 做普通 matmul，属**有损量化路径**；PPL 上升 +12.7%~+15.9% 与 smoke 规模（num_epochs=1、32 样本）及仅 MLP 量化一致，不宣称无损或生产级质量。

## 6. RCO 状态与偏差（如实登记）

- **本次未运行 RCO**。理由：GSQ 4-bit 默认是统一位宽（`gsq_bits=4`），GSQ 流程不依赖 RCO 位宽分配；且 RCO 与 GSQ **无自动集成**。
- 与 spec 措辞的偏差（T6 已发现，T7 沿用）：RCO commit `9a1e09c0` **不存在** `rco-allocation.txt`；`rco_search_quant.py` 实际产物为 `<layer-dir>/projected_gumbel_<objective>_bw<bw_tag>_target<avg>_<calibration>_<samples>s_grp<hash>.txt/.json`（每行 `<layer>: <bitwidth>`）。
- RCO 的多位宽 GPTQ 码本与 GSQ `GumbelQuantizerInt` 的 uint4 分组标量格式不是同一码本，当前仓库没有把 RCO 分配直接喂给 GSQ 的适配器；**不声称端到端跑通 RCO+GSQ**。
- 35B 目录另附 `rco_commands.sh` 命令骨架（本地未执行，目标机需 4×H200 级并另行确认适配方案）。

## 7. 35B 脚本就绪（Qwen3.6-35B-A3B）

目录：**`build/weight_quant/qwen36_35b/`**

| 文件 | 说明 |
|---|---|
| `qwen36_35b_gsq4.yaml` | Qwen3.6-35B-A3B GSQ 4-bit 配置（派生自 GSQ `configs/qwen35/qwen35_35B_A3B.yaml`：`gsq_bits=4`、`gptq.wbits=4`、`groupsize=128`、`gsq_enabled=true`、`dataset=open_thoughts`、`num_samples=4096`、`max_length=4096`、`num_epochs=10`、`gptq.nsamples=512`、`wandb=false`；`model.name=${GSQ_MODEL_NAME}` 默认 `Qwen/Qwen3.6-35B-A3B`）；已用 GSQ `load_config` 静态校验可加载 |
| `run_gsq_qwen36_35b.sh` | 目标机运行脚本（默认 `NPROC=4`，检查 repo/config/venv/GPU，调用 `scripts/run.sh`；bash 语法检查通过） |
| `rco_commands.sh` | RCO 位宽分配命令骨架（默认不启用，注明无自动集成） |
| `resource_requirements.md` | 资源需求与未执行说明 |
| `validation_checklist.md` | 目标机执行校验清单（环境/训练/组装/反量化评测/RCO/证据） |
| `README.md` | 文件索引与 `not_run_local_hw_limit` 声明 |

资源需求：GSQ README/配置注释标注 **4×H200 级**（1 node 4 GPU ~12 h、2 nodes 8 GPU ~6 h、4 nodes 16 GPU ~3 h，40 层）；本机 2×RTX 3080 20GB 不满足（35B BF16 权重约 70 GB）。目标机另需为 `${GSQ_RUNTIME}` 预留大磁盘（激活缓存估算 train ~68.7 GB、gpt/val ~10.7 GB，建议 ≥300 GB，详见 `resource_requirements.md`）。**本地未下载 35B 权重、未执行 35B GSQ/RCO/评测**。

## 8. 证据文件索引

| 类别 | 路径 |
|---|---|
| 本报告 | `data/reports/weight_quant/gsq_small.md` |
| 结构化汇总 JSON | `data/reports/weight_quant/gsq_small.json` |
| Checkpoint manifest（36 文件 sha256） | `data/reports/weight_quant/gsq_small_checkpoint_manifest.json` |
| 反量化评测 JSON | `data/reports/weight_quant/gsq_small_dequant_eval.json` |
| GSQ 4-bit 配置 | `build/weight_quant/configs/qwen3_06b_gsq4.yaml`（sha256 `6d9e1f52…f924105`） |
| 启动器/数据集注入 | `build/weight_quant/run_gsq_small.py` |
| 一键复现脚本 | `build/weight_quant/run_gsq_small.sh` |
| 反量化评测脚本/固定 prompts | `build/weight_quant/eval_quant_model.py`、`build/weight_quant/eval_prompts_v1.json` |
| checkpoint manifest 生成器 / 汇总器 | `build/weight_quant/summarize_gsq_checkpoint.py`、`build/weight_quant/finalize_t7.py` |
| 训练日志 / logger 日志 / 保存日志 / 评测日志 | `data/reports/weight_quant/gsq_small_train.log`、`gsq_small_train_logger.log`、`gsq_small_save.log`、`gsq_small_eval.log` |
| 35B 脚本包 | `build/weight_quant/qwen36_35b/` |
| 上游环境/数据依据 | `build/weight_quant/README_pipeline.md`、`build/weight_quant/env_manifest.json`、`data/reports/weight_quant/{env_check.json,small_model_manifest.json,dataset_manifest.json}` |
| checkpoint / run 目录（WSL） | `/root/quant/checkpoints/qwen3_06b_gsq4`、`/root/quant/gsq_ckpt/qwen3-06b-gsq4/20261220-092252_a67a2f` |

## 9. 限制与未测（未伪造 pass）

1. **smoke/verify 规模**：`num_epochs=1`、32 train / 8 val / 16 GPTQ、`max_length=512`、`batch_size=8`（来自 GSQ 仓库 Qwen3-0.6B verify 配置），非 4096 样本 / 4096 长度 / 10 epochs / 512 GPTQ 生产规模；量化质量指标只验证路径与数值，不代表 GSQ 论文效果。训练时长 537.5 s 并非因耗时被迫截断，而是选择仓库 verify 配置；如需生产质量应在更大校准集上重跑。
2. **仅 MLP 被量化**：GSQ 默认 `self_attn=false` 且 `save_model.py` 的 ignore 列表固定排除 `self_attn`、embedding、norm、lm_head；若需 attention 也量化需改仓库/配置（未在本轮做，且 `save_model` ignore 列表需同步修正）。
3. **校准数据适配**：使用 T6 已 tokenize 的 c4 确定性切片，通过 `run_gsq_small.py` 注入 `c4_slices` 数据集；未走 GSQ 原生 `load_dataset('allenai/c4')` 重新下载/tokenize（避免二次下载与切分差异）。该注入不修改 GSQ 源码。
4. **RCO 未运行/未集成**：见 §6；不得将本轮表述为“GSQ-RCO 联合自动量化已端到端跑通”。
5. **反量化评测边界**：PPL 切片较小（wikitext 8192 tokens、c4 val 8×512）；未做长上下文/下游任务评测；显存/耗时仅单次诊断。
6. **未做项**：Humming 内核转换/推理（T8）；35B 任何执行；35B 权重下载；模型微调/评估基准复现。
7. **合规**：`/opt/vv` 未修改；`public/`、`vendor/strata`、`cx_*`、`tests/`、`data/generated/`、本 spec 三件套未改动；无密钥输出；新文件均在 `build/weight_quant/`、`data/reports/weight_quant/`、`/root/quant/`。subagent 上下文无法拉起 GN-004，需主线程审查。

## 三段交接（rules-5）

### (1) 工程过程

读取 T6 产物（`env_manifest.json`、`env_check.json`、`small_model_manifest.json`、`dataset_manifest.json`、`README_pipeline.md`）与 GSQ 源码（`main.py`、`src/config.py`、`src/trainer.py`、`src/models/base.py`、`qwen3.py`、`src/quantization/gumbel_quantizer_int.py`、`save_model.py`、`tests/eval_humming_model.py`） → 确认 GPU0 空闲（~1.2 GB 已用）且 GPU1 被 T5 占用（不触碰）→ 编写 `configs/qwen3_06b_gsq4.yaml`、`run_gsq_small.py`（注入 T6 c4 切片，不改 GSQ 源码）→ CPU 预检配置与数据加载 → GPU0 执行 GSQ 4-bit 训练（28/28 层，537.5 s，exit 0，日志 `gsq_small_train.log` / `gsq_small_train_logger.log`）→ `save_model.py` 组装 checkpoint 到 `/root/quant/checkpoints/qwen3_06b_gsq4`（29 shards、84 `weight_packed`、36 文件/1074.799 MiB，exit 0）→ `summarize_gsq_checkpoint.py` 写 `gsq_small_checkpoint_manifest.json` → 编写并运行 `eval_quant_model.py`（CT decompress → bf16 dense vs BF16 基线；8 prompts/130 positions、wikitext/c4 PPL；exit 0，`gsq_small_dequant_eval.json`）→ 生成 `qwen36_35b/` 配置/脚本/资源/校验清单并静态校验（`bash -n`、GSQ `load_config` 通过）→ `finalize_t7.py` 写 `gsq_small.json` → 本报告。

### (2) 交接状态

- T7 各项：GSQ 4-bit 小模型量化 = **已闭合**（checkpoint/manifest/日志/评测读数齐备）；反量化路径验证 = **已闭合**（指标落盘、有限性通过、如实标有损）；35B 脚本就绪 = **已闭合（not_run_local_hw_limit，未执行）**；RCO = **未闭合（明确登记未运行、无自动集成、偏差已记录）**（不作为 T7 阻塞，按 spec 允许的“统一 4-bit + 如实记录”处置）。
- 未闭合/待人类或主线程事项：GN-004 独立审查（本 subagent 无法拉起）；T8 Humming 内核路径待执行；35B 大卡执行待资源；RCO-GSQ 适配如需则另行立项。
- 上下文：无未落盘的临时状态；所有数字来自 `data/reports/weight_quant/` 落盘 JSON/日志。

### (3) 最终结果

- 小模型 checkpoint：`/root/quant/checkpoints/qwen3_06b_gsq4`（36 文件 1,074.799 MiB；config sha256 `ee089ecc…622e67`，index sha256 `c59ae6c8…36999`）；manifest `data/reports/weight_quant/gsq_small_checkpoint_manifest.json`。
- 反量化路径指标：logits MSE 1.410553、cosine mean 0.937612、top-1 0.776923、NaN/Inf 0；PPL wikitext 34.2395→39.6902（+15.92%）、c4 val 29.6566→33.4185（+12.68%）；诊断显存 ~1.90/2.22 GiB、耗时见 §5.3。
- 35B 脚本包：`build/weight_quant/qwen36_35b/`（6 文件，4×H200 级资源需求，本地未执行）。
- 报告/JSON：`data/reports/weight_quant/gsq_small.md`、`data/reports/weight_quant/gsq_small.json`；脚本/配置/日志齐备；无伪造 pass；勿在本轮宣称 RCO+GSQ 端到端或反量化无损。
