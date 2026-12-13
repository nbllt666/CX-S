# Qwen3.6 / Qwen4 35B-A3B 独立推理服务与动机注入工程实现文档 v4.0

| 项 | 值 |
|---|---|
| 版本 | **v4.0**（独立推理服务定稿版；取代 v3.18 的 125B 单机叙事） |
| 日期 | 2026-12-05 |
| 上游基线 | `Qwen3.8-Flash-Next_低延迟动机注入_工程实现文档 v3.18`（归档于 `docs/legacy/`） |
| 目标模型 | `Qwen/Qwen3.6-35B-A3B`（tag `qwen3.6:35a3b`）、`Qwen/Qwen4-35B-A3B`（tag `qwen4:35a3b`） |
| 推理引擎 | Strata（vendor pin `f73230dbdb1834a02c9aca7eb00b7eb1f5c150a0`）：`strata-q4-lite`（Qwen4）/ `strata-q36`（Qwen3.6） |
| 次引擎 | vLLM（gate 后启用：仅推理 parity；真注入实验性） |
| 硬件基线 | 2 × RTX 3080 20G（sm_86，共 40G 显存）、128GB RAM、无 NVLink、WSL2 Ubuntu-24.04 + CUDA 13.3 |
| 交付形态 | 独立进程服务 `cx_serve`（OpenAI 兼容）+ 引擎补丁 `engine_patch/` + 契约库 `cx_steer` |
| 硬约束 | 单会话常驻、`restore_calls=0`、注入仅 `generation_only`、恒等轮同形状逐 bit 一致、A10 范数上界 |

---

## 0. 定位与范围

**定义**：在本机两卡 40G 显存内，用 Strata 真实加载 Qwen3.6-35B-A3B 与 Qwen4-35B-A3B，对外提供 OpenAI 兼容推理服务；请求可携带 `steer` 字段，经 `cx_steer` 编译为 flat 注入单元，由改造后的 Strata 引擎在残差流上真实注入；无 steer 轮与未注入路径逐 bit 一致。

**覆盖**：模型档案与 compat 哈希链、Strata vendor/构建/启动、模型包下载与校验、独立服务（进程托管 / 流式 / TTFT / 审计）、`STEER` 行协议 v1、cvec 注入路径扩展（Step 1–9）、离线标定与回放（沿用）、验收与双引擎 gate。

**不覆盖**：模型训练 / 微调、TTS / 前端 / ASR、多 agent 并发 session（单 session 单槽位）、Qwen4 视觉（Vision.strata 可选，首版不启用）、vLLM 真注入的强制交付。

**与 v3.18 的关系**：保留其数值契约（Step 1–9、clamp 语义、审计字段、A9/A9b/A10、回放 17 字段、compat 不匹配降级恒等），**删除**其 125B / 48 层 / hidden 2560 / 111.33GB / PLE 28.8GB / 176B / 60ms 预算 / 256GB RAM / 2080Ti / NVLink 等全部旧基线数字。

### 0.1 文档问题处置（v3.18 → v4.0）

