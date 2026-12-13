# T4 情绪→方向映射与 A10 绑定（预研草案 draft-v1）

> 状态：**预研草案 / 未冻结**。依赖 T2a（`contracts/core/`）已冻结；本文件不是契约，不得据此宣称实现完成。
> 本目录只允许产出 `t4_affect_mapping.md` 与 `t4_mapping_vectors.json`；**不修改** schema、fixtures、`public/`、CX-S 源码。
> 对应 Task：`.trae/specs/implement-motivation-affect-engine/tasks.md` → Task 4（`[P1]`，Depends On T2a）。
> 对应需求：FR-8（方向意图与 A10 绑定）、AC-7（35B 闭环含篡改反例）、AC-8（故障矩阵无半生效）、TR-4.1/TR-4.2。

## 0. 三段交接（工程过程 / 交接状态 / 最终结果）

| 段 | 内容 |
|---|---|
| (1) 工程过程 | 依次读取 `core/canonicalization.md` → `core/compatibility_matrix.md` → `core/motivation_v2_ext.schema.json`（intent/directionSelection/a10Attestation）→ `core/motivation_v2.schema.json`（precheckResult/issuedBinding）→ `core/motivation_v2_config.schema.json` → `core/needs_catalog.md` → `core/errors.md` → `spec.md` FR-8/AC-7/AC-8 → 只读核对 `cx_steer/types.py`、`adapter.py`、`compiler.py`、`ids.py`、`presets.py`、`canonical.py`、`a10.py`、`profiles.py` → 复算 golden/tamper 执行哈希 → 产出本文与 `t4_mapping_vectors.json`。 |
| (2) 交接状态 | **未闭合**。本产物为草案，未过 GN-004；§10 的 A–G 中 **D 已按 2026-12-12 裁决闭合**（按当前默认执行、标注可覆盖，见 §10-D 与 §12），A/B/C/E/F/G 仍开放。判定头**双轨**（在线 Strata `choice-token` / 离线 HF Pointer/Score）与**视觉先校准**两条裁决对本文件的引用关系见 §8.1。 |
| (3) 最终结果 | 产出物：`contracts/design/t4_affect_mapping.md`（本文件）、`contracts/design/t4_mapping_vectors.json`（22 个确定性向量）。验证结论：① `candidate_execution_hash` 可复算——q36 `40b7d0f4…b919`、q4 `08fefd1f…85d7`，与 `canonicalization.md` §6 一致；② 4 个篡改变体重算后哈希均改变（§7.3 表，实测）；③ 13 个映射向量与 §4 管线逐条自洽（本轮以脚本按本文件算法复算核对，13/13 一致）。**未**产出：可运行实现、A10 报告、真机证据。 |

---

## 1. 范围与不做什么

**做**：episode+needs → 方向候选的稀疏可配置矩阵（纯逻辑）；候选 → 执行制品（canonical payload）→ `candidate_execution_hash`；hash → A10 attestation 的校验流程；确定性向量。

**不做**（交回主线程/其它 Task）：HTTP 端点与签发（T7）、真实 A10 复算与 dump 读取（T7/T16）、needs/episode 计算与持久化（T5/T6，属 CX-O）、真机注入证据（T11/T16）。**T4 不 import `cx_serve`/`cx_calib`**（TR-4.2）。

---

## 2. 输入

### 2.1 来源与归属

- `episode`：CX-O 依 FR-4 派生（`valence[-1,1]`、`arousal/control/certainty[0,1]`、触发需要、证据、置信度、`state_version`）。
- `needs`：按 `needs_catalog.md`「配置归属」——CX-S **只接收方向门控所需子集**，不持有 needs 真相。缺项即视为 `NO_VALUE`（不是 0，也不是默认值），对应规则不触发并记 `need_absent`。
- CX-O **不下发任何系数**（`FORBIDDEN_STEER_FIELDS`，`cx_steer/adapter.py` L32-43 已写死 `alpha_norm/g_raw/alpha_abs/g/kappa/...`）。映射只决定「选哪个方向、权重多少」，系数一律服务端生成。

### 2.2 输入对象（T4 内部形态，非线路契约）

```json
{
  "episode": {"episode_id": "ep-1", "valence": 0.72, "arousal": 0.20, "control": 0.80,
              "certainty": 0.85, "confidence": 0.90, "state_version": 7},
  "needs": {"curiosity": 0.20, "social_need": 0.30, "creative_drive": 0.20, "fatigue": 0.10,
            "belonging": 0.30, "competence": 0.50, "autonomy": 0.50, "safety": 0.80},
  "registry": {"slots": {"valence_pos": 3, "valence_neg": 7, "calm_pos": 1,
                          "calm_neg": 11, "focus_pos": 5, "focus_neg": 9},
                "calibrated": {"valence_pos": [7,11,15,19,23,27,31,35], "...": "..."}},
  "profile": {"model_tag": "qwen3.6:35a3b", "n_streams": 1, "num_layers": 40},
  "gate": {"mode": "enabled", "intent_ttl_s": 30, "intent_max_delta_per_min": 0.5,
            "now_ts": 1796500000.0, "last_committed": {"valence": {"weight": 1.0, "ts": 1796499990.0}}},
  "matrix_override": null
}
```

