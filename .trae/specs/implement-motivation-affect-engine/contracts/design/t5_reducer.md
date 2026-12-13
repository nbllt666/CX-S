# T5 动机/情绪 reducer 设计草案（预研 · 未冻结）

> **状态**：`draft-preview`（T5 依赖 T3，本文件是预研草案，不是可执行契约，不得作为 T5 实现的验收依据）
> **归属**：`.trae/specs/implement-motivation-affect-engine/contracts/design/`（非 `public/`，非三件套，不具契约效力）
> **上游输入**：`contracts/core/needs_catalog.md`（draft-v1）、`contracts/core/motivation_v2_ext.schema.json`（`needsCatalog` / `episode` / `intent` / `visualEvidence` / `appraisalCreatedPayload`）、`contracts/core/motivation_v2.schema.json`（`need` / `episode`）、`spec.md` FR-2/3/4 + AC-2/AC-3/AC-18、`c:\CX-O\CX-O-SERVER\server\autonomy\core\motivation\state.py`（v1 语义，只读）
> **同族草案**：`t5_vectors.json`（确定性测试向量，本文件 §12 逐条引用）
> **写前闸门**：s0401 判定 = `ALLOWED`（工程交接锚点 · 仅新建 · 不改 schema/夹具/public/源码）
> **未做的事**：本文件不含实现代码、不含 schema 变更、不含 `public/` 提交。§12 中仍标「待裁决」的条目需人类裁决后才可进入 T5 实现；2026-12-12 已裁决项已改写为「按默认执行 / 引用上游」，见文末「裁决同步记录」。

---

## 1. State 结构

```text
MotivationStateV2
├── state_version : int ≥ 0        # 单调不减；0 = 未初始化（catalog 默认态）
├── needs         : Map[need_id → Need]        # 8 项，真相源
├── motivations   : Map[need_id → float]       # 旧四维**派生投影**（只读计算属性，不独立存储）
├── focus         : {topic: str, level: float} # 与 v1 逐字段一致
├── episode       : Episode | null             # 当前 episode（active/decaying）；ended 进 episode_history
├── episode_history : [Episode]                # 仅保留 ended，按 event_retention_days 回收
├── cooldown      : Map[(need_id, channel) → ts]   # 冷却表：channel ∈ {feedback, manual}
├── rate_window   : Map[(need_id, channel) → [(ts, delta)]]   # 60s 滑动窗口
├── pulse         : Map[need_id → {n_same_dir: int, last_ts: ts}]  # anti-windup 计数
├── control       : {zero_epoch: int, steer_force_null: bool, visual_zero_epoch: int,
│                    visual_enable_epoch: int, zeroed_at: ts | null}
├── migration     : {from_schema: "v1", at: ts, source_sha256: hex64} | null
└── degraded      : {flag: bool, reason: str | null}
```

`Need = {value: float∈[0.02,1.0], confidence: float∈[0,1], source: enum, updated_at: ts}`，字段与枚举**直接对齐** `motivation_v2.schema.json#/definitions/need`（`source ∈ {v1_time, action_success, action_failure, manual, appraisal, migration}`），不新增字段。

### 1.1 关键决定：旧四维是投影，不是第二份存储

`motivations.{curiosity|social_need|creative_drive|fatigue}` **物理上不存在**，是 `needs[need_id].value` 的读取别名。

理由：v1 的 `to_dict()` / `motivation_state.json` 只认四标量，若 v2 另存一份四维，任何一处写入遗漏都会造成「旧 API 读到的值 ≠ 新 needs 的值」，而 AC-2 要求「旧四字段语义不变」。投影消除了这一类漂移（不变量 INV-1）。

## 2. `apply(event)` 纯函数签名

```python
def apply(
    state: MotivationStateV2,       # 只读入参，不得就地修改
    event: MotivationEvent,         # 单条事件信封（motivation_v2.schema.json#/definitions/event）
    ctx: ReducerContext,            # 见下
) -> ApplyResult: ...
```

```text
ReducerContext = {
    now: datetime(UTC),                  # 唯一时间源，禁止 apply 内部读系统时钟
    catalog: NeedsCatalog,               # needsCatalog.default（draft-v1）
    config: ReducerConfig,               # 见 §5
    tick: {applied: bool, elapsed_minutes: float},   # 显式 tick，不与事件隐式混合
    question_registry: Map[question_id → [need_id]], # episode 的 need_ids 来源（T6 归属）
    action_class_map: Map[tool_name → action_class], # action.result → need 通道映射
    evidence_resolver: (ref) -> bool,    # 证据可解析性判定（T3 事件存储查询接口）
    visual_trust: {registry_versions: set, public_keys: Map[key_id → ed25519_pubkey]},
}

ApplyResult = {
    state: MotivationStateV2,            # 新对象（不可变语义）
    applied: bool,
    outcome: "applied" | "ignored" | "rejected",
    changes: [{need_id, before, after, rule_key, event_id, rule_version, state_version}],
    notices: [str],                      # §5/§6/§7 中的 reason 词表
    error: str | null,                   # 稳定错误码（errors.md 词表）
}
```

纯度约束（可被单测直接断言）：