| # | v3.18 问题 | v4.0 处置 |
|---|---|---|
| D1 | 架构常数（48 层 / 2560 / hc=4）全文硬编码，换模型即失效 | 全部由 `ModelProfile` 注入；两模型 40 层 / 2048；qwen3.6 单流、qwen4 四流 |
| D2 | `write_weight[4]`、`ℝ^{4×2560}`、`omega_tilde_layer[48][4]` 写死流数 | 统一 `n_streams`（1 或 4）；单流退化 `ω̃={1.0}` |
| D3 | `layer%4==3→QSA` 命名、扫描集 `{28..42}`、层范围 `[4,44]` 越界 | 层组以 `profile.layer_types` 为准（full-attn `[3..39]`）；扫描集 GDN `{24,26,28,30,32,34,36,38}`、QSA `{23,27,31,35,39}`；P0 范围 `[4,38]` |
| D4 | §5.3 推导以 `Δp_a` 为对象，与 `compose_step` 最终式不一致 | 只实现最终式 `Δp = α_abs + (g−1)(p_dev−p̄)`，golden 测试固化 |
| D5 | `triggerable=false` 被读成"capping 不触发" | 定义仅表标定样本 p99≤0；τ=0 时 `q>0 ⇒ δ>0` 行为断言固化 |
| D6 | "三处调用点 / 两路产物"表述噪音 | 硬约束：`scalar_step.hpp` 单一 header、host/device 两路、A19 函数级对拍 |
| D7 | `mapping_GA` 映射缺失（v2.0 §8.2 未随文档） | `presets.default_mapping_ga()` 确定性默认映射，版本化进哈希链 |
| D8 | 旧 TTFT 45/60ms、显存账本、PLE/ngram 数字对新模型无效 | 全部删除；改为实测记录 + 初始目标（§11 A1） |
| D9 | 引擎假设为不可获得的私有构建（"cvec-hooks 分支 / 0.1.4x"） | 改为公开 Strata 源码 vendor + 固定 commit + 补丁清单 |
| D10 | 文档以"修订叙事"组织，正文残留大量已作废公式 | v4.0 按最终规范重写，作废分支只进测试（`tests/test_doc_invariants.py`） |

---

## 1. 目标与非目标

### 1.1 目标

1. **真实推理**：两模型均能在本机双卡上启动并产出 token；服务对外 OpenAI 兼容（含 SSE 流式）。
2. **真实注入**：`steer.enabled=true` 时，引擎在 `generation_only` 相位逐层执行残差流注入；`enabled=false` 时与未改造引擎**同形状重放逐 bit 一致**。
3. **可审计**：每轮写 `audit_logs.jsonl`（兼容 v3.18 §11 字段，五项哈希齐全）；引擎回传 `p_pre` 与 `hit_*` 汇总。
4. **可降级**：方向缺失 / τ 非法 / 编译失败 → 恒等继续，不阻塞对话，`audit.degraded=true`。
5. **可搬移**：服务、引擎补丁、脚本、配置无绝对路径依赖，可整体并入 CX-O。

### 1.2 非目标

- 不承诺 60ms 级 TTFT（新硬件/新模型重新实测，初版仅记录 p50/p95）。
- 不做跨请求任意前缀回滚（Strata 会话缓存由其自身管理，`restore_calls=0` 仅指本服务不主动 restore）。
- 不做多 agent 引擎级隔离（单 session 单槽位）。
- 不做 vLLM 真注入的硬性验收（gate 失败即回退 Strata）。

---

## 2. 部署基线

| 项 | 值 |
|---|---|
| GPU | 2 × RTX 3080 20G（sm_86，driver 617.42，无 NVLink） |
| RAM | 128GB（PLE 表 11.5GB + 专家常驻 + 服务） |
| OS / 构建 | Windows 11 + WSL2 Ubuntu-24.04；CUDA toolkit 13.3；cmake ≥3.24、Ninja、g++ 13 |
| 磁盘 | ≥150GB 空闲（两模型约 57GB + 构建产物 + 日志） |
| Python | 3.14（Windows 侧服务）；WSL 内 Python 仅构建/工具用 |
| 目录 | `cx_steer/`（契约库）、`cx_serve/`（服务）、`vendor/strata/`（引擎源码）、`engine_patch/`（补丁）、`scripts/`、`configs/`、`data/` |

---

## 3. 模型档案（唯一架构真相源）

数据来源：HF `config.json` 实拉（2026-12-05），由 `tools/fetch_model_meta.py` 对账。

