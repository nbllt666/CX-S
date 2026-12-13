# 类人动机与情绪方向引擎（双仓 v2）- 实施计划

> 人类批准 Spec 后才进入 Implement。Task 标题不写状态，状态只放 `Status` 字段；完成必须有 `Completion Evidence`。
> 首版真机硬目标为 Qwen3.6-35B-A3B；小模型只允许用于快速单元测试，不能替代 35B 验收。
> 测试顺序：核心单测 → 关键路径 HTTP/E2E → UI 按 s0402 单测/E2E/Mock 回归。

## 1. 冻结契约最低矩阵

| 边界 | CX-S | CX-O |
|---|---|---|
| 事件/ID | `trace_id`、字符串会话 ID、`cx_agent_id`、`steer_request_id`、删除回执 | `motivation_event.schema.json`、`event_seq/watermark/tombstone/deletion_epoch` |
| 状态/情绪 | 接收 state_version/episode 的元数据 | needs、motivations 旧四字段、focus、affect episode、校准 |
| JEV | `jev_decision_request/result.schema.json`、Choice/Score/Noul、概率与模型版本 | 问题模板、候选、评价事件与人工标签 |
| 视觉 | `vision_handle`、`visual_latent_manifest`、`visual_evidence`、张量引用、删除 | 只保存小证据与 ref，不复制大张量 |
| 方向 | `direction_intent`、A10 报告绑定、`steer_ack`、agent 映射 | 最终仲裁、模式、归零、过期与反馈 |
| 调度 | `DecisionRuntime.prepare/join/bind/cancel/capabilities`、join 预算、时间线 | 不直接控制 CUDA；接收 ready/degraded 状态 |
| 隐私 | 缓存/张量/研究导出 TTL、删除 API 与回执 | 授权矩阵、事件/episode 删除、跨仓 deletion 聚合 |
| 配置/错误 | affect/decision/vision 配置；模型不兼容、超时、A10、agent 未映射、删除失败 | 事件冲突、评价失败、状态损坏、CX-S 不可用、隐私拒绝 |

**ID 规范**：`cxo_agent_id/session_id/turn_id/episode_id/intent_id/trace_id/deletion_id/binding_id` 为非空字符串；`generation_round` 为同一 turn 内从 1 递增的整数；`cx_agent_id` 为显式映射的 CX-S 正整数；`steer_request_id` **只由 CX-S 预检服务分配**（启动 epoch+单调计数器，重启不得与未过期审计 ID 冲突），CX-O 通过申请取得。统一绑定键为 `(cxo_agent_id,session_id,turn_id,generation_round,steer_request_id,state_version,intent_id,engine_slot)` + `binding_id`。禁止把 CX-O `"default"` 静默映射为 1。

**授权边界**：仅新增文件、向现有对象增加可选属性/默认值、新增接口方法/错误码，以及授权范围内的 CHANGELOG/索引/BASELINE。不得修改既有字段描述、旧四维语义、默认行为或错误码含义；任何此类变化逐项重新请示。写入前执行 s0601 + s0401；T2 契约冻结为 `[V]` 节点，GN-004 与人类裁决均不可由前者替代。

## 2. 文件所有权与依赖

| 工作域 | 主要文件/目录 | 约束 |
|---|---|---|
| CX-S 纯逻辑 | `cx_steer/affect.py`、相关测试 | 不依赖 cx_serve/cx_calib |
| CX-S 应用/传输 | `cx_serve/affect.py`、`cx_serve/decision_runtime.py`、`cx_serve/visual_latent.py`、`cx_serve/app.py`、`cx_serve/engine/*` | app/config/line_protocol 由主线程串行合并 |
| CX-S q36 | `vendor/strata/engine/src/qwen35/q36_engine.cu`、必要 steer/vision 文件、`engine_patch/` | 独立编译开关与补丁清单；不复制无许可证项目代码 |
| CX-O 动机 | `server/autonomy/core/affect/`、`core/motivation/state.py`、`models.py`、`manager.py` | 保持旧四字段与 focus |
| CX-O 传输/入口 | `server/core/llm/client.py`、`core/chat/stream.py`、chat/WS/audio/ACP/autonomy 适配 | 共享 client/stream/main 由主线程修改 |
| CX-O API/UI | `server/api/routers/motivation.py`、`APP-Frontend/.../AutonomyPage.tsx`、api clients/types/i18n | 不新增管理后台；共享 types 主线程合并 |
| 研究/导出 | 两仓 tools 或 `scripts/` 的独立导出/回放模块 | 不在在线启动路径训练 |

```text
T0（含入口 census）→ T1（两种头实测）→ HUMAN-HEAD-FREEZE [V]
 └→ T2a 核心契约 [V] ─┬→ T3 [P1] → T5（appraisal reducer）→ T6
                      └→ T4 [P1] → T7（执行 hash/A10/request id）
T1 + T2a → T2b 视觉/引擎协议 → T9（头冻结后）→ T10
T5 + T6 + T7 → T8（仲裁/策略）
T6 + T8 + T9 + T10 → T11（全入口 provider 闭环）
T10 + T11 → T12 → T13a；T3 + T7 + T10 + T13a → T15；T13a + T15 → T13b（2026-12-13 拆分登记）
T6/T8/T10/T11 → T14；T0～T15 → T16（唯一最终全量签名门与 Review）
```

- T3/T4 为 `[P1]`，单批最多 2 个隔离 subagent；T9/T10 修改同一 q36 引擎，**必须串行**，不得并行。
- T12 依赖完整 T11；只有 T11 内部的 provider/client 基础与 census 中互不重叠的入口适配器可拆 `[P2]` 子任务，且不得同时修改 `stream.py/client.py/main.py/models.py/api/types.ts`。
- **并行上限（用户显式授权覆盖）**：2026-12-12 项目唯一开发者在会话中明确授权“无视 subagent 并发与存在上限，框架上限 5 不可突破”。故本节原 `≤2/批、全局≤3` 在本 change-id 执行期内提升为**单批最多 5、全局最多 5**；仍保留“文件所有权不重叠、真机串行（T9/T10）、失败局部回退”三项硬约束。框架上限 5 不可突破；若某分支触及 `public/`、q36 内核或共享入口，仍按原规则串行合并。授权记录与回退点：本行 + `current-note.md` 同日条目 + ASK-MOTIVATION-V2-09。
- 每个分支使用冻结契约和明确所有权。失败仅回退该分支到最近测试通过点。
- 真机实验前保存二进制、配置、方向目录、权重 SHA 和日志；q36 修改失败回退最近可用二进制与配置，禁止整仓覆盖。

---

## Task 0: 变更追踪、选型证据与回退清单

- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 维护 CX-S `.trae/documents/20261212_模块0_类JEV选型与动机v2方案.md`，另建/更新实施变更文档，记录 R1～R4 问题处理、ASK-01～08、开源来源与许可证。
  - CX-O 建立同 change-id 第二落点；列出两仓目标文件、原始 SHA256/备份和回退步骤。
  - 将当前 spec/tasks/checklist、GN-004 结论和未闭合请示写入 CX-S `current-note.md`，不预写“复审通过”。
  - 建立只读**入口 census**：逐项列出 HTTP/WS action/语音二次生成/ACP/自主/流式与非流式工具轮/AnythingLLM 三路径/直播回复/memory-chat/Dream/摘要等调用点、是否用户可见角色对话、纳入/排除、理由、工具轮和 provider 测试 ID。按 ASK-08，所有用户可见角色对话均纳入；排除仅限非用户角色生成。
- **Acceptance Criteria Addressed**: AC-11、AC-15
- **Test Requirements**:
  - `rule` TR-0.1: 两仓锚点含 frontmatter、四章、三段交接、关联文件、真实 ID/来源与回退清单；链接有效。
  - `rule` TR-0.2: current-note 的七字段包含做到哪了/为什么/未闭合项/接续入口/请示追踪/审查状态，且与实际状态一致。
  - `rule` TR-0.3: census 覆盖路由、WS 新旧 type/action、直接 `stream_chat`、语音二次生成、ACP、自主、工具轮、AnythingLLM、直播、meeting、DreamTalk 及其他角色生成；每行含可达条件、纳入/排除证据、generation round、工具轮、provider 测试 ID 和真机状态。每个纳入项后续必须有实际请求体测试，排除项必须证明非用户可见角色生成。
- **Completion Evidence**:
  - TR-0.1/0.2：CX-S 选型文档、CX-O `20261212_模块0_动机v2双仓同步.md` 与两仓 current-note 活跃章节均存在；2026-12-12 已同步 R5 状态。
  - TR-0.3：`.trae/documents/20261212_模块0_动机v2入口普查.md` 覆盖 E01～E34、PROV-E01～E34、排除证据要求与复核方法；使用 CX-O py311 实际加载 router，确认 `/api/ws/chat` 等路由注册。
  - 回退基线：`.trae/documents/motivation_v2_file_baseline_20261212.json` 记录 342 个文件 SHA256；CX-S 非 git 仓，禁止整仓覆盖。失败 search agent 的无效结果已在普查文档登记并弃用。

## Task 1: Qwen3.6-35B 资源、视觉与判定分支可行性探针

- **Status**: `blocked`（探针中断后已完成证据核对；10 项中 4 项 available、1 项能力级 available、1 项 blocked、4 项当前不可判定，详见 `.trae/documents/20261212_模块0_动机v2_T1探针.md` 与 `data/reports/motivation_v2/t1_status.json`）
- **Priority**: high
- **Depends On**: T0
- **Description**:
  - 固定 Qwen3.6-35B 主模型和视觉制品来源、revision、许可证、大小、SHA256；记录双 20GB GPU + 128GB RAM 的实际加载方式。T1 的 subagent_type 在启动前唯一确定并回填，不得留“或主线程”。
  - 验证主模型现有 GGUF/Strata 路径与视觉编码；定位 ViT 内部块、视觉 embeddings 复用点、候选评分 readout 点及独立分支 KV/stream 可行性。
  - 测量 35B 加载、RAM/VRAM、单次视觉编码、prefill、候选判定和 decode 前 join 的基线；形成最小技术验证，不实现完整产品。
  - **两种头同场对比**：①冻结主干 choice-token/logprob；②JevAny 式候选表示 + Pointer/Score 头（可使用随机/初始化头做结构与资源探针，明确无准确率意义）。记录实现面、权重加载、候选数、显存、耗时、是否需额外训练及与 STEER 补丁冲突。
  - 验证只读视觉 embeddings 共享、判定分支私有 GDN/conv/KV、主状态前后哈希、单活动生成锁和 t0～t5 时间戳埋点可行性；确认 prefill 与判定同时派发的实际串行/并行关系。
  - 实测首 token 采样、引擎 `T` 行、CX-S 转发、t4/t5/t6 的顺序与缓冲边界，验证“首 token 已采样但首次 decode 前”取消/废弃和“已对客户端可见”禁止重试两条路径的可行性。
  - 验证 CX-S OpenAI content parts→`GENI/BGENI` 或等价图片协议的最小主链路；若图片只能进判定 evidence API，必须在报告中明确 `main_model_consumed_image=false` 并回到人类确认产品口径。
