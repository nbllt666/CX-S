# T7 CX-S 侧 precheck/binding 服务设计（草案 draft-v1 · 未冻结）

> **状态**：`draft-preview`（T7 依赖 T4/T9b，本文件是设计预研，不是可执行契约，不得作为 T7 验收依据）
> **归属**：`.trae/specs/implement-motivation-affect-engine/contracts/design/`（非 `public/`、非三件套、不具契约效力）
> **写前闸门**：s0401 判定 = `ALLOWED`（仅新建 1 个 md；非 `public/`、非 `.trae/rules/`、非入口文件、非契约文件；不改 schema / mock / 源码）
> **上游输入**：`core/motivation_v2.schema.json`（`precheckResult` L218-242 / `precheckResponse` L243-258 / `bindingCore` L174-190 / `issuedBinding` L195-217 / `deletionReceipt` L259-292）、`core/motivation_v2_ext.schema.json`（`intent` L7-41 / `directionChoice` L42-54 / `a10Attestation` L125-163 / `a10Coverage` L164-209 / `steerAck` L210-240）、`core/canonicalization.md`、`core/compatibility_matrix.md`、`core/errors.md`、`core/motivation_v2.pyi`（`AffectClient` L111-151 / `DecisionRuntime` L153-194）、`core/motivation_v2_config.schema.json`、`design/t4_affect_mapping.md`、`design/t9_bind_ack.md`、`spec.md` FR-8/FR-9/AC-7/AC-8/AC-13、`tasks.md` Task 7
> **事实输入（本次只读核对）**：`cx_serve/app.py`（`_Runtime.next_request_id` L122-127、`chat_completions` L260-343、`DEFAULT_GAIN_AUDIT` L69）、`cx_serve/steering.py::prepare`（L143-185，`eff_request = int(parsed.request_id) or int(request_id)` L155）
> **未做的事**：不含实现代码、不改 `cx_serve/**`、不改任何 `.schema.json`、不提交 `public/`、不新增错误码。文中行号取自本次只读阅读，T7 落地后需重新核对。

---

## 1. 端点与职责

### 1.1 端点清单（全部新增，均用 `errors.md §4` 版本化信封）

| # | 方法 / 路径 | 职责 | 响应载体 | 是否写 store |
|---|---|---|---|---|
| E1 | `POST /v1/affect/precheck` | 分配 `steer_request_id`；显式 agent 映射；编译候选执行制品；逐候选重算 `candidate_execution_hash` + A10 校验；签发初始 binding | `precheckResponse`（`precheckResult` + `bindings[]`） | 是（issued + binding=prepared） |
| E2 | `POST /v1/affect/bind` | 提交选择（`binding_id` + `steer_request_id` + 九字段上下文 + `candidate_execution_hash`）；join 前重算 hash；状态 `selected → committed`；写 binding 记录 | `issuedBinding`（`status=committed`，`ack` 可选） | 是 |
| E3 | `GET /v1/affect/ack` | 按 `steer_request_id`（+ 可选 `binding_id`）查询 binding 状态与引擎 ack | `issuedBinding`（含 `ack`）或状态摘要 | 否（只读） |
| E4 | `GET /v1/affect/capabilities` | 能力协商：模型档、affect/visual/tap/decision/bind_ack、A10 状态、agent 映射表快照 | 见 §8-未决 2（字段集未冻结） | 否 |
| E5 | `POST /v1/affect/delete` | 两仓删除作业 + `deletionReceipt` 推进 | `deletionReceipt` | 是（deletion 表） |
| E6 | `POST /v1/affect/cancel` | `prepared/selected → cancelled`（`compatibility_matrix.md` B02 明文要求 "CX-S `cancel`"） | `issuedBinding`（`status=cancelled`） | 是 |

- E6 不是任务清单新增的扩展：B02 的触发方一栏写的就是 "CX-O（本轮放弃该 binding）/ CX-S `cancel`"，没有 CX-S 侧入口则该合法迁移无法落地。除此之外不新增端点。
- **precheck 不驱动引擎**：E1 全流程在 t0 之前（FR-10 "prefill 前必须完成有限候选映射、canonical spec 编译和 A10"），不产生 `GEN`、不进入 `join`，也不分配 `engine_slot` 之外的引擎资源。`join` / t4 属 T9b `DecisionRuntime`。

### 1.2 与既有 `POST /v1/chat/completions` 的关系

双轨判据只有一条：**请求体是否携带顶层 `binding_id`**。

| 维度 | 旧轨（无 `binding_id`） | 新轨（有 `binding_id`） |
|---|---|---|
| request_id | 继续 `runtime.next_request_id()`（`app.py` L125-127，进程内 `request_seq` 从 1 递增） | 必须来自 E1 签发，且命中 issued 缓存 |
| 客户端覆盖 | 继续允许 `steer.request_id` 覆盖（`steering.py` L155 `eff_request`） | **不读取**任何客户端 `request_id`（见 §2.3） |
| agent_id | 继续默认 1（`prepare(agent_id: int = 1)`，L148） | 必须来自显式映射，缺失 → 422 |
| 错误形态 | 继续 `{error:{code,message,...}}`，400/422/409/恒等降级 | 新信封 `{schema_version,error_code,message,retry,trace_id,details?,parent_code?}` |
| 注入判定 | `plan.enabled`（现有语义） | 仅 `binding.status=committed` 且 hash/request id 三者一致才允许注入；否则 `steer:null` |

- 旧轨行为**逐字段不变**（`compatibility_matrix.md` "未授权变更保护"：`steer.request_id` 覆盖、默认 `agent=1`、`steer` 缺省 400、null 关闭语义，任何改变都须 s0601 + 人类授权）。本设计不改 `extract_steer`、不改 `_Runtime`、不改旧响应字段。
- 新轨对旧端点只做**加法**：多接受一个可选顶层 `binding_id`（NFR-1 "新字段可选"）。无该字段时新代码路径完全不进入。

---

## 2. request id 唯一分配

### 2.1 分配式

```text
steer_request_id = epoch * STRIDE + counter        # STRIDE = 1_000_000_000, epoch >= 1, counter >= 1
```

