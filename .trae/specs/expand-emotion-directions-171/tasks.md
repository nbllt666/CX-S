# 171 情绪方向注入体系 - 实施计划

> 状态：实现阶段收尾（2026-12-19 T9 总验收回填）——`completed` 12（T0、T1、T2、T3、T4、T6a、T6b、T6c、T6d、T7b、T7c、T8）/ `blocked` 3（T5、T7、T9，均有 Blocked By + Unblock Condition）/ `pending` 0。T2 全量 127,200 篇已完成；T3 全量方向已闭合（已登记偏差：TR-3.2 `yearning` 0.998989<0.999，人类裁决 A 接受）；T4 全量 106 词诊断已闭合；T5 106 词注册已交付（全 draft/不可注入，行为门控 blocked）；T9 验收矩阵完成：AC pass 13 / partial 4（AC-2/3/4/18）/ blocked 1（AC-6）/ fail 0，NFR-1 原 fail（+84 MiB；**2026-12-20 修复后复测 pass +6 MiB**，见 `vram_delta_20261220.json` 与 `.trae/documents/20261220_模块0_上一轮授权收尾.md`），TR-9.2 两仓 0 failed + 契约 PASS，AC-12 rubric 4/5；整体交付未闭合，待人类裁决 B1–B10（行为层验收协议提案、s0601 授权、NFR-1 口径等）。**2026-12-20 授权收尾更新**：B3 s0601 已闭合（public 3 新文件 + BASELINE 27 文件 PASS + 34 passed）、B5 NFR-1 已闭合 pass（+6 MiB）、B1 协议已裁决但 pilot3 pass=false（`accepted_words=[]`，抽检待回填）、B2/B4 保持 blocked、B8 未变、B6/B7/B9 按现状登记；checklist 57/58（唯一缺口 F AC-6）；T5/T7/T9 仍 blocked。首版范围：106 方向（105 情绪 + 奶茶）、第 20 层单层标定、Qwen3.6 单卡线、槽位 256、可自定义动机动力学。

## 依赖关系

```
T0 目录与契约
 ├─ T1 槽位扩展（引擎+cx_steer）
 │    └─ T5 方向注册与标定 ── T7 注入与 A10 真机
 ├─ T6a 动力学核心 ── T6b 配置与插件 ── T6c 情绪派生与词选择 ── T6d 强度旋钮
 └─ T8 Qwen4 协议文档（独立）
T2 故事生成 ── T3 残差提取 ── T4 12选1与PCA
                    └──────── T5
T9 总验收（依赖 T1-T8）
```

- T2 与 T1 可并行；T3 依赖 T2；T4 依赖 T3；T5 依赖 T1+T3；T6c 依赖 T6a+T6b+T0；T7 依赖 T5+T6c。
- T1 修改 `vendor/strata`，需备份与回退；T7 真机用 GPU1。

## Task 0: 方向目录与契约草案

- **Status**: `completed`
- **Evidence（2026-12-13 核验）**: `data/generated/emotion171/catalog.json` = 106 项 / 14 个情绪类 + `special` / slot 0–105 唯一连续 / 106/106 带 `valence`+`arousal` / `max_dirs=256` / 全 `status=draft`；schema 草案在 `drafts/emotion_direction_catalog.schema.json`、`drafts/motivation_dynamics.schema.json`（未落 `public/`）；上游 `cx_steer/ids.py::MAX_DIRS=256`、`vendor/strata/engine/src/steer/steer_protocol.h::kMaxDirs=256`；`tests/test_emotion171_schemas.py` 13 例通过。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 生成 106 项目录（`dir_id`、`label_zh`、`category`、`dir_slot`、`valence`、`arousal`、`status=draft`）。
  - 新增 `emotion_direction_catalog.schema.json` 与 `motivation_dynamics.schema.json` 草案。
  - 按 s0601 写影响面（`max_dirs`、`directionSelection`、新 schema），草案放 spec 目录，不写 public。
- **Acceptance Criteria**: AC-1
- **Test Requirements**:
  - `rule` TR-0.1: 106 项、14 类、slot 唯一连续、schema 通过、sha256 可复算。
  - `rule` TR-0.2: 每项有 valence/arousal；奶茶 `category=special`。
- **Notes**: 171 词扩展只新增目录项。

## Task 1: 槽位扩展 16 → 256

- **Status**: `completed`
- **Evidence（2026-12-13 核验）**: `cx_steer/ids.py`（`MAX_DIRS=256`、`LEGACY_MAX_DIRS=16`）；`steer_protocol.h`（`kMaxDirs=256`、`kSteerErrDirSlot` 区间同步）；`t1_build_slot256.log` 新二进制 `sha256=ed09f5d2…`；`t1_slot256_e2e_105.log` slot 105 端到端 2 passed（352 s）、`t1_slot256_e2e_legacy16.log` 旧 16 路径 4 passed（358 s）；`tests/test_steer_slots_256.py` 覆盖 slot 256 被拒、106 方向落 0–105、旧 16 回退。**缺口**：TR-1.3「显存增量 ≤8 MB」无独立实测读数（本次未测，不做结论）。
- **Priority**: high
- **Depends On**: T0
- **Description**:
  - `cx_steer/ids.py` 的 `MAX_DIRS` 改 256（或从 `max_dirs` 读取，上限 256）。
  - 引擎 `steer_protocol.h` 的 `kMaxDirs` 改 256；方向表分配与 kernel 索引同步；`kSteerErrDirSlot` 范围同步。
  - `steer_vectors.json` 生成器与新目录声明 `max_dirs=256`；旧 16 继续可用。
  - 备份二进制与源码；编译；失败回退。
- **Acceptance Criteria**: AC-2
- **Test Requirements**:
  - `rule` TR-1.1: 旧 16 产物回归逐字节不变。
  - `rule` TR-1.2: `dir_slot=105` 可用、`256` 被拒。
  - `rule` TR-1.3: 显存增量 ≤8 MB。
- **Notes**: 与 T9a GBIND 改动同批编译，注意冲突。

## Task 2: 故事生成（论文规模）

- **Status**: `completed`（T2a：烟雾 24 篇 + 484 篇已完成；T2b：**全量 127,200 篇已完成 2026-12-19 16:25:51**——106 文件各 1,200 篇、0 坏行、0 失败、9 长度异常；来源 W4A16+nvfp4 117,621 / W4A16+bf16KV 8,211 / 旧 Q4_K_XL 1,368；耗时 16,695.7 s、6.856 篇/s；泄漏检查 255/127,200=0.20%、format_issues=0 → `leak_check_full.json`。此前 2026-12-19 11:47:36 第三次续跑，106 词×100 主题×12 篇，已有 12,739 篇（旧 Q4 GGUF 1,369 + W4A16 bf16 KV 8,210 + W4A16 nvfp4 KV 3,160）+ pending 114,461；状态 `data/reports/motivation_v2/gen_vllm_state.json`，JSONL 落 `build/motivation_v2/emotion171/stories/<word>.jsonl`；新样本带 `kv_cache_dtype=nvfp4`，旧样本以 `model_revision`/`generator` 区分。双 TP1（慢 25×）与 DP2+EP2 专家并行（192 并发 466 tok/s，慢于 TP2+nvfp4 1038.9 约 2.2×）均实测否决，见 `.trae/documents/20261219_模块0_动机v2_双实例与KV量化实验.md`）
- **Evidence（2026-12-13 核验）**: `gen_daemon_summary.json`（`run_id=t2b_expand480`：12 批全部 `status=ok`、0 失败批、新增 360 篇、`on_disk_total=480`、wall 2990 s、`progress_pct=100`）；`leak_check_480.json`（480 篇、泄漏 2 篇 = 0.42%、格式问题 0）；`leak_check_smoke.json`（烟雾 24 篇）；`pilot_T2a_smoke_20261213.md` 明示「pilot 14,400 篇未开始」「全量 127,200 篇未开始」、>200 字 23 篇（4.8%）。**2026-12-19 已补齐**：106 词全量 127,200 篇完成（`leak_check_full.json`：泄漏 255 = 0.20%、format_issues=0、length_outliers=9、允许名单豁免 433）；pilot 12 词规模由全量覆盖。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - **T2a Pilot**：先对 12 个代表词跑满论文口径（100 主题 × 12 篇/词 = 14,400 篇），验证生成质量、泄漏率、单篇耗时与成本，产出 pilot 报告。
  - **T2b 全量**：106 词 × 1200 篇 = **127,200 篇**；分批（按词/类别）生成，断点续传、去重、进度日志、失败重试。
  - 每篇 100–200 字，prompt 明确禁止出现该词及同义词；记录 seed/temperature/model_revision/prompt_version/topic/story_id。
  - 泄漏检查：扫描该词与同义词，命中标 `leak=true` 并排除。
  - 成本估算：按实测单篇耗时推算总机时；若超过可接受窗口，报告并请求人类决定是否缩规模。
