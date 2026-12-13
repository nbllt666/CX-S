# T6 JEV 问题集与独立语义评价受限输出（预研草案 draft-v1 · r2）

> **状态**：`draft-preview`（T6 依赖 T5；本文件不是契约，不得作为 T6 实现的验收依据）
> **归属**：`.trae/specs/implement-motivation-affect-engine/contracts/design/`（非 `public/`，非三件套，不具契约效力）
> **同族产物**：`t6_question_bank.json`（24 问 + 3 个文本替代句 + 受限评价 schema + 6 个样本，本文件逐节引用）
> **上游输入**：`contracts/core/motivation_v2.schema.json`（`jevQuestion` / `jevResult`）、`contracts/core/motivation_v2_ext.schema.json`（`appraisalCreatedPayload` / `visualEvidence`）、`contracts/core/errors.md`（`jev_unavailable` / `jev_invalid_output` / `vision_handle_expired`）、`contracts/runtime/visual_handle.schema.json`、`contracts/core/needs_catalog.md`（draft-v1）、`spec.md` FR-5 / AC-4 / AC-12、`tasks.md` Task 6（TR-6.1/6.2/6.3）、`c:\CX-S\.trae\documents\20261212_模块0_动机v2_BF16加载探针.md`（choice-token 与 Pointer 头实测）
> **写前闸门**：s0401 判定 = `ALLOWED`（仅新建两个 design 文件；不改 schema、mock、`public/`、源码）
> **未做的事**：无实现代码、无 schema 变更、无 `public/` 提交、无真机 35B 执行证据（归 T9/T16）。标「待裁决」的条目不得进入实现。
>
> **人类裁决（2026-12-12，r2 的改动依据）**
> 1. **双轨并行对照**：在线轨只用 Strata GGUF 的 choice-token 判定；离线轨用 HF BF16 + Pointer/Score 头。同一 24 问题库、同一评分口径，两轨结果**各自**记录 `model_revision` / `head_version`，用于**对照**而非互相替代（落地见 §14）。
> 2. **视觉先校准**：图像题在视觉校准合格前一律 `skip`（不产生 appraisal、不写中性）；校准合格后才允许作答。原 L-A/L-B 两级门槛之争按「先校准」作废（落地见 §15）。`skip` 不计入 24/24。
> 3. 因此 r2 只改本文件与 `t6_question_bank.json` 的 `meta` / `question_meta`；`questions[]` 仍是纯 `jevQuestion` 对象，未改任何严格字段，未改 schema / mock / `public/` / 源码。


---

## 1. 范围与不做什么

**做**：24 个固定判定问题的构造（Choice/Noul/Score 各 8 个，含 9 个图像题）；候选短语与顺序轮换规则；`jevResult` 的数值口径（归一化、argmax、平局、期望值、noul 显式 yes）；独立 LLM/VLM 评价的受限输出 schema 与回退规则；无图降级；与 T5/T8 的单向接口。

**不做**：头型选择（`HUMAN-HEAD-FREEZE` 归人类，FR-5）；真机 token id 与 logprob 实测（T9）；episode/needs 的状态写入（T5）；intent 仲裁与 STEER 参数（T7/T8）；评估集与准确率（AC-13，且 AC-12 明确不以准确率为通过条件）。

---

## 2. 事实基座（来自 BF16 探针，只引用实测结论）

| 事实 | 实测值 | 对本设计的作用 |
|---|---|---|
| choice-token 读数一致 | 同一 44-token prompt 上 BF16 与 Q4 的候选 `max\|Δp\|` = **4.11e-5**（bare A–D）/ **2.79e-5**（space A–D），top1 相同 | 允许用 Q4 跑早期问题集回归，用 BF16 复核；但这只是 **n=1**，不能当精度结论 |
| label token id（实测） | space A–D = `[357,417,351,414]`；bare A–D = `[32,33,34,35]` | 本文件**不冻结** token id，只冻结「label 字母 → 候选位次」的映射语义（§4） |
| Pointer 头资源 | 新增参数 1.05 M（residual 0）/ 1.12 M（residual 256）；显存 **2.0–4.2 MiB**；头自身 **0.50–1.65 ms**；输出 `[K]` logits | 头侧开销相对骨干预算可忽略 → 24 问的瓶颈不在头，而在 prefill（见 D1） |
| 骨干 prefill 延迟 | 16 token **8.61 s**（warm）/ 44 token **10.2 s**（35.4 GiB 权重常驻主机内存走 offload） | 在线每轮**不可能**逐问跑完 24 题；必须拆「固定夹具全量」与「在线子集」（D1） |
| 视觉塔确定性 | 同进程两次前向 `cos=1.0` / `nrmse=0.0`；跨进程跨构建路径 `cos=0.9997` | 图像题的视觉输入在同请求内是确定可复用的；跨进程标定需先锁确定性，本文件不据此声明逐 bit 复现 |

---

## 3. 24 问总览

编号即 `question_id`，前缀语义：`c` = choice（8）、`n` = noul（8）、`s` = score（8）。K = 候选数；Score 题的等级 `k = 规范顺序下标 0..K−1`。

| # | question_id | type | K | 需要维度 | 情绪维度 | 图像 | 评分口径 |
|---|---|---|---|---|---|---|---|
| 1 | `q-c01` | choice | 4 | curiosity, fatigue | valence, arousal | — | argmax |
| 2 | `q-c02` | choice | 4 | competence, belonging | control, certainty | — | argmax |
| 3 | `q-c03` | choice | 4 | social_need, belonging | valence, arousal | **✓** | argmax |
| 4 | `q-c04` | choice | 4 | curiosity, safety | certainty, arousal | **✓** | argmax |
| 5 | `q-c05` | choice | 4 | competence, autonomy, creative_drive | control | — | argmax |
| 6 | `q-c06` | choice | 4 | competence, autonomy | valence, control | — | argmax |
| 7 | `q-c07` | choice | 4 | safety | certainty, control | **✓** | argmax |
| 8 | `q-c08` | choice | 4 | belonging, social_need | valence | — | argmax |
| 9 | `q-n01` | noul | 2 | competence, autonomy | certainty | — | argmax（yes 显式） |
| 10 | `q-n02` | noul | 2 | safety, belonging | valence | — | argmax（yes 显式） |
| 11 | `q-n03` | noul | 2 | social_need, curiosity | arousal | **✓** | argmax（yes 显式） |
| 12 | `q-n04` | noul | 2 | safety | valence, arousal | **✓** | argmax（yes 显式） |
| 13 | `q-n05` | noul | 2 | curiosity, competence | certainty | — | argmax（yes 显式） |
| 14 | `q-n06` | noul | 2 | autonomy | control | — | argmax（yes 显式） |
| 15 | `q-n07` | noul | 2 | competence | control | **✓** | argmax（yes 显式） |
| 16 | `q-n08` | noul | 2 | fatigue | arousal | — | argmax（yes 显式） |
| 17 | `q-s01` | score | 5 | social_need, belonging | valence | — | E=Σ(k·p_k) |
| 18 | `q-s02` | score | 5 | competence | control | — | E=Σ(k·p_k) |
| 19 | `q-s03` | score | 5 | curiosity | arousal | **✓** | E=Σ(k·p_k) |
| 20 | `q-s04` | score | 5 | fatigue | arousal | **✓** | E=Σ(k·p_k) |
| 21 | `q-s05` | score | 5 | safety | arousal | — | E=Σ(k·p_k) |
| 22 | `q-s06` | score | 5 | autonomy | control | — | E=Σ(k·p_k) |
| 23 | `q-s07` | score | 5 | competence | certainty, control | **✓** | E=Σ(k·p_k) |
| 24 | `q-s08` | score | 5 | fatigue | arousal | — | E=Σ(k·p_k) |

**分布核对**：Choice 8 / Noul 8 / Score 8 = **24**（各 ≥4 ✓）；图像题 **9**（≥6 ✓，Choice 3 / Noul 3 / Score 3）；need 覆盖 8/8；情绪维度覆盖 `valence/arousal/control/certainty` 4/4。