| 要素 | 设计 | 理由 |
|---|---|---|
| `epoch` | 进程启动时自 `data/state/precheck_epoch.json` 读取并 `+1` 后原子写回（`cx_steer._atomic.replace_with_retry`，符合 AGENTS.md 三-2） | 每次重启换代次，重启后不可能再签出上一次的 id |
| `counter` | 进程内单调递增（沿用 `next_request_id` 的纯内存形态，但独立于旧 `request_seq`） | 不跨进程持久化，重启不续号由 epoch 保证 |
| 数值空间 | `epoch=1` 起即 ≥ 1_000_000_001 | 与旧 `request_seq` 的小整数空间（1,2,3…）**数值不相交**，属附加保险，不是判定依据 |
| 上限 | 单个 epoch 内 10^9 次，远超 q36 单活动吞吐；溢出 → 拒绝启动并要求换 epoch | 避免静默回绕 |

- epoch 文件缺失或不可解析 → **fail-closed 拒绝启动**（不得静默从 1 重来：重置会让上一进程已签发的 id 重新可签，直接破坏防重放）。
- id 归属判定**只看 issued 缓存**，不看数值范围：伪造一个落在合法数值区间的 id，仍然 `request_id_not_issued`。

### 2.2 防重放缓存与 TTL

`issued[steer_request_id] = {trace_id, cxo_agent_id, cx_agent_id, session_id, turn_id, generation_round, intent_id, intent_version, state_version, engine_slot, candidate_hashes[], binding_ids[], expires_at, consumed: bool}`

| 规则 | 取值 | 依据 |
|---|---|---|
| `expires_at` | `min(now + intent_ttl_s, intent.expires_at)`；`intent_ttl_s` 默认 30、上限 30 | `motivation_v2_config.schema.json` L11；`intent.ttl_s` `maximum: 30`（ext L21） |
| 超上限处理 | `intent.expires_at > now + 30s` → 422 `motivation_event_invalid` | `expires_at` 在 schema 无上界，只能由 T7 运行时收紧（与 ext L78 对 `visualEvidence` "档位之间由 T7 运行时校验" 同口径） |
| 消费语义 | 每个 `steer_request_id` 只允许一次成功 `bind`（`consumed=true` 后不可再绑定） | FR-10 "每次实际模型生成都有递增 `generation_round`，并向 CX-S 预检申请新的 `steer_request_id`；上一轮 binding 不得重放" |
| 清理 | 惰性（查询时判 `now > expires_at` → `expired`）+ 周期清扫（1s tick，只扫过期项） | 避免无界增长；过期项在被清扫前后行为一致 |
| 重启 | 缓存整体不落盘；旧 id 查询返回 `request_id_not_issued`（不是 404） | 不泄露"该 id 曾存在"；`errors.md` 明定该码即"旧 request id 不能兑换新 binding" |
| 跨轮复用 | `candidate_execution_hash` 可复用，`steer_request_id` 不可复用 | FR-10 末段 + `compatibility_matrix.md` §4-R1 |

### 2.3 双轨边界：哪些路径不读取客户端 id

| 路径 | 是否读取客户端 `request_id` | 处置 |
|---|---|---|
| 旧轨 `POST /v1/chat/completions`（无 `binding_id`） | 是（`steering.py` L155） | **保留原样**，不在本设计范围 |
| E1 `precheck` | **否**；请求体（intent / 上下文）出现 `steer_request_id` 字段 → 拒绝 | 409 `request_id_not_issued`（`compatibility_matrix.md` 第 3 行："CX-O 自带/复用旧 ID 返回 `request_id_not_issued`"） |
| E2 `bind` | 读 `steer_request_id`，但**只作查表键**，不信任其中的任何语义 | 未命中 issued → 409 `request_id_not_issued`；命中但已消费 → 见 §5 终态重放规则 |
| E3 `ack` / E6 `cancel` | 同上（查表键） | 同上 |
| E5 `delete` | 否（以 `deletion_id` 定位） | — |
| 新轨 chat（有 `binding_id`） | **否** | 无签发记录 → 409 `request_id_not_issued` |

- 「不读取」的工程含义：新轨任何入口都不得调用 `steering.prepare(request_id=客户端值)`，也不得把客户端 id 写进 `GenRequest.request_id`；`GenRequest.request_id` 只能取 issued 记录里的服务端值。

---

## 3. agent 映射

### 3.1 显式表

| 项 | 设计 |
|---|---|
| 真相源 | `motivation_v2_config.schema.json#/properties/cx_agent_mapping`（`additionalProperties: integer >= 1`，`default: {}`） |
| 语义 | `{}`（默认）= **禁止注入**，不是"允许全部"。空表与缺键同义，均不回落 1 |
| 未命中 | 422 `agent_mapping_missing`，`retry=after_repair`，`details={cxo_agent_id, mapping_version}`；聊天端点正常时 `steer:null` 继续（`errors.md` L33、`spec.md` 故障矩阵第 1 行） |
| 命中 | `cx_agent_id` 注入编译（`CompileRequest.agent_id`），审计记 `agent_id_source="mapping"` |
| 禁止 | 不得调用 `prepare()` 的 `agent_id=1` 默认值分支；不得"全表未配置时按 1 兜底"；不得按名称相似度猜 |

### 3.2 映射变更审计

- 落点：`data/reports/agent_mapping_audit.jsonl`（追加写，与 `DEFAULT_GAIN_AUDIT` 同目录同风格）。
- 每行字段：`ts`、`event ∈ {loaded, changed, removed, rejected}`、`cxo_agent_id`、`from_cx_agent_id`、`to_cx_agent_id`、`mapping_version`（配置内容指纹，便于回溯"该轮用的是哪版映射"）、`operator`（管理面来源，见 §8-未决 3）、`trace_id`（如由请求触发重载）。
- 生效时机：只允许整体替换（不做逐键热改），替换后 `mapping_version` 变；在飞的 `precheck` 以开跑时的快照为准，不中途换表。

---

## 4. A10 执行 hash 校验

### 4.1 重算点（三次，缺一不可）

