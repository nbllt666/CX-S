# 模块0 seal4 KV 压缩实现与对照验收报告（T5 / AC-7）

- 日期：2026-12-20
- 任务：spec `.trae/specs/execute-seal4-kv-compression/` Task 5（R-7 / AC-7）
- 工作区：`C:\CX-S`（WSL `Ubuntu-24.04` 访问 `/mnt/c/CX-S`）
- 模型：`/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`（sha256 `55983c5a75a1ab969824077b3bb3de4146e82a9234072b48ad4e8f92ad3fe9f1`）
- 引擎：`build/engine/strata-q36`（sha256 `de5aafe81e6af00ab83e815c7a5272b8f0bf892c5c9529264277235876df31fe`，T4 构建）
- 硬件：RTX 3080 20GB ×2；本任务仅使用 **GPU1**（`CUDA_VISIBLE_DEVICES=1`，GPU0 由并行 T7 使用）；单实例顺序执行；运行前后 GPU1 均 17 MiB、无残留 `strata-q36`
- 主要产物：本报告、`data/reports/seal4/seal4_metrics.json`、`data/reports/seal4/accept_{fp16,seal4_lossless,seal4_q4,fp4}.log`、`data/reports/seal4/accept_summary.json`

> **口径声明**：本报告的耗时/tok/s 与真机逐 token 对比**仅作诊断**，不作效果验证或硬闸门。本报告不含「效果验证」结论（未做下游任务质量/行为层评测）；「已验证」仅指离线指标与真机 READY/生成/对照读数可复算。未测项与偏差在第 6 节显式列出。

## 0. 结论摘要（逐目标判定）

| 目标 / 检查点 | 实测读数 | 判定 | 证据 |
|---|---|---|---|
| `seal4_lossless` 真实 KV 压缩率 ≥1.20× | 加权 **1572.43 B/token/层，1.3024×**（逐 run×层 1.2774–1.3104×） | **pass** | `data/reports/seal4/kvseal_codec.json`（sha256 `d1581702…8c88`） |
| `seal4_lossless` codec 对 BF16 位型逐 bit 重建 | 真实 KV 648 页 / 4,993,024 值 **100% bit-exact**（mismatched=0）；Python 18/18、CUDA 单测通过 | **pass** | 同上；`kvseal_test.log`、`kvseal_cuda_test.log` |
| `seal4_lossless` 随机 BF16 压缩率 | 高斯 1.3187×（不设下限）；均匀随机 0.9981×（16/16 RAW，逃逸膨胀如实记录） | **记录** | 同上 |
| `seal4_q4` 高斯源 `b_eff` ≥3.5 | 块级 pooled **3.7443**（K 3.7451 / V 3.7434）；held-out 行级 3.7363；论文参考 3.79 未复现 | **pass**（偏差登记） | `data/reports/seal4/sealkv_codec.json`（sha256 `864a38c9…04747`） |
| `seal4_q4` 真实 KV 重建 cosine ≥0.98（sealed 区） | K **0.998668** / V **0.999382** / K+V **0.998851** | **pass** | 同上 |
| `seal4_q4` 真实 KV attention 相对误差 mean ≤0.10 / p95 ≤0.25 | primary scope（含 sealed 的 runs 全序列）**mean 0.017670 / p95 0.055456 / max 0.164714**（n=44,288） | **pass** | 同上 |
| `seal4_q4` 真实 KV 压缩率 | 稳态 536.25 B/token/层（3.8191×）；默认帧下 p05 实际 1473.80 B/token（1.3896×）、p06 实际 1502.92 B/token（1.3627×）；短 prompt(T<336) 全 raw 1.0× | **pass/记录** | 同上 |
| 真机 `seal4_lossless` / `seal4_q4` READY + 生成 | 两模式 READY（banner 1.64 / 0.79 KiB per token per attention layer，capacity 2048）；6 prompts × 64 greedy tokens，exit 0，无 NaN/异常 | **pass** | `accept_seal4_lossless.log`、`accept_seal4_q4.log`、`accept_summary.json` |
| 真机 `fp16` 基线（对照） | `2.00 KiB per token per attention layer`，6 prompts × 64 tokens 全部 exit 0；T4 改前/改后 64/64 token 一致 | **pass** | `accept_fp16.log`；T4 `smoke_fp16_compare.json` |
| 可选 `--kv fp4` 参照 | `0.56 KiB per token per attention layer`（576 B/token/层，3.5556×），6 prompts × 64 tokens 全部 exit 0 | **记录** | `accept_fp4.log` |
| `seal4_lossless` 真机输出 vs `fp16` | 6 prompts 中 2 条 64/64 一致（p03/p06），4 条分叉（原因见 §5.4）；**不称「完全一致」** | **记录（非闸门）** | `accept_summary.json` |
| 未达目标项 | 无（初版主目标全部 pass）；未测项见 §6 | — | — |

## 1. 设计摘要

设计依据：`.trae/documents/20261220_模块0_seal4_KV压缩设计.md`（T1，sha256 见 §8）。实测模型几何（T1 dump `engine_meta.json`）：`n_layers=40`，主 QSA（full attention）层 `l % 4 == 3` 共 10 层（3,7,…,39），`n_head=16`、`n_head_kv=2`、`head_dim=256`、`n_rot=64`、GQA 组 G=8；KV 为每会话连续 `[kvh][ctx][HD]`（非 paged）。首期 dump 取 4 个代表层 `3,15,27,39`。

### 1.1 `seal4_lossless`（KVSeal 式无损页格式，逻辑版本 v1）

- **输入值域**：BF16 位型（16 bit = 1 sign + 8 exp + 7 mantissa）；codec 对 BF16 **逐 bit 无损**。引擎真实 KV 为 FP16，**fp16→bf16(RNE) 与 bf16→fp16 的转换有损，不计入无损承诺**（见 §5.4）。
- **页划分**：每 16 token 一页；每页覆盖该层 K 或 V 的全部 KV head × 256 维：`N = 16 × 2 × 256 = 8192` 值；K/V 各自成页；页内次序 `[kvh][cell_in_page][HD]`（与连续池切片同序）。
- **页头（固定 32 B，小端）**：`magic u32='S4L1' (0x314C3453)`、`version u8=1`、`flags u8`（bit0=RAW）、`layer u16`、`kv u8`（0=K,1=V）、`reserved0 u8=0`、`token_start u32`、`n_cells u16`（1..16）、`n_esc u16`、`payload_len u32`、`crc32 u32`（对 payload 的 IEEE 802.3 CRC32）、`pad u32=0`、`reserved1 u16=0`。页独立可解，无跨页依赖。
- **页体（COMPRESSED）**：主码流 8192 个 12-bit 码（`sign(1) | mantissa(7) | exp_code(4)`；`code12=(sign<<11)|(mantissa<<4)|exp_code`，LSB-first，每 2 值 3 字节 → 12288 B）+ 逃逸表 `n_esc × u16`（原始 BF16 位型，按值索引出现顺序）+ 4 B 对齐零填充。页字节 = `32 + 12288 + 2*n_esc + pad4`（12320–13344 B）。
- **指数码表（固定、模型无关）**：`EXP_TABLE = [120,121,122,123,124,125,126,127,128,129,130,131,132,133,134]`（15 个常用 BF16 指数），码 15 = 逃逸（主码低 11 位保留原值但解码忽略，改读逃逸表完整 u16）。
- **有界逃逸**：`ESC_CAP = 512` 条/页；`n_esc > 512` 或未满页（`n_cells < 16`）或 `force_raw` → 整页 **RAW**（`flags.RAW=1`, `n_esc=0`，payload = `n_cells*512` 个 u16 原 BF16 值）；满页 RAW = 32 + 16384 = **16416 B**；部分页 RAW = `32 + n_cells*1024` B。
- **引擎池计费**：每层 K 或 V 页 arena = `ceil(ctx/16)*13344 + 16416` = `128*13344+16416 = 1,724,448 B`（ctx=2048）；K+V 按 token 折算 `1,724,448×2/2048 = 1684.03 B/token/层 = 1.6446 KiB ≈ 1.64 KiB`（banner 报 pool 口径）。

