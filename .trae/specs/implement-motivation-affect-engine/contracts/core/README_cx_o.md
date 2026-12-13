# CX-O 侧 `autonomy.motivation_v2` 契约草案说明（draft-v1）

本目录下两份 CX-O 侧草案产物的说明：`cx_o_autonomy_motivation_v2.schema.json`（子对象数据契约）与 `cx_o_interface_stub.pyi`（接口存根，38 行）。二者是**草案**，不是已冻结契约：`public/` 未改动、`BASELINE.json` 未更新、`c:\CX-O` 下**零改动**。默认值与取值域的权威来源仍是 `motivation_v2_config.schema.json`（未冻结），本文件不新造默认值。

## 0. 三段交接

**(1) 工程过程**
读取 `20261212_模块0_动机v2_配置同步清单.md` → 读 `motivation_v2_config.schema.json`（9 键取值域/默认值）→ 读 `motivation_v2_ext.schema.json` 的 `needsCatalog`/`needDescriptor`（needs_overrides 的键集与字段域）→ 写子对象 schema（9 键一律 `$ref`，不写字面 default）→ 写 38 行存根 → 用 jsonschema 跑双样例 + 10 条反向 → 记本文档。

**(2) 交接状态**
- 三个草案文件：**已闭合**（样例与反向校验结果见 §8）。
- CX-O 代码侧（A1/A2/A3/A5）：**未开始**（本分支禁止改 `c:\CX-O`）。
- 待人类裁决：① 越界值「严格报错 vs clamp」**未闭合**；② 子节 vs 平铺按同步清单推荐已选子节，但**人类尚未显式批准**。
- 本轮（P-04 载体修复）：`mode` 求交载体**已闭合**——`motivation_v2_ext.schema.json#/definitions/effectiveMode`、`compatibility_matrix.md` §5（8 组求交表）、`motivation_v2.pyi::AffectPolicy.arbitrate` 入参改为 `effective_mode` + `mode_cause`；CX-O 侧 `resolve_effective_mode` 实现与 `mode` 消费点仍**未开始**（见 §9 第 5 条）。

**(3) 最终结果**
- 样例校验：2/2 PASS（最小默认 `{}`、完整启用各 0 error）；反向 10/10 被拒（证明校验非空转）。
- 单源验证：9 个 `$ref` 键解析出的默认值与 `motivation_v2_config.schema.json` 完全一致，本文件内 `literal_default_on_ref_keys: none`——不存在第二套默认值。
- 产出物：`cx_o_autonomy_motivation_v2.schema.json`、`cx_o_interface_stub.pyi`、`README_cx_o.md`。

## 1. 为什么用子节 `autonomy.motivation_v2` 而非平铺 9 键

| # | 理由 | 具体后果（平铺时） |
|---|---|---|
| 1 | 不污染 `autonomy` 顶层命名空间 | 顶层键 11 → 20；前端表单、管理面白名单、`ADMIN_CONFIG_UPDATE_WHITELIST` 逐键维护成本翻倍 |
| 2 | `extra="forbid"` 下更安全 | 子节只给 `AutonomySection` 增 **1** 个字段；平铺要增 9 个字段，任一键名拼错即 `UnifiedConfig` 实例化失败、主服务起不来（历史 `budget` 事故同型） |
| 3 | 与 CX-S `MotivationV2Config` 同构 | 草案里另有 13 个同源键可零破坏续加；平铺会继续膨胀顶层 |
| 4 | 语义正交 | `mode` 与既有 `enabled/auto_start` 是两套启停语义；`tts_enabled` 与既有 `services.tts`/`qwen3_tts` 同名易误读，平铺后同名字段散落两处 |
| 5 | 沿用既有形态 | `search/schedule/permissions/safety` 都是子节，`PUT /autonomy/config` 的深度合并（`server/api/routers/autonomy.py`）天然支持新子节 |

