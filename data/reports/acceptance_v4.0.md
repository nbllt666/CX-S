# 独立推理服务 v4.0 验收记录（本机真跑）

生成时间：2026-12-05 13:5x 首验；**2026-12-05 18:2x 增量复核**（真实标定 / A7 / A10 / vLLM parity，见 §1b）　验收对象：`cx_serve` + `cx_steer` + 改造后的 Strata 引擎（vendor pin `f73230db`）

## 0. 环境

| 项 | 值 |
| --- | --- |
| GPU | 2 × RTX 3080 20GB（sm_86），驱动 617.42 |
| OS / CUDA | Windows 11 + WSL2 Ubuntu-24.04（**WSL 3.0.5.0**，kernel 6.18.58.1；验收期从 2.7.10.0 升级）；CUDA toolkit 13.3，g++ 13.3，cmake 3.28 / ninja 1.11 |
| 引擎产物 | `build/engine/strata-q36` sha256 `10ffdc087b24b73a96dcacd22230c292735cab9c372abd3d5884605c9b1b0fcf`（17:30 重建）<br>`build/engine/strata-q4-lite` sha256 `6b9803d98d3888485ca1e4742fca8df01f77b4cdd678a06acbca799a3594bae6`（17:28 重建；13:5x 首验旧值 `362bdc44…` 已失效） |
| 模型 | Qwen3.6-35B-A3B UD-Q4_K_XL（22,853,663,008 B，HF LFS oid 校验）<br>Qwen4-35B-A3B Balanced（22,636,199,936 B）+ PLE-Q4（11,520,226,288 B）+ MTP（375,226,368 B） |

## 1. 验收矩阵（A1–A12）

| 项 | 结论 | 证据 |
| --- | --- | --- |
| A1 构建 | PASS | 两个目标构建成功、`--help` 可执行；哈希见 §0 |
| A2 模型完整性 | PASS | `data/models/manifest.json`；Qwen4 走 HF `SHA256SUMS.txt`，Qwen3.6 走 HF LFS oid（`verified_via=hf_lfs_oid`） |
| A3 Qwen4 推理 | PASS | `data/reports/engine-qwen4_wsl-20261205-112851.log`（非流式 + 流式，STEER_OK / DONE）；TTFT 实测 581.683 ms |
| A4 Qwen3.6 推理 | PASS | `data/reports/engine-qwen36_wsl-20261205-135137.log`；恒等轮 TTFT 225.186 ms，带 steer 轮 409.448 ms |
| A5 服务契约 | PASS | 实机 `/v1/models`、`/healthz`、`/v1/chat/completions`(SSE)、`/v1/metrics/ttft`、`/v1/audit/recent`；`usage.steer_ack/ttft_breakdown_basis="critical"/restore_calls=0`；`ttft_breakdown_ms` 三项加总=TTFT。单测 `tests/test_serve_api.py`、`tests/test_line_protocol.py` |
| A6 托管 | PASS | `EngineSupervisor`（READY 超时 900 s、`restart_max=3`、崩溃窗口 503 结构化错误）；实机 `healthz.engine.extra.attempts/restarts` 可见；`tests/test_engine_supervisor*.py` |
| A7 恒等 | PASS | 改造版 vs pin `f73230d` 未改造版：同 prompt（14 token + 8 步 decode）logits **字节相同**（sha256 `186f7525…`，7,946,240 B）；`data/reports/gate_identity_bitwise.json`；恒等轮 `identity_ok=true` |
| A8 真注入 | PASS（demo 标定，历史值） | logits 对拍（`data/reports/steer_logits_diff.json`，demo 方向）：13 层 × 26 units，pos0 `KL=0`、decode pos1–7 `KL≤5.23e-5`、`max|Δlogit|≤3.28`；引擎审计 q36 `injected_layers=104/samples=208/inject_failures=0`、q4lite `14/28`。真实标定值见 §1b |
| A9 降级 | PASS | 实机：30 层 steer 请求被编译为 0 单元 → HTTP 200、`applied=false`、`degraded=true`，对话不中断（`audit/recent` 中 request 90035 行） |
| A10 范数上界 | PASS（引擎 + 离线复算） | `build/engine_patch/steer_apply_test`（GPU 对拍 7 cases，`STEER_APPLY_TEST_PASS n_cases=7`）、golden `tests/fixtures/steer_apply_golden.json`；`data/reports/a10_norm_check.json`（**口径：离线按 kernel `compose_step` 逐步复算，不启服务**）：124 行全 PASS；α=0.221 下 `max‖ΔH_final‖/‖H‖ = 0.00935`、λ∈[0.0662, 0.0698]（cap 生效），λ 前最大比值 0.1413；覆盖仅 layer 31 / QSA / 2 units（GDN 的 ε=0.05 未被此次请求行使） |
| A11 审计恒等式 | PASS | `sat = neg+pos+both`、`pos_upper = pos + both` 由单测覆盖；实机审计字段齐全（`clamp_hit_*`、`audit_truncated=false`） |
| A12 双引擎 gate | PASS（架构/接口 parity） | `data/reports/vllm_gate.json` + `vllm_serve.log`：`VLLM_USE_FLASHINFER_SAMPLER=0` + `--enforce-eager` + `--load-format dummy` 起 `vllm serve`，`/v1/models` 200（`qwen3.6:35a3b`）、`/v1/chat/completions` 200（8 tokens）；dummy 权重，真实推理与残差注入仍只在 Strata；vLLM 无注入接口 → `SteerUnsupported` → 服务恒等降级 |

