# seal4 KV 压缩（SealKV / KVSeal）接入 vendor 引擎 + ISTA GSQ-RCO 权重自动量化/Humming 内核 + 代码发布（vllm-s / Strata-turbo-steel 一键安装） + 上一轮授权收尾 Spec

> 状态：**实现中（2026-12-20）**——T0.1–T0.4、T1–T4、T6–T8 completed；T5 completed（GN-004 T1–T5 阶段审查 `f24f3bd5-3982-40ad-a025-e8d97df1fdea` 警示放行、W1–W10 已处置/登记）；T9 completed（vllm-s `a796cef5…`@`cxs-vllm-0.34.0`、Strata `1b8cdc44…`@`turbo-steel`、新克隆等价构建+冒烟 pass）；T10 completed（GN-004 交付前终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` 警示放行、AC-10 4/5；W1–W2 已修、W3–W5 登记）；T5b 注入轨迹测量已入报告；`public/` 仅授权 3 新文件 + BASELINE（PASS 27），`vendor/strata` 已按授权完成 NFR-1 + seal4 接线（既有 6 文件改动保留）；详见 `tasks.md`、`.trae/documents/20261220_模块0_上一轮授权收尾.md`、`.trae/documents/20261220_模块0_seal4_KV压缩接入.md`。
> 上一轮 spec：`.trae/specs/expand-emotion-directions-171/`（T4 completed / T5、T7、T9 blocked）。

## Why

1. **KV cache 是长上下文推理的内存与带宽瓶颈**：q36 引擎当前 `--kv` 只支持 `fp32 / fp16 / fp8(int8) / fp4(q4_0+FWHT256)`（`vendor/strata/engine/src/qwen35/q36_engine.cu:107-121,6055-6063`），4-bit 档只有标量 q4_0（每 32 值一个 fp16 scale + 16 B nibble）。2026 年两篇工作给出了更强的 4-bit 级 KV 压缩路线：
   - **SealKV**（arXiv:2612.02036v1，2026-12-01，Yang / Tri Dao / Netravali / Saha / Balın）：把 trellis 编码量化（CPTC，`L=10`、4-bit 载荷）用于在线增长的 KV cache——token 凑齐一个 **sealed block**（块大小 B、sink P、recent window W、seal distance Δ）后一次性编码；旋转（RHT）后做**块均值减除（BMS）**再按 token 缩放；融合反量化注意力 kernel 直接读码。论文报告免离线标定、K4V4 近无损、vLLM 64K decode 峰值吞吐 2.81×@4bit。
   - **KVSeal**（arXiv:2611.40469，2026-11-30，Liang / Mi）：利用 BF16 KV 指数高度集中，设计**固定 4-bit 指数码 + 有界逃逸记录**的无损页格式（每页独立、可 bit-exact 重建），raw/compressed 页混合注意力，约 1.3× resident KV 压缩、端到端 decode 1.19×。
   - 用户确认 **`seal4` 即指这一类 KV 压缩**，要求**两者都实现并对照**，**落点 = vendor 引擎**，首期验收指标 = **重建 + 压缩率 + 注意力误差**。
2. **上一轮遗留阻塞**：`expand-emotion-directions-171` 的 T5/T7/T9 因 B1（行为层验收指标/样本口径）、B3（s0601 契约未获授权）、B5（NFR-1 实测显存 +84 MiB > 8 MB）等阻塞；用户于 2026-12-20 通过 AskUserQuestion 给出授权，要求**上一轮闭合后开始实现 seal4**。
3. **NFR-1 现状**：q36 引擎启动时按 `[max_dirs=256][num_layers=40][hidden=2048]` 一次性分配 fp32 方向表并常驻 GPU（80 MiB）+ 审计缓冲 4 MiB；`vram_delta_emotion171.md` 实测相对无 steer +84 MiB。若只给活跃层分配方向表，预期降到 1 层 2 MiB + 审计 4 MiB = 6 MiB ≤ 8 MB。用户已授权改 `vendor/strata` 验证。
4. **新增范围（用户 2026-12-20 反馈追加）**：加入**通过 ISTA 方式（IST-DASLab 的 GSQ + RCO）自动量化权重**，同时**允许自动量化权重使用反量化路径**，支持 **W4A16 / W4A8 / W4A4**（4-bit 权重，激活 16/8/4-bit），并使用**蚂蚁（Ant Group）的 Humming 内核**（`/opt/vv` 已装 `humming-kernels 0.1.19`）；落点为 **vLLM 路径先行、vendor 引擎后补（本轮仅登记后补条件）**，本机用**小模型端到端验证 + 35B 脚本就绪**（GSQ 35B 训练需 4×H200 级，本机 2×RTX 3080 不可行）。
5. **代码发布要求（用户 2026-12-20 再次反馈追加）**：**vLLM 魔改版本推送到 `git@github.com:nbllt666/vllm-s.git`**，**Strata 推送到 `git@github.com:nbllt666/Strata-turbo-steel.git`**，且 **Strata 仍然要一键安装**（Windows `START-HERE.bat` / Linux `setup.sh` 一键源码安装流程保持可用，并在新克隆上验证）。

## 背景与依据（已核实）

### 真实 KV 形态与 q36 引擎现状（只读核查 2026-12-20）

- 模型：`/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`（WSL Ubuntu-24.04，`strata-q36 --serve` 行协议，见 `build/motivation_v2/emotion171/t7_inject.py:35-39`）；`head_dim=256`，`--kv fp4` 依赖 256 点 Hadamard（`q36_engine.cu:2638`）。
- 引擎 KV 枚举与计费：`enum KvMode { KV_FP32=0, KV_FP16=1, KV_INT8=2, KV_Q4=3 }`（`q36_engine.cu:107`）；`kv_row_bytes / kv_scale_bytes / kv_tok_bytes`（`:112-121`）；池分配 `dalloc`（`:2280-2289`）；store/read 分派在 `:3163-3270` 与 `:4337`；`--kv` 解析在 `:6055-6063`。
- 现有 4-bit 参考实现：`include/strata/kernels/kv_q4.hpp`（`block_q4_0` 18 B/32 值、`fwht256_cuda`、`kv_append_q4*`、`kv_gather_q4_step`），引擎内部另有 `k_attn_prep / k_attn_part / k_kv_q4_f16`（`q36_engine.cu:155,463-470,662,837-838`）。**seal4 的 CUDA 基础设施可复用其 FWHT256 与分派模式。**
- 构建：`build/engine/build-q36`（Ninja，Release，`STRATA_GBIND:BOOL=ON`）产物 `build/engine/strata-q36`；`vendor/strata` 当前有 6 个未提交文件（T1 槽位 256 + T9a GBIND，`engine_patch/vendor_working_20261213.patch`），**不得回退**。
- vendor 约定（`vendor/strata/AGENTS.md`）：新特性必须 **opt-in**、默认路径保持逐字节一致，并说明如何验证；修改前需备份与证据留痕（本项目用 `engine_patch/backup_*` + patch）。

### 两篇论文要点（仅作设计依据，不承诺论文数字）

- **SealKV**（arXiv:2612.02036v1）：帧分三段——BF16 sink（前 P 位置）+ BF16 recent window（后 W 位置）+ sealed middle（4-bit trellis 码）；每块 B 个 token 到齐后一次性编码（seal distance Δ：`B < Δ ≤ W`）；编码前 RHT 旋转、块均值减除 BMS、per-token scale；CPTC `L=10`、载荷 b bit，重建表 2^10 项（BF16 约 2 KiB）；元数据 `r_sealed = b + 16/D + (1/B)(β_μ + 16/D + π)` bits/value；免离线标定（旋转与码表与模型无关，仅均值/尺度在线估计）；K4V4 近无损（Qwen3-4B/8B/14B 掉点 <0.7——**来自检索摘要（Notion 摘要），未直读论文全文核实，仅作参考不作验收依据**）。
- **KVSeal**（arXiv:2611.40469）：BF16 KV 指数集中 → 固定长度 4-bit 指数码 + 有界逃逸记录（逃逸存完整 BF16），1-bit 符号 + 7-bit 尾数固定保留；每页自带编码值与逃逸表，可独立 bit-exact 重建；raw→compressed 页生命周期；decode 注意力同时读两种格式。
- **本 spec 的诚实边界**：论文在 H100 + vLLM 上测 64K 吞吐/2-bit 前沿；本机为 2×RTX 3080（sm86，20 GB）+ WSL + q36 GGUF Q4 引擎（混合 linear_attn/QSA 架构），**不复现论文吞吐数字**，只按本机可测的重建/压缩率/注意力误差验收，吞吐仅作诊断记录。
- **引用核实状态（GN-004 W7）**：已直读来源——SealKV arXiv:2612.02036v1 摘要与 HTML 前部（2.81×@4bit / 3.44×@2bit、6.6× KV 内存、L=10、3.79 eff bits、BMS/RHT/sealed blocks）；KVSeal arXiv:2611.40469 摘要（~1.3× resident KV、1.27× decode attention、1.19× 端到端）。**未直读全文、仅见检索摘要**：「K4V4/K3V3 与 BF16 差 <0.7 分」；所有论文数字均不作为本机验收依据。

### ISTA GSQ-RCO 与 Humming 要点（2026-12-20 检索核实）

- **GSQ**（[github.com/IST-DASLab/GSQ](https://github.com/IST-DASLab/GSQ)，论文 arXiv:2604.18556，ISTA / ETH Zürich / TU Wien / Red Hat AI）：后训练**标量量化**——用 Gumbel-Softmax 松弛学习每坐标的网格分配与每组 scale（Lion 优化器 + GPTQ 初始化）；导出 **compressed-tensors** 对称分组标量格式（INT2/3/4 等，uint4 容器），直接适配现有 INT 内核与 GGUF K-Quant 栈；README 支持 Qwen3 / Qwen3.5/3.6（dense 与 MoE wrapper）、Gemma4 等；测试环境为 H100，serving 需 Hopper/Ampere（sm≥80；Ada sm89 有 Marlin 缺口）；README 列 **Qwen3.5-35B-A3B 需 4×H200 级**；仓库自带 **`convert_to_humming.py`**（把 assembled compressed-tensors 转为 Humming 原生布局：`quant_method="humming"`、uint{2..8} 打包、`--verify-one` 单层对拍）与 `tests/eval_humming_model.py`（压缩张量反量化 vs Humming 内核 logits/perplexity 对比）。GSQ 默认 compressed-tensors 推理路径 = **dequantize → bf16 matmul**；Humming 路径 = 直接在打包整数码上做 GEMM。
- **RCO**（[github.com/IST-DASLab/RCO](https://github.com/IST-DASLab/RCO)）：Riemannian Constrained Optimization 位宽分配搜索，产出 `tensor-allocation/<model>.rco-allocation.txt`（每个张量分配的量化类型/直方图）；与 GSQ 组合为 GSQ-RCO 自动量化流程。
- **Humming**（[github.com/vllm-project/humming](https://github.com/vllm-project/humming)，Ant Group + vLLM 社区，Apache-2.0；博客 2026-10-19）：JIT 编译的量化 GEMM 内核库；覆盖 WNA16 / W8A8 / W4A8 / W4A4 / MXFP4 / MXFP8 / NVFP4 等权重×激活组合（权重 <8-bit，激活 FP16/BF16/FP8/FP4/INT8/INT4）；支持 Turing 及以后 NVIDIA GPU（含本机 sm86）；vLLM 0.22+ 内置为量化 GEMM 后端（`--linear-backend` / `--moe-backend`）。**本机 WSL `/opt/vv` 已装 `humming-kernels 0.1.19` 且 `import humming` 成功**（2026-12-20 实测）。
- **核实状态**：已抓取 GSQ README 页面与 Humming 博客正文；RCO 细节与 GSQ 实际命令以 clone 后仓库版本为准（T6 记录 commit）；不把 README 性能/精度数字当作本机验收依据。

### 代码发布现状（只读核查 2026-12-20）

- **vLLM 环境**：WSL `/opt/vv` 为 wheel 安装的 `vllm 0.34.0`（`dist-info` 无 `direct_url.json`，非源码 checkout），加装 `humming-kernels 0.1.19`、`vllm_gguf_plugin 0.0.5`、`cxs_residual_hook-0.0.1.dist-info` 与 `/opt/vv/lib/python3.12/site-packages/cxs_repo_plugins.pth`（指向 `/mnt/c/CX-S/build/motivation_v2/emotion171`）。本轮发布 `vllm-s` 须先盘点本地全部「魔改项」（插件/补丁/环境改动），以 vLLM 0.34.0 上游为基底或完整源码快照 + 改动提交 + 安装说明，不能只推一个空壳。
- **Strata 仓库**：`vendor/strata` 为嵌套 git 仓，`origin=https://github.com/Niko1221/Strata.git`；已有本地提交历史（HEAD `8ff2e7b34` 等）+ **6 个未提交修改文件**（T1 槽位 256、T9a GBIND 等）；一键安装入口存在：`START-HERE.bat`（Windows）、`setup.sh`（Linux）、`terminal/setup.py`（`START-HERE.bat:10` 引用）、`docs/SOURCE_INSTALL.md` 与 `strata launch` 源码路径；注意 `START-HERE.bat:53-63` 调 `terminal/setup.py --update` 会拉最新代码（可能覆盖 fork 代码，T9 需核实并记录边界）。发布到 `Strata-turbo-steel` 时将保留上游历史与 remote，把本地改动（含本轮 NFR-1、seal4）作为新提交推送；**不得破坏一键安装脚本**。
- **SSH**：本机 `~/.ssh/id_rsa(.pub)` 与 `known_hosts` 存在、git user 已配置（NBLLT666）；推送用既存 SSH，不读取/输出密钥内容；远端仓库不存在或无权限时如实标 blocked。

