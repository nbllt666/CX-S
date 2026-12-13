# 动机 v2 · runtime 层契约（T2b 草案，**未冻结**）

> 🚨 本目录是 `.trae/specs/implement-motivation-affect-engine/contracts/runtime/`，与 `core/` 同级的**工作草案**，**不是 `public/`**，不具有正式契约效力。
> 写入 `public/` 前必须完成：GN-004 契约审查 → HUMAN-CONTRACT-FREEZE `[V]` → s0601 影响面 → s0401 写前登记。
> 本层状态：`draft-v2`（相对 `draft-v1` 用 T2b 真机实测回填，勘误表见 `vision_protocol.md §10`），**未冻结**。任何下游实现只能将其视为"双方约定的临时边界"，不得据以宣称能力已实现。

## 1. 本层的定位

`core/` 定事件、身份、情绪、判定与执行 hash；`runtime/` 定**图片如何进引擎、视觉与判定的时序如何被观测、缓存如何复用**这三件运行时事实。

| 文件 | 作用 |
|---|---|
| `vision_protocol.md` | 视觉/判定时序协议（draft-v2）：content parts、模板渲染与 pad 展开、归一化、身份派生、SVE 格式与生命周期、GENI 行格式、编码器预热/常驻、t0～t6、失败分类、四闸与计数口径、实测勘误表 |
| `visual_handle.schema.json` | 单张图片编码产物（一个 SVE）的身份与元数据（Draft-07，`additionalProperties: false`） |
| `engine_timing.schema.json` | 单次 generation round 的 t0～t6 与 bind/流状态（Draft-07，`additionalProperties: false`） |
| `runtime_fixtures/` | 3 个正向样例 + 负向对照校验脚本 |

## 2. 依赖的前提事实（T1 调查 + T2b 真机实测）

1. 图片 → ViT → SVE 是**跨进程**调用：`strata-vision` 独立进程，引擎只读 SVE 文件、不加载 mmproj、不跑 ViT。
2. SVE 格式：`int32[5]{0x31455653, n, nx, ny, n_embd}` + `n × n_embd` float32（小端）；`n_rows` **依赖编码器构建**，实测三档 240（640×384）/ 260（shapes 原图）/ 1024（1024×1024），同档重复编码逐字节相同。
3. 引擎**已内置** `GENI` / `BGENI` / `--vision`（当前二进制可直接用，无需重建）；但 `--vision` 必须显式加入启动 `args`，否则 `GENI` 被拒。
4. 身份切法：`vision_handle = content_sha256[:32]`，`engine_img_key = vision_handle[:16]`（与 vendor `Path(p).stem[:16]` 一致，引擎按 `strtoull(...,16)` 读取）。
5. 四闸防二次编码：进程内缓存 → `all_cached` 跳过唤醒 → 落盘 TTL/LRU 保留 → 引擎按 `img_keys` 会话缓存（**闸 4 只在"对话继续"形态生效**，见 `vision_protocol.md §8.1`）。
6. `--mtp 2` 时 steer 恒不注入（verify 窗口），因此保持 `--mtp 0`。
7. **`GENI` + `STEER` 同请求已实测**：图与注入不互斥，`units=2`、`injected_layers=7`、`identity_ok=true`、`inject_failures=0`；但**请求级 bind ack 不存在**（生成中补发的 `STEER` 仍要等 `DONE` 之后才回 `STEER_OK`）。
8. 模板（`apply_chat_template`）吃 `image_url` 后**每图恒 1 个 `image_pad`**（1 图 23 ids、2 图 28 ids），服务侧必须展开为 `n_rows`。
9. 编码器进程启动（0.9 GB mmproj → `READY`）实测 14.6–16.3 s，**远大于编码本身**（240 行 1.75–1.85 s / 1024 行 13.35–13.72 s），必须常驻 + 预热。

依据：`.trae/documents/20261212_模块0_动机v2_视觉接入参考分析.md`（含逐条 `文件:行号`）、`.trae/documents/20261212_模块0_动机v2_T1探针.md`、`.trae/documents/20261212_模块0_动机v2_T2b真机事实.md` 与 `data/reports/motivation_v2/t2b_runtime_facts.json`（F1～F5 · D1～D3）。

## 3. 未覆盖项状态（draft-v2 回填；**仍缺项不填默认值**）

