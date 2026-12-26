# seal4 KV 压缩接入 vendor 引擎 + ISTA GSQ-RCO 权重自动量化/Humming 内核 + 代码发布（vllm-s / Strata-turbo-steel 一键安装） + 上一轮授权收尾 - 验收检查清单

> 勾选必须附证据；`blocked` / `fail` ≠ 通过。**全部勾选完成（2026-12-20 终审）：A 18/18、B 6/6、C 5/5、D 7/7、E 8/8、F 5/5、G 6/6、H 6/6、I 6/6、J 9/9**。GN-004 交付前终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` **警示放行**（无阻断、无 SOFT_BLOCK；AC-10 4/5；W1–W2 已修；W3 已复跑闭合（923 passed/4 skipped/0 failed，EXIT=0）；W4–W5 登记）。

## A. 授权与上一轮（expand-emotion-directions-171）收尾（AC-1）

- [x] 人类授权记录已落盘：2026-12-20 s0601 public 契约、行为层协议默认值、NFR-1 改 vendor、其余按建议处置（spec.md「人类授权与口径确认」+ `.trae/documents/` + `current-note.md`）。
- [x] 授权/请示追踪已写入 `current-note.md` 与 `.trae/documents/`（rules-0 §四-6；T0.4 第 0 步执行；Spec 草稿阶段按模式约束暂未写非 spec 文档）。
- [x] s0601：`public/schema/emotion_direction_catalog.schema.json`、`public/schema/motivation_dynamics.schema.json`、`public/schema/CHANGELOG.md`（MINOR 1.1.0）已新增；`$id`/滞后描述已清理。
- [x] s0601：`public/BASELINE.json` 已更新（`--update-baseline`）；`python tools/check_public_contracts.py` PASS；既有 24 个受控文件 sha256 未变。
- [x] s0601：`tests/test_emotion171_schemas.py` 路径改指 `public/schema/` 且全过（记录通过数）；`tests/test_emotion171_registry.py` 仍过。
- [x] 行为层 pilot3：`behavior_prompts_v1.json` 30 条（生活/职场/社交各 10）已落盘、sha256 记录、leak_scan 通过（无目标词族）。
- [x] 行为层 pilot3：执行按 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D（baseline 90 GEN + 注入 180 GEN + 裁判 270；`c=0.3`；`noise_floor_max≤0.5` 检查）；`behavior_acceptance_pilot3.json/.md` + `behavior_ab_raw_pilot3.json` 存在，调用数/失败率/逐轴统计完整，`pass` 与 `accepted_words` 如实。
- [x] 行为层 pilot3：人工抽检盲评表 `behavior_spotcheck_pilot3.json`（≥27 条、分层、盲化）已产出；`human_spot_check.status` 如实（未回填写 `pending`，不得宣称 Q4-A 完全满足）。
- [x] 行为层 pilot3：未自动修改 `catalog.json`/`registration.json`/`directions_106_calibration.json`（无自动 promote；106 词阶段 B 仍按 Q5-D 待人类裁决）。
- [x] NFR-1：vendor 改前备份 `engine_patch/backup_vendor_20261220/` + MANIFEST（既有 6 文件 T1/T9a 改动保留）已建立；改前固定 prompt `--kv fp16` greedy token 已记录。
- [x] NFR-1：方向表按活跃层稀疏分配已实现于共享 `src/steer/steer_tables.cpp`（`reset:467-477`/`replicate_to_device:885-914`，q36 与 q4lite 共用）及 `q36_engine.cu`/`q4_engine.cu` 调用方；q4lite 回归（编译/测试记录）；重建 `build/engine/strata-q36` 成功，构建日志落盘。
- [x] NFR-1：固定 prompt 改前/改后 `--kv fp16` greedy token 逐 token 一致；`STEER_OK`/审计语义未变（记录命令与输出）。
- [x] NFR-1：`python build/motivation_v2/emotion171/_vram_probe.py` 复测：256 槽相对无 steer 显存增量 **≤8 MiB** → pass 并更新 `vram_delta_emotion171.md/.json`（否则如实 fail/blocked，不勾选）。
- [x] NFR-1：`engine_patch/vendor_nfr1_20261220.patch` + `VENDOR_CHANGES` 登记已生成。
- [x] 其余处置已登记：B6 39 层（首版单层，范围外）、B7 `guilty_t080_s01` 按 `token_start=50` 排除、B9 AC-2 三份 sha 一致/两份无基线 + AC-3 `current_undeterminable`、B4 跨 Qwen4 缺权重保持 blocked。
- [x] 上一轮锚点已更新：`expand-emotion-directions-171/{tasks,checklist}.md`、`acceptance_emotion171_20261219.md/.json`、`current-note.md`、`.trae/documents/20261220_模块0_上一轮授权收尾.md`；未闭合项未删除/未写成完成。
- [x] 上一轮收尾 GN-004 阶段审查已完成（记录 agent id/结论；阻断或 SOFT_BLOCK 已按 rules-0 处置）。**初审 `3fa806fa-5d9f-4aef-9701-5a8b34c53e95` 阻断（B1/B2 治理状态闭合矛盾）→ 修复 → 复审 1 `b4e025f4-43cd-49cf-a8be-a75dc838094f` 阻断（仅文档状态残余 B1–B3/W1–W7）→ 修复 → 复审 2 `208ea965-7b22-4d33-827f-96dd43999156` 警示放行（无阻断、无 SOFT_BLOCK；实体产物/授权合规/诚实性经独立复核通过；W1–W7 已处置）**。
- [x] 上一轮 `checklist.md` G-84（s0601）在 PASS 后勾选；B 显存行按 NFR-1 复测结果勾选或保持 fail 并更新读数；三段交接计数一致。

## B. seal4 设计与金标准（AC-2 / AC-3）

- [x] 设计文档 `.trae/documents/20261220_模块0_seal4_KV压缩设计.md` 存在：两模式字节布局、`B/W/P/Δ` 默认值、q36 每会话连续 `[kvh][ctx][HD]` 布局（`q36_engine.cu:2297-2305,844-846`，非 paged）下的块/页划分、sink/window 规则、不支持组合 fail-fast 清单、dump 方案、指标公式。
- [x] q36 引擎 opt-in KV dump（`STRATA_KV_DUMP_DIR`，默认关闭）实现并重建；dump 导出原始 K/V（+Q/几何），默认路径不产生文件/不改变行为。
- [x] 真实 KV 金标准 `data/generated/seal4/kv_dump/<run>/`：≥6 条中英文 prompt、长度 ≥128 token、覆盖所选 attention 层（4 层或全部）；manifest 含模型路径/sha、prompt、层、shape、dtype、sha256。
- [x] 合成标准正态黄金数据规则固定并落盘（含 seed/尺寸/sha256）。
- [x] `build/seal4/metrics.py`：压缩率、K/V 重建 MSE/cosine、`b_eff`、attention 输出相对误差（mean/p95/max）实现；合成已知误差自测通过；同输入复跑逐位一致。
- [x] 改前/改后默认路径 `--kv fp16` 同 prompt greedy token 逐 token 一致（AC-2）；banner 既有 KV 数值不变。

## C. KVSeal 式无损页格式（AC-4）

- [x] Python 参考 `build/seal4/kvseal_ref.py` 实现 `1-bit sign + 7-bit mantissa + 4-bit exponent code` + 每页有界逃逸表 + 页头/校验；页独立可解。
- [x] 参考测试：真实 KV + 随机 BF16 重建 **100% bit-exact**；损坏页/越界错误路径测试通过；复跑一致。
- [x] CUDA/C++ 实现 `kv_seal4_lossless.hpp` + `q36_seal4_lossless.cu`（独立新文件，未改 `q36_engine.cu`）编译通过；与 Python 参考交叉校验 bit-exact 100%。
- [x] 压缩率读数（真实 KV 与随机 BF16 分别记录）：bytes/token、压缩比、escape 比例、页大小；真实 KV 目标 ≥1.20×（参考论文摘要 ~1.3×），随机 BF16 不设压缩率下限（逃逸膨胀如实记录），未达如实记录并分析。
- [x] 读数落盘 `data/reports/seal4/kvseal_codec.json` + 测试日志。

## D. SealKV 式 K4V4（AC-5）

- [x] Python 参考 `build/seal4/sealkv_ref.py`：sink P / window W / sealed blocks B / seal distance Δ 帧；RHT（FWHT256 等价）、BMS（每块每通道均值）、per-token scale、CPTC `L=10` 4-bit trellis Viterbi 编解码。
- [x] 码表固定、模型无关、版本化：生成脚本 + `build/seal4/cptc_L10_b4_table.*`（2^10 项）落盘，sha256 记录；未使用离线标定语料。
- [x] 标准正态单位方差源实测 `b_eff`（参考论文 L=10 K4V4 = 3.79；实测值如实记录；目标参考 ≥3.5）。
- [x] 真实 KV（金标准全序列模拟帧）实测：K/V 重建 MSE/cosine、attention 输出相对误差 mean/p95/max、压缩率（按公式+实际字节）；结果落 `data/reports/seal4/sealkv_codec.json`。
- [x] CUDA/C++ 实现 `kv_seal4_trellis.hpp` + `q36_seal4_trellis.cu`（独立新文件，未改 `q36_engine.cu`）编译通过；与 Python 参考在容差内一致；单测通过。
- [x] 初版目标对照已记录：`b_eff ≥3.5`、真实重建 cosine ≥0.98、attention 相对误差 mean ≤0.10 / p95 ≤0.25（未达如实标 fail 并分析，不调参冒充）。
- [x] `seal4_q4` 帧与元数据（codes、scale、block mean、padding；banner KiB/token）实现，sink/window 保持 FP16 逻辑测试通过。

## E. vendor 引擎接入（AC-6）

- [x] `--kv` 新增 `seal4_lossless`、`seal4_q4`（含别名 `seal4-lossless` / `seal4-q4`）；缺省仍 `fp32`；`--seal4-block/window/sink` 等参数解析与校验完成。
- [x] 非法值/不支持组合（未知 `--kv` 值、`head_dim≠256`、q4lite 目标、seal4 参数非法等；q36 无 `--kv-resident` 参数）在 READY 前 fail-fast 且报错清晰（测试记录）。
- [x] KV pool 分配/写入/读取：prompt 批量写入与 decode 单步写入走 seal4 格式；attention 读取路径解码；sink/window 保持 FP16；banner 报告实际 KiB/token 与 KV 容量 tokens。
- [x] 既有 `fp32/fp16/int8/q4` 路径逻辑未被破坏（代码条件分支隔离；固定 prompt 回归 token 一致）。
- [x] 构建：`build/engine/build-q36` 的 `strata-q36`（及 seal4 单测目标）构建成功；日志 `data/reports/motivation_v2/strata_q36_build_seal4_20261220.log` 落盘。
- [x] `engine_patch/vendor_seal4_20261220.patch` + `VENDOR_CHANGES` 登记 + 备份完整（不覆盖既有 20261213 备份/改动）。
- [x] 真机冒烟：`--kv seal4_lossless` 与 `--kv seal4_q4` 各自 READY + 生成 64 tokens 无 NaN/乱码；日志 `data/reports/seal4/smoke_{seal4_lossless,seal4_q4}.log`。
- [x] 默认路径回归：改前/改后 `--kv fp16` 同 prompt greedy token 逐 token 一致（日志 `smoke_fp16_pre.log` / `smoke_fp16_post.log`）。

## F. 对照验收与报告（AC-7）

- [x] 对照执行：同模型/同 prompt 集/同 `seed=0`/`temperature=0` 下 `fp16`、`seal4_lossless`、`seal4_q4`（可选 `q4` 参照）均有运行记录（READY、KV KiB/token、容量、tokens、耗时/tok/s 仅诊断）。
- [x] `seal4_lossless` 真机输出相对 `fp16` 的差异已记录（KV 重建 bit-exact；核顺序差异如实说明）。
- [x] `data/reports/seal4/seal4_metrics.json` 存在：逐模式压缩率、重建 MSE/cosine、attention 误差 mean/p95/max、容量/诊断吞吐、样本计数、manifest 引用。
- [x] `data/reports/seal4/seal4_impl_report.md` 存在：设计/算法/文件+行号/命令/对照表/限制（sm86、q36 GGUF Q4、层/头子集、未测 64K 吞吐等）/三段交付说明；未达项如实标 fail/blocked；无「效果验证」越权表述。
- [x] 报告数字可追溯（原始日志/JSON/manifest sha256 路径一致，可复算）。

## G. 合规、证据链与 GN-004（AC-8 / AC-9 / AC-10）

- [x] `public/` 仅包含授权 3 新增文件 + BASELINE 更新；无其他改动（`git status --short public/` 核对）。
- [x] `vendor/strata` 修改前有备份 + patch + 构建日志；既有 6 文件 T1/T9a 改动保留（未被回退）；新 `.cu` 已在 `engine/cmake/strata_gpu_engine.cmake` 的 `strata_qwen35` 源列表（约 :581）登记（由 T4 统一修改）。
- [x] 未改 CX-O；未删除既有文件/证据；除 2026-12-20 授权（clone GSQ/RCO、安装依赖、下载小模型与校准/评测数据）外未下载外部权重/代码；无密钥落盘。
- [x] 锚点更新：`.trae/documents/20261220_模块0_seal4_KV压缩接入.md`、`current-note.md`、本 spec `tasks.md`（勾选）/`checklist.md`（勾选或标 fail/blocked）、`expand-emotion-directions-171` 相关锚点；三段交接完整。
- [x] 复跑检查：`python tools/check_public_contracts.py` PASS（27 文件）；定向 `pytest -q tests/test_emotion171_schemas.py tests/test_emotion171_registry.py` 34 passed；首次全量 1931.06 s / 921 passed / 4 skipped / 2 failed（1 旧断言 `tests/test_engine_patch.py` 已修并重跑 18 passed；1 `cx_calib.JobManager.wait` Windows 偶发 flake，cx_calib 未改）；**W3 全量复跑：`CX_STEER_SKIP_BUILD=1 python -m pytest -q` → 923 passed / 4 skipped / 0 failed，1426.36 s，EXIT=0，日志 `data/reports/pytest_full_seal4_final_20261220.log`**（4 skip：CX_CALIB_RUN_ENGINE 未设、3 个引擎构建跳过）；**4 个 skip 项已单独复跑：3 个构建项 pass（138.91/134.52/135.84 s），`test_real_engine_probe_smoke` 修复 WSL ELF 调用后 pass（77.38 s，Python314+CX_CALIB_RUN_ENGINE=1），`tests/test_cx_calib_jobs.py` 定向重跑 14 passed/1 skipped；报告 `data/reports/skipped_items_run_20261220.{json,md}`**
- [x] GN-004 交付前终审完成：记录 agent id 与结论；无阻断/无 SOFT_BLOCK 或已按 rules-0 处置；AC-10 rubric 评分 ≥4/5 并附逐项理由。 —— **GN-004 交付前终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19`：警示放行（无阻断、无 SOFT_BLOCK）；AC-10 rubric 4/5 ≥4（来源 4/污染 5/逐类 5/逐层误差矩阵 4/分布替代 4/基线 5/复现 4/未达标与局限 5）；W1–W2 已修；W3 已复跑闭合（923 passed/4 skipped/0 failed，EXIT=0）；W4–W5 登记**。