### 上一轮（expand-emotion-directions-171）待收尾项

| 编号 | 内容 | 现状证据 |
|---|---|---|
| B1 | 行为层验收口径待人类定义（`behavior_acceptance_12.json` pass=false）；**2026-12-20 口径已裁决（Q1-B/Q2-A/Q3-B/Q4-A/Q5-D），pilot3 已执行 `pass=false`/`accepted_words=[]`，抽检 36 条 pending** | `behavior_acceptance_protocol_proposal.md`、`behavior_acceptance_pilot3.json/.md` |
| B2 | T7 真机 106 方向可注入依赖 T5 calibrated | `acceptance_emotion171_20261219.md` |
| B3 | s0601 契约新增 2 schema + 版本记录待人类授权（public 未改）；**2026-12-20 已闭合**（授权后落盘 PASS 27 文件、34 passed） | `s0601_emotion171_readiness.md`、`s0601_apply_20261220.log` |
| B4 | 跨 Qwen4 W4A16 缺权重 | 本地无该权重，保持 blocked |
| B5 | NFR-1 显存实测 +84 MiB > 8 MB（口径 2 MB 仅单层）；**2026-12-20 修复后复测 pass（+6 MiB ≤8 MiB，历史 fail 保留）** | `vram_delta_emotion171.md/.json`、`vram_delta_20261220.json` + `_vram_probe.py` |
| B6/B7/B9 | 39 层标定、`guilty_t080_s01` 47 tokens 短故事、AC-2/AC-3 对拍口径 | 验收矩阵 B6/B7/B9 |

## 人类授权与口径确认（2026-12-20，AskUserQuestion）

- **授权范围**（全选）：
  1. **s0601 public 契约**：授权新增 `public/schema/emotion_direction_catalog.schema.json`、`public/schema/motivation_dynamics.schema.json`、`public/schema/CHANGELOG.md`（MINOR `1.1.0`），并执行 `python tools/check_public_contracts.py --update-baseline` 更新 `public/BASELINE.json`；**既有 24 个受控文件不动**。
  2. **行为层协议默认值**：按 `behavior_acceptance_protocol_proposal.md` 默认值执行——Q1-B（内部意图脑 30 条 prompt）、Q2-A（`|mean_delta|≥1.0`、同向≥20/30、`>noise_floor+0.5`、≥1 轴命中、`noise_floor≤0.5`）、Q3-B（精简档：`N=30, R_base=3, R_inj=2, c∈{0.3}`，名义 540 / 实际 542 次 GEN 调用：270 生成 + 272 裁判含 2 次重试）、Q4-A（同引擎归零盲评 + 人工抽检 ≥10%，人工抽检表交人类回填）、Q5-D（3 词闭环后停，106 词阶段 B 另行裁决）。
  3. **NFR-1 改 vendor**：授权修改 `vendor/strata`（q36 引擎方向表按活跃层稀疏分配）并重建/复测，目标显存增量 ≤8 MB。
  4. **其余按建议处置**：B6 39 层标定维持首版单层（记为范围外）；B7 按 `token_start=50` 排除规则登记；B9 AC-2 三份 sha 一致/两份无基线、AC-3 `current_undeterminable` 按现状登记；B4 跨 Qwen4 缺权重保持 blocked。
- **seal4 首期落点**：**接入 vendor 引擎**（`vendor/strata` 的 `strata-q36`，新增 opt-in `--kv` 模式）。
- **算法口径**：**两者都做并对照**（KVSeal 式无损页格式 + SealKV 式 4-bit sealed-block trellis K4V4），共用真 KV 采集与评测。
- **首期验收指标**：**重建 + 压缩率 + 注意力误差**（离线可复算）；吞吐与生成质量仅作诊断，不作硬闸门。
- **2026-12-20 补充授权（用户反馈后 AskUserQuestion 确认）**：
  - 权重自动量化落点：**vLLM 先行 + vendor 后补**（本轮在 WSL `/opt/vv` vLLM 0.34 + `humming-kernels 0.1.19` 接入 GSQ 产物：compressed-tensors 反量化计算路径 + Humming 内核路径；`vendor/strata` 仅登记后续适配条件）；
  - 精度组合：**W4A16 / W4A8 / W4A4**（4-bit 权重，激活 16/8/4-bit，Humming 支持矩阵内；同时允许自动量化权重走反量化到 bf16/fp16 的计算路径）；
  - 验证规模：**小模型端到端 + 35B 脚本就绪**（本地选 GSQ 支持的最小 Qwen3 dense 模型，候选 Qwen3-0.6B；35B 只交付完整配置/脚本与资源需求，不本地执行，未测如实标注）；
  - 依赖：**允许联网 clone/安装 IST-DASLab/GSQ、RCO 及 Humming 相关依赖**（WSL 内隔离环境，记录 commit/版本；不改动 `/opt/vv` 已装包或改动前留快照）。
