# 171 情绪方向注入体系 - 实施计划

> 状态：实现进行中（2026-12-13 回归/台账分支回填）——`completed` 10 / `in_progress` 4 / `pending` 1；12 词 pilot 线已跑通，106 词全量、A10 与契约收敛未完成。首版范围：106 方向（105 情绪 + 奶茶）、第 20 层单层标定、Qwen3.6 单卡线、槽位 256、可自定义动机动力学。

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

- **Status**: `in_progress`（T2a：烟雾 24 篇 + 扩样 480 篇已完成，pilot 14,400 篇未完成；T2b：480 篇已完成，全量 127,200 篇未启动）
- **Evidence（2026-12-13 核验）**: `gen_daemon_summary.json`（`run_id=t2b_expand480`：12 批全部 `status=ok`、0 失败批、新增 360 篇、`on_disk_total=480`、wall 2990 s、`progress_pct=100`）；`leak_check_480.json`（480 篇、泄漏 2 篇 = 0.42%、格式问题 0）；`leak_check_smoke.json`（烟雾 24 篇）；`pilot_T2a_smoke_20261213.md` 明示「pilot 14,400 篇未开始」「全量 127,200 篇未开始」、>200 字 23 篇（4.8%）。**缺口**：pilot 12 词 × 1,200 篇未跑；106 词全量未跑。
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

- **Status**: `completed`（范围仅 12 代表词，不是 106 词）
- **Evidence（2026-12-13 核验）**: `t3_extraction_12.md`；`data/generated/emotion171/directions_12.npz` = 12×2048 float32、行范数 0.99999994–1.0000001、无 NaN/Inf、`layer=20`、`token_start=50`；`residual_norm_typical=3.7017`；`directions_12_verify.json` 逐词 cosine 最小 0.99946 ≥ 0.999（独立重载 + 不同 batching 复算）。**缺口**：94/106 词方向未提取（12/106），全量 `directions.npz` 不存在。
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

- **Status**: `in_progress`（证据链完成、性能未达标：最佳轮 0.4583 < 0.60）
- **Evidence（2026-12-13 核验）**: `emotion171_validation_12.md` / `emotion171_validation_12.json`：Round 0 `raw_cos` 0.1417（17/120）、Round 1 `centered_cos` **0.4583**（55/120，95% CI 0.372–0.547）、Round 2 `euclid_mu` 0.4417（53/120）、随机基线 0.0833、同数据泄漏上界 0.9167；含逐类准确率、混淆矩阵、复现命令；PCA `emotion171_pca_geometry.json/.png`（PC1 18.90%、PC2 17.37%、累计 36.27%；PC1×valence −0.499/×arousal −0.379、PC2×valence −0.719/×arousal +0.730）；`t4_improvement_plan.md` + `t4c_improvement_analysis.json` 给出根因（topic η²=0.196 vs word η²=0.141；前 5 PC 内 2.6:1）与 GPU 重提取路线。**不写成 completed**：门槛 0.60 未达（差 0.1417），且仅 12 词 / 120 篇；调参轮次已单列（Round 0 为主结论）。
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

- **Status**: `in_progress`（注册完成，但 12/12 方向 `draft`、`injectable=0`）
- **Evidence（2026-12-13 核验）**: `t5_registry_12.md`；产物 `data/generated/emotion171/{pairs,steer_vectors,presets,directions_12_calibration,registration}.json`（`max_dirs=256`、`residual_norm_typical=3.7017`、24 slots、`dir_registry_sha256=c8ae6338…` 由真实 `load_pairs()` 复算且重复注册逐字相同）；`tests/test_emotion171_registry.py` 12 例通过（含未标定拒注入 `direction_uncalibrated`）。**缺口**：T4 0.4583 < 0.60 → `status` 保持 `draft`、`promotion_applied=false`；106 词注册未做；其余 39 层 `engine_loadable=false`。
- **Priority**: high
- **Depends On**: T1、T3
- **Description**:
  - 106 方向写入 `pairs.json`/`steer_vectors.json`/`presets.json`，`max_dirs=256`。
  - 首版只标定第 20 层；其余层 `uncalibrated` 不得注入。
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

