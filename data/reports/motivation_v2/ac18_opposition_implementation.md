# AC-18 对立抑制、零值与负值（Qwen3.6 在线路径）实现报告

- 日期：2026-12-19
- 范围：`cx_steer/`、`cx_serve/`、`tests/`（不修改 `public/`、`vendor/`、`configs/`、`data/generated/` 既有产物、锚点文件 `tasks/checklist/note/spec`）
- 依据（只读）：`AGENTS.md`、`.trae/specs/expand-emotion-directions-171/spec.md`（AC-18 / AC-11）、`qwen4_injection_protocol.md` §1.5、`data/generated/emotion171/opposition_pairs.json`、`cx_steer/{affect,a10,ids,compiler,types}.py`、`cx_serve/{affect,affect_decision}.py`、`public/schema/*.json`、`public/interface_stub/*.pyi`
- 证据性质：本报告为 subagent 产出；**当前 subagent 上下文无法拉起 GN-004，请主线程对本产出执行 GN-004 审查或人工替代审查**。

---

## 一、工程过程

1. 读取 `AGENTS.md`、AC-18 / AC-11 spec 条款、Qwen4 协议 §1.5（单卡线 `v_eff`、零向量、负 c；Qwen4 δ 限幅本轮不实现）。
2. 读取 `opposition_pairs.json`（17 对、`lambda_default=0.3`、`zero_guard.min_norm=1e-6`、`code=direction_degenerate`）。
3. 定位现有向量/编译/预检路径：
   - 现有 `cx_steer/affect.py::compile_candidate` 只携带 `vector_table_sha256`，无向量级 v_eff 计算；
   - 预检 `cx_serve/affect.py::PrecheckService` 委托 `compiler` 调用 `compile_candidate`，`INTERNAL_REASONS` 无 `direction_degenerate`；
   - A10 `cx_steer/a10.py::delta_h/check` 直接读方向表，无对立抑制入口；
   - 旋钮 `cx_serve/affect_decision.py` 已有负 knob 拒绝、c=0 短路。
4. 新增 `cx_steer/opposition.py`（纯函数共享语义）：配置归一化/装载、`effective_vector`（`normalize(v_pos − Σλ·v_opp)` + 零向量守卫）、`vector_sha256`、`apply_opposition_table`（A10/引擎方向表同一口径）。
5. 以**显式可选参数/字段**接入，默认关闭，保证旧行为/旧回归向量逐字节不变：
   - `SteeringContext` 增加 `direction_vectors` / `opposition`（默认 `None`）；
   - `compile_candidate` 在启用时以 v_eff 的 sha 写入 `directions[].vector_table_sha256`，并写入 `payload["opposition"]` 审计；
   - `a10.check` 增加可选 `opposition` / `slot_by_dir`（CLI 对应 `--opposition-pairs` / `--pairs-json`），启用时把方向表先变为 v_eff 表再复算；
   - `cx_serve/affect.py::INTERNAL_REASONS` 登记 `direction_degenerate`；
   - 负 c 拒绝：复用既有内部词 `knob_out_of_range`（旋钮已有；补 `compile_candidate` 的 `weight<0` 与 `select_directions` 的规则 `weight<0`）。
6. 新增 `tests/test_affect_ac18_boundaries.py`（15 用例）覆盖全部边界，并运行定向回归与 `check_public_contracts.py`。

---

## 二、改动文件清单（绝对路径 + 行号）