### 1.2 `seal4_q4`（SealKV 式 4-bit sealed-block trellis K4V4，逻辑版本 v1）

- **帧**：sink `[0,P)` 保持 FP16 原值；recent window / 未 seal 尾部 `[P+kB, T)` 保持 FP16 原值；sealed middle `[P, P+kB)` 按块 `B` 编码为 4-bit。
- **seal 规则**：块 `j` 覆盖 `[P+jB, P+(j+1)B)`；已 seal 块数 `k = max(0, floor((T - P - Δ)/B))`；`b_seal_end = P + kB`；块 `j` 当且仅当 `T ≥ P + (j+1)B + Δ` 时 seal。默认 `P=16, W=256, B=128, Δ=192`（`B < Δ ≤ W`），**首次 seal 阈值 `T ≥ 16+128+192 = 336` tokens**；`T < 336` 全部为 FP16 原值（与 fp16 等价，参数语义的自然结果）。
- **块编码流程**（每块每 K/V 独立）：
  1. **RHT**：对每 `(token, kv_head)` 的 256 维行做正交 FWHT256（1/16 归一化，自逆）；
  2. **BMS**：对每 `(kvh, d)` 在块内 B 个 token 上求均值 `μ`（fp32 计算、fp16 存储），`y = RHT(x) - μ`；
  3. **per-token scale**：每 `(t, kvh)` 行 `a = max_d |y|`，`s = a/7`（fp32 算、fp16 存；`a=0 → s=1`），`z = y / s`；
  4. **CPTC trellis**：固定码表 `L=10`（1024 重建电平、64 状态、16 分支/步），4-bit 载荷，Viterbi 在每行内最小化 L2 失真；码表版本 `cptc_L10_b4_v1`（sha256 `faba490a3485d35904aa4c4cbe463ccf569a54333f7a7f380ed686d1ad094720`，固定 seed 20261220 标准正态源 + Lloyd-1024 初始化 + Viterbi k-means 40 轮，held-out seed 20261221 选优；未使用模型 KV/离线标定语料；`post_eval_retuning=false`）；
  5. **解码**：查表 → `x̂ = FWHT^{-1}(s·ẑ) + μ`，输出 FP16 暂存供 attention 读取。
- **块字节**：块头 16 B（`magic u16='S4'(0x3453)`、`version u8=1`、`flags u8` bit0=kv、`layer u16`、`block_idx u32`、`token_start u32`、`n_tokens u16`）+ block mean 1024 B（`2×256×2`）+ per-token scale 512 B（`128×2×2`）+ codes 32768 B（`128×2×256/2`）= **34320 B/块/部分**；稳态 `536.25 B/token/层 ≈ 3.8191×`（vs 2048 B）。
- **引擎池计费**：raw fp16 ring = `(P+B+Δ)×HKV×HD×2 = 336×2×256×2 = 344,064 B` per K/V；sealed blocks 上限 `max_blocks = 14`（ctx=2048：`floor((2048-16-192)/128)=14`）；K+V 池/层 = `2×(344,064 + 14×34,320) = 1,649,088 B`；按 ctx=2048 折算 `805.22 B/token/层 = 0.7863 KiB ≈ 0.79 KiB`（banner 报 pool 口径；与实际帧字节口径不同，见 §5.1）。

### 1.3 默认参数、舍入与代码表

| 模式 | 参数 | 默认值 | 约束 |
|---|---|---|---|
| `seal4_lossless` | `PAGE_CELLS` / `ESC_CAP` / `EXP_TABLE` | 16 / 512 / `[120..134]`，码 15 逃逸 | 固定、版本化 |
| `seal4_q4` | `--seal4-sink P` | 16 | `0 ≤ P ≤ 64`，`P < W` |
| `seal4_q4` | `--seal4-window W` | 256 | `B ≤ W ≤ 1024` |
| `seal4_q4` | `--seal4-block B` | 128 | `32 ≤ B ≤ 256` 且 `B % 32 == 0`，块对齐在 P |
| `seal4_q4` | `--seal4-delta Δ` | 192 | `B < Δ ≤ W` |
| `seal4_q4` | RHT / BMS / scale / CPTC | FWHT256(1/16) / 块均值 fp16 / `max|y|/7` fp16 / `L=10` 4-bit | 仅 `head_dim==256`；固定码表 |

- 舍入统一为 fp16 最近偶（CUDA `__float2half` / Python `np.float16`）；编码判定与失真在 fp32 计算。
- sink `[0,P)`、未 seal 尾部（含满而未 seal 块/尾部未满块）始终 16-bit 原值；`seal4_lossless` 未满页/RAW 页同样 16-bit 原值。

### 1.4 不支持组合（fail-fast）

在 READY / 模型加载前以退出码 2 报错（T4 已测 16 例全部 exit 2，见 `data/reports/seal4/smoke_errors.log`）：

1. 未知 `--kv` 值（保留既有报错并列出 `seal4_lossless|seal4-lossless|seal4_q4|seal4-q4`）；
2. `head_dim != 256`（`seal4_q4`；`seal4_lossless` 还要求 `n_head_kv == 2`）；q4lite 目标不支持 `seal4_*`；
3. `--kv-resident`（q36 无 KV streaming/resident，任何模式显式拒绝）；seal4 不支持 KV streaming；
4. `--batch N`（N>1，单会话限制）、`--batch-mtp`、`--mtp N`（N>0）、`--vision`；
5. seal4 参数非整数/越界/违反 `B<Δ≤W`、`B%32!=0`、`P≥W`；`seal4_lossless` 传 `--seal4-*`；非 seal4 模式传 `--seal4-*`；
6. `STRATA_KV_DUMP_DIR` 仅允许 `--kv fp16/fp32`（T1 既有检查）；
7. `--kv` 缺省仍为 `fp32`；既有 `fp32/fp16/int8/q4` 路径保持不变。

## 2. 算法要点

- **lossless**：12-bit 主码对常见 BF16 指数区（约 `2^-7..2^8`）无损表示符号+尾数+4-bit 指数码，表外指数/NaN/Inf/次正规/-0 通过有界逃逸表（≤512 条/页）原样保存，超限整页回退 RAW，保证**任意 BF16 位型**可逆；页头含 CRC32 与自描述字段，独立校验/解码；位流固定 LSB-first、每对码 3 字节，保证 Python/CUDA 输出页逐字节一致（T2 已交叉验证）。
- **q4**：RHT 使量化误差在白化域分布（正交保持点积/范数，输出可逆回原域）；BMS 去除块内通道直流偏置；per-token scale 适配 token 动态范围；CPTC `L=10` 4-bit trellis（64 状态、16 分支 Viterbi）在行内最小化 L2 失真；码表完全固定、模型无关、版本化，未针对真实 KV 调参（`tuning_record.post_eval_retuning=false`）。
- **引擎接线（T4）**：`layer()` attention 分支中 seal4 模式先 `k_attn_prep_h` 计算 Q/gate 并把新的原始 FP16 K/V 行写入 FP16 scratch `k16/v16`（`[kvh][ctx][pos][HD]`）→ `seal4_write_chunk`（编码 lossless 页 / 封 q4 块）→ `seal4_build_f16`（从压缩池解码/汇聚 `[0, p0+T)` 到 `k16/v16`）→ 复用原 prompt GEMM（`T > kGemmT`）或 `k_attn_part16`（小 T/decode）。首版正确性优先：每层 attention 前重建 FP16 scratch，未做融合 kernel；seal4 下 `use_graph=false`、`ckpt_n=0`、`copy_session` 拒绝。
- **q4 码表外置**：启动时从 `build/seal4/cptc_L10_b4_table.bin` 读取（可用 `STRATA_SEAL4_TABLE` 覆盖；未内嵌二进制；相对路径要求 cwd=`/mnt/c/CX-S`）。`seal4_lossless` 无外部数据文件依赖。
- **lossless 边界**：codec 的无损承诺仅对 **BF16 位型输入**成立；引擎真实 KV 是 FP16，写入前 `fp16→bf16(RNE)`、读回 `bf16→fp16`，该转换有损，不属于无损承诺。

