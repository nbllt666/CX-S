# current-note（交接锚点）

## 仓库状态（2026-12-13 22:40）

- **CX-S**：全新 `git init`，首次提交 `7d64fa1`（887 文件 / 21.07 MB / `.git` 13.26 MB），工作区干净；`.gitignore` 54 条，已忽略 `data/models`（实测 **121.29 GB**）、`data/generated`（4.26 GB）、`build/engine`（577 MB）、`dist/*.zip`（232 MB）、`vendor/strata`（360 MB）、`data/reports` 二进制、`config.json`、`engine_patch/backup_*`；保留 `contracts/**/*.npz`、`public/config_template/`、`engine_patch/*.patch`。无真实密钥。
- **CX-O**：仓库**早已存在**（main、220 提交、remote `github.com:nbllt666/CX-O`），未重复 init；补 `.gitignore` 后提交 `1af9311`（179 文件 / 4.05 MB），`ahead 1` **未推送**；`models/` 63.6 GB、`py311/`、`node_modules/`、`third_party/`、`config.json`、db 均已忽略；HEAD 密钥扫描 0 命中。
- **卫生**：两仓清理缓存与临时文件 **≈494 MB / 27,439 个文件**；新增两仓 `.editorconfig`、`docs/repo_hygiene.md`（大目录占用、清理命令、恢复顺序）、README 增“仓库结构与运行环境”。
- **未闭合**：① `vendor/strata` 的 6 个未提交改动（T1 槽位 + T9a GBIND）不在父仓版本控制内，只有 `engine_patch/backup_vendor_20261213/` 与 patch 备份；② CX-O 本次提交含 `public/` 契约文件（工作区既有 affect 功能改动），推送前需确认是否走契约流程；③ `tools/voicews_inference.py.bak` 与 DiffSinger 内文件 MD5 不同、可能是唯一副本，未删，待裁决；④ CX-S 未配置 remote、未推送（用户未要求）。

## 活跃 change-id：execute-seal4-kv-compression（2026-12-20）

> 人类指令：`/spec 授权，上一轮闭合后开始实现seal4`。2026-12-20 AskUserQuestion 授权（全选）：① s0601 新增 `public/schema/{emotion_direction_catalog.schema.json,motivation_dynamics.schema.json,CHANGELOG.md}`（MINOR 1.1.0）+ 更新 BASELINE；② 行为层协议默认值 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D；③ 改 `vendor/strata` 做 NFR-1 稀疏分配并复测 ≤8 MiB；④ 其余按建议处置（B4 blocked/B6 范围外/B7 排除/B9 现状登记/B1 回填）。追加工作流：ISTA GSQ-RCO 权重自动量化 + Humming 内核（W4A16/W4A8/W4A4，vLLM 先行 + 小模型端到端 + 35B 脚本，允许联网 clone/安装）；代码发布 `git@github.com:nbllt666/vllm-s.git` 与 `git@github.com:nbllt666/Strata-turbo-steel.git`（Strata 保持一键安装并在新克隆验证）。授权与边界全文见 `.trae/specs/execute-seal4-kv-compression/spec.md`；台账与三段交接以该 spec `tasks.md` 为准。

| 字段 | 内容 |
|---|---|
| 做到哪了 | **T0–T10 = completed**（T9 已完成：vllm-s `a796cef5…`@`cxs-vllm-0.34.0`、Strata `1b8cdc44…`@`turbo-steel`、新克隆构建 `eb7e1f30…`+3 模式冒烟 pass、安全检查 PASS；T10 已完成：整合报告/README/T5b/全量 pytest + GN-004 终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` 警示放行、AC-10 4/5）。T0：s0601 PASS 27 文件/34 passed、pilot3 pass=false、NFR-1 +6 MiB pass、GN-004 T0 复审 2 `208ea965` 警示放行；T1（`42014ef1`）：设计文档 + q36 opt-in dump + 6 runs KV dump（层 3/15/27/39）+ golden + metrics 自测 6/6 + AC-2 64 tokens 一致；T2（`dfa40be7`）：KVSeal 无损页 Python+CUDA，真实 KV 648 页/4,993,024 值 100% bit-exact、CUDA 18/18、真实 KV 压缩比 **1.3024×**（≥1.20× pass）；T3（`3ac8919a`）：SealKV K4V4 参考+CUDA+固定码表 `cptc_L10_b4_table.bin`（sha `faba490a…`），`b_eff` **3.7443**（≥3.5 pass，论文 3.79 未复现）、sealed 区 cosine K **0.998668**/V **0.999382**、attention rel_err mean **0.017670**/p95 **0.055456**/max 0.164714、稳态 3.8191×、CUDA 6/6；T4（`2713d8da`）：`q36_engine.cu` 接线 `--kv seal4_lossless\|seal4_q4` + `--seal4-*` + fail-fast，重建 `strata-q36` sha `de5aafe8…df31fe`，`--kv fp16` 64/64 一致，两模式 READY（1.64 / 0.79 KiB/token，容量 2048）+64 tokens，16 例 exit 2，patch/备份/VENDOR_CHANGES；T5（`61ea6572`）：6 prompts×64 tokens×4 模式 24 次全 exit 0 无 NaN，`seal4_impl_report.md`（sha `6d52b15b…`）+`seal4_metrics.json`（sha `dfc56e7c…`）+`accept_*.log`；GN-004 T1–T5 阶段审查 `f24f3bd5-3982-40ad-a025-e8d97df1fdea` **警示放行**（W1–W10 已处置/登记）；T6（`a7d55ce5`）：GSQ 03fc1648/RCO 9a1e09c0、`/root/quant/venv`、Qwen3-0.6B、数据、pipeline；T7（`f82cdde0`）：GSQ 4-bit 28/28 层 537.5 s → CT checkpoint 1.13 GB，反量化 cosine 0.937612/top-1 101/130/PPL wikitext +15.92%，35B 脚本就绪 `not_run_local_hw_limit`，RCO 未运行偏差；T8（`2a7bc037`）：Humming 0.1.19 转换+verify-one rel_max 1.111e-3 OK，W4A16 pass、W4A8 INT8 dynamic 内核 pass（+1.29% PPL vs 反量化）、W4A4 INT4 质量 fail（cosine 0.439，Unblock 记录），vendor 后补条件 V-1..V-5；T9 已完成。；**T9 = completed**（`acd92d3e-431c-4ad9-a521-4abe9c33df8f`：`/opt/vv` 魔改盘点——唯一本项目魔改 `cxs-residual-hook 0.0.1`、`vllm-gguf-plugin 0.0.5` 属上游；`vllm-s` 以 vLLM `v0.34.0`（`62d4bc3c`）为基底推 `a796cef5…` 到新分支 `cxs-vllm-0.34.0`；Strata 提交 `8d26c80e…`→`1b8cdc44…`（内置 `engine/include/cx_steer/` 头文件修复独立克隆编译）推送到 `turbo-steel` 分支（远端 main 未动）；新克隆 `/root/release/strata-oneclick-test` 文件完整、等价 CMake 构建 `strata-q36` 成功（sha `eb7e1f30…`）、GPU1 fp16/seal4_q4/seal4_lossless 三模式 READY+16 tokens exit 0；安全检查 PASS）；**T10 = in_progress**（整合报告/全量 pytest/锚点/GN-004 终审）。；**T5b 注入轨迹块级自洽性测量已完成**（主线程：真实 STEER 轨迹 dump（p05 337 prompt 未注入 + 300 decode 注入 layer19/slot71/c=0.3，层 3/15/27/39；本地实验构建 `1b8cdc44`+仅 dump 用 decode 钩子，未发布，vendor 已还原）；BMS mean 通道保留 Δ 能量 5.6%–23.2%、误差 1.2%–11.8%；`seal4_q4` Δ cosine 0.84–0.86 / attention ΔO cosine 0.80–0.88；`seal4_lossless` Δ cosine 0.994–0.9993 / ΔO 0.992–0.999；混合块扫描无显著 scale 连坐；未设阈值/门控）；**T10 = in_progress**（整合报告/全量 pytest 完成：1931.06 s / 921 passed / 4 skipped / 2 failed（`pytest_full_seal4_20261220.log`：失败 1 旧断言 `tests/test_engine_patch.py` 已更新并 18 passed；失败 2 `cx_calib.JobManager.wait` Windows 偶发 KeyError flake，cx_calib 未改、隔离重跑通过）；GN-004 终审待发）。；**补充（2026-12-20 用户授权“完成剩余、引擎相关变更推送到 fork”）**：T5b `STRATA_KV_DUMP_DECODE` 钩子已正式提交 `d91aaae62b60bf9f0780e06c96a61da7da01cf68` 并推送 `Strata-turbo-steel` `turbo-steel`（父 `1b8cdc44d`，非 force；文档 `CXS_SEAL4.md` 第5节 + `VENDOR_CHANGES.md` T5b 节 + patch `vendor_t5b_decode_dump_20261220.patch`；发布说明 `data/reports/release/strata_t5b_push.{md,json}`）；本地 `build/engine/strata-q36` 重建 sha `bec8b9ed…f0119`；发布回归 `t5b_publish_regression.json`（fp16 64/64 一致、seal4 两模式 8-token rc=0、dump tokens=3）；W3 全量 pytest 复跑已完成：923 passed / 4 skipped / 0 failed（1426.36 s，EXIT=0，`pytest_full_seal4_final_20261220.log`）。；**W3 已闭合（2026-12-20）**：全量 `CX_STEER_SKIP_BUILD=1 python -m pytest -q` 复跑 → **923 passed / 4 skipped / 0 failed，1426.36 s（23:46），EXIT=0**，日志 `data/reports/pytest_full_seal4_final_20261220.log`（4 skip：CX_CALIB_RUN_ENGINE 未设、3 个引擎构建跳过）。**4 个 skip 项已单独复跑全部通过**：3 个引擎构建项（138.91/134.52/135.84 s，`scripts/wsl_build.sh`，产物 sha 不变）；`test_real_engine_probe_smoke`（77.38 s，`C:/Python314/python.exe` + `CX_CALIB_RUN_ENGINE=1`；修复 `tests/test_cx_calib_jobs.py` 在 Windows+WSL ELF 时经 `wsl.exe` + `configs/models/qwen36_wsl.yaml` 启动；定向重跑 14 passed/1 skipped）；报告 `data/reports/skipped_items_run_20261220.{json,md}`。 |
| 为什么 | 用户要求上一轮遗留阻塞（B1/B3/B5）按授权收尾后开始实现 seal4（SealKV / KVSeal 类 KV 压缩）并落点 vendor 引擎；本轮还纳入 GSQ-RCO 自动量化权重 + Humming 内核与 vllm-s / Strata-turbo-steel 代码发布。T1 先定规范（两模式字节布局/池划分/默认参数/fail-fast/dump/指标）并采真实 KV 金标准与指标框架，供 T2‖T3 并行实现与 T4 接线；dump 选层取 10 个主 QSA 层中等间隔 4 层代表（3/15/27/39）。 |
| 未闭合项 | 本 spec 任务级未闭合项：**无**（T0–T10 全部闭合、checklist 全部勾选；GN-004 终审 `0e96e63d` 警示放行、AC-10 4/5）。保留登记：W3 已复跑闭合（923 passed / 4 skipped / 0 failed，1426.36 s，EXIT=0，`data/reports/pytest_full_seal4_final_20261220.log`；首次全量 1931.06 s / 921 passed / 4 skipped / 2 failed 中 1 旧断言已修、1 既有 Windows flake 已由复跑覆盖）；W4 T5b 离线边界（实验构建未发布、未设阈值）；W5 T9 受限项（未跑完整 `./setup.sh`、未在新克隆重建 q4lite、WSL 无 SSH key）；seal4 v1 限制、b_eff 3.7443<论文 3.79、GSQ verify 规模/仅 MLP/RCO 未运行/W4A4 质量 fail/35B 未执行等已登记；上轮行为层 pilot3 `pass=false` → 方向全 draft；`ASK-20261220-01`/`ASK-20261220-02` 悬空待人类；上轮 T5/T7/T9 仍 blocked（AC-6）、B4 跨 Qwen4 缺权重 blocked。 |
| 接续入口 | 本 spec 已交付闭合（T0–T10）；人类最终验收/后续立项（W4A4 改良、q4 注入轨迹门控阈值、35B 大卡执行、RCO+GSQ 适配、真机 seal4 KV dump 观测等）由人类裁决。总入口：`.trae/specs/execute-seal4-kv-compression/{spec,tasks,checklist}.md`、`data/reports/weight_quant/integrated_delivery_report_20261220.md`、`data/reports/seal4/{seal4_impl_report.md,t5b_injection_consistency.md}`、`data/reports/release/{release_manifest.json,strata_push_and_oneclick.md}`、`.trae/documents/20261220_模块0_{上一轮授权收尾,seal4_KV压缩设计,seal4_KV压缩接入,GSQ-Humming权重量化}.md`。 |
| 人类裁决记录 | 2026-12-20：`AUTH-20261220-EMO171-CLOSURE`（s0601 授权 3 文件 + BASELINE；协议默认值 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D；NFR-1 改 vendor；其余按建议处置）；追加授权 GSQ/RCO clone 安装、小模型下载、vLLM 先行 + vendor 后补、W4A16/W4A8/W4A4、35B 脚本不本地执行；追加授权推送 `vllm-s` / `Strata-turbo-steel` 且 Strata 保持一键安装。 |
| 请示追踪 | `AUTH-20261220-EMO171-CLOSURE`：已执行（T0.1/T0.2/T0.3），T0.4 收尾登记中；**部分处理/待人类复核**：`ASK-20261220-01` 人工抽检 36 条回填（`behavior_spotcheck_pilot3.json`）：**2026-12-20 已由 LLM 按人类授权代填（显式标记：`proxy_fill.filled_by=llm_proxy`、每条 `score_source=llm_proxy`；`human_spot_check.status` 仍 `pending` 需人类复核，不等于 Q4-A 满足）**；`ASK-20261220-02` pilot3 `pass=false` 后 106 词阶段 B/失败处置（Q5-D 仍待裁决）；`public/` 仅授权 3 新文件 + BASELINE，超出范围须另行请示。 |
| 审查状态 | Spec 三件套 GN-004 审查三轮：`c86e2e04-946b-4293-95db-81f914721fa7`（初审警示放行 W1–W7 已修）、`c0ab52fc-7028-4be2-acf9-1dda66ba9495`（工作流 C 复审警示放行 W1–W6 已修）、`95625f4d-56f3-4468-9a15-5df9c134a88a`（工作流 D 第三次审查警示放行 W1–W5 已修）；T0.4 GN-004 阶段初审 `3fa806fa-5d9f-4aef-9701-5a8b34c53e95` 阻断（B1/B2 治理状态闭合矛盾；实体产物与数值经独立复核通过；W1–W6 已修/登记）→ 复审 1 `b4e025f4-43cd-49cf-a8be-a75dc838094f` 仍阻断（仅文档状态残余 B1–B3/W1–W7，已修）→ 复审 2 `208ea965-7b22-4d33-827f-96dd43999156` **警示放行**（无阻断、无 SOFT_BLOCK；实体/授权/诚实性复核通过；W1–W7 已处置），T0.4 闭合；**T1 产出待主线程 GN-004 审查（subagent 语境无法拉起 GN-004，已在设计文档三段交接提醒）**；本 spec 交付前终审见 T10。；**T1–T4/T6/T7/T8 subagent 产出与 T5 报告待 T5/T10 阶段 GN-004 审查（待发起）**；**T5 GN-004 阶段审查 `f24f3bd5-3982-40ad-a025-e8d97df1fdea` 警示放行（无阻断、无 SOFT_BLOCK；W1–W10 已处置/登记）；T7/T8 待 T10 终审覆盖**；**T9 产出待 T10 GN-004 终审覆盖；交付前终审待发起**；**GN-004 交付前终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` 警示放行（无阻断、无 SOFT_BLOCK；AC-10 4/5；W1–W2 已修；W3 已复跑闭合（923 passed/4 skipped/0 failed，1426.36 s，EXIT=0）；W4–W5 已登记）→ T10 闭合、checklist 全部勾选** |