- `registry.slots` 的唯一真相源是 `data/generated/*/pairs.json`（经 `cx_steer.ids.load_pairs`）。实测 q36 注册表：`valence_pos=3 / valence_neg=7 / calm_pos=1 / calm_neg=11 / focus_pos=5 / focus_neg=9`，三对均为 `mode="independent"`、`layer_group="QSA"`（仅审计）。
- `registry.calibrated` 来自 `calib.json.layers`（q36 实测覆盖 layer 1..39，`tau_gdn=2.2952701745209176`、`tau_qsa=4.673939163447486`）。
- `gate.mode` 取**求交后**的 `effective_mode`（`enabled && auto_start && (mode != "off")`，缺键 fail-closed；见 §8.1），取值域仍为 `off|observe|shadow|enabled`：`off/observe/shadow` 时映射照常产出候选用于展示与影子对比，但**不得**签发可注入 binding（AC-6）。

---

## 3. 稀疏可配置矩阵（draft-v1）

### 3.1 结构

矩阵是**规则列表**而非稠密表：未命中的 (feature, direction) 组合不占位、不产生隐式 0 权重。首版配置形态建议作为 `mapping_ga.json` 的扩展键 `affect_rules`（见 §11-A）。

```json
{
  "matrix_version": "draft-v1",
  "direction_allowlist": ["valence_pos","valence_neg","calm_pos","calm_neg","focus_pos","focus_neg"],
  "polarity_axes": [
    {"axis": "valence", "positive": "valence_pos", "negative": "valence_neg"},
    {"axis": "calm",    "positive": "calm_pos",    "negative": "calm_neg"},
    {"axis": "focus",   "positive": "focus_pos",   "negative": "focus_neg"}
  ],
  "limits": {"confidence_min": 0.6, "max_total_gain": 1.0, "max_single_weight": 1.0,
              "max_dirs_per_candidate": 3, "max_candidates": 3, "max_units_per_candidate": 64,
              "intent_ttl_s": 30, "intent_max_delta_per_min": 0.5},
  "rules": [ ...见 3.2... ],
  "blocked_needs": [
    {"rule_id": "needs.fatigue.high", "feature": "need.fatigue", "op": "ge", "value": 0.70,
      "need_id": "fatigue", "reason": "need_not_steer_mappable"},
    {"rule_id": "needs.safety.low",  "feature": "need.safety",  "op": "le", "value": 0.50,
      "need_id": "safety",  "reason": "need_not_steer_mappable"}
  ]
}
```

规则项（单条只表达一个方向，稀疏性来自「不写就没有」）：

```json
{"rule_id": "affect.valence.pos", "family": "affect", "all_of": [{"feature": "episode.valence", "op": "ge", "value": 0.35}],
 "axis": "valence", "dir_id": "valence_pos", "polarity": "positive", "weight": 1.0, "min_confidence": 0.6}
```

`op` 只允许 `ge|le`；`all_of` 为 AND；`weight` 是该规则对方向的贡献分（同一方向多条规则**求和**，上限 `max_single_weight`）。

### 3.2 首版规则表（9 条 + 2 条 blocked）

| rule_id | 条件（all_of） | axis | dir_id | polarity | weight |
|---|---|---|---|---|---|
| `affect.valence.pos` | `episode.valence ≥ 0.35` | valence | `valence_pos` | positive | 1.0 |
| `affect.valence.neg` | `episode.valence ≤ -0.35` | valence | `valence_neg` | negative | 1.0 |
| `affect.calm.pos` | `episode.arousal ≤ 0.35` ∧ `episode.control ≥ 0.50` | calm | `calm_pos` | positive | 0.8 |
| `affect.calm.neg` | `episode.arousal ≥ 0.75` | calm | `calm_neg` | negative | 0.8 |
| `affect.focus.pos` | `episode.certainty ≥ 0.60` ∧ `episode.control ≥ 0.60` | focus | `focus_pos` | positive | 0.7 |
| `affect.focus.neg` | `episode.certainty ≤ 0.35` | focus | `focus_neg` | negative | 0.7 |
| `needs.curiosity.high` | `need.curiosity ≥ 0.65` | focus | `focus_pos` | positive | 0.5 |
| `needs.belonging.high` | `need.belonging ≥ 0.65` | valence | `valence_pos` | positive | 0.4 |
| `needs.creative.high` | `need.creative_drive ≥ 0.70` | focus | `focus_pos` | positive | 0.3 |
| `needs.fatigue.high`（blocked） | `need.fatigue ≥ 0.70` | — | **不映射** | — | — |
| `needs.safety.low`（blocked） | `need.safety ≤ 0.50` | — | **不映射** | — | — |

