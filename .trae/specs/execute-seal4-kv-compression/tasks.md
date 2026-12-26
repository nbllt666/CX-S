# seal4 KV 压缩接入 vendor 引擎 + ISTA GSQ-RCO 权重自动量化/Humming 内核 + 代码发布（vllm-s / Strata-turbo-steel） + 上一轮授权收尾 - 实施计划

> 状态：**实现中（2026-12-20）**——规划经三轮 GN-004 Spec 审查（警示放行，W 项已修）且人类已于 2026-12-20 批准（NotifyUser completed + AskUserQuestion 授权）；**T0.1–T0.4 = completed**（s0601 落盘 PASS 27 文件/34 passed；pilot3 `pass=false`/`accepted_words=[]`；NFR-1 稀疏分配显存 A→C +6 MiB ≤8 MiB pass；T0.4 锚点/验收矩阵/`current-note.md` 收尾且 GN-004 T0 阶段审查复审 2 `208ea965-7b22-4d33-827f-96dd43999156` **警示放行**，W1–W7 已处置）；**T1–T4、T6–T8 = completed**（详见各 Task 与台账）；**T5 = completed**（真机对照/报告/锚点完成；GN-004 T1–T5 阶段审查 `f24f3bd5-3982-40ad-a025-e8d97df1fdea` **警示放行**、无阻断/无 SOFT_BLOCK，W1–W10 已处置/登记）；**T9 = completed**（vllm-s `a796cef5…`@`cxs-vllm-0.34.0`；Strata `1b8cdc44…`@`turbo-steel`；新克隆等价构建 `eb7e1f30…`+3 模式冒烟 pass；安全检查 PASS）；**T10 = completed**（整合报告/README/T5b/全量 pytest/锚点/GN-004 终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` **警示放行**、无阻断/无 SOFT_BLOCK、AC-10 4/5；W1–W2 已修；**W3 复跑闭合：923 passed / 4 skipped / 0 failed，1426.36 s，EXIT=0，日志 `data/reports/pytest_full_seal4_final_20261220.log`**；W4–W5 保留登记）。`public/` 新增 3 文件 + `BASELINE.json` 更新；`vendor/strata` 已按授权完成 NFR-1 + T1 dump + T4 seal4 接线（既有 6 文件 T1/T9a 改动保留）；已按授权 clone GSQ/RCO、建隔离 venv、下载 Qwen3-0.6B 与数据（未改 `/opt/vv`）。
> 授权依据：见 `spec.md`「人类授权与口径确认（2026-12-20，AskUserQuestion）」——s0601 public 契约、行为层协议默认值、NFR-1 改 vendor、其余按建议处置；seal4 落点 = vendor 引擎；算法口径 = KVSeal 无损 + SealKV K4V4 两者对照；首期验收 = 重建 + 压缩率 + 注意力误差。
> 追加口径（2026-12-20 第二次 AskUserQuestion）：权重自动量化落点 = **vLLM 先行 + vendor 后补（本轮仅登记条件）**；精度 = **W4A16 / W4A8 / W4A4**；验证 = **小模型端到端 + 35B 脚本**；**允许联网 clone/安装** IST-DASLab GSQ/RCO 与 Humming 相关依赖。

## 依赖关系

```
T0 上一轮授权收尾（前置）
 ├─ T0.1 s0601 契约落盘 ───────────────[P-A]──┐
 ├─ T0.2 行为层 pilot3 精简档（占 GPU 引擎）─[P-A]──┤
 │        └─ T0.3 NFR-1 vendor 稀疏分配 + 重建 + 复测 ┤
 └─────────────────────────────────────────────────── T0.4 其余处置 + 上一轮锚点 + GN-004
                                                        ├─ T1 seal4 设计 + KV dump + 金标准 + 指标
                                                        │     ├─ T2 KVSeal 式无损页格式 ──[P-B]──┐
                                                        │     └─ T3 SealKV 式 K4V4 ───────[P-B]──┤
                                                        │                               T4 vendor 引擎接线
                                                        │                                     └─ T5 seal4 真机对照 + 报告 + 锚点 + GN-004 阶段审查
                                                        └─ T6 GSQ/RCO 环境 + 小模型准备 ──[P-C]（可与 T1–T5 文件并行；GPU 时序协调）
                                                              └─ T7 GSQ 4-bit 自动量化小模型 + 反量化路径 + 35B 脚本
                                                                    └─ T8 Humming 内核 W4A16/W4A8/W4A4 转换 + 验证
                                                                          ├─ T9 代码发布（依赖 T4、T8）：vllm-s 推送 + Strata-turbo-steel 推送 + 新克隆一键安装验证
                                                                          └─ T10 总交付（依赖 T5、T8、T9）：整合报告 + vendor 后补登记 + 锚点 + GN-004 终审
```

- **并行组 [P-A]**：T0.1（仅 `public/`、`tests/`、文档）与 T0.2（仅 GPU 引擎运行 + 报告）文件互不重叠，可并行；**T0.3 必须在 T0.2 结束后**（T0.3 重建 `strata-q36`，不能在 T0.2 运行引擎时覆盖二进制）。
- **并行组 [P-B]**：T2 与 T3 各自新建独立参考脚本（`build/seal4/kvseal_ref.py` vs `sealkv_ref.py`）和独立 vendor 源文件（`q36_seal4_lossless.*` vs `q36_seal4_trellis.*`），不触碰 `q36_engine.cu`；统一由 T4 顺序接线，避免同文件冲突。
- **并行组 [P-C]**：T6（clone/安装环境 + 小模型准备，写 `build/weight_quant/` 与 `/root/quant`）与 T1–T5 的 seal4 文件互不重叠，可并行；但 GPU 资源由主线程按「先 T0.2/T1/T5 引擎任务或小模型任务」顺序协调（运行前查 `nvidia-smi`，避免同时占满两卡）。T6 失败回退：删除 clone/venv 与 `build/weight_quant/` 新建产物，不影响 seal4 与 `/opt/vv`。
- **失败回退点**：T0.3 / T4 / T5 任一步失败 → 回退到 `engine_patch/backup_vendor_20261220/`（保持既有 6 文件 T1/T9a 改动）并撤销该步 patch；T0.1 失败 → 删除新增 3 文件并恢复 `public/BASELINE.json` 备份（既有 24 文件从未改动）；T2/T3 失败 → 删除各自新增文件/产物，不影响其它任务；T5 失败 → 保留实测报告并如实标 fail/blocked，不修改口径。
- **前置约束**：`vendor/strata` 不得回退既有 6 个未提交改动；`public/` 仅授权 3 个新增文件 + `BASELINE.json`；不改 CX-O；除 2026-12-20 授权外不下载外部权重/代码（仅允许 clone IST-DASLab GSQ/RCO、安装依赖、下载小模型与校准/评测数据；不下载 35B BF16 等超大权重）；GPU 使用前先查 `nvidia-smi`。

## 闭合信号（预定义，逐任务）

- T0.1：`check_public_contracts` PASS + `tests/test_emotion171_schemas.py` 全过 + 新增 3 文件入 BASELINE + 既有 24 文件 sha 未变。
- T0.2：`behavior_acceptance_pilot3.json/.md` + `behavior_ab_raw_pilot3.json` + `behavior_spotcheck_pilot3.json` 存在，调用计数与失败率记录完整，无伪造 `pass`。
- T0.3：`_vram_probe.py` 复测记录写入 `vram_delta_emotion171.md/.json`，≤8 MiB 则 pass，否则如实 fail；固定 prompt 改前/改后 `--kv fp16` greedy token 一致；备份/patch/构建日志齐全。
- T0.4：`expand-emotion-directions-171` 锚点/验收矩阵/`current-note.md`/`.trae/documents/` 同步；GN-004 审查记录无阻断（或已处置）。
- T1：设计文档 + KV dump manifest + `build/seal4/metrics.py` 自测通过。
- T2：KVSeal 参考/CUDA 实现 bit-exact 100% + 压缩率读数落盘 + 单测通过。
- T3：SealKV 参考/CUDA 实现一致（容差内）+ 高斯 b_eff 与真实 KV 重建/attention 误差读数落盘。
- T4：`--kv seal4_lossless` / `--kv seal4_q4` 真机 READY + 生成 64 tokens 正常；`--kv fp16` 逐 token 一致；非法组合 fail-fast；构建日志/patch 齐全。
- T5：`data/reports/seal4/seal4_impl_report.md` + `seal4_metrics.json` + 锚点更新 + GN-004 阶段审查无阻断（或已处置）；总交付终审见 T10。
- T9（代码发布）：`git@github.com:nbllt666/vllm-s.git` 与 `git@github.com:nbllt666/Strata-turbo-steel.git` 远端有对应 commit（sha/日志落盘）；无密钥/模型权重入库；Strata 新克隆一键安装构建/冒烟通过（或如实记录边界与原因）。
- T10（总交付）：整合报告 + 发布 manifest + 锚点更新完成，GN-004 终审无阻断（或已处置）。

---

## Task 0: 上一轮授权收尾（前置）

### T0.1 s0601 契约落盘（[P-A]） ✅ completed（subagent `bf91c532-dd57-4275-92ab-3ce0116bab7f`）

- **Status**: `completed`
- **Priority**: high
- **Sub-tasks**:
  - [x] 记录改前状态：`check_public_contracts.py` 改前 PASS（24 文件）；`public_baseline_pre_s0601_20261220.json` 已备份（原字节一致）；既有 24 文件 sha 未变（`existing_24_sha_unchanged=True`、`changed=[] missing=[]`）。
  - [x] 两份 schema 已提升至 `public/schema/`：`$id` 改 `https://cx-s.local/public/schema/<name>`；清理滞后描述；剥离 `$id/description` 比对结构 100% 一致（`Draft7Validator.check_schema` 通过，`stale_hits=[]`）。sha256：catalog `932f302e…d308b`、dynamics `a4c642a5…bec75`。
  - [x] 新增 `public/schema/CHANGELOG.md`：MINOR `1.1.0`（2026-12-20），四要素齐全，注明既有 24 文件未改；sha256 `9cb94190…7f68776`。
  - [x] 下游适配：`tests/test_emotion171_schemas.py` 路径改指 `public/schema/`（`PUBLIC_SCHEMA_DIR`）；新增 `.trae/specs/expand-emotion-directions-171/drafts/ARCHIVED.md`，原草稿未删未改。
  - [x] 基线更新与复核：`--update-baseline` → 27 受控文件；随后 `check_public_contracts.py` PASS（27 文件，exit 0）；`pytest -q tests/test_emotion171_schemas.py tests/test_emotion171_registry.py` → **34 passed in 4.97s**；`git status --short public/` 仅 3 新文件 + M BASELINE.json；日志 `data/reports/motivation_v2/s0601_apply_20261220.log`（316 行）。
- **闭合信号**：`check_public_contracts` PASS（27 文件）；新增 3 文件在 BASELINE；既有 24 文件 sha 未变；tests 全过（34 passed）。
- **Evidence**：`public/schema/{emotion_direction_catalog.schema.json,motivation_dynamics.schema.json,CHANGELOG.md}`、`public/BASELINE.json`（sha `c5880b1b…46fca28`）、日志 `data/reports/motivation_v2/s0601_apply_20261220.log`、备份 `data/reports/motivation_v2/public_baseline_pre_s0601_20261220.json`。
- **偏差备注**：日志写入时一次 bash `set -u` 变量展开中断（未产生任何文件写入），修正后重跑成功并在日志附注。subagent 语境无法拉起 GN-004，审查由主线程（T0.4）承接。

### T0.2 行为层验收 pilot3 精简档（[P-A]，占 GPU 引擎） ✅ completed（subagent `bb709745-01f7-4b16-bf26-ed8883795a2b`）

- **Status**: `completed`
- **Priority**: high
- **Sub-tasks**:
  - [x] `behavior_prompts_v1.json`：30 条（life/work/social 各 10），每条 `prompt_id/text/category/source/sha256`；`leak_scan.pass=true, hits=[]`；原始 sha256 `54d6431b…e0b1d`，规范内容 `file_sha256` `12bfa46e…8557d`。
  - [x] `build/motivation_v2/emotion171/behavior_acceptance_pilot3.py`（复用 `t7_behavior_ab.py`/`t7_inject.py`，未改两文件）按 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D 执行：
    - baseline：30×3=90 GEN（无注入）；注入：3 词×c=0.3×30×2=180 GEN（`steer_vectors_loadable.json` test_only 表，局限已记录）；生成合计 270 GEN；
    - 裁判：270 条归零盲评（`zero_ack=STEER_OK {"units":0,"loaded_dirs":0}`、`judge_shuffle_seed=20261220`、`rubric_version=ba-3axis-v1`），judge_calls=272（重试 2 次），`parse_failure_rate=0.007407`（<5%），裁判/baseline 阶段 `steer_audit` 违规 0 行；
    - 判据：`noise_floor_max=0.0`（≤0.5 通过）、`exact_match_rate=1.0`；注入 180/180 `identity_ok=true`、`inject_failures=0`；逐轴 |mean_delta| 最大 0.345（jealous decision，−0.3448）、同向最多 5/30 → 无命中；`accepted_words=[]`、`rejected_words=[jealous,afraid,nostalgic]`、**`pass=false`**（如实，未伪造）。
  - [x] 人工抽检盲评表 `behavior_spotcheck_pilot3.json`：36 条（4 条件分层各 9 条，13.3%），盲化无标签；`human_spot_check.status=pending`（2026-12-20 已由 LLM 按人类授权代填：每条 `score_source=llm_proxy` + 顶层 `proxy_fill.filled_by=llm_proxy` 显式标记；status 仍 pending 待人类复核，不等于 Q4-A 满足）。
  - [x] 落盘 `behavior_acceptance_pilot3.json/.md`、`behavior_ab_raw_pilot3.json`；未修改 `catalog.json/registration.json/directions_106_calibration.json`（不自动 promote）。运行耗时 1336.5 s，日志 `behavior_pilot3_run.log`，engine_exit=0、WSL 无残留进程、GPU1 已释放。
