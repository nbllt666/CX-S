# ISTA GSQ-RCO 权重自动量化 + Humming 内核流水线（T6 环境/模型/数据准备）

> 范围：本文件是 T6 的交付文档，只记录**环境、仓库、模型、数据集、命令与限制**；T6 **不执行** GSQ 量化、反量化推理或 Humming 内核推理（分别由 T7 / T8 执行）。
> 任务授权：2026-12-20 人类授权联网 clone/安装 `IST-DASLab/GSQ`、`IST-DASLab/RCO` 与 Humming 相关依赖（WSL 隔离环境，记录 commit/版本）；`/opt/vv` 已装包**只读**、未修改（改前已记录快照）。

## 1. 产物与证据索引

| 类别 | 路径 |
|---|---|
| 环境/依赖 manifest | `build/weight_quant/env_manifest.json` |
| 环境检查报告（clone/venv/torch/flash-attn/模型/数据/opt_vv 快照/失败与回退） | `data/reports/weight_quant/env_check.json` |
| 小模型 manifest（Qwen3-0.6B） | `data/reports/weight_quant/small_model_manifest.json` |
| 数据集 manifest（来源/样本数/sha256） | `data/reports/weight_quant/dataset_manifest.json` |
| clone 记录 | `data/reports/weight_quant/clone_gsq.log`、`clone_rco.log` |
| `/opt/vv` 快照 | `data/reports/weight_quant/opt_vv_snapshot.log`、`opt_vv_pip_freeze.log`、`opt_vv_versions.json` |
| 安装/下载日志 | `env_setup.log`、`env_humming_upgrade.log`、`env_venv_freeze.txt`、`model_download.log`、`dataset_download.log`、`dataset_prep.log`、`cli_smoke.log` |
| Humming 0.1.19 只读检查 | `data/reports/weight_quant/humming_optvv_inspect.log` |
| 可复现脚本 | `build/weight_quant/*.sh`、`build/weight_quant/prep_small_slices.py`、`finalize_t6.py` |
| 仓库源码副本（便于 Windows 侧阅读） | `build/weight_quant/vendor_src/{GSQ,RCO}`（WSL 主工作副本在 `/root/quant/{GSQ,RCO}`） |

## 2. 仓库与版本

| 仓库 | Remote | Commit | Commit 日期 | WSL 路径 |
|---|---|---|---|---|
| GSQ | `https://github.com/IST-DASLab/GSQ.git` | `03fc16484c369e3127225615d5e03e8d3a6043e3` (main) | 2026-07-05T17:18:11+02:00 | `/root/quant/GSQ` |
| RCO | `https://github.com/IST-DASLab/RCO.git` | `9a1e09c07d468109cbe60a1b87d5036034a79d10` (main) | 2026-06-13T12:15:46+02:00 | `/root/quant/RCO` |

- Clone 时间（UTC）：GSQ `2026-12-20T00:02:21Z`；RCO `2026-12-20T00:02:37Z`。
- 两仓库均直接 `git clone` 自 github.com（WSL 直连 github 可用）。

## 3. 隔离环境安装与回退

### 3.1 `/opt/vv` 只读快照（T6 未修改）

| 包 | 版本 | dist-info 位置 | METADATA sha256（前 12） |
|---|---|---|---|
| vllm | 0.34.0 | `/opt/vv/lib/python3.12/site-packages/vllm-0.34.0.dist-info` | `e49898cce18b` |
| humming-kernels | 0.1.19 | `/opt/vv/lib/python3.12/site-packages/humming_kernels-0.1.19.dist-info` | `fc970538b065` |
| vllm-gguf-plugin | 0.0.5 | `/opt/vv/lib/python3.12/site-packages/vllm_gguf_plugin-0.0.5.dist-info` | `70ed443ff279` |
| cxs-residual-hook | 0.0.1 | `/opt/vv/lib/python3.12/site-packages/cxs_residual_hook-0.0.1.dist-info` | `9d5ca4105a04` |
| `cxs_repo_plugins.pth` | sha256 `f3cfe4250078001b1d2a6e6278b4c5672c4745ff2e527d0fb8204afdb825b298` | `/opt/vv/lib/python3.12/site-packages/cxs_repo_plugins.pth` | 内容指向 `/mnt/c/CX-S/build/motivation_v2/emotion171` |

