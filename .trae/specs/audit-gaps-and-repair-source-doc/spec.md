# 差距审计与源文档修复 Spec

## Why

项目主体（服务 + 双引擎 + STEER 注入）已在本机真跑通过，但有两类悬空：一是**源文档无法充当唯一真相源**——根目录
`Qwen3.8-Flash-Next_低延迟动机注入_工程实现文档_v3.18.md` 与 `docs/legacy/` 归档副本字节完全相同（sha256 `93CDD05C…`，
261,371 B），内容对应已弃用的 Qwen3.8 基线；二是**文档自己划到 P3 的两项未闭合**（真实标定、vLLM parity），其中真实标定
已改引擎但未编译验证。本轮按已对齐的口径一次性做到位：根目录成为 v4.0 唯一入口、真实标定链跑通、A7/A10 补齐端到端证据、
vLLM parity 攻通，并收口规格与变更债。

## What Changes

- **源文档（BREAKING）**：根目录换成现行 v4.0——根目录新建 `独立推理服务_Strata双引擎_工程实现文档_v4.0.md`（内容取 `docs/` 下 v4.0），
  删除根目录 v3.18 副本（`docs/legacy/` 已有同哈希存档）；`docs/` 下 v4.0 移除以避免双份漂移，所有引用改指根目录。
- **真实标定链（P3）**：编译已改的引擎（`--probe-file` / `--dump-residuals-dir`）→ HF 公开数据集切 probe →
  `tools/calibrate_from_residuals.py` → 真实 `axes/calib/steer_vectors` → 服务复测 + KL 对照。
- **A7/A10 端到端证据**：改造 vs 未改造引擎的同 prompt logits 逐 bit 对拍；服务级 `‖ΔH_final‖_F ≤ ε‖H‖_F` 复算报告。
- **vLLM parity 攻通**：`VLLM_USE_FLASHINFER_SAMPLER=0` + `--enforce-eager`，拿到 `/v1/models` 与一次 chat；仍失败则把阻断点写死并回退。
- **v4.0 §10 表述对齐**：标定从"逐层 D2H 回 1 个 float"改为"逐层残差 dump + 离线标定"。
- **规格债收口**：旧 spec 标注被取代、change doc 状态闭合、README/验收报告刷新。

## Impact

- Affected specs：`build-standalone-inference-service`（P3 补充）、`implement-steer-injection-qwen35a3b`（归档）
- Affected code：`vendor/strata/engine/src/qwen35/q36_engine.cu`（已改未编）、新增 `tools/make_probe_prompts.py`、
  `tools/calibrate_from_residuals.py`、`data/generated/calib_qwen36/`、`data/reports/a10_norm_check.json`、
  `README.md`、`data/reports/acceptance_v4.0.md`、`vllm_gate.json`、根目录 v4.0 文档

## 现状差距审计（事实，含证据）

| # | 能力 | 文档要求 | 实现状态 | 差距 |
| --- | --- | --- | --- | --- |
| 1 | 双引擎构建 | A1 | 完成：`strata-q36` 47,379,376 B / `strata-q4-lite` 43MB，sha256 已记录 | 无 |
| 2 | 模型完整性 | A2 | 完成：`data/models/manifest.json`（Qwen4 HF SHA256SUMS，Qwen3.6 LFS oid） | 无 |
| 3 | 双模型真跑 | A3/A4 | 完成：q4lite TTFT 581.7 ms；q36 225.2 / 437.6 ms | 无 |
| 4 | 服务契约 | A5 | 完成：6 端点 + `steer` 必填 400 + `restore_calls=0` + TTFT 加总 | 无 |
| 5 | 托管 | A6 | 完成：READY 900 s、`restart_max=3`、崩溃窗口 503 | 无 |
| 6 | 恒等 | A7 | **部分**：仅单测级"同形状逐 bit" | 缺改造 vs 未改造引擎真机对拍 |
| 7 | 真注入 | A8 | 完成：q36 `injected_layers=104/samples=208`、q4lite `14/28`；KL pos0=0、pos1–7 ≤5.23e-5 | 无 |
| 8 | 降级 | A9 | 完成：未标定层 → `units=0/degraded=true`、HTTP 200 | 无 |
| 9 | A10 范数 | A10 | **部分**：GPU kernel 对拍 7 cases + golden | 缺服务级复算报告 |
| 10 | 审计恒等式 | A11 | 完成：`sat=neg+pos+both`、`pos_upper=pos+both` | 无 |
| 11 | vLLM gate | A12 | **部分**：0.34.0 已装、架构在册；HTTP 冒烟未成 | parity 未跑通 |
| 12 | 真实标定 | §10「真实标定列 P3」 | **未完成**：引擎补丁未编译（源码 16:26 > 二进制 15:54）；无标定工具；方向为随机占位 | 整条链缺 |
| 13 | 源文档 | — | **失效**：根目录 v3.18 与 legacy 同哈希，Qwen3.8 基线 | 需换为 v4.0 |
| 14 | 规格债 | — | 两个 spec 重叠；change doc 停在"修复中" | 需收口 |