补充一个常被混淆的点：**"新增可选字段"本身不会让旧 `config.json` 启动失败**——Pydantic 缺字段即取默认值。会炸的是磁盘上多出模型不认识的键。子节把 9 键收进一个「可整体省略的容器」，把误拼面从"顶层 9 个新键"压缩成"1 个容器键 + 其内部拼写"，同时让"整节缺失"成为一个合法且语义完整的默认态。

## 2. 本 schema 的构成（11 键，全部可选）

`additionalProperties: false` 在**三层**同时成立：根对象、`affect`、`needOverride`。

| 键 | 取值域 | 默认值 | 本文件如何承载 |
|---|---|---|---|
| `mode` | `off` / `observe` / `shadow` / `enabled` | `shadow` | `$ref` 主 config 同名 property |
| `prompt_context_enabled` | boolean | `false` | 同上 |
| `tts_enabled` | boolean | `false` | 同上 |
| `steer_enabled` | boolean | `false` | 同上 |
| `visual_influence_enabled` | boolean | `false` | 同上 |
| `cx_agent_mapping` | object，值 `integer ≥ 1` | `{}`（空=禁止注入，**不回落 1**） | 同上 |
| `cx_s_base_url` | string（**无 `format: uri`**，允许空串显式配置） | `http://127.0.0.1:8082` | 同上 |
| `event_retention_days` | integer `1..3650` | `30` | 同上 |
| `deletion_slo_target_s` | integer `60..60`（常量） | `60` | 同上 |
| `needs_overrides` | object，键限 8 个 `need_id`，值 `needOverride` | `{}` | 本节自有定义（主 config 无此键） |
| `affect` | object：`event_emit_enabled` / `appraisal_enabled`，均 boolean | 两键各 `false`；整节缺省等价全 `false` | 本节自有定义（主 config 无此键） |

`needs_overrides` 的约束全部**借源**，不复制数值：键集 `propertyNames` 指向 `motivation_v2_ext.schema.json#/definitions/needDescriptor/properties/need_id`（8 值枚举）；每个覆盖字段（`initial_value`/`min_value`/`max_value`/`time_evolution_per_hour`/`success_feedback_ratio`/`success_feedback_delta`/`failure_feedback_delta`/`manual_offset_max`/`cooldown_s`/`max_delta_per_min`/`homeostasis_target`/`homeostasis_rate_per_hour`）逐个 `$ref` `needDescriptor` 的同名 property。覆盖项**不设默认值**——缺省即沿用目录初值，因此不会与 `needsCatalog.default` 形成两套初值。`minProperties: 1` 禁止空覆盖体（避免"写了等于没写"的静默无效配置）。

## 3. 三处同步点（CX-O 侧落地清单，本轮全部未执行）

| # | 文件 | 落点 | 改动 | 必须同批 |
|---|---|---|---|---|
| A1 | `CX-O/public/schema/autonomy_config.schema.json` | `properties.autonomy.properties` 内，`store_path` 之后 | 增 `motivation_v2` 子对象（见下方展开块） | 与 A5 |
| A2 | `CX-O/CX-O-SERVER/server/autonomy/config.py` | `SafetyConfig` 之后新增类；`AutonomyConfig` 内 `store_path` 之前加字段 | 新类 `AutonomyMotivationV2Config`（`extra="forbid"`，9 键与主 config 同值）；外层 `motivation_v2: ... = Field(default_factory=...)`。该文件当前只 `from typing import List`，需补 `Dict`/`Literal` | **与 A3 同批** |
| A3 | `CX-O/CX-O-SERVER/server/config.py` | `AutonomySafetySection` 之后新增类；`AutonomySection` 内 `store_path` 之前加字段 | 新类 `AutonomyMotivationV2Section`，字段/默认值/约束与 A2 逐字一致 | **与 A2 同批** |
| A4 | `CX-O/CX-O-SERVER/server/api/routers/autonomy.py` | — | **无需改动**：PUT 走 `AutonomySection.model_validate` + `AutonomyConfig.model_validate`，新子节自动透传；`mode` 非法值经既有分支返回 422 | — |
| A5 | `CX-O/public/schema/CHANGELOG.md` | 顶部 | 追加 `## [1.18.0]` MINOR：新增可选子节 `motivation_v2`（9 键），注明 `additionalProperties=false` 未变、无字段删除/类型变更 | 与 A1 |

