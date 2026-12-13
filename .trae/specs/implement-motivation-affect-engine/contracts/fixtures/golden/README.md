# candidate_execution golden vectors（draft-v1）

本目录是 `core/canonicalization.md` §3/§4 的可执行 golden vectors，供 `candidate_execution_hash` 的
Python / C++ 两侧一致性测试使用。**hash 不得手写猜测，必须由脚本计算。**

## 1. 文件清单

| 文件 | 含义 |
|---|---|
| `candidate_execution.q36_minimal.json` | q36 单流最小执行制品：`n_streams=1`、`write_weight` 长度 1、derived unit 的 `g_raw/clamp_lo/clamp_hi` 全为 `null`、含 `agent_id`/`kappa`/`sources` |
| `candidate_execution.q36_minimal.sha256` | 上者对规范化字节做 SHA-256 的小写 hex（文件内容为 `<64 hex>\n`） |
| `candidate_execution.q4_bipolar.json` | q4-lite 四流双极执行制品：`n_streams=4`、`write_weight` 长度 4、两个 pair unit 各带**单侧** clamp（pos 只有 `clamp_hi`，neg 只有 `clamp_lo`） |
| `candidate_execution.q4_bipolar.sha256` | 同上格式 |
| `gen_golden.py` | 生成 / 校验脚本；唯一允许的 hash 计算入口（含 §4.4 null 白名单与 §4.6 缺字段校验） |
| `test_gen_golden.py` | 上者行为的 pytest 回归（null 白名单正反、缺字段、NaN/Inf、`-0.0`、pointer 精确、数组顺序） |

当前 hash（2026-12-12 复算，与两份 `.sha256` 一致）：

```text
candidate_execution.q36_minimal  40b7d0f4b32b043b657a19ea1b049dc4807b2638d805f614436610206de6b919
candidate_execution.q4_bipolar   08fefd1f4d9599438ae0a7142be787af5f6c799d382e5d484e0892d3032885d7
```

## 2. 生成与校验命令

> **默认只读**：不带 `--write` 时脚本**绝不落盘**，行为等价于 `--check`。写操作必须显式声明 `--write`。

在仓库根 `c:\CX-S` 执行（PowerShell）：

```powershell
# 只校验现有文件与 .sha256 是否一致（默认行为；CI / 契约校验用这一条）
python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py

# 同上，显式写法（run_all_contracts.py 传的就是 --check）
python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py --check

# 排除语义 + 敏感性自检（只读）
python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py --selftest

# 校验 + 自检串跑（只读）
python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py --check --selftest

# 【唯一落盘入口】显式重写两份 json + sha256，并立即回读复核
python .trae\specs\implement-motivation-affect-engine\contracts\fixtures\golden\gen_golden.py --write
```

| 参数 | 落盘 | 行为 |
|---|---|---|
| （无参数） | 否 | 等价 `--check` |
| `--check` | 否 | 复算两份夹具 hash 并与 `.sha256` 比对 |
| `--selftest` | 否 | 34 项排除语义 + 敏感性自检 |
| `--check --selftest` | 否 | 两者串跑 |
| `--write` | **是** | 重写 4 个文件后立即回读复核（`--write` 与 `--check` 互斥） |

pytest 回归（工作目录 `c:\CX-S\.trae\specs\implement-motivation-affect-engine`）：

```powershell
python -m pytest -q contracts/fixtures/golden/test_gen_golden.py
```

脚本只读写本目录内的 golden 文件，不修改 `contracts/core/` 与任何其它目录。生成顺序是
**先落盘 → 再从磁盘回读 json → 计算 hash**，因此被 hash 的就是文件中真实存在的内容。

### 2.1 字面 hash 硬锁定（防止"改算法后重写"静默通过）

`test_gen_golden.py` 顶部有两组**独立于脚本**的字面常量：

