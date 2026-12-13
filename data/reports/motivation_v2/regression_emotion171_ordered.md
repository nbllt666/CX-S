# 171 情绪方向体系 — 顺序回归报告（F4/F6 修复分支，2026-12-13）

> 分支范围：只改 `current-note.md`（情绪方向节 PCA 措辞）+ 新建本报告；**未改源码 / `public/` / `.trae/specs/*/tasks.md` / `contracts/*`**，未改测试、未放宽任何断言。
> 口径：`skipped` 不计入通过；链路证据不等同效果证据；本报告只记本轮实测读数。
> **执行方式：两个仓库全量 + 三项契约校验全部串行（先 CX-S 全量跑完并落盘，再跑 CX-O 全量，最后依次跑三项契约），避免并发敏感（GPU/WSL/共享 `data/` 目录/临时作业目录相互污染）。**

## (1) 工程过程

1. **证据核对**：读 `emotion171_pca_geometry.json`（故事级）、`t3b_token_level.{json,md}`（token 级）核对 PCA 相关系数与累计解释方差，确认 F4 替换措辞与原始读数逐项一致。
2. **F4 改写**：`current-note.md` 第 7 行「做到哪了」情绪方向节的 PCA 表述替换（见 §5）。
3. **CX-S 全量**（第 1 项，串行）：`$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q`，cwd `c:\CX-S`，落 `pytest_cxs_emotion171_ordered.log`。
4. **CX-S 失败用例诊断（不影响串行顺序，单文件 2.16 s）**：`python -m pytest -q tests/test_cx_calib_jobs.py`，落 `pytest_cxs_calib_jobs_rerun_ordered.log`。
5. **CX-O 全量**（第 2 项，CX-S 全量结束后启动）：`& 'c:\CX-O\py311\Scripts\python.exe' -m pytest -q tests`，cwd `c:\CX-O\CX-O-SERVER`，落 `pytest_cxo_emotion171_ordered.log`。
6. **契约三项**（第 3 项，CX-O 结束后依次）：`python tools/check_public_contracts.py` → `python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py` → `python .trae\specs\implement-motivation-affect-engine\contracts\verify_freeze_package.py --check`，落 `contracts_ordered_emotion171.log`。
7. **失败归因**：单文件重跑 + 与 14:2x 报告同用例形态对比。

## (2) 交接状态

- 本分支产出已闭合：`current-note.md`（仅第 7 行 PCA 措辞）、本报告、4 份日志。
- 未由本分支产出：`.trae/documents/` 变更留痕、GN-004 独立审查（subagent 上下文不得自行拉起，需主线程执行）。
- 未测/不可判定：CX-S 失败用例的污染源（本轮仅在「全量顺序」下复现，单文件不复现）。

## 0. 一页结论

| 项 | 读数 | 判定 |
|---|---|---|
| CX-S 全量（`pytest -q`，跳过 build/E2E） | **870 passed / 1 failed / 9 skipped**，134.89 s（875 项，总耗时 136.9 s） | 有 1 既有 flaky 失败 |
| CX-O 全量（`pytest -q tests`） | **6403 passed / 0 failed / 4 warnings**，298.65 s（总耗时 304.2 s） | 干净 |
| `tools/check_public_contracts.py` | **PASS**（schema / 真实产物 / 15 个 stub 签名 / 2 份配置默认值 / `public` 基线 24 文件），1.62 s | PASS |
| `contracts/run_all_contracts.py` | **overall=PASS，steps=8，failed=0**，9.30 s（9299.6 ms） | PASS |
| `contracts/verify_freeze_package.py --check` | **三方一致 rows=68，差异=0**（表格 == 磁盘 == `SNAPSHOT.json`），72.6 ms | PASS |
| 本次改动引入的失败 | **0**（本分支未改源码/测试） | — |

## 1. 环境与命令（串行，逐项一次）

