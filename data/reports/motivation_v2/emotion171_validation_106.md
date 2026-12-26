# T4-106：106 情绪方向全量几何诊断与 106 选 1 留出分类

- 生成时间：2026-12-19
- 脚本：`build/motivation_v2/emotion171/t4_full_geometry.py`（纯 numpy + 标准库，确定性，无随机/无训练）
- 数值证据：`data/reports/motivation_v2/emotion171_pca_106.json`（本报告全部读数来源）
- 输入：
  - `data/generated/emotion171/directions.npz`（T3 全量 106×2048 方向，W4A16 run1，layer=20 / token_start=50）
  - `data/generated/emotion171/w4a16_story_vectors_127200.npz`（run1 逐篇向量 127,199×2048）
  - `data/generated/emotion171/catalog.json`（106 项目录：slot / category / valence / arousal）
  - `data/generated/emotion171/directions_100perword.npz`（仅作可选对照）
- 只读对照（未重算、未覆盖）：`emotion171_validation_12.md` / `emotion171_validation_12.json` / `emotion171_pca_geometry.json`（旧 12 词 BF16）

## 0. 结论先行

| 项目 | 数值 | 说明 |
|---|---|---|
| 两两 cosine（5,565 对） | mean −0.0044 / median −0.0272 / min −0.8105 / max 0.9793 | 整体近似正交，但存在高度共线对（`afraid`–`fearful` 0.979）与高度反向对（`optimistic`–`ashamed` −0.811） |
| 奇异谱 | s₁=5.409（27.60% 能量）；累计 50% 需 3 维，90% 需 **16** 维 | 无低秩塌缩；有效秩（90% 能量）16 |
| PCA（106 词） | PC1 **27.73%** / PC2 **19.02%** / PC3 **15.58%** / PC4 4.76% / PC5 3.97%；前 5 累计 71.06% | 前三轴主导（合计 62.33%），PC4 起快速衰减 |
| PC1 × valence / arousal（Pearson） | **−0.7255** / +0.3650 | PC1 主要对齐 valence |
| PC2 × valence / arousal（Pearson） | +0.5156 / +0.4017 | PC2 混合两维；与旧判据（PC2≈arousal \|r\|≥0.6）不符 → `meets_paper_geometry=false` |
| 类内 vs 类间 cosine | **0.4428** vs **−0.0409**（差 +0.4837） | 方向空间存在强类别聚类结构 |
| 106 选 1：`raw_cos`（Round 0） | **0.0142**（362/25,439），基线 0.009434 | 退化：仅预测 23 个词，`hopeful`+`melancholy` 占 66.6% |
| 106 选 1：`centered_cos`（Round 1） | **0.0419**（1,066/25,439，95% CI 0.0395–0.0444） | 为基线的 4.44×，但绝对水平很低 |
| 106 选 1：`euclid_mu`（Round 2） | **0.0401**（1,021/25,439，95% CI 0.0378–0.0426） | 为基线的 4.25× |
| micro / macro | 三口径 micro ≈ macro（差异 <0.00001） | 测试集近均衡（240/词，`guilty` 239） |

一句话：106 方向在**方向层面**呈现清晰的类别聚类（类内 0.44 vs 类间 −0.04）和一条以 valence 为主的三轴结构（PC1 与 valence −0.726）；但**故事级均值向量的 106 选 1 留出分类**接近随机（最佳 `centered_cos` 0.0419 vs 基线 0.00943），且原始余弦打分退化。

## 1. 方法与口径

### 1.1 几何诊断（不涉及分类标签泄漏）