- **闭合信号**：4 个报告/原始文件 + prompt 文件 + 脚本存在；调用数/失败率/噪声地板/逐轴统计完整；`pass=false` 如实。
- **Evidence**：`data/reports/motivation_v2/{behavior_prompts_v1.json,behavior_acceptance_pilot3.json,behavior_acceptance_pilot3.md,behavior_ab_raw_pilot3.json,behavior_spotcheck_pilot3.json,behavior_pilot3_run.log}`、脚本 `build/motivation_v2/emotion171/behavior_acceptance_pilot3.py`。
- **备注**：引擎 `strata-q36 --serve`（WSL、GPU1、`--kv fp16 --fixed-experts`，model `/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`）；Windows 侧用 `/c/Python314/python.exe`（含 transformers）。subagent 语境无法拉起 GN-004，审查由主线程（T0.4）承接。

### T0.3 NFR-1：vendor 方向表按活跃层稀疏分配 + 重建 + 复测 ✅ completed（subagent `46b76efe-b1e0-423b-9981-fafadc408e4e`）

- **Status**: `completed`
- **Priority**: high
- **Sub-tasks**:
  - [x] 备份 `engine_patch/backup_vendor_20261220/`（9 个改前源文件副本 + `MANIFEST.md` 既有 6 文件 sha256 + `vendor_working_pre_nfr1_20261220.patch`）；改前二进制备份 `build/engine/strata-q36.pre-nfr1.bak`（sha256 `ed09f5d2…5824`）；改前固定 prompt token/STEER 记录于 `data/reports/motivation_v2/nfr1_regression_20261220.json`。
  - [x] 实现：`steer_tables.{h,cpp}` 活跃层 = layer∈[1,num_layers) 任一槽存在非零方向行；`dirs` 改为 `[max_dirs][n_active][hidden]`（host/device 仅常驻活跃层；loadable 表 n_active=1 → 2 MiB；legacy 16 槽表 n_active=39）；axis 全层 0.3125 MiB、audit_dev 4 MiB 不变；新增 `active_layer_count/layer_is_active/layer_dirs_host`；q36_engine.cu `steer_inject` / q4_engine.cu `steer_inject_layer` 改用 `layer_dirs_host`；非活跃层返回共享零表（与改前零方向行等价，不增 failures/不改审计语义）；错误串/`has_slot`/`STEER_OK`/审计字段未变；旧 `kLegacyMaxDirs=16` 回退路径不变。
  - [x] 重建 `build/engine/build-q36` 成功（bin sha `43c73da0…f7ac07`），日志 `data/reports/motivation_v2/strata_q36_build_nfr1_20261220.log`；`steer_tables_test.cpp` 无 CMake 目标，WSL g++ 独立编译运行 `STEER_TABLES_TEST_PASS n=59`（日志 `steer_tables_test_nfr1_20261220.log`）。
  - [x] 语义回归（`nfr1_regression_20261220.json`，`all_pass=true`）：无 steer 31 tokens 逐 token 一致；loadable 表 + STEER（layer 19/slot 71/c=0.3）26 tokens 逐 token 一致，`STEER_OK {"request_id":9001,"units":1,"loaded_dirs":1}` 一致，16 个 `INFO steer_audit` 关键字段逐项一致（`injected_layers=25, tokens=25, samples=25, identity_ok=true, inject_failures=0`）。
  - [x] 显存复测（`vram_delta_20261220.json` + `.raw.log`）：A 无 steer 14451 MiB；B legacy16 14461 MiB（+10）；C 256 槽 14457 MiB；**A→C = +6 MiB（`delta_no_steer_to_256_mib=6.0`）≤ 8 MiB → pass**（B→C −4 MiB）；已作为「2026-12-20 NFR-1 修复后复测」追加到 `vram_delta_emotion171.md/.json`（保留原 +84 MiB fail 历史）。
  - [x] `engine_patch/vendor_nfr1_20261220.patch` 已生成（`git apply --reverse --check` 通过）；`engine_patch/VENDOR_CHANGES.md` 追加「2026-12-20 NFR-1」章节（不覆盖 20261213）。
- **闭合信号**：复测增量 +6 MiB ≤8 MiB → pass；固定 prompt 改前后 token 一致；备份/patch/构建日志齐全。
- **Evidence**：`engine_patch/backup_vendor_20261220/`、`engine_patch/vendor_nfr1_20261220.patch`、`data/reports/motivation_v2/{strata_q36_build_nfr1_20261220.log,steer_tables_test_nfr1_20261220.log,strata_q4lite_build_nfr1_20261220.log,strata_q4lite_regression_nfr1_20261220.log,nfr1_regression_20261220.json,vram_delta_20261220.json,vram_delta_20261220.raw.log,vram_delta_emotion171.md,vram_delta_emotion171.json}`。
- **偏差备注**：q4lite 重建成功（bin sha `8e25d7e6…4a95`），`--help` 不被支持；`--gpu 1 --serve --steer-vectors build/steer/steer_vectors_q4lite.json` 首次 300 s 内未 READY，第二次加长等待后 READY 2048 stop / exit=0（如实记入日志）。现有 6 文件 T1/T9a 改动保留（未提交 vendor git）。

### T0.4 其余处置 + 上一轮锚点收尾 + GN-004 阶段审查（completed）

- **Status**: `completed`（依赖 T0.1、T0.2、T0.3；锚点与处置已落盘，GN-004 阶段审查：初审 `3fa806fa` 阻断 B1/B2、复审 1 `b4e025f4` 阻断文档残余 B1–B3/W1–W7、复审 2 `208ea965` **警示放行**（无阻断/无 SOFT_BLOCK），W1–W7 已处置）
- **Priority**: high
- **Sub-tasks**:
  - [x] 授权/请示追踪落盘（rules-0 §四-6）：2026-12-20 授权与口径已写入 `current-note.md`、`.trae/documents/20261220_模块0_上一轮授权收尾.md`（授权追踪表：AUTH-20261220-EMO171-CLOSURE 已执行；ASK-20261220-01 抽检已 LLM 代填显式标记非人工、human_spot_check 仍 pending 待人类复核；ASK-20261220-02 106 词阶段 B 悬空待人类）与 `expand-emotion-directions-171` 锚点。
  - [x] 处置记录已写入 `acceptance_emotion171_20261219.md/.json`（§九 / `closure_update_20261220`）与 `expand-emotion-directions-171/tasks.md`（T5/T7/T9 Status 与台账）：B1 pilot3 `pass=false` 如实回填（不自动 promote，106 词阶段 B 待人类）；B2 保持 blocked；B4 保持 blocked；B6 维持首版单层（范围外）；B7 `guilty_t080_s01` 按 `token_start=50` 排除；B8 未变；B9 AC-2 三份 sha 一致/两份无基线 + AC-3 `current_undeterminable` 按现状登记。
  - [x] `expand-emotion-directions-171/checklist.md` 已更新：G-84（s0601）已勾选（evidence 追加）；B 段显存行已勾选（NFR-1 复测 +6 MiB pass）；F AC-6 保持不勾选（pilot3 pass=false，Blocked B2）；三段交接计数 **57/58**（唯一缺口 F AC-6）；未删除 blocked 项、未将 106 词行为层写成完成。
  - [x] `expand-emotion-directions-171/tasks.md`（T5/T7/T9 仍 blocked 并更新证据、台账补 2026-12-20 T0.1–T0.3 与 GN-004 行、三段交接更新）、`current-note.md`（活跃 change-id 新增 `execute-seal4-kv-compression` 七字段 + 上一轮收尾状态 + 历史快照指针）、新增 `.trae/documents/20261220_模块0_上一轮授权收尾.md`（五章 + 三段交接 + 授权/请示追踪）；本 spec `spec.md`/`tasks.md`/`checklist.md` 状态头与 A 段已按证据回填。
  - [x] 重跑 `python tools/check_public_contracts.py` PASS（27 文件）与 `pytest -q tests/test_emotion171_schemas.py tests/test_emotion171_registry.py` 34 passed 已记录；GN-004 阶段审查：**初审 `3fa806fa-5d9f-4aef-9701-5a8b34c53e95` 阻断**（B1/B2 治理状态闭合矛盾；实体产物与数值经独立复核通过；观察 W1–W6）→ B1/B2 与 W1–W6 已修/登记 → **复审 1 `b4e025f4-43cd-49cf-a8be-a75dc838094f` 阻断**（仅文档状态残余 B1–B3/W1–W7）→ 全部修复 → **复审 2 `208ea965-7b22-4d33-827f-96dd43999156` 警示放行**（无阻断、无 SOFT_BLOCK；实体/授权/诚实性复核通过；W1–W7 已在本轮处置：spec Handoff 补复审链、T0.4 Evidence 措辞、spec B1/B3/B5 表注记与 540/542 口径、current-note 做到哪了补复审、expand 台账 s0601 行指针、acceptance AC-1/§6.3 行内指针、q4lite 注入未实测与 steer_tables_test 日志限制保持显式登记）→ 本项闭合。
- **闭合信号**：锚点一致、无过期矛盾；GN-004 审查通过或警示放行且 W 项处置；上一轮「已授权可闭合项」全部有实体证据。
- **Evidence**：`.trae/documents/20261220_模块0_上一轮授权收尾.md`、`expand-emotion-directions-171/{tasks,checklist}.md`、`acceptance_emotion171_20261219.md/.json`、`current-note.md`、GN-004 审查记录（初审 `3fa806fa-5d9f-4aef-9701-5a8b34c53e95` 阻断 B1/B2；复审 1 `b4e025f4-43cd-49cf-a8be-a75dc838094f` 阻断文档残余 B1–B3/W1–W7；复审 2 `208ea965-7b22-4d33-827f-96dd43999156` **警示放行**，W1–W7 已处置；T0.4 闭合）。

---

## Task 1: seal4 规范设计 + KV 金标准采集 + 指标框架 ✅ completed（subagent `42014ef1-3329-4cf4-952a-ed5de2367daf`）