- **2026-12-20 第三次补充授权（NotifyUser 反馈）**：
  - 授权将 **vLLM 魔改版本**提交并推送到 `git@github.com:nbllt666/vllm-s.git`；
  - 授权将 **Strata（vendor/strata 完整源码 + 本地改动）**提交并推送到 `git@github.com:nbllt666/Strata-turbo-steel.git`（保留上游历史/remote，不强推覆盖他人提交）；
  - 硬约束：**Strata 仍然要一键安装**（`START-HERE.bat` / `setup.sh` / `docs/SOURCE_INSTALL.md` 一键安装路径不被破坏，需在新克隆验证）；
  - 推送前须检查无密钥/模型权重/大产物入库；推送结果（remote/分支/commit sha）如实记录，SSH/权限失败则标 blocked 并给出解除条件。

## What Changes

### A. 上一轮授权收尾（前置，T0）

- **ADDED（public/，s0601 授权）**：`public/schema/emotion_direction_catalog.schema.json`、`public/schema/motivation_dynamics.schema.json`、`public/schema/CHANGELOG.md`（MINOR 1.1.0）；更新 `public/BASELINE.json`；`tests/test_emotion171_schemas.py` 的 `DRAFTS` 路径改指 `public/schema/`；更新 `expand-emotion-directions-171` 锚点与验收矩阵（G-84 闭合）。
- **ADDED（行为层验收 pilot3）**：`data/reports/motivation_v2/behavior_prompts_v1.json`（30 条内部意图脑风格 prompt，生活/职场/社交各 10，去泄漏扫描）、`behavior_acceptance_pilot3.json/.md`、原始输出 `behavior_ab_raw_pilot3.json`、人工抽检盲评表 `behavior_spotcheck_pilot3.json`（人工回填）。
- **MODIFIED（vendor/strata，NFR-1 授权）**：共享 `src/steer/steer_tables.cpp`（`reset:467-477`、`replicate_to_device:885-914`，q36 与 q4lite 共用）及 `q36_engine.cu`/`q4_engine.cu` 调用方：方向表由 `[max_dirs][num_layers][hidden]` 改为按活跃层稀疏分配（预期 256 槽 × 1 层 × 2048 × 4 B = 2 MiB + 审计 4 MiB = 6 MiB ≤ 8 MiB）；q4lite 回归（编译/测试，若环境不可构建如实记录）；重建 `strata-q36`；`_vram_probe.py` 复测；更新 `vram_delta_emotion171.md/.json`；固定 prompt 贪心 token 与改前一致（验证 steering 语义不变）。
- **MODIFIED（上一轮锚点）**：`expand-emotion-directions-171/{tasks,checklist}.md`、`acceptance_emotion171_20261219.md/.json`、`current-note.md`、`.trae/documents/` 记录授权与收尾结果；**不得把未闭合项（106 词阶段 B、T7 106 方向真机、Qwen4 权重）写成完成**。

### B. seal4 KV 压缩接入 vendor 引擎（T1–T5）

- **ADDED（KV 金标准与工具，`build/seal4/` + `data/generated/seal4/`）**：
  - q36 引擎 opt-in 调试 dump（如 `STRATA_KV_DUMP_DIR` 环境变量或 `--kv-dump` 参数，默认关闭）导出真实 K/V（及可选 Q）到 `data/generated/seal4/kv_dump/<run>/`（含 manifest：模型 sha、prompt、seed、层、几何、kb 级 sha256）。
  - Python 参考实现与指标脚本：`build/seal4/kvseal_ref.py`、`build/seal4/sealkv_ref.py`、`build/seal4/metrics.py`（压缩率、重建 MSE/cosine、b_eff、attention 输出相对误差 mean/p95/max）、`build/seal4/gen_golden.py`。
  - 金标准语料：真实 KV（多 prompt、多层、多 head，固定长度 ≥128 tokens）+ 合成高斯源（校验 b_eff）。
- **ADDED（KVSeal 式无损页格式，引擎 `--kv seal4_lossless`）**：
  - 格式：每个 BF16 值编码为 `1-bit 符号 + 7-bit 尾数 + 4-bit 指数码`（12 bits/值，理论 1.33× vs BF16）；高频指数之外的稀有指数进入**每页独立的有界逃逸表**（存完整 BF16）；页头记录几何/层号/逃逸表/校验；**逐值 bit-exact 重建**。
  - 引擎集成：`--kv seal4_lossless` 写入压缩页并在注意力读取路径解压（raw 页与压缩页混合读取）；页满后 seal；pool 字节按压缩页格式计算；启动 banner 打印实际 KiB/token。
- **ADDED（SealKV 式 4-bit sealed-block trellis K4V4，引擎 `--kv seal4_q4`）**：
  - 帧结构：BF16 sink（默认 P=16）、BF16 recent window（默认 W=256）、中间 sealed blocks（默认 B=128，seal distance Δ 满足 `B < Δ ≤ W`）；块到齐后一次性编码。
  - 变换：RHT（复用 `fwht256`）→ **块均值减除 BMS**（每块每通道一个均值，fp16 存）→ per-token scale → CPTC trellis（`L=10`、4-bit 载荷）Viterbi 编码；码表为**固定、模型无关、版本化**的 2^10 项重建表（构建方法落盘记录；不复用离线标定数据）。
  - 元数据：codes + per-token scale（16 bits/value 级） + block mean（每块每通道 16 bits） + padding；banner 打印实际 KiB/token。
  - 引擎集成：`--kv seal4_q4` 走上述帧；attention 读取时把 trellis 码解到共享内存/寄存器再与 Q 点积（可先做解压到 FP16 暂存的一版，若性能可接受再评估融合）；未 seal 的块/sink/window 保持 FP16；不支持的组合（如 q4lite 目标、`head_dim≠256`、未知 `--kv` 值、seal4 参数非法等；q36 的 `--kv` 解析在 `q36_engine.cu:6055-6063`，`--kv-resident` 仅存在于通用引擎 `src/program/generate.cpp:4077`，不属于 q36 参数）启动时 fail-fast 并打印明确错误。
- **ADDED（CLI/启动校验）**：`--kv` 增加 `seal4_lossless`、`seal4_q4`（别名 `seal4-lossless` / `seal4-q4` 可接受）；可选 `--seal4-block B`、`--seal4-window W`、`--seal4-sink P`、`--seal4-mode`（若合并为单参数）；非法值/不支持组合（q4lite 目标、`head_dim≠256`、seal4 参数非法等）报错退出；**默认 `--kv fp16` 路径逐字节不变**。
- **MODIFIED（vendor 构建与留痕）**：修改前备份 `vendor/strata` 工作树（保留既有 6 文件改动）到 `engine_patch/backup_vendor_20261220/`，生成 `engine_patch/vendor_seal4_20261220.patch` 与 `VENDOR_CHANGES` 登记；重建 `build/engine/build-q36` 的 `strata-q36`；保留构建日志。
- **ADDED（验收报告）**：`data/reports/seal4/seal4_impl_report.md`（设计/算法/代码位置/测试/对照表/限制）+ `seal4_metrics.json`（逐模式读数）；对照 `fp16`（基线）、`seal4_lossless`、`seal4_q4`，另记录现有 `q4`（`--kv fp4`）作为参照（若时间允许）。

### C. ISTA GSQ-RCO 权重自动量化 + Humming 内核（vLLM 先行，T6–T8）

- **ADDED（自动量化流程，`build/weight_quant/`）**：
  - 在 WSL 隔离环境 clone `IST-DASLab/GSQ`、`IST-DASLab/RCO`（记录远端 URL、commit、安装日志；不破坏 `/opt/vv` 已装环境）；
  - 自动量化配置与脚本：小模型（GSQ 支持的最小 Qwen3 dense，候选 `Qwen3-0.6B`）的 GSQ 4-bit 配置（group size/码本/校准数据/超参按仓库默认或记录调整）+ RCO 位宽分配（如适用）；产出 assembled compressed-tensors checkpoint；
  - 35B 脚本就绪：为 `Qwen3.6-35B-A3B`（及本地已有 `Qwen3.6-35B-A3B-W4A16` 参照）生成完整 GSQ-RCO 配置与运行脚本、资源需求说明与校验清单，**本地不执行 35B GSQ 训练**（本机 2×RTX 3080 不可行；标 未测/待大卡）。
