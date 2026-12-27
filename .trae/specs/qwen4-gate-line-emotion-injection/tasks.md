# Tasks：qwen4-gate-line-emotion-injection

> 状态：全部 **未闭合（待启动）**（S0–S2 三件套已过 GN-004 `b4bf2495-f755-40bd-a200-d4ae5b9d7dff` 警示放行，W-1..W-13 文本项已修订；实现/采集未开始）。
> 依赖顺序见「依赖」列；标 `[P]` 者可并行（单批并行上限 2、全局上限 3）。
> 闭合判据均为预定义；闭合时须有三值状态 + 证据链（raw/log/测试输出/GN-004 记录），不得口头闭合。

| Task | 内容 | 依赖 | 状态 | 闭合判据 | 产物 |
|---|---|---|---|---|---|
| T0 | 门控线架构核对：q4lite `f_hc_read/f_inject/hc_inject_kernel` 落点复核；核对 Qwen3.5/Qwen3.6 门控点（本机无独立 Qwen3.5 档案，按同族 qwen3.6 profile/源码核对并记证据，无实体来源则记「当前不可判定」）；定首期载体与 prefix reuse 等效处理（W-7） | — | 未闭合（待启动） | 报告落盘（含 line refs、证据、缺口）；D1 决策记录 | `.trae/documents/20261227_模块0_门控线准备与硬加偏差复盘.md` 补记或新变更文档（补 frontmatter） |
| T1 | 协议扩展（`GATE` 行或 STEER 可选字段）解析/回执/错误码 + 单测；旧解析器未知字段行为核对；GBIND/STEER 回归；q36 / 非 q4lite 收到 GATE 必须回 `GATE_ERR` 或明确拒绝（W-12） | T0 | 未闭合（待启动） | `pytest` 新用例 PASS + 旧 STEER/GBIND 回归 PASS + GATE 拒绝单测 PASS；协议草案冻结 | 协议扩展代码 + 单测 + 协议说明 |
| T2 | q4lite 门控 δ 注入：δ 加到 `I.raw`（`f_hc_read`→`f_inject` 之间，decode-only，gate=0 不发 kernel）；备份 + patch + 重建日志 + `gate=0` bit-exact 回归；CUDA graph 快路径处理（W-6）；确认目标 HC 模块 `hw.inject.p` 非空 / `I.raw` 校验（W-13）；prefix reuse 等效处理落地（W-7） | T1 | 未闭合（待启动） | 备份/patch/重建日志齐；`gate=0` 同 prompt 输出逐 token 相等；decode-only（prefill 不注入）；graph 路径与 eager 对照一致（或 gate 激活强制 eager）；`inject.p` 非空核实；审计记录 δ_s/`w_s` | 引擎补丁 + 回归 raw/log + 单测 |
| T3 [P] | δ 标定与映射：Qwen4 上测 `c→δ` 响应、饱和段、`w_s∈[0.2,1.8]` 边界、层/模块范围（D4）；选定映射口径（D3，候选 A/B） | T2 | 未闭合（待启动） | 标定报告含曲线/边界/层范围；映射口径冻结写入 spec/预注册 | 标定 raw/json/报告 |
| T4 [P] | Qwen4 同精度方向资产：提取/校准（不得复用 q36 106 表）、`leak_scan` 复扫、随机 ≥3 种子 + 反向（δ→−δ）对照；seed 预先写定 | T0 | 未闭合（待启动） | 资产 sha 落盘；leak_scan 0 hit；随机/反向条件 JSON 可读 | 方向表/calib/conditions JSON/stats |
| T5 | 预注册（先于正式采集）：协议/判据/停损数值（W-8）/随机/反向/规模/Q2-A 阈值不变；过 GN-004 | T3,T4 | 未闭合（待启动） | 预注册 mtime/ctime 早于采集启动；GN-004 审查通过（阻断闭环） | `diag_preregistration_gateline_*.md` |
| T6 | smoke（计时/确定性/gate=0 bit-exact/审计/δ 响应；不入结论） | T5 | 未闭合（待启动） | smoke raw 落盘；参数与结论写入预注册附记（早于正式启动） | smoke raw/log |
| T7 | 正式行为验收采集：baseline（gate=0）+ 候选 δ + 反向 −δ + 随机 ≥3；阶段/规模按预注册；逐条件停损 | T6 | 未闭合（待启动） | raw status=complete、硬约束逐项通过、停损未触发（或触发即停并归档） | 正式 raw/log/条件 JSON |
| T8 | 分析/报告/分级：`analyze_measure_v2.py` 或等价；pass/accepted、随机/反向对照、词特异/主判据、逐候选表；不做 promote | T7 | 未闭合（待启动） | 分析 json/md + 报告落盘；结论分级按预注册；边界未破 | 分析 json/md + 报告 |
| T9 | 锚点/manifest/acceptance/public 校验 + GN-004 交付前终审与 W 处置 | T8 | 未闭合（待启动） | 锚点齐、manifest verify 0 bad、public PASS、终审通过/警示放行且 W 已处置 | 多处锚点 + 验收 JSON/MD + 审查记录 |

