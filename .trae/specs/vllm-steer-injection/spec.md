# Spec：vLLM W4A16 层残差注入插件 + 重标定 + parity 验证（vllm-steer-injection）

- 状态：**已闭合（T0–T6 全部闭合；GN-004 终审 `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee` 警示放行，无阻断/SOFT_BLOCK；W-1..W-11 已处置/登记）（2026-12-27 11:02 更新）**。T0：GN-004 初审 `1368ce60-c285-4051-9421-588f93d238a8` 警示放行（W-1..W-9）→ 完整复审 `47aead47-eabe-4096-af9f-f139814062e4` 警示放行（W-new1..3 已处置）。T1 单测 8 passed；T2 插件+dist-info；T3 捕获 124/124；T4 calib+表；T5 verify 7/7 PASS（`all_pass=true`）；T6 报告/锚点/manifest 231 条/终审闭合。106 行为批仍未开始（需另行预注册，不属本轮）。
- 人类授权：2026-12-27 对「106 方向能搞了吗？」答复「GPU有两张，筛查+确认（使用vllm版本加并发加速）」；经澄清「vLLM 没有注入能力，106 筛查+确认改走哪条路？」答「**先开发 vLLM 注入插件**」。本轮范围 = 插件开发 + W4A16 重标定 + parity 验证；**106 行为批推后**。
- 不可变边界：不 promote、不扩 106（保持 `draft` / `injectable_directions=0`、T5/T7/T9 blocked）、不改 `public/`、不改 Q2-A 阈值/rubric、不改 strata 引擎/`vendor/`、不改 `/opt/vv` 内 vllm 源文件（仅允许新增 `cxs_steer_hook-0.0.1.dist-info` 文本文件，可删回滚）、`--mtp 0`/`speculative_config` 须显式核对并记录。

## 一、目标

1. 在 WSL `/opt/vv`（vLLM 0.34.0，W4A16 权重 `/root/models/Qwen3.6-35B-A3B-W4A16`，TP=2）实现**外挂**层残差注入插件，协议语义对齐 strata steer path-B（`compose_step` + Step 7–9 + 审计），使 vLLM 具备可审计的残差流注入能力。
2. W4A16 重标定：用既有 124 条 calib probes（`data/generated/probes_qwen36/probes.tsv`）在 W4A16 vLLM 残差上重算逐层 `assistant_axis`、`p_bar`、`sigma`、`h_norm`（layers 9/14/19/24/29），产出 W4A16 calib 与 vLLM 方向表。
3. parity 验证：数学（对照 `cx_steer.scalar.compose_step` 与 path-B 参考）、审计（`identity_ok`/clamp 边界/禁用恒等）、运行时注入（`h'−h=λY` 误差、反向符号）、跨引擎协议对拍（同 STEER 语义；**不做逐 token 文本 parity** —— GGUF Q4_K_XL 与 W4A16 权重不同）。
4. 为后续 106 筛查+确认提供可调用驱动接口与标定产物；**本轮不跑 106 行为采集**。

## 二、Requirements

