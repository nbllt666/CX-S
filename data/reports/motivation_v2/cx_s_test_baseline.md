# CX-S 改动前测试基线（T13/T16 前置）

> 用途：为后续 T13/T16 的实现提供「改动前基线」，避免把既有失败/既有跳过误算成本次实现引入。
> 约束：本轮**只读 + 跑测试**，未修改 `c:\CX-S` 下任何文件；唯一写入为本报告。
> 执行时间：2026-12-12 16:04 – 16:47（Asia/Shanghai）。执行位置：`c:\CX-S`（仓库根）。

---

## 1. 环境

| 项 | 值 |
| --- | --- |
| OS | Windows（PowerShell 7+），非 WSL 内运行 pytest |
| Python | 3.14.4（`C:\Python314\python.exe`） |
| pytest | 9.0.3 |
| 配置来源 | `pyproject.toml` → `[tool.pytest.ini_options] testpaths=["tests"] addopts="-ra"`（无 `pytest.ini` / `setup.cfg` / `tox.ini`） |
| GPU | 2 × NVIDIA GeForce RTX 3080，各 20480 MiB（运行结束后：GPU0 1366 MiB 占用 / GPU1 29 MiB，均为桌面进程） |
| WSL | Ubuntu-24.04，State=Running，Version=2 |
| CUDA/编译 | `tools/build_cuda.ps1` 存在；WSL 内 nvcc 可用（编译类用例本次真实执行并通过，见 §4） |
| 引擎产物 | `build/engine/strata-q36` 47,388,576 B（2026-12-05 22:11）、`build/engine/strata-q4-lite` 44,852,304 B（2026-12-05 17:28） |
| 模型 | `Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf` 22,853,663,008 B；`Qwen4-35B-A3B-Balanced.strata` 22,636,199,936 B；`Qwen4-35B-A3B-PLE-Q4.gguf` 11,520,226,288 B |
| 运行前环境变量 | `CX_STEER_SKIP_BUILD` / `CX_CALIB_RUN_ENGINE` / `CX_STEER_SKIP_E2E` / `CX_CALIB_SKIP_ENGINE` **全部为空**（未预置跳过开关） |

结论：本机**具备** WSL + 双卡 GPU + 已构建引擎 + 完整 35B 模型，因此部分真机用例不会自动 skip 而会真实拉起引擎（这是首次全量跑卡住的原因，见 §3）。

---

## 2. 结果表

| # | 命令 | 结果 | 耗时 | 退出码 |
| --- | --- | --- | --- | --- |
| 1 | `$env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q` | **未完成，人工终止**（卡在真机 E2E，见 §3） | 累计约 29 min（58% 后无进展） | — |
| 1b | `$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q --durations=15` | **608 passed / 0 failed / 5 skipped** | 91.95 s | 0 |
| 1c | 1b 的复跑（去掉 `--durations`） | **608 passed / 0 failed / 5 skipped** | 82.67 s | 0 |
| 2 | `python tools/check_public_contracts.py` | **PASS**（schema / 真实产物 / stub / 配置默认值 / 基线 17 文件一致） | < 5 s | 0 |
| 3 | `$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q tests -k "steer or serve or contract"` | **184 passed / 0 failed / 4 skipped**（188 收集，425 deselected） | 27.44 s | 0 |
| 3b | 第 3 条复跑 | **184 passed / 0 failed / 4 skipped** | 20.78 s | 0 |

全量收集总数：**613**（608 + 5）；`-k "steer or serve or contract"` 命中 188 / 613。

### 2.1 全量最慢 15 项（基线耗时口径，用于识别后续新增的慢测试）

