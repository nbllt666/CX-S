# Tasks

- [x] Task 1: 搭建工程骨架与共享契约（前置，所有并行任务依赖）
  - [x] SubTask 1.1: `pyproject.toml`、`cx_steer/__init__.py`、`tests/conftest.py`、`.gitignore`
  - [x] SubTask 1.2: `cx_steer/errors.py`（`CompatMismatch` / `ContractError` / `FailFast`）
  - [x] SubTask 1.3: `cx_steer/types.py`（`ModelProfile`、`InjectUnit`、`SteeringSpec`、`CalibData`、`Preset`、`ReplayRow` 等 dataclass 与枚举，流数/层组参数化）
  - [x] SubTask 1.4: `cx_steer/canonical.py`（规范化 JSON 序列化、f32 tensor 规范化字节、sha256 工具）

- [x] Task 2: 模型档案、compat 与 τ 标定（可并行）
  - [x] SubTask 2.1: `cx_steer/profiles.py` 内置 `qwen3.6-35b-a3b`、`qwen4-35b-a3b`（源自 HF config.json）与 `qwen3.8-flash-next` legacy 档案，含扫描集 / 默认层范围 / 预算字段
  - [x] SubTask 2.2: `cx_steer/compat.py` 生成/校验 `compat.json`，实现 `dir_registry_sha256`、`mapping_GA_sha256`、`tau_calib_meta_sha256`、`assistant_axis_sha256`（47→39 张量 + τ + meta）、`omega_tilde_layer_sha256`、自哈希
  - [x] SubTask 2.3: `cx_steer/calib.py` 实现 `tau_g = max(0, p99(Q_g))`、`tau_calib_meta`（分桶 / g_a 三档覆盖 / 样本量 / 分位数 / triggerable）、`tau_layer` 填充
  - [x] SubTask 2.4: 测试 `tests/test_profiles.py`、`tests/test_compat.py`、`tests/test_calib.py`（含 τ=0 行为断言）

- [x] Task 3: IdRegistry、SteerCompiler 与标量核参考（可并行）
  - [x] SubTask 3.1: `cx_steer/ids.py`（pairs.json 解析、dir_slot/unit_index、`dir_registry_sha256` 输入、k_add 忽略告警）
  - [x] SubTask 3.2: `cx_steer/scalar.py`（`clamp_step` / `compose_step` float32 位级镜像）
  - [x] SubTask 3.3: `cx_steer/compiler.py`（Step 0–6：group_resolved、κ 收缩、clamp 边界决策表、write_weight[n_streams]、omega_tilde_layer、tau_layer、NaN 哨兵、A1–A4、审计字典）
  - [x] SubTask 3.4: 测试 `tests/test_ids.py`、`tests/test_scalar.py`、`tests/test_compiler.py`

- [x] Task 4: Step 8 堆叠矩阵运算与审计（可并行）
  - [x] SubTask 4.1: `cx_steer/step8.py`（numpy 参考：s/δ/Y/λ、A10 校验、eps 归约模拟与两卡合并）
  - [x] SubTask 4.2: `cx_steer/audit.py`（`audit_logs.jsonl` 行组装、`clamp_side` 派生、d_neg/d_pos、`clamp_hit_*` 恒等式、`replay_ref`）
  - [x] SubTask 4.3: 测试 `tests/test_step8.py`、`tests/test_audit.py`

- [x] Task 5: probe 契约与离线标量回放器（可并行）
  - [x] SubTask 5.1: `cx_steer/probe.py`（probe_set / probe_activations schema 与校验）
  - [x] SubTask 5.2: `cx_steer/replay.py`（CLI `steer_replay`：两轮边界重算、17 字段落盘、fail-fast 集）
  - [x] SubTask 5.3: A9b 统计（exact/tie-corrected 双边 KS、`replay_p_pre_abs_dev`、insufficient 互补）
  - [x] SubTask 5.4: 测试 `tests/test_probe.py`、`tests/test_replay.py`

- [x] Task 6: 适配层、HTTP 契约、会话状态机与预设（可并行）
  - [x] SubTask 6.1: `cx_steer/presets.py`（preset k_add/epsilon、`mapping_GA.json` 确定性映射 + 哈希）
  - [x] SubTask 6.2: `cx_steer/adapter.py`（steer 解析、400 规则、layer_group 覆写、steer_ack、debug override）
  - [x] SubTask 6.3: `cx_steer/session.py`（COLD/READY/STEERED/POST_WRITE/DEGRADED、state_epoch、preset 切换 ramp）
  - [x] SubTask 6.4: `cx_steer/api.py`（FastAPI：mock chat/completions、/v1/debug/steer 条件注册、healthz）
  - [x] SubTask 6.5: 测试 `tests/test_adapter.py`、`tests/test_session.py`、`tests/test_api.py`

- [x] Task 7: C++/CUDA 契约实现（可并行；本机无宿主编译器，交付源码 + 脚本 + 跳过测试）
  - [x] SubTask 7.1: `include/cx_steer/steer_types.hpp`（InjectUnit/SteeringSpec/SteerTable，`MAX_STREAMS` 模板参数）
  - [x] SubTask 7.2: `include/cx_steer/scalar_step.hpp`（clamp_step/compose_step，纯 IEEE，禁 libm）
  - [x] SubTask 7.3: `cuda/steer_apply.cu`（Step 1–9 kernel：逐 unit 投影、堆叠矩阵、block 归约、atomicMin/atomicAdd、审计缓冲 8B）
  - [x] SubTask 7.4: `cuda/steer_scalar_cuda_test.cu`（A19 host/device 五输出逐 bit 对拍 + ±INF/g=1 边界）
  - [x] SubTask 7.5: `tools/build_cuda.ps1` + `tests/test_cuda_contract.py`（编译缺失时 skip，静态检查编译前提禁令）

- [x] Task 8: 工具与演示数据（依赖 Task 2/3）
  - [x] SubTask 8.1: `tools/fetch_model_meta.py`（HF config → profile 快照，记录来源与 sha256）
  - [x] SubTask 8.2: `tools/make_demo_data.py`（生成 pairs/calib/mapping/axes/probe 一套演示产物）

- [x] Task 9: 端到端集成（依赖 Task 2–8）
  - [x] SubTask 9.1: `tests/test_e2e_pipeline.py`（profile→compat→calib→compiler→step8→audit→replay 全链路）
  - [x] SubTask 9.2: `tests/test_http_e2e.py`（FastAPI TestClient：成功/400/404/debug/降级）
  - [x] SubTask 9.3: `tests/test_doc_invariants.py`（D1–D8 与文档关键不变量固化：无硬编码 48/2560、τ=0 行为、A10、17 字段、恒等式）

- [x] Task 10: 全量测试与收尾（依赖全部）
  - [x] SubTask 10.1: `python -m pytest -q` 全绿，CUDA 测试按环境 skip
  - [x] SubTask 10.2: 冒烟运行 `python -m cx_steer.replay --help` 与演示数据回放
  - [x] SubTask 10.3: 对照 checklist.md 逐项核验并勾选

# Task Dependencies

- Task 2 / 3 / 4 / 5 / 6 / 7 / 8 依赖 Task 1
- Task 4 依赖 Task 2（profile）与 Task 3（scalar）
- Task 5 依赖 Task 3（scalar）
- Task 6 依赖 Task 2、Task 3
- Task 8 依赖 Task 2
- Task 9 依赖 Task 2–8
- Task 10 依赖 Task 9
- Task 2 / 3 / 4 / 5 / 6 / 7 之间文件不相交，可并行