- **ADDED（反量化允许路径）**：自动量化权重允许通过**反量化到 bf16/fp16 的计算路径**运行（compressed-tensors 解包/dequant 后做 matmul，或 transformers dequant），用于无专用内核/对比参照场景；T7 在小模型上验证该路径与 BF16 基线的 logits/perplexity 差异并记录。
- **ADDED（Humming 内核路径，W4A16 / W4A8 / W4A4）**：
  - 用 GSQ 自带 `convert_to_humming.py` 把 compressed-tensors checkpoint 转成 Humming 原生布局（必要时 `--symmetric`），记录转换器输出与 `--verify-one` 单层对拍；
  - 通过 Humming 内核（Ant Group；**优先使用 GSQ 独立环境安装的 `humming-kernels`；若该环境未装，则只读使用 `/opt/vv` 已装 `humming-kernels 0.1.19`（改前记录版本快照、不修改已装包）**）对 **W4A16**（4-bit 权重 + BF16/FP16 激活）端到端跑通小模型并对比 BF16 基线与反量化路径；
  - **W4A8**（4-bit 权重 + 8-bit 激活）与 **W4A4**（4-bit 权重 + 4-bit 激活）按 Humming 支持矩阵选择具体激活格式（如 INT8/INT4/FP8/FP4）实现/调用；若 sm86 或当前 Humming 版本不支持某组合，如实记录 blocked/unsupported 原因与可回退方案（反量化路径或标注需 Hopper/Blackwell 等）；
  - 产出 `build/weight_quant/` 脚本与 `data/reports/weight_quant/` 报告/JSON（模型、commit、格式、指标、命令、日志）。
- **ADDED（vendor 后补登记）**：在报告/锚点中登记「vendor/strata 接受 GSQ 自动量化权重 + 反量化/Humming 类内核」的后续适配条件（vendor 为 GGUF C++ 引擎，不依赖 Humming，本轮不实现，仅登记为后补项）。

### D. 代码发布（vLLM 魔改 → `vllm-s`；Strata → `Strata-turbo-steel` 且一键安装保持）

- **ADDED（vLLM 魔改发布，`git@github.com:nbllt666/vllm-s.git`）**：
  - 盘点本地 vLLM 魔改清单（`/opt/vv` 已装 vLLM 0.34.0 + `cxs_residual_hook` 插件 + `cxs_repo_plugins.pth` + `vllm_gguf_plugin 0.0.5`（若属本项目魔改则纳入，若为第三方包则仅记录依赖）+ 本轮 GSQ/Humming 适配若需改 vLLM 的补丁），写成 manifest；
  - 以 vLLM 0.34.0 上游为基底（clone/tag/commit 记录），把本项目插件/补丁/改动作为清晰 commit 加入仓库，附 `INSTALL.md`（如何在 WSL 安装/加载插件、如何开启 Humming 后端）；
  - 推送到 `git@github.com:nbllt666/vllm-s.git`（记录远端/分支/commit sha；不强推覆盖未知历史；推送失败如实 blocked）。
- **ADDED（Strata 发布，`git@github.com:nbllt666/Strata-turbo-steel.git`）**：
  - 在 `vendor/strata` 中把全部本地改动（既有 6 文件 T1/T9a + 本轮 NFR-1 + seal4 引擎改动）整理为提交，保留上游 origin 与历史；新增远端 `turbo-steel` 指向 `git@github.com:nbllt666/Strata-turbo-steel.git` 并推送；记录 commit sha/分支；
  - **一键安装保持**：不得破坏 `START-HERE.bat`、`setup.sh`、`terminal/setup.py`、`docs/SOURCE_INSTALL.md` 等一键源码安装路径；新增 `--kv seal4_*`/NFR-1 改动须随正常构建生效且默认行为不变；注意 `START-HERE.bat:53-63` 调用 `terminal/setup.py --update` 会拉取最新代码（可能从 upstream/feed 覆盖 fork），T9 新克隆验证须说明该机制与边界（如禁用 update 或记录实测行为）；
  - **新克隆一键安装验证**：从推送后的远端克隆到临时目录，按一键安装路径（或其非交互等价步骤）构建/启动引擎（可复用本地模型路径以避免下载大模型；若需联网下载且不可行，如实记录未验证边界），保证 `strata-q36` 可构建且 `--help`/最小冒烟正常；记录命令、日志与结论。
- **ADDED（发布证据与锚点）**：报告/JSON 记录两个远端 URL、分支、commit sha、推送结果、克隆验证日志；`current-note.md`/`.trae/documents/` 同步；若任一推送/克隆验证失败，如实标 blocked 并写 Unblock Condition（如仓库创建/SSH 权限/网络）。

## Impact

- **Affected specs**：
  - `expand-emotion-directions-171`（授权收尾：s0601、行为层 pilot3、NFR-1、其余处置）；
  - `implement-steer-injection-qwen35a3b` / `build-standalone-inference-service`（vendor q36 引擎 KV 路径与启动 banner，仅新增 opt-in 模式，默认不变）。
- **Affected code / assets**：
  - `public/schema/{emotion_direction_catalog,motivation_dynamics}.schema.json`、`public/schema/CHANGELOG.md`、`public/BASELINE.json`（仅 s0601 授权项）；
  - `tests/test_emotion171_schemas.py`；
  - `vendor/strata/engine/src/steer/steer_tables.cpp`（NFR-1 稀疏分配，q36/q4lite 共用）、`src/qwen35/q36_engine.cu`（KV 枚举/解析/pool/store/read、调试 dump、seal4 接线）、`src/q4lite/q4_engine.cu`（NFR-1 兼容回归）、`engine/cmake/strata_gpu_engine.cmake`（显式源列表约 :581，T4 统一登记新 `.cu`）、`include/strata/kernels/kv_seal4_*.hpp`、`src/qwen35/q36_seal4_*.cu`、`src/qwen35/q36_seal4_test.cpp`（新建）；
  - `build/seal4/`（参考实现、金标准与指标脚本）、`data/generated/seal4/`（KV dump 与语料）、`data/reports/seal4/`（报告）、`data/reports/motivation_v2/`（行为层 pilot3、NFR-1 复测、上一轮锚点）；
  - `.trae/specs/expand-emotion-directions-171/`、`current-note.md`、`.trae/documents/20261220_*.md`；
  - 权重自动量化：`build/weight_quant/`（GSQ/RCO 配置、运行脚本、转换/评测脚本、manifest）、`data/reports/weight_quant/`（报告与 JSON）、WSL 隔离环境（clone `IST-DASLab/GSQ`、`IST-DASLab/RCO` 到 `/root/quant/` 或 `build/weight_quant/vendor_src/`，记录 commit；不修改 `/opt/vv` 已装包）；
  - 代码发布：`git@github.com:nbllt666/vllm-s.git`（vLLM 0.34.0 基底 + 本项目插件/补丁 + `INSTALL.md`）、`git@github.com:nbllt666/Strata-turbo-steel.git`（`vendor/strata` 完整源码 + 本地改动；保留 `START-HERE.bat`/`setup.sh`/`docs/SOURCE_INSTALL.md` 一键安装）、`build/release/`（发布清单/验证脚本）、`data/reports/release/release_manifest.json`（remote/branch/commit/push/克隆验证记录）。
- **Affected contracts**：仅 s0601 授权的新增 schema + CHANGELOG + BASELINE 更新；seal4 与权重自动量化仅新增 CLI 选项/引擎参数/离线脚本，不改 `public/` 冻结 schema（若后续需要配置契约化，另走 s0601 授权）。
- **数据/算力边界**：GPU 2×RTX 3080（sm86，20 GB）；WSL Ubuntu-24.04；模型 `Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`（seal4 引擎验证）；小模型（候选 `Qwen3-0.6B`，GSQ 支持的最小 Qwen3 dense，需联网下载并记录 revision/sha）用于 GSQ 端到端；**35B GSQ 训练本地不执行**（需 4×H200 级）；不改 CX-O 仓库；允许联网 clone/安装 GSQ/RCO 与 Humming 相关依赖（用户 2026-12-20 授权，记录版本/commit）。

## ADDED Requirements

### Requirement: R-1 上一轮授权收尾（前置）

系统 SHALL 在开始 seal4 实现前，按 2026-12-20 人类授权完成 `expand-emotion-directions-171` 的可闭合项收尾，并对其余阻塞显式交接：
- s0601：仅新增 3 个文件到 `public/`（2 schema + CHANGELOG）并更新 `BASELINE.json`；`check_public_contracts.py` PASS；`tests/test_emotion171_schemas.py` 改验 public；既有 24 受控文件不变；
- 行为层 pilot3：按默认协议（30 prompt、R_base=3、R_inj=2、c=0.3、3 词、同引擎归零盲评、人工抽检表）产出报告，`pass` 结论如实；不自动 promote 任何方向；
- NFR-1：vendor 方向表按活跃层稀疏分配后重建，`_vram_probe.py` 复测显存增量 **≤8 MiB**（对应原始 NFR 的 ≤8 MB 门槛；按 1 MiB=1.048576 MB 取更保守的 8 MiB，报告统一用 MiB，见 NFR-1），并以固定 prompt 贪心 token 一致证明 steering 语义不变；
- 其余：B4/B6/B7/B9 按建议登记/保持 blocked；锚点三段交接更新。