## 3. 文件与行号

> 路径相对 `C:\CX-S\`；行号为 2026-12-20 T5 执行时工作树状态（vendor 未提交，patch 见 `engine_patch/vendor_seal4_20261220.patch`）。

| 文件 | 角色 | 关键位置 |
|---|---|---|
| `vendor/strata/engine/src/qwen35/q36_engine.cu` | 引擎接线（T4） | include seal4 头 `L29-30`；`KvMode` 新枚举/`kv_name` `L109-116`；`Seal4Cfg` 与 seal4 池/字节计费 `L118-176`；seal4 设备辅助 kernels `L916-1012`；`Seal4State` `L1726-1746`；per-layer 池与共享 scratch 句柄 `L1808-1822`；`Sess` seal4 池 `L2550-2551`；`seal4_alloc_attn`/`seal4_init`（含码表加载）`L2712-2794`；`seal4_reset_state`/`seal4_lossless_encode_chunk`/`seal4_lossless_build_f16`/`seal4_q4_seal_blocks`/`seal4_q4_write_chunk`/`seal4_q4_build_f16`/`seal4_write_chunk`/`seal4_build_f16` `L2795-3037`；几何 fail-fast `L3127-3145`；banner（seal4 detail 行 + 既有行）`L3448-3468`；`layer()` seal4 分支 `L4009-4019`；CLI `--kv-resident` 拒绝 `L6927-6931`、`--seal4-block/window/sink/delta` 解析 `L6933-6951`、`--kv seal4_*` 解析 `L6953-6966`、fail-fast 组合检查 `L6984-7023` |
| `vendor/strata/engine/src/qwen35/q36_engine.cu` | T1 opt-in KV dump | `kv_dump_*` 状态/解析/捕获/落盘 `L1972-2112`（默认关闭，配置时零行为变化） |
| `vendor/strata/engine/cmake/strata_gpu_engine.cmake` | 源列表登记 | `L581-585`（`q36_seal4_lossless.cu`、`q36_seal4_trellis.cu` 加入 `strata_qwen35`） |
| `vendor/strata/engine/include/strata/kernels/kv_seal4_lossless.hpp` | T2 头文件 | 常量/几何/EXP_TABLE `L29-48`；页头结构 `L52`；同步/异步 API `L140-177`（T4 追加 2 个设备侧异步包装声明 `L172-177`） |
| `vendor/strata/engine/src/qwen35/q36_seal4_lossless.cu` | T2 CUDA/C++ 实现 | 页头打包/解包/校验 `L91-180`；encode kernel `L326`、decode kernel `L422`；CPU encode/decode `L645`/`L723`；CUDA 同步 `L738`/`L792`；异步包装 `L851-885` |
| `vendor/strata/engine/include/strata/kernels/kv_seal4_trellis.hpp` | T3 头文件 | 常量（L/B/states/table/frame 默认）`L42-66`；块头 `L70-80`；帧校验/块数/frame plan `L97-142`；header pack/unpack `L152-153`；码表加载/上传 `L157-162`；workspace `L164-175`；CUDA encode/decode API `L206-223` |
| `vendor/strata/engine/src/qwen35/q36_seal4_trellis.cu` | T3 CUDA 实现 | RHT kernel `L40`、mean kernel `L61`、encode/Viterbi kernel `L80`、decode expand kernel `L186`、inv FWHT kernel `L224`；workspace 计算/初始化 `L406-462`；`kv_seal4_tr_encode_block_cuda` `L465`、`decode` `L500` |
| `build/seal4/kvseal_ref.py` | T2 Python 参考 | 位型转换 `L105-144`；页头/载荷/编解码 `L154-480+`（整文件 751 行） |
| `build/seal4/sealkv_ref.py` | T3 Python 参考 | 码表/`fwht256`/Viterbi/块编解码/帧 `L95-537`；真实 KV 评测 `L608-872`（整文件 1,092 行） |
| `build/seal4/gen_cptc_table.py`、`build/seal4/cptc_L10_b4_table.{bin,json}` | T3 码表生成与固化 | bin 4096 B sha256 `faba490a…094720`；json sha256 `d2fa5eac…90b03` |
| `build/seal4/prompts_golden_v1.json` | T1 金标准 prompt 集 | 6 条（zh 130/129/337、en 138/130/355 tokens），sha256 `cdf6bd64…2cbe1` |
| `build/seal4/collect_kv_dump.py`、`build/seal4/metrics.py`、`build/seal4/gen_golden.py` | T1 dump/指标/合成 golden | `metrics.py` 指标函数 `L60-228`、基线 `L413-546`；dump 索引 `data/generated/seal4/kv_dump/index.json`（sha256 `d9924777…97a99`） |
| `build/seal4/{test_kvseal.py,test_sealkv.py,kv_seal4_lossless_test.cpp,kv_seal4_trellis_test.cu}` | T2/T3 测试 | 日志见 §8 |
| `build/seal4/t5_accept.py` | T5 真机对照编排（本任务新增） | 6 prompts × 4 modes、GPU1 顺序、解析/对比/落盘 |
| `build/seal4/t5_metrics_merge.py` | T5 指标汇总（本任务新增） | 合并 T1/T2/T3 + T5 读数，计算 lossless fp16→bf16 离线转换误差 → `seal4_metrics.json` |
| `engine_patch/backup_seal4_pre_20261220/`、`engine_patch/backup_seal4_pre_t4_20261220/` | 改前备份 | T1/T4 备份与 `MANIFEST.md`（不覆盖既有备份） |
| `engine_patch/vendor_seal4_20261220.patch`、`engine_patch/vendor_seal4dump_t1_20261220.patch`、`engine_patch/VENDOR_CHANGES.md` | 补丁与变更留痕 | T4 patch sha256 `563a5ac8…ea2f`；T1 patch sha256 `fabaeb68…dd99`；VENDOR_CHANGES 含 2026-12-20 seal4 接线章节 |

## 4. 命令（可复算）

**4.1 构建（T4 已完成，未在 T5 重建）**

```bash
wsl -d Ubuntu-24.04 -u root -- bash -lc 'cd /mnt/c/CX-S && cmake --build build/engine/build-q36 --target strata-q36 -j'
# 日志：data/reports/motivation_v2/strata_q36_build_seal4_20261220.log
# 产物：build/engine/strata-q36 sha256 de5aafe81e6af00ab83e815c7a5272b8f0bf892c5c9529264277235876df31fe
```

**4.2 T1 金标准 dump / 指标（已完成，T5 仅引用）**

```bash
C:/Python314/python.exe build/seal4/collect_kv_dump.py   # 6 prompts -> data/generated/seal4/kv_dump/<run>/
C:/Python314/python.exe build/seal4/metrics.py baseline  # -> data/reports/seal4/metrics_baseline.json
```

**4.3 T5 真机对照（本次实际执行，GPU1，顺序 24 次运行，2026-12-20 09:22:02–09:42:11）**

```powershell
cd C:\CX-S
C:\Python314\python.exe build\seal4\t5_accept.py
```

脚本对 `prompts_golden_v1.json` 6 条 prompt 用 `data/models/tokenizer_qwen36` 分词（`add_special_tokens=False`；token 数 130/129/138/130/337/355，ids 完整记录于 `accept_summary.json`），对 `kv ∈ {fp16, seal4_lossless, seal4_q4, fp4}` 逐条在 WSL 中执行（单次仅一个实例，GPU1）：

```bash
cd /mnt/c/CX-S && CUDA_VISIBLE_DEVICES=1 ./build/engine/strata-q36 \
  --native /opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf \
  --tokens <逗号分隔 token ids> --n 64 --max-context 2048 --prefill 256 --mtp 0 \
  --kv {fp16|seal4_lossless|seal4_q4|fp4} --expert-vram 8 --fixed-experts