完整 `pip freeze` 见 `data/reports/weight_quant/opt_vv_pip_freeze.log`（202 行）。T6 结束时重新计算上述 METADATA 哈希与快照一致，`/opt/vv` 未被修改。

### 3.2 隔离 venv（GSQ 官方 uv 流程）

- 路径：`/root/quant/venv`（`UV_PROJECT_ENVIRONMENT=/root/quant/venv`，不落在 `/opt/vv`）。
- 工具：`uv 0.14.0`（`/root/.local/bin/uv`）、Python `3.12.3`、CUDA toolkit 13.3 已在本机（`/usr/local/cuda-13`）。
- 安装方式：`VENV_PATH=/root/quant/venv SKIP_FLASH_ATTN=1 TORCH_CUDA=cu130 bash scripts/setup_env.sh`（脚本：`build/weight_quant/setup_gsq_env.sh`，日志 `env_setup.log`，`rc=0`）。
- **偏差 1（flash-attn）**：`SKIP_FLASH_ATTN=1`。`setup_env.sh` 自身把 flash-attn 标为可选（安装失败仅 WARNING）；对 `GSQ/src`、`main.py`、`save_model.py`、`convert_to_humming.py` 的检索未发现 `flash_attn` 导入。若后续需要：`/root/.local/bin/uv pip install --python /root/quant/venv/bin/python flash-attn --no-cache-dir --no-build-isolation`。
- **偏差 2（humming-kernels 版本）**：`uv.lock` 锁定 `humming-kernels==0.1.0`；按 GSQ README 的 Humming 安装指引，在**隔离 venv 内**升级为 `humming-kernels[cu13]==0.1.19`（同时装入 `nvidia-cuda-nvcc/nvrtc/cccl/nvvm-cu13` 配套 wheel，匹配 torch cu130 ABI）。日志 `env_humming_upgrade.log`（`rc=0`，`import humming` 成功）。

安装后关键版本（`env_venv_freeze.txt`）：

| 包 | 版本 | 包 | 版本 |
|---|---|---|---|
| torch | 2.11.0+cu130 | torchvision | 0.26.0+cu130 |
| transformers | 5.8.1 | accelerate | 1.13.0 |
| datasets | 4.8.5 | safetensors | 0.7.0 |
| compressed-tensors | 0.15.0.1 | lion-pytorch | 0.2.4 |
| humming-kernels | 0.1.19 | vllm | 0.20.2 |
| lm-eval | 0.4.12 | lighteval | 0.13.0 |
| ray | 2.55.1 | wandb | 0.26.1 |
| numpy | 2.3.5 | tiktoken | 0.12.0 |
| triton | 3.6.0 | pyarrow | 24.0.0 |
| flashinfer-python | 0.6.8.post1 | flash-attn | 未安装（见偏差 1） |

- 可用性检查：`torch.cuda.is_available()=True`、`torch.version.cuda=13.0`、RTX 3080 `capability=(8,6)`、最小张量运算通过；`main.py`/`save_model.py`/`convert_to_humming.py`/`tests/eval_humming_model.py` 的 `--help` 均 `rc=0`；`verify_qwen3_06b_humming.yaml` 可被 `src.config.load_config` 正确加载。`pytest` 未包含在 GSQ 依赖中（T6 未安装）。
- 网络：WSL 直连 `huggingface.co`/`raw.githubusercontent.com` 超时；`hf-mirror.com` 可正常访问 API 与文件下载；github/pypi/pytorch 索引/astral 均正常。模型与数据下载均走 `https://hf-mirror.com`，未使用/输出任何 token。

### 3.3 回退说明

