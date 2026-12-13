# 独立推理服务（Strata / vLLM 双引擎 + 真实注入）Spec

## Why

上一轮交付的 `cx_steer` 只是契约层（编译器 / 标量核 / 回放 / 审计），不加载模型、不产出 token，不是用户要的"独立推理服务"。本机具备落地条件：2 × RTX 3080 20G（共 40G 显存）、128GB RAM、WSL Ubuntu-24.04 + CUDA 13.3；Strata 引擎（Niko1221/Strata，MIT）原生支持 Qwen4-35B-A3B 与 Qwen3.6-35B-A3B，且已有 `cvec` 残差流注入点、`direction.<l>` 控制向量格式与逐请求 `experimental_speed_projection` 开关。本规格交付一个可独立运行、可被 CX-O 调用的推理服务：真实加载两个模型、OpenAI 兼容 API、并支持**真实残差流注入**（非占位）。

## What Changes

- **新增独立服务 `cx_serve/`**：FastAPI + uvicorn，OpenAI 兼容 `/v1/models`、`/v1/chat/completions`（SSE 流式）、`/healthz`、`/v1/metrics/ttft`、`/v1/audit/recent`；内置引擎进程托管（启动、健康探测、崩溃重启、优雅停机）。
- **引擎 vendor 与构建**：将 Strata 源码 pin 到指定 commit 放入 `vendor/strata/`；WSL 内构建 `strata-q4-lite`（Qwen4，`-DQ4LITE_CUDA_ARCH=86`）与 `strata-q36`（Qwen3.6，`engine` 根构建，CUDA sm_86），产物落 `build/engine/`。
- **模型就位**：下载 Qwen4 `Balanced.strata`(22.64GB) + `PLE-Q4.gguf`(11.52GB) + `MTP.strata`(0.38GB)、Qwen3.6 `UD-Q4_K_XL`(22.85GB)，SHA256 校验并生成 manifest。
- **引擎改造（真实注入）**：在 Strata 行协议（读 stdin / 写 stdout 的 `READY/GEN/T/DONE/STOP/PP`）上新增 **`STEER` 控制行 v1**，携带 `cx_steer` 编译出的 flat `InjectUnit[]` + 三表（assistant_axis / omega_tilde_layer / tau_layer）+ epsilon；扩展 `cvec` 注入路径为逐 unit Step 1–9（投影、compose_step、堆叠矩阵、capping、收尾 ε），并回传审计（`p_pre` + 2×bool）；无向量的恒等轮与未改造引擎同形状逐 bit 一致。**BREAKING**：`cx_steer/api.py` 的 mock 引擎形态降级为测试替身，生产入口改为 `cx_serve` + 真实引擎。
- **vLLM 第二后端**：定义 `EngineBackend` 接口，实现 vLLM 适配器（推理 parity 优先）；vLLM 侧的残差注入以插件形式实验性交付，受兼容性 gate 约束（不支持 `qwen4_moe` / `qwen3_5_moe` 时记录 gate 并回退 Strata）。
- **复用既有契约**：`cx_steer` 的 `profiles/compat/compiler/scalar/step8/audit/replay` 不改语义，服务只做请求编排与引擎桥接。

## Impact

- 新增：`cx_serve/`（服务）、`engine_patch/`（对 Strata 的补丁与新增文件）、`vendor/strata/`（pin 的引擎源码）、`scripts/`（下载/构建/验收）、`data/models/`（权重，gitignore）、`tests/test_serve_*`。
- 修改：`cx_steer/api.py`（保留为测试替身，文档标注）；`pyproject.toml` 增加服务入口；规格目录新增本 change。
- 运行环境：WSL（构建与引擎运行）、Windows 侧服务可选直连 WSL 引擎；后续整体搬入 CX-O（服务替换其 LLM 适配层）。
- 非目标：模型训练/微调、离线标定全流程（P1 `probe_dump` 真跑）、多 agent 并发 session、TTS/前端、vLLM 真注入的强制交付（gate 覆盖）。

## ADDED Requirements

### Requirement: 引擎构建与基线推理
系统 SHALL 在 WSL 内从 vendored Strata 源码构建 `strata-q4-lite` 与 `strata-q36`，并在两个目标模型上各完成一次真实 chat（非流式 + 流式），记录 TTFT 与吞吐。

#### Scenario: Qwen4 启动
- **WHEN** 以 Balanced pack + PLE-Q4 + MTP 启动 `strata-q4-lite --serve`，双卡 layer split
- **THEN** 引擎输出 `READY`，一次 `/v1/chat/completions` 返回非空回答，TTFT 被记录到指标端点

#### Scenario: Qwen3.6 启动
- **WHEN** 以 `UD-Q4_K_XL` MTP GGUF 启动 `strata-q36 --serve`
- **THEN** 同上；两模型进程不得同时争抢显存（按需启停或顺序验收）

