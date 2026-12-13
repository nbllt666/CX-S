# AC-3 缺失载体提案（specs/implement-motivation-affect-engine/proposals · **未生效**）

> **状态标记：提案，非冻结标的，需 s0601 + 人类批准。**
> 本文件所在目录 `proposals/` 是 `contracts/` 的**兄弟目录**（2026-12-13 由 `contracts/proposals/` 迁出），**不在** `snapshot.py` 的扫描范围内，也不在 `FREEZE_PACKAGE.md` §1 的 65 个冻结标的内。

> ## ⚠️ 本文件是提案，不是契约
>
> - **非冻结标的**：本文件与其配套的 `ac3_affect_carriers.schema.json` 是 `.trae/specs/implement-motivation-affect-engine/proposals/` 下的**提案草案**，落在冻结清单 §1 的 65 个文件之外，**不代表任何已生效契约**。任何模块不得 import / `$ref` / 依赖本文件产出运行时行为。
> - **不改变 AC-3 状态**：AC-3 当前因载体缺失为 **`未闭合`**。本提案**不改变**该状态，也**不得**被引用为 AC-3 闭合证据（见 §12）。
> - **生效前提**：必须由人类批准 `s0601 适配契约变更` 后，才能按 §7 的落点扩冻结契约；本轮**未**修改 `core/` 任何 schema、未改 `public/`、未改源码。
> - **配套产物**：`proposals/ac3_affect_carriers.schema.json`（Draft-07 草案 + 34 条正反例，实测见 §8）。
> - **迁移记录（2026-12-13）**：两文件已从 `contracts/proposals/` 迁到 `proposals/`（`contracts/` 的兄弟目录），以消除「提案文件进入冻结快照扫描范围」造成的 `snapshot.py --check` 假红。迁移不改任何提案内容语义，只改路径与状态标记。

---

## 0. 一页结论

| 项 | 结论 |
|---|---|
| 提案数 | **4 项**（P1 / P2 / P3 / P4）+ **1 项关联缺口**（G1，本提案不覆盖，需同批判裁） |
| 正反例 | **34 条**（13 正 / 21 反），`mismatch=0`；草案 `check_schema` PASS（见 §8） |
| s0601 变更级别 | **4 项全部 MINOR**（纯新增：可选字段 / 枚举扩值 / 新事件类型；无删除、无类型变更、无必填性反转）。**升级为 MAJOR 的唯一分支**：若人类选择把 P1 的 `control`/`target_relevance` 设为**必填**（§3.6） |
| 对冻结夹具的回归 | 冻结夹具 `payload.appraisal_created` 在提案定义下**仍合法**；`payload.calibration_manual` 不受影响（见 §9.1） |
| 对冻结包的副作用 | `snapshot.py --check` 由 `failures=0` 变为 `failures=4`（`files 99→101` + 总指纹 + `file_count`）——**这是新增文件的必然结果，不是契约字节漂移**，须人类授权一次 `--write` 刷新（见 §9.2） |
| AC-3 状态 | **仍为 `未闭合`**，本提案不改变（见 §12） |
| 需人类裁决 | **8 项**（A1–A8，见 §13；每项已构造成选择题，不是填空题） |

---

## 1. 为什么需要这份提案（缺口链，逐条可回溯）

| 来源 | 原文缺口 | 后果 |
|---|---|---|
| `spec.md` FR-4 | episode 至少含 `valence/arousal/control/certainty`、触发需要与证据 | `control` 无来源 → 只能写常量 |
| `spec.md` AC-3 | 「每次显著情绪变化可回溯 need/appraisal/evidence/version」 | appraisal 事件无法承载 `control`/`target_relevance`/`need_relevance`，回溯链断在第一跳 |
| `design/t5_reducer.md` §5.2 | `control = 0.5（占位默认值）` | 所有 episode 的控制感恒为 0.5，AC-3 的「控制感」判据不可判定 |
| `design/t5_reducer.md` §12-4 / §14(3) | 「来源引用 T6……**字段载体待补**」「字段落地前 AC-3 证据链仍不完整」 | 已裁决口径但无载体 |
| `design/t5_reducer.md` §6.2 | 视觉融合作用面为 `confidence` 与 `target_relevance` | `target_relevance` 在 payload 与 episode 两侧都无字段 |
| `design/t6_jev_questions.md` §12-D7 | 「`target_relevance` 无处落地……仍是凭空常量」 | 同上，T6 已产出 `goal_state` 却无处写 |
| `design/t6_jev_questions.md` §9.3 | 受限评价 → payload 投影**有损**：`arousal/control/certainty/need_relevance` 只进本地审计 | 这些量「不得假装已进入状态」，AC-3 可解释性被显式降级 |
| `design/t6_jev_questions.md` §9.2 + D2、`design/t13_ui_privacy.md` §8-U4 | 独立 LLM 评价**临时借用** `source=jev`；反馈三档**无** `event.type` | 来源标签必须显示「契约待补」，AC-9 #7/#10 不能计通过 |
| `design/t13_ui_privacy.md` §8-U2 | `calibrationManualPayload` 只有 `need_id`，**无** `valence/arousal` 载体 | 情绪区只能只读，FR-12「手动调整情绪」不可交付 |
| `tasks.md` L186 / L498 | 「`appraisalCreatedPayload` 仍缺 `control`/`target_relevance` 字段……AC-3 证据链不完整」列为关键未闭合 | 已登记在册，缺的正是载体 |