A2/A3 必须同批的理由：`tests/test_autonomy_builtin_migration.py::test_sections_mirror_engine_config_fields` 对两侧字段集做双向断言，只改一侧即失败；且若"节有、引擎无"，`_load_effective_autonomy_config` 的 `ValidationError` 会被兜底捕获而**静默回退全默认**（用户 `enabled=true` 一并丢失）。

**A1 展开块**（`$ref` 在 CX-O 仓内不可跨仓解析，落地时必须展开为字面值；数值逐字取自 `motivation_v2_config.schema.json`，改动只允许发生在该文件，本块随之同批更新）：

```json
"motivation_v2": {
  "type": "object",
  "description": "动机 v2 子节；与 CX-S MotivationV2Config 同构，全部可选。",
  "additionalProperties": false,
  "properties": {
    "mode": {"enum": ["off", "observe", "shadow", "enabled"], "default": "shadow"},
    "prompt_context_enabled": {"type": "boolean", "default": false},
    "tts_enabled": {"type": "boolean", "default": false},
    "steer_enabled": {"type": "boolean", "default": false},
    "visual_influence_enabled": {"type": "boolean", "default": false},
    "cx_agent_mapping": {"type": "object", "additionalProperties": {"type": "integer", "minimum": 1}, "default": {}},
    "cx_s_base_url": {"type": "string", "default": "http://127.0.0.1:8082"},
    "event_retention_days": {"type": "integer", "minimum": 1, "maximum": 3650, "default": 30},
    "deletion_slo_target_s": {"type": "integer", "minimum": 60, "maximum": 60, "default": 60}
  }
}
```

`needs_overrides` / `affect` 属 CX-O 侧新增（CX-S 无同名键），是否随 A1 一并落地见 §9 第 2 条。

## 4. 在盘 `config.json` 不需要补键

四条自动补齐机制均已在 CX-O 侧核实（详见同步清单 §2.4）：

1. `Settings._load_config` → `UnifiedConfig(**merged)`：缺键由 Pydantic 默认值补齐，磁盘上不需要该键。
2. `server/autonomy/config.py::load_config`：文件不存在→全默认实例；文件存在但缺字段→`model_validate` 自动补。
3. `server/autonomy/main.py::_load_effective_autonomy_config`：旧档缺失时从 `settings.config.autonomy` 映射，两侧同批落地即无损透传。
4. `save_config` 走 `model_dump()` 全量快照——**任意一次保存/PUT 都会把新键连默认值一起写回** `config.json`，所以"不补"只是过渡态。

反向警告：手工往 `config.json` 补键时，键名与嵌套必须与 `extra="forbid"` 的模型完全一致，**多一个键即启动失败**。补键前请先做加载冒烟。

## 5. 与主 config 的差异

| 维度 | 结论 |
|---|---|
| 9 个共享键的取值域/默认值 | **零差异**——`$ref` 单源，本文件不含字面 default（实测 `literal_default_on_ref_keys: none`） |
| 新增键 | 仅 `needs_overrides`、`affect` 两节，均为 CX-O 侧承载项，主 config 无同名键，因此不构成"第二套默认值" |
| 未纳入主 config 的 16 键 | `schema_version`/`intent_ttl_s`/`intent_max_delta_per_min`/`out_of_order_watermark_ms`/`event_buffer_max`/`request_cache_ttl_s`/`visual_latent_retention_h`/`temporary_file_ttl_h`/`decision_join_budget_ms`/`visual_*`（含 D-23 的 `visual_cosine_min`/`visual_nrmse_max`）/`probability_sum_tolerance`/`a10_cache_ttl_s`/`deletion_retry_interval_s`/`policy_benchmark`/`cx_s_admin_api_key_env`/`allow_non_loopback` **不在本文件**；尤其视觉权重三键（单权重≤0.2、总权重≤0.3、半衰期≤30s）与 D-23 三条验收判据常量（AC-5 的 cosine/NRMSE 与 AC-12 的概率和容差）**只由 CX-S 持有**，CX-O 不另立一套上限或容差 |
| `format: uri` | 故意不写（显式空串配置不应被 `format` 判失败） |
| `deletion_slo_target_s` | 保持常量 `60`（在线对端可用时的目标 SLO），不在 CX-O 侧放宽为可调超时 |
| 只读展示键 | `enabled_ref` / `auto_start_ref` **只存在于 CX-S 主 config**（无 default、不参与默认值补全、不参与求交），不进本 CX-O 子节；二者是 `autonomy.enabled` / `auto_start` 的镜像，不构成第二套真相 |