| # | 位置 | 输入 | 失败码 |
|---|---|---|---|
| R1 | E1 `precheck`：编译完成、签发前 | 从**实际待发 STEER payload + 已固定 sources** 重建执行制品（`canonicalization.md` §4 步 1-8） | `candidate_hash_mismatch` 409 / `motivation_event_invalid` 422（缺字段、NaN/Inf、`write_weight` 长度不符） |
| R2 | E2 `bind`：join 前 | 用**即将随 chat 请求下发的那份 payload**重建；禁止复用 E1 的中间对象 | `candidate_hash_mismatch` 409 |
| R3 | 新轨 chat 注入前（t4 之前，T9b 侧钩子） | 从实际 `GenRequest.steer` 再算一次 | `candidate_hash_mismatch` 409；已开始流则 `decision_stream_started` |

- 实现口径必须为 `fixtures/golden/gen_golden.py::execution_hash` 的等价算法（binary32 → 无损 float64 最短往返），**不得**复用 `cx_steer.canonical.hash_canonical`（`t4_affect_mapping.md` §6.4 实现口径警告：两套编码会得到不同字节，A10 必然对不上）。
- `canonicalization.md` §4.6："缺失的可选执行字段不得由 canonicalizer 补默认值" → R1/R2/R3 三处都不得在重算前顺手填默认。

### 4.2 attestation 绑定与篡改拒绝

| 检查 | 判据 | 失败码 |
|---|---|---|
| hash 一致 | `attestation.candidate_execution_hash == 重算值`（64 hex 小写） | `candidate_hash_mismatch` 409 |
| verdict/status 一致 | `verdict=pass ⇒ a10_status=passed ∧ coverage.mode=exact`（schema allOf 已强制，服务侧再断言一次，防"报告自述与映射各写各的"） | `a10_unavailable` 409 |
| 覆盖精确 | `coverage.mode="exact"` 且 `spec_count == 1` 且 `probe_count >= 0` | `a10_coverage_mismatch` 409 |
| 来源一致 | `model_tag / engine / dir_registry_sha256 / calib_sha256 / a10_probe_set_sha256`（存在时）与执行制品 `model.*`/`sources.*` 逐项相等 | `a10_unavailable`（来源缺）或 `model_mismatch`/`compat_mismatch` 409（父码 `model_incompatible`） |
| 报告字节 | `report_sha256` 与落盘报告一致 | 仅证明**报告文件**未变，**不**证明执行制品未变（`t4_affect_mapping.md` §7.3 "报告文件不变不构成复用理由"） |
| 篡改 | 报告不变、执行字段变（layer/alpha_abs/g/write_weight/单元顺序/方向向量哈希） | 只能由 hash 发现 → `candidate_hash_mismatch` |

- 沿用 `t4_affect_mapping.md` §7.3 的 4 个实测篡改 hash 向量作回归基线，不新造期望值。

### 4.3 缓存粒度与失效条件

| 项 | 设计 |
|---|---|
| key | `candidate_execution_hash`（64 hex），**不含** request/turn/intent（这些不进 hash，也不影响 A10 结论） |
| value | `{a10_status, verdict, report_sha256, a10_attestation_id, coverage{mode,spec_count,probe_count}, model_tag, engine, dir_registry_sha256, calib_sha256, a10_probe_set_sha256, checked_at}`（不缓存 payload、不缓存 attestation 全文） |
| 命中前置 | 每次命中仍执行 §4.2 的 hash/来源逐项比对；缓存只省"读报告 + 解析"，不省校验 |
| 失效 | ① hash 变（自然 miss）② `report_sha256` 变 ③ `sources` 任一项 sha 变（`dir_registry/calib/preset/mapping_ga/a10_probe_set`）④ 模型档/引擎变 ⑤ 进程重启（内存缓存，不落盘） |
| 不失效 | 换 `turn_id` / `generation_round` / `state_version` / `steer_request_id` 不影响（FR-10 允许同一 execution hash 跨轮复用） |
| 缺口登记 | `t4_affect_mapping.md` R5（`write_weight` 长度无 canonical 层保护）与 R6（`a10.py` 只读 `write_weight[0]`）必须在 T7 的 **canonicalize 之前**补 profile-aware 校验；四流模型（q4）的 A10 结论只覆盖 stream 0，须在能力查询与审计里显式声明，不得声称已覆盖 |

---

## 5. 绑定状态机落点与 28 条迁移

### 5.1 分工原则

- **binding 记录只有 CX-S 有**（`issuedBinding` 的 `binding_id/status/candidate_execution_hash/a10_attestation_id/expires_at` 均在 T7 store 内），因此 14 条 binding 迁移的**判定权在 T7**；T9 引擎不感知 `binding_id`，只感知 `request_id`。
- T9 负责的是一组**不属于 28 条**的引擎侧拒绝：`rid` 不符 → `bind_busy`、同 rid 重复 → `bind_duplicate`、checkpoint 之后到达 → `late`（`t9_bind_ack.md` §2.1 ⑤）。它们只影响 B04 能否成立，本身不是 `issuedBinding.status` 迁移。
- 因此："T7 强制"= store 层硬拒非法迁移；"T9 强制"= 引擎拒绝迟到/重复/不符，T7 把该拒绝转写为 `B05 selected→rejected`。

### 5.2 issuedBinding 14 条落点

| 编号 | 迁移 | 契约触发方 | T7 落点（强制方） | T9 引擎承担 | 错误码 |
|---|---|---|---|---|---|
| B01 | prepared→selected | CX-S 决策运行时 | `BindingStore.select()`：E2 入口第一步，校验九字段上下文一致 + 未过期 | — | — |
| B02 | prepared→cancelled | CX-O / CX-S `cancel` | `BindingStore.cancel()`：E6 | — | — |
| B03 | prepared→expired | reducer（到期） | `BindingStore.sweep()`（TTL 清扫，1s tick） | — | `intent_expired` |
| B04 | selected→committed | CX-S `bind` + CX-O 收到 ack | `BindingStore.commit()`：R2 重算通过 + 写 binding 记录 | `GBIND`/`BIND_OK`（`t9_bind_ack.md` §2.1） | — |
| B05 | selected→rejected | CX-S 引擎（units/A10 不满足） | `BindingStore.reject()`：接收 T9 的 `BIND_ERR` 或 R2 失败 | `BIND_ERR{code}` | `decision_binding_rejected` |
| B06 | selected→expired | reducer | 同 B03（清扫覆盖 selected） | — | `intent_expired` |
| B07 | prepared→committed（跳级） | 任何方 | `commit()` 前置断言 `status==selected`，否则拒 | — | `decision_binding_rejected` |
| B08 | prepared→rejected | 任何方 | `reject()` 前置断言 `status==selected` | — | `decision_binding_rejected` |
| B09 | committed→selected | 任何方 | 终态集合 `{committed,rejected,cancelled,expired}` 一律拒写 | — | `decision_binding_rejected` |
| B10 | committed→prepared | 任何方 | 同上（§4-R1 旧 binding 不得唤醒） | — | `decision_binding_rejected` |
| B11 | rejected→committed | 任何方 | 同上 | — | `decision_binding_rejected` |
| B12 | cancelled→selected | 任何方 | 同上 | — | `decision_binding_rejected` |
| B13 | expired→committed | 任何方 | 同上；过期 binding 在任何路径都不得进入注入判定 | — | `intent_expired` |
| B14 | selected→prepared | 任何方 | 状态机无 `selected→prepared` 边；且 issue 后 `intent_version/state_version` 只增不减 | — | `intent_state_version_stale` |

