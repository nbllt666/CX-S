# Tasks

- [x] Task 0: 修订工作目录源文档副本
  - [x] SubTask 0.1: 归档 v3.18 到 `docs/legacy/`
  - [x] SubTask 0.2: 产出 `独立推理服务_Strata双引擎_工程实现文档_v4.0.md`（模型/硬件/引擎/服务/STEER 协议/验收全部重定基，含 D1–D10 处置）

- [x] Task 1: 引擎 vendor 与构建（WSL / CUDA 13.3 / sm_86）
  - [x] SubTask 1.1: `vendor/strata/` pin 指定 commit 克隆源码，记录 commit/branch 到 `vendor/strata/PIN.json`
  - [x] SubTask 1.2: WSL 依赖就绪（cmake / ninja / g++ / libzstd / python3），构建 `strata-q4-lite`：`cmake -S engine/src/q4lite -B build-q4lite -DQ4LITE_CUDA_ARCH=86 -G Ninja` + `cmake --build`
  - [x] SubTask 1.3: 构建 `strata-q36`（engine 根，`-DSTRATA_ENABLE_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86`），确认二进制名与 `--help` 可用
  - [x] SubTask 1.4: `scripts/build_engine.ps1` 一键复现（WSL 路径自动换算、产物落 `build/engine/`）

- [x] Task 2: 模型获取与完整性清单
  - [x] SubTask 2.1: `scripts/fetch_models.py` 下载 Qwen4 `Balanced.strata` / `PLE-Q4.gguf` / `MTP.strata` 与 Qwen3.6 `UD-Q4_K_XL.gguf`
  - [x] SubTask 2.2: Qwen4 按 HF `SHA256SUMS.txt` 校验；Qwen3.6 计算 sha256 并冻结进 `data/models/manifest.json`
  - [x] SubTask 2.3: 断点续传/失败重试；校验失败非零退出并列出文件

- [x] Task 3: 引擎基线推理（真实权重）
  - [x] SubTask 3.1: Qwen4 启动配置（pack + PLE + MTP、双卡 layer split、`--serve`），握手 `READY` 冒烟
  - [x] SubTask 3.2: Qwen3.6 启动配置（MTP GGUF、`strata-q36 --serve`），握手 `READY` 冒烟（2026-12-05 13:51，服务 :8082）
  - [x] SubTask 3.3: `scripts/smoke_engine.py` 走行协议完成一次非流式 chat 与一次流式 chat，产出 TTFT/吞吐原始记录

- [x] Task 4: 独立服务骨架
  - [x] SubTask 4.1: `cx_serve/engine/line_protocol.py`（READY/GEN/T/DONE/STOP/PP 解析、超时、背压）
  - [x] SubTask 4.2: `cx_serve/engine/supervisor.py`（启动/健康/崩溃重启/优雅停机、日志落盘）
  - [x] SubTask 4.3: `cx_serve/backends/strata.py` + `base.py`（`EngineBackend` 接口：start/stop/chat_stream/health/metrics/steer）
  - [x] SubTask 4.4: `cx_serve/app.py`（FastAPI：`/v1/models`、`/v1/chat/completions` SSE、`/healthz`、`/v1/metrics/ttft`、`/v1/audit/recent`）
  - [x] SubTask 4.5: 配置 `configs/models/qwen4.yaml`、`configs/models/qwen36.yaml`、`configs/service.yaml`（端口、超时、重启上限）

- [x] Task 5: steer 契约接入（占位 → 真注入前）
  - [x] SubTask 5.1: 用 `cx_steer.adapter` 解析 `steer`（400 规则 / `layer_group` 覆写 / debug 端点）
  - [x] SubTask 5.2: `cx_serve/steering.py`：compile → `SteerPlan` → 引擎控制行（先发占位 `STEER`，引擎未改造时按 unsupported 降级恒等）
  - [x] SubTask 5.3: `steer_ack` / 审计行接入响应 `usage`；DEGRADED 恒等且不阻塞