**链式结论**：不是设计没想清楚，而是**设计已定、载体缺失**——T5 与 T6 两侧口径都已裁决（T5 §12-4、T6 §12-D7），唯一缺的是能承载这些口径的字段与事件类型。本提案只补载体，不改任何已定的数值规则与判据。

---

## 2. 提案清单

| 编号 | 载体 | 变更内容 | s0601 级别 | 关闭的缺口 |
|---|---|---|---|---|
| **P1** | `appraisalCreatedPayload`（ext） | 新增**可选** `control`、`target_relevance`、`goal_state`、`need_relevance` | **MINOR** | t5 §12-4 载体、t6 §12-D7、FR-4 控制感 |
| **P2** | `appraisalCreatedPayload.source`（ext） | 枚举 4 值 → **5 值**（+`independent_llm`） | **MINOR** | t6 §12-D2、t13 §8-U4 ① |
| **P3** | `event.type` + 新 `feedbackPayload` | 新事件类型 `feedback`（合适/过强/不适） | **MINOR** | t13 §8-U4 ②、FR-12 反馈、AC-9 #10 |
| **P4** | `event.type` + 新 `calibrationAffectPayload` | 新事件类型 `calibration.affect`（手动情绪调整） | **MINOR**（结构）/ 附带**语义裁决**依赖 | t13 §8-U2、FR-12 手动情绪调整、AC-9 #7 |
| **G1**（不覆盖） | `episode.target_relevance`（主 schema） | 提案**不含**，见 §3.7 关联缺口 | 若同批做 → **MAJOR**（新增必填会反转必填性） | t5 §6.2 融合作用面缺落点 |

---

## 3. P1：`appraisalCreatedPayload` 增 `control` / `target_relevance` / `need_relevance`

### 3.1 动机

FR-4 要求 episode 具备控制感，AC-3 要求每次显著变化可回溯。当前 `appraisal.created` 只带 `probabilities` + `confidence`，reducer 只能按 `t5 §5.2` **派生** `valence/arousal/certainty`，`control` 无来源只能写死 `0.5`。补上这三个字段后：

- `control` 从「占位常量」变为「可回溯到 T6 判定」；
- `target_relevance` 让 `t5 §6.2` 视觉融合的作用面第一次有落点（融合只改 `confidence` 与 `target_relevance`，仍不写 STEER）；
- `need_relevance` 让「触发需要」从间接（`question_id → question_registry`）升级为**直接、可审计**，并消除 `t6 §9.3` 有损投影中的一项。

### 3.2 字段草案（全部**可选**）

| 字段 | 类型 | 必填 | 取值范围 | 来源 | 落地后必须同步的动作 |
|---|---|---|---|---|---|
| `control` | number | 否 | `[0,1]` | T6（`t5 §12-4` 已裁决「来源引用 T6」） | 删除 `t5 §5.2` 的 `control=0.5` 占位；缺省时才回落 0.5 并记 audit 标记（不得静默等价） |
| `target_relevance` | number \| null | 否 | `[-1,1]` | T6 `goal_state`（促进/受阻） | 进入 `episode.appraisal` 与融合作用面（§6.2） |
| `goal_state` | string enum | 否 | `promote / hinder / neutral / unknown` | T6 原始口径 | 与 `target_relevance` 符号一致性由 `allOf` 强制（下表） |
| `need_relevance` | object map | 否 | 键 ∈ 8 项 needs；值 `[0,1]`；`1..8` 键 | T6 `question_meta.need_ids` + 相关性判定 | 与 `question_id → need_ids` 并存时以本字段为准，冲突记 audit（不静默） |

**结构化选择的两个理由**（都是 draft-07 能力边界逼出来的，不是审美）：

1. `need_relevance` 用 **object-map** 而非 `array<{need_id,relevance}>`：draft-07 的 `uniqueItems` 只能整体去重，**无法按 `need_id` 去重**；object 的键天然唯一，`propertyNames` 又能锁死键的枚举，一次表达「键合法 + 不重复 + 不空」三条约束。`minProperties=1` 专门拒绝 `{}`，防止用空对象冒充「全部无关」（等价于把缺失写成中性）。
2. `goal_state` 与 `target_relevance` **成对存在**且用 `if/then` 锁符号：`promote ⇒ ≥0`、`hinder ⇒ ≤0`、`neutral ⇒ =0`、`unknown ⇒ 只能 null`。这样「促进却给了负值」在结构层即非法，不依赖实现者自觉。`unknown ⇒ null` 这一条是为了不让「不知道」被写成 `0`（那等于中性，AC-18 已明令缺失≠中性）。

### 3.3 刻意**不**加的两个字段

