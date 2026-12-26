# T8 Humming 内核路径（W4A16 / W4A8 / W4A4）评测报告

> 生成日期：2026-12-20T02:02:27Z（UTC）  
> 任务：T8（依赖 T7 的 GSQ 4-bit compressed-tensors checkpoint 与环境/数据）。  
> 说明：本报告只记录本机实测；不伪造通过；W4A4 内核可运行但质量 fail 已如实标注；subagent 无法拉起 GN-004，需主线程审查。

## 1. 结论摘要

| 组合 | 选定格式（权重 + 激活） | 结论 | 关键读数 |
|---|---|---|---|
| **W4A16** | uint4（GSQ 4-bit，group 128，FP zero-point）+ **BF16** | **pass** | vs BF16：MSE 1.4109、cos 0.9375、PPL wt 39.733（+16.04%）；vs 反量化：MSE 0.00426、cos 0.99988、PPL +0.11% |
| **W4A8** | uint4（`--symmetric`）+ **INT8 dynamic per-token** | **pass（内核路径；质量轻度下降）** | vs BF16：MSE 1.7402、cos 0.9282、PPL wt 40.202（+17.42%）；vs 反量化：MSE 0.1760、cos 0.9928、PPL +1.29% |
| **W4A4** | uint4（`--symmetric`）+ **INT4 dynamic per-token** | **kernel ran / quality fail（不可用）** | 输出有限但 PPL wt 133593.98、MSE 24.04、cos 0.4390、top-1 0.0；naive per-token INT4 逐层误差 11–18% 累积 |
| FP8 / FP4 激活 | 备选 | **blocked（sm86 不支持）** | FP8 需 SM89+；FP4 需 SM100+/SM120；schema 兼容检查 False（未启动 kernel） |

- Humming 转换（默认 + `--symmetric`）与 `--verify-one` 单层对拍均完成：rel_max **1.111e-3**（阈值 5e-2，OK）。
- `humming-kernels` 版本：隔离 venv `/root/quant/venv` 的 **0.1.19**（`/opt/vv` 未修改）。
- 产物：`data/reports/weight_quant/humming_eval.json`（本报告结构化）、`humming_eval.md`（本文件）、`humming_e2e_eval.json`、`humming_layer_metrics.json`、日志 `data/reports/weight_quant/humming_*.log`。

## 2. 环境与版本

| 项 | 值 |
|---|---|
| 运行环境 | WSL Ubuntu-24.04，隔离 venv `/root/quant/venv`（未改 `/opt/vv`） |
| GPU | NVIDIA GeForce RTX 3080（sm86 / capability (8,6)），`CUDA_VISIBLE_DEVICES=0` |
| torch / CUDA | 2.11.0+cu130（cuda 13.0） |
| transformers / compressed-tensors | 5.8.1 / 0.15.0.1 |
| humming-kernels | **0.1.19**（`/root/quant/venv/lib/python3.12/site-packages/humming`）；与 `/opt/vv` 的 `layer.py` sha256 相同（只读核对） |
| GSQ / RCO commit | GSQ `03fc16484c369e3127225615d5e03e8d3a6043e3`（git status 干净）；RCO `9a1e09c0…`（未使用） |
| 模型 / 输入 checkpoint | `/root/quant/models/Qwen3-0.6B`（BF16 基线）；CT checkpoint `/root/quant/checkpoints/qwen3_06b_gsq4` |
| 环境检查日志 | `data/reports/weight_quant/humming_env_check.log` |

### 2.1 JIT 日志与缓存