## 2026-12-20 追加：ASK-20261220-02 行为效应止损（E1/E2/E3）与方案 4 全量重提取（已完成；裁决补充见下节）

> 人类 2026-12-20 指令：先按建议停阶段 B、跑 E1/E2/E3；若不行走方案 4（方向重选/重提取）重新提取再测；并明确「全量=全规模」「21:50 回来前不要停止/不要问问题」。106 方向保持 `draft`，未改 Q2-A 阈值，未 promote。

| 字段 | 内容 |
|---|---|
| 做到哪了 | **E1/E2/E3 已完成**（见 `data/reports/motivation_v2/etests/{e1_c_sweep,e2_offline_reanalysis,e3_session_drift}.{json,md}` 与 `e1_e2_e3_summary.md`）；**方案4 三词候选两轮失败**（`option4/behavior_acceptance_pilot4_{contrast_multilayer,token_paired_multilayer}.json`：best |Δ| 0.5185/9-of-30 与 0.5172/10-of-30，pass=false）；**全量 106 词对比源文本重提取已完成（1720/1720，3885.4 s，18 chunks）**；`build_contrast_directions_all.py` 已生成 106 词中心化对比方向（去全局均值后 pairwise cos mean 0.006、与 T5 cosine 0.2725；单层表 `steer_vectors_loadable_full106_contrast_single.json` sha `244e71af…`）；**全量 106 词阶段 B 初筛档（`stage_b_full.py --table ...full106_contrast_single.json`，c=0.3/R_inj=1/N=30，3,180 注入 +3,180 裁判）已完成（19:18:13，13759.0 s = 3h49m）**：`pass=False`、`accepted_words=0/106`、硬约束全过（identity 3180/3180、failures=0、zero OK、parse failures 68/3180=2.14%<5%）；best |mean_delta| **max=0.7241（languid decision）、median=0.2414、mean=0.2842**，≥1.0 词数 **0**、≥0.5 词数 15；best same-sign max=10/30、≥20/30 词数 0；82/106 词最佳轴为 decision（top30 全负）。报告 `etests/full106/behavior_acceptance_106_initial.{json,md}`、`stage_b_analysis.{json,md}`（日志 `etests/full106/stage_b_contrast_single.log`）。随后完成 **top10 边界词 c=0.5 饱和档复测（R_inj=2，selection bias 已声明，诊断性，不 promote）**：`pass=false`、`accepted=[]`（0/10）、硬约束全过（parse 18/600=3.0%）；best |Δ| max=0.5333（numb decision 7/30）；耗时 2726.5 s；报告 `etests/full106/boundary_retest_c05.{json,md}`。**最终结论：E1/E2/E3/方案4三词/全量106词/边界饱和复测全部未达 Q2-A 阈值；106 方向保持 draft、T5/T7/T9 仍 blocked，待人类裁决产品退路（缩强方向/≤3组合叠加/会话级弱先验）**；随后补做 ranks 11–30 饱和档扫测（c=0.5/R_inj=1，20 词，600+600 GEN，2725.5 s）：`pass=false`、0/20、硬约束全过（parse 16/600=2.67%）、max|Δ|=0.5862（pity 10/30）→ **top30 边界词饱和档全部 0 通过**。最终汇总见 `etests/ASK-20261220-02_final_report.md`。 |
| 为什么 | E1 饱和点 c=0.5 最大 |mean_delta|=0.40<1.0、同向≤7/30（且 c=0.1 与 c=0.2 输出逐 token 一致，c=0.5 全量 clamp_sat=5670/5670）；E2 去偏置后同向率≤9/30、baseline 斜率近 0/负；E3 多轮斜率多为负/近零无累积放大 → 判定当前方向效应量不足（「不行」），转入方案4；两轮三词重提取仅把效应推到 ~0.52/10-of-30，按「全量=全规模」扩到 106 词重提取 + 全量阶段 B 初筛档，不移动阈值、不 promote。 |
| 未闭合项 | 全量 106 词重提取已完成；全量阶段 B 初筛档已完成：pass=False、accepted 0/106、max|Δ|=0.7241、同向 max=10/30、硬约束全过；top10 边界词 c=0.5 饱和档复测已完成：pass=false、0/10、max|Δ|=0.5333、硬约束全过；`ASK-20261220-01` 已 LLM 代填（显式标记非人工，human_spot_check 仍 pending 待人类复核）；`ASK-20261220-02` 仍在执行方案4，最终结论待全量结果；`ASK-20261220-02` 策略口径（缩强方向/≤3 组合叠加/会话级弱先验）仍待人类裁决。 |
| 接续入口 | 检查 `data/reports/motivation_v2/etests/option4_extract_all106.log` 进度；完成后跑 `build/motivation_v2/emotion171/option4/build_contrast_directions_all.py` → `stage_b_full.py --table data/generated/emotion171/option4/steer_vectors_loadable_full106_contrast_single.json`；报告落 `data/reports/motivation_v2/etests/full106/`。 |
| 收工指令 | 人类 2026-12-20 收工指令：**下次 ABCD 一起改，火力覆盖（保证速度与成功率）；今天收工。** A=构向口径（对比源/RP vs 真实决策、CoT/提取段、聚合与层）、B=测量与验收口径（行为任务、rubric/指标、样本与统计功效）、C=注入递送/机制（层/位置、decode/prefill、alpha/clamp/gain 调制）、D=其他工程口径细节（chat 模板/语言/精度链路）；下次行动按四项合并覆盖并在预注册中显式冻结变更与判据；仍不跳过证据链，不自动 promote/扩全量。 |
| 新增文件 | `build/motivation_v2/emotion171/option4/{e1_c_sweep.py,e2_offline_reanalysis.py,e3_session_drift.py,make_contrast_stories.py,make_all106_contrast_stories.py,build_contrast_directions.py,build_contrast_directions_all.py,stage_b_full.py,pilot4_runner.py,preflight.py,diag_c_identical.py}`；`data/reports/motivation_v2/etests/`；`data/reports/motivation_v2/option4/`；`data/generated/emotion171/option4/`。 |

## 2026-12-20 22:40 追加：ASK-20261220-02 裁决补充（归因修正）与 2×2 构向口径诊断（进行中）

> 收工前补 spec 三件套：`.trae/specs/ask02-ruling-cot-source-2x2/{spec,tasks,checklist}.md`；GN-004 独立审查 `a25152b1-aed1-4140-bae5-1e1aff7bdc88` **警示放行**（无阻断/无 SOFT_BLOCK；W1–W3 已修、W4 已登记）。

> 人类 2026-12-20 裁决补充：处置不变（106 draft / T5/T7/T9 blocked / 不改阈值 / 不 promote，标注补独立理由「链路 AC 已过 / 行为效应量未达标 / 效应不可复现 r≈0.036」）；停止五条已穷尽杠杆；**收回「机制天花板」定性**，改归因为「构向口径 × 测量口径错配」；唯一批准下一步 = 3 词（angry/jealous/happy）2×2 诊断（对比源 RP 故事/真实决策情境 × CoT off/thinking 段提取），前置为同模型同精度重提一小批并验方向余弦；不扩样、不动阈值、不换评审口径、不重试已穷尽杠杆；产品退路暂缓。

| 字段 | 内容 |
|---|---|
| 做到哪了 | P1 换杠杆诊断按裁决中止（4/21 条件、120/1260 GEN；`lever_diag_p1_raw.json` 标 `aborted_superseded_by_human_ruling_20261220`，未生成统计报告、不用于结论）；2×2 预注册写定（`data/reports/motivation_v2/etests/diag_preregistration_cot_source_2x2.md`，含 thinking 触顶修订）；提示语 96 行/48 对（`cot_source_2x2_prompts.json`，real_decision 泄漏 0）；**语料生成 192/192 完成（2120.1 s，Q4 同款引擎；thinking 96/96 触顶 512 且无 `</think>`、off 96/96 正常）**；**token 选择 192/192 有效**（rp_off 均选 84–90、decision_off 74–81、thinking 239–272；`selection.json`）。 |
| 为什么 | 上一轮效应量卡 0.5–0.7 归因为构向口径（RP 故事/对齐 CoT）与测量口径错位，而非机制天花板；2×2 分别检验对比源（RP vs 真实决策情境）与提取段（answer vs thinking），并用 Q4 同精度提取 + BF16 交叉核对方向余弦作为硬前置；不靠加样本/加 c/换层/多方向混合等已穷尽杠杆。 |
| 未闭合项 | **当前不可判定**：Q4 probe dump（未开始）、q4/bf16 向量提取（未开始）、Q4↔BF16 方向余弦前置（未判定）、方向表（未生成）、12 条件行为验收（未开始）、最终分支判定（未开始）。106 方向保持 `draft`、T5/T7/T9 继续 blocked；ASK-20261220-01 仍为 LLM 代理已填/human `pending`；ASK-20261220-02 待 2×2 结果。收工前未启动长任务，GPU 空闲、无遗留后台进程；dump 冒烟：最长序列（699 tokens）单条 `--prefill 1024` probe dump 成功（rc=0，1 ok，72.7 s 含加载）；全量 86347 tokens、预计 ~28.3 GB；临时目录已清理。 |
| 接续入口 | 从 `python build/motivation_v2/emotion171/option4/extract_cot_source_2x2.py dump` 继续（WSL GPU1，`--prefill 1024`，约 30 GB/15–20 min）→ `q4` → `bf16`（native-bf16 同序列）→ `analyze`（先看 `etests/cot_source_2x2_prereq.json` gate：均值≥0.95 且最小≥0.90）→ `table`（slots 230–241）→ `cot_source_2x2_behavior.py`（12 条件，360 注入+360 裁判）。分段/脚本/预注册详见 `.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md`。 |
| 新增文件 | `build/motivation_v2/emotion171/option4/{make_cot_source_2x2_prompts.py,cot_source_2x2_prompts.json,generate_cot_source_2x2.py,extract_cot_source_2x2.py,cot_source_2x2_behavior.py}`；`data/generated/emotion171/option4/cot_source_2x2/{generated.json,probes.tsv,selection.json}`；`data/reports/motivation_v2/etests/{diag_preregistration_cot_source_2x2.md,cot_source_2x2_generate.log,cot_source_2x2_select.log}`；`.trae/documents/20261220_模块0_ASK-02裁决补充与2x2诊断.md`。 |

## 2026-12-26 06:55 追加：2×2 构向口径诊断完成（0/12 不达标）+ ABCD 联合覆盖启动（进行中）

> 人类 2026-12-26 AskUserQuestion 确认：先跑完 2×2 再启动 ABCD 联合覆盖；B 保留 Q2-A 主判据、新增行为任务/辅助指标。106 方向保持 `draft`、未改阈值、未 promote。

