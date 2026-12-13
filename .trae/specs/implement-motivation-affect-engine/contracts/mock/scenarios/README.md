# mock/scenarios 场景夹具（draft-v1）

`../README.md` 表中的稳定场景，除 `mock/provider.py` 已实现者外，每个场景在此落成一个
`{"scenario":..., "input":{...}, "expected":{...}}` JSON 夹具，供下游并行开发直接读取数据、不复制实现。
JSON 夹具是**数据级**约定；Python 版可调用入口仍以 `provider.py` 为准。

## 1. 目录结构

| 文件 | 含义 |
|---|---|
| `<场景名>.json` | 单个场景夹具；`scenario` 字段必须等于文件名（不含 `.json`） |
| `ext/<场景名>.json` | 本批新增的 ext 分组夹具（episode / precheck / payload / needsCatalog / intent）；结构与主目录一致 |
| `index.json` | 场景名 → 文件名 / 分组 / 内嵌契约 definition 的汇总表（`scenarios` 指主目录，`ext_scenarios` 指 `ext/` 分组；`schema_definitions` 指 `motivation_v2.schema.json`，`ext_schema_definitions` 指 `motivation_v2_ext.schema.json`），并登记 `provider.py` 已实现的场景 |
| `validate_scenarios.py` | 校验入口（主目录分组）：JSON 可解析 + 结构 + 内嵌对象 jsonschema 校验（main / ext 两套 definition）+ `provider.py` 场景自检 + `index.json` 声明一致性 + 反向对照 |
| `ext/validate_ext_scenarios.py` | 校验入口（`ext_scenarios` 分组）：resolver 同时挂载 main 与 ext 两份 schema，供跨文件 `$ref` 解析 |
| `README.md` | 本文件 |

夹具顶键固定为 `scenario` / `input` / `expected` 三个；唯一允许的额外顶层键是 `a10.*` 两个夹具上的
`is_real_artifact`（布尔，恒为 `false`）与 `artifact_note`（字符串说明），用于显式声明"这不是真实 A10 产物"。
`expected` 里的 `error_code` 取值全部来自 `../../core/errors.md`。

**夹具总数：33**（主目录 18 + `ext/` 分组 15）。`ext/` 是子目录，不被 `validate_scenarios.py`
的 `index.json` 双向一致检查扫描（该脚本只 glob 本目录 `*.json`），因此两组互不干扰、各跑各的脚本。

## 2. 场景清单与契约绑定

下表 `main` = `../../core/motivation_v2.schema.json`，`ext` = `../../core/motivation_v2_ext.schema.json`。
主目录分组的 `ext` 绑定**已由 §3.1 的脚本逐条校验**（`DEFINITION_CHECKS` 现按 `(pointer, schema, definition)` 三元组登记，
`validate_definition(instance, definition, schema_key)` 会按所选文档切换 resolver 的 `referrer`/`base_uri`）；
`ext/` 分组的绑定由 §2.1 表 + §3.3 脚本校验。

| 夹具 | 内嵌对象 → definition（schema） |
|---|---|
| `event.duplicate.json` | `input/events/0`、`input/events/1` → `event`（main） |
| `event.seq_conflict.json` | `input/stored_event`、`input/incoming_event` → `event`（main） |
| `event.gap.json` | `input/events/0`、`input/events/1` → `event`（main） |
| `appraisal.timeout.json` | `input/question` → `jevQuestion`（main）；`expected/appraisal_event` → `event`（main） |
| `appraisal.invalid_json.json` | `input/question` → `jevQuestion`（main） |
| `vision.shadow.json` | `input/visual_evidence` → `visualEvidence`（ext） |
| `vision.missing.json` | `input/visual_evidence` → `visualEvidence`（ext） |
| `vision.calibrated.json` | `input/visual_evidence` → `visualEvidence`（ext）；另由脚本强制 fixture 断言 |
| `vision.missing_reason.json` | `input/visual_evidence` → `visualEvidence`（ext）；D-09 夹具变体：`missing_reason=expired` + `latent_shape` |
| `intent.expired.json` | `input/intent` → `intent`（ext） |
| `intent.state_stale.json` | `input/intent` → `intent`（ext） |
| `a10.ok.json` | `input/report` → `a10Attestation`（ext）；`input/binding` → `issuedBinding`（main） |
| `a10.tampered.json` | `input/report` → `a10Attestation`（ext）；`input/binding` → `issuedBinding`（main） |
| `steer.applied.json` | `input/binding` → `issuedBinding`（main）；`input/binding/ack` → `steerAck`（ext） |
| `steer.join_timeout.json` | `input/binding` → `issuedBinding`（main） |
| `steer.bind_uncertain.json` | `input/binding` → `issuedBinding`（main） |
| `cx_s.unavailable.json` | 无内嵌契约对象（仅结构校验） |
| `qwen4.unsupported.json` | 无内嵌契约对象（仅结构校验） |