```python
PINNED_SHA256 = {           # 两份夹具的 sha256，写死在测试里
    "candidate_execution.q36_minimal": "40b7d0f4…b919",
    "candidate_execution.q4_bipolar":  "08fefd1f…85d7",
}
PINNED_CANONICAL = { ... }  # 两份 canonical 字节串，逐字节写死在测试里
```

它们构成三角校验，三条必须同时成立：

1. `.sha256` 文件内容 == `PINNED_SHA256`；
2. `canonical_text(落盘 json)` == `PINNED_CANONICAL`（键序、分隔符、浮点最短往返表示全部锁死）；
3. `SHA256(PINNED_CANONICAL)` == `PINNED_SHA256`。

只有第 1 条时，改动规范化算法后重跑 `--write` 会同步改写 `.sha256`，测试照样全绿——算法漂移被静默吸收。
加上第 2、3 条后，任何算法改动都会让测试失败，且**无法通过重写 `.sha256` 消除**。代价是：
变更夹具或算法时必须**手工**同步更新这两个常量（这是刻意的摩擦，不允许用脚本自动生成）。

## 3. hash 规则（与 canonicalization.md 对齐）

1. **排除字段仅限精确 JSON Pointer**（`§3`）：`/steer/request_id`、根级 `/prepared_at`、`/sent_at`、
   `/audit_created_at`、`/non_semantic_reason`、`/evidence_display`（脚本内 `EXCLUDED_POINTERS`，6 项，
   由 `test_excluded_pointers_are_the_documented_six` 锁定）。
   禁止按字段名递归删除——两份夹具刻意保留全部 5 个根级展示/传输字段与 `steer.request_id`，
   同时也包含 `steer` 对象内的语义字段：`--selftest` 的「steer 内新增 `created_at` 必须改变 hash」与
   「`directions[0].prepared_at` 必须改变 hash」是这条的反证用例。
2. **键排序**：JSON object key 按 Unicode code point 升序；**数组顺序保持不变**（`units`、`weights`、`directions` 均顺序敏感）。
3. **紧凑分隔符** `(",", ":")`，`ensure_ascii=false`，无注释、无尾随空格、无末尾换行。
4. **浮点**：先转到 IEEE-754 binary32，再把该 binary32 **无损提升**为 float64，然后用 Python/ECMAScript
   最短往返十进制表示（必须能还原同一 binary32）。因此两个落在同一 binary32 上的 float64 输入必然同 hash
   （例：`0.1` 与 `0.1+1e-12` 都规范化为 `0.10000000149011612`），而超出 binary32 精度的差异会被合并。
   两份夹具的浮点值刻意取 **binary32 可精确表示**的值（`0.0/0.125/0.25/0.375/0.5/0.75/1.0/1.25/1.5/2.0/-0.25/-1.25`），
   因此规范化文本与文件文本一致，便于人工核对；真实标定值不必可精确表示，规则仍由脚本统一处理。
5. `-0.0` 统一为 `0.0`；禁止 NaN / Infinity / -Infinity（`math.isfinite` 前置拒绝）。
6. **JSON `null` 白名单（`§4.4`，脚本内 `NULL_WHITELIST`）**：
   - derived unit 三处线路语义：`g_raw=null`（原值 NaN）、`clamp_lo=null`（该侧 -Infinity）、`clamp_hi=null`（该侧 +Infinity）；
   - `model.vision_weights_sha256=null`：`canonicalization.md §2` 的输入对象示例显式给出该值，属**结构性可空**（无视觉权重），不是执行字段。

   白名单之外的任何 `null`（含数组元素为 `null`）一律抛错，例如 `units[0].g`、`units[0].p_bar`、
   `steer.epsilon[0]`、`model.tag`、`directions[0].dir_id` 为 `null` 均被拒绝。