- **Status**: `in_progress`（注入链路打通，方向仍 `draft`、A10 未跑）
- **Evidence（2026-12-13 核验）**: `t7_injection_12.md` / `t7_injection_12.json`：`steer_vectors_loadable.json`（24 slots × 1..39 层、非零层仅 20、`sha256=8f253fee…`）被引擎接受 `LOAD_OK`（`256 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots`）；happy/sad/calm × c∈{0.1,0.2,0.3} 共 9 次注入全 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`、clamp 命中 0；归零 `STEER enabled=false` 后 2 轮无 steer_audit（TR-7.2 满足）。**缺口**：TR-7.1 的「A10 通过」未执行（报告 §124 明示未跑 A10，α≤0.976 仅作旁证）；方向仍 `draft`（T4 0.4583 < 0.60），不宣称情绪效果；39 层标定未做。
- **Priority**: high
- **Depends On**: T5、T6c
- **Description**:
  - Qwen3.6 真机用 `c × 典型残差范数 × 单位方向` 注入第 20 层，c 取 0.1/0.2/0.3 三档扫描。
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

- **Status**: `pending`（回归侧证据已产出，交付条件未满足）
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

> `actual agent id` 一律为「待回填」：本表由回归/台账分支（subagent 上下文）按产物回填状态，未获得各实现分支的真实 `Agent ID` 系统提示，按 rules-7 不得臆造，须由主线程补录真实 UUID。

| 阶段 | [P]组 | subagent_type | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|
| T0 目录与契约 | — | 主线程 | catalog/schema/s0601 影响面 | 主线程（非subagent） | `data/generated/emotion171/catalog.json` + `drafts/` | 无（首个任务） | 已完成 |
| T1 槽位扩展 | — | general-purpose | 引擎+ids、256 槽测试 | 待回填 | `data/reports/motivation_v2/t1_*.log` | T0 | 已完成 |
| T2 故事生成 | [P] 与 T1 | general-purpose | 480 篇 + 泄漏报告 | 待回填 | `pilot_T2a_smoke_20261213.md`、`gen_daemon_summary.json`、`leak_check_480.json` | T0 | 进行中 |
| T3 残差提取 | — | general-purpose | directions_12.npz + 复算 | 待回填 | `t3_extraction_12.md` | T2a | 已完成 |
| T4 12选1+PCA | — | general-purpose | 验证 JSON + 改进分析 | 待回填 | `emotion171_validation_12.*`、`t4_improvement_plan.md` | T3 | 进行中 |
| T5 注册与标定 | — | general-purpose | 注册表、A10 输入 | 待回填 | `t5_registry_12.md` | T3 | 进行中 |
| T6a 动力学核心 | — | general-purpose | dynamics.py + 测试 | 待回填 | `CX-O-SERVER/server/autonomy/core/affect/dynamics.py` | T0 | 已完成 |
| T6b 配置与插件 | — | general-purpose | 配置加载 + 钩子 | 待回填 | `.../affect/{config_loader,dynamics_config,plugins}.py` | T6a | 已完成 |
| T6c 情绪派生 | — | general-purpose | decide() + intent | 待回填 | `cx_serve/affect_decision.py` + `.pyi` | T6a/T6b | 已完成 |
| T6d 强度旋钮 | — | general-purpose | 旋钮映射 + 审计 | 待回填 | `cx_serve/affect_decision.py`（resolve_knob/coefficient） | T6c | 已完成 |
| T7 真机注入 | — | general-purpose | 真机证据 | 待回填 | `t7_injection_12.json/.md` | T5 | 进行中 |
| T7b Dream 章节 | — | general-purpose | 章节记录、注入 ack | 待回填 | `.../affect/dream_chapters.py` | T7 | 已完成 |
| T7c 禁止注入 | — | general-purpose | 抓包、审计 | 待回填 | `CX-O-SERVER/server/core/llm/client.py` | T7 | 已完成 |
| T8 Qwen4 文档 | [P] 独立 | general-purpose | 协议文档 | 待回填 | `.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md` | 无（独立） | 已完成 |
| T9 总验收 | — | 主线程 + GN-004 | 报告、Review | 待回填 | `data/reports/motivation_v2/regression_emotion171.md` | 最近检查点（T4/T5/T7 未闭合） | 待启动 |

## 三段交接

### 工程过程

按此顺序推进：论文方法/约束核实与四裁决（spec）→ T0 目录 106 项 + schema 草案 + 上游 `MAX_DIRS=256` → T1 槽位 16→256（引擎重建、slot 105 与旧 16 双路径端到端）→ T2 烟雾 24 篇 → T2b 480 篇（12 批 0 失败、泄漏 0.42%）→ T3 12 词残差提取 + 独立复算（cosine 0.99946）→ T4 12 选 1 与 PCA（最佳 0.4583）+ 根因分析 → T5 12 方向注册（全 `draft`）→ T7 真机注入链路（9 次 `STEER_OK`、归零验证）→ T8 Qwen4 协议文档 → 回归/台账分支（两仓全量 + 两项契约校验 + tasks/checklist 回填）。

### 交接状态

- tasks 状态：`completed` **10**（T0、T1、T3、T6a、T6b、T6c、T6d、T7b、T7c、T8）；`in_progress` **4**（T2、T4、T5、T7）；`pending` **1**（T9 总验收）。
- checklist：**43 / 55** 已勾选，**12** 项留缺口（B 显存增量；C pilot/全量/字数与词泄漏/106 词方向；F A10；G 回归 0 failed、s0601 收敛、AC 独立证据、blocked 口径、note+Review、交付说明）。
- 回归读数（2026-12-13 14:00–14:35）：CX-S 875 项 × 3 次 = 866/0 failed（135.84 s，稳定）、865/1 failed、862/3 failed；CX-O 6390 passed / 0 failed / 297.24 s；`check_public_contracts` PASS；`run_all_contracts` 8/8 PASS。
- 未闭合阻断链：T4（0.4583 < 0.60）→ T5（全 `draft`、`injectable=0`）→ T7（A10 未跑、不可宣称效果）→ T9（交付条件不满足）。
- 台账 `actual agent id` 缺失（本分支未获系统 `Agent ID` 提示），需主线程按 rules-7 补录。

### 最终结果

已验证（实体产物）：目录/槽位/schema（catalog + 测试）、12 词方向与复算（npz + verify json）、12 选 1 与 PCA 报告（md/json/png）、动力学 + 配置 + 插件 + 旋钮（CX-O 源码 + 32/53/29/22 例测试）、判定服务与说话者区分（`affect_decision.py` + 71 例）、Dream 章节注入（20 + 10 例）、禁止注入清单（6 + 2 例）、Qwen4 协议文档、两仓回归与契约校验读数。

仅报告（非效果结论）：9 次真机注入只是链路证据；12 选 1 最佳 0.4583 未达标。

未测：显存增量、A10、39 层标定、pilot 14,400 篇、全量 127,200 篇、94/106 词方向。
