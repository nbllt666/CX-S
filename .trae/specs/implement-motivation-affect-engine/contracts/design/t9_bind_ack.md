# T9 请求级 bind ack 设计草案（预研 · 未冻结）

> **状态**：`draft-preview`（T9 依赖 T1/T2a/T2b/T6/HUMAN-HEAD-FREEZE，本文件是设计预研，不是可执行契约，不得作为 T9 验收依据）
> **归属**：`.trae/specs/implement-motivation-affect-engine/contracts/design/`（非 `public/`、非三件套、不具契约效力）
> **上游输入**：`spec.md` FR-10 + AC-14；`contracts/runtime/engine_timing.schema.json`（`t4`/`t5`/`bind_status`）；`contracts/core/motivation_v2.schema.json#/definitions/issuedBinding` + `bindingCore`；`contracts/core/motivation_v2_ext.schema.json#/definitions/steerAck`；`contracts/core/motivation_v2.pyi::DecisionRuntime`；`contracts/core/errors.md` 的 `decision_deadline_exceeded` / `decision_binding_rejected` / `decision_stream_started`
> **事实输入**：`.trae/documents/20261212_模块0_动机v2_T1缺口分析.md`（G1–G7）、`.trae/documents/20261212_模块0_动机v2_T2b真机事实.md`（事实 2：GENI+STEER 可行，但补发 STEER 仍晚于 `DONE`）
> **写前闸门**：s0401 判定 = `ALLOWED`（工程交接锚点 · 仅新建 1 个 md · 不改 schema / vendor / 源码 / `public/`）
> **未做的事**：不含实现代码、不改 `vendor/strata/**`、不改任何 `.schema.json`、不提交 `public/`。文中所有行号取自本次只读阅读，T9a 落地后需重新核对。

---

## 1. 现状差距（逐条复述，带可验证依据）

### 1.1 T1 已登记的 7 项差距（G1–G7）

| # | 差距 | 依据 | 对 bind ack 的直接后果 |
|---|---|---|---|
| **G1** | `GEN` 行不携带 `request_id`，`STEER` 与 `GEN` 无法配对 | `q36_engine.cu` L5431-5461 的 `key=value` 白名单只有采样参数；`request_id` 不在其中 | 引擎无法回答"这个 ack 属于哪一轮请求"，任何 ack 都只能是全局态自述 |
| **G2** | `steer.request_id` 只写进审计行，不参与请求匹配 | L1860 写入 `s.request_id`；L2022-2027 只用于 `INFO steer_audit` 输出 | `request_id` 是**标签**不是**主键**，鉴权/配对全靠调用方自觉 |
| **G3** | 单一全局 `SteerRun`，无 per-request 副本 | L1691-1713（`SteerRun steer` 为 `Engine` 单一成员）；L1854-1858 `n_streams` 恒 1 | 绑定态跨请求存活（sticky），A/B 交错会互相覆盖（TR-9.5 直接失守） |
| **G4** | 无"首 decode kernel 前生效"的 ack 契约；`STEER_OK` 只是 `steer_bind()` 返回后的同步打印，不含时间戳/序位 | L5136-5143：`steer_bind()` 成功即 `printf("STEER_OK …")`，无 `Clock` 读取 | **AC-14 要的 `t4<t5` 无法被引擎自身证明**，只能靠 CX-S 自述时间戳 → 属于禁止做法 |
| **G5** | 不可中途撤销/切换：请求进行中的 `STEER` 一律延后，且 sticky 语义影响之后所有请求 | L5708-5739 主循环被 `request()` 独占；L1871 `s.enabled` sticky | "生成中补发"永远拿不到有效 ack（T2b 事实 2 已实测复现） |
| **G6** | 部分路径恒定不注入：批量多槽窗口（`G>1`）、MTP verify 窗口 | L4181-4183；L3382-3386 | per-request 绑定在批量路径上语义未定义，v1 必须显式排除 |
| **G7** | `poll_control()` 只消费 `BSTOP`/`BYIELD`，不消费 `STEER`；批量模式下可能被主循环空档取走，改变其他在飞槽位 | L5147-5160、L5708-5739（T1 标为代码推断，未实测） | 若把新原语也塞进 `poll_control()`，会继承这条串扰风险 |

### 1.2 本次补充的 5 项结构性事实（S1–S5，直接影响方案取舍）

| # | 事实 | 依据 |
|---|---|---|
| **S1** | **`PREFILL` 相位本就不注入**：`forward(...)` 的 `steer_phase=true` 只在 decode 侧两个调用点传入 | L3377-3379（prefill 调用点不传）、L4086、L4182（decode 传 true）、L4105 |
| **S2** | 单流路径的 prefill 在 `E.process(...)` 内同步完成，回调按 chunk 打 `PP`；返回点即 t2，且 `prompt_ms` 已现成 | L5541-5554（`E.process` + 回调）、L5542（`PP`）、L5567（`prompt_ms = ms_since(t0)`） |
| **S3** | **首 token 由 prefill 的 logits 直接采样，此时还没有任何 decode kernel**；首个 decode kernel 是 `E.spec_step`（L5646）或 `E.process(&one,1,…)`（L5666） | L5590 `nx = E.greedy()`、L5629 `E.host_logits`、L5634 `T`、L5646、L5666 |
| **S4** | 引擎已有可靠的单调时钟基元（`steady_clock` + `ms_since`），且 stdout 全部 `printf + fflush` 单线程写出，**同流顺序可信** | L94-95；L5141-5143、L5542-5544、L5634-5635、L5674-5676 |
| **S5** | `parse_steer_line()` 的 keyword 检查锁死在 `"STEER"`；新增行若想复用 JSON/数值校验，必须自己剥前缀后转交 | `steer_protocol.cpp` L728-746 |
| **S6** | CX-S 侧当前是"**先 bind 再 GEN**"，且 `request()` 持有 `_io_lock` 直到 `DONE`——所以 Python 侧也存在同样的"生成中不可下发" | `backends/strata.py` L328-336；`line_protocol.py` L630（`async with self._io_lock` 包住整个等待）、L662（`steer()` 同样持锁） |