| 字段 | Qwen3.6-35B-A3B | Qwen4-35B-A3B |
|---|---|---|
| tag | `qwen3.6:35a3b` | `qwen4:35a3b` |
| 层数 / hidden | 40 / 2048 | 40 / 2048 |
| 残差流 | **1**（无 hc） | **4**（hc_count=4，hc_lowrank=256） |
| 层型 | 30 linear + 10 full（`[3,7,…,39]`） | 30 linear + 10 full（`[3,7,…,39]`） |
| 专家 | 256，top-8，inter 512，shared 512 | 256，top-8，inter 512，shared 512 |
| 注意力 | 16 Q / 2 KV / head_dim 256 | 16 Q / 2 KV / head_dim 256 |
| 线性注意力 | 16 K heads / 32 V heads / 128 / conv4 | 同左 |
| PLE / n-gram | 无 | PLE@layer2（2048 维，conv4）+ n-gram 3（base 10M） |
| indexer | 无（纯 full attention） | budget 2048 / compress 4 / 4Q+1KV / 128 |
| 上下文 | 262,144 | 1,048,576 |
| MTP | 1 层 | 1 层（hybrid） |
| 词表 | 248,320 | 248,320 |

**契约派生**（`compat.json`）：`hidden_size/num_layers/hc_count/hc_lowrank/layer_types/qsa_layer_indices(=full_attention_layer_indices)/num_experts/experts_per_tok/vocab_size/max_position_embeddings/ple/ngram/indexer` + 哈希链（`dir_registry_sha256`、`mapping_GA_sha256`、`assistant_axis_sha256`（含 `tau_calib_meta_sha256` 第 4 项输入）、`omega_tilde_layer_sha256`、自哈希）。任一项不匹配 → 拒绝加载 steer 并降级恒等。

---

## 4. 引擎：Strata vendor、构建与启动

### 4.1 vendor 与构建

- 源码：`vendor/strata/`（pin `f73230db`，MIT）。
- Qwen4：`strata-q4-lite`（独立 CMake 工程）
  ```bash
  cmake -S engine/src/q4lite -B build-q4lite -G Ninja -DQ4LITE_CUDA_ARCH=86
  cmake --build build-q4lite -j
  ```
- Qwen3.6：`strata-q36`（engine 根，CUDA 开启）
  ```bash
  cmake -S engine -B build-q36 -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DSTRATA_ENABLE_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86
  cmake --build build-q36 --target strata-q36 -j
  ```
- 产物统一复制到 `build/engine/`；`scripts/build_engine.ps1` 负责 WSL 路径换算与幂等重建。
- CUDA 13.3 在 Linux 侧不受 Windows 的 VS 版本限制；**禁止** `--use_fast_math` / `-ffast-math`（标量核位级一致前提）。

### 4.2 模型包

| 模型 | 文件 | 大小 | 来源 |
|---|---|---|---|
| Qwen4 | `Qwen4-35B-A3B-Balanced.strata` | 22.64GB | `strata-engine/Qwen4-35B-A3B-Strata` |
| Qwen4 | `Qwen4-35B-A3B-PLE-Q4.gguf` | 11.52GB | 同上 |
| Qwen4 | `Qwen4-35B-A3B-MTP.strata` | 0.38GB | 同上 |
| Qwen3.6 | `Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf` | 22.85GB | `unsloth/Qwen3.6-35B-A3B-MTP-GGUF` |

Qwen4 用仓库 `SHA256SUMS.txt` 校验；Qwen3.6 自算 sha256 并冻结进 `data/models/manifest.json`。校验失败一律非零退出。

### 4.3 启动参数（基线，2026-12-05 实机核对）

