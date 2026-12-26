# CX-S · 独立推理服务（Strata 双引擎 + 动机注入）

面向 `Qwen3.6-35B-A3B` / `Qwen4-35B-A3B` 的**独立推理服务**：Strata 引擎 + OpenAI 兼容 HTTP 层 + 逐层残差注入（STEER v1）。
不是框架适配层，注入真的跑在引擎的 CUDA 内核里。

```
HTTP 客户端 ──► cx_serve（FastAPI / OpenAI 兼容 / 审计）
                  │  行协议：READY / GEN / T / DONE / STEER / STEER_OK
                  ▼
             vendor/strata（改造后的引擎：q36 与 q4lite 两条驱动）
                  │  decode 相位逐层注入：x += compose_step(α, g, p̄, σ, clamp)
                  ▼
             RTX 3080 20G ×2（sm_86）
```

| 组件 | 角色 |
| --- | --- |
| `cx_serve/` | OpenAI 兼容服务：`/v1/chat/completions`(SSE)、引擎托管、steer 编排、审计与 TTFT |
| `cx_steer/` | 契约层：`steer` 解析、系数合成、单精度 `compose_step`、A10 上界、审计行 |
| `vendor/strata/` | 引擎源码（pin `f73230db`），已打 STEER 补丁 |
| `engine_patch/` | 补丁制品：`STEER_PROTOCOL.md`、`engine_vendor.diff`、`apply.ps1` |

---

## 1. 支持范围

| 项 | 结论 |
| --- | --- |
| 模型 | `qwen3.6:35a3b`（30 层 GDN + 10 层 full attn，256 专家 top-8，ctx 262144）、`qwen4:35a3b`（同层型，另加 `hc_count=4`、PLE@layer2、ngram 10M、ctx 1048576） |
| 注入 | decode 相位、逐层残差、STEER v1；单 session；恒等/降级契约 |
| 不注入 | MTP 推测解码的 **verify 窗口**（带 steer 的请求须 `--mtp 0`）、prompt/prefill 相位 |
| 第二后端 | vLLM 0.34.0 已核对架构（`Qwen3_5MoeForCausalLM` / `Qwen4ExpForCausalLM`），**无公开残差注入接口** → `SteerUnsupported` → 服务恒等降级 |

## 2. 目录

```
AGENTS.md          AI 协同全局入口（优先级/上下文保留/依赖边界/项目硬约定）
public/            三层契约（schema / interface_stub / config_template）+ BASELINE.json（只读基线）
cx_calib/          独立标定服务（:8090）：作业、probe、注册、激活、报告
cx_serve/          HTTP 层、引擎托管、后端（strata / vllm）、steering 编排
cx_steer/          契约库：adapter / compiler / scalar_step / audit / replay / presets
include/cx_steer/  引擎与 Python 共用的唯一数值头 scalar_step.hpp
vendor/strata/     引擎源码（含 engine/src/steer/*：协议、方向表、注入核）
engine_patch/      补丁复现：STEER_PROTOCOL.md（§7 协议 / §10 注入点）、apply.ps1、diff
configs/           service.yaml、models/*.yaml（含 *_wsl.yaml 本机联调档）、demo_coeffs.json
scripts/           fetch_models.py、build_engine.ps1、wsl_build.sh、smoke_engine.py、verify_all.ps1
tools/             方向表生成、离线标定、logits 矩阵、public 契约自检
data/models/       权重与 manifest.json；tokenizer_qwen36 / tokenizer_qwen4
data/generated/    方向表、标定、配对、回放、presets（demo / demo_qwen36）
data/reports/      验收报告、引擎日志、审计 jsonl、vLLM gate
docs/              仅 legacy 存档（v3.18）；现行 v4.0 在仓库根
tests/             613 项（契约、协议、补丁静态检查、真机集成；610 passed + 3 skip）
```

## 3. 仓库结构与运行环境

### 3.1 运行环境

