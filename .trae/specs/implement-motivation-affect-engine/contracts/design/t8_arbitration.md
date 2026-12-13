# T8 CX-O 侧仲裁 / 策略设计草案（预研 · 未冻结）

> **状态**：`draft-preview`（T8 依赖 T5 / T6 / T7，本文件是设计预研，不是可执行契约，不得作为 T8 验收依据）
> **裁决状态（2026-12-12）**：D-1（`mode` 与既有 `enabled`/`auto_start` 求交 + fail-closed）与 D-4（`observe` 下四开关 fail-closed）**已由人类裁决并落到实现规则**（§2.2 / §2.3 / §2.5 / §3.3.1）；剩余未决仅 D-2（TTS 订阅默认）、D-3（视觉校准门槛，引用型）、D-5（能力缓存 TTL），见 §8.2。
> **归属**：`.trae/specs/implement-motivation-affect-engine/contracts/design/`（非 `public/`、非三件套、不具契约效力）
> **上游输入**：`spec.md`（模式与出站行为矩阵、冻结故障语义矩阵、FR-8/9/10/11、AC-6/7/8/15/16、NFR-2）；`contracts/core/motivation_v2_config.schema.json`（`mode` / 四开关 / `cx_agent_mapping` / `intent_ttl_s` / `request_cache_ttl_s` / `policy_benchmark`）；`contracts/core/motivation_v2_ext.schema.json`（`intent` / `directionSelection` / `visualEvidence` / `steerAck`）；`contracts/core/motivation_v2.schema.json`（`bindingCore` / `issuedBinding` / `precheckResult` / `precheckResponse`）；`contracts/core/motivation_v2.pyi`（`AffectPolicy.arbitrate` / `AffectClient`）；`contracts/core/compatibility_matrix.md`（§1 预检信封 / §2 binding 6 态 / §4-R1~R6）；`contracts/core/errors.md`（38 码 / 六值 `retry`，**无 `switch_requires_enabled`**）；`contracts/core/README_cx_o.md`（§2 键表 / §3 A1–A3 落地清单 / §9 未裁决项）；`contracts/design/t11_provider_entry.md`（§4 入口矩阵 E01–E35 / §5 G1 vs G2）；`contracts/design/t5_reducer.md`（§6.1 视觉七道闸 / §7 归零语义 / INV-7）；`contracts/design/t6_jev_questions.md`（§8.1 视觉先校准单一门槛；原 L-A/L-B 两级门槛已作废）；`contracts/design/t9_bind_ack.md`（§3.2 `on_fail` 由引擎决定 / §4.2 b7 ack 映射）；`contracts/bench/bench_policy.py` + `bench_inputs.json`
> **只读核对（2026-12-12，字段名以此为准）**：`c:\CX-O\CX-O-SERVER\server\autonomy\config.py`（`AutonomyConfig.enabled: bool = False` L111、`.auto_start: bool = False` L112、`extra="forbid"`、`store_path` L121）；`server/autonomy/main.py`（`if not config.enabled: return None` L888）；`server/api/routers/chat.py`（`_generate_chat_events` L77、`/memory-agent/chat/stream` L355→L423、`/summary-agent/chat/stream` L464→L568）；`server/api/routers/memory_chat.py`（L83）；`server/core/memory/conversation.py`（L605 `llm_client.generate`）；`server/core/memory/secondary_router.py`（L997 `memory_client.chat`）；`server/autonomy/dream/{generator.py:112,summarizer.py:222,confirmation.py:157}`；`server/services/interrupt_llm.py`（L74 `_call_main_llm`、L90 `llm.chat`）；`server/services/live_client.py:360` → `server/services/firewall.py:108`
> **写前闸门**：s0401 判定 = `ALLOWED`（工程交接锚点 · 仅改写本 md · 不改 schema / mock / `public/` / 源码）
> **未做的事**：本文件不含实现代码、不含 schema 变更、不含 `public/` 提交、不含 CX-O/CX-S 仓改动。凡标「未决 D-n」的条目不得进入 T8 实现。

---

## 1. 范围与不做什么

**做**：启停闸门（`enabled` / `auto_start` / `mode` 求交）与四开关的判定口径；`observe` 下开关的 fail-closed 拒绝与留证；非角色 LLM 请求的排除白名单；shadow 下最终出站逐字段不变的实现方式；仲裁输入/输出与固定决策优先序；accept / downgrade / reject / expire 四态语义；熔断、有限重试、能力缓存的策略；归零/撤回/过期让下一轮立即失效的路径；与 T15 删除的边界；NFR-2 基准包接入口径；测试计划。

**不做**：STEER 数值编译与 A10 复算（T7）；`steer_request_id` 分配（唯一由 CX-S 预检服务，FR-9）；JEV 判定与 24 问（T6/T9）；视觉编码与 tap（T10）；episode/needs 写入（T5，唯一写者）；`public/` 与 `.schema.json` 改动；provider 传输层改造与入口矩阵本体（T11）；CX-O `config.py` 字段落地（`README_cx_o.md` A1–A3）。

---

## 2. 启停闸门、模式与开关真值表

### 2.1 冻结约束（不自造）

引自 `spec.md`「模式与出站行为矩阵（冻结）」与 Goal 7，本设计只做**可执行化**，不改其语义：

1. `off`：不启动新增感知/评价；v1 既有行为不变。
2. `observe`：评价、episode、状态更新；UI 可见；三开关默认 `false`。
3. `shadow`（默认）：同 observe，并**计算**候选提示词/TTS/intent；实际发送旧提示词、旧 TTS 指令、`steer=null`。
4. `enabled`：三开关用户显式置 `true` 后生效；视觉另需校准门槛。
5. 视觉 `visual_influence` 默认 `false`；**即使总体 enabled，未过质量门槛的视觉表示仍只进 shadow 报告**。
6. **启停闸门（2026-12-12 裁决）**：`mode` 不单独决定生效。必须先与 CX-O 既有 `autonomy.enabled` / `autonomy.auto_start` 求交，任一为 `false` 即整体按 `off` 处理（§2.2）。基线事实是 `mode` 缺省 `shadow` 而 `enabled` 缺省 `false`，因此**升级后不得因默认值开始采集**。
7. **外围入口全部纳入（2026-12-12 裁决）**：用户可见的角色对话按 T11 §4 入口矩阵（E01–E24 等 23 条纳入行）全部接入；仅 §2.5 逐条列明的**非角色 LLM 请求**允许显式不启用动机。排除是白名单，不是默认态。

### 2.2 启停闸门（已裁决 D-1，实现规则）

字段名以 CX-O 实际为准（只读核对，2026-12-12）：

| 语义 | 实际字段 | 默认 | 现状消费点 |
|---|---|---|---|
| 总开关 | `AutonomyConfig.enabled`（`server/autonomy/config.py:111`） | `false` | `autonomy/main.py:888`（`enabled=False` 直接跳过装配） |
| 自动启动许可 | `AutonomyConfig.auto_start`（同文件 `:112`） | `false` | **零消费点**（仅声明 + 管理面白名单 `control_plane.py:89`） |
| 模式 | `autonomy.motivation_v2.mode`（`README_cx_o.md` §3 A1/A2，**子节尚未落地**） | `shadow`（契约） | 零消费点（`README_cx_o.md` §9 第 5 条） |

唯一判定式（纯函数，**单点计算**，不得两处各算一次）：

```python
def resolve_effective_mode(
    enabled: bool, auto_start: bool, configured_mode: str
) -> tuple[str, str, bool]:
    """求交启停闸门。返回 (effective_mode, cause, forced_off)，与 compatibility_matrix §5 的 8 行求交表逐行一致。

    纯函数：无 I/O、不读时钟。cause 词表 = {enabled_false, auto_start_false, mode_off, ok}，
    形状与 core/motivation_v2_ext.schema.json#/definitions/effectiveMode 对齐（调用方再并上 configured_mode 原值）。
    """
    if not enabled:
        return "off", "enabled_false", True
    if not auto_start:
        return "off", "auto_start_false", True
    if configured_mode == "off":
        return "off", "mode_off", False
    return configured_mode, "ok", False

# effective_mode ∈ {off, observe, shadow, enabled}；forced_off 只在 gate 压平时为 true（用户显式 mode=off 不算强制）
effective_mode, mode_cause, forced_off = resolve_effective_mode(
    autonomy.enabled, autonomy.auto_start, autonomy.motivation_v2.mode
)
influence_allowed = (effective_mode == "enabled")
```

规则：

1. **`enabled == false` 压倒一切**：`auto_start` / `mode` / 四开关的任何组合都不得产生采集、评价、候选或出站影响；等价于 `mode == "off"`，走 P01。
2. **`auto_start == false` 同样压倒**：自主循环不会自启动，此时即便 `mode == "enabled"` 且四开关全 `true` 也按 `off`。若将来要支持"手工启动后允许动机"，必须新增独立运行态字段（本轮不裁决、不实现），**不得**把"循环正在运行"当作 `auto_start` 的隐式替代，也不得在运行期回写 `auto_start=true`。
3. **强制关闭必须留证**：`reason_code = policy_mode_off`（`errors.md` 无 gate 专用码，**不新增码**），并写 `audit.mode_forced_off = {configured_mode, cause}`，`cause ∈ {enabled_false, auto_start_false}`（仅 `forced_off=true` 的两种来源）；`cause=mode_off`（用户显式 `off`）与 `cause=ok`（全闸放行）**不写** `audit.mode_forced_off`，其 `off` 语义已由 `configured_mode` 直接表达。只写 `off` 而不写 cause 视为审计不合格。
4. **不可反推**：用户把 `mode` 改成 `enabled` **不得**反写 `autonomy.enabled=true` / `auto_start=true`。两套是不同授权语义（启停 vs 出站影响），必须分别由用户在设置页显式操作。
5. **不可缓存**：`enabled` / `auto_start` / `mode` 每轮从配置快照重读，禁止长生命周期对象缓存（同 §5.1 第 1 条；缓存即失去"关掉立即停"）。
6. **迁移期落点**（老配置无 `motivation_v2` 子节）：
   - `enabled=false`（默认）→ 有效 `off`，零采集（隐私安全）。
   - `enabled=true` + 无子节 → `mode=shadow`（只算候选、不投递），不静默扩张影响面。
   两种情形都不要求用户先改配置，也不触发"必须迁移才能启动"。