Qwen4（`configs/models/qwen4_wsl.yaml`，q4lite 引擎）：
```json
{
  "exe": "C:\\Windows\\System32\\wsl.exe",
  "args": ["-d", "Ubuntu-24.04", "-u", "root", "--",
           "/mnt/c/CX-S/build/engine/strata-q4-lite",
           "--model", "data/models/Qwen4-35B-A3B-Balanced.strata",
           "--ple-gguf", "data/models/Qwen4-35B-A3B-PLE-Q4.gguf",
           "--gpu", "1", "--max-context", "2048", "--serve"]
}
```
Qwen3.6（`configs/models/qwen36_wsl.yaml`，q36 引擎）：
```json
{
  "exe": "C:\\Windows\\System32\\wsl.exe",
  "args": ["-d", "Ubuntu-24.04", "-u", "root", "--",
           "/mnt/c/CX-S/build/engine/strata-q36",
           "--native", "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf",
           "--gpu", "1", "--chunk", "2048", "--max-context", "2048",
           "--kv", "int8", "--mtp", "0", "--expert-vram", "8",
           "--steer-vectors", "data/generated/calib_qwen36/steer_vectors.json",
           "--serve"]
}
```
实机核对后的三条硬约束（与上面初稿的差异就地记在此处，不再改历史段落）：

- **`--mtp 0` 是带 steer 请求的前提**：注入只在 decode（单 token forward）相位生效，MTP 推测解码的 verify 窗口按契约不注入；`--mtp 2` 时 `injected_layers` 恒为 0（引擎会打一行 stderr 提示）。
- **权重必须能快读**：`--native` 指向 WSL ext4 副本（`/opt/models/`）。从 `/mnt/c` 的 9p 挂载流式读 22.85GB 会让 `wslservice.exe` 以 `0xc00000fd`（STATUS_STACK_OVERFLOW）崩溃、WSL 整机重启，引擎表现为静默退出 / exit 1；ext4 副本把 dense 加载从 38–50s 降到 8s。
- **`--gpu` 对 q36 不生效**：引擎实际落在 GPU0（验收账本里 GPU0 16.1GiB / GPU1 6.5GiB 为他方 VM）。多卡要显式 `CUDA_VISIBLE_DEVICES`。

初稿的 `--pack/--prefill/--expert-profile/--expert-cache/--spec/--vram-reserve-mib/--gpus` 组合未在本机跑通（加载期越过 VRAM 边界直接崩溃），已按上表的最小可用参数收敛；`--max-context` 也从 32768 降到 2048 做冒烟。确切参数以引擎 `--help` 与冒烟结果为准，差异记入 `configs/models/*.yaml` 注释与 `data/reports/acceptance_v4.0.md`。

### 4.4 引擎行协议（现有）

引擎以 stdin/stdout 行协议通信：`READY`（就绪）、`GEN`（请求）、`T`（token）、`DONE`（结束）、`STOP`（取消）、`PP`（prefill 进度）。服务层（`cx_serve/engine/line_protocol.py`）负责解析、超时与背压。**本版在此基础上新增 `STEER` 控制行（§7）**。

---

## 5. 独立推理服务 `cx_serve`

### 5.1 架构

```
CX-O / 客户端 ──HTTP──▶ cx_serve (FastAPI)
                         ├─ SteerAdapter（cx_steer）：steer 解析 / 编译 / 审计
                         ├─ EngineSupervisor：进程启动 / 健康 / 崩溃重启 / 优雅停机
                         ├─ Backend: StrataBackend（默认）| VLLMBackend（gate）
                         └─ 指标 / 审计落盘（data/reports、audit_logs.jsonl）
                                   │ stdin/stdout 行协议（READY/GEN/STEER/T/DONE/STOP/PP）
                                   ▼
                            Strata 引擎（2 × 3080）
```

### 5.2 HTTP 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/models` | 返回两模型档案（`id` = `qwen4:35a3b` / `qwen3.6:35a3b`，含 `context_length`、`n_streams`） |
| POST | `/v1/chat/completions` | OpenAI 兼容；`stream=true` 走 SSE；`steer` 顶层必填 |
| GET | `/healthz` | 服务 + 引擎状态、模型、compat 摘要 |
| GET | `/v1/metrics/ttft` | 最近 N 轮 TTFT 分项与 p50/p95（`basis="critical"`） |
| GET | `/v1/audit/recent` | 最近审计行（脱敏、可配置条数） |
| POST | `/v1/debug/steer` | 仅 `debug_mode=true` 注册；否则 404；体 = `steer` 字段内容 |

