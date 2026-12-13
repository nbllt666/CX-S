# 契约落点与主权登记（LANDING，draft-v1）

> 本文件回答两个问题：**每个契约定义归哪个仓、要落到哪、谁有权改**，以及 **`need` / `episode` 的运行期主权在谁手里**。
> 它是 `contracts/` 草案搬进任一仓 `public/` 之前的**唯一前置索引**，不产生契约效力：
> 落盘仍需 GN-004 契约审查 + `HUMAN-CONTRACT-FREEZE [V]` + s0601 影响面 + s0401 写前登记。

## 0. 硬规则：无 LANDING 不得写 public

```text
任何把 contracts/ 草案搬进 CX-S 或 CX-O 的 public/ 的动作，必须满足三条全部为真，缺一即禁止：
  ① 该定义/资产在本文件中有登记行（未登记 = 禁止落盘，不是"事后补登"）；
  ② 该行的"迁移方式"列所列前置（GN-004 → [V] → s0601 → s0401）已完成并留痕；
  ③ 落盘后回填本行"是否落盘"列，并更新对应仓的 BASELINE / CHANGELOG。
```

理由：`public/` 是契约的物理载体，不是代码库的可变部分（rules-0 §四-10）。当前 `contracts/` 是 **spec 目录下的工作草案**，
`c:\CX-S\public` 与 `c:\CX-O\public` 均未落任何 motivation_v2 文件——**零落盘是本文件的初始事实基线**。

### 0.1 迁移方式代号

| 代号 | 含义 |
|---|---|
| `M1 两仓同批复本` | 同一字节文件同批落两仓（通常 `public/schema/`），落盘后做 SHA256 相等断言 + 两仓各自 BASELINE 更新；两仓字节不一致 = 不合规 |
| `M2 CX-O 先行` | 先落 CX-O（`public/schema/` + A1~A3 代码 + `CHANGELOG` MINOR）；CX-S 只落"只读复本"用于出入站校验，或完全不落 |
| `M3 CX-S 先行` | 先落 CX-S（`public/schema/` / `public/config_template/` / `public/interface_stub/<module>/`）；CX-O 只落只读复本 |
| `M4 不落 public` | 草案文档 / 基准包 / 工具 / 夹具，留在 spec 目录；不进 public、不进 BASELINE |

### 0.2 列语义

- **归属仓**：该定义的**运行期真相**由谁生产/持久化。`两仓复本` = 两仓都必须持有同一字节的契约文件，且**没有单一生产方**（纯类型原语或双仓对等聚合）。
- **目标 public 落点路径**：以 `#/definitions/<name>` 指针给出，避免"文件搬了、定义位置说不清"。
- **是否落盘（运行期数据）**：该定义对应的**业务数据**是否在该仓落盘（库表/JSONL/文件）。"否"不等于"契约文件不落"，契约文件落点见上一列。
- **谁可改**：`public/` 下一律为项目负责人（人类）+ 契约变更流程；LLM 不得直接编辑 `public/`。

---

## 1. 主权裁决（F-05 的歧义收敛）

### 1.1 `need`：CX-O 是真相，CX-S 只是传输视图

| 项 | 裁决 |
|---|---|
| 运行期真相 | **CX-O**（T5 的 needs 目录与演化：比例衰减、上下限、冷却、防饱和、真实成功/失败反馈） |
| CX-S 的角色 | **传输视图**：`need` 只作为单次请求内的只读输入（出站校验/日志上下文） |
| CX-S 是否落盘 | **否**：不建表、不建 JSONL、不写状态快照、不做跨请求缓存 |
| 判定依据 | `needsCatalog` 的定义描述明确"不是运行期 need 状态"；`need` 必填 `updated_at`/`source`/`confidence` 是 reducer 的产出形状；tasks §2 文件所有权表里 CX-S 侧只有 `cx_steer/affect.py`（纯逻辑）与 `cx_serve/affect.py`（传输），**没有任何 motivation 状态库** |
| 违例判据 | CX-S 出现 `needs` 表 / `needs.jsonl` / 跨请求 `need` 缓存 → 直接判契约不合规 |
| 变更方式 | 将来若确需 CX-S 缓存，必须先改本文件 §1.1 并走 s0601，不得在执行中顺手加 |

### 1.2 `episode`：真相在 CX-O

- `episode` 由 T5 的 appraisal→episode reducer 产出并有 `status=active/decaying/ended` 生命周期与 `evidence_refs` 证据链。
- CX-S **不持有** episode 状态；`bench/bench_inputs.json` 里的 `workload.episode` 是**基准输入样本**，不是 CX-S 的状态存储。
- CX-S 只在单次请求内读取 episode 快照做映射（等价于 `need` 的传输视图口径：不落盘）。

### 1.3 `bench/`：归属 CX-O 消费，寄宿 CX-S 仓

- 被测对象是 **CX-O 侧本地 reducer + 最终仲裁**（NFR-2 / AC-16：1 agent / 8 needs / 16 事件 / 4 候选，P95 ≤ 20ms），因此基准包的**归属是 CX-O**。
- 文件**寄宿**在 CX-S 的 spec 目录（`contracts/bench/`），原因是本 change-id 在 CX-S 侧执行；不得据此认为它是 CX-S 交付物。
- 落盘口径：`M4`（留在 spec 目录）。CX-S 生产代码**不得 import** `bench_policy.py`；CX-O 接入真实实现时通过 `--impl module:function` 传入自己的坐标。