| 字段 | 内容 |
|---|---|
| 做到哪了 | **2×2 已闭环**：Q4 probe dump 192/192（692.9 s，27 GB）→ q4（192×40×2048）→ bf16（192×5×2048；补 `USE_HUB_KERNELS=NO` 修复 fla/triton 缺失；1080.4 s）→ **前置 gate passed（Q4↔BF16 方向余弦 mean 0.99893 / min 0.99774）** → 表 `steer_vectors_loadable_cot_source_2x2.json`（sha `ae1d31662cb83e70…`，slots 230–241）→ 12 条件行为验收（360 注入+360 裁判，1739.7 s，**pass=false、accepted=[]、0/12**，硬约束全过：identity 360/360、failures=0、zero OK、parse 4/360=1.11%）；best happy_rp_off decision **−0.6333（7/30）**，其后 jealous_decision_thinking −0.4138（6/30）、jealous_decision_off −0.3929（7/30）；11/12 最佳轴为负 decision。**ABCD v1 已启动**：预注册 `diag_preregistration_abcd_v1.md`；方向统计 `abcd_directions_stats.json`（5 层 Q4↔BF16 余弦 ~0.999、min≥0.9975；层间 vs L19 mean 0.66–0.88）；表 `steer_vectors_loadable_abcd.json`（sha `9c50a3aa0827c52f`，slots 230–235/242–253，layers 9/14/19/24/29/34/36/39）；条件 30 个（3 词×{best,fusion_all}×{L19_c0.3,multi5_c0.2,multi5_c0.3,multi5_c0.5,multi5_late_c0.2}）；`abcd_behavior.py` 06:58:59 READY，前 2 条件已完成（identity 60/60、failures=0、units 1 与 5 均接受），预计 ~08:30 完成 30 条件。 |
| 为什么 | 2×2 用于检验对比源×CoT 提取段是否翻案并完成同模型同精度硬前置：gate 通过排除精度/对齐问题；四种口径均未达 Q2-A、仍以负 decision 为主 → 按人类「ABCD 一起改、火力覆盖」启动联合覆盖（A 多口径/融合、B 保留 Q2-A 主判据+新增 forced-choice/open 辅助任务、C 单层/多层/晚层/剂量、D 同精度+chat 模板+MTP 关闭），不移动阈值、不扩 106。 |
| 未闭合项 | **ABCD v1 主验收进行中（当前不可判定）**：30 条件尚在注入/裁判；`abcd_v1.json` 未生成；`abcd_aux.py` top 4 辅助任务未开始；最终分支判定/锚点收尾待完成。106 保持 draft、T5/T7/T9 仍 blocked；ASK-20261220-01 human pending。 |
| 接续入口 | 查看 `data/reports/motivation_v2/etests/abcd_v1.log` / `abcd_v1_raw.json` 进度；完成后读 `abcd_v1.json`，取 top 4 条件跑 `abcd_aux.py --conditions data/reports/motivation_v2/etests/abcd_conditions_v1.json --tag abcd_v1 --names <top4>`；汇总结论并更新锚点。详见 `.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`。 |
| 新增文件 | `build/motivation_v2/emotion171/option4/{build_abcd_table.py,build_abcd_conditions.py,make_abcd_behavior_prompts.py,abcd_behavior.py,abcd_aux.py,abcd_behavior_forcedchoice_v1.json,abcd_behavior_open_v1.json}`；`data/generated/emotion171/option4/{cot_source_2x2_q4.npz,cot_source_2x2_bf16.npz,steer_vectors_loadable_cot_source_2x2.json,abcd_directions.npz,steer_vectors_loadable_abcd.json}`；`data/reports/motivation_v2/etests/{cot_source_2x2_prereq.{json,md},cot_source_2x2_behavior.{json,md,raw},diag_preregistration_abcd_v1.md,abcd_directions_stats.json,abcd_conditions_v1.json}`；`.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`。 |

## 2026-12-26 08:35 追加：ABCD v1 结果（0/30 未达标）与 Stage2/Stage3 续跑（已完成，见 10:35 节）

| 字段 | 内容 |
|---|---|
| 做到哪了 | **ABCD v1 主验收完成**：30 条件（3 词 × {best,fusion_all} × {L19_c0.3,multi5_c0.2,multi5_c0.3,multi5_c0.5,multi5_late_c0.2}），900 注入+900 裁判，elapsed 5225.7 s；**pass=false、accepted=[]（0/30）**、硬约束全过（identity 900/900、failures=0、zero OK、parse 28/928=3.02%）；best `jealous_best_decision_thinking_multi5_c0.5` decision **-0.7778（9/30）**，次之 angry_fusion_all_multi5_c0.2 −0.7333（10/30）、jealous_fusion_all_multi5_c0.5 −0.7000（8/30）；median |Δ|=0.3897；25/30 最佳轴为负 decision；A 均值 fusion_all 0.4117 vs best 0.3932；C 均值 multi5_c0.2 0.4520 / c0.5 0.4448 / c0.3 0.4264 / L19_c0.3 0.4095 / late_c0.2 0.2796。**B 辅助任务（top4，auxiliary_only）**：forced-choice delta 全 0.0（baseline C=4/12）；open decision deltas +0.5/+0.25/+0.1667/−0.1667（n=12，same-sign 3/12 等，弱/混合）。**Stage2（ABCD v2）运行中**：`abcd_conditions_v2.json` 20 条件（4 种替代 A 聚合 last1/tailslice32/alltokens/topnorm10 ×3 词 @multi5_c0.5 + prompt_last_decision×3 + random 对照 2 + reverse 对照 3）；表 `steer_vectors_loadable_abcd2.json` sha `79acf6052615ad12`；`abcd_v2` 注入 12/20（identity 360/360、failures=0）；**Stage3（ABCD v3，跨词中心化）** 预注册与表已就绪（slots 140–145，sha `cd93ef4d96f44b15`，9 条件），待 v2 结束后运行。 |
| 为什么 | v1 30 条件仍 0/30、几乎全部负 decision 偏移；进一步检查 v1 fusion_all 的 3 词方向 pairwise cos 0.38–0.61、mean_vec_norm 0.81 说明存在强共享成分，可能是通用负偏移来源；Stage2 用既有 Q4 dump 换 token 聚合（last1/tail32/alltokens/topnorm10/prompt_last）并加随机/反向诊断，Stage3 做跨词中心化去共享成分；均为火力覆盖，阈值不改。 |
| 未闭合项 | **当前不可判定**：ABCD v2 主验收进行中（20 条件未完成）、v2 aux 未开始、v3（9 条件）未开始；总判定与锚点收尾待全部完成。106 保持 draft、T5/T7/T9 仍 blocked。 |
| 接续入口 | 监控 `data/reports/motivation_v2/etests/abcd_v2.log`；完成后跑 `abcd_aux.py`（v2 表从 conditions 读取）与 `abcd_behavior.py --conditions abcd_conditions_v3.json --tag abcd_v3`；汇总至 `.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md` 及 ABCD 总报告。 |
| 新增文件 | `build/motivation_v2/emotion171/option4/{build_abcd2_directions.py,build_abcd3_directions.py,analyze_abcd_v1.py}`；`data/generated/emotion171/option4/{abcd2_vectors.npz,steer_vectors_loadable_abcd2.json,steer_vectors_loadable_abcd3.json}`；`data/reports/motivation_v2/etests/{diag_preregistration_abcd_v2.md,diag_preregistration_abcd_v3.md,abcd_conditions_v2.json,abcd_conditions_v3.json,abcd2_directions_stats.json,abcd3_directions_stats.json,abcd_v1.{json,md,raw},abcd_v1_analysis.{json,md},abcd_v1_aux.{json,md}}`。 |

## 2026-12-26 10:35 追加：ABCD 联合覆盖全部完成（0 通过）——随机/反向诊断定位通用扰动

> 人类 2026-12-26 确认启动（先 2×2 再 ABCD；B 保留 Q2-A 主判据+新增行为任务/辅助指标）。全过程未改 Q2-A 阈值/rubric，未 promote，106 保持 `draft`，T5/T7/T9 仍 blocked。

| 字段 | 内容 |
|---|---|
| 做到哪了 | **2×2 完成**：前置 gate 通过（Q4↔BF16 12 方向 cos mean 0.99893 / min 0.99774）；行为 0/12（best happy_rp_off decision −0.6333/7-of-30；硬约束全过；360+360 GEN，1739.7 s）。**ABCD v1 完成**（30 条件，900+900 GEN，5225.7 s）：0/30、硬约束全过（parse 28/900=3.11%）；best `jealous_best_decision_thinking_multi5_c0.5` decision **−0.7778（9/30）**；median |Δ|=0.3897；25/30 最佳轴为负 decision。**ABCD v2 完成**（20 条件，600+600 GEN，3293.3 s）：0/20；parse 30/600=**5.0%** → `parse_failure_rate_lt_0.05=false`（硬约束未全过，仅探索性）；**best 为诊断对照 `control_random_L19_c0.3` decision −0.6552（9/30）**，最强情绪条件 `angry_tailslice32_multi5_c0.5` −0.6429（8/30）低于随机；反向方向仍为负（−0.2222~−0.3704）、不翻号。**ABCD v3（跨词中心化）完成**（9 条件，270+270 GEN，1471.7 s）：0/9、硬约束全过（parse 13/270=4.81%）；best happy_centered_fusion_dec decision −0.5385（5/30）；去共享成分未增大效应。**B 辅助（auxiliary_only）**：v1 forced delta 全 0、open decision +0.5/+0.25/+0.1667/−0.1667；v2 forced delta 全 0、open decision +0.5/+0.333/+0.333 vs random +0.083（n=12 弱信号）；**chat30**（原 30 prompt chat 模板版）全 `q2a_like=false`，最大 jealous_fusion_all decision +0.3667（14/30），随机对照 decision +0.4/action +0.3667 与情绪相当。**今日总判定：0 条件达 Q2-A，最高 |Δ|=0.7778（9/30，v1 该条件 condition_valid=false；有效最高 −0.7333/10-of-30）、同向最高 11/30；71 条件中 18 个 condition_valid=false（2×2 1/12、v1 6/30、v2 8/20、v3 3/9），有效 53/71**。 |
| 为什么 | 2×2 gate 通过排除同精度/层对齐；v1 全负 decision 提示通用偏移；v2 随机对照=最强、反向不翻号；v3 中心化不增大；chat30 随机仍相当 → 随机/反向/中心化/chat 模板对照**提示（诊断性假说，待复现，非定论）**当前 Q2-A raw prompt+三轴盲评下 <0.8 偏移可能主要是**任意扰动导致的通用负 decision 偏移 + 选择/测量噪声**；未观察到词特异强效应，也不能据此下机制结论。 |
| 未闭合项 | 今日 ABCD 全阶段未达 Q2-A；v2 因 parse 5.0% 未过硬约束（探索性）；B 辅助 n=12/30 弱且 forced-choice 有 C 比例 ceiling；106 保持 draft、T5/T7/T9 仍 blocked；产品退路/下一步方向待人类 13:00 裁决。 |
| 接续入口 | 总报告 `data/reports/motivation_v2/etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md`；预注册 `etests/diag_preregistration_{cot_source_2x2,abcd_v1,abcd_v2,abcd_v3}.md`；报告 `etests/{cot_source_2x2_behavior,abcd_v1,abcd_v2,abcd_v3}.{json,md}` + `abcd_v1_aux/abcd_v2_aux/abcd_v1_chat30_aux.{json,md}`；锚点 `.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`。 |
| 新增文件 | `build/motivation_v2/emotion171/option4/{build_abcd2_directions.py,build_abcd3_directions.py,analyze_abcd_v1.py,abcd_chat30_aux.py}`；`data/generated/emotion171/option4/{abcd2_vectors.npz,steer_vectors_loadable_abcd2.json,steer_vectors_loadable_abcd3.json,steer_vectors_loadable_abcd_chat30.json}`；`data/reports/motivation_v2/etests/{diag_preregistration_abcd_v2.md,diag_preregistration_abcd_v3.md,abcd_conditions_v{2,3}.json,abcd2_directions_stats.json,abcd3_directions_stats.json,abcd_v2.{json,md,raw},abcd_v3.{json,md,raw},abcd_v2_aux.{json,md},abcd_v1_chat30_aux.{json,md},ABCD联合覆盖_v1_v2_v3_报告_20261226.md}`。 |


**2026-12-26 11:06 追加（v4 随机零假设复现）**：`abcd_v4`（5 种子 × {L19_c0.3, multi5_c0.5}，10 条件，300+300 GEN，1571.8 s）`pass=false`、0/10，硬约束全过（parse 4/300=1.33%，1/10 条件无效）；best `random_s2026122604_L19_c0.3` decision **−0.4333（8/30）**；9/10 最佳轴负向；L19_c0.3 mean abs 0.240 / multi5_c0.5 0.248、max 0.4333。结论：随机通用负向偏移可复现，但 v2 单随机 −0.6552 属高抽样；情绪方向有效最高 0.6333–0.7333 略高于随机 max 0.4333，仍远低 Q2-A；今日总 81 条件（v1/v2/v3/v4 + 2×2）中 19 个 condition_valid=false、有效 62/81，0 命中；106 保持 draft、T5/T7/T9 blocked、未改阈值未 promote。v4 文件：`abcd_v4.{json,md,raw}`、`abcd_conditions_v4.json`、`abcd4_random_stats.json`、`steer_vectors_loadable_abcd4.json`、`diag_preregistration_abcd_v4.md`。