状态口径：`已闭合（证据）` = 有真机产物可回链；`仍缺` = 未测/未构建；`部分闭合` = 结论在某形态成立、在另一形态未测。

| # | 项 | 状态 | 证据 / 说明 |
|---|---|---|---|
| U1 | **GPU 编码器需新构建** | **仍缺** | 当前只有 CPU 版 Linux ELF（`build/motivation_v2/vision-cpu/bin/strata-vision`，`STRATA_VISION_CUDA=OFF`）；GPU 版需 `-DSTRATA_VISION_CUDA=ON` 重建，未构建、未测。GPU 的 `encode_ms` 上限、`max_tokens=1024` 档、显存占用（约 1.2–1.4 GB）全部未实测。**注意**：§3 全部耗时数字都是 CPU 16 线程档，不得外推为 GPU 性能 |
| U2 | **同请求带图 + STEER** | **已闭合（F2）** | `GENI` 前绑 `STEER 9001`（2 units / layer 31 / dir_slot 3,7）→ `STEER_OK {"units":2,"loaded_dirs":2}`；带图请求审计 `units=2, injected_layers=7, tokens=7, samples=14, identity_ok=true, inject_failures=0`；`applied=true`。图行与 decode 相位注入**不互斥**。遗留的"请求级 bind ack"移至 U8 |
| U3 | 归一化与 vendor 是否逐字节对齐 | **仍缺** | 本草案规定"JPEG 摆正后转 PNG"，vendor 为"摆正后仍存 JPEG"；未做对拍。`content_sha256` 自洽但不可跨实现比对 |
| U4 | CPU 编码真实耗时 | **已闭合（F1）** | 16 线程、每档 3 次：240 行 1.75–1.85 s、260 行 1.86–1.89 s、1024 行 13.35–13.72 s；`startup_ms` 14.6–16.3 s；同档三次 SVE sha256 一致。`visual_handle.ok.json` 的 `encode_ms` 已由合成值改为实测值 1786.0（240 行档中位数） |
| U5 | 每请求图数 4 / 总 image token 1024 | **仍缺（草案值）** | 仍为待冻结的**容量假设**（由 token 预算反推）；未做 4 图端到端验证，也未跑多图 `GENI`（合并 SVE + 2 个 `img_keys`） |
| U6 | 新增候选码 `image_invalid` / `image_too_large` / `image_unsupported_type` / `images_unsupported` | **已闭合** | 已并入 `core/errors.md` 第 1 节（38 码），按第 5 节"主视觉链失败码组"以 `parent_code=main_visual_unavailable` 父子展开；取 `retry=no`。旧 direct API 不输出本组（`core/errors.md` §5.1） |
| U7 | 多轮图会话的 `DONE.reused` 行为 | **已闭合（F4）** | `n_streams=1` + `--max-context 2048` 实测序列 **`[0, 0, 289, 0]`**：原样重发不复用（R2=0）、严格延伸才复用（R3=289/19）、换图归零（R4=0）。该档无任何 GDN checkpoint，故不能以 checkpoint 复用替代。结论已写入 `vision_protocol.md §8.1` 并限制闸 4 的适用形态 |
| U8 | **请求级 bind ack / t1 引擎埋点** | **仍缺**（新登记） | ①生成中补发的 `STEER` 的 `STEER_OK` 仍晚于在途 `DONE`（同毫秒、stdout 顺序 `DONE` 在前），因此 `t4 < t5` 无法由现有原语保证；请求级 ack 属 T9 设计中的引擎原语（`GBIND` / `BIND_OK`，见 `../design/t9_bind_ack.md`）；②serve 模式没有可观测的 `t1` 标记（`N picture(s), M rows` 只在非 serve 的 `--tokens/--emb` 路径）。首版按 `vision_protocol.md §6.1` 取 `PP` 代理点并在审计标 `t1_source="pp_proxy"`；两处埋点都需改 `vendor/`，属 s0601 + 人类显式授权范围 |
| U9 | **120 s 级长生成等价** | **仍缺**（新登记） | `--vision` × `--fixed-experts` 只实测了贪心 8 token 的单请求等价；长生成（>8 token，含 120 s 量级）下两种专家路由的输出是否分叉、`--fixed-experts` 对多轮复用/吞吐的影响均未测。另：1024 行图进引擎的 `GENI`（1046+8 token，`--max-context 2048`）也未跑，只在编码器侧测了耗时 |
| U10 | 编码与生成并发卡死 | **仍缺**（新登记） | vendor 记录"编码器与引擎同时跑 GPU 会把在途请求永久卡在 reading the prompt"（`server.py:6125-6128`），本仓**未复现也未证伪**；首版按"同一把锁串行"设计，但不等于已证明安全 |