- 不影响 `/opt/vv`、`public/`、`vendor/strata`、`cx_*`、`tests/`、`data/generated/`。
- T6 失败回退：删除 `/root/quant/{GSQ,RCO,venv,models,data,hf_cache,uv_cache}` 与新增的 `build/weight_quant/`（`vendor_src` 可按需保留）、`data/reports/weight_quant/`；`/opt/vv` 无需回滚（未改）。
- Humming 回退顺序：① 隔离 venv 已装 0.1.19（当前）；② 若 0.1.19 在本机异常，可降到 lock 的 `humming-kernels==0.1.0`；③ 再不行，T8 可按 spec **只读**使用 `/opt/vv` 的 `humming-kernels 0.1.19`（用 `/opt/vv/bin/python` 或将其只读加入进程路径，禁止向 `/opt/vv` pip 写入）。

## 4. 小模型与数据集

### 4.1 小模型（确认 GSQ 支持，未更换模型）

- 模型：`Qwen/Qwen3-0.6B`，revision `c1899de289a04d12100db370d81485cdf75e47ca`，来源 `https://hf-mirror.com`（model tree 记录 `data/reports/weight_quant/qwen3_06b_tree.json`）。
- 本地路径：`/root/quant/models/Qwen3-0.6B`（WSL ext4），7 个有效文件，共 **1,519,182,365 字节**。
- 校验：`model.safetensors` 1,503,300,328 字节，sha256 `f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b` = HF LFS oid；`tokenizer.json` sha256 `aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4` = HF LFS oid。逐文件 sha256 见 `small_model_manifest.json`。
- 支持依据：GSQ README「Supported Models」列 `Qwen3 — Qwen3Wrapper — Dense`；`main.py:479-492` 按名称 `qwen3` 且非 MoE 时选 `Qwen3Wrapper`；仓库自带 `configs/local/verify_qwen3_06b_humming.yaml`（`model.name: "Qwen/Qwen3-0.6B"`，c4 32×512、group_size 128、2-bit smoke 配置）；`tests/eval_humming_model.py` 也以 Qwen3-0.6B 为示例。**无需换模型，无需人类裁决模型替换。**

### 4.2 数据集（来源/样本数/sha256 见 `dataset_manifest.json`）

| 数据 | 来源 | 原始文件校验 | 本地处理产物 |
|---|---|---|---|
| wikitext-2-raw-v1 test | `Salesforce/wikitext` (dataset sha `b08601e0…`) | `test-00000-of-00001.parquet` 732,610 B，sha256 `5f1bea06…46d91` **= HF LFS oid** | `wikitext2_test.txt`（1,296,370 B，sha256 `696cca6b…`）；`wikitext2_test_ids_8192.json`（8192 tokens） |
| c4 train shard 0 | `allenai/c4` (dataset sha `1588ec45…`) | `en/c4-train.00000-of-01024.json.gz` 319,308,785 B，sha256 `8ef8d75b…fbc9` **= HF LFS oid** | `c4_calib_32x512.json`（32×512 tokens）、`c4_gptq_16x512.json`（16×512）、`c4_selected_docs.jsonl`（48 篇原文） |
| c4 validation shard 0 | `allenai/c4` | `en/c4-validation.00000-of-00008.json.gz` 40,471,190 B，sha256 `1f25b6af…cc97f`（自算；tree API 未返回该文件 oid） | `c4_val_8x512.json`（8×512 tokens）、`c4_selected_docs.jsonl` 内含 8 篇原文 |

- 原始文件：`/root/quant/data/raw/`；处理后文件：`/root/quant/data/processed/`；脚本：`build/weight_quant/fetch_datasets.sh` + `prep_small_slices.py`（用 Qwen3-0.6B tokenizer，确定性切片）。
- 这些切片服务于 T7/T8 本地小规模校准/评测（GSQ `verify_qwen3_06b_humming.yaml` 原本用 c4 32×512，val 8×512，gptq nsamples 16；刚好与切片数量对齐）；不代表基准复现。