`a10.ok` / `a10.tampered` 的 `candidate_execution_hash` 直接使用
`../../fixtures/golden/candidate_execution.q36_minimal.json` 的真实 golden hash
（`40b7d0f4b32b043b657a19ea1b049dc4807b2638d805f614436610206de6b919`），
`a10.tampered` 保持报告不变、只让 join 时的 `layer/alpha_abs/write_weight` 不一致，用于触发 `candidate_hash_mismatch`。

**真伪标注（P-10）**：两个 `a10.*` 夹具顶层都带 `"is_real_artifact": false` 与 `artifact_note` 说明，
明文写清"不来自任何真实 A10 运行、`report_sha256` 为占位值、不得据此认定生产 A10 已通过"；
`index.json` 的对应条目另记 `"truth_source": "placeholder"`，供下游按机器可读字段筛掉占位夹具。

`vision.calibrated.json` 的信任边界：`input.fixture=true`、`input.registration_signature.key_scope="test_only"`、
`key_id="fixture-test-key-not-for-production"`、签名为明确的 `PLACEHOLDER` 占位串，
`expected.production_trusted=false` 并列出生产校验必须拒绝的字段。校验脚本对这三条做硬断言，
防止夹具被误当成"校准已通过"的生产凭据。

### 2.1 `ext/` 分组场景清单（15 个）

所有条目登记在 `index.json` 的 `ext_scenarios` 下，字段形态为
`{"file", "group", "checks":[{"schema":"main|ext","definition","pointer"}]}`，
另可带 `event_payload_projection`（取值只有 `required`）与 `equals_schema_default`（如 `needsCatalog`）。

| 夹具 | 分组 | 内嵌对象 → definition（schema） |
|---|---|---|
| `ext/episode.active.json` | `episode` | `input/episode` → `episode`（main） |
| `ext/episode.ended.json` | `episode` | `input/episode` → `episode`（main） |
| `ext/precheck.empty_candidates.json` | `precheck` | `input/precheck` → `precheckResult`（main） |
| `ext/precheck.a10_unavailable.json` | `precheck` | `input/precheck` → `precheckResult`（main） |
| `ext/payload.observation_text.json` | `payload` | `input/event` → `event`（main）；`input/event/payload` → `observationTextPayload`（ext）；投影 → `eventPayload`（ext） |
| `ext/payload.observation_asr.json` | `payload` | `input/event` → `event`（main）；`input/event/payload` → `observationAsrPayload`（ext）；投影 → `eventPayload`（ext） |
| `ext/payload.observation_visual.json` | `payload` | `input/event` → `event`（main）；`input/event/payload` → `observationVisualPayload`（ext）；投影 → `eventPayload`（ext） |
| `ext/payload.action_result.json` | `payload` | `input/event` → `event`（main）；`input/event/payload` → `actionResultPayload`（ext）；投影 → `eventPayload`（ext） |
| `ext/payload.appraisal_created.json` | `payload` | `input/event` → `event`（main）；`input/event/payload` → `appraisalCreatedPayload`（ext）；投影 → `eventPayload`（ext） |
| `ext/payload.calibration_manual.json` | `payload` | `input/event` → `event`（main）；`input/event/payload` → `calibrationManualPayload`（ext）；投影 → `eventPayload`（ext） |
| `ext/payload.lifecycle.json` | `payload` | `input/event` → `event`（main）；`input/event/payload` → `lifecyclePayload`（ext）；投影 → `eventPayload`（ext） |
| `ext/payload.deletion_tombstone.json` | `payload` | `input/event` → `event`（main）；`input/event/payload` → `deletionTombstonePayload`（ext）；投影 → `eventPayload`（ext） |
| `ext/needsCatalog.default.json` | `needs_catalog` | `input/needs_catalog` → `needsCatalog`（ext）；并硬断言逐字段等于 `needsCatalog.default` |
| `ext/intent.rejected.json` | `intent` | `input/intent` → `intent`（ext）；`status=rejected` 必须带 `reason` |
| `ext/intent.superseded.json` | `intent` | `input/intent` → `intent`（ext）；`status=superseded` 必须带 `reason`，`intent_version` 单调递增（4→5） |

本批口径说明：

- **payload 夹具的 `input/event` 是完整事件信封**，`input/event/payload` 是同一对象的子指针，
  不是复制两份数据；因此一条夹具同时覆盖「事件信封合法」与「payload 合法」两件事。
- **投影校验**：脚本按 `{type: event.type, payload: event.payload}` 投影后用 ext 的 `eventPayload` 校验，
  用于证明判别联合对 `event.type` **全部 8 类**确实生效（`lifecycle` / `deletion.tombstone` 的定义已补齐，
  投影断言从「必须被拒」翻转为「必须通过」；P-11 补上 `observation.visual` 后，8 类 payload 各有一条独立夹具）。
