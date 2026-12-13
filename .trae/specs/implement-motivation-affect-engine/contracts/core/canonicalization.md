# 候选执行制品 canonicalization（draft-v1）

## 1. 目的

`candidate_execution_hash` 绑定**实际将发送给引擎的 STEER 执行内容**及模型/标定/方向来源，不绑定外层内存 `SteeringSpec`，也不等于 A10 报告文件 hash。

## 2. 输入对象

候选执行制品是实际线路 JSON 的超集，逻辑字段如下：

```json
{
  "schema_version": 1,
  "model": {
    "tag": "qwen3.6:35a3b",
    "engine": "strata_q36",
    "engine_patch_sha256": "<64 hex>",
    "main_weights_sha256": "<64 hex>",
    "vision_weights_sha256": null,
    "compat_sha256": "<64 hex>"
  },
  "sources": {
    "dir_registry_sha256": "<64 hex>",
    "calib_sha256": "<64 hex>",
    "preset_sha256": "<64 hex>",
    "mapping_ga_sha256": "<64 hex>",
    "a10_probe_set_sha256": "<64 hex>"
  },
  "steer": {
    "v": 1,
    "enabled": true,
    "n_streams": 1,
    "hidden": 2048,
    "epsilon": [0.0, 0.0],
    "omega_tilde_layer": [],
    "tau_layer": [],
    "units": []
  },
  "directions": [
    {"dir_id": "valence_pos", "dir_slot": 3, "vector_table_sha256": "<64 hex>"}
  ]
}
```

实际 `units[]` 每项必须包含线路协议要求的全部执行字段：`layer, dir_slot, layer_group, alpha_abs, g, g_raw, p_bar, inv_sigma, clamp_lo, clamp_hi, write_weight[4], unit_role, flags, pair_mode, opp_unit_index`。`omega_tilde_layer`、`tau_layer` 使用实际完整表，不用省略号；真实 hidden/层 shape 由模型 profile 校验。

## 3. 排除字段

仅排除：

- 仅限精确 JSON Pointer `/steer/request_id`（实际线路位于 steer 对象内）；
- 仅限 `/prepared_at`、`/sent_at`、`/audit_created_at` 三个根级传输时间戳；
- 仅限 `/non_semantic_reason` 与 `/evidence_display` 两个展示字段。

禁止按字段名递归删除。任何新增排除字段必须先修改本清单与 golden vectors。

`agent_id`、`preset_version`、`rules_version` 若影响执行或选择，必须保留。`trace_id/turn_id/intent_id/intent_version/state_version/binding_id` 不进入 execution hash，但进入独立 binding 记录。

## 4. 规范化算法

1. 使用 UTF-8、JSON object key 按 Unicode code point 排序；数组顺序保持不变（尤其 units、layers、directions）。
2. 紧凑分隔符 `(",", ":")`，`ensure_ascii=false`，不输出注释、尾随空格或末尾换行。
3. 整数保持整数；浮点先转换为 IEEE-754 binary32，再将该 binary32 值无损提升为 float64，并按 ECMAScript/Python 最短往返十进制表示（必须能还原同一 binary32）；禁止先以 float64 计算新值再直接序列化。
4. `-0.0` 统一为 `0.0`；有限值之外禁止 NaN/Infinity/-Infinity。JSON null 仅允许三种线路语义：derived unit 的 `g_raw=null`（原值 NaN）、`clamp_lo=null`（该侧 -Infinity）、`clamp_hi=null`（该侧 +Infinity）；其他执行字段缺失/null 一律拒绝。
5. `write_weight[n_streams]` 的长度由模型 profile 校验：q36=1、q4=4；不得固定为 4。`kappa/agent_id/preset_version/rules_version` 若参与编译或执行，必须保留在执行制品中。
6. 缺失的可选执行字段不得由 canonicalizer 补默认值；必须在进入规范化前由编译器显式填充，否则报错。
7. 对规范化字节计算 SHA-256，输出小写 hex。
8. join 前从**实际待发 STEER payload + 已固定来源信息**重新构造同一对象并重算；任何差异都拒绝绑定，不允许重新编译后沿用旧 A10。

## 5. 与 A10/binding 的关系