- **Acceptance Criteria**: AC-3
- **Test Requirements**:
  - `rule` TR-2.1: pilot 12 词各 ≥1200 篇（或 ≥95% 成功并记录缺口）；全量按批次完成并记录进度。
  - `rule` TR-2.2: 泄漏项被标记排除；同 seed/prompt 可复现。
  - `rule` TR-2.3: 批次断点可恢复、重复 story_id 被拒。
- **Notes**: GPU1；可用 GGUF 或 BF16；生成与 T1 编译可并行。

## Task 3: 单层残差提取

- **Status**: `completed`（2026-12-19 W4A16 vLLM 全量路线；**已登记偏差（人类裁决 A，2026-12-19）**：run1/run2 两轮独立全量提取各 127,200 prompts（2,274.0 s / 2,343.4 s，6,856–7,065 prompt-tok/s），均捕获 127,199/127,200（唯一缺失 `guilty_t080_s01`：47 tokens < token_start=50 无可用位置）；由 run1 构建 106×2048 全量 `directions.npz`（行范数 1.0、0 NaN/0 Inf、`layer=20`、`token_start=50`、`residual_norm_typical=3.2917`、`delta_norm` 中位 0.0706）；TR-3.2（run1 vs run2 逐词方向 cos）：mean **0.999834** / min **0.998989**（`yearning`，delta_norm 0.0227 为 106 词最小）→ **1/106 词 <0.999，`pass_ge_0.999=false`**；**2026-12-19 人类裁决选 A：接受边缘偏差、如实记录为未达阈值，T3 据此闭合（偏差已登记）**；此前 100 篇/词 W4A16 两轮 TR-3.2 min 0.997711 false（已归档 `directions_100perword.npz` / `directions_repeat_verify_100perword.json`）；BF16 全量因 CPU offload 固定开销放弃，改 vLLM 0.34 插件抓 `layers[19]`（= HF hidden_states[20]）残差（smoke120 vs BF16 逐篇 cos mean 0.9838 / min 0.9756）；模型口径 Qwen3.6-35B-A3B-W4A16（`Qwen3.6-35B-A3B-W4A16-88plug`，vllm-0.34.0，TP2，nvfp4 KV，enforce_eager），与前 12 词 BF16 方向不同源）
- **Evidence（2026-12-19 W4A16 全量；2026-12-13 的 12 词证据仍有效）**: W4A16 全量：`data/generated/emotion171/{directions.npz,directions_stats.json}`（106×2048 f32、每词 1,199–1,200 篇、仅 `guilty` 1,199、`words_below_max={"guilty":1199}`）；`w4a16_story_vectors_127200.npz`（127,199×2048，run1，日志 `w4a16_full127200_extract.log`）与 `w4a16_story_vectors_127200_repeat.npz`（run2，`w4a16_full127200_repeat_extract.log`）；`w4a16_validation.json`（smoke120 vs BF16 hidden_states[20] cos mean 0.9838 / min 0.9756 / max 0.9879）；`directions_repeat_verify.json`（TR-3.2：direction cos min 0.998989 / mean 0.999834 / max 0.9999827，worst `yearning`，1 词 <0.999，`pass_ge_0.999=false`；story cos min 0.999036 / mean 0.999871；`dup_cos_mean=0.99494`）；`directions_100perword.npz` + `directions_repeat_verify_100perword.json`（旧 100 篇/词归档，min 0.997711）。12 词 BF16：`t3_extraction_12.md`；`directions_12.npz` = 12×2048 float32、行范数 1、无 NaN/Inf、`layer=20`、`token_start=50`；`residual_norm_typical=3.7017`；`directions_12_verify.json` 逐词 cosine 最小 0.99946。**缺口**：TR-3.2 全量 1/106 词 0.998989 <0.999；`guilty_t080_s01` 因 47 tokens<token_start 未入统计（127,199/127,200）。
- **Priority**: high
- **Depends On**: T2
- **Description**:
  - 第 20 层残差，**从第 50 token 起**对每篇故事 token 求均值；每词跨故事均值 `μ_word`；106 词总均值 `μ_global`；`v_word = normalize(μ_word − μ_global)`。
  - 输出 `directions.npz`（106×2048 float32）与统计（`n_stories`、`token_start=50`、`residual_norm_typical`）。
- **Acceptance Criteria**: AC-4
- **Test Requirements**:
  - `rule` TR-3.1: 106/106 方向 `[2048]`、`‖v‖₂=1`、无 NaN/Inf。
  - `rule` TR-3.2: 重复提取 cosine ≥0.999。
- **Notes**: 时间盒 60 分钟；复用 HF 探针路径。

## Task 4: 12 选 1 与 PCA 几何

- **Status**: `completed`（12 选 1 与全量 106 词诊断已交付并通过 GN-004 警示放行；0.60 未达已如实报告；2026-12-18 人类裁决：0.60 不作 steering 闸门，T4 仅作表示诊断，注入验收改行为层 A/B；首版高区分词候选须按 token 级逐类召回复核；证据链完成、最佳轮 0.4583 < 0.60；**2026-12-19 全量 106 词诊断完成**（subagent `7268df4b-22c3-4928-82e6-bee2175e97cc`）：`emotion171_validation_106.md` + `emotion171_pca_106.json`（两两 cos mean −0.0044 / min −0.8105 / max 0.9793；SVD 90% 能量 16 维；PCA PC1–PC5 27.73/19.02/15.58/4.76/3.97%；PC1×valence −0.7255 / ×arousal +0.3650；106 选 1 留出 topic 0..79→80..99：raw_cos 0.01423、centered_cos 0.04190、euclid_mu 0.04014 vs baseline 0.009434；类内 cos 0.4428 vs 类间 −0.0409））
- **Evidence（2026-12-13 核验）**: `emotion171_validation_12.md` / `emotion171_validation_12.json`：Round 0 `raw_cos` 0.1417（17/120）、Round 1 `centered_cos` **0.4583**（55/120，95% CI 0.372–0.547）、Round 2 `euclid_mu` 0.4417（53/120）、随机基线 0.0833、同数据泄漏上界 0.9167；含逐类准确率、混淆矩阵、复现命令；PCA `emotion171_pca_geometry.json/.png`（PC1 18.90%、PC2 17.37%、累计 36.27%；PC1×valence −0.499/×arousal −0.379、PC2×valence −0.719/×arousal +0.730）；`t4_improvement_plan.md` + `t4c_improvement_analysis.json` 给出根因（topic η²=0.196 vs word η²=0.141；前 5 PC 内 2.6:1）与 GPU 重提取路线。**不写成 completed**：门槛 0.60 未达（差 0.1417），且仅 12 词 / 120 篇；调参轮次已单列（Round 0 为主结论）。**T4d（2026-12-18，`t4d_paired_difference.json/.md`）**：配对去同主题质心后 token 480 词方差解释率 +1.73%→+6.14%、paired 12 选 1 0.4437→0.5500（历史最佳，仍 <0.60）；故事 120 −5.34%→−0.40%（仍负）；共享主题学习曲线外推 m=99 仅 0.543(L20)/0.573(L30) <0.60；根因重排为主题主导 + 高维过拟合（见 `t4_root_cause_analysis.md` 修订版）。**T4e（2026-12-18，`t4e_cross_precision.json/.md`）**：Qwen3.6 BF16 ↔ UD-Q4_K_XL GGUF 同 120 篇，最佳对齐引擎 dump layer 19（= HF hidden_states[20]），方向余弦 0.9986（min 0.9979）、raw 0.9998、12 选 1 0.4583 vs 0.4583；引擎 layer 20 方向余弦 0.964（acc 0.4667）→ HF hidden_states 与引擎层号差 1，层约定待裁决；跨 Qwen4 W4A16 未测。
- **Priority**: high
- **Depends On**: T3
- **Description**:
  - 留出故事做 12 选 1，报告逐类准确率、混淆矩阵、样本量、基线 0.083。
  - 对 106 方向做 PCA，报告前两主成分与 valence/arousal 的相关性。
  - 结果写 `data/reports/motivation_v2/emotion171_validation.json`。
  - <0.60 时如实报告并分析原因。
