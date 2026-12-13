# 动机 v2（双仓）全量回归报告 — 2026-12-12

> 范围：CX-S（`c:\CX-S`）+ CX-O（`c:\CX-O`，服务端仓 `c:\CX-O\CX-O-SERVER`）。
> 目的：为 tasks.md / checklist.md 的台账刷新提供一次可复核的实测基线，并把失败按「既有 / 数据漂移 / 本次引入」分类。
> 口径：本报告只记录**实测**；`blocked` 不等于通过，stub/mock 通过不等于真机通过。

## 0. 一页结论

| 项 | 结果 | 判定 |
|---|---|---|
| CX-S 全量 `pytest -q`（`CX_STEER_SKIP_BUILD=1` + `CX_STEER_SKIP_E2E=1`） | **723 passed / 5 skipped / 0 failed**，92.42 s | 无新增失败 |
| CX-S `python tools/check_public_contracts.py` | **PASS**（schema / 真实产物 / stub 签名 / 配置默认值 / 基线 23 文件） | 契约面未破 |
| CX-O 仓库根 `pytest -q`（任务书原命令） | **41 个 collection error / 0 用例执行**，85.20 s | **既有结构问题**，非本次引入 |
| CX-O `CX-O-SERVER` 全量（真实基线口径） | 首跑 **6103 passed / 0 failed**（279.32 s）；第 2 跑 **6121 passed / 4 failed**（并发在途竞态，复跑全绿，见 §3.3）；收敛快照 **6125 passed / 0 failed**（279.77 s） | 无遗留失败 |
| CX-O autonomy/config 契约子集 | **144 passed**，1.92 s | 契约面未破 |
| 分支级（T3～T14） | 全部通过（单文件口径，见 §4） | 见 tasks.md 状态 |
| 本次引入的**遗留**缺陷 | **0**（4 项失败均为并发分支在途导致，已随分支收口消失） | 见 §3.3 |
| 数据漂移 | **1 处**：`current-note` 旧值 "CX-O 全量 5907 passed" 已被 6103 / 6125 取代（差值 196 / 218，来自本轮新增的 `test_affect_*`、`test_motivation_api.py`、`test_affect_deletion.py`） | 见 §3.2 |

## 1. 环境与命令

| 项 | 值 |
|---|---|
| 时间 | 2026-12-12 22:45–23:10（Asia/Shanghai） |
| OS / 时区 | windows，Asia/Shanghai |
| CX-S Python | 3.14.4（`python` 默认） |
| CX-O Python | `c:\CX-O\py311\Scripts\python.exe`（pytest 9.0.3） |
| CX-S 命令 | `$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q`（工作目录 `c:\CX-S`） |
| CX-O 命令（任务书） | `& 'c:\CX-O\py311\Scripts\python.exe' -m pytest -q`（工作目录 `c:\CX-O`） |
| CX-O 命令（真实基线） | 同上，工作目录 `c:\CX-O\CX-O-SERVER` |
| 契约检查 | CX-S `python tools/check_public_contracts.py`；CX-O `pytest tests/test_autonomy_contracts.py tests/test_autonomy_motivation.py tests/test_config.py -q` |

## 2. CX-S 结果

### 2.1 全量

```
723 passed, 5 skipped in 92.42s
```

5 个 skip 全部为**条件跳过**，不是失败：

| 位置 | 原因 |
|---|---|
| `tests/test_cx_calib_jobs.py:532` | `CX_CALIB_RUN_ENGINE=1` 未设置（真实引擎 probe 由主线程错峰执行） |
| `tests/test_q36_steer_integration.py:316` | `CX_STEER_SKIP_BUILD` 置位：跳过引擎构建 |
| `tests/test_q36_steer_integration.py:460` | `CX_STEER_SKIP_E2E` 置位：跳过真实模型运行 |
| `tests/test_q4lite_steer_integration.py:389` | `CX_STEER_SKIP_BUILD` 置位：跳过引擎构建 |
| `tests/test_q4lite_steer_integration.py:546` | `CX_STEER_SKIP_E2E` 置位：跳过真实模型运行 |

