# T13 界面与隐私设计草案（预研 · 未实现 · 未冻结）

> **状态**：`draft-preview`。本文件是**设计草案**，不是契约、不是实现记录、不是验收依据。
> 文中所有组件名、路由、字段、i18n 键均为**拟议**，`c:\CX-O\APP-Frontend` 中**尚不存在**；`AutonomyPage.tsx` 目前只有 5 个区块（页头 / 状态 / 四维动机+focus / 控制 / 行为回放）。
> **归属**：`.trae/specs/implement-motivation-affect-engine/contracts/design/`（非 `public/`、非三件套、不具契约效力）。
> **上游输入**：`spec.md` FR-12 / FR-13 / AC-9 / AC-10 / AC-18、Non-Goals（"不新增独立管理后台"）；`tasks.md` T13a / T13b（在 T15 内）/ T15；`core/motivation_v2_config.schema.json`（mode 四值 + 四个生成影响开关）；`core/motivation_v2.schema.json`（`need` / `episode` / `issuedBinding` / `deletionReceipt`）；`core/motivation_v2_ext.schema.json`（`intent` / `visualEvidence` / `a10Attestation` / `steerAck` / `appraisalCreatedPayload` / `calibrationManualPayload` / `deletionTombstonePayload`）；`core/needs_catalog.md`（8 needs 初值/冷却）；只读现状：`c:\CX-O\APP-Frontend\src\pages\management\AutonomyPage.tsx`、`c:\CX-O\APP-Frontend\src\api\clients\autonomy.ts`、`src\api\types.ts`、`src\i18n\locales\{zh-CN,en-US}.json`。
> **写前闸门**：s0401 判定 = `ALLOWED`（仅新建 1 个 md；不改 `public/`、不改 schema、不改 `AutonomyPage.tsx`/`autonomy.ts`、不改 `autonomy_config.schema.json`）。
> **未做的事**：不写生产代码、不改 `public/`、不改任何 `.schema.json`、不改 CX-O 前端源码、不跑测试、不提交。
> **已知副作用（必须由主线程补做）**：`contracts/snapshot.py --check` 以"少了/多了/改了任一文件即失败"为口径，本文件新增会使 SNAPSHOT 漂移。本任务只允许新建本文件，因此**刷新 `SNAPSHOT.json` 必须由获授权者在契约门（T2a/T16）重跑 `python contracts/snapshot.py --write`**；本文件不得自行改快照（见 §8 U6）。`run_all_contracts.py` 不包含 snapshot 步骤，故 8 步验证不受影响。

---

## 1. 目标与非目标

### 1.1 目标（T13a 必须交付的界面能力）

1. 在**既有** Agent 生活页（`pages/management/AutonomyPage.tsx`，管理路由条目 `path: 'autonomy'`，见 `pages/management/routes.tsx`）内扩展展示：旧四维 + 8 needs + focus、episode、证据、判定概率、视觉模式、intent/A10/ack 时间线、实际出站开关。
2. off/observe/shadow/enabled 四模式切换，以及 `prompt_context` / `tts` / `steer` / `visual_influence` **四个生成影响开关各自独立**。
3. 立即归零、手动 needs 调整、合适/过强/不适三档反馈、授权撤回。
4. 来源标签与防伪：规则推断 / JEV / 独立 LLM / 视觉未校准 / 实际注入生效五类可区分，常驻"AI 状态推断，非心理诊断"，失败不显示成功。
5. 隐私：8 类授权独立、默认最小；删除状态机与跨仓回执展示（回执展示由 T13b 在 T15 后接入，T13a 只留占位与契约，**不得伪造完成**）。
6. 给出可执行的测试计划（组件 / tsc / E2E / s0402 三重闸门）与 AC-9 断言矩阵。

### 1.2 非目标（首版显式不做）

| 不做 | 依据 / 理由 |
|---|---|
| 新增管理后台、新路由页、新侧边栏入口 | `spec.md` Non-Goals："不新增独立管理后台；界面位于既有 Agent 生活实验页及必要设置区" |
| 前端展示底层 STEER 层号 / alpha / g / 方向向量 | `AC-4`："任何输出不能包含底层 STEER 层号/系数"。时间线只显示计数、hash 前缀、时间戳与结论 |
| UI 自行推断"已生效" | 生效只认 `steerAck.applied && units>0 && degraded=false`（§4） |
| 引入新的状态管理库 / 新 API client 文件 | 沿用页面级 `useState`+`useCallback` 与 `autonomyApi`（§6.3） |
| 在 T13a 内实现删除进度与删除动作 | `tasks.md` T13a："删除进度/失败项由 T13b 在 T15 后接入，不在本任务伪造完成" |
| 修改 `autonomy_config.schema.json`（public 契约）以塞入 mode/四开关 | 属 public 契约变更，须走 s0601；本草案改为独立 affect settings 端点（§6.4 A3/A4） |

---

## 2. 页面信息架构

### 2.1 区块总览（13 块 = 沿用 5 + 新增 8）

单页纵向布局，不新增 tab/子路由；新增的 8 块按"状态与证据 / 校准与反馈 / 隐私与删除"三段插入到既有"行为回放"之后，后两段默认折叠（保留既有首屏节奏与既有测试水位）。