## H. ISTA GSQ-RCO 权重自动量化与反量化路径（AC-11 / AC-12）

- [x] 在 WSL 隔离目录 clone `IST-DASLab/GSQ` 与 `IST-DASLab/RCO`：记录 remote URL、`git rev-parse HEAD`、日期；记录 `/opt/vv` 快照（vLLM 0.34.0、`humming-kernels 0.1.19`）且未破坏其已装包。
- [x] 核实 GSQ 支持的最小 Qwen3 小模型（候选 `Qwen3-0.6B`）并下载（记录 model id/revision/sha256/路径）；校准/评测数据来源与 sha 落盘；若需替代模型已向人类请示（不静默换模型）。
- [x] GSQ 4-bit 自动量化（必要时 RCO 位宽分配）在小模型上执行成功：产出 assembled compressed-tensors checkpoint、配置、命令、日志与 sha256。
- [x] 反量化路径验证：checkpoint 走 dequantize → bf16/fp16 计算路径推理固定 prompt 集，输出有限无 NaN/Inf；与 BF16 基线的 logits MSE/余弦（可行时困惑度）差异落盘；显存/耗时仅诊断；未把反量化路径写成「无损」。
- [x] 35B 脚本就绪：`Qwen3.6-35B-A3B` 的 GSQ-RCO 配置/运行脚本/资源需求（4×H200 级）落盘 `build/weight_quant/qwen36_35b/`，报告明确标 `not_run_local_hw_limit`（本地未执行、未测）。
- [x] 报告与 JSON：`data/reports/weight_quant/gsq_small.json/.md` 存在，含结论/指标/限制；失败或偏差如实记录。

