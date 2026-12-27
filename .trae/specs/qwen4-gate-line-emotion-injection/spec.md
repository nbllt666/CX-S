# Spec：qwen4-gate-line-emotion-injection（Qwen 门控线情绪注入）

- change-id：`qwen4-gate-line-emotion-injection`
- 状态：**S0–S2 草稿（待 GN-004 审查后定稿；实现未开始）**
- 日期：2026-12-27
- 人类裁决：2026-12-27 选 C（换机制）+ 纠正「我之前明确说过走门控线！（成功案例也是门控线）」+「qwen3.5 到 qwen4 都适配门控加」
- 前置：旧 `measure-v2-and-inject-paths` T15/T16 已闭合（Qwen3.6 单流加性线阴性，不翻案）；`expand-emotion-directions-171` T8 产出 `qwen4_injection_protocol.md`（门控线设计稿，§7.1 明言「本轮不实现」）。

## 一、不可变边界（全任务硬约束）

- 不 promote；106 保持 `status=draft`、`injectable_directions=0`；不扩 106；106 行为层验收结论不因本任务自动翻案。
- 不改 `public/`、`.trae/rules/`、`AGENTS.md`、`registration.json`、Q2-A 阈值/rubric（`ba-3axis-v1`）、旧预注册 v1–v4、旧 106 表/calib/`behavior_prompts_v3*.json`。
- `vendor/strata/engine`（q4lite / steer）改动必须先过本 spec + GN-004；每处改动配「备份 + patch 文件 + 重建日志 + `gate=0` bit-exact 回归 + 单测」。
- `include/cx_steer/steer_types.hpp` 与 `cx_steer/` 协议侧改动同样须备份 + patch + 回归 + 单测 + GN-004；若触及 `public/` 契约（如 `public/interface_stub/cx_steer/*.pyi`）须走 s0601 + 人类授权。
- 预注册必须先于正式采集；停损/硬约束触发必须停批、不判分、另写预注册；严禁事后改判据。
- 最终验收权归人类；在预注册验收通过前不宣称行为效应。

## 二、背景与已核对事实

