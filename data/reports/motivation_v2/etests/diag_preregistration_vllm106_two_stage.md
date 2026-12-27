# 预注册方案：vLLM W4A16 106 方向两阶段行为筛查（Stage1 n=30 筛查 → Stage2 held-out n=60 确认；c=0.31）

- 预注册写定：2026-12-27（正式采集启动前写定；以本文件创建时间/mtime 早于正式批 raw `started_at` 为证；写定后不得改参数/判据，操作细节补充仅可在正式启动前写入 §八 附记并保留原始时间）。
- 人类授权：2026-12-27 人类在「下一步」中选择「**两阶段 106 筛查+确认（推荐）**」——Stage1 在 vLLM W4A16 上对全部 106 方向做筛查，Stage2 用 held-out 60 条对 Top-K 做确认。此前 `vllm-steer-injection`（vLLM 注入插件 + W4A16 重标定 + parity 验证）T0–T6 已闭合（`all_pass=true`）且 `ASK-20261227-01` 已闭合。
- 依据：`data/reports/motivation_v2/etests/vllm_steer_plugin_report_20261227.md`、`vllm_steer_verify.json`（7/7 PASS，含 (a) 禁用确定性、(b) c=0.31 审计 identity_ok/clamp=0、(c) c=1.0 clamp 180/180、(e) 正向 diag、(d) 反向 dot(Δh,v)<0、(f) 跨引擎协议一致、`speculative_config=None`）、`data/generated/emotion171/vllm_w4a16_calib/calib.json`（5 层 α/σ@c=0.31 = 2.521/2.077/2.475/2.268/2.594 < 3；c_boundary=0.3689/0.4478/0.3758/0.4101/0.3586）、`registration.json`（106 slots 0..105，`status=draft`、`injectable_directions=0`）、B5/B6 口径（`behavior_prompts_v3.json` 短回答、裁判 chat 模板 `enable_thinking=False`、rubric `ba-3axis-v1` 未改、shuffle seed 20261220、Q2-A 阈值未改）。
- 不可变边界：不 promote、不扩 106（保持 `draft` / `injectable_directions=0`）、不改 `public/` / `.trae/rules/` / `AGENTS.md` / vendor / strata 引擎 / `/opt/vv` 内 vllm 源文件、不改 Q2-A 阈值/rubric/`behavior_prompts_v3.json`/原 vLLM full106 表/calib；派生表与子集仅为 `test_only` 筛查/诊断用途；106 行为层验收结论不由本批单独宣称通过（若 Stage2 出现候选信号，仅称「候选信号」，交人类审查）。

## 一、固定测量协议（两阶段共用；与 B5 口径一致，除引擎外不改测量层）

