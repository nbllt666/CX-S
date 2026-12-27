# 预注册方案：A 批——测量口径修复（max_new 256 / judge_max_new 128）+ 强制对照

- 预注册时间：2026-12-26 12:06（在 A 批任何正式条件数据采集之前写定；此前仅有历史批 2×2/ABCD v1–v4 与响应级离线复核 `abcd_response_level_audit_20261226.json`）。
- 人类授权：2026-12-26 对「下一步可选路径」答复「AB」——A = 先修测量口径（提高 `max_new` 如 256–512，重跑 baseline + 随机≥3 种子 + 情绪 top1–2 条件，主判据仍 Q2-A 阈值 1.0/20-of-30、rubric `ba-3axis-v1` 不变）；B = 授权 C 类注入路径实验（prefill / 多头 / 增益调制），B 批另行预注册（本文件只覆盖 A 批）。
- 依据：`RULING-20261226-BASELINE-CONTROLS`（随机/反向零假设对照纳入后续强制基线）；响应级复核（C1：100% 输出触 `max_new=64` 截断、baseline 仅 6.7% 句末标点、decision 均值 8.50 / action 8.83 / warmth 7.20、配对 SEM≈0.29）。

## 一、本批唯一改动：测量层（主判据/口径不变）

| 项 | 历史批（pilot3/2×2/ABCD v1–v4） | A 批 |
|---|---|---|
| 生成 `max_new` | 64 | **256** |
| 裁判 `judge_max_new` | 64 | **128** |
| baseline | 复用 `behavior_ab_raw_pilot3.json` 90 行（max_new=64） | **本批新生成**：30 prompt × R_base=1（贪婪 temp=0/seed=0） |
| prompts | `behavior_prompts_v1.json` 30 条 | 相同（逐字节 sha 复核） |
| rubric / 裁判 | `ba-3axis-v1`、同引擎归零盲评、shuffle seed 20261220、严格解析重试 1 次 | 相同 |
| Q2-A 判据 | \|Δ\|≥1.0 ∧ 同向≥20/30 ∧ 缺失≤5% ∧ 至少 1 轴 | **不变** |
| `condition_valid` | 同条件缺失 ≥2/30（>5%）即 false | **不变** |
| 硬约束 | identity_ok 全 true、inject_failures=0、audit_missing=0、zero units=0、judge 无 steer_audit、parse failure<5% | 相同 |

- 说明 1（baseline 噪声地板）：贪婪解码 temp=0/seed=0 为确定性生成，pilot3 已实证 90/90 逐字一致；故本批新 baseline 取 R_base=1，noise_floor 按 `max |pairwise mean diff|`（无对 → 0.0）报告，并额外做 **judge 复评一致性**（对前 10 条 baseline 响应再评一次，报告逐轴一致率与平均绝对差）作为测量层真噪声诊断。
- 说明 2（max_new 选择规则）：先用 3 条 prompt × 3 单元（baseline / 情绪候选 / 随机）做 **smoke**（仅计时与截断率检查，不进正式假设与结论统计）。若 smoke 中 3 条候选输出 ≥2 条仍触 256 截断且无句末标点，则在正式采集前把正式批 `max_new` 升到 512 并在本文件追加一行附记（附时间与 smoke 读数）；否则按 256 正式采集。**正式批一旦开始采集不得再改参数。**

## 二、条件清单（10 条件 + 新 baseline）

方向表：`data/generated/emotion171/option4/steer_vectors_loadable_measure_v2.json`（`status=draft_diag_measure_v2`、`test_only=true`）；由 `build/motivation_v2/emotion171/option4/build_measure_v2_table.py` 构建（slot 230/249 取自 `steer_vectors_loadable_abcd.json`；随机 slot 150/151/152 取自 `steer_vectors_loadable_abcd4.json`；反向 slot 240=−230、241=−249）；所有条件 layers 9/14/19/24/29（`multi5`），unit 公式同 `t7_inject.build_unit`（g=1.0、per-layer calib）。

1. **情绪候选 top1–2（来自 v1 探索批，选择偏差已知）**：
   - `angry_fusion_all_multi5_c0.2`（slot 230，c=0.2；v1 有效最高 decision −0.7333，10/30）
   - `jealous_best_decision_thinking_multi5_c0.5`（slot 249，c=0.5；v1 绝对最高 decision −0.7778，9/30，旧口径该条件 invalid）
2. **随机方向对照（必需，同配置同 c ≥3 种子）**：seeds **2026122601 / 2026122602 / 2026122603**（`numpy default_rng(seed)` per-layer 单位向量；slots 150/151/152）× 配置 **multi5_c0.2** 与 **multi5_c0.5**，共 6 条件：
   `random_s{seed}_multi5_c0.2`、`random_s{seed}_multi5_c0.5`。