## 2026-12-26 11:40 追加：人类裁决「纳入」——随机/反向零假设对照成为后续强制基线 + 详细原因汇报

> 人类 2026-12-26 对「是否把随机/反向零假设对照纳入后续强制基线」答复「**纳入**」；要求「汇报详细情况，可能原因等」。裁决编号 `RULING-20261226-BASELINE-CONTROLS`。

| 字段 | 内容 |
|---|---|
| 做到哪了 | 裁决已落盘：后续任何方向注入行为验证批次（Q2-A 主判据批次与辅助任务）必须同批运行 **≥3 随机种子方向对照** + **反向方向（−v）对照**；报告随机零分布（best \|Δ\|、同向数、轴分布、signed/mean abs/max）；词特异效应须超出随机零分布（幅度超过随机 max 且方向一致）；随机/反向对照即使命中 Q2-A 仅诊断、不计成功、不得 promote；**Q2-A 阈值（1.0 / 20-of-30）与 rubric `ba-3axis-v1` 不变**；缺失对照的报告视为不完整；预注册须预先写明随机种子清单。落盘：总报告 §六/§七、协议提案 `behavior_acceptance_protocol_proposal.md` §4、spec/checklist（AC-8、13/13 勾选行）、ASK-20261220-02_final_report §十四、验收矩阵 md/json、变更文档、manifest。详细原因核查（既有 raw 复算）：输出 100% 触 `max_new=64` 截断（baseline 仅 6.7% 句末标点）；baseline 均值 decision 8.50/action 8.83/warmth 7.20（action SD 1.02）；典型 best 条件 neg 8–10/30、pos 2–4/30、配对 Δ SD 1.4–1.7 → SEM≈0.29（与 81 条件噪声极值 ~0.8 同量级）；69 条件对照 15 条 vs 情绪 54 条 decision mean abs：非配对 0.269 vs 0.347（signed −0.264 / −0.344）、配对 0.284 vs 0.343（−0.280 / −0.336，差 ~0.06–0.08）；19/81 无效均因条件内 judge 解析缺失 ≥2/30。可能原因 C1–C5（C1 测量口径信噪比过低；C2 任意扰动通用负向偏移；C3 方向缺词特异决策语义/线性单方向不足；C4 注入路径与提取状态分布不匹配[未测]；C5 多重比较与无效条件选择偏差）；已排除：同精度/层对齐、MTP、对比源×CoT 段、单纯加 c/换层/晚层。复现脚本 `build/motivation_v2/emotion171/option4/audit_response_level.py` → `etests/abcd_response_level_audit_20261226.json`（对照 15 条 vs 情绪 54 条：非配对 mean abs 0.269 vs 0.347、配对 0.284 vs 0.343）。GN-004 审查 `06d0dd49-5268-421d-b077-a52b5253e820` **警示放行**（W-1..W-7 已修：非配对/配对口径标注、句末标点 0–5/30、v4 负向细分 6 decision+3 warmth、2×2 parse 统一 4/360=1.11%、2085 条口径、checklist 13/13、复现脚本/JSON）。 |
| 为什么 | 2026-12-26 全部 81 条件 0 命中；v2 随机对照 ≈ 最强情绪、v4 多随机种子复现通用负向偏移（9/10 负向、mean abs 0.24–0.25、max 0.4333），反向不翻号、中心化不增大、chat30 随机与情绪相当；若后续仍只报「注入 vs 无注入」的差值，会把通用扰动误读为情绪方向效应，故把对照纳入强制基线（不改变主判据阈值/promote 规则）。响应级核查进一步显示 64-token 截断 + 8.5 天花板 + 稀疏大负跳使当前测量信噪比极低（SEM≈0.29）。 |
| 未闭合项 | 今日 0 条件达 Q2-A（81 条件、19 无效、有效 62/81）；106 保持 `draft` / `injectable_directions=0`、T5/T7/T9 仍 blocked；v2 因 parse 5.0% 未过硬约束（探索性）；ASK-20261220-01 human_spot_check 仍 pending（LLM 代理已填）；产品退路/下一步路线（B 测量改造、C 注入路径、增益调制 buff、是否重建 106）待人类裁决；新版 vLLM 默认 MTP 的 `speculative_config` 核对登记为后续事项。 |
| 接续入口 | 读 `data/reports/motivation_v2/etests/ABCD联合覆盖_v1_v2_v3_报告_20261226.md` §六（裁决）/§七（详细情况与可能原因 C1–C5）；协议增补 `data/reports/motivation_v2/behavior_acceptance_protocol_proposal.md` §4；变更文档 `.trae/documents/20261226_模块0_2x2构向口径诊断结果与ABCD联合覆盖启动.md`；`.trae/specs/abcd-combined-coverage/`（13/13 勾选行 / AC-1..AC-8）。若人类新授权实验：先按 §4 在预注册写随机种子（≥3）+ 反向对照，同批运行；不改 Q2-A 阈值，不 promote、不扩 106。 |

## 活跃 change-id：expand-emotion-directions-171（2026-12-13，2026-12-20 授权收尾更新）

> 2026-12-20 授权收尾：s0601 已落盘（public 3 新文件 + BASELINE 27 文件 PASS + 34 passed）、NFR-1 显存复测 **pass（+6 MiB ≤8 MiB）**、行为层 pilot3 执行但 **pass=false**（`accepted_words=[]`，未自动 promote，抽检 36 条 `pending`）；T5/T7/T9 仍 `blocked`（AC-6）；checklist **57/58**（唯一缺口 F AC-6）；B3/B5 闭合、B2/B4 blocked、B8 未变、B6/B7/B9 按授权登记；详见 `.trae/documents/20261220_模块0_上一轮授权收尾.md`。
> 下表为 2026-12-19 快照（历史保留）：其中 s0601 待授权、NFR-1 +84 MiB 待裁决、行为协议待裁决等均为当时状态，最新处置以上方 2026-12-20 说明与 `execute-seal4-kv-compression` 节为准。