- REQ-1（插件与注册）：新增 `build/motivation_v2/emotion171/vllm_steer_hook.py`；vLLM general plugin（entry point `cxs_steer_hook = vllm_steer_hook:register`，在 `/opt/vv` site-packages 新增 `cxs_steer_hook-0.0.1.dist-info/{METADATA,entry_points.txt}`，同 `cxs_residual_hook` 先例，仅新增文本、可删回滚）；env 未设（`CXS_STEER_SPEC` / `CXS_STEER_CAPTURE_DIR` 均无）时 `register()` 立即返回且不 patch 任何对象（inert）。支持 TP=2；TP>1 时在 register 阶段禁用 nvidia 路径的 fused allreduce-norm（`flashinfer_trtllm_fused_allreduce_norm→None`，避免 `mlp_output_is_partial` 的未归约 partial hidden），并把 `fused_allreduce_norm=disabled` 写入日志/审计元信息。
- REQ-2（注入数学，逐 token）：`h = out0.float() + out1.float()`（decoder layer 输出 `(hidden_states, residual)` 的 combined；**先各自转 float32 再相加**，避免 bf16 相加再舍入）；路径 B `p_j=⟨h,v_j⟩/(1+1e-6)`；`compose_step`（`lo_safe=p_bar−3/inv_sigma`、`p_in=clamp(p_j)`、`Δp=alpha_abs+(g−1)(p_in−p_bar)`、`p_pre=p_bar+Δp`、`p_tgt=clamp(p_pre,clamp_lo,clamp_hi)`、`Δp_eff=p_tgt−p_bar`、`hit_lo/hit_hi` 严格 `<`/`>`）；`ΔH_pre=Σ_j Δp_eff_j·v_j`（`ω=1`）；`s=min(1, ε‖h‖/‖ΔH_pre‖)`，`ε=epsilon[0]=0.05`（与 engine pathb 的 `epsilon_pair[0]` 一致）；`δ=max(⟨s·ΔH_pre, â⟩−τ,0)`（`τ` spec 默认 0）；`Y=s·ΔH_pre−δ·ω·â`；`λ=min(1, ε‖h‖/‖Y‖)`；`h'=h+λ·Y`；写回 `hidden_states = (out0.float()+λY).to(out0.dtype)` 并返回 `(hidden_states, residual)`。方向向量与 `assistant_axis` 从 engine 可加载表 JSON 读取（`directions.<slot>.<layer>` / `assistant_axis.<layer>`，unit 向量）。
- REQ-2b（c→unit 构造，固定公式，与 `measure_v2_behavior.build_unit`/`t7_inject.build_unit` 同形）：对 layer∈{9,14,19,24,29}、strength `c`（查 `data/generated/emotion171/vllm_w4a16_calib/calib.json`）：`alpha_abs = c·h_norm(layer)`；`g = g_raw = 1.0`；`p_bar = calib.p_bar`；`inv_sigma = 1/σ`；`clamp_lo = p_bar − 3/inv_sigma`；`clamp_hi = p_bar + 3/inv_sigma`；`write_weight=[1.0]`；`flags=2`（path B）；`unit_role=0; pair_mode=0; opp_unit_index=-1`；`epsilon=[0.05,0.07]`；`audit.max_tokens=1024`（verify 时两引擎显式同值）。
- REQ-3（审计）：每请求产出与 engine `INFO steer_audit` 同字段 JSON：`request_id,enabled,units,loaded_dirs,injected_layers,tokens,samples,clamp_hit_neg,clamp_hit_pos,clamp_hit_both,clamp_hit_sat,clamp_hit_pos_upper,audit_truncated,audit_overflow_tokens,identity_ok,message,inject_failures`；`identity_ok` 按 engine 两条恒等式（`sat==neg+pos+both`、`pos_upper==pos+both_hit_hi`）；容量 `audit.max_tokens`（默认 1024，溢出只标记 `audit_truncated=true`+`audit_overflow_tokens`，不静默截断）；rank0 写盘 `<audit_dir>/<req_id>.json`；`inject_failures` 统计注入异常/越界/空 slot 并跳过注入（不崩）。
- REQ-4（IPC）：驱动原子写 spec 文件（`CXS_STEER_SPEC`），worker 按**内容 sha256** 重载；字段：`enabled, table, epsilon[2], tau, omega, audit.max_tokens, units[]`（`layer,dir_slot,alpha_abs,g,g_raw,p_bar,inv_sigma,clamp_lo,clamp_hi`；`write_weight` 恒 `[1.0]`）；`enabled=false` 或清除 spec → 恒等（不注入、不写审计行）；table 加载缓存键 `(path, mtime_ns, size)`；spec 解析/校验失败（含 `dir_slot` 缺表/层向量全零/越界）→ **整份 spec 关闭（fail-closed）**：`_SPEC.error` 置位、不注入、不写审计、失败写 plugin 日志；驱动侧发送前必须校验 units（`build_units` 已保证）。
- REQ-5（残差捕获，标定用）：`CXS_STEER_CAPTURE_DIR` + `CXS_STEER_CAPTURE_LAYERS`（默认 `9,14,19,24,29`）；对每请求预填阶段保存**尾 `min(16, prefill_len)` 个 token** 的 combined hidden（float32）按层写 `<capture_dir>/<req>.npz`（键 `L{layer}` `[take,2048]`、`prefill_len`、`take`、`req_id`）；跨 chunked-prefill 步累积；rank0 写。
- REQ-6（W4A16 重标定）：新增 `build/motivation_v2/emotion171/vllm_steer_calibrate.py`（`/opt/vv/bin/python` 运行）：以 `probes.tsv` 124 条 token ids 一次 offline `LLM.generate`（`max_tokens=1, temperature=0, ignore_eos=True`）；LLM kwargs 固化：`model=/root/models/Qwen3.6-35B-A3B-W4A16, tokenizer=/mnt/c/CX-S/data/models/tokenizer_qwen36, tensor_parallel_size=2, dtype="auto", max_model_len=2048, gpu_memory_utilization=0.90, enforce_eager=True, trust_remote_code=True, language_model_only=True, kv_cache_dtype="nvfp4", max_num_seqs=256, max_num_batched_tokens=8192, enable_prefix_caching=False, disable_log_stats=True, seed=0`；并把实际 `speculative_config` 写入结果（非 None→按 REQ-8 硬规则处置）。驱动从 `outputs[i].request_id` 与输入顺序映射到 probe 名（capture npz 文件名=归一化 req_id；二者必须 124/124 对上，否则 FAIL）；捕获 5 层尾残差；按 `tools/calibrate_from_residuals.py` 同口径计算 `assistant_axis[ℓ]=unit(mean(axis_p tail)−mean(axis_n tail))`、`p_bar=mean⟨h,â⟩`、`σ=std⟨h,â⟩`、`h_norm=mean‖h‖`（124 probes tail tokens 合并，take=min(16,prefill_len)）；产出 `data/generated/emotion171/vllm_w4a16_calib/calib.json`、`data/generated/emotion171/option4/steer_vectors_loadable_full106_contrast_multi_vllm_w4a16.json`（`directions` 与原 full106 multi 逐字节一致；`assistant_axis` 中 layers 9/14/19/24/29 替换为 W4A16 重标定轴，其余层保留原轴并注明未使用；`status` 保持原值 `draft_option4_all106_contrast`（不得写为 `draft`）、`test_only=true`，继承原 warning；新增 `base_table_sha256/calib_path/calib_sha256/recalibration="vllm_w4a16"` 元数据）、校准报告与 sha。
- REQ-7（标定诊断）：报告 W4A16 vs GGUF `calib_qwen36` 的 `h_norm`/`σ` 比值与 `axis` 余弦对照；验证 `c=0.31` 时 5 层 `α/σ=0.31·h_norm/σ<3` 并记录 `c_boundary=3σ/h_norm`；若任一层 `α/σ≥3` 必须显式警示并 L3 上报，不得静默。**声明**：directions 是从 HF native-bf16 token 级对比残差提取（`token_level_contrast_all`），**未在 W4A16 上重提取**；本 parity 只证明协议/数学/审计一致，不证明方向在 W4A16 上的行为迁移性（留待后续行为批）。
- REQ-8（parity 验证）：新增 `build/motivation_v2/emotion171/vllm_steer_verify.py`（`/opt/vv/bin/python` 运行，输出 `data/reports/motivation_v2/etests/vllm_steer_verify.{json,md}`；LLM kwargs 同 REQ-6，`max_tokens` 按各测试写明）：
  - (a) 无 spec 禁用：同 prompt 两次 greedy 生成逐 token 一致；
  - (b) 注入 c=0.31、表 `..._vllm_w4a16.json`、slot 0（**full106 multi 表 slot 0 = happy，contrast-pair-all106 构造；与 B5 的 measure_v2 slot 232 `fusion_all` 不是同一方向，本项不复现 B5 条件**）：audit `identity_ok=true/inject_failures=0/clamp_hit_both=0/units=5/loaded_dirs=1`，`injected_layers` = 5×forward 次数；
  - (c) 强 c（c=1.0，5 层 α/σ>3）：`clamp_hit_both>0` 且 `identity_ok=true`；
  - (d) 反向对照用 `alpha_abs<0`（c=−0.31，同 slot 0，全部 5 层）：由 (e) 的 diag 校验 `dot(h'−h, v_j)` 为负（记录 5 层实际符号；δ 项可能干扰时以实测为准，不预设通过的替代判据）；
  - (e) 运行时 diag（`CXS_STEER_DIAG`，对注入层采样 token）：记录注入前 `h`（float32=out0.float()+out1.float()）、实际写回差 `Δh_act = (out0'_bf16.float()+out1.float()) − h`、公式 `λY`；PASS 判据：抽样 ≥3 token 的 cos(Δh_act, λY) ≥ 0.995 且相对 L2 误差 ≤ 0.10；同时记录 bf16 写回噪声上界 `‖(out0+λY) 舍入到 bf16)−(out0+λY)‖/(‖λY‖)`；**越界如实 FAIL 并附实测值，不改写为通过**；
  - (f) 跨引擎协议对拍：先确保 vLLM 已停（TP=2 占双卡）；`strata-q36`（GPU1）加载**同一 W4A16 表**（`--steer-vectors ..._vllm_w4a16.json`），STEER 请求用与 vLLM 相同的 units（W4A16 calib 数值）与同 `audit.max_tokens=1024`、同 prompt（1 条）、同 max_new；只比对结构不变量 `units/loaded_dirs/identity_ok/inject_failures/audit_truncated`；`clamp_*` 仅作诊断记录（GGUF 与 W4A16 权重不同不作相等要求）；不比对文本；
  - 记录实际 `speculative_config`（**硬规则**：若读到的 `speculative_config` 非 None → 先强制禁用（如 `speculative_config` 显式关 / 环境禁用）并复验；复验仍非 None → 该项 verdict=FAIL（不通过））；并记录 `enforce_eager=True`、KV dtype、TP=2、`fused_allreduce_norm=disabled`、耗时。