| 项 | 值 |
|---|---|
| 时间 | 2026-12-13 21:49:47 – 21:58:04（Asia/Shanghai） |
| OS / 时区 | Windows / Asia/Shanghai |
| CX-S Python | `python` = **3.14.4** |
| CX-O Python | `c:\CX-O\py311\Scripts\python.exe` = **3.13.9**（pytest 9.0.3） |
| CX-S 命令 | `$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q`（cwd `c:\CX-S`） |
| CX-O 命令 | `& 'c:\CX-O\py311\Scripts\python.exe' -m pytest -q tests`（cwd `c:\CX-O\CX-O-SERVER`） |
| 契约脚本实际路径 | 仓库根**无** `contracts/` 目录；`run_all_contracts.py` 与 `verify_freeze_package.py` 位于 `c:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\`（两脚本按 `__file__` 解析路径，任意 cwd 可运行） |
| 并发约束 | 全部串行执行：CX-S 全量 → CX-O 全量 → 三项契约，无重叠窗口 |

## 2. 两仓数字

### 2.1 CX-S 全量

```
1 failed, 870 passed, 9 skipped in 134.89s (0:02:14)
EXIT_CODE=1  ELAPSED_SECONDS=136.9
```

9 个 skip 全部来自显式开关/环境开关（`CX_STEER_SKIP_BUILD` ×3、`CX_STEER_SKIP_E2E` ×3 组、未设 `CX_CALIB_RUN_ENGINE=1` ×1 等），均为设计内跳过。

唯一失败：

```
FAILED tests/test_cx_calib_jobs.py::test_job_reaches_done_with_eight_artifacts
       - KeyError: 'de7eca6_20261213215023'