- **Acceptance Criteria Addressed**: AC-5、AC-14、AC-16
- **Test Requirements**:
  - `rule` TR-1.1: 真机报告明确 35B 是否可加载、视觉是否可用、内部 tap 层、分支是否污染主 KV、额外资源与基线延迟；附命令和原始日志。
  - `rule` TR-1.2: 若 35B 资源不足或内部层不可得，状态置 `blocked`，记录 `Blocked By/Unblock Condition` 并上报人类；禁止用小模型或 SVE/投影替代。
- **Notes**: 下载权重或构建依赖属于本任务前置操作；实际安装前检查磁盘与来源。
- **T1 纠错记录（2026-12-12，依据 `.trae/documents/20261212_模块0_动机v2_T1缺口分析.md`）**：
  1. 日志 `STEER_OK 9002` 晚于 `DONE` **不是引擎必须晚绑定**的证据：该 STEER 由探针脚本故意排在 GEN 之后发送（`build/motivation_v2/q36_timing_probe.py` 注释明确“must not be presented as a t4 bind”）。现有引擎在 GEN 前绑定可用（`STEER_OK 9001` 早 0.16ms）。
  2. GENI 与 STEER 在代码层**不互斥**；当次 GENI 运行未发送 STEER、也未带 `--steer-vectors`，日志不存在 `STEER_ERR`。真正互斥的是 MTP verify 窗口与批量 `G>1`。故 T9 的引擎改造理由修正为：`GEN` 行无 `request_id`、`SteerRun` 全局单例、缺 per-request bind ack 时间契约，共 7 项差距；**不是**“GENI×STEER 互斥”。
  3. 现有 `Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`（35B 规模、动态 4bit）满足 Spec 的“当前兼容 GGUF”口径；BF16 原生权重仅 60.32%，属可选精度升级，需人类确认是否续传。`calib_qwen36` 不可直接复用到 BF16（p̄/σ/‖h‖ 权重相关），且其 `compat.json` 双哈希不一致，列为未闭合项。
  4. 内部 ViT tap 由 HF `Qwen3_5MoeVisionModel` + forward_hook 导出（`build/motivation_v2/vision_internal_probe.py`），**不是 C++ own 塔能力**；引擎侧 block 级 tap 属 T10 新增工作。
  5. `STEER` 与“同请求带图”从未实测，是 T10 首要风险；`--mtp 2` 时 steer 注入恒为 0（现有 wsl 档已设 `--mtp 0`）。

## Task 2a: 核心三层契约、错误矩阵、Mock 与冻结 [V]

- **Status**: `completed`
- **Completion Evidence（2026-12-12，契约冻结生效批）**:
  - 冻结：`contracts/FREEZE_PACKAGE.md` §6 人类签字栏"批准冻结"生效；§1 的 65 个文件 sha256 三方一致（`verify_freeze_package.py --check` 差异 0），快照全集 99 = 65 + 34 排除项；冻结后语义变更须走 s0601。
  - 收敛：A~G 七步退出码全 0；`contracts/run_all_contracts.py` overall=PASS 8/8 步（含 pytest_contract_drafts 50）。
  - 落盘：CX-S 38 + CX-O 38 个 public 文件，`public/BASELINE.json` 17→23；证据 `.trae/documents/20261212_模块0_动机v2_CX-S_public落盘.md`、`20261212_模块0_动机v2_CX-O_public落盘.md`。
  - 契约自检（本轮回归实测）：CX-S `python tools/check_public_contracts.py` **PASS（23 文件基线）**；CX-O `tests/test_autonomy_contracts.py` + `test_autonomy_motivation.py` + `test_config.py` **144 passed**。
  - 审查：契约预审 `c2d9942f` 阻断 → R6 `6aa364c8` 警示放行 → R7 `ee36bbb7` 警示放行（无 SOFT_BLOCK）；**R7 之后未再发起完整复审**，属主线程义务。
- **Priority**: high
- **Depends On**: T0
- **Description**:
  - 按矩阵完成核心 schema/pyi/config/错误码/样例；冻结事件 `seq/watermark=2000ms/max_buffer=1000`、视觉容差、默认 TTL、ID、generation_round、A10 执行制品 hash、join=100ms、概率容差和模式矩阵。
  - 冻结 CX-S 唯一 request id 分配/握手、九字段 binding 上下文（含 intent_version）、每 generation_round 新申请、工具结果新 state_version，以及“同 intent_id lineage/execution hash 可复用但必须递增 intent_version 并新 binding”的规则和正反向测试。
  - 冻结新旧兼容矩阵：新 affect 路径只认 CX-S 签发 ID 且无 agent 映射拒绝/null；旧 direct `/v1/chat/completions` 保留 request_id 覆盖和默认 agent 行为，除非人类另批收紧；旧 ID 不能兑换新 binding。
  - 清点 `/api/ws/chat`（含聊天，纳入）、meeting、DreamTalk 用户插话、旧 type WS 与视频关键帧/clip 摘要边界；冻结删除 60s 起止和 P95 nearest-rank。
  - 冻结 execution canonicalization：实际线路 JSON 超集、键/unit 顺序、UTF-8、float32、-0/NaN/null、omega/tau 全表、方向向量哈希和排除字段；不得直接哈希内存 dataclass。
  - 明确 CX-O `autonomy_config.schema.json`、`server/autonomy/config.py`、`server/config.py::AutonomySection` 与 settings/unified 种子契约的同步范围；空的全局 error_codes 不假装已补全，另建本域错误码契约并登记后续。
  - 冻结 NFR-2 基准包、视觉公式/确定性开关、t0～t5、请求上下文五元组、单活动锁/排队、受控临时目录和删除状态机；清点 `public/test_samples` 是否纳入 BASELINE。
  - Mock 覆盖 JEV 概率、超时、非法输出、视觉 handle/shadow、intent、A10、STEER、CX-S unavailable、删除部分失败。
  - 先在 spec 目录完成草案，GN-004 审查和人类 `[V]` 批准后才落两仓 public 并更新基线。
- **Acceptance Criteria Addressed**: AC-1、AC-2、AC-4、AC-8、AC-10、AC-11、AC-12、AC-16
- **Test Requirements**:
  - `rule` TR-2.1: 所有 JSON Schema 可解析，正反样例通过；pyi 可解析；mock 可导入；错误码均有 HTTP/异常/重试语义。
  - `rule` TR-2.2: 本阶段使用 `--contract-phase` 或显式 expected-missing 清单验证“实现尚未存在”是允许项；不得运行全量签名检查并伪称通过。
  - `rule` TR-2.3: 旧 autonomy_state/action/config 合法样本和旧客户端模型测试通过；新字段可选，默认 off/observe/shadow 与出站矩阵一致。
  - `rule` TR-2.4: 人类对契约冻结的明确选择与 GN-004 结论均落盘；缺任一不得写 public。
- **Notes**: 冻结后破坏性变更走 s0601 和新的人类裁决；HUMAN-HEAD-FREEZE 是独立 `[V]`，不能由 T2a 替代。

## Task 2b: 视觉/DecisionRuntime/引擎协议 contract-v2

- **Status**: `in_progress`
- **Completion Evidence（2026-12-12，部分闭合；协议仍为 draft-v2，未落 public）**:
  - 已闭合真机事实 F1–F5：`.trae/documents/20261212_模块0_动机v2_T2b真机事实.md`、`data/reports/motivation_v2/t2b_runtime_facts.json`（CPU 编码 240 行 1.75–1.9 s / 1024 行 13.4–13.7 s；进程启动 14.6–16.3 s；同请求 `GENI + STEER` 不互斥且 `applied=true/units=2`，但**请求级 bind ack 仍不存在**；每图固定 1 个 `image_pad` 须按 n_rows 展开；重发同一请求不复用前缀）。
  - 未闭合：U1（请求级 bind ack，依赖 T9a 引擎原语）、U3、U5、U8、U9、U10；视觉/引擎协议 line-protocol 扩展未落 public。
  - **F-13 复核（2026-12-13，GN-004 阶段审查 `ec42137d`）**：U1/U3/U5/U8/U9/U10 在**连续两个检查点**（R7 契约审查 `ee36bbb7`、本轮阶段审查）均标「当前不可判定」——① U1 GPU 编码器未构建未测（仅 CPU ELF）；③ U3 归一化与 vendor 未逐字节对拍（`content_sha256` 只本仓自洽）；⑤ U5 图数 4 / image token 1024 仍是草案容量值；⑧ U8 `t1` 仅 `pp_proxy` 代理、请求级 bind ack 不存在（**由 T9a 承接**）；⑨ U9 120 s 级长生成等价未测；⑩ U10 编码/生成并发卡死未复现未证伪。按 rules-5 §2.4 **需 L3 升级**（或由 T9a 落地后重判），不得继续沉默搁置。
- **Priority**: high
- **Depends On**: T1、T2a
- **Description**:
  - 根据 T1 真机结果冻结视觉 handle、原图→预处理→ViT→SVE/GENI、内部 tap、t0～t6 引擎事件、decode 前控制通道、首 token 扣留/废弃或“已可见即流开始”协议、主/判定视觉故障分类和行协议扩展。
  - 若仅新增可选字段/方法，按 MINOR 兼容补充；若改变 T2a 已冻结核心语义或既有 STEER 行为，重新走 s0601 与人类裁决。
- **Acceptance Criteria Addressed**: AC-5、AC-11、AC-14、AC-15
- **Test Requirements**:
  - `rule` TR-2b.1: 协议样例覆盖主视觉失败、判定视觉失败、图片仅 evidence、t4/t5 时间戳、generation_round 和拒绝/取消；pyi 可解析、Mock 可导入。
  - `rule` TR-2b.2: 人类授权与 s0601 记录完整；未获批准不得修改既有 public 字段语义。

## Task 3: CX-O 事件存储、顺序、幂等与 tombstone [P1]

- **Status**: `completed`
- **Completion Evidence（2026-12-12）**:
  - 实现：`CX-O-SERVER/server/autonomy/core/affect/events.py`（事件信封、`(cxo_agent_id,session_id,seq)`、event_id 唯一、水印/缺口/迟到、tombstone/deletion_epoch、redacted 回放、唯一 `record_event` 入口）+ `state_store.py`（原子 checkpoint 与重启恢复）。
  - 测试：`tests/test_affect_event_store.py` **19 passed**；`tests/test_affect_channels.py` 的 seq/state_version 推进、重复 event_id 不重复计数通过；全量批内亦通过。
  - 说明：存储后端按 T2a 冻结口径实现（单 SQLite），未在执行中换后端。
- **Priority**: high
- **Depends On**: T2a
- **Description**:
  - 实现事件信封、`(cxo_agent_id,session_id,seq)`、event_id 唯一约束、水印/缺口/迟到处理、原子 checkpoint 和重启恢复。
  - 实现证据引用、deletion tombstone、deletion_epoch、redacted 回放；提供唯一 `record_event` 入口。
- **Acceptance Criteria Addressed**: AC-1、AC-10、AC-17
- **Test Requirements**:
  - `rule` TR-3.1: 重复、同 seq 冲突、缺口、迟到、同 ts、水印边界和重启用例符合 AC-1。
  - `rule` TR-3.2: 固定事件流两次回放哈希一致且零网络；删除后回放为 redacted 并改变 epoch。
