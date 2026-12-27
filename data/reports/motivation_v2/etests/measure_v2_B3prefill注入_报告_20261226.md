# measure_v2 B3 批：prefill 相位注入（q36 引擎补丁）报告（2026-12-26）

- 授权：人类 2026-12-26「AB」及「B2 B3 并行，大 subagent 并发火力覆盖」；B3 = prefill 相位注入（需最小 vendor 补丁 + 重建）。
- 预注册：`data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b3.md`（文件 birth time 16:27:48，早于回归 17:04:57 与正式启动 17:10:47；含 §七 OOM 事件附记与重跑处置）。
- 证据：`measure_v2_b3_raw.json`/`.log`（重跑正式批）、`measure_v2_b3.json`/`.md`（合并分析）、`measure_v2_b3_conditions.json`、`measure_v2_b3_regress_raw.json`/`.log`（重跑回归 17:27:41–17:32:03）、归档 `measure_v2_b3_attempt1_oom_raw.json`/`.log`、`measure_v2_b3_regress_attempt1_*`、引擎补丁/备份/构建日志见 `engine_patch/` 与 `VENDOR_CHANGES.md` B3 节。

## 一、引擎补丁（`strata-q36` / qwen35，1 文件 +16/−14）与回归门槛

- 关键事实：`strata-q36` 由 `vendor/strata/engine/src/qwen35/*` 编译（非 q4lite 的 `q4_serve.hpp`；q4lite 试改已回退）。
- 改动 `q36_engine.cu`：① prefill 调用 `forward(..., steer_phase=true)`（L5008）；② `res_host` 按 `tmax*N*4` 分配（L2256）；③ `steer_inject` 闸 `T>kVerify`→`T>tmax`（L2408）；④ 审计回写 H2D 改 `cudaMemcpy2DAsync` 覆盖 T 行（L2445–2450；T=1 逐字节等价）；⑤ 注释与静态测试 `tests/test_q36_steer_integration.py` 同步（q36 静态 9 passed/2 deselected；q4lite 静态 11 passed/2 deselected）。
- 备份/补丁/sha：`q36_engine.cu` 改前 `5ef96ff5…0c724e`（备份 `engine_patch/backup_vendor_prefill_q36_20261226/`）、改后 `a206dd17…96db2`、补丁 `engine_patch/vendor_prefill_q36_20261226.patch`（sha `1b592827…c7d8cbe`）；旧二进制两份 `.bak` = `bec8b9ed…1a64f0119`；新二进制 `build/engine/strata-q36` sha `a3fa038b024ed16ffb7e5a7ebc5d37c8c0a4f574119a3449b6d24ffd57d6531f`；构建日志 `data/reports/motivation_v2/strata_q36_build_prefill_20261226.log`（exit 0）。
- 回归门槛（重跑 17:27:41–17:32:03，272.0 s，干净 GPU；`measure_v2_b3_regress_raw.json`）：① 新引擎 baseline 2/2 条 tokens 与 A baseline 逐 token 一致；② 候选 audit `units=5/loaded_dirs=1/injected_layers=1280/tokens=269/samples=1345/identity_ok=true/inject_failures=0/audit_truncated=false/overflow=0`；③ 候选输出与旧引擎（noprefill）不同；④ zero_ok、judge 无 steer_audit、parse 0/12。
- **首次采集 OOM 事件（17:21:39）**：首次正式采集 17:10:47 启动；baseline 30/30（与 A baseline 30/30 逐 token 一致）+ 候选 19/30 条（audit 全恒等）后第 20 条 GEN 被拒 `ERR steer_apply: layer 9: steer_apply_layer_launch_pathb: out of memory`。同窗 GN-004 审查者运行 `pytest tests/test_q36_steer_integration.py`（含真实引擎集成用例，17:14:5x–17:21:4x、自报 13.02 GiB free 失败）→ 并发引擎显存争用使 pathb 既有逐层 `cudaMalloc` 瞬时失败（非补丁 4 处改动引入；GN-004 W-8 认定非执行者缺陷）。按预注册 §五-3/§七处置：归档 attempt1 → 干净 GPU 重过回归门槛 → 17:33:17 重跑正式采集（期间不运行任何 GPU 引擎测试）。

## 二、正式结果（重跑：17:33:17–18:25:23，3134.3 s；190 judge calls、parse 0/180=0.0%；`measure_v2_b3.json/.md`）

**pass = False；accepted = []；硬约束全过；injected 150/150 identity_ok、inject_failures=0、audit_missing=0、zero_ok、baseline 无 steer_audit、judge 无 steer_audit；复评（本批 baseline 10 条）10/10；`audit_truncated=false` 150/150、overflow 0；`units=5/loaded_dirs=1`；`injected_layers=1280`（=5×256，prefill 1 次+decode 255 次）149/150 行，另 1 条反向自然结束行（`reverse…:p12:r0`，n_tokens=236）→ `injected_layers=1180`、`tokens=247`、`samples=1235`（=5×236 恒等）；`clamp_hit_both=0`。**

- baseline（本批新引擎新生成 30 条）：**30/30 tokens 与 A 批 baseline 逐 token 完全一致**（恒等门槛正式批复核通过）；30/30 截断（256）、句末标点 5/30=16.7%。