- `fatigue`/`safety` 的 `steer_mappable=false`（`needs_catalog.md`、`motivation_v2_ext.schema.json#/definitions/needDescriptor`）是**硬约束**：blocked 规则只产出 `unavailable` 说明，**永不产出任何方向**——疲劳高不得映射为负面注入。
- `social_need`/`competence`/`autonomy` 首版**无规则**（稀疏设计），不视为错误，不产出 `unavailable`。

### 3.3 方向 allowlist

首版只允许 6 个已登记方向。规则指向 allowlist 之外（如历史 `custom_serene_pos`、`persona_*`）→ 整份矩阵在**装载期 fail-closed** 拒绝（`direction_not_in_affect_allowlist`，见向量 V13），不静默降级、不逐条跳过。理由：`canonicalization.md` 的 `directions[].dir_id` 进 hash，任意扩方向等于扩 A10 覆盖面对账成本。

---

## 4. 确定性门控管线（G0–G10）

顺序固定、每步只读前一步产物；同一输入 + 同一 `matrix_version` + 同一 registry/calib 必得同一输出（TR-4.1）。

| 步骤 | 判定 | 不通过时 |
|---|---|---|
| **G0 校验** | 有限值、`valence∈[-1,1]`、其余 ∈[0,1]、`confidence∈[0,1]`、`state_version` 单调 | `episode_invalid`（422 `motivation_event_invalid`） |
| **G1 过期** | `now_ts < 签发时间 + intent_ttl_s` 且 `state_version == 当前` | `intent_expired` / `intent_state_version_stale`；旧 version 不得执行 |
| **G2 全局置信度** | `episode.confidence ≥ confidence_min(0.6)` | `mode=none` + `low_confidence` |
| **G3 规则求值** | 按 `rule_id` **升序**逐条求值（确定性） | 单条不命中即跳过（不记错误） |
| **G4 注册/标定** | `dir_id ∈ registry.slots` 且 `registry.calibrated[dir_id] ≠ []` | `direction_unregistered` / `direction_uncalibrated` |
| **G5 极性互斥** | 同一 axis 只允许一侧存活（见 §5） | 平分 → 两侧全弃 + `polarity_conflict`；不等 → 高分侧胜出 |
| **G6 总增益** | `Σ weight ≤ max_total_gain(1.0)` | 超出则整体按 `factor = 1.0/Σ` 等比缩放（`gain_scaled=true`），不做二次截断 |
| **G7 变化率** | `|w_new − w_prev| ≤ intent_max_delta_per_min × Δt_min` | 裁到 `w_prev ± allowed`（`rate_limited=true`）；无 `last_committed` 时不裁 |
| **G8 排序/裁剪** | 按 `(weight desc, dir_id asc)` 排序，取前 `max_dirs_per_candidate(3)` | 被裁项记 `trimmed_by_dirs_cap` |
| **G9 units 上限** | `units = k × |layer_set| × units_per_layer_dir ≤ max_units_per_candidate(64)` | 见 §6.2 结构上界；真超限 → `units_exceeded`（422，既有码） |
| **G10 A10** | 每个候选单独有 `a10_status == "passed"` | 该候选丢弃：`a10_unavailable` / `a10_coverage_mismatch` |

若最终无方向存活且 `unavailable` 为空 → 追加 `no_rule_matched`（中性 episode 的显式理由）。`unavailable` 按 `(code, target)` **去重保序**。

**G3 先求值、G4 后查登记**：只有「条件本身会命中」的规则才报 `direction_unregistered` / `direction_uncalibrated`；未命中的规则不因方向缺失而刷噪声（向量 V05 断言此点）。

### 4.1 候选生成

对排好序的方向序列取**前缀**：`candidate_k = top-k`，`k = 1..min(3, len)`。单候选最多 3 个方向（一个 axis 一个），因此候选数 ≤3，且天然满足 `precheckResult.candidates.maxItems=8`。每个候选都要独立编译 + 独立 A10（`coverage.spec_count=1`，`mode="exact"`）；禁止用包络覆盖。

### 4.2 unavailable 原因词汇（重要：来源分层）

| 原因 | 是否已在 `errors.md` 38 码内 | 载体 |
|---|---|---|
| `intent_expired` / `intent_state_version_stale` / `agent_mapping_missing` / `model_incompatible` / `unsupported_model_for_affect` / `units_exceeded` / `bipolar_both_sides` / `a10_unavailable` / `a10_coverage_mismatch` / `candidate_hash_mismatch` | ✅ | 端点 `error_code` 原样输出 |
| `low_confidence` / `no_rule_matched` / `need_not_steer_mappable` / `need_absent` / `direction_unregistered` / `direction_uncalibrated` / `polarity_conflict` / `direction_not_in_affect_allowlist` / `trimmed_by_dirs_cap` | ❌ **未登记** | 首版只写 `intent.reason`（字符串）与审计；**外泄为 HTTP `error_code` 前必须先登记到 `errors.md` 并走 s0601** |

---

## 5. 正反互斥：为什么是硬约束（代码依据）

