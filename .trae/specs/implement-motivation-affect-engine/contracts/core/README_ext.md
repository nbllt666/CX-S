# motivation_v2_ext 说明（draft-v1）

`motivation_v2_ext.schema.json` 是 `motivation_v2.schema.json` 的扩展定义集，只补齐 mock 场景当前无法校验的对象。公共定义（`nonEmptyId`/`timestamp`/`unitInterval`/`evidenceRef`/`event`/`need`/`bindingContext`）一律 `$ref` 主 schema，不重复声明；本文件不定义根 `oneOf`，使用方按 definition 名显式引用。所有对象 `additionalProperties=false`；时间 RFC3339 UTC；number 禁止 NaN/Infinity。

## 1. 新增定义（20）

| definition | 用途 | 关键约束 |
|---|---|---|
| `intent` | 方向意图 | `intent_id`/`intent_version`/`state_version`/`cxo_agent_id` 必填；`ttl_s`(≤30) 与 `expires_at` 至少其一；status=active/expired/superseded/rejected，superseded/rejected 必须给 reason |
| `directionSelection` / `directionChoice` | 方向选择 | mode=affect/needs/hybrid/none；none ⇒ directions 为空；dir_slot ≤15 |
| `visualEvidence` | 视觉证据 | visual_status 五态；`calibration_passed=true` ⇒ 注册表版本/评估版本/expires_at 必须存在；`fixture=true` ⇒ 注册表版本以 `fixture:` 开头；单权重≤0.2、总权重≤0.3、半衰期≤30s；`visual_single_weight ≤ visual_total_weight` 由阶梯 if-then 近似（见 §8.3）；**D-09 诊断字段**：可选 `latent_shape`（`n_rows`/`nx`/`ny`/`n_embd` ≥1 + `dtype=f32`，`additionalProperties=false`）与可选 `missing_reason`（`no_image`/`encode_failed`/`expired`/`handle_missing`）；`allOf` 双向收口——有 `missing_reason` ⇒ `visual_status ∈ {missing, unknown}`；`visual_status ∈ {observed, calibrated}` ⇒ 不得出现 `missing_reason`（用 `properties.missing_reason: false` 而非 `not()`） |
| `a10Attestation` / `a10Coverage` | A10 报告摘要 | candidate_execution_hash、report_sha256 为 64 hex；verdict=pass ⇒ coverage.mode=exact；spec_count≥1；`spec_count` 必须与 `candidate_ids` 数量一致（1..8 档位，见 §8.4）；`a10_status` 必填且与主 schema `precheckResult.candidates[].a10_status` 同词表，verdict→`a10_status` 映射由 `allOf` 强制（见 §7） |
| `steerAck` | 引擎回执 | applied/units/engine_request_id/binding_id 必填；`units` 上限 **64**（对齐 `cx_steer/compiler.py:MAX_UNITS`，见 §8.1）；units=0 或 degraded=true 必须声明降级原因；stream_started ⇒ t4_ms/t5_ms |
| `needsCatalog` / `needDescriptor` | 8 维 needs 目录 | 固定 8 项且 `need_id` 两两互异（`uniqueItems` + 逐值 `contains`，见 §8.2）；初值/上下限/演化/冷却/legacy 映射；definition 的 `default` 即 needs_catalog.md draft-v1 值；safety 必带 homeostasis |
| `observationTextPayload` / `observationAsrPayload` / `observationVisualPayload` | observation.* payload | text 或 visual_evidence 必填；视觉缺失/未知/未校准 ⇒ fusion_delta=0 |
| `actionResultPayload` | action.result payload | action_id+outcome；outcome 不由模型自报 |
| `appraisalCreatedPayload` | appraisal.created payload | source 四态；degraded ⇒ reason+probabilities_source |
| `calibrationManualPayload` | calibration.manual payload | need_id+before+after+冷却 |
| `lifecyclePayload` | lifecycle payload | `event`(started/stopped/degraded/recovered)+`component`+`state_version`+`ts` 必填；degraded ⇒ 必须给 `reason`；`reason` 可为 null |
| `deletionCounts` | 双仓删除计数 | `cxo`/`cx_s` 均为 ≥0 整数，口径同主 schema `deletionReceipt.cxo_deleted/cx_s_deleted`；只记条数不记内容 |
| `deletionTombstonePayload` | deletion.tombstone payload | `deletion_id`/`deletion_epoch`(≥1)/`scope`(agent/session/episode/export)/`redacted_counts`/`failed_counts`/`next_retry_at` 必填；`failed_counts` 任一侧非零 ⇒ `next_retry_at` 必须为时间串 |
| `eventPayload` | payload 判别联合 | 信封 `{type, payload}` + `oneOf`/`const type`，`type` 枚举覆盖 `event.type` 全部 8 类；裸事件按 `{type: event.type, payload: event.payload}` 投影后校验 |
| `effectiveMode` | 启停闸门求交结果 | 四键全必填且 `additionalProperties=false`：`effective_mode`/`configured_mode`（`off`/`observe`/`shadow`/`enabled`）、`cause`（`enabled_false`/`auto_start_false`/`mode_off`/`ok`）、`forced_off`；`allOf` 强制 `forced_off=true ⇒ effective_mode=off`、`cause=ok ⇒ forced_off=false`、`cause∈{enabled_false,auto_start_false} ⇒ forced_off=true ∧ effective_mode=off`、`cause=mode_off ⇒ forced_off=false ∧ effective_mode=off`。求交表 8 行见 `compatibility_matrix.md` §5，纯函数见 `design/t8_arbitration.md` §2.2 |