## 5. GSQ 4-bit + RCO 命令与差异

### 5.1 GSQ 关键发现（commit `03fc1648`）

- `quantization.gsq_bits` 支持 `2`（默认）/`3`/`4`/`"ternary"`；`3/4` 由 `src/trainer.py:50-51` 选用 `GumbelQuantizerInt(bits=gsq_bits)`（`src/quantization/gumbel_quantizer_int.py`：`min_grid=-8, max_grid=7`，5 个候选偏移 `{-2,-1,0,1,2}` 叠加在 GPTQ 初始化整数编码之上，学习 per-group scale）。
- 4-bit 相关配置：`quantization.gsq_bits: 4`、`gptq.wbits: 4`、`quantization.groupsize: 128`（与 `gptq.groupsize` 一致）、`quantization.init_method: gptq|rtn`、`quantization.gsq_enabled: true`、`temperature:[2,0.05]`、`scale:[100,500]`、`training.num_epochs`、`data.dataset_name: c4|fineweb_edu|open_thoughts`。
- `save_model.py` 的 `inject_quantization_config()` **固定写入 `num_bits: 4`（uint4 容器）**的 compressed-tensors `pack-quantized` 配置（`save_model.py:165-206`）——对 4-bit 正好；2-bit 也是 uint4 容器（README 说明，由 `convert_to_humming.py` 根据码值范围推断 effective bits）。
- `convert_to_humming.py`：`--in-dir`（assembled compressed-tensors）、`--out-dir`、`--verify-one <regex>`（取首个匹配 Linear 做 Humming 内核前向与 CT 反量化参考对比，`rel_max>5e-2` 报错）、`--verify-only`、`--target-dtype {bfloat16,float16}`、`--symmetric`（省略 `zero_point`，要求 codebook 覆盖全范围）。输出 `quant_method=humming` 与 per-layer `dynamic` 映射；支持 effective bits `{2..8}`。
- `tests/eval_humming_model.py`：两次加载 Qwen3-0.6B（CT 反量化参考 vs HummingLayer 内核），比较 logits（max/mean abs/rel）、greedy 32-token 生成、wikitext-2 PPL；参数 `--ct-dir --humming-dir --base-model --dtype --ppl-tokens --ppl-stride --skip-ppl --skip-gen`。注意：它比较的是 **CT 反量化 vs Humming**，不含 BF16 原始基线；T7/T8 需另加 BF16 基线与 logits MSE/余弦。
- 构建/运行入口：`bash scripts/setup_env.sh`、`bash scripts/run.sh`（`CONFIG_FILE=...`、`NPROC=...`）、`uv run python main.py --config ... [--max-layers N] [--resume]`、`python save_model.py --config ... --run-id ... --out-dir ...`。`scripts/serve_model.sh` 在 sm<80 或 sm==89 会警告；本机 sm86（Ampere）满足 GSQ README 的 serving `sm≥80` 要求（实际 T8 走 Humming 路径）。

### 5.2 小模型命令（T7 执行；T6 未运行）

```bash
# 1) 在隔离 venv 中准备 4-bit 配置（从仓库自带 Qwen3-0.6B 配置派生）
#    建议落点：build/weight_quant/configs/qwen3_06b_gsq4.yaml
#    model.name: "/root/quant/models/Qwen3-0.6B"（或 Qwen/Qwen3-0.6B + HF_ENDPOINT=https://hf-mirror.com）
#    quantization.gsq_bits: 4; gptq.wbits: 4; quantization.groupsize: 128
#    data.dataset_name: c4; batch_size: 8; num_samples: 32; val_samples: 8; max_length: 512
#    training.num_epochs: 1（smoke）; checkpoint_dir: /root/quant/gsq_ckpt/qwen3-06b-gsq4
# 2) 量化（GPU 运行前先 nvidia-smi；仅用空闲 GPU，CUDA_VISIBLE_DEVICES 指定）
cd /root/quant/GSQ
VENV_PATH=/root/quant/venv CONFIG_FILE=/mnt/c/CX-S/build/weight_quant/configs/qwen3_06b_gsq4.yaml \
  NPROC=1 bash scripts/run.sh
# 3) 组装 compressed-tensors checkpoint
/root/quant/venv/bin/python save_model.py \
  --config /mnt/c/CX-S/build/weight_quant/configs/qwen3_06b_gsq4.yaml \
  --out-dir /root/quant/gsq_out/qwen3-06b-gsq4-assembled
# 4) 反量化路径评测（T7 语义：CT dequant → bf16 与 BF16 基线的 logits MSE/余弦/PPL）
#    可用 GSQ 的 PackedQuantizationCompressor 反量化（见 tests/eval_humming_model.py:
#    install_ct_decompressed_linears）或 transformers/compressed-tensors 加载
```