#### Scenario: s0601 契约落盘成功
- **WHEN** 授权后执行 T0.1 并运行 `python tools/check_public_contracts.py`
- **THEN** 输出 PASS，`public/BASELINE.json` 含新增 3 文件 SHA256，既有 24 文件 SHA256 未变，`tests/test_emotion171_schemas.py` 全部通过

#### Scenario: NFR-1 达标或不达标如实记录
- **WHEN** 改 vendor 方向表分配并重建 `strata-q36` 后执行 `python build/motivation_v2/emotion171/_vram_probe.py`
- **THEN** 若 256 槽相对无 steer 的显存增量 ≤8 MiB（原始 NFR ≤8 MB，按更保守的 8 MiB）→ 记录实测值与 pass；若仍 >8 MiB → 记录实测值与 fail/blocked，不得修改口径冒充通过

### Requirement: R-2 默认路径不变与新特性 opt-in

vendor q36 引擎的默认 `--kv fp16`（及既有 `fp32/int8/q4`）路径 MUST 保持与改动前逐字节/逐 token 一致；seal4 两种模式 MUST 为显式 opt-in，未指定时不得改变任何计算/分配/输出。

#### Scenario: 默认路径回归
- **WHEN** 用相同固定 prompt、`seed=0`、`temperature=0` 在改前/改后二进制分别运行 `--kv fp16`
- **THEN** 输出的 token id 序列完全一致，启动 banner 的 KV 字节/容量不变（允许新增 opt-in 说明行）

### Requirement: R-3 KV 金标准与指标

系统 SHALL 提供真实 KV 金标准采集与可复算指标：
- 采集：q36 引擎 opt-in dump 导出所选层的原始 K/V（BF16/FP32 等价精度）与 Q/几何；manifest 记录模型、prompt、层、shape、sha256；
- 指标（定义固定于 `build/seal4/metrics.py`）：
  - 压缩率 `compression_ratio = bytes_bf16_per_token / bytes_seal4_per_token`（K+V 合计，含全部元数据）；
  - 重建 `MSE / cosine`（K、V 分开）与 `b_eff = -0.5·log2(MSE_unit_var)`（标准正态源）；
  - 注意力输出误差 `rel_err = ||softmax(QK^T/√D)V − softmax(QK̂^T/√D)V̂||₂ / ||softmax(QK^T/√D)V||₂`（fp32 参考），统计 mean / p95 / max（按层/head 汇总）。

#### Scenario: 指标可复算
- **WHEN** 对同一 dump 重复运行指标脚本
- **THEN** 输出 JSON 数值逐位一致（固定输入/实现），包含全部三个指标与样本计数

### Requirement: R-4 KVSeal 式无损页格式（`--kv seal4_lossless`）

系统 SHALL 实现 KVSeal 式无损页压缩：BF16 KV 的每个值编码为 1-bit 符号 + 7-bit 尾数 + 4-bit 指数码，稀有指数经每页独立的有界逃逸表存储；页可独立 bit-exact 重建；解码结果与原始 BF16 逐 bit 相同。

#### Scenario: 无损与压缩率
- **WHEN** 对金标准真实 KV 与随机 BF16 数据执行 `seal4_lossless` 编解码
- **THEN** 真实 KV 与随机 BF16 均重建逐 bit 一致（100%）；真实 KV 上实测压缩率（目标 ≥1.20×，论文摘要参考 ~1.3×）并写入报告；随机 BF16 不设压缩率下限（逃逸膨胀如实记录）；不存在跨页依赖

### Requirement: R-5 SealKV 式 K4V4 量化（`--kv seal4_q4`）

系统 SHALL 实现 SealKV 式 4-bit sealed-block trellis KV 量化：帧 = BF16 sink(P) + BF16 recent window(W) + sealed blocks(B)；块到齐后执行 RHT → BMS（每块每通道均值）→ per-token scale → CPTC `L=10` 4-bit trellis 编码（固定、模型无关、版本化码表）；不依赖离线标定数据。

#### Scenario: 算法参考实现与引擎实现一致
- **WHEN** 同一输入分别经 Python 参考实现与 CUDA 实现编解码
- **THEN** 解码输出在容差（如 fp16 舍入级）内一致；在标准正态源上测得 b_eff（如实记录，论文 K4V4 L=10 参考 3.79）；真实 KV 上输出重建 MSE/cosine 与 attention 误差

#### Scenario: 帧与元数据
- **WHEN** 上下文长度增长到超过 W+B
- **THEN** 已完成块被 seal 为 4-bit 码，sink 与 recent window 保持 FP16，未完成尾部保持 FP16；banner/日志报告实际 KiB/token 与有符号整数无溢出

### Requirement: R-6 引擎接入与启动校验

`strata-q36` SHALL 接受 `--kv seal4_lossless` 与 `--kv seal4_q4`（可选别名 `seal4-lossless`/`seal4-q4`），完成 KV 池分配、写入、读取/注意力解码与启动 banner 报告；对不支持组合（如未知 `--kv` 值、`head_dim≠256`、q4lite 目标未支持、seal4 参数非法等；q36 无 `--kv-resident` 参数，该参数仅在通用引擎 `src/program/generate.cpp:4077`）MUST 在 READY 前 fail-fast 并打印明确错误；`--kv` 缺省仍为 `fp32`（既有默认）。

#### Scenario: 真机 READY 与生成
- **WHEN** 以 `strata-q36 --serve` 分别使用 `--kv seal4_lossless` 与 `--kv seal4_q4` 启动并发送固定 greedy 请求
- **THEN** 引擎 READY，banner 给出实际 KV KiB/token 与容量；生成完成且无 NaN/乱码（仅冒烟，不作效果结论）

### Requirement: R-7 对照验收与报告

系统 SHALL 在同一模型、同一 prompt 集、`seed=0`/`temperature=0` 下，对 `fp16`（基线）、`seal4_lossless`、`seal4_q4` 产出对照读数：压缩率、重建 MSE/cosine、attention 输出误差（mean/p95/max），并可选记录 `q4`（`--kv fp4`）参照；生成吞吐/tokens/s 仅作诊断列示，不作硬闸门；报告须区分「已验证/仅诊断/未测」并写明硬件/模型/层/上下文限制。

#### Scenario: 报告落盘
- **WHEN** T5 完成
- **THEN** `data/reports/seal4/seal4_impl_report.md` 与 `seal4_metrics.json` 存在，含逐模式对照表、代码/命令/日志路径与限制；未达目标项如实标 fail/blocked

### Requirement: R-8 ISTA GSQ-RCO 权重自动量化（vLLM 先行；小模型端到端 + 35B 脚本）

系统 SHALL 在 WSL 隔离环境接入 IST-DASLab 的 GSQ + RCO 自动量化流程（允许联网 clone/安装，记录 URL/commit/版本；不破坏 `/opt/vv`）：
- 对 GSQ 支持的最小 Qwen3 dense 小模型（候选 `Qwen3-0.6B`，以 T6 核实为准）执行 **4-bit（含分组 scale）自动量化**（GSQ，必要时结合 RCO 位宽分配），产出 assembled compressed-tensors checkpoint；
- 交付 `Qwen3.6-35B-A3B` 的完整 GSQ-RCO 配置/脚本/资源需求说明（**本地不执行 35B 训练**，标未测）；
- 记录量化配置、校准数据、命令、日志、checkpoint 路径与 sha256。

#### Scenario: 小模型 GSQ 量化产出
- **WHEN** 在 WSL 隔离环境执行 GSQ 小模型 4-bit 自动量化
- **THEN** 产出可加载的 assembled compressed-tensors checkpoint 与运行日志；配置/commit/命令落盘；若环境/依赖失败，如实记录错误与未完成状态

### Requirement: R-9 自动量化权重的反量化计算路径

系统 SHALL **允许自动量化权重使用反量化路径**运行（dequantize → bf16/fp16 matmul，compressed-tensors 解包或等价实现），并在小模型上验证：记录与 BF16 基线的 logits/困惑度差异、显存/耗时（诊断），作为无专用内核或对照时的合法路径；不得因允许反量化而声称「量化无损」。

#### Scenario: 反量化路径验证
- **WHEN** 用反量化路径加载 GSQ 小模型 checkpoint 并在固定 prompt 集上推理
- **THEN** 输出有限（无 NaN/Inf），与 BF16 基线的 logits MSE/余弦与困惑度（如可测）落盘；差异如实报告

### Requirement: R-10 Humming 内核路径（W4A16 / W4A8 / W4A4）

系统 SHALL 使用蚂蚁 Humming 内核（Ant Group + vLLM 社区）支持自动量化权重的三种精度组合：**W4A16、W4A8、W4A4**（4-bit 权重，激活 16/8/4-bit；具体激活格式按 Humming 支持矩阵与本机 sm86 实测选择并记录）：
- 用 GSQ `convert_to_humming.py` 将 compressed-tensors checkpoint 转为 Humming 原生布局（记录转换输出与 `--verify-one` 单层对拍误差）；
- 在小模型上通过 Humming 内核完成 W4A16 端到端推理并与 BF16/反量化路径对比 logits/困惑度；对 W4A8、W4A4 同样尝试并记录结果；
- 某组合若在本机/当前 Humming 版本不受支持（如 sm86 缺原生 FP4 张量核或激活量化方案不可用），如实标 blocked/unsupported 并写明原因、回退路径与所需硬件，不得伪造通过；
- 记录 `humming-kernels` 版本、内核 JIT 日志、命令与数值读数。
- **vendor 后补**：报告登记「vendor/strata 接受 GSQ 自动量化权重 + 反量化/同类内核」的适配条件（本轮不实现）。