| 项 | 本机实测 | 说明 |
| --- | --- | --- |
| 宿主 OS / Shell | Windows + PowerShell 7 | 启动脚本 `start-all.ps1` / `deploy.ps1` 均在宿主机跑 |
| 引擎宿主 | WSL2 + CUDA 13.3 | 引擎以子进程 + 行协议交互；权重必须放 WSL ext4（`/opt/models/`），放 `/mnt/c`（9p）会把服务读崩 |
| Python（CX-S） | **3.14.4** | `pyproject.toml` 声明 `requires-python >= 3.11`；`cx_steer` 契约层与 `cx_serve` 均跑此解释器 |
| Python（CX-O） | **3.13.9** | 便携 venv 目录名为 `py311`（历史命名，`pyvenv.cfg` 实际 `version = 3.13.9`） |
| GPU | **RTX 3080 20G × 2**（sm_86） | 单卡串行标定（`max_jobs=1`，probe 期间在线推理不可用）；多卡用 `CUDA_VISIBLE_DEVICES`，`--gpu` 对 q36 不生效 |
| 显存口径 | 20 GB / 卡 | 35B-A3B 走 Q4 权重 + CPU 专家池（`--expert-vram 8`） |

### 3.2 体积与提交边界

| 目录 | 占用（2026-12-13 实测） | 是否入库 |
| --- | --- | --- |
| `data/models/` | ≈121 GB（权重 + tokenizer + `manifest.json`） | **否** — 克隆后必须 `python scripts/fetch_models.py` 重取 |
| `data/generated/` | ≈4.3 GB（标定 dump / 方向产物 / token 级张量） | 否 — 按 [`docs/repo_hygiene.md`](docs/repo_hygiene.md) §4.3 重新标定 |
| `data/reports/` | ≈69 MB（验收与实验报告、审计 jsonl） | 报告保留；`*.log/*.err/*.out` 忽略 |
| `build/` | ≈0.65 GB（引擎二进制 + 实验中间态） | 否 — `scripts/build_engine.ps1` 重建 |
| `vendor/` | ≈0.36 GB（上游 `strata` 源码，pin `f73230db`） | 否（`vendor/strata/` 自带 `.git`） |
| `dist/` | ≈0.23 GB（`CX-S-quickstart.zip`） | 否 |
| `public/` | ≈0.2 MB（三层契约 + `BASELINE.json`） | 是（只读，变更走 `s0601`） |

- **模型权重不入库**：新机只有源码时引擎无法启动，先跑 `python scripts/fetch_models.py`（约 57 GB，含断点续传与 SHA256 校验）或 `.\deploy.ps1 model-copy -ModelFile <已有权重>`。
- 大目录明细、缓存清理命令、生成物恢复顺序：[`docs/repo_hygiene.md`](docs/repo_hygiene.md)。
- 编码与缩进约定见根目录 `.editorconfig`：UTF-8 / LF；Python 4 空格，TS·JSON 2 空格，Markdown 保留行尾空格。

## 4. 快速开始（WSL2 + CUDA 13.3 + Python ≥3.11）

> **快速部署包**：`dist/CX-S-quickstart.zip`（源码 + 已构建 q36 引擎 + tokenizer + `serene` 示例方向 + 一键脚本，约 232 MB；**不含 22.85 GB 模型权重**）。
> 解压后依次执行 `.\deploy.ps1 install` → `.\deploy.ps1 model-download`（或 `model-copy -ModelFile <已有权重>`）→ `.\start-all.bat`；也可双击 `deploy.bat`。
> 详见 [DEPLOY_QUICKSTART.md](DEPLOY_QUICKSTART.md)。重新制作：`.\package.ps1`。

```powershell
pip install -e ".[dev]"                                   # 1. 依赖（安装的是 cx_steer；cx_serve 从仓库根按 cwd 导入）
python scripts/fetch_models.py                            # 2. 取权重（~57GB，含断点续传与校验）
powershell -File scripts/build_engine.ps1                 # 3. 构建两个引擎 → build/engine/
python tools/make_steer_vectors.py --model qwen3.6:35a3b --slots 16 --out data/generated/demo_qwen36/steer_vectors.json

# 4. 起服务（本机联调档：q36 引擎，steer 需 --mtp 0，模型已放 WSL ext4）
python -m cx_serve --model-config configs/models/qwen36_wsl.yaml --port 8082 `
  --steer-dir data/generated/demo_qwen36 --presets data/generated/demo_qwen36/presets.json `
  --coeffs configs/demo_coeffs.json
```

一轮带注入的对话（`steer` 必须**顶层**显式下发）：