```text
candidate_execution_hash = SHA256(canonical(execution_artifact))
a10_attestation = {candidate_execution_hash, report_sha256, verdict, coverage, ...}
binding = {
  binding_id, candidate_execution_hash, intent_id, intent_version,
  state_version, cxo_agent_id, session_id, turn_id, generation_round,
  steer_request_id, engine_slot, expires_at
}
```

A10 通过只对该 execution hash 有效。改变任一 unit、方向向量、层、系数、clamp、write_weight、role、pair/opp、flags、epsilon/kappa、omega/tau 或模型/标定来源，都会产生新 hash，必须重新取得 A10。

## 6. Golden vectors

- `fixtures/golden/candidate_execution.q36_minimal.json` / `.sha256`：q36 单流最小执行制品（`n_streams=1`、`write_weight` 长度 1、`g_raw/clamp_lo/clamp_hi=null`），数值为测试用途，不是真实标定。当前 hash：`40b7d0f4b32b043b657a19ea1b049dc4807b2638d805f614436610206de6b919`。
- `fixtures/golden/candidate_execution.q4_bipolar.json` / `.sha256`：q4 四流 + 单侧 clamp + 双向 pair。当前 hash：`08fefd1f4d9599438ae0a7142be787af5f6c799d382e5d484e0892d3032885d7`。
- 生成与自检脚本：`fixtures/golden/gen_golden.py`（`--check` 复算、`--selftest` 语义与敏感性 26 项）；禁止手写 hash。
- 测试至少生成以下变体并断言 hash 改变：`layer`、`dir_slot`、`alpha_abs`、`g_raw`、`write_weight[0]`、`opp_unit_index`、`flags`、`omega_tilde_layer[0]`、`tau_layer[0]`、方向向量 hash、`a10_probe_set_sha256`。
- 测试还必须覆盖：key 顺序无关、非语义字段排除、数组顺序敏感、`-0.0` 归一、`g_raw=null` 保留、NaN/Infinity 拒绝、缺字段拒绝。

## 7. 未冻结项与回收状态

本节此前的标题是「待 T2a 冻结」，四项笼统挂在 T2a 名下。实际上其中第 4 项已被 T2a 的 schema 固定，
不应继续以"待冻结"姿态存在；其余三项不属于 T2a 范围。回收如下（状态用三值标记）：

| # | 未冻结项 | 归属 | 状态 | 说明 |
|---|---|---|---|---|
| 1 | 真实线路 JSON 的精确字段名与 `omega/tau` 编码（数组或 map） | **T2b** | `当前不可判定` | 依赖 T1 真机线路抓取；本层只有 `§2` 的逻辑字段，无真机样本可比对 |
| 2 | binary32 序列化在 Python/C++ 两侧的一致性测试 | **T2b** | `当前不可判定` | Python 侧已由 `fixtures/golden/` 的 golden vectors 锁定（含字面 hash 硬断言）；C++ 侧对拍未实现，跨语言一致性无证据 |
| 3 | 现有 `canonical.py` 可复用范围与版本迁移 | **T2b** | `当前不可判定` | 未逐行比对该实现与本节规范的差异面；迁移路径未定 |
| 4 | ~~A10 报告中 `coverage` 是单 spec 精确匹配还是显式包络~~ | T2a | **已闭合（T2a）** | 已裁决为**精确匹配**：`a10Coverage.mode = {"enum": ["exact"]}`，且 `verdict=pass ⇒ coverage.mode="exact"` 由 `allOf` 强制；正向/反向由 `mock/scenarios/a10.ok.json` 与 `a10.tampered.json` 覆盖。本条不再作为未决项 |

约束：

- 第 1～3 项**不属于 T2a 冻结范围**，冻结前不得视为已结论；其证据缺口与 `runtime/README.md §3` 的
  U1～U7 同属 T2b 未闭合范围，不得由本层单方面宣布闭合。
- 某项只有在 `public/schema/`（或本节自身）给出可执行约束，且 golden vectors 或等价夹具给出正反样例后，
  才可把状态改为 `已闭合`；仅有文字约定不算闭合。
- `当前不可判定` 是合法状态，不得降级为"默认完成"。
- 本文件的**文字**本身也在 `contracts/SNAPSHOT.json` 的覆盖范围内（见 `README_snapshot.md`）：
  冻结证据 = `SNAPSHOT.json` 的内容指纹 + 在该字节集合上跑出的 `verify_report.json`（`overall=PASS`）。
  修改本节任何一行都会改变快照指纹，从而要求重新生成报告。