### 1.3 结论：现有代码无法产出"真实存在"的请求级 ack

三条硬理由，缺一不可：

1. **没有主键**（G1）：引擎不知道 ack 属于哪一轮，ack 天生无法被证伪；
2. **没有时刻**（G4）：`STEER_OK` 不带引擎时间戳，`t4<t5` 只能由 CX-S 自述 → 违反 AC-14 "引擎时间戳"；
3. **没有检查点**（G5/S2）：`STEER` 只在主循环消费，而主循环被 `request()` 独占，物理上不存在 `t2~t5` 之间的可消费窗口。

因此 **T9 必须先给引擎加一个原语**，这不是"为了解禁 GENI×STEER"（T1 §3.3 已证不互斥），而是为了 `t4<t5` 的时间契约。

---

## 2. 候选方案

### 2.0 三方案共用的前置改动 P0：`GEN` 行增补 `request_id=`

| 项 | 内容 |
|---|---|
| 改动文件/函数 | `vendor/strata/engine/src/qwen35/q36_engine.cu` · `Serve::request()` 的 key 循环（L5431-5461）；`cx_serve/engine/line_protocol.py` · `encode_gen()`（L354 起） |
| 协议 | `GEN <max_new> request_id=<R> [其余 key] <id,id,...>` |
| 兼容性 | 旧引擎对该 key **静默忽略**（L5437-5460 的 `if/else if` 无 `else` 分支，未知 key 既不报错也不影响后续 `parse_ids`）→ 可先灰度下发，不构成协议破坏 |
| 注意 | `request_id` **只做配对**，不改变 bind 时机；把"绑定决策"放上 GEN 行才是方案 B，二者必须区分（见 §2.2） |

P0 本身不产生 ack，因此**不构成**"用 GEN 前绑定冒充 AC-14"。

---

### 2.1 方案 A：新增 `GBIND` 控制行 + 引擎在 prefill 完成点消费并回 `BIND_OK`/`BIND_ERR`

**一句话**：把 `STEER` 拆成"粘性遗留路径"与"请求级提交路径"；新增 `GBIND` 只表达"为 request R 提交这份 binding，最多等到 deadline"，引擎在 `t2` 与 `t5` 之间的唯一安全点消费并回带时间戳的 ack。

