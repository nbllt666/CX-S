# 兼容矩阵（draft-v1，R5-F2）

| 路径 | request_id | agent_id 默认 | 新 binding | 失败行为 |
|---|---|---|---|---|
| 既有直接 `POST /v1/chat/completions` + `steer` | 保留旧行为：请求内 `steer.request_id` 可覆盖服务端分配；缺省由服务端生成 | 保留既有 `agent_id=1`/preset 行为 | 不要求新 `binding_id/intent_version`；旧 ID 只作审计与协议关联 | 沿用现有 400/422/409/恒等降级，不在本任务中收紧 |
| 新 CX-O affect precheck | 必须由 CX-S 预检签发；CX-O 自带/复用旧 ID 返回 `request_id_not_issued` | 必须存在 `cxo_agent_id→cx_agent_id` 显式映射；缺失 `agent_mapping_missing`，禁止回落 1 | 必须返回 `precheckResponse` 信封（候选 + 初始 binding 列表），见 §1 | 丢弃 intent 并 `steer:null`，聊天端点正常时继续 |
| 新 generation round | 每轮重新申请，旧 ID 重放拒绝 | 沿用该 turn 的显式映射 | 新 `intent_version`、`state_version`、`binding_id`；execution hash 可复用 | 重新仲裁；旧 binding 不得唤醒（§4-R1） |
| 旧 direct API 与新 binding 混用 | 旧 request id 不能查询/兑换新 binding | 不自动建立 CX-O 映射 | 拒绝 `request_id_not_issued` | 不注入；不得影响旧 direct API 本身 |
| Qwen4 | 能力查询正常返回 | 不加载 q36 agent 方向 | 不支持 affect/visual tap | `unsupported_model_for_affect` / `visual_tap_unsupported` |

## 未授权变更保护

任何对旧 direct API 的 request_id 覆盖、默认 agent=1、`steer` 缺省 400、null 关闭语义的改变，都不属于“新增可选字段”授权；必须在 T2a 单独列为破坏性/语义变更，取得人类明确选择并走 s0601 后才能实施。

## 1. 预检响应形状（唯一口径）

| 层 | 定义 | 内容 |
|---|---|---|
| 响应信封 | `main#/definitions/precheckResponse` | `{precheck: precheckResult, bindings: issuedBinding[]}` |
| 预检结果 | `main#/definitions/precheckResult` | `steer_request_id` / `candidates[]`（含 `candidate_execution_hash`、`a10_status`）/ `expires_at`；**不含 binding** |
| 初始 binding | `main#/definitions/issuedBinding`（数组项） | 与 `precheck.candidates` 一一对应；零候选时为 `[]` |

- `AffectClient.precheck` 的返回类型是 `precheckResponse`（见 `core/motivation_v2.pyi`），不是 `precheckResult`。
- 禁止把 `bindings` 平铺进 `precheckResult`：后者 `additionalProperties=false`，平铺即 422。
- 初始 binding 仍是初始签发态，只有迁移到 `committed` 后才可驱动注入（§4-R2）。

## 2. issuedBinding 状态迁移（6 态）

状态取自 `issuedBinding.status` 枚举：`prepared` / `selected` / `committed` / `rejected` / `cancelled` / `expired`。

| 编号 | from | to | 触发方 | 合法性 | 关联错误码 |
|---|---|---|---|---|---|
| B01 | prepared | selected | CX-S 决策运行时（join 完成并选中该候选） | 合法 | — |
| B02 | prepared | cancelled | CX-O（本轮放弃该 binding）/ CX-S `cancel` | 合法 | — |
| B03 | prepared | expired | reducer（按 `expires_at` 到期） | 合法 | `intent_expired` |
| B04 | selected | committed | CX-S `bind` 成功且 CX-O `submit_binding` 收到 ack | 合法 | — |
| B05 | selected | rejected | CX-S 引擎（units / A10 判据不满足） | 合法 | `decision_binding_rejected` |
| B06 | selected | expired | reducer（按 `expires_at` 到期） | 合法 | `intent_expired` |
| B07 | prepared | committed | 不允许由任何方触发（跳过 selected / join） | 非法 | `decision_binding_rejected` |
| B08 | prepared | rejected | 不允许由任何方触发（未 selected 无法归属候选） | 非法 | `decision_binding_rejected` |
| B09 | committed | selected | 不允许由任何方触发（终态回退） | 非法 | `decision_binding_rejected` |
| B10 | committed | prepared | 不允许由任何方触发（旧 binding 唤醒，§4-R1） | 非法 | `decision_binding_rejected` |
| B11 | rejected | committed | 不允许由任何方触发（终态复活） | 非法 | `decision_binding_rejected` |
| B12 | cancelled | selected | 不允许由任何方触发（终态回退） | 非法 | `decision_binding_rejected` |
| B13 | expired | committed | 不允许由任何方触发（过期不得执行） | 非法 | `intent_expired` |
| B14 | selected | prepared | 不允许由任何方触发（同轮不得回退版本） | 非法 | `intent_state_version_stale` |