- 缓存根路径：`/root/.humming/cache`；当前 kernel cache 目录 **119** 个（**100** 个含 `kernel.cubin`，**19** 个失败目录保留作证据）；launcher 构建目录 `/root/.humming/cache/launcher/py312_torch211_stable/7f505c95d2150083`。
- **首次 JIT 失败（已留真实日志）**：`nvrtc: error: failed to open libnvrtc-builtins.so.13.0.` → `NVRTC_ERROR_BUILTIN_OPERATION_FAILURE`（日志 `humming_jit_initial_failure.log`）。
- 解决：设置 `LD_LIBRARY_PATH=/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib`（venv 内 nvidia-cuda-nvrtc cu13 wheel 的 builtins 库），不修改 `/opt/vv` 或系统 CUDA。
- 首次成功后 kernel 进缓存；后续 `--verify-one` / 评测 / 逐层探针均从缓存或重新成功编译。

## 3. Humming 转换与单层对拍

### 3.1 转换命令

```bash
# 默认（保留 FP zero-point，用于 W4A16）
CUDA_VISIBLE_DEVICES=0 LD_LIBRARY_PATH=/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib:$LD_LIBRARY_PATH \
  /root/quant/venv/bin/python convert_to_humming.py \
  --in-dir /root/quant/checkpoints/qwen3_06b_gsq4 \
  --out-dir /root/quant/checkpoints/qwen3_06b_gsq4_humming \
  --verify-one '.*\.layers\.0\.mlp\.gate_proj'
# 对称（去掉 zero_point，用于 W4A8/W4A4 的 int8/int4 激活）
... --out-dir /root/quant/checkpoints/qwen3_06b_gsq4_humming_sym --symmetric --verify-one '.*\.layers\.0\.mlp\.gate_proj'
```
- 一键脚本：`build/weight_quant/convert_humming_checkpoint.sh {default|symmetric|verify-only}`。
- 转换日志：`humming_convert_default.log`、`humming_convert_symmetric.log`（均 29 shards、84/84 层、effective-bit histogram `{4: 84}`，exit 0）。

### 3.2 转换产物与 config

| 检查点 | 路径 | 字节 | config sha256 | quant_method | zero_point |
|---|---|---|---|---|---|
| 默认布局 | `/root/quant/checkpoints/qwen3_06b_gsq4_humming` | 1131153778 | `cc663c99f6b15f9b…` | humming | has=True / fp=True |
| 对称布局 | `/root/quant/checkpoints/qwen3_06b_gsq4_humming_sym` | 1127009025 | `3b86ffd998f866e6…` | humming | has=False / fp=False |

### 3.3 `--verify-one` 单层对拍

| 模式 | symmetric_out | 层 | info | forward max_abs | mean | rel_max | 阈值 5e-2 |
|---|---|---|---|---|---|---|---|
| 默认 | False | `model.layers.0.mlp.gate_proj` | effective_bits=4, code 0..15, zero_fp=8.0 | 0.000488 | 3.5450e-08 | **0.001111** | OK |
| --symmetric | True | `model.layers.0.mlp.gate_proj` | effective_bits=4, code 0..15, zero_fp=8.0 | 0.000488 | 3.5450e-08 | **0.001111** | OK |

### 3.4 关键版本差异（如实记录）

- GSQ `convert_to_humming.py` 写出的 `dynamic` 映射键为 `-:<regex>`（注释称其为 per-layer override）；但 **humming 0.1.19** `layer.py:478-485` 把 `-:` 当排除断言、`+:` 才当 override。因此 **未** 使用 `HummingLayer.from_safetensors` 直接加载转换产物；评测脚本按 `--verify-one` 同路径手动构建 `HummingLayer`（`HummingWeightSchema` + `HummingInputSchema` + 直接读 tensor）。
- 转换检查点保持 convert_to_humming.py 原样未修改；如需直接 `from_safetensors`，需把 `dynamic` key 前缀改为 `+:`（Issue T8-I2）。

## 4. 端到端评测（同 T7 口径）

