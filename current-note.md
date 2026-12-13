# current-note（交接锚点）

## 活跃 change-id：expand-emotion-directions-171（2026-12-13）

| 字段 | 内容 |
|---|---|
| 做到哪了 | **T0/T1/T3/T6a/T6b/T6c/T6d/T7b/T7c/T8 = completed**（目录 106、槽位 256 真机 slot=105、12 方向提取 cosine 0.9995、动力学 63 passed、配置/插件 68 passed、CX-S 判定 18 passed、旋钮 23 passed、Dream 章节 20 passed、禁止注入 34 passed、Qwen4 文档）；**T2/T4/T5/T7 = in_progress**，**T9 = pending**。T4 未达 0.60：故事级 0.4583、token 级 5 层嵌套选层 0.4313、PCA 单轴部分对齐（故事级 PC1-valence r=−0.50、PC2 混合两轴；token 级 PC1-valence −0.63、PC2-arousal −0.76），前两主成分累计不足 50%，无干净二维结构，`meets_paper_geometry=false`。已后台启动论文规模生成并在 **23:00 手动停止（收工）**：实际 **902/14,400（6.3%）**，happy 462/1200、其余 11 词各 40；5.86s/篇、零失败批、断点 `stories/daemon_state.json` 可续。**GN-004 阶段审查 `2812c0b4` 警示放行，F1～F6 已全部修复**：F1 Dream decider 改走 CX-S `/v1/affect/decision`（13 passed，失败回退标 degraded）；F2 loadable 表 `test_only=true` 且生产零引用；F3 vendor 6 文件备份 + 全量 995 行 patch + T1-only 108 行 patch；F4 note 措辞；F5 注释；F6 顺序回归 CX-S 870 passed（1 既有 flaky）、CX-O 6403 passed、契约三项 PASS。原因分析见 `data/reports/motivation_v2/t4_root_cause_analysis.md`。 |
| 为什么 | 用户要求注入改为 171 情绪方向体系（实际清单 105 情绪 + 奶茶 = 106）、按论文规模生成故事、新增理性↔情绪化强度旋钮与非线性动力学、判定与模型推理归 CX-S、Dream 与主 LLM 同受注入但按章节拐点切换、摘要/记忆管理禁止注入。 |
| 未闭合项 | ① T4 达标（按 5.86s/篇约 23–25h，后台已跑 5.1%）；② T5 12 方向仍 draft、injectable=0；③ T7 仅链路证据、A10 未跑；④ T2 全量 127,200 篇未完成；⑤ 106 词中仅 12 词有方向；⑥ 契约 §7.9/§7.10 待人类追认；⑦ `steer_vectors_loadable` 的 `test_only/warning` 是否被引擎 loader 忽略属静态推断、未重跑验证；⑧ T9 验收 overall=fail 仅源于 AC-3/AC-4 词覆盖（12/106），其余 12 pass、3 unknown。 |
| 接续入口 | 读 `.trae/specs/expand-emotion-directions-171/{spec,tasks,checklist}.md`；恢复生成：`python build\motivation_v2\emotion171\gen_daemon.py --topics 100 --per-topic 12 --max-hours 2 --batch-words 1 --batch-topics 25`；提取：`extract_token_level.py` / `extract_directions.py`；验证：`evaluate_token_level.py`；注册：`register_directions.py`。 |
| 人类裁决记录 | 扩槽 256、Qwen3.6 单卡先行、单层（第 20 层）先标定、本地 35B 生成、论文规模、强度旋钮、非线性、判定/推理归 CX-S、Dream 章节拐点、摘要/记忆禁止注入；**Qwen4 注入走门控层乘法（`δ_s` 偏置 → `w_s` 调制），不硬改 KV**；并行上限 5（框架上限不可破）。 |
| 请示追踪 | 契约 §7.9/§7.10 待追认；T5 是否允许 draft 方向进入“仅链路验证”注入待明确；T4 若扩样仍不达标是否缩范围待裁决。 |
| 审查状态 | 情绪方向阶段审查已发起（后台）；此前 implement-motivation-affect-engine 的审查链见下方旧节；T9 未开始。 |

## 旧 change-id：implement-motivation-affect-engine（2026-12-13 台账刷新）