> **§7 联动（与 `core/canonicalization.md §7` 同步）**：该节已回收为"未冻结项与回收状态"，
> 其中 A10 `coverage` 精确匹配一项**已闭合（T2a）**；剩余三项——①真实线路 JSON 精确字段名与
> `omega/tau` 编码、②Python/C++ binary32 序列化一致性对拍、③`canonical.py` 复用范围与版本迁移——
> 均归属 **T2b**、状态 `当前不可判定`，与本层 U1～U10 同属未闭合范围，**不得由本层或该节单方面宣布闭合**。

其余已知风险（编码/生成并发卡死、SVE 生命周期错位、pad 数不匹配、上下文预算）已在 `vision_protocol.md` §1.3 / §4.2 / §5.1 写明约束；其中 pad 展开已由 T2b 实测证实"模板只给 1 个 pad"（§1.4），并发卡死仍**未复现也未证伪**（U10）。

## 4. 原「仍需提供的事实」——T2b 已全部交付

| # | 原缺口 | 交付结论 | 回填位置 |
|---|---|---|---|
| 1 | CPU 编码实测耗时（240 / 1024 两档 ≥3 次） | 240 行 1.75–1.85 s、1024 行 13.35–13.72 s；**进程启动 14.6–16.3 s 单列** | `vision_protocol.md §5.4`；U4 闭合 |
| 2 | 同请求 `GENI + STEER` 结论 | 可跑通且真注入（`units=2`、`injected_layers=7`、`identity_ok=true`、`inject_failures=0`）；生成中的 `STEER_OK` 仍晚于 `DONE` | `vision_protocol.md §5.2-5`；U2 闭合、U8 登记 |
| 3 | `apply_chat_template` 吃 parts 的实际 ids | 认 `image_url`，ids 含 `248053/248056/248054`，但**每图恒 1 个 pad** | `vision_protocol.md §1.4` |
| 4 | 多轮图会话 `DONE.reused` 序列 | **`[0, 0, 289, 0]`** | `vision_protocol.md §8.1`；U7 闭合 |
| 5 | `--vision` × `--fixed-experts` 是否等价 | 可同时启动、单请求等价（8 token）；长生成未测 | `vision_protocol.md §5.2-6`；U9 登记 |

> 附带产出三处偏差勘误（D1 `n_rows` 漂移、D2 旧渲染 ids、D3 无 `t1` 标记），见 `vision_protocol.md §10`。

## 5. 验证命令与实测结果

环境：Windows / PowerShell 7 / Python 3.14.4 / jsonschema 4.26.0。工作目录 `c:\CX-S`。

### 5.1 主校验脚本（含正向 + 负向对照）

```powershell
python .trae\specs\implement-motivation-affect-engine\contracts\runtime\runtime_fixtures\validate_runtime_fixtures.py
```

实测输出（2026-12-12 17:26:27，draft-v2 回填后重跑，退出码 0）：

```text
[2026-12-12 17:26:27] [INFO] PASS negative-control visual_handle 缺 content_sha256 被拒绝
[2026-12-12 17:26:27] [INFO] PASS negative-control visual_handle 路径含空格 被拒绝
[2026-12-12 17:26:27] [INFO] PASS negative-control visual_handle handle 与 sha 不匹配 被拒绝
[2026-12-12 17:26:27] [INFO] PASS negative-control engine_timing 多出未知字段 被拒绝
[2026-12-12 17:26:27] [INFO] PASS negative-control engine_timing 已可见但 t6 为空 被拒绝
[2026-12-12 17:26:27] [INFO] PASS negative-control engine_timing 首token后拒绝却 stream_started=false 被拒绝
[2026-12-12 17:26:27] [INFO] PASS negative-control t0～t6 逆序被拒绝
[2026-12-12 17:26:27] [INFO] PASS visual_handle.ok.json  [visual_handle.schema.json + 跨字段不变量]
[2026-12-12 17:26:27] [INFO] PASS engine_timing.server_applied.json  [engine_timing.schema.json + 跨字段不变量]
[2026-12-12 17:26:27] [INFO] PASS engine_timing.bind_rejected_after_first_token.json  [engine_timing.schema.json + 跨字段不变量]
[2026-12-12 17:26:27] [INFO] files=3 schemas=2
[2026-12-12 17:26:27] [INFO] failures=0 elapsed=12.3ms
```