7. **缺失必填字段一律拒绝（`§4.6`）**，canonicalizer 不补默认值：根级 `schema_version/model/sources/steer/directions`；
   `model` 6 键；`sources` 5 键；`steer` 8 键；`units[*]` 15 键（`layer, dir_slot, layer_group, alpha_abs, g, g_raw,
   p_bar, inv_sigma, clamp_lo, clamp_hi, write_weight, unit_role, flags, pair_mode, opp_unit_index`）；
   `directions[*]` 3 键（`dir_id, dir_slot, vector_table_sha256`）。`steer/units`、`directions` 必须是非空数组。
8. `write_weight` 长度由模型 profile 校验：q36 = 1、q4 = 4，不得固定为 4（本目录两份夹具按此构造）。
9. `agent_id`、`kappa`、`preset_version`、`rules_version`、`model.*`、`sources.*`、`directions[*]` 全部参与 hash。

## 4. 两份夹具的规则差异（q36 vs q4）

| 维度 | `q36_minimal` | `q4_bipolar` |
|---|---|---|
| `n_streams` | 1 | 4 |
| `write_weight` 长度 | 1（`[1.0]`） | 4（`[1.0, 0.5, 0.25, 0.0]`，含 0 权重元素） |
| `units` 数量 | 1（无配对） | 2（`unit_role` 0/1，`pair_mode=1`，`opp_unit_index` 互指 1/0） |
| derived null | `g_raw` / `clamp_lo` / `clamp_hi` **全为 null**（三处白名单正例） | pos：`g_raw=0.375`、仅 `clamp_hi=1.25`；neg：`g_raw=null`、仅 `clamp_lo=-1.25`（单侧 clamp + 负数边界） |
| `model.vision_weights_sha256` | `null`（结构性 null 白名单正例） | 64 hex（非 null 对照） |
| `epsilon` | `[0.0, 0.0]` | `[0.0, 0.125, 0.0, 0.125]` |
| `omega_tilde_layer` / `tau_layer` | 各 1 项 | 各 2 项 |
| `directions` | 1 条（`dir_slot=3`） | 2 条（`dir_slot=5/6`） |
| 主要覆盖的规则 | 单流最小形态、`write_weight` 长度按 profile 取 1、derived unit 三处 null、无配对 unit | 四流 `write_weight` 长度 4、单侧 clamp、pair/opp 双向、负值 clamp、多方向、数组顺序敏感（`units`/`write_weight`） |

两份夹具的公共前提相同：全部浮点 binary32 可精确表示、`agent_id`/`kappa`/`preset_version`/`rules_version` 均在位、
5 个根级展示/传输字段与 `steer.request_id` 刻意保留（用于证明排除集合是 pointer 而非名字黑名单）。

## 5. 自检与测试结果（2026-12-12 复跑）

`--check`（无参数时同样是这条路径，不写文件）：

```text
[INFO] PASS candidate_execution.q36_minimal.json == 40b7d0f4b32b043b657a19ea1b049dc4807b2638d805f614436610206de6b919
[INFO] PASS candidate_execution.q4_bipolar.json == 08fefd1f4d9599438ae0a7142be787af5f6c799d382e5d484e0892d3032885d7
[INFO] mode=check failures=0 elapsed=45.3ms
```

`--selftest`：**34 项全部 PASS**（`failures=0`），覆盖

- 不改变 hash（8 项）：`prepared_at`、`sent_at`、`audit_created_at`、`non_semantic_reason`、`evidence_display`、
  `/steer/request_id`、`-0.0 → 0.0`、键顺序无关；
- 改变 hash（17 项）：在 `steer` 内**新增** `created_at`（证明不按字段名递归删除）、`directions` 内新增 `prepared_at`、
  `agent_id`、`kappa`、`layer`、`dir_slot`、`alpha_abs`、`g_raw: null → 0.0`、`clamp_hi: null → 1.0`、
  `write_weight[0]`、`flags`、`opp_unit_index`、`omega_tilde_layer[0]`、`tau_layer[0]`、方向向量 hash、
  `a10_probe_set_sha256`、数组顺序；
