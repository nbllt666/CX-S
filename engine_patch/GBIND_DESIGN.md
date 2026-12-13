# `GBIND` 请求级 bind + ack（T9a 引擎侧设计草案）

> **状态**：`draft`（**未编译、未测试、未 apply**）。本文件与 `engine_patch/gbind_q36.patch.draft` 是**纯草案**，
> 不构成可执行补丁，也不代表 vendor 已被修改。落地前必须经人类显式授权（§10）。
> **归属**：`engine_patch/`（与 `STEER_PROTOCOL.md` 同级；不属 `public/`、不属 spec 三件套、无契约效力）。
> **上游输入**（只读）：
> - `.trae/specs/implement-motivation-affect-engine/contracts/design/t9_bind_ack.md` §2.1（方案 A）、§1.1（G1–G7）、§3.3（INV-B1/B2/B3）、§4.1（T9a a1–a8）、§4.4（AC14-a~e）、§5（红线）、§6（U-A~U-I）；
> - `cx_serve/decision_runtime.py`（T9b 已落地）：`EngineLineDecisionRuntime` 的依赖清单 `T9A_REQUIRED_ENGINE_LINES`（L93-100）、`BIND_STATUSES`、`ENGINE_OWNED_ACK_FIELDS`、`FirstTokenGate` 三态；
> - `vendor/strata/engine/src/qwen35/q36_engine.cu`（PIN `f73230db`，本文件所有行号取自本次只读阅读）；
> - `engine_patch/STEER_PROTOCOL.md` §1/§5/§10（`STEER` 行协议、错误码表、集成调用点清单）。
> **写前闸门**：s0401 判定 = `ALLOWED`（仅新建 `engine_patch/` 下 2 个文件；不改 `vendor/`、`public/`、任何 `.schema.json`、任何二进制）。

---

## 0. 一句话

`GBIND` 是**只表达"为请求 R 提交这份 binding，最多等到 t2+deadline"** 的控制行；引擎在 **prefill 完成、首个 decode kernel 之前**的唯一安全点消费它，
回一条**带引擎自身 `steady_clock` 时间戳**的 `BIND_OK`/`BIND_ERR`。`STEER` 一字不改（继续走粘性遗留路径），
`DONE`/`T`/`PP`/`READY` 字段次序一字不改。

`t9_bind_ack.md` §2.1 的表格是本设计的来源；本文件只做**工程落地细化**（协议逐字段、插入点、并发、失败语义、回归面、验收），
并对 §2.1 提一条**设计修正 D-1**（见 §3.2：checkpoint 的等待上界必须来自引擎侧配置，不能来自还没到达的 `GBIND` 行）。

---

## 1. 为什么需要改引擎（三条硬缺口，复述自 T1）

| # | 缺口 | 证据（PIN `f73230db`） | 后果 |
|---|---|---|---|
| G1 | `GEN` 不携带 `request_id` | `request()` 的 key 循环 L5431-5461，`if/else if` **无 `else`**，未知 key 静默忽略 | ack 无主键，只能自述 |
| G4 | `STEER_OK` 只有 `request_id/units/loaded_dirs`，无时刻 | `steer_command()` L5127-5144：`steer_bind()` 成功即 `printf` | `t4<t5` 只能由 CX-S 自述 → 违反 AC-14 |
| G5 | `STEER` 只在主循环消费，而主循环被 `request()`（L5407-5687）独占 | 主循环 L5708-5739；`STEER` 分支 L5729 | `t2~t5` 之间物理上没有可消费窗口 |

补充两条本轮确认的结构性事实（决定方案形状）：

| # | 事实 | 证据 |
|---|---|---|
| S1 | **prefill 相位本就不注入** | `forward()` L3379 的 `steer_phase` 默认 `false`；只有 L3413-3415 在 `steer_phase==true` 时注入，而 decode 的两个调用点才传 `true`（L4182、以及单 token `E.process(&one,1,…)` 路径）→ **数值上"t0 前绑"与"t2 后绑"首个 decode step 看到同一份 unit 集合** |
| S2 | 首 token 由 prefill 的 logits 直接采样，此时还没有任何 decode kernel | L5590 `E.greedy()` / L5593-5594 `E.host_logits`+`sample` / L5596 `T`；首个 decode kernel 是 L5646 `E.spec_step` 或 L5666 `E.process(&one,1,…)` |
| S3 | 引擎已有统一单调时钟与单线程 `printf+fflush` 写出 | L94 `using Clock = steady_clock`、L95 `ms_since()`；`t0` 在 L5537 |

S1 是整份设计的安全基石：本改动**不改变任何数值路径**，只改变**证据的可验证性**与**状态写入的原子性**。

---

## 2. 协议行格式

### 2.1 下行：`GBIND`

```
GBIND <request_id> <hash|-> <deadline_ms> <json>
```

| 字段 | 类型 | 必填 | 取值 / 校验 | 说明 |
|---|---|---|---|---|
| `request_id` | uint64 | ✅ | 十进制，`< 2^64` | **必须**等于 `GEN` 行 `request_id=` 的值，否则 `BIND_ERR{code:"bind_busy"}` |
| `hash` | string | ✅ | 64 个小写 hex，或单个 `-` | `candidate_execution_hash`；`-` = **显式恒等释放**（`identity_release=true`，绝不产生 `applied=true`） |
| `deadline_ms` | int | ✅ | `[0, 5000]` | **相对 t2 的等待预算**。客户端声明值；引擎用它校验"这行是否还在预算内"，**不用它决定等待上限**（见 D-1） |
| `json` | object | ✅ | 与 `STEER` body **逐字段相同** | 复用 `parse_steer_line()`（剥前缀后转交），**不新增第二套数值契约** |