- Prompt：`build/weight_quant/eval_prompts_v1.json`（8 条中英，130 token positions，vocab 151,936）。
- PPL：wikitext-2 test 8191 targets（8192 tokens，stride 512，16 窗）+ c4 validation 8×512（4088 tokens）。
- logits 以 float32 比较；MSE = `mean((logits_q - logits_ref)^2)`（全部 130×151936 元素）；cosine = 逐 token 位置余弦。
- 脚本：`build/weight_quant/eval_humming_model.py`；日志 `humming_e2e_eval.log`；明细 `humming_e2e_eval.json`。

### 4.1 logits 对比

| 对比 | MSE | cosine mean | cosine min | max abs | top-1 一致 |
|---|---|---|---|---|---|
| CT 反量化 vs BF16 基线（复核 T7） | 1.410553 | 0.937612 | 0.514467 | 12.7070 | 0.7769 |
| W4A16 (Humming bf16) vs BF16 基线 | 1.410879 | 0.937495 | 0.513939 | 12.6953 | 0.7923 |
| W4A16 vs CT 反量化 | 0.004262 | 0.999876 | 0.999498 | 0.8750 | 0.9846 |
| W4A8 (INT8 dyn per-token) vs BF16 基线 | 1.740163 | 0.928180 | 0.489338 | 13.9492 | 0.7692 |
| W4A8 vs CT 反量化 | 0.175957 | 0.992774 | 0.936209 | 5.7812 | 0.8923 |
| W4A4 (INT4 dyn per-token) vs BF16 基线 | 24.043864 | 0.439046 | -0.149596 | 30.2500 | 0.0000 |
| W4A4 vs CT 反量化 | 21.894540 | 0.523073 | -0.135836 | 29.6250 | 0.0000 |

### 4.2 PPL

- **wikitext2**：BF16 34.2395；dequant 39.6902 (15.92%)；W4A16 39.7327 (16.04%)；W4A8 40.2023 (17.42%)；W4A4 133593.9810 (390075.55%)
- **c4_validation_8x512**：BF16 29.6566；dequant 33.4185 (12.68%)；W4A16 33.3864 (12.58%)；W4A8 33.6840 (13.58%)；W4A4 54646.5498 (184164.19%)

### 4.3 有限性与显存/耗时（仅诊断）

- 有限性：`finite_all=True`（W4A16/W4A8/W4A4 全部 logits / PPL 前向 NaN/Inf 计数为 0；W4A4 虽有限但质量 fail）。
| 路径 | load_s | eval_s | max alloc MiB | max reserved MiB |
|---|---|---|---|---|
| BF16 基线 | 7.86 | 4.57 | 2119.24 | 2680.0 |
| CT 反量化 | 2.13 | 3.85 | 2415.99 | 3030.0 |
| Humming W4A16 | 8.20 | 9.58 | 2047.4 | 2600.0 |
| Humming W4A8 | 7.52 | 10.49 | 2045.08 | 2616.0 |
| Humming W4A4 | 9.89 | 9.97 | 2046.08 | 2616.0 |

> 说明：Humming 路径 load 时间包含 84 个 Linear 的 tensor 转换 / transform（首次运行还含 JIT 编译时间，后续缓存命中会更快）；单次测量仅诊断。

## 5. 逐组合结论与逐层探针

逐层探针：`build/weight_quant/eval_humming_layers.py` → `humming_layer_metrics.json`。8 个代表性 MLP Linear（layer 0/7/14/21/27，覆盖 gate/up [3072×1024] 与 down [1024×3072]），输入 `x ~ N(0, 0.05²)` [16, K] bf16（与 GSQ `--verify-one` 一致）；参考 `W_deq` 为 CT 反量化参考，`y_ref = x @ W_deq^T`，`y_aq = sim_aq(x) @ W_deq^T`（模拟对称 per-token absmax/qmax，qmax=127/7）。

### 5.1 W4A16（4-bit 权重 + BF16 激活）— pass