**双轨归属（r2 新增）**：每题在 `question_meta` 额外标注 `execution_track`（`online_choice` / `offline_pointer` / `both`）与 `requires_calibration`（9 个图像题为 `true`）。这两个字段**只加在 `question_meta`**，`questions[]` 仍是纯 `jevQuestion` 对象（`additionalProperties=false`），未改任何严格字段。分布与理由见 §14.6，校准门槛见 §15。


### 3.1 `instructions` 是模板，不是成品 prompt

占位符（`t6_question_bank.json` → `questions[].instructions`）：

| 占位符 | 展开 |
|---|---|
| `{candidate_block}` | 按 §6 轮换后的 `"{letter}. {phrase}"` 逐行列表 |
| `{output_contract_choice}` / `{output_contract_noul}` / `{output_contract_score}` | `prompt_contracts.{choice,noul,score}` 原文 |
| （运行时追加）`[观测]` | 最近一轮文本切片；图像**不以 base64 内嵌 prompt**，判定分支只读共享的 vision_embeddings（FR-6） |

不在模板里写 `image` 的字节或路径：判定分支拿到的是同一请求的只读视觉 embeddings（§8）。

---

## 4. 短语级候选与 label 投影

1. 候选 `value` 一律是**短语**（choice/score）或固定词 `yes`/`no`（noul），不是单字母、不是 token id。`jevResult.probabilities` 的键必须与候选短语**逐字相等**。
2. 展示时投影为 label 字母：`candidate_block` 渲染 `A. 继续深入 / B. 换个角度 / …`；轮换只改变「哪个短语落在哪个字母」。
3. 两条头型路径共用同一份短语集合：
   - **choice-token**：对 label token 取分数后归一化（label token id 由 T9 实测，探针已给 space/bare 两组候选 id）。
   - **Pointer/Score 头**：对候选短语向量（choice/noul）或等级向量（score，`k=0..K−1`）做 softmax。
4. **概率键永远回映到短语**，不写字母、不写 token id（禁止把 `A` 当键，也禁止把 248320 之类的词表下标写进 `probabilities`）。

---

## 5. 输出口径（`jevResult`）

### 5.1 三条硬规则

| 规则 | 判据 | 违约处置 |
|---|---|---|
| 键集合相等 | `set(probabilities.keys()) == set(candidate.value)` | `jev_invalid_output`（`retry=no`） |
| 归一化 | `abs(sum(p) - 1) <= 1e-5`，float64 求和 | 同上（对齐 `appraisal.invalid_json` 的 `sum-not-normalized`） |
| 无自由文本 | 不得出现候选之外的答案、解释、期望值（score）、token id | 同上；自由文本**永不**转成概率 |

### 5.2 `choice` 与「最大概率一致」

```text
p_canonical ← §6 回映后的概率（按规范顺序）
choice      = argmax_k p_canonical[k]
断言        |p_canonical[choice] - max(p)| <= 0        # 同一数组取同一 argmax
```

判定侧自己给 `choice` 时必须通过上述断言；`jevResult.choice` 只允许是候选短语原文（noul 为 `yes`/`no`）。`jevResult` 的 `allOf` 已强制 choice 题必填 `choice/confidence/model_revision/head_version/prompt_version`，score 题必填 `score_expected/...`，noul 题必填 `probabilities{yes,no}/...`。

### 5.3 平局规则

| 类型 | 平局判定 | 处理 | 记录位置 |
|---|---|---|---|
| choice | 多个候选并列最大 | 取**规范下标最小**者 | 审计 `tie_at_max=true` |
| noul | `p_yes == p_no` | `choice="no"`（正向断言需严格多数） | 审计 `tie_at_max=true` |
| score | — | 不涉及 argmax；`E` 是期望，平局无歧义 | — |

`tie_at_max` / `candidate_order` / `rotation_offset` **不写进 `jevResult`**（`additionalProperties=false`），只写审计与导出包。

### 5.4 Score 期望值（保留 6 位）

```text
E_raw = sum(k * p_k for k, p_k in enumerate(p_canonical))     # float64，k = 规范下标 0..K-1
E     = float(Decimal(E_raw).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
断言  abs(E_reported - E_raw) <= 5e-7
```

- 判定侧**不得**直接输出 `E`（`prompt_contracts.score` 已写死）；`E` 只由执行侧计算。
- 用 `ROUND_HALF_UP` 而非 Python `round()`（后者的银行家舍入会让 `x.0000005` 处不可复现）。
- 负数不适用：score 题 `k ≥ 0`，`E ∈ [0, K−1]`。

### 5.5 Noul 的 yes 显式

- `probabilities` 必须**同时**含 `yes` 与 `no`，且 `choice` 必须显式输出 `"yes"` 或 `"no"`。
- 「模型说了一段话表明 yes，但没给 yes 概率」= 非法输出（`jev_invalid_output`），不得由执行侧补一个数。
- `p_yes` 与 `p_no` 由同一 softmax 产生，禁止只给 `p_yes` 后令 `p_no = 1 - p_yes` 以外的任何补数方式（同一数组内互补，不是二次计算）。

### 5.6 其余字段

| 字段 | 取值口径 |
|---|---|
| `temperature` | 首版 `1.0`（候选 logits 直接 softmax）；改变温度必须同步 `calibration_version` |
| `head_version` | 与所冻结头型绑定；未选头型前写 `uncalibrated`，不得留空 |
| `calibration_version` | 未做温度标定时为 `null`（schema 允许），但 `head_version` 仍必填 |
| `degraded` | 走回退时为 `true`（§7.3） |
| `elapsed_ms` | 判定分支自身耗时，不含主 prefill（与 t0–t5 分开记录，NFR-5） |

---

## 6. 候选顺序轮换（位置偏差控制）

### 6.1 轮换只作用于展示，不作用于语义

```text
presented[i]        = canonical[(i + offset) mod K]
p_canonical[j]      = p_presented[(j - offset) mod K]      # j 为规范下标
question_id / 候选短语 / K / score 的 k 赋值  ← 全部不变（TR-6.2）
```

### 6.2 offset 取值（优先保证均衡）

| 优先级 | 规则 | 理由 |
|---|---|---|
| 首选 | `offset = attempt_index mod K`（`attempt_index` = 该 `question_id` 在同一会话内的第 n 次执行，从 0 计） | N 次执行后每个候选在每个位置出现次数**差 ≤1**，均衡性可证 |
| 回退 | `offset = int(sha256(f"{question_id}|{rotation_seed}").hexdigest()[:8], 16) mod K` | 拿不到 `attempt_index` 时（跨进程/无状态）仍避免固定位置；必须记录 `rotation_seed`，否则不可复现 |

**禁止**：用随机洗牌（`random.shuffle`）做轮换——破坏均衡性证明，且不可复现；用「字母固定、短语换位」以外的任何方式让 label 与短语解耦。

### 6.3 必须落审计的字段

`question_id`、`candidate_order`（规范下标序列）、`rotation_offset`、`rotation_seed`、`attempt_index`、`label_tokens`、`prompt_sha256`。

### 6.4 均衡性验收（AC-13 前置）

评估报告必须给出「候选 × 位置」出现次数直方图，证明任意两格差值 ≤1；**未给直方图即视为未做位置偏差控制**（AC-13 的 4 分档明确要求「候选顺序轮换」）。

---

## 7. 独立语义评价（LLM/VLM）的受限输出

### 7.1 允许字段（`appraisal_restricted_schema`）