### 1.4 `mock/provider.py`：归属 CX-O 消费，寄宿 CX-S 仓

- `provider.SCENARIOS` 的 7 个场景（`jev.*`、`binding.precheck`、`binding.tool_round`、`deletion.deleted`、`deletion.partial`）是 **CX-O 侧替身**（EventStore / AffectPolicy / 删除状态机）。
- 归属 `CX-O` 消费，寄宿 CX-S 仓；场景数据本身是**两仓对等**的（两仓并行开发都读同一批夹具，见 `mock/scenarios/`）。
- 落盘口径：冻结后按 rules-3 §四 转为 `public/pre_generated_mock/motivation_v2/`（CX-O 已有该目录，CX-S 需新建该目录）。

---

## 2. 定义级落点表（38 条）

> `main` = `motivation_v2.schema.json`（15 个 definition）；`ext` = `motivation_v2_ext.schema.json`（22 个 definition）；
> `cx_o` = `cx_o_autonomy_motivation_v2.schema.json`（1 个 definition）。合计 **38**。
>
> **本表必须与 schema 定义集同步**：并行分支新增/删除 definition 时，必须**同批**在本表加/删行；
> 未登记的定义按 §0 硬规则 ① 视为**禁止落盘**。当前差集为空（已用脚本比对三份 schema 的全部 definition 名）。

### 2.1 公共原语（4）——两仓复本，无运行期真相

| 定义 | 归属仓 | 目标 public 落点路径 | 是否落盘 | 谁可改 | 迁移方式 |
|---|---|---|---|---|---|
| `nonEmptyId` | 两仓复本 | CX-S/CX-O `public/schema/motivation_v2.schema.json#/definitions/nonEmptyId` | 否（纯类型原语） | 两仓项目负责人 | M1 |
| `timestamp` | 两仓复本 | CX-S/CX-O `public/schema/motivation_v2.schema.json#/definitions/timestamp` | 否 | 两仓项目负责人 | M1（生效依赖 `fixtures/_validator.check_timestamp`，见 README_verify §五） |
| `unitInterval` | 两仓复本 | CX-S/CX-O `public/schema/motivation_v2.schema.json#/definitions/unitInterval` | 否 | 两仓项目负责人 | M1 |
| `evidenceRef` | 两仓复本 | CX-S/CX-O `public/schema/motivation_v2.schema.json#/definitions/evidenceRef` | 否（引用别处的数据，自身不落盘） | 两仓项目负责人 | M1 |

### 2.2 CX-O 真相（11）——CX-S 只读复本，**不建表、不落盘**

| 定义 | 归属仓 | 目标 public 落点路径 | 是否落盘 | 谁可改 | 迁移方式 |
|---|---|---|---|---|---|
| `event` | **CX-O** | CX-O `public/schema/motivation_v2.schema.json#/definitions/event`；CX-S 同路径落**只读复本**（出入站校验用） | CX-O **是**（T3 唯一 `record_event` 入口，事件库 + tombstone）；CX-S **否** | CX-O 负责人 | M2 |
| `need` | **CX-O** | CX-O 同上复本；**CX-S 不落 public 副本、不建表、不落盘**（见 §1.1） | CX-O **是**（need 状态）；CX-S **否** | CX-O 负责人 | M2 + §1.1 裁决 |
| `episode` | **CX-O** | CX-O 同上复本；CX-S 只读复本 | CX-O **是**（episode 生命周期）；CX-S **否** | CX-O 负责人 | M2 + §1.2 裁决 |
| `jevQuestion` | **CX-O**（T6 构造） | CX-O 同上复本；CX-S 只读复本 | 否（进程内请求体） | CX-O 负责人 | M2 |
| `intent` | **CX-O**（T8 最终仲裁） | CX-O `public/schema/motivation_v2_ext.schema.json#/definitions/intent`；CX-S 只读复本 | CX-O **是**（intent lineage 与 `intent_version` 单调）；CX-S 否（只读校验过期/版本陈旧） | CX-O 负责人 | M2 |
| `directionChoice` | **CX-O** | CX-O `...#/definitions/directionChoice` | 否（仲裁候选） | CX-O 负责人 | M2（`dir_slot` 取 0..255（256 槽，旧 16 兼容），沿用 CX-S 既有槽位约束，不得在 CX-O 另定） |
| `directionSelection` | **CX-O** | CX-O `...#/definitions/directionSelection` | 否（仲裁结果） | CX-O 负责人 | M2 |
| `needsCatalog` | **CX-O**（T5 目录） | CX-O `...#/definitions/needsCatalog` | CX-O 是（初值/上下限/演化参数）；CX-S 否 | CX-O 负责人 | M2 |
| `needDescriptor` | **CX-O** | CX-O `...#/definitions/needDescriptor` | 否（目录元数据，装进 needsCatalog） | CX-O 负责人 | M2 |
| `deletionCounts` | **CX-O** | CX-O `...#/definitions/deletionCounts` | CX-O 是（删除聚合计数，只记条数） | CX-O 负责人 | M2 |
| `effectiveMode` | **CX-O**（启停闸门求交的唯一计算方） | CX-O `public/schema/motivation_v2_ext.schema.json#/definitions/effectiveMode`；CX-S 只读复本 | 否（求交结果作为 `AffectPolicy.arbitrate` 入参传递，不落盘） | CX-O 负责人 | M2（求交表 8 行见 `compatibility_matrix.md` §5；`t8_arbitration.md` §2.2 的 `resolve_effective_mode` 必须返回同形状三元组，禁止 CX-S 侧用 `mode` 原文重算） |