1. 无 I/O、无网络、无 wall clock、无随机、无全局可变状态；时间只来自 `ctx.now`。
2. 不修改 `state`（返回新对象）；同一 `(state, event, ctx)` 任意次调用，`ApplyResult` 逐位相同。
3. 一个 `apply` 只消化**一条**信封；批量 = 按 `seq` 升序 fold。`event_id` 幂等由 T3 事件存储先行短路，reducer 侧遇重复 `event_id` 返回 `outcome="ignored"` 且不递增 `state_version`。
4. `state_version` 仅在 `changes` 非空时 `+1`；`ignored` / `rejected` 不递增。

## 3. 权限矩阵：哪些 source 能改哪些 need

### 3.1 事件类型 → 可改面（硬边界）

| `event.type` | 可改 need | 明确禁止 |
|---|---|---|
| `observation.text` / `observation.asr` | **无** | 任何 need 直写；LLM 自述不得满足需要（FR-3）。只可作为 appraisal 的输入 |
| `observation.visual` | **无** | 视觉不得直写 need（AC-18：只改 appraisal 置信度/目标相关性） |
| `action.result`（`outcome=success`） | 按 `action_class_map` → 单通道 | 未映射 class → `ignored`，不得猜测 |
| `action.result`（`outcome=failure`） | 仅 `competence`（−0.02） | 不得把失败放大到其它维；`rejected`/`unknown` 不等于 `failure`（`outcome_not_applicable`） |
| `appraisal.created` | 仅 `belonging`（被回应/稳定互动）、`safety`（威胁/受阻↓ / 恢复↑），并驱动 episode | 不得改 `curiosity/social_need/creative_drive/fatigue/competence/autonomy` |
| `calibration.manual` | 全部 8 项 | 超 `manual_offset_max` 截断；`safety` 需 `confirmed_by_human=true` |
| `lifecycle` | **无** | 只写 `state_version` / `degraded` |
| `deletion.tombstone` | **无** | 只清 `evidence_refs`、标 `redacted`、递增 `deletion_epoch` |

### 3.2 need × source 矩阵（数值口径取自 `needs_catalog.md` draft-v1）

| need_id | `v1_time`（/h） | `action_success` | `action_failure` | `manual` | `appraisal` | `migration` |
|---|---|---|---|---|---|---|
| `curiosity` | +0.05 | `×(1−0.30)`（`info_ingestion`） | — | ±0.20/次，60s | — | 一次性 |
| `social_need` | +0.04 | `×(1−0.30)`（`social_interaction`） | — | ±0.20/次，60s | — | 一次性 |
| `creative_drive` | −0.02 | `+0.10`（`material`）/ `×(1−0.50)`（`creation`） | — | ±0.20/次，60s | — | 一次性 |
| `fatigue` | −0.10 | `+0.15`（`activity`）；`rest` 仅审计（见 §12 待裁决 5） | — | ±0.20/次，60s | — | 一次性 |
| `belonging` | +0.01（**仅有效互动缺失时**） | — | — | ±0.20/次，60s | 被回应/稳定互动 | 初值 |
| `competence` | 0（无自动增长） | `+0.05`（`competence`） | `−0.02` | ±0.20/次，30s | — | 初值 |
| `autonomy` | 0（无自动演化） | `+0.03`（`user_authorized_choice`） | —（被拒绝不扣减） | ±0.20/次，60s | — | 初值 |
| `safety` | 稳态回归 0.80，速率 0.02 | — | — | ±0.20/次，30s，**需人类确认** | 威胁/受阻↓、恢复↑ | 初值 |

`steer_mappable`：`fatigue=false`、`safety=false`，其余 `true`。reducer `**不写任何 STEER 字段**`；`steer_mappable` 只供 T8 仲裁读取（§12-2：按 catalog 默认执行、待人类覆核）。

### 3.3 tick 的权限

`tick` 是**唯一**允许「无事件改变 need」的路径，且必须由调用方在 `ctx.tick.applied=true` 时显式触发：

- 只按 §3.2 `v1_time` 列修改 `value`，`confidence` **保持原值不变**（`needs_catalog.md` 通用规则：时间演化的 confidence 不得伪装成识别概率）。
- `source` 写 `v1_time`，`updated_at = ctx.now`。
- `safety` 的 tick 走稳态回归：`v ← v + clamp(target − v, −rate·h, +rate·h)`，`target=0.80, rate=0.02/h`，不是 ±rate·h 的线性漂移。
- 同一 `apply` 中 tick 固定**先于**事件贡献执行（顺序写死，保证确定性）。

## 4. 数值规则（比例衰减 / 上下限 / 冷却 / 防饱和）

每个 need 在一次 `apply` 内的处理流水线（顺序固定）：