| ID | 区块 | 性质 | 主要数据来源（契约字段） | 降级口径 |
|---|---|---|---|---|
| B0 | 页头（副标题 + 刷新） | **沿用** | — | 沿用现状 |
| B1 | 状态卡片（徽章/上次行动/上次循环） | **沿用** | `GET /api/autonomy/status` 既有字段 | `null` → 全页错误态（沿用） |
| B2 | 动机面板：旧四维 → 8 needs + focus | **沿用 + 扩展** | `status.motivations`（旧四维，语义不变）+ `status.needs[]`（`need`：`value/confidence/source/updated_at`）+ `status.focus` | needs 缺失 → 只渲染旧四维并提示"扩展目录不可用"；不隐藏旧四维 |
| B3 | 控制区（启用/禁用/暂停/恢复/自动启动） | **沿用** | 既有 `control` / `config` | 沿用 `actionError` |
| B4 | 行为回放（审计表 + 加载更多） | **沿用** | 既有 `/api/autonomy/audit` | 沿用 `auditError` |
| B5 | 模式与生成影响开关 | **新增** | `GET/PUT /api/autonomy/affect/settings`（`mode` + 四开关，取值域同 `motivation_v2_config.schema.json`）+ `status.effective_egress` | 读失败 → 开关禁用 + "无法读取当前设置"，不显示默认开启 |
| B6 | 情绪 episode 卡 | **新增** | `status.episode`（`episode`：`valence[-1,1]`/`arousal`/`control`/`certainty`/`confidence`/`status`/`need_ids`/`started_at`/`ended_at`/证据数） | 无 episode → "暂无进行中的情绪 episode"（≠ 中性）；endpoint 失败 → 区块独立错误 |
| B7 | 判定概率与证据卡 | **新增** | `status.last_appraisal`（`appraisalCreatedPayload`：`source`/`degraded`/`reason`/`probabilities`/`probabilities_source`/`confidence`/`question_id`/`model_revision`/`head_version`/`prompt_version`/`calibration_version`）+ `episode.evidence_refs` | `probabilities` 缺失 → "无概率"，禁止渲染 0%；`degraded=true` → 灰色降级徽章 + `reason` |
| B8 | 视觉模式卡 | **新增** | `status.visual`（`visualEvidence` 投影：`visual_status`/`calibration_passed`/`calibration_registry_version`/`evaluation_set_version`/`expires_at`/`visual_single_weight`/`visual_total_weight`） | `missing/unknown/uncalibrated` → 明确标注"视觉未校准，仅影子"（徽章文案固定 `uncalibrated`），不显示"中性"。**2026-12-12「先校准」裁决**：未过服务端校准门槛（`t10a` §5.1 G1–G8）时融合零增量、图像题 `skip`，UI **不得**展示为"降权参与"或"已融合" |
| B9 | intent / A10 / ack 时间线 | **新增** | `GET /api/autonomy/affect/timeline`（`intent` + `a10Attestation` + `issuedBinding` + `steerAck` 投影） | 分页失败 → 局部错误 + 重试；某段缺失 → 该段显示"当前不可判定" |
| B10 | 手动校准与反馈 | **新增** | `POST /api/autonomy/affect/calibration`（`calibration.manual` 的 `before/after/delta/cooldown_s/state_version`）+ `POST /api/autonomy/affect/feedback` | 冷却拒绝 / 422 → 行内错误，**不回显为已生效** |
| B11 | 授权与隐私 | **新增** | `GET/PUT /api/autonomy/privacy/consents`（8 类，§5.1） | 读失败 → 全部显示"未知"，不得显示为已关闭或已开启 |
| B12 | 删除进度（T13b 占位） | **新增（占位）** | `deletionReceipt`（`status`/`cxo_delete_ok`/`cx_s_delete_ok`/`cxo_deleted`/`cx_s_deleted`/`failures`/`all_old_refs_unreadable`/`next_retry_at`/`deletion_epoch`） | T13a 只渲染"删除功能待 T15 接入"占位；**不得**出现任何成功文案 |

### 2.2 区块内信息层级（B2 扩展）

| 层级 | 内容 | 说明 |
|---|---|---|
| L1 旧四维 + focus | `curiosity/social_need/creative_drive/fatigue` + `focus.topic/level` | **逐字段、逐样式保持不变**（AC-2：旧四维语义与展示不变） |
| L2 新增 4 项 | `belonging/competence/autonomy/safety` | 与旧四维同形态进度条，附 `source` 标签与 `confidence` |
| L3 目录口径提示 | "值＝行动倾向，不是满足度" | 对齐 `needs_catalog.md` 首段，防止把它读成"满意度" |

`safety` 单独用中性色并标注"安全基线，不是行动冲动"（`needs_catalog.md` 表注），且 `steer_mappable=false` 的项（`fatigue`/`safety`）不得出现"将影响方向"字样。

---

## 3. 交互设计

### 3.1 模式切换（B5）

| 交互 | 规则 |
|---|---|
| 控件 | 四选一单选组（`off`/`observe`/`shadow`/`enabled`），默认值来自服务端 `mode`（契约默认 `shadow`），**不由前端写死** |
| 提交 | `PUT /api/autonomy/affect/settings` 局部更新 `{mode}` → 成功后以响应回填本地态；失败行内报错并**回滚到服务端返回的旧值** |
| 每档提示 | `off`：不启动新增感知/评价，v1 行为不变；`observe`：可见但不影响生成；`shadow`（默认）：保存候选，**实际出站零改变**；`enabled`：需用户显式开启具体开关才生效 |
| 生效口径（2026-12-12 裁决） | 必须同时展示**配置模式**与**有效模式**：`effective_mode = enabled && auto_start && (mode != "off")`（`t8_arbitration.md` §2.2）。`autonomy.enabled=false` 或 `auto_start=false` 时，即便用户选了 `enabled` 也只能显示"已强制 off（`cause=enabled_false` / `auto_start_false`）"，**不得**显示为已启用；字段缺失一律 fail-closed（视为 false） |
| 禁止 | `enabled` 下也不得由 UI 推导"已注入"；四开关与视觉校准门槛仍独立生效 |

### 3.2 四个生成影响开关（B5）

`prompt_context` / `tts` / `steer` / `visual_influence` 各自一个 checkbox，各自一次 `PUT`，**互不联动**。每个开关右侧显示"实际出站"三态徽章，取自 `status.effective_egress`：`true`＝已生效 / `false`＝未发出 / `null`＝当前不可判定（禁止把 `null` 显示为"未注入"）。

