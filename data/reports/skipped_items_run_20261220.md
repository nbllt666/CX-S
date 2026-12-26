# 4 个 skip 项单独复跑结果（2026-12-20）

基线全量：`CX_STEER_SKIP_BUILD=1 python -m pytest -q` → 923 passed / 4 skipped / 0 failed（1426.36 s，`data/reports/pytest_full_seal4_final_20261220.log`）。

| 测试 | 条件/解释器 | 结果 | 耗时 | 日志 |
|---|---|---|---:|---|
| `tests/test_q36_steer_integration.py::test_build_engine_qwen36` | 取消 `CX_STEER_SKIP_BUILD`；`python` (Anaconda 3.13) | **1 passed** | 138.91 s | `skipped_build_qwen36_20261220.log` |
| `tests/test_steer_slots_256.py::test_build_engine_qwen36_slot256` | 取消 `CX_STEER_SKIP_BUILD`；`python` | **1 passed** | 134.52 s | `skipped_build_slot256_20261220.log` |
| `tests/test_q4lite_steer_integration.py::test_build_engine_qwen4` | 取消 `CX_STEER_SKIP_BUILD`；`python` | **1 passed** | 135.84 s | `skipped_build_qwen4_20261220.log` |
| `tests/test_cx_calib_jobs.py::test_real_engine_probe_smoke` | `CX_CALIB_RUN_ENGINE=1`；`C:/Python314/python.exe`（含 transformers） | **1 passed**（修复测试后） | 77.38 s | `skipped_calib_probe_run_20261220.log` |

- 3 个构建项通过 `scripts/wsl_build.sh` 成功构建；`build/engine/strata-q36` sha 仍 `bec8b9ed7ec6660e5326c24af6d6d9efb56a112efabdae11caa68ee1a64f0119`，`build/engine/strata-q4-lite` sha 仍 `8e25d7e6…4a95`。
- `test_real_engine_probe_smoke` 原实现直接 exec `build/engine/strata-q36`（本机为 WSL ELF）且 `--native` 缺模型路径（引擎把 `--fixed-experts` 当模型路径）；**已在 `tests/test_cx_calib_jobs.py` 修复**：Windows + ELF 时改用 `configs/models/qwen36_wsl.yaml` 的 `exe/args`（`wsl.exe … /mnt/c/CX-S/build/engine/strata-q36 --native /opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf --gpu 1 …`，并去掉 `--serve`/`--steer-vectors`/`--vision`）；修改后默认定向重跑 `tests/test_cx_calib_jobs.py` = **14 passed, 1 skipped**（未设 `CX_CALIB_RUN_ENGINE=1`）。
- 修改测试后未再跑全量 pytest；全量 923 passed/4 skipped 是修改前日志（修改只影响默认被 skip 的 probe 分支 + 新增 `import yaml`）。