- `GBIND` 是**独立控制行**，不进 `GEN` 的 `key=value` 白名单（`request()` L5437 对无 `=` 的 token 直接 `break` 去解析 ids）。
- `json` 里的 `request_id` 若出现，必须与第一字段一致（不一致 → `kBindErrHeader`）。
- 示例：
  ```
  GBIND 88421 3f0a…(64)…c1 100 {"v":1,"request_id":88421,"enabled":true,"n_streams":1,"hidden":2048,
       "epsilon":[0.05,0.05],"units":[…],"audit":{"enabled":true,"max_units":16,"max_tokens":512}}
  ```

### 2.2 上行：`BIND_OK`

```
BIND_OK {"request_id":R,"hash":"<64hex|->","applied":true|false,"state":"applied|identity_release",
         "units":N,"loaded_dirs":M,"t2_ms":a,"t4_ms":b,"wait_ms":c,"deadline_ms":D}
```

| 字段 | 来源 | 口径 |
|---|---|---|
| `request_id` | 引擎本地 | 与 `GEN`/`GBIND` 同一值 |
| `hash` | `GBIND` 第三字段原样回显 | 引擎**不重算** hash（重算权在 CX-S 的 T6/T7） |
| `applied` | 成功绑定时 `true`；`hash = "-"` 的显式恒等释放时 `false` | 只有检查点的成功分支能写这一行（INV-B3）；`applied=false` 时 T9b 必须映射成 `bind_status=not_attempted`，不得记成 `applied` |
| `state` | `"applied"` / `"identity_release"` | 与 `applied` 一一对应（`true`↔`applied`、`false`↔`identity_release`），冗余字段便于机器判定 |
| `units` / `loaded_dirs` | `steer_bind()` 后的 `cur().n_units` / `loaded_dirs` | 与 `STEER_OK` 同义；`identity_release` 时均为 `0` |
| `t2_ms` | `prompt_ms`（L5567） | 同一 `t0`（L5537）起算的 `steady_clock` |
| `t4_ms` | 换指针成功后立刻 `ms_since(t0)` | **`t4` 的来源只有一个**：本行（含 `identity_release` 情形，此时它是"窗口关闭时刻"） |
| `wait_ms` | `t4_ms - t2_ms` | 诊断用；恒 `≥ 0` |
| `deadline_ms` | `GBIND` 第四字段回显 | 客户端预算原值 |

### 2.3 上行：`BIND_ERR`

```
BIND_ERR {"request_id":R,"code":"<枚举>","message":"…","phase":"prefill_done|decode|idle",
          "t2_ms":a|null}
```

`code` 取值（**引擎侧固定枚举**，与 `STEER` 的整数码表(0-19) 不混用；`kBindErr*` 整数码只出现在 `GBIND` 行解析失败时用于日志）：

| `code` | 触发 | 是否应用 | 该轮走向 |
|---|---|---|---|
| `bad_header` | `rid`/`hash`/`deadline` 语法错（含 body 的 `request_id` 不一致） | ❌ | 客户端错误；引擎仍按 identity release 继续 t5 |
| `bad_body` | body 的 `parse_steer_line()` 失败（`message` 带 `STEER` 原错误码语义） | ❌ | 同上 |
| `deadline_exceeded` | 行在 `t2 + deadline_ms` **之后**才被消费 | ❌ | identity release（该候选从未提交） |
| `late` | checkpoint 已结束（`phase:"decode"`）后才到达 | ❌ | 只回一行，**不改任何状态**（INV-B2） |
| `bind_busy` | `rid` ≠ 当前在飞 `rid` | ❌ | 只回一行 |
| `bind_duplicate` | 同一 `rid` 的 `GBIND` 在窗口内出现第二次 | ❌（第一次的结果已定） | 只回一行 |
| `no_active_request` | 主循环收到 `GBIND` 但当前无在飞请求（`phase:"idle"`） | ❌ | 只回一行 |
| `batch_unsupported` | `--batch N`（N>1）路径收到 `GBIND` | ❌ | v1 显式排除（G6） |
| `bind_rejected` | `steer_bind()` 返回 `false`（`message` 内含 `STEER` 错误码与首个违约点） | ❌ | **abort**（§6） |
| `bind_partial` | `cur().n_units != cmd.request.units.size()`（防未来改动破坏全或无） | ❌ | abort（同一不变式） |

- `BIND_ERR` **不是** `ERR`，不得以 `ERR` 前缀写出（`line_protocol.py` 的 `startswith("ERR")` 会把整轮判失败）。
- `phase` 是三个固定串，含义：`prefill_done` = 在检查点内被消费；`decode` = 检查点已过（迟到）；`idle` = 无在飞请求。

### 2.4 上行：两条新增 `INFO` 行（t2 / t5 的**唯一**可引用来源）

```
INFO prefill_done request_id=R t2_ms=a
INFO decode_start request_id=R t5_ms=e
```

- **`t2`**：`prompt_ms` 算出处（L5567）之后立刻写，**早于**检查点等待 → 客户端能在 `t2` 一出现就下发 `GBIND`。
- **`t5`**：`t5 = 首个 decode kernel`（`t9_bind_ack.md` §6 U-E 已裁决）。一次性标志，写在 L5644/L5646/L5666 之前。
  **首 token 采样（L5590/L5596）不是 `t5`**，它是 `t6`，不得用来冒充 decode kernel 时刻。
- 两条行的 `INFO` 前缀与既有 `INFO batch_slots=…`（L5690）同风格；旧解析器把它们降级为 `unknown`/`info`，不会崩。

### 2.5 `GEN` 增补（P0）：`request_id=`

```
GEN <max_new> request_id=<R> [其余 key] <id,id,...>
```

- 旧二进制对该 key **静默忽略**（L5437 的 `if/else if` 无 `else`），因此可先灰度下发。
- 兼容性硬约束：`request_id=` **必须**写在 ids 之前、且不带空格以外的东西；`parse_ids()` L5470 依赖 key 循环在首个无 `=` 的 token 处 `break`。
- `request_id` 只做**配对**，不改变 bind 时机（方案 B 已被否决：`t9_bind_ack.md` §2.4）。

---

## 3. 引擎侧改动点（逐处：文件 / 函数 / 行号 / 插入内容 / 为什么）

