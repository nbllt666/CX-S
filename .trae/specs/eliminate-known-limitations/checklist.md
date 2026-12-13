# Checklist

- [x] 引擎 `--help` 含 `--fixed-experts`，启动日志打印 `experts fixed`
- [x] 同一 16-probe 序列两次 dump（CLI flag）逐 bit 相同（`dump_determinism_fixed_slots.json`）
- [x] `probe_manifest.json` 含 `deterministic_experts=true`（单测断言 + **真实作业 `manifest_20261206105245` 产物**，证据 `gate_w20_real_job_manifest.json`）
- [x] gain 在无 active 方向时默认 `409 a10_unavailable`，且审计新增 `rejected=true`
- [x] `gain_require_a10=false` 时保留 `200 + a10_skipped=true`
- [x] 422 越界与 409 不可用均写 `gain_audit.jsonl`（含 `error_code`）
- [x] 成功审计行含 `rejected=false`、`a10_dump`、`a10_lambda_ratio`
- [x] `alpha_norm` 方向级覆盖只改点名方向，其余保持原值
- [x] `gain_override.json` 在重启（新建 app）后自动生效
- [x] `a10_dump` 优先指向 `<steer_dir>/.dump`（真实 E2E）
- [x] 启动时 `--steer-vectors` 与 `--steer-dir` 对齐（单测；本次 yaml 已一致，无修正日志）
- [x] `tools/logits_diff_matrix.py` 产出 8 prompts × 16 步矩阵
- [x] 实验总报告 §15 把已解除的 7 条改为已解除并附证据；4 条保留项写明原因
- [x] 技术文档/部署文档同步错误码（409）与 override 语义
- [x] `current-note.md` 与变更记录三段式已更新
- [x] 全量 `pytest` 全绿：**591 passed / 3 skipped / 0 failed**（636.68 s，`data/reports/pytest_full_20261206_b5fix.log`）
- [x] GN-004 复审结论为警示放行且无阻断（W16–W26 已处置/登记）

## 交接状态（三段式）

**(1) 工程过程**：确定性 dump → probe 集成 → gain 硬化 → A10 同源 → 双真源 → 矩阵 → 文档/回归 → GN-004 首审（阻断）→ 修复。

**(2) 交接状态**：19/19 全部已勾；B1–B5 均已修复并经 GN-004 复审确认；
最终全量回归 **591/3/0**（636.68 s），GN-004 最终结论=警示放行、无新增阻断；W39/W40 为后续观察项。

**(3) 最终结果**：见 `tasks.md` 与实验总报告 §18；证据含 `dump_determinism_fixed_slots.json`、`a10_serene_deterministic.json`、
`gain_gate_e2e.json`、`logits_matrix_serene_fixed.json`、`gate_identity_bitwise_rerun_20261206.json`、
`gate_w20_real_job_manifest.json`、`public_contracts_check_20261206.log`、
`pytest_full_20261206_b5fix.log`；无未闭合阻断项。
