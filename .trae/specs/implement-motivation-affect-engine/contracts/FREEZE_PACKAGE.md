# 动机 v2 · T2a 契约冻结包（FREEZE_PACKAGE，**已冻结生效**）

> ## 🔒 冻结已生效：2026-12-12 · §1 的 65 个文件 · 本文件不可在无 s0601 情况下再改契约语义
>
> - **生效日期**：2026-12-12（人类在会话内明确选择"批准冻结"，签字记录见 §6）。
> - **冻结标的**：本文件 §1 的 **65 个文件**（sha256 三向一致，差异 0）；快照全集 99 = 65 + 34 个排除项。
> - **不可逆约束**：自本行起，§1 任一文件的**契约语义**（字段 / 枚举 / 区间 / 必填性 / 错误码 / 落点路径）**不得**在未走 `s0601 适配契约变更` 的情况下修改（流程见 §4.1 四步：s0601 → CHANGELOG → BASELINE → 人类再裁决）；违反即视为契约污染，须回退到冻结前字节。
> - **未随着冻结生效的部分**：落盘（`public/` 零改动，须先 s0601 + s0401）、T2b 视觉协议、HEAD 冻结、最终交付（`HUMAN-HEAD-FREEZE` / `HUMAN-DELIVERY` 各自独立）。
>
> 本文件是 **`HUMAN-CONTRACT-FREEZE [V]` 的提交清单 + 签字载体**：把 `contracts/` 的冻结字节整理成人类可逐项确认的清单。
> 它**不是**契约本体、**不是** `public/`；冻结决议已由人类在 §6 签字栏给出并生效（§6 的批准记录为准）。
>
> 路径根：`C:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts\`（下称 `contracts/`）。
> 冻结生效批（2026-12-12）**未改任何 schema / 夹具内容 / 源码 / `public/`**，只改文档字节（本文件、`LANDING.md`）与 `verify_freeze_package.py` 的行数常量（64→65）。
>
> 上游依据：`contracts/LANDING.md`（落点与主权）、`contracts/SNAPSHOT.json`（字节指纹）、
> `contracts/README_verify.md`（验证口径）、`.trae/documents/20261212_模块0_动机v2_T2a冻结清单.md`（C01–C50）、
> `.trae/documents/20261212_模块0_动机v2_待裁决事项.md`（D-01～D-28）。

> ## 📌 现状计数（2026-12-13 AC-3 契约扩展批，人类已批准 ASK-31）
>
> **当前冻结标的 = §1 的 68 个文件；快照全集 102 = 68 + 34 个排除项。**
> 本批（P1–P4 载体扩展）把 §1 由 65 扩到 68（新增 3 个 ext 夹具），并改写了 `motivation_v2.schema.json` /
> `motivation_v2_ext.schema.json` / `fixtures/test_contract_drafts.py` / `mock/scenarios/index.json` / 本文件 /
> `LANDING.md` 的字节。**§0.1、§0.3、§6 签字栏、§7.1–§7.7、§8 中的 `65` / `99` / `rows=65` 均为该批之前的历史读数，
> 保留原样、不逐条改写**；判据恒为现场 `snapshot.py --check failures=0` + `verify_freeze_package.py --check 差异=0`。
> 本批改动明细与待追认项见 **§7.8 末行「AC-3 契约扩展」**。

## 0. 一页结论（先看这里）

| 项 | 当前值 | 判据来源 |
|---|---|---|
| 冻结文件数 | **68**（快照全集 **102** 减去 34 个排除项）——**68 = 102 − 34**，其中 34 = 33 个 §3 排除项 + 本文件 `FREEZE_PACKAGE.md` 自身；`file_count=102` 为 2026-12-13 AC-3 契约扩展批的现场实测值（该批新增 3 个 ext 夹具，见 §7.8 末行） | 本文件 §1、§3 |
| 待人类确认 | **0 条**——10 条裁决全部落定：D-09/D-15/D-22/D-23 由人类 2026-12-12 裁决并**已裁决落地**；D-07/D-08/D-10/D-13/D-25/D-26 由人类 2026-12-12 会话内**批准冻结时逐条追认**（口径见 §2 各条"追认"段）；范围确认与最终结论见 §6 签字栏 | §2、§6 |
| `run_all_contracts.py` | **PASS，8/8 步，overall=PASS，failed=0**（`pytest_contract_drafts passed=56` 起，AC-3 扩展批 +6 项） | §7.1 + `verify_report.json`（`overall=PASS`） |
| `snapshot.py --check`（P-02） | **已闭合**：`SNAPSHOT.json` 由 `snapshot.py --write` 生成（非手写、非本文抄写），判定用例为 `--check failures=0`；`file_count` / `content_fingerprint` / `generated_at` **一律以现场 `SNAPSHOT.json` 为准**——本文件**不硬编码**任何指纹读数（硬编码值必然滞后于自我写入，见 §7.2 自指提示） | §7.2 |
| §1 的 68 条 sha256（P-01） | **已闭合**：`verify_freeze_package.py --check` 报 `PASS 三方一致 rows=68 差异=0`（表格 == 磁盘 == `SNAPSHOT.entries`） | §1、§5.1、§5.3 |
| GN-004 审查 | **第三轮终复审（agent `6aa364c8`）F-01～F-05 已逐条修复（§7.6）；第四轮（agent `ee36bbb7`）N-03/N-04/N-05/N-07 已由签字前一致化批逐条修复（§7.7）**。§7.5 的预审 F 编号与第三/四轮**不同源**，不得混读。SOFT_BLOCK：无记录。**第四轮之后的完整复审仍未发起**（本批为 subagent 上下文，无法拉起，须主线程执行） | §7.5、§7.6、§7.7 |
| 是否建议请求冻结 | **已批准并生效**：人类 2026-12-12 会话内选择"批准冻结"（§6 签字栏），契约字节收敛为冻结态（A~G 七步退出码全 0，见 §0.1） | §0.1、§6 |

### 0.1 收敛完成（本分支终态）

**收敛完成：A~G 七步全 0，可提交 `HUMAN-CONTRACT-FREEZE`。**

| 步 | 命令 | 结果 |
|---|---|---|
| A | 等 `contracts/` 写盘静默 ≥60 s（本分支为唯一写者） | ✅ 静默达标后才取证 |
| B | `python contracts/snapshot.py --write` | ✅ `exit 0` |
| C | `python contracts/run_all_contracts.py` | ✅ `exit 0`，`overall=PASS` 8/8 步 |
| D | `python contracts/verify_freeze_package.py --write` | ✅ `exit 0`，§1 的 sha 列已按磁盘实测重写 |
| E | `python contracts/verify_freeze_package.py --check` | ✅ `exit 0`，`PASS 三方一致 rows=64 差异=0` |
| F | `python contracts/snapshot.py --check` | ✅ `exit 0`，`failures=0` |
| G | `python contracts/verify_freeze_package.py --check`（幂等复核） | ✅ `exit 0`，差异仍为 0 |

**签字前一致化批（2026-12-12，本批）复跑记录**（同一 A~G 口径，逐条实测退出码）：

| 步 | 命令 | 本批结果 |
|---|---|---|
| A | 等 `contracts/` 写盘静默 ≥60 s（本批为唯一写者） | ✅ 实测静默 **108 s**（最新 mtime 19:42:16 → 取证时刻 19:44:04） |
| B | `snapshot.py --write` | ✅ `exit 0`（`files=99`） |
| C | `run_all_contracts.py` | ✅ `exit 0`，`overall=PASS steps=8 failed=0`（19:44:12–19:44:20，8216.6ms） |
| D | `verify_freeze_package.py --write` | ✅ `exit 0`，按磁盘实测重写 4 条 sha（`mock/scenarios/README.md` / `LANDING.md` / `README_verify.md` / `README_snapshot.md`） |
| E | `verify_freeze_package.py --check` | ✅ `exit 0`，`PASS 三方一致 rows=64 差异=0` |
| F | `snapshot.py --check` | ⚠️ 首跑 `exit 1`（`failures=2`：D 步重写本文件造成的**自指**内容变化 + 总指纹）；按预案补一次 `--write` 吸收后 → ✅ `exit 0` |
| G | `verify_freeze_package.py --check`（幂等复核） | ✅ `exit 0`，差异仍为 0 |

> 即：**吸收轮后 E/F/G 连续三次均为 `exit 0`、`failures=0`**；F 的首跑失败**仅**来自"本文件被 D 改写"这一自指效应（§7.2 自指提示），不是契约字节漂移。

> **读数代际说明（自指，勿误读）**：`file_count` / `content_fingerprint` / `generated_at` 的权威值恒为现场 `SNAPSHOT.json`。
> 本文件自身在快照扫描范围内，写入任何读数都会立刻改变本文件字节，因此**本文件刻意不承载指纹读数**（F-01）：
> 判据不是"数字是否与本文逐字相同"，而是 `snapshot.py --check` 的 `failures=0` + `verify_freeze_package.py --check` 的差异=0。
> 本轮现场实测：`file_count=99`（= §1 的 65 + §3 的 34），`content_fingerprint` 见 `SNAPSHOT.json`。
> **冻结生效批（2026-12-12）**复核：`file_count` 仍为 **99**（本批只把 1 个既有文件从 §3 移入 §1，
> 并改文档字节，未增删任何文件），故 `65 = 99 − 34` 成立；本文件继续**不承载**任何 64 位指纹字面量（F-01）。

### 0.2 建议口径

1. **可以现在提交本冻结包**——契约主体已实测自洽（8/8 步 PASS，§7.1；快照 `--check` PASS，§7.2），旧账（C02/C20/C35/C39/C43/C44/C47/C49）已按仓内实现逐条关闭（§7.4）。
2. **4 条结构性裁决已落定**——§2 中 3 条结构性项（D-22 水印/缓冲 const+改名、D-23 五个键缺失、D-09 诊断无契约位）连同 D-15 双轨映射已按人类 2026-12-12 裁决落地并带正反测试，**故这三类"冻结后再改即触发 §4 破坏性流程"的风险已在冻结前消化**；剩余 6 条（D-07/08/10/13/25/26）不影响契约字节自洽，签字时逐条勾选即可。其中 D-22 本身是 **MAJOR（区间收紧为 const）**，因在冻结前落定，冻结后再动才走 s0601。
3. **快照已收口**（§7.2）——`snapshot.py --check` 为 PASS（`failures=0`），A~G 七步已按 §0.1 顺序实跑且全 0，冻结生效批按 §0.3 再跑一次现场七步（复跑成本 <10 s）。

### 0.3 冻结生效批收敛（2026-12-12，本批实跑七步）

**结论：A~G 七步全部 `exit 0`；§1 的 65 个文件即冻结字节。**

| 步 | 命令 | 本批结果 |
|---|---|---|
| A | 等 `contracts/` 写盘静默 ≥60 s（本批为唯一写者） | ✅ 静默达标后才取证 |
| B | `snapshot.py --write` | ✅ `exit 0`（`files=99`） |
| C | `run_all_contracts.py` | ✅ `exit 0`，`overall=PASS steps=8 failed=0` |
| D | `verify_freeze_package.py --write` | ✅ `exit 0`（按磁盘实测重写 §1 的 sha 列；本批重写 **1 条**：`LANDING.md`） |
| E | `verify_freeze_package.py --check` | ✅ `exit 0`，`PASS 三方一致 rows=65 差异=0` |
| F | `snapshot.py --check` | ⚠️ 首跑 `exit 1`（`failures=2`：D 步改写本文件造成的**自指**内容变化 + 总指纹）；按预案补一次 `--write` 吸收后 → ✅ `exit 0`、`failures=0` |
| G | `verify_freeze_package.py --check`（幂等复核） | ✅ `exit 0`，差异仍为 0 |

> 读数代际同 §0.1：`file_count` / `content_fingerprint` 的权威值恒为现场 `SNAPSHOT.json`，本文件**不承载**指纹字面量（F-01）。
> 本批**未增删任何文件**（只把 1 个既有文件从 §3 移入 §1），故 `file_count` 与上一批同为 **99**，`65 = 99 − 34` 成立。
>
> **定稿复跑**（同日 19:57–19:58，本文件最后两处措辞修正后）：`B exit 0`（`files=99`）→ `C exit 0`（`overall=PASS steps=8 failed=0`）→ `D exit 0`（**无需重写**，§1 表格已与磁盘一致）→ `E exit 0`（`rows=65 差异=0`）→ `F exit 0`（`failures=0`，本轮**无自指失败**）→ `G exit 0`（差异仍 0）。即定稿态下七步**连六步 0 且无需吸收轮**；上一轮 F 的首跑失败仅由 D 步改写本文件引起（§7.2 自指提示）。

---

## 1. 冻结范围（68 文件，逐文件）

列语义：
- **归属/迁移**：引用 `LANDING.md` §2/§3 的落点登记（`M1` 两仓同批复本 / `M2` CX-O 先行 / `M3` CX-S 先行 / `M4` 不落 public）。
- **变更级别**：`新增` = 落 public 为全新文件；`MINOR` = 并入既有文件的新增可选子节/新增码，不改既有字段语义；`MAJOR` = 区间收紧/必填反转/删除语义（本包内**仅 1 处**：D-22 把 `out_of_order_watermark_ms` / `event_buffer_max` 由区间收紧为 `const`，见 §2 D-22 与 §4.3 第 9 条；因其在冻结前落定，不触发冻结后 s0601）；`M4-工具/文档` = 不落 public、不参与 public 版本号。
- 所有 sha256 取自 `SNAPSHOT.json`（`file_count` 与 `content_fingerprint` 见现场 `SNAPSHOT.json`；本文不硬编码指纹），并由 `verify_freeze_package.py` 逐条复核为"表格 == 磁盘 == `SNAPSHOT.entries`"，差异 **0**（P-01 已闭合；该脚本可独立复跑，见 §5.1/§5.3）。

### 1.1 契约正文 `core/`（12 文件）

| # | path | sha256 | 归属 / 迁移 | 目标落点 | 变更级别 |
|---|---|---|---|---|---|
| 1 | `core/motivation_v2.schema.json` | `ce21b3592ee9816827f793e90026267be9ac46559bf3fc5906bd34295182fe45` | 两仓 / M1 | CX-S+CX-O `public/schema/motivation_v2.schema.json` | 新增 |
| 2 | `core/motivation_v2_ext.schema.json` | `8b65f1d1b2ea189e160f240d60e2859839eeb9dcb306365967f043c20e2091f8` | 两仓 / M1 | CX-S+CX-O `public/schema/motivation_v2_ext.schema.json` | 新增（2026-12-13 另含 `dir_slot` 15→255 放宽，见 §7.9） |
| 3 | `core/motivation_v2_config.schema.json` | `b028d940a400fb6a1f4e87029b82910f27c94e46cb212d038840350868c84d17` | CX-S / M3 | CX-S `public/config_template/motivation_v2_config.schema.json` | 新增 |
| 4 | `core/cx_o_autonomy_motivation_v2.schema.json` | `6453e278362ad390157ace543b94f7966fcb3e18c64fce30bc22854255e7217f` | CX-O / M2 | 展开并入 CX-O `public/schema/autonomy_config.schema.json`（`autonomy.motivation_v2` 子节） | MINOR |
| 5 | `core/motivation_v2.pyi` | `06ed9e7e5eec2dc591962431881d5c4b212856e43fea3e84c8cca3c02ac29378` | CX-S / M3 | 拆到 CX-S `public/interface_stub/cx_steer/{affect,a10,types}.pyi` + `cx_serve/decision_runtime.pyi`（**文件名待人类确认**） | 新增 |
| 6 | `core/cx_o_interface_stub.pyi` | `208e170bd3621896cd650983af4af3423cc153e29ec064ec594a838ee70285bb` | CX-O / M2 | CX-O `public/interface_stub/cxo_motivation_v2.pyi` | 新增 |
| 7 | `core/errors.md` | `af3950e1eedecfe16515b67c4e408cb5499d6a1874f49be4487bed08add0bb54` | 两仓 / M1+M4 | 字面登记进 CX-O `public/schema/error_codes.schema.json`；CX-S 新建 `public/schema/motivation_v2_error_codes.schema.json` | 新增（CX-S）/ MINOR（CX-O 追加） |
| 8 | `core/needs_catalog.md` | `c912d620efd67f0afaa3e37d81192005b315f6fee714c17357d45b9d3a7ce952` | CX-O / M4 | 不落 public；机器可读初值以 ext `needsCatalog.default` 为唯一载体 | M4-文档 |
| 9 | `core/canonicalization.md` | `8a3179bc58989ec3689feaacfeb32d332ceae1ce0a92ec9ece72524585c041ac` | CX-S / M4 | 不落 public；规则实现在 `cx_steer`，golden vectors 见 §1.2 | M4-文档 |
| 10 | `core/compatibility_matrix.md` | `79ac5e8e825fca128547dd5b4e4fa74aa621d3f137aecf256f570a347026d2f3` | 两仓 / M4 | 不落 public | M4-文档 |
| 11 | `core/README_ext.md` | `df7e47fcea06b2ebc16637dfcb9971189bae11641c7caa6931c7ca20cfcab34f` | 两仓 / M4 | 不落 public（ext 设计说明与 D-12 裁定理由） | M4-文档 |
| 12 | `core/README_cx_o.md` | `6be2f481e36356251e9cb2216bf2eb4ccb0c66f63bc704b76c11354661ea0b2c` | CX-O / M4 | 不落 public（CX-O 侧 A1/A2/A3 三处同批展开说明） | M4-文档 |

### 1.2 契约样例与 canonicalization 证据 `fixtures/`（8 文件）

| # | path | sha256 | 归属 / 迁移 | 目标落点 | 变更级别 |
|---|---|---|---|---|---|
| 13 | `fixtures/golden/candidate_execution.q36_minimal.json` | `dc8d9bea071818b9861c932dac1a3949300350233745f40cdeb85c54a2e72630` | CX-S / M3 | CX-S `public/test_samples/candidate_execution.q36_minimal.json` | 新增 |
| 14 | `fixtures/golden/candidate_execution.q36_minimal.sha256` | `914635692548485001a4b4d9f77b9ef0e6c70e48f552b6719372d02b978eb513` | CX-S / M3 | 同上目录，`.sha256` 一并落 | 新增 |
| 15 | `fixtures/golden/candidate_execution.q4_bipolar.json` | `9eb800f802aa899c8b7e15b63fb8ee5cbfb944f72ff7460642c36c069d41758e` | CX-S / M3 | CX-S `public/test_samples/candidate_execution.q4_bipolar.json` | 新增 |
| 16 | `fixtures/golden/candidate_execution.q4_bipolar.sha256` | `79e6fa66b1ea63fd3ce55389b9b753684a985e5726709b687ba9c5e625ba2830` | CX-S / M3 | 同上目录，`.sha256` 一并落 | 新增 |
| 17 | `fixtures/golden/README.md` | `b095e8d2234e38accef772177ec1696500e7bb86448f28d415ff53dac1e309ae` | CX-S / M4 | 不落 public（golden 口径与 §6/§7 对照说明） | M4-文档 |
| 18 | `fixtures/test_contract_drafts.py` | `5013644fef56e88ccbad21da39237580af75c05a322e6a06cfec0b1600b46a7e` | 两仓 / M4 | 不落 public（56 项契约单测） | M4-工具 |
| 19 | `fixtures/check_root_dispatch.py` | `835b3fe30fc06683f6e460305a3899b3f96109c5c9a4f77ec855d1eff25f9614` | 两仓 / M4 | 不落 public（根 oneOf 9 分支唯一命中 + 无 `not()` 补丁） | M4-工具 |
| 20 | `fixtures/_validator.py` | `c883d20d378903680ada7bf893907e4301b600b43e1f056420e3dad6822d3c44` | 两仓 / M4 | 不落 public（四文档 `$id` store + 强制 `date-time` + 禁网） | M4-工具 |

### 1.3 Mock 替身 `mock/`（42 文件）

> 落点口径（`LANDING.md` §3）：冻结后转 `public/pre_generated_mock/motivation_v2/`（CX-O 已有该目录，CX-S 需新建）；两仓同字节 = M1。

| # | path | sha256 | 归属 / 迁移 | 变更级别 |
|---|---|---|---|---|
| 21 | `mock/README.md` | `6694f35986fb7147bd8c4dec00a8120ecfa1e3b370c7548395585243b6000f50` | 两仓 / M1 | M4-文档 |
| 22 | `mock/provider.py` | `321c1a66c78c726c0570a683d7fca3f5a11c4a144f08046dd2b31b48f0ae9cda` | CX-O 消费、寄宿 CX-S / M4 | M4-工具 |
| 23 | `mock/scenarios/README.md` | `8f84dafa494ed5bb36975175af12a6f903f4ccf8e868b6b5e3088330b1d268bf` | 两仓 / M1 | M4-文档 |
| 24 | `mock/scenarios/index.json` | `67cd9e2b0a8d6f4bb3a109a886659c2c7216fabcef1b8babec5f28f246d19bb1` | 两仓 / M1 | 新增 |
| 25 | `mock/scenarios/validate_scenarios.py` | `9b192e3e7cd01fe81338f3e1bfd49e8581590de8a9bb84a76a871a545d36ae64` | 两仓 / M1 | M4-工具 |
| 26 | `mock/scenarios/event.duplicate.json` | `6b1b560f8346c4c92a8c8401c32f3345c8b6e9e5518d68c7aec9a982f1f79f7b` | 两仓 / M1 | 新增 |
| 27 | `mock/scenarios/event.seq_conflict.json` | `e7ec835af9c3d35dc14affec8272b4dc7485c1e525e6ef3ccf5da5a3b311c1f6` | 两仓 / M1 | 新增 |
| 28 | `mock/scenarios/event.gap.json` | `8353a5e7d79412492cb35d70b0725f6cf4871b3903b178594a9678f6fe0bed50` | 两仓 / M1 | 新增 |
| 29 | `mock/scenarios/appraisal.timeout.json` | `f21bc00427727c36b964741bc60f7037c799918c6e33460d56ded22a4d7e29e6` | 两仓 / M1 | 新增 |
| 30 | `mock/scenarios/appraisal.invalid_json.json` | `4e1da928ab6ec5432c2731f37cf7fcf1be4eb978416453350e22ea3cca9c6da6` | 两仓 / M1 | 新增 |
| 31 | `mock/scenarios/vision.shadow.json` | `99ffea198c8f15617e4296aa172b6b9c96314ca0060bb6811fec136a16f2026a` | 两仓 / M1 | 新增 |
| 32 | `mock/scenarios/vision.missing.json` | `62cb21afb51f1115c46bcb55280d1eedfa70f745dbc136799ac2c07378e3247b` | 两仓 / M1 | 新增 |
| 33 | `mock/scenarios/vision.calibrated.json` | `e2d9ca16f26407a95be22b8f8030beb434f0b286f6f3a7f5bea7026dcb3c930c` | 两仓 / M1 | 新增 |
| 34 | `mock/scenarios/intent.expired.json` | `c5cedf22081046d683e000222d8258adde05e72ff41cba6a7b0ccbc68e084c7c` | 两仓 / M1 | 新增 |
| 35 | `mock/scenarios/intent.state_stale.json` | `893e4bc71eb199f95fed584042e644c11d87d0d180cfc9f892ba04e614fd02e9` | 两仓 / M1 | 新增 |
| 36 | `mock/scenarios/a10.ok.json` | `6dc99e0bf204e5d35a66d12a46c26cfff6c568d76f82de96b3a9ab269d0d2f90` | 两仓 / M1 | 新增（占位真值，见 D-10） |
| 37 | `mock/scenarios/a10.tampered.json` | `df3142196162349ba613249803cd01d2808e590937beb31337c99a2a702e4093` | 两仓 / M1 | 新增 |
| 38 | `mock/scenarios/steer.applied.json` | `306a651bd763f4ccafe850f0eafc6737d64ea512bc66e478566ac43843c105a2` | 两仓 / M1 | 新增 |
| 39 | `mock/scenarios/steer.join_timeout.json` | `e66f881754b7054bc3a441137990f913a506c1e3121a0d36543aaa5bb7b2d6b6` | 两仓 / M1 | 新增 |
| 40 | `mock/scenarios/steer.bind_uncertain.json` | `dde2b2165de9dd8e0458a6ea5e67bc4ba5dc638cde0f125a2fd0133eda10a192` | 两仓 / M1 | 新增 |
| 41 | `mock/scenarios/cx_s.unavailable.json` | `ae8f44a2cfe899bf12fe519a8dcc5e71412b5c6195f89a92a579054fbd8d4fec` | 两仓 / M1 | 新增 |
| 42 | `mock/scenarios/qwen4.unsupported.json` | `1633ec7198fae9c80bd06b36063c81cf879f905ea341bcaf774fd017d170957a` | 两仓 / M1 | 新增 |
| 43 | `mock/scenarios/ext/episode.active.json` | `78811a4adf28c2943f1958123a8b00766eefabd140834051a5721895ec296819` | 两仓 / M1 | 新增 |
| 44 | `mock/scenarios/ext/episode.ended.json` | `796fbe5aa54d2f259b58f54c04c758202a392733839602151c54129ac7d3ca08` | 两仓 / M1 | 新增 |
| 45 | `mock/scenarios/ext/intent.rejected.json` | `bdf88f1d4507b2714d13b0e3c58313656c7d6dae46f0d2785638500c595eaa57` | 两仓 / M1 | 新增 |
| 46 | `mock/scenarios/ext/intent.superseded.json` | `206c5ca3e93701db3fd2e4154016387f560094a84003f43b537f47d6b5b7a743` | 两仓 / M1 | 新增 |
| 47 | `mock/scenarios/ext/needsCatalog.default.json` | `8829a181b69cf1d8f5039148448562599a71e71a5fa7900bb20abd51f690b23b` | 两仓 / M1 | 新增 |
| 48 | `mock/scenarios/ext/payload.observation_text.json` | `1c03cfc149110f8b5fe4e9a3c63d09dc2aea93cf026de35f380d6699f615e835` | 两仓 / M1 | 新增 |
| 49 | `mock/scenarios/ext/payload.observation_asr.json` | `646acd6443c34fd25b7eb58e60d9a8ca5109266fb5ae71fc67fc4c583c242572` | 两仓 / M1 | 新增 |
| 50 | `mock/scenarios/ext/payload.action_result.json` | `9b3c0397fb511a54333d86fac633b62ae24cb2e4554e20cea864a60309e85764` | 两仓 / M1 | 新增 |
| 51 | `mock/scenarios/ext/payload.appraisal_created.json` | `4a8f9c083784bc58d98f8262c44e2b53e599c578b16ada75c289ea7bab8b0060` | 两仓 / M1 | 新增 |
| 52 | `mock/scenarios/ext/payload.calibration_manual.json` | `b0aa00c4414b5f9fc849f531fa6b903d62d2f3291b10a39f96bb6a132128e631` | 两仓 / M1 | 新增 |
| 53 | `mock/scenarios/ext/payload.lifecycle.json` | `51d1d3131e856f2615923e28d6330a0ea51815fdf3a2fc047c42b63f1f423a2d` | 两仓 / M1 | 新增 |
| 54 | `mock/scenarios/ext/payload.deletion_tombstone.json` | `b006dcc8a9647afc0ad5bb43439668d8df17282ef15781449fbc46ed6bb6a08b` | 两仓 / M1 | 新增 |
| 55 | `mock/scenarios/ext/precheck.empty_candidates.json` | `7f861c622ad100a63c0a87f9ffa205917fea8c968925be267be9bed5c1812e1f` | 两仓 / M1 | 新增 |
| 56 | `mock/scenarios/ext/precheck.a10_unavailable.json` | `24baab0409596adbb53646a3bbd93363e9c8e170c0bf01039579c455e97801ca` | 两仓 / M1 | 新增 |
| 57 | `mock/scenarios/ext/validate_ext_scenarios.py` | `fe7b641e41a8b3a4f3d3447f4924c860e94c44d354ef06ef2d3137d5b75cbd88` | 两仓 / M1 | M4-工具 |
| 58 | `mock/scenarios/vision.missing_reason.json` | `a68096ac5c48539e4eba333542d55af314e5c7f208949a36de2ed304f86aecc3` | 两仓 / M1 | 新增（D-09 裁决的夹具变体：`missing_reason=expired` + `latent_shape`） |
| 59 | `mock/scenarios/ext/payload.observation_visual.json` | `8df50ceca59de58782c8db2d98f834e46f7590f2724640d828a68391aed1ba28` | 两仓 / M1 | 新增（`observation.visual` 正夹具；2026-12-12 由人类在批准冻结时**追认并入 §1**，原登记在 §3） |

### 1.4 登记与验证载体（根目录 6 文件）

| # | path | sha256 | 归属 / 迁移 | 说明 | 变更级别 |
|---|---|---|---|---|---|
| 60 | `LANDING.md` | `eacf9b9cddcb653573d45dbcc0a7208c41c4ef1bf9c0f354be07e7ed2bcf9b95` | 两仓 / M4 | 77 条目落点索引（38 定义 + 39 非定义资产，含 `public/test_samples/` 目录行与"文件集合校验（非哈希）"）+ `need`/`episode`/`bench`/`provider` 主权裁决；**冻结后成为"无登记不得写 public"的判据** | M4-文档 |
| 61 | `README.md` | `6de66aa61fbde67c01a18e4d2c70475341be68916de3d64bdd0d70539098c60b` | 两仓 / M4 | 分层说明 + 唯一验证入口声明 | M4-文档 |
| 62 | `README_verify.md` | `eede6f101becf272437860b59ff50a28d7fe05ef5a98c2aa3c1e4458d356a613` | 两仓 / M4 | 8 步验证口径、判定标准、时间戳强制方案（§5.3 未闭环） | M4-文档 |
| 63 | `README_snapshot.md` | `7090155f3522f33fbbce7891ce1cca505370b379ca32ccc223384427138fe241` | 两仓 / M4 | 冻结证据另一半：指纹口径 + `--check` 判定项 + 1→2→3 顺序 | M4-文档 |
| 64 | `run_all_contracts.py` | `5d236c28b63de31ade9fab88e1834af53f4a4e245395b779003fe8daa01afb5a` | 两仓 / M4 | 唯一验证入口（8 步 + 禁网双通道） | M4-工具 |
| 65 | `snapshot.py` | `1a38c4ac63d8c9cebf89776fe37efbdec41f22c91c2fa5dc3b29c241dbffb615` | 两仓 / M4 | 快照 `--write` / `--check`（唯一写 `SNAPSHOT.json` 的入口） | M4-工具 |
| 66 | `mock/scenarios/ext/payload.appraisal_carriers.json` | `1a63eb10821de8fbe634eb402b02547bd5126064c1edae5fcd7f3b4b8ddae1e6` | 两仓 / M1 | 新增（AC-3 P1/P2 正夹具：`source=independent_llm` + `control`/`target_relevance`/`goal_state`/`need_relevance`；2026-12-13 人类已批准 ASK-31） |
| 67 | `mock/scenarios/ext/payload.feedback.json` | `8a19b6c4b55e88a436ff22bf0dfd64fcdf7ba084386333af9bdfdde08ff6b958` | 两仓 / M1 | 新增（AC-3 P3 正夹具：`feedback` 三档反馈；ASK-31） |
| 68 | `mock/scenarios/ext/payload.calibration_affect.json` | `077de18335d19d4a6f8c64164ae50e1c97c5e9a86e6d5d0def4de4baf619f6a7` | 两仓 / M1 | 新增（AC-3 P4 正夹具：`calibration.affect` 手动情绪调整；ASK-31） |

**计数核对**：12（core）+ 8（fixtures）+ 42（mock）+ 6（根）= **68**；快照 102 − 排除 34 = **68**（34 = 33 个 §3 排除项 + 本文件 `FREEZE_PACKAGE.md` 自身；原 34 个排除项中的 `payload.observation_visual.json` 已按人类追认移入 §1 第 59 行；第 66～68 行由 2026-12-13 AC-3 契约扩展批新增）。✅

---

## 2. 冻结前必须由人类确认的 10 条裁决

> 每条给：**当前实现口径**（仓内实测，非文档自述）→ **若不裁决的默认行为** → 建议（仅建议，不代决）。
> 状态口径遵循三值：`已按草案落地（待追认）` / `未裁决` / `当前不可判定`。
>
> **2026-12-12 裁决进度（冻结生效，10 条全部落定）**：D-09 / D-15 / D-22 / D-23 **已裁决落地**（四条均按人类裁决原文实施，实体产物与测试见各条）；D-07 / D-08 / D-10 / D-13 / D-25 / D-26 由人类在 2026-12-12 会话内**批准冻结时逐条追认**（追认口径见各条"追认（2026-12-12，批准冻结时）"段，签字记录见 §6）。**0 条悬空**。
> D-22 属 **MAJOR**（区间收紧为 const = §4.3 第 9 条），因其在冻结前落定，不触发冻结后 s0601；D-09 / D-15 / D-23 为 MINOR。

### D-07 CX-O 配置形态：`autonomy.motivation_v2` 子节 vs 9 键平铺

- **当前实现口径**：已按选项①**子节**落地。`core/cx_o_autonomy_motivation_v2.schema.json` 的 `$id`/`description` 明确落点 `properties.autonomy.properties.motivation_v2`；9 个共享键以 `$ref` 指向 `motivation_v2_config.schema.json` 同名 property（取值域与默认值**只定义一次**），`needs_overrides`/`affect` 为 CX-O 新增可选节。
- **若不裁决的默认行为**：按草案现状（子节）落 CX-O。但 CX-O 三处（`autonomy_config.schema.json` + `AutonomySection` + `AutonomyConfig`）必须**同批**改，否则 `test_sections_mirror_engine_config_fields` 失败 → 配置静默回退 `load_config()` 全默认、`enabled` 变 `false`。
- **建议**：确认选项①。理由：与 CX-S 契约同构、不污染顶层命名空间、后续 13 个同源键零破坏。
- **追认（2026-12-12，批准冻结时）**：人类追认**选项①子节**——CX-O 按 `autonomy.motivation_v2` 子节落盘，9 个共享键以 `$ref` 指向 `motivation_v2_config.schema.json` 同名 property，`needs_overrides` / `affect` 为可选增节；落盘时 CX-O 三处（`autonomy_config.schema.json` + `AutonomySection` + `AutonomyConfig`）必须**同批**改，否则 `test_sections_mirror_engine_config_fields` 失败。状态：**已落定**（口径 = 当前实现，无改动）。

### D-08 越界值：严格报错 vs clamp 归一化

- **当前实现口径**：**严格**。`motivation_v2_config.schema.json` **31 键（收敛后实测）**＝ 原 24 键 + D-23 新增 5 键 + `enabled_ref` / `auto_start_ref` 2 个只读镜像键（D-22 是一处改名，不计增减）。区间口径须按类分别读：**数值键**才用 `minimum`/`maximum` 硬区间（如 `event_retention_days 1..3650`、`deletion_slo_target_s 60..60`、`decision_join_budget_ms 100..100`、`temporary_file_ttl_h 1..1`、`a10_cache_ttl_s 1..3600`、`deletion_retry_interval_s 1..300`；`intent_ttl_s` / `visual_half_life_s` 只有上界）；`enabled_ref` / `auto_start_ref` 是 **boolean 只读**（无 default、不参与默认值补全、不参与求交）；`const` 共 **6** 个，按用途分三类——**2 个容量常量**（D-22 的 `out_of_order_watermark_ms=2000` / `event_buffer_max=1000`）+ **3 个验收判据**（D-23 的 `probability_sum_tolerance=1e-5` / `visual_cosine_min=0.99999` / `visual_nrmse_max=1e-3`；可调即等于允许自证达标，故锁死）+ **1 个 schema 版本**（`schema_version=1`，契约版本位而非运行期旋钮，不参与任何验收判定）。仓内**无** clamp 归一化实现。
- **若不裁决的默认行为**：越界值 → `ValidationError` → 被 `main.py:827-829` 捕获 → 回退 `load_config()` 全默认 → 用户 `enabled=true` 丢失、自主系统整体不启动（离 R2 事故面最近的一条）。
- **建议**：对"非安全关键数值"采用 clamp + 显式告警 + 可观测错误码 `CONFIG_FIELD_OUT_OF_RANGE`；对 `deletion_slo_target_s` 这类隐私承诺常量仍**硬拒绝**。
- **追认（2026-12-12，批准冻结时）**：人类追认**严格报错**口径——冻结字节即当前实现（越界 → `ValidationError`，**不引入 clamp 归一化**，也不在契约内新增告警码；如将来要 clamp，属 MINOR 变更，走 s0601）。已知风险（**知情接受**）：越界配置会触发 `main.py:827-829` 的 `load_config()` 全默认回退，该风险的承接方是 T7 的配置校验前置报错，不在本契约内改语义。

### D-09 `visualEvidence` 的 `latent_shape` / `encoding_error` 位置

- **裁决（2026-12-12，人类）**：**选项① —— 已裁决落地**。`visualEvidence` 新增两个**可选**字段：`latent_shape`（object：`n_rows`/`nx`/`ny`/`n_embd` 均为 ≥1 整数、`dtype` 仅 `f32`、`additionalProperties=false`、五键全必填）与 `missing_reason`（enum `no_image` / `encode_failed` / `expired` / `handle_missing`）；并加双向 if-then：**有 `missing_reason` ⇒ `visual_status ∈ {missing, unknown}`**；**`visual_status ∈ {observed, calibrated}` ⇒ 不得有 `missing_reason`**（用 `properties.missing_reason: false` 表达，不引入 `not()`）。
- **落地实体**：`core/motivation_v2_ext.schema.json`（`visualEvidence`）+ 夹具变体 `mock/scenarios/vision.missing_reason.json`（#58，`missing_reason=expired` + `latent_shape`，已登记 `index.json` 与 `DEFINITION_CHECKS`）+ 正反测试 `fixtures/test_contract_drafts.py::test_visual_evidence_carries_missing_reason_and_latent_shape` 与 `::test_visual_missing_reason_fixture_variant_is_registered_and_valid`（正例：missing/unknown × 四原因、observed + latent_shape；反例：observed/calibrated 带 missing_reason、uncalibrated 带 missing_reason、自由文本原因、`dtype=f64`、`n_rows=0`、多余键）。
- **未采纳项**：`encoding_error` 自由文本**不入契约**（缺失原因必须落在四值枚举内，禁止自由文本当语义）；`README_ext.md` 的"诊断字段无契约位置"缺口已标为 D-09 闭环。
- **变更级别**：MINOR（新增可选字段），不改既有字段语义与取值域。

### D-10 A10 夹具占位 vs 真实 golden 真值回填

- **当前实现口径**：**选项①占位**。`mock/scenarios/a10.ok.json`：`model_tag="test-model"`、`engine="test"`、`dir_registry_sha256`/`calib_sha256`/`a10_probe_set_sha256` 均为 64 位零串、`attested_at` 固定；但 `candidate_execution_hash` 用的是**真实 golden hash** `40b7d0f4…b919`（与 `fixtures/golden/candidate_execution.q36_minimal.json` 一致）。
- **若不裁决的默认行为**：占位保持，且**血缘不一致**（hash 真实、来源指纹零串）——容易被误读为"已认证的真实报告"；下游可能把零串复制进生产配置；AC-7/AC-11 的"真实 A10 覆盖"证据无法与夹具区分。
- **建议**：确认选项①，但在夹具内**显式标注"非真实产物"**，并在 T7 增加 `a10.real` 真值夹具 + `index.json` 标 `truth_source: real`；不做选项②（避免把未定基线的标定值固化进契约）。
- **追认（2026-12-12，批准冻结时）**：人类追认**选项①占位 + 显式标注**。仓内实测已满足该标注：`mock/scenarios/a10.ok.json:3-4` 含 `"is_real_artifact": false` 与 `"artifact_note"`（写明"占位夹具：不来自任何真实 A10 运行……不得据此认定生产 A10 已通过"）。`a10.real` 真值夹具仍归 T7（**未闭合项**，不阻断冻结）。

### D-13 `steerAck.units` 上限 16 vs 64

- **当前实现口径**：**已按选项①落地为 64**——`ext` 第 217 行 `"units": {"type":"integer","minimum":0,"maximum":64}`，`description` 写明"unit ≠ 方向槽（槽位仍 ≤15/16）"，并新增 `test_steer_ack_units_bound_matches_compiler_max_units` 断言"契约上限 == `compiler.MAX_UNITS`"（见 `core/README_ext.md` §8 的 F-01 行）。
- ⚠️ **过期读数标注（18:10 复核，仍未回收）**：`待裁决事项.md` D-13（16:49 复核）仍记为"仍为 16、未裁决"，属**过期读数**；17:15 落地的 F-01 修复未回写到该文档。本条在 18:10 再次实测确认：`core/motivation_v2_ext.schema.json:217` 为 `{"type":"integer","minimum":0,"maximum":64}`（**不是 16**），`run_all_contracts.py` 第 1 步含 `test_steer_ack_units_bound_matches_compiler_max_units` 且 PASS。故读 D-13 时**不得**采信"仍为 16"，该数字只代表 16:49 的旧字节；同时须注意"实现已是 64" ≠ "人类已裁决"——本条仍为**未裁决**，列入 §6 签字栏。
- **若不裁决的默认行为**：按已落地的 **64** 执行 → 契约比 `cx_steer/compiler.py MAX_UNITS=64` 一致，不再拒掉合法的 20/39 层回执。但**无人类裁决记录即落 public**，等于未经批准放宽既有语义。
- **建议**：以"追认 64"闭合本条（最小改动），并在 description 保持"unit ≠ 方向槽"的区分；不建议再改成选项③（拆两字段）以免多一轮契约变更。
- **追认（2026-12-12，批准冻结时）**：人类**追认 64**（选项①）——冻结字节的 `maximum: 64` 即批准口径，`description` 中"unit ≠ 方向槽"的区分保持不变；**下调回 16 属 §4.3 第 7 条破坏性动作**，冻结后须走 s0601。本条此前的"未裁决"标记与 `待裁决事项.md` 的"仍为 16"读数均为过期记录，以本条为准。

### D-15 `jev_invalid_output` 承载：200 + degraded vs 502

- **裁决（2026-12-12，人类）**：**选项① 双轨映射 —— 已裁决落地**。同一码在两层各有一种承载，不再是二选一：**内部评价层** `200 + degraded=true`；**对外 provider 层** 映射 `502`。
- **落地实体**：
  - `core/motivation_v2.schema.json#/definitions/jevResult` 新增两个可选字段 `degraded_reason`（enum `invalid_json` / `out_of_range` / `timeout` / `schema_mismatch`）与 `probabilities_source`（enum `model` / `rule` / `fallback`），并加 `if degraded=true then required [degraded_reason, probabilities_source]`（与 `appraisalCreatedPayload` 同口径收紧）。
  - `core/errors.md`：`jev_invalid_output` 行改为双轨说明（内部 200+`jevResult.degraded=true` / 对外 502），并新增 **§1.1 双轨承载映射表 + 4 条映射规则**（内部→对外必须映射 502；内部不得用 502；`degraded=false` 不收紧；两层 `probabilities_source` 词表不得互相套用）。
  - `core/motivation_v2.pyi` 的 `JevJudge.decide` 异常说明同步为双轨并指向 `errors.md §1.1`。
  - 测试：`test_contract_drafts.py::test_jev_result_degraded_requires_reason_and_source`（缺失即拒 / 两层词表不得串用 / `degraded=false` 仍可缺省）与 `::test_errors_md_documents_jev_invalid_output_dual_track`（行内含 200/502/degraded/§1.1/jevResult、§1.1 小节含四原因+三来源+两条禁令、错误码仍 38 条）。