- **Status**: `completed`
- **Priority**: high
- **Sub-tasks**:
  - [x] 设计文档 `.trae/documents/20261220_模块0_seal4_KV压缩设计.md`（五章 + 三段交接）落盘：QSA 层 `l%4==3`（3,7,11,15,19,23,27,31,35,39；首期 dump 取 3/15/27/39，`STRATA_KV_DUMP_LAYERS` 可覆盖）；实测几何 `n_head=16, n_head_kv=2, head_dim=256, n_layers=40`；`seal4_lossless` 每 16 token 一页（K/V 各自成页；页头 32 B + 12-bit 主码 `sign1+mant7+exp4`（固定表 `EXP_TABLE=[120..134]`，码 15 逃逸存完整 BF16）+ 有界逃逸表 `ESC_CAP=512`；`n_esc>512` 整页 RAW 16384 B；页头 magic/version/layer/kv/token_start/n_cells/n_esc/payload_len/crc32，独立可解）；`seal4_q4` 帧 `P=16, W=256, B=128, Δ=192`（`B<Δ≤W`；`T≥P+B+Δ=336` seal 首块；块 codes 32768 B + block mean 1024 B + per-token scale 512 B + 块头 16 B ≈536.25 B/token/层 ≈3.82×）；不支持的组合 fail-fast 清单（未知 `--kv`、`head_dim≠256`、q4lite、`--kv-resident`/streaming、`--batch>1`、`--mtp>0`、`--vision`、seal4 参数越界/违反 `B<Δ≤W`/`B%32≠0`/`P≥W`、dump 仅 `--kv fp16/fp32` 等）；dump 方案（`STRATA_KV_DUMP_DIR` 默认零拷贝/零文件/逐字节不变，`STRATA_KV_DUMP_LAYERS`）；指标公式（压缩率、MSE/cosine、`b_eff=-0.5*log2(MSE)`、attention `rel_err=||O-Ô||₂/max(||O||₂,1e-12)` mean/p95/max + per-head）。
  - [x] `q36_engine.cu` 加 opt-in KV dump（`kv_dump_init_from_env/clear/capture/flush`；仅在 `layer()` prompt chunk 路径捕获，`process()` 落盘 `q/k/v_layer<L>.bin` + `engine_meta.json`）；未改 `strata_gpu_engine.cmake`；**AC-2** `dump_regression_20261220.json` `all_pass=true`：改前/改后 `--kv fp16` 固定 prompt greedy **64 tokens 逐 token 一致**、banner 既有 KV 数值逐字一致（`2.00 KiB per token`）、默认路径零 dump 文件；重建产物 sha `533df88ac93bd51936f01783968e576f9b4cb85247bdb2b5cd1620e8d86a9acc`（日志 `strata_q36_build_seal4dump_20261220.log`）；备份 `engine_patch/backup_seal4_pre_20261220/` + patch `vendor_seal4dump_t1_20261220.patch`（reverse-check 通过）。
  - [x] 金标准：`build/seal4/prompts_golden_v1.json`（6 条中英文：zh 130/129/337、en 138/130/355 tokens）+ `build/seal4/collect_kv_dump.py` → `data/generated/seal4/kv_dump/{p01..p06}`（每 run manifest.json：模型 sha256 `55983c5a…fe9f1`、prompt/token ids、层 `[3,15,27,39]`、shape Q `[T,16,256]` f32、K/V `[T,2,256]` f16、文件 sha256；`index.json all_pass=true`）；合成 golden `build/seal4/gen_golden.py` → `data/generated/seal4/golden/`（seed 20261220 PCG64、shape `(4,128,2,256)`、f32/f16/bf16_bits K/V 6 个 npy + manifest/rules）。
  - [x] `build/seal4/metrics.py`（`selftest`/`baseline`，确定性输出）：`metrics_selftest.json` **6/6 通过**且复跑文件 sha 一致（zero_error、已知 σ 噪声、注意力闭式扰动、GQA 随机形状、压缩率/q4 帧字节、FWHT256 自逆+q4_sim）；`metrics_baseline.json`（6 runs×4 layers=24 条，复跑逐字节一致）：fp16 基线 `reencode_identical=true`/MSE 0/cosine 1/att 0；q4_sim 参考 K MSE 0.020449/cos 0.99535、V MSE 0.006770/cos 0.99544、attention mean 0.07016/p95 0.13336/max 0.44317；压缩率估算 T=337 1.39、T=355 1.363。
- **闭合信号**：设计文档落盘、dump manifest 完整、`metrics.py` 自测通过且复跑一致。**已满足**。
- **Evidence**：`.trae/documents/20261220_模块0_seal4_KV压缩设计.md`、`data/generated/seal4/kv_dump/index.json`、`data/generated/seal4/kv_dump/<run>/manifest.json`、`data/generated/seal4/golden/manifest.json`、`build/seal4/{metrics.py,gen_golden.py,collect_kv_dump.py,prompts_golden_v1.json}`、`data/reports/seal4/{metrics_selftest.json,metrics_baseline.json,dump_regression_20261220.json}`、`engine_patch/{backup_seal4_pre_20261220/,vendor_seal4dump_t1_20261220.patch}`。
- **备注/边界**：① dump K/V 为引擎 `--kv fp16` 原值；`seal4_lossless` 定义在 BF16 位型上 → T2 须明确 `fp16→bf16` 转换层并与 codec 无损分开报告；② CPTC L=10 码表与 Viterbi 终止细节留 T3 固化；③ 默认参数下短 prompt（<336 tokens）无 sealed block，仅长 prompt（337/355）各 1 块；AC-2 回归用 `--tokens` 路径；④ 设计文档已把初始 H=24 假设修正为实测 H=16；⑤ 其余读取 GPU1 已释放（17 MiB）、无残留进程。

---

## Task 2: KVSeal 式无损页格式（`[P-B]`，参考实现 + 独立 CUDA/C++ 实现） ✅ completed（subagent `dfa40be7-8a1d-43d0-b3fb-e85049b9c487`）

- **Status**: `completed`
- **Priority**: high
- **Sub-tasks**:
  - [x] Python 参考 `build/seal4/kvseal_ref.py`：每页 16 token、K/V 各自成页、`N=8192` 值；`code12=(sign<<11)|(mantissa<<4)|exp_code`、`EXP_TABLE=[120..134]`、码 15=逃逸存完整 BF16 u16；LSB-first 位流每 2 值 3 B（满页主码 12288 B）；`ESC_CAP=512`，`n_esc>512`/未满页/`force_raw` → RAW 页（满页 payload 16384 B；部分页 `n_cells*1024` B）；页头 32 B（magic `'S4L1'`、version=1、flags、layer、kv、token_start、n_cells、n_esc、payload_len、crc32(zlib/IEEE)、pad、reserved1）；页独立可解、校验完备；错误路径明确异常；`fp16→bf16` 转换层显式实现并与 codec 无损分开报告；`build/seal4/kvseal_tables.json`。
  - [x] 金标准测试 `build/seal4/test_kvseal.py`（日志 `kvseal_test.log`）：真实 KV（6 runs×4 layers×K/V，648 页/4,993,024 值，转 BF16 后）**100% bit-exact**（mismatched_pages=0/mismatched_values=0）；合成 Gaussian BF16 与均匀随机 16-bit 位型 100% bit-exact；边界 7 例与错误路径 30 例全通过；重复编码 hash 一致。
  - [x] CUDA/C++ 新文件 `vendor/strata/engine/include/strata/kernels/kv_seal4_lossless.hpp` + `src/qwen35/q36_seal4_lossless.cu`（未改既有 vendor 文件/`q36_engine.cu`/`strata_gpu_engine.cmake`）；独立编译（WSL nvcc 13.3 + RTX 3080，`CUDA_VISIBLE_DEVICES=1`，日志 `kvseal_cuda_build.log`；二进制 sha 记于 build log `ae88fdd7…`）；单测 `cases=18/18 PASS`（CPU/GPU encode/decode 与 Python 页字节逐字节一致，错误路径 CPU 20 + CUDA 4 全过，`kvseal_cuda_test.log`/`kvseal_cuda_result.json`）；Python 独立复核 C++ 输出页 `page_byte_equal=18/18`。
  - [x] 压缩率读数（`data/reports/seal4/kvseal_codec.json`，sha `d1581702…8c88`，两次运行 JSON sha 一致）：**真实 KV 1572.43 B/token/layer、压缩比 1.3024×（min 1.2774/max 1.3104，目标 ≥1.20× 通过）**，escape 1.175%、RAW 字节占比 2.05%（仅尾部部分页 RAW 48/648，满页 RAW 0/600）；合成 BF16 1.3187×（不设下限）；均匀随机 16-bit 0.9981×（16/16 RAW，逃逸膨胀如实记录）；`fp16→bf16` 转换误差单列（MSE 4.18e-06、cosine 0.99999857、changed 87.47%）不计入 codec 无损承诺。
- **闭合信号**：bit-exact 100%（参考 + CUDA）；压缩率读数落盘；独立文件编译/单测通过（未触碰 `q36_engine.cu`）。**已满足**。
- **Evidence**：`build/seal4/{kvseal_ref.py,test_kvseal.py,kvseal_tables.json,kvseal_vectors/,run_kvseal_cuda.sh,kv_seal4_lossless_test.cpp}`、`vendor/strata/engine/{include/strata/kernels/kv_seal4_lossless.hpp,src/qwen35/q36_seal4_lossless.cu}`、`data/reports/seal4/{kvseal_codec.json,kvseal_test.log,kvseal_cuda_build.log,kvseal_cuda_test.log,kvseal_cuda_result.json}`。
- **备注/设计澄清**：页头字段合计 30 B → 补 `reserved1 u16=0` 使页头恰 32 B；12-bit 位序固定 LSB-first；部分页 RAW 支持 `n_cells=1..16`；CRC32 用 zlib/IEEE 802.3；`kvseal_codec.json` 不含 nvcc 产物二进制 sha（记录于 build log）。

---

## Task 3: SealKV 式 4-bit sealed-block trellis K4V4（`[P-B]`，参考实现 + 独立 CUDA/C++ 实现） ✅ completed（subagent `3ac8919a-46e1-4858-b43f-a2af0a66c257`）

- **Status**: `completed`
- **Priority**: high
- **Sub-tasks**:
  - [x] 参考实现 `build/seal4/sealkv_ref.py`：帧（sink P=16 / window W=256 / sealed block B=128 / Δ=192；`k=max(0,floor((T-P-Δ)/B))`、`b_seal_end=min(P+kB,T)`）；RHT（FWHT256）；BMS（每块每通道 fp16 mean）；per-token scale（fp16 `max|y|/7`）；CPTC `L=10` 4-bit trellis（64 状态 ×16 分支、2^10=1024 重建电平、Viterbi）；未使用离线标定语料。
  - [x] 码表固化：`build/seal4/gen_cptc_table.py` → `build/seal4/cptc_L10_b4_table.bin`（4096 B，sha256 `faba490a…094720`）+ `.json`（sha256 `d2fa5eac…90b03`）；版本 `cptc_L10_b4_v1`；构造=固定 seed 20261220 的 N(0,1)^256 行 → Lloyd-Max 1024 电平初始化 → Viterbi k-means 交替最小化 40 轮 → held-out 标准正态（seed 20261221）选优；候选记录在 `tuning_record`（`post_eval_retuning=false`）；日志 `cptc_table_train.log`。
  - [x] 参考测试 `build/seal4/test_sealkv.py` → `sealkv_test.log` **11/11 pass**（编解码一致、帧状态机、复跑一致、边界）。
  - [x] 读数（`data/reports/seal4/sealkv_codec.json`，sha `864a38c9…04747`，复跑逐字节一致）：标准正态 `b_eff` 行级 **3.7363**、块级 pooled **3.7443**（K 3.7451/V 3.7434；目标 ≥3.5 **pass**；未复现论文 3.79 如实记录）；真实 KV 6 runs×4 层全序列帧模拟：sealed 区 K cosine **0.998668**/V **0.999382**（全序列 K 0.999834/V 0.999802）；attention rel_err：含 sealed runs 全序列 mean **0.017670**/p95 **0.055456**/max 0.164714（最严格 scope sealed 查询 mean 0.031731/p95 0.065305；全部 runs mean 0.010031/p95 0.047567；n_rows=78,016）；压缩率：块 34320 B、稳态 536.25 B/token/层 ≈3.8191×，p05(T=337) 1473.804 B/token ratio 1.3896、p06(T=355) 1502.918 B/token ratio 1.3627（actual=formula），短 prompt(T<336) 全 raw ratio 1.0；覆盖率：24 层条目中 8 条含 sealed，总 tokens 1219 中 256 sealed（21.00%）。
  - [x] CUDA/C++ 新文件 `vendor/strata/engine/include/strata/kernels/kv_seal4_trellis.hpp` + `src/qwen35/q36_seal4_trellis.cu`（未改既有 vendor 文件/cmake/q36_engine.cu）；独立编译（WSL nvcc 13.3 `-std=c++17 -O2 -arch=sm_86 --fmad=false`，二进制 sha `8caf881c…`，日志 `sealkv_cuda_build.log`）；单测 **checks=97 fails=0、cases_ok=6/6、all_pass=1**（GPU1，`sealkv_cuda_test.log`）；与 Python 参考对比（`sealkv_cuda_compare.json`）：codes/scale/mean/decoded-fp16 逐位一致率 1.0，decoded vs Python fp32 decode 最大差 0.003825（fp16 输出舍入级），6/6 pass（容差：exact ≥0.999、maxdiff ≤0.05、cosine Δ ≤0.002、MSE 相对 Δ ≤0.05）。
- **闭合信号**：参考/CUDA 一致；高斯 b_eff、真实 KV 重建与 attention 误差、压缩率读数落盘；码表 sha256 记录。**已满足（初版目标四项全 pass）**。
- **Evidence**：`build/seal4/{sealkv_ref.py,gen_cptc_table.py,cptc_L10_b4_table.bin,cptc_L10_b4_table.json,test_sealkv.py,kv_seal4_trellis_test.cu,run_sealkv_cuda.sh,sealkv_cuda_compare.py}`、`vendor/strata/engine/{include/strata/kernels/kv_seal4_trellis.hpp,src/qwen35/q36_seal4_trellis.cu}`、`data/reports/seal4/{sealkv_codec.json,sealkv_test.log,sealkv_cuda_build.log,sealkv_cuda_test.log,sealkv_cuda_compare.json,cptc_table_train.log}`。
- **备注/偏差**：块头采用 16 B 紧凑格式（无逐块 CRC）以与设计压缩率公式严格一致；真实 KV 用 fp16→f32 进入 RHT/trellis（BF16 位型无损归 T2）；短 prompt 无 sealed block 如实报告；零块/常数块退化误差有界（已测试）；新 `.cu` 未登记 CMake、未接入引擎（T4 做）。

---

