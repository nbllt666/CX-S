# 总交付报告：seal4 KV 压缩 + ISTA GSQ-RCO/Humming 权重量化 + 代码发布 + 上一轮授权收尾（2026-12-20）

> spec：`.trae/specs/execute-seal4-kv-compression/`（change-id: `execute-seal4-kv-compression`）；授权：2026-12-20 AskUserQuestion + NotifyUser 三次补充（见 `spec.md`「人类授权与口径确认」）。
> 本报告为 T10 总交付的整合总说明；分项详情见以下子报告与 JSON（所有数字可追溯至落盘文件 sha256）：
> - `data/reports/seal4/seal4_impl_report.md` + `seal4_metrics.json`（seal4 实现与对照）
> - `data/reports/seal4/{kvseal_codec.json,sealkv_codec.json,metrics_selftest.json,metrics_baseline.json,dump_regression_20261220.json,accept_summary.json}`
> - `data/reports/weight_quant/{gsq_small.md,gsq_small.json,gsq_small_dequant_eval.json,humming_eval.md,humming_eval.json,env_check.json,small_model_manifest.json,dataset_manifest.json}`
> - `data/reports/release/{release_manifest.json,vllm_mods_manifest.json,vllm_s_push.log,strata_push.log,strata_push_and_oneclick.md,strata_oneclick_verify.log,security_check.log}`
> - 变更留痕：`.trae/documents/20261220_模块0_上一轮授权收尾.md`、`20261220_模块0_seal4_KV压缩设计.md`、`20261220_模块0_seal4_KV压缩接入.md`、`20261220_模块0_GSQ-Humming权重量化.md`

## (1) 工程过程

按 spec 依赖顺序执行（2026-12-20）：