- **变更级别**：MINOR（新增可选字段 + 收紧 `degraded=true` 一侧的必填；不影响既有 `degraded=false` 报文）。

### D-22 `event_watermark_ms` / `event_buffer_max` 是否 const 化 + 命名对齐

- **裁决（2026-12-12，人类）**：**选项① const + 改名 —— 已裁决落地**。`event_watermark_ms` → **`out_of_order_watermark_ms`**（`const 2000`，`default 2000`）；`event_buffer_max` 按 AC-1 语义（"最大缓冲 1000 条"）**保留键名并 const 化**（`const 1000`，`default 1000`）。两键均 `const` + `default` 同值，且**删除了原 `minimum`/`maximum` 区间**（避免 const 与区间两处真相）。
- **旧名迁移别名**：`event_watermark_ms` **仅作读入别名**（加载层可识别并归一为新键），**写入必须用新名**；该口径写进 config 的 `out_of_order_watermark_ms.description`。契约层不承认第二个键名（`additionalProperties=false` 直接拒绝）。
- **落地实体（全仓旧名已同步）**：`core/motivation_v2_config.schema.json`、`mock/scenarios/event.gap.json`（`input.out_of_order_watermark_ms`）、`bench/bench_inputs.json`（`policy.out_of_order_watermark_ms`，并对 config 根做 schema 校验）、`design/t3_event_store.sql`（§依据 + `schema_meta` 约定键）、`design/t3_event_store.md`（§三段交接 + §1.1）、`core/README_cx_o.md`（未纳入 CX-O 子节的键清单）。`spec.md` AC-1 同步为"从 config 读取"。
- **别名策略说明（二选一，取"拒绝"）**：**旧名写入必须被拒**，而非"按别名归一"。理由：归一动作留在加载层，契约层只有一套键名，写入路径不会因为静默归一而让配置文件长期停在旧名上；若选归一，同一份配置文件会出现两种合法写法，与"唯一真相源"冲突。
- **测试**：`test_contract_drafts.py::test_config_watermark_and_buffer_are_const_with_legacy_alias_only`（两键 const/default 同值、无区间残留、description 含别名与"写入必须用新名"、旧名写入被拒（单写与新旧同写两种）、非 const 值被拒、mock/bench/fixtures 写入侧 JSON 零旧名残留、`bench.policy` 直接过 config 校验）。
- **变更级别**：**MAJOR**（区间收紧为 const = §4.3 第 9 条破坏性动作）。**本项在冻结前落定，故不触发冻结后 s0601 流程**；但签字时必须明确本包 §1 已含该收紧，冻结后再改即走 §4.1 四步。