### 2.3 CX-S 真相（7）——CX-O 只读复本

| 定义 | 归属仓 | 目标 public 落点路径 | 是否落盘 | 谁可改 | 迁移方式 |
|---|---|---|---|---|---|
| `jevResult` | **CX-S**（T9 35B 判定运行时产出） | CX-S `public/schema/motivation_v2.schema.json#/definitions/jevResult`；CX-O 只读复本 | CX-S 否（进程内返回；存证由 CX-O 的 `appraisal.created` 事件承载）；CX-O 随事件落盘 | CX-S 负责人 | M3 |
| `issuedBinding` | **CX-S**（T7 唯一签发方） | CX-S `...#/definitions/issuedBinding`；CX-O 只读复本 | CX-S 是（请求缓存，TTL 由 `request_cache_ttl_s` 控制）；CX-O 随绑定记录/审计 | CX-S 负责人 | M3 |
| `precheckResult` | **CX-S**（T7 precheck 服务） | CX-S `...#/definitions/precheckResult` | 否（`precheckResponse.precheck` 的内联结果，**本身不是 HTTP 响应体**；对外响应一律为 `precheckResponse` 信封） | CX-S 负责人 | M3 |
| `precheckResponse` | **CX-S**（T7 precheck 服务响应信封） | CX-S `...#/definitions/precheckResponse` | 否（HTTP 响应体；`precheck` 内联 `precheckResult`，`bindings` 为初始 `issuedBinding` 列表） | CX-S 负责人 | M3（2026-12-12 由并行分支新增，本表已同批补登） |
| `visualEvidence` | **CX-S**（T10 编码 + 服务端校准校验） | CX-S `public/schema/motivation_v2_ext.schema.json#/definitions/visualEvidence` | CX-S 是（受控临时文件 + 审计；`visual_latent_retention_h`）；CX-O 随事件 | CX-S 负责人 | M3（CX-O 侧 T5 只做晚融合消费，不产该定义） |
| `a10Attestation` | **CX-S**（T4/T7 A10 报告与 join） | CX-S `...#/definitions/a10Attestation` | CX-S 是（A10 报告与 join 结果） | CX-S 负责人 | M3 |
| `a10Coverage` | **CX-S** | CX-S `...#/definitions/a10Coverage` | 否（内嵌于 a10Attestation） | CX-S 负责人 | M3 |

### 2.4 两仓复本（16）——同字节文件，生产方按语义分

| 定义 | 归属仓 | 目标 public 落点路径 | 是否落盘 | 谁可改 | 迁移方式 |
|---|---|---|---|---|---|
| `bindingCore` | 两仓复本 | CX-S/CX-O `public/schema/motivation_v2.schema.json#/definitions/bindingCore` | 否（裸 9 字段上下文） | 两仓项目负责人 | M1 |
| `bindingContext` | 两仓复本 | CX-S/CX-O `...#/definitions/bindingContext` | 否（`bindingCore` 的等价别名） | 两仓项目负责人 | M1 |
| `steerAck` | 两仓复本（生产方 CX-S 引擎回执） | CX-S/CX-O `public/schema/motivation_v2_ext.schema.json#/definitions/steerAck` | CX-S 是（引擎回执审计）；CX-O 随 agent 状态 | CX-S 负责人（CX-O 只读复本） | M1（回执形状两仓必须一致，否则 `issuedBinding.ack` 一侧解析失败） |
| `deletionReceipt` | 两仓复本（CX-O 主导聚合，T15） | CX-S/CX-O `public/schema/motivation_v2.schema.json#/definitions/deletionReceipt` | 两仓都是（各持一侧回执；聚合状态在 CX-O） | 两仓项目负责人 | M1 |
| `deletionTombstonePayload` | 两仓复本（生产方 CX-O tombstone 写入） | CX-S/CX-O `...#/definitions/deletionTombstonePayload` | CX-O 是（tombstone + `deletion_epoch`）；CX-S 随事件回执 | CX-O 负责人 | M1 |
| `eventPayload` | 两仓复本 | CX-S/CX-O `...#/definitions/eventPayload` | 否（判别联合，不独立落盘） | 两仓项目负责人 | M1 |
| `observationTextPayload` | 两仓复本（生产方 CX-S） | CX-S/CX-O `...#/definitions/observationTextPayload` | 随 `event` 落 CX-O | 两仓项目负责人 | M1 |
| `observationAsrPayload` | 两仓复本（生产方 CX-S） | CX-S/CX-O `...#/definitions/observationAsrPayload` | 随 `event` 落 CX-O | 两仓项目负责人 | M1 |
| `observationVisualPayload` | 两仓复本（生产方 CX-S） | CX-S/CX-O `...#/definitions/observationVisualPayload` | 随 `event` 落 CX-O | 两仓项目负责人 | M1 |
| `actionResultPayload` | 两仓复本（生产方 CX-O） | CX-S/CX-O `...#/definitions/actionResultPayload` | 随 `event` 落 CX-O | 两仓项目负责人 | M1 |
| `appraisalCreatedPayload` | 两仓复本（生产方 CX-O） | CX-S/CX-O `...#/definitions/appraisalCreatedPayload` | 随 `event` 落 CX-O | 两仓项目负责人 | M1 |
| `calibrationManualPayload` | 两仓复本（生产方 CX-O） | CX-S/CX-O `...#/definitions/calibrationManualPayload` | 随 `event` 落 CX-O | 两仓项目负责人 | M1 |
| `feedbackPayload` | 两仓复本（生产方 CX-O，AC-3 P3 载体） | CX-S/CX-O `...#/definitions/feedbackPayload` | 随 `event` 落 CX-O | 两仓项目负责人 | M1（2026-12-13 新增，人类已批准 ASK-31） |
| `calibrationAffectPayload` | 两仓复本（生产方 CX-O，AC-3 P4 载体） | CX-S/CX-O `...#/definitions/calibrationAffectPayload` | 随 `event` 落 CX-O | 两仓项目负责人 | M1（2026-12-13 新增，人类已批准 ASK-31） |
| `lifecyclePayload` | 两仓复本（两仓都有组件） | CX-S/CX-O `...#/definitions/lifecyclePayload` | 随 `event` 落 CX-O | 两仓项目负责人 | M1 |
| `needOverride` | **CX-O 独占** | CX-O `public/schema/autonomy_config.schema.json#/properties/autonomy/properties/motivation_v2/properties/needs_overrides`（草案文件不单独落 public，按 README_cx_o §3 A1 展开） | 否（配置覆盖项，缺省即沿用目录初值） | CX-O 负责人 | M2（必须与 A2/A3 同批，否则 `test_sections_mirror_engine_config_fields` 失败） |