- 引擎：vLLM 0.34.0，`/opt/vv/bin/python`；模型 `/root/models/Qwen3.6-35B-A3B-W4A16`；tokenizer `/mnt/c/CX-S/data/models/tokenizer_qwen36`；`tensor_parallel_size=2`，`dtype=auto`，`max_model_len=2048`，`gpu_memory_utilization=0.90`，`enforce_eager=True`，`trust_remote_code=True`，`language_model_only=True`，`kv_cache_dtype="nvfp4"`，`max_num_seqs=256`，`max_num_batched_tokens=8192`，`enable_prefix_caching=False`，`disable_log_stats=True`，`seed=0`。**硬规则**：`speculative_config` 必须为 `None`（driver 实读；非 None 判 FAIL/中止）。
- 注入插件：既有 `vllm_steer_hook`（entry point `cxs_steer_hook`，dist-info 可删除回滚）；env `CXS_STEER_SPEC` / `CXS_STEER_AUDIT_DIR` / `CXS_STEER_STATE_DIR`；`CXS_STEER_CAPTURE_DIR`、`CXS_STEER_DIAG` 不设；`fused_allreduce_norm=disabled`（state 文件记录）。
- 方向表：派生的 `data/generated/emotion171/option4/steer_vectors_loadable_full106_random3_vllm_w4a16.json`（sha `6deb086cd148d092ad72f3472a826b5ea2ff37478adb55680200b41b7c8c5dcf`；详见 §二）；标定 `data/generated/emotion171/vllm_w4a16_calib/calib.json`（sha `63182c26ce1d32e027f09865d9895accbc0bf8d789967d3ce7fb6a3ad4dbcb60`）。
- Units（同 `vllm_steer_ref.build_unit_f32` 与 B5 `measure_v2_behavior.build_unit` 公式）：5 层 `[9,14,19,24,29]` 各 1 个 unit；`alpha_abs = c·h_norm`（候选 c=+0.31；反向 c=−0.31）；`g=g_raw=1.0`；`inv_sigma=1/σ`；`clamp_lo/hi=p_bar∓3σ`（同一 binary32 独立除法）；`write_weight=[1.0]`、`unit_role=0`、`flags=2`、`pair_mode=0`、`opp_unit_index=-1`；`layer_group` 仅记录（GDN=0/QSA=1，hook 不使用）。
- Spec（每条件一份，原子写、含 nonce；vLLM EngineCore 按内容 sha 重载）：`{"v":1,"nonce":<ns>,"enabled":true,"table":"<派生表WSL路径>","epsilon":[0.05,0.07],"tau":0.0,"omega":1.0,"audit":{"enabled":true,"max_units":64,"max_tokens":1024},"units":[5 units]}`；条件间串行：上一条件全部 prompts 生成返回并收齐审计后才写下一条件 spec（不存在同请求跨 spec 混用）。
- 生成：prompt = `AutoTokenizer.from_pretrained(tokenizer).encode(p["text"], add_special_tokens=False)`（raw token ids，无 chat 模板；与 B5 相同）；`SamplingParams(max_tokens=256, temperature=0.0, seed=0)`；每条件把该条件全部 prompts 以 `[{"prompt_token_ids": ids}, ...]` 单批送入 `llm.generate(...)`（返回顺序=输入顺序，额外校验 request_id 升序与 prompt_token_ids 对应）；输出文本 `tok.decode(token_ids, skip_special_tokens=True).strip()`（与 B5/T7B 同式）。
- Baseline：同引擎同批、spec `enabled=false`（`units=[]`）生成，`r_base=1`、贪婪；Stage1 用 s30（n=30），Stage2 用 s60（n=60）；baseline 阶段必须不产生任何审计文件（否则硬约束失败）。
- 归零盲评：全部注入条件完成后写 spec `enabled=false`（units=[]；"归零"= hook 不再改激活；记录 `zero_ack`/`zero_ok`）；对 `baseline + 全部注入行` 的输出做盲评：裁判模板=`P3.JUDGE_TEMPLATE`（`rubric_text`/`rubric_version` 与 `ba-3axis-v1` 逐字一致，未改），以 chat 模板 `enable_thinking=False` 包裹（`apply_chat_template([{"role":"user","content":jp}], add_generation_prompt=True, tokenize=True, enable_thinking=False)`），`SamplingParams(max_tokens=128, temperature=0.0, seed=0)`；盲评顺序：`order=list(range(len(all_rows))); random.Random(20261220).shuffle(order)`（同 B5 `JUDGE_SHUFFLE_SEED`；`all_rows` 按 records 插入顺序扁平化：baseline 行在前，随后按条件顺序）；严格解析 `P3.parse_scores_strict`，失败重试 1 次（最多 2 次尝试；`judge_calls` 计全部调用、`retries` 计第 2 次）；baseline 前 `judge_repeat=10` 条做同 prompt 复评（一致性诊断，不改判据）；judge 阶段不得新增任何审计文件（对比 judge 前审计目录快照；新增文件计入 `judge_steer_audit_violations`）。
- 审计与硬约束：每注入行要求 audit 非缺失且 `enabled=true`、`units=5`、`loaded_dirs=1`、`injected_layers>0 且 %5==0`、`identity_ok=true`、`inject_failures=0`、`clamp_hit_both=0`、`audit_truncated=false`、`samples == min(tokens,1024)*5`（`tokens` 为 prompt+gen token 总数；`prompt≤46` 且 `max_new=256` ⇒ 理论 ≤302 <1024，预期 truncated=false、overflow=0）。汇总键与 `analyze_measure_v2.py` 兼容：`baseline_steer_audit_violations`、`injected_total`、`injected_identity_ok_count`、`injected_inject_failures_sum`、`injected_audit_missing_count`、`judge_steer_audit_violations`；硬约束项：`zero_ok`、`inject_failures_zero`、`audit_missing_zero`、`all_identity_ok`、`baseline_steer_audit_zero`、`parse_failure_rate_lt_0.05`、`judge_no_steer_audit`；另记录逐行结构不变量失败明细。
- 停损（强制启用，两阶段同）：
  1. **强度上限**：任一注入行 `clamp_hit_both>0` → 立即中止整批（`status=stopped_by_stop_rule`，不判分）。检查粒度：每条件整批（30 或 60 行）返回后立即检查全部行；触发即不再运行后续条件与裁判（vLLM 批量生成下的诚实口径；理论：c=0.31 各层 α/σ=2.08–2.59<3 且 g=1 ⇒ pre=p_bar+α 落在 clamp 内 ⇒ clamp_hit_both 预期恒 0，仍按规则启用）。
  2. **结构崩坏率**：定义同 B5——空输出 / 英文思考泄漏正则 `thinking process|Here's a thinking|Let me think|Analyze User|I need to`（忽略大小写）/单字符连续重复 `(.)\1{199,}`；baseline 崩坏>0，或任一注入条件崩坏率>5%（n=30 即 ≥2 行；n=60 即 ≥4 行），或累计注入崩坏率>5% → 立即中止整批、不判分；逐条件/累计写 `stop_checks`。