| 维度 | 内容 |
|---|---|
| **改动文件/函数** | **引擎**：`q36_engine.cu` · ①`SteerRun` 增 `provenance ∈ {none,sticky,request}`（L1691-1713）；②`Serve::steer_command()` 保持不变（遗留 sticky）；③新增 `Serve::bind_command()`；④新增 `Serve::bind_checkpoint()`；⑤`Serve::request()` 在 L5574 之后、L5590 之前调用 `bind_checkpoint()`；⑥主循环 L5708-5739 增 `GBIND` 分支（只用于拒绝迟到行）；⑦`steer_protocol.{h,cpp}` 增 `parse_bind_line()`（剥 3 个字段后转交 `parse_steer_line("STEER "+json)`，复用 S5 的同一份数值校验）+ `serialize_bind_ok/err()`。**CX-S**：见 T9b。 |
| **协议格式** | 下行：`GBIND <request_id> <hash\|-> <deadline_ms> <json>`<br>· `hash` = `candidate_execution_hash`（64 hex），`-` 表示显式恒等释放<br>· `deadline_ms` = **相对 t2 的等待预算**（`join_deadline=t2+100ms` → `100`）<br>· `json` = 与 `STEER` **逐字段相同**的 body（复用同一 parser，不新增第二套数值契约）<br>上行：`BIND_OK {"request_id":R,"hash":"…","applied":true,"units":N,"loaded_dirs":M,"t2_ms":a,"t4_ms":b,"wait_ms":c,"deadline_ms":D,"state":"applied"}`<br>`BIND_ERR {"request_id":R,"code":C,"message":"…","phase":"prefill_done\|decode\|idle","t2_ms":a\|null,"t4_ms":null}`<br>新增 t2 触发行：`INFO prefill_done request_id=R t2_ms=a`（在 checkpoint 入口立即写，**早于**等待 GBIND）<br>新增 t5 行：`INFO decode_start request_id=R t5_ms=e`（首个 decode kernel 之前写） |
| **t2 埋点** | `E.process(...)` 返回后、`prompt_ms` 已算出处（L5554→L5567）：先写 `INFO prefill_done … t2_ms=prompt_ms`，再进 checkpoint 等待 |
| **t4 埋点** | checkpoint 内 `steer_bind()` 成功返回后立刻取 `ms_since(t0)`，写 `BIND_OK{…t4_ms}`。**因为此时 decode 循环尚未进入**，`t4<t5` 由构造保证，而不是事后声称 |
| **t5 埋点** | 一次性标志：首个 `E.spec_step`（L5646）或 `E.process(&one,1,…)`（L5666）之前写 `INFO decode_start … t5_ms`。S3 保证 t5 不会误取"prefill logits 采样"（那个点早于 t5 且不产生 decode kernel） |
| **并发与单活动锁语义** | ①沿用 `Serve::mu` + `cv`：checkpoint 在 `mu` 下扫描 `lines`（与 `poll_control()` 同一把锁、同一扫描习惯）；reader 线程（L5694-5707）继续把行压队列，等待期不死锁。②`Serve` 增 `BindSlot {rid, state∈{idle,waiting,applied,rejected}, deadline_tp}`，容量 1。③checkpoint 只接受 `rid == 当前在飞 rid` 的 `GBIND`；**rid 不符 → `BIND_ERR{code:"bind_busy"}`，不应用**；重复同 rid → `bind_duplicate`。④checkpoint 之后到达的 `GBIND` 由主循环回 `BIND_ERR{code:"late",phase:"decode"}`，**永不应用**。⑤单流下主循环本就被 `request()` 独占，所以"单活动"是既有事实，`BindSlot` 只把它显式化并可观测 |
| **失败/超时/部分提交** | ·**超时（deadline 内无 GBIND）**：该候选**从未提交** → 写 `INFO bind_window state=timeout`，恒等继续 t5（identity release，符合 FR-10"只有确认从未提交才允许 identity release"）。<br>·**`steer_bind()` 返回 false**（含 `kSteerErrUnits=7` 缺方向表）：引擎当场已回恒等（L1841），但按 FR-10"bind 被拒绝不得假定恒等" → **立即 abort**：写 `BIND_ERR` 后不采样、不产 `T`，直接 `DONE 0 <ids> … aborted` 并返回；主会话停在"prefill 完成"状态。（CX-S 侧只能选择 null 整轮重试一次或流错误）<br>·**部分提交**：单流 `steer_bind()` 是"先写单元数组、末尾才 `enabled=true`"的全或无（L1863-1930），审计缓冲 memset 后 `cudaStreamSynchronize`（L1928）→ v1 单流不可表达部分提交。仍加一条不变量：`steer.n_units != req.units.size()` → 判为 `bind_partial` 并 abort（防未来改动破坏全或无）。<br>·**`on_fail` 由引擎决定，不由客户端选**：超时=identity、拒绝=abort。理由见 §3.2 |
| **编译开关** | CMake 选项 `STRATA_Q36_BIND_ACK`（默认 **OFF**）；运行时再要求 `STRATA_Q36_BIND_ACK=1`（沿用本仓 `STRATA_Q36_*` env 惯例，如 L5117 `STRATA_Q36_READ_WINDOWS`）。双闸门：未编译时 `GBIND` 落到主循环 `ERR`，与今天逐字节一致；编译但未开 env 时同样走旧路径。启动期打 `INFO bind_ack=1` 供 CX-S 探测能力 |
| **回归风险** | 低-中。**加法式**改动：`DONE` 字段次序不变（L5674 注释已明令）、`T` 不变、`STEER` 路径不动、`PP` 不变。新增行是 `BIND_OK`/`BIND_ERR`/`INFO prefill_done`/`INFO decode_start`，旧解析器会把它们降级为 `unknown`/`info`（`line_protocol.py` L236、L279）不会崩溃。<br>风险点：①checkpoint 等待会**拉长 TTFT**（最多 `deadline_ms`），必须默认 100ms 且可配；②若 `fresh==0`（完全前缀复用），`PP` 可能不出现 → 故 t2 触发用新增 `INFO prefill_done` 而不是 `PP`；③`provenance=request` 的自动清账若漏做，会退化成 sticky（见 §3.3 的不变式） |

---

### 2.2 方案 B：扩展 `GEN` 行携带 `request_id` 与**候选 hash**，引擎在首 decode 前写 ack

| 维度 | 内容 |
|---|---|
| **改动文件/函数** | `q36_engine.cu` · `Serve::request()` 解析 `request_id`/`bind_hash`；在 decode 循环前 `printf("BIND_OK…")`；`steer_bind()` 需在 `request()` 内被调用（或校验"已绑 hash 与 GEN 声明一致"）。CX-S：`encode_gen()` 增两键；`backends/strata.py` 维持"GEN 前组装"。 |
| **协议格式** | `GEN <max_new> request_id=<R> bind_hash=<H> [keys] ids…`；ack 复用 `BIND_OK` 行 |
| **t2/t4/t5 埋点** | t2 同 A；**t4 = GEN 解析处（远早于 t2，实际是 t0 之前/同时）**；t5 同 A |
| **并发与单活动锁** | 无需新锁（沿用现有同步顺序），但也没有解决 G3：仍是全局 sticky |
| **失败/超时/部分提交** | 没有"等待窗口"，因此没有超时语义；拒绝只能在 GEN 阶段报 `ERR`，与现有 `ERR` 混用；部分提交不可观测 |
| **编译开关** | `STRATA_Q36_BIND_INLINE` |
| **回归风险** | 协议破坏面大：`GEN` 是本仓 `ids in / ids out` 的核心行，`parse_ids()` 依赖 key 循环与 ids 的分界（L5431-5470），多两个 key 会牵动 `vendor/strata/terminal/serve/server.py` 与 `line_protocol.parse_gen_payload()` 两条解析路径 |
| **判定** | **否决**，理由见 §2.4 |

---

### 2.3 方案 C：独立控制线程 + 条件变量，在 `t2~t5` 之间插入检查点