pin = `f73230db`。`apply.ps1` 会按锚点重算行号；本表行号为**本次只读阅读**所得，漂移以脚本为准。

| # | 文件 | 函数（行号） | 改动 | 为什么 |
|---|---|---|---|---|
| M1 | `src/steer/steer_protocol.h` | 错误码表（L59-79）、`serialize_steer_ok` 之后（L130-132） | 追加 `kBindErrHeader/Hash/Deadline = 20/21/22`；新增 `BindCommand`、`BindParseResult`、`parse_bind_line()`、`serialize_bind_ok/err()` | 只**追加**不改既有；数值校验一律转交 `parse_steer_line()`（S5：keyword 锁死在 `"STEER"`，必须自己剥前缀） |
| M2 | `src/steer/steer_protocol.cpp` | `serialize_steer_ok()` 之后（L921-923） | 实现 `parse_bind_line()`（4 字段切分 → `parse_steer_line("STEER " + json)` → 校验 `request_id` 一致）与两个序列化 | 复用同一份 frozen 数值契约；`BIND_OK` 文本格式是线协议，测试要求字符串完全相等 |
| M3 | `q36_engine.cu` | `SteerRun`（L1691-1713） | 热态抽成嵌套 `SteerRun::Bind`（`enabled/request_id/n_units/units/unit_base/unit_count/epsilon/omega/tau/audit_rows/audit_tokens/injected_layers/failures/provenance`），`Bind binds[2]` + `bind_active` + `cur()/stage()/swap_bind()`；冷态（`tables/tables_ok/hidden/n_streams/audit_dev/audit_host/res_host/warned_verify`）不动 | 双缓冲只复制**热态 ≈ 4.7 KiB**（64×64B units + 2×160B 索引 + 2×160B ω/τ + 标量），审计账本（8192×64×8B ≈ 4 MiB 级）与方向表留在冷态，**不参与换指针** |
| M4 | 同上 | `steer_active()`（L1716） | 改读 `steer.cur()` | 注入判据必须跟着活跃缓冲走 |
| M5 | 同上 | `steer_bind()`（L1837-1932） | 签名加 `SteerRun::Bind& dst, Provenance prov`；函数体把热态写入 `dst`、冷态读 `steer.*`；**入口不再先写 `enabled=false`**，全或无由"写满 `dst` 再 `swap`"保证 | 现状 L1841 在入口先关开关 = 失败路径会污染在线状态；双缓冲后失败**零改动**在线状态 |
| M6 | 同上 | `steer_begin()`（L1935-1946）、`steer_inject()`（L1952-2000）、`steer_audit_line()`（L2004+） | 一律改读 `steer.cur()` | 机械改名，共 3 个函数 |
| M7 | 同上 | `Serve`（L5107-5123） | 增 `bool gbind=false; int gbind_window_ms=100; unsigned long long bind_rid=0; std::string bind_state;` + `bind_command()` / `bind_checkpoint()` / `bind_release()` | 单活动锁显式化（§5） |
| M8 | 同上 | `Serve::bind_command()`（新增，紧跟 `steer_command()` L5144 之后） | 解析 → 若检查点已过 → `BIND_ERR{late,phase:"decode"}`；若无在飞 → `{no_active_request,phase:"idle"}`；否则**交给检查点**（或丢弃并回 `bind_busy`） | 主循环只负责"拒绝迟到"，**不应用**（G7：绝不塞进 `poll_control()`） |
| M9 | 同上 | `Serve::bind_checkpoint()`（新增） | ①写 `INFO prefill_done`（调用方写，见 M11）②`mu` 下扫 `lines` 找 `GBIND `③`cv.wait_until(t2 + gbind_window_ms)` 或 `eof`/`stop` ④命中 → 解析 → `steer_bind(..., stage(), ProvRequest)` → 成功 `swap_bind()` + `BIND_OK`，失败 `BIND_ERR` + `aborted=true` ⑤超时 → `INFO bind_window state=timeout` | **唯一**的 `BIND_OK` 写点（INV-B3，grep 计数 = 1） |
| M10 | 同上 | `Serve::request()`（L5407） | key 循环（L5431-5461）增 `else if (key == "request_id") req_rid = std::strtoull(v, nullptr, 10);`；`unsigned long long req_rid = 0;` 声明在 L5429 附近 | P0 配对键；不改变 bind 时机 |
| M11 | 同上 | 同上（L5567-5575） | `prompt_ms` 之后写 `INFO prefill_done request_id=R t2_ms=prompt_ms`；`if (cancelled)` 块（L5568-5574）**之后**、`std::mt19937_64 rng`（L5575）之前调用 `bind_checkpoint()`；`aborted` → 写 `DONE 0 … aborted` 并 return | 检查点落在"prefill 完成 + 未采样"的唯一安全点；取消轮不绑 |
| M12 | 同上 | 同上（L5627-5670，decode 循环） | 一次 `bool decode_started=false;`；首个 `E.spec_step`（L5646）/ `E.process(&one,1,…)`（L5666）/ `window()`（L5644）之前写 `INFO decode_start … t5_ms` | `t5` = 首个 decode kernel（U-E）；`T`（L5596/L5634）早于 `t5`，不得用来冒充 |
| M13 | 同上 | 同上（L5673 之后） | `E.steer_audit_line()` 之后、`DONE`（L5674）之前调 `bind_release()`（写恒等进 stage + swap + `provenance=none`）；取消/abort 路径同样调用 | INV-B1 无泄漏：下一轮 `INFO steer_audit.request_id` 不得等于上一轮 |
| M14 | 同上 | `Serve::run()`（L5708-5739） | 在 `STEER` 分支（L5729）之后增 `else if (line.rfind("GBIND ", 0) == 0) { if (!gbind) { ERR } else bind_command(line); }` | 主循环只处理迟到/空闲两种拒绝 |
| M15 | 同上 | `serve(Engine&)`（L5743-5746）/ `main()`（L5809 邻域，L5995 邻域，L6078） | `--gbind`、`--gbind-window <ms>` 两个 CLI；启动期 `INFO gbind=1 window_ms=…`；`--gbind` + `--batch N>1` 直接 `ERR` 退出（返回 2） | 编译闸门之外的第二道运行闸门（§8） |
| M16 | `cmake/strata_gpu_engine.cmake` | `strata_qwen35` target（L581-598） | `option(STRATA_GBIND … OFF)` + `target_compile_definitions(strata_qwen35 PUBLIC STRATA_GBIND=1)` | 关闭时新代码整块不参与编译 |