- 选定格式：uint4 权重（GSQ 4-bit，group_size=128，effective bits=4，默认 FP zero-point 布局）+ BF16 激活。
- 端到端：相对 BF16 基线 MSE 1.4109 / cosine 0.9375 / PPL wikitext 39.733（+16.04%）、c4 33.386（+12.58%）；相对 T7 反量化路径 MSE 0.004262 / cosine 0.999876 / top-1 一致 0.9846 / PPL +0.11%（wikitext）、-0.10%（c4）。
- 逐层：rel_max vs 权重参考 2.10e-3 ~ 5.79e-3（cosine ≥ 0.999995），全部 finite；与 verify-one 量级一致。
- 显存/耗时诊断：load 8.20 s / eval 9.58 s / max alloc 2047.4 MiB（含首次 JIT 与 84 层 transform）。
- 限制：FP16 激活未做端到端评测；仅 MLP 84 个 Linear 为 4-bit（attention/embed/norm/lm_head BF16）；不宣称无损。

### 5.2 W4A8（4-bit 权重 + INT8 激活）— 内核路径 pass（质量轻度下降）

- 选定格式：INT8 激活，`InputQuantizationMode.dynamic_token`（per-token absmax scale，as_dtype=float32）；权重使用 `--symmetric` 检查点（uint4 offset-binary，无 zero_point）。
- 支持性：`is_humming_schema_compatible` on sm86 = True；LayerConfig：`a_dtype=int8, b_dtype=uint4, use_ldmatrix_dequant=True, use_flat_weight=True`。
- 端到端：相对 BF16 基线 MSE 1.7402 / cosine 0.9282 / top-1 0.7692；相对反量化路径 MSE 0.1760 / cosine 0.9928 / top-1 0.8923；PPL wikitext 40.202（+17.42% vs 基线，+1.29% vs 反量化）、c4 33.684（+13.58% vs 基线，+0.80% vs 反量化）；finite=true（0 NaN/Inf）。
- 逐层：rel_max vs 权重参考 7.03e-3 ~ 1.40e-2（cosine ≥ 0.999957）；vs 模拟动态量化参考 2.62e-3 ~ 5.83e-3；模拟激活量化单独误差 6.55e-3 ~ 1.04e-2。
- **blocked 证据（替换布局）**：默认 FP-zero-point 检查点 + INT8 激活在 sm86 JIT 编译失败：`loader_bzp.cuh(64): static_assert(ElementA::kBits == 16)` → `NVRTC_ERROR_COMPILATION`（`humming_layer_metrics.json` combo `W4A8_int8_fp_zeropoint`；编译错误原文见 `humming_layer_metrics.log`）。回退：使用 `--symmetric` 检查点（已采用）。
- 限制：只测 naive dynamic per-token；未测 per-group/静态校准/Hadamard；不宣称无损。

### 5.3 W4A4（4-bit 权重 + INT4 激活）— 内核可运行但质量 fail（不可用）

- 选定格式：INT4 激活，`InputQuantizationMode.dynamic_token`；权重 `--symmetric` 检查点；sm86 schema 兼容=True；LayerConfig：`a_dtype=int4, b_dtype=int4`（同 4-bit 时 KernelConfig 选择 signed int4），`use_ldmatrix_dequant=False, use_flat_weight=True`。
- 端到端：84/84 MLP Linear 前向完成，logits/PPL 无 NaN/Inf；但 **logits MSE 24.0439 vs BF16、cosine mean 0.4390、top-1 一致率 0.0**；**PPL wikitext 133,593.98（mean_nll ~11.80）、c4 54,646.55**。
- 逐层：rel_max vs 权重参考 0.1204 ~ 0.1793（cosine ~0.988–0.990）；vs 模拟 per-token absmax/7 INT4 参考 0.0230 ~ 0.0488；模拟激活量化单独误差本身 0.1124 ~ 0.1818。说明内核与动态 INT4 语义基本一致，质量崩溃来自 naive per-token INT4 激活量化过粗，经 84 层累积放大。
- 结论：**W4A4（INT4 dynamic per-token）内核端到端可运行但质量 fail，不得作为通过交付**；未用 b_eff/离线量化冒充。
- 备选 FP4（e2m1/e0m3）在 sm86 上 schema 兼容=False（需 SM100+ UMMA 或 SM120）；FP8 需 SM89+。Unblock Condition 见 §6。

