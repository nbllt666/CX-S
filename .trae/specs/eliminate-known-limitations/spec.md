# 解除实验限制 Spec（MoE 确定性 dump + gain 门控硬化）

## Why

`data/reports/实验总报告_方向标定与注入_20261205.md` §15 登记了 8 条已知限制。其中 6 条（7 个子项）可在本机消除：
残差 dump 跨位置不可复现、A10 复算语料不统一、gain 门控 fail-open、422 不写审计、override 不跨进程且为全局标量、
`--steer-vectors` 与 `--steer-dir` 双真相源。人类明确要求"解除"这些限制，并授权底层依赖改造（例如针对 MoE 的确定性残差 dump）。

## What Changes

- **引擎**：`strata-q36` 新增 `--fixed-experts`（内部置 `STRATA_Q36_FIXED_SLOTS=1`），固定专家在 GPU/CPU 的归属，不做运行期换槽；
  日志显式提示。默认路径不变（A7 逐 bit 语义不动）。
- **标定服务**：`cx_calib.probe_runner.run_probe` 对 probe 一律追加 `--fixed-experts`；`probe_manifest.json` 记录
  `deterministic_experts=true` 与参数名。
- **推理服务**：
  - `_a10_check` 优先使用 `<steer_dir>/.dump`（与作业同源），缺失回落固定 124 条 dump；响应/审计新增 `a10_dump`；
  - 新增 `gain_require_a10`（默认 `true`）：A10 无法复算时 `409 a10_unavailable`，不再静默放行；
  - `/v1/admin/steer/gain` 的 422/409 分支也写审计（`rejected=true`、`error_code`、`message`）；
  - `create_app` 启动时应用 `configs/gain_override.json`（重启不丢）；
  - `alpha_norm/g_raw` 支持 `{dir_id: value}` 方向级覆盖（标量仍表示全部方向）；
  - 启动时把引擎参数 `--steer-vectors` 对齐到 `--steer-dir/<steer_vectors.json>`，消除双真相源。
- **实验**：新增 `tools/logits_diff_matrix.py`，把 logits 对拍从 1 prompt × 8 步扩到多 prompt × 多步矩阵。
- **不解除（本机/契约边界）**：真实权重 vLLM parity（22.85 GB > 20 GB 单卡）、MTP verify 窗口注入、方向槽位上限 16、单卡串行。

## Impact

- 代码：`vendor/strata/engine/src/qwen35/q36_engine.cu`、`cx_calib/{probe_runner,jobs}.py`、
  `cx_serve/{app,__main__}.py`、`tests/test_serve_admin.py`、`tests/test_serve_api.py`、`tests/test_cx_calib_jobs.py`
- 配置：`configs/service.yaml`（新增 `gain_require_a10` / `a10_prefer_direction_dump`，均带默认值）
- 产物：`data/generated/dump_fs_{a,b}/`（确定性验证）、方向目录 `.dump`、`data/reports/gain_*.jsonl/json`、
  `data/reports/logits_matrix_*.json`
- 文档：技术文档 §7/§8/§11、部署文档、实验总报告 §15、`current-note.md`

## ADDED Requirements

### Requirement: MoE 确定性残差 dump

标定 probe SHALL 在固定专家槽位下运行，同一 probe 序列的两次独立 dump 必须逐 bit 相同。

#### Scenario: 两次独立 dump 逐 bit 相同

- **WHEN** 同一 `probes.tsv` 以 `--probe-file ... --dump-residuals-dir A` 与 `... B` 各跑一次（均带 `--fixed-experts`）
- **THEN** 16/16 个 `.bin` 的 sha256 完全一致（证据 `data/reports/dump_determinism_fixed_slots.json`）

### Requirement: A10 复算与作业同源

gain 的 A10 复算 SHALL 优先使用被激活方向目录的 `.dump`；缺失时才回落固定 124 条语料，并在响应/审计标注实际语料。

#### Scenario: 方向 dump 优先

- **WHEN** `<steer_dir>/.dump` 存在且非空
- **THEN** `a10_dump` 指向该目录，`gain` 响应与 `gain_audit.jsonl` 均可追溯

### Requirement: gain 门控默认 fail-closed

A10 无法复算时，`POST /v1/admin/steer/gain` SHALL 默认返回 `409 a10_unavailable` 且不修改参数；仅当配置
`gain_require_a10=false` 时才允许带 `a10_skipped=true` 放行。

#### Scenario: 无 active 方向