`compiler.py` L197-244 的展开逻辑决定了「选一个方向」不是「选一个单元」：

1. 三对 affective 方向在 `pairs.json` 里都是 `mode="independent"`（`cos` 为正：valence 0.735 / calm 0.533 / persona 系亦同，**不是** bipolar 要求的 `cos ≤ -0.95`）。
2. `independent` 对每层会编译 **A(role=0) + derived B(role=1)** 两个单元：`alpha_abs_b = -k_add × alpha_abs_a`、`g_b = 1/g_a`、`g_raw_b = NaN`（`_build_derived`，L336-366）。
3. 因此**请求 `valence_pos` 已经在语义上同时推了 `valence_neg`**；若再显式请求 `valence_neg`，L197-199 的 `if dir_id in planned: continue` 会**静默丢弃**后者的系数（不报错、不审计）。这是最危险的一条：正反同时选择不会 422，而是静默改变实际执行内容。
4. `bipolar` 对才会 422 `bipolar_both_sides`（L210-218），当前注册表不适用。

**结论**：映射层必须在 G5 强制「一个 pair 最多一个方向」，并把另一侧交给编译器的 derived 单元；这是 A10 可复算的前提（derived 单元同样进 execution hash）。

---

## 6. canonical decision：方向 + 标定表 → 执行制品

### 6.1 编译步骤

1. **层集**：`layer_set = calib 层 ∩ profile.default_steer_layer_range(4,38)`，首版固定为 **QSA 层** `[7,11,15,19,23,27,31,35]`（8 层）。依据：三对 affective 对在 `pairs.json` 声明 `layer_group="QSA"`（仅审计），且历史唯一真机实证为 layer 31 valence；QSA 层使 `tau_layer` 恒为 `tau_qsa`，减少跨组抖动。层集下发**必须显式**，不得由代码算步长（`canonicalization.md` §4.6：不得由 canonicalizer 补默认值）。
2. **系数（服务端唯一路径）**：`cx_steer.presets.mapping_GA(mu, kappa, p_valence)`（`presets.py` L275-303）：
   - `alpha_norm = f32(alpha_scale · (mu − mu_ref))`，默认 `alpha_scale=0.02, mu_ref=0`；
   - `g_raw = f32(1 + gain_scale · (p_valence − p_ref_valence))`，默认 `gain_scale=0.30, p_ref_valence=1/3`，下限 `g_raw_floor=0`。
   - 逐轴语义投影（本草案新增先验，见 §10-C）：`p_valence = (valence+1)/2`（valence 轴）、`1 − arousal`（calm 轴）、`certainty`（focus 轴）；`mu = 该方向在 G7 后的 weight`。
   - `kappa` 来自 preset/管理面（`adapter.py` `_shared_kappa`/`coeff_override` 口径），映射层**不施加** κ（`mapping_GA` 注释明确只校验范围）。
3. **编译**：`SteerCompiler(profile, IdRegistry, CalibData, Preset).compile(CompileRequest(layers=[LayerDirs(layer, dirs)], coeffs={dir: DirCoeff(alpha_norm, g_raw)}, kappa=κ, source="decider"), request_id, agent_id, rules_version)` → `CompiledSteer{units, omega_tilde_layer, tau_layer}`。
   - `p_bar = f32(calib.p_bar)`、`inv_sigma = inv_sigma_from_sigma(calib.sigma)`、`clamp_lo/hi = clamp_bounds_from_inv_sigma(p_bar, inv_sigma)`；`write_weight` 长度 = `profile.n_streams`、Σ=1。
   - Step 6 A1–A4（float64，容差 1e-5）不通过 → `ContractError(code="assertion_failed")`，整候选作废。

### 6.2 units 结构上界

`|layer_set|=8`，independent 对 `units_per_layer_dir=2` → 每方向 16 units；`max_dirs_per_candidate=3` → **48 ≤ MAX_UNITS(64)**。结构上不会触发 `units_exceeded`；若未来扩到 4 方向（64）即触顶，必须在配置层限制。

### 6.3 执行制品字段清单（与 `canonicalization.md` §2/§4/§5 一致）