`visual_influence` 额外受门控（2026-12-12「先校准」裁决）：`visual_influence_enabled=true` **且** 有效模式落在 `{observe, shadow, enabled}`（`effective_mode = enabled && auto_start && mode`，见 `t8` §2.2）**且** `visual.calibration_passed=true` 且服务端八条门槛全真（`t10a` §5.1）**且** 未过期，才显示"可参与融合"；任一不满足 → 显示"已开启但未达校准门槛（仅影子，融合零增量）"，未校准状态的徽章文案固定为 `uncalibrated`，**不得**出现"降权后仍融合"的措辞。

`shadow` 模式下四个开关显示为"候选开关（不发出）"，与 `mode` 冲突时以 `mode` 为准并在 UI 明示"当前模式为 shadow，开关仅记录偏好"。

### 3.3 立即归零（B5）

| 项 | 设计 |
|---|---|
| 入口 | B5 内红色次级按钮"立即归零"，二次确认（输入/勾选确认即可，不做长文输入） |
| 调用 | `POST /api/autonomy/affect/reset` |
| 服务端语义（拟议） | 递增 `state_version`；将当前所有 `active` intent 置为 `superseded`（`reason` 必填）；使下一轮自动 intent 失效；返回 `{state_version, invalidated_intents[], at}` |
| UI 断言点 | 成功后 B9 顶部出现"归零于 HH:MM:SS，state_version=N"；旧 intent 行显示 `superseded` 徽章 |
| 失败 | 行内错误 + **不得**显示"已归零"；若 `steer` 已发出，提示"下一轮起失效"，不承诺当轮撤销 |

### 3.4 手动 needs / 情绪调整（B10）

- needs 调整：选择 `need_id`（8 项枚举）+ 设置目标值或增量；显示 `manual_offset_max=0.20`、`cooldown_s`（`curiosity/social_need/creative_drive/fatigue/belonging/autonomy`=60s，`competence/safety`=30s）与"每分钟最大 0.20"（`needs_catalog.md`）。
- 提交后必须回显 `before → after` 与 `source=manual`，并产生一条 `calibration.manual` 事件（`state_version` 前进）。冷却窗口内提交 → 禁用按钮并显示剩余冷却秒数，**不得**排队假成功。
- `safety` 的手动调整需额外勾选"我已确认"（`needs_catalog.md`："允许，但需显式确认"），对应 `confirmed_by_human=true`。
- **情绪**（`valence`/`arousal`）手动调整：现有契约**无载体**（`calibrationManualPayload` 只有 `need_id` + `before/after`，`need_id` 是 8 项 needs 枚举），**2026-12-12 裁决：首版只读**——T13a 只做**只读展示 + 明确禁用说明**（`affect.emotionEdit.unavailable`），不做人工偏置覆盖。禁止 UI 自造"情绪校准"字段。

### 3.5 反馈三档（B10）

"合适 / 过强 / 不适"三个按钮，绑定当前 `intent_id` + `intent_version`（无 intent 时禁用并说明"无本轮方向意图可评价"）。提交 `POST /api/autonomy/affect/feedback`，成功后按钮进入"已记录"态并显示时间；失败保留可重试。

> 契约缺口：`event.type` 现有 8 类中**没有**反馈事件类型，`calibration.manual` 也不能表达"方向强度感受"。T13a 按 §8 U4 处理：UI 契约先冻结为 `{rating, intent_id, intent_version, reason?}`，落地前必须由契约侧补事件类型，**不得**把反馈塞进 `action.result`（那是真实执行结果，禁止模型/用户自报冒用）。

### 3.6 授权撤回（B11）

每个授权项一个开关；关闭即"撤回"。撤回语义（对齐 FR-13）：

1. 立即停止该类新采集（服务端必须在 tombstone/撤回后拒绝新写）；
2. `false` 后 UI 该行显示"已撤回于 HH:MM:SS"，并置灰相关区块（B7/B8 对应来源标签加"已撤回"角标）；
3. 提供勾选"同时删除已存数据"→ 走 B12（T13b 后可用）；未勾选时显示"已撤回采集，未删除历史数据"（两类事实必须分开陈说，不得合并成一句"已清理"）。

### 3.7 删除进度（B12 / T13b）

T13a 唯一允许的形态：区块标题 + "删除与跨仓回执将在 T15 接入（T13b）"占位 + `data-testid="deletion-placeholder"`。**不得**渲染任何 `deleted` 文案、绿色对勾或"已删除"字样。状态机映射见 §5.3。

---

## 4. 来源标签与防伪

### 4.1 五类来源标签（只由契约字段派生）

派生函数 `deriveSourceTags(appraisal, visual, ack)` 必须是**纯函数**（可单测），标签值只能来自下表，UI 不得据 `mode` 猜测。

| 标签（i18n key） | 派生条件（契约字段） | 展示 |
|---|---|---|
| `rule` 规则推断 | `appraisalCreatedPayload.source ∈ {rule, deterministic_fallback}`（且 `degraded` 可能为 true） | 灰色徽章 + `probabilities_source` 原值 |
| `jev` JEV 判定 | `source=jev` 且 `probabilities_source=model` 且 `degraded=false` | 主色徽章 + `question_id`/`head_version`/`prompt_version` |
| `independent_llm` 独立 LLM 评价 | 现契约**无枚举位**（见 §8 U4） | T13a 显示"来源不可用（契约待补）"，**不得**借用 `jev` 或 `rule` 标签 |
| `visual_uncalibrated` 视觉未校准 | `visual.visual_status ∈ {missing, unknown, uncalibrated}` 或 `calibration_passed=false` 或 `t10a` §5.1 G1–G8 任一不满足 | 虚线徽章 + "仅影子，不影响本轮生成"（未校准 **= 融合零增量、图像题 skip**，不写中性） |
| `applied` 实际注入生效 | `ack.applied=true && ack.units>0 && ack.degraded=false`（且 binding `status=committed`） | 绿色徽章"已注入 units=N"（**只显示计数，不显示层号/系数**） |

