# 动机 v2（双仓）全量回归报告 — 2026-12-13

> 范围：CX-S（`c:\CX-S`）+ CX-O（`c:\CX-O`，服务端仓 `c:\CX-O\CX-O-SERVER`）+ 前端（`c:\CX-O\APP-Frontend`）。
> 目的：为 F 系列修复批（F-01/F-02/F-03/F-04/F-07/F-08 + 4 个真实失败）提供一次**独立、可复核**的全量基线，并把失败/未执行项与通过数严格分列。
> 口径：本报告只记录**本轮实测**。`blocked` / `skipped` / `未执行` 一律不计入通过数；stub/mock 通过不等于真机通过。

## 0. 一页结论

| 项 | 结果 | 判定 |
|---|---|---|
| CX-S 全量 `pytest -q`（`CX_STEER_SKIP_BUILD=1` + `CX_STEER_SKIP_E2E=1`） | **738 passed / 5 skipped / 0 failed**，90.17 s，exit 0 | 无失败 |
| CX-O `CX-O-SERVER` 全量 `pytest -q tests` | **6144 passed / 0 failed / 4 warnings**，274.38 s，exit 0 | 无失败 |
| 前端 `npx tsc --noEmit` | **EXIT=0**（仅 npm 配置告警，无类型错误） | PASS |
| 前端 `npx vitest run` | **106 文件 / 942 用例 passed**，22.67 s，EXIT=0 | PASS |
| 本次引入的失败 | **0** | — |
| 既有失败（复跑确认） | **0** | — |
| 未执行项（不计入通过） | 真机引擎 probe 1、真实 q36/q4-lite E2E 4（条件跳过）；CX-O 仓库根 `pytest` 未作为基线执行 | 见 §5 |

## 1. 环境与命令

| 项 | 值 |
|---|---|
| 时间 | 2026-12-13 10:02–10:14（Asia/Shanghai） |
| OS / 时区 | Windows 11（10.0.26200）/ Asia/Shanghai |
| CX-S Python | 3.14.4（`python` 默认） |
| CX-O Python | `c:\CX-O\py311\Scripts\python.exe`（pytest 9.0.3） |
| CX-S 命令 | `$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q`（cwd `c:\CX-S`） |
| CX-O 命令 | `& 'c:\CX-O\py311\Scripts\python.exe' -m pytest -q tests`（cwd `c:\CX-O\CX-O-SERVER`） |
| 前端命令 | `npx tsc --noEmit`；`npx vitest run`（cwd `c:\CX-O\APP-Frontend`，`node_modules` 存在） |
| 附带核验 | `python .trae/specs/implement-motivation-affect-engine/contracts/snapshot.py --check`；两仓三份 schema `Get-FileHash`；`public/test_samples` 目录清单 |

## 2. CX-S 结果

### 2.1 原始读数

```
738 passed, 5 skipped in 90.17s (0:01:30)
PYTEST_EXIT=0
```

### 2.2 5 个 skip（条件跳过，不是失败）

| 位置 | 原因 |
|---|---|
| `tests/test_cx_calib_jobs.py:532` | 未设置 `CX_CALIB_RUN_ENGINE=1`（真实引擎 probe 由主线程错峰执行） |
| `tests/test_q36_steer_integration.py:316` | `CX_STEER_SKIP_BUILD` 置位：跳过引擎构建 |
| `tests/test_q36_steer_integration.py:460` | `CX_STEER_SKIP_E2E` 置位：跳过真实模型运行 |
| `tests/test_q4lite_steer_integration.py:389` | `CX_STEER_SKIP_BUILD` 置位：跳过引擎构建 |
| `tests/test_q4lite_steer_integration.py:546` | `CX_STEER_SKIP_E2E` 置位：跳过真实模型运行 |

> 影响：真实 `--serve` 带图 E2E 未执行。这与 2026-12-12 报告一致，仍是 T11 TR-11.3 / AC-15 未闭合的真实原因，不是测试缺陷。

### 2.3 与上一基线的差值

- 2026-12-12：**723 passed / 5 skipped / 0 failed**（92.42 s）→ 本轮 **738 / 5 / 0**（+15）。
- 差值来源：后续分支新增用例（删除/聚合、AC-13 评估、T2b 稳定性探针、前端侧无影响），**未删除或改写既有用例**。

