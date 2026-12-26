# 预注册方案：ABCD v4 诊断复制——多随机方向零假设对照（5 种子 × 2 注入配置）

- 预注册时间：2026-12-26 10:42（在 v4 数据采集之前；v1/v2/v3 已完成）。
- 依据：GN-004 审查 W-2 指出 v2 随机仅 2 条件、单种子，通用扰动假说需复现；v2 硬约束 parse 5.0% 仅探索性。
- 目的：用 5 个独立随机种子 × 2 个注入配置（`L19_c0.3`、`multi5_c0.5`）估计“任意扰动”造成的通用行为偏移分布，与 v1/v2/v3 情绪方向读数比较；**仅诊断，不作为情绪方向成功，不改变 Q2-A 阈值/rubric，不 promote、不扩 106**。
- 条件：10 个（5 seeds × 2 C）；每条件 30 prompt × R_inj=1；共 300 注入 + 300 裁判 = 600 GEN（约 30 min）；baseline 复用 pilot3 90；协议/硬约束同前。
- 方向表：`data/generated/emotion171/option4/steer_vectors_loadable_abcd4.json`（slots 150–154，`status=draft_diag_abcd4`、`test_only=true`）；随机方向由 numpy `default_rng(seed)` 生成 per-layer 单位向量（layers 9/14/19/24/29），seed=2026122601..05。
- 判据：仅报告 10 条件 best |Δ|/同向/轴分布及与情绪方向/v2 单随机对照的比较；诊断条件即使命中 Q2-A 也不得作为情绪 steering 成功；若整体仍为负 decision 偏移且幅度与情绪方向同量级，则加强通用扰动假说；若随机方向无稳定偏移，则需重新审视 v2 随机结果（单种子异常/选择噪声）。
- 产物：`etests/{abcd_v4,abcd_v4_raw}.json`、`abcd_v4.md`、`abcd_v4.log`、`abcd_conditions_v4.json`、`abcd4_random_stats.json`。
- 不修改 `public/`、catalog/registration/calibration、既有表/106；不 promote、不扩全量。
