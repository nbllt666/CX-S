# 171 情绪方向注入体系 — T9 总验收：验收矩阵 + AC-12 rubric + 交付说明（2026-12-19）

> 执行者：T9 总验收「验收矩阵 + AC-12 rubric + 交付说明」subagent。
> 范围声明：**只读既有材料并新建本报告与同名 JSON**；未修改任何既有文件（`tasks.md` / `checklist.md` / `current-note.md` / spec / `.trae/documents/` / `public/` / `vendor/` / `cx_*` / `configs/` / `tests/` 均未动）。锚点回填由主线程执行。
> 口径：`pass` / `partial` / `blocked` / `fail` 四值；`blocked` 不等于通过；`partial` 表示部分判据有实体产物、缺口已显式列出；所有读数均标注证据路径与口径，不把 12 选 1、内部 pilot 或链路注入写成效果验证。
> **2026-12-20 增量（最新状态以此为准）**：B3 s0601 已闭合、B5 NFR-1 修复后 **pass（+6 MiB ≤8 MiB）**、行为层 pilot3 已执行但 **pass=false**（`accepted_words=[]`）；随后 **ASK-20261220-02 方案4 全量处置**：E1/E2/E3 均证效应不足；方案4 三词两候选 pass=false（max|Δ| 0.5185/9-of-30、0.5172/10-of-30）；全量 106 词对比重提取 + 阶段 B 初筛 **pass=false、0/106**（max|Δ| 0.7241、同向 max 10/30、硬约束全过）；top10 边界词 c=0.5 饱和复测 **0/10**（max|Δ| 0.5333）；106 保持 draft、未改阈值/未 promote，汇总 `etests/ASK-20261220-02_final_report.md`；B2/B4 仍 blocked、B8 未变、B6/B7/B9 已登记；checklist 57/58（唯一缺口 AC-6）；T5/T7/T9 仍 blocked，产品退路待人类裁决。详见文末 **§九** 与同名 JSON `closure_update_20261220`；前文 2026-12-19 读数（含 NFR-1 +84 MiB fail）保留为历史快照。

## (1) 工程过程

按顺序执行：

1. 读取 `AGENTS.md`、`spec.md`（AC-1～AC-18 / NFR-1 / 人类裁决记录）、`tasks.md`、`checklist.md`、`current-note.md`。
2. 读取本轮最新报告与证据：`regression_emotion171_t9.md`、`vram_delta_emotion171.md/.json`、`s0601_emotion171_readiness.md/.json`、`t5_registry_106.md`、`directions_106_calibration.json`、`directions_repeat_verify.json`、`emotion171_validation_106.md`、`emotion171_validation_12.md`、`behavior_acceptance_12.json`、`t7_behavior_ab_pilot.md`、`t7_injection_12.md`、`t7_a10_layer19.json`、`leak_check_full.json`、`emotion171_acceptance.md`（旧版参照）。
3. 读取 `.trae/documents/20261219_*.md`（W4A16 全量残差提取、T5 全量注册与 T4 全量诊断、行为 pilot 与 W4A16 全量尝试、剩余项收尾、自由判定修正、双实例与 KV 量化实验）。
4. 只读核实（Python 读 JSON 统计）：`catalog.json`（106 项 / 14 情绪类 + special / slot 0..105 连续 / valence+arousal 全有 / bubble_tea slot 105 special / status 全 draft / max_dirs=256）；`registration.json`（status=draft、injectable_directions=0、`dir_registry_sha256=d7ea7278…274a`）；`directions_106_calibration.json`（106 条全 draft、injectable=false；reason 105 `behavior_acceptance_failed` + 1 `verify_cosine_below_0.999`；gate `verify_cosine_min=0.998989`、`human_decision="A"`、`behavior_pass=false`、`verify_pass=false`、`promotion_applied=false`）；`leak_check_full.json`（stories 127,200、leaks 255=0.20%、format_issues=0、length_outliers=9、per_word 106）。
5. 定向只读测试（不改文件）：
   - CX-S：`python -m pytest -q tests/test_emotion171_registry.py tests/test_emotion171_schemas.py tests/test_affect_decision.py tests/test_affect_knob.py tests/test_affect_free.py` → **102 passed in 5.81s**；
   - CX-O：`C:\CX-O\py311\Scripts\python.exe -m pytest -q tests/test_affect_dynamics.py tests/test_affect_config_loader.py tests/test_affect_dream_chapters.py tests/test_affect_exclusions.py tests/test_dream_chapter_wiring.py`（cwd `C:\CX-O\CX-O-SERVER`）→ **195 passed in 12.17s**；
   - 非线性子集 `-k "preset or logistic or tanh or nonlinear or linear"` → **20 passed, 131 deselected**。
6. 源码/测试只读检索核实 AC-10/AC-15/AC-18 的实现与缺失（`cx_serve/affect.py::INTERNAL_REASONS`、`cx_steer/affect.py`、`cx_serve/affect_decision.py`、CX-O `knob.py`/`client.py`、`qwen4_injection_protocol.md`、`tests/test_emotion171_registry.py`、`tests/test_affect_*.py`）。
7. 产出本报告与同名 JSON（仅新建这两个文件）。

## (2) 交接状态

- 本 subagent 任务（验收矩阵 + AC-12 rubric + 交付说明）：**已闭合**（两份产出文件落盘）。
- 未由本 subagent 执行/不得自行执行：GN-004 独立审查（subagent 上下文无法拉起，需主线程执行或人工替代审查）；锚点（`tasks.md` / `checklist.md` / `current-note.md` / `.trae/documents/`）T9 状态回填。
- 整体交付状态：**未闭合（有阻塞项）**——AC 统计 pass 13 / partial 4 / blocked 1 / fail 0；NFR-1 fail；T4=completed、T5=blocked、T7=blocked、T9=blocked（报告与 Review 完成，整体交付有阻塞项）。

## (3) 最终结果

见下方「验收矩阵」「TR-9.1/9.2/9.3」「NFR-1」「AC-12 rubric」「阻塞清单」「交付说明」「整体结论」。

---

## 一、AC 验收矩阵（AC-1 ～ AC-18）