### 5.3 响应 `usage` 契约

```json
{
  "steer_ack": {"applied": true, "units": 2, "layers": 1, "kappa": 0.83,
                "dir_registry_sha256": "…", "device_flag": true},
  "ttft_ms": 842.3, "ttft_breakdown_basis": "critical",
  "ttft_breakdown_ms": {"queue": 1.2, "compile": 0.8, "engine_first_token": 840.3},
  "restore_calls": 0, "state_epoch": 17,
  "incremental_tokens": 0, "prefix_tokens_total": 0,
  "graph": "engine", "audit_truncated": false, "degraded": false
}
```
`ttft_breakdown_ms` 分项加总必须等于 `ttft_ms`（3 位小数）；不提供旧文档的 38.7ms 示例数值。

### 5.4 请求契约（沿用 v3.18 §10 并收敛）

- 顶层 `steer` **必须显式发送**；省略 → 400；`steer: null` ≡ `{"enabled": false}`；嵌套进 `sampling` → 400。
- 标准端点禁止系数类字段：`alpha_norm/g_raw/alpha_abs/g/kappa/coeff_override/mode/k_add/opposite` → 400。
- `layer`、`dirs[].id` 是选择符；`layer_group` 仅提示，服务端按 `profile.layer_types` 覆写并双写审计 `layer_group_requested/resolved`。
- `debug_mode=false` 时 `/v1/debug/steer` 不注册（404）；debug 允许 `coeff_override`（`kappa` 默认 1.0）。
- 系数全部服务端合成（decider → `mapping_GA` → `SteerCompiler`）；无系数 → DEGRADED 恒等、HTTP 200、`applied=false`。

---

## 6. steer 契约接入（复用 `cx_steer`）

编译链：`parse_steer → SteerCompiler.compile → SteerPlan（units + 三表 + epsilon）`。

- `group_resolved = profile.group_of(layer)`（full-attn → QSA，linear → GDN）。
- κ 只施加一次：`g_a = 1+κ(g_raw−1)`、`α_a = κ·α_norm·‖h̄‖`。
- clamp 边界：`g_a>1 → neg_finite`、`g_a<1 → pos_finite`、`g_a=1 → both`；边界值由 `clamp_bounds_from_inv_sigma()` 单一口径生成（`p̄ ± 3/inv_sigma`，binary32）。
- bipolar → 单单元；independent → A + derived B（`g_b=1/g_a`、`α_b=−k_add·α_a`、`g_raw=NaN`）。
- 输出约束：`write_weight` 长度 = `n_streams` 且 Σ≡1；`omega_tilde_layer[L][n_streams]` 空行 uniform；`tau_layer[L] ≥ 0` 有限。

---

## 7. `STEER` 行协议 v1（引擎改造契约）

### 7.1 控制行

```json
STEER {"v":1,"request_id":88421,"enabled":true,"n_streams":4,"hidden":2048,
       "epsilon":[0.05,0.05],
       "units":[{"layer":31,"dir_slot":3,"layer_group":1,"alpha_abs":0.12,"g":1.18,
                 "g_raw":1.24,"p_bar":0.10,"inv_sigma":2.0,
                 "clamp_lo":-1.40,"clamp_hi":1.6e38,
                 "write_weight":[0.3,0.4,0.2,0.1],"unit_role":0,"flags":1,
                 "pair_mode":0,"opp_unit_index":-1}],
       "omega_tilde_layer":[[0.25,0.25,0.25,0.25],"…48 行…"],
       "tau_layer":[0.5,"…48 项…"],
       "audit":{"enabled":true,"max_units":64,"max_tokens":4096}}
```
引擎回写 `STEER_OK {"request_id":…,"units":N,"loaded_dirs":M}` 或 `STEER_ERR {"code":…,"message":…}`；错误不打断会话，按恒等继续。

