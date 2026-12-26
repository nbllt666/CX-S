# 171 情绪方向注入体系 - 验收检查清单

> 勾选必须附证据；`blocked` 不等于通过。本版由回归/台账分支于 2026-12-13 14:20 按实际证据回填（勾选 = 有实体产物；未勾选 = 缺口或未测，缺口逐条写明）。
> **2026-12-20 更新指针**：B 显存（NFR-1）与 G s0601 已在授权收尾中闭合并勾选（**57/58**，唯一缺口 F AC-6）；历史勾选说明保留，最新处置见 `.trae/documents/20261220_模块0_上一轮授权收尾.md` 与 `acceptance_emotion171_20261219.md` §九。

## A. 需求、论文与方案

- [x] 已核实论文方法：171 词、故事生成、第 50 token 起平均、减总均值、PCA valence/arousal、局部性、说话者区分。证据：spec.md「论文方法」。
- [x] 已确认清单为 105 情绪词 + 奶茶 = 106 方向（14 情绪类 + `special`）；"171"为论文词表规模。证据：spec.md Why/Open Questions；`data/generated/emotion171/catalog.json`（106 项、105 情绪词 + `bubble_tea`、`category=special`）。
- [x] 四个裁决已记录：扩槽 256 / Qwen3.6 单卡先行 / 第 20 层单层 / 本地 35B 生成。证据：spec.md 四裁决段 + `tasks.md` T0/T1。
- [x] 已确认第 20 层在 Qwen3.6 可注层集合内（T7 真机 layer 20 九次 `STEER_OK`）；其余层标 `uncalibrated`（`steer_vectors.json` 非零层仅 20、`engine_loadable=false`）。
- [x] 论文「表示是局部 operative emotion」已转化为外部动力学模型的依据（不是持久状态）。证据：spec.md；`CX-O-SERVER/server/autonomy/core/affect/dynamics.py`。

## B. 目录与槽位

- [x] 目录 106 项、14 情绪类 + `special`、slot 0–105 唯一连续、106/106 有 valence/arousal、奶茶 `category=special`。对应 AC-1。证据：`catalog.json` 程序化核对（categories=15 值 = 14 情绪类 + special；slots==range(0,106)）。
- [x] `dir_registry_sha256` 可复算。对应 AC-1。证据：106 词全量注册 `registration.json` 的 `d7ea727801d30ca0dd33ccbf4a73bfae70098ba74b3ee435127027ccc7ba274a`（`t5_registry_106.md`，真实 `load_pairs()` 复算、重复注册逐字相同）；旧 12 词 pilot `c8ae6338…` 见 `t5_registry_12.md`。
- [x] `kMaxDirs` 扩到 256；旧 `max_dirs=16` 产物保持可用。对应 AC-2。证据：`cx_steer/ids.py::MAX_DIRS=256`、`steer_protocol.h::kMaxDirs=256`；`t1_slot256_e2e_legacy16.log` 旧 16 路径 4 passed；`test_steer_slots_256.py::test_q36_falls_back_to_legacy_16_artifact`。**注**：逐字节 sha 对拍未单独落证（只证明了加载与行为不变）。
- [x] `dir_slot=105` 可用、`256` 被拒。对应 AC-2。证据：`t1_slot256_e2e_105.log` 2 passed（352 s）；`test_slot_256_and_beyond_is_rejected`。
- [x] 显存增量 ≤8 MB。**2026-12-19 实测 fail（Blocked B5）**：256 槽表相对无 steer **+84 MiB**（方向表 80 MiB + 审计 4 MiB）> 8 MB（2 MB 仅单层口径）；证据 `vram_delta_emotion171.md/.json` + 探针 `_vram_probe.py`；**2026-12-20 授权修复后复测 pass（subagent `46b76efe-b1e0-423b-9981-fafadc408e4e`）**：`SteerTables` 方向表按活跃层稀疏分配（loadable 表仅 layer 19 活跃 → 2 MiB；axis 0.3125 MiB、audit 4 MiB 不变），`_vram_probe.py` A 14451 / B 14461 / C 14457 MiB，**A→C +6 MiB ≤ 8 MiB**（`vram_delta_20261220.json`，已追加 `vram_delta_emotion171.md/.json`）；固定 prompt 改前/改后 token 一致（`nfr1_regression_20261220.json`）；补丁 `engine_patch/vendor_nfr1_20261220.patch`。

