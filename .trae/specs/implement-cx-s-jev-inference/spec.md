# CX-S 类 JEV 推理层 + 契约缺口修复 Spec（变更号：implement-cx-s-jev-inference）

> 状态：**已闭合（2026-12-26；GN-004 初审 `5fa22991-1e11-4635-9505-724f100a3b4d` 阻断 B1–B4/W1–W10 → 复审 `bf24f1e8-b10e-419a-86da-aa9e271cbb75` 警示放行 → 实现完成，交付前终审 `f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行、无 SOFT_BLOCK，W1–W7 已处置；待人类最终验收）**
> 触发：用户 2026-12-26 指令「检查契约有但实际上未实现的特性」→「实际上连类jev推理都没有，继续查，然后修复，spec，本次任务允许agent并发上限为5」。
> 上游契约（只读，均不改动）：
> - `public/schema/motivation_v2.schema.json#/definitions/{jevQuestion,jevResult}`（`additionalProperties:false`、三型 `allOf` 必填差异、noul `probabilities{yes,no}`、`instructions.maxLength=4000`）
> - `public/schema/motivation_v2_ext.schema.json#/definitions/{appraisalCreatedPayload,steerAck}`
> - `public/config_template/motivation_v2_config.schema.json`（CX-S 独占配置契约，含 `probability_sum_tolerance` 默认 1e-5，**要求实现与测试从 config 读取该值，禁止硬编码**）
> - `.trae/specs/implement-motivation-affect-engine/contracts/core/motivation_v2.pyi`：`JevJudge` Protocol（`async decide(question, *, vision_handle=None) -> dict`）
> - `.trae/specs/implement-motivation-affect-engine/contracts/design/t6_jev_questions.md` + `t6_question_bank.json`（24 问 / 3 文本替代句 / 受限评价 schema / 评分口径，**draft-preview 数据，非 public 契约、不具验收效力**）
> - `.trae/specs/implement-motivation-affect-engine/contracts/core/errors.md`：`jev_unavailable`(503, `same_request_limited`)、`jev_invalid_output`(D-15 内部层 200+degraded / 对外 provider 502)、`visual_tap_unsupported`(409)

## Why

1. **契约有判定协议，但 CX-S 没有任何评价器实现**：`motivation_v2.pyi` 定义了 `JevJudge.decide(question, vision_handle)` 与三条错误码，但全仓 `cx_serve/cx_steer/cx_calib/tools` 中没有任何实现类或端点；`affect_free.py` 只做「已产出的 free 判定 → 目录映射」，不产生判定。结果是 `/v1/affect/decision` 只能吃外部给的 `state/episode`，没有从观测文本到 `appraisal` 的推理路径。
2. **T6 设计草案已把结构口径写死，但实现状态是「未开始」**（`t6_jev_questions.md` §13 交接表）。本次以 **规则型（rule-based）类 JEV 推理** 落地 `JevJudge` 协议：确定性、无外部模型调用、无随机、无本地时区依赖；`elapsed_ms` 通过**构造注入时钟**（缺省 `time.perf_counter`）得出。**能力边界声明（GN-004 W10）**：词法启发式是协议层替身，不等价于 T6 要求的模型语义评价，不声称准确率，也不构成 2026-12-12「小模型不能替代 35B 验收」裁决中的验收结论；AC-12 不因此闭合。
3. **上一轮契约缺口审计（2026-12-26）确认的两处缺陷随本轮一并修复**：
   - `PrecheckService._compile` 捕获基类 `ContractError` 时把 `ServiceError`（如 `a10_unavailable` 409）改写为 422 `motivation_event_invalid`，违反 `errors.md` 逐码状态；
   - `public/config_template/motivation_v2_config.schema.json` 无任何 loader 读取，`affect` 服务在 `service.yaml`（`additionalProperties:false` 且无 `affect` 字段）下恒以空配置装配 → `cx_agent_mapping` 等无法配置。
4. **不做/登记项**（本轮明确不纳入，避免越权与破坏性改契约）：`public/` 零改动；不改 `vendor/strata` 与模型启动参数（`--gbind`）；不接 T9b 引擎 bind / `FirstTokenGate`；不改 `capabilities()` 既有字段语义（现有测试冻结 `tap/visual.supported=true`、`ac14_proven==bind_ack`）；不改 `usage.steer_ack` 6 字段旧 direct 形态；不实现视觉影响权重、删除重试调度、`motivation_dynamics` 动力学。