## 3. CX-O 结果

### 3.1 原始读数

```
6144 passed, 4 warnings in 274.38s (0:04:34)
PYTEST_EXIT=0
```

4 条 warning 均为既有告警，不构成失败：

| warning | 来源 | 性质 |
|---|---|---|
| `on_event is deprecated` ×2 | `CX-O-SERVER/api_server.py:76`、fastapi 内部 | 既有 DeprecationWarning |
| `verify=<str> is deprecated` | `tests/test_cxfc_computer_control.py::test_refresh_plugin_keeps_token_and_fingerprint` | 既有 DeprecationWarning |
| Pydantic serializer warning | `tests/test_gateway_handlers_config.py::TestConfigSetValidation::test_set_invalid_value_rejected_not_saved` | 故意传 `port='not-an-int'` 触发的既有告警 |

### 3.2 与上一基线的差值

- 2026-12-13 台账读数：**6135 passed / 0 failed**（未落独立日志）。
- 本轮：**6144 passed / 0 failed**（+9）。
- 差值来源：本批新增 `tests/test_affect_config_binding.py`（**9 例**：CFG-01/02/02b/03/04/05/06/06b/07），与 `6135 + 9 = 6144` 逐数对齐；无删改用例。
- 2026-12-12 基线为 6125（279.77 s）；增量为 T15 删除用例、T13a/T13b 与本次 9 例。

### 3.3 失败清单

**无。** 本轮 `FAILED` 行数为 0。

## 4. 前端结果

### 4.1 `tsc --noEmit`

```
npm warn Unknown project config "electron_mirror" ...
npm warn Unknown project config "electron_builder_binaries_mirror" ...
TSC_EXIT=0
```

两条 npm 告警属 `.npmrc` 未知配置项，与类型检查无关；无 TS 错误输出。

### 4.2 `npx vitest run`

```
Test Files  106 passed (106)
     Tests  942 passed (942)
  Duration  22.67s
VITEST_EXIT=0
```

- stderr 中的 `ECONNREFUSED 127.0.0.1:8000` / `WebSocket connection error` 是 `App.test.tsx` 在"后端不可达"场景下的**预期日志**，对应用例通过。
- 与 2026-12-12 s0402 闸门（106 文件 / 929 用例）相比 **+13 例**，正是 T13b 增补的删除 UI 用例（此前 13 例未进 22:13 闸门日志）。本轮已全部纳入并通过。
- 本报告只覆盖 `tsc` + `vitest`；Playwright 与 Mock 回归未在本轮重跑（上轮 PASSED 证据见 `c:/CX-O/.trae/documents/test_reports/frontend_gate_20261212_221500/`）。

## 5. 失败 / 跳过 / 未执行总分类（不并入通过数）

| 类别 | 数量 | 明细 |
|---|---|---|
| 本次引入失败（CX-S / CX-O / 前端） | **0** | — |
| 既有失败（复跑确认） | **0** | — |
| 条件跳过（CX-S） | 5 | 引擎构建 ×2、真实模型运行 ×2、`CX_CALIB_RUN_ENGINE` 未设 ×1 |
| 未执行（不计入通过） | 见下 | — |

**未执行项（明确不计入通过数）**

1. **CX-O 仓库根 `pytest`**：未在本轮作为基线执行。2026-12-12 已定性为**既有结构问题**（单仓多子项目、无 `testpaths`、子项目依赖未装 → 41 collection error / 0 用例）。本仓真实基线固定为 `CX-O-SERVER`。
2. **真实引擎 probe**：`CX_CALIB_RUN_ENGINE=1` 未设，1 例 skip。
3. **真实 q36 / q4-lite E2E**：`CX_STEER_SKIP_BUILD` / `CX_STEER_SKIP_E2E` 置位，4 例 skip。
4. **Playwright 与 s0402 Mock 回归**：本轮未重跑（沿用上轮 PASSED 证据，见 §4.2）。
5. **真实 35B 判定 / 带图闭环 / 20 轮真机一次编码**：依赖 T9a（vendor `GBIND`/`BIND_OK`），本轮未产生。