- 运行环境：`source /root/quant/venv/bin/activate` 或直接 `/root/quant/venv/bin/python`；`GSQ_RUNTIME` 由 `scripts/_common.sh` 默认设为 `GSQ/runtime`（可覆盖为 WSL ext4 路径）。wandb 在配置中设 `false` 避免联网/密钥。
- c4 数据：GSQ `src/data/dataset.py` 硬编码 `load_dataset('allenai/c4', data_files=...)`；T7 若走 GSQ 原生加载，需设 `HF_ENDPOINT=https://hf-mirror.com` 和 `HF_DATASETS_CACHE=/root/quant/hf_cache/datasets`（原始 c4 shard 已在 `/root/quant/data/raw/`），或使用本地切片写自定义校准循环并记录偏差。

### 5.3 35B 差异（脚本就绪，本地不执行）

- 仓库已有 35B 配方：`configs/qwen35/qwen35_35B_A3B.yaml`，模型 `Qwen/Qwen3.5-35B-A3B`（MoE 256 experts / 8 active / 40 layers / 混合 GatedDeltaNet+full attention，`model_type=qwen3_5_moe`，需 `transformers>=5.3`，venv 5.8.1 满足）。GSQ README「Supported Models」列 `Qwen3.5/3.6` 的 dense 与 MoE wrapper；`main.py:465-478` 对名称含 `qwen3.5` 或 `qwen3.6` 的模型按 `num_experts` 选择 `Qwen35MoeWrapper` / `Qwen35MoeDistributedWrapper`。
- 资源需求（GSQ README + 配置注释）：**4×H200 级**（4 GPUs/node：64 experts/GPU，40 层约 12h；8 GPUs 约 6h；16 GPUs 约 3h）。本机 2×RTX 3080 20GB 不可行 → **本地不执行 35B GSQ 训练**，T7 只交付 `build/weight_quant/qwen36_35b/` 脚本/配置/资源说明并标 `not_run_local_hw_limit`（未测/待大卡）。
- 35B 运行命令形态与 5.2 相同，差异：`CONFIG_FILE=.../qwen36_35b.yaml`、`NPROC=4`（或分布式 `WORLD_SIZE/RANK/LOCAL_RANK/MASTER_ADDR/MASTER_PORT`）、`model.name` 指向 `Qwen/Qwen3.5-35B-A3B` 或 `Qwen/Qwen3.6-35B-A3B`/本地权重、`data.num_samples: 4096`、`max_length: 4096`、`training.num_epochs: 10`、`quantization.gsq_bits: 4`、`gptq.wbits: 4`、`groupsize: 128`。具体 35B 模型 id/本地权重与 `act_cache_dir` 由 T7 脚本按大卡环境参数化。
- 备注：本地已有 `/root/models/Qwen3.6-35B-A3B-W4A16`（上一轮 compressed-tensors W4A16 参照）与 `/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`（seal4 用），均非 GSQ 校准源；35B vLLM serving 的 TP 约束见 GSQ README（Qwen3.5-35B-A3B `moe_intermediate_size=768`/32 heads，group_size 128 下有效最大 TP=2）。

### 5.4 RCO 用法与产物（commit `9a1e09c0`）