实现约束：`BindingStore` 内部只暴露 `select/commit/reject/cancel/sweep` 五个动词，每个动词开头调用同一个 `assert_transition(from, to)`；`compatibility_matrix.md` 末条的 "表格与代码不得单边漂移" 由一条参数化测试逐行锁定（§7 用例 E1-E6）。

### 5.3 deletionReceipt 14 条落点

| 编号 | 迁移 | T7 落点 | 说明 |
|---|---|---|---|
| D01 | accepted→propagating | `DeletionStore.start()`：两仓并行开始传播 | CX-S 侧先置 propagating 再发对端 |
| D02 | accepted→failed | `DeletionStore.reject_auth()`：授权范围为空 / 选择器非法 | `privacy_authorization_required` 403 |
| D03 | propagating→deleted | `DeletionStore.finish()`：两侧 ok + 旧 ref 全不可读 + `failures=[]` | 唯一进入 deleted 的路径（§4-R4） |
| D04 | propagating→failed | `DeletionStore.fail()`（无 `next_retry_at`） | `deletion_failed` 503 |
| D05 | propagating→pending_retry | `DeletionStore.fail(retry_at=…)` | `deletion_failed` 503 |
| D06 | failed→pending_retry | 调度器写入 `next_retry_at` | 回执其余字段不改写；`deletion_epoch` 只增不减（§4-R5） |
| D07 | pending_retry→propagating | 调度器到点重试 | `deletion_in_progress` 409 |
| D08 | pending_retry→failed | 重试仍失败且不再排期 | `deletion_failed` 503 |
| D09 | accepted→deleted（跳传播） | 状态机无此边 | `deletion_failed` |
| D10 | failed→deleted（跳重试） | 无此边 | `deletion_failed` |
| D11 | pending_retry→deleted（跳 propagating） | 无此边（§4-R4） | `deletion_failed` |
| D12 | deleted→propagating | 终态不可回退 | `deletion_failed` |
| D13 | deleted→pending_retry | 终态不得重排期 | `deletion_failed` |
| D14 | propagating→accepted | 不可回退初始态 | `deletion_in_progress` |

- R3（`propagating` 时 `next_retry_at` 或 `failures` 至少一个非空）在 schema 未强制，由 `DeletionStore` 显式拒绝（`compatibility_matrix.md` §4-R3）。
- R5（回执不得改写、`deletion_epoch` 只增不减、同 `deletion_id` 重复提交返回 `deletion_in_progress` 且不新建回执）落在 `DeletionStore.submit()`。

### 5.4 单活动锁与 TTL 清理

| 项 | 设计 |
|---|---|
| 锁粒度 | `(cx_agent_id, engine_slot)`；首版 q36 单活动 → `engine_slot` 恒 0（FR-10 "首版 q36 只允许单活动生成并显式加引擎级锁"） |
| 单活动判据 | 同一 key 下同时最多一个 `selected`/`committed` binding；第二个 E2 到达 → 409 `decision_binding_rejected`，`details.reason="single_active_violation"`，不排队、不覆盖 |
| precheck 是否受限 | E1 不受单活动锁限制（可签发多个 `prepared`），只有 commit 受锁；这样 CX-O 的多候选预检不被单活动约束误伤 |
| TTL 清理 | 1s 清扫：`prepared/selected` 过期 → `expired`；释放单活动锁；写审计一条 `sweep` 行 |
| 与 T9 的关系 | 引擎侧若已由 `request()` 独占主循环（`t9_bind_ack.md` G5/S6），T7 的单活动锁是**服务层显式化**，不是替代；两层同时成立才算 AC-8 "下一轮无残留" |

---

## 6. 错误码与 HTTP 映射

### 6.1 本服务可达码（全部取自 `errors.md` 38 码，**不新增**）