## 2. 17 个夹具校验结果（2026-12-12 修复后，jsonschema 4.26 + FormatChecker）

> ⚠️ **`FormatChecker` 在本环境不等于时间戳校验**：jsonschema 4.26.0 未注册 `date-time` 检查器（环境无 `rfc3339-validator`），
> 因此本文件 `timestamp` / `next_retry_at` 的 `format: date-time` 实际**不生效**，非法时间串不会被拒。
> RFC3339 由 `contracts/fixtures/_validator.py::check_timestamp()` 强制，方案与缺口见 `contracts/README_verify.md` §五。
> 本节 17/17 的结论只覆盖结构、必填、枚举、跨字段与跨文档 `$ref`，**不覆盖时间戳格式**。

**17/17 通过**（`matched=17 files=17 failures=0`）。映射（schema 列：`main` = `motivation_v2.schema.json`，`ext` = 本文件）：

> ⚠️ **可复现性边界（2026-12-12 16:42 复核）**：下表这组 17/17 仍来自一次性内联脚本，仓内**没有**单一落盘脚本复现它。当前落盘的覆盖面是：
> ①`mock/scenarios/ext/validate_ext_scenarios.py` → `files=15 indexed=15 matched=32 failures=0`（15 个 `ext/` 夹具全覆盖，含 7 条 payload 投影与 `needsCatalog.default` 深比较）；
> ②`fixtures/test_contract_drafts.py` → 覆盖 `intent`（过期/active 互斥）、`steerAck`（经 `issuedBinding.ack`）、payload 绑定（经 `event`）；
> ③主目录 `vision.shadow/missing/calibrated` 对 `visualEvidence`、`a10.ok/tampered` 对 `a10Attestation` 的落盘校验**已存在**，
> 由 `mock/scenarios/validate_scenarios.py` 的 `DEFINITION_CHECKS`（`(pointer, schema, definition)` 三元组）执行；
> 该脚本实测 `files=18 indexed=18 failures=0`（D-09 新增 `vision.missing_reason` 后由 17 增至 18）。**冻结清单 C39 已闭合**（原"`DEFINITION_CHECKS` 只登记 main 定义"的缺口已修）。


| 夹具 | 校验对象 → definition |
|---|---|
| `event.duplicate` / `event.gap` / `event.seq_conflict` | 内嵌事件 → `event`（main） |
| `appraisal.timeout` / `appraisal.invalid_json` | `input/question` → `jevQuestion`（main）；`expected/appraisal_event` → `event`（main） |
| `vision.shadow` / `vision.missing` / `vision.calibrated` / `vision.missing_reason` | `input/visual_evidence` → `visualEvidence`（ext）；`vision.missing_reason` 是 D-09 的夹具变体（`missing_reason=expired` + `latent_shape`） |
| `intent.expired` / `intent.state_stale` | `input/intent` → `intent`（ext） |
| `a10.ok` / `a10.tampered` | `input/report` → `a10Attestation`（ext）；`input/binding` → `issuedBinding`（main） |
| `steer.applied` | `input/binding` → `issuedBinding`（main）；`input/binding/ack` → `steerAck`（ext） |
| `steer.join_timeout` / `steer.bind_uncertain` | `input/binding` → `issuedBinding`（main） |
| `cx_s.unavailable` / `qwen4.unsupported` | 无内嵌契约对象（仅结构校验） |