### 3.1 `t2 / t4 / t5` 的时钟口径（统一 `steady_clock`，无第二套计时）

```
t0  = Clock::now()                     // L5537，请求级基准，既有变量
t2  = ms_since(t0) == prompt_ms        // L5567，既有变量
t4  = ms_since(t0) 在 swap_bind() 之后 // M9，新增
t5  = ms_since(t0) 在首个 decode kernel 之前 // M12，新增（一次性）
```

三条硬约束（写进 T9c）：

1. `t2/t4/t5` **必须**由同一个 `Clock`/`ms_since` 产出（L94-95），不得引入 `std::chrono::system_clock`、不得用 `prompt_ms + decode_ms` 反推；
2. `t4 < t5` 由**构造**保证（M9 只在 L5575 处调用，M12 只在 decode 循环内第一次写），不是事后声称；
3. `BIND_OK` 与 `INFO prefill_done`/`INFO decode_start` 都是同线程 `printf + fflush` → 同流顺序可信（S3）。

### 3.2 设计修正 D-1：checkpoint 的等待上界来自引擎配置，不来自 `GBIND`

`t9_bind_ack.md` §2.1 写"`cv.wait_until(deadline)`"，但**deadline 携带在 `GBIND` 行本身**——行还没到时引擎不知道要等多久，
直接用它会造成"要么不等待、要么无界等待"的循环依赖。本设计改为：

- **等待上界** = `Serve::gbind_window_ms`（`--gbind-window`，默认 100，夹在 `[1, 5000]`）；
- **`GBIND.deadline_ms`** = 客户端声明，引擎在**消费时**校验 `elapsed_since_t2 <= deadline_ms`；超出即 `BIND_ERR{code:"deadline_exceeded"}` 且不应用；
- 两者关系：`gbind_window_ms` 是**引擎的耐心**，`deadline_ms` 是**客户端的预算**。客户端预算小于引擎耐心时，引擎会在收到行的那一刻先用预算判一次，不浪费 `wait`。

对外协议（`t9_bind_ack.md` §2.1 的三条线格式）**不变**，因此 T9b 侧的 `bind()` 契约与 `BIND_STATUSES` 不受影响。

---

## 4. `SteerRun` 双缓冲与换指针

### 4.1 拆分口径（冷 / 热）

| 类 | 字段 | 换指针时是否复制 |
|---|---|---|
| **冷**（COLD 期一次） | `tables`、`tables_ok`、`tables_err`、`hidden`、`n_streams`、`audit_dev`、`audit_host`、`res_host`、`warned_verify` | ❌ 不复制（`cudaMalloc` 的指针与方向表整表复制 5.0 MiB 会毁掉 T9a 的意义） |
| **热**（每请求） | `enabled`、`request_id`、`n_units`、`loaded_dirs`、`units[64]`、`unit_base[40]`、`unit_count[40]`、`epsilon[2]`、`omega[40]`、`tau[40]`、`audit_rows`、`audit_tokens`、`injected_layers`、`failures`、`provenance` | ✅ `bind_active ^= 1`（O(1)） |

热态字节数：`64×64B = 4096` + `2×160B`（`unit_base`/`unit_count`，`kLayerMax+1 = 40` 个 `int`）= 320 + `2×160B`（`omega`/`tau`，`std::vector<float>` 容量按 40）= 320 + `epsilon` 8B + 标量 ≈ **4.7 KiB**。
审计账本 `kAuditRows(8192) × kMaxUnits(64) × 8B ≈ 4 MiB` 级别的 device 缓冲**只有一份**（现有 L1806-1808 的 `audit_dev`/`audit_host` 不动）。

### 4.2 换指针协议

```
写：steer_bind(cmd.request, code, err, steer.stage(), ProvRequest)   // 只写 binds[1-active]
    ↳ 校验（tables_ok / hidden / n_streams / layer / dir_slot / 单元全或无）任一步失败 → 返回 false，binds[active] 未动
成功：swap_bind()  ++  写 BIND_OK（唯一写点）   // 顺序不可换：先换指针再回 ack
失败：写 BIND_ERR + aborted=true                // 不 swap，在线状态保持原样
释放：steer_bind(identity_request, …, steer.stage(), ProvNone) → swap_bind()   // bind_release()
```

- `swap_bind()` 只在**主线程**、且 `n_active == 0`（无其他 slot 在解码）时调用；`--gbind` 与 `--batch N>1` 互斥（M15），因此该前提由启动期检查保证，不靠运行时判断。
- 读侧（`steer_active()` / `steer_inject()` / `steer_audit_line()` / `steer_begin()`）全部经 `steer.cur()`，**没有**任何一处直接读 `binds[...]`。

### 4.3 退化方案（若人类要求最小 diff）

`Bind` 只保留一份（不做双缓冲），在 `steer_bind()` 入口把热态快照进一个 `Bind snapshot`，失败则整块回滚。
代价：`steer_bind()` 需要 3 处 `snapshot = cur()` / 每个失败点 `cur() = snapshot` 的显式回滚，**比双缓冲更容易漏写**，
且失败路径已经改了在线状态才回滚（`cudaMemsetAsync` 之类的副作用无法回滚）。
**推荐双缓冲**：多 4.7 KiB，少一整类回滚缺陷。

---

## 5. 单活动锁语义