| code | HTTP | retry（逐码取值） | 触发点 | 端点 |
|---|---|---|---|---|
| `agent_mapping_missing` | 422 | `after_repair` | 映射表未命中 | E1 |
| `request_id_not_issued` | 409 | `after_repair` | 客户端自带/旧轨 id / 未命中 issued | E1/E2/E3/E6/chat |
| `intent_expired` | 409 | `rearbitrate` | issued 或 binding 过期 | E1/E2/E3 |
| `intent_state_version_stale` | 409 | `rearbitrate` | `state_version`/`intent_version` 回退（B14、旧 version 重放） | E1/E2 |
| `candidate_hash_mismatch` | 409 | `after_repair` | R1/R2/R3 任一 hash 不等 | E1/E2/chat |
| `a10_unavailable` | 409 | `after_repair` | attestation 缺失 / `verdict≠pass` / 来源缺 | E1/E2 |
| `a10_coverage_mismatch` | 409 | `after_repair` | `coverage.mode≠exact` 或 `spec_count≠1` | E1/E2 |
| `model_mismatch` | 409（+`parent_code=model_incompatible`） | `after_repair` | `model_tag` 不符 | E1/E2 |
| `compat_mismatch` | 409（+`parent_code=model_incompatible`） | `after_repair` | `compat_sha256` 不符 | E1/E2 |
| `model_incompatible` | 409 | `no` | 父码，不单独作 `code` | — |
| `unsupported_model_for_affect` | 409 | `no` | Qwen4 等不加载 q36 方向 | E1/E4 |
| `visual_tap_unsupported` | 409 / 能力字段 | `no` | 请求视觉 tap 但模型不支持 | E1/E4 |
| `units_exceeded` | 422 | `rearbitrate` | 编译 units > 64（`compiler.py:MAX_UNITS`） | E1 |
| `bipolar_both_sides` | 422 | `rearbitrate` | 正向冲突（既有码保留原名） | E1 |
| `independent_layer_mismatch` | 422 | `rearbitrate` | 层分组冲突 | E1 |
| `kappa_mismatch` | 422 | `rearbitrate` | kappa 口径与标定不一致 | E1 |
| `invalid_kappa` | 422 | `rearbitrate` | kappa 越界 | E1 |
| `motivation_event_invalid` | 422 | `no` | 契约违约（缺字段、NaN/Inf、`write_weight` 长度、TTL 超限、下发禁止字段） | E1/E2 |
| `decision_binding_rejected` | 409（生成前）/ 流错误（t0 后） | `safe_restart_once` | 非法迁移（B07-B12）、单活动冲突、`BIND_ERR`（B05） | E2/chat |
| `decision_deadline_exceeded` | 200 degraded / 引擎事件 | `safe_restart_once` | join 超时（T9b 产生，T7 只转写审计） | chat |
| `decision_stream_started` | 流错误 | `no` | R3 失败但已过首 token | chat |
| `motivation_persist_error` | 503 | `same_request_limited` | binding/issued 落盘失败 | E1/E2/E5 |
| `privacy_authorization_required` | 403 | `no` | 删除无授权 | E5 |
| `deletion_in_progress` | 409 | `poll` | 同 `deletion_id` 重复提交 | E5 |
| `deletion_failed` | 503 | `poll` | 删除失败 / 非法回执迁移 | E5 |
| `main_visual_unavailable` + 4 细分码 + `vision_handle_expired` | 4xx（细分码 400） | 逐码（父码 `after_repair`，细分码 `no`） | 含图 precheck 的视觉前置失败（T10 产生，T7 透传） | E1 |

### 6.2 不得外泄的内部原因

`t4_affect_mapping.md` §4.2 已定：`low_confidence` / `no_rule_matched` / `need_not_steer_mappable` / `need_absent` / `direction_unregistered` / `direction_uncalibrated` / `polarity_conflict` / `direction_not_in_affect_allowlist` / `trimmed_by_dirs_cap` **未登记在 38 码内**。T7 处置：

- 只写 `intent.reason`（≤2000 字符）、审计 `details.unavailable[]`、以及 `precheckResponse` 的空/少候选；
- **不得**作为 `error_code` 输出；要输出必须先登记 `errors.md` 并走 s0601（见 §8-未决 1）。

### 6.3 a10 全过滤时的响应形状（消解两个夹具的张力）

| 场景 | HTTP | 响应 | 依据 |
|---|---|---|---|
| 零候选（无规则命中 / 低置信 / 方向全被裁） | 200 | `{precheck:{steer_request_id,candidates:[],expires_at}, bindings:[]}`，`details.reason` | `mock/scenarios/ext/precheck.empty_candidates.json`（`error_code=null`、`chat_continues_null=true`） |
| 有候选但 `a10_status` 全非 `passed` | 409 | 新信封 `error_code = a10_unavailable`（或 `a10_coverage_mismatch`，取过滤器首因），`details.filtered_candidates[]`（含 `candidate_id`/首个失败码/`coverage` 摘要），响应体**不含** `precheckResponse`（因而也没有顶层 `bindings`） | `mock/scenarios/ext/precheck.a10_unavailable.json`（`http_status=409` 且 `precheck_accepted=true`、`binding_issued=false`、`null_continue_allowed=true`） |
| 部分候选可注入 | 200 | `bindings` 只对可注入候选签发，与 `precheck.candidates` **一一对应** | `precheckResponse.bindings` 描述（L255） |

- 注意两处硬约束：① 成功体里 `bindings` 必须与 `precheck.candidates` 一一对应，**不得**出现"candidates 有 2 条、bindings 只有 1 条"；全过滤情形**不构造** `precheckResponse`（下条），因此不得用"`candidates` 保留 2 条、`bindings` 给 `[]`"来表达过滤。
- **当前口径（2026-12-12 裁决，已闭合）**：**409 响应体不带 `precheckResponse`**。成功体只有一种形状 = `precheckResponse = {precheck, bindings[]}`（`motivation_v2.schema.json` L243-258），`precheck.candidates` 与 `bindings[]` 逐条对应；409 时改由 `details.filtered_candidates[]` 承载被过滤候选（含 `candidate_id`、首个失败码、`coverage` 摘要），`precheckResponse` 整体缺省。这样既不破坏 `precheckResponse` 的一一对应不变量，也不让 409 与 200 共用同一 schema。

### 6.4 审计字段

落点：`data/reports/affect_audit.jsonl`（追加写，30 天留存，遵循 FR-13 注入/审计回执行）。每行必含：

| 组 | 字段 |
|---|---|
| 关联 | `trace_id`、`turn_id`、`generation_round`、`session_id`、`steer_request_id`、`binding_id` |
| intent | `intent_id`、`intent_version`、`state_version`、`matrix_version`、命中的 `rule_ids[]` |
| agent | `cxo_agent_id`、`cx_agent_id`、`agent_id_source="mapping"`、`mapping_version` |
| A10 | `candidate_execution_hash`、`a10_attestation_id`、`report_sha256`、`a10_status`、`coverage{mode,spec_count,probe_count}`、`a10_cache_hit` |
| 方向哈希 | `dir_registry_sha256`、`calib_sha256`、`preset_sha256`、`mapping_ga_sha256`、`a10_probe_set_sha256`、`directions[{dir_id,dir_slot,vector_table_sha256}]` |
| 状态 | `from_status`、`to_status`、`engine_slot`、`single_active` |
| 决策 | `decision ∈ {inject, null, reject}`、`reason_code`、`degraded`、`degraded_reason` |
| ack（有则填） | `engine_request_id`、`applied`、`units`、`t4_ms`、`t5_ms`、`stream_started`、`ac14_proven` |
| 反泄露 | 禁止写入原文、原图、完整张量、API key（`errors.md` §4 末条） |