## 6. 支持矩阵、Blocked / Unblock Condition

| 激活格式 | sm86 schema 兼容 | 需最低 SM | 本机结论 |
|---|---|---|---|
| BF16（W4A16） | True / sym True | SM80+ | **pass** |
| INT8（W4A8） | True | SM75+ | **pass（内核路径）**；需 symmetric 检查点 |
| INT4（W4A4） | True | SM75+ | 内核可运行，**质量 fail** |
| FP8 e4m3 / e5m2 | False / False | **SM89+**（Ada/Hopper） | blocked（本机 sm86） |
| FP4 e2m1 / e0m3 | False / False | **SM100+（UMMA）/ SM120（MMA）** | blocked（本机 sm86） |

**Unblock Condition：**
- **W4A4（FP4 激活，e2m1/e0m3）**：需要 Blackwell 级 GPU：SM100+（UMMA 路径，如 B200/GB200 数据中心 Blackwell）或 SM120（消费/工作站 Blackwell），并确认 humming-kernels 0.1.19 FP4 内核可编译/通过精度验证；本机 sm86 不可用。
- **W4A8（FP8 激活，e4m3/e5m2）**：需要 SM89+ GPU（Ada / Hopper，如 L40S/H100）；本机 sm86 不支持。
- **W4A4（INT4 激活）可用质量**：需改进激活量化方案（如 group-wise 动态量化 / Hadamard 旋转 / 校准静态 scale，参考权重侧 group 128 或 GSQ 的平滑思路），并在本机/目标卡验证；当前 naive per-token INT4 不可用。
- **W4A8 + 默认 FP-zero-point 布局**：使用 --symmetric 检查点即可在本机通过（已实现 W4A8）；或等待 Humming 支持 8-bit 激活的 zero-point BZP loader（解除 loader_bzp.cuh:64 kBits==16 限制）。
- **from_safetensors 直接加载转换产物**：GSQ 转换器改为写出 '+:' dynamic 前缀，或使用与 converter 匹配的 humming 版本；当前用显式 schema 手动构造替代。
- **NVRTC builtins 缺失**：运行环境设置 LD_LIBRARY_PATH 包含 venv 的 nvidia/cu13/lib（或安装系统级 CUDA NVRTC builtins）；已解决。
- **35B（Qwen3.6-35B-A3B）GSQ + Humming**：GSQ 4-bit 自动量化需 4×H200 级（见 T7 35B 脚本）；之后可按本 T8 流程转换与评测（W4A16 首选，W4A8 INT8 次选；W4A4 视激活方案/FP4 硬件）。本机未执行。

**源码证据位置（只读检查，venv 0.1.19 与 /opt/vv 相同）：**
- `schema_dtype_min_sm`：`/root/quant/venv/lib/python3.12/site-packages/humming/schema/humming.py:473-513（is_humming_schema_compatible；dtype_min_sm_version_map float8e4m3/e5m2:89, float4e2m1/e0m3:100）`
- `kernel_check_dtype`：`/root/quant/venv/lib/python3.12/site-packages/humming/kernel/humming.py:427-445（float4e2m1: 100 if UMMA else 120; float8e4m3: 89）`
- `ldmatrix_dequant_path`：`/root/quant/venv/lib/python3.12/site-packages/humming/config/config.py:137-147（use_ldmatrix_dequant 需无 zero_point 且 sm>=75；int4 weight 条件）`
- `bz_static_assert`：`/root/quant/venv/lib/python3.12/site-packages/humming/include/humming/memory/s2r_loader/loader_bzp.cuh:64（static_assert(ElementA::kBits == 16)）`
- `from_safetensors_dynamic`：`/root/quant/venv/lib/python3.12/site-packages/humming/layer.py:478-485（'-:' 为排除、'+:' 为覆盖；GSQ 转换器写出 '-:'）`

