# `STEER` 行协议 v1 + 引擎侧注入核（补丁清单）

对应文档：`独立推理服务_Strata双引擎_工程实现文档_v4.0.md` §7（STEER 协议）、§8（引擎改造清单）、§9（数值契约）。
本补丁只交付**协议解析器 + 注入核 + GPU 单测 + 本清单**，**不修改 serve 循环本体**（`q4_serve()` / `Serve::request()` /
`Serve::run()` 的请求、prefill、decode、DONE 语义一律不动）——下一步集成只允许插入“一行分支 + 一次调用”。

新增源码（全部在 `vendor/strata/engine/src/steer/`，vendor 下其余文件零改动）：

| 文件 | 内容 |
|---|---|
| `engine/src/steer/steer_protocol.h` | `SteerUnit` POD（= `cx_steer::InjectUnitPOD<4>`）、`SteerRequest`、`ParseResult`、错误码、`SteerAuditSlot`（8B）、审计汇总结构、`steer_apply_layer_launch()` 声明 |
| `engine/src/steer/steer_protocol.cpp` | 最小严格 JSON 解析器 + 全字段校验 + `STEER_OK` / `STEER_ERR` 序列化 + `aggregate_audit()` |
| `engine/src/steer/steer_apply.cu` | `template <int MAX_STREAMS> __global__ void steer_apply_layer_kernel(...)`（Step 4–9）与 host 包装 |
| `engine/src/steer/steer_protocol_test.cpp` | 协议单测（106 项检查，纯 host） |
| `engine/src/steer/steer_apply_test.cu` | GPU 单测 + `tests/fixtures/steer_apply_golden.json` 生成器 |

---

## 1. 控制行与响应行

```
stdin :  STEER {"v":1,"request_id":88421,"enabled":true,"n_streams":4,"hidden":2048,
                "epsilon":[0.05,0.05],"units":[…],"omega_tilde_layer":[…],"tau_layer":[…],
                "audit":{"enabled":true,"max_units":64,"max_tokens":4096}}
stdout:  STEER_OK {"request_id":88421,"units":1,"loaded_dirs":1}
         STEER_ERR {"code":17,"message":"tau_layer[0]: must be finite and >= 0"}
```

- `STEER_ERR` **不打断会话**：服务侧按恒等继续，该轮 `degraded=true`（§7.3）。
- 位置：`STEER` 是独立控制行，**不进** `GEN` 的 `key=value` 白名单（`q4_serve.hpp:178-181` 对未知 key 直接 `ERR`）。
- 时序：`GEN` 之前发；`enabled=false` 只写开关（显式清除 sticky），不写 units。

## 2. 顶层字段（v1）

| 字段 | 类型 | 必填 | 取值 / 校验 | 说明 |
|---|---|---|---|---|
| `v` | int | ✅ | `== 1` | 版本；≠1 → `code=3` |
| `request_id` | int ≥ 0 | ✅ | `< 2^63` | 绑定 `GEN`/`DONE` 的请求号 |
| `enabled` | bool | ✅ | — | **唯一权威开关**；`false` → kernel 不启动 |
| `n_streams` | int | ✅ | `∈ {1,4}` | qwen3.6 = 1、qwen4 = 4（模板容量 4） |
| `hidden` | int | ✅ | `∈ [1, 65536]` | 与引擎 `n_embd` / `hc` 一致 |
| `epsilon` | float[2] | ✅ | 两项、均 > 0 且有限 | `[0]=GDN / [1]=QSA`；**首版 kernel 固定取 `[0]`** |
| `units` | object[] | ✅ | `≤ 64`；`enabled=true` 时非空 | 本请求注入单元 |
| `omega_tilde_layer` | float[][] | ❌ | 行宽 = `n_streams`，逐项 ≥ 0，行和 ≈ 1（容差 1e-4） | 缺省 → 引擎 COLD 固定表 |
| `tau_layer` | float[] | ❌ | 逐项 ≥ 0 且有限 | 缺省 → 引擎 COLD 固定表；`τ=0` 合法（正 q 仍 capping） |
| `audit` | object | ❌ | 见下 | 缺省 = 不采集 |

`omega_tilde_layer` 与 `tau_layer` 同时出现时行数必须一致（否则 `code=17`）。

## 3. `units[]` 字段

