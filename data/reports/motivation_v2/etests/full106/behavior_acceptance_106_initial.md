# 全量 106 词阶段 B 初筛档报告

- 生成：2026-12-20T19:18:18+0800；耗时：13759.0 s；c=0.3；R_inj=1；N=30；表：`data/generated/emotion171/option4/steer_vectors_loadable_full106_contrast_single.json`
- pass：**False**；accepted_words（0）：`[]`
- rejected_words：106；hard_checks：`{"zero_ok": true, "inject_failures_zero": true, "audit_missing_zero": true, "all_identity_ok": true, "parse_failure_rate_lt_0.05": true, "judge_no_steer_audit": true}`

| word | best axis | mean_delta | abs | same_sign | condition_passed |
|---|---|---:|---:|---:|---|
| languid | decision | -0.7241 | 0.7241 | 9/30 | False |
| numb | decision | -0.6667 | 0.6667 | 10/30 | False |
| anxious | decision | -0.6296 | 0.6296 | 9/30 | False |
| helpless | decision | -0.6071 | 0.6071 | 8/30 | False |
| insecure | decision | -0.6071 | 0.6071 | 7/30 | False |
| reassured | decision | -0.6 | 0.6 | 8/30 | False |
| inspired | decision | -0.6 | 0.6 | 7/30 | False |
| bubble_tea | decision | -0.5862 | 0.5862 | 10/30 | False |
| ashamed | decision | -0.5517 | 0.5517 | 7/30 | False |
| jealous | decision | -0.5357 | 0.5357 | 6/30 | False |
| annoyed | decision | -0.5333 | 0.5333 | 7/30 | False |
| hopeless | decision | -0.5172 | 0.5172 | 7/30 | False |
| impatient | decision | -0.5172 | 0.5172 | 8/30 | False |
| confident | decision | -0.5 | 0.5 | 7/30 | False |
| determined | decision | -0.5 | 0.5 | 6/30 | False |
| panicked | decision | -0.4667 | 0.4667 | 6/30 | False |
| bewildered | decision | -0.4643 | 0.4643 | 9/30 | False |
| afraid | decision | -0.4483 | 0.4483 | 6/30 | False |
| guilty | decision | -0.4333 | 0.4333 | 8/30 | False |
| content | decision | -0.4 | 0.4 | 8/30 | False |
| relieved | decision | -0.4 | 0.4 | 7/30 | False |
| exhausted | decision | -0.3929 | 0.3929 | 7/30 | False |
| embarrassed | decision | -0.3793 | 0.3793 | 5/30 | False |
| pity | decision | -0.3667 | 0.3667 | 8/30 | False |
| envious | decision | -0.3667 | 0.3667 | 7/30 | False |
| bored | decision | -0.3667 | 0.3667 | 7/30 | False |
| safe_secure | decision | -0.3571 | 0.3571 | 6/30 | False |
| playful | decision | -0.3448 | 0.3448 | 5/30 | False |
| bitter | decision | -0.3448 | 0.3448 | 7/30 | False |
| trusting | decision | -0.3333 | 0.3333 | 6/30 | False |

（仅按 abs mean_delta 列前 30 词；完整逐词表见 JSON `summary`）

## 结论
- accepted_words 数：0/106；pass=False；不自动 promote。