| 字段 | 内容 |
|---|---|
| 做到哪了 | 契约冻结生效（人类"批准冻结"，65 冻结/99 总数）；双仓 public 落盘（CX-S 38 + CX-O 38，BASELINE 17→23）；**已完成 T0/T2a/T3/T4/T7/T8/T13b/T17**，**部分完成 T2b/T5/T6/T9b/T10/T10a/T11/T12/T13a/T14/T15**，**阻塞 T1/T9**，**未开始 T16**（逐项证据见 tasks.md 各 Task 与 §5 GN-004 发现处置台账；状态统计 **8 completed / 11 in_progress / 2 blocked / 1 pending = 22 项**）。读数（**2026-12-13 时点**，主线程本轮实测）：CX-S 全量 **738 passed / 5 skipped / 0 failed**、`check_public_contracts.py` **PASS**（23 文件基线）；相对 2026-12-12 的 723/5 的**差值来自后续分支新增用例**（T15 删除 22→38、T13b 前端增补、AC-13 评估与 T2b 稳定性探针），非删改既有用例；本刷新分支未复跑、未落独立日志。CX-O `CX-O-SERVER` 全量 **6135 passed / 0 failed**（同一时点；2026-12-12 为 6125/0、279.77 s）、autonomy/config 契约子集 144 passed；CX-O 仓库根目录 `pytest` 因单仓多子项目无配置产生 41 个 collection error（既有结构问题）。报告：`data/reports/motivation_v2/full_regression_20261212.md`（2026-12-12 快照）。 |
| 为什么 | 用户要在方向注入之上实现 AI 自身类人动机，动机派生情绪方向；多模态类 JEV 判定与主模型共享视觉塔。硬裁决：双轨判定（在线 Strata choice-token / 离线 HF Pointer）、decode 前注入、视觉一次编码、视觉先校准、mode 求交 fail-closed、外围入口全纳入但非角色 LLM 排除、后续 vLLM、默认 shadow；并行上限提至框架上限 5。 |
| 未闭合项 | ① **T9a（vendor 引擎 `GBIND`/`BIND_OK`）未实现**→T9 blocked、AC-14/AC-7 不可判定，改 vendor 需人类单独授权；`engine_patch/GBIND_DESIGN.md` + `gbind_q36.patch.draft` 已登记为 T9 子产物（**draft，未 apply/未编译/未测试**）。② T2b 的 U1/U3/U5/U8/U9/U10 在**连续两检查点**均为「当前不可判定」→ 需 **L3 升级**或由 T9a 承接（U8 明确由 T9a 承接）。③ AC-3 载体字段 `control`/`target_relevance` 待补（`t5_reducer.md` D-7）+ AC-3 提案 A1/A2/A4/A5/A8 待人类裁决（ASK-18～22）。④ **真实 provider→CX-S 图像闭环未取得**（T11 TR-11.3；GPU0 显存被外部占用 19,960/20,480 MiB）；**PROV-E 仅 E01/E02/E06–E10 逐入口参数化**，其余为传导覆盖或显式排除，E14/E15 语音仅断言不注入 prompt、无 steer 出站断言（部分纳入）。⑤ **B5–B12 专属 E2E 未编写**（s0402 闸门已 PASSED：106 文件/929 用例、tsc 0 error、Playwright 6 例；`AutonomyPage.affect.test.tsx` 31 例中仅 18 例在最后一次闸门日志内）。⑥ 六项 rubric 未独立评分（TR-5.3/6.3/10.4/10a.4/13.3/14.2）。⑦ **T15 未联调真实 HTTP**（38 passed、聚合中位 6.2 ms，同进程/替身）。⑧ 校准仅 `synthetic_rendered` 域且 manifest 为 `fixture=true` / `key_scope=test_only`（**只算 fixture 域达标**），真实照片一律 `visual_domain_mismatch`，图像 9 题按设计 6 skip + 3 文本替代。⑨ Pointer 头 choice 留出 **0.25 = 随机**（无可用效果、`generalization_claim=false`）。⑩ `public/interface_stub/cx_serve/config.pyi` 未声明 `ModelConfig.vision`（stub 检查仍 PASS，补契约需人类授权 + s0601）。⑪ T7 枚举缺口需 s0601（independent_llm、feedback、calibration.affect、execution_track）；M1 `$id` 分仓口径与 test_samples 集合口径待裁决（ASK-23/24）。⑫ **F-01～F-08 已由 GN-004 复验（agent `620e8b39`）判定实质闭合**（F-02 原始 samples 独立重算、F-03 代码直读、F-07 三对 sha 相等）；4 个真实缺陷（`zeroed` 签名、导出样例 `ok`）已修，`test_affect_*` 468 passed。**新 findings N-01～N-07 中，N-02（基线刷新 b9a0385d）/N-03（CX-O schema 整文件覆盖）/N-07（§1 #60 sha 重写）为治理动作，待人类追认**；N-01（ASK 漏 A3/A6/A7、含已失效 A8）待补；N-04（修复批缺逐变更留痕）待补；N-06（T9a 授权未提交请示）待裁决。 |
| 接续入口 | 先读 `.trae/specs/implement-motivation-affect-engine/tasks.md` §4/§5（状态 + F-01～F-13 处置）、`checklist.md` §E/§F、`data/reports/motivation_v2/full_regression_20261212.md`、`contracts/FREEZE_PACKAGE.md`；再按依赖推进：**复验 F-01/F-02/F-03/F-04/F-07/F-08** → 人类裁决 ASK-18～24 与 T9a 授权 → T11 真实图像闭环 → T15 双仓 HTTP 联调 → T16 总验收（含 B5–B12 E2E 与 T13b 新增 13 例复跑）。CX-S public 回退方法见 `.trae/documents/20261212_模块0_动机v2_CX-S_public落盘.md` §3.8。 |
| 人类裁决记录 | ASK-01～17 摘要见 checklist §E；关键：10=双轨头、11=视觉先校准、12=mode 求交 fail-closed、13=外围全纳入+非角色排除、15=批准契约冻结、16=observation.visual 并入冻结、17=离线 Pointer 头本轮训练。Spec 批准与并行上限 5 已留痕。**新增待裁决 7 条：ASK-18～22（AC-3 提案 A1/A2/A4/A5/A8）、ASK-23（M1 `$id` 分仓口径）、ASK-24（`public/test_samples` 集合口径），均未获答复。** |
| 请示追踪 | **悬空请示 8 条**：ASK-18/19/20/21/22（AC-3 提案 A1/A2/A4/A5/A8）、ASK-23（M1 `$id` 分仓口径）、ASK-24（test_samples 集合口径）——均"待裁决"，原文待主线程从 GN-004 阶段审查 `ec42137d` 补录；T9a"授权修改 vendor/strata"待请示（未提交）。已闭合：HUMAN-CONTRACT-FREEZE（2026-12-12）、HUMAN-HEAD-FREEZE（ASK-10）；**HUMAN-DELIVERY 未闭合**。 |
| 审查状态 | 计划审查 R1～R5（R5 警示放行）；契约审查：预审 `c2d9942f` → R6 `6aa364c8` → R7 `ee36bbb7` 警示放行；阶段审查 `ec42137d` 阻断于 F-01～F-08；**复验 `620e8b39` 警示放行：F-01～F-08 实质闭合，无阻断、无 SOFT_BLOCK**，新增 N-01～N-07（三项治理追认、两项登记补全、一项 T9a 授权）。**T16 不可进入**：仍有 11 in_progress + 2 blocked + 1 pending，且 AC-5/7/12/14 依赖 T9a。交付 Review 未开始。 |