```powershell
$body = @{
  model = 'qwen3.6:35a3b'
  messages = @(@{ role = 'user'; content = '用一句话介绍你自己' })
  max_tokens = 16; temperature = 0
  steer = @{ request_id = 90032; agent_id = 1; preset_version = 12; enabled = $true
             layers = @(@{ layer = 31; dirs = @(@{ id = 'valence_pos' }) }) }
} | ConvertTo-Json -Depth 8
Invoke-RestMethod http://127.0.0.1:8082/v1/chat/completions -Method Post `
  -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body)) -NoProxy
# → usage.steer_ack = {applied:true, units:2, layers:1, kappa:0.8, device_flag:true, dir_registry_sha256:…}
```

> `Invoke-RestMethod` 会走系统代理，本机请加 `-NoProxy`（否则 404 来自代理）。

## 5. 服务契约（摘要）

| 端点 | 说明 |
| --- | --- |
| `GET /v1/models` | 模型卡（`qwen3.6:35a3b` / `qwen4:35a3b`） |
| `POST /v1/chat/completions` | OpenAI 兼容；`stream=true` 走 SSE；`steer` 顶层**必填** |
| `GET /healthz` | `status/engine.state/state_epoch/compat_sha256` |
| `GET /v1/metrics/ttft` | TTFT p50/p95 采样 |
| `GET /v1/audit/recent` | 最近审计行（五项哈希 + `steer_ack` + 分项 TTFT） |
| `POST /v1/debug/steer` | 仅 `debug_mode=true` 注册；可用 `coeff_override` |

`steer` 规则（写死）：省略 → 400；`null` ≡ 关闭；系数类字段（`alpha_norm/g_raw/g/kappa/mode/k_add/opposite…`）→ 400；
`enabled=false` 的 `layers` 宽松忽略但记审计；`layer_group` 只是筛选提示，权威组别由档案覆写并双写审计。
`usage` 恒含 `steer_ack`、`ttft_ms`、`ttft_breakdown_basis="critical"`、`ttft_breakdown_ms`（三项加总 = `ttft_ms`）、`restore_calls=0`、`degraded`。

## 6. 目前支持的注入向量

### 6.1 语义方向（`data/generated/calib_qwen36/`，真实残差标定：10 个方向 / 5 对 / 占 10 槽）

| 方向 id | 引擎槽位 `dir_slot` | 所属对 | 配对模式 | 层组 | 对端 cos | 说明 |
| --- | --- | --- | --- | --- | --- | --- |
| `persona_character_pos` | **0** | `persona_character_pair` | `independent` | QSA | −0.22 | 角色人格侧（角色卡 framing − 语料质心） |
| `persona_character_neg` | **4** | `persona_character_pair` | `independent` | QSA | −0.22 | 助手侧（Alpaca 助手指令 − 质心） |
| `persona_narrative_pos` | **2** | `persona_narrative_pair` | `independent` | QSA | 0.93 | RP 续写（同一段对话 + 角色系统提示） |
| `persona_narrative_neg` | **6** | `persona_narrative_pair` | `independent` | QSA | 0.93 | 助手续写（同一段对话 + 助手系统提示） |
| `valence_pos` | **3** | `valence_pair` | `independent` | QSA | 0.74 | 情绪效价正向；A 单元 + 自动派生反向 B 单元（共 2 units） |
| `valence_neg` | **7** | `valence_pair` | `independent` | QSA | 0.74 | 效价负向（与 A 同层约束） |
| `calm_pos` | **1** | `calm_pair` | `independent` | QSA | 0.53 | 平静/放慢语速 |
| `calm_neg` | **11** | `calm_pair` | `independent` | QSA | 0.53 | 急促/加压 |
| `focus_pos` | **5** | `focus_pair` | `independent` | GDN | 0.26 | 专注正向（走 linear-attention 组） |
| `focus_neg` | **9** | `focus_pair` | `independent` | GDN | 0.26 | 分心/散漫 |

- `cos` 是**两极均值（各自减去语料质心）之间的余弦**，只做审计、不进哈希；真实标定下不再是 `bipolar`（该模式要求 cos ≤ −0.95），
  5 对统一声明 `independent`。真正的可分性看 `report.json`：`d'` 2.6–3.4、token 级 AUC 0.95–0.99（`persona_narrative` 1.15 / 0.81）。