- REQ-9（CPU 单测）：新增 `tests/test_vllm_steer_ref.py`：镜像纯函数（compose_step 对照 `cx_steer.scalar.compose_step`、step7–9 标量参考、audit 聚合两条恒等式与 overflow），`C:\Python314\python.exe -m pytest -q tests/test_vllm_steer_ref.py` PASS。
- REQ-10（诚实与边界）：任何失败/容差超限/缺失如实记录；不 promote、不扩 106、不跑 106、不改阈值/rubric/`public/`/`vendor/`/vllm 源文件；完成后更新锚点（`current-note.md`、`.trae/documents/20261227_模块0_vLLM注入插件.md`、本 spec 三件套、`data/reports/motivation_v2/etests/artifacts_manifest.json`、`data/reports/motivation_v2/acceptance_emotion171_20261219.{md,json}`）。
- REQ-11（并行策略）：T1–T6 全部主线程串行（无 `[P]` 并行）；理由：GPU 为独占资源（vLLM TP=2 占双卡、后续 strata 对拍需先停 vLLM），且 B3 OOM 教训规定采集期禁止并发引擎/GPU 测试；验证期不得并发跑其他 GPU 测试。

## 三、验收标准

- AC-1：插件 + dist-info 就位；无 env 时 inert（不 patch）；entry_points 记录 sha。
- AC-2：`tests/test_vllm_steer_ref.py` PASS（日志证据）。
- AC-3：W4A16 calib 完成：124/124 probes 捕获无缺失（req_id 映射 124/124）；`calib.json` + vLLM 表 + sha；c=0.31 五层 `α/σ<3`；axis unit norm 满足 `|‖â‖−1|≤1e-5`。
- AC-4：verify 的 (a)–(f) 各项 verdict 写入 json/md（PASS/FAIL 逐项），失败项不得改写为通过；`speculative_config` 非 None 判 FAIL。
- AC-5：锚点与 manifest 同步；`tools/check_public_contracts.py` PASS；无遗留 vllm/strata 进程；未 promote/未扩 106/未改 `public/`。
- AC-6：GN-004 独立审查（spec 初审 + 终审），阻断→修复→完整复审；台账回填真实 agent id。