- 硬约束/停损处置：触发则如实登记、不判分；按停损分支重新预注册（如降低 c）后再跑；严禁事后改本预注册判据/阈值。
- 全程 GPU 独占：不并发任何其他 GPU/引擎/测试任务；单 vLLM 进程（TP=2）。

## 二、预注册时已写定的派生资产（可独立复核）

生成脚本：`build/motivation_v2/emotion171/option4/build_vllm106_stage1_assets.py`（确定性；`--check-only` 可复核 sha）；统计：`data/reports/motivation_v2/etests/measure_v2_vllm106_stage1_assets_stats.json`。

| 资产 | 路径 | 关键 sha / 内容 |
|---|---|---|
| Stage1 prompt 集 s30 | `data/reports/motivation_v2/behavior_prompts_v3_s30.json` | 文件 sha `bd3243330eb51413…`；canonical `bb3e4e1d…`；n=30；life/work/social 各 10；与 s60 0 重叠 |
| Stage2 held-out 集 s60 | `data/reports/motivation_v2/behavior_prompts_v3_s60.json` | 文件 sha `aa1ea8ff529d1447…`；canonical `58ab3f3a…`；n=60；life/work/social 各 20 |
| 派生方向表 | `data/generated/emotion171/option4/steer_vectors_loadable_full106_random3_vllm_w4a16.json` | sha `6deb086c…`；55,920,769 B；directions 109 槽：0..105 与原 vLLM 表逐值一致（写盘后复核 `true`）、150/151/152 逐值取自 b4 表（sha `5fe0bd80…`）；assistant_axis 未改（复核 `true`）；`status`/`test_only`/`warning` 沿用；含 `stage1_derivation` 元数据 |
| Stage1 条件 | `data/reports/motivation_v2/etests/measure_v2_vllm106_stage1_conditions.json` | sha `6478b9ba7c6c61f0…`；`n_conditions=109`：106 `screen_candidate`（slots 0..105）+ 3 `random_control`（slots 150–152，seeds 2026122601/02/03）；layers `[9,14,19,24,29]`，c=0.31 |