## I. Humming 内核路径 W4A16 / W4A8 / W4A4（AC-13）

- [x] 用 GSQ `convert_to_humming.py` 将 compressed-tensors 小模型 checkpoint 转为 Humming 原生布局（记录转换命令/输出；`--verify-one` 单层对拍数值差落盘）。
- [x] 记录 `humming-kernels` 版本（`/opt/vv` 0.1.19 或 GSQ 环境安装值）、JIT 日志与推理命令。
- [x] **W4A16**：小模型经 Humming 内核端到端推理跑通；与 BF16 基线及反量化路径的 logits MSE/余弦/困惑度（如可测）对照落盘；显存/耗时仅诊断。
- [x] **W4A8**（4-bit 权重 + 8-bit 激活）：选定具体激活格式（INT8/FP8 等，按 Humming 支持矩阵），给出实测读数，或带证据标 blocked/unsupported（原因/所需硬件/回退方案）。
- [x] **W4A4**（4-bit 权重 + 4-bit 激活）：选定具体激活格式（INT4/FP4 等），给出实测读数，或带证据标 blocked/unsupported（如 sm86 无原生 FP4 张量核/格式不支持），不伪造通过。
- [x] 报告与 JSON：`data/reports/weight_quant/humming_eval.json/.md` 存在，含逐组合结论、命令、日志、限制；`vendor/strata` 后补适配条件已登记（本轮不实现）。