## 四、关键事实（2026-12-27 只读勘察已核实）

- GPU：2×NVIDIA GeForce RTX 3080 20480 MiB（GPU0 占 ~1GB，GPU1 空闲）；无 vllm/strata 常驻进程。
- vLLM：`/opt/vv`（Python 3.12.3），vllm 0.34.0（Dec 5 装）；模型 `/root/models/Qwen3.6-35B-A3B-W4A16`（21.1GB safetensors，config arch `Qwen3_5MoeForConditionalGeneration`，compressed-tensors `pack-quantized` W4A16+W8A16；`/mnt/c/CX-S/data/models/...` 同步）；`enforce_eager=True` 下无 compile/CUDA graph（历史日志 "Cudagraph is disabled under eager mode"）；历史日志 `speculative_config=None`，仍须显式核对。
- CUDA 路径模型类：`vllm.models.qwen3_5.__init__` 在 CUDA 导入 `vllm.models.qwen3_5.nvidia.model`（`Qwen3_5MoeForConditionalGeneration` 等，全新 eager+breakable-cudagraph 实现，layer 为 `Qwen3_5DecoderLayer`，`self.layers` 由 `make_layers` 构建）；layer forward 返回 `(hidden_states, residual)`；**TP>1 且 flashinfer `flashinfer_trtllm_fused_allreduce_norm` 可用时 `use_fused_allreduce_norm=True` → `mlp_output_is_partial=True`（out0 是未归约 partial）** → 插件启用时须置 None 禁用（使每层输出完整），并记录。
- 引擎协议参考：`vendor/strata/engine/include/cx_steer/scalar_step.hpp`（compose_step/clamp_step）、`src/steer/steer_apply.cu`（path-B：`epsilon=epsilon_pair[0]`，Step7–9）、`src/steer/steer_protocol.cpp`（aggregate_audit 两条恒等式）、`src/qwen35/q36_engine.cu`（`steer_inject` 在层后对 residual 注入后重算 `k_rms`；`omega` 默认 1.0、`tau` 默认 0.0、`assistant_axis` 取自表）。
- 层对齐：HF `hidden_states[L]` → engine layer `L−1`；full106 multi 表 `calibrated_layers=[9,14,19,24,29]`（HF 10/15/20/25/30），其余 34 层方向行全零；表 54.4MB、`directions.<slot>.<layer>` 39 层行 + `assistant_axis.<layer>` unit 向量（39 层）。
- 标定口径：`tools/calibrate_from_residuals.py`：`tail=16`；`assistant_axis[ℓ]=unit(mean(h|axis_p)−mean(h|axis_n))`；`p_bar=mean⟨h,â⟩`、`σ=std⟨h,â⟩`、`h_norm=mean‖h‖`；`probes.tsv` 124 条（长度 39–128，已含 chat 模板 token）；dump 的 `tokens`=该 probe 实际长度（非补齐）；GGUF calib 值 layer 9/14/19/24/29：`h_norm=1.9744/2.9594/3.1592/3.8693/4.8097`、`σ=0.2488/0.4327/0.3855/0.5284/0.5429`、`p_bar=0.0737/−0.4254/−0.00346/−0.0364/0.1086`。
- 进程/IPC：offline `LLM.generate` 在 V1 下 EngineCore 为独立进程（spawn，历史日志 pid 不同）；driver 与 worker 不共享内存 → spec/audit/capture 走文件；历史 residual hook 记录显示 TP=2 两 rank 均写记录（duplicated 10600/10600）→ 新插件只 rank0 写盘。
- 环境先例：`cxs_repo_plugins.pth` 已把 `/mnt/c/CX-S/build/motivation_v2/emotion171` 加入 `/opt/vv` sys.path；`cxs_residual_hook-0.0.1.dist-info` 已存在；本轮新增 `cxs_steer_hook-0.0.1.dist-info` 同法。
- 历史 vLLM 提取/服务命令可参考：`build/motivation_v2/emotion171/w4a16_extract.py`（LLM 构造：tp、kv_cache_dtype="nvfp4"、enforce_eager、max_num_seqs=256、max_num_batched_tokens=8192、language_model_only=True、trust_remote_code=True、HF_HUB_OFFLINE=1）。