1. 旧 106 两阶段（Stage1 n=30，Stage2 n=60，23 条件）实际运行在 **Qwen3.6-35B-A3B W4A16 单流 + STEER 加性**上：Stage1 Q2-A 0/87、Stage2 主判据 0/10、`pass=false`、仅 084/033 两弱线索；两阶段已闭合、不翻案。
2. 人类口径（本 spec 需求前提，非已独立验证结论）：**Qwen3.5 到 Qwen4 都适配门控加**；成功案例亦为门控线。Qwen4 混合注意力架构下情绪注入必须门控层乘法、禁止 KV 硬加；「硬加（残差平移 / KV 硬加）在门控架构上过几层即被稀释」属 2026-12-13 人类指示与设计稿机理推断，**尚未在 Qwen4 上独立实测**（T3 标定验证）。
3. 门控线协议（设计稿，[qwen4_injection_protocol.md](../expand-emotion-directions-171/qwen4_injection_protocol.md)）：每层 2 个 HC 模块（attn / mlp）×4 条残差流 = 8 个标量偏置 δ_s 加到该 HC 模块 `inject` logits：`w_s = 2σ((inject_s + δ_s)/4)`；安全边界 `w_s∈[0.2,1.8]`（|δ_s|≲1.0，δ_max 默认 1.0 待实测）；decode-only；会话级稳定；`δ=0` 时逐位恒等（gate=0 bit-exact）；关闭 MTP；A10 绑定（rid/hash/deadline）保留；审计记录 δ_s 与 `w_s` pre/post（不再有 `p_pre/p_tgt` 语义）。注：`cache_salt` 是设计稿服务器线（vLLM）术语；单卡 q4lite 无该字段（q4_serve 为 resident prefix reuse + `bypass`），其等效处理（禁用/重置 prefix reuse 或新增注入指纹隔离）在 T0/T2 定。
4. 本机资产在盘：`data/models/Qwen4-35B-A3B-Balanced.strata`、`Qwen4-35B-A3B-PLE-Q4.gguf`、`Qwen4-35B-A3B-MTP.strata`、`tokenizer_qwen4`、`configs/models/qwen4_wsl.yaml`（`n_streams: 4`）、`build/engine/strata-q4-lite`（44,857,144 B，2026-12-20 12:27）；`build/engine/build-q4lite` 在。
5. 源码落点（已核对）：`q4_engine.cu` L696–711 `f_hc_read` 产出 `I.raw`（inject logits `[N][hc]`；`hc_read_fused(... I.raw ...)` 或 `gemv_dense(hw.inject, I.rot, N, I.raw, c.hc, st)`）；L712 `f_inject` → `q4_glue.cu::hc_inject_kernel`：`wgt = 2·sigmoid(raw[t*hc+c]/hc)`（hc=4，与协议公式一致）；`run_layer` L956–998（attn：`f_hc_read(hc_attn)`→mixer→`f_inject` L972；mlp：`f_hc_read(hc_mlp)`→`f_moe`→`f_inject` L991）；L995 `steer_inject_layer` 为现有 **path-B 加性注入**（门控线不用）；解码快路径在 `steer_now` 时禁 CUDA graph 走 eager（L852），门控线可沿用 eager。
6. 协议缺口（已核对）：`steer/steer_protocol.h` 的 `InjectUnitPOD`（`include/cx_steer/steer_types.hpp`，64B 固定布局）是「方向表索引 `dir_slot` + α/g 标量 + 4 流 `write_weight` + clamp/role 字段」，**没有 δ 字段**；需协议扩展（并保持 v1 语义冻结与 64B 断言）。
7. 既有 Q4 探针资产：`data/generated/emotion171/q4_probe_vectors.npz`（120 故事 × 40 层 × 2048 f32，T4e 跨精度方向余弦用）、`q4_probes_120.tsv`、`q4_probes_120_manifest.json`、`option4/cot_source_2x2_q4.npz`、`option4/q4_dump_2x2/`。
8. 旧 106 方向表来自 Qwen3.6（方向提取依赖 BF16 权重；见 expand-emotion-directions-171 spec），行为验收在 Qwen3.6-35B-A3B-W4A16 vLLM 加性 STEER 上；**旧 106 方向表/calib 不得直接用于 Qwen4 门控线**（跨模型/跨精度）。
9. Qwen3.6 profile `n_streams=1`（无 hc 单流）；Qwen4 profile `n_streams=4` / `hc_lowrank=256`。本机 profiles 仅有 qwen3.6 / qwen4 / qwen3.8 legacy，configs/models 仅 qwen36 / qwen4，**无独立 Qwen3.5 档案**。按用户口径「qwen3.5 到 qwen4 都适配门控加」，T0 须核对 Qwen3.5/Qwen3.6 引擎内的门控落点（Qwen3.5 按同族 qwen3.6 profile/源码核对并记录证据；若无实体来源须显式记「当前不可判定」）后再定首期范围（首批载体以 Qwen4/q4lite 为准）。

## 三、目标（Goals）

- **G1 引擎门控注入（q4lite）**：在 Qwen4 HC 模块的 `inject` logits 上加 δ_s（decode-only），实现 `w_s = 2σ((inject_s+δ_s)/4)`；`gate=0` 或 δ 全 0 时逐位一致（不发 kernel）；关闭 MTP；单卡 prefix reuse 等效处理（禁用/重置或注入指纹隔离，T0/T2 定）；审计记录逐 token δ_s 与 `w_s` pre/post。
- **G2 协议扩展**：在 STEER v1 冻结语义上增量承载门控偏置（推荐新增独立 `GATE` 控制行，沿用 `GBIND` 先例；备选 STEER 可选字段）；旧 STEER/GBIND 消息行为不变；严格解析；错误码只追加；`GATE_OK/GATE_ERR` 回执；审计。
- **G3 δ_s 来源与标定**：定义「情绪方向 → 门控偏置」映射（候选 A：离线标定为每层每模块 4 维 δ，网关直接下发；候选 B：下发「方向 + c」由引擎现场投影）；在 Qwen4 上实测 `c→δ` 响应曲线、饱和段、`w_s∈[0.2,1.8]` 边界、层/模块范围（单层 vs 多层）；冻结映射口径。
- **G4 Qwen4 同精度方向资产**：在盘上 Qwen4 权重提取/校准情绪方向（不得复用 q36 W4A16 106 表）；5 词族 `leak_scan` 复扫 0 hit；随机 ≥3 种子 + 反向（δ→−δ）对照同批；随机种子预先写定。
- **G5 预注册与行为验收**：写新预注册（先于正式采集）；固定测量层沿用（`behavior_prompts_v3` s30/s60、`max_new=256`、`temperature=0+seed 0`、raw token ids、裁判 chat 模板 `enable_thinking=False`、rubric `ba-3axis-v1`、`judge_max_new=128`、shuffle seed 20261220、复评 10 条、Q2-A 阈值 `|Δ|≥1.0 ∧ 同向≥2/3·n ∧ 缺失≤5% ∧ >noise_floor+0.5` 不变）；停损/硬约束；分析（`analyze_measure_v2.py` 或等价）；报告。
- **G6 交付与闭合**：门控线结论单列（不翻案旧结论）；锚点（spec/tasks/checklist/变更文档/note/manifest/acceptance）同步；GN-004 交付前终审。