## 7. 限制与诚实边界

- 本机 2×RTX 3080（sm86，20GB），仅使用 GPU0；未验证 Hopper/Blackwell（SM89+/SM100+/SM120 格式）与 FP8/FP4 内核。
- GSQ 4-bit 模型为 smoke/verify 规模（T7：num_epochs=1、32 样本、仅 MLP 84 Linear），指标只用于路径验证，不代表生产质量。
- 端到端评测固定 prompt 8 条/130 positions；PPL 使用 wikitext-2 8192 tokens 与 c4 val 8×512；不是基准复现。
- W4A16 激活选 BF16；FP16 未做端到端评测（同支持矩阵可用）。
- W4A8/W4A4 激活量化按 Humming 0.1.19 的 dynamic per-token 语义；未测 group-wise/静态校准/Hadamard 变体。
- 逐层探针使用确定性随机激活（x~N(0,0.05²)，同 GSQ --verify-one），非真实隐藏状态；真实端到端指标以 humming_e2e_eval.json 为准。
- 显存/耗时仅单次诊断（例如 humming bf16 load 8.20s / eval 9.58s / max alloc 2047.4 MiB），不作效果结论。
- 反量化路径与 Humming 路径均属有损量化路径，不宣称无损；W4A4 不得视为通过。
- subagent 上下文无法拉起 GN-004 独立审查；请主线程在合适时机对 T8 产出执行 GN-004 审查或人工替代审查。

## 8. vendor/strata 后续适配条件登记（本轮不实现）

> 本轮不实现 vendor/strata（GGUF C++ 引擎）的 GSQ/Humming 适配；GGUF 引擎不依赖 Humming。以下为后续适配条件登记（T10/后续任务引用）。

- **V-1 权重格式接入路径**：GSQ 产物是 compressed-tensors pack-quantized（uint4 group 128 symmetric + per-group scale），Humming 布局为 int32 packed weight + weight_scale + (零或 FP) zero_point。vendor/strata 当前仅读 GGUF 量化格式；需新增 weight provider/adapter（转换器或加载期转换），最小可行方案是加载期反量化到 BF16/FP16（对应 W4A16 语义），但会失去 4-bit 显存/带宽收益。
- **V-2 内核调用 vs 反量化路径决策**：两条路线需人类/架构决策：(a) dequant-on-load（不引入 Humming 依赖，vendor 内部按 BF16 权重运行）；(b) 引入 humming-kernels 0.1.19 内核（需处理 C++/CUDA 调用封装、JIT/NVRTC 缓存与 LD_LIBRARY_PATH、Apache-2.0 许可随包声明）。
- **V-3 W4A8/W4A4 激活量化**：若 vendor 支持 W4A8（INT8 dynamic per-token），需在引擎 MLP 前向接线激活量化与反量化/组合内核；当前 T8 仅在 PyTorch/Python 层验证（INT8 可用、质量 +1.3% PPL vs dequant）；W4A4 因 naive INT4 质量 fail 不建议在 vendor 适配前投入。
- **V-4 构建/分发与默认路径不变**：新特性必须 opt-in（如 --weight-quant gsq4_humming），默认 GGUF 路径逐字节不变；JIT 缓存/NVRTC 依赖需在安装说明中交代（或预编译 cubin）；不得修改 public/ 契约。
- **V-5 模型/层映射与验证口径**：Qwen3-0.6B GSQ 只量化 MLP 84 个 Linear（gate/up/down），attention/embed/norm/lm_head 保持 BF16；Qwen3.6-35B-A3B 为 MoE 混合架构，GSQ 需 4×H200 级，vendor 适配需另行设计 MoE 路由层权重加载与验证口径（复用 T8 的 logits MSE/cosine/PPL 口径），并保留回退路径（反量化或原 GGUF）。

