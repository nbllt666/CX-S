# Tasks

- [x] Task 1: 服务骨架与注册表（`cx_calib/`）
  - [x] SubTask 1.1: `cx_calib/config.py` + `configs/calibration_service.yaml`（端口 8090、绑定 127.0.0.1、模型档案、引擎配置路径、方向根目录、报告目录、`max_jobs=1`）
  - [x] SubTask 1.2: `cx_calib/registry.py`：`registry.json` 读写（`directions[]` + `active`），临时文件 + `os.replace` 原子写，损坏时拒绝启动并给出可回滚提示
  - [x] SubTask 1.3: `cx_calib/app.py` + `__main__.py`：`GET /healthz`、`GET /v1/directions`、`GET /v1/directions/{id}`；`python -m cx_calib --config ...` 可起
  - [x] SubTask 1.4: 单测 `tests/test_cx_calib_registry.py`（原子写、并发读、损坏检测）

- [x] Task 2: 标定作业（样本 → probe → 标定 → 校验 → 注册）
  - [x] SubTask 2.1: `cx_calib/jobs.py`：作业状态机 `queued/probing/calibrating/validating/done/failed`，单作业串行（`max_jobs=1`），状态与错误码落 `data/generated/directions/<id>/job.json`
  - [x] SubTask 2.2: `POST /v1/jobs` + `GET /v1/jobs/{id}`；样本校验（正/负各 ≥4、去重后不重叠、总 token ≤ 8192）→ `400 insufficient_samples`（数量不足）/ `duplicate_samples`（重复或正负重叠）
  - [x] SubTask 2.3: `cx_calib/probe_runner.py`：把样本编码成 TSV（复用 `data/models/tokenizer_qwen36` 与聊天模板）→ 独立引擎进程
        `--probe-file <tsv> --dump-residuals-dir <tmp>`（不复用在线引擎端口）→ 校验 dump 形状
  - [x] SubTask 2.4: 调 `tools/calibrate_from_residuals.calibrate()`（import，非 subprocess）产出 `data/generated/directions/<id>/` 8 件产物；`validate_calib` / `validate_compat` / `load_pairs` 全过才置 `done`
  - [x] SubTask 2.5: 单测 `tests/test_cx_calib_jobs.py`（状态机、样本校验、失败注入、产物落盘；真实引擎 probe 默认 skip，需显式开 `CX_CALIB_RUN_ENGINE=1`）

- [x] Task 3: 激活与回滚（推理侧管理端点 + 引擎重启）[P]
  - [x] SubTask 3.1: `cx_serve` 新增 `POST /v1/admin/steer/reload`：重载 steer 产物（pairs/calib/presets/compat）+ 重启引擎 + 等 READY；返回 `compat_sha256`
  - [x] SubTask 3.2: `cx_calib` 新增 `POST /v1/directions/{id}/activate`：改写 `configs/models/qwen36_wsl.yaml` 的 `--steer-vectors` → 调 reload → 校验 `healthz.compat_sha256 == compat.json.sha256`；失败回滚配置与 active
  - [x] SubTask 3.3: 单测 `tests/test_serve_admin.py` + `tests/test_cx_calib_activate.py`（成功、READY 超时回滚、compat 不匹配回滚）

- [x] Task 4: 注入强度调整 API
  - [x] SubTask 4.1: `POST /v1/admin/steer/gain`：白名单 `kappa/alpha_norm/g_raw/epsilon`，写 `configs/gain_override.json`（原子写）+ 审计 `data/reports/gain_audit.jsonl`
  - [x] SubTask 4.2: 调整前按 override 后的 κ/α_norm/g_raw 重标单元，用 `tools/check_norm_bound.check()` 离线复算 A10；门控为 `λ/ε_row < 0.5`（每行按自身 ε 归一，防跨组 ε 误拒）或 λ 前比值 > 0.5（`ratio_final` 因 λ 收缩恒 ≤ ε，不能单独用）；越界 `422 a10_violation`、非白名单 `422 field_not_allowed`，均不改现状
  - [x] SubTask 4.3: `cx_calib` 的 `POST /v1/injection` 代理到推理服务并回传生效值与 `a10_ratio`；`GET /v1/injection` 返回当前值
  - [x] SubTask 4.4: 单测（合法调整、越界拒绝、审计行字段、`_gate_a10`/`_scaled_steer_json` 纯函数；单进程 FastAPI，未做跨请求锁——非目标）