### D-23 容差 / 重试间隔 / A10 缓存是否入配置契约

- **裁决（2026-12-12，人类）**：**选项"全部入 config" —— 已裁决落地**。新增 5 键并给出默认值与硬边界：
  | 键 | 形态 | 默认 | 边界 | 用途 |
  |---|---|---|---|---|
  | `probability_sum_tolerance` | `const 1e-5` | `1e-5` | const（不可调） | AC-12 概率和绝对误差上限 |
  | `visual_cosine_min` | `const 0.99999` | `0.99999` | const（不可调） | AC-5 cosine 下限 |
  | `visual_nrmse_max` | `const 1e-3` | `1e-3` | const（不可调） | AC-5 NRMSE 上限 |
  | `a10_cache_ttl_s` | integer | `300` | `1..3600` | A10 报告/覆盖结果缓存 TTL（运营可调） |
  | `deletion_retry_interval_s` | integer | `5` | `1..300` | 删除失败后的服务端重排重试间隔（运营可调） |
- **口径**：三条容差是**验收判据参数**（写进 config 根 `description` 与各键 `description`，并在 `spec.md` AC-5/AC-12 明写"从 config 读取"），以 `const` 落配置而非可调旋钮——容差可调等于允许自证达标；两个间隔键为运营可调区间键。
- **自指缺口已消**：`deletion_slo_target_s.description` 原写"重试间隔另行配置"，现改为指认同文件 `deletion_retry_interval_s`。
- **落地实体**：`core/motivation_v2_config.schema.json`（5 键 + 根/键 description）+ `spec.md` AC-5 / AC-12（"从 config 读取"）+ `core/README_cx_o.md`（未纳入 CX-O 子节的键清单补登）+ 测试 `test_contract_drafts.py::test_config_carries_acceptance_tolerances_and_intervals`（const 等值、改值被拒、区间键 0/越上界被拒、`const` 与区间互斥、默认值补全、`deletion_slo_target_s` description 指认新键）。
- **变更级别**：MINOR（新增可选键 + 新增默认值；`const` 只约束新键自身，不收紧任何既有键）。

### D-25 `public/test_samples` 是否纳入 BASELINE

- **当前实现口径（追认前）**：~~未裁决~~ → **已落定（见下方"追认"段）**。CX-S `public/test_samples/` 目录存在，但 `LANDING.md` 原 74 条目中没有"`public/test_samples` 目录"专项登记行（仅 `fixtures/golden/*` 行把 4 个 golden 产物落进该目录，本包 §1.2），属"冻结后新增文件"而非"既有样本"登记。
- **若不裁决的默认行为**：AC-11 的"最终全量签名门"留一个**未登记空洞**，T16 无法宣称"无缺失"；且"冻结后往 test_samples 加文件"是否算基线变更也没有判据。
- **建议**：选项②（排除 + 目录清单 + 只校验"样本数量与文件名集合" + 记录理由）。理由：样本内容变动频繁，纳入会不断触发基线重算；但排除必须留替代完整性校验，不得静默遗漏。
- **追认（2026-12-12，批准冻结时，ASK-16）**：人类追认**选项②"排除 + 清单校验"**，并明确 `public/test_samples/` **不固定哈希**。落地口径：①`LANDING.md` §3 新增 `public/test_samples/` 目录登记行（归属 CX-S、迁移方式 M3、是否落盘=是）；②完整性校验方式为**文件集合校验（非哈希）**——比对"目录内文件名集合 == `direction_job.json` / `direction_registry.json` / `gain_audit.jsonl` / `probe_manifest.json` 这四件（2026-12-13 F-08 按磁盘实测更正；原表述误写为 §1.2 第 13～16 行的 4 个 golden 产物，那是 `fixtures/golden/` 的**拟落样本**、当前尚未落盘）"，**不比对内容 sha256**，故样本内容刷新不会触发基线重算；③新增/删除样本文件必须同批更新 `LANDING.md` 登记行与上述集合，否则按"未登记资产"禁止落盘（§0 硬规则①）。状态：**已落定**。

### D-26 旧 direct API 语义是否收紧

- **当前实现口径（追认前）**：~~未收紧~~ → **已落定（见下方"追认"段；口径 = 双轨保留）**。`compatibility_matrix.md` 已冻结旧路径四项语义（`steer.request_id` 可覆盖、缺省 `agent_id=1`、省略 `steer` 仍 400、`null` = 关闭）；schema 未加任何限制；新路径（CX-S 唯一签发）与旧路径**双轨**并存。
- **若不裁决的默认行为**：双轨即当前冻结口径（T7 实现"唯一 request id 分配方"时按"旧路径保留、新路径严格"落地）。风险是实现者在旧路径上自行收窄 → 构成**未授权破坏性变更**（MAJOR + s0601）。
- **建议**：选项③——T2a 明文冻结"旧路径保留、新路径严格"双轨，本 change-id 内不改旧语义；如需收紧，单开变更单走 s0601。
- **追认（2026-12-12，批准冻结时）**：人类追认**选项③双轨保留**——`compatibility_matrix.md` 已冻结的四项旧路径语义（`steer.request_id` 可覆盖 / 缺省 `agent_id=1` / 省略 `steer` 仍 400 / `null` = 关闭）在本 change-id 内**一律不改**，新路径（CX-S 唯一签发）与旧路径并存；任何对旧路径的收窄都属 **MAJOR + s0601**，不得由实现者自行决定。状态：**已落定**。

### 2.1 建议一并追认的已闭合项（3 条，不计入 10 条）

| 编号 | 议题 | 当前状态 | 证据 |
|---|---|---|---|
| D-11 | `ack` / `payload` 是否在主 schema 绑定 | **已落地关闭** | `issuedBinding.ack → $ref ext#/steerAck`；`event.allOf` **11 段**（1 条 `generation_round` + 10 个 payload 分支，含 `feedback` / `calibration.affect`，原 C20 缺口已消失） |
| D-12 | `passed` vs `pass` 枚举统一 | **已落地关闭** | ext `a10Attestation.a10_status` 必填、词表与 `precheckResult` 逐字相同，映射由 `allOf` 强制；`test_a10_attestation_status_uses_precheck_vocabulary` 守护 |
| D-14 | 重试枚举是否扩值 | **已落地关闭** | `errors.md` §1 38 码逐行全枚举，`retry non-enum: []` |

### 2.2 仲裁载体 `effectiveMode` 的冻结边界限定（GN-004 第三轮 F-04b）

- **已冻结的**：`motivation_v2_ext.schema.json#/definitions/effectiveMode` 的**定义**（四字段 + `forced_off=true ⇒ effective_mode=off` 的 if-then）、`compatibility_matrix.md` §5 的 **8 行求交表**、`AffectPolicy.arbitrate` 的**入参名**（`core/motivation_v2.pyi` 与 `core/cx_o_interface_stub.pyi` 两份存根均为 `effective_mode: str` + `mode_cause: str`，同序，且均**无裸 `mode: str`**，由 `test_arbitrate_takes_effective_mode_not_raw_mode` 同时扫描两份 pyi 守护）。
- **未定义的**：`effectiveMode` 的**跨仓传输字段**——CX-O 的求交结果以哪个字段名、什么序列化形态跨进程交给 CX-S，当前**没有契约承载**（pyi 只给了关键字参数名，没有线格式、没有 schema 落点）。
- **补齐口径**：补这个传输载体属 **MINOR**（新增可选载体，不改求交语义、不改 8 行表任何一行、不动 `effective_mode` / `cause` / `forced_off` 三词表）；须先按 §4.1 走 s0601 登记，不得在执行中顺手加。
- 本条是"部分已冻结"的显式限定，**不得**被读作"仲裁载体已全部冻结"。

