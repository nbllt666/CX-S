# 离线 Pointer/Score 头训练分支（motivation_v2）

> **本文件位置**：`build/motivation_v2/POINTER_TRAINING.md`。
> 归属说明：任务要求"设计文档追加段"，但 `contracts/` 本轮禁止修改，因此本文件是**等价落点**，不构成契约、不进 `public/`。
> **写入边界**：只新建/修改 `build/motivation_v2/` 与 `data/reports/motivation_v2/`。未改 `contracts/`、`public/`、`cx_steer/`、`cx_serve/`、`cx_calib/`、`vendor/`、任何 `.schema.json`。

## 0. 一句话结论

35B BF16 主干**全程冻结**，只用它做 57 次前向（602 s，平均 9.19 s/次）导出隐藏态，然后在隐藏态上训练三个 ~1 M 量级的读出头（choice/noul/score）。留出集（按问题/场景分组，无泄漏）上：**noul 1.0、score 0.4286（随机 0.2）、choice 0.25（=随机 0.25）**，整体 ECE **0.3553**。
**这些数字全部来自合成构造标签，`generalization_claim=false`，不代表真实提示词或真实照片上的泛化，也不用于宣称两轨谁更准。**

---

## 1. 与 T6 / T9 的口径对齐

| 项 | 本轮取值 | 依据 |
|---|---|---|
| 问题库 | `t6_question_bank.json`（24 问 + 3 文本替代句；`bank_revision=r2-2026-12-12`） | 24 问是唯一稳定外键（INV-T6-12） |
| 双轨归属 | 离线轨：BF16 + Pointer/Score 头；在线轨：Strata GGUF choice-token | `t6_jev_questions.md` §14 |
| 是否进 ack | **不进**。`t9_bind_ack.md` §6.1 B1/B2：离线轨既不产生也不消费 `GBIND`/`BIND_OK`，不得回填 `steerAck` | 离线结果只落离线报告 |
| 头来源 | `bf16_load_report.json → stages.pointer_head_probe`：JevAny PointerHead(d=2048, dp=256) = **1,049,088** 参数、头自身 0.50–1.00 ms | 本轮头规模与之对齐 |
| 图像样本来源 | T10a 合成场景 `synthetic_rendered`（36 族 × 3 帧，`build/motivation_v2/synthetic_v2/`） | `t10a_vision_calibration.md` §2.2/§2.3 |

---

## 2. 数据集构造（`pointer_build_dataset.py`）

对 24 问逐题构造，每题 × 候选，正样例 = 目标候选，负样例 = 其余 K−1 个候选：

| 桶 | 题数 | 每一样本 | 说明 |
|---|---|---|---|
| choice 文本 | 5 题 × 3 变体 = 15 | K=4（1 正 + 3 负） | 变体按 `(question_index+variant) mod K` 轮换目标，保证每个候选至少一次为正 |
| noul 文本 | 5 题 × 3 变体 = 15 | K=2（1 正 + 1 负） | — |
| score 文本 | 5 题 × 3 变体 = 15 | K=5（1 正 + 4 负） | 等级 k = 规范顺序下标 |
| choice 图像 | 3 题 × 2 场景 = 6 | K=4 | 场景按构造参数映射到候选 |
| score 图像 | 3 题 × 2 场景 = 6 | K=5 | 同上 |
| noul 图像 | 3 题 × 1 场景 = 3（全部恒定 `no` → 排除） | K=2 | 合成几何场景不含人脸/风险/界面证据 |

**标签口径（显式声明，写入 `pointer_dataset.json`）**

- 文本样本：`labeling_mode="rule"`，`provenance="synthetic_text_cue"`。观测句来自脚本内的 cue 表，每条 cue 按规范候选顺序对应一个候选；标签 = 构造的 cue，不是人工判断。
- 图像样本：`labeling_mode="synthetic_constructed"`，`provenance="synthetic_rendered"`。标签由 T10a 合成场景的构造参数（`valence_direction` / `arousal_level` / `novelty_level`）按显式规则表映射。
- 每题规则写在 `pointer_dataset.json → image_label_rules`，并带 `grounded` 标记：`q-c03`（色温→情绪极性）与 `q-s07`（文本按构造参数描述）为 `grounded=true`，其余为 **序数占位**（`grounded=false`），不得当作语义判读。
- `generalization_claim=false`；`claim_note` 原样写入 JSON。