| 字段 | 类型/范围 | 语义 |
|---|---|---|
| `need_relevance` | object，键 ∈ 8 个 `need_id`，值 ∈ [0,1]，1–8 项 | need 相关性；**未出现的 need = 未评价，不是 0** |
| `goal_state` | `facilitated` / `obstructed` / `neutral` / `unknown` | 目标促进 / 受阻 / 中性 / 无法判断；`unknown` 不得被下游当 `neutral` |
| `goal_target` | string ≤128 或 null | 被促进/受阻的目标短语 |
| `valence` | [-1, 1] | 效价 |
| `arousal` / `control` / `certainty` | [0, 1] | 唤醒 / 控制感 / 确定性 |
| `confidence` | [0, 1] | 评价置信 |
| `reason` | string 1–512 | 一句话理由，指向可观察证据；不得粘贴原文或复述图像内容 |

必填：`need_relevance, goal_state, valence, arousal, control, certainty, confidence, reason`。

### 7.2 禁止字段（双层拦截）

| 层 | 机制 | 覆盖 |
|---|---|---|
| 1 | `additionalProperties: false` | 任何未声明键直接拒（越界、缺字段、未知 need 键同样拒） |
| 2 | 运行时键名 denylist（递归扫描嵌套对象） | `layer/layers/layer_index/dir_slot/slot/alpha*/g*/kappa/tau/units/steering_spec/steer/direction*/vector/embedding/hidden_state/tensor/coef/weight_matrix`（完整列表见 `x-forbidden-keys`） |

依据：FR-5「无论头型如何，均不得自由生成 STEER 参数」+ AC-4「任何输出不能包含底层 STEER 层号/系数」。样本 `forbidden_steer_field`（带 `alpha_abs`）实测被拒（§10）。

### 7.3 超时 / 非法 / 迟到回退

| 情形 | 判定 | 发布的事件 | `retry` |
|---|---|---|---|
| 超时 | `now − t_send > appraisal_timeout_ms` | `source=deterministic_fallback`、`degraded=true`、`reason="jev_unavailable"`、`probabilities_source="deterministic_rule"`、**不含 `probabilities`** | `same_request_limited`（同 request id 至多一次） |
| 连接失败 / 503 | 同上 | 同上 | 同上 |
| 非法 JSON / 越界 / 未归一化 / 未知键 / 缺字段 / 输出禁止字段 | 结构校验失败 | `degraded=true`、`reason="jev_invalid_output"`、不含 `probabilities` | `no` |
| 合法受限 JSON | 通过 §7.1/§7.2 | `source=jev`、`probabilities_source="model"`、`degraded=false` | — |
| 首 token 之后才到达 | 见 §7.4 | **不发布**，仅审计 | — |

**关键设计点（防假中性）**：降级事件**不携带 `probabilities`**——这与 `mock/scenarios/appraisal.timeout.json` 的 payload 形状一致（该 fixture 只有 `source/degraded/reason/question_id/probabilities_source/intent_created`，没有 `probabilities`）。因此 T5 无法从降级事件派生出「中性」episode：缺失就是缺失，不是 0.5，也不是 uniform。

**禁止**：用均匀分布或固定先验填充降级事件的 `probabilities`（均匀分布在 `valence = p_pos − p_neg` 下等价于「中性」，正是 FR-7「缺失不可解释为中性」所禁止的）。

### 7.4 `state_version` 保护

```text
发起时：observed_state_version = state.state_version（只读快照，不写入事件）
回投时：if envelope.state_version < state.state_version → 丢弃（T5: appraisal_state_version_stale）
        if now > deadline_ms                            → 丢弃（T6: t6_late_dropped，审计）
        if (turn_id, generation_round) 已不属于当前轮    → 丢弃（FR-10：迟到结果不得绑定下一轮）
```

- **客户端不得自带 `state_version`**：`event.state_version` 由 reducer 赋值（主 schema 已写明），T6 只提供 `observed_state_version` 供比对。
- 丢弃 = 不写状态、不递增 `state_version`、不产生 episode；只追加审计 `{question_id, reason, observed_state_version, current_state_version, elapsed_ms}`。
- 两处都要守：T6 侧按 deadline 丢弃（省一次无效投递），T5 侧按 `state_version` 丢弃（防跨进程乱序）。任一处丢弃都不得改状态。

---

## 8. 图像题（9 个）与无图降级

### 8.1 图像题作答门槛（原 L-A / L-B 两级区分已作废）

| 项 | 旧草案（draft-v1，已作废） | 现行（2026-12-12 裁决「先校准」） |
|---|---|---|
| 能否作答图像题 | L-A「有图可看」即可回答 | **必须校准合格**：§15.1 五条门槛全部满足才允许作答 |
| 融合 | L-B「合格证据」（L-A + 校准 + T5 七道闸）才可融合 | 不变：融合仍走 T5 §6.1 七道闸 + 有界权重（单证据 ≤0.20、总 ≤0.30、半衰期 ≤30s） |
| 未校准时的处置 | 允许作答但不许融合 | **`skip`**：不产生 `appraisal.created`、不写 `中性`、`confidence` 保持 unknown，审计 `image_question_skipped:<qid>` + `visual_not_calibrated` |
| 记账 | 未规定 | `skip` 不计入 24/24 分子，也不缩分母（§15.3） |

作废理由（按裁决记录，不再争论）：旧草案用「能看 ≠ 可信」把作答与融合拆成两级，但人类裁决要求 **先校准**——未校准的视觉读数即使结构合法也不入账，因此作答侧与融合侧统一到同一门槛。这与 T5 §6.3「未校准 ⇒ 零增量、不产 appraisal」口径一致，避免 T6 与 T5 对「未校准图像题该怎么办」给出两套答案。


### 8.2 无图时如何降级而不伪造

| question_id | 无图降级模式 | 具体做法 |
|---|---|---|
| `q-c03` 图像主体情绪 | `skip` | 不作答；审计 `image_question_skipped:q-c03` + `reason=visual_evidence_absent` |
| `q-c04` 场景差异 | `skip` | 同上（无参照图与无图同样 skip） |
| `q-c07` 图像可用性 | `text_surrogate` → `q-c07-t` | 改问「用户文本对图像可用性说了什么」，独立题号，`degraded=true` |
| `q-n03` 是否含人脸 | `skip` | 不作答 |
| `q-n04` 安全风险 | `text_surrogate` → `q-n04-t` | 只问「文本是否明确描述现实危险」；`no` **不等于安全** |
| `q-n07` 进展迹象 | `skip` | 不作答（禁止用对话叙述替代图像证据） |
| `q-s03` 信息丰富度 | `skip` | 不作答 |
| `q-s04` 杂乱/复杂度 | `text_surrogate` → `q-s04-t` | 改问「文本信息密度」，题号独立，`degraded=true` |
| `q-s07` 图文一致性 | `skip` | 不作答 |

硬规则：

1. **skip ≠ 中性**：skip 不产生 `appraisal.created`，`visual_status` 保持 `missing`/`unknown`，`confidence` 保持 unknown。
2. **no ≠ 安全**：`no_negative_inference=true` 的替代句，其 `no` /「未提及」只表示「无证据」，不得被下游当作否定结论。
3. **不得凑数**：AC-12 的图像题要求「确实使用同一视觉 handle」；无图时这 9 题在夹具报告中记为 `skipped`，属于**未闭合**，不得用文本答案填满 24/24。因**未校准**而 skip 的图像题同属未闭合，记账按 §15.3（不占分子、不缩分母），也不得用替代句凑数。
4. **不得复用过期 handle**：`expires_at` 到期或 `content_sha256` 变化即视为缺失（`vision_handle_expired`），不得沿用上一轮视觉表示。
5. 替代句**不进入 24 问计数**（`excluded_from_24=true`），题号带 `-t` 后缀，审计必须能看出「这不是原题的答案」。

---

## 9. 与 T5 / T8 的接口

### 9.1 单向依赖（无环）

```text
T6（问题集/判定/受限评价） --发布 appraisal.created--> EventStore(T3) --apply--> T5 reducer --state--> T8 仲裁
        ↑ 只读 question_registry / state 快照                        T5 是 needs/episode 的唯一写者
```