**距文档距离结论**：A1–A12 中 9 项 PASS、2 项部分（A7/A10 证据粒度）、1 项 gate 通过但 parity 缺；阶段上 P0/P1/P2 完成、P3 两项未闭。
主体已达文档要求，差的是文档自己划到 P3 的两项 + 源文档本身。

## ADDED Requirements

### Requirement: 根目录唯一现行文档

仓库根目录 SHALL 保存唯一现行工程文档（v4.0 文件名），且与 legacy 存档不重名、不重复。

#### Scenario: 读者从根目录取到现行文档

- **WHEN** 新读者打开仓库根
- **THEN** 存在 `独立推理服务_Strata双引擎_工程实现文档_v4.0.md`，内容与 `docs/` 原 v4.0 一致；根目录不再有 v3.18 副本；
  `docs/legacy/` 仅保留 v3.18 存档

#### Scenario: 引用不悬空

- **WHEN** 在 README / 验收报告 / spec 中检索 `docs/独立推理服务` 旧路径
- **THEN** 无残留（全部改指根目录）

### Requirement: 可复现的真实标定链（HF probe，含 RP 对照）

系统 SHALL 从 Hugging Face 公开数据集切出 probe 集，一次模型加载导出逐层残差，离线算出 `axes/calib/steer_vectors`。
`assistant_axis` 采用 **RP-vs-助手** 的同 turn 双 framing 对照（依据 Assistant Axis：persona 空间第一主成分就是"助手 vs 其他实体"），
并额外提供两个 RP 对照方向（`persona_character` slot 0、`persona_narrative` slot 2）。

#### Scenario: probe 采集

- **WHEN** 以 `--probe-file probes.tsv --dump-residuals-dir out/` 启动 `strata-q36`
- **THEN** 每条 probe 产出 `<name>.bin`（`[layer][token][dim]` f32）与 `.json`（`magic=cx-residual-dump`），
  且 serve 路径数值不受影响；`probe_manifest.json` 记录数据集名/revision/条数/sha256

#### Scenario: 标定产物可被服务加载

- **WHEN** `cx_serve` 以 `data/generated/calib_qwen36/` 启动
- **THEN** `compat_sha256` / `dir_registry_sha256` 自洽，带 steer 的请求 `applied=true`、`degraded=false`、`inject_failures=0`

### Requirement: vLLM parity 结论

vLLM 后端 SHALL 要么跑通 `/v1/models` + 一次 chat 并落 parity 证据，要么把阻断点与回退结论写进 `vllm_gate.json`。

#### Scenario: 跑通

- **WHEN** 以 `VLLM_USE_FLASHINFER_SAMPLER=0` + `--enforce-eager` 起 `vllm serve`
- **THEN** `/v1/models` 返回模型卡，`/v1/chat/completions` 返回 200 与内容

## MODIFIED Requirements

### Requirement: v4.0 §10 标定与回放

原文「`probe_dump`：P2 起在真实引擎上跑一次 forward，逐层 D2H 回 1 个 float（标量投影）」改为
「P3：`--probe-file` + `--dump-residuals-dir` 一次加载批量导出逐层残差（`[layer][token][dim]` f32），
由 `tools/calibrate_from_residuals.py` 离线算 `p̄/σ/‖h‖/assistant_axis/方向/τ`」；合成标定仅用于链路验证。

## REMOVED Requirements

### Requirement: 根目录 Qwen3.8 v3.18 副本

**Reason**：与 `docs/legacy/` 归档字节相同、对应已弃用模型，保留会误导唯一真相源。
**Migration**：`docs/legacy/` 存档不动；根目录改为 v4.0 正式文件名，v3.18 副本删除（同哈希存档已存在）。
