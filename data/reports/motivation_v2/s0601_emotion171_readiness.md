# 171 情绪方向体系 — 冻结契约 s0601 就绪与待授权清单

> 生成日期：2026-12-19；对应验收项：`checklist.md` G 段（第 84 行）「冻结契约按 s0601 更新并重新收敛」。
> **状态声明：本报告只做只读盘点与可执行清单；`public/` 零改动（`git status --short public/` 为空），未修改任何既有文件，仅新建本报告与同名 JSON。**
> `public/` 与基线的任何写入/重算必须经人类显式授权（`AGENTS.md §一`、`rules-0 §四-10`、`rules-4 §4.3`、`public/BASELINE.json` note）。

## 一、当前读数（只读证据）

| 项 | 读数 | 证据 |
|---|---|---|
| `check_public_contracts.py` | **PASS**（exit 0；schema / 真实产物 / stub / 配置默认值 / 基线；受控文件 **24** 个） | 本次命令输出 |
| `public/BASELINE.json` | `updated_at=2026-12-13T21:34:24+08:00`；note 记录槽位 15→255 变更已于 2026-12-13 获人类授权落地 | `public/BASELINE.json` |
| `tests/test_emotion171_schemas.py` | **20 passed**（草稿 schema 可执行校验通过） | 本次 pytest 输出 |
| `drafts/` 有无 | **有**：2 份 schema 草稿 + 1 份历史 s0601 草案 md | `.trae/specs/expand-emotion-directions-171/drafts/` |
| `public/` 是否被本分支改动 | **否**（`public_untouched=true`） | `git status --short public/` 无输出 |

### `drafts/` 文件与 sha256

| 文件 | 字节 | sha256 | 说明 |
|---|---|---|---|
| `emotion_direction_catalog.schema.json` | 7011 | `14423c06…c801` | 目录 schema 草稿，`$id` 指向 drafts 路径，描述注明「T0 草案，未写入 public/」 |
| `motivation_dynamics.schema.json` | 19784 | `9f912229…8081` | 动力学配置 schema 草稿，描述含滞后表述「cx_o 侧 dynamics.py 尚未落地」（T6a/T6b 已完成） |
| `public_schema_slot_change_s0601.md` | 8762 | `16757322…9a1` | **历史草案**：槽位 15→255。该变更已于 2026-12-13 授权落地 public/ 并写入 BASELINE.note，本文件当前文本滞后，不再是待办 |

## 二、契约变更盘点（本 spec 需要 vs `public/` 现状）

> 以实际核实为准。**既有 24 个受控文件中，本批无需修改任何一个**；需要的是新增 2 个 schema 文件（+ 版本记录载体，形态待裁决）。

### 2.1 待变更项（阻塞，需人类显式授权）

| ID | 文件路径 | 现状 / 基线 | 拟变更内容 | 依据 spec | 影响的产物 / 模块 / 测试 |
|---|---|---|---|---|---|
| C1 | `public/schema/emotion_direction_catalog.schema.json` | **public 不存在**；草稿在 `drafts/` | 草稿提升入 public：`$id` 改 `https://cx-s.local/public/schema/emotion_direction_catalog.schema.json`，删除「未写入 public/」表述，保留 draft-07 结构（106 项、15 个 category 枚举、`max_dirs≤256`、slot≤255、valence∈[-1,1]、arousal∈[0,1]、status 枚举、bubble_tea→special 条件）；slot 唯一/连续/beyond-max_dirs 由 `validate_catalog()` 语义层补充 | 「ADDED 情绪方向目录」、Impact「Affected contracts」、约束「新增目录/动力学 schema」、AC-1 | `data/generated/emotion171/catalog.json`（106 项/max_dirs=256/layer=20/全 draft）；`cx_serve/affect_decision.py`；`tests/test_emotion171_schemas.py`（路径现指 drafts，需改指 public）；`test_affect_decision.py`/`test_affect_free.py`/`test_affect_knob.py`；`BASELINE.json` |
| C2 | `public/schema/motivation_dynamics.schema.json` | **public 不存在**；草稿在 `drafts/` | 草稿提升入 public：`$id` 改 public 路径；清理滞后描述；保留 8 项 needs/耦合矩阵/冲量矩阵/非线性参数（含 gamma、c_max、global_c_max、max_delta_per_min）/episode/emotion_mapping/plugins 结构；保证是 `motivation_v2_ext#/definitions/needsCatalog` 的超集 | 「ADDED 可自定义动机动力学模型」「ADDED 非线性」「ADDED 注入强度旋钮」、AC-7/8/13/14 | CX-O `server/autonomy/core/affect/{dynamics,dynamics_config,config_loader}.py`；`cx_serve/affect_decision.py::DEFAULT_CONFIG` 常量口径；`public/pre_generated_mock/motivation_v2/ext/needsCatalog.default.json` 兼容性；`tests/test_emotion171_schemas.py`；`BASELINE.json` |
| C3 | `public/schema/CHANGELOG.md`（或新 schema 头部 `@version`） | public 无 CHANGELOG、现有 schema 无 `@version`；rules-3 §六 要求四要素记录 | 随 C1/C2 同批补版本记录（建议 MINOR，如 1.1.0：变更内容/原因/影响范围）；采用新增文件还是头部注释需人类裁决 | 约束「冻结契约需按 s0601 扩」、rules-3 §六、drafts §四.2 | `BASELINE.json`；`check_public_contracts.py` 自动纳入受控文件 |

