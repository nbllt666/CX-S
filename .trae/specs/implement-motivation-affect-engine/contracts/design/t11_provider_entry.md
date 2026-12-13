# T11 全入口 provider 接入设计（草案 · 未实现 · 未冻结）

> **状态**：`draft-preview`。本文件是**设计草案**，不是契约、不是实现记录、不是验收依据。文中所有函数签名/字段均为**拟议**，仓库中尚不存在（`c:\CX-O\CX-O-SERVER\server\**` 当前对 `steer` 零命中，见 §1.4）。
> **修订记录**：`2026-12-12` 人类裁决落稿——外围入口**全部纳入**（DreamTalk 插话与续梦共用入口、直播 E19-A/E19-B、会议多 Agent），同时允许部分**非角色 LLM 请求显式不启用动机**（摘要、记忆管理、弹幕审核等）。据此 DreamTalk 口径 A/B/C 由"未决"改为"已裁决（A）"，E19 冻结为两条独立验收项，新增 §7.1.4 显式不启用清单与矩阵 E35，注入点定稿为 G1（G2 仅排除标记），未决项收敛为 3 条。
> **归属**：`.trae/specs/implement-motivation-affect-engine/contracts/design/`（非 `public/`、非三件套、不具契约效力）。
> **写前闸门**：s0401 判定 = `ALLOWED`（仅新建 1 个 md；未改 `public/**`、`.trae/rules/**`、任何 `.schema.json`、任何两仓源码）。
> **上游输入**：
> - `spec.md` FR-11（L127）/ AC-15（L308-315）/ FR-8~FR-10（L115-123）
> - `contracts/core/compatibility_matrix.md`（R1 旧 binding 不得唤醒、R2 唯一可执行态、§1 预检信封）
> - `.trae/documents/20261212_模块0_动机v2_T11入口基线与测试.md`（调用链行号、1338 passed 基线、4 处零覆盖）
> - `.trae/documents/20261212_模块0_动机v2入口普查.md`（E01–E34 / PROV-E 编号；**E35 弹幕审核为 2026-12-12 裁决新增，不在原普查内**）
> - `.trae/documents/20261212_模块0_动机v2_外围入口裁决事实.md`（DreamTalk 不可区分、直播两链路、`affect` 不存在、G1/G2/G3 候选）
> - `cx_steer/adapter.py`（`extract_steer` / `FORBIDDEN_STEER_FIELDS` / `_check_forbidden`）、`cx_serve/app.py`（`/v1/chat/completions`）
> **未做的事**：不写生产代码、不改 CX-O 任何文件、不改 schema、不跑真机、不动 `public/`。所有行号取自 2026-12-12 只读核对，T11 落地后必须重新核对。

---

## 1. 事实底座（只读核对，附行号）

### 1.1 CX-S provider 侧的硬契约（决定"必须发什么"）

| # | 事实 | 依据 |
|---|---|---|
| S1 | **每个请求必须带顶层 `steer`**：缺失即 400，`steer: null` ≡ `{"enabled": false}`；嵌套在子对象里不认 | `cx_steer/adapter.py:130-138`；`cx_serve/app.py:266` |
| S2 | `steer` 内出现系数类字段即 400（`alpha_norm/g_raw/alpha_abs/g/kappa/coeff_override/mode/k_add/opposite/opposite_id`），顶层 / `layers[]` / `dirs[]` 三层都查 | `cx_steer/adapter.py:32-43`、`:722-732` |
| S3 | 顶层**未知键不被拒绝**（只校验 `model`/`messages`/`steer` 与若干标量），但"不拒绝"≠"可透传" | `cx_serve/app.py:1431-1457`、`:1460-1470` |
| S4 | `messages[].content` **必须是字符串**，content parts（图片）当前直接 400 | `cx_serve/app.py:1450-1456` |
| S5 | `model` 必须逐字匹配服务侧 tag，否则 `model_mismatch` | `cx_serve/app.py:1431-1439` |
| S6 | 后端不支持真注入时 CX-S 侧已有 `steer_unsupported` 语义（`degraded=true`+`reason`） | `cx_serve/app.py:1364-1401` |

> S1 是本次设计最重要的约束：**"非 CX-S provider 不发 steer" 与 "CX-S provider 每轮必发 steer（可为 null）" 是两个反向要求**，不能用同一个默认值实现。当前 `VLLMClient` 的请求体（`core/llm/client.py:516-528`）没有 `steer`，即"把 vllm provider 指向 CX-S"今天必然 400。

### 1.2 CX-O 侧 6 个请求体组装点（决定"在哪里发"）

| 客户端 | 非流式 `chat()` | 流式 `stream_chat()` |
|---|---|---|
| `OllamaClient` | `client.py:191-209`（嵌套 `options`） | `client.py:301-317` |
| `VLLMClient` | `client.py:516-528` | `client.py:618-636` |
| `TRTLLMClient` | `client.py:838-849` | `client.py:923-932` |

三条共同事实：

1. 两个方法签名都是 `(**kwargs)`（ABC 在 `client.py:102`/`:107`），**未知键被静默吸收**——今天传 `steer=` 不报错也不生效，属"静默失效"，比报错更危险。
2. 全部走 `get_shared_http_client()`（`client.py:17`）单例，**client 实例被 `LLMFactory` 缓存**（`client.py:1037-1103`）并被 `ModelRouter` 单例持有（`core/model_router.py:209-221`）→ 任何"把 steer 存在 self 上"的实现都是跨请求污染。
3. 只有 `VLLMClient` 有 `top_p`/`lora_request` 透传先例（`client.py:523-528`），可作为 allowlist 实现的样板。

### 1.3 provider 判别现状（决定"谁是 CX-S"）

| 事实 | 依据 |
|---|---|
| provider 取值只有 `ollama` / `vllm` / `trtllm`，未知值只 `warning` 并返回 `None` | `core/model_router.py:177-207`、`config.py:411-422`（`provider: str` 自由字符串） |
| Agent 指定具体模型名时**硬编码 `LLMFactory.create_client("ollama", host=main_client.host, ...)`** | `chat_helpers.py:174-180` |
| 无任何 steer 能力位、无能力查询、无 `steer_unsupported` 上报 | 全仓 `steer` 零命中（`server/**` grep） |

结论：**"CX-S provider" 目前不存在，必须新增判别**（拟议 `provider: "cxs"`，见 §2.4），且必须同时修 `chat_helpers.py:174-180` 的硬编码，否则"具体模型名"的 Agent 永远落到 Ollama 分支、永远拿不到 steer。

### 1.4 现状：steer 完全不存在

`c:\CX-O\CX-O-SERVER\server` 全量 grep `steer` = **0 命中**。即 T11 不是"改一处透传"，而是"从零建立传输通道 + 15 处落点接线 + 36 行入口判定"。

---

## 2. 传输层设计（`core/llm/client.py`）

### 2.1 不变量（T11 实现与测试的判据）

| ID | 不变量 |
|---|---|
| INV-T1 | CX-S provider 的**每次** `chat`/`stream_chat` 请求体都含顶层 `steer` 键（dict 或 `null`），工具后续轮同样成立 |
| INV-T2 | 非 CX-S provider 的请求体**永不**含 `steer`，且该事实以 `supports_steer=False` + 一次性日志可被断言 |
| INV-T3 | steer 只能经**调用参数**下发，禁止挂在 client 实例上（`LLMFactory`/`ModelRouter` 单例共享） |
| INV-T4 | 顶层字段严格 allowlist：未列名键一律丢弃并计数，不进入 HTTP 体 |
| INV-T5 | 出现 `FORBIDDEN_STEER_FIELDS`（§1.1 S2）时**客户端先拦**，降级 `steer=null` + 审计，绝不把 400 送给用户 |
| INV-T6 | 请求体一旦序列化即被测试可捕获（mock transport 抓包或 capture decorator），不允许"只断言调用参数" |

### 2.2 顶层 allowlist（唯一口径）