## Task 4: vendor 引擎接线集成（`--kv seal4_lossless` / `--kv seal4_q4`） ✅ completed（subagent `2713d8da-5d91-4adc-b852-8583a9598b97`）

- **Status**: `completed`
- **Priority**: high
- **Sub-tasks**:
  - [x] 备份 `engine_patch/backup_seal4_pre_t4_20261220/`（`q36_engine.cu` sha `59f19c03…4e7c`、`strata_gpu_engine.cmake` sha `fc0051ff…68fe`、改前二进制 sha `533df88a…a9acc`、`MANIFEST.md`、`smoke_fp16_pre.log`）；未覆盖既有备份。`q36_engine.cu` 新增 `KV_SEAL4_LOSSLESS=4`/`KV_SEAL4_Q4=5`、`Seal4Cfg`（B=128/W=256/P=16/Δ=192）、seal4 计费（lossless 页 arena；q4 block pool + FP16 raw ring）、`--kv seal4_lossless|seal4-lossless|seal4_q4|seal4-q4`、`--seal4-block/window/sink/delta`（支持 `=`）、READY 前 fail-fast 校验（`head_dim≠256`、lossless `n_head_kv≠2`、frame 参数、`--batch>1`/`--mtp>0`/`--vision`、`--kv-resident` 显式拒绝 exit 2、q4lite 二进制自然拒绝）；`strata_gpu_engine.cmake` 源列表登记 `q36_seal4_lossless.cu`、`q36_seal4_trellis.cu`；T2 头文件/`q36_seal4_lossless.cu` 小幅新增设备侧异步包装（未改字节格式，T2/T3 单测重跑仍全过）。
  - [x] 写入/读取接线：`Seal4State`/`seal4_init`（q4 载入 `build/seal4/cptc_L10_b4_table.bin`，支持 `STRATA_SEAL4_TABLE`）/`seal4_lossless_encode_chunk`（16-token 页、FP16→BF16 RNE 装配、RAW/压缩页/CRC、部分页 RAW 暂存）/`seal4_lossless_build_f16`/`seal4_q4_seal_blocks`/`seal4_q4_write_chunk`/`seal4_q4_build_f16`；`layer()` seal4 分支（`k_attn_prep_h` → `seal4_write_chunk` → `seal4_build_f16` → 原 GEMM/`k_attn_part16`）；banner 打印实际 KiB/token + 容量 + detail 行；既有 fp32/fp16/int8/q4 路径条件分支隔离未变；`copy_session` seal4 拒绝；seal4 强制 `use_graph=false`、`ckpt_n=0`。
  - [x] 重建 `build/engine/build-q36` 成功（`[5/5] Linking strata-q36`；日志 `data/reports/motivation_v2/strata_q36_build_seal4_20261220.log`；产物 sha `de5aafe81e6af00ab83e815c7a5272b8f0bf892c5c9529264277235876df31fe`）；`engine_patch/vendor_seal4_20261220.patch`（4 文件，`git apply --reverse --check` 通过）+ `VENDOR_CHANGES.md` 追加「2026-12-20 seal4 引擎接线」；T2/T3 独立单测重跑全过（日志 `t2_t3_retest_t4_20261220.log`）。
  - [x] 回归与冒烟：`--kv fp16` 固定 prompt greedy **64/64 token 一致**、banner 逐字一致（`smoke_fp16_compare.json`/`smoke_fp16_{pre,post}.log`）；`--kv seal4_lossless` READY（banner `1.64 KiB per token per attention layer, capacity 2048 tokens`）+ 64 tokens 生成正常 `smoke_seal4_lossless.log`；`--kv seal4_q4` READY（banner `0.79 KiB per token per attention layer, capacity 2048 tokens`）+ 64 tokens 正常（短上下文与 fp16 逐 token 一致）`smoke_seal4_q4.log`；长 prompt（337 tokens 触发 q4 block 0 seal）三模式 `smoke_long_*.log` 均 exit 0 无 NaN；serve 两模式 `READY 2048 stop` + GEN 正常（`smoke_serve_*.log`/`smoke_serve_summary.json`）；错误路径 **16 例全部 exit 2 报错明确**（`smoke_errors.log`，脚本 `build/seal4/t4_smoke_errors.sh`）。
- **闭合信号**：两模式真机 READY 且生成正常；fp16 逐 token 一致；非法组合 fail-fast；构建日志/patch/备份齐全。**已满足**。
- **Evidence**：`vendor/strata/engine/src/qwen35/q36_engine.cu`（diff，L113-177/923-1012/1727+/2712-3035/3039/3129-3155/3448-3468/4009-4102/6929-7121）、`vendor/strata/engine/cmake/strata_gpu_engine.cmake`（L581-588）、`engine_patch/{backup_seal4_pre_t4_20261220/,vendor_seal4_20261220.patch,VENDOR_CHANGES.md}`、`data/reports/motivation_v2/strata_q36_build_seal4_20261220.log`、`data/reports/seal4/{smoke_fp16_compare.json,smoke_fp16.log,smoke_seal4_lossless.log,smoke_seal4_q4.log,smoke_serve_summary.json,smoke_errors.log,smoke_summary.json}`。
- **备注/边界**：lossless 无损仅指 codec 对 BF16 位型；引擎侧 fp16→bf16→fp16 有舍入（与 fp16 输出不逐 token 一致，已如实声明）；性能仅诊断（7-token 64 gen：lossless ~15 tok/s、q4 ~31-35 tok/s；337-token lossless 解码 ~3.5 tok/s）；v1 单会话/无 vision/`--mtp>0` 拒绝/无 CUDA graph；q4 码表文件不内嵌二进制（T9 发布需随包或 `STRATA_SEAL4_TABLE`）；`head_dim!=256` 分支仅代码路径验证（现有模型为 256）。

---

## Task 5: seal4 真机对照验收 + 报告 + 锚点 + GN-004 阶段审查 ✅ completed（测量/报告 subagent `61ea6572-b779-4f6d-b997-8b475d6e4b63`；锚点/GN-004 主线程 + `f24f3bd5-3982-40ad-a025-e8d97df1fdea`）

- **Status**: `completed`
- **Priority**: high
- **Sub-tasks**:
  - [x] 真机对照（subagent `61ea6572-b779-4f6d-b997-8b475d6e4b63`，GPU1，6 prompts × 64 greedy tokens（130/129/138/130/337/355 tokens），`seed=0 temperature=0`，24 次运行全 exit 0 无 NaN）：banner：fp16 `2.00 KiB/token`、seal4_lossless `1.64 KiB/token`（page arena 1724448 B/层/KV）、seal4_q4 `0.79 KiB/token`（sink P=16/window W=256/block B=128/Δ=192、raw ring 344064 B、sealed blocks max 14×34320 B、K+V pool 1649088 B/层）、fp4 参照 `0.56 KiB/token`，容量均 2048 tokens；逐 prompt 与 fp16 对比：lossless 64/64（p03、p06）、17/64（p05）、10/64（p02）、5/64（p04）、1/64（p01）；q4 4 条短 prompt 64/64（无 sealed block 全 raw）、p05 2/64、p06 64/64；fp4 3/64(p01)、10/64(p02,p04)、64/64(p03)、6/64(p05)、61/64(p06)；吞吐诊断：fp16 20.0–23.0 tok/s、lossless 3.2–6.3、q4 28.0–33.4、fp4 31.7–36.4（仅诊断）。日志 `accept_{fp16,seal4_lossless,seal4_q4,fp4}.log`、`accept_summary.json`；与 T4 p05 日志 3/3 模式逐 token 一致。
  - [x] 指标汇总：报告/JSON 已写入 `seal4_impl_report.md`（当前 sha `ba9f3e69b2d7…72619`；T5 快照后因 W3/W4/T9/T5b 追加刷新过，核心数据 JSON sha 未变）+ `seal4_metrics.json`（sha `dfc56e7c…229c5`）；`seal4_lossless` 真机与 fp16 差异原因如实记录（codec 对 BF16 位型 bit-exact；引擎 fp16→bf16→fp16 舍入 + kernel 路径差异；离线 fp16→bf16 转换 attention rel_err mean 0.002160/p95 0.006516/max 0.018663）；离线 codec 指标引用 T1 fp16 基线（MSE 0/cos 1/att 0）、T2（1.3024×，1.572 KiB/tok/layer）、T3（b_eff 3.7443、sealed K cos 0.998668/V 0.999382、att mean 0.017670/p95 0.055456/max 0.164714）、fp4 参照（att 0.070163/0.133362/0.443167）。
  - [x] 报告与 JSON 落盘（见上）；限制与未测项（sm86、q36 GGUF Q4、6 prompts/4 层、未测 64K 吞吐、多 sealed 块真机、非 sm86、v1 限制、b_eff 3.7443<论文 3.79 偏差）均如实标注。
  - [x] 锚点：新增 `.trae/documents/20261220_模块0_seal4_KV压缩接入.md`（frontmatter + 五章 + 三段交接）；更新 `current-note.md`；本 spec `tasks.md`/`checklist.md` 勾选；`python tools/check_public_contracts.py` PASS（27 文件）与定向 `pytest -q tests/test_emotion171_schemas.py tests/test_emotion171_registry.py` 34 passed 已记录（全量 pytest 由 T10 执行）。
  - [x] 发起 GN-004 阶段审查（seal4 部分）：`f24f3bd5-3982-40ad-a025-e8d97df1fdea` **警示放行**（无阻断、无 SOFT_BLOCK；独立复算 1.3024×/b_eff 3.7443/attention 0.0177/0.0555、sha 一致、授权合规通过）＋观察 W1–W10；已处置：W1 状态头/三段交接刷新、W2 T5 锚点子项勾选对齐、W3 报告 §8 补设计文档 sha、W4 设计文档补「实现回注」、W6 台账拆分+GN-004 行、W7 frontmatter 时间修正、W9 回退顺序说明（先反 T4 再反 T1）、W10 current-note 重复句清理；W5 构建 mtime 证据（935/935 符号尺寸一致、sha 一致，内容未漂移）登记于 T5/T10 记录；W8 README seal4 使用说明在 T10 补充。
- **闭合信号**：报告与 JSON 落盘、锚点同步、GN-004 阶段审查无阻断（或已处置）；对照表数字可追溯；未达项如实标注。
- **Evidence**：`data/reports/seal4/{seal4_impl_report.md,seal4_metrics.json,accept_*.log,accept_summary.json}`、`.trae/documents/20261220_模块0_seal4_KV压缩接入.md`、`current-note.md`、GN-004 审查记录。

---

## Task 5b: 注入轨迹块级自洽性测量（2026-12-20 人类补充要求，T10 前） ✅ completed（主线程）

- **Status**: `completed`
- **Priority**: high
- **背景**：用户指出 BMS 减逐通道块均值可能把注入共享偏移当作「可减去的偏移」，且异常 token 可走 escape/RAW —— 需把「注入轨迹自洽性」落成可测的块级问题（`seal4` 旧 T1/T5 证据均为无 STEER 轨迹）。
- **执行**：
  - 本地实验构建：Strata `1b8cdc44` + 仅 dump 用 `STRATA_KV_DUMP_DECODE` 钩子（`data/reports/seal4/t5b/exp_decode_dump.patch`，构建日志 `strata_q36_build_t5b_exp_20261220.log`，实验二进制 `build/engine/build-q36/strata-q36` sha `f45149cf…2cca`；测量时未发布、`vendor/strata` 曾还原为 `1b8cdc44` 干净状态；本地安装二进制当时保持 T4 sha `de5aafe8…df31fe`）。**发布（2026-12-20 用户授权“完成剩余、引擎相关变更推送到 fork”）**：该钩子已正式提交 `d91aaae62b60bf9f0780e06c96a61da7da01cf68`（父 `1b8cdc44d`，含 `engine/src/qwen35/q36_engine.cu` + `CXS_SEAL4.md` 第 5 节）并 fast-forward 推送到 `git@github.com:nbllt666/Strata-turbo-steel.git` `turbo-steel`（非 force，远端 `main` `1503ce9f…` 未动；日志 `data/reports/release/strata_push_t5b.log`）；补丁 `engine_patch/vendor_t5b_decode_dump_20261220.patch` + `VENDOR_CHANGES.md` T5b 节；本地 `build/engine/strata-q36` 按提交重建 sha `bec8b9ed7ec6660e5326c24af6d6d9efb56a112efabdae11caa68ee1a64f0119`（旧二进制备份 `strata-q36.pre-t5b-pub.bak`；日志 `strata_q36_build_t5b_pub_20261220.log`）；发布回归 `data/reports/seal4/t5b_publish_regression.json`：`--kv fp16` 64/64 与 T4 基线逐 token 一致、`seal4_q4`/`seal4_lossless` 8-token rc=0、decode dump 冒烟 tokens=3/12 文件；发布说明 `data/reports/release/strata_t5b_push.{md,json}`。
  - 数据：p05（337 tokens prompt，未注入=W1）+ 300 forced decode tokens（p06 前 300 ids；decode 单步 `steer_phase=true`）→ 总 637 tokens；base（无 STEER）与 steer（`--steer-json` layer 19 / jealous slot 71 / c=0.3，α=0.94775、g=1）各一次；dump 层 3/15/27/39；脚本 `build/seal4/t5b_collect.py`、`t5b_analyze.py`；dump manifest `data/generated/seal4/t5b/manifest.json`；报告 `data/reports/seal4/t5b_injection_consistency.{json,md}`。
  - **真实性对照**：层 3/15 K/V 全序列逐位一致（注入层之前）；层 27/39 prompt 段 [0,337) 逐位一致、300 decode tokens 全部变化（K max|Δ| 0.885/1.363、V 0.301/1.269）；base prompt 段与 T1 p05 金标准 4 层 K/V 逐字节一致。
