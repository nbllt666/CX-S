# 动机 v2 错误码与异常契约（draft-v1）

> `可重试` 列只允许六个受控枚举值，且**逐码唯一**：`no` / `same_request_limited` / `after_repair` / `rearbitrate` / `safe_restart_once` / `poll`。
> 表中不再允许 `是` / `否` / `视原因` / `有限` 等自然语言，也不再允许同一行承载多个码或同一码出现两种取值。

## 1. 错误码表（38 码）

| code | 产生方 | HTTP/承载 | 可重试 | 调用方动作 |
|---|---|---|---|---|
| `motivation_event_invalid` | CX-O | 422 | `no` | 修正事件；不得重试同一非法载荷 |
| `event_sequence_conflict` | CX-O | 409 | `no` | 以同 seq 的已存事件为准；禁止覆盖 |
| `event_gap_closed` | CX-O | 409 | `after_repair` | 补齐缺失 seq 后重新提交；记录缺口；不得跳过并假装完整 |
| `event_too_late` | CX-O | 409 | `no` | 保存为延迟审计或拒绝，不改当前状态 |
| `motivation_state_corrupt` | CX-O | 409/启动错误 | `no` | 隔离原文件，人工处理；禁止静默覆盖 |
| `motivation_persist_error` | CX-O | 503 | `same_request_limited` | 同一 request id 至多一次重试；未确认前不得认为事件已提交 |
| `privacy_authorization_required` | 两仓 | 403 | `no` | 停止对应采集/导出；不得以重试绕过授权 |
| `deletion_in_progress` | 两仓 | 409 | `poll` | 旧 ref 不可继续读取；按 deletion_id 轮询 |
| `deletion_failed` | 两仓 | 503 | `poll` | 按 deletion_id 轮询；显示 pending/failed，不得宣称 deleted |
| `jev_unavailable` | CX-S/评价器 | 503/降级事件 | `same_request_limited` | 同一 request id 至多一次；回退规则，本轮无判定注入 |
| `jev_invalid_output` | CX-S/评价器（内部评价层）→ provider（对外层） | **双轨**：内部评价层 `200 + jevResult.degraded=true`；对外 provider 层映射 `502`（见 §1.1） | `no` | 记录 `degraded_reason`（invalid_json/out_of_range/timeout/schema_mismatch）；不得把自由文本当概率 |
| `visual_tap_unsupported` | CX-S | 409/能力字段 | `no` | 视觉证据降级；主聊天是否可继续取决于主视觉链 |
| `main_visual_unavailable` | CX-S | 生成前 4xx/5xx | `after_repair` | 不得静默文本-only；须用户显式确认无图前提后重新预检 |
| `image_invalid` | CX-S 视觉入口 | 400 生成前 | `no` | parts 结构非法 / base64 解不开 / 图像解码失败；换图属新请求（新预检），不构成本码重试 |
| `image_too_large` | CX-S 视觉入口 | 400 生成前 | `no` | 原始字节 > 32 MiB 或 base64 > 44,739,244；压缩或换图后作为新请求重新预检 |
| `image_unsupported_type` | CX-S 视觉入口 | 400 生成前 | `no` | MIME 不在白名单；转换为白名单类型后作为新请求重新预检 |
| `images_unsupported` | CX-S 视觉入口 | 400 生成前 | `no` | parts 出现非 `text`/`image_url`，或图数 > 4；改 parts / 降图数后作为新请求重新预检 |
| `vision_handle_expired` | CX-S | 409 | `after_repair` | 重新编码或取得新授权后重新预检；禁止复用过期图像表示 |
| `decision_deadline_exceeded` | CX-S 引擎 | 引擎事件/200 degraded | `safe_restart_once` | join 取消；按残留确认结果恒等，或安全会话确认后仅一次 null 重启 |
| `decision_binding_rejected` | CX-S 引擎 | 生成前错误/流错误 | `safe_restart_once` | 安全会话确认后仅一次 null 重启；不得假定无残留 |
| `decision_stream_started` | CX-O/CX-S | 流错误 | `no` | 禁止整轮重试；按既有中断处理 |
| `intent_expired` | CX-O/CX-S | 预检 409 或内部丢弃 | `rearbitrate` | 旧 decision version 不执行；新 state/intent version 重新仲裁 |
| `intent_state_version_stale` | CX-O/CX-S | 409 | `rearbitrate` | 不允许旧 binding 重放；重新仲裁并递增 version |
| `agent_mapping_missing` | CX-O/CX-S | 预检 422/内部 null | `after_repair` | 补齐 `cxo_agent_id→cx_agent_id` 配置后重新预检；禁止回落 agent 1 |
| `request_id_not_issued` | CX-S | 409 | `after_repair` | 旧 direct request id 不能兑换新 binding；须走预检重新签发 |
| `candidate_hash_mismatch` | CX-S | 409 | `after_repair` | 重新编译并重出 A10 报告后重新预检；禁止认证后改写 units |
| `a10_unavailable` | CX-S | 409 | `after_repair` | 修复 A10 报告后重新预检；不注入，可 null 继续聊天 |
| `a10_coverage_mismatch` | CX-S | 409 | `after_repair` | 重新认证候选后重新预检；hash 匹配也不能覆盖不同执行制品 |
| `model_incompatible` | CX-S | 409 | `no` | 停用自动注入；同请求重发必然再失败，切换模型/方向属新请求（按新预检处理，不构成本码的重试） |
| `unsupported_model_for_affect` | CX-S | 409/能力字段 | `no` | 不加载 q36 方向；Qwen4 返回此码 |
| `units_exceeded` | CX-S | 422 | `rearbitrate` | 既有稳定码，不得改名；重新仲裁降低 units 数 |
| `bipolar_both_sides` | CX-S | 422 | `rearbitrate` | 沿用 CX-S 既有码；重新仲裁修正双向约束 |
| `independent_layer_mismatch` | CX-S | 422 | `rearbitrate` | 沿用 CX-S 既有码；重新仲裁修正层分组 |
| `kappa_mismatch` | CX-S | 422 | `rearbitrate` | 沿用 CX-S 既有码；重新仲裁重取 kappa 口径 |
| `invalid_kappa` | CX-S | 422 | `rearbitrate` | 沿用 CX-S 既有码；重新仲裁给出合法 kappa |
| `model_mismatch` | CX-S | 409 或既有等价状态 | `after_repair` | 保留旧码原文；切换模型/方向后重新预检；停用自动注入 |
| `compat_mismatch` | CX-S | 409 或既有等价状态 | `after_repair` | 保留旧码原文；修复合规 sha 后重新预检；停用自动注入 |
| `cx_s_unavailable` | CX-O | 内部熔断/普通聊天 fallback | `same_request_limited` | 同一 request id 至多一次；聊天端点正常时 null，整体不可用走既有 provider failover |

