# T5 方向注册（12 词 pilot）报告

- 时间：2026-12-13 12:56 首版；**2026-12-19 07:23 层映射与标定门槛更新后重跑（当前有效版本）**
- 范围：`build/motivation_v2/emotion171/register_directions.py`、`tests/test_emotion171_registry.py`；产物落 `data/generated/emotion171/`；**未改 `public/`、未改 `cx_steer`/`cx_serve`/`cx_calib` 源码、未改 `vendor/`、未改 `configs/`**
- 一句话结论：**注册完成但未标定**——12 词按目录 slot 写入 `pairs.json` / `steer_vectors.json` / `presets.json`（`max_dirs=256`，`residual_norm_typical=3.7017`）；2026-12-19 起 **engine layer 19**（源 HF `hidden_states[20]`，T4e 实测对齐 0.9986）为唯一已注册层，`pairs` 层组 QSA；按 2026-12-18 人类裁决 0.60 不再作闸门，标定门槛改为「复算 cosine ∧ 行为层验收报告通过」，行为报告缺失 → 12 词保持 `draft`、`injectable=0`、reason=`behavior_acceptance_pending`；单请求裁剪 ≤16 方向 / ≤64 units

## (1) 工程过程

按顺序完成：

1. **现状核查**：`catalog.json`（106 词、14 类+special、slot 0–105、`max_dirs=256`、全 `draft`）、`directions_12.npz`（12×2048 float32、行范数 1、`layer=20`、`token_start=50`）、`directions_12_verify.json`（逐词 cosine 最小 0.99946）、`emotion171_validation_12.json`（T4，最佳轮 `centered_cos` 0.4583）、`cx_steer/ids.py`（`MAX_DIRS=256`、`load_pairs`）、`cx_steer/compiler.py`（`MAX_UNITS=64`）、`public/schema/motivation_v2_ext.schema.json`（`directionSelection.directions.maxItems=16`）。
2. **写 `register_directions.py`**（纯 CPU + numpy/json）：
   - `load_directions()` 读 npz 并做几何校验（词唯一、全 finite、行范数偏差 ≤1e-4）；
   - `build_slot_map()`：正向 slot 直接取目录 `dir_slot`；反向 slot 落保留带 `[128,256)`（`NEG_SLOT_BASE+序号`），与 106 个正向词（0..105）不重叠；
   - `build_pairs_doc()`：每词一对 `bipolar`（`<word>` / `<word>_neg`，`cos=-1.0`，`cos_source="synthesized_negation"`）——`bipolar` 编译为单轴单侧 1 unit，符合“一个情绪词 = 一个方向”；
   - `build_steer_vectors_doc()`：A10 方向表 `directions.<slot>.<layer>`，只含 `"19"`（源 HF hidden_states[20] 映射到 engine layer 19），正/负互为取负，附 `residual_norm_typical=3.7017`、`source_direction_layer=20`、`layer_mapping_note` 与 `engine_loadable=false`；
   - `build_presets_doc()`：`emotion12_l19` 预设（`k_add=1.0`、`epsilon{GDN:0.05,QSA:0.07}`）+ agent 绑定 + `request_budget` + `layer=19`、`source_direction_layer=20`；
   - `evaluate_calibration()`：`status` 升级门槛 = 复算 cosine ≥0.999 **且** 行为层验收报告 `behavior_acceptance_12.json` 的 `pass=true`；T4 最佳轮只记录（`t4_gate_active=false`），不再作闸门；行为报告缺失 → `draft`、reason=`behavior_acceptance_pending`；
   - `select_for_request()`：单请求裁剪（详见 §(3)）；
   - 所有 JSON 原子写（`cx_steer._atomic.replace_with_retry`），`dir_registry_sha256` 由真实 `load_pairs()` 复算。
3. **执行注册**：`python build/motivation_v2/emotion171/register_directions.py` → 5 份产物；`status=draft`、24 slots、`sha=c8ae63381f51…`。
4. **交叉验证**：用真实加载器 `load_pairs()` 解析落盘 `pairs.json` → `max_dirs=256`、12 对、24 slots、`happy→0`、`happy_neg→128`、sha 与 `registration.json` 一致；`steer_vectors.json` 中 `cos(slot0, slot128) = -1.0000000383`、`‖v‖=1.0000000191`。
5. **写测试** `tests/test_emotion171_registry.py`（12 例）。
6. **跑闸门**：定向用例 12 passed；`tools/check_public_contracts.py` PASS（schema / 真实产物 / stub / 配置默认值 / 基线 24 文件）。

## (2) 交接状态