反向对照 8 条全部被拒，证明校验非空转：视觉旧字段名（`handle`/`calibration_status`）、`calibration_passed=true` 缺注册表版本、
`fixture=true` 但注册表版本无 `fixture:` 前缀、`report_sha256` 68 位、`steerAck` 缺 `applied`、`steerAck` 带旧字段 `ack_state`、
`steerAck` `units=0` 未声明 `degraded`、`intent` 多出 `expired_by_ms`。

`needsCatalog.default` 自洽通过；原有 9 条扩展定义反向对照（intent 缺 agent/缺 ttl、version=0、ttl>30、coverage 非 exact、
needs 非 8 项、payload 缺 text 等）结论不变。

## 3. 本轮修复的夹具侧不匹配（schema 未改）

| 夹具 | 修复前 | 修复后 |
|---|---|---|
| `vision.shadow` / `vision.missing` / `vision.calibrated` / `vision.missing_reason` | 旧字段 `handle` / `calibration_status` / `image_sha256`；未定义的 `latent_shape` / `encoding_error` 塞在 `input` | 改为 `vision_handle` / `visual_status` / `content_sha256`；`encoding_error` 自由文本移入 `expected`（`decode_error`）；**D-09 起** `latent_shape` 与 `missing_reason` 已入契约（`visualEvidence` 可选字段），`vision.missing_reason` 夹具即按新字段落盘；`calibration_passed=true` 补 `calibration_registry_version`/`evaluation_set_version`/`expires_at`；`fixture=true` 时注册表与评估版本均以 `fixture:` 开头 |
| `intent.expired` | `input.intent` 含契约不接受的 `expired_by_ms`，且无 `status` | 删除 `expired_by_ms` 并移入 `expected`；补 `status="expired"`（该状态契约要求 `expires_at`，已具备） |
| `a10.ok` / `a10.tampered` | `report_sha256` 68 位（`b10…`）不是合法 sha256 | 修正为 64 位 hex；保留 `candidate_execution_hash` 并确认 `coverage.mode="exact"`；补 `attested_at` 与 `model_tag`/`engine`/`dir_registry_sha256`/`calib_sha256`/`a10_probe_set_sha256`/`evaluation_set_version` 占位；`a10.tampered.expected` 显式断言 `join_hash_equals_report_hash=false`、`join_hash_equals_candidate_execution_hash=false` |
| `steer.applied` | `ack` 只有 `engine_request_id`/`ack_state`/`received_at`，缺契约必填项 | `ack` 补 `applied`/`units`/`binding_id`/`engine_request_id` 与 `stream_started=true`/`t4_ms`/`t5_ms`；`ack_state`/`received_at` 移入 `expected` |

仍缺的可选占位：`a10Attestation.attested_at` 与 `model_tag`/`engine`/`dir_registry_sha256`/`calib_sha256` 已在 `a10.*` 给出占位值
（`test-model` / `test` / 64 位零串），不表示真实产物；`steerAck.t4_ms`/`t5_ms` 已在 `steer.applied` 给出示例值（2.0 / 3.0）。

## 4. 与主 schema 的冲突 / 边界

- 无字段级冲突：只 `$ref`，未改动主 schema 的既有定义；`a10_attestation_id`/`binding_id`/`intent_version` 与 `bindingCore` 命名对齐。
- 跨文档绑定**已落地**（不再是"只能由使用方显式引用"）：
  - `issuedBinding.ack` → 本文件 `steerAck`（`$ref`）。注意 `ack` 挂在**完整签发态**上，裸 `bindingCore` 用 `additionalProperties=false` 明确禁 `ack`（`steerAck` 自身必填 `binding_id`，只可能随签发态出现）。
  - `event.payload` → 按 `event.type` 分支 `$ref` 到本文件 **8 个** payload 定义（与 `eventPayload.oneOf` 同源，未复制定义）。
  - 因此本文件已成为主 schema 的 `$ref` 目标（main→ext 共 **9** 处：8 个 payload + `steerAck`），而本文件仍 `$ref` 主 schema 的 4 个公共定义（ext→main 4 处）。校验器**必须**同时挂载两份文档（见 §6「校验器要求」）。
