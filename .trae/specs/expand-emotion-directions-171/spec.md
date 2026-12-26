# 171 情绪方向注入体系（首版 106 词）Spec

## Why

当前方向注入只支持 valence/calm/focus 三对共 6 个方向，情绪表达粒度粗，无法复现「12 种情绪 × 故事 → 第 20 层 12 选 1 准确率 0.81」的实验结论。用户要求把注入改为**每个情绪词一个独立方向**，由动机派生情绪、情绪选择方向，并参照 Anthropic《Emotion Concepts and their Function in a Large Language Model》(Transformer Circuits Thread, 2026-04-02) 的方法；同时需要一个**可自定义、可灵活完善的动机动力学模型**，而不是写死的三对映射。

## 论文方法（已核实）

来源：<https://transformer-circuits.pub/2026/emotions/index.html>（2026-04-02；arXiv 2604.07729）。

* **方向提取**：171 个情绪词；每词由模型生成大量短故事（论文：100 主题 × 12 故事/主题/情绪），角色经历指定情绪。
* **残差**：取每层残差流，在每篇故事内对 token 求均值，**从第 50 个 token 开始**（此时情绪内容应已显现）。
* **方向**：某情绪跨故事均值 − **跨情绪总均值**；再做去混淆处理。
* **几何**：情绪空间的前两个主成分分别对应 **valence（正负）** 与 **arousal（强度）**；相近情绪聚集。
* **层**：早中层编码当前内容的情绪含义，中晚层编码与预测下一 token 相关的情绪。
* **局部性**：表示是“当前 token 位置的 operative emotion”，**不是**持久的角色情绪状态；模型靠 attention 跨 token 召回。
* **说话者区分**：当前说话者与他人的情绪表示是分开的。
* **因果性**：steering 这些向量会改变偏好、reward hacking、sycophancy/harshness 等行为；负效价向量在有害请求或担忧用户时激活。
* **Steering**：在约 1/2 深度层，对所有位置加 `c × 该层典型残差范数 × 单位方向`；c 为相对范数系数。

**对我们的推论**：论文的表示是局部的，跨轮“动机/情绪状态”必须由外部状态机维持——这正是 CX-O 的动机动力学模型要承担的部分；注入侧只需消费“当前情绪方向 + 强度”。

## What Changes

* **ADDED**：106 个方向目录（105 个中文情绪词 + 1 个「奶茶」），14 类；每词独立 `dir_id`/`dir_slot`。
* **ADDED**：故事生成流水线（首版每词 5–8 篇，可配置到论文口径 100×12；生成后做情绪词泄漏检查）。
* **ADDED**：单层残差提取（第 20 层，**从第 50 token 起**平均，减 106 词总均值，单位化）。
* **ADDED**：12 选 1 留出验证 + 情绪空间 PCA（valence/arousal）几何检查。
* **ADDED**：**可自定义动机动力学模型**——needs 目录、耦合矩阵、事件冲量、演化曲线、情绪映射规则、插件钩子全部配置化。
* **ADDED**：情绪派生——动力学状态 + appraisal → (valence, arousal, intensity) → 情绪词分布 → 方向选择。
* **ADDED**：说话者区分——AI 自身情绪与用户情绪分开建模，只有 AI 自身情绪进入注入。
* **MODIFIED**：`kMaxDirs` 16 → 256（`cx_steer/ids.py`、引擎 `steer_protocol.h`、`steer_vectors.json`、协议校验）。
* **MODIFIED**：`DirectionIntent` 可用方向从 6 个扩到 106 个；A10 仍按实际 spec 精确绑定。
* **ADDED**：Qwen4 服务器线共用协议文档（GatedResidual `injection`），本轮不实现。
* **BREAKING**：`dir_slot` 取值域 `[0,16)` → `[0,256)`；旧 `max_dirs=16` 产物仍合法。
* **ADDED（论文规模）**：故事生成按论文口径——**100 个主题 × 12 篇/主题/情绪 = 每词 1200 篇**；106 词合计 **127,200 篇**。分批生成、断点续传、去重、泄漏检查、进度与成本估算。
* **ADDED（注入强度旋钮）**：新增「理性 ↔ 情绪化」滑杆 `emotion_intensity ∈ [0,1]`，非线性映射到注入系数 `c = c_max × knob^γ`；0 = 理性（c≈0），1 = 情绪化（c=c\_max）；支持 API/UI/配置/审计/上限与变化率限制。
* **ADDED（非线性）**：动力学与情绪映射支持非线性项——增长曲线 logistic/饱和、耦合 `tanh(W·Δn)`、冲量饱和、情绪选择 softmax/幂律；全部可配置，默认提供线性与非线性两套预设。
* **ADDED（判定与推理归 CX-S）**：情绪判定（episode→valence/arousal→情绪词→方向→intent）与全部模型推理（主 LLM、Dream LLM）**统一在 CX-S 执行**；CX-O 只保留 needs 动力学状态、事件与隐私授权，不再在本地跑判定模型。
* **ADDED（Dream 章节注入）**：Dream 梦境生成 LLM 与主 LLM 一样受情绪方向注入，但按**章节拐点**切换——每章开始时重新判定并绑定该章方向/强度，章内保持稳定；拐点可配置（章节边界 + 剧情转折/情绪转折）。
* **ADDED（禁止注入清单）**：摘要、记忆管理、记忆检索/归档、打断分类、弹幕审核等非角色生成**禁止注入**；即使开关全开也不得发送 steer。

