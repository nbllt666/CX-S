# T5 方向注册（全量 106 词）报告

- 时间：2026-12-19 21:07
- 范围：改造 `build/motivation_v2/emotion171/register_directions.py`、更新 `tests/test_emotion171_registry.py`；产物落 `data/generated/emotion171/`；**未改 `public/`、`vendor/`、`cx_steer/`、`cx_serve/`、`cx_calib/` 源码、`configs/`、`catalog.json`**；既有证据文件（`directions*.npz`、`w4a16_*`、`directions_stats.json`、`directions_repeat_verify.json`、`directions_12_*`）未改动
- 一句话结论：**106 词全量注册完成、全部未标定不可注入**——106 正向（0..105）+ 106 反向（128..233）= 212 slots，`max_dirs=256`，`residual_norm_typical=3.2917`，engine layer 19（`source_direction_layer=20`、`layer_group=QSA`），preset `emotion106_l19`；行为层门控保持（`behavior_acceptance_12.json` `pass=false`）且 TR-3.2 边缘偏差如实记录（`yearning` 0.998989，1/106 词 <0.999，人类裁决 A），106 条全 `status=draft`、`injectable=false`

## (1) 工程过程

按顺序完成：

1. **读输入**：`data/generated/emotion171/directions.npz`（106×2048 float32、`layer=20`、`token_start=50`、行范数 1.0、0 NaN/Inf；`words` 顺序与 `catalog.json` 106 项一致、`slots` 与 `dir_slot` 逐词一致）；`directions_stats.json`（`residual_norm_typical=3.2917`、`mu_global_norm=2.1343`）；`directions_repeat_verify.json`（`pass_ge_0.999=false`、direction cosine min 0.99898911 / mean 0.99983396 / max 0.9999827、worst `yearning`、1/106 词 <0.999）；`behavior_acceptance_12.json`（`pass=false`、`accepted_words=[]`）。
2. **改造 `register_directions.py`**：
   - 默认输入改为 `directions.npz` + `directions_stats.json`（`_stats_path_for()` 按 npz 文件名推导同名 stats，兼容 `--npz directions_12.npz` 测试通路）；`DEFAULT_RESIDUAL_NORM_TYPICAL` 改为 3.2917（仍优先读 stats 的 `residual_norm_typical`，不硬编码 12 词旧值 3.7017）；
   - 默认预设名改 `emotion106_l19`（`k_add=1.0`、`epsilon{GDN:0.05,QSA:0.07}`、agent 绑定），默认标定输出改 `directions_106_calibration.json`；保留原函数与 `--out-dir/--promote/--npz/--verify/--t4-report` 接口，并补充 `--behavior-report/--preset-name/--calibration-name` 可选参数；
   - 增加 npz `slots` 与 catalog `dir_slot` 交叉校验；
   - `evaluate_calibration()` 改为逐词 `verify_pass = cosine ≥ 0.999`、整体 `verify_pass = pass_ge_0.999 ∧ 无缺词 ∧ min ≥ 0.999`；`gate` 显式记录 `verify_cosine_gate=0.999`、`verify_cosine_min=0.998989`、`verify_worst_word="yearning"`、`n_words_below_0.999=1`、`verify_report_pass_ge_0.999=false`、`human_decision="A"`、`deviation_accepted_by_human=true`、`deviation_note="2026-12-19 人类裁决 A：接受 TR-3.2 边缘偏差，如实记录未达阈值"`；
   - 逐词记录 `accepted_by_human`（仅 `yearning=true`）、`verify_pass`（`yearning=false`，其余 105=true）、`status=draft`、`injectable=false`、`reason`（`yearning=verify_cosine_below_0.999`，其余 105 词 `behavior_acceptance_failed`）；不伪造 `pass_ge_0.999`。
3. **执行注册**：`python build/motivation_v2/emotion171/register_directions.py` → 5 份产物；`status=draft`、106 对 / 212 slots、`injectable=0`。
4. **交叉验证**：真实 `load_pairs()` 解析落盘 `pairs.json` → `max_dirs=256`、106 对、212 slots、`happy→0`、`happy_neg→128`、`yearning→38`、`yearning_neg→166`；`dir_registry_sha256` 由 `dir_registry_sha256()` 复算并与 `registration.json` 一致、重复注册逐字相同。
5. **更新测试** `tests/test_emotion171_registry.py`：适配 106 词/212 slots；保留 slot 与目录一致、`max_dirs=256`、未标定拒注入、行为门控保持 draft、16 方向/64 units 裁剪、请求预算契约、旧 16 兼容等用例；新增 `test_behavior_pass_alone_does_not_bypass_verify_deviation`；`test_behavior_report_pass_allows_calibration` 用临时 `pass_ge_0.999=true` 复算报告 + 临时行为 `pass=true` 验证标定通路（不改真实 catalog）。
6. **跑闸门**：定向用例 14 passed；`tools/check_public_contracts.py` PASS；相邻 `test_emotion171_schemas.py` / `test_steer_vectors_loadable_marker.py` / `test_affect_free.py` 49 passed。

