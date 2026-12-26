# 预注册方案：ABCD 联合覆盖 Stage 3（跨词中心化方向）

- 预注册时间：2026-12-26 08:42（Stage 3 数据采集前；ABCD v1 已完成，v2 运行中）
- 依据：
  - ABCD v1（30 条件）`pass=false`、0/30，best 0.7778（9/30），25/30 最佳轴为负 decision；
  - 检查 v1 `fusion_all` 的 3 词方向几何：pairwise cos **0.38–0.61**、mean_vec_norm≈**0.81** → 3 词方向共享强公共成分；该公共成分可能是通用负 decision 偏移来源（非词特异情绪语义）；
  - 按 T5 口径对每层做跨词中心化：`u_w = unit(v_w − mean_w v_w)`（v 为 v1 fusion_all / fusion_dec 的单位方向），再逐层归一化。中心化后 pairwise cos 变为约 −0.32~−0.65（去共享成分）。
- 目的：检验去共享成分后的词特异方向在 `multi5_c0.5` 与 `L19_c0.3` 下是否有更强的词特异效应/是否改变通用负 decision 偏移；不改 Q2-A 阈值/rubric、不扩 106 词、不 promote。

## 条件（9 个）

- 3 词 × `centered_fusion_all` × `multi5_c0.5`（layers 9/14/19/24/29，每层 c=0.5）= 3；
- 3 词 × `centered_fusion_dec` × `multi5_c0.5` = 3；
- 3 词 × `centered_fusion_all` × `L19_c0.3` = 3。
- 每条件 30 条原 prompt × R_inj=1；共 270 注入 + 270 裁判 = 540 GEN（单引擎约 28 min）；baseline 复用 pilot3 90；协议/硬约束/Q2-A 同前。
- 方向表：`data/generated/emotion171/option4/steer_vectors_loadable_abcd3.json`（slots 140–145，`status=draft_diag_abcd3`、`test_only=true`）；不修改既有表/106/注册。

## 判据与分支

- 主判据不变：任一条件 Q2-A `condition_passed=true` 且硬约束全过；若仍全部未达，报告 9 条件分布与中心化前后词间 cos 对比，不移动阈值、不 promote、不扩全量。
- 若出现命中：同样只作为候选信号，另行确认 + 人工审查后再谈。
- 产物：`etests/abcd_v3{,_raw}.json`、`abcd_v3.md`、`abcd_v3.log`；分析汇总到 ABCD 总报告。
- 不修改 `public/`、catalog/registration/calibration、既有 106 方向。