1. **T0 上一轮授权收尾**：[P-A] T0.1 s0601（`bf91c532`：public 新增 3 文件 + BASELINE 27 文件 PASS + 34 passed）‖ T0.2 行为层 pilot3（`bb709745`：30 prompt、名义 540/实际 542 GEN、`pass=false`/`accepted_words=[]`、抽检表 36 条 `pending`）→ T0.3 NFR-1（`46b76efe`：方向表活跃层稀疏分配，显存 A→C **+6 MiB ≤8 MiB pass**，`--kv fp16` 改前/改后 token 一致）→ T0.4 锚点/验收矩阵/`current-note` 更新；GN-004 T0 阶段审查：初审 `3fa806fa` 阻断、复审 1 `b4e025f4` 阻断（均仅文档状态一致性）→ 修复 → 复审 2 `208ea965` **警示放行**（W1–W7 已处置）。
2. **T1 seal4 设计 + 金标准 + 指标**（`42014ef1`）：设计文档 + `STRATA_KV_DUMP_DIR` opt-in dump（AC-2 64 tokens 一致、banner 不变、默认零文件）+ 6 runs 真实 KV dump（层 3/15/27/39）+ golden + `build/seal4/metrics.py`（自测 6/6、复跑一致、fp16/q4 基线）。
3. **[P-B] T2 KVSeal 无损页格式**（`dfa40be7`）：`kvseal_ref.py` + CUDA `kv_seal4_lossless.*`；真实 KV（BF16 位型）648 页/4,993,024 值 **100% bit-exact**；CUDA 18/18 与 Python 页字节逐字节一致；真实 KV **1.3024× ≥1.20×**；`kvseal_codec.json`（`fp16→bf16` 转换层有损指标单列）。
4. **[P-B] T3 SealKV K4V4**（`3ac8919a`）：`sealkv_ref.py` + CUDA `kv_seal4_trellis.*` + 固定码表 `cptc_L10_b4_table.bin`（sha `faba490a…`）；标准正态 `b_eff` **3.7443 ≥3.5**（论文 3.79 未复现，登记）；真实 sealed 区 K/V cosine **0.998668/0.999382 ≥0.98**；attention 相对误差 mean **0.017670**/p95 **0.055456**/max 0.164714（≤0.10/≤0.25）；稳态 3.8191×、p05 1.3896×/p06 1.3627×；CUDA 6/6。
5. **T4 vendor 引擎接线**（`2713d8da`）：`q36_engine.cu` + cmake（登记两新 `.cu`）接线 `--kv seal4_lossless|seal4_q4`（含别名）+ `--seal4-block/window/sink/delta` + READY 前 fail-fast；重建 `strata-q36` sha `de5aafe8…df31fe`；`--kv fp16` 64/64 一致；两模式 READY（lossless 1.64 KiB/token、q4 0.79 KiB/token，容量 2048）+ 64 tokens 正常；错误路径 16 例 exit 2；patch/备份/`VENDOR_CHANGES.md`。
6. **T5 真机对照 + 报告 + 阶段审查**（`61ea6572` 测量/报告；主线程锚点 + GN-004 `f24f3bd5`）：6 prompts × 64 greedy tokens × 4 模式（fp16/lossless/q4/fp4）24 次运行全 exit 0 无 NaN；`seal4_impl_report.md` + `seal4_metrics.json` + `accept_*.log`；GN-004 T1–T5 阶段审查 **警示放行**（无阻断/无 SOFT_BLOCK，独立复算数值与 sha 通过；W1–W10 已处置/登记）。
7. **[P-C] T6 GSQ/RCO 环境 + 小模型准备**（`a7d55ce5`）：clone GSQ `03fc1648…`/RCO `9a1e09c0…`、`/opt/vv` 只读快照、隔离 venv `/root/quant/venv`、Qwen3-0.6B、数据、`README_pipeline.md`。
8. **T7 GSQ 4-bit + 反量化 + 35B 脚本**（`f82cdde0`）：28/28 层 MLP（84 Linear）→ compressed-tensors checkpoint 1.13 GB；反量化 vs BF16：logits MSE 1.410553/cosine 0.937612/top-1 101/130/PPL wikitext +15.92%、0 NaN/Inf；35B 脚本就绪 `not_run_local_hw_limit`；RCO 未运行偏差登记；`gsq_small.md/.json`。
9. **T8 Humming 内核**（`2a7bc037`）：转换 + `--verify-one` rel_max 1.111e-3 OK；**W4A16 pass**（vs 反量化 cosine 0.999876）；**W4A8 INT8 dynamic 内核 pass**（PPL +1.29% vs 反量化）；**W4A4 INT4 dynamic 质量 fail**（cosine 0.439；Unblock 已列）；`vendor/strata` 后补条件 V-1..V-5。
10. **T9 代码发布**（`acd92d3e`）：`/opt/vv` 魔改盘点；`vllm-s` 基底 vLLM `v0.34.0`（`62d4bc3c`）→ 推送 commit `a796cef5…` 到 `git@github.com:nbllt666/vllm-s.git` 分支 `cxs-vllm-0.34.0`；Strata 提交 `8d26c80e…`→`1b8cdc44…`（内置 `engine/include/cx_steer/` 头文件修复独立克隆）→ 推送 `turbo-steel` 分支（远端 main 未触碰）；新克隆 `/root/release/strata-oneclick-test` 完整性/等价 CMake 构建 `strata-q36`（sha `eb7e1f30…`）/GPU1 三模式 READY+16 tokens exit 0；安全检查 PASS。
11. **T10 总交付**（主线程）：本报告 + README 第 12 节 + 锚点/checklist + 全量 `pytest -q`（日志 `data/reports/pytest_full_seal4_20261220.log`）+ GN-004 交付前终审。

## (2) 交接状态

- **T0–T10：completed**；GN-004 交付前终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` **警示放行**（无阻断、无 SOFT_BLOCK；AC-10 **4/5**），W1–W2 已修；W3 已复跑闭合（923 passed / 4 skipped / 0 failed，1426.36 s，EXIT=0）；W4–W5 已登记；checklist 全部勾选。
- 关键审查：T0 GN-004 复审 2 `208ea965-7b22-4d33-827f-96dd43999156` **警示放行**；T1–T5 GN-004 阶段审查 `f24f3bd5-3982-40ad-a025-e8d97df1fdea` **警示放行**；T10 GN-004 终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19` **警示放行**（AC-10 4/5）。
- 契约：`python tools/check_public_contracts.py` PASS（27 文件）；定向 pytest 34 passed；全量 pytest 结果见下文与日志。

## (3) 最终结果

### 3.1 交付对照表（摘要；完整见各子报告）