`Serve` 本就有 `mu` + `cv`（L5109-5110）与"一次一个请求"的事实（主循环 L5708-5739 在 `request()` 内独占）。
`GBIND` **不新增锁**，只把"单活动"显式化并可观测：

| 状态 | 机器条件 | 收到 `GBIND` 时 | 可否应用 |
|---|---|---|---|
| `idle` | 主循环在 `cv.wait`（无在飞请求） | `BIND_ERR{no_active_request, phase:"idle"}` | ❌ |
| `prefill` | `request()` 已进、`t2` 未到 | 行留在 `lines` 队列，等检查点消费 | ✅（检查点内） |
| `checkpoint` | 检查点正在 `cv.wait_until` | 被 `cv` 唤醒 → 立即消费 | ✅ |
| `decode` | 检查点已返回（`t5` 之后） | `BIND_ERR{late, phase:"decode"}` | ❌（INV-B2） |

细则：

1. **容量 1**：`bind_rid` 只在 `request()` 里赋值；同一 `rid` 的第二个 `GBIND` → `bind_duplicate`（第一次的结论已定，不得改写）。
2. **rid 不符** → `bind_busy`，**不应用**，也不丢给下一轮（丢弃该行，避免跨轮串味）。
3. **`poll_control()`（L5147-5160）保持只吃 `BSTOP`/`BYIELD`**：绝不把 `GBIND` 塞进去，否则继承 G7 的批量串扰风险。
4. **读者线程（L5694-5707）不改**：它只做 `lines.push_back` + `cv.notify_one`，等待期不死锁。
5. 检查点在 `mu` 下扫描/摘除行，**不持锁 `printf`**：先在锁内构造字符串，解锁后一次 `printf + fflush`。

---

## 6. 超时 identity release / 拒绝 abort（`on_fail` 由引擎决定，不给客户端选）

| 情形 | 引擎行为 | 写出的行 | 依据 |
|---|---|---|---|
| 窗口内无 `GBIND`（超时） | **identity release**，继续 t5，`provenance=None` | `INFO bind_window request_id=R state=timeout`（无 `BIND_OK`） | FR-10：只有引擎确认"从未提交"才允许恒等释放 |
| 收到 `GBIND <rid> - <dl> <json>`（显式恒等释放） | 应用 `json`（通常 `enabled=false`）→ 换指针 → **提前关闭窗口** | `BIND_OK{applied:false, state:"identity_release", units:0, t4_ms:…}` | 让客户端能在判定失败时**主动**把 100 ms 窗口关掉；`applied:false` 不得被记成 `applied` |
| `GBIND` 到达但 `steer_bind()` 失败 | **abort**：不采样、不产 `T`、写 `DONE 0 <ids> … aborted` 后 return | `BIND_ERR{code:"bind_rejected", phase:"prefill_done"}` | FR-10：bind 被拒时**不得假定恒等** |
| `rid` 不符 / 迟到 / 重复 / 空闲 | 只回错误行，**不改状态**，本轮按原结论继续 | `BIND_ERR{…}` | INV-B2 |
| `deadline_exceeded`（行在预算后才到） | 不应用，identity release | `BIND_ERR{code:"deadline_exceeded"}` + `INFO bind_window state=timeout` | 与超时同义：该候选从未提交 |
| `bind_partial`（`n_units != units.size()`） | abort | `BIND_ERR{code:"bind_partial"}` | 防御性不变式：现状 L1863-1930 是全或无，未来改动不得破坏 |
| `STOP` 在等待期间到达 | identity release 并立即返回；`cancelled` 路径原有逻辑接管 | `INFO bind_window state=stop` | 取消优先于绑定 |

abort 的 `DONE` 行：**字段个数与次序不变**（L5674 的 16 字段），`finish` 位置放 `aborted`（`strata-q36` 的既有枚举里 `cancel`/`stop`/`length` 同族，纯字符串，解析器不校验枚举值）。
`made=0`、`produced=0` → AC14-d（无半生效）可判定。

**禁止**（`t9_bind_ack.md` §5 红线的引擎侧落地）：

1. 不得在 decode 之后补绑再把时间回填成 `t4`（`BIND_OK` 写点唯一，grep 计数 = 1）；
2. 不得把 `STEER_OK` 改名/加时间戳当作 `BIND_OK`；
3. 不得让客户端对"被拒"选择恒等（`on_fail` 不由客户端给）。

---

## 7. 三条不变式的引擎侧自测点

| 不变式 | 引擎侧可判定量 | 自测 |
|---|---|---|
| **INV-B1** 无泄漏 | 连续两轮 `INFO steer_audit` 的 `request_id` | 第二轮 `request_id` ≠ 第一轮；且第二轮 `enabled` 为 false 时 `INFO steer_audit` 不出现（L2006 的早退） |
| **INV-B2** 无迟到生效 | 迟到 `GBIND` 后 `cur().n_units` / `cur().request_id` 不变 | 同一进程内"先跑完一轮 → 再发 `GBIND`"：`BIND_ERR{late}` + 后续 `steer_audit` 与原值一致 |
| **INV-B3** ack 不可伪造 | 源码中 `BIND_OK` 写入点数 | `grep -c 'BIND_OK' src/qwen35/q36_engine.cu` 的**写入点** = 1（`serialize_bind_ok()` 的定义在 `steer_protocol.cpp`，不计） |

---

## 8. 编译开关 `--gbind`（双闸门）

> 任务口径里的"编译开关 `--gbind`"拆成两道闸门，缺一不可，任一道关闭都必须**逐字节回到基线**：

| 闸门 | 名称 | 默认 | 关闭时的行为 |
|---|---|---|---|
| 编译期 | CMake `option(STRATA_GBIND … OFF)` → `-DSTRATA_GBIND=1` | **OFF** | 新增代码整块 `#if defined(STRATA_GBIND)` 不参与编译；`GBIND` 落到主循环 `ERR`，与今天逐字节一致 |
| 运行期 | CLI `--gbind`（+ `--gbind-window <ms>`） | **关** | 已编译但未开：`Serve::gbind=false`，`INFO prefill_done`/`INFO decode_start`/`BIND_*`/`INFO bind_window` 一行都不打印 → 与基线逐字节一致 |

