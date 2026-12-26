# drafts 目录归档说明

> 归档日期：2026-12-20（T0.1 s0601 契约落盘）。

## 唯一真相源

以下两份契约已按 2026-12-20 人类显式授权提升至 `public/schema/`，并登记于 `public/schema/CHANGELOG.md`（MINOR `1.1.0`）：

- `public/schema/emotion_direction_catalog.schema.json`
- `public/schema/motivation_dynamics.schema.json`

**`public/schema/` 是唯一真相源**；`tests/test_emotion171_schemas.py` 的 schema 路径已改指 `public/schema/`。本 `drafts/` 目录下同名文件仅保留为历史草稿（`$id` 仍指向 drafts、描述仍含当时表述），**不参与任何校验或运行期加载**，不得再作为契约依据。

## 保留清单（不删除原文件）

| 文件 | 状态 | 说明 |
|---|---|---|
| `emotion_direction_catalog.schema.json` | 历史草稿（已归档） | 内容已提升至 `public/schema/emotion_direction_catalog.schema.json`（`$id` 与滞后描述已更新） |
| `motivation_dynamics.schema.json` | 历史草稿（已归档） | 内容已提升至 `public/schema/motivation_dynamics.schema.json`（`$id` 与滞后描述已更新） |
| `public_schema_slot_change_s0601.md` | 历史草案（早于本次归档） | 槽位 15→255 变更已于 2026-12-13 落地，本文件仅作历史留痕 |

## 变更与回退

- 本次仅归档，不改动、不删除本目录任何既有文件。
- 回退路径见 `.trae/specs/execute-seal4-kv-compression/tasks.md` T0.1：删除新增 3 个 public 文件并恢复 `data/reports/motivation_v2/public_baseline_pre_s0601_20261220.json` 到 `public/BASELINE.json`（既有 24 个受控文件从未改动）。