## C. 故事与残差

- [x] Pilot：12 个代表词各 ≥1200 篇（论文口径 100×12），记录泄漏率、单篇耗时与成本。对应 AC-3。证据：全量 127,200 篇已覆盖每词 1,200 篇（含 12 代表词）；`leak_check_full.json`（泄漏 255=0.20%、format_issues=0、length_outliers=9）。
- [x] 全量：106 词 × 1200 = 127,200 篇分批完成，断点可恢复、去重、进度与失败重试记录。对应 AC-3。证据（2026-12-19 16:25:51）：106 文件各 1,200 篇、0 坏行、0 失败、9 长度异常；`gen_vllm_state.json` status=done；`leak_check_full.json`。
- [x] 每篇 100–200 字，故事内不出现该词及同义词。对应 AC-3。证据：`leak_check_full.json`（127,200 篇：泄漏 255=0.20%、format_issues=0、length_outliers=9；泄漏项标 `leak=true` 并排除）。
- [x] 泄漏故事标 `leak=true` 并排除；泄漏报告落盘。对应 AC-3。证据：`leak_check_480.json`（480 篇、泄漏 2、`leak_rate=0.0042`、逐篇 `leak`/`matched_terms`）、`data/generated/emotion171/leak_check_12x10.json`。
- [x] 故事元数据齐全（word/story_id/topic/model_revision/prompt_version/seed），可复现。对应 AC-3。证据：`leak_check_480.json` 逐篇 `missing_fields=[]`、`format_issues=0`。
- [x] 106 方向 `[2048]` float32、`‖v‖₂=1`、无 NaN/Inf、`layer=20`、`token_start=50`。对应 AC-4。证据（2026-12-19 W4A16 全量 run1）：`data/generated/emotion171/directions.npz` = 106×2048 float32、row_norms 1.000000–1.000000、nan=0/inf=0、`layer=20`、`token_start=50`、127,199 篇（每词 1,199–1,200；仅 `guilty` 1,199，缺 `guilty_t080_s01` 47 tokens<token_start=50）；`directions_stats.json`（delta_norm min/med/max = 0.0227/0.0706/0.1888，`residual_norm_typical=3.2917`）。
- [x] 方向 = 词均值 − 106 词总均值；重复提取 cosine ≥0.999（已登记偏差，人类裁决 A）。对应 AC-4。证据（12 词 BF16）：`t3_extraction_12.md`（逐词 cosine 最小 0.99946）。**全量 106 词（W4A16 run1 vs run2，`directions_repeat_verify.json`）**：direction cos mean 0.999834 / min **0.998989**（`yearning`，delta_norm 0.0227 为 106 词最小），105/106 词 ≥0.999，`pass_ge_0.999=false`；story cos min 0.999036 / mean 0.999871。**已登记偏差（人类裁决 A，2026-12-19）**：TR-3.2 阈值 0.999 未全达（1/106 词 `yearning` 0.998989，差 1.1e-5；105/106 词 ≥0.999、mean 0.999834）——人类裁决接受边缘偏差、如实记为未达阈值，T3 据此闭合。

## D. 验证与几何