## 6. 待裁决项：越界值「严格报错」还是「clamp 归一化」

触发路径：`config.json` 里 `event_retention_days=0`（或 9999）、`deletion_slo_target_s≠60` → A2/A3 的 `ge/le` 校验抛 `ValidationError` → `_load_effective_autonomy_config` 兜底 → **整节回落默认，`enabled=true` 变 `false`、装配被跳过**。

| 选项 | 做法 | 代价 |
|---|---|---|
| ① 严格报错（当前草案口径） | 保持 `ge/le`，越界即 `422`/启动失败 | 与主 config 校验强度一致、无静默改值；但一个越界数会连带整节回退 |
| ② clamp 归一化 | 在 `_load_effective_autonomy_config` 前置归一化 + 告警，仿 `_auto_fill_radix_config` 的 `CONFIG_FIELD_OUT_OF_RANGE` 口径 | 用户配置不会被整节回退；但"磁盘上写的值 ≠ 运行值"，需在日志/前端显式提示 |

本分支**不代决**。草案按 ① 落地（最少改动、契约与运行时同口径）；若选 ②，`cx_o_autonomy_motivation_v2.schema.json` 的 `minimum/maximum` 需改为"建议区间"语义（`description` 声明，约束下移），并同步 A2/A3 去掉 `ge/le`。

## 7. 接口存根（38 行）

与主 `motivation_v2.pyi` 的命名对齐；只声明签名与 `Raises`，不复制任何实现。

| 类 | 方法 | Raises（轮廓） |
|---|---|---|
| `MotivationV2Error(Exception)` | `__init__(error_code, message, retry="no", details=None)` | 属性 `error_code/message/retry/details`；`retry` 取 `errors.md` §2 六值 |
| `AutonomyMotivationV2Config(Protocol)` | `validate(raw) -> dict` | `motivation_event_invalid`(422,no) |
| `EventStore(Protocol)` | `append` / `create_deletion` / `replay` | `motivation_event_invalid`、`event_sequence_conflict`、`event_gap_closed`、`privacy_authorization_required`、`deletion_in_progress`、`motivation_state_corrupt`、`motivation_persist_error` |
| `AffectPolicy(Protocol)` | `arbitrate(...)`，入参含 `effective_mode` + `mode_cause`（与主 pyi 同名同序，不收配置原文 `mode`） | `agent_mapping_missing`(422,after_repair)、`intent_state_version_stale`(409,rearbitrate)、`intent_expired`(409,rearbitrate) |
| `CxoAffectClient(Protocol)` | `precheck` / `submit_binding` / `delete`（均 `async`） | `request_id_not_issued`、`candidate_hash_mismatch`、`a10_coverage_mismatch`、`decision_binding_rejected`、`privacy_authorization_required`、`deletion_in_progress`、`deletion_failed` |

与主 pyi 的**有意差异**：
- 类名加 CX-O 前缀（`CxoAffectClient`）；`EventStore`/`AffectPolicy` 的方法名与关键字参数名逐字对齐主 pyi，`MotivationV2Error.__init__` 的默认值也一致（`retry="no"`）。`AutonomyMotivationV2Config.validate` 是 CX-O 侧新增（主 pyi 无配置类）。
- 未声明 `MotivationReducer` / `DecisionRuntime` / `ExecutionHasher` / `JevJudge`——这些在 CX-S 侧或纯内核，CX-O 侧无对端。
- 配置类只声明 `validate`，**9 个字段清单不复制进 pyi**，避免与 schema 形成第三份字段真相（字段表见 §2）。
- 38 行是硬上限，因此 `Raises` 用单行文本书写，完整错误码语义以 `errors.md` 为准。