| 字段 | 类型 | 必填 | 取值 / 校验 | 用途 |
|---|---|---|---|---|
| `layer` | int | ✅ | `[1, 39]` | 全局 layer 索引（layer 0 无方向） |
| `dir_slot` | int | ✅ | `[0, 16)` | 方向表槽位 → `v̂_j` |
| `layer_group` | int | ✅ | `{0,1}` | 0=GDN / 1=QSA（`epsilon` 组；首版不参与计算，仅审计） |
| `alpha_abs` | float | ✅ | 有限 | `= κ·α_norm·‖h̄‖` |
| `g` | float | ✅ | 有限 | `= 1+κ(g_raw−1)`（primary）/ `1/g_a`（derived） |
| `g_raw` | float \| null | ❌ | 有限，或 `null` | derived 单元填 `null` → 存 NaN 哨兵，kernel 永不读 |
| `p_bar` | float | ✅ | 有限 | 该层该方向标定均值 |
| `inv_sigma` | float | ✅ | > 0 且有限 | Step 4 的 `p̄ ∓ 3/inv_sigma` |
| `clamp_lo` | float | ✅ | 可 −INF，禁 NaN | Step 6 下界 |
| `clamp_hi` | float | ✅ | 可 +INF，禁 NaN | Step 6 上界 |
| `write_weight` | float[] | ✅ | **长度 = `n_streams`**，逐项 ≥ 0，Σ ≈ 1（容差 1e-4，不重归一） | Step 7 的 `ω̃_{j,s}`；路径 B 降级时兼作 `ω_s` |
| `unit_role` | int | ✅ | `{0,1}` | 0=primary / 1=derived_opposite（仅审计） |
| `flags` | int | ❌ | `⊆ {bit0,bit1}` | bit0=one_sided_clamp（kernel 不读）/ bit1=path_b（kernel 读） |
| `pair_mode` | int | ❌ | `{0,1}` | 0=bipolar（`opp=-1`）/ 1=independent（`opp∈[0,n)` 且 ≠ 自身） |
| `opp_unit_index` | int | ❌ | `[-1, 63]` | 仅审计 |

`clamp_lo = −INF` 且 `clamp_hi = +INF`（`none` 档）**非法**：`code=12`（两侧都无界时 clamp 失去全部语义）。

## 4. `audit` 块

| 字段 | 类型 | 取值 | 说明 |
|---|---|---|---|
| `enabled` | bool | — | 缺省 `false` |
| `max_units` | int | `[1, 64]`（enabled 时） | 审计缓冲 unit 维（= `kMaxUnits` 槽宽） |
| `max_tokens` | int | ≥ 0 | 审计缓冲 token 容量 |

## 5. 错误码表（v1 冻结，只许追加）

| code | 名称 | 触发条件 |
|---|---|---|
| 0 | `ok` | 成功（`STEER_OK`） |
| 1 | `not_steer_line` | 不是 `STEER ` 前缀（调用方应改交给 `GEN`/`BGEN` 解析） |
| 2 | `bad_json` | JSON 语法错 / 顶层非对象 / 缺必填字段 / 字段类型错 |
| 3 | `version` | `v ≠ 1` |
| 4 | `n_streams` | `n_streams ∉ {1,4}` |
| 5 | `hidden` | `hidden ∉ [1,65536]` |
| 6 | `epsilon` | 不是两项 / 任一项 ≤ 0 或非有限 |
| 7 | `units` | 非数组 / 长度 > 64 / `enabled=true` 但为空 |
| 8 | `layer` | `layer ∉ [1,39]` |
| 9 | `dir_slot` | `dir_slot ∉ [0,16)` |
| 10 | `layer_group` | `layer_group ∉ {0,1}` |
| 11 | `unit_value` | `alpha_abs`/`g`/`g_raw`/`p_bar` 非有限；`inv_sigma ≤ 0` 或非有限 |
| 12 | `clamp_side` | `clamp_lo`/`clamp_hi` 为 NaN，或两侧同为 ±INF |
| 13 | `write_weight` | 长度 ≠ `n_streams` / 有负值 / Σ 偏离 1 超容差 |
| 14 | `unit_role` | `unit_role ∉ {0,1}` |
| 15 | `flags` | 出现 bit0/bit1 以外的位 |
| 16 | `pair` | `pair_mode ∉ {0,1}`；`opp_unit_index` 越界或与 `pair_mode` 不一致 |
| 17 | `tau` | `tau_layer` 任一项 < 0 / 非有限；或与 `omega_tilde_layer` 行数不一致 |
| 18 | `omega` | 行宽 ≠ `n_streams` / 有负值 / 行和偏离 1 超容差 / 行数 > 40 |
| 19 | `audit` | `max_units ∉ (0,64]`、`max_tokens < 0`、类型错 |

## 6. 审计回传字段（`DONE` 汇总，§9）

kernel 每 token 每 unit 写 **8B**：`float p_pre` + `unsigned char hit_lo` + `unsigned char hit_hi` + 2B pad
（`SteerAuditSlot`，`static_assert(sizeof == 8)`）。`p_tgt` **不落槽**：post-write 用
`clamp_step(p_pre, clamp_lo, clamp_hi)` 重算。