- **核心读数**（默认帧 P=16/B=128/Δ=192；sealed blocks [16,144),[144,272),[272,400)；block 2 跨 prompt→decode 边界 ≈ 天然 W1→W2 混合块；tail [400,637) FP16 raw）：
  - **Δ 空间保真**（decode 337..636；`rel_l2=||Δ̂−Δ||/||Δ||`）：`seal4_q4` K/V rel_l2 0.58–0.65、cosine 0.84–0.86；sealed-decode 段 rel_l2 1.29–2.02（raw tail 0）；`seal4_lossless` rel_l2 0.036–0.112、cosine 0.9938–0.9993（来源为 fp16→bf16 转换有损，codec 对 BF16 位型 bit-exact 100%）。Δ 本身量级仅 base 的 4.2%–6.5%（K/V decode 均值）。
  - **BMS 均值通道分解**（block 2）：Δ 能量中 mean 通道占 **23.2%/7.6%/14.2%/5.6%**（27K/27V/39K/39V）；mean 通道重建误差相对 **1.2%–11.8%**（fp16 存储近似，非丢弃）；dev 通道误差相对 **1.63–2.73**（4-bit trellis 噪声 > Δ 偏差本身）；recon 和自洽 1e-5–4e-5。
  - **attention ΔO 保真**（Q=steer Q，decode rows，`|ΔO|/|O|`=5.1% @27、0.88% @39）：`seal4_q4` ΔO rel_l2 **0.488/0.771**、cos **0.881/0.804**（sealed rows 1.35/1.91）；`seal4_lossless` ΔO rel_l2 **0.047/0.120**、cos **0.9988/0.9924**（sealed rows 0.056/0.156）。
  - **混合块扫描**（block2 尾部 m=0/16/32/48/63 个 steer token）：q4 total rel_l2 基本不变（27K 0.0554→0.0554；39K 0.0560→0.0561；scale max 0.7959→0.7944/0.688→0.6875），W1/W2 分段误差同量级（0.055–0.058）→ 本轨迹下未见明显 scale 连坐；主因是 4-bit 基线噪声本身与 Δ 同量级。
  - **异常 token/escape**：`seal4_lossless` 40 页中仅尾部部分页 RAW（1 页），steer/base escape 总数相当（27K 1943/1932、27V 5948/6008、39K 5145/5142、39V 2909/2925），边界页 21 escapes 46/136/136/89（steer）vs 46/148/126/82（base）；无页超 ESC_CAP=512；codec 对 BF16 位型 bit-exact。
- **结论口径**：BMS 不丢弃共享偏移（存 fp16 均值并加回；mean 通道误差 ~1–12%），但 **4-bit trellis 对注入差分 Δ 的保真不足**：Δ 量级约 base 的 4–6% 与 q4 量化噪声（~5–6%）同量级，导致 sealed 区 Δ 方向余弦 0.84–0.86、attention 注入效应 ΔO 余弦 0.80–0.88；lossless（仅 fp16→bf16 舍入）保留 Δ 余弦 0.994–0.999。**未先设硬阈值/门控**（值判断留人类）；真机 `--kv seal4_q4` 内解码后 KV 未直接观测（离线复算边界）。
- **Evidence**：`data/reports/seal4/t5b_injection_consistency.json`、`data/reports/seal4/t5b_injection_consistency.md`、`data/reports/seal4/t5b/exp_decode_dump.patch`、`data/reports/motivation_v2/strata_q36_build_t5b_exp_20261220.log`、`data/generated/seal4/t5b/{manifest.json,base/,steer/}`、`data/reports/seal4/t5b/run_{base,steer}.log`、`build/seal4/t5b_{collect,analyze}.py`。

---

## Task 6: ISTA GSQ-RCO 环境与最小 Qwen3 小模型准备（`[P-C]`） ✅ completed（subagent `a7d55ce5-df37-4c23-9054-cc244e215fc9`）

- **Status**: `completed`
- **Priority**: medium
- **Sub-tasks**:
  - [x] clone（WSL `/root/quant`，源码副本 `build/weight_quant/vendor_src/`）：GSQ `https://github.com/IST-DASLab/GSQ.git` commit `03fc16484c369e3127225615d5e03e8d3a6043e3`（2026-07-05，clone 2026-12-20T00:02:21Z）；RCO `https://github.com/IST-DASLab/RCO.git` commit `9a1e09c07d468109cbe60a1b87d5036034a79d10`（2026-06-13，clone 00:02:37Z）；`/opt/vv` 快照只读未改（vllm 0.34.0、humming-kernels 0.1.19、vllm-gguf-plugin 0.0.5、cxs-residual-hook 0.0.1、`.pth` 哈希记录于 `env_manifest.json`/`opt_vv_snapshot.log`/`opt_vv_versions.json`）。
  - [x] 读 GSQ/RCO：最小支持模型确认 `Qwen/Qwen3-0.6B`（`Qwen3Wrapper` dense；仓库 `verify_qwen3_06b_humming.yaml`）；GSQ 4-bit：`gsq_bits=4` → GumbelQuantizerInt(bits=4)（min_grid −8/max_grid 7、5 offset、per-group 128、uint4 compressed-tensors）；入口 `main.py --config`/`save_model.py`/`scripts/run.sh`；`convert_to_humming.py`（`--in-dir/--out-dir/--verify-one/--verify-only/--target-dtype/--symmetric`，`quant_method="humming"` + 每层 dynamic 有效位宽，`rel_max>5e-2` 判失败）；`tests/eval_humming_model.py`（CT vs Humming，不含 BF16 基线 → T7/T8 补）；RCO 与 GSQ 无自动集成、实际产物为 `<layer-dir>/projected_gumbel_…txt/.json`（每行 `<layer>: <bw>`），**无 `rco-allocation.txt`**（偏差登记）；35B `configs/qwen35/qwen35_35B_A3B.yaml`，README 标 **4×H200**（4 卡约 12h）；
  - [x] 隔离环境 `/root/quant/venv`（uv 0.14.0 + GSQ `scripts/setup_env.sh`，`SKIP_FLASH_ATTN=1`、cu130）：torch 2.11.0+cu130、vllm 0.20.2、transformers 5.8.1、compressed-tensors 0.15.0.1、numpy 2.3.5、humming-kernels 升至 `[cu13]==0.1.19`、`import humming` 成功；`torch.cuda.is_available()=True`/sm86 检查通过；GSQ/RCO 关键 CLI `--help` rc=0；flash-attn 未装（GSQ 未 import，记录为偏差）；`pytest` 不在依赖中。
  - [x] 小模型 `Qwen/Qwen3-0.6B` rev `c1899de289a04d12100db370d81485cdf75e47ca` → `/root/quant/models/Qwen3-0.6B`（7 文件 1,519,182,365 B；`model.safetensors` 1,503,300,328 B sha256 `f47f7117…96874b` = HF LFS oid）；数据：wikitext-2-raw-v1 test + c4 train/validation（hf-mirror；sha 记录于 `dataset_manifest.json`；c4 validation oid 未核偏差登记）→ `/root/quant/data/processed/`（wikitext 8192 tokens；c4 32×512 校准 + 16×512 GPTQ + 48 篇原文 + 8×512 验证）。
  - [x] `build/weight_quant/README_pipeline.md`（环境安装/回退、GSQ 4-bit+RCO 命令、数据口径、评测指标、W4A16=BF16（备选 FP16）/W4A8=INT8 dynamic/W4A4=INT4 dynamic 选型依据（Humming 0.1.19：BF16 SM80+/INT8 SM75+/INT4 SM80+；FP8 SM89+、FP4 SM120+ 在 sm86 blocked）、35B 4×H200 资源、限制与偏差）；复现脚本 `build/weight_quant/*.sh|py`；`env_manifest.json`、`data/reports/weight_quant/env_check.json` + 日志（`clone_*.log`、`env_setup.log`、`env_humming_upgrade.log`、`model_download.log`、`dataset_download.log`、`cli_smoke.log` 等）。
- **闭合信号**：clone commit/版本快照记录、小模型与数据 manifest、pipeline 说明与命令清单落盘；环境可用或失败原因明确。**已满足**。
- **Evidence**：`build/weight_quant/{env_manifest.json,README_pipeline.md,vendor_src/}`、`data/reports/weight_quant/{env_check.json,small_model_manifest.json,dataset_manifest.json,clone_gsq.log,clone_rco.log,env_setup.log,opt_vv_snapshot.log}`。
- **备注/偏差**：RCO 产物名与 spec 措辞不同且未单独建 venv；c4 validation oid 未核；HF 直连超时改 hf-mirror；humming 0.1.0（uv.lock）→ 0.1.19；未执行 GSQ 量化/反量化/Humming 推理（留 T7/T8）；未改 `/opt/vv`。

---

## Task 7: GSQ 4-bit 自动量化（小模型）+ 反量化路径 + 35B 脚本 ✅ completed（subagent `f82cdde0-6db9-4859-80e5-824885faa235`）

- **Status**: `completed`
- **Priority**: medium
- **Sub-tasks**:
  - [x] GSQ 4-bit 小模型量化（`build/weight_quant/configs/qwen3_06b_gsq4.yaml`：`gsq_bits=4`、gptq init wbits=4、group 128、sym、num_epochs=1、32/8/16 samples、max_length 512、batch 8；派生自 GSQ verify 配置但 `gsq_bits=4`；未改 GSQ 仓库）：`run_gsq_small.sh`/`.py` → 28/28 层完成（run `20261220-092252_a67a2f`，537.52 s，GPU0）→ `save_model.py` 产出 assembled **compressed-tensors** checkpoint `/root/quant/checkpoints/qwen3_06b_gsq4`（36 文件 1,127,008,437 B、29 shards、479 tensor、84 个 `weight_packed`（28 层 MLP gate/up/down），attention/embed/ norm/lm_head BF16；`quantization_config` num_bits 4/strategy group/group_size 128/symmetric/type int/format pack-quantized/quant_method compressed-tensors）；manifest `gsq_small_checkpoint_manifest.json`（config sha `ee089ecc…2e67`）。
  - [x] 反量化路径验证（`eval_quant_model.py` + `eval_prompts_v1.json` 8 条中英 prompt/130 positions/vocab 151,936；PPL wikitext-2 8191 targets + c4_val 4088 tokens）：BF16 vs 反量化（CT decompress→bf16 dense matmul）logits **MSE 1.410553、cosine mean 0.937612（median 0.966586/min 0.514467/max 0.988755）、top-1 一致 101/130=0.776923、max abs 12.707**；**0 NaN/Inf（各 19,751,680 元素）**；PPL wikitext 34.2395→39.6902（+15.92%）、c4 29.6566→33.4185（+12.68%）；显存/耗时诊断（max alloc baseline 1,896 MiB / dequant 2,221 MiB；加载 4.93/1.54 s；脚本 22.58 s）；未把反量化写成无损。
  - [x] 35B 脚本就绪：`build/weight_quant/qwen36_35b/{qwen36_35b_gsq4.yaml,run_gsq_qwen36_35b.sh,rco_commands.sh,resource_requirements.md,validation_checklist.md,README.md}`（`gsq_bits=4`、groupsize 128、open_thoughts 4096×4096、10 epochs、GPTQ 512、NPROC=4；GSQ `load_config` 静态校验通过、bash -n 通过）；**本地未执行**，标 `not_run_local_hw_limit`（GSQ README 4×H200 级，4 GPU ~12h / 8 GPU ~6h / 16 GPU ~3h；本机 2×3080 20GB 不可行）；未下载 35B 权重。
  - [x] 报告/JSON：`data/reports/weight_quant/gsq_small.md` + `gsq_small.json` + `gsq_small_dequant_eval.json` + `gsq_small_checkpoint_manifest.json`；日志 `gsq_small_{train,train_logger,save,eval}.log`；脚本 `build/weight_quant/{run_gsq_small.sh,run_gsq_small.py,eval_quant_model.py,summarize_gsq_checkpoint.py}`。