- **Notes**: 存储使用现有依赖；JSONL+SQLite 或单 SQLite 的最终选择在 T2 固定，不能执行中随意换。

## Task 4: CX-S 情绪→方向映射与 A10 绑定纯逻辑 [P1]

- **Status**: `completed`
- **Completion Evidence（2026-12-12）**:
  - 实现：`cx_steer/affect.py`（稀疏可配置映射、置信度/需要门控、正反互斥、变化率、TTL、总增益、人工偏置、unavailable 原因；canonical 执行制品与 `candidate_execution_hash`，排除传输 request_id）。
  - 测试：`tests/test_cx_steer_affect.py` **33 passed**（V01–V22：未注册/未标定方向、极性冲突、总增益、限速、过期、canonical hash 与 q36/q4 金标准复现、α/层/g/write_weight 篡改被拒、A10 覆盖失配丢候选、Qwen4 unsupported）；不 import `cx_serve`/`cx_calib`；同输入与版本可复算哈希。
  - 契约：`public/interface_stub/` 无本纯逻辑独立 stub（由 `cx_steer/types.pyi` 承接），`check_public_contracts.py` PASS。
- **Priority**: high
- **Depends On**: T2a
- **Description**:
  - 实现稀疏可配置映射、置信度/需要门控、正反互斥、变化率、TTL、总增益、人工偏置和 unavailable 原因。
  - 对每个有限候选生成完整**执行制品**：canonical STEER payload（全部 units、方向 ID/向量哈希、层/槽、α/g/p_bar/inv_sigma/clamp/write_weight/role/pair/flags、ε/κ、omega/tau）及模型/方向/标定/探针版本；排除传输 request_id 后计算 `candidate_execution_hash`。A10 报告必须绑定该 hash，而不是只绑外层 `SteeringSpec`、方向集或报告文件。任何实际执行字段变化都产生新 hash 和新 A10 要求；不执行 HTTP。
- **Acceptance Criteria Addressed**: AC-3、AC-7、AC-8
- **Test Requirements**:
  - `rule` TR-4.1: 固定输入确定性输出；阈值、互斥、过期、限速、总增益、未标定方向和 A10 执行 hash 失效测试通过；报告文件不变但 unit 方向/层/系数/强度/write_weight/omega/tau 被篡改时不得复用。
  - `rule` TR-4.2: 不 import cx_serve/cx_calib；同输入与版本输出可复算哈希。

## Task 5: CX-O 动机/情绪 reducer、v1 迁移与 episode

- **Status**: `in_progress`
- **Completion Evidence（2026-12-12，代码与单测闭合；质量 rubric 未评分）**:
  - 实现：`server/autonomy/core/affect/reducer.py`（needs 目录、衰减/上下限/冷却、appraisal_event reducer）、`episode.py`（episode 起止与证据链）、`visual_fusion.py`（有界晚融合：single ≤0.20 / total ≤0.30 / half_life ≤30 s、签名与注册校验、归零禁用、缺失保持 unknown）。
  - 测试：`tests/test_affect_reducer.py` **39 passed**（36 组向量 + 目录完备/纯度确定性/state_store 原子写回滚；含迁移、损坏 JSON 不覆盖、旧四字段不变、state_version 单调、长序列与归零）；视觉融合界（0.20/0.30/30 s）、自封拒绝与归零禁用由 `tests/test_affect_calibration.py` **45 passed** 覆盖（见 T10a）。
  - 未闭合：① TR-5.3 可解释性 rubric（1–5，阈值 ≥4）**未做独立评分**；② `appraisalCreatedPayload` 仍缺 `control`/`target_relevance` 字段（`contracts/design/t5_reducer.md` §4 D-7 记为"T6 口径已定、载体待补"），AC-3 证据链不完整；③ 真机（35B/真实交互）episode 样本未采集。
- **Priority**: high
- **Depends On**: T3
- **Description**:
  - 实现 needs 目录、时间/真实行为/校准权限、比例衰减、上下限、冷却与防饱和；保留旧四字段和 focus。
  - 实现 appraisal→episode、证据链、状态版本和 manager/engine 读取适配；提供通用 `appraisal_event` reducer，使 T6 的独立语义/JEV 评价和 T8 的合格视觉融合都只是该事件的生产者，不形成 T5↔T6 循环。
  - 实现合格视觉证据的有界晚融合：服务端校准注册表/签名、评估版本与有效期、单证据≤0.20、总权重≤0.30、半衰期≤30s、过期丢弃和归零禁用；只改 appraisal 置信度/目标相关性。
- **Acceptance Criteria Addressed**: AC-2、AC-3、AC-18
- **Test Requirements**:
  - `rule` TR-5.1: 迁移、损坏 JSON 不覆盖、旧 API 四字段不变、原子写和状态版本单调测试通过。
  - `rule` TR-5.2: 自述不能满足需要；真实成功/失败和校准权限矩阵、长序列防锁死、episode 起止/衰减/证据测试通过。
  - `rule` TR-5.4: AC-18 的视觉签名/注册、权重上下界、TTL、缺失保持 unknown（零融合增量且不伪造中性评价）、自封拒绝和归零测试通过。
  - `rubric` TR-5.3: 可解释性；1-5；1=裸数值，3=有原因但链不全，5=每次显著变化含事件/规则/前后值/置信度；阈值≥4；证据为样例与测试。

## Task 6: 零样本 appraisal、JEV 问题构造与校准

- **Status**: `in_progress`
- **Completion Evidence（2026-12-12，代码与单测闭合；质量 rubric 与真实 35B 执行未闭合）**:
  - 实现：`server/autonomy/core/affect/evaluator.py`（Choice/Score/Noul 解析、候选顺序轮换、概率/温度/版本、独立 JSON appraisal 回退、迟到不覆盖新 state_version）、`questions.py` + `data/t6_question_bank.json`（24 问固定夹具）、`jev_client.py`、`calibration.py`（F-01～F-21 概率/温度/版本口径）。
  - 测试：`tests/test_affect_evaluator.py` **41 passed**（六类评价故障、迟到、重复 turn、非法候选、归一化、模型不得输出底层注入参数、24 问轮换不改变 question_id）。
  - 未闭合：① TR-6.3 评估设计 rubric（1-5，阈值 ≥4）**未独立评分**；② 真实 35B 执行证据归 T9/T16，本轮未产生（T9a blocked）。
- **Priority**: high
- **Depends On**: T5
- **Description**:
  - 实现受限 Choice/Score/Noul 问题模板、候选顺序轮换、概率/温度/版本解析和独立 LLM/VLM JSON appraisal 回退。
  - 评价结果作为带 state_version 的事件；迟到结果不得覆盖新状态；提供固定 24 问场景与后续人工标注格式。
- **Acceptance Criteria Addressed**: AC-4、AC-12、AC-13
- **Test Requirements**:
  - `rule` TR-6.1: 六类评价故障、迟到、重复 turn、非法候选和概率归一化测试通过；模型不能输出底层注入参数。
  - `rule` TR-6.2: 24 问固定夹具覆盖 Choice/Noul/Score 和图像占位，顺序轮换不改变问题 ID；真实 35B 执行证据归 T9/T16。
  - `rubric` TR-6.3: 评估设计；1-5；1=无对照，3=有场景但口径不全，5=独立留出、轮换、校准和失败分类完整；阈值≥4。

## Task 7: CX-S intent 预检、agent 映射、A10 与回执服务

- **Status**: `completed`
- **Completion Evidence（2026-12-12）**:
  - 实现：`cx_serve/affect.py` + `public/interface_stub/cx_serve/affect.pyi`（intent→SteerAdapter、`cxo_agent_id→cx_agent_id` 显式映射、request id epoch/TTL/重放、prefill 前有限候选编译与逐候选 A10、join 重算 hash 绑定八字段+binding_id、422/409/503 稳定错误码、能力查询含 `bind_ack`/vLLM planned、删除授权与失败回执）。
  - 测试：`tests/test_cx_serve_affect.py` **38 passed**（A 旧契约兼容 A1–A4；B request id epoch/重启/TTL/伪造 B1–B6；C 未映射与不静默回落 1 C1–C4；D A10 金标准 hash/篡改/覆盖/缓存失效 D1–D6；E 状态机 E1–E6；F Qwen4 unsupported 与 capabilities F1–F4；G 删除授权/部分失败 G1–G3；H 未标定过滤/gain 缩放/客户端系数拒绝/持久化 503 H1–H5）。
  - 契约：`python tools/check_public_contracts.py` PASS（`cx_serve/affect.pyi → cx_serve.affect` 签名一致）。
- **Priority**: high
- **Depends On**: T4
- **Description**:
  - 实现 intent→SteerAdapter 的应用服务、`cxo_agent_id→cx_agent_id` 显式映射、request id epoch、TTL/重放和模型 compat。
  - 在 prefill 前完成有限候选编译、逐候选 A10 校验和执行 hash 缓存；作为唯一 `steer_request_id` 分配方，向 CX-O 返回 ID 与候选 binding 预检信息。join 时从实际待发 STEER payload 重算 hash、匹配认证记录并绑定完整八字段+binding_id。认证后禁止重编译/改写。按冻结故障矩阵返回 422/409/503 等稳定错误；写跨仓审计。
  - 提供能力查询，含 q36/q4、视觉、tap、decision 和 vLLM planned。
- **Acceptance Criteria Addressed**: AC-7、AC-8、AC-11、AC-16
- **Test Requirements**:
  - `rule` TR-7.1: 未映射 agent、过期/重放/冲突/超增益/未标定/A10 失效/模型不符均符合矩阵，禁止静默映射 1。
  - `rule` TR-7.2: 本地 pyi 签名检查通过；审计含 trace/intent/steer_request/A10/方向哈希；Qwen4 不加载 q36 方向并返回 unsupported。

## Task 8: CX-O CX-S client、最终仲裁、熔断与策略基准

- **Status**: `completed`
- **Completion Evidence（2026-12-12，纯策略/Mock 闭环；真机集成归 T11/T16）**:
  - 实现：`server/autonomy/core/affect/policy.py`（mode 求交 fail-closed、28 例真值表、优先级、归零 epoch、排除入口、单次 null 重试、流后禁止重试错误伪装）、`client.py`（超时/有限重试/熔断/能力缓存/显式 null/预检）。
  - 测试：`tests/test_affect_policy.py` **108 passed**（含 28 例真值表、`test_local_policy_benchmark_p95` 本地 P95 断言）；实测 P95 0.18–0.41 ms（阈值 ≤20 ms）。
  - 未闭合：真实 35B JEV/视觉集成闭环由 T11 验收，本任务不得据此声称真机闭环。
