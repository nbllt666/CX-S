# Qwen4 服务器线注入协议（双线一致性边界）

> **状态：设计文档，本轮不实现。** 本文只描述协议，不含任何已落地代码、已跑通的实验或已验证数字。凡标注「示意」「待验证」「未决」的内容不得被引用为已实现结论。对应 spec：`spec.md` AC-11；对应任务：`tasks.md` T8（`rule` TR-8.1：6 要点齐全、无虚假「已实现」）。

- 依据材料：用户上传《Qwen4-35B-A3B_4xV100实施方案.md》§2（三脑编排）、§6（关闭 MTP）、§7（残差注入）、§13（双线划分）；论文《Emotion Concepts and their Function in a Large Language Model》(Transformer Circuits Thread, 2026-04-02)。
- 单卡线：`vendor/strata` 魔改引擎，`fused_gr.cu` 的 combine `inject`，单流残差。
- 服务器线：1Cat-vLLM 1.6.1-dev1 + TP4 + Qwen4-35B-A3B-NVFP4，4 支路门控残差（hyper-connection）。**本轮不实现。**

---

## 0. 术语

| 记号 | 含义 |
|---|---|
| `R_s` | 第 s 条残差流（Qwen4 每 token 每层 4 条，s = 1..4） |
| `y` | HC 模块的 block 输出（待写回残差流的张量） |
| `n` | `mix` 后的 block 输入（`W_inj` 的输入） |
| `inject_s` | 模型原生第 s 流注入 logit，`inject = W_inj · n ∈ R⁴` |
| `w_s` | 第 s 流写回权重，`w_s = 2σ(inject_s/4)`，单位权重在 `inject_s = 0` 处 |
| `delta` | 协议层下发的注入增量 `[T,4]`（每层每个 HC 模块一份） |
| `c` | 强度口径：相对该层典型残差范数的系数（`c = c_max × knob^γ`） |
| `gate` | 是否注入的总开关；`gate=0` = 完全不走注入路径 |

---

## 1. 挂点：4 支路门控残差（GatedResidual）

### 1.1 模型原生结构

Qwen4 主干每层两个 HC 模块（`hc_attn_*` / `hc_ffn_*`）：`mix` 把 4 条流合成 block 输入，`combine` 用模型自带的每流注入 logits 把 block 输出写回 4 条流：

```
inject = W_inj · n            # 4 个值，天然每层每 token 现算
w_s    = 2·σ(inject_s / 4)    # w_s ∈ (0,2)，inject_s = 0 时 w_s = 1
R_s   <- R_s + w_s · y        # 按流写回
```

关键性质：`inject` 就是模型原生的「每流注入 logits」，不需要外部预先构造 4 维张量再塞进公式；协议层要做的只是**给这 4 个 logits 加一个偏置**。

### 1.2 服务器侧挂点

挂 `vllm/models/qwen4_exp/nvidia/hyperconnection.py` 的 `combine_and_mix`，在调用父类前把会话级 `delta` 加到 `injection` 上（示意，非可编译代码）：

```python
def combine_and_mix(self, hidden_states, block_output, injection, ...):
    # injection: [T,4]，ReplicatedLinear 本地算出，四卡一致，无需 all-reduce
    delta = get_forward_context().inject_delta     # [T,4] 常驻 buffer，custom op 取
    injection = injection + delta                  # gate=0 → delta 恒 0，原路径 bit-exact
    return super().combine_and_mix(hidden_states, block_output, injection, ...)
```

