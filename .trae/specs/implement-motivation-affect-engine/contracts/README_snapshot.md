# contracts 快照（冻结证据的另一半，F-03）

> 本文件说明 `contracts/snapshot.py` + `contracts/SNAPSHOT.json` 的作用。
> 快照本身**不是**契约，也不是 `public/`；它是"这一版契约字节是什么"的可复核指纹。

## 1. 它解决什么问题

`contracts/run_all_contracts.py` 会写 `verify_report.json`，里面只有"跑了哪 8 步、每步 PASS/FAIL、overall"。
它**不记录跑的是哪一版契约字节**。于是存在一个真空：

```text
16:57  run_all → overall=PASS
16:58  有人改了 core/motivation_v2.schema.json
16:59  打开 verify_report.json  →  仍然 overall=PASS
```

也就是说，`overall=PASS` 单独成立时，它证明的是"**某一时刻**的 contracts 通过校验"，而不是"当前这份
contracts 通过校验"。本仓库要求冻结必须有可验证证据链，因此把证据拆成两半，缺一不可：

```text
冻结证据 = SNAPSHOT.json（冻结了哪些字节）
         + verify_report.json 的 overall=PASS（在该快照字节上跑出的结论）
```

## 2. 用法

在任意 cwd 均可执行（脚本按 `__file__` 解析路径）：

```powershell
$S = ".trae\specs\implement-motivation-affect-engine\contracts\snapshot.py"

# 1) 生成/刷新基线快照（唯一落盘入口）
python $S --write

# 2) 只读复核：磁盘当前字节是否仍与 SNAPSHOT.json 逐文件一致（默认行为，等价 --check）
python $S
python $S --check

# 3) 跑全量契约校验（会刷新 verify_report.json）
python .trae\specs\implement-motivation-affect-engine\contracts\run_all_contracts.py
```

退出码：`0` 一致；`1` 漂移或绑定缺失；`2` 用法/环境错误（argparse）。

## 3. 扫描范围与排除项

| 项 | 取值 |
|---|---|
| 根 | `contracts/`（递归，含 `core/` `runtime/` `mock/` `bench/` `design/` `fixtures/`） |
| 纳入后缀 | `.md` `.py` `.json`（含 `*.schema.json`）`.pyi` `.sql` `.sha256` |
| 排除目录 | `__pycache__/`、`.pytest_cache/`（工具产物，不是契约字节） |
| 排除文件 | `verify_report.json`（会每次重新生成）、`SNAPSHOT.json`（自身，写了就自指） |

`*.sha256` 被纳入是刻意的：golden 向量的 hash 文件本身就是契约证据，必须一起被冻结。
`.pyc` 因位于 `__pycache__/` 而不进入扫描。

### 3.1 最终排除清单（2026-12-12 逐项核对，共 4 条排除规则：2 目录 + 2 文件）

"排除"仅指**不进入快照指纹**；它们既不因此变成可删除物，也不因此获得契约效力。
判定口径：凡"每次运行都会重写"或"由字节生成"的产物一律排除，凡属契约证据的字节一律纳入。

| # | 排除对象 | 类型 | 实际命中（18:10 实测） | 排除理由 |
|---|---|---|---|---|
| 1 | `__pycache__/` | 目录规则 | 7 个目录（根 + `bench/` `fixtures/` `fixtures/golden/` `mock/` `mock/scenarios/` `mock/scenarios/ext/`） | Python 字节码缓存，由解释器按需重生；纳入会因无关的 `.pyc` 时间戳/版本号制造假漂移 |
| 2 | `.pytest_cache/` | 目录规则 | 0（当前不存在，规则保留） | pytest 运行产物（`lastfailed`/`nodeids` 等），每次测试都会改写 |
| 3 | `verify_report.json` | 文件规则 | 1 | `run_all_contracts.py` 每次运行的输出；它记录"跑过什么"，不记录"冻结哪些字节"——纳入会让任何复跑都判为漂移，与"复跑不该失效快照"的设计目标冲突 |
| 4 | `SNAPSHOT.json` | 文件规则 | 1 | 快照自身。纳入即自指（写它会改它自己），指纹永不收敛 |

- **不排除但易被误认为排除项**：`FREEZE_PACKAGE.md` 是 `HUMAN-CONTRACT-FREEZE` 的提交清单，**在扫描范围内**（后缀 `.md`），因此改动它会改变 `content_fingerprint`，必须据此重新 `--write`；同理本文件 `README_snapshot.md` 也在范围内（见 §8 自指说明）。
- **非 `.md/.py/.json/.pyi/.sql/.sha256` 后缀**（如磁盘上可能出现的 `.log`/`.tmp`）不进入扫描，不需要写进排除项；若要新增纳入后缀，必须同步改 `snapshot.py` 的 `EXTENSIONS` 并重写本表。

## 4. 指纹口径（第三方可独立复算）