---

## 3. 非定义资产落点表（39 条）

| 资产 | 归属仓 | 目标 public 落点路径 | 是否落盘 | 谁可改 | 迁移方式 |
|---|---|---|---|---|---|
| `motivation_v2.schema.json`（容器） | 两仓复本 | CX-S/CX-O `public/schema/motivation_v2.schema.json` | 是（契约文件） | 两仓项目负责人 | M1 |
| `motivation_v2_ext.schema.json`（容器） | 两仓复本 | CX-S/CX-O `public/schema/motivation_v2_ext.schema.json` | 是（契约文件） | 两仓项目负责人 | M1 |
| `motivation_v2_config.schema.json` | **CX-S 独占** | CX-S `public/config_template/motivation_v2_config.schema.json`（rules-3 §3.2 配置契约落点） | 是 | CX-S 负责人 | M3；`$id` 已于 2026-12-12 补齐（见 §5.1），落盘时**不得删除** |
| `cx_o_autonomy_motivation_v2.schema.json` | **CX-O 独占** | 草案不单独落 public；按 README_cx_o §3 A1 **展开为字面值**写进 CX-O `public/schema/autonomy_config.schema.json` | 是（作为父 schema 的子节） | CX-O 负责人 | M2（A1+A5 同批；A2/A3 同批） |
| `motivation_v2.pyi` | **CX-S 独占** | 建议按既有目录约定拆到 CX-S `public/interface_stub/cx_steer/{affect,a10,types}.pyi` + `public/interface_stub/cx_serve/decision_runtime.pyi`；草案单文件本身不落 public | 是（拆后） | CX-S 负责人 | M3（拆分需人类确认文件名，属冻结动作） |
| `cx_o_interface_stub.pyi` | **CX-O 独占** | CX-O `public/interface_stub/cxo_motivation_v2.pyi` | 是 | CX-O 负责人 | M2 |
| `core/errors.md` | 两仓复本（文档） | 文档不落 public（M4）；错误码字面登记到 CX-O `public/schema/error_codes.schema.json`，CX-S 新建 `public/schema/motivation_v2_error_codes.schema.json` | 是（错误码 schema） | 两仓项目负责人 | M1（错误码）+ M4（文档） |
| `core/canonicalization.md` | **CX-S 独占** | 不落 public（M4）；规则实现在 `cx_steer`，golden vectors 见下 | 否 | CX-S 负责人 | M4 |
| `core/needs_catalog.md` | **CX-O 独占** | 不落 public（M4）；机器可读初值以 ext `needsCatalog.default` 为唯一载体 | 否 | CX-O 负责人 | M4 |
| `core/compatibility_matrix.md` | 两仓复本（文档） | 不落 public（M4） | 否 | 两仓项目负责人 | M4 |
| `core/README_cx_o.md` | **CX-O 独占**（文档） | 不落 public（M4） | 否 | CX-O 负责人 | M4 |
| `core/README_ext.md` | 两仓复本（文档） | 不落 public（M4） | 否 | 两仓项目负责人 | M4 |
| `runtime/vision_protocol.md` | **CX-S 独占** | 不落 public（M4），待 T2b 冻结 | 否 | CX-S 负责人 | M4 |
| `runtime/visual_handle.schema.json` | **CX-S 独占** | CX-S `public/schema/visual_handle.schema.json` | 是 | CX-S 负责人 | M3（T2b 冻结后；当前为 draft） |
| `runtime/engine_timing.schema.json` | **CX-S 独占** | CX-S `public/schema/engine_timing.schema.json` | 是 | CX-S 负责人 | M3（T2b 冻结后） |
| `runtime/README.md` | **CX-S 独占**（文档） | 不落 public（M4） | 否 | CX-S 负责人 | M4 |
| `runtime/runtime_fixtures/*`（3 json + `validate_runtime_fixtures.py`） | **CX-S 独占**（夹具 + 校验脚本） | 不落 public（M4） | 否 | CX-S 负责人 | M4 |
| `design/t3_event_store.md` + `.sql` | **CX-O 独占** | 不落 public（M4）；SQL 随 T3 实现进 CX-O 代码仓 | 否 | CX-O 负责人 | M4 |
| `design/t4_affect_mapping.md` + `t4_mapping_vectors.json` | **CX-S 独占** | 不落 public（M4）；映射表随 T4 实现进 `cx_steer/` | 否 | CX-S 负责人 | M4 |
| `design/t5_reducer.md` + `t5_vectors.json` | **CX-O 独占** | 不落 public（M4）；向量随 T5 实现进 CX-O | 否 | CX-O 负责人 | M4 |
| `design/t6_jev_questions.md` + `t6_question_bank.json` | 两仓复本（文档 + 题库；CX-O 产 `jevQuestion`、CX-S 产 `jevResult`） | 不落 public（M4）；题库随 T6 实现进所属仓 | 否 | 两仓项目负责人 | M4 |
| `design/t7_precheck_service.md` | **CX-S 独占** | 不落 public（M4）；随 T7 实现进 `cx_serve/` | 否 | CX-S 负责人 | M4 |
| `design/t8_arbitration.md` | **CX-O 独占** | 不落 public（M4）；随 T8 实现进 CX-O `server/autonomy/` | 否 | CX-O 负责人 | M4 |
| `design/t9_bind_ack.md` | **CX-S 独占** | 不落 public（M4）；随 T9 实现进 `cx_serve/` | 否 | CX-S 负责人 | M4 |
| `design/t10_vision.md` + `t10a_vision_calibration.md` + `t10a_calibration_manifest.schema.json` + `t10a_calibration_manifest.sample.v4.json` | **CX-S 独占** | 不落 public（M4）；manifest schema 将来若进 `public/schema/` 须走 s0601 | 否 | CX-S 负责人 | M4 |
| `design/t11_provider_entry.md` | **CX-O 独占** | 不落 public（M4）；随 T11 实现进 CX-O 入口层 | 否 | CX-O 负责人 | M4 |
| `design/t13_ui_privacy.md` | **CX-O 独占** | 不落 public（M4）；随 T13 实现进 `CX-O/APP-Frontend` | 否 | CX-O 负责人 | M4 |
| `bench/README.md` + `bench/test_bench_contract.py` | **CX-O 消费，寄宿 CX-S 仓**（§1.3） | 不落 public（M4） | 否 | CX-O 负责人（寄宿仓只读） | M4 |
| `bench/bench_inputs.json` + `bench_policy.py` | **CX-O 消费，寄宿 CX-S 仓**（§1.3） | 不落 public（M4） | 否 | CX-O 负责人（寄宿仓只读） | M4 |
| `mock/provider.py` | **CX-O 消费，寄宿 CX-S 仓**（§1.4） | 不落 public（M4） | 否 | CX-O 负责人（寄宿仓只读） | M4 |
| `mock/scenarios/*.json`（36 个 = main 18 + ext 18）+ `index.json` | 两仓复本（并行开发支点） | 冻结后转 `public/pre_generated_mock/motivation_v2/`（CX-O 已有该目录；CX-S 需新建） | 是 | 两仓项目负责人 | M1（转换后两仓同字节） |
| `mock/README.md` + `mock/scenarios/README.md` | 两仓复本（文档） | 不落 public（M4） | 否 | 两仓项目负责人 | M4 |
| `fixtures/golden/*`（2 json + 2 sha256 + `gen_golden.py` + `test_gen_golden.py` + `README.md`） | **CX-S 独占** | CX-S `public/test_samples/candidate_execution.q36_minimal.json` / `.q4_bipolar.json`（与既有 `public/test_samples/` 约定一致）；sha256 一并落 | 是 | CX-S 负责人 | M3（C++/Python binary32 对拍属 T2b，未完成前不落） |
| `public/test_samples/`（**目录**·样本容器） | **CX-S 独占** | CX-S `public/test_samples/`（目录本身即登记对象；**实际集合 = 4 件**：`direction_job.json` / `direction_registry.json` / `gain_audit.jsonl` / `probe_manifest.json`。此四件是**既有方向/标定样本**，与本 spec 的 golden 产物无关；golden 的落点是上一行 `fixtures/golden/*`，**不在**本目录） | 是（目录 + 样本文件） | CX-S 负责人 | M3；**D-25 追认口径 = 排除 + 清单校验**：不纳入 BASELINE 的逐文件哈希，完整性只校验**文件集合（非哈希）**——`ls` 出的文件名集合必须**等于上述四件**，集合不符即视为"未登记资产"禁止落盘（§0 硬规则①）；样本内容刷新不触发基线重算 |
| `fixtures/_validator.py` + `fixtures/test_contract_drafts.py` + `fixtures/implemented_limits.json` + 各校验脚本 | 两仓复本（工具）；`test_contract_drafts.py` **两仓可执行（不依赖 `cx_steer`）**——实现上界改读契约侧常量 `fixtures/implemented_limits.json`，不再 import `cx_steer.compiler` | 不落 public（M4） | 否 | 两仓项目负责人 | M4 |
| `snapshot.py` + `SNAPSHOT.json` + `README_snapshot.md` | 两仓复本（工具 + 冻结证据） | 不落 public（M4） | 否（快照是字节指纹，不是业务数据） | 两仓项目负责人 | M4 |
| `run_all_contracts.py` + `verify_report.json` + `README_verify.md` | 两仓复本（验证入口 + 机器可读证据） | 不落 public（M4） | 否 | 两仓项目负责人 | M4 |
| `README.md`（本目录总说明）+ `LANDING.md`（本文件） | 两仓复本（文档 · 落盘前置索引） | 不落 public（M4） | 否 | 两仓项目负责人 | M4 |
| `FREEZE_PACKAGE.md`（T2a 契约冻结包 · 提交清单） | 两仓复本（文档 · 冻结提交清单） | 不落 public（M4）；其 §6 签字栏是 `HUMAN-CONTRACT-FREEZE [V]` 的确认载体 | 否 | 两仓项目负责人 | M4 |