---

## 7. 测试计划

前置：先跑 `contracts/run_all_contracts.py`（契约不变式）与 `pytest -q`（`CX_STEER_SKIP_BUILD=1`），再做本节用例；真实引擎相关项按 T9c 口径另算，不进本节计数。

### 7.1 用例表（38 项）

| # | 用例 | 注入方式 | 期望 HTTP | 期望 `error_code` / 结果 |
|---|---|---|---|---|
| A1 | 双轨：旧轨无 `binding_id` | 旧请求体 | 200 | 无新字段，逐字段与基线一致 |
| A2 | 双轨：旧轨 `steer.request_id` 覆盖仍生效 | `steer.request_id=7` | 200 | `usage.steer_ack.request_id==7`（不变） |
| A3 | 双轨：旧轨 id 调 E2 | `binding_id` 用旧 id 构造 | 409 | `request_id_not_issued` |
| A4 | 双轨：E1 请求体自带 `steer_request_id` | 请求体注入 | 409 | `request_id_not_issued` |
| B1 | id 分配式 | 首次 E1 | 200 | `steer_request_id = epoch*1e9+1` |
| B2 | 重启不冲突 | 重启后 E1 | 200 | 新 id > 旧 id 且 epoch+1 |
| B3 | 同 version 重复 bind（重放） | 二次 E2 同 binding | 409 | `decision_binding_rejected` |
| B4 | 旧 `state_version` 重放 | 构造低 version | 409 | `intent_state_version_stale` |
| B5 | issued 过期后 bind | 等 TTL 后 E2 | 409 | `intent_expired` |
| B6 | 伪造超大 id | `steer_request_id=2**62` | 409 | `request_id_not_issued` |
| C1 | agent 未映射 | 映射表不含该 id | 422 | `agent_mapping_missing`（`retry=after_repair`） |
| C2 | 映射表为空 `{}` | 默认配置 | 422 | `agent_mapping_missing`（**不得**落 1） |
| C3 | 映射命中 | 正常表 | 200 | 审计含 `cxo→cx` 与 `mapping_version` |
| C4 | 映射变更 | 换表后重载 | 200 | 审计两条（from/to），旧值不再生效 |
| D1 | hash 复算一致 | golden q36 | 200 | `candidate_execution_hash == 40b7d0f4…b919` |
| D2 | 篡改 layer（报告不变） | `units[0].layer 31→30` | 409 | `candidate_hash_mismatch` |
| D3 | attestation 缺失 | 删报告 | 409 | `a10_unavailable` |
| D4 | coverage 包络 | `spec_count=2` | 409 | `a10_coverage_mismatch` |
| D5 | `write_weight` 长度不符（q4 截为 1） | 改制品 | 422 | `motivation_event_invalid`（`details.code=write_weight_length_mismatch`，R5 缺口） |
| D6 | 缓存命中但 sources 变 | 换 `calib_sha256` | 409 | `a10_unavailable`（缓存失效后重算不匹配） |
| E1 | prepared→committed 跳级 | 直接 E2 不 select | 409 | `decision_binding_rejected`（B07） |
| E2 | committed 回退 | 再写 prepared | 409 | `decision_binding_rejected`（B10） |
| E3 | expired→committed | 过期后 E2 | 409 | `intent_expired`（B13） |
| E4 | 单活动冲突 | 两个 E2 并发 | 409（一成一败） | `decision_binding_rejected`（`single_active_violation`） |
| E5 | TTL 清扫 | 等过期 | — | `status=expired` + 审计 `sweep` 行 |
| E6 | cancel 后再 bind | E6 → E2 | 409 | `decision_binding_rejected`（B12） |
| F1 | Qwen4 | 切档 | 409 | `unsupported_model_for_affect` |
| F2 | `model_tag` 不符 | 改 attestation | 409 | `model_mismatch` + `parent_code=model_incompatible` |
| F3 | `compat_sha256` 不符 | 改 compat | 409 | `compat_mismatch` + 父码 |
| F4 | 能力查询 `bind_ack=false` | 关开关 | 200 | `capabilities.bind_ack=false`，`ac14_proven=false` |
| G1 | 删除无授权 | 空授权范围 | 403 | `privacy_authorization_required` |
| G2 | 同 `deletion_id` 重复提交 | 二次 E5 | 409 | `deletion_in_progress`，回执不被改写 |
| G3 | 一侧删除失败 | 对端超时 | 503 | `deletion_failed` + `next_retry_at` 非空 |
| H1 | 方向未标定 | 清空 calib 层 | 200 | 该方向被过滤，`details.unavailable` 含内部原因（**不外泄码**） |
| H2 | 超增益 | `Σweight=1.6` | 200 | `gain_scaled=true`，等比缩放（**非错误**） |
| H3 | 客户端下发系数 | 注入 `alpha_abs`/`g_raw` | 422 | `motivation_event_invalid`（禁止字段） |
| H4 | 落盘失败 | 只读目录 | 503 | `motivation_persist_error` |
| H5 | 零候选 | 中性 episode | 200 | `bindings=[]`，`chat_continues_null` |

- 计数：A4 + B6 + C4 + D6 + E6 + F4 + G3 + H5 = **38 项**。
- 其中"重放/冲突/未映射/过期/超增益/未标定/A10 失效/模型不符/request id 伪造"9 个必测组分别落在 B3-B4 / E1-E4 / C1-C2 / B5 / H2 / H1 / D3-D4 / F1-F3 / B6+A3-A4。
- 断言口径：`bindings` 与 `candidates` 一一对应、`retry` 必须命中六值枚举、`parent_code` 只在两处出现；期望 hash 一律取 `fixtures/golden/*.sha256` 与 `t4_affect_mapping.md` §7.3 实测值，禁止手写。

### 7.2 不进入本节计数的项（属 T9c / T10 / T16）

引擎 `BIND_OK/BIND_ERR` 时序、`t4<t5`、首 token 受控缓冲、视觉主链路 GEN 前失败、真机 35B 因果对照 —— 分别由 T9c、T10、T16 覆盖；T7 只消费其结果并转写审计。