#### Scenario: Humming 内核跑通 W4A16
- **WHEN** 转换小模型 GSQ checkpoint 并经 Humming 内核推理
- **THEN** 单层 `--verify-one` 与反量化参考在记录容差内一致；端到端输出有限；logits/困惑度相对 BF16 基线的差异落盘

### Requirement: R-11 vLLM 魔改版本发布（`vllm-s`）

系统 SHALL 将本项目对 vLLM 的魔改（本地 `/opt/vv` 的插件/补丁/配置改动清单，含 `cxs_residual_hook`、`.pth` 注入、`vllm_gguf_plugin` 归属核查，以及本轮 GSQ/Humming 若涉及 vLLM 的适配改动）整理为可复现的 git 仓库内容，并以 vLLM 0.34.0 上游为基底提交（记录上游 tag/commit），附安装说明；推送到 `git@github.com:nbllt666/vllm-s.git` 并记录远端/分支/commit sha。推送前检查无密钥/大模型权重入库；失败/权限不足如实标 blocked，不伪造成功。

#### Scenario: vllm-s 推送可核验
- **WHEN** T9（代码发布）完成 vLLM 魔改盘点、提交与推送
- **THEN** 远端仓库可列出对应 commit；manifest 与本地魔改项一一对应（或标注差异）；`git ls-remote`/推送日志落盘；未改上游历史或强推无记录

### Requirement: R-12 Strata 发布（`Strata-turbo-steel`）与一键安装保持

系统 SHALL 将 `vendor/strata` 的本地改动（既有 6 文件 T1/T9a + NFR-1 + seal4 引擎改动）整理为提交，保留上游 `origin` 与历史，推送至 `git@github.com:nbllt666/Strata-turbo-steel.git`；并 MUST 保持 Strata 的**一键安装**可用（`START-HERE.bat` / `setup.sh` / `docs/SOURCE_INSTALL.md` 路径不被破坏），在推送后的新克隆上验证构建/启动最小冒烟（模型可复用本地路径，避免强制大下载；若受网络限制如实记录未验证边界）。

#### Scenario: 新克隆一键安装构建成功
- **WHEN** 从 `Strata-turbo-steel` 远端新克隆到临时目录并按一键安装路径（或非交互等价步骤）构建
- **THEN** 一键安装脚本存在且未被破坏；`strata-q36` 可构建并 `--help`/最小冒烟正常（或如实记录受限环境与未验证项）；日志与 commit sha 落盘

### Requirement: R-13 合规与证据链

所有修改 MUST 留痕：`vendor/strata` 改前备份 + patch 文件 + 构建日志；`public/` 仅改授权项并有授权记录；每个任务闭合附实体产物（测试日志/JSON/报告/审计/命令输出）与三段交接；GN-004 审查在 Spec 阶段与交付前各执行一次；不得伪造通过或把诊断写成效果验证。

#### Scenario: 阶段审查与总交付终审
- **WHEN** T5（seal4 阶段）或 T10（总交付）完成并发起对应 GN-004 审查
- **THEN** 无阻断/无 SOFT_BLOCK（或按 rules-0 处置完毕），锚点 `tasks.md/checklist.md/current-note.md/.trae/documents` 均为最新

## MODIFIED Requirements

### Requirement: NFR-1 显存增量 ≤8 MB（上一轮）

原 `expand-emotion-directions-171` NFR-1「256×2048×4B≈2 MB 方向表常驻；显存增量 ≤8 MB」的实测口径由 `vram_delta_emotion171.md` 修正为「引擎加载 256 槽方向表相对无 steer 的整卡显存增量」。本轮授权改 vendor 为**按活跃层稀疏分配方向表**（位于共享 `src/steer/steer_tables.cpp`，q36 与 q4lite 共用；q4lite 需回归编译/测试）后重测；单位统一：目标 **≤8 MiB**（原始 NFR 写作 ≤8 MB；按 1 MiB=1.048576 MB 取更保守门槛，报告统一用 MiB），达标才可把 `checklist.md` B 段第 19 行勾选，否则仍标 fail/blocked。

### Requirement: 上一轮 T9 验收矩阵与状态

`acceptance_emotion171_20261219.md/.json` 的 AC 矩阵、阻塞清单与 `expand-emotion-directions-171/tasks.md` 的 T5/T7/T9 状态 MUST 按 T0 实际证据更新：G-84（s0601）可勾选；B 显存项按 NFR-1 复测结果勾选/保持 fail；B1 行为层 pilot3 结果如实回填但**不自动 promote 方向**（106 词阶段 B 仍按 Q5-D 待人类裁决）；B2/B4/B6/B7/B9 的 blocked/partial 状态不得删除或伪装完成。

## REMOVED Requirements

（无）

## AC 验收判据（逐项 rule/rubric，供 T5 与 GN-004 核验）

### AC-1：授权收尾（rule）
- **Given** 2026-12-20 人类授权记录与上一轮阻塞清单。
- **When** T0 完成。
- **Then** s0601 3 文件落盘且基线 PASS；行为 pilot3 报告存在且 `pass` 如实；NFR-1 复测读数存在（pass/fail 与读数一致）；其余项按建议登记/保持 blocked；锚点同步。
- **Pass Condition**：四类产物齐备且无伪造；任一未达成须如实标 blocked/fail。
- **Evidence**：`check_public_contracts` 日志、`behavior_acceptance_pilot3.json/.md`、`vram_delta_emotion171` 更新、`acceptance_emotion171_20261219` 更新、`.trae/documents/`。

### AC-2：默认路径不变（rule）
- **Given** 改前/改后 `strata-q36` 二进制。
- **When** 同一固定 prompt + `seed=0` + `--kv fp16`。
- **Then** token 序列一致；banner 既有 KV 数值不变。
- **Pass Condition**：逐 token 相等（0 差异）；否则 fail。
- **Evidence**：改前后输出日志、对比脚本。

### AC-3：金标准与指标可复算（rule）
- **Given** `data/generated/seal4/kv_dump/` 与 `build/seal4/metrics.py`。
- **When** 运行指标脚本。
- **Then** 输出含压缩率、MSE/cosine、attention 误差 mean/p95/max 与 manifest sha256；复跑一致。
- **Pass Condition**：manifest 完整、指标可复算。

### AC-4：KVSeal 式无损（rule）
- **Given** 真实 KV + 随机 BF16。
- **When** `seal4_lossless` 编解码（参考与 CUDA 实现）。
- **Then** 真实 KV 与随机 BF16 均 100% bit-exact；真实 KV 上实测压缩率（目标 ≥1.20×；随机 BF16 不设下限，如实记录）；页独立。
- **Pass Condition**：bit-exact 100% 且真实 KV 压缩率实测记录；未达目标如实报告。

### AC-5：SealKV 式 K4V4（rule）
- **Given** 标准正态源 + 真实 KV。
- **When** `seal4_q4` 编解码（参考与 CUDA 实现）。
- **Then** 实现 RHT/BMS/per-token scale/CPTC L=10/固定码表；标准正态 b_eff 实测；真实 KV 重建与 attention 误差记录；参考/引擎一致。
- **Pass Condition**：算法组件齐全且读数落盘（初版目标参考：b_eff ≥3.5、真实 KV 重建 cosine ≥0.98、attention 相对误差 mean ≤0.10 / p95 ≤0.25；未达如实标 fail 并分析）。

### AC-6：引擎接入（rule）
- **Given** `strata-q36 --serve`。
- **When** 分别以 `--kv seal4_lossless`、`--kv seal4_q4` 启动并生成。
- **Then** READY、banner 报 KiB/token 与容量、生成完成无 NaN/乱码；非法值/不支持组合 fail-fast。
- **Pass Condition**：两模式真机冒烟通过 + 错误路径测试通过。

### AC-7：对照验收（rubric）
- **Given** 同模型/同 prompt 集/同 seed。
- **When** 比较 fp16 / seal4_lossless / seal4_q4（+可选 q4）。
- **Then** 报告含逐模式压缩率、重建、attention 误差对照表、吞吐诊断列、限制声明与三段交付说明；无「效果验证」越权表述。
- **Pass Condition**：报告与 JSON 完整、数字可追溯；未测项显式标注。

### AC-8：合规与证据链（rule）
- **Given** 全部改动与产物。
- **When** 交付前检查。
- **Then** vendor 备份 + patch + 构建日志存在；public 仅授权项；锚点三段交接完整；GN-004 终审完成并无阻断。
- **Pass Condition**：规则逐项满足。