## 9. 证据索引与复现

| 文件 | 字节 | sha256（前 16） |
|---|---|---|
| `build/weight_quant/convert_humming_checkpoint.sh` | 2603 | `095168cfec061a0f…` |
| `build/weight_quant/eval_humming_model.py` | 38419 | `35702848d2bf4017…` |
| `build/weight_quant/eval_humming_layers.py` | 17224 | `71898460f6d3d62c…` |
| `build/weight_quant/finalize_t8.py` | 58298 | `05cafdff807ecd25…` |
| `data/reports/weight_quant/humming_verify_one_default.log` | 581 | `5840a672d6106c65…` |
| `data/reports/weight_quant/humming_verify_one_symmetric.log` | 581 | `a5408fdaf58d1ad2…` |
| `data/reports/weight_quant/humming_convert_default.log` | 3339 | `174a35e1ccf5a2de…` |
| `data/reports/weight_quant/humming_convert_symmetric.log` | 3347 | `0761ea5397279cdc…` |
| `data/reports/weight_quant/humming_jit_initial_failure.log` | 8232 | `6d2a98aa4b1a057b…` |
| `data/reports/weight_quant/humming_env_check.log` | 1844 | `28a6bd54b45a8cb6…` |
| `data/reports/weight_quant/humming_e2e_eval.log` | 2507 | `2a2ec08ea32ee5fa…` |
| `data/reports/weight_quant/humming_e2e_eval.json` | 36082 | `b58a92bb5b45332e…` |
| `data/reports/weight_quant/humming_layer_metrics.log` | 76302 | `931ba03aee1f4bd4…` |
| `data/reports/weight_quant/humming_layer_metrics.json` | 54032 | `9a8e023c76747da4…` |

复现命令（WSL，root）：
```bash
export LD_LIBRARY_PATH=/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib:$LD_LIBRARY_PATH
bash /mnt/c/CX-S/build/weight_quant/convert_humming_checkpoint.sh default
bash /mnt/c/CX-S/build/weight_quant/convert_humming_checkpoint.sh symmetric
CUDA_VISIBLE_DEVICES=0 /root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/eval_humming_model.py \
  --ct-dir /root/quant/checkpoints/qwen3_06b_gsq4 \
  --base-model /root/quant/models/Qwen3-0.6B \
  --act-modes bf16 int8 int4 \
  --out /mnt/c/CX-S/data/reports/weight_quant/humming_e2e_eval.json
CUDA_VISIBLE_DEVICES=0 /root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/eval_humming_layers.py \
  --out /mnt/c/CX-S/data/reports/weight_quant/humming_layer_metrics.json
/root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/finalize_t8.py
```

## 三段交接（rules-5）

### (1) 工程过程

读取 T8 任务定义（tasks.md T8 / checklist I 段 / spec 工作流 C / AC-13）与 T6/T7 落盘产物（env_manifest.json、env_check.json、gsq_small.json/.md、gsq_small_dequant_eval.json、README_pipeline.md）→ 只读检查 `/root/quant/venv` 的 humming 0.1.19 支持矩阵与图层 API（schema/humming.py、config/config.py、kernel/humming.py、layer.py、transform.py、loader_bzp.cuh）→ 确认 GPU0 空闲（~1.1 GiB 已用）→ 首次 `--verify-only` 暴露 NVRTC builtins 缺失并定位到 venv nvidia cu13 wheel，设置 LD_LIBRARY_PATH 后 `--verify-one` 默认/`--symmetric` 均通过（rel_max 1.111e-3）→ 运行 `convert_to_humming.py` 生成 `/root/quant/checkpoints/qwen3_06b_gsq4_humming`（默认 FP zero-point）与 `..._humming_sym`（`--symmetric`），84/84 层 effective bits=4 → 发现 0.1.19 `from_safetensors` 的 `-:`/`+:` dynamic 语义与 GSQ 转换器不一致 → 编写 `eval_humming_model.py`（手动构建 HummingLayer；BF16 基线 + CT 反量化 + W4A16/W4A8/W4A4 端到端，同 T7 的 logits MSE/cosine/top1 与 PPL 口径）并在 GPU0 跑通三模式 → 编写 `eval_humming_layers.py` 做 8 个代表性 Linear 的逐层误差与 sm86 支持矩阵检查（同时留下 FP-zero-point + INT8 的 JIT 失败证据与 FP8/FP4 不兼容证据）→ 捕获真实 NVRTC 首次失败日志与 env check 日志 → 编写 `finalize_t8.py` 生成 `humming_eval.json` + `humming_eval.md`（含 Unblock Condition 与 vendor/strata 后补条件）。