## J. 代码发布与一键安装（AC-14 / AC-15）

- [x] vLLM 魔改清单 `data/reports/release/vllm_mods_manifest.json`：`/opt/vv` 快照（vLLM 0.34.0、humming 0.1.19、`vllm_gguf_plugin 0.0.5` 归属核实、`cxs_residual_hook`、`.pth`、原地修改）逐项记录；无遗漏、无密钥。
- [x] `vllm-s` 仓库：以 vLLM 0.34.0 上游为基底（记录 tag/commit）+ 本项目插件/补丁/本轮 GSQ-Humming 适配（如涉及）+ `INSTALL.md`；含上游许可（Apache-2.0）与派生改动说明；无密钥/模型权重入库。
- [x] `vllm-s` 推送成功：远端 `git@github.com:nbllt666/vllm-s.git` 有对应 commit；`git ls-remote`/push 日志（`vllm_s_push.log`）与 commit sha 落盘（失败如实 blocked，不伪造）。
- [x] Strata 提交：`vendor/strata` 本地改动（既有 6 文件 T1/T9a + NFR-1 + seal4）已提交，保留上游 `origin` 与历史；无密钥/权重入库。
- [x] Strata 推送成功：`git@github.com:nbllt666/Strata-turbo-steel.git` 有对应 commit；push 日志（`strata_push.log`）与 commit sha 落盘（失败如实 blocked）。
- [x] Strata 一键安装保持：`START-HERE.bat`、`setup.sh`（可执行）、`terminal/setup.py`、`docs/SOURCE_INSTALL.md` 完整未被破坏；`--kv seal4_*` 等新特性默认关闭、不阻断默认构建/安装；`START-HERE.bat:53-63` 的 `terminal/setup.py --update` 拉最新代码机制/覆盖 fork 风险已在验证中记录/规避。
- [x] 新克隆一键安装验证：从 `Strata-turbo-steel` 远端克隆到临时目录，按一键安装/非交互等价步骤构建 `strata-q36` 并最小冒烟（`--help`/本地模型 READY）通过；或如实记录边界与原因（`strata_oneclick_verify.log`）。
- [x] 安全检查：`git ls-files`/diff 无密钥、无模型权重、无 >100 MB 大文件；未 force-push 覆盖未知历史。
- [x] 发布证据：`data/reports/release/release_manifest.json` + `strata_push_and_oneclick.md` 存在（remote/branch/commit/push/克隆验证/限制）。