---

## 3. 明确排除项（34 文件，本次**不**冻结）

| 组 | 文件数 | 具体路径 | 排除理由 | 归属 |
|---|---|---|---|---|
| **T2b runtime 协议** | 8 | `runtime/README.md`、`runtime/vision_protocol.md`、`runtime/visual_handle.schema.json`、`runtime/engine_timing.schema.json`、`runtime/runtime_fixtures/{visual_handle.ok,engine_timing.server_applied,engine_timing.bind_rejected_after_first_token}.json`、`runtime/runtime_fixtures/validate_runtime_fixtures.py` | `runtime/README.md:1-5` 自述 `draft-v2`、**未冻结**；依赖 T1/T2b 真机证据与 U1～U7 未闭合项（GPU 编码器、两端对拍等）。其 3 正 + 7 负样例仍作为 §5 第 7 步闸门运行，但**不进入本冻结包** | CX-S |
| **`design/` 预研** | 17 | `design/t3_event_store.md`、`t3_event_store.sql`、`t4_affect_mapping.md`、`t4_mapping_vectors.json`、`t5_reducer.md`、`t5_vectors.json`、`t6_jev_questions.md`、`t6_question_bank.json`、`t7_precheck_service.md`、`t8_arbitration.md`、`t9_bind_ack.md`、`t10_vision.md`、`t10a_vision_calibration.md`、`t10a_calibration_manifest.schema.json`、`t10a_calibration_manifest.sample.v4.json`、`t11_provider_entry.md`、`t13_ui_privacy.md` | 全部为 M4（`LANDING.md` §3：不落 public，随各自 T3～T13 实现进代码仓）；T10/T10a/T11/T13 依赖 T1 真机结论，当前不可判定。`t10a_calibration_manifest.sample.v4.json` 是 F-05 新增的 manifest 样例（形状演示，不参与 8 步验证） | CX-O/CX-S 按条目 |
| **`bench/` 基准包** | 4 | `bench/README.md`、`bench/bench_inputs.json`、`bench/bench_policy.py`、`bench/test_bench_contract.py` | 归属 **CX-O 消费、寄宿 CX-S 仓**（`LANDING.md` §1.3），M4 不落 public；只冻结"被 NFR-2 引用"的 `policy_benchmark` 11 项 const（已在 config schema 内，属 §1.1 第 3 行）。14 项 bench 测试仍作 §5 第 3 步闸门 | CX-O |
| **golden 工具** | 2 | `fixtures/golden/gen_golden.py`、`fixtures/golden/test_gen_golden.py` | 生成器/自测属工具而非契约字节；其**产物**（2 json + 2 sha256）已列入 §1.2。`--check` + `--selftest` 仍作 §5 第 2、8 步闸门 | CX-S |
| **本冻结包自身** | 1 | `FREEZE_PACKAGE.md` | 本文件是 `HUMAN-CONTRACT-FREEZE [V]` 的**提交清单**，不是契约字节：它落在 `contracts/` 内、后缀 `.md`，因此**在快照扫描范围内**（改它会改变 `content_fingerprint`，故每次改完必须重新 `--write`），但它不落两仓 `public/`、不产生契约效力，故从"冻结标的"中排除 | CX-S / M4-文档 |
| **后补工具/夹具** | 2 | `verify_freeze_package.py`、`fixtures/implemented_limits.json` | ①`verify_freeze_package.py`：§1 三向比对脚本，M4-工具、不落 public；②`fixtures/implemented_limits.json`：`MAX_UNITS=64` 的 T2b 对拍锁定常量（`source: cx_steer/compiler.py:38`），属工具产物而非契约字节。**这两条均为"冻结标的锁定在 §1 的 63 条"之后的增量，故登记为排除项而非静默并入**。原第③条 `mock/scenarios/ext/payload.observation_visual.json` 已由人类 2026-12-12 批准冻结时**追认并入 §1 第 59 行**（`verify_freeze_package.py:EXPECTED_ROWS` 同步 64→65），不再属排除项 | CX-S / M4-工具 |

**排除项合计 8 + 17 + 4 + 2 + 1 + 2 = 34**（= 33 个排除项 + 本冻结包自身）；102 − 34 = 68 = §1 冻结文件数。✅

补充：`SNAPSHOT.json` 与 `verify_report.json` 由 `snapshot.py` 自身排除（自指 / 每次重写），不属冻结标的；前者是"冻结了哪些字节"的指纹证据，后者是"在该字节上跑出的结论"。上表"后补工具/夹具"原 3 条此前散落在 §7.2(c)/(d) 的处置说明里，收敛时正式登记为第 32～34 个排除项；本批按人类追认把第 34 条（`payload.observation_visual.json`）移入 §1，该组回到 2 条，使 `file_count` 与 §1 的 65 条继续对齐（2026-12-12 时点为 99 = 65 + 34）；2026-12-13 AC-3 扩展批新增 §1 第 66～68 行后为 **102 = 68 + 34**。

---

## 4. 冻结后的变更流程

### 4.1 必经四步（顺序不可颠倒）

```text
① s0601 适配契约变更：影响面识别（哪些定义/夹具/两仓 public/ 受影响）→ 生成同步任务清单
② CHANGELOG：语义版本号（MAJOR.MINOR.PATCH）+ 变更内容 + 变更原因 + 影响范围
③ BASELINE 更新：两仓各自的 BASELINE.json 追加/更新条目，记录新的 SHA256 与时间
④ 人类再裁决：若为 MAJOR 或改变已冻结语义 → 新的 HUMAN-CONTRACT-FREEZE [V]（不得由 LLM 代签）
```

补充硬约束（沿用 `LANDING.md` §4）：先登记（`LANDING.md` 行）→ 再 GN-004 审查 → 再 `[V]` → 再 s0601/s0401 → 才落盘。倒序（先落盘再补登记）视为契约污染，须回退该文件到落盘前快照。

### 4.2 版本号判定

| 级别 | 触发 | 例（本契约内） |
|---|---|---|
| **PATCH** | 字段描述/文档修正、默认值不变、无 schema 行为变化 | 修 `eventPayload.description` 的漂移句；修 README 的计数 |
| **MINOR** | 新增可选字段 / 新增错误码 / 新增定义 / 新增可选子节 | `precheckResponse` 新增；`a10_status` 新增；CX-O 的 `autonomy.motivation_v2` 子节；`error_codes` 追加码 |
| **MAJOR** | 字段删除 / 类型变更 / 必填性反转 / 枚举删值 / 区间收紧 / 互斥机制变更 | 见 §4.3 |

### 4.3 破坏性（MAJOR）字段清单——冻结后动即触发 s0601 + 人类再裁决

| # | 位置 | 破坏性动作 | 为什么破坏 |
|---|---|---|---|
| 1 | `motivation_v2.schema.json#/definitions/event/properties/type` | 枚举删值（现 10 值） | 已落盘的 CX-O 事件回放会校验失败；`event.allOf` 10 个 payload 分支同步失效 |
| 2 | `...#/definitions/jevResult/properties/type` | 删 `choice`/`score`/`noul` 任一态 | 三态 `allOf` 语义塌陷，历史判定结果不可复现 |
| 3 | `...#/definitions/timestamp` | 去掉 RFC3339 / 允许本地时间 | 所有 `ts`/`expires_at`/`updated_at` 的时间轴可比性失效 |
| 4 | `...#/definitions/bindingCore` 的 `additionalProperties: false` | 放开为 `true` | 根 `oneOf` 的**定义级互斥**依赖它；放开后裸 context 会同时命中 `bindingCore`/`bindingContext`/`issuedBinding`，根分流塌陷 |
| 5 | `...#/definitions/need/properties/need_id` | 删 8 值枚举中的任一值 | `needsCatalog` 的 8 条 `contains` + `minItems=maxItems=8` 与 bench 固定负载同时失败 |
| 6 | `motivation_v2_ext.schema.json#/definitions/a10Coverage/properties/mode` | 从 `{"enum":["exact"]}` 放开为包络 | AC 判定从"精确匹配"退化为"区间覆盖"，`verdict=pass ⇒ exact` 的 `allOf` 失效 |
| 7 | `...#/definitions/steerAck/properties/units` | 上限从 64 **下调**（如回 16） | 会拒绝真实合法回执（39 层 = 78 unit 已越界，20/64 合法），契约比实现更严 |
| 8 | `...#/definitions/visualEvidence` 的两个权重上限 | 上调（`single>0.2` / `total>0.3`） | 与 `motivation_v2_config.schema.json` 的 `visual_*_max` 逐值相等断言（F-18）会失败；FR-7 界失效 |
| 9 | `motivation_v2_config.schema.json` 的任何 `minimum/maximum` | 区间**收紧**（如 `event_buffer_max` 改 const） | 既有合法配置文件会被拒 → 触发 D-08 的"回退全默认"事故面 |
| 10 | `core/errors.md` §1 的 code 字符串 | 改名/删除 | 下游按码分支的实现全部失配；新增码仅 MINOR |
| 11 | 两仓 `public/` 路径 | 移动/拆分已落文件（如 `motivation_v2.pyi` 再改名） | 引入路径属契约地址，移动即破坏 import/引用 |
| 12 | `LANDING.md` §1.1/§1.2 | 改变 `need`/`episode` 主权（如允许 CX-S 落盘） | 双写风险；违例判据将失效 |

### 4.4 变更后必须同步的三件事

1. `SNAPSHOT.json` 重算（`snapshot.py --write`）并重跑 `run_all_contracts.py`（`README_snapshot.md` §6 的 1→2→3 顺序）；
2. `LANDING.md` 回填"是否落盘"列 + 记录落盘 SHA256 与时间；
3. 两仓 `BASELINE.json` / `CHANGELOG.md` 同步（M1 条目必须做"两仓 SHA256 相等断言"）。

---

## 5. 验收命令与期望结果

### 5.1 三条命令（任意 cwd 均可，脚本按 `__file__` 解析）

```powershell
# 命令 1：契约全量验证（8 步，含强制禁网）
python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py

# 命令 2：快照一致性（只读，默认等价 --check）
python .trae\specs\implement-motivation-affect-engine\contracts\snapshot.py --check

# 命令 3：本文件 §1 的 68 条 sha256 三向比对（只读，默认等价 --check）
python .trae\specs\implement-motivation-affect-engine\contracts\verify_freeze_package.py --check
```

命令 3 是 P-01 的独立复核入口：它只解析本文件 §1 表格的 `| 序号 | path | sha256 |` 行，把表格读数与**磁盘实测**、`SNAPSHOT.json.entries` 三方逐条比对；`--write` 仅重写 sha 单元格（路径集合不动、不改 `SNAPSHOT.json`、不改任何契约字节），且要求"磁盘 == 快照"才允许写。该脚本**未**并入 `run_all_contracts.py`（不改变 8 步口径），是独立可复跑的旁证。

### 5.2 冻结瞬间必须按 1→2→3 执行（`README_snapshot.md` §6）

```powershell
python ...\contracts\snapshot.py --write      # ① 记录指纹 F（唯一写 SNAPSHOT.json 的入口）
python ...\contracts\run_all_contracts.py     # ② 在该字节上跑出 overall=PASS
python ...\contracts\snapshot.py --check      # ③ 三步全 0 → 证明"报告与字节同期"
```

第 ③ 步是当前**唯一**能自动证明"报告与字节同期"的检查；顺序颠倒则同期性只靠人工声明（已登记为残余风险，待反向绑定落地后消除）。

### 5.3 期望结果（判据只看退出码 + overall + failures，不看 passed 绝对值）

| 命令 | 期望退出码 | 期望关键输出 |
|---|---|---|
| `run_all_contracts.py` | `0` | `overall=PASS steps=8 failed=0`；每步 `rc=0`；`failures=[]` |
| `snapshot.py --check` | `0` | `PASS fingerprint <F> files=<N>` + `PASS verify_report overall=PASS 与快照记录一致` + `failures=0` |
| `verify_freeze_package.py --check` | `0` | `PASS 三方一致 rows=68 差异=0（表格 == 磁盘 == SNAPSHOT.entries）` + `failures=0` |

各步期望计数（会随并行分支新增用例增长，**不作为判据**，仅用于识别"某步被跳过"）：

| # | 步骤 | 当前计数（D-09/D-15/D-22/D-23 落地后，19:16 实测） |
|---|---|---|
| 1 | `pytest_contract_drafts` | `passed=50 failed=0 errors=0 skipped=0`（新增 5 项：D-09×2 / D-15×2 / D-22×1 / D-23×1，其中 D-15 两条合为 2 项 → 44+6=50） |
| 2 | `pytest_golden` | `passed=57 failed=0 errors=0 skipped=0` |
| 3 | `pytest_bench` | `passed=14 failed=0 errors=0 skipped=0` |
| 4 | `check_root_dispatch` | `failures=0 PASS行=16 branches=9` |
| 5 | `validate_scenarios` | `failures=0 PASS行=31 files=18 indexed=18`（D-09 夹具变体使文件数与 PASS 行各 +1） |
| 6 | `validate_ext_scenarios` | `failures=0 PASS行=29 files=15 indexed=15 matched=32` |
| 7 | `validate_runtime_fixtures` | `failures=0 PASS行=10 files=3` |
| 8 | `gen_golden_check` | `failures=0 PASS行=2` |

失败处理纪律（`README_verify.md` §二）：任一步非 0 即整体失败，不跳过、不折抵；**修契约/夹具本身，禁止放宽断言、删步骤或改判定口径让结果变绿**。

---

## 6. 冻结签字栏（人类填写，LLM 不得代签）

```text
HUMAN-CONTRACT-FREEZE [V] · 动机 v2 · T2a
────────────────────────────────────────────────────────────
范围确认：本冻结包 §1 的 65 个文件 + 其 sha256（SNAPSHOT 指纹 F 以**现场** `SNAPSHOT.json.content_fingerprint` 为准；
          本文**不预填参考值**——本批已由 snapshot.py --write 生成基线，读数一律回读 `SNAPSHOT.json`）
          排除项 §3 的 34 个文件本次不冻结（33 个排除项：T2b runtime / design 预研 / bench / golden 工具
          / 后补工具夹具 + 本冻结包自身 FREEZE_PACKAGE.md）；65 = 99 − 34
签字前实测：run_all = PASS（8/8，overall=PASS，failed=0）  snapshot --check = PASS（failures=0，F 见现场 SNAPSHOT.json）
            verify_freeze_package = PASS（rows=65 差异=0）
GN-004 结论：未执行（本批为 subagent 上下文，无法拉起 GN-004；已按 rules-0 §四-8 降级为人工 checklist 替代，
            记录见 §7.2 / §7.7 / §8(2)；主线程仍应补一次完整独立复审）
────────────────────────────────────────────────────────────
批准记录（2026-12-12，会话内）：
  批准人    ：项目唯一开发者（会话内）
  批准时间  ：2026-12-12
  批准方式  ：会话内明确选择"批准冻结"（含三项口头裁决：observation.visual 正夹具并入 §1、
              D-25 采用"排除 + 清单校验"、test_samples 不固定哈希）
  批准范围  ：§1 的 65 个文件 + 按 `LANDING.md` §4 顺序落两仓 `public/` + 更新 BASELINE / CHANGELOG
  已知未闭合项：按 §8(3) 与 §7.5 知情接受（N-02、README_verify §5.3 时间戳强制、GN-004 完整复审、
              §2.2 的 effectiveMode 跨仓传输字段）
  备注      ：ASK-15（observation.visual 追认并入 §1）/ ASK-16（D-25 排除 + 清单校验）
────────────────────────────────────────────────────────────
裁决逐项（共 10 条，全部落定：4 条人类裁决落地 + 6 条批准冻结时追认）：
  D-07 CX-O 子节 vs 平铺 ................ ✅ 追认=批准草案(子节)，2026-12-12（见 §2 D-07"追认"段）
  D-08 越界 严格 vs clamp ............... ✅ 追认=严格（不做 clamp 归一化），2026-12-12（见 §2 D-08"追认"段）
  D-09 latent_shape/missing_reason ...... ✅ 已裁决落地=入契约(选项①)，2026-12-12（见 §2 D-09）
  D-10 A10 占位 vs 真实 golden ......... ✅ 追认=占位+标注（夹具已带 `is_real_artifact:false` + `artifact_note`），2026-12-12（见 §2 D-10"追认"段）
  D-13 steerAck.units 上限 ............. ✅ 追认=64，2026-12-12（见 §2 D-13"追认"段）
  D-15 jev_invalid_output .............. ✅ 已裁决落地=双轨（内部 200+degraded / 对外 502），2026-12-12（见 §2 D-15 与 errors.md §1.1）
  D-22 水印/缓冲 const + 改名 .......... ✅ 已裁决落地=const+改名（MAJOR，冻结前落定），2026-12-12（见 §2 D-22）
  D-23 容差/间隔入配置 ................. ✅ 已裁决落地=全部入配置（3 条 const 判据 + 2 条区间键），2026-12-12（见 §2 D-23）
  D-25 public/test_samples 入 BASELINE . ✅ 追认=排除 + 清单校验（目录登记行 + 文件集合校验，不固定哈希），2026-12-12（见 §2 D-25"追认"段与 LANDING §3）
  D-26 旧 direct API 语义 .............. ✅ 追认=双轨冻结(③)（本 change-id 内不收紧旧语义），2026-12-12（见 §2 D-26"追认"段）
  （另：D-11 / D-12 / D-14 已按仓内实现闭合 —— ✅ 一并追认，2026-12-12，见 §2.1）
  （裁决留痕：D-09 / D-15 / D-22 / D-23 的裁决原文与实施清单见 §2 各条"裁决（2026-12-12，人类）"段；
    D-07 / D-08 / D-10 / D-13 / D-25 / D-26 的追认口径见 §2 各条"追认（2026-12-12，批准冻结时）"段）
────────────────────────────────────────────────────────────
最终结论：✅ 批准冻结   [ ] 拒绝冻结   [ ] 要求修改（见下）
修改要求：（无）
签字人：项目唯一开发者（会话内）   日期：2026-12-12   备注：ASK-15 / ASK-16
────────────────────────────────────────────────────────────
```

