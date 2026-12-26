# 171 情绪方向注入体系 — T9 回归基线报告（2026-12-19）

> 执行者：T9 总验收「回归基线」subagent（只运行与如实记录；未修改任何源码、测试、`configs/`、`public/`、`vendor/`）。
> 本报告只记录 2026-12-19 本轮实测读数；旧基线见 `regression_emotion171.md`（2026-12-13，未改动）。
> 口径：`skipped` 不计入通过；部分结果不写成全绿；`failed/error = 0` 只代表本次读数时点。

## (1) 工程过程

按顺序执行：

1. **勘察环境**：核对 `python`（CX-S 为 3.13.9）、`tools/check_public_contracts.py` 存在；仓库根无 `contracts/` 目录，`run_all_contracts.py` 实际位于 `.trae/specs/implement-motivation-affect-engine/contracts/run_all_contracts.py`；CX-O 解释器 `C:\CX-O\py311\Scripts\python.exe`（Python 3.13.9，pytest 9.0.3）。
2. **CX-S 全量 pytest**：cwd `C:\CX-S`，命令 `CX_STEER_SKIP_BUILD=1 python -m pytest -q`（Git Bash 语法设置同一环境变量，等价于 PowerShell `$env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q`；未设 `CX_STEER_SKIP_E2E`，真实引擎 e2e 用例实际执行），原始输出落 `pytest_t9_cxs_full_20261219.log`。
3. **失败用例单跑**：本次 CX-S 无 failed/error，故无单跑重试项（不适用）。
4. **契约校验**：
   - `python tools/check_public_contracts.py` → `check_public_contracts_t9_20261219.log`；
   - `python .trae/specs/implement-motivation-affect-engine/contracts/run_all_contracts.py` → `contracts_run_all_t9_20261219.log`。
5. **CX-O 回归**：cwd `C:\CX-O\CX-O-SERVER`，命令 `C:\CX-O\py311\Scripts\python.exe -m pytest -q tests`（沿用 2026-12-13 旧基线的 CX-O 环境与入口），原始输出落 `pytest_t9_cxo_full_20261219.log`。
6. **留痕**：新建 4 份日志与本报告（全部位于 `data/reports/motivation_v2/`）。

## (2) 交接状态

- 本 subagent 任务范围：**已闭合**（运行 + 留痕完成）：4 份原始日志 + 本报告。
- 未由本 subagent 产出/不得自行执行：GN-004 独立审查（subagent 上下文无法拉起，需主线程执行或人工替代审查）；`tasks.md` / `checklist.md` / `current-note.md` / `.trae/documents/` 的 T9 状态回填未在本任务授权写入范围内，留待主线程。
- 副作用披露：`run_all_contracts.py` 按其既有文档化行为重写 `.trae/specs/implement-motivation-affect-engine/contracts/verify_report.json`（2026-12-19 21:17:10），本 subagent 未手工编辑该文件；其余源码/测试/`public/`/`vendor/`/`configs/` 未改动。
- 未测/不适用：无 failed/error 用例，故「失败用例单跑判定 flaky/环境」本次无样本。

## (3) 最终结果

### 3.1 一页结论

| 项 | 读数 | 判定 |
|---|---|---|
| CX-S 全量 pytest | **907 passed / 4 skipped / 0 failed / 0 error**（收集 911），1564.19 s（26:04），exit 0 | 0 failed |
| CX-S failed/error 名单 | **无**（0 项） | 不适用单跑 |
| `tools/check_public_contracts.py` | **PASS**（schema / 真实产物 / stub / 配置默认值 / 基线 24 文件），exit 0，约 2 s | PASS |
| `run_all_contracts.py` | **overall=PASS，steps=8，failed=0**，10250.4 ms（墙钟约 11 s），exit 0 | PASS |
| CX-O 全量 pytest | **6403 passed / 0 failed / 4 warnings**，332.36 s（05:32），exit 0 | 0 failed |
| **两仓是否达到 0 failed** | **是（仅本次读数时点）：CX-S 0 failed、CX-O 0 failed** | — |