- `event.type` 的 8 类 payload 现已全部在本文件定义（`lifecyclePayload`、`deletionTombstonePayload` 为本轮补齐），`eventPayload.oneOf` 与 `type` 枚举同为 8 项，**且主 schema 的 `event.allOf` 已对这 8 类全部做 `$ref` 绑定**（原"只绑前 6 类、`lifecycle`/`deletion.tombstone` 仍只做 `payload: object`"的说法已过期）。`eventPayload.description` 已同步更正为"全部 8 类 payload 均已反向绑定"（2026-12-12 修正，此前仍写"前 6 类已绑定"），描述与行为不再漂移。
- `need`（运行期单条状态）与 `needDescriptor`（目录元数据）是两层，字段不重叠。
- `visualEvidence` 的权重/半衰期上限与 `motivation_v2_config.schema.json`（0.2 / 0.3 / 30s）一致，未新增可放宽上限；该一致性不再只靠人工对照，由 `test_contract_drafts.py::test_visual_weight_limits_mirror_config` 逐值守护（见 §8.5）。

## 5. 待契约负责人裁决

以下为夹具修复过程中发现的**语义缺口**。夹具侧已按最小假设落地（不扩 schema、不改主 schema），但需要契约负责人裁决是否补字段或补约束：

1. ~~**视觉证据的诊断字段无契约位置**：`latent_shape`（潜在向量形状）、`encoding_error`（解码失败原因）在 `visualEvidence` 中未定义，本轮已从 `input` 移入 `expected`。~~ **已裁决并落地（D-09，2026-12-12）**：`visualEvidence` 新增可选 `latent_shape`（形状五键 + `dtype=f32`）与可选 `missing_reason`（四值枚举），诊断从"只能写在夹具 `expected` 的隐式契约"升格为可校验的机器可读载体；`encoding_error` 自由文本不入契约（缺失原因必须落在四值枚举内）。夹具变体见 `mock/scenarios/vision.missing_reason.json`，正反例见 `test_contract_drafts.py::test_visual_evidence_missing_reason_and_latent_shape`。
2. **`intent` 不记录过期时长**：`expired_by_ms` 不被接受，过期量只能由 `expires_at` 与当前时刻推导。若策略面/审计要求显式记录"过期多久"，需新增可选字段。
3. **引擎回执无绝对接收时刻**：`steerAck` 只有相对时刻 `t4_ms`/`t5_ms`，原夹具的 `received_at` 无契约位置（已移入 `expected`）。审计若需绝对时间戳，需新增可选 `received_at` 或明确由事件 `ts` 承载。
4. **`fixture=true` 与 `calibration_passed=true` 可共存**：契约只约束 `fixture ⇒ 注册表版本以 fixture: 开头`，未禁止"测试夹具被标记为已校准"。`vision.calibrated` 依赖 `expected.production_trusted=false` 与脚本硬断言兜底；是否在契约层加 `fixture=true ⇒ 生产信任必须拒绝`（或禁止 `calibration_passed=true`）待裁决。
5. **`steerAck` 降级分支无夹具**：`units=0 ⇒ degraded=true` 且 `degraded=true ⇒ 需 degraded_reason` 目前只由反向对照证明会拒绝，尚无正向降级场景夹具；是否需要新增 `steer.degraded` 场景待裁决。
6. **A10 版本指纹为占位值**：`dir_registry_sha256` / `calib_sha256` / `a10_probe_set_sha256` 用 64 位零串，`model_tag` / `engine` / `evaluation_set_version` 用 `test-model` / `test` / `test` 占位，`attested_at` 为固定时刻。是否要求夹具与真实 golden 产物一致（真值回填）待裁决。
7. **A10 join 期 hash 相等性不由契约表达**：`a10.tampered` 的"重算 hash ≠ 报告 hash"只能写在 `expected` 断言里，契约未定义 join 期重算结果的载体；若需机器校验，需在 A10 join 契约中补相应字段。
8. **tombstone 内容 hash 无契约位置**（本轮新增）：原 `payload.deletion_tombstone` 的 gap 说明列过 `tombstone_sha256`，但 `deletionTombstonePayload` 本轮只按"身份 + 聚合计数"建模，tombstone 身份由 `deletion_id + deletion_epoch` 承载。若审计要求"可对 tombstone 本身做完整性校验"，需新增可选 `tombstone_sha256`（64 hex）——已记录在夹具 `expected.removed_pending_field`。

