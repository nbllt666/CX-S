# Checklist

- [x] 根目录存在 `独立推理服务_Strata双引擎_工程实现文档_v4.0.md`（内容取自 `docs/` 原 v4.0，再按 5.1 修订 §10/P3，
      并在 GN-004 复审后校正 §4.3 方向表路径与附录 A 布局；现行 sha256 `AA0785BD…`，1 份、无副本），`docs/` 下 v4.0 已删除
- [x] 根目录 v3.18 副本已删除，`docs/legacy/` 存档仍在且哈希不变（`93CDD05C…`）
- [x] 全仓无 `docs/独立推理服务` 旧引用（README / acceptance / specs / documents / engine_patch / tests / vendor 注释全部指向根目录；
      `engine_patch/engine_vendor.diff` 在 18:0x 由 vendor HEAD 重新生成，`grep -c '^+.*docs/独立推理服务' = 0`）
- [x] `bash scripts/wsl_build.sh qwen36 24` 成功；`--help` 含 `--probe-file` 与 `--dump-residuals-dir`；二进制 mtime 晚于 `q36_engine.cu`
      （17:30 重建：`10ffdc08…`；重建后重跑同 prompt，logits 仍与 pristine `186f7525…` 字节相同）
- [x] `python -m pytest -q`：**511 passed / 2 skipped / 0 failed**（耗时 729 s；2 个 skip = `CX_STEER_SKIP_BUILD=1` 跳过的"测试内引擎构建"，
      该构建已在 17:30 单独执行成功）；另单独跑 `tests/test_calibrate_from_residuals.py` 6 passed、`tests/test_engine_patch.py` 18 passed
- [x] probe 集来自 HF 公开数据集，`probe_manifest.json` 记录数据集名/revision/条数/sha256
      （124 条 / 8,188 token；`MiniMaxAI/role-play-bench@3c1be2a5`、`shibing624/roleplay-zh-sharegpt-gpt4-data@9c8bd488`、`tatsu-lab/alpaca@dce01c9b`）
- [x] probe 产物形状正确：`.bin` 字节数 = `num_layers × tokens × hidden × 4`（`load_dumps()` 断言）；`.json` 含 `magic=cx-residual-dump` 与 ids
- [x] `tools/calibrate_from_residuals.py` 单测：合成残差恢复已知方向（cos ≥ 0.999）、τ 随样本散布单调、注册表哈希可复现（6 passed）
- [x] `data/generated/calib_qwen36/` 被服务加载成功：`applied=true`、`degraded=false`、引擎 `inject_failures=0`
- [x] 真实方向 vs 占位方向的 logits KL 对照落盘，差异可解释（含 top-1 是否翻转）
      （`steer_logits_diff_real.json`：decode KL ≤ 3.29e-6、top-1 0/8；占位旧值 ≤ 5.23e-5）
- [x] A7：改造 / 未改造引擎同 prompt logits 逐 bit 一致，报告在 `data/reports/gate_identity_bitwise.json`
- [x] A10：`data/reports/a10_norm_check.json` 给出 `‖ΔH_final‖_F / ‖H‖_F` 实测值与 ε 对比（GDN 0.05 / QSA 0.07）
      （124 行全 PASS；首轮 α=0.053 时 max 0.0081，增强轮 α=0.221 时 max 0.00935）
- [x] vLLM：`/v1/models` 与一次 chat 成功并落证据（dummy 权重，`vllm_gate.json` + `vllm_serve.log`），回退结论为 strata
- [x] v4.0 §10 与 P3 行已改，命令与实际一致（`--probe-file` / `--dump-residuals-dir` / 标定工具）
- [x] 旧 spec 头部标注被取代；change doc 第四章有实际结果、第五章有三段式交接；根目录 `current-note.md` 七字段交接已建
      （change doc 状态 "已关闭"：GN-004 两轮审查通过——首轮阻断、修复后第二轮警示放行无 SOFT_BLOCK）
- [x] `data/reports/acceptance_v4.0.md` 的 A7 / A10 / A12 / 真实标定四行已更新（新增 §1b）