| 文件 | 改动 | 行号 |
|---|---|---|
| `C:\CX-S\cx_steer\opposition.py`（新增） | 对立配置归一化/装载、`effective_vector`、`vector_sha256`、`apply_opposition_table`、`direction_degenerate` 错误构造 | 1–423（关键：`normalize_opposition_config` L51、`load_opposition_config` L146、`effective_vector` L166、`vector_sha256` L277、`apply_opposition_table` L294） |
| `C:\CX-S\cx_steer\affect.py` | 导入 opposition；`SteeringContext` 新增 `direction_vectors`/`opposition`；`select_directions` 拒绝负规则权重；`compile_candidate` 负 c 拒绝 + v_eff 计算 + A10/审计 sha 绑定 + `payload["opposition"]` | 导入 L27；字段 L352–355；负规则权重 L516–524；编译块 L668–716；directions sha L759；opposition 审计 L764–770 |
| `C:\CX-S\cx_steer\a10.py` | `delta_h` 不变（仍吃 slot→向量表）；`check` 新增可选 `opposition`/`slot_by_dir`，启用时按 v_eff 表复算并在报告写 `opposition`；CLI 新增两个可选开关 | 导入 L38–41；`check` 参数 L96–97；表转换 L107–130；报告字段 L198–199；CLI 参数 L216–225、入口 L232–252 |
| `C:\CX-S\cx_serve\affect.py` | `INTERNAL_REASONS` 增加 `"direction_degenerate"`（不改 public 冻结 38 码） | L186 |
| `C:\CX-S\tests\test_affect_ac18_boundaries.py`（新增） | AC-18 五类边界 15 用例 | 1–632（用例 L281–632） |

**未改动**：`public/`、`vendor/`、`configs/`、`data/generated/` 既有产物、`tasks/checklist/note/spec`、`README`、`current-note.md`。

---

## 三、AC-18 判据逐条对照

| AC-18 判据 | 实现/证据 | 状态 |
|---|---|---|
| `v_eff = normalize(v_pos − λ·v_opp)`，λ 默认来自 `opposition_pairs.json`（0.3） | `cx_steer/opposition.py::effective_vector` + `load_opposition_config`；`tests/test_affect_ac18_boundaries.py::test_effective_vector_is_unit_and_cosine_below_one`（cos = 1/√(1+0.3²) < 1） | 已闭合（Qwen3.6 单卡线） |
| 对立抑制后 `cos(v_eff, v_pos) < 1` | 同上；同文件 `test_compile_candidate_binds_v_eff_to_a10_sha_and_hash` 断言制品审计 `cosine_vs_pos < 1` | 已闭合 |
| A10 按 v_eff 绑定，不按 v_pos 绑定 | ① `compile_candidate` 把 `directions[].vector_table_sha256` 改为 `vector_sha256(v_eff)`，执行制品 hash 随 v_eff 变；② A10 `a10.check(opposition=...)` 先把表转换为 v_eff 表再 `delta_h`；③ 用例 `test_compile_candidate_binds_v_eff_to_a10_sha_and_hash`（v_eff attestation 通过、v_pos attestation 失败、篡改回 v_pos sha 失败）、`test_a10_delta_h_uses_v_eff_vectors`、`test_a10_check_applies_opposition_table` | 已闭合 |
| λ=0 或无配置保持原向量；默认不破坏旧行为 | `effective_vector` 在 `config is None` / `enabled=false` / λ=0 时 `changed=false` 返回原向量；`compile_candidate` 在未变更时不改 `vector_table_sha256`、不加 `payload["opposition"]`（hash 逐字节一致）；用例 `test_lambda_zero_keeps_original_vector_and_payload`、`test_disabled_opposition_config_is_identity` | 已闭合 |
| 零向量 `‖v‖₂ < 1e-6` 拒绝并记 `direction_degenerate` | `effective_vector` 对原向量与 v_eff 均做阈值检查并抛 `ContractError(code="direction_degenerate", status=422)`；`cx_serve/affect.py::INTERNAL_REASONS` 登记；预检路径错误信封 `422 motivation_event_invalid` + `details.code=direction_degenerate`；用例 `test_zero_vector_is_rejected_even_without_opposition`、`test_effective_vector_degenerate_after_suppression`、`test_compile_candidate_rejects_zero_vector`、`test_precheck_rejects_zero_vector_and_records_reason` | 已闭合（内部原因，不改 public 38 码） |
| 负 c 被拒（旋钮/直连系数/编译/映射） | 旋钮既有 `knob_out_of_range`（`resolve_knob(-0.1)`、预检 `knob=-0.1`、`coefficient(-0.1)`）；新增 `compile_candidate` 的 `direction.weight < 0` 与 `select_directions` 的规则 `weight < 0` 均抛 `ContractError(status=422, code="knob_out_of_range")`（复用既有内部词）；用例 `test_negative_knob_is_rejected_by_resolve_and_precheck`、`test_compile_path_rejects_negative_c`、`test_mapping_rule_rejects_negative_weight` | 已闭合 |
| `c=0` 显式短路不注入 | 既有短路逻辑未改：`resolve_knob(0)` → `inject=false`；`decide(knob=0)` → `inject=false`；预检 `knob=0` → 零候选零绑定；用例 `test_c_zero_short_circuits_without_injection` | 已闭合 |
| 审计字段可查 | 启用抑制时 `payload["opposition"]` 记录 `version/lambda_default/source/directions[]`（`dir_id/opp_ids/lambda_total/norm_pos/norm_raw/cosine_vs_pos/v_eff_sha256`），随执行制品进 hash；`a10` 报告在 `opposition` 下记录逐 slot/layer 审计；预检错误 `details.code=direction_degenerate` | 已闭合 |
| Qwen4 δ 限幅 / `w_s ∈ [0.2,1.8]` | **未实现**（AC-11 明确本轮不实现；仅协议文档 `qwen4_injection_protocol.md` §1.5 记录） | 未闭合（Qwen4 线，本轮范围外） |