## (2) 交接状态

| 项 | 状态 | 证据 |
|---|---|---|
| 106 词注册（pairs/steer_vectors/presets） | 已闭合 | `data/generated/emotion171/{pairs,steer_vectors,presets,registration}.json` |
| 106 词标定状态（全 draft / 拒注入） | 已闭合（**结论为全部未标定**） | `directions_106_calibration.json`（106 条） |
| slot 与目录逐词一致 / 212 slots / `max_dirs=256` | 已闭合 | 测试 `test_registered_slots_match_catalog`、`test_max_dirs_is_256_everywhere` |
| `residual_norm_typical=3.2917` | 已闭合 | `steer_vectors.json` / `presets.json` / `registration.json` |
| layer 口径（源 20 → engine 19，`layer_group=QSA`，`engine_loadable=false`） | 已闭合 | `steer_vectors.json` 仅 `"19"`；测试 `test_steer_vectors_only_carry_calibrated_layer` |
| TR-3.2 偏差如实记录（人类裁决 A） | 已闭合（记录，不改判定） | `gate` / `directions_106_calibration.json`；`verify_report_pass_ge_0.999=false`、`yearning.verify_pass=false` |
| 单请求裁剪（≤16 方向 / ≤64 units） | 已闭合 | `select_for_request()` + 3 例测试 + `test_request_budget_matches_contracts` |
| 旧 16 产物兼容 | 已闭合 | 测试 `test_legacy_16_artifacts_still_load` |
| `status` 升 `calibrated` | 未开始（行为层未通过 + 复算 1 词未达阈值，按设计不升级） | `promotion_applied=false`、`behavior_pass=false`、`verify_pass=false` |
| 106 词行为层验收 | 未开始 / 阻塞 | 现有 `behavior_acceptance_12.json` 仅 12 词 pilot 且 `pass=false` |
| 其余 39 层标定 | 未开始 | `engine_loadable=false` |

## (3) 最终结果

### 注册产物（`data/generated/emotion171/`）

| 文件 | 大小（字节） | SHA256 | 内容 |
|---|---|---|---|
| `pairs.json` | 29,745 | `95d4961774b364c125ee8a1ded8653b360a3b1227b3cb2fc6e55031c78a9e493` | `version=1`、`max_dirs=256`、212 slots、106 对 `bipolar`（`cos=-1.0`、`cos_source=synthesized_negation`、`layer=19`、`layer_group=QSA`、`status=draft`） |
| `steer_vectors.json` | 9,280,477 | `6e998fe1dbfc8722787ab4edc3ab21b0ac0b194580fea19ef0c3e85c3ccfce76` | `hidden=2048`、`num_layers=40`、`max_dirs=256`、`directions.<slot>={"19":[2048]}`（106 正 + 106 负，负侧逐元素取负）、`residual_norm_typical=3.2917`、`source_direction_layer=20`、`engine_loadable=false` |
| `presets.json` | 650 | `d565f31e4a7f4dda385f2d0c1acf2665d919082c8a3dd73541ea53ce21f55c8a` | 预设 `emotion106_l19`（`k_add=1.0`、`epsilon{GDN:0.05,QSA:0.07}`）、agent 1 绑定、`layer=19`、`source_direction_layer=20`、`max_dirs=256`、`residual_norm_typical=3.2917`、`request_budget{16,64}` |
| `directions_106_calibration.json` | 53,669 | `436644a33e1447417d6fb004b9dca0a9794c0a555eaac31302ba3173b918cb7a` | 106 条逐词状态：`draft`×106、`injectable=false`×106；reason `behavior_acceptance_failed`×105 + `verify_cosine_below_0.999`×1（`yearning`）；`verify_cosine_min=0.998989`、`verify_worst_word="yearning"`、`n_words_below_0.999=1`、`human_decision="A"`、`deviation_note` 已写 |
| `registration.json` | 9,854 | `6e4fb3b5c1ccfa198f52c26937865b3148a795445fcb0be478945a5ee07191af` | 摘要：106 方向 / 212 slots / `dir_registry_sha256` / 门槛读数 / 未标定清单（106）/ 输出路径 / 待办 |