- **T6 只发布事件，不写 needs / episode / intent / STEER**。`needs` 的唯一写入者是 T5 `apply`（含 `source="appraisal"` 的分支）。
- T6 **不 import** T5/T8 内部实现；只依赖 `public/` 契约与事件信封（TR/AGENTS「模块间仅依赖契约」）。
- `question_registry: Map[question_id → [need_id]]` 由本文件 `question_meta.*.need_ids` 提供（T5 §2 已把该表列为 `ReducerContext.question_registry`，归属 T6）。缺表时 T5 拒绝建 episode。

### 9.2 事件 payload 映射

| 来源 | `source` | `probabilities` | `probabilities_source` | `degraded` |
|---|---|---|---|---|
| JEV 24 问（`jevResult` 合格） | `jev` | 候选短语 → 概率（§5） | `model` | `false` |
| 独立 LLM/VLM 受限评价（§7.1） | `jev`（临时；`llm_appraisal` 需 s0601，本轮不落地，见 D2） | 由 §9.3 投影得到 | `model` | `false` |
| 图像题校准未过（§15） | **不发事件** | 无 | 无 | 无（`skip` 不是降级） |
| 超时 / 非法结构 | `deterministic_fallback` | **缺省** | `deterministic_rule` | `true` |
| 人工校准 | `manual` | 人工给定 | `manual` | `false` |

`intent_created` 由 T6 固定写 `false`：intent 由 T8 仲裁后产生，T6 不产出控制意图。若编排层需要在该 payload 上记录「本轮产生了 intent」，必须由 T8 侧回填，不得由 T6 预写 `true`。

### 9.3 受限评价 → payload 的投影（有损，需显式标注）

`appraisalCreatedPayload` 没有 `valence/arousal/need_relevance` 字段（`additionalProperties=false`），而 T5 §5.2 需要 `probabilities` 才能派生 episode。故受限评价按固定投影落到 payload：

```text
p_positive = clamp(valence, 0, 1)
p_negative = clamp(-valence, 0, 1)
p_neutral  = clamp(1 - p_positive - p_negative, 0, 1)
probabilities = {"positive": p_positive, "negative": p_negative, "neutral": p_neutral}
```

- 该投影**有损**（arousal/control/certainty/need_relevance 不在 payload 里），因此这些字段只进本地审计与导出包，**不得假装它们已进入状态**。状态影响仍走 `question_id → need_ids`。
- 三键相加恒为 1（构造保证），满足 §5.1 归一化；仍须执行一次 float64 断言。

### 9.4 与 T8 的边界

- T8 消费 `state` 与已发布的 appraisal 事件；T6 **不回调** T8，也不读取 T8 的决策结果，避免 `T6 ↔ T8` 环。
- T8 不得要求 T6 提供层号/系数/方向：契约层没有这些字段，受限 schema 也禁止（§7.2）。
- `tasks.md` L170 要求 T5 提供「通用 `appraisal_event` reducer，使 T6 的独立语义/JEV 评价和 T8 的合格视觉融合都只是该事件的生产者」——本设计遵守该约束：T6 与 T8 都是生产者，写者只有一个。

---

## 10. 校验（命令与实测输出）

### 10.1 24 问 + 3 替代句 + 6 个评价样本

```powershell
python -c "import json;from jsonschema import Draft7Validator, RefResolver;cp=r'C:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\core\motivation_v2.schema.json';bp=r'C:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\design\t6_question_bank.json';c=json.load(open(cp,encoding='utf-8'));b=json.load(open(bp,encoding='utf-8'));r=RefResolver.from_schema(c);v=Draft7Validator(c['definitions']['jevQuestion'],resolver=r);qs=b['questions'];sc=b['text_surrogates'];e=[(q['question_id'],x.message) for q in qs for x in v.iter_errors(q)];e2=[(q['question_id'],x.message) for q in sc for x in v.iter_errors(q)];av=Draft7Validator(b['appraisal_restricted_schema']);res=[(s['case_id'],s['expect'],av.is_valid(s['payload'])) for s in b['appraisal_restricted_samples']];ids=[q['question_id'] for q in qs];print('questions',len(qs),'unique',len(set(ids)));print('q_errors',len(e),e[:3]);print('surrogates',len(sc),'s_errors',len(e2),e2[:3]);print('type_counts',{t:sum(1 for q in qs if q['type']==t) for t in ['choice','noul','score']});print('samples',res);print('sample_mismatch',[x for x in res if (x[1]=='pass')!=x[2]])"
```

实测输出（Python 3.14.4 / jsonschema 4.26.0，2026-12-12）：

```text
questions 24 unique 24
q_errors 0 []
surrogates 3 s_errors 0 []
type_counts {'choice': 8, 'noul': 8, 'score': 8}
samples [('valid', 'pass', True), ('forbidden_steer_field', 'reject', False), ('out_of_range', 'reject', False), ('unknown_need_key', 'reject', False), ('missing_reason', 'reject', False), ('empty_need_relevance', 'reject', False)]
sample_mismatch []
```

> `DeprecationWarning: jsonschema.RefResolver is deprecated as of v4.18.0` 是 API 弃用提示，不影响本次校验结果；迁移到 `referencing` 库属 T13a 的契约测试工程化事项，不在 T6 范围。

### 10.2 内部一致性（图像题计数、meta 覆盖、K 一致、候选去重、维度覆盖）

```powershell
python -c "import json;bp=r'C:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\design\t6_question_bank.json';b=json.load(open(bp,encoding='utf-8'));qs=b['questions'];m=b['question_meta'];img=[q['question_id'] for q in qs if m[q['question_id']]['image_dependency']=='required'];print('image_questions',len(img),img);print('meta_missing',[q['question_id'] for q in qs if q['question_id'] not in m]);print('meta_orphan',[k for k in m if k not in [q['question_id'] for q in qs]]);print('k_mismatch',[(q['question_id'],m[q['question_id']]['k'],len(q['candidates'])) for q in qs if m[q['question_id']]['k']!=len(q['candidates'])]);print('dup_values',[(q['question_id']) for q in qs if len({c['value'] for c in q['candidates']})!=len(q['candidates'])]);print('needs',sorted({n for v in m.values() for n in v['need_ids']}));print('affect',sorted({a for v in m.values() for a in v['affect_dims']}));print('fallback_refs_ok',all(m[q['question_id']]['fallback'].get('surrogate_question_id') in b['text_surrogate_meta'] for q in qs if m[q['question_id']]['fallback']['mode']=='text_surrogate'))"
```

实测输出：

```text
image_questions 9 ['q-c03', 'q-c04', 'q-c07', 'q-n03', 'q-n04', 'q-n07', 'q-s03', 'q-s04', 'q-s07']
meta_missing []
meta_orphan []
k_mismatch []
dup_values []
needs ['autonomy', 'belonging', 'competence', 'creative_drive', 'curiosity', 'fatigue', 'safety', 'social_need']
affect ['arousal', 'certainty', 'control', 'valence']
fallback_refs_ok True
```

### 10.3 复验（r2：新增 `execution_track` / `requires_calibration` 后）

复验目的只有一个：确认把双轨/校准标注写进 `question_meta` 之后，`questions[]` 仍逐题通过 `jevQuestion`，且 meta 标注本身完整（无缺字段、无非法枚举、`requires_calibration=true` 的集合与 `image_dependency=required` 集合逐题相等）。