**合计条目数：38（定义）+ 39（非定义资产）= 77。**

> 2026-12-12 冻结生效批补登 1 条（D-25 追认，ASK-16）：`public/test_samples/` **目录**行——此前该目录只被 `fixtures/golden/*` 行的落点隐式引用，缺"目录本身"的登记行，导致 AC-11"最终全量签名门"存在未登记空洞。现登记为独立条目，并明确完整性校验方式为**文件集合校验（非哈希）**（不固定哈希，避免样本内容变动反复触发基线重算）。

> **2026-12-13 修正（F-08）**：上一段登记行原把该目录内容写成"4 个 golden 产物（`candidate_execution.q36_minimal.json` / `.sha256` / `.q4_bipolar.json` / `.sha256`）"，与磁盘实际不符——该四件是 `fixtures/golden/` 下的**拟落样本**（见上一行，尚未落盘），而 `public/test_samples/` 的**实际集合**是 `direction_job.json` / `direction_registry.json` / `gain_audit.jsonl` / `probe_manifest.json`（既有方向/标定样本，实测 2026-12-13）。D-25 校验的是**这四个文件名的集合（非哈希）**，与 golden 无交集，golden 不得计入本目录。

> 终收尾补登（2026-12-12）：原表 21 条非定义资产仅登记了 `design/t3~t5`、`bench_inputs+bench_policy`、`runtime/*.md+.schema.json` 等早期文件。本轮按实际目录逐文件核对后，补登 17 条 —— `core/README_cx_o.md`、`core/README_ext.md`、`runtime/README.md`、`runtime/runtime_fixtures/*`、`design/t6`、`design/t7`、`design/t8`、`design/t9`、`design/t10+t10a`、`design/t11`、`design/t13`、`bench/README.md+test_bench_contract.py`、`mock/README.md+mock/scenarios/README.md`、`snapshot.py+SNAPSHOT.json+README_snapshot.md`、`run_all_contracts.py+verify_report.json+README_verify.md`、`README.md+LANDING.md`、`FREEZE_PACKAGE.md`；同时把 `fixtures/golden/*` 行的覆盖补全为含 `test_gen_golden.py`/`README.md`、把 `mock/scenarios/*.json` 的行计数明确为 `main 18 + ext 15 = 33`（P-11 补 `ext/payload.observation_visual.json` 使 ext 14→15，D-09 补 `vision.missing_reason.json` 使 main 17→18）。核对结论：`contracts/` 下所有文件（除 `__pycache__/`、`verify_report.json` 动态产物外）均已有归属登记行，差集为空。

