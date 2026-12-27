# Checklist：vLLM W4A16 层残差注入插件（vllm-steer-injection）

- 状态：**已闭合**（T0–T6 全部闭合；GN-004 终审 `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee` 警示放行（无阻断/SOFT_BLOCK）；W-1..W-11 已处置/登记；2026-12-27 11:02 更新）。
- 三值：已闭合 / 未闭合 / 当前不可判定。

## §A Spec 初审（GN-004，CP-1）

- [x] spec/tasks/checklist 三件套齐全且一致（需求/验收/任务/台账）
- [x] 三段交接（过程/状态/结果）完整，状态使用三值
- [x] 不可变边界明确（不 promote/不扩 106/不改 public/vendor/vllm 源）
- [x] 关键事实与只读勘察一致（vllm 0.34、nvidia 模型路径、TP=2 partial 风险已纳入 REQ-1）
- [x] 标定口径与 `tools/calibrate_from_residuals.py` 一致（tail=16、axis/p̄/σ/h_norm 定义）
- [x] verify (a)–(f) 判据可执行、可证伪、不把 FAIL 改写为 PASS
- [x] GN-004 初审结论已回填台账（agent `1368ce60-c285-4051-9421-588f93d238a8`，警示放行，W-1..W-9 已按 10:20 修订处置）
- [x] W-1..W-9 处置已写入 note；复审结论已回填（完整复审 `47aead47-eabe-4096-af9f-f139814062e4`：警示放行；W-new1..3 已处置）
- 审查状态：初审 警示放行（`1368ce60-…`）→ 完整复审 警示放行（`47aead47-…`）；T0 已闭合

## §B 实现与静态检查（T1–T2，CP-2）

- [x] `tests/test_vllm_steer_ref.py` PASS（8 passed，`vllm_steer_ref_pytest.log`）
- [x] `vllm_steer_hook.py` 存在（sha `20744bbd…`）；无 env 时 inert（桩验证）；dist-info 两文件 sha 记录（METADATA `545eb143…`、entry_points `5d9d75f8…`）
- [x] `fused_allreduce_norm=disabled` 逻辑在 TP>1 生效（代码核对 + verify state 文件 4/4 皆 `disabled`）
- [x] 未修改 `/opt/vv` 内 vllm 源文件（仅新增 dist-info）
- [x] c→unit 构造公式（REQ-2b）落地于 `vllm_steer_ref.build_unit_f32`，verify/单测共用

## §C W4A16 重标定（T3–T4，CP-3）

- [x] 124/124 probes 捕获无缺失（missing=0 bad=0）；req_id→probe 映射 124/124 对上
- [x] `calib.json`（sha `63182c26…`）写入；axis `|‖â‖−1|≤1e-5`（axis.json）
- [x] vLLM 表 `..._vllm_w4a16.json`（sha `4b0acfc6…`）写入（directions 与 full106 multi 逐值一致 `directions_equal=true`、5 层 axis W4A16 重标定、其余层保留原轴并注明；`status=draft_option4_all106_contrast` / `test_only=true` / `warning` 保持 + 元数据 base sha/calib sha）
- [x] c=0.31 五层 α/σ<3（2.521/2.077/2.475/2.268/2.594）；`c_boundary` 0.3586–0.4478 记录；无需 L3
- [x] vs GGUF 对照（h_norm/σ 比值 0.903–0.973、axis cos 0.942–0.972）写入报告；已声明方向未在 W4A16 重提取

## §D GPU parity 验证（T5，CP-4）

- [x] (a) 禁用确定性：两次 greedy 逐 token 一致（39 tokens、audit 0 文件）
- [x] (b) c=0.31、slot 0（full106 multi happy；非 B5 条件）：identity_ok=true、inject_failures=0、clamp_hit_both=0、units=5、loaded_dirs=1（injected_layers=150/tokens=36/samples=180）
- [x] (c) 强 c=1.0：clamp_hit_both=180>0 且 identity_ok=true
- [x] (d) 反向 c=−0.31（alpha_abs<0）：diag 实测 dot(h'−h, v_j) 15/15 <0（[−1.3703,−0.0914]）
- [x] (e) diag：cos(Δh_act, λY) min 0.999891≥0.995 且 rel 最大 0.0148≤0.10（15 行≥3）；torch vs numpy rel≤9.23e-7；无需 FAIL（注 W-8：run_diag 每轮清空 diag 目录，(e) 原始 diag 被 (d) 轮清空，仅 json 保留 15 行；GN 以 (d) 原始 diag 独立复核同管线与 ref 同式）
- [x] (f) 跨引擎协议对拍：先停 vLLM；同 W4A16 表、同 units、同 audit.max_tokens=1024；结构不变量 5/5 一致（不比对文本；clamp 0/0 仅诊断）
- [x] 记录 speculative_config=None / enforce_eager=True / kv_cache_dtype=nvfp4 / TP=2 / fused_allreduce_norm=disabled / load_s=175.3 + 各阶段 elapsed

## §E 锚点与收尾（T6）

- [x] 报告 `data/reports/motivation_v2/etests/vllm_steer_verify.md` + `vllm_steer_plugin_report_20261227.md` 写入
- [x] `current-note.md`、`spec.md` §五、`.trae/documents/20261227_模块0_vLLM注入插件.md` 三值状态更新
- [x] `artifacts_manifest.json` 补录并全量校验通过（231 条，missing=0/mismatch=0；回填后按 W-9 刷新本轮更新文件 sha）
- [x] `acceptance_emotion171_20261219.{md,json}` 记录本轮状态（未 promote/未扩 106）
- [x] `tools/check_public_contracts.py` PASS
- [x] 无遗留 vllm/strata 进程；`nvidia-smi` 恢复空闲（GPU0 1132MiB / GPU1 17MiB）

## §F 终审（GN-004，CP-5）

- [x] 独立复跑/复核：单测 8 passed、capture 124/124（逐条 prefill_len/take/shape 核对）、calib 从 npz 独立重算差值 0、α/σ 全<3、verify 逐项复算成立、manifest 231/231、public 契约 PASS
- [x] 检查未越界（public/、vendor/、strata 引擎、/opt/vv 源文件仅新增 dist-info、promote=否、106 注册表 draft/injectable=0）
- [x] 台账 agent id 为真实 UUID（初审 `1368ce60-…`、复审 `47aead47-…`、终审 `60a9ddc9-…`，source=`Agent ID:` 系统提示）；三段交接完整
- [x] W 项全部处置或显式登记：W-1/W-2 同步 REQ-4 文本（fail-closed/内容 sha/table 键）；W-3 填 231 条；W-4 台账状态统一；W-5/W-6/W-8 登记为已知设计/边界限制（报告 §四）；W-7 改 ≤9.23e-7；W-9 刷新 manifest；W-10 文档置已关闭；W-11 无需改
- 审查状态：**GN-004 终审 `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee` 警示放行（无阻断、无 SOFT_BLOCK；W-1..W-11）**
- 路径引用：`data/reports/motivation_v2/etests/artifacts_manifest.json`、`data/reports/motivation_v2/acceptance_emotion171_20261219.{md,json}`、`data/reports/motivation_v2/etests/vllm_steer_verify.{json,md}`、`data/reports/motivation_v2/etests/vllm_steer_plugin_report_20261227.md`
- 三值状态：§F 已闭合；T0–T6 全部已闭合；未闭合项（本轮范围外）：106 行为批未开始（需另预注册）、directions 未在 W4A16 重提取（迁移性未证）、最终交付验收权归人类。