- **分割规则（预注册）**：对 `behavior_prompts_v3.json` 的 90 条，按类别 life/work/social 分别计算 `sha256(f"vllm106-split-20261227:{prompt_id}")` 升序；前 10 入 s30、剩余 20 入 s60；两集合保持 v3 原始相对顺序。s30 的 prompt_id：`p001,p007,p010,p014,p015,p016,p019,p020,p021,p029,p033,p034,p035,p038,p042,p050,p053,p056,p058,p059,p062,p068,p069,p070,p075,p076,p078,p083,p086,p090`；s60 为其余 60 条（`p002,p003,p004,p005,p006,p008,p009,p011,p012,p013,p017,p018,p022,p023,p024,p025,p026,p027,p028,p030,p031,p032,p036,p037,p039,p040,p041,p043,p044,p045,p046,p047,p048,p049,p051,p052,p054,p055,p057,p060,p061,p063,p064,p065,p066,p067,p071,p072,p073,p074,p077,p079,p080,p081,p082,p084,p085,p087,p088,p089`）。
- 文本零改写：s30/s60 逐条复用 v3 的 `prompt_id`/`category`/`base_text`/`text`/`sha256`；5 词族 leak_scan 复扫 0 hit；均可被 `measure_v2_behavior.load_prompts_custom` 校验通过。
- 候选命名：`s1_slot{000..105}_{word}_multi5_c0.31`（word 取自 `registration.json slots.positive`，例：slot 0=happy、slot 75=angry、slot 85=afraid、slot 45=nostalgic、slot 71=jealous、slot 105=bubble_tea）；随机命名：`s1_random_s{seed}_multi5_c0.31`。

## 三、Stage1（106 方向筛查；n=30）

- 规模：baseline s30（30 GEN）+ 109 注入条件×30（3270 GEN）= 3300 GEN；裁判 3300 行（+ baseline 复评 10 次 = 3310 次调用，parse 失败重试另计 `judge_calls`）。
- 条件与顺序：baseline（enabled=false）→ 106 候选按 slot 0..105 升序 → 3 随机（seeds 2026122601/02/03）；条件内 30 prompt 单批；每条件后原子落盘 raw 并立即做停损检查。
- 分析：复用 `analyze_measure_v2.py --tag measure_v2_vllm106_stage1`（raw 字段兼容：`generation_params`/`records`/`conditions_meta`/`judge`/`audit_checks`；`r_base=1` ⇒ `noise_floor_max=0`）。因候选 `kind=screen_candidate`，该分析的 `pass` 恒为 `False`、候选的 `condition_passed` 命中进入 `diagnostic_only_hits_not_counted`——**Stage1 仅筛查，不宣称任何确认**；任何 n=30 下的 Q2-A 形式命中（|Δ|≥1.0 ∧ 同向≥20/30）仅作为筛查排序与诊断信息。产出 `measure_v2_vllm106_stage1.{json,md}`。
- Stage1 报告必含：质量诊断（baseline/各条件 n_tokens、截断率、句末标点率、空输出）；106 候选 best-axis |mean_delta| 排行（前若干与尾部）、随机 3 条零分布、逐轴均值/同向/SEM、缺失/valid、复评一致性、停损与硬约束逐项；对 B5/B6 的 happy/decision 等历史线索（不同表、不同引擎、不同 prompt 集/口径）只做描述性对照，不做结论。
- 晋级 Top-K 由 §四确定性规则从 Stage1 正式分析产出中计算（脚本 `select_vllm106_stage1.py`，读 `measure_v2_vllm106_stage1.json` 与 conditions 元数据；写 `measure_v2_vllm106_stage1_selection.json`）。

## 四、Stage2：晋级规则（预注册）与 held-out 确认（n=60）

### 4.1 晋级 Top-K 规则（在 Stage1 正式分析后应用；不看 Stage2 数据）

- 批次前提：Stage1 停损未触发且硬约束全过（`hard_all_pass=true`）；否则不晋级、不启动 Stage2，按停损/失败分支处置。
- 候选评分：对每个 Stage1 `screen_candidate` 条件，取 `analyze_measure_v2.py` 的 `ranked` 行——`best_axis = argmax_{a∈{action,warmth,decision}} |mean_delta_a|`，`abs_mean_delta = |mean_delta_best_axis|`。
- 有效性门槛：`condition_valid=true` 且 `missing_prompt_count/n ≤5%` 且 `missing_score_rate ≤5%`（n=30）；不设幅度门槛、**不设**「Stage1 必须超过随机 max」门槛（n=30 下随机零分布自身噪声大；随机零分布证据在 Stage2 同批 3 随机上作为词特异判据的一部分；Stage1 报告仍展示候选相对随机 max 的位置供参考）。
- 排序：`abs_mean_delta` 降序；并列时 best-axis `n_same_sign` 降序；再并列按 `slot` 升序。
- 取前 **K=10** 进入 Stage2（固定 K=10；若有效候选不足 10 则取全部；若为 0 则登记后不启动 Stage2）。输出 `measure_v2_vllm106_stage1_selection.json`（含 ranked 输入 sha、top10 名称/slot/word/best_axis/mean_delta/same_sign、随机 max 参照、脚本 sha）。