补充标签：`manual` 人工校准（`source=manual`）、`not_injected` 未注入（`ack.applied=false` 或 `units=0`，后者按 schema 必为 `degraded=true` → 显示 `degraded` 与 `degraded_reason`）。

### 4.2 防伪硬规则（组件级必须实现并可测）

```text
R1  概率一律标注"候选概率（非准确率、非心理读数）"；增量 >0 即为不通过。
R2  probabilities 缺失 → 渲染"无概率"，禁止 0%/50% 占位。
R3  degraded=true → 禁止绿色；必须展示 reason（无 reason 按契约违约处理，显示"降级原因缺失"）。
R4  mode=shadow → 生成影响区块一律显示"未发出（shadow）"，即使存在候选概率与 intent。
R5  effective_egress 为 null → 显示"当前不可判定"，禁止显示 false/未注入。
R6  visual_status=missing → 显示"视觉证据缺失"，禁止显示"视觉判定为中性"（AC-18 明确要求可区分）。
R7  删除类文案："已删除"仅当 status=deleted；其余四态各自独立文案。
R8  任何请求失败 → 该区块进入错误态并保留上一次成功值加"已过期"角标；禁止"乐观成功"。
R9  来源标签只能取自 §4.1 词表；契约缺位（如 independent_llm / 反馈类型）时显示"契约待补"，禁止自造或借用相邻标签。
```

### 4.3 常驻免责（B0，不可折叠）

- "AI 状态推断，非心理诊断"（常驻，随页面滚动固定于页头下方）
- "需要对用户的表达只作为带不确定性的评价证据，不视为其内心事实"（B6/B7 区块脚注）

---

## 5. 隐私与授权

### 5.1 八类授权（逐项独立，默认最小）

| # | `consent_key`（拟议） | 覆盖数据 | 对应 `privacy_class` / 契约 | 建议默认 | 责任方 |
|---|---|---|---|---|---|
| 1 | `text_observation` | 文本观测 | `local_metadata`（`observation.text`） | `true`（沿用 v1 本地动机；**待契约冻结确认**，见 §8 U5） | CX-O |
| 2 | `asr_observation` | ASR 转写与授权声学事件 | `sensitive_content`（`observation.asr`） | `false` | CX-O |
| 3 | `camera_capture` | 摄像头采集 | 原始媒体（不持久化） | `false` | CX-O |
| 4 | `screen_capture` | 屏幕采集 | 原始媒体（不持久化） | `false` | CX-O |
| 5 | `video_capture` | 视频关键帧/clip 摘要 | 原始媒体（不持久化） | `false` | CX-O |
| 6 | `raw_media_retention` | 原始图像/音频/视频帧留存 | FR-13：默认不持久化，仅受控临时文件 | `false` | 两仓 |
| 7 | `visual_latent_retention` | 完整视觉隐状态落盘 | FR-13：默认不落盘，授权后最长 24h | `false` | CX-S |
| 8 | `research_export` | 研究数据集导出 | `research_authorized` | `false` | 导出方 |

约束：
- 默认全 false（除 #1 待确认）；任何"为了功能默认开启"都不得由 UI 悄悄完成。
- 授权本身要留痕（授权/撤回时间、生效版本、操作者），撤回后不得因为刷新回到 `true`。
- 未授权 + `enabled` 模式 → 服务端必须拒绝该来源事件入库；UI 必须显示"该来源未授权，事件未入库"，不得显示空数据等于"无情绪变化"。

### 5.2 撤回 → 删除的两段式

1. 撤回授权（§3.6）：立即生效，停止新采集；
2. 用户可选触发删除（`POST /api/autonomy/privacy/deletions`，`scope ∈ {agent, session, episode, export}`，与 `deletionTombstonePayload.scope` 同词表）→ 拿 `deletion_id` 轮询 `GET .../deletions/{deletion_id}`。

### 5.3 删除状态机与 UI 映射（`deletionReceipt`）

| `status` | UI 文案 | 视觉 | 允许出现的结论 |
|---|---|---|---|
| `accepted` | 已受理，等待传播 | 中性/进行中 | 只可陈述"已受理" |
| `propagating` | 正在删除（CX-O / CX-S） | 进行中 + 各仓计数 | 只可陈述"进行中" |
| `deleted` | 已删除 | 成功色 | 仅当 `cxo_delete_ok && cx_s_delete_ok && all_old_refs_unreadable` 且 `failures` 为空 |
| `failed` | 删除失败 | 失败色 | 必须展示 `failures[]` 与"旧数据仍可能可读"；`next_retry_at` 必填 |
| `pending_retry` | 等待重试 | 警示色 | 必须展示 `next_retry_at`；不得倒计时结束自动转"已删除" |

补充：
- `deletion_slo_target_s=60` 只在对端在线时展示"目标 60 秒内完成"，**不是**超时后判定成功的依据。
- 对端不可达 → 只允许显示 `pending_retry`/`failed` 与"当前不可判定"，禁止"已显示失败项"当作删除闭环。
- 计数展示 `cxo_deleted` / `cx_s_deleted`（条数），**不展示**被删内容、原文片段或 hash 之外的定位信息；`deletion_epoch` 展示在回放提示旁（"删除后回放为 redacted，epoch=N"）。

---

## 6. 组件与 API 草案

### 6.1 组件拆分（拟议路径，均在 `c:\CX-O\APP-Frontend\src\`）