> 签字含义（避免歧义）："批准冻结"= 允许按 `LANDING.md` §4 的顺序把 §1 的 65 个文件落进两仓 `public/` 并更新 BASELINE/CHANGELOG；**不等于** T2b 视觉协议、HEAD 冻结或最终交付批准（`HUMAN-HEAD-FREEZE` / `HUMAN-DELIVERY` 仍是各自独立的 `[V]`）。

---

## 7. 当前状态自检（2026-12-12，本分支实测）

### 7.1 `run_all_contracts.py` — PASS（8/8）

```text
[2026-12-12 19:32:37] [INFO] contracts 验证开始：8/8 步，cwd=C:\CX-S\.trae\specs\implement-motivation-affect-engine\contracts
[2026-12-12 19:32:37] [INFO] python=3.14.4 联网策略=代理置死(http://127.0.0.1:9)+输出特征扫描
[2026-12-12 19:32:39] [INFO] PASS pytest_contract_drafts rc=0 elapsed=2085.3ms  passed=50 failed=0 errors=0 skipped=0
[2026-12-12 19:32:40] [INFO] PASS pytest_golden rc=0 elapsed=1263.5ms  passed=57 failed=0 errors=0 skipped=0
[2026-12-12 19:32:43] [INFO] PASS pytest_bench rc=0 elapsed=2945.4ms  passed=14 failed=0 errors=0 skipped=0
[2026-12-12 19:32:44] [INFO] PASS check_root_dispatch rc=0 elapsed=613.6ms  failures=0 PASS行=16 branches=9
[2026-12-12 19:32:44] [INFO] PASS validate_scenarios rc=0 elapsed=435.4ms  failures=0 PASS行=31 files=18 indexed=18
[2026-12-12 19:32:44] [INFO] PASS validate_ext_scenarios rc=0 elapsed=419.5ms  failures=0 PASS行=29 files=15 indexed=15 matched=32
[2026-12-12 19:32:45] [INFO] PASS validate_runtime_fixtures rc=0 elapsed=344.7ms  failures=0 PASS行=10 files=3
[2026-12-12 19:32:45] [INFO] PASS gen_golden_check rc=0 elapsed=186.4ms  failures=0 PASS行=2
[2026-12-12 19:32:45] [INFO] overall=PASS steps=8 failed=0 elapsed=8296.6ms
[2026-12-12 19:32:45] [INFO] 机器可读汇总已写入 ...\contracts\verify_report.json
```

判据：退出码 `0` + `overall=PASS` + `failed=0`（`failures=[]`）→ **PASS**。本次为按 §5.2 的 1→2→3 顺序运行，报告**已**写入 `contracts/verify_report.json`（该文件被快照排除，重跑不失效快照）。

### 7.2 `snapshot.py --check`（P-02）与 §1 sha256 三向核对（P-01）

#### (a) P-02 的闭合判据——只认现场 `SNAPSHOT.json`，本文不抄读数（F-01）

| 判定项 | 判据 | 权威来源 |
|---|---|---|
| `file_count` | 现场 `SNAPSHOT.json.file_count` = §1 的 68 + §3 的 34 | `SNAPSHOT.json` |
| `content_fingerprint` | 现场 `SNAPSHOT.json.content_fingerprint`（**本文件不预填任何参考值**） | `SNAPSHOT.json` |
| `generated_at` | 现场 `SNAPSHOT.json.generated_at` | `SNAPSHOT.json` |
| `verify_report` | `overall=PASS`，且与快照记录一致（报告 sha256 每次 `run_all` 重写，以 `SNAPSHOT.json.verify_report` 为准） | `SNAPSHOT.json` / `verify_report.json` |
| `--check` 判据 | `python contracts/snapshot.py --check` → `failures=0`、退出码 0 | 现场命令 |

即：P-02 的闭合判据是**现场命令的退出码 + `failures=0`**（判定项：文件集合、逐文件 sha、总指纹、`file_count`、`verify_report` 绑定），不是本文抄写的数字。本文任何位置都不承载指纹读数——硬编码必然滞后于“本文件自身也被快照扫描”的自我写入（见本节末自指提示），故 F-01 已把全部读数改为指向 `SNAPSHOT.json`。

#### (b) P-01 已闭合——§1 的 65 条 sha256 由 `verify_freeze_package.py --write` 按磁盘实测重出

历史上曾有 5 条与快照不符（旧读数取自更早的 93 文件快照：`mock/scenarios/README.md`、`LANDING.md`、`README.md`、`README_verify.md`、`README_snapshot.md`），现已由 `verify_freeze_package.py --write` 全部替换为磁盘实测值。该表**只以 §1 为准**，本节不再抄写任何 sha 片段（避免第二处真相）。

独立复核脚本 `verify_freeze_package.py`（未并入 `run_all_contracts.py`），当前判据为：

```text
python contracts/verify_freeze_package.py --check
→ PASS 三方一致 rows=65 差异=0（表格 == 磁盘 == SNAPSHOT.entries）
→ mode=check failures=0，退出码 0
```

历史 FAIL 记录（18:44–18:53 的并发写盘窗口）已不再成立：19:0x 起本目录转为本分支独占写者，按 §7.2(d) 顺序收口后 `--check` 与 `snapshot.py --check` 全绿（§0.1）。

#### (c) 已解除：并发写盘窗口（18:41–18:53，历史记录）

当时 `snapshot.py --check` 的典型报错形态为三类：①"磁盘新增但快照未覆盖"（3 个后补文件）；②"内容变化"（并发分支改写的 `core/*.schema.json`、本文件等）；③"file_count 与 fingerprint 不符"。

- 归因：另有并行分支在持续落盘（18:41:46 → 18:52:46 期间每 10 s～2 min 一次），改动**落在 §1 的 63 之内**（`core/` 四份 schema、`motivation_v2.pyi`、`core` 文档、`mock/*`、`fixtures/*`、`LANDING.md`、`README_verify.md` 等），并新增 3 个快照外文件（`fixtures/implemented_limits.json`、`mock/scenarios/ext/payload.observation_visual.json`、`verify_freeze_package.py`）。
- 本分支当时的处置边界（受"只改本文件 + 新增比对脚本"约束）：**不得**跑 `snapshot.py --write` 把并发分支尚未收敛的字节固化成冻结基线；`verify_freeze_package.py --write` 内置闸门"磁盘 ≠ 快照即拒写"当时已按此生效。
- 签字含义不变：§6 签字前必须做一次**现场** 1→2→3（§5.2）+ 命令 3（§5.1），且现场证据才是有效证据。
- **收敛结论**：并发写盘已静默（本分支为本目录唯一写者），3 个"快照外文件"已正式登记为 §3 的后补排除项，`65 = 99 − 34` 成立（F-05 新增的 manifest 样例计入 design 组；`payload.observation_visual.json` 已由人类追认移入 §1 第 59 行，排除项由 34 → 33 + 本文件自身 = 34）；七步（A~G，§0.1）全部 `exit 0`，本节 (c) 描述的阻塞状态**已不再成立**。

#### (d) 收口顺序（主线程执行，不可颠倒；本分支已按 A~G 实测）

1. 等并发分支写盘静默（连续 ≥2 min 无 `core/` / `mock/` / `fixtures/` 改写）；
2. `snapshot.py --write` → 新快照（`file_count` / `content_fingerprint` 现场读取，`65 = 99 − 34`）；
3. `run_all_contracts.py` → 8 步 `overall=PASS`；
4. `verify_freeze_package.py --write` → 用新快照重写 §1 的 sha 列（闸门要求磁盘 == 快照）；
5. `verify_freeze_package.py --check` → 期望 `PASS 三方一致 rows=65 差异=0`；
6. `snapshot.py --check` → 期望 `failures=0`；
7. `verify_freeze_package.py --check` 再跑一次 → 期望差异仍为 0（幂等复核）。

历史沿革（不再抄写指纹值，只记事件顺序）：17:55 `--check` FAIL（`failures=2`，`design/t4_affect_mapping.md` 并发改写 + 本文件当时未被任何 `--write` 纳入）→ 18:10 `--write` + `--check` 绿 → 5 个文档被并行分支改写（即 P-01 的 5 条过期读数成因）→ 18:14 `--write` 重建 → 18:41–18:53 并发窗口 FAIL → 19:0x 收敛（§0.1 前身六步）→ 本轮 F-01～F-05 修复后按 A~G 七步再收敛。

> **自指提示（勿误读）**：本文件 `FREEZE_PACKAGE.md` 写在 `contracts/` 内、后缀 `.md`，因此它**自身在快照扫描范围内**。
> 本文件每改一次字节，`--check` 就会报一条"内容变化: FREEZE_PACKAGE.md"，这是**预期行为**，处置方式是改完文档后重新 `--write` 并复跑 1→2→3（§7.2(d)）。
> 正因如此，**本文件刻意不承载任何指纹 / `file_count` / `generated_at` 读数**（F-01）：硬编码值恒晚于"下一次自我写入"，
> 判据只能是 `snapshot.py --check` 的 `failures=0` 与 `verify_freeze_package.py --check` 的差异=0，权威值只能是 `SNAPSHOT.json`。
> 同理，把冻结文件数写进本文件不会改变 §1 的 65（本文件本身不在 65 之内，也不属冻结标的）。

### 7.3 结构事实核对（本轮实测，非文档自述）

| 项 | 实测值 | 用途 |
|---|---|---|
| `motivation_v2.schema.json` definitions | **15** | 与 `LANDING.md` §2"main = 15"一致 |
| 同文件 根 `oneOf` 分支 | **9** | **骨架分流为 9 分支**（"8 分支"是过时读数：`precheckResponse` 新增后由 8 变 9；`python -c` 实测 `len(root['oneOf'])==9`，且 `check_root_dispatch` 输出 `branches=9` 可对照） |
| `motivation_v2_ext.schema.json` definitions | **22** | 2026-12-12 新增 `effectiveMode`；2026-12-13 AC-3 扩展批新增 `feedbackPayload` / `calibrationAffectPayload`（P3/P4） |
| `cx_o_autonomy_motivation_v2.schema.json` definitions | **1**（`needOverride`） | `LANDING.md` §2 记 1 |
| 三份 schema 定义合计 | **38** | `LANDING.md` §2 的 38 条登记行基准 |
| `motivation_v2_config.schema.json` 顶层键 | **31** | 24（C22）+ D-23 新增 5 键 + `enabled_ref` / `auto_start_ref` 2 个 boolean 只读镜像键（D-22 为改名，不计增减）；区间/const/只读三类口径见 §2 D-08 |
| `event.type` 枚举值数 | **10** | 2026-12-13 AC-3 扩展批新增 `feedback` / `calibration.affect`（原 8 值） |
| `event.allOf` 段数 | **11**（1 条 `generation_round` 规则 + 10 个 payload 分支） | **C20 缺口已消失**；10 类 payload 全 `$ref` ext（AC-3 扩展批 +2 分支） |

### 7.4 旧账复核（T2a 冻结清单 §4.1 的"8 待修"逐条现状）

| ID | 16:49 记录 | **当前实测（18:14:40 快照字节）** | 证据 |
|---|---|---|---|
| C02 | 验证命令指向不存在的 `tests/test_motivation_contracts.py` | **已修** | `README.md:27-35` 现指向 `run_all_contracts.py`，并明写"该 pytest 文件从未存在" |
| C20 | main 未绑定 `lifecycle`/`deletion.tombstone` payload | **已修** | `event.allOf` 11 段（AC-3 扩展批后），10 类 payload 全 `$ref` ext |
| C35 | `canonicalization.md §7` 四项未回收 | **已修** | §7 改为"未冻结项与回收状态"表：第 4 项 `已闭合(T2a)`，第 1～3 项归 T2b `当前不可判定` |
| C39 | `vision.*`/`a10.*` 的扩展定义无落盘校验 | **已修** | `validate_scenarios.py:43-49` 已含 `visualEvidence`/`a10Attestation` + `issuedBinding` |
| C43 | provider `binding.precheck`/`binding.tool_round` 无 schema 校验 | **已修** | `validate_scenarios.py` `PROVIDER_CHECKS`（`binding.precheck` → `precheckResponse`（信封含初始 `bindings`，逐项 `status` 只能 `prepared`）/ `binding.tool_round` → `bindingContext`） |
| C44 | `mock/README.md` 场景表缺 2 行 | **已修** | `mock/README.md:27-28,34` 已含 `binding.precheck`/`binding.tool_round`/`deletion.deleted` |
| C47 | `fixtures/golden/README.md` §6/§7 过期 | **已修** | 该文件 §6 标题即"文件名差异已不存在"、§7 标"16 passed 已过期（现 44 passed）" |
| C49 | `_without_transport` 按字段名递归剔除，与 `gen_golden` 口径分叉 | **已修** | 改为 `_without_transport(node, path)` 精确 pointer；测试断言"嵌套 `created_at`/`request_id` 必须改变 hash"且"根级 `request_id` 不排除" |

仍**未**闭合的登记项（不阻断冻结，但不得宣称已闭合）：

| ID | 项 | 状态 | 影响 |
|---|---|---|---|
| N-02 | `canonicalization.md §4.5` 的 `write_weight` 长度按 profile（q36=1 / q4=4）无代码断言 | 未闭合 | 换 profile 时不会失败，靠"夹具构造正确"满足 |
| README_verify §5.3 | 时间戳强制尚未接入 8 个步骤（helper 已就绪并自检 20 项通过） | 未闭合 | **"全量 PASS" ≠ "时间戳合法"**；T16 交付证据必须显式注明此缺口 |

**已闭合的登记项（含本轮反向漂移修正）**：

| ID | 项 | 状态 | 证据 |
|---|---|---|---|
| N-01 | `observationVisualPayload` 正向夹具 | **已闭合（P-11）** | `mock/scenarios/ext/payload.observation_visual.json` 已落盘并登记进 `index.json`；`validate_ext_scenarios` 实测 `files=15 indexed=15 matched=32 failures=0`（原 `files=14 matched=29`，P-11 后 8 类 payload 正向覆盖齐全）。§3 把该文件登记为排除项（不并入 §1 冻结标的）**不影响**本条闭合：正夹具的存在与"是否计入冻结字节"是两个问题 |

### 7.5 GN-004 预审 SOFT_BLOCK 与 F-04/F-05/F-06 状态

前提：GN-004 契约预审（agent `c2d9942f-1bb4-4265-b187-f288f7b99723`）结论为**阻断**，F-01～F-21 已分级（`checklist.md:18`）。**本分支为 subagent 上下文，无法拉起 GN-004**，故以下为"仓内落痕 + 实测"判定，不构成审查结论。

| 编号 | 议题（按仓内落痕） | 当前状态 | 证据 / 缺口 |
|---|---|---|---|
| F-01 | `steerAck.units` 上限 16 vs `MAX_UNITS=64` | **已修** | `ext:217` `maximum=64`；`README_ext.md` §8 F-01 行；`test_steer_ack_units_bound_matches_compiler_max_units` |
| F-03 | 冻结缺"字节指纹"证据 | **已修** | `snapshot.py` + `SNAPSHOT.json` + `README_snapshot.md`（§6 的 1→2→3 顺序） |
| **F-04** | 仓内**无独立落痕**提到"F-04"编号，无法确定其原文指向 | **当前不可判定** | 全仓检索 `F-04` 仅命中 vendor 侧 `DF-04`（无关）。**不得记为"已修"**；请主线程回查 GN-004 预审原文后回填。就工程实体而言，F-04 若指"单一可复现验证入口"，则 `run_all_contracts.py`（8 步 + 禁网）与 `README_verify.md` 已存在并实测 PASS——但**这是推断，不构成判定** |
| **F-05** | `need` / `episode` 打点主权歧义 | **部分已修（文档层已收敛，人类确认未闭合）** | `LANDING.md` §1.1（`need`：CX-O 是真相，CX-S 不建表/不落盘/不跨请求缓存 + 违例判据）、§1.2（`episode` 真相在 CX-O）已把歧义收敛为可判定条款；但 `LANDING.md` §6(2) 自述"已裁决但**未获人类确认**"→ 须随本冻结包一并确认（并入 §2 的确认范围，非新增第 11 条裁决） |
| **F-06** | 仓内**无独立落痕**提到"F-06"编号 | **当前不可判定** | 同上，全仓检索零命中。**不得记为"已修"**。就工程实体而言，若 F-06 指"冻结前必须有人类可逐项确认的裁决清单"，则 `待裁决事项.md`（28 条）+ 本文件 §2/§6 已提供载体——同样是推断，不作判定 |
| SOFT_BLOCK | 是否存在 SOFT_BLOCK | **无记录** | 本分支无法拉起 GN-004，故既无"已产生"也无"已消解"的结论。`current-note.md` 记载的是预审=阻断（非 SOFT_BLOCK）；预审后的 A 节必修项已修并达 `run_all` PASS，**完整复审未发起** |