### 4.2 Stage2 条件与规模（prompts = s60 held-out n=60）

- baseline：s60 新生成 60 条（spec enabled=false，贪婪；`r_base=1`）。
- 对 Top-K 中每个 slot s（word w）：
  - 候选 `s2_slot{NNN}_{w}_multi5_c0.31`：`kind=emotion_candidate`，同 5 层，c=+0.31（`alpha_abs=0.31·h_norm`），`slot=s`；
  - 反向 `s2_slot{NNN}_{w}_rev_multi5_c-0.31`：`kind=reverse_control`，同 slot 同 5 层，**c=−0.31**（`alpha_abs=−0.31·h_norm`；g=1 时 `Δp_eff=α`，`ΔH_pre=α·v`，等价于方向取 −v 的正向 α；verify (d) 已在 diag 实测 dot(Δh,v)<0）；`base_condition` 指向对应候选；
  - 3 随机对照 `s2_random_s{2026122601,2026122602,2026122603}_multi5_c0.31`：slots 150–152（同派生表），c=+0.31，`kind=random_control`。
- 条件数：1 baseline + K 候选 + K 反向 + 3 随机；K=10 时注入 23 条件×60=1380 GEN + baseline 60 = 1440 GEN；裁判 1440 行 + baseline 复评 10 = 1450 次调用（parse 重试另计）。条件/表/协议/停损/硬约束/盲评与 Stage1 完全一致。
- Stage2 条件 JSON：`measure_v2_vllm106_stage2_conditions.json`（由 selection 确定性生成；引用 `behavior_prompts_v3_s60.json` 与同派生表/calib）。

### 4.3 Stage2 判定（唯一定义的确认；Q2-A 阈值/rubric 未改，仅按 n=60 比例）

- 主判据 `confirm_passed`（`analyze_measure_v2.py --tag measure_v2_vllm106_stage2 --same-sign-ratio 0.6666667`）：对候选条件某轴：`|mean_delta| ≥ 1.0` ∧ `n_same_sign ≥ ceil(2/3·60)=40/60` ∧ `missing_prompt_count/n ≤5%` ∧ `missing_score_rate ≤5%` ∧ `|mean_delta| > noise_floor_max+0.5`（`r_base=1` ⇒ `noise_floor_max=0` ⇒ >0.5）∧ `condition_valid`；至少 1 轴命中即 `confirm_passed=true`。`pass` 只认 `emotion_candidate`；随机/反向仅诊断、即使命中不计成功、不得 promote。
- 词特异判定（候选须**同时**满足；用 Stage2 候选的 best-axis，best-axis 并列按 |Δ| 大者、再按轴序 action/warmth/decision）：
  (a) `|mean_delta_best| > random_max_stage2`，其中 `random_max_stage2 = max over 3 个 Stage2 random_control 条件的 abs_mean_delta`（即各随机条件的 best-axis |mean_delta| 的最大值；同时报告各随机条件数值）；
  (b) 该候选对应反向条件在同一 `best_axis` 上 `mean_delta` 与候选**翻号**（符号相反且 `|mean_delta|>0`）。
- 结论分级（写报告与锚点）：
  1. 主判据 + 词特异均通过 → 「Stage2 确认候选信号（不 promote，106 保持 draft；交人类审查/后续独立确认）」；
  2. 仅主判据通过、词特异未过；或仅词特异通过（主判据任意轴未过）→「未确认/弱线索」，如实写明哪项未过；
  3. 均未过 → 「Stage2 未确认」。
- 绝不因 Stage1 或 Stage2 命中而 promote 任何方向、扩 106 表或修改 registration/catalog/calibration/阈值/rubric。