```text
1) 取 v0 = needs[n].value
2) tick（若 ctx.tick.applied）→ 得累计量 Δ_time（不受 §4.3 速率预算约束，按 §4.3 的 tick 分支处理）
3) 事件贡献：单次 apply 对同一 need **至多一条**贡献通道（由 §3.1 保证）
4) 比例通道：v = v * (1 − ratio)，ratio 先 clamp 到 [0, 0.99]
   加性通道：v = v + delta，delta 先 clamp 到该通道 catalog 界（success/failure/manual_offset_max）
5) 速率预算（§4.3）→ 可能截断并记 rate_limited
6) anti-windup（§4.4）→ 可能折半并记 anti_windup_applied
7) clamp 到 [min_value, max_value] = [0.02, 1.0]（§4.1/§4.2）
8) 若 clamp 生效且在上下限 → 记 floor_locked / saturated
```

### 4.1 比例衰减（0 侧不可达）

沿用 v1 语义（`state.py` 的 `_MAX_RATIO=0.99`）：比例式回落**永不直接清空**该维，幅度随剩余值递减；叠加正下限 0.02，「贴死 0 → 该维不再提供任何信号」的边界锁在任何写入路径上不可达。

### 4.2 上下限 0.02 ~ 1.0

- `min_value = 0.02`、`max_value = 1.0`，来自 `needsCatalog.default[].min_value/max_value`，**不得由业务代码硬编码**。
- `min_value` 必须严格小于 `max_value`（v1 已对 `motivation_min ≥ 0.99` 做收拢，v2 沿用）。
- 所有写入路径（构造 / 迁移 / tick / 反馈 / 校准 / 加载）都过同一 `clamp_need()`，无旁路。

### 4.3 变化速率（滚动 60s 窗口）

- 每 `(need_id, channel)` 维护 `[(ts, delta)]`，窗口 60s；预算 = `max_delta_per_min`（catalog 默认 0.20）。
- 超出剩余预算的贡献**截断**到剩余预算（不是整体丢弃），记 `rate_limited:{need_id}`；剩余预算 ≤ 0 时丢弃并记 `rate_limited_exhausted:{need_id}`。
- `channel=tick` 的预算是 `max_delta_per_min × elapsed_minutes`（时间演化不受 1 分钟预算钳制，否则 6 小时静置后只能涨 0.20）。

### 4.4 冷却

- `cooldown_s` 来自 catalog（`competence/safety` 30s，其余 60s）。
- 冷却内的同 `(need_id, channel)` 贡献被**丢弃并计数**（`cooldown_suppressed:{need_id}`，`outcome="ignored"`），不静默、不改值、不递增 `state_version`。

### 4.5 防饱和 / 防正反馈放大

- `saturated:{need_id}`：`v` 已 ≥ 0.98 且本节贡献为正 → 按剩余空间缩放后 clamp 到 1.0。
- `floor_locked:{need_id}`：`v` 已 ≤ 0.020 + ε 且贡献为负 → 停在 0.02。
- `anti_windup_applied:{need_id}`：同一 `(need_id, channel)` 同向贡献连续 > 8 次（`anti_windup_after_n=8`）后，`delta × 0.5`（`anti_windup_factor=0.5`）。这是对「长序列单向下压/上抬」的显式抑制，与 §4.3 速率预算互补：速率预算管**单位时间**，anti-windup 管**累计次数**。

### 4.6 `ReducerConfig`（本草案给出的默认值，冻结需人类确认）

```text
min_value=0.02, max_value=1.0, max_ratio=0.99,
anti_windup_after_n=8, anti_windup_factor=0.5,
episode_start_confidence_min=0.30,
episode_quiet_s=60, episode_end_s=180,
episode_decay_half_life_s=30,
rate_window_s=60,
visual_single_weight_max=0.20, visual_total_weight_max=0.30,
visual_half_life_s_max=30.0
```

## 5. episode 状态机

```text
                 appraisal.created (confidence ≥ 0.30, need 相关)
      (无 episode) ─────────────────────────────────► active
                                                        │  ▲
                     appraisal.created（同 episode）─────┘  │ 合并（按 confidence 加权）
                                                        │
     last_evidence_at + quiet_s(60s) 到期 ──────────────► decaying
                                                        │
     decay_started_at + end_s(180s) 到期 或 幅度触底 ────► ended（终态，不可复活）
```

| 迁移 | 触发 | 副作用 |
|---|---|---|
| `null → active` | `appraisal.created` 且 `confidence ≥ 0.30` 且 `question_registry[question_id]` 非空 | 新建 `episode_id`；`ended_at=null`；`evidence_refs ≥ 1` |
| `active → active` | 同 episode 的新 appraisal | 按 `confidence` 加权合并 `valence/arousal/certainty`；`updated_at` 刷新；`last_evidence_at` 刷新 |
| `active → decaying` | 无新证据且 `now − last_evidence_at ≥ 60s` | `decay_started_at = last_evidence_at + 60s`；`ended_at` **仍为 null** |
| `decaying → decaying` | 仍在衰减窗口 | 全场按 §5.1 衰减；`updated_at` 刷新 |
| `decaying → ended` | `now − decay_started_at ≥ 180s` 或 `|valence|<0.02 且 arousal<0.05` | 写 `ended_at`；`accepts_new_events=false`；移入 `episode_history` |
| `ended → *` | 任何事件 | **禁止**。新证据必须新建 `episode_id` 并记 `prev_episode_id`（lineage） |

### 5.1 衰减公式

