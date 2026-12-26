# Qwen3.6-35B-A3B GSQ 4-bit 资源需求与未执行说明

> 状态：**not_run_local_hw_limit** — 本机为 2×RTX 3080（sm86，20 GB/卡），不满足 4×H200 级要求；本目录仅交付配置/脚本/资源说明/校验清单，**未在本地执行 35B GSQ 训练或 RCO 搜索**。

## 1. 计算资源（依据 GSQ README / 仓库配置注释）

GSQ README 对 Qwen3.5/3.6-35B-A3B（MoE 256 experts、8 active、40 layers、混合 GatedDeltaNet + full attention）的规模指引（`configs/qwen35/qwen35_35B_A3B.yaml` 头部注释）：

| 规模 | 每卡专家数 | 40 层预计耗时 |
|---|---|---|
| 1 node（4×H200） | 64 experts/GPU | ~12 h |
| 2 nodes（8×H200） | 32 experts/GPU | ~6 h |
| 4 nodes（16×H200） | 16 experts/GPU | ~3 h |

- 推荐最小配置：**4×H200（141 GB/卡级别）**，`NPROC=4`（单节点 torchrun）。
- 本机 2×RTX 3080 20 GB：BF16 35B 权重约 70 GB，单卡放不下，多卡总显存 40 GB 也不足 → **不可执行**。
- 校准/训练配置（`qwen36_35b_gsq4.yaml`）：`num_samples=4096`、`max_length=4096`、`batch_size=64`、`num_epochs=10`、`gptq.nsamples=512`。

## 2. 存储与内存估算（目标机需复核）

- 模型权重（BF16）：约 **70 GB**（35B × 2 B，MoE 含专家）。
- 激活缓存（`main.py:create_dict`：`num_samples × seqlen × hidden × 2 B`）：
  - train：4096 × 4096 × 2048 × 2 ≈ **68.7 GB**；
  - val：128 × 4096 × 2048 × 2 ≈ **2.1 GB**；
  - gpt：512 × 4096 × 2048 × 2 ≈ **8.6 GB**；
  - 代码默认超过 2 GB 阈值（`act_cache_mmap_threshold_gb`）走 mmap 到 `act_cache_dir`，需为 `${GSQ_RUNTIME}/cache` 预留 **≥150 GB 可用磁盘**（建议 300 GB 以上）。
- 量化 checkpoint 输出（MLP 专家 4-bit + 其余 BF16）：显著小于 BF16，具体以目标机实测为准；建议 `${GSQ_RUNTIME}` 预留 **≥200 GB**。
- 数据：`open_thoughts` 预处理与 tokenize 需额外磁盘/内存；如用 c4/fineweb_edu 自行调整 `data.dataset_name`。
- CPU 内存：建议 ≥128 GB（数据预处理/加载）；如 `device_microbatch_size` 显存不足可继续调小（默认 4）。

## 3. 运行前准备（目标机）

1. clone GSQ（commit `03fc16484c369e3127225615d5e03e8d3a6043e3`）并按 README 安装隔离环境（torch、transformers ≥5.3、compressed-tensors、lion-pytorch、datasets 等）。
2. 获取 `Qwen3.6-35B-A3B` 权重（HF id 或本地目录），设置 `GSQ_MODEL_NAME`；如使用镜像设置 `HF_ENDPOINT=https://hf-mirror.com`。
3. 确认 `Qwen3.6` 在本机 `transformers` 版本中可 `AutoConfig.from_pretrained` 且 `model_type` 含 `num_experts`（GSQ `main.py:465-478` 选 `Qwen35MoeWrapper` / 分布式 wrapper）。
4. 运行 `GSQ_MODEL_NAME=... NPROC=4 GSQ_RUNTIME=... bash run_gsq_qwen36_35b.sh`（等价 `scripts/run.sh`，配置指向 `qwen36_35b_gsq4.yaml`）。
5. 完成后执行 `python save_model.py --config ... --out-dir ...` 组装 compressed-tensors checkpoint，并用 `tests/eval_humming_model.py` 或 T7 `eval_quant_model.py` 做基线与反量化对比（35B 需大卡环境）。
6. vLLM serving 约束（GSQ README / T6 记录）：Qwen3.5-35B-A3B `moe_intermediate_size=768` / 32 heads，在 `group_size=128` 下有效最大 TP=2；具体以实际模型配置为准。

## 4. RCO 状态

- RCO（commit `9a1e09c0`）与 GSQ **无自动集成**；RCO 产物为 `projected_gumbel_*_target*.txt/.json`，不存在 `rco-allocation.txt`。
- 本目录 `rco_commands.sh` 仅给出在 4×H200 级资源下的命令骨架；**未在本机执行**，也未验证 RCO 分配与 GSQ 的对接（当前仓库无此适配器）。
- 35B 默认路径：**GSQ 统一 4-bit**（`qwen36_35b_gsq4.yaml`），不声称已端到端跑通 RCO+GSQ。

## 5. 本地未测声明

- 本地未下载 35B BF16 权重（授权约束：不下载 35B 超大权重）。
- 本地未运行 35B GSQ 训练、未运行 35B RCO 搜索、未生成 35B checkpoint、未做 35B 反量化/Humming 评测。
- 仅小模型 Qwen3-0.6B 的结果见 `data/reports/weight_quant/gsq_small.md` / `gsq_small.json`。