## Impact

* Affected specs：`implement-motivation-affect-engine`（方向/A10/STEER/情绪映射部分）。
* Affected code：
  * CX-S：`cx_steer/ids.py`、`presets.py`、`compiler.py`、`a10.py`、`cx_calib/*`、`vendor/strata/engine/src/steer/steer_protocol.h`、`q36_engine.cu`、`data/generated/calib_qwen36/*`。
  * CX-O：`server/autonomy/core/affect/` 新增 `dynamics.py`、`emotion_map.py`、`config_loader.py`；`reducer.py`/`policy.py` 接入。
  * 新增：`build/motivation_v2/emotion171/`（故事、残差、方向、验证）。
* Affected contracts：新增 `emotion_direction_catalog.schema.json`、`motivation_dynamics.schema.json`；`steer_vectors.max_dirs` 常量；冻结包按 s0601 更新。

## ADDED Requirements

### Requirement: 情绪方向目录

系统 SHALL 提供 106 个情绪方向的稳定目录：105 个中文情绪词 + 1 个「奶茶」，分 14 类。

每项 MUST 含：`dir_id`、`label_zh`、`category`、`dir_slot`（0–105 唯一）、`layer`、`vector_ref`、`valence`、`arousal`、`status`（draft/calibrated/retired）。

#### Scenario: 目录完整性

* **WHEN** 加载目录
* **THEN** 106 项、14 类、slot 唯一连续；奶茶 `category=special`
* **AND** 每项有 valence/arousal 坐标（来自 PCA 投影或人工标注）

#### Scenario: 扩展性

* **WHEN** 补足到 171 词
* **THEN** 只新增目录项与槽位，不改引擎（256 槽足够）

### Requirement: 槽位扩展

系统 SHALL 把方向槽位上限从 16 扩展到 256。

#### Scenario: 旧兼容

* **WHEN** 加载旧 `max_dirs=16` 产物
* **THEN** 行为逐字节不变

#### Scenario: 越界拒绝

* **WHEN** `dir_slot ≥ 256`
* **THEN** 引擎返回 `kSteerErrDirSlot`，cx\_steer 编译期拒绝

### Requirement: 故事生成

系统 SHALL 为每个情绪词生成故事，故事正文 MUST NOT 出现该情绪词或其同义词。

首版每词 5–8 篇；配置可提升到论文口径（100 主题 × 12 篇/词）。每篇记录 `word/story_id/topic/model_revision/prompt_version/length/seed`。

#### Scenario: 泄漏检查

* **WHEN** 扫描故事
* **THEN** 含该词或同义词的故事标 `leak=true` 并排除

#### Scenario: 可复现

* **WHEN** 同 seed/同 prompt 重跑
* **THEN** 故事集合一致或可复现

### Requirement: 单层残差提取

系统 SHALL 在 Qwen3.6-35B 第 20 层提取方向：

* 每篇故事**从第 50 token 起**对残差求均值；
* 每词跨故事求均值 `μ_word`；
* 106 词总均值 `μ_global`；
* `v_word = normalize(μ_word − μ_global)`。

#### Scenario: 形状与单位化