- [x] 12 选 1 报告含逐类准确率、混淆矩阵、样本量、基线 0.083、复现命令。对应 AC-5。证据：`emotion171_validation_12.md` §3.1/§3.2/§3.3/§7 + `emotion171_validation_12.json`。
- [x] 准确率 <0.60 时如实报告并分析；未调参冒充。对应 AC-5。证据：0.4583（Round 1，主结论 Round 0 = 0.1417）如实列出；`t4_improvement_plan.md` / `t4c_improvement_analysis.json` 给出根因。
- [x] PCA 前两主成分与 valence/arousal 相关性已报告；弱相关有解释。对应 AC-5。证据：`emotion171_pca_geometry.json/.png`（PC1 18.90%、PC2 17.37%；PC2×valence −0.719 / ×arousal +0.730）。
- [x] 补充分析（不改变 AC-5 结论）：T4d 配对差分与 T4e 跨精度方向余弦。证据：`t4d_paired_difference.{json,md}`（token 480 paired 0.55 / 故事 120 paired −0.40% 仍负 / 学习曲线 m=99 0.543–0.573<0.60）；`t4e_cross_precision.{json,md}`（HF hidden_states[20] ↔ engine layer 19，方向余弦 0.9986，Q4 12 选 1 0.4583）。
- [x] 首版 3 词选择已落盘并带证据：`pilot3_selection.json`（jealous/afraid/nostalgic，slots 71/85/45，token 级逐类召回 top）；T5 注册产物同步 engine layer 19 + 行为层 gate；`tests/test_emotion171_registry.py` 15 passed。**2026-12-19 全量 106 词注册完成**（`t5_registry_106.md`：106 对/212 slots、`preset emotion106_l19`、`directions_106_calibration.json` 全 `draft`/`injectable=false`、`tests/test_emotion171_registry.py` 14 passed、`check_public_contracts` PASS、`catalog.json` 未 promote）。
- [x] 全量 106 词几何与分类诊断（补充证据，不改变 T4 12 词主结论）：`emotion171_validation_106.md` + `emotion171_pca_106.json`（两两 cos mean −0.0044 / min −0.8105 / max 0.9793；SVD 90% 能量 16 维；PCA PC1–PC5 27.73/19.02/15.58/4.76/3.97%；PC1×valence −0.7255；106 选 1 留出 topic 80..99：raw_cos 0.01423 / centered_cos 0.04190 / euclid_mu 0.04014 vs baseline 0.009434）。

## E. 动力学模型

- [x] `step(state,event,dt,config)` 为纯函数；固定输入两次输出逐字段一致。对应 AC-7。证据：`CX-O-SERVER/server/autonomy/core/affect/dynamics.py`；`tests/test_affect_dynamics.py` 32 例。
- [x] needs 目录、setpoint、上下限、增长率、衰减率、曲线类型全部可配。对应 AC-8。证据：`dynamics.py::NeedSpec/DynamicsConfig`、`dynamics_config.py`、`config_loader.py`。
- [x] 耦合矩阵 W 与事件冲量矩阵 I 可配且改配置后行为变化。对应 AC-8。证据：`_coupling_term` / `_impulse_deltas` + `test_affect_dynamics.py`、`test_affect_dynamics_config.py` 29 例。
- [x] 非线性：增长 logistic/饱和、耦合 `tanh(W·Δn)`、冲量饱和、情绪 softmax/幂律可配置。对应 AC-14。证据：`dynamics.py`（`growth_curve` linear/exp/logistic、`coupling_mode`/`impulse_mode` linear/tanh）、`config_loader.py`（softmax/幂律项）。
- [x] `linear` 与 `nonlinear` 两套预设可一键切换；切回 linear 与旧行为一致。对应 AC-14。证据：`PRESET_LINEAR`/`PRESET_NONLINEAR` + `resolve_preset()`。
- [x] 非线性下无 NaN/爆炸；固定输入确定性可复现。对应 AC-14。证据：`test_affect_dynamics.py`（确定性 + 非线性稳定性用例）。
- [x] 长序列不越界、不锁死、不震荡放大。对应 AC-7。证据：`test_affect_dynamics.py` 边界/锁死/震荡用例组。
- [x] 配置热加载生效、`config_version` 记录；非法配置被拒并保留旧配置。对应 AC-8。证据：`config_loader.py`；`test_affect_config_loader.py` 53 例。
- [x] 插件钩子（冲量/衰减/映射）生效；异常回退默认且不阻断主循环。对应 AC-8。证据：`server/autonomy/core/affect/plugins.py` + 配置加载用例。
- [x] episode 参数（触发/峰值/半衰期/合并）可配。对应 AC-8。证据：`config_loader.py::EpisodeRules`（`trigger_sustain_s`/`peak_*`/`half_life_s`/`merge_mode`）。