- **不改 `ops/hc.py` 的 `hc_combine`。** 挂点只在模型层的 `combine_and_mix`，算子层保持上游原样，便于版本跟随与回退。
- **不需要 all-reduce，也不需要网关下发标量**：`block_inject_weight` 是 `ReplicatedLinear`（merged replicated linear for down+inject），每卡各算一份完整 4 维 `injection`，TP4 下天然一致；偏置直接加在本地张量上，零通信。
- **避免 torch.compile 固化分支**：`inject_delta` 必须由 custom op 从 `ForwardContext` 运行时取，不能在 Python 侧按 `gate` 做 `if` 分支后被图捕获固化。
- **写入方式**：按 req slot 预分配常驻 GPU buffer，每 step 按 `idx_mapping` gather/write，**只改内容不改地址**；CUDA Graph replay 因此不受影响（这也是 §5 风险的来源）。

### 1.3 注入协议的最小单元

每层 2 个 HC 模块 × 4 条流 = **每层 8 个标量偏置**，每 token 一份。这是协议的最小可寻址单元，不是 2048 维方向向量——这一点是单卡线与服务器线最本质的形状差异（见 §6.2）。

### 1.4 为什么是门控乘法，而不是往 KV 里硬加

**注入不修改 KV cache，也不向 KV 写向量；它只改每层门控的标量偏置，通过乘法调制写回强度。** 这是本协议的核心设计选择（2026-12-13 用户明确指示）。

- **注入目标是门控权重，不是 KV**：`δ_s` 只加到 `inject_s` 上，经 `w_s = 2σ((inject_s + δ_s)/4)` 改变该流写回残差的**倍数**。KV 没有被直接读写，也没有被外部张量覆盖。
- **KV 是被间接影响的**：残差 `R_s` 变了，后续层算出的 K/V 自然不同。所以 §3 的 `cache_salt` 处理的是「同一段 token 在不同注入态下产生不同 KV」的**副作用**，不是「把注入写进 KV」。两者不能混为一谈。
- **乘法优于加法的三点**：
  1. **走模型原生通路**：`w_s` 本来就是模型学出来的写回门控，加偏置是沿着它既有的自由度调制，不需要另造一条残差加法通道；
  2. **天然有界**：`w_s ∈ (0,2)`，δ 再大也不会让残差爆炸；单卡线的加法 `R += c·‖h‖·v` 需要额外 clamp；
  3. **4 流可分别调制**：每条流一个 `δ_s`，能表达「同一 token 在不同流上不同强度」，加法注入只能给整块残差一个方向。
- **与单卡线的统一口径**：两边共享的是「情绪方向语义 + 强度旋钮 c」；差异在**执行形态**——单卡线是残差加法（`R += c·‖h‖·v`），Qwen4 线是门控乘法（`w_s` 偏置）。不得把单卡线的 `c` 直接当 `δ` 用（量纲与饱和特性不同，见 §6.3）。
- **禁止的做法**：直接改写 KV cache 张量、在 attention 的 K/V 投影后叠加向量、把注入向量写进 paged KV block。这些做法会绕过门控、破坏 prefix-cache 语义，且无法用 `gate=0` 做 bit-exact 回退。

### 1.5 符号、零值与对立方向抑制

**δ 的符号是合法的**：`δ_s > 0` 增强第 s 流写回，`δ_s < 0` 抑制。这是门控乘法相对加法注入的额外自由度——加法只能「加一个方向」，乘法可以「压一个方向」。

- **限幅**：`|δ_s| ≤ δ_max`（默认 1.0），且必须保证 `w_s = 2σ((inject_s+δ_s)/4) ∈ [w_min, w_max]`（默认 `[0.2, 1.8]`）。不允许把某条流压到 0，否则等于关闭残差流。
- **零就是零，但要显式短路**：`δ ≡ 0` 时必须走 `gate=0` 原路径，不写 buffer、不算 salt。不得依赖「乘出来是零」——零 δ 若仍走注入路径，会在 CUDA Graph 里留下一次无意义写。
- **对立方向抑制**：两条线实现不同。
  - 单卡线（方向向量空间）：`v_eff = normalize(v_pos − λ·v_opp)`，λ 默认 0.3；注入与 A10 绑定都按 `v_eff`，不是 `v_pos`。
  - Qwen4 线（4 流门控）：没有「方向向量」可减，对立抑制表现为**给竞争流负 δ、给目标流正 δ** 的配对偏置；若两者映射到同一流则相互抵消，因此需要 `W_dir→stream` 投影把对立方向分到不同流，或退化为只对目标流加正 δ。