* **WHEN** 提取完成
* **THEN** 每方向 `[2048]` float32、`‖v‖₂=1`、无 NaN/Inf、`layer=20`
* **AND** 记录 `n_stories`、`token_start=50`、`residual_norm_typical`

#### Scenario: 复算一致

* **WHEN** 同故事集重复提取
* **THEN** 逐词 cosine ≥0.999

### Requirement: 12 选 1 验证与几何检查

系统 SHALL 用留出故事做 12 选 1 分类，并输出情绪空间的 PCA（前两主成分 vs valence/arousal）。

#### Scenario: 验证报告

* **WHEN** 验证完成
* **THEN** 含逐类准确率、混淆矩阵、样本量、随机基线 0.083
* **AND** 准确率 <0.60 时如实报告并分析原因，不调参冒充

#### Scenario: 几何检查

* **WHEN** 对 106 方向做 PCA
* **THEN** 报告前两主成分与 valence/arousal 的相关性；若相关性弱，记录原因

### Requirement: 可自定义动机动力学模型

系统 SHALL 提供配置驱动的动机动力学模型，支持用户自定义以下全部要素：

* **needs 目录**：id、初值、setpoint、上下限、增长率、衰减率、曲线类型（线性/指数/logistic）；
* **耦合矩阵**：needs 之间的相互促进/抑制权重；
* **事件冲量矩阵**：事件类型 × need 的冲量值；
* **appraisal 规则**：目标一致性、控制感、确定性、能动性的计算；
* **情绪映射**：动力学状态 + appraisal → valence/arousal/intensity → 情绪词分布；
* **episode 参数**：触发阈值、峰值、半衰期、合并/覆盖规则；
* **插件钩子**：Python 函数可覆盖默认冲量/衰减/映射。

#### Scenario: 配置生效

* **WHEN** 修改 needs 目录或耦合矩阵并重载
* **THEN** 不重启进程即生效（热加载），且记录 `config_version`

#### Scenario: 确定性

* **WHEN** 同一初始状态 + 同一事件序列 + 同一时间步
* **THEN** 输出完全一致（纯函数 + 显式时钟）

#### Scenario: 边界安全

* **WHEN** 长时间无事件或连续负向事件
* **THEN** need 不越界、不锁死、不震荡放大

#### Scenario: 插件可扩展

* **WHEN** 注册自定义钩子
* **THEN** 钩子只在声明的阶段生效，异常时回退默认并记录，不阻断主循环

### Requirement: 动机派生情绪与方向选择

系统 SHALL 把动力学状态与 appraisal 映射为最多 2 个情绪方向：

* 计算 `valence`、`arousal`、`intensity`；
* 在 106 词的方向表中按 (valence, arousal) 最近邻 + 类别先验选 top-k；
* 输出 `DirectionIntent`（含命中词、规则 id、置信度、强度）。

#### Scenario: 三组对照

* **WHEN** 高正/高负/中性三组 episode
* **THEN** 产生不同且可解释的情绪方向，或明确 unavailable

#### Scenario: 旧三对兼容

* **WHEN** 配置仍启用 valence/calm/focus
* **THEN** 旧方向与新 106 方向共存，A10 分别绑定

### Requirement: 注入强度旋钮（理性 ↔ 情绪化）

系统 SHALL 提供单一语义化强度旋钮，控制情绪方向注入强度：

* 取值 `emotion_intensity ∈ [0,1]`，0 = 理性（不注入或 c≈0），1 = 情绪化（c = c\_max）；
* 非线性映射 `c = c_max × knob^γ`，γ 可配（默认 2.0，使低档更理性）；
* 支持每层 `c_max` 配置、全局上限、变化率限制（每分钟最大变化）；
* 旋钮状态进入 API/UI，记录 `knob/ c / config_version` 审计；
* 归零（一键理性）立即把有效强度置 0，下一轮不注入。

#### Scenario: 端到端可调

* **WHEN** 旋钮从 0 调到 1
* **THEN** 同一情绪方向的 `c` 单调上升，注入 units 与强度随之变化；0 时不注入
* **AND** 超过上限或变化过快被拒绝并记录

#### Scenario: 与 shadow 关系

* **WHEN** 模式为 shadow
* **THEN** 旋钮只影响影子报告，不产生实际注入

### Requirement: 非线性动力学

系统 SHALL 支持非线性动力学与情绪映射，且可配置切换：