- **Priority**: high
- **Depends On**: T5、T6、T7
- **Description**:
  - 实现超时、有限重试、熔断、能力缓存、显式 null 和一次生成前预检；统一 shadow/enabled 与 prompt/TTS/steer 开关；消费 T6 发布的 appraisal/JEV 事件，禁止让评价器成为无消费者旁路。
  - 本任务先完成纯策略、仲裁和 Mock 闭环；真实 35B JEV/视觉集成由 T11 验收，不得把 Mock 通过标成真机闭环。
  - 实现归零、TTL、state_version、用户校准和视觉门槛仲裁；记录最终决定。
  - 用固定 1000 次操作、预热 100 次测本地策略 P50/P95。
- **Acceptance Criteria Addressed**: AC-6、AC-7、AC-8、AC-16
- **Test Requirements**:
  - `rule` TR-8.1: shadow 不产生可执行 steer；enabled 合法；拒绝/过期/归零/A10/affect 503 时 null；聊天端点故障不被伪报为可继续。
  - `rule` TR-8.2: benchmark 脚本与原始样本证明 P95≤20ms；若失败则优化后重测，不能只报平均值。

## Task 9: Strata Qwen3.6-35B JEV 判定分支与 decode 前调度

- **Status**: `blocked`
- **Blocked By**: T9a 引擎原语未实现——`vendor/strata/engine/src/qwen35/q36_engine.cu` 只有既有的生成前全局 `steer_bind()`，**无 `GBIND` / `BIND_OK` / `BIND_ERR` 与 `INFO prefill_done/decode_start`**；vendor 目录本轮零改动（最近改动时间早于本 change-id），修改 vendor 需人类单独授权。
- **Unblock Condition**: ① 人类显式授权修改 `vendor/strata` 引擎并给出编译/回退口径；② 实现 `GBIND` 请求级绑定 + t4/t5 时间戳行协议；③ 重跑 TR-9.1/9.2/9.3/9.5 真机用例，`t4 < t5`、迟到不绑定、主 KV/GDN/conv 哈希不变三项同时成立。
- **Completion Evidence（2026-12-12，仅可行性事实，未闭合）**:
  - T2b F2：同请求 `GENI + STEER` 不互斥、`applied=true/units=2`，但**生成中发的 STEER 仍要等 `DONE` 才回 `STEER_OK`**，请求级 bind ack 不存在（`data/reports/motivation_v2/t2b_runtime_facts.json`）。
  - 设计已冻结待实现：`contracts/design/t9_bind_ack.md`（四态 bind、t4/t5 契约、红线 5：stub/本地计时不得顶替引擎字段）。
  - **子产物（F-09 登记，草案）**：`engine_patch/GBIND_DESIGN.md` + `engine_patch/gbind_q36.patch.draft`——归属 `engine_patch/`（不属 `public/`、不属 spec 三件套、无契约效力），状态 `draft`：**未 apply、未编译、未测试**；设计文档 §0/§10 明示落地前需人类显式授权改 `vendor/strata`，写前闸门 s0401=ALLOWED（仅新建 2 文件）。
  - **不得**据此声明 AC-14 或 JEV 判定分支通过。
- **Priority**: high
- **Depends On**: T1、T2a、T2b、T6、HUMAN-HEAD-FREEZE
- **Description**:
  - 按人类冻结的头型实现 Choice/Noul/Score：choice-token/logprob 或 JevAny 式 Pointer/Score；若选择学习头，须支持加载训练权重，无权重时明确 uncalibrated 且不得自动控制。输出候选概率与模型/头版本。
  - 判定分支只共享只读视觉 embeddings；GDN/conv/KV/scratch 私有，禁止原地推进主 session。首版加单活动生成锁和排队，不支持多 slot 并发注入。
  - 实现完整九字段+binding_id 的请求上下文、取消/epoch/TTL 校验；迟到结果不得绑定下一轮。新增活动请求级 STEER 绑定原语，使 t4 位于 t2 后、t5 前；若引擎只能 GEN 前全局绑定，必须先实现该原语，不得绕过 AC-14。
  - 明确 join 失败状态机：未提交且撤销确认后可 identity release；bind 拒绝/部分提交/结果不确定时不出 token，清理或重建安全会话后仅允许 null 整轮重试一次。不得把“t4 后失败”写成“不发送 GEN”。
  - 实现 `DecisionRuntime` 的 prepare/join/bind/cancel/capabilities、`join_deadline=t2+100ms` 和 t4<t5 的请求级绑定；join 内禁止网络往返、全量 A10 或重新编译。记录 t0～t5、视觉/主 prefill/判定/join/decoder 时间线。
  - 编译开关默认关闭；保留后续加载 JevAny 训练 PointerHead/LoRA 的版本化接口，但不声称本轮已训练。
- **Acceptance Criteria Addressed**: AC-7、AC-12、AC-14、AC-16
- **Test Requirements**:
  - `rule` TR-9.1: 35B 24 问协议全部返回合法概率；与独立 logprob 参考实现的候选排序/概率在固定容差内（温度与浮点路径写入报告）。
  - `rule` TR-9.2: 主生成在判定开关关闭时与基线一致；分支执行后主 KV/GDN/conv、下一轮会话和 STEER 无串扰；单元/真机回归通过。
  - `rule` TR-9.3: AC-14 的 20 轮正常样本与强制超时/主或判定视觉失败/长 prefill/取消迟到/A-B 交错全部通过；t4<t5、迟到不绑定、主状态哈希不变；join 未提交/部分提交/不确定三态按 TR-11.2 验证。
  - `rule` TR-9.5: A/B 请求交错、超时后迟到、取消后下一轮、同 session 同 turn 连续两个工具 generation_round 和单活动锁排队测试通过；不存在全局 STEER 被另一请求覆盖、重放或取消。
  - `rule` TR-9.4: 新增/修改 pyi 与实现签名本地检查通过，engine_patch 可复现构建；`prepare/join/bind/cancel/capabilities` 五方法及 vLLM=`planned/unsupported` 与 AC-16 一致。

## Task 9b: DecisionRuntime 五方法骨架与离线状态机（拆分自 T9，stub 模式）

- **Status**: `in_progress`
- **Depends On**: T2a、T7
- **Description**:
  - 在 `cx_serve/decision_runtime.py` 实现 `prepare/join/bind/cancel/capabilities` 五方法、单活动锁与排队、请求槽状态机（终态不可复活）、首 token 三态缓冲（t6 闸 + 一次 null 重启）与 `join_deadline=t2+100ms` 预算；**不驱动引擎、不下发 `GBIND`**。
  - 如实标注能力：`bind_ack=false`、`ac14_proven=false`、`t4_ms/t5_ms` 恒 `None`。
- **Acceptance Criteria Addressed**: AC-16、AC-14（骨架部分）
- **Test Requirements**:
  - `rule` TR-9b.1: 五方法签名与 `public/interface_stub/cx_serve/decision_runtime.pyi` 一致，本地 stub 检查 PASS。
  - `rule` TR-9b.2: 状态机/排队/取消/幂等/首 token 三态用例通过；不得产生虚假 `BIND_OK`。
- **Completion Evidence（2026-12-12）**:
  - 实现：`cx_serve/decision_runtime.py`（54 KB）+ `public/interface_stub/cx_serve/decision_runtime.pyi`；模块头部明示 stub 边界（不上报 t4/t5、不伪造 bind ack）。
  - 测试：`tests/test_cx_serve_decision_runtime.py` **21 passed**；契约检查 PASS（`decision_runtime.pyi → cx_serve.decision_runtime`）。
  - 未闭合：**引擎行协议 `GBIND`/`BIND_OK` 下发与解析未实现**（T9a blocked）→ AC-14 仍不可判定；本轮不得把 21 passed 写成真机 bind 通过。
- **Priority**: high

## Task 10: 一次视觉编码、内部 tap 与影子证据

- **Status**: `in_progress`
- **Completion Evidence（2026-12-12，主链路真机单图闭合；tap rubric 与 20 轮真机未闭合）**:
  - 实现：`cx_serve/visual_latent.py`（`vision_handle`、内容哈希、embeddings 共享与 TTL 缓存、merge 释放）、`cx_serve/config.py` 的 `vision:` 段（enabled/encoder_path/mmproj_path/launcher/workdir/max_images/ttl_s/threads/max_tokens，`extra=forbid`）、`cx_serve/__main__.py::build_vision_encoder()` 注入 `StrataBackend(vision_encoder=...)`、`configs/models/qwen36_wsl.yaml` vision 段；缺段或 `enabled=false` → `supports_vision=False` → 带图 503 `main_visual_unavailable`（fail-closed）。
  - 单元：`tests/test_cx_serve_vision.py` **15 passed**（U1–U14：pad 按 n_rows 展开、内容身份、跨进程确定性、坏图/超限/多图、缓存命中不重编码、启动与编码分计、GENI 行格式、主视觉失败码、六条预检断言）；`tests/test_cx_serve_vision_wiring.py` **8 passed**（装配、无 vision 段 fail-closed）。
  - 真机：`strata-vision` 单图 ENC `n_rows=260/20×13`、`encode_ms=1823`、`startup_ms=55339`（冷 WSL+/mnt/c 缓存）；真实引擎 `1 picture(s), 260 rows` / `prompt 282 tokens`，72 token 生成复述图形（红圆/蓝方/绿三角/STRATA42）；证据 `data/reports/motivation_v2/t10_wiring_encoder_probe.json`、`t10_wiring_ids.json`、`t10_wiring_geni.log`、`t10_wiring_geni_n72.log`。
  - 未闭合：① TR-10.4 视觉研究 rubric（1-5，阈值 ≥4）**未独立评分**；② TR-10.2 的 **20 轮真机** `vision_encode_calls=1` 未跑（仅单图 + 单测 U9）；③ 引擎侧 block 级 tap 属 T9a/T10 后续工作，T1 的 tap 为 HF forward_hook 导出，不得冒充引擎能力；④ 张量 TTL/删除后的 ref 清理由 T15 承接（删除用例 38 passed，仍属单测级，无跨进程 HTTP 证据）。
- **Priority**: high
- **Depends On**: T1、T2b、T9
- **Description**:
  - 实现请求级 `vision_handle`、内容哈希、视觉 embeddings 共享和按 TTL 的缓存；主分支/判定分支不得重复编码同一图。
  - 实现选定 ViT 内部块 tap、manifest、池化、张量 ref、摘要和删除；计算无需训练的变化/新颖度/时序特征。
  - 默认 shadow；与 ASR/文本按事件时间窗对齐，缺失保持未知。
  - **主链路图片接入**：扩展 `cx_serve/types.py` 与 `app.py` 解析 OpenAI `image_url`/data URL content parts（大小、MIME、数量校验），由 tokenizer/视觉预处理绑定 `vision_handle`，经 `backends/strata.py`/`line_protocol.py` 发送 `GENI/BGENI` 或经验证的等价协议；覆盖非流式、流式、多图、坏图和旧字符串 content 回归。若 T1 证明只能走独立 evidence API，必须暂停本项并按人类新口径修改 FR-6/AC-14。
  - 将 ASR/视频临时文件纳入受控目录、权限、`finally` 清理与崩溃 TTL；不得只在报告中写“内存处理”。
