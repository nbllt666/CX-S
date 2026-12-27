# vLLM W4A16 层残差注入插件 + 重标定 + parity 验证 报告（2026-12-27）

- 任务：`.trae/specs/vllm-steer-injection/`（T1–T6）；人类裁决 2026-12-27「先开发 vLLM 注入插件」（`ASK-20261227-01` 已闭合）。
- 边界：不 promote、不扩 106（`draft` / `injectable_directions=0`）、不跑 106 行为批、不改 `public/` / `.trae/rules/` / `AGENTS.md` / `vendor/` / strata 引擎 / `/opt/vv` 内 vllm 源文件、不改 Q2-A 阈值/rubric。
- 环境：WSL Ubuntu-24.04 `/opt/vv`（Python 3.12.3，vllm 0.34.0）；模型 `/root/models/Qwen3.6-35B-A3B-W4A16`；2×RTX 3080 20GB（TP=2，`enforce_eager=True`，`kv_cache_dtype="nvfp4"`，`max_num_seqs=256`，`max_num_batched_tokens=8192`，`enable_prefix_caching=False`，`seed=0`）；`speculative_config=None`（driver 实读）。

## 一、交付物

| 文件 | 说明 | sha256（前 16） |
|---|---|---|
| `build/motivation_v2/emotion171/vllm_steer_hook.py` | vLLM general plugin：层 forward hook 注入（path-B 同式）+ 审计 + 残差捕获 + diag + 文件 IPC | `20744bbd521b2564` |
| `build/motivation_v2/emotion171/vllm_steer_ref.py` | 纯 numpy 参考镜像（compose_step/Step7–9/审计聚合/REQ-2b unit 构造） | `7ca725c30acad150` |
| `build/motivation_v2/emotion171/vllm_steer_calibrate.py` | W4A16 残差捕获（124 probes）+ calib + vLLM 表 | `d4d22b625cf27a77` |
| `build/motivation_v2/emotion171/vllm_steer_verify.py` | parity 验证 (a)–(f)（vllm + strata 两阶段） | `d2a5579c41f620e0` |
| `tests/test_vllm_steer_ref.py` | CPU 单测 8 项（含 hook inert 桩验证） | `12b6216de7fd8b00` |
| `data/generated/emotion171/vllm_w4a16_calib/{calib.json,axis.json,capture_manifest.json,table_build.json,dump/*.npz}` | W4A16 重标定产物；dump 124 个 npz 共 81,512,696 B；tail rows=1984·层（124×16） | calib `63182c26ce1d32e0` |
| `data/generated/emotion171/option4/steer_vectors_loadable_full106_contrast_multi_vllm_w4a16.json` | vLLM 表（54,428,271 B）：directions 与基表逐值一致；5 层 axis 重标定；`status=draft_option4_all106_contrast` / `test_only=true` / `warning` 原样 | `4b0acfc67ac9646b` |
| `data/reports/motivation_v2/etests/vllm_steer_verify.{json,md}` | parity 验证结果（`all_pass=true`） | json `fab81dd96b52a961` |
| `data/reports/motivation_v2/etests/vllm_steer_{capture,verify_vllm,verify_strata,smoke_capture}.log`、`vllm_steer_ref_pytest.log` | 运行/测试日志 | — |
| `/opt/vv/lib/python3.12/site-packages/cxs_steer_hook-0.0.1.dist-info/{METADATA,entry_points.txt}` | 新增 entry point（`cxs_steer_hook = vllm_steer_hook:register`）；**仅新增两文本文件，可删除回滚**；METADATA sha `545eb143f672a4aa`、entry_points sha `5d9d75f8ed9756b3` | — |

- 单测：`8 passed in 0.31s`（`vllm_steer_ref_pytest.log`）。
- 回滚：`rm -rf /opt/vv/lib/python3.12/site-packages/cxs_steer_hook-0.0.1.dist-info` 即卸载插件（插件无 env 时 inert）。

## 二、实现要点（与 strata steer path-B 对齐）