| 字段 | 不加的理由 |
|---|---|
| `arousal` | `t5 §5.2` 已定义 `arousal = clamp(1 − p_neutral, 0, 1)`（无 `neutral` 键时取 `max(p)`）。再加 `arousal` 字段会形成**双真相**：reducer 究竟听 `probabilities` 还是听 `arousal`？这正是 `t6 §9.3` 有损投影要防的伪精度。 |
| `certainty` | 已有载体：`t5 §5.2` `certainty = payload.confidence`。另立字段纯属重复。 |

> 反例已落盘：`P1-neg-extra-arousal`（带 `arousal` 的自造 payload 必须被拒，`additionalProperties=false`）。

### 3.4 向后兼容性

| 维度 | 结论 |
|---|---|
| 是否必填 | **全部可选** → 旧生产者不写新字段仍合法（`P1-pos-legacy-jev-minimal` 用的就是冻结夹具原样 payload，实测 valid） |
| 是否收紧既有约束 | **否**。`degraded=true ⇒ reason + probabilities_source` 原样保留（反例 `P1-neg-degraded-missing-reason` 仍被拒） |
| 旧消费者 | 闭集读取者（显式列字段的实现）**不受影响**；`plugin` 式“多余键报错”的实现若自行校验会拒新载荷——这是 `additionalProperties=false` 的既有语义，不是本次引入 |
| 语义 | 不改任何已冻结数值规则；`valence/arousal/certainty` 派生公式逐字不变 |

### 3.5 对已有测试与冻结包的影响

| 对象 | 影响 |
|---|---|
| `fixtures/test_contract_drafts.py` | 需新增：新字段正例 5（含 P2 的 `independent_llm`）+ 反例 11（键约束、越界、`goal_state` 符号 4 档、`degraded` 约束不回退）；既有用例**不改期望值**（只增不减） |
| `mock/scenarios/ext/payload.appraisal_created.json` | **无需改值**（实测在提案定义下仍 valid，见 §9.1）；建议新增同族夹具 `payload.appraisal_carriers.json` 承载新字段 |
| `mock/scenarios/ext/validate_ext_scenarios.py` | `matched` 计数会随新夹具变化；该计数属“只对某一次运行有意义”（`README_ext.md` §6 已声明口径） |
| `event.allOf`（主 schema）8 分支 | **不改**（`appraisal.created` 分支已存在，仅 payload 定义内部扩字段） |
| 冻结清单 §1 | 若落地，`core/motivation_v2_ext.schema.json` 字节变化 → 快照需 `--write`（见 §9.2） |

### 3.6 s0601 级别

- **MINOR**（按 `rules-3 §六`：新增可选字段 → 通知依赖模块，不阻断）。
- **升级为 MAJOR 的唯一分支**：若人类选择「`control`/`target_relevance` 必填」，则触发 **必填性反转** → MAJOR，且所有旧生产者立即失效（含冻结夹具）。**本提案默认不做此选择**，因为旧数据与旧夹具必须继续合法（AC-2 / NFR-1）。

### 3.7 关联缺口 G1（本提案**不**覆盖，需裁决是否同批）

`t5 §6.2` 的视觉融合作用面写着「只改 `episode.confidence` 与 `target_relevance`」，但 **`episode`（主 schema）也没有 `target_relevance` 字段**——即 P1 只解决了「进得来」，没解决「存得下」。`episode` 现在只能把 `target_relevance` 塞进 `appraisal: {"type":"object"}`（自由对象，无 schema 约束）。

- 本提案**不**擅自给 `episode` 加字段：那会让 `episode` 的必填集变动（**MAJOR**），且与「落点路径」变更同批，超出「补 payload 载体」的授权范围。
- 登记为 G1，选项见 §13-A4。

---

## 4. P2：`source` 枚举增加 `independent_llm`

| 项 | 内容 |
|---|---|
| **动机** | `t6 §9.2` 把独立 LLM/VLM 受限评价**临时借用** `source=jev`；`t13 §8-U4①` 裁决期间 UI 必须显示「契约待补」且**不得**借用 `jev`/`rule` 标签。补枚举位后借用退场，来源标签与 AC-9 #10 才有判定口径。 |
| **字段草案** | `appraisalCreatedPayload.source`: `["jev","deterministic_fallback","rule","manual"]` → `[..., "independent_llm"]`。`probabilities_source` **不变**（独立评价仍写 `model`）。 |
| **向后兼容** | 纯扩大接受集，旧值全部仍合法；旧消费者若对 `source` 做穷举 switch，需加 default 分支（**通知项，不阻断**）。 |
| **既有测试影响** | `test_contract_drafts.py` 需加「`independent_llm` 合法 / `llm_appraisal` 仍非法」一对断言。实测：`source=independent_llm` 冻结版 `False`、提案版 `True`（§8）。 |
| **级别** | **MINOR**（枚举扩值）。 |
| **回退** | 删除该枚举值即可；但**已落盘事件**里的 `independent_llm` 会重新变非法 → 回退前必须先把历史事件按 `t6 §9.2` 临时口径改写为 `jev` 并记迁移说明，否则回放校验会红。**这是本提案唯一带数据迁移成本的回退**。 |

