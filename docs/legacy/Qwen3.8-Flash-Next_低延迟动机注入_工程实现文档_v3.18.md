# Qwen3.8-Flash-Next 低延迟动机注入系统工程实现文档

| 项 | 值 |
|---|---|
| 版本 | **v3.18**（实现一致性定稿版，替代 v3.17 / v3.16 / v3.15 / v3.14 / v3.13 / v3.12 / v3.11 / v3.10 / v3.9 / v3.8 / v3.7 / v3.6 / v3.5 / v3.4 / v3.3 / v3.2 / v3.1 / v3.0） |
| 日期 | **2026-11-25**（与 v3.9 / v3.10 / v3.11 / v3.12 / v3.13 / v3.14 / v3.15 / v3.16 / v3.17 同日迭代，日期不虚增） |
| 上游基线 | `CX-O_动机向量注入_工程实现文档 v2.0`；`CX-O 技术文档`；本文 v3.0~v3.17 |
| 目标模型 | `Qwen/Qwen3.8-Flash-Next`（GGUF: Unsloth `UD-Q4_K_XL`） |
| 推理引擎 | Strata 0.1.4x（`cvec-hooks` 分支 / 含 experimental-speed-projection 构建特性） |
| 硬件基线 | 2 × RTX 2080 Ti 22G 魔改（Turing sm_75）、**256 GB DDR4 RECC**、无 NVLink |
| 硬约束 | **TTFT p50 ≤ 45ms / p95 ≤ 60ms**，新增上下文个位数 token，前缀复用；权重全常驻 RAM |
| 状态 | P0 可开工；P1/P2 需通过 §12 门禁 |

---

## 0. 定位与范围

定义：在 256GB 全常驻的两卡 Turing 机器上，把「动机 → 主 LLM 内部激活」做到 60ms 内出首包，同时保留 MoE 专家预测研究所需的全部可观测性。

覆盖：全 RAM 内存账本与启动契约、常驻会话状态机、4 分支门控残差上的注入算子与 kernel 执行契约、双预取器与 decider 时序、双 state 与三档一致性、离线标定、配置/HTTP/审计/验收/路线。

不覆盖：CXO-Tuner 权重微调、梦境叙事生成、集群一致性协议、vLLM 路线、**多 agent 并发 session（列 v4，§3.5 已拍板）**。

> **引用约定**：全文凡出现 `v2.0 §N`、`v2.0 §N.M`，一律指**上游文档** `CX-O_动机向量注入_工程实现文档 v2.0` 的对应章节，不是本文章节。本文自身章节一律写 `§N` 不带前缀。

术语沿用 v2.0，新增：`hc`（hyper-connection 分支）、`S_gdn`、`PLE`、`doorbell`、`generation_only`、`InjectUnit`、`IdRegistry`、`state_epoch`、`SteerCompiler`、`SteerAdapter`、`unit_role`、`group_resolved`、`clamp_side`、`d_neg` / `d_pos`、`clamp_hit_neg` / `clamp_hit_pos` / `clamp_hit_both` / `clamp_hit_sat` / `clamp_hit_pos_upper`、`p_pre`（钳位前目标绝对投影）/ **`replay_p_pre_abs_dev`**（A9b 专用回放射布量，线上不产）、`probe_set` / `probe_activations` / `replay_p_pre` / `replay_ref` / `unit_key`、`steer_replay`（离线标量回放器，§9.6）/ `probe_dump`（P1 标定期快照产出工具）、**`clamp_step()`（§5.5.1 kernel 经 `compose_step()` / 线上 post-write / 回放器共用钳位核，3 参） / `compose_step()`（§5.5.1 **kernel + 回放器共用**合成核，7 参；线上 post-write 不调）**、`ΔH_pre` / `H` / `A` / `X` / `Y` / **`ΔH_final`**（§5.2 **ℝ^{4×2560} 堆叠矩阵**，非单向量）、**`â_ℓ`（全局 Assistant Axis：per-layer 单位轴 `assistant_axis.<l>`，层级、与 unit 无关，区别于各 unit 的 steer 方向 `v̂_j`）/ `A ∈ ℝ^{4×2560}`（行 s = `â_ℓ`，广播）/ `τ`（Assistant Axis capping 阈值，per-group 标定 → CPU 编译期按每层 group 填进 `tau_layer[num_layers]`，kernel 按 `apply` 的 `layer` 索引）**、`ω̃_{unit,s}`（每 unit write gate）/ **`ω̃_s`（层级 write gate，`omega_tilde_layer[l][4]` CPU 下发）** / **`U_ℓ`（本层 unit 数，整数）** / **Step 8 三张固定地址表 `assistant_axis` / `omega_tilde_layer` / `tau_layer`（均为 `[num_layers]=48` 全索引、CPU 侧权威全表副本随 `replicate_to_devices` 每卡各放一份完整全表副本，kernel 用全局 `layer` 直接索引、无 `layer_local` 偏移）** / **`U_ℓ=0` 空行**（含 `layer 0`，不挂 unit 的层；`omega_tilde_layer` 固定填 uniform `{1/4,…}` 哨兵、`assistant_axis` 固定填全零行，kernel 永不读，§5.5 Step 5）/ **`tau_gdn` / `tau_qsa`**（`calib.json` 的 per-group capping 阈值，`= max(0, p99(q))`，非负有限，§9.5 #7）/ **`omega_tilde_layer_sha256`**（本轮层级 gate `[48][4]` 全表哈希，含 uniform 空行，审计追溯，§10.5 / §11）/ **`tau_calib_meta`**（τ 标定元信息：group 分桶 / `g_a` 三档覆盖 / 样本量 / 分位数 / `max(0,·)` 结果 / `triggerable` 标记，落 `calib.json`，§9.1 / §9.5 #7）/ **`tau_calib_meta_sha256`**（= sha256(规范化序列化 `tau_calib_meta`)，**第 4 项输入进 `assistant_axis_sha256`**、并落 `audit_logs.jsonl`；meta 变更 → 换哈希 → 全量重标，§9.3 / §10.5）/ **`triggerable=false`**（**仅表 `p99(Q_g)≤0`、故 `τ_g=0`、标定样本高分位非正**；**不是「capping 不触发」**——τ=0 时 `δ=max(s·q,0)` 对任何 `q>0` 仍触发，kernel 无该开关，§9.5 #7 / §13）、`s(l,t)`（首次 ε 缩放比）/ `δ`（单一全局轴总投影 capping 量）/ `λ`（收尾 ε 投影比）、`epsilon_scale_factor` / `epsilon_scale_triggered_count` / `eps_min_bits` / `eps_trigger_count`、`Δh_pre` / `Δh_final`、`audit_truncated` / `audit_overflow_tokens`。术语消歧见 §10.4。

---

## 0.1 两项拍板（ACCEPTED，v3.2 已定，v3.7 补完整性，未改结论）

### 拍板 A：bipolar **保留 `g_a` 增益**

| 项 | 定稿 |
|---|---|
| 结论 | **保留**。bipolar 单轴单元 `g = κ 收缩后的 g_a`，**不人为置 1**（`κ→0` 时按公式自然等于 1，与「唯一恒等基线」一致，不是冲突） |
| 抑制承担者 | `g_a≠1` 时 `flags.bit0=1` 的单侧 `p_clamp`（边界由 §5.5 Step 3 编译期下发）承担抑制，**不是取消增益**；`g_a=1` 时无方向性抑制需求，退化 `bit0=0` 双侧有限 |
| **`g_a=1` 档必须分两支（不得混称恒等）** | ① **`g_raw_a=1` 且 `κ>0`** → `g_a=1` 但 **`α_abs≠0`** → `Δp=α_abs≠0` → **仅 gain 侧恒等，add 侧仍生效，注入不恒等**；② **`κ→0`（任意 `g_raw_a`）** → `g_a=1` **且** `α_abs=0` → `Δp=0` → `Δp_eff=0` → **注入整体恒等**。两支同属 `clamp_side=both` / `bit0=0`，均不进 A9/A9b 判据 |
| 附带修正 | v3.1 的 `(g_a − 1/g_a)Δp` 数学错误，正确为 `g_a + 1/g_a − 2`（`g=2` 得 0.5 欠冲；`g=0.5` 得 +0.5 符号翻转）。结论「不重复计入」不变 |

### 拍板 B：单 agent 降级 **确认可接受，按 §3.5 定稿**

60ms + 单槽位 + GDN 不可回滚三者共同排除并发多预设。工程取舍，不是缺陷。CPU 侧 per-agent 全保留；引擎侧一份 state 不隔离不重置；异构切换改 CPU 硬切 + 8 轮恒等 ramp；多 session 列 v4 并须重做 TTFT 预算。

---

## 0.2 v3.18 评审处置索引

| # | 处置位置 |
|---|---|
| **1 `triggerable=false` 声称「capping 不触发」，但 `τ=0` 时 δ 照触发（最硬，v3.17 写出该标记时引入）** | §0.2 处置 2 / §9.5 #7 / §13 三处写 `p99(Q_g)≤0 → tau_g=0`、标 `triggerable=false`，理由是「该组在标定样本上 capping 不触发：`δ = max(s·q − 0, 0) = 0`」。**错**：`δ = max(s·q − τ, 0)`，τ=0 时是 `max(s·q, 0)`，只要 `q>0` 且 `s>0` 就 `δ>0`、capping 执行；`p99≤0` 只说明 ≥99% 样本 `q≤0`，**不保证 `max(Q_g)≤0`**，尾部那 1% 正 q 照样触发，那句 `= 0` 不是恒等式。更根本：τ=0 时线上触发率 `= P(s·q>0) = P(q>0)`，与离线口径相等（τ>0 时的保守偏差不再成立）；`q` 分布大致居中时接近一半样本触发，capping 从「只削极端正向投影」变成「对所有正向投影全量抑制」，**改变注入幅度**——A10 收尾 `λ` 只兜 `‖ΔH_final‖_F ≤ ε‖H‖_F` 范数上界，兜不住这个行为变化。而 kernel 侧没有任何 `triggerable` 开关（不读 group、不分支、`τ=0` 合法、不降级恒等），它只是 `calib.json` 元数据 → **元数据说「不触发」、代码在跑 capping，验收口径直接对不上**。**取 ① 最小改动（§0.2 / §9.5 #7 / §13 三处同步）**：把 `triggerable=false` 定义为「**`p99(Q_g)≤0`、故 `τ_g=0`；仅表示标定样本高分位非正，线上对尾部 `q>0` 仍按 τ=0 触发**」，**删掉 `δ = max(s·q − 0, 0) = 0` 这句**；τ=0 的线上触发率 / 行为变化 / kernel 无开关写进 §9.5 #7 正文（区分 `τ>0` 保守口径与 `τ=0` 非保守口径）。真要「该组不触发」须给 `SteeringSpec` 加 per-group 开关，与「kernel 不分支」冲突，**须同版本重推、本版不做**。同步 §10.5 tau 两行 / A14 ⑥ / A17 / §9.1 / 术语表 / 附录 A·A.1·B |
| **2 `tau_calib_meta` 说进 `assistant_axis_sha256`，但哈希定义不含它（最硬）** | §9.5 #7 写「并随 `tau_gdn` / `tau_qsa` / `tau_calib_meta` 进 `assistant_axis_sha256` 与审计追溯」「`tau_calib_meta` 变更同样触发重标」，但 §9.3 代码块 / 重标触发段 / §10.5 轴版本行的哈希定义都是 `sha256(47 个 `assistant_axis.<l>` 张量 + tau_gdn/tau_qsa)`、**不含 meta**，§10.5 还只写「τ 标定元信息见 `calib.json` 的 `tau_calib_meta`」（只是指向）；§9.3 把 meta 列进重标触发却说「后两者由 `assistant_axis_sha256` 覆盖」——覆盖不了。后果：τ 数值不变、只改样本量 / 三档配比 / 分位数 → 哈希不变 → 不重标、compat 照样匹配，与「口径漂移必须可查」「meta 变更触发重标」矛盾；A17 的 τ 溯源只验「τ 可由 meta 复算」，验不出「meta 换了但没重标」。**取 ① 把 meta 纳入哈希输入**：定义 **`tau_calib_meta_sha256 = sha256(规范化序列化 tau_calib_meta)`**（键排序 + 固定数值格式，避免序列化格式漂移误触发），**`assistant_axis_sha256 = sha256(排序后 47 个 `assistant_axis.<l>` 张量 `[l∈1,47]` ++ `tau_gdn` ++ `tau_qsa` ++ `tau_calib_meta_sha256`)**；meta 变更 → `tau_calib_meta_sha256` 变 → 轴哈希变 → 重标 + 拒绝加载降级恒等，A17 可静态检查。§9.3 代码块注释 / 重标触发段 / §10.5 轴版本行 / §9.5 #7 尾句 / A17（compat 匹配 + 五项审计 + τ 溯源）/ A14 ⑥ / §9.1 / §14 P1 / 术语表 / §11 / 附录 A·A.1·B 全链路同步。**不取 ②**（删「meta 进 sha256 / 触发重标」、降为纯溯源附件）——那样 τ 的可复现性少一环，与「口径漂移必须可查」冲突 |
| 中 3：「永不滚动」规则只修了 3 处，遗漏 4 处 + §5.5 Step 5 τ 段标注 | v3.17 中 5 写死「成果归属标注按实际落地版本固定、永不随版号滚动」，但只回指了 §5.4.1 / §10.5 / §11 三处，**遗漏** §1.2「边界澄清（v3.16）」、§5.5 Step 5「τ 的编译期落点（v3.16，与 omega_tilde_layer 同一步）」、§10.2.1「职责边界（v3.16）」、A19「（v3.16 修订）」——这四处都是 v3.16 从 v3.15 滚动来的，按规则应回指首次落地版本；且 §0.2 中 5 / 附录 A.1 #5 把 `（v3.16 修订）` 列为「一律保留」的样板，**等于把滚动错误固化成规则示例**。**改**：5 处统一回指 **v3.15**；规则示例改为 `v3.15 改标量→表` / `【v3.15】删旧表` / `【v3.16】三表 [48] 全索引`（v3.16 真实新增，保留）/ `【v3.17】U_ℓ=0 uniform` / `【v3.18】τ=0 语义 + meta_sha256`，并明写「**`【v3.16】` 只在 v3.16 真实新增处保留，凡由 v3.15 滚动而来的一律回指 v3.15**」。§1.2 / §5.5 Step 5 / §10.2.1 / A19 / §0.2 / 附录 A.1 |
| 次 4：「使触发率落在目标区间」成悬空引用 | τ 写死 `max(0, p99(Q_g))` 后触发率恒 ≈1%（τ=0 时 `P(q>0)`），正文已无该标定选项，§9.5 #7 却还在给这个不存在的措辞下定义。**改**：删「使触发率落在目标区间」引号句，触发率明确为**仅作诊断、不用于选 τ** 的量（= 标定样本离线 `q_ℓ,t > τ` 比例，不是线上 `δ>0`），并标注 `τ>0 ≈1%` / `τ=0 = P(q>0)`。§9.5 #7 / §0.2 |
| 次 5：`tau_calib_meta` 没进 §10.5 唯一表独立行 / §11 审计行字段名 | 唯一表只在 4 个哈希 / 阈值行的描述里提它，§11 审计行也只写「元信息见 `calib.json` 的 `tau_calib_meta`」，**没把字段名列入「实现按此取名」表或审计行字段**；A17 要读 `calib.json` 的 meta 做溯源，字段登记口径不齐。**改**：§10.5 唯一表加独立行「τ 标定元信息版本 `tau_calib_meta` / `tau_calib_meta_sha256`」；§11 审计行把 `tau_calib_meta_sha256` 列为第 5 个字段名；A17「四项」改「五项」+ compat 匹配 / τ 溯源同步；术语表 / §9.1 / A14 ⑥ / §14 P1 同步。§10.5 / §11 / A17 / A14 / §9.1 / §14 |
| 次 6：§5.5 Step 5 τ 段标注「（v3.16，与 omega_tilde_layer 同一步）」 | 同属中 3 的滚动遗留 → 回指 **v3.15**（并入中 3）。§5.5 Step 5 |
| 次 7：版本元数据 | 表头 / §0.2 标题 / 附录 A（加 v3.18 列）/ A.1 标题 / 附录 B 版本链同步 **v3.18**；日期与 v3.9~v3.17 同为 **2026-11-25**（同日迭代，不虚增）。**内联成果归属标注一律不滚动**（见中 3）：§9.5 #7 的「由本节（v3.17 §9.5 #7）统一修正」是 v3.17 的历史事实、**保留 v3.17 不改写**；本轮新增内容标 `【v3.18】`。 |

> **上轮已确认闭合（不再重复处置）**：`U_ℓ=0` uniform 哨兵 + `assistant_axis` layer 0 零行全链路（含 A14 门禁 ⑤ / A17 静态检查 / 47 张量 vs 48 行两种检查对象区分 / `481KB` 按 47 层估算 / `480 KiB ≈ 491.5KB` / `960 KiB`）、`τ = max(0,p99(Q_g))` + GDN/QSA 分桶 + `g_a` 三档 + §14 P1 交付与 `A17（含 τ 溯源）` 门禁、版本化落点句进 §9.5 #7 正文、3 处误标回指 v3.15 与规则写死、次 6「两张不同的表」消歧、8 处求和式统一、§13 两条新风险、17 字段契约 / `compose_step()` 7 参 / `probe_dump` D2H 1 float / 全部机械数字（`34.8–51.8 / 31.8–48.8` / `38.7` / `2MiB/卡` / `0.94 MiB` / `5.53GB` / `11.2ms` / A1–A19 + A9b / 悬空引用仅外部 `8.2`）**全部未动**。

> **v3.10 ③b 作废的数值反例（保留备查）**：`σ=1, g_a=0.8 → |g−1|=0.2, mean|p_dev−p̄| = 0.3σ` → `replay_p_pre_abs_dev = 0.2 × 0.3σ = 0.06σ`。v3.10 的 insufficient 阈值 `0.1σ×0.2 = 0.02σ`、③b 阈值 `0.1σ`：`0.06σ > 0.02σ`（不跳过）且 `0.06σ < 0.1σ`（③b 失败）→ **必挂，且冻结快照无法靠扩大 probe 集改变 `mean|p_dev−p̄|`**。v3.11 起两者统一到 `0.1σ·|g−1|`，恰互补。

---

## 0.3 变更摘要（相对 v2.0）

| # | 变更 |
|---|---|
| 1 | 35B-A3B → **125B 主 + 51B n-gram（=176B）+ 4B MTP（含 MTP 共 180B）** |
| 2 | hidden 2048 → **2560**；40 → **48 层**；单残差 → **4 分支门控残差（hc_count=4, hc_lowrank=320）** |
| 3 | `10×(3 GDN + 1 FullAttn)` / `3,7,…,39` → **`12×(3 GDN + 1 QSA)` / `[3,7,…,47]`（12 个 QSA）** |
| 4 | vLLM → **Strata**（**111.33GB 权重装不进 2×22GB 显存**） |
| 5 | 三层卸载 → **两层（VRAM/RAM），取消 SSD 与 Optane** |
| 6 | 自研 hook → **复用 Strata cvec 残差流注入点并扩展** |
| 7 | 跨请求 restore → **单会话常驻、状态只追加不回滚** |
| 8 | 双预取器，主战场 SSD 页 → **RAM→VRAM PCIe 预加载** |
| 9 | 双 state 影子 L0/L1/L2 |
| 10 | ΔTTFT=0 保留；绝对 TTFT **p50 ≤ 45ms / p95 ≤ 60ms** |
| 11 | **本期单 agent / 单 session**（§0.1 拍板 B） |

> **参数口径统一**：模型卡 headline「125B / 6B active」只指主模型；`176B = 125B 主 + 51B n-gram`（社区常用口径，MTP 另计）；`180B = 176B + 4B MTP`。全文涉及容量一律按 **GGUF 111.33GB** 计算，不再用参数数推字节。

保留 v2.0 三件数值约束：`compat` 不匹配自动重标、`generation_only / prompt=none`、注入前最后一跳 clamp。

---

## 1. 目标与非目标

### 1.1 目标

1. **TTFT p50 ≤ 45ms、p95 ≤ 60ms**（服务端首 token 时间戳，不含 TTS/前端/网络）。二者是**分位数统计口径**，不是单请求区间；达标条件见 §4.1.1。
2. **零 prompt token**：不向主 LLM 上下文追加任何字符；新增个位数 token 只走增量路径。
3. **ΔTTFT = 0**：干预只在 `generation_only` 相位生效——**assistant 首 token 起**；输入 token（含个位数增量、prefix、任何 prefill 等价段）一律恒等。
4. **权重零磁盘 I/O**：**111.33GB** 权重（**77.0 GB** 路由专家 + **28.80 GB** PLE）全部常驻 RAM 且页锁定，禁 mmap、禁 swap。
5. **可逆可审计**：steer 关闭时**同形状**与未加载向量的引擎逐 bit 一致；逐轮记录原始概率分布、系数、预取命中率、`steer_ack`。
6. **专家预测可实验**：预测器接在 router doorbell 之前（层间窗口），A/B 命中率是一等指标。
7. 动力学/decider 全在 CPU，<2ms wall，与主链路并行；**系数由服务端 CPU 闭环合成，客户端不传系数**（§5.5 / §6.4 / §10.2）。

### 1.2 非目标

- 不追求吞吐与多并发：**单槽位、单用户、单 agent、一次一个请求**（§0.1 拍板 B）。
- 不宣称主观情绪体验；情绪向量是功能性、因果性行为表征。
- 不实现 vLLM / SGLang 路径；不在 Ollama 路径做激活干预。
- 不追求跨请求任意前缀回滚（GDN 数学上不可行）。
- **本期不重置引擎侧 GDN state**。

> **边界澄清（v3.15）**：以上两条约束的是**引擎侧 recurrent state 的在线回滚 / 重置**。§9.6 的 `steer_replay` 是**独立离线进程**，不加载引擎权重、不跑 forward、不读写任何 GDN/QSA state，只重放一次冻结的 CPU 侧标量序列，属于离线数值回归测试，**不在上述排除范围内**。

### 1.3 与 60ms 冲突的三处硬事实

| 事实 | 后果 | 对策 |
|---|---|---|
| Strata conversation cache 命中 0.3–1.1s、miss 3.5–4.6s | 跨请求 restore 超预算一个数量级 | §3 常驻 session，`restore_calls = 0` |
| GDN 把前缀压成固定 recurrent state，S₈ 回不到 S₅ | 个位数新 token 永远落在两 checkpoint 之间 | 状态只追加，从不回滚 |
| 小 prompt 固定开销摊不薄（实测 100–250 tok/s） | 个位数 token 走 8192-chunk prefill 必破 60ms | §4.2 增量 token 并 decode 路径；TTFT 敏感轮 spec=0 |

---

## 2. 硬件基线、内存账本与启动契约

### 2.1 模型规格

| 项 | 值 |
|---|---|
| 主模型 / 激活 | 125B / 6B per token |
| 额外存储 | 51B n-gram（layer 2 注入，20M bigram/trigram）、4B MTP |
| 层数 / hidden | **48 / 2560** |
| 布局 | `12 × (3 × (GDN → MoE) + 1 × (QSA → MoE))`；**36 GDN + 12 QSA** |
| **QSA 层索引（0-based，全篇唯一口径）** | **`[3,7,11,15,19,23,27,31,35,39,43,47]`**；判定 `layer % 4 == 3` |
| GDN 层索引 | 其余 36 层 |
| GDN | V heads 48 / QK heads 16 / head_dim 128 / K=V=128 / conv W=4 |
| QSA | Q heads 24 / KV heads 2 / head_dim 256 / RoPE 64；indexer MQA 4Q+1K，head_dim 128，budget 512 blocks / 2048 tokens |
| MoE | 512 专家，10 routed + 1 shared，intermediate 640；`48×512 = 24,576` 专家槽 |
| 门控残差 | `hc_count=4`、`hc_lowrank=320`、sigmoid 写入门；每层 attn / mlp 各一套 |
| KV | 仅 12 个 QSA 层累积，`2×12×2×256×2B = 24,576 B/token`；262,144 ctx ≈ 6.4GB（f16） |
| 量化 | `UD-Q4_K_XL` **111.33GB**：路由专家 **71.7 GiB ≈ 77.0 GB**、PLE **28.80 GB**（IQ4_NL，`per_layer_token_embd.weight` 320,001,536 行）、稠密侧 Q8_0、dense.bin 1.4GB |

**落盘 / 运行时对账说明（A6 用）**：`111.33GB` 是 **GGUF 分片落盘之和**。`77.0 + 28.80 = 105.80GB`，余 **5.53GB** 为稠密权重、embed / lm_head、MTP 头等**落盘**部分。§2.2 表的「稠密权重 + pack + MTP ≈ 10–12GB」是**运行时 RAM+VRAM 占用**（含 MTP 运行时缓冲、pack 解包、workspace、重复的计算态），与落盘字节**不同口径、不得相减对账**。A6 的「权重零磁盘 I/O」验收只看：pinned 专家全量、`ple-io ram`、稳态无 major page fault、swap 恒 0。

> **层型速查**：`layer % 4 == 3` → QSA，否则 GDN。故 32 = 8×4+0 是 **GDN**，31 与 35 才是 QSA（v3.0 §9.4 曾标错，v3.1 已修）。

### 2.2 256GB RAM 账本（**统一 GB，1 GiB = 1.073741824 GB**）

| 项 | 原值 | 折算 GB | 位置 | 说明 |
|---|---|---|---|---|
| 路由专家（pinned） | 71.7 GiB | **77.0 GB** | RAM | `--resident-budget-gib 71`，全量页锁定 |
| PLE / n-gram 表 | 28.80 GB | **28.8 GB** | RAM | `--ple-io ram` |
| 稠密权重 + pack + MTP | 10–12 GB | **10–12 GB** | RAM+VRAM | **运行时占用**，见 §2.1 对账说明 |
| **GGUF 分片页缓存（不启用 mmap）** | — | **0** | — | **恒 0，不计入合计** |
| QSA KV 的 RAM 侧溢出 | 3–6 GB | **3–6 GB** | RAM | 与 §2.3 VRAM 常驻段互补 |
| conversation cache | 0–8 GiB | **0–8.6 GB** | RAM | 仅崩溃恢复快照，不在 TTFT 路径 |
| 系统 + decider + pinned 工作区 | 8–16 GB | **8–16 GB** | RAM | `--ram-headroom-mib 2048` |
| **合计（确定性占用）** | | **≈ 127–148 GB** | | 256GB 留 **≥108 GB**，禁 swap |

> 社区在 128GB 机器上跑 `--ple-io ram` 实测主进程常驻 110GB+。本方案不启用 `--mmap-experts`，不产生第二份 OS page cache 副本。

### 2.3 显存账本（2 × 22GB）

Layer Split 默认 GPU0 前 24 层 / GPU1 后 24 层，轮流干活不叠加算力；第二张卡的价值是**多放热门专家**（命中率 ~70–94% → 96–99%）。

| 项 | 每卡 | 说明 |
|---|---|---|
| 稠密权重 + router + shared expert + attention | ≈ 6–8 GiB | 各持自己 24 层 |
| 专家缓存（auto） | ≈ 12–14 GiB | 命中率主因 |
| KV 常驻段 | ≈ 192 MiB | **`--kv-resident 8192` 单位是 token 数**：`8192 × 24,576 B ≈ 201 MB ≈ 192 MiB`，不是 8192 MiB |
| GDN state | **54 MiB（L0）/ 108 MiB（L1·L2）** | 按层分卡：每卡 18 个 GDN 层 → `sizeof(float)=4B × 18 × 48 × 128 × 128 = 54 MiB` 单份；全模型 36 层单份 108 MiB、双份 216 MiB |
| CUDA graph / workspace / reserve | ≈ 1.5–2.5 GiB | `--vram-reserve-mib 1024`；含 §5.4.1 Step 6 固定地址审计缓冲（≈2 MiB **/ 卡**，见 §4.1）、**Step 8 三张 `[num_layers]=48` 全索引表（每卡各一份完整全表副本）**：**`assistant_axis.<l>`（≈481KB / 卡，两卡 ≈962KB，内容 COLD 期定死）**、**`omega_tilde_layer[l][4]`（48×4×4B=768 B / 卡，两卡 1536 B，内容每轮覆写）**、**`tau_layer[l]`（48×4B=192 B / 卡，两卡 384 B，内容每轮覆写）**；三表两卡合计 **≈962KB + 1920 B ≈ 0.94 MiB**，量级可忽略但计入账本。**【v3.17 数字口径】`481KB / 962KB` 是**按 47 个有效层 `l∈[1,47]` 估算**（47×2560×4B = 481,280 B ≈ 481KB / 卡）；`[48]` 全表物理分配含 layer 0 零行 = **480 KiB ≈ 491.5KB(十进制) / 卡、960 KiB 两卡**，layer 0 行置零、不读、不进 `assistant_axis_sha256`；`≈0.94 MiB` 按 `[48]` 物理总量估，**账本数字沿用不变**。`omega_tilde_layer` 的 `U_ℓ=0` 行（含 layer 0）固定填 uniform `{1/4,…}`、不是 `0/0`，`tau_layer` 按 group 填、无 `0/0`，全 48 行统一过断言（§5.5 Step 5）。** 以及 §5.4.1 Step 8 的 2 个固定地址 `uint32` 归约标量（`eps_min_bits` / `eps_trigger_count`，合计 **8 B / 卡**、两卡 16 B）。**Layer Split 下每层只在对应卡执行，故缓冲、归约标量、以及【Step 8 三张 `[48]` 全索引表】均随 `replicate_to_devices` 每卡各一份**（三表按 48 行/卡分配，不是紧凑 24 行；kernel 用全局 `layer` 直接索引 `[l]`、无 `layer_local` 偏移，卡1 `layer 47` 不越界）：缓冲 + 归约标量 `2 MiB + 8 B / 卡`，两卡合计 `4 MiB + 16 B`；三表两卡合计 `≈962KB + 1920 B`。上表「每卡」列即指本卡这一份（A14 门禁同口径） |
| **合计** | **≈ 21–22 GiB** | 与实测双卡各 ~21.6 GiB 对齐 |

**不买 NVLink 桥**：分层接力每 token 只传几 KB hidden state，装桥实测生成速度纹丝不动、待机反涨约 21W。PCIe x4/x1 插槽 Layer Split 均可工作。

### 2.4 启动契约（P0 占位值）

```bash
strata --serve \
  --pack packs/ud-q4_k_xl \
  --native Qwen3.8-Flash-Next-UD-Q4_K_XL-00001-of-00004.gguf \
  --ple-gguf Qwen3.8-Flash-Next-UD-Q4_K_XL-00002-of-00004.gguf \
  --ple-io ram --ple-row-cache 1048576 \
  --resident-budget-gib 71 \
  --expert-profile data/expert-profile.bin \
  --expert-cache auto --prefill auto \
  --gpus 0,1 \
  --kv k8v4 --kv-resident 8192 --max-context 262144 \
  --vram-reserve-mib 1024 \
  --pool-workers 10 --pool-tasks 96 --pcie-frac 0.20 \
  --spec 0 --suffix-draft 3 --mtp mtp/rt --spec-min-p 0.50 \
  --conversation-cache-mib 8192 --conversation-cache-slots 1 \
  --conversation-cache-min-tokens 262144 \
  --control-vector-scaled data/steer/cx-o-vectors.gguf:1.0 \
  --control-vector-layer-range 4 44 \
  --cvec-mode project --cvec-dir per-layer \
  --serve-session persistent --port 8080
```

| 类别 | 参数 |
|---|---|
| Strata 现有 | `--ple-io ram`、`--ple-row-cache`、`--resident-budget-gib`、`--expert-profile`、`--kv k8v4`、`--kv-resident`、`--pool-*`、`--pcie-frac`、`--conversation-cache-*`、`--gpus`、`--vram-reserve-mib`、`--control-vector-*`、`--cvec-mode project` |
| **本方案新增（CLI flag）** | `--cvec-mode steer`、`--serve-session persistent`、`--spec 0` 的按轮选路语义、`graph_steady_spec` 独立 key |

- **`--spec 0` 只定义 `G_fast` 捕获默认值**；`G_steady(spec=4)` 由 §10.1 的 `graph_steady_spec: 4` 在 COLD 期独立捕获，**不经命令行 `--spec`**。运行期只按 `ttft_mode` 选 graph。
- **`--control-vector-layer-range 4 44`（41 层）是 P0 占位值**；§9.4 标定收敛后**生产值收窄到 5–8 层**。P0 报告必须注明用的是占位值。
- **`--conversation-cache-*`**：本方案禁用 restore（`restore_calls = 0`）。保留 1 槽仅作崩溃恢复快照，idle / post-write 异步写，TTFT 路径零触发。
- **`--cvec-mode project` 是 P0 占位**；P2 `SteerTable` 落地后切 `--cvec-mode steer`。**请求体路径三阶段不变**（§10.0）。
- `--gpus 0,1` 必须同时写进配置与命令行；启动后两卡均 >21GiB 才算真双卡。
- **`max_audit_gen_tokens` 是 yaml 配置项（`llm.max_audit_gen_tokens`，§10.1），不是 CLI flag**，故不列入上表。
- CUDA 12.x / 驱动 580+：Turing(sm_75) 是 Strata 预编译引擎下限（内置 sm_75/86/89/120），无需 Volta 实验编译。
- `STRATA_ROUTE_PRIOR=1.5`；禁 swap、放开 cgroup memory 限额、CPU 用物理核（7 个 P 核 worker 验证窗口 2.2ms，全核 15 个反降到 6.7ms）。

---

## 3. 常驻会话状态机

### 3.1 设计原则

**不做跨请求 restore，只做单会话 append。** 进程启动后建立一个永不销毁的 session，所有轮次共享同一份 GDN recurrent state 与 QSA KV，状态单调向前。

```
  ┌──────── 常驻 session（进程生命周期内不销毁） ────────┐
  │  S_gdn(t) ──append──▶ S_gdn(t+n)   n = 个位数新 token │
  │  KV_qsa(t) ──append──▶ KV_qsa(t+n)                    │
  │  PLE 行缓存 / 专家缓存 / CUDA Graph 形状：全程固定      │
  │  state_epoch 单调递增，永不回退                        │
  └──────────────────────────────────────────────────────┘
```

### 3.2 为什么不能回滚

GDN 每层每 value head 持有 `S ∈ ℝ^(V×K)` FP32 状态，每个新 token 用 gated delta rule 就地覆盖，S₈ 变不回 S₅。混合模型复用前缀必须在**同一位置**同时具备 12 个 QSA 层 KV 条目 + 36 个 GDN 层 recurrent snapshot（含 causal-conv 的 W−1 列历史）。vLLM `--mamba-cache-mode align` 的 checkpoint 间隔几百~上千 token，个位数新 token 永远落在两边界之间。常驻 session 下「回滚到任意前缀」这个问题不存在。

> 备选（不采用）：Tail-Replay 用 5–10% 后缀重放近似重建，32K 前缀 TTFT 加速 9.1–14.3×，但损失 0.1–7.2% 质量且需重放窗口。

### 3.3 volatile 字段隔离

- system / 角色 / 长期上下文**逐字节稳定**；时间戳、session id、随机数不进前缀。
- 易变内容（动力学状态、RSV、decider 输入、审计 id）**只在 CPU 侧 decider 流动，不进主 LLM prompt**。这是 v2.0 §6.2「动力学输出是条件先验」的额外红利：RSV 随便变，前缀不失效。
- chat template 版本写进 `compat.json.chat_template_sha256`，改动即全量重标。

**可观测性口径（替代恒真的 `prefix_hit: 1.00`）**：`restore_calls`（恒 0）、`state_epoch`（单调版本号）、`incremental_tokens`、`prefix_tokens_total`。

### 3.4 状态机与降级

| 状态 | 动作 |
|---|---|
| `COLD` | 加载权重、pin 专家、`IdRegistry` 定死、捕获 `G_fast`/`G_steady`、预热 PLE 行、空 forward 锚形状、按 `max_units × max_audit_gen_tokens` **每卡各一份**分配 §5.4.1 Step 6 固定地址审计缓冲、并分配 §5.4.1 Step 8 的 2 个固定地址 `uint32` 归约标量（每卡一份，8 B/卡；Layer Split 每层只在对应卡执行，§2.3）。**不进 TTFT 统计** |
| `READY` | 常驻；每轮 append 个位数 token；steer spec 每轮**显式下发**（§10.0） |
| `STEERED` | 本轮 generation 带系数；只动 work 分支 |
| `POST_WRITE` | 异步汇总 Step 6 审计缓冲（含 `audit_truncated` / `audit_overflow_tokens` 标记）、干净重放（L2）/ 审计回填 / 专家热度自适应 / 崩溃快照，均不占 TTFT |
| `DEGRADED` | decider 超时、系数未就绪、标定不达标 → **恒等**，绝不等待，不抛错 |

### 3.5 【拍板 B 定稿】单 agent 契约降级

| 层 | per-agent 是否保留 | 说明 |
|---|---|---|
| 动力学实例 `M_a`、`dynamics_adapter`、typed questions / rubric / RSV 装配 | ✅ 保留（CPU 侧） | v2.0 §6/§7/§10 全部保留 |
| 系数 `{α_j, g_j, κ}` | ✅ per-agent 隔离 | 每轮按 `agent_id` 查 `PresetRegistry` **在服务端合成** |
| `auto_authorize` | ✅ **agent 级**（§10.1） | 双模式开关，不进请求体 |
| **引擎侧 GDN state / QSA KV** | ❌ **不隔离、不重置** | 全进程一份，单调追加 |
| steer 痕迹 | ⚠️ **会串进同一份 state** | 已知限制，写进 §12 / §13 |

**v2.0 §10.3 异构切换语义改写**：`s_t` 重置、`dynamics_adapter` 版本递增、系数侧 ramp、规则版本递增触发全量重放与越界回滚，**全部在 CPU 侧**；**引擎侧不做 `state_reset`**。切换后 `preset_switch_settle_rounds`（默认 8）轮走 **steer 恒等 + 系数 ramp** 软着陆。审计新增 `preset_switch_seq`、`switch_settle_rounds`（A16）。

**多 session 后续路径（v4，不进 60ms 主线）**：N 份 GDN state 常驻 VRAM（`108 MiB × N`）+ `session_id` 路由 + 单槽位分时复用 + 每 session 独立 `state_epoch`。需引擎支持运行期切换 state 指针、打破单槽位与单一 graph 形状前提，须重做 TTFT 预算。

---

## 4. TTFT 预算与延迟工程

### 4.1 分环节预算（L0 单 state 档，服务端口径）

分 `wall`（挂钟）与 `critical`（关键路径）两列；与 GPU 计算 / 预取重叠的部分只计未重叠的同步点。**`<` 项一律取上界加总**。

| 环节 | wall (ms) | critical (ms) | 依据 |
|---|---|---|---|
| HTTP 解析 + 动力学 step + adapter + RSV + decider 前向 | 2.0 | **0.5** | 与 graph 准备 / 预取重叠，仅末次同步点入关键路径 |
| `steer` 解析 + `SteerAdapter::set_enabled` + spec 写固定地址 | 0.5 | 0.5 | 不重建 graph |
| 个位数新 token 增量（恒等，并 decode 路径） | 8–15 | 8–15 | 绕开 8192-chunk prefill 调度 |
| **首 decode step（spec=0，无 verify）** | 21–30 | 21–30 | 固定地址 CUDA Graph 回放 |
| PLE 16 行 gather（RAM 常驻） | <0.3 | <0.3 | `--ple-io ram` |
| 专家 doorbell + pinned 命中（**全 48 层合计**） | <2.0 | **0.5** | 与 GPU 计算重叠；无缓存时 CPU 每 token 663.6MB ≈ 16.2ms，0.6447 命中率压到 1.4ms |
| **层间预测器推理（未重叠部分）** | 0.5–1.5 | 0.5–1.5 | §6.2，每层一个小前向 |
| clamp / 合成 / audit 写入（**含 §5.4.1 Step 6 缓冲 device store + Step 5/6 `compose_step()` 纯标量调用 + Step 8 归约 atomic**） | <0.5 | <0.5 | 合成后一次性 clamp；**Step 5/6 对 `U_ℓ` 个 unit 各调一次 §5.5.1 `compose_step()`（实参取自 `InjectUnit[j]`、7 参不变；`__host__ __device__` 纯标量、无 device store、无张量依赖），并入本行既有「clamp / 合成」项、不新增关键路径项**；Step 6 每 token 每 unit 写 `1×float(p_pre_j) + 2×bool`（对齐 8B；`p_tgt` 由 post-write 重算），`max_units=64` → 512B/token，4096 token → 2MiB/卡。**Step 8 只读三张【每卡各一份 `[48]` 全索引完整全表副本】的固定地址表 `assistant_axis[l]`（2560 float）/ `omega_tilde_layer[l][4]` / `tau_layer[l]`（kernel 用全局 `layer` 直接索引 `[l]`、无 `layer_local`/`first_layer` 偏移，卡1 `layer 47` 不越界），不遍历 `U_ℓ` 个 unit 求平均**；**【v3.17】`U_ℓ=0` 行（含 layer 0）kernel 永不读**：`omega_tilde_layer` 填 uniform `{1/4,…}`、`tau_layer` 按 group 填、`assistant_axis` layer 0 置零，均不新增 device 行 / 不改加总（§5.5 Step 5 / §2.3 / A14）（层级 `ω̃_s` 与 `tau_layer[l]` 已由 CPU 编译期按每组好，§5.5 Step 5 / A17 静态检查）；Step 8 **每 `(layer,token)` 1 次必做 `atomicMin` + 至多 1 次条件 `atomicAdd`（仅 `s<1` 时，即【至多两次】）**归约**【首次 ε 缩放比 `s`，不含收尾 `Projε` 的 `λ`】**到 COLD 期 2 个固定地址标量（`eps_min_bits` / `eps_trigger_count`），`t4` 由 CPU 读回两卡合并后写 `audit_logs.jsonl`（仅诊断，§10.5 / §11）。**不新增 per-token 缓冲槽 / 不扩 8B→12B，但确实新增 2 个固定地址 device 标量 + 上述 atomic（1 必做 + 1 条件）**；device store 与 decode 计算重叠、post-write 异步（§6.4 `t4`），**`assistant_axis` / `omega_tilde_layer` / `tau_layer` 三张固定表的显存计入 §2.3 workspace，不进 TTFT 关键路径**。 |

**加总核验**：wall min `2.0+0.5+8+21+0.3+2.0+0.5+0.5 = 34.8`；wall max `2.0+0.5+15+30+0.3+2.0+1.5+0.5 = 51.8`。critical min `0.5+0.5+8+21+0.3+0.5+0.5+0.5 = 31.8`；critical max `0.5+0.5+15+30+0.3+0.5+1.5+0.5 = 48.8`。**v3.7 / v3.8 / v3.9 / v3.10 只给末行补了口径说明（v3.9 补入 Step 8 归约 atomic，v3.10 把「两次」收紧为「1 必做 + 1 条件」），未新增行、未改任一数值**，加总不变。

### 4.1.1 分位数达标口径（p50 / p95 不是区间）

上表是**单请求 critical 延迟的理论界**，不是统计量。达标条件分开写：

- **p50 ≤ 45ms**：典型样本（首 decode step ≈24ms 量级）critical ≈ **38.7ms**（§10.3 实例），已达标。p50 是单点统计量，文档不给「p50 ≈ X–Y ms」的区间写法。
- **p95 ≤ 60ms**：`48.8ms` 是**单请求上界**而非分位数；p95 需在此之上再留 **≤11.2ms 长尾抖动预算**，覆盖 CPU 调度、PLE 首见行、专家缓存驱逐、GDN 尾延迟、双卡 handoff 抖动。
- **「P1 把首 decode step 压到 ≈20ms」的定位**：不是由「48.8 < 60」推出的硬前提，而是**为这 11.2ms 抖动买保险**。若 P1 实测 p95 抖动 ≤8ms，可不压到 20ms，只需在验收报告记录实测抖动与余量。A1 按**实测分位数**判定。

> 术语：spec=0 轮**没有 verify window**，只有一次 decode step；`verify window` 仅用于 `G_steady(spec=4)`。

### 4.2 三个必须做的延迟改造

**① 增量 token 并入 decode 路径。** 不走 `--prefill` 的 chunk 调度（按 8192 token 分块并为每块付固定开销）。复用已捕获的 `G_fast` graph，个位数新 token 作为一次短 decode step 输入；graph 形状固定，无需重捕获。该段**恒等、不注入**。

**② `G_fast(spec=0)` / `G_steady(spec=4)` 两套 graph 在 COLD 期一次性捕获。** 按 `ttft_mode` 选路，运行期不切换 spec 参数、不重建 graph。`graph_steady_spec: 4` 是**独立配置 key**。

**③ 可前置到 `t0` 之前的只有 PLE 行地址，不是专家预取。** 预取器 A 依赖运行时 router 输出，**只能层间预测**，在 `t0` 之后与 GPU 计算重叠；预取器 B（PLE 行号只由 token id 决定）才可在 `t0−` warm。

### 4.3 60ms 不包含什么

TTS 首帧、前端渲染、网络往返、ASR VAD 均不在本预算。产品口径若含这些，需另切 30–50ms 音视频预算。

### 4.4 测量口径

逐请求记录 `ttft_breakdown`（§10.3，明示 `basis: critical`），分 p50/p95/p99；冷启动、PLE 首见行、专家缓存驱逐、cgroup 回收、L1/L2 分叉、**debug 覆盖样本**、**`audit_truncated=true` 的审计溢出轮**单独标记，不混进稳态样本，也不进 A9/A9b 样本。

---

## 5. 残差流注入规范（4 分支门控残差）

### 5.1 Strata 已有能力

`cvec-hooks` 构建已实现残差流注入：

- 注入点：**每层 FFN 写回之后、第二次 `build_hc_combine` 之后**，即 `include/strata/kernels/cvec.hpp` 的 `cvec_apply()`；对**每条 hc 残差流**的每个 token 生效。
- 残差空间 = **4 条并行流 × 2560 维**；`controlvector` GGUF，`direction.<l>` 为 F32 `[2560]`，layer 0 无方向，47 个可 steer 层。
- **per-request 开关**：上游 HTTP 字段 `experimental_speed_projection`（bool，下划线，见 §10.4），device flag 语义，**关闭时 kernel 不启动、与未加载向量的引擎逐 bit 一致**；开销 0.2–0.4% 吞吐。
- 参数：`--control-vector-scaled FILE:SCALE`、`--control-vector-layer-range A B`、`--cvec-mode project|add`、`--cvec-dir per-layer|single:L`。

> ⚠️ **sticky 陷阱**：省略该字段保持上一请求状态；放进嵌套 `sampling:{}` 会被静默忽略且请求仍成功。**本方案不把该字段暴露给客户端**（§10.0）。

### 5.2 投影量纲：先聚合、后投影（路径 A 默认）

设第 ℓ 层第 s 条 hc 流 `h_{ℓ,s} ∈ ℝ^2560`，`w_{ℓ,s} ∈ ℝ^2560` 为**逐元素** data-dependent read gate；**本层挂 `U_ℓ` 个 unit，每个 unit j 有自己的单位 steer 方向 `v̂_j ∈ ℝ^2560`**（`dir_slot_j` → COLD 期方向表；§5.3 independent 的 `v̂_a`/`v̂_b` 独立抽取、方向集 Gram–Schmidt 正交化只作用于 `{v̂_j}`）。`h_agg` 的逐元素 gate 聚合**每层算一次、所有 unit 共用**；投影必须**逐 unit 各求一个标量 `p_j`**，不得全层共用一个 `p_ℓ`。

**路径 A（默认：逐元素 gate 聚合 → 逐 unit 投影）**

```
W_ℓ   = Σ_s w_{ℓ,s}                          ∈ ℝ^2560
h_agg = (Σ_s w_{ℓ,s} ⊙ h_{ℓ,s}) ⊘ (W_ℓ + δ) ∈ ℝ^2560   （逐元素相除，δ=1e-6）
p_j   = ⟨h_agg, v̂_j⟩                         ∈ ℝ, j = 0..U_ℓ−1  【每 unit 一个标量】
```

**路径 B（降级用：四流各投影 → 逐 unit 标量加权平均）**

```
p_{j,s} = ⟨h_{ℓ,s}, v̂_j⟩ ∈ ℝ
ω_s     = write_weight[s]                     ∈ ℝ       （来源见 §5.4.1 / §9.3）
p_j     = Σ_s ω_s p_{j,s} / (1 + δ) ∈ ℝ, j = 0..U_ℓ−1
        【Σ_s ω_s ≡ 1（§5.5 Step 5），δ = 1e-6 仅防零除，数值可忽略】
```

两条路径共同保证：**每个 unit 得到自己的标量 `p_j`**（与 `p̄_ℓ`、`clamp_lo/hi`、`p_bar`、`inv_sigma` 标量口径对齐），`U_ℓ` 个 unit 就有 `U_ℓ` 个标量；`v̂_j` **永不被逐元素调制**；Gram–Schmidt 只作用于 `{v̂_j}`，与 Step 8 的全局轴 `â_ℓ`（§9.2 C / §5.5 `assistant_axis.<l>`）无关；ε 约束保持原义。**Step 4 的 `p_dev_j`、Step 5/6 的 `compose_step()` 调用、`p_pre_j` / `p_tgt_j` / `Δp_eff_j` 全部按 unit 各来一份**（§5.4.1 Step 3–7），审计缓冲 `1×float + 2×bool` 也是每 token 每 unit 一份；§9.6 的 `probe_set` 单 unit 单层，不受影响。

**系数合成与回写（与 §5.4.1 Step 4–9 一一对应）**

```
for j = 0..U_ℓ−1 :   【每 unit 一份；下列带 _j 的量全部取自 InjectUnit[j]；
                     全文 `unit` 记号与 `j` 同义，本节公式统一记 `j`，
                     不再混用 `Σ_unit` / `Δp_eff_unit` 与 `v̂_j`】
    lo_safe_j = p_bar_j − 3/inv_sigma_j           恒双侧安全边界（Step 4）
    hi_safe_j = p_bar_j + 3/inv_sigma_j
    p_dev_j   = clamp(p_j, lo_safe_j, hi_safe_j)   输入侧数值安全，恒双侧
    Δp_j      = α_abs_j + (g_j − 1)(p_dev_j − p_bar_j)     标量
    p_pre_j   = p_bar_j + Δp_j                    【钳位前目标绝对投影，不截断】
    p_tgt_j   = clamp(p_pre_j, clamp_lo_j, clamp_hi_j)   目标侧钳位；Step 6
    Δp_eff_j  = p_tgt_j − p_bar_j                钳位后的有效偏离
    Δh_pre_{j,s} = ω̃_{j,s}·Δp_eff_j·v̂_j
        （Step 7；每 unit 每流一个 ℝ²⁵⁶⁰ 向量；单 unit 时省略 j 下标）
ΔH_pre ∈ ℝ^{4×2560} : 行 s = Σ_j Δh_pre_{j,s}
        【堆叠矩阵；按 unit 累加进第 s 行，不对 4 流求和】
H      ∈ ℝ^{4×2560} : 行 s = h_{ℓ,s}
A      ∈ ℝ^{4×2560} : 行 s = â_ℓ           【全局 Assistant Axis 单一轴，per-layer】
        【来源 = SteeringSpec.assistant_axis[l]，GGUF key assistant_axis.<l>，
          §9.2 C 抽取、‖â_ℓ‖=1、进 compat.assistant_axis_sha256；
          层级唯一、与 unit 无关，≠ 各 unit 的 steer 方向 v̂_j】
        【ω̃_{j,s} 每 unit 一份且 Σ_s ω̃_{j,s} ≡ 1、ω̃_{j,s} ≥ 0（§5.5 Step 5）】
        【层级 write gate：omega_tilde_layer[l][s] ≡ (1/U_ℓ)·Σ_{j∈layer l} ω̃_{j,s}，
          U_ℓ = 本层 unit 数；【CPU 编译期算好下发，kernel 只读、不现算】】
        【⇒ Σ_s ω̃_s ≡ 1 且 ω̃_s ≥ 0；与 unit 无关，多 unit 无歧义】
        【τ = tau_layer[l]：per-group 标定（calib.json 的 tau_gdn/tau_qsa）
          → CPU 编译期按【每层】group_resolved 填进 [num_layers]=48 全索引固定地址表，
          每卡各一份完整全表副本；kernel 用全局 layer 直接索引 [l]、无 layer_local 偏移，
          不读 group、不分支；tau_layer[l] ≥ 0 且有限（§9.5 #7 / §5.5 Step 5 编译期断言）】
‖H‖_F      = sqrt(Σ_s ‖h_{ℓ,s}‖²)          4 流总 Frobenius
‖ΔH_pre‖_F = sqrt(Σ_s ‖Σ_j Δh_pre_{j,s}‖²)    4 流总 Frobenius（行 s = Σ_j Δh_pre_{j,s}）
s(l,t)     = min(1, ε‖H‖_F / ‖ΔH_pre‖_F)   ∈ (0,1]  【一个共享标量】
X          = s(l,t) · ΔH_pre                【堆叠矩阵；X_s = s·(Σ_j Δh_pre_{j,s})】
δ          = max(⟨X,A⟩_F − τ, 0) ≥ 0        【单一全局轴总投影；τ = tau_layer[l] 按层取值】
        ⟨X,A⟩_F = Σ_s⟨X_s, â_ℓ⟩            【层级单一标量，不是 per-unit 多轴】
Y_s        = X_s − δ·ω̃_s·â_ℓ                【层级 ω̃_s，与 unit 无关】
Y          ∈ ℝ^{4×2560} : 行 s = Y_s
‖Y‖_F      = sqrt(Σ_s ‖Y_s‖²)              4 流总 Frobenius
λ          = min(1, ε‖H‖_F / ‖Y‖_F)        【一个共享标量；禁止逐流各做 Projε】
Δh_final_s = λ · Y_s                        （Step 9 逐流写回）
ΔH_final ∈ ℝ^{4×2560} : 行 s = Δh_final_s
        ⇒ ‖ΔH_final‖_F = λ·‖Y‖_F ≤ ε‖H‖_F   （A10 无条件成立）
h'_{ℓ,s}   = h_{ℓ,s} + Δh_final_s
```

> **公式块 ≠ kernel 内联实现**：上面 `for j = 0..U_ℓ−1` 里的 `Δp_j` / `p_pre_j` / `p_tgt_j` / `Δp_eff_j` / `hit_*` **是数学定义，不是 kernel 里的内联公式**。kernel §5.4.1 Step 5/6 对每个 unit **调用 §5.5.1 `compose_step(p_dev_j, p_bar_j, inv_sigma_j, alpha_abs_j, g_j, clamp_lo_j, clamp_hi_j)` 一次产出全部五个输出**（实参全部取自 `InjectUnit[j]`；`compose_step()` 函数签名 7 参不变，形参名不带下标）（内部调 `clamp_step()`），**禁止另写内联 `Δp` / `p_pre` / `clamp()` 公式**（A19 ② 静态检查调用点 + `steer_scalar_cuda_test` 单元对拍）；CPU post-write 只调 `clamp_step()` 重算 `p_tgt`。A10 的 `ΔH_final` 与 Step 8 的 `â_ℓ` / `τ` / 层级 `ω̃_s` 均由 §5.4 `SteeringSpec` 下发，kernel 只读、不遍历 `U_ℓ` 个 unit 求平均。

- **【两套空间不可混用】**：以上 `ΔH_pre / H / A / X / Y / ΔH_final` **全是 `ℝ^{4×2560}` 堆叠矩阵**，`s` / `δ` / `λ` 是共享标量，**不存在 `Δh_pre = Σ_s Δh_pre_s` 这种单向量求和，也不写 `Σ_s Y_s = Y`**（`Y` 是矩阵、`Y_s` 是其第 s 行，二者唯一合法关系是 `‖Y‖_F = sqrt(Σ_s‖Y_s‖²)`）。反例（B_uniform，`ω̃_{j,s}=1/4`，`Δp_eff_j·v̂_j = a·â_ℓ`，`‖â_ℓ‖=1`）：堆叠 `‖ΔH_pre‖_F = sqrt(4·|a/4|²) = |a|/2`，而单向量和 `‖Σ_s Σ_j Δh_pre_{j,s}‖ = |a|`，**差 2 倍**；把堆叠口径算出的 `s` / `λ` 乘到单向量上，注入量会与 Step 7/9 的逐流写回完全不同。

- **【多 unit 口径：`â_ℓ` / `ω̃_s` / `δ` 的归属】**：`v̂_j` 是**各 unit 自己的 steer 方向**（§5.3 independent 模式 `v̂_a`/`v̂_b` 独立抽取、方向集 Gram–Schmidt 正交化只作用于 `{v̂_j}` 集合），只用于 Step 7 构造 `Δh_pre_{j,s}`；**`â_ℓ` 是全局 Assistant Axis 单一轴**（per-layer、来源 = `SteeringSpec.assistant_axis[l]` / GGUF key `assistant_axis.<l>` / §9.2 C 抽取 / `compat.assistant_axis_sha256`；层级唯一、与 unit 无关、`‖â_ℓ‖=1`），**只用于 Step 8 的 capping**，二者不是同一个量。`ω̃_{j,s}` 每 unit 一份；Step 8 用的是**层级 `ω̃_s = omega_tilde_layer[l][s] ≡ (1/U_ℓ)·Σ_{j∈layer l} ω̃_{j,s}`**（**CPU 编译期算好下发、kernel 只读不现算**；因每 unit `Σ_s ω̃_{j,s}≡1`，故层级 `Σ_s ω̃_s≡1`、`ω̃_s≥0`）。`δ = max(Σ_s⟨X_s,â_ℓ⟩−τ,0)` 是**沿单一全局轴的层级共享标量**（`τ = tau_layer[l]`，CPU 编译期按每层 group 填进 `[48]` 全索引表、每卡完整全表副本，kernel 用全局 `layer` 直接索引，§9.5 #7），`Y_s = X_s − δ·ω̃_s·â_ℓ` 与 unit 下标无关；`X_s = s·Σ_j Δh_pre_{j,s}` 已把多 unit 累加进第 s 行，故多 unit 下 `δ`/`ω̃_s`/`Y_s` 全部有唯一定义。**三个量的来源、存储、下发、标定、哈希绑定见 §9.2 C / §5.5 GGUF key / §5.4 `SteeringSpec` / §9.5 #7 / §9.3 `assistant_axis_sha256`**。**本期不做 per-unit 多轴 capping**；若未来改 per-stream / per-unit 方向集或 `ω̃` 分配，`A`/`δ`/`Y_s` 及 capping 恒等式须同版本重推。

- **`clamp_lo/hi` 是绝对投影边界 `p̄∓3σ`，在 Step 6 对【所有单元】使用**；边界形状由 §5.5 Step 3 编译期下发：`bit0=1`（bipolar 单轴）一侧置 `±INF`（哪侧有限见该步下发表）；`bit0=0`（independent / `g_a=1` 两支）**双侧有限 `p̄∓3σ`**——即 v2.0 directional `p′ ∈ p̄±3σ` 在此落实。**`bit0=0` 会把 `Δp_eff` 封顶在 `[−3σ,3σ]`（允许饱和，见 §9.5 #6 / A10）**。**`bit0` 是审计 / 编译期断言量，kernel Step 6 不读**（v3.7 处置 / A17）。
- **Step 4 不使用 `clamp_lo/hi`**，改用 `inv_sigma` 独立算出的 `lo_safe/hi_safe` 恒双侧恒有限边界。**Step 4 与 Step 6 在 `bit0=0` 时边界数值相同但作用对象不同**：Step 4 钳**输入**绝对投影 `p`，Step 6 钳**目标**绝对投影 `p_tgt`，二者不是冗余。
- **禁止 `p' = g·p`**（会把 `p̄_ℓ` 一起放大，偷偷混入加性偏置）。
- `α_abs = κ · α_norm · ‖h̄_{ℓ,group_resolved}‖`，**CPU `SteerCompiler` 算完下发**；`α_norm` / `g_raw` **由服务端 decider 经 `mapping_GA.json` 合成，客户端不传**（§5.5 / §6.4 / §10.2）。
- 多方向：本层一次性读取所有 `p_j`，把各 unit 的注入量**按流累加进 `ΔH_pre` 的第 s 行**（`ΔH_pre[s] = Σ_j ω̃_{j,s}·Δp_eff_j·v̂_j`，仍是 ℝ²⁵⁶⁰ 向量、按 unit 求和），**不对 4 个流求和**；`v̂_j` 是各 unit 的 steer 方向、方向集 Gram–Schmidt 正交化作用于该集合，**与 Step 8 的全局轴 `â_ℓ` 无关**；经 Step 8 一次性缩放为 `Δh_final_s` 后再逐流写回，禁止串行注入。
- **ε 约束**：4 流按 `‖ΔH_final‖_F = sqrt(Σ_s ‖Δh_final_{ℓ,s}‖²)` 与 `‖H‖_F = sqrt(Σ_s ‖h_{ℓ,s}‖²)` 比较，用 **`epsilon[group_resolved]`**（即 `InjectUnit.layer_group`；本字段值恒等于 §5.5 Step 0 的 `group_resolved`，全篇统一记作 `group_resolved`，结构体字段名保留 `layer_group`）。**Step 8 顺序写死（全部作用于【合成后的堆叠矩阵 `ΔH_pre ∈ ℝ^{4×2560}`】、共享标量）**：先首次 ε 缩放 `X = s·ΔH_pre`、再 Assistant Axis capping（`A` 行 s = `â_ℓ` 全局轴，来源 `SteeringSpec.assistant_axis[l]` / `assistant_axis.<l>`；`δ = max(⟨X,A⟩_F−τ,0)` 为**沿单一全局轴的总投影**，`τ = tau_layer[l]` 为 CPU 按每层填好、kernel 按 `layer` 索引的下发值；`Y_s = X_s − δ·ω̃_s·â_ℓ` 用**层级** `ω̃_s = omega_tilde_layer[l][s]`，CPU 编译期算好下发、kernel 只读）、**再做一次收尾 ε 投影** `λ = min(1, ε‖H‖_F/‖Y‖_F)`，`Δh_final_s = λ·Y_s`、`ΔH_final` 行 s = `Δh_final_s`。**`‖Y‖_F = sqrt(Σ_s‖Y_s‖²)` 是 4 流总 Frobenius、`λ` 是【一个】共享标量**：若逐流各以 `ε‖H‖_F` 为界会得到 `‖ΔH_final‖_F ≤ 2ε‖H‖_F`，A10 直接破；逐流 cap 也与「capping 作用于合成之后的 `ΔH_pre`」冲突（`max(⟨Σ_s X_s,â_ℓ⟩−τ,0) ≠ Σ_s max(⟨X_s,â_ℓ⟩−τ,0)`）。**capping 的范数变化（堆叠口径）**：`‖Y‖²_F = ‖X‖²_F − 2δ⟨Σ_s ω̃_s X_s, â_ℓ⟩ + δ²‖â_ℓ‖²Σ_s ω̃_s²`；B_uniform + `τ≥0` + `‖â_ℓ‖=1` 时非增，**一般 `ω̃_s` 偏斜时不保证非增** → A10 的 `λ‖Y‖_F ≤ ε‖H‖_F` **完全由收尾 `λ` 兜底**，不依赖 capping 的非增性、也不依赖 τ 符号（`τ≥0` / `‖â_ℓ‖=1` 仍作 capping 的编译期前提，不作范数断言依据）。**轮级 `epsilon_scale_factor` 归约的是【首次 ε 缩放比 `s`】，不含收尾 `Projε` 的 `λ`**；`λ` 不归约、不记字段、仅诊断。**`p_pre_j` 是钳位前目标绝对投影**：Step 6 缓冲每 token 每 unit 存 `p_pre_j`（**不存 `p_dev_j`**），kernel Step 5/6 由 §5.5.1 `compose_step()` 逐 unit 产出 `p_pre_j/p_tgt_j/Δp_eff_j/hit_*`，CPU post-write 用 `clamp_step()` 重算 `p_tgt`（零额外写入、缓冲仍 8B）；A9b ③a/③b 比两轮 `p_pre` 序列，不受 clamp 截断成常数的影响；**该序列的唯一数据源是 §9.6 离线标量回放器输出的 `replay_p_pre.jsonl`（逐行持久化、两轮对齐），线上 Step 6 缓冲不参与 A9b**。
- `g=1` **仅 gain 侧恒等**（`Δp = α_abs`；**`κ>0` 且 `α_norm≠0` 时非零** → add 侧仍生效，**`κ→0` 时为零**）。**`g_a=1` 档必须分两支**：① `g_raw_a=1` 且 `κ>0` → `α_abs≠0` → **注入不恒等**；② `κ→0` → `α_abs=0` → `Δp=0` → **整体恒等（唯一基线，不得划入「不恒等」）**。`0<g<1` 阻尼；零波动零输出。

### 5.3 对立向量抑制（**拍板 A：bipolar 保留 `g_a`**）

```
g_b = 1 / g_a        α_b = −k_add · α_a   (k_add 默认 1，per-preset 可覆盖)
```

| 模式 | 条件 | 合成 | 单元数 |
|---|---|---|---|
| `bipolar` | `⟨v̂_a,v̂_b⟩ ≤ −0.95` | **只保留单轴**：`g = g_a`（κ 收缩后，**不人为置 1**；`κ→0` 时自然 =1）；`g_a≠1` 时 `flags.bit0=1` 单侧 `p_clamp` 承担抑制，`g_a=1` 时退化 `bit0=0` 双侧有限 | **1 个**，`unit_role=0`、`opp_unit_index=-1` |
| `independent` | 其余 | 两项都算：A 单元 `unit_role=0`，B 单元 **`unit_role=1`**（`g_b=1/g_a`、`α_b=−k_add·α_a`）；`flags.bit0=0`，Step 6 双侧有限钳位 | **2 个**，互指 |

> **`g_a=1` 档两支 / 恒等口径（与 §0.1、§8、A9、附录 B 完全一致）**
> - **支① `g_raw_a=1` 且 `κ>0`**：`g_a = 1 + κ·0 = 1`，但 `α_abs = κ·α_norm·‖h̄‖ ≠ 0` → `Δp = α_abs ≠ 0` → **仅 gain 侧恒等，add 侧仍生效，注入不恒等**。§5.5 Step 3 走 `bit0=0` 双侧有限（`clamp_side=both`）。
> - **支② `κ→0`（任意 `g_raw_a`）**：`g_a = 1 + 0·(g_raw−1) = 1` **且** `α_abs = 0·α_norm·‖h̄‖ = 0` → `Δp = 0` → `p_tgt = p̄` → `Δp_eff = 0` → **注入整体恒等**。这是**唯一整体恒等基线**。
> - 两支同属 `clamp_side=both` / `bit0=0`，**均不进 A9/A9b 判据**。这与「`g = g_a` 不人为置 1」不矛盾：`g` 是**按公式自然**落到 1，不是被人为置 1。

**为什么不能重复计入（数学推导）**

严格共线时 `v̂_b = −v̂_a`，故 `Δp_b = −Δp_a`。若两项都算：

```
Δh_naive = (g_a−1)Δp_a·v̂_a + (g_b−1)Δp_b·v̂_b
         = (g_a−1)Δp_a·v̂_a + (1/g_a −1)(−Δp_a)(−v̂_a)
         = (g_a + 1/g_a − 2)·Δp_a·v̂_a
```

正确单轴应为 `(g_a − 1)·Δp_a·v̂_a`：

| `g_a` | 正确净增益 `g_a−1` | 重复计入 `g_a+1/g_a−2` | 结果 |
|---|---|---|---|
| 2 | 1.0 | **0.5** | **欠冲 / 自抵消** |
| 0.5 | −0.5 | **+0.5** | **符号翻转**（本该阻尼却变放大） |

所以重复计入的失效是**稀释甚至反向**，不是过冲。v3.1 的 `(g_a − 1/g_a)Δp` 是符号推导错误，**已作废**。结论「不重复计入」不变，理由为：**严格共线时两单元共享同一自由度，叠加会稀释/翻转净增益**。

> `1/g_a`、`−k_add·α_a`、单侧 clamp 边界**全部在 CPU `SteerCompiler`（§5.5 Step 3）展开成 flat `InjectUnit[]`**；kernel 不做配对查找、不做除法、不读 `k_add`，`pair_mode` 仅作审计。**B 单元是「对已收缩量的推导」，不是「对 raw 量再收缩」**——这是 §5.4.0 编译期断言按 `unit_role` 分支的根本原因。

### 5.4 SteerTable 契约（CPU 编译 / GPU 无状态）

```cpp
// include/strata/kernels/steer.hpp（新增；复用 cvec.hpp 注入点与 graph-safe 路径）
namespace strata::kernels {

// kernel 唯一输入。所有量由 CPU 合成完毕；不含 α_norm / κ / k_add / id 字符串 / w 张量 / g_a。
struct InjectUnit {
  int    layer;                 // 1..47；layer 0 无方向
  int    dir_slot;              // → COLD 期固定方向表 [max_dirs][48][2560]
  int    layer_group;           // 0=GDN, 1=QSA → 索引 epsilon[2]
                                // 【值恒等于 group_resolved】§5.5 Step 0 覆写；字段名保留
  float  alpha_abs;             // = κ · α_norm · ‖h̄_{ℓ,group_resolved}‖（primary）
                                // independent 的 B 单元 = −k_add · alpha_abs_a（derived）
  float  g;                     // = 1 + κ(g_raw−1)（primary）；B 单元 = 1/g_a；
                                // 【拍板 A】bipolar 单轴保留 g_a，不人为置 1
                                // （κ→0 时按公式自然 =1，不是被置 1）
  float  g_raw;                 // primary：decider 合成的 raw 增益（断言 A1 用）
                                // derived（unit_role=1）：【NaN 哨兵】
                                //   填 std::numeric_limits<float>::quiet_NaN()；
                                //   struct 保持 POD / 固定 GPU 地址，不引入 optional、不增 has 位；
                                //   断言只跑 unit_role==0，NaN 永不参与浮点比较；
                                //   审计序列化为 JSON null（§11），禁止填 0 / 1.0
  float  p_bar;                 // 该层该方向标定均值（标量）
  float  inv_sigma;             // 1/σ_ℓ。【Step 4 专用】独立算恒双侧安全边界
                                // lo_safe = p_bar − 3/inv_sigma, hi_safe = p_bar + 3/inv_sigma
                                // 不受 clamp_lo/hi 的单侧 ±INF 影响
  float  clamp_lo, clamp_hi;    // 【绝对投影边界 p̄∓3σ，Step 6 对【所有单元】使用】
                                // 【由 §5.5 Step 3 按 g_a 档在 CPU 编译期写死并下发】
                                //   bit0=1：一侧置 ±INF（哪侧有限见该步表，kernel 只读数值）
                                //   bit0=0：双侧有限 p̄∓3σ（v2.0 directional p′ 约束）
                                // 【kernel 只读这两个 float，clamp() 天然处理 ±INF；
                                //   不读取 bit0、不判断 g_a、不重算边界】
                                // Δp_eff = p_tgt − p_bar；不直接钳 Δh。
  float  write_weight[4];       // ω̃_s：4 条 hc 流各一个标量（CPU 下发）。
                                // 【兼作路径 B 降级的 ω_s 来源】
                                // 【B_uniform 时 CPU 必须填 {1/4,1/4,1/4,1/4}，
                                //   kernel 不做 fallback】（§5.4.1 Step 7 / §9.3）
  uint8  unit_role;             // 0=primary（bipolar 单轴 / independent A）
                                // 1=derived_opposite（independent B）
  uint8  flags;                 // bit0=one_sided_clamp 【仅审计 / 编译期断言，kernel 【不读取该位】】
                                //   =1 单侧 ±INF；=0 双侧有限 p̄∓3σ
                                //   （边界已编码在 clamp_lo/hi，kernel 无需此位分支）
                                //   【物理上在输入里】：flags 是 InjectUnit 成员，kernel 读 bit1
                                //   就读了这个 uint8；bit0 在内存中但不被任何 kernel 分支读取
                                // bit1=path_b 【kernel 读】路径 A/B 分支
                                // 【无 enabled 位】唯一开关是 SteeringSpec.enabled
  uint8  pair_mode;             // 0=bipolar, 1=independent（仅审计，kernel 不分支配对）
  int    opp_unit_index;        // bipolar = -1；independent = 配对单元索引（仅审计）
};

struct SteeringSpec {
  uint64_t request_id, agent_id, preset_version, rules_version;
  uint32_t n_units;
  bool     enabled;             // 【唯一权威】由 SteerAdapter::set_enabled() 驱动；
                                // false → kernel 整体不启动，无 unit 级开关
  float    epsilon[2];          // [0]=GDN, [1]=QSA，默认各 0.05（§9.5 #5）
  float    kappa;               // 【仅审计 + 编译期断言】kernel 不读，杜绝二次收缩
  // 【v3.16】Step 8 capping 三张固定地址表：均为 [num_layers]=48 全索引形状，
  //           CPU 侧保留权威全表副本，随 replicate_to_devices 每卡各放一份【完整全表副本】
  //           （与 CPU 侧逐 bit 一致；【不是紧凑 24 行】）；kernel 用 apply() 的
  //           【全局 layer】(1..47) 直接索引 [l]，只读、不遍历 unit、不读 group、不分支。
  //           【禁止 layer_local = layer − first_layer、不引入 first_layer 字段、
  //             不改 apply() 签名】：卡1 处理 layer 24..47 时 tau_layer[47] /
  //             assistant_axis[47] 合法、不越界（§2.3 / §5.5 / A14 / A17 静态检查）
  // 【v3.17】[48] 全表「无 unit 行 / layer 0 行」写死（主落点 §5.5 Step 5）：
  //   U_ℓ=0 的行（含 layer 0 与生产 5–8 层之外的所有层，§9.4）kernel 永不读
  //   （无 unit → Step 7/8 不在该层执行）；omega_tilde_layer 固定填 uniform
  //   {1/4,…} 哨兵（不写 0/0、全 48 行统一过 Σ_s≡1 / 非全零断言）；
  //   tau_layer 本就按 group_resolved 填、无 0/0；assistant_axis 的 layer 0 行
  //   固定置零、不读、不进 assistant_axis_sha256、loader 校验只覆盖 l∈[1,47]。
  //   【CPU 权威全表副本 = 48 行物理表（含哨兵/零行），哈希与逐 bit 一致口径见 §5.5】
   const float* assistant_axis;     // COLD 期固定 GPU 表 [num_layers][2560]（内容 COLD 期定死）：
                                    //   per-layer 单位轴 â_ℓ（‖â_ℓ‖=1），由 GGUF key
                                    //   assistant_axis.<l>（仅 l∈[1,47] 共 47 张量）加载；
                                    //   【v3.17】layer 0 行置零、不读、不进哈希、loader 豁免；
                                   //   【不占 dir_slot、不进 IdRegistry】（§9.2 C / §5.5）
   const float* omega_tilde_layer;  // COLD 期固定 GPU【地址】[num_layers][4]：
                                    //   层级 ω̃_s ≡ (1/U_ℓ)Σ_{j∈layer l} ω̃_{j,s}（U_ℓ≥1）；
                                    //   【v3.17】U_ℓ=0 行固定填 uniform {1/4,…}、不是 0/0；
                                    //   CPU 编译期按 layer 分组算好覆写（§5.5 Step 5）；
                                   //   【地址定死、内容每轮覆写，不是 COLD 期常量】
  const float* tau_layer;          // COLD 期固定 GPU【地址】[num_layers]=48（v3.15 改标量→表）：
                                   //   per-group 标定（calib.json 的 tau_gdn / tau_qsa，§9.5 #7），
                                   //   CPU 编译期按【每层】group_resolved 填好 tau_layer[l]：
                                   //     l 属 GDN 组 → tau_gdn；l 属 QSA 组 → tau_qsa；
                                   //   kernel 用 apply() 的 layer 取 tau_layer[layer]，
                                   //   【不读 group、不分支】（同请求可同时挂 GDN+QSA 两组）；
                                   //   【形状 [48] 全索引、每卡完整全表副本；全局 layer 直接索引，
                                   //     不减 first_layer、不做 layer_local】；
                                   //   τ_layer[l] ≥ 0 且有限，§5.5 Step 5 编译期断言
  // InjectUnit* units 指向 COLD 期 allowlist 内固定 GPU 地址
};

class SteerTable {
public:
  bool load(const std::string& gguf, int first, int last,
            int max_dirs, const IdRegistry& ids, std::string& err);
  bool replicate_to_devices(std::string& err);   // Layer Split：每卡各放一份 = 方向表 + Step 8 三张表
                                                //   （assistant_axis / omega_tilde_layer / tau_layer）；
                                                //   三张表均为 [num_layers]=48 全索引【完整全表副本】，
                                                //   与 CPU 侧权威全表逐 bit 一致；【不是紧凑 24 行】；
                                                //   kernel 用全局 layer 直接索引 [l]，不做 layer−first_layer
                                                //   （卡1 layer 24..47 索引合法，§2.3 / §5.5 / A14 / A17）
  void set_spec(const SteeringSpec& s);         // 每请求一次，同步所有设备：
                                                //   同步 spec 标量字段 + 三张表的【固定地址指针】，
                                                //   不拷贝表内容；τ 不再是每请求单标量
  void set_enabled(bool on);                    // 唯一权威设备开关（§10.0）
  bool enabled() const;
  void apply(float* R, int64_t layer, int64_t T, int64_t r_ld,
             const float* bo, int64_t bo_ld,
             const float* inj, int64_t inj_ld,
             bool write, void* stream);         // 签名对齐 cvec_apply；执行契约见 §5.4.1
};
}
```

#### 5.4.0 编译期断言集（**按 `unit_role` 分支**）

在 §5.5 Step 1/2 之后、下发 GPU 之前执行；**不是启动期**，每轮 CPU 合成后跑。

| 编号 | 作用域 | 断言 | tol |
|---|---|---|---|
| **A1** | `unit_role=0`（primary） | `\|g − 1\| = κ · \|g_raw − 1\|` | 1e-5 |
| **A2** | `unit_role=0`（primary） | `\|alpha_abs\| = κ · \|alpha_norm\| · ‖h̄_{ℓ,group_resolved}‖` | 1e-5 |
| **A3** | pair 级（仅 `independent`，A+B 成对校验**一次**） | `g_a · g_b = 1.0` | 1e-5 |
| **A4** | pair 级（仅 `independent`） | `alpha_abs_b = −k_add · alpha_abs_a` | 1e-5 |
| — | **`unit_role=1`（derived B）** | **豁免 A1 / A2**；仅由上表 A3 / A4 在 pair 级保证 | — |

**为什么必须豁免**：κ 收缩与「取倒数 / 乘 `k_add`」**不交换**。B 单元是**对已收缩量 `g_a`、`α_a` 的推导**，不是对另一组 raw 量再收缩：

```
例：g_raw_a = 2, κ = 0.8
    g_a = 1 + 0.8·(2−1) = 1.8        （A1 成立）
    g_b = 1 / 1.8 ≈ 0.5556           （正确推导）
    若误把 g_raw_b := 1/g_raw_a = 0.5 再套 A1：
      1 + 0.8·(0.5−1) = 0.6 ≠ 0.5556，差 0.0444 ≫ 1e-5 → 必然失败
    k_add ≠ 1 时 A2 同理：|α_b| = k_add·κ·|α_norm_a|·‖h̄‖ ≠ κ·|alpha_norm_b|·‖h̄‖
```

因此 **B 单元的 `g_raw` 无独立 raw 来源**：C++ 侧填 `quiet_NaN()` 哨兵（`unit_role=1` 已足以让所有断言 / kernel 跳过它，不增 `has` 位、不破坏 POD 与固定 GPU 地址）；**审计序列化为 `g_raw: null`**。**禁止填 0 或 1.0**——那会变成伪造值且 A1 恰好豁免不查。`alpha_norm` 同理不单列；`alpha_norm_set` / `g_raw_set` 审计只记 primary 的合成结果。A17 增加「derived 单元 `g_raw` 为 NaN 且审计为 `null`」校验。

> v3.1 的 `|g−1| ≤ (1−κ)·G·|z̃| + tol` 方向反了且误称启动期，v3.2 已改为等式；v3.4 进一步按角色分支。等价形式 `|g−1| = κ·G·|z̃|`（因 `g_raw = 1 + G·z̃`）对 primary 同样成立。

**graph-safe 约束**：`max_dirs`、`max_units`、`max_audit_gen_tokens` 在 COLD 期定死，方向表、units 数组、Step 6 审计缓冲一次性分配固定 GPU 地址；运行期只写值，不 realloc、不改 graph 形状。`enabled=false` 保持 cvec 已有的「只施加 pending residual write、bit-identical」性质。

#### 5.4.1 `apply()` 执行契约（§5.2 数学 → kernel 的桥梁）

**张量来源（不在 InjectUnit 里，全部复用 cvec_apply 已有入参 / 固定表 / CPU 下发值）**

| 量 | 路径 A（默认） | 路径 B 降级（`flags.bit1=1`） |
|---|---|---|
| `h_{ℓ,s}`（4 条 hc 流） | `R`，residual stack，布局 `R + t*r_ld`，`hc=4` 段 × `n_embd=2560` | 同左 |
| 逐元素 read gate `w_{ℓ,s}` | **`cvec_apply` 的 `inj` / `bo` 所在 fused hyper-connection read 路径** | **不使用** |
| `ω_s`（读侧标量聚合权重） | 不用（走 `h_agg` 逐元素聚合） | **`ω_s := write_weight[s]`**（CPU 下发） |
| **`v̂_j`（每 unit steer 方向）** | **`InjectUnit.dir_slot_j` → COLD 期固定方向表 `direction.<slot>.<l>`**（已单位化）；`U_ℓ` 个 unit 各一份，方向集 Gram–Schmidt 正交化 | 同左 |
| `ω̃_{unit,s}`（写回权重，Step 7） | **CPU 下发** `write_weight[4]`（每 unit 一份） | **同源** `write_weight[4]`；**`B_uniform` 时 CPU 已填 `{1/4,…}`，kernel 不做 fallback** |
| **`ω̃_s`（层级 write gate，Step 8）** | **`SteeringSpec.omega_tilde_layer[l][4]`**：CPU 编译期按 `layer` 分组算好写 COLD 期固定 GPU【地址】（内容每轮覆写），`U_ℓ≥1` 时 `ω̃_s ≡ (1/U_ℓ)Σ_{j∈layer l} ω̃_{j,s}`；**【v3.17】`U_ℓ=0` 行（含 layer 0）固定填 uniform `{1/4,…}`、不是 `0/0`，kernel 永不读该行、全 48 行统一过 `Σ_s≡1` / 非全零断言**（§5.5 Step 5 主落点）；**每卡各一份 `[48]` 全索引完整全表副本**（`replicate_to_devices`）；**kernel 只读、不遍历 unit、不现算**（§5.5 Step 5 / A17 静态检查） | 同左 |
| **`â_ℓ`（全局 Assistant Axis，Step 8）** | **`SteeringSpec.assistant_axis[l]`**：COLD 期固定 GPU 表（内容 COLD 期定死），由 GGUF key `assistant_axis.<l>` **仅 `l∈[1,47]` 共 47 个张量**加载（per-layer、‖â_ℓ‖=1）、**每卡各一份 `[48]` 全索引完整全表副本**；**【v3.17】layer 0 行固定置零、不读、不进 `assistant_axis_sha256`、loader 缺失 / 单位化校验只覆盖 `l∈[1,47]`**（§5.5 Step 5 / §9.3 / A14）；**与 `v̂_j` 不同源、不占 `dir_slot`**（§9.2 C / §5.5） | 同左 |
| **`τ`（capping 阈值，Step 8）** | **`SteeringSpec.tau_layer[l]`**（`[num_layers]=48` 全索引固定地址表，v3.15 改标量→表）：CPU 编译期按**每层** `group_resolved` 从 `calib.json` 的 `tau_gdn`/`tau_qsa`（**v3.17：`= max(0, p99(Q_g))`、两桶独立**）填好 `tau_layer[l]`、**每卡各一份 `[48]` 完整全表副本**；`U_ℓ=0` 空行照填、无 `0/0`、kernel 不读；kernel 用 `apply()` 的**全局 `layer` 直接索引 `[l]`、不做 `layer_local` 偏移**（卡1 `layer 47` 不越界），**不读 group、不分支**；`tau_layer[l] ≥ 0` 且有限由 §5.5 Step 5 编译期断言（**τ=0 合法**，§9.5 #7） | 同左 |
| `lo_safe_j/hi_safe_j`（Step 4） | **`p_bar_j ± 3/inv_sigma_j`**（每 unit 一份），恒双侧、恒有限 | 同左 |
| `clamp_lo_j/hi_j`（Step 6） | **由 §5.5 Step 3 在 CPU 编译期按每 unit 写死并下发（含 ±INF）；kernel 只读这两个 float** | 同左 |
| `flags.bit0` | **kernel 不读取该位**（物理上随 `InjectUnit` 在输入里，但 Step 3–9 无任何对 bit0 的掩码 / 分支读取）：仅审计 / 编译期断言用 | 同左 |
| `p̄_j, α_abs_j, g_j, ε` | `InjectUnit[j]` / `SteeringSpec`（每 unit 一份，§5.4.1 Step 4–6） | 同左 |

> **【v3.15】本节只保留上面这一张「张量来源」表**：v3.14 补新表时旧表（单数 `v̂` / `ω̃_s` 被标成 Step 7 写回权重 / 无 `â_ℓ`/`τ`/层级 gate 行）未删，两套口径会让实现者分叉，旧表已整表删除。

> **P1 必验依赖**：确认 cvec-hooks 的 fused read 是否**暴露逐元素 `w_{ℓ,s}`**。
> - 暴露 → `projection_path = "A"`，路径 A 成立。
> - **只暴露标量 write gate（或不暴露 read gate）→ 切 `"B_write_weight"`**：路径 B **不依赖 read gate**（`ω_s` 改取 `write_weight[s]`）。
> - write gate 归一化值也不可用 → `"B_uniform"`：**CPU 直接把 `write_weight[4]` 填成 `{1/4,1/4,1/4,1/4}` 下发**，读写同源，kernel 不做 fallback。
>
> 三档写进 `compat.json.projection_path`，`§9.5 #1` 定稿与 A17 按此验收。

**每层、每 token、每个 unit 的执行顺序（写死，不得改序）**

```
 1. 若 SteeringSpec.enabled == false → 本层所有 units 整体跳过
    （由 SteerAdapter::set_enabled(false) 在 kernel 启动前短路；
     不存在 unit 级 enabled，禁止 set_enabled(true) 却静默跳过某个 unit）
 2. 取 4 条流 h_s；路径 A 另取逐元素 read gate w_s
 3. 求标量投影（本步是 kernel 唯一读 flags 的地方：只读 bit1 判路径）：
      // 【h_agg 聚合一次、所有 unit 共用；投影【逐 unit】各求一个标量 p_j】
      // 【U_ℓ = 本层 unit 数；v̂_j 来自 InjectUnit.dir_slot_j → 方向表】
      flags.bit1 == 0 (路径 A) :
          W = Σ_s w_s + δ ;  h_agg = (Σ_s w_s ⊙ h_s) ⊘ W
          for j = 0..U_ℓ−1 :  p_j = ⟨h_agg, v̂_j⟩
      flags.bit1 == 1 (路径 B) :
          ω_s = write_weight[s]
          for j = 0..U_ℓ−1 :  p_j = Σ_s ω_s ⟨h_s, v̂_j⟩ / (1 + δ)
     【Σ_s ω_s ≡ 1（§5.5 Step 5 写死），分母恒 1+1e-6；与 §5.2 路径 B / 本步同口径】
     【p_j 恒为标量，U_ℓ 个 unit 得到 U_ℓ 个标量；两条路径同一 apply()、同一 graph 形状】
     【p_j 是 steer 前输入投影，不随 g_a 变化；A9/A9b 不拿它当判据，只作自变量对照】
 4. 输入侧数值安全（【恒双侧、恒有限】，与 clamp_lo_j/hi_j 的 ±INF 无关）：
      for j = 0..U_ℓ−1 :
          lo_safe_j = p_bar_j − 3/inv_sigma_j
          hi_safe_j = p_bar_j + 3/inv_sigma_j
          p_dev_j   = clamp(p_j, lo_safe_j, hi_safe_j)
     【钳的是各 unit 的输入绝对投影 p_j；p_bar_j / inv_sigma_j 取自 InjectUnit[j]】
 5. 合成（不内联）：Δp_j / p_pre_j 由 Step 6 的 compose_step() 一次产出
 6. 目标侧钳位（【所有单元均执行，无旁路】）——【kernel 侧真实调用点】：
      // 直接调 §5.5.1 compose_step()，kernel 与
       // §9.6 回放器【共用同一份 __host__ __device__ 源码】
       //   （A19 ②：调用点静态检查 + steer_scalar_cuda_test 函数级单元对拍）。
       // 【CPU 编译 / GPU 无状态】clamp_lo_j / clamp_hi_j 已由 §5.5 Step 3 按每 unit
       // 的 g_a 档在 CPU 编译期写死并下发；±INF 已编码在这两个 float 里。
      // kernel 只读这两个 float；【不读取 bit0、不判断 g_a、不重算边界、
      // 不读 g_raw】（InjectUnit 无 g_a；derived 的 g_raw 是 NaN；
      // bit0 仅审计/断言用）。compose_step() 的 g 入参是 InjectUnit 下发的
      // 【折算后增益 g = 1+κ(g_raw−1)】，不是 g_raw，不违反本条。
       // kernel 手里有全部 7 个入参（均取自 InjectUnit[j]）：p_dev_j(Step 4) /
       // p_bar_j / inv_sigma_j / alpha_abs_j / g_j / clamp_lo_j / clamp_hi_j；
       // Step 4 的 lo_safe_j/hi_safe_j 在 compose_step() 内对 p_dev_j 幂等重算一次。
        for j = 0..U_ℓ−1 :   // 【每个 unit 各调一次 compose_step()】
          (p_pre_j, p_tgt_j, Δp_eff_j, hit_lo_j, hit_hi_j) =
              compose_step(p_dev_j, p_bar_j, inv_sigma_j, alpha_abs_j, g_j,
                           clamp_lo_j, clamp_hi_j)   // 【7 参不变，实参取自 InjectUnit[j]】
        //   ↑ 内部调 clamp_step(p_pre_j, clamp_lo_j, clamp_hi_j) 得 p_tgt_j / hit_lo_j /
        //     hit_hi_j；【A19 ① 的 kernel 侧调用点即在此（经 compose_step 间接）】。
        //   p_pre_j 不截断；Δp_eff_j = p_tgt_j − p_bar_j 供 Step 7 回写；
       //   hit_lo_j/hit_hi_j 直接写下方 2×bool 缓冲（不再另算一遍）。
      //   【禁止在本步另写内联 Δp/p_pre/clamp() 公式】——会与 compose_step
      //     分叉，使 A19 ①② 空判（v3.12 的错，见 v3.13 处置 1 / A19 ②）。
      // 【审计采集点】COLD 期按 max_units × max_audit_gen_tokens 定死固定地址缓冲：
       //   kernel 每 token 每 unit 只写 1×float(p_pre_j) + 2×bool（hit_lo_j / hit_hi_j
       //   均取自该 unit 的 compose_step() 输出），对齐 8B；【p_tgt 由 post-write 用
       //   clamp_step(p_pre_j, clamp_lo_j, clamp_hi_j) 重算，不另占槽、不扩缓冲】。
      //   max_units=64 → 512B/token，
      //   max_audit_gen_tokens=4096 → 2MiB **/ 卡**（Layer Split 每层只在对应卡执行，§2.3）。device store 与 decode 计算重叠，
      //   已并入 §4.1「clamp / 合成 / audit 写入 <0.5ms」行，不新增关键路径项。
      //   超出容量的 token【不写入】：置 audit_truncated=true + audit_overflow_tokens，
      //   该轮【不进 A9/A9b 样本】（不静默截断造成假通过，§4.4 / §11 / §13）。
       //   post-write 异步汇总：clamp_step(p_pre_j,clamp_lo_j,clamp_hi_j) → d_neg / d_pos；
      //   【线上缓冲不参与 A9b】：A9b ③a/③b 的唯一数据源是 §9.6 离线标量
      //   回放器输出的 replay_p_pre.jsonl（逐行持久化、两轮按 unit_key/token_idx
      //   对齐）；本缓冲是 COLD 固定 GPU 地址、下一轮覆盖，只供 A9 ① /
      //   d_neg/d_pos / clamp_hit_*（§11）；【线上不产 replay_p_pre_abs_dev】。
      //   CPU post-write 用 §5.5.1 clamp_step(p_pre, clamp_lo, clamp_hi) 重算
      //   p_tgt，与 kernel 内 compose_step()（经 clamp_step()）数值恒等
      //   （A9 ① / A19 ①；【编译前提见 §5.5.1】）。缓冲【不存 p_dev】，
      //   【不调 compose_step()、不反推 p_dev（g=1 会除零）】；hit_lo/hit_hi
      //   已在本缓冲 2×bool 里，clamp_step() 只作口径校验。
      //   clamp_lo/hi 按本轮 g_a 由 §5.5 Step 3 下发。
      //   clamp_hit_neg / clamp_hit_pos / clamp_hit_both / clamp_hit_sat /
      //   clamp_hit_pos_upper 全部由同一 2×bool 导出（§11）；
      //   【零额外 per-token 写入】，
      //   不占 TTFT、不改变 graph 形状。
      // 【g_a=1 档两支，均 bit0=0、clamp_side=both、不进 A9/A9b 判据】：
      //   ① g_raw_a=1 且 κ>0 → α_abs≠0 → Δp=α_abs≠0 → 仅 gain 侧恒等，注入不恒等；
      //   ② κ→0 → α_abs=0 → Δp=0 → Δp_eff=0 → 注入整体恒等（唯一基线）。
      //   【不得把 κ→0 划入「不恒等」】。
 7. 回写各流（缩放前）： Δh_pre_{j,s} = ω̃_{j,s}·Δp_eff_j·v̂_j
     （每 unit 每流一个 ℝ²⁵⁶⁰ 向量；v̂_j 是该 unit 的 steer 方向）
     【kernel 不做 fallback；B_uniform 的 uniform 权重已由 CPU 在编译期填好】
      【§5.5 Step 5 编译期写死每 unit Σ_s ω̃_{j,s} ≡ 1 且 ω̃_{j,s} ≥ 0
        （拦截 Σ≠1 / 负值 / 全零），并断言【层级】ω̃_s ≡ (1/U_ℓ)Σ_j ω̃_{j,s}
       满足 Σ_s ω̃_s ≡ 1；不是 COLD 期常量，由 §5.5 Step 5 每轮计算】
      【4 个 Δh_pre_s = Σ_j Δh_pre_{j,s} 是【堆叠矩阵 ΔH_pre 的 4 行】，
       只按 unit 累加进第 s 行，不对 4 流求和】
     【v̂_j ≠ 全局轴 â_ℓ：â_ℓ 只用于 Step 8 capping（§5.2 多 unit 口径）】
 8. 本层所有 units 的 Δh_pre_{j,s} 按流累加进【堆叠矩阵】
     ΔH_pre ∈ ℝ^{4×2560}（行 s = Σ_j Δh_pre_{j,s}；禁止串行注入
    污染后续 p），【只按 unit 累加进第 s 行，不对 4 流求和】；
     H（行 s = h_s）、A（行 s = â_ℓ，全局 Assistant Axis 单一轴，层级唯一、
     ‖â_ℓ‖=1，≠ 各 unit 的 v̂_j）同形状。
      【â_ℓ / τ / 层级 ω̃_s 三个量的来源全部 CPU 下发、三张表均为
        【[num_layers]=48 全索引、每卡各一份完整全表副本】
        （§5.4 SteeringSpec / §5.4.1 张量来源表 / replicate_to_devices；
         kernel 用全局 layer 直接索引 [l]、不做 layer_local 偏移，卡1 layer 47 不越界）：
        【v3.17】U_ℓ=0 行（含 layer 0）kernel 永不读：omega 填 uniform
        {1/4,…} 哨兵、tau 按 group 填、assistant_axis layer 0 置零；
        三表全 48 行均有确定值、无 0/0、无 NaN（§5.5 Step 5 主落点）；
       â_ℓ = assistant_axis[l]（COLD 期固定 GPU 表，内容 COLD 期定死，
       GGUF key assistant_axis.<l>，§9.2 C 抽取，进 compat.assistant_axis_sha256）；
        τ = tau_layer[l]（[num_layers]=48 全索引固定地址表，CPU 编译期按【每层】
       group_resolved 从 tau_gdn/tau_qsa 填好，kernel 用 apply() 的 layer 索引，
       不读 group、不分支，§9.5 #7，τ≥0 且有限）；
       ω̃_s = omega_tilde_layer[l][s]（CPU 编译期按 layer 分组算好，内容每轮覆写）】
     然后对整个堆叠矩阵做三步、共享标量：
       ‖H‖_F      = sqrt(Σ_s ‖h_s‖²) ; ‖ΔH_pre‖_F = sqrt(Σ_s ‖Σ_j Δh_pre_{j,s}‖²)
      s(l,t)     = min(1, epsilon[group_resolved]·‖H‖_F/‖ΔH_pre‖_F) ∈ (0,1]
       X          = s(l,t) · ΔH_pre                  // 堆叠，X_s = s·(Σ_j Δh_pre_{j,s})
        δ          = max(⟨X,A⟩_F − τ, 0) ≥ 0         // 【单一全局轴总投影；τ = tau_layer[l] 按层取值】
           ⟨X,A⟩_F = Σ_s⟨X_s, â_ℓ⟩                  // 层级共享标量，无 unit 下标
       ω̃_s        = omega_tilde_layer[l][s]         // 【CPU 下发】；kernel 只读、
                                                    // 不遍历 unit、不现算；Σ_s ω̃_s ≡ 1
       Y_s        = X_s − δ·ω̃_s·â_ℓ                 // 与 unit 无关，多 unit 唯一定义
      ‖Y‖_F      = sqrt(Σ_s ‖Y_s‖²)                 // 【4 流总 Frobenius】
      λ          = min(1, epsilon[group_resolved]·‖H‖_F / ‖Y‖_F)
      Δh_final_s = λ · Y_s                          // 逐流写回，禁止逐流各 Projε
      ΔH_final   ∈ ℝ^{4×2560} : 行 s = Δh_final_s
      → 【顺序写死】先首次 ε 缩放、再单一全局轴总投影 capping、再收尾 ε 投影。
        【禁止把 ΔH_pre 写成 Σ_s Δh_pre_s 的单向量、也禁止写 Σ_s Y_s = Y】：
        ΔH_pre / H / A / X / Y / ΔH_final 全是 4×2560 堆叠矩阵，Y_s 是 Y
        的第 s 行，二者唯一合法关系是 ‖Y‖_F = sqrt(Σ_s‖Y_s‖²)。
        B_uniform 下 ‖ΔH_pre‖_F = |a|/2 而单向量和范数 = |a|，差 2 倍，
        混用会让 s/λ 乘到错误对象、注入量与 Step 7/9 不一致。
        capping 的 ‖Y‖²_F = ‖X‖²_F − 2δ⟨Σ_s ω̃_s X_s, â_ℓ⟩ + δ²‖â_ℓ‖²Σ_s ω̃_s²：
        B_uniform + τ≥0 + ‖â_ℓ‖=1 时非增，一般 ω̃_s 偏斜时不保证非增；
        【为不依赖该前提，收尾 λ 无条件兜底】。
        若逐流各以 ε‖H‖_F 为界 → ‖ΔH_final‖_F ≤ 2ε‖H‖_F，A10 直接破；
        若逐流 cap → max(⟨ΣX_s,â_ℓ⟩−τ,0) ≠ Σ max(⟨X_s,â_ℓ⟩−τ,0)，与
        §5.2「capping 作用于合成之后的 ΔH_pre」冲突。【本步两种写法都禁止】。
        ⇒ ‖ΔH_final‖_F = λ·‖Y‖_F ≤ ε‖H‖_F 无条件成立（A10）。
         s(l,t) / δ / λ 均为【每层每 token 一个标量】，不是每 unit / 每流。
         【kernel 侧不遍历 U_ℓ 个 unit 求平均】：层级 ω̃_s 由 CPU 编译期算好下发，
           Step 8 只读 omega_tilde_layer[l][s] / assistant_axis[l] / tau_layer[l]
           三张【每卡各一份 `[48]` 全索引完整全表副本】的固定地址表
           （kernel 用全局 layer 直接索引 [l]、不做 layer_local 偏移，
            卡1 layer 47 不越界；不读 group）；
         该读并入既有 <0.5ms 行、不新增关键路径项（§4.1 / §2.3 / A17 静态检查）。
        【本期不做 per-unit 多轴 capping】；改 per-stream / per-unit 方向集
        须同版本重推 A / δ / Y_s（§5.2 多 unit 口径）。
      【directional 投影约束已在 Step 6 落实，本步不重复施加】；此处只做范数
      缩放、总投影 capping 与收尾 ε 投影，均作用于合成后的【堆叠矩阵】。
      【s(l,t) 是 GPU 内标量，CPU 侧靠 2 个固定地址标量 atomic 归约拿到】：
        COLD 期分配 uint32 eps_min_bits / eps_trigger_count（每卡一份，§2.3）；
        CPU 每轮 set_spec 重置为 eps_min_bits = __float_as_uint(1.0f)=0x3F800000、
        eps_trigger_count = 0。Step 8 每 (layer, token) 一次：
          atomicMin(&eps_min_bits, __float_as_uint(s(l,t)))
              // s∈(0,1] 恒正，IEEE754 正浮点位序与数值序一致 → uint atomicMin
              // 等价于 float 取最小；禁止 s=0/NaN/负（‖ΔH_pre‖_F=0 时 s=1）
          if (s(l,t) < 1) atomicAdd(&eps_trigger_count, 1)
        → 【每 (layer,token) 至多两次 atomic：1 次必做 atomicMin + 仅 s<1 时
            1 次条件 atomicAdd，落在 2 个固定地址标量，不是 per-token 缓冲
            写入】；不扩 8B→12B 的缓冲槽，但确实新增 2 个固定地址 device
            标量 + 上述 atomic，开销并入 §4.1 既有 <0.5ms 行、不新增关键路径项。
        t4 post-write 由 CPU 读回【两卡各自的一组标量并合并】（Layer Split 每卡
        只归约自己那 24 层，§2.3）：
          epsilon_scale_factor = min( __uint_as_float(卡0.eps_min_bits),
                                      __uint_as_float(卡1.eps_min_bits) )  未缩放=1.0
          epsilon_scale_triggered_count = 卡0.eps_trigger_count + 卡1.eps_trigger_count
        写 audit_logs.jsonl 行。【该归约只计【首次 ε 缩放比 s】，不含收尾
        Projε 的 λ；lambda 不归约、不记字段、不加 atomic，仅诊断】。
        A17 静态检查该归约存在且每轮被重置。
      【d_neg/d_pos 是 Step 6 目标绝对投影的偏离量，与 ΔH_final 不同量纲 /
        不同对象，中间还隔 ε 缩放与 capping ——【无可靠换算关系】】；
      轮级 epsilon_scale_factor【仅作诊断、不用于任何逐样本换算】。
      A10 的最终幅度断言【直接测 ΔH_final】，不靠这个轮级标量反推。
 9. h'_s = h_s + Δh_final_s     （写回 Step 8 缩放+capping+【收尾 ε 投影】【后】的最终值）
```

**顺序理由**：Step 4 用 `inv_sigma` 独立算**恒双侧恒有限**边界钳**输入**绝对投影 `p` → Step 5 合成 → Step 6 **对所有单元**钳**目标**绝对投影 `p_tgt`（**边界由 §5.5 Step 3 编译期下发，kernel 只读 `clamp_lo/hi` 两个 float；kernel 不读取 `bit0`、不判断 `g_a`、不重算**）→ Step 7 回写 → Step 8 范数 ε。Step 4 与 Step 6 在 `bit0=0` 时边界数值相同但**作用对象不同（输入 vs 目标）**，不是冗余；**不直接钳 `Δh`、不设独立 `Δp` 钳位区间、无旁路**。

### 5.5 `SteerCompiler`、`IdRegistry`、GGUF 命名

**`SteerCompiler`（CPU 侧，每轮 <0.5ms）**

```
输入（【全部服务端生成，客户端不传】）：
  {α_norm_j, g_raw_j}
       ← decider 输出 {P_q, u_q} → μ, κ → mapping_GA.json（v2.0 §8.2 的 G/A 映射）
         【§6.4 t0+ 的 CPU 闭环；§10.2 标准请求体不含任何系数】
  κ    ← decider 不确定性收缩；
         【debug 覆盖样本】← coeff_override.kappa（默认 1.0，§10.2.1），
                            此时不走 decider，coeff_source = "debug_override"
  pairs.json / calib.json / mapping_GA.json
  preset(k_add, epsilon[2]) / IdRegistry
  compat.qsa_layer_indices（layer_group 权威覆写，§10.2）

 0. 层组权威解析（【先于任何 ‖h̄‖ 取值】）：
      group_resolved = (layer % 4 == 3) ? QSA : GDN    // 等价查 compat.qsa_layer_indices
      【pairs.json 的 layer_group 是离线标定扫描建议，不参与运行时取值、
        不约束可选层、不产生 400、不进 dir_registry_sha256、不触发重标】；
        calib.json 按层存储，故任何层用该层自己的 ‖h̄‖/p̄/σ/ε 都合法。
        只在审计记 pair_declared_group 与 group_resolved 供对照。
      客户端请求体的 layer_group 只记 audit.layer_group_requested，
      覆写后【照常处理该层，不丢弃、不 400】：
        例 client 传 "QSA" + layer=32 → resolved=GDN，用 GDN 的 ‖h̄‖/p̄/σ/ε；
        例 client 在 layer=30 注入 valence_pos → resolved=GDN，
           pair 声明的 "QSA" 只是当初扫描组，不构成冲突、不拦截。
      写 audit.layer_group_resolved；InjectUnit.layer_group = group_resolved
 1. κ 收缩（唯一一次，gain 侧，仅 primary）： g_a = 1 + κ·(g_raw_a − 1)
 2. α 侧同样施加 κ（v2.0 §8.2，仅 primary）：
      α_a = κ · α_norm_a · ‖h̄_{ℓ,group_resolved}‖
    【α_norm 定义上不含 κ；κ→0 时 α→0，add 侧也回恒等 —— 唯一整体恒等基线】
 3. 对每个配对（mode 来自 pairs.json 的 cos 离线判定，preset 提供 k_add）：
      【本步是唯一决策点】CPU 编译期按 g_a 档写死 clamp_lo/hi 并下发；
      flags.bit0 同批写，但【仅作审计 / 编译期断言，kernel Step 6 不读】。
      §5.4.1 Step 6 只读 clamp_lo/hi 两个 float，不判断 g_a、不重算、不读 bit0。
      【同 pair 的 A/B 单元必须挂同一层 l】（§5.2 单次合成）；本步编译期校验
      layer 一致，不一致则拦截 —— 由此 group_resolved 天然相同，§9.4 同组约束落成。

      g_a 档         | bit0(审计) | clamp_lo      | clamp_hi      | clamp_side（审计派生）
      ---------------+------------+---------------+---------------+----------------------
      g_a > 1 放大   |  1         | p̄−3σ 【有限】 | +INF          | neg_finite（负侧有限）
      g_a < 1 阻尼   |  1         | −INF          | p̄+3σ 【有限】| pos_finite（正侧有限）
      g_a = 1 支①    |  0         | p̄−3σ 【有限】 | p̄+3σ 【有限】| both（双侧有限）
      g_a = 1 支②    |  0         | p̄−3σ 【有限】 | p̄+3σ 【有限】| both（双侧有限）
      independent    |  0         | p̄−3σ 【有限】 | p̄+3σ 【有限】| both（双侧有限）
      支① = g_raw_a=1 且 κ>0（α_abs≠0，注入不恒等）；支② = κ→0（α_abs=0，整体恒等）

      independent →
        A 单元：unit_role=0，g=g_a，alpha_abs=α_a，g_raw=g_raw_a，
                bit0=0，clamp 双侧有限
        B 单元：unit_role=1，【由已收缩量推导】
                  g_b = 1/g_a，alpha_abs_b = −k_add · α_a，
                  【g_raw = quiet_NaN() / alpha_norm 不单列】，
                  豁免 A1/A2（§5.4.0），由 A3/A4 在 pair 级校验，
                  bit0=0，clamp 双侧有限
      bipolar     → 【拍板 A】只生成 1 个单轴单元：
                     unit_role=0，g = g_a（保留增益，不人为置 1）、
                     alpha_abs = α_a、opp_unit_index=-1；
                     按上表下发 clamp_lo/hi 与 bit0：
                       g_a>1 → clamp_lo = p̄−3σ 有限、clamp_hi=+INF（neg_finite）
                       g_a<1 → clamp_lo = −INF、clamp_hi = p̄+3σ 有限（pos_finite）
                       g_a=1 → bit0=0，双侧有限 p̄∓3σ（两支见上，均不进 A9/A9b）
 4. clamp_lo/hi = p̄ ∓ 3σ（绝对投影边界，Step 6 对所有单元用）；
    【Step 4 的恒双侧边界由 inv_sigma 独立算，不复制这里的 ±INF】
 5. write_weight[4] = ω̃_{unit,s}（【每 unit 一份】write gate，CPU 算）；
     【写死每 unit Σ_s ω̃_{unit,s} ≡ 1 且 ω̃_{unit,s} ≥ 0；B_uniform 时每 unit
        均填 {1/4,1/4,1/4,1/4}】
      【层级 write gate（Step 8 用，与 unit 无关）——【写死 CPU 算好下发】：
         U_ℓ = 本层 unit 数（按 InjectUnit.layer 分组计数，CPU 侧完成）；
         U_ℓ ≥ 1：omega_tilde_layer[l][s] ≡ (1/U_ℓ)·Σ_{j∈layer l} ω̃_{j,s}；
         U_ℓ = 0（含 layer 0 与所有不在扫描集 / 生产 5–8 层之外的层，§9.4）：
           【v3.17 写死】固定填 uniform 哨兵 {1/4,1/4,1/4,1/4}，不写 0/0、不留 NaN；
           这些层不挂 unit → Step 7/8 不在该层执行 → 【kernel 永不读该行】；
           uniform 使【全 48 行】统一满足 Σ_s ω̃_s ≡ 1、ω̃_s ≥ 0、非全零，
           A17 编译期断言【无需为空行开豁免分支】，也不会因全零被拦截而
           拒绝加载并降级恒等（避免 P2 加载假失败，A18 同口径）；
         CPU 编译期算好后写入【COLD 期固定 GPU 地址】SteeringSpec.omega_tilde_layer，
         形状恒 [num_layers]=48 全索引、每卡各一份完整全表副本（不是紧凑 24 行）；
         因每 unit 均 Σ_s ≡ 1 且空行 uniform 也 Σ_s ≡ 1，故【全 48 行】
         层级 Σ_s ω̃_s ≡ 1 且 ω̃_s ≥ 0 恒成立】
      【omega_tilde_layer_sha256 = sha256(本轮 [48][4] CPU 侧权威全表，
         含 uniform 空行)：口径单一、无排除逻辑；A14 每卡逐 bit 一致检查的
         也是这张完整 [48][4] 表（§10.5 / §11 / A14）】
      【kernel 侧【禁止】遍历 U_ℓ 个 unit 求平均、禁止现算】：Step 8 只读
         omega_tilde_layer[l][s]（§5.4.1 Step 8 / A17 静态检查）；这是本期二选一
         选定的【CPU 下发】分支，不留在 kernel 里两边各写一遍】
      【§5.4.1 Step 8 的 Y_s = X_s − δ·ω̃_s·â_ℓ 用【层级】ω̃_s 与【全局轴】â_ℓ，
         分母恒为 1、与 unit 无关，多 unit 无 0 / 负 / 取哪一份的歧义】
       【编译期拦截：任一 unit Σ_s ω̃_{unit,s} ≠ 1（含全零）/ 任一 ω̃_{unit,s} < 0，
         并断言【全 48 行】层级 Σ_s ω̃_s ≡ 1（空行 uniform 也过）；不是 COLD 期常量】
       【τ 的编译期落点（v3.15，与 omega_tilde_layer 同一步；v3.16 曾误滚动、v3.18 回指）：
          对每一层 l：tau_layer[l] = (l ∈ GDN 组 ? calib.tau_gdn : calib.tau_qsa)；
          tau_layer 本就按 group_resolved 填、与 U_ℓ 无关，U_ℓ=0 空行照填、
          无 0/0、断言覆盖全 48 行、kernel 不读空行；
          断言 tau_layer[l] ≥ 0 且有限（非 NaN / ±INF），否则拒绝加载并降级恒等；
          CPU 按【每层】group_resolved 填好写 COLD 期固定 GPU 地址，形状恒
          [num_layers]=48 全索引、每卡各一份完整全表副本（不是紧凑 24 行）；
          【v3.17 消歧】omega_tilde_layer[48][4] 的 CPU 侧权威全表副本用于
          omega_tilde_layer_sha256 / 审计 / 每卡下发；tau_layer 自己【另有一份】
          CPU 侧权威全表副本用于 A14 逐 bit 一致——两者是【两张不同的表、
          不是「同一份」】；
          kernel 用 apply() 的【全局 layer】直接索引 tau_layer[l]，不做
          layer_local = layer − first_layer、不引入 first_layer 字段；
          不读 group、不分支（卡1 layer 47 合法）。
          （§9.5 #7 / §5.4 SteeringSpec / §2.3 / A14 / A17 静态检查单列该项）】
      【assistant_axis 的 layer 0 行（v3.17 写死）：GGUF 只提供 l∈[1,47] 共
         47 个张量，layer 0 行由 loader / CPU 侧显式填 2560 个 0.0f 置零；
         kernel 永不读、不进 assistant_axis_sha256（**【v3.18】哈希对象 = 47 张量 + τ + `tau_calib_meta_sha256`**，§9.3 / §10.5）、
         loader 缺失 / ‖â_ℓ‖=1 单位化校验【只覆盖 l∈[1,47]】、layer 0 豁免；
         A14 逐 bit 一致检查的是【48 行物理全表副本（含 layer 0 零行）】，
         与 assistant_axis_sha256 的哈希对象是两个不同用途的检查、各自成立、
         不互相要求（§5.5 GGUF key / loader / §9.3 / §10.5 / A14）】
 6. 输出 flat InjectUnit[]，写固定 GPU 地址；
    执行 §5.4.0 的按角色断言集（primary 走 A1/A2，pair 级走 A3/A4，
    derived 的 g_raw 为 NaN 且不参与比较）；
    同时把 clamp_side（由 clamp_lo/hi 有限性派生）写【审计】，kernel 不读
输出同时写 audit：raw {P_q,u_q,μ,κ}、coeff_source、
                  layer_group_requested/resolved、pair_declared_group、
                  clamp_side、每单元 alpha_abs/g/g_raw(nullable)/unit_role/
                  clamp/bit0/pair_mode/opp
```

> **显式覆盖通道（仅离线标定 / A-B）**：需要绕过 decider 直接给 `α_norm`/`g_raw`/`κ` 时，走 **§10.2.1 的独立 debug 端点**，线上业务链路不传、由 decider 合成。`SteerCompiler` 对 debug 样本写 `coeff_source = "debug_override"`，线上样本恒为 `"decider"`。

**`IdRegistry`（COLD 期定死）**

```
pairs.json:  "valence_pair" { a:"valence_pos", b:"valence_neg", cos:-0.42,
                              mode:"independent",
                              layer_group:"QSA" }   # 仅离线扫描建议，非运行时约束
   ↓
dir_slot:    valence_pos → 3,  valence_neg → 7
unit_index:  12 ↔ 13（互指，A 的 unit_role=0 / B 的 unit_role=1）；bipolar 档 -1
compat.json: dir_registry_sha256 = sha256(排序后的 id→index 表 + 每对 mode)
             【不含 layer_group 声明、不含 k_add】：
               · layer_group 是纯离线扫描注释 → 改它【不换哈希、不触发全量重标、
                 不拒绝加载 steer、不降级恒等】，只留 pair_declared_group 审计对照
                 （v3.7 处置 / A18 / §9.3）。
               · k_add 是【纯 preset 参数】，不在 pairs.json、不进哈希
                 （§5.5 Step 3 的 preset(k_add)，A4 断言，§10.2「per-preset 可覆盖」）；
                 改它【只触发全量重放、不重标、不换哈希、不拒绝加载】（§9.3 / A18）。
                 历史遗留 pairs.json 若仍带 k_add 键，loader 【忽略】并告警，
                 运行时一律取 preset.k_add，杜绝「进哈希的值 ≠ 实际用的值」。
```

HTTP 请求体可用字符串 id（§10.2），**服务端在 COLD 期建立的 registry 里查表**；kernel 只见 int。**`mode` 与 `k_add` 不接受客户端覆盖**（§10.2，防绕过 A10）。

**多方向集 GGUF key 命名**

```
general.architecture       = "controlvector"
controlvector.model_hint   = "qwen4exp"
controlvector.layer_count  = 48
controlvector.dir_count    = 16          # = max_dirs
controlvector.slot_names   = "valence_pos,calm,curiosity,..."   # 与 IdRegistry 一致
 direction.<slot>.<l>       # slot ∈ [0, max_dirs-1], l ∈ [1,47], F32[2560]
                            # slot 0 保留单方向集兼容；layer 0 无张量
 assistant_axis.<l>         # 【v3.14】l ∈ [1,47], F32[2560]，per-layer 单位轴 â_ℓ
                            #   （‖â_ℓ‖=1）；由 §9.2 C 的 assistant/user 对比 prompt
                            #   抽取，定义写 axes.json 的 assistant_axis 项。
                            # 【独立 key、不占 dir_slot】：dir_count=16 个 slot 全留给
                            #   steer 方向 v̂_j；â_ℓ 不进 IdRegistry、不参与 Gram–Schmidt。
                            #   仅 l∈[1,47] 共 47 张量；layer 0 行置零、不读、
                            #   不进哈希、loader 缺失/单位化校验豁免（v3.17）；
                            #   [48] 全索引全表副本 ≈481KB / 卡、两卡 ≈962KB
                            #   【v3.17 数字口径】481KB 是 47 有效层估算
                            #   （47×2560×4B=481,280 B）；[48] 物理全表含 layer 0
                            #   零行 = 480 KiB ≈ 491.5KB(十进制) / 卡、960 KiB 两卡；
                            #   账本沿用 481KB / 962KB / ≈0.94 MiB 不变（§2.3 / A14）；
                            #   kernel 用全局 layer 直接索引，不做 layer_local（§2.3 / A14）
 ```

上游 `common_control_vector_load` 只认 `direction.<l>`，需小改 loader 支持 `direction.<slot>.<l>` 并校验 `n_embd=2560`、`dir_count ≤ max_dirs`。单方向集 ≈481KB，16 方向集 ≈7.7MB。**【v3.17】`assistant_axis` 的 GGUF 校验范围写死为 `l∈[1,47]` 共 47 个张量**：校验每列 `‖â_ℓ‖=1`、`n_embd=2560`、缺失 / 维度错 / 非单位化 → 拒绝加载 steer 并降级恒等（§9.3 `assistant_axis_sha256`）；**`[48]` 全表的 layer 0 行由 loader 显式填 2560 个 `0.0f` 置零，不判「缺失」、豁免 `‖â_ℓ‖=1` 与维度校验、kernel 永不读、不进 `assistant_axis_sha256`**（**【v3.18】哈希对象 = 47 张量 + `tau_gdn`/`tau_qsa` + `tau_calib_meta_sha256`**，§9.3 / §10.5）。**`omega_tilde_layer` 的 `U_ℓ=0` 行（含 layer 0）由 §5.5 Step 5 固定填 uniform `{1/4,…}`、不是 `0/0`，全 48 行统一过 `Σ_s≡1` / 非全零断言，A17 无需空行豁免；`tau_layer` 按 group 填、无 `0/0`。** 另校验 `calib.json` 的 `tau_gdn` / `tau_qsa` 存在且**有限、非负**（缺失 / NaN / ±INF / 负值 → 同样拒绝加载并降级恒等，§9.5 #7 / §5.5 Step 5）。**`replicate_to_devices()` 把 Step 8 三张 `[num_layers]=48` 全索引表逐卡各放一份【完整全表副本】（方向表另算、不在此列）：`assistant_axis`（≈481KB / 卡、两卡 ≈962KB）、`omega_tilde_layer[l][4]`（48×4×4B=768 B / 卡、两卡 1536 B）、`tau_layer[l]`（48×4B=192 B / 卡、两卡 384 B）；三表两卡合计 ≈962KB + 1920 B ≈ 0.94 MiB。**【v3.17 数字口径】`481KB / 962KB` 是**按 47 个有效层 `l∈[1,47]` 估算**（47×2560×4B = 481,280 B ≈ 481KB / 卡，两卡 962,560 B ≈ 962KB）；`[48]` 全表物理分配含 layer 0 零行 = **480 KiB ≈ 491.5KB(十进制) / 卡、960 KiB 两卡**；`≈0.94 MiB` 按 `[48]` 物理总量估，量级不变，**账本数字不改、只补口径**。固定 GPU 地址在 COLD 期分配（形状恒为 `[48]`，**不是紧凑 24 行**），`omega_tilde_layer` / `tau_layer` 内容每轮由 §5.5 Step 5 覆写。**CPU 侧为 `omega_tilde_layer[48][4]` 与 `tau_layer[48]` 各保留一份 `[48]` 全索引权威全表副本**（**两张不同的表、不是「同一份」**）：前者用于 `omega_tilde_layer_sha256` / 审计 / 每卡下发，后者用于 A14 逐 bit 一致。`assistant_axis` 的 CPU 权威全表副本 = 47 个有效层张量 + layer 0 零行，**A14 逐 bit 一致检查对象是这 48 行物理全表副本**，与 `assistant_axis_sha256`（**【v3.18】47 张量 + τ + `tau_calib_meta_sha256`**）是**两个不同用途的检查、各自成立、不互相要求**（§9.3 / §10.5 / A14）。`SteeringSpec` 的三个指针指向本卡这份固定表；kernel 用 `apply()` 的**全局 `layer`（1..47）直接索引 `[l]`**，**不引入 `first_layer` 字段、不做 `layer_local = layer − first_layer`**（卡1 `layer 47` 合法不越界）；`set_spec()` 每请求只同步 spec 标量字段与三张表的【固定地址指针】，不拷贝表内容、不再有「每请求一个 `float tau` 标量」。**

### 5.5.1 `clamp_step()` / `compose_step()`（kernel / 线上 post-write / §9.6 回放器的纯标量核与调用点契约）

从 `SteerCompiler` 抽出**两个** `__host__ __device__` 纯标量函数，写在同一份 header 里；**kernel（device）、CPU post-write（host）、§9.6 `steer_replay`（host）编译同一份源码**（不是链接整个 Step 0–6 —— 后者含 Step 5 `write_weight[4]`、Step 6 flat `InjectUnit[]` 写固定 GPU 地址，回放器不碰 GPU / 权重）。**三处真实调用点**：

| 调用方 | 调哪个 | 入参从哪来 |
|---|---|---|
| **kernel §5.4.1 Step 5/6** | **`compose_step()`**（内部调 `clamp_step()`；`U_ℓ` 个 unit 各调一次） | Step 4 产出的 `p_dev_j` + `InjectUnit[j]` 的 `p_bar_j / inv_sigma_j / alpha_abs_j / g_j / clamp_lo_j/hi_j`（**函数签名 7 参不变**） |
| **CPU post-write（§6.4 `t4`）** | **只调 `clamp_step()`** | 缓冲里的 `p_pre` + `inject_units[].clamp_lo/hi` |
| **§9.6 `steer_replay`** | **`compose_step()`**（内部调 `clamp_step()`） | 冻结 `p_dev` 快照 + 两轮各自的 `(g, clamp_lo/hi)` |

```
clamp_step(p_pre, clamp_lo, clamp_hi) -> (p_tgt, hit_lo, hit_hi)          【3 参】
  // 【纯 IEEE 比较实现，禁 libm / fast intrinsic】：
  //   clamp(x,lo,hi) = (x < lo) ? lo : ((x > hi) ? hi : x)
  //   ±INF 边界天然正确：p_pre > +INF 恒 false、p_pre < −INF 恒 false
  p_tgt  = clamp(p_pre, clamp_lo, clamp_hi)
  hit_lo = (p_pre < clamp_lo) ; hit_hi = (p_pre > clamp_hi)      // 严格 < / >
  【Δp_eff = p_tgt − p_bar 由调用方用 inject_units[].p_bar 算；p_bar 是编译期标量】

compose_step(p_dev, p_bar, inv_sigma, alpha_abs, g, clamp_lo, clamp_hi)
    -> (p_pre, p_tgt, Δp_eff, hit_lo, hit_hi)   【7 参；kernel + 回放器共用，
                                                  线上 post-write 不调】
  lo_safe = p_bar − 3/inv_sigma ; hi_safe = p_bar + 3/inv_sigma   // §5.4.1 Step 4
  p_dev   = clamp(p_dev, lo_safe, hi_safe)      // 入参即 Step 4 输出，幂等保护
  Δp      = alpha_abs + (g − 1)(p_dev − p_bar)  // 【乘加，禁 FMA 收缩，见下】
  p_pre   = p_bar + Δp                          // 钳位前，不截断
  (p_tgt, hit_lo, hit_hi) = clamp_step(p_pre, clamp_lo, clamp_hi)
  Δp_eff  = p_tgt − p_bar
```

- **【kernel 侧真实落点】**：§5.4.1 Step 5/6 **直接调 `compose_step()`** 产出 `p_pre` / `p_tgt` / `Δp_eff` / `hit_lo` / `hit_hi`，缓冲照写 `1×float(p_pre) + 2×bool`；**禁止在 Step 5/6 另写内联 `Δp` / `p_pre` / `clamp()` 公式**（会与 `compose_step()` 分叉、A19 ② 空判）。`g` 入参是 `InjectUnit` 下发的**折算后增益** `g = 1+κ(g_raw−1)`，**不是 `g_raw`**，不违反「kernel 不读 `g_raw` / 不判断 `g_a` / 不读 `bit0`」。`compose_step()` **不再标「仅回放器用」**。
- **【线上 post-write 只调 `clamp_step()`】**：§5.4.1 Step 6 的 8B 缓冲只有 `1×float(p_pre) + 2×bool`，**不存 `p_dev`**。CPU post-write 拿 `p_pre` + `inject_units[].clamp_lo/hi` 调 `clamp_step()` 重算 `p_tgt` → `d_neg/d_pos`，并用其 `hit_*` 与缓冲 `2×bool` 校验；**不调 `compose_step()`、不反推 `p_dev = p_bar + (p_pre − p_bar − alpha_abs)/(g−1)`** —— 该式在 `g=1`（A9b 对照轮、§5.3 的 `g_a=1` 两支）**除零**，且 `hit_*` 本就在缓冲里。8B 预算与 §4.1 的账不破。
- **【回放器调 `compose_step()`】**：§9.6 `steer_replay` 对冻结 `p_dev` 快照，分别以两轮的 `(g, clamp_lo/hi)` 调 `compose_step()` 产出全部五个输出；**与 kernel Step 5/6 是同一函数**，不是「同公式对拍」。**回放器产出的 `p_pre` 序列供 A9b ③a/③b 统计，不与线上 forward 链路做逐 bit 比对**：kernel 线上 `p_dev_j` 来自真实 forward Step 4、回放器 `p_dev` 来自 `probe_dump` 冻结快照，两者不是同一份数据（§9.6 明示回放器不加载引擎权重 / 不跑 forward / 不读写 GDN/QSA state）。
- **【host / device 逐 bit 一致的编译前提（A19 静态检查项）】**：A19 ① 要求 host（g++ / clang）与 device（nvcc）同输入逐 bit 一致（**三处调用点 = kernel device / post-write host / 回放 host；post-write 与回放器共用同一 host 编译产物，故编译产物只有 device / host 两路**），必须同时满足：
  1. **单一 header**：两函数 `__host__ __device__` 一份源码，**无 host/device 分叉实现**、无 `#ifdef __CUDA_ARCH__` 浮点分支。
  2. **`clamp()` 用纯 IEEE 比较**（见上方伪代码）：**禁 `std::fmin/fmax`**（device 不可用）、**禁 `fminf/fmaxf` 的 fast 变体 / `__fminf` / `__fmaxf` 等近似 intrinsic**；`hit_lo/hit_hi` 用严格 `<` / `>`，不做 `isnan` 折叠。
  3. **禁 fast-math**：host **`-fno-fast-math`**（不得出现 `-ffast-math`）、device **不得出现 `--use_fast_math`**。fast-math 假设无 INF/NaN，会把 `p_pre > +INF` / `p_pre < −INF` 与 `hit_*` 优化掉，**直接破坏单侧钳位语义与逐 bit 一致**（`clamp_lo/hi` 明确含 ±INF）。
  4. **禁 FMA 收缩**：host **`-ffp-contract=off`**、device **`-fmad=false`**；`Δp = alpha_abs + (g−1)(p_dev−p_bar)` 是乘加，两侧不得一侧收缩成 FMA 另一侧不收缩。
  5. **同一浮点模型**：两侧均 IEEE-754 binary32、不改变求值顺序、`lo_safe/hi_safe` 的 `3/inv_sigma` 同口径；**`-fno-finite-math-only` 是 host-only 选项**（GCC/Clang），host 侧必须带；**device 侧无同名 flag**，由第 3 条 `--use_fast_math` 禁令 + nvcc 默认 IEEE 模式保证，不得把 host 选项写成「两侧均」。
  6. **A19 静态检查**：① 编译命令不含 `-ffast-math` / `--use_fast_math`、含 `-ffp-contract=off` / `-fmad=false`，**host 侧含 `-fno-finite-math-only`（device 侧查 `--use_fast_math` 缺席即可，无同名 flag）**；② header 单一路径；③ `clamp()` 实现不含任何 libm / fast intrinsic；④ 用含 `clamp_lo=−INF` / `clamp_hi=+INF` / `g=1` 的边界样本做 **host-device 四输出（`p_pre`/`p_tgt`/`hit_lo`/`hit_hi`）逐 bit 对拍**。④ 与 A19 ② 的 `compose_step()` 单元对拍**合并由独立 CUDA 单测 harness `steer_scalar_cuda_test` 承载**（不加载引擎权重、不跑 forward，只把同一份冻结样本喂给 `__host__ __device__` 的 host / device 两个编译产物），列入 §14 P2 交付清单。
- **`κ` 不是入参（两函数都不含）**：`clamp_step()` **3 参**、`compose_step()` **7 参**；§5.5 Step 1/2 已把 κ 折进 `g = 1+κ(g_raw−1)` 与 `alpha_abs = κ·α_norm·‖h̄‖`，两者只消费**折算后**的 `g` / `alpha_abs`，避免重复施加收缩；κ 仅随 `probe_set` / 审计留痕。
- **不含**：`write_weight[4]` 合成（Step 5）、flat `InjectUnit[]` / 固定 GPU 地址写入（Step 6）、Step 8 atomic 归约、任何 device store、任何 GDN/QSA state 读写。纯标量、无张量依赖。
- **`clamp_lo/hi` 是入参，不是冻结快照字段**：由 §5.5 Step 3 按**本轮 `g_a`** 编译期下发（`bit0=1` 单侧 ±INF / `bit0=0` 双侧有限）。回放两轮**各按自己的 `g_a` 重算**：`control(g_a=1) → both` 双侧有限；`damped(g_a<1) → pos_finite`（`clamp_lo=−INF`）。**禁止把单份 `clamp_lo/hi` 复用到两轮**，否则 `hit_lo/hit_hi` 与线上同档不一致（§9.6）。
- **A19 验的是**：① **`clamp_step()` 在 kernel（经 `compose_step()` 间接）/ 线上 post-write / 回放器（经 `compose_step()` 间接）三处同输入逐 bit 一致**，且满足上述编译前提（**「三处」= 调用点数量；编译产物只有 device / host 两路，post-write 与回放器同为 host 产物，与 ④「两个编译产物」不矛盾**）；② **静态检查** kernel §5.4.1 Step 5/6 的 `compose_step()` 调用点存在、无内联 `Δp` / `clamp()` 分叉公式；并用**同一份冻结 `p_dev` 样本 + 同一组 7 个入参**，把 `compose_step()` 的 **device 编译产物与 host 编译产物做函数级单元对拍**，验 `p_pre` / `p_tgt` / `Δp_eff` / `hit_lo` / `hit_hi` 全五输出逐 bit 一致（含 `clamp_lo=−INF` / `clamp_hi=+INF` / `g=1` 边界样本）；③ 回放输出的 `hit_lo/hit_hi` 与线上缓冲 `2×bool` 同口径；④ 编译前提静态检查（见上，含 host `-fno-finite-math-only`）。**A19 ①②④ 都是「同一份入参喂给不同编译产物」的函数级对拍，不是『线上 forward 链路 vs 回放链路』的端到端比对**：kernel 线上 `p_dev_j` 来自真实 forward Step 4，回放器 `p_dev` 来自 `probe_dump` 冻结快照，**两条链路不是同一份数据，端到端逐 bit 比较必挂**；对拍由 `steer_scalar_cuda_test` 承载（§14 P2）。**不再写「同一输入 `(p_dev,…,g)` 下线上与回放逐 bit 一致」**，也不写「链接 `SteerCompiler` Step 0–6」。

### 5.6 注入相位（`generation_only`）

| 项 | 规定 |
|---|---|
| **相位** | **`generation_only`**：assistant 回复首 token 起生效 |
| **明确排除** | 输入 token（含个位数增量、prefix、任何 prefill 等价段）一律恒等、不注入 |
| 锚点 | 本轮每步同一层组施加同一组系数；`g` 是本轮情境灵敏度，非逐 token 变量 |
| 禁止 | prompt KV 改写、QSA KV 写入侧 hook、router logits 修改、专家计算改写 |
| 理由 | GDN 带 recurrent state 与 conv state，输入段注入会写入状态污染整段；且会 fork prefix cache key |

> **v2.0 §3.4「禁止 expert 输出侧 hook」按位置重写**：Strata 注入点在 FFN 写回之后、`build_hc_combine` 之后，紧邻专家输出但作用于残差流。**允许条件**＝「不改专家计算、不改 router、只改写回流」（A7）。

---

## 6. 双预取器与异步时序

### 6.1 全 RAM 常驻后，瓶颈迁移了

| 原方案（SSD 层） | 本方案（全 RAM） |
|---|---|
| 专家 miss → SSD 页读 50–200µs | 专家 miss → pinned RAM 页读，ns–µs 级 |
| n-gram 28.8GB 驻 SSD，每 token 16 行 4K 随机读，冷读 1.1–3.3ms | `--ple-io ram`，16 行 gather <0.3ms |
| routing-aware prefetch 贡献 +14% | **SSD 页预取收益归零** |

预测器研究对象从「磁盘页命中」变成 **「RAM→VRAM PCIe 预加载命中」与「层间时间窗口内的重叠度」**。

### 6.2 预取器 A：专家 doorbell 预测（主，只能层间）

Strata 每层在 router 处劈 `pre[l]/post[l]`；`pre[l]` 算完 router 后，**doorbell kernel 把 (10 个专家 id + 权重) 写进 mapped pinned 内存**，主机在 GPU 还在算共享专家时已拿到编号，零阻塞启动 miss 专家。48 层组织成固定地址 CUDA Graph。

预测器插在 doorbell **之前、下一层窗口内**：

```
pre[l] 注意力 → 混合器 → 门控残差 → router(top-10)
        ├─ native ids ──▶ doorbell ──▶ GPU 本地专家 + CPU 池算 miss
        └─ 层间预测器 ─▶ 预测 pre[l+1] 候选 ids
                          └─▶ 提前把候选从 pinned RAM 预载入 GPU 空槽 / staging
```

**输入契约**（`RSV ⊕ c` 是轮级量，信息量不足，仅作条件先验/温度门控）：

```
x_l = [ ĥ_l（上一层 hidden 的压缩摘要，2560→128 降维）
        router_logits_l 的 top-k 摘要
        layer_idx, layer_group(GDN/QSA)
        最近 K 层路由历史
        c（轮级条件先验，仅作偏置/门控） ]
```

轻量层间 MLP（可复用 decider 共享 encoder），每层一次推理，**wall 0.5–1.5ms 且与 GPU 专家计算重叠**，未重叠部分已计入 §4.1。不改 native router 权重。

- **一等指标**：`prefetch_hit_rate`、`redundant_transfer_rate`、`window_spill_rate`。
- A/B：`STRATA_PREFETCH=0/1`、`STRATA_PREFETCH_K`（默认 10）、`STRATA_PREFETCH_WINDOW_US`。

### 6.3 预取器 B：n-gram 行预取（辅，唯一可前置到 t0−）

PLE 行号**只由 token id 的 bigram/trigram 哈希决定**，个位数新 token 的 16 行地址在请求到达瞬间即可算出。全 RAM 常驻下作用仅是把 16 行从 pinned 区拉进 L3 / GPU staging，与 decider 前向重叠；`--ple-row-cache 1048576` 保持热行；A/B `STRATA_PLE_PREFETCH=0/1`。

SSD 侧对照（**本方案仅作 A/B 基线**）：48 次冷顺序读 3.30ms → 16 并发 1.10ms；990 PRO 单次 ~200µs、Optane P5800X ~60µs；预热 scales/biases 平面后首见行从 3 次冷读降为 1 次。本方案下已 <0.3ms，保留它是为研究双预取器耦合，不为提速。

### 6.4 链路时序

| 时刻 | 动作 | 约束 |
|---|---|---|
| `t0−` | ASR Partial → **仅预取器 B** warm PLE 行地址 | 预取器 A 不在此刻 |
| `t0` | HTTP 到达，个位数新 token | 请求体**不含系数** |
| `t0+` | 动力学 step → adapter(c, validity_mask) → RSV → decider 前向 → `{P_q,u_q}` → μ, κ | CPU wall <2ms，与主链路并行 |
| `t0+` | **`mapping_GA.json` 把 `{P_q,u_q,μ,κ}` 映射为 `{α_norm_j, g_raw_j}`** | **服务端闭环，客户端不参与** |
| `t0+` | `SteerCompiler` Step 0 解析 `group_resolved`、Step 3 写死 clamp 边界，再合成 `InjectUnit[]`（含 §5.4.0 按角色断言集）；写固定 GPU 地址 | 异步拷贝，不阻塞 |
| `t0+` | `SteerAdapter::apply()` **无条件** `set_enabled()` | 恒等轮也调，消除 sticky |
| `t1` | spec 写入会话 state | **绝不等待** |
| `t2` | 个位数 token 增量（decode 路径，`G_fast`，spec=0） | **恒等**；输入 token 的前缀状态以恒等路径追加 |
| `t3` | assistant 首 token decode | **注入生效**（`generation_only` 起点）；预取器 A 开始层间预测 |
| `t3+` | 切 `G_steady`（spec=4）流式输出 → TTS → 前端 | — |
| `t4` | 回复提交 | post-write：汇总 Step 6 审计缓冲（含 `audit_truncated` / `audit_overflow_tokens`）；**由 CPU 用 §5.5.1 `clamp_step(p_pre, clamp_lo, clamp_hi)` 重算 `p_tgt` → `d_neg/d_pos`、并按 §11 汇总 `clamp_hit_*`（kernel Step 5/6 已调 `compose_step()` 产出 `p_pre`/`hit_*`；缓冲不含 `p_dev`，post-write 不调 `compose_step()`、不反推；线上【不产】`replay_p_pre_abs_dev`）**；**读回 Step 8 的两卡归约标量并合并（`min` / 求和，**禁止只读单卡**）→ `epsilon_scale_factor` / `epsilon_scale_triggered_count` 写 `audit_logs.jsonl` 行**；probe 读数回填；异步干净重放（L2）；崩溃快照 |

> **措辞统一**：§7.1 的「注入污染常驻 state」指 **`t3` 起的 generation 输出**随 GDN recurrence 进入后续状态；`t2` 的输入 token 是恒等追加，两者不矛盾。

**降级**：`t3` 时系数未就绪 / decider 不可用 / 标定不达标 → 沿用上轮系数或恒等，**绝不等待**。

---

## 7. 双 state 影子机制与一致性口径

### 7.1 问题

常驻 session 下，`t3` 起 generation 阶段的 `ΔH_final`（Step 8 缩放后）会喂给下一 token 的 GDN recurrent state 与 QSA KV，缓存里带着上一轮 steer 痕迹。v2.0 §1.1 目标 4「关闭时与基线逐 token 一致」在**跨轮、跨形状**意义上失效。这是固有权衡，不是 bug。

### 7.2 状态构成

单份全模型状态 ≈ **108 MiB GDN recurrent（FP32，36 层）+ 约 2–3 MiB causal-conv history（W=4）+ QSA KV 增量**。按 §2.3 分卡后每卡 54 MiB。device-to-device 拷贝在 616GB/s 下约 0.1–0.2ms，不占 TTFT 关键路径。

### 7.3 三档口径（默认 L0）

| 档 | 机制 | 一致性 | TTFT 代价 | 适用 |
|---|---|---|---|---|
| **L0（默认）** | 单 state，steer 自然累积；关闭态只保证「kernel 不启动时的**同形状** bit-identical」 | 同形状重放逐 token 一致；跨轮不做基线对比 | **0** | 60ms 生产路径 |
| **L1（`shadow_decode`）** | 从当前 state deepcopy work 分支，本轮同时跑 steer/clean 两路 decode，clean 路只出 logits 不流式 | 可量 KL / argmax 漂移 | **未测，不承诺 0** | **离线 / 低负载窗口** |
| **L2（严格）** | 每轮双 state；post-write 用干净路径把本轮 token 序列重放推进 baseline | 跨轮严格基线 | 0 在 TTFT，吃 post-write 窗口 | 研究 / 验收 |

> **L1 不进 60ms 路径**：双路 48 层 decode + 双份 state/workspace 在每卡已占 ~21.6GiB 近满载下会挤占显存与带宽。是否可 coexist 需 P4 实测后另立预算。

**L2 干净重放**：不要另起较短 verify、不同 prefill 分块或另一套数值实现——GDN 浮点漂移会跨轮传播。若用 ReplaySSM 式重放，必须记录 verify 实际消费的 raw `k/v`（BF16 represented bits）与 `g/β`（FP32），fold 走与 verify **完全相同的有限精度 transition**（相同 normalization / exp / 累加顺序 / FMA / state-store boundary）才能 bitwise clone；做不到就退 L1 并声明数值容差。

### 7.4 两种影子分开命名

| 名称 | 来源 | 成本 | 目的 |
|---|---|---|---|
| **`shadow_coeff`** | v2.0 原影子模式 | **CPU 侧只算系数、不注入**，零 GPU 成本 | 对比两套系数 / 灰度前 dry-run |
| **`shadow_decode`** | 本版 L1 | GPU 双路 48 层 decode | 量 KL / argmax 漂移 |

禁止互称。

---

## 8. 动力学 → decider → 系数（v2.0 契约保留）

整体沿用**上游文档** `v2.0 §6 / §7 / §8`（引用约定见 §0）：

1. 动力学输出是 decider 的**条件先验 `c`**，不是标签、不是 appraisal 真值、不是被判定对象；`decider(RSV ⊕ c) → {P_q, u_q} → μ, κ`，非自回归、<50M 参数、CPU <2ms。
2. 校准用 LLM **不注入情感向量**，独立 summary client，`steer = null`。
3. **per-agent `auto_authorize`、异构 `dynamics_adapter` / `dynamics_model_id` 切换、版本化重放全部保留**（**仅限 CPU 侧，§3.5**）；规则版本递增触发全量重放，不触发重标。
4. **`{α_norm_j, g_raw_j}` 由 decider 输出经 `mapping_GA.json`（v2.0 §8.2 的 G/A 映射）在服务端合成**，客户端不传；debug 覆盖见 §10.2.1。

本架构下约束：

- `RSV` 任何字段变化**不得**写进主 LLM 上下文（§3.3）。
- **κ 只在 `SteerCompiler` 施加一次，且 gain / add 两侧同时施加**：
  `g = 1 + κ(g_raw−1)`、`α_abs = κ·α_norm·‖h̄‖`。
  - **支① `g_raw_a=1` 且 `κ>0`**：`g_a=1` 但 `α_abs≠0` → `Δp≠0` → **仅 gain 侧恒等，注入不恒等**；§5.5 Step 3 走 `g_a=1` 档 `bit0=0` 双侧有限。
  - **支② `κ→0`（唯一整体恒等基线）**：`g→1` **且** `α→0` → `Δp=0` → `Δp_eff=0` → **注入整体恒等**；对立抑制侧同步取消（`g_b→1`、`α_b→0`）。与「`g=g_a` 不人为置 1」一致（`g` 按公式自然落到 1）。
  - **不得把 `κ→0` 划入「不恒等」**（v3.6 A9 的错误已修）。验收 A9 / A9b。
  - **debug 覆盖样本（§10.2.1）的 κ 由 `coeff_override.kappa` 提供，仍在唯一一处施加**。
- 系数写 `InjectUnit[]` 与 decider 前向并行；decider 超时则 units 保持上轮或置恒等，不阻塞 `t1`。
- `mapping_GA.json` 落盘并纳入 `compat` 校验（§9.1 / §9.3）。

---

## 9. 离线标定与产物

### 9.1 产物目录

```
data/steering/
├── cx-o-vectors.gguf     # direction.<slot>.<l>, slot∈[0,16), l∈[1,47]
│                         #   + assistant_axis.<l>（全局 Assistant Axis，独立 key、不占 slot）
│                         #   + Step 8 三表 [num_layers]=48 全索引、每卡各一份完整全表副本：
│                         #     assistant_axis / omega_tilde_layer / tau_layer
│                         #     （后两张内容每轮由 §5.5 Step 5 覆写固定 GPU 地址；
│                         #      CPU 侧为 omega/tau 各保留一份权威全表副本用于哈希、
│                         #      审计与每卡下发【两张不同的表】，§10.5 / A14；
│                         #      【v3.17】assistant_axis 仅 47 个 l∈[1,47] 张量、
│                         #      layer 0 行置零不读不进哈希；omega 的 U_ℓ=0 行
│                         #      填 uniform {1/4,…}、不是 0/0（§5.5 Step 5）；
│                         #      kernel 用全局 layer 直接索引、不做 layer_local，§2.3）
├── pairs.json            # 对立对（id / cos / mode / layer_group / opposite_id）
│                         #   layer_group = 离线扫描建议，非运行时约束（§5.5 Step 0）
│                         #   【不含 k_add】——纯 preset 参数，见 §10.1 / §5.5 Step 3
├── calib.json            # 每层 {p̄_ℓ, ‖h̄_ℓ‖, σ_ℓ, layer_group, read/write gate 统计}
│                         #   + tau_gdn / tau_qsa（per-group capping 阈值，§9.5 #7）
│                         #   + 【v3.17】tau_calib_meta（group 分桶 / g_a 三档覆盖 /
│                         #     样本量 / p99 / max(0,·) 结果 / triggerable 标记）
│                         #     【v3.18】triggerable=false 仅表高分位非正、不是 capping 不触发
│                         #   + 【v3.18】tau_calib_meta_sha256 = sha256(规范化序列化 meta)，
│                         #     落 compat.json / audit_logs.jsonl、作为第 4 项输入进
│                         #     assistant_axis_sha256；meta 变更 → 换哈希 → 全量重标，
│                         #     τ 数值不变但口径漂移也必须可查（§9.3 / §9.5 #7 / §10.5）
├── axes.json             # valence / arousal PC 定义与情绪簇锚点
│                         #   + assistant_axis 项：assistant/user 对比 prompt 抽取口径
│                         #     （§9.2 C）、probe 集 id、â_ℓ 单位化校验记录
├── mapping_GA.json       # v2.0 §8 的 G / A 映射矩阵，随 preset 版本化
├── expert-profile.bin    # 路由热度画像
├── compat.json           # §9.3（含 assistant_axis_sha256：â 张量 + τ 标定表 +
│                         #   【v3.18】tau_calib_meta_sha256 第 4 项输入）；
│                         #   审计行另记 tau_gdn / tau_qsa / omega_tilde_layer_sha256
├── decider.pt            # ONNX / TorchScript，CPU
├── probe_set.json        # 【§9.6】A9b 离线回放 probe 集（单 unit 单层 /
│                         #   两轮 g_raw / 同 α_abs、κ / 按实际 g_a ≤0.8 校验 /
│                         #   κ > a9b_kappa_min（严格，排除等号单点）或负增益标注 /
│                         #   unit_role 必须为 0（primary），选 derived 直接 fail-fast）
├── probe_activations.jsonl  # 【§9.6】由 P1 标定期 probe_dump 跑【一次】离线
│                         #   forward 冻结的 CPU 侧标量快照：逐层把残差流投影
│                         #   p_ℓ（GPU 侧【标量】）reduce 后 D2H 拷回 1 个 float
│                         #   按 Step 4 算成 p_dev。逐行 (unit_key, token_idx,
│                         #   p_dev, p_bar, inv_sigma)；【不含 clamp_lo/hi】——
│                         #   边界是 g_a 函数，每轮由 §5.5 Step 3 重算（§5.5.1）
└── replay_p_pre.jsonl    # 【§9.6】steer_replay 输出：两轮 p_pre 序列（A9b 唯一数据源）
                          #   逐行【17 字段，与 §9.6 / A19 完全一致】：
                          #     unit_key, layer, dir_slot, unit_role, token_idx,
                          #     g_tag, g, g_a, alpha_abs, p_dev, p_bar,
                          #     clamp_lo, clamp_hi, p_pre, p_tgt, hit_lo, hit_hi
                          #   g 与 g_a 恒等（g = g_a = 1+κ(g_raw−1)，§5.5
                          #   Step 1 / A1），同时落盘仅为审计自校验，
                          #   A19 校验二者逐 bit 相等（不减字段）
                          #   【仅 unit_role=0 的 primary 单元；probe_set.unit_role
                          #     必须为 0，回放器入口校验，选 derived 直接 fail-fast】
                          #   g_a/clamp_lo/clamp_hi/p_tgt 是「两轮边界各按 g_a
                          #   重算」的落盘证据（A19 校验项）；audit 以 replay_ref 引用
```

### 9.2 抽取方法

- **A / persona vectors**：成对 prompt，`v_ℓ = mean(h⁺_ℓ) − mean(h⁻_ℓ)`；先按 §5.2 路径 A 聚合 `h_agg` 再取差（若 `compat.projection_path` 已降级为 B，则按 B 的 `ω_s` 口径取差，标定与线上必须同口径）。
- **B / emotion concepts**：情绪词表 → 短故事 → 第 50 token 起 token 平均 → 减跨情绪均值 → 中性语料投影掉解释约 50% 方差的 top PC → 约 2/3 深度层 → PCA（PC1≈valence、PC2≈arousal）。
- **C / Assistant Axis `â_ℓ`（v3.14，Step 8 capping 专用）**：取与 B 同一 probe 集，分别以 **`role=assistant`** 与 **`role=user`** 的系统前缀跑离线 forward，按 `compat.projection_path` 口径（A：`h_agg`；B：`ω_s` 聚合）取逐层残差：`â_raw_ℓ = mean(h_assistant_ℓ) − mean(h_user_ℓ)`；同 B 口径对中性语料投影掉 top PC；`â_ℓ = normalize(â_raw_ℓ)`，**`‖â_ℓ‖=1` 逐层校验**。**逐层各一份**（`l∈[1,47]` 共 **47 个张量**，`layer 0` 无张量；**【v3.17】`[48]` 全表的 layer 0 行由 loader 置零、不读、不进哈希、loader 豁免校验**，§5.5 Step 5 / §9.3 / A14），定义与 probe 集 id 写 `axes.json` 的 `assistant_axis` 项，张量落 GGUF key **`assistant_axis.<l>`**（§5.5）。**`â_ℓ` 与各 unit 的 steer 方向 `v̂_j` 不同源**：不进 `IdRegistry`、不占 `dir_slot`、不参与 `{v̂_j}` 的 Gram–Schmidt；只用于 §5.2 / §5.4.1 Step 8 的单一全局轴总投影 capping。**产出进 `compat.assistant_axis_sha256`，变更触发全量重标**（§9.3）。
- **验证**：logit lens、情境梯度、Assistant 冒号处 probe 预测力、steering 因果方向与 probe 相关方向一致。
- **共线性**：`cos ≤ −0.95 → bipolar`，否则 `independent` 且**独立抽取** `v̂_b`，禁止直接取负。**`mode` 由离线判定写入 `pairs.json`，不接受请求体覆盖**（§10.2）。

### 9.3 `compat.json`

```json
{
  "model_id": "Qwen/Qwen3.8-Flash-Next",
  "revision": "<GGUF sha256>",
  "weight_quant": "UD-Q4_K_XL",
  "activation_compute_dtype": "fp32",
  "hidden_size": 2560,
  "num_layers": 48,
  "hc_count": 4,
  "hc_lowrank": 320,
  "layer_types": ["GDN×36", "QSA×12"],
  "qsa_layer_indices": [3,7,11,15,19,23,27,31,35,39,43,47],
  "projection_path": "A",
  "chat_template_sha256": "...",
  "dir_registry_sha256": "...",
  "mapping_GA_sha256": "...",
  "assistant_axis_sha256": "...",   # 【v3.18】sha256(排序后 47 个 assistant_axis.<l> [l∈1,47]
                                   #  张量 ++ tau_gdn ++ tau_qsa ++ tau_calib_meta_sha256)
                                   #  tau_calib_meta_sha256 = sha256(规范化序列化 tau_calib_meta)
                                   #  【v3.17】不含 layer 0 零行；【v3.18】含标定口径 meta 哈希
  "sha256": "<本文件自哈希>"
}
```

**`projection_path` 三值枚举（含降级口径）**

| 值 | 触发条件 | `p_j` 求法（逐 unit） | `ω_s` 来源 | `write_weight[4]` 下发值 |
|---|---|---|---|---|
| `"A"` | fused read **暴露逐元素 `w_{ℓ,s}`** | `h_agg` 聚合一次共用 → 逐 unit `p_j = ⟨h_agg,v̂_j⟩`（`j=0..U_ℓ−1`） | 不适用 | write gate 归一化值（CPU 算） |
| `"B_write_weight"` | 只暴露标量 write gate / 无 read gate | 逐 unit `p_j = Σ_s ω_s⟨h_s,v̂_j⟩/(1+δ)` | **`write_weight[s]`**（CPU 下发，读写共用） | write gate 归一化值 |
| `"B_uniform"` | write gate 归一化值也不可用 | 逐 unit `p_j = Σ_s ω_s⟨h_s,v̂_j⟩/(1+δ)` | **`1/4` uniform** | **CPU 直接填 `{1/4,1/4,1/4,1/4}`**（kernel 不做 fallback） |

> 该字段同时是**离线标定口径**：标定与线上必须取同一值，否则 `p̄_ℓ` / `σ_ℓ` 失效，触发全量重标。
> **bipolar 单侧侧定义由 §5.5 Step 3 的表下发**（与 `projection_path` 无关）：`g_a>1 → clamp_lo` 有限（`neg_finite`）、`g_a<1 → clamp_hi` 有限（`pos_finite`）、`g_a=1`（两支）→ `bit0=0` 双侧有限（`clamp_side=both`）。A9 引用 `neg_finite`、A9b 引用 `pos_finite`、A10 引用 `both`。

**遗留清理**：删 `preserve_thinking`（新模型无此参数，`enable_thinking` / `reasoning_effort` 是请求级，见 §10.2）；`dtype` 拆成 `weight_quant` + `activation_compute_dtype`；补 `dir_registry_sha256`、`mapping_GA_sha256`、`projection_path`、**`assistant_axis_sha256`**。

**触发全量重标**：revision、hidden/层数、量化、`hc_count`、chat template、层型布局、方向集、**registry 结构性变更（仅 `id→index` 表 / 每对 `mode`）**、**`projection_path`** 变更、**`assistant_axis.<l>` 张量（`â_ℓ` 重抽 / 改层 / 非单位化）**、**`tau_gdn` / `tau_qsa` 标定值**、**`tau_calib_meta`（分桶 / `g_a` 档覆盖 / 分位数 / 样本量）**变更。**【v3.18】τ 数值与标定口径（meta）均由 `assistant_axis_sha256` 覆盖**——= sha256(排序后 **47 个** `assistant_axis.<l>` 张量 `[l∈1,47]` ++ `tau_gdn` ++ `tau_qsa` ++ **`tau_calib_meta_sha256`**)，其中 `tau_calib_meta_sha256 = sha256(规范化序列化 tau_calib_meta)`；**不含 `[48]` 全表的 layer 0 零行**（该行置零、不读、loader 豁免，§5.5 / A14 的逐 bit 一致是另一个检查对象）。**`tau_calib_meta` 变更（样本量 / 三档配比 / 分位数，τ 数值不变）→ `tau_calib_meta_sha256` 变 → 本哈希变 → 重标**（不再只是声明覆盖不了）；**不匹配 → 拒绝加载 steer 并降级恒等，不做静默兼容**；变更须重抽 `â_ℓ` + 重标 τ + 重跑 P1 标定（§9.2 C / §9.5 #7 / §5.5 GGUF key / §5.4 `SteeringSpec`）。
**【不触发重标 / 不换哈希 / 不拒绝加载 / 不降级恒等】**：
- **`pairs.json.layer_group` 声明变更**——纯离线扫描注释，不在 `dir_registry_sha256` 内（§5.5 IdRegistry），只在审计留 `pair_declared_group` 对照。改一句注释不得导致 P2 线上加载假失败（A18）。
- **`k_add` 变更**——纯 preset 参数（§5.5 Step 3 / §10.2），**不在 `pairs.json`、不在 `dir_registry_sha256`**；改手感参数不得导致 P2 线上加载假失败。它与 `preset(k_add)`、A4 断言、「per-preset 可覆盖」自洽（A18）。
**触发全量重放（不重标、不换哈希、不拒绝加载）**：规则 / 动力学本体 / `opposite_id` / **`k_add`** / `G/A` 映射 / 层组变更。
不匹配 → 拒绝加载 steer 并降级恒等，**不做静默兼容**（仅指上述「触发全量重标」项）。

### 9.4 层选择（层型已修正）

`layer % 4 == 3` → QSA；否则 GDN。

| 组 | 扫描集 | 用途 |
|---|---|---|
| **GDN 组（36 层）** | **`{28, 30, 32, 34, 36, 38, 42}`** | 新异 / 目标相关条件驱动的 `g` |
| **QSA 组（12 层）** | **`{27, 31, 35, 39, 43, 47}`** | **应对 / 能动 / valence 驱动的 `g` 与 `α`** |

- 起点 2/3 深度 ≈ layer 32，最近 QSA 是 **31**（或 35）。**layer 32 是 GDN，不得标为 QSA**。
- **按 GDN / QSA 分组独立标定 `‖h̄_ℓ‖` / `p̄_ℓ` / `σ_ℓ`，禁止跨层复用**；运行时按 §5.5 Step 0 的 `group_resolved` 取值。
- **对立对两侧同组约束（改写）**：同一 pair 的 A/B 单元**必须挂同一层 `l`**（§5.2 本层一次性读取所有 `p_j`、累加总注入量并缩放后再写），因此二者 `group_resolved` **天然相同**；§5.5 Step 3 编译期校验 `layer` 一致，不一致则拦截。`pairs.json.layer_group` 仅记录离线验证时的扫描组，**不构成运行时约束、不约束可选层**。
- `--control-vector-layer-range`：P0 占位 `4 44`（41 层），**生产值按标定收敛收窄到 5–8 层**（优先 GDN 组 4 层 + QSA 组 2–4 层）。
- `layer 0` 无方向，不在任何扫描集内。

### 9.5 待标定设计项

1. **降维顺序 / 降级口径**：由 §5.4.1 的 P1 必验项决定，结论写进 `compat.projection_path`（三值枚举见 §9.3）。路径 B 的 `ω_s` **不再依赖 read gate**，取 `write_weight[s]`；`B_uniform` 时由 CPU 填 uniform。**分母 `Σ_s ω_s + δ` 因 §5.5 Step 5 写死 `Σ_s ω_s ≡ 1` 恒为 `1+δ`（`δ=1e-6` 仅防零除），§5.2 路径 B / §5.4.1 Step 3 统一写作 `/(1+δ)`，数值可忽略但契约一致**。
2. **【已决 · 不再是待标定项】** `Δh_pre`（Step 7 缩放前）按 **`ω̃_{unit,s}` 每 unit 标量归一化分配**：§5.5 Step 5 已写死每 unit `Σ_s ω̃_{unit,s} ≡ 1` 且 `ω̃_{unit,s} ≥ 0`、`B_uniform` 填 `{1/4,…}`；Step 8 的 `Y_s = X_s − δ·ω̃_s·â_ℓ` 用**层级** `ω̃_s = omega_tilde_layer[l][s] ≡ (1/U_ℓ)Σ_{j∈layer l} ω̃_{j,s}`（**CPU 编译期按 layer 算好下发、kernel 只读不现算**，§5.5 Step 5；`â_ℓ` 来源见 §9.2 C / §5.5 GGUF key，`τ` 见 #7）。**若未来改 `ω̃` 分配，Step 8 的 `A`/`δ`/`Y_s` 及 capping 恒等式须同版本重推**。
3. **【已决 · 不再是待标定项】** 4 条流共享**同一条全局 Assistant Axis `â_ℓ`**（§5.2 `A` 行 s = `â_ℓ`，层级唯一、`‖â_ℓ‖=1`、与 unit 无关）；**结构已决，来源与标定已补齐**：抽取见 **§9.2 C**（assistant/user 对比 prompt）、存储见 **§5.5 `assistant_axis.<l>` GGUF key**（独立 key、不占 `dir_slot`、per-layer）、下发见 **§5.4 `SteeringSpec.assistant_axis`（COLD 期固定 GPU 表）**、**§5.4.1 张量来源表**、`τ` 标定见 **#7**、哈希与重标触发见 **§9.3 `assistant_axis_sha256`**。**`â_ℓ` 不是各 unit 的 steer 方向 `v̂_j`**——`v̂_j` 方向集 Gram–Schmidt 正交化只作用于 Step 7，占多个 `dir_slot`；Step 8 capping 只沿 `â_ℓ`。**若未来改 per-stream / per-unit 方向集，须给多轴版 `δ`/`Y_s` 公式并同版本重推 A10**。
4. `α_abs = κ · α_norm · ‖h̄_{ℓ,group_resolved}‖`，`‖h̄‖` 按 §5.5 Step 0 的权威组取值；乘法在 CPU `SteerCompiler` 完成；`α_norm`/`g_raw` 由 `mapping_GA.json` 服务端合成。
5. **QSA 组独立 ε**：`SteeringSpec.epsilon[2]`（`[0]=GDN, [1]=QSA`，默认各 0.05），`InjectUnit.layer_group`（≡ `group_resolved`）索引。
6. **`α_norm` 工作点与 `3σ` 的匹配 / 饱和**：`bit0=0` 双侧有限把 `Δp_eff` 封顶在 `[−3σ, 3σ]`，故 `α_abs` 的主动发起幅度存在饱和上限。标定需确认工作点使典型 `|α_abs| ≲ 2σ`，或**明确接受饱和**（本方案允许）并由审计 `clamp_hit_sat` 统计全档饱和次数（**集合恒等式 `sat = neg + pos + both`，§11**）；A10 验 `Δp_eff ∈ [−3σ,3σ]` 恒成立且饱和次数可统计。另：`g_a<1` 阻尼档的**越界次数**由 `α_abs` 与 `p_dev` 反弹共同驱动，`(g−1)(p_dev−p̄)` 符号随 `p_dev−p̄` 翻转（`p_dev>p̄` 减小 `Δp`、`p_dev<p̄` 增大 `Δp`），**不是 `g_a` 的单调函数、不硬编单调方向**；A9b ③a/③b 因此改比【钳位前 `p_pre`】的双边 KS / 散布幅度，**不依赖越界次数、不预设方向**（§12，v3.8 ③a 作废）；数据源唯一为 §9.6 离线标量回放器输出（`replay_p_pre.jsonl` / `compose_step()`），扫描集按**实际 `g_a`** 限定 `g_a ∈ (0, 0.8]`（排除 `g_a→1⁻` 退化区，`g_raw ≤ 1−0.2/κ`、`κ > a9b_kappa_min`（严格），§9.6）。**最终注入幅度以 Step 8 缩放+capping+收尾 ε 投影后的 `ΔH_final` 为准、直接测量**；轮级 `epsilon_scale_factor` **仅作诊断、不用于换算**，与 Step 6 的 `d_neg/d_pos` **无可靠换算关系**（§11 / A10）。

7. **【待标定】`τ` 的取值（Assistant Axis capping 阈值）**：结构已决——**两个非负标量、per-group 标定**（GDN / QSA 两组，索引同 `epsilon[2]` 的 `group_resolved`），结果写 `calib.json` 的 **`tau_gdn` / `tau_qsa`**；**运行时展开成 `[num_layers]=48` 全索引的 `tau_layer[l]` 表**（每层按 `group_resolved` 取对应组值，v3.15 不再下发每请求单标量；形状恒 `[48]`、每卡各一份完整全表副本，kernel 用全局 `layer` 直接索引，§5.4 / §2.3）。**标定法（v3.16 定唯一口径 / v3.17 补可执行性 / v3.18 修 `τ=0` 语义与 `tau_calib_meta` 哈希归属）**：定义**未缩放**堆叠投影 **`q_ℓ = ⟨ΔH_pre, A⟩_F = Σ_s ⟨Σ_j ω̃_{j,s}·Δp_eff_j·v̂_j, â_ℓ⟩`**（`A` 行 s = `â_ℓ`，`ΔH_pre` 行 s = `Σ_j ω̃_{j,s}·Δp_eff_j·v̂_j`；**不含 `s(l,t)`**）。**【v3.17 写死 · 非负裁剪 / v3.18 修兜底语义】**：**`tau_g = max(0, p99(Q_g))`**，其中 **`Q_g = { q_ℓ,t | group_resolved(ℓ) = g }`**——`q_ℓ` 随 `v̂_j` 与 `â_ℓ` 夹角可正可负，某组注入方向整体与 Assistant Axis 反向时 `p99(Q_g) < 0`，**直接取 p99 会得到负 τ → §5.5 Step 5 / loader「负值 → 拒绝加载并降级恒等」，标定结果自己把 steer 关掉**（A18 反复要避免的加载假失败）。`max(0,·)` 使 τ 恒 ≥0 且有限、合法通过编译期断言；**`p99(Q_g) ≤ 0 → tau_g = 0`**，并在 `calib.json` 的 `tau_calib_meta` 标 **`triggerable=false`**。**【v3.18 写死 · `triggerable=false` 的语义（取 ① 最小改动）】**：该标记**仅表示「`p99(Q_g)≤0`、故 `τ_g=0`、标定样本高分位非正」，不是「capping 不触发」**；**旧稿把 τ=0 写成 `δ ≡ 0` 恒等式的断言已删**（该等式不成立）。τ=0 时线上 `δ = max(s·q, 0)`，只要 `q>0` 且 `s>0` 就 `δ>0`、**capping 照常执行**；`p99≤0` 只说明 ≥99% 样本 `q≤0`，**不保证 `max(Q_g)≤0`**，尾部正 `q` 仍触发。此时线上触发率 `= P(s·q>0) = P(q>0)`、与离线 `q>0` 口径**相等**（`τ>0` 时的保守偏差在此**不成立**）；若 `q` 分布大致居中，接近一半样本会触发，capping 从「只削极端正向投影」变成「**对所有正向投影全量抑制**」，**改变注入幅度**——A10 收尾 `λ` 只兜 `‖ΔH_final‖_F ≤ ε‖H‖_F` 范数上界，**兜不住这个行为变化**。`triggerable` 只是 `calib.json` 元数据，**kernel 无该开关**（不读 group、不分支、`τ=0` 合法、不降级恒等），运行时 δ 照算；**元数据不得被验收读成「该组不触发」**。`τ=0` 合法通过 `τ≥0 且有限` 断言、**不拒绝加载、不降级恒等**。真要「该组不触发」须给 `SteeringSpec` 加 per-group 开关，与「kernel 不分支」冲突，**须同版本重推、本版不做**（§0.2 处置 1 / §13）。**【v3.17 写死 · 分桶】**：按 `group_resolved`（≡ `InjectUnit.layer_group`，§5.5 Step 0）把 `q` 样本分成 **GDN / QSA 两桶，每桶独立取 p99** → 分别写 `tau_gdn` / `tau_qsa`；**不跨组混合、不逐层出 τ**（`q_ℓ` 带逐层下标只是样本粒度，不是标定量粒度）。**【v3.17 写死 · `g_a` 档覆盖】**：`q` 依赖 `g_j` 与 `clamp_lo_j/hi_j`（§5.5 Step 3 按 `g_a` 档下发），故**代表性注入样本必须覆盖 `g_a` 三档**（`g_a>1` → `neg_finite` / `g_a=1` → `both` / `g_a<1` → `pos_finite`）；**样本量、分位数（默认 p99）、三档配比、分桶口径、`max(0,·)` 裁剪结果、`triggerable` 标记写进 `calib.json` 的 `tau_calib_meta`**（§9.1 目录注释 / §10.5 / §11 追溯）。**【v3.18 写死 · 可复现的哈希归属（取 ①）】**：定义 **`tau_calib_meta_sha256 = sha256(规范化序列化 tau_calib_meta)`**（键排序 + 固定数值格式，避免序列化格式漂移误触发），**`assistant_axis_sha256 = sha256(排序后 47 个 `assistant_axis.<l>` 张量 `[l∈1,47]` ++ `tau_gdn` ++ `tau_qsa` ++ `tau_calib_meta_sha256`)**；**τ 数值与标定口径（meta）都进哈希**，`tau_calib_meta` 变更 → `tau_calib_meta_sha256` 变 → 轴哈希变 → **全量重标 + 不匹配拒绝加载降级恒等**（§9.3 / §10.5 / A17），**不再只是「声明触发重标」而哈希覆盖不了**。**【v3.18 · 触发率（仅诊断、不用于选 τ）】**：τ 已写死为 `max(0, p99(Q_g))`，**不再存在「使触发率落在目标区间」这一标定选项**（旧措辞删除，避免悬空引用）。触发率**仅作诊断量**：= 标定样本中离线未缩放 `q_ℓ,t > τ` 的比例（与 τ 同口径、`s` 不参与标定），**不是线上 `δ>0` 的比例**（线上是 `s·q > τ`，`s ∈ (0,1]`）；`τ>0` 时该比例 ≈ 1%，`τ=0` 时 = `P(q>0)`、与线上相等（见上）。**触发率不参与 τ 的取值**。**`s(l,t) = min(1, ε‖H‖_F/‖ΔH_pre‖_F)` 不参与标定、`‖H‖_F` 不需要**：`X = s·ΔH_pre` 只在线上 §5.4.1 Step 8 使用；**不给 `probe_dump` 补 `‖H‖_F` float、不改 §9.6 快照规格（D2H 仍 1 float/层/token）、不改 `probe_activations.jsonl` 字段与 §9.1 目录、不动 §9.6 回放器 17 字段契约**。**禁止把「统计 `⟨ΔH_pre,â_ℓ⟩`」写成与「统计 `⟨X,â_ℓ⟩`」等价**：`s` 随 `(l,t)` 变，两者 p99 并不严格等价，本版只取前者为唯一口径。**P1 标定期输入链（v3.16 补全）**：离线调用**一次** `SteerCompiler`（喂代表性注入样本的 `preset / rules / mapping_GA.json / pairs.json / calib.json`，**不进线上请求链路、不调 `set_spec()`、不写回 GPU**）产出 `InjectUnit[]`（含 `p_bar_j / inv_sigma_j / α_abs_j / g_j / clamp_lo_j/hi_j / write_weight[4] / dir_slot`）与 CPU 侧 `omega_tilde_layer[48][4]` 全表；配合 `direction.<slot>.<l>` 方向表、`assistant_axis.<l>` 与 `probe_activations.jsonl` 的 `p_dev`，按 §5.2 Step 4–7 算 `Δp_eff_j → Δh_pre_{j,s} → ΔH_pre → q`，**只算不写回**；产出 `tau_gdn` / `tau_qsa` / `tau_calib_meta` / `tau_calib_meta_sha256`（§9.1 / §9.3 / §10.5 / §14 P1）。全部输入都是已有离线产物，不需要 hidden state D2H。**禁止用「未注入」probe 样本**：未注入时 `ΔH_pre ≡ 0` → `q` 退化成点质量 → τ 直接得 0，标定无效。**与线上 δ 的口径关系（不假装等价，区分 `τ>0` / `τ=0`）**：线上 `δ = max(⟨X,A⟩_F − τ, 0) = max(s·q − τ, 0)`，`s ∈ (0,1]`。`τ>0` 时用未缩放 `q` 的高分位定 τ 是**已写死的保守口径**——线上触发率 ≤ 按 `q` 估算的目标触发率（≈1%），此偏差**已接受**；`τ=0` 时该保守偏差**不成立**，线上触发率 = `P(s·q>0) = P(q>0)` ≈ 离线口径，capping 对**全部正 q** 生效（见上「`triggerable=false` 语义」条）。两种情形都随 `tau_gdn` / `tau_qsa` / `tau_calib_meta_sha256` 进 `assistant_axis_sha256` 与审计追溯（§9.3 / §10.5 / §11）保证逐轮复现；A10 的 `λ‖Y‖_F ≤ ε‖H‖_F` 由收尾 `λ` 兜底，**不依赖 τ 的具体数值 / 符号，也不改变 τ=0 的行为语义**（§5.4.1 Step 8）。若未来要求 τ 与线上 `⟨X,A⟩_F` 严格同口径，须给 `probe_dump` 补 D2H 一个 `‖H‖_F` float/层/token 并同步改 §9.6 快照规格与 §9.1 目录——**本版不做，禁止实现者自行提前改**。**`tau_layer[l] ≥ 0` 且有限（非 NaN/±INF）由 §5.5 Step 5 编译期断言**（负值 / NaN → 拒绝加载并降级恒等），loader 段另校验 `calib.json` 的两个组值；`τ = 0` 是合法值、不得当成缺值。CPU `SteerCompiler` 按**每层** `group_resolved` 填好 `tau_layer[l]` 写 COLD 期固定 GPU 地址、每卡各一份 `[48]` 完整全表副本，`U_ℓ=0` 空行照填、kernel 不读，**kernel 用 `apply()` 的全局 `layer` 索引、不读 group、不分支、不重算**。**`τ` 与 `â_ℓ` 一起进 `assistant_axis_sha256`、一起触发全量重标**（§9.3）；**`tau_calib_meta` 变更 → `tau_calib_meta_sha256` 变 → `assistant_axis_sha256` 变 → 同样触发重标**（哈希覆盖，§10.5 / A17）。**【版本化落点（中 5 补进正文）】**：`v3.14 §0.2 处置 1` / `v3.14 附录 A.1 #1` 中「未注入 probe 激活构造 `X`」的同款措辞，**由本节（v3.17 §9.5 #7）统一修正，历史版本文本不回改**；本节是该项唯一落点，§0.2 / 附录 A.1 只作索引（该归属标注记录 v3.17 的历史事实，**v3.18 不滚动改写**）。

### 9.6 离线标量回放器（A9b ③a/③b 唯一数据源）

**它解决什么**：A9b ③a 要对两轮 `p_pre` 经验分布做双边 KS、③b 要算 `replay_p_pre_abs_dev`，必须拿到**逐 token 的原始 `p_pre` 序列**且两轮 `p_dev` 逐 token 一致。线上 §5.4.1 Step 6 缓冲是 COLD 期固定 GPU 地址、下一轮直接覆盖，`audit_logs.jsonl` 只有轮级标量 → **都不满足**。常驻 session（§3）下同一 probe 集跑两轮时引擎侧 GDN state 已不同，`p_dev` 也不可能一致。故 A9b 必须走**独立离线数值回放**，不碰在线链路。

**形态（硬性）**

| 项 | 规定 |
|---|---|
| 进程 | 独立 CLI **`steer_replay`**，离线运行；**不注册 HTTP 端点、不进常驻 session、不加载引擎权重、不跑 forward、不读写 GDN/QSA state、不计入 TTFT / A1** |
| 与 §1.2 / §3 的关系 | 「跨请求任意前缀回滚不可行」「本期不重置引擎侧 GDN state」约束的是**引擎侧 recurrent state 的在线回滚 / 重置**；回放器只重放**已冻结的 CPU 侧标量**，属离线数值回归，**不构成被排除的能力**（§1.2 边界澄清） |
| 与 §10.2.1 的关系 | `/v1/debug/steer` 是**线上系数覆盖通道**（体 = `steer` 字段内容、走同一 `SteerAdapter`、仍进常驻 session），**不承担回放职责**；回放器不在 HTTP 契约里、不收 `messages` / probe 集 / 回放控制字段 |
| **复用接口** | **【三处调用点 / 两路编译产物】**：`clamp_step()` 三处 = kernel device / post-write host / 回放 host，其中 post-write 与回放器共用同一 host 编译产物 → 实际编译产物只有 device / host 两路（与 A19 ④ 一致）。**链接 §5.5.1 的 `compose_step()`（**kernel Step 5/6 + 本回放器共用，线上 post-write 不调**）与 `clamp_step()`（钳位 + `hit_*`，kernel 经 `compose_step()` / post-write / 本回放器经 `compose_step()` 三处共用）**，两个 `__host__ __device__` 纯标量函数编译**同一份源码**（编译前提见 §5.5.1）；**不是**链接 `SteerCompiler` 的 Step 0–6。**线上 post-write 只调 `clamp_step()`**：Step 6 缓冲不含 `p_dev`，调 `compose_step()` 需反推 `p_dev` 且 `g=1` 除零，故线上不调；**kernel 侧手里有全部 7 个入参，直接调 `compose_step()`**（§5.4.1 Step 5/6，A19 ② 静态检查调用点）。**A19 ② 的逐 bit 对拍是 `steer_scalar_cuda_test` 里同一份冻结样本喂给 host/device 两个编译产物的函数级对拍，不是『kernel 线上 forward 输出 vs 回放器输出』的端到端比对**——两条链路的 `p_dev` 不是同一份数据；唯一变量是 `g_raw` |
| **快照产生方** | **不是回放器**：由 **P1 标定期的 `probe_dump`** 在真实引擎上跑【一次】固定 prompt 的 forward，逐层在 probe hook 里把残差流投影 `p_ℓ`（**GPU 侧标量**）reduce 后 **D2H 拷回一个 float**，按 §5.4.1 Step 4 的 `lo_safe/hi_safe` 算成 `p_dev`，连同 `p_bar` / `inv_sigma` / `unit_key` / `token_idx` 落盘。**`p_dev` 是标量投影值、不是激活张量**，D2H 只拷 1 float/层/token，不需搬运 hidden state。回放器只读这份冻结标量、永不跑 forward（§9.1 / §14 P2）。**【v3.16】τ 标定（§9.5 #7）的唯一口径是未缩放 `q = ⟨ΔH_pre,A⟩_F`，`s(l,t)` 不参与、不需要 `‖H‖_F`，故本快照规格【不变】：不补 `‖H‖_F` float、D2H 仍只 1 float/层/token、`probe_activations.jsonl` 字段与 §9.1 目录不动** |

**输入（§9.1 已列）**

- `probe_set.json`：`unit_key = (layer, dir_slot, unit_role)` **唯一（单 unit 单层）**；两轮定义 `g_tag ∈ {control, damped}`，`control.g_raw = 1`（→ `g_a=1`、`clamp_side=both`）、`damped.g_raw < 1`（→ `g_a<1`、`clamp_side=pos_finite`）；两轮**同 `α_abs`、同 `κ>0`**。
  **扫描集按【实际 `g_a`】限定 `g_a ∈ (0, 0.8]`**（§10.1 `a9b_g_scan_max: 0.8`）；因 `g_a = 1+κ(g_raw−1)`，`probe_set` 里的 `g_raw` 必须满足 **`1 − 1/κ < g_raw ≤ 1 − 0.2/κ`**（例 `κ=0.83 → g_raw ≤ 0.759`，直接取 `g_raw=0.8` 会得 `g_a=0.834>0.8`）。
  **【κ 下界 / 区间非空 / 扫描点数】**：若沿用全文数值例的 `g_raw ≥ 0` 约定，须 **`κ > 0.2`（严格大于，排除等号）**：`κ=0.2 → g_raw ∈ (−4, 0]`，`g_raw≥0` 只剩 `g_raw=0 → g_a=0.8` **单点、扫描集无跨度**；`κ=0.1 → (−9,−1]`、`κ=0.19 → (−4.26,−0.05]` 全为负增益，区间与 `g_raw≥0` 无交集。§10.1 配 `a9b_kappa_min: 0.2`，**校验用严格 `κ > a9b_kappa_min`**；同时要求**有效扫描点数 ≥ 2**，否则 fail-fast。若采用**负增益模式**（允许 `g_raw<0`）则写 **`a9b_kappa_min := 0`（κ 下界），`g_raw` 下界仍按 `1−1/κ` 不变**，并在 `probe_set` 显式标 `negative_gain: true`。**回放器入口校验 `(1−1/κ, 1−0.2/κ]` 非空、与声明的 `g_raw` 域相交、`κ` 满足上述严格不等式、扫描点数 ≥2，任一不满足直接 fail-fast、不静默构造**；再按**实际 `g_a`** 校验 ≤0.8，超限样本标 `insufficient_samples`、不进 KS。
- `probe_activations.jsonl`：`probe_dump` 产出的**一次**冻结标量快照，逐行 `(unit_key, token_idx, p_dev, p_bar, inv_sigma)`；**【不含 `clamp_lo/hi`】**——边界是 §5.5 Step 3 中 `g_a` 的函数，两轮各按自己 `g_a` 重算（见下）。两轮共用同一份 `p_dev` → 逐 token 一致是**构造保证**，不需要回滚引擎 state。**【v3.16】也不含 `‖H‖_F`**：§9.5 #7 的 τ 标定只统计未缩放 `q = ⟨ΔH_pre,A⟩_F`、`s` 不参与，不需要该量；`probe_dump` 不为此扩字段、§9.1 目录与 17 字段回放契约均不动**
- 每轮 `(clamp_lo, clamp_hi)` 由 `compose_step()` 调用方按 §5.5 Step 3 的 `g_a` 档**重算**：`control(g_a=1) → bit0=0, clamp_lo=p̄−3σ, clamp_hi=p̄+3σ`（`both`）；`damped(g_a<1) → bit0=1, clamp_lo=−INF, clamp_hi=p̄+3σ`（`pos_finite`）。**禁止从冻结快照读单份边界复用到两轮**。
- `compat.json` / `pairs.json` / `calib.json` / `mapping_GA.json` 的**版本快照**（写进 `replay_ref`）。

**输出（持久化，A9b 唯一读这里）**

`replay_p_pre.jsonl` 逐行 **17 字段（§9.1 目录 / A19 同契约）**：

```
unit_key, layer, dir_slot, unit_role, token_idx,
g_tag, g, g_a, alpha_abs, p_dev, p_bar, clamp_lo, clamp_hi,
p_pre, p_tgt, hit_lo, hit_hi
```

- 两轮按 **`(unit_key, token_idx)` 一一对齐**；`g_tag` 区分 control / damped；每行的 `clamp_lo/hi`、`g_a` 是**该轮自己**的边界与增益（`g_a`/`clamp_lo/hi`/`p_tgt` 是「两轮边界各按 `g_a` 重算」的落盘证据，A19 校验项）。**`g` 与 `g_a` 恒等**（`g = g_a = 1+κ(g_raw−1)`，§5.5 Step 1 / A1），同时落盘**仅为审计自校验、不减 17 字段**，A19 校验二者逐 bit 相等。【仅 `unit_role=0` 的 primary 单元成立：independent 的 derived B 单元 `g_b=1/g_a`、`g_raw=NaN`；`probe_set.unit_role` 必须为 0，回放器入口校验，选 derived 直接 fail-fast】
- `p_pre` / `p_tgt` / `hit_lo` / `hit_hi` 全部由 **`compose_step()`（内部调 `clamp_step()`）** 产出（`p_pre` 不截断）；`hit_lo/hit_hi` 因此与线上同 `g_a` 档一致。
- 对照轮 `g=1` → `p_pre ≡ c_j = p_bar_j + α_abs_j`，**在该 unit 内是点质量**；阻尼轮随 `p_dev` 散布。
- **按 `unit_key` 分组**：每个 unit 用**自己的** `c_j`；**`replay_p_pre_abs_dev = mean_j mean_t |p_pre_{j,t} − c_j|`**。**禁止按 §11 的 `S_all` 全轮展平**（多 unit 时各 `c_j` 不同 → 多峰混合，③a 的点质量描述失效）。单 unit 时**退化**为 `|g−1|·mean_t|p_dev−p_bar|`。
- **`replay_p_pre_abs_dev` 只存在于回放报告，线上 `audit_logs.jsonl` 行【不产】该字段**；线上行只记 **`replay_ref`**（文件路径 + sha256），**序列本体不进审计行**（§10.5 / §11）。

**判据对接（§12 A9b）**

- **③a**：按 `unit_key` 分组，对 control / damped 两轮 `p_pre` 经验分布做**双边 KS**。**对照轮是常数序列、存在大量 ties，必须用 exact / tie-corrected p 值**：小样本用 `ks_2samp(method='exact')`，有 ties 时用 **Monte Carlo 置换检验（≥10000 次重排）**；**禁止渐近 p 值**。阈值 `p<0.01`（不预设方向）。可证伪：丢 gain 项 / `κ→0` / `p_dev` 退化常数都会让阻尼轮也成点质量 → KS→0 失败。**【③a 不是幅度判据】**：对照轮为点质量时 KS 统计量下限约 `0.5`，只要阻尼轮非退化 `p<0.01` 几乎恒显著；③a 实质只验「gain 项没丢 / 阻尼轮非点质量」，**幅度敏感性全在 ③b**，报告不得把 ③a 写成随 `g_a` 的幅度或显著性判据（§12 已知限制）。
- **③b（相对阈值）**：阻尼轮 **`replay_p_pre_abs_dev > 0.1σ·|g−1|`**（单 unit 下等价于 `mean|p_dev−p_bar| > 0.1σ`）；对照轮 ≈ 0 作 sanity。
- **`insufficient_samples`（与 ③b 恰好互补）**：**`replay_p_pre_abs_dev ≤ 0.1σ·|g−1|`**（等号归 insufficient）或两轮对齐样本 `<10` → 该轮不计入、重新构造 probe 集重测。**③b 的 `>` 与本条的 `≤` 覆盖全部取值，无「不跳过但必失败」空白**（v3.10 用绝对 `0.1σ` 作 ③b 阈值时，`g_a=0.8, mean|p_dev−p̄|=0.3σ → dev=0.06σ` 落在 `(0.02σ, 0.1σ)` 必挂，已作废）。等价离线判据 `mean|p_dev−p_bar| ≤ 0.1σ`（`p_dev` 列已在输出里）。**阈值中的 `|g−1|` 取【damped 轮】的 `g`：对照轮 `g=1` 使阈值退化为 0，故 insufficient 只对 damped 轮判定，对照轮仅作点质量 sanity 与两轮对齐、不单独判 insufficient；两轮对齐样本 `<10` 则整对不计入**。**不依赖线上缓冲反推**。
- **扫描集 `g_a ∈ (0, 0.8]`**：`g_a→1⁻` 时 `|g−1|→0` 会让 ③a KS→0、③b `replay_p_pre_abs_dev→0` 必然失败，故该退化区的自洽检查**移到扫描集之外、不计入通过/失败**。
- A19 验收：单 unit 单层（`probe_set.unit_role` 必须为 0，选 derived 直接 fail-fast）、两轮对齐、序列落盘 + `replay_ref`、**`clamp_step()` 三处（kernel 经 `compose_step()` / post-write / 回放经 `compose_step()`）同输入逐 bit 一致（三处=调用点，编译产物=device/host 两路，post-write 与回放器同为 host 产物） + kernel Step 5/6 调用点静态检查 + `steer_scalar_cuda_test` 用同一份冻结 `p_dev` 样本做 host/device 函数级单元对拍（全五输出逐 bit 一致，含 ±INF / `g=1` 边界）+ 回放 `hit_*` 与线上 `2×bool` 同口径 + §5.5.1 编译前提静态检查（禁 fast-math / 禁 FMA 收缩 / 单一 header / host `-fno-finite-math-only`）**；**禁止把 A19 写成「kernel 线上 forward 输出 vs 回放器输出」的端到端逐 bit 比对**（两条链路 `p_dev` 不同源）；两轮边界按 `g_a` 重算、按实际 `g_a` 校验扫描集（含严格 `κ > a9b_kappa_min` / 区间非空 / 扫描点数 ≥2）、`g` 与 `g_a` 逐 bit 相等 【仅 `unit_role=0` 的 primary 单元成立：independent 的 derived B 单元 `g_b=1/g_a`、`g_raw=NaN`；`probe_set.unit_role` 必须为 0，回放器入口校验，选 derived 直接 fail-fast】、不触碰引擎 state。

---

## 10. 配置契约与 HTTP 接口

### 10.0 设备开关字段映射表 + 分阶段契约

**唯一权威 = 设备侧 flag**。外部只认一个字段，adapter 每轮无条件下发，彻底消除 sticky；**且只有一处开关**（`SteeringSpec.enabled`），不存在 unit 级静默跳过。

| 层 | 字段 / 接口 | 对客户端 | 职责 |
|---|---|---|---|
| 外部契约 | **HTTP 顶层 `steer`（object \| null）** | ✅ 唯一 | 每轮**必须显式发送**；`null` ≡ `{"enabled":false}` |
| 服务端 | `SteerAdapter::apply(req.steer)` | ❌ | 解析、`IdRegistry` 查表、**无条件**调 `set_enabled(...)`、回显 `steer_ack` |
| 设备权威 | `cvec_set_enabled(bool)`（P0/P1）/ `SteerTable::set_enabled(bool)`（P2） | ❌ | **唯一**驱动 kernel 启停的 flag；`false` → kernel 整体不启动 |
| 上游遗留 | `experimental_speed_projection`（下划线 HTTP 字段） | ❌ **禁止直发** | P0 复用上游二进制时由 adapter **内部**翻译并每轮显式写（含 `false`）；P2 由 SteerTable 接管后废弃 |

**恒等轮**：统一发 `steer: null`（或 `{"enabled":false}`）→ `set_enabled(false)` + `steer_ack.applied=false`。不存在第三种写法。

| 阶段 | 客户端请求体 | 服务端行为 | 引擎 |
|---|---|---|---|
| **P0** | 顶层 `steer: null` 或 `{"request_id":N,"enabled":true,"kappa":0.8}`（最小占位） | adapter 映射到上游字段，**每轮显式写 true/false**；回显 `steer_ack` | `--cvec-mode project` 占位 |
| **P1** | 同上，加 `ttft_mode`、`ttft_trace` | 同上；TTFT 分解打点、两套 graph 选路 | 同上 |
| **P2** | `steer.layers[].dirs[]` 用**字符串 id**（**不含任何系数**） | decider → `mapping_GA` → `SteerCompiler` → `InjectUnit[]` → `set_spec` + `set_enabled` | `--cvec-mode steer` |

> **字段路径三阶段不变**。A5 校验：① 每轮显式下发（省略 → 400）；② `steer_ack` 回显；③ 设备 flag 由 adapter 无条件设置、**无 unit 级第二开关**；④ **同形状**逐 bit 一致。
> **唯一例外**：§10.2.1 的 debug 端点直接收**标准体 `steer` 字段的内容**（不包外层），字段结构与 `steer` 完全一致，仅允许 `coeff_override`；送入同一 `SteerAdapter` 路径，不另立契约。

### 10.1 `llm.provider` 与 `agents[]`

```yaml
llm:
  provider: strata
  steering_capable: true
  session: persistent
  agent_mode: single            # 【拍板 B】本期单 agent
  debug_mode: false             # 默认关闭；开启才注册 /v1/debug/steer（§10.2.1）
  ttft_budget_ms: 60
  ttft_mode: fast
  consistency_level: L0
  graph_fast_spec: 0
  graph_steady_spec: 4          # 独立 key，COLD 期单独捕获
  max_dirs: 16
  max_units: 64
  a9b_g_scan_max: 0.8           # 【§9.6】A9b 回放扫描集【g_a】上限（排除 g→1⁻ 退化区）
                               # probe_set 控的是 g_raw：g_a=1+κ(g_raw−1)，
                               # 故 g_raw ≤ 1 − 0.2/κ，且 g_a>0 → g_raw > 1 − 1/κ
  a9b_kappa_min: 0.2            # 【§9.6】g_raw ≥ 0 约定下 κ 下界
                               # 【校验用严格 κ > a9b_kappa_min】：κ=0.2 时
                               #   g_raw ∈ (−4,0] 只剩 g_raw=0 单点、扫描集无跨度
                               # 且要求有效扫描点数 ≥2，否则 fail-fast
                               # 负增益模式（允许 g_raw<0）：a9b_kappa_min := 0，
                               #   g_raw 下界仍按 1−1/κ 不变，标 negative_gain: true
                               # 回放器按实际 g_a 校验 + 区间非空 fail-fast
  max_audit_gen_tokens: 4096    # 【yaml 配置项，非 CLI flag】Step 6 固定地址审计缓冲
                                #   的 token 容量；每卡各一份（§2.3 / §3.4）
                                #   COLD 期定死；溢出不静默截断，见 §5.4.1 / §13
  epsilon: { GDN: 0.05, QSA: 0.05 }   # → SteeringSpec.epsilon[2]
  steer_layer_range: [4, 44]    # P0 占位；生产按 §9.4 收窄
  preset_switch_settle_rounds: 8

agents:                          # auto_authorize 的落点：agent 级
  - agent_id: 1
    preset: cat_daily
    auto_authorize: false        # true=闲时校准提案自动生效；false=人工授权
                                 # v2.0 §8；不在请求体，不随 preset 版本变化
```

### 10.2 请求体（**按阶段分列**，`steer` 必须在顶层，**标准链路不传系数**）

**P0 / P1 最小占位形态**

```json
{
  "model": "qwen3.8-flash-next-ud-q4_k_xl",
  "messages": [ ... ],
  "enable_thinking": false,
  "reasoning_effort": "low",
  "ttft_mode": "fast",
  "ttft_trace": true,
  "steer": { "request_id": 88421, "enabled": true, "kappa": 0.83 }
}
```

> 注：P0/P1 的 `kappa` 仅为占位的**审计/断言值**，不参与系数合成（`--cvec-mode project` 占位路径不读它）；P2 起 κ 由 decider 输出，仍不从客户端取。

**P2 完整形态**（字符串 id 经服务端 `IdRegistry` 查表；**系数全部服务端合成**）

```json
{
  "model": "qwen3.8-flash-next-ud-q4_k_xl",
  "messages": [ ... ],
  "enable_thinking": false,
  "reasoning_effort": "low",
  "ttft_mode": "fast",
  "ttft_trace": true,
  "steer": {
    "request_id": 88421,
    "agent_id": 1,
    "preset_version": 12,
    "rules_version": 7,
    "enabled": true,
    "layers": [
      { "layer": 31, "layer_group": "QSA", "dirs": [
          { "id": "valence_pos" }
      ]}
    ]
  }
}
```

**字段约束（线上业务链路）**

- **禁止出现系数类字段**：`alpha_norm`、`g_raw`、`alpha_abs`、`g`、`κ`（P2 起）、`coeff_override` → **400**。系数由 `decider → mapping_GA.json → SteerCompiler` 服务端闭环合成（§5.5 / §6.4 / §8）。
- **不得出现 `mode` / `k_add` / `opposite`**：配对关系、`mode`（由 `pairs.json` 的 `cos` 离线判定）、`k_add`（preset 配置）全部服务端决定 → **400**（防绕过 A10 的 bipolar 防护）。
- **`layer_group` 仅作子集筛选提示，不参与 `‖h̄‖` 取值**：服务端按 §5.5 Step 0 的 `group_resolved = (layer%4==3) ? QSA : GDN` **覆写为权威组**，客户端传错组不会用错范数；**覆写后照常处理该层，不丢弃、不 400**（`layer` 是选择符，组由模型结构决定）——例：客户端传 `"QSA"` + `layer=32` → `resolved=GDN`，用 GDN 的 `‖h̄‖/p̄/σ/ε`，审计同时记 `layer_group_requested` 与 `layer_group_resolved`（§11）。与 `mode` / `k_add` 同类处理。
- **两件事不要混为一谈**：① 上一条的**请求体 `layer_group` 字段**＝提示，覆写、照常处理、不 400；② **`pairs.json` 里 pair 声明的 `layer_group`**＝**离线标定扫描建议**，**根本不参与运行时判定、不约束可选层、不产生 400、不进 `dir_registry_sha256`、不触发重标、不拒绝加载**。`calib.json` 按层存标定量，故客户端在 `layer=30`（GDN）注入声明为 `"QSA"` 的 `valence_pos` 是合法的：`group_resolved=GDN`，用该层自己的标定量，审计记 `pair_declared_group` 与 `group_resolved` 供对照。**同一 pair 的 A/B 不会落不同组**，因为 §5.2 要求它们挂同一层 `l`，§5.5 Step 3 编译期校验 `layer` 一致（§9.4）。
- `layer` / `dirs[].id` 是**选择符**（选哪层、哪个方向集），不是系数；允许客户端传。
- `steer: null` / `"enabled":false` → 恒等轮，**必须显式发送**；省略 → 400；嵌套进 `sampling` → 400。
- `enable_thinking=false` + `reasoning_effort=low`：模型默认 xhigh thinking，不关会拖垮首包。**请求级参数，不进 compat**（§9.3）。

#### 10.2.1 离线标定 / A-B 显式覆盖通道（唯一例外）

线上链路**完全不传系数**。需要绕过 decider 直接给 `α_norm`/`g_raw` 做标定或 A/B 时，走**独立端点**：

```yaml
# 仅当 llm.debug_mode: true 时注册；建议仅绑定 127.0.0.1
POST /v1/debug/steer
```

> **端点体 = 标准请求体 `steer` 字段的内容**（即去掉外层 `steer` 包装、不嵌套 `model`/`messages`）；字段结构与 §10.2 的 P2 `steer` 对象完全一致，送入同一 `SteerAdapter` 路径。这是 §10.0「外部唯一契约 = 顶层 `steer`」的唯一形态例外，不是第二套契约。

```json
{
  "request_id": 90001,
  "agent_id": 1,
  "enabled": true,
  "layers": [
    { "layer": 31, "layer_group": "QSA", "dirs": [
        { "id": "valence_pos",
          "coeff_override": {
            "alpha_norm": 0.012,
            "g_raw": 1.22,
            "kappa": 1.0
          } }
    ]}
  ]
}
```

约束：

- `debug_mode=false` 时该端点**不注册**，调用返回 404；标准端点出现 `coeff_override` 恒 400。
- **`coeff_override.kappa` 默认 1.0（不做收缩）**：绕过 decider 时 κ 无来源，若不给会被抹成恒等；debug 样本的 κ **只从此处取**，且 `SteerCompiler` 仍在唯一一处施加（§5.5 / §8）。审计记 `override_kappa`。
- **响应侧**：debug 走同一 `SteerAdapter`，**`steer_ack.kappa` 回显 `coeff_override.kappa`（默认 1.0）**；线上样本回显 decider 的 κ（§10.3）。
- `SteerCompiler` 对 debug 样本写 `coeff_source = "debug_override"`，线上样本恒 `"decider"`（§11）。
- debug 样本**单独标记，不进 TTFT 稳态统计**（§4.4），不进 A1 分位数。
- `mode` / `k_add` 即使在 debug 端点也**不接受覆盖**（A10 防护不因 debug 放开）；`layer_group` 仍按 §10.2 由服务端覆写、照常处理。
- **职责边界（v3.15）**：本端点是**线上系数覆盖通道**，体 = `steer` 字段内容、走同一 `SteerAdapter`、仍进常驻 session，**不含 `messages` / probe 集 / 回放控制字段**，也**不承担 A9b ③a/③b 的 `p_pre` 序列回放**。回放由 **§9.6 的独立离线 CLI `steer_replay`** 完成（不注册 HTTP、不进 session、不碰引擎 state），链接 **§5.5.1 `compose_step()` / `clamp_step()`** 而非整个 `SteerCompiler` Step 0–6，其输出 `replay_p_pre.jsonl` 是 A9b 唯一数据源；**kernel Step 5/6 直接调 `compose_step()`**（与回放器同一函数）；**线上 post-write 只调 `clamp_step()`**（缓冲不含 `p_dev`、不反推、`g=1` 不除零）；审计以 `replay_ref` 引用（§10.5 / §11 / A19）。

### 10.3 响应新增字段（**P2 典型样本**；分项按 critical 口径精确加总）

```json
"usage": {
  "steer_ack": { "applied": true, "units": 2, "layers": 1, "kappa": 0.83,
                 "dir_registry_sha256": "9f2c…", "device_flag": true },
  "ttft_ms": 38.7,
  "ttft_breakdown_basis": "critical",
  "ttft_breakdown_ms": {
    "decider": 0.4, "steer_parse": 0.5, "incremental": 11.2,
    "first_decode": 24.6, "ple": 0.2, "expert": 0.5,
    "predictor": 0.9, "clamp": 0.4
  },
  "restore_calls": 0,
  "state_epoch": 12052,
  "incremental_tokens": 4,
  "prefix_tokens_total": 12048,
  "expert_hit_rate": 0.983,
  "prefetch_hit_rate": 0.71,
  "redundant_transfer_rate": 0.09,
  "window_spill_rate": 0.02,
  "graph": "G_fast",
  "audit_truncated": false
}
```

**加总核验**：`0.4+0.5+11.2+24.6+0.2+0.5+0.9+0.4 = 38.7 = ttft_ms` ✓。分项全部取 **critical** 值；`ttft_breakdown_basis` 明示口径，wall 分项可选字段 `ttft_breakdown_wall_ms` 仅诊断用。

> **阶段说明**：`steer_ack.units` 与 `dir_registry_sha256` **从 P2 起才有**（P1 仍是 `--cvec-mode project` 占位、无 `InjectUnit`）。**P1 阶段** `steer_ack` 只含 `{applied, kappa, device_flag}`，`units` 字段不出现。**38.7ms P1 即可测得**，P2 复测应保持一致。
> **debug 样本**：`steer_ack.kappa = coeff_override.kappa`（默认 1.0），审计 `override_kappa` 同步；线上 `steer_ack.kappa` 为 decider 的 κ。`units` 等字段阶段口径同上。
> **`audit_truncated`**：`true` 时该轮 Step 6 审计缓冲溢出，不进 A9/A9b / A1 稳态样本（§4.4 / §5.4.1 / §11）。

### 10.4 术语消歧（消除连字符/下划线两种词性）

| 写法 | 词性 | 含义 |
|---|---|---|
| `experimental-speed-projection`（**连字符**） | **Strata 构建特性 / 包名** | cvec-hooks 分支提供的残差流投影能力 + 随仓库分发的 `data/experimental-speed-projection/` 向量文件。§13 提到的「installer 对 Swift 1.5 / Coder 变体拒绝启用」说的是**这个包** |
| `experimental_speed_projection`（**下划线**） | **上游 HTTP 请求字段 bool** | Strata server 的 per-request sticky 开关。§5.1 / §10.0 说的是**这个字段**；本方案禁止客户端直发，仅 `SteerAdapter` 内部翻译 |
| `cvec` / `controlvector` | 格式 / 算子 | `controlvector` 是 GGUF 格式；`cvec` 是 Strata 的 kernel 命名空间 |

三者不是同一物，不得互换。

### 10.5 字段命名唯一表（实现按此取名）

| 概念 | **唯一字段名** | 出现位置 |
|---|---|---|
| IdRegistry 哈希 | **`dir_registry_sha256`** | `compat.json`、`steer_ack`、审计；**只含 `id→index + mode`，不含 `pairs.json.layer_group` 声明、不含 `k_add`**（§5.5 / §9.3） |
| G/A 映射哈希 | `mapping_GA_sha256` | `compat.json`、审计 |
| compat 文件自哈希 | `compat.json.sha256` | `compat.json` 顶层 |
| 审计里的 compat 引用 | **`compat_sha256`** | 审计；**等价关系**：`audit.compat_sha256 := compat.json.sha256` |
| chat 模板哈希 | `chat_template_sha256` | `compat.json`、审计 |
| 会话单调版本 | `state_epoch` | 响应、审计 |
| 系数来源 | **`coeff_source`** | 审计；`"decider"` / `"debug_override"` |
| Assistant Axis 轴版本 | **`assistant_axis_sha256`** | `compat.json`、**`audit_logs.jsonl`**；**【v3.18】= sha256(排序后 47 个 `assistant_axis.<l>` 张量 `[l∈1,47]` ++ `tau_gdn` ++ `tau_qsa` ++ **`tau_calib_meta_sha256`**)**（第 4 项输入，见下表）；**不含 `[48]` 全表的 layer 0 零行**（该行置零、不读、loader 豁免；A14 逐 bit 一致检查的是 48 行物理全表副本，与本哈希是两个不同用途的检查、各自成立）；`tau_calib_meta` 变更 → `tau_calib_meta_sha256` 变 → 本哈希变 → 全量重标 + 不匹配拒绝加载降级恒等（§9.3 / §9.5 #7 / A17）；与 §9.3 compat 匹配同值，A17 校验（**v3.15 补审计追溯**） |
| capping 阈值版本（GDN 组） | **`tau_gdn`** | `calib.json`、**`audit_logs.jsonl`**；本轮生效的 GDN 组 τ 数值 = **`max(0, p99(Q_GDN))`**（非负有限；p99≤0 取 0 并在 `tau_calib_meta` 标 `triggerable=false`；**【v3.18】该标记仅表高分位非正、线上正 q 仍按 τ=0 触发 capping，不是「不触发」**，§9.5 #7 / §13） |
| capping 阈值版本（QSA 组） | **`tau_qsa`** | `calib.json`、**`audit_logs.jsonl`**；本轮生效的 QSA 组 τ 数值 = **`max(0, p99(Q_QSA))`**（非负有限；p99≤0 取 0 并在 `tau_calib_meta` 标 `triggerable=false`；**【v3.18】该标记仅表高分位非正、线上正 q 仍按 τ=0 触发 capping，不是「不触发」**，§9.5 #7 / §13） |
| **τ 标定元信息版本** | **`tau_calib_meta`** / **`tau_calib_meta_sha256`** | **【v3.18 字段登记】**`calib.json`（meta 本体：group 分桶 / `g_a` 三档覆盖 / 样本量 / 分位数 / `max(0,·)` 结果 / `triggerable` 标记）、`compat.json` + **`audit_logs.jsonl`**（`tau_calib_meta_sha256`）；= sha256(**规范化序列化** `tau_calib_meta`，键排序 + 固定数值格式)，**作为第 4 项输入进 `assistant_axis_sha256`**；meta 变更 → 换哈希 → 全量重标（§9.1 / §9.3 / §9.5 #7 / A17）。**`triggerable=false` 只表高分位非正、不是 capping 不触发**（§9.5 #7 / §13） |
| 层级 gate 表版本 | **`omega_tilde_layer_sha256`** | **`audit_logs.jsonl`**；= sha256(本轮 §5.5 Step 5 算出的 `omega_tilde_layer[48][4]` **CPU 侧 `[48]` 全索引权威全表副本**)，逐轮可追溯；**【v3.17】含 `U_ℓ=0` 行（含 layer 0）的 uniform `{1/4,…}` 哨兵值**，口径单一、无排除逻辑；每卡下发的是同一份全表副本（不是紧凑 24 行），哈希取 CPU 侧权威全表、每卡副本与之逐 bit 一致（§2.3 / §5.5 loader / A14 / A17）；**与 `tau_layer` 的 CPU 权威全表副本是两张不同的表、不是「同一份」**；与 `assistant_axis_sha256` 不同层、不互换 |
| **响应 κ** | **`steer_ack.kappa`** | **仅响应**；线上 = decider κ，debug = `coeff_override.kappa`（默认 1.0） |
| **debug 覆盖 κ（审计）** | **`override_kappa`** | **仅审计**（debug 样本）；与 `steer_ack.kappa` 不同层，不互换 |
| 投影口径 | **`projection_path`** | `compat.json`、审计；三值枚举见 §9.3 |
| 单元角色 | **`unit_role`** | `InjectUnit`、`inject_units[]` 审计；`0=primary` / `1=derived_opposite` |
| 层组权威覆写 | **`layer_group_requested` / `layer_group_resolved`** | 审计（§5.5 Step 0 / §10.2） |
| pair 声明组（仅对照） | **`pair_declared_group`** | 审计（§5.5 Step 0 / §10.2）；**不进任何哈希** |
| 单侧极性（派生，非 InjectUnit 字段） | **`clamp_side`** | 审计；`neg_finite` / `pos_finite` / `both`，由 `clamp_lo/hi` 有限性派生；kernel 不读 |
| steer 后负侧偏离（ε 缩放前） | **`d_neg`** | 审计 / 验收（A9 ①，**仅 `neg_finite`**） |
| steer 后正侧偏离（ε 缩放前） | **`d_pos`** | 审计 / 验收（A9b ①，**仅 `pos_finite`**） |
| 负侧钳位命中（分组） | **`clamp_hit_neg`** | 审计 / 验收（A9 ②）；**仅 `neg_finite` 单元、仅 `hit_lo` bool**，其他档恒 0 不累加 |
| 正侧钳位命中（分组） | **`clamp_hit_pos`** | 审计 / 验收（A9b ②）；**仅 `pos_finite` 单元、仅 `hit_hi` bool**，其他档恒 0 不累加 |
| `both` 档钳位命中 | **`clamp_hit_both`** | 审计 / A10；**仅 `both` 单元 `(hit_lo ∨ hit_hi)`**；满足 `sat = neg + pos + both` |
| **全档饱和计数** | **`clamp_hit_sat`** | 审计 / A10 饱和统计；**全档 `(hit_lo ∨ hit_hi)`**，恒等于 `neg + pos + both` |
| **全档正侧上界命中（纯诊断）** | **`clamp_hit_pos_upper`** | 审计 / A10 饱和统计与集合恒等式校验；**全档、仅 `hit_hi` bool、不按 `clamp_side` 分组**。恒等于 `clamp_hit_pos + (both 档 hit_hi 数)`；与 `sat`（`lo∨hi`）不同字段、不混用。**v3.9 起不作 A9b 判据**（③a 改比 `p_pre`） |
| 钳位前目标绝对投影 | **`p_pre`** | Step 6 **线上 per-token 缓冲 float**（`p̄+Δp`，不截断）；**kernel Step 5/6 由 §5.5.1 `compose_step()` 产出** `p_pre`/`p_tgt`/`Δp_eff`/`hit_*`，缓冲照写 `1×float + 2×bool`；**缓冲【不存 `p_dev`】**，`p_tgt` 由 post-write 用 `clamp_step()` 重算（**不调 `compose_step()`、不反推 `p_dev`，`g=1` 不除零**）。**线上缓冲【不参与 A9b】**（固定 GPU 地址、下轮覆盖）；A9b ③a/③b 的唯一数据源是 **`replay_p_pre.jsonl`**（§9.6 离线回放器逐行持久化、两轮按 `(unit_key, token_idx)` 对齐） |
| 回放散布幅度（③b，线上不产） | **`replay_p_pre_abs_dev`** | **仅存在于 §9.6 回放报告**，`audit_logs.jsonl` 行【不产】此字段。= **`mean_j mean_t \|p_pre_{j,t} − c_j\|`，`c_j = p̄_j + α_abs_j` 为【该 unit 自己】的对照基线**（按 `unit_key` 分组，禁止全轮展平）；③b 通过 `> 0.1σ·\|g−1\|`、insufficient `≤ 0.1σ·\|g−1\|`（恰好互补，§9.6 / A9b） |
| 回放 probe 集 | **`probe_set` / `probe_activations`** | §9.1 / §9.6；单 unit 单层、**`probe_set.unit_role` 必须为 0（primary；回放器入口校验，选 derived 直接 fail-fast）**、两轮 `g_raw`、同 `α_abs`/`κ`、**按实际 `g_a ≤ 0.8` 校验（`g_raw ≤ 1−0.2/κ`）**、**严格 `κ > a9b_kappa_min: 0.2`（排除等号单点）+ 有效扫描点数 ≥2**，或标 `negative_gain: true`（`a9b_kappa_min := 0`、`g_raw` 下界仍按 `1−1/κ`）；快照由 P1 标定期 `probe_dump` 跑一次离线 forward 把 `p_ℓ` 投影 D2H 成 float 落盘，**不含 `clamp_lo/hi`**（每轮按 `g_a` 重算） |
| 回放输出序列 | **`replay_p_pre` / `replay_ref`** | `replay_p_pre.jsonl` = A9b 唯一序列数据源；**逐行 17 字段**（`unit_key, layer, dir_slot, unit_role, token_idx, g_tag, g, g_a, alpha_abs, p_dev, p_bar, clamp_lo, clamp_hi, p_pre, p_tgt, hit_lo, hit_hi`）与 §9.1 目录 / §9.6 / A19 完全一致，`g_a`/`clamp_lo/hi`/`p_tgt` 是「两轮边界各按 `g_a` 重算」的落盘证据；**`g` 与 `g_a` 恒等（`g = g_a = 1+κ(g_raw−1)`），同时落盘仅为审计自校验、A19 验逐 bit 相等**【仅 `unit_role=0` 的 primary 单元成立：independent 的 derived B 单元 `g_b=1/g_a`、`g_raw=NaN`；`probe_set.unit_role` 必须为 0，回放器入口校验，选 derived 直接 fail-fast】；`audit_logs.jsonl` 行只记 `replay_ref`（路径 + sha256），**序列本体不进审计行**（§9.1 / §9.6 / §11 / A19） |
| **首次** ε 缩放比（轮级诊断） | **`epsilon_scale_factor`** | 仅 `audit_logs.jsonl` **行级标量** = **`min( __uint_as_float(卡0.eps_min_bits), __uint_as_float(卡1.eps_min_bits) )`**（**两卡合并，禁止只读单卡**）；归约的是 **Step 8 首次缩放比 `s(l,t)`，不含收尾 `Projε` 的 `λ`**；由 GPU `atomicMin` 归约到 COLD 固定地址、`t4` CPU 读回；不进 per-token 缓冲、**仅作诊断、不代表最终总缩放比**，不用于任何换算（§5.4.1 Step 8 / §6.4） |
| **首次** ε 缩放触发次数 | **`epsilon_scale_triggered_count`** | 仅 `audit_logs.jsonl` **行级标量** = **`卡0.eps_trigger_count + 卡1.eps_trigger_count`**（**两卡求和，禁止只读单卡**）；**只计 `s(l,t)<1`，不含收尾 `Projε` 的 `λ<1` 触发**；由 Step 8 GPU `atomicAdd` 归约、`t4` CPU 读回 |
| Step 8 归约标量（device） | **`eps_min_bits` / `eps_trigger_count`** | COLD 期固定地址 `uint32`（**每卡一份**），CPU 每轮 `set_spec` 重置；`t4` 按 `min` / 求和合并两卡；**不暴露给 kernel 之外的写入者**（§5.4.1 Step 8 / A17） |
| **审计缓冲溢出标记** | **`audit_truncated`** | 响应 `usage`、审计；`true` → 该轮不进 A9/A9b / A1 |
| 溢出 token 数 | **`audit_overflow_tokens`** | 审计（仅 `audit_truncated=true`） |

---

## 11. 审计

`audit_logs.jsonl` 每轮一行：

```
ts, request_id, agent_id, preset_version, rules_version, dynamics_model_id,
dynamics_adapter_version,
compat_sha256, chat_template_sha256, dir_registry_sha256, mapping_GA_sha256,
assistant_axis_sha256, tau_gdn, tau_qsa, omega_tilde_layer_sha256, tau_calib_meta_sha256,   ← 【v3.15】capping 轴版本 / 阈值版本 / 层级 gate 表版本；【v3.18】τ 标定元信息版本（字段名登记，meta 本体在 calib.json 的 tau_calib_meta；§10.5 / A17）
projection_path, coeff_source, override_kappa,
steer_ack (applied / units / layers / kappa / dir_registry_sha256 / device_flag),
preset_patch_auto_authorize,
layer_group_requested, layer_group_resolved, pair_declared_group,
RSV_hash, c_vector, validity_mask,
{P_q} 原始分布, u_q, mu, kappa,
alpha_norm_set, g_raw_set,                    ← 【仅 primary 单元】服务端合成结果；
                                                derived 单元无独立 raw，不列入
inject_units[] {layer, dir_slot, layer_group, unit_role,
                alpha_abs, g, g_raw(nullable), p_bar, inv_sigma,
                clamp_lo, clamp_hi, write_weight[4], flags, pair_mode, opp_unit_index},
clamp_side, d_neg, d_pos,                ← 【线上不产 replay_p_pre_abs_dev】
replay_ref,                              ← 【§9.6】回放输出文件引用（路径 + sha256）；
                                           序列本体 + replay_p_pre_abs_dev 在回放报告，
                                           不进线上审计行
clamp_hit_neg, clamp_hit_pos, clamp_hit_both, clamp_hit_sat, clamp_hit_pos_upper,
epsilon_clamp_applied, epsilon_group, epsilon_scale_factor, epsilon_scale_triggered_count,
audit_truncated, audit_overflow_tokens,
graph 选路, ttft_breakdown_ms, ttft_breakdown_basis,
restore_calls, state_epoch, incremental_tokens, prefix_tokens_total,
expert_hit_rate, prefetch_hit_rate, redundant_transfer_rate, window_spill_rate,
consistency_level, shadow_decode_kl (L1/L2),
preset_switch_seq, switch_settle_rounds,
output_token_ids_hash
```

> `flags` 只含 `bit0=one_sided_clamp`（**仅审计 / 编译期断言，kernel 不读取该位；物理上随 `InjectUnit` 在输入里**）/ `bit1=path_b`（kernel 读，路径 A/B）；**不含 enabled 位**（§5.4 / §10.0 单一开关）。
> **`g_raw` 对 `unit_role=1` 的 derived 单元：C++ 侧为 `quiet_NaN()`，序列化为 JSON `null`**，**不回填 0 / 1.0**；`alpha_norm_set` / `g_raw_set` 只记 primary 合成结果（§5.4.0）。
> **`clamp_side` 是派生审计量，不是 `InjectUnit` 字段、不下发 GPU、kernel 不读**：由 `clamp_lo/hi` 有限性派生——`clamp_lo` 有限且 `clamp_hi=+INF` → `neg_finite`；`clamp_lo=−INF` 且 `clamp_hi` 有限 → `pos_finite`；两侧有限 → `both`。`none`（两侧 ±INF）由 §5.5 Step 3 编译期拦截。只用于 A9/A9b 分组与 A10 饱和统计。
> **`p_pre` / `d_neg` / `d_pos` 口径**：Step 6 per-token 缓冲的 float 存 **`p_pre = p_bar + Δp`（钳位前目标绝对投影，不截断）**，**缓冲【不存 `p_dev`】**；**kernel Step 5/6 直接调 §5.5.1 `compose_step()`** 产出 `p_pre` / `p_tgt` / `Δp_eff` / `hit_lo` / `hit_hi`（缓冲只写其中的 `p_pre` + `2×bool`），**禁止另写内联公式**；`p_tgt` 由 CPU post-write 用 **`clamp_step(p_pre, clamp_lo, clamp_hi)`** 重算（输入 `p_pre` + `inject_units[].clamp_lo/hi`，零额外写入、缓冲仍 8B）；**不调 `compose_step()`、不反推 `p_dev`（`g=1` 会除零，A9b 对照轮 / `g_a=1` 两支必现）**；`hit_lo/hit_hi` 已在缓冲 `2×bool` 里，`clamp_step()` 仅作口径校验（A9 ① / A19 ①，编译前提见 §5.5.1）。`d_neg = max(0, p_bar − p_tgt)` / `d_pos = max(0, p_tgt − p_bar)` 的**轮内均值**是 **Step 6 目标绝对投影、Step 8 首次 ε 缩放与 capping【前】** 的偏离量，**与合成后的 `ΔH_final` 不同量纲 / 不同对象、二者【无可靠换算关系】**（中间还隔首次 ε 缩放、总投影 capping 与收尾投影）；**轮级 `epsilon_scale_factor` 仅作诊断、不用于任何换算**，A10 的最终幅度直接测 `ΔH_final`。`d_neg` **只统计 `neg_finite` 单元**、`d_pos` **只统计 `pos_finite` 单元**；`both` 档二者**不进 A9/A9b，也不作为 A10 判据**。**`p_pre` 序列不受 clamp 截断成常数的影响**。但**线上 Step 6 缓冲是 COLD 固定 GPU 地址、下一轮覆盖，【不参与 A9b】**；A9b ③a（双边 KS）/ ③b（`replay_p_pre_abs_dev`）的唯一数据源是 **§9.6 离线标量回放器输出的 `replay_p_pre.jsonl`**（逐行持久化、两轮按 `(unit_key, token_idx)` 对齐），**线上审计行【不产】`replay_p_pre_abs_dev`**、只记 `replay_ref`（路径 + sha256）。`replay_p_pre_abs_dev` **按 `unit_key` 分组**：每个 unit 用自己的 `c_j = p_bar_j + α_abs_j`，`replay_p_pre_abs_dev = mean_j mean_t |p_pre_{j,t} − c_j|`，**禁止全轮展平**（多 unit 时各 `c_j` 不同 → 多峰混合）。
> **`pos_finite` 档负侧不设防**：`clamp_lo=−INF` → `p_tgt` 无下界，`d_neg` 允许 `>3σ` 甚至无界——**这是设计意图（只抑制正侧），不构成越界、不进 A9b 判据**。A9b 只约束正侧。**对照轮 `both` 的 `clamp_lo` 虽有限，但 A9b ③a/③b 比的是【钳位前 `p_pre`】而非 `p_tgt`、也不取任何 `hit_*` bool**，故完全不引入负侧边界混淆。
> **钳位命中字段：全部由 Step 6 同一 `2×bool`（`hit_lo` / `hit_hi`）原始缓冲 post-write 汇总，零额外 per-token 写入。设 `S_all` 为本轮全部 unit×token 样本**集合**（`U_ℓ` 是「本层 unit 数」整数，两者不同义、不混用），三档 `clamp_side` 互斥且覆盖 `S_all`：**
> - **`clamp_hit_neg`** = `#{u ∈ neg_finite : hit_lo}` → A9 ②；其他档恒 0、不累加。
> - **`clamp_hit_pos`** = `#{u ∈ pos_finite : hit_hi}` → A9b ②；其他档恒 0、不累加。
> - **`clamp_hit_both`** = `#{u ∈ both : hit_lo ∨ hit_hi}` → A10。
> - **`clamp_hit_sat`** = `#{u ∈ S_all : hit_lo ∨ hit_hi}` → **A10 全档饱和统计**。**严格恒等式 `clamp_hit_sat = clamp_hit_neg + clamp_hit_pos + clamp_hit_both`**（实现必须校验，禁止三套独立计数互相对不上）。
> - **`clamp_hit_pos_upper`** = `#{u ∈ S_all : hit_hi}` → **纯诊断 / A10 饱和与集合恒等式校验，v3.9 起【不作 A9b 判据】**（③a 改比 `p_pre`）。恒等式 **`clamp_hit_pos_upper = clamp_hit_pos + #{u ∈ both : hit_hi}`**（`neg_finite` 档 `clamp_hi=+INF` 故该项为 0）。与 `clamp_hit_sat` 的区别：`sat` 是 `hit_lo ∨ hit_hi`，`pos_upper` **只 `hit_hi`**；二者不同字段、不混用。
> `both` 档的截住次数**只进 `clamp_hit_both` / `clamp_hit_sat` / `clamp_hit_pos_upper`（按上式）**，不会污染 A9 ② 的单调性判据（v3.7 处置 / A9 ②）。
> **`epsilon_scale_factor` / `epsilon_scale_triggered_count` 是每轮两个行级标量**，**数据来源 = Step 8 GPU 归约**：COLD 期 2 个固定地址 `uint32`（`eps_min_bits` / `eps_trigger_count`，每卡一份），CPU 每轮 `set_spec` 重置（`0x3F800000` / 0）；Step 8 每 `(layer,token)` **1 次必做 `atomicMin` + 仅 `s<1` 时 1 次条件 `atomicAdd`（至多两次）**，**每卡各归约自己那 24 层**，`t4` post-write 由 CPU 读回两卡并按 `epsilon_scale_factor = min(卡0, 卡1)`、`epsilon_scale_triggered_count = 卡0 + 卡1` **合并**后写 `audit_logs.jsonl` 行（§5.4.1 Step 8 / §6.4）；**禁止只读单卡**。**不进 §5.4.1 Step 6 的 8B per-token 缓冲、不扩 8B→12B**，故缓冲仍 `1×float(p_pre) + 2×bool` / 512B·token⁻¹ / 2MiB·卡⁻¹；但**确实新增 2 个固定地址 device 标量 + 每 `(layer,token)` 1 必做 + 1 条件的 atomic**，开销并入 §4.1 既有 `<0.5ms` 行、不新增关键路径项、加总不变。**两标量归约的是【首次 ε 缩放比 `s`】，不含收尾 `Projε` 的 `λ`；`epsilon_scale_triggered_count` 只计 `s<1`、不含收尾投影触发；`λ` 不归约、不记字段**。**仅作诊断、不代表最终总缩放比**，不用于把 `d_neg/d_pos` 换算成最终幅度；A17 静态检查归约存在且每轮被重置。
> **`audit_truncated` / `audit_overflow_tokens`**：Step 6 固定地址缓冲按 `max_units × max_audit_gen_tokens` **每卡各一份**分配；溢出 token 不写入、只计数，该轮不进 A9/A9b / A1 稳态样本（§4.4 / §5.4.1 / §13）。
> `coeff_source = "debug_override"` 的样本单独标记，不进 TTFT 稳态统计与 A1。

校准 LLM 可读包括梦境 / 日记 / 叙事层在内的全部材料；`auto_authorize`（agent 级，§10.1）控制提案自动通过或人工授权。

---

## 12. 验收标准

| 编号 | 判据 |
|---|---|
| A1 | 稳态 **TTFT p50 ≤ 45ms、p95 ≤ 60ms**，按**实测分位数**判定；`ttft_breakdown_basis` 明示；冷启动 / PLE 首见 / 缓存驱逐 / L1·L2 分叉 / **debug 覆盖样本** / **`audit_truncated=true` 轮**单独标记；报告记录实测长尾抖动与 11.2ms 预算余量 |
| A2 | **`restore_calls = 0` 全轮次**；`state_epoch` 严格单调递增；`incremental_tokens` ≤ 个位数；**排除 L1/L2 的合法 state 分叉** |
| A3 | 增量 token 走 decode 路径，未触发 8192-chunk prefill 调度 |
| A4 | `G_fast` spec=0、`G_steady` spec=4；两套 graph COLD 期捕获，运行期零重捕获；`graph_steady_spec` 为独立 key 未被命令行覆盖 |
| A5 | 每轮显式下发 `steer`（省略→400）、`steer_ack` 回显、adapter 无条件 `set_enabled`；**不存在 unit 级第二开关**；`steer.enabled=false` 与未加载向量 build **在同形状重放下逐 bit 一致**（GDN backend 非 batch-invariant，跨形状一律 score-level 比对） |
| A6 | 权重零磁盘 I/O：`ple-io ram`、专家全 pinned、页缓存项恒 0、稳态无 major page fault、swap 恒 0；**落盘 111.33GB 与运行时占用按 §2.1 口径分别对账，不相减** |
| A7 | 注入只改残差流写回；native router logits、专家计算、QSA KV 写入侧均未被 hook |
| A8 | `compat.json` 任一项不匹配 → 拒绝加载 steer 并降级恒等，不静默兼容（仅指 §9.3「触发全量重标」项） |
| **A9** | **【拍板 A】bipolar 放大档 `g_a>1`（`clamp_side=neg_finite`，`bit0=1`，`clamp_lo=p̄−3σ` 有限、`clamp_hi=+INF`）**。单轴下无独立 B 单元，判据用可测量两项：① **测 steer 后而非 steer 前**：`p_tgt` 为目标绝对投影，`d_neg = max(0, p̄−p_tgt)`，默认聚合＝本轮全部 generation token 的**轮内均值**（同时报峰值 / 末 token）；**【kernel 与 post-write 两份恒等】** kernel Step 5/6 **调 §5.5.1 `compose_step()`**（内部 `clamp_step()`）算一份 `p_tgt` / `Δp_eff` / `hit_*`（Step 7 回写必须用钳位后的值），CPU post-write 用 `inject_units[].clamp_lo/hi` 经 `clamp_step()` 重算一份供 `d_neg/d_pos`/`clamp_hit_*` 审计（**缓冲含 `p_pre`+`2×bool`、不含 `p_dev`，post-write 不调 `compose_step()`、不反推**），**二者数值恒等（编译前提见 §5.5.1）、不得因「审计已有」而省掉 kernel 钳位**（A19 ①）。随 `g_a` 增大 **先增后饱和、恒 `d_neg ≤ 3σ`**（因有限下界 `p_tgt ≥ p̄−3σ`），不出现无界增长——**不写「单调下降」**。`p_ℓ`（Step 3 输入投影）不随 `g_a` 变，**只作自变量对照**。② **`clamp_hit_neg`**（仅 `neg_finite` 分组计数，被有限 `clamp_lo` 截住的 token 数）**在 `g_a>1` 扫描集内**随 `g_a` 增大**单调不减**；**跨档不计入**（`g_a<1` 的 `pos_finite` 档该计数恒 0，0→正的跳变不是单调函数）。`Δp_eff ≥ clamp_lo − p̄` 恒成立，**仅作 sanity check、不计入判据**。**唯一整体恒等基线是 `κ→0`（`g→1` 且 `α→0`）**；**`g_a=1` 档分两支、均属 `clamp_side=both` / `bit0=0`，不进 A9/A9b 判据**：① `g_raw_a=1` 且 `κ>0` → `α_abs≠0`、`Δp≠0`、**注入不恒等**；② `κ→0` → `α_abs=0`、`Δp=0`、**整体恒等**。**不得把 `κ→0` 划入「不恒等」**。①/② 均为 **ε 缩放前**的 Step 6 目标投影观测量，不代表最终 `ΔH_final` 幅度（§11 / A10） |
| **A9b** | **bipolar 阻尼档 `g_a<1`（`clamp_side=pos_finite`，`bit0=1`，`clamp_lo=−INF`、`clamp_hi=p̄+3σ` 有限）——对称判据，不复用 `d_neg`**。**【口径分组 upfront】①② 按 `clamp_side` 分组、只统计单侧单元（`bit0=1`）、读线上 Step 6 缓冲；③a/③b 是【§9.6 离线标量回放器】的两轮跨档比较，数据源为 `replay_p_pre.jsonl`、按 `unit_key` 分组，不读线上缓冲**。① `d_pos = max(0, p_tgt−p̄)` 轮内均值，恒 `d_pos ≤ 3σ`（因有限上界）、无无界增长，与 A9 镜像；`p_ℓ` 只作自变量对照。**【负侧不设防】**本档 `clamp_lo=−INF`，`p_tgt` 无下界、`d_neg` 允许 `>3σ` 甚至无界——**设计意图，不构成越界、不进本判据**；A9b 只约束正侧。② **`clamp_hit_pos`**（仅 `pos_finite` 分组计数）可测（≥0），**纯观察、不作硬判据**。③ **【v3.11：比钳位前 `p_pre`，数据源落 §9.6 回放器】** 设 `p_pre = p̄ + Δp = p̄ + α_abs + (g−1)(p_dev−p̄)`（**不截断**）。**前置（§9.6，可落地）**：独立离线 CLI `steer_replay`，**不进常驻 session、不跑引擎 forward、不读写 GDN/QSA state**（故不与 §1.2 / §3「不回滚 / 不重置 state」冲突）；输入 `probe_set.json`（**单 unit 单层**，`unit_key=(layer, dir_slot, unit_role)` 唯一）+ `probe_activations.jsonl`（由 **P1 标定期 `probe_dump`** 跑一次离线 forward 把 `p_ℓ` 投影 D2H 成 float 冻结的逐 token `p_dev` 标量快照，**不含 `clamp_lo/hi`**）；复用 **§5.5.1 `compose_step()`（**kernel Step 5/6 + 回放器共用**）+ `clamp_step()`（钳位 / `hit_*`）两个 `__host__ __device__` 纯标量函数**（kernel / 线上 post-write / 回放器编译同一份源码；**kernel 直接调 `compose_step()`、线上 post-write 只调 `clamp_step()`、不反推 `p_dev`**；**不是**链接整个 `SteerCompiler` Step 0–6）重放两轮，仅切 `g_raw`（`control: g_raw=1 → g_a=1`；`damped: g_raw<1 → g_a<1`），同 `α_abs`、同 `κ>0`；**两轮 `clamp_lo/hi` 各按本轮 `g_a` 由 §5.5 Step 3 重算**（control→`both` 双侧有限 / damped→`pos_finite` `clamp_lo=−INF`），`hit_lo/hit_hi` 由 `clamp_step()` 产出、与线上同档一致；`p_dev` 逐 token 一致由【冻结快照共用】构造保证，无需回滚引擎 state。输出 `replay_p_pre.jsonl` 逐行持久化并按 `(unit_key, token_idx)` 两轮对齐，线上审计行只记 `replay_ref`、**不产 `replay_p_pre_abs_dev`**。**扫描集按【实际 `g_a`】硬限定 `g_a ∈ (0, 0.8]`**：`g_a = 1+κ(g_raw−1)`，故 `probe_set` 的 `g_raw` 须满足 **`1 − 1/κ < g_raw ≤ 1 − 0.2/κ`**（`κ=0.83 → g_raw ≤ 0.759`）；**`g_raw≥0` 约定下严格 `κ > a9b_kappa_min: 0.2`**（排除等号单点；否则须标 `negative_gain: true`，即 `a9b_kappa_min := 0`、`g_raw` 下界仍按 `1−1/κ`），回放器入口校验区间非空 + 有效扫描点数 ≥2（否则 fail-fast）并按实际 `g_a` 校验，超限标 `insufficient_samples`。`g_a→1⁻` 时 `\|g−1\|→0` 会让 ③a KS→0、③b `replay_p_pre_abs_dev→0` **必然失败**，该退化区自洽检查**移到扫描集之外、不计入通过/失败**。**③a（主判据，双边 KS on `p_pre`）**：按 `unit_key` 分组，每个 unit 用自己的对照基线 `c_j = p̄_j + α_abs_j`；对照轮 `g=1` → `p_pre ≡ c_j` 在**该 unit 内**为**点质量**，阻尼轮随 `p_dev` 散布 → 比较两轮 `p_pre` 经验分布，**双边 KS `p<0.01`（不预设方向）**。**对照轮是常数序列、存在大量 ties → 必须用 exact / tie-corrected 双边 p 值**（小样本 `ks_2samp(method='exact')`；有 ties 用 **Monte Carlo 置换检验 ≥10000 次重排**），**禁止渐近 p 值**。**【③a 不是幅度判据】**：对照轮点质量时 KS 统计量下限约 `0.5`，阻尼轮非退化则 `p<0.01` 几乎恒显著；③a 实质只验「gain 项没丢 / 阻尼轮非点质量」，**幅度敏感性全在 ③b**，报告不得把 ③a 写成幅度或显著性判据（§12 已知限制）。可证伪（丢 gain 项 / `κ→0` / `p_dev` 退化常数都会让阻尼轮也成点质量 → KS→0 失败）。**禁止按 §11 的 `S_all` 全轮展平**（多 unit 时各 `c_j` 不同 → 多峰混合，点质量描述失效）。**不依赖越界、不依赖工作点 `α_abs`、不会恒跳过、不预设方向**；与 §9.5 #6「不是 `g_a` 的单调函数」一致。**③b（独立辅判据，相对阈值）**：`replay_p_pre_abs_dev = mean_j mean_t \|p_pre_{j,t} − c_j\|`（**按 unit 分组各减自己的 `c_j`**），单 unit 时退化为 `\|g−1\|·mean_t\|p_dev−p̄\|`；阻尼轮通过 **`> 0.1σ·\|g−1\|`**（等价于 `mean\|p_dev−p̄\| > 0.1σ`）、对照轮 ≈ 0 作 sanity。**用绝对值故不因 `p_dev` 符号对称而抵消**，与 ③a 分开写、不混算成 KS。**`insufficient_samples`（与 ③b 恰好互补）**：**`replay_p_pre_abs_dev ≤ 0.1σ·\|g−1\|`**（等号归 insufficient）或两轮对齐样本 `<10` → 该轮不计入、重新构造 probe 集重测；③b 的 `>` 与本条 `≤` 覆盖全部取值，**无「不跳过但必失败」空白**（v3.10 用绝对 `0.1σ` 时 `g_a=0.8, mean\|p_dev−p̄\|=0.3σ → dev=0.06σ` 落在 `(0.02σ, 0.1σ)` 必挂，已作废）。**阈值中的 `|g−1|` 取【damped 轮】的 `g`；对照轮 `g=1` 阈值退化为 0，故 insufficient 只对 damped 轮判定，对照轮仅作点质量 sanity 与两轮对齐、不单独判 insufficient**。**不依赖线上缓冲反推**，也不与越界次数挂钩。**扫描集外自洽检查（不计入通过/失败）**：`g_a→1⁻` 时 ③a 的 KS 统计量与 ③b 的 `replay_p_pre_abs_dev` 均趋 0。`Δp_eff ≤ clamp_hi − p̄`、`d_pos ≤3σ`、`clamp_hit_pos≥0` 均为结构性恒真式，**只作 sanity check、不单独构成行为性判据**。本判据只验「单侧极性钳位 + 阻尼项确实改变了 `p_pre` 输出」，**不验随 `g_a` 的单调方向、不验越界次数**（§9.5 #6）。`both`（含 independent / `g_a=1` 两支）在 ①② 中不进 A9/A9b，由 A10 验饱和有界；③a/③b 的对照轮本身是 `both`，属离线跨档比较，与 A9 ② 的分组计数不冲突。**v3.7 / v3.8 / v3.10 判据作废理由见 §0.2** |
| A10 | **【拍板 A】bipolar 只生成 1 个单元**（`unit_role=0`、`opp_unit_index=-1`），净增益恰为 `g_a−1`；**重复计入失效因子 `g_a + 1/g_a − 2` 不得出现**；**Step 8 首次 ε 缩放 + 单一全局轴总投影 Assistant Axis capping + 收尾 ε 投影【后】** `‖ΔH_final‖_F ≤ epsilon[group_resolved]·‖H‖_F`。**全部作用于【合成后的堆叠矩阵 `ΔH_pre ∈ ℝ^{4×2560}`】、共享标量**：`H/A` 同形状（`A` 行 s = **`â_ℓ` 全局 Assistant Axis 单一轴**，per-layer 单位化 `‖â_ℓ‖=1`、层级唯一、与 unit 无关，**≠ 各 unit 的 steer 方向 `v̂_j`**；来源 = `SteeringSpec.assistant_axis[l]`，GGUF key `assistant_axis.<l>`，§9.2 C 抽取、§9.3 `assistant_axis_sha256`），`X = s·ΔH_pre`，`δ = max(⟨X,A⟩_F−τ,0) = max(Σ_s⟨X_s,â_ℓ⟩−τ,0)` 为**沿单一全局轴的层级总投影**（`τ = tau_layer[l]`：CPU 编译期按每层 `group_resolved` 从 `tau_gdn`/`tau_qsa` 填进 `[num_layers]=48` 全索引表、每卡各一份完整全表副本，kernel 用全局 `layer` 直接索引、无 `layer_local` 偏移，不读 group 不分支，§9.5 #7），`Y_s = X_s − δ·ω̃_s·â_ℓ`（**层级 `ω̃_s = omega_tilde_layer[l][s] ≡ (1/U_ℓ)Σ_{j∈layer l} ω̃_{j,s}`、`Σ_s ω̃_s ≡ 1`**，§5.5 Step 5 由 CPU 编译期算好下发、kernel 只读不现算，与 unit 无关），`‖Y‖_F = sqrt(Σ_s‖Y_s‖²)` 为 **4 流总 Frobenius**，`λ = min(1, ε‖H‖_F/‖Y‖_F)`，`Δh_final_s = λ·Y_s`，`ΔH_final` 行 s = `Δh_final_s`。→ `‖ΔH_final‖_F = λ·‖Y‖_F ≤ ε‖H‖_F` **无条件成立**：① **禁止逐流各做 `Projε`**（否则 `≤ 2ε‖H‖_F`，断言破）；② **禁止逐流 cap**（`max(⟨ΣX_s,â_ℓ⟩−τ,0) ≠ Σ max(⟨X_s,â_ℓ⟩−τ,0)`，与 §5.2「capping 作用于合成之后的 `ΔH_pre`」冲突）；③ **禁止把 `ΔH_pre` 写成 `Σ_s Δh_pre_s` 的单向量、也禁止写 `Σ_s Y_s = Y`**（B_uniform 下堆叠 `‖ΔH_pre‖_F=|a|/2` 而单向量和范数 `=|a|`，差 2 倍，`s`/`λ` 会乘错对象）；④ `AxisCap` 仅 B_uniform + `τ≥0` + `‖â_ℓ‖=1` 时非增范数，一般 `ω̃_s` 偏斜时不保证 → **收尾 `λ` 兜底，断言不依赖 capping 非增性 / τ 符号**。**本期不做 per-unit 多轴 capping**；改 per-stream / per-unit 方向集须同版本重推 `A`/`δ`/`Y_s`。**不是缩放前的 `ΔH_pre`**（§5.2 / §5.4.1 Step 7–9）；`p_ℓ` 恒为标量；**§5.4.1 Step 4 用 `p_bar ± 3/inv_sigma` 恒双侧恒有限边界钳输入绝对投影；Step 6 对【所有单元】用 `clamp_lo/hi` 钳目标绝对投影 `p_tgt`（`bit0=1` 单侧 ±INF、`bit0=0` 双侧有限 `p̄∓3σ`，落实 v2.0 directional `p′`），无旁路**；**`clamp_side=both`（`bit0=0`）档 `Δp_eff ∈ [−3σ,3σ]` 恒成立**，全档饱和次数由 `clamp_hit_sat` 统计（§9.5 #6，允许饱和），且 **`clamp_hit_sat = clamp_hit_neg + clamp_hit_pos + clamp_hit_both` 严格成立**（§11）；分组计数 `clamp_hit_neg/pos` 与 `clamp_hit_pos_upper` 不在此混用。两处边界在 `bit0=0` 时数值相同但作用对象不同；不直接钳 `Δh`。**最终注入幅度以 Step 8 缩放+capping+收尾投影后的 `ΔH_final` 为准、直接测量**；`d_neg/d_pos` 是缩放**前**的 Step 6 目标绝对投影偏离量，与 `ΔH_final` 不同量纲 / 不同对象、**无可靠换算关系**；轮级 `epsilon_scale_factor` **归约的是首次缩放比 `s`、不含收尾 `λ`，仅作诊断、不用于任何换算**，**不得用 `d_neg/d_pos` 或轮级 `epsilon_scale_factor` 代替最终幅度断言** |
| A11 | 专家命中率 ≥ 0.96；三项预取指标可复现；预测器延迟进 `ttft_breakdown_ms` |
| A12 | decider 超时 / 标定不达标 → 恒等降级，无阻塞、无异常、回复内容不变 |
| A13 | L2 GDN state fold 与 verify trajectory **bitwise clone**（或按声明容差）；长链 replay 不漂移 |
| A14 | 双卡 `nvidia-smi` 均 >21GiB；Layer Split 生效；KV/state 按 §2.3 分卡；无 NVLink 依赖；Step 6 审计缓冲 ≈2MiB **/ 卡**（两卡 4MiB）**与 Step 8 归约标量 2×`uint32` = 8 B / 卡（两卡 16 B）**均已计入 §2.3 workspace；**【v3.16】Step 8 三张 `[num_layers]=48` 全索引表每卡各一份完整全表副本（`assistant_axis` ≈481KB / 卡 + `omega_tilde_layer` 768 B / 卡 + `tau_layer` 192 B / 卡；两卡合计 ≈962KB + 1920 B ≈ 0.94 MiB）已计入 §2.3 workspace**；**门禁检查**：① 三表形状恒为 `[48]` 全索引、每卡内容与 CPU 侧权威全表逐 bit 一致、已 `replicate_to_devices`（不是紧凑 24 行）；② kernel 用全局 `layer` 直接索引 `[l]`、无 `layer_local` / `first_layer` 偏移，卡1 `layer 47` 索引合法不越界；③ `tau_layer[l] ≥ 0` 且有限（§5.5 Step 5 编译期断言）、`calib.json` 的 `tau_gdn`/`tau_qsa` 存在且有限非负（**τ=0 合法**）；④ `omega_tilde_layer_sha256` 取 CPU 侧权威全表（§10.5 / §11 / §13 风险表 / A17 同口径）；**⑤【v3.17】`U_ℓ=0` 行 / layer 0 行写死**：`omega_tilde_layer` 全 48 行的 `U_ℓ=0` 行固定 uniform `{1/4,…}`、**不是 `0/0` / 不是全零**、全表统一过 `Σ_s≡1` 断言；`assistant_axis` 的 47 个 `l∈[1,47]` 张量齐全、layer 0 行置零且不判缺失 / 豁免 `‖â_ℓ‖=1`，`assistant_axis_sha256` **【v3.18】只哈希 47 张量 + τ + `tau_calib_meta_sha256`**（**与 48 行逐 bit 一致是两个不同用途的检查、各自成立**）；`tau_layer` 空行按 group 照填、无 `0/0`；⑥ **【v3.17】τ 溯源 / 【v3.18】meta 哈希归属**：`tau_gdn` / `tau_qsa` 与 `calib.json` 的 `tau_calib_meta`（`Q_g` 分桶 / `g_a` 三档覆盖 / 样本量 / p99 / `max(0,·)` 结果 / `triggerable`）一致、可由 §9.5 #7 的 `max(0, p99(Q_g))` 复算；**`audit_logs.jsonl` 的 `tau_calib_meta_sha256` 与 `calib.json` 规范化序列化一致、且 `compat.json.assistant_axis_sha256` 的第 4 项输入与之相同**（meta 变更必换轴哈希、必重标）；**`triggerable=false` 只表高分位非正、不是 capping 不触发**（A17 静态检查，§14 P1 交付 / §9.5 #7 / §10.5 / §13） |
| A15 | `enable_thinking=false` / `reasoning_effort=low` 生效；RSV 变化不引起前缀失效 |
| **A16** | **【拍板 B】单 agent 契约**：异构预设切换只在 CPU 侧硬切；`state_epoch` 连续、无 restore、无异常 logits 尖峰；切换后 8 轮 settle 内 steer 恒等 + 系数 ramp；`preset_switch_seq` 可追溯 |
| **A17** | **【§5.4 / §5.4.1 / §5.5.1 / §9.6】执行契约**：`compat.projection_path` 三值枚举与实测 fused read 一致；**`B_uniform` 时 CPU 下发 `write_weight[4]={1/4,…}`、kernel 无 fallback、注入非零**；路径 B 的 `ω_s` 不依赖 read gate、分母 `/(1+δ)`（§5.2 路径 B / §5.4.1 Step 3，`Σ_s ω_s≡1`）；**§5.5 Step 5 写死每 unit `Σ_s ω̃_{unit,s} ≡ 1` 且 `ω̃_{unit,s} ≥ 0`，CPU 编译期按 `layer` 分组算好 `omega_tilde_layer[l][4] ≡ (1/U_ℓ)Σ_{j∈layer l} ω̃_{j,s}` 写 COLD 期固定 GPU 地址并断言 `Σ_s ω̃_s ≡ 1`；编译期拦截 `Σ≠1` / 负值 / 全零**；**静态检查 kernel §5.4.1 Step 8【只读 `omega_tilde_layer[l][s]`、不遍历 `U_ℓ` 个 unit 求平均、不现算】**（本期二选一选定的 CPU 下发分支，禁止两边各写一遍）；**Step 8 capping 的三个来源量静态检查**：`SteeringSpec.assistant_axis` 指向 COLD 期固定 GPU 表（GGUF key `assistant_axis.<l>`，per-layer、‖â_ℓ‖=1，loader 校验单位化 / 维度）、`SteeringSpec.omega_tilde_layer` 指向 `[num_layers][4]` 固定表、`SteeringSpec.tau_layer` 指向 `[num_layers]` 固定地址表（CPU 编译期按**每层** `group_resolved` 从 `tau_gdn`/`tau_qsa` 填好、kernel 用 `apply()` 的 `layer` 索引、不读 group 不分支）；**三张表（含 `tau_layer`）均为 `[num_layers]=48` 全索引、随 `replicate_to_devices` 每卡各一份完整全表副本（不是紧凑 24 行）；静态检查 kernel 用全局 `layer` 直接索引 `[l]`、无 `layer_local` / `first_layer` 偏移，卡1 `layer 47` 索引合法不越界（选项 ② 已作废）**；**`τ≥0` 编译期断言单列**：§5.5 Step 5 对每层断言 `tau_layer[l] ≥ 0` 且有限（非 NaN/±INF），不满足拒绝加载并降级恒等，静态检查该断言存在；**`compat.json.assistant_axis_sha256` 存在且与 â_ℓ 张量 + `tau_gdn`/`tau_qsa` + **`tau_calib_meta_sha256`** 匹配（哈希定义见 §9.3 / §10.5），不匹配拒绝加载并降级恒等**（§9.3）；**审计追溯静态检查**：`audit_logs.jsonl` 行含 `assistant_axis_sha256` / `tau_gdn` / `tau_qsa` / `omega_tilde_layer_sha256` / **`tau_calib_meta_sha256`** **五项**（§10.5 / §11；**v3.18 把 τ 标定元信息版本列为独立字段名**）；**【v3.17】τ 溯源静态检查**：`calib.json` 存在 `tau_calib_meta`（`Q_g` 按 `group_resolved` 分 GDN/QSA 两桶 / `g_a` 三档 `>1`·`=1`·`<1` 覆盖 / 样本量 / 默认 p99 / `max(0,·)` 结果 / `p99≤0 → τ=0` 的 `triggerable=false` 标记 / **`tau_calib_meta_sha256`**），`tau_gdn` / `tau_qsa` **可由离线 `q` 样本按该 meta 复算**且与 `tau_layer[l]` 填充一致、**`τ=0` 合法不当缺值**；**`triggerable=false` 语义按 §9.5 #7（仅表高分位非正、线上正 q 仍触发，不是 capping 不触发）静态检查不被读成运行时开关**；**【v3.18】`audit_logs.jsonl` 的 `tau_calib_meta_sha256` 与 `calib.json` 规范化序列化一致，且 `compat.json.assistant_axis_sha256` 的第 4 项输入与之相同**——meta 变更必换轴哈希、必重标（§9.3 / §9.5 #7 / §9.1 / §10.5 / §14 P1）；**【v3.17】空行 / layer 0 静态检查**：§5.5 Step 5 对全 48 行统一断言 `Σ_s ω̃_s≡1` / `ω̃_s≥0` / 非全零，`U_ℓ=0` 行固定填 uniform `{1/4,…}`、**无 `0/0`、无需空行豁免分支**；`assistant_axis` loader 缺失 / 单位化校验**只覆盖 `l∈[1,47]` 47 个张量**、layer 0 置零不判缺失，`assistant_axis_sha256` 哈希对象不含 layer 0 零行，与 A14 的 48 行逐 bit 一致各为独立检查（§5.5 / §2.3 / A14）；**§5.4.0 按 `unit_role` 分支的编译期断言集每轮通过**；**derived 单元 `g_raw` 为 `quiet_NaN()` 且审计序列化为 `null`，不得为 0 / 1.0**；**Step 5/6 对所有单元执行目标侧钳位，且【直接调用 §5.5.1 `compose_step()`，U_ℓ 个 unit 各调一次】（静态检查该调用点存在、无内联 `Δp`/`clamp()` 分叉公式；A19 ②），只读 §5.5 Step 3 按每 unit 下发的 `clamp_lo_j/hi_j` 两个 float（`compose_step()` 7 参不变、实参取自 `InjectUnit[j]`）；kernel 不读取 `bit0`、不判断 `g_a`、不重算边界、不读 `g_raw`**（`compose_step()` 的 `g` 入参是折算后增益，非 `g_raw`）；`max_audit_gen_tokens` 在 COLD 期定死、**每卡各一份**、溢出不静默截断；**Step 6 缓冲 float 存 `p_pre_j`（非 `p_tgt`）、不存 `p_dev_j`，`p_tgt` 由 CPU post-write 用 `clamp_step()` 重算（不调 `compose_step()`、不反推 `p_dev`、`g=1` 不除零）；kernel 内钳位不得省略（A9 ①）**；**§5.5.1 编译前提静态检查**：单一 header、禁 `-ffast-math` / `--use_fast_math`、含 `-ffp-contract=off` / `-fmad=false`、host 含 `-fno-finite-math-only`、`clamp()` 纯 IEEE 比较不含 libm、±INF + `g=1` 边界样本 host-device 四输出逐 bit 对拍（由 `steer_scalar_cuda_test` 承载，同 harness 执行 A19 ② 的 `compose_step()` 单元对拍）；**Step 8 堆叠矩阵操作**：`ΔH_pre/H/A/X/Y/ΔH_final ∈ ℝ^{4×2560}`（`A` 行 s = `â_ℓ`，≠ `v̂_j`），首次 `s(l,t)` / 单一全局轴总投影 `δ` / 收尾 `λ` 均为**层级共享标量**，`‖Y‖_F = sqrt(Σ_s‖Y_s‖²)` 为 4 流总 Frobenius，**禁止逐流各做 `Projε`、禁止逐流 cap、禁止把 `ΔH_pre` 写成单向量求和**；**首次缩放比 `s(l,t)` 必须有 2 个固定地址标量的 `atomicMin`（必做）/ `atomicAdd`（仅 `s<1`，条件）归约（每卡一份），CPU 每轮 `set_spec` 重置、`t4` 读回两卡并按 `min` / 求和合并（禁止只读单卡）**——静态检查归约存在、每轮被重置、**只计首次 `s` 不含收尾 `λ`**、且**未写入 8B per-token 缓冲、缓冲不扩 12B**；**§9.6 回放器 `replay_p_pre.jsonl` 必须逐行 17 字段落盘、两轮按 `(unit_key, token_idx)` 对齐、单 unit 单层（`unit_role=0`）、两轮 `clamp_lo/hi` 各按 `g_a` 重算、`g` 与 `g_a` 逐 bit 相等、链接 §5.5.1 `compose_step()`/`clamp_step()`、审计 `replay_ref` 指向该文件（A19）** |
| **A18** | **【§10.2 / §9.3】系数与加载闭环**：标准端点出现 `alpha_norm`/`g_raw`/`coeff_override` → 400；`coeff_source` 线上恒 `"decider"`；`debug_mode=false` 时 `/v1/debug/steer` 返回 404；**debug 端点的 `coeff_override.kappa` 默认 1.0，`steer_ack.kappa` 回显该值**；debug 样本不进 A1；**`layer_group` 由 §5.5 Step 0 覆写、照常处理不丢弃、审计留痕**；**`pairs.json.layer_group` 声明变更不换 `dir_registry_sha256`、不触发重标、不拒绝加载 steer、不降级恒等**（只留 `pair_declared_group` 审计对照）；**`k_add` 变更同样不换哈希 / 不重标 / 不拒绝加载 / 不降级恒等**，只触发全量重放；`dir_registry_sha256` 只含 `id→index + mode`，loader 忽略历史 `pairs.json.k_add` 键、运行时取 `preset.k_add`（进哈希的值 ≠ 实际用值 的错位已消除）；同 pair 的 A/B 单元 `layer` 一致由编译期校验 |
| **A19** | **【§5.5.1 / §9.6 / §12 A9b】离线标量回放器契约（v3.15 修订）**：`steer_replay` 为独立 CLI，**未注册 HTTP 端点、未进常驻 session、未加载引擎权重、未跑 forward、未读写 GDN/QSA state**（源码/进程树可验，与 §1.2 / §3 不冲突）；**链接 §5.5.1 的 `clamp_step()`（3 参）/ `compose_step()`（7 参）两个 `__host__ __device__` 纯标量函数**（kernel / 线上 post-write / 回放器**编译同一份源码**）。**A19 验**：① **`clamp_step()` 在 kernel（经 `compose_step()` 间接）/ 线上 post-write / 回放器（经 `compose_step()` 间接）三处同输入逐 bit 一致**（**「三处」是【调用点】数量；【编译产物】只有 device / host 两路——post-write 与回放器共用同一 host 产物，故 ① 等价于 device↔host 两路对拍，与 ④「两个编译产物」数量一致**）；② **静态检查** kernel §5.4.1 Step 5/6 的 `compose_step()` 调用点存在、无内联分叉公式，并由**独立 CUDA 单测 harness `steer_scalar_cuda_test`** 用**同一份冻结 `p_dev` 样本 + 同一组 7 个入参**把 `compose_step()` 的 **device / host 两个编译产物做函数级单元对拍**，验 `p_pre`/`p_tgt`/`Δp_eff`/`hit_lo`/`hit_hi` 全五输出逐 bit 一致（含 ±INF / `g=1` 边界样本）；③ **回放 `hit_lo/hit_hi` 与线上缓冲 `2×bool` 同口径**；④ **编译前提静态检查**：编译命令不含 `-ffast-math` / `--use_fast_math`、含 `-ffp-contract=off` / `-fmad=false`、**host 含 `-fno-finite-math-only`（device 侧无同名 flag，只查 `--use_fast_math` 缺席）**、单一 header 无 host/device 分叉、`clamp()` 纯 IEEE 比较不含 `std::fmin/fmax` / `fminf/fmaxf` fast 变体，±INF + `g=1` 边界样本 host-device 四输出逐 bit 对拍（与 ② 同 harness）。**A19 ①②④ 都是「同一份入参喂给不同编译产物」的函数级对拍，不是『线上 forward 链路 vs 回放链路』的端到端比对**：kernel 线上 `p_dev_j` 来自真实 forward Step 4、回放器 `p_dev` 来自 `probe_dump` 冻结快照，**两条链路不是同一份数据，端到端逐 bit 比较必挂**；对拍 harness `steer_scalar_cuda_test` 列入 §14 P2 交付清单（不加载引擎权重、不跑 forward）。**不再写「同一输入 `(p_dev,…,g)` 下线上与回放逐 bit 一致」**，也不写「链接 `SteerCompiler` Step 0–6」；`probe_set.json` 单 unit 单层、**`unit_role` 必须为 0（primary），回放器入口校验，选 derived 直接 fail-fast**、两轮仅切 `g_raw`、同 `α_abs`/`κ`、**扫描集按实际 `g_a ∈ (0, 0.8]` 校验（`g_raw ≤ 1−0.2/κ`）**、**严格 `κ > a9b_kappa_min: 0.2`（排除 `κ=0.2` 单点）或标 `negative_gain: true`（`a9b_kappa_min := 0`、`g_raw` 下界仍按 `1−1/κ`）、区间非空 + 有效扫描点数 ≥2，否则 fail-fast**；`probe_activations.jsonl` 由 **P1 标定期 `probe_dump`** 跑一次离线 forward 把 `p_ℓ` 投影 D2H 成 float 冻结、两轮共用、**不含 `clamp_lo/hi`**；**两轮边界各按本轮 `g_a` 由 §5.5 Step 3 重算**（control→`both` / damped→`pos_finite`），`hit_lo/hit_hi` 与线上同档一致；`replay_p_pre.jsonl` **逐行 17 字段** `(unit_key, layer, dir_slot, unit_role, token_idx, g_tag, g, g_a, alpha_abs, p_dev, p_bar, clamp_lo, clamp_hi, p_pre, p_tgt, hit_lo, hit_hi)`、两轮对齐、按 `unit_key` 分组（禁止全轮展平）、与 §9.1 / §9.6 字段契约一致、**`g` 与 `g_a` 恒等且 A19 校验逐 bit 相等**（仅 primary，见上）；`audit_logs.jsonl` 记 `replay_ref`（路径 + sha256）、**线上不产 `replay_p_pre_abs_dev`**；线上 Step 6 缓冲不参与 A9b；③a **exact / tie-corrected 双边 KS `p<0.01`**（对照轮常数序列大量 ties，禁渐近 p 值；**③a 非幅度判据**）、③b **`replay_p_pre_abs_dev > 0.1σ·\|g−1\|`**、insufficient **`≤ 0.1σ·\|g−1\|`**（恰互补；阈值取 damped 轮的 `g`，对照轮不单独判 insufficient）；全部样本不进 A1 / TTFT 稳态 |

**已知且必须写进报告的限制**

- GDN backend 不支持 batch-invariant，cache 命中改变 prefill batch 大小后 logits 不保证逐位一致；「与基线一致」口径是**同形状重放**，跨形状一律 score-level，不做 token diff。
- 本期单 agent（§0.1 拍板 B）：不同预设的 steer 痕迹会串进同一份引擎 state，不提供 per-agent 引擎级隔离。
- **`pos_finite` 档（`g_a<1`）的行为性硬判据只有 A9b ③a（两轮 `p_pre` 双边 KS）/ ③b（`replay_p_pre_abs_dev` 散布幅度）**，均**不依赖越界次数、不预设随 `g_a` 的单调方向**：`d_pos ≤3σ`、`clamp_hit_pos≥0`、`Δp_eff≤clamp_hi−p̄` 均为结构性恒真、只作 sanity check；越界次数由 `α_abs` 与 `p_dev` 反弹共同驱动、符号随 `p_dev−p̄` 翻转，**不是 `g_a` 的单调函数**（§9.5 #6，单调性自变量取 `1/g_a` 仍待标定）；**③b 承载幅度敏感性**（`replay_p_pre_abs_dev > 0.1σ·|g−1|`）。该档**负侧不设防**（`clamp_lo=−INF`），`d_neg` 允许无界。**v3.7 的 KS 比 `p_tgt` 越界子集分布、v3.8 的 ③a 比 `clamp_hit_pos_upper` 越界次数，均已作废**（前者两轮越界后同为常数 `p̄+3σ` KS 恒 0；后者工作点对照轮恒 0 → 恒 `insufficient_samples`，且方向随 `p_dev` 翻转）。
- **③a 不是幅度判据（报告口径）**：对照轮是点质量，KS 统计量下限约 `0.5`；只要阻尼轮非退化，exact / tie-corrected 双边 `p<0.01` 几乎恒显著。故 A9b ③a 实质只验「gain 项没丢 / 阻尼轮未退化成点质量」，**幅度敏感性全在 ③b（`replay_p_pre_abs_dev > 0.1σ·|g−1|`）**；报告不得把 ③a 描述成随 `g_a` 的幅度或显著性判据。

- **`d_neg/d_pos` 是 Step 6 目标绝对投影、Step 8 首次缩放 / capping / 收尾投影前**的偏离量，与最终 `ΔH_final` 不同量纲 / 不同对象、**无可靠换算关系**；**轮级 `epsilon_scale_factor` 归约的是【首次缩放比 `s`】、不含收尾 `λ`，仅作诊断、不代表最终总缩放比**（其自身由 Step 8 GPU 归约、**`t4` 读回两卡合并**）；A10 以直接测得的 `ΔH_final`（含收尾 `Projε`）为准。
- **A9b ③a/③b 只在 §9.6 离线回放器输出上可验**：线上 Step 6 缓冲（固定 GPU 地址、下轮覆盖）与轮级审计标量均不提供逐 token `p_pre` 序列；常驻 session 下两轮 `p_dev` 一致由**冻结激活快照**构造保证，不依赖引擎 state 回滚（§1.2 / §3 边界澄清）。扫描集按**实际 `g_a ∈ (0, 0.8]`**（`g_raw ≤ 1−0.2/κ`）之外的 `g_a→1⁻` 退化区不计入通过/失败；③a 用 exact / tie-corrected 双边 p 值（对照轮常数序列大量 ties）。
- P0 的 `--control-vector-layer-range 4 44` 与 `--cvec-mode project` 是占位值，P0 数字不得当生产基线。

---

## 13. 风险与降级

| 风险 | 缓解 |
|---|---|
| **`U_ℓ=0` 行 `0/0` / 全零被 A17 拦截 / layer 0 被 loader 判缺失 → 拒绝加载并降级恒等（P2 加载假失败）** | **处置 1**：§5.5 Step 5 写死 `U_ℓ=0` 行（含 layer 0）`omega_tilde_layer` 填 uniform `{1/4,…}`、不是 `0/0` / 不是全零，全 48 行统一过 `Σ_s≡1` 断言、A17 无需空行豁免；`tau_layer` 按 group 填、无 `0/0`；`assistant_axis` 仅 47 个 `l∈[1,47]` 张量、layer 0 置零、loader 豁免、不进哈希；A14 门禁 ⑤ + A17 静态检查（§5.4 / §2.3 / §5.5 / §9.3 / §10.5） |
| **反向注入组 `p99(Q_g)<0` → 负 τ → §5.5 Step 5 / loader 拒绝加载并降级恒等（标定结果自己把 steer 关掉）** | **处置 2**：`tau_g = max(0, p99(Q_g))`；`p99≤0 → τ=0` 并在 `tau_calib_meta` 标 `triggerable=false`——**【v3.18】该标记仅表「标定样本高分位非正」，不是「capping 不触发」**：τ=0 时 `δ=max(s·q,0)` 对任何 `q>0` 仍触发（尾部正 q 不保证为空），线上触发率 = `P(q>0)` 与离线相等，capping 变为对全部正 q 全量抑制、**改变注入幅度**（A10 收尾 `λ` 只兜范数上界）；kernel 无 `triggerable` 开关、运行时 δ 照算；`τ=0` 合法通过 `τ≥0 且有限` 断言、不降级恒等。真要「该组不触发」须加 per-group 开关、与「kernel 不分支」冲突，**本版不做、须同版本重推**；τ 溯源静态检查 + meta 哈希覆盖（§9.5 #7 / §10.5 / A14 / A17） |
| **卡1 Step 8 读表越界：三表按紧凑 24 行分配却用全局 `layer`（24..47）索引 `[l]`** | 处置 1 选 ①：三表恒为 `[num_layers]=48` 全索引、每卡各一份完整全表副本，kernel 用全局 `layer` 直接索引 `[l]`、**禁止 `layer_local = layer − first_layer`、不引入 `first_layer` 字段、不改 `apply()` 签名**；A14 门禁验「卡1 `layer 47` 索引合法」+ A17 静态检查形状与无偏移（§5.4 / §2.3 / §5.5 loader） |
| **`tau_layer[l]` 负值 / NaN / ±INF 下发，capping 恒等式失真** | §5.5 Step 5 对每层断言 `tau_layer[l] ≥ 0` 且有限、loader 段校验 `calib.json` 的 `tau_gdn`/`tau_qsa` 存在且有限非负，不满足拒绝加载 steer 并降级恒等；A17 静态检查**单列**该断言（§9.5 #7 / §10.5 / A14） |
| **三表未 `replicate_to_devices`（只在卡0 有）或每卡内容与 CPU 权威全表不一致** | `replicate_to_devices` 每卡各放一份 `[48]` 全索引完整全表副本、与 CPU 侧权威全表逐 bit 一致；A14 门禁检查「已 replicate + 逐 bit 一致」、A17 静态检查；`omega_tilde_layer_sha256` 取 CPU 权威全表用于审计追溯（§2.3 / §5.5 / §10.5 / §11） |
| 魔改 2080Ti 无 ECC，位翻转污染 logit lens / probe 标定 | 只走店保；3DMark + 甜甜圈通过率 ≥98%、<75℃ 再确认；定期重跑标定 |
| 256GB pin 过量触发 cgroup / OOM | `--ram-headroom-mib 2048`、`swapoff -a`、放开 cgroup 限额；启动期 ledger 打印每项分配（§2.2 统一 GB） |
| `--ple-io ram` 主进程常驻 110GB+ | 256GB 余量 ≥108GB；监控 RSS 而非只看可用内存 |
| sticky `steer` 字段被沿用 | §10.0：唯一外部字段、每轮无条件 `set_enabled`、省略即 400、`steer_ack` 回显；上游字段不暴露 |
| 客户端越权传系数 / 配对元数据 / 错分组 | §10.2 标准端点 400；`layer_group` 由 §5.5 Step 0 覆写、照常处理并双向审计；§10.2.1 独立 debug 端点且 `debug_mode` 默认关闭；A18 |
| **`pairs.json` 声明组与实际注入层组不一致** | 声明仅离线扫描建议、不参与运行时判定；`calib.json` 按层存标定量故换组合法；**不进 `dir_registry_sha256`、不触发重标、不拒绝加载**；审计记 `pair_declared_group` vs `group_resolved`；同 pair A/B 同层由 §5.5 Step 3 编译期校验，天然同组 |
| **改一句扫描注释 / 改一个手感参数导致 P2 加载假失败** | `dir_registry_sha256` **只含 `id→index + mode`**（不含 `layer_group` 声明、不含 `k_add`）；§9.3 明列两者「不触发重标 / 不换哈希 / 不拒绝加载」，`k_add` 只触发全量重放；A18 验收 |
| **A9b ③a/③b 无数据 / 不可归因 / 混合分布 / 阈值必挂 / 两套范数混用破断言** | **§9.6 离线标量回放器**：独立 CLI、不进 session、不碰引擎 state；快照由 P1 `probe_dump` 产出；**kernel Step 5/6 直接调 §5.5.1 `compose_step()`**（A19 ② 调用点静态检查），回放器调同一函数；A19 ② 的逐 bit 对拍由 `steer_scalar_cuda_test` 用同一份冻结样本在函数级完成、**不是线上 forward 链路 vs 回放链路的端到端比对**；线上 post-write 只调 `clamp_step()`、不反推 `p_dev`、两轮边界各按 `g_a` 重算；`replay_p_pre.jsonl` **逐行 17 字段** + `replay_ref`；**按 `unit_key` 分组、单 unit 单层**；**③b `> 0.1σ·\|g−1\|` 与 insufficient `≤` 恰互补**；扫描集按实际 `g_a ≤ 0.8`（`g_raw ≤ 1−0.2/κ`、严格 `κ > a9b_kappa_min`、扫描点数 ≥2）；③a 用 exact / tie-corrected p 值、**非幅度判据**；A19 验收。**A10 用堆叠矩阵 `ΔH_pre/H/A/X/Y/ΔH_final ∈ ℝ^{4×2560}`（`A` 行 s = 全局轴 `â_ℓ`，≠ `v̂_j`；`ω̃_s` 为层级 gate）+ 共享 `s`/`δ`/`λ`（`‖Y‖_F` 为 4 流总 Frobenius），禁止逐流 `Projε` / 逐流 cap / 单向量求和**。线上 Step 6 缓冲不参与 A9b、线上不产 `replay_p_pre_abs_dev`（§9.6 / §10.5 / §11 / A17） |
| **A9 在 `g_a<1` 档被误用 `d_neg` / A9b 判据空判** | `clamp_side` 派生分组；A9 ② 限定 `g_a>1` 扫描集，A9b ①② 用 `d_pos`/`clamp_hit_pos` 判 `pos_finite`；**③a/③b 改比钳位前 `p_pre`（双边 KS / 散布幅度），不依赖越界次数、不预设方向**——v3.7 的 KS 比 `p_tgt` 越界子集（恒 0）与 v3.8 的 ③a 比 `clamp_hit_pos_upper`（工作点恒 `insufficient_samples`）均作废（§0.2 / §12） |
| **钳位命中计数跨语境污染 / 三套计数对不上** | `clamp_hit_neg/pos` 严格分组、其他档恒 0 不累加；A10 单用 `clamp_hit_sat`；**恒等式 `sat = neg + pos + both` 与 `pos_upper = pos + both 档 hit_hi` 在 §11 校验**；`clamp_hit_pos_upper` **v3.9 起退为纯诊断、不作 A9b 判据**（§11） |
| **`flags.bit0` 被 kernel 误读成死分支** | §5.4 / §5.4.1 / A17：bit0 仅审计/断言（**物理上在 `InjectUnit` 输入里、kernel 不读取该位**），Step 6 只读 `clamp_lo/hi` 两个 float；静态检查扫对 bit0 的读取而非字面 |
| **审计缓冲溢出造成验收假结论** | `max_audit_gen_tokens` COLD 期定死；溢出置 `audit_truncated=true` + `audit_overflow_tokens`，**该轮不进 A9/A9b / A1 样本**，不静默截断；写入开销已并入 §4.1 既有 `<0.5ms` 行 |
| **`d_neg/d_pos` 被当成最终注入幅度 / `epsilon_scale_factor` 被当成换算系数 / 只读单卡** | 明确为 Step 6 目标绝对投影偏离量，与 `ΔH_final` 不同量纲 / 不同对象、**无可靠换算关系**（已删未定义换算式）；**轮级 `epsilon_scale_factor` 仅作诊断**；其数据源 = **Step 8 GPU `atomicMin`（必做）/ `atomicAdd`（仅 `s<1`）归约到 2 个固定地址标量、`t4` CPU 读回【两卡 `min` / 求和合并，禁止只读单卡】**，行级聚合、**不进 8B per-token 缓冲、不扩 12B**，A17 静态检查归约存在且每轮重置；A10 直接测 `Δh_final_s = λ·Y_s`、`ΔH_final` 行 s = `Δh_final_s`（**堆叠矩阵 + 收尾 `λ`，`λ‖Y‖_F ≤ ε‖H‖_F` 无条件成立**） |
| **向量与变体不兼容** | `experimental-speed-projection`（**构建特性/包**，§10.4）自带模型适用性校验，其 installer 对 **Swift 1.5 / Coder 变体**（Flash-Next 的社区裁减/蒸馏变体）拒绝启用；本方案 `cx-o-vectors.gguf` 同样绑定原始 checkpoint 的 activations，换变体须重抽向量 + 重标，`compat.revision` 二次校验 |
| GDN 状态跨轮漂移 | L0 不做跨轮基线；L2 用 raw-input verbatim replay，禁止另起不同数值路径 |
| 1U/双卡散热与 500W 峰值 | 1000W 白金电源；涡轮/导风罩；锁功耗 170–200W |
| 驱动自动升级破坏 Turing 兼容窗口 | 锁 580 分支；禁 unattended-upgrades |
| L1 双路 decode 挤占近满载显存 | L1 不进 60ms 路径，仅离线/低负载窗口；P4 实测后另立预算 |
| **fused read 未暴露逐元素 read gate** | §5.4.1 P1 必验 → `projection_path` 降为 `B_write_weight` / `B_uniform`；后者 CPU 直接填 uniform `write_weight`，kernel 不 fallback（§9.3 / A17） |

---

## 14. 实施路线

| 阶段 | 交付 | 门禁 |
|---|---|---|
| **P0 基线** | 全 RAM 常驻启动契约；双卡 Layer Split；`--ple-io ram`；UD-Q4_K_XL 加载；P0 字段契约 + `steer_ack`；测裸 TTFT / 专家命中率 | A2 / A4 / A5(字段) / A6 / A14 |
| **P1 延迟** | 常驻 session；增量并 decode 路径；两套 graph；TTFT 分解；**§9.4 GDN/QSA 双组标定**；**§5.4.1 fused read 必验 + `projection_path` 三值定稿**；**【v3.17】§9.5 #7 τ 标定输入链：P1 标定期离线调一次 `SteerCompiler`（不进线上请求、不调 `set_spec()`、不写回 GPU）产出 `InjectUnit[]` + `omega_tilde_layer[48][4]`，配合方向表 / `â_ℓ` / `p_dev` 按 §5.2 Step 4–7 算 `q_ℓ`，按 `group_resolved` 分 GDN/QSA 两桶、`g_a` 三档全覆盖，`tau_g = max(0, p99(Q_g))` 写 `calib.json` 的 `tau_gdn` / `tau_qsa` + `tau_calib_meta`，并算 **`tau_calib_meta_sha256`** 写 `compat.json` / `audit_logs.jsonl`（进 `assistant_axis_sha256` 第 4 项输入，只算不写回）** | A1 / A3 / A15 / A10(标量) / **A17（含 τ 溯源 + `tau_calib_meta_sha256` 哈希归属静态检查）** / **A14（含三表账本 / 空行 layer 0 门禁 / meta 哈希归属）** |
| **P2 注入** | `IdRegistry` + `SteerCompiler` + `SteerTable`；**`direction.<slot>.<l>` loader（v̂_j）+ `assistant_axis.<l>` loader（â_ℓ，独立 key / 不占 slot / per-layer 单位化校验 / `replicate_to_devices`）**；**§5.5 Step 3 唯一决策点 + Step 6 只读 `clamp_lo/hi`（kernel 不读取 `bit0`）**；**§5.5 Step 5 写死每 unit `Σ_s ω̃_{unit,s} ≡ 1`、CPU 编译期按 layer 算好 `omega_tilde_layer[l][4] ≡ (1/U_ℓ)Σ_{j∈layer l} ω̃_{j,s}` 下发、`ω̃ ≥ 0`（kernel 只读不现算）**；**`SteeringSpec` 三张 Step 8 表下发（均为 `[num_layers]=48` 全索引、随 `replicate_to_devices` 每卡各一份完整全表副本，kernel 用全局 `layer` 直接索引 `[l]`、无 `layer_local` 偏移，卡1 `layer 47` 不越界；**【v3.17】`U_ℓ=0` 行 / layer 0 行写死：omega uniform `{1/4,…}`、tau 按 group 填、assistant_axis layer 0 置零不读不进哈希、loader 豁免**，§5.5 Step 5）：`assistant_axis`（COLD 固定 GPU 表、内容定死）/ `omega_tilde_layer`（COLD 固定 GPU 地址、内容每轮覆写）/ `tau_layer`（`[num_layers]` 固定地址表，CPU 按每层 group 填好、kernel 按 `layer` 索引，§9.5 #7）**；**`compat.assistant_axis_sha256`（**【v3.18】â_ℓ 张量 + τ 标定表 + `tau_calib_meta_sha256` 第 4 项输入**）与 §9.3 全量重标触发**；**审计追溯（§10.5 / §11 / A17）：`audit_logs.jsonl` 行含 `assistant_axis_sha256` / `tau_gdn` / `tau_qsa` / `omega_tilde_layer_sha256` / **`tau_calib_meta_sha256`**（**【v3.18】五项**）**；**§5.5 Step 5 单列 `tau_layer[l] ≥ 0` 且有限的编译期断言、不满足拒绝加载降级恒等**；**A9 / A9b ①② 按 `clamp_side` 分组 + `sat = neg+pos+both` 恒等式 + ③a/③b 比钳位前 `p_pre`（exact / tie-corrected 双边 KS【非幅度判据】/ `replay_p_pre_abs_dev`，§9.6 回放器两轮、按 `unit_key` 分组、③b 与 insufficient 阈值同为 `0.1σ·\|g−1\|`、不依赖越界次数）；**严格 `κ > a9b_kappa_min` + 扫描点数 ≥2，probe_set.unit_role=0****；**§5.4.0 按 `unit_role` 分支断言 + NaN 哨兵**；**Step 6 固定地址审计缓冲（`max_audit_gen_tokens`、每卡一份、float 存 `p_pre_j`、不存 `p_dev_j`、`p_tgt` 由 `clamp_step()` post-write 重算、溢出不静默截断）**；**Step 8 归约链路（2 个固定地址标量、`atomicMin` 必做 + `atomicAdd` 条件、CPU 每轮重置、`t4` 读回两卡合并，仅首次 `s`）**；**§5.5.1 `clamp_step()`（3 参）/ `compose_step()`（7 参）纯标量核（**kernel Step 5/6 直接调 `compose_step()`**、post-write 调 `clamp_step()`、回放器调 `compose_step()`，同一份源码 + §5.5.1 编译前提）；**独立 CUDA 单测 harness `steer_scalar_cuda_test`**（A19 ①②④ 的 host-device 函数级单元对拍 / ±INF 边界对拍，不加载引擎权重、不跑 forward）**；**§9.6 离线标量回放器 `steer_replay` + `probe_set.json` / `probe_activations.jsonl`（P1 `probe_dump` 产出）/ `replay_p_pre.jsonl`（17 字段，A9b 唯一数据源，A19 验收）**；**Step 8 堆叠矩阵 `ΔH_pre/H/A/X/Y/ΔH_final ∈ ℝ^{4×2560}`（`A` 行 s = `â_ℓ`、ω̃_s 为 CPU 下发的层级 gate）+ 共享 `s`/`δ`/`λ`（禁止逐流 `Projε` / 逐流 cap / 单向量求和）**；**`k_add` 纯 preset 参数、不进哈希**；系数服务端闭环 + 单一设备开关；graph-safe |
| **P3 预测** | 双预取器接 doorbell；层间预测器输入契约；三项命中率指标；`STRATA_PREFETCH*` A/B | A11 |
| **P4 一致性** | `shadow_coeff` / `shadow_decode` 分名；L1 离线窗口实测；L2 raw-record bitwise clone；灰度 / canary / 回滚 | A12 / A13 / A16 |
| **P5 闭环** | 闲时校准 LLM → `preset_patch` → 离线回放 → **`auto_authorize`（§10.1 agent 级）双模式** | **§12 门禁全绿后开启** |

**P0 开工前唯一必验项**：让卖家远程跑一次 `strata --serve ... --enforce-eager` 级别加载并出得来 token，确认 sm_75 上 QSA indexer / GDN Triton kernel 与 cvec-hooks 构建可用。跑不通整套不成立。

---

## 附录 A：版本对照速查

| 维度 | v3.8 | v3.9 | v3.10 | v3.11 | v3.12 | v3.13 | v3.14 | v3.15 | v3.16 | v3.17 | **v3.18** |
|---|---|---|---|---|---|---|---|---|---|---|---|
| QSA 索引 | 全篇统一 + 双组扫描 | 同 | 同 | 同 | 同 | 同 | 同 | 同 | 同 | 同 | 同 |
| 注入量纲 | `Δh_pre`/`Δh_final` 分名 | `Δh_final = AxisCap(s·Δh_pre)` | `Δh_final = Projε(AxisCap(…))`（逐流） | `Δh_final = λ·AxisCap_total(s·Σ_s Δh_pre_s)`（**单向量与堆叠混用**） | `ΔH_pre/H/V/X/Y` 堆叠但 `V`/`ω̃_s` 多 unit 无定义 | `ΔH_pre/H/A/X/Y/ΔH_final ∈ ℝ^{4×2560}`（`A` 行 s = 全局轴 `â`、层级 `ω̃_s`）+ 共享 `s`/`δ`/`λ` | 同 v3.13，且 `â_ℓ`/`τ`/层级 `ω̃_s` 补齐来源 | 同（三表补齐每卡一份；逐 unit 下标补全） | 同 v3.15（三表 `[48]` 全索引、全局 `layer` 直接索引） | 同 v3.16（三表 `[48]` 全索引、全局 `layer` 直接索引；空行 / layer 0 行写死） | 同 v3.17（三表 `[48]` 全索引、空行 / layer 0 行写死） |
| clamp 语义 | `sat = neg+pos+both` 恒等式 | Step 6 缓冲 float 改存 `p_pre` | kernel / post-write 两份 `p_tgt` 恒等 | §5.5.1 `scalar_step()` 抽出、两轮边界各按 `g_a` 重算 | §5.5.1 拆 `clamp_step()`/`compose_step()`，但 kernel 仍内联、A19 空判 | kernel Step 5/6 真调 `compose_step()`（三处共用同一份源码）+ §5.5.1 编译前提 | 同 v3.13；`compose_step()` 在 `U_ℓ` 个 unit 循环里各调一次；A19 ② 收回为函数级单元对拍 | 同 v3.14；实参取自 `InjectUnit[j]`、7 参不变；A19 ① 明确「三处调用点 / 两路编译产物」 | 同 v3.15（`compose_step()` 7 参不变，实参取自 `InjectUnit[j]`） | 同 v3.16（`compose_step()` 7 参不变） | 同 v3.17（`compose_step()` 7 参不变） |
| `g_a=1` / `k_add` | `k_add` 纯 preset 只重放 | 同 | 同 | 同 | 同 | 同 | 同 | 同 | 同 | 同 | 同 |
| A9 / A9b | ③ KS 作废 → 比越界次数 | ③ 重写比 `p_pre` 双边 KS | §9.6 回放器 + `replay_p_pre.jsonl` + 按 `unit_key` 分组 + A19 | ③b 相对阈值 / exact KS p / `g_raw ≤ 1−0.2/κ` / 字段改名 | κ 下界 `a9b_kappa_min: 0.2` + 区间非空 fail-fast；③a 明确非幅度判据；17 字段契约对齐 | 严格 `κ > a9b_kappa_min`（排除等号单点）+ 扫描点数 ≥2；`g` 与 `g_a` 恒等自校验；`negative_gain` 明确 `a9b_kappa_min := 0` | `g`/`g_a` 恒等校验限定 `unit_role=0` primary，`probe_set.unit_role` 必须为 0、选 derived fail-fast | 同 v3.14（17 字段契约不动） | 同 v3.15（17 字段契约不动） | 同 v3.16（17 字段契约不动） | 同（17 字段契约不动） |
| 回放接口 | — | — | 「链接 `SteerCompiler` Step 0–6」（含 GPU 写入，无落点） | §5.5.1 `scalar_step()`；A19 验同输入逐 bit 一致 | `clamp_step()` 三处逐 bit 一致 + `compose_step()` 的 `p_pre` 与 kernel 同源码（**kernel 无调用点**） | A19 ① `clamp_step()` 三处逐 bit 一致 + ② kernel/回放调同一 `compose_step()` 验全五输出 + ③ `hit_*` 与 `2×bool` 同口径 + ④ 编译前提静态检查 | A19 ② 改为 `steer_scalar_cuda_test` 同一份冻结样本的 host/device 函数级单元对拍（非端到端）；①②④ 统一声明函数级；harness 列入 P2 | 同 v3.14；A19 ① 补「三处=调用点、两路=编译产物」口径，与 ④ 数量对齐 | 同 v3.15（A19 ①②④ 口径句不变） | 同 v3.16（A19 ①②④ 口径句不变） | 同（A19 ①②④ 口径句不变） |
| 快照产生方 | — | — | 未定义 | P1 标定期 `probe_dump`：一次离线 forward，`p_ℓ` 投影 D2H 成 float | 同 | 同 | 同 | 同 | 同（τ 标定不改 `probe_dump` 规格：D2H 仍 1 float/层/token、不补 `‖H‖_F`） | 同（τ 标定不改 `probe_dump` 规格：D2H 仍 1 float/层/token） | 同（τ 标定不改 `probe_dump` 规格：D2H 仍 1 float/层/token） |
| 回放字段契约 | — | — | — | §9.1 与 §9.6/A19 字段不一致 | 统一 17 字段 | 同（保留 `g`/`g_a`，A19 验二者逐 bit 相等） | 同（17 字段不动；`g`/`g_a` 相等仅 primary） | 同（17 字段不动） | 同（17 字段不动） | 同（17 字段不动） | 同（17 字段不动） |
| 审计缓冲容量 | 每卡一份、yaml 非 CLI | float 语义 `p_tgt`→`p_pre` | §2.3 / A14 补 8 B/卡 归约标量 | 同 | 同 | 同（不存 `p_dev`，8B 不破） | 同（每 token 每 unit 存 `p_pre_j`，8B 不破） | 同（8B 不破） | 同（8B 不破） | 同（8B 不破） | 同（8B 不破） |
| `epsilon_scale_factor` | 行级聚合标量、不进缓冲 | 补 GPU atomic 归约 + `t4` 读回 | §10.5 两卡 `min`/求和；atomic「1 必做 + 1 条件」 | 字段说明改「首次 ε 缩放比 `s`，不含收尾 `λ`」 | 同 | 同 | 同 | 同 | 同 | 同 | 同 |
| `insufficient_samples` | 对照轮越界数 `<10` | probe 集 `p_dev` 变化不足 | `replay_p_pre_abs_dev < 0.1σ·\|g−1\|` | `≤ 0.1σ·\|g−1\|` 与 ③b 恰互补 | 同 + 阈值取 damped 轮 `g` | 同 | 同 | 同 | 同 | 同 | 同 |
| 路径 B 分母 | `/(Σ_s ω_s + δ)` | 同 | 同 | 同 | 同 | `/(1+δ)`（`Σ_s ω_s≡1`，`δ=1e-6`） | 同（§9.3 三值枚举表补 `/(1+δ)`；错指 §2.3 改指 §5.2 / Step 3） | 同 | 同 | 同 | 同 |
| 路径 A 投影 | `⟨h_agg,v̂⟩` 单标量 | 同 | 同 | 同 | 同 | 同 | 逐 unit `p_j = ⟨h_agg,v̂_j⟩`（`U_ℓ` 个标量）；`p_dev_j`/`p_pre_j` 全带下标 | **逐 unit 下标补全**：`p_bar_j/inv_sigma_j/α_abs_j/g_j/clamp_lo_j/hi_j/lo_safe_j/hi_safe_j` 全部带 `_j`；§9.3 枚举表同步 | **§5.2 公式 / §5.4.1 Step 7–8 下标收尾**：`ω̃_{j,s}` / `Σ_j` / `Δh_pre_{j,s}` 统一 `j`，清掉 `Δh_pre_{ℓ,s}` 旧记号与 `Σ_unit`×`v̂_j` 混用 | 同（求和式统一 `Σ_{j∈layer l} ω̃_{j,s}`，8 处） | 同（求和式统一 `Σ_{j∈layer l} ω̃_{j,s}`） |
| capping 来源 | — | — | — | — | — | `â`/`τ` 无来源（P2 写不下去） | `â_ℓ` §9.2 C 抽取 / `assistant_axis.<l>` 存储 / `SteeringSpec` 下发 / §9.5 #7 τ 标定 / `assistant_axis_sha256` 哈希 + 重标触发；层级 ω̃_s CPU 下发 | **删 §5.4.1 重复旧来源表 / τ 由每请求标量改 `tau_layer[num_layers]`（按 layer 索引）/ 三表随 `replicate_to_devices` 每卡各一份 / τ 标定法改代表性注入样本 / τ≥0 编译期断言落点 / §10.5·§11 补审计追溯字段** | **三表 `[48]` 全索引每卡完整全表副本（卡1 不越界）/ τ 标定唯一口径 `q=⟨ΔH_pre,A⟩_F`、`s` 不参与、快照规格不变 / A14 补三表账 / §13 风险表 / §10.5 CPU 权威全表副本** | **`U_ℓ=0` 行填 uniform `{1/4,…}`、layer 0 置零不读不进哈希 / 47 张量 / 480 KiB 数字口径 / `τ=max(0,p99(Q_g))` 两桶 + `g_a` 三档 + `tau_calib_meta` / §14 P1 交付门禁 τ 溯源** | **`τ=0` 兜底语义修正：`triggerable=false` 仅表高分位非正、`δ=max(s·q,0)` 对正 q 仍触发 capping（非「不触发」）/ `tau_calib_meta_sha256` 入 `assistant_axis_sha256` 第 4 项输入、meta 变更必换哈希必重标 / §10.5 独立字段行 + §11 五项审计字段 / 触发率仅诊断、不用于选 τ / 4 处 v3.16 滚动标注回指 v3.15** |
| TTFT | 34.8–51.8 / 31.8–48.8 | 同 | 同（末行 atomic 措辞收紧，加总不变） | 同（误称「总向量」，口径不增行、**加总不变**） | 同（堆叠矩阵不增行，**加总不变**） | 同（kernel 调用点 / 全局轴 / 编译前提不增行，**加总不变**） | 同（â/τ 闭环 + CPU 下发 + harness 不增关键路径行，**加总不变**） | 同（τ 改表 / 三表每卡一份 / 逐 unit 下标不增 device 行，**加总不变**） | 同（三表按 48 行/卡、τ 标定口径、下标收尾均不新增 device 行，**加总不变**） | 同（空行 / 负 τ 口径不新增 device 行，**加总不变**） | 同（τ=0 语义 / meta 哈希 / 字段登记均不新增 device 行，**加总不变**） |
| 日期 | 11-24 | 11-25 | 11-25 | 11-25 | 11-25 | 11-25 | 11-25 | **11-25（同日迭代，不虚增）** | **11-25（同日迭代，不虚增）** | **11-25（同日迭代，不虚增）** | **11-25（同日迭代，不虚增）** |


### 附录 A.1 v3.18 增量清单

1. **`triggerable=false` 声称「capping 不触发」，但 `τ=0` 时 δ 照触发（本轮最硬，v3.17 写出该标记时引入）**：v3.17 §0.2 处置 2 / §9.5 #7 / §13 三处写 `p99(Q_g)≤0 → tau_g=0`、标 `triggerable=false`，理由是「该组在标定样本上 capping 不触发：`δ = max(s·q − 0, 0) = 0`」。**错在两处**：① `δ = max(s·q − τ, 0)`，τ=0 时是 `max(s·q, 0)`，只要 `q>0` 且 `s>0` 就 `δ>0`、capping 执行；`p99≤0` 只说明 ≥99% 样本 `q≤0`，**不保证 `max(Q_g)≤0`**，尾部那 1% 正 q 照样触发，那句 `= 0` 不是恒等式。② 更根本：τ=0 时线上触发率 `= P(s·q>0) = P(q>0)`，与离线口径**相等**（`τ>0` 时的保守偏差不再成立）；`q` 分布大致居中时接近一半样本触发，capping 从「只削极端正向投影」变成「**对所有正向投影全量抑制**」，**改变注入幅度**——A10 收尾 `λ` 只兜 `‖ΔH_final‖_F ≤ ε‖H‖_F` 范数上界，兜不住这个行为变化。kernel 侧没有任何 `triggerable` 开关（不读 group、不分支、`τ=0` 合法、不降级恒等），它只是 `calib.json` 元数据 → **元数据说「不触发」、代码在跑 capping，验收口径直接对不上**，反向注入组的运行时行为和标定声明相反。**取 ① 最小改动**：把 `triggerable=false` 定义为「**`p99(Q_g)≤0`、故 `τ_g=0`；仅表示标定样本高分位非正，线上对尾部 `q>0` 仍按 τ=0 触发**」，**删掉 `δ = max(s·q − 0, 0) = 0` 这句**；τ=0 的线上触发率 / 行为变化 / kernel 无开关写进 §9.5 #7 正文，`τ>0` 保守口径与 `τ=0` 非保守口径分开写。真要「该组不触发」须给 `SteeringSpec` 加 per-group 开关，与「kernel 不分支」冲突，**须同版本重推、本版不做**。§0.2 / §9.5 #7 / §13 三处同步，§10.5 tau 两行 / §9.1 / 术语表 / A14 ⑥ / A17 / 附录 A / 附录 B 全链路补语义。
2. **`tau_calib_meta` 说进 `assistant_axis_sha256`，但哈希定义不含它（本轮最硬）**：v3.17 §9.5 #7 写「并随 `tau_gdn` / `tau_qsa` / `tau_calib_meta` 进 `assistant_axis_sha256` 与审计追溯」「`tau_calib_meta` 变更同样触发重标」，但 §9.3 代码块 / 重标触发段 / §10.5 轴版本行的哈希定义都是 `sha256(47 个 `assistant_axis.<l>` 张量 + tau_gdn/tau_qsa)`、**不含 meta**，§10.5 还只写「τ 标定元信息见 `calib.json` 的 `tau_calib_meta`」（只是指向）；§9.3 把 meta 列进重标触发却说「后两者由 `assistant_axis_sha256` 覆盖」——**覆盖不了**。后果：τ 数值不变、只改样本量 / 三档配比 / 分位数 → 哈希不变 → 不重标、compat 照样匹配，与「口径漂移必须可查」「meta 变更触发重标」矛盾；A17 的 τ 溯源只验「τ 可由 meta 复算」，验不出「meta 换了但没重标」。**取 ① 把 meta 纳入哈希输入**（不取 ②「降为纯溯源附件、τ 数值不变则不重标」——那样 τ 的可复现性少一环）：定义 **`tau_calib_meta_sha256 = sha256(规范化序列化 tau_calib_meta)`**（键排序 + 固定数值格式，避免序列化格式漂移误触发），**`assistant_axis_sha256 = sha256(排序后 47 个 `assistant_axis.<l>` 张量 `[l∈1,47]` ++ `tau_gdn` ++ `tau_qsa` ++ `tau_calib_meta_sha256`)**；meta 变更 → `tau_calib_meta_sha256` 变 → 轴哈希变 → **全量重标 + 不匹配拒绝加载降级恒等**，A17 静态检查可验。§9.3 代码块注释 / 重标触发段 / §10.5 轴版本行 / §9.5 #7（含尾句「meta 变更同样触发重标」改为「哈希覆盖」）/ A17（compat 匹配 + 五项审计 + τ 溯源）/ A14 ⑥ / §9.1 / §11 / §14 P1 / 术语表 / 附录 A / 附录 B 全链路同步。
3. **中等 ·「永不滚动」规则只修了 3 处，遗漏 4 处 + §5.5 Step 5 τ 段标注**：v3.17 中 5 写死「成果归属标注按实际落地版本固定、永不随版号滚动」，但只回指了 §5.4.1 / §10.5 / §11 三处，**遗漏** §1.2「边界澄清（v3.16）」、§5.5 Step 5「τ 的编译期落点（v3.16，与 omega_tilde_layer 同一步）」、§10.2.1「职责边界（v3.16）」、A19「（v3.16 修订）」——这四处都是 v3.16 从 v3.15 滚动来的；且 v3.17 §0.2 中 5 / 本附录（旧）#5 把 `（v3.16 修订）` 列为「一律保留」的样板，**等于把滚动错误固化成规则示例**。**改**：5 处统一回指 **v3.15**（§5.5 τ 段标注加注「v3.16 曾误滚动、v3.18 回指」）；规则示例改为 `v3.15 改标量→表` / `【v3.15】删旧表` / `【v3.16】三表 [48] 全索引`（v3.16 **真实新增**，保留）/ `【v3.17】U_ℓ=0 uniform` / `【v3.18】τ=0 语义 + meta_sha256`，并明写「**`【v3.16】` 只在 v3.16 真实新增处保留，凡由 v3.15 滚动而来的一律回指 v3.15**」。§9.6 快照规格 / A14 三表账 / §5.4 结构体注释里的 `【v3.16】` 是 v3.16 真实成果，**按规则保留不滚动**。§1.2 / §5.5 Step 5 / §10.2.1 / A19 / §0.2 / 本附录。
4. **次要 ·「使触发率落在目标区间」成悬空引用**：τ 写死 `max(0, p99(Q_g))` 后触发率恒 ≈1%（τ=0 时 `P(q>0)`），正文已无该标定选项，§9.5 #7 却还在给这个不存在的措辞下定义。**改**：删引号句，触发率明确为**仅作诊断、不用于选 τ** 的量（= 标定样本离线 `q_ℓ,t > τ` 比例，不是线上 `δ>0`），标注 `τ>0 ≈1%` / `τ=0 = P(q>0)`；§0.2 次 7 索引同步改写。§9.5 #7 / §0.2。
5. **次要 · `tau_calib_meta` 字段登记口径不齐**：v3.17 的 §10.5 唯一表只在 4 个哈希 / 阈值行的描述里提 meta、没给独立行，§11 审计行也只写「元信息见 `calib.json` 的 `tau_calib_meta`」，**没把字段名列入「实现按此取名」表或审计行字段**；A17 要读 `calib.json` 的 meta 做溯源，字段登记口径不齐。**改**：§10.5 唯一表加独立行「τ 标定元信息版本 `tau_calib_meta` / `tau_calib_meta_sha256`」（`calib.json` 本体 / `compat.json` + `audit_logs.jsonl` 的 sha256 / 作为轴哈希第 4 项输入）；§11 审计行把 `tau_calib_meta_sha256` 列为**第 5 个字段名**；A17「四项」改「**五项**」+ compat 匹配 / τ 溯源同步；术语表 / §9.1 目录注释 / A14 ⑥ / §14 P1 同步。§10.5 / §11 / A17 / A14 / §9.1 / §14 / 术语表。
6. **次要 · §5.5 Step 5 τ 段标注**：「（v3.16，与 omega_tilde_layer 同一步）」同属第 3 条滚动遗留 → 回指 **v3.15**（并入第 3 条）。§5.5 Step 5。
7. **次要 · 版本元数据**：表头 / §0.2 标题 / 附录 A（加 v3.18 列）/ A.1 标题 / 附录 B 版本链同步 **v3.18**；日期与 v3.9~v3.17 同为 **2026-11-25**（同日迭代，不虚增）。**内联成果归属标注一律不滚动**：§9.5 #7 的「由本节（**v3.17 §9.5 #7**）统一修正」是 v3.17 的历史事实、**保留 v3.17 不改写**；本轮新增内容标 `【v3.18】`。

> **上轮已确认闭合（不再重复处置）**：`U_ℓ=0` uniform 哨兵 + `assistant_axis` layer 0 零行全链路（A14 门禁 ⑤ / A17 静态检查 / 47 张量 vs 48 行两种检查对象 / `481KB` 按 47 层估算 / `480 KiB ≈ 491.5KB` / `960 KiB`）、`τ = max(0,p99(Q_g))` + GDN/QSA 分桶 + `g_a` 三档 + §14 P1 交付与 `A17（含 τ 溯源）` 门禁、版本化落点句进 §9.5 #7 正文、3 处误标回指 v3.15 与规则写死、次 6「两张不同的表」消歧、8 处求和式统一、§13 两条新风险、17 字段契约 / `compose_step()` 7 参 / `probe_dump` D2H 1 float / 全部机械数字（`34.8–51.8 / 31.8–48.8` / `38.7` / `2MiB/卡` / `0.94 MiB` / `5.53GB` / `11.2ms` / A1–A19 + A9b / 悬空引用仅外部 `8.2`）**全部未动**。

## 附录 B：关键数字来源口径（统一）

- **111.33GB** = Unsloth `UD-Q4_K_XL` 四分片**落盘**之和；路由专家 **71.7 GiB ≈ 77.0 GB**；PLE `per_layer_token_embd.weight` **28.80 GB**（IQ4_NL，320,001,536 行）。`111.33 − 77.0 − 28.80 = 5.53GB` 为稠密权重 / embed / lm_head / MTP 的落盘部分；**§2.2 的 10–12GB 是运行时 RAM+VRAM 占用，不同口径不相减**（§2.1）。**2×22GB 显存装不下 111.33GB 权重**，故走 Strata 分层卸载。
- **PLE 每行/每 token 三层口径**：编码行 ≈ **90 B**；16 行**有效载荷** ≈ 1440 B ≈ **1.4 KiB**；三区分离/对齐后约 **5 KiB**，最坏 16 个独立 4 KiB 块 = **64 KiB 块读放大**。全 RAM 常驻实际 gather **<0.3ms**；SSD 侧 48 次冷顺序读 3.30ms → 16 并发 1.10ms 仅作 A/B 基线。
- **GDN recurrent image（单份全模型）= `sizeof(float)=4 B × L_g × H_v × V × K` = `4 × 36 × 48 × 128 × 128` ≈ 108 MiB**。**此处 4 是 FP32 字节数，不是 `hc_count=4`**。双份 216 MiB；按 §2.3 分卡每卡 54 / 108 MiB。
- **QSA KV**：`2 × 12 × 2 × 256 × 2B = 24,576 B/token`；262,144 ctx ≈ 6.4GB（f16）；`k8v4/int8` 约省 23–50%。**`--kv-resident 8192` 是 token 数 → ≈192 MiB 常驻 VRAM/卡**。
- **专家**：无缓存时 CPU 每 token 663.6MB / 40GB/s ≈ 16.2ms；0.6447 命中率压到 1.4ms。全 RAM + 双卡 expert cache 目标 ≥0.96。
- **小 prompt 固定开销** 100–250 tok/s；≥3K 后 prefill 平台 1100–1290 tok/s（双 2080Ti 实测）。
- **Strata conversation cache**：命中 0.3–1.1s、miss 3.5–4.6s（本方案 `restore_calls=0`，仅崩溃恢复快照）。
- **§4.1 加总**：wall **34.8–51.8ms** / critical **31.8–48.8ms**。p50 ≤45ms 按实测分位数判定（典型样本 §10.3 = 38.7ms）；p95 ≤60ms 需在上界 48.8ms 之外留 ≤11.2ms 长尾抖动预算。**§10.3 示例 critical 分项加总 = 38.7ms = `ttft_ms`**。v3.7 / v3.8 / v3.9 / v3.10 / v3.11 / v3.12 / v3.13 / v3.14 / v3.15 / v3.16 / v3.17 / v3.18 仅给末行补口径说明（512B/token、4096 token → **2MiB/卡**；v3.9 补入 Step 8 归约到 2 个固定地址标量 + `t4` 读回两卡合并、Step 6 缓冲 float 改存 `p_pre`；v3.10 把 atomic 收紧为「1 必做 + 1 条件」并补 §2.3 的 8 B/卡 归约标量；v3.11 明确归约的是**首次缩放比 `s`、不含收尾 `λ`**；v3.12 把 Step 8 中间量统一为堆叠矩阵、v3.13 补 kernel 调用点 / 全局轴 / 编译前提、v3.14 补 â_ℓ/τ 闭环 / CPU 下发层级 gate / CUDA harness、v3.15 补 τ 由每请求标量改 per-layer 表 / 三表每卡各一份 / 审计追溯字段 / 逐 unit 下标、v3.16 补三表 `[48]` 全索引每卡全表副本 / τ 标定唯一口径 `q` / A14 三表账 / §13 风险表 / §5.2 下标收尾、v3.17 补 `U_ℓ=0` 行 uniform 哨兵 / layer 0 零行 / 480 KiB 数字口径 / `τ=max(0,p99(Q_g))` 两桶三档 `tau_calib_meta` / §14 P1 τ 标定交付门禁、v3.18 补 `τ=0` 兜底语义修正（`triggerable=false` 非「不触发」）/ `tau_calib_meta_sha256` 入轴哈希第 4 项 / 触发率仅诊断 / §10.5·§11 字段登记 / 4 处回指 v3.15，均不新增 device 行），**未新增行、未改数值**。
- **bipolar 重复计入失效因子**：`g_a + 1/g_a − 2`；`g_a=2 → 0.5`（欠冲），`g_a=0.5 → +0.5`（符号翻转）。正确单轴净增益 `g_a − 1`。
- **κ 收缩与倒数不交换（§5.4.0 数值反例）**：`g_raw_a=2, κ=0.8 → g_a=1.8, g_b=1/1.8≈0.5556`；误用 `g_raw_b=0.5` 再套 `1+κ(g_raw−1)` 得 `0.6`，差 `0.0444 ≫ 1e-5`。故 B 单元豁免 A1/A2、`g_raw=NaN`。
- **clamp 口径（条件式，边界由 §5.5 Step 3 下发、Step 6 只读两个 float）**：`clamp_lo/hi = p̄∓3σ` 为**绝对投影边界，Step 6 对【所有单元】使用**；`bit0=1` 单侧 ±INF（`g_a>1 → clamp_lo` 有限 = `neg_finite`；`g_a<1 → clamp_hi` 有限 = `pos_finite`），`g_a=1`（两支）转 `bit0=0`；`bit0=0`（independent / `g_a=1`）**双侧有限**落实 v2.0 directional `p′ ∈ p̄±3σ`。**`bit0` 仅审计 / 断言，kernel 不读取该位**。**Step 4 另用 `lo_safe/hi_safe = p_bar ∓ 3/inv_sigma` 恒双侧恒有限**钳输入绝对投影。**kernel Step 5/6 直接调 §5.5.1 `compose_step()`**（内部 `clamp_step()`，`p_tgt = clamp(p_pre, clamp_lo, clamp_hi)`、纯 IEEE 比较；`U_ℓ` 个 unit 各调一次）产出 `p_pre_j`/`p_tgt_j`/`Δp_eff_j`/`hit_*`，与回放器同一函数（A19 ② 静态检查 + 单元对拍）；`Δp_eff = p_tgt − p̄`；**线上缓冲不含 `p_dev`、post-write 只调 `clamp_step()`、不反推、`g=1` 不除零**；**编译前提禁 fast-math / 禁 FMA 收缩**（±INF 边界语义，§5.5.1）；**不直接钳 `Δh`，不设独立 `Δp` 钳位区间，无旁路**。
- **A9 / A9b 偏离口径（ε 缩放与 capping 前）**：`p_pre = p̄+Δp`（**钳位前、不截断**）是 Step 6 缓冲 float；`p_tgt = clamp(p_pre, clamp_lo, clamp_hi)` 由 post-write 用 `clamp_step()` 重算；`d_neg = max(0, p̄−p_tgt)` **仅 `neg_finite` 档**恒 `≤3σ`；`d_pos = max(0, p_tgt−p̄)` **仅 `pos_finite` 档**恒 `≤3σ`，**该档 `clamp_lo=−INF`、负侧 `d_neg` 允许无界（设计意图）**。`clamp_hit_neg` / `clamp_hit_pos` 为**分组计数**（仅对应档、其他档恒 0 不累加）；**`clamp_hit_sat = neg + pos + both`** 仅供 A10；**`clamp_hit_pos_upper = clamp_hit_pos + (both 档 hit_hi 数)`** 全档不分组、**v3.9 起纯诊断不作 A9b 判据**。**A9b ③a/③b 比的是 `p_pre` 序列本身**（对照轮在【该 unit 内】点质量 `c_j = p̄_j+α_abs_j` vs 阻尼轮散布，exact / tie-corrected 双边 KS，**非幅度判据**）；`replay_p_pre_abs_dev` **正式定义**为按 `unit_key` 分组的 `mean_j mean_t |p_pre_{j,t} − c_j|`，**单 unit 时【退化】为 `|g−1|·mean|p_dev−p̄|`**；③b/insufficient 同用 `0.1σ·|g−1|`（`>` / `≤` 恰互补）。**不依赖越界次数、不预设方向**——v3.7 的 KS 比 `p_tgt` 越界子集（两轮截成同常数、KS 恒 0）与 v3.8 的 ③a 比 `clamp_hit_pos_upper`（工作点对照轮恒 0 → 恒 `insufficient_samples`）均作废。**`d_neg/d_pos` / `clamp_hit_*` 全部由线上 Step 6 同一 `1×float(p_pre)+2×bool` 缓冲 post-write 汇总；③a/③b 的 `p_pre` 序列【只来自 §9.6 回放器 `replay_p_pre.jsonl`】，线上缓冲不参与 A9b（A19）。**
- **Step 8 顺序 / capping / 收尾投影（堆叠矩阵，共享标量）**：`ΔH_pre, H, A, X, Y, ΔH_final ∈ ℝ^{4×2560}`（`A` 行 s = **`â_ℓ` 全局 Assistant Axis 单一轴**（per-layer、`‖â_ℓ‖=1`、层级唯一、与 unit 无关，来源 = `SteeringSpec.assistant_axis[l]` / GGUF key `assistant_axis.<l>` / §9.2 C / `compat.assistant_axis_sha256`），**≠ 各 unit 的 steer 方向 `v̂_j`**；`τ = tau_layer[l]`（CPU 编译期按每层 group 填进 `[num_layers]=48` 全索引表、每卡各一份完整全表副本，kernel 用全局 `layer` 直接索引、无 `layer_local` 偏移，§9.5 #7）；**三张 Step 8 表均为 `[num_layers]=48` 全索引、每卡各一份完整全表副本（kernel 用全局 `layer` 直接索引、无 `layer_local` 偏移，卡1 `layer 47` 不越界）**；**层级 `ω̃_s = omega_tilde_layer[l][s] ≡ (1/U_ℓ)Σ_{j∈layer l} ω̃_{j,s}`，CPU 编译期算好下发、kernel 只读不现算**，因每 unit `Σ_s ω̃_{unit,s}≡1` 故 `Σ_s ω̃_s≡1`、`ω̃_s≥0`），`X = s·ΔH_pre`，`δ = max(⟨X,A⟩_F−τ,0) = max(Σ_s⟨X_s,â_ℓ⟩−τ,0)` 为**沿单一全局轴的层级总投影**（`τ = tau_layer[l]`：CPU 编译期按每层 `group_resolved` 从 `tau_gdn`/`tau_qsa` 填进 `[num_layers]=48` 全索引表、每卡各一份完整全表副本，kernel 用全局 `layer` 直接索引、无 `layer_local` 偏移，不读 group 不分支，§9.5 #7），`Y_s = X_s − δ·ω̃_s·â_ℓ`，`λ = min(1, ε‖H‖_F/‖Y‖_F)` 用 **`‖Y‖_F = sqrt(Σ_s‖Y_s‖²)` 4 流总 Frobenius**，`Δh_final_s = λ·Y_s`、`ΔH_final` 行 s = `Δh_final_s`。先首次 ε 缩放、再总投影 capping、**再做一次收尾 ε 投影**。**禁止把 `ΔH_pre` 写成 `Σ_s Δh_pre_s` 的单向量、也禁止写 `Σ_s Y_s = Y`**：B_uniform 下堆叠 `‖ΔH_pre‖_F=|a|/2` 而单向量和范数 `=|a|`，差 2 倍，混用会让 `s`/`λ` 乘错对象、注入量与 Step 7/9 不一致。capping 的 `‖Y‖²_F = ‖X‖²_F − 2δ⟨Σ_s ω̃_s X_s, â_ℓ⟩ + δ²‖â_ℓ‖²Σ_s ω̃_s²`：B_uniform + `τ≥0` + `‖â_ℓ‖=1` 时非增，**一般 `ω̃_s` 偏斜时不保证非增**；**为不依赖该前提，收尾 `λ` 使 `‖ΔH_final‖_F = λ·‖Y‖_F ≤ ε‖H‖_F` 无条件成立**（A10）。**禁止逐流各做 `Projε`**（逐流各以 `ε‖H‖_F` 为界 → `≤ 2ε‖H‖_F`，断言破）、**禁止逐流 cap**（`max(⟨ΣX_s,â_ℓ⟩−τ,0) ≠ Σ max(⟨X_s,â_ℓ⟩−τ,0)`）、**本期不做 per-unit 多轴 capping**。轮级 `epsilon_scale_factor` 归约的是**首次 `s`、不含收尾 `λ`**。`d_neg/d_pos` 与 `ΔH_final` 之间还隔首次 ε 缩放、capping 与收尾投影，**无换算关系**。
- **§9.6 回放器口径（A9b 唯一数据源）**：`replay_p_pre.jsonl` **逐行 17 字段**（含 `g_a` / `clamp_lo/hi` / `p_tgt`，§9.1 / §9.6 / A19 同契约），按 `(unit_key, token_idx)` 对齐、**按 `unit_key` 分组**（`c_j = p̄_j + α_abs_j` 为该 unit 自己的基线，禁止全轮展平）；`replay_p_pre_abs_dev = mean_j mean_t |p_pre_{j,t} − c_j|`（**单 unit 退化为 `|g−1|·mean|p_dev−p̄|`**）；**③b `> 0.1σ·|g−1|` 与 insufficient `≤ 0.1σ·|g−1|` 恰互补**；③a 用 **exact / tie-corrected 双边 p 值**（对照轮常数序列大量 ties，**非幅度判据**）；扫描集按实际 `g_a ∈ (0, 0.8]`（`g_raw ≤ 1−0.2/κ`、**严格 `κ > a9b_kappa_min`**、`negative_gain` 时 `a9b_kappa_min := 0` 且 `g_raw` 下界仍按 `1−1/κ`、区间非空 + 扫描点数 ≥2 fail-fast）；**`g` 与 `g_a` 恒等、A19 验逐 bit 相等**【仅 `unit_role=0` 的 primary 单元成立：independent 的 derived B 单元 `g_b=1/g_a`、`g_raw=NaN`；`probe_set.unit_role` 必须为 0，回放器入口校验，选 derived 直接 fail-fast】；两轮 `clamp_lo/hi` 各按 `g_a` 重算、快照不含边界；**kernel Step 5/6 与回放器共用 §5.5.1 `compose_step()`**（A19 ② 调用点静态检查；逐 bit 对拍由 `steer_scalar_cuda_test` 在同一份冻结样本上函数级完成，**不是线上 vs 回放端到端比对**），线上 post-write 只调 `clamp_step()`；线上 Step 6 缓冲不参与 A9b、线上不产 `replay_p_pre_abs_dev`（A19）。
- **恒等口径（两支，勿混）**：`g=1` 仅 gain 侧恒等；**支① `g_raw_a=1` 且 `κ>0` → `α_abs≠0` → `Δp≠0` → 注入不恒等**；**支② `κ→0`（唯一整体恒等基线）→ `g→1` 且 `α→0` → `Δp=0` → 整体恒等**。`g = g_a` **不人为置 1，`κ→0` 时按公式自然 =1**，二者不矛盾。**不得把 `κ→0` 划入「不恒等」**。
- **饱和口径**：`bit0=0`（`clamp_side=both`）双侧有限把 `Δp_eff` 封顶在 `[−3σ,3σ]`，**允许饱和**（§9.5 #6）；`α_norm` 工作点建议 `|α_abs| ≲ 2σ`，饱和次数由 `clamp_hit_sat` 统计并校验 `sat = neg + pos + both`。
- **`k_add` 口径**：纯 preset 参数，`dir_registry_sha256` 只含 `id→index + mode`；改 `k_add` **只触发全量重放**，不换哈希 / 不重标 / 不拒绝加载 / 不降级恒等（§9.3 / A18）。
- **路径 B 降级口径**：`"A"` / `"B_write_weight"`（`ω_s = write_weight[s]`）/ `"B_uniform"`（**CPU 下发 `write_weight[4]={1/4,…}`，读写同源，kernel 无 fallback**）；**不使用逐元素 read gate**；取值写进 `compat.projection_path`。