## 3. deletionReceipt 状态迁移（5 态）

状态取自 `deletionReceipt.status` 枚举：`accepted` / `propagating` / `deleted` / `failed` / `pending_retry`。

| 编号 | from | to | 触发方 | 合法性 | 关联错误码 |
|---|---|---|---|---|---|
| D01 | accepted | propagating | CX-O + CX-S 删除作业（两仓并行开始传播） | 合法 | — |
| D02 | accepted | failed | 两仓前置检查失败（授权范围为空 / 选择器非法） | 合法 | `privacy_authorization_required` |
| D03 | propagating | deleted | 两仓均删成功且旧引用全部不可读 | 合法 | — |
| D04 | propagating | failed | 任一侧失败且未排定重试 | 合法 | `deletion_failed` |
| D05 | propagating | pending_retry | 任一侧失败且已写入 `next_retry_at` | 合法 | `deletion_failed` |
| D06 | failed | pending_retry | 调度器（写入 `next_retry_at` 排定重试） | 合法 | — |
| D07 | pending_retry | propagating | 调度器（到 `next_retry_at` 后重试开始） | 合法 | `deletion_in_progress` |
| D08 | pending_retry | failed | 调度器（重试仍失败且不再排期） | 合法 | `deletion_failed` |
| D09 | accepted | deleted | 不允许由任何方触发（跳过传播） | 非法 | `deletion_failed` |
| D10 | failed | deleted | 不允许由任何方触发（跳过重试 / 传播） | 非法 | `deletion_failed` |
| D11 | pending_retry | deleted | 不允许由任何方触发（跳过 propagating，§4-R4） | 非法 | `deletion_failed` |
| D12 | deleted | propagating | 不允许由任何方触发（终态回退） | 非法 | `deletion_failed` |
| D13 | deleted | pending_retry | 不允许由任何方触发（终态不得重新排期） | 非法 | `deletion_failed` |
| D14 | propagating | accepted | 不允许由任何方触发（回退初始态） | 非法 | `deletion_in_progress` |

## 4. 迁移规则（文档级约束，不改 schema 枚举）

- **R1 旧 binding 不得唤醒**：`committed` / `rejected` / `cancelled` / `expired` 均为终态，不得重新进入 `prepared` / `selected` / `committed`。即使 execution hash 完全相同（mock `binding.tool_round` 的同 turn 第二轮），也必须换新 `steer_request_id` + 新 `binding_id`；重放旧 binding 按 `intent_state_version_stale`（state_version 落后）或 `decision_binding_rejected`（终态重放）拒绝。
- **R2 唯一可执行态**：只有 `status=committed` 的 binding 可作为注入依据；`prepared` / `selected` 不得驱动引擎。ack 的 `applied=true` 不能把非 `committed` 的 binding 提升为可执行态。
- **R3 propagating 必须有推进凭据**：`status=propagating` 时 `next_retry_at` 必须非空 **或** `failures` 必须非空——两者皆空即为非法回执。schema 当前只对 `failed` / `pending_retry` 强制这两项，故本条由迁移层拒绝，T2b 实现必须显式校验。
- **R4 deleted 只能由 propagating 迁入**：唯一前驱是 `propagating`（D03），且必须 `cxo_delete_ok=true`、`cx_s_delete_ok=true`、`all_old_refs_unreadable=true`、`failures=[]`（后件已由 schema 的 `if status=deleted` 强制）。
- **R5 回执不得改写**：非法迁移必须原样保留旧 `deletionReceipt` 并由业务拒绝（`deletion_failed` / `deletion_in_progress`）；`deletion_epoch` 只增不减；同一 `deletion_id` 重复提交返回 `deletion_in_progress`（按 `poll` 处理），不得新建回执或重置 epoch。
- **R6 非法迁移一律业务拒绝**：binding 侧 `decision_binding_rejected`（`safe_restart_once`）/ `intent_expired` / `intent_state_version_stale`（后两者 `rearbitrate`）；deletion 侧 `deletion_failed` / `deletion_in_progress`（`poll`）。不得静默吞掉、不得把回执直接改成合法态、不得以重试绕过。