`aggregate_audit(units, n_units, slots, n_tokens, max_units, max_tokens)` 产出：

| 字段 | 定义 |
|---|---|
| `clamp_hit_neg` | `neg_finite` 档（`clamp_lo` 有限、`clamp_hi=+INF`）`hit_lo` 计数 |
| `clamp_hit_pos` | `pos_finite` 档（`clamp_lo=−INF`、`clamp_hi` 有限）`hit_hi` 计数 |
| `clamp_hit_both` | `both` 档 `hit_lo ∨ hit_hi` 计数 |
| `clamp_hit_sat` | 两侧合计，**恒等式** `sat ≡ neg + pos + both` |
| `clamp_hit_pos_upper` | 上侧饱和，**恒等式** `pos_upper ≡ pos + #{both 档 hit_hi}` |
| `audit_truncated` | 写入量 > 容量 |
| `audit_overflow_tokens` | `max(0, n_tokens − max_tokens)`，**不静默截断** |
| `identity_ok` / `message` | 两条恒等式是否成立；失败时给出具体数值 |

`clamp_side` 由 `clamp_lo`/`clamp_hi` 的有限性派生（`clamp_side_of()`），与 `cx_steer.audit.derive_clamp_side` 同口径；
单元若落到 `none` 档，`aggregate_audit()` 直接失败而不是“少算一类”。

## 7. 数值口径（本补丁的测试口径，写清楚“bits 还是容差”）

| 量 | 口径 | 理由 |
|---|---|---|
| 审计槽 `p_pre` / `hit_lo` / `hit_hi` | **逐 bit 相等** | 全部来自 `compose_step()`，是单一 header 的位级镜像 |
| `ΔH`（`r_out`）、`s`、`λ`、`δ` | **abs ≤ 1e-5** | 设备侧是 block 归约（树形求和），host/Python 是顺序求和，舍入顺序不同；不要求 bit 相等 |
| `STEER_ERR` / `STEER_OK` 文本 | 字符串**完全相等** | 协议线格式冻结 |

对应测试：`steer_apply_test.cu`（device vs host）+ `tests/test_engine_patch.py::test_golden_matches_python_mirror`
（Python `cx_steer.scalar.compose_step` + float32 循环 vs golden）。`tests/fixtures/steer_apply_golden.json`
存的是输入残差 `r_in` 与写回后的 `r_out = r_in + ΔH_final`（ΔH 即二者之差），外加 `s` / `δ` / `λ` 与审计槽。

合成样本（`T=8, D=64, U=3`，5 个 case）刻意覆盖每条分支：`n_streams ∈ {1,4}`、`τ = 0` 与 `τ = 0.04`（后者在
`s4_tau_pos` 里出现部分 capping、在 `s1_tau_pos` 里被完全抑制，δ ≡ 0）、`g = 1` 单元、`clamp_hi = +INF` 与
`clamp_lo = −INF` 的单侧钳位（每个 case 24 个审计槽里 14 个命中，含 `p_pre = 0.599` 对 `clamp_hi = 0.60` 的擦边不命中），
以及 `s4_cap_lambda`（ω 单流独大 `[0.97,0.01,0.01,0.01]`）把 `λ` 压到 0.62–0.81，覆盖 A10 的收尾投影。

## 8. 固定 GPU 表（COLD 期一次分配，逐层切片传入）

| 表 | 形状 | 内容 | 约束 |
|---|---|---|---|
| 方向表 | `[num_layers][16][hidden]` | `direction.<slot>.<l>`（`dir_slot ≤ 15`） | layer 0 / 空槽整行置 0；kernel 只读 `dir_slot` 指向的行 |
| Assistant Axis | `[num_layers][hidden]` | `assistant_axis.<l>`（独立 key，**不进 slot**） | layer 0 行置零、kernel 不读 |
| ω̃ | `[num_layers][n_streams]` | `ω̃_{ℓ,s}`，Σ_s ≡ 1 | 无 unit 的层填 uniform 哨兵 |
| τ | `[num_layers]` | `τ_ℓ = max(0, p99(Q_ℓ))` | ≥ 0 且有限 |

launcher 按**全局 layer 直接索引**，不做 `layer_local` 偏移（`first_layer` 与卡边界无关）。首次上表后不再重分配；
每请求只搬 units（≤ 64 × 64B = 4 KiB）与标量。

`p_dev`（首版）：`[tokens][max_units]` 冻结输入投影，由 host 计算后传入，用于把 kernel 与 read gate 解耦；
`tests/fixtures/steer_apply_golden.json` 即以此为输入。集成阶段的后续动作是把它换成引擎 fused read 的
`⟨h_agg, v̂_j⟩` / 逐流 `ω_s⟨h_s, v̂_j⟩` 两条路径（对应 `cuda/steer_apply.cu` Step 2/3）。

