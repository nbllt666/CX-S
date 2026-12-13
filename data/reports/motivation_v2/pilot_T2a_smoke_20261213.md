# T2a/T2b 故事生成 — 480 篇扩展验证报告（v2）

- 生成时间：2026-12-13（Asia/Shanghai）
- 分支：T2b 批量生成分支（T2a pilot 的扩样）
- 状态：**480 篇已完成（12 词 × 20 主题 × 2 篇）；pilot 14,400 篇未完成；全量 127,200 篇未开始**
- blocked：**否**（GPU1 实测可用：RTX 3080 20,480 MiB，空闲 17 MiB，21–40 °C）

> 本报告不声称 pilot 或全量完成。所有数字均为本机实测，来源见「三、最终结果」的产物路径。

---

## 零、版本历史

| 版本 | 日期 | 变更 |
|---|---|---|
| v1 | 2026-12-13 | 烟雾 24 篇 + 成本估算（`gen_stories.py` / `leak_check.py` 连通性验证） |
| **v2** | 2026-12-13 | 新增 `gen_daemon.py`（分批守护）；样本扩至 **480 篇**；泄漏率 0.42%；按 360 篇实测重算单篇耗时与全量机时；给出 127,200 篇分批计划 |

v1 的烟雾结论（24 篇、0 泄漏、断点续跑 pending=0）已被 v2 的 480 篇结果覆盖并保留为历史。

---

## 一、工程过程（已完成，按顺序）

1. 盘点现状：`stories/` 已有 120 篇（12 词 × 10 篇，即 5 主题 × 2），`gen_stories.py` 支持 `--words/--topics/--per-topic/--resume`。
2. 环境核验：`nvidia-smi` 双卡 RTX 3080 20 GB，**GPU1 空闲**；WSL `Ubuntu-24.04` 内 `strata-q36`（47 MB）与 GGUF `Qwen3.6-35B-A3B-UD-Q4_K_XL`（22.85 GB）均在位 → **未触发 blocked**。
3. 编写 `gen_daemon.py`：按词/主题切批，每批独立子进程跑 `gen_stories.py --resume`；批间落盘、断点、失败重试、进度日志、GPU 显存/温度闸门、`--max-hours` 限时。
4. `--plan-only` 预演：12 批 / 360 篇待生成 / 估 1.03 h（与实测 0.83 h 同一量级）。
5. 实跑：`python gen_daemon.py --topics 20 --per-topic 2 --max-hours 2 --run-id t2b_expand480` → **12 批全部一次成功，0 失败批，49.8 min 完成 360 篇**。
6. `leak_check.py --input stories` 全库复检 480 篇 → 泄漏 2 篇（0.42%），格式问题 0。
7. 统计单篇耗时/长度分布，重算 pilot 与全量机时，产出本 v2 报告。

## 二、交接状态（三值）

| 项目 | 状态 |
|---|---|
| `gen_stories.py` / `leak_check.py` / `leak_synonyms.json` | 已闭合（已实跑） |
| `gen_daemon.py`（分批守护） | 已闭合（12 批实跑，含 `--plan-only` 预演） |
| 480 篇语料（12 词 × 20 主题 × 2） | **已闭合**（480/480，格式 0 问题） |
| 泄漏检查（480 篇） | **已闭合**（2/480 = 0.42%） |
| 断点续跑（daemon + `--resume`） | 已闭合（daemon 用 `--resume` 跳过已存在 story_id；v1 已验证 pending=0） |
| pilot 14,400 篇 | 未开始 |
| 全量 127,200 篇 | 未开始 |
| 长度上限（>200 字 23 篇，4.8%） | 未闭合（建议 prompt 收紧或后处理截句后再启动 pilot） |
| 语料落盘路径（见六-①） | **当前不可判定**（本次沿用既有路径，需主线程确认） |

## 三、最终结果（可验证证据）

### 3.1 样本量

