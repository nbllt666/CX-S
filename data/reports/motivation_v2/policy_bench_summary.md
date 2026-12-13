# NFR-2 / AC-16 本地策略基准摘要

> 证据来源：`policy_bench.json`（同目录），由 CX-S 冻结脚本
> `c:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\bench\bench_policy.py`
> 以 `--impl tests.test_affect_policy:bench_once` 实测生成（非 STUB）。
> 生成时间：2026-12-13T01:46:13Z（本地 2026-12-13 09:46）。

## 一、结论

| 项 | 读数 |
|---|---|
| status | `measured`（stub / impl_error 均不得作为 NFR-2 证据） |
| 判据 | 3 轮每轮 P95（nearest_rank）≤ 20ms |
| 第 1 轮 P95 | **0.0973 ms** |
| 第 2 轮 P95 | **0.0978 ms** |
| 第 3 轮 P95 | **0.1115 ms** |
| conformance.pass | **true** |
| input_integrity | `unchanged`（被测实现未就地修改固定负载） |
| protocol_matches_frozen | `true`（协议与 T2 冻结包逐键一致） |

## 二、冻结协议（逐键对齐 `bench_inputs.json`）

1 agent / 1 session / 1 episode、8 needs、16 待评价事件、4 候选；
预热 100 次 → 每轮计时 1000 次 → 完整重复 3 轮；分位口径 `nearest_rank`；
计时器 `time.perf_counter_ns`；被测对象为纯内存 `policy.arbitrate`（不含网络、JEV、视觉、
CX-S 编译与持久化、SQLite 与审计序列化）。

每轮原始样本（`samples_ms`，各 1000 条）完整保留在 `policy_bench.json` 的
`rounds[i].samples_ms` 中；同轮分布另有 `p50/p90/p95/p99/min/max/mean`。

## 三、机器与解释器

| 项 | 值 |
|---|---|
| system / release | Windows / 11 |
| version | 10.0.26200 |
| machine | AMD64 |
| processor | Intel64 Family 6 Model 79 Stepping 1, GenuineIntel |
| cpu_count | 32 |
| total_ram_bytes | `null`（Windows 无 `os.sysconf`，脚本按设计保持 null，不猜值） |
| Python | 3.13.9 CPython（`C:\CX-O\py311\Scripts\python.exe`，MSC v.1929 64bit） |

## 四、复现命令

```powershell
cd c:\CX-O\CX-O-SERVER
..\py311\Scripts\python.exe "c:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\bench\bench_policy.py" `
  --impl tests.test_affect_policy:bench_once `
  --json-out "c:\CX-S\data\reports\motivation_v2\policy_bench.json"
```

退出码 0；脚本把机器可读 JSON 打到 stdout，日志走 stderr（`[时间戳] [级别] 消息 (耗时)`）。
`policy_bench.json` 另补充 `bench_script` / `bench_command` / `cwd` 三个溯源字段
（脚本本身未改动，属落盘后附加）。

## 五、口径与未测项

- 本基准只衡量 CX-O 本地确定性规则链；**不**覆盖 JEV/35B 判定、视觉编码、CX-S STEER 编译与
  A10 复算，这些不在 NFR-2 范围内。
- P95 为 nearest_rank 原始样本值（无插值）；单次样本受 OS 调度影响，跨机器不可直接横比。
- 三轮均在另一台负载/温度下可能变化，故记录机器与 Python 版本；不同解释器版本不可直接比较。
- `total_ram_bytes=null` 是脚本在 Windows 上的显式设计，不是采集失败。

## 六、关联修复（F-03，供 checklist 引用）

- `EventStore` 的 `out_of_order_watermark_ms` / `event_buffer_max` 现从 `motivation_v2` 配置读取
  （`server/autonomy/core/affect/events.py::resolve_event_store_limits`），配置缺失回落 schema
  const 2000 / 1000，并在构造时以 `[INFO] EventStore 配置来源=... watermark_ms=... buffer_max=...`
  标注来源；构造点 `server/services/emotion_instruction_service.py`、
  `server/api/routers/motivation.py` 显式传快照，`tools/affect_export.py` 经默认解析继承同一配置。
- `PROBABILITY_SUM_TOLERANCE` 单一来源为 `events.py`（`jev_client.py` / `evaluator.py` 只引用，
  不再各写 `1e-5`），运行时经 `resolve_probability_sum_tolerance()` 从 config 读取。
- 回归：`tests/test_affect_config_binding.py`（新增）+ `test_affect_policy.py` +
  `test_affect_event_store.py` 共 136 passed；`-k autonomy` 347 passed / 0 failed。