---

## 5. P3：新增 `feedback` 事件类型（合适 / 过强 / 不适）

### 5.1 动机

FR-12 与 AC-9 #10 要求「合适/过强/不适」反馈可用，但 `event.type` 现有 **8 类中无反馈类型**，`calibration.manual` 也无法表达「方向强度感受」（它是 need 校准）。`t13 §3.5` 明确**不得**把反馈塞进 `action.result`（那是真实执行结果，禁止自报冒用）。故必须新增独立事件类型。

### 5.2 字段草案

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `rating` | enum | **是** | `appropriate / too_strong / uncomfortable`，逐字对齐 `t13 §6.4-A7` 与 i18n 键；**不扩第四档**（如 `too_weak`，未裁决） |
| `intent_id` | nonEmptyId | **是** | 反馈只对「某个具体决策」成立 |
| `intent_version` | integer ≥1 | **是** | 与 `intent.intent_version` 同域；缺它无法判断反馈针对哪一版 |
| `episode_id` | string \| null | 否 | 关联当前 episode（`t13` 未要求，供审计连接） |
| `reason` | string \| null ≤512 | 否 | 自由原因，**只进审计**，不得解析为语义 |
| `state_version` | integer ≥0 | 否 | 迟到保护（同 `t5 §5.3` 口径） |

与 `t13 §6.4-A7` 已冻结 UI 契约 `{rating, intent_id, intent_version, reason?}` 的关系：**超集**（只多两个可选字段），故 UI 侧无需改契约。

### 5.3 向后兼容 / 影响 / 级别

| 项 | 结论 |
|---|---|
| 向后兼容 | 纯新增事件类型：旧事件流不含 `feedback`，`oneOf` 与枚举扩张不使任何旧载荷失效 |
| 必须同批改的落点 | 5 处，见 §7（漏一处即「枚举接受但 payload 不绑定」的半生效态） |
| 既有测试影响 | `eventPayload` 的 8×8 对角矩阵断言会变 10×10；新增 2 类 payload 的正反例；`t5 §3.1` 事件类型→可改面矩阵需加一行 |
| **语义待裁决** | 反馈**是否允许改变状态**？本提案只给载体，作用面留白（选项 §13-A5）。若只写审计+有界调参 → MINOR；若直接改 needs/episode → 触及 FR-3 权限矩阵，需另行裁决 |
| 级别 | **MINOR**（新事件类型）。 |
| 回退 | 删除事件类型 + payload 定义；已落盘的 `feedback` 事件需降级为 legacy 审计（**不得**删除，删除会破回放哈希）。 |

---

## 6. P4：新增 `calibration.affect` 事件类型（手动情绪调整）

### 6.1 动机

`calibrationManualPayload` 只有 `need_id`（8 项 needs 枚举），**没有** `valence/arousal` 载体，因此 `t13 §8-U2` 裁决「首版情绪区只读」。FR-12 却明确要求「手动调整需要/情绪」。补一个独立事件类型是唯一不污染 `calibration.manual` 语义的做法。

### 6.2 字段草案

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `target` | enum | **是** | 仅 `valence / arousal`。`control`/`certainty` **不开放**手动覆盖：它们是评价证据的派生量（control←T6、certainty←confidence），覆写会直接污染 AC-3 证据链 |
| `before` / `after` | number | **是** | `valence` ∈`[-1,1]`（有符号）；`arousal` ∈`[0,1]`（无符号，负值**拒收不夹取**，由 `if/then` 强制） |
| `confirmed_by_human` | **const true** | **是** | 硬锁：模型/脚本不得自报人工确认（AC-3 权限矩阵：只有真实行为/校准按权限改状态） |
| `reason` | string \| null ≤512 | 否 | 审计 |
| `cooldown_s` | integer 0–3600 | 否 | 与 `calibrationManualPayload.cooldown_s` 同区间，支撑 `t13` B10「冷却拒绝不回显为已生效」 |
| `state_version` | integer ≥0 | 否 | 迟到保护 |

### 6.3 为什么这**不只是**一个字段问题（语义裁决依赖）

FR-4 规定「情绪由需要评价与目标进展派生」。允许人工覆写情绪等于在派生链上开一个人工后门，必须同时定死：

1. **优先级**：人工值覆盖自动值，还是仅作下一次派生的偏置（bounded nudge）？
2. **衰减**：人工值是否按 `t5 §5.1`（半衰期 30s）衰减？不衰减就是永久锁，与「情绪是短时状态」矛盾。
3. **与新 appraisal 的关系**：新证据到来时人工值是否立即让位？

这三条不定，P4 就只有载体没有语义，落地即产生「两个写者」。故 P4 标记为 **结构 MINOR / 语义需裁决**，未裁决前**不得**开工。

### 6.4 向后兼容 / 影响 / 级别 / 回退

