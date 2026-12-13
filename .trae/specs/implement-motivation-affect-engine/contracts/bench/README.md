# NFR-2 本地策略基准包（draft-v1）

> 对应 spec：NFR-2（CX-O 本地确定性评价/仲裁 P95≤20ms）与 AC-16；任务锚点 T8 / T16，冻结锚点 T2a。
> 本目录是可复现的基准包 + 脚本骨架，**不是**已完成的性能证据：真实 reducer+仲裁（T5/T8）尚未落地，
> 因此当前只证明“计时与统计链路正确”，不声称任何实现达标。

## 1. 文件

| 文件 | 作用 |
|---|---|
| `bench_inputs.json` | 固定负载：1 agent / 1 session / 1 当前 episode、8 needs、16 待评价事件、4 候选；全部数值固定、无随机量；`benchmark` 块与 `core/motivation_v2_config.schema.json` 的 `policy_benchmark` 常量逐字段一致。 |
| `bench_policy.py` | 纯标准库计时脚本。无 `--impl` 时只测一个显式 STUB 空操作并输出 `status=stub_not_benchmark`；提供 `--impl module:function` 供 T5/T8 实现接入。 |
| `test_bench_contract.py` | 契约自检：输入包结构/schema 引用、8/16/4 固定形状、`nearest_rank` 已知序列、stub 语义、`--impl` 接线、离线与纯标准库约束。 |
| `README.md` | 本文件。 |

负载内的 schema 引用（运行时也会被测试逐个校验）：

- `workload.episode` → `core/motivation_v2.schema.json#/definitions/episode`
- `workload.needs[]` → `core/motivation_v2.schema.json#/definitions/need`
- `workload.events[]` → `core/motivation_v2.schema.json#/definitions/event`（payload 按 type 分派到 ext 定义）
- `workload.candidates[]` → `core/motivation_v2_ext.schema.json#/definitions/directionChoice`
- `policy` → `core/motivation_v2_config.schema.json` 根（`MotivationV2Config` 子集）

## 2. 如何运行

```powershell
cd .trae\specs\implement-motivation-affect-engine\contracts\bench

# STUB 模式（当前唯一合法用法）：stdout 输出 JSON，日志走 stderr
python bench_policy.py

# 另存报告
python bench_policy.py --json-out $env:TEMP\nfr2_stub_report.json

# 契约自检
python -m pytest -q test_bench_contract.py
```

命令行覆盖 `--warmup/--iterations/--rounds/--p95-max-ms` 只用于调试或测试接线。
一旦覆盖，报告里 `protocol_matches_frozen=false`，该次结果**不能**作为 NFR-2 证据。

退出码：`0` = stub 正常产出或 measured 达标；`1` = measured 但 P95 未达标；`2` = 实现加载/调用失败或输入被改写。

## 3. 如何接入真实实现（T5/T8 完成后）

```powershell
python bench_policy.py --impl <module>:<function>
```

被测函数契约：

```python
def bench_case(case: dict):
    """case = bench_inputs.json 解析后的完整字典（只读）。

    实现应完成：纯内存 reducer（8 needs + 16 事件 → episode/情绪状态）
    + 最终仲裁（4 候选 → 选一个或 null）。
    禁止：网络、JEV、视觉、CX-S 编译/A10、SQLite 或任何落盘、审计序列化。
    返回值不参与判定，仅用于阻止空调用被优化掉。
    """
```

脚本对实现施加的硬约束：

1. `case` 只读：跑完若序列化结果与跑前不一致，判 `status=impl_error` + `input_integrity=mutated`（退出码 2），不出基准结论。
2. 每轮先预热 `warmup` 次，再逐次 `time.perf_counter_ns()` 计时 `iterations` 次，完整重复 `rounds` 轮；每轮独立统计。
3. 报告含 `machine`、`python`、`protocol`、每轮 P50/P90/P95/P99/min/max/mean 与 `samples_ms` 原始样本。

接入后报告形态变化：`status=measured`、`impl` 记录实现坐标、`conformance.measured=true`、
`conformance.pass` 为布尔值。**stub 与 measured 的报告形状相同，只靠 `status`/`conformance` 区分效力。**

## 4. 达标判据（AC-16 / NFR-2）

- 负载：1 agent / 1 session / 1 当前 episode、8 needs、16 待评价事件、4 候选（`bench_inputs.json` 固定，不得临时改小）。
- 协议：预热 100 次 → 计时 1000 次 → 完整重复 3 轮；分位数方法 `nearest_rank`（升序取第 `ceil(p/100*n)` 个样本，不插值）。
- 判据：**3 轮每轮 P95 均 ≤ 20ms**。任一轮超限即整体不通过。
- 必须留存：3 轮原始样本、每轮分布、机器信息、Python 版本、脚本本体与 `protocol_matches_frozen=true`。
- 失败处理：优化后重测并保留两版样本；**不得只报平均值**，不得删除失败轮。

## 5. 排除边界（不计入测量）

`bench_inputs.json#/exclusions` 与 NFR-2 一致：

1. 网络往返（CX-S / LLM / 任何 HTTP、gRPC）；
2. JEV 判定分支与模型推理；
3. 视觉编码、tap 与视觉融合；
4. CX-S 侧 STEER 编译与 A10 复算；
5. SQLite 读写、JSONL 落盘与审计序列化。

## 6. 实测输出（本次真实运行，未修改）

### 6.1 `python bench_policy.py`（stderr 日志）