- 主视觉链失败组（父码 `main_visual_unavailable` + 4 个 400 细分码 `image_invalid` / `image_too_large` / `image_unsupported_type` / `images_unsupported` + 同组独立码 `vision_handle_expired`）的展开关系、旧 direct API 边界与"主视觉失败 vs 判定视觉失败"对照见第 5 节。

### 1.1 `jev_invalid_output` 双轨承载（人类裁决 D-15，2026-12-12）

同一个码在两层有**两种承载形态**，二者不是二选一，而是同一次故障的两个视图：内部评价层必须产出可被契约校验的降级结果，对外 provider 层必须把该结果映射为明确的失败状态。

| | 内部评价层（`motivation_v2.schema.json#/definitions/jevResult`） | 对外 provider 层（OpenAI 兼容端点） |
|---|---|---|
| HTTP | **`200`** | **`502`** |
| 失败表达 | `degraded=true`（缺省 false） | 响应体 `error.code` / 新域信封 `error_code` = `jev_invalid_output` |
| 必填字段 | `degraded=true` ⇒ `degraded_reason` **且** `probabilities_source` 同批必填 | `retry=no`；`parent_code` 不适用 |
| 结论字段 | `degraded_reason` ∈ `invalid_json` / `out_of_range` / `timeout` / `schema_mismatch` | 同一取值原样透出，不得改写 |
| 概率来源 | `probabilities_source` ∈ `model` / `rule` / `fallback` | 不得把回退概率伪装成 `model` |
| 使用方 | CX-S 内部（reducer / 事件投影）只消费这一层 | 外部客户端只消费这一层 |