## 8. 样例校验（命令与实测结果）

工作目录 `.trae/specs/implement-motivation-affect-engine`；解释器 `python`（3.14.4）；`jsonschema 4.26.0`（跨文件 `$ref` 依赖 `referencing`）。

```powershell
cd c:\CX-S\.trae\specs\implement-motivation-affect-engine
@'
import json, pathlib
from referencing import Registry, Resource
from jsonschema import Draft7Validator
core = pathlib.Path("contracts/core").resolve()
names = ["motivation_v2.schema.json", "motivation_v2_ext.schema.json",
         "motivation_v2_config.schema.json", "cx_o_autonomy_motivation_v2.schema.json"]
docs, reg = {}, Registry()
for n in names:
    d = json.loads((core / n).read_text(encoding="utf-8")); docs[n] = d
    reg = reg.with_resource(d["$id"], Resource.from_contents(d))
schema = docs["cx_o_autonomy_motivation_v2.schema.json"]
Draft7Validator.check_schema(schema)
v = Draft7Validator(schema, registry=reg)          # minimal = {} ; full = 9 键非默认 + needs_overrides + affect
res = reg.resolver(schema["$id"]).lookup("motivation_v2_config.schema.json#/properties/mode").contents
print(res["default"], len(list(v.iter_errors({}))))
'@ | python -
```

脚本要点：`Registry.with_resource(doc["$id"], Resource.from_contents(doc))` 装载 4 份文件（跨文件 `$ref` 必须靠 `referencing` Registry，`RefResolver` 已弃用）；`Draft7Validator.check_schema` 先行；`iter_errors` 统计；`reg.resolver(schema["$id"]).lookup(ref)` 读回被引用 property 的 `default`。

```text
[PASS] minimal: errors=0
[PASS] full: errors=0
[REJECTED] unknown_top_key: Additional properties are not allowed ('tts' was unexpected)
[REJECTED] mode_invalid: 'ON' is not one of ['off', 'observe', 'shadow', 'enabled']
[REJECTED] retention_zero: 0 is less than the minimum of 1
[REJECTED] retention_3651: 3651 is greater than the maximum of 3650
[REJECTED] slo_61: 61 is greater than the maximum of 60
[REJECTED] agent_mapping_zero: 0 is less than the minimum of 1
[REJECTED] needs_bad_key: 'libido' is not one of ['curiosity', ...]
[REJECTED] needs_empty_override: {} should be non-empty
[REJECTED] needs_out_of_range: 2 is greater than the maximum of 1
[REJECTED] affect_unknown: Additional properties are not allowed ('tts_on_affect' was unexpected)
negatives rejected 10/10
```

`resolver` 回读结果（证明单源，无第二套默认值）：`mode='shadow'`、`prompt_context_enabled=False`、`tts_enabled=False`、`steer_enabled=False`、`visual_influence_enabled=False`、`cx_agent_mapping={}`、`cx_s_base_url='http://127.0.0.1:8082'`、`event_retention_days=30`、`deletion_slo_target_s=60`，且 `literal_default_on_ref_keys: none`。

两个样例的构成：
- **最小默认** = `{}`（全键可选，等价全默认）。
- **完整启用** = 9 键全给非默认值 + `needs_overrides`（`curiosity` 覆盖 `initial_value`/`time_evolution_per_hour`，`safety` 覆盖 `homeostasis_target`/`homeostasis_rate_per_hour`）+ `affect` 两开关全 `true`。

## 9. 未核实 / 未裁决（不得当作已完成）