* 增长曲线：线性 / 指数 / logistic（带承载上限）；
* 耦合：线性 `W·Δn` 或 `tanh(W·Δn)`（饱和）；
* 冲量：线性或带饱和 `tanh(I)`；
* 情绪选择：最近邻 / softmax（温度可配）/ 幂律；
* 提供「linear」与「nonlinear」两套预设，默认 nonlinear 但可一键回退；
* 非线性参数全部进配置与 `config_version`。

#### Scenario: 非线性可复现

* **WHEN** 固定非线性配置与输入
* **THEN** 输出确定；切换预设后行为按预期变化（饱和/平滑）
* **AND** 不出现数值爆炸或 NaN

#### Scenario: 回退线性

* **WHEN** 切回 linear 预设
* **THEN** 行为与纯线性版本一致，旧测试全绿

### Requirement: 判定与推理归 CX-S

系统 SHALL 把情绪判定与全部模型推理放在 CX-S：

* CX-S 提供 `AffectDecisionService`：输入 CX-O 的 state/episode/knob，输出情绪词、方向、强度、`DirectionIntent`；
* 主 LLM 与 Dream LLM 的推理均在 CX-S 引擎执行；
* CX-O 只保留 needs 动力学状态、事件存储、隐私授权与最终仲裁，不运行判定模型；
* 判定服务可被 CX-O 通过受保护端点调用，返回带 `trace_id`/`config_version` 的结果；
* 若未来需要把动力学也迁入 CX-S，配置 `dynamics_owner=cx_s` 可切换，默认 `cx_o`。

#### Scenario: 判定不在 CX-O 本地跑

* **WHEN** 检查 CX-O 进程
* **THEN** 不加载判定模型/不执行情绪分类；只通过客户端调用 CX-S

#### Scenario: 推理统一

* **WHEN** 主聊天与 Dream 生成
* **THEN** 两者都经 CX-S 引擎，携带各自 request 上下文

### Requirement: Dream 章节拐点注入

系统 SHALL 在 Dream 生成中按章节切换情绪方向：

* 梦境按 `chapter` 组织；每章开始调用判定，绑定该章方向与强度；
* 章内保持稳定，不逐段抖动；
* 拐点可配置：章节边界、剧情转折、情绪转折阈值；
* 每章记录 `chapter_id / direction / intensity / knob / intent_id`；
* 章节切换失败时回退上一章方向或 null，不阻断生成。

#### Scenario: 章节切换

* **WHEN** 梦境从第 1 章进入第 2 章
* **THEN** 第 2 章使用新的方向/强度；第 1 章记录不被覆盖

#### Scenario: 拐点可配

* **WHEN** 配置拐点规则
* **THEN** 按规则切章；关闭拐点时整篇一个方向

### Requirement: 禁止注入清单

系统 SHALL 保证以下请求不携带 steer：summary-agent、memory-agent、memory-chat、记忆检索/归档/情绪分析、打断分类、弹幕审核、插件上下文。
即使 `mode=enabled` 且四开关全开，这些入口的请求体也必须无 steer 字段（或显式 null），并有测试断言。

#### Scenario: 零注入

* **WHEN** 上述入口发起 LLM 请求
* **THEN** 请求体不含 steer；审计标记 `injection_excluded`

### Requirement: 说话者区分

系统 SHALL 区分 AI 自身情绪与用户情绪：只有 AI 自身动机/情绪进入注入；用户情绪只作为 appraisal 输入并标注置信度。

#### Scenario: 不混淆

* **WHEN** 用户表达强烈负面情绪而 AI 自身状态平稳
* **THEN** 注入方向来自 AI 自身状态，不直接复制用户情绪

### Requirement: 对立方向抑制与符号约定

系统 SHALL 支持对立方向抑制，并明确零值与负值的处理：

* 单卡线：`v_eff = normalize(v_pos − λ·v_opp)`，λ 可配（默认 0.3），注入与 A10 均按 `v_eff`；
* Qwen4 线：δ 可正可负，但限幅且保证 `w_s ∈ [w_min, w_max]`，不得把流压到 0；
* 零值：`c=0` 或 `δ≡0` 必须显式短路（不注入/走 `gate=0`），不得依赖乘积为零；
* 零向量：`‖v‖₂ < 1e-6` 必须拒绝并记 `direction_degenerate`，不得静默注入；
* 负值：`c ≥ 0`，禁止用负 c 冒充对立；方向分量可正可负。