- **Acceptance Criteria**: AC-5
- **Test Requirements**:
  - `rule` TR-4.1: 报告含准确率/混淆矩阵/样本/基线/复现命令。
  - `rule` TR-4.2: PCA 几何结果与解释；调参轮次单独记录。
- **Notes**: 目标参考实验 0.81，首版不承诺绝对值。

## Task 5: 方向注册与标定

- **Status**: `blocked`（Blocked By：行为层验收指标与业务样本口径待人类定义（提案 `behavior_acceptance_protocol_proposal.md` 待裁决 Q1–Q5）；行为门控 `behavior_acceptance_12.json` pass=false 且 106 词行为层未验收 → 106 条全 `draft`/`injectable=false`；Unblock Condition：人类裁决协议 → 行为层验收 `pass=true` + `accepted_words` → 重跑 `register_directions.py` promote `catalog.json`。注册完成，但 12/12 方向 `draft`、`injectable=0`；2026-12-19 已同步 engine layer 19 + 行为层 gate；行为层内部 pilot `t7_behavior_ab_pilot` 已完成 `pass=false`、`accepted_words=[]`（10 条自建意图脑 prompt、3 词×c 三档、baseline 噪声 0、最大 |Δ|0.7 未达判据）→ `behavior_acceptance_12.json` pass=false、reason=`behavior_acceptance_failed`；首版 3 词 `pilot3_selection.json`；跨模型 Qwen4 W4A16 仍缺权重；故仍未闭合；**2026-12-19 全量 106 词注册完成**（subagent `66fdfaf2-37e0-420b-89a3-12ca6c9e5571`）：`pairs.json`/`steer_vectors.json`/`presets.json`/`registration.json` 更新为 106 词/212 slots（正向 0..105、反向 128..233，`max_dirs=256`，仅 engine layer 19、`source_direction_layer=20`、QSA、`residual_norm_typical=3.2917`、preset `emotion106_l19`、`dir_registry_sha256=d7ea727801d30ca0dd33ccbf4a73bfae70098ba74b3ee435127027ccc7ba274a`）；新增 `directions_106_calibration.json`（106 条全 `draft`/`injectable=false`；105 条 reason=`behavior_acceptance_failed`，`yearning` reason=`verify_cosine_below_0.999` + `accepted_by_human=true`；gate 记 `verify_cosine_min=0.998989`、`human_decision="A"`）；`tests/test_emotion171_registry.py` 14 passed、`check_public_contracts.py` PASS；`catalog.json` 未 promote；T5 仍 in_progress（行为门控未过 → 全 draft））；**2026-12-20 授权收尾**：人类批准行为层协议默认值（Q1-B/Q2-A/Q3-B/Q4-A/Q5-D）→ 行为层 pilot3 已执行 **pass=false**、`accepted_words=[]`（`behavior_prompts_v1.json` 30 条 leak_scan 通过；baseline 90 GEN + 注入 3 词×c=0.3×30×2=180 GEN + 裁判 270；噪声地板 0.0、exact 1.0、解析失败率 0.74%、逐轴 |mean_delta| 最大 0.345、同向最多 5/30 均未达阈；`behavior_acceptance_pilot3.json/.md`、`behavior_ab_raw_pilot3.json`；人工抽检表 36 条 `pending`；未改 `catalog/registration/directions_106_calibration.json`、无自动 promote）→ 方向仍全 `draft`/`injectable=false`；**T5 仍 blocked**（Unblock：人类回填人工抽检（`ASK-20261220-01`）+ 裁决 106 词阶段 B/失败处置（`ASK-20261220-02`）→ 行为层 pass → promote））
- **Evidence（2026-12-19 更新）**: 注册产物 `pairs/steer_vectors/presets/calibration/registration` 全部 `layer=19`、`source_direction_layer=20`、`layer_group=QSA`（preset `emotion12_l19`）；`steer_vectors.json` 仅 `directions.<slot>."19"`；门槛改为「复算 cosine ∧ 行为层报告 pass」；`tests/test_emotion171_registry.py` 15 passed（含 `test_registration_stays_draft_until_behavior_gate`、`test_behavior_report_pass_allows_calibration`）；T4 最佳轮 0.4583 仅记录（`t4_gate_active=false`）。
- **Evidence（2026-12-13 核验）**: `t5_registry_12.md`；产物 `data/generated/emotion171/{pairs,steer_vectors,presets,directions_12_calibration,registration}.json`（`max_dirs=256`、`residual_norm_typical=3.7017`、24 slots、`dir_registry_sha256=c8ae6338…` 由真实 `load_pairs()` 复算且重复注册逐字相同）；`tests/test_emotion171_registry.py` 12 例通过（含未标定拒注入 `direction_uncalibrated`）。**缺口**：T4 0.4583 < 0.60 → `status` 保持 `draft`、`promotion_applied=false`；106 词注册未做；其余 39 层 `engine_loadable=false`。
- **Priority**: high
- **Depends On**: T1、T3
- **Description**:
  - 106 方向写入 `pairs.json`/`steer_vectors.json`/`presets.json`，`max_dirs=256`。
  - 首版只标定 engine layer 19（源 HF hidden_states[20]，T4e 实测对齐）；其余层 `uncalibrated` 不得注入。
  - 生成 A10 所需方向表与典型范数；有验证证据才把 status 升为 calibrated。
- **Acceptance Criteria**: AC-2、AC-10
- **Test Requirements**:
  - `rule` TR-5.1: 106 方向注册、slot 与目录一致、`dir_registry_sha256` 可复算。
  - `rule` TR-5.2: draft/未标定层被预检拒绝，记录 `direction_uncalibrated`。
- **Notes**: 确认第 20 层在可注层集合内。

## Task 6a: 动机动力学核心

- **Status**: `completed`
- **Evidence（2026-12-13 核验）**: `c:\CX-O\CX-O-SERVER\server\autonomy\core\affect\dynamics.py`（`step` / `step_sequence` / `initial_state`；`growth_curve` ∈ linear/exp/logistic；`coupling_mode` ∈ linear/tanh；`impulse_mode` ∈ linear/tanh；`PRESET_LINEAR` / `PRESET_NONLINEAR` + `resolve_preset()`；显式 `dt`、无 wall clock）；`tests/test_affect_dynamics.py` 32 例通过（确定性、边界/锁死/震荡、W/I 改配置行为变化）。
- **Priority**: high
- **Depends On**: T0
- **Description**:
  - 实现纯函数 `step(state, event, dt, config) -> state`：
    `n_i ← clamp(n_i + dt*(g_i(n) − d_i*(n_i − s_i) + C_i(Δn)) + Imp_i(event), lo_i, hi_i)`
    增长曲线支持线性/指数/logistic；耦合 `C_i` 支持线性 `W·Δn` 或 `tanh(W·Δn)`；冲量 `Imp_i` 支持线性或 `tanh(I)`。
  - needs 目录、setpoint、上下限、耦合矩阵 W、冲量矩阵 I、非线性开关与参数全部来自配置。
  - 提供 `linear` 与 `nonlinear` 两套预设，可一键切换。
  - 显式时钟（`ctx.now`/`dt`），无 wall clock、无随机；`config_version` 记录。
  - 边界保护：不越界、不锁死、连续负向不震荡放大、无 NaN/爆炸。
- **Acceptance Criteria**: AC-7
- **Test Requirements**:
  - `rule` TR-6a.1: 固定输入两次输出逐字段一致。
  - `rule` TR-6a.2: 长序列边界/锁死/震荡测试通过。
  - `rule` TR-6a.3: 耦合矩阵与冲量矩阵改配置后行为随之变化。
- **Notes**: 纯函数，便于回放与参数扫描。

## Task 6b: 配置与插件

- **Status**: `completed`
- **Evidence（2026-12-13 核验）**: `server/autonomy/core/affect/{config_loader.py,dynamics_config.py,plugins.py}`（四类配置加载、热加载 + `config_version`、非法配置拒绝并保留旧配置、`on_event_impulse`/`on_decay`/`on_emotion_map` 钩子异常回退不阻断）；`tests/test_affect_config_loader.py` 53 例、`tests/test_affect_dynamics_config.py` 29 例、`tests/test_affect_config_binding.py` 9 例通过。
- **Priority**: high
- **Depends On**: T6a
- **Description**:
  - 配置加载：`needs_catalog.json`、`dynamics.json`（W/I/曲线）、`emotion_mapping.json`、`episode.json`；支持热加载与 `config_version`。
  - 非法配置被拒并保留旧配置；记录原因。
  - 插件钩子：`on_event_impulse`、`on_decay`、`on_emotion_map`；异常回退默认并记录，不阻断主循环。