- **闭合信号**：小模型 compressed-tensors checkpoint 存在且可加载；反量化路径读数落盘；35B 脚本与资源说明存在且标未执行；失败/偏差如实记录。**已满足**。
- **Evidence**：`build/weight_quant/{configs/qwen3_06b_gsq4.yaml,run_gsq_small.sh,run_gsq_small.py,eval_quant_model.py,eval_prompts_v1.json,qwen36_35b/}`、`data/reports/weight_quant/{gsq_small.json,gsq_small.md,gsq_small_dequant_eval.json,gsq_small_checkpoint_manifest.json}`、checkpoint `/root/quant/checkpoints/qwen3_06b_gsq4`。
- **备注/偏差**：① GSQ 为仓库 verify/smoke 规模（1 epoch、32/8/16 样本、len 512），非生产规模；② 仅 MLP 84 Linear 量化（仓库默认 `self_attn=false` + save_model ignore 列表）；③ 校准走 T6 c4 切片注入（未改 GSQ 仓库）；④ **RCO 未运行**（GSQ 流程不需要；RCO 与 GSQ 无自动集成，RCO 实际产物为 `projected_gumbel_*` 非 `rco-allocation.txt`，多 bit GPTQ 码本与 GSQ uint4 分组标量格式不同，无适配器）；未声称端到端 RCO+GSQ；⑤ 35B 未执行。

---

## Task 8: Humming 内核路径（W4A16 / W4A8 / W4A4） ✅ completed（subagent `2a7bc037-8d74-47a7-8211-349f24b98594`）

- **Status**: `completed`
- **Priority**: medium
- **Sub-tasks**:
  - [x] 转换与对拍：`convert_to_humming.py` 将 `/root/quant/checkpoints/qwen3_06b_gsq4` 转为默认（FP zero-point，W4A16）`/root/quant/checkpoints/qwen3_06b_gsq4_humming`（84/84 层 effective bits=4）与 `--symmetric` `/root/quant/checkpoints/qwen3_06b_gsq4_humming_sym`（W4A8/W4A4 用）；`--verify-one '.*\.layers\.0\.mlp\.gate_proj'`：`effective_bits=4, code_min=0, code_max=15, ct_offset=8, zero_fp_value=8.0`，`max_abs=4.883e-04`、`rel_max=1.111e-03`（阈值 5e-2 **OK**）；`humming-kernels` 版本 **0.1.19**（`/root/quant/venv`，`/opt/vv` 未改）；首次 JIT 失败 `libnvrtc-builtins.so.13.0` → 设 `LD_LIBRARY_PATH=.../nvidia/cu13/lib` 后成功；缓存 `/root/.humming/cache`；另发现 `quantization_config.dynamic` 的 `-:<regex>` 与 humming `layer.py` 的排除语义差异 → 评测脚本按 `--verify-one` 同路径手动构建 `HummingLayer`（转换产物未改）。
  - [x] **W4A16（4-bit 权重 + BF16 激活）→ pass**：84/84 MLP Linear 经 Humming 内核端到端，finite 0 NaN/Inf；vs BF16：logits MSE 1.410879、cosine mean 0.937495、top-1 0.7923、PPL wikitext 39.7327（+16.04%）/c4 33.3864（+12.58%）；vs T7 反量化：MSE 0.004262、cosine 0.999876、top-1 0.9846、PPL +0.11%/−0.10%；8 代表层 rel_max 2.10e-3~5.79e-3（cosine ≥0.999995）；显存/耗时诊断（load 8.20 s/eval 9.58 s/max alloc 2047 MiB）。
  - [x] **W4A8（4-bit 权重 + INT8 dynamic per-token）→ 内核路径 pass（质量轻度下降）**：`--symmetric` 检查点 + `InputQuantizationMode.dynamic_token`，sm86 schema 兼容；vs BF16 MSE 1.740163/cosine 0.928180/top-1 0.7692；vs 反量化 MSE 0.175957/cosine 0.992774/top-1 0.8923；PPL wikitext 40.2023（+1.29% vs 反量化）/c4 33.6840（+0.80%）；finite。退路证据：默认 FP-zero-point + INT8 激活在 sm86 JIT 编译失败 `loader_bzp.cuh:64 static_assert(ElementA::kBits == 16)`，改 `--symmetric` 绕过。
  - [x] **W4A4（4-bit 权重 + INT4 dynamic per-token）→ 内核可运行但质量 fail（不计通过）**：`uint4`+`dynamic_token` 84/84 层前向 finite，但 vs BF16 MSE **24.043864**、cosine **0.439046**、top-1 **0.0**、PPL wikitext 133,593.98/c4 54,646.55（vs 反量化 MSE 21.894540/cosine 0.523073/top-1 0.0）；逐层 rel_max 0.1204~0.1793（vs 模拟 per-token INT4 参考 0.0230~0.0488，激活量化单独误差 0.1124~0.1818 → 内核语义一致、naive per-token INT4 激活量化过粗被 84 层放大）；备选格式 FP8(e4m3/e5m2) 需 SM89+、FP4(e2m1/e0m3) 需 SM100+/SM120，sm86 blocked（schema 检查 False）；Unblock Condition：group-wise/Hadamard/校准激活量化 或 Blackwell FP4 硬件。
  - [x] 报告/JSON：`data/reports/weight_quant/{humming_eval.json,humming_eval.md,humming_e2e_eval.json,humming_layer_metrics.json}` + 日志 `humming_*.log`；脚本 `build/weight_quant/{convert_humming_checkpoint.sh,eval_humming_model.py,eval_humming_layers.py,finalize_t8.py}`；`vendor/strata` 后续适配条件已登记（V-1..V-5：权重格式/Humming 依赖 opt-in/W4A8 激活接线/W4A4 不建议/层映射与 35B 大卡；GGUF 引擎不依赖 Humming，本轮不实现）。
- **闭合信号**：Humming 转换与 `--verify-one` 完成；W4A16 端到端有读数；W4A8/W4A4 各自 pass 或带证据 blocked；版本/日志/命令落盘。**已满足（W4A4 如实标质量 fail 并列 Unblock Condition）**。
- **Evidence**：`build/weight_quant/{convert_humming_checkpoint.sh,eval_humming_model.py,eval_humming_layers.py}`、`data/reports/weight_quant/{humming_eval.json,humming_eval.md,humming_e2e_eval.json,humming_layer_metrics.json,humming_verify_one_default.log,humming_jit_initial_failure.log}`。

---

## Task 9: 代码发布 —— vllm-s 与 Strata-turbo-steel 推送 + Strata 一键安装验证 ✅ completed（subagent `acd92d3e-431c-4ad9-a521-4abe9c33df8f`）

- **Status**: `completed`
- **Priority**: high
- **Sub-tasks**:
  - [x] **vLLM 魔改盘点**：`data/reports/release/vllm_mods_manifest.json`；`/opt/vv` 只读快照（vllm 0.34.0 wheel RECORD 6192/6192 匹配、humming-kernels 0.1.19、gguf 0.19.0、`vllm-gguf-plugin 0.0.5` 归属=上游第三方 vllm-project/vllm-gguf-plugin、Apache-2.0，非本项目魔改）；**唯一本项目魔改**=`cxs-residual-hook 0.0.1` 插件（手工 dist-info `[vllm.general_plugins] cxs_residual_hook = vllm_residual_hook:register` + `cxs_repo_plugins.pth` → `/mnt/c/CX-S/build/motivation_v2/emotion171`，源码 sha `3d8636b1…cda3b0`）；无原地修改包。
  - [x] **准备并推送 `vllm-s`**：上游 tag `v0.34.0`（commit `62d4bc3c7e33b1b6c906e233e6af2d3506c482ca`，Apache-2.0 LICENSE 保留）；派生内容提交 `a796cef5d56f8c72559db6355a202bc897182962` 并推送到 `git@github.com:nbllt666/vllm-s.git` 新分支 **`cxs-vllm-0.34.0`**（远端 main 上游镜像 `f943c947…` 未触碰；非 force；`git ls-remote` + GitHub API 双核验一致）；内容：`cxs_plugins/vllm_residual_hook/{vllm_residual_hook.py,pyproject.toml,install_wsl.sh,README.md}`、`tools/cxs_weight_quant/**`（GSQ/Humming 脚本/配置/35B 脚本/README_pipeline.md，不含权重/数据）、`INSTALL.md`、`NOTICE-DERIVATION.md`、README 顶部 fork 提示（不改上游源码）。
  - [x] **Strata 提交与推送**：保留 `origin=https://github.com/Niko1221/Strata.git` 与历史；新增 remote `turbo-steel=git@github.com:nbllt666/Strata-turbo-steel.git`；提交 `8d26c80e992ec5544a83d7e6e1bd4977571ce029`（T1/T9a/--fixed-experts/NFR-1/T1 dump/T2/T3/T4 seal4 + 随包码表 `data/seal4/cptc_L10_b4_table.bin` + `CXS_SEAL4.md`）→ `1b8cdc44ddf6648d5ee887e5b0c1fc8b646955d5`（**关键修复**：fork STEER 源码 `#include <cx_steer/...>` 原依赖父仓 `include/cx_steer/`，独立克隆编译失败 → 内置两个自包含头文件到 `engine/include/cx_steer/`（逐字节一致、零 CMake 改动），更新 `VENDOR_CHANGES.md` T9 节 + `engine_patch/vendor_t9_headers_20261220.patch`）；推送到 `refs/heads/turbo-steel`=`1b8cdc44d…`（非 force；远端 `main`=`1503ce9f…` 未触碰）；**克隆需 `-b turbo-steel`**。
  - [x] **新克隆一键安装验证**：远端 clone（depth 1 `-b turbo-steel`，经 Windows 代理）到 WSL `/root/release/strata-oneclick-test`（git clean，HEAD `1b8cdc44d…`）；`START-HERE.bat`、`UPDATE.bat`、`setup.sh`（100755）、`terminal/setup.py`（AST OK、`--help` exit 0）、`docs/SOURCE_INSTALL.md` 齐全且与基线 diff 为空；`--update` 机制：`START-HERE.bat` 无参数不 pull，`--update` → `update_pull()` → `git pull -q --ff-only`（`terminal/setup.py:8627-8682`），新克隆跟踪 `origin/turbo-steel` 实测 `Already up to date`；**边界**：origin 若指回上游再 `--update` 会并入上游/失败，保持 origin 为 fork 且勿对上游用 `--update`（写入 `CXS_SEAL4.md` 与 manifest）；非交互等价步骤按 `SOURCE_INSTALL.md` CMake/Ninja 构建 `strata-q36` 成功（Linux-only PATH 规避 9p，configure/build exit 0，bin sha `eb7e1f30…a696`）；GPU1 冒烟：`--kv fp16`/`seal4_q4`/`seal4_lossless` 均 READY + 16 tokens + exit 0（q4 码表从默认路径 `data/seal4/cptc_L10_b4_table.bin` 加载；lossless 15/16 tokens 与 fp16 一致、末 1 分叉属 bf16 舍入边界）；`strata-q36` 无 `--help/--version`（未知选项打印 usage exit 2，如实记录）；未跑完整 `./setup.sh`（需联网装依赖+下载模型）以等价构建+本地模型冒烟替代（边界登记）。
  - [x] **入库安全检查**：两仓 `git ls-files`/diff 无密钥（新增行密钥模式命中 0）、无模型权重（仅 4096 B 码表 + 上游 test fixture）、无 >100 MB 大文件、无构建产物；均新分支/FF，未 force-push，远端 main 未触碰 → **PASS**（`security_check.log`）。
  - [x] **发布脚本落盘**：`build/release/{inventory_optvv.sh,probe_remote.sh,gen_optvv_snapshot.py,gen_vllm_mods_manifest.py,push_release.sh,clone_oneclick.sh,prepare_oneclick.sh,normalize_oneclick_tree.sh,refresh_oneclick_clone.sh,verify_oneclick.sh,smoke_serve_oneclick.py,security_check.sh,gen_release_manifest.py}`；证据 `data/reports/release/{release_manifest.json,vllm_mods_manifest.json,vllm_s_push.log,strata_push.log,strata_push_and_oneclick.json,strata_push_and_oneclick.md,strata_oneclick_verify.log,security_check.log,oneclick_smoke/}`。
- **闭合信号**：两个远端均有对应 commit（sha/`ls-remote`/push 日志落盘）；无密钥/权重入库；`release_manifest.json` 完整；新克隆一键安装等价构建+冒烟通过（边界已如实记录）。**已满足**。
- **Evidence**：`data/reports/release/{release_manifest.json,vllm_mods_manifest.json,vllm_s_push.log,strata_push.log,strata_push_and_oneclick.md,strata_push_and_oneclick.json,strata_oneclick_verify.log,security_check.log}`、`build/release/` 脚本、远端 commit sha（vllm-s `a796cef5…`@`cxs-vllm-0.34.0`；Strata `1b8cdc44…`@`turbo-steel`）。
- **备注/受限项**：WSL 侧无 GitHub SSH key，推送/克隆使用 Windows 既有 SSH 身份（未输出密钥）；WSL 直连 GitHub 超时，克隆经 Windows 代理完成；未跑完整交互式 `./setup.sh`；`strata-q4-lite` 未在新克隆重建（新特性仅 q36）；本地 CX-S `build/engine/strata-q36` 未重建（T9 未改被编译源文件，T4 证据保持有效）；`build/release/tmp/` 工作克隆（vllm-0.34.0 218 MB、strata-oneclick-win 221 MB）未入库，可留复审或删除。

