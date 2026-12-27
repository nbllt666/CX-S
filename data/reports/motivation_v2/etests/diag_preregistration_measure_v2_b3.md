# 预注册方案：B3 批——prefill 相位注入（C 类注入路径；q36 引擎最小补丁）

- 预注册时间：2026-12-26 16:27:48（文件 birth time；原文写 16:30，见 §七 元数据更正；在 B3 批任何数据采集之前写定）。
- 人类授权：2026-12-26「AB」及后续裁决「B2 B3 并行，大 subagent 并发火力覆盖」——B3 = prefill 相位注入（需最小 vendor 补丁 + 重建）。
- 依据：`RULING-20261226-BASELINE-CONTROLS`；A/B1/B2 批结论（decode-only 注入下候选效应弱、稀疏；C4 假说：注入相位/状态分布不匹配）。
- 动机：历史所有行为批的注入仅发生在 **decode 相位**（`steer_phase=true` 只在生成 token 的 forward）；prompt 前向（prefill）不注入。本批让 prefill 与 decode 相位都注入同一候选方向（`angry_fusion_all_multi5_c0.2`，slot 230，layers 9/14/19/24/29，c=0.2），检验「注入相位不匹配」是否为限制因素。

## 一、引擎补丁（`strata-q36` / qwen35 路径；已备份+重建）

- 事实澄清：`build/engine/strata-q36` 由 `vendor/strata/engine/src/qwen35/*` 编译（`q36_main.cpp`/`q36_engine.cu`），**不是** q4lite 的 `q4_serve.hpp`；q4lite 上的一处试改已回退（留档 `engine_patch/vendor_prefill_q4lite_NOT_USED_20261226.patch`）。
- 改动（`vendor/strata/engine/src/qwen35/q36_engine.cu`，仅 1 文件，+16/−14）：
  1) `process()` prefill 块 L5008：`forward(T, pos, i + T == n ? 1 : 0, false, false, true)`（第 6 参数 `steer_phase=true`）；
  2) `steer_load()` L2256：`res_host` 按 `tmax * N * 4` 分配（原 `kVerify * N * 4`）；
  3) `steer_inject()` L2408：宽度闸门 `T > kVerify` → `T > tmax`（`--prefill 256` 下 prefill 块 ≤256 可注入）；
  4) `steer_inject()` L2445–2450：审计回写 H2D 由「仅第 0 行」改为 `cudaMemcpy2DAsync` 覆盖 `T` 行（T>1 审计不被抹零；T=1 逐字节等价）；
  5) 注释同步 + 静态测试 `tests/test_q36_steer_integration.py` 断言更新为新契约（decode+prefill 传 true、verify 不传；静态测试 9 passed/2 deselected；q4lite 静态 11 passed/2 deselected）。
- 备份与 sha：
  - 旧二进制 `build/engine/strata-q36.noprefill_20261226.bak` = `strata-q36.pre-prefill-20261226.bak` = `bec8b9ed7ec6660e5326c24af6d6d9efb56a112efabdae11caa68ee1a64f0119`（未动）。
  - 新二进制 `build/engine/strata-q36` sha = `a3fa038b024ed16ffb7e5a7ebc5d37c8c0a4f574119a3449b6d24ffd57d6531f`。
  - `q36_engine.cu` 改前 sha `5ef96ff5…0c724e`（备份 `engine_patch/backup_vendor_prefill_q36_20261226/q36_engine.cu`），改后 sha `a206dd17…96db2`；补丁 `engine_patch/vendor_prefill_q36_20261226.patch`（sha `1b592827…c7d8cbe`，7567 B，可前向 apply / reverse check 通过）。
  - 构建日志 `data/reports/motivation_v2/strata_q36_build_prefill_20261226.log`（exit 0，无新增 warning）。
- 已知影响面（诚实登记）：`--steer-json` 一次性路径在 `warmup()` 前绑定 steer，warmup/prefill 现在也会注入 → 会改变用它做的标定/对拍脚本数值（本轮 B3 走 `--serve`，serve 路径 warmup 时未绑定，**不受影响**）；`--mtp > 0` verify 窗口仍不注入（本轮 `--mtp 0`）；`--batch N` 多槽 decode 不注入（本轮单会话）；`RESUME` 复用前缀不重读不注入（本批 30 prompt 首 token 不同，start=0）；既有 `steer_apply.cu` pathb 审计回拷按整行宽自 `unit_base` 偏移在缓冲尾可能溢出 ≤`unit_base` 槽（既有问题，该次改动未引入、未改）。