> 影响：真实 `--serve` 带图 E2E（`test_q36_steer_integration` 的 serve 握手）本轮**未执行**，原因是 GPU0 显存被外部占用（19,960/20,480 MiB）。这是 **T11 TR-11.3 / AC-15 未闭合的真实原因**，不是测试缺陷。

### 2.2 契约自检

`python tools/check_public_contracts.py` → `结论：PASS`（exit 0）。覆盖：`schema` 实例校验、真实产物（`data/generated/directions/*`、`data/reports/gain_audit.jsonl`）、stub 签名映射（`cx_serve/affect.pyi`、`cx_serve/decision_runtime.pyi`、`cx_serve/config.pyi` 等）、配置默认值、`public/BASELINE.json` **23 个文件**一致。

### 2.3 分支级（单文件复跑）

| Task | 测试文件 | 结果 |
|---|---|---|
| T4 | `tests/test_cx_steer_affect.py` | **33 passed**（0.34 s） |
| T7 | `tests/test_cx_serve_affect.py` | **38 passed**（1.18 s） |
| T9b | `tests/test_cx_serve_decision_runtime.py` | **21 passed**（0.54 s） |
| T10 | `tests/test_cx_serve_vision.py` | **15 passed**（1.67 s） |
| T10 装配 | `tests/test_cx_serve_vision_wiring.py` | **8 passed**（0.83 s） |

## 3. CX-O 结果与失败分类

### 3.1 仓库根目录 `pytest -q`（任务书原命令）：41 个 collection error

```
4 warnings, 41 errors in 85.20s
returncode=2（Interrupted: 41 errors during collection），0 个用例执行
```

**分类：既有（结构/环境），非本次引入。** 根目录无 `pytest.ini` / `pyproject` 的 `testpaths`，pytest 把整个单仓多子项目一次性收集，命中未安装依赖或路径不含 `conftest` 的目录：

| 子项目目录 | error 数 | 典型原因 |
|---|---|---|
| `CX-O-VoiceWorkStation/tests` + `engines/demucs/tools` | 18 | 子项目依赖未装 |
| `CXO-EvalKit/tests` | 9 | 子项目包未装 |
| `CXO-Tuner/tests` | 6 | 子项目包未装 |
| `docker/asr/sensevoice/tests` + `docker/llm` | 5 | docker 内测试不属于本机运行面 |
| `third_party/*` | 2 | 第三方仓库 |
| `DiffSinger/test_crepe.py`、`tools/test_score_to_ds.py` | 2 | 子工具脚本被当测试收集 |

结论：**该命令不能作为 CX-O 回归基线**；真实基线必须限定在 `CX-O-SERVER`（其自带 `conftest.py`）。建议后续在 `c:\CX-O` 增 `testpaths = ["CX-O-SERVER/tests", "CX-O-VoiceWorkStation/tests", "CXO-EvalKit/tests", "CXO-Tuner/tests"]` 或分仓运行——**本报告不改配置**（超出本分支权限）。

### 3.2 `CX-O-SERVER` 全量（真实基线）

| 轮次 | 时间 | 结果 | 说明 |
|---|---|---|---|
| 第 1 跑 | 22:47–22:52 | **6103 passed, 0 failed, 279.32 s** | 当时 `server/autonomy/core/affect/deletion.py`、`routers/motivation.py` 的 T15 真实删除路由**尚未落地** |
| 第 2 跑 | 22:58–23:03 | **6121 passed, 4 failed, 278.56 s** | 期间 T15/T13a 分支正在写盘，见 §3.3 |
| 第 3 跑 | 23:04–23:09 | **6125 passed, 0 failed, 279.77 s** | 写盘静默后重跑，作为收敛快照 |

**数据漂移（1 处）**：`current-note.md` 旧值 "CX-O 全量 5907 passed" 与本轮 6103/6121 不一致，差值为本轮新增的动机用例（`test_affect_*` 8 文件 + `test_motivation_api.py` + `test_affect_deletion.py`），属**测试增量**而非产品行为回退。旧值不作为基线使用。

### 3.3 第 2 跑的 4 项失败：并发在途竞态（非遗留缺陷）

