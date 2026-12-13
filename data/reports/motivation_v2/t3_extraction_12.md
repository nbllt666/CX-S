# T3 残差提取（12 词 pilot）报告

- 时间：2026-12-13 12:05–12:50（墙钟 ≈45 分钟，含 2 次失败的加载尝试）
- 范围：`build/motivation_v2/emotion171/` 新增脚本与日志；产物落在 `data/generated/emotion171/`；未改源码 / `public/` / `configs`
- 结论一句话：**未 blocked**。120 篇故事 → 12×2048 float32 方向矩阵，行范数=1，逐词复算 cosine 最小 0.99946（阈值 0.999），`residual_norm_typical = 3.7017`

## (1) 工程过程

按顺序完成：

1. **扩样本**：`gen_stories.py --topics 5 --per-topic 2 --resume --gpu 1`
   - 原有 24 篇（每词 `t000_s00`、`t001_s00`）被 resume 复用，本轮新增 96 篇 → 磁盘上 **12 词 × 10 篇 = 120 篇**
   - 引擎就绪 61.3s；96 篇生成 1023s，平均 **10.49 s/篇**（single story 波动 6–13s，GPU1 GGUF Q4_K_XL 引擎）
   - 日志：`build/motivation_v2/emotion171/t3_gen_120.log`
2. **写 `extract_directions.py`**：layer-20 残差、`token_start=50`、按长度分桶做 batch 前向（默认 4）、`μ_word → μ_global → normalize(μ_word−μ_global)`，输出 `directions_12.npz` + `directions_12_stats.json`
3. **提取（第 3 次尝试成功）**：`--batch-size 4 --gpus "0,1" --gpu-max-memory 17GiB`
   - 加载 122.9s；30 个 batch / 120 篇前向 271.8s（平均 9.06 s/batch ≈ 2.3 s/篇）；本轮脚本总耗时 394.7s
   - 日志：`build/motivation_v2/emotion171/t3_extract_120.log`
4. **写 `verify_repeat.py`**：重新加载模型、用**不同的 batch 划分（3，而提取用 4）**重跑同一批 120 篇，逐词 / 逐篇 cosine
5. **复算**：加载 76.9s + 40 batch 前向 361.9s = 455.7s；`min_cosine=0.99946`，`pass_ge_0.999=True`
   - 日志：`build/motivation_v2/emotion171/t3_verify_repeat.log`
6. **泄漏检查**（复用同目录 `leak_check.py`）：120 篇中 1 篇命中（0.83%，`exhausted_t001_s01` 含「疲惫」）→ `data/generated/emotion171/leak_check_12x10.json`

两次失败尝试（如实记录，均未产出伪造方向）：

| 尝试 | 配置 | 失败点 |
|---|---|---|
| 1（12:26） | `--gpus "0:5GiB,1:16GiB"` | 加载 31% 时 safetensors/Rust 报 `memory allocation of 1073741824 bytes failed`（主机内存） |
| 2（12:29） | `--gpus 1 --gpu-max-memory 15GiB` | 加载 50% 时同样 Rust 内存分配失败（WSL vmmem 当时占 39GB，Windows 空闲仅 ~50GB） |

第 3 次在 WSL 页缓存被回收（vmmem 39GB→3–6.5GB、Windows 空闲 70–100GB）后用 **双卡 17GiB+17GiB** 的已验证配比成功——与 `pointer_extract_hidden.py` 的加载路径完全一致。写盘阶段另有一处 bug：`np.savez` 给临时名 `.npz.tmp` 自动补后缀成 `.npz.tmp.npz`，导致 `os.replace` 抛 `FileNotFoundError`；npz 本体完整落盘，已重命名保留，脚本已修正后缀写法。

## (2) 交接状态

| 项 | 状态 |
|---|---|
| 样本扩到 120 篇 | 已闭合（磁盘 12×10，`stories/*.jsonl`） |
| `extract_directions.py` | 已闭合（跑通并产出 npz；写盘后缀 bug 已修复，但**未用修复版重跑**） |
| `directions_12.npz` | 已闭合（12×2048 float32，行范数 1，全 finite） |
| `verify_repeat.py` + 复算 | 已闭合（min cosine 0.99946 ≥ 0.999） |
| 统计 JSON | 已闭合，但**由 npz 重算**（`stats_rebuilt_from_npz=true`，原因见上） |
| 106 词全量 | 未开始（本卡只做 12 代表词） |

## (3) 最终结果

### 口径

| 项 | 值 |
|---|---|
| 样本量 | 12 词 × 10 篇 = **120 篇**（5 个主题 × 2 篇/主题） |
| 模型 | Qwen3.6-35B-A3B **native-bf16**（40 层，hidden=2048，35.1B 参数，MoE 256 experts/top-8），`USE_HUB_KERNELS=NO` |
| 层 | `hidden_states[20]` = 第 20 个 decoder block 之后的残差流 |
| token_start | **50**（丢弃前 50 个位置）；每篇实际参与均值的位置 62.9–82.5（12 词均值范围，中位 ≈71）；全量参与位置 8575 个 |
| 方向 | `directions_12.npz: directions` = **(12, 2048) float32**，词序 happy, calm, love, proud, hopeful, nostalgic, sad, regret, jealous, angry, afraid, exhausted |
| 行范数 | 0.99999994 – 1.0000001，NaN/Inf = 0 |