## 9. 恒等与降级规则

| 场景 | 行为 |
|---|---|
| `enabled=false` / `units=[]` | launcher 直接返回 0，kernel 不启动 → 与未改造引擎逐 bit 一致 |
| 方向缺失 / `tau` 非法 / units > `max_units` | `STEER_ERR` → 服务侧恒等 + `degraded=true`，对话继续 |
| 审计缓冲溢出 | `audit_truncated=true` + `audit_overflow_tokens`，该轮不进 A9/A10 样本 |
| 本层 `n_units == 0` | 该层 Step 7/8 不执行（kernel 不启动），`ω̃` 行不被读取 |
| `‖ΔH_pre‖_F = 0` | `s = 1`（未缩放），后续 `δ`/`λ` 照常计算 |
| `‖Y‖_F = 0` | `λ = 1` → `‖ΔH_final‖_F = 0 ≤ ε‖H‖_F`（A10 不发生退化） |

## 10. 集成调用点清单（文件 + 函数 + 行号区间，vendor PIN `f73230d`）

> 行号来自 `vendor/strata` 当前 PIN（`PIN.json` 的 `commit = f73230dbdb1834a02c9aca7eb00b7eb1f5c150a0`，2026-12-04）。
> `engine_patch/apply.ps1` 每次运行都会按锚点重新计算并打印统一 diff 位置，行号漂移时以脚本输出为准。
> **本节列出的“插入点”都不改动既有语句。**

| # | 文件 | 函数（行号） | 插入内容 | 备注 |
|---|---|---|---|---|
| 1 | `engine/src/q4lite/q4_serve.hpp` | `serve_detail::LineInput::start()`（92–110） | 无需改动 | 该线程只吞 `STOP`/`QUIT`，其余行入队；`STEER` 天然会被派发到主循环 |
| 2 | 同上 | `serve_detail::parse_gen()`（135–197，未知 key 拒绝在 178–181） | 无需改动 | `STEER` 不是 `GEN` 的 key，不触碰白名单 |
| 3 | 同上 | `q4lite::q4_serve()`（263–417） | 在 285 行（`GenReq q;` 之前）插入：`if (line.rfind("STEER ", 0) == 0) { steer_handle_line(line); continue; }` | `steer_handle_line()` 内部：`parse_steer_line()` → `proto(serialize_steer_err/ok)` → 拷 units 到固定 GPU 地址 |
| 4 | 同上 | 同上（337 prefill / 365–408 decode） | 每层注入点前加一次 `steer_apply_layer_launch(...)` | 注入点见 #6 |
| 5 | 同上 | 同上（413–414 `DONE`） | `DONE` 之后追加一行 `STEER_AUDIT {…}`（或把字段并入 `STAT`） | 字段 = §6；不改 `DONE` 本身的字段次序 |
| 6 | `engine/src/core/layer.cpp` | `block_layer_post()`（1642–1666），cvec 调用点（1649–1661） | 在 `cvec_apply(...)`（1653 / 1656 / 1659）之后、`st_end(layer,6,…)` 之前插入 `strata::steer::steer_apply_layer_launch(...)`，`R` 用同一个 `bb.R`，`r_ld = g.hc * g.n_embd`、`n_streams = g.hc` | 复用 cvec 的“FFN 写回后、hc combine 后”位置；原 `cvec_apply()` 路径保留（`--cvec-mode add\|project` 兼容） |
| 7 | `engine/src/kernels/cuda/cvec.cu` | `cvec_kernel`（46–95）/ `cvec_apply()`（162–172） | 只作为布局与多卡表复制的模板参考，不改 | `R + t*r_ld + c*n`、`r_ld = hc*n_embd` 即 `[T][S][D]` 堆叠口径 |
| 8 | `engine/src/qwen35/q36_engine.cu` | `Serve::run()`（5281–5329；派发 5316–5326，`GEN` 分支在 5321） | 在 5321 之前插入 `STEER` 分支（同 #3） | 行读取线程 5286–5299 同样无需改动 |
| 9 | 同上 | `Serve::request()`（5004–5280） | 请求开始时按 `request_id` 绑定当前 steer 状态（`steer_bind(request_id)`） | 不改 prefill/decode 结构 |
| 10 | 同上 | `Engine::layer()`（2711–3022） | 残差写回在 `moe_end(...)`（3021）内融合；注入调用插在 `moe_end` 之后、`head_rows`/下一层之前，`x` 视为 `[T][1][n_embd]`（q36 `n_streams=1`） | 需要把 `x` 的 `[T][N]` 视作 `S=1` 的堆叠，`r_ld = N` |
| 11 | 同上 | `DONE` 三处（5164 / 5196 / 5266）/ `READY`（5284） | `DONE` 后追加审计汇总行；`READY` 不动 | 覆盖率：正常 / 取消 / 批量路径都要能回传 |
| 12 | `engine/src/q4lite/CMakeLists.txt` | `q4lite_core` 源列表（56–68）；`q4lite_gpu` 源列表（101–108） | 前者加 `${engine_root}/src/steer/steer_protocol.cpp`（放在 64 行 `ple_reader.cpp` 之后）；后者加 `${engine_root}/src/steer/steer_apply.cu`（放在 108 行 `q4_elastic.cu` 行之前） | 两个 target 都要加 `include` 目录：`${engine_root}/include` 已有，另需 CX-S 的 `include/`（`cx_steer/scalar_step.hpp`） |
| 13 | `engine/cmake/strata_gpu_engine.cmake` | `strata_kernels` 源列表（54–97，`cvec.cu` 在 91）；`strata_qwen35`（577） | 91 行后加 `src/steer/steer_apply.cu`；`strata_kernels` 再加 `src/steer/steer_protocol.cpp`（host 源，可在同一 target） | 并给 `strata_kernels` / `strata_qwen35` 补 CX-S `include` 的 `target_include_directories` |