`x(t) = x0 · 0.5^((t − decay_started_at) / episode_decay_half_life_s)`，`x ∈ {valence, arousal, control, certainty, confidence}`，`half_life=30s`。

`valence` 是 `[−1,1]` 有符号量，衰减保持符号、幅度乘因子（不跨零翻转）。

确定性约定（使向量可断言）：

- 衰减由 `ctx.now` 驱动，**与 `ctx.tick.applied` 解耦** —— 没有事件推进时间时也照样衰减。
- `episode_id` 由 `ctx.episode_id_seq` 单调派生为 `episode-{n}`，不使用 UUID/时间戳。
- 浮点断言一律用 `abs(actual − expected) ≤ 1e-9`，不得用 `==`（比例通道会累积 IEEE754 误差）。

### 5.2 episode 数值派生（draft）

`appraisalCreatedPayload` 只给 `probabilities`（如 `{positive, negative, neutral}`），不含 `valence/arousal/control/need_ids`，故 reducer 按**固定规则**派生：

```text
valence   = clamp(p_positive − p_negative, −1, 1)
arousal   = clamp(1 − p_neutral, 0, 1)          # 无 neutral 键时 = clamp(max(p) , 0, 1)
certainty = payload.confidence
confidence= payload.confidence
need_ids  = question_registry[payload.question_id]     # T6 归属；缺表则拒绝建 episode
control   = 0.5（占位默认值；来源引用 T6，见 §12-4）
```

`evidence_refs` **透传**信封的 `evidence_refs`，逐条经 `evidence_resolver` 校验，任一不可解析即 `rejected / evidence_unresolvable`，`state_version` 不变。

### 5.3 证据链与可解释性（TR-5.3 的最低要求）

- 每次 `changes` 非空必须产 `ledger` 条目：`{event_id, rule_version, rule_key, need_id|episode_id, before, after, confidence, state_version, ts}`。
- 「显著变化」判定：单次 `|Δneed| ≥ 0.05` 或 `|Δvalence| ≥ 0.10` 或 episode 状态迁移 —— 这些必须能沿 `event → appraisal → need/episode → state_version` 回溯到原始证据。
- 迟到保护：信封 `state_version < state.state_version` 的 appraisal 直接 `rejected / appraisal_state_version_stale`（AC-4「迟到结果不能覆盖更新的 state_version」）。

## 6. 视觉有界融合

### 6.1 七道闸（顺序固定，任一失败即不生效，fail-closed）

| # | 闸 | 失败 reason | 说明 |
|---|---|---|---|
| 1 | `effective_mode ∈ {observe, shadow, enabled}` 且 `visual_influence_enabled=true`；其中 `effective_mode = enabled && auto_start && (mode != "off")`，缺键 fail-closed（缺 `enabled` 视为未启用，见 `t8_arbitration.md` §2.2） | `visual_influence_disabled`；被求交压到 `off` 时记 `mode_forced_off`（`cause ∈ {enabled_false, auto_start_false}`） | `shadow` 下只算 `reported_weight`，`applied=0`（AC-6 出站零改变）；`enabled/auto_start=false` 时**连候选都不产生**，不得只记 `applied=0` 却继续采集 |
| 2 | `visual_status == "calibrated"` 且 `calibration_passed == true`，**且**服务端按 `t10a_vision_calibration.md` §5.1 的 **G1–G8 八条门槛全部为真**（2026-12-12 裁决「**视觉先校准**」） | `visual_not_calibrated`；逐门槛细分 reason 取 `t10a` §5.1 同名码（如 `visual_metric_below_threshold:{metric}` / `visual_fingerprint_mismatch:{field}`） | `calibration_passed` **只能由服务端置位**（T10a `resolve_calibration`），请求方自封视为伪造；**未校准 = 不融合、零增量**，本设计不存在"降权后仍融合"的中间档 |
| 3 | `calibration_registry_version` ∈ `visual_trust.registry_versions`（`fixture:` 前缀仅在 fixture 环境信任） | `visual_registry_untrusted` | 注册表版本必须是被信任的标定记录 |
| 4 | `registration_signature` 验签通过（ed25519，`key_id` 查公钥表）且 `signed_payload_sha256 == canonical_sha256(visual_evidence 归一化字段集)` | `visual_signature_missing` / `visual_signature_mismatch` / `visual_key_unknown` | 归一化：键排序、UTF-8、无空格分隔符、float32、`-0.0→0.0`、禁 NaN/Inf |
| 5 | `now < expires_at` | `visual_evidence_expired` | 相等视为过期；依赖可信时钟（§12 待裁决 3） |
| 6 | `0 < half_life_s ≤ 30`、`0 < visual_single_weight ≤ 0.20`、`0 < visual_total_weight ≤ 0.30` | `visual_weight_out_of_range:{field}` | **超限即拒绝，不静默截断**（§12 待裁决 6） |
| 7 | `visual_zero_epoch` 未在证据签发后递增 | `visual_zeroed` | 归零后所有旧证据与 in-flight 证据立即失效 |

另：`fixture=true` 或 `key_scope=test_only` 的证据在非 fixture 环境 → `production_trusted=false`、`applied=0`、`visual_fixture_not_trusted`（对齐 `mock/scenarios/vision.calibrated.json` 的 `production_validator_must_reject`）。