- **负值边界**：强度旋钮 `c ≥ 0`，禁止用 `c < 0` 冒充对立抑制（会让审计无法区分「减弱」与「反向」）；方向向量的分量天然可正可负，这是正常的。

---

## 2. 会话级注入向量

- **一份会话一份**：注入向量在**意图会话边界**确定，会话内保持不变。
- **why**：论文的情绪表示是「当前 token 位置的 operative emotion」，不是持久状态；若逐轮改注入强度，同一段 KV 会在不同时刻带不同注入量，形成无法归因的污染。会话级稳定是把「局部表示」工程化成「可缓存状态」的显式代价，换来 KV 语义一致。
- **只作用于 decode**：意图脑 shaping 的是它生成的意图输出 / thinking token；1M 冷读十几分钟，prefill 按 token 广播注入纯属白加代价。prefill 不注入。
- **生命周期**：会话开始分配 → 写入 slot 的 `delta` buffer → 每 step 复用 → 会话结束 / slot 回收时清零（§5）。
- **禁止**：会话中途热改 `delta`（会切裂同一会话内的 KV 语义）；跨会话复用同一 `delta` buffer 而未清零（§5）。

---

## 3. `cache_salt`

### 3.1 公式

```
cache_salt = f"{session_id}:{sha256(inject_vec.tobytes()).hexdigest()[:16]}"
```

### 3.2 为什么必须有

vLLM 的 prefix-cache block hash **只看 token id，不看 KV 内容**。同一段 token 在注入态 A 下算过的 KV，会被注入态 B 直接命中——命中的是带 A 注入的 KV，语义却当成 B 使用。跨会话靠 block hash 天然隔离（上下文全独立），但**同会话跨注入态**不隔离，必须由 salt 显式切开。

> **注意**：这里的「注入态」指门控偏置不同导致的**间接** KV 差异，不是把注入向量写进了 KV。见 §1.4。

### 3.3 规则

- **意图脑（`gate=1`）必须带 salt**，salt 随会话级注入向量变化：注入向量一变，前缀缓存整段失效（这是正确性要求，不是性能问题）。
- **操作脑 / 记忆库脑（`gate=0`）不进 salt**：`gate=0` 请求的 `inject` 字段为 `None`，不计算 salt（不得用零向量哈希冒充，否则等于给无注入请求凭空加一条缓存命名空间）。
- **前缀缓存不能全关**：从「上下文全独立」推出的是「无跨会话共享」，不是「会话内也不复用」。意图脑 1M 基底必须靠前缀缓存复用，否则每次短增量都全量重读。
- **注入态 KV 一律不对外物化**；快照 key 与 cache key 都必须携带注入指纹，缺一即视为不合规。
- **边界条件（待确认）**：`session_id` 若在意图脑与操作脑之间共用同一命名空间，`gate=0`（无 salt）与 `gate=1`（有 salt）虽不会互撞，但语义上仍建议在 `session_id` 内加角色前缀，避免缓存排查时无法区分。此为工程建议，未纳入公式。

---

## 4. `gate=0` 单位权重快路径

