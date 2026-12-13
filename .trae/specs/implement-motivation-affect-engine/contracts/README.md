# 动机 v2 契约草案（T2a/T2b，非正式 public）

> 本目录是人类批准 Spec 后的工作草案，不是 `public/`，不具有正式契约效力。
> 写入两仓 `public/` 前必须完成 GN-004 契约审查、HUMAN-CONTRACT-FREEZE `[V]`、s0601 影响面与 s0401 写前登记。

## 分层

- `core/`：T2a 事件、ID/binding、情绪、JEV、方向执行 hash、隐私与配置。
- `runtime/`：T2b 视觉 handle、t0～t6、DecisionRuntime 与引擎行协议，待 T1 真机证据后冻结。
- `fixtures/`：合法/非法样例、canonicalization golden vectors、旧 API 兼容矩阵。
- `mock/`：下游并行开发所需稳定替身数据。
- `bench/`：NFR-2 本地策略基准包（归属 CX-O 消费，寄宿本仓，见 `LANDING.md` §1.3）。

落点与主权（哪个定义归哪个仓、落哪个 `public/` 路径、谁可改）见 **`LANDING.md`**；
验证口径（8 个步骤怎么跑、判定标准、当前实测结果）见 **`README_verify.md`**。
**无 `LANDING.md` 登记行不得写任一仓 `public/`。**

## 当前状态

- `draft-v1`：字段和错误码正在按 R5-F1～F5 补齐；不得用于宣称实现完成。
- 所有时间戳使用 RFC3339 UTC；JSON 数值有限，禁止 NaN/Infinity。
- 所有 ID 除显式整数外均为非空字符串；`intent_id` 是 lineage，`intent_version` 单调递增，`binding_id` 绑定单次 generation round。
- 新 affect 路径的 `steer_request_id` 只能由 CX-S 预检服务签发；旧 direct API 兼容行为单独见兼容矩阵。

## 验证

```powershell
# 单一入口：8 个步骤全量跑（任意 cwd 均可）
python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py
```

判定只看退出码与 `overall`：退出码 `0` + `overall=PASS` + `failures=[]` 才算本轮通过，任一步非 0 即整体失败。
唯一入口是 `contracts/run_all_contracts.py`：`tests/test_motivation_contracts.py` 从未存在（早期占位），
**不要**再用 pytest 直接指向它，也不得以它作为契约是否通过的判据；
逐步骤含义、`--only` 增量用法与当前实测计数见 `README_verify.md`。
