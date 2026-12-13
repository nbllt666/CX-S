# 类人动机与情绪方向引擎（双仓 v2）- 需求规格

## 基本信息

- **change-id**：`implement-motivation-affect-engine`
- **范围**：`c:\CX-S` 与 `c:\CX-O` 双仓同步实现。
- **当前阶段**：Specify / Plan 修订，等待 GN-004 完整复审与人类批准。
- **方案基线**：C 的事件溯源 + B 的状态/执行分层 + A 的视觉内部表示；JEV 采用 **TypeSafe Jev 式结构化判定**，不是 JEPA。
- **首版模型硬目标**：`Qwen/Qwen3.6-35B-A3B` / 当前兼容 GGUF 与 Strata q36；不得用 0.8B/4B 替代真机验收。
- **后续运行时**：首版 `strata_q36`；必须预留 `vllm` DecisionRuntime 适配。vLLM 版本是后续独立交付，不包含在本轮已完成声明中。
- **请示记录**：ASK-MOTIVATION-V2-01～08；完整问答以本会话为准，落盘摘要见 checklist。
- **判定头闸门**：T1 先在 35B 上实测 choice-token/logprob 与 JevAny 式 Pointer/Score 头，再由 HUMAN-HEAD-FREEZE `[V]` 决定 T9 首版头型；未冻结前 T9 不得开工。
- **共享边界**：仅承诺图片一次 ViT 编码与只读视觉 embeddings；判定分支私有 GDN/conv/KV。文本前缀/ full-attention KV 只有在 T1 验证后才可作为可选优化，不承诺零重复 prefill。

## Overview

### Summary

以对人类需要与动机的抽象建立 **AI 角色自身**的类人动机；用户的文本、语音、表情和行为只作为带不确定性的评价证据。CX-O 维护事件、需要、动机、情绪 episode、隐私与最终策略；CX-S 在同一个 Qwen3.6-35B 多模态请求中复用一次视觉编码，运行 Jev 式 Choice/Score/Noul 判定；判定分支使用私有模型状态，候选在主模型 decode 前完成选择与预编译 STEER 绑定。动机派生情绪方向，情绪经仲裁后影响表达；未完成校准的内部视觉表示只允许影子观察。

### Purpose

把 CX-S 已完成的“方向注入”升级为“为何注入、注入什么、何时不注入”的闭环，并将 CX-O v1 四维动机接入多模态产品、自主循环和可回放数据集。首版同时建立后续自训练判定头与 vLLM 运行时所需的契约，而不是再增加一套彼此脱节的情绪标签。

### Target Users

AI 角色交互用户、角色配置/校准者、动机与多模态方向注入研究者。

## Goals

1. 兼容 v1 四维动机与 focus，扩展配置驱动的需要目录。
2. 统一观测、序号、幂等、回放、删除和跨仓关联 ID。
3. 情绪由需要评价与目标进展派生，不成为另一组任意覆盖动机的标签。
4. 在 Qwen3.6-35B 主运行时内提供 Jev 式候选概率判定；复用 JevAny 的协议/数据/头设计，但不把独立 Python 服务作为首版关键路径。
5. 同一多模态请求只编码一次视觉信息并共享只读视觉 embeddings；判定分支私有 GDN/conv/KV，在 decode 前 join，超时本轮恒等。文本前缀复用不是首版承诺。
6. 打通 HTTP、WS、语音轮、ACP/自主循环、工具后续轮、TTS 与用户校准。
7. 默认 shadow：不改变最终出站提示词、TTS 指令或 STEER；用户逐项显式开启生成影响。
8. 建立脱敏导出、离线回放、人工修正和后续训练接口。

## Non-Goals

- 不训练基础模型或视觉塔，不声称 zero-shot 判定、动机分类或情绪注入已有经验证的准确率/效果。
- 不把 AI 状态称为人类真实感受，不做心理诊断；不把用户表达直接认定为其内心事实。
- 不向动机/情绪授予工具、发帖、直播、电脑控制或资金权限。
- 不复用 Qwen3.6 方向/标定到 Qwen4；Qwen4 仅能力协商和明确不支持。
- 不在本轮交付 vLLM 内核实现、JEPA 预训练或在线自更新。
- 不重写 STEER 数值编译、A10、槽位与既有 decode 注入语义；prefill 与既有 MTP verify 窗口仍不注入。
- 不新增独立管理后台；界面位于既有 Agent 生活实验页及必要设置区。

## Background & Context

### 已核实事实