**取舍说明（默认关闭）**：若默认启用对立抑制，现有 `SteeringContext` 调用无 `direction_vectors`，且旧回归向量/哈希会被 v_eff 改变；因此采用显式 `SteeringContext.direction_vectors` + `SteeringContext.opposition`（以及 `a10.check(opposition=..., slot_by_dir=...)`）入口，默认 `None` 保持旧行为逐字节不变，仅在显式配置且 λ>0 时生效。

---

## 四、测试命令与读数

执行环境：Windows Git Bash，Python 3.13.9，pytest 8.4.2；均设 `CX_STEER_SKIP_BUILD=1`。

| 命令 | 读数 |
|---|---|
| `CX_STEER_SKIP_BUILD=1 python -m pytest -q tests/test_affect_ac18_boundaries.py` | **15 passed in 1.06s** |
| `CX_STEER_SKIP_BUILD=1 python -m pytest -q tests/test_affect_ac18_boundaries.py tests/test_affect_knob.py tests/test_emotion171_registry.py tests/test_emotion171_schemas.py` | **72 passed in 5.60s** |
| `CX_STEER_SKIP_BUILD=1 python -m pytest -q tests/test_compiler.py tests/test_ids.py` | **50 passed in 0.42s** |
| `CX_STEER_SKIP_BUILD=1 CX_STEER_SKIP_E2E=1 python -m pytest -q tests/test_steer_slots_256.py` | **12 passed, 3 skipped in 27.64s**（skipped：build 被 `CX_STEER_SKIP_BUILD=1` 跳过、真实引擎 e2e 被 `CX_STEER_SKIP_E2E=1` 跳过） |
| `CX_STEER_SKIP_BUILD=1 python -m pytest -q tests/test_cx_steer_affect.py` | **33 passed in 0.50s** |
| `CX_STEER_SKIP_BUILD=1 CX_STEER_SKIP_E2E=1 python -m pytest -q tests/test_cx_serve_affect.py tests/test_cx_serve_affect_stub_knob.py tests/test_affect_decision.py tests/test_cx_serve_affect_routes.py` | **85 passed in 2.95s** |
| `CX_STEER_SKIP_BUILD=1 CX_STEER_SKIP_E2E=1 python -m pytest -q tests/test_serve_admin.py tests/test_tools.py tests/test_doc_invariants.py` | **61 passed in 6.74s** |
| `python tools/check_public_contracts.py` | **结论：PASS**（schema / 真实产物 / stub / 配置默认值 / 基线一致 24 个文件） |