| 字段 | 内容 |
|---|---|
| 做到哪了 | **T0/T1/T3/T6a/T6b/T6c/T6d/T7b/T7c/T8 = completed**（目录 106、槽位 256 真机 slot=105、12 方向提取 cosine 0.9995、动力学 63 passed、配置/插件 68 passed、CX-S 判定 18 passed、旋钮 23 passed、Dream 章节 20 passed、禁止注入 34 passed、Qwen4 文档）；**T2 = completed**（127,200 篇全量生成 2026-12-19 16:25:51 完成，0 失败/0 坏行/9 长度异常，泄漏 255=0.20% → `leak_check_full.json`）；**T4 = completed**，**T5/T7/T9 = blocked**（均附 Blocked By/Unlock Condition）。T4 未达 0.60：故事级 0.4583、token 级 5 层嵌套选层 0.4313、PCA 单轴部分对齐（故事级 PC1-valence r=−0.50、PC2 混合两轴；token 级 PC1-valence −0.63、PC2-arousal −0.76），前两主成分累计不足 50%，无干净二维结构，`meets_paper_geometry=false`。已后台启动论文规模生成并在 **23:00 手动停止（收工）**：实际磁盘 **1,368 篇**（happy 928 篇/78 主题，其余 11 词各 40/20 主题；daemon_state 记录 3 批共 860 篇），已存残差仅 480 token 级 + 120 故事级（**不存在 902 篇残差**）；5.86s/篇、零失败批、断点 `stories/daemon_state.json` 可续。**GN-004 阶段审查 `2812c0b4` 警示放行，F1～F6 已全部修复**：F1 Dream decider 改走 CX-S `/v1/affect/decision`（13 passed，失败回退标 degraded）；F2 loadable 表 `test_only=true` 且生产零引用；F3 vendor 6 文件备份 + 全量 995 行 patch + T1-only 108 行 patch；F4 note 措辞；F5 注释；F6 顺序回归 CX-S 870 passed（1 既有 flaky）、CX-O 6403 passed、契约三项 PASS。原因分析见 `data/reports/motivation_v2/t4_root_cause_analysis.md`（2026-12-18 修订：根因重排为主题主导 + 高维过拟合）。**T4d 零 GPU 配对差分（`t4d_paired_difference.md/.json`）**：token 480 同词方差解释率 +1.73%→+6.14%、paired 12 选 1 0.4437→0.5500（仍 <0.60）；故事 120 −5.34%→−0.40%（仍负）；共享主题学习曲线外推 m=99 仅 0.543(L20)/0.573(L30)<0.60；结论=按现协议续跑 21h 无意义。**T4e 跨精度（2026-12-18）**：Qwen3.6 BF16 ↔ UD-Q4_K_XL GGUF 同 120 篇 → 最佳对齐引擎 dump layer 19（= HF hidden_states[20]），方向余弦均值 0.9986（min 0.9979/max 0.9991）、raw 0.9998、12 选 1 0.4583 vs 0.4583；引擎 layer 20 方向余弦 0.964（acc 0.4667）→ **层索引差 1 层**；按人类裁决注入改引擎 layer 19（T5 源行 20→19），T7 重跑 13 轮通过（9/9 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`、归零两轮无审计，新表 sha `f3ccfdb4…c744d4`，layer19 QSA 标定 h_norm=3.1592/p_bar=−0.003457/sigma=0.385469）；**2026-12-19 收尾**：T5 注册产物同步 engine layer 19（源 HF hidden_states[20]→engine 19，QSA；preset `emotion12_l19`），标定 gate 改为「复算 cosine ∧ 行为层验收报告 pass」，无报告→draft/`behavior_acceptance_pending`；首版 3 词 jealous/afraid/nostalgic 落地（`pilot3_selection.json`，slots 71/85/45）；T7 用该 3 词重跑 13 轮通过（9/9 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`、归零两轮无审计，新表 sha `45a7434…612d78`）；**A10 layer 19 3 词×3 档 9/9 PASS**（`t7_a10_layer19.json`，全局 max_ratio_final=0.02930 ≤ ε_QSA=0.07）；含 `test_only/warning` 的表被引擎接受 `LOAD_OK`（该项闭合）。**行为层内部 pilot（2026-12-19）**：`t7_behavior_ab_pilot.{json,md}`（10 条自建意图脑 prompt，layer 19，3 词 × c 三档，`--fixed-experts` greedy；baseline 两次逐字一致、噪声 0）各条件三维均值差最大 |0.7|（jealous decision c0.1 −0.7），无词达判据 → `behavior_acceptance_12.json` `pass=false`、`accepted_words=[]`；T5 仍 `draft`、reason=`behavior_acceptance_failed`。**W4A16 全量尝试**：vLLM 0.34 已装 `/opt/vv`；从 HF 下载 `88plug/Qwen3.6-35B-A3B-W4A16`（compressed-tensors W4A16，21.1GB，HF_TOKEN）；此前 WSL hf_xet 失败（0.47GB 后 `error decoding response body`）。**2026-12-19 W4A16 已下载校验完成**：宿主机 96 并发 Range 分块（`_dl_host.py`）5035/5035 块完成，`model.safetensors` 21,114,963,360 字节，sha256 `6a9c0888…23272b` 与 HF 当前 LFS 一致（末次状态写入 `dl_host_state.json` 曾 WinError 5 竞争，不影响权重）。**vLLM READY**：`_run_vllm.py` 以附加 wsl 前台会话保持 `vllm serve Qwen3.6-35B-A3B-W4A16`（TP2 单实例，端口 8001，模型名 `qwen36-w4a16`，max-model-len 2048，`--enforce-eager`，`--max-num-seqs 256`，`--max-num-batched-tokens 8192`；nohup 后台会被 WSL 回收）；加载 193.8/213s、每卡权重 9.89GiB；`/v1/models` 200、smoke `jealous_t000_s02` 通过（115 tok）。吞吐基准：并发 8/32/64/128/192 → 44.3/170.5/333.1/676.4/914.1 tok/s，单条 117 tok ≈18.4s。**2026-12-19 中午：双 TP1 实测否决 + TP2 nvfp4 KV 续跑**：双 TP1（每卡一实例，prefetch offload 12/40 层≈5.67GB）READY 但单实例 32 并发仅 14.9 tok/s（0.16 篇/s，慢约 25×，根因=每步约 5.2GB 权重走 PCIe）；已清理进程。模型已复制到 WSL ext4 `/root/models/Qwen3.6-35B-A3B-W4A16`（启动提速）。人类裁决「TP2 + fp8 KV 实测」→ 追加「试试 nvfp4kv」→ 实跑 `--kv-cache-dtype nvfp4` TP2：后端自动选 FLASHINFER（FlashAttention 不支持 nvfp4），JIT 首编约 1min，KV cache 253,184 tokens（bf16 205,209，+23%），并发 32/128/192 = 185.8/694.4/1038.9 tok/s（bf16 170.5/676.4/914.1，192 并发 +13.7%），样本通顺 → 保留 nvfp4。**2026-12-19 11:47 起最终续跑（TP2 + nvfp4 KV）**：中途用户提出「专家分开在两张卡」，查到 vLLM 0.34 内置专家并行 `--enable-expert-parallel`（`-ep`）/`--expert-placement-strategy`/`--all2all-backend`/`--enable-eplb`/`--enable-ep-weight-filter`，权重分解 routed_experts=15.469 GiB(78.7%)；实测 `DP=2 + TP=1 + EP=2 + nvfp4`（`_run_vllm_dp2ep2.py`，两引擎各 128/256 专家、`AgRsAll2AllManager`、`MarlinExperts`、单卡权重+非torch 13.17 GiB、KV 59,136 tokens/引擎）跑通但基准 32/128/192 并发 = 162.2/337.7/466.1 tok/s，**慢于 TP2+nvfp4（185.8/694.4/1038.9）约 2.2×**（无 P2P，40 层 MoE 每步 allgather+reducescatter 压 PCIe/SHM）→ 已清理并回退 TP2+nvfp4；期间磁盘累计 12,739 篇 0 坏行。TP2+nvfp4 11:47:10 READY（KV 253,184 tokens）；11:47:36 起 `gen_stories_vllm.py --kv-dtype nvfp4 --concurrency 192`（tool bg id `tnhzxyxqvd`；vLLM bg id `wvevrquwtj`），existing=12,739（旧 Q4 1,369 + W4A16 bf16 KV 8,210 + W4A16 nvfp4 KV 3,160）→ pending 114,461；状态 `data/reports/motivation_v2/gen_vllm_state.json`，日志 `data/reports/motivation_v2/vllm_w4a16_8001.log`；新样本带 `kv_cache_dtype` 字段。跨 Qwen4 W4A16 仍未测。 |
| 为什么 | 用户要求注入改为 171 情绪方向体系（实际清单 105 情绪 + 奶茶 = 106）、按论文规模生成故事、新增理性↔情绪化强度旋钮与非线性动力学、判定与模型推理归 CX-S、Dream 与主 LLM 同受注入但按章节拐点切换、摘要/记忆管理禁止注入。 |
| 未闭合项 | ① T4 达标（0.4583<0.60；T4d 已判掉全量续跑；2026-12-18 人类裁决：0.60 不作 steering 闸门、改行为层 A/B 验收；表示倾向 token content_mean，但「content_mean vs 故事均值」与「L30 vs L20」受主题数/噪声混淆，逐类召回已按 token 级重算；跨模型/跨精度方向余弦为 §7.3 硬前置——T4e 已测同模型 BF16↔Q4 GGUF：方向余弦 0.9986、12 选 1 与 BF16 相同；层约定已裁决并同步（T5/T7 统一 engine layer 19，源 HF hidden_states[20]）；跨 Qwen4 W4A16 仍缺权重；**2026-12-19 全量 106 词诊断完成**：`emotion171_validation_106.md` + `emotion171_pca_106.json`（PCA PC1–PC5 27.73/19.02/15.58/4.76/3.97%，PC1×valence −0.7255 / ×arousal +0.3650；两两 cos mean −0.0044 / min −0.8105 / max 0.9793；106 选 1 留出 topic 0..79→80..99：raw_cos 0.01423 / centered_cos 0.04190 / euclid_mu 0.04014 vs baseline 0.009434——未达 0.60 仅记录诊断，不作效果验证）；② T5 已全量 106 词注册（2026-12-19）：`pairs/steer_vectors/presets/registration.json` 106 词/212 slots、preset `emotion106_l19`、`directions_106_calibration.json` 106 条全 `draft`/`injectable=false`（105 条 `behavior_acceptance_failed`、`yearning` `verify_cosine_below_0.999` + `accepted_by_human=true`；`dir_registry_sha256=d7ea727801d30ca0dd33ccbf4a73bfae70098ba74b3ee435127027ccc7ba274a`；`tests/test_emotion171_registry.py` 14 passed、`check_public_contracts` PASS、`catalog.json` 未 promote）；106 词行为层验收未开始；③ T7 链路+A10 已闭合（9/9 PASS，max_ratio_final 0.02930），但 **T7 = blocked**（方向全 draft、test_only 表；真机可注入依赖 T5 calibrated + 106 词 loadable 表），行为层效果未闭合；④ T2 全量 127,200 篇**已完成**（2026-12-19 16:25:51，`gen_vllm_state.json` status=done、114,461/114,461、failed=0、outliers=9；106 文件各 1,200 篇、0 坏行；泄漏 255=0.20%、format_issues=0 → `leak_check_full.json`）；⑤ **T3 已闭合（已登记偏差，人类裁决 A，2026-12-19）**：`directions.npz` 106×2048（W4A16 vLLM run1）、127,199 篇（缺 `guilty_t080_s01` 47 tokens<token_start=50）、行范数 1.0/0 NaN/Inf；run1 vs run2 逐词方向 cos mean 0.999834、105/106 词 ≥0.999，仅 `yearning` 0.998989（delta_norm 0.0227 最小）→ `directions_repeat_verify.json` `pass_ge_0.999=false`；**人类裁决选 A：接受边缘偏差、如实记为未达阈值**；T4 已补全量 106 词诊断、T5 已全量 106 词注册（全 draft，见①②）；⑥ 契约 §7.9/§7.10 待人类追认；⑦ 已闭合：含 `test_only=true/warning` 的 loadable 表被引擎接受 `LOAD_OK`（T7 重跑）；⑧ **T9 验收矩阵（2026-12-19）**：AC pass 13 / partial 4（AC-2/3/4/18）/ blocked 1（AC-6）/ fail 0；AC-12 rubric **4/5**；NFR-1 **fail**（256 槽显存实测 +84 MiB > 8 MB，`vram_delta_emotion171`）；TR-9.2 最终代码树两仓 0 failed（CX-S **923 passed/4 skipped/0 failed**，1477.15 s；CX-O **6403/0 failed**，288.87 s）+ 契约 PASS；阻塞 B1–B10（B1 行为层口径待人类定义`behavior_acceptance_protocol_proposal.md` Q1–Q5、B3 s0601 待授权`s0601_emotion171_readiness.md`、B4 跨 Qwen4 缺权重、B5 NFR-1 fail、B6 39 层未标定等）；整体交付未闭合（T5/T7/T9 = blocked）；⑨ **待办（用户 2026-12-19 收工指定）**：`seal4` = KV 压缩方式（用户确认即 SealKV / KVSeal 这一类，两者接近、几乎同一类方法）：**SealKV**（arXiv:2612.02036v1，2026-12-01，Yang/Tri Dao/Netravali/Saha/Balın）——sealed-block trellis 编码量化 + 块均值减除（BMS）+ 融合反量化注意力 kernel；免离线标定；3–4 bit 近无损、2 bit SOTA（2.41 bit，Qwen3-14B 掉点 0.37）；集成 vLLM，64K 上下文 decode 峰值吞吐 2.81×@4bit / 3.44×@2bit（vs BF16）；**KVSeal**（arXiv:2611.40469，2026-11-30，Liang/Mi）——4-bit 指数码+逃逸记录的无损 KV 页压缩，约 1.3× KV 压缩、端到端 1.19× 加速。计入待办：待评估/接入（与现有 `kv_cache_dtype=nvfp4` 对比或替换路径待定），尚未开始。 |
| 接续入口 | 读 `.trae/specs/expand-emotion-directions-171/{spec,tasks,checklist}.md`；恢复生成（T4d 证据建议暂不续跑故事级）：`python build\motivation_v2\emotion171\gen_daemon.py --topics 100 --per-topic 12 --max-hours 2 --batch-words 1 --batch-topics 25`；提取：`extract_token_level.py` / `extract_directions.py`；验证：`evaluate_token_level.py`；注册：`register_directions.py`；T4d 离线重分析：`python build\motivation_v2\emotion171\t4d_paired_difference.py`；T4e：`t4e_cross_precision.py`；T7 表/注入/A10：`t7_build_loadable.py` → `t7_inject.py` → `t7_a10_layer19.py`；首版 3 词：`data/generated/emotion171/pilot3_selection.json`；**W4A16 全量生成**（保持 `_run_vllm.py` 附加会话 + `gen_stories_vllm.py` 运行直至 127,200 篇）：先查 `data/reports/motivation_v2/gen_vllm_state.json` 与 `gen_vllm_failures.jsonl`；TP2 + nvfp4 KV 重启：`VLLM_KV_DTYPE=nvfp4 /c/Python314/python.exe build/motivation_v2/emotion171/_run_vllm.py`（后台，默认 `fp8_e4m3`，本次用 nvfp4；模型在 ext4），READY 后 `/c/Python314/python.exe build/motivation_v2/emotion171/gen_stories_vllm.py --base-url http://127.0.0.1:8001/v1 --model qwen36-w4a16 --kv-dtype nvfp4 --words all --topics 100 --per-topic 12 --concurrency 192`（自动续跑，跳过已有 story_id）。双 TP1 / DP2+EP2 详细实测见 `.trae/documents/20261219_模块0_动机v2_双实例与KV量化实验.md`；DP2+EP2 启动脚本 `_run_vllm_dp2ep2.py`（备选，当前不采用）。**T3 W4A16 全量提取**：WSL `/opt/vv/bin/python /mnt/c/CX-S/build/motivation_v2/emotion171/w4a16_extract.py --mode full --per-topic 12 --out .../<name>.npz --spool .../<spool>`（run1 `w4a16_story_vectors_127200.npz`，run2 `w4a16_story_vectors_127200_repeat.npz`；日志 `w4a16_full127200_extract.log` / `w4a16_full127200_repeat_extract.log`）；方向构建 `build_directions_from_story_vectors.py --vectors ... --out directions.npz --stats directions_stats.json --report w4a16_validation.json`；TR-3.2 `verify_repeat_w4a16.py` → `directions_repeat_verify.json`；run1 标定包在桌面 `emotion171_run1_calibration_20261219.zip`。**T4 全量诊断**：`python build/motivation_v2/emotion171/t4_full_geometry.py`（产出 `data/reports/motivation_v2/emotion171_validation_106.md` + `emotion171_pca_106.json`）；**T5 全量注册**：`python build/motivation_v2/emotion171/register_directions.py`（产出 `pairs/steer_vectors/presets/registration.json` + `directions_106_calibration.json`；报告 `t5_registry_106.md`；测试 `tests/test_emotion171_registry.py` 14 passed + `tools/check_public_contracts.py` PASS）。**T9 证据**：`data/reports/motivation_v2/{acceptance_emotion171_20261219.md,.json, regression_emotion171_t9.md, vram_delta_emotion171.md/.json, s0601_emotion171_readiness.md/.json, t9_acc2_acc3_recheck.md/.json, ac18_opposition_implementation.md, behavior_acceptance_protocol_proposal.md}`；显存探针 `build/motivation_v2/emotion171/_vram_probe.py`；AC-18 测试 `tests/test_affect_ac18_boundaries.py`。 |
| 人类裁决记录 | 扩槽 256、Qwen3.6 单卡先行、单层（第 20 层）先标定、本地 35B 生成、论文规模、强度旋钮、非线性、判定/推理归 CX-S、Dream 章节拐点、摘要/记忆禁止注入；**Qwen4 注入走门控层乘法（`δ_s` 偏置 → `w_s` 调制），不硬改 KV**；并行上限 5（框架上限不可破）；**2026-12-18 T4 裁决：0.60 非 steering 闸门，改行为层 A/B（意图脑输出行为/氛围/决策倾向移动 + greedy + 业务样本）；停全量续跑；首版缩至高区分词（原候选 angry/jealous/happy 来自故事级，token 级 top 为 jealous/afraid/nostalgic/angry/happy，待确认）；跨模型/跨精度方向余弦（Q4 生成+BF16 提取→Qwen4 W4A16 FP16 计算）为 §7.3 注入表硬前置；transductive paired 质心不得生成注入向量，在线去基线只用 1M 会话历史 running baseline 或训练投影头映射进 4 维 inject**；**2026-12-18 补充：② 先验 Qwen3.6 BF16↔Q4 GGUF；首版 3 词定 jealous/afraid/nostalgic（token 级逐类复核）；层约定裁决：注入改引擎 layer 19（T3/T4 证据保持 HF hidden_states[20] 口径）**；**2026-12-19 补充：停 BF16 改 W4A16 量权 → transformers 反量化不可行 → 投入 vLLM 0.34 插件抓 hidden_states（layers[19] = HF hidden_states[20]）→ 100 篇/词 TR-3.2 min 0.997711 false → 选定方案1 跑全量 127,200 篇（1,200 篇/词，`--per-topic 12`）**；**2026-12-19 裁决 A：TR-3.2 边缘偏差（`yearning` 0.998989<0.999）接受并如实记为未达阈值，T3 闭合**。 |
| 请示追踪 | 契约 §7.9/§7.10 待追认；T5 是否允许 draft 方向进入“仅链路验证”注入待明确；**T4 扩样裁决已闭合（2026-12-18：停全量续跑、改行为层验收）**；新悬空：① 跨模型 Qwen4 W4A16 方向余弦待权重（本地无该权重；同模型 BF16↔Q4 GGUF 已测 0.9986）；② 行为层 A/B 指标与业务样本口径待定义（`behavior_acceptance_12.json` 已产出但 `pass=false`；106 词行为层验收未开始）；③ 已闭合（2026-12-18）：层约定裁决为注入引擎 layer 19，T5/T7 已同步并通过；④ 已闭合（2026-12-19 人类裁决 A）：TR-3.2 全量复算 1/106 词 `yearning` 0.998989 < 0.999（差 1.1e-5，105/106 词 ≥0.999，mean 0.999834）→ 接受边缘偏差、如实记为未达阈值，T3 闭合；⑤ **新悬空（2026-12-19 T9）**：行为层验收协议提案 Q1–Q5 待人类裁决（`behavior_acceptance_protocol_proposal.md`，解除 B1）；s0601 待人类显式授权修改 `public/` 与 BASELINE（`s0601_emotion171_readiness.md`，3 项新增+4 项待裁决）；NFR-1 实测 +84 MiB > 8 MB 待裁决（引擎按层/稀疏分配改造，需授权改 vendor，或修订口径）；跨 Qwen4 W4A16 缺权重（B4）。 |
| 审查状态 | 情绪方向阶段审查已发起（后台）；**2026-12-19 T4 106 诊断 + T5 106 注册 GN-004 审查 `bbb993bd-6947-48d5-bfa8-de5d94c673b5`：警示放行（无阻断、无 SOFT_BLOCK；W1 报告配对计数 782/4783→420/5145、W2 tasks 状态计数/T2 台账、W3 checklist D 6/6、W4 note 旧口径表述 均已修）**；此前 implement-motivation-affect-engine 的审查链见下方旧节；**2026-12-19 T9 终审 `28172c63-3911-4513-b97b-26ed0fbd29b0`：警示放行（无阻断/无 SOFT_BLOCK；W1 最终代码树回归复跑、W2 清单计数 55/58、W3 台账/note 过期字段、W4 验收报告旧统计、W5 混合方向 vector_table_sha 绑定缺陷 + 新增测试 → 16 passed，均已修）**。 |