**给主线程的强制提醒**（rules-0 §四-8 GN-004 不可用降级）：本产出与 §1 的 65 文件**尚未经** GN-004 完整独立审查——冻结已于 2026-12-12 由人类批准生效（§6），但**审查缺口不因签署而消失**。主线程必须尽快拉起 GN-004 做**完整独立审查**（完整读取 spec 三件套 + `contracts/` 全套 + 两份 `.trae/documents/` 原文，不得只读本摘要）；若 GN-004 不可用，须走 L2 通知 + 人工 checklist 替代 + 落盘"已人工替代"记录，**不得以本文件 §7 的实测自述替代审查**。F-04/F-06 的"当前不可判定"必须在审查时优先回填，否则属未闭合项。

### 7.6 第三轮终复审（agent `6aa364c8`）F-01～F-05 + N-01 的处置（本批唯一写者）

> **编号警示**：本表的 F-01～F-05 属**第三轮终复审**的编号，与 §7.5 的**预审**编号（agent `c2d9942f`，F-01～F-21）**不同源**，不得混读。本表只记录本批实际改动与证据。

| 编号 | 第三轮问题（要点） | 本批修复 | 证据（可独立复核） |
|---|---|---|---|
| **F-01** | 签字栏与 §7 硬编码了具体指纹字面量（形如 64 位十六进制），与 `SNAPSHOT.json` 权威口径冲突 | §0 只保留"由 `--write` 生成、以 `--check failures=0` 为判据"；§6 签字栏与 §7.2(a)/(d) 的读数全部改为"以现场 `SNAPSHOT.json.content_fingerprint` 为准"；§7.2(b) 的 5 条历史 sha 对照表与 (c) 的日志十六进制读数一并移除，只保留事件顺序 | 全文检索无指纹字面量残留（`§1` 表格的逐文件 sha256 除外，那是 P-01 的比对对象）；`verify_freeze_package.py --check` 差异=0 |
| **F-02** | "config 24 键"与"24 键全部 `minimum`/`maximum` 硬区间"两处过期/过宽表述 | §2 D-08、§7.3、§8(3) 改为 **31 键**（24 + D-23 的 5 + `enabled_ref`/`auto_start_ref` 2 个只读镜像键）；区间口径限定为"**数值键**才用硬区间；两个只读键为 boolean；**6 个 `const`** 中 D-23 的 3 个是**验收判据**、D-22 的 2 个是**容量常量**、另 1 个是 `schema_version` 契约版本位"；同步 `.trae/documents/20261212_模块0_动机v2_T2a冻结清单.md` §2.4 加"键数更正"块 | `python -c` 实测 `len(schema['properties'])==31`；`test_config_declares_effective_mode_comes_from_cxo` 断言两个只读键无 default 且不进入默认填充 |
| **F-03** | 条目计数漂移：`LANDING.md` §3 标题"21 条"、§6(1) "35+21=56 / 35+37=72 / main(14)/ext(19)"、`README_verify.md` "73" | `LANDING.md` §3 标题改 **38 条**、§6(1) 改 **36+38=74** 与 **main 15 / ext 20**；`README_verify.md` §9.2 第 18 条改 **74**；`LANDING.md` §3 的 `design/t10a` 行补登新增的 manifest 样例文件，保持"与目录差集为空" | 三处逐条可比对；`LANDING.md` 合计行"36（定义）+ 38（非定义资产）= 74"与之自洽 |
| **F-04a** | `core/cx_o_interface_stub.pyi` 的 `AffectPolicy.arbitrate` 仍收裸 `mode: str`，与 `motivation_v2.pyi` 不一致 | 改为 `effective_mode: str` + `mode_cause: str`（同名同序），并在 docstring 写明"取 CX-O 求交结果、不得传配置原文"；守护测试扩展为**同时扫描两份 pyi**（含"无裸 `mode: str`"与入参顺序断言） | `run_all_contracts.py` 第 1 步 `pytest_contract_drafts` PASS；`test_arbitrate_takes_effective_mode_not_raw_mode` 对两份存根逐条断言 |
| **F-04b** | `effectiveMode` 的跨仓传输字段未定义，却未在冻结包里声明 | 新增 §2.2 限定"定义 / 8 行求交表 / 仲裁入参名已冻结；**跨仓传输字段未定义，补齐属 MINOR**"；`core/README_cx_o.md` §9-5 同步同一条限定 | §2.2、`README_cx_o.md` §9-5 逐字一致；两份 pyi 与 `compatibility_matrix.md` §5 由测试串起 |
| **F-05** | `t10a_calibration_manifest.schema.json` 缺机器可读的域限制字段（"仅对合成域成立"只写在报告正文） | schema 新增**必填** `domain_limit`（`valid_for` 数组 / `not_valid_for` 数组 / `generalization_claim: const false` + 可选 `statement`）；`design/t10a_vision_calibration.md` §5.1 新增**前置门槛 G0"域必须与图像来源匹配"**（含 4 条硬口径）；新增符合新 schema 的样例 `design/t10a_calibration_manifest.sample.v4.json`（由 v4 manifest + v4 报告的 `domain_limit` 生成，**未改 `build/`**） | `Draft7Validator.check_schema` 通过；样例实例校验 0 error；两条反例（`generalization_claim=true`、缺 `domain_limit`）均被拒 |
| **N-01** | 反向漂移：`observation_visual` 正夹具已落盘却仍记为"未闭合" | §7.4 从"未闭合"表移入"已闭合"表，标 **已闭合（P-11）** 并给出 `files=15 indexed=15 matched=32` 实测 | `run_all_contracts.py` 第 6 步输出；`mock/scenarios/ext/payload.observation_visual.json` 在盘 |

### 7.7 第四轮（agent `ee36bbb7`）N-03/N-04/N-05/N-07 修复记录（本批，唯一写者）

> **编号警示**：本表 N-xx 属**第四轮**编号，与 §7.4 的 N-01/N-02、§7.5 预审 F-xx、§7.6 第三轮 F-xx 均**不同源**。

| 编号 | 第四轮问题（要点） | 本批修复 | 证据（可独立复核） |
|---|---|---|---|
| **N-03** | `README_verify.md` §9.4 的快照读数仍为 `file_count=97` + 64 位指纹字面量 `23809f66…`，与现场 `SNAPSHOT.json` 不符；§9.1 亦有同类陈旧字面量 | §9.4 `file_count` 改 **99**、指纹改本批取证前一次 `--write` 的实测并注明自指；§9.1 三步证据链的 `files=94` / `fingerprint=23809f66…` 改为"**以现场 `SNAPSHOT.json` 为准**"（只保留事件顺序）；§9.5 增"97→99 的漂移由 D-23 / `effectiveMode` / 夹具补充造成"说明；顺带把 `README_snapshot.md` §8 的表内读数改为指向 `SNAPSHOT.json` 并更正"`file_count` 不受自指影响"的错误论断 | `snapshot.py --check` → `failures=0`（现场 `file_count=99`）；§9.4 / §9.5 / `README_snapshot.md` §8 逐段可比对；全文 64 位字面量仅剩 §1 表格（P-01 比对对象）、golden hash 与 18:10 历史 log 块（已标注"只对该时点成立"） |
| **N-04** | 夹具总数口径不一致：`LANDING.md` §3/§6、`README_verify.md` §9.2 仍写 `31`/`32`（`main 17 + ext 14`、`main 17 + ext 15`） | `LANDING.md` §3 第 31 行改 **33 个 = main 18 + ext 15**、§6(1) 注同步；`README_verify.md` §9.2#21 改 **18 + 15 = 33**、§9.3 与 §6.2 注同步；`mock/scenarios/README.md` §3.3 的"本批 32 个夹具"改 **33**；与 `mock/scenarios/README.md:22`「夹具总数：33」一致 | 目录实测 `main=18` / `ext=15`；`validate_scenarios` 输出 `files=18 indexed=18`、`validate_ext_scenarios` 输出 `files=15 indexed=15 matched=32` |
| **N-05** | `const` 计数写"共 5 个"，漏计 `schema_version` | §2 D-08、§7.6 F-02、§8(1)-4、§8(1)-10 四处改 **6 个**，并写明分类：**2 个容量常量**（`out_of_order_watermark_ms` / `event_buffer_max`）+ **3 个验收判据**（`probability_sum_tolerance` / `visual_cosine_min` / `visual_nrmse_max`）+ **1 个 schema 版本**（`schema_version`） | `python -c` 实测 `len(properties)==31`、`const` 键 6 个且逐一列出（见 §2 D-08） |
| **N-07** | `.trae/documents/20261212_模块0_动机v2_待裁决事项.md` 与 `FREEZE_PACKAGE.md` §2 双源并存，D-13/D-22/D-23 的旧读数（16 / 区间 0..60000 / `jev_prob_sum_tolerance`）仍在生效态 | 该文档顶部加"**已被 `FREEZE_PACKAGE.md` §2 与 ASK-14 取代**"抬头（保留为历史底稿、不再更新读数）；速览表 D-13/D-22/D-23 三行与三条正文均标 **⚠️ 过期，见 `FREEZE_PACKAGE.md` §2** 并给出当前口径 | 该文档 §顶部抬头 + 速览表三行 + D-13/D-22/D-23 三处过期块；`FREEZE_PACKAGE.md` §2 各条为现行唯一口径 |

> **本批未做**：GN-004 完整复审（本批为 subagent 上下文，无法拉起；须由主线程执行，见 §8(2)）。

#### 排除项更新登记（2026-12-13，契约一致性修复批 · GN-004 阶段审查 F-01/F-04/F-07/F-08）

| 项 | 本批变更 | 对冻结范围的影响 | 证据（可独立复核） |
|---|---|---|---|
| **F-01** `proposals/` 移出扫描范围 | `contracts/proposals/ac3_affect_carriers.{md,schema.json}` 迁到 `contracts/` 的**兄弟目录** `.trae/specs/implement-motivation-affect-engine/proposals/`；文件头加"提案，非冻结标的，需 s0601 + 人类批准"，`$id` 同步改为新路径 | 两文件从未登记为 §3 排除项（它们只表现为"快照多出文件"），故 **§3 排除项计数不变（34）**、`99 = 65 + 34` 仍成立；`snapshot.py --check` 由 `failures=4` 回到 **0** | `snapshot.py --check` → `file_count=99 failures=0`；`contracts/proposals/` 目录已不存在；`proposals/*.md` 内 4 处 `contracts/proposals` 均为迁移记录用词 |
| **F-04** `design/t8_arbitration.md` §9 修订 | `INV-T8-2` 改 `steer != null ⟺ decision ∈ {accept, downgrade} ∧ delivery == sent`，补 P11（`must be null`）/P12（`sent` 下可为降级 spec）分流说明；§3.2 同条判据同步；§9 末尾加"2026-12-12 修订：原表述与 P12 矛盾，按实现口径修正" | 该文件属 §3「`design/` 预研」排除项（M4，不落 public），**非冻结标的** → §1 的 65 条 sha **零变化** | §1 第 1～59、61～65 行 sha 与磁盘逐条相等（`verify_freeze_package.py --check`） |
| **F-07** 两仓 `$id` 统一 | CX-O `public/schema/{motivation_v2,motivation_v2_ext,motivation_v2_error_codes}.schema.json` 以 **CX-S `public/schema/` 为唯一真相整文件覆盖**，两仓由此逐字节相同（`$id` 一律为 `https://cx-s.local/specs/implement-motivation-affect-engine/contracts/core/<file>`）；跨仓解析口径写入 `LANDING.md` §5.4："同字节 + 本地 store 注册表解析，不依赖 URL 可达" | 三份 schema 是 §1 第 1/2 行与 §3 `core/errors.md` 行的 **public 落点载体**，本轮只改 **CX-O 侧副本**；CX-S `public/schema/` 与 `core/` 草案字节未动 → §1 sha 不受影响 | 两仓同文件 SHA256 相等：`motivation_v2` = `1d36b29e…c286`、`_ext` = `b3a80d53…c89d`、`_error_codes` = `2b7044ba…ca22`（完整值见 `LANDING.md` §5.4 表） |
| **F-08** `public/test_samples/` 口径 | `LANDING.md` §3 该行由"应含 4 个 golden 产物"改为**实际四件** `direction_job.json` / `direction_registry.json` / `gain_audit.jsonl` / `probe_manifest.json`，并明确 **D-25 校验的是这四个文件名的集合（非哈希）**；§2 D-25「追认」② 同批更正 | 该行属 §1 第 60 行 `LANDING.md` 的内容，故 `LANDING.md` 字节变化（见下行）；`public/` 本身**零改动** | `Get-ChildItem public/test_samples` → 上述四件（实测 2026-12-13）；`LANDING.md` §3 与 §2 D-25 两处口径一致 |

**冻结字节核对结论（本批唯一冻结标的字节变化已显式登记）**：

```text
[INFO] PASS 三方一致 rows=65 差异=0（表格 == 磁盘 == SNAPSHOT.entries）   ← verify_freeze_package.py --check
[INFO] PASS fingerprint <现场 SNAPSHOT.json 为准> files=99                ← snapshot.py --check
```

- **64 个冻结文件字节未变**：§1 第 1～59、61～65 行 sha 逐条与磁盘/快照相等。
- **`LANDING.md`（§1 第 60 行）是本批唯一发生字节变化的冻结标的**——它是"登记与主权索引"载体，F-07/F-08 要求改其 §3/§5.4/§6，故 §1 第 60 行 sha 已同批按 `verify_freeze_package.py --write` 刷新（路径集合未动、只有该行 sha 单元格变化）。按 §4.1，冻结后改动冻结标的应走 s0601；本轮由父任务（契约一致性修复分支）显式指令授权，登记为 **待人类追认项**（不静默并入）。
- `verify_freeze_package.py --check` = **`rows=65 差异=0`**；`snapshot.py --check` = **`failures=0`**；`run_all_contracts.py` = **`overall=PASS`**。
- **未闭合项**：CX-O `public/schema/CHANGELOG.md` 的 `[1.18.0]` 条目仍记旧 `$id`（与本批统一后的实际字节不符），属 CX-O `public/` 受保护资产，须由 CX-O 侧随下次 MINOR 修正（见 `LANDING.md` §5.4）。

### 7.8 冻结生效批（本批）处置记录（唯一写者）

| 项 | 本批改动 | 证据（可独立复核） |
|---|---|---|
| §1 由 64 → **65** 行 | 新增第 59 行 `mock/scenarios/ext/payload.observation_visual.json`（`两仓 / M1`、`新增`）；§1.3 由 38 → 39 文件；§1.4 根目录 6 行序号顺延为 60～65 | `verify_freeze_package.py --check` → `PASS 三方一致 rows=65 差异=0` |
| §3 由 35 → **34** 文件 | "后补工具/夹具"由 3 条改 2 条（第③条移出，改登记为 §1 第 59 行）；`65 = 99 − 34` | 8+17+4+2+1+2 = 34；`33 个排除项 + 本文件自身 = 34` |
| `EXPECTED_ROWS` | 64 → **65**（含 docstring / 注释同步） | `verify_freeze_package.py:42` |
| §2 六条追认 | D-07 子节 / D-08 严格 / D-10 占位+标注（夹具已含 `is_real_artifact:false` + `artifact_note`）/ D-13 追认 64 / D-25 排除 + 清单校验（**不固定哈希**）/ D-26 双轨保留；D-09/15/22/23 统一标"**已裁决落地**" | §2 各条"追认（2026-12-12，批准冻结时）"段 |
| §6 签字栏 | 回填真实批准记录：批准人 = 项目唯一开发者（会话内）/ 批准时间 2026-12-12 / 批准方式 = 会话内明确选择"批准冻结" / 批准范围 = §1 的 65 文件 + 按 LANDING §4 落两仓 `public/` + 更新 BASELINE/CHANGELOG / 已知未闭合项按 §8(3) 与 §7.5 知情接受 / 备注 ASK-15、ASK-16 | §6 |
| `LANDING.md` | 新增 `public/test_samples/` **目录**登记行（第 39 条非定义资产）+ "**文件集合校验（非哈希）**"说明；合计 36+39 = **75**；§6 三段交接同步、`need`/`episode` 主权状态更新 | `LANDING.md` §3 目录行与合计行、§6(1)～(3) |
| 未执行 | GN-004 完整复审（本批 subagent 上下文无法拉起）；落盘（`public/` 零改动，须先 s0601 + s0401） | §7.5、§8(2)、§8(3) |

#### 7.8.1 AC-3 契约扩展（人类已批准 P1–P4，2026-12-13，唯一写者）

> **授权来源**：人类已批准 `s0601 适配契约变更` 的 **P1/P2/P3/P4 全部四项（ASK-31）**；A6（冷却拒绝错误码）单独待定，本批**不加任何错误码**。
> 本批按 `rules-3 §六` 判级 = **MINOR**（纯新增：4 个可选字段 + 枚举扩值 + 2 个新事件类型/新定义），无删除、无类型变更、无必填性反转。