- 启动探测：`INFO gbind=1 window_ms=100`（只有开启时才打印，CX-S 侧据此填 `capabilities().bind_ack`）。
- `--gbind` + `--batch N`（N>1）→ 启动即 `ERR gbind: --batch N (>1) is not supported with --gbind`，返回 2（v1 显式排除多槽，见 §9.2）。
- `--gbind` 但未给 `--steer-vectors` → 允许启动，每条 `GBIND` 回 `BIND_ERR{bind_rejected}`（`steer_bind()` 的 L1842 分支），不影响会话。

---

## 9. 回归风险（逐项给判据，不给"应该没事"）

### 9.1 MTP verify 窗口

`forward(..., verify=true)` 永不注入（L3382-3386 只告警一次；L4181 的 `steer_now = !verify && G == 1`）。
风险不在"会不会注入"，而在**`t5` 的取值**：`--mtp N>0` 时首个 decode kernel 可能是 `E.spec_step`（L5646），其内部走 verify 窗口。
→ T9c 固定 `--mtp 0` 跑 AC14-a；`--mtp >0` 单独一组只验"`GBIND` 不报错、`steer_audit` 与关闭时一致"，**不**把它的 `t5` 计入验收。

### 9.2 `batch > 1`

G6：批量窗口（L4181-4183）只在 `G == 1` 时注入，多槽窗口恒等；`BGEN/BGENI` 的 `adm` 路径在 L5591-5624 直接出 `T`，**没有** `t2~t5` 窗口。
→ v1 **启动期互斥**（§8），`bind_checkpoint()` 只在 `adm == false` 的路径上被调用；若仍收到 `GBIND`，回 `batch_unsupported`。

### 9.3 `GENI`（图）+ `GBIND` 同轮

`build_images()`（L5491）在 `t0`（L5537）**之前**，`set_images()`（L5535）在 `t0` 之前、检查点（L5575）之前。
→ 图像行（`T`/`PP` 的既有次序）不受影响；检查点位于 `set_images` 之后，绑定失败时 abort 但**不**额外清理图像状态（下一轮 `clear_images` 由既有逻辑处理）。
T2b 事实 2 已证 `GENI`+`STEER` 不互斥，本改动不新增互斥；U-G 仍需真机复跑（§11）。

### 9.4 `fresh == 0`（完全前缀复用）

`E.process()` 可能不产生 `PP`（回调按 chunk 打点）。`t2` 用的是新增 `INFO prefill_done request_id=R t2_ms=prompt_ms`，**不依赖 `PP`**（U-C）。
→ 即使 `fresh == 0`，检查点仍会执行，`t2` 仍会打印。

### 9.5 TTFT

检查点最多增加 `gbind_window_ms`（默认 100 ms）的等待。identity 轮（客户端不发 `GBIND`）会**吃满**这 100 ms。
→ 判据：T9c 必须同时报"`applied` 轮 TTFT 增量 = `wait_ms`"与"`not_attempted` 轮 TTFT 增量 ≤ `gbind_window_ms`"，
若 identity 轮增量不可接受，改法是让客户端**显式**发 `GBIND <rid> - <dl> <json>`（`hash=-` 的恒等释放行）把窗口提前关闭——协议已支持，不改引擎。

### 9.6 其它

| 风险 | 判据 |
|---|---|
| `DONE`/`T`/`PP`/`READY` 字段次序 | 与基线逐字节对比（开关关闭时）；开启时只允许多出 `INFO`/`BIND_*` 行 |
| `INFO steer_audit` 与 `DONE` 的相对次序 | 保持"audit 先、DONE 后"（M13 只把 `bind_release()` 插在两者之间，不改行内容） |
| 双缓冲后审计账本行偏移 | 审计仍用 `cur().unit_base[layer]`/`cur().audit_rows`；`audit_dev` 不复制 → 泄漏风险为 0，但 `steer_begin()` 必须在换指针之后调用 |
| `--steer-json` 一次性路径（L5998-6029） | `steer_bind()` 签名加参数后必须同步改（`dst = steer.stage()` + `swap_bind()`），否则编译失败（这是**好**失败） |

---

## 10. 需人类授权 + 回退方式

> 🚨 **`vendor/strata/**` 是上游源码（PIN `f73230db`）的本地副本，属受保护资产。本改动一旦 apply 即修改 vendor 源码，
> 必须由人类显式授权后才能执行；`public/` 保护（`rules-0 §四-10` / `AGENTS.md`）的同一逻辑适用于 vendor 的受控副本。**

### 10.1 授权前置条件（apply 前必须逐条满足）

1. 人类对"修改 `vendor/strata/engine/src/qwen35/q36_engine.cu` + `src/steer/steer_protocol.{h,cpp}` + `cmake/strata_gpu_engine.cmake`"给出**显式授权**（书面一句即可，落 `.trae/documents/`）；
2. `git -C vendor/strata status --porcelain` 的基线快照入账（当前该仓库是 git 工作区，见 `engine_patch/apply.ps1` L245-283）；
3. 二进制备份 + SHA256 入账：
   ```sh
   cp build/engine/strata-q36 build/engine/strata-q36.pre-gbind.bak
   sha256sum build/engine/strata-q36 build/engine/strata-q36.pre-gbind.bak
   ```
4. `.trae/documents/` 先写变更文档（`YYYYMMDD_模块N_简述.md`，五章 + 三段交接）——`rules-6` 强制"先文档后改码"；
5. `PIN.json` 的 `commit` 在改动前后必须仍是 `f73230dbdb1834a02c9aca7eb00b7eb1f5c150a0`（本改动不升 PIN）。

### 10.2 回退方式（三条腿，任一即可回到基线）

