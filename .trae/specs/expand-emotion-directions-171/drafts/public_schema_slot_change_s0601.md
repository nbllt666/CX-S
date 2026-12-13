# public schema 槽位上界变更草案（s0601）

> 状态：**草案**，只写本 spec 目录，**未改动 `public/` 任何文件**。执行需人类显式授权（rules-0 §四-10 / AGENTS.md §一）。
> 上游依据：`.trae/specs/expand-emotion-directions-171/spec.md`「槽位扩展」「BREAKING: dir_slot 取值域 `[0,16)` → `[0,256)`」。
> 下游阻塞证据：`cx_serve/affect_decision.py:31-34` 明确记录「现行 `motivation_v2_ext.schema.json#/definitions/directionChoice` 仍写死 `maximum: 15`，槽位扩展属 T0/T1 的契约变更（本批不改 `public/`），故本模块按目录输出真实 `dir_slot`，不在此处截断」——即 106 方向输出（`dir_slot` 0..105）目前**无法通过**自家 public 契约校验。

## 一、变更清单（3 个文件 / 6 处）

`maximum: 15` → `maximum: 255`（255 = `cx_steer.ids.MAX_DIRS` − 1 = 引擎 `kMaxDirs` − 1）。

| # | 文件 | JSON 路径 | 旧值 | 新值 | 现处行号 |
|---|------|-----------|------|------|----------|
| 1 | `public/schema/direction_registry.schema.json` | `properties.directions.items.properties.slot` | 15 | 255 | 24 |
| 2 | `public/schema/direction_registry.schema.json` | `properties.directions.items.properties.slot_neg` | 15 | 255 | 25 |
| 3 | `public/schema/direction_job.schema.json` | `properties.request.properties.slot` | 15 | 255 | 42 |
| 4 | `public/schema/direction_job.schema.json` | `properties.slot` | 15 | 255 | 50 |
| 5 | `public/schema/direction_job.schema.json` | `properties.slot_neg` | 15 | 255 | 51 |
| 6 | `public/schema/motivation_v2_ext.schema.json` | `definitions.directionChoice.properties.dir_slot` | 15 | 255 | 49 |

同步副本（内容与 public 逐字节相同，`sha256=ad30b03d…`，必须一起改，否则 `test_contract_drafts.py` 读到旧值）：

| # | 文件 | JSON 路径 |
|---|------|-----------|
| 7 | `.trae/specs/implement-motivation-affect-engine/contracts/core/motivation_v2_ext.schema.json` | `definitions.directionChoice.properties.dir_slot` |

改法（以 #3 为例，其余同类）：

```diff
-        "slot": {"type": ["integer", "null"], "minimum": 0, "maximum": 15},
+        "slot": {"type": ["integer", "null"], "minimum": 0, "maximum": 255},
```

## 二、**不**在本次变更范围内（避免误伤）

| 项 | 现值 | 处置 | 理由 |
|----|------|------|------|
| `motivation_v2_ext#/definitions/directionSelection.properties.directions.maxItems` | 16 | **不动** | 这是「一次 intent 里最多带多少个方向」，不是槽位编号；与 `cx_steer/compiler.py:MAX_UNITS=64` 共同构成注入规模口径，改它属 T7 的量纲决策 |
| `motivation_v2_ext#/definitions/steerAck.properties.units.maximum` | 64 | **不动** | 单次注入 unit 数上限（= `compiler.MAX_UNITS`）；106 方向全注入会 212 units，超限 → 仍须按请求裁剪，不得借槽位扩容放大 unit |
| `tools/make_steer_vectors.py` 的 `max_dirs: 16` | 16 | **不动** | demo 方向表生成器，故意保持 16 以覆盖旧兼容路径 |
| 旧运行数据（`data/generated/**/steer_vectors.json` 的 `max_dirs:16`） | 16 | **不动** | 旧产物只收紧上界，是 AC-2「旧产物逐字节不变」的证据 |
| 引擎 `kMaxDirs` | 256 | 已完成（T1） | 与本变更同源，见 `vendor/strata` 与 `tests/test_steer_slots_256.py` |

## 三、兼容性判定

**结论：MINOR（`1.x → 1.(x+1)`），但必须在变更记录里标注「运行时取值域放宽」为下游 BREAKING 项。**

判据（rules-3 §六）：

| 判定口径 | 本次变更 | 是否命中 MAJOR 触发 |
|----------|----------|---------------------|
| 字段删除 | 无 | 否 |
| 类型变更 | 无（仍 `integer` / `["integer","null"]`） | 否 |
| 必填性反转 | 无 | 否 |
| 取值范围收窄 | 无（是**放宽**） | 否 |
| 取值域放宽 | `[0,15]` → `[0,255]` | 旧文档 100% 仍合法 → 向后兼容 |