## 旧 change-id：implement-motivation-affect-engine（2026-12-13 台账刷新）

| 字段 | 内容 |
|---|---|
| 做到哪了 | 契约冻结生效（人类"批准冻结"，65 冻结/99 总数）；双仓 public 落盘（CX-S 38 + CX-O 38，BASELINE 17→23）；**已完成 T0/T2a/T3/T4/T7/T8/T13b/T17**，**部分完成 T2b/T5/T6/T9b/T10/T10a/T11/T12/T13a/T14/T15**，**阻塞 T1/T9**，**未开始 T16**（逐项证据见 tasks.md 各 Task 与 §5 GN-004 发现处置台账；状态统计 **8 completed / 11 in_progress / 2 blocked / 1 pending = 22 项**）。读数（**2026-12-13 时点**，主线程本轮实测）：CX-S 全量 **738 passed / 5 skipped / 0 failed**、`check_public_contracts.py` **PASS**（23 文件基线）；相对 2026-12-12 的 723/5 的**差值来自后续分支新增用例**（T15 删除 22→38、T13b 前端增补、AC-13 评估与 T2b 稳定性探针），非删改既有用例；本刷新分支未复跑、未落独立日志。CX-O `CX-O-SERVER` 全量 **6135 passed / 0 failed**（同一时点；2026-12-12 为 6125/0、279.77 s）、autonomy/config 契约子集 144 passed；CX-O 仓库根目录 `pytest` 因单仓多子项目无配置产生 41 个 collection error（既有结构问题）。报告：`data/reports/motivation_v2/full_regression_20261212.md`（2026-12-12 快照）。 |
| 为什么 | 用户要在方向注入之上实现 AI 自身类人动机，动机派生情绪方向；多模态类 JEV 判定与主模型共享视觉塔。硬裁决：双轨判定（在线 Strata choice-token / 离线 HF Pointer）、decode 前注入、视觉一次编码、视觉先校准、mode 求交 fail-closed、外围入口全纳入但非角色 LLM 排除、后续 vLLM、默认 shadow；并行上限提至框架上限 5。 |
| 未闭合项 | ① **T9a（vendor 引擎 `GBIND`/`BIND_OK`）未实现**→T9 blocked、AC-14/AC-7 不可判定，改 vendor 需人类单独授权；`engine_patch/GBIND_DESIGN.md` + `gbind_q36.patch.draft` 已登记为 T9 子产物（**draft，未 apply/未编译/未测试**）。② T2b 的 U1/U3/U5/U8/U9/U10 在**连续两检查点**均为「当前不可判定」→ 需 **L3 升级**或由 T9a 承接（U8 明确由 T9a 承接）。③ AC-3 载体字段 `control`/`target_relevance` 待补（`t5_reducer.md` D-7）+ AC-3 提案 A1/A2/A4/A5/A8 待人类裁决（ASK-18～22）。④ **真实 provider→CX-S 图像闭环未取得**（T11 TR-11.3；GPU0 显存被外部占用 19,960/20,480 MiB）；**PROV-E 仅 E01/E02/E06–E10 逐入口参数化**，其余为传导覆盖或显式排除，E14/E15 语音仅断言不注入 prompt、无 steer 出站断言（部分纳入）。⑤ **B5–B12 专属 E2E 未编写**（s0402 闸门已 PASSED：106 文件/929 用例、tsc 0 error、Playwright 6 例；`AutonomyPage.affect.test.tsx` 31 例中仅 18 例在最后一次闸门日志内）。⑥ 六项 rubric 未独立评分（TR-5.3/6.3/10.4/10a.4/13.3/14.2）。⑦ **T15 未联调真实 HTTP**（38 passed、聚合中位 6.2 ms，同进程/替身）。⑧ 校准仅 `synthetic_rendered` 域且 manifest 为 `fixture=true` / `key_scope=test_only`（**只算 fixture 域达标**），真实照片一律 `visual_domain_mismatch`，图像 9 题按设计 6 skip + 3 文本替代。⑨ Pointer 头 choice 留出 **0.25 = 随机**（无可用效果、`generalization_claim=false`）。⑩ `public/interface_stub/cx_serve/config.pyi` 未声明 `ModelConfig.vision`（stub 检查仍 PASS，补契约需人类授权 + s0601）。⑪ T7 枚举缺口需 s0601（independent_llm、feedback、calibration.affect、execution_track）；M1 `$id` 分仓口径与 test_samples 集合口径待裁决（ASK-23/24）。⑫ **F-01～F-08 已由 GN-004 复验（agent `620e8b39`）判定实质闭合**（F-02 原始 samples 独立重算、F-03 代码直读、F-07 三对 sha 相等）；4 个真实缺陷（`zeroed` 签名、导出样例 `ok`）已修，`test_affect_*` 468 passed。**新 findings N-01～N-07 中，N-02（基线刷新 b9a0385d）/N-03（CX-O schema 整文件覆盖）/N-07（§1 #60 sha 重写）为治理动作，待人类追认**；N-01（ASK 漏 A3/A6/A7、含已失效 A8）待补；N-04（修复批缺逐变更留痕）待补；N-06（T9a 授权未提交请示）待裁决。 |
| 接续入口 | 先读 `.trae/specs/implement-motivation-affect-engine/tasks.md` §4/§5（状态 + F-01～F-13 处置）、`checklist.md` §E/§F、`data/reports/motivation_v2/full_regression_20261212.md`、`contracts/FREEZE_PACKAGE.md`；再按依赖推进：**复验 F-01/F-02/F-03/F-04/F-07/F-08** → 人类裁决 ASK-18～24 与 T9a 授权 → T11 真实图像闭环 → T15 双仓 HTTP 联调 → T16 总验收（含 B5–B12 E2E 与 T13b 新增 13 例复跑）。CX-S public 回退方法见 `.trae/documents/20261212_模块0_动机v2_CX-S_public落盘.md` §3.8。 |
| 人类裁决记录 | ASK-01～17 摘要见 checklist §E；关键：10=双轨头、11=视觉先校准、12=mode 求交 fail-closed、13=外围全纳入+非角色排除、15=批准契约冻结、16=observation.visual 并入冻结、17=离线 Pointer 头本轮训练。Spec 批准与并行上限 5 已留痕。**新增待裁决 7 条：ASK-18～22（AC-3 提案 A1/A2/A4/A5/A8）、ASK-23（M1 `$id` 分仓口径）、ASK-24（`public/test_samples` 集合口径），均未获答复。** |
| 请示追踪 | **悬空请示 8 条**：ASK-18/19/20/21/22（AC-3 提案 A1/A2/A4/A5/A8）、ASK-23（M1 `$id` 分仓口径）、ASK-24（test_samples 集合口径）——均"待裁决"，原文待主线程从 GN-004 阶段审查 `ec42137d` 补录；T9a"授权修改 vendor/strata"待请示（未提交）。已闭合：HUMAN-CONTRACT-FREEZE（2026-12-12）、HUMAN-HEAD-FREEZE（ASK-10）；**HUMAN-DELIVERY 未闭合**。 |
| 审查状态 | 计划审查 R1～R5（R5 警示放行）；契约审查：预审 `c2d9942f` → R6 `6aa364c8` → R7 `ee36bbb7` 警示放行；阶段审查 `ec42137d` 阻断于 F-01～F-08；**复验 `620e8b39` 警示放行：F-01～F-08 实质闭合，无阻断、无 SOFT_BLOCK**，新增 N-01～N-07（三项治理追认、两项登记补全、一项 T9a 授权）。**T16 不可进入**：仍有 11 in_progress + 2 blocked + 1 pending，且 AC-5/7/12/14 依赖 T9a。交付 Review 未开始。 |

### 三段交接

1. **工程过程**：规划（现状核查/三方案/开源选型/R1～R5）→ 人类批准 Spec → T0 census+回退基线 → T1 探针（blocked）→ T2a 契约冻结（人类批准、七步全 0）→ 双仓 public 落盘 → 契约预审/R6/R7 → T2b 真机事实 F1–F5 → T3/T4/T5/T6/T7/T8/T9b/T10/T10a/T11/T12/T13a/T14 并行实现 → 2026-12-12 两仓全量回归与契约自检 → 2026-12-13 GN-004 阶段审查 `ec42137d`（F-01～F-13）与台账刷新（T13b 拆分登记 completed、T15 上调 in_progress、新增 T17、两仓读数刷新）。
2. **交接状态**：**8 completed**（T0/T2a/T3/T4/T7/T8/T13b/T17）、**11 in_progress**（T2b/T5/T6/T9b/T10/T10a/T11/T12/T13a/T14/T15）、**2 blocked**（T1/T9）、**1 pending**（T16）；checklist 勾选 A 12/12、B 0/6、C 8/18、D 3/9 = 23/45，E 段 ASK-18～24 待裁决。
3. **最终结果**：读数（2026-12-13 时点）CX-S 738 passed/5 skipped/0 failed + 契约 PASS（23 文件）；CX-O-SERVER 6135 passed/0 failed；差值来自后续分支新增用例。T13b 前端 31 用例/tsc 0 error；T15 38 passed、聚合中位 6.2 ms（未联调 HTTP）；T17 choice 留出 0.25（随机、无可用效果、`generalization_claim=false`）。**不得**据此声称 JEV 判定、decode 前绑定、20 轮真机一次编码、真实全入口闭环、双仓删除 HTTP 闭环或交付已完成；F-01/02/03/04/07/08 待复验。

---

更新时间：2026-12-12 09:15（D1/D2 + GN-004 全部发现闭环；最终全量 610 passed / 0 failed / 3 skipped；部署包已重打包）
现行 spec：`.trae/specs/add-custom-direction-calibration-service/`（已闭合）；
`.trae/specs/eliminate-known-limitations/`（限制解除轮，已闭合：B1–B5 全修复，GN-004 警示放行）

## 1. 目标
把"随机占位方向"换成**真实残差标定**，补齐 A7/A10/vLLM parity 证据，并把源文档收口为根目录唯一的 v4.0；
本轮再加**独立标定服务 `cx_calib`（8090）+ 推理侧注入调整 API**（不与 CX-O 集成），产出完整实验报告与两套文档。

## 2. 做到哪了
上一 spec（`audit-gaps-and-repair-source-doc`）Task 1–5 已完成并审查放行（GN-004 两轮：首轮阻断 → 修复 → 第二轮警示放行、无 SOFT_BLOCK）。
其后按人类"234 都要"做了增强轮：全层标定 39 层、`alpha_norm` 0.012→0.05（α=0.221）、残差可复现性排查（根因=专家槽位累加顺序）。
最近一次全量测试：**610 passed / 0 failed / 3 skipped**（666.80 s；
`data/reports/pytest_full_20261212_w1w3.log`，含 D1/D2/R1/R2/B1/B2/W1/W3 全部回归）。
B1/B2 轮为 610 passed / 3 skipped（658.41 s，`pytest_full_20261212_b1b2.log`）；
R1/R2 轮为 604/3/0（882.13 s）；D1/D2 首轮为 597/4/0（718.84 s）。
q36 握手用例曾因主线程清理 E2E 引擎 exit 15 而 skip，单跑 1 passed（399.76 s）。
上一次：591/3/0（B5 轮 636.68 s）。历史：590/3/0、589/3/0、587/3/0。
public 契约自检 PASS（17 文件基线 + 模块映射/签名/基类/字段校验）。
GN-004 最终结论：警示放行、无新增阻断；W38 已由上述全量日志闭合，W39（提交后段失败的孤儿 job.json）与 W40（返回类型自动比对）登记为后续非阻断观察。
本轮（spec `add-custom-direction-calibration-service`）自定义方向标定服务已实现并端到端跑通（`serene` 方向激活 + `applied=true` + gain 200）：
`cx_calib`（8090）提交 8+8 样本 → job `serene_20261205193635` `done`（193 s、16 条 dump、`d'=2.547`/`AUC=0.972`/`τ_GDN=2.3977`）→
激活（`registry.active=serene_20261205193635`、`compat_sha256=b87991885…`）→ 审计 `applied=true / units=2 / degraded=false` →
`/v1/injection {"alpha_norm":0.08}` 200。
GN-004 首轮**阻断 B1** 已修：gain 的 A10 门控原先用冻结 α 且只看 `ratio_final`（恒 ≤ ε），422 不可达；
现改为按 override 系数重标单元 + `λ/ε_row < 0.5`（每行自身 ε 归一）/ λ 前比值 > 0.5 判据，并修 `--steer-dir` 启动时
`runtime.steer_dir` 为空导致 A10 永远 skipped 的缺陷。真实 E2E：`alpha_norm=5.0 → 422 a10_violation`
（`ratio_pre=1.5396`、`λ_min=0.0372`）、`0.08 → 200`（`ratio=0.0157`、`ratio_pre=0.2337`、`λ_min=0.0673`），
证据 `data/reports/gain_gate_e2e.json`。
GN-004 第二轮结论为**警示放行**（W1–W5：λ 判据量纲、note 预写、文档"不落盘"表述、测试污染证据、证据指针错位），
五项已修（λ 改为逐行 λ/ε 归一、测试产物落 tmp、note/文档口径、`gain_a10_steer.json` 已按 α=0.08 重生成），
随后定向复审**警示放行、无阻断**（上一 spec 已闭合）。