| 组件 | 区块 | 职责 | 复用/约束 |
|---|---|---|---|
| `pages/management/AutonomyPage.tsx` | 容器 | 区块编排、`useState` 取数、错误分派 | **沿用**，只做增行不改既有 5 块结构 |
| `pages/management/affect/AffectModePanel.tsx` | B5 | 四模式单选 + 归零 | 无 |
| `pages/management/affect/GenerationSwitchGroup.tsx` | B5 | 四开关 + `effective_egress` 三态徽章 | 同一 `switch` 组件实例 ×4 |
| `pages/management/affect/NeedsPanel.tsx` | B2 | 旧四维 + 新 4 项 + `source`/`confidence` | 复用既有 `Bar` 样式（可导出为 `components/Bar.tsx`，非必需） |
| `pages/management/affect/EpisodeCard.tsx` | B6 | episode 四维 + 状态/衰减 | 复用 `Bar` |
| `pages/management/affect/AppraisalEvidenceCard.tsx` | B7 | 概率表 + 降级 + 证据列表 | 含 R1–R3 断言点 |
| `pages/management/affect/SourceBadge.tsx` | B7/B8/B9 | 五类来源标签渲染 | 受 `deriveSourceTags` 驱动 |
| `pages/management/affect/VisualModeCard.tsx` | B8 | 视觉状态 + 校准门槛 | 含 R6 |
| `pages/management/affect/IntentAckTimeline.tsx` | B9 | intent→A10→binding→ack 链 | 分页；禁止层号/系数 |
| `pages/management/affect/ManualCalibrationPanel.tsx` | B10 | needs 调整 + 反馈三档 | 冷却/确认门控 |
| `pages/management/privacy/ConsentPanel.tsx` | B11 | 8 授权开关 | 含"未知"态 |
| `pages/management/privacy/DeletionProgressPanel.tsx` | B12 | `deletionReceipt` 渲染 | T13b；T13a 仅占位 |
| `pages/management/affect/labels.ts` | 全页 | `deriveSourceTags` / `formatProbability` / `deletionStateCopy` 纯函数 | 单测主战场 |

样式与文案沿用现状：`glass-panel`、`text-muted-foreground`、`bg-emerald-500/15` 等既有 token，不引入新主题。

### 6.2 API client 扩展（沿用同一文件）

在既有 `src/api/clients/autonomy.ts` 内扩展，**不新建 client 文件**；降级口径沿用现状（查询类失败返回 `null`，变更类 `throw normalizeError`）。新增方法：`getAffectSettings` / `updateAffectSettings` / `getAffectTimeline` / `resetAffect` / `submitCalibration` / `submitFeedback` / `getConsents` / `updateConsents` / `createDeletion` / `getDeletion`。

### 6.3 状态管理（沿用现有）

| 项 | 决策 |
|---|---|
| 状态载体 | 页面级 `useState` + `useCallback`（与现状一致），不引入 zustand/redux/react-query |
| 刷新策略 | 沿用"手动刷新 + 操作后重取"，不新增轮询；B9 时间线沿用 audit 的分页"加载更多"模式 |
| 错误隔离 | 每个新区块独立 `error` 标志（对齐现状 `auditError` 独立容错），不因一块失败整页报错 |
| i18n | `react-i18next`，键位见 §6.5；`zh-CN` / `en-US` 同步新增，缺键视为测试失败 |
| 测试桩 | 沿用 `vi.mock('@/api/clients/autonomy')`（现状 `AutonomyPage.test.tsx` 已如此） |

### 6.4 路由与字段契约草案（只描述，不实现）

| # | 方法 / 路径 | 用途 | 请求要点 | 响应要点 | 契约依据 / 缺口 | 归属 |
|---|---|---|---|---|---|---|
| A1 | `GET /api/autonomy/status`（**响应扩展**） | 页面主快照 | — | 既有字段不变；新增可选：`affect_mode`、`affect_state_version`、`needs[]`（`need`）、`episode`、`last_appraisal`、`visual`、`last_intent`、`last_ack`、`effective_egress`、`degraded_reasons[]` | `motivation_v2.schema.json` 的 `need`/`episode`；`effective_egress`/`last_*` 为 CX-O 侧投影，**暂无公共 schema**（见 U6 注） | T13a |
| A2 | `GET /api/autonomy/affect/timeline?limit&offset` | intent/A10/ack 时间线 | 分页参数 | `{items: [...], total}`，item 含 `intent_id/intent_version/state_version/ttl_s/expires_at/status`、`candidate_execution_hash`（64 hex）、`a10{verdict,a10_status,coverage.mode,spec_count}`、`ack{applied,units,degraded,degraded_reason,t4_ms,t5_ms,stream_started}` | `intent` + `a10Attestation` + `issuedBinding` + `steerAck`（仅投影，不新增语义） | T13a |
| A3 | `GET /api/autonomy/affect/settings` | 读模式与四开关 | — | `{mode, prompt_context_enabled, tts_enabled, steer_enabled, visual_influence_enabled, updated_at}`，取值域取 `motivation_v2_config.schema.json` | 配置契约同构；**不写进** `autonomy_config.schema.json` | T13a |
| A4 | `PUT /api/autonomy/affect/settings` | 局部更新 | 上述字段任意子集 | 同 A3，回填生效值 | 422 回到 `mode`/`enum` 违例 | T13a |
| A5 | `POST /api/autonomy/affect/reset` | 立即归零 | `{reason?}` | `{state_version, invalidated_intents[], at}` | `intent.status=superseded` 需 `reason`（ext schema `allOf`） | T13a |
| A6 | `POST /api/autonomy/affect/calibration` | 手动 needs 调整 | `{need_id, value?|delta?, reason?, confirmed_by_human?}` | `calibration.manual` 投影：`{before, after, delta, cooldown_s, state_version, event_id}` | `calibrationManualPayload`（**仅 need**，无情绪字段） | T13a |
| A7 | `POST /api/autonomy/affect/feedback` | 合适/过强/不适 | `{rating: "appropriate"|"too_strong"|"uncomfortable", intent_id, intent_version, reason?}` | `{recorded: true, at, event_id}` | **缺口**：`event.type` 无反馈类型（U4） | T13a（依赖契约补值） |
| A8 | `GET /api/autonomy/privacy/consents` | 读 8 授权 | — | `{items: [{consent_key, granted, updated_at}], version}` | 无公共 schema（CX-O 侧记录） | T13a |
| A9 | `PUT /api/autonomy/privacy/consents` | 改单项授权 | `{consent_key, granted}` | 同 A8 单条 | 撤回后必须拒新写（FR-13） | T13a |
| A10 | `POST /api/autonomy/privacy/deletions` | 创建删除 | `{scope, target_id, include_history?}` | `{deletion_id, status: "accepted"}` | `deletionTombstonePayload.scope` 同词表 | T13b/T15 |
| A11 | `GET /api/autonomy/privacy/deletions/{deletion_id}` | 删除进度 | — | `deletionReceipt` 全字段 | `motivation_v2.schema.json#/definitions/deletionReceipt` | T13b/T15 |