## 目标与验收

- **G1 类 JEV 推理核心**（`cx_serve/jev.py`）
  - 实现 `JevJudge` 形状的 `RuleJevJudge(clock=None).decide(question, *, vision_handle=None)`（async）。
  - 支持 `choice` / `score` / `noul` 三型；输出严格符合 `motivation_v2.schema.json#/definitions/jevResult`（jsonschema 校验通过）。
  - 概率键集合 == 候选短语逐字集合；`|Σp−1| ≤ tolerance`，**tolerance 从 `affect_config.probability_sum_tolerance(config)` 读取（配置文件值优先，缺失时从 public config schema 的 `probability_sum_tolerance.default` 读取，禁止在实现/测试中硬编码独立副本）**；`choice` 为候选短语且与规范顺序 argmax 一致（平局取规范下标最小）；noul 平局取 `no`；score `E` 用 `Decimal` `ROUND_HALF_UP` 保留 6 位。
  - 确定性：同一 question + 观测 + 固定时钟（`RuleJevJudge(clock=lambda: 固定值)`）→ jevResult 逐字段相等。
  - 来源诚实：`model_revision="rule-based/jev-lite@v1"`、`head_version="rule-head-v1@uncalibrated"`、`prompt_version="t6-prompt-v1"`、`calibration_version=null`、`temperature=1.0`、`probabilities_source="rule"`。
- **G2 受限 appraisal 组装**
  - `appraise(observation_text)`：跑 24 题库 → 15 非图像题直接判定 + 9 图像题中 3 题（`q-c07/q-n04/q-s04`）按 T6 §8.2 走文本替代句（`q-c07-t`/`q-n04-t`/`q-s04-t`，jevResult 标 `degraded=true`、`degraded_reason="schema_mismatch"`、`probabilities_source="rule"`，`surrogates` 显式映射并标 `excluded_from_24=true`）+ 6 题 `skip`（`visual_evidence_absent`，不产出判定、不伪造中性）。
  - 覆盖口径（GN-004 W2/W12）：`coverage = {"total": 24, "executed_direct": 15, "surrogate": 3, "skipped": 6}`；**不使用「executed=18/24」**，替代句不计入 24 问执行数。`jev.results` **只含 15 条直接判定**（非图像题）；替代句放在 `jev.surrogates`，元素形状 `{"for": "q-c07", "question_id": "q-c07-t", "excluded_from_24": true, "result": <jevResult>}`（`result` 必填，单独通过 `jevResult` schema）；`jev.skipped` 为 6 条 `{"question_id","reason":"visual_evidence_absent"}`。
  - 输出 `appraisal` 严格通过 `t6_question_bank.json#/appraisal_restricted_schema`；递归扫描禁止键（来自 schema `x-forbidden-keys`）命中即内部不变量失败（按 D-15 内部层降级处理，见 W1 承载）。
  - 无任何词法证据时（GN-004 W15）：`goal_state="unknown"`、`confidence=0.0`、`reason` 说明"未命中可观察线索"，**不得**落成中性；`projection=null`（不得由 `valence=0` 推出 `neutral=1.0`）；`need_relevance` 恒输出全部 8 个 need 键（值 ∈[0,1]，0.0 表示"已评价为无词法线索"，不是省略未评价，满足 minProperties=1，GN-004 W3）。
  - 有词法证据时 `projection` 为对象：`positive=clamp(valence,0,1)`、`negative=clamp(-valence,0,1)`、`neutral=clamp(1-pos-neg,0,1)`，三者和为 1（用同一 tolerance 断言）；`projection=null` 只出现在无证据分支。