| 层 | 字段 | 说明 |
|---|---|---|
| 根 | `schema_version`, `model{tag,engine,engine_patch_sha256,main_weights_sha256,vision_weights_sha256,compat_sha256}`, `sources{dir_registry_sha256,calib_sha256,preset_sha256,mapping_ga_sha256,a10_probe_set_sha256}`, `steer{v,enabled,n_streams,hidden,epsilon,omega_tilde_layer,tau_layer,units}`, `directions[{dir_id,dir_slot,vector_table_sha256}]` | 必填，缺一即拒（`gen_golden.REQUIRED_FIELDS`） |
| 根（保留） | `agent_id`, `kappa`, `preset_version`, `rules_version` | 参与编译/执行 → 必须保留进 hash（`canonicalization.md` §3 末段） |
| 根（排除） | `/prepared_at`, `/sent_at`, `/audit_created_at`, `/non_semantic_reason`, `/evidence_display` | 仅这 5 个根级 pointer + 下面 1 个 |
| `steer`（排除） | `/steer/request_id` | 只此一个 pointer |
| unit（**15 字段**） | `layer, dir_slot, layer_group, alpha_abs, g, g_raw, p_bar, inv_sigma, clamp_lo, clamp_hi, write_weight, unit_role, flags, pair_mode, opp_unit_index` | 与 `InjectUnit` 的**线路子集**一致；`dir_id` 只在 `directions[]` 里，不进 unit |
| 表 | `omega_tilde_layer: [num_layers][n_streams]`、`tau_layer: [num_layers]` | 全表，不用省略号；golden 里长度 1 是**最小夹具**，不是真实 shape |
| null 语义（白名单 4 处） | `model.vision_weights_sha256`、`units[].g_raw`（NaN）、`units[].clamp_lo`（−∞）、`units[].clamp_hi`（+∞） | 其余 null 一律拒绝 |

### 6.4 hash 计算步骤

```text
1. A = 从「实际待发 STEER payload + 已固定 sources」重建执行制品（不重算系数，不补默认值）
2. validate(A): 必填字段齐全；null 仅 §6.3 白名单；units/directions 非空
3. strip(A): 仅按精确 pointer 删除 6 处（禁止按字段名递归删）
4. normalize: float → IEEE-754 binary32 → 无损提升 float64；-0.0 → 0.0；NaN/±Inf 拒绝；int 保持 int
5. text = json.dumps(normalize(strip(A)), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
6. candidate_execution_hash = sha256(text.encode("utf-8")).hexdigest()（小写）
```

**实现口径警告（必读）**：仓库现存两套规范化，**不可混用**。

| 实现 | 浮点编码 | 适用 |
|---|---|---|
| `cx_steer/canonical.py::hash_canonical` | `"f32:<8字节小写hex>"` 字符串 | `dir_registry_sha256`、`mapping_ga_sha256` 等**其它**哈希 |
| `canonicalization.md` §4 / `fixtures/golden/gen_golden.py::execution_hash` | binary32 提升 float64 的**最短往返十进制** | **仅** `candidate_execution_hash` |

T4 必须按右列实现（或直接调用 `gen_golden.execution_hash` 的等价实现），**不得**复用 `hash_canonical`——同一制品两套编码会得到不同字节，A10 必然对不上。两套哈希本身不冲突：左列结果以 hex 字符串形式嵌入 `sources.*` / `vector_table_sha256`。

---

## 7. A10 绑定与校验流程

### 7.1 制品结构

```text
candidate_execution_hash = SHA256(canonical(execution_artifact))            # §6.4
a10_attestation = {candidate_execution_hash, report_sha256, verdict, a10_status, coverage{mode:"exact",spec_count,probe_count}, model_tag?, engine?, dir_registry_sha256?, calib_sha256?, a10_probe_set_sha256?, evaluation_set_version?, attested_at?}
binding = {binding_id, candidate_execution_hash, intent_id, intent_version, state_version,
           cxo_agent_id, session_id, turn_id, generation_round, steer_request_id, engine_slot, expires_at}
```

`verdict→a10_status` 的映射由 `a10Attestation.allOf` 强制：`pass→passed`；`fail|unavailable→unavailable`；`coverage_mismatch→coverage_mismatch`；且 `verdict=pass` 必须 `coverage.mode="exact"`。

### 7.2 join 前校验（t4 之前，禁止重新编译）

| # | 检查 | 失败码 |
|---|---|---|
| 1 | 从**实际待发 payload**重建 A（不重新编译、不沿用旧对象） | `candidate_hash_mismatch` |
| 2 | `execution_hash(A) == attestation.candidate_execution_hash` | `candidate_hash_mismatch` (409) |
| 3 | `attestation.coverage.mode == "exact"` 且 `spec_count == 1` | `a10_coverage_mismatch` (409) |
| 4 | `attestation.a10_status == "passed"` 且 `verdict == "pass"` | `a10_unavailable` (409) |
| 5 | `model_tag/engine/dir_registry_sha256/calib_sha256/a10_probe_set_sha256` 与 A 一致（存在时） | `model_incompatible` / `a10_unavailable` |
| 6 | `expires_at`、`state_version`、`intent_version`、`generation_round` 未过期/未重放 | `intent_expired` / `intent_state_version_stale` |

任何一步失败 → 该候选不可注入；全部候选失败 → `steer:null` 继续聊天（AC-8 故障矩阵第 3 行）。

### 7.3 篡改矩阵（实测，非示例值）

以 `fixtures/golden/candidate_execution.q36_minimal.json` 为基（`candidate_execution_hash = 40b7d0f4b32b043b657a19ea1b049dc4807b2638d805f614436610206de6b919`），仅改一个执行字段、**报告文件保持不变**：