### 6.2 融合计算

```text
applied_total_weight = min(Σ w_i, 0.30)        # 逐条累加，超预算的那条及之后全部丢弃
applied_single_weight = max(w_i)               # 必须 ≤ 0.20
decay_i = 0.5^((now − issued_at_i) / half_life_s_i)
applied_delta = clamp(payload.fusion_delta, −1, 1) · applied_total_weight · decay
episode.confidence = clamp(confidence + applied_delta · (1 − confidence), 0, 1)
```

- `payload.fusion_delta` 是**未加权归一化信号** ∈[−1,1]（生产者给方向与强度，不含权重）；权重、TTL、签名全部由 reducer 施加，生产者无法自行放大。
- `applied_delta` 由构造恒落在 `[−0.30, 0.30]`。
- **作用面只有 `episode.confidence` 与 `target_relevance`**：`valence/arousal/control/certainty` 与 `needs[]`、`intent`、STEER **一律不变**（AC-18「只改 appraisal 置信度/目标相关性，不直接写系数」）。
- reducer 忽略生产者自填的 `payload.fusion_delta` 之外的任何权重复述；权重取自 `visual_evidence` 本身并重算，不采信生产者声明的 `applied_*`。

### 6.3 缺失 / 未校准：保持 unknown，零增量

- `visual_status ∈ {missing, unknown, uncalibrated}` → `payload.fusion_delta` 被 schema 强制为 `0`，reducer 再独立断言一次：`applied_delta = 0.0`。
- **未校准 = 整条视觉通道不产生增量（2026-12-12 裁决「先校准」）**：`uncalibrated` 与 `missing` 在融合侧**同权**——都不融合、都不产 appraisal、都不写中性。这与 `t6_jev_questions.md` §8.1 的图像题门槛同源：未校准图像题在该侧一律 `skip`，因此 reducer 侧永远不会收到"未校准但已作答"的 appraisal；若收到即按契约违约处理（`visual_not_calibrated`），不得补一条融合。
- `confidence` 保持 **`unknown`**（不写数值、不写 0.5、不写"中性"）；**不产生 `appraisal.created` 事件**（`appraisal_created_emitted=false`），`neutral_event_created=false`，`intent_created=false`。
- 只写审计：`visual_evidence_absent:{reason}`，`reason ∈ {image_decode_failed, handle_expired, tap_unsupported, not_provided, unknown}`。
- 可区分性硬要求（AC-18）：`missing` 与「有证据且评价为中性（`calibrated=true, fusion_delta=0`）」必须在状态与审计上可区分 —— 前者 `confidence=unknown` 且无 appraisal 事件，后者 `confidence` 有数值且产生 appraisal 事件。

### 6.4 归零

`zero_visual_influence()`：`visual_zero_epoch += 1`、`zeroed_at = now`、`applied_total_weight = 0`。此后同一证据再来 → 闸 7 拒绝（`visual_zeroed`）。用户重新显式开启时 `visual_enable_epoch += 1`，**不**复活旧证据。

## 7. 归零语义（`zero_control`）

「立即归零」= **撤销控制，不重置状态**：

| 动作 | 归零后 |
|---|---|
| `intent` / `binding` | `zero_epoch += 1`，T7/T8 据此拒绝所有旧 `intent_version` / `binding_id` |
| 出站影响 | `steer_force_null = true`（强制 `steer:null`），`prompt/tts/steer` 三开关不自动改写，由用户单独确认 |
| 视觉 | `visual_zero_epoch += 1`（§6.4） |
| `needs` / `focus` / `episode` | **不变**（若重置 needs 会直接破坏 AC-2「旧四字段语义不变」，且把用户校准一并抹掉） |
| `state_version` | `+1`（这是一次真实状态变更） |

## 8. v1 迁移映射

### 8.1 字段映射

| v1 (`motivation_state.json`) | v2 | 规则 |
|---|---|---|
| `curiosity` (float) | `needs.curiosity.value` | `clamp(v, 0.02, 1.0)`；`source="migration"`；`confidence=1.0`（本地真值，非识别概率，记 `confidence_basis="local_state"`） |
| `social_need` | `needs.social_need.value` | 同上 |
| `creative_drive` | `needs.creative_drive.value` | 同上 |
| `fatigue` | `needs.fatigue.value` | 同上。v1 默认 `0.0` 在 `__init__` 已被 `motivation_min=0.02` 收拢，故迁移后 `0.02` **不是语义变更** |
| `focus.topic` / `focus.level` | `focus` | `topic.strip()`；`level ∈[0,1]`；逐字段一致，不衰减 |
| — | `belonging/competence/autonomy/safety` | 取 catalog `initial_value`（0.20/0.20/0.20/0.80） |
| — | `state_version` | 迁移成功 = `1`；未初始化 = `0` |
| — | `migration = {from_schema:"v1", at, source_sha256}` | 幂等标记 |

`updated_at` 取源文件 mtime（RFC3339 UTC）。缺失字段按 v1 `load()` 的默认值补齐（`curiosity/social_need/creative_drive=0.20`、`fatigue=0.0→0.02`、`focus` 缺失 = 空焦点），并记 `v1_field_defaulted:{field}` / `v1_focus_absent` —— 与 v1 `load()` 逐字段等价。