- **G3 服务装配与端点**
  - `AffectServices` 新增 `jev_judge`（缺省 `RuleJevJudge()`）、`jev_bank_path`、惰性 bank、`jev()`、`appraise()`；既有方法签名不改。
  - 新增 `POST /v1/affect/jev`（鉴权同其他管理端点）：`{question, observation_text, vision_handle?}` → `jevResult`。
    - 端点入口 `observation_text` 缺失/空或 `question` 非法 → 422 `motivation_event_invalid`；内部 `decide()` 缺 `[观测]` 标记 → 503 `jev_unavailable`（分层口径，GN-004 W1a）。
    - 图像题或传入 `vision_handle`（本评价器无视觉能力）→ 409 `visual_tap_unsupported`。
    - 题库缺失/不可读 → 503 `jev_unavailable`。
    - 内部不变量失败按 errors.md §1.1 D-15 **内部层承载**：返回 `200` + `jevResult.degraded=true` + `degraded_reason`（`out_of_range` 概率问题 / `schema_mismatch` 结构或禁止键问题）+ `probabilities_source="fallback"`；**不以 HTTP 错误抛 `jev_invalid_output`**；对外 provider 层 502 映射不在本 spec 范围（GN-004 W1b）。边界理由（GN-004 W17）：`/v1/affect/*` 是 CX-S 内部管理面端点（非 OpenAI 兼容 provider 层、不面向外部客户端透出），按 errors.md §1.1 属"内部评价层"承载；对外 provider 的 502 映射归 CX-O/provider 层，不由 CX-S 构造。
  - 新增 `POST /v1/affect/appraise`：`{observation_text, include_decision?, state?, knob?, context?, config?}` → `{appraisal, projection, jev:{results, skipped, surrogates, coverage}, degraded, degraded_reason?}`；`include_decision=true` 时以 `appraisal` 合成 `episode={valence, arousal, confidence, speaker:"ai"}` 调既有 `decide()`，响应追加 `decision`。内部不变量失败 → `200` + `appraisal=null` + `projection=null` + `degraded=true` + `degraded_reason="schema_mismatch"`（D-15 内部层承载）。
  - 错误一律走 `affect.ServiceError` 版本化信封（`error_code/message/retry/trace_id/details`）。
- **G4 契约缺口修复**
  - `_compile`：`ServiceError` 原样透传（`a10_unavailable` 保持 409），不再被 `ContractError` 捕获改写为 422。
  - 新增 `cx_serve/affect_config.py`：`load_affect_config(path=None)` 读取 `configs/motivation_v2_config.json`（参数或环境变量 `CX_AFFECT_CONFIG` 指定）；**文件存在时按 `public/config_template/motivation_v2_config.schema.json` 校验并按 schema `default` 补全缺失字段**（rules-3 §3.2 auto_fill，GN-004 W6；无 `default` 的键 `enabled_ref`/`auto_start_ref` 跳过不补；`policy_benchmark` 的 `{}` 默认按深拷贝处理）；文件缺失返回 `{}`（不阻断启动、保持既有空配置行为）；非法 JSON / schema 不符抛 `AffectConfigError`（启动失败，fail-closed）。另提供 `load_affect_config_explicit(path=None) -> (filled_config, explicit_keys)` 与 `probability_sum_tolerance(config)`（配置值优先，否则读 schema default）。
  - `_build_affect_services`：以配置文件为底、`service_config.affect`（若为 mapping）覆盖；**只映射配置文件里显式出现的键**（用 `explicit_keys`；`service_config.affect` 中的键视为显式）——因此写入 `{}` 的配置文件不会把 `DEFAULT_KNOB_POLICY.max_delta_per_min=0.2` 放宽到 schema 默认 `0.5`（GN-004 W14）。已落地映射键：`cx_agent_mapping`、`intent_ttl_s`、`a10_cache_ttl_s`、`decision_join_budget_ms→join_budget_ms`、`intent_max_delta_per_min→knob_policy.max_delta_per_min`、`request_cache_ttl_s→retention.request_cache_ttl_s`、`visual_latent_retention_h→retention.visual_latent_ttl_s`（小时→秒，**仅设置时长**）；**不把任何配置键映射为 `retention.visual_latent_enabled=true`**——该闸只能由显式配置键 `retention.visual_latent_enabled: true` 开启，隐私授权边界不变（GN-004 B4）。未消费键在文档中登记，不伪造消费。

## 设计要点

### A. 观测文本 → 词法特征（确定性、纯函数）