### 2.2 已落地 / 已对齐（无需动作，已核实）

| ID | 文件 | 核实结论 |
|---|---|---|
| C4 | `public/schema/direction_registry.schema.json`、`direction_job.schema.json`、`motivation_v2_ext.schema.json` | 槽位上界**已是 255**：registry `slot/slot_neg`=255（sha `057d652f…`）；job 三处=255（sha `d993e2dd…`）；ext `directionChoice.dir_slot`=255（sha `8b65f1d1…`）。与 `cx_steer/ids.py::MAX_DIRS=256`、引擎 `steer_protocol.h::kMaxDirs=256` 一致；已记录于 BASELINE.note（2026-12-13 人类批准）。**本批不改**。附：`directionSelection.directions.maxItems=16` 与 `steerAck.units.maximum=64` 按历史草案刻意保持不动（是单次 intent/units 口径，非槽位编号），不应误改。 |
| C6 | `public/interface_stub/cx_serve/affect_decision.pyi`、`affect.pyi` | 均在 BASELINE（sha `544ff088…` / `ad859d1c…`）；`affect_decision.pyi` 已声明 `catalog_from_mapping/load_catalog/coefficient/resolve_knob/decide` 与 `EmotionCatalog.max_dirs`；`affect.pyi` 已含 `DEFAULT_KNOB_POLICY`、`prepare(knob)`；`check_public_contracts` stub 检查全部 `[OK]`。**本批不改**。注：`cx_serve/affect_free.py` 无 public stub，且不在本 spec 范围内（自由判定分支事项），单列观察。 |

### 2.3 仅需裁决（不建议本批改）

| ID | 项 | 现状 | 建议 |
|---|---|---|---|
| C5 | `steer_vectors.max_dirs` 常量载体 | public 内无 `steer_vectors.schema.json`，也无任何 schema 声明 `max_dirs` 字段；`MAX_DIRS=256` 在 `cx_steer/ids.py`（含 `resolve_max_dirs`），`max_dirs: int` 在 `affect_decision.pyi::EmotionCatalog`，`max_dirs` 字段在 C1 草稿顶层（≤256） | spec Impact 提到「`steer_vectors.max_dirs` 常量」：当前由代码常量 + C1 目录 schema 承载，核查未发现需改既有 public schema。是否新增 steer_vectors schema 属于契约空白，需人类裁决，不臆造 |
| C7 | `public/config_template/motivation_v2_config.schema.json` | 30 个属性，无 knob/emotion_intensity/gamma/c_max 字段；默认值检查 PASS | 本 spec 未要求把旋钮写入该 CX-O 配置模板；旋钮参数已由 C2 草稿 `nonlinearParams` 与 `affect.py::DEFAULT_KNOB_POLICY` 承载。**建议本批不动**；若要求进配置契约需另立草案再授权 |
| C8 | `motivation_v2_error_codes.schema.json` | 冻结 38 码，不含 `direction_uncalibrated/direction_degenerate/knob_zero/delta_clamped/injection_excluded`；`cx_serve/affect.py:21-22,182` 明确这些只进 `details/unavailable`，不作 error_code | 按既有冻结口径**建议不改**；AC-10/AC-18 的「记录」由 details/unavailable 与审计承担；若要枚举化需人类裁决另立变更 |
| C9 | `motivation_v2.schema.json` 分叉（既有，非本 spec） | 工作区 core 副本已被既往分支加了自由判定字段（`jevResult` 新增 `emotion_word/valence/arousal/confidence_source/catalog_id/rationale/injectable` 等），public 仍为 13 属性旧版；`.trae/documents/20261219_模块0_动机v2_自由判定修正.md` 已登记其同步被 public 保护阻塞 | **不纳入本批**，仅作为同基线风险提示；若同批授权需单独列影响面 |