| 工作流 | 项 | 结果 | 证据 |
|---|---|---|---|
| A 上一轮收尾 | s0601 | PASS（27 文件；34 passed；既有 24 文件未改） | `public/schema/*`、`public/BASELINE.json`、`s0601_apply_20261220.log` |
| A | 行为层 pilot3 | 已执行，**pass=false**（`accepted_words=[]`；噪声 0.0；解析失败 0.74%） | `behavior_acceptance_pilot3.json/.md`、`behavior_spotcheck_pilot3.json`（36 条 pending） |
| A | NFR-1 显存 | **pass**：A→C **+6 MiB**（原 +84 MiB 保留为历史） | `vram_delta_20261220.json`、`vram_delta_emotion171.md/.json` |
| B seal4 | `seal4_lossless`（KVSeal 式） | 真实 KV **1.3024×**（≥1.20×）；bit-exact 100%（Python+CUDA） | `kvseal_codec.json`、T2 测试日志 |
| B | `seal4_q4`（SealKV K4V4） | `b_eff` **3.7443**（≥3.5；论文 3.79 未复现）；cosine **0.998668/0.999382**（≥0.98）；attention **0.017670/0.055456**（≤0.10/≤0.25）；稳态 3.8191× | `sealkv_codec.json`、T3 测试日志 |
| B | 引擎接线与真机 | 两模式 READY（1.64/0.79 KiB/token，容量 2048）+64 tokens 正常；`--kv fp16` 64/64 一致；16 例 fail-fast；6 prompts×64 tokens 24 次运行全 exit 0 无 NaN | `smoke_*.log`、`accept_*.log`、`seal4_impl_report.md` |
| C GSQ | 小模型 4-bit + 反量化 | CT checkpoint 1.13 GB；反量化 vs BF16 logits cosine 0.937612、top-1 101/130、PPL wikitext +15.92%、0 NaN/Inf（有损） | `gsq_small.md/.json`、`gsq_small_dequant_eval.json` |
| C | 35B 脚本 | 就绪 **未执行**（`not_run_local_hw_limit`，4×H200 级） | `build/weight_quant/qwen36_35b/` |
| C | Humming 内核 | `--verify-one` rel_max 1.111e-3 OK；**W4A16 pass**（vs 反量化 cosine 0.999876）；**W4A8 内核 pass**（PPL +1.29% vs 反量化）；**W4A4 质量 fail**（cosine 0.439，Unblock 已列）；FP8/FP4 sm86 blocked | `humming_eval.md/.json` |
| D 发布 | vllm-s | 推送 OK：`git@github.com:nbllt666/vllm-s.git` 分支 `cxs-vllm-0.34.0` commit `a796cef5d56f8c72559db6355a202bc897182962`（基底 vLLM tag `v0.34.0`=`62d4bc3c…`；唯一本项目魔改 `cxs-residual-hook 0.0.1`；`vllm-gguf-plugin 0.0.5` 属上游） | `vllm_s_push.log`、`vllm_mods_manifest.json` |
| D | Strata-turbo-steel | 推送 OK：`git@github.com:nbllt666/Strata-turbo-steel.git` 分支 `turbo-steel` commit `1b8cdc44ddf6648d5ee887e5b0c1fc8b646955d5`（`8d26c80e…` + `cx_steer` 头文件内置修复）；远端 main 未触碰 | `strata_push.log`、`strata_push_and_oneclick.md` |
| D | 新克隆一键安装 | 文件完整（`START-HERE.bat`/`setup.sh` 100755/`terminal/setup.py`/`docs/SOURCE_INSTALL.md`）；等价 CMake 构建 `strata-q36` 成功（sha `eb7e1f30…`）；GPU1 fp16/seal4_q4/seal4_lossless 三模式 READY+16 tokens exit 0；未跑完整交互式 `./setup.sh`（边界登记） | `strata_oneclick_verify.log`、`oneclick_smoke/` |

### 3.1b 注入轨迹块级自洽性测量（T5b，2026-12-20 人类补充要求）

