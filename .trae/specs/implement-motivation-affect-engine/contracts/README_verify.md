# 契约全量验证入口（README_verify）

> 面向 T2a/T2b 契约冻结与 T16 交付前校验的**单一入口**。本文档是 `contracts/` 的验证口径说明书，
> 与 `contracts/README.md`（契约分层说明）互补：前者说"怎么验"，后者说"契约是什么"。
>
> 本目录是 Spec 批准后的工作草案，不是 `public/`；全绿**只代表草案内部自洽**，
> 不等于 GN-004 契约审查通过，也不等于 `HUMAN-CONTRACT-FREEZE` 已完成。

## 一、入口与用法

脚本：`contracts/run_all_contracts.py`（纯标准库 + 已安装的 `pytest` / `jsonschema`）

```powershell
# 全量（任意 cwd 均可，脚本按自身路径解析所有目标）
python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py

# 只跑指定步骤（可重复，也可逗号分隔）
python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py --only gen_golden_check
python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py --only pytest_golden,gen_golden_check

# 指定机器可读汇总落点
python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py --json-out D:\tmp\verify.json
```

| 选项 | 默认 | 说明 |
| --- | --- | --- |
| `--json-out` | `<contracts>/verify_report.json` | 机器可读汇总路径；相对路径按 `contracts/` 解析 |
| `--only` | 不传 = 全量 | 只跑指定 `name`；未知 `name` 直接以退出码 2 报错并列出全部可选步骤 |

退出码：`0` = overall PASS；`1` = 有失败步；`2` = 用法错误（如 `--only` 写了不存在的步骤）。

产出 `verify_report.json` 结构：

```json
{
  "generated_at": "2026-12-12T16:45:44+08:00",
  "python": "3.14.4", "python_executable": "C:\\Python314\\python.exe",
  "contracts_root": "...\\contracts",
  "network_policy": "proxy=http://127.0.0.1:9 + signature-scan(13 patterns)",
  "total_elapsed_ms": 8261.8,
  "steps": [{"name": "...", "title": "...", "cmd": "...", "rc": 0, "elapsed_ms": 1787.6,
             "summary": "passed=22 failed=0 errors=0 skipped=0",
             "status": "PASS", "network_hits": [], "reasons": []}],
  "overall": "PASS",
  "failures": []
}
```

## 二、判定口径

1. **全绿才可送契约审查**：8 个步骤 returncode 全为 `0`，且 `failures` 为空数组、`overall == "PASS"`，
   方可把本轮结果作为 GN-004 契约审查 / T16 交付前的证据。
2. **任一步非 0 即整体失败**：不跳过、不忽略、不用"其它步都过了"折抵。
   失败步不会中断后续步骤——一次跑完以便看清全部问题，但 `overall` 仍为 `FAIL`。
3. **联网即失败**：子进程的 `http_proxy/https_proxy/all_proxy` 被指向不可达回环 `127.0.0.1:9`，
   任何真实外联快速失败；同时扫描输出中的联网特征（`_RefResolutionError`、`Connection refused`、
   `ProxyError`、`Max retries exceeded`、`getaddrinfo failed` 等 13 个模式），命中即把该步判为 `FAIL`
   并在 `reasons` 中写明"疑似联网尝试"，**即使它的 returncode 是 0**。
   （说明：为不向仓库写入额外文件，未采用 `sitecustomize` 注入 socket 级拦截，而是"代理置死 + 输出特征扫描"
   双重手段；若出现真实外联，必然在上述两条通道之一暴露。）
4. **只读验证**：脚本与 8 个步骤都不修改 schema / 夹具 / 测试（`gen_golden.py` 只允许 `--check`，
   不写文件）。因此本入口可在 T16 反复执行。
5. **失败即暴露，不改脚本变绿**：某步失败时，修复对象是失败的契约或夹具本身；禁止通过放宽断言、
   删步骤、改判定口径让结果变绿。

## 三、每步含义

| # | name | 目标 | 验证内容 |
| --- | --- | --- | --- |
| 1 | `pytest_contract_drafts` | `fixtures/test_contract_drafts.py` | core schema 正反样例、`.pyi` 可解析与签名一致、错误码完整性、canonicalization、根 `oneOf` 分流；含"跨文档 `$ref` 必须离线解析"的联网断言 |
| 2 | `pytest_golden` | `fixtures/golden/test_gen_golden.py` | golden 生成器的 canonical 字节与 sha256 稳定性（生成器被改动即失败） |
| 3 | `pytest_bench` | `bench/test_bench_contract.py` | bench 输入/策略契约、`bench_policy.py` 命令行子进程路径与 stdout JSON 契约、仅标准库依赖、禁联网静态检查 |
| 4 | `check_root_dispatch` | `fixtures/check_root_dispatch.py` | 根 `oneOf` 每个样例**唯一命中**且根校验 0 error，且互斥来自定义级（根 `oneOf` 不得出现 `not()` 补丁） |
| 5 | `validate_scenarios` | `mock/scenarios/validate_scenarios.py` | 17 个 mock 场景夹具：JSON 可解析 + 内嵌对象过 main schema definition，含 negative control 证明校验非空转、`timestamp-gate` 对照证明 `date-time` 已强制 |
| 6 | `validate_ext_scenarios` | `mock/scenarios/ext/validate_ext_scenarios.py` | 15 个 ext 夹具按 `index.json → ext_scenarios` 逐条校验，跨文档 `$ref` 只走本地 store，含 projection 与 `equals_schema_default` 检查、时间戳强制与 `find_invalid_timestamps()` 扫描 |
| 7 | `validate_runtime_fixtures` | `runtime/runtime_fixtures/validate_runtime_fixtures.py` | `visual_handle` / `engine_timing` 样例过 schema + 跨字段不变量（`vision_handle=sha[:32]`、`engine_img_key=handle[:16]`、`nx*ny=n_rows`、`t0~t6` 非递减、首 token 后拒绝不得整轮重试） |
| 8 | `gen_golden_check` | `fixtures/golden/gen_golden.py --check` | 现有 golden 文件与其 `.sha256` 是否仍自洽（只校验，不重写） |