```python
# 拟议：server/core/llm/steer_transport.py（新建，纯函数，可单测）
STEER_TOP_LEVEL_ALLOWLIST = frozenset({
    "model", "messages", "stream", "steer",                     # 必带
    "temperature", "max_tokens", "top_p", "tools",              # 既有可选
    "stop", "lora_request",                                     # 既有可选（lora 仅 vllm/cxs）
})
STEER_FORBIDDEN_INNER = frozenset({                             # 与 cx_steer/adapter.py:32-43 逐字对齐
    "alpha_norm", "g_raw", "alpha_abs", "g", "kappa",
    "coeff_override", "mode", "k_add", "opposite", "opposite_id",
})
```

规则：

- **CX-S provider**：先按 allowlist 组装 → 再无条件写 `body["steer"] = steer_payload_or_None`（INV-T1，`None` 也要写）。
- **非 CX-S provider**：保持现有行为**逐字节不变**（`OllamaClient` 的 `options` 嵌套、`TRTLLMClient` 的字段集都不动），只多一步"若 kwargs 里出现 `steer` 则丢弃 + 记 `steer_unsupported`"。
- `images`、`session_id`、`agent_config`、`trace_id`、`debug` 等**永不在 allowlist 内**（今天它们能被 `**kwargs` 吞掉，一旦 allowlist 落地即被显式拒收，属行为收紧但只影响内部调用方）。
- `messages` 与 `steer` 之上**不做任何内容改写**（不改 messages、不搬进 system）——消息侧注入是 G1 的事（§5），两条通道开关独立（FR-12 三个独立开关）。

### 2.3 签名扩展

```python
# ABC（client.py:102 / :107）
class LLMClient(ABC):
    supports_steer: bool = False                     # 类属性默认 False，非 CX-S 恒 False

    @abstractmethod
    async def chat(
        self, messages: List[Dict], stream: bool = False, *,
        steer: Optional[Mapping[str, Any]] = None, **kwargs
    ) -> LLMResponse: ...

    @abstractmethod
    async def stream_chat(
        self, messages: List[Dict], *,
        steer: Optional[Mapping[str, Any]] = None, **kwargs
    ): ...

@dataclass
class LLMResponse:                                   # client.py:40-50
    ...
    steer_ack: Optional[Dict] = None                 # 新增，默认 None（不破坏既有构造）
```

要点：

1. `steer` 用**关键字专用**（`*` 之后），与 `**kwargs` 共存合法，避免与既有位置参数冲突。
2. 三个 client 各 2 个方法共 6 处都要受改；为免三份复制，把组装抽成 `assemble_request_body(kind, base, kwargs, steer, supports_steer)` 纯函数，client 只负责把 `base` 传进去。**这是单测的主要抓手**（§6.1）。
3. `LLMResponse.steer_ack` 只是通道预留：CX-S 流式 ack 帧格式尚未冻结（依赖 T9b `steerAck`/`bindingStatus`），**T11 只断言请求体，不断言 ack 回读**；ack 回读登记为 `当前不可判定`。

### 2.4 "谁是 CX-S" 的判别

```yaml
# 拟议（CX-O config schema 变更，须单独授权，本文件不实施）
models:
  main:
    provider: "cxs"          # 新增枚举值；其余字段沿用 vllm 语义（host/model/context_window/top_p）
```

- `ModelRouter._create_client`（`core/model_router.py:177-207`）增 `cxs` 分支 → `VLLMClient(..., steer_capable=True)`；**不新建第 4 个 client 类**（CX-S 的 `/v1/chat/completions` 与 vLLM 同为 OpenAI 兼容，差异只在多一个顶层字段）。
- `chat_helpers.get_llm_client_for_agent`（`chat_helpers.py:147-184`）两处修正：具体模型名分支的硬编码 `"ollama"` 改为"跟随 main 的 provider"；`LLMFactory.create_client` 的缓存键（`client.py:1078-1087`）必须并入 `supports_steer`，否则同一 host 的 vllm 与 cxs 实例会互串。
- 兼容性：`provider` 为自由 `str`（`config.py:412`），新增取值不会让旧 `config.json` 启动失败；旧配置行为零变化。

### 2.5 非 CX-S provider 的"显示 unsupported"

INV-T2 的"显示"落三处，**不做 UI**：

1. `client.supports_steer == False`（供 T8/仲裁层与 T13a 读取）；
2. 首次剥离时 `logger.info("[steer_unsupported] provider=%s model=%s", ...)`，同实例去重（避免每轮刷屏）；
3. 组装函数返回 `SteerAssembly(steer_sent=False, dropped_keys=[...])`，由调用方写入既有诊断通道（`live_feedback` 那类静默降级，`handlers/chat.py:189-196` 可作范式）。

### 2.6 工具后续轮如何携带（传输层职责边界）

传输层**不判断轮次**：`stream_chat(messages=..., tools=round_tools, steer=<本轮 steer>)`，每轮由调用方传入当轮 `steer`。理由：

- `core/chat/stream.py:74` 已经用 `round_tools = tools if state.llm_rounds == 1 else None` 表达"第二轮不带工具"，轮次语义在**调用方**，不在传输层；
- 若传输层缓存/复用上一轮 steer，直接违反 `compatibility_matrix.md` R1（旧 binding 不得唤醒）；
- 传输层唯一的轮次相关动作是**断言**：`steer` 为 None 而 `supports_steer` 为 True 时不得拒绝（`null` 是合法值），只记 `steer_null=true`。

### 2.7 失败语义（与 FR-10 对齐）

| 情形 | 传输层行为 |
|---|---|
| 首 token 前 CX-S 返回 400（steer 形状非法） | 不改写请求体重试；上抛 `LLMResponse(finish_reason="error")`，由轮次层决定是否 `steer=null` 整轮重试一次（§3.6） |
| 首 token 前 503（引擎不可用） | 同上，轮次层按 T8 熔断策略降级为 `null` |
| 流已开始后断流 | 走既有错误路径（`client.py:646-654`/`:371`），**禁止**透明整轮重试 |
| 非 CX-S provider 收到 `steer` | 剥离 + `steer_unsupported`，请求照常成功（不得因此失败） |

---

## 3. 每 `generation_round` 的上下文规则

### 3.1 术语（与 FR-9 一致，不得混用）

| 名 | 归属 | 生命周期 | 谁分配 |
|---|---|---|---|
| `turn_id` | 一轮用户/外部触发 | 从用户输入到该轮全部生成结束 | CX-O |
| `generation_round` | **一次真实 provider 生成** | 该次 `chat`/`stream_chat` | CX-O（`state.llm_rounds` 已在此语义上） |
| `steer_request_id` | 一次预检 | 该 round | **仅 CX-S 预检服务**（CX-O 不得自造/复用） |
| `state_version` | 观测状态版本 | 工具结果入库后递增 | CX-O 事件层（T3） |
| `intent_id` / `intent_version` | 决策 lineage / 决策版本 | lineage 跨 round，version 每轮递增 | T8 仲裁 |
| `binding_id` | 某 round 的签发记录 | 单 round | CX-S |

### 3.2 规则

| ID | 规则 |
|---|---|
| R1 | 每次真实模型生成（含流式工具循环每一轮、非流式工具后续轮）都**新申请** `steer_request_id`；禁止复用上一轮 ID（`compatibility_matrix.md` R1） |
| R2 | 工具结果必须先作为新观测事件发布并推进 `state_version`，**再**发起下一轮预检（FR-10 末段） |
| R3 | 同 turn 内允许复用 `intent_id` lineage 与已认证 `candidate_execution_hash`，但必须重新仲裁并递增 `intent_version`，签发**绑定当前 `state_version` + 新 round + 新 request id** 的新 binding |
| R4 | 旧 binding（`committed/rejected/cancelled/expired`）不得重放；重放按 `intent_state_version_stale` / `decision_binding_rejected` 拒绝 |
| R5 | 只有 `status=committed` 的 binding 可作为注入依据（R2 唯一可执行态）；`prepared/selected` 一律 `steer=null` |
| R6 | 预检/仲裁未就绪或失败 → 当轮 `steer=null` 且照常生成（不得阻断聊天） |
| R7 | 首 token 前失败且 join 未提交 → 允许 `steer=null` **整轮重试一次**（`retry_count=1`，round 号不递增，`steer_request_id` 重新申请）；流开始后禁止 |
| R8 | 首版单活动轮：同一 agent 同时只允许一个活动 `turn_id`；非主模型（summary/memory/dream）不作为 round 主体 |

### 3.3 流式落点（`core/chat/stream.py`）