| 篡改 | 重算 hash | 结论 |
|---|---|---|
| `units[0].layer: 31 → 30` | `e36ff1e50cc372a9a65dbac9ca5c778846bc15227c2a7ab6e4998d75df1da49f` | 拒绝 `candidate_hash_mismatch` |
| `units[0].alpha_abs: 0.25 → 0.5` | `fb4cdf7354788f5c58058d989077e44b901a95ff0679353d4a941f2450dcad66` | 同上 |
| `units[0].g: 0.5 → 0.375` | `9606e309194f414e6f2d300bd9f9ff8a4203f9ef162a9a35c7313396419178e2` | 同上 |
| `units[0].write_weight[0]: 1.0 → 0.5` | `023d5cbe485debcebd9abdf1c9e434bd5e1841501da894210db668a421f16dae` | 同上 |
| （未篡改基线） | `40b7d0f4…de6b919` | 通过 |

**「报告文件不变」不构成复用理由**：`report_sha256` 只证明**报告文件**字节未变，不证明**执行制品**未变。唯一凭据是 `candidate_execution_hash`。同理：认证后重新编译（即使语义等价）也必须重出 A10。

---

## 8. 与 `cx_steer` 的接口假设（只读契约面）

| 假设 | 依据 | 风险 |
|---|---|---|
| A1 映射层只产出 `{dir_id, polarity, weight}`，不产出任何系数 | `FORBIDDEN_STEER_FIELDS`（`adapter.py` L32-43） | 低 |
| A2 系数唯一来源 `presets.mapping_GA(mu, kappa, p_valence)` | `presets.py` L275-303 | 中：其默认 `alpha_scale=0.02/gain_scale=0.30` 从未在 affect 语义上验证 |
| A3 层集显式下发，不在映射里算步长 | `canonicalization.md` §4.6 | 低 |
| A4 `write_weight` 长度 = `profile.n_streams`（q36=1、q4 系=4），**由 T4/T7 校验层实现** | `types.py` L292；`canonicalization.md` §4.5 | **高**：见 §9-R5，canonicalizer 实际不校验 |
| A5 `omega_tilde_layer`/`tau_layer` 长度 = `profile.num_layers` | `compiler.py` L389-416 | 低 |
| A6 每个方向在 independent 对下产 2 个 unit（primary + derived） | `compiler.py` L233-244 / L336-366 | 低 |
| A7 `dir_slot` 以 registry 为准；CX-O 若携带 `dir_slot` 必须与 registry 一致，否则拒绝 | `ids.py` §`slot()` | 中：schema 允许携带，语义未定 |
| A8 A10 复算入口 `cx_steer.a10.check(...)` 只读 dump + calib + steer-json | `a10.py` L82-171 | 中：见 §9-R6 |

### 8.1 外部裁决依赖（2026-12-12 同步，非本 Task 裁决）

| 依赖 | 裁决口径 | 对 T4 的实际约束 |
|---|---|---|
| 判定头双轨（`t6_jev_questions.md` §14） | 在线轨只用 Strata GGUF 的 **choice-token**；离线轨用 HF BF16 + **Pointer/Score 头**；同一 24 问题库，两轨各自记 `model_revision`/`head_version`，只对照不互替 | T4 **不参与**判定头选型，也不消费「哪一轨的读数」：T4 输入只有 `episode` + `needs`（§2），换轨不改变映射矩阵。语义有效性的事后证伪证据来自两轨对照（`t6` §14），**不得**用某一轨的单点读数当作映射先验正确的证明 |
| 视觉先校准（`t10a_vision_calibration.md` §5.1 G1–G8） | 未通过校准门槛的视觉证据**既不融合、也不参与图像判定**（融合零增量） | T4 的 `episode` 中 `valence/arousal/control/certainty` **不接受**视觉写入（`t5_reducer.md` §6.2 / `t10a` §1.3）：视觉只出方向符号与置信度修正，故「视觉是否已校准」不改变 T4 的映射输入。未校准图像题按 `t6` §8.1 `skip` ⇒ 该轮无 appraisal、无 episode 增量，T4 走中性分支，**不得**记成「视觉判为中性」 |
| 模式闸门（`t8_arbitration.md` §2.2） | `effective_mode = enabled && auto_start && (mode != "off")`；缺键 fail-closed（缺 `enabled` 视为未启用） | T4 的 `gate.mode` 入参必须接收**求交后**的 `effective_mode`（并把 `mode_forced_off.cause` 带入审计），不得直接吃配置原文 `mode`；`off/observe/shadow` 一律不签可注入 binding（§2.2 口径不变） |

---

## 9. 风险

### R1 映射先验可能无效（本草案最大风险）

§3.2 的阈值（0.35/0.75/0.60/0.65…）与权重（1.0/0.8/0.7/0.5/0.4/0.3）**没有任何数据支撑**：既无标注集，也无 35B 因果对照。AC-7 只要求「高正/高负/中性产生不同且可解释的 intent 或明确 unavailable」，不要求这三条先验在语义上正确。缓解：① 全部阈值进配置、可热改；② 首版默认 `shadow`（AC-6 出站零改变），先积累对照再启用；③ 每个 intent 必须携带命中 `rule_id` 与 `matrix_version` 以便回溯否决；④（2026-12-12 裁决）**不再等人类逐条确认先验**——按本表默认值执行，但标注为**可覆盖**：任何阈值/权重变更须走配置覆盖并把 `matrix_version` 升版（升版即旧 A10 不复用），语义有效性靠双轨判定头的对照数据（`t6_jev_questions.md` §14）事后证伪，而非事前审批。