| 维度 | 内容 |
|---|---|
| **改动文件/函数** | `q36_engine.cu` · 新增 `std::thread bind_worker`（与 L5694 的 `reader` 并列）；`Serve` 增 `bind_mu/bind_cv/pending_bind`；`SteerRun` 需**双缓冲**（`units[2]`/`omega[2]`/`tau[2]` + 活跃索引）或一把覆盖 `steer_inject()` 的互斥锁；decode 前 `cv.wait_for(deadline)` |
| **协议格式** | 与 A 完全相同（`GBIND` / `BIND_OK` / `BIND_ERR`） |
| **t2/t4/t5 埋点** | 与 A 相同；差别只在"解析+校验+绑定"发生在 worker 线程，checkpoint 只等一个标志 |
| **并发与单活动锁** | 最复杂：worker 会与 decode 线程并发读写 `steer.units/omega/tau`，而 `steer_inject()`（L1952-1983）在每层每 token 都被读 → **必须**双缓冲+在 checkpoint 原子换指针，否则是数据竞争（`SteerRun` 含 64×64B units、`kAuditRows×kMaxUnits×8B`≈512 KiB 审计区，双份成本明确）。关闭顺序还要与 `reader` 线程、`Serve::mu` 三方协调 |
| **失败/超时/部分提交** | 同 A（但"部分提交"在多线程下才真正可能出现，需要更严的换指针协议） |
| **编译开关** | `STRATA_Q36_BIND_THREAD` |
| **回归风险** | 高。收益仅是省掉一次 pipe 往返级别的解析延迟（T1 实测主循环一圈 0.425ms 量级），而代价是并发面翻倍 |

---

### 2.4 三方案对比

| 判据 | A（GBIND + 检查点） | B（GEN 内联） | C（独立线程） |
|---|---|---|---|
| `t4` 是否在 `t2` 之后 | ✅ 构造即成立 | ❌ 恒早于 `t2`（违反 FR-10） | ✅ |
| `t4<t5` 是否由引擎时间戳证明 | ✅ `BIND_OK.t4_ms` < `INFO decode_start.t5_ms`，同一 `steady_clock` | ⚠️ 数字上成立但**不可证伪**：无法区分"真判定"与"预置绑定" | ✅ |
| 是否解决 G1 配对 | ✅（P0 + rid 匹配） | 部分（rid 有，但 bind 已发生在 prefill 前） | ✅ |
| 是否解决 G5（生成中不可绑） | ✅ 检查点就在请求内 | ❌ 反而把绑定时点推得更早 | ✅ |
| 并发改动量 | 小（复用 `mu`/`cv`） | 最小 | 大（新线程+双缓冲） |
| 协议破坏面 | 小（纯新增行） | 大（改 `GEN` 语义） | 小 |
| 失败/超时语义可表达 | ✅ 超时=identity、拒绝=abort | ❌ 无窗口 | ✅ |
| 回归风险 | 低-中 | 高 | 高 |

**B 否决的正式理由**（写进契约审查口径）：

1. FR-10 明定 `t4=请求级 STEER bind 提交` 且时序为 `t2 → t3 → t4 → t5`；B 的 t4 落在 `t0` 之前，**结构上无法承载 t3 的判定结论**（t3 需要 prefill 后的证据）。
2. B 的 ack 是"自证式"：引擎只能证明"我按你 GEN 时给的 hash 绑了"，不能证明"这份 binding 来自本轮 t3"。AC-14 的 `Evidence` 要"每轮 ack"，B 的 ack 无法区分"真判定"和"GEN 前就写死的绑定"。
3. 因此 B 恰好等同于任务明令禁止的"**静默改成 GEN 前绑定冒充 AC-14**"。

**C 不选的理由**：与 A 对外协议完全相同，却把并发面从"1 线程 + 1 把锁"扩到"2 线程 + 双缓冲 + 换指针协议"；而 T1 实测主循环一圈仅 0.425 ms，A 的等待代价（一次 pipe 往返）同量级。**保留 C 作为后备**：若 T9c 实测 A 的 checkpoint 等待拖累 TTFT 或与 reader 线程争锁，再升级到 C——因为 A 与 C 的上行协议一致，切换不破坏契约。

---

## 3. 推荐方案

**推荐 A**（含前置 P0），并把 C 的"等不到就按 deadline 释放"语义折叠进 A 的 checkpoint（用现有 `mu`+`cv`，不新增线程）。

### 3.1 为什么 A 符合现有代码结构

1. **数值等价性可证**：S1 证明 prefill 相位不注入，所以"t0 前绑"与"t2 后绑"在首个 decode step 上看到的 unit 集合**完全相同**——A 不改变推理数值，只改变**证据的可验证性**。这让 A 的回归风险从"可能改坏模型输出"降为"可能改坏协议解析"。
2. **检查点位置是天然的**：`E.process()` 的返回点（S2）本来就把"prefill 完成"这个事实暴露给调用方（`PP` 行、`prompt_ms`），不需要新埋一个"半截 prefill"钩子。
3. **时钟现成**：`Clock`/`ms_since`（S4）已是引擎内统一时间基元，`PP`/`DONE` 都用它；`t2/t4/t5` 全部从同一个 `t0`（L5537）起算，跨进程比较时还额外给 `INFO` 行的绝对值。
4. **协议是加法**：`DONE`/`T`/`PP`/`STEER`/`READY` 一律不改，只增 4 种行，符合 `line_protocol.py` "未知行不拖垮服务"的既有设计（L728-740）。
5. **CX-S 侧有明确落点**：`steerAck`（`motivation_v2_ext.schema.json` L210-240）**已经**预留 `t4_ms`/`t5_ms`/`engine_request_id`/`binding_id`/`stream_started`，并在 `stream_started=true` 时强制要求 `t4_ms`+`t5_ms`（L236-238）——该契约就是为 A 这种 ack 写的；T9b 只需**从引擎行填值**，而不是新造字段。

### 3.2 一个必须写进契约的裁决：`on_fail` 由引擎决定