```powershell
python -c "import json;from jsonschema import Draft7Validator,RefResolver;cp=r'C:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\core\motivation_v2.schema.json';bp=r'C:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\design\t6_question_bank.json';c=json.load(open(cp,encoding='utf-8'));b=json.load(open(bp,encoding='utf-8'));r=RefResolver.from_schema(c);v=Draft7Validator(c['definitions']['jevQuestion'],resolver=r);qs=b['questions'];m=b['question_meta'];e=[(q['question_id'],x.message) for q in qs for x in v.iter_errors(q)];ids=[q['question_id'] for q in qs];tr={};[tr.__setitem__(m[q['question_id']]['execution_track'],tr.get(m[q['question_id']]['execution_track'],0)+1) for q in qs];calib=sorted(q['question_id'] for q in qs if m[q['question_id']]['requires_calibration'] is True);img=sorted(q['question_id'] for q in qs if m[q['question_id']]['image_dependency']=='required');print('questions',len(qs),'unique',len(set(ids)));print('q_errors',len(e),e[:3]);print('type_counts',{t:sum(1 for q in qs if q['type']==t) for t in ['choice','noul','score']});print('execution_track',tr);print('calib_true',len(calib),calib);print('calib_eq_image',calib==img);print('meta_field_missing',[q['question_id'] for q in qs if 'execution_track' not in m[q['question_id']] or 'requires_calibration' not in m[q['question_id']]]);print('bad_track',[q['question_id'] for q in qs if m[q['question_id']]['execution_track'] not in ('online_choice','offline_pointer','both')]);print('bank_meta_dist',b['meta']['execution_track_distribution'])"
```

实测输出（Python 3.14.4 / jsonschema 4.26.0，2026-12-12，r2）：

```text
questions 24 unique 24
q_errors 0 []
type_counts {'choice': 8, 'noul': 8, 'score': 8}
execution_track {'both': 16, 'offline_pointer': 8}
calib_true 9 ['q-c03', 'q-c04', 'q-c07', 'q-n03', 'q-n04', 'q-n07', 'q-s03', 'q-s04', 'q-s07']
calib_eq_image True
meta_field_missing []
bad_track []
bank_meta_dist {'online_choice': 0, 'offline_pointer': 8, 'both': 16}
```

判读要点：

- `q_errors 0` + `questions 24 unique 24`：24 题仍 24/24 通过，`question_meta` 的新增键**没有**渗进 `questions[]`（否则 `additionalProperties=false` 会立刻报错）。
- `execution_track {'both': 16, 'offline_pointer': 8}`：字典里没有 `online_choice` 键，因为计数为 0（§14.6 已说明「无纯在线题」）；`bank_meta_dist` 显式列出 0，避免读者把「键缺失」误读成「漏标」。
- `calib_true 9` 且 `calib_eq_image True`：9 个图像题与 §3 的 9 题清单逐题相等，无漏标、无多标。
- `meta_field_missing []` / `bad_track []`：24 题全部带两个新字段，且枚举值合法。

对照证据：同一时点复跑 §10.1 的原命令，输出与 draft-v1 完全一致（`questions 24 unique 24` / `q_errors 0 []` / `surrogates 3 s_errors 0 []` / `type_counts {'choice': 8, 'noul': 8, 'score': 8}` / `samples` 6 项与 `expect` 一致 / `sample_mismatch []`）。

### 10.4 校验能证明什么、不能证明什么

- **能**：24 个问题对象在三处独立维度上合法（`jevQuestion` schema + 内部一致性 + `question_meta` 双轨/校准标注完整性）；受限评价 schema 能拒掉 5 类违规并按预期放行 1 类合法样本。
- **不能**：不证明判定质量/准确率（AC-12 明确不以准确率为通过条件）；不证明 35B 真机可跑通（T9/T16）；不证明位置轮换在真实分布上消除了偏差（只有直方图能证明，属 AC-13）。

---

## 11. 不变量

- **INV-T6-1**：判定只在候选集合上产生分布，不存在自由文本答案。
- **INV-T6-2**：`probabilities` 键集合与候选短语逐字相等；`|Σp − 1| ≤ 1e-5`。
- **INV-T6-3**：`choice == argmax(p_canonical)`；平局按 §5.3。
- **INV-T6-4**：Score 的 `E` 由执行侧按 `k = 规范下标` 计算并保留 6 位；判定侧不直接给 `E`。
- **INV-T6-5**：Noul 必须同时给 `yes`/`no` 概率并显式 `choice`。
- **INV-T6-6**：轮换不改变 `question_id`、候选短语、`K` 与 `k` 赋值。
- **INV-T6-7**：T6 不写 `needs`/`episode`/`intent`/STEER，只发布 `appraisal.created`。
- **INV-T6-8**：超 deadline 或 `state_version` 已推进的结果被丢弃，不写状态。
- **INV-T6-9**：无图时图像题 `skip` 或文本替代，绝不伪造；`skip ≠ 中性`、`no ≠ 安全`。
- **INV-T6-10**：评价输出不含层号/系数/向量（schema 收口 + denylist 双层）。
- **INV-T6-11**：一个多模态请求内 `vision_encode_calls == 1`，判定分支只读共享视觉表示，私有 GDN/conv/KV。
- **INV-T6-12**：24 问的 `question_id` 固定，是导出/回放/人工标注的稳定外键（FR-14）。
- **INV-T6-13**（r2）：双轨结果**不得互相替代**——同一 `question_id` 的在线与离线记录各自带 `model_revision` / `head_version`，任一侧缺失就记 `absent_reason`，不得用另一侧的概率填充，也不得把两轨合成「一个 24/24」。
- **INV-T6-14**（r2）：`execution_track` 只存在于 `question_meta`（design 层），不进入 `jevResult`；`jevResult` 增字段须走 s0601，不得就地扩展。
- **INV-T6-15**（r2）：`requires_calibration=true` 的题在 §15.1 五条门槛任一不满足时必须 `skip`——不产事件、不写中性、不占 24/24 分子、不缩分母；`calibration_passed` 只读，T6 不得置位。

---

## 12. 未决项（阻塞实现或需口径确认）

| # | 事项 | 现状 | 影响 |
|---|---|---|---|
| D1 | **在线 24 问预算** | **已裁决（2026-12-12）**：在线跑完 24 题不可行（prefill 8.61–10.2 s/次 vs `join_deadline = t2 + 100ms`）→ 拆两轨：**在线每轮 ≤2 问子集**（只用 choice-token，取自 `execution_track=both` 的 choice/noul 题）+ **离线全量 24 问**（HF BF16 + Pointer/Score 头，逐问秒级可接受）。**子集规则仍未定，需 T9 join 预算约束**：子集必须在 join 窗口内跑完（超出即按 §7.3 超时降级）；单轮题数上限由 T9 实测 per-question 判定耗时反推（≤2 是暂定值）；选题顺序（need 缺口优先 / 固定轮转 / 按 type 配比）待 T9 定 | 实现者不得把离线全量结果当成在线能力；AC-12 的 24 题必须逐条标明跑在哪条轨（§14）；在线子集只覆盖 2/24，报告须显式披露覆盖率 |
| D2 | **`appraisalCreatedPayload.source` 缺「独立 LLM 评价」值** | 枚举只有 `jev` / `deterministic_fallback` / `rule` / `manual`。**需 s0601 提案，本轮不落地**：提案内容 = 追加 `llm_appraisal`（MINOR，只追加枚举值、不删不改既有值）+ 兼容性矩阵补一行 + 反向对照夹具。本轮 T6 实现暂按 `source="jev"` 落，并在审计/导出记 `producer=independent_llm` 以便日后反查 | 未落地前 AC-13 的「来源披露」只能靠审计字段区分；s0601 未批则**不得**在 payload 里塞 `llm_appraisal`（enum 会拒）。本轮不因该缺口阻塞结构产出 |
| D3 | **超时默认值未冻结** | 草案：`jev_timeout_ms = 100`（对齐 `mock/scenarios/appraisal.timeout.json` 与 `join_deadline=t2+100ms`）、`appraisal_timeout_ms = 1200`（外部 HTTP，不在 join 关键路径）。两者与 t5 的 t2 定义耦合，须 T9 实测 | 直接决定「超时算失败还是仍可 join」的分界，以及 AC-14 的 19/20 判据 |
| D4 | **图像题的视觉门槛（原 L-A / L-B 取舍）** | **已裁决（2026-12-12）：先校准**。图像题统一要求校准合格（§15.1 五条门槛），未校准一律 `skip`；原 L-A/L-B 两级之争作废（§8.1 已改写）。`skip` 不产生 appraisal、不写中性、不计入 24/24 | 未校准模型上 9/24 题只能 skip → AC-12「24 问协议与图像链路全部成功」本轮只能记为**部分覆盖（15/24 已执行 + 9 skip）**，不得声明通过；校准合格后须重跑这 9 题才能试图闭合 AC-12 |
| D5 | **`attempt_index` 的持久化位置** | 位置均衡依赖 `attempt_index` 连续计数；草案未定它存在 T3 事件存储还是 T6 内存 | 跨进程重启后计数可能回退，均衡性只在单进程内核成立；直方图证据需注明生命周期 |
| D6 | **noul 平局取 `no` 是否与「yes 显式」冲突** | 草案解读：不冲突——「显式」指不得省略 yes 概率，平局取 no 是判定策略（正向断言需严格多数） | 若人类希望平局时 abstain（不给 choice），则 `jevResult` 的 `allOf` 需要允许 noul 无 choice，属 schema 变更 |
| D7 | **`target_relevance` 无处落地** | T5 §12 待裁决 4 已指出 `appraisalCreatedPayload` 无 `control`/`target_relevance`。本设计的 `goal_state`（促进/受阻）是 `target_relevance` 的自然来源，但 payload 无字段可承载 | episode 的 control/target_relevance 仍是凭空常量，AC-3 证据链不完整；需 s0601 或改用 `need_relevance` 派生 |
| D8 | **温度与校准口径** | 草案 `temperature=1.0`、`calibration_version=null`、未标定时 `head_version="uncalibrated"`。AC-12 要求记录温度，未要求温度已标定 | 若 T9 选用带温度缩放的头，`calibration_version` 必填，本文件的 `null` 默认值需同步收紧 |
| D9（r2 新增） | **校准门槛的字段来源与替代句边界** | 门槛依赖 `visualEvidence` 的 `calibration_passed` / `calibration_registry_version` / `evaluation_set_version` / `expires_at`（schema 在 `calibration_passed=true` 时已强制后三者存在）与 T5 的 `visual_zero_epoch`。未定：① 评估集版本由哪份清单背书（T10 视觉校准流程未定稿）；② 「有图但未校准」是否允许改问 `q-xx-t` 文本替代句（默认**不**启用） | ① 未定则门槛第 3 条只能做「存在且非空」的弱校验；② 未定则替代句只服务「无图」场景，不得用来绕过校准。两项都不阻塞本轮结构产出，影响 T6 实现与 AC-12 复跑口径 |