`SNAPSHOT.json` 的 `content_fingerprint` 定义为：

```text
lines = 按 path（相对 contracts/ 的 posix 路径）code point 升序，
        逐行拼接 "<path>\t<该文件内容 sha256>\n"
content_fingerprint = SHA256(lines.encode("utf-8")).hexdigest()
```

一段可直接复算的 PowerShell 片段（不依赖本脚本）：

```powershell
python -c "import hashlib,pathlib;r=pathlib.Path(r'.trae/specs/implement-motivation-affect-engine/contracts');ex={'__pycache__','.pytest_cache'};ef={'verify_report.json','SNAPSHOT.json'};ext=('.md','.py','.json','.pyi','.sql','.sha256');ps=sorted([p for p in r.rglob('*') if p.is_file() and p.relative_to(r).name not in ef and not (set(p.relative_to(r).parts[:-1]) & ex) and p.suffix.lower() in ext],key=lambda p:p.relative_to(r).as_posix());print(len(ps), hashlib.sha256(''.join(f'{p.relative_to(r).as_posix()}\t{hashlib.sha256(p.read_bytes()).hexdigest()}\n' for p in ps).encode()).hexdigest())"
```

**`mtime_utc` 不参与指纹，也不参与 `--check` 比对。** 它只作为"这份快照是什么时候生成的"证据随条目录入。
把 mtime 塞进指纹会让任何 checkout、复制、`git clone` 都制造假漂移。

## 5. `--check` 的判定项

| 判定 | 失败条件 |
|---|---|
| 格式 | `format != "contracts-snapshot/v1"` |
| 文件集合 | 快照有而磁盘无（删除）／磁盘有而快照无（新增），逐条报路径 |
| 文件内容 | 同路径 `sha256` 不一致，逐条报"快照=… 现在=…" |
| 总指纹 | `content_fingerprint` 不一致 |
| 文件数 | `file_count` 不一致 |
| 报告绑定 | 快照记了 `verify_report` 但文件消失；或 overall 变了；或 overall 不是 `PASS` |

`verify_report.json` 的**内容 sha 变化本身不算失败**：每次复跑都会重写该文件。`--check` 只要求
overall 仍为 `PASS` 且与快照记录一致，并打印一行 INFO 说明"报告已重新生成，契约字节未变"。

## 6. 与 `verify_report.json` 的绑定现状（重要，勿误读）

当前绑定是**单向记录**：`snapshot.py --write` 会把当时的 `verify_report.json` 摘要
（`overall` / `generated_at` / 报告文件 sha256）写进 `SNAPSHOT.json.verify_report`，
`--check` 再核对它。

**反向绑定（让 `run_all_contracts.py` 主动把快照指纹写进报告）本分支未实现**，因为
`contracts/run_all_contracts.py` 不在本分支的允许写入范围内（并行分支正在改它，同时改必然冲突）。
要补上反向绑定，只需在 `run_all_contracts.py` 的 `report` 字典里加一个字段；建议改动如下
（**仅为提案，未落地**）：

```python
# contracts/run_all_contracts.py，main() 内 report = {...} 之前
snapshot_path = HERE / "SNAPSHOT.json"
snapshot_fingerprint = None
if snapshot_path.exists():
    snapshot_fingerprint = json.loads(snapshot_path.read_text(encoding="utf-8")).get("content_fingerprint")

report = {
    # …既有字段…
    "contracts_snapshot": {
        "path": "SNAPSHOT.json",
        "content_fingerprint": snapshot_fingerprint,
        "matched": snapshot_fingerprint == <本次运行开始时对 HERE 重算的指纹>,
    },
}
```

在反向绑定落地前，验证"报告确实是在这份快照上跑出来的"只能靠流程约束：

```text
1) python contracts/snapshot.py --write   → 记录指纹 F
2) python contracts/run_all_contracts.py  → 记录 overall=PASS
3) python contracts/snapshot.py --check   → 若仍 PASS，则契约字节自 1) 起未变
                                            且 overall 与之绑定 → 证据链成立
```

第 3 步是当前唯一能自动证明"报告与字节同期"的检查，因此**冻结前必须按 1→2→3 顺序执行并保留输出**。
若顺序颠倒（先跑报告、后写快照），第 3 步仍能通过，但报告与字节的同期性只靠人工声明——这属于
已知残余风险，已登记待反向绑定落地后消除。

## 7. 使用约束

- 只允许改契约后**显式** `--write` 刷新快照，禁止手写 `SNAPSHOT.json`。
- 契约内容变更 + 不刷新快照 = `--check` 失败，这是**预期行为**，不得通过删除 `SNAPSHOT.json` 规避
  （删了会让 `--check` 直接报"缺少 SNAPSHOT.json"）。