- `needsCatalog.default` 不是手抄值：脚本直接读取 `motivation_v2_ext.schema.json#/definitions/needsCatalog.default`
  做深比较，schema 侧改动未同步夹具时会立即 FAIL。
- `expected.error_code` 一律取 `core/errors.md` 原文（`a10_unavailable`、`intent_state_version_stale`）；
  `payload.action_result` 里的 `error_code: "tool_timeout"` 是**工具级**错误码，位于 payload 内，不是 `expected.error_code`。

## 3. 校验命令与结果

### 3.1 结构与 main schema 校验

在本目录 `...\contracts\mock\scenarios` 执行（PowerShell）：

```powershell
python validate_scenarios.py
```

脚本依次做六件事：

1. **反向对照**（先做）：用缺字段的对象证明 main 与 ext 两侧校验都确实会失败，避免"校验空转通过"；
2. `index.json` 声明的 definition 与脚本实际执行的 definition **双向一致**（`schema_definitions` / `ext_schema_definitions`），
   杜绝"index 说已覆盖、脚本只做 parse"的脱节（C39 的根因）；
3. `provider.py` 自检（C43）：`already_implemented_in_provider` ↔ `provider.SCENARIOS` 双向一致，
   并对 `binding.precheck` / `binding.tool_round` 的 `get_scenario()` 返回值各做一次 definition 校验 + 一条反向对照；
4. `index.json` 与磁盘文件双向一致（缺文件 / 未登记文件都报错）；
5. 每个 JSON 可解析，顶键齐全且 `scenario` == 文件名；
6. 按上表对适用场景的内嵌对象调用 `jsonschema.Draft7Validator`（resolver 以完整 schema 文档为根，
   main/ext 双文档同时挂载且禁止联网解析；`format_checker` 走 helper，见 §3.4）；
7. `find_invalid_timestamps()` 扫一遍整份夹具，任何形似时间戳但不是合法 RFC3339 的字符串即 FAIL（F-11）。

2026-12-12 18:47 实测结果（`failures=0`，17 个文件、17 条 index 登记；接入时间戳强制后重跑）：

```text
[INFO] PASS negative-control event(main) 拒绝了不完整对象
[INFO] PASS negative-control issuedBinding(main) 拒绝了不完整对象
[INFO] PASS negative-control jevQuestion(main) 拒绝了不完整对象
[INFO] PASS negative-control precheckResult(main) 拒绝了不完整对象
[INFO] PASS negative-control visualEvidence(ext) 拒绝了不完整对象
[INFO] PASS negative-control a10Attestation(ext) 拒绝了不完整对象
[INFO] PASS negative-control steerAck(ext) 拒绝了不完整对象
[INFO] PASS timestamp-gate 缺时区的本地时间 被 date-time 检查器拒绝
[INFO] PASS timestamp-gate 形状对但日期非法 被 date-time 检查器拒绝
[INFO] PASS provider.get_scenario('binding.precheck')  [precheckResponse(main)]
[INFO] PASS negative-control provider.binding.precheck 删掉 bindings 后被 precheckResponse 拒绝
[INFO] PASS provider.get_scenario('binding.tool_round')  [bindingContext(main)]
[INFO] PASS negative-control provider.binding.tool_round 删掉 intent_version 后被 bindingContext 拒绝
[INFO] PASS a10.ok.json  [input/report->a10Attestation(ext), input/binding->issuedBinding(main)]
[INFO] PASS a10.tampered.json  [input/report->a10Attestation(ext), input/binding->issuedBinding(main)]
[INFO] PASS appraisal.invalid_json.json  [input/question->jevQuestion(main)]
[INFO] PASS appraisal.timeout.json  [input/question->jevQuestion(main), expected/appraisal_event->event(main)]
[INFO] PASS cx_s.unavailable.json  [parse+structure]
[INFO] PASS event.duplicate.json  [input/events/0->event(main), input/events/1->event(main)]
[INFO] PASS event.gap.json  [input/events/0->event(main), input/events/1->event(main)]
[INFO] PASS event.seq_conflict.json  [input/stored_event->event(main), input/incoming_event->event(main)]
[INFO] PASS intent.expired.json  [input/intent->intent(ext)]
[INFO] PASS intent.state_stale.json  [input/intent->intent(ext)]
[INFO] PASS qwen4.unsupported.json  [parse+structure]
[INFO] PASS steer.applied.json  [input/binding->issuedBinding(main), input/binding/ack->steerAck(ext)]
[INFO] PASS steer.bind_uncertain.json  [input/binding->issuedBinding(main)]
[INFO] PASS steer.join_timeout.json  [input/binding->issuedBinding(main)]
[INFO] PASS vision.calibrated.json  [input/visual_evidence->visualEvidence(ext)]
[INFO] PASS vision.missing.json  [input/visual_evidence->visualEvidence(ext)]
[INFO] PASS vision.shadow.json  [input/visual_evidence->visualEvidence(ext)]
[INFO] files=17 indexed=17 schema=motivation_v2.schema.json
[INFO] failures=0 elapsed=85.6ms
```