| 项 | 状态 | 证据 |
|---|---|---|
| 12 方向注册（pairs/steer_vectors/presets） | 已闭合 | `data/generated/emotion171/{pairs,steer_vectors,presets}.json` + `registration.json` |
| slot 与目录逐词一致 | 已闭合 | 测试 `test_registered_slots_match_catalog` |
| `max_dirs=256` | 已闭合 | 测试 `test_max_dirs_is_256_everywhere` |
| `residual_norm_typical=3.7017` | 已闭合 | `steer_vectors.json` / `presets.json` 字段 |
| 单请求裁剪规则（≤16 方向 / ≤64 units） | 已闭合 | `select_for_request()` + 3 例测试 |
| 旧 16 产物兼容 | 已闭合 | 测试 `test_legacy_16_artifacts_still_load`（真实 `calib_qwen36/pairs.json` + 旧 `max_dirs=16`） |
| 未标定不可注入 | 已闭合（**结论为“全部未标定”**） | 测试 `test_uncalibrated_candidates_are_rejected` / `test_registration_stays_draft_until_behavior_gate` |
| layer 映射（源 20 → engine 19） | 已闭合（2026-12-19） | `steer_vectors.json` 仅 `"19"`、`source_direction_layer=20`；`pairs.json` layer 19 / layer_group QSA |
| `status` 升 `calibrated` | 未开始（行为层验收报告缺失，按设计不升级） | `calibration.gate.promotion_applied=false`、`behavior_pass=false`、reason=`behavior_acceptance_pending` |
| 106 词全量注册 | 未开始 | 见 §(3) 待办 |
| 其它 39 层标定 | 未开始 | `engine_loadable=false` |

## (3) 最终结果

### 注册产物（`data/generated/emotion171/`）

| 文件 | 内容 |
|---|---|
| `pairs.json`（3.5 KB） | `version=1`、`max_dirs=256`、24 slots、12 对 `bipolar`（`cos=-1.0`、`layer_group=QSA`、`layer=19`、`source_direction_layer=20`、`cos_source=synthesized_negation`） |
| `steer_vectors.json`（1.0 MB） | `hidden=2048`、`num_layers=40`、`max_dirs=256`、`directions.<slot> = {"19": [2048]}`（仅 engine layer 19；源 HF hidden_states[20]）、`residual_norm_typical=3.7017`、`engine_loadable=false` |
| `presets.json`（~630 B） | `emotion12_l19`（`k_add=1.0`、`epsilon{GDN 0.05, QSA 0.07}`）、`layer=19`、`source_direction_layer=20`、`max_dirs=256`、`request_budget{16,64}` |
| `directions_12_calibration.json`（~5.4 KB） | 逐词 `status/injectable/reason`（12 条均为 `draft` / `false` / `behavior_acceptance_failed`；行为层内部 pilot `behavior_acceptance_12.json` `pass=false`、`accepted_words=[]`；`layer=19`、`source_direction_layer=20`；`t4_pass=false`、`t4_gate_active=false`） |
| `registration.json`（~3.1 KB） | 摘要：slots、`dir_registry_sha256`、`layer=19`/`source_direction_layer=20`/`layer_group=QSA`、门槛读数、未标定清单、106 全量待办 |

**slot 映射**（正向 = 目录 `dir_slot`；反向 = 128 + 序号）：

| 词 | 正 | 负 | 词 | 正 | 负 |
|---|---|---|---|---|---|
| happy | 0 | 128 | sad | 50 | 134 |
| calm | 12 | 129 | regret | 65 | 135 |
| love | 21 | 130 | jealous | 71 | 136 |
| proud | 29 | 131 | angry | 75 | 137 |
| hopeful | 35 | 132 | afraid | 85 | 138 |
| nostalgic | 45 | 133 | exhausted | 103 | 139 |

`dir_registry_sha256 = c8ae63381f5190f9e162698ae49151af50d15079b66a3fe93032b3b0309e7a53`（由真实 `load_pairs()` + `dir_registry_sha256()` 复算，重复注册逐字相同）。

### 注册 ≠ 同时注入：`select_for_request(candidates, max_units=64)`

规则（实现于 `register_directions.py`）：

1. **过滤未标定**：`status != "calibrated"` → 拒，原因 `direction_uncalibrated`；层集合与已标定层（默认 `{19}`，engine layer）求交后为空 → 拒，原因 `layer_uncalibrated`。
2. **排序**：`(weight 降序, dir_id 升序)`，确定性。
3. **每方向 unit 计法**：每留 1 层 = 1 unit（`bipolar`/无配对单轴）；`mode="independent"` 每层 2 unit（A + derived B）。
4. **双硬闸**：方向数 ≤ `min(max_dirs, 16)`（16 取自 public 契约 `maxItems`）；unit 数 ≤ `max_units`（默认 `MAX_UNITS=64`）。预算用尽时先**截断该方向的层数**（取 `layers` 前缀），不足 1 层才整方向拒（`max_units`/`max_dirs`）。
5. 返回 `selected/rejected/dir_count/units/truncated`。