- **Acceptance Criteria Addressed**: AC-5、AC-6、AC-10、AC-14
- **Test Requirements**:
  - `rule` TR-10.1: 35B 两次 tap 按 spec 精确公式满足 cosine≥0.99999、NRMSE≤1e-3，manifest 完整且内部/SVE/LLM hidden 不混淆。
  - `rule` TR-10.2: 20 轮每图 `vision_encode_calls=1` 且引用相同 handle；shadow 最终出站 messages/TTS/steer 与基线一致。
  - `rule` TR-10.3: 张量默认不落盘，授权研究 ref 可在 TTL/删除后清除；本地签名检查通过。
  - `rubric` TR-10.4: 视觉研究证据；1-5；1=来源不明，3=可复核但缺消融，5=来源/对齐/资源/消融/门槛完整；阈值≥4。

## Task 10a: 视觉校准（人类裁决“视觉先校准”）

- **Status**: `in_progress`（校准流水线与服务端 G0–G8 门槛已跑通；仅缺 TR-10a.4 rubric 独立评分与真实照片域）
- **Priority**: high
- **Depends On**: T1、T10
- **Description**:
  - 按 `contracts/design/t10a_vision_calibration.md` 实现校准流水线：特征抽取 → 变化/新颖度 → 原型（level 与 polarity 分离空间）→ 中性死区 → 概率校准 → 留一场景交叉验证 → manifest 签发。
  - `calibration_passed` 只能由服务端 `resolve_calibration` 依据 8 条门槛置位：注册表受信、评估集版本+指纹、样本量、留出指标、未过期、未吊销、签名有效、运行时指纹。
  - 未达标时 `visual_status=uncalibrated`、`fusion_delta=0`、图像题 skip；不得下调阈值、不得用合成域结论外推真实照片。
- **Acceptance Criteria Addressed**: AC-5、AC-18、AC-12（图像子项）
- **Test Requirements**:
  - `rule` TR-10a.1: 自封 `calibration_passed=true`、过期、签名无效、样本量不足、留出指标不足、指纹不符六类必须被拒，并记录 `visual_calibration_self_claimed_rejected`。
  - `rule` TR-10a.2: 达标后 `calibration_passed=true` 且 manifest 通过 `t10a_calibration_manifest.schema.json`；holdout_metrics 不含 accuracy/precision/recall/f1；明确 `generalization_claim=false`。
  - `rule` TR-10a.3: 未达标时图像 9 题 6 skip + 3 文本替代，`fusion_delta=0`，不产生 appraisal；禁止凑成 24/24。
  - `rubric` TR-10a.4: 校准证据质量；1-5；1=只报合成指标并暗示真实泛化，3=有指标与门槛但域限制不清，5=样本来源/标注口径/留出划分/试构全记录/域限制/未达标项完整；阈值≥4。
- **Completion Evidence（2026-12-12，服务端接入已落盘；rubric 未评分）**:
  - v1：20 图/14 场景，G3 14<30、G4 ECE 0.4171，未达标。
  - v2：81 真实图→32 场景 + 36 合成场景，arousal ρ 0.9249、novelty ρ 0.4030、ECE 0.0213，valence 0.4167<0.60，未达标。
  - v3：极性/水平空间分离 + 中性死区，valence 0.8333、novelty ρ 0.5299、arousal ρ 0.9249、ECE 0.0213，`calibration_passed=true`；**仅 synthetic_rendered 域，generalization_claim=false**；7 组试构全记录，T4 指标更高但按先验优先序未采用；剩 2 例 false neutral。
  - v4（当前正式 manifest）：回填 `domain_limit.valid_for=["synthetic_rendered"]` / `not_valid_for`（real_photographs、self_captured、licensed_dataset、production_sve_pipeline、accuracy_or_effect_claims）/ `generalization_claim=false` 并按夹具 ed25519 重签；`calib_verify.py --v4` 实跑 **G0–G8 全过、负例 20/20、`calibration_passed=true`**（`data/reports/motivation_v2/t10a_verify_v4_console.log`、`t10a_calibration_manifest.json`，原件快照 `t10a_calibration_manifest_v4_prebackfill.json`）。
  - 服务端接入：`server/autonomy/core/affect/calibration.py`（`gate_g0_domain` 域匹配 → `gate_g1_trusted` 受信注册 → `gate_g2_evaluation_set` 评估集版本/指纹 → `gate_g3_samples` 样本量 → `gate_g4_metrics` 留出指标 → `gate_g5_freshness` 有效期 → `gate_g6_revocation` 吊销 → `gate_g7_signature` 签名 → `gate_g8_runtime` 运行时指纹；自封 `calibration_passed=true` 记审计 `visual_calibration_self_claimed_rejected`）与 `visual_fusion.py`（single ≤0.20 / total ≤0.30 / half_life ≤30 s、预算超限丢弃、归零禁用）。
  - 测试：`tests/test_affect_calibration.py` **45 passed**（自封/过期/签名/样本量/留出指标/指纹/吊销/域失配全部拒绝；未达标 `fusion_delta=0`；归零阻断融合；真实 v4 manifest 过 schema 再走域门槛）。
  - 脚本：`build/motivation_v2/calib_{build_dataset,fit_v3,verify,synthetic}.py`；报告：`data/reports/motivation_v2/t10a_calibration_report_v4.json`。
  - 未闭合：① TR-10a.4 校准证据质量 rubric（1-5，阈值 ≥4）**未独立评分**（素材已齐：样本来源/标注口径/留出划分/试构全记录/域限制/未达标项）；② **域限制**：仅 `synthetic_rendered`，真实照片一律 `visual_domain_mismatch`；③ 图像 9 题按设计 6 skip + 3 文本替代，不得凑成 24/24。
  - **F-12 口径修正（2026-12-13）**：`data/reports/motivation_v2/t10a_calibration_manifest.json` 同时含 `fixture: true`、`key_scope: "test_only"`（`key_id=fixture-ed25519-t10a-smoke-v1`、`registry_id=fixture-t10a-expanded-001`、`evaluation_set_version=fixture:eval-v1-…`），与上文"当前正式 manifest"措辞矛盾。**已改为「fixture 域达标」**：只证明 `synthetic_rendered` 夹具域内 G0–G8 全过，不等于生产密钥/生产评估集下的正式校准。

## Task 11: CX-O LLM provider 透传与全入口聊天闭环

- **Status**: `in_progress`
- **Completion Evidence（2026-12-12，契约层 mock/抓包闭合；真实 provider→CX-S 图像闭环未闭合）**:
  - 实现：`server/core/llm/client.py`（`EXTRA_REQUEST_FIELD_ALLOWLIST` 仅 `steer`、`STEER_FORBIDDEN_INNER_FIELDS` 客户端先拦、`assemble_extra_request_fields` 非 CX-S 剥离并标 `steer_unsupported`）、`server/core/chat/stream.py`（`SteerContext`/`create_steer_context`/`steer_request_fields`、每轮新 `steer_request_id` 与新 binding、工具结果推进 state_version、execution hash 复用但 intent_version 递增）、`server/api/routers/*` 与 `server/core/websocket/handlers.py`、`server/services/live_client.py` 入口接线。
  - 测试：`tests/test_affect_provider.py` **79 passed**（真实序列化请求体经 `httpx.MockTransport` 抓包：allowlist、非 CX-S 剥离、轮次/工具第二轮、G1-c 注入门、shadow/observe/off 三类出站与基线逐字节一致、memory/summary 零注入）。
  - 未闭合：① TR-11.3 要求**至少一次真实 CX-O provider→CX-S `/v1/chat/completions` 图像请求成功**并记录 `vision_encode_calls=1`，本轮未取得（GPU0 显存被外部占用 19,960/20,480 MiB，`CX_STEER_SKIP_E2E=1`）；② 流式 ack/连接中断/`STEER_ERR` 的真实引擎侧分支未验（依赖 T9a）。
  - **F-05 PROV-E 追溯缺口（2026-12-13）**：`tests/test_affect_provider.py` 的 `WIRED_ENTRIES` 仅对 **E01/E02/E06–E10** 逐入口参数化（每个 ID 断言真实请求体）；其余纳入入口是**传导覆盖**（共享 `client.chat` / `build_messages` 断言）或**显式排除**（E25/E26/E27 固定记忆/摘要/指令引擎，`affect=false` 类断言）。故 PROV-E 编号与实现**不是逐 ID 证据链**：AC-15 的"每类入口"只能按传导声明，不能按 ID 声明。
  - **E14/E15 属部分纳入（2026-12-13）**：全双工语音仅断言"不注入 prompt"（低 TTFT 热路径排除），**无 steer 出站断言**；E15 二次生成只断言 `llm.chat_calls` 与独立 `generation_round`，未断言请求体 `steer`/`null`。
- **Priority**: high
- **Depends On**: T6、T8、T9、T10
- **Description**:
  - 在 `core/llm/client.py` 和 `core/chat/stream.py` 增加经过 allowlist 的顶层 steer/extra request fields，透传非流式、流式 usage/ack；非 CX-S provider 剥离该字段。
  - 按 T0 census 接入所有用户可见角色对话：HTTP、新旧 WS type/action、语音及二次生成、ACP、自主、流式/非流式工具轮、AnythingLLM、直播、meeting 多 Agent 回复、DreamTalk 用户插话可见共演。仅 census 列明的 memory-chat/摘要/蒸馏/后台做梦等非角色生成排除；不得静默跳过用户对话。
  - 生成前失败且未出 token 时最多以 null 重试一次；流开始后禁止透明整轮重试。
  - 同一 turn 每次模型生成（含流式工具循环与非流式 `_process_tool_calls`）分配递增 `generation_round`，并通过 CX-S 预检取得新 `steer_request_id`；工具结果发布新观测并推进 state_version。可复用同 intent_id lineage 与 execution hash，但必须重新仲裁、递增 intent_version、签发当前 state_version/新 round/新 request 的 binding；旧 decision version/binding 不得重放。
- **Acceptance Criteria Addressed**: AC-6、AC-7、AC-8、AC-12、AC-14、AC-15
- **Test Requirements**:
  - `rule` TR-11.1: 入口矩阵中每类实际 provider 请求体含合法 steer/null；工具第二轮不丢失；非 CX-S 不收到 steer；后台摘要无注入。所有入口先过不可跳过的 provider mock/抓包契约测试；真机 required/blocked 按 AC-15 分开登记。
  - `rule` TR-11.3: 至少一次真实 CX-O provider→CX-S `/v1/chat/completions` 图像请求成功，记录 `vision_encode_calls=1` 和主模型是否消费图片；AC-7 的三组因果 episode 与真实注入在本任务或 T16 留证。
  - `rule` TR-11.2: 流式 ack、连接中断、生成前 STEER_ERR、join 未提交/部分提交/不确定和流开始后故障符合矩阵；流式/非流式/语音工具两轮均向 CX-S 申请新 request id，第二轮绑定当前 state_version，execution hash 可复用而旧 binding 不可重放，ack 一一对应。

## Task 12: ASR、既有视觉事件、自主规划与 TTS 独立接入