**总量**：样本 60（可用 57 / 恒定标签排除 3）、正样例 57、负样例 162。
**切分**：`group` 模式——文本按 `question_id`、图像按场景族；留出问题 `q-c02/q-c06/q-n02/q-n06/q-s02/q-s06`，留出场景 `syn_n0_cool_e / syn_n1_neu_b / syn_n3_neu_a`。训练组 17 / 留出组 7，交集为空（训练脚本内断言 `overlap` 必须为空，实测 `[]`）。

---

## 3. 隐藏态提取（`pointer_extract_hidden.py`）

- 加载路径与 `bf16_load_probe.py` **完全一致**：`Qwen3_5MoeForConditionalGeneration.from_pretrained(native-bf16, dtype=bfloat16, device_map="auto", max_memory={0:17GiB,1:17GiB,cpu:96GiB}, low_cpu_mem_usage=True)`，`USE_HUB_KERNELS=NO`（fla kernel 需要 triton，本机无 wheel）。
- 主干冻结：`trainable_params=0`；本阶段没有任何反传。
- 每个样本缓存：`h_decide`（末位置隐藏态，d=2048）、`h_opts_prompt`（**候选短语末 token** 隐藏态，仅文本样本可精确映射）、`h_opts_embed`（候选短语 token 嵌入均值）、`label_probs_space/bare`（同一前向末位置的 label token 分布，` A–D=[357,417,351,414]`、`A–D=[32,33,34,35]`）、`seq_len`、`latency_s`。
- 图像样本要点（本轮实测才打通，属可复用经验）：`<|image_pad|>` 必须**按 `prod(grid_thw)/merge_size²` 展开成 N 个 token**（本机 320×256 图为 80 个），并同时传 `mm_token_type_ids`（text=0 / image=1），否则报 `Image features and image tokens do not match` 或 M-RoPE 缺失。

| 指标 | 实测 |
|---|---|
| 权重加载 | **76.6 s**（与探针 77.97 s 同量级） |
| 前向次数 | **57/57 成功，0 失败，未被预算截断** |
| 前向总耗时 | **602.0 s**（含 76.6 s 加载；纯前向 ≈525 s） |
| 单次前向 | 平均 **9.19 s**，最大 **10.78 s** |
| 时间盒 | 2100 s（35 min），实际使用 602 s，余量充足 |
| 显存（峰值） | GPU0 16.10 GiB / GPU1 15.76 GiB（报告口径 RTX 3080，20 GiB/卡） |
| 缓存 | `build/motivation_v2/pointer_cache/hidden_states.npz`，1,871,897 B，57 行 |

---

## 4. 头与训练（`pointer_train.py`）

| 头 | 结构 | 参数量 | K |
|---|---|---|---|
| choice | JevAny PointerHead：`q=Linear(2048,256)`、`k=Linear(2048,256)`、`z_k=⟨W_k h_opt_k, W_q h_decide⟩/√dp` | **1,049,088** | 4 |
| noul | 同结构 | **1,049,088** | 2 |
| score | MLP `2048→256→GELU→Dropout(0.1)→5` | **525,829** | 5 |
| 合计 | — | **2,624,005** | — |

- 优化：AdamW，`lr=2e-3`、`wd=1e-2`、`epochs=300`、全批量、`seed=20261212`；损失为掩码交叉熵（非法候选位置填 `-inf`）。
- 主线选项表示 = `h_opts_embed`（**全样本一致可用**，与 T1 探针"选项来自 embed_tokens"同口径）；`h_opts_prompt` 走消融（见 §6）。
- 训练集与留出集按组切分，脚本内断言组不重叠后才允许训练。

---

## 5. 留出结果与 ECE（`pointer_eval.py` → `pointer_eval_result.json`）

| 类型 | 留出行数 | 准确率 | 随机水平 | NLL | 平均置信 | **ECE(10 等频分箱)** |
|---|---|---|---|---|---|---|
| choice | 8 | 0.25 | 0.25 | 9.3695 | 0.8573 | **0.7085** |
| noul | 6 | 1.0 | 0.50 | 0.0022 | 0.9978 | **0.0022** |
| score | 7 | 0.4286 | 0.20 | 1.6388 | 0.7947 | **0.4301** |
| 总体 | 21 | 0.5238 | — | — | — | **0.3553** |