---

## 13. 三段交接

### (1) 工程过程

1. 读取 `contracts/core/motivation_v2.schema.json` 的 `jevQuestion` / `jevResult`（含 `additionalProperties=false`、三种 type 的 `allOf` 必填差异、noul 的 `probabilities{yes,no}` 硬约束）。
2. 读取 `contracts/core/motivation_v2_ext.schema.json` 的 `appraisalCreatedPayload` / `visualEvidence`（确认降级 payload 可缺 `probabilities`、视觉融合权重上限）。
3. 读取 `spec.md` FR-5 / AC-4 / AC-12，`tasks.md` Task 6（TR-6.1/6.2/6.3），`errors.md`（`jev_unavailable` / `jev_invalid_output` 的重试类）。
4. 读取 `c:\CX-S\.trae\documents\20261212_模块0_动机v2_BF16加载探针.md`，取 choice-token 一致性、label token id、Pointer 头资源与 prefill 延迟四项事实（§2）。
5. 核对既有夹具形状：`mock/scenarios/appraisal.timeout.json`、`appraisal.invalid_json.json`、`ext/payload.appraisal_created.json`、`runtime/visual_handle.schema.json`、`core/needs_catalog.md`。
6. 对照同族草案 `t5_reducer.md`（`question_registry` 归属、`appraisal_state_version_stale`、§6.1 视觉七道闸）与 `t4_affect_mapping.md`（禁止下发系数）确定接口边界。
7. 产出 `t6_question_bank.json`（24 问 + 3 替代句 + 受限 schema + 6 样本），两次修正后通过 jsonschema 校验（首次 3 个替代句因携带 `derived_from`/`meta` 注解被 `additionalProperties=false` 拒绝 → 改为纯 `jevQuestion` 对象 + 平行 `text_surrogate_meta`）。
8. 产出本文件，并把 §10 的两条命令与原始输出原样落盘。
9. （r2）读取人类 2026-12-12 裁决（双轨并行对照 + 视觉先校准），据此确定改动边界：只动本文件与 `t6_question_bank.json` 的 `meta`/`question_meta`，`questions[]` 仍是纯 `jevQuestion`，schema / mock / `public/` / 源码零改动。
10. （r2）在 `question_meta` 为 24 题补 `execution_track`（`both` 16 / `offline_pointer` 8 / `online_choice` 0）与 `requires_calibration`（9 个图像题 `true`，与 `image_dependency=required` 集合逐题相等）；在 `meta` 补 `bank_revision` / `dual_track_note` / `execution_track_*` / `requires_calibration_*` / `dual_track_report_ref` / `calibration_gate_ref`。
11. （r2）改写 §8.1（L-A/L-B 作废 → 校准门槛）、新增 §14 双轨对照表与 §15 校准门槛、更新 §12（D1/D2/D4 重写 + 新增 D9）、补 §11 的 INV-T6-13~15，并复跑校验把输出落入 §10.3。

### (2) 交接状态

| 项 | 状态 |
|---|---|
| 24 问题集（结构 + 分布 + need/affect 覆盖） | **已闭合**（schema 24/24；r2 复验仍 24/24，`q_errors 0`） |
| 候选短语与顺序轮换规则 | **已闭合**（设计层；均衡性证据待 AC-13 直方图） |
| `jevResult` 数值口径（归一化/argmax/平局/E 6 位/noul 显式） | **已闭合**（设计层） |
| 独立语义评价受限 schema 与回退规则 | **已闭合**（schema + 6 样本实测） |
| 无图降级策略 | **已闭合**（9 题逐题标注：6 skip / 3 文本替代） |
| `question_meta` 双轨/校准标注 | **已闭合**（r2：24 题全覆盖、枚举合法、9 个 `requires_calibration` 与图像题集合相等；见 §10.3） |
| 双轨对照表（§14） | **已闭合**（设计层：字段、比较口径、缺轨记账、落点齐备；无实测数据） |
| 校准门槛（§15） | **已闭合**（设计层：5 条门槛 + `skip` 语义与记账；字段来源与替代句边界留 D9） |
| 与 T5/T8 接口 | **已闭合**（单向发布，投影规则有损已显式标注） |
| T6 实现 | **未开始**（依赖 T5 落地、T9 的 join 预算与 D3 超时值） |
| D1–D9 | **部分裁决**：D1/D4 **已裁决**（双轨 / 先校准，细则待 T9/T10）；D2 **需 s0601，本轮不落地**；D3、D5–D9 **未闭合** |
| AC-12 的最终验收 | **当前不可判定**（需 T9 真机 24 问 + 视觉调用计数；且未校准模型上 9 题只能 skip，本轮最多记 15/24 部分覆盖） |

### (3) 最终结果