### 2.4 汇总

- **待变更项 3**：C1、C2、C3（public 新增文件，既有受控文件 0 修改）
- **已落地/对齐 2**：C4（槽位 255）、C6（stub）
- **待裁决 4**：C5、C7、C8、C9
- `config_template` 需动：**否**；interface stub 需动：**否**；`version` 建议级别：**MINOR**（新增文件、不改既有冻结字段）。

## 三、s0601 执行步骤（授权后由主线程执行）

1. **提案**：以本清单 + `drafts/` 为输入冻结影响面（C1/C2/C3 + 待裁决 C5/C7/C8/C9 口径），确认 MINOR 版本号；保留改前基线读数（当前 PASS，24 文件）。
2. **人类显式授权**：主线程向人类请求批准，授权文本必须列明：待新增文件的绝对路径、版本级别、是否更新 BASELINE、是否包含裁决项；授权记录写入 `.trae/documents/` 与 `current-note.md`。
3. **更新 `public/`**：按授权把两份草稿整理后写入 `public/schema/`（改 `$id` 与滞后描述）；补 C3 版本记录；**不触碰既有 24 个受控文件**。
4. **基线更新**：仅在授权后执行 `python tools/check_public_contracts.py --update-baseline`；随后立即运行 `python tools/check_public_contracts.py` 确认 PASS 且受控文件数 = 24 + 新增数。
   - 注意：更新 public 文件到重算基线之间，`check_baseline()` 会按设计报「发现未入基线的契约文件 / 契约文件被修改但基线未更新」FAIL；这是预期中间态，不是回归。
5. **复核**：`pytest tests/test_emotion171_schemas.py tests/test_emotion171_registry.py tests/test_steer_slots_256.py` 通过；如需把 `catalog.json` 纳入 `tools/check_public_contracts.py::REAL_SAMPLES`，属 `tools/` 变更需单独授权。
6. **下游适配**：`tests/test_emotion171_schemas.py` 的 `DRAFTS`/schema 路径改指 `public/schema`；`drafts/` 标注归档避免双真相；同步 `README.md`、`AGENTS.md`、`current-note.md`、`.trae/documents/`、`checklist.md` 第 84 行与 T9 证据；按 rules-7 回填 subagent 台账（真实 Agent ID 或如实写缺失）。

## 四、回退方案

1. **文件级**：`public/` 当前由 git 跟踪且干净；若更新后需回退，删除新增文件并 `git checkout -- public/`（恢复既有 24 文件原字节）。
2. **基线级**：文件回退后须在授权下再次 `--update-baseline`，或直接恢复 `public/BASELINE.json` 原文件；**不得只回退文件不回退基线**（会持续 FAIL）。
3. **测试级**：若已改测试路径则改回 `drafts/`；本变更不触碰运行数据、方向表、引擎源码，无需重跑标定/生成。
4. **触发回退条件**：实际变更超出授权范围；`check_public_contracts` 无法 PASS；下游测试失败且当批不可修；GN-004 阻断且复审未过。

## 五、风险