---

## 4. 落盘顺序（M1/M2/M3 通用）

```text
① 本文件登记行存在（否则禁止）
② GN-004 契约审查通过（阻断 → 修复 → 完整复审）
③ HUMAN-CONTRACT-FREEZE [V] 人类裁决落盘
④ s0601 影响面评估 + s0401 写前登记（public/ 属受保护资产）
⑤ 落盘：M1 两仓同写 → SHA256 相等断言；M2/M3 先落归属仓 → 另一仓落只读复本
⑥ 更新归属仓 BASELINE / CHANGELOG（CX-O 走 [1.18.0] MINOR）
⑦ 回填本文件"是否落盘"列 + 记录落盘 SHA256 与时间
```

顺序不可颠倒：**先登记、再审查、后落盘**。倒序（先落盘再补登记）视为契约污染，需回退该文件到落盘前快照。

---

## 5. 落盘前的技术性硬约束（本批实测发现）

### 5.1 `motivation_v2_config.schema.json` 的 `$id`（2026-12-12 已补齐）

- 现状：该文件已有 `$id` = `https://cx-s.local/specs/implement-motivation-affect-engine/contracts/core/motivation_v2_config.schema.json`，与 main/ext/cx_o 同前缀（实测见 `README_verify.md` §6.3）。
- 原因：`cx_o_autonomy_motivation_v2.schema.json` 用 `$ref: "motivation_v2_config.schema.json#/properties/mode"` 这类**相对文件名引用**。相对解析依赖"引用方文档 base URI"，缺 `$id` 时只能回落到"同一目录"，一旦两仓分目录或落进 `public/config_template/` 而 ext 落在 `public/schema/`，跨目录 `$ref` 即失效（退化为联网解析 → `_RefResolutionError`）。
- 处置：**已完成**——四份文档的 `$id` 现已齐备，`README_verify.md` §6.3 实测"store 仅按 `$id` 登记时分目录相对 `$ref` 仍命中 / 不挂 config 即 `_RefResolutionError`"。落 `public/` 时**不得删除**这四个 `$id`。
- 落盘说明：本条初始登记为"本批未改 schema，仅登记"；该缺口已由后续契约收尾分支补齐并复跑全量 PASS，不再是冻结阻断项。