**禁止**：修改 native router / 专家计算 / QSA KV 写入侧；注入只作用于残差流写回。serve 循环的请求结构与 `DONE`
字段次序不得变化。

## 11. 构建（本补丁的独立编译命令）

```sh
# 协议单测（纯 host，nvcc 不变）
/usr/local/cuda/bin/nvcc -O3 -std=c++17 -fmad=false -prec-div=true -prec-sqrt=true -ftz=false -lineinfo \
  -I/mnt/c/CX-S/include -I/mnt/c/CX-S/include/cx_steer -arch=native \
  -o build/engine_patch/steer_protocol_test \
  vendor/strata/engine/src/steer/steer_protocol.cpp vendor/strata/engine/src/steer/steer_protocol_test.cpp

# 注入核 GPU 单测
/usr/local/cuda/bin/nvcc -O3 -std=c++17 -fmad=false -prec-div=true -prec-sqrt=true -ftz=false -lineinfo \
  -I/mnt/c/CX-S/include -I/mnt/c/CX-S/include/cx_steer -arch=native \
  -o build/engine_patch/steer_apply_test \
  vendor/strata/engine/src/steer/steer_apply.cu vendor/strata/engine/src/steer/steer_apply_test.cu

./build/engine_patch/steer_protocol_test   # STEER_PROTOCOL_TEST_PASS n=106
./build/engine_patch/steer_apply_test      # STEER_APPLY_TEST_PASS n_cases=5 …
```

`--use_fast_math` / `-ffast-math` 一律禁止（fast-math 假设无 INF/NaN，会把 `p_pre > +INF` 与 `hit_*` 判定优化掉，
直接破坏单侧钳位与 bit 级对拍）；FMA 收缩由 `-fmad=false` 关闭。

> 第二阶段（§13 / §14）之后 `steer_apply_test` 的用例数从 5 变成 7（见 §14.4）。

## 12. 新增文件清单（`apply.ps1` 生成 / 刷新）

<!-- STEER-PATCH-MANIFEST BEGIN -->

本补丁新增 13 个文件（由 `engine_patch/apply.ps1` 生成；重复运行只替换本块，不追加、不累积）：

| 文件 | 字节 | SHA256 前 12 位 |
|---|---|---|
| `vendor/strata/engine/src/steer/steer_protocol.h` | 13058 | `f9a8cd8f625f` |
| `vendor/strata/engine/src/steer/steer_protocol.cpp` | 34780 | `0989c18a9dcc` |
| `vendor/strata/engine/src/steer/steer_protocol_test.cpp` | 21063 | `79bd0321913e` |
| `vendor/strata/engine/src/steer/steer_apply.cu` | 27993 | `6c08f848a706` |
| `vendor/strata/engine/src/steer/steer_apply_test.cu` | 28060 | `5b281e3c1663` |
| `vendor/strata/engine/src/steer/steer_tables.h` | 7382 | `f5cec8e202dd` |
| `vendor/strata/engine/src/steer/steer_tables.cpp` | 40418 | `76c556e81eb7` |
| `vendor/strata/engine/src/steer/steer_tables_test.cpp` | 19710 | `c7433b104b0d` |
| `engine_patch/apply.ps1` | 16075 | `7c853aee676d` |
| `engine_patch/engine_vendor.diff` | 85300 | `d1b61f2ac6ec` |
| `tests/test_engine_patch.py` | 35587 | `ae42c9811ced` |
| `tests/test_q36_steer_integration.py` | 23803 | `ad7b3d65a21f` |
| `tests/test_q4lite_steer_integration.py` | 31016 | `592bb6afd62a` |