### 7.2 生命周期

| 阶段 | 动作 |
|---|---|
| COLD | 加载 `cx-o-vectors.gguf`：`direction.<slot>.<l>`（l∈[1,39]，`dir_count≤16`）与 `assistant_axis.<l>`（独立 key，不进 slot，layer 0 零行）；固定 GPU 表 `[num_layers][hidden]`、`[num_layers][n_streams]`、`[num_layers]` |
| 每请求 | `GEN` 前发 `STEER`；`enabled=false` 时只写开关（显式清除 sticky），不写 units |
| generation | 每层注入点执行 Step 1–9（§9）；`p_pre` 与 `hit_lo/hit_hi` 写 COLD 期固定审计缓冲 |
| DONE | 回传 `steer` 摘要：`clamp_hit_*`、`p_pre_abs_dev`（用引擎侧累计量）、`degraded`、`overflow` |

### 7.3 恒等与降级

- `enabled=false` 或 `units=[]`：kernel 整体不启动；同形状重放与未改造引擎逐 bit 一致。
- 方向缺失 / τ 非法 / units 超 `max_units`：`STEER_ERR` → 服务侧恒等 + `degraded=true`，对话继续。
- 审计缓冲溢出：`audit_truncated=true` + `audit_overflow_tokens`，不静默截断，该轮不进 A9/A10 样本。

---

## 8. 引擎改造清单（`engine_patch/`）

Vendored 源码之上**只允许**以下改动（补丁可重复应用，`apply.ps1` 校验上下文）：

1. `src/kernels/cuda/cvec.cu` / `include/strata/kernels/cvec.hpp`：新增 `steer_apply()` 入口（复用 cvec 注入点位置：FFN 写回后、hc combine 后），参数为 `SteeringSpecView<MAX_STREAMS>`；Step 1–9 实现；保留原 `cvec_apply()` 路径不动（`--cvec-mode add|project` 兼容）。
2. `src/program/generate.cpp`（serve 循环）：解析 `STEER` 行 → CPU 校验 → 拷入固定 GPU 地址；`GEN` 时按 request_id 绑定；`DONE` 汇总审计。
3. `src/q4lite/q4_serve.hpp` 与 `src/qwen35/q36_engine.cu`：把 `STEER` 行接入各自 serve 循环（两引擎共用 `engine/src/steer/steer_protocol.*` 新文件）。
4. `engine/src/steer/`：新增协议解析、方向表/轴/三表加载、审计聚合（纯 host 侧，单测覆盖）。
5. 构建：`engine/src/q4lite/CMakeLists.txt` 与 engine 根 CMake 增加 `steer_protocol.cpp` 与 cvec 扩展源。

**禁止**：修改 native router、专家计算、QSA KV 写入侧；注入只作用于残差流写回。

---

## 9. 数值契约（与 `cx_steer` 位级一致）

对每层 `l`、每 token、每 unit `j`：