## 五、三段交接（实时更新）

### (1) 工程过程
- 2026-12-27 09:58–10:12 只读勘察（未改任何文件）：GPU/vllm 版本/模型量化/模型类路径/hook 位点与 partial 风险/steer 数学与审计/标定口径/probes 格式/全106表结构/历史日志；结论见 §四。
- 2026-12-27 10:12 写定 spec 三件套 + 变更文档（`.trae/documents/20261227_模块0_vLLM注入插件.md`）。
- 10:16 GN-004 T0 初审（agent `1368ce60-c285-4051-9421-588f93d238a8`）：**警示放行**（无阻断/SOFT_BLOCK），W-1..W-9 观察项。
- 10:20 按 W 项修订三件套：W-1 补 c→unit 构造公式（REQ-2b）；W-2 反向改 `alpha_abs<0`（删负槽分支）；W-3 修正 slot0 描述（full106 contrast-pair、非 B5）；W-4 对拍显式同 `audit.max_tokens=1024`+只比结构不变量+先停 vLLM；W-5 固化 LLM kwargs；W-6 `out0.float()+out1.float()`+diag 容差与噪声上界、越界如实 FAIL；W-7 台账补 description/source/purpose 与路径、补并行理由（REQ-11）；W-8 speculative 非 None 硬 FAIL；W-9 补 axis 容差/表元数据/方向未重提取声明/req_id 映射。
- 10:22 GN-004 复审（`47aead47-eabe-4096-af9f-f139814062e4`，完整复审）：**警示放行**（无阻断/SOFT_BLOCK；W-1..W-9 逐项核对已处置；新增观察 W-new1..3：变更文档三段交接滞后 / 台账 lineage 字段 / vLLM 表 status 精确值）。W-new1..3 已同刻处置（文档同步、prev_id+retry_count+failure_reason、status 保持 `draft_option4_all106_contrast`）。
- 10:24 T1：`vllm_steer_ref.py` + `tests/test_vllm_steer_ref.py`（含 hook inert 桩验证）→ `8 passed`（`vllm_steer_ref_pytest.log`）。
- 10:28–10:35 T2：`vllm_steer_hook.py` + `/opt/vv` 新增 `cxs_steer_hook-0.0.1.dist-info`（entry point 已列出；无 env inert 验证通过；dist-info sha `545eb143…`/`5d9d75f8…`）；捕获 smoke（2 probes）：capture 2/2、`speculative_config=None`、`fused_allreduce_norm=disabled`（state 文件）；发现并修复：预热假请求过滤、`ROOT` 路径、`tp` 键、spec 内容 sha 重载。
- 10:36–10:40 T3/T4：全量捕获 `124/124 missing=0 bad=0`（211.3s）；stats：L9/14/19/24/29 `α/σ@0.31 = 2.521/2.077/2.475/2.268/2.594`（全<3）、`c_boundary = 0.3689/0.4478/0.3758/0.4101/0.3586`、axis cos vs GGUF 0.942–0.972；vLLM 表生成 `sha=4b0acfc6…`、`directions_equal=True`、`status=draft_option4_all106_contrast` 保持。
- 10:41–10:53 T5：`vllm_steer_verify.py --stage vllm`（首次 (b)(c) 审计文件读取竞态→加 `wait_audit` 轮询后重跑 PASS）：(a) PASS（39 tokens 两次一致、audit 0 文件）；(b) PASS（audit units=5/loaded_dirs=1/identity_ok=true/inject_failures=0/clamp_hit_both=0/injected_layers=150/tokens=36/samples=180）；(c) PASS（clamp_hit_both=180/180、identity_ok=true）；(e) PASS（15 行，cos_act∈[0.999891,1.0]、rel_act≤0.0148、torch vs numpy rel_ref≤9.23e-7）；(d) PASS（15 行 dot∈[−1.3703,−0.0914] 全负）；`--stage strata`（GPU1，同 W4A16 表/同 units/同 prompt/同 audit 1024）：(f) PASS（结构不变量 5/5 一致；strata audit injected_layers=185/tokens=43/samples=215/clamp 0/identity true）；`vllm_steer_verify.json` `all_pass=true`（含 `speculative_config_none=PASS`）。
- 10:54–10:57 T6：报告 `vllm_steer_plugin_report_20261227.md` 写定；锚点/manifest（231 条全量校验）/acceptance 同步；`check_public_contracts` PASS；GPU/进程空闲确认。
- 10:56–11:00 GN-004 终审（`60a9ddc9-4d94-46cf-8f2e-f9270f2efaee`）：**警示放行**（无阻断/SOFT_BLOCK；独立复算：pytest 8 passed、capture 124/124、calib 从 npz 重算差值 0、α/σ 全<3、verify 逐项复算成立、manifest 231/231、public 契约 PASS、边界未越；W-1..W-11）。
- 11:00–11:02 处置 W 项：W-1/W-2 同步 REQ-4 文本（fail-closed 整份关闭、内容 sha 重载、table 键 `(path,mtime_ns,size)`）；W-3 checklist §E 填 `231 条`；W-4 tasks 台账 T1–T6 行状态统一；W-5/W-6/W-8 作为已知设计/边界限制写入报告 §四；W-7 数值改为 `≤9.23e-7`；W-9 刷新 manifest 中本轮更新文件 sha；W-10 变更文档置 `已关闭`（GN-004 已 reviewed）并勾选第 3 章第 6 项；W-11 局限披露到位（无需改）。
- 11:02 T6 闭合：spec/tasks/checklist/doc/note/acceptance/report/manifest 同步完毕，本轮整体**已闭合**。

