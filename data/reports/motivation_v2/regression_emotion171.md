# 171 情绪方向注入体系 — 回归与台账报告（2026-12-13）

> 分支：回归与台账分支（只写 `tasks.md`、`checklist.md`、本报告；未改源码 / `public/` / `contracts` / note）。
> 口径：本报告只记录本轮实测。`skipped` / 未测一律不计入通过；链路证据不等同效果证据。

## (1) 工程过程

按顺序执行：

1. **环境勘察**：读 `tasks.md` / `checklist.md`（首版全 `pending`，无回填），盘点 `data/reports/motivation_v2/` 与 `data/generated/emotion171/` 实体产物，逐任务找证据（T0 catalog、T1 slot256 日志、T2 480 篇 daemon 摘要与泄漏报告、T3/T4/T5/T7 报告、T6a–d/T7b/T7c 源码与测试、T8 协议文档）。
2. **CX-S 全量**（`CX_STEER_SKIP_BUILD=1` + `CX_STEER_SKIP_E2E=1`）连跑 3 次，落 `pytest_cxs_emotion171_regression.log` / `pytest_cxs_rerun2.log` / `pytest_cxs_rerun3.log`。
3. **CX-O 全量**（`c:\CX-O\py311\Scripts\python.exe -m pytest -q tests`，cwd `c:\CX-O\CX-O-SERVER`）一次，落 `pytest_cxo_emotion171_regression.log`。
4. **契约校验**：`python tools/check_public_contracts.py`；`python .trae/specs/implement-motivation-affect-engine/contracts/run_all_contracts.py`（仓库根下无 `contracts/` 目录，该脚本实际位置在既有 spec 内，任意 cwd 可运行）。
5. **回填**：`tasks.md` 逐任务状态 + 台账 + 三段交接；`checklist.md` 逐项勾选 + 缺口。
6. **失败归因**：对每个失败做单测重跑 / 三次全量对比 / 现场 GPU 占用取证。

## (2) 交接状态

- 本次范围内的回填已完成：`tasks.md`（15 行任务 + 台账 + 三段交接）、`checklist.md`（55 项）、本报告。
- 未由本分支产出：`current-note.md`、`.trae/documents/`、GN-004 独立审查（subagent 上下文不得自行拉起，需主线程执行）。
- 未测/不可判定：显存增量（TR-1.3）、A10、39 层标定、pilot 与全量规模、94/106 词方向、「旧 16 产物逐字节不变」的 sha 对拍。

## 0. 一页结论

| 项 | 读数 | 判定 |
|---|---|---|
| CX-S 全量（第 3 次） | **866 passed / 9 skipped / 0 failed**，135.84 s | 干净 |
| CX-S 全量（第 1 次） | 865 passed / 9 skipped / **1 failed**，126.79 s | 见 §2.3 归因 |
| CX-S 全量（第 2 次） | 862 passed / 10 skipped / **3 failed**，138.83 s | 见 §2.3 归因（含 WSL 环境） |
| CX-O 全量 | **6390 passed / 0 failed / 4 warnings**，297.24 s | 干净 |
| `tools/check_public_contracts.py` | PASS（schema / 真实产物 / stub / 配置默认值 / 基线 24 文件） | PASS |
| `contracts/run_all_contracts.py` | **8/8 PASS**，7.7779 s | PASS |
| 本次改动引入的失败 | **0** | — |
| 既有/环境类失败（可复现形态） | CX-S 侧 3 个用例出现非确定性失败，第 3 次全量全部消失 | 见 §2.3 |
| tasks 状态 | completed **10** / in_progress **4** / pending **1** | 见 §3 |
| checklist | **43 / 55** 已勾选，12 项缺口 | 见 §4 |

## 1. 环境与命令

| 项 | 值 |
|---|---|
| 时间 | 2026-12-13 14:00–14:35（Asia/Shanghai） |
| OS / 时区 | Windows 11 / Asia/Shanghai |
| CX-S Python | `python` 默认（3.14.x） |
| CX-O Python | `c:\CX-O\py311\Scripts\python.exe`（pytest 9.0.3） |
| CX-S 命令 | `$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q`（cwd `c:\CX-S`） |
| CX-O 命令 | `& 'c:\CX-O\py311\Scripts\python.exe' -m pytest -q tests`（cwd `c:\CX-O\CX-O-SERVER`） |
| GPU 现场（14:2x 取证） | GPU0 15363/20480 MiB used；GPU1 16250/20480 MiB used（两卡均被他路占用） |
| 版本控制 | `c:\CX-S`、`c:\CX-O` **均非 git 仓库**（无法用提交差异判定"既有失败"，改用单测重跑与三次全量对比） |

## 2. 两仓结果