## 6. 根 oneOf 分流与跨文档绑定验证（2026-12-12 修复后）

| 项 | 结论 |
|---|---|
| 根 `oneOf` 互斥 | **9 个分支**各自唯一命中（`precheckResponse` 加入后由 8 增至 9，见主 schema `oneOf` 与 `check_root_dispatch` 的 `branches=9`），且根分支**没有 `not()` 补丁**。互斥来自定义本身：裸上下文定义 `bindingCore` 用 `additionalProperties=false` 收口 9 个上下文字段，完整签发态多出 `binding_id`/`candidate_execution_hash`/`a10_attestation_id`/`expires_at`/`status` 五个字段即被拒；`bindingContext` 只是 `bindingCore` 的纯别名（仅 `allOf`），`precheckResult` 与二者在 `required` 集 + `additionalProperties=false` 上互斥 |
| `bindingContext.ack` | 已 `$ref` 到本文件 `steerAck`。只给 `engine_request_id` 的 ack、带旧字段 `ack_state` 的 ack 均被拒 |
| `event.payload` | 已按 `event.type` 分支 `$ref` 到本文件 **8 个** payload 定义（与 `eventPayload.oneOf` 同源，**未复制定义**）。`observation.visual` 缺 `visual_evidence`、`observation.text` 传 action 型 payload 均被拒 |
| `eventPayload` 联合覆盖 | `type` 枚举与 `oneOf` 同为 8 项，覆盖 `event.type` 全部取值；8 类 payload 样本对 8 个 payload 定义做交叉命中，结果为对角矩阵（各自只命中自身，零重叠）；每条投影实例在 `oneOf` 中唯一命中 1 个分支。`deletion.tombstone` 缺 `deletion_epoch`、`lifecycle` 型 payload 借 `observation.text` 的 type 均被拒 |
| 校验器要求 | main↔ext 互引后，**两份脚本都已改为双文档 `store`**：`fixtures/test_contract_drafts.py`（`DOCUMENTS = {main.$id, ext.$id}`）与 `mock/scenarios/validate_scenarios.py`（`STORE = {MAIN.$id, EXT.$id}`，并挂 `_forbid_remote` 禁止联网解析）。`validate_scenarios.py` 原样运行 `files=17 indexed=17 failures=0`，不再崩溃；`test_validate_scenarios_resolves_cross_document_refs_offline` 会 monkeypatch 断开 `resolve_remote`/`urlopen` 做回归 |
| 定义级余留 | `issuedBinding` 是**独立定义**（`additionalProperties=false` + 9 个上下文字段 + 5 个签发字段 + 可选 `ack`），draft-07 下无法在收口的同时 `allOf` 复用 `bindingCore` 属性表，故两处属性表靠 `test_issued_binding_reuses_binding_core_field_table` 做逐字段结构一致性守护。**完整绑定态不再"通过 `bindingContext`"**：多出的 5 个签发字段会被 `bindingCore` 拒绝，实测只命中 `issuedBinding` |

实测 `python contracts/fixtures/check_root_dispatch.py`（工作目录 `.trae/specs/implement-motivation-affect-engine`，2026-12-12 17:23 终态；`precheckResponse` 样例补齐后 `samples` 与 `branches` 同增到 9）：

