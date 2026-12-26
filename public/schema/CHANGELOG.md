# public/schema 契约变更记录

> 本文件遵循 `rules-3 §六 契约版本化规则`：每次变更必须记录 **版本号 / 变更内容 / 变更原因 / 影响范围** 四要素。
> 版本号格式：语义版本号（MAJOR.MINOR.PATCH）；基线由 `public/BASELINE.json` 记录，仅可在人类显式授权后通过 `python tools/check_public_contracts.py --update-baseline` 重算。

## [1.1.0] - 2026-12-20（MINOR）

- **版本号**：`1.1.0`（MINOR；上一版本 `1.0.0` = 2026-12-06 初始基线）
- **变更内容**：
  - 新增 `public/schema/emotion_direction_catalog.schema.json`（由 `.trae/specs/expand-emotion-directions-171/drafts/emotion_direction_catalog.schema.json` 提升；`$id` 改为 `https://cx-s.local/public/schema/emotion_direction_catalog.schema.json`；删除「T0 草案，未写入 public/」「T3 残差提取后补全，当前目录尚未写」等滞后描述；draft-07 结构 / 字段 / 枚举 / 数值边界不变）。
  - 新增 `public/schema/motivation_dynamics.schema.json`（由 `.trae/specs/expand-emotion-directions-171/drafts/motivation_dynamics.schema.json` 提升；`$id` 改为 `https://cx-s.local/public/schema/motivation_dynamics.schema.json`；删除「T0 草案，未写入 public/」「`cx_o` 侧 `server/autonomy/core/affect/dynamics.py` 尚未落地」等滞后描述；draft-07 结构 / 字段 / 枚举 / 数值边界不变）。
  - 新增本文件 `public/schema/CHANGELOG.md`（public 首个版本记录载体）。
  - `public/BASELINE.json` 经 `python tools/check_public_contracts.py --update-baseline` 重算，受控文件数 24 → 27（新增 2 个 schema + 本 CHANGELOG）。
  - **既有 24 个受控文件未改动**（字节与 sha256 全部保持不变；改前基线备份见 `data/reports/motivation_v2/public_baseline_pre_s0601_20261220.json`）。
- **变更原因**：
  - 完成 `expand-emotion-directions-171` 的 s0601 契约落盘（G 段第 84 行）：两份 171 情绪方向体系 T0 契约此前仅存于 spec `drafts/`，下游 `tests/test_emotion171_schemas.py` 与运行数据校验缺少公开真相源。
  - 依 `rules-3 §六` 补齐契约版本化记录；依 2026-12-20 人类显式授权（`execute-seal4-kv-compression/spec.md`「人类授权与口径确认」）执行，授权范围仅限新增上述 3 个文件与更新 `public/BASELINE.json`。
- **影响范围**：
  - 下游适配：`tests/test_emotion171_schemas.py` 的 schema 路径由 `drafts/` 改指 `public/schema/`；`drafts/` 原文件保留并加 `ARCHIVED.md` 归档说明，不再作为校验真相源。
  - 兼容性：纯新增，无字段删除、无类型变更、无必填性反转；`motivation_dynamics.schema.json` 仍是冻结 `motivation_v2_ext#/definitions/needsCatalog` 的超集，旧 `needsCatalog.default.json` 原样合法；属向后兼容 MINOR。
  - 受控文件：`public/BASELINE.json` 由 24 个文件更新为 27 个文件；既有 24 个文件 SHA256 不变。
  - 消费方：`cx_serve/affect_decision.py`（目录 loader 口径）、`data/generated/emotion171/catalog.json`、动力学配置使用方（needs / coupling / impulse / nonlinear / episode / emotion_mapping / plugins）均按新增 public 契约校验。