### AC-9：范围边界（rule）
- **Given** 本 spec 范围。
- **When** 检查 diff。
- **Then** 不改 CX-O；不改 `public/` 授权外文件；不删除既有文件/证据；不伪造论文级数字；不自动 promote 106 方向。
- **Pass Condition**：diff 范围与授权一致。

### AC-10：证据质量 rubric（rubric）
- 交付前由 GN-004 对证据链（报告/JSON/日志/测试/锚点一致性/诚实性）按 1–5 评分。
- **Pass Condition**：≥4/5 且附逐项理由；否则修复后复审。

### AC-11：ISTA GSQ-RCO 自动量化（rule）
- **Given** WSL 隔离环境、clone 的 GSQ/RCO commit、小模型（候选 `Qwen3-0.6B`）与 35B 配置脚本。
- **When** 执行 T7 的 GSQ 4-bit 自动量化（必要时 RCO 分配）。
- **Then** 小模型产出 assembled compressed-tensors checkpoint（manifest：commit/配置/校准数据/命令/日志/sha256）；35B 配置与脚本就绪并标注「未执行」（资源需求 4×H200 级）。
- **Pass Condition**：checkpoint 可加载且产物齐备；失败/未执行如实标注；不伪造模型/数字。

### AC-12：反量化允许路径（rule）
- **Given** GSQ 小模型 checkpoint 与 BF16 基线。
- **When** 走反量化（dequantize → bf16/fp16 matmul）路径推理固定 prompt 集。
- **Then** 输出有限无 NaN/Inf；logits MSE/余弦（可加困惑度）与 BF16 基线的差异落盘；显存/耗时仅诊断。
- **Pass Condition**：读数存在且可复算；不宣称「无损」超出实测。

### AC-13：Humming 内核 W4A16 / W4A8 / W4A4（rule / rubric）
- **Given** Humming 内核（优先 GSQ 独立环境安装版本；回退只读使用 `/opt/vv` 已装 `0.1.19`，改前记录版本快照且不修改已装包）、转换后的 Humming 布局 checkpoint。
- **When** 跑 `convert_to_humming.py`（含 `--verify-one`）并在小模型上执行 W4A16/W4A8/W4A4 推理。
- **Then** W4A16 端到端跑通并记录 logits/困惑度对比；W4A8、W4A4 各自给出实测指标或 blocked/unsupported 原因（含 sm86/格式支持限制与回退路径）；记录内核版本/JIT 日志/命令。
- **Pass Condition**：W4A16 验证完成（或如实 fail）；W4A8/W4A4 各为 pass 或带证据的 blocked；证据链完整。

### AC-14：vllm-s 发布（rule）
- **Given** 本地 vLLM 魔改清单、vLLM 0.34.0 上游基底、SSH 推送授权。
- **When** T9（代码发布）整理提交并推送 `git@github.com:nbllt666/vllm-s.git`。
- **Then** 远端存在对应 commit 与安装说明；本地魔改项与仓库内容可逐项对应；无密钥/大权重入库；推送日志/`ls-remote` 输出落盘。
- **Pass Condition**：推送成功且可核验；失败则如实 blocked（写明权限/网络/仓库不存在原因），不伪造。

### AC-15：Strata-turbo-steel 发布 + 一键安装（rule）
- **Given** `vendor/strata` 本地改动（既有 6 文件 + NFR-1 + seal4）与远端 `git@github.com:nbllt666/Strata-turbo-steel.git`。
- **When** T9（代码发布）提交推送并从远端新克隆执行一键安装构建验证。
- **Then** 远端 commit 含全部本地改动且保留上游历史；`START-HERE.bat`/`setup.sh`/`SOURCE_INSTALL.md` 完整；新克隆构建 `strata-q36` 成功并通过最小冒烟（或如实记录环境限制）；日志/commit sha 落盘。
- **Pass Condition**：推送成功 + 新克隆一键安装验证通过（或明确未验证边界与原因，不伪造）。

## NFR（非功能约束）

1. **默认路径不变**（见 R-2）。
2. **免标定**：seal4 两模式的码表/格式固定、不读取任何外部标定语料；若实现需要针对本模型调参，必须在报告中显式说明并作为偏差。
3. **可回退**：任何 vendor 改动可通过备份/patch 回退到改前状态（保留既有 6 文件改动与 T1/T9a 能力）。
4. **资源限制**：仅使用 2×RTX 3080（sm86 20 GB）与本地模型；避免与正在运行的服务/任务冲突（引擎占用前先查 `nvidia-smi`）。
5. **输出诚实**：未测/不可判定/失败不得写成通过；吞吐、生成质量只作诊断不冒充效果验证。
6. **权重自动量化边界**：GSQ/RCO 在本机仅跑小模型端到端；35B 仅脚本就绪（需 4×H200 级，本地不执行）；WSL 隔离环境/venv 与 `/opt/vv` 已装包互不破坏（改前记录版本，必要时可回退）；联网仅用于 clone 仓库、安装依赖、下载小模型/校准评测数据，记录 URL/commit/revision/sha256。
7. **Humming 内核边界**：优先使用 GSQ 独立环境安装的 `humming-kernels`；若未装则只读使用 `/opt/vv` 已装 `0.1.19`（改前记录版本快照，不修改已装包）；W4A8/W4A4 具体激活格式由 T6/T8 按支持矩阵选定并写入报告；不支持的组合如实标 blocked。
8. **代码发布约束**：推送前 `git status` 检查无密钥/模型权重/大产物；保留上游 remote 与历史，不强推覆盖未知提交；推送与克隆验证日志落盘；SSH/网络不可用如实 blocked，不伪造远端结果。
9. **一键安装保持**：Strata 改动不得破坏 `START-HERE.bat`/`setup.sh`/`terminal/setup.py`/`docs/SOURCE_INSTALL.md` 一键源码安装路径；`--kv seal4_*` 等新特性默认关闭、不改变默认安装/构建流程；注意 `START-HERE.bat:53-63` 的 `terminal/setup.py --update` 可能从 upstream/feed 拉取覆盖 fork 代码，T9 需记录该行为/边界；新克隆验证可用本地已下载模型路径以避免强制大下载（需如实注明）。

## 风险与未决项

1. **CPTC 码表复现风险**：论文未在摘要/正文片段给出 2^10 重建表生成细节；实现需采用明确、固定、可复现的构造（如基于标准正态源的最优标量/Trellis 码表训练并落盘），实测 b_eff 可能低于论文 3.79；须如实报告偏差。
2. **q36 引擎 KV 布局耦合**：q36 KV 为**每会话连续 `[kvh][ctx][HD]` 布局（`q36_engine.cu:2297-2305,844-846`，非 paged）**、混合 linear_attn/QSA 层、attention kernel 有 fp32/fp16/int8/q4 分支；seal4 的块/页需沿 token 位置在连续池内划分并与步进/QSA 读取路径对齐，T1 必须先出布局设计文档，再决定 `B/W/P` 默认值与是否仅支持 q36（q4lite 暂不支持并 fail-fast）。另：新 `.cu` 必须登记到 `engine/cmake/strata_gpu_engine.cmake` 的显式源列表（约 :581，属既有 6 改动文件之一），由 T4 统一登记，T2/T3 不并发改该文件。
3. **性能未作闸门**：本机 sm86 上 trellis 编解码/解压开销可能抵消带宽收益；首期只验收正确性/压缩率/注意力误差，吞吐仅诊断；若后续要求加速需另立优化轮。
4. **行为层人工抽检**：Q4-A 要求人工抽检 ≥10%；若人类未回填盲评表，报告标 `human_spot_check=pending`，不得宣称完全满足 Q4-A，T5 106 词仍保持 draft。
5. **上一轮不可完全闭合项**：B1 阶段 B、B2、B4 等按 Q5-D/建议保持 blocked；「上一轮闭合」指**已授权可闭合项闭合**，不是所有历史阻塞清零。
6. **资源切换**：T0.2 行为验收使用 GPU 上的 `strata-q36`，T0.3 需重建二进制；必须先完成 T0.2 再重建，避免运行中覆盖二进制。权重自动量化（T6–T8）与 seal4 GPU 任务需协调 GPU 占用（小模型约数 GB；运行前查 `nvidia-smi`）。
7. **GSQ 环境/兼容风险**：GSQ 用 uv/独立 venv（torch、vllm、lm-eval、flash-attn）在 2×3080/WSL 可能安装失败或耗时；失败如实记录；必要时仅取其核心量化模块/脚本并记录偏差（不假装端到端已跑）。
8. **sm86 与 Humming 组合支持风险**：W4A8/W4A4 的激活格式可能受 sm86/当前 `humming-kernels` 支持矩阵限制（如 FP4 原生长坂）；按实测/支持矩阵记录 pass 或 blocked，不伪造。
9. **小模型/数据获取风险**：需联网下载 Qwen3 小模型（候选 0.6B）与校准/评测数据；记录 revision/sha；若不可达或不支持，T6 先请示是否改用本地可用小模型，不得静默换模型。
10. **远端推送/权限风险**：`git@github.com:nbllt666/vllm-s.git` 与 `Strata-turbo-steel.git` 可能尚未创建、SSH key 未加入 GitHub、或网络受限；推送失败如实 blocked 并记录 `git ls-remote`/SSH 诊断（不输出私钥）；不通过 force-push 覆盖未知历史。
11. **vLLM 魔改盘点不完整风险**：`/opt/vv` 为 wheel 安装而非源码树，本地修改可能散落在插件/pth/第三方包；T9（代码发布）必须先做完整清单并标注哪些属本项目魔改、哪些是第三方依赖（如 `vllm_gguf_plugin` 来源需核实），不能遗漏或误把第三方包当自研改动。一键安装验证若需重建 vLLM 源码（编译重）可只验证插件加载与安装说明，并如实标注未重新编译的边界。