- `dir_registry_sha256 = d7ea727801d30ca0dd33ccbf4a73bfae70098ba74b3ee435127027ccc7ba274a`（真实 `load_pairs()` + `dir_registry_sha256()` 复算，重复注册逐字相同）。
- `directions_12_calibration.json` 保留不动（12 词 pilot 历史，6,261 B，修改时间仍为 2026-12-19 08:50）；`t5_registry_12.md` 保留不动。

### 槽位与层口径

- 正向 slot：catalog `dir_slot` 0..105（106 词逐词一致，如 `happy=0`、`yearning=38`）；反向 slot：`NEG_SLOT_BASE(128)+序号` = 128..233（`happy_neg=128`、`yearning_neg=166`）；212 slots < `max_dirs=256`。
- 层：仅 engine layer 19 行（源行 `source_direction_layer=20`、`layer_group=QSA`）；`steer_vectors.json` 仍 `engine_loadable=false`（其余 39 层未标定，不得注入）。
- 其余文件/测试对 `emotion12_l19` 的引用：本仓库可执行代码中仅 `register_directions.py` / `tests/test_emotion171_registry.py` 引用该 preset，已同步为 `emotion106_l19`；`data/reports/motivation_v2/t5_registry_12.md`、`.trae/documents/` 历史记录与 `motivation-engine-emotion.html` 为历史/报告文本，未改动（保留 pilot 语境）。

### 标定读数（为什么全部 draft）

| 门槛（2026-12-18 裁决后） | 读数 | 判定 |
|---|---|---|
| 复算 cosine ≥0.999（TR-3.2） | `pass_ge_0.999=false`；min `0.998989`（`yearning`）；mean 0.999834；1/106 词 <0.999 | **FAIL（如实记录；2026-12-19 人类裁决 A 接受 T3 边缘偏差，不伪造通过）** |
| 行为层验收报告 `behavior_acceptance_12.json` | `pass=false`、`accepted_words=[]`（12 词 pilot/内部 3 词 pilot） | **FAIL（保持 draft）** |
| T4 留出 12 选 1（仅记录，不作闸门） | 最佳轮 `centered_cos` 0.4583 | 记录（`t4_gate_active=false`） |

→ 106 词全部 `status=draft`、`injectable=false`；`catalog.json` 未被改写（106 条仍全 `draft`，字节未变）；未执行 `--promote`。

### 回归与闸门

```powershell
$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q tests/test_emotion171_registry.py
# 14 passed in 4.61s

python tools/check_public_contracts.py
# 结论：PASS（schema / 真实产物 / stub / 配置默认值 / 基线 24 个文件）

$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q tests/test_emotion171_schemas.py tests/test_steer_vectors_loadable_marker.py tests/test_affect_free.py
# 49 passed in 2.04s（相邻用例未受影响）
```

### 未闭合项

1. **全部 106 方向仍 `draft`、不可注入**：行为层验收未通过（`behavior_acceptance_12.json` `pass=false`，仅 12 词 pilot/内部 3 词）且 TR-3.2 `yearning` 0.998989 < 0.999（已登记偏差，人类裁决 A）；在行为层全量验收 pass 前不得 promote `catalog.json`。
2. **只注册 engine layer 19**（源 HF hidden_states[20]），其余 39 层未标定；`engine_loadable=false` 为显式声明。
3. **反向方向是合成取负**（`cos=-1`，`cos_source="synthesized_negation"`），不是独立提取证据。
4. **T7 真机方向表/编译单元未随本轮更新**：`steer_vectors_loadable.json` 仍为旧 3 词/12 词 pilot 产物口径，需 T7 按 106 词注册表重生成编译单元并跑 A10。
5. **锚点回填未做**：`current-note.md`、spec 三件套（Task 5 状态/证据）、`.trae/documents/` 未由本分支更新，需主线程按 rules-5/rules-6 回填。
6. **GN-004 审查未在本分支执行**：本分支为 subagent 上下文，无法自行拉起 GN-004；请主线程对本轮产出（脚本 + 测试 + 5 份注册产物 + 本报告）执行 GN-004 审查或人工替代审查。