映射规则（不得双向混用）：

1. **内部→对外**：评价器返回 `200 + degraded=true` 时，若该结果要作为对外响应体的判定结果，provider **必须**映射为 `502 + jev_invalid_output`，不得把降级结果当成功 200 透出。
2. **对外→内部**：502 只存在于对外层；内部调用链**不得**用 502 表达判定降级（内部一律 200 + `degraded=true`），否则 AC-4 的六类故障注入在 result 层无法给出确定断言。
3. **`degraded=false` 时**：`degraded_reason` / `probabilities_source` 可缺省（契约只收紧 `degraded=true` 一侧），但一旦出现 `degraded_reason` 即视为降级自述，与外层 502 的判定口径必须一致。
4. **词表分层**：`jevResult.probabilities_source` 的 `model` / `rule` / `fallback` 与事件投影层 `appraisalCreatedPayload.probabilities_source` 的 `model` / `deterministic_rule` / `manual` 分属两层，不得互相套用（前者是"评价器这一跳"，后者是"事件流里的来源标签"）。

## 2. 统一重试分类

| 枚举 | 判定含义 | 允许的重复次数 |
|---|---|---|
| `no` | 重发同一请求必然再次失败，且不存在"修复后重新预检同一请求"的合法路径 | 0 |
| `same_request_limited` | 同一 request id 允许再发，但至多一次 | 1 |
| `after_repair` | 存在明确可修复物（缺失 seq / 报告 / 配置 / 授权 / 编译产物），修复后必须重新预检而非原样重发 | 修复后 1 次预检 |
| `rearbitrate` | 必须用新的 state/intent version 重新仲裁，旧 version 不得重放 | 每个新 version 1 次 |
| `safe_restart_once` | 必须先由引擎确认会话可安全重建，然后仅一次 null 整轮重试 | 1（且需确认） |
| `poll` | 客户端不重发请求，只按 deletion_id 查询进度/终态 | 轮询无上限，重发为 0 |

- 表中"是"必须替换为上述枚举；不得把人工动作当成客户端自动重试。
- **重试类逐码取值，不按父子继承**：父子关系（如 `model_mismatch`/`compat_mismatch` → `model_incompatible`，`image_invalid`/`image_too_large`/`image_unsupported_type`/`images_unsupported` → `main_visual_unavailable`）只表达归类，不表达 `retry` 相同；消费方必须以本表逐码取值为准（例：4 个 image 细分码 `no`，父码 `main_visual_unavailable` 为 `after_repair`）。

### 2.1 历史歧义码的归属裁定

| code | 原值 | 裁定 | 理由 |
|---|---|---|---|
| `event_gap_closed` | 是，补缺失 seq | `after_repair` | "补缺失 seq"是可修复物，修复对象是缺口而非原请求 |
| `jev_unavailable` | 是，有限 | `same_request_limited` | 评价器不可用属可瞬时恢复；"有限"落为同 request id 一次 |
| `decision_deadline_exceeded` | 否（本轮） | `safe_restart_once` | 本轮禁止重试，但与 `decision_binding_rejected` 同属"安全会话确认后一次 null 重启"机制，归入该枚举 |
| `decision_binding_rejected` | 仅安全会话确认后一次 null 重启 | `safe_restart_once` | 与枚举定义逐字对应 |
| `deletion_in_progress` | 是 | `poll` | 客户端动作是查 deletion_id，不是重发删除请求 |
| `deletion_failed` | 是 | `poll` | 同上；服务端重排重试，客户端只轮询 |
| `main_visual_unavailable` | 视原因 | `after_repair` | 拆解"视原因"：无自动重试路径（同请求必然再失败）；唯一合法路径是用户显式确认无图前提后重新预检 |
| `model_mismatch` / `compat_mismatch` | `after_repair`/停止自动注入 | `after_repair` | "停止自动注入"是调用方动作不是重试类，已移入"调用方动作"列 |
| `request_id_not_issued` | 走预检申请 | `after_repair` | "走预检"即修复签发前提后重新预检；旧 request id 本身不可重发 |