7 条负向对照的作用：证明 3 条正向 PASS **不是校验空转**（`additionalProperties: false`、路径无空格、前缀派生、t6 分界线、单调非递减均确实生效）。

### 5.2 纯 jsonschema 有效性（不依赖本仓脚本）

```powershell
python -c "import json,jsonschema,pathlib;d=pathlib.Path('.trae/specs/implement-motivation-affect-engine/contracts/runtime');fs=d/'runtime_fixtures';pairs=[('visual_handle.ok.json',d/'visual_handle.schema.json'),('engine_timing.server_applied.json',d/'engine_timing.schema.json'),('engine_timing.bind_rejected_after_first_token.json',d/'engine_timing.schema.json')];print(*[(n,jsonschema.Draft7Validator(json.loads(s.read_text('utf-8')),format_checker=jsonschema.FormatChecker()).is_valid(json.loads((fs/n).read_text('utf-8')))) for n,s in pairs],sep='\n')"
```

实测输出：

```text
('visual_handle.ok.json', True)
('engine_timing.server_applied.json', True)
('engine_timing.bind_rejected_after_first_token.json', True)
```

两组输出均来自 2026-12-12 17:26:27 的重跑（`encode_ms` 改为实测值后仍全部通过）。

> 两处说明：①`core/README` 与本目录早期文案里提到的 `tests/test_motivation_contracts.py` **不存在**（T2a 清单 C02 已登记）；本层唯一入口是 `contracts/run_all_contracts.py`（它内置调用上表脚本），不引用也不指向不存在的文件。②本脚本只校验本层，不改 `core/`。

## 6. 样例语义（`runtime_fixtures/`）

| 文件 | 表达什么 |
|---|---|
| `visual_handle.ok.json` | 正常一次编码：`engine_img_key == vision_handle[:16] == content_sha256[:16]`，`nx*ny == n_rows == 240`，TTL 1 小时，路径无空格，`main_model_consumed_image=true`。**取值口径（draft-v2）**：`n_rows=240 / 20×12` 对应"`shapes.png` 缩放到 640×384"这一档；`encode_ms=1786.0` 取该档三次实测（1746 / 1848 / 1786）的中位数。`shapes.png` **原图**当前编码器给 260 行 / 20×13（D1），不得把 240 当作该文件的固有属性 |
| `engine_timing.server_applied.json` | bind 被接受：`bind_status=applied`、`cancel_reason=null`、`stream_started=true`、`t0<t1<t2<t3<t4<t5<t6` |
| `engine_timing.bind_rejected_after_first_token.json` | **已可见即流开始**：`bind_status=rejected_after_first_token` + `stream_started=true` + `cancel_reason=binding_rejected`。语义为：首 token 已在 `t6` 对外可见之后才收到 bind 否定，因此本轮**禁止整轮重试**，只能按流错误中断（`decision_stream_started`，`retry=no`）。该约束由 schema 的 `allOf`（两处）与校验脚本的三条负向对照共同强制 |

`engine_timing` 不记录"拒绝发生的时刻"——t0～t6 只覆盖到首 token 可见为止；拒绝发生的时刻进审计行，不进本对象。

## 7. 三段交接

### (1) 工程过程

**draft-v1（首建）**

1. 读参考分析全文（含 `server.py` / `strata_vision.cpp` / `own_reader.cpp` / `q36_engine.cu` 的行号结论）与 `T2a冻结清单`，确认 `contracts/` 实际根为 `.trae/specs/implement-motivation-affect-engine/contracts/`，且 `runtime/` 属 T2b 待建。
2. 按 T2a 定下的口径（Draft-07、`additionalProperties:false`、RFC3339、有限数值）先写两份 schema。
3. 写 3 个 fixtures，并补 1 个校验脚本（对齐仓内 `validate_scenarios.py` / `validate_ext_scenarios.py` 的既有形态，含负向对照）。
4. 实跑校验：首次 `failures=1`（负向对照未覆盖"派生前缀"这条 schema 外约束），修正为"schema 校验 + 跨字段检查"后 `failures=0`。
5. 写 `vision_protocol.md`（①～⑧ 八节）与本 README，并把实跑命令与原始输出抄入 §5。