限制解除轮（`eliminate-known-limitations`）：
- 引擎新增 `--fixed-experts`（= `STRATA_Q36_FIXED_SLOTS`），22:11 重建；16-probe 两次独立 dump **逐 bit 相同**
  （`data/reports/dump_determinism_fixed_slots.json`；与旧 env 跑法也逐 bit 相同）。
- `cx_calib` probe 默认带 `--fixed-experts`，manifest 记 `deterministic_experts=true`。
- gain：默认 fail-closed（`409 a10_unavailable`）、422/409 写审计、A10 优先方向 `.dump`（`a10_dump`）、
  启动应用 `gain_override.json`、`alpha_norm/g_raw` 支持方向级映射、启动对齐 `--steer-vectors`。
- 真实 E2E（方向 `.dump`）：`5.0 → 422`（ratio_pre 1.4957、λ/ε 0.5438）、`0.08 → 200`（0.015341、0.2271、0.9527）。
- `tools/logits_diff_matrix.py` 已跑 8×16（`--fixed-experts`）：`max_kl=5.954e-3`、top-1 0/128、pos0 全逐 bit
  （`data/reports/logits_matrix_serene_fixed.json`；未固定槽位版 `logits_matrix_serene.json` 作对照）。
- GN-004 完整复审=警示放行（无阻断、无 SOFT_BLOCK）；W16 的 A7 时效问题已复查：当前 `65acd89e…` 与 f73230d pristine
  logits 同为 `186f7525…`（`gate_identity_bitwise_rerun_20261206.json`）。
- 2026-12-06 收尾：W20 由真实 job `manifest_20261206105245`（done，slot 2/3）闭合；同时修复 `slot_neg` 分配与
  单组层前置校验（`20261206_模块0_真实job槽位与分层校验修复.md`）；W24/W25 由 `public/` 契约基线与根 `AGENTS.md` 闭合。

注入效果端到端实测（`20261206_模块0_注入效果实测.md`，报告 `data/reports/注入效果端到端实测_20261206.md`）：
- 方法：真实 HTTP + 5 条件 × 3 提示词 × 6 采样（`temperature=0`），以条件内自相似当噪声地板，
  `shift=1-cross/within` 衡量净偏移；因实测发现**贪心解码也非逐 bit 可复现**（基线 within≈0.815），单条 A/B 无效。
- 结果：`pos_l31`（2 unit）shift≈0.17；`pos_l16`（24–39 层，32 unit）shift≈0.82（只算完整回答 0.55）；`neg_l16`≈0.71；
  `restore`≈0.05（基线零效应 0.00，无跨轮残留）。同一提示词基线 `平静，专注` → 反向 `兴奋，绝望`、正向 `平和且专注`。
- 剂量：α 0.05→0.25（κ 0.8→1.0）shift 0.8225→0.8286（饱和，A10 λ 收缩所致）；有效旋钮是**层覆盖**。
- 副作用：正向多层注入把短答拖成思维链（70.2→396.7 字，1.13s→4.15s）；反向更短更冲。
- **未闭合 D1**：1–39 层（按编译规则推断 78 unit）超过 `MAX_UNITS=64` → `prepare` 把 422 吞成恒等降级，
  HTTP 200 + `degraded=true`；chat `usage` 不带原因（仅 `/v1/debug/steer` 暴露 reason），审计行无原因字段。
- **未闭合 D2**：调用 `/v1/admin/steer/gain` 后 `_merge_coeffs` 产出 `source="gain_override"`，
  `_normalize_coeffs` 只认 `"decider"` → 之后所有注入静默失效（重启回放 `gain_override.json` 同样中招）。
  隔离复现：`data/reports/d2_repro_20261206.json`（gain 前 `applied=true/units=2`，gain 后 `applied=false`）。

## 3. 为什么这么做
- `assistant_axis` 用**同一条 user turn 的双 framing**（助手 vs 角色卡）：依据 Assistant Axis（persona 空间第一主成分 = 助手 vs 其他实体）；
  Tracing Persona Vectors 的 `h ← h + c·μ·v/‖v‖` 与本项目 `alpha_abs = κ·α_norm·h_norm` 同构。
- 方向 = 每极相对**语料质心**的单位向量；8+8 均衡语料下两极天然反向（`cos≈−1`），
  非均衡时才出现明显夹角（`pairs.json` 的 `mode=independent` 指"各极对质心"，不是"两极正交"）。
  `τ_g = p99(|⟨h,â⟩ − p̄|)`。

## 4. 关键数字（可复核）
| 项 | 值 |
| --- | --- |
| probe | 124 条 / 8,188 token（HF：role-play-bench / roleplay-zh / alpaca） |
| 标定 | **39 层**（全层）；`τ_gdn=2.2953`、`τ_qsa=4.6739` |
| compat | `compat_sha256=5549305…`、`chat_template_sha256=1b836156…` |
| 服务 | `applied=true / units=2 / degraded=false`；18:31 run（全层 + α_norm 0.05）layer 10/31 均可注入 |
| A7 | logits `186f7525…` 两份字节相同（14-token prompt） |
| A10 | 124 行 PASS，`max‖ΔH‖/‖H‖=0.00935`（α=0.221），λ∈[0.0662,0.0698] |
| 幅度 | α 0.053→0.221：decode KL 3.29e-6→4.96e-6，max|Δlogit| 0.72→0.81，top-1 仍 0 翻转 |
| vLLM | dummy 权重 `/v1/models` + chat 200（接口级 parity） |

## 4b. 人类授权留痕（Task 1 破坏性删除）
- 2026-12-05 本轮会话，人类明确"**批准执行**"，并追加"建议再加点 RP 数据集（作对照）"；据此执行
  根目录 v3.18 副本删除、`docs/` 下 v4.0 删除（`docs/legacy/` 存档保留），以及后续标定/证据链工作。
- 本条为**事后追溯记录**：删除动作发生时以该批准为依据，未在删除前单独落盘确认文本。

## 5. 未闭合项（三值标注）

**本轮新增（2026-12-19 人类裁决：判定改自由判定）**
- 契约：`contracts/core/motivation_v2.schema.json` 的 `definitions.jevResult` 已加 `"free"`（版本标记 `1.1.0-free`），`probabilities` 对 free 不再必填，新增 `emotion_word/valence/arousal/confidence_source/catalog_id/rationale/injectable`。
- 实现：新增 `cx_serve/affect_free.py`（`parse_free_judgement` / `resolve_catalog` / `blend_with_needs`，全纯函数，`FREE_MATRIX_VERSION="free-v1"`）+ `tests/test_affect_free.py`，**27 passed**。
- **未闭合**：① CX-O `server/autonomy/core/affect/jev_client.py` 仍只解析受限形态，收到 `type="free"` 会判 `schema_mismatch`；② `public/schema/motivation_v2.schema.json` 仍是受限版，两份契约已分叉，同步需人类授权 + s0601；③ 判定生成侧（在线 free 输出）未接入，T9 `EngineLineDecisionRuntime` 仍 `NotImplementedError`、`bind_ack=false`。
- 语义红线（已实现）：目录外自由词 → `matched_by="nearest"` 但 `injectable=False`、`catalog_id=None`，只观测不注入，禁止硬套最近方向。

**已闭合（限制解除轮）**
1. 残差 dump 跨位置不可复现 → `--fixed-experts`（probe 默认），16/16 两次 dump 逐 bit 相同。
2. A10 语料不同源 → gain 优先方向 `.dump`（`a10_dump` 可追溯）；确定性复算 0.009770。
3. gain 门控 fail-open → 默认 `409 a10_unavailable`（`gain_require_a10=false` 才放行）。
4. 422 不写审计 → 422/409 均写 `gain_audit.jsonl`（`rejected=true`、`error_code`）。
5. override 不跨进程 / 全局标量 → 启动自动应用；支持 `{dir_id: value}`。
6. 双真相源 → 显式 `--steer-dir` 时启动对齐 `--steer-vectors`（未显式则沿用 yaml）。
7. KL 仅 1 prompt × 8 步 → 8×16 矩阵（并注明旧 KL 值的 n=8 口径）。

**仍保留 / 未闭合**
1. A10 仅覆盖 layer 31 / QSA / 2 units（GDN 的 ε 未被此次请求行使）。
2. vLLM 为 dummy 权重接口 parity；真实权重 22.85 GB > 单卡 20 GB。
3. en 侧 12 对轴对照共用同一条 user turn（README §5.3）。
4. 方向槽位上限 16；`--mtp` 必须为 0；单卡串行（`max_jobs=1`）。
5. ~~GN-004 复审~~ → **已闭合**：B1–B5 全部修复；最终完整复审**警示放行、无新增阻断**。
6. 后续观察（非阻断）：W39 提交后段失败可能遗留孤儿 `queued/job.json`；W40 checker 尚未自动比较返回类型注解。
7. ~~**D1（注入实测）**~~ → **已修复（2026-12-11）**：`units_exceeded` 带稳定 code，
   `prepare` 对该类请求错误原样上抛 → 39 层 78 unit 实测 **422**；其余编译失败仍 A9 降级。
   chat/流式 `usage.degraded_reason` 与审计行同名字段已补齐（正常 `""`）。
8. ~~**D2（注入实测）**~~ → **已修复（2026-12-11）**：`_merge_coeffs` 的 source 改回 `decider`；
   真实引擎 gain 后同一请求仍 `applied=true/units=2`。
   以上见 `.trae/documents/20261211_模块0_D1D2静默降级修复.md`、`data/reports/d1d2_e2e_20261211.json`。
9. GN-004 终审 W1–W4：W1（旧后端降级入口统一）、W3（derived_g_zero 区分 debug/decider）、
   W4（计数顺序）已处理；W2（非法 κ 稳定码未全链统一）为低优先观察，未扩大修改面。
   部署包 R3 已闭合：`dist/CX-S-quickstart.zip` SHA256
   `83EBAE97287146C71777392BA82B8FB028BC4B68ADF951EEC252B08B8DB88EC3`。

**5b. 项目级结构偏差（2026-12-06 已全部处理）**
- ~~`public/` 不存在~~ → 已建立三层契约（`schema/` 4 份、`interface_stub/`、`config_template/` 2 份）+
  `BASELINE.json`；`python tools/check_public_contracts.py` PASS（真实产物、配置默认值、SHA256 基线）。
  基线只能在人类授权契约变更后用 `--update-baseline` 重算。
- ~~根目录无 `AGENTS.md`~~ → 已按 rules-4 四段结构建立，并写入本项目依赖方向与槽位/τ/原子写/gain 约定。

## 6. 接续入口
- 标定：`python tools/make_probe_prompts.py --out data/generated/probes_qwen36`
  → `strata-q36 --probe-file ... --dump-residuals-dir data/generated/calib_dump_qwen36`
  → `python tools/calibrate_from_residuals.py`
- 服务：`python -m cx_serve --model-config configs/models/qwen36_wsl.yaml --port 8088 --steer-dir data/generated/calib_qwen36 --presets data/generated/calib_qwen36/presets.json --coeffs configs/demo_coeffs.json`
- A10：`python tools/check_norm_bound.py`
- 测试：`$env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q`