| 情形 | 引擎行为 | 依据 |
|---|---|---|
| deadline 内无 `GBIND` | **identity release，继续 t5**，`bind_status=not_attempted` | FR-10："只有引擎确认该候选从未提交…才允许 identity release 并继续 t5" |
| `GBIND` 到达但 `steer_bind()` 失败 | **abort**（不产 `T`，`DONE … aborted`），`bind_status=rejected_before_first_token` | FR-10："若 t4 bind 被拒绝…则不得假定恒等：取消本轮且确保尚未产生 token" |

若把 `on_fail` 做成客户端可选，客户端就能对"被拒绝"也选 `identity`，从而**假定恒等**——这正是 FR-10 禁止的。故 `on_fail` 不给客户端选择权。

### 3.3 三条不变式（T9a 必须自测）

- **INV-B1（无泄漏）**：`provenance=request` 的绑定在 `DONE` 之后必须回到恒等；下一次请求的 `INFO steer_audit.request_id` 不得等于上一轮 rid。违反即为 G3 复发。
- **INV-B2（无迟到生效）**：checkpoint 之后到达的 `GBIND` 只能得到 `BIND_ERR{code:"late"}`，`steer.n_units` 与 `steer.request_id` 均不得改变。
- **INV-B3（ack 不可伪造）**：`BIND_OK` 只在 checkpoint 内由 `steer_bind()` 成功分支写出；不存在"补写/回填 ack"的代码路径（审查时以 grep `BIND_OK` 的写入点数量 = 1 作为机器可查判据）。

---

## 4. T9 任务拆分与验收判据

### 4.1 T9a：引擎原语（`vendor/strata/engine/src/qwen35/q36_engine.cu` + `src/steer/steer_protocol.{h,cpp}`）

| 步骤 | 内容 | 闭合判据 |
|---|---|---|
| a1 | `parse_bind_line()` + `serialize_bind_ok/err()`；剥前缀后转交 `parse_steer_line`，**不复制**数值校验 | 单测：`GBIND` 的 json body 与等价 `STEER` 得到逐字段相同 `SteerRequest`；坏 body 返回与 `STEER` 相同 code |
| a2 | `GEN` 增 `request_id=` 解析（P0） | 旧二进制忽略该键仍正确解析 ids；新二进制把值存入 `BindSlot.rid` |
| a3 | `Serve::bind_checkpoint()`：写 `INFO prefill_done` → `cv.wait_until(deadline)` → 消费匹配 `GBIND` → `steer_bind()` → `BIND_OK/ERR` | `BIND_OK` 写入点在源码中唯一（INV-B3）；`BIND_OK` 的 stdout 序号 < 第一条 `T` |
| a4 | `INFO decode_start` 一次性埋点 | 与 `PP`/`T` 的相对顺序在 3 次重复运行中恒定 |
| a5 | `provenance` + 请求结束自动清账（INV-B1） | 连续两轮：第二轮 `INFO steer_audit.request_id` ≠ 第一轮 |
| a6 | 主循环 `GBIND` 分支（只回 `late`/`no_active_request`，不应用） | 迟到用例：`BIND_ERR{code:"late"}`，且后续 `steer_audit` 不变 |
| a7 | 双闸门（CMake `STRATA_Q36_BIND_ACK` OFF 默认 + env `STRATA_Q36_BIND_ACK=1`）；启动期 `INFO bind_ack=1` | 关闭时同一探针 stdout 与基线逐字节一致（A4 判据） |
| a8 | 可复现构建（engine_patch 化） | `build/engine/strata-q36` 重建成功，构建命令与 SHA256 入账 |

### 4.2 T9b：`cx_serve` DecisionRuntime

| 步骤 | 内容 | 闭合判据 |
|---|---|---|
| b1 | `line_protocol.py` 锁拆分：`_io_lock` 只管单行原子写；新增 `_active_req` 保护单活动；`request()` 不再跨整个生成持写锁 | 并发用例：生成中调用 `bind()` 不阻塞、不死锁、不产生半行 |
| b2 | 新事件类型 `bind_ok` / `bind_err` / `prefill_done` / `decode_start`；`BIND_ERR` 不得被 `startswith("ERR")` 误吃 | 单测逐行解析 |
| b3 | `encode_gen()` 增 `request_id=`；`bind(request_id, hash, deadline_ms, payload)` → 写 `GBIND` 并等 ack（超时 = `deadline_ms + margin`） | 单测：超时抛 `decision_deadline_exceeded`、`BIND_ERR` 抛 `decision_binding_rejected`（对齐 `core/errors.md` L28-29） |
| b4 | `cx_serve/runtime/decision.py::DecisionRuntime` 实现 `prepare/join/bind/cancel/capabilities`（对齐 `motivation_v2.pyi` L153-194） | 签名与 pyi 一致；`capabilities()` 在 `bind_ack=0` 时返回 `bind_ack:false` |
| b5 | `backends/strata.py` 顺序改为：派发 `GEN(request_id=R)` → 收 `INFO prefill_done` → `join` → `bind` → 放行首 token；无 `bind_ack` 能力时回退旧 `STEER` 路径 | `chat`/`chat_stream` 两条路径都覆盖；回退路径显式标 `bind_status=not_attempted` 且**不得**声称 AC-14 通过 |
| b6 | 首 token 受控缓冲（t6 闸）：bind 未决前不向客户端放行 | 取消轮客户端可见字节为 0；审计与错误一致 |
| b7 | ack 映射到 `steerAck`：`engine_request_id=str(rid)`、`t4_ms`/`t5_ms` **取引擎值**、`binding_id`、`stream_started` | 统一契约校验通过；`t4_ms` 不等于本地计时 |

### 4.3 T9c：测试与证据