| 项 | 结论 |
|---|---|
| 向后兼容 | 纯新增事件类型；`calibration.manual` **一字不改**（实测 `payload.calibration_manual` 仍 valid，§8） |
| 必须同批改的落点 | 同 §7 的 5 处 + `t5 §3.1` 权限矩阵加一行（人工情绪 ≠ 人工 need） |
| 既有测试影响 | 新增 7 条正反例（2 正 / 5 反，含 `arousal` 负值拒收、`confirmed_by_human=false`、`target=control`、缺 `after`、携带 `need_id` 混用） |
| 级别 | **MINOR**（结构）／**语义依赖未裁决**。若最终选择「人工值可永久覆盖」，需同时修 FR-4 并重跑 `t5_vectors.json`（属 spec 变更，不是契约 MAJOR） |
| 回退 | 删除事件类型；已落盘事件降级为审计记录（同上，**不得**删除） |

---

## 7. 组合影响面：生效时必须**同批**改的落点

漏改任一处即产生「枚举接受但 payload 不绑定」或「UI 有按钮但后端无事件」的半生效态。

| # | 落点 | 具体改动 |
|---|---|---|
| 1 | `core/motivation_v2.schema.json` `event.properties.type` | 8 → 10 值（`feedback`、`calibration.affect`） |
| 2 | `core/motivation_v2.schema.json` `event.allOf` | 8 分支 → 10 分支（新增两个 `if type then $ref payload`） |
| 3 | `core/motivation_v2_ext.schema.json` `eventPayload` | `type` 枚举 + `oneOf` 同步 8 → 10；**定义数 20 → 22**（`README_ext.md §1` 表需同步） |
| 4 | `core/motivation_v2_ext.schema.json` `appraisalCreatedPayload` | P1 四字段 + P2 枚举值 |
| 5 | `core/errors.md` | **建议不新增错误码**：P3/P4 的非法载荷复用 `motivation_event_invalid`（422）；冷却拒绝复用 `motivation_event_invalid` + `reason` 细分。若要求「冷却拒绝」可独立识别，再加 1 个码（选项 §13-A6） |
| 6 | `core/motivation_v2_config.schema.json` | P3/P4 的冷却无配置键（现仅 `needs_catalog` 有 per-need `cooldown_s`）。选项 §13-A7 |
| 7 | 文档同步 | `t5 §3.1/§5.2/§12-4`、`t6 §9.2/§9.3/§12-D2/D7`、`t13 §8-U2/U4` 的状态从「缺口」改为「已补载体」；`README_ext.md` §1/§5 |
| 8 | 夹具与脚本 | 新增 3 组 ext 夹具 + `DEFINITION_CHECKS` 登记 + `validate_ext_scenarios.py` 的反向对照条目 |
| 9 | 前端 | `t13` B10 反馈按钮与情绪编辑从「契约待补 / 只读」切换为可用；`AutonomyPage.test.tsx` 断言随之变更 |

---

## 8. schema 草案与校验证据

草案：`proposals/ac3_affect_carriers.schema.json`（Draft-07；定义 `appraisalCreatedPayloadProposed` / `feedbackPayloadProposed` / `calibrationAffectPayloadProposed` / `eventTypeProposed` + 两个内联副本；正反例放在非关键字 `x-proposal-samples` 下，共 34 条）。

校验口径（4 项，全部为脚本实跑，非人工目检）：

1. **草案自身合法**：`Draft7Validator.check_schema()`。
2. **正反双向**：`expect=valid` 必须通过、`expect=invalid` 必须被拒，逐条比对。
3. **防漂移**：内联副本 `unitIntervalReplica` / `nonEmptyIdReplica` 与主 schema 冻结定义做**约束投影相等**比较（去掉 `description` 文案后逐键相等）。
4. **向后兼容回归**：把**冻结夹具**的真实 payload 喂给提案定义，必须仍 valid。

实测输出（Python 3.14.4 / jsonschema 4.26.0，2026-12-12 23:30，cwd = `.trae/specs/implement-motivation-affect-engine`）：

```text
[INFO] check_schema PASS (draft-07 合法)
[INFO] samples total=34 expect_valid=13 expect_invalid=21 mismatch=0
[INFO] replica_vs_frozen {'unitIntervalReplica': 'IDENTICAL', 'nonEmptyIdReplica': 'IDENTICAL'}
[INFO] frozen_fixture payload.appraisal_created: proposed=True frozen_ext=True
[INFO] frozen_fixture payload.calibration_manual (P1-P4 未改它): True
[INFO] source=independent_llm frozen=False proposed=True
[INFO] frozen_accepts_control_field= False (False = 冻结版拒收 control，属预期)
[INFO] control_accepted_by_proposed=True
[INFO] event.type frozen=8 proposed=10 added=['feedback', 'calibration.affect'] prefix_same=True
[INFO] failures=0
```

**这组输出能证明什么 / 不能证明什么**：