### 三段交接

1. **工程过程**：规划（现状核查/三方案/开源选型/R1～R5）→ 人类批准 Spec → T0 census+回退基线 → T1 探针（blocked）→ T2a 契约冻结（人类批准、七步全 0）→ 双仓 public 落盘 → 契约预审/R6/R7 → T2b 真机事实 F1–F5 → T3/T4/T5/T6/T7/T8/T9b/T10/T10a/T11/T12/T13a/T14 并行实现 → 2026-12-12 两仓全量回归与契约自检 → 2026-12-13 GN-004 阶段审查 `ec42137d`（F-01～F-13）与台账刷新（T13b 拆分登记 completed、T15 上调 in_progress、新增 T17、两仓读数刷新）。
2. **交接状态**：**8 completed**（T0/T2a/T3/T4/T7/T8/T13b/T17）、**11 in_progress**（T2b/T5/T6/T9b/T10/T10a/T11/T12/T13a/T14/T15）、**2 blocked**（T1/T9）、**1 pending**（T16）；checklist 勾选 A 12/12、B 0/6、C 8/18、D 3/9 = 23/45，E 段 ASK-18～24 待裁决。
3. **最终结果**：读数（2026-12-13 时点）CX-S 738 passed/5 skipped/0 failed + 契约 PASS（23 文件）；CX-O-SERVER 6135 passed/0 failed；差值来自后续分支新增用例。T13b 前端 31 用例/tsc 0 error；T15 38 passed、聚合中位 6.2 ms（未联调 HTTP）；T17 choice 留出 0.25（随机、无可用效果、`generalization_claim=false`）。**不得**据此声称 JEV 判定、decode 前绑定、20 轮真机一次编码、真实全入口闭环、双仓删除 HTTP 闭环或交付已完成；F-01/02/03/04/07/08 待复验。