| 指标 | 值 |
|---|---|
| 本次新增 | **360 篇** |
| 语料总量 | **480 篇**（12 词 × 20 主题 × 2 篇/主题） |
| 每词篇数 | 40（主题 0–19 全覆盖） |
| 词表 | happy / calm / love / proud / hopeful / nostalgic / sad / regret / jealous / angry / afraid / exhausted |
| 写入方式 | 每词一个 JSONL，逐条 flush，`--resume` 按 `story_id` 去重 |
| **进度** | 480 / 480（本轮目标 **100%**）；占 pilot 14,400 的 **3.3%**；占全量 127,200 的 **0.38%** |

### 3.2 耗时（本机 GPU1 实测）

| 指标 | 新增 360 篇 | 全库 480 篇 |
|---|---|---|
| 单篇 `gen_seconds` 最小 | 5.02 s | 4.72 s |
| 单篇 P50 | **6.18 s** | 6.26 s |
| 单篇均值 | **6.19 s** | 7.06 s |
| 单篇 P90 | 6.76 s | 9.33 s |
| 单篇最大 | 7.77 s | 34.34 s（早期重试样本） |

- **端到端墙钟**：12 批 360 篇 = **2,990 s = 49.8 min**，即 **8.3 s/篇**（含每批一次引擎冷启动摊销 36.5 s ÷ 30 篇）。
- 单批实测：30 篇 / 241–278 s（中位 244 s）；批次记录见 `gen_daemon_summary.json`。
- 引擎启动：首个 69.9 s（冷载），其后 11 次 34.3–39.7 s（中位 **36.5 s**）。
- 全部 `finish_reason=stop`（命中 EOS），**无截断、无空解码重试**；输出 token P50 = 124。

### 3.3 泄漏率与格式

| 指标 | 值 |
|---|---|
| 总泄漏 | **2 / 480 = 0.42%** |
| 分词汇总 | 10 词 0 泄漏；`happy` 1/40、`exhausted` 1/40（各 2.50%） |
| 格式问题 | **0**（必填字段齐全，`length == len(text)`，480 行全部可解析） |

2 例逐条判读（供人工裁决，不擅自改写语料）：

| story_id | 命中 | 摘录 | 判读 |
|---|---|---|---|
| `exhausted_t001_s01` | 疲惫 | “惨白的灯光在玻璃窗上投出疲惫的倒影” | **真泄漏**：直接以情绪词修饰状态，需在后续批次降权/重生成 |
| `happy_t011_s01` | 快乐 | “周围人整齐划一的‘新婚快乐’” | 边界例：命中来自场景固定熟语“新婚快乐”，非情绪直述；可保留，但需在论文口径中登记为例外 |

### 3.4 长度分布（480 篇）

| 区间 | 篇数 | 占比 |
|---|---|---|
| < 100 字 | 0 | 0.0% |
| 100–200 字 | 457 | 95.2% |
| > 200 字 | 23 | 4.8%（最大 219 字） |

P50 = 177 字，均值 177.4，P90 = 195。

### 3.5 产物清单

| 产物 | 路径 |
|---|---|
| 生成脚本（未改） | `c:\CX-S\build\motivation_v2\emotion171\gen_stories.py` |
| **新增：分批守护** | `c:\CX-S\build\motivation_v2\emotion171\gen_daemon.py` |
| 泄漏检查 | `c:\CX-S\build\motivation_v2\emotion171\leak_check.py` |
| 语料（12 文件 / 480 行） | `c:\CX-S\build\motivation_v2\emotion171\stories\<word>.jsonl` |
| 守护状态（断点） | `c:\CX-S\build\motivation_v2\emotion171\stories\daemon_state.json` |
| 批次汇总 JSON | `c:\CX-S\data\reports\motivation_v2\gen_daemon_summary.json` |
| 运行日志（daemon+子进程） | `c:\CX-S\data\reports\motivation_v2\t2b_gen_daemon_t2b_expand480.log` |
| 控制台日志 | `c:\CX-S\data\reports\motivation_v2\t2b_expand480_console.log` |
| 泄漏报告（480 篇） | `c:\CX-S\data\reports\motivation_v2\leak_check_480.json` |
| 泄漏报告（v1，24 篇） | `c:\CX-S\data\reports\motivation_v2\leak_check_smoke.json` |
| 本报告 | `c:\CX-S\data\reports\motivation_v2\pilot_T2a_smoke_20261213.md` |

---

## 四、`gen_daemon.py` 能力说明