| 能证明 | 不能证明 |
|---|---|
| 草案本身是合法 Draft-07；13 正例全通过、21 反例全被拒（校验非空转） | 不证明这些字段的**语义**正确（如 `control` 是否真能由 T6 给出） |
| P1 是**纯新增**：冻结夹具原样通过，同时 `control` 在冻结版被拒、在提案版被接受 | 不证明 reducer 已能消费新字段（无实现，`t5` 仍是设计） |
| P2/P3/P4 的枚举扩张是加法（8 值前缀逐位一致，只多 2 值） | 不证明 `calibration.affect` 的**优先级/衰减**语义（§6.3 未裁决） |
| 副本与冻结定义约束一致（防「提案里偷偷放宽边界」） | 不覆盖时间戳格式（本草案未用 `timestamp`，全部 payload 无时间字段，时间走信封 `ts`） |

> 复现命令：脚本为一次性内联校验（不入仓，避免新增第三个文件污染冻结包），完整源码见本节口径 1–4，可直接重写复跑。

---

## 9. 对已有测试与冻结包的影响

### 9.1 已有测试

| 测试/脚本 | 当前 | 生效后 |
|---|---|---|
| `fixtures/test_contract_drafts.py` | 44 passed（`README_ext.md` §6，绝对值只对某次运行有意义） | 只增用例：P1 新字段 9 反例 + 4 正例、P2 一对、P3 4 条、P4 6 条；**既有用例期望值一字不改** |
| `mock/scenarios/ext/validate_ext_scenarios.py` | `files=15 matched=32 failures=0` | `files`/`matched` 随新夹具增长；`eventPayload` 判别矩阵 8×8 → 10×10 |
| `contracts/fixtures/check_root_dispatch.py` | `branches=9` | **不变**（根 `oneOf` 未改；P1–P4 都不新增根定义） |
| `fixtures/golden/test_gen_golden.py` | 57 passed | 若 golden 含 `event.type` 穷举需扩；否则不变（**待生效时逐条核对，不得假定**） |
| `run_all_contracts.py` | `overall=PASS steps=8 failed=0` | 生效后必须重跑，`overall=PASS` 是合流前置 |

### 9.2 冻结包（历史实测 + 迁出后的现状）

> **2026-12-13 修订（F-01 处置）**：两文件已迁出 `contracts/`，落到 `contracts/` 的兄弟目录 `proposals/`，**不再进入** `snapshot.py` 扫描范围。因此下文「新增 2 文件后 `failures=4`」的读数是**历史记录**，迁移后 `snapshot.py --check` 恢复 `file_count=99 failures=0`；`verify_freeze_package.py --check` 保持 `rows=65 差异=0`。A8 的「是否授权 `--write` 刷新基线」随之失效（无需刷新），登记为 **已闭合（改为迁出路径）**。

新增这两个提案文件时它们属于 `contracts/` 扫描范围（`snapshot.py` 递归扫 `.md/.json/...`，只排除 `__pycache__` / `.pytest_cache` / `verify_report.json` / `SNAPSHOT.json`），因此**必然**改变快照读数：

```text
# 新增 2 文件前（基线，本批开工前实测）
[INFO] PASS fingerprint 982b40f9a4c4… files=99
[INFO] mode=check failures=0

# 新增 2 文件后（本批收尾实测，2026-12-12 23:31:59）
[ERROR] 磁盘新增但快照未覆盖: proposals/ac3_affect_carriers.md
[ERROR] 磁盘新增但快照未覆盖: proposals/ac3_affect_carriers.schema.json
[ERROR] FAIL fingerprint 快照=982b40f9a4c4… 现在=e947ac7e53a2d5593c0f8fc5bf446513b9dbed14ca8b160845a4d03e1e8d0d83
[ERROR] FAIL file_count 快照=99 现在=101

# 同一时刻的冻结包三方一致性（证明冻结字节未变）
[INFO] PASS 三方一致 rows=65 差异=0（表格 == 磁盘 == SNAPSHOT.entries）
[INFO] mode=check failures=0
```

结论（三条，必须一起读）：

1. **这不是契约字节漂移**：§1 的 65 个冻结文件 sha256 **一个都没变**；失败项全部是「多出文件」，`verify_freeze_package.py --check` 的三方一致性不受影响。
2. **但 `snapshot.py --check` 现在确实是红的**（`failures=4`）。冻结包文档 `FREEZE_PACKAGE.md` §0 的「`snapshot.py --check` failures=0」结论**在本批之后不再成立**，这是可预期的、由提案文件引起的结果。
3. **修复方式（已于 2026-12-13 落定）**：不走「授权 `--write` 刷新基线」，而走**把提案移出扫描范围**——两文件迁到 `proposals/`，`snapshot.py --check` 自然回到 0，且不必改写任何冻结工具或冻结字节。

> 可选的替代路径：把 `proposals/` 从快照扫描范围排除（改 `snapshot.py` 的 `EXCLUDED_DIR_NAMES`）——但 `snapshot.py` 本身在冻结清单内，改它同样是契约动作，故**不建议**为省一次授权而改工具。

### 9.3 源码 / public

**零改动**。本批未触碰 `public/`、`core/*.schema.json`、任何 `.py`/`.pyi`/前端文件。

---

## 10. s0601 级别汇总与建议实施顺序