### R2 疲劳不得映射为负面注入（已硬化为 blocked）

`needs_catalog.md` 与 `needDescriptor.steer_mappable=false` 已定：`fatigue`/`safety` 不映射。若把「疲劳高」映射为 `valence_neg`/`calm_neg`，等于用模型状态惩罚用户，且与「疲劳是休息信号」语义相反。本设计将其做成 `blocked_needs` 规则：只产出 `need_not_steer_mappable` 说明，永不产出方向（向量 V04 断言 `no_negative_direction`）。

### R3 Q4 → BF16 必须重标定（引用 T1 缺口分析）

`.trae/documents/20261212_模块0_动机v2_T1缺口分析.md` §5.2：R1「`p_bar`/`h_norm`/`sigma` 是权重相关统计，Q4 动态量化改变激活分布，BF16 上必须重测」；R2「`compat.json` 的 `weight_quant="unspecified"`，标定契约没有记录量化档，无法自证对应哪份权重」；R7「跨档对拍产生系统性偏差，审计链需按档隔离」。当前 `calib_qwen36` 来自 UD-Q4_K_XL，而 35B BF16 仍 `blocked`（缺 28.53 GB）。
**对本设计的直接影响**：`sources.calib_sha256` 与 `sources.compat_sha256` 已进 hash，所以「换档」在机制上不会静默复用 A10；但 §3.2 的映射先验是在 Q4 标定上校准的，**换 BF16 后即使 τ/p̄ 重跑，映射权重也没有跟着重标定**——必须在 T16 明确「fixture 与真机证据分开、不跨档引用」。

### R4 层集与先验耦合

层集固定为 8 个 QSA 层是**工程折衷**（units 上界 + τ 恒定），不是最优注入层结论。若 T9 证明 GDN 层更有效，层集变化 → `tau_layer` 变化 → execution hash 变化 → 全部 A10 作废重出。需在 T2b/T9 前保持层集可配置而非硬编码。

### R5 `write_weight` 长度无 canonical 层保护

实测：把 q4 制品（`n_streams=4`）的 `write_weight` 截为长度 1，`execution_hash` 仍返回 `a5932c7222a65b9d818d538e9f7a52f2d99e3fb22596846f9310b82fa33f3074` —— `canonicalization.md` §4.5 要求「由模型 profile 校验」，但 `gen_golden.validate_artifact` 只查字段存在性，**未实现长度校验**。T4/T7 必须在 canonicalize **之前**加 profile-aware 长度校验（`write_weight_length_mismatch`），否则畸形制品能拿到「合法」hash 与 A10。

### R6 A10 复算只读 `write_weight[0]`

`cx_steer/a10.py` L77：`weight = float((unit.get("write_weight") or [1.0])[0])`。四流模型下 stream 1–3 的权重被忽略，A10 判据与真实 kernel 行为不完全一致。T4 不修此行（越界），但必须在 T7 前登记为 A10 覆盖缺口：q4 系模型的 A10 结论目前**只能覆盖 stream 0**。

### R7 `directionChoice.alpha_abs` 语义冲突

`motivation_v2_ext.schema.json#/definitions/directionChoice` 允许 `alpha_abs ∈ [0,1]`，但真实 `alpha_abs = κ·α_norm·h_norm`（q36 的 `h_norm≈1.11`，量级可 >1），且 CX-O 不掌握 `h_norm`/κ，**无法**给出真实值。本草案：映射层**不填** `alpha_abs`（保持可选字段缺省），真实值只由编译器产出并进执行制品。若 T2a 要求填写，需先定义其为「α_norm 提示」并改名，否则同名两义。

---

## 10. 未闭合项（需人类/T2a 裁决）