### 3.2 ext definition 校验：落盘覆盖面（2026-12-12 17:00，C39 已闭合）

~~本节此前称"`validate_scenarios.py` 只绑定 `main` 的 definition，`ext` 以同一份 §2 映射单独校验，17/17 通过"。~~
~~又曾称"`DEFINITION_CHECKS` 仍只登记 main 定义，`vision.*` / `a10.*` 因此仍是 `[parse+structure]`"。~~
两条均**已过期**，现状四段：

1. **脚本双 store**：`STORE = {MAIN["$id"], EXT["$id"]}`，`handlers={"http": _forbid_remote, "https": _forbid_remote}`
   拒绝任何联网解析；`make_resolver(schema_key)` 按所选文档切换 `referrer`/`base_uri`，跨文档 `$ref` 全程本地解析。
2. **`DEFINITION_CHECKS` 已按 `(pointer, schema, definition)` 三元组登记 main + ext 两套定义**：
   `vision.shadow/missing/calibrated` → `visualEvidence(ext)`、`a10.ok/tampered` → `a10Attestation(ext)` +
   `issuedBinding(main)`、`intent.expired/state_stale` → `intent(ext)`、`steer.applied` → `issuedBinding(main)` +
   `steerAck(ext)`。**C39 的"主目录 ext 定义无落盘校验"至此清零**（见 §3.1 的 PASS 行）。
3. **`index.json` 声明与脚本执行做双向一致断言**（`check_index_coverage`）：`schema_definitions` /
   `ext_schema_definitions` 与实际执行的 definition 不等即 FAIL，防止再次出现"index 声明已覆盖、脚本只做 parse"。
4. **`provider.py` 场景自检**（C43，见 §4-11）：`binding.precheck` → `precheckResponse(main)`（响应信封：`precheck` 内联 `precheckResult` + 初始 `bindings`，逐项 `status` 只能 `prepared`）、
   `binding.tool_round` → `bindingContext(main)`；两者各带一条删必填字段的反向对照，证明校验非空转。

`ext/` 组 15 个夹具与 `fixtures/test_contract_drafts.py` 的 ext 用例仍在原位运行（§3.3 / §4-9），
与本脚本形成三层互补而非重复：`ext/` 组管子目录夹具、本脚本管主目录夹具与 provider、pytest 管定义级互斥与结构一致。

下面这段是**历史口径**（一次性内联脚本，不是落盘入口，仅供人工复现 2026-12-12 16:38 的旧 17/17 结论）：

```python
import json, jsonschema
from jsonschema import RefResolver, FormatChecker
from pathlib import Path

CORE = Path(r".trae\specs\implement-motivation-affect-engine\contracts\core")
MAIN = json.loads((CORE / "motivation_v2.schema.json").read_text(encoding="utf-8"))
EXT = json.loads((CORE / "motivation_v2_ext.schema.json").read_text(encoding="utf-8"))
BASE = MAIN["$id"].rsplit("/", 1)[0] + "/"
STORE = {BASE + "motivation_v2.schema.json": MAIN, BASE + "motivation_v2_ext.schema.json": EXT}

def check(instance, name, doc):
    resolver = RefResolver(base_uri=doc["$id"], referrer=doc, store=STORE)
    jsonschema.Draft7Validator({"$ref": f"#/definitions/{name}"}, resolver=resolver,
                               format_checker=FormatChecker()).validate(instance)
```

2026-12-12 实测（`matched=17 files=17 failures=0`）：

