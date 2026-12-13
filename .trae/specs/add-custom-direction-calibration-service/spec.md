# 自定义方向标定服务 Spec

## Why

现在要加一个"自定义方向"只能手工跑三步：改 probe 源 → 启引擎 dump 残差 → 跑 `tools/calibrate_from_residuals.py`，
标定完还要手工改 `configs/models/*.yaml` 的 `--steer-vectors` 并重启服务。方向不可按需注册、注入强度不可在线调整、
每次实验的结论散落在终端与临时文件里。本轮把这条链做成**独立可运行的服务**（不与 CX-O 集成），
对外提供"提交样本 → 标定 → 注册 → 激活 → 调整注入强度"的 API，并产出可归档的完整实验报告与两套文档。

## What Changes

- **新增独立标定服务 `cx_calib/`**（FastAPI，默认 `127.0.0.1:8090`，单用户、无鉴权、不依赖 CX-O）：
  样本集管理、标定作业、方向注册表、激活、注入强度调整、报告生成。
- **新增推理侧管理端点**（`cx_serve`，`POST /v1/admin/steer/{reload,gain}`）：重载 steer 产物并重启引擎；
  运行时覆盖 `kappa / alpha_norm / g_raw / epsilon`，**先跑 A10 离线复算，越界拒绝**。
- **方向注册表 `data/generated/directions/registry.json`**：每个方向一份自洽产物目录
  （`pairs/calib/axes/compat/steer_vectors/presets/report/manifest`），激活即把 `active` 指针指向该目录。
- **激活语义（最小实现）**：引擎只在 COLD 期加载方向表，因此激活 = 写 `configs/models/qwen36_wsl.yaml` 的
  `--steer-vectors` → 重启引擎 → `healthz` 校验；失败自动回滚到上一个 active 目录（复用 A6/A9 的恒等与降级语义）。
- **完整实验报告**：每个作业产出 `data/reports/custom_direction_<dir_id>.md` + 同名 `.json`
  （样本统计、逐层 `p̄/σ/‖h‖`、`d'/AUC`、`cos(pos,neg)`、`τ`、注入前后 logits KL、A10 复算、结论与风险），
  并追加一行到汇总 `data/reports/calibration_experiments.md`。
- **文档（新增两份）**：`docs/技术文档_自定义方向标定服务.md`、`docs/部署文档_自定义方向标定服务.md`；
  `README.md` 增加一节入口、`current-note.md` 记交接。
- **非目标（写死）**：不与 CX-O 集成、不做多租户/鉴权、不做在线训练、不引入数据库（注册表用 JSON + 原子写）、
  不支持同一台机器同时跑两个引擎（单卡 20GB 放不下）。

## Impact

- Affected specs：`audit-gaps-and-repair-source-doc`（复用其标定链与证据口径）、`build-standalone-inference-service`（复用服务契约）
- Affected code：
  - 新增 `cx_calib/{__main__,app,jobs,registry,probe_runner,injection,reports,config}.py`
  - 新增 `configs/calibration_service.yaml`
  - 修改 `cx_serve/app.py`（两个 admin 端点）、`cx_serve/config.py`（admin 开关）、`cx_serve/engine/supervisor`（按需重启）
  - 复用 `tools/calibrate_from_residuals.py` 的 `calibrate()` / `load_dumps()` / `build_*`（import，不 subprocess）
  - 新增 `tests/test_cx_calib_*.py`、`tests/test_serve_admin.py`
  - 新增 `docs/技术文档_自定义方向标定服务.md`、`docs/部署文档_自定义方向标定服务.md`
  - 产物：`data/generated/directions/<dir_id>/`、`data/reports/custom_direction_*.{md,json}`

## ADDED Requirements

### Requirement: 自定义方向标定作业

服务 SHALL 接受成对样本（正极/负极文本，各 ≥4 条），在**独立引擎进程**上跑 probe、导出逐层残差、离线标定，
产出可被 `cx_steer` 契约加载的方向产物目录。

#### Scenario: 提交样本并完成标定