### 2.3 有效影响公式（本设计的唯一判定式）

```text
effective_mode, mode_cause, forced_off = resolve_effective_mode(enabled, auto_start, mode)  # §2.2
influence_allowed   = (effective_mode == "enabled")                          # 出站影响的唯一闸门
candidate_computed  = effective_mode in {"shadow", "enabled"}                # 是否计算候选（observe 不算）
state_collected     = effective_mode in {"observe", "shadow", "enabled"}
prompt_effective    = influence_allowed and prompt_context_enabled
tts_effective       = influence_allowed and tts_enabled
steer_effective     = influence_allowed and steer_enabled
visual_applied      = influence_allowed and visual_influence_enabled and visual_gate_LB_passed
any_switch_effective= prompt_effective or tts_effective or steer_effective or visual_applied
```

`delivery`（出站投递维度，与仲裁结论正交）：

| `delivery` | 何时 | 出站 |
|---|---|---|
| `sent` | 对应 `*_effective == true` 且仲裁为 `accept`/`downgrade` 且未熔断 | 按候选生效 |
| `withheld_shadow` | `effective_mode == shadow` 且已算出候选 | 基线（候选只进 `shadow_report`） |
| `withheld_observe` | `effective_mode == observe` | 基线（无候选） |
| `withheld_mode_off` | `effective_mode == off`（含 §2.2 的 gate 强制关闭） | 基线（无候选、无采集） |
| `withheld_policy` | `enabled` 但仲裁 `reject`/`expire`/熔断/无任何开关生效 | 基线 |

- **不新增 `delivery` 枚举**：gate 强制关闭复用 `withheld_mode_off`，其与"用户显式 `off`"的区别只由 `audit.mode_forced_off` 承载。新增 `withheld_gate_off` 会让 AC-6 的断言矩阵与既有消费方同时扩面，收益为零。
- **`observe` 下的开关为 `true` 不改变 `delivery`**：仍为 `withheld_observe`，拒绝只落在 `audit.switch_refusals`（§3.3.1）。

**关键区别**：`decision`（仲裁结论：accept/downgrade/reject/expire）与 `delivery`（是否真的出站）是两个维度。`shadow` 下仲裁结论可以是 `accept`，但 `delivery=withheld_shadow`，于是出站恒为基线。把二者混成一个字段会让「shadow 不发送但接受结论」不可表达，是 AC-6 断言失守的常见来源。

### 2.4 效果矩阵（关键组合 28 例，覆盖 `enabled × auto_start × mode × 4 开关`）

记号：`p / t / s / v` = `prompt_context_enabled / tts_enabled / steer_enabled / visual_influence_enabled`，`1`=true、`0`=false。出站"基线"指 v1 老路径逐字段不变的同一对象（§2.6）。

| # | enabled | auto_start | mode | p/t/s/v | effective_mode | 生效通道 | messages | TTS | steer | delivery | 记录 / 断言要点 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 0 | 0 | shadow | 0/0/0/0 | off | — | 基线 | 基线 | `null` | withheld_mode_off | `mode_forced_off.cause=enabled_false` |
| 2 | 0 | 1 | enabled | 1/1/1/1 | off | — | 基线 | 基线 | `null` | withheld_mode_off | **`enabled=false` 压倒 `mode=enabled`+四开**；零候选、零网络、零采集 |
| 3 | 1 | 0 | enabled | 1/1/1/1 | off | — | 基线 | 基线 | `null` | withheld_mode_off | `cause=auto_start_false` |
| 4 | 1 | 1 | off | 1/1/1/1 | off | — | 基线 | 基线 | `null` | withheld_mode_off | `mode=off` 压倒开关；开关值惰性保存，`switch_refusals` 为空（P01 先返回） |
| 5 | 1 | 1 | observe | 0/0/0/0 | observe | — | 基线 | 基线 | `null` | withheld_observe | 采集+评价，**无候选** |
| 6 | 1 | 1 | observe | 1/0/0/0 | observe | — | 基线 | 基线 | `null` | withheld_observe | 拒 p：`switch_requires_enabled` |
| 7 | 1 | 1 | observe | 0/1/0/0 | observe | — | 基线 | 基线 | `null` | withheld_observe | 拒 t：TTL 与"是否发声"均不变（D-2） |
| 8 | 1 | 1 | observe | 0/0/1/0 | observe | — | 基线 | 基线 | `null` | withheld_observe | 拒 s：零 precheck、零 `steer_request_id` |
| 9 | 1 | 1 | observe | 0/0/0/1 | observe | — | 基线 | 基线 | `null` | withheld_observe | 拒 v：视觉证据仅进报告，不进 fusion |
| 10 | 1 | 1 | observe | 1/1/1/1 | observe | — | 基线 | 基线 | `null` | withheld_observe | `switch_refusals` 4 条，逐条 `switch_requires_enabled` |
| 11 | 1 | 1 | shadow | 1/0/0/0 | shadow | 候选 p | 基线 | 基线 | `null` | withheld_shadow | `prompt_candidate` 进报告 |
| 12 | 1 | 1 | shadow | 0/1/0/0 | shadow | 候选 t | 基线 | 基线 | `null` | withheld_shadow | `tts_candidate` 进报告 |
| 13 | 1 | 1 | shadow | 0/0/1/0 | shadow | 候选 s | 基线 | 基线 | `null` | withheld_shadow | `intent_candidate`；**零 CX-S 请求** |
| 14 | 1 | 1 | shadow | 0/0/0/1 | shadow | 候选 v | 基线 | 基线 | `null` | withheld_shadow | `applied_delta=0`、只记 `reported_weight` |
| 15 | 1 | 1 | shadow | 1/1/1/1 | shadow | 四候选 | 基线 | 基线 | `null` | withheld_shadow | 四候选全记录；`assert out is baseline` |
| 16 | 1 | 1 | enabled | 0/0/0/0 | enabled | — | 基线 | 基线 | `null` | withheld_policy | `policy_switch_disabled`：enabled 但无任一通道启用 |
| 17 | 1 | 1 | enabled | 1/0/0/0 | enabled | p | 注入补丁 | 基线 | `null` | sent | 仅消息侧生效 |
| 18 | 1 | 1 | enabled | 0/1/0/0 | enabled | t | 基线 | 注入情绪参数 | `null` | sent | 与文本/STEER 独立；不改"是否发声" |
| 19 | 1 | 1 | enabled | 0/0/1/0 | enabled | s | 基线 | 基线 | 非 `null` | sent | precheck→join→bind；仲裁拒绝则 `null` |
| 20 | 1 | 1 | enabled | 0/0/0/1 | enabled | v（需视觉校准合格） | 基线 | 基线 | `null` | sent | 视觉校准未过 → `visual_applied=false`、`fusion_delta=0` |
| 21 | 1 | 1 | enabled | 1/1/1/1 | enabled | p+t+s+v | 注入 | 注入 | 非 `null` | sent | 四通道；v 仍受视觉校准门槛与七道闸 |
| 22 | 1 | 1 | enabled | 1/0/1/0 | enabled | p+s | 注入 | 基线 | 非 `null` | sent | 文本与 STEER 互不牵连 |
| 23 | 1 | 1 | enabled | 1/1/0/0 | enabled | p+t | 注入 | 注入 | `null` | sent | 无 STEER 对象（不是 `units=0`） |
| 24 | 1 | 1 | enabled | 0/1/1/0 | enabled | t+s | 基线 | 注入 | 非 `null` | sent | 语音语气 + 方向并行 |
| 25 | 1 | 1 | enabled | 0/0/1/0 | enabled | s | 基线 | 基线 | `null` | withheld_policy | breaker=`open` → `cx_s_unavailable`、`same_request_limited` |
| 26 | 1 | 1 | enabled | 1/0/0/0 | enabled | p | **基线** | 基线 | `null` | withheld_policy | P04 `agent_mapping_missing` → reject ⇒ 交付表口径：三通道基线 |
| 27 | 0 | 1 | observe | 1/1/1/1 | off | — | 基线 | 基线 | `null` | withheld_mode_off | gate 优先于开关拒绝：`switch_refusals` **不填**（P01 先返回） |
| 28 | 1 | 1 | enabled | 1/1/1/1 | enabled | p+t+s | 注入 | 注入 | 非 `null` | sent | v 开关 true 但视觉校准未过 → `visual_applied=false`（与 #21 对照） |

**覆盖口径（说明为什么不逐格手写 256 例）**：

1. 原始组合空间 = `enabled(2) × auto_start(2) × mode(4) × 2⁴(开关) = 256`。逐格手写既不可维护也不增信息，因为存在**出站等价类**：
   - `gate == false`（`enabled=false` 或 `auto_start=false`）→ 全部塌缩为 1 种出站（基线 + `withheld_mode_off`），由 #1–#3、#27 与 T08-M07/M08 覆盖；
   - `gate == true ∧ mode ∈ {off}` → 开关全惰性（#4）；
   - `gate == true ∧ mode == observe` → 出站恒基线，仅 `switch_refusals` 变化（#5–#10）；
   - `gate == true ∧ mode == shadow` → 出站恒基线，候选按开关独立产生（#11–#15）；
   - `gate == true ∧ mode == enabled` → 四通道独立正交生效（#16–#28）。
2. **开关正交性**由 T08-M06 单独证明（单开任一开关不改变其余三通道），因此 `enabled` 下不必枚举 2⁴ 个开关子集；本表只列"单开 × 4 + 若干组合 + 全开"。
3. T08-M01 仍按**全 64 组合**（4 mode × 4 开关）参数化执行，本表 28 例是其**期望的规格化来源**与最小回归集。二者口径冲突时以本表为准并回改 M01 期望。

补充口径（不改）：