```
30.78s setup  tests/test_engine_patch.py::test_protocol_test_runs
23.69s setup  tests/test_cuda_contract.py::test_host_device_scalar_parity
 5.13s call   tests/test_line_protocol.py::test_request_timeout_raises_engine_timeout
 2.14s call   tests/test_cx_calib_registry.py::test_all_routes_wired
 1.85s call   tests/test_replay.py::test_passed_and_insufficient_are_strictly_complementary
 1.78s call   tests/test_tools.py::test_demo_is_deterministic
 1.26s call   tests/test_engine_patch.py::test_apply_test_runs_on_gpu
 0.97s call   tests/test_replay.py::test_mc_permutation_is_deterministic
 0.85s call   tests/test_e2e_pipeline.py::test_pipeline_imports_neither_build_artifacts_nor_cuda[qwen4-4streams]
 0.78s call   tests/test_engine_patch.py::test_golden_matches_python_mirror
 0.78s call   tests/test_e2e_pipeline.py::test_pipeline_imports_neither_build_artifacts_nor_cuda[qwen36-1stream]
 0.74s call   tests/test_engine_patch.py::test_tables_test_runs
 0.63s call   tests/test_replay.py::test_ks_significant_when_damped_spreads
 0.61s setup  tests/test_tools.py::test_pairs_schema_and_k_add_ignored
 0.60s call   tests/test_replay.py::test_a9b_passed_and_ks_significant
```

---

## 3. 首次全量跑为何「卡住」（重要，后续复跑须知晓）

原始命令 `$env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q` 在 **58%** 处停止输出，之后约 23 分钟无任何新增进度，主进程 CPU 仅 12 秒（非计算中，而是在等子进程）。人工终止后核查：

- pytest 进程（PID 45672）下挂了一个子进程 `wsl.exe`，命令行原文：

```
wsl.exe -d Ubuntu-24.04 -u root -- bash -lc "cd /mnt/c/CX-S && exec ./build/engine/strata-q4-lite \
  --model /mnt/c/CX-S/data/models/Qwen4-35B-A3B-Balanced.strata \
  --ple-gguf /mnt/c/CX-S/data/models/Qwen4-35B-A3B-PLE-Q4.gguf --gpu 1 \
  --steer-vectors /mnt/c/CX-S/build/steer/steer_vectors_q4lite.json --max-context 2048 --serve"
```

- 对应用例：`tests/test_q4lite_steer_integration.py::test_serve_steer_handshake_and_generation`。
- 该用例的 `READY` 等待上限是 **1800 s**（`test_q4lite_steer_integration.py:570`），`INFO steer_audit` / `DONE` 各 1800 s；只有在引擎**退出**时才走 `pytest.skip("引擎未能就绪（显存不足或模型不完整）")`。引擎既不退也不就绪时会一直等，因此**不会自行失败**，只会把整轮拖到 30 分钟量级。
- 已终止残留的 `wsl.exe`（PID 4936 / 45976）后复跑 GPU 空闲（GPU1 29 MiB），排除了「被别的进程占卡」这一解释；更可能是 22.6 GB 权重 + 11.5 GB PLE 放不进单张 20 GB 卡（历史 `current-note.md` 亦记录该用例偶发 skip / 偶发单跑 399.76 s 通过）。
- 后续凡是跑全量或 `-k "steer or serve ..."`，**必须**同时设 `CX_STEER_SKIP_E2E=1`（否则会命中上述两个 1800 s 等待），或在无卡/无 WSL 环境下自然 skip。

---

## 4. 既有失败清单

**失败：0 项。** 两个完整跑完的全量轮次（91.95 s / 82.67 s）与两个定向轮次均为 `0 failed`。

**被跳过的 5 项（均属真机/长任务，非缺陷）**

| # | 用例 | 跳过点 | 原因原文 |
| --- | --- | --- | --- |
| 1 | `tests/test_cx_calib_jobs.py::test_real_engine_probe`（真实引擎 probe） | `:532` | 未设置 `CX_CALIB_RUN_ENGINE=1`：真实引擎 probe 由主线程错峰执行 |
| 2 | `tests/test_q36_steer_integration.py::test_build_engine_qwen36` | `:316` | `CX_STEER_SKIP_BUILD` 置位：跳过引擎构建 |
| 3 | `tests/test_q36_steer_integration.py::test_serve_steer_handshake_and_generation` | `:460` | `CX_STEER_SKIP_E2E` 置位：跳过真实模型运行 |
| 4 | `tests/test_q4lite_steer_integration.py::test_build_engine_qwen4` | `:389` | `CX_STEER_SKIP_BUILD` 置位：跳过引擎构建 |
| 5 | `tests/test_q4lite_steer_integration.py::test_serve_steer_handshake_and_generation` | `:546` | `CX_STEER_SKIP_E2E` 置位：跳过真实模型运行 |