单层（engine layer 19）下 12 个已标定方向 = **12 units < 64**，16 方向上限不触发；上限真正约束的是多层注入（例：19 层/方向 → 3 个方向 57 units + 第 4 个仅 7 层 = 64；39 层 × `independent` → 1 个方向 32 层 = 64）。

### 未标定项（为什么全部是 draft）

| 门槛（2026-12-18 裁决后） | 读数 | 判定 |
|---|---|---|
| 复算 cosine ≥0.999（TR-3.2） | 最小 0.999463 | PASS |
| 行为层验收报告 `behavior_acceptance_12.json` | 内部 pilot（10 条自建意图脑 prompt）`pass=false`、`accepted_words=[]`（见 `t7_behavior_ab_pilot.md`） | **FAIL（保持 draft）** |
| T4 留出 12 选 1（仅记录，不作闸门） | 最佳轮 `centered_cos` 0.4583（`raw_cos` 0.1417、`euclid_mu` 0.4417；基线 0.0833） | 记录（`t4_gate_active=false`） |

→ 12 词全部 `status=draft`、`injectable=false`、reason=`behavior_acceptance_pending`；`catalog.json` 未被改写（仍 106 条全 `draft`，测试断言字节不变）。脚本保留 `--promote` 通路：行为层报告 `pass=true` 才写 catalog（新增 `test_behavior_report_pass_allows_calibration` 以临时报告验证，不改真实 catalog）。

### 106 全量待办

1. **样本量**：当前 12 词 × 10 篇 = 120 篇；spec AC-3 目标每词 ≥1200 篇（全量 127,200 篇），现有样本不足以支撑标定结论。
2. **提取扩到 106**：T3 脚本按 12 词写死（npz `words/slots`），全量需改为按目录 106 词批量提取，并重做 0.999 复算。
3. **T4 全量**：12 选 1 扩到 106 选 1 + PCA 几何（当前 T4 报告也无 PCA 段），准确率仍 <0.60 时按 spec 如实报告。
4. **槽位预算**：106 正向（0..105）+ 106 反向（128..233）= 212 < 256，**现有槽位规划可容纳全量**；但反向带需从 128 起，避免与 106..127 未来扩词冲突（脚本已固定该常量）。
5. **层覆盖**：其余 39 层未标定；引擎整表要求每个 slot 带满 1..39 层，当前 `steer_vectors.json` 只含 layer 20（`engine_loadable=false`），T7 真机注入前必须补层或明确单层注入口径。
6. **A10 实跑**：方向表已就绪；A10 仍需 `calib.json`（`data/generated/calib_qwen36/calib.json` 已含 layer 20 的 `p̄/σ`）与编译单元 `steer-json`（由编译链路在 T7 产出），本轮**未跑 A10**。

### 回归与闸门

```powershell
$env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q tests/test_emotion171_registry.py
# 12 passed in 0.85s

python tools/check_public_contracts.py
# 结论：PASS（schema / 真实产物 / stub / 配置默认值 / 基线 24 个文件）

python -m pytest -q tests/test_emotion171_schemas.py   # 相邻契约用例未受影响
# 20 passed in 1.09s
```

### 未闭合项

1. **12 词全部未标定**（T4 0.4583 < 0.60），因此本批方向**不可注入**；AC-6/AC-10 的“真机注入”侧仍未闭合。
2. **只注册 layer 20**，非引擎整表；`engine_loadable=false` 是显式声明，不是缺陷隐藏。
3. **反向方向是合成取负**（`cos=-1`），不是独立提取证据；若后续要真实负极，需另做负向语料提取。
4. **A10 未实跑**（缺编译单元 `steer-json`），本轮只交付方向表与典型范数。
5. **锚点回填未做**：`current-note.md`、spec 三件套、`.trae/documents/` 未由本分支更新（写入范围被限定在 `build/motivation_v2/emotion171/`、`data/generated|reports/`、`tests/test_emotion171_registry.py`），需主线程按 rules-5/rules-6 回填。
6. **GN-004 审查未在本分支执行**：本分支为 subagent 上下文，无法自行拉起 GN-004；请主线程对本轮产出（脚本 + 测试 + 5 份注册产物）执行 GN-004 审查或人工替代审查。