cx_calib\jobs.py:1017  wait() → get(job_id) is None → raise KeyError
```

### 2.2 CX-O 全量

```
6403 passed, 4 warnings in 298.65s (0:04:58)
EXIT_CODE=0  ELAPSED_SECONDS=304.2
```

4 条 warning 均为既有告警（FastAPI `on_event` deprecated ×2、httpx `verify=<str>` deprecated、pydantic serializer 警告由故意传 `port='not-an-int'` 触发），不构成失败。

## 3. 失败分类（既有 / 环境 / 本次）

| 用例 | 形态 | 取证 | 分类 |
|---|---|---|---|
| `tests/test_cx_calib_jobs.py::test_job_reaches_done_with_eight_artifacts` | 全量顺序下 `wait()` 轮询时 `get()` 返回 `None` → `KeyError`（`job.json` 在其轮询窗口内不可见） | ① 单文件重跑 `python -m pytest -q tests/test_cx_calib_jobs.py` → **14 passed / 1 skipped，2.16 s，exit 0**（`pytest_cxs_calib_jobs_rerun_ordered.log`）；② 14:2x 报告（`regression_emotion171.md` §2.3）记录同一用例同一 `KeyError` 形态（id `de7eca6_20261213141336`），当时归「连带环境」；③ 用例 `_config(tmp_path)` 全路径落在 `tmp_path` 下（`directions_dir=tmp_path/"directions"`，`max_jobs=1`），不存在跨进程共享目录；④ 本分支未改任何源码/测试 | **既有 flaky（顺序/文件可见性敏感，非本次引入）**；具体污染源「当前不可判定」 |

机制假设（**未验证**，仅登记查询路径）：`JobManager.get()` 用 `Path.is_file()` + `read_text` 且吞掉 `OSError`/`JSONDecodeError` 返回 `None`，而 `job.json` 由工作线程以「临时文件 + `os.replace`」反复重写；全量顺序下若 stat/read 命中瞬时占用（如杀软扫描新文件、替换窗口），就会把「存在但瞬时不可读」判成 `None` → `wait()` 直接 `KeyError`。单文件低负载不复现与此一致。若要根治需产品侧把「瞬时不可读」与「真不存在」分开（属源码改动，本分支无授权，未做）。

- 环境类失败：**本轮 0**（无 GPU 争用 / WSL 断连报错）。
- 本次改动引入：**0**。
- 需要说明：CX-S 本轮 `1 failed` 使「两仓 0 failed」的严格口径**未满足**；该失败单文件不可复现，按 flaky 记录，**不放宽断言、不跳过用例、不改测试**。

## 4. 契约三项

| 命令 | 结果 | 耗时 |
|---|---|---|
| `python tools/check_public_contracts.py` | **PASS**：4 类真实产物 schema 校验 + 15 个 `.pyi` stub 映射与签名 + 2 份配置默认值 + `public` 基线一致（**24 个文件**） | 1.62 s |
| `python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py` | **overall=PASS, steps=8, failed=0**：`pytest_contract_drafts` 56 passed、`pytest_golden` 57 passed、`pytest_bench` 14 passed、`check_root_dispatch` 16 PASS 行/9 branches、`validate_scenarios` 31 PASS 行/18 文件、`validate_ext_scenarios` 32 PASS 行/18 文件/41 匹配、`validate_runtime_fixtures` 10 行/3 文件、`gen_golden_check` 2 行 | 9.30 s |
| `python .trae\specs\implement-motivation-affect-engine\contracts\verify_freeze_package.py --check` | **PASS**：§1 共 **68** 条，三方一致（表格 == 磁盘 == `SNAPSHOT.json`），**差异 0** | 0.07 s |

> 副作用：`run_all_contracts.py` 按其文档化默认行为重写 `.trae\specs\implement-motivation-affect-engine\contracts\verify_report.json`；本分支未手工编辑该文件。
> `--check` 为只读模式，未写 `FREEZE_PACKAGE.md`。

## 5. note 改动（F4）

文件：`c:\CX-S\current-note.md`（活跃 change-id `expand-emotion-directions-171`，「做到哪了」行，仅此一处）。

- 删除：`PCA 几何接近论文（PC1-valence r=−0.63、PC2-arousal r=−0.76）`
- 替换为：`PCA 单轴部分对齐（故事级 PC1-valence r=−0.50、PC2 混合两轴；token 级 PC1-valence −0.63、PC2-arousal −0.76），前两主成分累计不足 50%，无干净二维结构，` + 行内代码 `meets_paper_geometry=false`

替换依据（原始读数，逐项可核）：

| 口径 | 前两主成分解释方差 | PC1 | PC2 | `meets_paper_geometry` | 来源 |
|---|---|---|---|---|---|
| 故事级（12 方向，L20，token_start=50） | 0.189 + 0.1737 = **0.3627** | r_valence **−0.4988**（r_arousal −0.3788） | r_valence **−0.7190**、r_arousal **+0.7301**（同时强相关两轴 = 混合） | **false** | `emotion171_pca_geometry.json` |
| token 级（L20/mean，12×2048） | 0.2851 + 0.1907 = **0.4758** | r_valence **−0.6292** | r_arousal **−0.7609** | — | `t3b_token_level.json` / `t3b_token_level.md` §5 |

两口径前两主成分累计均 **< 50%**（36.27% / 47.58%），故「无干净二维结构」成立；故事级 PC2 同时与 valence/arousal 强相关（|r| 0.719 / 0.730），故「PC2 混合两轴」成立。

## 6. 日志与产物清单

| 文件 | 内容 |
|---|---|
| `data/reports/motivation_v2/pytest_cxs_emotion171_ordered.log` | CX-S 全量，1 failed / 870 passed / 9 skipped，134.89 s |
| `data/reports/motivation_v2/pytest_cxs_calib_jobs_rerun_ordered.log` | 失败用例单文件诊断重跑，14 passed / 1 skipped，2.16 s |
| `data/reports/motivation_v2/pytest_cxo_emotion171_ordered.log` | CX-O 全量，6403 passed / 0 failed，298.65 s |
| `data/reports/motivation_v2/contracts_ordered_emotion171.log` | 契约三项（含每步 `STEP_EXIT` 与耗时） |
| `data/reports/motivation_v2/regression_emotion171_ordered.md` | 本报告 |

## 7. 三段交接

### 7.1 工程过程

见 §(1)：证据核对 → F4 改写 → CX-S 全量 → 失败用例单文件诊断 → CX-O 全量 → 三项契约 → 失败归因。全部串行。

### 7.2 交接状态

- **已闭合**：F4（note PCA 措辞）、F6（两仓全量 + 契约三项，各有独立日志）、本报告。
- **未闭合/当前不可判定**：CX-S `test_job_reaches_done_with_eight_artifacts` 的污染源（全量顺序下偶发，单文件不复现）；两仓「0 failed」严格口径本轮未满足（CX-S 1 failed）。
- **需主线程承接**：`.trae/documents/` 变更留痕、GN-004 独立审查、台账 `actual agent id` 补录（rules-7）。

### 7.3 最终结果

- 两仓：CX-S **870 passed / 1 failed / 9 skipped（134.89 s，875 项）**；CX-O **6403 passed / 0 failed / 4 warnings（298.65 s）**。
- 契约：`check_public_contracts` PASS（24 文件基线）、`run_all_contracts` **8/8 PASS**（failed=0）、`verify_freeze_package --check` **68 条差异 0**。
- 失败分类：本次引入 **0**；环境 **0**；既有 flaky **1**（`test_cx_calib_jobs.py::test_job_reaches_done_with_eight_artifacts`，单文件重跑通过）。
- 顺序声明：**顺序执行，避免并发敏感**；两仓与契约无重叠运行窗口。