```text
negative-control PASS 视觉旧字段名 handle/calibration_status 被 visualEvidence 拒绝
negative-control PASS calibration_passed 缺注册表版本 被 visualEvidence 拒绝
negative-control PASS fixture=true 无 fixture: 前缀 被 visualEvidence 拒绝
negative-control PASS report_sha256 68 位 被 a10Attestation 拒绝
negative-control PASS steerAck 缺 applied 被 steerAck 拒绝
negative-control PASS steerAck 旧字段 ack_state 被 steerAck 拒绝
negative-control PASS steerAck units=0 未降级 被 steerAck 拒绝
negative-control PASS intent 多出 expired_by_ms 被 intent 拒绝
a10.ok.json          input/report->a10Attestation(ext), input/binding->issuedBinding(main)
a10.tampered.json    input/report->a10Attestation(ext), input/binding->issuedBinding(main)
appraisal.invalid_json.json  input/question->jevQuestion(main)
appraisal.timeout.json       input/question->jevQuestion(main), expected/appraisal_event->event(main)
cx_s.unavailable.json        无可校验契约对象
event.duplicate.json         input/events/0->event(main), input/events/1->event(main)
event.gap.json               input/events/0->event(main), input/events/1->event(main)
event.seq_conflict.json      input/stored_event->event(main), input/incoming_event->event(main)
intent.expired.json          input/intent->intent(ext)
intent.state_stale.json      input/intent->intent(ext)
qwen4.unsupported.json       无可校验契约对象
steer.applied.json           input/binding->issuedBinding(main), input/binding/ack->steerAck(ext)
steer.bind_uncertain.json    input/binding->issuedBinding(main)
steer.join_timeout.json      input/binding->issuedBinding(main)
vision.calibrated.json       input/visual_evidence->visualEvidence(ext)
vision.missing.json          input/visual_evidence->visualEvidence(ext)
vision.shadow.json           input/visual_evidence->visualEvidence(ext)
files=17 failures=0
```

本轮夹具修复的字段级变化（均为夹具侧改动，schema 未改）：

| 夹具 | 修复内容 |
|---|---|
| `vision.shadow` / `vision.missing` / `vision.calibrated` | `handle`→`vision_handle`、`calibration_status`→`visual_status`、`image_sha256`→`content_sha256`；该轮曾因契约未定义而删除的 `latent_shape` / `encoding_error`：`encoding_error` 自由文本保持移入 `expected`，**`latent_shape` 已由 D-09（2026-12-12 人类裁决）升格为 `visualEvidence` 可选字段**，新夹具 `vision.missing_reason.json` 按新字段落盘；`calibration_passed=true` 补 `calibration_registry_version` / `evaluation_set_version` / `expires_at`；`fixture=true` 时注册表版本用 `fixture:` 前缀 |
| `intent.expired` | 删除契约不接受的 `expired_by_ms`（移入 `expected`），补 `status="expired"`（`status=expired` 时契约要求 `expires_at`） |
| `a10.ok` / `a10.tampered` | `report_sha256` 修正为 64 位 hex（原为 68 位）；补 `candidate_execution_hash` 与 `coverage.mode=exact`；补 `attested_at` 与 `model_tag`/`engine`/`dir_registry_sha256`/`calib_sha256`/`a10_probe_set_sha256`/`evaluation_set_version` 占位；`a10.tampered.expected` 增加 `join_hash_equals_report_hash=false` / `join_hash_equals_candidate_execution_hash=false` 显式断言 hash 不匹配 |
| `steer.applied` | `ack` 补 `applied`/`units`/`binding_id`/`engine_request_id`，补 `stream_started=true` 与 `t4_ms`/`t5_ms`（示例值）；`ack_state`/`received_at` 移入 `expected` |

### 3.3 `ext/` 分组校验（15/15）

在本目录 `...\contracts\mock\scenarios` 执行（PowerShell），或在仓库根 `c:\CX-S` 用完整相对路径：

```powershell
python ext\validate_ext_scenarios.py
# 等价：
python .trae\specs\implement-motivation-affect-engine\contracts\mock\scenarios\ext\validate_ext_scenarios.py
```

脚本做四件事：

1. `index.json` 的 `ext_scenarios` 与 `ext/` 磁盘文件双向一致（缺文件 / 未登记文件都报错）；
2. 每个 JSON 可解析，顶键齐全且 `scenario` == 文件名；
3. 按每个条目的 `checks` 逐条做 definition 校验，**resolver 的 `store` 同时挂载 main 与 ext**，
   满足 `main.event → ext.*Payload`、`ext.* → main.nonEmptyId/timestamp/unitInterval/evidenceRef` 的双向跨文件 `$ref`；
4. 反向对照 + 投影校验（`eventPayload`）+ `needsCatalog.default` 深比较；
5. `timestamp-gate` 对照 + `find_invalid_timestamps()` 全夹具扫描（F-11，见 §3.4）。

2026-12-12 18:46 实测（补 `observation.visual` payload 夹具 + 接入时间戳强制后，
`files=15 indexed=15 matched=32 failures=0`）：