## 3. 旧码到新域码映射表

| 旧码（CX-S 既有） | 新域父类 | 是否保留原码 | 新端点约束 |
|---|---|---|---|
| `units_exceeded` | 无独立父类（该码本身即新域码，不设中间父类） | **保留** | 新端点 `code` 原样输出 `units_exceeded`；禁止改名为 `steer_units_exceeded`，禁止另造同义词 |
| `bipolar_both_sides` | 无独立父类 | **保留** | 原样输出；沿用既有 422 语义 |
| `independent_layer_mismatch` | 无独立父类 | **保留** | 原样输出；沿用既有 422 语义 |
| `kappa_mismatch` | 无独立父类 | **保留** | 原样输出；沿用既有 422 语义 |
| `invalid_kappa` | 无独立父类 | **保留** | 原样输出；沿用既有 422 语义 |
| `model_mismatch` | `model_incompatible` | **保留** | 新端点输出 `code=model_mismatch`，并必须同时给出 `parent_code=model_incompatible` |
| `compat_mismatch` | `model_incompatible` | **保留** | 新端点输出 `code=compat_mismatch`，并必须同时给出 `parent_code=model_incompatible` |

- 两类关系不同：5 个 422 参数/语义码**不新增父类**，码本身即新域码；2 个 409 模型码以 `model_incompatible` 为父类，但 `code` 字段必须是旧码原文（provider 不得替换为新父类名）。
- **旧 direct API 响应不变**（`POST /v1/chat/completions` + `steer`）：继续返回 `{error:{code,message,...}}`，继续使用上述旧码原文与既有 400/422/409/恒等降级语义。本文件的枚举化与映射只约束契约文档与新域端点，不改旧端点字段名、不改旧码取值、不改旧 HTTP 状态码。任何对旧 direct 响应的改动都必须走 s0601 并由人类显式授权。

## 4. HTTP 包装与构造函数

- **旧 direct `/v1/chat/completions` 不改**：继续 CX-S `{error:{code,message,...}}`。
- **新 CX-S affect/precheck/binding/delete 端点**：使用版本化信封 `{schema_version:1,error_code,message,retry,trace_id,details?,parent_code?}`，`retry` 必须是第 2 节六值枚举之一；`parent_code` 仅在存在新域父类时出现（当前为 `model_incompatible` 与 `main_visual_unavailable` 两类父类）。
- **CX-O 新 motivation 端点**：沿用现有 `{success:false,error_code,message,details?}` 外层，并在 `details` 增加 `retry/trace_id`；旧响应字段不删除。
- provider 解析必须同时识别 CX-S 旧 `error.code`、CX-S 新 `error_code` 与 CX-O 顶层 `error_code`，并保留原码；不得为统一格式重写旧端点。

异常基类统一为 `MotivationV2Error(error_code:str,message:str,retry:str="no",details:dict|None=None)`，属性 `error_code/message/retry/details`；
`retry` 取值与第 2 节枚举一致，`details` 为 `dict|None`。禁止把内部堆栈、原图/原文或 API key 放入 details。

## 5. 主视觉链失败码组与视觉失败对照

### 5.1 码组与展开关系

主视觉链失败组共 6 码：父码 `main_visual_unavailable`、4 个 400 细分码（`image_invalid` / `image_too_large` / `image_unsupported_type` / `images_unsupported`）、同组独立码 `vision_handle_expired`。