合计 **11 项**（1 处既有响应扩展 + 10 个新增端点）。所有新增端点沿用既有鉴权与 `/api` 前缀；删除端点须按 NFR-4 复用管理 API Key（非 loopback 时必须）。

### 6.5 i18n 键草案（`zh-CN` / `en-US` 同步）

| 分组 | 键（均在 `management.autonomy.*` 下） |
|---|---|
| 免责 | `disclaimer`、`disclaimerEvidence` |
| 模式 | `affect.mode.title`、`affect.mode.off/observe/shadow/enabled`、`affect.mode.hint.off/observe/shadow/enabled`、`affect.mode.shadowNotice` |
| 开关 | `affect.switch.promptContext/tts/steer/visualInfluence`、`affect.switch.egress.applied/notSent/unknown`、`affect.switch.visualGateBlocked` |
| 归零 | `affect.reset.action/confirm/confirmHint/done/failed/nextTurnOnly` |
| needs | `affect.needs.title`、`affect.needs.belonging/competence/autonomy/safety`、`affect.needs.source.v1Time/actionSuccess/actionFailure/manual/appraisal/migration`、`affect.needs.tendencyNote`、`affect.needs.safetyNote`、`affect.needs.cooldown`、`affect.needs.confirmSafety` |
| episode | `affect.episode.title/empty/valence/arousal/control/certainty/confidence/status/decay/evidenceCount`、`affect.episode.status.active/decaying/ended` |
| 概率与证据 | `affect.appraisal.title/probabilityNote/noProbability/degraded/degradedReason/evidence/evidenceEmpty/modelRevision/headVersion/promptVersion` |
| 来源标签 | `affect.source.rule/jev/independentLlm/visualUncalibrated/applied/notInjected/manual/unavailable` |
| 视觉 | `affect.visual.title/status.observed/missing/unknown/uncalibrated/calibrated/calibratedGate/expiresAt/weights` |
| 时间线 | `affect.timeline.title/empty/loadMore/loadingMore/intent/a10/ack/candidateHash/ttl/expiresAt/units/degraded/streamStarted/notDeterminable` |
| 校准/反馈 | `affect.calibration.title/apply/cooldown/preview.noop/applied/failed`、`affect.feedback.title/appropriate/tooStrong/uncomfortable/recorded/failed`、`affect.emotionEdit.unavailable` |
| 授权 | `privacy.title`、`privacy.consent.textObservation/asrObservation/cameraCapture/screenCapture/videoCapture/rawMediaRetention/visualLatentRetention/researchExport`、`privacy.consent.granted/revoked/unknown/revokedAt`、`privacy.revokeStopOnly`、`privacy.revokeWithDelete` |
| 删除 | `privacy.deletion.title/placeholder`、`privacy.deletion.status.accepted/propagating/deleted/failed/pendingRetry`、`privacy.deletion.counts/failures/nextRetryAt/sloTarget/epoch/redactedReplay`、`privacy.deletion.retry` |

复用既有：`management.common.loadFailed`、`management.common.retry`、`management.autonomy.emptyValue`、`common.loading`。

---

## 7. 测试计划

### 7.1 组件测试（vitest + @testing-library/react，沿用 `vi.mock` 打桩）

| ID | 场景 | 断言要点 |
|---|---|---|
| C1 | 真实数据全量渲染 | 13 区块可见；旧四维百分比与现状逐字一致（AC-2 回归）；needs 8 项、episode 四维、时间线 3 段均渲染；B10 情绪区按 U2 显示"不可用"而非可编辑控件 |
| C2 | 空态 | `needs=[]`/`episode=null`/`timeline.items=[]` → 各自专属空文案；**不得**出现 0%/中性 |
| C3 | 离线 | `getStatus()===null` → 沿用全页错误态 + 重试；B5–B12 不渲染假数据 |
| C4 | 降级 | `appraisal.degraded=true` + `reason` → 灰徽章 + reason；`visual_status=missing` → "证据缺失"而非"中性"（R3/R6） |
| C5 | 失败无伪成功 | mode 切换/归零/校准/授权 4 个 4xx → 行内错误 + 值回滚 + 不出现成功文案（R8） |
| C6 | 来源标签矩阵 | 5 类标签的 `data-testid="affect-source-tag-*"` 逐一命中；`independentLlm` 渲染"契约待补"而非借用他标签（R9） |
| C7 | `effective_egress` 三态 | `true/false/null` → "已生效/未发出/当前不可判定"；`null` 不落到"未注入"（R5） |
| C8 | 删除状态机（T13b 前） | 占位文案存在；任何状态都不出现"已删除"；`deletionStateCopy` 纯函数 5 态单测（R7） |

### 7.2 静态检查

| ID | 项 | 通过判据 |
|---|---|---|
| X1 | `npm run typecheck`（既有脚本：`tsc --noEmit && tsc --noEmit -p tsconfig.node.json`） | 0 error；新增文件不得以 `any`/`@ts-ignore` 逃逸；`npm run lint`（`--max-warnings 0`）同步为 0 warning |

