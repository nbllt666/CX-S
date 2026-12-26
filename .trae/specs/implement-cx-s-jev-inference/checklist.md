# CX-S 类 JEV 推理层 + 契约缺口修复 - 验收清单

> 状态标记：`[ ]` 未闭合 / `[x]` 已闭合 / `[~]` 当前不可判定（不得默认完成）

## A. 契约与边界

- [x] A1 `public/` 文件树 sha256 与任务起点一致（复算口径见 spec AC-1：相对仓库根 posix 路径含 `public/` 前缀；起点=终点 `eda4abc2d94db5256fdaccf8b9452d5c5b41f2245f726004d504523b5711885d`，66 文件；既有未提交 WIP 不计入改动）
- [x] A2 未修改 `.trae/rules/`、`vendor/strata/`、`configs/models/*.yaml`（本任务改动仅 `cx_serve/`、`tests/`、`.trae/specs/implement-cx-s-jev-inference/`、`.trae/documents/`、`current-note.md`）
- [x] A3 未新增引擎/模型加载代码：未改模型 yaml/启动脚本/`vendor/strata`；新增测试只 import `cx_serve` 纯逻辑（无引擎进程/GPU）

## B. T1 类 JEV 核心

- [x] B1 `cx_serve/jev.py` 存在，导出 `RuleJevJudge`、`appraise`、`load_question_bank`、`build_jev_question`、`JevError`
- [x] B2 24 个题库问题通过 `jevQuestion` 校验（0 error）
- [x] B3 `RuleJevJudge.decide` 输出通过 `jevResult` schema（choice/score/noul 各至少 1 例）
- [x] B4 概率键集合 == 候选短语；`|Σp−1| ≤ tolerance`，tolerance 来自 `affect_config.probability_sum_tolerance`（配置/schema default，非硬编码副本）
- [x] B5 choice 平局取规范下标最小；noul 平局取 `no`；score E 用 `ROUND_HALF_UP` 保留 6 位
- [x] B6 同输入+固定时钟两次输出逐字段相等
- [x] B7 错误码分层：端点入口缺/空 `observation_text` → 422 `motivation_event_invalid`；内部 `decide()` 缺 `[观测]` → 503 `jev_unavailable`；非法 question → 422
- [x] B8 图像题/带 `vision_handle` → 409 `visual_tap_unsupported`（不伪造视觉）
- [x] B9 题库缺失 → `jev_unavailable` 503
- [x] B10 内部不变量失败（禁止键/越界/内部异常）按 D-15 内部层返回 200 + `degraded=true` + `degraded_reason` + `probabilities_source="fallback"`（不抛 `jev_invalid_output` HTTP 错误）
- [x] B11 `appraise()` 无证据分支：`goal_state="unknown"`、`confidence=0.0`、`projection=None`、`need_relevance` 含全部 8 键、`reason` 非空且不把 unknown 写为中性

## C. T2 端点与装配

- [x] C1 `AffectServices.jev` / `.appraise` 存在；既有方法签名未改
- [x] C2 `POST /v1/affect/jev` 200/422/409/503 分支测试通过
- [x] C3 `POST /v1/affect/appraise` 返回 `appraisal/projection/jev/degraded`；覆盖 `24/15/3/6`（`executed_direct=15`、`surrogate=3`、`skipped=6`）；`jev.results` 恰 15 条、`jev.surrogates` 恰 3 条（含 `result`）、`jev.skipped` 恰 6 条
- [x] C4 `include_decision=true` 时返回 `decision` 且不破坏既有 `decide()` 行为
- [x] C5 非 loopback 无 Key 请求新端点 403
- [x] C6 错误信封字段符合 `errors.md` §4（error_code/message/retry/trace_id）；jev 三码 retry 取值对齐（`jev_unavailable` → `same_request_limited`；另两码 `no`）

## D. T3 契约缺口修复

- [x] D1 `PrecheckService._compile` 缺编译器时预检返回 409 `a10_unavailable`（非 422）
- [x] D2 `load_affect_config` 缺失文件 → `{}`；合法 → schema 校验通过并按 schema default 补全（跳过无 default 键）；非法 → `AffectConfigError`
- [x] D3 `_build_affect_services` 消费映射键（cx_agent_mapping / intent_ttl_s / a10_cache_ttl_s / join_budget_ms / knob_policy.max_delta_per_min / retention.request_cache_ttl_s / retention.visual_latent_ttl_s）
- [x] D4 `visual_latent_retention_h` 仅映射时长，不置 `visual_latent_enabled=true`；默认 False（隐私授权边界不变）；空对象文件不放宽 knob 默认
- [x] D5 未消费配置键清单已写入 `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` 第五章

## E. T4 验证与锚点

- [x] E1 `tests/test_cx_serve_jev.py` 全过（19 passed）
- [x] E2 `tests/test_cx_serve_jev_routes.py` 全过（11 passed）
- [x] E3 `tests/test_cx_serve_affect_config.py` 全过（8 passed）
- [x] E4 既有 `tests/test_cx_serve_affect*.py`、`tests/test_affect_*.py`、`tests/test_cx_steer_affect.py` 不回归（12 文件合计 237 passed）
- [x] E5 `python tools/check_public_contracts.py` PASS（27 文件）
- [x] E6 `.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` 落盘并更新最终结果（三段交接）
- [x] E7 `current-note.md` 七字段更新
- [x] E8 本 spec `tasks.md` 台账回填（已执行的 5 调查代理 + GN-004 初审/复审/终审真实 ID 逐字抄录；终审合并阶段检查点并已注明）
- [x] E9 GN-004 终审无阻断（`f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行，无 SOFT_BLOCK；W1–W7 已处置并复跑通过）

## 三段交接

### (1) 工程过程

1. 契约缺口审计（5 个并发调查 subagent）→ 落盘 spec 三件套 → GN-004 初审阻断（B1–B4/W1–W10）→ 修订三件套与分析文档 → GN-004 复审 `bf24f1e8-b10e-419a-86da-aa9e271cbb75` 警示放行（无 SOFT_BLOCK）→ 处置 W11–W21。
2. 实现 T3a/T1/T2/T3b；T4：38 新测试 + 237 相关回归通过、契约校验 PASS、public 树 sha 一致、文档与 note 更新。
3. GN-004 交付前终审（与阶段检查点合并）`f81c3685-0da5-49c0-a864-c3427971ead7` 警示放行（无阻断/无 SOFT_BLOCK）→ 处置 W1–W7 → 复跑 38 + 237 passed。

### (2) 交接状态

| 项 | 状态 |
|---|---|
| 清单 A–D、E1–E9 | 已闭合 |
| GN-004 终审 | 已闭合（`f81c3685-0da5-49c0-a864-c3427971ead7`；警示放行，W1–W7 已处置） |
| 人类最终验收 | 当前不可判定（待人类验收） |

### (3) 最终结果

- 新测试 38 passed（19/11/8）；相关回归 237 passed；`check_public_contracts.py` PASS（27 文件）；`public/` sha 起点=终点 `eda4abc2…1885d`（66 文件）；文档 `c:/CX-S/.trae/documents/20261226_模块0_类JEV推理与契约缺口修复.md` 与 `current-note.md` 已更新；GN-004 终审警示放行。