| 关系 | 规则 |
|---|---|
| 父码保留为兜底 | `main_visual_unavailable` 不废弃，继续覆盖**无法细分**的主视觉链失败：编码器不可用（`ERR cannot load the vision encoder` / `ERR cannot read the image`）、单图 token 超 `max_tokens`、引擎拒收（无 `--vision` / pad 数不符 / `n_embd` 不符 / 提示以图结尾） |
| 细分码展开 | 失败原因能落到 4 个细分码之一时，新域端点**必须**输出细分码，并同时给出 `parent_code=main_visual_unavailable`（第 4 节信封）；不得只给父码 + `details.reason` 自然语言 |
| 不可细分的降级 | 细分码只在"图像校验/归一化"阶段成立。同一批非法图若因实现顺序先触发编码器/引擎错误，允许只输出父码并在 `details.cause` 带原始 `ERR` 文本，但必须可被判为同一失败族 |
| 重试不继承 | 4 个细分码逐码取 `no`（同请求必然再失败；换图/压缩/改 MIME/改 parts 都是**新请求**，按新预检处理，不构成本码的重试）；父码为 `after_repair`（用户显式确认无图前提后重新预检），两者不同（第 2 节末条） |
| 发生时点 | 全部在 t0 之前（编码/校验阶段）：任一细分校验不通过即不产生 `vision_handle`、不落 SVE、不发主 GEN |
| 旧 direct API 不涉及 | **本组不涉及旧 direct API**：`POST /v1/chat/completions` + `steer` 继续返回既有 `{error:{code,message,...}}` 与既有 400/422/409 语义，不输出这 4 个细分码、不输出 `parent_code`、不改旧状态码。本组只约束新 affect/precheck/视觉入口端点；任何把本组引入旧端点的改动须走 s0601 并由人类显式授权（第 3 节末条同口径） |

（细分码的触发原文见 `runtime/vision_protocol.md` §7.1；本文件为码取值与重试类的唯一真相源。）

### 5.2 主视觉失败 vs 判定视觉失败对照表

| 错误码 | 是否发主 GEN | 是否可文本重试 | 是否算主模型已看图 |
|---|---|---|---|
| `main_visual_unavailable` | 否（生成前拦截） | 否（须用户显式确认无图前提后重新预检，不得原样重发） | 否 |
| `image_invalid` | 否（生成前 400） | 否（换图属新请求） | 否 |
| `image_too_large` | 否（生成前 400） | 否（压缩/换图属新请求） | 否 |
| `image_unsupported_type` | 否（生成前 400） | 否（换白名单类型属新请求） | 否 |
| `images_unsupported` | 否（生成前 400） | 否（改 parts / 降图数属新请求） | 否 |
| `vision_handle_expired` | 否（409，无有效图像表示） | 否（重新编码或取新授权后重新预检） | 否 |
| `visual_tap_unsupported` | 是（主聊天继续） | 是（本轮文本-only 继续，不做视觉判定注入；`retry=no` 指不得重发同一请求） | 是（主视觉链未失败时） |
| `jev_unavailable` | 是（主聊天继续） | 是（同 request id 至多一次重试；本轮 null 判定） | 是（主视觉链未失败时） |

- 列口径：`是否可文本重试` 指该失败是否允许**退化为纯文本继续本轮**（聊天继续、无注入），不是第 2 节 `retry` 列；`retry` 以第 1 节逐码取值为准。
- 包含关系：主视觉失败**必然**导致本轮无视觉判定，反之不成立（没有图就没有视觉判定）；判定视觉失败不妨碍主聊天继续，本轮无判定注入（与 `runtime/vision_protocol.md` §7 同口径）。
- 不在本表内的 `decision_deadline_exceeded` / `decision_binding_rejected` / `decision_stream_started` 是判定**时序**码，不是视觉失败码：三码都发生在主 GEN 已接收图之后（`decision_stream_started` 时已过首 token），故主模型已看图；文本重试按各自 `safe_restart_once` / `safe_restart_once` / `no` 取值。