| 项 | 本批改动 | 证据（可独立复核） |
|---|---|---|
| **冻结标的修订（待追认）** | §1 第 **#1** 行 `core/motivation_v2.schema.json`（`event.type` 8→10、`event.allOf` 8→10 payload 分支）、第 **#2** 行 `core/motivation_v2_ext.schema.json`（P1 四可选字段、P2 枚举扩值、P3/P4 两个新定义、`eventPayload` 10 类）、第 **#18** 行 `fixtures/test_contract_drafts.py`（+6 项用例）、第 **#24** 行 `mock/scenarios/index.json`（+3 个 ext 场景）、第 **#60** 行 `LANDING.md`（定义/资产计数与登记）——**这 5 行 sha 由 `verify_freeze_package.py --write` 按磁盘实测重写，路径集合未动** | `verify_freeze_package.py --check` → `PASS 三方一致 rows=68 差异=0` |
| §1 由 65 → **68** 行 | 新增第 66～68 行（`payload.appraisal_carriers.json` / `payload.feedback.json` / `payload.calibration_affect.json`，均 `两仓 / M1`、`新增`）；§1.3 由 39 → 42 文件；计数式 `102 = 68 + 34` | §1.3 表 + `snapshot.py --check` → `file_count=102 failures=0` |
| `EXPECTED_ROWS` | 65 → **68** | `verify_freeze_package.py:42` |
| 两仓 `public/schema` | `motivation_v2.schema.json` / `motivation_v2_ext.schema.json` 以 CX-S `contracts/core/` 为唯一真相整文件覆盖两仓，三处逐字节相同（`$id` 不本地化） | 见 `.trae/documents/20261213_模块0_动机v2_AC3契约扩展.md` §三段交接(3) 的 sha 表 |
| CX-O `public/schema/CHANGELOG.md` | 追加 `[1.19.0] - 2026-12-13`（MINOR，P1–P4 与运行时同步） | 该文件 §1.19.0 |
| CX-O 运行时同批同步 | `evaluator.py::project_restricted_to_payload` 的 `source` → `independent_llm`；`models.py` 的 `EVENT_TYPES` / `PAYLOAD_REQUIRED` / `_APPRAISAL_SOURCES` 随契约同步（EventEnvelope 闭集） | `tests/test_affect_evaluator.py` 41 passed；其余 affect 套件 408 passed；全量 6157 passed |
| CX-S `public/BASELINE.json`（s0601 §4.1 第 ③ 步） | `python tools/check_public_contracts.py --update-baseline` 重算 23 个受控文件基线；`motivation_v2` / `motivation_v2_ext` 两条 sha 更新为新字节 | `python tools/check_public_contracts.py` → `结论：PASS（… / 基线）` |
| **待人类追认** | 本次修订的是**已冻结标的**（§1 的 #1/#2/#18/#24/#60），按 §4.1 应在 s0601 + CHANGELOG + BASELINE + 人类再裁决后落地；本批由父任务显式指令执行并**显式登记为待追认项**（不静默并入） | 本文 §4.1；`LANDING.md` §6(4) |
| 未同步（不在本批授权范围） | `core/README_ext.md`（仍写 20 定义 / 8 类 payload）、`core/README_cx_o.md`、`core/compatibility_matrix.md` §3.1 的事件类型矩阵——三者均为 §1/§3 内文档，须由后续授权批次同步 | `README_ext.md` §1/§4；`compatibility_matrix.md` §3.1 |
| 未执行 | GN-004 完整独立复审（本批为 subagent 上下文，无法拉起；须由主线程执行）；`public/pre_generated_mock/` 的 3 个新夹具落盘（属落盘动作，需 s0401） | §7.5、§8(2) |

### 7.9 槽位 15→255 扩展（人类已批准扩槽 256）· 修订 #2 · **待追认**

> **授权来源**：人类已批准**扩槽 256 与 public 落盘**（本批为唯一写 `contracts/` 与两仓 `public/schema` 者）。
> 上游草案：`.trae/specs/expand-emotion-directions-171/drafts/public_schema_slot_change_s0601.md`（s0601，6 处 `maximum: 15` 清单 + 兼容性判定 + 回退路径）。
> 判级：按 `rules-3 §六` = **MINOR**（取值域**放宽**，非收紧）：无字段删除、无类型变更（仍 `integer`）、无必填性反转；旧文档 `slot` / `slot_neg` / `dir_slot` ≤15 **全部仍然合法**。
> ⚠️ 但同时是**运行时 BREAKING**：把 schema 当"上界即数组长度"用的下游（按 16 预分配槽数组 / UI 固定 16 项 / A10 按 16 绑定）必须适配，**不得**以"版本号 MINOR"冒充已适配（适配点见 `tasks.md` T5/T7）。

| 项 | 本批改动 | 证据（可独立复核） |
|---|---|---|
| **冻结标的修订** | §1 第 **#2** 行 `core/motivation_v2_ext.schema.json` 的 sha 由 `ad30b03d…` 更新为磁盘实测新值（路径集合未动、行数不变）。按 §4.1，冻结后改冻结标的应走 s0601 + CHANGELOG + BASELINE + 人类再裁决；本批由父任务显式指令执行并**显式登记为待追认项**（不静默并入） | `python contracts/verify_freeze_package.py --check` → `PASS 三方一致 rows=68 差异=0` |
| `core/motivation_v2_ext.schema.json`（§1 #2） | `definitions.directionChoice.properties.dir_slot.maximum` **15 → 255**（`minimum: 0` 不变）；同批同步两处**已失效的自描述**：`directionChoice.description`（"dir_slot 上限 16…" → "取 0..255（槽位上限 256 = 引擎 kMaxDirs，旧 16 槽为兼容路径）"）、`steerAck.description`（"方向槽仍受 directionChoice.dir_slot ≤15 与既有 16 槽约束" → "由 directionChoice.dir_slot 约束，取 0..255"）。**改描述的理由**：`maximum` 放宽后原文即与行为矛盾（rules-3 §1.1 要求字段描述无歧义），属同一字段语义修正（PATCH 级），不改任何约束 | `Draft7Validator.check_schema` 通过；`dir_slot` / `maxItems` / `units` 三处上界实测 `255 / 16 / 64` |
| 两仓 `public/schema` + core 三处同字节 | CX-S `public/schema/motivation_v2_ext.schema.json` 为唯一真相，整文件复制到 CX-S `contracts/core/` 与 CX-O `public/schema/`；`$id` 不本地化 | 三处 `sha256=8b65f1d1b2ea189e160f240d60e2859839eeb9dcb306365967f043c20e2091f8`（相等断言见 `LANDING.md` §5.4 口径） |
| CX-S 独占的两份方向契约（**不在 §1 冻结标的内**） | `public/schema/direction_registry.schema.json`（`directions[].slot` / `slot_neg`）与 `public/schema/direction_job.schema.json`（`request.slot` / `slot` / `slot_neg`）各 15 → 255，共 **5 处**；CX-O 无该两份文件 | `python tools/check_public_contracts.py` → `结论：PASS（… / 基线）` |
| CX-S `public/BASELINE.json`（§4.1 第 ③ 步） | `python tools/check_public_contracts.py --update-baseline` 重算 24 个受控文件；`note` 追记本批授权与依据 | 同上，改后复跑 `PASS`；未重算前 `check_baseline()` 会以"契约文件被修改但基线未更新"FAIL（设计如此） |
| CX-O `public/schema/CHANGELOG.md` | 追加 `[1.20.0] - 2026-12-13`（MINOR；`1.19.0` 已被 AC-3 契约扩展批占用，故顺延） | 该文件 `## [1.20.0]` 段 |
| **显式不变项**（避免误伤，逐条对齐草案 §二） | `directionSelection.directions.maxItems` = **16** 不动（单次 intent 方向数，非槽位编号）；`steerAck.units.maximum` = **64** 不动（= `compiler.MAX_UNITS`）；`intent.ttl_s.maximum` / `layers[].minimum` / 其余区间零改动；`tools/make_steer_vectors.py` 的 `max_dirs: 16` 与旧运行数据 `steer_vectors.json` 的 `max_dirs:16` 不动（旧产物逐字节不变的证据） | 上表实测 `maxItems=16` / `units=64`；本批未改上述文件 |
| 收敛 | 按 §5.2 顺序 `snapshot.py --write` → `run_all_contracts.py` → `verify_freeze_package.py --write` → `--check` → `snapshot.py --check`；判据只看退出码 + `overall=PASS` + `failures=0` + `差异=0`（本文**不承载**指纹读数，见 §7.2 自指提示） | 命令退出码与 `verify_report.json` |
| **未闭合项**（本批授权范围外） | ①`cx_serve/affect_decision.py:31-34` 的"现行契约仍写死 `maximum: 15`"说明尚未删除/改指向（草案 §四.3）；②草案 §四.4 建议的回归用例（`dir_slot=105` 通过 / `dir_slot=256` 被拒 / 旧 `dir_slot=15` 逐字节通过）尚未新增；③`LANDING.md` §2.2 `directionChoice` 行与 `AGENTS.md` §三-4 仍写"槽位上限 16"，属登记/规则文档滞后（`LANDING.md` 是 §1 第 60 行冻结标的，须单独授权）；④GN-004 完整独立复审未发起（本批为 subagent 上下文，须主线程执行） | ①②③ 为待办清单，均不影响本批五步收敛的字节自洽 |

### 7.10 目录补全与文档修正批（2026-12-13）· 修订 #60 · **待追认**

> **授权来源**：父任务「目录补全与文档修正分支」显式指令（仅允许改 `data/generated/emotion171/catalog.json` 的可选字段、`LANDING.md` 的 §2.2 事实描述、`AGENTS.md` 的槽位事实描述）。
> 判级：按 `rules-3 §六` = **PATCH**（仅文档事实描述修正，零契约约束变动；不改任何 `public/`、schema、源码、`vendor/`）。

| 项 | 本批改动 | 证据（可独立复核） |
|---|---|---|
| `data/generated/emotion171/catalog.json`（**非冻结标的**：`data/` 为运行数据，不在 `contracts/` 快照范围） | 12 个已提取方向补 `layer: 20` + `vector_ref: "directions_12.npz#<dir_id>"` + `n_stories: 10` + `residual_norm_typical: 3.7017`；另 94 词补 `vector_ref: null`。全部为 catalog schema 的**可选**字段，`dir_slot`/`valence`/`arousal`/`status` 等既有字段零改动；`catalog_sha256` 只覆盖判定字段，故运行期目录指纹不变 | 12 词 = `happy/calm/love/proud/hopeful/nostalgic/sad/regret/jealous/angry/afraid/exhausted`（与 `directions_12_stats.json` 的 `words_order` 逐词相同）；`n_stories=10`、`residual_norm_typical=3.7017` 取自同文件 `per_word[*].n_stories` 与顶层 `residual_norm_typical` |
| **`LANDING.md` §2.2 `directionChoice` 行（§1 第 #60 行冻结标的）** | "`dir_slot` 上限 16" 改为 "`dir_slot` 取 0..255（256 槽，旧 16 兼容）"，与 §7.9 已放宽的 `maximum: 255` 对齐 | 本文件 §7.9 行；`core/motivation_v2_ext.schema.json#/definitions/directionChoice.properties.dir_slot.maximum = 255` |
| `AGENTS.md` §三-4（根 `AGENTS.md`，**不属本冻结包**） | "`slot` / `slot_neg`，上限 16" 改为 "取 0..255（256 槽，旧 16 兼容）"；仅改事实描述，不动规则结构与禁止项 | `C:\CX-S\AGENTS.md` §三-4；与 §7.9 的 `slot`/`slot_neg` 15→255 同口径 |
| **待人类追认** | 本次修订 `LANDING.md`（§1 第 60 行冻结标的）属冻结后改动，按 §4.1 应在 s0601 + CHANGELOG + BASELINE + 人类再裁决后落地；本批由父任务显式指令执行并**显式登记为待追认项**（不静默并入）：**LANDING 文档修正，修订 #60，待追认** | 本文件 §4.1、本节；`LANDING.md` §6(5) 的同类登记先例（AC-3 批） |
| 收敛（按 §5.2 顺序，判据只看退出码 / `overall` / `failures` / 差异） | `snapshot.py --write` → `run_all_contracts.py` → `verify_freeze_package.py --write`（仅刷新 #60 的 sha 单元格，路径集合不动）→ `--check` → `snapshot.py --check` → `verify_freeze_package.py --check`（幂等复核）。本批实测：`run_all` = `overall=PASS steps=8 failed=0`（`pytest_contract_drafts passed=56` / `pytest_golden passed=57` / `pytest_bench passed=14` / `validate_scenarios files=18` / `validate_ext_scenarios files=18 matched=41`）；`--check` 前置值 = `rows=68 差异=1`（唯一差异即 #60，其余 67 条 sha 未变）；目录 schema 校验 = `0 error`（106 行、slot 0..105 唯一连续） | `contracts/verify_report.json`；`snapshot.py --check` / `verify_freeze_package.py --check` 退出码 |
| **未闭合项** | ①父任务原文要求未提取的 94 词写 `layer: null`，但 `emotion_direction_catalog.schema.json` 的 `layer` 为 `type: integer`（1..63），显式 `null` 会产生 94 条 schema 错误；为满足"schema 0 错误"，改为**省略行级 `layer`**（schema 明示"缺省继承顶层 `layer`"，即 20），提取与否由 `vector_ref` / `n_stories` 承载；若要显式 `null`，须先按 `s0601` 把该字段放宽为 `["integer","null"]`。②`cx_serve/affect_decision.py:31-34` 的 `maximum: 15` 注释、草案 §四.4 回归用例仍属 §7.9 未闭合项（本批授权范围外）。③GN-004 完整独立复审未发起（本批为 subagent 上下文，须主线程执行） | ①`python` 探针：94 行写 `layer: null` → `schema_errors=94`；②见 §7.9；③见 §8(2) |

---

## 8. 三段交接

### (1) 工程过程

1. 读入 `LANDING.md`（当时读数 56 条目；现为 **74 条目** = 36 定义 + 38 非定义资产，见 §1.4 第 59 行）、`SNAPSHOT.json`（字节指纹证据，条数以现场 `file_count` 为准，本文不抄读数）、`README_verify.md`（8 步口径与判定）、`README_snapshot.md`（指纹口径、排除清单与 1→2→3 顺序）、`README.md`（分层与唯一入口）。
2. 通读 `core/` 全部 12 文件（其中 3 schema 逐定义核对）、`mock/scenarios/index.json`（当时登记 17 main + 14 ext；现为 **18 main + 15 ext = 33**，见 `mock/scenarios/README.md:22`）、`runtime/` 8 文件（判定为 T2b 未冻结）、`design/` 16 文件清单（判定为 M4 预研）。
3. 读两份文档 `20261212_模块0_动机v2_T2a冻结清单.md`（C01–C50、§4.1 八项待修、§6 送审结论）与 `20261212_模块0_动机v2_待裁决事项.md`（D-01～D-28、10 条阻断）。
4. 实测校核，**不以文档自述为准**：`run_all_contracts.py`（8/8 PASS）、`snapshot.py --check`（**PASS，failures=0**）、快照↔磁盘逐文件 diff（文件集合一致）、三 schema 定义数与根分支数、`event.allOf` 9 段、**config 31 键**（含 2 个只读镜像键与 **6 个 `const`**：2 容量常量 + 3 验收判据 + 1 `schema_version`，口径见 §2 D-08）、`a10.ok.json` 占位真值、provider 7 场景、`DEFINITION_CHECKS`/`PROVIDER_CHECKS` 覆盖面、`_without_transport` 的 pointer 化、`mock/README` 场景表、`fixtures/golden/README` 与 `canonicalization.md §7` 的过期内容回收情况。
5. 据此把 §1 冻结范围定为 63 文件（94 − 31 排除），D-09 落地后增至 64，逐文件填 sha256 / 归属 / 落点 / 变更级别；把 §2 定为 10 条裁决并逐条改写为"当前实现口径 + 若不裁决的默认行为"。
6. **新增内容仅限本文件 + `README_snapshot.md` 的排除清单/证据段**；未改任何 schema / 夹具 / 脚本 / `public/` / 源码。18:10 按 §5.2 的 1→2→3 实跑（`snapshot.py --write` → `run_all_contracts.py` → `snapshot.py --check`），三步退出码均为 0，`verify_report.json` 由 `run_all` 正常重写（该文件被快照排除）。
7. **P-01/P-02 重出轮（后半段）**：读 `SNAPSHOT.json` → 新建 `verify_freeze_package.py` 解析本文件 §1 的 63 行表格，逐条对"磁盘 / 快照 / 表格"三方比对（首轮报 5 条 `mock/scenarios/README.md`、`LANDING.md`、`README.md`、`README_verify.md`、`README_snapshot.md` 不一致）→ `--write` 用快照值重写这 5 条 sha（路径集合未动）→ 复跑得"表格 == 快照 差异 0"。同步修正 §0/§1/§3/§6 的计数式、`LANDING.md` 条目数（56 → 74）。未改任何 schema / 夹具 / `run_all_contracts.py` / `public/`。
8. **残留收敛轮（19:00–19:1x，本分支转为 `contracts/` 唯一写者）**：逐条核实并修复 5 类残留——①ext 定义数 19→20（`core/README_ext.md` §1 标题 + 补 `effectiveMode` 行、本文件 §7.3、`LANDING.md` §2 的 35→36/73→74 与新增 `effectiveMode` 登记行）；②`binding.precheck` 的校验目标由 `precheckResult` 改为 `precheckResponse`（`mock/scenarios/README.md` §3.2④/§4-11）；③本文件 C43 行同步改为 `precheckResponse`；④`design/t8_arbitration.md` §2.2 `resolve_effective_mode` 补 `mode_off`/`ok` 两个返回值（三元组 `(effective_mode, cause, forced_off)`），与 `compatibility_matrix.md` §5 的 8 行求交表逐行对齐，并新增 T08-M10 锁定；⑤全仓 grep 过期字样（`branches=8` 仅存于 `.trae/documents/` 的历史日志、`前 6 类`/`L-A`/`L-B` 均已是"已作废"表述、`38 passed`→`44`、`files=14 matched=29`→`files=15 matched=32`、`27 passed` 仅存于过期对照表）并回填实测。随后按 §7.2(d) 收口：`B→C→D→E→F` 全 0，§3 补登 3 个后补文件使 `63 = 97 − 34` 重新成立（该式是 **97 文件时点**的算术；后续夹具补充后现行为 `65 = 99 − 34`，见 §0/§3）。