```text
[INFO] root oneOf branches=9 samples=9
[INFO] PASS 根 9 个分支全部有样例覆盖（顺序与根 oneOf 一致）
[INFO] PASS event / episode / jevQuestion / jevResult / bindingContext / issuedBinding / precheckResult / deletionReceipt / precheckResponse：各唯一命中，根校验 0 error
[INFO] PASS 根 oneOf 无 not() 补丁（互斥来自 required 集 + additionalProperties=false）
[INFO] PASS 定义级 裸 context: 唯一命中 ['bindingCore', 'bindingContext']
[INFO] PASS 定义级 完整 binding: 唯一命中 ['issuedBinding']
[INFO] PASS 定义级 precheck: 唯一命中 ['precheckResult']
[INFO] PASS 定义级 precheckResponse: 唯一命中 ['precheckResponse']
[INFO] PASS 定义级 episode: 唯一命中 ['episode']
[INFO] failures=0 elapsed=168.6ms
```

`python -m pytest -q contracts/fixtures/test_contract_drafts.py` → **44 passed**（2026-12-12 18:58 复跑；含根分流、ack 绑定、payload 绑定、episode/precheckResult 最少必填、过期 intent 反向、定义级互斥、`bindingCore` 结构一致、双 store 禁联网、`a10_status` 词表一致、`effectiveMode` 求交表等。用例数随并行分支新增而持续增长，绝对值只对某一次运行有意义，判定以 `run_all_contracts.py` 的 `rc`/`overall` 为准）。
`validate_scenarios.py` 原样运行 → `files=17 indexed=17 failures=0`（双 store 已落地，不再出现 `_RefResolutionError`）；证明绑定未改变场景语义，只改解析器挂载。

`python contracts/mock/scenarios/ext/validate_ext_scenarios.py`（补齐两类 payload 后，2026-12-12 18:58 复跑）→ `files=15 indexed=15 matched=32 failures=0`；
反向对照由 8 条增至 11 条（新增 `eventPayload` 缺 `deletion_epoch`、`eventPayload` 判别不串型、`deletionTombstonePayload` 中 `deletion_epoch=0`）。
`python -m pytest -q contracts/fixtures/golden/test_gen_golden.py` → **57 passed**，golden 无回归。

## 7. A10 枚举统一（冻结清单 D-12 关闭）

**问题**：`precheckResult.candidates[].a10_status`（主 schema，`passed`/`unavailable`/`coverage_mismatch`）与 `a10Attestation.verdict`（本文件，`pass`/`fail`/`unavailable`/`coverage_mismatch`）两套词表：`passed` 与 `pass` 同义异名，且 precheck 侧没有 `fail`。

**选择**：采用**显式映射字段**，不把 `verdict` 改写成 precheck 词表。`a10Attestation.a10_status` 为必填，枚举与主 schema 完全同字面，`verdict→a10_status` 由 `allOf`/`if-then` 强制：

| `verdict` | `a10_status` | 理由 |
|---|---|---|
| `pass` | `passed` | 唯一"可注入"态 |
| `fail` | `unavailable` | 探针未通过 = 该候选没有可用证明；主 schema 无 `fail` 值，二者都不可注入，区分留在 `verdict` |
| `unavailable` | `unavailable` | 无报告 / 报告不可读 |
| `coverage_mismatch` | `coverage_mismatch` | 同名直传 |

**为何不选"把 verdict 改成三值词表"**：

1. **自述与判定不可混同**：`verdict` 是 A10 报告的自述结论，`a10_status` 是消费方对 precheck 词表的结论。合并后报告可自称 `passed` 直接变成注入依据，与本契约"结果不得由模型/报告自报"（`actionResultPayload.outcome`、`appraisalCreatedPayload` 同口径）冲突。
2. **`fail` 不可删**：主 schema 禁止改动，precheck 词表只有三值；若把 `verdict` 也压成三值，则等于删掉"A10 报告判定候选未通过"的表达能力，且"未通过"与"无报告"在报告层再也无法区分——这是不可逆的信息损失。
3. **映射可机器校验**：映射不做口头约定，由 `allOf` 落在 schema 里；`ext` 的 `a10_status` 与主 schema 枚举逐字相同，任何一处改词表都会因 `test_contract_drafts.py::test_a10_attestation_status_uses_precheck_vocabulary` 的相等断言立即失败。

**夹具同步**：`a10.ok` / `a10.tampered` 的 `input.report` 补 `a10_status="passed"`；`precheck.a10_unavailable` 的 `expected` 由记录缺口（`..._gap`）改为记录收敛（`a10_status_vs_attestation_verdict`）；`precheck.*` 自身只带 `a10_status`，词表未变，无需改值。