```text
[INFO] PASS negative-control episode(main) 拒绝了不完整对象
[INFO] PASS negative-control precheckResult(main) 拒绝了不完整对象
[INFO] PASS negative-control observationTextPayload(ext) 拒绝了不完整对象
[INFO] PASS negative-control observationAsrPayload(ext) 拒绝了不完整对象
[INFO] PASS negative-control intent(ext) 拒绝了不完整对象
[INFO] PASS negative-control needsCatalog(ext) 拒绝了不完整对象
[INFO] PASS negative-control a10Attestation(ext) 拒绝了不完整对象
[INFO] PASS negative-control event(main) 拒绝了不完整对象
[INFO] PASS negative-control eventPayload(ext) 拒绝了不完整对象
[INFO] PASS negative-control eventPayload(ext) 拒绝了不完整对象
[INFO] PASS negative-control deletionTombstonePayload(ext) 拒绝了不完整对象
[INFO] PASS negative-control observationVisualPayload(ext) 拒绝了不完整对象
[INFO] PASS timestamp-gate 缺时区的本地时间 被 date-time 检查器拒绝
[INFO] PASS timestamp-gate 形状对但日期非法的时间被拒绝
[INFO] PASS ext/episode.active.json  [input/episode->episode(main)]
[INFO] PASS ext/episode.ended.json  [input/episode->episode(main)]
[INFO] PASS ext/intent.rejected.json  [input/intent->intent(ext)]
[INFO] PASS ext/intent.superseded.json  [input/intent->intent(ext)]
[INFO] PASS ext/needsCatalog.default.json  [input/needs_catalog->needsCatalog(ext), equals ext needsCatalog.default]
[INFO] PASS ext/payload.action_result.json  [input/event->event(main), input/event/payload->actionResultPayload(ext), projection->eventPayload(ext)]
[INFO] PASS ext/payload.appraisal_created.json  [input/event->event(main), input/event/payload->appraisalCreatedPayload(ext), projection->eventPayload(ext)]
[INFO] PASS ext/payload.calibration_manual.json  [input/event->event(main), input/event/payload->calibrationManualPayload(ext), projection->eventPayload(ext)]
[INFO] PASS ext/payload.deletion_tombstone.json  [input/event->event(main), input/event/payload->deletionTombstonePayload(ext), projection->eventPayload(ext)]
[INFO] PASS ext/payload.lifecycle.json  [input/event->event(main), input/event/payload->lifecyclePayload(ext), projection->eventPayload(ext)]
[INFO] PASS ext/payload.observation_asr.json  [input/event->event(main), input/event/payload->observationAsrPayload(ext), projection->eventPayload(ext)]
[INFO] PASS ext/payload.observation_text.json  [input/event->event(main), input/event/payload->observationTextPayload(ext), projection->eventPayload(ext)]
[INFO] PASS ext/payload.observation_visual.json  [input/event->event(main), input/event/payload->observationVisualPayload(ext), projection->eventPayload(ext)]
[INFO] PASS ext/precheck.a10_unavailable.json  [input/precheck->precheckResult(main)]
[INFO] PASS ext/precheck.empty_candidates.json  [input/precheck->precheckResult(main)]
[INFO] files=15 indexed=15 matched=32
[INFO] failures=0 elapsed=77.5ms
```

`matched=32` = 15 个文件命中的 definition 校验点数（含 8 条 `eventPayload` 投影与 1 条 `needsCatalog.default` 深比较），
**不是**文件数；13 条反向对照与 2 条 `timestamp-gate` 不计入 `matched`，只证明校验非空转。脚本已不再有 `PENDING` 分支：
`event_payload_projection` 只接受 `required`，写成其它值直接抛 `AssertionError`。

### 3.4 时间戳强制（F-11）

两个校验入口都已换成 `contracts/fixtures/_validator.py::make_format_checker()`——
环境里的原生 `FormatChecker()` **没有注册 `date-time`**，会让 `2026-12-12T16:45:44`（缺时区）、
`2026-02-30T00:00:00Z`（非法日期）静默通过。接线后：

- schema 里声明了 `format: date-time` 的字段被真正强制；
- `find_invalid_timestamps()` 另扫一遍整份夹具，把 `expected` 等**未被 schema 覆盖**的时间戳也纳入同一口径；
- `timestamp-gate` 对照用"同一合法事件只换 `ts`"证明接线非空转（未接线时这两条必然 FAIL）。

本批 33 个夹具（主目录 18 + `ext/` 15）的时间戳全部已是合法 RFC3339，**无需修夹具、未放宽任何校验**。

## 4. 与现有契约的差异 / 待 T2a 冻结的判定

以下是落地本批夹具时发现的、**需要主线程裁决**的缺口，夹具按最小假设填写，未擅自扩 schema：

1. **`retry` 枚举映射缺口**：`core/errors.md` 只给了 `no / same_request_limited / after_repair / rearbitrate / safe_restart_once / poll`，
   而表中"是"的语义有几种无法一一对应。本批取：`event_gap_closed` → `after_repair`（补缺失 seq 视为修复缺口）、
   `jev_unavailable` → `same_request_limited`、`cx_s_unavailable` → `same_request_limited`、`decision_deadline_exceeded` / `decision_binding_rejected` → `safe_restart_once`。
   需确认或补充枚举。