- `pairs.json` 里的 `k_add` 是**历史字段**，加载时告警并忽略；运行时只取 `presets.json` 的 `preset.k_add`（v12 = 1.0，v13 = 1.5）。
- 槽位表共 **16** 个（`max_dirs=16`），只有上表 10 个有真实语义，其余 6 个为**空槽**（请求空槽 → `STEER_ERR code 9`）。

### 6.2 引擎方向表的形状（`data/generated/calib_qwen36/steer_vectors.json`）

| 项 | 值 |
| --- | --- |
| 形状 | `16 dirs × 40 layers`（layer 0 为零行，实际存 39 层）× `2048` hidden（f32）；出现 10 个 slot，未用 slot 不落盘 |
| layer 0 | 零行（不参与哈希） |
| `assistant_axis[ℓ]` | 单位向量 `â_ℓ ∈ ℝ^2048`，ℓ=1..39；来源 = 同一 user turn 的"助手 framing vs 角色卡 framing"均值差 |
| `assistant_axis_sha256` | `sha256(â_1‖…‖â_39 ‖ f32(τ_gdn) ‖ f32(τ_qsa) ‖ ascii(τ 标定 meta 哈希))` |
| 装载失败 | 引擎打 `ERR steer_tables: …`，服务照常 READY，STEER 一律恒等 |

### 6.3 当前可注入的层（qwen36 真实标定，**全部 39 层**）

编译期要求**每个请求层都有标定量**（`p̄ / h_norm / σ`）；`tools/calibrate_from_residuals.py --layers all`（默认）覆盖 1..39：

| 层组 | 层号 | 数量 |
| --- | --- | --- |
| QSA（full attention，`l%4==3`） | 3, 7, 11, 15, 19, 23, 27, 31, 35, 39 | 10 |
| GDN（linear attention） | 1, 2, 4, 5, 6, 8, …, 38（除上述 10 层） | 29 |

- 标定来源：`data/generated/probes_qwen36/`（HF 公开数据集 124 条 probe：`MiniMaxAI/role-play-bench`、`shibing624/roleplay-zh-sharegpt-gpt4-data`、`tatsu-lab/alpaca`）
  → 引擎 `--probe-file` 一次加载导出逐层残差 → `tools/calibrate_from_residuals.py` 离线算 `p̄/σ/‖h‖/方向/τ`。
- `τ_gdn = 2.2953`，`τ_qsa = 4.6739`（全层标定；`τ_g = p99(|⟨h,â⟩ − p̄|)`，比典型注入量 α≈0.22 大一个量级 → capping 只在失控时触发，A10 的 ε 才是主上界）。
- 请求里只要出现**未标定层**，编译期就 `ContractError` → 按 A9 **整轮恒等**（HTTP 200、`units=0`、`degraded=true`），不会半途生效。
- 同一方向可同时用在多层：39 层全标定，`valence_pos` 可覆盖 1..39（受 `max_units=64` 约束）。
- **采样口径（如实披露）**：`role-play-bench` 的 en 侧 12 张角色卡共用同一条 `initial_user_input`，所以 24 对轴对照里
  assistant 正极只有 **13 个不同输入**（zh 侧 12 条各不相同）；方向用 124 条 probe 的均值，重复只影响统计独立性，不影响方向定义。
- **可复现性（已解除）**：残差 dump 走 GPU + CPU 专家池（`--expert-vram 8`），旧口径下同一 prompt 连续 4 次的逐层差值
  1.15–2.26（绝对值），根因是专家槽位在显存/内存间的分布改变了逐专家累加顺序（`data/reports/dump_determinism.json`）。
  引擎已新增 `--fixed-experts`（固定槽位、不做运行期换槽），`cx_calib` 的 probe 默认启用；两次独立 dump 的 sha256 全等
  （`data/reports/dump_determinism_fixed_slots.json`）。默认推理路径不受影响（A7 仍逐 bit 相同）。
  标定取 124 条均值，方向可分性 `d'` 2.6–3.4 / AUC 0.95–0.99 远大于旧噪声。

### 6.4 新增/替换向量的正确顺序