- **所有模式**对 CX-S provider 都必须显式发送顶层 `steer` 键（`null` 或对象），不得省略（FR-11 / AC-15；省略在旧 direct 契约下是 400）。"关"指执行器不产生非 `null` 值，不是"不发键"。
- 非 CX-S provider 一律不发送该字段并报 `steer_unsupported`（T11 边界，本设计只登记）。
- `off` 与 `observe` 的差别仅在"是否采集评价"；`observe` 与 `shadow` 的差别仅在"是否计算候选"；`shadow` 与 `enabled` 的差别仅在"是否投递"。四级严格单调；gate 只可能把任意一级压到 `off`，**永不上抬**。

### 2.5 非角色请求排除清单（已裁决：允许显式不启用）

排除的四种机制（按可靠性排序，优先用前者）：

| 机制 | 语义 | 可审计性 |
|---|---|---|
| **① 独立程序入口** | 独立路由 / 独立函数 / 独立模型槽，与角色对话不共用装配点 | 结构性（调用链即可证） |
| **② 不走 G1** | 不经 `prompt_builder.build_messages`（T11 §5 的 G1 注入点） | 结构性 |
| **③ 显式 request 标记** | 共享装配点但显式传 `affect=false`（仓库先例：`include_hidden_prompts=False`，`prompt_builder.py:322/338/435`） | 代码内可见的 `False` |
| **④ 非 LLM** | 纯规则 / 本地小模型端点，不产生 provider 请求 | 零请求断言 |

| # | 入口（T11 行号） | 调用点 | 今日是否发 provider 请求 | 排除方式 | 负向断言 |
|---|---|---|---|---|---|
| N-1 | summary-agent（E26） | `api/routers/chat.py:464` → `:568` → `_generate_chat_events` `:85`；messages 手工拼于 `:533-549` | 是（summary 槽） | **①②**（独立路由 + 不走 G1）；若采纳 G2 则 `:568` 传 `affect=False` | messages 无动机段；请求体无 `steer` 键；affect 调用计数 = 0 |
| N-2 | memory-agent（E25） | `api/routers/chat.py:355` → `:423` → `:85`；messages 手工拼于 `:398-411` | 是（memory 槽） | **①②**（同上，`:423` 传 `affect=False`） | 同上 |
| N-3 | memory-chat（E27） | `api/routers/memory_chat.py:83` → `core/memory/conversation.py:84` → `:605 llm_client.generate(prompt)` | 是（memory 槽，`generate` 而非 `chat`） | **①**（独立入口 + 非 messages 装配，天然无注入点） | `generate` 入参不含动机段；无 `steer`；不产生 precheck |
| N-4 | 记忆二级/归档/情绪/图谱（E28） | `core/memory/secondary_router.py:997`（`memory_client.chat`）、`archiver.py:312/546`、`emotion.py:213`、`graph_mixin.py:245` | 是 | **①②**（自建 messages + `_get_memory_agent_prompt`，独立 helper） | 同上；不得为了"统一注入"把它改成走 G1 |
| N-5 | 上下文摘要 / 工具摘要（E29） | `api/routers/context.py:199`（`get_client("summary")`）→ `:257`；`core/tools/summary_tools.py:129/620` | 是（summary 槽） | **①②** | 同上 |
| N-6 | Dream 后台生成/总结/确认（E30） | `autonomy/dream/generator.py:112`（`get_client(config.model)` `:78`）、`summarizer.py:222`、`confirmation.py:157` | 是（默认跟随 summary 槽） | **①②**（后台任务 + 独立入口；`dream.enabled` 与 motivation 开关**各自独立**） | 梦境候选/总结/确认请求体无动机段与 `steer`；motivation 开关翻转不得改变 dream 行为 |
| N-7 | 打断分类（E31） | `services/interrupt_llm.py:90`（`call_ollama_decision`）、`:74 _call_main_llm`；调用方 `asr_interrupt.py:128`、`agent_interrupt_user.py:274` | 是（3.0s / 15.0s 超时约束） | **①④**（独立 helper + 独立小模型端点 `/api/generate`） | 判定请求无动机段、无 `steer`；**不得**因动机开关增加任何调用或延迟 |
| N-8 | 弹幕审核（E35） | `services/live_client.py:360` → `services/firewall.py:108 filter_message` | **否**（纯规则：限频/去重/长度/用户/关键词） | **④**（非 LLM，不适用） | 零 provider 请求；若将来引入 LLM 审核，必须走 **③ `affect=false`** 并新增 E36 行 + 负向用例，不得并入 E19-A |
| N-9 | 日记 / 反思（E32） | `autonomy/reflection/diary/generator.py:127` | 是 | **①②**（后台生成） | 同上 |
| N-10 | 插件上下文 LLM（E33） | `core/plugins/context.py:113-117`（`PluginLLMContext.chat`） | 视插件 | **①③**（插件自有 client；默认不启用） | 插件调用不带 `steer`；不得由插件侧自行注入动机段 |
| N-11 | 自主规划（E17） | `autonomy/core/planner/action_planner.py:141` / `:167` | 是 | **②③**（规划 JSON 非角色回复；动机文本由 T12 `prompt_context` 承接，不在规划器内注入） | 规划请求无动机段、无 `steer` |

**红线**（与 AC-15「不得静默跳过用户对话」配对）：

1. **默认纳入，排除需登记**：任何新增/改动的调用点默认纳入动机；只有本表逐条列明的可排除。以"不在 census 里"为由静默排除，等同漏接入。
2. **`affect` 标志的默认值必须是 `true`**（不注入的默认会静默跳过用户对话，比多注入一次严重）。代价是每个共享装配点都必须列出**全部**调用者，所以机制 ①② 优先于 ③。
3. **排除清单变动走 s0601**：新增/删除排除项属契约变更，必须同步负向测试（T08-M10），不得只改本表。
4. **排除只针对"动机注入"，不针对"故障隔离"**：被排除的入口同样不得因 affect 熔断而被阻断（§4.4 按调用点归因）。

### 2.6 shadow 下"最终出站逐字段不变"的实现方式

**单一构造点 + 零改写**：

```text
outbound = build_outbound(baseline, patch_or_none)
   if patch_or_none is None:  return baseline      # 同一对象，不是副本
   else:                      return apply(baseline, patch)
```

1. **先基线后候选**：`baseline` 必须按 v1 老路径一次性构造完成（messages / TTS payload / provider 请求体），候选计算**只读** `baseline`，不得反向修改它。
2. **对象身份即证据**：`delivery != sent` 时返回的必须是 `baseline` **同一对象**（实现层用 `assert out is baseline`）。这比"内容相等"更强：连键序、浮点格式化、时间戳都不会漂移。
3. **候选不进出站容器**：候选写入独立容器 `shadow_report`（三个子键 `prompt_candidate` / `tts_candidate` / `intent_candidate` + `diff`），该容器**永不出现在** provider 请求体、WS 帧或 TTS 调用参数中。
4. **`steer` 恒 `null`**：`outbound["steer"] = None` 在 `delivery != sent` 时无条件成立；`units` 相关字段不得出现（不是 `units=0`，而是**不存在** steer 对象）。
5. **不发送、再删除**（明令禁止）：不得"先按候选构造请求、发出前把候选字段剥掉"。此类实现无法证明 `steer` 未被短暂写入 provider 队列，也无法证明 TTS 未被调用；AC-6「精确断言三类出站 payload」会因此失守。
6. **不预取副作用**：`shadow` 不得调用 CX-S precheck（会占用 `steer_request_id`、写 CX-S 审计、可能创建 binding）。候选方向只能基于**已缓存**能力（`capabilities()` 缓存，§4.6）在本地计算；能力缓存未命中时，`shadow` 记 `intent_candidate.status="unmapped"` 并只进报告。
7. **视觉不渗透**：`shadow` 下视觉证据只进 `shadow_report.visual`；`appraisalCreatedPayload.fusion_delta` 必须为 `0`（schema 已有 if-then 约束），且不产生"视觉判定为中性"的事件（t5 INV-8 / t6 §8.2）。

### 2.7 明令禁止的做法

| 禁止 | 后果 |
|---|---|
| 让契约默认 `mode=shadow` 在 `enabled=false` 时开始采集 | 未授权采集与写 episode，违反 AC-9 授权口径；由 §2.2 与 T08-M07 阻断 |
| 以"用户改了 `mode=enabled`"反写 `autonomy.enabled=true` | 两套授权被合并，用户无法在不放开动机的情况下启动自主系统 |
| 把 `observe` 下的 `*_enabled=true` 当成生效（或作为"升级到 enabled"的暗示） | `observe` 会比 `shadow` 更容易改变出站，四级单调破裂；AC-6 基线语义变形 |
| 把 `mode` 当成"只关 STEER"的开关 | 提示词/TTS 会漏改，AC-6 直接失败 |
| 在 shadow 里构造完整候选请求再"发出前清空" | 无法证明零副作用，且 TTS 侧副作用不可撤销 |
| 用 `units=0` 代替 `steer:null` | 违反"显式 null 才是关闭"，且 `steerAck` 会带出 `degraded` 语义混淆 |
| 让 `visual_influence` 在 shadow 下改变 appraisal | 违反 T5 §6.1 闸 1（`shadow` 只算 `reported_weight`，`applied=0`） |
| 省略 `steer` 键 | 旧 direct 契约 400；新 provider 契约要求"合法 steer 或 null" |
| 在 §2.5 清单外"顺手排除"某条角色对话入口 | 用户可见回复静默失去动机，违反 AC-15 的"不得静默跳过" |

---

## 3. 仲裁输入与输出

### 3.1 输入（`ArbitrationInput`，只读、纯内存）