### (2) 交接状态
- 当前：T0–T6 **全部已闭合**（GN-004 终审 `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee` 警示放行；W-1..W-11 已处置/登记）；本轮整体**已闭合**。
- 剩余未闭合（本轮范围外/待人类）：106 行为批未开始（需另行预注册：Stage1/Stage2 协议、c、随机、停损）；directions 未在 W4A16 重提取（迁移性未证）；最终交付验收权归人类。

### (3) 最终结果
- 终审：GN-004 `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee` **警示放行**（无阻断、无 SOFT_BLOCK；W-1..W-11 已处置/登记）。
- 测试：`tests/test_vllm_steer_ref.py` 8 passed。
- 捕获：124/124（`capture_manifest.json` sha `481ce9129993e116…`；dump 124 npz 81,512,696 B）。
- calib：`calib.json` sha `63182c26ce1d32e0…`；`axis.json` sha `5bd9faf150f54ae3…`；vLLM 表 sha `4b0acfc67ac9646b…`（54,428,271 B）。
- verify：`vllm_steer_verify.json` sha `fab81dd96b52a961…`，`all_pass=true`，verdicts：a/b/c/d/e/f/speculative 全 PASS。
- 包：`vllm_steer_hook.py` sha `20744bbd…`；`vllm_steer_ref.py` `7ca725c3…`；`vllm_steer_calibrate.py` `d4d22b62…`；`vllm_steer_verify.py` `d2a5579c…`；`tests/test_vllm_steer_ref.py` `12b6216d…`（完整 sha 见报告 §一与 manifest）。
- 边界核对：未 promote、106 注册表未动（draft/injectable=0）、未改 `public/`/`vendor/`/strata 引擎/vllm 源文件；`/opt/vv` 仅新增可删 dist-info 两文件。