---

更新时间：2026-12-12 09:15（D1/D2 + GN-004 全部发现闭环；最终全量 610 passed / 0 failed / 3 skipped；部署包已重打包）
现行 spec：`.trae/specs/add-custom-direction-calibration-service/`（已闭合）；
`.trae/specs/eliminate-known-limitations/`（限制解除轮，已闭合：B1–B5 全修复，GN-004 警示放行）

## 1. 目标
把"随机占位方向"换成**真实残差标定**，补齐 A7/A10/vLLM parity 证据，并把源文档收口为根目录唯一的 v4.0；
本轮再加**独立标定服务 `cx_calib`（8090）+ 推理侧注入调整 API**（不与 CX-O 集成），产出完整实验报告与两套文档。

## 2. 做到哪了
上一 spec（`audit-gaps-and-repair-source-doc`）Task 1–5 已完成并审查放行（GN-004 两轮：首轮阻断 → 修复 → 第二轮警示放行、无 SOFT_BLOCK）。
其后按人类"234 都要"做了增强轮：全层标定 39 层、`alpha_norm` 0.012→0.05（α=0.221）、残差可复现性排查（根因=专家槽位累加顺序）。
最近一次全量测试：**610 passed / 0 failed / 3 skipped**（666.80 s；
`data/reports/pytest_full_20261212_w1w3.log`，含 D1/D2/R1/R2/B1/B2/W1/W3 全部回归）。
B1/B2 轮为 610 passed / 3 skipped（658.41 s，`pytest_full_20261212_b1b2.log`）；
R1/R2 轮为 604/3/0（882.13 s）；D1/D2 首轮为 597/4/0（718.84 s）。
q36 握手用例曾因主线程清理 E2E 引擎 exit 15 而 skip，单跑 1 passed（399.76 s）。
上一次：591/3/0（B5 轮 636.68 s）。历史：590/3/0、589/3/0、587/3/0。
public 契约自检 PASS（17 文件基线 + 模块映射/签名/基类/字段校验）。
GN-004 最终结论：警示放行、无新增阻断；W38 已由上述全量日志闭合，W39（提交后段失败的孤儿 job.json）与 W40（返回类型自动比对）登记为后续非阻断观察。
本轮（spec `add-custom-direction-calibration-service`）自定义方向标定服务已实现并端到端跑通（`serene` 方向激活 + `applied=true` + gain 200）：
`cx_calib`（8090）提交 8+8 样本 → job `serene_20261205193635` `done`（193 s、16 条 dump、`d'=2.547`/`AUC=0.972`/`τ_GDN=2.3977`）→
激活（`registry.active=serene_20261205193635`、`compat_sha256=b87991885…`）→ 审计 `applied=true / units=2 / degraded=false` →
`/v1/injection {"alpha_norm":0.08}` 200。
GN-004 首轮**阻断 B1** 已修：gain 的 A10 门控原先用冻结 α 且只看 `ratio_final`（恒 ≤ ε），422 不可达；
现改为按 override 系数重标单元 + `λ/ε_row < 0.5`（每行自身 ε 归一）/ λ 前比值 > 0.5 判据，并修 `--steer-dir` 启动时
`runtime.steer_dir` 为空导致 A10 永远 skipped 的缺陷。真实 E2E：`alpha_norm=5.0 → 422 a10_violation`
（`ratio_pre=1.5396`、`λ_min=0.0372`）、`0.08 → 200`（`ratio=0.0157`、`ratio_pre=0.2337`、`λ_min=0.0673`），
证据 `data/reports/gain_gate_e2e.json`。
GN-004 第二轮结论为**警示放行**（W1–W5：λ 判据量纲、note 预写、文档"不落盘"表述、测试污染证据、证据指针错位），
五项已修（λ 改为逐行 λ/ε 归一、测试产物落 tmp、note/文档口径、`gain_a10_steer.json` 已按 α=0.08 重生成），
随后定向复审**警示放行、无阻断**（上一 spec 已闭合）。

