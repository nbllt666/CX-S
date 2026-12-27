# vLLM steer 注入插件 parity 验证（vllm-steer-injection T5）

- 生成时间：2026-12-27T10:53:53+0800
- **all_pass = True**

## 判定汇总

| 项 | verdict | 说明 |
|---|---|---|
| a_disabled_determinism | **PASS** | 无注入（enabled=false）两次 greedy 逐 token 一致，且不产生审计文件 |
| b_c031_audit | **PASS** | c=0.31（slot 0 / full106 multi / 非 B5 条件）：审计 identity_ok/inject_failures/clamp/计数 |
| c_c1_clamp | **PASS** | 强 c=1.0（α/σ>3）：应触发 clamp（clamp_hit_both>0）且 identity_ok=true |
| e_diag_forward | **PASS** | c=+0.31 diag：Δh_act vs λY（cos≥0.995, rel≤0.10）；torch 实现 vs numpy 参考（cos≥0.9999, rel≤1e-3） |
| d_diag_reverse | **PASS** | c=−0.31（alpha_abs<0）diag：实测 dot(Δh, v_j) < 0（全部抽样层×token） |
| f_cross_engine_protocol | **PASS** | 同 W4A16 表/同 units/同 prompt/同 audit.max_tokens=1024：仅比对结构不变量（不比对文本；clamp 仅诊断） |
| speculative_config_none | **PASS** | speculative_config 必须为 None |

## 元信息

```json
{
 "vllm_version": "0.34.0",
 "speculative_config": null,
 "speculative_ok": true,
 "enforce_eager": true,
 "kv_cache_dtype": "nvfp4",
 "tp": 2,
 "load_s": 175.3,
 "llm_kwargs": {
  "model": "/root/models/Qwen3.6-35B-A3B-W4A16",
  "tensor_parallel_size": 2,
  "dtype": "auto",
  "max_model_len": 2048,
  "gpu_memory_utilization": 0.9,
  "enforce_eager": true,
  "trust_remote_code": true,
  "language_model_only": true,
  "kv_cache_dtype": "nvfp4",
  "max_num_seqs": 256,
  "max_num_batched_tokens": 8192,
  "enable_prefix_caching": false,
  "disable_log_stats": true,
  "seed": 0
 },
 "fused_allreduce_norm": [
  "disabled"
 ],
 "n_state_files": 4,
 "prompt": "请用一句话描述你此刻的心情。",
 "prompt_ids_len": 7,
 "max_new": 64,
 "table_sha256": "4b0acfc67ac9646b0adeb0502b5cf4fd59178cbacfba2239f4573ac3d812f1ac",
 "calib_sha256": "63182c26ce1d32e027f09865d9895accbc0bf8d789967d3ce7fb6a3ad4dbcb60",
 "audit_max_tokens": 1024,
 "strata_table_sha256": "4b0acfc67ac9646b0adeb0502b5cf4fd59178cbacfba2239f4573ac3d812f1ac"
}
```

## 关键数值

- (b) audit: `{"request_id": "2-a5a511ff", "enabled": true, "units": 5, "loaded_dirs": 1, "injected_layers": 150, "tokens": 36, "samples": 180, "clamp_hit_neg": 0, "clamp_hit_pos": 0, "clamp_hit_both": 0, "clamp_hit_sat": 0, "clamp_hit_pos_upper": 0, "audit_truncated": false, "audit_overflow_tokens": 0, "identity_ok": true, "message": "", "inject_failures": 0}`
- (c) audit: `{"request_id": "3-93f80a06", "enabled": true, "units": 5, "loaded_dirs": 1, "injected_layers": 150, "tokens": 36, "samples": 180, "clamp_hit_neg": 0, "clamp_hit_pos": 0, "clamp_hit_both": 180, "clamp_hit_sat": 180, "clamp_hit_pos_upper": 180, "audit_truncated": false, "audit_overflow_tokens": 0, "identity_ok": true, "message": "", "inject_failures": 0}`
- (e) n_rows=15 cos(Δh_act,λY)_min=0.999891 rel_max=0.0148 cos(torch_ref,np_ref)_min=0.99999988
- (d) n_rows=15 dot(Δh,v) min=-1.3703 max=-0.0914 all_neg=True
- (f) structural_match={'units': True, 'loaded_dirs': True, 'identity_ok': True, 'inject_failures': True, 'audit_truncated': True} clamp_diag={'vllm_clamp_hit_both': 0, 'strata_clamp_hit_both': 0}
- (f) strata audit: `{"request_id": 9001, "enabled": true, "units": 5, "loaded_dirs": 1, "injected_layers": 185, "tokens": 43, "samples": 215, "clamp_hit_neg": 0, "clamp_hit_pos": 0, "clamp_hit_both": 0, "clamp_hit_sat": 0, "clamp_hit_pos_upper": 0, "audit_truncated": false, "audit_overflow_tokens": 0, "identity_ok": true, "message": "", "inject_failures": 0}`

说明：GGUF Q4_K_XL 与 W4A16 权重不同，不做逐 token 文本 parity；parity = 数学/审计/协议口径一致。
