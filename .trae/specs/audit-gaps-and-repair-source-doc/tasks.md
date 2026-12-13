# Tasks

- [x] Task 1: 根目录成为唯一现行文档（破坏性，执行前需人类确认）
  - [x] SubTask 1.1: 校验根目录 v3.18 与 `docs/legacy/` 副本同哈希（`93CDD05C52F83FD83894181D949AE5256F5EDCF8884D221F0E5114791A0A7629`，261,371 B）
  - [x] SubTask 1.2: 把 `独立推理服务_Strata双引擎_工程实现文档_v4.0.md` 复制为根目录同名文件（根目录成为入口；复制时 sha256 `9C09FA53…`，
      Task 5.1 修订 §10/P3 后 `F21AD2AF…`；GN-004 复审校正 §4.3/附录 A 后现行 `AA0785BD…`）
  - [x] SubTask 1.3: 删除根目录 v3.18 副本与 `docs/` 下的 v4.0（避免双份漂移；legacy 存档保留）
  - [x] SubTask 1.4: 全仓改引用：`README.md`、`data/reports/acceptance_v4.0.md`、`.trae/specs/*`、`.trae/documents/*` 中 `docs/…v4.0.md` → 根目录路径

- [x] Task 2: 真实标定链（P3）[P]
  - [x] SubTask 2.1: 编译已改的引擎（`--probe-file` / `--dump-residuals-dir`），确认 `--help` 含新开关、`serve` 数值不受影响（二进 16:29 重建；`--help` 列出新模式；A7 对拍见 3.1）
  - [x] SubTask 2.2: probe 集取自 HF 公开数据集（**已核实可经 datasets-server 取行，无需登录**）：
      `MiniMaxAI/role-play-bench`（`seeds_en/test`：`ai_name/ai_setting` 角色卡 + `initial_user_input`）、
      `shibing624/roleplay-zh-sharegpt-gpt4-data`（`sharegpt_formatted_data-roleplay-chat-1k/train`：中文人格 + 对话）、
      `tatsu-lab/alpaca`（`instruction` 作中性 user turn）。构造**同一条 user turn 的两种 framing**：助手框架 vs 角色卡框架，
      各 24 条（en 12 + zh 12）；网络不可达时回退本地 8–12 条手写 probe 并在报告注明
      → 实得 124 条（axis_p/n 24+24、neutral 16、pnav 6+6、valence/calm/focus 各 8+8），`data/generated/probes_qwen36/`
  - [x] SubTask 2.2b: RP 对照的科学依据（2026 三篇）：Assistant Axis 论文把"助手 vs 其他实体"定为 persona 空间第一主成分；
      Tracing Persona Vectors 的注入式 `h ← h + c·μ_l·v/‖v‖` 与本项目 `alpha_abs = κ·alpha_norm·h_norm` 同构；
      Role Steering 证明角色方向可加性注入。→ **assistant_axis 用 RP-vs-助手对照**（同 turn 双 framing），
      另加 2 个 RP 方向：`persona_character`（slot 0）、`persona_narrative`（slot 2，RP 续写 vs 助手续写）
  - [x] SubTask 2.3: 新增 `tools/make_probe_prompts.py`：下载/切分/编码（`data/models/tokenizer_qwen36`）→ TSV `<name>\t<ids>` + `probe_manifest.json`（含数据集名、revision、条数、sha256）
  - [x] SubTask 2.4: 新增 `tools/calibrate_from_residuals.py`：算 `p̄/σ/‖h‖/assistant_axis/方向/τ_g`，输出 `calib.json`/`axes.json`/`steer_vectors.json`/`report.json`（含 cos(pos,neg)、可分性、逐层 σ）
  - [x] SubTask 2.5: 在 q36 上跑 probe → `data/generated/calib_qwen36/`（补齐 pairs/presets/compat，确保可被服务加载）
  - [x] SubTask 2.6: 服务指向该目录复测：`applied=true`、`degraded=false`、`inject_failures=0`；与占位方向对比 logits KL 并落盘
      → 服务 :8088 `applied=true/units=2/degraded=false`、引擎 `injected_layers=15/samples=30/inject_failures=0`；
      `data/reports/steer_logits_diff_real.json`（pos0 逐 bit 相同、decode KL ≤ 3.3e-6、top-1 0 翻转）