| # | 问题 | 候选方案 | 阻塞下游 |
|---|---|---|---|
| A | 映射矩阵版本如何进 execution hash？`sources` 只有 `mapping_ga_sha256`，无独立 `mapping_matrix_sha256` | ①（推荐）矩阵作为 `mapping_ga.json` 的 `affect_rules` 键，仍算进 `mapping_ga_sha256`，不动 schema/golden；② 新增 `sources.mapping_matrix_sha256`（改 `canonicalization.md` + 重出 golden，属契约变更） | T7 编译链 |
| B | `unavailable` 的结构化载体 | `directionSelection.additionalProperties=false`，无法加字段；首版只能拼进 `intent.reason`（≤2000 字符）。是否需要 T2a 增补结构化 `unavailable[]`？ | CX-O 展示与 AC-7 可解释性 |
| C | 三轴 `p_valence` 投影（`1−arousal`、`certainty`）与 `gain_scale=0.30 / p_ref_valence=1/3` 是否适用？ | 复用 `mapping_GA` 默认值（本草案）vs 按轴分别标定 | 系数语义 |
| D | 先验权重（§3.2 全部阈值/权重）是否需人类逐条确认？ | **已裁决（2026-12-12）**：**按当前默认执行、标注可覆盖**——不阻塞实现、不逐条等确认；覆盖方式 = 配置覆盖 + `matrix_version` 升版（见 §9-R1 ④）。人类若事后否决某条先验，按配置覆盖处理，不改本文件结论 | ✅ 解除（不再阻塞 AC-7 三条先验） |
| E | 是否允许人工偏置（人工指定方向/权重覆盖自动映射）？ | 允许（需带 `confirmed_by_human` 与审计）vs 禁止 | T13a UI |
| F | 变化率是否对称？按 `intent_max_delta_per_min` 字面对称会**限制强度下降**（安全方向） | 对称（忠于配置名）vs 只限上升 | AC-3 边界 |
| G | 层集（8 个 QSA 层）是否冻结 | 冻结 vs 等 T9 结论 | A10 全量重出 |

---

## 11. 向量文件

`contracts/design/t4_mapping_vectors.json`：**22 个**确定性向量，分 4 类。

| 类 | 向量 | 覆盖 |
|---|---|---|
| mapping（13） | V01–V13 | 高正/高负/中性、需要缺失（fatigue/safety blocked）、方向未登记/未标定/不在 allowlist、正反冲突（平分与分胜负）、总增益、变化率、过期、needs-only |
| canonical（2） | V14–V15 | 复算 q36 单流与 q4 四流 golden hash（与 `canonicalization.md` §6 逐字一致） |
| attestation（6） | V16–V21 | 篡改 α/层/g/`write_weight`、四流 `write_weight` 长度、A10 coverage 包络 |
| capability（1） | V22 | Qwen4 → `unsupported_model_for_affect` |

约定：映射类向量的 `weight` 只给 6 位小数并声明 `weight_tolerance=1e-6`（因输出按 binary32 取值）；所有 64 hex 均为实测值，禁止手写或推断。13 个映射向量已按本文件 §4 算法脚本复算核对（13/13 一致），但**尚无实现代码与 pytest 用例**（属 T4 实现阶段）。

---

## 裁决同步记录（2026-12-12）

> 依据人类 2026-12-12 裁决（判定头双轨并行对照 / 视觉先校准 / `mode` 与 `enabled`+`auto_start` 求交 fail-closed）做的同步。仅改写"未决项 / 假设 / 依赖"表述，**未改**任何向量、哈希实测值、schema、夹具与源码。

| # | 同步点 | 落点 | 旧表述 → 现行口径 |
|---|---|---|---|
| S1 | 映射先验不再等人类逐条确认 | §10-D、§9-R1 ④ | 「需人类逐条确认，草案默认 vs 人类给定」→「**按当前默认执行、标注可覆盖**（配置覆盖 + `matrix_version` 升版）」 |
| S2 | 引用判定头双轨 | §8.1、§0(2) | 无 →「在线 `choice-token` / 离线 HF Pointer/Score；T4 不参与选型、不消费轨别；语义有效性由 `t6` §14 对照事后证伪」 |
| S3 | 视觉校准引用 T10a | §8.1 | 视觉在 T4 中无显式口径 →「未校准 = 不融合、不参与图像判定（`t10a` §5.1 G1–G8）；视觉不写 `valence/arousal`，故不改变映射输入」 |
| S4 | 模式闸门求交 | §8.1 | `gate.mode ∈ {off,observe,shadow,enabled}` 直取配置 → 必须取**求交后** `effective_mode`，缺键 fail-closed |
| S5 | 交接状态同步 | §0(2) | 「§11 的 6 项待裁决全部开放」（节号亦误）→「§10 中 D 已闭合，A/B/C/E/F/G 开放」 |

**本文件仍冲突/未决**（同步后保留）：

| 项 | 冲突或缺口 | 性质 |
|---|---|---|
| §10-A | 矩阵版本未独立进 hash（`mapping_ga_sha256` 承载）—— 与「可覆盖」组合时，"覆盖了哪一版矩阵"只能靠该聚合 sha 反查 | 未决，阻塞 T7 编译链口径 |
| §10-B | `unavailable` 无结构化载体，`intent.reason` 是唯一出口 | 未决（需 T2a） |
| §10-C | 三轴 `p_valence` 投影与 `gain_scale=0.30` 是否适用 | 未决（系数语义，裁决未覆盖） |
| §10-E/F/G | 人工偏置、变化率对称性、层集冻结 | 未决（裁决未覆盖） |
| 双轨头 × R3 | 离线轨用 BF16、在线轨用 Q4 GGUF：§9-R3 的"跨档不得互相引用"约束同样适用于两轨对照结论 | **新增张力**：两轨 Δp 数值只能在同档内解释，跨档差异不得归因为判定头差异 |