## Subagent 执行台账

> 规则：`actual agent id` 必须填真实拉起 ID；主线程内联任务注明「主线程（非subagent）」；未启动的保持「待回填（启动后填入真实拉起ID）」。

| 阶段标签 | [P]组 | subagent_type | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|
| S0–S2 三件套 GN-004 审查 | — | GN-004 | 独立审查结论：警示放行（CAUTION-PASS），无阻断/SOFT_BLOCK，W-1..W-13 | `b4bf2495-f755-40bd-a200-d4ae5b9d7dff` | 本文件 + `checklist.md §K` + `current-note.md` 22:07 节 | 三件套修订后完整复审 | 已完成（W-1..W-13 文本项已修订） |
| T0 架构核对 | — | 主线程（非subagent） | T0 核对报告 + D1 决策 | 主线程（非subagent） | 准备稿/新变更文档 | 回退至准备稿 | 未闭合（待启动） |
| T1 协议扩展 | — | 主线程（非subagent） | 协议扩展 + 单测 | 主线程（非subagent） | 协议说明 + 测试文件 | 回退至 T0 产物 | 未闭合（待启动） |
| T2 引擎补丁 | — | 主线程（非subagent） | 补丁/备份/重建/回归 | 主线程（非subagent） | `engine_patch/` + 变更文档 | 回退至 T1 产物 / 备份恢复 | 未闭合（待启动） |
| T3 δ 标定 | — | 主线程（非subagent） | 标定 raw/报告 + 映射冻结 | 主线程（非subagent） | `data/reports/motivation_v2/etests/` + 变更文档 | 回退至 T2 产物 | 未闭合（待启动） |
| T4 方向资产 | [P]组1 | parallel-sub-agent | 方向表/calib/conditions + stats | 待回填（启动后填入真实拉起ID） | `data/generated/emotion171/option4/` + `etests/` | 回退至 T0 产物 | 未闭合（待启动） |
| T5 预注册 | — | 主线程（非subagent） | 预注册文件 | 主线程（非subagent） | `etests/` + 变更文档 | 回退至 T3/T4 产物 | 未闭合（待启动） |
| T5 预注册 GN-004 审查 | — | GN-004 | 独立审查结论 | 待回填（启动后填入真实拉起ID） | `checklist.md §K` + `current-note.md` | 预注册修订后完整复审 | 未闭合（待启动） |
| T6 smoke | — | 主线程（非subagent） | smoke raw/log | 主线程（非subagent） | `etests/` + 预注册附记 | 回退至 T5 产物 | 未闭合（待启动） |
| T7 正式批（采集） | — | 主线程（非subagent） | 正式 raw/log/条件 JSON | 主线程（非subagent） | `etests/` + 变更文档 | 停损/失败分支另写预注册 | 未闭合（待启动） |
| T8 分析/报告 | — | 主线程（非subagent） | 分析 json/md + 报告 | 主线程（非subagent） | `etests/` + 锚点 | 回退至 T7 产物 | 未闭合（待启动） |
| T9 交付前 GN-004 终审 | — | GN-004 | 独立审查结论 | 待回填（启动后填入真实拉起ID） | `checklist.md §K` + 本台账 | 回退至 T8 产物修订后复审 | 未闭合（待启动） |