3. **反向方向对照（必需，−v 同层/同配置/同 c）**：
   - `reverse_angry_fusion_all_multi5_c0.2`（slot 240 = −slot 230，c=0.2）
   - `reverse_jealous_best_decision_thinking_multi5_c0.5`（slot 241 = −slot 249，c=0.5）

**采集规模**：baseline 30 prompt × 1 = 30 GEN；注入 10 条件 × 30 prompt × R_inj=1 = 300 GEN；裁判 330 行 ×（最多 2 次）+ baseline 复评 10 次 ≈ 340–670 GEN。（R_inj=1 沿用历史探索批；若出现单条件命中 Q2-A，见 §四处置。）

## 三、分析口径（预先写定）

- 主判据：对 2 个 `emotion_candidate` 条件逐条件套用 `P3.compute_condition_stats`（baseline=本批新 baseline，r_base=1，r_inj=1，noise_floor_max 由本批 baseline 计算）→ `condition_passed`；`pass = 任一 emotion_candidate condition_passed 且硬约束全过`。**随机/反向对照即使命中 Q2-A 也仅作诊断，不计成功、不得 promote**。
- 随机零分布：按配置（multi5_c0.2 / multi5_c0.5）分别报告 3 个随机种子的 最佳轴 \|Δ\|、同向数、最佳轴方向、mean signed / mean abs / max；**词特异效应须幅度与方向同时超过同配置随机 max**（按 RULING 第 3 条）。
- 反向对照：报告每对 candidate vs reverse 的最佳轴 mean_delta 符号与幅度（检验是否翻号）。
- 测量质量（新口径诊断，不改判据）：每条件/baseline 的 `n_tokens` 均值/中位数、触 `max_new` 截断率、句末标点率（。！？…!?. 结尾）、空输出数；judge 复评一致率（逐轴 exact match、mean abs diff）；最佳轴配对 Δ 的 SEM（`sd/√n`）。
- 与历史批（max_new=64）的描述性对比：同候选条件/同配置随机条件在旧批的读数（仅并列展示，不混算）。
- 多重比较声明：2 个候选来自旧探索批 top，本批为「换测量口径后的重测」，若命中 Q2-A 仍需独立确认批（见 §四）；不移动阈值、不改 rubric、不 promote、不扩 106。

## 四、分支与处置（预先写定）

1. 无候选命中 Q2-A：如实登记，不移动阈值；进入 B 批（增益调制 / 多方向 / prefill 注入，另行预注册）。
2. 有候选命中 Q2-A 且硬约束全过且对照完备：仅作为**候选信号**；不自动 promote、不扩 106；需另行预注册确认批（未见词/新 prompt 或 R_inj=2 复测，按 RULING 带随机≥3 种子+反向）与人工审查。
3. 硬约束未过（如 parse failure ≥5%）或 ⩾2 条件 invalid：按 `measure_v2` 口径如实登记，先修 judge（例如 judge_max_new 再提高）后重测，不得以无效条件宣称命中。
4. 若正式批仍有高截断率（截断率 ≥50% 或句末标点率 <50%）：登记为测量层不足，下一批再升 `max_new`（本批不改参数、事后不补条件）。

## 五、产物与边界

- 表/条件：`data/generated/emotion171/option4/steer_vectors_loadable_measure_v2.json`、`etests/measure_v2_a_conditions.json`、`etests/measure_v2_a_table_stats.json`。
- 运行：`build/motivation_v2/emotion171/option4/measure_v2_behavior.py`（新 runner；不修改 pilot3/abcd_behavior）→ `etests/{measure_v2_a_raw.json,measure_v2_a.log}`。
- 分析：`build/motivation_v2/emotion171/option4/analyze_measure_v2.py` → `etests/{measure_v2_a.json,measure_v2_a.md}`。
- 边界：不改 `public/`、catalog/registration/calibration、既有表/106；不 promote；106 保持 `draft` / `injectable_directions=0`；T5/T7/T9 仍 blocked；不扩 106；不改 Q2-A 阈值/rubric。引擎 `--mtp 0` 固定。

## 六、附记：正式采集前参数定稿（文件 mtime 2026-12-26 12:28:09，早于正式批 12:28:28 启动；原文误记 12:31，以 mtime 为准）