## Open Questions 补充（权重自动量化）

- 若 `Qwen3-0.6B` 不可下载或不被 GSQ wrapper 支持，是否允许改用本地其它可用小模型（需人类确认）？
- W4A8 / W4A4 的激活量化具体格式（INT8/FP8、INT4/FP4、per-token/per-tensor）由 T6/T8 按 Humming 支持矩阵选定并在报告写明；如人类有指定请在批准时说明。

## Open Questions

1. seal4 是否只做 `K4V4`，还是同时提供 `K4V2/K2V2` 档？（本 spec 首版只做 `K4V4`；其他档留待后续）
2. `--kv seal4_*` 是否需要与通用引擎的 `--kv-resident`（`src/program/generate.cpp:4077`；q36 引擎无此参数）组合支持？（本 spec 首版仅支持 q36 且不支持该参数，如需要请另行裁决）
3. 人工抽检表回填时间与抽检人（当前按「生成盲评表 → 人类回填」流程）。

## Handoff State

- **工程过程**：读取 `current-note.md`、上一轮 T9 验收矩阵/阻塞清单、`s0601_emotion171_readiness.md`、`behavior_acceptance_protocol_proposal.md`、`vram_delta_emotion171.md`、`t7_inject.py`/`t7_behavior_ab.py`；只读核查 `vendor/strata` q36 KV 实现（`q36_engine.cu` KV 枚举/计费/解析、`kv_q4.hpp`）与既有未提交改动；检索并核实 SealKV（arXiv:2612.02036v1）与 KVSeal（arXiv:2611.40469）要点；通过 AskUserQuestion 获得 2026-12-20 授权与四项口径；编写本 spec / `tasks.md` / `checklist.md`；随后用户反馈追加 ISTA GSQ-RCO 权重自动量化（允许反量化、W4A16/W4A8/W4A4、使用蚂蚁 Humming 内核），第二次 AskUserQuestion 确认落点（vLLM 先行 + vendor 后补）、精度组合（W4A16/W4A8/W4A4）、验证规模（小模型端到端 + 35B 脚本）、网络授权（允许 clone/安装），检索 GSQ README/RCO/Humming 博客并实测 `/opt/vv` 已装 `humming-kernels 0.1.19`，同步扩写三件套（工作流 C：T6–T9）；用户在 NotifyUser 再次反馈：vLLM 魔改版本推送 `git@github.com:nbllt666/vllm-s.git`、Strata 推送 `git@github.com:nbllt666/Strata-turbo-steel.git` 且 Strata 仍需一键安装 → 只读核查 `/opt/vv`（wheel 安装 vLLM 0.34.0 + 插件 + `vllm_gguf_plugin 0.0.5` + `.pth`）、`vendor/strata`（origin Niko1221/Strata、HEAD 8ff2e7b34、6 未提交文件、`START-HERE.bat`/`setup.sh`/`docs/SOURCE_INSTALL.md`）与 `~/.ssh` 存在，补写工作流 D（T9 代码发布与一键安装验证、T10 总交付、R-11/12/13、AC-14/15、NFR 8/9、风险 10/11）→ GN-004 Spec 第三次审查 `95625f4d-56f3-4468-9a15-5df9c134a88a`：警示放行（W1–W5 已修：依赖图去重、`terminal/setup.py` 修正与 `--update` 覆盖 fork 机制标注、vllm-s 上游许可/派生说明、`build/release/` 脚本与 T10 证据路径补齐）→ 人类已批准（NotifyUser completed + AskUserQuestion 授权）→ 2026-12-20 实现阶段 T0：T0.1 s0601（`bf91c532`，public 3 新文件 + BASELINE 27 文件 PASS + 34 passed）‖ T0.2 pilot3（`bb709745`，30 prompt、名义 540/实际 542 GEN、pass=false、accepted=[]、抽检表 36 条 pending）→ T0.3 NFR-1（`46b76efe`，活跃层稀疏分配、重建、token 一致、显存 A→C +6 MiB pass）→ T0.4 锚点/验收矩阵/`current-note.md` 更新 → GN-004 T0 阶段初审 `3fa806fa-5d9f-4aef-9701-5a8b34c53e95` 阻断（B1/B2 治理状态闭合矛盾；实体产物复核通过；W1–W6 已修/登记）→ 修复 → 复审 1 `b4e025f4-43cd-49cf-a8be-a75dc838094f` 阻断（仅文档状态残余 B1–B3/W1–W7）→ 修复 → 完整复审 2 `208ea965-7b22-4d33-827f-96dd43999156` **警示放行**（无阻断、无 SOFT_BLOCK；W1–W7 已处置）→ T0.4 闭合。
- **交接状态**：Spec/Plan/Checklist 草稿完成（含 2026-12-20 用户反馈追加的工作流 C 权重自动量化/Humming 与工作流 D 代码发布 vllm-s / Strata-turbo-steel + 一键安装保持；C 的四项口径经 AskUserQuestion 确认；D 由 NotifyUser 反馈授权并要求一键安装保持）；GN-004 Spec 阶段初审 `c86e2e04-946b-4293-95db-81f914721fa7` 结论**警示放行**（无阻断、无 SOFT_BLOCK），W1–W7 已在三件套修正：W1 q36 KV 为每会话连续 `[kvh][ctx][HD]`（非 paged）；W2 q36 无 `--kv-resident`；W3 NFR-1 涉及共享 `steer_tables.cpp` 与 q4lite 回归；W4 新 `.cu` 由 T4 统一登记到 `strata_gpu_engine.cmake`；W5 随机 BF16 不设压缩率下限；W6 统一 MiB 口径（原始 NFR ≤8 MB → 取更保守 ≤8 MiB），授权/请示追踪留痕按 rules-0 §四-6 列入 T0.4 第 0 步（Spec 模式草稿阶段仅建三件套，尚未写 `current-note.md`/`.trae/documents/`）；W7 论文引用核实状态已标注；追加工作流 C 后 GN-004 复审 `c0ab52fc-7028-4be2-acf9-1dda66ba9495` 结论**警示放行**（无阻断、无 SOFT_BLOCK），W1–W6 已修（「不下载外部权重/代码」旧句改为仅限 2026-12-20 授权范围；统一 4×H200 口径；R 需求编号顺序修正为 R-8/9/10/11；T5=阶段审查、T10=总交付终审职责分离；Humming 环境优先 GSQ 独立环境/回退只读 `/opt/vv`；台账 `subagent_type` 改为枚举值并拆出 GN-004 行）；工作流 D 第三次审查 `95625f4d-56f3-4468-9a15-5df9c134a88a` 同理**警示放行**（无阻断、无 SOFT_BLOCK；W1–W5 已修：依赖图去重、`terminal/setup.py` 与 `--update` 机制标注、vllm-s 上游许可/派生说明、`build/release/` 脚本与 T10 证据路径）。已批准并进入实现；**T0–T10 completed**（GN-004 T1–T5 阶段审查 `f24f3bd5-3982-40ad-a025-e8d97df1fdea` 警示放行、W1–W10 已处置/登记）；**T9 completed**（vllm-s `a796cef5…`@`cxs-vllm-0.34.0`；Strata `1b8cdc44…`@`turbo-steel`；新克隆构建 `eb7e1f30…`+3 模式冒烟 pass）；**T10 completed**（整合报告/README/T5b/全量 pytest/锚点 + GN-004 终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` 警示放行、AC-10 4/5；W1–W2 已修、W3–W5 登记）。`public/` 仅授权 3 新文件 + `BASELINE.json`（PASS 27 文件）；`vendor/strata` 已按授权完成 NFR-1 + T1 dump + T4 seal4 接线（既有 6 文件 T1/T9a 改动保留）；已 clone GSQ/RCO、建隔离 venv、下载 Qwen3-0.6B 与数据（未改 `/opt/vv`）。
- **最终结果**：T0 实体产物——s0601 `public/schema` 3 新文件 + `BASELINE.json`（27 文件 PASS、34 passed）；pilot3 报告/原始数据/抽检表（`pass=false` 如实）；NFR-1 稀疏分配 patch/备份/构建日志/回归/显存复测（+6 MiB ≤8 MiB pass）；锚点 `.trae/documents/20261220_模块0_上一轮授权收尾.md`、`expand-emotion-directions-171/{tasks,checklist}.md`、`acceptance_emotion171_20261219.*`、`current-note.md`；T0.4 待 GN-004 完整复审闭合；T1（seal4 设计 + KV dump + 金标准 + metrics）为下一入口。