- **Status**: `in_progress`
- **Completion Evidence（2026-12-12，通道接线与单测闭合；真机 ASR/TTS 联调未做）**:
  - 实现：`server/services/emotion_instruction_service.py`（`AFFECT_EVENT_CHANNELS` 闭合集 + `set_affect_channel`/`reset_affect_channel`/`record_affect_event` 单点入库）、`server/autonomy/core/planner/action_planner.py`（`prompt_context` 开关注入 needs/emotion/reason，权限不变）、`server/autonomy/dreamtalk/service.py`（插话与续梦入库、事件库故障不阻断）、`server/services/live_client.py`（直播文本帧/弹幕→会议）。
  - 测试：`tests/test_affect_channels.py` **48 passed**（A 每通道单点入库 / B 闸门零入库 / C 故障隔离 / D 规划上下文开＝含 needs·emotion·reason、关＝v1 逐字一致且不增权限 / E TTS 开·关·失败三态与 shadow 基线 / F DreamTalk / G 直播 E19-A·E19-B / H 会议三分支故障下仍回复）。
  - 未闭合：① 真实 ASR 音频→事件、真实 TTS 订阅的联调未做（均为替身）；② 迟到事件用例依 T3 事件库覆盖，未在通道层单独断言。
- **Priority**: medium
- **Depends On**: T10、T11
- **Description**:
  - 将 ASR 终稿/授权声学事件、既有 frame/clip 摘要（首版视频边界，不做独立视频解码生产者）、自主行动成功/失败接入统一事件；不新增常驻采集。
  - 自主规划上下文在 `prompt_context=true` 时包含 needs/emotion/reason，权限不变；TTS 独立订阅 episode，关闭/失败不影响文本和 STEER。
- **Acceptance Criteria Addressed**: AC-1、AC-3、AC-6、AC-15
- **Test Requirements**:
  - `rule` TR-12.1: 每类事件只经单点入库；故障隔离和迟到事件测试通过；自主规划不增加工具权限。
  - `rule` TR-12.2: TTS 开/关/失败三态下最终文本与 steer 行为独立；shadow 的 TTS payload 与基线一致。

## Task 13a: Agent 生活页、手动校准与普通授权界面

- **Status**: `in_progress`
- **Completion Evidence（2026-12-12，后端 API 闭合；前端三重闸门未跑）**:
  - 实现：`server/api/routers/motivation.py`（状态/概率/证据/intent/A10/ack 时间线、off/observe/shadow/enabled 与 prompt/TTS/steer/visual_influence 独立开关、手动 needs/情绪、归零、反馈、consent 撤回、视觉 fail-closed）、`APP-Frontend/src/pages/management/AutonomyPage.tsx`、`src/api/clients/autonomy.ts`、`src/api/types.ts`、`zh-CN`/`en-US` i18n。
  - 测试：`tests/test_motivation_api.py` 覆盖 API 字段/来源标签/刷新持久化/归零/校准/撤回/视觉自封拒绝；全量批内 41 passed。前端新增 `APP-Frontend/src/pages/management/AutonomyPage.affect.test.tsx`。
  - 未闭合（2026-12-13 复核后更新）：① 前端闸门已跑（`frontend_gate_20261212_221500/summary.json`：vitest 106 文件/929 用例 PASS、tsc 0 error、Playwright 6 例 PASS、Mock M1–M13/B1–B11 PASS），但 **B5–B12 专属 E2E 未编写**（需在线后端 8000 + T11/T12 运行期），TR-13.2 不能算完整；② 原 `test_motivation_api.py::test_deletion_placeholder_501`、`::test_deletion_progress_placeholder_501` 两条占位断言已随 T15 改为真实回执断言（不再失败），删除 UI 归 Task 13b（已 completed）；③ TR-13.3 可理解性/视觉 rubric 仍**未评分**。
- **Priority**: high
- **Depends On**: T5、T6、T7、T8、T10、T11、T12
- **Description**:
  - 实现状态/概率/证据/intent/A10/ack 时间线，off/observe/shadow/enabled 与 prompt/TTS/steer/visual_influence 独立开关。
  - 实现手动 needs/情绪调整、归零、反馈和基础授权撤回；标明推断来源与“非心理诊断”。删除进度/失败项由 T13b 在 T15 后接入，不在本任务伪造完成。
- **Acceptance Criteria Addressed**: AC-9、AC-13
- **Test Requirements**:
  - `rule` TR-13.1: 对真实 API 字段、来源标签、刷新持久化、归零/校准/撤回和失败无伪成功进行断言。
  - `rule` TR-13.2: vitest、tsc、E2E 与 s0402 Mock 回归证据完整。
  - `rubric` TR-13.3: 可理解性/视觉；1-5；1=裸数值，3=可查原因但反馈不全，5=来源/概率/实际生效/校准/删除清晰且风格统一；阈值≥4。

## Task 13b: 删除 UI（五态回执、各仓计数、重试与失败不伪成功）

- **Status**: `completed`
- **Depends On**: T13a、T15
- **Completion Evidence（2026-12-13）**:
  - 实现：`APP-Frontend/src/pages/management/AutonomyPage.tsx` 删除区（`deletion_id`、`propagating/deleted/failed/pending_retry` 与初始态的五态互斥文案、两仓计数、失败项与重试时间、非终态轮询到终态停止、创建失败/手动刷新失败不伪成功）+ `src/api/clients/autonomy.ts` 删除客户端方法；T13a 的 `deletion-placeholder` 占位已由真实回执替换。
  - 测试：`APP-Frontend/src/pages/management/AutonomyPage.affect.test.tsx` **31 个用例**（B12 初始态/五态互斥/failed+pending_retry 文案/创建失败/目标为空/手动刷新失败/删除完成刷新/轮询/撤回授权提示）；`npx tsc --noEmit` **0 error**。
  - 口径：22:13 的 s0402 闸门（`CX-O/.trae/documents/test_reports/frontend_gate_20261212_221500/summary.json`）跑该文件时为 **18 例**、`gate_status=PASSED`；T13b 增补至 31 例后**未附独立日志**，该 13 例需在 T16 一并复跑留证。
  - 对应 TR-15.3：五态与计数、失败不显示"已删除"均由上述用例覆盖。
- **Priority**: high

## Task 14: 脱敏导出、离线回放与评估报告

- **Status**: `in_progress`
- **Completion Evidence（2026-12-12，导出/回放/删除闭环实测；评估 rubric 未评分）**:
  - 实现：导出事件、JEV 候选/概率、状态哈希、intent/A10/ack、人工修正、授权与模型版本；schema + 产物级隐私扫描（命中即 `export_privacy_violation` 且不落盘）；离线回放零网络、候选顺序轮换、哈希一致。
  - 实测（`data/reports/motivation_v2/t14_export_report.json`）：导出 → 扫描 `findings=0`（`result=clean`）→ 离线回放（`models_used=false`、`hash_match=true`）→ 删除 `episode-1`（`delete_id=del-76acf366bc9c4dcd`、`deletion_epoch=1`）→ 再导出/再回放（`redacted_event_count=1`、`hash_changed_by_deletion=true`、未删除事件仍可回放且状态哈希一致）；同库同 export_id 连导 3 次 `snapshot_hash` 与文件 sha256 逐位相同。
  - 测试：`tests/test_affect_export.py` **16 passed**（E03–E07 扫描/未授权引用/张量字段脱敏等；工具链在 `CX-O-SERVER`，报告落在 `CX-S/data/reports/motivation_v2/`）。
  - 未闭合：① TR-14.2 评估有效性 rubric（1-5，阈值 ≥4）**未评分**；② AC-13 的 30 场景评估报告与视觉消融报告不在本任务范围（需真实交互数据，归 T16）；③ TTL 清理的端到端验证归 T15（当前仅单测级）。
- **Priority**: medium
- **Depends On**: T6、T8、T10、T11
- **Description**:
  - 导出事件、JEV 候选/概率、状态哈希、intent/ack、人工修正、授权与模型版本；提供 schema/隐私扫描和导出清单。
  - 实现无网络回放、候选顺序轮换、场景 A/B、概率校准与视觉消融报告；预留 JevAny 训练 JSONL/张量 manifest。
- **Acceptance Criteria Addressed**: AC-13、AC-17
- **Test Requirements**:
  - `rule` TR-14.1: 导出通过 schema 和隐私扫描；未授权引用不可导出；回放零网络且哈希一致。
  - `rubric` TR-14.2: 评估有效性；1-5；1=无对照，3=有 A/B 但口径不全，5=样本量/标注/轮换/校准/消融/副作用/复现齐全；阈值≥4。

## Task 15: 双仓隐私传播、TTL 清理与删除聚合

- **Status**: `in_progress`（2026-12-13 由 `pending` 上调：两仓代码已在树、删除用例 38 passed；跨进程 HTTP 联调未做，故不闭合）
- **Completion Evidence（2026-12-13）**:
  - 实现（双仓）：CX-O `CX-O-SERVER/server/autonomy/core/affect/deletion.py`（`deletion_id`/`deletion_epoch`、本地脱敏→传播 CX-S→回执聚合、`pending_retry`/`failed` 重试、在途写入拒绝、tombstone 回写、`DELETION_SLO_TARGET_S=60.0`）+ `server/api/routers/motivation.py` 真实删除端点（原 501 占位已替换，`tests/test_motivation_api.py` 的两条占位断言同批改为真实回执断言）；CX-S `cx_serve/affect.py` 的 `DeletionReceipt` / `submit` / `get` / `delete`（未授权 403、同 `deletion_id` 重复提交 409 且不改写回执、epoch 递增、旧 ref 失效）。
  - 测试：`CX-O-SERVER/tests/test_affect_deletion.py` **38 passed**（20 个测试函数参数化展开）。
  - SLO 实测：删除聚合**中位 6.2 ms**（两仓替身、`time.monotonic` 计时；**不是**跨进程 HTTP 的真实 60 s SLO 证据）。
  - T13b（删除 UI）已拆出单独登记为 `completed`，见 Task 13b；原「T15 含 T13b」的打包口径作废。
- **未闭合**：① **未联调真实 HTTP**——两仓仍为同进程/替身传播，TR-15.1 的"对端在线 60s 内完成"未在双进程实测；② 宕机/超时/部分失败的真机重试序列未跑；③ 非 loopback 未授权写/删的 401/403 真机未验；④ 在途请求"不复活数据"只有单测级断言。
- **Priority**: high
- **Depends On**: T3、T7、T10、T13a
- **Description**:
  - 实现 CX-S request cache/张量/研究 ref 的 TTL 与删除 API，CX-O 传播 deletion_id 并聚合两仓计数/失败；处理在途请求与 tombstone 后回写。
  - 对非 loopback 的新写/删除端点强制管理 API Key 和受保护部署说明；提供删除审计与旧 ref 失效验证。
- **Acceptance Criteria Addressed**: AC-10、AC-11
- **Test Requirements**:
  - `rule` TR-15.1: 对端在线时 60s 内完成双仓删除；宕机/超时/部分失败进入 pending/failed 并重试，只有两仓删除成功且旧 ref 不可读才标 deleted；在途请求不能复活数据，删除后 redacted 回放。
  - `rule` TR-15.2: 原始媒体不进入数据集、完整张量默认不落盘；受控临时目录权限/finally/崩溃 TTL 扫描通过；未授权非 loopback 写/删请求返回 401/403，审计不打印密钥/原文。
  - `rule` TR-15.3: T13b 展示 deletion_id、 propagating/deleted/failed/pending_retry、各仓计数和重试；失败不得显示“已删除”。

