# Checklist：measure-v2-and-inject-paths

## A. 预注册纪律
- [x] A 批预注册早于正式采集（12:06 写定；附记 mtime 12:28:09，早于 12:28:28 启动；smoke/探针仅诊断，不进正式统计）
- [x] 随机种子清单预先写定：seeds 2026122601/02/03 × {multi5_c0.2, multi5_c0.5}（6 条件）
- [x] 反向 −v 对照预先写定：slot 240=−230、241=−249（精确取负 maxdiff=0）
- [x] 参数定稿附记在正式采集前写入（max_new=256、chat 裁判模板；时间戳已按 mtime 口径更正）

## B. 硬约束（A 批报告逐项）
- [x] identity_ok 全 true（300/300）
- [x] inject_failures = 0
- [x] audit_missing = 0
- [x] zero steer units=0（zero_ok）
- [x] judge 阶段无 steer_audit
- [x] baseline 阶段无 steer_audit
- [x] parse failure rate < 5%（0/330 = 0.0%）

## C. 判定口径
- [x] Q2-A 阈值（1.0 / 20-of-30）未改
- [x] rubric `ba-3axis-v1` 未改（rubric_text sha 与 pilot3 一致）
- [x] pass 只认 emotion_candidate（随机/反向对照即使命中仅诊断）
- [x] 词特异效应须幅度与方向同时超过同配置随机 max（结论：未超）

## D. 诚实披露
- [x] 截断率（100%）、句末标点率（16.7%）、judge 复评一致性（10/10）、配对 SEM（0.16–0.44）已报告
- [x] condition_valid=false 条件逐条列出（无；10/10 valid）
- [x] 未 promote、未扩 106、106 保持 draft、T5/T7/T9 blocked、未改 public/

## E. 锚点与交付
- [x] current-note.md 七字段更新（14:18 追加节；含做到哪了/为什么/未闭合项/接续入口）
- [x] .trae/documents/ 变更记录（含三段交接）
- [x] 总报告 §八 / final report §十五 / acceptance md+json 同步；spec/tasks/checklist 同步（W1/W2 修复）
- [x] artifacts_manifest.json 补录 measure_v2 条目（138 条；新增 38 / 更新 5；GN-004 抽核 bytes/sha 全部吻合）
- [x] B1 结果与锚点已同步（`measure_v2_b1.*`、报告、note/`documents`/总报告 §八/final report §十五/acceptance md+json）；[ ] B2/B3 未开始（未闭合）
- [x] tools/check_public_contracts.py PASS（27 文件）
- [x] 无遗留后台进程（Windows 宿主已核对无 python/strata；WSL 内未能独立复核，GN-004 观察项）

## K. GN-004 审查记录
- [x] A 批闭合审查（2026-12-26 14:19；agent `37ee6a26-4127-461d-aa8b-575dd21186a0`）：**警示放行**，无阻断、无 SOFT_BLOCK；W1–W7（spec/tasks/checklist 状态过时、未闭合项不精确、时间戳 12:31/14:30、elapsed 口径、per-shard shuffle、B1 预注册时间）已按建议修复；独立行级重算确认 baseline 30/30 截断、300/300 identity_ok、330/330 parse_ok、10/10 复评、边界未破。
- [x] B1 及最终交付 GN-004 审查（2026-12-26 15:5x；agent `1604c58e-b706-4ce9-a3d3-e8719f241a86`）：**警示放行**，无阻断、无 SOFT_BLOCK；独立行级重算核对 B1 全部指标（候选 g0 warmth −0.4667/8-of-30、g2 −0.3333/6-of-30、随机 max 0.200/0.367、反向 0.000/+0.067、clamp_hit 20.7/9.8/29.2/0、300/300 identity、parse 0/330）、口径未改、边界合规、manifest 138 条全部吻合；W-1..W-10（预注册 mtime 被重写口径、acceptance json 12:31 残留、spec 头部/checklist 旧条目、note 未闭合项、acceptance md 15:55 时间戳、per-g 随机零分布、B1 prereg 字段披露、预注册拟名差异、截断率精度 99.7%、变更文档 frontmatter/三值术语）已处置。

## F. B1 增益调制（g∈{0.0,2.0}）
- [x] 预注册先于采集（ctime 12:30:09，早于 14:13）；随机种子 2026122601/02/03 预先写定；反向 −v（slot 240）同批
- [x] 采集完成：g0 14:13–15:02（2917.0 s）、g2 15:03–15:48（2732.7 s）；各 150 注入 + 150 裁判
- [x] 硬约束全过：300/300 identity_ok、inject_failures=0、audit_missing=0、zero_ok、无 steer_audit、parse 0/330=0.0%
- [x] 结果如实：pass=False 0/10；候选 warmth g0 −0.467(8/30)/g2 −0.333(6/30)；随机 g0 max 0.200 / g2 max 0.367；反向最佳轴 Δ 0.000/+0.067（无翻号）
- [x] clamp/审计诊断已披露（clamp_hit_both 均值；audit_truncated=true、overflow 191、injected_layers=1275）
- [x] 报告 `measure_v2_B1增益调制_报告_20261226.md` + 锚点同步 + manifest 补录
- [ ] B2（同层多方向/多头）、B3（prefill 注入）——未开始