1. `tools/make_probe_prompts.py`：按 HF 公开数据集切 probe（同 turn 双 framing 的轴对照 + 各方向正负集）→ `probes.tsv` + `probe_manifest.json`；
2. `strata-q36 --probe-file probes.tsv --dump-residuals-dir D --fixed-experts`：一次加载导出 `[layer][token][dim]` 残差（`.bin` + `.json`，`magic=cx-residual-dump`）；`--fixed-experts` 保证同一序列逐 bit 可复现；
3. `tools/calibrate_from_residuals.py --dump-dir D --out data/generated/calib_qwen36`：产出 `axes/calib/pairs/mapping_GA/compat/steer_vectors/presets/report` 并做契约自检（`validate_calib` / `validate_compat` / `load_pairs`）；
4. `compat.json` / `manifest.json`：`dir_registry_sha256`、`assistant_axis_sha256`、`tau_calib_meta_sha256` 全链路重算，服务启动即校验；
5. 只想换演示数据时用 `tools/make_demo_data.py`（合成值，仅链路回归，不作生产方向）。

## 自定义方向标定服务

`cx_calib/` 是独立的本机标定服务（`127.0.0.1:8090`，单用户、无鉴权、不与 CX-O 集成）：提交成对样本 → 独立引擎进程导出逐层残差
→ 离线标定 → 产出 `data/generated/directions/<id>/` 下 8 件契约产物 + `manifest.json` → 注册 → 激活（改写模型档 `--steer-vectors` 并重启引擎，
失败自动回滚）→ 通过 `/v1/injection` 在线调注入强度（先跑 A10 复算，越界 422）→ 归档 `data/reports/custom_direction_<id>.{md,json}`。
单卡必须串行（`max_jobs=1`）：probe 期间在线推理不可用。新方向要先在 `configs/demo_coeffs.json` 登记系数才有 α。

```powershell
# 推理侧（8088，激活链路要求开管理面）
$env:CX_SERVE_ADMIN_ENABLED='1'; python -m cx_serve --model-config configs/models/qwen36_wsl.yaml --port 8088 --steer-dir data/generated/directions/serene_20261205193635 --presets data/generated/directions/serene_20261205193635/presets.json --coeffs configs/demo_coeffs.json
# 标定侧（8090）
python -m cx_calib --config configs/calibration_service.yaml
```

- 原理、API、标定口径、验收矩阵：[`docs/技术文档_自定义方向标定服务.md`](docs/技术文档_自定义方向标定服务.md)
- 环境、端口、启停、故障排查、回滚卸载：[`docs/部署文档_自定义方向标定服务.md`](docs/部署文档_自定义方向标定服务.md)

## 7. 引擎侧协议（STEER v1）

- `STEER {json}`：`v / request_id / enabled / n_streams / hidden / epsilon[2] / units[] / omega_tilde_layer / tau_layer / audit`；unit 15 字段（`layer, dir_slot, layer_group, alpha_abs, g, g_raw, p_bar, inv_sigma, clamp_lo, clamp_hi, write_weight[4], unit_role, flags, pair_mode, opp_unit_index`）。
- 应答：`STEER_OK {"request_id","units","loaded_dirs"}` / `STEER_ERR {"code","message"}`（错误码 0–19：1 非 STEER 行、2 JSON/缺字段、4 `n_streams`、5 `hidden`、7 units 数、8 layer 越界、9 `dir_slot` 越界/空槽、13 `write_weight`、14 `unit_role`）。
- `DONE` 前必有一行 `INFO steer_audit {…}`：`injected_layers / tokens / samples / clamp_hit_* / identity_ok / inject_failures / audit_truncated`。
- 注入点：`forward(..., steer_phase=true)` 在每层残差写回后、下一层读取前；steered 请求绕开 CUDA graph。
- 对拍开关（仅诊断）：`--steer-json <file>` + `--tokens IDS --n N --dump-full-logits F`，按 decode 相位注入后落 logits，可直接算 KL。

## 8. 验收证据（2026-12-05 本机真跑）