说明：`tests/test_steer_slots_256.py` 在未设 `CX_STEER_SKIP_E2E=1` 时会探测 WSL/GPU 并长时间等待（本环境无 WSL/GPU 响应，与本次代码改动无关）；设置 `CX_STEER_SKIP_E2E=1` 后 12 passed、3 skipped，其中静态/cx_steer 部分全绿。

---

## 五、未闭合项 / Unblock Condition

1. **Qwen4 线 `δ` 限幅与 `w_s ∈ [0.2,1.8]`**：按 AC-11 本轮不实现，保持「Qwen4 口径仍仅文档/延后」。
   - Unblock Condition：Qwen4 W4A16 FP16 权重与标定口径就绪，按 `qwen4_injection_protocol.md` §7.2 前置条件另立实现任务并修订 AC-18 的 Qwen4 分支。
2. **A10 全链路真机复算**：已实现/验证 `a10.check` 对 v_eff 表的复算（合成 dump/calib 用例）与执行制品 hash 绑定；未在真实 q36 GPU dump + 106 方向表上重跑（本轮范围与资源限制）。
   - Unblock Condition：在具备真实 `data/generated/calib_dump_qwen36` 与 GPU 的机器上，配置 `opposition` + `slot_by_dir` 运行 `python -m cx_steer.a10 --opposition-pairs data/generated/emotion171/opposition_pairs.json --pairs-json <pairs.json>` 并留报告。
3. **预检/服务装配的“默认配置启用”**：当前 `PrecheckService` 不自带 `opposition` 配置加载（由外部 compiler 持有的 `SteeringContext` 显式启用），避免改动 public 存根 `PrecheckService.prepare` 签名。若需在生产服务装配中默认启用，需要配置面与契约变更流程（s0601）另行评审。
   - Unblock Condition：人类确认默认 λ 策略与配置键后，在 `build_services`/`service.yaml` 增加显式开关并补对应测试（不改 `prepare` 签名）。

---

## 六、三段交接

### (1) 工程过程
读取锚点与契约 → 定位缺口 → 新增 `cx_steer/opposition.py` → 接入 `cx_steer/affect.py`（SteeringContext/compile_candidate/select_directions）→ 接入 `cx_steer/a10.py`（可选 opposition 复算）→ 登记 `cx_serve/affect.py::INTERNAL_REASONS` → 新增 15 个 AC-18 用例 → 运行定向 pytest 与 `check_public_contracts.py` 全部通过。

### (2) 交接状态
- AC-18 Qwen3.6 在线路径可实现的边界（对立抑制 v_eff/A10 绑定、λ=0 恒等、零向量 `direction_degenerate`、负 c 拒绝、c=0 不注入）：**已闭合**（测试证据见上）。
- Qwen4 δ 限幅 / `w_s ∈ [0.2,1.8]`：**未闭合（阻塞，本轮范围外，仅文档）**。
- `public/`、`vendor/`、`configs/`、`data/generated/` 既有产物、任务指定锚点文件：**未修改**（已核对）。
- GN-004 审查：**当前不可判定**（subagent 上下文无法拉起，已请求主线程代为执行或人工替代审查）。

### (3) 最终结果
- 产出物：新增 `cx_steer/opposition.py`、`tests/test_affect_ac18_boundaries.py`、本报告；改动 `cx_steer/affect.py`、`cx_steer/a10.py`、`cx_serve/affect.py`。
- 验证结论：定向测试 15 + 72 + 50 + 33 + 85 + 61 通过，`test_steer_slots_256.py`（跳过构建/真机 e2e）12 passed/3 skipped；`tools/check_public_contracts.py` PASS。
- 未闭合项：Qwen4 δ/w_s（延后）、A10 真机重跑（环境前提）、生产默认启用配置面（需契约/人类裁决）。