```text
[2026-12-12 16:39:43] [WARN] 未指定 --impl：进入 STUB 模式，输出 status=stub_not_benchmark (52.1ms)
[2026-12-12 16:39:43] [INFO] 第 1 轮 P50=0.0001ms P95=0.0002ms (53.1ms)
[2026-12-12 16:39:43] [INFO] 第 2 轮 P50=0.0001ms P95=0.0002ms (53.7ms)
[2026-12-12 16:39:43] [INFO] 第 3 轮 P50=0.0001ms P95=0.0002ms (54.4ms)
```

### 6.2 stdout JSON（原始样本数组按 1000 项截断，其余字段逐字保留）

```json
{
  "status": "stub_not_benchmark",
  "bench_version": "draft-v1",
  "generated_at": "2026-12-12T08:39:31Z",
  "impl": null,
  "protocol": {
    "agents": 1, "sessions": 1, "episodes": 1,
    "needs": 8, "events": 16, "candidates": 4,
    "warmup": 100, "iterations": 1000, "rounds": 3,
    "p95_max_ms": 20, "method": "nearest_rank",
    "timer": "time.perf_counter_ns"
  },
  "protocol_matches_frozen": true,
  "machine": {
    "system": "Windows", "release": "11", "version": "10.0.26200",
    "machine": "AMD64",
    "processor": "Intel64 Family 6 Model 79 Stepping 1, GenuineIntel",
    "cpu_count": 32,
    "total_ram_bytes": null
  },
  "python": {
    "version": "3.14.4",
    "implementation": "CPython",
    "executable": "C:\\Python314\\python.exe",
    "compiler": "MSC v.1944 64 bit (AMD64)"
  },
  "conformance": {
    "measured": false,
    "criterion": "3 轮每轮 P95(nearest_rank) ≤ p95_max_ms",
    "p95_max_ms": 20,
    "per_round_p95_ms": null,
    "pass": null,
    "note": "未提供 --impl：已测量的对象是一个显式空操作，仅用于证明计时与统计链路可运行；该数值不是 NFR-2 证据，不得计为 P95 达标。"
  },
  "input_integrity": "unchanged",
  "rounds": [
    {"round": 1, "warmup": 100, "iterations": 1000, "count": 1000,
     "p50_ms": 0.0001, "p90_ms": 0.0002, "p95_ms": 0.0002, "p99_ms": 0.0002,
     "min_ms": 0.0001, "max_ms": 0.0049, "mean_ms": 0.0001578,
     "samples_ms": [0.0006, 0.0008, 0.0002, 0.0001, 0.0002, "…原始样本共 1000 项，此处截断"]},
    {"round": 2, "warmup": 100, "iterations": 1000, "count": 1000,
     "p50_ms": 0.0001, "p90_ms": 0.0002, "p95_ms": 0.0002, "p99_ms": 0.0002,
     "min_ms": 0.0001, "max_ms": 0.0045, "mean_ms": 0.0001591,
     "samples_ms": [0.0004, 0.0003, 0.0001, 0.0002, 0.0001, "…原始样本共 1000 项，此处截断"]},
    {"round": 3, "warmup": 100, "iterations": 1000, "count": 1000,
     "p50_ms": 0.0001, "p90_ms": 0.0002, "p95_ms": 0.0002, "p99_ms": 0.0002,
     "min_ms": 0.0001, "max_ms": 0.0107, "mean_ms": 0.0001547,
     "samples_ms": [0.0003, 0.0002, 0.0002, 0.0002, 0.0002, "…原始样本共 1000 项，此处截断"]}
  ]
}
```

**读法（重要）**：上面 `0.0002ms` 量级来自空操作，不是策略耗时。`conformance.measured=false` 且
`conformance.pass=null` 正是本脚本的防伪机制——只有在 `--impl` 接入真实实现后才会出现布尔结论。

### 6.3 契约自检

```text
$ python -m pytest -q test_bench_contract.py
..............                                                           [100%]
14 passed, 30 warnings in 1.66s
```

覆盖项：schema 引用声明完整（含目标文件存在性）、`workload` 逐个对象过 schema、
`policy_benchmark` 与配置契约常量一致、8/16/4 固定形状与 need 目录全覆盖、事件 seq/event_id 唯一递增、
`nearest_rank` 已知序列（1..100 → p95=95、4 点 → p95=第 4 点、乱序需先排序）与单调性/边界、
stub 输出必须为 `stub_not_benchmark` 且 `conformance.pass=null`、`--impl` 接线可用、
变异实现被判 `impl_error`、脚本纯标准库且无联网入口。

> 说明：`--impl` 接线测试与变异测试使用临时合成函数，只验证脚本接线与守卫，**不产生任何策略性能结论**。
> 30 条 warning 均为 `jsonschema.RefResolver` 的既有弃用提示，与 `contracts/fixtures/test_contract_drafts.py` 同源。

## 7. 状态交接

- **工程过程**：按 spec NFR-2 / AC-16 / tasks T8·T16 与 `core/motivation_v2_config.schema.json#policy_benchmark`
  建立固定负载 → 写计时脚本（STUB + `--impl`）→ 写契约自检 → 实跑 pytest 与 stub → 回填本 README。
- **交接状态**：基准包**已冻结可用**；NFR-2 性能结论**未闭合**（`status=stub_not_benchmark`，等 T5/T8 实现）。
- **最终结果**：4 个文件产出；`test_bench_contract.py` 14 passed；stub 报告 `conformance.pass=null`，未声称达标。
- **接续入口**：T5/T8 完成后执行 `python bench_policy.py --impl <module>:<function>`，把 `status=measured` 的
  三轮样本与分布补进 AC-16 证据，并更新 `checklist.md` AC-16 与 `current-note.md`。