- **WHEN** `POST /v1/jobs` 提交 `{name, pos:[...], neg:[...], slot, layers}`
- **THEN** 返回 `202 + job_id`；`GET /v1/jobs/{id}` 依次经历 `queued → probing → calibrating → validating → done`
  （失败为 `failed` 并带 `error`）；完成后 `data/generated/directions/<id>/` 含 8 件产物且 `manifest.json` 自洽

#### Scenario: 样本不足或重复

- **WHEN** 正/负样本任一侧 <4 条，或去重后不足，或两侧存在同一文本
- **THEN** `400`：数量不足为 `error.code=insufficient_samples`，重复/正负重叠为 `error.code=duplicate_samples`，
  两种情况都不启动引擎、不创建作业目录

### Requirement: 方向注册与激活

服务 SHALL 维护 `registry.json`（`directions[]` + `active`），激活失败必须回滚。

#### Scenario: 激活新方向

- **WHEN** `POST /v1/directions/{id}/activate`
- **THEN** 先把该目录写入模型配置的 `--steer-vectors`，重启引擎并等待 READY；
  成功则 `registry.active=<id>` 且 `GET /healthz` 的 `compat_sha256` 等于该目录 `compat.json` 的 `sha256`

#### Scenario: 激活失败回滚

- **WHEN** 新方向表加载失败（引擎 `ERR steer_tables` 或 READY 超时）
- **THEN** 自动恢复上一个 active 目录与其配置、重启引擎；返回 `502`，`rolled_back=true`，`registry.active` 不变

### Requirement: 注入强度调整 API

推理服务 SHALL 提供 `POST /v1/admin/steer/gain`，只允许改 `kappa / alpha_norm / g_raw / epsilon`，
并且**先跑 A10 复算**；越界拒绝且不改动现状。

#### Scenario: 合法调整

- **WHEN** 提交 `{kappa:1.0, alpha_norm:0.08, epsilon:{GDN:0.05,QSA:0.07}}`
- **THEN** 按 override 后的 κ/α_norm/g_raw 重标单元并离线复算 A10：`λ/ε_row ≥ 0.5`（每行按自身 ε 归一）且 λ 前比值 ≤ 0.5 →
  `200`，返回生效值、`a10_ratio / a10_ratio_pre / a10_lambda_min / a10_lambda_ratio`；写一条审计 jsonl

#### Scenario: 越界拒绝

- **WHEN** 复算失败（`λ/ε_row < 0.5` 或 λ 前比值 > 0.5），或字段不在白名单
- **THEN** `422`，`error.code=a10_violation` / `field_not_allowed`，当前参数与审计不变

> 判据口径：`ratio_final = λ·ratio_pre` 且 `λ = min(1, ε‖H‖/‖Y‖)`，故 `ratio_final ≤ ε` 恒成立，
> 不能单独作为越界判据；越界由 λ 下限与 λ 前比值联合判定（基线 α=0.05 时 `ratio_pre∈[0.135,0.142]`、`λ/ε≈0.97`，
> 两判据均留有余量）。

### Requirement: 完整实验报告

每个标定作业 SHALL 产出 Markdown + JSON 双份报告，包含全部实验数据与结论。

#### Scenario: 报告内容完整

- **WHEN** 作业 `done`
- **THEN** `data/reports/custom_direction_<id>.md` 含：样本与 token 统计、逐层 `p̄/σ/‖h‖` 表、
  `d'/AUC`、`cos(pos,neg)`、`τ`、注入 on/off 的 KL/JS/max|Δlogit`/top-1 翻转、A10 比值与 λ、结论与已知限制；
  同名 `.json` 字段一一对应；`calibration_experiments.md` 追加一行摘要

### Requirement: 独立部署与文档

服务 SHALL 与 CX-O 无耦合，可在本机单卡环境独立启动，并附技术文档与部署文档。

#### Scenario: 冷启动自检

- **WHEN** 按部署文档执行 `python -m cx_calib --config configs/calibration_service.yaml`
- **THEN** `GET /healthz` 返回 `{status:"ok", engine:{...}, active_direction:...}`；
  文档含依赖、模型放置（WSL ext4）、端口、故障排查（9p 崩溃 / flashinfer / 端口占用）与回滚步骤