## 1b. 真实标定（P3，2026-12-05 17:0x）

| 项 | 结论 | 证据 |
| --- | --- | --- |
| probe 采集 | 124 条（axis_p/n 24+24、neutral 16、pnav 6+6、valence/calm/focus 各 8+8），8,188 token；**en 侧 12 对共用同一条 user turn → assistant 正极有效输入 13 条** | `data/generated/probes_qwen36/probe_manifest.json`（数据集 id/revision/条数/sha256） |
| 残差导出 | `residual_dumps 124 ok, 0 failed`；每条 `[40][token][2048]` f32，共 2.5 GiB；**CPU 专家池导致同 prompt 两次 dump 有 0.5%–7% 相对差（非逐 bit 可复现，已在 README §5.3 披露）** | `data/reports/probe_qwen36.log`、`data/generated/calib_dump_qwen36/` |
| 离线标定（全层） | **39 层**（1..39）`p̄/σ/‖h‖`；`τ_gdn=2.2953`、`τ_qsa=4.6739`；可分性 `d'` 2.6–3.4、AUC 0.95–0.99；`compat.chat_template_sha256=1b836156…`、`compat_sha256=5549305…` | `data/generated/calib_qwen36/report.json` |
| 服务复测（:8088） | `applied=true`、`units=2`、`degraded=false`、`inject_failures=0`；三次 run：16:55（`15/30`）、18:12（`11/22`）、18:31（全层标定 + `alpha_norm=0.05`，含 layer 10 请求成功） | `data/reports/engine-qwen36_wsl-20261205-{165513,181218,183024}.log`、`cx_serve_q36_calib*.log` |
| 真实方向 logits 对拍 | pos0 逐 bit 相同；decode `KL ≤ 3.29e-6`（α=0.053）；**加大到 α=0.221 后 `KL ≤ 4.96e-6`、`JS ≤ 1.19e-6`、`max|Δlogit| ≤ 0.81`、top-1 0/8** | `data/reports/steer_logits_diff_real.json`、`…_amp.json` |
| 残差可复现性排查 | 同 prompt ×4 的逐层差值 1.15–2.26（绝对），跨进程/不同线程数逐对差值完全一致 → 专家槽位（GPU/CPU）累加顺序，不是线程抖动 | `data/reports/dump_determinism.json`、`calib_dump_det{,_pool1}/` |

## 2. 真机数字（2026-12-05 13:50–13:54，q36 服务 :8082）

