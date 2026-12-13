# 171 情绪方向注入体系 - 验收检查清单

> 勾选必须附证据；`blocked` 不等于通过。本版由回归/台账分支于 2026-12-13 14:20 按实际证据回填（勾选 = 有实体产物；未勾选 = 缺口或未测，缺口逐条写明）。

## A. 需求、论文与方案

- [x] 已核实论文方法：171 词、故事生成、第 50 token 起平均、减总均值、PCA valence/arousal、局部性、说话者区分。证据：spec.md「论文方法」。
- [x] 已确认清单为 105 情绪词 + 奶茶 = 106 方向（14 情绪类 + `special`）；"171"为论文词表规模。证据：spec.md Why/Open Questions；`data/generated/emotion171/catalog.json`（106 项、105 情绪词 + `bubble_tea`、`category=special`）。
- [x] 四个裁决已记录：扩槽 256 / Qwen3.6 单卡先行 / 第 20 层单层 / 本地 35B 生成。证据：spec.md 四裁决段 + `tasks.md` T0/T1。
- [x] 已确认第 20 层在 Qwen3.6 可注层集合内（T7 真机 layer 20 九次 `STEER_OK`）；其余层标 `uncalibrated`（`steer_vectors.json` 非零层仅 20、`engine_loadable=false`）。
- [x] 论文「表示是局部 operative emotion」已转化为外部动力学模型的依据（不是持久状态）。证据：spec.md；`CX-O-SERVER/server/autonomy/core/affect/dynamics.py`。

## B. 目录与槽位

- [x] 目录 106 项、14 情绪类 + `special`、slot 0–105 唯一连续、106/106 有 valence/arousal、奶茶 `category=special`。对应 AC-1。证据：`catalog.json` 程序化核对（categories=15 值 = 14 情绪类 + special；slots==range(0,106)）。
- [x] `dir_registry_sha256` 可复算。对应 AC-1。证据：`registration.json` 的 `c8ae6338…`；`t5_registry_12.md` 用真实 `load_pairs()` 复算，重复注册逐字相同。
- [x] `kMaxDirs` 扩到 256；旧 `max_dirs=16` 产物保持可用。对应 AC-2。证据：`cx_steer/ids.py::MAX_DIRS=256`、`steer_protocol.h::kMaxDirs=256`；`t1_slot256_e2e_legacy16.log` 旧 16 路径 4 passed；`test_steer_slots_256.py::test_q36_falls_back_to_legacy_16_artifact`。**注**：逐字节 sha 对拍未单独落证（只证明了加载与行为不变）。
- [x] `dir_slot=105` 可用、`256` 被拒。对应 AC-2。证据：`t1_slot256_e2e_105.log` 2 passed（352 s）；`test_slot_256_and_beyond_is_rejected`。
- [ ] 显存增量 ≤8 MB。**缺口**：本次未测，无独立读数（只有 `256 dirs x 40 layers x 2048 hidden` 的装载横幅，不足以推到显存增量）。

## C. 故事与残差

- [ ] Pilot：12 个代表词各 ≥1200 篇（论文口径 100×12），记录泄漏率、单篇耗时与成本。对应 AC-3。**缺口**：现为 12 词 × 10 篇 = 120 篇；`pilot_T2a_smoke_20261213.md` 明示「pilot 14,400 篇未开始」。
- [ ] 全量：106 词 × 1200 = 127,200 篇分批完成，断点可恢复、去重、进度与失败重试记录。对应 AC-3。**缺口**：现为 480 篇（12 词 × 20 主题 × 2，占全量 0.38%）；daemon 的断点/重试/进度机制已验证（12 批 0 失败），但规模未达。
- [ ] 每篇 100–200 字，故事内不出现该词及同义词。对应 AC-3。**缺口**：`pilot_T2a_smoke_20261213.md` 记录 >200 字 23 篇（4.8%）；`leak_check_480.json` 泄漏 2 篇（0.42%）。
- [x] 泄漏故事标 `leak=true` 并排除；泄漏报告落盘。对应 AC-3。证据：`leak_check_480.json`（480 篇、泄漏 2、`leak_rate=0.0042`、逐篇 `leak`/`matched_terms`）、`data/generated/emotion171/leak_check_12x10.json`。
- [x] 故事元数据齐全（word/story_id/topic/model_revision/prompt_version/seed），可复现。对应 AC-3。证据：`leak_check_480.json` 逐篇 `missing_fields=[]`、`format_issues=0`。
- [ ] 106 方向 `[2048]` float32、`‖v‖₂=1`、无 NaN/Inf、`layer=20`、`token_start=50`。对应 AC-4。**缺口**：仅 12/106 词（`directions_12.npz` = 12×2048，其余 94 词未提取）。
- [x] 方向 = 词均值 − 106 词总均值；重复提取 cosine ≥0.999。对应 AC-4。证据：`t3_extraction_12.md`（`v = normalize(μ_word − μ_global)`；独立重载 + 不同 batching 复算，逐词 cosine 最小 0.99946）。范围仅 12 词（总均值为 12 词均值）。