- CX-S 已有方向编译、39 层标定、16 方向槽、A10/gain、审计和行协议。直接调用 CX-S `/v1/chat/completions` 时省略 `steer` 仍按旧契约 400；显式 `null` 才是关闭。
- 当前 STEER 在 decode 相位注入，prefill 产生的首个 token 不受注入；因此“decode 前完成绑定”不意味着首 token 的 logits 被改变。
- CX-O v1 有 `curiosity/social_need/creative_drive/fatigue`、focus、时间演化、真实行动反馈和 `motivation_state.json`。
- CX-O 统一流式管线当前只向 LLM client 传 messages/temperature/max_tokens/tools；client 请求体没有通用 `steer` 透传，必须新增 provider 传输任务。
- CX-S 当前 ChatMessage 只接受字符串 content；在线图文和内部视觉 tap 均待实现。SVE1/投影输出不等于 ViT 内部 hidden，也不等于主 LLM 残差。
- 开源核查（2026-12-12）：
  - [JevAny](https://github.com/SimpleJev/JevAny)：Apache-2.0，官方目录含 Qwen3.6-35B-A3B 与 image/video；其公开 smoke 证明相应加载/训练/媒体链路，但不证明动机质量。适合复用协议、PointerHead、校准和训练数据设计。
  - [Valen](https://github.com/Valen-Team/Valen)：Apache-2.0，0.8B～27B 多模态判定完整，但主基座为 Qwen3.5 系，首版只作对照。
  - [JevEmbed](https://github.com/HITsz-TMG/JevEmbed)：适合后续轻量 embedding 头。
  - [openjev-sglang](https://github.com/ekzhang/openjev-sglang)：展示首 token 候选 logprob 归一化，但**无 LICENSE，禁止复制代码**，仅参考公开算法思想；后续 vLLM/SGLang 可参考其运行时方向。
- 本机双 RTX 3080 20GB、约 128GB RAM；35B BF16 权重约 70GB 量级，资源可行性必须实测，不能以 MoE 激活参数小为由低估。

### 主体定义

**“对人的动机进行抽象”指以人类需要理论为设计来源；运行时需要与动机属于 AI 角色。** 关于用户状态的推断只是外部评价证据，必须带置信度，不是对用户的心理读取。

### 模式与出站行为矩阵（冻结）

| 模式/开关 | 采集与状态 | UI/研究记录 | 新增规划/聊天提示词 | TTS 情绪订阅 | STEER |
|---|---|---|---|---|---|
| `off` | 不启动新增感知/评价；v1 既有行为不变 | 仅旧状态 | 关 | 关 | 关 |
| `observe` | 评价、episode、状态更新 | 可见 | 由 `prompt_context` 独立控制，默认 false | `tts` 默认 false | `steer` 默认 false |
| `shadow`（默认） | 同 observe，并计算候选提示词/TTS/intent | 保存基线与候选差异 | **实际发送旧提示词** | **实际发送旧 TTS 指令** | **实际 steer=null** |
| `enabled` | 同 observe | 可见 | 用户显式置 true 后生效 | 用户显式置 true 后生效 | 用户显式置 true 后生效；视觉影响另需校准门槛 |

- `shadow` 不是“只禁止 STEER 但允许提示词/TTS 改变”。验收必须比较最终出站消息、TTS 请求和 steer 字段。
- 视觉 `visual_influence` 默认 false；即使总体 enabled，未通过质量门槛的视觉表示仍只进 shadow 报告。
- 自主循环是否读取新需要/情绪由 `prompt_context` 控制；关闭时只保留 v1 原有四维/focus 行为。

## Functional Requirements

### FR-1：统一事件、序号与幂等

接收文本、ASR、图像/关键帧、视频、行动结果、人工校准、删除 tombstone 和生命周期事件。`event_id` 用于幂等；每 `cxo_agent_id + session_id` 另有单调 `seq`、事件 `ts` 和 `privacy_class`。非法/冲突事件返回稳定错误；事件支持 `turn_id/causation_id/evidence_refs`。

### FR-2：v1 兼容的需要状态

保留旧四标量与 focus；新增版本化 needs。每项含 `value/confidence/source/updated_at`。旧状态文件可迁移，损坏文件不得静默覆盖；旧 API 四字段语义不变。

### FR-3：真实反馈与防失控

时间演化、真实行动成功/失败、人工校准按权限改变需要；LLM 自述不能直接满足需要。比例衰减、上下限、变化速率和反馈冷却可配置，防止边界锁、饱和与正反馈放大。

### FR-4：动机派生情绪 episode

依据需要相关性、目标促进/受阻、社交反馈、确定性、控制感及授权的唤醒线索派生 episode。至少含 `valence[-1,1]`、`arousal[0,1]`、`control[0,1]`、`certainty[0,1]`、触发需要、证据、起止/衰减、置信度和状态版本。

### FR-5：JEV 式受限判定与零样本回退

判定问题只能是 Choice/Score/Noul 及冻结的动机/情绪问题模板；输出候选概率、校准温度、模型/提示词版本、证据和置信度。T1 必须在 35B 上实测 choice-token/logprob 与 JevAny 式 Pointer/Score 头的资源、延迟和改造量，经 HUMAN-HEAD-FREEZE `[V]` 后才确定 T9 头型；不得由实现者自行把“直接判定头”替换为其中一种。无论头型如何，均不得自由生成 STEER 参数。独立语义评价模型超时、非法 JSON 或不可用时回退确定性 appraisal。

### FR-6：一次视觉编码与内部表示

同一多模态请求的图像只做一次 ViT 编码，生成请求级 `vision_handle`；主 prefill 与判定分支共享只读视觉 embeddings。判定分支的 GDN state、conv history、新增 KV 和 scratch 均为私有；full-attention KV/文本前缀只有在 T1 证明可安全只读后才可作为可选优化，不承诺零重复 prefill。另提供指定内部视觉块的只读 tap 和完整 manifest。图像主链路必须覆盖 OpenAI content parts→引擎图片协议；若图片只供判定而未进入主生成 messages，响应和审计必须明确 `main_model_consumed_image=false`。缓存复用按内容哈希和 TTL 记录。

### FR-7：视觉影子与有界融合

视觉先产生变化、新颖度、时序聚合和原型证据，但**必须先通过 T10a 视觉校准**（`calibration_passed=true` + 注册表版本 + 评估集版本 + 未过期 + 未吊销 + 签名有效 + 样本量与留出指标达标）。人类 2026-12-12 裁决“视觉先校准”：未校准时图像题 skip、不产生 appraisal、`fusion_delta=0`、`visual_status=uncalibrated`；只有校准通过且用户显式开启 `visual_influence`，才允许在 CX-O 评价器中进行有界晚融合：单证据权重 ≤0.20、总视觉权重 ≤0.30、半衰期 ≤30s、状态版本过期即丢弃，并可由一键归零立即禁用。融合只调整 appraisal 的置信度/目标相关性，不直接写 STEER 系数；缺失不可解释为中性。未校准证据永远不能因请求参数自封 `calibration_passed`，`calibration_passed` 只能由服务端 `resolve_calibration` 置位。

### FR-8：方向意图与 A10 绑定

映射只选择当前模型已注册、已标定的效价/平静/专注方向；新需要无方向时记录 unavailable。正反极互斥，受置信度、总增益、变化率、TTL、units 和 A10 限制。prefill 前必须把有限候选分别编译为**有效候选执行制品**并通过 A10。制品的 canonical payload 必须包含实际将发送给引擎的完整 STEER 内容：全部 units、direction 标识及方向向量哈希、layer/dir_slot、alpha_abs/g/g_raw、p_bar/inv_sigma、clamp_lo/hi、write_weight、unit_role、pair_mode/opp_unit_index/flags、epsilon/kappa、omega_tilde/tau，以及模型/compat/方向表/标定和 A10 探针语料版本。规范化对象必须是**实际线路 JSON 的执行超集**，不是内存 dataclass：T2a 固定键排序、UTF-8、分隔符、unit 顺序（不得对有语义的 unit 重排）、float32 精度、`-0.0→0.0`、非有限值与 `g_raw=null` 的显式转换、omega/tau 全表和方向向量哈希。排除字段仅限传输型 `request_id` 与时间戳；随后计算 `candidate_execution_hash`，另将该 hash 与完整八字段上下文及 binding_id 绑定。A10 报告绑定此执行 hash；join 时必须从实际待发 payload 重算并比对，认证后禁止重编译或改写。任何方向、层、系数、置信度强度或双侧组合变化都会改变执行 hash，而不是只验证外层 `SteeringSpec` 或报告文件哈希。

### FR-9：跨仓 ID、仲裁与回执

区分 CX-O 字符串 `cxo_agent_id`、CX-S 整数 `cx_agent_id`、字符串 `session_id/turn_id/episode_id/intent_id/trace_id` 和正整数 `steer_request_id`。**`steer_request_id` 唯一由 CX-S 预检服务分配**（启动 epoch+单调计数器）；CX-O 只生成 `turn_id/generation_round`，通过预检申请 ID，不得自行编造或复用。`intent_id` 表示同一决策的 lineage，`intent_version` 在每次重新仲裁/证据变化时递增，`binding_id` 只代表某一 generation_round 的签发记录；三者不得混用。统一绑定上下文为 `(cxo_agent_id,session_id,turn_id,generation_round,steer_request_id,state_version,intent_id,intent_version,engine_slot)`。未配置显式 agent 映射时禁止注入，不得全部回落 1。CX-O 可接受/降权/拒绝/过期作废；CX-S 回执含 trace、映射、方向、A10、compat 与引擎状态。

### FR-10：decode 前调度与无半生效

主 prefill 与判定分支同时发起；判定使用独立 CUDA stream（若实测可行）和私有 GDN/conv/KV，不得原地推进主 session。时序固定为：`t0=主 prefill GEN 已派发`、`t1=视觉 embeddings 就绪`、`t2=主 prefill 完成`、`t3=判定结果就绪`、`t4=请求级 STEER bind 提交`、`t5=首次 decode kernel 启动`。prefill 前必须完成有限候选映射、canonical spec 编译和 A10；join 只做已认证候选选择、request/turn/state_version/TTL 校验与绑定。`join_deadline=t2+100ms`；t5 必须等待 t4 或 deadline/失败释放，任何网络仲裁、全量 A10 或新编译不得计入 join。join 超时/迟到/state 过期时先取消候选；只有引擎确认该候选从未提交或已完整撤销且 STEER 无残留，才允许 identity release 并继续 t5。若 t4 bind 被拒绝、部分提交或结果不确定，则**不得假定恒等**：取消本轮且确保尚未产生 token，在引擎确认会话可安全重启后，允许以 `steer:null` 重新发起整轮一次；开始 decode 后禁止透明整轮重试。首版 q36 只允许单活动生成并显式加引擎级锁，不为多 slot 并发假装隔离；所有结果、取消和审计绑定 `(cxo_agent_id,session_id,turn_id,steer_request_id,engine_slot)`，迟到结果不得绑定下一轮。所有 applied 请求必须有引擎时间戳证明 `t4<t5`。另定义 `t6=首个内容 token 离开受控缓冲并对 CX-O/最终客户端可见`；引擎或 CX-S 必须在 t6 前保持首 token 受控。若 t4 失败，只能在已采样首 token 尚未出受控缓冲且引擎支持废弃/清理时取消并 null 重启；若首 token 已对外可见，即视为流已开始，禁止整轮重试，只能走既有流错误路径。T1 必须实测首 token 采样、`T` 行、CX-S 转发、t4/t5/t6 的真实顺序，T2b 冻结门控或废弃协议。同一 `turn_id` 的工具循环中，**每次实际模型生成**都有递增 `generation_round`，并向 CX-S 预检申请新的 `steer_request_id`；上一轮 binding 不得重放。工具结果先作为新观测事件发布并推进 state_version。此时可以复用同一 `intent_id` lineage 和已认证 `candidate_execution_hash`，但必须重新仲裁并递增 `intent_version`，生成**绑定当前 state_version、新 generation_round 和新 request id 的新 binding 记录**；若 TTL、归零或证据失效，则旧决策版本不得执行，并生成新的 intent version 或新 lineage。复用 execution hash 不等于复用旧 intent version/binding。

### FR-11：产品入口与 provider 传输

**所有用户可见的角色对话均纳入本轮**：CX-O HTTP `/api/chat`、`/api/chat/stream`；WS `/ws`、`/api/ws/{agent_id}`、`/api/ws/chat` 的 `chat/chat_stream/chat.message/chat.stream/chat.multimodal` 及共享工具循环；全双工语音及其二次生成；ACP 自动回复；自主循环；同一 turn 的流式 `generate_chat_stream` 和非流式 `_process_tool_calls`；AnythingLLM 兼容 `/v1/workspace/{slug}/chat`、`/stream-chat` 与 `/v1/openai/chat/completions`（经 census 确认的实际角色生成路径）；直播弹幕回复 `live_client`；会议圆桌中用户可见的多 Agent 回复；DreamTalk 中用户插话触发的可见角色共演（纯后台做梦/总结仍排除）；旧 `type=chat/chat_stream` WS 消息与新 action 一并覆盖。首版视频输入仅指既有视觉服务的关键帧/clip 摘要事件，不包含独立视频文件解码生产者。仅记忆管理命令 `memory_chat`、记忆摘要、蒸馏、Dream/后台总结等非用户角色生成可排除，且必须在 T0/T2a 入口 census 中逐项列出调用点、理由和测试 ID；新增遗漏的用户对话路径按同一策略接入，不得静默跳过。CX-O 的 CX-S provider 必须能透传顶层 `steer`；非 CX-S provider 不发送该字段并报告 `steer_unsupported`。每个入口和工具后续轮都必须验证实际 provider 请求体。

### FR-12：UI、校准与撤回

Agent 生活页展示旧四维/needs/focus、episode、证据、判定概率、视觉模式、intent/A10/ack 和实际出站开关。提供 off/observe/shadow/enabled、三个生成影响独立开关、立即归零、手动调整需要/情绪、合适/过强/不适反馈、授权撤回和删除。区分规则、JEV、独立 LLM、视觉未校准和实际注入状态。

### FR-13：双仓隐私、留存和删除矩阵

| 数据 | 默认持久化/TTL | 责任方 | 删除要求 |
|---|---|---|---|
| 原始图像/音频/视频帧 | **不持久化到数据集**；允许受控临时文件：专用目录、当前用户权限、固定后缀/大小、`finally` 删除、崩溃后 TTL≤1h 清理；默认不保留副本 | 两仓采集/服务 | 撤回后停止新采集，在途请求取消或禁止继续写；删除临时文件并扫描目录 |
| 完整视觉隐状态 | 默认不落盘；研究导出需单独授权，启用后最长 24h | CX-S | 按 ref/request/trace 删除并回传回执 |
| 短期判定/主模型请求缓存 | 最多 300s | CX-S | 按 trace/request 清除，禁止过期复用 |
| 观测事件/episode/校准/intent | 默认 30 天，可配置 | CX-O | 60s 内按 agent/session/episode 删除或脱敏 |
| 注入/审计回执 | 沿用既有审计期，默认 30 天；不含原文/原图/完整张量 | 两仓 | 删除可定位内容；保留约定哈希、tombstone 与删除审计 |
| 研究导出 | 仅用户授权的数据集；生成后由导出清单管理 | 导出方 | 按 export_id 删除；已复制到外部的副本须登记并提示 |

删除采用跨仓两阶段：CX-O 创建 `deletion_id` 并传播到 CX-S，状态为 `accepted→propagating→deleted/failed/pending_retry`。**60s 是对端在线且可用时的删除 SLO**；超时或对端不可达必须显示 pending/failed、阻止继续读取本地可用副本并持续重试，不得宣称跨仓完成。只有两仓均删除成功且旧 ref 查询不可读，才能标记 deleted。删除后保留 `event_id` 哈希、seq、deletion tombstone 和新的 `deletion_epoch`，因此只能对“未删除数据集”重放出相同状态；删除后的回放显式标注 redacted，不得声称仍可重建原状态。

### FR-14：导出、回放与训练接口

导出事件、JEV 问题/候选/概率/模型版本、评价、状态哈希、intent、A10/ack、人工修正和授权证据。回放不调用模型。训练消费者使用固定 JSONL 与可选张量 manifest；JevAny PointerHead/LoRA 可在独立训练环境使用导出数据，在线服务不执行训练。

### FR-15：能力协商、故障和 Qwen4

CX-S 报告 `text_steer/multimodal/visual_tap/decision_runtime/vllm/planned`、模型与权重指纹、支持层、agent 映射和 A10 状态。Qwen4 返回 `unsupported_model_for_affect`/`visual_tap_unsupported`，不得借用 q36 标定。必须区分：①**判定分支/affect 视觉故障**：用户原图已由主生成链正常消费，仅以 `steer:null` 继续；②**主视觉编码、图片传输或 GENI 装载失败**：主模型未看到图，携带图片的请求必须在 GEN 前失败并返回可见错误，禁止静默改写成文本-only 成功；只有用户显式选择“不带图重试”才可发送移除图片的新请求，并标记 `main_model_consumed_image=false`。若整个 CX-S 聊天端点不可用，走既有 provider 故障转移或显示错误，不能承诺“CX-S 宕机仍经 CX-S 聊天”。

## Non-Functional Requirements

- **NFR-1 兼容**：旧 v1 字段、旧客户端和 CX-S `steer` 缺省 400 契约不变；新字段可选。request id/agent 采用双轨：新 affect/precheck/binding 路径只接受 CX-S 签发 ID，且 CX-O 未显式映射 agent 必须拒绝/null；既有直接 `/v1/chat/completions` 保留旧 `steer.request_id` 覆盖与默认 agent 行为，除非 T2a 另获人类对旧语义收紧的授权。旧 request id 只能作审计关联，不能兑换新 binding。
- **NFR-2 策略性能**：CX-O 本地确定性评价/仲裁（不含网络、JEV、视觉、CX-S 编译与持久化）使用 T2 冻结的基准包：1 个 agent/session、1 个当前 episode、8 个 needs、16 个待评价事件、4 个候选；调用纯内存 reducer+仲裁，不读 SQLite、不序列化审计。预热 100 次后测 1000 次，完整重复 3 轮，每轮 P95 均 ≤20ms；记录机器、Python、原始样本、每轮分布与脚本。
- **NFR-3 可靠**：原子写、幂等、序号冲突检测、重启恢复；任何注入故障不得在已开始流式生成后触发非协议重试。
- **NFR-4 安全**：A10、增益、限速、TTL、agent 映射和归零必须生效；loopback 之外的新写/删除端点必须复用管理 API Key，并配置 TLS 或明确部署在受保护反向代理后。
- **NFR-5 可观测**：全链由 `trace_id` 串联，性能至少分 t0～t5、视觉编码、主 prefill、判定、join 等待、绑定和首 decode；时间戳必须来自同一单调时钟，跨进程时记录时钟同步误差或改用 CX-S 引擎侧单调时钟。
- **NFR-6 测试**：单测→HTTP/E2E→UI 三重闸门；真机与 mock 证据分开。
- **NFR-7 依赖边界**：双仓不互 import 内部实现；JevAny 代码如复制必须保留 Apache-2.0 LICENSE/NOTICE，禁止复制无许可证 openjev-sglang 代码。
- **NFR-8 资源**：必须直接验证 35B；记录 RAM/VRAM、模型加载、视觉编码、判定分支和主生成的资源占用，不默认额外视觉塔无成本。

## 冻结的故障语义矩阵

| 条件 | 直接 CX-S API | CX-O 内部策略 | 是否可继续普通聊天 |
|---|---|---|---|
| intent 非法/过期/agent 未映射 | 预检 422 或稳定契约错误 | 丢弃 intent，记录原因，最终 `steer:null` | 是（CX-S 聊天端点存活） |
| `units_exceeded`/正反极冲突等请求可修正错误 | 沿用 422 | 预检失败则 null；不得在已出 token 后重试 | 预检失败时是 |
| A10 不可用/报告哈希失效 | 预检 409 `a10_unavailable` | 不注入并记录；可重新生成映射报告 | 是，null |
| 模型/方向/compat 不匹配 | 409 `model_incompatible` 或既有等价错误 | 停用该模型自动注入并提示 | 是，null |
| JEV/判定视觉超时或非法输出，主视觉正常 | 判定结果 `degraded`，不绑定 STEER | 使用规则状态或仅下轮生效 | 是，null；主模型已消费原图 |
| 主视觉编码/传输/GENI 失败且请求含图 | GEN 前返回 `main_visual_unavailable` 等明确错误，不发主 GEN | 不得静默转文本-only；可由用户显式选择无图重试 | 否，除非显式移除图片并标记未消费 |
| t0 前 STEER 预检/编译/A10 失败 | 不发送主 GEN，返回 422/409 等 | 按策略 null 或向调用方显示预检错误 | 是，可另发无注入 GEN |
| t0 后 join 超时/过期，未提交且确认无残留 | 候选取消，identity release | 记录 degraded，主 prefill 可继续至 decode | 是，无 STEER 残留 |
| t4 bind 拒绝/部分提交/结果不确定 | 不向客户端出 token；取消并清理/重建安全会话 | 引擎确认可安全重启后，仅允许 null 整轮重试一次 | 是，仅重启后；decode 后不重试 |
| CX-S affect 端点 503、聊天端点正常 | 无注入 | 熔断并 null | 是 |
| CX-S 聊天端点整体不可用 | 既有连接/5xx 行为 | 既有 provider failover/错误，不伪称 null 可修复 | 取决于既有 fallback |
| 已开始流式响应后故障 | 不得自动重发整轮 | 按既有流错误/中断处理 | 不承诺透明重试 |

## Acceptance Criteria

### AC-1：事件序号、幂等、乱序与回放

- **Type**: `rule`
- **Given**: 同 session 重复 event_id、相同 seq 不同 payload、seq 缺口、迟到事件、相同 ts 和非法 privacy_class。
- **When**: 按冻结水印 `out_of_order_watermark_ms=2000`、最大缓冲 1000 条写入（两值均由 `core/motivation_v2_config.schema.json` 的 `out_of_order_watermark_ms` / `event_buffer_max` 以 const 形态提供，**从 config 读取**，旧名 `event_watermark_ms` 仅作读入别名），重启并按 `(seq,event_id)` 回放。
- **Then**: 重复 event_id 只生效一次；同 seq 冲突返回 `event_sequence_conflict`；水印内缺口暂存，超过水印返回 `event_gap_closed` 并记录缺失，不静默跳过；已关闭序号后的迟到事件返回 `event_too_late`；同 ts 由 seq 决定顺序；同一已提交事件流和 reducer 版本得到相同状态哈希。
- **Pass Condition**: 上述每类至少一个自动化用例通过，含重启与回放哈希；证据为 pytest、事件库快照和哈希。
- **Evidence**: 定向测试日志、临时数据库、回放 JSON。

### AC-2：v1 兼容与迁移

- **Type**: `rule`
- **Given/When/Then**: 旧四维、focus、缺新字段、损坏 JSON 和旧客户端按 AC-2 场景加载/保存；旧值不丢失，新 needs 使用默认值，损坏文件原样保留且报错，旧四字段类型和语义不变。
- **Pass Condition**: 迁移、损坏保护、旧 API 与 `test_autonomy_motivation` 等相关回归通过。
- **Evidence**: 前后 JSON、pytest、契约结果。

### AC-3：动机/情绪派生与反馈权限

- **Type**: `rule`
- **Given**: 时间 tick、真实成功/失败、LLM 自述、人工校准和连续正负反馈。
- **When**: reducer 与 episode 状态机处理。
- **Then**: 只有真实行为/校准按权限满足需要；每次显著情绪变化可回溯 need/appraisal/evidence/version；越界和极端序列受下限、上限、变化率与冷却约束。
- **Pass Condition**: 权限矩阵、边界锁、 episode 起止/衰减和证据链接测试全过。
- **Evidence**: pytest 与状态转换样例。

### AC-4：确定性 appraisal 与独立语义评价故障安全

- **Type**: `rule`
- **Given**: 独立 LLM/VLM 评价的超时、连接失败、非法 JSON、越界、合法受限 JSON 和迟到响应。
- **When**: 请求评价并发布事件。
- **Then**: 失败回退规则并标 degraded；合法输出经 schema 校验；迟到结果不能覆盖更新的 `state_version`；任何输出不能包含底层 STEER 层号/系数。
- **Pass Condition**: 六类故障注入测试通过，关键首 token 不等待非必要独立评价。
- **Evidence**: 测试日志、事件和降级原因。

### AC-5：Qwen3.6-35B 视觉内部 tap 可复核

- **Type**: `rule`
- **Given**: 固定 35B 文本/视觉权重、预处理、同图两次运行和选定 ViT 内部块。
- **When**: 执行两次视觉编码与 tap。
- **Then**: manifest 含权重 SHA、引擎/补丁版本、层号、token 网格、池化、dtype/layout；内部 hidden 与 SVE/投影输出可区分；shape 一致。两次结果转为 float32、按相同 token 范围展平为 a/b；零向量直接失败；`cos=a·b/(‖a‖₂‖b‖₂)≥0.99999`，`NRMSE=‖a-b‖₂/max(‖a‖₂,1e-12)≤1e-3`（两阈值分别由 config `visual_cosine_min` / `visual_nrmse_max` 以 const 形式提供，**从 config 读取**，禁止在测试或实现里另抄一份）。固定 `--fixed-experts`、模型/视觉 SHA、分辨率、帧采样、层、token 范围和确定性 CUDA 开关；默认非固定专家路径另出非确定性报告，不借用该开关声称生产默认逐字可复现。
- **Pass Condition**: 真机 35B 探针通过；若只能取得 SVE/投影或主 LLM hidden，本项不得通过；若需更换运行时，必须重新进行人类裁决。
- **Evidence**: 命令日志、manifest、张量引用、相似度/RMSE 原始结果。

### AC-6：默认 shadow 的最终出站零改变

- **Type**: `rule`
- **Given**: 同一固定会话与请求，分别在基线、`observe`、默认 `shadow`、视觉有候选但未校准四种条件运行。
- **When**: 捕获最终发往主 LLM 的 messages、TTS 请求和 CX-S `steer` 字段。
- **Then**: shadow 只保存候选，实际 messages 与基线逐字段一致（不含时间戳/请求 ID 等传输元数据）、TTS 指令一致、`steer=null`、无有效 units；视觉证据不改变当前生成上下文。
- **Pass Condition**: 双仓契约/E2E 对三类出站 payload 做精确断言，而非只查 `units=0`。
- **Evidence**: 脱敏出站请求快照、差异 JSON、测试日志。

### AC-7：35B 真实动机→情绪→STEER 闭环

- **Type**: `rule`
- **Given**: Qwen3.6-35B-A3B、已标定方向、`candidate_execution_hash` 对应的有效 A10、agent 映射，以及高正效价、高负效价、中性三组固定 episode。
- **When**: 从 CX-O 发起真实聊天，经 JEV/规则策略、仲裁和 CX-S 编译；另做归零/TTL/state_version 过期与 A10 反例。
- **Then**: 合法 steer 在 decode 前绑定；至少一个效价或平静方向 `applied=true/units>0/degraded=false`；trace 可从 episode/need/appraisal/规则版本/state_version 重算到 intent 和最终 spec。高正、高负、中性三组产生不同且可解释的 intent，或各自记录明确 unavailable/拒绝原因，禁止三组都固定同一方向。归零/过期/证据失效的旧 intent decision version 不得执行；旧 binding、旧 request id 和旧 state_version 授权不得重放。重新仲裁后允许同一 intent_id lineage 以递增 `intent_version` 绑定当前 state_version；保持报告文件哈希不变但篡改实际 unit 的方向、层、系数、强度、write_weight 或其他执行载荷时，`candidate_execution_hash` 与 A10 认证记录不匹配并拒绝注入。
- **Pass Condition**: 真机因果对照、A10 覆盖反例和真实注入均通过；不能用小模型、mock 或主动拒绝的 intent 替代；prefill 首 token 不宣称受注入，也不要求本轮证明文本心理效果。
- **Evidence**: 三组状态与 intent 回放、请求/响应、ack、引擎日志、候选 spec/A10 对应表、篡改反例、trace 和模型指纹。

### AC-8：故障矩阵无半生效

- **Type**: `rule`
- **Given**: 冻结故障矩阵中的过期/冲突/超增益/未映射/模型不符/未标定/A10 失效/超时/STEER_ERR/聊天端点故障。
- **When**: 在生成前和流式开始后分别注入故障。
- **Then**: 每行符合矩阵；无部分 units、跨轮 sticky、stream 开始后的静默整轮重试；CX-S affect 故障时聊天仍以 null 进行；整体 CX-S 离线不被伪报为可经 CX-S 聊天。
- **Pass Condition**: 矩阵每行有自动测试或明确的真机故障演练，下一轮无残留。
- **Evidence**: 参数化测试、故障注入日志、下一轮审计。

### AC-9：UI、手动校准与撤回

- **Type**: `rule`
- **Given**: 真实状态 API 与各来源/降级标签。
- **When**: 用户切换 off/observe/shadow/enabled、分别开启 prompt/TTS/steer、归零、提交手动 need/情绪调整、合适/过强/不适反馈并撤回授权。
- **Then**: 页面断言对应 API 字段和来源标签；操作持久化并在刷新后可见；归零使下一轮自动 intent 失效；手动调整产生校准事件和前后值；撤回停止对应采集；无伪成功。
- **Pass Condition**: 组件/API/E2E 通过，s0402 证据落盘，tsc 无错误。
- **Evidence**: vitest/tsc/E2E/Mock gate、截图或轨迹。

### AC-10：双仓隐私删除与跨仓回执

- **Type**: `rule`
- **Given**: 每类授权默认值、一个跨两仓产生事件/缓存/张量引用/导出的 session 和 `deletion_id`。
- **When**: 撤回授权并删除，随后尝试用旧 trace/ref 读取。
- **Then**: 对端在线时 60s SLO 内两仓完成可定位在线数据删除；超时/宕机/部分失败返回 pending/failed 并持续重试，不宣称 deleted；旧 ref 在两仓均删除成功后不可读；在途请求不能在 tombstone 后重新写回；删除报告含 CX-S 与 CX-O 回执；删除后的回放为 redacted 且状态含新 deletion_epoch。受控临时目录无残留文件，崩溃残留由 TTL 清理。
- **Pass Condition**: 默认配置断言原始媒体不进入数据集、完整张量默认不落盘且临时文件受控；正常跨仓删除 E2E、对端失败/恢复重试和旧 ref 查询通过。对端不可达导致无法验证时只能标 `当前不可判定/阻塞`，不能用“已显示失败项”判通过。
- **Evidence**: 配置、删除状态机报告、两仓查询、失败/重试日志、旧 ref 读取结果和临时目录扫描。

### AC-11：三层契约、分阶段签名与授权合规

- **Type**: `rule`
- **Given**: schema、pyi、配置、mock、实现和 public 基线。
- **When**: T2a/T2b 执行各自契约门，各实现 Task 执行本地签名门，**T16 执行唯一最终全量门**。
- **Then**: T2 只要求 schema 合法、正反样例、pyi 可解析、mock 可导入和错误码完整；允许显式 `expected_missing_implementations`，不得此时要求运行模块签名通过。T4/T7/T9/T10 等完成后清除对应豁免；T13/T15 只检查各自模块，T16 不允许任何缺失。旧字段无删除/收紧/语义变更；public 变更仅在授权范围；基线只在授权后更新。`public/test_samples` 是否纳入 BASELINE 由 T2 清点并决定；若排除须记录理由和替代完整性校验，不得静默遗漏。
- **Pass Condition**: 三阶段检查均有日志；最终 CX-S `python tools/check_public_contracts.py` 与 CX-O 指定 autonomy/motivation/config 契约测试通过。
- **Evidence**: 各阶段日志、豁免清单清零记录、s0601/s0401 与基线 diff。

### AC-12：JEV 判定协议与 35B 输出有效性

- **Type**: `rule`
- **Given**: 固定 24 个动机/情绪判定问题（Choice/Noul/Score 各至少 4 个，其中图像问题合计至少 6 个）、相同状态与候选顺序。
- **When**: 在 Qwen3.6-35B 首版判定运行时执行。
- **Then**: 返回结构合法，概率转 float64 后求和的绝对误差 ≤1e-5（容差由 config `probability_sum_tolerance` 以 const 形式提供，**从 config 读取**）；Score 等级按列表顺序赋值 `0..K-1`，期望 `E=Σ(k·p_k)`（float64 计算并保留 6 位小数）；Noul 的 yes 概率显式返回。记录候选数、温度、模型 revision、prompt 版本和耗时；不输出自由文本作为决策结果；图像问题确实使用同一视觉 handle。
- **Pass Condition**: **文本 15 问必须全部成功**；**图像 9 问只有在 T10a 视觉校准 `calibration_passed=true` 后才要求全部成功**。未校准时图像题按 6 skip + 3 文本替代处理，登记为未闭合，禁止用文本答案填补成 24/24。本 AC **不**以判断准确率为通过条件，质量由 AC-13 报告。
- **Evidence**: 请求/响应 JSON、概率校验、35B 模型指纹、视觉调用计数；T10a 校准 manifest 与 `calibration_passed` 结论。
- **前置依赖**: 图像子项依赖 T10a（视觉校准）；T10a 未达标时 AC-12 仅文本子项可闭合，整体保持未闭合。
- **2026-12-12 实测备注**: T10a 首次校准（20 图/14 场景/训练9留出5）未达标——G3 样本量 14<30、G4 ECE 0.4171>0.1、留出集 arousal ρ=0.2887、novelty ρ=−0.25、valence agreement=0.0。故当前图像子项为 `当前不可判定`，视觉证据 `fusion_delta=0`。

### AC-13：评价与注入效果报告质量

- **Type**: `rubric`
- **Dimension**: 零样本/JEV/视觉/注入效果证据的真实性与完整性。
- **Scale**: 1-5。
- **Anchors**: 1 = 只有“更像人”的自述或把概率当准确率；3 = 有固定场景与 A/B，但样本、标注、校准或副作用披露不全；4 = 至少 30 个固定场景、每场景 3 次重复，明确来源与是否人工标注，含候选顺序轮换、失败分类、原始逐场景结果、任务质量/延迟/副作用和未测项；无人工标注时只报告一致性与人工修正，不报告“准确率”；5 = 在 4 的基础上具备独立留出集、置信区间、概率校准和视觉/状态消融。
- **Pass Threshold**: >=4。
- **Evidence**: 评估报告、原始 JSONL、场景版本和复现命令。无标注数据时只报告基线与人工修正，不声称准确率。

### AC-14：decode 前调度与一次视觉编码

- **Type**: `rule`
- **Given**: 35B、固定多模态请求、最多 8 个候选和 t0～t5 时间线探针。
- **When**: 先执行 **20 轮全部有效正常请求**；另执行固定的 4 轮强制判定超时、2 轮判定视觉分支失败但主视觉正常、2 轮主视觉失败（GEN 前）、4 轮长 prefill、5 轮取消后迟到结果、2 个 A/B agent 交错和连续两个工具 generation_round（首版若为单活动锁则验证排队与无串扰）。
- **Then**: 每个多模态请求 `vision_encode_calls=1`，主分支与判定分支引用同一 `vision_handle/content_sha256`；所有 applied 均有引擎时间戳 `t4<t5`；超时在 `t2+100ms` 取消并恒等释放 t5；迟到/取消结果不能绑定后续；记录实际 stream 并行/串行。对“首 token 已采样但首次 decode 前”和“首 token 已对外可见”分别注入 t4 失败：前者只有在 token 未出受控缓冲且废弃/清理成功时才可 null 重启，后者不得整轮重试且客户端可见字节、审计和流错误一致。
- **Pass Condition**: 正常样本 20 轮中至少 19 轮在 decode 前得到有效判定，且唯一允许的失败是可复现的判定超时；重复视觉编码、decode 后换方向、迟到绑定、主状态污染均为 0，出现任一项则总体失败，不能占用“允许的 1 次”。强制故障轮全部符合矩阵且不计入 19/20 分母；主视觉失败不得返回“主模型已看图”的 200 文本成功，判定分支失败则必须保留主图消费并明确 `steer=null`。
- **Evidence**: 分组原始时间线、失败分类、TTFT/join/bind 分布、主状态哈希、排队记录和每轮 ack。

### AC-15：产品入口与 provider 实际透传

- **Type**: `rule`
- **Given**: HTTP 非流式/流式、WS、语音、ACP、自主循环和工具后续生成轮。
- **When**: 各入口在 shadow 与 enabled 下执行一次，并捕获实际 provider HTTP 请求体。
- **Then**: CX-S provider 的每次生成（含工具后续轮）都有合法顶层 `steer` 或 null；非 CX-S provider 不收到该字段且显示 unsupported；shadow 的最终 messages/TTS 也符合 AC-6；后台摘要不在范围内且无注入。
- **Pass Condition**: **契约层不允许 blocked**：入口 census 中每个纳入项——HTTP 非流式/流式、各 WS action、语音及二次生成、ACP、自主、流式/非流式工具轮、AnythingLLM 两类聊天与 OpenAI 兼容路径、直播回复——都必须有 provider mock/抓包测试，断言实际 HTTP 请求体。真机层将 HTTP、WS 主聊天、工具后续轮、AnythingLLM 与直播至少各一条主路径列为 required；语音/ACP/自主及其余真机依赖不可用时只能登记 `当前不可判定`，不影响契约测试通过，但 AC-15 总体验收保持未闭合，只有人类批准延期/取消才能移除。排除项必须有 census 证据，不得把用户可见对话自行列为后台任务。
- **Evidence**: provider mock/抓包日志、WS/语音/ACP/自主测试或真实环境 blocked 证据、工具两轮请求记录。

### AC-16：策略性能、Qwen4 与运行时扩展边界

- **Type**: `rule`
- **Given**: 固定本地策略基准、Qwen4 配置和 vLLM 接口审查。
- **When**: 测量 NFR-2，启动 Qwen4 能力查询/chat，并检查 DecisionRuntime 接口。
- **Then**: 按 NFR-2 固定负载重复 3 轮，每轮 P95 ≤20ms；Qwen4 明确返回不支持且不加载 q36 方向；接口包含 `prepare/join/bind/cancel/capabilities`，vLLM 状态为 planned/unsupported，未声称已实现。
- **Pass Condition**: 三轮性能原始数据、Qwen4 测试和接口契约测试通过。
- **Evidence**: benchmark JSON、Qwen4 响应、pyi/能力清单。

### AC-17：数据集导出—删除感知回放闭环

- **Type**: `rule`
- **Given**: 含 JEV 输出、人工修正、intent/ack 的固定会话和导出包。
- **When**: 导出、schema/隐私扫描、离线回放，再删除其中一个 episode 并重放。
- **Then**: 未删除数据回放状态哈希一致且无网络调用；导出可关联人工修正与模型版本；删除后导出/回放明确标记 redacted，不恢复已删原文或张量。
- **Pass Condition**: 导出—回放—删除—再回放全链通过。
- **Evidence**: 导出清单、扫描报告、两次哈希与 redacted 报告。

### AC-18：合格视觉证据的有界融合确实生效

- **Type**: `rule`
- **Given**: 两条内容不同的视觉证据，一条具有服务端签名/校准注册表签发的 `calibration_passed=true`、评估版本和未过期时间，另一条自封合格或已过期，以及第三类“视觉证据缺失”；用户开启 `visual_influence`，其余状态相同。
- **When**: CX-O 评价器融合证据并执行一次 episode 更新，随后归零。
- **Then**: 合格证据只在配置权重内改变 appraisal 置信度/目标相关性，单权重≤0.20、总权重≤0.30、半衰期≤30s，且不直接生成系数；自封/过期/无签名证据被拒绝并保持 shadow；归零后视觉影响立即失效。
- **Pass Condition**: 权重上下界、TTL、签名/注册表校验和归零测试通过。缺失证据必须保持 `visual_status=missing/unknown`、融合增量为 0，并记录缺失原因；不得生成“视觉判定为中性”的事件或置信度，且必须与“有证据且评价为中性”可区分。不要求视觉分类本身准确。
- **Evidence**: 融合前后 episode、权重计算、拒绝原因、审计和测试日志。

## 需求追踪矩阵（实施时维护到 Task/TR 级）

| 需求 | 主 Task | 主要 AC |
|---|---|---|
| FR-1/14 事件与回放 | T3、T14 | AC-1、AC-17 |
| FR-2/3/4 状态与情绪 | T5、T6 | AC-2、AC-3 |
| FR-5 JEV/零样本 | T6、T9 | AC-4、AC-12 |
| FR-6/7 视觉与有界融合 | T1、T8、T10 | AC-5、AC-6、AC-14、AC-18 |
| FR-8/9 方向/A10/ID | T2、T4、T7 | AC-7、AC-8、AC-11 |
| FR-10 调度 | T9、T10 | AC-7、AC-14 |
| FR-11 入口/provider | T8、T11、T12 | AC-15 |
| FR-12 UI/校准 | T13 | AC-9 |
| FR-13 隐私删除 | T3、T10、T13、T15 | AC-10 |
| FR-15 能力/Qwen4 | T7、T16 | AC-16 |
| NFR-2 性能 | T8、T16 | AC-16 |
| 全部质量与交付 | T15、T16 | AC-13、AC-17 及全部 |

## Open Questions / 硬前置

- **35B 真机资源和内部 tap**：T1 必须先验证。若 35B 无法加载或内部层不可导出，对应任务为 blocked；人类需决定提供资源、接受更大引擎改造或调整目标，禁止用小模型/SVE 静默替代。
- **视觉权重确切制品**：记录 mmproj 或原生视觉分片的 URL、许可证、大小、SHA256；当前未包含。
- **需要目录最终默认值**：T2 给出完整表；不得改变旧四维语义，否则重新请示。
- **训练数据**：当前无已标注动机数据，本轮不承诺准确率或训练后效果。

## Handoff State

- **工程过程**：完成两仓现状核查、4 轮需求澄清、3 方案比较、开源 JEV 选型、GN-004 R1 审查及本版针对性修订。
- **交接状态**：GN-004 R5=警示放行、无 SOFT_BLOCK；R5-F1～F5 已写入 T0/T2a/T2b/T9/T11，等待人类 Spec 批准；实现未开始，public 未修改。
- **最终结果**：仅有规划与调研证据；无 35B 真机、视觉 tap、测试或实现完成结论。批准仅覆盖开始 T0/T1/T2a，不等于 public 契约冻结或头型冻结。