- 引擎自带语义：**`A missing injection selects unit-weight combine`**。`gate=0` 即不提供 injection → `inject = 0` → `w_s = 2σ(0) = 1` → `R_s += y`，回到无注入的原生路径。
- 工程后果：**操作脑与记忆库脑零开销、bit-exact**。不是「注入系数很小」，而是根本不进入注入路径。
- 协议要求：`gate=0` 时 `delta` 必须为 `None`（或全零且被编译器保证不改变结果），且不得触发任何 buffer gather；**不得**用 `c≈0` 的极小值冒充 `gate=0`——`σ` 非线性下 `δ≈0` 与 `δ=0` 在浮点上不等价，bit-exact 断言会失败。
- 验收口径：同一 prompt、同一 seed，`gate=0` 的输出 token 序列必须与「未打注入补丁的基线」逐 token 一致（不接受「差不多」）。
- **前提：MTP 必须关闭**（§6 of 用户方案）。vLLM 有让 MTP 输入走无注入单位权重快路径的优化；若意图脑带注入而 draft 不带，会出现 draft 无注入 / verify 有注入的语义错配，接受率下降甚至结果不一致。`spec=none` 是启动验收的唯一可信信号。

---

## 5. slot reset 与三脑分时（头号正确性风险）

三脑共用同一引擎实例，8 个 slot 在意图脑（`gate=1`）、操作脑（`gate=0`）、记忆库脑（`gate=0`）之间分时复用。

### 5.1 必须显式清零的东西

slot reset / 请求结束 / slot 重新分配三个时机，**显式**清零：

1. `gate` 标志；
2. 会话级注入向量（`inject_vec`）；
3. `inject_delta` 常驻 buffer 中该 slot 对应的行（内容清零，不重建 buffer）；
4. 与注入指纹绑定的缓存命名空间（salt 归属）。

### 5.2 为什么是头号风险

- buffer 地址在 CUDA Graph 捕获后固定，**replay 只读内容不改地址**。漏清零 = 上一个会话的注入向量被下一个请求静默复用，且不报错、不崩、不写日志，只在输出里表现为「操作脑语气漂移 / 意图脑性格残留」。
- `gate=0` 是「不进入注入路径」，但**如果 `gate` 本身没被重置**，下一个请求会继承上一个请求的 `gate=1`；这是比数值残留更隐蔽的一类错误。
- 三脑分时（意图脑停止 → 记忆库脑独立进程 → 快照恢复 → 意图脑续接）跨越了会话边界，必须在每次切换后验证无残留。

### 5.3 检测手段

slot 复用后的首个请求，与「冷启动同 prompt」做逐 token 比对；三脑切换往返后再比对一次。只比对最终文本不算通过。

---

## 6. 与单卡线的一致性边界

### 6.1 共用（语义与配置层）

| # | 共用项 | 说明 |
|---|---|---|
| 1 | 情绪目录（106 / 171） | 同一份 `emotion_direction_catalog`：105 个中文情绪词 + 「奶茶」，14 类；扩到 171 只新增目录项与槽位，两线同步 |
| 2 | 方向语义 | `v_word = normalize(μ_word − μ_global)`、故事内从第 50 token 起平均、单位化；两线指同一个「方向」概念 |
| 3 | 强度口径（`c × 典型范数`） | `c = c_max × knob^γ` 的相对系数定义、`residual_norm_typical` 的口径、审计字段（`knob / c / config_version`）一致 |
| 4 | 理性 ↔ 情绪化旋钮 | `emotion_intensity ∈ [0,1]`，0 = 理性（`c≈0`，不注入），1 = `c_max`；上限与变化率限制一致 |
| 5 | 章节拐点规则 | Dream 按 `chapter` 绑定方向与强度、章内稳定、拐点可配、切章失败回退上一章或 null；两线同一套配置 |

### 6.2 不共用（实现与张量层）

| # | 不共用项 | 单卡线（Strata） | 服务器线（1Cat-vLLM） |
|---|---|---|---|
| 1 | 引擎 | `vendor/strata` 魔改，`fused_gr.cu` combine `inject` | 1Cat-vLLM 1.6.1-dev1，`hyperconnection.py` `combine_and_mix` |
| 2 | KV 布局 | `.strata` / GGUF pack，单卡全量 KV | 30 层 Gated DeltaNet + 10 层 QSA 持 KV，INT8 全驻留，1M，TP4 复制 2× |
| 3 | 并行 | 单卡 | TP4 列切分 + 层末 all-reduce（禁止 PP / layer-split / 流式 KV） |
| 4 | 注入张量形状 | 单流：每层一个 `[hidden]` 单位方向 × 标量增益 | 4 流：每层 2 个 HC 模块 × 4 维偏置 = 8 个标量 |