### 2.1 CX-S 三次读数（同一命令、同一环境变量）

| 次序 | passed | failed | skipped | 收集数 | 耗时 | 失败用例 |
|---|---|---|---|---|---|---|
| 1 | 865 | 1 | 9 | 875 | 126.79 s | `test_q36_steer_integration.py::test_identity_gates_are_present` |
| 2 | 862 | 3 | 10 | 875 | 138.83 s | `test_cx_calib_jobs.py::test_job_reaches_done_with_eight_artifacts`、`test_engine_patch.py::test_apply_test_runs_on_gpu`、`test_engine_patch.py::test_tables_test_runs` |
| 3 | 866 | 0 | 9 | 875 | 135.84 s | — |

- 收集数三次一致（875），差别只在失败/跳过分布 ⇒ 不是用例集合变化。
- 第 2 次多 1 个 skip、少 1 个通过：`test_apply_test_runs_on_gpu` 因 WSL GPU 不可用转为失败而非跳过，另有 1 例走条件跳过分支。

### 2.2 CX-O 读数

```
6390 passed, 4 warnings in 297.24s (0:04:57)
```

4 条 warning 均为既有告警（fastapi `on_event` deprecated ×2、httpx `verify=<str>` deprecated、pydantic serializer 警告由故意传 `port='not-an-int'` 触发），不构成失败。

### 2.3 失败分类（既有 / 环境 / 本次）

| 用例 | 形态 | 取证 | 分类 |
|---|---|---|---|
| `test_q36_steer_integration.py::test_identity_gates_are_present` | 全量跑第 1 次失败（`steer_active()` 源码文本断言）；单跑 `python -m pytest tests/test_q36_steer_integration.py::test_identity_gates_are_present` → **1 passed in 0.05 s**；第 2、3 次全量未复现 | 该用例是对 `vendor/strata/.../q36_engine.cu` 的正则断言（`steer.cur().enabled && steer.tables_ok && steer.cur().n_units > 0`）。源码当前形态与正则匹配；失败仅在**全量顺序**下出现 ⇒ 顺序/状态敏感，污染源未定位 | **既有测试耦合**（非产品回归）；具体污染源「当前不可判定」 |
| `test_engine_patch.py::test_apply_test_runs_on_gpu` | 第 2 次失败：`STEER_APPLY_TEST_FAIL case=s1_tau0 field=launch rc=2 err=steer_apply_layer_launch: out of memory` | 失败时刻两卡各占 15–16 GB（他路 GPU 任务在跑）；用例本身要起 WSL CUDA 单元测试 | **环境（GPU 争用）** |
| `test_engine_patch.py::test_tables_test_runs` | 第 2 次失败：WSL 返回 `4294967295`、`Wsl/Service/ERROR_NETNAME_DELETED` | WSL 服务瞬时断连（非用例逻辑） | **环境（WSL 不稳）** |
| `test_cx_calib_jobs.py::test_job_reaches_done_with_eight_artifacts` | 第 2 次失败：`KeyError: 'de7eca6_20261213141336'` | 仅在同轮 WSL 失败后出现；第 1、3 次全量与单文件跑均通过 | **连带环境（作业状态受同轮失败影响）** |

结论：**本次回填/文档改动没有引入任何源码级回归**（本分支也未改源码）；CX-S 的 4 次失败全部落在「环境争用 / WSL 不稳 / 顺序敏感既有测试」三类，且第 3 次全量 0 failed。**但按 TR-9.2「两仓全量 0 failed」的严格口径，当前只能记「不稳定通过」，不能记「稳定 0 failed」。**

### 2.4 与 10:14 基线的差值

| 基线（`full_regression_20261213.md`，10:14） | 本轮（14:2x） |
|---|---|
| CX-S 738 passed / 5 skipped / 0 failed（743 项，90.17 s） | CX-S 866 passed / 9 skipped / 0 failed（875 项，135.84 s） |
| CX-O 6144 passed / 0 failed（274.38 s） | CX-O 6390 passed / 0 failed（297.24 s） |

- CX-S +132 项：`test_emotion171_registry.py` 12、`test_emotion171_schemas.py` 13、`test_steer_slots_256.py` 等新增；+4 skip 来自 256 槽构建/真机用例的条件跳过。
- CX-O +246 项：`test_affect_dynamics.py` 32、`test_affect_dynamics_config.py` 29、`test_affect_config_loader.py` 53、`test_affect_dream_chapters.py` 20、`test_dream_chapter_wiring.py` 10、`test_affect_exclusions.py` 6、`test_affect_excluded_entries.py` 2 等。

## 3. 契约校验