| 组 | 字段 | 来源 | 缺失/非法时 |
|---|---|---|---|
| 身份 | `cxo_agent_id` / `session_id` / `turn_id` / `generation_round` / `engine_slot` | 调用方（T11 编排） | `motivation_event_invalid`(422) |
| 闸门 | `gate.enabled` / `gate.auto_start` / `gate.configured_mode` | CX-O 配置快照（`server/autonomy/config.py:111/112` + `autonomy.motivation_v2.mode`），由编排层注入 | 缺失一律按 `false` / `"shadow"`（fail-closed：缺 `enabled` 视为未启用） |
| 闸门 | `effective_mode` / `mode_cause` / `forced_off`（`resolve_effective_mode` 的三元输出）+ `mode_forced_off` 原因 | §2.2 纯函数；**只算一次** | 缺失即拒绝仲裁（`motivation_state_corrupt`），不得在 `arbitrate` 内二次求交 |
| 状态 | `state_version` | T5 reducer | 缺失拒绝；与 `episode.state_version` 不一致按 §3.3 P06 |
| 状态 | `episode`（`episode_id/status/valence/arousal/control/certainty/confidence/state_version`） | T5 | `null` = 无 episode（合法，走 P11） |
| 状态 | `needs`（8 项只读快照，含 `steer_mappable`） | T5 + `needsCatalog` | 缺项按 `motivation_state_corrupt`(409) |
| 意图 | `intent`（`intent_id` / `intent_version` / `state_version` / `status` / `ttl_s`\|`expires_at` / `direction_selection` / `confidence`） | T8 上一轮产出或 T7 回投 | 缺失 → P02 |
| 时间 | `now`（唯一时间源，UTC） | 调用方注入 | 禁止内部读系统时钟 |
| TTL | `intent_ttl_s`（≤30）、`now` 与 `expires_at` | config + intent | — |
| 归零 | `control.zero_epoch` / `steer_force_null` / `visual_zero_epoch` / `visual_enable_epoch` / `zeroed_at`；以及 T8 自持 `intent_issue_ledger`（P05 用） | T5 §7 + T8 记账 | 缺失视为 `zero_epoch=0`；账本缺失按 §3.3 注退化 |
| 授权 | `grants`（`prompt_context` / `tts` / `steer` / `visual_influence`）+ `authorization_revoked` | CX-O 设置页 | 撤回 → P03；`effective_mode != enabled` 时四开关一律按 `false` 使用并落 `switch_refusals`（§3.3.1） |
| 映射 | `cx_agent_mapping`（`cxo_agent_id → integer ≥1`） | config | 空/缺键 → P04，**禁回落 1** |
| 能力 | `capabilities`（`model_tag` / `supported_dirs` / `a10_status` / `bind_ack` / `decision_runtime` / `visual_tap` / `vllm` / `compat_sha`） | CX-S 能力缓存 | 未命中 → 走 §4.6 拉取；拉取失败 → P10 |
| 熔断 | `breaker`（`state` / `opened_at` / `consecutive_failures`） | §4.2 | 缺失视为 `closed` |
| 视觉 | `visual_evidence`（`visual_status` / `calibration_passed` / 注册表版本 / `expires_at` / 权重 / `fixture`） | T6/T10 | 缺失 → `missing`，零增量 |

**纯度约束**：`arbitrate` 不得 I/O、不得网络、不得读 wall clock、不得改入参；同一 `(input, config)` 任意次调用逐位相同。网络动作（precheck / bind / capabilities）只能在仲裁**返回之后**由编排层发起。**闸门求交同样必需是纯函数且只算一次**：允许放在编排层（`resolve_effective_mode`）或放在 `arbitrate` 入口，但不得两处各算一次——双算会让 `audit.mode_forced_off` 与实际 `delivery` 分叉。

### 3.2 输出（`PolicyDecision`）

```text
PolicyDecision {
  decision      : "accept" | "downgrade" | "reject" | "expire"
  delivery      : "sent" | "withheld_shadow" | "withheld_observe" | "withheld_mode_off" | "withheld_policy"
  reason_code   : str                 # errors.md 词表，或 policy_* / switch_* 内部词（§3.3.1）
  retry         : "no"|"same_request_limited"|"after_repair"|"rearbitrate"|"safe_restart_once"|"poll"
  intent_id     : str | null
  intent_version: int | null
  state_version : int
  steer         : SteeringSpec | null  # 最终出站值；非 accept 恒 null
  prompt_patch  : object | null
  tts_instruction: object | null
  shadow_report : object | null        # 仅 shadow
  precheck_request: object | null       # 仅 accept + steer_effective；由编排层发出
  audit         : {
    decision_path:[P01..P13],
    breaker_state,
    capability_age_ms,
    downgrade:{from,to,why},
    effective_mode,                      # 新增：§2.2 的唯一结果
    mode_forced_off:{configured_mode, cause} | null,   # 新增：gate 强制关闭留证
    switch_refusals:[{switch, reason:"switch_requires_enabled", mode}]   # 新增：§3.3.1
  }
}
```

`decision` / `delivery` 的取值组合必须落在 §2.3 的 `delivery` 判定表内；`steer != null` **当且仅当** `decision ∈ {accept, downgrade}` 且 `delivery == "sent"`（`downgrade` 内部再按 P11/P12 分流：P11 恒 `null`，P12 在 `sent` 下可为降级后的 spec；判据见 §9 INV-T8-2）。

### 3.3 决策优先序（固定，首个命中即返回）

顺序写死以保证确定性；越靠前者越"不可修复/不可重试"，且必须先于任何网络调用。

| # | 条件 | `decision` | `reason_code` | `retry` | 出站 `steer` |
|---|---|---|---|---|---|
| P01 | `effective_mode == "off"`（含 §2.2 gate 强制关闭） | `reject` | `policy_mode_off` | `no` | `null` |
| P02 | `intent == null` 或 `intent.status ∉ {active}` | `expire` | `intent_expired` / 对应 `superseded`/`rejected` | `rearbitrate` | `null` |
| P03 | `authorization_revoked == true` | `reject` | `privacy_authorization_required` | `no` | `null` |
| P04 | `cx_agent_mapping` 缺 `cxo_agent_id` 键 | `reject` | `agent_mapping_missing` | `after_repair` | `null` |
| P05 | `steer_force_null == true`，或 `intent_issue_ledger[intent_id] < control.zero_epoch`（见下注） | `reject` | `policy_zeroed` | `rearbitrate` | `null` |
| P06 | `now >= expires_at`（相等即过期） | `expire` | `intent_expired` | `rearbitrate` | `null` |
| P07 | `intent.state_version < state_version` 或 `episode.state_version > state_version` | `expire` | `intent_state_version_stale` | `rearbitrate` | `null` |
| P08 | 能力 `unsupported_model_for_affect` / 请求含图且 `visual_tap_unsupported` | `reject` | 同名码 | `no` | `null` |
| P09 | `a10_status ∈ {unavailable, coverage_mismatch}`（任一候选） | `reject` | `a10_unavailable` / `a10_coverage_mismatch` | `after_repair` | `null` |
| P10 | `breaker.state == open`（affect 端点级） | `reject` | `cx_s_unavailable` | `same_request_limited` | `null` |
| P11 | 证据不足：`episode == null`、`episode.status ∈ {decaying, ended}`、`episode.confidence < 阈值`、或 `direction_selection.mode == none` | `downgrade` | `policy_insufficient_evidence` | `rearbitrate` | `null` |
| P12 | 增益/units/正反极/单轮变化率超限，但可裁到界内 | `downgrade` | `policy_downscaled`（附 `details.from/to`） | `no` | 降级后的合法 spec |
| P13 | 其余 | `accept` | `ok` | `no` | 候选 spec（`delivery=sent` 时非 null） |

- **P01 覆盖两种来源**：用户显式 `mode=off`，与 gate 强制关闭（§2.2）。二者的 `reason_code` 与 `retry` 相同，区别只在 `audit.mode_forced_off` 是否非 `null`；`switch_refusals` 在 P01 命中时**不填**（`off` 下"拒绝某开关"无意义，全部惰性）。
- **`intent_issue_ledger` 是 T8 自持的进程内记账表**（`intent_id → 签发时的 zero_epoch`），**不是** `intent` 契约字段：`motivation_v2_ext.schema.json#/definitions/intent` 是 `additionalProperties=false`，没有也不允许新增 `zero_epoch`。P05 的纪元比较只能走该账本；账本丢失（进程重启）时降级为"只认 `steer_force_null` + P07 的 `state_version` 前进"，仍能保证失效，但 reason 会从 `policy_zeroed` 退化为 `intent_state_version_stale`（审计必须记录该退化）。
- P01~P07 在**任何模式**下都执行（包括 `shadow`）：`shadow` 也要把"若真发会不会被拒"算出来，否则 `shadow_report` 无法解释 AC-6 的"候选与基线差异"。
- P09/P10 需要能力/熔断快照；`shadow` 用**缓存**快照判断，不发起新请求（§2.6 第 6 条）。
- P12 的裁切不得"静默截断"：`details.from/to` 必填，`audit.downgrade` 必写，且必须可回溯到具体越界量（对齐 t5 §6.1 闸 6 的 fail-closed 精神：能裁就裁并留证，不能裁就 `reject`）。

#### 3.3.1 开关级拒绝（`switch_requires_enabled`，已裁决 D-4）

> **裁决**：`observe`（以及 `shadow` / `off`）下四开关一律**不生效**，即"零影响模式"；用户在非 `enabled` 模式下把开关置 `true` 属**被拒绝**的请求，必须留证。

```text
for each switch in {prompt_context, tts, steer, visual_influence}:
    if grants[switch] == true and effective_mode != "enabled":
        effective[switch] = false
        audit.switch_refusals.append({
            switch: switch,
            reason: "switch_requires_enabled",     # policy 层内部词
            mode:   effective_mode,
        })
```

实现规则：