- 目的：把 BMS「逐通道块均值」与注入 Δ 的关系落成可测问题（旧 T1/T5 证据均为无 STEER 轨迹）。真实轨迹 dump：p05 337-token prompt（未注入=W1）+ 300 forced decode tokens（decode 单步注入=W2，layer 19/slot 71/c=0.3）；层 3/15/27/39；本地实验构建（`1b8cdc44` + 本地仅 dump 用 `STRATA_KV_DUMP_DECODE` 钩子，未发布；prompt 段与 T1 p05 金标准逐字节一致、层 3/15 逐位一致；`vendor/strata` 已还原干净）。
- 读数（`data/reports/seal4/t5b_injection_consistency.{json,md}`）：
  - **BMS 不是把偏移减掉**：block 2 [272,400) 跨 prompt→decode 边界，Δ 能量落入 mean 通道 5.6%–23.2%，mean 通道重建误差 1.2%–11.8%（存 fp16 后加回）；dev 通道误差相对 1.63–2.73（4-bit trellis 噪声 > Δ 偏差本身）。
  - **Δ 保真**：`seal4_q4` decode-all rel_l2 0.58–0.65 / cosine 0.84–0.86，sealed-decode 段 rel_l2 1.29–2.02；`seal4_lossless` rel_l2 0.036–0.112 / cosine 0.994–0.9993（来自 fp16→bf16 舍入；codec 对 BF16 bit-exact）。Δ 量级本身仅 base 的 4.2%–6.5%，与 q4 量化噪声同量级。
  - **attention ΔO**：`seal4_q4` decode rows ΔO rel_l2 0.488/0.771、cos 0.881/0.804（|ΔO|/|O| 5.1% @27、0.88% @39）；`seal4_lossless` 0.047/0.120、cos 0.9988/0.9924。
  - **混合块扫描**：m=0..63 个 steer token 下 q4 total rel_l2 几乎不变（27K 0.0554→0.0554、39K 0.0560→0.0561），scale max 无显著膨胀；本轨迹未见明显连坐，主因是 4-bit 基线误差与 Δ 同量级。
  - **escape/异常 token**：lossless 仅 1 个尾部部分页 RAW（非超限），steer/base escape 数相当、无页超 ESC_CAP=512，边界页 escape 计数小幅波动（如 39K 136 vs 126）。
- 结论口径：BMS 保留共享偏移（fp16 均值通道），但 **4-bit trellis 对注入差分保真不足**（Δ 与量化噪声同量级）；lossless 保真显著更好但仍受 fp16→bf16 舍入限制。**未设硬阈值/未加入门控（人类裁决）**；为离线复算，真机 `--kv seal4_q4` 解码后 KV 未直接观测（边界）。
- 证据：`data/reports/seal4/t5b_injection_consistency.json/.md`、`data/reports/seal4/t5b/exp_decode_dump.patch`、`build/seal4/t5b_{collect,analyze}.py`、`data/generated/seal4/t5b/`。
- **发布补充（2026-12-20 用户授权）**：该 decode-dump 钩子已正式提交并推送 `Strata-turbo-steel` `turbo-steel`：commit `d91aaae62b60bf9f0780e06c96a61da7da01cf68`（父 `1b8cdc44d`，非 force，远端 `main` 未动）；`CXS_SEAL4.md` 第 5 节 + `engine_patch/VENDOR_CHANGES.md` T5b 节 + 补丁 `vendor_t5b_decode_dump_20261220.patch`；本地按该提交重建 `strata-q36` sha `bec8b9ed…f0119`，发布回归 `data/reports/seal4/t5b_publish_regression.json` 通过（fp16 64/64 一致、两 seal4 模式 8-token rc=0、dump 冒烟 tokens=3）；详见 `data/reports/release/strata_t5b_push.{md,json}`。T5b 报告中“未发布”为测量时点表述。

### 3.2 统一交付说明（三段式）

- **已验证（有实体产物、可复算）**：
  - s0601 契约落盘（PASS 27 文件、34 passed、既有 24 文件未改）；
  - NFR-1 显存 +6 MiB ≤8 MiB pass（`_vram_probe.py` 实测，历史 +84 MiB fail 保留；固定 prompt 改前/改后 64 tokens 一致）；
  - seal4：无损压缩比 1.3024×、K4V4 b_eff 3.7443/真实 cosine 0.998668/0.999382/attention 0.017670/0.055456 全部达初版目标；`--kv fp16` 64/64 一致；两模式 READY+64 tokens；16 例 fail-fast；`check_public_contracts` PASS；定向 pytest 34 passed；
  - GSQ 4-bit 小模型 CT checkpoint 可加载、反量化路径 0 NaN/Inf 并给出 MSE/cosine/PPL；Humming 转换/`--verify-one` OK、W4A16/W4A8 内核读数、W4A4 质量 fail 与 Unblock；
  - 两远端 commit 已推送且 `ls-remote`/API 双核验；新克隆等价构建成功、三模式冒烟 exit 0；安全检查 PASS。