- **两两余弦**：对 `directions[106,2048]`（行范数 1.0，0 NaN/0 Inf）计算 106×106 余弦矩阵，统计仅取上三角 i<j（5,565 对）；输出最相近 10 对与最反向 10 对（词 + slot）。
- **奇异谱**：对未中心化的方向矩阵做 SVD，能量 = s²/Σs²；有效秩口径 = 累计能量 ≥90% 所需的最少维数（另报 50% 维数）。
- **PCA**：与旧 `pca_geometry.py` 同口径——对方向矩阵按列中心化后 SVD，`scores = U*S`，解释率 = s²/Σs²；PC1–PC5 得分与 catalog `valence`/`arousal` 做 Pearson 与 Spearman 相关；判据沿用旧脚本（|r(PC1,valence)|≥0.6 且 |r(PC2,arousal)|≥0.6）。
- **类别分组**：按 catalog `category`（14 个情绪类 + `special`）；类内均值/中位 cos、类间均值/中位 cos；另构造各类质心（类内方向均值再归一化），报告质心两两 cos 与最相似/最反向类别对。

### 1.2 106 选 1 留出分类（防泄漏）

- **切分口径（脚本显式打印）**：按 `topic_index` 切分，`train = topic 0..79`（101,760 篇；每词 960 篇），`test = topic 80..99`（25,439 篇；每词 240 篇，`guilty` 239 篇因 `guilty_t080_s01` 缺失）。训练/测试主题无交集。
- **方向在 train 上重算**：`mu_word_train(w)` = train 中该词向量均值；`mu_global_train` = 106 个 `mu_word_train` 的等权均值；`dirs_train(w) = normalize(mu_word_train(w) − mu_global_train)`。校验：`dirs_train` vs 已保存全量 `directions.npz` 逐词余弦 mean 0.9904 / min 0.9482（`yearning`）/ max 0.9984。
- **三口径打分**（与旧 `validate_12way.py` 一致）：
  - `raw_cos` = cos(x_test, dirs_train(w))
  - `centered_cos` = cos(x_test − mu_global_train, dirs_train(w))
  - `euclid_mu` = −‖x_test − mu_word_train(w)‖²（最近质心欧氏）
- **基线**：1/106 ≈ 0.009434。打分为 chunked float64 矩阵乘（test 25,439×2048），无 OOM；总耗时约 7.3 s。

## 2. 几何诊断读数

### 2.1 两两余弦统计（106 方向，n=5,565 对）

| mean | median | std | min | max | \|cos\|>0.5 | cos>0.5 | \|cos\|>0.3 |
|---|---|---|---|---|---|---|---|
| −0.0044 | −0.0272 | 0.3701 | −0.8105 | 0.9793 | 1,106 | 595 | 2,645 |

**最相近 10 对**

| a (slot) | b (slot) | cos |
|---|---|---|
| afraid (85) | fearful (86) | 0.9793 |
| angry (75) | furious (76) | 0.9504 |
| afraid (85) | panicked (87) | 0.9259 |
| proud (29) | self_confident (30) | 0.9215 |
| panicked (87) | nervous (89) | 0.9204 |
| afraid (85) | nervous (89) | 0.9142 |
| fearful (86) | panicked (87) | 0.9103 |
| lonely (54) | empty (63) | 0.9088 |
| grateful (24) | moved (25) | 0.8980 |
| melancholy (51) | empty (63) | 0.8955 |

**最反向 10 对**

| a (slot) | b (slot) | cos |
|---|---|---|
| optimistic (36) | ashamed (67) | −0.8105 |
| bittersweet (49) | afraid (85) | −0.8088 |
| bittersweet (49) | panicked (87) | −0.8003 |
| excited (5) | heartbroken (53) | −0.7989 |
| bittersweet (49) | restless (93) | −0.7903 |
| love (21) | stressed (91) | −0.7900 |
| bittersweet (49) | furious (76) | −0.7880 |
| at_ease (19) | humiliated (70) | −0.7793 |
| bittersweet (49) | fearful (86) | −0.7691 |
| excited (5) | disappointed (55) | −0.7671 |

观察：最相近对基本是词典同义词族（`afraid/fearful/panicked/nervous`、`angry/furious`、`proud/self_confident`）；最高 0.9793 接近共线，提示这两词在方向空间几乎不可分。最反向对多为高唤醒负性 vs 正性/低唤醒组合。

### 2.2 奇异谱（方向矩阵 106×2048，未中心化）