## 二、采集前回归门槛（必须全过，否则 B3 不采集、记失败）

用新二进制 `./build/engine/strata-q36` 做 `--limit-prompts 2` 冒烟（`--tag measure_v2_b3_regress`，详见运行命令；仅诊断，不进正式统计）：
1. **无注入恒等**：新引擎 baseline 2 条（prompt p00/p01，max_new=256，贪婪）token 序列与 A 批 baseline 逐 token **完全一致**（tokens 列表相等）→ 补丁不改变未启用 steer 的输出。
2. **prefill 注入生效**：候选条件（`angry_fusion_all_multi5_c0.2`，slot 230）注入行的审计满足：`units=5`、`loaded_dirs=1`、`identity_ok=true`、`inject_failures=0`、`audit_truncated=false`（`--audit-max-tokens 1024`）、`injected_layers = 5×(1 + decode_forward 数)`（prompt 单 chunk 1 次 prefill forward 时 `injected_layers = 5×n_tokens`）、`samples = tokens×units`（`tokens=audit_rows=prompt_tokens + n_tokens − 1`）；若出现 `ERR steer_apply` 或这些字段不符 → 停止。
3. **prefill 注入改变了输出**：同 prompt 候选条件输出与旧引擎（noprefill）同条件输出**不相同**（且与 baseline 不同）→ 证明 prefill 注入进入前向。若与旧引擎完全一致 → 补丁未生效，停止并修正。
4. baseline 阶段无 steer_audit；zero steer 正常；judge 阶段无 steer_audit。

## 三、条件清单（5 条件 + 本批新 baseline）

- 条件：`measure_v2_b3_conditions.json`（= A 批 c0.2 子集，5 条件；方向表沿用 `steer_vectors_loadable_measure_v2.json`，sha `f912da677ba8d8b1`）：
  1. `angry_fusion_all_multi5_c0.2`（emotion_candidate，slot 230，layers 9/14/19/24/29，c=0.2）
  2. `reverse_angry_fusion_all_multi5_c0.2`（reverse_control，slot 240=−230）
  3. `random_s2026122601_multi5_c0.2`、4. `...2602...`、5. `...2603...`（random_control，slots 150/151/152；预注册种子不变 2026122601/02/03）
- baseline：本批用新引擎重新生成 30 prompt × R_base=1（贪婪 temp=0/seed=0）；**必须先通过 §二-1 恒等门槛**（30 条逐 token 与 A 批 baseline 一致；正式批运行结束后复核 30/30 一致）。
- 参数：`max_new=256`、`temperature=0`、`seed=0`、`R_inj=1`；裁判 chat 模板 `enable_thinking=False` × 同一 `P3.JUDGE_TEMPLATE`（rubric `ba-3axis-v1` 未改）、`judge_max_new=128`、`judge_shuffle_seed=20261220`、归零盲评、严格解析重试 1 次；`judge-repeat 10`（baseline 复评）；`--audit-max-tokens 1024`（覆盖 prompt+生成全程审计）；单引擎 gpu1；新二进制 `./build/engine/strata-q36`。
- 规模：baseline 30 + 5×30 = 180 注入/生成 GEN + 裁判 190（含复评 10 ≈ 200 calls）≈ 50 分钟。

## 四、分析口径（预先写定）

- 主判据：Q2-A（`|mean_delta|≥1.0` ∧ 同向 `≥20/30` ∧ 缺失≤5% ∧ 至少 1 轴）不变；`pass` 只认 emotion_candidate；随机/反向对照仅诊断、不计成功、不得 promote。
- 随机零分布（同配置 3 种子：c0.2 multi5）与反向对照同 A 批口径。
- 跨批描述性对比（不改判据）：A 批 decode-only 同条件（angry warmth −0.433 / 4-of-30；随机 max 0.633；反向 Δ≈0） vs B3 prefill+decode（本批）；若 prefill 注入带来更大/更一致位移，候选应超过同批随机 max 并向 Q2-A 阈值靠近。
- 硬约束：identity_ok 全 true、inject_failures=0、audit_missing=0、zero_ok、baseline 无 steer_audit、judge 无 steer_audit、parse failure <5%；额外核对 `injected_layers`/`tokens` 语义（prefill 行计入）与 `audit_truncated=false`。
- 质量诊断：n_tokens/截断率/句末标点率/配对 SEM；并复核 baseline 30 token 与 A 批 baseline 一致率（期望 30/30）。