| 项 | 结果 | 证据 |
| --- | --- | --- |
| Qwen4 chat + 注入 | `injected_layers=14 / samples=28 / inject_failures=0` | `data/reports/engine-qwen4_wsl-20261205-112851.log` |
| Qwen3.6 chat + 注入 | `injected_layers=15 / samples=30`，TTFT 437.6 ms | `data/reports/engine-qwen36_wsl-*.log` |
| 真实标定 | 124 条 HF probe → 10 方向 / **39 层** `p̄/σ`；服务 `applied=true / units=2 / degraded=false` | `data/generated/calib_qwen36/`、`data/generated/probes_qwen36/probe_manifest.json` |
| logits 级差异（真实方向） | prompt 相位逐 bit 相同；α=0.221 时 decode `KL ≤ 4.96e-6`、`JS ≤ 1.19e-6`、`max|Δlogit| ≤ 0.81`、top-1 未翻转（**1 prompt × 8 步**口径） | `data/reports/steer_logits_diff_amp.json` |
| logits 矩阵（8×16） | 8 prompts × 16 步（`--fixed-experts`）：`max KL 5.95e-3`、`max|Δlogit| 2.73`、top-1 **0/128**、pos0 全部逐 bit | `data/reports/logits_matrix_serene_fixed.json` |
| 残差 dump 可复现 | `--fixed-experts` 两次独立 16-probe dump 的 sha256 **全等** | `data/reports/dump_determinism_fixed_slots.json` |
| A7 恒等（逐 bit） | pin `f73230d` 未改造引擎与改造引擎同 prompt logits **字节相同** | `data/reports/gate_identity_bitwise.json` |
| A10 范数上界 | 124 行离线复算全 PASS，`max ‖ΔH‖/‖H‖ = 0.00935`（λ 实测 0.066，cap 生效；仅 layer 31/QSA） | `data/reports/a10_norm_check.json` |
| 降级 | 未标定层/系数缺失 → `units=0 / degraded=true` + `degraded_reason`（usage 与审计可见）；unit 超限、bipolar 双侧、independent 跨层、κ 冲突等请求错误 → 422 | `data/reports/d1d2_e2e_20261211.json`、`data/reports/pytest_full_20261212_r1r2.log` |
| vLLM gate | 0.34.0 装载本架构（dummy 权重）、`/v1/models` 与一次 chat 200 | `data/reports/vllm_gate.json` |
| 测试 | **610 passed / 3 skipped / 0 failed**（666.80 s；跳过项 = 真实 probe 未开 `CX_CALIB_RUN_ENGINE=1`、两处测试内引擎构建） | `data/reports/pytest_full_20261212_w1w3.log` |

完整矩阵、资源账本与已知限制：[`data/reports/acceptance_v4.0.md`](data/reports/acceptance_v4.0.md)。

当日全部实验数据与结论汇总（标定链 / 幅度 / A10 / gain 门控 / 自定义方向 / vLLM / 可复现性）：
[`data/reports/实验总报告_方向标定与注入_20261205.md`](data/reports/实验总报告_方向标定与注入_20261205.md)。

## 9. 已知限制

完整清单（canonical 14 条：已解除 7、边界 4、其它 3，含逐条证据）见
[`data/reports/实验总报告_方向标定与注入_20261205.md`](data/reports/实验总报告_方向标定与注入_20261205.md) §15；以下仅列最常触发的 5 条：

1. 带 steer 的请求必须 `--mtp 0`：MTP 的 verify 窗口按契约不注入，`--mtp 2` 时 `injected_layers` 恒 0。
2. 真实标定下 `α_abs ≈ 0.05`（`κ=0.8 / α_norm=0.012 / h_norm≈5.5`），`τ_qsa=11.31` 远大于单步注入量 → capping 只在失控时触发；注入改变 logits 的细分布（KL ~1e-6），不改贪婪 top-1。要更强效果应调 `configs/demo_coeffs.json` 的 `alpha_norm`（并重跑 A10 复算）。
3. `--gpu` 对 q36 不生效（实际落 GPU0）；多卡请用 `CUDA_VISIBLE_DEVICES`。
4. 权重若放在 `/mnt/c`（9p）上流式读，会把 WSL 服务读崩（`wslservice 0xc00000fd`）；请放 WSL ext4（`/opt/models/`）。WSL 已升到 3.0.5.0。
5. `wsl.exe` 包装只是本机联调；生产应在 Linux 上直接以进程托管引擎。

## 10. 搬迁到 CX-O