```python
for _ in range(max_tool_rounds):                 # :71
    state.llm_rounds += 1                        # :72  ← 已等价 generation_round
    round_tools = tools if state.llm_rounds == 1 else None   # :74
    steer = await steer_ctx.round(state.llm_rounds, messages)  # 【新增】R1+R2+R3+R6
    async for chunk in llm.stream_chat(          # :78-83
        messages=messages, temperature=..., max_tokens=...,
        tools=round_tools, steer=steer,          # 【新增】
    ):
```

- 新增 1 个可选参数 `steer_ctx: Optional[SteerContext] = None`（`stream.py:44-54` 签名末尾），缺省时行为**逐字节不变**（便于灰度与旧测试全绿）。
- 工具执行段 `:122-139` 之后由 `steer_ctx` 内部完成"事件发布 → `state_version`++"，调用方不再手写。
- `MAX_TOOL_ROUNDS=5`（`stream.py:28`）→ 同 turn 最多 5 个 round、5 个 request id，测试按 1/2/5 参数化（§6）。

### 3.4 非流式落点（4 处，各自独立）

| 落点 | 位置 | 动作 |
|---|---|---|
| HTTP 非流式工具后续 | `api/routers/chat.py:194-201`（`execute_tool_calls_async` → `:199 llm.chat`） | round 2，新 request id + 新 state_version |
| WS 非流式工具后续（唯一实现） | `handlers/chat.py:179-186`（`_process_tool_calls`，`llm.chat` 在 `:184`） | 同上；E11 与 E12 共用此函数，差异只在首轮调用点 |
| 语音二次生成 | `handlers/audio.py:1065`（`TypeError` 降级 `:1069`） | round 2；必须断言命中的是 `:1065` 完整参数版本 |
| 会议模型直呼 | `core/meeting/coordinator.py:606` | round 1（该链路无工具轮） |

非流式没有"天然轮次计数器"，需由 `SteerContext` 提供 `next_round()`；`_process_tool_calls` 需扩参 `steer_ctx`（现签名 `(tool_calls_buffer, messages, llm)`，`handlers/chat.py:179`）。

### 3.5 与 T8/T9 的接口边界

```python
# 拟议：server/core/llm/steer_context.py（新建）
class SteerContext:
    async def begin(self, *, cxo_agent_id, session_id, turn_id) -> None
    async def round(self, round_index: int, messages: list) -> Optional[dict]  # 返回可直接下发的 steer 体
    async def on_tool_results(self, results: list) -> None   # 发布事件 + state_version++
    async def close(self) -> None
```

- `SteerContext` **只**调用 T8 暴露的客户端（预检/仲裁/降级），**不**直接调 CX-S；`steer_request_id` 的申请一律经 T8。
- 开关：`off/observe/shadow/enabled`（FR-12）在 `SteerContext` 内一次判定；`shadow` 时返回 `None` 但保留审计（AC-15 "shadow 的最终 messages/TTS 也符合 AC-6"）。
- **本文件不定义这些实现**，只固定"每次 provider 调用前必须有 `steer` 入参、该入参只能来自当轮 `SteerContext`"。

### 3.6 空/缺失策略矩阵

| `supports_steer` | `SteerContext` | 请求体 `steer` | 用户可见后果 |
|---|---|---|---|
| False | 任意 | **不出现该键** | 无变化；`steer_unsupported` |
| True | 未接线（旧路径） | **必须写 `null`** | 行为等价"不注入"（S1：不能缺） |
| True | shadow | `null` | 与基线一致（AC-6） |
| True | enabled 且 binding=committed | 完整 steer dict | 真注入 |
| True | enabled 但 binding 非 committed / 仲裁失败 | `null` | 不注入，不阻断 |

---

## 4. 入口矩阵（E01–E35，36 行）

> 图例：**接入方式** `A`＝经共享 `generate_chat_stream`（唯一注入点，自动获得轮次）；`B`＝直连 client 且 messages 来自 `build_messages`（需显式插 `SteerContext`）；`C`＝直连且 messages 手工装配（需插入 scope，可能需新建装配）；`D`＝排除注入（仅保留调用点证据）。
> **工具轮**列：`首+后`＝首轮带 tools 且存在后续生成；`否`＝单次生成；`—`＝不适用。
> **纳入性质**：`纳入`＝无条件注入；`条件性纳入`＝只有前置运行条件满足时才发 provider 请求，未满足时必须断言"零请求"而非静默通过；`排除`＝显式不启用动机（§7.1.4）。
> 矩阵 36 行 = E01–E34（34 项）+ E19 拆为 A/B 两行 + 新增 E35（弹幕审核）= 36 行。
> 计数（§6.5 同口径）：**纳入 23 行 + 条件性纳入 1 行（E19-B）+ 排除 12 行**。