### (2) 交接状态

- T8 各项状态：转换与 `--verify-one` = **已闭合**；`humming-kernels` 版本/JIT 日志 = **已闭合**；W4A16 端到端 = **已闭合（pass）**；W4A8（INT8 dynamic per-token）= **已闭合（内核路径 pass，质量轻度下降）**；W4A4（INT4 dynamic per-token）= **已闭合（kernel ran / quality fail，不计为通过；FP4/FP8 在 sm86 blocked 已记录）**；报告与 JSON = **已闭合**（`humming_eval.json/.md`）；vendor 后补条件 = **已登记（未实现，按授权）**。
- 未闭合/待主线程：GN-004 独立审查（本 subagent 无法拉起）；T9 发布可引用本报告；GPU0 结束后无残留进程（见交接结果）。
- 上下文：无未落盘临时状态；所有数字来自 `data/reports/weight_quant/` 落盘 JSON 与日志。

### (3) 最终结果

- 转换：`/root/quant/checkpoints/qwen3_06b_gsq4_humming`（1,131,153,778 B，config sha `cc663c99…`）、`/root/quant/checkpoints/qwen3_06b_gsq4_humming_sym`（1,127,009,025 B，config sha `3b86ffd9…`）；`--verify-one` rel_max **1.111e-3**（两次均 OK）。
- W4A16：vs BF16 MSE 1.410879 / cos 0.937495 / PPL wt 39.7327（+16.04%）/ c4 33.3864；vs 反量化 MSE 0.004262 / cos 0.999876 / top-1 0.9846 / PPL +0.11%；finite=true。
- W4A8（INT8 dyn per-token，symmetric）：vs BF16 MSE 1.740163 / cos 0.928180 / PPL wt 40.2023（+17.42%）/ c4 33.6840；vs 反量化 MSE 0.175957 / cos 0.992774 / top-1 0.8923 / PPL +1.29%；finite=true。
- W4A4（INT4 dyn per-token，symmetric）：内核端到端可运行且 finite=true，但 vs BF16 MSE 24.043864 / cos 0.439046 / top-1 0.0 / PPL wt 133,593.98 / c4 54,646.55 → **质量 fail**；FP8/FP4 在 sm86 blocked（SM89+/SM100+/SM120）。
- 版本/JIT：`humming-kernels 0.1.19`；首次 JIT 因缺 `libnvrtc-builtins.so.13.0` 失败，已通过 LD_LIBRARY_PATH 解决；缓存 119 目录/100 cubin/19 failed dirs。
- 报告/JSON：`data/reports/weight_quant/humming_eval.json`、`humming_eval.md`；精细化读数：`humming_e2e_eval.json`、`humming_layer_metrics.json`；脚本：`build/weight_quant/{convert_humming_checkpoint.sh,eval_humming_model.py,eval_humming_layers.py,finalize_t8.py}`；日志：`data/reports/weight_quant/humming_*.log`。
- 结论：W4A16 pass；W4A8 内核路径 pass（质量可控）；W4A4 诚实标质量 fail + 硬件/方案 Unblock；vendor/strata 后补条件已登记；未伪造通过；`/opt/vv` 未改。