- [x] Task 6: 引擎改造——真实注入（`engine_patch/`）
  - [x] SubTask 6.1: 定义 `STEER` 行 v1 schema（JSON line：request_id、units[]、axis/omega/tau/epsilon、audit_out 路径），补协议文档与样例
  - [x] SubTask 6.2: 方向表 / `assistant_axis.<l>` GGUF loader（`max_dirs`、单位化校验、layer 0 零行）
  - [x] SubTask 6.3: `cvec` 路径扩展：逐 unit `compose_step()`（与 `scalar_step.hpp` 同式）+ 堆叠矩阵 Step 7–9 + capping + 收尾 ε
  - [x] SubTask 6.4: 审计缓冲（`1×float p_pre + 2×bool`/unit/token，8B 对齐）+ `DONE` 行回传统计；overflow 不静默
  - [x] SubTask 6.5: 恒等轮同形状逐 bit 一致；无向量/非法 τ 降级恒等；A10 断言
  - [x] SubTask 6.6: 引擎侧 host/device 标量对拍（复用 `cuda/steer_scalar_cuda_test*` 或新增 harness），补丁可重复应用（`engine_patch/apply.ps1`）

- [x] Task 7: vLLM 第二后端（gate）
  - [x] SubTask 7.1: 兼容性 gate：WSL 内 `pip install vllm` 成功（**0.34.0**，`/opt/vv`，torch 2.14.0 + cu13）；`ModelRegistry` 核对：`Qwen3_5MoeForCausalLM` / `Qwen4ExpForCausalLM` 均在册（426 arch）。真起服务时 APIServer 正常、dummy 权重 1.12GiB 载入、FLASH_ATTN 选中，卡在 flashinfer 0.7.3 的 JIT 编译后 WSL 服务崩溃（`E_UNEXPECTED`），未完成 HTTP 冒烟（`data/reports/vllm_gate.json`）
  - [x] SubTask 7.2: `cx_serve/backends/vllm.py`：OpenAI 转发骨架、流式、健康；`steer` 标 "experimental"（`SteerUnsupported`）
  - [x] SubTask 7.3: 推理 parity 冒烟 → 本机未能完成（WSL 崩溃打断）；gate 结论落盘并按 gate 回退 Strata（A12）

- [x] Task 8: 验收脚本与审计闭环
  - [x] SubTask 8.1: `scripts/verify_all.ps1`：构建→模型→双模型 chat→双模型 steer→指标矩阵
  - [x] SubTask 8.2: steer on/off 差异测度 → 引擎新增 `--steer-json`（`--tokens` 模式绑定单元后按 decode 相位注入）+ `--dump-full-logits` 对拍，逐位置 KL/JS/|Δlogit| 落 `data/reports/steer_logits_diff.json`（pos0 KL=0，pos1–7 KL≤5.23e-05、max|Δlogit|≤3.28）
  - [x] SubTask 8.3: 审计恒等式 / A9 / A10 复算；TTFT p50/p95 采样记录（`data/reports/acceptance_v4.0.md` §2、§3）

- [x] Task 9: 测试与工程收尾
  - [x] SubTask 9.1: `tests/test_line_protocol.py`、`tests/test_supervisor.py`、`tests/test_serve_api.py`（mock 引擎 + 真引擎可选 skip）
  - [x] SubTask 9.2: `tests/test_engine_patch.py`（补丁存在性、schema、恒等/A10 静态检查）
  - [x] SubTask 9.3: 全量 `python -m pytest -q` → **507 passed, 0 failed**（19:10）；WSL 升级到 3.0.5.0 后，之前因 WSL 不可用/GPU 占用而 skip 的 3 个用例全部通过
  - [x] SubTask 9.4: 搬迁检查：无绝对路径、配置可覆盖、`vendor/` + `engine_patch/` + `scripts/` 可整体复制进 CX-O（清单见 `data/reports/acceptance_v4.0.md` §6）

# Task Dependencies

- Task 2 与 Task 1 可并行（下载不依赖构建）
- Task 3 依赖 Task 1、Task 2
- Task 4 依赖 Task 3（行协议需真实引擎联调）
- Task 5 依赖 Task 4
- Task 6 依赖 Task 3（引擎可运行）；与 Task 5 可并行推进，但联调依赖 Task 5
- Task 7 依赖 Task 4；与 Task 6 可并行
- Task 8 依赖 Task 5、Task 6、Task 7
- Task 9 依赖 Task 8