### 3.2 命令、耗时与读数

| # | 命令 | cwd | 读数 | 耗时 | exit |
|---|---|---|---|---|---|
| 1 | `CX_STEER_SKIP_BUILD=1 python -m pytest -q` | `C:\CX-S` | 907 passed, 4 skipped, 0 failed, 0 error（911 collected） | 1564.19 s（墙钟 1566 s；21:16:53 → 21:42:59） | 0 |
| 2 | `python tools/check_public_contracts.py` | `C:\CX-S` | PASS（结论行：`结论：PASS（schema / 真实产物 / stub / 配置默认值 / 基线）`） | 约 2 s | 0 |
| 3 | `python .trae/specs/implement-motivation-affect-engine/contracts/run_all_contracts.py` | `C:\CX-S` | overall=PASS，8/8 步 PASS，failed=0（pytest_contract_drafts 56、pytest_golden 57、pytest_bench 14 等，均为 0 failed） | 10250.4 ms（墙钟约 11 s） | 0 |
| 4 | `C:\CX-O\py311\Scripts\python.exe -m pytest -q tests` | `C:\CX-O\CX-O-SERVER` | 6403 passed, 0 failed, 4 warnings | 332.36 s（墙钟 339 s；21:43:50 → 21:49:29） | 0 |

### 3.3 读数时点（Asia/Shanghai，2026-12-19）

- **CX-S 全量**：开始 21:16:53，结束 21:42:59（`start_epoch=1797686213`，`end_epoch=1797687779`，见日志 `[T9-WRAP]` 行）。
- **契约校验**：`check_public_contracts` 约 21:16:5x；`run_all_contracts` 21:16:59 → 21:17:10（日志时间戳）。
- **CX-O 全量**：开始 21:43:50，结束 21:49:29（`start_epoch=1797687830`，`end_epoch=1797688169`），与 CX-S 运行窗口不重叠（顺序执行）。

### 3.4 CX-S 跳过用例（4 项，均非失败）

| 用例 / 位置 | 原因（日志原文） |
|---|---|
| `tests/test_cx_calib_jobs.py:532` | 未设置 `CX_CALIB_RUN_ENGINE=1`：真实引擎 probe 由主线程错峰执行 |
| `tests/test_q36_steer_integration.py:325` | `CX_STEER_SKIP_BUILD` 置位：跳过引擎构建 |
| `tests/test_q4lite_steer_integration.py:389` | `CX_STEER_SKIP_BUILD` 置位：跳过引擎构建 |
| `tests/test_steer_slots_256.py:257` | `CX_STEER_SKIP_BUILD` 置位：跳过引擎构建 |

说明：未设 `CX_STEER_SKIP_E2E`，以下真实引擎用例本次**实际执行并通过**（WSL + GPU）：`test_q36_steer_integration.py::test_serve_steer_handshake_and_generation`、`test_q4lite_steer_integration.py::test_serve_steer_handshake_and_generation`、`tests/test_steer_slots_256.py` 的 slot256/slot16 端到端用例；这也是本次 CX-S 耗时 26:04 远长于 2026-12-13 旧基线（设 `CX_STEER_SKIP_E2E=1`，135.84 s）的主要原因。all-collected 总数由旧基线 875 增至 **911**（+36）。

### 3.5 失败测试逐项

- CX-S：**无 failed / 无 error**（0 项），因此无「名称 + 报错摘要 + 是否可复现」条目，也无单跑重试。
- CX-O：**无 failed / 无 error**（4 条 warning 为既有告警：FastAPI `on_event` deprecated ×2、httpx `verify=<str>` deprecated、Pydantic serializer 警告由故意传 `port='not-an-int'` 触发）。

### 3.6 契约校验结论