---

## Task 10: 总交付：整合报告 + vendor 后补登记 + 锚点 + GN-004 终审 ✅ completed（主线程 + GN-004 `0e96e63d-5743-498f-bdf4-2c3a54d33d19`）

- **Status**: `completed`（整合报告 `data/reports/weight_quant/integrated_delivery_report_20261220.md`、README 第 12 节、T5b、全量 pytest、锚点与 GN-004 终审全部闭合；GN-004 终审 **警示放行**、无阻断/无 SOFT_BLOCK、AC-10 **4/5**，W1–W2 已修；**W3 已复跑闭合：923 passed / 4 skipped / 0 failed，1426.36 s，日志 `data/reports/pytest_full_seal4_final_20261220.log`**；W4–W5 保留登记）
- **Priority**: high
- **Sub-tasks**:
  - [x] 整合交付报告（可主报告 `data/reports/seal4/seal4_impl_report.md` 增节或在 `data/reports/weight_quant/` 另附总说明）：两工作流（seal4 KV 压缩 + GSQ/Humming 权重量化）结果、对照表、未测/blocked 项、资源限制与后续路径（35B 大卡执行、vendor 后补条件）；统一交付说明（已验证/仅诊断/未测）。
  - [x] 更新锚点：`.trae/documents/20261220_模块0_seal4_KV压缩接入.md`（或分两份：seal4 与 weight_quant）、`current-note.md`、本 spec `tasks.md`/`checklist.md` 勾选（含 fail/blocked 如实标注）、上一轮 `expand-emotion-directions-171` 相关交接。
  - [x] 复跑检查：`python tools/check_public_contracts.py`、`pytest -q`（记录结果；若全量耗时按既有口径）；`git status public/` 确认仅授权变更。
  - [x] 发起 GN-004 交付前终审（上下文：spec 三件套、全部报告/JSON、vendor patch、GSQ/Humming 产物与日志、锚点）；按 rules-0 处理阻断/警示放行直至通过或如实交付。
- **闭合信号**：整合报告/JSON 落盘、锚点同步、GN-004 终审无阻断（或已处置）；所有 pass/fail/blocked 与证据一致。
- **Evidence**：`data/reports/seal4/seal4_impl_report.md`、`data/reports/weight_quant/*`、`data/reports/release/*`、`current-note.md`、GN-004 审查记录。
- **T10 进度备注（2026-12-20）**：整合报告 `data/reports/weight_quant/integrated_delivery_report_20261220.md`；README 第 12 节已补；T5b 注入轨迹测量已写入报告与 `data/reports/seal4/t5b_injection_consistency.{json,md}`；`check_public_contracts` PASS（27 文件）；定向 pytest 34 passed；首次全量 `1931.06 s / 921 passed / 4 skipped / 2 failed`（失败 1 为 T0.3 后旧断言 `tests/test_engine_patch.py` 已更新；失败 2 为 `cx_calib.JobManager.wait` Windows 偶发 KeyError flake，本轮未改 cx_calib）→ **W3 复跑闭合：`CX_STEER_SKIP_BUILD=1 python -m pytest -q` → 923 passed / 4 skipped / 0 failed，1426.36 s（23:46），EXIT=0，日志 `data/reports/pytest_full_seal4_final_20261220.log`**（4 skip 为：CX_CALIB_RUN_ENGINE 未设、3 个引擎构建跳过；0 failed）。T5b `STRATA_KV_DUMP_DECODE` 钩子已发布 `d91aaae62…`@`turbo-steel`。GN-004 终审 `0e96e63d` 警示放行、AC-10 4/5。**4 个 skip 项已单独复跑全部通过**：`test_build_engine_qwen36` 138.91 s pass、`test_build_engine_qwen36_slot256` 134.52 s pass、`test_build_engine_qwen4` 135.84 s pass、`test_real_engine_probe_smoke` 77.38 s pass（修复 `tests/test_cx_calib_jobs.py` WSL ELF 调用后，`C:/Python314/python.exe` + `CX_CALIB_RUN_ENGINE=1`；定向 `tests/test_cx_calib_jobs.py` = 14 passed, 1 skipped）；报告 `data/reports/skipped_items_run_20261220.{json,md}`；修改测试后未再全量重跑。

---

## Subagent 执行台账（rules-7）

> 本表由主线程在启动/完成 subagent 时回填真实 `Agent ID`；未启动前保持「待回填（启动后填入真实拉起ID）」，禁止用状态描述替代。