| AC | 类型 | 判定 | 关键读数 | 证据路径 | 说明 |
|---|---|---|---|---|---|
| AC-1 方向目录完整性 | rule | **pass** | 106 项；14 情绪类 + `special`（共 15 值）；slot 0..105 唯一连续；106/106 有 valence+arousal；`bubble_tea` slot 105 `category=special`；`max_dirs=256`；status 全 `draft`；`dir_registry_sha256=d7ea727801d30ca0dd33ccbf4a73bfae70098ba74b3ee435127027ccc7ba274a` 可复算 | `data/generated/emotion171/catalog.json`、`registration.json`；`tests/test_emotion171_schemas.py`（102 passed 子集内）；`data/reports/motivation_v2/s0601_emotion171_readiness.md` | schema 校验通过但 schema 仍在 `.trae/specs/.../drafts/`，未入 `public/`（C1 待授权，见阻塞 B3）；不影响 AC-1 统计结论（**2026-12-20 已闭合：schema 已入 `public/schema/`，见 §九**） |
| AC-2 槽位 256 且旧兼容 | rule | **partial** | `cx_steer/ids.py::MAX_DIRS=256`、`LEGACY_MAX_DIRS=16`；`steer_protocol.h::kMaxDirs=256`；`test_steer_slots_256.py` 覆盖 slot 105 可编译、slot 256 被拒、旧 16 回退、106 方向装入 256；`t1_slot256_e2e_105.log` 2 passed、`t1_slot256_e2e_legacy16.log` 4 passed | `tests/test_steer_slots_256.py`；`data/reports/motivation_v2/t1_build_slot256.log`、`t1_slot256_e2e_105.log`、`t1_slot256_e2e_legacy16.log`、`t1_regression_slot256.log` | 缺口①旧 16 产物「逐字节 sha 对拍」无独立产物（仅行为/加载证据）；②AC-2 通过条件「真机 106 方向注入一次成功」未达成——真机仅 slot=105 单槽 e2e 与 T7 首版 3 词/24 槽 `test_only` 表（9 次 STEER_OK） |
| AC-3 故事生成与泄漏检查 | rule | **partial** | 127,200 篇 = 106 词 × 100 主题 × 12 篇（每词 1,200）；0 失败/0 坏行；泄漏 255 = 0.20%（`leaks_without_allowlist=266`、`allowlist_exempt=433`）；`format_issues=0`；`length_outliers=9`；`per_word=106`；元数据齐全；`gen_vllm_state.json` status=done | `data/reports/motivation_v2/leak_check_full.json`、`gen_vllm_state.json`；`build/motivation_v2/emotion171/stories/*.jsonl`；`.trae/documents/20261219_模块0_动机v2_W4A16全量残差提取.md`、`20261219_模块0_动机v2_剩余项收尾.md` | 数量/泄漏/元数据达标；缺口：「同 seed/同 prompt 重跑故事集合一致」无独立重跑对拍产物（复现一致=当前不可判定） |
| AC-4 残差提取正确 | rule | **partial** | `directions.npz` 106×2048 float32、行范数 1.0、0 NaN/0 Inf、`layer=20`、`token_start=50`、`residual_norm_typical=3.2917`、127,199 篇（缺 `guilty_t080_s01`，47 tokens<50）；TR-3.2 run1 vs run2 逐词方向 cos：**mean 0.999834 / min 0.998989（`yearning`）/ max 0.9999827，105/106 词 ≥0.999，`pass_ge_0.999=false`** | `data/generated/emotion171/directions.npz`、`directions_stats.json`、`directions_repeat_verify.json`、`w4a16_story_vectors_127200{,_repeat}.npz`；`.trae/documents/20261219_模块0_动机v2_W4A16全量残差提取.md` | **几何 106/106 通过；TR-3.2 1/106 词未达 0.999**（差 1.1e-5）→ 判 `partial`，不写成全员 ≥0.999 的 pass；该偏差属**已登记偏差（人类裁决 A，2026-12-19：接受边缘偏差并如实记为未达阈值，T3 据此闭合）** |
| AC-5 12 选 1 与几何 | rule | **pass** | 12 词：Round 0 `raw_cos` 0.1417（主结论）、Round 1 `centered_cos` 0.4583、Round 2 0.4417、基线 0.0833、完整混淆矩阵与逐类召回；PCA 12 词 PC1 18.90%/PC2 17.37%，PC2×valence −0.719/×arousal +0.730；106 词：`raw_cos` 0.01423、`centered_cos` 0.04190、`euclid_mu` 0.04014 vs 基线 0.009434（train topic 0..79/test 80..99，25,439 篇）；PCA PC1 27.73%（×valence −0.7255）、PC2 19.02%，`meets_paper_geometry=false`；均如实报告 <0.60，未调参冒充 | `data/reports/motivation_v2/emotion171_validation_12.md/.json`、`emotion171_pca_geometry.json/.png`、`emotion171_validation_106.md`、`emotion171_pca_106.json` | 报告完整、可复现；AC-5 仅要求如实报告，不以 0.60 作通过门槛（人类裁决：0.60 非 steering 闸门，T4 仅作表示诊断） |
| AC-6 106 方向注入可用 | rule | **blocked** | T7（首版 3 词 jealous/afraid/nostalgic slots 71/85/45 × c 0.1/0.2/0.3）9/9 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`、归零后两轮无 steer_audit；`t7_a10_layer19.json` 9/9 PASS，全局 `max_ratio_final=0.02930` ≤ ε_QSA 0.07；但方向表 `steer_vectors_loadable.json` 为 **`test_only=true`** 的 24 槽/3 词起草表（106 词注册表尚未重生成 T7 编译单元） | `data/reports/motivation_v2/t7_injection_12.md/.json`、`t7_a10_layer19.json/.md`；`data/generated/emotion171/steer_vectors_loadable.json`、`directions_106_calibration.json`、`behavior_acceptance_12.json`；`t5_registry_106.md` | **blocked，不得写 pass**：106 方向全部 `draft`/`injectable=false`；行为门控 `behavior_acceptance_12.json` `pass=false`（`accepted_words=[]`）；106 词行为层未验收 → 真机链路的 9/9 只能当 test_only 链路证据，不构成「106 方向注入可用」的 AC-6 证据 |
| AC-7 动力学模型确定性 | rule | **pass** | 纯函数 `step/step_sequence/initial_state`、显式 `dt`、无 wall clock/随机；确定性、边界/锁死/震荡、`config_version`；CX-O 定向套件 195 passed（含 `tests/test_affect_dynamics.py`） | `C:\CX-O\CX-O-SERVER\server\autonomy\core\affect\dynamics.py`；`C:\CX-O\CX-O-SERVER\tests\test_affect_dynamics.py`；本轮 195 passed 读数 | 有实体测试证据 |
| AC-8 动力学可自定义 | rule | **pass** | 四类配置（needs 目录/耦合 W/冲量 I/episode）+ emotion_mapping/plugins；热加载 `config_version`；非法配置拒绝并保留旧配置；插件钩子生效/异常回退不阻断；`test_affect_config_loader.py`/`test_affect_dynamics_config.py` 等在本轮 195 passed 套件内 | `C:\CX-O\CX-O-SERVER\server\autonomy\core\affect\{config_loader,dynamics_config,plugins}.py`；`C:\CX-O\CX-O-SERVER\tests\test_affect_config_loader.py`；本轮 195 passed | 有实体测试证据 |
| AC-9 动机派生情绪 | rule | **pass** | `decide()` 三组高正/高负/中性产生不同方向或明确 unavailable；`_speaker_split` 说话者区分（用户强负面 + AI 平稳不复制）；旧三对可共存；命中词/规则 id/置信度可查；`test_affect_decision.py`（18 例）本轮 102 passed 子集内通过 | `cx_serve/affect_decision.py`；`tests/test_affect_decision.py`、`tests/test_cx_serve_affect_routes.py`；`public/interface_stub/cx_serve/affect_decision.pyi` | 有实体测试证据 |
| AC-10 未标定方向不得注入 | rule | **pass** | 反向测试：`test_uncalibrated_catalog_returns_unavailable`（`unavailable="direction_uncalibrated"`、`injectable=false`、`inject=false`）；`test_uncalibrated_candidates_are_rejected`（`draft→direction_uncalibrated`、未标定层→`layer_uncalibrated`）；`test_h1_uncalibrated_direction_is_filtered_with_internal_reason`（`direction_uncalibrated:valence_neg` 入 `selection.unavailable`，`INTERNAL_REASONS` 不外泄为 error_code）；`directions_106_calibration.json` 106/106 `draft`/`injectable=false` | `tests/test_affect_decision.py`、`tests/test_emotion171_registry.py`、`tests/test_cx_serve_affect.py`；`cx_serve/affect.py::INTERNAL_REASONS`；`data/generated/emotion171/directions_106_calibration.json`；全量回归 `regression_emotion171_t9.md` | 预检拒绝与 `direction_uncalibrated` 记录（details/unavailable）有测试与产物；无独立审计行；冻结错误码枚举未含该类内部原因（C8 待人类裁决，建议不动） |
| AC-11 Qwen4 协议文档完整 | rule | **pass** | 覆盖挂点（GatedResidual `injection`）、会话级向量、`cache_salt`、`gate=0`、slot reset、共用/不共用清单 6 要点；§0/§7.1 硬声明「本轮不实现」，未改 Qwen4/vLLM/public/vendor | `.trae/specs/expand-emotion-directions-171/qwen4_injection_protocol.md` | 文档性质为设计，不构成 Qwen4 实现证据 |
| AC-12 证据真实性 | rubric | **pass**（**4 / 5**，阈值 ≥4） | 见下文「AC-12 rubric 评分」 | 见下文逐锚点证据 | 4 分 ≥ 阈值 4；扣 1 分：106 词报告无完整逐类混淆矩阵、同 seed 故事重跑对拍缺失、行为层效果未测（已如实标注） |
| AC-13 注入强度旋钮 | rule | **pass** | `c = c_max × knob^γ`（0/0.25/0.5/0.75/1 五档严格递增）；0 档不注入；`zeroed` 立即置 0 且下一轮不注入；shadow 只写影子报告不出站；超上限/γ 越界/变化过快 422 并先落审计；precheck 缩放 α 并按缩放后 hash 绑定；审计含 `knob/c/c_max/gamma/config_version/trace_id`；`test_affect_knob.py`（23 例）本轮 102 passed 子集内通过 | `cx_serve/affect_decision.py`（`resolve_knob`/`coefficient`/`knob_audit_fields`）；`cx_serve/affect.py::DEFAULT_KNOB_POLICY`；`tests/test_affect_knob.py`、`tests/test_cx_serve_affect_routes.py` | 旋钮逻辑判定 pass；与真机注入端到端绑定受 AC-6 blocked（方向仍 draft）影响，见阻塞 B1/B2 |
| AC-14 非线性与回退 | rule | **pass** | 增长曲线 linear/exp/logistic、耦合与冲量 linear/tanh、`PRESET_LINEAR`/`PRESET_NONLINEAR` + `resolve_preset()` 一键切换；确定性、无 NaN/爆炸、切回 linear 与旧行为一致；非线性定向子集 20 passed（131 deselected） | `C:\CX-O\CX-O-SERVER\server\autonomy\core\affect\dynamics.py`；`C:\CX-O\CX-O-SERVER\tests\test_affect_dynamics.py`、`test_affect_config_loader.py`；本轮 20 passed 读数 | 有实体测试证据 |
| AC-15 判定与推理归 CX-S | rule | **pass** | 静态依赖：CX-O `server/autonomy/core/affect/` 无 `torch`/`transformers` import；CX-O `client.py`/`knob.py` `DECISION_PATH="/v1/affect/decision"` 指向 CX-S；CX-S `app.py` `POST /v1/affect/decision` 存在；`affect_decision`/`decision_runtime` 带 `trace_id`/`config_version`；`test_cx_serve_affect_routes.py`、`test_dream_chapter_wiring.py` 等通过（全量 907 passed 含） | `cx_serve/app.py`、`cx_serve/affect_decision.py`、`cx_serve/decision_runtime.py`；`C:\CX-O\CX-O-SERVER\server\autonomy\core\affect\{knob,client}.py`；`tests/test_cx_serve_affect_routes.py`、`test_cx_serve_decision_runtime.py`、CX-O `test_affect_dream_chapters.py`/`test_dream_chapter_wiring.py` | 调用链与归属有静态+测试证据；跨进程「一次真实判定往返」未单独落独立日志（由路由 TestClient 测试与接线测试覆盖），按 `pass` 记并注明该口径限制 |
| AC-16 Dream 章节拐点注入 | rule | **pass** | 每章记录 `direction/intensity/knob/intent_id`、章内稳定、拐点规则可配（章节边界/剧情转折/情绪转折）、切章失败回退不阻断；`test_affect_dream_chapters.py` 20 例 + `test_dream_chapter_wiring.py` 10 例在本轮 195 passed 定向套件内通过 | `C:\CX-O\CX-O-SERVER\server\autonomy\core\affect\dream_chapters.py`、`server\autonomy\dreamtalk\service.py`；`C:\CX-O\CX-O-SERVER\tests\test_affect_dream_chapters.py`、`test_dream_chapter_wiring.py`；本轮 195 passed | 有实体测试证据 |
| AC-17 禁止注入清单 | rule | **pass** | 排除清单覆盖摘要/记忆管理/记忆检索/打断分类/弹幕审核/插件上下文；全开模式亦无 steer；审计标 `injection_excluded`；`test_affect_exclusions.py`、`test_affect_excluded_entries.py` 在本轮 195 passed 定向套件内通过 | `C:\CX-O\CX-O-SERVER\server\core\llm\client.py`；`C:\CX-O\CX-O-SERVER\tests\test_affect_exclusions.py`；本轮 195 passed | 有实体测试证据 |
| AC-18 对立抑制、零值与负值 | rule | **partial** | 2026-12-19 已实现并测试 Qwen3.6 在线边界：`v_eff=normalize(v_pos−λ·v_opp)`（λ 默认取 `opposition_pairs.json`=0.3；A10/审计按 `v_eff` 绑定；λ=0/未配置恒等、默认关闭）；零向量/退化 `v_eff`（<1e-6）拒绝并记 `direction_degenerate`（已登记 `INTERNAL_REASONS`）；负 c 拒绝（knob/预检/编译 weight<0）；c=0 不注入。新增 `tests/test_affect_ac18_boundaries.py` 16 passed（含混合方向 sha 绑定回归）；`check_public_contracts` PASS。剩余缺口：Qwen4 δ 限幅/`w_s∈[0.2,1.8]` 仅协议文档（AC-11 本轮不实现 Qwen4）；生产默认启用配置面未接 | `cx_steer/opposition.py`、`cx_steer/affect.py`、`cx_steer/a10.py`、`cx_serve/affect.py`、`tests/test_affect_ac18_boundaries.py`、`data/reports/motivation_v2/ac18_opposition_implementation.md`、`qwen4_injection_protocol.md` | **partial**：四类边界中 Qwen3.6 侧三项（v_eff/零向量/负 c）+ c=0 已实现并测试；Qwen4 口径仅文档/延后（见 B8） |

**AC 统计**：pass **13**（AC-1、5、7、8、9、10、11、12、13、14、15、16、17）／partial **4**（AC-2、3、4、18）／blocked **1**（AC-6）／fail **0**，合计 18 项。

补充说明：
- AC-4 必须读成「几何 106/106 pass + TR-3.2 1/106 未达阈值（`yearning` 0.998989 < 0.999）已被人类裁决 A 登记为偏差」，因此判 `partial`，任何地方不得写成「106/106 复算全部 ≥0.999」。
- AC-6 的 9/9 `STEER_OK` 与 A10 9/9 PASS 是 `test_only` 可加载表的链路/范数证据，不是 106 方向可用或情绪效果的证据；方向全 draft（行为门控 fail + 106 词行为层未验收）→ 只能 blocked。

---

## 二、TR-9.1 / TR-9.2 / TR-9.3

| 项 | 类型 | 判定 | 关键读数与结论 | 证据路径 |
|---|---|---|---|---|
| TR-9.1 每项 rule 型 AC 有独立证据；未达标标 blocked | rule | **pass** | 本报告 AC 矩阵 18 行逐项给出类型/判定/读数/证据；AC-6 标 `blocked` 并附 Blocked By/Unblock；AC-2/3/4/18 标 `partial` 并写明缺口（AC-18 经 2026-12-19 增量实现后由 blocked 转 partial）；无「默认完成」 | 本报告；同名 JSON `ac[]`；`regression_emotion171_t9.md`；`tests/` 定向读数 102 + 195 + 20 passed |
| TR-9.2 两仓全量 0 failed；契约 PASS | rule | **pass（首轮读数 + 最终代码树复跑）** | **2026-12-19 21:16–21:49（Asia/Shanghai）**：CX-S **907 passed / 4 skipped / 0 failed / 0 error**（911 collected，1564.19 s，含真实引擎 e2e）；CX-O **6403 passed / 0 failed / 4 warnings**（332.36 s）；`python tools/check_public_contracts.py` **PASS**（24 受控文件）；`run_all_contracts.py` **8/8 步 PASS，failed=0**（10250.4 ms）。**历史记录保留**：2026-12-13 旧基线 CX-S 三次 865+1 failed / 862+3 failed / 866+0 failed（环境/顺序敏感：q36 identity gates、engine_patch WSL OOM/NETNAME、cx_calib KeyError）；本次两仓 0 failed 仅代表该运行环境与顺序，不代表永久稳定。4 skipped 为 `CX_STEER_SKIP_BUILD=1` 下引擎构建用例与 `CX_CALIB_RUN_ENGINE=1` 未设的真实 probe | `data/reports/motivation_v2/regression_emotion171_t9.md`；`pytest_t9_cxs_full_20261219.log`、`pytest_t9_cxo_full_20261219.log`、`check_public_contracts_t9_20261219.log`、`contracts_run_all_t9_20261219.log` |
| TR-9.3 交付证据完整性 rubric 1–5（阈值 ≥4） | rubric | **pass（4 / 5 ≥ 4）** | 交付证据链完整可追溯：回归 4 份日志 + 报告、NFR-1 实测探针+报告、s0601 就绪清单+JSON、T5/T4 报告与 JSON、行为 pilot、T7/A10 证据、本矩阵与阻塞清单；扣 1 分：AC-18 无实现证据（仅缺失登记）、AC-2 无旧表 sha 对拍、AC-3 无同 seed 重跑对拍、行为层效果与跨 Qwen4 未测（均已显式标注为 blocked/partial/未测） | 本报告；同名 JSON `ac[]`/`tr`/`nfr1`/`blockers`；上述各证据路径 |

---

## 三、NFR-1 显存（单列）

| 项 | 内容 |
|---|---|
| 需求 | spec NFR-1：「256 × 2048 × 4B ≈ 2 MB 方向表，常驻；显存增量 ≤8 MB。」 |
| 口径 | 「256×2048×4B = 2.000 MiB」**仅对应单层单位方向表**；引擎实际 `SteerTables` 按 `[max_dirs=256][num_layers=40][hidden=2048]` 全槽全层常驻（`dirs` 80 MiB + `axis` 0.3125 MiB + `omega/tau` ≈0.0003 MiB），另分配 `audit_dev[8192][64]` 4 MiB（device）；pinned host 4.0625 MiB 不计显存 |
| 实测（GPU1 RTX 3080，同一引擎/模型顺序启动 A/B/C，READY 后 6 次 nvidia-smi 取中位） | A 无 steer **14451 MiB**；B legacy16 **14461 MiB**（A→B +10）；C 256 槽 **14535 MiB**（A→C **+84 MiB ≈ 88.1 MB**；B→C **+74 MiB**） |
| 源码推算 | 256 槽 device 合计 84.3125 MiB（不含 audit_dev 下界 80.3126 MiB）；16→256 增量 75.00 MiB；与实测取整一致 |
| 判定 | **fail**（实测 +84 MiB > 8 MB，超 10.5 倍；即便仅计方向表本体 80.31 MiB 仍 > 8 MB；仅单层字面 2 MiB ≤ 8 MB 不构成有效达标口径） |
| Unblock Condition | 二选一（均需人类授权，`vendor/` 受控）：(1) 修改 `vendor/strata` 的 `SteerTables` 分配策略——按启用/标定层或按已用 slot 稀疏/按需分配，使 device 增量 ≤8 MB 后用同一探针 `build/motivation_v2/emotion171/_vram_probe.py` 重测；(2) 人类裁决修订 NFR-1 口径为引擎整表实际成本（约 84 MiB / 88.4 MB）并同步 spec/checklist/上限，再按同一探针复测并登记为已裁决偏差 |
| 证据 | `data/reports/motivation_v2/vram_delta_emotion171.md`、`vram_delta_emotion171.json`；探针 `build/motivation_v2/emotion171/_vram_probe.py`；源码 `vendor/strata/engine/src/steer/steer_tables.{h,cpp}`、`vendor/strata/engine/src/qwen35/q36_engine.cu` |

---

## 四、AC-12 rubric 评分（1–5，阈值 ≥4）

**得分：4 / 5 → pass（≥4）**

锚点对照：1 = 只报准确率；3 = 有样本/基线但缺混淆矩阵或复现；5 = 故事来源、泄漏检查、逐类准确率、混淆矩阵、PCA 几何、随机基线、复现命令、未达标项与局限齐全。

| 锚点要素 | 是否有实体证据 | 理由与证据 |
|---|---|---|
| 故事来源 | 有 | 127,200 篇（106 词 × 100 主题 × 12 篇），106 个 JSONL，字段含 `word/story_id/topic/model_revision/prompt_version/seed/length`；`leak_check_full.json::per_word=106`、`prompt_versions`（t2a_abstract_v2 126,720 + v1 480） |
| 泄漏检查 | 有 | `leak_check_full.json`：stories 127,200、leaks 255=0.20%、`leaks_without_allowlist=266`、`allowlist_exempt=433`、`format_issues=0`、`length_outliers=9`，逐篇 `leak`/`matched_terms` |
| 逐类准确率 | 有（12 词完整；106 词部分） | 12 词报告含逐折/逐类召回；106 词报告含逐词 top/bottom 10 与逐词中位，但未给 106×106 完整逐类表 → 小扣分 |
| 混淆矩阵 | 有（12 词完整；106 词摘要） | `emotion171_validation_12.md` §3.2/§3.3 完整 Round 0 / Round 1 混淆矩阵；`emotion171_validation_106.md` §3.4 仅 top 混淆对摘要（无完整 106×106 矩阵）→ 小扣分 |
| PCA 几何 | 有 | 12 词 `emotion171_pca_geometry.json/.png`（PC1 18.90%/PC2 17.37%，PC2×valence −0.719/×arousal +0.730，`meets_paper_geometry=false`）；106 词 `emotion171_pca_106.json` + `emotion171_validation_106.md`（PC1 27.73%，×valence −0.7255；PC2×arousal +0.4017，`meets_paper_geometry=false`） |
| 随机基线 | 有 | 12 词 0.0833（1/12）；106 词 0.009434（1/106），三口径倍数与 95% Wilson CI 均给出 |
| 复现命令 | 有（脚本确定性） | 12 词报告 §7（`validate_12way.py` / `pca_geometry.py`）；106 词报告 §5（`t4_full_geometry.py`，约 7–8 s，重复数值一致）；但「同 seed 故事集合重跑对拍」未做 → 小扣分 |
| 未达标项与局限 | 有且充分 | 12 选 1 <0.60 如实列出（主结论 Round 0 0.1417）；106 选 1 0.0419；TR-3.2 `yearning` 0.998989<0.999 已登记偏差（裁决 A）；`guilty_t080_s01` 47 tokens 缺失；W4A16 与 BF16 不同源不可逐项比较；故事级均值 vs token 级；catalog valence/arousal 为人工先验；`meets_paper_geometry=false`；明确「可分性低≠注入无效」「本报告不作效果结论」 |
| 扣分合计 | — | 从 5 分扣 1 分：①106 词缺完整逐类混淆矩阵；②故事级同 seed 重跑对拍缺失；③证据止于表示诊断/链路，行为层效果未测（已如实列为未测，不冒充完成） |

结论：证据真实性高、失败与局限如实披露、未把 12 选 1 或链路注入包装成效果结论；按锚点给 **4 分**，达到阈值 ≥4。

---

## 五、阻塞清单（Blocked By / Unblock Condition）

| ID | 阻塞项 | Blocked By | Unblock Condition | 影响 |
|---|---|---|---|---|
| B1 | T5 方向标定 / 行为层验收未通过 | 行为层指标与业务样本口径待人类定义；内部 pilot `t7_behavior_ab_pilot`（10 条自建意图脑 prompt、3 词 × c 三档、baseline 噪声 0）pass=false、`accepted_words=[]`、最大 \|Δ\| 0.7 未达判据；106 词行为层验收未开始；`behavior_acceptance_12.json` pass=false | 人类明确行为层指标（行为/氛围/决策倾向移动）与业务样本口径 → 运行全量 106 词行为 A/B（greedy + 业务样本 + 重复采样）→ 报告 `pass=true` 并给出 `accepted_words` → 重跑 `register_directions.py` 满足「复算 cosine ∧ 行为层 pass」→ promote `catalog.json` | T5、AC-6、AC-10 产品态、T7 |
| B2 | T7 真机可注入依赖 T5 calibrated；106 词方向表未生成 T7 编译单元 | `steer_vectors_loadable.json` 仍为 12 词/24 槽 `test_only=true` 起草表（非 106 词注册表；已登记于 `t5_registry_106.md` 未闭合项 4）；方向全 `draft`/`behavior_acceptance_pending` | B1 解除（方向升 calibrated）→ 按 106 词注册表重生成 `steer_vectors_loadable.json`（去掉 `test_only`）→ 真机跑 106 方向注入链路 + A10（layer 19/QSA）→ 落请求/响应、`steer_ack`、审计与 A10 报告 | AC-6、T7 |
| B3 | 冻结契约 s0601 未收敛（public 零改动） | 修改/新增 `public/` 与更新 `public/BASELINE.json` 必须先经人类显式授权（AGENTS.md §一、rules-0 §四-10、rules-4 §4.3）；C1/C2/C3 为待授权变更（新增 `emotion_direction_catalog.schema.json`、`motivation_dynamics.schema.json`、版本记录），C5/C7/C8/C9 待裁决；`tests/test_emotion171_schemas.py` 硬编码 drafts 路径需下游适配 | 主线程对本清单执行 GN-004（或人工替代）→ 向人类发起显式授权（列明 public 新增文件绝对路径、版本级别 MINOR、是否更新 BASELINE、C3 形态、C5/C7/C8/C9 裁决项）→ 授权后按 `s0601_emotion171_readiness.md` §三执行（更新 public → `--update-baseline` → 复核 PASS → 测试路径改指 public → 重新 GN-004 与 T9） | G 段契约收敛、AC-1 schema 溯源 |
| B4 | 跨 Qwen4 W4A16 FP16 方向余弦未测（硬前置） | 本地无 Qwen4 W4A16 FP16 权重；T4e 仅测同模型 Qwen3.6 BF16 ↔ UD-Q4_K_XL GGUF（方向 cos 0.9986 / min 0.9979，且实测 HF hidden_states[20] ↔ 引擎 layer 19 对齐） | 获取 Qwen4 W4A16 FP16 权重并确认目标计算口径 → 在 Qwen4 口径复测方向余弦并记录 → 才可灌入 Qwen4 §7.3 注入表（Qwen4 本轮仅文档） | Qwen4 双线、人类裁决 #5 |
| B5 | NFR-1 显存 fail | 实测 256 槽相对无 steer +84 MiB（≈88.1 MB）> 8 MB；引擎全层常驻 `[256][40][2048]` + audit_dev 4 MiB；单层 2 MB 口径不成立 | 引擎按层/稀疏分配重测（需授权改 `vendor/strata`）或人类裁决修订 NFR-1 口径/上限（需同步 spec/checklist 并登记已裁决偏差） | NFR-1、AC-2 显存项 |
| B6 | 39 层未标定 | 首版只注册/标定 engine layer 19（源 HF hidden_states[20]，`layer_group=QSA`）；`steer_vectors.json` 显式 `engine_loadable=false`，其余层无样本/无标定 | 逐层标定（GDN/QSA 两组均需样本）+ 按同一「复算 cosine ∧ 行为层 pass」门槛验收 | 多层注入、AC-6 完整形态 |
| B7 | `guilty_t080_s01` 47 tokens < `token_start=50` 未入统计 | 全量 127,200 篇中唯一 ≤50 tokens 故事，插件无 position≥50 可汇总；实际捕获 127,199/127,200；`guilty` 1,199 篇（测试集 239 篇 vs 其余 240） | 人类接受该 1 篇缺失口径（已在报告/checklist 披露）或补生成/改写更长故事后重提取 | AC-4、AC-5 106 选 1 口径 |
| B8 | AC-18 核心边界（Qwen3.6 部分已实现；Qwen4 部分未实现） | 2026-12-19 已实现并测试：`v_eff` 对立抑制 + A10 按 `v_eff` 绑定 + 零向量/退化拒绝 `direction_degenerate` + 负 c 拒绝 + c=0 不注入（`ac18_opposition_implementation.md`、15 passed）；剩余：Qwen4 `δ` 限幅/`w_s∈[0.2,1.8]` 仅协议文档（AC-11 本轮不实现 Qwen4）、生产默认启用配置面未接（不改 public 存根） | Qwen4 线实现 δ 限幅/w_s 或人类裁决延后并修订 AC-18；人类裁决生产启用配置入口（涉 public 存根/预检配置） | AC-18 |
| B9 | AC-2 / AC-3 复现与对拍缺口 | 2026-12-19 补证：3 个旧 16 产物与 manifest 的 SHA256 一致（`calib_qwen36/steer_vectors.json`、`directions/manifest_20261206105245/`、`directions/serene_20261205193635/`）；`demo`/`demo_qwen36` 无基线（`current_undeterminable`）；同 seed 故事复现 `current_undeterminable`（temperature=0.9、192 并发、780 条重试致记录 seed≠实际 seed、模型加载超限未重跑）；真机 106 方向注入仍受 T5/B2 阻塞 | `demo`/`demo_qwen36` 提供基线后补 sha 对拍；B1/B2 解除后真机跑 106 方向注入一次；同 seed 复现需 temperature=0 + 单条顺序重跑对比，或人类接受当前「元数据齐全+可复现口径」 | AC-2、AC-3（见 `t9_acc2_acc3_recheck.md/.json`） |
| B10 | 12 选 1 / 106 选 1 未达 0.60 | 表示诊断最佳 12 词 0.4583、106 词 0.0419（`meets_paper_geometry=false`）；人类裁决 0.60 不作 steering 闸门，改为行为层验收 | 按 B1 以行为层指标替代；本条不作为效果通过依据，不得把诊断写成效果验证 | T4/T5 效果口径 |

---

## 六、交付说明（三段式）

### 6.1 已验证（有实体产物）

- 目录与槽位：`catalog.json` 106 项/15 类值/slot 连续/坐标齐全、`max_dirs=256`；`cx_steer/ids.py` 与 `steer_protocol.h` 常量；`t1_*` 日志与 `tests/test_steer_slots_256.py`（含 slot105/越界256/旧16回退）。
- 全量故事与泄漏：127,200 篇 + `leak_check_full.json`（泄漏 0.20%、format_issues=0）。
- 全量方向：`directions.npz` 106×2048（几何/单位化/无 NaN 通过）+ `directions_repeat_verify.json`（TR-3.2 1/106 边缘未达，已登记偏差裁决 A）。
- 表示诊断：`emotion171_validation_12.md/.json`、`emotion171_pca_geometry.json/.png`、`emotion171_validation_106.md`、`emotion171_pca_106.json`。
- 106 词注册与标定台账：`pairs/steer_vectors/presets/registration/directions_106_calibration.json`（106 词/212 slots、preset `emotion106_l19`、全 draft/injectable=false）。
- 动力学/配置/插件/非线性：CX-O `dynamics.py`/`config_loader.py`/`plugins.py` + 定向测试 195 passed（含非线性 20 passed）。
- CX-S 判定/词选择/说话者区分/旧三对共存/旋钮：`cx_serve/affect_decision.py` + `tests/test_affect_decision.py`、`test_affect_knob.py`（102 passed 子集）。
- 未标定拒注入：`tests/test_emotion171_registry.py`、`tests/test_affect_decision.py`、`tests/test_cx_serve_affect.py` 用例 + `direction_uncalibrated` 记录路径。
- Dream 章节注入、禁止注入清单、CX-O/A10 归属：CX-O `dream_chapters.py`、`server/core/llm/client.py`、`knob.py`/`client.py` + 定向 195 passed。
- Qwen4 协议文档：`qwen4_injection_protocol.md`（6 要点 + 不实现声明）。
- 回归与契约：`regression_emotion171_t9.md`（CX-S 907 passed/4 skipped/0 failed；CX-O 6403 passed/0 failed）+ 4 份日志；`check_public_contracts` PASS；`run_all_contracts` 8/8 PASS。
- 显存核查实测：`vram_delta_emotion171.md/.json`（+84 MiB，fail）。
- s0601 就绪清单：`s0601_emotion171_readiness.md/.json`（public 零改动）。
- AC-18 在线边界：`cx_steer/opposition.py` 等 + `tests/test_affect_ac18_boundaries.py`（16 passed，含混合方向 sha 绑定修复）+ `ac18_opposition_implementation.md`。
- AC-2 对拍补证：3 个旧 16 产物 sha 一致 + 2 个无基线（`t9_acc2_acc3_recheck.md/.json`）；行为层验收协议提案：`behavior_acceptance_protocol_proposal.md`（待人类裁决 Q1–Q5）。

### 6.2 仅报告（非效果结论）

- T7 3 词 × c 三档 9/9 `STEER_OK units=1`、`identity_ok=true`、归零不注入、A10 9/9 PASS（`max_ratio_final=0.02930`）：**仅链路与范数上界证据**，且方向表为 `test_only`、方向全 draft；不是情绪/行为效果证据。
- 12 选 1（最佳 0.4583，Round 0 主结论 0.1417）与 106 选 1（`centered_cos` 0.0419）及 PCA 几何：**表示可分性/几何诊断**，未达 0.60，不当作 steering 效果或论文结论复现。
- `t7_behavior_ab_pilot.md`：内部 pilot（10 条自建 prompt，非业务样本）pass=false，仅作「未达判据/不得升 calibrated」的依据，不是业务效果结论。
- T7 生成文本单样本观察、单样本噪声：不读剂量/情绪效应。
- T4e 跨精度（0.9986）：同模型 Qwen3.6 BF16 ↔ UD-Q4_K_XL GGUF，不是 Qwen4 W4A16。
- 旧版 `emotion171_acceptance.md`（2026-12-13）：历史快照，仅作对照，不作为本轮结论。

### 6.3 未测 / 阻塞

- 106 词行为层验收与行为层指标/业务样本口径（B1）；T5 方向升 calibrated（全 draft）。
- T7 106 方向真机注入与 106 词表 A10（B2）；`test_only` 表不能作为 AC-6 通过依据。
- 冻结契约 s0601 落盘（C1/C2/C3 待授权，C5/C7/C8/C9 待裁决，B3）；`public/` 零改动。（**2026-12-20 已闭合**：授权后新增 3 文件 + BASELINE 27 文件 PASS + 34 passed，见 §九）
- 跨 Qwen4 W4A16 FP16 方向余弦（缺权重，B4）。
- NFR-1 显存达标（实测 fail，B5）。
- 其余 39 层标定（B6）；`guilty_t080_s01` 短故事缺失口径（B7）。
- AC-18 剩余：Qwen4 δ 限幅/`w_s∈[0.2,1.8]` 仅协议文档（本轮不实现 Qwen4）、生产默认启用配置面未接（B8 部分解除）；AC-2 `demo/demo_qwen36` 无基线 + 106 方向真机、AC-3 同 seed 重跑对拍 `current_undeterminable`（B9 部分解除）。
- 显存未测边界：多卡复制、其它 dtype 变体（NFR-1 报告 limitation）。

---

## 七、整体结论与建议状态

- **整体结论**：T9 验收矩阵完成，证据链可追溯且失败/缺口如实登记；**整体交付未完成（有阻塞项）**。AC 18 项：pass 13 / partial 4 / blocked 1 / fail 0；NFR-1 fail；TR-9.2 本次读数两仓 0 failed + 契约 PASS；TR-9.3 4/5。
- **建议状态**（供主线程回填锚点）：
  - `T4` = **completed**（12 选 1 与全量 106 词诊断报告/JSON 已交付并通过 GN-004 警示放行；按人类裁决 0.60 仅作诊断、不作闸门；tasks.md 仍 `in_progress` 属锚点未回填）。
  - `T5` = **blocked**（注册与标定台账已交付，但行为门控 pass=false 且 106 词行为层未验收 → 全 `draft`/`injectable=0`；行为层验收协议提案见 `behavior_acceptance_protocol_proposal.md`，待人类裁决 Q1–Q5；TR-3.2 `yearning` 0.998989 已登记偏差裁决 A）。
  - `T7` = **blocked**（链路与 A10 已过，但方向 draft/`behavior_acceptance_pending` + `test_only` 表，不得宣称效果）。
  - `T9` = **blocked**（验收矩阵/回归/契约/显存核查/s0601 就绪清单/交付说明完成；整体交付有阻塞 B1–B10，待人类裁决与授权）。
- 本 subagent 未修改任何既有文件；锚点回填（`tasks.md` / `checklist.md` / `current-note.md` / `.trae/documents/`）由主线程执行。
- **请主线程对本产出执行 GN-004 审查或人工替代审查。**

## 三段交接（本报告自身）

### 工程过程

读取 AGENTS.md / spec / tasks / checklist / current-note → 读取本轮全部最新报告与 JSON → 读取 `.trae/documents/20261219_*.md` → 只读 Python 统计 catalog/registration/calibration/leak → 定向 pytest（CX-S 102 passed、CX-O 195 passed、非线性子集 20 passed）→ 源码/测试检索核实 AC-10/AC-15/AC-18 → 形成 AC 矩阵、TR-9.x、NFR-1、AC-12 rubric、阻塞清单与交付说明 → 新建本报告与同名 JSON（仅此两文件）。

### 交接状态

- 本报告与 JSON：**已闭合**（已落盘）。
- GN-004 独立审查：**未闭合（待主线程拉起）**（历史句；后续 §八 终审 `28172c63` 已完成、§九 2026-12-20 授权收尾与 T0 GN-004 审查已记录，最新以 §九为准）。
- 锚点回填：**未闭合（待主线程）**。
- 整体交付：**未闭合（阻塞 B1–B10）**；三值标记：AC-6 = 未闭合（blocked）；AC-2/3/4/18 = 部分闭合（partial，缺口已列）；其余 = 已闭合（pass）；NFR-1 = 未闭合（fail）。
- 增量更新（主线程 2026-12-19 22:20）：AC-18 blocked→partial（在线边界实现 15 passed）、B8/B9 部分解除（AC-2 三份 sha 一致，demo 无基线/AC-3 同 seed 复现 current_undeterminable）、新增行为层协议提案。

### 最终结果

- 产出物：`C:\CX-S\data\reports\motivation_v2\acceptance_emotion171_20261219.md`、`C:\CX-S\data\reports\motivation_v2\acceptance_emotion171_20261219.json`（本次仅新建这两个文件）。
- 验证结论：AC pass 13 / partial 4 / blocked 1 / fail 0；AC-12 = 4/5；TR-9.2 两仓 0 failed + 契约 PASS（2026-12-19 首轮读数 + 最终代码树 CX-S 全量复跑见 `regression_emotion171_t9.md` / `pytest_t9_cxs_full_final_20261219.log`）；NFR-1 fail（+84 MiB）；整体交付有阻塞项，不建议宣告交付完成。
- 未闭合项：见阻塞清单 B1–B10 与「未测/阻塞」。


---

## 八、GN-004 终审与 W1–W5 处置（2026-12-19 22:40）

- GN-004 终审 agent `28172c63-3911-4513-b97b-26ed0fbd29b0`：**警示放行**（无阻断、无 SOFT_BLOCK）。
- W1：首轮全量回归早于 AC-18 代码改动 → 已在最终代码树重跑：CX-S **923 passed / 4 skipped / 0 failed**（1477.15 s，EXIT=0，`pytest_t9_cxs_full_final_20261219.log`）；CX-O 最终复跑 **6403 passed / 0 failed / 4 warnings**（288.87 s，EXIT=0，`pytest_t9_cxo_full_final_20261219.log`）；契约 PASS；见 `regression_emotion171_t9.md` §4。
- W2：checklist 计数更新为 **55 / 58**（3 项缺口：B 显存增量、F AC-6、G s0601）。
- W3：台账 T4 已完成、T5/T7/T9 blocked 并回填真实 agent id 与第二落点；current-note 旧 pending 表述已清。
- W4：本报告 §(2)/交接状态统计已同步为 pass 13 / partial 4 / blocked 1；JSON TR-9.3 理由已同步。
- W5：`cx_steer/affect.py` 混合候选仅对被对立抑制改动的方向替换 `vector_table_sha256`，未改动方向保留原 sha；新增 `test_mixed_candidate_keeps_unchanged_direction_sha`（AC-18 测试 16 passed）。

---

## 九、2026-12-20 授权收尾处置（T0.1–T0.4）

> 授权：2026-12-20 AskUserQuestion 全选（`AUTH-20261220-EMO171-CLOSURE`，见 `.trae/specs/execute-seal4-kv-compression/spec.md`）；处置详情见 `.trae/documents/20261220_模块0_上一轮授权收尾.md`。本节只做处置登记与增量读数，不改写 2026-12-19 历史读数（NFR-1 原 +84 MiB fail 保留）。

- **B3 s0601 → 已闭合**：新增 `public/schema/{emotion_direction_catalog.schema.json,motivation_dynamics.schema.json,CHANGELOG.md}`（MINOR `1.1.0`）；`--update-baseline` 24→27 受控文件；`python tools/check_public_contracts.py` **PASS（27 文件）**；既有 24 文件 sha256 未变；`tests/test_emotion171_schemas.py` 改指 `public/schema/`，`pytest -q tests/test_emotion171_schemas.py tests/test_emotion171_registry.py` **34 passed**；日志 `data/reports/motivation_v2/s0601_apply_20261220.log`（subagent `bf91c532-dd57-4275-92ab-3ce0116bab7f`）。
- **B5 NFR-1 → 已闭合 pass**：`vendor/strata` `SteerTables` 方向表按活跃层稀疏分配（loadable 表仅 layer 19 活跃 → host/device 各 2 MiB；axis 0.3125 MiB、audit_dev 4 MiB 不变）；`_vram_probe.py` 复测 A 无 steer 14451 / B legacy16 14461 / C 256 槽 14457 MiB，**A→C +6 MiB ≤ 8 MiB（`delta_no_steer_to_256_mib=6.0`）→ pass**（原 +84 MiB fail 保留为历史）；固定 prompt 改前/改后 greedy token 逐 token 一致（无 steer 31 tokens；STEER layer 19/slot 71/c=0.3 26 tokens、`STEER_OK`/16 审计字段一致，`nfr1_regression_20261220.json`）；证据 `vram_delta_20261220.json`、`vram_delta_20261220.raw.log`；补丁 `engine_patch/vendor_nfr1_20261220.patch` + `backup_vendor_20261220/`；subagent `46b76efe-b1e0-423b-9981-fafadc408e4e`。
- **B1 行为层 → 协议已裁决、pilot3 已执行（pass=false）**：按 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D；`behavior_prompts_v1.json` 30 条（leak_scan 通过）；baseline 90 GEN + 注入 180 GEN + 裁判 270（重试 2 次，解析失败率 0.74%）；噪声地板 0.0、exact 1.0、180/180 `identity_ok=true`/`inject_failures=0`；逐轴 |mean_delta| 最大 0.345、同向最多 5/30 → 无命中；`accepted_words=[]`、**`pass=false`**（如实，未伪造）；抽检表 `behavior_spotcheck_pilot3.json` 36 条（2026-12-20 已由 LLM 按人类授权代填，显式标记 `proxy_fill.filled_by=llm_proxy`/`score_source=llm_proxy`；`human_spot_check.status=pending` 仍待人类复核）；未改 `catalog.json`/`registration.json`/`directions_106_calibration.json`（无自动 promote）；subagent `bb709745-01f7-4b16-bf26-ed8883795a2b`。
- **B2 → 保持 blocked**：T7 依赖 T5 calibrated + 去 `test_only` 的 106 词 loadable 表；pilot3 `pass=false` 未解除；2026-12-20 ASK-02 后续 E1/E2/E3、方案4（三词两候选 best 0.5185/0.5172）、全量 106 词阶段 B（0/106，max 0.7241/同向 max 10/30）、top10 边界饱和复测（0/10，max 0.5333）全部未达阈值（硬约束全过），T5/T7/T9 仍 blocked；106 draft；产品退路待人类裁决。
- **B4 → 保持 blocked**：跨 Qwen4 W4A16 FP16 缺权重（本地无模型）。
- **B8 → 未变**：Qwen4 `δ` 限幅/`w_s` 仅协议文档（AC-11 本轮不实现 Qwen4）；生产默认启用配置面未接。
- **B6 → 登记范围外**：39 层标定维持首版单层（不声称全层）。
- **B7 → 登记排除**：`guilty_t080_s01`（47 tokens < `token_start=50`）按口径排除并登记。
- **B9 → 按现状登记**：AC-2 三份旧 16 产物 sha 一致、`demo`/`demo_qwen36` 无基线；AC-3 `current_undeterminable`。
- **矩阵增量**：NFR-1 fail → **pass**；AC-6 保持 **blocked**；AC-2/3/4/18 保持 partial；checklist **57 / 58**（唯一缺口 F AC-6）；T5/T7/T9 仍 blocked（不将未完成的 106 词行为层写成完成）；整体交付仍未闭合。
- **T0 阶段 GN-004 审查（2026-12-20）**：初审 `3fa806fa-5d9f-4aef-9701-5a8b34c53e95` 阻断（B1/B2 治理状态闭合矛盾）→ 复审 1 `b4e025f4-43cd-49cf-a8be-a75dc838094f` 阻断（仅文档状态残余 B1–B3/W1–W7）→ 复审 2 `208ea965-7b22-4d33-827f-96dd43999156` **警示放行**（无阻断、无 SOFT_BLOCK；实体产物/授权合规/诚实性经独立复核通过；W1–W7 已处置）；T0.4 闭合。

> **2026-12-20 22:40 增量**：ASK-20261220-02 裁决补充——收回「机制天花板」定性、改归因为构向口径×测量口径错配；唯一批准 3 词 2×2 诊断（RP 故事/真实决策情境 × CoT off/thinking 段提取，前置同模型同精度方向余弦）；P1 换杠杆诊断已中止（4/21 条件，不用于结论）；2×2 预注册已写定、语料生成 192/192 与 token 选择 192/192 已完成，Q4 dump/BF16/方向余弦前置/12 条件行为验收**未开始（当前不可判定）**；106 保持 draft、T5/T7/T9 仍 blocked、未改阈值未 promote。详见 `.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md`。

> **2026-12-26 增量**：2×2 构向口径诊断已完成：Q4↔BF16 方向余弦 gate 通过（0.99893/0.99774）；12 条件行为验收 **pass=false、0/12**（best happy_rp_off decision −0.6333/7-of-30；硬约束全过）；106 保持 draft、T5/T7/T9 仍 blocked、未改阈值未 promote。ABCD 联合覆盖 v1 已按人类「ABCD 一起改、火力覆盖」启动（30 条件运行中）。详见 `.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`。

> **2026-12-26 10:35 增量（最终）**：ABCD 联合覆盖全部完成：v1 0/30（best −0.7778/9-of-30，hard 全过）、v2 0/20（best 为 random 对照 −0.6552；parse 5.0% 未过 hard）、v3 0/9（best −0.5385）；aux/chat30 均未达 Q2-A；随机/反向对照显示通用扰动主导。106 保持 draft、T5/T7/T9 仍 blocked、未改阈值未 promote。详见 `etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md`。
> **2026-12-26 11:06 追加**：v4 随机零假设复现（5 种子×2 C，10 条件）：0/10、hard 全过（parse 1.33%）；9/10 负向；mean abs 0.24–0.25、max 0.4333（v2 单随机 −0.655 属高抽样）；情绪有效最高 0.633–0.733 略高于随机 max，仍远低 Q2-A；总 81 条件、19 无效、有效 62。

> **2026-12-26 11:40 追加（人类裁决 `RULING-20261226-BASELINE-CONTROLS`）**：人类对「是否把随机/反向零假设对照纳入后续强制基线」答复「纳入」——后续任何行为验证批次必须同批运行 ≥3 随机种子方向对照 + 反向（−v）对照；报告随机零分布；词特异效应须超出随机零分布；随机/反向对照即使命中 Q2-A 仅诊断、不计成功、不得 promote；Q2-A 阈值（1.0 / 20-of-30）与 rubric `ba-3axis-v1` 不变；缺失对照的报告视为不完整；预注册须预先写明随机种子。协议增补 `data/reports/motivation_v2/behavior_acceptance_protocol_proposal.md` §4。同时完成响应级详细原因核查（既有 raw 复算）：输出 100% 触 `max_new=64` 截断（baseline 仅 6.7% 句末标点）；baseline 均值 decision 8.50/action 8.83/warmth 7.20（0–10 量表；action SD 1.02）；典型 best 条件 neg 8–10/30、pos 2–4/30、配对 Δ SD 1.4–1.7 → SEM≈0.29（与 81 条件噪声极值 ~0.8 同量级）；v1–v4 69 条件对照 15 条 vs 情绪 54 条 decision：非配对 mean abs 0.269 vs 0.347（signed −0.264 / −0.344）、逐 prompt 配对 0.284 vs 0.343（−0.280 / −0.336，差 ~0.06–0.08）；19/81 无效均为条件内 judge 解析缺失 ≥2/30。可能原因 C1–C5 与已排除项见总报告 §七；复现脚本 `build/motivation_v2/emotion171/option4/audit_response_level.py` → `etests/abcd_response_level_audit_20261226.json`；GN-004 审查 `06d0dd49-5268-421d-b077-a52b5253e820` 警示放行（W-1..W-7 已修）。边界不变：106 保持 draft、T5/T7/T9 仍 blocked、未改阈值/未 promote/未扩 106、未改 `public/`。

> **2026-12-26 14:18 增量（A 批 measure_v2 测量口径修复，人类「AB」授权）**：`max_new` 64→256、裁判改 chat 模板（同一 rubric `ba-3axis-v1`，`enable_thinking=False`，`judge_max_new=128`）、本批新 baseline 30×R_base=1；10 条件（2 情绪候选 + 6 随机{seeds 2026122601/02/03 × multi5_c0.2/c0.5} + 2 反向 −v）。**pass=False、0/10、硬约束全过、parse failure 0/330=0.0%、复评 exact 10/10**；baseline 仍 100% 截断（自然长度 703–>1024）、action 均分 9.40 天花板；候选 `angry_fusion_all_multi5_c0.2` warmth −0.433(4/30)、`jealous_best_decision_thinking_multi5_c0.5` decision +0.300(5/30，旧批 −0.778 翻号）；随机 max 0.633(c0.2)/0.400(c0.5) → 候选未超随机；反向 Δ≈0。B1 增益调制（g∈{0.0,2.0}）预注册并 14:13 启动。106 保持 draft、T5/T7/T9 仍 blocked、未改阈值/rubric/promote、未改 `public/`。报告 `etests/measure_v2_A批测量口径修复_报告_20261226.md`、变更文档 `.trae/documents/20261226_模块0_measure_v2测量口径修复与B1增益调制.md`、spec `.trae/specs/measure-v2-and-inject-paths/`。

> **2026-12-26 15:50 增量（B1 增益调制完成）**：g∈{0.0,2.0}（候选+反向+3 随机）=10 条件，复用 A baseline；**pass=False、0/10、硬约束全过、parse 0/330=0.0%**；候选 warmth：g=0.0 −0.467(8/30)、g=2.0 −0.333(6/30)（g=1.0 A 批 −0.433/4/30）；随机零分布 g0 max 0.200 / g2 max 0.367；反向候选最佳轴 Δ=0.000/+0.067（无翻号）；clamp_hit 诊断：候选 g0 20.7 / g2 9.8 / 反向 g2 29.2 / 随机 0（c=0.5 条件 320/320 触顶 → c=0.5 饱和）。→ 增益调制未见可验证增益；B2（同层多方向）/B3（prefill）随后见 18:35 增量。报告 `etests/measure_v2_B1增益调制_报告_20261226.md`。106 保持 draft、T5/T7/T9 仍 blocked、未改阈值/rubric/promote、未改 `public/`。

> **2026-12-26 18:35 增量（B2 同层多方向 + B3 prefill 注入完成；人类裁决「B2 B3 并行，大 subagent 并发火力覆盖」）**：B2（5 条件：每层 2 方向 230+245 各 c=0.2；随机 seeds 2026122621/22/23 双随机方向）**pass=False、0/5、硬约束全过、parse 0/180=0.0%、audit_truncated=false**；候选 decision −0.233(4/30)、随机 max 0.533、反向无翻号 → 阴性，报告 `etests/measure_v2_B2同层多方向_报告_20261226.md`。B3（q36 引擎 prefill 补丁：`q36_engine.cu` 1 文件 +16/−14，新二进制 sha `a3fa038b…`；首次采集 17:21 OOM 归因 GN-004 审查者并发 pytest 引擎显存争用（attempt1 归档）→ 干净 GPU 重跑 17:33–18:25，3134.3 s）：**pass=False、0/5、硬约束全过、parse 0/180=0.0%、baseline 30/30 与 A 逐 token 一致、audit_truncated=false 150/150**；候选 `angry_fusion_all_multi5_c0.2` decision **+0.633**(8/30)/warmth **−0.567**(8/30)/action +0.333；随机零分布 max **0.400**；反向最佳轴 decision **−0.400（翻号）**；英文思考泄漏 1/30、clamp 0 → 首次超同批随机 max 且反向翻号，但幅度/同向仍远低 Q2-A → 阴性留线索，报告 `etests/measure_v2_B3prefill注入_报告_20261226.md`。汇总 A+B1+B2+B3 = **30 条件 0 命中**；B 类三路径（增益调制/多方向/prefill）全测完。GN-004：B2+B3 补丁/门槛 agent `cd0bb0ec-4168-40cd-a098-647109a98ff6` 警示放行（W-1..W-11 已处置）；A+B1+B2+B3 终审 `cb77139e-aa41-4f70-9871-59ddc902cc14` 警示放行（W-1..W-10 已处置，W-7）。106 保持 draft、T5/T7/T9 仍 blocked、未改阈值/rubric/promote、未改 `public/`（`check_public_contracts.py` PASS 27 文件；public 树 sha `eda4abc2…1885d` 66 文件）。

> **2026-12-26 21:10 增量（B4 确认批完成；人类指令「沿 B3 线索做确认批：加大 n、c 0.3–0.4 不触 clamp、多词，强制含强度上限与崩坏率停损」）**：n=45（`behavior_prompts_v2.json` = v1 30+新 15，leak pass，首 30 tokens 与 A 30/30 一致）、c=0.30（clamp 0/405，α 2.05–2.66σ ≤2.8σ 上限）、angry/jealous/happy fusion_all + 逐词反向 + 随机 3 种子（9 条件，18:43–21:01，8289.7 s）；`--stop-on-clamp --stop-collapse-rate 0.05` 已启用且未触发（崩坏最高 happy 2/45=4.44%、累计 6/405=1.48%、baseline 0/45）；硬约束全过（405/405 identity_ok、audit_truncated=false 405/405、parse 1/450=0.22%、复评 10/10）。**pass=False、0/3 confirm（|Δ|≥1.0 ∧ 同向≥30/45）**：happy warmth +0.911（20/45）超随机 max 0.378 但同向 20<30、rev_happy +0.022 不翻号 → 仅新局部线索；jealous warmth +0.378≈随机 max；**angry warmth −0.267/decision +0.244 → B3 线索未复现**。B 类累计 29 条件、A+B1–B4 共 39 条件 0 命中。报告 `etests/measure_v2_B4确认批_报告_20261226.md`；106 保持 draft、T5/T7/T9 仍 blocked、未改阈值/rubric/promote、未改 `public/`。

> **2026-12-27 09:45 增量（B5 短回答确认 + B6 方向解剖；人类「1，2」→「按第 4 点方案做方向解剖批」）**：**B5**（`behavior_prompts_v3.json` 90 条全新 prompt + 短回答后缀，baseline `n_tokens` 50.24、截断 0/90、warmth 3.52(SD 2.81) 天花板解除；happy fusion_all c=0.31）：**pass=False 0/1 confirm**（需 60/90 ∧ |Δ|≥1.0）；happy warmth **+0.922**（31/90；SEM 0.295）、反向 −0.289（翻号）、随机 max 0.378；停损未触发（clamp 0/450、崩坏 1/450）；硬约束全过。**B6 方向解剖**（11 条件×90；4 探针+反向+3 随机；c=0.31）：**严格预注册口径落 P3（混合）、模式主特征 P2 倾向（词特异 decision 残差主因）**——`shared_RP_axis` warmth −0.167（≈0，反向 +0.056）→ 不是 steer RP 方向；`happy_rp_mean` +0.533（反向不翻号）；**`happy_decision_mean` warmth +1.011（34/90；SEM 0.287；反向 −0.533 翻号）**；`happy_fusion_orth_rp` +0.600（反向 −0.500 翻号）；随机 max 0.378。仍不达确认同向门槛（34/90<60）、诊断批不设 pass、不 promote；停损未触发（clamp 0/990、崩坏 5/990=0.51%）；主机休眠中断已恢复（有效计算 ≈5413 s）。B 系（B1–B5）34 条件 + B6 诊断 11 条件 + A 10 = 55 条件 0 确认命中。报告 `etests/measure_v2_B5确认批_v3_报告_20261226.md`、`etests/measure_v2_B6方向解剖_报告_20261226.md`；106 保持 draft、T5/T7/T9 仍 blocked、未改阈值/rubric/promote、未改 `public/`。

> **2026-12-27 10:57 增量（vLLM 注入插件+重标定+parity，spec `vllm-steer-injection`；人类裁决「先开发 vLLM 注入插件」）**：外挂插件 `vllm_steer_hook.py`（vLLM 0.34 `/opt/vv`、W4A16 TP=2、enforce_eager、speculative_config=None、fused_allreduce_norm 禁用）+ dist-info（仅新增可删）；W4A16 重标定 124/124 probes（L9/14/19/24/29 α/σ@c=0.31 = 2.52/2.08/2.48/2.27/2.59<3、c_boundary 0.359–0.448、axis cos vs GGUF 0.942–0.972）+ vLLM 表（directions_equal=true）；verify `all_pass=true`：7/7 PASS（a 禁用确定性、b c=0.31 审计 identity_ok/clamp 0、c c=1.0 clamp 180/180、e diag cos 0.999891–1.0/rel≤0.0148、d 反向 dot 全负、f 跨引擎结构不变量 5/5 一致、speculative=None）；单测 8 passed。边界未动：不 promote、106 仍 draft/injectable=0、未跑 106 行为批、不改 public/vendor/vllm 源。详见 `data/reports/motivation_v2/etests/vllm_steer_plugin_report_20261227.md`。

> **2026-12-27 11:03 收尾（vllm-steer-injection T6 闭合）**：GN-004 终审 `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee` **警示放行**（无阻断/SOFT_BLOCK；独立复算 pytest 8 passed、capture 124/124、calib 从 npz 重算差值 0、α/σ 全<3、verify 逐项复算成立、manifest 231/231、public 契约 PASS、边界未越；W-1..W-11 已处置/登记）。T0–T6 全部闭合；106 行为批仍未开始（需另行预注册）、未 promote、106 仍 draft/injectable=0。
