# 低延迟动机注入系统（qwen3.6/qwen4 35B-A3B 适配）Spec

> ⚠️ **已被取代（2026-12-05）**：本 spec 的 10/10 任务已并入并升级为
> `.trae/specs/build-standalone-inference-service/`（服务层 + 双引擎 + STEER v1），
> 其后又由 `.trae/specs/audit-gaps-and-repair-source-doc/` 收口（真实标定 / A7 / A10 / vLLM parity）。
> 本文件只作为历史契约对照保留，不再作为执行入口。

## Why

上游文档 `Qwen3.8-Flash-Next_低延迟动机注入_工程实现文档 v3.18` 定义的残差流动机注入契约，全部架构常数（48 层 / hidden 2560 / hc_count=4 / QSA 索引 / 111.33GB 权重 / PLE 28.8GB / 512 专家 / TTFT 预算）都绑定 Qwen3.8-Flash-Next。现目标模型变更为 **qwen3.6:35a3b（Qwen/Qwen3.6-35B-A3B）或 qwen4:35a3b（Qwen/Qwen4-35B-A3B）**，两者均 40 层 / hidden 2048 / 256 专家（8 激活）/ 全注意力层 `[3,7,…,39]`，但残差流结构不同（qwen3.6 无 hc 单流；qwen4 有 hc_count=4 / hc_lowrank=256），且 qwen4 带 PLE@layer2 与 n-gram。文档中的 4 流硬编码、`layer%4==3→QSA` 命名、扫描集与预算数字在新模型上全部失效，必须把契约改为 **profile 驱动** 后实现整套 CPU 契约层 + 引擎侧 kernel/接口，并可在完成后整体搬回 CX-O。

## What Changes

- **模型档案化**：新增 `ModelProfile` 注册表（qwen3.6-35b-a3b、qwen4-35b-a3b、qwen3.8-flash-next legacy 基线），所有层数 / hidden / 流数 / 层型 / 专家 / PLE / n-gram / 上下文均来自 HF `config.json`，**禁止任何硬编码**。
- **流数参数化**：`InjectUnit.write_weight[n_streams]`、`ΔH ∈ ℝ^{n_streams×hidden}`、`omega_tilde_layer[L][n_streams]`；qwen3.6 单流时退化为 `ω={1.0}`，qwen4 四流沿用文档语义。
- **层组权威解析改为 profile.layer_types**：组名 `GDN(0)/QSA(1)` 保留（QSA 为 full-attention 组别名），不再依赖取模推断；判定与 `full_attention_indices` 一致（当前两模型恰为 `l%4==3`，但以 profile 为准）。
- **文档问题处置（D1–D8，实现时按此纠偏）**：
  - D1 架构常数硬编码 → profile 化（本次核心变更）。
  - D2 `write_weight[4]` / `ℝ^{4×2560}` / `[48][4]` 写死流数与 hidden → 参数化；单流模型不得补齐 4 流。
  - D3 层组/扫描集/`--control-vector-layer-range 4 44` 只在 48 层模型成立 → 按 40 层重推：full-attn `[3..39]`，默认扫描 GDN `{24,26,28,30,32,34,36,38}`、QSA `{23,27,31,35,39}`，P0 占位范围 `[4,38]`。
  - D4 §5.3 推导致命地以 `Δp_a` 为对象，与 §5.5.1 `compose_step()` 最终式（阻尼作用于 `p_dev−p̄`）不一致 → 实现只按最终式，测试固化，禁止照抄 §5.3 的推导式。
  - D5 `triggerable=false` 的 τ=0 语义：仅表示标定样本 p99≤0，**线上 q>0 仍触发 capping** → 实现以行为断言固化（τ=0 且 q>0 ⇒ δ>0）。
  - D6 文档"三处调用点 / 两路编译产物"表述噪音 → 硬约束为单一 header、host/device 两路编译产物、A19 函数级对拍；Python 侧提供位级镜像。
  - D7 v2.0 §8.2 的 `mapping_GA` 映射不在本文档 → 定义可版本化的确定性默认映射（服务端闭环），落 `mapping_GA.json` 并进哈希链。
  - D8 旧 TTFT/显存/PLE/n-gram 数字对新模型无效 → 全部改为 profile 字段与可配置预算；实现只产出测量字段，不复制旧数字。