- GSQ 仓库内**未发现** RCO 自动调用/集成；RCO 是独立的多位宽分配流水线：`run_quantize.py` 构建多位宽 GPTQ 层数据库 → `rco_search_quant.py`（或 `rco_search_prune.py`）搜索 → `run_build_checkpoint.py` 物化。
- **与 spec 措辞的差异**：当前 RCO commit **不存在** `rco-allocation.txt` / `tensor-allocation/<model>.rco-allocation.txt`。`rco_search_quant.py` 实际写入 `--layer-dir` 下：
  - `projected_gumbel_<objective>_bw<bw_tag>_target<avg>_<calibration_data>_<samples>s_grp<group_hash>.txt`（头部 `#` 注释 + 每行 `<layer_name>: <bitwidth>`；含 avg bits、KL/NLL 等统计）
  - 同名 `.json`（`--save-json`：assignment、prob_dict、actual_avg_bits、metrics、loss_history 等）。
- 命令（脚本在 `/root/quant/RCO/scripts/`，CLI 在 GSQ venv 中 `--help` 与核心模块 import 已冒烟通过）：
  ```bash
  cd /root/quant/RCO
  # 1) 多位宽 GPTQ 数据库（示例：2..8 bit，fineweb_edu 校准；按资源调整）
  scripts/run_quantize.sh Qwen/Qwen3-0.6B /root/quant/rco_db/qwen3_06b 1
  # 2) 位宽搜索（目标平均 bit，例如 3.5 或 4.0）
  scripts/run_search_quant.sh Qwen/Qwen3-0.6B /root/quant/rco_db/qwen3_06b 3.5 200 4
  # 3) 物化（--format compressed-tensors 才产出真实打包权重）
  /root/quant/venv/bin/python run_build_checkpoint.py quant \
    --model Qwen/Qwen3-0.6B \
    --config <layer_dir>/projected_gumbel_*.json \
    --layer-dir /root/quant/rco_db/qwen3_06b \
    --output /root/quant/rco_out/qwen3_06b_rco \
    --format compressed-tensors --group-size 128
  ```
- RCO 依赖（`RCO/requirements.txt`）：`torch==2.11.0+cu126`、`transformers==5.7.0`、`accelerate==1.13.0`、`datasets==4.8.5`、`compressed-tensors==0.15.0.1`、`lm_eval==0.4.11`。T6 未单独建 RCO venv；RCO 核心模块 import 与 `rco_search_quant.py --help` 在 GSQ venv（torch 2.11.0+cu130、transformers 5.8.1、lm_eval 0.4.12）可运行，存在版本漂移，记录为偏差；T7 若启用 RCO，可先用该 venv 并在报告中记录，或按 requirements 独立建 venv。
- 对 T7 的含义：本轮目标是 **GSQ 4-bit 标量自动量化**（`gsq_bits: 4` 均匀位宽即可）；RCO 位宽分配为“如适用/必要时”。GTQ/RCO 产物与 GSQ `GumbelQuantizerInt` 的 4-bit 格式不是同一码本，若要把 RCO 分配结果直接喂给 GSQ 需要适配（当前仓库未提供），不得声称已端到端跑通 RCO+GSQ；T7 应在报告中如实说明采用“统一 4-bit GSQ”或记录 RCO 仅到分配产物/未集成。

## 6. 评测指标定义（T7/T8 统一口径）