`engine_patch/STEER_PROTOCOL.md`（本文件）不列入表格：清单块写在它内部，自引用哈希会破坏幂等。

修改的既有文件（不入上表，diff 见 `engine_patch/engine_vendor.diff`）：

- `vendor/strata/engine/src/qwen35/q36_engine.cu`
- `vendor/strata/engine/cmake/strata_gpu_engine.cmake`
- `vendor/strata/engine/src/q4lite/q4_serve.hpp`
- `vendor/strata/engine/src/q4lite/q4_engine.hpp`
- `vendor/strata/engine/src/q4lite/q4_engine.cu`
- `vendor/strata/engine/src/q4lite/q4_main.cpp`
- `vendor/strata/engine/src/q4lite/CMakeLists.txt`

<!-- STEER-PATCH-MANIFEST END -->

## 13. 方向表加载（`steer_tables.h` / `steer_tables.cpp`）

COLD 期一次读入，之后每请求只搬 units（≤ 4 KiB）与标量。加载器是**纯 host**（除 `replicate_to_device()` /
`upload_omega_tau()` 的整表复制不碰 kernel），失败即“拒绝加载 steer 并降级恒等”，不进线上 `STEER_ERR`。

### 13.1 两种输入格式（`load()` 按文件头自动判定）

| 格式 | 判定 | 键 | 载体 |
|---|---|---|---|
| GGUF | 前 4 字节 = `GGUF` | `direction.<slot>.<l>`、`assistant_axis.<l>`，`l ∈ [1, num_layers)`，`slot ∈ [0, max_dirs)` | **F32 张量**（元素数 = `hidden`，mmap 直读）；metadata 里的 F32/F64 数组仅在长度 ≤ 1024 时可用 |
| JSON 兜底（`steer_vectors.json`） | 其余 | `{"hidden","num_layers","max_dirs","directions":{"<slot>":{"<layer>":[…]}},"assistant_axis":{"<layer>":[…]}}` | 文本 |

GGUF 侧**复用 vendor 自带的只读 reader** `strata/artifact/gguf_reader.hpp`（header-only、mmap、无 ggml 依赖，
`-I vendor/strata/engine/include` 即可，不新增第三方依赖、不复制解析代码）。复用的边界写清楚：

- 该 reader 的 `read_value()` 对长度 > 1024 的 metadata 数组**只保留前 64 项**，所以 `hidden = 2048` 的方向行
  **必须存成 F32 张量**；若文件把它存成 metadata 数组，`load()` 返回 `dims` 错误并说明“store directions as F32
  tensors”，不静默读 64 项。
- reader 只接受 GGUF v3、拒绝重复张量名；这些异常被转成本加载器的 `format` / `open` 错误码。
- 只接受 F32 方向张量（`type = 0`）；F16 / 量化类型直接报错，不做隐式转换（方向必须是标定时的原值）。

### 13.2 校验项（两种格式一致）

| 项 | 规则 | 错误码 |
|---|---|---|
| 头字段 | `hidden` / `num_layers` / `max_dirs` 必须与调用方期望一致；`max_dirs ∈ [1,16]` | 3 / 4 / 10 |
| 行宽 | 每行元素数 = `hidden` | 4 |
| layer | 只允许 `[0, num_layers)`；`direction` / `assistant_axis` 的 layer `1..num_layers-1` **必须齐全** | 5 / 6 |
| layer 0 | 无方向、无 axis：若文件给了 layer 0，则必须是**全零行** | 8 |
| 分量 | 逐项有限（NaN / ±INF 非法，**负值合法**——向量是有符号的） | 9 |
| axis 单位化 | `abs(‖â_ℓ‖ − 1) ≤ 1e-4`（`kAxisNormTol`，double 累加） | 7 |

失败后 `SteerTables` 归零（`hidden = 0`、表清空），因此调用方不需要再判“部分加载”的状态。

`directions` 里没有出现的 slot 是**空槽**：整列零行，`has_slot[slot] = 0`，kernel 读到的是 0 投影（等价于该
unit 的 `Δp_eff` 乘 0 方向），不会越界也不会读到上一层的残留行。

### 13.3 布局与逐层切片

CPU 与 device 都是同一份布局，每卡一份**完整全表**：

| 表 | CPU | device | 大小（hidden 2048 / 40 层 / 16 槽） |
|---|---|---|---|
| 方向 | `dirs[slot][layer][d]` | `[max_dirs][num_layers][hidden]` | 5.0 MiB |
| Assistant Axis | `axis[layer][d]` | `[num_layers][hidden]` | 320 KiB |
| ω̃ | 调用方持有 | `[num_layers][n_streams]` | 640 B（4 流） |
| τ | 调用方持有 | `[num_layers]` | 160 B |