- **仅诊断（不作效果/性能结论）**：
  - seal4 真机吞吐（lossless 3–6 tok/s、q4 28–33 tok/s、fp16 20–23 tok/s）为首版重建暂存正确优先实现，不构成性能结论；
  - `seal4_lossless` 真机输出 vs fp16 的逐 token 一致数（2/6 条 64/64，其余前缀 1–17）仅作精度边界诊断；无损仅指 codec 对 BF16 位型 bit-exact，引擎 fp16→bf16 转换有损单列（MSE 4.177e-06、cosine 0.99999857）；
  - 行为层 pilot3 为内部意图脑同引擎盲评（`scope=internal_intent_brain`、`test_only` 表），不是正式业务验收/情绪效果结论；
  - 12 选 1/PCA 等上一轮既有诊断不变。
- **未测 / 阻塞（含 Unblock Condition）**：
  - 行为层 3 词 pilot3 `pass=false` → 106 条方向仍 `draft`/`injectable=false`，未自动 promote；人工抽检 36 条回填（`ASK-20261220-01`）与 106 词阶段 B/失败处置（`ASK-20261220-02`）悬空待人类；上一轮 T5/T7/T9 仍 blocked（AC-6），跨 Qwen4 W4A16 缺权重保持 blocked（B4）；
  - seal4 v1 限制：单会话（`--batch>1` 拒绝）、无 `--vision`、`--mtp>0` 拒绝、`--kv-resident` 拒绝、无 CUDA graph/GDN checkpoint、q4 码表外置、`head_dim!=256` 仅代码路径验证；默认帧下短 prompt（<336 tokens）`seal4_q4` 无 sealed block 全 raw；未测 64K 吞吐、非 sm86、全 10 个 QSA 层、多 sealed 块真机、下游任务质量；b_eff 3.7443 < 论文 3.79（偏差登记）；
  - GSQ 为仓库 verify/smoke 规模（1 epoch、32/8/16 样本、len 512）且仅 MLP 84 Linear 量化；**RCO 未运行**（与 GSQ 无自动集成，无 `rco-allocation.txt`，实际产物为 `projected_gumbel_*`，无适配器）；35B 未执行（4×H200 级，本机 2×3080 不可行）；Humming 首次 JIT 需 `LD_LIBRARY_PATH=.../nvidia/cu13/lib`；W4A4 质量 fail（Unblock：group-wise/Hadamard/校准激活量化 或 Blackwell FP4）；FP8/FP4 sm86 blocked；
  - 发布受限：未跑完整交互式 `./setup.sh`（以新克隆内等价 CMake 构建 + 本地模型冒烟替代，边界记录）；`strata-q4-lite` 未在新克隆重建（新特性仅 q36）；WSL 无 GitHub SSH key（用 Windows 既有身份，未输出密钥）；WSL 直连 GitHub 超时（克隆经 Windows 代理）；`vllm-s` 为派生分支 `cxs-vllm-0.34.0`（未改上游 `main`）；
  - 上一轮已登记范围外/现状项：B6 39 层维持首版单层；B7 `guilty_t080_s01` 按 `token_start=50` 排除；B9 AC-2 三份 sha 一致/两份无基线、AC-3 `current_undeterminable`；B8 未变；
  - `vendor/strata` 后补适配条件 V-1..V-5（GSQ/Humming 权重格式 opt-in 接入等）本轮不实现，已登记于 `humming_eval.json` 与 `data/reports/weight_quant/humming_eval.md` §8。

### 3.3 T10 收尾结果（已回填）