1. **不新增错误码**：`errors.md` 38 码中无 `switch_requires_enabled`，因此它是 **policy 层内部词**（与 `policy_mode_off` / `policy_zeroed` / `policy_insufficient_evidence` / `policy_downscaled` / `policy_switch_disabled` 同域），**不写入** `errors.md`，HTTP 层不得把它当新码输出。新增码属 s0601 范畴。
2. **不改变 `decision`**：开关拒绝是通道级事实，不是 intent 级结论。`observe` 下仍可能 `accept`/`expire`，`delivery` 仍按 §2.3 判定表（`withheld_observe`）。把开关拒绝写成 `decision=reject` 会让"intent 合法但当前模式不投递"不可表达。
3. **`reason_code` 的取值规则**：命中 P01–P12 时保留其 reason（不可修复者优先）；仅当命中 P13（原 `ok`）且 `switch_refusals` 非空时，才把 `reason_code` 替换为 `"switch_requires_enabled"`（否则会出现"结论 `ok` 但什么都没发"的自相矛盾）。`audit.switch_refusals` **始终**填写。
4. **不得升级模式**：开关为 `true` **不得**被解释为"用户想自动切到 `enabled`"，也**不得**写回配置。用户必须三段都显式给到（`enabled`、`auto_start`、`mode=enabled`）才生效。
5. **`enabled` 但四开关全 `false`** 是另一个独立情形：不产生 `switch_refusals`（没有"被拒的请求"），`delivery=withheld_policy`、`reason_code="policy_switch_disabled"`（同为 policy 内部词）。

### 3.4 四态语义（互斥、不可互相顶替）

| `decision` | 含义 | 允许的后续 | 不得写成 |
|---|---|---|---|
| `accept` | 本轮意图合法且可执行 | precheck → join → bind | "已完成注入"（bind 未回执前） |
| `downgrade` | 本轮意图成立但被削（降 units / 单方向 / 转无 steer） | 同 accept；或 `steer=null` 继续聊天 | "reject"（否则丢失可解释性） |
| `reject` | 本轮不可注入，且重发同一请求不会变好（除 `after_repair`/`rearbitrate` 外） | 按 `retry` 处理；聊天继续（除 P03） | "已降级为恒等，可视为无 STEER 残留"（残留需引擎确认） |
| `expire` | 时间/版本失效，旧 decision version 不得执行 | 新 `intent_version` 重新仲裁 | "reject"（会丢失"必须 rearbitrate"的语义） |

---

## 4. 熔断与降级

### 4.1 端点分类（决定"能不能退化为 null"）

| 端点类 | 典型失败 | 归口 | 退化为 `steer:null` 继续聊天 |
|---|---|---|---|
| `affect_precheck` | 503 / 连接失败 / 超时 | `cx_s_unavailable` | **可以**（聊天端点正常） |
| `affect_binding` | bind 拒绝 / 部分提交 / 结果不确定 | `decision_binding_rejected` | **不可以**（须引擎确认后 `steer:null` 整轮重试一次） |
| `capability` | 能力查询失败 | `cx_s_unavailable` | 可以（按缓存或 P08/P10） |
| `chat`（主生成） | 连接失败 / 5xx / 中断 | 既有 provider 错误 | **不可以**——不得翻译成 `steer:null` 成功（§4.4） |

### 4.2 熔断状态机（按端点类独立）

```text
closed --(连续失败 ≥ 3)--> open --(冷却 30s 到期)--> half_open
half_open --(单探针成功)--> closed
half_open --(单探针失败)--> open（冷却翻倍，上限 300s）
open --(chat 端点仍可用)--> 该端点类全部请求立即 reject，不发起网络
```

- 三个阈值（`failure_threshold=3`、`cooldown_s=30`、`max_cooldown_s=300`）**未在冻结 config 中**，属实现期常量，需 T8 实现时登记并允许覆盖（与 D-5 同类问题，见 §8.2）。
- 熔断只作用于 `affect_precheck` / `affect_binding` / `capability` 三类；**不得**因为 affect 熔断而阻断主生成。
- 熔断状态必须进 `audit.breaker_state`，且 `PolicyDecision.reason_code` 用 `cx_s_unavailable`（`retry=same_request_limited`），不得新造码。

### 4.3 有限重试：两类必须分开

| 类别 | 允许次数 | 触发 | 强制前置 | 违反即 |
|---|---|---|---|---|
| `same_request_limited` | 同一 `steer_request_id` **至多一次** | `motivation_persist_error` / `jev_unavailable` / `cx_s_unavailable` | 必须复用同一 request id 与同一 `candidate_execution_hash` | 第二次仍失败后**不得**有第三次 |
| `safe_restart_once` | 整轮 `steer:null` 重启 **恰好一次** | `decision_binding_rejected` / `decision_deadline_exceeded` | 引擎确认"候选从未提交或已完整撤销且无残留"（deadline 超时）或"会话可安全重建"（bind 拒绝/不确定）；**且**首 token 未出受控缓冲 | 第二次失败后不得再重试 |

- 两者**不可互换**：`same_request_limited` 是"同一请求再发一次"，`safe_restart_once` 是"新一轮 null 生成"。把 bind 拒绝当作"再发一次 precheck"会绕过"不得假定恒等"。
- `safe_restart_once` 重启的记账：`generation_round` 不改（未产生 token 即不算新生成轮），但已签发 binding 必须置 `cancelled`，新签发独立 `restart_count=1`；`restart_count ≥ 2` 直接 `decision_stream_started`（`retry=no`）。

### 4.4 两种 CX-S 故障必须区分

| 情形 | 判定依据 | 策略动作 | 禁止 |
|---|---|---|---|
| **CX-S affect 端点 503，聊天端点正常** | 失败发生在 `affect_precheck`/`affect_binding`/`capability` 调用；主生成请求尚未发出或可正常发出 | 熔断该端点类；`steer:null`；`retry=same_request_limited`；聊天照常（矩阵："熔断并 null / 是"） | 因 affect 故障阻断主生成；把聊天也标 503 |
| **CX-S 聊天端点整体不可用** | 失败发生在主生成 provider 调用（连接失败/5xx/中断） | 走**既有** provider failover 或显示错误；不产生新的 `steer:null` 成功记录 | 把它写成"已以 null 继续"；承诺"CX-S 宕机仍经 CX-S 聊天"；伪报 AC-8 通过 |

实现口径：**按调用点归因，不按错误文本猜**。编排层必须在发起调用时就把"这是 affect 调用还是 chat 调用"绑进上下文；`cx_s_unavailable` 只能由 affect 调用点抛出。T08-F03 以"审计中不存在 `steer=null 已继续` 且 provider 调用失败被原样上报"为断言。

### 4.5 生成前失败 vs 流开始后（以 t6 为分界）

| 时点 | 允许 | 禁止 | 码 |
|---|---|---|---|
| 生成前（`t0` 前预检/编译/A10 失败） | `steer:null` 另发一次无注入生成（`retry` 按 §3.3） | 发主 GEN 后再报预检错 | `a10_unavailable` / `unavailable 422/409` |
| `t0`~`t4`（join 未提交且确认无残留） | identity release，继续到 decode | 假定"一定无残留" | `decision_deadline_exceeded` |
| `t4` 失败且首 token 未出受控缓冲 | 取消并 `steer:null` 整轮重试**一次** | 假定恒等、`t4` 后仍标 `applied` | `decision_binding_rejected` |
| 首 token 已对外可见（`stream_started=true`） | 既有流错误路径 | **任何**整轮重试/静默重发 | `decision_stream_started`（`retry=no`） |

`stream_started` 的唯一来源是 `steerAck.stream_started`（T9 §4.2 b7）与本地 t6 观测；**不得**用本地计时推得。

### 4.6 能力缓存

| 项 | 口径 |
|---|---|
| 缓存键 | `(cx_s_base_url, model_tag)` |
| 缓存值 | `capabilities` 全量 + `fetched_at` + `compat_sha` + `visual_tap` |
| TTL | 复用 `request_cache_ttl_s`（default 300，上限 300）——冻结 config 无独立 capability TTL 键（D-5） |
| 不缓存 | `precheck`（每个 `generation_round` 必新 ID）、`binding`（一次性）、`steer_request_id` |
| 负缓存 | 能力查询失败时缓存"不可用"短时长，避免风暴；时长常量未冻结（D-5） |
| 过期行为 | `age > TTL` 时，`enabled` 路径必须先刷新再仲裁；刷新失败 → P10；`shadow` 路径不刷新（§2.6） |
| 失效触发 | `model_incompatible` / `compat_mismatch` / `unsupported_model_for_affect` 一律立即清除缓存，防止用旧能力继续注入 |

---

## 5. 归零 / 撤回 / 过期：如何让下一轮立即失效

### 5.1 失效链（单一凭据原则）

```text
用户点“立即归零”
  → T5 zero_control.zero_epoch += 1、steer_force_null = true、state_version += 1（真实状态变更）
  → 下一轮 arbitrate 读到新的 zero_epoch 与 state_version
  → P05 命中（zero_epoch 变大）→ reject/policy_zeroed，steer=null
  → 即使 P05 顺序被绕过，P07 也会因 state_version 前进而命中 intent_state_version_stale
```

1. **不缓存归零状态**：`control` 必须每轮重新读取，禁止在长生命周期对象里缓存 `zero_epoch`（缓存即失去"立即"）。同理 `enabled` / `auto_start`（§2.2 第 5 条）。
2. **不新造错误码**：归零以 `state_version` 单调推进作为唯一凭据，落到 `policy_zeroed`（`retry=rearbitrate`）；必要时以 `intent_state_version_stale` 兜底。`errors.md` 无 zero 专用码，新增码属 s0601 范畴。
3. **in-flight binding 一律置 `cancelled`**（不是 `expired`）：`expired` 的语义是 TTL 到期，混用会让审计无法区分"用户撤回"与"时间到期"。迁移合法性见 `compatibility_matrix.md` B02。
4. **归零不重置状态**（t5 INV-7）：`needs`/`focus`/`episode` 不变；三开关也不自动改写，由用户单独确认。
5. **撤回授权**走 P03，与归零分离：撤回停止采集并 `reject/privacy_authorization_required`（`retry=no`），不因重试绕过。
6. **TTL 过期**走 P06，`retry=rearbitrate`；同一 `intent_id` lineage 允许以递增 `intent_version` 绑定新 `state_version`（FR-10），但**旧 binding / 旧 request id 不得重放**（compatibility_matrix §4-R1）。
7. **关掉 `enabled` 与归零的区别**：`enabled=false` 是"整体停用（含停止采集）"，归零是"停止影响出站但继续采集"。二者都必须在同一轮立即生效，但 `enabled=false` 的凭据是配置快照（§2.2），归零的凭据是 `zero_epoch`；不得用一个替代另一个。

