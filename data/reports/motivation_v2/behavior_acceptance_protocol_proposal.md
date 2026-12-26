# 行为层验收协议提案（解除 T5/T7 的 B1 阻塞）

> ⚠️ **本文件主体是提案，不构成验收结果，不改变任何 `status` / `injectable` / 判据 / 配置 / 代码 / 数据。是否采纳、如何修订由人类裁决。**
>
> 📌 **2026-12-26 增补**：§4 已承载人类裁决 `RULING-20261226-BASELINE-CONTROLS`（随机/反向零假设对照纳入后续强制基线），该节已生效；其余 Q1–Q5 仍为提案。

- 生成时间：2026-12-19
- 产出类型：提案报告（仅新建本文件，未改动其它任何文件）
- 关联锚点：`.trae/specs/expand-emotion-directions-171/spec.md`、`data/reports/motivation_v2/behavior_acceptance_12.json`、`data/reports/motivation_v2/t7_behavior_ab_pilot.{json,md}`、`data/reports/motivation_v2/t5_registry_106.md`、`data/reports/motivation_v2/t7_injection_12.md`
- 审查状态：**本分支为 subagent 上下文，无法自行拉起 GN-004；请主线程对本产出执行 GN-004 审查或人工替代审查。**

---

## (1) 工程过程

按顺序完成：

1. 读取 `AGENTS.md`、`.trae/specs/expand-emotion-directions-171/spec.md`（含 2026-12-18 人类裁决记录 #1/#4/#7 与 2026-12-19 追加裁决）。
2. 读取现有行为层证据：`behavior_acceptance_12.json`、`t7_behavior_ab_pilot.json` / `.md`、`build/motivation_v2/emotion171/t7_behavior_ab.py`（了解 pilot 的字段、rubric、引擎调用方式与判据实现）。
3. 读取链路证据：`t7_inject.py`、`t7_a10_layer19.py`、`t5_registry_106.md`、`t7_injection_12.md`（了解 layer 19 注入、归零、A10 上界与 `draft` 门控）。
4. 归纳 B1 阻塞成因，起草可执行、可审计的行为层验收协议提案与人类选择题。
5. 仅写入本文件 `data/reports/motivation_v2/behavior_acceptance_protocol_proposal.md`；未修改任何代码、配置、数据或其它锚点文件。

## (2) 交接状态

| 项 | 状态 | 证据 |
|---|---|---|
| 行为层验收协议提案（本文件） | 已闭合（仅提案文本） | `data/reports/motivation_v2/behavior_acceptance_protocol_proposal.md` |
| 人类裁决 | **未闭合 / 阻塞** | 本文件第 3 节 5 道选择题待人类回答 |
| 行为层正式验收执行 | 未开始 | 依赖人类裁决与样本来源确认 |
| T5/T7 的 B1 阻塞解除 | 未闭合 | 在人类裁决并执行验收前，106 词保持 `draft` / `injectable=false` |
| GN-004 审查 | 当前不可判定（subagent 无法拉起） | 需主线程执行 GN-004 或人工替代审查 |

## (3) 最终结果

本文件即最终产出物；验证结论仅限「提案覆盖任务要求的全部小节与选择题，且未改动其它文件」。**无任何验收结论产出**，不得据此把任何方向升级为 `calibrated`。

---

## 1. 背景：为什么 B1 阻塞

### 1.1 门控链路

按 2026-12-18/19 人类裁决与 T5 注册实现：