| 提案 | 级别 | 判据（`rules-3 §六`） |
|---|---|---|
| P1 | MINOR | 新增**可选**字段 → 「通知依赖模块，不阻断」 |
| P2 | MINOR | 枚举扩值（接受集变大） |
| P3 | MINOR | 新增事件类型 + 新 payload 定义 |
| P4 | MINOR（结构） | 同 P3；语义依赖未裁决，**不得**在此之前开工 |
| G1 | 若做 → **MAJOR** | `episode` 新增必填字段 = 必填性反转 |
| 变体：P1 字段必填化 | 若做 → **MAJOR** | 同上 |

**建议顺序**（每步独立可回退，不打包）：

1. `s0601` 立项 → 人类裁决 A1–A8；
2. **P2 先行**（最小、无迁移成本、立刻解掉 UI「契约待补」的一半）；
3. **P1**（解 AC-3 证据链；同步删 `t5 §5.2` 的 `control=0.5` 占位）；
4. **P3**（解 AC-9 #10；语义作用面按 A5 结论定）；
5. **G1**（可选，与 `t5 §6.2` 融合作用面对齐）；
6. **P4 最后**（语义未裁决前不动）。
每一步都必须：改 schema → 加正反例 → 跑 `run_all_contracts.py` → 获授权 `snapshot.py --write` → 更新 `README_ext.md` / `FREEZE_PACKAGE.md` / 相关 design 文档。

---

## 11. 回退

| 层级 | 回退动作 | 代价 |
|---|---|---|
| 未生效（**当前状态**） | 直接删除本目录两个文件，`git checkout` 无关；冻结契约、`public/`、源码、`SNAPSHOT.json` **均未变**（除 9.2 的「多出文件」读数外） | 零 |
| 已生效、无数据 | `git revert` schema 提交 → 重跑 `snapshot.py --write` → 重跑 `run_all_contracts.py` | 低 |
| 已生效、有落盘事件（P2） | 必须**先迁移数据**（把 `source=independent_llm` 改写为 `jev` 并记迁移说明），再删枚举值；否则回放校验必红 | **中高，含数据改写** |
| 已生效、有落盘事件（P3/P4） | 保留事件类型与定义（只停用生产者），把事件降级为 legacy 审计；**禁止**删除已落盘事件（会破回放哈希与 `deletion_epoch` 语义） | 中 |

**总回退锚点**：本提案的产出物只有 `proposals/` 下 2 个新文件（原 `contracts/proposals/`，2026-12-13 迁出），不重叠任何既有文件 → 回退即删除，不需要 `git` 历史手术。

---

## 12. AC-3 状态声明（本提案**不改变**）

| 项 | 状态 |
|---|---|
| AC-3（动机/情绪派生与反馈权限） | **未闭合**。原因：`control`/`target_relevance`/`need_relevance` 的载体仍不存在于**生效**契约中；本提案只是把「补什么」写清楚，字段仍未进冻结契约 |
| 本提案能否作为 AC-3 闭合证据 | **不能**。`rules-0 §四-2` 要求闭合附可验证实体产物；草案 + 正反例只证明「草案自洽」，**不证明** AC-3 的权限矩阵、边界锁、episode 起止/衰减与证据链接测试通过 |
| AC-3 闭合还需 | ① 人类批准 s0601；② 载体进冻结契约；③ T5 实现消费新字段并跑 `t5_vectors.json`；④ AC-3 的四类实测（权限矩阵/边界锁/episode 起止衰减/证据链接）全过。**本提案只贡献第 ① 项的前置材料** |
| 当前合法状态标记 | `当前不可判定`（AC-3 验收），**不得**降级为「默认完成」，亦不得因本提案存在而改标「进行中已完成部分」 |

---

## 13. 需要人类批准 / 裁决的点（A1–A8）

> 每项已构造成选择题。**未裁决前，任何一项都不得由实现者自行取默认值落地。**

| ID | 事项 | 选项 | LLM 建议 |
|---|---|---|---|
| **A1** | 是否批准 `s0601` 立项、按 P1→P2→P3→P4 扩冻结契约 | ① 全部批准 ② 只批 P2+P1 ③ 全部驳回 | ②（先解证据链与来源标签，P3/P4 待语义裁决后再批） |
| **A2** | P1 的 `control`/`target_relevance` 是否必填 | ① 全部可选（MINOR） ② 必填（**MAJOR**，旧数据与夹具即失效） | ① |
| **A3** | 是否保留 `goal_state` 原值字段 | ① 保留（可审计、符号可校验） ② 裁掉（只用 `target_relevance`） | ①（没有它，「促进/受阻」不可回溯） |
| **A4** | G1：`episode` 是否同批加 `target_relevance` | ① 同批加（MAJOR，需迁移） ② 暂存 `appraisal` 自由对象，下一批做 ③ 永不落地，改为只断言 confidence | ②（先别把 MAJOR 混进 MINOR 批次） |
| **A5** | P3 反馈的作用面 | ① 只写审计 + 有界调参（不改 needs/episode） ② 允许改变 needs/episode（触及 FR-3 权限矩阵） ③ 只记录，不产生任何状态影响 | ① |
| **A6** | 是否新增「冷却拒绝」错误码 | ① 不新增，复用 `motivation_event_invalid` + `reason` 细分 ② 新增 1 个稳定码（`errors.md` 38 → 39） | ① |
| **A7** | P3/P4 冷却阈值放哪 | ① 新增 2 个 config 键（MINOR） ② 只由 payload 的 `cooldown_s` 服务端裁定，不加配置键 ③ 复用 `needs_catalog` 的 per-need `cooldown_s` | ②（少两个键，少一处漂移面） |
| **A8** | 是否授权刷新冻结快照基线（`snapshot.py --write`） | ① 现在授权 ② 等 s0601 立项时一并做 ③ 改为把 `proposals/` 排除出扫描（需改冻结工具） | **已按③的等价方式处置（2026-12-13）**：提案文件迁到 `contracts/` 兄弟目录 `proposals/`，自然移出扫描范围，不必改冻结工具、不必 `--write`；本项不再需要裁决 |