| 命令 | 结果 |
|---|---|
| `python tools/check_public_contracts.py` | **PASS**（probe_manifest / direction_job / direction_registry / gain_audit 四类真实产物；15 个 `.pyi` 签名映射；2 份配置默认值；`public` 基线 24 文件一致） |
| `python .trae/specs/implement-motivation-affect-engine/contracts/run_all_contracts.py` | **overall=PASS, steps=8, failed=0**（56 + 57 + 14 条 pytest 用例、root dispatch 16 行、scenarios 18 文件、ext scenarios 18 文件/41 匹配、runtime fixtures 3 文件、golden 2 行），耗时 7.7779 s |

> 副作用说明：`run_all_contracts.py` 自身会重写 `.trae/specs/implement-motivation-affect-engine/contracts/verify_report.json`（脚本文档化的默认行为），本分支未手工编辑该文件。

## 4. tasks 状态统计

| 状态 | 数量 | 任务 |
|---|---|---|
| `completed` | **10** | T0、T1、T3（仅 12 词，已注明）、T6a、T6b、T6c、T6d、T7b、T7c、T8 |
| `in_progress` | **4** | T2（480 篇 / pilot 未完成 / 全量未启动）、T4（0.4583 < 0.60）、T5（12 方向全 `draft`）、T7（链路通、A10 未跑、方向 `draft`） |
| `pending` | **1** | T9 总验收（交付条件未满足） |

关键口径：

- **T4 不写成 completed**：证据链完整（含混淆矩阵、PCA、根因分析），但性能门槛 0.60 未达（最佳 0.4583，差 0.1417），按「未达标 ≠ 完成」记 `in_progress` 并写明差距。
- **T5 / T7 不写成 completed**：注册与注入链路成立，但 `status=draft`、`injectable=0`，A10 未执行；T7 的 9 次注入只是链路证据。
- **T3 completed 有范围限定**：仅 12 词，94/106 词未提取，已在任务行显式标注。

## 5. checklist 勾选统计

```
勾选 43 / 55；缺口 12
A 需求方案 5/5      B 目录槽位 4/5      C 故事残差 3/7
D 验证几何 3/3      E 动力学 10/10      F 情绪派生 6/7
F2 旋钮 4/4         H 判定/Dream/排除 6/6  G 双线与交付 2/8
```

12 项缺口（逐条写在 `checklist.md` 对应行）：

1. B：显存增量 ≤8 MB 未测。
2. C：pilot 12 词 × ≥1200 篇未跑（现 120 篇）。
3. C：全量 127,200 篇未启动（现 480 篇）。
4. C：每篇 100–200 字 + 无词泄漏未满足（>200 字 23 篇 = 4.8%；泄漏 2 篇 = 0.42%）。
5. C：106 方向矩阵未齐（12/106）。
6. F：「3 方向真机 applied + units>0 + **A10 通过**」——A10 未跑。
7. G：两仓「0 failed」不稳定（CX-S 三次中两次有失败）。
8. G：契约未按 s0601 收敛（仍为 `drafts/`）。
9. G：AC-6/10/11/12 独立证据链与 rubric 未产出。
10. G：未达标项未按 `blocked` 标签书写（现用 `in_progress` + 缺口行）。
11. G：note / `.trae/documents/` 未更新、独立 Review 未发起。
12. G：整体交付说明（T9）未产出。

## 6. 三段交接

### 6.1 工程过程

见 §(1)：环境勘察 → CX-S 三次全量 → CX-O 全量 → 两项契约校验 → tasks/checklist 回填 → 失败归因取证。

### 6.2 交接状态

- 本分支产出已闭合：`tasks.md`、`checklist.md`、本报告、4 份 pytest 日志、2 份契约校验日志（`contracts_run_all_20261213.log`）。
- 仍由主线程承担：`current-note.md` / `.trae/documents/` 更新、GN-004 独立审查、台账 `actual agent id` 补录（rules-7）。
- 阻断链：T4（0.4583）→ T5（全 `draft`）→ T7（A10 未跑）→ T9（不可交付）。

### 6.3 最终结果

- 两仓数字：CX-S 875 项（866 / 865+1 / 862+3，135.84 / 126.79 / 138.83 s）；CX-O 6390 passed / 0 failed / 297.24 s。
- 失败分类：本次引入 **0**；环境 **2**（GPU 争用、WSL 断连）；既有测试耦合 **1**（顺序敏感，污染源不可判定）；连带 **1**。
- 契约：`check_public_contracts` PASS；`run_all_contracts` 8/8 PASS。
- tasks：completed 10 / in_progress 4 / pending 1。
- checklist：43/55。
- 未测：显存增量、A10、39 层标定、pilot / 全量规模、94/106 词方向、旧 16 sha 逐字节对拍。