## D. 验证与几何

- [x] 12 选 1 报告含逐类准确率、混淆矩阵、样本量、基线 0.083、复现命令。对应 AC-5。证据：`emotion171_validation_12.md` §3.1/§3.2/§3.3/§7 + `emotion171_validation_12.json`。
- [x] 准确率 <0.60 时如实报告并分析；未调参冒充。对应 AC-5。证据：0.4583（Round 1，主结论 Round 0 = 0.1417）如实列出；`t4_improvement_plan.md` / `t4c_improvement_analysis.json` 给出根因。
- [x] PCA 前两主成分与 valence/arousal 相关性已报告；弱相关有解释。对应 AC-5。证据：`emotion171_pca_geometry.json/.png`（PC1 18.90%、PC2 17.37%；PC2×valence −0.719 / ×arousal +0.730）。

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
- [ ] 至少 3 个情绪方向真机 `applied=true`、`units>0`、A10 通过；c 三档扫描记录。对应 AC-6。**缺口**：3 方向 × c∈{0.1,0.2,0.3} 共 9 次注入已 `STEER_OK units=1`、`identity_ok=true`（链路成立），但 **A10 未跑**（`t7_injection_12.md` §124 明示），且方向仍 `draft` ⇒ 本项不勾选。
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
- [ ] CX-S 与 CX-O 全量回归 0 failed；`check_public_contracts` PASS。**缺口**：`check_public_contracts` PASS、`run_all_contracts` 8/8 PASS、CX-O 6390 passed / 0 failed；但 **CX-S 三次跑分别 1/3/? failed**（`test_q36_steer_integration::test_identity_gates_are_present` 单跑通过、全量失败；`test_engine_patch` 两例 WSL OOM / `ERROR_NETNAME_DELETED`；`test_cx_calib_jobs` KeyError）→ 未达「0 failed」。
- [ ] 冻结契约按 s0601 更新并重新收敛（snapshot PASS、verify 差异 0）。**缺口**：三份 schema 仍为 `drafts/` 草案，`public/` 未改；未走 s0601。
- [ ] 每项 rule 型 AC 有独立证据；AC-12 rubric ≥4 并附理由。**缺口**：AC-6/AC-10/AC-11/AC-12 尚未形成逐项独立证据链与 rubric 评分。
- [ ] 未达标项标 blocked 并写 Blocked By/Unblock Condition。**缺口**：tasks.md 现以 `in_progress` + 缺口行记录（T4=0.4583 未达标、T5/T7=draft、T2 规模未达），未使用 `blocked` 标签，口径待主线程确认。
- [ ] tasks/checklist/note/documents 已更新；独立 Review 已发起。**缺口**：tasks/checklist 已由本分支回填；`current-note.md` 与 `.trae/documents/` 未由本分支更新；独立 Review 未发起（本分支为 subagent，GN-004 需主线程拉起）。
- [ ] 交付说明区分「已验证」「仅报告」「未测」，未把 12 选 1 未达标写成效果验证。**缺口**：`regression_emotion171.md` 已按三类分列，但整体交付说明（T9）尚未产出。

## 三段交接

### 工程过程

按顺序完成：论文/约束核实与四裁决（spec）→ T0 目录与 schema 草案 → T1 槽位 16→256（含引擎重建、slot 105 / 旧 16 端到端）→ T2 故事烟雾 24 篇 → T2b 480 篇（12 批 0 失败）+ 泄漏复检 → T3 12 词残差提取与复算（cosine 0.99946）→ T4 12 选 1 与 PCA（最佳 0.4583）+ 根因分析 → T5 12 方向注册（全 `draft`）→ T7 真机注入链路（9 次 `STEER_OK`、归零验证）→ T8 Qwen4 协议文档 → 本分支回归与台账回填（两仓全量 + 两项契约校验）。

### 交接状态

- 已闭合：A 5/5、B 4/5（缺显存增量）、D 3/3、E 10/10、F2 4/4、H 6/6。
- 未闭合：C 3/7（pilot、全量、字数/词泄漏、106 词方向）、F 6/7（A10 未跑）、G 2/8（回归 0 failed、s0601 收敛、AC 独立证据、blocked 口径、交付说明、tasks/note/documents+Review）。
- 当前不可判定：「旧 16 产物逐字节不变」只有行为证据、无 sha 对拍。
- 勾选统计：**43 / 55** 已勾选，12 项留缺口。

### 最终结果

已验证（有实体产物）：目录/schema/slot 256、12 词方向与复算、12 选 1 与 PCA 报告、动力学与配置/插件/旋钮、判定服务与说话者区分、Dream 章节注入、禁止注入清单、Qwen4 协议文档、`check_public_contracts` PASS、`run_all_contracts` 8/8 PASS、CX-O 6390 passed / 0 failed。

仅报告（非效果结论）：9 次真机注入是链路证据，不是情绪效果证据；12 选 1 最佳 0.4583 < 0.60 未达标。

未测：显存增量、A10、39 层标定、pilot 14,400 篇、全量 127,200 篇、106 词方向。