2. **`jev_invalid_output` 的承载已双轨裁定（D-15，2026-12-12）**：不再二选一——内部评价层一律 `200 + degraded=true`（并必填 `degraded_reason` / `probabilities_source`），对外 provider 层映射 `502`；映射表见 `core/errors.md` §1.1。夹具 `appraisal.invalid_json.json` 取内部层形态（`http_status=200` + `degraded=true` + `state_written=false`）。
3. **definition 落位**：`intent`、`visualEvidence`、`a10Attestation`/`a10Coverage`、`steerAck` 已由
   `core/motivation_v2_ext.schema.json` 提供（未改主 schema），`intent.*`、`vision.*`、`a10.*`、`steer.applied` 的
   非 binding 部分因此可 schema 校验（见 §3.2）。**仍未覆盖**：`bindingContext.status` 迁移顺序、
   `steerAck` 的引擎绝对接收时刻；~~`visualEvidence` 的潜在向量/解码错误诊断字段~~ **已由 D-09 覆盖**
   （`latent_shape` + `missing_reason` 入契约），列表见 `core/README_ext.md` 的"待契约负责人裁决"。
4. **`bindingContext.status` 无迁移约束**：枚举允许 `prepared/selected/committed/rejected/cancelled/expired`，
   但 schema 不约束迁移顺序；夹具用 `expected.binding_status_after` 表达，schema 未表达。
5. **`mock/README.md` 表与 `provider.py` 同步（C44：已闭合）**：provider 还实现了表中没有的
   `binding.precheck` 与 `deletion.deleted`；反之表中的 `jev.*`、`binding.tool_round`、`deletion.partial` 已实现。
   已把 7 个已实现场景登记进 `index.json` 的 `already_implemented_in_provider`，本分支另把
   `already_implemented_in_provider` ↔ `provider.SCENARIOS` 做成脚本双向断言（§3.1 第 3 条），"provider 加了场景却忘登记"
   或"index 登记了 provider 不存在的场景"都会立即 FAIL。**文档侧已在本批补齐**：`mock/README.md` 场景表现已含
   `binding.precheck` / `deletion.deleted` 两行，并新增"载体"列逐场景标注 JSON 夹具 / `provider.py`。
6. **`p_bar`/审计可视字段**：夹具不含真实标定数值，全部为插值；不得作为生产系数来源。
7. **`lifecycle` / `deletion.tombstone` 的 payload 定义（本轮已补齐，缺口关闭）**：`motivation_v2_ext.schema.json`
   新增 `lifecyclePayload`（`event` 子态 started/stopped/degraded/recovered + `component` + `state_version` + `ts`，
   degraded ⇒ 必须给 `reason`）与 `deletionTombstonePayload`（`deletion_id` + `deletion_epoch`≥1 + `scope`
   agent/session/episode/export + `redacted_counts`/`failed_counts` + `next_retry_at`，失败计数非零 ⇒ 必须给重试时刻），
   `eventPayload.type` 枚举与 `oneOf` 同步扩到 8 项。两条夹具的 `event_payload_projection` 由 `pending` 改为 `required`，
   脚本中「联合必须拒绝这两类」的反向断言已翻转为正向断言；反向对照改为证伪：缺 `deletion_epoch`、`deletion_epoch=0`、
   以及用 `observation.text` 的 type 携带 lifecycle payload 均被拒。原 gap 说明里列过的 `tombstone_sha256` 未进契约
   （见 `core/README_ext.md` §5 第 8 条、夹具 `expected.removed_pending_field`）。
8. **`a10_status` 与 `a10Attestation.verdict` 枚举不一致（D-12，已关闭）**：采用显式映射字段收敛——
   `a10Attestation.a10_status` 必填且与 `precheckResult.candidates[].a10_status` 同词表
   （`passed/unavailable/coverage_mismatch`），`verdict→a10_status` 由 ext schema `allOf` 强制
   （`pass→passed`，`fail/unavailable→unavailable`，`coverage_mismatch→coverage_mismatch`）。
   理由见 `core/README_ext.md` §7；`a10.ok`/`a10.tampered` 已补 `a10_status="passed"`，
   `precheck.a10_unavailable.json` 的 `expected` 由 `..._gap` 改为记录收敛结果。
9. **校验器双文档 `store`（本轮已落地，原"会崩"结论过期）**：主 schema 已跨文档 `$ref` 到
   `motivation_v2_ext.schema.json`（`event.payload` 按 type 分支绑定全部 **8 类** + `issuedBinding.ack` → `steerAck`）。
   `validate_scenarios.py:20-24` 现同时挂载 main 与 ext，并在 `:56-68` 用 `_forbid_remote` 拒绝任何未挂载 URI 的
   联网解析；**原样运行即 `files=17 indexed=17 failures=0`（2026-12-12 16:49 实测）**，不再出现 `_RefResolutionError`。
   回归由 `fixtures/test_contract_drafts.py::test_validate_scenarios_resolves_cross_document_refs_offline`
   （monkeypatch 掉 `RefResolver.resolve_remote` 与 `urllib.request.urlopen`）守护。
   历史提示：本节此前要求"主线程须把它改成双 store 写法"，该事项**已完成**；§3.2 曾指出的
   "`DEFINITION_CHECKS` 仍只登记 main 定义"这一覆盖面缺口**已于本轮修完**（C39 闭合，见 §3.1 / §3.2）。