| ID | 入口 / 触发 | 传输落点（文件:行） | messages 装配 | 工具轮 | 接入方式 | 测试 ID |
|---|---|---|---|---|---|---|
| E01 | `POST /api/chat` | `api/routers/chat.py:190`（首轮）/ `:199`（工具后续） | `build_messages` `:177` | 首+后 | B（纳入） | PROV-E01a / PROV-E01b |
| E02 | `POST /api/chat/stream` | `api/routers/chat.py:229` → `:85` → `core/chat/stream.py:78` | `build_messages` `:270` | 首+后（≤5） | A（纳入） | PROV-E02 |
| E03 | WS `/ws/{agent_id}` | `api/routers/websocket.py:18-54` → manager 分派 | 取决于命中 action | 取决于 action | A/B（纳入） | PROV-E03 |
| E04 | WS `/ws` | `api/routers/websocket.py:70-105` | 同上 | 同上 | A/B（纳入） | PROV-E04 |
| E05 | WS `/ws/chat` | `api/routers/websocket.py:117-159`（**非订阅端点**，路由实测已证） | 同上 | 同上 | A/B（纳入） | PROV-E05 |
| E06 | 旧 type `chat` | `core/websocket/handlers.py:128` | `build_messages` `:119` | 否（不传 tools） | B（纳入） | PROV-E06 |
| E07 | 旧 type `chat_stream` | `core/websocket/handlers.py:248` | `build_messages` `:236` | 否（不传 tools） | B（纳入） | PROV-E07 |
| E08 | action `chat.message` | `handlers/chat.py:219`（tools `:217`） | `build_messages` `:216` | 首+后 | B（纳入） | PROV-E08 |
| E09 | action `chat.stream` | `handlers/chat.py:270` → `stream.py:78` | `build_messages` `:265` | 首+后 | A（纳入） | PROV-E09 |
| E10 | action `chat.multimodal` | `handlers/chat.py:325`（tools `:323`） | `build_messages(images)` `:322` | 首+后 | B（纳入） | PROV-E10 |
| E11 | 非流式工具后续（chat.message 分支） | `handlers/chat.py:184`（`_process_tool_calls`，由 `:224` 进入） | 复用首轮 messages | 后 | B（纳入） | PROV-E11 |
| E12 | 非流式工具后续（multimodal 分支） | 同 `:184`（由 `:330` 进入） | 同上 | 后 | B（纳入） | PROV-E12 |
| E13 | 流式共享工具循环 | `core/chat/stream.py:44-83` | 由调用方提供 | 首+后 | A（纳入） | PROV-E13 |
| E14 | 全双工语音首轮 | `handlers/audio.py:931`（tools `:935` 恒注入） | `build_messages(is_realtime_voice=True)` `:911` | 首 | B（纳入；**动机文本不注入**，见 §7.3-3） | PROV-E14 |
| E15 | 语音工具二次生成 | `handlers/audio.py:1065`（降级 `:1069`） | 复用首轮 messages | 后 | B（纳入；**动机文本不注入**，同 §7.3-3） | PROV-E15 |
| E16 | ACP 自动回复 | `core/acp/manager.py:1135` → `stream.py:78` | `build_messages(acp_context)` `:1108` | 首+后 | A（纳入） | PROV-E16 `[缺口]` |
| E17 | 自主规划 | `autonomy/core/planner/action_planner.py:141` / `:167` | 自建 | 否 | **D**（规划 JSON 非角色回复；动机上下文由 T12 `prompt_context` 承接） | PROV-E17（负向） |
| E18 | 自主发帖 / 直播文案 | `autonomy/action/social/poster.py:189`（`_generate_draft` `<180`）/ `autonomy/action/live/streamer.py:107`（`prepare_script` `<86`） | 自建 | 否 | C（纳入） | PROV-E18 |
| E19-A | 直播文本回复（`/ws/live` `text`，直连 `live_client`） | `services/live_client.py:594` | `build_messages` `:587` | 否 | B（纳入·无条件） | PROV-E19A |
| E19-B | 直播弹幕 → 会议协调器 | `live_client.py:345`→`:395`→`coordinator.py:300`→`:576`→`:606` | 内联临时 messages `:606-612` | 否 | C（**条件性纳入**：`coordinator.py:309` 要求 `IN_MEETING && audience_enabled`，后者默认 `False`（`config.py:1111`）→ 默认态无 AI 回复；见 §7.1.2） | PROV-E19B（含默认态零请求断言） |
| E20 | 会议 `POST /meeting/{room}/speak` | `api/routers/meeting.py:199`（分支 `:209`/`:220`）→ `coordinator.py:576` | 三分支见下 | 否 | C（纳入；多 Agent 场景一并纳入） | PROV-E20a / E20b / E20c |
| E21 | DreamTalk（用户插话 + 继续做梦**共用入口**） | `api/routers/dreamtalk.py:163` → `service.interject` → `dialogue.py:198/210/269/322` → `adapters/llm.py:115` | 自建（`build_messages` 在 `dialogue.py:295`，只吃 `DreamContext`） | 否 | C（纳入·已裁决口径 A，§7.1.1） | PROV-E21（插话/续梦两变体均断言存在） |
| E22 | AnythingLLM OpenAI 兼容 | `anythingllm.py:395` → `:425`（流式）/ `:454`（非流式） | **请求体自述** `:409`（不经 `build_messages`） | 否 | C（纳入） | PROV-E22a / E22b |
| E23 | workspace `/chat` | `anythingllm.py:608` → `:632` | `_build_messages_for_chat` `:327` → `build_messages(include_hidden_prompts=False)` `:228-235` | 否 | B（纳入口径未决，§7.2-1） | PROV-E23 `[缺口]` |
| E24 | workspace `/stream-chat` | `anythingllm.py:649` → `:694` | 同上 | 否 | B（纳入口径未决，§7.2-1） | PROV-E24 |
| E25 | `POST /memory-agent/chat/stream` | `api/routers/chat.py:355` → `:423` → `:85` | 手工拼 `:398-411` | 首+后 | **D**（显式不启用，§7.1.4：G2 传 `False`） | PROV-E25（负向） |
| E26 | `POST /summary-agent/chat/stream` | `chat.py:464` → `:568` → `:85` | 手工拼 `:533-549` | 首+后 | **D**（显式不启用，§7.1.4：G2 传 `False`） | PROV-E26（负向） |
| E27 | `POST /memory-chat` | `memory_chat.py:83` → `memory/conversation.py:84` → `:605 llm_client.generate(prompt)` | 非 chat 语义 | — | **D**（独立入口，§7.1.4） | PROV-E27（负向） |
| E28 | 记忆二级/归档/情绪/图谱 | `secondary_router.py:363/522/746/860/939/997`、`archiver.py:312/546`、`emotion.py:213`、`graph_mixin.py:245` | 自建 | — | **D**（独立入口） | PROV-E28（负向） |
| E29 | 上下文摘要 / 工具摘要 | `api/routers/context.py:257`、`core/tools/summary_tools.py:620/1047` | 自建 | — | **D**（独立入口） | PROV-E29（负向） |
| E30 | Dream 后台生成/总结/确认 | `dream/summarizer.py:222`、`generator.py:112`、`confirmation.py:157` | 自建 | — | **D**（独立入口，§7.1.4） | PROV-E30（负向） |
| E31 | 打断判定 | `services/interrupt_llm.py:90` | 自建 | — | **D**（独立入口，§7.1.4） | PROV-E31（负向） |
| E32 | 日记 / 反思 | `autonomy/reflection/diary/generator.py:127` | 自建 | — | **D**（独立入口） | PROV-E32（负向） |
| E33 | 插件上下文 LLM | `core/plugins/context.py:113-117`（`PluginLLMContext.chat`） | 自建 | — | **D**（插件上下文非角色表达，沿既有排除口径；不属 §7.1.4 六项） | PROV-E33（负向） |
| E34 | LLM 工具调用辅助 | `core/llm/tools.py:110-119`（`chat_with_tools`） | 由调用方提供 | — | **D**（归父轮，不独立成项） | 并入 PROV-E01/E08/E11 断言 |
| E35 | 弹幕审核（当前为规则化防火墙） | `services/live_client.py:360` → `services/firewall.py:108`（**今日不发 provider 请求**；若将来引入 LLM 审核，须另立审核入口） | 不适用（无 messages） | — | **D**（显式不启用，§7.1.4） | PROV-E35（负向 + 零请求断言） |

### 4.1 E20 三分支（同一行拆解）

| 分支 | 位置 | 是否向 provider 发请求 | 测试 |
|---|---|---|---|
| 注入 `responder` | `coordinator.py:587-591` | 取决于注入者（多为测试） | PROV-E20c（已有） |
| `agent.session.speak` | `coordinator.py:593-600` | 间接（`speak` 内部若走 LLM 则需再追一层） | PROV-E20b `[缺口]` |
| 模型直呼 | `coordinator.py:602-616`（`chat` 在 `:606`） | **是**（唯一确定发请求分支） | PROV-E20a `[缺口]` |

### 4.2 E21 一条入口两种语义（已裁决：统一纳入，见 §7.1.1）

`dialogue.py:204-209` 只在 `content` 非空时追加 `awakened` 回合；空内容（"继续做梦"）**不追加任何回合**直接进 `_run_round`。两种语义共用 `dialogue.py:322` 同一个 `client.chat`，**调用点层面不可区分**——这也是裁决"不区分、统一纳入"的直接原因。矩阵按"一行 + 测试两变体（插话 / 续梦）均断言 `steer` 存在"处理。

### 4.3 E19-B 条件性纳入的运行条件

`coordinator.py:309` 的守卫是 `room.state == RoomState.IN_MEETING and room.audience_enabled`；`audience_enabled` 默认 `False`（`config.py:1111`，`meeting.py:89`、`room.py:46` 同默认），且需 `POST /meeting/{room}/audience`（`coordinator.py:485`）显式开启。因此 E19-B 默认态**连 provider 请求都不会发**——测试必须断言"零请求"，不得以"没有 steer 可断言"静默通过。

---

## 5. 注入点：G1 vs G2

> 本节讨论的是**动机文本进 prompt**（消息侧），与 §2 的 `steer`（结构化字段）是两条独立通道，开关互不复用。

### 5.1 两候选

| | G1 `prompt_builder.build_messages`（`prompt_builder.py:313-325`） | G2 `_generate_chat_events`（`api/routers/chat.py:77`） |
|---|---|---|
| 覆盖链路 | 主聊天 `handlers/chat.py:216/265/322`、HTTP `api/routers/chat.py:177/270`、直播 A `live_client.py:587`、语音 `audio.py:911`、旧 WS `core/websocket/handlers.py:119/236`、ACP `acp/manager.py:1108`、AnythingLLM `anythingllm.py:228` | 仅 `api/routers/chat.py` 的三个调用者（E02、E25、E26） |
| 排除语义 | memory-agent / summary-agent **天然排除**（手工拼 messages，不经 G1，`chat.py:398-411`/`:533-549`） | **显式排除**（两处传 `False`） |
| 改动面 | 1 函数签名 + 1 处调用点注入（内部 3 个分支各 1 行） | 1 函数签名 + 2 处调用 + 调用方逐层透传（`stream.py` 还要扩参） |
| 语音热路径 | 取决于落点（见 5.2） | 不经过（`chat.py` 不走语音） |
| ACP | 取决于落点（`acp_context` 分支 `:367-384` **提前 return**） | 不经过 |
| 与"显式声明"审计 | 弱（靠"没走这条路"作证） | 强（代码里有 `False`） |

### 5.2 G1 的三个具体落点（决定"谁被注入"）