- **产出物**：`contracts/design/t6_jev_questions.md`（本文件，r2）、`contracts/design/t6_question_bank.json`（`bank_revision = r2-2026-12-12`）。
- **验证结论（draft-v1）**：24/24 问题通过 `motivation_v2.schema.json#/definitions/jevQuestion`（jsonschema 4.26.0 / Python 3.14.4，0 error）；3/3 文本替代句通过；受限评价 6 个样本 6/6 与 `expect` 一致（1 pass / 5 reject）；内部一致性 7 项全绿（图像题 9、meta 双向覆盖、K 一致、候选无重复、8 need 全覆盖、4 情绪维度全覆盖、替代句引用可解析）。
- **验证结论（r2 复验，§10.3）**：24/24 仍通过（`q_errors 0`）；`execution_track` 分布 `{both: 16, offline_pointer: 8}`、`bank_meta_dist` 显式含 `online_choice: 0`；`requires_calibration` 9 题且与 `image_dependency=required` 集合逐题相等；`meta_field_missing []`、`bad_track []`；§10.1 原命令复跑输出与 draft-v1 完全一致。
- **未验证**：无实现代码；无 35B 真机证据；无双轨实测数据（§14 的 Δp/Δargmax 表格只有口径与占位示例，**没有任何数值结论**）；无 position-histogram；`E` 与 `choice` 的断言逻辑未被执行（只有口径定义）；未校准模型上 9 个图像题的 skip 记账只在设计层定义（§15.3），未跑过真实夹具。
- **回退锚点**：两个文件均为新增/draft，回退不影响任何既有契约、mock 与源码；r2 的回退是把两个文件恢复到 draft-v1（`question_meta` 去掉两个新键、`meta` 去掉 r2 键、本文件恢复 §8.1 旧表并删除 §14/§15）。
- **GN-004**：本次为 subagent 分支执行，未拉取 GN-004 独立审查；主线程在合流前应对本文件与 `t6_question_bank.json` 执行 GN-004 或人工替代审查。

---

## 14. 双轨并行与对照表（2026-12-12 裁决落地）

### 14.1 两轨定义（并行，不互相替代）

| 项 | 在线轨 | 离线轨 |
|---|---|---|
| 运行时 | Strata 引擎 + GGUF（`Q4_K_XL` 权重 + `mmproj-F16.gguf`） | HF `transformers` + BF16 safetensors（引擎不吃 BF16，见探针 §5.7） |
| 判定路径 | choice-token：取 label token 的 logits → softmax → 回映规范顺序（§4.3） | Pointer/Score 头：候选短语向量（choice/noul）或等级向量（score，`k=0..K−1`）→ softmax |
| 覆盖范围 | 每轮 **≤2 题**子集（取自 `execution_track=both`，见 D1） | **全量 24 题** |
| `execution_track` 取值 | `both` 的在线侧 | `offline_pointer`（score 8 题）+ `both` 的离线侧 |
| `model_revision` | GGUF 构建指纹，**必须**含量化标签与源 revision（形态示例 `qwen3.6-35b-a3b/q4_k_xl@<src-rev>`） | HF 仓库 revision + safetensors 分片 sha256 摘要（形态示例 `hf:<rev>/sha256:<digest8>`） |
| `head_version` | `choice_token/<label_set>`（如 `choice_token/space-a-d`；未标定追加 `@uncalibrated`） | `pointer_h<params>@<weights_sha256>`；score 题用 `score_h<params>@<weights_sha256>` |
| 温度 | `temperature` 必填（§5.6，首版 1.0） | 同 |
| 用途 | 在线即时判定（join 窗口内） | 离线全量夹具 / 评测 / 复核 |

**四个不得**：① 不得把两轨合成「一个 24/24」；② 不得用同一 `head_version` 字符串标注两轨；③ 不得用在线结果回填离线（或反之）；④ 不得据两轨差异自动改判（择一须人类裁决）。

### 14.2 对照记录放在哪（`jevResult` 不能加字段）

`jevResult` 是 `additionalProperties=false` 的 public 契约，**不得**在它里面加 `execution_track`。轨道标注写在与事件信封/审计/导出记录同一层：

| 位置 | 内容 |
|---|---|
| `jevResult` | 只放契约既有字段（`question_id/type/probabilities/choice/score_expected/confidence/model_revision/head_version/prompt_version/calibration_version/temperature/elapsed_ms/degraded`） |
| 审计行 / 导出 JSONL | `execution_track` + 两轨各自的 `model_revision`/`head_version` + `prompt_sha256` + `rotation_offset` + `absent_reason` |

若将来确实要把轨道写进 `jevResult`，须走 s0601（MINOR），不得就地扩展（INV-T6-14）。

### 14.3 同题同候选的对照表（列定义）

**硬约束**：对照 run 必须**固定同一 `rotation_offset`**（此 run 内禁用 `attempt_index` 轮换），使两轨的 `prompt_sha256` 完全一致；否则位置效应会混进差异里，无法归因。

| 列 | 口径 |
|---|---|
| `question_id` | 固定外键（INV-T6-12） |
| `execution_track` | `both` / `offline_pointer` |
| `K` / `candidate_order` | 规范顺序；两侧候选短语集合必须逐字相同 |
| `p_online[k]` / `p_offline[k]` | 各自 softmax 后**回映到规范顺序**的概率（§6.1），float64，记录 9 位有效数字 |
| `argmax_online` / `argmax_offline` | 各自 argmax 对应的候选短语（noul 为 `yes`/`no`） |
| `argmax_agree` | bool；两侧短语相同为 `true` |
| `Δp_max` | `max_k abs(p_online[k] − p_offline[k])` |
| `E_online` / `E_offline` / `ΔE` | 仅 score 题；6 位小数；`ΔE = abs(E_online − E_offline)` |
| `tie_online` / `tie_offline` | 各自 `tie_at_max`（§5.3） |
| `absent_reason` | 任一侧缺失时必填（§14.5） |
| `revision_pair` | `(model_revision, head_version)` × 2，逐侧独立 |

占位示例（**不是实测数据**，只示范填法）：

```json
{"question_id": "q-c01", "execution_track": "both", "K": 4,
 "candidate_order": [0, 1, 2, 3], "rotation_offset": 0, "prompt_sha256": "<same-for-both-tracks>",
 "p_online":  [0.61, 0.22, 0.11, 0.06], "p_offline": [0.58, 0.24, 0.12, 0.06],
 "argmax_online": "继续深入", "argmax_offline": "继续深入", "argmax_agree": true,
 "delta_p_max": 0.03, "E_online": null, "E_offline": null, "delta_E": null,
 "tie_online": false, "tie_offline": false, "absent_reason": null,
 "revision_pair": [["qwen3.6-35b-a3b/q4_k_xl@<src-rev>", "choice_token/space-a-d"],
                   ["hf:<rev>/sha256:<digest8>", "pointer_h1.05M@<weights_sha256>"]]}
```

### 14.4 比较口径（只记录差异，不判优劣）

允许输出的统计（按 `choice`/`noul`/`score` 分组，且**必须**标注 `samples=<n>`）：

- `Δp_max` 的 min / median / max；
- `argmax_agree` 的比例（描述性一致率）；
- score 题的 `ΔE` 的 min / median / max。

**禁止**：写「在线更准 / 离线更准」；把 `argmax_agree` 叫准确率、精确率、F1；用两轨差异做加权融合；在没有人工标注时给任何精度结论。依据：AC-13「无标注数据时只报告基线与人工修正，不声称准确率」，且本设计的实测只有 **n=1**（同一 44-token prompt 上 `max|Δp| = 2.79e-5`，space A–D，见 §2）。

**差异 → 待查清单**（阈值暂定，只用于抓结构性不一致，不用于判精度）：

| 触发 | 含义 | 唯一允许的处置 |
|---|---|---|
| `argmax_agree=false` | 两侧 top1 不同 | 人工复核 + 固定同 offset 重跑 + 检查 label token id 与头权重版本 |
| `Δp_max > 0.10` | 分布形态明显不同 | 同上；另查是否一轨退化为近均匀（信息不足） |
| `ΔE > 0.50`（score） | 期望偏移超过半档 | 同上；另查等级 `k` 赋值两侧是否一致 |

量级说明：探针单例的 `max|Δp|` 是 2.79e-5，与 0.10 差三个数量级 —— 所以 0.10 只能当「结构性异常」的粗筛，不能当精度判据。

### 14.5 缺轨 / skip 的记账（禁止用 0 或均匀分布占位）

| 情形 | `p_*` | `absent_reason` |
|---|---|---|
| 该题未进入在线子集（>2 题/轮） | `null` | `not_in_online_subset` |
| 在线 join 超时（§7.3） | `null` | `join_timeout` |
| 离线未跑 | `null` | `offline_not_run` |
| 图像题校准未过（§15） | 两侧均 `null` | `calibration_skipped` |
| 无图 / handle 过期 | 两侧均 `null` | `visual_absent` |