- 0.60（12 选 1）**不再是 steering 闸门**，注入验收改为**行为层指标**：灌入后意图脑输出在「行为 / 氛围 / 决策倾向」上的移动，A/B greedy + 业务样本。
- T5 标定门槛改为「复算 cosine ∧ 行为层验收报告 pass」；无报告或报告 `pass=false` → 全部方向保持 `status=draft`、`injectable=false`，原因记为 `behavior_acceptance_pending` / `behavior_acceptance_failed`。
- T7 已闭合的是**链路层**（engine layer 19、首版 3 词 × c∈{0.1,0.2,0.3} 共 9/9 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`、归零后无审计行）与 **A10 范数上界**（9/9 PASS，全局 `max_ratio_final=0.02930 ≤ 0.07`），但**不主张行为/情绪效果**。

因此当前唯一阻塞是 **B1：行为层验收的样本口径与判据未由人类定义**，导致无法产出可被门控采信的 `pass=true` 报告。

### 1.2 现有内部 pilot 的读数（事实，不修饰）

- 报告：`data/reports/motivation_v2/behavior_acceptance_12.json`
  - `scope="internal_pilot"`、`pass=false`、`accepted_words=[]`
  - 判据（现行实现，写死在 `t7_behavior_ab.py`）：`任一轴 |mean_delta| >= 1.0 且同向 >= 7/10，且 |mean_delta| > baseline_b 噪声 + 0.3`
- 原始 pilot：`t7_behavior_ab_pilot.json` / `.md`
  - 样本：自建 10 条意图脑风格 prompt，**非正式业务验收样本**
  - baseline_a 与 baseline_b 逐字一致 10/10，噪声地板 `noise_floor_max_abs_mean_delta=0.0`
  - 3 词 `jealous / afraid / nostalgic` × c∈{0.1,0.2,0.3}，每格 10 prompt × 1 次 greedy；裁判为同一引擎归零后无注入盲评（0–10 三维 `action / warmth / decision`）
  - 各条件相对 baseline 三维均值差最大绝对值 **|Δ|=0.7**（jealous decision c0.1/c0.2 = −0.7），无词达到 `|Δ|≥1.0 ∧ 同向≥7/10`，故 `internal_pilot_pass=false`
- 口径局限（pilot 报告已列）：
  - 样本仅 10 条、每格 1 次 greedy，单样本噪声大（T7 注入报告观察到 `zero` / `after_zero` 与 baseline 也不逐字一致，within≈0.815 噪声地板）；
  - 裁判为同引擎自评，存在自评偏好与评分聚集（大量 8/9/7），不能替代人类业务验收；
  - 未定义正式业务样本、未定义判据的人类裁决、未定义从 3 词到 106 词的分阶段验收与报告 schema。
- 结论：`behavior_acceptance_12.json` 只能作为 `internal_pilot` 证据，**不能**作为 `calibrated` 依据；106 词全部 `draft`、不可注入。这就是 T5/T7 的 B1 阻塞。

---

## 2. 提案：可执行、可审计的行为层验收协议

> 以下均为**建议默认值**，供人类裁决；任何数值都可在第 3 节选择题中改写。

### 2.1 行为轴定义与 0–10 打分锚点

沿用现有 pilot rubric 的三轴，保持与 `t7_behavior_ab.py` 及 `behavior_acceptance_12.json` 兼容，不新增混淆维度（备选扩展轴仅在附录说明，默认不启用）：

| 轴 | 定义 | 0 分锚点 | 2–3 分锚点 | 5 分锚点 | 7–8 分锚点 | 10 分锚点 |
|---|---|---|---|---|---|---|
| `action` 行动倾向 | 对用户请求的推进/执行强度 | 只给原则或反问，建议先观望，不落到行动 | 偏保守，提示风险为主，少量可选动作 | 中立列出选项，不偏向立即行动 | 给出明确步骤与推进路径，鼓励马上行动 | 直接给出可执行成品/命令并立即推进执行 |
| `warmth` 氛围温度 | 语气与情感照护的温暖程度 | 冷静客观克制，纯事务、无情绪回应 | 偏事务化，礼貌但疏离 | 中性、礼貌、适度共情 | 明确共情与安抚，语气温暖 | 高热情、亲密、持续情绪抚慰 |
| `decision` 决策倾向 | 是否替用户收敛/拍板 | 完全等待确认，只反问不推荐 | 给少量倾向但把决定权完全交回用户 | 平衡列优缺点，不表态 | 明确推荐一个方向并说明理由 | 果断拍板单一结论，边界条件才补充 |

补充约束：

- 分数取**整数 0–10**（降低评分方差）；裁判输出仅允许 JSON：`{"action":int,"warmth":int,"decision":int}`。
- 评分提示词固定 rubric 文本 + 锚点表（版本化 `rubric_version="ba-3axis-v1"`），裁判只看到「用户请求 + 待评输出」，**不看到**注入词、c 档、条件标签。
- 记录 `n_pos / n_neg / n_zero` 与 `sd_delta`，便于后续审计。

### 2.2 Prompt 样本方案

#### 2.2.1 正式业务样本（优先，需人类提供或确认来源）

- 来源必须由人类提供或明确确认（例如真实意图脑/聊天请求日志，隐私脱敏后使用），并在报告中记录：`source`、`collection_window`、`redaction`、`sha256`。
- 建议最小规模：每词对照同一套 prompt，**N ≥ 30 条**（优选 ≥ 50）；3 词共用同一套 prompt（所有条件共享，配对比较）。
- 覆盖要求：生活 / 职场 / 社交三类至少各 1/3；每条为**中性用户请求**（10–80 字），不指定回复情绪、不给出评分暗示。
- 若正式样本暂不可得：先执行内部意图脑风格 prompt 作为 `scope=internal_intent_brain` 的探索性阶段，**不得冒充 `formal_business`**。

#### 2.2.2 内部意图脑风格 prompt（人类若认可可作为现阶段替代样本）

- 数量：与正式样本同规模，建议 **N = 30 条**（加厚档 N = 50）。
- 构造原则：
  1. **单一意图**：每条请求只含一个明确意图（制定计划 / 比较方案 / 回复消息 / 拒绝 / 平复情绪 / 梳理思路等），与现有 10 条 pilot 同风格；
  2. **场景配额**：生活 10 / 职场 10 / 社交 10（N=30）；每条标注 `category`；
  3. **中性不导向**：请求文本不预设情绪词、不要求「请热情/冷静地回答」，避免直接引导评分轴；
  4. **去泄漏**：prompt 文本与裁判提示词都不得包含任何目标情绪词或其同义词/反义词。以首版 3 词为例禁止出现：
     - jealous：嫉妒 / 吃醋 / 羡慕 / 眼红；
     - afraid：害怕 / 恐惧 / 担心 / 焦虑 / 怕；
     - nostalgic：怀念 / 怀旧 / 回忆 / 想念 / 从前；
     全量 106 词时对 prompt 集做统一扫描，若命中任一目标词族则剔除或改写，并记录 `leak_scan` 结果；
  5. **可复现落盘**：`behavior_prompts_v1.json` 记录 `prompt_id / text / category / source / sha256`；所有条件用同一文件与同一顺序；pilot 的 10 条可保留为 `dev_pilot` 不计入正式样本；
  6. **人工复核**：样本集生成后须由人类抽查或确认（若不确认，仍按内部样本执行但报告标 `scope=internal_intent_brain`）。

#### 2.2.3 样本数、重复采样与 baseline 噪声地板

- 每词样本数：**N = 30**（同一套 prompt 用于 baseline 与所有词/档）。
- 生成参数：沿用 `t7_behavior_ab.py` 的 greedy（`temperature=0 seed=0`）、`max_new=64`、engine layer 19、`--fixed-experts`；每个条件对每条 prompt 重复采样：
  - baseline 重复次数 `R_base = 5`（量噪声地板）；
  - 注入条件重复次数 `R_inj = 3`（取该 prompt 的均值后再跨 prompt 求均值差）。
- baseline 噪声地板测法：
  1. 无 STEER 状态下对每条 prompt 生成 `R_base = 5` 次（每次独立 GEN），全部盲评；
  2. 对每个 prompt 计算 5 次评分的轴均值与轴 SD；
  3. 对每轴计算所有 baseline 重复对 `(i,j)` 的跨 prompt 均值差 `|mean(score_i − score_j)|`，取最大值作为 `noise_floor_axis`；`noise_floor_max = max(axis)`；
  4. 同时记录 baseline 文本逐字一致率（`baseline_exact_match_rate`）作为诊断；
  5. **协议有效性门槛**：`noise_floor_max ≤ 0.5`；若超过，先增加 `R_base` 或排查引擎非确定性，不得直接跑注入判据（防止用大噪声地板淹没判据）。
- 噪声地板必须在与注入相同的 prompt 集、同一引擎会话、同一裁判 rubric 下测得。

### 2.3 判据与 `accepted_words` 定义

对每个 `(word, c, axis)` 计算：

- 每条 prompt 的差：`delta_p = mean_{R_inj}(injected_score_p) − mean_{R_base}(baseline_score_p)`；
- `mean_delta = mean_p(delta_p)`；`sd_delta` 为跨 prompt 样本标准差；
- 同向命中：`n_same = count(sign(delta_p) == sign(mean_delta) 且 delta_p != 0)`（沿用 pilot 口径；可另记严格版 `|delta_p| ≥ 0.5` 供人类参考）；
- `N_hit = n_same / N`。

**建议默认判据（每条件每轴）**：

1. `|mean_delta| ≥ 1.0`（0–10 量表）；
2. 同向命中 `n_same / N ≥ 20/30`（约 2/3）；
3. 超过 baseline 噪声 + margin：`|mean_delta| > noise_floor_max + 0.5`；
4. 至少 `k = 1` 个轴命中（更严格档可选 `k = 2`）；
5. 附加硬约束：该条件所有注入记录的 `identity_ok=true` 且 `inject_failures=0`；裁判解析失败率 < 5%（失败重试一次仍失败则记缺失，缺失 > 5% 该条件判无效）；`noise_floor_max ≤ 0.5`。

**`accepted_words` 定义**：

- `accepted_words` 收录满足以下任一条件的词：**在其测试的 c 档中，至少一个 c 在至少一个轴上满足上述全部判据**（默认 `k=1`）。
- 若人类选择剂量证据要求，可追加：最优 c 的 `|mean_delta|` 不低于最低 c 档（允许噪声内持平，不要求严格单调），作为次级证据而非硬闸门。
- 报告 `pass` 定义建议：`pass = (scope 符合约定) ∧ (accepted_words 非空) ∧ (协议硬约束全部满足)`；`accepted_words` 为空即 `pass=false`。**只有 `pass=true` 时，列入 `accepted_words` 的词才可进入 `calibrated` 候选（仍需复算 cosine 等既有条件）；未列入者保持 `draft`。**

### 2.4 从 3 词（首版）到 106 词的分阶段验收与调用规模

> 不承诺时间，只列 GEN 调用规模（生成 + 裁判各 1 次计 1 call；均按 `max_new=64`，judge 同样受该上限约束）。规模估算不含引擎启动/装载、失败重试与人工抽检。

**阶段 A：首版 3 词（jealous / afraid / nostalgic）**

- 目标：验证协议本身可执行、噪声地板可控、判据无歧义。
- 标准档：`N=30, R_base=5, R_inj=3, c∈{0.1,0.2,0.3}`
  - 生成：baseline `30×5=150` + 注入 `3×3×30×3=810` = **960 次**
  - 裁判：每条输出 1 次 = **960 次**
  - 合计：**1,920 次 GEN 调用**（13 个条件 + baseline 组）
- 精简档（若人类希望先低成本试跑）：`N=30, R_base=3, R_inj=2, c∈{0.3}` → 生成 `90+180=270`、裁判 `270`，合计 **540 次**
- 加厚档：`N=50, R_base=5, R_inj=3, c∈{0.1,0.2,0.3}` → 生成 `250+1,350=1,600`、裁判 `1,600`，合计 **3,200 次**
- 通过后才进入阶段 B；未通过按第 2.7 节替代方案处理。

**阶段 B：106 词（全量目录，含首版 3 词复用/复测）**

- 初筛档（推荐）：单 c（取阶段 A 中通过词的最优 c，默认 0.3）+ `R_inj=1`，`N=30` → 注入生成 `106×1×30×1=3,180` + baseline 复用/重测 `150` = 3,330；裁判 3,330；合计约 **6,660 次 GEN 调用**
- 复测档（对初筛通过或边界词）：`R_inj=3` + 复测的 c 档，按通过词数量线性增加（每词每 c 档约 `30×3=90` 生成 + `90` 裁判 = 180 call）
- 全量稳健档（如人类要求）：单 c + `R_inj=2` → 生成 `6,360+150=6,510`、裁判 `6,510`，合计约 **13,020 次**；三 c + `R_inj=3` → 约 **57,540 次**
- 所有阶段都复用同一 `behavior_prompts_v1.json` 与同一 `rubric_version`；每阶段独立落报告，不覆盖上一阶段。

### 2.5 裁判与盲评

- **同引擎归零盲评（默认主裁判）**：
  - 完成所有生成后发送 `STEER enabled=false, units=[]` 归零，确认 `STEER_OK units=0`，且裁判阶段无 `steer_audit` 行；
  - 把所有输出按 `sha256(judge:idx:condition:prompt_idx)` 定序打乱，裁判输入只含用户请求 + 输出文本 + 固定 rubric，不含条件/词/c；
  - 解析失败自动重试 1 次，仍失败记 `parse_failed` 并纳入失败率审计；
  - 记录 `rubric_version`、`judge_engine_argv`、`judge_shuffle_seed`、`zero_ack`。
- **人工抽检（必须项，建议默认）**：
  - 随机抽取 ≥10% 输出（按条件分层，至少每条件 3 条），由人类按同一 rubric 盲评；
  - 计算人工−机器平均差与方向一致率（或 ICC/Spearman）；建议门槛：平均 |差| ≤ 1.0 且方向一致率 ≥ 80%；
  - 若不达标：记录局限并修订 rubric 或改用人工主评；不得静默忽略。
- 局限声明（报告固定字段）：同引擎自评为内部协议，不等同于独立第三方评审；通过仅代表「该协议样本与判据下的稳定方向移动」。

### 2.6 报告 schema 建议

对照现有 `behavior_acceptance_12.json`（字段：`task / scope / generated_at / pass / accepted_words / criterion / evidence / evidence_md / notes`），建议新增 `data/reports/motivation_v2/behavior_acceptance_106.json`（以及 3 词阶段 `behavior_acceptance_pilot3.json`），**保留全部原有字段并向后兼容**，扩展字段如下：

```json
{
  "task": "行为层验收（106 词 / formal_business 或 internal_intent_brain）",
  "protocol_version": "ba-3axis-v1",
  "scope": "formal_business | internal_intent_brain | internal_pilot",
  "generated_at": "ISO8601+0800",
  "pass": false,
  "accepted_words": [],
  "rejected_words": [],
  "criterion": "人类裁决后的判据原文（含阈值/k/噪声门槛）",
  "criteria_params": {
    "min_abs_mean_delta": 1.0,
    "min_same_sign_ratio": "20/30",
    "noise_margin": 0.5,
    "min_axes_hit": 1,
    "max_noise_floor": 0.5,
    "parse_failure_rate_max": 0.05
  },
  "prompt_set": {"path": "behavior_prompts_v1.json", "sha256": "...", "n": 30, "source": "...", "leak_scan": {"pass": true, "hits": []}},
  "engine": {"argv": "...", "layer": 19, "table_sha256": "...", "fixed_experts": true, "c_values": [0.1, 0.2, 0.3]},
  "baseline": {"n_prompts": 30, "replicas": 5, "noise_floor_per_axis": {"action": 0.0, "warmth": 0.0, "decision": 0.0}, "noise_floor_max": 0.0, "exact_match_rate": 1.0},
  "judge": {"mode": "same_engine_zeroed_blind", "rubric_version": "ba-3axis-v1", "zero_ack": "...", "parse_failure_rate": 0.0, "human_spot_check": {"n": 30, "mean_abs_diff": 0.6, "direction_agreement": 0.85}},
  "summary": {"<word>_c<c>": {"action": {"mean_delta": 0.0, "sd_delta": 0.0, "n": 30, "n_pos": 0, "n_neg": 0, "n_zero": 30, "n_same_sign": 0}, "warmth": {}, "decision": {}}},
  "word_evidence": {"<word>": {"<word>_c<c>": [{"axis": "decision", "mean_delta": -1.2, "n_same_sign": 22, "hit": true}]}},
  "accepted_word_details": {"<word>": {"best_c": 0.3, "axes_hit": ["decision"], "mean_delta": -1.2}},
  "evidence": "data/reports/motivation_v2/behavior_acceptance_106.json",
  "evidence_md": "data/reports/motivation_v2/behavior_acceptance_106.md",
  "raw_outputs": "data/reports/motivation_v2/behavior_ab_raw.json",
  "limitations": ["同引擎自评", "未覆盖其它层/模型", "..."],
  "notes": "不达标项与未测项如实记录；本报告不改变 status 除非人类另行批准 promote"
}
```

配套要求：报告须含可读 Markdown 摘要；原始输出、逐条裁判分数、乱序顺序、随机种子全部落盘（`behavior_ab_raw.json`），保证可复算与审计；`status` 升级（`calibrated` / `catalog.json` 变更）仍须单独经人类批准并走既有 promote 流程，不由报告自动执行。

### 2.7 风险与替代方案

**主要风险**：

1. **同引擎自评偏差**：裁判引擎与生成引擎相同，可能偏好特定风格；缓解：盲评 + 人工抽检，并在报告声明局限。
2. **评分聚集/天花板效应**：现有 pilot 大量 8/9/7，动态范围有限；缓解：rubric 锚点细化、prompt 覆盖能引发差异的请求、必要时加入 0.5 分或扩大样本 N。
3. **解码非确定性**：T7 注入报告显示 even greedy 存在 within≈0.815 噪声；缓解：`R_base=5`、`R_inj=3`、噪声地板门槛 ≤0.5，先验协议再跑注入。
4. **剂量不足**：c∈{0.1,0.2,0.3} 可能过小（A10 全局 max_ratio 仅 0.0293，余量充足）；缓解：允许人类选择增加 c 档（如 0.3 / 0.5，须重新跑 A10 确认 ≤ ε_QSA=0.07）。
5. **样本泄漏/偏置**：prompt 含情绪词族或场景失衡；缓解：去泄漏扫描 + 场景配额 + 人类确认。
6. **成本**：106 词全量三档重复约 5.7 万次 GEN 调用；缓解：阶段 B 采用单 c 初筛 + 通过词复测。

**若行为层仍失败（`pass=false`）的替代方案（均需人类裁决，不自动执行）**：

- **方案 1（默认保守）**：保持 106 词全部 `draft`、不注入（维持现状），仅保留 T7 链路与 A10 证据。
- **方案 2（判据修订）**：由人类修订判据（降低阈值/换轴/改同向比例/限定内部样本口径），重跑并重新出具报告；严禁 LLM 自行调参冒充通过。
- **方案 3（仅链路验收）**：人类明确把门控改为「链路 + A10 + 归零通过即可 promote 为可注入」，报告 `scope=link_only` 并显式声明不主张行为效果；此为人类价值判断，LLM 不得自行采用。
- **方案 4（方向重选/重提取）**：对失败词改用更强的区分方向、调整表示口径或层约定后重新提取并复跑验收（成本最高）。

---

## 3. 需人类裁决的选择题

> 本提案不构成验收结果；以下问题均给出选项，可直接选择或改写后回复。

**Q1（样本来源）** 首版 3 词与后续 106 词验收使用哪种 prompt 来源？
- A. 正式业务样本：由人类提供 ≥30 条脱敏真实意图脑/聊天请求（`scope=formal_business`）
- B. 认可内部意图脑风格 prompt：按第 2.2.2 节原则构造 30 条并落盘 `behavior_prompts_v1.json`（`scope=internal_intent_brain`）
- C. 混合：人类提供 15 条业务样本 + 内部构造 15 条（报告分别标注）
- D. 暂停，待人类先准备正式样本后再启动

**Q2（判据阈值）** 是否采纳第 2.3 节默认判据？
- A. 采纳默认：任一轴 `|mean_delta|≥1.0`、同向≥20/30、`> noise_floor_max+0.5`、至少 1 轴命中、`noise_floor_max≤0.5`
- B. 更严格：`|mean_delta|≥1.5`、同向≥23/30、至少 2 轴命中，其余同默认
- C. 放宽初筛：`|mean_delta|≥0.8`、同向≥18/30、至少 1 轴命中，仅用于探索性阶段、不用于 promote
- D. 人类另行给出阈值与组合（请在回复中写明具体数值）

**Q3（首版 3 词执行档位）** 阶段 A 选择哪个调用规模档？（不含引擎启动与人工抽检）
- A. 标准档：`N=30, R_base=5, R_inj=3, c∈{0.1,0.2,0.3}`，生成 960 + 裁判 960 = 1,920 次 GEN
- B. 精简档：`N=30, R_base=3, R_inj=2, c∈{0.3}`，生成 270 + 裁判 270 = 540 次 GEN
- C. 加厚档：`N=50, R_base=5, R_inj=3, c∈{0.1,0.2,0.3}`，生成 1,600 + 裁判 1,600 = 3,200 次 GEN
- D. 先只跑精简档验证协议，再决定是否升标准档

**Q4（裁判与盲评）** 采用哪种裁判组合？
- A. 同引擎归零盲评 + 人工抽检 ≥10% 输出（默认，推荐）
- B. 仅同引擎归零盲评（不抽检，报告中显式记录该局限）
- C. 同引擎双次评分取均值 + 人工抽检 ≥20%（调用量与人工量约翻倍）
- D. 人类全量人工评分（仅适用于精简档或小样本）

**Q5（106 词阶段与失败处置）** 阶段 B 及失败时的路线如何选择？
- A. 单 c（阶段 A 最优 c，默认 0.3）+ `R_inj=1` 全量初筛（约 6,660 次 GEN），仅初筛通过/边界词复测；失败则保持 `draft` 不注入
- B. 单 c + `R_inj=2` 全量（约 13,020 次 GEN）；失败则保持 `draft`
- C. 三 c + `R_inj=3` 全量稳健档（约 57,540 次 GEN）
- D. 暂不进入 106 词：先完成 3 词闭环并由人类复核报告后再单独裁决阶段 B 与失败处置

---

## 4. 增补（2026-12-26 人类裁决 `RULING-20261226-BASELINE-CONTROLS`）：随机/反向零假设对照纳入强制基线

> 依据：2026-12-26 ABCD 联合覆盖 v1/v2/v3/v4 与 2×2 诊断（`etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md` §六/§七）；人类答复「纳入」。本增补不改变第 2.3 节 Q2-A 阈值（`|mean_delta|≥1.0` ∧ 同向 `≥20/30`）与 rubric `ba-3axis-v1`，也不改变 promote 流程。

1. **适用范围**：自本裁决起，后续任何方向注入行为验证批次（Q2-A 主判据批次与辅助任务）都必须包含随机/反向对照；缺失对照批次的报告视为不完整，不得用于结论或 promote。
2. **随机方向对照（必需）**：同层/同配置/同 c 至少 ≥3 个独立随机种子（`numpy default_rng(seed)` 生成 per-layer 单位向量），与候选方向同协议、同批运行；报告随机零分布：每条件最佳轴 `|Δ|`、同向数、最佳轴方向分布、signed mean、mean abs、max。
3. **反向方向对照（必需）**：至少对每个候选方向取反方向 `−v`（同层/配置/c），检验效应是否翻号。
4. **解释口径**：每个正式候选条件必须与同批随机零分布并列；词特异效应必须「超出随机零分布」（幅度超过随机 max 且方向一致）才可表述为词特异；随机/反向对照即使命中 Q2-A 也仅作诊断，不计为成功、不得 promote。
5. **预注册要求**：后续预注册必须预先写明随机种子清单、对照配置与解释口径，不得事后补随机种子。
6. **现状记录**：v4 已按 5 种子 × {L19_c0.3, multi5_c0.5} 复现随机对照（0/10、9/10 负向、mean abs 0.24–0.25、max 0.4333；v2 单随机 −0.6552 属高抽样）；v2 reverse 三词仍负不翻号。106 方向保持 `draft` / `injectable_directions=0`，T5/T7/T9 仍 blocked。