## 五、分支与处置

1. 命中 Q2-A 且硬约束全过且超随机 max：仅候选信号 → 不 promote、不扩 106；另行预注册确认批。
2. 未命中：如实登记（prefill 路径阴性）；不改阈值；B2/B3 均阴性后记录对 C4 的判读。
3. 回归门槛不过/引擎异常：停止采集，登记原因；修复需重新过门槛并在本预注册追加附记（不得事后修改参数）。

## 六、产物与边界

- 运行：`measure_v2_behavior.py --conditions data/reports/motivation_v2/etests/measure_v2_b3_conditions.json --tag measure_v2_b3 --engine-bin ./build/engine/strata-q36 --audit-max-tokens 1024 --max-new 256 --judge-max-new 128 --judge-mode chat --judge-template pilot3 --r-base 1 --judge-repeat 10 --prereg data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b3.md --gpu 1` → `measure_v2_b3_raw.json` / `measure_v2_b3.log`。
- 回归：`--limit-prompts 2 --tag measure_v2_b3_regress --judge-max-new 64 --judge-repeat 0`（仅诊断）。
- 分析：`analyze_measure_v2.py --tag measure_v2_b3 --raw measure_v2_b3_raw.json`（本批自带 baseline，r_base=1）。
- 边界：不改 `public/`、catalog/registration/calibration、既有表/106；不 promote；106 保持 `draft`/`injectable_directions=0`；T5/T7/T9 仍 blocked；不扩 106；不改 Q2-A 阈值/rubric；`--mtp 0` 固定。

## 七、附记：首次采集 OOM 事件登记与干净 GPU 重跑（2026-12-26 17:27 写定）

- **事件**：首次正式采集 17:10:47 启动；baseline 30/30 完成（与 A 批 baseline **30/30 逐 token 一致**，恒等门槛在正式批复核通过）；候选条件 `angry_fusion_all_multi5_c0.2` 完成 19/30 条（19 条审计均 `units=5/loaded_dirs=1/injected_layers=1280/tokens=267–272/samples=tokens×5/identity_ok=true/inject_failures=0/audit_truncated=false`）；**17:21:39 第 20 条 GEN 被拒**：`ERR steer_apply: layer 9: steer_apply_layer_launch_pathb: out of memory`（`status=error`，无 judge 阶段）。归档：`measure_v2_b3_attempt1_oom_raw.json` / `.log`（不复用、不进统计）。
- **原因核查（既有证据）**：同一时间窗（约 17:14:5x–17:21:4x）GN-004 审查者运行了 `pytest tests/test_q36_steer_integration.py`（含真实引擎集成用例；其引擎启动因显存/专家槽分配失败 exit 1、日志报 13.02 GiB free，耗时 407.69 s 结束于约 17:21:4x）→ **并发引擎显存争用**使 pathb launcher 每次调用的逐层 `cudaMalloc`（既有实现；`dir_bytes = (max_slot+1)·dir_stride·4`，按本次表 slot 230 计算约 1.9 MB/次；非本次 4 处改动引入）瞬时失败。支持证据：①同二进制 2-prompt 回归门槛 17:04:57–17:09:50 在干净 GPU 上全过；②正式批 baseline 30/30 恒等；③失败前 19 条注入 audit 全 `identity_ok=true`/`inject_failures=0`；④事件时间与审查者 pytest 运行窗重合。保留不确定性：无法 100% 排除其它显存压力来源。
- **处置（按 §五-3）**：①本附记登记事件；②在**干净 GPU**（两卡无引擎/无其他测试）重过回归门槛（`measure_v2_b3_regress` 重跑，attempt1 归档为 `measure_v2_b3_regress_attempt1_*`）；③参数/条件/口径不变，重跑正式批（同名 tag `measure_v2_b3` 重新生成 raw/log；attempt1 归档不复用）；④重跑期间**不运行任何会启动引擎/占用 GPU 的测试**（GN-004 只做只读静态审查）；⑤若重跑再次 OOM：停止并转内存/泄漏排查（检查 pathb 逐层 cudaMalloc/free 与 GPU 剩余显存），不再盲目重试。
- **元数据更正**：本预注册文件创建时间 16:27:48（原文写"16:30 写定"）；"预注册先于采集"证据 = birth time 16:27:48 < 回归 17:04:57 < 正式启动 17:10:47。