### 8.2 存储双写

- `motivation_state.json`：**v1 兼容投影**，只写四标量 + `focus`，字节级可被 v1 `load()` 读取。
- `motivation_state_v2.json`：完整 v2 状态。
- v2 是唯一写者；写序为「先 v2、后 v1 投影」（两次原子写）。崩溃恢复**以 v2 为准**并补写投影（不变量 INV-6）。
- 迁移幂等：`migration != null` 时跳过迁移，不再读 v1 文件（即使 v1 文件仍在）。

## 9. 损坏文件隔离

| 情形 | 处置 |
|---|---|
| JSON 解析失败 / 顶层非对象 | 原文件**原样保留**（`sha256` 不变），拷贝为 `motivation_state_v2.corrupt-<ts>-<sha8>.json`，写 `motivation_state_v2.quarantine.json`（原因、原路径、sha、时间） |
| schema 校验失败 / 数值 NaN·Inf / 越界无法收拢 | 同上（`reason="schema_invalid"` / `"non_finite"`） |
| 个别 need 字段非法 | **整体按损坏处理**，不逐字段猜测合并 —— 避免静默混入半真半假的状态 |
| 启动后可运行状态 | catalog 默认值 + `degraded={flag:true, reason:"state_corrupt_quarantined"}`，并向人类报错（AC-2「损坏文件原样保留且报错」） |
| 迁移失败 | 不写任何文件，进入只读降级 `degraded_reason="migration_failed"` |

不覆盖、不删除、不"修复后继续"是硬约束：原文件是用户数据，不是可再生缓存。

## 10. 与 v1 的差异表

| 维度 | v1（`state.py`） | v2（本草案） | 兼容性 |
|---|---|---|---|
| 状态字段 | 四标量 | `needs[8]` + 四维**投影** | 旧四字段读取路径不变 |
| `to_dict()` | 四标量 | 四标量（同签名、同键） | 不变 |
| `focus` | `{topic, level}`，不自衰减 | 同 | 不变 |
| 时间演化 | 硬编码 0.05/0.04/−0.02/−0.10 | catalog 驱动，默认值相同 | 默认配置下**数值等价** |
| 比例系数 | 0.30/0.30/0.50/`.99` 上限 | catalog 驱动，默认值相同 | 等价 |
| 幅度 | `fatigue_bump=0.15`、`creative_bump=0.10` | catalog 驱动，默认值相同 | 等价 |
| 下限 | `motivation_min=0.02` | `min_value=0.02` | 等价 |
| 新增维度 | 无 | 4 维（belonging/competence/autonomy/safety） | 追加，不改旧维 |
| 冷却 / 速率 / anti-windup | 无 | 有（§4.3–4.5） | 默认参数下，常规单次行为**不触发**（Δ 均 < 0.20） |
| 幂等 | 无 `event_id` | `event_id` 幂等 + `state_version` | 追加 |
| 持久化 | `motivation_state.json` | 双文件（v2 真相 + v1 投影） | v1 文件格式不变 |
| 损坏处理 | 抛 `ValueError` | 隔离 + 降级 + 报错 | 强化（不静默） |
| 校准 | 无 | `calibration.manual`（±0.20、冷却、safety 需确认） | 追加 |

## 11. 不变量

- **INV-1**：`motivations[x] == needs[x].value` **逐位相等**（同一次读取，不做二次舍入）。
- **INV-2**：`0` 在任何写入路径（构造/迁移/tick/反馈/校准/加载）不可达；`0.02 ≤ value ≤ 1.0`。
- **INV-3**：`state_version` 单调不减；仅在有实体变更时 +1；同 `event_id` 重放不递增。
- **INV-4**：`apply` 是纯函数 —— 相同 `(state, event, ctx)` 逐位相同输出，且不修改入参。
- **INV-5**：视觉证据永不直接写 `needs` / STEER / `intent`；`applied_single_weight ≤ 0.20`、`applied_total_weight ≤ 0.30`、`half_life_s ≤ 30`。
- **INV-6**：`motivation_state_v2.json` 是唯一真相；`motivation_state.json` 是其派生投影，不得反向覆盖。
- **INV-7**：归零只撤销控制，不重置 `needs`/`focus`/`episode`。
- **INV-8**：`missing/unknown/uncalibrated` 视觉 ≠ 中性视觉；前者零增量且不产生 appraisal 事件。
- **INV-9**：损坏文件 `sha256` 不变、原路径不覆盖、有隔离副本、有 `degraded_reason`。
- **INV-10**：`observation.*` 对 `needs` 零增量（LLM 自述不能满足需要）。
- **INV-11**：`rejected` / `unknown` 的 `action.result` 不等同 `failure`，不产生负反馈。

## 12. 未闭合项（需人类裁决后才可进入 T5 实现）