- [x] Task 5: 完整实验报告
  - [x] SubTask 5.1: `cx_calib/reports.py`：作业完成时生成 `data/reports/custom_direction_<id>.md`（样本/token 统计、逐层 `p̄/σ/‖h‖` 表、`d'/AUC`、`cos`、`τ`、KL/JS/max|Δlogit|/top-1、A10 比值与 λ、结论与限制）+ 同名 `.json`
  - [x] SubTask 5.2: 追加一行到 `data/reports/calibration_experiments.md`（时间、方向、样本数、`d'`、τ、KL、A10、结论）
  - [x] SubTask 5.3: `GET /v1/directions/{id}/report` 直接返回 Markdown；单测字段完备性（缺任一必填段落即失败）

- [x] Task 6: 端到端真跑（真实 GPU）
  - [x] SubTask 6.1: 手写 8+8 条对照样本（如 `serene` vs `agitated`），经 API 提交 → 作业 `done` → 产物可被 `cx_steer` 加载
  - [x] SubTask 6.2: 激活该方向 → `cx_serve` 发一轮带该方向的 chat：`applied=true / degraded=false / inject_failures=0`
  - [x] SubTask 6.3: 用 `/v1/admin/steer/gain` 调整 `alpha_norm`（0.05→0.08）→ A10 复算 `200`（`ratio=0.0157`、`ratio_pre=0.234`、`λ_min=0.0673`）；`alpha_norm=5.0` → `422 a10_violation`（`ratio_pre=1.54`）。证据 `data/reports/gain_gate_e2e.json`；KL/top-1 数字取自标定作业期 α=0.05 基线

- [x] Task 7: 文档
  - [x] SubTask 7.1: `docs/技术文档_自定义方向标定服务.md`：架构图（ASCII）、状态机、API 参考（请求/响应/错误码）、标定数学口径、与 `cx_steer` 契约的关系、安全边界（A10/白名单/回滚）、验收矩阵
  - [x] SubTask 7.2: `docs/部署文档_自定义方向标定服务.md`：环境依赖、模型与 WSL ext4、端口、启动/停止、健康检查、故障排查（9p 崩溃、端口占用、OOM、flashinfer）、升级与回滚、卸载
  - [x] SubTask 7.3: `README.md` 增加"自定义方向标定服务"入口一节；`current-note.md` 补七字段交接

- [x] Task 8: 回归与审查
  - [x] SubTask 8.1: `python -m pytest -q` 全绿：**577 passed / 3 skipped / 0 failed**（826.73 s，无在线服务占用 GPU 的干净环境；3 个 skip = 引擎 probe 需显式开 `CX_CALIB_RUN_ENGINE=1`、两处测试内引擎构建被 `CX_STEER_SKIP_BUILD=1` 跳过；日志 `data/reports/pytest_full_20261205_2135.log`）
  - [x] SubTask 8.2: GN-004 交付前独立审查（首轮**阻断 B1** → 修复 → 第二轮警示放行 W1–W5 → 修复 → 定向复审**警示放行、无阻断**，W1–W5 全部闭环）

# Task Dependencies

- Task 2 / 3 / 4 都依赖 Task 1 的骨架与注册表
- Task 5 依赖 Task 2（需要作业产物）；可与 Task 3/4 并行
- Task 6 依赖 2 / 3 / 4
- Task 7 依赖 Task 6 的真实数字
- Task 8 依赖 1–7

# 并行编排

| 组 | 任务 | 说明 |
| --- | --- | --- |
| [P1] | Task 1 | 串行先做，其余都依赖它 |
| [P2] | Task 3 / Task 4 | 都改 `cx_serve` 管理面，同文件需串行；`cx_calib` 侧可交叉 |
| [P3] | Task 5 | 与 3/4 并行（只读作业产物） |
| [串行] | Task 2.3 的引擎 probe | 与在线推理共用一块 GPU，必须错峰（`max_jobs=1` + 作业前检查 `healthz`） |