## 五、产物、运行与预算

- 产物：本预注册；`measure_v2_vllm106_stage1_assets_stats.json`；s30/s60 prompt 集；派生表；Stage1 conditions；新 runner（`build/motivation_v2/emotion171/option4/measure_v2_vllm106_behavior.py`）；selector（`select_vllm106_stage1.py`）；smoke raw/log（诊断，不入结论）；`measure_v2_vllm106_stage1_raw.json/.log`、`measure_v2_vllm106_stage1.{json,md}`、`measure_v2_vllm106_stage1_selection.json`；`measure_v2_vllm106_stage2_conditions.json`、`measure_v2_vllm106_stage2_raw.json/.log`、`measure_v2_vllm106_stage2.{json,md}`；报告；锚点/变更文档/manifest/acceptance 更新。
- 运行（WSL，GPU 独占）：`HF_HUB_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0 /opt/vv/bin/python build/motivation_v2/emotion171/option4/measure_v2_vllm106_behavior.py --stage stage1|stage2|smoke --conditions ... --tag ... --prereg data/reports/motivation_v2/etests/diag_preregistration_vllm106_two_stage.md --max-new 256 --judge-max-new 128 --audit-max-tokens 1024 --r-base 1 --judge-repeat 10 --stop-on-clamp --stop-collapse-rate 0.05`（实际 argv 记录在 raw 的 `engine_argv`/`runner_argv`；smoke 用独立 tag 与独立输出文件，正式 tag 为 `measure_v2_vllm106_stage1` / `measure_v2_vllm106_stage2`）。
- smoke（正式前，仅诊断）：小样本（如 3 条件 × 5 prompts、另含 baseline）核对：模型加载/单批吞吐（计时外推正式时长）、审计字段与恒等式、identity_ok/inject_failures/clamp=0/audit_truncated=false、确定性（同 prompt 单发 vs 批内逐 token 比对；baseline 重复一次）、裁判 chat 模板解析（0 失败或记录失败率）、停损检查工作；smoke 不进入正式统计、不得用于结论。
- 预算：Stage1 ≈3300 GEN + 3310 judge 调用；Stage2（K=10）≈1440 GEN + 1450 judge 调用；均单引擎顺序；正式时长以 smoke 实测为准并记录 elapsed（主机休眠等中断按 B6 口径披露壁钟与有效时长）。

## 六、分支与处置

1. **停损触发**（clamp 或崩坏）→ `status=stopped_by_stop_rule`，不判分；如实登记触发条件/轮次；另写新预注册（如降低 c 或排查崩坏原因）后重跑；不修改本预注册。
2. **硬约束失败**（audit 缺失/identity 失败/inject_failures/parse>5%/judge 阶段出现审计等）→ 不进入 Stage2；登记失败、如实报告；排查修复后如需重跑须记录原因（同参数重跑可写明沿用本预注册，新增附记披露）。
3. **Stage1 完成 → 晋级**：按 §四 规则确定性选 Top-K；写 selection json；若有效候选 0 个：登记并停止（不启动 Stage2），如实报告。
4. **Stage2 完成**：按 §4.3 分级如实报告；不 promote；不扩 106；不宣称 106 全量验收通过（最终交付验收权归人类）。
5. **中断恢复**：raw 每条件/每 judge chunk 原子落盘；若中断，记录中断窗口与有效计算时长，可续跑未完成部分（同参数、同顺序；续跑前核对已落盘行数与 stderr/audit 完整性，续跑决定写入报告）。
6. **时间戳**：预注册文件创建/修改时间必须早于正式 raw `started_at`；若需补充操作细节（不改参数/判据），仅在正式启动前追加 §八 附记并保留 mtime/birth 证据；正式启动后不得改动本文件（仅允许另文披露）。

## 七、纪律

- 不改 `behavior_prompts_v3.json`、原 vLLM full106 表、`calib.json`、Q2-A 阈值/rubric、`registration.json`/catalog、`public/`、`.trae/rules/`、`AGENTS.md`、`vendor/`、strata 引擎、`/opt/vv` 内 vllm 源文件；不 promote、不扩 106。
- 预注册、raw、日志、分析、报告、锚点（spec 三件套/`current-note.md`/`.trae/documents/`/acceptance/manifest）同步更新；GN-004 独立审查为闸门（审查记录落 checklist §K）。