```

- 模式说明：`--tokens` 路径为**纯 greedy（argmax，最低 id 优先）**，该路径没有 temperature/seed 参数；因此等价于 `temperature=0/seed=0` 的确定性解码（T4 `--serve` 冒烟显式使用 `GEN 64 temperature=0 seed=0` 已验证同语义，见 `smoke_serve_*.log`）。未做采样，未设随机数。
- 原始输出落 `data/reports/seal4/accept_{fp16,seal4_lossless,seal4_q4,fp4}.log`（每 prompt 一节，含命令、exit、完整引擎 stdout/stderr 与 `gen:` 行）；结构化汇总 `data/reports/seal4/accept_summary.json`。未覆盖任何 T1/T4 既有文件。
- 复算单条示例（p05_zh_river_long，`--kv seal4_q4`）：ids 见 `accept_summary.json` 的 `p05_zh_river_long.ids`（337 个）；命令将 `<ids>` 替换为该逗号序列即可逐 token 复算。

**4.4 T5 指标合并 / 离线 lossless 转换误差**

```powershell
C:\Python314\python.exe build\seal4\t5_metrics_merge.py   # -> data/reports/seal4/seal4_metrics.json
```

## 5. 对照表

> 所有压缩率以 `bytes_ref = HKV×HD×2(K,V)×2 B = 2×256×2×2 = 2048 B/token/层` 为参照；压缩率 = 2048 / 实现 bytes/token/层。MSE/cosine/attention 公式见 `build/seal4/metrics.py`（T1 自测 `metrics_selftest.json` 6/6 pass，复跑一致）。`seal4_lossless` 与 `seal4_q4` 的离线重建/attention 读数来自 T2/T3 JSON；lossless 另列本文计算的 fp16→bf16 输入转换离线读数（§5.2 脚注）。

### 5.1 压缩率与容量对照

| 模式 | 引擎 banner KiB/token/层（capacity） | 实测 bytes/token/层（K+V，口径） | 压缩比（实测） | 来源 / 备注 |
|---|---|---|---|---|
| `fp16`（基线） | 2.00（2048 tokens） | 2048.0 | 1.0000× | T1 基线；T5 banner |
| `seal4_lossless` | 1.64（2048 tokens；pool 1,724,448 B/K或V/层） | **1572.43**（真实 KV 加权：6 runs×4 层，4,876 token-layer，7,667,168 B 总计；含页头/逃逸/对齐/尾部 RAW） | **1.3024×**（逐 run×层 min 1.2774 / max 1.3104 / mean 1.3004） | T2 `kvseal_codec.json` `aggregate_weighted`；目标 ≥1.20× **pass** |
| `seal4_lossless`（随机 BF16，离线） | — | 1553.09（高斯 golden，4 层×128 token） | 1.3187× | T2；随机源不设下限 |
| `seal4_lossless`（均匀随机 16-bit，离线） | — | 2052.0 | 0.9981×（16/16 页 RAW） | T2；逃逸膨胀如实记录 |
| `seal4_q4`（稳态，离线公式/实际字节） | 0.79（2048 tokens；pool 1,649,088 B/层，raw ring 344,064 B/K或V + 14×34,320 B） | 536.25（稳态：全块） | 3.8191× | T3 `compression_summary` |
| `seal4_q4` p01–p04（短 prompt T=129–138） | 0.79 | 2048.0（全 raw，无 sealed block） | 1.0000× | T3 `run_summaries` |
| `seal4_q4` p05（T=337，1 sealed block，sealed tokens=128） | 0.79 | 1473.80 | 1.3896× | T3；公式值=实际值一致 |
| `seal4_q4` p06（T=355，1 sealed block） | 0.79 | 1502.92 | 1.3627× | T3 |
| `fp4`（参照，既有模式） | 0.56（2048 tokens） | 576.0 | 3.5556× | T5 banner `--kv fp4 (q4_0, rotated)`；离线 q4_sim 帧估算见下 |

说明：
- `seal4_lossless` 的 banner 1.64 KiB 是**池容量口径**（按 ctx=2048 预留 ceil(2048/16)=128 页槽，每槽按最坏压缩页 13344 B + 1 个 RAW 页 16416 B 计），高于实测实际编码 1572.43 B/token/层；`seal4_q4` 的 banner 0.79 KiB 同样是池容量口径（raw ring 按 P+B+Δ=336 槽 + 14 个最大块预留），不是短上下文的实际占用（短上下文全 raw 实际 2048 B/token/层）。两口径均如实列出，不混用。
- `fp4` 参照的离线 q4_sim 帧估算（T1 `metrics_baseline.json`）：短 prompt 2048 B（ratio 1.0，无 sealed block）；p05 1473.80 B（1.3896×）；p06 1502.92 B（1.3627×）——与 `seal4_q4` 帧公式相同，但注意 T1 的 `q4_sim_reference` 是 **Python 模拟 q4_0+FWHT256**，不是引擎 kernel 读数；引擎 `--kv fp4` 实测为 0.56 KiB/token/层（576 B，无 sink/window/trellis，直接 4-bit 量化全部 token）。

### 5.2 K/V 重建误差与 attention 相对误差对照（离线指标，引用 T1/T2/T3 原始读数）

| 模式 | K 重建（MSE / cosine） | V 重建（MSE / cosine） | attention 相对误差 mean / p95 / max（n_rows） | 统计口径 / 来源 |
|---|---|---|---|---|
| `fp16`（基线） | 0.0 / 1.0 | 0.0 / 1.0 | 0.0 / 0.0 / 0.0（78,016） | 全部 6 runs×4 层全序列；重编码逐位一致（`reencode_identical=true`）；T1 `metrics_baseline.json` |
| `seal4_lossless`（codec 对 BF16 输入） | **0.0 / 1.0**（逐 bit 重建） | **0.0 / 1.0** | 0.0（codec 重建）/ 0.0 / 0.0 | 真实 KV 648 页/4,993,024 值 mismatched=0；T2 `bit_exact_python` + CUDA 单测 |
| `seal4_lossless`（fp16→bf16 输入转换，单列） | MSE **6.17195e-06** / cos **0.99999858**（max_abs 0.0625，n=2,496,512） | MSE **2.18285e-06** / cos **0.99999854**（max_abs 0.03125，n=2,496,512） | **0.002160 / 0.006516 / 0.018663**（78,016） | 全部 6 runs×4 层全序列；离线 fp32 模拟 `bf16(fp16 KV)`；K+V 合并 MSE 4.177e-06 / cos 0.99999857 与 T2 转换层读数一致（T2：max_abs 0.0625、changed 87.47%）；见下方脚注 |
| `seal4_q4`（sealed 区 pooled） | MSE **0.005815** / cos **0.998668**（max_abs 0.4413，rel_l2 0.05160，n=524,288） | MSE **0.000931** / cos **0.999382**（max_abs 0.2429，rel_l2 0.03516，n=524,288） | 见下三行（不同 scope） | p05/p06 的 sealed tokens [16,144) ×4 层×K/V = 1,048,576 值（K+V 合并 MSE 0.003373 / cos 0.998851）；T3 `seal4_q4` 原始读数 |
| `seal4_q4`（含 sealed 的 runs 全序列，primary） | K MSE 0.002152 / cos 0.999503（max 0.002526 / min cos 0.999433） | V MSE 0.000345 / cos 0.999405（min cos 0.999190） | **0.017670 / 0.055456 / 0.164714**（44,288） | p05/p06 ×4 层=8 条目；raw sink/tail 稀释误差；T3 `attention_pooled_by_scope.runs_with_sealed_full_sequence`（target mean≤0.10、p95≤0.25 **pass**） |
| `seal4_q4`（sealed token queries） | — | — | **0.031731 / 0.065305 / 0.164714**（16,384） | 查询位置位于 sealed token 的 (t,h) 行；T3 同上 |
| `seal4_q4`（sealed prefix context） | — | — | **0.028205 / 0.064070 / 0.164714**（18,432） | 上下文包含 sealed block 的查询行；T3 同上 |
| `seal4_q4`（全部 runs 全序列） | K MSE 0.000717 / cos 0.999834 | V MSE 0.000115 / cos 0.999802 | **0.010031 / 0.047567 / 0.164714**（78,016） | 全部 6 runs×4 层；4 条短 prompt 全 raw（误差 0）拉低均值；T3 |
| `fp4` 参照（Python q4_sim，非引擎 kernel） | MSE mean 0.020449 / cos mean 0.995353（cos min 0.995241） | MSE mean 0.006770 / cos mean 0.995440（cos min 0.995307） | **0.070163 / 0.133362 / 0.443167**（78,016） | 全部 6 runs×4 层全序列；T1 `metrics_baseline.json`（`k_b_eff` 2.81 / `v_b_eff` 4.14 仅作数值参考） |

**脚注（lossless 两行不可混读）**：
- 第 2 行是「codec 对 BF16 位型输入」的承诺：重建逐 bit 一致（误差 0）。
- 第 3 行是「真实 KV 为 FP16，进入 lossless 前 fp16→bf16(RNE)」的**有损输入转换**误差，单列、不计入无损承诺；其 K/V 重建与 attention 误差由 `build/seal4/t5_metrics_merge.py` 在 T1 dump 上离线复算（K+V 合并 MSE 与 T2 `fp16_to_bf16_conversion.aggregate` 完全吻合），未含引擎内 bf16→fp16 回写舍入与 kernel 顺序差异。
- `seal4_q4` 的 K/V 重建与 attention 误差来自 T3 对 T1 真实 dump 的**全序列帧模拟**（不是引擎内部 KV dump 读数）；`sealed region` / `sealed token queries` / `prefix context` / `all runs` 口径已在表中逐行标注。
- `seal4_q4` 的 `b_eff`（仅标准正态单位方差源）：块级 pipeline K+V pooled **3.7443**（K 3.7451 / V 3.7434，n=524,288；目标 ≥3.5 **pass**），码表 held-out 行级 **3.7363**（MSE 0.005630，4,096 行）；论文参考 3.79 **未复现**（如实记录偏差，未调参冒充）。
- T3 覆盖率：6 runs 中 2 runs（p05/p06）含 sealed block；24 个 run×层条目中 8 条含 sealed；总 tokens 1,219 中 sealed 256（21.00%）；短 prompt 全 raw 区逐位一致（`raw_region_identical=true`）。

### 5.3 真机对照结果（T5，同模型 / 同 prompt 集 / greedy / GPU1 顺序）

**READY banner 与容量（每个模式 6 次运行一致）**：

| 模式 | KV KiB/token/层 | 容量 tokens | detail 行（关键字段） |
|---|---|---|---|
| `fp16` | 2.00 | 2048 | `context 2048 cells, prompt chunk 256, MTP block loaded, K / V cache --kv fp16 (2.00 KiB per token, per attention layer)` |
| `seal4_lossless` | 1.64 | 2048 | `16-token pages (K/V separate, 32 B page header, 12-bit main codes + escape table, RAW fallback), page arena 1724448 B per layer per K/V, 1.64 KiB per token per attention layer, capacity 2048 tokens` |
| `seal4_q4` | 0.79 | 2048 | `sink P=16, window W=256, block B=128, delta=192 (first seal at T>=336), raw fp16 ring 344064 B per K/V, sealed blocks max 14 x 34320 B, K+V pool 1649088 B per layer, 0.79 KiB per token per attention layer, capacity 2048 tokens`；另有 `CPTC codebook loaded from build/seal4/cptc_L10_b4_table.bin (1024 fp32 levels, fixed / model-independent)` |
| `fp4`（参照） | 0.56 | 2048 | `K / V cache --kv fp4 (q4_0, rotated) (0.56 KiB per token, per attention layer)` |

**逐 prompt 真机结果**（`gen` 均 64 tokens；所有模式所有 prompt `exit=0`、无 NaN/error 行、无崩溃；完整 token 序列见 `accept_<kv>.log` 与 `accept_summary.json`）：

| prompt（tokens） | 模式 | exit / gen | 与 fp16 一致率（相同/比较） | 共同前缀（0-based 首分叉） | gen 诊断 tok/s | gen 耗时 ms（诊断） |
|---|---|---|---|---|---|---|
| p01_zh_moon（130） | fp16 | 0 / 64 | 64/64 | 64（—） | 20.8 | 3075.7 |
| | seal4_lossless | 0 / 64 | 1/64 | 1（分叉@1） | 5.9 | 10918.1 |
| | seal4_q4 | 0 / 64 | 64/64 | 64（—） | 30.7 | 2083.8 |
| | fp4 | 0 / 64 | 3/64 | 1（分叉@1） | 35.3 | 1815.1 |
| p02_zh_city（129） | fp16 | 0 / 64 | 64/64 | 64（—） | 20.0 | 3201.8 |
| | seal4_lossless | 0 / 64 | 10/64 | 0（分叉@0） | 6.3 | 10193.6 |
| | seal4_q4 | 0 / 64 | 64/64 | 64（—） | 32.3 | 1983.0 |
| | fp4 | 0 / 64 | 10/64 | 10（分叉@10） | 35.7 | 1790.3 |
| p03_en_network（138） | fp16 | 0 / 64 | 64/64 | 64（—） | 21.2 | 3017.8 |
| | seal4_lossless | 0 / 64 | **64/64** | 64（—） | 5.6 | 11361.7 |
| | seal4_q4 | 0 / 64 | 64/64 | 64（—） | 32.3 | 1981.2 |
| | fp4 | 0 / 64 | **64/64** | 64（—） | 31.7 | 2016.4 |
| p04_en_planet（130） | fp16 | 0 / 64 | 64/64 | 64（—） | 21.0 | 3049.3 |
| | seal4_lossless | 0 / 64 | 5/64 | 3（分叉@3） | 6.0 | 10661.4 |
| | seal4_q4 | 0 / 64 | 64/64 | 64（—） | 33.4 | 1918.0 |
| | fp4 | 0 / 64 | 10/64 | 9（分叉@9） | 33.3 | 1923.7 |
| p05_zh_river_long（337） | fp16 | 0 / 64 | 64/64 | 64（—） | 21.2 | 3015.5 |
| | seal4_lossless | 0 / 64 | 17/64 | 17（分叉@17） | 3.3 | 19628.7 |
| | seal4_q4 | 0 / 64 | 2/64 | 1（分叉@1） | 28.3 | 2258.7 |
| | fp4 | 0 / 64 | 6/64 | 6（分叉@6） | 36.4 | 1760.5 |
| p06_en_recipe_long（355） | fp16 | 0 / 64 | 64/64 | 64（—） | 23.0 | 2780.4 |
| | seal4_lossless | 0 / 64 | **64/64** | 64（—） | 3.2 | 20176.4 |
| | seal4_q4 | 0 / 64 | **64/64** | 64（—） | 28.0 | 2287.5 |
| | fp4 | 0 / 64 | 61/64 | 5（分叉@5） | 34.8 | 1841.6 |

补充诊断：
- prompt 处理耗时（诊断）：fp16 1.57–2.14 s（prompt tok/s 80.4–166.9）；lossless 1.70–2.88 s（67.9–126.7 tok/s）；q4 1.50–2.31 s（83.1–162.1 tok/s）；fp4 1.59–2.05 s（79.7–173.0 tok/s）。（短 prompt 约 130 token 对应下限，长 prompt 337/355 token 对应上限。）完整数值见 `accept_summary.json` 的 `timing`。
- 单次运行 WSL 墙钟（含模型/专家加载、预热、生成）：fp16 47.75–71.53 s、lossless 53.08–65.18 s、q4 43.40–44.22 s、fp4 42.70–45.03 s；总执行 09:22:02–09:42:11。**仅诊断，不构成性能结论**。
- 与 T4 既有冒烟交叉验证：T5 `p05_zh_river_long` 的 64-token greedy 序列与 T4 `smoke_long_{fp16,seal4_lossless,seal4_q4}.log` **3/3 模式逐 token 一致**（`accept_summary.json` 已记录比较字段；T4 长 prompt 日志未被覆盖）。
- 未出现 NaN/Inf/乱码/崩溃/非零退出；全部 `gen:` 行 token 数=64、token id 落在词表范围内。

### 5.4 `seal4_lossless` 真机输出相对 `fp16` 的差异（如实记录）

- **不写「lossless 真机与 fp16 完全一致」**。6 条 prompt 中：p03_en_network、p06_en_recipe_long 为 64/64 一致；p01（共同前缀 1，equal 1/64）、p02（前缀 0，equal 10/64）、p04（前缀 3，equal 5/64）、p05（前缀 17，equal 17/64）在各自首个分叉点后不同。
- **原因**：`seal4_lossless` 的「无损」仅指 **codec 对 BF16 位型重建 bit-exact**（T2：真实 KV 648 页/4,993,024 值 mismatched=0；Python 18/18、CUDA 测试通过）。引擎真实 KV 是 FP16，写入页面前执行 **fp16→bf16（RNE）**，丢失 3 个尾数位（T2 转换层：MSE 4.177e-06、cosine 0.99999857、max_abs 0.0625、87.47% 值位型改变；离线 attention 相对误差 mean 0.002160 / p95 0.006516 / max 0.018663），读取时经 bf16→fp16 回写并进入与原 fp16 路径不同的 FP16 scratch/attention 路径（重建后 GEMM/`k_attn_part16` 的输入顺序与 kernel 求解路径差异）；两者叠加在近并列 logits 上翻转 greedy 选择，导致 token 分叉。该差异是**输入转换与内核路径差异**，不是 codec 解码失真。
- 交叉佐证：T4 7-token 冒烟同样在首个 17 token 后分叉（`smoke_seal4_lossless.log`/`VENDOR_CHANGES.md`）；T5 p05 前缀=17 与 T4 长 prompt 日志逐 token 一致（同时验证 greedy 可复现）。
- 离线转换 attention 误差只覆盖 fp16→bf16 转换，不包含引擎 kernel 顺序差异，故只能作为差异来源的量化下界/解释，不能等同真机输出差异的完整度量。

### 5.5 `seal4_q4` 真机结果说明

- 4 条短 prompt（T=129–138 < 336，无 sealed block，全 raw FP16）`seal4_q4` 输出与 fp16 **64/64 完全一致**——符合「T<336 全 FP16 原值」的参数语义，也验证了 raw ring/gather 读取路径逐位正确。
- p05（337 tokens，触发首个 sealed block [16,144)）：首 token 与 fp16 相同（117341），随后分叉，equal 2/64（4-bit 有损量化 + attention 误差的观测表现；与 T4 `smoke_long_seal4_q4.log` 逐 token 一致）。
- p06（355 tokens，同样触发 sealed block 0）：**本次 64-token greedy 序列与 fp16 完全相同（64/64）**。该现象如实记录：引擎代码路径在 `T ≥ 336` 时确实 seal 了 block 0（`q4_sealed_block_count(355,16,128,192)=1`，`seal4_q4_write_chunk` 在 prompt 第二 chunk 调用 `seal4_q4_seal_blocks`），生成的贪心续写对该提示的 64 个 token 未发生翻转，不能据此推断 q4 无误差（离线 T3 对 p06 同层数据已测得 sealed 区重建与 attention 误差；真机 stdout 无内部 KV dump，未测引擎内注意力逐层误差）。
- 离线 T3 报告显示 p05/p06 sealed 区 K cosine 0.998668、V 0.999382，attention primary scope mean 0.017670/p95 0.055456；这些是离线全序列帧模拟口径，与真机 token 分叉观测相互独立、不可互相替代。

## 6. 限制、偏差与未测项

| 项 | 状态 | 说明 |
|---|---|---|
| 硬件/架构 | 仅测 sm86 | 本机 RTX 3080 20GB（sm86）；Hopper/Blackwell 等未测（W4 类/FP4 硬件能力无关，seal4 仅用 sm86 通用指令） |
| 模型 | 仅测 q36 GGUF Q4_K_XL | `/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`；其它模型/量化档、`head_dim≠256` 未测（后者仅 fail-fast 代码路径） |
| 样本量 | 6 prompts / 4 层 / 64 tokens / 1 次 greedy | prompt 集为 T1 金标准 6 条；attention 层取 10 个 QSA 层中的 4 个代表（3,15,27,39）；未覆盖全部 10 层、全部 40 层（GDN 无 KV）、未做多 seed/统计显著性检验 |
| 上下文长度 | 仅 2048 | `--max-context 2048`；**64K 长上下文吞吐/容量/精度未测**；长 prompt 仅 337/355 tokens（各 1 个 sealed block） |
| q4 长块覆盖 | 有限 | 默认参数下仅 p05/p06 各 1 个 sealed block；多块（k≥2）、RAW 溢出、周期边界未在真机覆盖（T3 离线/单测覆盖） |
| 引擎特性限制 | v1 不支持 | 单会话（`--batch>1` 拒绝）、无 MTP（`--mtp>0` 拒绝）、无 vision（拒绝）、无 `--kv-resident`/streaming、关闭 CUDA graph（`use_graph=false`）与 GDN checkpoint（`ckpt_n=0`）；16 例 fail-fast 已测 |
| q4 码表 | 外置文件 | `build/seal4/cptc_L10_b4_table.bin`（sha256 `faba490a…094720`，4096 B）未内嵌二进制；启动依赖相对路径或 `STRATA_SEAL4_TABLE` |
| `b_eff` 偏差 | 偏差登记 | 实测块级 3.7443 / held-out 行级 3.7363，低于论文 L=10 K4V4 参考 3.79；构造为固定 seed 标准正态源 + Viterbi k-means（无模型 KV/标定语料；未在评估后调参），目标 ≥3.5 pass |
| 性能 | 仅诊断、未优化 | 首版每层 attention 前重建 FP16 scratch（lossless CRC 为单线程 kernel），未与 GEMM 融合；吞吐随 CPU 专家池/系统负载波动（见 §5.3 诊断列）；**不作效果或性能验收** |
| 真机内部 KV 指标 | 未测 | T5 真机只取 banner/输出 token/耗时；seal4 模式不支持 `STRATA_KV_DUMP_DIR`（T1 dump 仅 fp16/fp32），引擎内逐层 attention 误差未直接 dump，引用的是 T3 离线全序列模拟读数 |
| `seal4_lossless` 转换误差 | 离线模拟口径 | 由 T1 dump 离线计算 fp16→bf16 转换的 attention 误差，不含 kernel 顺序差异；真机 token 差异为观测值 |
| 效果/质量验证 | 未做（范围外） | 无下游任务质量、困惑度或行为层评测；本报告仅为压缩格式指标 + 真机对照读数，**不得表述为效果验证** |
| 随机 BF16/均匀随机 | 仅离线 | 用于验证逃逸/RAW 回退与膨胀，非模型 KV 真实场景 |
| 未达项 | 无 fail/blocked（初版目标全 pass） | 若按论文 3.79 视为期望值则为偏差（已登记，不冒充通过）；64K 吞吐、多架构、全层覆盖等为未测项而非 pass |

## 7. 三段交付说明（已验证 / 仅诊断 / 未测-阻塞）

### 7.1 已验证（实体证据链）

1. **T1 金标准**：`data/generated/seal4/kv_dump/index.json` `all_pass=true`、`failures=[]`；6 runs × 4 层，tokens 130/129/138/130/337/355（chunks 1/1/1/1/2/2），模型 sha `55983c5a…fe9f1`；`metrics_selftest.json` 6/6 pass、复跑一致；`metrics_baseline.json` 基线已落盘。
2. **T2 无损 codec**：Python 18/18 checks、CUDA 单测通过；真实 KV 648 页 / 4,993,024 值 **100% bit-exact**（mismatched 0）；Python↔C++ 输出页逐字节一致；真实 KV 压缩比 **1.3024× ≥1.20× pass**；随机高斯 1.3187×、均匀随机 0.9981×（16/16 RAW）如实记录。
3. **T3 4-bit trellis**：Python 11/11、CUDA 97 checks/6 cases pass、Python↔CUDA 对比 6/6；高斯 `b_eff` 块级 3.7443/held-out 3.7363（≥3.5 pass，<论文 3.79 偏差登记）；真实 KV sealed 区 cosine K 0.998668/V 0.999382 ≥0.98 pass；attention mean 0.017670/p95 0.055456 ≤0.10/≤0.25 pass（primary scope）；压缩率稳态 3.8191×、p05 1.3896×/p06 1.3627×（公式=实际字节）。
4. **T4 引擎接线**（引用既有证据）：`strata-q36` 构建成功（sha `de5aafe8…df31fe`，构建日志）；`--kv fp16` 改前/改后 64/64 token 一致且 banner 不变；seal4 两模式冒烟 READY/生成正常；16 例错误路径全部 exit 2；T2/T3 单测重跑通过；备份/patch/VENDOR_CHANGES 齐全。
5. **T5 真机对照**：4 模式 × 6 prompts × 64 greedy tokens 全部 exit 0、gen=64、无 NaN/异常；两 seal4 模式 READY banner 报告 1.64 / 0.79 KiB per token per attention layer 与 capacity 2048 tokens；p05 与 T4 长 prompt 日志逐 token 一致；T1 dump/T4 冒烟既有文件未被覆盖。
6. **数字可追溯**：本报告所有数字均来自 `seal4_metrics.json` 所引用的 T1/T2/T3 JSON 或 T5 `accept_*.log`/`accept_summary.json`；sha256 见 §8；离线 lossless 转换指标由 `build/seal4/t5_metrics_merge.py` 从 T1 dump 复算，K+V 合并 MSE 与 T2 转换层读数一致。

### 7.2 仅诊断（不得作为效果/性能验收）

- 真机逐 prompt 的 `prompt_ms`/`gen_ms`/`tok/s` 与墙钟耗时（受 CPU 专家池、模型加载、系统负载影响；lossless 首版无优化）。
- 真机生成 token 序列与 fp16 的逐 token 一致率/分叉位置（greedy 输出一致性没有数学保证，只作行为观测；lossless 分叉来源已解释为 fp16→bf16 输入转换 + kernel 路径差异；q4 的 p06 64/64 一致是本次贪心观测，不代表无误差）。
- 离线 fp16→bf16 转换的 attention 误差（fp32 模拟，不是引擎 kernel 读数）。
- `--kv fp4` 真机仅作参照读数；T1 `q4_sim` 是 Python 模拟，非引擎 kernel 读数。

### 7.3 未测 / 阻塞 / 待主线程处理

- **未测**：非 sm86 架构；非 q36 GGUF Q4 模型；全部 10 个 QSA 层/全 40 层；64K 上下文吞吐/容量/精度；多块 sealed（k≥2）真机；引擎内逐层 KV/attention dump 对拍（seal4 模式不支持 KV dump）；长时间/多轮会话；下游质量/困惑度/行为层评测。
- **v1 明示不支持（非缺陷，fail-fast 已测）**：`--batch>1`、`--mtp>0`、`--vision`、`--kv-resident`/streaming、CUDA graph、多会话 `copy_session`。
- **阻塞/归属主线程**：本 subagent 不修改 `public/`、`tests/`、`vendor/strata`、spec 三件套与锚点，也不发起 GN-004；**当前 subagent 上下文无法拉起 GN-004**，请主线程在合适时机对本 T5 产出（本报告 + `seal4_metrics.json` + `accept_*.log` + `build/seal4/t5_*.py`）执行 GN-004 阶段审查或人工替代审查，并完成 `tasks.md` T5 / `checklist.md` F 段勾选、`current-note.md` 与 `.trae/documents/` 锚点同步。主线程还应运行 `python tools/check_public_contracts.py` 与 `pytest -q`（T5 未改动受控路径，未运行全量测试）。

### 7.4 交接状态（三值）

- T5 交付物（报告/JSON/日志/汇总）：**已闭合**（实体文件存在，sha256 见 §8）。
- T5 锚点同步 + GN-004 阶段审查 + checklist F 段勾选：**未闭合**（subagent 约束，待主线程执行）。
- 无「当前不可判定」项（所有 T5 读数均已落盘并可由引用 JSON/日志复核）。

## 8. 证据索引与 sha256

> 2026-12-20 晚注：本表在设计文档“实现回注”(W4)、T5b 补充测量、T9 VENDOR_CHANGES 追加后刷新了对应行并补 T5b 行；T5 阶段核心数据 JSON（`seal4_metrics.json`、`kvseal_codec.json`、`sealkv_codec.json`、`metrics_*`）sha 未变。

| 文件 | bytes | sha256 |
|---|---|---|
| `.trae/documents/20261220_模块0_seal4_KV压缩设计.md` | 35,678 | `be2f0f2e0f01355b7e79da832d016c4b47d31a560cd37895ec217e2b904c01e4` |
| `data/reports/seal4/seal4_impl_report.md`（本文件） | 见最终落盘 | 由主线程/校验时重算（自引用不写入文件） |
| `data/reports/seal4/seal4_metrics.json` | 103,604 | `dfc56e7c2ed350a5d0924ea06514a9a1e15b3d16361fbe1c7cb019ec3d6229c5` |
| `data/reports/seal4/accept_summary.json` | 125,001 | `2abf27b594eed0048c1968efa58538fdb0ba851bb17cf10deeaf1b14db1bc260` |
| `data/reports/seal4/accept_fp16.log` | 19,831 | `054b73f7a343e8c4099ae6aa369795b2d7dfedc34d5dfcf649b24f34eb9cdb9c` |
| `data/reports/seal4/accept_seal4_lossless.log` | 20,328 | `9e535fc9d995a85631205e38bf099bc27b344cbe882f8197fe89ba5845f1b223` |
| `data/reports/seal4/accept_seal4_q4.log` | 21,167 | `7d82e23de0080340856d3cd8908f209012a18701447fa2af542d4d704af6f999` |
| `data/reports/seal4/accept_fp4.log` | 19,979 | `24cc31b50962aa8b138fe97754989bd80dc2470aafe919a66293078a9524a44d` |
| `data/reports/seal4/kvseal_codec.json`（T2） | 255,608 | `d158170252a8f93a672a793f838bfa85f3b3928295c26f3c0756994d32de8c88` |
| `data/reports/seal4/sealkv_codec.json`（T3） | 173,141 | `864a38c9d261ed297fc4578c774e0fb6fc6742ff1a7d28ffd95c8fb508e04747` |
| `data/reports/seal4/metrics_baseline.json`（T1） | 129,422 | `957e437a85230e5e0affe531a505f553bd279559ca9951fee7b71b5c8ffa5b71` |
| `data/reports/seal4/metrics_selftest.json`（T1） | 6,926 | `8f07cd4cc1dc2c61d00a21455c0ce438bf8e99da196ada430c1d5a6c7c14a433` |
| `data/generated/seal4/kv_dump/index.json`（T1） | 30,363 | `d9924777d1ac998d72388f8a1946e79fe19ac79ec284956fb37c309f83197a99` |
| `build/seal4/prompts_golden_v1.json` | 7,782 | `cdf6bd64a690389c43e95ebed31afec072dc316ad226798756f482309252fbe1` |
| `build/seal4/cptc_L10_b4_table.bin` | 4,096 | `faba490a3485d35904aa4c4cbe463ccf569a54333f7a7f380ed686d1ad094720` |
| `build/seal4/cptc_L10_b4_table.json` | 32,977 | `d2fa5eac60b25c46b2b68fe593151b53010dc4937af30e56b2237ca79c790b03` |
| `build/engine/strata-q36` | 48,091,800 | `de5aafe81e6af00ab83e815c7a5272b8f0bf892c5c9529264277235876df31fe` |
| `engine_patch/vendor_seal4_20261220.patch` | 71,971 | `563a5ac891a1250353728a3db610e038796b123dcf7bf13629b51f7709cdea2f` |
| `engine_patch/vendor_seal4dump_t1_20261220.patch` | 16,438 | `fabaeb68b3da4bc9b06bc193ced4fe7afa69bfa4ebacdf89f22117913f63dd99` |
| `engine_patch/VENDOR_CHANGES.md` | 37,882 | `39dc56c5baefac2a53e953c793d9a61729b81096cc3ee043f33d06731aa051c3` |
| `data/reports/seal4/t5b_injection_consistency.json`（T5b） | 48,431 | `d6e8cf3236d6ea9bd5d3eeadf10c495223e5cfe93ad7db6abdc9f5bc9bd65b81` |
| `data/reports/seal4/t5b_injection_consistency.md`（T5b） | 6,613 | `5ce9409ecb9eca770677257dd0beb60f583c16d611e4823e81802e192e6b90e9` |
| `data/reports/seal4/t5b/exp_decode_dump.patch`（T5b 实验，未发布） | 3,166 | `8d0cec35095ac8401ef6613613ec1bdf9e1740d770d5bc1bce6f1eba452344b0` |
| `data/reports/release/strata_t5b_push.md`（T5b 钩子发布） | 1,672 | `2b8a683ab3167567473ad2578aa1f57fc39701d81b088d0ab74b13ca410ca0e1` |
| `engine_patch/vendor_t5b_decode_dump_20261220.patch`（T5b 钩子提交 diff） | 6,273 | `76cacfcd3f8bbd6b684717a10fa34650d772363a3d2f968928b62345e11773ac` |
| `data/reports/motivation_v2/strata_q36_build_seal4_20261220.log` | 3,804 | `aec76e28219b8c992a8c968383e718452296ec6a64ba2e2df2e14ae08b32b5d0` |
| `data/reports/seal4/smoke_errors.log`（T4） | 4,246 | `a7f7f6ecf297ecee621b508b610a7c2c74c41d495922f15c9f72973ed7b96fc0` |
| `build/seal4/kvseal_ref.py` | 33,655 | `170c2059f83d6d8c4797821cd91d299f92da9a0e85bc86882a7fac1a5389658b` |
| `build/seal4/sealkv_ref.py` | 57,231 | `6c09c76dd56e511a7c6abcd74d3f8f16dc6c1aedd48e98a2b22d388c63a323d1` |
| `build/seal4/metrics.py` | 27,773 | `73b236141d29898421631f59c7e2e5bffbabd83de04f447055c9ce5b7413a707` |
| `build/seal4/collect_kv_dump.py` | 11,953 | `09e6737573a31f778777e9481afc5faf5b7ca8b2f7f4e0fad69748b3f7099cf5` |
| `build/seal4/t5_accept.py` | 10,976 | `1e65fca05b0fc2d104ca7ae9682574a18cfca4a14dff3e5fe9d5f106ed20ea80` |
| `build/seal4/t5_metrics_merge.py` | 25,369 | `f3e372e9d7098bc672541d14ea991a008de3ca703995ca076d536ee5f9f3c639`（与 `seal4_metrics.json` `generated_by_sha256` 一致） |
| `data/generated/seal4/kv_dump/p01_zh_moon/manifest.json`（示例） | 9,124 | `a61a02d92521e790aa16e89911ed92d9b6e030cc04d8fb57500c7a8d9f0c49f6` |
| `data/generated/seal4/golden/manifest.json` | 2,875 | `ef8ec864e9f27975015f87c9bc9e0035bdbe8f221746cf551b10de8fa05093e3` |

- 6 条 prompt token 计数 / 完整 ids：`build/seal4/prompts_golden_v1.json`（原文本）+ `data/reports/seal4/accept_summary.json` → `prompts[].ids`（130/129/138/130/337/355）。
- 完整 64-token 输出序列：`accept_summary.json` → `modes.<kv>.runs[].gen_tokens` 与 `accept_<kv>.log` 的 `gen:` 行。
- GPU 复核：T5 结束后 `nvidia-smi`：GPU0 1131 MiB（T7 并行任务）、GPU1 17 MiB（空闲）；`pgrep -a strata-q36` 为空（无残留进程）。

### 三段交接（本报告自身）

#### (1) 工程过程

按顺序：T1 设计文档 + opt-in KV dump + 6 条真实 KV 金标准 + 指标框架（已完成，引用）→ T2 `seal4_lossless` 参考/CUDA + 读数 → T3 `seal4_q4` 参考/码表/CUDA + 读数 → T4 引擎接线/构建/冒烟/回归/错误路径 → T5（本任务）：确认 GPU1 空闲、写 `build/seal4/t5_accept.py`、GPU1 顺序执行 4 模式×6 prompts×64 greedy tokens（09:22:02–09:42:11，24 次引擎运行，日志 `accept_*.log`、汇总 `accept_summary.json`）→ 检查与 T4 p05 日志一致性 → 写 `build/seal4/t5_metrics_merge.py` 合并 T1/T2/T3 与 T5 读数并离线复算 lossless fp16→bf16 转换误差 → 输出 `seal4_metrics.json`（sha256 `dfc56e7c…29c5`）→ 写本报告 → 复核 GPU1 无残留、无失败项、既有证据未覆盖。

#### (2) 交接状态

- T5 报告与 `seal4_metrics.json`：**已闭合**（文件落盘、sha256 已记录、数字可由引用 JSON/日志复核）。
- 真机对照执行：**已闭合**（4 模式 × 6 prompts 全部 exit 0、gen=64、无 NaN/异常；两 seal4 模式 READY banner 正常）。
- T5 锚点（`current-note.md`、`.trae/documents/20261220_模块0_seal4_KV压缩接入.md`、spec `tasks.md`/`checklist.md` 勾选）与 GN-004 阶段审查：**未闭合（待主线程）**——本 subagent 按任务约束未改锚点/spec/vendor/public/tests，且 **subagent 上下文无法拉起 GN-004**；请主线程在合适时机对本 T5 产出执行 GN-004 阶段审查或人工替代审查，并回填 tasks/checklist。

#### (3) 最终结果

- 产物：`data/reports/seal4/seal4_impl_report.md`、`data/reports/seal4/seal4_metrics.json`（sha256 `dfc56e7c2ed350a5d0924ea06514a9a1e15b3d16361fbe1c7cb019ec3d6229c5`）、`data/reports/seal4/accept_summary.json`（sha256 `2abf27b5…bc260`）、`accept_{fp16,seal4_lossless,seal4_q4,fp4}.log`（sha256 见 §8）、`build/seal4/t5_accept.py`、`build/seal4/t5_metrics_merge.py`。
- 结论：T1/T2/T3 初版主目标全部 pass（b_eff 3.7443 低于论文 3.79 已登记偏差）；T4 回归/冒烟通过（引用）；T5 真机对照完成、全部运行正常；`seal4_lossless` 真机输出与 fp16 的差异已如实记录（分叉来源=fp16→bf16 转换 + kernel 路径差异，不写「完全一致」）；吞吐/耗时仅诊断；未测项与 v1 限制已列于 §6；无 fail/blocked 项。