### 范数

- `residual_norm_typical` = **3.7017**（每篇取 token 级 L2 范数中位数，再对 120 篇取中位；p10=3.612，p90=3.798）
- `‖μ_global‖` = 2.4655；`‖μ_word‖` = 2.4565–2.5118
- `‖μ_word − μ_global‖` = 0.2167–0.3500 → **情绪轴只占词均值的 9%–14%**，被一个强共同分量主导；这也是必须做 `normalize` 且方向对样本噪声敏感的原因
- 逐词 delta 最大：angry 0.3500、happy 0.3426、jealous 0.3269；最小：sad 0.2167、exhausted 0.2179、hopeful 0.2232

### 复算（TR-3.2）

| 指标 | 值 |
|---|---|
| 比对方式 | 独立重载模型 + **不同 batching（3 vs 4）** 重跑同一 120 篇 |
| 逐词 cosine 最小值 | **0.99946302**（sad） |
| 逐词 cosine 均值 | 0.99965601 |
| 逐篇 cosine 最小 / 均值 | 0.99989858 / 0.99995919（120 篇中 1 篇 <0.9999） |
| 判定（≥0.999） | **PASS** |

因为两次 batching 不同（padding 与归约形状不同，且 Windows 不支持 `expandable_segments`），0.99946 是真实的数值重算差异，不是"重放同一算术"得到的 1.0。

### 耗时

| 阶段 | 耗时 |
|---|---|
| 故事生成（96 篇新增，GPU1 GGUF 引擎） | 1023s（含引擎就绪 61.3s；10.49 s/篇） |
| 提取（加载 + 120 篇前向） | 122.9s + 271.8s = **394.7s** |
| 复算（加载 + 120 篇前向） | 76.9s + 361.9s = **455.7s** |
| 泄漏检查 / 统计 | <10s |

### 复现命令

```powershell
cd build/motivation_v2/emotion171
python gen_stories.py --topics 5 --per-topic 2 --resume --gpu 1
python extract_directions.py --batch-size 4 --gpus "0,1" --gpu-max-memory 17GiB
python verify_repeat.py --batch-size 3 --gpus "0,1" --gpu-max-memory 17GiB
python leak_check.py --input stories --report ../../../data/generated/emotion171/leak_check_12x10.json
```

### 产物

- `data/generated/emotion171/directions_12.npz`（directions / mu_word / mu_global / layer / token_start / 120 条 story_vectors + story_ids + story_words + story_n_tokens + story_token_norm_median）
- `data/generated/emotion171/directions_12_stats.json`
- `data/generated/emotion171/directions_12_verify.json`
- `data/generated/emotion171/leak_check_12x10.json`
- 脚本：`build/motivation_v2/emotion171/extract_directions.py`、`verify_repeat.py`
- 日志：`t3_gen_120.log`、`t3_extract_120.log`、`t3_verify_repeat.log`

## 未闭合项

1. **只覆盖 12 代表词**，catalog 是 106 词（`emotion171-106-draft`）。`directions_12.npz` 不能直接填 106 槽位，必须扩到全量后再注册（T5）。
2. **样本量远低于 spec**：每词 10 篇、5 个主题；TR-2.1 的目标是每词 ≥1200 篇。当前 120 篇只够验证管线，不足以支撑 T4 的 12 选 1 准确率或 PCA 几何结论。
3. **故事太短**：总长 108–145 token，`token_start=50` 后只剩 ~63–83 个位置参与均值；位置数少 → 单篇残差噪声大，`residual_norm_typical` 也绑定在这段很短的上下文上（长文本/对话场景未验证）。
4. **1 篇泄漏未剔除**：`exhausted_t001_s01` 命中「疲惫」，已计入 μ_exhausted。剔除后复算的影响未测（预计 <1%，但未验证）。
5. **stats 非脚本直出**：由于 `np.savez` 临时名后缀 bug，`directions_12_stats.json` 的 per_word / residual_norm_typical 是由 npz 内 story 数组重算、timing 取自同次日志（`stats_rebuilt_from_npz=true`）。脚本已修，但未用修复版完整重跑一遍。
6. **加载用了 GPU0+GPU1 各 17GiB，而非纯 GPU1**：GPU1-only（18GiB、15GiB）与 `0:5GiB+1:16GiB` 三种单卡/小卡方案都因主机内存或瞬时显存不足失败；本次成功时另一分支的 steer 引擎（`strata-q36 --steer-vectors`）正在同一台机器上运行，GPU 分配未与它协调，后续全量跑需排他编排。
7. **速度口径**：transformers 回退到参考实现（`causal_conv1d`、`chunk_gated_delta_rule` 无 GPU kernel，日志已提示"much slower"）。换用 fla kernel 后数值可能有小漂移，未测。
8. 锚点文件（`current-note.md`、spec 三件套、`.trae/documents/`）未由本分支更新——本分支写入范围被限定在 `build/motivation_v2/emotion171/` 与 `data/reports|generated/`，需主线程按 rules-5 回填。