- **Acceptance Criteria**: AC-8
- **Test Requirements**:
  - `rule` TR-6b.1: 四类配置改动各一组测试，热加载生效不重启。
  - `rule` TR-6b.2: 非法配置拒绝、旧配置保留；插件生效/异常回退。
- **Notes**: 配置 schema 与 T0 的 `motivation_dynamics.schema.json` 对齐。

## Task 6c: 情绪派生与词选择（CX-S 判定服务）

- **Status**: `completed`
- **Evidence（2026-12-13 核验）**: `cx_serve/affect_decision.py`（`decide()`、`EmotionCatalog`/`catalog_from_mapping`、`top_k` 1..N 校验、`_speaker_split` 区分 AI 自身/用户情绪、`DirectionIntent` 字段含 `trace_id`/`config_version`）；契约存根 `public/interface_stub/cx_serve/affect_decision.pyi`；`tests/test_affect_decision.py` 18 例 + `tests/test_cx_serve_affect_routes.py` 21 例通过（CX-O 侧只经端点调用，不加载判定模型）。
- **Priority**: high
- **Depends On**: T6a、T6b、T0
- **Description**:
  - 在 **CX-S** 新增 `cx_serve/affect_decision.py`：`decide(state, episode, knob) -> {emotion_word, direction, intensity, intent}`；由动力学状态 + appraisal 计算 `valence`/`arousal`/`intensity`，映射到 106 词坐标，最近邻 + 类别先验选 top-k（默认 top-1，可配 top-2）。
  - 生成 `DirectionIntent`（命中词、规则 id、置信度、强度、候选、trace_id、config_version）。
  - AI 自身与用户情绪分开：只有自身情绪进注入，用户情绪只作 appraisal 输入并标置信度。
  - CX-O 不加载判定模型，只通过受保护端点调用 CX-S；保留 needs 动力学状态与事件。
  - 旧 valence/calm/focus 可配置共存。
- **Acceptance Criteria**: AC-9、AC-15
- **Test Requirements**:
  - `rule` TR-6c.1: 高正/高负/中性三组产生不同方向或明确 unavailable。
  - `rule` TR-6c.2: 说话者区分；用户强负面 + AI 平稳时不复制用户情绪。
  - `rule` TR-6c.3: 旧三对共存与优先级测试。
  - `rule` TR-6c.4: CX-O 进程无判定模型依赖；判定往返带 trace_id。
- **Notes**: 判定服务在 CX-S 内可单测，不依赖 HTTP。

## Task 6d: 注入强度旋钮（理性 ↔ 情绪化）

- **Status**: `completed`
- **Evidence（2026-12-13 核验）**: `cx_serve/affect_decision.py`（`resolve_knob()`、`coefficient()=c_max×knob^γ`、`knob_audit_fields()`、`KnobRejection`）；`tests/test_affect_knob.py` 22 例通过（五档单调、0 档不注入、归零即时置 0、shadow 只出影子、超上限/变化过快拒绝并审计）。**注**：旋钮与真机注入的端到端绑定见 T7（`draft` 前提下只验证链路）。
- **Priority**: high
- **Depends On**: T6c、T7
- **Description**:
  - 实现 `emotion_intensity ∈ [0,1]` 旋钮，`c = c_max × knob^γ`（γ 可配，默认 2.0）；每层 `c_max`、全局上限、变化率限制可配。
  - 0 档不注入；1 档 `c=c_max`；归零立即置 0 且下一轮不注入；shadow 下只影响影子报告。
  - 旋钮状态进入 API/UI 与审计（knob、c、config_version）；超上限/变化过快拒绝并记录。
  - 与 T7 注入链路打通：旋钮值在 precheck 前确定，进 execution artifact 的 α/强度字段，A10 按实际值绑定。
- **Acceptance Criteria**: AC-13
- **Test Requirements**:
  - `rule` TR-6d.1: 五档（0/0.25/0.5/0.75/1）c 单调且符合 `c_max × knob^γ`。
  - `rule` TR-6d.2: 0 档不注入、归零后不注入、shadow 只出影子。
  - `rule` TR-6d.3: 超上限/变化过快被拒并审计。
- **Notes**: 默认值建议 0（理性），显式开启。

## Task 7: 注入与 A10 真机