## 三段交接

### (1) 工程过程

2026-12-20 规划阶段：核查上一轮 T9 验收矩阵/阻塞、s0601 就绪清单、行为层协议提案、NFR-1 实测报告；只读核查 vendor q36 KV 路径（`q36_engine.cu`、`kv_q4.hpp`、`steer_tables.cpp`、`strata_gpu_engine.cmake`）与构建配置；检索并核实 SealKV（arXiv:2612.02036v1）与 KVSeal（arXiv:2611.40469）；AskUserQuestion 获得授权与口径；编写 `spec.md` / `tasks.md` / `checklist.md`；GN-004 Spec 阶段审查 `c86e2e04-946b-4293-95db-81f914721fa7` 警示放行，W1–W7 已修（连续 KV 布局/非 paged、q36 无 `--kv-resident`、steer_tables.cpp 与 q4lite、cmake 由 T4 登记、随机 BF16 不设压缩率下限、MiB 口径 + 授权留痕列 T0.4、论文引用状态标注）；随后用户反馈追加 ISTA GSQ-RCO 自动量化权重（反量化允许、W4A16/W4A8/W4A4、Humming 内核），第二次 AskUserQuestion 确认口径（vLLM 先行 + vendor 后补、三精度、小模型端到端 + 35B 脚本、允许 clone/安装），补写工作流 C（T6–T9）并追加本清单 H/I 两节 → GN-004 Spec 复审 `c0ab52fc-7028-4be2-acf9-1dda66ba9495`：警示放行（无阻断/无 SOFT_BLOCK，W1–W6 已修）；随后用户第三次反馈追加工作流 D（vllm-s / Strata-turbo-steel 推送 + Strata 一键安装保持），补写 T9–T10 与本清单 J 节 → GN-004 Spec 第三次审查 `95625f4d-56f3-4468-9a15-5df9c134a88a` 警示放行（W1–W5 已修）→ 人类批准（NotifyUser completed + AskUserQuestion 授权）→ **2026-12-20 实现 T0**：T0.1 s0601（`bf91c532`，public 3 新文件 + BASELINE 27 文件 PASS + 34 passed）‖ T0.2 pilot3（`bb709745`，30 prompt、名义 540/实际 542 GEN、pass=false/accepted=[]、抽检 36 条 pending）→ T0.3 NFR-1（`46b76efe`，活跃层稀疏分配、重建、token 一致、显存 A→C +6 MiB ≤8 MiB pass）→ T0.4 锚点/验收矩阵/`current-note.md` 更新与复跑 → GN-004 T0 阶段初审 `3fa806fa-5d9f-4aef-9701-5a8b34c53e95` 阻断（B1/B2 治理状态闭合矛盾；实体产物经独立复核通过；W1–W6）→ 修复 B1/B2/W 项 → GN-004 T0 阶段复审 `b4e025f4-43cd-49cf-a8be-a75dc838094f` 阻断（仅文档状态残余 B1–B3/W1–W7）→ 修复本清单状态/三段交接、上一轮 spec Handoff、`current-note` 字段与 W 项 → 待完整复审（复审通过前 T0.4 保持 in_progress、本清单 L23 不勾选）。