计数摘要口径：pytest 步骤取 `passed/failed/errors/skipped` 计数；脚本步骤取脚本自身输出的
`failures=N`、`[INFO] PASS` 行数、`[ERROR]` 行数以及 `files=/indexed=/matched=/branches=` 计数。

## 四、当前真实运行结果

环境：Python 3.14.4 / pytest 9.0.3 / jsonschema 4.26.0，Windows，cwd 为 `contracts/`（脚本内部 cwd 无关，早前已用 `C:\` 验证）。

```text
[2026-12-12 19:44:12] [INFO] contracts 验证开始：8/8 步，cwd=C:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts
[2026-12-12 19:44:12] [INFO] python=3.14.4 联网策略=代理置死(http://127.0.0.1:9)+输出特征扫描
[2026-12-12 19:44:14] [INFO] PASS pytest_contract_drafts rc=0 elapsed=2101.5ms  passed=50 failed=0 errors=0 skipped=0
[2026-12-12 19:44:15] [INFO] PASS pytest_golden rc=0 elapsed=1256.9ms  passed=57 failed=0 errors=0 skipped=0
[2026-12-12 19:44:18] [INFO] PASS pytest_bench rc=0 elapsed=2907.1ms  passed=14 failed=0 errors=0 skipped=0
[2026-12-12 19:44:19] [INFO] PASS check_root_dispatch rc=0 elapsed=597.7ms  failures=0 PASS行=16 branches=9
[2026-12-12 19:44:19] [INFO] PASS validate_scenarios rc=0 elapsed=423.7ms  failures=0 PASS行=31 files=18 indexed=18
[2026-12-12 19:44:20] [INFO] PASS validate_ext_scenarios rc=0 elapsed=411.1ms  failures=0 PASS行=29 files=15 indexed=15 matched=32
[2026-12-12 19:44:20] [INFO] PASS validate_runtime_fixtures rc=0 elapsed=332.5ms  failures=0 PASS行=10 files=3
[2026-12-12 19:44:20] [INFO] PASS gen_golden_check rc=0 elapsed=183.5ms  failures=0 PASS行=2
[2026-12-12 19:44:20] [INFO] overall=PASS steps=8 failed=0 elapsed=8216.6ms
```

| # | 状态 | 步骤 | rc | 耗时(ms) | 计数摘要 |
| --- | --- | --- | --- | --- | --- |
| 1 | PASS | pytest_contract_drafts | 0 | 2101.5 | passed=50 failed=0 errors=0 skipped=0 |
| 2 | PASS | pytest_golden | 0 | 1256.9 | passed=57 failed=0 errors=0 skipped=0 |
| 3 | PASS | pytest_bench | 0 | 2907.1 | passed=14 failed=0 errors=0 skipped=0 |
| 4 | PASS | check_root_dispatch | 0 | 597.7 | failures=0 PASS行=16 branches=9 |
| 5 | PASS | validate_scenarios | 0 | 423.7 | failures=0 PASS行=31 files=18 indexed=18 |
| 6 | PASS | validate_ext_scenarios | 0 | 411.1 | failures=0 PASS行=29 files=15 indexed=15 matched=32 |
| 7 | PASS | validate_runtime_fixtures | 0 | 332.5 | failures=0 PASS行=10 files=3 |
| 8 | PASS | gen_golden_check | 0 | 183.5 | failures=0 PASS行=2 |

**当前 overall = PASS，failures = []（8/8 步，未见联网特征）。**
落盘证据：`contracts/verify_report.json`（`generated_at=2026-12-12T19:44:20+08:00`，同一次运行）；快照见 §九。

> 计数会随并行分支新增用例而增长（同一目录的其它分支仍在补 schema / 夹具 / 用例：
> 16:44:59 是 `passed=21`、17:10:54 是 `passed=27`、17:16:24 起稳定为 `passed=38`、18:49 起为 `passed=44`、
> **19:44 起为 `passed=50`**；`check_root_dispatch` 的 `samples` 已补到与 `branches` 同值 9，`PASS行` 由 13 增至 16）。
> 18:49 那一轮的增量来自 F-11 接通时间戳强制（`validate_scenarios` PASS行 28→30、`validate_ext_scenarios`
> 25→29）与 P-11 新增 `ext/payload.observation_visual.json`（`files` 14→15、`matched` 29→32）；
> 19:44 这一轮为 D-09/D-15/D-22/D-23 裁决落地后的读数（`pytest_contract_drafts` 44→50 项、
> `validate_scenarios` `files` 17→18 且 `PASS行` 30→31，来自 D-09 的 `vision.missing_reason.json`）。
> 因此 `passed/failed` 的绝对值只对某一次运行有意义，判定只看 `rc`、`overall` 与 `failures`。

补充行为验证（不写任何仓库文件）：

- `--only nope` → 退出码 2，并列出 8 个可选步骤名。
- 失败路径已实证：把步骤指向不存在的目标文件时，`_run_step` 返回 `status=FAIL, rc=2, reasons=["returncode=2"]`。
- 联网特征检测已实证：对含 `_RefResolutionError ... Connection refused` 的文本，`_network_hits` 返回 3 个命中特征。

## 五、时间戳（`format: date-time`）校验方案

### 5.1 环境事实（2026-12-12 实测）

| 项 | 实测值 |
| --- | --- |
| jsonschema | 4.26.0 |
| `FormatChecker()` 已注册检查器 | 10 个：`color / date / email / idn-email / idn-hostname / ipv4 / ipv6 / regex / time / uuid` |
| 是否含 `date-time` | **否** |
| 原因 | 环境未安装 `rfc3339-validator`（也未安装 `strict_rfc3339`），jsonschema 因此不注册该格式 |
| 后果 | `{"type":"string","format":"date-time"}` 被**静默忽略**：`Draft7Validator(..., format_checker=FormatChecker()).is_valid("not-a-timestamp")` → `True`（0 error） |

受影响的 schema 位置（共 5 处）：

- `motivation_v2.schema.json#/definitions/timestamp`（所有 `ts` / `expires_at` / `started_at` / `updated_at` 都引用它）
- `motivation_v2.schema.json#/definitions/deletionReceipt/properties/next_retry_at`
- `motivation_v2_ext.schema.json#/definitions/deletionTombstonePayload/properties/next_retry_at`
- `runtime/visual_handle.schema.json:72`、`:77`

### 5.2 现行口径：由 validator helper 强制

RFC3339 由 `contracts/fixtures/_validator.py::check_timestamp()` **用 `datetime.fromisoformat` + 显式语法正则强制**：

1. **语法层**：必须形如 `YYYY-MM-DDTHH:MM:SS[.ffffff](Z|±HH:MM)`，**必须带偏移**——无时区的本地时间不是 RFC3339 UTC，直接拒；
2. **语义层**：`datetime.fromisoformat` 实际解析，拒绝 `2026-13-45T99:99:99Z`、`2026-02-30T00:00:00Z` 这类"形状对但日期非法"的值；
3. **注册方式**：`make_format_checker()` 用 `FormatChecker.checks("date-time", raises=ValueError)` 在**本模块自建实例**上注册，
   不改 jsonschema 全局表，因而对未迁移脚本零影响；`enforce_timestamps=False` 可退回原生行为用于对拍。

验收证据（不写任何文件）：

```powershell
python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\_validator.py --self-test
```

→ 19 项全部 PASS、`failures=0`（含"原生 FormatChecker 放行 `not-a-timestamp`（环境缺口）"、"helper 拒绝"、
"关闭开关退回原生行为"三条对照，见 §四 之外的独立自检，不进入 8 个步骤）。

### 5.3 接入进度（F-11：2 个入口已接入 / 3 个待接入）

**已接入 2 个入口（2026-12-12，第 1 批）**：

| 入口 | 接入方式 | 实测 |
| --- | --- | --- |
| `mock/scenarios/validate_scenarios.py` | `validate_definition()` → `Draft7Validator(..., format_checker=make_format_checker())` | `files=17 indexed=17 failures=0`，含 3 条 `timestamp-gate` 对照 PASS |
| `mock/scenarios/ext/validate_ext_scenarios.py` | `validator_for()` → 同上 | `files=15 indexed=15 matched=32 failures=0`，含 3 条 `timestamp-gate` 对照 PASS |

两个入口都只是**替换校验器构造**，断言一条未放宽；并额外用 `find_invalid_timestamps()`
对整份夹具做一次"形似时间戳即必须合法"的扫描，把 `expected` 等**未被 schema 覆盖**的位置也纳入口径。
非空转证据：同一合法事件只把 `ts` 换成 `2026-12-12T16:45:44`（缺时区）或 `2026-02-30T00:00:00Z`（非法日期）后
即被拒绝——原生 `FormatChecker()` 在未接线时会放行这两个值。

**剩余 3 个待接入**：`fixtures/test_contract_drafts.py`、`fixtures/check_root_dispatch.py`、
`runtime/runtime_fixtures/validate_runtime_fixtures.py`。因此**这 3 步覆盖的校验路径对非法时间戳仍不设防**，
接入方式与约束见 §六。即：**"全量 PASS" ≠ "所有路径的时间戳合法"**，只能说"两个场景夹具入口的时间戳已强制"。

### 5.4 `rfc3339-validator` 是否安装

- **本批不自动安装**（未执行任何 `pip install`），是否安装由人类决定。
- 若安装：`FormatChecker()` 会自动多出 `date-time` 检查器，既有脚本**不改代码**即开始拦非法时间戳；
  代价是该包进入运行时依赖，需同步 `public/dependencies/` 与两仓环境说明。
- 不安装也不阻塞：`check_timestamp()` 是自包含实现，零第三方依赖。
- 建议（非裁决）：保持不安装、走 §六 的 helper 迁移，避免为一条格式校验引入新运行时依赖。

## 六、统一校验器 helper：`contracts/fixtures/_validator.py`（F-19）

### 6.1 它统一了什么

| 能力 | 实现 | 状态 |
| --- | --- | --- |
| 多/双文档 store | `STORE` 按 `$id` / 基址+文件名 / 纯文件名三别名登记 main / ext / config / cx_o 四份文档（config 与 cx_o 的 `$id` 恰等于"基址+文件名"，故去重后实际 8 个键） | 新建 |
| 禁网 | `forbid_remote()` 挂在 resolver 的 `http`/`https` handler 上，未挂载 URI 直接 `AssertionError` | 新建 |
| 可强制 `format: date-time` | `make_format_checker()` 实例级注册检查器（§5.2） | 新建 |
| 稳定错误顺序 | `iter_errors()` 按 `str` 排序，`validate()` 抛首条 | 新建 |
| 根 `oneOf` 分流校验 | `validate(x, "main")`（`definition=None`）直接校验根 schema | 新建 |

> ✅ P-08 已闭合（2026-12-12）：`_validator.py` 第 76 行附近的过期注释已改为事实——四份文档
> `$id` 齐备（`config.$id == BASE + "motivation_v2_config.schema.json"`、`cx_o.$id == BASE + ...` 实测均为 `True`），
> 三别名去重后 store 实际 8 个键，与注释描述一致。

### 6.2 各脚本统一调用迁移台账（F-11）

| 脚本 | 接入状态 | 实际改动 |
| --- | --- | --- |
| `mock/scenarios/validate_scenarios.py` | **已接入（第 1 批）** | `validate_definition()` 的 `Draft7Validator` 增 `format_checker=make_format_checker()`；新增 `timestamp_gate_control()` 对照 + `find_invalid_timestamps()` 夹具级扫描 |
| `mock/scenarios/ext/validate_ext_scenarios.py` | **已接入（第 1 批）** | `validator_for()` 的 `FormatChecker()` → `make_format_checker()`；新增 `timestamp_gate_control()` 对照 + `find_invalid_timestamps()` 夹具级扫描 |
| `runtime/runtime_fixtures/validate_runtime_fixtures.py` | 待接入（第 2 批） | `Draft7Validator(schema, format_checker=FormatChecker())` → `make_format_checker()` |
| `fixtures/test_contract_drafts.py` | 待接入（第 2 批） | 自建 `DOCUMENTS` 双 store + `FormatChecker` → 换 helper；**断言一条不动** |
| `fixtures/check_root_dispatch.py` | 待接入（第 2 批） | 自建 resolver、无 format checker → `validator_for("main")` |

helper 的加载方式：两个已接入脚本都用 `importlib.util.spec_from_file_location("contracts_validator_helper", ...)`
按文件路径加载 `contracts/fixtures/_validator.py`（与 `validate_scenarios.load_provider()` 同一模式），
不插入 `sys.path`、不改 jsonschema 全局 `FormatChecker` 表。

迁移约束（防"改绿"）：

1. 只允许**替换校验器构造**，不得同时放宽任何断言；
2. 迁移后必须 `--only <该步>` 单跑 + 全量跑一次，两者都 PASS 才算完成；
3. 迁移会让**原本通过的夹具因非法时间戳变红**——此时修夹具，不得关检查器
   （第 1 批实测：32 个场景夹具的时间戳全部已是合法 RFC3339，无需修夹具；D-09 补 `vision.missing_reason.json` 后现为 33 个，同批实测同样合法）；
4. 本 helper 零第三方依赖，不得以"需要 `rfc3339-validator`"为由推迟迁移；
5. 剩余 3 个入口（`test_contract_drafts` / `check_root_dispatch` / `runtime`）由后续批次接入，
   接入时同样只换校验器构造，**不得**为迁就夹具而放宽 `date-time`。

### 6.3 `$id` 与"分目录后相对 `$ref` 仍可解析"实测（2026-12-12）

`motivation_v2_config.schema.json` 已带 `$id`，与 main / ext / cx_o 同前缀：

| 文档 | `$id` |
| --- | --- |
| main | `https://cx-s.local/specs/implement-motivation-affect-engine/contracts/core/motivation_v2.schema.json` |
| ext | `https://cx-s.local/specs/implement-motivation-affect-engine/contracts/core/motivation_v2_ext.schema.json` |
| **config** | `https://cx-s.local/specs/implement-motivation-affect-engine/contracts/core/motivation_v2_config.schema.json` |
| cx_o | `https://cx-s.local/specs/implement-motivation-affect-engine/contracts/core/cx_o_autonomy_motivation_v2.schema.json` |

`BASE = main.$id 去掉文件名` = `.../contracts/core/`，且 `config.$id == BASE + "motivation_v2_config.schema.json"`（实测 `True`）。

**为什么必须补 `$id`**：`cx_o` 草案用**裸文件名相对 `$ref`** 引用其他文档
（`motivation_v2_config.schema.json#/properties/mode`、`motivation_v2_ext.schema.json#/definitions/needDescriptor/...`）。
相对引用按"引用方文档的 base URI"解析——base URI 取 `$id` 而非磁盘路径，因此四份文档分别落进
`public/schema/`、`public/config_template/` 等不同目录后，解析结果仍是各自的 `$id` 全量 URL，
只要校验器把四份文档**按 `$id` 挂进同一 store** 就可离线命中；没有 `$id` 时 base URI 只能回落到
"磁盘同目录"，一旦分目录即退化为联网解析。

实测证据（`python` 内联，不写任何文件；`store` **只按 `$id` 登记**，不带"纯文件名"别名，等价于分目录后只剩 `$id` 可用）：

| 检查 | 结果 |
| --- | --- |
| 4 文档 store 键数（三别名去重后） | 8 个键，含 4 个 `$id` + 3 个裸文件名 + 1 个基址别名 |
| `cx_o` 相对 `$ref` → 解析结果 URL | `.../core/motivation_v2_config.schema.json#/properties/mode`（命中 config） |
| 同上 → 取到的目标子 schema | `{"enum": ["off","observe","shadow","enabled"], "default": "shadow"}` |
| `motivation_v2_ext.schema.json#/definitions/needDescriptor/properties/initial_value` | 解析到 ext 的 `$id` URL，目标为 `{"$ref": "motivation_v2.schema.json#/definitions/unitInterval"}`（ext→main 同样靠 `$id` 二次解析） |
| `#/definitions/needOverride`（文档内引用） | 解析到 cx_o 的 `$id` URL |
| 合法 cx_o 样本 / 坏 `mode` / 坏 `need_id` | `True` / `False` / `False`（说明跨文档约束非空转） |
| 反证：store **不挂 config** | `_RefResolutionError: 禁止联网解析 $ref（未挂载到本地 store）: https://cx-s.local/...`（不出网，快速失败） |

结论：`$id` + 按 `$id` 建 store 是"分目录后相对 `$ref` 不失效"的充要条件；`_validator.py` 的 4 文档 store 已满足该条件，
`_validator.py --self-test` → `failures=0`（19 项 PASS）。落 `public/` 时**不得**删除这几个 `$id`。

## 七、如何加入后续新验证（含 T16 接入）

### 7.1 新增一个验证步骤

1. 在 `contracts/run_all_contracts.py` 的 `STEPS` 元组末尾追加一条（顺序即执行顺序）：

   ```python
   {
       "name": "my_new_check",          # --only 用的稳定标识，一旦公布不要改名
       "title": "新增校验",              # 控制台/表格中的中文短名
       "runner": "script",              # "pytest" | "script"
       "rel": "runtime/my_new_check.py", # 相对 contracts/ 的路径，脚本内必须用 Path(__file__).resolve() 定位
       "args": (),                      # 追加命令行参数，如 ("--check",)
       "desc": "这一步到底守什么契约",
   },
   ```

2. 新脚本的硬性约定：**退出码 0 = 通过，非 0 = 失败**；把结论行打成 `failures=N`，
   逐项结果打成 `[INFO] PASS ...` / `[ERROR] ...`，这样计数摘要会被自动提取。
   禁止联网，禁止写 schema / 夹具（只读验证）。
3. 在本 README 第三节的步骤表补一行（编号 + name + 目标 + 验证内容），否则文档与脚本会漂移。
4. 重跑全量，确认 `overall=PASS` 且新步骤出现在表格里；`--only <新name>` 单独跑一次确认可独立执行。

### 7.2 T16 如何接入

- **单一命令闸门**：T16 交付前先跑本脚本，仅当退出码为 `0` 且 `verify_report.json` 的
  `overall == "PASS"`、`failures == []` 时，才把契约验证视为通过；任一失败步须先修契约/夹具再重跑。
- **机器可读证据**：把 `verify_report.json` 作为证据链附件（`steps[].rc/elapsed_ms/summary` 可逐项回溯），
  供 GN-004 交付前审查与 `current-note.md` 引用；流水线可用 `--json-out` 指定到自己的产物目录。
- **增量排查**：契约改动只涉及某层时，用 `--only` 跑受影响步骤做快速回归，但**送审前必须跑一次全量**。
- **不变前提**：本入口不做冻结动作。契约冻结仍需 GN-004 契约审查 + `HUMAN-CONTRACT-FREEZE [V]` +
  s0601 影响面 + s0401 写前登记（见 `contracts/README.md` 与 `contracts/LANDING.md`）。
- **T16 额外前置（F-11）**：`validate_scenarios` / `validate_ext_scenarios` 两步已接入时间戳强制（§5.3），
  但 `test_contract_drafts` / `check_root_dispatch` / `runtime` 三步仍未接入。若届时迁移仍未完成，
  交付证据必须显式注明"这 3 步覆盖的路径时间戳未强制校验"（见 §5.3），不得以"全量 PASS"代替。

## 八、三段交接

| 段 | 内容 |
| --- | --- |
| (1) 工程过程 | 读取 8 个既有验证脚本的 CLI/路径约定 → 手工逐个试跑确认基线 → 编写 `run_all_contracts.py` → 从 `C:\`（非仓库 cwd）跑全量 → 验证 `--only` / 未知步骤 / 失败路径 / 联网特征检测 → 补写本 README 并回填真实输出。（本批追加：实测 `FormatChecker` 无 `date-time` 检查器 → 核出 schema 内 5 处 `format: date-time` → 新建 `fixtures/_validator.py` 并自检 19 项 → 补写 §五/§六 → 重跑全量回填 §四 新计数）。（**契约收尾分支追加**：核 config `$id` 与四文档 `$id` 一致性 → 内联实测"store 仅按 `$id` 登记时分目录相对 `$ref` 仍命中 / 不挂 config 即 `_RefResolutionError`" → 补写 §6.3 → 修 `check_root_dispatch` 的 `precheckResponse` 样例覆盖 → 重跑 §四 全量并回填计数）。（**终收尾分支追加**：等并行分支写盘静默 → 全 contracts/ grep 过期表述并逐条改写 → 核 LANDING 与实际目录差集并补登 → 按 `--write → run_all → --check` 重建证据 → 回填 §四 18:02 计数与 §九）。（**低危清理分支追加**：修 `_validator.py` 过期注释（P-08）→ 给 `a10.*` 加真伪标注 + `index.json` 记 `truth_source`（P-10）→ 新建 `ext/payload.observation_visual.json` 并同步 index/README 计数（P-11）→ 把 `make_format_checker()` / `find_invalid_timestamps()` 接进两个场景校验入口并加 `timestamp-gate` 对照（F-11）→ 三步实跑回填 §四 / §5.3 / §6.2）。（**签字前一致化分支（本批）**：核 GN-004 第四轮的 N-03/N-04/N-05/N-07 → 改 §9.1/§9.4 的快照读数口径（读数改指现场 `SNAPSHOT.json`，只保留一次实测字面量并注明自指）、夹具计数 31/32→**33（main 18 + ext 15）**、§9.5 补 `file_count` 97→99 的来源、§四 回填 19:44 全量读数 → 确认目录静默 108 s 后按 A~G 七步取证） |
| (2) 交接状态 | 验证编排：**已闭合**（入口脚本 + 本文档）。时间戳强制：**部分闭合**（`validate_scenarios` / `validate_ext_scenarios` 两个入口已接入并带非空转对照；`test_contract_drafts` / `check_root_dispatch` / `runtime` 三个入口待接入，见 §5.3）。helper 迁移：**进行中 2/5**（§6.2 台账）。`$id` / 分目录解析：**已闭合**（§6.3 实测）。`_validator.py` 第 76 行过期注释（称 config 无 `$id`）：**已闭合**（P-08，注释已改为四文档 `$id` 齐备的事实）。`a10.*` 夹具真伪标注（P-10）：**已闭合**（`is_real_artifact=false` + `artifact_note`，`index.json` 记 `truth_source="placeholder"`）。`observation.visual` payload 夹具（P-11）：**已闭合**（`ext/payload.observation_visual.json`，`ext` 组 14→15）。过期表述清理 / LANDING 补登：**已闭合**（见 §九）。**本批（N-03/N-04/N-05/N-07）：已闭合**——快照读数口径、夹具计数 33、`const` 计数 6、`待裁决事项.md` 取代抬头均已落盘；§5.3 的三入口时间戳未接入属**登记在案的已知缺口**（未闭合，非本批范围）。 |
| (3) 最终结果 | 本批实测 8/8 步 PASS，`overall=PASS`，`failures=[]`，总耗时 8216.6ms（19:44:12–19:44:20 一次运行，见 §四；`verify_report.json` 已同步重建为 `generated_at=2026-12-12T19:44:20+08:00`）；`SNAPSHOT.json` 的 `file_count=99` / `content_fingerprint` 以现场文件为权威（§9.4 记本轮取证**前一次** `--write` 的实测，自指偏移见 §9.5）。`_validator.py --self-test` → `failures=0`（19 项）；`check_root_dispatch` → `branches=9 samples=9 failures=0 PASS行=16`；`validate_scenarios` → `files=18 indexed=18 PASS行=31 failures=0`；`validate_ext_scenarios` → `files=15 indexed=15 matched=32 failures=0`。本批（N-03/N-04/N-05/N-07）改动范围：`README_verify.md`（本文件）、`LANDING.md`（§3 夹具计数行 + §6(1) 注）、`mock/scenarios/README.md`（§3.3 夹具总数句 32→33）、`FREEZE_PACKAGE.md`（`const` 计数 5→6 四处 + §8(1)-2 夹具计数注）、`.trae/documents/20261212_模块0_动机v2_待裁决事项.md`（顶部取代抬头 + D-13/D-22/D-23 过期标注）；**未改任何 schema、未改夹具内容、未改脚本、未改 `public/`、未改源码、未改 `vendor/`**。

---

## 九、终收尾核对（2026-12-12）

> 本节是**跨分支收尾**的记录：把"其它分支落地后遗留的过期表述"逐条改成当前事实，并重建一次干净证据。
> 清理只改 `contracts/` 下的文档与 `SNAPSHOT.json`（脚本生成），**不改 `public/`、不改源码、不改 `vendor/`**。

### 9.1 三步证据链（顺序不可颠倒）

```text
STEP 1  python contracts/snapshot.py --write   → files / fingerprint **以现场 SNAPSHOT.json 为准**（本文不抄读数）
STEP 2  python contracts/run_all_contracts.py  → overall=PASS steps=8 failed=0 elapsed=8165.3ms
STEP 3  python contracts/snapshot.py --check   → PASS fingerprint（见 SNAPSHOT.json）  failures=0
```

| 步 | 命令 | 结果 |
| --- | --- | --- |
| 1 | `python contracts/snapshot.py --write` | `failures=0`；`file_count` / `fingerprint` **以现场 `SNAPSHOT.json` 为准**（本文不抄读数，见 §9.5），绑定 `run_all` 报告 `overall=PASS` |
| 2 | `python contracts/run_all_contracts.py` | `overall=PASS`，`steps=8 failed=0`（详见 §四表格） |
| 3 | `python contracts/snapshot.py --check` | `PASS fingerprint …`（读数见 `SNAPSHOT.json`）、`PASS verify_report overall=PASS`、`failures=0` |

**三步退出码均为 `0`。**

> ⚠️ 上述三步记录的是 18:02 那一轮的**事件顺序**（读数不再抄写：`file_count` 与 `content_fingerprint`
> 一律以现场 `SNAPSHOT.json` 为准，原因见 §9.5）。P-11 新增 `mock/scenarios/ext/payload.observation_visual.json`、
> F-11 改了两个校验入口与 `a10.*` / `index.json` 之后，`snapshot.py --check` 曾报"内容变化 + `file_count`
> 94→97"（18:50 实测 `mode=check failures=26`，其中也含并行分支改动 `mock/provider.py`）。
> 该欠账已由后续各批次（终收尾 / 裁决实施 / 第三轮终复审 / 本签字前一致化批）按
> `--write → run_all → --write(verify) → --check` 逐轮重建吸收；本条只保留历史事件顺序。

### 9.2 过期表述清理清单（逐条改后的事实）

| # | 位置 | 过期原文（要点） | 改为的当前事实 |
| --- | --- | --- | --- |
| 1 | `mock/scenarios/README.md` §4-9 | `event.payload` 按 type 分支绑定 **6 类** | **全部 8 类** + `issuedBinding.ack` → `steerAck` |
| 2 | `mock/scenarios/README.md` §4-10 | `lifecycle`/`deletion.tombstone` 主 schema 仍只做 `payload: object`，补绑定须走 s0601 | 主 schema 已绑定 **8/8**，ext `eventPayload.description` 已同步；不再是 s0601 待办 |
| 3 | `mock/scenarios/README.md` §4-12② | `test_contract_drafts.py → 27 passed` | `run_all_contracts.py` 的 `pytest_contract_drafts → passed=44 failed=0` |
| 4 | `README.md` 验证段 | 以 `tests/test_motivation_contracts.py` 为参照 | 唯一入口 `contracts/run_all_contracts.py`（该文件从未存在） |
| 5 | `runtime/README.md` §5 备注 | 同上（把旧占位文件当入口） | 同上，明确"本层唯一入口 `run_all_contracts.py`" |
| 6 | `design/t10a_vision_calibration.md` 头部 | 视觉裁决把 D4 收敛为「首版按 **L-B** 执行」 | **L-A/L-B 两级门槛已作废**，统一为「视觉先校准」单一门槛 |
| 7 | `design/t10a_vision_calibration.md` §5.4 | 标题"D4 的冲突处理"，正文"收敛为 L-B""可回退到 L-A" | 改为"D4 随门槛作废而闭合"，并显式禁止执行者自行恢复 L-A |
| 8 | `design/t10a_vision_calibration.md` D7 行 | 与 `t6` D4 原草案冲突，需人类显式确认覆盖 | 两份草案口径已一致，无需再裁决冲突 |
| 9 | `design/t10a_vision_calibration.md` §9(1)-4 | 仍把 L-A/L-B 当作现行门槛去"识别冲突" | 确认两级门槛已作废、现行为先校准 |
| 10 | `design/t8_arbitration.md` 上游输入 | 引用 "§8.1 两级视觉门槛 L-A/L-B / §12 D4" | 引用 "§8.1 视觉先校准单一门槛；L-A/L-B 已作废" |
| 11 | `design/t8_arbitration.md` 出站矩阵 #20/#21 | "v（需 L-B）"、"L-B 未过"、"v 仍受 L-B 与七道闸" | "需视觉校准合格"、"视觉校准未过"、"受视觉校准门槛与七道闸" |
| 12 | `design/t8_arbitration.md` 出站矩阵 #28 | "v 开关 true 但 L-B 未过" | "v 开关 true 但视觉校准未过" |
| 13 | `design/t8_arbitration.md` §8.2 D-3 行 | "L-A/L-B 定义门槛、D4 仍未定"、"仲裁侧取 L-B" | "先校准单一门槛（L-A/L-B 已作废）"、"仲裁侧取校准合格"，D-3 已收口 |
| 14 | `design/t8_arbitration.md` §10(1)-9 | "读 §8.1 L-A/L-B 两级门槛、§12 D4" | "读 §8.1 视觉先校准单一门槛（L-A/L-B 已作废）" |
| 15 | `LANDING.md` §5.1 | `motivation_v2_config.schema.json` **缺 `$id`**（未闭合，需改 schema） | `$id` **已于 2026-12-12 补齐并实测**（见 §6.3），落盘不得删除 |
| 16 | `LANDING.md` §5.3 | `eventPayload.description` **仍写"前 6 类"**，冻结前必须改 | 该 `description` 已改为"全部 **8 类**已反向绑定（main→ext 8 处 payload $ref + 1 处 ack = 9 处）"，本条闭合 |
| 17 | `LANDING.md` §3 config 行 | "落盘前必须补 `$id`（当前无 `$id`）" | "`$id` 已补齐，落盘时不得删除" |
| 18 | `LANDING.md` §0/§6 条目计数 | "35+21=56"、"落 34+21 条目" | "36+38=**74**"、"落 36+38 条目 + 终收尾补登 17 条" |
| 19 | `fixtures/_validator.py` §76 注释（P-08） | "`motivation_v2_config.schema.json` 当前没有 `$id`（落 public 前必须补）" | 四份文档 `$id` 齐备、三别名去重后 store 8 键（与 §6.3 实测一致） |
| 20 | `mock/scenarios/README.md` 顶键口径（P-10） | "不允许多余顶层键" | 允许 `a10.*` 额外带 `is_real_artifact=false` + `artifact_note`；`index.json` 记 `truth_source="placeholder"` |
| 21 | `mock/scenarios/README.md` / 本文档计数（P-11） | `main 17 + ext 14 = 31`、`files=14 matched=29` | `main 18 + ext 15 = 33`、`files=15 indexed=15 matched=32`（主目录 18 = 17 + D-09 的 `vision.missing_reason.json`；与 `mock/scenarios/README.md:22` 的「夹具总数 33」一致） |

> **未发现需要修改的项**：全目录 grep 未命中所担心的 `branches=8`（现行为 `branches=9`，`check_root_dispatch` 实测）、以及 "C39 未修"（现行全部表述为 **C39 已闭合**）。
> `fixtures/golden/README.md` §7 标题中的 "16 passed" 属**显式标注为已过期**的历史对照，正文已写 "38 passed（早前记录的 16 / 22 / 27 均已过期）"，按原样保留，不作改写。

### 9.3 LANDING.md 与目录一致性核对

按实际目录逐文件比对后补登 **17 条非定义资产**（原表只有 21 条，覆盖不到 `design/t6~t13`、`runtime/README.md`、`runtime_fixtures/`、`bench/README.md+test`、`mock/*README`、快照/验证工具链、本目录自身文档与 `FREEZE_PACKAGE.md`）：

| 补登分组 | 条目 |
| --- | --- |
| `core/` 文档 | `README_cx_o.md`（CX-O 独占）、`README_ext.md`（两仓复本） |
| `runtime/` | `README.md`、`runtime_fixtures/*`（3 json + 校验脚本） |
| `design/` | `t6_jev_questions.md+t6_question_bank.json`、`t7_precheck_service.md`、`t8_arbitration.md`、`t9_bind_ack.md`、`t10_vision.md+t10a_*`、`t11_provider_entry.md`、`t13_ui_privacy.md` |
| `bench/` | `README.md` + `test_bench_contract.py` |
| `mock/` 文档 | `README.md` + `scenarios/README.md` |
| 快照/验证工具链 | `snapshot.py+SNAPSHOT.json+README_snapshot.md`、`run_all_contracts.py+verify_report.json+README_verify.md` |
| 本目录自身 | `README.md` + `LANDING.md`、`FREEZE_PACKAGE.md` |
| 既有行补全 | `fixtures/golden/*` 补 `test_gen_golden.py`/`README.md`；`mock/scenarios/*.json` 明确为 `main 18 + ext 15 = 33`（P-11 补 `ext/payload.observation_visual.json` 使 ext 14→15，D-09 补 `vision.missing_reason.json` 使 main 17→18，总数 31→33） |

核对结论：`contracts/` 下除 `__pycache__/`、`verify_report.json`（每次重跑重写）外，**所有文件都有归属登记行，差集为空**。

### 9.4 最终统计

| 项 | 值 |
| --- | --- |
| 快照覆盖文件数 | `99`（`SNAPSHOT.json.file_count`；含 `FREEZE_PACKAGE.md` 与 §3 登记的后补工具/夹具 3 条） |
| 快照指纹 | `583f899e5910e5f1846e3651b59ac35d19be75204642dda8a58f66b3483c62d1`（本轮取证**前一次** `snapshot.py --write` 的实测；本节自身在扫描范围内，下一次 `--write` 必然使其变化——自指偏移见 §9.5，权威值恒为 `SNAPSHOT.json.content_fingerprint`） |
| `run_all` 步数 / 失败 | `8` / `0`（`overall=PASS`，8216.6ms，19:44 复跑） |
| 8 步 passed / failures | `50` / `57` / `14` / `PASS行=16 branches=9` / `files=18 indexed=18` / `files=15 matched=32` / `files=3` / `PASS行=2`，全部 `failures=0` |
| 清理条数 | **21 条**（§9.2 表；末 3 条为本批 P-08/P-10/P-11） |
| LANDING 补登 | **18 条**（§9.3 表 + 本轮 `effectiveMode`），合计条目 56 → **74**；**2026-12-12 冻结生效批再补 1 条**（`public/test_samples/` 目录行，D-25 追认 = 排除 + 文件集合校验非哈希）→ 合计 **75** = 36 定义 + 39 非定义资产 |

### 9.5 自指说明（勿误读）

本文件在快照扫描范围内（`.md`），因此"把指纹写进本节"会**再次改变本文件字节**，导致
`SNAPSHOT.json.content_fingerprint` 与本节记录的值必然相差一次写入。判据恒为：
`python contracts/snapshot.py --check` 返回 `failures=0`，且 `SNAPSHOT.json` 里的 `content_fingerprint` 为**权威值**。

> **`file_count` 97→99 的来源（勿误读为漂移）**：97 是第三轮终复审时点的快照覆盖数；此后
> **D-23 新增 5 个配置键**（`motivation_v2_config.schema.json` 字节变化，不增文件）、**`effectiveMode`**
> 定义新增（`motivation_v2_ext.schema.json` 字节变化，不增文件）与两处**夹具补充**
> （`mock/scenarios/ext/payload.observation_visual.json`、`mock/scenarios/vision.missing_reason.json`，
> 各 +1 文件）叠加，使 `file_count` 由 97 变为 **99**。因此 §9.4 的 `99` 是本分支实测的最终值，
> 而非把旧读数改写；两次读数之间没有任何"文件被静默增删"的情况——两次 `--check` 均以
> `SNAPSHOT.json` 为准且 `failures=0`。

### 9.6 并发写盘提示（重要）

本轮执行时观察到**其它分支仍在并发写 `contracts/`**（`FREEZE_PACKAGE.md` 于 17:59:09 新建、`design/t13_ui_privacy.md` 于 18:00:22 改写，导致 17:59 那次 `--check` 报 `failures=2`）。因此本轮先**等写盘静默约 48 s** 再取证；若后续仍有分支落盘，按 §六 的 `--write → run_all → --check` 重跑即可，**不要**把并发漂移误判为契约缺陷。

> **签字前一致化批（本分支）**：本分支为 `contracts/` **唯一写者**，取证前实测"目录内最新 mtime 距今 ≥60 s"
> （19:42:16 → 19:44:04，静默 108 s）后才执行 A~G 七步；并发写盘窗口在本轮**未复现**。
