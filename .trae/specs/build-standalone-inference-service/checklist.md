# Checklist

- [x] `vendor/strata/PIN.json` 记录 commit；`scripts/build_engine.ps1` 在 WSL 内成功构建 `strata-q4-lite`（`Q4LITE_CUDA_ARCH=86`）与 `strata-q36`，产物落 `build/engine/`，`--help` 可执行（哈希见 `data/reports/acceptance_v4.0.md` §0）
- [x] `data/models/manifest.json` 含 Qwen4 Balanced(22.64GB)/PLE-Q4(11.52GB)/MTP(0.38GB) 与 Qwen3.6 UD-Q4_K_XL(22.85GB) 的 sha256 与来源 URL；校验失败脚本非零退出
- [x] Qwen4 引擎以 pack+PLE+MTP 启动并输出 `READY`；完成一次非流式与一次流式 chat，产出 TTFT 原始记录（`data/reports/engine-qwen4_wsl-20261205-112851.log`）
- [x] Qwen3.6 引擎以 MTP GGUF 启动并输出 `READY`；同上（`data/reports/engine-qwen36_wsl-20261205-135137.log`，服务 :8082）
- [x] `cx_serve` 提供 `/v1/models`、`/v1/chat/completions`（SSE）、`/healthz`、`/v1/metrics/ttft`、`/v1/audit/recent`；OpenAI 兼容字段与 `usage.steer_ack/ttft_breakdown_basis="critical"/restore_calls=0`
- [x] 引擎进程托管：启动/健康/崩溃重启/优雅停机可用；崩溃窗口请求返回 503 结构化错误，不挂死
- [x] `steer` 契约：省略→400；`null`≡关闭；系数类字段→400；`layer_group` 覆写双写审计；DEGRADED 恒等不阻塞
- [x] `STEER` 行 v1 已实现并被引擎解析：units + axis/omega/tau/epsilon 下发成功，审计回传 `p_pre/hit_lo/hit_hi`
- [x] 真注入生效：同 prompt 下 steer on/off 的 logits 或 token 分布差异可测；恒等轮与未改造引擎同形状重放逐 bit 一致
      —— **logits KL 已落盘**（`data/reports/steer_logits_diff.json`）：13 层 × 26 units、vocab 248320、8 个位置；
      prompt 相位 pos0 `KL=0`（注入前严格恒等），decode 相位 pos1–7 `KL=1.9e-7…5.2e-5`、`max|Δlogit|≤3.28`、
      top-1 未翻转（α≈0.0115、τ_qsa≈0.0018，A10 ε=0.05/0.07）。恒等轮逐 bit 一致由 `tests/test_engine_patch.py` 覆盖
- [x] 注入降级：方向缺失 / τ 非法 → 恒等继续、`audit.degraded=true`、对话不中断（实机：30 层请求 → `units=0 / applied=false / degraded=true`、HTTP 200）
- [x] A10 成立：`‖ΔH_final‖_F ≤ ε‖H‖_F`（引擎侧或 CPU 复算）；逐流 Projε / 逐流 cap 被测试拒绝（`build/engine_patch/steer_apply_test` 7 cases + `tests/fixtures/steer_apply_golden.json`）
- [x] vLLM gate：记录 vLLM 版本与对 `qwen4_moe` / `qwen3_5_moe` 的支持结论；`vllm_backend` 可推理或按 gate 回退 Strata（报告写明）
      —— vLLM **0.34.0 已在 WSL 安装**（`/opt/vv`），`ModelRegistry` 含 `Qwen3_5MoeForCausalLM` / `Qwen4ExpForCausalLM`；
      真起服务（dummy 权重）卡在 flashinfer JIT 且随后 WSL 服务崩溃，HTTP 冒烟未完成 → 按 gate 回退 Strata（`data/reports/vllm_gate.json`）
- [x] `scripts/verify_all.ps1` 输出 PASS/FAIL 矩阵：构建、模型校验、Qwen4 chat、Qwen4 steer、Qwen3.6 chat、Qwen3.6 steer、审计恒等式、TTFT 指标（矩阵与逐项证据另见 `data/reports/acceptance_v4.0.md` §1）
- [x] 审计与指标：`audit_logs.jsonl` 真实轮次含五项哈希字段；TTFT p50/p95 可复算；显存/RAM 账本落报告（`data/reports/acceptance_v4.0.md` §3）
- [x] `python -m pytest -q` 全绿（引擎相关测试按环境 skip 需说明原因）；`python -m cx_serve --help` 可用
      —— **507 passed, 0 failed**（19:10）。WSL 升级到 3.0.5.0 后此前 3 个 skip 全部转为通过；构建测试保留“引擎在跑则跳过”的互斥护栏
- [x] 可搬迁：服务/引擎补丁/脚本/配置无绝对路径依赖，可整体复制进 CX-O（例外：`configs/models/qwen36_wsl.yaml` 的 `--native` 指向 WSL 内 `/opt/models/`，见报告 §4-④）