- **WHEN** 服务未装配 steer 目录且未显式放宽
- **THEN** `409 a10_unavailable`，override 与生效值不变，审计新增一条 `rejected=true`

### Requirement: 拒绝可审计、override 可持久化、覆盖可定向

- 422/409 拒绝 SHALL 写 `gain_audit.jsonl`（含 `rejected`/`error_code`/`message`）；
- `configs/gain_override.json` SHALL 在服务启动时自动应用；
- `alpha_norm` / `g_raw` SHALL 接受 `{dir_id: value}` 映射，只覆盖点名方向。

#### Scenario: 方向级覆盖

- **WHEN** `{"alpha_norm": {"valence_pos": 0.09}}`
- **THEN** `applied.alpha_norm.valence_pos == 0.09`，其余方向保持原值

### Requirement: 单一 steer 真相源

服务启动且给定 `--steer-dir` 时，引擎参数 `--steer-vectors` SHALL 对齐到该目录的 `steer_vectors.json`（缺失则补上），并打印修正日志。

### Requirement: logits 抽样矩阵

SHALL 提供多 prompt × 多 decode 步的 logits 对拍工具与产物（KL/JS/max|Δlogit|/top-1），替代单 prompt × 8 步的孤立证据。

### Requirement: 保留限制必须显式登记

本机不可解除的四项（真实权重 vLLM、MTP verify 注入、槽位上限 16、单卡串行）SHALL 在报告 §15 保留并给出原因，不得伪装已解除。

## 交接状态（三段式）

**(1) 工程过程**：读报告 §15 → 引擎 `--fixed-experts` + 重建 → probe 默认确定性 → gain 五处硬化 →
方向 `.dump` 恢复与 A10 同源 → 双真相源对齐 → logits 矩阵 → 文档/报告收口 → 全量回归 → GN-004。

**(2) 交接状态**：Task 1–6 已完成（确定性 dump 16/16 逐 bit 相同、gain E2E 5.0→422 / 0.08→200、矩阵 8×16 完成）；
Task 7.1/7.2/7.3 已完成（**591/3/0**）；Task 7.4 GN-004 多轮审查：B1–B5 全部修复，最终完整复审 = **警示放行、无新增阻断**
（W20/W24/W25 确认闭合；W38 由 `pytest_full_20261206_b5fix.log` 闭合；W39/W40 登记后续观察）。

**(3) 最终结果**：见 `checklist.md` 与 `data/reports/实验总报告_方向标定与注入_20261205.md` §18；
GN-004 最终结论=警示放行（无新增阻断）；W16–W37 已处置/登记，W39/W40 为非阻断后续项。

## 执行台账

| 阶段标签 | [P]组 | subagent_type | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Task 1–6 实现 | — | 主线程（非subagent） | 代码/测试/产物 | — | `.trae/documents/20261205_模块0_解除已知限制.md` | 上一个已闭合 Task | 已完成 |
| Task 7 GN-004 首审 | — | GN-004 | 审查结论（阻断 B1–B3 + W1–W15） | `7a1f083b-885f-4624-b649-918af9a89efa` | `.trae/specs/eliminate-known-limitations/checklist.md` | Task 6 完成点 | 已完成（阻断） |
| Task 7 GN-004 复审 | — | GN-004 | 复审结论（警示放行、无阻断） | `7a1f083b-885f-4624-b649-918af9a89efa` | `.trae/specs/eliminate-known-limitations/checklist.md` | B1–B3/W 修复完成点 | 已完成（警示放行） |
| 2026-12-06 收尾复核（W20/W24/W25） | — | GN-004 | B4 阻断 + W27–W34 | `7a1f083b-885f-4624-b649-918af9a89efa` | `.trae/documents/20261206_模块0_真实job槽位与分层校验修复.md` | A7 复查完成点 | 已完成（阻断 B4） |
| B4 修复后完整复审 | — | GN-004 | B5 阻断 + W35–W37 | `7a1f083b-885f-4624-b649-918af9a89efa` | 同上 | B4/W27–W34 修复点 | 已完成（阻断 B5） |
| B5 修复后最终复审 | — | GN-004 | **警示放行、无新增阻断**；W38–W40 | `7a1f083b-885f-4624-b649-918af9a89efa` | 同上 | B5/W35–W37 修复点 | 已完成（警示放行） |

> 复审 lineage：均为同一 agent `resume`（`previous_id=7a1f083b-885f-4624-b649-918af9a89efa`；
> `retry_count` 累计 3：B1–B3/W1–W15 → B4 → B5；`failure_reason` 依次为上述阻断项）。