- 授权前任何 `public/` 写入即违反 `rules-0 §四-10` 且触发基线 FAIL（本分支未执行）。
- 草稿 `$id` 与描述滞后，若原样复制会把错误溯源写进公开契约。
- 语义层约束（slot 唯一/连续、beyond `max_dirs` 拒绝）draft-07 无法表达，只由 `tests/test_emotion171_schemas.py::validate_catalog` 承担；测试路径不同步会导致「形式合法、语义无人校验」。
- 既有 C9 分叉与本批共用同一基线，分批授权时不得误计入本 spec 或误覆盖。
- C5 若被解释为必须新增 steer_vectors schema，会扩大本批范围并需重新评估版本级别。

## 六、阻塞条件（不可绕过）

**当前被阻塞条件：修改 `public/` 与基线必须经人类显式授权。**
- `AGENTS.md §一`：禁止删除/修改/覆盖/移动 `public/` 任何内容；契约变更必须走 s0601，不得直接编辑 `public/`；基线只能经人类授权后随契约变更流程更新。
- `rules-0 §四-10`：对 `public/` 的 delete/modify/overwrite/move 必须 `human_explicit_authorization_present()`，由 `ec7_action_gate` 拦截。
- `public/BASELINE.json` note 与 `tools/check_public_contracts.py --update-baseline` 帮助文本：仅人类显式授权后使用。
- 当前为 subagent 上下文：无法拉起 `AskUserQuestion` / `GN-004`，授权闭环与独立审查须由主线程完成。
- 另有下游阻塞：`tests/test_emotion171_schemas.py` 硬编码 `DRAFTS` 路径，public 落盘后须同步改动，否则测试只验草稿。

**解除条件（unblock condition）**：主线程在非 subagent 上下文 ①对本清单执行 GN-004 独立审查（或 GN-004 不可用时按 rules-0 §四-8 记录人工 checklist 替代）；②发起人类显式授权（列明新增 public 文件、版本记录形态、是否含 C5/C7/C8/C9 裁决项）；③批准后按第三节执行并复核 PASS → 下游适配 → 重新 GN-004 与 T9 验收。

## 三段交接

### (1) 工程过程

按顺序：读取 `AGENTS.md` → `spec.md` / `tasks.md` / `checklist.md`（第 84 行）→ `public/BASELINE.json`；盘点 `public/` 实际文件与关键 schema 字段（slot 上界、`directions.maxItems`、`max_dirs` 出现位置、stub、config_template）；核查 `drafts/` 三份文件（两份 schema sha256 + 历史 slot 草案）；运行 `python tools/check_public_contracts.py`（exit 0 PASS，24 文件）与 `python -m pytest tests/test_emotion171_schemas.py`（20 passed）；对照 `.trae/specs/implement-motivation-affect-engine/contracts/core` 与 public 差异（发现 C9 既有分叉）；产出本 md 与同名 JSON（仅新建两个报告文件）。

### (2) 交接状态

- 本清单产出：**已闭合**（盘点、diff 摘要、s0601 步骤、回退、风险、阻塞条件齐全）。
- `public/` 实际变更：**阻塞**（未开始，等待人类显式授权；`public_untouched=true`）。
- C5/C7/C8/C9 裁决：**阻塞**（等待人类裁决；其中 C7/C8 建议不动）。
- T9 总验收：**未闭合（pending）**，本清单仅覆盖 G 段第 84 行相关前置条件。

### (3) 最终结果

- 产出物：`data/reports/motivation_v2/s0601_emotion171_readiness.md`、`data/reports/motivation_v2/s0601_emotion171_readiness.json`（`items / affected / blocked_by / unblock_condition / public_untouched=true`）。
- 验证结论：`public/` 未被修改（git 工作区该目录干净）；`check_public_contracts.py` 改前状态 PASS（24 文件）；drafts 存在且草稿 schema 单测 20 passed。
- 未闭合项：人类显式授权、C3 版本记录形态裁决、C5 `max_dirs` 载体裁决、测试路径下游适配、GN-004 审查（由主线程拉起）。

---

> **GN-004 提醒**：当前 subagent 上下文无法拉起 GN-004：请主线程对本产出执行 GN-004 审查或人工替代审查。