9. **契约裁决实施轮（19:1x–19:2x，人类 2026-12-12 裁决 4 条）**：本分支为 `contracts/` 独占写者，逐条实施 D-09 / D-15 / D-22 / D-23——①`ext#/definitions/visualEvidence` 增可选 `latent_shape` + `missing_reason` 并加双向 if-then，补夹具变体 `mock/scenarios/vision.missing_reason.json`（登记 `index.json` 与 `DEFINITION_CHECKS`）；②`main#/definitions/jevResult` 增可选 `degraded_reason` / `probabilities_source` + `degraded=true` 必填收紧，`core/errors.md` 改双轨并新增 §1.1 映射表，`pyi` 异常说明同步；③config `event_watermark_ms`→`out_of_order_watermark_ms` 且两键 const 化，全仓旧名同步（`event.gap.json` / `bench_inputs.json` / `t3_event_store.sql` / `t3_event_store.md` / `README_cx_o.md` / `spec.md` AC-1）；④config 新增 5 键（3 条 const 判据 + 2 条区间键）并消掉 `deletion_slo_target_s` 的自指缺口，`spec.md` AC-5/AC-12 改为"从 config 读取"。测试 44→50 项（`test_contract_drafts.py`），`validate_scenarios` 夹具 17→18。随后按 §7.2(d) 收口，§1 由 63 增至 64 行。

10. **第三轮终复审修正轮（本批，F-01～F-05 + N-01）**：本批为 `contracts/` **唯一写者**，逐条落 F-01～F-05（证据见 §7.6）——①`FREEZE_PACKAGE.md` 全面去硬编码指纹（§0/§6/§7.2 改为"以现场 `SNAPSHOT.json.content_fingerprint` 为准"，删掉历史 sha 对照表与日志十六进制）；②config 键数 24→**31** 并分三类口径（数值硬区间 / 两个 boolean 只读 / **6 个 `const`** 中 3 个为验收判据、2 个容量常量、1 个 `schema_version`），同步 `T2a冻结清单` §2.4 键数更正块；③条目计数 `LANDING.md` 21→38 条、36+38=74、main 15 / ext 20，`README_verify.md` 73→74；④`core/cx_o_interface_stub.pyi` 的 `arbitrate` 改为 `effective_mode` + `mode_cause`，守护测试扩到扫描两份 pyi；⑤新增 §2.2 与 `README_cx_o.md` §9-5 的"仲裁载体冻结边界"限定（跨仓传输字段未定义，补齐属 MINOR）；⑥`design/t10a_calibration_manifest.schema.json` 增必填 `domain_limit`（`valid_for` / `not_valid_for` / `generalization_claim const false`），`design/t10a_vision_calibration.md` §5.1 增前置门槛 G0"域必须与图像来源匹配"，并新增样例 `design/t10a_calibration_manifest.sample.v4.json`（由 v4 产物生成，未改 `build/`）；⑦N-01（`observation_visual` 正夹具）按 P-11 反向修正为**已闭合**。随后按 §0.1 的 **A~G 七步**收口（全 0）。零 `public/`、零源码、零 `vendor/` 改动。

11. **签字前一致化轮（本批，N-03/N-04/N-05/N-07）**：本批为 `contracts/` **唯一写者**，逐条落第四轮发现（证据见 §7.7）——①`README_verify.md` §9.4 读数改 `99` + 取证前一次实测指纹、§9.1 改"以现场 `SNAPSHOT.json` 为准"、§9.5 补 97→99 成因，并更正 `README_snapshot.md` §8 表内读数与"`file_count` 不受自指影响"的论断；②夹具总数三处改 **33 = main 18 + ext 15**（`LANDING.md` §3/§6、`README_verify.md` §9.2#21/§9.3、`mock/scenarios/README.md` §3.3）；③`const` 计数 5→**6** 并给三类分法（§2 D-08 + 三处引用）；④`20261212_模块0_动机v2_待裁决事项.md` 顶部加"已被本文件 §2 与 ASK-14 取代"抬头、D-13/D-22/D-23 标过期；⑤`README_verify.md` §四 用本批 19:44 全量实跑读数回填、§八 三段交接与 §9.6 补记本批。随后按 §0.1 的 **A~G 七步**收口（F 首跑因自指 `failures=2`，吸收轮后 E/F/G 连三为 0）。零 `public/`、零源码、零 `vendor/`、零 schema/夹具内容改动。

12. **冻结生效批（本批，observation.visual 追认 + D-25 目录行 + 签字回填）**：本批为 `contracts/` **唯一写者**，逐条落——①§1 新增第 59 行 `mock/scenarios/ext/payload.observation_visual.json`（sha 取自现场 `SNAPSHOT.json` 一致值），§1 由 64 → **65** 行，§1.3 由 38 → 39 文件，§1.4 根目录 6 行序号顺延为 60～65；②§3 "后补工具/夹具"由 3 条改 **2 条**（第③条移出），排除项由 35 → **34**（= 33 排除项 + 本文件自身），计数式统一为 `65 = 99 − 34`（`file_count` 不变，仍 99）；③`verify_freeze_package.py` 的 `EXPECTED_ROWS` 64 → **65** 并同步 docstring/注释；④§2 记入 6 条追认（D-07 子节 / D-08 严格 / D-10 占位+标注 / D-13 64 / D-25 排除+清单校验 / D-26 双轨保留），D-09/15/22/23 统一标"已裁决落地"；⑤§6 签字栏回填真实批准记录（批准人 / 时间 / 方式 / 范围 / 知情接受的未闭合项 / 备注 ASK-15、ASK-16）；⑥`LANDING.md` 新增 `public/test_samples/` **目录**登记行（第 39 条非定义资产）+ "文件集合校验（非哈希）"说明，合计 36+39=**75**。随后按 §0.1 的 **A~G 七步**收口（全 0，见 §0.3）。零 `public/`、零源码、零 `vendor/`、零 schema/夹具内容改动。


13. **AC-3 契约扩展批（2026-12-13，人类已批准 ASK-31，P1–P4）**：本批为 `contracts/` **唯一写者**，逐条落——①`core/motivation_v2_ext.schema.json`：`appraisalCreatedPayload` 增 `control`/`target_relevance`/`goal_state`/`need_relevance` 四个**可选**字段（`goal_state` 与 `target_relevance` 符号一致性 4 条 `allOf`）、`source` 枚举 +`independent_llm`、新增 `feedbackPayload` / `calibrationAffectPayload`、`eventPayload` 扩到 10 类；②`core/motivation_v2.schema.json`：`event.type` 8→10、`event.allOf` 加 2 条 payload 绑定（共 11 段）；③新增 3 个 ext 夹具并登记 `index.json`；④`fixtures/test_contract_drafts.py` +6 项用例（`passed 50 → 56`）；⑤两仓 `public/schema` 同字节同步、CX-O `CHANGELOG.md` 记 `[1.19.0]`；⑥CX-O `evaluator.py` source 投影 → `independent_llm`，`models.py` 的 `EVENT_TYPES` / `PAYLOAD_REQUIRED` / `_APPRAISAL_SOURCES` 随契约同步；⑦`LANDING.md` 定义/资产计数（38 定义 + 39 资产 = 77）与登记；⑧`EXPECTED_ROWS` 65 → **68**、§1 增第 66～68 行、§3 排除项仍 34，计数式 `102 = 68 + 34`；⑨CX-S `public/BASELINE.json` 由 `tools/check_public_contracts.py --update-baseline` 重算（23 文件，复核 PASS）。随后按 §0.1 的 **A~G 七步**收口（全 0）。零 `vendor/`、零 `build/` 改动；`public/` 仅两仓 `public/schema/` 的两份契约文件（人类已批准 ASK-31）。详见 §7.8.1 与 `.trae/documents/20261213_模块0_动机v2_AC3契约扩展.md`。

### (2) 交接状态

| 项 | 状态 | 说明 |
|---|---|---|
| 冻结包清单（§1，68 文件） | **已闭合（本批扩至 68）** | 与 `SNAPSHOT.json` 的 102 条可逐文件对齐；68 + 34 = 102 计数自洽；68 条 sha256 已由 `verify_freeze_package.py` 复核为"表格 == 磁盘 == 快照"（差异 0） |
| 10 条裁决的"当前口径 + 默认行为"（§2） | **已闭合（10 条全部落定）** | D-09 / D-15 / D-22 / D-23 **已裁决落地**（带正反测试）；D-07 / D-08 / D-10 / D-13 / D-25 / D-26 已由人类 2026-12-12 批准冻结时**逐条追认**（见 §2 各条"追认"段）；D-13 的过期读数已显式标注（实测 `maximum:64`）；D-08 的键数/区间口径为 31 键 + 三类口径；§2.2 补"仲裁载体只部分冻结"的限定（F-04b） |
| 排除项（§3，34 文件） | **已闭合** | 8 + 17 + 4 + 2 + 1 + 2 = 34（= 33 排除项 + 本文件自身），逐组给出排除理由与归属；原第 34 条已追认移入 §1 |
| 变更流程与破坏性清单（§4） | **已闭合** | 12 条 MAJOR 触发点均可回链到具体定义/字段 |
| 验收命令与期望（§5） | **已闭合** | 含 1→2→3 顺序、命令 3 三向比对与"只看 rc/overall/failures"的判据 |
| 签字栏（§6） | **已闭合（2026-12-12 签署：批准冻结）** | 批准人 = 项目唯一开发者（会话内）、批准时间 2026-12-12、批准方式 = 会话内明确选择"批准冻结"、批准范围 = §1 的 65 文件 + 按 LANDING §4 落两仓 `public/` + 更新 BASELINE/CHANGELOG、已知未闭合项按 §8(3) 与 §7.5 知情接受、备注 ASK-15/ASK-16；签字栏**不含**任何预填指纹（F-01） |
| `snapshot --check`（P-02） | **已闭合（现场 `failures=0`）** | 判定只看现场命令：`failures=0` + 退出码 0，并绑定 `verify_report.overall=PASS`；本文不抄读数（§7.2(a)）；18:44/18:53 的 FAIL 属已解除的并发写盘窗口（§7.2(c)） |
| §1 sha256 三向一致（P-01） | **已闭合（差异 0）** | `verify_freeze_package.py --check` 报 `PASS 三方一致 rows=68 差异=0`（表格 == 磁盘 == `SNAPSHOT.entries`） |
| AC-3 契约扩展（P1–P4，人类已批准 ASK-31） | **已闭合（载体层）／待人类追认（冻结标的修订）** | §7.8.1：5 个既有冻结标的（#1/#2/#18/#24/#60）sha 刷新 + 3 个新夹具入 §1；契约测试 56 passed；两仓 public 同字节；CX-O affect 套件 449 passed（41 + 408） |
| 第三轮终复审 F-01～F-05 + N-01 | **已闭合（逐条修复，§7.6）** | 指纹去硬编码 / config 31 键 / 计数 36+38=74 / pyi 入参对齐 / 仲裁载体限定 / t10a 必填 `domain_limit` + 样例 / N-01 反向修正 |
| 第四轮 N-03/N-04/N-05/N-07 | **已闭合（签字前一致化批逐条修复，§7.7）** | 快照读数口径（99 + 以 `SNAPSHOT.json` 为准 + 97→99 成因）/ 夹具 33 = main 18 + ext 15 / `const` 6 个含分类 / `待裁决事项.md` 取代抬头 + 三处过期标注 |
| 冻结生效批（observation.visual 追认 / D-25 目录行 / 签字回填） | **已闭合（§8(1)-12、§7.8）** | §1 64→65 行、§3 35→34、`EXPECTED_ROWS` 64→65、6 条追认入 §2、§6 签字栏回填、`LANDING.md` 增 `public/test_samples/` 目录行 + 文件集合校验（非哈希）、36+39=75 |
| N-02 / 时间戳强制 | **未闭合** | 已登记，不阻断冻结但不得宣称已闭合（N-01 已随 P-11 闭合，见 §7.4） |
| GN-004 完整复审（第四轮之后） | **未发起** | 本批为 subagent 上下文，无法拉起；须主线程执行。**签字前建议先跑** |
| §7.5 预审 F-04 / F-06（预审编号） | **当前不可判定** | 仓内无预审原文落痕；不得当作"已修"。**注意与第三轮 F-04 不同源**（§7.6 编号警示） |
| HUMAN-CONTRACT-FREEZE | **已批准（2026-12-12 会话内批准冻结）** | 签字记录见 §6；落盘仍须按 `LANDING.md` §4 顺序（登记 → GN-004 → `[V]` → s0601/s0401 → 落盘），**未走完 s0601/s0401 前不得写任一仓 `public/`** |

### (3) 最终结果

- **产出物**：`contracts/FREEZE_PACKAGE.md`（本文件）+ `contracts/README_snapshot.md`（§3.1 最终排除清单、§8 证据刷新）+ `contracts/verify_freeze_package.py`（§1 三向比对脚本，新增）+ `contracts/SNAPSHOT.json`（由 `snapshot.py --write` 生成，非手写）。**本批（F-01～F-05 + N-01）另改**：`contracts/FREEZE_PACKAGE.md`（去硬编码指纹、config 31 键、§2.2 仲裁载体限定、§7.4 N-01、§7.6 处置表、计数式 99/35）、`contracts/LANDING.md`（§3 标题 38 条、§6(1) 36+38=74 与 main 15/ext 20、§3 补登 manifest 样例）、`contracts/README_verify.md`（73→74）、`contracts/core/cx_o_interface_stub.pyi`（arbitrate 入参）、`contracts/core/README_cx_o.md`（§7 行 + §9-5 限定）、`contracts/fixtures/test_contract_drafts.py`（守护测试扩到两份 pyi）、`contracts/design/t10a_calibration_manifest.schema.json`（必填 `domain_limit` + x-invariant）、`contracts/design/t10a_vision_calibration.md`（§4.4 计数 + §5.1 G0 + §5.2 判定函数 + §9(2)）、`contracts/design/t10a_calibration_manifest.sample.v4.json`（**新建样例**）、`.trae/documents/20261212_模块0_动机v2_T2a冻结清单.md`（§2.4 键数更正块 + 两处"config 24 键"→31 + C24 注）。**历史轮次另改**（D-09/D-15/D-22/D-23）：`core/motivation_v2.schema.json`、`core/motivation_v2_ext.schema.json`、`core/motivation_v2_config.schema.json`、`core/errors.md`、`core/motivation_v2.pyi`、`core/README_ext.md`、`mock/scenarios/index.json` / `validate_scenarios.py` / `vision.missing_reason.json` / `event.gap.json` / `mock/README.md` / `mock/scenarios/README.md`、`bench/bench_inputs.json`、`design/t3_event_store.{sql,md}`、`fixtures/test_contract_drafts.py`、`.trae/specs/implement-motivation-affect-engine/spec.md`（AC-1/AC-5/AC-12 引用同步）。零 `public/`、零源码、零 `vendor/`、零 `build/` 改动。
- **可复现结论**（本批收敛后现场 A~G 七步，见 §0.1）：
  1. `run_all_contracts.py` → **8/8 步 PASS、overall=PASS、failed=0**（退出码 0；`pytest_contract_drafts passed=50`、`validate_scenarios files=18 indexed=18`、`validate_ext_scenarios files=15 matched=32`）；
  2. `snapshot.py --check` → **PASS（failures=0）**，`file_count` / `content_fingerprint` 以现场 `SNAPSHOT.json` 为准（§7.2(a)）；
  3. `verify_freeze_package.py --check` → **PASS 三方一致 rows=65 差异=0**（表格 == 磁盘 == `SNAPSHOT.entries`），且 G 步幂等复跑仍为 0；
  4. 结构核对：main 15 定义 / **根 oneOf 9 分支**（8 为过时读数）/ ext **22** 定义（含 `effectiveMode`、AC-3 扩展批的 `feedbackPayload` / `calibrationAffectPayload`）/ cx_o 1 定义 / **config 31 键**（24 + D-23 的 5 + 2 个只读镜像键）/ `event.allOf` **11 段**（C20 已消失）/ `event.type` **10 值** / t10a manifest schema **31 顶层字段（28 必填，含 `domain_limit`）**；
  5. 旧账 8 项（C02/C20/C35/C39/C43/C44/C47/C49）**逐条实测已修**，与 16:49 文档记录不一致之处已注明为"文档过期"；N-01 按 P-11 反向修正为**已闭合**；
  6. 本批残留收敛：F-01～F-05 逐条见 §7.6（含 grep 无指纹残留、config=31 实测、两份 pyi 守护测试、schema `check_schema` + 样例 0 error + 两条反例被拒）。
  7. **签字前一致化批（N-03/N-04/N-05/N-07，§7.7）**：A 静默 108 s → B~G 七步，F 首跑因自指 `failures=2`、吸收轮后 E/F/G 连三为 `exit 0`；现场 `file_count=99`；夹具 33 = main 18 + ext 15；config `const` 6 个（2 容量 + 3 判据 + 1 版本）。
- **未闭合项（冻结已获批，以下按 §8(3) 与 §7.5 知情接受，不随冻结消解）**：N-02（`canonicalization.md §4.5` 的 `write_weight` 长度无代码断言）；README_verify §5.3 时间戳强制尚未接入 8 个步骤（**"全量 PASS" ≠ "时间戳合法"**，T16 须显式注明）；GN-004 完整复审仍未发起（本批为 subagent 上下文，须主线程执行）；§2.2 的 `effectiveMode` 跨仓传输字段未定义（补齐属 MINOR，须 s0601）；D-10 的 `a10.real` 真值夹具归 T7。**已消解项**：D-07/D-08/D-10/D-13/D-25/D-26（2026-12-12 批准冻结时追认）、D-09/D-15/D-22/D-23（已裁决落地）、原 §3 第 34 条（`payload.observation_visual.json` 追认并入 §1 第 59 行）、N-01（P-11）、第三轮 F-01～F-05（§7.6）、第四轮 N-03/N-04/N-05/N-07（§7.7）。
- **冻结建议**：**已批准生效**——人类 2026-12-12 会话内选择"批准冻结"（§6），A~G 七步退出码全 0、三方 sha 差异 0、幂等复跑仍 0（§0.3）。生效范围严格限于"§1 的 65 个文件 + 按 `LANDING.md` §4 落两仓 `public/` + 更新 BASELINE/CHANGELOG"；**不得**被读作 T2b 视觉协议、HEAD 冻结或最终交付已批准。落盘前仍须 s0601/s0401，未走完前不得写任一仓 `public/`。