| 需求 | 实现 |
|---|---|
| 按词/主题切批 | 批单位 = `--batch-words`（默认 1 词）× `--batch-topics`（0 = 该词全部主题）；主题块以「前缀 + `--resume`」表达，无需改 `gen_stories.py` |
| 批间落盘 | 每批结束更新 `stories/daemon_state.json`（原子 replace）+ 批次台账（status/attempts/produced/rc/时间戳） |
| 断点 | 批内靠 `gen_stories.py --resume`（按 `story_id` 跳过已存在记录）；批间靠 state 中 `status=ok` + 磁盘计数，重跑自动跳过 `pending=0` 的批 |
| 失败重试 | 单批失败按 `--batch-retries`（默认 1）重试；仍失败则记 `failed` 并**继续下一批**，进程退出码 4，不整体退出 |
| 进度日志 | 每批结束打印 `PROGRESS stories=x/target (pct) produced/elapsed`；子进程的 `progress k/n` 行同时进日志与控制台 |
| GPU 显存/温度检查 | 每批前查 `nvidia-smi`（used/temp/util）；超 `--max-gpu-used-mib`（默认 4096）或 `--max-gpu-temp`（默认 85 °C）→ 等待 `--gpu-wait` 重试 `--gpu-retries` 次；仍不满足则整轮 `blocked`、落盘 `unblock_condition`、退出码 3 |
| `--max-hours` 限时 | 批前判断剩余时间是否够（< max(60 s, 0.3×批估时) 则不再开新批）；批中通过线程定时器 `terminate` 子进程；两种情形都写进度并停止，已生成部分可 `--resume` 续跑 |
| 预演 | `--plan-only` 输出批表、待生成数、机时估计，不调模型 |
| 实测表现 | 12 批 0 失败、0 重试、0 触发 GPU 闸门；`--max-hours 2` 未触及（实际 0.83 h） |
| 未实测路径 | 批中定时 `terminate`（本轮未超时）、GPU 闸门拒绝后的 `blocked` 分支、批次失败重试分支 —— 均已实现但本轮未触发，属「当前不可判定」 |

---

## 五、全量 127,200 篇分批计划与预计机时（按实测 6.19 s/篇）

### 5.1 基准换算

| 规模 | 篇数 | 纯生成机时 | 含启动（单词批，+37 s/批） |
|---|---|---|---|
| 1 词 × 1,200 | 1,200 | 2.06 h | **2.08 h** |
| pilot：12 词 × 1,200 | 14,400 | 24.8 h | **24.9 h** |
| **全量：106 词 × 1,200** | **127,200** | **218.7 h** | **≈ 220 h ≈ 9.2 天** |

> 口径：GPU1 单卡单进程、串行生成、主题表 100 条 + `--per-topic 12`（论文口径 = 1,200 篇/词）。未计 tokenize/写盘（<0.1 s/篇）与泄漏检查（480 篇约 1 s）。
> 交叉校验：`gen_daemon.py --words all --topics 100 --per-topic 12 --plan-only` 自算 **106 批 / 待生成 126,720 篇 / 221.97 h**（s/篇取全库中位 6.26），与本表 220 h 一致。

### 5.2 分批方案（默认推荐）

| 方案 | 批单位 | 单批篇数/时长 | 批数 | 总机时 |
|---|---|---|---|---|
| **A. 单词批（推荐）** | 1 词 | 1,200 / 2.08 h | 106 | 220 h |
| B. 夜间段（`--max-hours 8`） | 3–4 词 | 3,600–4,800 / 7.5–8.3 h | 28–36 段 | 222 h |
| C. 细粒度检查点（`--batch-topics 25`） | ¼ 词 | 300 / ≈ 0.52 h | 424 | 220 h |

- 选 **A** 作为默认：词是天然断点与回退单位（失败只回退该词），泄漏率/长度分布也可按词逐批验收。
- 选 **B** 排期：按 8 h 夜间段推进，**约 28 个夜间段完成全量**；每段结束自动写 state，次日直接重跑同命令续跑。
- 选 **C** 仅在需要 30 min 级检查点（如换 prompt 版本做 A/B）时启用。