| k | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| s_k | 5.4091 | 4.4834 | 4.0696 | 2.2747 | 2.0480 | 1.9235 | 1.8335 | 1.7035 | 1.5355 | 1.3505 |
| 能量比 | 27.60% | 18.96% | 15.62% | 4.88% | 3.96% | 3.49% | 3.17% | 2.74% | 2.22% | 1.72% |
| 累计 | 27.60% | 46.56% | 62.19% | 67.07% | 71.03% | 74.52% | 77.69% | 80.43% | 82.65% | 84.37% |

- 累计 50% 能量所需维数：**3**
- 累计 90% 能量所需维数（有效秩）：**16**
- 非零奇异值数：106；前 3 维占 62.19%，第 4 维起骤降（4.88%），说明方向矩阵有一个低维（约 3 维）主导子空间 + 长尾。

### 2.3 PCA（106 方向中心化后）

| 主成分 | 解释方差 | Pearson vs valence | Pearson vs arousal | Spearman vs valence | Spearman vs arousal |
|---|---|---|---|---|---|
| PC1 | 27.73% | **−0.7255** | +0.3650 | −0.6904 | +0.4261 |
| PC2 | 19.02% | +0.5156 | +0.4017 | +0.5309 | +0.4049 |
| PC3 | 15.58% | +0.1861 | −0.2978 | +0.1680 | −0.2275 |
| PC4 | 4.76% | +0.0082 | −0.1866 | +0.0499 | −0.1672 |
| PC5 | 3.97% | +0.0396 | −0.0195 | +0.0689 | −0.0147 |

- 累计解释率：top2 = 46.75%，top5 = 71.06%；非零主成分 105。
- 坐标底噪：catalog valence 与 arousal 在 106 词上 Pearson −0.1503 / Spearman −0.1542（近独立）。
- **`meets_paper_geometry = false`**：PC1 与 valence 强相关（|r|=0.726 ≥0.6），但 PC2 与 arousal 仅 |r|=0.402 <0.6，且 PC2 同时与 valence 相关（0.516）→ 不是「PC1=valence、PC2=arousal」的干净二维情绪平面。
- **与旧 12 词 PCA 对照（仅对照，不同数据源）**：

| 指标 | 旧 12 词 BF16 | 新 106 词 W4A16 |
|---|---|---|
| PC1 解释率 | 18.90% | **27.73%** |
| PC2 解释率 | 17.37% | 19.02% |
| 前 2 累计 | 36.27% | 46.75% |
| PC1 × valence / arousal | −0.499 / −0.379 | **−0.726** / +0.365 |
| PC2 × valence / arousal | −0.719 / +0.730 | +0.516 / +0.402 |

说明：106 词上第一主成分与 valence 的对应比 12 词更清晰（0.726 vs 0.499），但旧 12 词的「PC2 同时强相关 valence/arousal 的对角轴」在 106 词中不再是第二轴的主特征；两套结果词数、样本、模型精度均不同，只能作方向性对照，不能视为同一实验的复现。

### 2.4 按 category 分组

- 类内配对 420 对，mean cos = **0.4428**，median 0.4910
- 类间配对 5,145 对，mean cos = **−0.0409**，median −0.0640
- 差值（类内 − 类间）= **+0.4837**
- 类别质心两两 cos（15×15 矩阵，105 对）：mean −0.0554，min −0.8211，max 0.7410

各类内/类间平均 cos：

| category | n | 类内 mean cos | 对类外 mean cos |
|---|---|---|---|
| 高兴 | 12 | 0.4039 | −0.0526 |
| 平静 | 9 | 0.4149 | −0.0247 |
| 爱 | 8 | 0.6083 | −0.0528 |
| 骄傲 | 6 | 0.1990 | −0.0222 |
| 期待 | 10 | 0.1606 | −0.0025 |
| 怀念 | 5 | 0.6925 | −0.0248 |
| 难过 | 15 | 0.4762 | −0.0697 |
| 自责 | 6 | 0.3118 | −0.0415 |
| 嫉妒 | 4 | 0.2918 | −0.0250 |
| 生气 | 6 | 0.6964 | −0.0608 |
| 讨厌 | 4 | 0.4162 | −0.0299 |
| 害怕 | 11 | 0.6098 | −0.0802 |
| 拿不准 | 6 | 0.3703 | −0.0109 |
| 累 | 3 | 0.5845 | −0.0122 |
| special | 1 | — | +0.0249 |