- `[观测]` 约定：`build_jev_question(question, observation_text, ...)` 展开 `instructions` 模板占位符（`{candidate_block}`、`{output_contract_choice|noul|score}`）后追加 `\n[观测]\n<文本>`；`decide()` 从最后一个 `[观测]` 标记后截取观测文本（缺失/空 → `jev_unavailable` 503）。`instructions` 展开后 > 4000 抛 422（对齐 `jevQuestion.instructions.maxLength=4000` 的内部防御）。
- 词法表（中文关键词计数）：正向/负向、高/低唤醒、高/低控制、高/低确定、8 个 need 线索词；标点特征（`!`/`！` 提唤醒、`?`/`？` 提 curiosity、换行/逗号提信息密度）。
- 归一化：`valence = clamp((pos−neg)/scale, -1, 1)`；`arousal/control/certainty/need ∈ [0,1]` 用饱和函数 `hits/(hits+1)` 再按极性合成；全部用排序后的固定遍历顺序累加，保证 float64 复现。
- 候选侧特征：同一词法表作用于候选 `value + description`，得到候选 cue 向量；候选得分 = 观测特征与候选 cue 向量的归一化点积 + 字符二元组重叠率（固定权重/缩放，score 前减 max 做数值稳定 softmax）。观测无线索时各候选 logits 相等 → 分布均匀且平局规则生效。
- 不引用外部模型/网络/随机数；`RuleJevJudge(clock=...)` 构造注入时钟，缺省 `time.perf_counter`；`elapsed_ms = max(0.0, round((t1−t0)*1000, 3))`。

### B. `jevResult` 数值口径（对齐 T6 §5）

- `choice`: `choice=argmax(p)`（规范顺序，多最大取最小下标）；`confidence` 由规则证据强度计算（非 `max(p)` 冒充），head 未标定。
- `noul`: `probabilities` 键恒为 `{"yes","no"}`（来自候选短语，候选缺 yes/no 或数量≠2 判输入非法 422）；`choice = "yes" if p_yes > p_no else "no"`（相等取 `no`）。
- `score`: `E_raw = Σ(k·p_k)`（k 为规范下标）；`E = float(Decimal(E_raw).quantize(Decimal("0.000001"), ROUND_HALF_UP))`；`score_expected=E`。
- 降级：文本替代句判定结果标 `degraded=true` + `degraded_reason="schema_mismatch"` + `probabilities_source="rule"`；其余正常结果 `degraded=false`、`probabilities_source="rule"`（来源诚实，不写 `model`）。内部不变量失败时（概率越界/归一化失败/禁止键/结构不符）返回 `degraded=true` + 对应 `degraded_reason`（`out_of_range`/`schema_mismatch`）+ `probabilities_source="fallback"`，概率使用确定性规范序衰减先验（`p_k ∝ 1/(k+1)` 归一），不使用均匀分布。
- 构造期断言：键集合相等、归一化按读取的 tolerance、无自由文本/禁止键；失败转上述降级结果（内部层），不抛出自由文本。

### C. 图像题与 skip（对齐 T6 §8.2 / §15）

- 题库 `question_meta.requires_calibration=true`（9 题）视为图像题；`RuleJevJudge` 无视觉能力：
  - `/v1/affect/jev` 直接问图像题或传入 `vision_handle` → 409 `visual_tap_unsupported`；
  - `appraise()` 编排：有文本替代句的 3 题（`q-c07/q-n04/q-s04` → `-t` 题号，`surrogates` 映射并 `excluded_from_24=true`）；其余 6 题进 `skipped=[{question_id, reason:"visual_evidence_absent"}]`；不产判定、不写中性。
- 覆盖率固定：`{"total":24,"executed_direct":15,"surrogate":3,"skipped":6}`；响应显式给数，不把替代句冒充原题答案。

### D. 端点契约（新增，向后兼容）

```
POST /v1/affect/jev
  req : {"question": jevQuestion, "observation_text": str, "vision_handle": str|null}
  res : 200 jevResult（严格符合 public schema 定义；内部不变量失败时 200 + degraded=true）
  err : 422 motivation_event_invalid | 409 visual_tap_unsupported | 503 jev_unavailable

POST /v1/affect/appraise
  req : {"observation_text": str, "include_decision": bool=false,
         "state": {...}|null, "knob": ..., "context": {...}, "config": {...}}
  res : 200 {"appraisal": <受限评价>|null, "projection": {positive,negative,neutral}|null,
             "jev": {"results": [15 × jevResult], "skipped": [{"question_id","reason"}],
                     "surrogates": [{"for","question_id","excluded_from_24":true,"result":jevResult}],
                     "coverage": {"total":24,"executed_direct":15,"surrogate":3,"skipped":6}},
             "degraded": bool, "degraded_reason"?: str,
             "decision": {...}?}   # include_decision=true 且未降级时存在
  err : 422/409/503 同上（内部不变量失败走 200+degraded，不抛 jev_invalid_output 错误）
```