## 四、非目标（Non-Goals）

- 不训练基座/视觉塔；不做 LoRA/adapter；不改模型权重（若未来要学习式 δ 属新任务、需人类另行授权）。
- 不实现 1Cat-vLLM 服务器线（4×V100/TP4/NVFP4）——本机无环境，仅作对照记录。
- 不把 qwen3.6 加性批的 106 阴性翻案；不 promote、不扩 106、不改阈值/rubric/旧预注册/106 表/calib/prompts。
- 不做 prefill 注入、不做 KV 硬加、不做门控门控以外的注入形态（首期）。
- 不宣称行为效应（预注册验收通过前只称「候选信号」）；不宣称 zero-shot 判定效果。

## 五、关键设计决策（S2 冻结前必须定）

| 编号 | 决策 | 候选 / 倾向 |
|---|---|---|
| D1 | 首期载体 | 本机 `strata-q4-lite`（Qwen4 4 流 hc，落点已确认）；T0 核对 Qwen3.5/Qwen3.6 门控点，若存在则纳入同线（记证据）；若 q36 确无门控（profile n_streams=1），则首期仅 Qwen4，Qwen3.6 加性线不改、不翻案 |
| D2 | 协议形态 | 推荐新增 `GATE` 行：`v/request_id/enabled/n_streams(4)/hidden(2048)/delta[L][2][4]`（或 `gate_units` 列表）+ `bounds[0.2,1.8]` + `audit`；沿用 GBIND 的独立解析/错误码只追加；旧 STEER v1 字节兼容。备选：STEER 追加可选 `gate` 字段（T1 核对旧解析器未知字段行为后定） |
| D3 | 方向→δ 映射 | 候选 A（离线标定/投影→网关下发 4 维 δ；首选，可控、易审计）vs 候选 B（下发「方向+c」引擎现场投影）；T3 实测后冻结并写入预注册 |
| D4 | 层 / 模块范围 | 先用标定探针在若干层 × {attn, mlp} 测 `Δw_s` 与行为响应，再冻结（单层优先或多层档），T3 定 |
| D5 | 安全与停损（数值化，T5 预注册冻结） | `w_s` 越界（<0.2 或 >1.8）计数 >0 → 整批停损（对应旧 clamp 规则）；|δ_s| 上界默认 1.0（调整须改预注册）；解析失败率 ≥5% / 审计缺失 >0 / gate=0 非恒等 → 停批、不判分；崩坏率沿用旧 v4 口径：baseline >5% 即停、累计注入 >5% 且累计行 ≥120 才停、单条件停损关闭（触发即停批、不判分、另写预注册） |

## 六、测量与验收（草；细节进预注册）