- 全量 `pytest -q` 结果已记录（见 3.4；`data/reports/pytest_full_seal4_20261220.log`）；
- GN-004 交付前终审 `0e96e63d-5743-498f-bdf4-2c3a54d33d19`：**警示放行**（无阻断、无 SOFT_BLOCK）；AC-10 **4/5** ≥4（来源 4/污染 5/逐类 5/逐层误差矩阵 4/分布替代 4/基线 5/复现 4/未达标与局限 5）；W1 文档状态过期、W2 证据 sha 漂移已修；**W3 复跑闭合：`CX_STEER_SKIP_BUILD=1 python -m pytest -q` → 923 passed / 4 skipped / 0 failed，1426.36 s（23:46），EXIT=0，日志 `data/reports/pytest_full_seal4_final_20261220.log`**（4 skip：CX_CALIB_RUN_ENGINE 未设、3 个引擎构建跳过）；W4 T5b 离线边界、W5 T9 受限项保持登记；
- checklist 全部勾选、`tasks.md` T10 已闭合、`current-note.md` 终审状态已回填。

### 3.4 验证与测试记录（T10）

- `python tools/check_public_contracts.py` → **PASS（27 文件）**；定向 `pytest -q tests/test_emotion171_schemas.py tests/test_emotion171_registry.py` → **34 passed**。
- 全量 `CX_STEER_SKIP_BUILD=1 python -m pytest -q`：**1931.06 s，921 passed / 4 skipped / 2 failed**（日志 `data/reports/pytest_full_seal4_20261220.log`）。两失败定位：
  1. `tests/test_engine_patch.py::test_steer_tables_api_and_formats` —— T0.3 NFR-1 稀疏化后测试仍断言旧布局 `device_dir_stride()==num_layers*hidden`；**已更新断言为新契约**（`active_layer_count()*hidden`、`active_layers`、`layer_dirs_host`），重跑 `tests/test_engine_patch.py` **18 passed**（W3 已全量复跑闭合（923 passed/4 skipped/0 failed））。
  2. `tests/test_calib_slots.py::test_legacy_16_job_stays_within_16` —— `JobManager.wait` 内 `get()` 在重写 `job.json`（Windows 原子替换/读取竞争）瞬间返回 None → KeyError；**cx_calib 本轮未改动**；隔离重跑通过（该文件单独 9 passed；组合重跑另现一次同类 KeyError 于 `test_artifact_matches_engine_loader_contract`，单独连续 2 次通过）→ 登记为**既有偶发 flake（非本轮引入）**。
- **W3 全量复跑（修复后）：`CX_STEER_SKIP_BUILD=1 python -m pytest -q` → 923 passed / 4 skipped / 0 failed，1426.36 s（23:46），EXIT=0，日志 `data/reports/pytest_full_seal4_final_20261220.log`**（4 skip：`CX_CALIB_RUN_ENGINE=1` 未设 1 项、`CX_STEER_SKIP_BUILD` 跳过 3 个引擎构建项；无 failed）。
- T2/T3 单测、T4 smoke/错误路径、T5 真机对照、T5b 注入轨迹测量、T6–T8 环境/量化/Humming 读数日志均已落盘（见各章节与 `data/reports/*`）。
- **4 个 skip 项已单独复跑全部通过**（`data/reports/skipped_items_run_20261220.{json,md}`）：`test_build_engine_qwen36`（138.91 s）、`test_build_engine_qwen36_slot256`（134.52 s）、`test_build_engine_qwen4`（135.84 s）、`test_real_engine_probe_smoke`（77.38 s；修复 `tests/test_cx_calib_jobs.py` Windows+WSL ELF 启动方式后，`C:/Python314/python.exe` + `CX_CALIB_RUN_ENGINE=1`；定向 `tests/test_cx_calib_jobs.py` = 14 passed/1 skipped）。修改测试后未再全量重跑。

## 三段交接

### (1) 工程过程

见上「(1) 工程过程」T0–T10 序列。

### (2) 交接状态

- 本报告：已闭合（T0–T10 全部完成；GN-004 终审警示放行、AC-10 4/5）。
- T0–T10：completed。

### (3) 最终结果

- 交付物：本报告 + 所有子报告/JSON/日志/补丁/备份（路径见文首与各 Task Evidence）；`vllm-s` commit `a796cef5…`@`cxs-vllm-0.34.0`；`Strata-turbo-steel` commit `1b8cdc44…`@`turbo-steel`；新克隆构建 sha `eb7e1f30…`。
- 未闭合项：T10 全量 pytest/GN-004 终审回填；人类悬空请示 ASK-20261220-01/02；35B 大卡执行；W4A4 改良立项（如需）。