#### Scenario: 对立抑制

* **WHEN** 选中 happy 且配置了 happy↔sad 对立对
* **THEN** 注入向量为 `normalize(v_happy − λ·v_sad)`，与 `v_happy` 的 cosine < 1
* **AND** A10 按 `v_eff` 绑定，不按 `v_happy` 绑定

#### Scenario: 零与负值边界

* **WHEN** 方向为零向量、c=0、或 Qwen4 δ 超限
* **THEN** 零向量拒绝、c=0 短路不注入、δ 被限幅且 w 在边界内
* **AND** 审计分别记录 `direction_degenerate` / `knob_zero` / `delta_clamped`

### Requirement: Qwen4 双线协议文档

系统 SHALL 输出 Qwen4 服务器线注入协议：GatedResidual `injection` 挂点、**门控层乘法调制（不修改 KV cache）**、会话级向量、`cache_salt`、`gate=0` 单位权重、slot reset 清零、共用/不共用清单；标明本轮不实现。

#### Scenario: 注入形态

* **WHEN** 阅读协议文档
* **THEN** 明确注入是给每层门控 logits 加标量偏置 `δ_s`、经 `w_s = 2σ((inject_s+δ_s)/4)` 乘法调制写回，**不是**向 KV 写向量
* **AND** 明确 KV 差异是残差变化的间接副作用，由 `cache_salt` 隔离
* **AND** 明确禁止直接改写 KV cache、K/V 投影后叠加、写入 paged KV block

## MODIFIED Requirements

### Requirement: 方向注册与标定

从「6 个固定方向」改为「106 个目录方向 + 可配置启用集」；首版只标定第 20 层，其余层 `uncalibrated` 不得注入。

## REMOVED Requirements

### Requirement: 无

无移除项；旧三对方向保留为兼容子集。

## 非功能需求

* **NFR-1 显存**：256 × 2048 × 4B ≈ 2 MB 方向表，常驻；显存增量 ≤8 MB。
* **NFR-2 性能**：故事/残差/标定离线；在线只做动力学一步 + 词选择 + 注入，P95 增量 ≤5ms。
* **NFR-3 可复现**：故事、残差、方向、动力学参数、验证报告全部落盘带版本。
* **NFR-4 兼容**：旧 `max_dirs=16`、旧三对、旧 A10 报告继续有效。
* **NFR-5 安全**：默认 shadow；未标定方向不得注入；一键归零有效。
* **NFR-6 可配置**：上述全部要素通过配置或插件修改，不改代码。

## 约束与依赖

* 槽位扩展需改 `vendor/strata`（已获 T9a 授权范围），需备份与回退。
* 残差提取依赖 BF16 权重与 GPU；GPU0 可能被占用，用 GPU1。
* 故事生成用本地 Qwen3.6-35B，不调外部 API。
* 冻结契约需按 s0601 扩：新增目录/动力学 schema、`max_dirs` 常量。
* Qwen4 线仅文档。

## 验收标准

### AC-1：方向目录完整性

* **Type**: `rule`
* **Given** 方向目录文件。
* **When** schema 校验并统计。
* **Then** 106 项、14 类、slot 0–105 唯一连续、每项有 valence/arousal、奶茶 `category=special`；`dir_registry_sha256` 可复算。
* **Pass Condition**：校验通过且清单落盘。
* **Evidence**：目录 JSON、schema 输出、sha256。

### AC-2：槽位 256 且旧兼容

* **Type**: `rule`
* **Given** 旧 `max_dirs=16` 与新目录。
* **When** 分别加载注入。
* **Then** 旧产物逐字节不变；`dir_slot=105` 可用；`dir_slot=256` 被拒；引擎 `kMaxDirs=256` 生效。
* **Pass Condition**：旧回归全绿 + 越界测试通过 + 真机 106 方向注入一次成功。
* **Evidence**：测试日志、`STEER_OK`、旧基线对比。

### AC-3：故事生成与泄漏检查

* **Type**: `rule`
* **Given** 106 词与生成配置。
* **When** 每词生成 5–8 篇并扫描。
* **Then** 数量达标；泄漏项被标记排除；元数据齐全；可复现。
* **Pass Condition**：总数 ≥530、泄漏报告完整、复现一致。
* **Evidence**：故事 JSONL、泄漏报告、复现对比。