| 失败用例 | 现象 | 根因 | 复跑 |
|---|---|---|---|
| `tests/test_affect_deletion.py::test_d09_retry_after_recovery_reaches_deleted` | `NameError: name 'datetime' is not defined` | T15 分支 22:59:06 正在写 `deletion.py`，收集/执行到中间字节 | 单文件复跑 **22 passed** |
| `tests/test_affect_deletion.py::test_d09b_retry_not_due_yet_is_skipped` | 同上 | 同上 | 同上 |
| `tests/test_motivation_api.py::test_deletion_placeholder_501` | `assert 200 == 501` | T13a 占位断言（期望删除端点 501）与 T15 已落地的真实删除路由冲突；`test_motivation_api.py` 于 22:59:39 被同批更新 | 单文件复跑 **41 passed** |
| `tests/test_motivation_api.py::test_deletion_progress_placeholder_501` | `assert 404 == 501` | 同上（未知 id 返回 404 而非 501 占位） | 同上 |

**分类：本次引入但在途已收口（transient）**。判定依据：文件 mtime 序列 `deletion.py 22:59:06` → `test_motivation_api.py 22:59:39` → 23:00 之后无写入；两个文件单独复跑全绿；失败内容是可解释的"占位断言 vs 真实实现"错配，而非功能回归。

> 教训（写给后续 T15 收口）：删除端点从"501 占位"转为"真实回执"时，**必须同批**改掉 `test_motivation_api.py` 的两条占位断言，否则全量会在并发窗口内假红。

### 3.4 第 3 跑（写盘静默 ≥4 min 后的收敛快照）

- 写盘静默确认：`server/`、`tests/` 下最近写盘为 22:59:39，第 3 跑启动于 23:04，间隔 >4 min。
- 结果：**6125 passed / 0 failed / 4 warnings，279.77 s**（`4 warnings` 为 pydantic serializer 既有告警，非失败）。较第 2 跑的 6121 多 4 个用例，来自 T15/T13a 收口后新增/改写的删除用例；**无任何失败**。

### 3.5 autonomy/config 契约子集

```
144 passed in 1.92s
```

命令：`pytest tests/test_autonomy_contracts.py tests/test_autonomy_motivation.py tests/test_config.py -q`。
覆盖：`public/schema/autonomy_*.schema.json` 为合法 draft-07 且最小合法实例校验通过、`autonomy_action` 非法 action 拒绝、`autonomy_config` 无 required 的可补全语义、`autonomy_state` status 枚举、`interface_stub/cxo_autonomy.pyi` 可 ast 解析；旧动机四字段与 `test_config.py` 配置面回归。

### 3.6 分支级（单文件复跑，写作时刻的稳定读数）

| Task | 测试文件 | 结果 |
|---|---|---|
| T3 | `tests/test_affect_event_store.py` | **19 passed** |
| T5 | `tests/test_affect_reducer.py` | **39 passed** |
| T6 | `tests/test_affect_evaluator.py` | **41 passed** |
| T8 | `tests/test_affect_policy.py` | **108 passed** |
| T10a | `tests/test_affect_calibration.py` | **45 passed** |
| T11 | `tests/test_affect_provider.py` | **79 passed** |
| T12 | `tests/test_affect_channels.py` | **48 passed** |
| T13a | `tests/test_motivation_api.py` | **41 passed**（首次单独跑出现 §3.3 的 2 项占位失配，同批更新后转绿） |
| T14 | `tests/test_affect_export.py` | **16 passed** |
| T15（在途，仅作参考） | `tests/test_affect_deletion.py` | **22 passed**（中间态，不代表 T15 闭合） |

## 4. 失败 / 跳过总分类

| 类别 | 数量 | 明细 |
|---|---|---|
| 既有失败（本机环境/结构） | 41 collection error（CX-O 根目录） | 单仓多子项目、子项目依赖未装、第三方与 docker 目录被收集；0 用例执行 |
| 数据漂移 | 1 | `current-note` 的 CX-O "5907 passed" 旧读数 vs 6103/6121（新增动机用例） |
| 本次引入（在途，已收口） | 4 | §3.3 的 2 个 `datetime` NameError + 2 个删除占位断言错配；均由并发 T15/T13a 分支写盘窗口造成，复跑全绿 |
| 本次引入（遗留） | **0** | — |
| 条件跳过（非失败） | 5（CX-S） | 引擎构建 ×2、真实模型运行 ×2、`CX_CALIB_RUN_ENGINE` 未设 ×1 |