score 的期望值误差 `E-MAE = 0.51`（E=Σk·p_k，k 为规范下标）。

**如何读这张表（必须一起读）**

1. 训练集准确率三头均为 1.0、训练损失 4e-5 量级 → **典型过拟合**：cue 表与候选短语存在字面重叠，头很容易记住"看到某词→某候选"。
2. choice 留出掉到随机水平（0.25），说明**换题即失效**；noul 满分（只有两档、cue 差异极大）和 score 0.43 都不构成能力证据。
3. ECE 0.71（choice）说明**过度自信**：留出错了仍然接近 1.0 的概率。按 AC-13 的口径，这是"没有人工标注时不得宣称准确率"的直接证据，不是可调参的小问题。

---

## 6. 与在线 choice-token 的同题对照（只记录差异）

在线侧取**同一前向**的 label-token 读数（space `A–D`），即"在线 choice-token 路由的 BF16 复刻"，**不是 Strata GGUF 引擎实测**（引擎侧对照归 T9）。

| 项 | 值 |
|---|---|
| 可比样本 | 14（choice 8 + noul 6；score 8 题为 `absent_reason=online_score_unsupported`） |
| `Δp_max` | min 0.0356 / median 0.2819 / max 0.9950 |
| argmax 一致率 | 0.5714 |
| pointer 对构造标签正确率 | 0.5714 |
| label-token 对构造标签正确率 | 0.8571 |

**禁止解读**：不得把上表两行"正确率"读成"在线更准"，也不得据此调参或融合——两侧对标的是同一份合成构造标签，n=14，且 §5 已说明该标签不能支撑准确率结论。允许的表述只有："在 14 个同题样本上，两轨 argmax 一致 8/14，`Δp_max` 中位数 0.28"。

---

## 7. 消融：候选位置隐藏态 vs 候选嵌入（`--opts-source prompt`）

同一批隐藏态，改用**候选短语末 token 的隐藏态**作为选项表示（仅文本样本有该位置；图像留出行不参与本消融，避免用零向量评估）：

| 类型 | 训练/留出 | 准确率 | NLL |
|---|---|---|---|
| choice | 9 / 6 | 0.5 | 90.1431 |
| noul | 9 / 6 | 1.0 | 0.0 |
| score | 9 / 6 | 0.8333 | 0.7819 |

总体 18 行准确率 0.7778、ECE 0.1819，明显好于主线（0.5238 / 0.3553）。**但这不是"更好的头"**：留出行只剩文本（18 行）、choice 的 NLL 高达 90（极端自信且错），且图像题用不了这条路径。它证明的是**这条提取路径（候选位置隐藏态）本身可用、可训练**，可作为 T9 头冻结时的候选表示；主线仍以全样本一致的 embed 路径为准。

---

## 8. 未做 / 未闭合（显式列出，不沉默）

| # | 项 | 状态 | 说明 |
|---|---|---|---|
| 1 | 真实任务准确率 | `当前不可判定` | 无人工标注（无 Cohen's κ），合成标签不得用于准确率（AC-13） |
| 2 | choice 留出能力 | `未闭合` | 0.25 = 随机；需要更多问题或真实标注才能判断是数据问题还是头问题 |
| 3 | 概率校准 | `未闭合` | 总体 ECE 0.355、choice 0.708；本轮**没有**做温度标定（会变成"用留出集调参"，等于自证） |
| 4 | GGUF 引擎侧对照 | `未开始` | 只能在 T9 真机跑；本轮只有 BF16 复刻读数 |
| 5 | 离线轨进 ack | `不适用` | `t9_bind_ack.md` §6.1 B1/B2 明确禁止 |
| 6 | `q-n03/q-n04/q-n07` 图像题 | `已排除` | 合成场景里标签恒定（恒 `no`），无学习信号，已在数据集里标 `usable_for_training=false` |
| 7 | 视觉预处理真机链路 | `未开始` | `cpp_smart_resize` / 生产 SVE 未接；本轮图像走 HF `AutoImageProcessor` |
| 8 | GN-004 独立审查 | `未发起` | 当前为 subagent 上下文无法拉起；**请主线程在合流前对本产出执行 GN-004 或人工替代审查** |
| 9 | 锚点同步（`current-note.md` / `.trae/documents/`） | `未做` | 本轮写入边界只允许 `build/motivation_v2/` 与 `data/reports/motivation_v2/`；需主线程按 rules-5 补写交接与变更留痕 |