### 7.3 E2E（Playwright，沿用 `e2e/` 与 `playwright.config.ts`）

| ID | 场景 | 断言要点 |
|---|---|---|
| E1 | 模式四态切换 + 刷新持久化 | B5 选中态与 `GET affect/settings` 一致；刷新后不回到默认 |
| E2 | 四开关独立 + 实际出站 | 逐个开关切换互不影响；`shadow` 下 `effective_egress` 显示"未发出"（AC-6 UI 侧） |
| E3 | 立即归零 | 归零后 B9 出现归零时间戳；旧 intent 显示 `superseded`；下一轮 `steer=null` |
| E4 | 手动校准 | 回显 `before→after`、`source=manual`；冷却内提交被拒（AC-9） |
| E5 | 反馈三档 | 三档各自记录并显示时间；无 intent 时禁用 |
| E6 | 授权撤回 | 撤回后开关为关 + "已撤回于"；新采集被拒；不出现"已清理"合并文案 |
| E7 | 降级串联 | CX-S 不可用 → B7/B9 显示"当前不可判定"，B1–B4 仍可用 |

### 7.4 s0402 三重闸门

| ID | 项 | 要求 |
|---|---|---|
| G1 | Test1 单测（`npm test` = `vitest run` + `npm run typecheck`）→ Test2 E2E（`npm run e2e` = `playwright test`）→ Test3 Mock 回归（顺序固定，不可跳关） | 证据落盘 `.trae/documents/test_reports/frontend_gate_YYYYMMDD_HHMMSS/`，四文件齐备：`test1_streamlit.log`（本仓等价物：vitest 原始输出）、`test2_playwright.log`、`test3_mock_checklist.md`、`summary.json`；任一失败即 `未闭合`，不得宣告完成 |

**测试项合计 17 项**（C1–C8 共 8 + X1 共 1 + E1–E7 共 7 + G1 共 1）。

### 7.5 AC-9 断言矩阵（12 行，复用上述用例 ID）

| # | AC-9 要求 | 断言 | 用例 |
|---|---|---|---|
| 1 | 切换 off/observe/shadow/enabled | 页面显示值与 `PUT` 后服务端值一致，刷新可见 | E1 |
| 2 | 分别开启 prompt/TTS/steer | 三次独立 `PUT`，其余开关不变 | E2 |
| 3 | 视觉影响另需校准门槛 | `visual_influence=true` 但未校准 → 显示"仅影子" | C4/E2 |
| 4 | shadow 实际出站零改变 | `effective_egress` 三态；`steer` 显示"未发出" | E2 |
| 5 | 归零使下一轮 intent 失效 | 旧 intent `superseded`，新轮 `steer=null` | E3 |
| 6 | 手动 need 调整产生校准事件与前后值 | `before→after` + `source=manual` + `state_version` 前进 | E4 |
| 7 | 手动情绪调整 | 现契约无载体 → 显示"不可用"（U2） | C1/C5 |
| 8 | 合适/过强/不适反馈 | 三档各自落库并回显 | E5 |
| 9 | 撤回授权停止对应采集 | 撤回后新事件被拒 + 文案区分"停止采集/未删除历史" | E6 |
| 10 | 来源/降级标签与实际注入 | 5 类标签逐一命中；`applied` 仅在 `units>0 && !degraded` | C6/C7 |
| 11 | 失败不得伪成功 | 4xx/5xx → 错误态 + 回滚 + 无成功文案 | C5/E7 |
| 12 | 删除进度非 deleted 不得称已删除 | 5 态文案互斥（T13b 落地后启用） | C8 |

---

## 8. 未决与契约缺口

| ID | 未决项 | 现状事实 | 需要裁决/动作 | 阻断谁 |
|---|---|---|---|---|
| **U1** | 删除 UI 是否并入 T15 | **已裁决（2026-12-12）：并入 T15**。`tasks.md` 已把 T13b 写在 T15 内（`Depends On: T3、T7、T10、T13a`）；T13a 只保留 §3.7 占位（`data-testid="deletion-placeholder"`），**不得**出现任何 `deleted` 文案或绿色对勾 | 已闭合：B12 归属 T15（T13b）；T13a 验收**不得**以"删除 UI 已完成"计 | **已解除**（T13a 验收口径、AC-9 #12 不再阻塞） |
| **U2** | 手动情绪调整是否允许覆盖自动 episode | **已裁决（2026-12-12）：首版只读**。`calibrationManualPayload` 只有 `need_id` + `before/after`，`need_id` 是 8 项 needs 枚举，**无** `valence/arousal` 载体，且 FR-4 规定情绪由 needs 与目标进展派生 | 已闭合：§3.4 情绪区只做**只读展示 + 禁用说明**（`affect.emotionEdit.unavailable`）；新增 `calibration.affect` 事件属契约变更（s0601），本轮不落地，UI 不得自造字段 | B10 情绪区（只读）、AC-9 #7 按"不可用"计 |
| **U3** | 研究导出的授权粒度 | `deletionTombstonePayload.scope` 有 `export` 值；`research_export` 当前只有布尔位 | 定粒度：①单次导出逐次授权 ②按 session 授权 ③按 agent 授权；并定 `export_id` 与"已复制到外部副本须登记"的 UI 提示位置 | B11、FR-14、AC-17 |
| **U4** | 反馈三档与"独立 LLM"来源无契约位 | **2026-12-12 裁决口径已定**：① **独立 LLM 标签 → 显示"契约待补"**（`independent_llm` 在 `appraisalCreatedPayload.source` 无枚举位，按 §4.2 R9 明示"来源不可用（契约待补）"，**不得**借用 `jev`/`rule`）；② 反馈三档仍无 `event.type`（现有 8 类无 feedback） | 两侧都要契约侧补值（`source=independent_llm` / `feedback.user`）→ 需 s0601（与 `t6` §12 D2 同源）；**在此之前 UI 固定显示"契约待补"，不计入 AC-9 #10 通过** | B7、B10、AC-9 #7/#10 |
| **U5** | 8 类授权的默认值（尤其 `text_observation`） | FR-13 只给"默认最小"，未逐项定值；v1 已有文本动机 | 契约冻结时逐项确认；草案建议 `text=true`，其余 `false` | B11、AC-10 |
| **U6** | `SNAPSHOT.json` 需刷新 + `effective_egress` 等投影无公共 schema | 本任务只允许新建本文件；`snapshot.py --check` 对"多出文件"判失败；`effective_egress`/`last_*` 属 CX-O 私有投影 | ①获授权者重跑 `python contracts/snapshot.py --write`；②确认投影是否进 CX-O 私有 schema（不进 `public/`） | 契约门 T2a/T16 |