| # | 事项 | 现状 | 影响 |
|---|---|---|---|
| 1 | **needs 初值是否需人类确认** | **已裁决（2026-12-12）：按 catalog 默认执行、待人类覆核**——`belonging=0.20 / competence=0.20 / autonomy=0.20 / safety=0.80` 与 `safety=0.80` 作为「安全基线」的语义分区，均**不阻塞实现**：首版按 `needs_catalog.md` 默认值落地，覆核若改动则视为 catalog 版本升级（`needs_catalog` 升版 + 迁移重算，不改本文件规则） | 迁移后默认状态、UI 展示口径、STEER 门控阈值（覆核后可改默认值，不影响规则结构） |
| 2 | **疲劳是否映射 STEER** | **已裁决（2026-12-12）：按 catalog 默认执行、待人类覆核**——`fatigue.steer_mappable=false`、`safety=false` 照默认执行，reducer 不产生任何 fatigue 方向（§3.2、`t4` §3.2 `blocked_needs`）。覆核若改判为 `true`，属**映射层新增规则**（重走 T4/T7 + `matrix_version` 升版），reducer 侧规则不变 | 若覆核改为可映射，需新增 fatigue→方向规则并重走 T4/T7；AC-7「三组 episode 产生不同 intent」判据不受影响 |
| 3 | **视觉签名密钥管理** | 首版 ed25519；公钥表存放位置（CX-O 本地 vs 独立 KMS）、轮换周期、吊销、fixture key 与生产 key 的物理隔离、`expires_at` 比较所依赖的可信时钟与偏差容忍度，**全部未定**。fixture 场景只用 `key_scope=test_only`（`production_trusted=false`） | §6.1 闸 4/5 无法实现到可验收；AC-18「签名/注册表校验」缺可执行口径 |
| 4 | **episode 的 `control` / `target_relevance` 来源** | **已裁决（2026-12-12）：来源引用 T6**——`control` 与 `target_relevance` 由 `t6_jev_questions.md` 侧产出（`goal_state` 促进/受阻 是 `target_relevance` 的自然来源；`control` 由 T6 一并给出口径），本文件 §5.2 的 `control=0.5` 仅为**占位默认值**，T6 落地后必须被替换；`need_ids` 继续走 `question_registry` | FR-4「控制感」的可解释性；**残留缺口**：`appraisalCreatedPayload` 目前无 `control`/`target_relevance` 字段（`t6` §12 D7），字段落地前 AC-3 证据链仍不完整——记为「T6 口径已定、载体待补」 |
| 5 | **`rest`（sleep）成功的疲劳反馈量** | catalog 只写「按既有规划反馈」，无数值（`success_feedback_ratio=null, success_feedback_delta=0.15` 是 `activity` 的）。本草案：`rest` 成功**不写 need**，只写审计，依赖时间衰减 | 休息行为在状态上「无因果」，可能被判定为假闭环 |
| 6 | **视觉超限：拒绝 vs 截断** | 本草案 fail-closed：`single>0.20` 或 `total>0.30` 即拒绝该证据（§6.1 闸 6）。**2026-12-12 「先校准」裁决不改变本条**：门槛顺序是先过闸 2（八条校准门槛）、再判权重上下限；未校准连闸 6 都到不了 | 决定 AC-18 的权重边界判据是「拒绝」还是「夹到界内」 |
| 7 | **置信度合成公式** | `confidence' = c + applied_delta·(1−c)` 是草案选择（有界、单调、永不超过 1）。未与「加权平均」「贝叶斯更新」做对抗 | 影响 AC-18 期望值与 UI 展示 |
| 8 | **`episode_decay_half_life_s=30` 与视觉半衰期同值** | 两者量纲相同但语义独立（情绪衰减 vs 视觉证据新鲜度）。草案取同值仅为默认收敛 | 若人类认为情绪应衰减更慢（如 120s），需改 `ReducerConfig` 与向量 `E02`/`E03` |

## 13. 与测试向量的对应

`t5_vectors.json` 共 36 条，分组：`migration`(5) / `permission`(8) / `bounds`(5) / `episode`(6) / `visual`(10) / `zero`(2)。每条向量的 `expected` 只断言列出的键，**未列出的 `needs` 必须逐位不变**（`assert_semantics` 见 JSON `meta`）。

---

## 14. 三段交接

### (1) 工程过程

1. 读取 `contracts/core/needs_catalog.md`、`motivation_v2_ext.schema.json`（`needsCatalog` / `episode` / `intent` / `visualEvidence` / `appraisalCreatedPayload` / `actionResultPayload` / `calibrationManualPayload`）、`motivation_v2.schema.json`（`need` / `episode` / `event`）、`motivation_v2_config.schema.json`。
2. 读取 `spec.md` FR-2/FR-3/FR-4/FR-7、AC-2/AC-3/AC-18 与 `tasks.md` T5 条目、`checklist.md` 相关行。
3. 只读核对 v1 语义：`c:\CX-O\CX-O-SERVER\server\autonomy\core\motivation\state.py`（四维、`_MAX_RATIO=0.99`、`motivation_min=0.02`、`tick`、五个 `record_*`、`set_focus`、`save/load`）。
4. 核对 mock 场景已定的形状：`vision.calibrated/missing/shadow`、`ext/episode.active|ended`、`runtime/vision_protocol.md`。
5. 过 s0401 写前闸门 → `ALLOWED`（工程交接锚点 · 仅新建）。
6. 产出本文件与 `t5_vectors.json`。