- **BREAKING**（相对文档）：`InjectUnit` / `SteeringSpec` / `apply()` 的流维由常量 4 改为运行时 `n_streams`；`compat.hidden_size/num_layers/hc_count` 以 profile 为准；`qsa_layer_indices` 语义改名为 `full_attention_layer_indices`（保留旧键别名读取）。

## Impact

- Affected specs：`动机向量注入 v2.0`（上游契约沿用：`generation_only`、`compat` 不匹配降级恒等、注入前最后一跳 clamp、per-agent CPU 侧保留）；`v3.18`（实现蓝本，按 D1–D8 纠偏）。
- Affected code：全新工作区 `c:\CX-S` 自包含实现（Python 包 `cx_steer/`、CUDA/C++ 侧 `include/cx_steer/` + `cuda/`、测试 `tests/`、工具 `tools/`）；完成后整体迁入 `CX-O`（替换 `CX-O-SERVER` 的 LLM 适配层与新增 `steer` 子系统）。
- 引擎侧依赖：Strata `cvec-hooks` 注入点、`--cvec-mode steer`、`--serve-session persistent` 由 CX-O/引擎仓库提供；本次以接口 + mock 引擎落地，不修改外部引擎。

## ADDED Requirements

### Requirement: 模型档案与兼容性契约
系统 SHALL 以 `ModelProfile` 作为唯一架构真相源，从模型 `config.json` 生成 `compat.json`；所有下游模块 MUST 只读 profile，不得硬编码层数 / hidden / 流数。

#### Scenario: 两模型切换
- **WHEN** 选择 `qwen3.6:35a3b` 或 `qwen4:35a3b`
- **THEN** `compat.json` 分别产出 `num_layers=40, hidden_size=2048, n_streams∈{1,4}`、`full_attention_indices=[3,7,…,39]`、`num_experts=256, experts_per_tok=8`、`max_position∈{262144,1048576}`，且 `sha256` 自校验通过

#### Scenario: 不匹配降级
- **WHEN** `compat.json` 任一项与 profile/标定产物不匹配
- **THEN** 拒绝加载 steer、`enabled=false` 恒等降级，抛 `CompatMismatch` 而非静默兼容

### Requirement: SteerCompiler（Step 0–6）
系统 SHALL 实现 `group_resolved` 权威解析、κ 单次收缩、g_a 档 clamp 边界决策、每 unit `write_weight[n_streams]`、层级 `omega_tilde_layer[L][n_streams]`、`tau_layer[L]`、flat `InjectUnit[]` 与 A1–A4 断言（derived B 的 `g_raw=NaN` 哨兵）。

#### Scenario: independent 双单元
- **WHEN** pair mode=independent 且 `g=1.8, κ=0.8`
- **THEN** 产出 A 单元 `unit_role=0` 与 B 单元 `unit_role=1`（`g_b=1/g_a`、`α_b=−k_add·α_a`、`g_raw=NaN`），A3/A4 在 pair 级通过、A1/A2 仅对 primary 执行

#### Scenario: bipolar 单侧钳位
- **WHEN** `g_a>1`
- **THEN** `clamp_lo=p̄−3σ` 有限、`clamp_hi=+INF`（`neg_finite`）；`g_a<1` 时镜像（`pos_finite`）；`g_a=1` 走 `both` 且两支口径与文档一致

### Requirement: 纯标量核与位级一致
系统 SHALL 提供单一 header 的 `clamp_step()`（3 参）/ `compose_step()`（7 参）`__host__ __device__` 实现，禁 fast-math、禁 FMA 收缩、`clamp()` 纯 IEEE 比较；Python 侧 MUST 提供 float32 位级镜像。

#### Scenario: 边界幂等
- **WHEN** 输入含 `clamp_lo=−INF`、`clamp_hi=+INF`、`g=1`、`p_dev=p̄`
- **THEN** `compose_step` 输出与 `clamp_step` 在 host/device/参考实现三处逐 bit 一致