### Requirement: 模型获取与完整性
系统 SHALL 提供一键脚本按 HF 直链下载四类权重，校验 SHA256（Qwen4 用仓库 `SHA256SUMS.txt`，Qwen3.6 自算并冻结），生成 `data/models/manifest.json`。

#### Scenario: 校验失败
- **WHEN** 下载文件哈希与清单不符
- **THEN** 脚本非零退出并指出文件，不进入构建/启动

### Requirement: 独立服务 API
系统 SHALL 提供 OpenAI 兼容的独立 HTTP 服务：`/v1/models`、`/v1/chat/completions`（含 SSE 流式）、`/healthz`、`/v1/metrics/ttft`、`/v1/audit/recent`，并托管引擎子进程生命周期。

#### Scenario: 流式对话
- **WHEN** `POST /v1/chat/completions` 带 `stream: true`
- **THEN** 逐块返回 `data: {...}` SSE，末块 `[DONE]`；`usage` 含 `steer_ack`、`ttft_ms`、`ttft_breakdown_basis="critical"`、`restore_calls=0`

#### Scenario: 引擎崩溃
- **WHEN** 引擎进程异常退出
- **THEN** 服务在限定时间内重启并恢复 `READY`；重启期间请求返回 503 结构化错误，不挂死

### Requirement: steer 契约接入
系统 SHALL 在请求顶层强制 `steer` 字段：省略 → 400；`null` ≡ 关闭；系数类字段 400；`layer_group` 覆写并双写审计；编译经 `cx_steer.SteerCompiler`，DEGRADED 时恒等降级不阻塞。

#### Scenario: 恒等轮
- **WHEN** `steer` 为 `null` 或 `enabled=false`
- **THEN** 引擎不应用任何注入，响应 `steer_ack.applied=false`，审计 `coeff_source` 照常记录

#### Scenario: 越权系数
- **WHEN** 标准端点出现 `alpha_norm/g_raw/kappa/coeff_override/mode/k_add`
- **THEN** 400，且请求不进入引擎

### Requirement: 真实残差流注入（引擎改造）
系统 SHALL 在 Strata serve 协议上实现 `STEER` 行 v1：请求携带 flat `InjectUnit[]`（`p_bar/inv_sigma/alpha_abs/g/clamp_lo/clamp_hi/write_weight[n_streams]/dir_slot/unit_role/flags`）+ `assistant_axis[num_layers]`、`omega_tilde_layer[L][S]`、`tau_layer[L]`、`epsilon[2]`；引擎在 `generation_only` 相位逐层执行 Step 1–9（与 `cx_steer.scalar.compose_step` 同式），审计回传 `p_pre` 与 `hit_lo/hit_hi`；本轮无有效单元时走恒等、与未改造引擎同形状重放逐 bit 一致。

#### Scenario: steer 生效
- **WHEN** `enabled=true` 且携带 ≥1 个 primary 单元
- **THEN** 引擎应用注入；同 prompt 下 steer on/off 的 logits 或 token 分布差异可测（KL/argmax 漂移），审计行含 `assistant_axis_sha256/tau_gdn/tau_qsa/omega_tilde_layer_sha256/tau_calib_meta_sha256`

#### Scenario: 向量缺失
- **WHEN** 方向表缺失某 `dir_slot` 或 `tau_layer` 非法
- **THEN** 拒绝注入、恒等继续、`audit.degraded=true`，不中断对话

#### Scenario: A10
- **WHEN** 任意 steer 轮
- **THEN** 引擎侧或 CPU 复算满足 `‖ΔH_final‖_F ≤ ε‖H‖_F`；逐流 Projε / 逐流 cap 实现被测试拒绝

### Requirement: 双引擎后端
系统 SHALL 定义统一 `EngineBackend`（start/stop/chat_stream/health/metrics/steer），交付 Strata 后端与 vLLM 后端；vLLM 先保证推理 parity，真注入以插件实验性交付并受 gate 约束。

#### Scenario: vLLM 不可用
- **WHEN** 目标 vLLM 版本不支持 `qwen4_moe` / `qwen3_5_moe`
- **THEN** 验收报告记录 gate 失败清单，服务自动使用 Strata 后端，不阻塞主验收

### Requirement: 本机验收与可搬迁
系统 SHALL 在本机完成两模型各一轮普通对话与一轮 steer 对话（真实权重、真实 GPU），产出 TTFT/显存/RAM 账本与审计样本，且全部配置无绝对路径依赖，可整体迁入 CX-O。

#### Scenario: 双模型验收
- **WHEN** 执行 `scripts/verify_all.ps1`
- **THEN** 输出 PASS/FAIL 矩阵：引擎构建、模型校验、Qwen4 chat、Qwen4 steer、Qwen3.6 chat、Qwen3.6 steer、审计恒等式、TTFT 指标