限制解除轮（`eliminate-known-limitations`）：
- 引擎新增 `--fixed-experts`（= `STRATA_Q36_FIXED_SLOTS`），22:11 重建；16-probe 两次独立 dump **逐 bit 相同**
  （`data/reports/dump_determinism_fixed_slots.json`；与旧 env 跑法也逐 bit 相同）。
- `cx_calib` probe 默认带 `--fixed-experts`，manifest 记 `deterministic_experts=true`。
- gain：默认 fail-closed（`409 a10_unavailable`）、422/409 写审计、A10 优先方向 `.dump`（`a10_dump`）、
  启动应用 `gain_override.json`、`alpha_norm/g_raw` 支持方向级映射、启动对齐 `--steer-vectors`。
- 真实 E2E（方向 `.dump`）：`5.0 → 422`（ratio_pre 1.4957、λ/ε 0.5438）、`0.08 → 200`（0.015341、0.2271、0.9527）。
- `tools/logits_diff_matrix.py` 已跑 8×16（`--fixed-experts`）：`max_kl=5.954e-3`、top-1 0/128、pos0 全逐 bit
  （`data/reports/logits_matrix_serene_fixed.json`；未固定槽位版 `logits_matrix_serene.json` 作对照）。
- GN-004 完整复审=警示放行（无阻断、无 SOFT_BLOCK）；W16 的 A7 时效问题已复查：当前 `65acd89e…` 与 f73230d pristine
  logits 同为 `186f7525…`（`gate_identity_bitwise_rerun_20261206.json`）。
- 2026-12-06 收尾：W20 由真实 job `manifest_20261206105245`（done，slot 2/3）闭合；同时修复 `slot_neg` 分配与
  单组层前置校验（`20261206_模块0_真实job槽位与分层校验修复.md`）；W24/W25 由 `public/` 契约基线与根 `AGENTS.md` 闭合。

注入效果端到端实测（`20261206_模块0_注入效果实测.md`，报告 `data/reports/注入效果端到端实测_20261206.md`）：
- 方法：真实 HTTP + 5 条件 × 3 提示词 × 6 采样（`temperature=0`），以条件内自相似当噪声地板，
  `shift=1-cross/within` 衡量净偏移；因实测发现**贪心解码也非逐 bit 可复现**（基线 within≈0.815），单条 A/B 无效。
- 结果：`pos_l31`（2 unit）shift≈0.17；`pos_l16`（24–39 层，32 unit）shift≈0.82（只算完整回答 0.55）；`neg_l16`≈0.71；
  `restore`≈0.05（基线零效应 0.00，无跨轮残留）。同一提示词基线 `平静，专注` → 反向 `兴奋，绝望`、正向 `平和且专注`。
- 剂量：α 0.05→0.25（κ 0.8→1.0）shift 0.8225→0.8286（饱和，A10 λ 收缩所致）；有效旋钮是**层覆盖**。
- 副作用：正向多层注入把短答拖成思维链（70.2→396.7 字，1.13s→4.15s）；反向更短更冲。
- **未闭合 D1**：1–39 层（按编译规则推断 78 unit）超过 `MAX_UNITS=64` → `prepare` 把 422 吞成恒等降级，
  HTTP 200 + `degraded=true`；chat `usage` 不带原因（仅 `/v1/debug/steer` 暴露 reason），审计行无原因字段。
- **未闭合 D2**：调用 `/v1/admin/steer/gain` 后 `_merge_coeffs` 产出 `source="gain_override"`，
  `_normalize_coeffs` 只认 `"decider"` → 之后所有注入静默失效（重启回放 `gain_override.json` 同样中招）。
  隔离复现：`data/reports/d2_repro_20261206.json`（gain 前 `applied=true/units=2`，gain 后 `applied=false`）。

## 3. 为什么这么做
- `assistant_axis` 用**同一条 user turn 的双 framing**（助手 vs 角色卡）：依据 Assistant Axis（persona 空间第一主成分 = 助手 vs 其他实体）；
  Tracing Persona Vectors 的 `h ← h + c·μ·v/‖v‖` 与本项目 `alpha_abs = κ·α_norm·h_norm` 同构。