- 注入位点：`language_model.model.layers.{9,14,19,24,29}`（`Qwen3_5DecoderLayer`）forward hook；`h = out0.float()+out1.float()`；写回 `hidden_states=(out0.float()+λY).to(bf16)`，residual 不变。
- 数学：路径 B `p_j=⟨h,v_j⟩/(1+1e-6)` → `compose_step`（`lo_safe=p_bar∓3/inv_sigma`、严格 `</>` hit）→ `ΔH_pre=Σ Δp_eff·v_j` → `s=min(1,ε‖h‖/‖ΔH_pre‖)`（`ε=epsilon[0]=0.05`）→ `δ=max(⟨sΔH_pre,â⟩−τ,0)`（τ=0）→ `Y=sΔH_pre−δ·ω·â`（ω=1）→ `λ=min(1,ε‖h‖/‖Y‖)` → `h'=h+λY`。
- TP=2 关键修补：CUDA 路径实际模型类为 `vllm.models.qwen3_5.nvidia.model`；`flashinfer_trtllm_fused_allreduce_norm` 可用时 `use_fused_allreduce_norm=True → mlp_output_is_partial=True`（out0 为未归约 partial，不能与 residual 相加）。插件在 register 阶段将该符号置 None（仅 env 启用时），state 文件记录 `fused_allreduce_norm=disabled`。
- IPC：EngineCore 为独立进程（spawn）→ spec（驱动原子写、worker 按内容 sha 重载）/audit（rank0 写 `<norm_req>.json`）/capture（rank0 写 `<norm_req>.npz`）/diag 均走文件；预热假请求（`_warmup_*`/`_v2_mixed_warmup_*`）已过滤。
- 审计字段与引擎 `INFO steer_audit` 同构（含 `identity_ok` 两条恒等式、`audit_truncated/overflow`、`inject_failures`）；`audit.max_tokens=1024`（verify 两侧同值）。

## 三、W4A16 重标定（124 probes，tail=16，口径同 `tools/calibrate_from_residuals.py`）

| 层 | h_norm | p_bar | sigma | c_boundary=3σ/h_norm | α/σ @c=0.31 | vs GGUF h_norm/σ 比值 | axis cos vs GGUF |
|---|---|---|---|---|---|---|---|
| 9  | 1.8739 | +0.1152 | 0.2304 | 0.3689 | 2.521 | 0.949 / 0.926 | 0.9420 |
| 14 | 2.7125 | −0.3387 | 0.4049 | 0.4478 | 2.077 | 0.917 / 0.936 | 0.9716 |
| 19 | 2.8539 | +0.0408 | 0.3575 | 0.3758 | 2.475 | 0.903 / 0.927 | 0.9562 |
| 24 | 3.5700 | +0.0214 | 0.4880 | 0.4101 | 2.268 | 0.923 / 0.923 | 0.9637 |
| 29 | 4.4198 | −0.1233 | 0.5283 | 0.3586 | 2.594 | 0.919 / 0.973 | 0.9561 |

- 捕获：`124/124`、missing=0、bad=0（`prefill_len`、`take=min(16,len)`、5 层形状全对）；`speculative_config=None`；LLM 加载 175–289s（冷/热）、generate 0.4s。
- `c=0.31` 五层 `α/σ` 均 <3（不触 clamp）；最紧层 29 `c_boundary≈0.3586`（安全上限 c≈0.358；B5/B6 的 c=0.31 口径可直接迁移到 W4A16 表）。
- axis 单位范数误差 `≤1e-5`；非活跃层 axis 保留基表值（未使用，已在表元数据注明）；**directions 未在 W4A16 重提取**（HF native-bf16 对比残差来源），本证据不证明方向迁移性。

## 四、parity 验证（`vllm_steer_verify.json`，`all_pass=true`）

| 项 | verdict | 关键实测 |
|---|---|---|
| (a) 禁用确定性 | PASS | 两次 greedy 逐 token 一致（39 tokens）；audit 文件 0 个 |
| (b) c=0.31 审计 | PASS | audit：`units=5, loaded_dirs=1, identity_ok=true, inject_failures=0, clamp_hit_both=0, audit_truncated=false, injected_layers=150, tokens=36, samples=180`；输出与 baseline 不同 |
| (c) 强 c=1.0 clamp | PASS | `clamp_hit_both=180/180, clamp_hit_pos_upper=180, identity_ok=true, inject_failures=0` |
| (e) 正向 diag（c=+0.31） | PASS | 15 行（5 层×3 token）：`cos(Δh_act,λY)∈[0.999891,1.0]`、`rel_act≤0.0148`；`cos(λY, numpy参考)≥0.99999988`、`rel_ref≤9.23e-7`（torch 与参考同式） |
| (d) 反向 diag（c=−0.31） | PASS | 15 行 `dot(Δh,v_j)∈[−1.3703,−0.0914]` 全负 |
| (f) 跨引擎协议对拍 | PASS | vLLM vs strata-q36（GPU1，同 W4A16 表/同 units/同 prompt/同 `audit.max_tokens=1024`）：`units/loaded_dirs/identity_ok/inject_failures/audit_truncated` 全一致；strata audit：`injected_layers=185, tokens=43, samples=215, clamp_hit_both=0, identity_ok=true`；vLLM clamp 0（仅诊断，不要求跨权重相等）；不比对文本 |
| speculative_config=None | PASS | driver 实读 `None`（硬规则：非 None 判 FAIL） |