### E. 配置加载（G4）

- `configs/motivation_v2_config.json` 为可选文件；仓库内**不**新建默认文件（避免臆造配置）。
- 校验用 `jsonschema.Draft7Validator`；文件存在时用 schema `default` 补全缺失字段（auto_fill），缺失文件返回 `{}`。
- 与 `service.yaml` 关系：`service.yaml` 仍按既有契约（不新增 `affect` 字段，不改 public）；配置文件只承接 `motivation_v2_config.schema.json` 已声明的键。
- 未消费键登记（本轮不映射，GN-004 W16）：`schema_version`、`mode`、`visual_influence_enabled`、`visual_single_weight_max`、`visual_total_weight_max`、`visual_half_life_s`、`visual_cosine_min`、`visual_nrmse_max`、`temporary_file_ttl_h`、`deletion_slo_target_s`、`deletion_retry_interval_s`、`policy_benchmark`、`steer_enabled`、`cx_s_admin_api_key_env`、`allow_non_loopback`（后两键由 `service_config` 读取，不由本配置文件消费）、CX-O 侧键（`enabled_ref`/`auto_start_ref`/`prompt_context_enabled`/`tts_enabled`/`out_of_order_watermark_ms`/`event_buffer_max`/`event_retention_days`/`cx_s_base_url`）。

### F. 题库依赖与边界（GN-004 W7）

- 默认题库路径：`<repo>/.trae/specs/implement-motivation-affect-engine/contracts/design/t6_question_bank.json`；该文件自述 `draft-preview / 非契约 / 不具验收效力`——本 spec 仅以它作为**数据源**（24 问、替代句、`question_meta`、受限 schema），不把其当验收契约；`jev_bank_path` 配置/参数可覆盖；部署环境若不携带 `.trae/specs`，端点按 `jev_unavailable` 503 fail-closed，不提供内置伪造题库。

## 非目标 / 明确不改

- 不改 `public/`（含 `BASELINE.json`）；不改 `.trae/rules/`；不改全局 `AGENTS.md`。
- 不改 `cx_calib`、`cx_steer`、`vendor/strata`、模型配置 yaml；不启动/占用 GPU（当前有 ABCD 诊断在跑）。
- 不改 `AffectServices` 既有方法签名与现有 6 端点行为；不改 `capabilities()` 字段语义。
- 不做真实 GGUF choice-token / HF Pointer 头 / 外部 LLM 调用（无 GPU 与外部服务），只做确定性规则型类 JEV。
- 契约覆盖登记（GN-004 W20）：新增对外接口（`AffectServices.jev/appraise`、两条路由、`cx_serve/jev.py`、`affect_config.py`）本轮未落 `public/interface_stub/`（public 零改动）；**列为待人类授权的后续项**（s0601 新增 stub + BASELINE 更新）。

## 验收标准