---

## 8. 明确未决

| # | 未决项 | 现状 / 已定部分 | 需裁决内容 | 阻塞 |
|---|---|---|---|---|
| 1 | precheck 是否返回初始 binding | **已裁决并经契约固化**：`precheckResponse = {precheck, bindings[]}`（`compatibility_matrix.md` §1、`motivation_v2.pyi` L115-119）；`precheckResult` 不含 binding，把 `bindings` 平铺进 `precheckResult` 即 422。**返回形状一律引用 `precheckResponse`，本文不再另立形状** | **已闭合（2026-12-12）**：全过滤 409 体**不带 `precheckResponse`**，用 `details.filtered_candidates[]` 承载（见 §6.3 末条） | 无（T7 实现前口径已定） |
| 2 | 能力查询字段集 | FR-15 要求 `text_steer/multimodal/visual_tap/decision_runtime/vllm/planned` + 模型与权重指纹 + 支持层 + agent 映射 + A10 状态；`unsupported_model_for_affect`/`visual_tap_unsupported` 定位为"409/能力字段"，但**无 schema 定义** | 字段名、是否复用 `steerAck`/`a10Attestation` 子结构、是否暴露映射表明文 | E4 落地 |
| 3 | 管理鉴权 | **已裁决（2026-12-12）：沿用本机管理 Key，非 loopback 需授权**。复用 `cx_s_admin_api_key_env`（默认 `CX_S_ADMIN_API_KEY`）与既有 `allow_non_loopback`（默认 false）：loopback 来源免鉴权，非 loopback 必须携带该 Key 且 `allow_non_loopback=true`，否则 403 拒绝。E1/E2/E5 三个写端点全部纳入同一鉴权；E3/E4/E6 沿用同一判定。**注意现状**：`admin_enabled` 只门控 `/v1/admin/*` 的注册，不得把它当作本组端点的开关 | 仅剩 TLS / 反代假定与 IP 白名单未定（不阻塞 E1/E2/E5 鉴权实现） | **已闭合**（鉴权口径） |
| 4 | 配置键缺口 | `motivation_v2_config.schema.json` 是 `additionalProperties: false`，且**无** `request_id_epoch_path` / `binding_ttl_s` / `affect_audit_path` / `agent_mapping_audit_path` 等键 | 新增键必改配置契约（s0601 + `public/BASELINE.json` 更新）；否则只能硬编码路径或复用 `request_cache_ttl_s` | T7 落地路径 |
| 5 | A10 缓存 TTL | 已有 `request_cache_ttl_s`（1-300，默认 300）语义为"短期判定/主模型请求缓存"（FR-13 行 3） | 是否复用该键做 attestation 缓存 TTL，或新增键 | 缓存策略 |
| 6 | 未标定 / 低置信等内部原因是否登记为错误码 | 38 码无 `direction_uncalibrated` 等；`t4_affect_mapping.md` §4.2 明令外泄前必须登记 | 首版"不外泄"已定；是否补码 | CX-O 展示口径 |
| 7 | 端点路径命名 | 本设计给出 `/v1/affect/*`；任何契约文档**未**冻结 HTTP 路径（`AffectClient` 只是 pyi Protocol） | 是否对齐 CX-O 既有 `/api/*` 前缀或改为 `/v1/motivation/*` | CX-O client（T8）联调 |
| 8 | `decision_binding_rejected` 的 HTTP 数值 | `errors.md` 该行写"生成前错误/流错误"，未给数字 | 生成前统一取 409？ | 测试断言（§7 E1-E4） |

---

## 9. 三段交接

### (1) 工程过程

1. 读 `core/motivation_v2.schema.json`：`precheckResult` / `precheckResponse` / `bindingCore` / `issuedBinding`（9+5 字段、6 态枚举）/ `deletionReceipt`（5 态 + 两处 allOf）。
2. 读 `core/motivation_v2_ext.schema.json`：`intent`（`ttl_s ≤30`、`expires_at` 无上界）、`directionChoice`、`a10Attestation`（`verdict↔a10_status` 四段 allOf）、`a10Coverage`（`mode=exact`、`spec_count==len(candidate_ids)` 由 T7 校验）、`steerAck`（`stream_started ⇒ t4_ms+t5_ms`）。
3. 读 `canonicalization.md`（排除字段精确 pointer 白名单、binary32 最短往返、§4.6 不补默认值、§4.8 join 前重算）、`compatibility_matrix.md`（14+14=28 条迁移、R1-R6、§1 响应形状、§未授权变更保护）、`errors.md`（38 码、六值 retry、四节 HTTP 包装、§4.2 内部原因不外泄）。
4. 读 `design/t4_affect_mapping.md`（G0-G10 门控、§6.4 两套哈希不可混用、§7.2 join 前 6 项校验、§7.3 篡改矩阵、R5/R6/R7 缺口）与 `design/t9_bind_ack.md`（`GBIND` + checkpoint、`on_fail` 由引擎决定、B05 来源、`bind_ack` 能力缺失时不得声称 AC-14）。
5. 读 `spec.md` FR-8/FR-9/FR-10 与 AC-7/AC-8（含故障语义矩阵 12 行）、`tasks.md` Task 7 描述与 TR-7.1/TR-7.2。
6. 读 `motivation_v2.pyi` 的 `AffectClient`/`DecisionRuntime` 签名与 `motivation_v2_config.schema.json` 的 `cx_agent_mapping`/`request_cache_ttl_s`/`cx_s_admin_api_key_env`/`allow_non_loopback`。
7. 只读核对 `cx_serve/app.py`（`next_request_id` L125-127、`chat_completions` L260-343、旧错误形态）、`cx_serve/steering.py::prepare`（L155 客户端覆盖、L148 `agent_id=1` 默认）、`mock/scenarios/ext/precheck.*.json`（两种 precheck 期望形状）。
8. 产出本文件（唯一新建文件）。

### (2) 交接状态