逐层切片**不需要额外拷贝**：`device_layer_dirs(gpu, l) = dev_dirs + l*hidden`，行距
`device_dir_stride() = num_layers*hidden`，于是 kernel 的 `dir_table + slot*dir_stride + d` 正好命中
`dirs[slot][l][d]`（kernel 只读 `d ∈ [0, hidden)`）。这同时满足 §8“按全局 layer 直接索引、不做 `layer_local`
偏移”的要求。

### 13.4 上传 / 释放时序

```
COLD 期（一次）：
  SteerTables t;
  t.load(path, hidden=2048, num_layers=40, max_dirs=16, err);     // 失败 → 降级恒等，不再往下走
  t.replicate_to_device(devices = 2, err);                        // 每卡 cudaMalloc + cudaMemcpy（同步）
  t.upload_omega_tau(omega[40][S], S, tau[40], err);              // 逐行校验后上传
每请求：
  units（≤64×64B）+ epsilon 拷到固定 GPU 地址（本补丁不含此步，见 §10 #3）
每层：
  steer_apply_layer_launch / steer_apply_layer_launch_pathb(...,
      t.device_layer_dirs(gpu, layer), t.device_dir_stride(),
      t.device_axis(gpu) + layer*hidden, t.device_layer_omega(gpu, layer),
      *t.device_layer_tau(gpu, layer), ...)
进程退出 / 重建：
  t.free();                                                       // 幂等，可重复调用
```

- `replicate_to_device()` 先 `free()` 再分配（幂等）；`devices` 必须是可见卡数内的正整数，否则 `device` 错误。
- `upload_omega_tau()` 必须在 `replicate_to_device()` 之后（没有 device 副本 → `device` 错误）；重复调用会先释放
  旧的 ω̃ / τ 副本，`n_streams` 变化不会留下旧形状。校验：每行 ≥ 0 且 `|Σ−1| ≤ 1e-4`（`kOmegaRowSumTol`）、
  `τ ≥ 0` 且有限（`ω̃` 错误 / `τ` 错误）。
- `free()` 逐卡 `cudaSetDevice(g)` 后释放，全部指针置空、`replicas() == 0`。
- 设备指针只在对应卡的当前 device 上有效：调用 kernel 前记得 `cudaSetDevice(gpu)`。

### 13.5 与 §8 COLD 期固定 GPU 表的对应

| §8 表 | 本加载器 |
|---|---|
| 方向表 `[num_layers][16][hidden]`（`direction.<slot>.<l>`，layer 0 / 空槽整行置 0） | `dirs` + `device_layer_dirs()` 切片；layer 0 与空槽保持零行（加载期显式校验 layer 0） |
| Assistant Axis `[num_layers][hidden]`（独立 key，不进 slot） | `axis`；layer 0 零行、kernel 不读 |
| ω̃ `[num_layers][n_streams]`（Σ ≡ 1，无 unit 的层填 uniform 哨兵） | `upload_omega_tau()` 的 `omega` 入参；行和校验在 host 侧完成 |
| τ `[num_layers]`（`≥ 0` 且有限） | `upload_omega_tau()` 的 `tau` 入参 |

### 13.6 本阶段新增的编译 / 运行命令

```sh
# 方向表加载器单测（纯 host；多一个 vendor include，因为复用了 GGUF reader）
/usr/local/cuda/bin/nvcc -O3 -std=c++17 -fmad=false -prec-div=true -prec-sqrt=true -ftz=false -lineinfo \
  -I/mnt/c/CX-S/include -I/mnt/c/CX-S/include/cx_steer -I/mnt/c/CX-S/vendor/strata/engine/include -arch=native \
  -o build/engine_patch/steer_tables_test \
  vendor/strata/engine/src/steer/steer_tables.cpp vendor/strata/engine/src/steer/steer_tables_test.cpp

./build/engine_patch/steer_tables_test   # STEER_TABLES_TEST_PASS n=51
```

`steer_tables_test` 自己写一个最小 GGUF v3（F32 张量）来验证复用链路，另覆盖 JSON 的全部违约路径（缺 layer /
非单位 axis / 维度错 / NaN / ±INF / layer 0 非零 / 头字段不符 / 语法错 / 文件不存在）与 `ω̃`、`τ` 的上传校验；
没有可见 GPU 时只打印 `STEER_TABLES_TEST_SKIP_DEVICE` 并跳过上卡那几条。

---

## 14. 路径 B：kernel 内现算 `p_j`

### 14.1 公式与口径

路径 A 的 `p_j` 由 host 以冻结 `p_dev` 传入（解耦 read gate）。路径 B **不使用 read gate、也不需要 `p_dev`**，
在 kernel 内按 `cuda/steer_apply.cu` Step 3 的降级口径现算：

