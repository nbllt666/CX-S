# Tasks：measure-v2-and-inject-paths（A 测量口径修复 + B 注入路径）

| Task | 内容 | 依赖 | 状态 | 闭合判据 | 产物 |
|---|---|---|---|---|---|
| T1 | 合并方向表 + 10 条件（2 候选 + 6 随机 + 2 反向） | — | **已完成**（12:05） | 表 sha 落盘、条件 JSON 可读 | `steer_vectors_loadable_measure_v2.json`（sha f912da677ba8d8b1）、`measure_v2_a_conditions.json`、`measure_v2_a_table_stats.json` |
| T2 | A 批预注册（写于采集之前） | T1 | **已完成**（12:06；附记 mtime 12:28:09） | 预注册含参数/条件/随机种子/反向/停止规则/产物；附记早于 12:28:28 启动 | `diag_preregistration_measure_v2_a.md` |
| T3 | A 批 smoke（计时/截断/裁判解析）+ 长度探针 + 裁判加固探针 | T1,T2 | **已完成**（12:08–12:27） | 诊断 raw 落盘；参数结论写入附记 | `measure_v2_a_smoke_raw.json`、`measure_v2_a_lenprobe_raw.json`、`measure_v2_judge_harden_probe{512,}.json`、`measure_v2_judge_chat_probe.json` |
| T4 | A 批参数定稿（max_new=256 + chat 裁判模板，采集前写入预注册附记） | T3 | **已完成**（mtime 12:28:09） | 附记含时间戳、smoke/探针读数、最终参数；早于正式批启动 | 预注册 §六 + runner `--judge-mode chat` / `HARDENED_JUDGE_TEMPLATE` |
| T5 | A 批正式采集（baseline 30 + 300 注入 + 裁判 330 + 复评 10） | T4 | **已完成**（s0 12:28–13:24；s1 13:26–14:12；改单引擎顺序） | raw status=complete；硬约束逐项通过；parse 0/330 | `measure_v2_a_raw_s0of2.json`、`measure_v2_a_raw_s1of2.json`、对应 `.log` |
| T6 | A 批合并分析 + 报告 | T5 | **已完成**（14:13–14:14） | `measure_v2_a.{json,md}`：pass=False、0/10、随机零分布、反向、质量、复评一致性齐全 | `measure_v2_a.json/.md`、`measure_v2_A批测量口径修复_报告_20261226.md` |
| T7 | 锚点更新（note、documents、总报告 §八、final report §十五、acceptance md+json、spec 三件套、manifest） | T6,T9 | **已完成**（14:15–15:5x，含 B1 结果与 manifest 补录） | 各锚点同步本次读数与边界；W1–W7 修复 | 多处 |
| T8 | GN-004 独立审查（A 批闭合） | T6,T7 | **已完成**（14:19，警示放行 W1–W7 无 B 项；W 已修） | 审查结论落 checklist §K | `checklist.md §K` |
| T9 | B1 增益调制（g∈{0.0,2.0}）预注册 + 运行 + 报告 | T6 | **已完成**（g0 14:13–15:02；g2 15:03–15:48；合并分析 15:49：pass=False 0/10、硬约束全过、parse 0/330） | 预注册先于采集（ctime 12:30:09）；随机≥3 种子 + 反向；报告落盘 | `diag_preregistration_measure_v2_b1.md`、`measure_v2_b1_{g0,g2}_raw.json/.log`、`measure_v2_b1_conditions.json`、`measure_v2_b1.{json,md}`、`measure_v2_B1增益调制_报告_20261226.md` |
| T10 | B2 同层多方向/多头预注册 + 运行 + 报告 | T9 | 未开始 | 同上 | `..._b2*` |
| T11 | B3 prefill 相位注入（vendor 最小补丁 + 备份 + 重建 + 回归） | T10 | 未开始 | 备份/patch/重建/回归证据；预注册 + 报告 | patch 记录、`..._b3*` |

## Subagent 执行台账

| 阶段标签 | [P]组 | subagent_type | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|
| T8（A 批闭合审查） | — | GN-004 | 独立审查结论：警示放行（W1–W7，无 B 项） | `37ee6a26-4127-461d-aa8b-575dd21186a0` | 本文件 + `checklist.md §K` + `current-note.md`（14:18 节） | 回退至 T6 产物（`measure_v2_a.*`/报告）修订后复审 | 已完成 |
| T9 后（B1 结果与最终交付审查） | — | GN-004 | 独立审查结论：警示放行（无 B 项；W-1..W-10 已处置） | `1604c58e-b706-4ce9-a3d3-e8719f241a86` | 本文件 + `checklist.md §K` + `current-note.md`（15:50 段） | 回退至 T9 产物 | 已完成 |
| T1–T7、T9–T11 采集/分析 | — | 主线程（非 subagent） | 见上表产物 | — | 见上表产物 | 前一已完成 Task 产物 | 见上表状态 |

- 说明：T9–T11 若并行执行，须预先在对应预注册中标注 [P] 组与失败回退点；本轮 GPU 单引擎顺序执行（双引擎并行实测争用慢 2.3×），不使用并行组。