### (2) 交接状态

| 项 | 状态 |
|---|---|
| reducer 结构 / `apply` 签名 / 权限矩阵 / 数值规则 / episode 状态机 / 视觉融合 / 归零 / 迁移 / 损坏隔离 / 差异表 / 不变量 | **已闭合**（设计层，含草案默认值） |
| 确定性测试向量（36 条） | **已闭合**（向量本身） |
| T5 实现 | **未开始**（依赖 T3 事件存储与 `evidence_resolver`） |
| §12 八项裁决 | **部分闭合**：1 / 2 **已裁决**（按 catalog 默认执行、待人类覆核）、4 **已裁决**（来源引用 T6）；3 仍为硬阻塞（签名密钥管理）；5 / 6 / 7 / 8 为口径确认 |
| AC-2/AC-3/AC-18 的最终验收 | **当前不可判定**（需 T3 落地后跑 `t5_vectors.json`） |

### (3) 最终结果

- 产出物：`contracts/design/t5_reducer.md`（本文件）、`contracts/design/t5_vectors.json`（36 条确定性向量）。
- 验证结论：JSON 可 `json.load` 解析、36 条向量按 6 组分布、每条含 `input → expected` 摘要字段；数值期望均由 §4/§5.1/§6.2 公式手工复算。
- **未验证**：无实现代码，向量未被执行；视觉签名密钥托管仍无裁决；`safety`/`fatigue` 的 STEER 可映射性已按**默认执行 + 待覆核**处理（不再阻塞），episode `control`/`target_relevance` 已定"来源引用 T6"，但字段载体待 T6 落地——不得据此宣告 T5 完成。
- 回退锚点：本文件为新增文件，回退即删除该目录下两个文件，不影响任何既有契约与源码。

---

## 裁决同步记录（2026-12-12）

> 依据人类 2026-12-12 裁决（判定头双轨并行对照 / 视觉先校准 / `mode` 与 `enabled`+`auto_start` 求交 fail-closed）做的同步。仅改写"未决项 / 假设 / 依赖"表述，**未改**任何规则数值、36 条向量、schema、夹具与源码。

| # | 同步点 | 落点 | 旧表述 → 现行口径 |
|---|---|---|---|
| S1 | needs 初值 | §12-1、§14(2) | 「四个新初值未经人类确认；`safety` 是否单独分区未裁决」→「**按 catalog 默认执行、待人类覆核**；覆核改动 = catalog 升版 + 迁移重算，不阻塞 T5」 |
| S2 | 疲劳映射 | §12-2 | 「按 `false` 实现，若裁决改为可映射需新增规则」→「**按 catalog 默认执行、待人类覆核**；若改判 `steer_mappable=true`，属 T4/T7 的映射层新增（`matrix_version` 升版），reducer 规则不变」 |
| S3 | `control` / `target_relevance` 来源 | §12-4 | 「payload 无字段，`control=0.5` 占位，来源未定」→「**来源引用 T6**（`goal_state` → `target_relevance`；`control` 同由 T6 给口径）；`0.5` 降级为占位默认值；**载体缺失（`t6` §12 D7）仍登记为残留缺口**」 |
| S4 | 视觉门槛：先校准 | §6.1 闸 2、§6.3、§12-6 | 「`visual_status=calibrated` + `calibration_passed=true` 即可（自称即算）」→「**先校准**：须服务端按 `t10a` §5.1 **G1–G8 八条门槛全真**；未校准 = **不融合、零增量**，与 `t6` §8.1 图像题 `skip` 同源」 |
| S5 | 模式闸门求交 | §6.1 闸 1 | 「`mode ∈ {observe,shadow,enabled}` 直取配置」→「**`effective_mode = enabled && auto_start && mode`**，缺键 fail-closed；被压到 `off` 时连候选都不算，记 `mode_forced_off` + `cause`（`t8` §2.2）」 |
| S6 | 交接状态同步 | §14(2)、§14(3) | 「§12 1/2/3/4 全为硬阻塞」→「1/2/4 已裁决，仅 3（密钥管理）仍硬阻塞」 |

**本文件仍冲突/未决**（同步后保留）：

| 项 | 内容 | 性质 |
|---|---|---|
| §12-3 | 视觉签名公钥托管、轮换、吊销、可信时钟 | 未决（硬阻塞 §6.1 闸 4/5 可验收性） |
| §12-5/7/8 | `rest` 疲劳反馈量、置信度合成公式、episode 半衰期 | 未决（口径确认，不阻塞结构） |
| `control` 载体 | `appraisalCreatedPayload` 无 `control`/`target_relevance` 字段；T6 口径已定但字段需 s0601 | **冲突保留**：T5 侧按 T6 引用，但 payload 落地前 §5.2 的 `control` 仍是占位常量 |
| 视觉八门槛 × 本文件七道闸 | 闸 2 现在内含 T10a 的 G1–G8；本文件不复刻八条判据，只引用 | **引用型依赖**：T10a 门槛增删时须回改这里一句，否则两处口径漂移 |