- `tools/check_public_contracts.py`：**PASS**。实际通过项：4 类真实产物 schema（probe_manifest / direction_job / direction_registry / gain_audit_entry）、15 个 `.pyi` 存根映射与签名、2 份配置默认值（calibration_service / service）、`public` 基线 24 文件一致。
- `run_all_contracts.py`：**PASS**。8/8 步：`pytest_contract_drafts`（56 passed）、`pytest_golden`（57 passed）、`pytest_bench`（14 passed）、`check_root_dispatch`（16 行 PASS / 9 branches）、`validate_scenarios`（18 文件）、`validate_ext_scenarios`（18 文件 / 41 matched）、`validate_runtime_fixtures`（3 文件）、`gen_golden_check`（2 行 PASS）。

### 3.7 日志与产出物路径（绝对路径）

- `C:\CX-S\data\reports\motivation_v2\pytest_t9_cxs_full_20261219.log`
- `C:\CX-S\data\reports\motivation_v2\check_public_contracts_t9_20261219.log`
- `C:\CX-S\data\reports\motivation_v2\contracts_run_all_t9_20261219.log`
- `C:\CX-S\data\reports\motivation_v2\pytest_t9_cxo_full_20261219.log`
- `C:\CX-S\data\reports\motivation_v2\regression_emotion171_t9.md`（本报告）

### 3.8 与 2026-12-13 旧基线对比

| 项 | 旧基线 2026-12-13 | 本次 2026-12-19 |
|---|---|---|
| CX-S | 875 项；3 次分别为 865+1 failed、862+3 failed、866+0 failed（未设 E2E skip 时 126–139 s） | **911 项；907 passed / 4 skipped / 0 failed**（未设 E2E skip，实际跑真机 e2e，1564.19 s） |
| CX-O | 6390 passed / 0 failed / 297.24 s | **6403 passed / 0 failed / 332.36 s**（+13 项） |
| `check_public_contracts.py` | PASS | **PASS** |
| `run_all_contracts.py` | 8/8 PASS，7.7779 s | **8/8 PASS，10250.4 ms** |

### 3.9 声明

- **两仓是否达到 0 failed**：本次读数时点（2026-12-19 21:16–21:49 Asia/Shanghai）**两仓均达到 0 failed**（CX-S 907 passed/4 skipped/0 failed；CX-O 6403 passed/0 failed），契约两项均 PASS。该结论仅对应本次运行环境与顺序，不代表"永久稳定"，也不改变旧基线中 CX-S 曾出现的环境/顺序敏感失败记录。
- **CX-S 读数时点**：2026-12-19 21:16:53–21:42:59（Asia/Shanghai）；**CX-O 读数时点**：2026-12-19 21:43:50–21:49:29（Asia/Shanghai）。
- 本 subagent 未修改任何源码/测试/配置/契约文件；仅新建上述 4 份日志与本报告，`run_all_contracts.py` 自写 `verify_report.json` 为其脚本固有行为。
- **请主线程对本产出执行 GN-004 审查或人工替代审查**（当前为 subagent 上下文，无法自行拉起 GN-004）。


## 4. 最终代码树复跑（含 AC-18 改动；2026-12-19 22:27–22:55）

- GN-004 终审 W1 处置：首轮回归（21:16–21:49）早于 AC-18 代码改动，故在最终代码树重跑：
  - CX-S（Git Bash，`CX_STEER_SKIP_BUILD=1 python -m pytest -q`）：**923 passed / 4 skipped / 0 failed / 0 error**（1477.15 s，EXIT=0）——较首轮 +16（新增 `tests/test_affect_ac18_boundaries.py` 16 例，其余测试无回归）；日志 `pytest_t9_cxs_full_final_20261219.log`。
  - CX-O（`C:\CX-O\py311\Scripts\python.exe -m pytest -q tests`，cwd `C:\CX-O\CX-O-SERVER`）：**6403 passed / 0 failed / 4 warnings**（288.87 s，EXIT=0）；日志 `pytest_t9_cxo_full_final_20261219.log`。
  - 契约：`check_public_contracts` PASS（AC-18 改动后复跑）；`run_all_contracts` 8/8 PASS（首轮读数，契约/测试基础设施无再改动）。
- 结论：**最终代码树两仓均 0 failed + 契约 PASS**（TR-9.2 最终读数）。