## 8. 契约硬冲突修复（GN-004 预审 F-01/F-12/F-13/F-14/F-18）

本轮只改本文件与 `fixtures/test_contract_drafts.py`，**未动主 schema、未动 `public/`、未动源码**；无夹具需要改值（既有 17 + 14 个夹具全部仍通过）。

| 编号 | 修复前 | 修复后 |
|---|---|---|
| F-01 / D-13 | `steerAck.units` 上限 16，而 `cx_steer/compiler.py:38` `MAX_UNITS = 64`；引擎合法回执（如 20/64 unit）会被契约判非法 | 上限改为 64，并在 description 写明"unit ≠ 方向槽（槽位仍 ≤15/16）"；测试断言 `契约上限 == compiler.MAX_UNITS` |
| F-12 | `needsCatalog.needs` 只固定 8 项，8 项可全填同一 `need_id` | `uniqueItems: true` + 8 条 `contains`（每个枚举值至少出现一次）；`minItems=maxItems=8` 下按鸽巢原理等价于"每个 `need_id` 恰好一次" |
| F-13 | `visual_single_weight` 与 `visual_total_weight` 各自独立上限，可出现 single=0.2 而 total=0.05 | 增 4 档 if-then 阶梯（阈值 0.05/0.10/0.15/0.20，粒度 0.05）；精确比较由 T7 运行时校验并在 description 声明 |
| F-14 | `a10Coverage.spec_count` 与 `candidate_ids` 长度可任意不一致 | 增 `allOf` 档位：`spec_count=1` ⇒ `candidate_ids` maxItems 1（兼容既有不带该字段的夹具）；`spec_count=2..8` ⇒ 必填且长度恰为该值；>8 与档位间精确核对归 T7 |
| F-18 | 视觉三档上限在 `visualEvidence` 与 `motivation_v2_config.schema.json` 各写一遍，可单侧漂移 | 新增逐值相等断言（`maximum` 与 `default` 双向），任一侧放宽即失败 |

**理由与边界**：draft-07 不能表达跨字段大小比较与计数相等，F-13/F-14 只能落"有限档位"；档位是**下界约束**（宁可拒绝已知越界，不假装完整），缺口由 T7 运行时校验补齐，且已在两处 description 与本表显式登记，不得当作"schema 已表达"。

**新增测试（均在 `contracts/fixtures/test_contract_drafts.py`）与反向样例清单**：

| 测试 | 反向样例（必须被拒） |
|---|---|
| `test_steer_ack_units_bound_matches_compiler_max_units` | `units=65`、`units=78`；正向 `units=0/20/64`（0 需显式 `degraded`） |
| `test_needs_catalog_rejects_duplicate_need_ids` | 8 项全 `curiosity`（每项 `cooldown_s` 不同，先证不是被 `uniqueItems` 顺手拒）；用第二条 `curiosity` 顶掉 `safety`（缺值但不重复对象） |
| `test_visual_single_weight_must_not_exceed_total` | `0.2/0.05`、`0.15/0.1`、`0.2/0.15`；正向 `0.125/0.25`、`0.2/0.2` |
| `test_a10_coverage_spec_count_matches_candidate_ids` | `1/2 项`、`2/1 项`、`3/2 项`、`2/无 candidate_ids`、`8/7 项`；正向 `1/无`、`1/1`、`2/2`、`8/8` |
| `test_visual_weight_limits_mirror_config` | 无反向样例（结构断言）；覆盖 `visual_single_weight`/`visual_total_weight`/`half_life_s` 三档的 `maximum` 与 `default` |

**验证证据（2026-12-12 18:58，`contracts/run_all_contracts.py`）**：`overall=PASS steps=8 failed=0`——pytest_contract_drafts `passed=44`、pytest_golden `passed=57`、pytest_bench `passed=14`、check_root_dispatch `branches=9`、validate_scenarios `files=17 PASS行=30 failures=0`、validate_ext_scenarios `files=15 matched=32 failures=0`、validate_runtime_fixtures `files=3 failures=0`、gen_golden_check `failures=0`。夹具未改值，既有 17 + 15 个夹具结论不变。