类别质心最相似 5 对：害怕–拿不准 0.741、生气–害怕 0.700、高兴–平静 0.640、怀念–嫉妒 0.630、高兴–骄傲 0.590；最反向 5 对：平静–自责 −0.821、爱–害怕 −0.760、怀念–害怕 −0.739、怀念–生气 −0.667、高兴–难过 −0.666。类内最紧的是 生气(0.696)/怀念(0.693)/害怕(0.610)/爱(0.608)，最松散的是 期待(0.161)/骄傲(0.199)。

## 3. 106 选 1 留出分类读数

### 3.1 切分与基线

| 项目 | 值 |
|---|---|
| 切分键 | `topic_index`（0..99） |
| train | topic 0..79，101,760 篇，每词 960 篇 |
| test | topic 80..99（20 主题），25,439 篇，每词 240 篇（`guilty` 239） |
| 缺失 | `guilty_t080_s01`（47 tokens < token_start=50，T3 未捕获） |
| 基线 | 1/106 ≈ 0.009434 |
| train 重算方向 vs 全量 directions cos | mean 0.9904 / min 0.9482（`yearning`）/ max 0.9984 |

### 3.2 三口径总体准确率

| 轮次 | 规则 | micro | macro | n_correct / n_test | 95% Wilson CI | 基线倍数 | 预测不同标签数 | 最大单一预测占比 |
|---|---|---|---|---|---|---|---|---|
| Round 0（主结论） | `raw_cos` | 0.01423 | 0.01423 | 362 / 25,439 | [0.0128, 0.0158] | 1.51× | 23 | 34.0%（hopeful） |
| Round 1（补充） | `centered_cos` | **0.04190** | 0.04191 | 1,066 / 25,439 | [0.0395, 0.0444] | 4.44× | 106 | 6.6%（trusting） |
| Round 2（补充） | `euclid_mu` | 0.04014 | 0.04014 | 1,021 / 25,439 | [0.0378, 0.0426] | 4.25× | 102 | 9.0%（shy） |

`raw_cos` 是退化分类器：92/106 个词召回为 0，预测高度集中在 `hopeful`(8,646) 与 `melancholy`(8,306)，两词合计占 66.6%。`centered_cos` 与 `euclid_mu` 预测分散到 102–106 个标签，但绝对准确率仅约 4%（基线的 4 倍量级），远低于可用分类器。

### 3.3 逐词准确率（top/bottom 10）

`centered_cos`：

- 最高 10：jealous 0.267、shy 0.225、trusting 0.196、envious 0.150、homesick 0.146、embarrassed 0.138、love 0.125、angry 0.104、ashamed 0.104、joyful 0.104
- 最低 10：bewildered / content / eager / overwhelmed / rebellious / tense / vulnerable / yearning 均 0.000，affectionate 0.004、awed 0.004
- 逐词中位 0.025；8 词为 0；10 词 ≥0.10

`euclid_mu`：

- 最高 10：jealous 0.417、shy 0.267、happy 0.246、afraid 0.229、love 0.188、homesick 0.175、lonely 0.171、angry 0.158、joyful 0.121、furious 0.117
- 最低 10：affectionate / bewildered / bitter / bubble_tea / confused / content / curious / doubtful / eager / enthusiastic 均 0.000
- 逐词中位 0.0125；25 词为 0；15 词 ≥0.10

`raw_cos`：

- 最高 10：melancholy 0.475、hopeful 0.400、peaceful 0.142、confused 0.133、awed 0.117、joyful 0.100、at_ease 0.067、relaxed 0.021、comfortable 0.017、determined 0.013
- 其余 92 词均为 0（退化的直接表现）