- [x] Task 3: A7 / A10 端到端证据 [P]
  - [x] SubTask 3.1: A7——用 pin 处未改造源码构建一版引擎（或 `git stash` 后重建），与改造版跑同一 prompt `--tokens --dump-full-logits`，逐 bit 比对，报告落 `data/reports/gate_identity_bitwise.json`
      → `/tmp/strata-q36-pristine`（`git checkout -f f73230d`，44,330,720 B / sha256 `3694fa01…`）vs `build/engine/strata-q36`：
      logits **字节相同**（sha256 `186f7525…`，7,946,240 B），`cmp` 无差异，`gen` 序列一致
  - [x] SubTask 3.2: A10——服务级复算 `‖ΔH_final‖_F ≤ ε‖H‖_F`（引擎审计 + 离线复算），落 `data/reports/a10_norm_check.json`
      → 124 行全 PASS，`max_ratio_final=0.0081`（首轮 α=0.053）/ 0.00935（增强轮 α=0.221），layer 31，ε=0.07；λ 实测 0.0662–0.0698（cap 生效），λ 前最大比值 0.1413；覆盖仅 layer 31/QSA/2 units

- [x] Task 4: vLLM parity 攻通 [P]
  - [x] SubTask 4.1: `VLLM_USE_FLASHINFER_SAMPLER=0` + `--enforce-eager` 起 `vllm serve`（本地 config/tokenizer + `--load-format dummy`），拿到 `/v1/models`
      → 关键坑：`model_type=qwen3_5_moe` 是多模态 wrapper，会退回 32B 默认配置 → 20GiB 卡 OOM；改 `qwen3_5_moe_text`（text_config）后 0.24 GiB 装载成功
  - [x] SubTask 4.2: 一次 `/v1/chat/completions` 打通并落证据；仍失败则把阻断点（flashinfer JIT / WSL）写进 `vllm_gate.json` 并保持回退 Strata
      → 200 / 8 tokens / `finish_reason=length`；证据落 `data/reports/vllm_gate.json` + `vllm_serve.log`（dummy 权重，接口级 parity）

- [x] Task 5: 文档表述与规格债收口
  - [x] SubTask 5.1: 修订 v4.0 §10（标定改为"残差 dump + 离线标定"）与 P3 行，命令与实际一致
  - [x] SubTask 5.2: 旧 spec `implement-steer-injection-qwen35a3b` 头部标注"已被 build-standalone-inference-service 取代"
  - [x] SubTask 5.3: `.trae/documents/20261205_模块0_真实标定链实现.md` 状态改"已完成"，补第四章实际结果
  - [x] SubTask 5.4: 刷新 `data/reports/acceptance_v4.0.md`（真实标定、A7/A10、parity 四行）与 `README.md` §5 方向列表
  - [x] SubTask 5.5: 全量 `pytest`（511 passed / 2 skipped）与 GN-004 审查：首轮阻断 → 修复 → 第二轮**警示放行（无 SOFT_BLOCK）**

- [x] Task 6: 增强轮（GN-004 之后，人类"2/3/4 都要"）
  - [x] 6.1 全层标定：`calibrate_from_residuals.py --layers {all,scan}`（默认 all）→ 39 层；`τ_gdn=2.2953`、`τ_qsa=4.6739`、`compat=5549305…`；layer 10 请求 `applied=true`
  - [x] 6.2 加大注入幅度：`demo_coeffs.json` `alpha_norm` 0.012→0.05（α 0.053→0.221）；logits `KL ≤ 4.96e-6`、`max|Δlogit| ≤ 0.81`、top-1 0/8；A10 `max ratio 0.00935` 仍 PASS
  - [x] 6.3 残差可复现性排查：同 prompt ×4 差值 1.15–2.26；`--pool-workers 1` 与 16 线程逐对差值完全相同 → 根因=专家槽位（GPU/CPU）累加顺序；`data/reports/dump_determinism.json`

# Task Dependencies

- Task 1 独立，但含删除操作 → 执行前需人类确认
- Task 2 内部串行（2.1 → 2.3/2.4 → 2.5 → 2.6）；2.2 与 2.1 可并行
- Task 3 与 Task 4 互不依赖，可与 Task 2 并行（3.1 只需两版引擎）
- Task 5 依赖 1–4 的结论

# 并行编排（执行阶段）

| 组 | 任务 | 说明 |
| --- | --- | --- |
| [P1] | Task 1 | 文档路径变更，先做，避免后续引用返工 |
| [P2] | Task 2.1 / Task 4.1 | 两者都占 GPU/WSL，需串行排队；其余步骤可交叉 |
| [P3] | Task 3.1 | 需要两版引擎二进制，与 Task 2 的构建可共用一次编译 |
| [串行] | Task 2.6 / Task 3.2 / Task 5 | 依赖真实产物与结论 |