- 方向 = 每极相对**语料质心**的单位向量；8+8 均衡语料下两极天然反向（`cos≈−1`），
  非均衡时才出现明显夹角（`pairs.json` 的 `mode=independent` 指"各极对质心"，不是"两极正交"）。
  `τ_g = p99(|⟨h,â⟩ − p̄|)`。

## 4. 关键数字（可复核）
| 项 | 值 |
| --- | --- |
| probe | 124 条 / 8,188 token（HF：role-play-bench / roleplay-zh / alpaca） |
| 标定 | **39 层**（全层）；`τ_gdn=2.2953`、`τ_qsa=4.6739` |
| compat | `compat_sha256=5549305…`、`chat_template_sha256=1b836156…` |
| 服务 | `applied=true / units=2 / degraded=false`；18:31 run（全层 + α_norm 0.05）layer 10/31 均可注入 |
| A7 | logits `186f7525…` 两份字节相同（14-token prompt） |
| A10 | 124 行 PASS，`max‖ΔH‖/‖H‖=0.00935`（α=0.221），λ∈[0.0662,0.0698] |
| 幅度 | α 0.053→0.221：decode KL 3.29e-6→4.96e-6，max|Δlogit| 0.72→0.81，top-1 仍 0 翻转 |
| vLLM | dummy 权重 `/v1/models` + chat 200（接口级 parity） |

## 4b. 人类授权留痕（Task 1 破坏性删除）
- 2026-12-05 本轮会话，人类明确"**批准执行**"，并追加"建议再加点 RP 数据集（作对照）"；据此执行
  根目录 v3.18 副本删除、`docs/` 下 v4.0 删除（`docs/legacy/` 存档保留），以及后续标定/证据链工作。
- 本条为**事后追溯记录**：删除动作发生时以该批准为依据，未在删除前单独落盘确认文本。

## 5. 未闭合项（三值标注）

**已闭合（限制解除轮）**
1. 残差 dump 跨位置不可复现 → `--fixed-experts`（probe 默认），16/16 两次 dump 逐 bit 相同。
2. A10 语料不同源 → gain 优先方向 `.dump`（`a10_dump` 可追溯）；确定性复算 0.009770。
3. gain 门控 fail-open → 默认 `409 a10_unavailable`（`gain_require_a10=false` 才放行）。
4. 422 不写审计 → 422/409 均写 `gain_audit.jsonl`（`rejected=true`、`error_code`）。
5. override 不跨进程 / 全局标量 → 启动自动应用；支持 `{dir_id: value}`。
6. 双真相源 → 显式 `--steer-dir` 时启动对齐 `--steer-vectors`（未显式则沿用 yaml）。
7. KL 仅 1 prompt × 8 步 → 8×16 矩阵（并注明旧 KL 值的 n=8 口径）。

**仍保留 / 未闭合**
1. A10 仅覆盖 layer 31 / QSA / 2 units（GDN 的 ε 未被此次请求行使）。
2. vLLM 为 dummy 权重接口 parity；真实权重 22.85 GB > 单卡 20 GB。
3. en 侧 12 对轴对照共用同一条 user turn（README §5.3）。
4. 方向槽位上限 16；`--mtp` 必须为 0；单卡串行（`max_jobs=1`）。
5. ~~GN-004 复审~~ → **已闭合**：B1–B5 全部修复；最终完整复审**警示放行、无新增阻断**。
6. 后续观察（非阻断）：W39 提交后段失败可能遗留孤儿 `queued/job.json`；W40 checker 尚未自动比较返回类型注解。
7. ~~**D1（注入实测）**~~ → **已修复（2026-12-11）**：`units_exceeded` 带稳定 code，
   `prepare` 对该类请求错误原样上抛 → 39 层 78 unit 实测 **422**；其余编译失败仍 A9 降级。
   chat/流式 `usage.degraded_reason` 与审计行同名字段已补齐（正常 `""`）。
8. ~~**D2（注入实测）**~~ → **已修复（2026-12-11）**：`_merge_coeffs` 的 source 改回 `decider`；
   真实引擎 gain 后同一请求仍 `applied=true/units=2`。
   以上见 `.trae/documents/20261211_模块0_D1D2静默降级修复.md`、`data/reports/d1d2_e2e_20261211.json`。