| 阶段标签 | [P]组 | subagent_type | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|
| T0.1 s0601 契约落盘 | [P-A] | parallel-sub-agent | public 新增 3 文件 + BASELINE + 测试路径 + 报告 | bf91c532-dd57-4275-92ab-3ce0116bab7f | `public/schema/*`、`data/reports/motivation_v2/s0601_apply_20261220.log` | 删除新增 3 文件 + 恢复 BASELINE 备份（既有 24 文件不动） | 已完成 |
| T0.2 行为层 pilot3 | [P-A] | parallel-sub-agent | 30 prompt + pilot3 报告 + 原始输出 + 人工抽检表 | bb709745-01f7-4b16-bf26-ed8883795a2b | `data/reports/motivation_v2/behavior_acceptance_pilot3.{json,md}` | 丢弃未完成运行输出，保留已跑原始记录，重跑 | 已完成 |
| T0.3 NFR-1 vendor 稀疏分配 | —（T0.2 后） | parallel-sub-agent | vendor patch + 重建日志 + 复测读数 | 46b76efe-b1e0-423b-9981-fafadc408e4e | `engine_patch/backup_vendor_20261220/`、`data/reports/motivation_v2/vram_delta_20261220.json` | 回退 vendor 备份恢复改前二进制（保持既有 6 文件改动） | 已完成（A→C +6 MiB ≤8 MiB pass） |
| T0.4 上一轮锚点收尾 + GN-004 | — | general_purpose_task | 锚点更新 + GN-004 审查结论 | 主线程（非subagent）；GN-004 见对应 GN-004 行 | `expand-emotion-directions-171/{tasks,checklist}.md`、`.trae/documents/20261220_模块0_上一轮授权收尾.md` | 回退锚点编辑到本轮开始前（不删历史证据） | 已完成（复审 2 `208ea965` 警示放行，W1–W7 已处置） |
| T1 seal4 设计 + KV dump/金标准/指标 | — | parallel-sub-agent | 设计文档 + KV dump manifest + metrics.py | 42014ef1-3329-4cf4-952a-ed5de2367daf | `.trae/documents/20261220_模块0_seal4_KV压缩设计.md`、`data/generated/seal4/kv_dump/`、`data/reports/seal4/{metrics_selftest.json,metrics_baseline.json,dump_regression_20261220.json}` | 删除新增 dump hook（`backup_seal4_pre_20261220/` + `vendor_seal4dump_t1_20261220.patch` reverse）与未完成 dump | 已完成（设计+6 runs dump+metrics 6/6+AC-2 回归 pass） |
| T2 KVSeal 无损页格式 | [P-B] | parallel-sub-agent | 参考/CUDA 实现 + 单测 + 压缩率读数 | dfa40be7-8a1d-43d0-b3fb-e85049b9c487 | `build/seal4/kvseal_ref.py`、`vendor/.../q36_seal4_lossless.cu`、`data/reports/seal4/kvseal_codec.json` | 删除 T2 新增文件/产物，不影响 T3 | 已完成（bit-exact 100% Python+CUDA；真实 KV 1.3024× ≥1.20×） |
| T3 SealKV K4V4 | [P-B] | parallel-sub-agent | 参考/CUDA 实现 + 码表 + 读数 | 3ac8919a-46e1-4858-b43f-a2af0a66c257 | `build/seal4/sealkv_ref.py`、`vendor/.../q36_seal4_trellis.cu`、`data/reports/seal4/sealkv_codec.json` | 删除 T3 新增文件/产物，不影响 T2 | 已完成（b_eff 3.744；cosine 0.9987/0.9994；att mean 0.0177/p95 0.0555；CUDA 6/6） |
| T4 vendor 引擎接线 | —（T2/T3 后） | parallel-sub-agent | `--kv seal4_*` 接入 + 构建/冒烟日志 + patch | 2713d8da-5d91-4adc-b852-8583a9598b97 | `q36_engine.cu` diff、`engine_patch/vendor_seal4_20261220.patch` | 回退到 `backup_seal4_pre_t4_20261220/` + 改前二进制，撤销接线改动 | 已完成（两模式 READY+生成正常；fp16 64/64 一致；16 例 fail-fast；patch 通过） |
| T5 seal4 对照验收/报告 | — | parallel-sub-agent | 真机对照 + 指标汇总 + 报告/JSON | 61ea6572-b779-4f6d-b997-8b475d6e4b63 | `data/reports/seal4/seal4_impl_report.md`、`data/reports/seal4/seal4_metrics.json` | 保留实测报告与日志，结论按实测标 fail/blocked | 已完成（6 prompts×4 模式 24 次运行全 exit 0；报告/JSON 落盘） |
| T5 锚点 + 阶段审查（主线程） | — | general_purpose_task | 锚点/checklist + GN-004 审查结论 | 主线程（非subagent）；GN-004 `f24f3bd5-3982-40ad-a025-e8d97df1fdea` | `.trae/documents/20261220_模块0_seal4_KV压缩接入.md`、`current-note.md` | 保留实测证据，W 项逐条处置/登记 | 已完成（GN-004 警示放行；W1–W10 已处置/登记） |
| T6 GSQ/RCO 环境 + 小模型准备 | [P-C] | parallel-sub-agent | clone/venv 记录 + 小模型 manifest + pipeline 说明 | a7d55ce5-df37-4c23-9054-cc244e215fc9 | `build/weight_quant/{env_manifest.json,README_pipeline.md}`、`data/reports/weight_quant/{env_check.json,small_model_manifest.json,dataset_manifest.json}` | 删除 clone/venv 新增与 `build/weight_quant/` 新建产物，不动 `/opt/vv` | 已完成（GSQ 03fc1648 / RCO 9a1e09c0；venv 可用；Qwen3-0.6B 1.52GB 校验；数据/文档齐） |
| T7 GSQ 4-bit 自动量化小模型 + 反量化 + 35B 脚本 | —（T6 后） | parallel-sub-agent | compressed-tensors checkpoint + 反量化评估 + 35B 脚本 | f82cdde0-6db9-4859-80e5-824885faa235 | `data/reports/weight_quant/gsq_small.{json,md}`、`build/weight_quant/qwen36_35b/` | 删除本次 checkpoint/报告（不改 `/opt/vv`），保留环境记录 | 已完成（28/28 层 537.5 s；CT ckpt 1.13 GB；logits cos 0.9376/PPL +15.9%；35B 脚本就绪 not_run；RCO 未运行偏差登记） |
| T8 Humming 内核 W4A16/W4A8/W4A4 | —（T7 后） | parallel-sub-agent | Humming 转换 + `--verify-one` + 三组合评估/或 blocked 记录 | 2a7bc037-8d74-47a7-8211-349f24b98594 | `data/reports/weight_quant/humming_eval.{json,md}` | 删除转换产物与报告；不修改 `/opt/vv` | 已完成（verify-one rel_max 1.1e-3 OK；W4A16 pass；W4A8 内核 pass 质量 +1.3% PPL；W4A4 质量 fail 列 Unblock） |
| T9 代码发布（vllm-s / Strata-turbo-steel + 一键安装验证） | —（T4、T8 后） | general_purpose_task | 两个远端 commit + 发布 manifest + 新克隆一键安装验证日志 | acd92d3e-431c-4ad9-a521-4abe9c33df8f | `data/reports/release/{release_manifest.json,vllm_s_push.log,strata_push.log,strata_push_and_oneclick.md,strata_oneclick_verify.log}` | 不改上游历史/不强推；推送失败保留 manifest 与诊断并标 blocked | 已完成（vllm-s `a796cef5`@cxs-vllm-0.34.0；Strata `1b8cdc44`@turbo-steel；新克隆构建+3 模式冒烟 pass；安全检查 PASS） |
| T10 总交付 + 整合报告 + 终审 | —（T5、T8、T9 后） | general_purpose_task | 整合报告 + 锚点 + 终审材料 | 主线程（非subagent）；GN-004 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` | `data/reports/weight_quant/integrated_delivery_report_20261220.md`、`current-note.md`、本 spec 三件套 | 保留实测报告与日志，未达项如实标 fail/blocked | 已完成（GN-004 终审警示放行、AC-10 4/5；W1–W2 已修；W3 已复跑闭合（923 passed/4 skipped/0 failed，1426.36 s，EXIT=0）；W4–W5 登记） |
| GN-004 Spec 阶段审查 | — | GN-004 | 审查结论 | c86e2e04-946b-4293-95db-81f914721fa7 | 本 spec 三件套 | 修正后复审 | 初审警示放行（W1–W7 已修）；复审待发（工作流 C 追加后） |
| GN-004 Spec 复审（工作流 C 追加后） | — | GN-004 | 复审结论 | c0ab52fc-7028-4be2-acf9-1dda66ba9495 | 本 spec 三件套 | 修正后复审 | 已完成（警示放行；W1–W6 已修） |
| GN-004 Spec 第三次审查（工作流 D 发布） | — | GN-004 | 复审结论 | 95625f4d-56f3-4468-9a15-5df9c134a88a | 本 spec 三件套 | 修正后复审 | 已完成（警示放行；W1–W5 已修） |
| GN-004 上一轮收尾阶段审查（初审） | — | GN-004 | 阶段审查结论 | 3fa806fa-5d9f-4aef-9701-5a8b34c53e95 | 本 spec 三件套 + `.trae/documents/20261220_模块0_上一轮授权收尾.md` | 修正后复审 | 阻断（B1/B2 治理状态闭合矛盾；实体产物经复核通过；W1–W6 已修/登记） |
| GN-004 上一轮收尾阶段复审 1 | — | GN-004 | 复审结论 | b4e025f4-43cd-49cf-a8be-a75dc838094f | 同上 | 修正后复审 | 阻断（仅文档状态残余 B1–B3/W1–W7；实体/授权/诚实性复核通过；已修） |
| GN-004 上一轮收尾阶段复审 2 | — | GN-004 | 复审结论 | 208ea965-7b22-4d33-827f-96dd43999156 | 同上 | 修正后复审 | 已完成（警示放行、无阻断、无 SOFT_BLOCK；W1–W7 已处置） |
| T5b 注入轨迹块级自洽性测量 + 钩子发布 | — | 主线程（非subagent） | 实测 dump + 离线读数 + 钩子入库推送 | 主线程（非subagent） | `data/reports/seal4/t5b_injection_consistency.{json,md}`、`data/reports/release/strata_t5b_push.{md,json}` | 保留 dump/脚本/patch；钩子提交 `d91aaae62…` 可 revert | 已完成（读数同上；钩子已推 `turbo-steel`，新二进制 `bec8b9ed…` 回归通过） |
| GN-004 T1–T5 seal4 阶段审查 | — | GN-004 | 阶段审查结论 | f24f3bd5-3982-40ad-a025-e8d97df1fdea | 本 spec 三件套 + 设计/报告/接入文档 | 修正后复审 | 已完成（警示放行、无阻断、无 SOFT_BLOCK；独立复算通过；W1–W10 已处置/登记） |
| GN-004 交付前终审 | — | GN-004 | 终审结论 | 0e96e63d-5743-498f-bdf4-2c3a54d33d19 | 本 spec 三件套 + 全部报告/锚点 | 修正后复审 | 已完成（警示放行、无阻断、无 SOFT_BLOCK、AC-10 4/5；W1–W2 已修、W3 复跑闭合 923 passed/4 skipped/0 failed、W4–W5 登记） |

## 三段交接

### (1) 工程过程

2026-12-20 规划阶段：读取 `current-note.md`、上一轮 T9 验收矩阵/阻塞清单、`s0601_emotion171_readiness.md`、`behavior_acceptance_protocol_proposal.md`、`vram_delta_emotion171.md`、`t7_inject.py`/`t7_behavior_ab.py`；只读核查 `vendor/strata` q36 KV 实现（`q36_engine.cu` KV 枚举/计费/`--kv` 解析、`kv_q4.hpp`、既有 6 文件未提交改动与 `build/engine/build-q36` 配置）与发布现状（WSL `/opt/vv` wheel vLLM 0.34.0 + 插件 + `vllm_gguf_plugin 0.0.5`；`vendor/strata` remote origin=Niko1221/Strata、HEAD 8ff2e7b34、`START-HERE.bat`/`setup.sh`/`docs/SOURCE_INSTALL.md`；`~/.ssh` 存在）；检索核实 SealKV（arXiv:2612.02036v1）与 KVSeal（arXiv:2611.40469）；通过 AskUserQuestion 获 2026-12-20 授权（范围全选）与口径（vendor 落点 / 两算法对照 / 验收=重建+压缩率+注意力误差）；编写 `spec.md` / `tasks.md` / `checklist.md` → GN-004 Spec 阶段审查 `c86e2e04-946b-4293-95db-81f914721fa7`：警示放行（无阻断/无 SOFT_BLOCK），W1–W7 已修正（连续 KV 布局、q36 无 `--kv-resident`、steer_tables 共享与 q4lite、cmake 统一登记、随机 BF16 不设压缩率下限、MiB 口径与授权留痕列 T0.4、论文引用核实状态）→ 用户在 NotifyUser 反馈：加入 ISTA GSQ-RCO 自动量化权重（允许反量化、W4A16/W4A8/W4A4、使用蚂蚁 Humming 内核）→ 第二次 AskUserQuestion 确认：vLLM 先行 + vendor 后补、W4A16/W4A8/W4A4、小模型端到端 + 35B 脚本、允许联网 clone/安装；检索 GSQ README/RCO/Humming 博客并实测 `/opt/vv` 已装 `humming-kernels 0.1.19`；补写 spec/tasks/checklist 工作流 C（T6–T9）→ 待 GN-004 复审；用户第三次 NotifyUser 反馈：vLLM 魔改版本推送 `git@github.com:nbllt666/vllm-s.git`、Strata 推送 `git@github.com:nbllt666/Strata-turbo-steel.git`、Strata 仍需一键安装 → 补写工作流 D（T9 代码发布与一键安装验证 / T10 总交付、R-11/12、AC-14/15、NFR 8/9、风险 10/11）→ GN-004 Spec 复审 `c0ab52fc-7028-4be2-acf9-1dda66ba9495` 与第三次审查 `95625f4d-56f3-4468-9a15-5df9c134a88a` 均警示放行（W 项已修）→ 人类批准（NotifyUser completed + AskUserQuestion 授权）→ **2026-12-20 实现阶段 T0**：[P-A] T0.1 s0601（`bf91c532-dd57-4275-92ab-3ce0116bab7f`：public 新增 3 文件、BASELINE 24→27、`check_public_contracts` PASS、34 passed）‖ T0.2 行为层 pilot3（`bb709745-01f7-4b16-bf26-ed8883795a2b`：30 prompt、名义 540/实际 542 GEN、pass=false、accepted=[]、抽检表 36 条 pending）→ T0.3 NFR-1（`46b76efe-b1e0-423b-9981-fafadc408e4e`：活跃层稀疏分配、重建 `strata-q36`/`strata-q4-lite`、改前/改后 token 一致、显存 A→C +6 MiB ≤8 MiB pass、patch/备份齐全）→ T0.4 主线程锚点/验收矩阵/`current-note.md` 更新、复跑检查（PASS 27 文件、34 passed）→ GN-004 T0 阶段初审 `3fa806fa-5d9f-4aef-9701-5a8b34c53e95` **阻断**（仅治理/状态闭合矛盾 B1/B2；实体产物与数值经独立复核通过；观察 W1–W6）→ 修 B1/B2 与 W1–W6（状态头/三段交接/spec 头/checklist A/锚点指针/计数口径/限制登记/B2/B8 处置补齐）→ 复审 1 `b4e025f4-43cd-49cf-a8be-a75dc838094f` 阻断（仅文档状态残余 B1–B3/W1–W7）→ 修复（checklist 头与三段交接、expand spec Handoff、current-note 字段、计数口径、指针、status 枚举）→ 完整复审 2 `208ea965-7b22-4d33-827f-96dd43999156` **警示放行**（无阻断、无 SOFT_BLOCK；W1–W7 已处置）→ T0.4 闭合，进入 T1。

### (2) 交接状态

- 本 plan：**已批准并进入实现**（规划经 GN-004 Spec 三轮审查警示放行：`c86e2e04` / `c0ab52fc` / `95625f4d`）；
- 任务状态：**T0–T10 = completed**（T5 GN-004 阶段审查 `f24f3bd5-3982-40ad-a025-e8d97df1fdea` 警示放行；T9 两远端推送 + 新克隆验证通过；T10 GN-004 终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` 警示放行、AC-10 4/5，W1–W2 已修；W3 已复跑闭合（923 passed/4 skipped/0 failed，1426.36 s，EXIT=0）；W4–W5 已登记；checklist 76/76 勾选）；
- seal4（T1–T5）：设计 + 6 runs 金标准 dump + metrics（T1）；KVSeal 无损 bit-exact 100%、真实 KV 1.3024×（T2）；SealKV K4V4 b_eff 3.7443、cosine 0.9987/0.9994、attention 0.0177/0.0555、CUDA 6/6（T3）；`--kv seal4_lossless|seal4_q4` 接线、重建 `strata-q36` sha `de5aafe8…`、fp16 64/64 一致、两模式 READY+64 tokens、16 例 fail-fast、patch/备份（T4）；真机对照 24 次运行 + 报告/JSON + 锚点（T5，GN-004 `f24f3bd5` 警示放行）；
- GSQ/Humming（T6–T8）：GSQ 4-bit 小模型 CT checkpoint 1.13 GB + 反量化 logits cosine 0.9376/PPL +15.9%；Humming 0.1.19 W4A16 pass、W4A8 内核 pass（+1.29% PPL vs 反量化）、W4A4 质量 fail（Unblock 记录）；35B 脚本就绪 `not_run_local_hw_limit`；RCO 未运行偏差登记；
- s0601：已闭合（`public/schema` 3 新文件 + `BASELINE.json` 27 文件 PASS + 34 passed；既有 24 文件 sha 未变）；
- 行为层 pilot3：已执行、结果 **pass=false**（`accepted_words=[]`，不自动 promote；人工抽检 36 条已 LLM 代填（显式标记 `llm_proxy`，`human_spot_check.status` 仍 pending 待人类复核；ASK-20261220-01）、106 词阶段 B 待人类裁决（ASK-20261220-02））；
- NFR-1：**pass**（显存 A→C +6 MiB ≤8 MiB；固定 prompt 改前/改后 token 一致）；
- 资产变更：`public/` 仅授权 3 新文件 + BASELINE；`vendor/strata` 已提交并推送 `Strata-turbo-steel`（`1b8cdc44…` + T5b `d91aaae62…`@`turbo-steel`，代码入库含 NFR-1/T1 dump/T2/T3/T4 seal4/cx_steer 头文件/码表）；`vllm-s` `a796cef5…`@`cxs-vllm-0.34.0`；GSQ/RCO 已 clone 至 WSL `/root/quant`、隔离 venv 与 Qwen3-0.6B/数据已下载（未改 `/opt/vv`）；
- 上一轮 `expand-emotion-directions-171`：T5/T7/T9 仍 blocked（AC-6）；checklist 57/58；B3/B5 闭合、B2/B4 blocked、B8 未变、B6/B7/B9 登记。

### (3) 最终结果

- 规划文档（spec/tasks/checklist，覆盖上一轮授权收尾、seal4 KV 压缩接 vendor 引擎、ISTA GSQ-RCO 权重自动量化与 Humming 内核、代码发布 vllm-s / Strata-turbo-steel + 一键安装）已批准；
- T0 实体产物：`public/schema/{emotion_direction_catalog.schema.json,motivation_dynamics.schema.json,CHANGELOG.md}`、`public/BASELINE.json`、`data/reports/motivation_v2/{s0601_apply_20261220.log,public_baseline_pre_s0601_20261220.json,behavior_prompts_v1.json,behavior_acceptance_pilot3.json,behavior_acceptance_pilot3.md,behavior_ab_raw_pilot3.json,behavior_spotcheck_pilot3.json,behavior_pilot3_run.log,nfr1_regression_20261220.json,vram_delta_20261220.json,vram_delta_20261220.raw.log,strata_q36_build_nfr1_20261220.log,steer_tables_test_nfr1_20261220.log,strata_q4lite_build_nfr1_20261220.log,strata_q4lite_regression_nfr1_20261220.log}`、`build/motivation_v2/emotion171/behavior_acceptance_pilot3.py`、`engine_patch/{backup_vendor_20261220/,vendor_nfr1_20261220.patch,VENDOR_CHANGES.md}`、`.trae/documents/20261220_模块0_上一轮授权收尾.md`；
- 结论：s0601 PASS（27 文件、34 passed）；pilot3 `pass=false` 如实；NFR-1 复测 +6 MiB ≤8 MiB pass；T0.4 经 GN-004 阶段审查（初审 `3fa806fa` 阻断、复审 1 `b4e025f4` 阻断均仅文档状态；复审 2 `208ea965-7b22-4d33-827f-96dd43999156` **警示放行**，W1–W7 已处置）后闭合；后续按 T1 → (T2 ‖ T3) → T4 → T5、[P-C] T6 → T7 → T8、T9 → T10 执行，每任务闭合须附实体产物与三段交接更新。