### AC-4：残差提取正确

* **Type**: `rule`
* **Given** 106 词故事集与第 20 层。
* **When** 从第 50 token 起平均并减总均值。
* **Then** 每方向 `[2048]`、`‖v‖₂=1`、无 NaN/Inf；重复提取 cosine ≥0.999。
* **Pass Condition**：106/106 通过。
* **Evidence**：方向文件、统计、复算结果。

### AC-5：12 选 1 与几何

* **Type**: `rule`
* **Given** 12 代表情绪与留出故事。
* **When** 分类并做 PCA。
* **Then** 报告准确率、混淆矩阵、基线；报告 PCA 前两主成分与 valence/arousal 相关性；<0.60 如实报告。
* **Pass Condition**：报告完整可复现，未调参冒充。
* **Evidence**：验证 JSON、逐样本预测、PCA 图/数据。

### AC-6：106 方向注入可用

* **Type**: `rule`
* **Given** 已标定方向与合法 steer。
* **When** Qwen3.6 真机注入。
* **Then** 至少 3 个不同情绪方向 `applied=true`、`units>0`、A10 通过；c 三档扫描记录。
* **Pass Condition**：真机 3 方向成功 + 归零后不注入。
* **Evidence**：请求/响应、`steer_ack`、引擎日志、A10。

### AC-7：动力学模型确定性

* **Type**: `rule`
* **Given** 固定初始状态、固定事件序列、固定时间步。
* **When** 运行动力学。
* **Then** 两次输出逐字段一致；need 不越界、不锁死；`config_version` 记录。
* **Pass Condition**：确定性测试 + 边界测试通过。
* **Evidence**：测试日志、状态轨迹。

### AC-8：动力学可自定义

* **Type**: `rule`
* **Given** 修改 needs 目录/耦合矩阵/冲量矩阵/映射规则。
* **When** 热加载并运行。
* **Then** 新配置生效、不重启、记录版本；非法配置被拒并保留旧配置。
* **Pass Condition**：四类配置改动各一组测试 + 插件钩子生效/异常回退。
* **Evidence**：配置样本、测试日志、版本记录。

### AC-9：动机派生情绪

* **Type**: `rule`
* **Given** 高正/高负/中性三组状态。
* **When** 派生情绪并选方向。
* **Then** 三组产生不同方向或明确 unavailable；命中词、规则 id、置信度可查；AI 自身与用户情绪不混淆。
* **Pass Condition**：三组对照 + 说话者区分测试通过。
* **Evidence**：映射报告、intent 回放、测试。

### AC-10：未标定方向不得注入

* **Type**: `rule`
* **Given** `status=draft` 或未标定层。
* **When** 尝试注入。
* **Then** 预检拒绝或 null，记录 `direction_uncalibrated`。
* **Pass Condition**：反向测试通过。
* **Evidence**：测试日志、审计。

### AC-11：Qwen4 协议文档完整

* **Type**: `rule`
* **Given** Qwen4 方案文档。
* **When** 阅读输出文档。
* **Then** 覆盖挂点、会话级向量、cache\_salt、gate=0、slot reset、共用/不共用清单；标明不实现。
* **Pass Condition**：6 要点齐全、无虚假「已实现」。
* **Evidence**：文档路径、审核记录。

### AC-12：证据真实性

* **Type**: `rubric`
* **Dimension**：情绪方向与动力学实验证据的真实性、完整性。
* **Scale**：1-5。
* **Anchors**：1 = 只报准确率；3 = 有样本/基线但缺混淆矩阵或复现；5 = 故事来源、泄漏检查、逐类准确率、混淆矩阵、PCA 几何、随机基线、复现命令、未达标项与局限齐全。
* **Pass Threshold**：≥4。
* **Evidence**：评估报告、原始预测、复现脚本。

### AC-13：注入强度旋钮

* **Type**: `rule`
* **Given** `emotion_intensity` 0/0.25/0.5/0.75/1 五档与固定情绪方向。
* **When** 逐档注入并记录 c。
* **Then** c 单调上升且符合 `c_max × knob^γ`；0 档不注入；超上限/变化过快被拒；shadow 下只影响影子；归零后下一轮不注入。
* **Pass Condition**：五档测试 + 归零测试 + shadow 测试通过。
* **Evidence**：旋钮配置、c 计算记录、注入 ack、审计。