### 5.2 与 T15 删除的边界

| 维度 | 归零（本文件） | 撤回授权（本文件） | T15 跨仓删除 |
|---|---|---|---|
| 目的 | 撤销**控制**（停止影响出站） | 停止**采集**与后续使用 | 删除**数据**（事件/episode/缓存/张量引用） |
| 数据后果 | 不删任何数据；`needs`/`episode` 保留 | 停止新采集；在途请求取消或禁止回写 | 两阶段 `accepted→propagating→deleted/failed/pending_retry` |
| 状态凭据 | `zero_epoch += 1`、`state_version += 1` | 授权位 + `privacy_authorization_required` | `deletion_id` + `deletion_epoch` + tombstone |
| 对仲裁的影响 | P05 → `reject/policy_zeroed` | P03 → `reject/privacy_authorization_required` | 被删 episode/evidence 在下一轮已不可解析 → `policy_insufficient_evidence`（P11）；若引用丢失导致状态不可信 → `motivation_state_corrupt` |
| 不可替代 | 归零不能当删除用 | 撤回不等于删除完成 | 删除不负责"撤销控制"：删除期间仍须归零才能保证零影响 |
| 可恢复 | 用户重新开启后**不复活**旧证据（t5 §6.4） | 重新授权 = 新采集，旧 in-flight 不复用 | `deleted` 为终态，不可回退（§4-R4） |

**边界断言**：删除达到 `deleted` **不代表**本轮自动 `steer:null`；反过来归零也**不代表**数据已删。二者必须在审计里分别留痕（`policy.zeroed_at` vs `deletionReceipt.deletion_id`），不得用其中一个的完成状态替代另一个。

---

## 6. 性能：NFR-2 基准包接入

### 6.1 接入方式

```powershell
python bench_policy.py --impl <module>:<function>
# 例（T8 实现后）：--impl cxo_policy_bench:arbitrate_once
```

- 被测函数签名固定 `func(case: dict) -> Any`；`case` = `bench_inputs.json` 解析结果，**只读**（就地修改会被判 `input_integrity=mutated` → `status=impl_error`）。
- `arbitrate_once(case)` 的语义：取 `case["workload"]`（1 agent / 1 session / 1 episode / 8 needs / 16 events / 4 candidates）+ `case["policy"]`，**一次性**构造 `ArbitrationInput`，调用 `AffectPolicy.arbitrate` **一次**，返回 `PolicyDecision`（返回值只需参与 sink，不做断言）。
- 不得在函数内做 `json.loads`/文件读取；`case` 已是内存字典。
- 脚本侧协议不可覆盖：`warmup=100` / `iterations=1000` / `rounds=3` / `p95_max_ms=20` / `method=nearest_rank` 均来自 `bench_inputs["benchmark"]`（`const`），命令行覆盖会被脚本标为"仅调试、不能作为 NFR-2 证据"。
- `status` 语义必须原样保留：未给 `--impl` 一律 `stub_not_benchmark` 且 `conformance.pass=null`；**stub 数值不得作为 AC-16 证据**。

### 6.2 计入口径（属于"纯内存仲裁"）

计入：`ArbitrationInput` 构造（从已解析的 `case` 字典做字段映射）、闸门求交（§2.2 纯函数）、模式判定、§3.3 十三条优先序、开关拒绝（§3.3.1）、方向裁切/降级、`PolicyDecision` 组装。

不计入（`bench_inputs.json` 的 `exclusions` + 本设计补充）：

1. 网络往返（CX-S precheck / bind / capabilities / 任何 HTTP）。
2. JEV 判定分支与模型推理。
3. 视觉编码、tap 与视觉融合。
4. CX-S 侧 STEER 编译与 A10 复算。
5. `candidate_execution_hash` / `binding_hash` 计算（属 CX-S 编译产物，仲裁只消费）。
6. SQLite / JSONL 读写、审计序列化（`json.dumps` 报告、日志格式化、时间戳字符串化）。
7. 入站 `jsonschema` 校验（属事件入库/持久化路径）。
8. 进程启动、`import`、config 加载、`case` 加载、首次分配/GC 冷启动（预热 100 次吸收）。
9. 熔断/能力缓存的网络刷新（若刷新发生，该次样本必须作废并记录原因，不得计入 P95）。
10. 配置热重载与 `enabled`/`auto_start` 的磁盘读取（§2.2 的快照由调用方在计时外构造）。

### 6.3 证据链要求

- 三轮原始逐次样本（`rounds[].samples_ms`）+ 每轮 P50/P90/P95/P99 + `protocol_matches_frozen` + `machine`/`python` 必须同批落盘（`--json-out`）。
- `protocol_matches_frozen=false` 或 `input_integrity=mutated` 时，报告**不得**被判为 AC-16 证据。
- 只报平均值不报分布 = 不合格（脚本已内置，`conformance.per_round_p95_ms` 必填）。

---

## 7. 测试计划（31 项）

分组：M=模式与出站（10）、A=仲裁（11）、F=熔断/降级（7）、P=性能（3）。全部标注所需证据类型；真机层由 T11/T16 另计。

### 7.1 M 组：模式与出站（AC-6 / AC-15 排除面）

| ID | 用例 | 断言 |
|---|---|---|
| T08-M01 | 真值表 64 组合参数化（4 mode × 4 开关全布尔），期望由 §2.4 的 28 例规格化推导，28 例为最小必跑集 | 每组断言 messages / TTS / steer / 视觉四项出站与 `delivery` 同时符合 §2.3 + §2.4；任一格错即失败 |
| T08-M02 | shadow 逐字段零差异 | `messages` 与基线同序同内容（逐字段 diff 为空）；TTS payload 逐字段相等；`steer` 键存在且为 `null`；无 steer 对象/无 `units`；**CX-S 请求计数 = 0**、未分配 `steer_request_id` |
| T08-M03 | shadow 必须记录候选 | `shadow_report` 含 `prompt_candidate`/`tts_candidate`/`intent_candidate`/`diff` 四键；缺任一即失败（防"不发送也不记录"） |
| T08-M04 | observe 出站零差异（D-4 已裁决：零影响模式） | 三类出站与基线一致且**无候选产生**；`delivery=withheld_observe` |
| T08-M05 | enabled + `steer_enabled=true` 合法注入 | 产生 precheck 请求体；binding 走 `prepared→selected→committed`；`candidate_execution_hash` 64 hex；`ack.applied=true` 且 `t4_ms < t5_ms` |
| T08-M06 | 开关正交 | 只开 `prompt_context` 时 TTS/steer 出站不变；单开任一开关不改变其余三项；（证明 §2.4 的等价类划分成立） |
| **T08-M07** | **`enabled=false` 压倒**（新增） | `resolve_effective_mode(false, *, *) == ("off","enabled_false",True)`；`mode=enabled` + 四开关全 true 时：零采集、零候选、零网络；三通道出站逐字段为基线；`delivery=withheld_mode_off`；`audit.mode_forced_off.cause=="enabled_false"`；**断言不因契约默认 `mode=shadow` 而开始采集** |
| **T08-M08** | **`auto_start=false` 压倒**（新增） | `resolve_effective_mode(true, false, "enabled") == ("off","auto_start_false",True)`；同上出站基线；`audit.mode_forced_off.cause=="auto_start_false"`；断言运行期不得回写 `auto_start` |
| **T08-M10** | **显式 `off` 与全放行的 cause 区分**（新增，对齐 §5 E5–E8） | `resolve_effective_mode(true, true, "off") == ("off","mode_off",False)`（不写 `audit.mode_forced_off`）；`resolve_effective_mode(true, true, m) == (m,"ok",False)`，`m ∈ {observe, shadow, enabled}`；断言四行出参投影为 `effectiveMode` 后均过 ext schema |
| **T08-M09** | **非 enabled 模式下开关被拒**（新增，D-4） | `observe` / `shadow` 下逐个置 `true`：该通道 `effective=false`；`audit.switch_refusals` 含 `{switch, reason:"switch_requires_enabled", mode}`；`delivery` 不变（`withheld_observe`/`withheld_shadow`）；`shadow` 仍算候选但不投递；**CX-S 请求计数 = 0、`steer_request_id` 未分配**；断言不得把开关 true 当作升级到 `enabled` |
| **T08-M10** | **排除清单不被注入**（新增，§2.5） | 对 N-1/N-2/N-3/N-6/N-7/N-8 逐条（其余条目同法扩到 N-1~N-11）：请求体/调用参数无动机段、无 `steer` 键、affect 调用计数 = 0；N-8 追加"零 provider 请求"；`enabled=true` 且四开关全开时仍为 0（证明不受全局开关影响） |

### 7.2 A 组：仲裁（AC-7 / AC-8）

| ID | 用例 | 断言 |
|---|---|---|
| T08-A01 | `effective_mode=off`（含用户显式 off 与 gate 强制 off） | 不采集、不算候选、不发网络、出站基线、`steer=null`、`reason_code=policy_mode_off`；强制 off 时 `audit.mode_forced_off` 非空 |
| T08-A02 | `agent_mapping_missing` | `reject` + `steer=null` + `retry=after_repair`；**禁止回落 agent 1**（断言请求体无 `cx_agent_id=1`） |
| T08-A03 | intent TTL 过期（含 `now == expires_at`） | `expire` / `intent_expired` / `retry=rearbitrate` / `steer=null` |
| T08-A04 | `state_version` 落后 | `expire` / `intent_state_version_stale`；旧 binding 不执行（`committed` 计数不增） |
| T08-A05 | 归零 | `zero_epoch` 递增后**下一轮立即** `reject/policy_zeroed`；所有 in-flight binding → `cancelled`；`needs`/`episode` 未被重置（INV-7） |
| T08-A06 | 授权撤回 | `reject/privacy_authorization_required`；采集停止；`retry=no`；重试仍失败 |
| T08-A07 | A10 `unavailable` / `coverage_mismatch` | `reject` + `steer=null`；**聊天请求仍发出**（provider 调用 = 1） |
| T08-A08 | Qwen4 / `unsupported_model_for_affect` | `reject`；不加载 q36 方向；`steer=null`；聊天继续 |
| T08-A09 | 证据不足（无 episode / decaying / ended / 低 confidence / 方向不可映射） | `downgrade`；`audit.downgrade.why` 必填；`steer=null` 或合法降级 spec |
| T08-A10 | 增益 / units / 正反极 / 变化率越界 | `downgrade` + `details.from/to`；可裁到界内则注入合法 spec，不可裁则 `reject`（不得静默截断） |
| T08-A11 | 视觉未校准 / 缺失 / 已归零 | 只进 `shadow_report` 或 `visual_status=missing`，`steer` 不变；`fusion_delta=0`；**missing ≠ 中性**（不产生 appraisal 事件） |