### (2) 交接状态

- 三件套：已批准并进入实现（规划经 GN-004 Spec 三轮审查警示放行：`c86e2e04` / `c0ab52fc` / `95625f4d`）；
- 任务：**T0–T10 = completed**（T0 收尾 GN-004 `208ea965` / `3fa806fa` / `b4e025f4` 警示放行；T5 GN-004 阶段审查 `f24f3bd5` 警示放行；T10 GN-004 终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` 警示放行、AC-10 4/5）；
- 实现：`public/` 仅授权 3 新文件 + `BASELINE.json`（PASS 27 文件）；`vendor/strata` 已提交推送 `1b8cdc44…`@`turbo-steel`（T1/T9a/--fixed-experts/NFR-1/T1 dump/T2/T3/T4 seal4 + `cx_steer` 头文件 + 码表）；`vllm-s` `a796cef5…`@`cxs-vllm-0.34.0`（更正：`cxs-vllm-0.34.0`）；新克隆构建 `eb7e1f30…`+3 模式冒烟 pass；GSQ/RCO clone、隔离 venv、Qwen3-0.6B 与数据已就绪（未改 `/opt/vv`）；T5b 注入轨迹测量已入报告；
- 本清单勾选：**全部勾选完成**（A 18/18、B–F 31/31、G 6/6、H 6/6、I 6/6、J 9/9 = 76/76）；GN-004 T1–T5 阶段审查 `f24f3bd5` 警示放行；GN-004 交付前终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` 警示放行（AC-10 4/5）。
- 备注：工作流 C（T6–T8：ISTA GSQ-RCO 权重自动量化 + Humming 内核）与工作流 D（T9–T10：vllm-s / Strata-turbo-steel 发布 + 一键安装保持 + 总交付）为 2026-12-20 用户反馈追加；2026-12-20 人类批准后执行 T0：T0.1 s0601（`bf91c532`）、T0.2 pilot3（`bb709745`，pass=false/accepted=[]）、T0.3 NFR-1（`46b76efe`，+6 MiB ≤8 MiB pass）完成；T0.4 GN-004 初审 `3fa806fa-5d9f-4aef-9701-5a8b34c53e95` 阻断（B1/B2 状态闭合矛盾、实体产物复核通过、W1–W6 已修/登记），待完整复审。