- **Status**: `blocked`（Blocked By：T5 calibrated（方向全 `draft`/行为门控 pass=false）+ 106 词 loadable 表未生成；Unblock Condition：B1 解除 → 按 106 词注册表重生成 `steer_vectors_loadable.json`（去 `test_only`）→ 真机跑 106 方向注入 + A10。注入链路与 A10 已闭合；方向仍 `draft`、`behavior_acceptance_pending`，行为层效果未验证；**2026-12-20**：行为层 pilot3 已执行 **pass=false**/`accepted_words=[]`（人工抽检待回填、106 词阶段 B 待人类裁决）；NFR-1 修复后 steer 表稀疏分配语义回归通过（无 steer 31 tokens 与注入 26 tokens 改前/改后逐 token 一致、`STEER_OK`/审计字段一致，`nfr1_regression_20261220.json`）→ 仍 **blocked**（Blocked By：T5 calibrated + 去 `test_only` 的 106 词 loadable 表））
- **Evidence（2026-12-13 核验）**: `t7_injection_12.md` / `t7_injection_12.json`：`steer_vectors_loadable.json`（24 slots × 1..39 层、非零层仅 20、`sha256=8f253fee…`）被引擎接受 `LOAD_OK`（`256 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots`）；happy/sad/calm × c∈{0.1,0.2,0.3} 共 9 次注入全 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`、clamp 命中 0；归零 `STEER enabled=false` 后 2 轮无 steer_audit（TR-7.2 满足）。**缺口**：TR-7.1 的「A10 通过」未执行（报告 §124 明示未跑 A10，α≤0.976 仅作旁证）；方向仍 `draft`（T4 0.4583 < 0.60），不宣称情绪效果；39 层标定未做。**2026-12-18 层修正重跑**：T4e 实测 HF hidden_states[20] ↔ 引擎 dump layer 19（方向余弦 0.9986），人类裁决注入改 engine layer 19；`steer_vectors_loadable.json` 非零层改 19（T5 源行 20→19，sha256 `f3ccfdb4…c744d4`），9/9 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`，归零两轮无审计行；标定用 layer 19 QSA（h_norm=3.1592、p_bar=−0.003457、sigma=0.385469）。**2026-12-19 最新重跑（首版 3 词 jealous/afraid/nostalgic，slots 71/85/45）**：新表 sha256 `45a74343…612d78`；13 轮 105.1 s，9/9 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`；归零两轮无审计；`t7_a10_layer19.py` 124 probe × 3 词 × c 三档 A10 **9/9 PASS**（全局 max_ratio_final=0.02930 ≤ 0.07）。方向仍 draft（`behavior_acceptance_pending`，行为层 A/B 未开始）。
- **Priority**: high
- **Depends On**: T5、T6c
- **Description**:
  - Qwen3.6 真机用 `c × 典型残差范数 × 单位方向` 注入 engine layer 19（源 HF hidden_states[20]），c 取 0.1/0.2/0.3 三档扫描。
  - A10 精确绑定；记录 `applied/units/degraded`、t4/t5（若 GBIND 已落地）。
  - 至少 3 个不同情绪方向注入成功；人工抽检生成文本的情绪倾向，不宣称因果。
- **Acceptance Criteria**: AC-6、AC-10
- **Test Requirements**:
  - `rule` TR-7.1: 3 方向 `applied=true`、`units>0`、A10 通过。
  - `rule` TR-7.2: 未标定方向被拒；归零后不注入。
- **Notes**: GPU1；不做因果结论。

## Task 7b: Dream 章节拐点注入

- **Status**: `completed`
- **Evidence（2026-12-13 核验）**: `c:\CX-O\CX-O-SERVER\server\autonomy\core\affect\dream_chapters.py`（章节级 direction/intensity/knob/intent_id 记录、拐点规则可配、切章失败回退不阻断）；接线 `server/autonomy/dreamtalk/service.py` + `server/main.py`；`tests/test_affect_dream_chapters.py` 20 例 + `tests/test_dream_chapter_wiring.py` 10 例通过。
- **Priority**: high
- **Depends On**: T7、T6c
- **Description**:
  - Dream 生成按 `chapter` 组织；每章开始时调用 CX-S 判定，绑定该章方向与强度；章内保持稳定。
  - 拐点规则可配：章节边界、剧情转折、情绪转折阈值；关闭拐点时整篇一个方向。
  - 每章记录 `chapter_id/direction/intensity/knob/intent_id`；切章失败回退上一章或 null，不阻断生成。
  - Dream LLM 与主 LLM 使用同一注入协议与引擎。
- **Acceptance Criteria**: AC-16
- **Test Requirements**:
  - `rule` TR-7b.1: 三章以上梦境每章有独立方向/强度记录，章内稳定。
  - `rule` TR-7b.2: 拐点开关生效；切章失败回退不阻断。
- **Notes**: 章节划分由 Dream 现有结构决定；不改 Dream 内容生成逻辑，只注入。

## Task 7c: 禁止注入清单验证

- **Status**: `completed`
- **Evidence（2026-12-13 核验）**: `c:\CX-O\CX-O-SERVER\server\core\llm\client.py` 内置排除清单并写审计 `injection_excluded`（6 处调用点）；`tests/test_affect_exclusions.py` 6 例 + `tests/test_affect_excluded_entries.py` 2 例通过（摘要/记忆管理/记忆检索/打断分类/弹幕审核/插件上下文逐项零注入，全开模式亦无 steer）。
- **Priority**: high
- **Depends On**: T7
- **Description**:
  - 对摘要、记忆管理、记忆检索/归档、打断分类、弹幕审核、插件上下文逐项抓包。
  - 即使 `mode=enabled` 且四开关全开，请求体也不得含 steer（或显式 null）；审计标 `injection_excluded`。
- **Acceptance Criteria**: AC-17
- **Test Requirements**:
  - `rule` TR-7c.1: 清单逐项测试通过；全开模式下零注入。
- **Notes**: 与 T11 既有排除清单对齐。

## Task 8: Qwen4 双线协议文档

- **Status**: `completed`
- **Evidence（2026-12-13 核验）**: `.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md`（17 KB）覆盖 6 要点：挂点 GatedResidual `injection`、会话级向量、`cache_salt` 公式、`gate=0` 单位权重快路径、slot reset 清零清单、共用/不共用边界；§7.1 硬声明「本轮不实现」且明确不改 Qwen4/vLLM/public/vendor。**注**：文档性质为设计，不构成 AC-11 的实现证据。
- **Priority**: medium
- **Depends On**: None
- **Description**:
  - 写共用注入协议：情绪目录、方向语义、强度口径（c×典型范数）、GatedResidual `injection` 挂点、会话级向量、`cache_salt`、`gate=0`、slot reset 清零、共用/不共用清单。
  - 标明本轮不实现。
- **Acceptance Criteria**: AC-11
- **Test Requirements**:
  - `rule` TR-8.1: 6 要点齐全、无虚假「已实现」。
- **Notes**: 不改 Qwen4 代码。

## Task 9: 总验收与交付

- **Status**: `blocked`（2026-12-19 T9 验收矩阵/回归/契约/显存核查/s0601 就绪清单/交付说明已产出：`acceptance_emotion171_20261219.md/.json`、`regression_emotion171_t9.md`、`vram_delta_emotion171.md/.json`、`s0601_emotion171_readiness.md/.json`、`t9_acc2_acc3_recheck.md/.json`、`ac18_opposition_implementation.md`、`behavior_acceptance_protocol_proposal.md`；AC pass 13 / partial 4（AC-2/3/4/18）/ blocked 1（AC-6）/ fail 0；NFR-1 fail（+84 MiB）；TR-9.2 本次两仓 0 failed + 契约 PASS；AC-12 rubric 4/5；整体交付未闭合。Blocked By：B1–B10（行为层口径待人类定义、s0601 需人类授权、NFR-1 口径、跨 Qwen4 缺权重、AC-6 依赖 T5 calibrated 等）；Unblock Condition：人类裁决 B1–B5、B8/B9 及 s0601 授权后复评）；**2026-12-20 授权收尾更新**：B3 已闭合（s0601 新增 `public/schema` 3 文件 + BASELINE 27 文件 PASS + 34 passed，`s0601_apply_20261220.log`）；B5 已闭合（NFR-1 活跃层稀疏分配后显存 A→C **+6 MiB ≤ 8 MiB pass**，`vram_delta_20261220.json`、`nfr1_regression_20261220.json`）；B1 协议口径已裁决（Q1-B/Q2-A/Q3-B/Q4-A/Q5-D）但 pilot3 **pass=false**（`accepted_words=[]`，方向仍全 draft；人工抽检待回填 ASK-20261220-01、106 词阶段 B 待裁决 ASK-20261220-02）；B4 保持 blocked；B6 39 层维持首版单层（范围外）、B7 `guilty_t080_s01` 按 `token_start=50` 排除、B9 AC-2 三份 sha 一致/两份无基线 + AC-3 `current_undeterminable` 按现状登记（见 `.trae/documents/20261220_模块0_上一轮授权收尾.md`）。checklist **57/58**（唯一缺口 F AC-6）；**T9 仍 blocked**（Blocked By：AC-6/T5/T7 未闭合 + 跨 Qwen4 缺权重 B4；Unblock：行为层通过并 promote → 106 方向真机注入/A10 → 复评交付））
- **Evidence（2026-12-13 回归核验）**: 两仓全量已跑（见 `data/reports/motivation_v2/regression_emotion171.md`）：CX-O 6390 passed / 0 failed / 297.24 s；CX-S 三次 875 项分别为 865+1 failed、862+3 failed、866+0 failed（220–139 s）；`tools/check_public_contracts.py` PASS；`contracts/run_all_contracts.py` 8/8 PASS（7.8 s）。**缺口**：TR-9.2「两仓 0 failed」未稳定满足（CX-S 存在环境/顺序敏感失败）；契约仍为 `drafts/`（未走 s0601）；AC-12 rubric 未评分；note/documents 与独立 Review 未由本分支产出。
- **Priority**: high
- **Depends On**: T1、T4、T5、T6c、T6d、T7、T7b、T7c、T8
- **Description**:
  - 跑 AC-1～AC-17；两仓全量回归；`check_public_contracts` PASS。
  - 冻结契约按 s0601 更新并重新收敛。
  - 更新 tasks/checklist/note/documents；发起独立 Review。
- **Acceptance Criteria**: AC-1～AC-17
- **Test Requirements**:
  - `rule` TR-9.1: 每项 rule 型 AC 有独立证据；未达标标 blocked。
  - `rule` TR-9.2: 两仓全量 0 failed；契约 PASS。
  - `rubric` TR-9.3: 交付证据完整性 1-5，阈值 ≥4。
- **Notes**: 不把 12 选 1 未达标写成效果验证。

## 台账

> `actual agent id` 已尽量回填真实 UUID（来自 Task 完成后的系统 `Agent ID:` 提示）；历史行（T1/T2/T6*/T7*/T7b/T7c/T8）未获得系统提示，保持「待回填」，按 rules-7 不臆造。

| 阶段 | [P]组 | subagent_type | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|
| T0 目录与契约 | — | 主线程 | catalog/schema/s0601 影响面 | 主线程（非subagent） | `data/generated/emotion171/catalog.json` + `drafts/` | 无（首个任务） | 已完成 |
| T1 槽位扩展 | — | general-purpose | 引擎+ids、256 槽测试 | 待回填 | `data/reports/motivation_v2/t1_*.log` | T0 | 已完成 |
| T2 故事生成 | [P] 与 T1 | general-purpose | 全量 127,200 篇 + 泄漏报告 | 待回填 | `leak_check_full.json`、`gen_vllm_state.json`、`pilot_T2a_smoke_20261213.md` | T0 | 已完成 |
| T3 残差提取 | — | general-purpose | directions.npz 全量 106×2048 + TR-3.2 复算（已登记偏差：`yearning` 0.998989，人类裁决 A 接受） | 待回填 | `t3_extraction_12.md`、`w4a16_validation.json`、`directions_repeat_verify.json` | T2 | 已完成 |
| T4 12选1+PCA（含全量 106 诊断） | [P1] 与 T5 并行 | parallel-sub-agent | 验证 JSON + 改进分析 + 106 词诊断 | 7268df4b-22c3-4928-82e6-bee2175e97cc | `emotion171_validation_12.*`、`t4_improvement_plan.md`、`emotion171_validation_106.md`、`emotion171_pca_106.json` | T3 | 已完成（T4 已闭合；GN-004 警示放行） |
| T5 注册与标定 | [P1] 与 T4 并行 | parallel-sub-agent | 106 词注册表、标定状态、A10 输入 | 66fdfaf2-37e0-420b-89a3-12ca6c9e5571 | `t5_registry_12.md`、`t5_registry_106.md`、`directions_106_calibration.json` | T3 | blocked（106 注册已交付，全 draft；行为门控 pass=false，待人类裁决协议 Q1–Q5） |
| T6a 动力学核心 | — | general-purpose | dynamics.py + 测试 | 待回填 | `CX-O-SERVER/server/autonomy/core/affect/dynamics.py` | T0 | 已完成 |
| T6b 配置与插件 | — | general-purpose | 配置加载 + 钩子 | 待回填 | `.../affect/{config_loader,dynamics_config,plugins}.py` | T6a | 已完成 |
| T6c 情绪派生 | — | general-purpose | decide() + intent | 待回填 | `cx_serve/affect_decision.py` + `.pyi` | T6a/T6b | 已完成 |
| T6d 强度旋钮 | — | general-purpose | 旋钮映射 + 审计 | 待回填 | `cx_serve/affect_decision.py`（resolve_knob/coefficient） | T6c | 已完成 |
| T7 真机注入 | — | general-purpose | 真机证据 | 待回填 | `t7_injection_12.json/.md`、`t7_a10_layer19.json` | T5 | blocked（链路+A10 已闭合；依赖 T5 calibrated + 106 词 loadable 表） |
| T7b Dream 章节 | — | general-purpose | 章节记录、注入 ack | 待回填 | `.../affect/dream_chapters.py` | T7 | 已完成 |
| T7c 禁止注入 | — | general-purpose | 抓包、审计 | 待回填 | `CX-O-SERVER/server/core/llm/client.py` | T7 | 已完成 |
| T8 Qwen4 文档 | [P] 独立 | general-purpose | 协议文档 | 待回填 | `.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md` | 无（独立） | 已完成 |
| T9 总验收 | — | 主线程 + GN-004 | 报告、Review | 主线程（非subagent）；GN-004 `28172c63-3911-4513-b97b-26ed0fbd29b0` | `data/reports/motivation_v2/regression_emotion171_t9.md`、`acceptance_emotion171_20261219.md/.json` | 最近检查点（T4/T5/T7 未闭合） | blocked（报告与终审完成；整体交付未闭合，待人类裁决 B1–B10） |
| GN-004 审查（T5 106 注册 + T4 106 诊断） | — | GN-004 | 独立审查结论 | bbb993bd-6947-48d5-bfa8-de5d94c673b5 | `.trae/documents/20261219_模块0_动机v2_T5全量注册与T4全量诊断.md`、`tasks.md` | 最近检查点（T4/T5 全量交付） | 已完成（警示放行；W1–W4 已修） |
| T9 回归基线 | [P2] 与 NFR-1/s0601 并行 | parallel-sub-agent | 回归日志 + 报告 | 45a4108f-5b9b-482c-a8d3-61a3af7755e7 | `regression_emotion171_t9.md`、`pytest_t9_cxs_full_20261219.log`、`pytest_t9_cxo_full_20261219.log`、`pytest_t9_cxs_full_final_20261219.log`、`pytest_t9_cxo_full_final_20261219.log` | 最近检查点 | 已完成（首轮 CX-S 907/0 failed；最终树 CX-S 923/4 skipped/0 failed、CX-O 6403/0 failed；契约 PASS） |
| NFR-1 显存核查 | [P2] 并行 | parallel-sub-agent | 显存实测 + 报告 | d05610b7-a91d-4547-bd07-b74931f591fb | `vram_delta_emotion171.md/.json`、`_vram_probe.py` | 最近检查点 | 已完成（实测 fail：+84 MiB > 8 MB） |
| s0601 契约就绪清单 | [P2] 并行 | parallel-sub-agent | 待授权变更清单 | f31dcb76-0dbd-4c58-90c5-dbef02e80522 | `s0601_emotion171_readiness.md/.json` | 最近检查点 | 已完成（public 未改；3 项待授权；2026-12-20 已按授权执行，见 `execute-seal4-kv-compression` T0.1 / `s0601_apply_20261220.log`） |
| T9 验收矩阵/交付说明 | — | parallel-sub-agent | 验收矩阵 + rubric + 交付说明 | 83c9b584-ba9c-417c-bb74-576a77838f7f | `acceptance_emotion171_20261219.md/.json` | 最近检查点 | 已完成（AC pass13/partial4/blocked1；AC-12 4/5） |
| AC-18 在线边界实现 | [P3] 与 AC-2/3、协议提案并行 | parallel-sub-agent | v_eff/零向量/负 c 实现 + 测试 | 4e68673e-a565-4e67-bc87-1647263bad5d | `ac18_opposition_implementation.md`、`cx_steer/opposition.py`、`tests/test_affect_ac18_boundaries.py` | T5 行为门控 | 已完成（15 passed；契约 PASS；Qwen4 δ 限幅仍文档） |
| AC-2/AC-3 对拍补证 | [P3] 并行 | parallel-sub-agent | sha 对拍 + 复现核查 | dacb05e6-8973-4b4a-bad4-fa1f0c7d81fa | `t9_acc2_acc3_recheck.md/.json` | 最近检查点 | 已完成（AC-2 3 份一致/2 无基线；AC-3 current_undeterminable） |
| 行为层验收协议提案 | [P3] 并行 | parallel-sub-agent | 协议提案（待人类裁决 Q1–Q5） | 4e877c2e-7c2b-4a91-9611-1a1c6c513aa4 | `behavior_acceptance_protocol_proposal.md` | 最近检查点 | 已完成 |
| GN-004 终审（T9 验收与交付） | — | GN-004 | 终审结论 | 28172c63-3911-4513-b97b-26ed0fbd29b0 | `.trae/documents/20261219_模块0_动机v2_T9总验收与交付.md`、`tasks.md` | 最近检查点 | 已完成（警示放行；W1–W5 已修/最终树回归复跑中） |
| T0.1 s0601 契约落盘（2026-12-20） | [P-A] | parallel-sub-agent | public 新增 3 文件 + BASELINE 27 文件 + 测试路径 + 日志 | bf91c532-dd57-4275-92ab-3ce0116bab7f | `public/schema/{emotion_direction_catalog.schema.json,motivation_dynamics.schema.json,CHANGELOG.md}`、`data/reports/motivation_v2/s0601_apply_20261220.log` | 删除新增 3 文件 + 恢复 `public_baseline_pre_s0601_20261220.json`（既有 24 文件不动） | 已完成（PASS 27 文件；34 passed） |
| T0.2 行为层 pilot3（2026-12-20） | [P-A] | parallel-sub-agent | 30 prompt + pilot3 报告/原始输出 + 抽检表 | bb709745-01f7-4b16-bf26-ed8883795a2b | `data/reports/motivation_v2/behavior_acceptance_pilot3.{json,md}`、`behavior_prompts_v1.json`、`behavior_spotcheck_pilot3.json` | 保留已跑原始记录并重跑 | 已完成（pass=false、accepted=[]；抽检 pending） |
| T0.3 NFR-1 稀疏分配（2026-12-20） | —（T0.2 后） | parallel-sub-agent | vendor patch + 重建 + 语义回归 + 显存复测 | 46b76efe-b1e0-423b-9981-fafadc408e4e | `engine_patch/{backup_vendor_20261220/,vendor_nfr1_20261220.patch,VENDOR_CHANGES.md}`、`data/reports/motivation_v2/{vram_delta_20261220.json,nfr1_regression_20261220.json}` | `backup_vendor_20261220/` + `strata-q36.pre-nfr1.bak`（保持既有 6 文件改动） | 已完成（A→C +6 MiB ≤8 MiB pass） |
| GN-004 上一轮收尾阶段审查（2026-12-20） | — | GN-004 | 阶段审查结论 | 初审 3fa806fa-5d9f-4aef-9701-5a8b34c53e95 → 复审 1 b4e025f4-43cd-49cf-a8be-a75dc838094f → 复审 2 208ea965-7b22-4d33-827f-96dd43999156 | 本 spec（`execute-seal4-kv-compression`）三件套 + `.trae/documents/20261220_模块0_上一轮授权收尾.md` | 修正后复审 | 已完成（初审/复审 1 阻断于治理状态文档一致性并修复；复审 2 警示放行、无阻断、无 SOFT_BLOCK；W1–W7 已处置；T0.4 闭合） |

## 三段交接

### 工程过程

按此顺序推进：论文方法/约束核实与四裁决（spec）→ T0 目录 106 项 + schema 草案 + 上游 `MAX_DIRS=256` → T1 槽位 16→256（引擎重建、slot 105 与旧 16 双路径端到端）→ T2 烟雾 24 篇 → T2b 480 篇（12 批 0 失败、泄漏 0.42%）→ T3 12 词残差提取 + 独立复算（cosine 0.99946）→ T4 12 选 1 与 PCA（最佳 0.4583）+ 根因分析 → T5 12 方向注册（全 `draft`）→ T7 真机注入链路（9 次 `STEER_OK`、归零验证）→ T8 Qwen4 协议文档 → 回归/台账分支（两仓全量 + 两项契约校验 + tasks/checklist 回填）→ **2026-12-19：T2 全量 127,200 篇生成完成（0 失败/泄漏 0.20%）→ T3 改 W4A16 vLLM 全量路线：vLLM 0.34 插件抓 layers[19] 残差、run1/run2 两轮独立全量提取（各捕获 127,199/127,200）→ 构建全量 `directions.npz`（106×2048）→ TR-3.2 逐词 cosine（1/106 词 0.998989<0.999）→ 人类裁决 A（接受边缘偏差并登记）→ T3 闭合** → **2026-12-19 并行 [P1]：T4 全量 106 词几何/分类诊断（`emotion171_validation_106.md`/`emotion171_pca_106.json`）+ T5 全量 106 词注册（106×2 slots、preset `emotion106_l19`、`directions_106_calibration.json` 全 draft、14 passed、契约 PASS）** → **2026-12-19 并行 [P2/P3]：T9 回归（CX-S 907/0 failed、CX-O 6403/0 failed、契约 PASS）+ NFR-1 显存实测（fail +84 MiB）+ s0601 就绪清单 + T9 验收矩阵/AC-12 rubric（4/5）/交付说明 + AC-18 在线边界实现（15 passed）+ AC-2/3 对拍补证 + 行为层验收协议提案 → 主线程回填锚点并送 GN-004 终审** → **2026-12-20 用户授权收尾（`execute-seal4-kv-compression` T0）：T0.1 s0601 落盘（`bf91c532`，public 3 新文件 + BASELINE 27 文件 PASS + 34 passed）‖ T0.2 行为层 pilot3（`bb709745`，30 prompt、名义 540/实际 542 GEN、pass=false/accepted=[]、抽检表 36 条 pending）→ T0.3 NFR-1 稀疏分配（`46b76efe`，活跃层 2 MiB、重建、回归 token 一致、显存 A→C +6 MiB pass）→ T0.4 主线程锚点/验收矩阵/`current-note.md` 更新 + GN-004 阶段审查**。

### 交接状态

- tasks 状态：`completed` **12**（T0、T1、T2、T3、T4、T6a、T6b、T6c、T6d、T7b、T7c、T8）；`blocked` **3**（T5、T7、T9）；`pending` **0**。
- T3 状态（2026-12-19，已闭合）：全量 `directions.npz`（106×2048，run1 W4A16）已产出且几何校验通过（行范数 1.0、0 NaN/Inf）；TR-3.2 复算 `pass_ge_0.999=false`（min 0.998989 `yearning`，mean 0.999834，105/106 词 ≥0.999）；**人类裁决 A（2026-12-19）：接受边缘偏差、如实记录为未达阈值 → T3 以已登记偏差闭合**。
- T4 全量诊断（2026-12-19，已交付待审查）：`emotion171_validation_106.md` + `emotion171_pca_106.json`；106 方向 PCA PC1–PC5 27.73/19.02/15.58/4.76/3.97%，PC1×valence −0.7255；106 选 1 留出（topic 0..79→80..99，baseline 0.009434）raw_cos 0.01423 / centered_cos 0.04190 / euclid_mu 0.04014；**T4 已 completed**（0.60 判据未达按人类裁决仅记录诊断，不作效果验证；GN-004 审查 `bbb993bd-6947-48d5-bfa8-de5d94c673b5` 警示放行、W1–W4 已修）。
- T5 全量注册（2026-12-19，已交付待审查）：106 词/212 slots 写入 `pairs/steer_vectors/presets/registration.json`，preset `emotion106_l19`，`directions_106_calibration.json` 106 条全 `draft`/`injectable=false`（行为门控 pass=false；`yearning` 0.998989 标 `accepted_by_human=true`），`tests/test_emotion171_registry.py` 14 passed、`check_public_contracts.py` PASS；**T5 = blocked**（行为层未通过 → 全 draft；Blocked By = 行为层指标/业务样本口径待人类定义（`behavior_acceptance_protocol_proposal.md` Q1–Q5）；Unblock = 裁决协议 → 行为层 pass → promote）；GN-004 审查 `bbb993bd-6947-48d5-bfa8-de5d94c673b5` 警示放行（W1–W4 文字/计数已修）。
- T7 = `blocked`（Blocked By：T5 calibrated + 106 词 loadable 表；Unblock：B1 解除后重生成去 `test_only` 表 → 真机 106 方向注入 + A10）。
- T9 = `blocked`（验收矩阵/回归/契约/显存核查/s0601 就绪/交付说明已产出：AC pass 13 / partial 4（AC-2/3/4/18）/ blocked 1（AC-6）/ fail 0；NFR-1 fail +84 MiB；TR-9.2 最终代码树两仓 0 failed（CX-S 923/4 skipped、CX-O 6403）+ 契约 PASS；AC-12 rubric 4/5；整体交付未闭合，Blocked By B1–B10，待人类裁决与授权）。
- checklist：**57 / 58** 已勾选，**1** 项留缺口（F AC-6 真机 106 方向可注入 Blocked；2026-12-20 B 显存 NFR-1 与 G s0601 已闭合勾选）。
- 2026-12-20 ASK-20261220-02 处置与结果（方案4/全量，详见 `.trae/documents/20261220_模块0_ASK-20261220-02_E1E2E3与方案4.md` 与 `data/reports/motivation_v2/etests/ASK-20261220-02_final_report.md`）：E1 饱和（c=0.5 全量 clamp）best |mean_delta|=0.40<1.0；E2 去偏置后同向最高 9/29；E3 长会话多轮无累积放大；方案4 三词两候选 pass=false（对比源文本 best 0.5185/9-of-30、token 5 层 best 0.5172/10-of-30）；全量 106 词对比重提取（1720 条、中心化）→ 全量阶段 B 初筛（c=0.3/R_inj=1/N=30，3,180 注入+3,180 裁判，13759 s）**pass=false、accepted 0/106**（max|Δ|=0.7241、中位 0.2414、同向 max 10/30、硬约束全过）；top10 边界词 c=0.5 R_inj=2 复测 **0/10**（max|Δ|=0.5333）；106 保持 draft、未改阈值、未 promote；T5/T7/T9 仍 blocked；产品退路（缩强方向/≤3 组合叠加/会话级弱先验）待人类裁决。
- 2026-12-20 授权收尾（`execute-seal4-kv-compression` T0.1–T0.4，详见 `.trae/documents/20261220_模块0_上一轮授权收尾.md`）：s0601 落盘 PASS（27 文件、34 passed）；行为层 pilot3 执行 **pass=false**、`accepted_words=[]`（方向仍全 draft，未自动 promote；人工抽检 `pending`、106 词阶段 B 待人类裁决）；NFR-1 修复后显存 **A→C +6 MiB ≤8 MiB pass**（固定 prompt 改前/改后 token 一致）；B3/B5 闭合，B4 保持 blocked，B6/B7/B9 按授权登记；T5/T7/T9 仍 blocked（AC-6 依赖行为层通过）。
- 回归读数（2026-12-19 首轮 21:16–21:49 + 最终代码树复跑 22:27–22:55）：CX-S 首轮 907/4 skipped/0 failed（1564.19 s）→ **最终代码树 923 passed / 4 skipped / 0 failed / 0 error**（1477.15 s，EXIT=0；+16 新测试）；CX-O **6403 passed / 0 failed / 4 warnings**（首轮 332.36 s / 最终复跑 288.87 s）；`check_public_contracts` PASS；`run_all_contracts` 8/8 PASS（见 `regression_emotion171_t9.md`）。历史（2026-12-13）：CX-S 三次 866/0 failed、865/1 failed、862/3 failed；CX-O 6390/0 failed。
- 未闭合阻断链（2026-12-20 状态）：B1 行为层（口径已裁决，pilot3 pass=false → E1/E2/E3 + 方案4 + 全量106词均未达 Q2-A 阈值 → T5 blocked；ASK-01 抽检已 LLM 代填显式标记非人工、human_spot_check 仍 pending 待人类复核；产品退路待人类裁决）→ B2 T7 真机可注入 blocked → ~~B3 s0601~~ **已闭合**（public 3 新文件 + BASELINE 27 文件 PASS + 34 passed）→ B4 跨 Qwen4 缺权重（保持 blocked）→ ~~B5 NFR-1~~ **已闭合 pass**（活跃层稀疏分配 A→C +6 MiB ≤8 MiB）→ B6 39 层范围外（登记）→ B7 短故事按 `token_start=50` 排除（登记）→ B8 AC-18 Qwen4 部分（未变）→ B9 AC-2/3 按现状登记（未变）→ B10 选 1 未达 0.60（仅诊断）；整体交付未闭合（T9 blocked，依赖 AC-6/T5/T7 与 B4）。
- 台账 `actual agent id`：本轮 10 个 subagent（T4/T5、T9 回归、NFR-1、s0601、T9 矩阵、AC-18、AC-2/3、行为协议、GN-004 审查×2）均已回填真实 UUID 与第二落点；历史行（T1/T2/T6*/T7*/T7b/T7c/T8）保持「待回填」（未获系统提示，不臆造）。
- GN-004 终审 `28172c63-3911-4513-b97b-26ed0fbd29b0`：警示放行（无阻断/无 SOFT_BLOCK）；W1–W5 已修（W1 最终代码树全量回归复跑 923 passed/4 skipped/0 failed + CX-O 6403/0 failed、W2 checklist 55/58、W3 台账/note 过期字段、W4 验收报告旧统计、W5 混合方向 sha 绑定 + 新增测试 16 passed）。
- 收工登记（2026-12-19）：无后台任务残留（WSL `vllm`/`w4a16_extract` 进程 0；GPU 显存已释放）；用户指定待办 `seal4`（KV 压缩方式，用户确认即 **SealKV / KVSeal** 这一类（几乎同一类）：SealKV arXiv:2612.02036 — sealed-block trellis 量化 + BMS + 融合反量化注意力，3–4 bit 近无损、2 bit SOTA、vLLM 64K decode 2.81×@4bit/3.44×@2bit；KVSeal arXiv:2611.40469 — 4-bit 指数码无损 KV 页压缩 ~1.3×）计入（见 `current-note.md` 未闭合项⑨，待评估/接入，尚未开始）。

### 最终结果

已验证（实体产物）：目录/槽位/schema（catalog + 测试）、12 词方向与复算（npz + verify json）、12 选 1 与 PCA 报告（md/json/png）、动力学 + 配置 + 插件 + 旋钮（CX-O 源码 + 32/53/29/22 例测试）、判定服务与说话者区分（`affect_decision.py` + 71 例）、Dream 章节注入（20 + 10 例）、禁止注入清单（6 + 2 例）、Qwen4 协议文档、两仓回归与契约校验读数。

仅报告（非效果结论）：9 次真机注入只是链路证据；12 选 1 最佳 0.4583 未达标。

未测：显存增量、A10、39 层标定。**2026-12-19 已补**：T2 全量 127,200 篇已完成（0 失败/0 坏行/泄漏 0.20%）；T3 全量 106 词方向已产出（W4A16 vLLM run1，127,199 篇，缺 `guilty_t080_s01` 47 tokens < token_start=50）；TR-3.2 逐词方向 cosine 1/106 词 0.998989 <0.999（已登记偏差，人类裁决 A 接受，T3 闭合）。T4 106 词几何/分类诊断（`emotion171_validation_106.md` + `emotion171_pca_106.json`）与 T5 106 词注册（`t5_registry_106.md` + `directions_106_calibration.json`，全 draft、14 passed、契约 PASS）已于 2026-12-19 交付。**T9 验收矩阵**（`acceptance_emotion171_20261219.md/.json`）：AC pass 13 / partial 4（AC-2/3/4/18）/ blocked 1（AC-6）/ fail 0；NFR-1 fail（+84 MiB > 8 MB，`vram_delta_emotion171.md`）；TR-9.2 本次两仓 0 failed + 契约 PASS；TR-9.3 4/5；阻塞 B1–B10；整体交付未闭合（T5/T7/T9 blocked）。**2026-12-20 授权收尾**：s0601 落盘 PASS（27 文件、34 passed）；pilot3 行为层验收执行但 **pass=false**（`accepted_words=[]`，不自动 promote，方向仍全 draft；`human_spot_check.status=pending`）；NFR-1 修复后显存 **+6 MiB ≤ 8 MiB pass**（`vram_delta_20261220.json`）；checklist **57/58**（唯一缺口 F AC-6）；B3/B5 闭合、B4 保持 blocked、B6/B7/B9 登记；详见 `.trae/documents/20261220_模块0_上一轮授权收尾.md`。

- 2026-12-20 22:40 ASK-20261220-02 裁决补充（归因修正）：收回「机制天花板」、改归因为构向口径×测量口径错配；P1 换杠杆诊断中止（4/21 条件、120/1260 GEN，raw 标 aborted，不用于结论）；唯一批准 3 词 2×2 诊断（RP 故事/真实决策情境 × CoT off/thinking；前置同模型同精度方向余弦）：预注册 `etests/diag_preregistration_cot_source_2x2.md`、提示语 96 行/48 对、语料生成 192/192（2120.1 s）、token 选择 192/192 valid（thinking 96/96 触顶登记）；Q4 dump/BF16/方向余弦前置/12 条件行为验收当前不可判定、待续；106 保持 draft、T5/T7/T9 仍 blocked、未改阈值未 promote。详见 `.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md`。
- 2026-12-26：2×2 构向口径诊断闭环——Q4 dump 192/192（692.9 s，27 GB）、Q4↔BF16 方向余弦 gate 通过（0.99893/0.99774）、12 条件行为验收 pass=false 0/12（best happy_rp_off decision −0.6333/7-of-30；硬约束全过；1739.7 s）；106 保持 draft、T5/T7/T9 仍 blocked、未改阈值未 promote。ABCD 联合覆盖 v1（30 条件：3 词×2 A×5 C；B 新增 forced-choice/open 辅助任务；D 同精度+chat 模板+MTP 关闭）已按人类 12-26 确认启动、运行中；详见 `.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`。
- 2026-12-26 最终：ABCD 联合覆盖 v1/v2/v3 全部完成（v1 0/30 best −0.7778；v2 0/20 best random control −0.6552，parse 5.0% 未过 hard；v3 0/9 best −0.5385）；随机/反向对照表明通用扰动主导，词特异效应未显现；0 Q2-A 命中，最高 |Δ| 0.7778、同向最高 11/30；106 保持 draft、T5/T7/T9 blocked、未改阈值未 promote。详见 `etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md` 与 `.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`。
- 2026-12-26 11:06 追加 v4 随机零假设复现：10 条件 0/10、hard 全过、9/10 负向、max |Δ| 0.4333；v2 单随机 −0.655 为高抽样；情绪有效最高 0.733 略高于随机 max，仍远低 Q2-A；总 81 条件（19 无效/62 有效），0 命中；106 draft/T5/T7/T9 blocked。
- 2026-12-26 11:40 追加人类裁决「纳入」：`RULING-20261226-BASELINE-CONTROLS`——随机/反向零假设对照纳入后续强制基线（≥3 随机种子 + 反向 −v 同批运行；报告随机零分布；词特异效应须超出随机零分布；随机/反向对照不计成功、不得 promote；Q2-A 阈值/rubric 不变；缺失对照报告视为不完整；预注册须预先写明随机种子）；协议增补 `behavior_acceptance_protocol_proposal.md` §4；详细原因核查见总报告 §六/§七（C1–C5）；106 draft、T5/T7/T9 blocked、未改阈值未 promote。