| 腿 | 动作 | 验证 |
|---|---|---|
| **源码** | `git -C vendor/strata checkout -- engine/src/qwen35/q36_engine.cu engine/src/steer/steer_protocol.h engine/src/steer/steer_protocol.cpp engine/cmake/strata_gpu_engine.cmake` | `git -C vendor/strata status --porcelain` 回到授权前的基线快照 |
| **二进制** | 重建：`bash scripts/wsl_build.sh qwen36 24`；或直接还原备份 `cp build/engine/strata-q36.pre-gbind.bak build/engine/strata-q36` | `sha256sum` 与备份一致；`--serve` 起服务后 `---mtp 0` 探针 stdout 与基线逐字节一致 |
| **开关** | 不改源码，只把 CMake `STRATA_GBIND=OFF`（或运行期去掉 `--gbind`） | AC-5 判据：逐字节基线一致 |

> 数据面无需回退：本改动**不写 `data/`、不写 `public/`、不改模型、不改审计账本格式**（`INFO steer_audit` 字段一字不改）。

---

## 11. T9c 验收清单（引擎侧，编号可直接当 checklist）

| # | 验收项 | 判据（可执行） | 反例 |
|---|---|---|---|
| **AC-1** | **`t4 < t5`（引擎时间戳）** | 每个 `applied` 轮：`BIND_OK.t4_ms < INFO decode_start.t5_ms`，两者同为 `ms_since(t0)`；`wait_ms == t4_ms - t2_ms` 且 `≥ 0` | 任一 CX-S 侧本地计时参与、或 `t4_ms` 缺失而靠"看起来早"放行 |
| **AC-2** | **`BIND_OK` 早于首条 `T`（100 轮）** | 同一探针重复 100 轮，`stdout` 中 `BIND_OK` 的序号 **100/100** 小于该轮首条 `T` 的序号（比例写进报告，不得只报"通过"） | 出现 1 轮反序即失败（`--graph` 打开时必须复测） |
| **AC-3** | **迟到不绑定** | 轮结束后补发 `GBIND`：必得 `BIND_ERR{code:"late",phase:"decode"}`，且该行之后 `INFO steer_audit` 的 `units` 计数与 `cur().n_units` 不变 | 迟到行被下一轮静默采用（INV-B2 复发） |
| **AC-4** | **主状态哈希不变** | 相同 prompt 上：`applied` 轮与 `not_attempted` 轮的 `DONE` 的 `reused/fresh` 相同、`ckpt_count` 相同、`ss.live` 长度相同。**注**：引擎当前无 `state_digest` 导出（U-F 未闭合）→ 本项以代理量判定，报告须注明"未达 bit 级状态摘要" | 以"我对比过输出文本"代替状态比较 |
| **AC-5** | **关开关逐字节基线一致** | ①`STRATA_GBIND=OFF` 重新构建 → 同一探针 stdout 与 `strata-q36.pre-gbind.bak` 逐字节相同；②`STRATA_GBIND=ON` 但去掉 `--gbind` → 同样逐字节相同 | 未重建就声称"关闭"（开关是编译期的，必须重编） |
| **AC-6** | **`GENI` + `GBIND` 同轮** | `--vision --serve --gbind` 一轮含图的请求：`BIND_OK.applied=true`、`INFO steer_audit` 出现、图像行数与关闭 `--gbind` 时相同、`injected_layers > 0` | 图请求被静默降级成 identity 而未被记成 `not_attempted` |
| **AC-7** | **拒绝即 abort（无半生效）** | 构造必失败 body（如 `hidden` 错）：`BIND_ERR{code:"bind_rejected"}` + `DONE 0 … aborted` + 客户端可见 `T` 数为 **0** + `made=0` | 先出 1 个 `T` 再报错（AC14-d 失守） |
| **AC-8** | **INV-B1 无泄漏** | 连续 2 轮同进程：第二轮 `INFO steer_audit.request_id` ≠ 第一轮；第一轮结束后 `cur().enabled == false` | 第二轮静默继承上一轮 units |
| **AC-9** | **超时 identity release** | 不发 `GBIND`：`INFO bind_window state=timeout`、**无** `BIND_OK`、该轮仍正常出 `T` 与 `DONE`（`finish="length"`） | 超时被记成 `applied` |
| **AC-10** | **`BIND_OK` 写点唯一** | `grep -n 'BIND_OK' src/qwen35/q36_engine.cu` 的写入（`printf`/`serialize_bind_ok` 调用）点计数 = 1 | 出现"补写/回填"第二条路径（INV-B3） |

验收工具：`build/motivation_v2/q36_timing_probe.py`（既有 T1 探针，stdout 逐行打时间戳并全量留盘）扩展出 `GBIND` 发送与 `BIND_OK`/`INFO` 断言即可，不必新写一套。

---

## 12. 明确不做（本草案的边界）

1. 不改 `STEER` 的任何语义（继续 sticky；`STEER_OK` 文本不变）；
2. 不改 `DONE`/`T`/`PP`/`READY` 的字段与次序；
3. 不改 `poll_control()`（G7）；
4. 不做多槽（`--batch N>1`）的 per-slot bind（G6，v1 启动期互斥）；
5. 不新增引擎侧 `state_digest`（U-F；AC-4 用代理量）；
6. 不改 `public/`、不改任何 `.schema.json`、不改 `cx_serve/**`（那是 T9b 已完成的部分）；
7. **不 commit、不 apply**：本文件与 `gbind_q36.patch.draft` 只是草案。

---

## 13. 三段交接

### (1) 工程过程

