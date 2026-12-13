# Tasks

- [x] Task 1: 引擎 `--fixed-experts`（MoE 确定性 dump）
  - [x] SubTask 1.1: `q36_engine.cu` 参数解析 + 置 `STRATA_Q36_FIXED_SLOTS=1` + 日志/usage
  - [x] SubTask 1.2: `scripts/wsl_build.sh qwen36` 重建（22:11 成功）
  - [x] SubTask 1.3: 用 `--fixed-experts` 跑两次 16-probe dump，逐文件 sha256 对比，落 `data/reports/dump_determinism_fixed_slots.json`（16/16 全等）

- [x] Task 2: 标定服务默认确定性
  - [x] SubTask 2.1: `probe_runner.run_probe` 追加 `--fixed-experts`（已存在则不重复）
  - [x] SubTask 2.2: `probe_manifest.json` 记录 `deterministic_experts=true` + 参数名
  - [x] SubTask 2.3: `tests/test_cx_calib_jobs.py` 断言 probe argv 含该参数；定向回归 107 passed

- [x] Task 3: gain 门控硬化
  - [x] SubTask 3.1: `gain_require_a10` 默认 true，A10 skipped → `409 a10_unavailable`
  - [x] SubTask 3.2: 422/409 写审计（`rejected/error_code/message`）；成功行补 `rejected=false`、`a10_dump`
  - [x] SubTask 3.3: `alpha_norm/g_raw` 方向级映射 + 深度合并
  - [x] SubTask 3.4: `create_app` 启动应用 `gain_override.json`
  - [x] SubTask 3.5: 单测全绿（严格/放宽、方向级、持久化、拒绝审计、方向 dump 优先）

- [x] Task 4: A10 语料同源
  - [x] SubTask 4.1: `_a10_check` 优先 `<steer_dir>/.dump`，返回/审计 `a10_dump`
  - [x] SubTask 4.2: 为 `serene` 恢复确定性 dump（`dump_flag_a` → 方向目录 `.dump`），确定性 A10 0.009770 落 `a10_serene_deterministic.json`
  - [x] SubTask 4.3: 真实 gain E2E 复跑，`a10_dump` 指向方向目录（5.0→422、0.08→200）

- [x] Task 5: 双真相源对齐
  - [x] SubTask 5.1: `cx_serve.__main__._align_steer_vectors`，启动前改写/补齐 `--steer-vectors`
  - [x] SubTask 5.2: 单测（改写/补齐两例）；本次 yaml 已指向同一目录，故启动无修正日志

- [x] Task 6: logits 抽样矩阵
  - [x] SubTask 6.1: 新增 `tools/logits_diff_matrix.py`（多 prompt × 多步，输出 JSON）
  - [x] SubTask 6.2: 实跑 8 prompts × 16 步（678.7 s），落 `data/reports/logits_matrix_serene.json`
  - [x] SubTask 6.3: 报告 §18.3 引用矩阵并修正旧 8 步口径

- [x] Task 7: 文档、回归与审查
  - [x] SubTask 7.1: 技术文档 §4/§7/§8/§9/§11、部署文档、实验总报告 §15/§18 更新（已解除 vs 保留）
  - [x] SubTask 7.2: `current-note.md` 与变更记录三段式更新
  - [x] SubTask 7.3: 全量 `pytest` 全绿：**591 passed / 3 skipped / 0 failed**（636.68 s，`data/reports/pytest_full_20261206_b5fix.log`；历史：590/3/0 `…_b4fix.log`、589/3/0 `pytest_full_20261206_final.log`、587/3/0 `pytest_full_20261205_final.log`）
  - [x] SubTask 7.4: GN-004 独立审查（首审阻断 B1–B3/W1–W15 → 修复 → 完整复审**警示放行、无阻断**；W16–W26 已处置/登记）

# Task Dependencies

- Task 2 依赖 Task 1（引擎必须支持 flag）；Task 4 依赖 Task 3（`_a10_check` 新签名）
- Task 5 独立；Task 6 独立（只读引擎）
- Task 7 依赖 1–6

# 并行编排

| 组 | 任务 | 说明 |
| --- | --- | --- |
| [P1] | Task 1 | 引擎重建耗时，先做 |
| [P2] | Task 3 / Task 4 / Task 5 | 同属 `cx_serve`，同文件按顺序改；与 Task 2/6 可交叉 |
| [P3] | Task 6 | 独立工具，可与 3/4/5 并行（GPU 错峰） |

# 交接状态（三段式）

**(1) 工程过程**：Task 1 引擎 flag → Task 2 probe 集成 → Task 3 gain 硬化 → Task 4 A10 同源 → Task 5 双真源 →
Task 6 矩阵 → Task 7 文档/回归 → GN-004 首审（阻断）→ B1–B3/W 修复 → 复审。

**(2) 交接状态**：Task 1–7 全部完成；7.3 全量回归 **591/3/0**（B5 后最终轮）；
7.4 GN-004 多轮审查：B1–B5 全部修复，最终完整复审=**警示放行、无新增阻断**（W38 已由本日志闭合；W39/W40 登记为后续观察）。

**(3) 最终结果**：确定性 dump 16/16 逐 bit；gain 5.0→422/0.08→200（方向 `.dump`）；矩阵 8×16；文档 §15/§18 已更新。