10. **事件信封 ↔ payload 绑定已全部收敛（8/8）**：`observation.text/asr/visual`、`action.result`、`appraisal.created`、
    `calibration.manual`、`lifecycle`、`deletion.tombstone` 共 **8 类**已由主 schema `event.allOf` 分支 `$ref` 到 ext 同名定义
    （单一定义源，无副本）。此前"`lifecycle` / `deletion.tombstone` 主 schema 侧仍只做 `payload: object` 校验、补绑定须走 s0601"
    的说法**已过期**：主 schema 已完成这 8 类绑定，ext `eventPayload.description` 亦已于 2026-12-12 同步更正为"全部 8 类均已反向绑定"。
    7 条 payload 夹具现同时做「信封合法 + payload 合法 + 联合投影合法」三重校验。
11. **`provider.py` 的 `binding.precheck` / `binding.tool_round` 无 schema 校验（C43：已闭合）**：两者此前只出现在
    `provider.py`、`index.json` 与两份 README，无任何脚本触达。本分支在 `validate_scenarios.py` 新增
    `PROVIDER_CHECKS` 与 `check_provider()`：对 `provider.get_scenario()` 的返回值各做一次 definition 校验
    （`binding.precheck` → `precheckResponse(main)`；`binding.tool_round` → `bindingContext(main)`），并各带一条
    "删掉必填字段必须被拒"的反向对照。
    **口径说明**：`binding.tool_round` 的形态是裸 9 字段上下文（`cxo_agent_id`…`engine_slot`），
    **没有** `binding_id` / `candidate_execution_hash` / `a10_attestation_id` / `expires_at` / `status` 这 5 个签发字段，
    因此正确目标是 `bindingContext`（语义等价 `bindingCore`）；用 `issuedBinding` 校验它对它是**必然拒绝**，
    若按 `issuedBinding` 正向校验会立刻 FAIL——即冻结清单 C43 括注的 `issuedBinding` 应读作 `bindingContext`。
12. **`fixtures/golden/README.md` §6/§7 过期（C47：已闭合）**：①§6 原称
    "`canonicalization.md §6` 写的是 `fixtures/candidate_execution.minimal.json`…冻结前需把文件名同步为实际路径"——
    该差异已不存在（`canonicalization.md:86-87` 已是实际路径），§6 已改为"差异已不存在"的对照说明；
    ②§7 原写 `test_contract_drafts.py → 16 passed`，中间曾记 **27 passed**，均已过期；当前实测为
    `run_all_contracts.py` 的 `pytest_contract_drafts → passed=44 failed=0`（2026-12-12 18:58 终收尾复跑；
    用例数随并行分支新增而增长，判定以 `rc`/`overall`/`failures` 为准，不以绝对值为准）。
    两处均在本批由文档回收分支直接改写。

## 5. 使用约束

- 新增/修改场景必须先改 `../README.md` 的场景表，再改本目录，顺序不可颠倒。
- 任何夹具的 `expected.error_code` 必须能在 `core/errors.md` 中找到原文。
- 校验脚本失败即视为夹具不可用，不得以"结构看起来对"放行。
- 主目录与 `ext/` 分组各跑各的脚本，**两组都必须为 `failures=0`**；`eventPayload` 投影与 `checks` 一样是硬断言，
  不得再以 `PENDING` 之类的软通过方式绕过（脚本只接受 `event_payload_projection: "required"`）。
- 新增 `ext/` 夹具必须同时补 `index.json` 的 `ext_scenarios` 条目（含 `checks` 的 pointer/definition/schema），
  否则脚本报"未登记在 index.json 的 ext_scenarios"。
- 校验跨文件 `$ref` 时不得使用单文档 store：`main` 与 `ext` 互为对方的 `$ref` 目标，必须同时挂载。
- 新增/修改 `provider.py` 场景必须同步 `index.json` 的 `already_implemented_in_provider`；未落 JSON 夹具的场景
  还须在 `validate_scenarios.py` 的 `PROVIDER_CHECKS` 登记 `(schema, definition, 反向对照字段)`，否则视为"provider 输出未被校验"。
- `validate_scenarios.py` 的 `DEFINITION_CHECKS` 与 `index.json` 的 `schema_definitions` / `ext_schema_definitions`
  必须双向一致：只改一处而不改另一处会直接 FAIL，不得以"index 已声明"当作"校验已覆盖"。