### AC-14：非线性与回退

* **Type**: `rule`
* **Given** linear 与 nonlinear 两套预设、固定输入。
* **When** 分别运行并切换。
* **Then** 两者各自确定性可复现；nonlinear 呈现饱和/平滑且无 NaN/爆炸；切回 linear 与旧行为一致。
* **Pass Condition**：两预设测试 + 切换测试 + 边界测试通过。
* **Evidence**：配置、状态轨迹、测试日志。

### AC-15：判定与推理归 CX-S

* **Type**: `rule`
* **Given** CX-O 与 CX-S 两仓运行态。
* **When** 检查依赖与调用链。
* **Then** CX-O 不加载判定模型、不执行情绪分类；判定经 CX-S 端点；主 LLM 与 Dream LLM 均在 CX-S 引擎。
* **Pass Condition**：静态依赖检查 + 调用链测试 + 一次真实判定往返。
* **Evidence**：依赖图、调用日志、`trace_id`。

### AC-16：Dream 章节拐点注入

* **Type**: `rule`
* **Given** 多章梦境与拐点配置。
* **When** 逐章生成。
* **Then** 每章有独立方向/强度记录；章内稳定；切章按配置生效；失败回退不阻断。
* **Pass Condition**：三章以上梦境测试 + 拐点开关测试通过。
* **Evidence**：章节记录、注入 ack、生成文本。

### AC-17：禁止注入清单

* **Type**: `rule`
* **Given** 摘要/记忆/弹幕审核等入口与全开开关。
* **When** 发起请求。
* **Then** 请求体无 steer 或显式 null；审计标 `injection_excluded`；测试断言覆盖全部清单。
* **Pass Condition**：清单逐项测试通过。
* **Evidence**：抓包、测试日志。

### AC-18：对立抑制、零值与负值

* **Type**: `rule`
* **Given** 对立对配置（happy↔sad 等）、零向量、c=0、Qwen4 超限 δ。
* **When** 分别注入。
* **Then** 对立抑制后 `v_eff` 与 `v_pos` cosine < 1 且 A10 按 `v_eff` 绑定；零向量被拒并记 `direction_degenerate`；c=0 不注入；Qwen4 δ 被限幅且 `w_s` 在 `[0.2,1.8]`；负 c 被拒。
* **Pass Condition**：四类边界测试通过 + 审计字段可查。
* **Evidence**：配置、注入 ack、A10、审计日志。

## 人类裁决记录（2026-12-18：T4 验收与后续路线）

1. **0.60 不是 steering 闸门**：12 选 1 的 inductive 0.44 / paired 0.55 不等价于注入效果；注入验收改为**行为层指标**——灌入后意图脑输出在行为 / 氛围 / 决策倾向上的移动，A/B greedy + 业务样本。
2. **停止论文规模全量续跑**：T4d 配对差分 + 共享主题学习曲线外推 m=99 为 0.543（L20）/ 0.573（L30），均 <0.60；故事级 120 篇配对后词方差解释率仍 −0.40%。
3. **transductive 口径禁令**：paired（减测试主题质心）只能作诊断；不得用其生成注入向量。意图脑为单会话长驻短增量、无配对格子，会话级稳定 4 维偏置不需要在线主题质心；若做在线去基线，只能用 1M 长驻会话历史的 running baseline，或训练小型投影头把判别映射进 4 维 inject 空间。
4. **首版范围收缩**：只保留高区分情绪词——按 token 级逐类复核后定稿为 **jealous / afraid / nostalgic**（2026-12-18 人类确认），hopeful/sad/exhausted 等低召回词首版不注入。
5. **跨模型/跨精度迁移为硬前置**：GGUF Q4 生成 + BF16 提取 → Qwen4 W4A16 FP16 计算的方向余弦一致性，是方向能否灌入 Qwen4 §7.3 注入表的前置条件（本地暂无 Qwen4 W4A16 FP16 权重，目标口径待确认）。本地 T4e（2026-12-18，同模型 Qwen3.6 BF16 ↔ UD-Q4_K_XL GGUF，120 篇）已得方向余弦 0.9986（min 0.9979）、raw 0.9998、12 选 1 与 BF16 同为 0.4583；但实测 HF hidden_states[20] ↔ 引擎 dump layer 19，而 T7 注入表用的引擎 layer 20 方向余弦仅 0.964 → **层约定待裁决**。
6. **表示选型**：倾向 token 级内容 token 均值（paired 优于故事级整篇均值），但注意 480 token 级 vs 120 故事级同时混淆了主题数（20 vs 5）；同 5 主题对照下两者近零，不能单凭此宣称「content_mean 显著优于故事均值」。
7. **层约定（2026-12-18 追加裁决）**：T4e 实测 HF `hidden_states[20]` ↔ 引擎 dump **layer 19**（方向余弦 0.9986；引擎 layer 20 仅 0.964）。人类裁决：**注入改到引擎 layer 19**，T3/T4 证据保持原 HF hidden_states[20] 口径；T7 表与注入脚本已按 20→19 映射并重跑链路通过。2026-12-19：T5 注册产物同步 engine layer 19（`source_direction_layer=20`、`layer_group=QSA`、preset `emotion12_l19`）；标定门槛改为「复算 cosine ∧ 行为层验收报告 pass」（无报告→`draft`/`behavior_acceptance_pending`）；首版 3 词定 jealous/afraid/nostalgic；T7 3 词 × c 三档 9/9 链路通过且 A10 9/9 PASS（max_ratio_final=0.02930）。