| 步骤 | 内容 |
|---|---|
| c1 | 单元：parser / 锁拆分 / deadline 数学 / 状态机四态（applied / rejected_before_first_token / not_attempted / late） |
| c2 | 契约：新增 `engine_timing` fixtures（`not_attempted`+`deadline_exceeded`+`stream_started=false`+`t6=null`；`rejected_before_first_token`+`binding_rejected`+`stream_started=false`），并入 `validate_runtime_fixtures.py` 的负向对照 |
| c3 | 真机 E2E：20 正常轮 + 4 强制判定超时 + 5 取消后迟到 + 2 A/B 交错 + 同 turn 连续 2 个 `generation_round`；原始 stdout 全量留盘 |
| c4 | 兼容回归：`bind_ack` 关闭时与基线逐字节对比；`--mtp 0` 固定（MTP verify 窗口不注入，L3382-3386） |

### 4.4 验收判据（AC-14 的可执行切片）

- **AC14-a `t4<t5`**：每个 `applied` 轮满足 `BIND_OK.t4_ms < INFO decode_start.t5_ms`，两者同源自 `t0`（L5537）的 `steady_clock`；且 stdout 中 `BIND_OK` 出现在第一条 `T` 之前。**不接受**任何 CX-S 侧时间戳作为该判据的证据。
- **AC14-b 迟到不绑定**：checkpoint 后到达的 `GBIND` 必得 `BIND_ERR{code:"late"}`；该轮 `INFO steer_audit.request_id` 与 `steer.n_units` 不变（INV-B2）。
- **AC14-c 主状态不污染**：判定分支执行前后 `ss.live` 长度与 `DONE.reused/fresh` 一致；applied 轮与 identity 轮在**相同 prompt**上的 `reuse` 相同。（注：引擎当前无 state 摘要导出，`state_hash` 需 T9a 新增或以上述代理量替代——见 §6）
- **AC14-d 无半生效**：`rejected_before_first_token` 轮客户端可见 token 数为 0，且 `DONE` 的 `made=0`。
- **AC14-e 向后兼容**：开关关闭时 stdout 与基线逐字节一致。

---

## 5. 明确不可做（红线）

1. **不得用 CX-O/CX-S 自述时间戳冒充引擎 ack**。`t4_ms`/`t5_ms` 只能来自引擎 `BIND_OK` 与 `INFO decode_start`；本地 `time.perf_counter()` 只能用于诊断，不得写入 `steerAck`/`EngineTiming` 的 t4/t5。
2. **不得在 decode 之后补绑**。任何"先跑完/先出 token，再补一条 STEER，然后把 ack 时间回填成 t4"的做法，等同于 G4 复发；INV-B3 以"`BIND_OK` 写入点唯一"作为机器可查红线。
3. **不得静默改成 GEN 前绑定冒充 AC-14**（方案 B）。若某轮实际是 GEN 前绑定，必须写 `bind_status` 为"t4 早于 t2"的显式状态（或直接登记该轮不支持 AC-14），**不得**把它记成 `applied` 且带 `t4<t5` 证据。
4. **不得把 `STEER_OK` 改名/加时间戳后就当作 `BIND_OK`**。`STEER_OK` 的语义是"控制行被接受"，不含请求归属与生效时刻；二者必须在协议层共存且可区分。
5. **不得在 `bind_ack` 能力缺失时把 AC-14 标为通过**（回退旧 `STEER` 路径时只能 `bind_status=not_attempted`）。
6. 附带约束：本设计**不改** `public/`、不改任何 `.schema.json`、不改 `vendor/`（T9a 实施时才动，且须按 `s0401` 写前登记 + 可复现构建）。

---

## 6. 未验证项与需要 T1 再测的点

| # | 未验证项 | 为什么现在不能定 | 建议测法 |
|---|---|---|---|
| U-A | **长生成下 bind 窗口**是否仍稳定。窗口 = `t2 → t5`（一次采样+kernel 启动），理论上与 `max_new` 无关；但 `--mtp 0` 固定后仍有 `spec` 分支（L5587）与 `adm` 分支差异 | 现有实测只有 8 token；长生成（如 512 token）下首 decode 前的采样/图捕获开销未测 | 同一探针跑 `max_new=8/128/512`，记录 `t2_ms/t4_ms/t5_ms` 三档分布 |
| U-B | **多 slot 语义**：`BGEN/BGENI` + `slot` 路径（L5408-5427、L5591-5624）下 `bind` 是按 slot 还是按 rid；其他 slot 的 window 是否会被 checkpoint 阻塞（G7 同族风险） | `n_active>0` 时 prefill 回调里会跑 `window()`（L5545-5548），checkpoint 落在其后的语义未验证 | 起 `--batch 2`，一个 slot 长生成、另一个 slot 走 checkpoint，观察 `BDONE` 与 `BIND_OK` 交错 |
| U-C | **完全前缀复用（`fresh==0`）**：`E.process(...)` 不产生 `PP` 时的 t2 触发路径 | T2b 只测到 `reuse∈{0,289}`，`reuse==len(ids)` 未出现 | 构造 `reuse==len(ids)` 的会话续接，验证 `INFO prefill_done` 仍出现 |
| U-D | **`BIND_OK` 与 `T` 的 stdout 顺序稳定性**（同线程 `printf+fflush`，理论稳定） | 未实测，尤其是 `--graph` 打开时首 token 图捕获路径 | 重复 100 轮，统计"`BIND_OK` 是否 100% 早于第一条 `T`" |
| U-E | **t5 口径**（首个 decode kernel vs prefill logits 采样） | **已裁决（2026-12-12）：`t5 = 首个 decode kernel`**——在首个 `E.spec_step`（L5646）或 `E.process(&one,1,…)`（L5666）之前写 `INFO decode_start`；**首 token 采样单列**（prefill logits 路径，L5590 `E.greedy` / L5634 `T`）记为 `t6`，不得并入 `t5` | 口径已定；因 `T` 早于 `t5`（L5634 < L5646），AC14-a 的判据只能用 `INFO decode_start.t5_ms`，**不得**用首条 `T` 的时间戳冒充 decode kernel 时刻 |
| U-F | **引擎是否可导出主状态摘要**（AC14-c 的 `state_hash`） | 现有代码只有 `ss.live` 长度、`ckpt_count`、审计行，无整状态摘要 | 评估在 `DONE` 前增 `INFO state_digest …`（对 `ss.live`+KV 元数据做哈希）是否可接受，否则以代理量替代 |
| U-G | **GENI（图）+ bind 同轮**：checkpoint 落在 `build_images`（L5491）之后、`set_images`（L5535）之后，是否引入图像行与绑定的次序副作用 | T2b 事实 2 证明二者不互斥，但未在"请求级绑定"形态下复跑 | T10 前置：`--vision --serve` + `GBIND` 同轮，比对 `injected_layers` 与图像行数 |
| U-H | **join_deadline=100ms 是否够**：`reuse>0` 时 t2 极早到达，而判定侧（T6/T8）可能来不及 | 判定延迟在 T6/T8 未实现前无法测 | T9b 完成后与 T6/T8 联测，按 P95 调 `deadline_ms`（并可退化为 identity release） |
| U-I | CX-S 侧 `_io_lock` 拆分的并发正确性 | `line_protocol.py` 目前用一把锁同时保护写与请求等待（L630/L662），拆分后是否有半行/错序风险 | 单元压测：1000 次并发 `bind()` + `request()` |