### 5.2 跨仓 `$ref` 不可解析

CX-O 的 `autonomy_config.schema.json` 不得保留指向 CX-S 仓文件的 `$ref`——README_cx_o §3 已要求 9 个共享键展开为字面值。因此"CX-O 持有 `motivation_v2_ext.schema.json` 复本"只用于**运行时校验**，不作为 schema 间的解析目标。

### 5.3 `eventPayload` 描述漂移（2026-12-12 已修正，本条闭合）

此前登记：`motivation_v2_ext.schema.json#/definitions/eventPayload` 的 `description` 曾写"主 schema 已按 type 分支 `$ref` 到**前 6 类** payload；`lifecycle` / `deletion.tombstone` 暂未反向绑定"，而主 schema `event.allOf` 实际**已绑定全部 8 类**。

**现状（已闭合）**：该 `description` 已于 2026-12-12 改为"覆盖 `event.type` 全部 **8 类**……`observation.text` / `observation.asr` / `observation.visual` / `action.result` / `appraisal.created` / `calibration.manual` / `lifecycle` / `deletion.tombstone` 均已反向绑定，main→ext 共 8 处 payload `$ref`（另有 `issuedBinding.ack` → `steerAck` 一处，合计 9 处）"。描述与行为已一致，不再是冻结前的待改项；`core/README_ext.md` §4/§6 与 `mock/scenarios/README.md` §4-10 已同步为 8 类口径。

### 5.4 两仓字节一致性（2026-12-13 已实测达成）

M1 条目落盘后必须做 SHA256 相等断言并留痕；两仓同一文件不同字节 = 不合规，优先于任何功能论证。

**实测结果（2026-12-13，以 CX-S `public/schema/` 为唯一真相复制到 CX-O）**：

| 文件 | 两仓共同 sha256 |
|---|---|
| `motivation_v2.schema.json` | `ce21b3592ee9816827f793e90026267be9ac46559bf3fc5906bd34295182fe45` |
| `motivation_v2_ext.schema.json` | `ad30b03d8a509fbc3191eaad35d7404f35fd4546dd0000220fb7f49103ee25c2` |
| `motivation_v2_error_codes.schema.json` | `2b7044ba7a5df60d637a38b62cc6ac0e36a14c39a60ee5cdae1540cf13bbca22` |

> 2026-12-13 AC-3 契约扩展批（P1–P4，人类已批准 ASK-31）后，前两份 schema 的 sha 由 `1d36b29e…` / `b3a80d53…` 更新为上表值（`motivation_v2_error_codes.schema.json` 未改，仍为 `2b7044ba…`）。

差异收敛口径：`motivation_v2.schema.json` / `motivation_v2_ext.schema.json` 原先两仓**只差 `$id` 一行**（CX-O 侧为 `https://cx-o/public/schema/<file>`），`motivation_v2_error_codes.schema.json` 另差约 245 行（CX-O 侧缺 `motivationV2Error` 包装定义与顶层 `$ref`）。统一以 CX-S 为准整文件复制，两仓由此逐字节相同。

**跨仓解析说明（不依赖 URL 可达）**：三份契约的 `$id` 一律为 CX-S 侧口径（`https://cx-s.local/specs/implement-motivation-affect-engine/contracts/core/<file>`），**CX-O 副本不改 `$id`**——两仓能逐字节相同的前提正是 `$id` 也不许本地化。解析方式是「**同字节 + 本地 store 注册表**」：加载方把 `{$id: 文档}` 注入 `jsonschema.RefResolver` 的 store，ext 中的相对 `$ref`（如 `motivation_v2.schema.json#/definitions/nonEmptyId`）按引用方 base URI 与 store 键命中，**不做网络解析、不要求 `cx-s.local` 或 `cx-o` 可达**；store 未注册该 `$id` 时应显式失败（`_RefResolutionError`），不得退化为联网解析。

**未闭合项（CX-O 侧文档滞后，不影响解析）**：CX-O `public/schema/CHANGELOG.md` 的 `[1.18.0]` 条目仍记录旧 `$id`（`https://cx-o/public/schema/motivation_v2*.schema.json`），与现在的实际字节不符；该 CHANGELOG 属 CX-O `public/` 受保护资产，本轮未改，须由 CX-O 侧随下次 MINOR 修正。

---

## 6. 三段交接