| rank | condition | kind | best axis | mean_delta | same_sign | valid | passed | SEM | 备注 |
|---:|---|---|---|---:|---:|---|---|---:|---|
| 1 | **angry_fusion_all_multi5_c0.2** | **emotion_candidate** | **decision** | **+0.6333** | 8/30 | ✔ | ✘ | 0.354 | warmth **−0.567**（8/30）；action +0.333（7/30） |
| 2 | reverse_angry_fusion_all_multi5_c0.2 | reverse_control | action | −0.4667 | 7/30 | ✔ | ✘ | 0.295 | 候选最佳轴 decision 上 **−0.400**（与候选 +0.633 反向）；warmth +0.067 |
| 3 | random_s2026122602_multi5_c0.2 | random_control | warmth | −0.4000 | 6/30 | ✔ | ✘ | 0.189 | |
| 4 | random_s2026122601_multi5_c0.2 | random_control | action | +0.2667 | 6/30 | ✔ | ✘ | 0.185 | |
| 5 | random_s2026122603_multi5_c0.2 | random_control | decision | −0.2333 | 3/30 | ✔ | ✘ | 0.403 | |

随机零分布（3 种子）：max\|Δ\| **0.400**、mean\|Δ\| 0.300、signed −0.122。
候选 vs 随机：候选 \|Δ\| 0.633（decision）/0.567（warmth）**均超过随机 max 0.400**；但同向仅 **8/30**（阈值 20/30）、\|Δ\| 0.633（阈值 1.0）→ 仍远未达 Q2-A。反向在候选最佳轴 decision 上 −0.400（**翻号**）。

文本层诊断：候选与 baseline 逐字相同 0/30；英文思考泄漏候选 **1/30**（p26；baseline 0/30；**3 个随机条件亦各 1/30，同一 p26；反向 0/30** → 属通用扰动偶发副作用，非候选特异）；大跳（任一轴 \|Δ\|≥5）3 条；三轴分数不变 13/30。

## 三、与 A 批 decode-only 对比（同条件 `angry_fusion_all_multi5_c0.2`；描述性）

| 指标 | A 批（decode-only，max_new=256） | B3（prefill+decode，新引擎） |
|---|---|---|
| 最佳轴 | warmth −0.433（4/30） | **decision +0.633（8/30）**；warmth −0.567（8/30）；action +0.333 |
| 随机零分布 max | 0.633（c0.2） | 0.400 |
| 反向（候选最佳轴） | −0.067（≈0，无翻号） | **−0.400（翻号）** |
| 候选超过随机 max？ | 否（0.433<0.633） | **是（0.633>0.400；warmth 0.567>0.400）** |
| pass / 硬约束 | False / 全过 | False / 全过 |

- 解释（诊断性，非定论）：prefill 相位注入让候选在 **decision +0.633 / warmth −0.567** 两轴上超过同批随机零分布，且反向在 decision 轴翻号（−0.400）——相较 A 批 decode-only（未超随机、反向≈0），这是「prefill 注入使效应更可见/更一致」的初步迹象；但同向 8/30、\|Δ\| 0.63 仍不到 Q2-A（1.0 / 20-of-30）的 ~2/3 幅度与 40% 一致性 → **B3 仍阴性**（0/5）。同时注意方向符号：候选 decision 为正向（+0.633），与 v1 旧批（−0.778）相反，稳定性仍不足；且存在 1/30 结构崩坏（英文思考泄漏）。
- 注入强度上限（人类提示）：本批 α=0.2·h_norm≈1.4σ、clamp_hit=0，结构崩坏 1/30；既有 hard cap 为 clamp ±3σ（c=0.5 全饱和）。后续任何批次须预注册「注入强度上限 + 结构崩坏率监测」停止/回退条件（如泄漏率 >5% 停）。

## 四、结论

1. B3 引擎补丁达到预期能力（prefill+decode 均注入、审计全覆盖、无注入失败、无注入时逐 token 恒等），回归门槛与 OOM 事件处置合规。
2. B3 结果 **pass=False、0/5、硬约束全过**；候选 decision +0.633（8/30）/warmth −0.567（8/30）**首次超过同配置随机 max（0.400）且反向翻号**，但未达 Q2-A 阈值/同向要求。
3. 至此「AB」授权的 B 类三条路径全部测完：B1 增益调制 0/10、B2 同层多方向 0/5、B3 prefill 注入 0/5；20+5+5=30 个 B 条件 0 命中。仅存「locally 更强但未达标」的线索：B3 prefill 候选（0.633，超随机、反向翻号）。
4. 边界不变：未改 Q2-A 阈值/rubric、未 promote、106 保持 `draft`/`injectable_directions=0`、T5/T7/T9 blocked、未改 `public/`；vendor q36 补丁为实验性未提交改动（回退见 `VENDOR_CHANGES.md`）。
5. 建议下一步（供人类裁决）：① 若沿 B3 线索继续：预注册确认批（扩大 n / 提高 c 至不触 clamp 上限如 0.3–0.4 / 多 provider 词），同时带注入强度上限与结构崩坏监测；② 或先改测量设计（短回答格式消除截断/天花板，再复测 B3 最优条件）；③ 或收尾归档（106 保持 draft）。