## Task 16: 35B 双仓总 E2E、全量回归与交付审查

- **Status**: `pending`
- **Priority**: high
- **Depends On**: T0、T1、T2a、T2b、T3、T4、T5、T6、T7、T8、T9、T10、T11、T12、T13a、T13b、T14、T15
- **Description**:
  - 跑 AC-1～AC-18；完成真实 35B 多模态“一次编码→JEV/规则→episode→intent→decode 前绑定→STEER→ack→UI/trace”。
  - 完成故障矩阵、入口矩阵、Qwen4、性能、重启/回放、删除、public 契约最终签名和两仓回归；更新 README/current-note/变更文档。
  - 队列排空后创建 review.md，发起全新上下文独立 Review；fail 时将每个 actionable finding 物化为 Issue。
- **Acceptance Criteria Addressed**: AC-1～AC-18
- **Test Requirements**:
  - `rule` TR-16.1: 每项 rule AC 有独立证据；真机 blocked 不得标 completed；最终契约检查无 expected-missing。
  - `rule` TR-16.2: CX-S `$env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q`、CX-O 受影响后端/前端测试通过；既有失败须有基线对照。
  - `rubric` TR-16.3: 交付证据完整；1-5；1=自述，3=主路径有证据但未测项不清，5=AC/证据/未闭合三值/回退/复现完整；阈值≥4。
- **Notes**: 最终交付 `[V]`：GN-004 通过后仍需人类批准交付；vLLM 明确为后续版本，不是本次完成项。
- **本轮回归快照（2026-12-13 读数，非交付结论）**: CX-S 全量 **738 passed / 5 skipped / 0 failed**（`CX_STEER_SKIP_BUILD=1` + `CX_STEER_SKIP_E2E=1`）、`check_public_contracts.py` **PASS**（23 文件基线）；CX-O `CX-O-SERVER` 全量 **6135 passed / 0 failed**。**读数时点 = 2026-12-13**（由主线程本轮实测提供；本刷新分支未复跑、未落独立日志）。与 2026-12-12 读数（723/5、6125/0）的**差值来自后续分支新增用例**（T15 删除用例 22→38、T13b 前端增补、AC-13 评估与 T2b 稳定性探针等），**不是删改既有用例**。该快照只证明"当前无新增失败"，**不能替代** T16 的 35B 双仓 E2E、AC-14、故障/入口矩阵与最终契约签名门。

---

## Task 17: 离线 Pointer/Score 头训练（研究轨，非交付路径）[F-09 新登记]

- **Status**: `completed`（研究产物完成；**无可用效果**，不构成判定能力）
- **Depends On**: 无（不属于 T1 探针，也不属于 T9a 引擎 bind；独立离线实验）
- **Description**:
  - 冻结 35B BF16 主干、离线提取隐藏态、只训练轻量 Pointer/Score 头（主干零梯度），覆盖 24 问固定题库的 choice/noul/score 三类头。
  - 产物只落 `build/motivation_v2/` 与 `data/reports/motivation_v2/`，不触碰 `public/`、`contracts/`、`vendor/`、`cx_*`。
- **Completion Evidence（2026-12-12 20:17）**:
  - 报告：`data/reports/motivation_v2/pointer_training_report.json`；同批 `pointer_*` 六份：`pointer_dataset.json`、`pointer_extract_report.json`、`pointer_train_result.json`、`pointer_train_result_promptopts.json`、`pointer_eval_result.json`、`pointer_eval_result_promptopts.json`（另有 `pointer_extract_console.log`）；脚本 `build/motivation_v2/pointer_{build_dataset,extract_hidden,train,eval,make_report}.py`。
  - 数据：60 样本 → 57 可用（3 条 constant_label 剔除）；正 57 / 负 162；split 37 train / 23 holdout（group 切分，question/scene 家族不跨侧）；provenance = `synthetic_rendered` + `synthetic_text_cue`。
  - 结果：`choice` 留出 **0.25**（K=4，= 随机水平；ECE 0.7085、mean_nll 9.3695）→ **无可用效果**；`noul` 留出 1.0（仅 6 行，不作能力声明）；`score` 留出 0.4286、期望 MAE 0.51。
  - 口径：`generalization_claim=false`、`backbone_trained=false`、标签 `text=rule` / `image=synthetic_constructed`；**不得**据此声称 Pointer 头可用于在线判定，也不得替代 T9 的 choice-token 轨（ASK-10 双轨中离线轨仅为研究目标）。
- **Priority**: low

---

## 3. Subagent 执行台账

| 阶段标签 | `[P]组` | `subagent_type` | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|
| S1 方案A | — | `parallel-sub-agent` | 统一潜状态路线 | `aec325dc-17dc-42c2-9b66-8bec750162ee` | `.trae/documents/20261212_模块0_类JEV选型与动机v2方案.md` | 只读 | 已完成 |
| S1 方案B | — | `parallel-sub-agent` | 双通路路线 | `dbc28a2e-d66a-48e9-8254-2a086b706cd2` | 同上 | 只读 | 已完成 |
| S1 方案C | — | `parallel-sub-agent` | 事件溯源路线 | `31f8df48-618d-4eeb-9c89-e3b41a1939ad` | 同上 | 只读 | 已完成 |
| 开源选型 | — | 主线程（非subagent） | 官方仓库/文档核查 | 主线程（非subagent） | 同上 §第二章 | 不适用 | 已完成 |
| GN-004-PLAN-R1 | — | `GN-004` | 阻断审查 | `32de88c9-2bfc-4fcf-b8e6-900f04823edf` | 同上 §1.2；本版修订 | T0 | 已完成（阻断，已逐项处理待复审） |
| T1 探针 | — | `general_purpose_task` | 35B/两种头/tap 报告 | `11943b73-df43-4184-88da-7cee59cadd0f` | `.trae/documents/20261212_模块0_动机v2_T1探针.md`、`data/reports/motivation_v2/t1_status.json` | T0 | 进行中（探针已中断；证据核对已落盘，T1 未闭合=blocked） |
| T3 事件存储 | `[P1]` | `parallel-sub-agent` | 事件存储与测试 | 缺失（并行批次未逐条记录）：本回归分支非该批拉起者，未持有其 `Agent ID:` 系统提示原文；按 rules-7 §二禁止猜测 UUID，主线程可从会话记录逐条回填 | CX-O 变更文档、测试日志 | T2 | 已完成（`tests/test_affect_event_store.py` 19 passed） |
| T4 映射 | `[P1]` | `parallel-sub-agent` | affect 映射与测试 | 缺失（并行批次未逐条记录）：同上，禁止以 subagent_type/自述身份替代真实 UUID | CX-S 变更文档、测试日志 | T2 | 已完成（`tests/test_cx_steer_affect.py` 33 passed） |
| T12 分支A | `[P2]` | `parallel-sub-agent` | ASR/视觉事件适配 | 缺失（并行批次未逐条记录）：同上 | CX-O 变更文档 | T10/T11 | 已完成（`tests/test_affect_channels.py` A/B/C/F/G/H 组） |
| T12 分支B | `[P2]` | `parallel-sub-agent` | 自主/TTS 适配 | 缺失（并行批次未逐条记录）：同上 | CX-O 变更文档 | T10/T11 | 已完成（D/E 组：规划上下文与 TTS 三态） |
| T9b DecisionRuntime | — | `parallel-sub-agent` | 五方法骨架/状态机/首 token 三态 | 缺失（并行批次未逐条记录）：同上 | CX-S 实施变更文档、`data/reports/` | T7 | 已完成（`tests/test_cx_serve_decision_runtime.py` 21 passed，stub 模式） |
| T10a 视觉校准接入 | — | `parallel-sub-agent` | 校准流水线 + G0–G8 服务端门槛 | 缺失（并行批次未逐条记录）：同上 | `data/reports/motivation_v2/t10a_*`、`contracts/design/t10a_vision_calibration.md` | T10 | 已完成（`tests/test_affect_calibration.py` 45 passed；v4 G0–G8 全过） |
| T11 provider 透传 | — | `parallel-sub-agent` | allowlist/轮次/注入门与抓包测试 | 缺失（并行批次未逐条记录）：同上 | CX-O 变更文档、`data/reports/motivation_v2/full_regression_20261212.md` | T8/T10 | 已完成（`tests/test_affect_provider.py` 79 passed；真实闭环未做） |
| T13a API/UI | — | `parallel-sub-agent` | 生活页 API + 前端页与开关 | 缺失（并行批次未逐条记录）：同上 | 同上 | T12 | 已完成（API `test_motivation_api.py` 41 passed；前端闸门 2026-12-12 22:13 PASSED，B5–B12 专属 E2E 未写） |
| T14 导出回放 | — | `parallel-sub-agent` | 导出/隐私扫描/离线回放 | 缺失（并行批次未逐条记录）：同上 | `data/reports/motivation_v2/t14_export_report.json` | T11 | 已完成（`tests/test_affect_export.py` 16 passed） |
| T13b 删除 UI | — | `parallel-sub-agent` | 五态删除 UI 与回执渲染 | 缺失（由前端/删除分支拉起，本分支未持有其 `Agent ID:` 系统提示原文；按 rules-7 §二禁止猜测 UUID） | `APP-Frontend/src/pages/management/AutonomyPage.affect.test.tsx`、`frontend_gate_20261212_221500/` | T13a | 已完成（31 用例 / tsc 0 error） |
| T15 删除聚合 | — | `parallel-sub-agent` | 双仓删除协调器 + 真实删除端点 | 缺失（同上，由删除分支拉起） | `CX-O-SERVER/server/autonomy/core/affect/deletion.py`、`tests/test_affect_deletion.py` | T13a/T3 | 进行中（38 passed；HTTP 联调未做） |
| T17 离线 Pointer | — | 主线程（非subagent） | 离线头训练与评估报告 | 主线程（非subagent） | `data/reports/motivation_v2/pointer_training_report.json` | 不适用（独立研究轨） | 已完成（choice 留出 0.25=随机，无可用效果） |
| GN-004-STAGE-F | — | `GN-004` | 阶段性独立审查（F-01～F-13） | `ec42137d`（主线程提供的唯一标识；系统 `Agent ID:` 原文由主线程持有，本分支未亲眼见提示，不做更长补全） | 本文件 §5、checklist §E/§F、两仓 current-note | R7 之后 | 已完成（见 §5 处置台账；报告正文未落盘本仓） |
| T9 判定分支 | — | 主线程（非subagent） | q36 头/时序/隔离与证据 | 主线程（非subagent） | CX-S 实施变更文档、`data/reports/`、`engine_patch/GBIND_DESIGN.md`（草案） | T1/HUMAN-HEAD-FREEZE | 阻塞（T9a 未实现，需人类授权改 vendor） |
| T10 视觉主链路 | — | 主线程（非subagent） | 图片协议/tap/handle 与证据 | 主线程（非subagent） | 同上 | T9 | 进行中（单图真机闭合；tap rubric 与 20 轮未闭合） |
| GN-004-PLAN-R2 | — | `GN-004` | 完整复审 | `fb65efbd-d5f2-41bc-af1d-4f66a5ca2328`；previous_id=`32de88c9-2bfc-4fcf-b8e6-900f04823edf`；retry_count=1；failure_reason=BLOCK | 选型文档 §4c、current-note | R1 修订前 | 已完成（阻断，R3 待启动） |
| GN-004-PLAN-R3 | — | `GN-004` | 完整复审 | `92b72fe3-9f15-43af-83c4-a492b869cd01`；previous_id=`fb65efbd-d5f2-41bc-af1d-4f66a5ca2328`；retry_count=2；failure_reason=BLOCK | 选型文档 §4c/§4d、current-note | R2 修订前 | 已完成（阻断，R4 待启动） |
| GN-004-PLAN-R4 | — | `GN-004` | 完整复审 | `7eee92a7-e87c-49c9-bb94-0eb158cdc9cd`；previous_id=`92b72fe3-9f15-43af-83c4-a492b869cd01`；retry_count=3；failure_reason=BLOCK | 选型文档 §4d/§4e、current-note | R3 修订前 | 已完成（阻断，R5 待启动） |
| GN-004-PLAN-R5 | — | `GN-004` | 完整复审 | `5b309ee9-15a7-4b14-96d5-2ab724fd4cce`；previous_id=`7eee92a7-e87c-49c9-bb94-0eb158cdc9cd`；retry_count=4；failure_reason=BLOCK；结果=警示放行 | 选型文档 §4e/§4f、current-note | R4 修订前 | 已完成（警示放行，F1～F5 已物化） |
| 交付 Review | — | `general_purpose_task`（全新上下文只读，按 Spec Mode Review contract） | review.md R1 | 待回填（启动后填入真实拉起ID） | `.trae/specs/implement-motivation-affect-engine/review.md` | T16 | 待启动 |