```
p_j = Σ_s ω_s · ⟨h_s, v̂_j⟩ / (1 + 1e-6)        ω_s = units[j].write_weight[s]
```

- 分母：`Σ_s ω_s ≡ 1`（`write_weight` 的契约），所以分母恒为 `1 + kPathBGuardDelta`，`δ = 1e-6` 只防零除；
- 每个 `⟨h_s, v̂_j⟩` 是一次 block 树形归约（`kSteerBlock = 256`），s 升序累加，乘与加分开（禁 FMA 收缩）；
- `p_j` 之后完全走 §9 的 Step 4-9，与路径 A 共用同一份 `steer_steps()`（整个文件只有一处 `compose_step()` 调用），
  所以“同一组 `p_j` → 同一组 bits”。

### 14.2 入口签名

```cpp
// steer_apply.cu（定义；声明在 steer_protocol.h 之外，因为该头文件不在本阶段的改动清单里）
int steer_apply_layer_launch_pathb(float* residual, long long tokens, int n_streams, int hidden,
                                   const SteerUnit* units, int n_units,
                                   const float* dir_table, int dir_stride,
                                   const float* assistant_axis, const float* omega_layer,
                                   float tau, const float epsilon_pair[kGroupCount],
                                   SteerAuditSlot* audit, long long audit_tokens,
                                   float* diag, std::string& err, void* stream = nullptr);

// 设备侧（一个 block 一个 token；shared = 2*kMaxUnits + kSteerBlock + 4 个 float）
template <int MAX_STREAMS>
__global__ void steer_apply_layer_kernel_pathb(float* R, long long T, int n_streams, int hidden,
                                              const cx_steer::InjectUnitPOD<MAX_STREAMS>* units, int n_units,
                                              const float* dir_table, int dir_stride, const float* assistant_axis,
                                              const float* omega_layer, float tau, float epsilon,
                                              SteerAuditSlot* audit, float* diag);
```

与原入口的差别只有 `p_dev` / `p_dev_stride` 两个参数消失；其余语义（`n_units == 0` 直接返回 0、审计容量不足
返回 `-1`、`tau ≥ 0`、`dir_stride ≥ hidden`）逐条保留。原 `steer_apply_layer_kernel` /
`steer_apply_layer_launch` **未删除、未改签名**，两条入口可并存（按层或按 `compat.projection_path` 选择）。

### 14.3 与 COLD 期固定 GPU 表的对应

| kernel 参数 | 来源 |
|---|---|
| `dir_table` / `dir_stride` | `t.device_layer_dirs(gpu, layer)` / `t.device_dir_stride()`（= `num_layers*hidden`） |
| `assistant_axis` | `t.device_axis(gpu) + layer*hidden` |
| `omega_layer` | `t.device_layer_omega(gpu, layer)`（`[n_streams]`，`Σ ≡ 1`） |
| `tau` | `*t.device_layer_tau(gpu, layer)` |
| `units[j].write_weight[s]` | 请求里的 `STEER` 行（`ω_s` 与 Step 7 的 `ω̃_{j,s}` 同源） |

### 14.4 数值口径与测试证据

| 量 | 口径 |
|---|---|
| 审计槽 `p_pre` / `hit_lo` / `hit_hi` | **逐 bit 相等**（路径 B 的 `p_pre` 依赖 `p_j`，而 `p_j` 依赖归约顺序：host/Python 复刻同一棵 256 线程归约树后仍然 bits_equal） |
| `ΔH`（`r_out`）、`s`、`λ`、`δ` | abs ≤ 1e-5（Step 8 的 block 归约 vs 顺序求和） |
| `p_pathb`（golden 里的输入投影） | 逐 bit（Python `_pathb_projection()` 必须先对上它，再进 `compose_step()`） |

`tests/fixtures/steer_apply_golden.json` 现在 7 个用例：路径 A 5 个（原样保留）+ 路径 B 2 个
（`s1_pathb_uniform`：`ω = [1.0]`、`τ = 0`；`s4_pathb_skew`：`ω = [0.97,0.01,0.01,0.01]`、`τ = 0.04`，`λ < 1`）。
每个用例带 `"path": "A" | "B"`；路径 A 导出 `p_dev`，路径 B 导出 `p_pathb`（`p_dev` 不导出，避免“悄悄回落到
冻结投影”）。实测：`STEER_APPLY_TEST_PASS n_cases=7 max_abs_diff=5.960e-08`。

Python 侧的镜像必须按 `kSteerBlock = 256` 复刻归约（`stride 128→1` 折半相加），**不能**写成
`sum(h*v)`：顺序求和的舍入与树形归约不同，`p_pre` 会差最后几位，审计槽就对不上。