## F. 情绪派生与注入

- [x] 由动力学 + appraisal 计算 valence/arousal/intensity，并选 top-k 情绪词。对应 AC-9。证据：`cx_serve/affect_decision.py::decide()`（`top_k` 校验、`Direction` 坐标、类别先验）。
- [x] 高正/高负/中性三组产生不同方向或明确 unavailable；命中词/规则 id/置信度可查。对应 AC-9。证据：`tests/test_affect_decision.py` 18 例 + `tests/test_cx_serve_affect_routes.py` 21 例。
- [x] AI 自身与用户情绪分开；用户强负面 + AI 平稳时不复制用户情绪。对应 AC-9。证据：`affect_decision.py::_speaker_split` + 对应用例。
- [x] 旧 valence/calm/focus 可共存并可按优先级切换。对应 AC-9。证据：`tests/test_cx_steer_affect.py` 33 例（`valence_pair`/`calm_pair`/`focus_pair` 矩阵）。
- [ ] 至少 3 个情绪方向真机 `applied=true`、`units>0`、A10 通过；c 三档扫描记录。对应 AC-6。**2026-12-19 部分闭合**：首版 3 词（jealous/afraid/nostalgic）× c∈{0.1,0.2,0.3} 9 次注入全 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`（engine layer 19），A10 `t7_a10_layer19.json` **9/9 PASS**（全局 max_ratio_final=0.02930 ≤ 0.07），归零两轮无审计；但方向仍 `draft`（`behavior_acceptance_pending`）、行为层验收未开始 ⇒ 本项仍不勾选。**2026-12-19 T9：Blocked B2**——`test_only` 表不能作为 AC-6 证据；需 T5 calibrated + 106 词 loadable 表（去 `test_only`）后真机 106 方向注入 + A10。**2026-12-20 行为层 pilot3 已执行（按人类授权 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D）：pass=false、accepted_words=[]（最大 |Δ|=0.345、噪声 0.0）→ 方向仍全 draft，本项保持不勾选（Blocked B2；106 词阶段 B 与人工抽检待人类）。**
- [x] `status=draft`/未标定层被预检拒绝，记录 `direction_uncalibrated`。对应 AC-10。证据：`t5_registry_12.md`（12/12 `draft`、`injectable=0`）+ `test_uncalibrated_candidates_are_rejected`。
- [x] 归零后下一轮不注入。对应 AC-6。证据：`t7_injection_12.md`（`STEER enabled=false` → `units=0`，随后 2 轮无 `INFO steer_audit`）。

## F2. 注入强度旋钮

- [x] `emotion_intensity ∈ [0,1]` 五档（0/0.25/0.5/0.75/1）c 单调且符合 `c_max × knob^γ`。对应 AC-13。证据：`affect_decision.py::coefficient/resolve_knob`；`tests/test_affect_knob.py` 22 例。
- [x] 0 档不注入；归零立即置 0 且下一轮不注入。对应 AC-13。证据：`test_affect_knob.py`。
- [x] shadow 下旋钮只影响影子报告，不产生实际注入。对应 AC-13。证据：`test_affect_knob.py`。
- [x] 超上限/变化过快被拒并审计；旋钮/c/config_version 可查。对应 AC-13。证据：`KnobRejection` + `knob_audit_fields()` + `test_affect_knob.py`。

## H. 判定归属、Dream 与排除

- [x] 情绪判定在 CX-S 执行；CX-O 不加载判定模型、不跑分类。对应 AC-15。证据：判定实现仅在 `cx_serve/affect_decision.py`；CX-O 侧经端点调用（`tests/test_affect_decision.py`、`test_cx_serve_affect_routes.py`）。
- [x] 判定往返带 trace_id/config_version。对应 AC-15。**注**：trace_id/config_version 落在 intent/审计字段（`affect_decision.py`、CX-O `knob.py`/`deletion.py`）；Dream 侧经同一判定端点，`test_dream_chapter_wiring.py` 覆盖接线。主/Dream 推理落在 CX-S 引擎属架构既有结论，本次未重复验证。
- [x] Dream 按章节记录方向/强度；章内稳定、切章按拐点规则；失败回退不阻断。对应 AC-16。证据：`server/autonomy/core/affect/dream_chapters.py`；`tests/test_affect_dream_chapters.py` 20 例。
- [x] 拐点开关生效：关闭时整篇一个方向。对应 AC-16。证据：`test_affect_dream_chapters.py` + `test_dream_chapter_wiring.py` 10 例。
- [x] 摘要/记忆管理/记忆检索/打断分类/弹幕审核/插件上下文零注入；全开模式下也无 steer。对应 AC-17。证据：`server/core/llm/client.py` 排除清单；`tests/test_affect_exclusions.py` 6 例。
- [x] 排除项审计标 `injection_excluded`。对应 AC-17。证据：`client.py` 6 处 + `tests/test_affect_excluded_entries.py` 2 例。

## G. 双线与交付

- [x] Qwen4 文档覆盖挂点、会话级向量、cache_salt、gate=0、slot reset、共用/不共用清单。对应 AC-11。证据：`qwen4_injection_protocol.md`（§1–§6）。
- [x] 文档标明本轮不实现 Qwen4，无虚假「已实现」。对应 AC-11。证据：该文档 §0 与 §7.1 硬声明。
- [x] CX-S 与 CX-O 全量回归 0 failed；`check_public_contracts` PASS。证据（2026-12-19 首轮 21:16–21:49 + 最终代码树复跑 22:27–22:55）：CX-S **最终代码树 923 passed / 4 skipped / 0 failed / 0 error**（1477.15 s，EXIT=0；首轮 907 + 新增 AC-18 16 例）；CX-O **6403 passed / 0 failed / 4 warnings**（最终复跑 288.87 s）；`check_public_contracts` PASS（24 文件基线）；`contracts/run_all_contracts.py` 8/8 PASS；历史 flaky（2026-12-13）记录保留见 `regression_emotion171_t9.md` + 4 份日志。
- [x] 冻结契约按 s0601 更新并重新收敛（snapshot PASS、verify 差异 0）。**2026-12-19 就绪清单已产出（Blocked B3）**：`s0601_emotion171_readiness.md/.json`（待变更 3 项：新增 `emotion_direction_catalog.schema.json`、`motivation_dynamics.schema.json`、版本记录；待裁决 C5/C7/C8/C9）；**修改 `public/` 与 BASELINE 须人类显式授权**（未授权前不动）；当前 `check_public_contracts` PASS。**2026-12-20 人类授权后执行（subagent `bf91c532-dd57-4275-92ab-3ce0116bab7f`）**：新增 `public/schema/{emotion_direction_catalog.schema.json,motivation_dynamics.schema.json,CHANGELOG.md}`（MINOR 1.1.0）；`--update-baseline` 24→27 文件；`check_public_contracts.py` PASS（27 文件）；既有 24 文件 sha 未变；`tests/test_emotion171_schemas.py` 改指 `public/schema/`，`pytest tests/test_emotion171_schemas.py tests/test_emotion171_registry.py` **34 passed**；日志 `data/reports/motivation_v2/s0601_apply_20261220.log`。
- [x] 每项 rule 型 AC 有独立证据；AC-12 rubric ≥4 并附理由。证据：`acceptance_emotion171_20261219.md/.json`（AC-1～AC-18 逐项：pass 13 / partial 4（AC-2/3/4/18）/ blocked 1（AC-6）/ fail 0；AC-12 rubric **4/5** 附逐锚点理由；阻塞 B1–B10；NFR-1 fail）。**2026-12-20 增量**：§九/`closure_update_20261220` 已登记 B3 s0601 闭合、B5 NFR-1 修复后 pass（+6 MiB ≤8 MiB）、pilot3 pass=false（`accepted_words=[]`，方向仍 draft）、T5/T7/T9 仍 blocked、checklist 57/58；NFR-1 原 fail 读数保留为历史。
- [x] 未达标项标 blocked 并写 Blocked By/Unblock Condition。证据：`tasks.md` T5/T7/T9 已标 `blocked` 并附 Blocked By/Unblock Condition（T4 已 completed；0.60 未达按人类裁决仅作诊断）；`acceptance_emotion171_20261219.md` §五 阻塞清单 B1–B10；NFR-1 fail、AC-6 blocked。
- [x] tasks/checklist/note/documents 已更新；独立 Review 已发起。证据：tasks/checklist/current-note/.trae/documents 已回填；GN-004 审查：T4/T5 批次 `bbb993bd-6947-48d5-bfa8-de5d94c673b5`（警示放行、W1–W4 已修）+ T9 终审 `28172c63-3911-4513-b97b-26ed0fbd29b0`（警示放行、W1–W5 已修）。
- [x] 交付说明区分「已验证」「仅报告」「未测」，未把 12 选 1 未达标写成效果验证。证据：`acceptance_emotion171_20261219.md` §六 三段式交付说明（已验证/仅报告/未测-阻塞）+ §七 整体结论（整体交付未闭合，不建议宣告交付完成）。

## 三段交接

### 工程过程

按顺序完成：论文/约束核实与四裁决（spec）→ T0 目录与 schema 草案 → T1 槽位 16→256（含引擎重建、slot 105 / 旧 16 端到端）→ T2 故事烟雾 24 篇 → T2b 480 篇（12 批 0 失败）+ 泄漏复检 → T3 12 词残差提取与复算（cosine 0.99946）→ T4 12 选 1 与 PCA（最佳 0.4583）+ 根因分析 → T5 12 方向注册（全 `draft`）→ T7 真机注入链路（9 次 `STEER_OK`、归零验证）→ T8 Qwen4 协议文档 → 本分支回归与台账回填（两仓全量 + 两项契约校验）。

### 交接状态

- 已闭合：A 5/5、B 5/5、C 7/7（pilot/全量/字数与泄漏/106 词方向）、D 6/6、E 10/10、F 6/7（缺 AC-6 真机可注入，Blocked B2）、F2 4/4、G 8/8、H 6/6。
- 未闭合：F AC-6 真机可注入（方向全 `draft`；2026-12-20 行为层 pilot3 `pass=false`、`accepted_words=[]`；随后 E1/E2/E3、方案4 三词两候选、全量 106 词阶段 B 初筛 0/106、top10 c=0.5 边界复测 0/10 全部未达阈值（硬约束全过、106 仍 draft、未改阈值/未 promote，见 `etests/ASK-20261220-02_final_report.md`），Blocked B2；产品退路与人工抽检复核待人类）。
- 当前不可判定：AC-3 同 seed/同 prompt 故事集合复现；AC-2 `demo`/`demo_qwen36` 旧产物无基线（见 `t9_acc2_acc3_recheck.md`）。
- 勾选统计：**57 / 58** 已勾选，1 项留缺口（F AC-6）。
- 2026-12-20 增量：B 显存增量（NFR-1）由 fail 闭合为 **pass**（活跃层稀疏分配后 +6 MiB ≤ 8 MiB，`vram_delta_20261220.json`）；G s0601 由 Blocked 闭合为 **已执行**（public 新增 3 文件、BASELINE 27 文件 PASS、34 passed，`s0601_apply_20261220.log`）；行为层 pilot3 已执行但 `pass=false`（`behavior_acceptance_pilot3.json/.md`，抽检表 36 条已 LLM 代填显式标记非人工、`human_spot_check.status` 仍 pending 待人类复核）；**ASK-02 后续：E1/E2/E3 + 方案4 + 全量106词+边界复测全部未达阈值，最终汇总 `etests/ASK-20261220-02_final_report.md`**；其余处置 B4/B6/B7/B9 按人类授权登记（见 `.trae/documents/20261220_模块0_上一轮授权收尾.md`）。

### 最终结果

已验证（有实体产物）：目录/schema/slot 256、12 词方向与复算、12 选 1 与 PCA 报告、动力学与配置/插件/旋钮、判定服务与说话者区分、Dream 章节注入、禁止注入清单、Qwen4 协议文档、`check_public_contracts` PASS、`run_all_contracts` 8/8 PASS、CX-O 6390 passed / 0 failed。

仅报告（非效果结论）：9 次真机注入是链路证据，不是情绪效果证据；12 选 1 最佳 0.4583 < 0.60 未达标。

未测：显存增量、39 层标定、行为层 A/B（意图脑输出移动）、Qwen4 W4A16 跨模型。**2026-12-19 已补**：T2 全量 127,200 篇完成；T3 全量 106 词方向产出（TR-3.2 1/106 词 0.998989 已登记偏差，裁决 A）；T4 106 词全量几何/分类诊断（`emotion171_validation_106.md` + `emotion171_pca_106.json`）；T5 106 词注册（`t5_registry_106.md`，全 `draft`）。**2026-12-20 已补/更新**：s0601 契约落盘（`public/schema` 3 新文件 + BASELINE 27 文件 PASS + 34 passed）；NFR-1 显存修复复测 pass（+6 MiB）；pilot3 行为层验收已执行但 `pass=false`（`accepted_words=[]`，不自动 promote，方向保持 `draft`）；39 层标定维持首版单层（范围外）、`guilty_t080_s01` 按 `token_start=50` 排除、AC-2/AC-3 对拍按现状登记、跨 Qwen4 缺权重保持 blocked（见 `.trae/documents/20261220_模块0_上一轮授权收尾.md`）。

- 2026-12-20 22:40 裁决补充（归因修正，不改任务状态）：收回「机制天花板」、改归因为构向口径×测量口径错配；P1 中止（4/21 条件）；唯一批准 3 词 2×2 诊断（对比源×CoT 提取段、同模型同精度方向余弦前置）已写定预注册并完成语料生成 192/192 + token 选择 192/192，残差提取/方向余弦前置/行为验收当前不可判定、待续；106 保持 draft、T5/T7/T9 仍 blocked、未改阈值未 promote；F AC-6 与 57/58 计数不变。见 `.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md`。
- 2026-12-26 增量：2×2 诊断完成（gate 0.99893/0.99774 通过；行为 pass=false 0/12、best happy_rp_off decision −0.6333/7-of-30、硬约束全过）；未改阈值未 promote、106 draft、F AC-6 仍 blocked；ABCD v1 联合覆盖（30 条件）已启动（运行中，当前不可判定）。
- 2026-12-26 最终：ABCD 联合覆盖 v1/v2/v3 全部完成（v1 0/30 best −0.7778；v2 0/20 best random control −0.6552，parse 5.0% 未过 hard；v3 0/9 best −0.5385）；随机/反向对照表明通用扰动主导，词特异效应未显现；0 Q2-A 命中，最高 |Δ| 0.7778、同向最高 11/30；106 保持 draft、T5/T7/T9 blocked、未改阈值未 promote。详见 `etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md` 与 `.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`。
- 2026-12-26 11:06 追加：v4 随机零假设复现完成（0/10、9/10 负向、max 0.4333；hard 全过）；总 81 条件 0 命中；106 draft、F AC-6 仍 blocked。
- 2026-12-26 11:40 追加：人类裁决 `RULING-20261226-BASELINE-CONTROLS`——随机/反向零假设对照纳入后续强制基线（≥3 随机种子 + 反向 −v 同批运行；报告随机零分布；词特异效应须超出随机零分布；随机/反向对照不计成功、不得 promote；Q2-A 阈值/rubric 不变；缺失对照报告视为不完整；预注册须预先写明随机种子）；响应级原因核查见总报告 §六/§七（64-token 截断 100%、baseline 8.50/8.83/7.20、SEM≈0.29、对照 mean abs 0.269 vs 情绪 0.347；C1–C5 可能原因）；106 draft、T5/T7/T9 blocked、F AC-6 仍 blocked、未改阈值未 promote。
