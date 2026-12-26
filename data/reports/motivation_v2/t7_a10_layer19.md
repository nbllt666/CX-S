# T7-c A10 范数上界复算（engine layer 19 / 首版 3 词）

- 生成时间：2026-12-19T07:26:21+0800
- 层：engine layer 19（QSA 组）
- 标定：p_bar=-0.003457486345529799、sigma=0.38546874548265453、h_norm=3.1591680396275943
- 残差 dump：`C:\CX-S\data\generated\calib_dump_qwen36`（124 条 probe）
- 判据：`cx_steer.a10.check`，ε_GDN=0.05、ε_QSA=0.07

**总结论：PASS**（9 组全部 PASS 才为 PASS；全局最大 ratio_final=0.02930）

| 词 | slot | c | alpha_abs | verdict | max_ratio_final | max_ratio_layer | row_count |
|---|---|---|---|---|---|---|---|
| jealous | 71 | 0.1 | 0.315917 | PASS | 0.01048 | 19 | 124 |
| jealous | 71 | 0.2 | 0.631834 | PASS | 0.02028 | 19 | 124 |
| jealous | 71 | 0.3 | 0.94775 | PASS | 0.02895 | 19 | 124 |
| afraid | 85 | 0.1 | 0.315917 | PASS | 0.01045 | 19 | 124 |
| afraid | 85 | 0.2 | 0.631834 | PASS | 0.02017 | 19 | 124 |
| afraid | 85 | 0.3 | 0.94775 | PASS | 0.02885 | 19 | 124 |
| nostalgic | 45 | 0.1 | 0.315917 | PASS | 0.01053 | 19 | 124 |
| nostalgic | 45 | 0.2 | 0.631834 | PASS | 0.02047 | 19 | 124 |
| nostalgic | 45 | 0.3 | 0.94775 | PASS | 0.02930 | 19 | 124 |

> 口径说明：`check` 按不含 δ 项的保守口径计算 `λ = min(1, ε‖H‖_F/‖Y‖_F)`；A10 只验证范数上界，不等价于行为层注入效果。