- 测量层不变（同旧 B5/106 协议，除注入形态外）：s30/s60 prompt 集、`SamplingParams(max_tokens=256, temperature=0.0, seed=0)`、raw token ids、`tok.decode(skip_special_tokens=True).strip()`、裁判 chat 模板 `enable_thinking=False`、`judge_max_new=128`、rubric `ba-3axis-v1`（rubric_text 逐字一致）、shuffle seed `20261220`、严格解析失败重试 1 次、baseline 前 `judge_repeat=10`、Q2-A 阈值不变。
- 门控线验收批：baseline（gate=0）+ 候选方向 δ + 反向 −δ + 随机 ≥3 条件同批；条件间串行、原子落盘、逐条件停损检查。
- smoke（先于正式批，不入结论）：计时、确定性、`gate=0` bit-exact、δ 响应 `Δw_s`、`w_s` 边界与越界计数、协议回执与审计。
- 分级沿用旧 Stage2 结构（主判据 + 随机 max 词特异 + 反向同轴翻号），全部在预注册里冻结、不得事后改；最终不 promote。

## 七、验收标准（AC）

- **AC1 协议扩展**：`GATE`（或 STEER 扩展）解析/回执/错误码单测 PASS；旧 STEER v1/GBIND 用例全过（回归）；q36/非 q4lite 收到 `GATE` 必须回 `GATE_ERR` 或明确拒绝（不得静默接受）并有单测。
- **AC2 引擎补丁**：备份 + patch 文件 + 重建日志齐；`gate=0` bit-exact 回归 PASS（同 prompt 输出逐 token 相等）；decode-only 生效（prefill 不注入）；gate 激活时 decode CUDA graph 路径要么禁用 graph 走 eager、要么 gate kernel 入图，并与 eager/gate=0 逐 token 对照；确认 Qwen4 全部目标 HC 模块 `hw.inject.p` 非空（否则校验/初始化 `I.raw` 后再加 δ）。
- **AC3 门控注入审计**：逐 token δ_s 与 `w_s` pre/post 落盘；`w_s∈[0.2,1.8]`；越界计数 0；缺失 0。
- **AC4 δ 标定**：`c→δ` 响应曲线、饱和段、层/模块范围、映射口径冻结并写入 spec/预注册。
- **AC5 方向资产**：Qwen4 同精度提取/复用口径、`leak_scan` 0 hit、随机 ≥3 种子 + 反向、calib/table sha 落盘。
- **AC6 预注册纪律**：预注册 mtime/ctime 早于正式采集启动；停损/硬约束全过（逐项 raw 落盘）。
- **AC7 正式验收批**：分析产出（pass/accepted、随机/反向对照、逐候选表）、报告落盘。
- **AC8 交付**：锚点/清单/manifest/acceptance 同步；public 契约校验 PASS；GN-004 终审通过或警示放行且 W 已处置。

## 八、风险与缓解

- **R1 映射可能仍无行为效应**：T3 先做小规模 `Δw_s`/响应 probe；若方向在门控流空间无对应，按 S1 备选（换投影/层范围/标定）修正后再决定是否进入正式批；不硬推。
- **R2 Qwen4 数值口径与 q36 不同**（quant/PLE/MTP）：严格 `gate=0` bit-exact 对照 + smoke 计时；不沿用旧假设。
- **R3 改动污染 v1 协议/旧引擎**：独立行/可选字段 + 回归单测 + 旧 GBIND/STEER 用例全过；vendor 备份+patch。
- **R4 停损触发**：`w_s` 越界、gate=0 非恒等、审计缺失、崩坏超阈 → 停批、不判分、重写预注册。
- **R5 时间/上下文**：不赶工；每阶段 GN-004 检查点；当前只到规划，不写代码。

## 九、三段交接

| 段 | 内容 |
|---|---|
| (1) 工程过程 | 2026-12-27 21:43 准备稿与偏差复盘 → 22:00–22:10 写本 spec 三件套（tasks/checklist 同目录）→ GN-004 审查 `b4bf2495-f755-40bd-a200-d4ae5b9d7dff` 警示放行（W-1..W-13）→ W 文本项已随批修订；未写代码、未启动 GPU。 |
| (2) 交接状态 | S0–S2 草稿（待 GN-004 审查）；实现/标定/预注册/采集 = **未开始（未闭合）**；旧 T15/T16 保持已闭合。 |
| (3) 最终结果 | 三件套落盘；关键结论：门控线落点存在（q4lite `hc_inject` 与协议公式一致）、协议有缺口（无 δ 字段）、δ 映射未定；无代码/资产改动。 |