---

## 9. 三段交接

### (1) 工程过程

1. 读 `t6_question_bank.json`（24 问 + question_meta 的 `execution_track`/`requires_calibration`）、`t6_jev_questions.md` §14、`t9_bind_ack.md` §6.1、`bf16_load_report.json`（加载路径 / prefill 8.6–10.2 s / Pointer 头 1.05–1.12 M / 0.50–1.65 ms）、`t10a_vision_calibration.md` §2.2/§2.3（`synthetic_rendered` 合法性）与 `t10a_calibration_dataset_meta.json`（36 族合成场景）。
2. 写 `pointer_build_dataset.py` → 产出 `pointer_dataset.json`（60 样本，57 可用，正 57 / 负 162）。
3. 写 `pointer_extract_hidden.py`，先 `--modality image --limit 1/2` 冒烟：修掉两处必错——`<|image_pad|>` 未展开（features 80 vs tokens 1）、缺 `mm_token_type_ids`；然后按时间盒跑全量（57/57，602 s）。
4. 写 `pointer_train.py`，训练主线（embed 选项）+ 消融（prompt 位置选项），组切分断言 `overlap=[]`。
5. 写 `pointer_eval.py`，修正 score 行（K=5 无 label-token 分布）的广播错误后产出逐题结果与 ECE。
6. 写 `pointer_make_report.py` 汇总 `pointer_training_report.json`（所有数字从 stage 文件复制，不手打）。
7. 产出本文件。

### (2) 交接状态

| 项 | 状态 |
|---|---|
| 数据集构造（24 问 × 候选 × 正/负） | **已闭合**（`pointer_dataset.json`，标签口径显式） |
| 隐藏态提取（冻结主干、npz 缓存） | **已闭合**（57/57，602 s，未截断） |
| 三头训练（choice/noul/score） | **已闭合**（`heads.pt`，2,624,005 参数） |
| 留出评估 + ECE | **已闭合**（但见 §8：能力/校准均**未闭合**） |
| 在线同题对照 | **已闭合**（仅 BF16 复刻读数，n=14） |
| 候选位置隐藏态消融 | **已闭合**（可用，但不作为主线结论） |
| 真实泛化能力 | **当前不可判定**（无人工标注） |
| GN-004 | **未发起**（subagent 上下文，需主线程补） |

### (3) 最终结果

- 产出物：`pointer_build_dataset.py`、`pointer_extract_hidden.py`、`pointer_train.py`、`pointer_eval.py`、`pointer_make_report.py`、本文件；`pointer_dataset.json`、`pointer_extract_report.json`、`pointer_extract_console.log`、`pointer_train_result.json`、`pointer_train_result_promptopts.json`、`pointer_eval_result.json`、`pointer_eval_result_promptopts.json`、`pointer_training_report.json`；缓存 `pointer_cache/hidden_states.npz`、`pointer_cache/heads.pt`、`pointer_cache/heads_promptopts.pt`。
- 可验证证据：脚本退出码 0；`pointer_extract_report.json → verdict.status="ok"`（57/57、`truncated_by_budget=false`）；`pointer_train_result.json → split.overlap=[]`；`pointer_training_report.json → status="ok"`。
- 未验证：真实标注准确率、温度校准后的 ECE、GGUF 引擎侧对照、生产视觉链路。
- 回退锚点：删除 `build/motivation_v2/pointer_*`、`build/motivation_v2/POINTER_TRAINING.md`、`data/reports/motivation_v2/pointer_*` 即可；不影响任何契约、mock、源码与既有报告。

---

## 10. 复跑命令

```powershell
cd c:\CX-S
python build/motivation_v2/pointer_build_dataset.py
python build/motivation_v2/pointer_extract_hidden.py --time-budget-s 2100
python build/motivation_v2/pointer_train.py --tag main --opts-source embed
python build/motivation_v2/pointer_train.py --tag promptopts --opts-source prompt
python build/motivation_v2/pointer_eval.py --tag main
python build/motivation_v2/pointer_eval.py --tag promptopts
python build/motivation_v2/pointer_make_report.py
```

冒烟（约 1.5 min，只验多模态链路）：`python build/motivation_v2/pointer_extract_hidden.py --modality image --limit 2 --time-budget-s 900`