## 六、Subagent 执行台账

| 阶段标签 | [P]组 | subagent_type | description / purpose | actual agent id（source=`Agent ID:` 系统提示） | 预期产物 | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|---|
| T0-SPEC-GN004 | — | GN-004 | description=GN-004 spec 初审；purpose=spec 三件套交付前闸门（rules-0 §四-8.0） | `1368ce60-c285-4051-9421-588f93d238a8` | spec 初审结论：警示放行（W-1..W-9） | `.trae/specs/vllm-steer-injection/checklist.md` §A | T0 三件套初稿 | 已完成 |
| T0-SPEC-GN004-R2 | — | GN-004 | description=GN-004 spec 复审（W 修订后完整复审）；purpose=判据变更后按 GN-004 要求完整复审 | `47aead47-eabe-4096-af9f-f139814062e4`（previous_id=`1368ce60-c285-4051-9421-588f93d238a8`，retry_count=1，failure_reason=W-1..W-4 判据变更触发完整复审） | spec 复审结论：警示放行（W-new1..3） | `.trae/specs/vllm-steer-injection/checklist.md` §A + `current-note.md` | T0 修订稿（10:20） | 已完成 |
| T1–T6-IMPL | — | 主线程（非subagent） | description=T1–T6 实现/标定/验证/收尾；purpose=交付 vLLM 注入插件与 parity 证据 | 主线程（非subagent） | 插件、calib、verify、测试、报告、锚点 | 本 spec §五 + `.trae/documents/20261227_模块0_vLLM注入插件.md` + `data/reports/motivation_v2/etests/vllm_steer_plugin_report_20261227.md` | 已完成检查点 | 已完成（T1–T6 全部闭合） |
| T6-FINAL-GN004 | — | GN-004 | description=GN-004 终审（交付前）；purpose=交付前独立复核产出与锚点 | `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee`（source=`Agent ID:` 系统提示） | 终审结论：警示放行（无阻断/SOFT_BLOCK；W-1..W-11 已处置/登记） | `.trae/specs/vllm-steer-injection/checklist.md` §F + `current-note.md` | T6 锚点齐全态 | 已完成 |