> 每个实际 subagent 启动后，看到系统 Agent ID 立即回填；ID 丢失写“缺失+原因”。重开保留 previous_id、retry_count、failure_reason。主线程执行不得填成 subagent ID。

## 4. 三段交接

### 工程过程

1. 规划期：现状核查 → 三轮隔离方案（`aec325dc`/`dbc28a2e`/`31f8df48`）→ 开源选型 → GN-004 R1～R5（`32de88c9`→`fb65efbd`→`92b72fe3`→`7eee92a7`→`5b309ee9` 警示放行）→ 人类批准 Spec。
2. T0/T1：入口 census 34 类 + 342 文件回退基线；35B 资源/视觉/两种头探针（`11943b73`，结果 `blocked`）。
3. T2a/T2b：契约草案 → 契约预审 `c2d9942f` 阻断 → R6 `6aa364c8` / R7 `ee36bbb7` 警示放行 → 人类"批准冻结"（65/99 冻结）→ 双仓 public 落盘（CX-S 38 + CX-O 38，BASELINE 17→23）→ T2b 真机事实 F1–F5。
4. 实现期（并行批次，单批/全局 ≤5）：T3、T4、T5、T6、T7、T8、T9b、T10、T10a、T11、T12、T13a、T14 依次落地代码与单测；T9 因缺 vendor 引擎原语而 blocked。
5. 回归期（2026-12-12）：两仓全量 + 契约自检 + 分支级计数，落盘 `data/reports/motivation_v2/full_regression_20261212.md`。
6. 台账刷新期（2026-12-13，本分支）：GN-004 阶段审查（`ec42137d`）F-01～F-13 处置登记 → T13b 拆出单独登记 → T15 由 pending 上调 in_progress → 新增 T17（离线 Pointer）→ 两仓读数刷新 → 两仓 current-note 同步。

### 交接状态

- `completed`（8）：T0、T2a、T3、T4、T7、T8、T13b、T17。
- `in_progress`（11）：T2b、T5、T6、T9b、T10、T10a、T11、T12、T13a、T14、T15。
- `blocked`（2）：T1（35B BF16 原生权重 + 探针中断）、T9（缺 `GBIND`/`BIND_OK` 引擎原语，需人类授权改 vendor）。
- `pending`（1）：T16（最终 35B 双仓 E2E 与交付审查）。
- 合计 22 个 Task 条目。
- 关键未闭合：AC-3 载体字段（`control`/`target_relevance`）、AC-14 请求级 bind（T9a）、T11 真实 provider→CX-S 图像闭环 **+ PROV-E 逐 ID 追溯缺口 / 语音仅部分纳入**、B5–B12 专属 E2E（T13a/T13b）、T15 跨进程 HTTP 60s 联调、六项 rubric 独立评分（TR-5.3/6.3/10.4/10a.4/13.3/14.2）、T2b 六项 U 双检查点不可判定（U1/U3/U5/U8/U9/U10，需 L3 或 T9a 承接）、校准 manifest 仅 **fixture 域达标**。
- **待复验**：F-01/F-02/F-03/F-04/F-07/F-08 已由本批修复分支处理，复验通过前**不得**写"已闭合"（见 §5）。

### 最终结果

- 读数（**2026-12-13**，主线程本轮实测）：CX-S 全量 **738 passed / 5 skipped / 0 failed** + `check_public_contracts.py` **PASS**（23 文件基线）；CX-O `CX-O-SERVER` 全量 **6135 passed / 0 failed**；CX-O autonomy/config 契约子集 144 passed。**差值来源**：相对 2026-12-12 读数（723/5、6125/0）的增量全部来自后续分支新增用例（T15 删除 22→38、T13b 前端增补、AC-13 评估与 T2b 稳定性探针等），非删改既有用例。本刷新分支未复跑、未落独立日志，读数以主线程实测为准。
- 2026-12-12 对照：CX-S 723/5/0（92.42 s）；CX-O 6125/0（279.77 s，首跑 6103/0，第 2 跑 4 failed 经复跑确认为并发在途竞态并已收口）；CX-O 根目录 `pytest` 的 **41 个 collection error / 0 用例**为既有单仓多子项目结构问题。
- 分支级证据：T3 19、T4 33、T5 39、T6 41、T7 38、T8 108、T9b 21、T10 15+8、T10a 45、T11 79、T12 48、T13a API 41、T13b 前端 31（tsc 0 error）、T14 16、T15 38。
- 不得据此声称：JEV 判定分支、请求级 decode 前绑定、视觉共享真机 20 轮、全入口真实闭环、双仓删除 HTTP 闭环、离线 Pointer 头可用、AC-13 质量报告或最终交付已完成。

## 5. GN-004 阶段性审查（`ec42137d`）发现处置台账

> 依据主线程转述的 GN-004 阶段性审查结论登记。审查报告正文**未落盘本仓**（`.trae/specs/implement-motivation-affect-engine/review.md` 尚未创建），F-01/F-02/F-03/F-04/F-07/F-08 的原文与修复清单需主线程补录；本节只登记处置状态，不代替审查结论。**2026-12-13 复验 `620e8b39`（警示放行）后，F-01～F-08 已判定实质闭合，并新增 N-01～N-07；三轮审查的可追溯摘要见 `.trae/documents/20261213_模块0_动机v2_GN004审查索引.md`。**

| # | 处置 | 状态 |
|---|---|---|
| F-01 | 已由修复分支处理；复验 `620e8b39` 判定实质闭合 | **已复验闭合（`620e8b39`）** |
| F-02 | 同上；复验独立重算原始 samples | **已复验闭合（`620e8b39`）** |
| F-03 | 同上；复验以代码直读核对 | **已复验闭合（`620e8b39`）** |
| F-04 | 同上 | **已复验闭合（`620e8b39`）** |
| F-05 | 已登记到 T11 Completion Evidence 与 checklist AC-15（PROV-E 逐 ID 缺口 + E14/E15 语音仅部分纳入） | 已登记，未闭合 |
| F-06 | 已登记为 checklist §E 的 ASK-18～ASK-27（A8 已因提案移出 `contracts/` 而作废，历史条目 ASK-22 保留） | 已登记；待裁决 7 条（ASK-18～21、25～27）、待追认 5 条（ASK-23/24、28～30） |
| F-07 | 同上；复验三对 sha 相等 | **已复验闭合（`620e8b39`）** |
| F-08 | 同上 | **已复验闭合（`620e8b39`）** |
| F-09 | `engine_patch/GBIND_DESIGN.md` + `gbind_q36.patch.draft` 登记为 T9 子产物（draft，未 apply/未编译，需人类授权）；`pointer_*` 登记为新任务 T17 | 已登记 |
| F-10 | 两仓读数刷新为 2026-12-13 实测（738/5、6135/0），标注读数时点与差值来源 | 已执行 |
| F-11 | T15 上调 `in_progress`（38 passed，HTTP 未联调）；T13b 拆出单独登记为 `completed`（31 用例、tsc 0 error） | 已执行 |
| F-12 | T10a 口径由"当前正式 manifest"改为"**fixture 域达标**"（`fixture=true` / `key_scope=test_only`） | 已执行 |
| F-13 | T2b 的 U1/U3/U5/U8/U9/U10 标注"连续两检查点不可判定 → 需 L3 升级或由 T9a 承接" | 已登记 |
| N-01 | §E 补录 AC-3 提案 A3（ASK-25）/A6（ASK-26）/A7（ASK-27）；已失效的 A8 由「提案移出 `contracts/` → `proposals/`」解决，ASK-22 标记**作废**并保留历史 | 已闭合（本批 2026-12-13） |
| N-02 | 2026-12-13 09:50:57 的 `snapshot.py --write` 刷新 `SNAPSHOT.json`，`fingerprint` `583f899e…`→`b9a0385d…` | **待人类追认**（ASK-28） |
| N-03 | CX-O `public/schema` 三文件以 CX-S 字节整文件覆盖（`$id` 统一） | **待人类追认**（ASK-29；同 ASK-23） |
| N-04 | 修复批缺逐变更留痕 | 已补（本批新增 `.trae/documents/20261213_模块0_动机v2_GN004审查索引.md`，并刷新 checklist §E/§F 与本节台账） |
| N-05 | 复验/修复批读数缺独立日志 | 已补日志（父批次声明；本索引未持有日志路径，待主线程回填） |
| N-06 | T9a「授权修改 `vendor/strata`」请示未提交 | **待裁决**（未提交，需主线程拉起 L3） |
| N-07 | `verify_freeze_package.py --write` 重写 §1 第 60 行 `LANDING.md` sha 为 `c6723c5e…`（本批唯一字节变化的冻结标的，按 §4.1 应走 s0601） | **待人类追认**（ASK-30） |

> 复验与索引：GN-004 复验 `620e8b39`（警示放行、无阻断、无 SOFT_BLOCK）判定 F-01～F-08 实质闭合，`test_affect_*` 468 passed；该批 4 个真实缺陷（`zeroed` 签名、导出样例 `ok`）已修，证据 `CX-O/.trae/documents/20261212_模块0_动机v2_缺陷修复.md`。三轮审查原文**均未逐字落盘**，可追溯摘要见 `.trae/documents/20261213_模块0_动机v2_GN004审查索引.md`（索引不是原文，不得单独充当闭合证据）。