## 5. 本轮回归**不能**证明的事（红线）

1. **AC-14 / AC-7**：请求级 decode 前绑定不存在（vendor 引擎无 `GBIND`/`BIND_OK`，`StubDecisionRuntime.bind_ack=false`、`ac14_proven=false`、`t4_ms/t5_ms` 恒 None）。T9 为 `blocked`。
2. **AC-15 真机闭环**：真实 CX-O provider→CX-S `/v1/chat/completions` 带图请求本轮**未成功**（GPU0 被占，`CX_STEER_SKIP_E2E=1`）。provider 79 passed 是 `httpx.MockTransport` 抓包等价基线。
3. **AC-5 / AC-12**：35B 引擎侧 block tap 与真实 35B 24 问执行均未产生（T1 的 tap 来自 HF `forward_hook`）。
4. **AC-9 / 前端**：vitest / tsc / E2E / s0402 Mock 回归**未跑**。
5. **AC-13**：无质量报告；六项 rubric（TR-5.3/6.3/10.4/10a.4/13.3/14.2）未独立评分。
6. **交付**：T15/T16 未开始；`HUMAN-DELIVERY` 未闭合；`GN-004` 在本轮之后**未再发起完整复审**（本分支为 subagent 上下文，须主线程拉起）。

## 6. 三段交接

### (1) 工程过程

22:45 读锚点（tasks.md / checklist.md / 两仓 current-note / spec contracts）→ 22:47 起跑 CX-S 全量与 CX-O 根目录全量 → 22:52 CX-O 根目录 41 collection error 定性、CX-S 723 passed → 23:00 CX-S 契约自检 PASS、CX-O autonomy 子集 144 passed、CX-O-SERVER 首跑 6103 passed → 23:03 第 2 跑 4 failed → 逐项定位 mtime 竞态并单文件复跑（`test_affect_deletion.py` 22 passed、`test_motivation_api.py` 41 passed）→ 23:04 起第 3 跑取收敛快照 → 回填 tasks.md / checklist.md / 两仓 current-note。

### (2) 交接状态

- CX-S：全量与契约**已闭合**（723/5/0 + PASS）。
- CX-O `CX-O-SERVER`：全量**已闭合**（6103 → 6121，无遗留失败）；根目录命令**不可用**（既有 41 错误，待主线程决定是否加 `testpaths`）。
- 分支台账：T3/T4/T7/T8 = completed；T2b/T5/T6/T9b/T10/T10a/T11/T12/T13a/T14 = in_progress；T1/T9 = blocked；T15/T16 = pending。
- 未闭合项全部写入 tasks.md 各 Task 的 Completion Evidence 与 checklist C 段缺口说明。

### (3) 最终结果

- 产出物：本报告；刷新后的 `tasks.md`（Status + Completion Evidence + 台账 + 三段交接）、`checklist.md`（C 段 8/18 勾选 + D 段 pytest 两行）、`c:\CX-S\current-note.md`、`c:\CX-O\current-note.md`。
- 验证结论：两仓均无遗留失败；41 项根目录收集错误与 4 项并发竞态均已定性，且不属于产品回归。
- 复现命令：见 §1；`CX-O` 真实基线请用 `cd c:\CX-O\CX-O-SERVER; & 'c:\CX-O\py311\Scripts\python.exe' -m pytest -q`。

## 附录 A：第 3 跑（收敛快照）原始读数

```
cd c:\CX-O\CX-O-SERVER
& 'c:\CX-O\py311\Scripts\python.exe' -m pytest -q
6125 passed, 4 warnings in 279.77s (0:04:39)
FAILED 行：无
```

4 条 warning 全部来自 `tests/test_gateway_handlers_config.py::TestConfigSetValidation::test_set_invalid_value_rejected_not_saved`
（pydantic 对 `port='not-an-int'` 的序列化告警），属既有告警，不构成失败。