| 项 | 状态 | 说明 |
|---|---|---|
| 端点清单与职责（E1-E6） | `已闭合` | 6 个端点，含 B02 要求的 `cancel` |
| 与旧 direct 的双轨边界 | `已闭合` | 判据 = 顶层 `binding_id`；旧轨逐字段不变 |
| request id 分配式 / 防重放 / TTL / 重启 | `已闭合` | `epoch*1e9+counter`；缓存不落盘；epoch 损坏 fail-closed |
| 不读取客户端 id 的路径清单 | `已闭合` | §2.3 六行表 |
| agent 映射与审计 | `已闭合` | 空表=禁止注入；审计含 from/to/version |
| A10 hash 三处重算 + 缓存粒度/失效 | `已闭合` | 复用 t4 §7.3 向量；R5/R6 缺口显式登记 |
| 28 条迁移落点 | `已闭合` | 14 binding（T7 强制，T9 只承担 `bind_busy/late/duplicate`）+ 14 deletion |
| 单活动锁与 TTL 清理 | `已闭合` | `(cx_agent_id, engine_slot=0)`，1s 清扫 |
| 错误码/HTTP 映射 | `已闭合` | 26 行 / 31 个码（主视觉组 6 码合并在末行），全部引用 errors.md，不新增 |
| 审计字段 | `已闭合` | 9 组，含 trace/intent/request/A10/方向哈希 |
| 测试计划 | `已闭合` | 38 项，9 个必测组全覆盖 |
| §8 未决 8 项 | `部分闭合` | 1（409 信封张力）与 3（管理鉴权）已于 2026-12-12 裁决闭合；4（配置键缺口）、2（能力字段集）仍阻塞 T7 落地；5–8 为口径确认 |
| 本文件冻结 | `未闭合` | `draft-preview`，非契约 |
| GN-004 | `未发起` | 当前为 subagent 上下文，**无法拉起 GN-004**；请主线程在本产出上执行 GN-004 独立审查或人工替代审查，并落盘降级记录 |

### (3) 最终结果

- **产出物**：`c:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\design\t7_precheck_service.md`（本文件，唯一新建文件）。
- **未改动**：`contracts/core/*`、`contracts/mock/**`、`contracts/fixtures/**`、`public/**`、`cx_serve/**`、`cx_steer/**`、任何 `.schema.json`。
- **核心结论**：
  1. 6 个新端点即可覆盖 FR-8/FR-9 的 CX-S 侧职责，且 precheck 全程在 t0 之前，不驱动引擎；
  2. `steer_request_id = epoch*1e9 + counter` 是唯一能满足"重启不冲突 + 与旧小整数空间不相交 + 可判代次"的分配式，但**归属判定只靠 issued 缓存**，不靠数值范围；
  3. 28 条迁移的判定权在 T7（binding 记录只此一份），T9 只承担引擎侧 `bind_busy/late/duplicate`，二者不可互换；
  4. `precheckResponse` 的 `bindings` 必须与 `candidates` 一一对应；该张力已按 2026-12-12 裁决闭合为**「409 体不带 `precheckResponse`，被过滤清单走 `details.filtered_candidates[]`」**（§6.3 末条、§8-1）；
  5. 配置契约 `additionalProperties: false` 且缺 4 类键，是新端点落地的真实阻塞点（须 s0601）。
- **未闭合**：§8 的 8 项中，第 4（配置键）与第 2（能力字段集）项须在 T7 开工前裁决；第 1/3 项已裁决闭合。
- **阻断提示**：本文件为 subagent 产出，GN-004 未执行；交付人类前应由主线程补 GN-004 独立审查或人工替代审查并留痕。

---

## 裁决同步记录（2026-12-12）

> 依据人类 2026-12-12 裁决（判定头双轨并行对照 / 视觉先校准 / `mode` 与 `enabled`+`auto_start` 求交 fail-closed / 管理鉴权口径）做的同步。仅改写"未决项 / 假设 / 依赖"表述，**未改**端点清单、错误码表、测试用例、schema、夹具与源码。

| # | 同步点 | 落点 | 旧表述 → 现行口径 |
|---|---|---|---|
| S1 | precheck 返回形状引用契约 | §8-1、§9(3)-4 | 「`precheckResult` 不含 binding，平铺即 422」→ 明写**返回形状一律引用 `precheckResponse`**，本文不另立形状 |
| S2 | 409 信封 × `bindings`↔`candidates` 张力 | §6.3、§8-1 | 「本设计倾向…提请裁决」→ **当前口径**：409 体**不带** `precheckResponse`，用 `details.filtered_candidates[]`（含 `candidate_id`/首因码/`coverage` 摘要）；200 成功体保持一一对应 |
| S3 | 管理鉴权 | §8-3、§9(2) | 「E1/E2/E5 是否纳入同一鉴权未定」→ **沿用本机管理 Key**（`cx_s_admin_api_key_env`，默认 `CX_S_ADMIN_API_KEY`）+ `allow_non_loopback`（默认 false）：loopback 免鉴权，**非 loopback 必须授权**；`admin_enabled` 不是本组开关 |
| S4 | 交接状态同步 | §9(2)、§9(3) | 「§8 未决 8 项，1/3/4 阻塞」→「1/3 已闭合；4 与 2 仍阻塞」 |

**本文件仍冲突/未决**（同步后保留）：

| 项 | 内容 | 性质 |
|---|---|---|
| §8-4 | 配置键缺口（`additionalProperties:false`，缺 4 类键） | 未决（硬阻塞，须 s0601 + `public/BASELINE.json`） |
| §8-2 | `capabilities` 字段集无 schema | 未决（阻塞 E4） |
| §8-5~8 | A10 缓存 TTL、内部原因是否补码、`/v1/affect/*` 路径、`decision_binding_rejected` 的 HTTP 数值 | 未决（口径确认） |
| 双轨头 × 本文件 | 在线轨只跑 `choice-token`（`t6` §14），因此 E1 的 `intent` 语义来源单轨；`details` 里**不得**出现"离线 Pointer/Score 结果"当作在线候选依据 | **新增约束**：审计需能区分该轮 intent 来自哪条轨（在线轨恒为 `choice_token`），避免把离线全量 24 问结果误记为在线能力 |
| 视觉先校准 × E1 | 含图 precheck 的视觉前置失败按 §6.1 末行透传；**未校准图不再按"可降权融合"处理**，直接按 `t10a` §5.1 门槛拒绝 | **口径收敛**：与本文件既有 409/4xx 透传一致，无需新增码 |