### 3.4 混淆摘要

`centered_cos` 最常混淆对（真实→预测）：proud→trusting 29、relieved→trusting 27、inspired→trusting 27、vulnerable→trusting 25、tender→love 24、tender→trusting 24、grateful→trusting 24、moved→trusting 24、vengeful→shy 24、doubtful→trusting 24。
最常被预测的词：trusting 1,680、love 1,179、shy 1,177、ashamed 1,037、embarrassed 932、jealous 770、regret 762、disappointed 716、contemptuous 647、reassured 594。误判集中在「亲社会/低唤醒」词族（trusting / love / shy / ashamed）与「自责·难过」词族。

`euclid_mu` 最常混淆对：proud→happy 55、smug→happy 44、joyful→happy 43、grateful→happy 43、affectionate→happy 42、fearful→afraid 42、ecstatic→happy 41、at_ease→happy 41、self_confident→happy 41、longing→love 41。
最常被预测的词：shy 2,300、love 2,286、happy 2,065、jealous 1,634、reassured 1,210、lonely 1,103、ashamed 961、trusting 767、angry 695、nostalgic 644。欧氏口径下「高兴」类吸收大量正性词。

`raw_cos` 最常混淆对：disappointed→melancholy 121、depressed→melancholy 120、dejected→melancholy 117、empty→melancholy 117、reassured→hopeful 116、nostalgic→hopeful 114、jealous→melancholy 114、love→hopeful 111、proud→hopeful 111、despair→melancholy 111。

### 3.5 附加对照：100 篇/词旧方向（`directions_100perword.npz`）

- 旧方向（每词 100 篇；每词每 topic 取 1 篇）vs 本次全量方向逐词 cos：mean **0.7769** / min **0.3918**（`yearning`）/ max 0.9616。
- 用旧方向对同一 test 集分类：`raw_cos` 0.0143（364/25,439）、`centered_cos` 0.0401（1,019）、`euclid_mu` 0.0379（964）——与本次全量方向结果（0.0142 / 0.0419 / 0.0401）几乎相同。
- 诚实警告：`directions_100perword.npz` 的取样覆盖 topic 80..99（每词每测试主题 1/12 篇进入旧方向），对本次 test 存在轻度主题重叠，因此**不是无泄漏成绩**，仅用于「方向估计量级/稳定性」对照；即使带此轻度重叠也没有更高准确率，说明 4% 量级不是 run1/run2 噪声或样本量不足造成的偶然值。

## 4. 诚实限制

1. **W4A16 路线**：方向与逐篇向量来自 Qwen3.6-35B-A3B-W4A16 + nvfp4 KV（vLLM 0.34，TP2，enforce_eager，run1），与旧 12 词 BF16 方向**不同源**；本报告数值不与旧 12 词报告逐项等价比较。
2. **层与位置口径**：`layer=20` 指源 HF `hidden_states[20]`（vLLM `layers[19]` 输出 hidden+residual 合并，第 20 个 decoder block 之后、final norm 之前）；`token_start=50` 之后的 token 取均值，故事级向量是整篇 token 均值而非 token 级表示。
3. **TR-3.2 已登记偏差**：run1 vs run2 逐词方向 cos min **0.998989**（`yearning`）< 0.999、mean 0.999834，1/106 词未达阈值，`pass_ge_0.999=false`；2026-12-19 人类裁决 A：接受为已登记偏差、禁止写成全员 ≥0.999。
4. **缺失 1 篇短故事**：`guilty_t080_s01`（47 tokens < token_start=50）未捕获，`guilty` 训练 960 / 测试 239，其余 105 词各 960 / 240；共 127,199 篇。
5. **只做了故事级 106 选 1 留出诊断**：未做 token 级分类、未做泄漏上界、未做层/token_start 敏感性、未做注入后行为效果评估；可分性低不等于方向不可用于 steering，反之亦然。
6. **catalog valence/arousal 为 draft 人工先验**：PCA 相关衡量的是方向几何与先验的一致性，不是与人类评分的对照；主成分符号任意，只有 |r| 可解释。
7. **与旧 12 词的差异不可归因**：旧 12 词 BF16 最佳 0.4583（12 选 1、120 篇、5 主题留出）vs 本次 106 选 1 最佳 0.0419（25,439 篇、20 主题留出）；候选数、样本量、主题留出方式、模型精度、训练轮次均不同，差异不能单独归因于「106 词更难」或「W4A16 更差」。
8. **`meets_paper_geometry=false` 的判据沿用旧脚本**（|r(PC1,valence)|≥0.6 且 |r(PC2,arousal)|≥0.6），是该判据下的结论，不代表对 PCA 结构的唯一解释。