| 轮次 | steer | 结果 |
| --- | --- | --- |
| identity | `null` | 200，`applied=false`，`degraded=false`，TTFT 225.186 ms，`restore_calls=0` |
| steer（layer 31 / `valence_pos`） | on，agent 1 / preset v12 | 200，`applied=true`、`units=2`、`layers=1`、`kappa=0.8`、`device_flag=true`、TTFT 409.448 ms |
| steer on/off 差分 | 同 prompt、`temperature=0`、96 token | 文本逐字相同；logits 逐位置 KL 见 §4-② 与 `data/reports/steer_logits_diff.json` |

引擎侧（`engine-qwen36_wsl-20261205-135137.log`）：

```
>> STEER {"v":1,"request_id":1,"enabled":true,"n_streams":1,"hidden":2048,"epsilon":[0.05,0.07],"units":[...2...]}
<< STEER_OK {"request_id":1,"units":2,"loaded_dirs":2}
<< INFO steer_audit {"request_id":1,"enabled":true,"units":2,"loaded_dirs":2,"injected_layers":15,
     "tokens":15,"samples":30,"clamp_hit_neg":0,"clamp_hit_pos":0,"clamp_hit_both":0,"clamp_hit_sat":0,
     "clamp_hit_pos_upper":0,"audit_truncated":false,"audit_overflow_tokens":0,"identity_ok":true,
     "message":"","inject_failures":0}
```

## 3. 资源账本（引擎 READY、空闲）

| 项 | 实测 |
| --- | --- |
| GPU0 显存 | 16,129 MiB / 20,480 MiB（q36 实际落在 GPU0） |
| GPU1 显存 | 6,476 MiB / 20,480 MiB（他方 Hyper-V 虚拟机占用，本服务未使用） |
| 引擎进程 RSS（WSL 内） | 43,954,148 KiB ≈ 41.9 GiB |
| WSL 内存 | total 62.8 GiB / used 25.0 GiB / buff-cache 46.5 GiB |
| 加载耗时 | GGUF 从 ext4 读取：dense 8.1 s；服务从进程启动到 READY ≈ 50 s（从 `/mnt/c` 读取时 dense 需 38–50 s 且不稳定） |

## 4. 已知限制与处置

① **q36 的 `--mtp > 0` 不注入**：注入只在 decode（单 token forward）相位生效，MTP 推测解码的 verify 窗口按契约不注入。带 steer 的请求必须 `--mtp 0`（引擎会打一行 stderr 提示），否则 `injected_layers=0`。`configs/models/qwen36_wsl.yaml` 已固定 `--mtp 0`。

② **demo 系数下的文本级差异不可见，但 logits 差异可测**：`configs/demo_coeffs.json` 的 `valence_pos` 取 α≈0.0115、layer 31 的 τ_qsa≈0.0018（A10 ε=0.05/0.07）。引擎新增 `--steer-json`（`--tokens` 模式绑单元、decode 相位注入）后做 logits 对拍：13 个已标定层 × `valence_pos`（26 units）、vocab 248320、8 个位置，结果见 `data/reports/steer_logits_diff.json` —— prompt 相位 pos0 `KL = 0.0`（注入前严格恒等，同时证明确定性），decode 相位 pos1–7 `KL = 1.9e-7 … 5.23e-5`、`JS ≤ 1.12e-5`、`max|Δlogit| ≤ 3.28`，top-1 未翻转（0/8）。即：注入真实改变 logits，幅度受 ε 上界约束而不改贪婪判决。

③ **多层 steer 必须只用已标定层**：`data/generated/demo_qwen36/calib.json` 只为 13 个层（23/24/26/27/28/30/31/32/34/35/36/38/39）提供 p̄/h_norm/σ。请求里出现任一未标定层 → 编译期 `ContractError` → 按 A9 整轮恒等（`units=0 / degraded=true`，HTTP 200）。这不是缺陷，是“calib 不全 + 编译失败整轮降级”的契约行为；只用已标定层时 13 层同向可正常编译（26 units）。