| 段 | 内容 |
|---|---|
| (1) 工程过程 | 读 main(15)/ext(20)/cx_o(1) 三份 schema 的全部 definitions → 读 tasks §2 文件所有权、T3/T4/T5/T6/T7/T8/T9/T10/T15 与 README_cx_o §3/§5 → 核对两仓 `public/` 现状（CX-S 无 motivation 文件、CX-O 无 motivation schema）→ 逐定义判归属 → 落 36+38 条目 → 单列 `need`/`episode`/`bench`/`provider.py` 四条裁决 → 登记 4 条落盘前硬约束 → **终收尾分支**：逐文件核对 `contracts/` 实际目录 → 补登 17 条非定义资产（`core/README_*`、`runtime/README.md`+`runtime_fixtures/`、`design/t6~t13`、`bench/README.md+test_bench_contract.py`、`mock/*README`、`snapshot/run_all/verify` 工具链、本文件与 `README.md`）→ 合计 36+38=74 → **冻结生效批（2026-12-12）**：按人类批准冻结时的 D-25 追认（ASK-16）补登第 39 条非定义资产 `public/test_samples/`（目录行 + 文件集合校验非哈希）→ 合计 36+39=**75** |
| (2) 交接状态 | 本文件：**已闭合**（75 条目齐备；与三份 schema 定义集差集为空，与 `contracts/` 目录实际文件差集为空）。落盘动作：**未开始**（两仓 `public/` 均为零改动；冻结已获批，落盘须按 §4 顺序执行，见本文件 §4 与 `FREEZE_PACKAGE.md` §6 签字栏）。`need`/`episode` 主权（§1.1/§1.2）：**已随 2026-12-12 批准冻结进入冻结范围**（`LANDING.md` 本身是 `FREEZE_PACKAGE.md` §1 第 60 行冻结标的），§7.5 的"未获人类确认"记录以本条为最新状态；变更主权口径须走 s0601。`motivation_v2_config.schema.json` 缺 `$id`：**已闭合**（2026-12-12 补齐，见 §5.1）。`eventPayload` 描述漂移：**已闭合**（见 §5.3）。`public/test_samples/` 登记缺口：**已闭合**（本批补登，见 §3 目录行与"文件集合校验（非哈希）"）。 |
| (3) 最终结果 | 产出本文件（75 条目 = 36 定义 + 39 非定义资产）。零代码零 schema 结构改动、零 `public/` 改动。`contracts/run_all_contracts.py` 全量 8/8 步 PASS（见 `README_verify.md` §四/§九）。未闭合项已显式列出（§6(2)），未以下沉为"默认完成"。D-25 的完整性校验替代方案 = **文件集合校验（非哈希）**，不固定哈希。 |
| (4) 2026-12-13 契约一致性修复批（GN-004 F-01/F-04/F-07/F-08） | **过程**：F-01 把 `contracts/proposals/` 两文件迁到兄弟目录 `proposals/`（不在 `snapshot.py` 扫描范围）→ F-04 改 `design/t8_arbitration.md` §9 INV-T8-2 为 `decision ∈ {accept, downgrade}` 并补 P11/P12 分流说明 → F-07 以 CX-S `public/schema/` 为真相整文件覆盖 CX-O 三份 schema（$id 统一、两仓 SHA256 相等，见 §5.4）→ F-08 改本文件 §3 `public/test_samples/` 行为实际四件集合口径 → 收敛实测 `snapshot.py --write` / `run_all_contracts.py` / `verify_freeze_package.py --check` / `snapshot.py --check`。**交接状态**：F-01/F-04/F-07/F-08 **已闭合**；`LANDING.md` 自身为 §1 第 60 行冻结标的，本次修订使其字节变化，故 §1 第 60 行 sha 已同批刷新，其余 64 个冻结文件字节未变。**结果**：`verify_freeze_package.py --check` = `rows=65 差异=0`；`snapshot.py --check` = `failures=0`（`file_count=99`）；CX-O `public/schema/CHANGELOG.md` 旧 `$id` 记录滞后列为未闭合项（见 §5.4）。 |
| (5) 2026-12-13 AC-3 契约扩展批（P1–P4，人类已批准 ASK-31） | **过程**：①`core/motivation_v2_ext.schema.json` 增 P1 四可选字段 + P2 `independent_llm` + P3 `feedbackPayload` + P4 `calibrationAffectPayload`，`eventPayload` 10 类；②`core/motivation_v2.schema.json` `event.type` 10 值、`event.allOf` 11 段；③新增 3 个 ext 夹具并登记 `index.json`；④契约测试 +6 项（50→56 passed）；⑤本表 §2 定义数 36→**38**、§3 夹具数 33→**36**（main 18 + ext 18），合计 75→**77**；⑥两仓 `public/schema` 同字节同步 + CX-O `CHANGELOG.md` `[1.19.0]`；⑦CX-O `evaluator.py` source 投影 → `independent_llm`（`models.py` 闭集同步）。**交接状态**：载体层 **已闭合**；本次修订了 5 个既有冻结标的（`#1`/`#2`/`#18`/`#24`/本文件 `#60`），按 `FREEZE_PACKAGE.md` §4.1 登记为**待人类追认项**；`core/README_ext.md` / `README_cx_o.md` / `compatibility_matrix.md` 的事件类型口径**未同步**（不在本批授权范围）。**结果**：`run_all_contracts.py` = `overall=PASS`；`snapshot.py --check` = `failures=0`（`file_count=102`）；`verify_freeze_package.py --check` = `rows=68 差异=0`；CX-O affect 套件 449 passed。 |