## 5. 复现

```powershell
cd C:\CX-S
python build\motivation_v2\emotion171\t4_full_geometry.py
# 输出 -> data\reports\motivation_v2\emotion171_pca_106.json（约 7–8 s）
# 只重算几何（跳过 127k 逐篇向量读取）:
python build\motivation_v2\emotion171\t4_full_geometry.py --geometry-only --out-json <path>
```

脚本为确定性计算，重复运行数值一致；不写中间缓存文件。

## 6. 三段交接

**(1) 工程过程**：按顺序——读 `tasks.md` Task 4 / `AGENTS.md` / 旧 12 词报告与 PCA JSON / `directions_stats.json` / `directions_repeat_verify.json` / `w4a16_story_vectors_127200_stats.json` / `catalog.json` / `validate_12way.py` 与 `pca_geometry.py` 对齐旧打分与 PCA 口径 → 新建 `t4_full_geometry.py`（几何：两两 cos、SVD 谱、PCA、category；分类：按 topic 0..79/80..99 切分重算 train 方向、三口径打分、micro/macro、逐词、混淆、100perword 对照）→ 本地 Python 运行（7.3 s，峰值读取约 1.04 GB 逐篇向量 + 208 MB test 块，无 OOM）→ 产出 `emotion171_pca_106.json`（约 131 KB，0 NaN/Inf）→ 汇总本报告。

**(2) 交接状态**：T4-106 诊断分支 **已闭合**（脚本 + JSON + 本报告齐备，均为新建文件；既有 12 词报告与 `directions.npz` 等只读未改）。**未闭合项**：GN-004 独立审查尚未执行（当前为 subagent 上下文，无法自行拉起，需主线程执行 GN-004 审查或人工替代审查）；本报告不修改 `tasks.md`/`checklist.md`/`current-note.md`（主线程回填）；未做 token 级/层敏感性/泄漏上界（超出本 task 范围）。

**(3) 最终结果**：几何——两两 cos mean −0.0044 / median −0.0272 / min −0.8105 / max 0.9793，最相近 `afraid–fearful` 0.9793，最反向 `optimistic–ashamed` −0.8105；奇异谱 s₁=5.409，累计 50% 需 3 维、90% 需 16 维；PCA PC1–PC5 = 27.73% / 19.02% / 15.58% / 4.76% / 3.97%（top2 46.75%、top5 71.06%），PC1×valence −0.7255、PC2×arousal +0.4017，`meets_paper_geometry=false`；类别类内 0.4428 vs 类间 −0.0409。分类——106 选 1 留出（train topic 0..79 / test 80..99，25,439 篇，基线 0.009434）：`raw_cos` 0.01423（退化）、`centered_cos` 0.04190、`euclid_mu` 0.04014，micro≈macro；`centered_cos` 逐词最高 `jealous` 0.267、最低 8 词 0.000；主要混淆 `proud→trusting` 29、`proud→happy`(euclid) 55；100perword 旧方向对同一 test 得 0.0143 / 0.0401 / 0.0379（有轻度主题重叠，仅对照）。

> 提醒：当前 subagent 上下文无法拉起 GN-004，**请主线程对本产出执行 GN-004 审查或人工替代审查**。