### 6.3 不得把单卡 `c` 直接复用

单卡线的注入是**加性**的：

```
h_t += c · residual_norm_typical(layer) · v̂_word(layer)
```

服务器线的注入是**乘性 + 饱和**的：`delta` 改的是每流写回权重 `w_s`，不是残差加一个偏移量。两者量纲不同，且 Qwen4 侧是非线性的。以单位权重处做一阶线性化：

```
w_s = 2σ(x/4)          ⇒  w_s'(0) = 1/8
⇒ 要让第 s 流写回幅度相对变化 ε，需  delta_s ≈ 8ε  （仅小 ε 附近成立）
```

由此得到三条硬结论：

1. **同一个 `c` 数值在两条线上不代表同一件事**：单卡 `c` 是「相对典型范数的偏移比例」，服务器线 `delta` 是「logit 偏置」，`8×` 只是小信号下的近似桥，不是换算系数。
2. **服务器线有饱和**：`w_s ∈ (0,2)`，增益上限 2×、下限 0；单卡线的加性注入没有这个上界。强情绪下两线行为必然分叉，`c_max` 必须分线标定，不能共享同一个数值。
3. **方向向量维度不可搬**：单卡线方向是 `[2048]`（Qwen3.6 hidden）；Qwen4 hidden size 不同，把 2048 维向量直接喂给 Qwen4 在形状上就不成立。服务器线的可标定量是「每层每 HC 模块 4 维偏置」，不是 2048 维方向。

### 6.4 一致性边界声明

- **共享的是「说什么情绪、多强」**：目录、方向语义、强度口径、旋钮、拐点规则——这些都是跨线可对齐的语义契约。
- **线内的是「怎么注入」**：张量形状、层集合、`c` 的具体数值、`c → delta` 的映射，全部是本线专有；任何一件跨线复用都视为协议违约。
- 反过来同样成立：**Qwen4 线标定出的偏置不得回灌单卡线**。两条线的产物只有语义可比性，没有数值可比性。

---

## 7. 本轮不实现声明与未来前置条件

### 7.1 本轮不实现（硬声明）

- **不实现**：不改任何 Qwen4 / vLLM / 1Cat 代码；不改 `public/`；不改 `vendor/strata`；不动 `ops/hc.py`。
- **不产出**：无补丁、无 kernel 改动、无标定产物、无性能数字。本文所有公式与伪代码均为**设计意图**，未经运行验证。
- **证据状态**：本任务的证据是「文档存在 + 6 要点覆盖」，不是「Qwen4 可注入」。

### 7.2 未来实现的前置条件

1. **权重**：Qwen4-35B-A3B-NVFP4 现成 checkpoint（不自建量化；需正确 ignore PLE 表、QSA 索引器、4 流门控、MTP 头、router）。
2. **V100 环境**：4 × Tesla V100-SXM2 16GB、NVLink 同 island、驱动保持 580.178.04、主机内存 ≥128 GiB、`ulimit -l unlimited`、`NCCL_P2P_LEVEL=NVL`、SM70 必带 `--disable-custom-all-reduce`。
3. **kernel 移植**：v100-skinny packed-weight 直读 kernel（SIMT M≤3 / QPN M=4–16 / WMMA 回落），**FusedMoE（256 routed experts, top-8）分支是最大工作量**；`get_min_capability()` 必须覆盖为 70；boot census 出现意外 Marlin fallback 直接非零退出。
4. **引擎锁定**：1Cat-vLLM 1.6.1-dev1 锁 commit / wheel sha256；启动日志确认 `spec=none`、记录 `GPU KV cache size` 与 `Maximum concurrency`。
5. **注入侧前置**：Qwen4 侧标定出每层每 HC 模块的注入增益响应（`c → delta` 曲线，含饱和段），并确认目标模型 hidden size 与 HC 层结构；**在此之前不写任何 `delta` 常量**。
6. **未验证项显式挂账**：4×16GB + TP4 + INT8 KV + 1M 无公开验证；DCP=2 + FP16 KV 未验证；QSA 1M 只精读约 2% token。这些不因本文存在而消失。