```
Step 4  p_dev_j = clamp(p_j, p̄_j ∓ 3/inv_sigma_j)
Step 5/6 compose_step(p_dev_j, p̄_j, inv_sigma_j, α_abs_j, g_j, clamp_lo_j, clamp_hi_j)
        → p_pre_j / p_tgt_j / Δp_eff_j / hit_lo_j / hit_hi_j
Step 7  ΔH_pre[s] = Σ_j ω̃_{j,s}·Δp_eff_j·v̂_j        （s=0..S−1，堆叠矩阵 S×D）
Step 8  s = min(1, ε‖H‖_F/‖ΔH_pre‖_F)
        δ = max(⟨X,A⟩_F − τ, 0)，X = s·ΔH_pre，A 行 s = â_ℓ
        Y_s = X_s − δ·ω̃_s·â_ℓ
        λ = min(1, ε‖H‖_F/‖Y‖_F)
        Δh_final_s = λ·Y_s
Step 9  h'_s = h_s + Δh_final_s
```
- `clamp_step` 3 参 / `compose_step` 7 参，**单一 header**（`include/cx_steer/scalar_step.hpp`），host/device 同源；禁 fast-math、禁 FMA 收缩、clamp 纯 IEEE 比较。
- `s/δ/λ` 为共享标量；禁止逐流 Projε、逐流 cap、单向量求和；A10：`‖ΔH_final‖_F ≤ ε‖H‖_F` 无条件成立。
- 审计：每 unit 每 token `1×float(p_pre) + 2×bool(hit_lo,hit_hi)`（8B）；`clamp_side` 派生；`clamp_hit_sat = neg+pos+both`；`clamp_hit_pos_upper = pos + both 档 hit_hi`。
- `p_pre` 由 `compose_step` 产出；post-write 只调 `clamp_step` 重算 `p_tgt`，不反推 `p_dev`、不调 `compose_step`。
- τ 标定：`tau_g = max(0, p99(Q_g))`；`tau_calib_meta_sha256` 进 `assistant_axis_sha256`；`triggerable=false` 仅表高分位非正（τ=0 时正 q 仍触发）。

---

## 10. 标定与回放（沿用 `cx_steer`）

- `steer_replay`：独立离线 CLI，17 字段 `replay_p_pre.jsonl`，A9b ③a（exact/tie-corrected 双边 KS）/③b（`replay_p_pre_abs_dev > 0.1σ·|g−1|`）唯一数据源；不加载引擎权重、不跑 forward。
- `probe_dump`（P3，已落地）：`strata-q36 --probe-file <TSV> --dump-residuals-dir <DIR>` **一次加载、逐条 probe**，
  在 prompt 相位每层残差写回后 D2H 导出 `[layer][token][dim]` f32（`<name>.bin` + `<name>.json`，
  `magic=cx-residual-dump`）；`res_dump_on=false` 时一条拷贝都不发，推理数值路径不变（A7）。
  probe 集由 `tools/make_probe_prompts.py` 从 HF 公开数据集切出：`MiniMaxAI/role-play-bench`（`seeds_en` / `dialogues_en`）、
  `shibing624/roleplay-zh-sharegpt-gpt4-data`、`tatsu-lab/alpaca`；**同一条 user turn 的"助手 framing vs 角色卡 framing"对照**
  给 `assistant_axis`（依据 Assistant Axis：persona 空间第一主成分 = 助手 vs 其他实体），另出 `persona_character` / `persona_narrative`
  两个 RP 对照方向。
- `tools/calibrate_from_residuals.py` 离线标定：`assistant_axis[ℓ] = unit(mean(助手) − mean(角色卡))`；方向 `v̂_j = unit(mean(pos_j) − mean(neg_j))`；
  每层 `p̄ = mean⟨h, â⟩`、`σ = std⟨h, â⟩`、`h_norm = mean‖h‖`；`τ_g = max(0, p99(|⟨h, â⟩ − p̄|))`（与 kernel `δ = max(q − τ, 0)` 同量纲）；
  产物 `axes.json / calib.json / pairs.json / mapping_GA.json / compat.json / steer_vectors.json / presets.json / report.json`，经 `cx_steer` 契约自检。
- 合成标定（`tools/make_demo_data.py`）只用于链路回归与降级演练，不作为生产方向来源。

---

## 11. 验收标准（重定义）