条目数：issuedBinding 合法 6 条 / 非法 8 条；deletionReceipt 合法 8 条 / 非法 6 条。上述条目由 `fixtures/test_contract_drafts.py::test_binding_and_deletion_transition_tables_are_closed` 逐行锁定，表格与代码不得单边漂移。

## 5. effective_mode 求交表（CX-O 配置 → CX-S 仲裁入参）

人类裁决（2026-12-12）：`autonomy.motivation_v2.mode` 与 CX-O 既有 `autonomy.enabled` / `autonomy.auto_start` **求交 + fail-closed**。求交是单点纯函数（`design/t8_arbitration.md` §2.2 `resolve_effective_mode`），**只在 CX-O 侧计算一次**；CX-S 侧只接收结果，**不得**用配置原文 `mode` 重算，也不得以 `mode` 作为仲裁入参（`core/motivation_v2.pyi::AffectPolicy.arbitrate` 的入参已是 `effective_mode` + `mode_cause`）。

入参三元组 `(enabled, auto_start, configured_mode)`；出参三元组 `(effective_mode, cause, forced_off)`，形状见 `motivation_v2_ext.schema.json#/definitions/effectiveMode`（`additionalProperties=false`，四个键全必填）。

优先级（严格从左到右，先命中先返回）：`enabled=false` → `auto_start=false` → `configured_mode=off` → 原值透传。

| 编号 | enabled | auto_start | configured_mode | effective_mode | cause | forced_off | 说明 |
|---|---|---|---|---|---|---|---|
| E1 | false | true | enabled | off | enabled_false | true | `enabled=false` 独自压平最高档；`auto_start` / `mode` / 四开关一律不参与 |
| E2 | false | false | off | off | enabled_false | true | 双闸同时为假时 `cause` 取优先级更高的 `enabled_false`，不得写 `auto_start_false` |
| E3 | true | false | enabled | off | auto_start_false | true | 循环不自启动即 `off`；不得把"手动启动后正在运行"当作 `auto_start` 的隐式替代 |
| E4 | true | false | observe | off | auto_start_false | true | 同上，`observe` 同样被压平（gate 只压不上抬） |
| E5 | true | true | off | off | mode_off | false | 用户显式关档，无 gate 强制，故 `forced_off=false`；出站三条同样全关 |
| E6 | true | true | observe | observe | ok | false | 采集 + 评价，无候选，出站恒基线 |
| E7 | true | true | shadow | shadow | ok | false | 默认档；算候选但不投递，出站恒基线 |
| E8 | true | true | enabled | enabled | ok | false | 唯一允许改写出站影响的档位（仍受七道闸与开关独立约束） |

**`effective_mode = off` 时出站三条全关**（与 `design/t8_arbitration.md` §2.4 的 `withheld_mode_off` 同口径）：① messages 不注入动机段（走 v1 基线构造）；② TTS 不注入情绪参数、不改变"是否发声"；③ `steer` 恒为 `null`——**不是 `units=0`**，且 `steer` 键仍须显式发送（省略在旧 direct 契约下是 400）。该结论对 `forced_off=true`（E1–E4）与 `cause=mode_off`（E5）**两种来源同样成立**；二者区别只由 `forced_off` / `cause` 承载：审计字段 `audit.mode_forced_off = {configured_mode, cause}` 仅在 `forced_off=true` 时写入，`cause ∈ {enabled_false, auto_start_false}`。

`cause` 词表与 `design/t8_arbitration.md` §2.2 的对应关系：原设计返回二元组 `(effective_mode, forced_off_cause)`，未强制时 `forced_off_cause=None` 且 `mode=off` 由 `configured_mode` 直接表达、不写 `mode_forced_off`；本契约把 `None` 显式化为 `ok` 并补 `mode_off`，语义等价。`t8_arbitration.md` §2.2 的 `resolve_effective_mode` 已按本表回改为三元组 `(effective_mode, cause, forced_off)`，与本表 8 行一一对应（2026-12-12 收敛分支完成，含 `mode_off` 与 `ok` 两个返回值）。

条目数：本表 **8** 行，覆盖 4 个 `cause` 与 4 个 `effective_mode` 取值（每行入参三元组两两互异）。由 `fixtures/test_contract_drafts.py::test_effective_mode_intersection_table_matches_schema` 逐行锁定：输出列必须等于按上述优先级重算的结果，且每行投影为 `effectiveMode` 对象后必须过 ext schema；`forced_off=true` 而 `effective_mode≠off` 的实例由 `test_effective_mode_rejects_forced_off_with_non_off_mode` 证明被拒。
