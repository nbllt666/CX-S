# Checklist

- [x] `python -m cx_calib --config configs/calibration_service.yaml` 能起，`GET /healthz` 返回 `status=ok` 与 `active_direction`
- [x] `registry.json` 原子写（临时文件 + `os.replace`）；文件损坏时服务拒绝启动并打印回滚提示（单测覆盖）
- [x] `POST /v1/jobs` 样本不足 → `400 insufficient_samples`、重复/正负重叠 → `400 duplicate_samples`，不启动引擎（单测 `test_submit_rejects_{insufficient,duplicate}_samples`）
- [x] 作业状态机 `queued→probing→calibrating→validating→done`（失败 `failed` + `error`），状态落 `job.json`
- [x] 作业产出 `data/generated/directions/<id>/` 含 8 件契约产物（`pairs/calib/axes/mapping_GA/compat/presets/steer_vectors/report`）+ `manifest.json`，`manifest.json` 内 sha256 与文件一致
- [x] `calibrate()` 走 import 而非 subprocess；产物经 `validate_calib` / `validate_compat` / `load_pairs` 全过才置 `done`（`cx_calib/jobs.py:447/518/543`；单测 `test_job_reaches_done_with_eight_artifacts`）
- [x] `POST /v1/directions/{id}/activate` 成功后 `healthz.compat_sha256 == compat.json.sha256`
- [x] 激活失败（READY 轮询超时 / 健康探测抛错 / `ERR steer_tables`）自动回滚到上一个 active 目录与配置，返回 `502 rolled_back=true`（`test_reload_failure_rolls_back_orchestrator` 与 `test_reload_ready_timeout_returns_502_and_rolls_back`）
- [x] `POST /v1/admin/steer/gain` 合法值 `200` 并返回 `a10_ratio`；越界 `422 a10_violation`；白名单外 `422 field_not_allowed`；两种情况都不改现状（真实 E2E：`alpha_norm=5.0` → `422`，`ratio_pre=1.54`；`0.08` → `200`，`ratio=0.0157`；证据 `data/reports/gain_gate_e2e.json`）
- [x] 每次 gain 变更写一条 `data/reports/gain_audit.jsonl`（时间、字段、旧值、新值、`a10_ratio / a10_ratio_pre / a10_lambda_min / a10_lambda_ratio`、来源）
- [x] 作业 `done` 时生成 `data/reports/custom_direction_<id>.md` + `.json`，含样本统计、逐层 `p̄/σ/‖h‖`、`d'/AUC`、`cos`、`τ`、KL/JS/max|Δlogit|/top-1、A10 比值与 λ、结论
- [x] `data/reports/calibration_experiments.md` 追加汇总行（时间/方向/样本/d'/τ/KL/A10/结论）
- [x] 端到端：新方向激活后 `cx_serve` 一轮请求 `applied=true / degraded=false`；`inject_failures=0` 见引擎日志 `data/reports/engine-qwen36_wsl-20261205-194709.log`
- [x] `docs/技术文档_自定义方向标定服务.md` 含架构、状态机、API 参考（含错误码）、标定口径、安全边界、验收矩阵
- [x] `docs/部署文档_自定义方向标定服务.md` 含依赖、模型放置（WSL ext4）、端口、启停、健康检查、故障排查（9p 崩溃/端口占用/OOM）、回滚与卸载
- [x] `README.md` 有入口一节；`current-note.md` 七字段交接已更新
- [x] `python -m pytest -q` 全绿：**577 passed / 3 skipped / 0 failed**（826.73 s；日志 `data/reports/pytest_full_20261205_2135.log`；skip 原因见 tasks.md 8.1）
- [x] GN-004 交付前审查通过（首轮阻断 B1 → 修复 → 第二轮警示放行 W1–W5 → 修复 → 定向复审警示放行、无阻断；W1–W5 全部闭环）