- 本脚本不改 `public/`、不改 `core/` 契约本体，只读契约、只写 `SNAPSHOT.json`。
- 快照不含 `verify_report.json`，所以"复跑报告"不会让快照失效；快照含 `*.sha256`，所以"悄悄重写
  golden hash"会让快照失效——这正是需要的性质。

## 8. 取证记录（2026-12-12 18:10 快照终检分支实跑；**最新读数**见 `SNAPSHOT.json` 与 `FREEZE_PACKAGE.md` §7.2(a)）

按 §6 的 1→2→3 顺序执行：`snapshot.py --write` → `run_all_contracts.py` → `snapshot.py --check`，
三步退出码均为 `0`，`--check` 报 `failures=0`。

| 项 | 值 |
|---|---|
| `file_count` | **以现场 `SNAPSHOT.json.file_count` 为准**（本节 18:10 时点读数为 `94`，已被后续批次超越：现为 `99`，成因见 `README_verify.md` §9.5） |
| `content_fingerprint` | **以现场 `SNAPSHOT.json.content_fingerprint` 为准**（本节不再抄写 18:10 的 64 位字面量；硬编码值必然滞后于自指写入，理由见本节末自指说明） |
| `verify_report.overall` | `PASS` |
| `verify_report.generated_at` | `2026-12-12T18:10:40+08:00`（8/8 步，failed=0，8024.9ms；为 18:10 时点复跑，最新值见 `verify_report.json`） |

```text
===== STEP 1: snapshot --write =====
[2026-12-12 18:10:28] [INFO] wrote SNAPSHOT.json files=94 fingerprint=0691941f0da205a43d7b29033a9988158f14d8e4f601cf829d9cf61c19c16670
[2026-12-12 18:10:28] [INFO] 绑定 run_all 报告 overall=PASS generated_at=2026-12-12T18:07:14+08:00
[2026-12-12 18:10:28] [INFO] mode=write failures=0 elapsed=98.8ms
===== STEP 2: run_all_contracts =====
1  PASS  pytest_contract_drafts     0   2034.7  passed=38 failed=0 errors=0 skipped=0
2  PASS  pytest_golden              0   1218.9  passed=57 failed=0 errors=0 skipped=0
3  PASS  pytest_bench               0   2861.3  passed=14 failed=0 errors=0 skipped=0
4  PASS  check_root_dispatch        0   583.8   failures=0 PASS行=16 branches=9
5  PASS  validate_scenarios         0   410.8   failures=0 PASS行=28 files=17 indexed=17
6  PASS  validate_ext_scenarios     0   385.4   failures=0 PASS行=25 files=14 indexed=14 matched=29
7  PASS  validate_runtime_fixtures  0   340.3   failures=0 PASS行=10 files=3
8  PASS  gen_golden_check           0   186.8   failures=0 PASS行=2
[2026-12-12 18:10:40] [INFO] overall=PASS steps=8 failed=0 elapsed=8024.9ms
===== STEP 3: snapshot --check =====
[2026-12-12 18:10:44] [INFO] PASS fingerprint 0691941f0da205a43d7b29033a9988158f14d8e4f601cf829d9cf61c19c16670 files=94
[2026-12-12 18:10:44] [INFO] PASS verify_report overall=PASS 与快照记录一致（report sha256=33d75fba4cdaf98f…）
[2026-12-12 18:10:44] [INFO] verify_report.json 已重新生成（内容 sha 变化）；契约字节未变即为同一快照上的有效复跑
[2026-12-12 18:10:44] [INFO] mode=check failures=0 elapsed=105.2ms
```

> **自指说明（勿误读）**：`README_snapshot.md` 自身在扫描范围内（§3），把指纹写进本文件会**再次改变
> 本文件字节**，因此上表数值填进本文件后必须再跑一次 `--write`：`SNAPSHOT.json.content_fingerprint`
> 始终是**权威值**，`--check` 的 `failures=0` 才是"快照与磁盘一致"的判据。上表记录的是填表**前一次**
> `--write` 的实测输出（当时本段还没有这串数字），因此与 `SNAPSHOT.json` 中的现值必然存在偏移，偏移的
> 写入次数 = 本文件在该次取证之后被改动的次数 + 1——这是自指导致的必然结果，不是契约漂移。
> `file_count` / `overall` 不受自指影响，两者在任何一次 `--check` 里都应保持一致。
>
> ⚠️ **代际更正（2026-12-12 签字前一致化批）**：下方 log 块是 **18:10 时点的真实输出**，其
> `files=94` 与指纹字面量只对该时点成立，**不得**当作现值引用；`file_count` 并非"恒定不受影响"——
> 后续批次新增夹具（`ext/payload.observation_visual.json`、`vision.missing_reason.json`）使其变为 **99**
> （两个夹具各 +1；D-23 / `effectiveMode` 只改字节不增文件）。现值一律读现场 `SNAPSHOT.json`，
> 判据一律是 `snapshot.py --check` 的 `failures=0`。