### 7.3 F 组：熔断与降级（AC-8）

| ID | 用例 | 断言 |
|---|---|---|
| T08-F01 | affect 端点 503 + 聊天正常 | 熔断 `open`；`steer=null`；`retry=same_request_limited`；**聊天请求照常发出** |
| T08-F02 | 熔断冷却 → `half_open` 单探针 → `closed` | 冷却期不再发起 affect 调用（计数 = 0）；恢复后一次成功即 `closed` |
| T08-F03 | CX-S 聊天端点整体不可用 | **不得**伪报 `steer=null` 已继续：断言既有 provider 错误/failover 被原样上报，审计无"null 已修复"记录 |
| T08-F04 | `t4` bind 拒绝（首 token 未出） | `safe_restart_once` 恰好 1 次 `steer:null` 整轮重试；`restart_count=1`；第二次失败不再重试 |
| T08-F05 | `stream_started=true` 后故障 | `decision_stream_started` / `retry=no`；provider 调用次数 = 1；无静默重发/无第二次生成 |
| T08-F06 | `same_request_limited` 上限 | 同一 `steer_request_id` 第二次仍失败后**没有第三次**（调用计数 = 2） |
| T08-F07 | 能力缓存命中 / 过期 / 负缓存 | TTL 内 capability 查询次数 = 1；过期后 +1；负缓存期内不发新查询；`model_incompatible` 立即清缓存 |

### 7.4 P 组：性能（AC-16 / NFR-2）

| ID | 用例 | 断言 |
|---|---|---|
| T08-P01 | `bench_policy.py --impl` 实测 | `status=measured`、`protocol_matches_frozen=true`、3 轮 P95 ≤ 20ms、原始逐次样本落盘 |
| T08-P02 | 实现纯度 | bench 期间网络/DB/`json.dumps` 审计/时钟读取调用计数 = 0；`input_integrity=unchanged` |
| T08-P03 | 协议偏离保护 | `--iterations` 覆盖时脚本标记"仅调试"，该结果不得作为 NFR-2 证据（脚本既有行为回归） |

**证据要求**：M/A/F 组以 mock provider + 出站抓包快照 + `PolicyDecision` JSON 为证据；P 组以 `bench_policy.py` 的 JSON 报告为证据。真机 35B JEV/视觉集成归 T11，本文件不据此声明真机闭环。

**计数**：31 项 = M 10 + A 11 + F 7 + P 3。新增 4 项（M07/M08/M09/M10）全部为 2026-12-12 裁决派生，其余 27 项口径不变。

---

## 8. 裁决结果与未决项

### 8.1 已裁决（2026-12-12，不得再作为阻塞项）

| # | 事项 | 裁决 | 落点 | 派生测试 |
|---|---|---|---|---|
| **D-1** | `mode` 与 CX-O 既有 `enabled` / `auto_start` 的优先级 | **求交 + fail-closed**：`effective = enabled && auto_start && (mode != "off")`；`enabled=false` 压倒一切，`mode` 强制按 `off` 处理并记录 `cause`；`mode=enabled` 不得反推 `enabled=true` | §2.2（公式 + 6 条规则）、§3.1（gate 输入）、§3.3 P01、INV-T8-13 | T08-M07（`enabled=false`）、T08-M08（`auto_start=false`）、T08-A01 |
| **D-4** | `observe` 下开关是否生效 | **fail-closed 拒绝**：`observe` 是零影响模式；开关在非 `enabled` 下为 true 必须被拒并留证 `switch_requires_enabled`（`errors.md` 无此码 → policy 层内部词，**不新增码**）；不得据此升级模式 | §2.3（`influence_allowed` 只认 `effective_mode==enabled`）、§3.3.1、INV-T8-14 | T08-M09、T08-M04 |

### 8.2 剩余未决（3 项，均不阻塞 §2/§3 的实现骨架）

| # | 事项 | 现状 | 本草案的临时口径 | 影响 / 裁决点 |
|---|---|---|---|---|
| **D-2** | **TTS 订阅默认** | 契约 `tts_enabled` 默认 `false`；但 CX-O 既有 `services.tts` / `qwen3_tts` 可能默认开启并已在说话 | 既有 TTS 行为**整体作为基线**，affect 只能在其上"注入情绪参数"；`tts_enabled=false` 时 TTS 照常按老策略说话，但**不含任何情绪参数**；`shadow` 只算参数不写入 | 若把"既有 TTS 开启"算作 `tts_enabled=true`，`shadow` 的"TTS 指令一致"将无法断言（AC-6 失守）；若强制关闭既有 TTS 又改变 v1 行为（AC-2 风险）。裁决需明确"情绪订阅"与"是否发声"是否解耦 |
| **D-3** | **视觉校准门槛（引用型，已收口）** | 门槛本体由 t6 §8.1（「视觉先校准」单一门槛；原 L-A/L-B 两级**已作废**）与 t5 §6.1（七道闸）定义，t6 §12 D4 随作废闭合；本文件**不另立门槛**，只引用 | 仲裁侧取**校准合格**：`visual_applied` 需 `effective_mode=enabled` + `visual_influence_enabled` + 七道闸全过；未过闸只进报告，`visual_status` 保持 `missing/unknown`，`fusion_delta=0` | 尚无剩余裁决点；仅签名密钥托管仍在 t5 §12 待裁决 3。若将来人类显式放宽"未校准也允许作答"，属新价值判断，须同时回改 t6 §8.1 与本行，执行者不得自行恢复已作废的 L-A |
| **D-5** | **能力缓存 TTL 与熔断阈值无冻结配置键** | `motivation_v2_config.schema.json` 只有 `request_cache_ttl_s`（1..300），无 capability TTL、无 breaker 阈值/冷却键 | 临时复用 `request_cache_ttl_s`；熔断三值作为实现期常量（`3`/`30s`/`300s`），负缓存暂定 `5s` | 新增配置键属 s0601（MINOR，追加可选键）；不新增则阈值不可由用户调节，AC-16 无法覆盖"熔断参数可复现"。裁决点：复用 vs 新增键 |

---

## 9. 不变量

- **INV-T8-1**：`delivery != sent` ⇒ 出站 messages / TTS / steer 与基线逐字段一致（stub 与真实实现同断言）。
- **INV-T8-2**：`steer != null` ⟺ `decision ∈ {accept, downgrade}` 且 `delivery == sent`。
  - 说明：`downgrade` 有两种落点，必须分开判：**P11（证据不足）** 的降级是"转无 steer"——即使 `delivery == sent`（聊天照常投递），`steer` 也必须为 `null`；`delivery == withheld` 时更一律 `null`。**P12（超限裁切）** 的降级是"裁到界内的合法 spec"——`delivery == sent` 时 `steer` 允许非 `null`（即降级后的 spec），`delivery == withheld` 时仍为 `null`。两态都以本节"`⟺`"为准：非 `sent` 一律 `null`，`sent` 下 `accept` 必须非 `null`、`downgrade` 按 P11/P12 取 `null` 或非 `null`。
- **INV-T8-3**：所有模式对 CX-S provider 都显式发送 `steer` 键（`null` 或对象），不省略。
- **INV-T8-4**：`shadow` 不发起任何 CX-S 请求、不分配 `steer_request_id`、不产生 binding。
- **INV-T8-5**：`off` / `observe` 不产生候选；`shadow` 必须产生并记录候选（不得"既不发送也不记录"）。
- **INV-T8-6**：`arbitrate` 是纯函数：同 `(input, config)` 逐位相同，不 I/O、不网络、不读 wall clock、不改入参。
- **INV-T8-7**：决策优先序 P01→P13 固定；同一输入必然命中同一序号（`audit.decision_path` 可复现）。开关拒绝（§3.3.1）**不是** P 序号，不得插入该序列。
- **INV-T8-8**：`cx_s_unavailable` 只能由 affect/capability 调用点抛出；chat 端点故障不得被翻译成 `steer:null` 成功。
- **INV-T8-9**：`same_request_limited` 与 `safe_restart_once` 的计数各自独立且有上限（1 / 1）。
- **INV-T8-10**：归零以 `zero_epoch` + `state_version` 单调推进为唯一凭据，不新增错误码；归零不重置 `needs`/`focus`/`episode`。
- **INV-T8-11**：删除（T15）与归零互不替代；二者的审计字段不得互相顶替。
- **INV-T8-12**：`visual_applied == false` ⇒ `fusion_delta == 0` 且 `visual_status ∈ {missing, unknown, uncalibrated}` 不被写成"中性"。
- **INV-T8-13**：`effective_mode == "off"` ⟸ `autonomy.enabled == false` 或 `autonomy.auto_start == false`；强制关闭必须写 `audit.mode_forced_off{cause}` 且 `reason_code=policy_mode_off`；gate 只可能下压模式，**永不上抬**。
- **INV-T8-14**：四开关当且仅当 `effective_mode == "enabled"` 时生效；在 `off`/`observe`/`shadow` 下为 `true` 必须落 `audit.switch_refusals[*].reason == "switch_requires_enabled"`，不得静默忽略、不得据此升级模式、不得写回配置。
- **INV-T8-15**：§2.5 清单内的调用点永不携带动机段与 `steer`；清单外的调用点默认纳入（fail-closed），任何排除都必须显式登记并有负向用例。

