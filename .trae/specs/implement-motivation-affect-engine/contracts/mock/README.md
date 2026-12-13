# 稳定 Mock 场景索引（draft-v1）

下游并行开发只依赖以下场景名与核心 Schema，不复制内部实现。每个场景在 T2a 落地为 JSON 夹具和可导入 Python provider；网络 Mock 与真机证据严格分开。

**归属**：`provider.py` 的场景是 **CX-O 侧替身**（EventStore / AffectPolicy / 删除状态机），归属 CX-O 消费、寄宿本仓；
场景数据本身两仓对等共享（见 `LANDING.md` §1.4）。

**载体口径**：25 个场景名中，18 个以 **JSON 夹具**为载体（`scenarios/*.json`），7 个只在 **`provider.py`** 中实现
（`jev.choice_ok`、`jev.score_ok`、`jev.noul_ok`、`binding.precheck`、`binding.tool_round`、`deletion.deleted`、`deletion.partial`）。
另有 14 个 `scenarios/ext/` 分组夹具（episode / precheck / payload / needsCatalog / intent），清单见 `scenarios/README.md` §2.1。

| 场景 | 载体 | 输入 | 必须输出/行为 |
|---|---|---|---|
| `event.duplicate` | JSON 夹具 | 相同 event_id 两次 | 第二次 `duplicate_ignored=true`，state_version 不变 |
| `event.seq_conflict` | JSON 夹具 | 同 seq 不同 payload | `event_sequence_conflict`，不覆盖 |
| `event.gap` | JSON 夹具 | seq 1、3，watermark 内/外 | 内暂存；超水位 `event_gap_closed` |
| `appraisal.timeout` | JSON 夹具 | 独立评价超时 | degraded + 确定性 appraisal 事件 |
| `appraisal.invalid_json` | JSON 夹具 | 非法 JSON/越界 | `jev_invalid_output`/schema 错误，不写状态 |
| `jev.choice_ok` | `provider.py` | 2～8 个候选 | 概率 float64 和误差≤1e-5，choice 与最大概率一致 |
| `jev.score_ok` | `provider.py` | 3 个有序等级 | 返回 p0/p1/p2 与 `score_expected` |
| `jev.noul_ok` | `provider.py` | yes/no | 显式 yes 概率 |
| `vision.shadow` | JSON 夹具 | 未校准视觉证据 | `visual_status=uncalibrated/shadow`，无执行 intent，零出站改变 |
| `vision.missing` | JSON 夹具 | 无图像/编码缺失 | `missing/unknown`，零融合增量，不生成“中性”事件 |
| `vision.calibrated` | JSON 夹具 | 注册签名有效、权重合格 | 单权重≤0.20、总权重≤0.30、半衰期≤30s |
| `vision.missing_reason` | JSON 夹具 | 视觉句柄过期（D-09 夹具变体） | `visual_status=unknown` + `missing_reason=expired`（四值枚举）+ `latent_shape`（`n_rows/nx/ny/n_embd/dtype=f32`）；零融合增量，失败分类可机器读取 |
| `intent.expired` | JSON 夹具 | expires_at 已过 | `intent_expired`，不绑定 |
| `intent.state_stale` | JSON 夹具 | 旧 state_version | `intent_state_version_stale`，需重新仲裁 |
| `binding.precheck` | `provider.py` | 一次预检请求（无候选 / 有候选） | 返回 `precheckResponse` 信封：`{precheck: precheckResult, bindings: issuedBinding[]}`。`precheck` 内含 `steer_request_id` + `candidates[*]`（含 `a10_status`）+ `expires_at`；`bindings` 与 `candidates` 一一对应且逐项 `status` 只能是 `prepared`（committed/cancelled 等后置态不得出现在预检信封内）；空候选合法但 `candidates=[]` 时 `bindings=[]`，不得伪造通过 |
| `binding.tool_round` | `provider.py` | 同 turn round=2，新 state_version | 新 request/binding、intent_version+1，execution hash 可同、旧 binding 拒绝；返回裸 9 字段 `bindingContext`（**不是** `issuedBinding`） |
| `a10.ok` | JSON 夹具 | execution hash 精确匹配 | 允许 join |
| `a10.tampered` | JSON 夹具 | 报告不变，unit layer/alpha/write_weight 改变 | `candidate_hash_mismatch`，拒绝 |
| `steer.applied` | JSON 夹具 | 合法 binding + ack | `applied=true,units>0,degraded=false`，含引擎 request id |
| `steer.join_timeout` | JSON 夹具 | t2+100ms 未就绪 | 取消；按撤销确认 identity release 或安全重启 |
| `steer.bind_uncertain` | JSON 夹具 | 部分提交/超时未知 | 不假定恒等；清理/重建后最多一次 null 重启 |
| `deletion.deleted` | `provider.py` | 双仓删除都成功 | `deletionReceipt`：`status=deleted` 时 `cxo_delete_ok`/`cx_s_delete_ok`/`all_old_refs_unreadable` 全为 true、`failures=[]`、`next_retry_at=null`、`deletion_epoch` 递增 |
| `deletion.partial` | `provider.py` | CX-O 成功、CX-S 超时 | `pending_retry/failed`，不得 deleted；旧 ref 继续拒绝读取 |
| `cx_s.unavailable` | JSON 夹具 | 连接失败/503 | 聊天端点正常时 null；整体聊天不可用走既有 failover |
| `qwen4.unsupported` | JSON 夹具 | Qwen4 能力查询 | `unsupported_model_for_affect`，不加载 q36 方向 |

> 载体真值以 `scenarios/index.json`（`scenarios` / `ext_scenarios` / `already_implemented_in_provider`）为准：
> `validate_scenarios.py` 对该三者做双向一致断言（缺文件 / 未登记 / 登记了 provider 不存在的场景都 FAIL）。
> 本表与之不符时**以脚本为准并回改本表**，不得反过来放宽脚本。

Mock 不得返回 `calibration_passed=true` 除非使用测试专用签名密钥和明确 `fixture=true`；生产校验不得信任请求自报的该字段。