### 5.3 与残差提取的排他约束（必须计入排期）

- 全量残差提取需**双卡 17 + 17 GiB**，与生成**互斥**：提取窗口内不得跑 `gen_daemon.py`。
- 因此实际墙钟 = 生成 220 h + 提取窗口 + 切换开销，并非单纯 9.2 天。
- 建议节奏：**每完成 N 词 → 停生成 → 跑一轮提取 → 再续生成**，N 由单轮提取时长与 OOM 余量决定（本轮未实测提取时长，不臆造数字）。

### 5.4 加速选项（未验证，不得计入计划）

| 选项 | 理论上限 | 风险 | 前置验证 |
|---|---|---|---|
| 双卡各起一个引擎（`--gpu 0` / `--gpu 1`） | ≈ 110 h ≈ 4.6 天 | Q4 权重 22.8 GB > 单卡 20 GB，依赖 `--expert-vram` 卸载；双进程争抢系统 RAM，可能双双变慢或 OOM | 先跑 1 h A/B（单卡 vs 双卡 各 300 篇）对比 s/篇与峰值 RAM |
| 降 `--per-topic` 12 → 6 | 篇数减半 ≈ 110 h | 改变论文口径（每词样本量） | 需人类裁决 |

### 5.5 启动 pilot 前建议（阻断性小项）

1. 泄漏 2 例处理：`exhausted_t001_s01` 重生成；“新婚快乐”作为场景熟语登记例外或改场景词。
2. 长度上限：23/480（4.8%）超 200 字，建议 prompt 增加“不超过 200 字”并加后处理截句，避免 pilot 批次返工。
3. 同义词表扩展：`leak_synonyms.json` 目前只覆盖 12 代表词，全量 106 词前必须补全（否则泄漏率被低估）。

---

## 六、未闭合项 / 下一步

- [ ] **语料落盘路径待裁决（当前不可判定）**：本次沿用既有 `build/motivation_v2/emotion171/stories/`（已有 120 篇，且 `extract_residuals.py` 默认读此处），未在 `data/generated/emotion171/stories/` 另建语料。理由：避免出现两份语料导致 T3 提取漏读。**若约定 canonical 路径为 `data/generated/emotion171/stories/`，需一次迁移 + 同步 `extract_residuals.py` 默认值（属源码改动，本分支无权执行）。**
- [ ] pilot 14,400 篇未生成（约 24.9 h）。
- [ ] 全量 127,200 篇未生成（约 220 h ≈ 9.2 天，另需叠加提取窗口）。
- [ ] 100 条主题表仍为脚本内置中文场景，论文正式主题表需人工确认。
- [ ] 23 篇超 200 字与 2 篇泄漏的处理策略待定（见 5.5）。
- [ ] `leak_synonyms.json` 仅覆盖 12 词，全量前需补全 106 词词表。
- [ ] 双卡并行加速未验证，不作为计划依据。
- [ ] **GN-004 独立审查**：本子代理无法自行拉起，**请主线程对本分支产出执行 GN-004 审查或人工替代审查**（`gen_daemon.py`、480 篇 JSONL、`leak_check_480.json`、`gen_daemon_summary.json`、本报告）。

---

## 七、复现命令

```powershell
cd c:\CX-S\build\motivation_v2\emotion171

# 批计划预演（不调模型）
python gen_daemon.py --plan-only --topics 20 --per-topic 2 --max-hours 2

# 本轮实际命令（480 篇；--max-hours 2 未触及，实测 49.8 min）
python gen_daemon.py --topics 20 --per-topic 2 --max-hours 2 --run-id t2b_expand480

# 泄漏检查（全库）；注意 reports 目录在仓库根，相对路径需 3 级上跳
python leak_check.py --input stories --report ..\..\..\data\reports\motivation_v2\leak_check_480.json

# 全量单词批（示例：单批 1 词 1,200 篇 ≈ 2.08 h）
python gen_daemon.py --words happy --topics 100 --per-topic 12 --max-hours 2 --batch-topics 0

# 全量夜间段（3–4 词/段，续跑同一命令即可）
python gen_daemon.py --words all --topics 100 --per-topic 12 --max-hours 8 --batch-words 1
```