> 口径提醒：本轮 5 项 skip 中有 4 项是**我主动用环境变量关闭**的，不是环境缺失导致的自然 skip。历史 `current-note.md` 记录的全量口径是「610 passed / 3 skipped」（同为 613 总数），差的正好是上述第 3、5 两个握手用例（历史曾单跑 `1 passed`，399.76 s）。也就是说：**改动前基线 = 608 passed / 5 skipped（含 2 项真机握手被主动关闭）**，与历史 610/3 是同一套 613 用例的不同开关状态。

---

## 5. 需真机 / GPU 而当前跳过的用例

| 用例 | 需要的资源 | 本次状态 |
| --- | --- | --- |
| `test_q36_steer_integration.py::test_build_engine_qwen36` | WSL + nvcc，`bash scripts/wsl_build.sh qwen36 24`（脚本内 timeout 5400 s） | 跳过（`CX_STEER_SKIP_BUILD=1`） |
| `test_q36_steer_integration.py::test_serve_steer_handshake_and_generation` | 22.85 GB q36 权重 + 可见 GPU + 已构建引擎（内部 READY/DONE 各 900 s） | 跳过（`CX_STEER_SKIP_E2E=1`） |
| `test_q4lite_steer_integration.py::test_build_engine_qwen4` | WSL + nvcc，`bash scripts/wsl_build.sh qwen4 24` | 跳过（`CX_STEER_SKIP_BUILD=1`） |
| `test_q4lite_steer_integration.py::test_serve_steer_handshake_and_generation` | 22.6 GB Balanced + 11.5 GB PLE + `--gpu 1`（20 GB 卡）+ READY 1800 s | **未加开关时真实拉起并卡住 >23 min，人工终止**；加开关后跳过 |
| `test_cx_calib_jobs.py::test_real_engine_probe` | 真实引擎 probe（需 `CX_CALIB_RUN_ENGINE=1`） | 跳过（按设计由主线程错峰执行） |

**不算「需真机」的 GPU 相关项（本次已真实通过，勿在 T13/T16 中误记为跳过）**

- `tests/test_engine_patch.py::test_apply_test_runs_on_gpu` — passed（1.26 s），WSL/nvcc 与 GPU 编译链路真实可用。
- `tests/test_cuda_contract.py::test_host_device_scalar_parity` — passed（setup 23.69 s）。
- `tests/test_engine_patch.py::test_protocol_test_runs` — passed（setup 30.78 s）。

---

## 6. 可复现性

| 检查 | 结论 |
| --- | --- |
| 全量两次（同环境、同开关） | 一致：608 passed / 5 skipped / 0 failed（91.95 s vs 82.67 s，仅耗时波动 ~10%） |
| 定向子集两次 | 一致：184 passed / 4 skipped / 425 deselected（27.44 s vs 20.78 s） |
| `check_public_contracts.py` | 单次 PASS；该脚本为纯静态校验（哈希/签名/默认值），无外部状态 |
| 卡住现象 | 可复现：只要不设 `CX_STEER_SKIP_E2E`，`test_q4lite_steer_integration.py::test_serve_steer_handshake_and_generation` 就会真实拉起 WSL 引擎并长期等待（该卡住是本机显存/权重规模问题，与代码缺陷无关，无需在 T13/T16 计入回归） |

**给 T13/T16 的比对口径**：改动后请用 `CX_STEER_SKIP_BUILD=1` + `CX_STEER_SKIP_E2E=1` 跑全量，期望值为 **608 passed / 5 skipped / 0 failed**；定向子集期望 **184 passed / 4 skipped**。任何新增失败即为本次实现引入；跳过数若非 5（或子集非 4），说明开关或环境发生变化，需先解释再加权。

---

## 7. 证据索引