---

## 8. 未来验证清单（真机，逐项留证据）

| # | 验证 | 判据 |
|---|---|---|
| 1 | needle（1M） | 业务样本命中；不用公开 benchmark 代替 |
| 2 | greedy 逐 token（A 注入 / B 无注入，A→B 与 B→A 双向） | `--enforce-eager` 下逐 token 一致或差异可归因 |
| 3 | 操作脑严格 JSON schema | 注入泄漏最易在此暴露为格式漂移 |
| 4 | A/B 性能 | 注入开/关 decode 吞吐与 P99 TTFT；同配置漂移约 9%，<10% 差异不算结论 |
| 5 | slot reset 残留 | slot 复用首请求 vs 冷启动同 prompt 逐 token 比对 |
| 6 | 三脑分时往返 | 意图脑 → 记忆库脑 → 快照恢复 → 意图脑续接，`gate` 无残留 |
| 7 | CUDA Graph 复验 | `FULL_DECODE_ONLY` 开启后注入数值与 eager 一致 |
| 8 | 启动验收 | `spec=none`；`GPU KV cache size` / `Maximum concurrency` 两行日志 |

---

## 9. 未决项（不假装已定）

1. **层集合**：单卡线首版只标定第 20 层（其余层 `uncalibrated` 不得注入）。服务器线的可注入单元是每层 8 个标量，是否仍收敛到单层、还是分层多档，需 Qwen4 侧实测后定。
2. **`delta` 来源**：由网关直接下发 4 维/8 维标量，还是下发「方向 + c」由引擎侧现场投影，两种形态都可行，取决于 §7.2-5 的标定结果。
3. **`c → delta` 映射常数**：本文的 `8ε` 只是一阶近似，饱和区必须实测；`c_max` 分线独立标定。
4. **会话级 vs 章节级**：Dream 按章节切换方向（spec AC-16）与「会话级稳定向量」在两线上的组合方式未定；服务器线若按章改 `delta`，将同时触发 salt 变化与 KV 失效，代价需评估。

---

## 10. 三段交接

### 工程过程

1. 读用户方案 §7.1–§7.4（挂点、两处修正、注入协议、缓存隔离）、§2（三脑编排）、§6（MTP）、§13（双线划分）。
2. 读 spec AC-11 / tasks T8 / 论文方法要点（171 词、token 50 起、`μ_word − μ_global`、`c × 典型范数`、层深约 1/2）。
3. 核对单卡线实现形状：`steer_protocol.h`（`kMaxDirs`、`dir_table [max_dirs][num_layers][hidden]`）、`steer_tables.h`（每层一行方向）、`cx_steer/ids.py`（slot 分配）。
4. 按 6 要点写本文，并补一致性边界、不实现声明、前置条件与验证清单。

### 交接状态

- **T8：已闭合**（产物为本文件）。状态标记：已闭合。
- **Qwen4 实现：未开始**（不属本轮范围）。
- `public/`、`vendor/`、源码：**未改动**。

### 最终结果

- 产物：`c:\CX-S\.trae\specs\expand-emotion-directions-171\qwen4_injection_protocol.md`（唯一新增文件）。
- 验证结论：6 要点全覆盖；共用 5 条、不共用 4 条；无虚假「已实现」表述。
- 未闭合项：§9 四项（层集合、`delta` 来源、映射常数、会话级 vs 章节级），全部为**未来实现**的开放问题，不阻塞本轮文档交付。