## 八、附记（正式采集前操作细节补充；不改参数/判据）

- **2026-12-27 12:28（GN-004 预注册/计划审查 `716a3676-c7b8-4f6b-8ba0-c73cc8cb02dc` 警示放行后、正式采集前；追加前预注册 sha256=`3997abd366a86bb81c0f6c8d851236e514d75e99a397275201b193ce6e094cdb`）**：
  1. **smoke 重跑（GN-004 W-1）**：首次 smoke 运行期间 runner 在磁盘上有 +111 B 编辑（仅提前设置 HF_HUB_OFFLINE/VLLM_USE_FLASHINFER_SAMPLER，非功能改变，但版本不一致）；已用当前 runner（sha256 `ed6c254bceaa2be1de2275e0d8326d08f53ac26699f89bd299187133acc57537`，写入 raw `runner_sha256`）重跑 smoke（tag=`measure_v2_vllm106_smoke_v2`，独立 raw/log；诊断，不入正式统计）：`hard_checks_local` 8/8 true、15/15 identity_ok、clamp 0、audit_missing 0、struct_fail 0、parse 0/20、复评 5/5、`zero_ok=true`、`fused_allreduce_norm=['disabled']`、`speculative_config=None`。
  2. **确定性诊断（GN-004 W-2）与测量限制披露**：smoke_v2 内置诊断（spec 禁用下 baseline 整批复跑 5 prompts 逐 token 比对；单 prompt 单发 vs 批内；第 1 注入条件下单发 vs 批内 token+审计）发现 **默认 vLLM 0.34 W4A16 TP=2 批内生成非逐 token 确定**：baseline 复跑 0/5 一致；单发 vs 批内 54 vs 48 tokens；注入单发 vs 批内 61 vs 64 tokens（审计结构均通过）。为排除可修复原因，另试 3 组引擎环境（不改任何协议参数/判据/条件）：`VLLM_BATCH_INVARIANT=1` 启动失败（`nvfp4` KV 仅 FLASHINFER 支持，而 FLASHINFER/GDN_ATTN 不支持 batch invariance）；`VLLM_ENABLE_FLA_PACKED_RECURRENT_DECODE=0` 仍非确定（1/5 一致）且更慢（smoke_v5）；NCCL `Simple/Ring/单通道` 固定算法仍非确定（1/5 一致，smoke_v6）。→ 无法通过引擎环境消除，按预注册原协议（默认环境，不启用上述实验性 env）继续。
  3. **噪声量化**：同配置两次 smoke（4 条件×5 prompts=20 条输出）逐 prompt 裁判分差 SD：action 1.98 / warmth 1.84 / decision 2.28（最大单条差 5/5/8）；折算配对均值差噪声 SD 约 n=30：0.51/0.48/0.59，n=60：0.36/0.34/0.42。该噪声将抬高 Stage1 筛查排序噪声与 Stage2 确认方差；**不改变预注册随机对照（同批 3 随机）、反向对照、Stage2 held-out n=60 与词特异判据（超随机 max ∧ 反向翻号）的判定结构**。Stage1 结果仅作筛查、不称确认；Stage2 若出现命中按 §4.3 分级且不 promote；报告必须显式披露该限制，且如实报告任何未达/阴性结果。
  4. **W-3 实现合流**：`select_vllm106_stage1.py` 晋级前提已加入 `raw.structural_checks.rows_structural_fail==0`（及 `rows==rows_structural_ok==injected_total`、`hard_checks_local.rows_structural_all_ok is True`）硬门槛并补齐 CPU 单测（`tests/test_vllm106_runner.py` 9 passed；含既有插件单测共 17 passed）；不改变预注册任何统计判据。
  5. **W-4 锚点同步**：spec §八 / tasks / checklist §J/§K / 变更文档 / current-note 于正式采集前同步，GN-004 审查记录见 checklist §K；本附记不改变 §一–§七 任何参数、判据、条件、prompt、表/calib 或统计口径。