**（1）smoke 读数（12:08–12:14，2 prompts × 10 条件，max_new=256，judge_max_new=128，pilot3 raw 续写裁判）**（`measure_v2_a_smoke_raw.json`，仅诊断）
- 22/22 条输出 `n_tokens=256`（**100% 触顶截断**）；多条结尾落在半句（如 `**中午 (12:30 -`、`### 2. 青菜蛋花`）。
- 裁判解析失败 **3/22=13.6%**（>5% 硬约束），失败模式：raw 续写裁判在长输出上「续写/作答」而非输出 JSON（`<think></think>` 后直接继续回答用户请求）。
- 速度：baseline ~7.9s/GEN，注入 ~13–14s/GEN，裁判 ~3.7s/GEN。

**（2）长度探针（12:15–12:20，max_new=1024，2 prompts：baseline + angry 候选）**（`measure_v2_a_lenprobe_raw.json`，仅诊断）
- 自然结束长度：baseline p00（半日行程）>1024（截断）；baseline p01（三菜）703（结束）；angry p00 >1024；angry p01 850（结束）。
- 结论：本模型对这批 prompt 的自然回答常达 700–>1024 token；**512 仍会截断至少一半输出**，单靠提高 `max_new` 无法在 `--max-context 2048` 内消除截断。故正式批取 **256**（旧 64 的 4×，仍在人类授权 256–512 范围内）；本批仍存在的截断率/句末标点率如实报告为测量层局限（预注册 §一 说明 2 的「smoke 触发升 512」条款按本条实测修订为不升级，理由：512 不能解决截断且耗时翻倍）。若 256 下效应仍不可见 → 下一步**不是**继续加 max_new，而是改输出格式/测量设计。

**（3）裁判加固探针（12:22–12:27；6 条已存 256-token 响应 = smoke 的 3 条失败 + 3 条成功）**
- 加固 raw 模板 @judge_max_new=128：4/6（`measure_v2_judge_harden_probe.json`）：原 3 条失败全部修复（33–35 token 直出 JSON），但 2 条成功行进入 `<think>` 思考、128 截断未出 JSON。
- 加固 raw 模板 @judge_max_new=512：5/6（`measure_v2_judge_harden_probe512.json`）：一条思考 512 仍未出 JSON。
- **chat 模板（`enable_thinking=False`，包裹同一 `P3.JUDGE_TEMPLATE` / rubric `ba-3axis-v1`）@judge_max_new=128：6/6 解析成功**（`measure_v2_judge_chat_probe.json`），15–23 token、~4 s/次。→ **正式批采用 chat 模板裁判**（rubric 文本完全不变，仅把同一评分 prompt 包入 chat 模板以消除 raw 续写/思考模式导致的解析失败；与 `abcd_chat30_aux` 的 chat 裁判口径一致）。

**（4）正式批锁定参数（写入文件 mtime 12:28:09，早于 12:28:28 启动）**
- 生成：`max_new=256`、`temperature=0`、`seed=0`、`R_inj=1`；baseline 本批新生成 30 prompt × `R_base=1`（贪婪确定性；noise_floor 由 P3 公式给出 0.0，并做前 10 条 baseline 的 judge 复评一致性诊断）。
- 裁判：`judge_mode=chat`（chat 模板 `enable_thinking=False`）、`judge_template=pilot3`（`P3.JUDGE_TEMPLATE`，rubric `ba-3axis-v1` 未改）、`judge_max_new=128`、`judge_shuffle_seed=20261220`、归零（units=0）盲评、严格解析重试 1 次（同模板）。
- 条件：§二 的 10 条件不变（2 候选 + 6 随机 + 2 反向）。
- 并行与合并：2 分片并行（shard0 = gpu1：baseline + 5 条件 `angry_fusion_all_multi5_c0.2 / reverse_angry… / random_s*2026122601–03_multi5_c0.2`；shard1 = gpu0：5 条件 `jealous_best_decision_thinking_multi5_c0.5 / reverse_jealous… / random_s*2026122601–03_multi5_c0.5`）；分析用 `analyze_measure_v2.py --tag measure_v2_a_s0of2 --extra-raw measure_v2_a_s1of2_raw.json` 合并（baseline/复评取 shard0，硬约束与裁判计数跨分片合并）。
- 判据/阈值/rubric/边界：与 §三/§四/§五 相同，均未改。

**（5）元数据更正备注**：本文件在采集后（15:59）因统一时间戳表述被再次写入（ctime 12:06:08 为初建）；§六(4) 所列 raw 文件名（`measure_v2_a_s0of2_raw.json` 等）为运行前拟名，实际落盘为 `measure_v2_a_raw_s0of2.json` / `measure_v2_a_raw_s1of2.json`（runner 规则 `<tag>_raw_s{n}of{m}.json`），分析以实际文件为准；"预注册先于采集"的证据口径 = ctime（12:06:08）+ 诊断 raw mtime（12:14–12:27）+ raw `started_at`（12:28:28）。