`cx_serve/`、`cx_steer/`、`include/cx_steer/`、`vendor/strata/`、`engine_patch/`、`configs/`、`scripts/`、`tools/`、`tests/` 可整体复制（路径均相对仓库根）。需替换：`configs/models/*_wsl.yaml` 的 `exe`（→ 引擎二进制）与 `--native`（→ 本地模型路径）；`data/models/` 权重不进仓库，用 `scripts/fetch_models.py` 重取。

## 11. 文档

- 源文档：[`独立推理服务_Strata双引擎_工程实现文档_v4.0.md`](独立推理服务_Strata双引擎_工程实现文档_v4.0.md)（协议 §7、注入点 §10、验收 A1–A12）
- 补丁与注入点：[`engine_patch/STEER_PROTOCOL.md`](engine_patch/STEER_PROTOCOL.md)
- 验收：[`data/reports/acceptance_v4.0.md`](data/reports/acceptance_v4.0.md)
- 规格与任务：[`.trae/specs/build-standalone-inference-service/`](.trae/specs/build-standalone-inference-service/)

## 12. seal4 KV 压缩与权重量化（2026-12-20）

### 12.1 引擎 `--kv seal4_lossless` / `--kv seal4_q4`

- 新增 opt-in 模式：`--kv seal4_lossless`（别名 `seal4-lossless`；KVSeal 式 16-token 页、12-bit 主码 `sign1+mant7+exp4` + 有界逃逸表 + 32 B 页头/CRC + RAW 回退）与 `--kv seal4_q4`（别名 `seal4-q4`；SealKV 式 sink P=16 / window W=256 / block B=128 / Δ=192 + FWHT256 + BMS + per-token scale + CPTC L=10 4-bit trellis）。缺省 `--kv` 仍 `fp32`，既有 fp32/fp16/int8/q4 路径不变。
- 可选参数：`--seal4-block`（默认 128，需 B%32==0 且 B<Δ）、`--seal4-window`（默认 256）、`--seal4-sink`（默认 16，需 P<W）、`--seal4-delta`（默认 192，需 B<Δ≤W）；非法值/不支持组合（未知 `--kv`、`--kv-resident`、`--batch>1`、`--mtp>0`、`--vision`、`head_dim!=256` 等）在 READY 前 fail-fast（exit 2）。
- **q4 码表外置**：`build/seal4/cptc_L10_b4_table.bin`（4096 B，sha256 `faba490a3485d35904aa4c4cbe463ccf569a54333f7a7f380ed686d1ad094720`），默认相对路径加载或用 `STRATA_SEAL4_TABLE` 指向；缺失时 `seal4_q4` 启动 exit 2。
- **精度边界**：`seal4_lossless` 的无损指 codec 对 **BF16 位型** 100% bit-exact（真实 KV 648 页/4,993,024 值验证）；引擎 KV 为 FP16，写入前 `fp16→bf16(RNE)`、读回 FP16 有舍入，故真机输出与 `--kv fp16` 不保证逐 token 一致（实测 6 条 prompt 中 2 条 64/64 相同，其余前缀 1–17 token）。`seal4_q4` 为有损 4-bit（默认帧下 `T<336` 无 sealed block 全 FP16 raw，长 prompt 337/355 各 seal 1 块）。
- **读数**（细节见 [`data/reports/seal4/seal4_impl_report.md`](data/reports/seal4/seal4_impl_report.md) 与 `seal4_metrics.json`）：真实 KV 无损压缩比 **1.3024×**（1572.43 B/token/层 vs fp16 2048 B；目标 ≥1.20×）；高斯源 `b_eff` **3.7443**（目标 ≥3.5，论文 3.79 未复现，已登记）；真实 sealed 区重建 cosine **0.998668（K）/0.999382（V）**（目标 ≥0.98）；attention 相对误差 mean **0.017670**/p95 **0.055456**/max 0.164714（目标 mean ≤0.10 / p95 ≤0.25，n_rows=44,288）；`seal4_q4` 稳态 536.25 B/token/层（3.8191×），p05/p06 实际压缩比 1.3896×/1.3627×。
- **v1 限制**：单会话（`--batch>1` 拒绝）、无 `--vision`、`--mtp>0` 拒绝、无 CUDA graph/GDN checkpoint、解码为重建 FP16 暂存正确优先版（吞吐仅诊断：lossless 3–6 tok/s、q4 28–33 tok/s vs fp16 20–23，不可当作性能结论）；未测 64K 吞吐、非 sm86、全部 10 个 QSA 层、多 sealed 块真机。
- **复算/测试入口**：`python build/seal4/metrics.py selftest|baseline`；`build/seal4/test_kvseal.py`、`build/seal4/test_sealkv.py`；T2/T3 CUDA 独立编译脚本 `build/seal4/run_kvseal_cuda.sh`、`run_sealkv_cuda.sh`；引擎 smoke/错误路径 `build/seal4/t4_smoke_errors.sh` 与 `data/reports/seal4/smoke_*.log`；设计与回注见 [`.trae/documents/20261220_模块0_seal4_KV压缩设计.md`](.trae/documents/20261220_模块0_seal4_KV压缩设计.md) 与 [`.trae/documents/20261220_模块0_seal4_KV压缩接入.md`](.trae/documents/20261220_模块0_seal4_KV压缩接入.md)。