### Requirement: Step 8 堆叠矩阵运算与 A10
系统 SHALL 对 `ΔH_pre/H/A/X/Y/ΔH_final ∈ ℝ^{n_streams×hidden}` 执行"先 ε 缩放、再全局轴 capping、再收尾 ε 投影"，`s/δ/λ` 为共享标量，MUST 满足 `‖ΔH_final‖_F ≤ ε·‖H‖_F`（A10）。

#### Scenario: 四流偏斜 gate
- **WHEN** `omega` 偏斜且 `τ>0`
- **THEN** 收尾 `λ` 兜底使 A10 无条件成立；逐流 cap / 逐流 Projε 写法被测试拒绝

### Requirement: τ 标定与哈希链
系统 SHALL 按 `tau_g = max(0, p99(Q_g))` 分 GDN/QSA 两桶标定，写 `calib.json` 的 `tau_gdn/tau_qsa/tau_calib_meta` 与 `tau_calib_meta_sha256`，并作为第 4 项输入进 `assistant_axis_sha256`。

#### Scenario: p99≤0
- **WHEN** 某组 `p99(Q_g)≤0`
- **THEN** `τ_g=0`、`triggerable=false`（仅元数据），且 τ=0 时 `q>0 ⇒ δ>0` 的行为断言必须通过

### Requirement: 审计与回放
系统 SHALL 产出 `audit_logs.jsonl` 行（含 `clamp_side` 派生、`d_neg/d_pos`、`clamp_hit_*` 恒等式 `sat=neg+pos+both`、`replay_ref`、两卡归约合并字段），并提供离线 CLI `steer_replay` 输出 17 字段 `replay_p_pre.jsonl` 与 A9b ③a/③b 统计。

#### Scenario: A9b 回放
- **WHEN** `probe_set` 两轮（control/damped）与冻结 `probe_activations` 输入
- **THEN** 每轮按自身 `g_a` 重算边界、`g≡g_a` 逐 bit 相等（仅 primary）、按 `unit_key` 分组计算 exact/tie-corrected 双边 KS 与 `replay_p_pre_abs_dev`，`κ≤0.2`、`g_a>0.8`、扫描点<2、`unit_role≠0` 均 fail-fast

### Requirement: HTTP/适配与请求契约
系统 SHALL 实现顶层 `steer` 必填、系数类字段 400、`layer_group` 覆写审计、`steer_ack` 回显、`debug_mode` 下 `/v1/debug/steer`（否则 404）的 FastAPI 适配层与 mock 引擎。

#### Scenario: 越权系数
- **WHEN** 标准端点请求体出现 `alpha_norm/g_raw/g/kappa/coeff_override/mode/k_add`
- **THEN** 返回 400 且不进入编译；省略 `steer` 同样 400

### Requirement: 会话状态机与一致性档
系统 SHALL 实现 `COLD/READY/STEERED/POST_WRITE/DEGRADED` 状态机（`state_epoch` 单调、`restore_calls=0`、DEGRADED 恒等不阻塞、preset 切换 8 轮 ramp 审计），并区分 `shadow_coeff`（CPU 系数影子）与 `shadow_decode`（L1/L2 引擎接口）。

#### Scenario: 降级
- **WHEN** decider 超时或标定不可用
- **THEN** 本轮 `enabled=false` 恒等、`steer_ack.applied=false`、无异常抛出、`preset_switch_seq/settle_rounds` 照常记账

### Requirement: 工程交付与验收
系统 SHALL 提供 pytest 全绿测试（含 golden 向量）、CUDA 构建脚本与可跳过的一致性测试、端到端流水线测试（profile→compat→compiler→audit→replay），并保持全部文件自包含、无外部引擎依赖即可运行。

#### Scenario: 无 CUDA 环境
- **WHEN** 本机缺少宿主编译器无法编译 `.cu`
- **THEN** CUDA 相关测试标记 skip 并给出 `tools/build_cuda.ps1`；Python 位级镜像测试仍全绿