汇总必须给三个数，**分母固定 24**：双轨齐备 / 单轨 / 双缺。不得只统计有结果的题——那会把覆盖率洗掉。

### 14.6 `execution_track` 分布与在线子集

| `execution_track` | 题数 | question_id | 理由 |
|---|---|---|---|
| `both` | 16 | `q-c01`–`q-c08`（8）、`q-n01`–`q-n08`（8） | K=4 / K=2，label A–D（及 A/B）已在探针实测；两轨都能出**合法分布** |
| `offline_pointer` | 8 | `q-s01`–`q-s08`（8） | K=5：在线 label E 未实测，且 `E = Σ(k·p_k)` 需要 5 档全分布，单标签 argmax 不够 |
| `online_choice` | 0 | — | 当前**没有**「仅在线出结果」的题：在线结果一律要与离线同题对照，不得作为唯一来源 |

**在线子集的取法**（受 D1 的 T9 预算约束）：候选池 = `execution_track=both` 且有可用结果的题（图像题还需过 §15），每轮取 ≤2 题。**未定**：选题优先级、轮转方式、是否按 need 缺口优先 —— 归 T9 的 join 预算一并定（D1）。

### 14.7 落点

- 建议产物：`data/reports/motivation_v2/t6_dual_track/<run_id>.jsonl`（一行一条 `question_id` × `execution_track`）+ 同目录 `<run_id>.md` 摘要。均为离线产物，**不进 `public/`**，不改任何契约。
- 每条记录带 `run_id` / `started_at` / `bank_version` / `bank_revision` / `rotation_offset` / `prompt_sha256` / 两侧 `(model_revision, head_version)`。
- 摘要必须包含 §14.4 的允许统计 + §14.5 的三个覆盖数 + 一句固定声明：「无人工标注，以上为两轨一致性描述，不是准确率」。

---

## 15. 校准门槛（图像题作答前置）

### 15.1 五条硬门槛（fail-closed）

| # | 条件 | 字段 / 来源 | 失败审计标签 |
|---|---|---|---|
| 1 | `visual_status == "calibrated"` 且 `calibration_passed == true` | `visualEvidence`；`calibration_passed` **只能服务端置位**，请求方自封视为伪造（`mock/README.md` 同口径） | `visual_not_calibrated` |
| 2 | registry 版本受信 | `calibration_registry_version ∈ visual_trust.registry_versions`；`fixture:` 前缀仅在 fixture 环境信任 | `visual_registry_untrusted` |
| 3 | 评估集版本匹配 | `evaluation_set_version` 存在、非空，且等于 registry 记录中该版本的评估集版本（`calibration_passed=true` 时 schema 已强制该字段存在） | `visual_eval_set_mismatch` |
| 4 | 未过期 | `now < expires_at`（**相等视为过期**） | `visual_evidence_expired` |
| 5 | 未归零 | `visual_zero_epoch` 在证据签发后未递增（T5 §6.4） | `visual_zeroed` |

附加前置（不属于校准，但缺了同样不能作答）：

| 前置 | 判据 | 失败标签 |
|---|---|---|
| 视觉可用 | `vision_handle` 存在且未过期、`content_sha256` 与本请求图像一致、本请求 `vision_encode_calls == 1` | `visual_evidence_absent` / `vision_handle_expired` |

- 门槛 1/2/4/5 的标签**复用** T5 §6.1 的 reason 词表（不新造同义词）；门槛 3 的 `visual_eval_set_mismatch` 是 T6 侧新增的**审计标签**（不是 `errors.md` 的错误码），与 T10/T5 对齐后再统一。
- 签名验签与权重上限（T5 七道闸的第 4/6 条）属**融合侧**；T6 门槛是其必要子集，**不替代**之：过 T6 门槛只代表「允许作答」，不代表「可作为视觉证据被有界融合」。

### 15.2 判定顺序（伪代码）

```text
def image_question_verdict(q, ctx):
    if q.image_dependency != "required":
        return ALLOW                                  # 非图像题不受此门槛约束
    handle = ctx.vision_handle
    if handle is None or not (ctx.now < handle.expires_at):
        return SKIP("visual_evidence_absent")          # 或 vision_handle_expired
    if handle.content_sha256 != ctx.request_image_sha256 or ctx.vision_encode_calls != 1:
        return SKIP("visual_evidence_absent")          # 复用过期 handle / 二次编码都不许
    ev = ctx.visual_evidence                            # visualEvidence，服务端签发的只读快照
    if not (ev.visual_status == "calibrated" and ev.calibration_passed is True):
        return SKIP("visual_not_calibrated")
    if ev.calibration_registry_version not in ctx.visual_trust.registry_versions:
        return SKIP("visual_registry_untrusted")
    if not ev.evaluation_set_version or ev.evaluation_set_version != ctx.registry_eval_set_version:
        return SKIP("visual_eval_set_mismatch")
    if not (ctx.now < ev.expires_at):
        return SKIP("visual_evidence_expired")
    if ctx.visual_zero_epoch_at > ev.issued_at:
        return SKIP("visual_zeroed")
    return ALLOW
```

`SKIP` 一律**不**进入 §5 的概率计算，也不进入 §7.3 的降级分支——skip / timeout / invalid 是三种不同结果，不得互相顶替。

### 15.3 `skip` 的语义与记账

| 项 | 规则 |
|---|---|
| 事件 | 不产生 `appraisal.created`；没有 `probabilities` 可缺；`degraded` 不置 `true`（无事件可标） |
| 状态 | `needs` / `episode` / `visual_status` 不变；`confidence` 保持 unknown（**不得**写 0.5、不得写中性） |
| 审计 | `image_question_skipped:<question_id>` + `reason` + `question_id` + `visual_status` + `calibration_registry_version`（可为 null）+ `evaluated_at` |
| 计数 | 计入 `skipped[]`；**不占 24/24 的分子，也不缩分母** |
| 报告格式 | 有 skip 时固定写「已执行 N/24，skip M（逐条列 `question_id` + `reason`）」，且 N + M = 24 |
| 24/24 的定义 | 仅当 24 题**全部执行**且各自通过 §5 口径时才能声明；**禁止**写「15/15 全通过」或「24/24（含 9 skip）」 |

与 AC-12 的关系：AC-12 的 Pass Condition 是「24 问协议与图像链路全部成功」。有 skip 时记**部分覆盖**（未校准模型上的预期是 15/24 已执行 + 9 skip），AC-12 **未通过**，状态为「当前不可判定 / 未闭合」，不得用部分覆盖冒充通过；校准合格后重跑 9 题并全绿，才具备闭合条件（还需 T9 的视觉调用计数证据）。

### 15.4 与其他模块的边界

- **T5**：skip 完全走 T5 §6.3 的既有口径（缺失保持 unknown、零增量、不产 appraisal）；T6 不新建状态分支，也不写 `needs`。
- **T10**：校准执行、registry 台账与 `calibration_passed` 置位归 T10；T6 只读，**不得**写该字段（INV-T6-15）。
- **T8/T9**：skip 结果不得触发 intent / STEER；若在线子集内全是 skip，该轮 JEV 覆盖记为 0 并在时间线显式记录（既不是超时，也不是失败），供 AC-12 / AC-14 的统计区分。

### 15.5 未闭合

- 评估集版本由哪份清单背书（D9①）——未定则门槛 3 只能做「存在且非空」的弱校验。
- 「有图但未校准」是否允许改问 `q-c07-t` / `q-n04-t` / `q-s04-t` 文本替代句（D9②）——默认**不**启用，替代句只服务「无图」场景。
- 有效期判定依赖可信时钟（T5 §12 待裁决 3），门槛 4 的精度受其约束。

> r2 收尾：§14 / §15 是本轮裁决的落地产物；§12 的 D1 / D2 / D4 / D9 与本两节同源，改动时须同步，避免「正文一套、未决项另一套」。