### (3) 最终结果

- 规划与验收清单（本三件套）已批准；T0 实体产物：`public/schema/{emotion_direction_catalog.schema.json,motivation_dynamics.schema.json,CHANGELOG.md}`、`public/BASELINE.json`、`data/reports/motivation_v2/{s0601_apply_20261220.log,behavior_prompts_v1.json,behavior_acceptance_pilot3.json/.md,behavior_ab_raw_pilot3.json,behavior_spotcheck_pilot3.json,nfr1_regression_20261220.json,vram_delta_20261220.json,strata_q36_build_nfr1_20261220.log}`、`engine_patch/{backup_vendor_20261220/,vendor_nfr1_20261220.patch,VENDOR_CHANGES.md}`、`.trae/documents/20261220_模块0_上一轮授权收尾.md`。
- 结论：s0601 PASS（27 文件、34 passed）；pilot3 `pass=false` 如实；NFR-1 显存 +6 MiB ≤8 MiB pass；T0.4 经 GN-004 复审 2 `208ea965-7b22-4d33-827f-96dd43999156` 警示放行（无阻断、无 SOFT_BLOCK；W1–W7 已处置）后闭合；A 段 18/18 已勾选；后续每项勾选必须附实体证据路径与读数。 **T10 终审闭合（2026-12-20）**：GN-004 终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` 警示放行、AC-10 4/5；T9 完成（vllm-s `a796cef5…`@`cxs-vllm-0.34.0`；Strata `1b8cdc44…`@`turbo-steel`；新克隆构建 `eb7e1f30…`+3 模式冒烟 pass）；T5b 注入轨迹测量已入报告；全量 pytest 首次 1931.06 s/921 passed/4 skipped/2 failed（1 旧断言已修+1 既有 flake）→ W3 复跑 1426.36 s/**923 passed/4 skipped/0 failed**，EXIT=0，日志 `data/reports/pytest_full_seal4_final_20261220.log`；checklist 全部勾选。 **T10 闭合（2026-12-20）**：T9 两远端推送 + 新克隆验证通过；T10 GN-004 终审 `0e96e63d` 警示放行、AC-10 4/5；checklist 76/76 勾选；全量 pytest 1931.06 s/921 passed/4 skipped/2 failed（1 旧断言已修、1 既有 flake）。