- 拒绝（9 项）：`units[0].g`/`units[0].p_bar`/`steer.epsilon[0]`/`model.tag` 为 `null`、
  缺 `units[0].p_bar`、缺 `units[0].g_raw`、缺 `sources`、Infinity、NaN。

`python -m pytest -q contracts/fixtures/golden/test_gen_golden.py`：

```text
57 passed in 0.22s
```

其中 9 条为字面锁定（§2.1）：`test_pinned_literals_cover_all_fixtures` + 4 组 × 2 份夹具的
「`.sha256` == 字面 hash」「canonical 字节串 == 字面量」「SHA256(字面字节串) == 字面 hash」
「生成器输出 == 字面 hash」。

`--write` 幂等性实测：对 4 个 golden 文件做写前/写后 `Get-FileHash` 比对 → **BYTE-IDENTICAL**
（重写不改变内容，仅刷新 mtime），说明默认行为从"写"改为"读"之前落盘的文件与生成器输出一致。

## 6. 与 canonicalization.md §6 的对照（文件名差异已不存在）

本目录此前记载"`canonicalization.md §6` 写的是 `fixtures/candidate_execution.minimal.json`，需在冻结前同步为实际路径"。
该差异**已不存在**：`canonicalization.md:86-87` 现已直接写明实际路径
`fixtures/golden/candidate_execution.q36_minimal.json` 与 `fixtures/golden/candidate_execution.q4_bipolar.json`，
并给出对应的真实 hash。即：文档与目录**同名同数**，无待同步项。
（唯一剩余口径差：`canonicalization.md:88` 记 `--selftest` 为 26 项，本目录实测为 34 项——属数量记录漂移，
以脚本输出为准，不构成契约差异。）

## 7. 上游测试用例状态（"当前失败"与"16 passed"两条声明均已过期）

本文件此前记载 `fixtures/test_contract_drafts.py::test_execution_hash_covers_each_semantic_field` 当前失败
（`AssertionError: ('agent_id',)`）。该声明**已过期**：该用例的变异逻辑是 `old + 2`（`agent_id: 1 → 3`），
不再是"一律改为 `1`"，因此变异有效、断言成立。

2026-12-12 18:58 实测（工作目录 `.trae/specs/implement-motivation-affect-engine`）：
`python -m pytest -q contracts/fixtures/test_contract_drafts.py` → **44 passed**（早前记录的 16 / 22 / 27 / 38 均已过期；
用例数随并行分支新增而增长，判定以 `run_all_contracts.py` 的 `rc`/`overall` 为准）；其中与 execution hash 直接相关的两条
（`test_execution_hash_excludes_only_transport_fields`、`test_execution_hash_covers_each_semantic_field`）均通过。
即：`agent_id` 确实参与 hash，本目录 `--selftest` 的 `agent_id 变化` 用例给出同向证据。

## 8. 使用约束

- 修改任一夹具必须用 `gen_golden.py --write` 重算（**默认不带 `--write` 时不会落盘**），并同步 `test_gen_golden.py` 的
  `PINNED_SHA256` / `PINNED_CANONICAL`；禁止手工编辑 hash，也禁止用脚本自动回填那两组字面常量。
- 新增排除字段必须先改 `core/canonicalization.md §3` 再改本目录，顺序不可颠倒；新增 `null` 白名单同理（先改 `§4.4`）。
- 本目录的约束校验以 `gen_golden.py` 为唯一实现，C++ 侧与 Python 侧的 binary32 一致性属 T2b 对拍范围，尚未验证
  （`core/canonicalization.md §7` 第 2 项，状态 `当前不可判定`）。
- 本目录所有文件（含两份 `.sha256`）都在 `contracts/SNAPSHOT.json` 的覆盖范围内：改动夹具会让
  `contracts/snapshot.py --check` 失败并使旧 `verify_report.json` 失去绑定，须按
  `contracts/README_snapshot.md` 的 `--write → run_all → --check` 顺序重新取证。
- 这些数值是**测试用途**，不是真实标定结果，不得作为生产系数来源。