| 编号 | 判据 |
|---|---|
| A1 | **构建**：`strata-q4-lite` 与 `strata-q36` 构建成功，`--help` 可执行，产物哈希记录 |
| A2 | **模型完整性**：四类权重 SHA256 全匹配；manifest 与文件一致 |
| A3 | **Qwen4 推理**：非流式 + 流式各一次成功；TTFT 记录（p50/p95 实测，不设旧 60ms 门槛） |
| A4 | **Qwen3.6 推理**：同上 |
| A5 | **服务契约**：`/v1/models`、SSE、`steer` 必填 400、`steer_ack`、`restore_calls=0`、TTFT 加总一致 |
| A6 | **托管**：引擎崩溃后自动重启；重启窗口 503 结构化错误；无挂死 |
| A7 | **恒等**：`enabled=false` 与未改造引擎同形状重放逐 bit 一致（或声明容差并记录） |
| A8 | **真注入**：`enabled=true` 时 steer on/off 的 logits KL 或 token 分布差异可测；审计含五项哈希 |
| A9 | **降级**：方向缺失 / τ 非法 / 单元超限 → 恒等继续、`degraded=true`、HTTP 200 |
| A10 | **A10 范数**：`‖ΔH_final‖_F ≤ ε‖H‖_F`（引擎回传或 CPU 复算）；逐流写法被测试拒绝 |
| A11 | **审计恒等式**：`sat = neg+pos+both`、`pos_upper = pos + both档hit_hi`；`audit_truncated` 不静默 |
| A12 | **双引擎 gate**：vLLM 兼容性结论落盘；不支持时自动回退 Strata，主验收不阻塞 |

---

## 12. 实施阶段

| 阶段 | 交付 | 门禁 |
|---|---|---|
| **P0** | vendor + 构建 + 模型下载校验 + 两模型 serve 冒烟 | A1 / A2 / A3 / A4 |
| **P1** | `cx_serve` 服务（API / 托管 / SSE / TTFT / 审计）+ steer 契约接入（恒等占位） | A5 / A6 |
| **P2** | `STEER` v1 + cvec Step 1–9 + 审计回传 + 恒等/降级 | A7 / A8 / A9 / A10 / A11 |
| **P3** | vLLM parity + 真实标定（`--probe-file` / `--dump-residuals-dir` + 离线标定）+ 双模型完整验收报告 | A12 + 全矩阵 |

---

## 13. 风险

| 风险 | 缓解 |
|---|---|
| Strata 对 20G 3080 的显存贴合（Balanced 22.6GB > 单卡 20G） | 双卡 layer split；启动失败回退 Compact(11.5GB) 或 UD-IQ4_XS；账本记录 |
| WSL CUDA 13.3 与引擎 CUDA 12.6 基线差异 | 先编译冒烟；失败装 CUDA 12.6 toolkit 并行 |
| Qwen3.6 GGUF 与 `strata-q36` 版本匹配 | 用 Unsloth MTP 仓库固定 revision；校验 sha256 |
| 引擎 serve 协议理解偏差（STEER 插入点） | 先以最小 patch 打通（单 unit / 单层）；再扩多 unit |
| vLLM 不支持 `qwen4_moe` | gate 记录 + 回退 Strata；不阻塞主线 |
| 注入影响稳定性（NaN / 越界） | `enabled=false` 恒等基线；`STEER_ERR` 降级；A10 断言 |

---

## 附录 A：文件布局

```
cx_steer/            契约库（profiles/compat/calib/ids/compiler/scalar/step8/audit/probe/replay/adapter/session）
cx_serve/            独立服务（app / engine / backends / steering / config）
vendor/strata/       引擎源码（pin f73230db）
engine_patch/        Strata 补丁与新增文件（steer_protocol / cvec 扩展 / serve 接入）
scripts/             fetch_models.py / build_engine.ps1 / smoke_engine.py / verify_all.ps1
configs/             models/qwen4.yaml / models/qwen36.yaml / service.yaml
data/models/         权重（gitignore）+ manifest.json
data/reports/        TTFT / 验收报告
docs/                仅 legacy 存档（v3.18）；现行 v4.0 即本文件（仓库根）
```

## 附录 B：版本链

| 版本 | 日期 | 变更 |
|---|---|---|
| v3.18 | 2026-11-25 | 125B Flash-Next 契约定稿（legacy） |
| **v4.0** | 2026-12-05 | 独立推理服务 + Strata 双模型 + STEER 真注入；模型/硬件/引擎/服务全部重定基 |