---

## 9. 交接

- **工程过程**：只读核对（`spec.md` FR-12/13、AC-9/10/18、Non-Goals；`tasks.md` T13a/T13b/T15；`motivation_v2.schema.json`、`motivation_v2_ext.schema.json`、`motivation_v2_config.schema.json`、`needs_catalog.md`；`AutonomyPage.tsx`、`autonomy.ts`、`types.ts`、`zh-CN/en-US.json`、`AutonomyPage.test.tsx`、`s0402` 闸门口径、`snapshot.py`）→ 归纳现状区块与既有降级口径 → 逐条落成 13 区块 / 11 项 API / 17 项测试 / 12 行 AC-9 矩阵 → 显式登记 6 项未决与契约缺口。
- **交接状态**：`未闭合`（设计草案已成型；U1 / U2 / U4 的**口径已由 2026-12-12 裁决闭合**，U3 / U5 / U6 仍未决；U4 的枚举补齐与 U6 的快照刷新仍是契约层硬缺口；T13a 未实现，无任何测试证据）。
- **最终结果**：产出 `contracts/design/t13_ui_privacy.md`（本文件）。**无**实现、**无**测试运行、**无**契约变更、**无** `public/` 改动。可交付给 T13a 实施者作为界面与隐私的施工图；U4 未闭合前，B10 反馈与 B7 独立 LLM 标签只能以"契约待补"形态存在，不得计入 AC-9 #10 通过。

---

## 裁决同步记录（2026-12-12）

> 依据人类 2026-12-12 裁决（判定头双轨并行对照 / 视觉先校准 / `mode` 与 `enabled`+`auto_start` 求交 fail-closed）做的同步。仅改写"未决项 / 假设 / 依赖"与受影响的门控表述，**未改**区块清单、API 草案、测试用例编号、i18n 键与 AC-9 断言矩阵行数。

| # | 同步点 | 落点 | 旧表述 → 现行口径 |
|---|---|---|---|
| S1 | 独立 LLM 标签缺枚举 | §8-U4、§4.2 R9 | 「契约侧补值后才显示」→ **显示"契约待补"即为首版口径**（`affect.source.unavailable`），禁止借用 `jev`/`rule`；补枚举仍需 s0601（与 `t6` §12 D2 同源），不计入 AC-9 #10 |
| S2 | 手动情绪覆盖 | §8-U2、§3.4 | 「三选一，草案默认只读」→ **首版只读**（只读展示 + 禁用说明 `affect.emotionEdit.unavailable`）；不做人工偏置、不新增 `calibration.affect` |
| S3 | 删除 UI 归属 | §8-U1、§3.7、§2.1-B12 | 「确认 B12 归属（T15 内 或 拆独立任务）」→ **并入 T15**（T13b）；T13a 仅占位，不得出现任何 `deleted` 文案 |
| S4 | 视觉校准前显示 `uncalibrated` | §2.1-B8、§3.2、§4.1 | 「未校准 → 仅影子」→ **先校准**：未过 `t10a` §5.1 八条门槛即固定 `uncalibrated`，**融合零增量、图像题 skip**，不得出现"降权参与/已融合" |
| S5 | 模式求交与 fail-closed | §3.1 新增"生效口径"行、§3.2 | 「四选一单选组，默认取服务端 `mode`」→ 必须同时展示**配置模式**与**有效模式**（`enabled && auto_start && mode`）；`enabled`/`auto_start` 为 `false` 时显示"已强制 off + cause"，缺字段 fail-closed |
| S6 | 交接状态同步 | §9 | 「U1–U6 全部未裁决」→「U1/U2/U4 口径已闭合；U3/U5/U6 未决」 |

**本文件仍冲突/未决**（同步后保留）：

| 项 | 内容 | 性质 |
|---|---|---|
| U4 载体 | `source=independent_llm` 与 `feedback.user` 事件类型仍不存在（s0601） | 未决（契约硬缺口；UI 以"契约待补"承载） |
| U6 | `SNAPSHOT.json` 需刷新；`effective_egress`/`last_*` 投影无公共 schema | 未决（须授权者在契约门重跑 `snapshot.py --write`） |
| U3 / U5 | 研究导出授权粒度、8 类授权默认值（尤其 `text_observation`） | 未决（口径确认） |
| 求交 × `effective_egress` | `effective_egress` 三态（`true/false/null`）在"被求交强制 off"时究竟是 `false`（未发出）还是另立"被策略压制"态 | **新增张力**：本文件暂定 `false` + `mode_forced_off.cause` 角标，**须 T8/T7 侧确认字段是否足够表达**，否则 B5 徽章会与 `audit.mode_forced_off` 口径分叉 |
| 双轨头 × B7 | 在线只跑 `choice-token`（`t6` §14），B7 的 `head_version` 只可能是在线值；UI 若需展示"离线 Pointer/Score 对照"必须单列区块并标"离线轨" | **新增约束**：首版 B7 不展示离线轨，避免把离线读数当在线证据（与 `t9` §6.1 B4 一致） |