> **2026-12-12 修订**：原表述与 P12 矛盾，按实现口径修正。原文写作"`steer != null` ⟺ `decision == accept` 且 `delivery == sent`"，但 §3.3 的 P12 明确 `decision=downgrade` 且出站为"降级后的合法 spec"（`delivery=sent` 时非 `null`），"⟺"左侧因此不可能只在 `accept` 成立。现按实现口径改为 `decision ∈ {accept, downgrade}`；P11 与 P12 的 `null`/非 `null` 分流见 INV-T8-2 的说明。

---

## 10. 三段交接

### (1) 工程过程

1. 读 `spec.md`：抽取「模式与出站行为矩阵（冻结）」四行、「冻结的故障语义矩阵」11 行、FR-8/9/10/11、AC-6/7/8/15/16、NFR-2，逐条映射到本文件 §2/§4/§6。
2. 读 `motivation_v2_config.schema.json`：确认 `mode` 四值枚举、四开关默认 `false`、`intent_ttl_s ≤30`、`request_cache_ttl_s ≤300`、`cx_agent_mapping` 空对象=禁止注入、`policy_benchmark` 九个 `const`。
3. 读 `motivation_v2_ext.schema.json`：`intent`（`intent_id`/`intent_version`/`status`/`ttl_s|expires_at` 的 `anyOf`）、`directionSelection`（`mode=none` ⇒ `directions` 空）、`visualEvidence`（权重阶梯 if-then、`calibration_passed` 不得自封）、`steerAck`（`units=0 ⇒ degraded`、`stream_started ⇒ t4/t5`）。
4. 读 `motivation_v2.schema.json`：`bindingCore` 九字段、`issuedBinding` 十四字段 + `ack`、`precheckResult`/`precheckResponse` 两层信封（禁止平铺 binding）。
5. 读 `motivation_v2.pyi::AffectPolicy.arbitrate`：确认形参已含 `agent_id/session_id/turn_id/generation_round/state_version/episode/mode/grants`；本设计仍不扩签名，gate 快照与开关拒绝结果以只读注入项承载（实现期细节）。
6. 读 `compatibility_matrix.md`：§1 信封、§2 binding 六态迁移（B01~B06 合法、B07~B14 非法）、§4-R1 旧 binding 不得唤醒。
7. 读 `errors.md`：38 码取值与六值 `retry`；确认**没有** gate 码、**没有** `switch_requires_enabled`，故二者分别落 `policy_mode_off` 与 policy 内部词，不新增码。
8. 读 `t5_reducer.md`：§6.1 视觉七道闸、§6.4 归零、§7 归零语义表、INV-7/INV-8。
9. 读 `t6_jev_questions.md`：§8.1 视觉先校准单一门槛（L-A/L-B 两级已作废）、§9.3 有损投影。
10. 读 `t9_bind_ack.md`：§3.2 `on_fail` 由引擎决定（超时=identity、拒绝=abort）、§4.2 b7 ack 映射、§5 红线。
11. 读 `t11_provider_entry.md`：§4 入口矩阵 E01–E35（23 纳入 + 1 条件性纳入 + 12 排除）、§5 G1/G2 与 `include_hidden_prompts=False` 先例——§2.5 排除清单沿用其 E 编号，不另立一套编号。
12. 读 `README_cx_o.md`：§2 键表（`mode` 与四开关默认值）、§3 A1–A3（`motivation_v2` 子节尚未落地）、§9 第 5 条（9 键零消费点）。
13. 只读核对 `c:\CX-O\CX-O-SERVER\server\autonomy\config.py`：`enabled: bool = False`(L111)、`auto_start: bool = False`(L112)、`extra="forbid"`、无 `mode` 顶层键 → 确认 §2.2 的字段名与"子节未落地"事实；核对 `autonomy/main.py:888`（`enabled=False` 跳过装配）与 `auto_start` 零消费点。
14. 只读核对 §2.5 的 11 条调用点（`chat.py:464/355`、`memory_chat.py:83` → `conversation.py:605`、`secondary_router.py:997`、`context.py:199`、`dream/{generator:112,summarizer:222,confirmation:157}`、`interrupt_llm.py:74/90`、`live_client.py:360` → `firewall.py:108`），逐条确认"是否发 provider 请求"与"排除机制类型"。
15. 应用 2026-12-12 人类裁决：D-1 落 §2.2 + §3.3 P01 + INV-T8-13；D-4 落 §2.3 + §3.3.1 + INV-T8-14；外围入口纳入/排除落 §2.5 + INV-T8-15；真值表重写为 28 例关键组合；测试计划 27 → 31。
16. 产出本文件（唯一改动文件）。

### (2) 交接状态

| 项 | 状态 | 说明 |
|---|---|---|
| **D-1 启停闸门（`enabled`/`auto_start`/`mode` 求交）** | `已闭合` | §2.2 公式 + 6 条规则 + §3.3 P01 + T08-M07/M08 |
| **D-4 `observe` 下开关 fail-closed** | `已闭合` | §2.3 / §3.3.1 / T08-M09；`switch_requires_enabled` 为 policy 内部词，未新增码 |
| **外围入口纳入 + 非角色排除清单** | `已闭合` | §2.5（11 条 N-1~N-11；四种机制 + 4 条红线）+ INV-T8-15 + T08-M10 |
| 模式×开关真值表（28 例关键组合 + 64 组合参数化） | `已闭合` | §2.4 + T08-M01/M06 |
| shadow 零出站改变的实现方式 | `已闭合` | §2.6 单一构造点 + 对象身份断言 + 禁发 precheck |
| 仲裁输入/输出与 13 条优先序 | `已闭合` | §3.1~§3.3（含 `audit.effective_mode` / `mode_forced_off` / `switch_refusals` 三个新字段） |
| 四态语义（accept/downgrade/reject/expire） | `已闭合` | §3.4 |
| 熔断、有限重试、能力缓存 | `已闭合` | §4（阈值常量为草案值，见 D-5） |
| 两种 CX-S 故障的区分口径 | `已闭合` | §4.4，按调用点归因 |
| 生成前 vs 流开始后的处理 | `已闭合` | §4.5，t6 为唯一分界 |
| 归零/撤回/过期失效链与 T15 边界 | `已闭合` | §5（新增 §5.1 第 7 条区分"关 enabled"与"归零"） |
| NFR-2 基准接入与"不得计入"清单 | `已闭合` | §6 |
| 测试计划（31 项） | `已闭合`（用例层） | 未执行，无实现 |
| **剩余未决 D-2 / D-3 / D-5** | `未闭合（不阻塞骨架）` | D-2 口径确认、D-3 引用型、D-5 复用 vs 新增键 |
| T8 实现 | `未开始` | 依赖 T5/T6/T7 落地；D-1/D-4 已不再阻塞 |
| AC-6/AC-7/AC-8/AC-15/AC-16 的最终验收 | `当前不可判定` | 需实现 + mock 出站抓包 + bench 实测；真机归 T11/T16 |
| 本文件冻结 | `未闭合` | `draft-preview`，不具契约效力 |
| GN-004 | `未发起` | 当前为 subagent 上下文，**无法拉起 GN-004**；请主线程在本产出上执行 GN-004 独立审查或人工替代审查，并落盘降级记录 |

### (3) 最终结果

- **产出物**：`c:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\design\t8_arbitration.md`（本文件，唯一改动文件）。
- **未改动**：`contracts/core/**`、`contracts/mock/**`、`contracts/runtime/**`、`contracts/bench/**`、`contracts/fixtures/**`、`public/**`、`cx_steer/**`、`cx_serve/**`、`cx_calib/**`、`c:\CX-O` 全仓（`server/autonomy/config.py` 仅只读核对）。
- **核心结论**：
  1. **闸门先于模式**：`effective = autonomy.enabled && autonomy.auto_start && (mode != "off")`，`enabled=false` 压倒一切并按 `off` 处理，`cause` 必须留证（`policy_mode_off`，不新增码）；`mode=enabled` 不得反推启停位。
  2. **出站影响的唯一闸门是 `effective_mode == enabled`**，四开关各自再与之求交；非 `enabled` 模式下的 `true` 开关是被**拒绝**的请求，落 `audit.switch_refusals`（`switch_requires_enabled`，policy 内部词），既不静默忽略也不升级模式。
  3. **外围入口全部纳入，排除是白名单**：§2.5 逐条列出 11 条非角色 LLM 请求（含 summary-agent / memory-agent / memory-chat / Dream 后台 / 打断分类 / 弹幕审核），四种排除机制（独立入口 > 不走 G1 > 显式 `affect=false` > 非 LLM），`affect` 默认值必须为 `true`。
  4. `decision`（仲裁结论）与 `delivery`（是否投递）必须分离，否则"shadow 接受但不发送"不可表达，AC-6 断言必然退化为只查 `units=0`。
  5. `shadow` 的正确实现是"单一出站构造点返回基线同一对象 + 候选写入独立容器 + 禁发 precheck"，而非"构造后剥离"。
  6. 有限重试必须按 `same_request_limited`（同 request 一次）与 `safe_restart_once`（null 整轮一次）分列，二者不可互换。
  7. `affect 503` 与 `chat 端点整体不可用` 必须按**调用点归因**区分；后者不得被写成"已以 null 继续"。
  8. NFR-2 只测纯内存仲裁（`ArbitrationInput` 构造 + 闸门求交 + 13 条优先序 + 开关拒绝 + 决策组装）；`--impl` 接入，stub 数值不得作证据。
- **未闭合**：D-2 / D-3 / D-5；31 项测试仅定义未执行；无实现代码、无 mock 抓包与 bench 实测。
- **阻断提示**：本文件为 subagent 产出，GN-004 未执行；交付人类前须由主线程补 GN-004 独立审查或人工替代审查并留痕。