- **注入轨迹 decode dump（T5b）**：`STRATA_KV_DUMP_DECODE=1` + `STRATA_KV_DUMP_DIR=<dir>`（层由 `STRATA_KV_DUMP_LAYERS` 选，默认 `3,15,27,39`）在 `--kv fp16/fp32` 的 `--tokens` 路径同时捕获 prompt 与 decode 单步 Q/K/V；配合 `--steer-json` 可采集 STEER 注入轨迹（prompt prefill 不注入=W₁、decode 注入=W₂；默认关闭，未设置时行为逐字节不变）。说明见 [vendor/strata/CXS_SEAL4.md](vendor/strata/CXS_SEAL4.md) 第 5 节；T5b 读数见 [`data/reports/seal4/t5b_injection_consistency.md`](data/reports/seal4/t5b_injection_consistency.md)（`seal4_q4` Δ cosine 0.84–0.86 / attention ΔO cosine 0.80–0.88；`seal4_lossless` 0.994–0.999 / 0.992–0.999；BMS mean 通道保留 Δ 能量 5.6–23.2%、误差 1.2–11.8%；未设阈值）。该钩子已随 Strata-turbo-steel 提交 `d91aaae62…`（`turbo-steel` 分支）发布。

### 12.2 ISTA GSQ-RCO 权重自动量化 + Humming 内核（小模型验证）

- 环境与命令见 [`build/weight_quant/README_pipeline.md`](build/weight_quant/README_pipeline.md)（WSL `/root/quant/venv` 隔离环境；GSQ commit `03fc1648…`、RCO commit `9a1e09c0…`；模型 `Qwen/Qwen3-0.6B`；未修改 `/opt/vv`）。
- **GSQ 4-bit 小模型**：28/28 层 MLP（84 Linear，group 128）量化 → compressed-tensors checkpoint（1.13 GB）；反量化路径 vs BF16 基线：logits MSE 1.4106、cosine mean 0.9376、top-1 101/130、PPL wikitext +15.92%、c4 +12.68%，0 NaN/Inf——**有损，非无损**（详见 [`data/reports/weight_quant/gsq_small.md`](data/reports/weight_quant/gsq_small.md)）。RCO 未运行（与 GSQ 无自动集成，且实际产物非 `rco-allocation.txt`，已登记偏差）。
- **Humming 内核**（`humming-kernels 0.1.19`）：转换 `convert_to_humming.py` + `--verify-one`（rel_max 1.111e-03 OK）；**W4A16（BF16 激活）pass**（vs BF16 cosine 0.9375；vs 反量化 0.999876）；**W4A8（INT8 dynamic per-token）内核路径 pass**（PPL +1.29% vs 反量化）；**W4A4（INT4 dynamic per-token）质量 fail**（vs BF16 cosine 0.439，naive per-token INT4 激活量化过粗；Unblock：group-wise/Hadamard/校准激活量化或 Blackwell FP4 硬件）；FP8/FP4 在 sm86 blocked（详见 [`data/reports/weight_quant/humming_eval.md`](data/reports/weight_quant/humming_eval.md)）。
- **35B 就绪**：[`build/weight_quant/qwen36_35b/`](build/weight_quant/qwen36_35b/)（配置/脚本/资源需求/校验清单），本地未执行（`not_run_local_hw_limit`，4×H200 级）。`vendor/strata` 后补适配条件 V-1..V-5 已登记在 `humming_eval.json`（本轮不实现）。