1. **子节 vs 平铺**：本文档与 schema 按同步清单推荐的子节方案落地，人类**尚未显式批准**。
2. **`needs_overrides` / `affect` 是否随 A1 一起进 CX-O 契约**：二者在 CX-S 主 config 中无对应键（纯 CX-O 侧承载），是"先承载"还是"等 CX-S 先在主 config 定义再同步"未裁决。当前草案按"CX-O 先承载、字段可选、默认不启用"处理。
3. **`affect` 两个开关的命名**（`event_emit_enabled` / `appraisal_enabled`）由本分支提出，非既有命名；若 CX-S 后续立法，需按对方命名归一。
4. **`needs_overrides` 是否允许新增/删除 need**：当前只允许覆盖 8 个既有 need 的参数，不允许增删（`propertyNames` 枚举限制）。
5. **`mode` 与 `enabled/auto_start` 的优先级**：**已裁决（2026-12-12）——求交 + fail-closed**。`effective_mode = resolve(enabled, auto_start, mode)`，优先级 `enabled_false > auto_start_false > mode_off > ok`，只压不上抬；求交**只在 CX-O 侧单点计算一次**，CX-S 侧**不重算**，只经 `AffectPolicy.arbitrate(effective_mode, mode_cause)` 接收结果（`motivation_v2.pyi` 已删除 `mode: str` 裸参数，传配置原文即违约）。求交结果形状见 `motivation_v2_ext.schema.json#/definitions/effectiveMode`，8 组关键组合与"`effective_mode=off` ⇒ messages / TTS / steer 三条出站全关"见 `compatibility_matrix.md` §5。CX-S 主 config 侧不承载求交，仅保留 `enabled_ref` / `auto_start_ref` 两个**只读展示**键（无 default、不参与默认值补全、不参与求交）。仍未落地的部分：CX-O 侧 `resolve_effective_mode` 实现与 `mode` 消费点（全仓当前零消费点），见 `contracts/design/t8_arbitration.md` §2.2/§2.4。
   **冻结边界限定（GN-004 第三轮 F-04b，勿误读为"全部已定"）**：已冻结的是「`effectiveMode` 的**定义**、`compatibility_matrix.md` §5 的 **8 行求交表**、`AffectPolicy.arbitrate` 的**入参名**（两份 pyi 同名同序）」；**未定义**的是 `effectiveMode` 的**跨仓传输字段**——即 CX-O 侧求交结果以哪个字段名/序列化形态跨进程传给 CX-S（现只有 pyi 关键字参数名，没有线格式、没有 schema 承载）。补齐该传输字段属 **MINOR** 变更（新增可选载体，不改求交语义与 8 行表），须走 s0601 登记后再落。
6. **越界值处理**：见 §6，未裁决。
7. **管理面白名单**：`ADMIN_CONFIG_UPDATE_WHITELIST["autonomy"]` 是显式白名单，新子节默认不在其中，`config.update autonomy.motivation_v2.*` 会返回 `ADMIN_CONFIG_FIELD_NOT_ALLOWED`；是否放开未裁决（非技术阻塞）。
8. **前端**：`APP-Frontend/src/api/types.ts` 的 `AutonomyConfig` 仍为 11 键；后端多字段不破坏 TS 结构，但未跑前端三重闸门。
9. **未跑全量回归**：本轮只引用同步清单已实测的 6 文件子集基线，未在 CX-O 执行任何测试（本分支禁止改 CX-O，且未落地代码）。

## 10. CX-O 侧回归命令（落地 A1~A3 后必须跑）

```powershell
cd c:\CX-O\CX-O-SERVER
& 'c:\CX-O\py311\Scripts\python.exe' -m pytest `
  tests/test_autonomy_contracts.py `
  tests/test_autonomy_builtin_migration.py `
  tests/test_autonomy_router.py `
  tests/test_autonomy_skeleton.py `
  tests/test_admin_config_whitelist.py `
  tests/test_autonomy_persistence.py -q
```

基线（2026-12-12 实测，纯本地、不联网）：**`150 passed / 0 failed / 0 skipped，13.39s`**。落地后此子集必须仍全绿；改动 A2/A3 而未同步字段时，`test_sections_mirror_engine_config_fields` 会立刻失败（这是设计上的护栏，不是噪声）。