| 落点 | 位置 | 覆盖 | 不覆盖 | 风险 |
|---|---|---|---|---|
| **G1-a** system 早段 | `:357-360` 之后（任何早退之前） | 全部（主聊天/语音/ACP/AnythingLLM） | — | **破坏 vLLM prefix cache**：把易变段插到 system 前缀前部，`REALTIME_VOICE_PROMPT_PADDING`（`:392-401`）的补足策略失效，语音 TTFT 直接恶化 |
| **G1-b** 记忆注入位 | 实时 `:415-416` / 默认 `:459-460` | 主聊天、语音、AnythingLLM(E23/E24) | **ACP**（`:367-384` 早退）、memory/summary（不走 G1） | 语音被注入（热路径） |
| **G1-c** 非实时默认分支 + ACP 分支各一行 | `:459` 附近 + `:367-384` 内新增一行 | 主聊天、AnythingLLM、ACP | **语音**（`is_realtime_voice` 早退 `:392-428`） | 与"语音不注入"的口径绑定；若日后要注入语音需改落点 |

### 5.3 定稿（2026-12-12 裁决）

**G1 `prompt_builder.build_messages` 为唯一主注入点，落点取 G1-c；G2 仅作显式排除标记，不承担注入职责。**

1. 覆盖面是 G2 的 4 倍以上，G2 连 E08/E09、E06/E07、E14、E19-A 都覆盖不到；以其作为唯一注入点会**结构性漏掉 8 条纳入链路**。
2. memory-agent / summary-agent 在 G1 下天然排除（不经 `build_messages`，`chat.py:398-411`/`:533-549`），但**仍必须**在 G2 上显式传 `False`，以便把"排除"从"靠没走这条路"升级为代码内可审计的事实（§7.1.4）。
3. G1-c 把语音实时分支排除在热路径之外，规避性能风险；`is_realtime_voice` 早退分支（`:392-428`）的设计目标就是低 TTFT（`:392-397` 注释），不新增可变段。
4. **裁决结论**：G1 与 G2 同时保留，职责严格二分——G1 决定"注入什么"，G2 决定"哪些入口显式声明不注入"。G2 参数默认 `True`，仅在 §7.1.4 中经 G2 的两处（X1 summary-agent、X2 memory-agent）传 `False`；**不得**用 G2 替代 G1（G2 不覆盖 8 条链路），也**不得**在 G2 传 `True` 的入口上再走一条并行注入实现（避免双写）。

### 5.4 影响面

| 受影响对象 | G1-c 的具体影响 |
|---|---|
| 语音（E14/E15） | 动机文本**不注入**（走 `is_realtime_voice` 早退实时分支，`audio.py:911`/`:931` 均不改，热路径零新增耗时）；`steer` 通道仍生效。实时分支是否注入登记为已知限制（§7.3-3），当前口径为不注入 |
| AnythingLLM（E23/E24） | 会注入（`include_hidden_prompts=False` 只管隐藏提示词，不管新参数）；是否注入见 §7.2-1 |
| ACP（E16） | 需在 `:367-384` 早退块内新增 1 行，否则按 G1-b 会漏 |
| DreamTalk（E21） | 落点在其自建装配 `dialogue.py:295` 处取同一 `prompt_context`（口径 A，§7.1.1）；共用入口不做语义区分 |
| E19-B（条件性纳入） | 需改造 `coordinator.py:606-612` 的内联 messages 装配；默认态无请求，改造不得改变 `audience_enabled=False` 时的零请求行为 |
| memory / summary / memory-chat / Dream 后台 / 打断分类 / 弹幕审核（E25–E31、E35） | 不注入（§7.1.4）；G2 显式 `False` 或独立入口天然排除 |
| prompt cache | 注入段位于动态段（记忆之后），与既有 prefix-cache 策略一致 |
| 测试 | 需新增"注入存在性"参数化（与 steer 断言分开），`build_messages` 直签单测即可覆盖；G2 `False` 的 2 处调用点各 1 条负向断言 + §7.1.4 其余 5 项零注入断言（含 E35 零请求） |

---

## 6. 测试计划

### 6.1 provider mock / 抓包

| 手段 | 做法 | 断言对象 |
|---|---|---|
| 纯函数单测 | `assemble_request_body(...)` 直接调用 | allowlist 丢弃、`steer` 必带/null、forbidden 拦截、`supports_steer` 分支 |
| HTTP 层抓包 | monkeypatch `server.core.llm.client.get_shared_http_client` 返回 `httpx.AsyncClient(transport=httpx.MockTransport(handler))`；handler 记录 `request.content`（真实序列化字节）并按 provider 返回 SSE/JSON | **实际 HTTP 请求体**（INV-T6），而非 Python 参数 |
| capture 装饰器 | 测试专用 wrap：把 `(entry_id, turn_id, generation_round, steer_request_id, has_steer, steer_enabled)` 追加到 `steer_capture.jsonl` | 轮次链完整性、跨入口同一 schema |
| 禁止事项 | 不得只 monkeypatch `llm.stream_chat` 断言 kwargs；不得复用生产 client 单例 | — |

### 6.2 入口参数化

单个参数化测试驱动矩阵：

```python
@pytest.mark.parametrize("entry_id", list(ENTRY_MATRIX))   # 36 行
async def test_provider_entry_matrix(entry_id, capture):
    await ENTRY_MATRIX[entry_id].trigger()                 # 各入口最小触发
    bodies = capture.request_bodies()                      # 真实 HTTP 体
    assert steer_contract(entry_id, bodies)                # 见下方判据
```

判据四分（每行必须命中其一，`E19-B` 命中两个分支）：

- `A/B/C` 行（**23 行**，纳入）：`bodies` 中 **每一次** 生成都含顶层 `steer`（dict 或 `null`），且 `steer_request_id` 逐轮递增；
- `E19-B`（**1 行，条件性纳入**）：前置条件满足（`IN_MEETING && audience_enabled`）时按上一判据；未满足时断言 `bodies == []`（零 provider 请求），**不得**以"无 steer 可断言"跳过；
- `D` 行（**12 行**，显式不启用）：`bodies` 中 **没有任何** `steer` 键；E35 额外断言零 provider 请求；
- 非 CX-S provider 变体：`bodies` 中无 `steer` 且日志含 `steer_unsupported`。

### 6.3 缺口清单（4 处零覆盖，全部在 AC-15 契约层）

| PROV | 落点 | 新增/修改用例 | 关键断言 |
|---|---|---|---|
| PROV-E16 | `core/acp/manager.py:1135` | `tests/test_acp_manager.py` 新增 `test_auto_reply_carries_steer`（现有 `:247`/`:398` 把 `_trigger_auto_reply` monkeypatch 成 no-op，必须另立一路） | `generate_chat_stream` 每轮收到 `steer`；`state.error` 为空时落库 `reply_metadata.source="acp_auto_reply"` 不变 |
| PROV-E20a | `coordinator.py:606` | `tests/test_meeting_coordinator_api.py` 新增 `test_generate_reply_model_fallback_carries_steer`（不注入 responder，stub `model_router.get_client("main")`） | 实际 `client.chat` 收到 `steer`；临时 system 文案（`:606-612`）不变 |
| PROV-E20b | `coordinator.py:597` | 同文件新增 `test_generate_reply_session_speak_carries_steer` | `speak` 被调用且其底层 provider 请求带 `steer`（若 `speak` 不走 LLM，用例必须显式标 `skip(reason="session.speak 未走 LLM")`，**不得**静默通过） |
| PROV-E23 | `anythingllm.py:632` | `tests/test_anythingllm_router.py` 新增 `test_workspace_chat_carries_steer`（现仅覆盖 `/stream-chat`） | 非流式 `chat` 体含 `steer`；`_persist_chat`（`:337`）两行落库不变 |