## 6. 附带核验（F 系列证据）

| 项 | 实测 |
|---|---|
| F-01 快照完整性 | `snapshot.py --check` → `PASS fingerprint b9a0385d… files=99`、`failures=0`、`elapsed=226.3ms`（2026-12-13 10:03:07） |
| F-07 两仓同字节 | `motivation_v2` = `1d36b29e…c286`、`_ext` = `b3a80d53…c89d`、`_error_codes` = `2b7044ba…ca22`；三对 `Get-FileHash` 各自相等 |
| F-08 test_samples 集合 | `direction_job.json`(17522 B) / `direction_registry.json`(1485 B) / `gain_audit.jsonl`(6184 B) / `probe_manifest.json`(2059 B)，共 4 件 |

> ⚠️ **工具日志披露**：执行 `snapshot.py --check` 时，脚本重算了 `verify_report` 的内容 sha 并打印"内容 sha 变化（有效复跑）"，但**未落盘改写** `contracts/verify_report.json`（事后实测 mtime 仍为 `2026-12-13 09:52:25`、3779 B）；复跑输出 `verify_report overall=PASS 与快照记录一致`，契约字节未变。

## 7. 本轮回归**不能**证明的事（红线）

1. **AC-14 / AC-7**：请求级 decode 前绑定不存在（无 `GBIND`/`BIND_OK`，`bind_ack=false`），T9 仍 blocked。
2. **AC-15 真机闭环**：真实 CX-O provider→CX-S `/v1/chat/completions` 带图请求未成功；provider 全绿是 `httpx.MockTransport` 抓包等价基线。
3. **AC-5 / AC-12**：35B 引擎侧 block tap 与真实 35B 24 问执行均未产生。
4. **AC-13**：无质量报告；六项 rubric（TR-5.3/6.3/10.4/10a.4/13.3/14.2）未独立评分。
5. **AC-9 / 前端**：Playwright 与 Mock 回归未在本轮重跑；B5–B12 专属 E2E 仍未编写。
6. **AC-10 / T15**：双仓删除未联调真实 HTTP（同进程/替身）。
7. **交付**：T16 未开始；`HUMAN-DELIVERY` 未闭合；GN-004 交付前审查未发起。

## 8. 三段交接

### (1) 工程过程

10:02 启动两仓全量（后台）→ 10:03 独立复跑 `snapshot.py --check`（files=99 / failures=0）→ 10:05 核验两仓三份 schema SHA256 三对相等、`public/test_samples` 四件 → 10:06 `tsc --noEmit`（EXIT=0）→ 10:07 `vitest run`（106 文件 / 942 用例）→ 10:08 CX-S 全量同步复跑（738/5/0）→ 10:10–10:14 CX-O `CX-O-SERVER` 全量同步复跑（6144/0/0）→ 汇总结论与失败分类。

### (2) 交接状态

- CX-S：全量**已闭合**（738/5/0，skip 全部为条件跳过）。
- CX-O `CX-O-SERVER`：全量**已闭合**（6144/0/0）；根目录命令仍不可用（既有结构问题，未改配置）。
- 前端：`tsc` + `vitest` **已闭合**（942 用例）；Playwright/Mock 回归本轮**未执行**。
- F 系列：F-01/F-02/F-03/F-04/F-07/F-08 与 4 个真实失败均有实体证据（见 §6 与 `20261213_模块0_动机v2_F系列修复批.md`）。
- 未闭合项：N-01/N-02/N-03/N-06/N-07（登记补全 / 治理追认 / 待裁决）；N-04/N-05 由本批补录与 CHANGELOG 修正，待复验。

### (3) 最终结果

- 产出物：本报告；`c:\CX-S\.trae\documents\20261213_模块0_动机v2_F系列修复批.md`；CX-O `public/schema/CHANGELOG.md` `[1.18.0]` `$id` 修正；CX-O 双仓同步锚点三段交接更新。
- 验证结论：两仓与前端本轮**零失败**；差值（CX-S +15、CX-O +9、前端 +13）全部由新增用例解释，无删改既有用例。
- 复现命令：见 §1。CX-O 真实基线必须限定 `CX-O-SERVER`，不得用仓库根目录。
