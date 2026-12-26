# CX-S 类 JEV 推理层 + 契约缺口修复 - 实施计划

> 状态：**已闭合（2026-12-26；GN-004 交付前终审 `f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行，无 SOFT_BLOCK；W1–W7 已处置；待人类最终验收）**
> 授权：用户 2026-12-26「实际上连类jev推理都没有，继续查，然后修复，spec，本次任务允许agent并发上限为5」。
> 边界：只写 `cx_serve/`、`tests/`、`.trae/specs/implement-cx-s-jev-inference/`、`.trae/documents/`、`current-note.md`；不碰 `public/`、`.trae/rules/`、`vendor/strata/`、`configs/models/*.yaml`；不占 GPU。

## 依赖关系

```
T0 分析文档落盘（已完成）
 └─ T3a affect_config.py（已完成）
     └─ T1 类 JEV 核心 cx_serve/jev.py（已完成）
         └─ T2 服务装配 + 端点（已完成；含 T3b _compile 透传）
             ├─ GN-004 阶段检查点（待发起）
             └─ T4 测试 + 契约校验 + 锚点文档（已完成）→ GN-004 交付前终审（待发起）
```

- T1 的归一化容差读取依赖 T3a 的 `affect_config.probability_sum_tolerance`；T3b 与 T1 互不重叠。
- 失败回退：T3a/T1 失败 → 删除新增 `affect_config.py`/`jev.py`；T2 失败 → 回退 `app.py`/`affect.py` 局部改动；T3b 失败 → 回退 `_compile` 两行；不触碰既有数据/契约。

## 闭合信号与结果

- T0：分析文档存在，含 frontmatter + 四章 + 三段交接。→ **已闭合**（`c:/CX-S/.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md`）。
- T1：`cx_serve/jev.py` 存在；24 题 `jevQuestion` 校验 0 错；`RuleJevJudge.decide` 产出通过 `jevResult` schema。→ **已闭合**（`tests/test_cx_serve_jev.py` 19 passed）。
- T2：`POST /v1/affect/jev` 与 `/v1/affect/appraise` 200/422/409/503 分支有断言；覆盖率 `24/15/3/6`。→ **已闭合**（`tests/test_cx_serve_jev_routes.py` 11 passed）。
- T3a/T3b：`_compile` 透传 409；`load_affect_config` 三态；显式键映射；隐私闸不隐式开启。→ **已闭合**（`tests/test_cx_serve_affect_config.py` 8 passed）。
- T4：`check_public_contracts.py` PASS 27 文件；public 树 sha 与起点一致；38 新测试 + 237 相关回归 passed；文档/note 更新。→ **已闭合**。
- GN-004 阶段检查点 / 交付前终审 → **已闭合（合并一次终审覆盖 T3 产出与交付前审查：`f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行，无阻断/无 SOFT_BLOCK；W1–W7 已处置）**。

## subagent 执行台账

> 降级说明（GN-004 W4）：调查阶段 5 个只读代理实际以 Agent 工具 `Explore` / `general-purpose` 形态拉起（未用 `parallel-sub-agent` 封装），属于 `subagent_type` 受控枚举的降级路径；原 UUID 保留以便追溯。

| 阶段标签 | [P]组 | subagent_type | 预期产物 | actual agent id | 第二落点 | 失败回退点 | 状态 |
|---|---|---|---|---|---|---|---|
| 调查 JEV 契约 | — | parallel-sub-agent（降级：Explore） | JevJudge/jevResult 契约摘要 | `cab5a63d-087f-4a1b-9477-ae0a03a375ad` | 本 spec「上游契约」 | — | 已完成 |
| 调查 affect 管线 | — | parallel-sub-agent（降级：Explore） | decide/affect_free/Precheck 缺口清单 | `e44950e7-7f22-4ba8-99e4-12557c95bbb2` | 本 spec Why#1 | — | 已完成 |
| 缺口核实 | — | general_purpose_task（降级：general-purpose） | 8 项缺口逐项核实（真/假/落点） | `161ffe02-82ee-40df-ae64-6b824d77b4fe` | 本 spec Why#3 | — | 已完成 |
| spec 格式提取 | — | parallel-sub-agent（降级：Explore） | 三件套/台账/锚点格式规范 | `2f16fa26-5d69-4daf-b07b-b60a2b375ca9` | tasks.md 本表 | — | 已完成 |
| 工作区状态 | — | parallel-sub-agent（降级：Explore） | git 状态/最近文档/spec 清单 | `8805b69b-14d9-4f99-936e-754436c9ea1b` | 本 tasks.md | — | 已完成 |
| Spec 三件套初审 | — | GN-004 | 阻断结论 B1–B4 / W1–W10 | `5fa22991-1e11-4635-9505-724f100a3b4d` | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 修订三件套后完整复审 | 已完成（阻断→已修） |
| Spec 三件套复审 | — | GN-004 | 警示放行（无 SOFT_BLOCK；W11–W21） | `bf24f1e8-b10e-419a-86da-aa9e271cbb75` | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 修订后再复审 | 已完成（警示放行，W11–W21 已处置） |
| T0 分析文档 | — | 主线程（非subagent） | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 主线程（非subagent） | `.trae/documents/` | 不删既有文档 | 已完成 |
| T3a affect_config.py | — | 主线程（非subagent） | `cx_serve/affect_config.py` + loader 测试 | 主线程（非subagent） | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 删除新增文件 | 已完成 |
| T1 类 JEV 核心 | — | 主线程（非subagent） | `cx_serve/jev.py` | 主线程（非subagent） | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 删除新增模块 | 已完成 |
| T2 服务装配 + 端点 | — | 主线程（非subagent） | `AffectServices.jev/appraise` + 2 路由 | 主线程（非subagent） | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 回退局部改动 | 已完成 |
| T3b 契约缺口修复 | — | 主线程（非subagent） | `_compile` 透传 + `RETRY_BY_CODE` 补码 | 主线程（非subagent） | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 回退局部改动 | 已完成 |
| GN-004 阶段检查点（与终审合并） | — | GN-004 | 终审结论（含 T3 产出） | `f81c3685-0da5-49c0-a864-c3427971ead7` | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 修订后复审 | 已完成（警示放行，无阻断/无 SOFT_BLOCK；合并说明见上） |
| T4 测试/校验/锚点 | — | 主线程（非subagent） | 3 个新测试 + 文档 + 校验记录 | 主线程（非subagent） | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 保留测试结果如实登记 | 已完成（38 + 237 passed） |
| 交付前终审 | — | GN-004 | GN-004 终审结论 | `f81c3685-0da5-49c0-a864-c3427971ead7`（与阶段检查点合并，同一 ID） | `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` | 修订后复审 | 已完成（警示放行；W1–W7 已处置） |

## Task 0: 分析文档落盘（前置）

- **Status**: `已闭合`

## Task 3a: affect_config.py

- **Status**: `已闭合`
- [x] `cx_serve/affect_config.py`（`AffectConfigError`、`load_affect_config_explicit`、`load_affect_config`、`probability_sum_tolerance`）

## Task 1: 类 JEV 推理核心（`cx_serve/jev.py`）

- **Status**: `已闭合`
- [x] 常量/词法表/`JevError`/`Features`/`QuestionBank`
- [x] `load_question_bank` / `validate_jev_question` / `build_jev_question` / `extract_observation`
- [x] `extract_features` / `RuleJevJudge(clock=None).decide` / `judge_question`（三型、平局、tolerance、E 6 位、降级）
- [x] `appraise`（24/15/3/6；受限 appraisal 全 8 needs；禁止键；projection；无证据 unknown） / `appraisal_to_episode`

## Task 2: 服务装配与端点

- **Status**: `已闭合`
- [x] `AffectServices` 增 `jev_judge/jev_bank_path/jev_tolerance`、`jev()`、`appraise()`
- [x] `build_services` 透传 `jev_bank_path/jev_tolerance`
- [x] `app.py`：`POST /v1/affect/jev`、`POST /v1/affect/appraise`

## Task 3b: 契约缺口修复

- **Status**: `已闭合`
- [x] `_compile` `except ServiceError: raise` 前置
- [x] `RETRY_BY_CODE` 补 `jev_unavailable` / `jev_invalid_output` / `visual_tap_unsupported`
- [x] `_map_affect_file_config` + `_build_affect_services` 配置合并（仅显式键；不开启隐私闸）

## Task 4: 测试、校验与锚点

- **Status**: `已闭合`
- [x] `tests/test_cx_serve_jev.py` 19 passed
- [x] `tests/test_cx_serve_jev_routes.py` 11 passed
- [x] `tests/test_cx_serve_affect_config.py` 8 passed
- [x] 相关回归 237 passed（12 文件：新 3 + `test_cx_serve_affect*.py` + `test_affect_*.py` + `test_cx_steer_affect.py`）
- [x] `python tools/check_public_contracts.py` → PASS（27 文件）
- [x] `public/` 树 sha256（相对仓库根 posix 路径口径）= `eda4abc2d94db5256fdaccf8b9452d5c5b41f2245f726004d504523b5711885d`（66 文件，与起点一致）
- [x] `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md`、`current-note.md` 更新
- [x] GN-004 交付前终审 `f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行（无 SOFT_BLOCK），W1–W7 已处置并回填台账

## 三段交接

### (1) 工程过程

1. 契约缺口审计（5 个并发调查 subagent）→ 落盘 spec 三件套 → GN-004 初审 `5fa22991-1e11-4635-9505-724f100a3b4d` 阻断 → 修订三件套与前置分析文档 → GN-004 复审 `bf24f1e8-b10e-419a-86da-aa9e271cbb75` 警示放行（无 SOFT_BLOCK）→ 处置 W11–W21。
2. 实现 T3a/T1/T2/T3b → 新增 3 测试文件 38 passed → 相关回归 237 passed → `check_public_contracts.py` PASS 27 文件 → public sha 一致 → 更新文档/checklist/note。
3. GN-004 交付前终审（与阶段检查点合并）`f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行（无阻断、无 SOFT_BLOCK）→ 处置 W1–W7（计数/docstring/reason 归类/纯标点非证据/替代句来源保留/台账/E8）→ 复跑 38 + 237 passed。

### (2) 交接状态

| 项 | 状态 |
|---|---|
| 调查 / spec 三件套 / T0 | 已闭合 |
| T3a / T1 / T2 / T3b / T4（测试与校验） | 已闭合 |
| GN-004 阶段检查点 / 交付前终审 | 已闭合（`f81c3685-0da5-49c0-a864-c3427971ead7`；警示放行，W1–W7 已处置） |
| 人类最终验收 | 当前不可判定（待人类验收） |

### (3) 最终结果

- 产出：`cx_serve/jev.py`、`cx_serve/affect_config.py`、3 个测试文件（19/11/8）；修改 `cx_serve/affect.py`、`cx_serve/app.py`；spec 三件套与变更文档。
- 验证：38 新测试 + 237 相关回归 passed；`check_public_contracts.py` PASS（27 文件）；public sha 起点=终点 `eda4abc2…1885d`（66 文件）；GN-004 终审警示放行。