1. 读 `contracts/design/t9_bind_ack.md` 全文（方案 A/B/C 对比、G1–G7、S1–S6、INV-B1/B2/B3、T9a a1–a8、AC14-a~e、红线、U-A~U-I）。
2. 读 `cx_serve/decision_runtime.py` 全文：确认 T9b 已落地的接口面（`DecisionRuntime` 五方法、`FirstTokenGate` 三态、`BIND_STATUSES`、`ENGINE_OWNED_ACK_FIELDS`、`T9A_REQUIRED_ENGINE_LINES` L93-100）→ 本草案的行格式必须与其**逐字兼容**。
3. 读 `engine_patch/STEER_PROTOCOL.md`：确认 `STEER` 行的既有契约（错误码 0-19 冻结、`serialize_steer_err/ok` 文本格式冻结、§10 集成点清单、`kMaxUnits=64`）。
4. 只读核对 `q36_engine.cu`（PIN `f73230db`）实际锚点：`SteerRun` L1691-1713、`steer_active` L1716、`steer_bind` L1837-1932、`steer_begin` L1935-1946、`steer_inject` L1952-2000、`steer_audit_line` L2004+、`steer_command` L5127-5144、`poll_control` L5147-5160、`request` L5407-5687（key 循环 L5431-5461、`t0` L5537、`E.process` L5541-5554、`prompt_ms` L5567、取消 L5568-5574、`for(;;)` L5627、`spec_step` L5646、`process(&one)` L5666、`audit` L5673、`DONE` L5674）、`run` L5689-5740（`STEER` 分支 L5729）、`serve` L5743-5746、CLI `--steer-vectors` L5809、COLD `steer_load` L5995、`--steer-json` 的 `steer_bind` L6021、`serve(E)` L6078。
5. 只读核对 `steer_protocol.h/.cpp`：错误码枚举 L59-79、`SteerRequest` L92-110、`kLayerMax=39`/`kMaxUnits=64`/`sizeof(SteerUnit)==64`（`static_assert` L41）、`parse_steer_line` L716-746（keyword 锁死 `"STEER"`）、`serialize_steer_err/ok` L901-921。
6. 只读核对 `cmake/strata_gpu_engine.cmake` L576-604（`strata_qwen35` 的源列表已在 STEER 补丁中扩展、CX-S include 注入方式、`option()` 惯例 L130）。
7. 产出本文件与 `gbind_q36.patch.draft`（unified diff 草案 + 伪代码块标注）。

### (2) 交接状态

| 项 | 状态 | 说明 |
|---|---|---|
| 协议行格式（`GBIND`/`BIND_OK`/`BIND_ERR`/两条 `INFO`/`GEN request_id=`） | `已闭合` | §2 逐字段给表；与 `T9A_REQUIRED_ENGINE_LINES`（`decision_runtime.py` L93-100）逐条对应 |
| 引擎侧改动点（M1–M16） | `已闭合` | 每处给文件/函数/行号/插入内容/理由；行号取自 PIN `f73230db` 的只读阅读 |
| `t2/t4/t5` 埋点与同一时钟 | `已闭合` | §3.1；三条硬约束可直接转成测试断言 |
| 设计修正 D-1（等待上界） | `已闭合`（**待人类确认**） | §3.2：修掉 §2.1 "deadline 在行内却要先知道 deadline"的循环依赖；对外协议不变 |
| 双缓冲 / 换指针 | `已闭合` | §4：冷热拆分、热态 ≈ 4.7 KiB、swap 时机与顺序（先 swap 后 ack） |
| 单活动锁语义 | `已闭合` | §5：四态 + 五条细则（含"绝不进 `poll_control`"） |
| 超时 identity / 拒绝 abort | `已闭合` | §6：六种情形逐条给写出行与依据 |
| 编译开关 `--gbind` 双闸门 | `已闭合` | §8：编译期 OFF 默认 + 运行期 `--gbind`；关闭时逐字节基线 |
| 回归风险 | `已闭合` | §9：MTP verify / batch>1 / GENI / `fresh==0` / TTFT / 6 条次要项，每条给判据 |
| T9c 验收清单 | `已闭合` | §11：10 项（AC-1~AC-10），含任务点名的 6 项 |
| 人类授权与回退 | `已闭合` | §10：授权前置 5 条 + 回退三条腿 |
| 补丁草案可编译性 | **`当前不可判定`** | 草案**未编译、未测试**；机械改名点（`steer.cur()`）已列出但未逐行给出 hunk（`gbind_q36.patch.draft` Part 5 有清单） |
| U-F（`state_digest`） | `未闭合` | AC-4 只能以代理量判定（`reused/fresh`、`ss.live` 长度、`ckpt_count`） |
| U-B（多槽语义） | `已闭合`（本草案裁决：v1 启动期互斥） | 与 `t9_bind_ack.md` §6 U-B"v1 必须显式排除"一致 |
| GN-004 | `未发起` | 当前为 subagent 上下文，**无法拉起 GN-004**；请主线程对本产出执行 GN-004 独立审查或人工替代审查并留痕 |

### (3) 最终结果

- **产出物**：`c:\CX-S\engine_patch\GBIND_DESIGN.md`（本文件）、`c:\CX-S\engine_patch\gbind_q36.patch.draft`（草案，未 apply）。
- **未改动**：`vendor/**`（一字未改）、`cx_serve/**`、`cx_steer/**`、`cx_calib/**`、`public/**`、任何 `.schema.json`、任何二进制。
- **核心结论**：
  1. `GBIND` 是**纯加法**协议（新增 1 条下行 + 2 条上行 + 2 条 `INFO` + `GEN` 一个 key），`STEER`/`DONE`/`T`/`PP` 全部不动；
  2. 安全性来自 S1（prefill 不注入）→ 数值等价，本改动只提升**证据可验证性**与**状态写入原子性**；
  3. `t4<t5` 由构造保证且由引擎**同一** `steady_clock` 证明（`BIND_OK.t4_ms` vs `INFO decode_start.t5_ms`）；
  4. `on_fail` 必须由引擎决定：超时 = identity release、拒绝 = abort，不给客户端选择权；
  5. 与 §2.1 的差异只有一条 **D-1**（等待上界改为引擎配置），对外线格式不变。
- **未闭合 / 阻断提示**：草案未编译（`当前不可判定`）；`U-F` 无 `state_digest`；**vendor 受保护，apply 前必须人类显式授权**；
  本文件为 subagent 产出，GN-004 未执行，交付人类前应由主线程补 GN-004 或人工替代审查并留痕。