## 7. 证据索引
`data/reports/{gate_identity_bitwise,a10_norm_check,steer_logits_diff_real,vllm_gate,serve_calib_recheck}.json`、
`data/reports/{probe_qwen36,vllm_serve,cx_serve_q36_calib}.log`、`data/generated/calib_qwen36/{report,manifest}.json`、
`.trae/documents/20261205_模块0_真实标定链实现.md`（含第五章三段式交接）。
本轮自定义方向标定服务：`data/reports/custom_direction_serene_20261205193635.{md,json}`、
`data/generated/directions/serene_20261205193635/{job,manifest,compat}.json`、`data/reports/{calibration_experiments.md,cx_calib_run.log,cx_serve_admin_e2e.log,gain_audit.jsonl,gain_a10_check.json,gain_gate_e2e.json}`、
`docs/技术文档_自定义方向标定服务.md`、`docs/部署文档_自定义方向标定服务.md`、
`.trae/documents/20261205_模块0_自定义方向标定服务.md`（含 B1 根因与 E2E 证据）。
全量实验汇总报告：`data/reports/实验总报告_方向标定与注入_20261205.md`（E1–E10：标定链 / 幅度 / A10 / gain 门控 / 自定义方向 / vLLM / 可复现性 / 质量闸门）。
限制解除轮：`data/reports/dump_determinism_fixed_slots.json`、`a10_serene_deterministic.json`、
`logits_matrix_serene_fixed.json`、`gain_gate_e2e.json`（方向 `.dump`）、`gain_audit.jsonl`（含拒绝行）、
`gate_identity_bitwise_rerun_20261206.json`（当前二进制 A7 复查 PASS）、
`.trae/specs/eliminate-known-limitations/`、`.trae/documents/20261205_模块0_解除已知限制.md`。
快速部署包：`dist/CX-S-quickstart.zip`（约 232 MB，不含模型权重；`deploy.ps1` / `start-all.bat` / `package.ps1`，
说明 `DEPLOY_QUICKSTART.md`，SHA256 见同名 `.sha256.txt`）。
注入效果端到端实测：`data/reports/注入效果端到端实测_20261206.md`、
`data/reports/injection_e2e_{nominal,amp}_20261206_*.json`、`injection_e2e_20261206_214258.json`（首轮反例）、
`injection_e2e_{nominal,amp}.log`、`d2_repro_20261206.json`（D2 隔离复现 + 契约探针原文）、
`tools/e2e_injection_experiment.py`、`.trae/documents/20261206_模块0_注入效果实测.md`。
D1/D2 修复：`data/reports/d1d2_e2e_20261211.json`、`pytest_d1d2_targeted_20261211.log`、
`pytest_full_20261211_d1d2.log`、`pytest_q36_handshake_20261211.log`、
`.trae/documents/20261211_模块0_D1D2静默降级修复.md`。

- MTP/vLLM 补充（2026-12-26）：新版 vLLM 默认启用 MTP；已核查历史 vLLM 日志（0.34.0）均为 speculative_config=None，行为实验用 strata-q36 --mtp 0，故历史结论不受 MTP 影响；下次任何 vLLM 提取/评测/注入须显式核对/禁用 speculative/MTP（记录 speculative_config；若生产开 MTP 需验证注入覆盖 draft/verify 或主模型输出一致）。

### 2026-12-26 14:18 追加（A 批 measure_v2 测量口径修复结果 + B1 启动；「AB」授权）

- **做到哪了**：A 批（测量口径修复）**已完成**——预注册 `etests/diag_preregistration_measure_v2_a.md`（12:06 写定；§六 附记文件 mtime 12:28:09，早于 12:28:28 启动，原文误记 12:31：`max_new=256`、chat 模板裁判 `enable_thinking=False`（同一 `P3.JUDGE_TEMPLATE`/rubric `ba-3axis-v1`）+ `judge_max_new=128`、本批新 baseline 30×R_base=1、R_inj=1、judge shuffle seed 20261220、复评 10 条 baseline）；10 条件 = 2 情绪候选（`angry_fusion_all_multi5_c0.2`、`jealous_best_decision_thinking_multi5_c0.5`）+ 6 随机（seeds 2026122601/02/03 × multi5_c0.2/c0.5）+ 2 反向（slots 240=−230、241=−249）；表 `steer_vectors_loadable_measure_v2.json`（sha `f912da677ba8d8b1`）。执行：12:28 启动双引擎并行→实测争用慢 2.3×→12:37 停 shard1 改单引擎顺序（shard0 12:28–13:24：baseline+c0.2 五条件；shard1 13:26–14:12：c0.5 五条件）；14:13 合并分析。**结果：pass=False、0/10、硬约束全过、parse failure 0/330=0.0%、复评 exact 10/10**；baseline 30/30 仍截断（自然长度 703–>1024，512 也不足以消截断）、均分 action 9.40(SD0.92)/warmth 7.47(1.63)/decision 8.57(1.84)；候选最佳轴 `angry` warmth −0.433（4/30）、`jealous` decision +0.300（5/30，**与旧批 −0.778 符号翻转**）；随机零分布 c0.2 max 0.633（decision −0.633，8/30，全批最大）/mean|Δ| 0.344、c0.5 max 0.400/mean|Δ| 0.256 → **候选均未超同配置随机 max**；反向 −v 在候选最佳轴 Δ≈0（无翻号）。**B1 增益调制已预注册**（`diag_preregistration_measure_v2_b1.md`、ctime 12:30:09、13:28 修订细节、早于 14:13 采集；g∈{0.0,2.0}×[候选+反向+3 随机]=10 条件、复用 A baseline、同参数），14:13 启动 `measure_v2_b1_g0`（5 条件，预计 ~15:00 完成），之后顺序跑 g=2.0（`measure_v2_b1_g2`）。
- **为什么**：人类「AB」授权 A=先修测量口径（max_new 260/512 + 随机≥3 种子 + 反向 + 情绪 top1–2），依据 `RULING-20261226-BASELINE-CONTROLS`。A 批证明「截断+裁判解析失败」不是 0 命中的充分解释（修复后解析 0.0%、长度 4×，效应仍未超随机零分布、旧信号翻号）；需在 B 类注入路径（增益调制等）上继续检验 C4。
- **未闭合项（15:52 更新）**：仅剩 **B2（同层多方向/多头）与 B3（prefill 注入，需 vendor 最小补丁 + 备份 + 重建 + 回归）未开始（未闭合）**，待后续执行/人类裁决。已闭合：A 批（GN-004 `37ee6a26-4127-461d-aa8b-575dd21186a0` 警示放行，W1–W7 已修）、B1 增益调制（GN-004 最终审查 `1604c58e-b706-4ce9-a3d3-e8719f241a86` 警示放行，W-1..W-10 已处置）、`artifacts_manifest.json` 已补录（138 条；新增 38 / 更新 5；GN-004 抽核 bytes/sha 全部吻合）、各锚点（spec 三件套 / 变更文档 / 总报告 §八 / final report §十五 / acceptance md+json）已同步。备注：per-shard shuffle（两分片各自 `Random(20261220)`）；`elapsed_s=3372.1` 仅主 raw/shard0；预注册文件 14:27 曾因统一时间戳被重写，先于采集证据以 ctime（12:06:08/12:30:09）+ 诊断 raw mtime + raw `started_at` 为准；全 630 条生成截断 628 条=99.7%（baseline 30/30=100%），2 条自然结束（253/243 token）。
- **接续入口（15:50 更新）**：B1 两段已完成——g=0.0（14:13–15:02，2917.0 s）、g=2.0（15:03–15:48，2732.7 s）；合并分析 `measure_v2_b1.json/.md`：**pass=False、0/10、硬约束全过、parse failure 0/330=0.0%**；候选 warmth：g=0.0 **−0.467**（8/30，SEM 0.208）/ g=2.0 **−0.333**（6/30，SEM 0.316），g=1.0（A 批）−0.433（4/30）；随机零分布 g=0 max 0.200 / g=2 max 0.367；反向在候选最佳轴 Δ=0.000/+0.067（无翻号）；clamp_hit_both 均值：候选 g0 20.7 / g2 9.8 / 反向 g2 29.2 / 随机 0（A 批 c=0.5 条件 320/320 全触顶 → c=0.5 饱和）。→ 增益调制未见可验证增益（g=0 略增同向数 4→8/30 但远低 1.0/20-of-30）。报告 `etests/measure_v2_B1增益调制_报告_20261226.md`；锚点/manifest 已同步（15:5x）；GN-004 最终审查待回填。剩余未开始：B2（同层多方向/多头）、B3（prefill 注入，需 vendor 补丁+重建）。

## 2026-12-26 追加：契约有但未实现特性审计 → 类 JEV 推理层 + 契约缺口修复（change-id：implement-cx-s-jev-inference）

> 人类指令：先「检查契约有但实际上未实现的特性」，随后「实际上连类jev推理都没有，继续查，然后修复，spec，本次任务允许agent并发上限为5」。范围：`cx_serve/jev.py`（新增）、`cx_serve/affect_config.py`（新增）、`cx_serve/affect.py`、`cx_serve/app.py`、3 个新测试文件；不改 `public/`/`.trae/rules/`/`vendor/strata/`/`configs/models/*.yaml`，不占 GPU。spec：`.trae/specs/implement-cx-s-jev-inference/{spec,tasks,checklist}.md`；变更文档：`.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md`。

| 字段 | 内容 |
|---|---|
| 做到哪了 | **T3a/T1/T2/T3b/T4 已完成（待 GN-004 终审）**：新增 `cx_serve/jev.py`（`RuleJevJudge` 实现 `JevJudge.decide` 协议；choice/score/noul；确定性词法特征；图像题/vision 409；D-15 内部层降级；`appraise()` 24 题库 → 15 直判 + 3 文本替代句（`q-c07-t`/`q-n04-t`/`q-s04-t`，`excluded_from_24`，degraded=true）+ 6 skip，覆盖 `{24,15,3,6}`；受限 appraisal 全 8 needs；无证据 `unknown/confidence=0/projection=null`）；新增 `cx_serve/affect_config.py`（`motivation_v2_config.schema.json` loader：缺失 `{}`/合法校验+default 补全/非法 `AffectConfigError`；`probability_sum_tolerance` 读配置或 schema default）；`AffectServices` 增 `async jev/appraise`、`build_services` 透传 `jev_bank_path/jev_tolerance`；`app.py` 新增 `POST /v1/affect/jev`、`POST /v1/affect/appraise`；`_compile` 前置 `except ServiceError: raise`（409 `a10_unavailable` 不再被改写 422）；`RETRY_BY_CODE` 补 `jev_unavailable`/`jev_invalid_output`/`visual_tap_unsupported`；`_build_affect_services` 只映射配置文件显式键（不开启 `visual_latent_enabled`）。验证：新 3 测试文件 38 passed（19/11/8）；相关回归 237 passed（12 文件，含 `test_cx_serve_affect*.py`/`test_affect_*.py`/`test_cx_steer_affect.py`）；`python tools/check_public_contracts.py` PASS（27 文件）；`public/` 树 sha256（相对仓库根 posix 路径口径）= `eda4abc2d94db5256fdaccf8b9452d5c5b41f2245f726004d504523b5711885d`（66 文件，起点=终点）。 |
| 为什么 | 契约 `motivation_v2.pyi` 声明 `JevJudge` 协议与 3 个错误码，但 CX-S 全仓零实现，`/v1/affect/decision` 只能吃外部 `state/episode`；同时审计确认 `_compile` 改写 409 与 `motivation_v2_config` 无 loader。以规则型词法启发式作为协议层替身落地（无 GPU/无外部模型），显式标注非模型语义评价、不声称准确率、不改变 106 方向 draft/阈值。 |
| 未闭合项 | 本轮 spec 任务级项已闭合（GN-004 终审 `f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行，无阻断/无 SOFT_BLOCK；W1–W7 已处置：计数修正、reason 归类、纯标点非证据+新测试、台账回填、E8 口径、docstring、替代句保留内部 fallback 来源）；**待人类最终验收**。本轮明确未纳入：T9b 引擎 bind/`FirstTokenGate`/`resolve_track`、`--gbind` 启动参数、visual influence 权重与 visual tap、`motivation_dynamics` 动力学、`usage.steer_ack` 与 ext `steerAck` 形状差异、`capabilities()` 硬编码能力位、新增接口落 `public/interface_stub/`（待人类授权 s0601）、未消费配置键清单（见变更文档第五章）。能力边界：规则型启发式 ≠ T6 模型验收；AC-12 未因此闭合；106 方向仍 draft、injectable=0。 |
| 接续入口 | 本轮读：`.trae/specs/implement-cx-s-jev-inference/{spec,tasks,checklist}.md`、`.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md`；代码：`cx_serve/jev.py`、`cx_serve/affect_config.py`；测试：`tests/test_cx_serve_jev.py`、`tests/test_cx_serve_jev_routes.py`、`tests/test_cx_serve_affect_config.py`。状态：tasks/checklist/变更文档/GN-004 台账均已回填，变更文档 status=`已完成`。待办：人类最终验收；后续如需真实模型 JEV 或补 public stub 由人类裁决。 |
| 人类裁决记录 | 2026-12-26 用户指令原文：「检查契约有但实际上未实现的特性」→「实际上连类jev推理都没有，继续查，然后修复，spec，本次任务允许agent并发上限为5」；据此授权本轮实现与 spec 落盘。未申请/未执行任何 public/ 契约修改。 |
| 请示追踪 | 无新增机向人 AskUserQuestion/NotifyUser 请示；`current-note` 中既有的 `ASK-20261220-01`/`ASK-20261220-02` 与本轮无关，维持原状（仍待人类复核/裁决）。 |
| 审查状态 | spec 三件套：GN-004 初审 `5fa22991-1e11-4635-9505-724f100a3b4d` 阻断（B1–B4/W1–W10）→ 修订后完整复审 `bf24f1e8-b10e-419a-86da-aa9e271cbb75` **警示放行（无 SOFT_BLOCK）** → 处置 W11–W21（三值状态、results/surrogate 计数、sha 口径、显式键映射、无证据 projection、未消费键补全、D-15 边界理由、T3a→T1 依赖、文档 frontmatter、接口 stub 后续登记、能力边界等）；实现期 GN-004 交付前终审（与阶段检查点合并）`f81c3685-0da5-49c0-a864-c3427971ead7` **警示放行（无阻断、无 SOFT_BLOCK）**，W1–W7 已全部处置并复跑 38 + 237 passed + 契约校验 PASS + public sha 一致；已回填 tasks 台账与 checklist E9，变更文档 status=`已完成`。 |