> 这 4 处必须在 `c:\CX-O\CX-O-SERVER\tests\` 写文件，属 **CX-O 源码改动**，本次任务禁止；须主线程授权后由 T11 实施。

### 6.4 真机分层（AC-15 硬约束）

**required（6 条，覆盖 AC-15 所列 5 类）**

| # | 入口 | 依据 |
|---|---|---|
| RM-1 | HTTP 非流式（E01） | AC-15 "HTTP 至少一条" |
| RM-2 | HTTP 流式（E02） | 同上（流/非流各一） |
| RM-3 | WS 主聊天（E09） | AC-15 "WS 主聊天至少一条" |
| RM-4 | 工具后续轮（E13，2 轮） | AC-15 "工具后续轮至少一条" |
| RM-5 | AnythingLLM（E24 或 E23） | AC-15 "AnythingLLM 至少一条" |
| RM-6 | 直播（E19-A） | AC-15 "直播至少一条" |

**`当前不可判定`（10 条）**：E14、E15（需麦克风/音频设备与 TTS）、E16（需双 Agent 在线）、E18 两条（需 autonomy loop 开启）、**E19-B**（条件性纳入：需 `IN_MEETING && audience_enabled` + 真实弹幕源）、E21（需 DreamTalk 会话）、E20a/E20b/E20c（需会议房间与观众席）。

规则：`当前不可判定` **不影响**契约层通过，但 AC-15 总体验收保持**未闭合**，只有人类批准延期/取消才能移除（AC-15 原文）。E19-B 的契约层用例（零请求 + 条件满足时必带 `steer`）仍必须在离线层跑绿，只有"真机观众席链路"部分计入 `当前不可判定`。

### 6.5 计数

| 层 | 项数 | 明细 |
|---|---|---|
| 契约层 · 入口 | 39 | E01a/E01b（2）、E02–E16（15）、E17（负向）、E18、E19A、E19B（1 项，内含"条件满足必带 steer"与"默认态零请求"两断言）、E20a/E20b/E20c（3）、E21（1 项，插话/续梦两变体）、E22a/E22b（2）、E23、E24、E25–E33（负向 9）、E35（负向 + 零请求）；E34 并入父轮不计项 |
| 契约层 · 传输 | 5 | PROV-T01 allowlist 丢弃 / T02 非 CX-S 剥离+unsupported / T03 CX-S null 必带 / T04 forbidden 拦截 / T05 400 不重发 |
| 契约层 · 轮次 | 5 | PROV-R01 每轮新 request id / R02 工具轮新 state_version / R03 intent 复用 / R04 旧 binding 重放拒绝 / R05 null 重试一次 |
| 契约层 · 注入（排除实现） | 7 | **G2 显式 `False` 2 条**：X1 summary-agent（`chat.py:568`）、X2 memory-agent（`:423`）；**零注入断言 5 条**：X3 memory-chat、X4 Dream 后台、X5 打断分类、X6 弹幕审核（零请求）、E33 插件上下文 |
| **契约层小计** | **56** | 全部为 provider mock/抓包/直签单测，可在离线跑 |
| 真机 required | 6 | §6.4 |
| 真机 `当前不可判定` | 10 | §6.4（新增 E19-B） |
| **注册项合计** | **72** | — |

> 计数口径说明（不可混用）：**矩阵行数 36**（23 纳入 + 1 条件性纳入 + 12 排除）；**入口用例项 39**（E19B 的两态、E21 的两变体收在同一项内）；**契约层合计 56**。

### 6.6 执行顺序（不可跳关）

1. 纯函数单测（allowlist/forbidden/组装）→
2. 传输层 HTTP 抓包单测（PROV-T01–T05）→
3. 轮次单测（PROV-R01–R05，需 T8 stub）→
4. 入口参数化（36 行矩阵 / 39 个用例项：先跑通 23 行无条件纳入，再补 E19-B 条件性两个分支，最后 12 行 `D` 负向）→
5. 注入层单测（`build_messages` 直签 + 2 条 G2 `False` 负向 + 5 条零注入断言）→
6. 真机 required 6 条 →
7. 若触碰 UI（T13a）追加 s0402 三重闸门。

基线参考：CX-O 现状 `1338 passed / 0 failed / 4304 deselected / 67.01s`（`py311`、pytest 9.0.3），T11 不得使该基线出现 failed/skipped。

---

## 7. 裁决结果、排除清单与剩余未决

### 7.1 已裁决（2026-12-12 人类裁决，本文件据此定稿）

总口径：**外围入口全部纳入**——DreamTalk 插话与续梦（共用入口）都纳入、直播 E19-A / E19-B 两条都纳入、会议多 Agent 场景纳入；同时**允许部分非角色 LLM 请求显式不启用动机**（摘要、记忆管理、弹幕审核等，清单见 §7.1.4）。"全部纳入"与"显式排除"不矛盾：前者约束**用户可见的角色对话**，后者限定**非角色、机器内部消费的 LLM 请求**。

#### 7.1.1 DreamTalk：口径 A（统一纳入），共用入口不可区分登记为已知限制

事实：插话与"继续做梦"共用 `POST /dreamtalk/sessions/{id}/message`，请求体只有 `content` 且 `extra="forbid"`（`dreamtalk.py:79-84`）；`dialogue.py:217-219` 的 `advance()` 字面上就是 `interject(session_id, "")`；两种语义**都产出用户可见的 `director`/`dreamer` 回合**（`dialogue.py:251-267` + `dream.turn_added` 推送 `:361-373`）。

**裁决：选口径 A —— 统一按"用户可见角色对话"纳入，不做语义分叉。**

| 项 | 定稿内容 |
|---|---|
| 落点 | `dialogue.py:269-293`（`_generate_turn`）统一取 `steer` 与动机上下文，**不改动** `dialogue.py:204-209` 的 `awakened` 分支 |
| 为何不区分 | 请求体无来源字段（`extra="forbid"` 排除任何隐式透传），续梦回合与插话回合在 `client.chat` 调用点（`dialogue.py:322`）**完全不可区分**；任何"仅插话注入"的实现都只能靠猜 |
| 已知限制 | **"共用入口不可区分"登记为已知限制**（§7.3-1）：续梦回合同样携带动机上下文，测试不得对续梦断言 `steer=null` |
| 不做的事 | **不做 s0601 加字段**——不新增 `trigger: user_message\|continue\|auto`，不改 `public/schema/dreamtalk.schema.json` 与 `public/interface_stub/dreamtalk_service.pyi`（`public/` 受 rules-0 §四-10 保护，且本裁决已使该变更失去必要性） |
| 已否决 | 口径 B（仅 `content` 非空注入）不可实现（无法区分 `advance()`）；口径 C（全部排除）与 FR-11 "DreamTalk 用户插话纳入"直接冲突 → 二者记录为**已否决**，不再保留为待选项 |
| 测试 | PROV-E21 两变体（插话 / 续梦）**均断言**顶层 `steer` 存在且 `steer_request_id` 已申请 |

#### 7.1.2 E19 冻结为两条独立验收项，均纳入（E19-B 属条件性纳入）

| 项 | E19-A | E19-B |
|---|---|---|
| 链路 | `/ws/live` `text` 帧 → **直连** `live_client._reply_pipeline` | 弹幕帧 → `_forward_danmaku_to_meeting` → **会议协调器** `generate_reply` |
| 传输落点 | `services/live_client.py:594`（messages 由 `build_messages` `:587` 生成） | `live_client.py:345`→`:395`→`coordinator.py:300`→`:576`→`:606`（内联临时 messages `:606-612`） |
| 纳入性质 | **无条件纳入**（B 类接线） | **条件性纳入**（C 类接线） |
| 运行前置条件 | 无（收到 `text` 帧即触发） | `coordinator.py:309`：`room.state == RoomState.IN_MEETING and room.audience_enabled`；`audience_enabled` 默认 `False`（`config.py:1111`），需 `POST /meeting/{room}/audience`（`coordinator.py:485`）显式开启 |
| 默认态行为 | 有 AI 回复 | **无任何 AI 回复**（守卫不满足即 return，连 provider 请求都不发） |
| 测试口径 | 每次生成必带 `steer` | 条件满足 → 必带 `steer`；条件不满足 → 断言**零 provider 请求**，不得静默通过 |
| 改造量 | 小（`build_messages` 已就位，插 `SteerContext` 即可） | 大（需改造 `coordinator.py:606-612` 的内联 messages 装配，且不得改变 `audience_enabled=False` 时的零请求行为） |

裁决理由：FR-11 明列"直播弹幕回复纳入"，但代码事实是 B 与 A 走**完全不同的装配路径**（一个过 `prompt_builder`，一个内联），合并成一行会掩盖这一关键差异，因此冻结为两条独立验收项。E19-B 的"默认态无 AI 回复"不是排除，而是**条件未满足**，故记 `条件性纳入` 而非 `D`。

#### 7.1.3 会议多 Agent（E20）纳入

`POST /meeting/{room}/speak`（`api/routers/meeting.py:199`）的三条分支（`coordinator.py:587-591` 注入 responder / `:593-600` `session.speak` / `:602-616` 模型直呼）全部纳入：前两条取决于注入者与 `speak` 内部是否走 LLM（`PROV-E20b` 若 `speak` 不走 LLM 必须显式 `skip(reason=...)`，不得静默通过），第三条是唯一确定发 provider 请求的分支（`PROV-E20a`）。多 Agent 同房不改变接线方式——每个 Agent 各自独立 `SteerContext`，**不得**在房间级共享 binding。

#### 7.1.4 显式不启用动机清单（6 项，裁决新增）

> 判定标准：该请求的产物**不被角色"说出来"**（不进 TTS/文本回复）、不构成用户可见对话回合，仅被机器内部消费（摘要、索引、分类、审核、归档）。这类请求**不得注入动机表达**，但仍可作为**观测事件源**参与状态推进。

| # | 入口 | 调用点 | 今日是否发 provider 请求 | 排除实现方式 | 仍产生的观测事件（不注入表达） |
|---|---|---|---|---|---|
| X1 | summary-agent | `api/routers/chat.py:464` → `:568` → `:85`（手工拼 `:533-549`） | 是（chat 语义） | **G2 显式标记**：`:568` 处 `generate_chat_events(..., inject_motivation=False)`；G1 天然不覆盖（不走 `build_messages`） | 摘要结果作为上下文事实可入库，但不得反写为角色表达 |
| X2 | memory-agent | `api/routers/chat.py:355` → `:423` → `:85`（手工拼 `:398-411`） | 是（chat 语义） | **G2 显式标记**：`:423` 处 `inject_motivation=False`；G1 天然不覆盖 | 记忆条目写入事件（推进 `state_version`） |
| X3 | memory-chat | `memory_chat.py:83` → `memory/conversation.py:84` → `:605 llm_client.generate(prompt)` | 是（**非 chat 语义**，单 prompt） | **独立入口**：`generate(prompt)` 不接受 `steer`/动机参数；矩阵 E27 保持 `D` | 会话摘要/记忆写入事件 |
| X4 | Dream 后台 | `dream/summarizer.py:222`、`generator.py:112`、`confirmation.py:157` | 是 | **独立入口**：自建 prompt，不经 G1；矩阵 E30 保持 `D` | `dream.turn_added` 之外的后台产物事件（不作为角色表达） |
| X5 | 打断分类 | `services/interrupt_llm.py:90` | 是 | **独立入口**：分类器只回判定，不产出回复文本；矩阵 E31 保持 `D` | 打断判定事件（可影响后续轮次编排） |
| X6 | **弹幕审核**（裁决新增） | 今日为**规则化** `services/live_client.py:360` → `services/firewall.py:108 filter_message`（正则/长度/频率），**不发 provider 请求**；若将来引入 LLM 审核，必须另立审核入口，**不得**复用 `live_client._reply_pipeline`（`:566`）以免继承 G1 注入 | 否（现状） | **独立入口**：`filter_message` 只回 `FilterResult`（allow/block/reason）；矩阵 E35 保持 `D` + 额外断言"零 provider 请求" | 弹幕通过/拦截统计（`firewall.get_stats` `:208`）与 `live_feedback` 上报（`source=live_danmaku`），均为事件，不注入表达 |

统一约束：

1. 这 6 项**均不得**出现在 G1 的注入路径上；X1/X2 因走 `generate_chat_events`，必须由 G2 显式 `False` 留下可审计证据（"排除"由"没走这条路"升级为代码内事实）。
2. 这 6 项**仍可**产生观测事件（推进 `state_version` / 写入审计 / 影响仲裁输入），但**不得**将其产物当作角色表达注入；FR-12 的 `off/observe/shadow/enabled` 只控制"是否注入表达"，不控制"是否记事件"。
3. 若要新增同类入口（未在此表内），必须先按 §8-8 的流程改矩阵并带 census 证据，不得默认继承"排除"或"纳入"。

#### 7.1.5 注入点定稿

| 项 | 定稿 |
|---|---|
| 主注入点 | **G1 `prompt_builder.build_messages`**，落点 **G1-c**（非实时默认分支 `:459` 附近 + ACP 早退块 `:367-384` 内各 1 行） |
| G2 职责 | **仅作显式排除标记**（布尔参数 `inject_motivation`，默认 `True`），只在 X1/X2 两处传 `False`；**不承担注入职责**，也不作为"注入开关"的运行时配置 |
| 语音热路径 | 按 G1 **非实时分支**口径处理：`is_realtime_voice` 早退（`:392-428`）**不加任何可变段**，E14/E15 只保留 `steer` 通道；**实时分支是否注入动机文本登记为已知限制（§7.3-3），当前口径为不注入** |
| 双写禁止 | 同一入口不得同时经 G1 与另一条并行实现注入；G1 与 G2 的职责不重叠 |

### 7.2 剩余未决（3 项，不阻塞传输层/矩阵/轮次定稿）

1. **AnythingLLM（E23/E24）是否注入动机**：二者经 `build_messages(include_hidden_prompts=False)`（`anythingllm.py:228-235`），语义上偏"最小化兼容面"；若纳入则 E23/E24 矩阵性质由"纳入口径未决"改为"纳入"，测试断言随之确定。（E22 走请求体自述 `:409`，不经 `build_messages`，按 C 类纳入不受此项影响。）
2. **CX-S provider 的配置表达**：新增 `provider: "cxs"` 枚举 vs 在 vllm 上加 `steer_capable: true`（前者改 `config.py:411-422` 枚举语义，后者需改 `LLMFactory` 缓存键 `client.py:1078-1087` 以免同 host 实例互串）。
3. **具体模型名分支是否允许 CX-S**：`chat_helpers.py:174-180` 硬编码 `LLMFactory.create_client("ollama", ...)`，若不允许则"具体模型名的 Agent 永远拿不到 steer"，必须在 §2.4 之外补一条能力降级说明。

### 7.3 已知限制（记录，不阻塞；不得当作"已闭合"）

1. **DreamTalk 共用入口不可区分**：续梦回合与插话回合走同一 `client.chat`，动机上下文对两者一视同仁；不通过 s0601 加来源字段（裁决明确不做）。
2. **E19-B 默认态无 AI 回复**：`audience_enabled` 默认 `False`（`config.py:1111`），未开启观众席时弹幕链路零 provider 请求，验收只能在开启后覆盖。
3. **语音实时分支不注入动机文本**：`prompt_builder.py:392-428` 不加可变段（保护 TTFT 与 `REALTIME_VOICE_PROMPT_PADDING` `:392-401` 补足策略）；E14/E15 仅 `steer` 通道。
4. **流式 `steer_ack` 回读不可判定**：帧格式依赖 T9b `steerAck`/`bindingStatus`，T11 只断言请求体（§2.3 要点 3）。

---

## 8. 红线（本设计明确不做）

1. **不得**在非 CX-S provider 上"顺手"发 `steer` 试探（会污染第三方 OpenAI 兼容端）。
2. **不得**用"缺省 `steer`"实现"不注入"——CX-S 侧缺失即 400（S1）；不注入必须显式 `null`。
3. **不得**在 client 实例上缓存 `steer`/`SteerContext`（`LLMFactory` + `ModelRouter` 单例共享）。
4. **不得**由传输层自行生成 `steer_request_id`（FR-9：唯一由 CX-S 预检分配）。
5. **不得**复用上一轮 binding/`intent_version`（`compatibility_matrix.md` R1/R2）。
6. **不得**在流已开始后透明整轮重试（FR-10）。
7. **不得**把 `shadow` 轮的 `null` 记成"已注入"，也不得把 `当前不可判定` 记成通过（AC-15）。
8. **不得**把 memory-chat / memory-agent / summary-agent / Dream 后台 / 打断分类 / 弹幕审核自行改判为"用户可见对话"或反之；改判必须带 census 证据并显式记入矩阵（§7.1.4 是当前唯一权威清单）。
9. **不得**以"外围入口全部纳入"为由给 §7.1.4 的 6 项注入动机表达（裁决明确允许其显式不启用）。
10. **不得**为区分 DreamTalk 插话/续梦去改 `public/schema/dreamtalk.schema.json` 或 `public/interface_stub/dreamtalk_service.pyi`（裁决明确不做 s0601 加字段）。
11. 本文件**不改** `public/**`、任何 `.schema.json`、CX-O 源码、`.trae/rules/**`。

---

## 9. 三段交接

### (1) 工程过程

1. 读 T11 入口基线与测试（调用链行号、1338 passed 基线、4 处零覆盖）、入口普查（E01–E34/PROV）、外围入口裁决事实（DreamTalk/直播/`affect` 不存在）、主 spec FR-11/AC-15/FR-8~10、`compatibility_matrix.md`。
2. 只读核对 CX-S 侧硬契约：`cx_steer/adapter.py:32-43`（forbidden 字段）、`:130-138`（顶层必带）、`:722-732`（三层检查）、`cx_serve/app.py:260-330`（`/v1/chat/completions`）、`:1364-1401`（`steer_unsupported`）、`:1431-1470`（model/messages 校验，含 content 必须为 str）。
3. 只读核对 CX-O 传输层：`core/llm/client.py` 全量（6 个组装点、ABC 签名、`LLMResponse`、`LLMFactory` 缓存键）、`core/model_router.py:169-221`、`chat_helpers.py:147-184`、`config.py:411-422`。
4. 只读核对 CX-O 入口：`core/chat/stream.py` 全量、`handlers/chat.py:160-350`、`api/routers/chat.py:77-300`、`core/websocket/handlers.py:100-260`、`handlers/audio.py:895-955`、`anythingllm.py:215-335`，并用正则 `\.stream_chat\(|\.chat\(|generate\(prompt|generate_chat_stream\(` 对 `server/**` 全量核对 55 个调用点，确认 `steer` 零命中。
5. 产出本文：传输层 allowlist 与签名、轮次规则 R1–R8、入口矩阵、G1/G2 比较、48+6+9 测试计划、4 项未决。
6. **2026-12-12 裁决落稿（本文件第二轮修订）**：接收人类裁决"外围入口全部纳入 + 允许部分非角色 LLM 请求显式不启用动机"，据此（a）DreamTalk 口径由 A/B/C 未决改为口径 A 已裁决，并把"共用入口不可区分"登记为已知限制、明确不做 s0601 加字段；（b）E19 冻结为 E19-A / E19-B 两条且 E19-B 记条件性纳入，核对 `coordinator.py:309` 守卫与 `config.py:1111` 默认值；（c）新增 §7.1.4 显式不启用清单 6 项（含裁决新增的弹幕审核，核对 `live_client.py:360`→`firewall.py:108` 为规则化、零 provider 请求）与矩阵 E35；（d）注入点定稿 G1 主注入 / G2 仅排除标记、语音实时分支记录为不注入；（e）矩阵由 35 行扩至 36 行、重新计数为 23 纳入 + 1 条件性 + 12 排除，测试层由 48+6+9 改为 56+6+10，未决收敛为 3 项。
7. 本次修订**仅改本文件**；未新增/删除任何其他文件，未触碰 `public/**`、`.schema.json`、CX-O 源码。

### (2) 交接状态

| 项 | 状态 | 说明 |
|---|---|---|
| 事实底座（S1–S6、6 组装点、provider 现状） | `已闭合` | 每条带文件:行号 |
| 传输层 allowlist / 签名 / 剥离 | `已闭合`（设计层） | 未写代码，属 `draft-preview` |
| 轮次规则 R1–R8 与 5 处落点 | `已闭合`（设计层） | 非流式 4 处 + 流式 1 处 |
| 入口矩阵 E01–E35 | `已闭合` | 36 行 = 23 纳入 + 1 条件性纳入（E19-B）+ 12 排除 |
| DreamTalk 口径 | `已闭合`（裁决 A） | 续梦/插话统一纳入；不可区分登记为已知限制 §7.3-1 |
| E19 拆法冻结 | `已闭合`（裁决拆两条） | E19-A 无条件、E19-B 条件性纳入 §7.1.2 |
| 会议多 Agent（E20）纳入 | `已闭合`（裁决纳入） | 三分支见 §7.1.3 |
| 显式不启用清单（6 项） | `已闭合` | §7.1.4，含各调用点与排除实现方式 |
| 注入点（G1 主 / G2 排除标记 / 语音不注入） | `已闭合`（裁决定稿） | §7.1.5；语音实时分支列为已知限制 §7.3-3 |
| 测试计划与计数 | `已闭合` | 契约 56 / 真机 6 required / 10 不可判定 / 合计 72 |
| 4 处零覆盖补测 | `未开始` | 需写 `c:\CX-O\CX-O-SERVER\tests\`，本次禁止 |
| 剩余未决（AnythingLLM 注入 / CX-S 配置表达 / 模型名分支） | `未闭合` | §7.2 三项，不阻塞传输层与矩阵定稿 |
| 真机 required 6 条 | `当前不可判定` | 依赖 T8/T9/T10 与真机环境 |
| 本文件冻结 | `未闭合` | `draft-preview`，不是契约 |
| GN-004 | `未发起` | 当前为 subagent 上下文，**无法拉起 GN-004**；请主线程在本产出上执行 GN-004 独立审查或人工替代审查，并落盘降级记录 |

### (3) 最终结果

- **产出物**：`c:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\design\t11_provider_entry.md`（本文件，唯一被修改文件）。
- **未改动**：`c:\CX-O\**`、`cx_steer/**`、`cx_serve/**`、`public/**`、任何 `.schema.json`、`.trae/rules/**`、`contracts/**` 下其他文件。
- **核心结论**：
  1. **传输层**：`steer` 必须作为关键字专用参数进入 3 个 client × 2 方法共 6 个组装点；顶层字段走 allowlist 纯函数（`STEER_TOP_LEVEL_ALLOWLIST`），CX-S provider 每轮**必带**（可为 `null`），非 CX-S provider 一律剥离并报 `steer_unsupported`；`steer` 只能按调用传参，禁止挂实例（单例共享）。
  2. **轮次**：`generation_round` 与 `steer_request_id` 一一对应，流式在 `core/chat/stream.py:71-83` 循环内、非流式在 4 个独立落点接入；工具结果先推进 `state_version` 再预检；可复用 `intent_id` 与 execution hash，**不可**复用 `intent_version`/binding。
  3. **入口**：36 行矩阵 = **23 行纳入 + 1 行条件性纳入（E19-B）+ 12 行显式排除**（E17、E25–E33、E34 归父轮、E35 弹幕审核）；外围入口（DreamTalk 共用入口、直播 E19-A/E19-B、会议多 Agent）全部纳入；排除项证据为"非角色表达/非 chat 语义/不走 `build_messages`/零 provider 请求"，**不再引用不存在的 `affect=False`**。
  4. **注入点**：**G1（`prompt_builder`）为主注入点，落点 G1-c**；**G2 仅作显式排除标记**（默认 `True`，X1/X2 传 `False`）；语音热路径按 G1 非实时分支口径、实时分支不注入（已知限制 §7.3-3）。
  5. **测试**：契约层 56 项（入口 39 + 传输 5 + 轮次 5 + 排除实现 7）；真机 6 条 required + 10 条 `当前不可判定`（新增 E19-B）；注册项合计 72；4 处零覆盖（PROV-E16/E20a/E20b/E23）给出文件级补测方案但**未实施**。
- **未闭合**：AnythingLLM E23/E24 是否注入动机、CX-S provider 配置表达（`provider:"cxs"` vs vllm `steer_capable`）、具体模型名分支是否允许 CX-S（§7.2 三项）。
- **已知限制（记录，不视为闭合）**：DreamTalk 共用入口不可区分（不做 s0601 加字段）、E19-B 默认态无 AI 回复、语音实时分支不注入、流式 `steer_ack` 回读不可判定。
- **阻断提示**：本文件为 subagent 产出，GN-004 未执行；交付人类前应由主线程补 GN-004 独立审查或人工替代审查并留痕。