## Open Questions

1. **是否补足到 171 词**：当前 106（105 情绪 + 奶茶）。补 65 词需再生成约 400 篇故事；槽位已预留。
2. **「奶茶」语义**：特殊/中性对照方向，还是"想要一杯奶茶"的具体欲望？影响映射规则。
3. **注入强度 c 默认值**：实验用 `c × 典型范数`；首版建议 0.1/0.2/0.3 三档扫描。
4. **多情绪组合**：一次注入 2 个方向是否允许加权，还是只取 top-1？
5. **动力学默认参数**：needs 初值、耦合矩阵、冲量矩阵的首版默认值需人类复核。
6. **故事规模与成本**：论文规模为 127,200 篇（106 词）。按本地 35B 单篇约 2–5 秒估算，总机时约 70–180 小时；需确认是「全量一次跑完」还是「先 12 词 pilot（14,400 篇）验证方法后再全量」。
7. **斜杠旋钮的默认值**：首版默认 `emotion_intensity=0`（理性）还是 0.3（轻度情绪化）？建议默认 0，显式开启。
8. **非线性默认预设**：默认 nonlinear 还是 linear？建议默认 nonlinear 但保留 linear 一键回退。
9. **γ 与 c\_max 默认值**：γ=2.0、c\_max=0.3 为建议值，需真机扫描确认。

## Handoff State

* **工程过程**：读取并核实论文方法与 Qwen4 方案；确认 `kMaxDirs=16` 硬约束；确认四个裁决；完成 spec/plan/checklist 与动力学模型设计。→ 后续按 `tasks.md`/`checklist.md` 推进：T0/T1/T2/T3/T4/T6a–d/T7b/T7c/T8 完成，T5/T7/T9 blocked；2026-12-20 授权收尾（`execute-seal4-kv-compression` T0）：s0601 落盘 PASS（public 3 新文件 + BASELINE 27 文件 + 34 passed）、NFR-1 修复后显存 pass（+6 MiB ≤8 MiB）、行为层 pilot3 执行但 pass=false（`accepted_words=[]`，抽检 pending），checklist 57/58（唯一缺口 F AC-6）。
* **交接状态**：**已批准并进入实现（2026-12-20 授权收尾后）**——`public/` 已按授权新增 3 文件 + `BASELINE.json`（PASS 27 文件，既有 24 文件未改）；`vendor/strata` 已按授权做 NFR-1 改动（保留既有 6 文件 T1/T9a 改动）；上一轮 T5/T7/T9 仍 blocked（AC-6 依赖行为层通过）；详见 `.trae/documents/20261220_模块0_上一轮授权收尾.md` 与本 spec `tasks.md` 三段交接。
* **最终结果**：T0 实体产物与读数见 `.trae/specs/execute-seal4-kv-compression/tasks.md` 与 `acceptance_emotion171_20261219.md/.json` §九；整体交付未闭合（T5/T7/T9 blocked），不把 12 选 1、内部 pilot/链路注入写成效果验证。