> A8 若不裁决，`snapshot.py --check` 将保持 `failures=4`；按 `rules-5 §2.4`，连续 2 个检查点仍未裁决的「当前不可判定」项必须升级为 L3 请示，本项已在本次交接中显式登记，不等同于沉默搁置。

---

## 14. 三段交接

### (1) 工程过程

1. 只读核对上游：`spec.md`（FR-4/FR-12、AC-3/AC-9、NFR-1）、`tasks.md` L186/L498、`contracts/core/README_ext.md`（20 定义、8 类 payload、冻结夹具结论）、`motivation_v2_ext.schema.json`（`appraisalCreatedPayload` / `calibrationManualPayload`）、`motivation_v2.schema.json`（`event.type` 8 类、`episode` 必填集）、`motivation_v2_config.schema.json`（无 feedback/calibration 冷却键）、`design/t5_reducer.md`（§5.2 占位、§6.2 作用面、§12-4、§13、§14）、`design/t6_jev_questions.md`（§9.2/§9.3/§12-D2/D7）、`design/t13_ui_privacy.md`（§3.5、§6.4-A7、§8-U2/U4、§9）、`FREEZE_PACKAGE.md`（65 文件冻结）、`snapshot.py`（扫描范围）。
2. 过 `s0401` 写前闸门 → 场景归类「工程交接锚点（proposals，仅新建）」→ **ALLOWED**（未改冻结字节、未改 core schema/public/源码；副作用「snapshot 多出文件」已登记 §9.2）。
3. 产出 schema 草案（Draft-07，34 条正反例内嵌 `x-proposal-samples`）。
4. 一次性内联脚本实跑四项校验（自身合法 / 正反双向 / 防漂移 / 冻结夹具回归），实测 `failures=0`。
5. 实测冻结包副作用（`snapshot.py --check` 前后读数）。
6. 产出本文件。

### (2) 交接状态

| 项 | 状态 |
|---|---|
| 4 项提案（P1–P4）的动机/字段/兼容性/影响/级别/回退 | **已闭合**（文档层，含逐条引用） |
| schema 草案 + 正反例 + 校验证据 | **已闭合**（34/34 双向，实测输出已落 §8） |
| A1–A8 人类裁决 | **未开始**（8 项待裁决；A8 已因「移出扫描范围」处置而**失效**，见 §9.2） |
| AC-3 验收 | **未闭合**（载体仍未进生效契约；见 §12） |
| `snapshot.py --check` | **已闭合**（2026-12-13 迁出 `contracts/` 后回到 `file_count=99 failures=0`，无需 `--write`） |
| `run_all_contracts.py` | 本批**未改动**任何被校验的契约字节，故未重跑；生效时必须重跑 |

### (3) 最终结果

- **产出物**：`proposals/ac3_affect_carriers.md`（本文件）、`proposals/ac3_affect_carriers.schema.json`（Draft-07 草案 + 34 条正反例）。两文件已于 2026-12-13 从 `contracts/proposals/` 迁至 `contracts/` 的兄弟目录 `proposals/`，因此不再进入 `snapshot.py` 扫描范围（`file_count` 回到 99）。
- **验证结论**：草案 `check_schema` 通过；34 条样例 `mismatch=0`（13 正 / 21 反）；内联副本与冻结定义约束投影**逐键相等**；冻结夹具 `payload.appraisal_created` / `payload.calibration_manual` 在提案定义下**仍合法**；`source=independent_llm` 与 `control` 在冻结版被拒、在提案版被接受（证明是纯新增，不是放宽）。
- **未验证 / 未做**：无实现、无契约变更、无 `public/` 改动、无测试套件运行（`run_all_contracts.py` 未跑，因未改被校验字节）、A1–A8 未裁决、语义（`calibration.affect` 优先级/衰减、feedback 作用面）未定。
- **声明**：本提案**不改变** AC-3 的「未闭合」状态；未经人类批准 `s0601` 前，任何人不得据此改冻结契约或宣告 AC-3 闭合。
- **回退锚点**：删除本目录两个文件即完全回退（不与任何既有文件重叠）；`snapshot.py --write` 未执行，冻结基线仍为 `files=99`。