### 6.1 判定头双轨对本文件的影响（2026-12-12 裁决）

裁决口径见 `t6_jev_questions.md` §14：**在线轨只用 Strata GGUF 的 `choice-token`**；离线轨用 HF BF16 + Pointer/Score 头。对本文件的边界：

| # | 边界 | 理由 / 落点 |
|---|---|---|
| B1 | **`GBIND`/checkpoint/`BIND_OK` 只服务在线轨** | 在线判定在引擎进程内、`t2 → t4` 窗口内完成；离线轨跑 HF BF16 + 头，**不经过** CX-S 引擎的 `GEN`/`GBIND` 通道，既不产生也不消费 `BIND_OK` |
| B2 | **离线轨结果不得回填 ack** | `steerAck.t4_ms/t5_ms` 与 `applied/units` 只来自引擎行（§5 红线 1）；离线 Pointer/Score 的读数不得写进 `steerAck`，也不得用离线结果补在线 `intent` |
| B3 | **在线子集 ≤2 问是 `deadline_ms=100` 可行的前提** | `t6` §12 D1：每轮在线只跑 ≤2 问（`execution_track=both` 的 choice/noul 题）；`U-H` 的 P95 调参因此只能在"在线子集"口径下做，**不得**用离线全量 24 问的耗时去论证或否定 100ms 预算 |
| B4 | **`head_version` 只记在线轨** | ack/审计的 `head_version` 取在线值（`choice_token/<label_set>`，未标定追加 `@uncalibrated`）；Pointer/Score 的 `pointer_h…`/`score_h…` 只留在离线报告，两轨不得同串 |

- 若某轮实际判不出来（在线超时/无候选），按 §3.2 走 identity release 或 abort，**不得**"等离线结果再补一条 ack"——那正是 §5 红线 2/3 禁止的回填。

---

## 7. 三段交接

### (1) 工程过程

1. 读 `T1缺口分析.md`（G1–G7、§2.3 主循环独占证据）、`T2b真机事实.md`（事实 2）、`contracts/runtime/README.md`（U1–U7、§4 五项待补事实）。
2. 读 `engine_timing.schema.json`（t0–t6 定义、`bind_status` 枚举、两处 `allOf` 约束）、`motivation_v2.schema.json` 的 `bindingCore`/`issuedBinding`（L174-217）、`motivation_v2_ext.schema.json` 的 `steerAck`（L210-240）、`motivation_v2.pyi::DecisionRuntime`（L153-194）、`core/errors.md` 的 `decision_*` 三码（L28-30、L136）。
3. 读 `spec.md` FR-10（L121-123）与 AC-14（L299-306），逐句对照 t0–t6 与"不得假定恒等/不得整轮重试"的要求。
4. 只读核对引擎源码：`q36_engine.cu` 的 `SteerRun`（L1691-1716）、`steer_bind`（L1837-1932）、`steer_begin`（L1935-1946）、`steer_inject`（L1952-1983）、`steer_command`（L5127-5144）、`poll_control`（L5147-5160）、`request()`（L5407-5687）、主循环（L5708-5740）、时钟（L94-95）；`steer_protocol.{h,cpp}` 的错误码表与 `parse_steer_line`（L716-746）。
5. 只读核对 CX-S 侧：`line_protocol.py`（`parse_line` L217-279、`request()` L620-651、`steer()` L653-676、`_io_lock` 语义）、`backends/strata.py`（`_apply_steer` L307-322、`chat` L324-340）、`app.py`（`_apply_steer` L1364-1401）。
6. 产出三候选方案并比较，落定推荐 A 与 T9a/T9b/T9c 拆分。

### (2) 交接状态