④ **`/mnt/c` 的 9p 读取会让 WSL 整机崩溃**（已处置）：从 `/mnt/c` 流式读 22.85 GB 期间，`wslservice.exe` / `wslhost.exe` 以 `0xc00000fd`（STATUS_STACK_OVERFLOW）崩溃、WSL 重启，表现为引擎“静默退出 / exit 1”。证据：Windows 应用日志 13:17:04–13:17:30 的 1000/1001 事件；`dmesg` 不洁关机记录。处置两步：① 模型复制到 WSL ext4（`/opt/models/`）；② **WSL 从 2.7.10.0 升级到 3.0.5.0**（kernel 6.18.58.1，MSIX 经 UAC 安装；`wsl --update` 的微软渠道在本机不认代理、无进展）。升级后回归：服务 READY、带 steer 的 chat `applied=true / units=2 / degraded=false / TTFT 437.6 ms`，引擎 `injected_layers=15 / samples=30 / inject_failures=0 / identity_ok=true`；全量 `pytest` **507 passed**（此前 504 passed + 3 skipped 的 skip 全部源于 WSL 不可用）。

⑤ **`--gpu` 对 q36 无效**：引擎仍在 GPU0（见 §3）。多卡调度需另配 `CUDA_VISIBLE_DEVICES`。

⑥ **生产形态**：上述 `wsl.exe` 包装只是本机联调；正式部署应在 Linux 上直接以进程方式托管引擎（`exe` 指向引擎二进制，无 `wsl.exe` 层）。

## 5. 复现命令

```powershell
# 1) 模型进 ext4（一次）
wsl.exe -d Ubuntu-24.04 -u root -- mkdir -p /opt/models
wsl.exe -d Ubuntu-24.04 -u root -- cp /mnt/c/CX-S/data/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf /opt/models/

# 2) 服务（q36，steer 需 --mtp 0，已在模型档里）
python -m cx_serve --model-config configs/models/qwen36_wsl.yaml --port 8082 `
  --steer-dir data/generated/demo_qwen36 --presets data/generated/demo_qwen36/presets.json `
  --coeffs configs/demo_coeffs.json

# 3) 一轮带 steer 的 chat（PowerShell，注意 -NoProxy）
$body = @{ model='qwen3.6:35a3b'; messages=@(@{role='user';content='用一句话介绍你自己'}); max_tokens=16; temperature=0;
  steer=@{ request_id=90032; agent_id=1; preset_version=12; enabled=$true; layers=@(@{layer=31; dirs=@(@{id='valence_pos'})}) } } | ConvertTo-Json -Depth 8
Invoke-RestMethod http://127.0.0.1:8082/v1/chat/completions -Method Post -ContentType 'application/json; charset=utf-8' `
  -Body ([Text.Encoding]::UTF8.GetBytes($body)) -NoProxy | % { $_.usage.steer_ack }
```

## 6. 搬迁清单（→ CX-O）

整体复制、无绝对路径硬编码：

| 目录/文件 | 说明 |
| --- | --- |
| `cx_serve/`、`cx_steer/`、`include/cx_steer/` | 服务与契约层 |
| `vendor/strata/`（含 `PIN.json`） | 已打过 STEER 补丁的引擎源码 |
| `engine_patch/`（`apply.ps1` / `engine_vendor.diff` / `STEER_PROTOCOL.md`） | 可重复应用补丁 |
| `configs/`（`service.yaml`、`models/*.yaml`、`presets.json`、`demo_coeffs.json`） | 路径均相对仓库根 |
| `scripts/`（`build_engine.ps1`、`wsl_build.sh`、`fetch_models.py`、`smoke_engine.py`、`verify_all.ps1`） | 构建/取模型/冒烟 |
| `tools/make_steer_vectors.py`、`data/generated/` | 方向表与演示产物 |
| `tests/` | 含引擎补丁与真机集成测试 |

搬迁时需替换的本机专属项：`configs/models/*_wsl.yaml`（`exe` = `wsl.exe` 包装、`/opt/models/` 路径）→ 生产在 Linux 上直接把 `exe` 指向引擎二进制、`--native` 指向本地模型路径；`data/models/` 权重不进仓库，用 `scripts/fetch_models.py` 重新取。