**draft-v2（T2b 真机事实回填）**

6. 读 `T2b 真机事实.md` 与 `t2b_runtime_facts.json`（F1～F5、D1～D3），逐条比对 draft-v1 的 5 项缺口（§4）与 U1～U7。
7. 改 `vision_protocol.md`：新增 §1.4（模板只有 1 个 pad，须展开）与 §5.4（启动耗时单列 + 常驻/预热）；改写 §4.1（三档实测基准 + 禁止硬编码 `n_rows`）、§5.2-5/6、§6.1（`t1` 取 `PP` 代理）、§8.1（闸 4 实测边界 `[0,0,289,0]`）、§8.2（旁证不可反向推断）；补 §10 勘误表与 §11 变更记录。
8. 改本 README：§2 前提事实、§3 U 表（U2/U4/U7 标"已闭合（证据）"，新增 U8 t1 埋点 / U9 120 s 级长生成等价 / U10 并发卡死未复现）、§4 交付映射、§6 fixture 取值口径。
9. 把 `runtime_fixtures/visual_handle.ok.json` 的 `encode_ms` 由合成值 2912.5 改为实测中位数 1786.0（240 行档），schema 与其余 fixture 未动。
10. 重跑 `validate_runtime_fixtures.py` 与纯 jsonschema 校验，把新输出抄入 §5。

### (2) 交接状态

| 项 | 状态 | 说明 |
|---|---|---|
| 两份 schema | `已闭合` | 3 正样例 + 7 负向对照全 PASS；draft-v2 未改字段 |
| 3 个 fixtures | `已闭合` | 同上；`encode_ms` 已改为实测值（U4 闭合后同步） |
| `vision_protocol.md` ①～⑪ | `已闭合` | 每条规则均带 vendor 依据或实测证据；未实测项显式标"未测/仍缺" |
| U2 同请求 GENI+STEER | `已闭合（F2）` | 见 §3 |
| U4 CPU 编码耗时 | `已闭合（F1）` | 见 §3、`vision_protocol.md §5.4` |
| U7 多轮 `DONE.reused` | `已闭合（F4）` | `[0,0,289,0]` |
| U1 GPU 编码器构建 | `仍缺` | 未构建、未测 |
| U8 / U9 / U10 | `仍缺` | t1 埋点与请求级 bind ack、120 s 级长生成等价、并发卡死未复现 |
| 本层整体冻结 | `未闭合` | 依赖 U1/U3/U5/U8/U9/U10 与人工 `[V]` 冻结 |
| GN-004 契约审查 | `未发起` | 当前为 subagent 上下文，**无法拉起 GN-004**；请主线程在本产出（或整套 contracts）上执行 GN-004 独立审查或人工替代审查并落盘降级记录 |
| 快照刷新 | `未做（越界）` | `contracts/SNAPSHOT.json` 属 `contracts/` 根、不在本分支可写范围；本分支改动已使 `snapshot.py --check` 漂移，须由主线程执行 `python contracts\snapshot.py --write` 刷新 |

### (3) 最终结果

- 产出物（均在 `.trae/specs/implement-motivation-affect-engine/contracts/runtime/`）：
  `vision_protocol.md`（draft-v2）、`visual_handle.schema.json`、`engine_timing.schema.json`、`README.md`（draft-v2）、
  `runtime_fixtures/visual_handle.ok.json`、`runtime_fixtures/engine_timing.server_applied.json`、
  `runtime_fixtures/engine_timing.bind_rejected_after_first_token.json`、`runtime_fixtures/validate_runtime_fixtures.py`。
  关联新增（本分支）：`../design/t10_vision.md`（实现侧设计草案，**未实现**）。
- 验证结论：3/3 样例通过 Draft-07 + FormatChecker；7/7 负向对照被拒；`failures=0`（重跑输出见 §5.1）。
- 未改动：`core/`、`mock/`、`fixtures/`、`public/`、`vendor/`、`cx_serve/`、`configs/`、`tools/` 与任何二进制、模型文件。
- 未闭合项：U1、U3、U5、U8、U9、U10（见 §3）；`core/canonicalization.md §7` 的三项 T2b 归属项仍为"当前不可判定"（不由本层单方面闭合）。