- 固定 prompt 集与固定 tokenizer（`/root/quant/models/Qwen3-0.6B`）；greedy/确定性前向；logits 以 float32 比较。
- **logits MSE**：所有评测位置、所有 vocab 维度的均方误差 `mean((logits_q - logits_ref)^2)`。
- **logits 余弦**：逐 token 位置 `cos(logits_q[t], logits_ref[t])`，报告均值与最小/中位数。
- **辅助**：max abs error、mean abs error、top-1 token 一致率、固定 32-token greedy 生成一致率（GSQ `eval_humming_model.py` 已有 max/mean/rel 与生成对比）。
- **困惑度（PPL）**：`exp(mean NLL)`；wikitext-2-raw test（`/root/quant/data/processed/wikitext2_test.txt` 或 GSQ 使用 `wikitext/ wikitext-2-raw-v1` test），滑窗 `stride=512`、`ppl_tokens=8192`（小模型可 4096，需在报告写清）；GSQ `eval_humming_model.py --ppl-tokens/--ppl-stride` 口径一致。
- **有限性检查**：全部输出不得含 NaN/Inf（计数必须为 0）。
- 对照链：BF16 基线与量化模型（CT 反量化路径 / Humming 路径）；反量化路径不得写成“无损”；显存/耗时只作诊断。

## 7. W4A16 / W4A8 / W4A4 激活格式选择依据（`humming-kernels 0.1.19` 支持矩阵）

依据 `/opt/vv` 中 `humming_kernels-0.1.19.dist-info/METADATA` 的 Support Matrix（只读检查记录 `humming_optvv_inspect.log`），并与本机 **RTX 3080 sm86** 对照：

| 组合 | 权重（GSQ 4-bit） | 激活格式选择 | Humming 矩阵要求 | 本机 sm86 |
|---|---|---|---|---|
| **W4A16** | 4-bit symmetric INT（uint4 容器，Humming effective bits=4） | **BF16**（默认，对齐 BF16 基线；FP16 可作备选） | BF16 激活 SM80+，FP16 SM75+；均可配 Symmetric INT1-8 权重 | ✅ 支持（首选 BF16；若需 FP16 同样可用） |
| **W4A8** | 同上 | **INT8 激活**（建议 dynamic per-token，`InputQuantizationMode.DynamicToken`） | INT8 激活 SM75+，支持 Symmetric INT1-8 权重 | ✅ 支持 |
| 备选 W4A8 | 同上 | FP8 e4m3 / e5m2 | FP8 激活需 **SM89+** | ❌ 不支持（需 Ada/Hopper+） |
| **W4A4** | 同上 | **INT4 激活**（建议 dynamic per-token；矩阵：INT4 激活 SM80+，支持 Symmetric INT1-4 权重） | INT4 激活 SM80+ | ✅ 支持（按权重 INT4 + 激活 INT4 组合） |
| 备选 W4A4 | 同上 | FP4 e2m1 | FP4 激活需 **SM120+** | ❌ 不支持（需 Blackwell+） |

- 结论：本机 sm86 上 **W4A8 选 INT8、W4A4 选 INT4**（避免 FP8/FP4 的 SM 门槛）；W4A16 选 BF16（与基线一致）或 FP16。
- **T8 注意**：GSQ `convert_to_humming.py` 只转换**权重布局**（weight/scale/zero_point），`HummingLayer` 默认是权重-only W4A16 路径；W4A8/W4A4 需要为 Humming 层配置 `a_dtype=int8/int4`、`as_dtype` 与输入量化模式（`humming.config.LayerConfig` / `humming.ops.input.process_input`，见 `humming_optvv_inspect.log`），或走自定义动态激活量化包装。若 0.1.19 在本机该路径 JIT/接口受限，T8 需如实标 `blocked/unsupported`（写明原因、所需硬件/版本、回退到 CT 反量化路径），不得伪造通过。

## 8. 已知限制与偏差