| 项 | 状态 | 说明 |
|---|---|---|
| 现状差距复述（G1–G7 + S1–S6） | `已闭合` | 每条带文件:行号；S1/S3/S6 为本轮新读出的结构性事实 |
| 候选方案 A/B/C | `已闭合` | 三方案均给齐 7 个维度；B 以"违反 FR-10 时序 + 不可证伪"正式否决 |
| 推荐方案与理由 | `已闭合`（待 GN-004 与人类确认） | 推荐 A；C 保留为后备，因上行协议一致可无痛切换 |
| T9 任务拆分 | `已闭合` | T9a(8 步) / T9b(7 步) / T9c(4 步)，每步带闭合判据 |
| 验收判据 AC14-a~e | `已闭合` | 每条给出可执行判定与反例 |
| 不可做红线 | `已闭合` | 6 条，含任务给定的 3 条 |
| 未验证项 U-A~U-I | `部分闭合` | 9 项均需真机再测；其中 **U-E（t5 口径）已裁决闭合**（`t5=首个 decode kernel`、首 token 采样单列 `t6`），其余 8 项仍开放 |
| 本文件冻结 | `未闭合` | 属 `draft-preview`，不是契约 |
| GN-004 | `未发起` | 当前为 subagent 上下文，**无法拉起 GN-004**；请主线程在本产出上执行 GN-004 独立审查或人工替代审查，并落盘降级记录 |

### (3) 最终结果

- **产出物**：`c:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\design\t9_bind_ack.md`（本文件，唯一新建文件）。
- **未改动**：`vendor/**`、`cx_serve/**`、`cx_steer/**`、`cx_calib/**`、`public/**`、任何 `.schema.json`、`contracts/runtime/*`、任何二进制。
- **核心结论**：
  1. 现有代码**不可能**产出真实请求级 ack，三条硬缺口是"无主键（G1）、无时刻（G4）、无检查点（G5/S2）"；
  2. 推荐 **A：`GBIND` + prefill 完成点检查点 + `BIND_OK/BIND_ERR` + `INFO prefill_done`/`INFO decode_start`**，因为 prefill 本就不注入（S1）→ 数值等价、协议纯加法、`t4<t5` 由构造成立且由引擎同一时钟证明；
  3. `on_fail` 必须由引擎决定（超时=identity、拒绝=abort），不得交给客户端，否则会退化为"假定恒等"；
  4. 方案 B 等同任务禁止的"GEN 前绑定冒充 AC-14"，方案 C 收益不抵并发成本，保留为后备；
  5. （2026-12-12）判定头**双轨并行对照**只改变判定侧：T9 的 ack 契约只覆盖在线 `choice-token` 轨，离线 Pointer/Score 轨不进 `GBIND`/`BIND_OK`（§6.1）。
- **未闭合**：U-A~U-I（§6），其中 U-F（state_hash 可得性）、U-B（多 slot 语义）应在 T9a 开工前由 T1/T2b 或人类先定；U-E（t5 口径）已裁决闭合。
- **阻断提示**：本文件为 subagent 产出，GN-004 未执行；交付给人类前应由主线程补 GN-004 独立审查或人工替代审查并留痕。

---

## 裁决同步记录（2026-12-12）

> 依据人类 2026-12-12 裁决（判定头双轨并行对照 / 视觉先校准 / `mode` 与 `enabled`+`auto_start` 求交 fail-closed）做的同步。仅改写"未决项 / 假设 / 依赖"表述，**未改**方案 A/B/C 的取舍、协议格式、埋点位置、验收判据与红线。

| # | 同步点 | 落点 | 旧表述 → 现行口径 |
|---|---|---|---|
| S1 | `t5` 口径定案 | §6 U-E、§7(2)、§7(3) | 「按首个 decode kernel 实现，`T` 另记 `t6`，仍需人类确认」→ **`t5 = 首个 decode kernel`**（L5646/L5666 之前写 `INFO decode_start`）；**首 token 采样单列 `t6`**（L5590/L5634）；AC14-a 只认 `INFO decode_start.t5_ms` |
| S2 | 双轨头对本文件的边界 | §6.1（新增）、§7(3)-5 | 无 → **在线只跑 `choice-token`**：`GBIND`/`BIND_OK` 只服务在线轨；离线 Pointer/Score 既不产生也不消费 ack，不得回填；在线子集 ≤2 问是 100ms 预算的前提；`head_version` 只记在线值 |
| S3 | 交接状态同步 | §7(2) | 「U-A~U-I 9 项全未闭合（U-E 待人类确认）」→「U-E 已闭合，其余 8 项开放」 |

**本文件仍冲突/未决**（同步后保留）：

| 项 | 内容 | 性质 |
|---|---|---|
| U-F | AC14-c 的 `state_hash` 无导出（只有 `ss.live` 长度等代理量） | 未决（真机） |
| U-B | 多 slot 语义（`BGEN/BGENI` 下 bind 按 slot 还是按 rid） | 未决（`--batch 2` 实测） |
| U-A/C/D/G/H/I | 长生成窗口、`fresh==0` 的 t2 触发、stdout 顺序、GENI 同轮、100ms 预算、`_io_lock` 拆分 | 未决（真机/压测） |
| 双轨 × U-H | `deadline_ms=100` 的可行性论证只允许用**在线子集（≤2 问）**耗时；若 T6 日后把在线子集扩到 >2 问，本文件的预算结论**同时失效**，须重测 | **新增联动约束**（跨文件：`t6` §12 D1） |
| 视觉先校准 × U-G | GENI（图）+ bind 同轮的观测仍按原计划；但未校准图的图像题在 `t6` 侧已 `skip`，因此 U-G 的"图像行与绑定次序"只在该轮存在校准合格证据时才有意义 | 口径收敛，无新增未决 |