- AC-1：`python tools/check_public_contracts.py` PASS（27 文件）；`public/` 文件树 sha256 与任务起点一致，复算口径固定为「按**相对仓库根**的 posix 路径（含 `public/` 前缀，如 `public/schema/...`）升序遍历 `public/` 下全部文件，依次 `sha256.update(relpath.encode('utf-8')); sha256.update(file_bytes)`，起始值 `eda4abc2d94db5256fdaccf8b9452d5c5b41f2245f726004d504523b5711885d`（66 文件）」。
- AC-2：新增 `tests/test_cx_serve_jev.py`、`tests/test_cx_serve_jev_routes.py`、`tests/test_cx_serve_affect_config.py` 全过；既有 `tests/test_cx_serve_affect*.py`、`tests/test_affect_*.py`、`tests/test_cx_steer_affect.py` 不回归（GN-004 W9）。
- AC-3：24 题库全部可通过 `jevQuestion` 校验；`appraise()` 覆盖恒为 `24/15/3/6`；15 直判 + 3 替代的每个 jevResult 通过 `jevResult` schema；`appraisal` 通过受限 schema 且无禁止键。
- AC-4：同输入两次调用（固定时钟）逐字段相等；tolerance 来自配置/schema default（非硬编码副本）。
- AC-5：`_compile` 缺编译器时预检返回 409 `a10_unavailable`（非 422）。
- AC-6：`load_affect_config` 缺失文件返回 `{}`；合法文件校验通过并按 schema default 补全（跳过无 default 键）；非法 schema 抛 `AffectConfigError`；`_build_affect_services` 只消费显式键（空对象文件不放宽 `knob_policy.max_delta_per_min`）、能消费已列映射键且不隐式开启 `visual_latent_enabled`（默认仍 False，未授权行为不变）。
- AC-7：`.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md`、`current-note.md` 七字段、本 spec 三件套更新完成；GN-004 终审无阻断。

## 不变量

- INV-1：概率键集合 == 候选短语集合；`|Σp−1| ≤ tolerance`（tolerance 来自配置/schema default）；无自由文本进概率。
- INV-2：不伪造视觉能力（图像题 skip / `vision_tap_unsupported`）；skip ≠ 中性；替代句不冒充原题答案。
- INV-3：降级事件（替代句 / 内部不变量失败）显式 `degraded=true` + `degraded_reason` + `probabilities_source`（`rule`/`fallback`），不写 `model`。
- INV-4：`jevResult` 不含 layer/kappa/alpha/units/vector 等禁止字段（`additionalProperties:false`）。
- INV-5：不修改 `public/`、`vendor/strata`、模型配置；不改现有端点响应形状；不隐式开启隐私授权闸。

## 三段交接

### (1) 工程过程

1. 2026-12-26 契约缺口审计（5 个并发调查 subagent，见 tasks.md 台账）：确认 `JevJudge` 协议无实现、`affect` 配置恒空、`_compile` 错误码改写等缺口。
2. 落盘本 spec 三件套 → GN-004 初审 `5fa22991-1e11-4635-9505-724f100a3b4d` 阻断（B1–B4 / W1–W10）→ 逐项修订三件套并落盘分析文档 → GN-004 完整复审 `bf24f1e8-b10e-419a-86da-aa9e271cbb75` **警示放行（无 SOFT_BLOCK）**，残留 W11–W21 已处置。
3. 实现 T3a（`cx_serve/affect_config.py`）→ T1（`cx_serve/jev.py`）→ T2（`AffectServices.jev/appraise` + `app.py` 两路由）→ T3b（`_compile` 透传 + `RETRY_BY_CODE` + 配置合并）→ T4（3 新测试 38 passed、相关回归通过、`check_public_contracts.py` PASS、public 树 sha 一致、documents/note 更新）。
4. GN-004 交付前终审 `f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行（无阻断、无 SOFT_BLOCK）→ 处置 W1–W7 → 复跑 38 passed。

### (2) 交接状态

| 项 | 状态 |
|---|---|
| 调查 / spec 三件套 / 分析文档 | 已闭合 |
| T3a / T1 / T2 / T3b / T4 | 已闭合 |
| GN-004 阶段检查点 / 交付前终审 | 已闭合（`f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行，W1–W7 已处置） |
| 人类最终验收 | 当前不可判定（待人类验收） |

### (3) 最终结果

- 产出：`cx_serve/jev.py`、`cx_serve/affect_config.py`、3 个新测试文件（19/11/8=38 passed）；修改 `cx_serve/affect.py`、`cx_serve/app.py`；变更文档 `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md`（status=已完成）。
- 验证（主线程 17:05 复跑确认）：3 新测试 **38 passed**；相关回归（`tests/test_cx_serve_affect*.py`、`tests/test_affect_*.py`、`tests/test_cx_steer_affect.py`）**207 passed**（10 文件；加新 3 文件 19+11 后 12 文件合计 237）；`python tools/check_public_contracts.py` **PASS（27 文件）**；`public/` 树 sha256 = `eda4abc2d94db5256fdaccf8b9452d5c5b41f2245f726004d504523b5711885d`（66 文件，与起点一致）；GN-004 终审警示放行。