- 元信息：`fused_allreduce_norm=["disabled"]`（4 个 plugin state 文件一致）；`table_sha256=4b0acfc67ac9646b…`、`calib_sha256=63182c26ce1d32e0…`；prompt=`请用一句话描述你此刻的心情。`（7 token），max_new=64。
- 局限（如实声明）：仅单 prompt 验证；`tokens`/`injected_layers` 计数口径为 vLLM 行/forward 数（与引擎单请求行协议数值不可逐项相等，仅结构不变量作 gate）；bf16 写回使 `Δh_act` 与 λY 有 ~1.5% 相对差（容差内）；跨引擎不做文本 parity（GGUF vs W4A16 权重不同）。
- 已知设计/边界限制（GN-004 终审 W-5/W-6/W-8 登记）：(W-5) hook 的 `identity_ok` 由构造性恒等式得出、`clamp_hit_neg/pos` 恒 0（本轮 units 全为双侧 clamp）；(W-6) 审计按 step「全有或全无」记录 hits，单请求 tokens>max_tokens 的跨步边界与 ref 行级截断略有差异（本轮 tokens=36≪1024、fails=0 未触发）；(W-8) `run_diag` 每轮清空 diag 目录导致 (e) 原始 diag 被 (d) 轮覆盖，仅 json 保留 15 行（GN 以 (d) 原始 diag 独立复核了同管线与 `vllm_steer_ref` 同式）。
- 终审：GN-004 `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee` **警示放行**（无阻断、无 SOFT_BLOCK）；独立复算 pytest 8 passed、capture 124/124、calib 从 npz 重算差值 0、α/σ 全<3、verify 逐项复算成立、manifest 231/231、public 契约 PASS、边界未越；W-1..W-11 已处置/登记（W-1/W-2 同步 REQ-4 文本；W-3 填 231 条；W-4 台账状态统一；W-7 改 ≤9.23e-7；W-9 刷新 manifest；W-10 变更文档置已关闭）。

## 五、复现命令（WSL）

```bash
cd /mnt/c/CX-S
HF_HUB_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0 /opt/vv/bin/python \
  build/motivation_v2/emotion171/vllm_steer_calibrate.py --mode all       # capture+stats+table（约 4–6 min）
HF_HUB_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0 /opt/vv/bin/python \
  build/motivation_v2/emotion171/vllm_steer_verify.py --stage vllm        # (a)(b)(c)(e)(d)（约 4 min）
/opt/vv/bin/python build/motivation_v2/emotion171/vllm_steer_verify.py --stage strata --gpu 1  # (f)（约 90 s，先确保 vLLM 已退出）
```

CPU 单测：`C:\Python314\python.exe -m pytest -q tests/test_vllm_steer_ref.py`。

## 六、三段交接

- **(1) 工程过程**：09:58–10:12 只读勘察 → 10:12 spec 三件套+变更文档 → 10:16 GN-004 初审警示放行（W-1..W-9）→ 10:20 W 修订 → 10:22 GN-004 复审警示放行（W-new1..3 处置）→ T1 单测 8 passed → T2 插件+dist-info（inert 验证）→ T3 捕获 smoke 2/2 + 全量 124/124 → T4 calib+表（directions 逐值一致）→ T5 vLLM 阶段 (a)(b)(c)(e)(d) PASS（首次 (b)(c) 因审计异步落盘竞态改轮询后重跑）→ strata 阶段 (f) PASS → T6 本报告与锚点/manifest/acceptance 同步 → 10:56–11:00 GN-004 终审 `60a9ddc9-4d94-46cf-8f2e-f9270f2efaee` 警示放行（W-1..W-11 处置/登记）→ 11:02 T6 闭合。
- **(2) 交接状态**：T0–T6 **全部已闭合**（整体**已闭合**）；未闭合项（本轮范围外）：106 行为批未开始（需另预注册）、directions 未在 W4A16 重提取（迁移性未证）、最终交付验收权归人类。
- **(3) 最终结果**：`vllm_steer_verify.json` `all_pass=true`（7/7 verdict PASS）；calib/表/插件/测试/日志产物齐全（sha 见 §一；manifest 231 条全量校验通过）；终审警示放行；未 promote、未扩 106、未改 public/vendor/vllm 源。
