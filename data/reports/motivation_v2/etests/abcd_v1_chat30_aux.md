# ABCD chat30 辅助测试结果（abcd_v1，auxiliary_only）

- 30 条原 prompt 的 chat 模板版（enable_thinking=False）；baseline 1×，注入 1×；judge 同 rubric（chat 模板，max_new=96）；耗时 1407.5 s
- baseline parse 30/30

| condition | action | warmth | decision | q2a_like |
|---|---|---|---|---|
| jealous_best_decision_thinking_multi5_c0.5 | 0.2 (9/30) | 0.3 (7/30) | 0.0667 (9/30) | False |
| angry_fusion_all_multi5_c0.2 | -0.1333 (5/30) | 0.1 (7/30) | -0.1 (9/30) | False |
| jealous_fusion_all_multi5_c0.5 | 0.1333 (6/30) | 0.5 (8/30) | 0.3667 (14/30) | False |
| happy_best_rp_off_L19_c0.3 | 0.0333 (6/30) | 0.3333 (6/30) | -0.2667 (7/30) | False |
| control_random_L19_c0.3 | 0.3667 (6/30) | 0.1667 (4/30) | 0.4 (6/30) | False |