- **对既有产物向后兼容**：现有 `registry.json` / `job.json` / 冻结夹具的 `slot` 均 ≤15，放宽后仍全部通过（校验只放宽不受影响的方向）。
- **对消费者不是零成本**：把 schema 当「上界即数组长度」用的下游（如按 16 预分配槽数组、UI 下拉 16 项、A10 按 16 绑定）必须同步适配，否则会在运行期越界。这些适配点已在 tasks.md 的 T5/T7 中登记，**不得**用 MAJOR 版本号冒充「已适配」。
- 若人类坚持「取值域变化一律 MAJOR」的更严口径，替代方案是把三份 schema 的版本注释升 MAJOR 并在 `CHANGELOG.md` 记 `dir_slot` 域变更；代价是所有依赖方被要求重新确认契约，收益仅是语义显式。**本草案推荐 MINOR + 显式 BREAKING 标注**。

## 四、附带要求（同一变更批次内必须完成）

1. `public/BASELINE.json` 必须由人类授权后执行 `python tools/check_public_contracts.py --update-baseline` 重算；**未重算前 `check_public_contracts.py` 会以「契约文件被修改但基线未更新」FAIL**（这是设计如此，不是回归）。
2. 契约版本记录：在 `public/schema/CHANGELOG.md`（或文件头 `@version`）写 `版本号 / 变更内容 / 变更原因 / 影响范围` 四要素（rules-3 §六）。
3. 删除 `cx_serve/affect_decision.py:31-34` 的「现行契约仍写死 maximum: 15」说明，改为指向本变更记录。
4. 新增回归用例（建议放 `tests/test_steer_slots_256.py` 或新 `tests/test_public_slot_domain.py`）：
   - `dir_slot=105` 的 registry/job/intent 文档必须通过三份 schema；
   - `dir_slot=256` 必须被三份 schema 拒；
   - `dir_slot=15` 旧文档仍通过（逐字节兼容断言）。

## 五、测试影响

| 测试 / 工具 | 影响 | 处置 |
|-------------|------|------|
| `tools/check_public_contracts.py` | 改前：PASS（23 个受控文件）。改后：`check_baseline()` 报「契约文件被修改但基线未更新」→ FAIL | 授权后 `--update-baseline`；再跑一次确认 PASS |
| `check_real_samples()`（真实 `registry.json` / `job.json`） | 样本 slot ≤15，放宽后仍通过 | 无需改 |
| `.trae/specs/implement-motivation-affect-engine/contracts/fixtures/test_contract_drafts.py` | 用例用 `dir_slot: 3`，无「maximum=15」断言；但它读 core 副本 | 同步 #7 后无需改逻辑 |
| `tests/**` 中对 `maximum: 15` 的断言 | 全库检索无命中（`grep maximum.*15` 仅三份 schema 自身） | 无 |
| `tests/test_calib_slots.py` / `tests/test_steer_slots_256.py` | 覆盖 256 槽位与旧 16 回退 | 不改，作为槽位回归基线 |
| `cx_serve/affect_decision.py` 输出 `dir_slot` 0..105 | 改后其 intent 才能过 `motivation_v2_ext` | 改后补一条「真实目录 → intent → schema 校验」端到端断言 |

## 六、回退方案

1. 文件级：`git checkout -- public/schema/direction_registry.schema.json public/schema/direction_job.schema.json public/schema/motivation_v2_ext.schema.json` 以及 core 副本（若已入库）；或把 6 处 `255` 改回 `15`。
2. 基线级：回退后再次 `python tools/check_public_contracts.py --update-baseline`（同样需授权），使 `BASELINE.json` 与回退后的文件一致；**不得**只回退 schema 而不回退基线（会造成基线不一致 FAIL）。
3. 数据级：无。本变更不触碰任何运行数据、方向表、引擎源码，回退无需重跑标定。
4. 触发回退的条件：下游适配（T5/T7/UI）在本批次内无法完成，或出现「按 16 预分配」的未登记消费者。

## 七、三段交接

### (1) 工程过程

1. 定位三份 schema 的 `maximum: 15`（共 6 处，行号见 §一）；
2. 核对 `cx_steer.ids.MAX_DIRS=256`、`LEGACY_MAX_DIRS=16`、`cx_steer/compiler.py:MAX_UNITS=64`、`affect_decision.MAX_DIR_SLOTS=256`；
3. 核对 core 副本与 public 副本逐字节相同（`sha256=ad30b03d…`）；
4. 检索 `tests/` 内是否存在 `maximum: 15` 断言（无命中）；
5. 跑 `python tools/check_public_contracts.py` 建立改前基线（PASS，23 文件）。

### (2) 交接状态

- 本草案：**已闭合**（内容完整、可执行）。
- public 实际变更：**未开始**（需人类授权，本分支禁止改 `public/`）。
- 下游适配（`affect_decision.py` 注释、回归用例、基线重算）：**未开始**，属同一变更批次。

### (3) 最终结果

- 产出：本文件（变更条目 6 处 + 同步副本 1 处 + 兼容性判定 + 测试影响 + 回退路径）。
- 验证结论：`public/` 未被修改；`check_public_contracts.py` 在改动前状态为 PASS，可作为变更后对比基线。
- 未闭合项：「人类授权执行」与「基线重算」两项必须由主线程在授权后完成，本分支不得代劳（rules-0 §四-10）。