| 产物 | 路径 |
| --- | --- |
| 首次全量（被终止）日志 | `%TEMP%\cx_s_baseline_full.log`（`C:\Users\NBLLT666\AppData\Local\Temp\`） |
| 全量第 1 次成功日志（含 `--durations=15`） | `%TEMP%\cx_s_baseline_full2.log` |
| 全量第 2 次复跑日志 | `%TEMP%\cx_s_baseline_full3.log` |
| 契约自检日志 | `%TEMP%\cx_s_contracts.log` |
| 定向子集日志（collect + run） | `%TEMP%\cx_s_targeted.log` |

> 日志放在系统临时目录而非仓库内，以满足「禁止修改 `c:\CX-S` 任何文件」的约束；如需长期留档，请由主线程决定是否迁入仓库。

---

## 8. 测试套件自身的写盘副作用（非人工编辑，须在提交前核对）

本轮**没有任何人工编辑**，但「跑测试」这一动作本身会让部分用例按设计写出仓库内文件。按修改时间核对（16:04–16:28），确认由本次 pytest 产生的路径如下：

| 路径 | 产生者 | 性质 |
| --- | --- | --- |
| `build/steer/steer_vectors_q36.json`（16:05:50） | `test_q36_steer_integration.py::_write_vectors` | 测试写临时方向表 |
| `build/steer/steer_vectors_q4lite.json`（16:14:18） | `test_q4lite_steer_integration.py::_write_vectors` | 同上（首次全量跑被终止前写入） |
| `build/engine_patch/steer_protocol_test`、`steer_apply_test`、`steer_tables_test`（16:26:23–16:26:44） | `test_engine_patch.py`（WSL + nvcc 真编译） | 编译产物 |
| `tests/fixtures/steer_apply_golden.json`（306,693 B，16:26:46） | `test_engine_patch.py::test_apply_test_runs_on_gpu` | **按设计由 GPU 单测写出**（`:469` 断言该文件必须被写出） |
| `tests/fixtures/scalar_golden.json`（13,078 B，16:27:40） | `test_cuda_contract.py::test_host_device_scalar_parity` | 同上（golden 由 GPU 侧生成） |
| `build/cuda/steer_scalar_cuda_test`、`build/cuda/steer_apply.o`（16:27:36–16:27:39） | `test_cuda_contract.py` | 编译产物 |
| `.pytest_cache/` | pytest 自身 | 缓存 |

风险提示：`tests/fixtures/*.json` 位于源码树内，若这些文件此前已入库，本次运行会**覆盖其字节**（内容由本机 GPU/nvcc 结果重算）。本仓库不是 git 仓库（`git status` 报 `not a git repository`），无法用版本控制比对，请在提交/打包前人工确认这两个 fixture 是否需要还原或按新结果更新。

> 同期还有大量 `data/models/motivation_v2/native-bf16/*.safetensors`、`.trae/specs|documents/` 的写入（15:28–16:26），这些属于主线程并行进行的下载与文档工作，**不是**本轮测试产生的。

---

## 三段交接

1. **工程过程**：读 `pyproject.toml` / `tests/conftest.py` / `current-note.md` 对齐基线口径 → 首次全量跑（仅 `CX_STEER_SKIP_BUILD=1`）于 58% 卡住 → 定位到 `test_q4lite_steer_integration.py::test_serve_steer_handshake_and_generation` 拉起 WSL 引擎、内部等 READY 1800 s → 终止并清理残留 `wsl.exe` → 追加 `CX_STEER_SKIP_E2E=1` 后全量跑通并复跑一次 → 跑 `check_public_contracts.py` → 跑并复跑 `-k "steer or serve or contract"` → 采集 GPU/WSL/引擎/模型环境事实。
2. **交接状态**：本基线任务**已闭合**；产出仅本文件。T13/T16 尚未开始（未闭合）。
3. **最终结果**：改动前基线 = 全量 **608 passed / 0 failed / 5 skipped**（613 收集，82.67–91.95 s，exit 0）；定向 **184 passed / 0 failed / 4 skipped**（188 收集，20.78–27.44 s，exit 0）；`public` 契约自检 **PASS**（17 文件基线一致）。**无既有失败**；2 个真机握手用例因本机显存/等待时长被主动关闭，已在 §5 登记。测试套件自身写出的 `build/*` 与 `tests/fixtures/*.json` 已列于 §8，需在提交前核对。
