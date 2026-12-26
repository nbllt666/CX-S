# Qwen3.6-35B-A3B GSQ 4-bit 校验清单（目标机 4×H200 级使用）

> 状态：**not_run_local_hw_limit**（本机 2×RTX 3080 20GB 不执行；本清单供大卡环境逐项核验）

## A. 环境与配置

- [ ] GSQ commit 为 `03fc16484c369e3127225615d5e03e8d3a6043e3`（或记录实际 commit 并注明差异）
- [ ] `transformers` 版本支持 Qwen3.6 MoE（`AutoConfig` 读出 `num_experts`/`n_routed_experts`；GSQ `main.py:465-478` 选择 `Qwen35MoeWrapper`/分布式 wrapper）
- [ ] `GSQ_MODEL_NAME` 指向 `Qwen3.6-35B-A3B` 可用权重；记录实际 model id / revision / sha256
- [ ] `qwen36_35b_gsq4.yaml` 关键项：`gsq_bits: 4`、`gptq.wbits: 4`、`groupsize: 128`、`gptq.groupsize: 128`、`sym: true`、`gsq_enabled: true`、`self_attn: false`
- [ ] 校准数据来源/配置已记录（`open_thoughts` 4096×4096 / 或替换为 c4 等并记录偏差）
- [ ] `GSQ_RUNTIME` 目录磁盘 ≥300 GB；`act_cache_dir` 可写；`wandb: false`（不落密钥）

## B. 执行

- [ ] 运行前 `nvidia-smi` 确认 ≥4×H200 空闲
- [ ] `NPROC=4 bash run_gsq_qwen36_35b.sh` 启动成功，日志落盘（记录 stdout/日志路径）
- [ ] 40 层全部完成（`progress.json` + 每层 `model_layers_*.safetensors` 齐全；或按层抽查）
- [ ] `save_model.py --config ... --out-dir ...` 组装成功，输出 `config.json` 含 compressed-tensors `quantization_config`（`num_bits: 4`、`group_size: 128`、`format: pack-quantized`、`quant_method: compressed-tensors`）
- [ ] checkpoint 记录：路径、文件数/总大小、各 shard sha256、`model.safetensors.index.json` sha256

## C. 反量化路径与基线对比

- [ ] 以 BF16 基线 + CT 反量化（bf16/fp16 dense matmul）路径在固定 prompt 集上推理（可复用 T7 `build/weight_quant/eval_quant_model.py`，大卡上需调整 base model/ct dir）
- [ ] 输出有限（NaN/Inf 计数 = 0）
- [ ] logits MSE / 余弦 / top-1 一致率落盘；可行时记录 wikitext/c4 PPL 差异
- [ ] 显存/耗时仅作诊断记录
- [ ] 不宣称「无损」；如实记录量化掉点

## D. RCO（可选，需额外适配）

- [ ] 仅在具备资源与明确需求时运行 `rco_commands.sh` 步骤；记录 commit `9a1e09c07d468109cbe60a1b87d5036034a79d10`
- [ ] 注意 RCO 产物为 `projected_gumbel_*_target*.txt/.json`（无 `rco-allocation.txt`），且与 GSQ 无自动集成
- [ ] 若未做 RCO→GSQ 适配，明确记录“GSQ 统一 4-bit，未使用 RCO 分配”

## E. 证据与回退

- [ ] 日志/配置/checkpoint manifest/评测 JSON 全部落盘并写入报告
- [ ] 失败时保留日志与量化中断原因，不伪造 pass
- [ ] 若需要 35B Humming 路径（W4A16/W4A8/W4A4），另行在大卡环境评估（本机不执行）