9. GN-004 终审 W1–W4：W1（旧后端降级入口统一）、W3（derived_g_zero 区分 debug/decider）、
   W4（计数顺序）已处理；W2（非法 κ 稳定码未全链统一）为低优先观察，未扩大修改面。
   部署包 R3 已闭合：`dist/CX-S-quickstart.zip` SHA256
   `83EBAE97287146C71777392BA82B8FB028BC4B68ADF951EEC252B08B8DB88EC3`。

**5b. 项目级结构偏差（2026-12-06 已全部处理）**
- ~~`public/` 不存在~~ → 已建立三层契约（`schema/` 4 份、`interface_stub/`、`config_template/` 2 份）+
  `BASELINE.json`；`python tools/check_public_contracts.py` PASS（真实产物、配置默认值、SHA256 基线）。
  基线只能在人类授权契约变更后用 `--update-baseline` 重算。
- ~~根目录无 `AGENTS.md`~~ → 已按 rules-4 四段结构建立，并写入本项目依赖方向与槽位/τ/原子写/gain 约定。

## 6. 接续入口
- 标定：`python tools/make_probe_prompts.py --out data/generated/probes_qwen36`
  → `strata-q36 --probe-file ... --dump-residuals-dir data/generated/calib_dump_qwen36`
  → `python tools/calibrate_from_residuals.py`
- 服务：`python -m cx_serve --model-config configs/models/qwen36_wsl.yaml --port 8088 --steer-dir data/generated/calib_qwen36 --presets data/generated/calib_qwen36/presets.json --coeffs configs/demo_coeffs.json`
- A10：`python tools/check_norm_bound.py`
- 测试：`$env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q`

## 7. 证据索引
`data/reports/{gate_identity_bitwise,a10_norm_check,steer_logits_diff_real,vllm_gate,serve_calib_recheck}.json`、
`data/reports/{probe_qwen36,vllm_serve,cx_serve_q36_calib}.log`、`data/generated/calib_qwen36/{report,manifest}.json`、
`.trae/documents/20261205_模块0_真实标定链实现.md`（含第五章三段式交接）。
本轮自定义方向标定服务：`data/reports/custom_direction_serene_20261205193635.{md,json}`、
`data/generated/directions/serene_20261205193635/{job,manifest,compat}.json`、`data/reports/{calibration_experiments.md,cx_calib_run.log,cx_serve_admin_e2e.log,gain_audit.jsonl,gain_a10_check.json,gain_gate_e2e.json}`、
`docs/技术文档_自定义方向标定服务.md`、`docs/部署文档_自定义方向标定服务.md`、
`.trae/documents/20261205_模块0_自定义方向标定服务.md`（含 B1 根因与 E2E 证据）。
全量实验汇总报告：`data/reports/实验总报告_方向标定与注入_20261205.md`（E1–E10：标定链 / 幅度 / A10 / gain 门控 / 自定义方向 / vLLM / 可复现性 / 质量闸门）。
限制解除轮：`data/reports/dump_determinism_fixed_slots.json`、`a10_serene_deterministic.json`、
`logits_matrix_serene_fixed.json`、`gain_gate_e2e.json`（方向 `.dump`）、`gain_audit.jsonl`（含拒绝行）、
`gate_identity_bitwise_rerun_20261206.json`（当前二进制 A7 复查 PASS）、
`.trae/specs/eliminate-known-limitations/`、`.trae/documents/20261205_模块0_解除已知限制.md`。
快速部署包：`dist/CX-S-quickstart.zip`（约 232 MB，不含模型权重；`deploy.ps1` / `start-all.bat` / `package.ps1`，
说明 `DEPLOY_QUICKSTART.md`，SHA256 见同名 `.sha256.txt`）。
注入效果端到端实测：`data/reports/注入效果端到端实测_20261206.md`、
`data/reports/injection_e2e_{nominal,amp}_20261206_*.json`、`injection_e2e_20261206_214258.json`（首轮反例）、
`injection_e2e_{nominal,amp}.log`、`d2_repro_20261206.json`（D2 隔离复现 + 契约探针原文）、
`tools/e2e_injection_experiment.py`、`.trae/documents/20261206_模块0_注入效果实测.md`。
D1/D2 修复：`data/reports/d1d2_e2e_20261211.json`、`pytest_d1d2_targeted_20261211.log`、
`pytest_full_20261211_d1d2.log`、`pytest_q36_handshake_20261211.log`、
`.trae/documents/20261211_模块0_D1D2静默降级修复.md`。