1. **flash-attn 未安装**（`SKIP_FLASH_ATTN=1`，偏差）：GSQ 训练代码未导入；如需可后续在 venv 编译。
2. **humming-kernels**：GSQ `uv.lock` 锁 0.1.0，T6 按 README 在隔离 venv 升级到 0.1.19（cu13 配套 wheel）；`/opt/vv` 保持 0.1.19 只读未动。
3. **RCO 与 spec 措辞差异**：当前 RCO commit 无 `rco-allocation.txt` 路径，产物是 `projected_gumbel_*_target*.txt/.json`；且 GSQ 与 RCO 未自动集成；RCO 未单独建 venv，依赖存在版本漂移（见 5.4）。
4. **网络**：`huggingface.co` / `raw.githubusercontent.com` 从 WSL 超时，模型/数据走 `hf-mirror.com`（API 与 resolve 均 200，LFS sha256 已校验）；未输出任何 token/密钥。
5. **c4 validation shard**：LFS oid 未从 tree API 取得，sha256 为自算值；train shard 与 wikitext test 已与 LFS oid 对上。
6. **GPU**：T6 本不做推理/量化；环境检查时的最小 torch CUDA 张量检查仅使用 GPU1（`CUDA_VISIBLE_DEVICES=1`），当时 `nvidia-smi` 显示 GPU1 已有 12907 MiB/31%（疑为并行 T1 dump 占用），已如实记录；未加载模型。T7/T8 运行前必须重新 `nvidia-smi` 并选空闲 GPU。
7. **35B 未执行**：本地 2×RTX 3080 20GB 不满足 4×H200 级要求；T7 仅交付脚本并标 `not_run_local_hw_limit`。
8. **T6 未做 GSQ 量化、反量化评测、Humming 内核转换/前向、RCO 搜索**；这些属于 T7/T8，本文件只提供环境与命令依据。

## 9. 复现脚本清单（`build/weight_quant/`）

- `env_probe.sh`：WSL/GPU/CUDA/网络/工具探测（只读）。
- `env_snapshot_optvv.sh`：clone 记录 + `/opt/vv` 快照（只读）。
- `setup_gsq_env.sh`：安装 uv + 创建 `/root/quant/venv`（`SKIP_FLASH_ATTN=1`）。
- `upgrade_humming_env.sh`：隔离 venv 升级 `humming-kernels[cu13]==0.1.19`。
- `fetch_qwen3_06b.sh`：hf-mirror 下载 Qwen3-0.6B 并生成 manifest。
- `prep_datasets.sh` / `fetch_datasets.sh` + `prep_small_slices.py`：拉取 wikitext/c4 shard 并生成确定性切片。
- `inspect_humming_optvv.sh`：只读检查 `/opt/vv` 的 humming 支持矩阵与 API。
- `cli_smoke.sh`：GSQ/RCO CLI `--help` 与 import 冒烟（不加载模型/不跑 GPU kernel）。
- `finalize_t6.py`：汇总写 `env_manifest.json` 与 `env_check.json`。

---

### T6 交接（供主线程/T7 接续）

- **工程过程**：环境探测（WSL root、直连 github/pypi 可用、HF 直连超时、hf-mirror 可用）→ clone GSQ/RCO 并记录 commit → `/opt/vv` 只读快照 → 安装 uv + GSQ `setup_env.sh`（隔离 `/root/quant/venv`，SKIP_FLASH_ATTN=1）→ 隔离 venv 升级 humming 0.1.19[cu13] → hf-mirror 下载 Qwen3-0.6B（LFS sha 校验）→ 下载 wikitext/c4 原始 shard 并生成确定性切片/manifest → CLI/import 冒烟 → 生成 `env_manifest.json` / `env_check.json` → 本 README。
- **交接状态**：T6 **已闭合（环境/模型/数据/文档就绪；未执行量化与推理）**；T7 可从 `/root/quant/GSQ` + `/root/quant/venv` + `/root/quant/models/Qwen3-0.6B` + `/root/quant/data/processed/` 接续。所有未确认项已显式列为偏差（`env_check.json` 的 `failures_and_fallbacks`）。
- **最终结果**：GSQ `03fc1648…`、RCO `9a1e09c0…`；venv Python 3.12.3 / torch 2.11.0+cu130 / transformers 5.8.1 / compressed-tensors 0.15.0.1 / humming-kernels 0.1.19；sm86 可用性通过；小模型 `Qwen/Qwen3-0.6B` revision `c1899de2…` 1.519 GB 已校验；数据集 manifest 已落盘；`/opt/vv` 未修改（哈希复核一致）；无模型替换、无阻塞需人类裁决（网络、依赖均已以记录的回退路径解决）。
