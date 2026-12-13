# vendor/strata 工作树改动归属说明书（2026-12-13 快照）

> 对象：`vendor/strata`（嵌套 git 仓，HEAD 干净基线 + 6 个未提交文件）
> 规模：`git diff --stat` = **6 files changed, 534 insertions(+), 75 deletions(-)**
> 全量补丁：`engine_patch/vendor_working_20261213.patch`（995 行 / 57805 B）
> 源码备份：`engine_patch/backup_vendor_20261213/`（见 `MANIFEST.md`）
> 本次任务**未修改 vendor、未 apply 任何补丁、未提交 git**。

## 三段交接

1. **工程过程**：`git -C vendor/strata status/diff` 取现状 → 逐文件逐 hunk 读 diff，按关键词（T1：`kMaxDirs`/`kLegacyMaxDirs`/`max_dirs`/旧产物回退/`dir_slot`；T9a：`GBIND`/`BIND_OK`/`provenance`/双缓冲 `stage()/swap_bind()/cur()`）判定归属 → 交叉核对 `build/` 产物时间戳、`CMakeCache.txt`、ninja 日志、二进制内嵌字符串，判定“是否编译过” → 生成 T1 尽力拆分补丁并做基线适用性校验（`APPLY_CHECK.txt`）。
2. **交接状态**：归属判定 **已闭合**（6/6 文件、38 个 hunk 全部有归属，其中 1 个 hunk 标注“混合”）；“编译过”判定 **已闭合**（4 项有构建证据、2 项明确未编译）。
3. **最终结果**：T1 = 8 个 hunk；T9a = 28 个 hunk；另有 2 个 hunk 属 `--fixed-experts`（非 T1/T9a）。`t1_slot256_only.patch` 覆盖 4 个文件、8 个 hunk（`q4_engine.cu` 1 + `q36_engine.cu` 3 + `steer_protocol.h` 2 + `steer_protocol_test.cpp` 2）。

## 一、逐文件归属总表

| # | 文件（vendor/strata 下） | 行变更 | hunk 数 | T1（槽位 256 / 旧 16 回退） | T9a（GBIND 请求级 bind+ack） | 其他 | 是否编译过 | 编译证据 |
|---|---|---|---|---|---|---|---|---|
| 1 | `engine/cmake/strata_gpu_engine.cmake` | +6 | 1 | — | 1（`option(STRATA_GBIND)` + `STRATA_GBIND=1` 编译定义，默认 OFF） | — | **是** | `build/engine/build-q36/CMakeCache.txt` 行 `STRATA_GBIND:BOOL=ON`（10:36 配置）；11:24 构建生效 |
| 2 | `engine/src/q4lite/q4_engine.cu` | +8 | 1 | 1（`kSteerTableErrDirs` → 按 `kLegacyMaxDirs` 重读一次） | — | — | **否** | `build/engine/strata-q4-lite` = 2026-12-05 17:28:33，早于源码 2026-12-13 11:18:47；`build/engine/build-q4lite` 目录 12-05 19:05 |
| 3 | `engine/src/qwen35/q36_engine.cu` | +404/-75 级 | 29 | 3（1 纯 T1 + 1 注释 + 1 混合） | 24 | 2（`--fixed-experts`） | **是** | `build-q36/libstrata_qwen35.a` 11:24:41、`build-q36/strata-q36` 11:24:52（均晚于源码 11:18:24）；二进制含 `BIND_OK`、`INFO gbind=1`、`--gbind`、`prefill_done`、`(loaded max_dirs=` |
| 4 | `engine/src/steer/steer_protocol.cpp` | +147 | 1 | — | 1（`is_hex64`/`parse_bind_line`/`serialize_bind_ok`/`serialize_bind_err`） | — | **是** | `build-q36/.ninja_log` 含 `CMakeFiles/strata_qwen35.dir/src/steer/steer_protocol.cpp.o` |
| 5 | `engine/src/steer/steer_protocol.h` | +41/-3 | 4 | 2（`kMaxDirs 16→256` + 新增 `kLegacyMaxDirs=16`；`kSteerErrDirSlot` 注释改 256） | 2（`kBindErrHeader/Hash/Deadline` = 20/21/22；`BindCommand`/`BindParseResult`/`parse_bind_line`/`serialize_bind_*` 声明） | — | **是** | 被 `strata_qwen35` 目标包含，随 11:24 构建编译 |
| 6 | `engine/src/steer/steer_protocol_test.cpp` | +3/-1 | 2 | 2（新增 `dir_slot_255` 合法用例；`dir_slot_16` 改名 `dir_slot_256` 仍非法） | — | — | **否（无构建目标）** | `vendor/strata` 全树检索仅该文件自身首行注释提及自己，**CMake/ninja 无任何 target 引用**；`build/engine` 下无该测试可执行产物 |

> 行数口径：`q36_engine.cu` 是 T1/T9a/`--fixed-experts` 三者交织的最大文件，diff 统计被整体计入（+404/-75 为 git diff `--stat` 的净计数），故上表用 hunk 数而非行数做归属。

## 二、T1 / T9a hunk 级归属表

### T1（槽位扩展 16→256 与旧产物回退）— 8 个 hunk

| 文件 | hunk 头 | 内容要点 |
|---|---|---|
| `steer_protocol.h` | `@@ -25,7 +25,8 @@` | `kMaxDirs 16 → 256`；新增 `kLegacyMaxDirs = 16`（v1 冻结上界） |
| `steer_protocol.h` | `@@ -65,7 +66,7 @@` | `kSteerErrDirSlot` 注释改为 `[0,kMaxDirs)（256）` |
| `steer_protocol_test.cpp` | `@@ -130,6 +130,7 @@` | 新增用例 `dir_slot_255` → 合法 |
| `steer_protocol_test.cpp` | `@@ -162,7 +163,7 @@` | 用例 `dir_slot_16` → 改名 `dir_slot_256`，仍判 `kSteerErrDirSlot` |
| `q4_engine.cu` | `@@ -412,6 +412,14 @@` | 加载失败码 `kSteerTableErrDirs` → 用 `kLegacyMaxDirs` 重读（旧 `max_dirs=16` 产物兼容） |
| `q36_engine.cu` | `@@ -1779,6 +1798,15 @@` | 同款旧产物回退（第二次仍失败则报第二次错误，行为与改造前逐字相同） |
| `q36_engine.cu` | `@@ -1873,7 +1905,7 @@` | 仅加注释：`slot_seen[kMaxDirs]` 说明 `dir_slot ∈[0,256)`，已按 loaded `max_dirs` 校验 |
| `q36_engine.cu` | `@@ -1883,11 +1915,12 @@` | **混合**：`s.tables.*` → `steer.tables.*`（T9a 双缓冲重构改名）+ 错误串追加 `(loaded max_dirs=N)`（T1 诊断） |

> 拆分口径：`q4_engine.cu` 与 `steer_protocol_test.cpp` 整文件纳入 T1 补丁；`.h` 2 个 hunk、`q36_engine.cu` 3 个 hunk 为按关键词选入，详见 §三。

### T9a（GBIND：请求级 bind + ack）— 28 个 hunk

| 文件 | hunk 头 | 内容要点 |
|---|---|---|
| `strata_gpu_engine.cmake` | `@@ -590,6 +590,12 @@` | `option(STRATA_GBIND ... OFF)`；ON 时 `target_compile_definitions(strata_qwen35 PUBLIC STRATA_GBIND=1)`（编译闸门；运行期还要 `--gbind`） |
| `steer_protocol.h` | `@@ -76,6 +77,10 @@` | `kBindErrHeader/Hash/Deadline = 20/21/22`（0–19 冻结不动） |
| `steer_protocol.h` | `@@ -129,6 +134,38 @@` | `BindCommand` / `BindParseResult` / `parse_bind_line` / `serialize_bind_ok` / `serialize_bind_err` 声明 |
| `steer_protocol.cpp` | `@@ -920,6 +920,153 @@` | `is_hex64` / `parse_u64_dec` / `parse_i32_dec` + `parse_bind_line`（body 转交 `parse_steer_line`）+ 两个序列化器 |
| `q36_engine.cu` | `@@ -1688,32 +1688,51 @@` | `SteerRun` 拆分：冷态留 `SteerRun`，热态抽成 `struct Bind` + 双缓冲 `binds[2]` / `cur()` / `stage()` / `swap_bind()` + `Provenance` 枚举 |
| | `@@ -1792,9 +1820,9 @@` | COLD 期 ω̃/τ 写入 `s.cur()` |
| | `@@ -1834,12 +1862,16 @@` | `steer_bind(..., SteerRun::Bind& dst, Provenance)`：改写 staging，活跃缓冲零污染 |
| | `@@ -1851,9 +1883,9 @@` | `n_streams` 判据改读 `steer.`（冷态） |
| | `@@ -1909,19 +1942,24 @@` | staging 的 ω/τ 按层数对齐 + `audit_dev` 改读冷态 |
| | `@@ -1933,12 +1971,12 @@` | `steer_begin()` 改操作 `steer.cur()` |
| | `@@ -1950,69 +1988,70 @@` | `steer_inject()` 全量改读 `b = steer.cur()`（热态）与冷态 `steer.` 分家 |
| | `@@ -2024,10 +2063,10 @@` | 审计行打印改读 `b.*` |
| | `@@ -3410,13 +3449,13 @@` | forward 内注入判据改 `steer.cur()` |
| | `@@ -5118,6 +5157,16 @@` | `Serve` 增 `#if defined(STRATA_GBIND)` 块：`gbind` / `gbind_window_ms` / `bind_rid` / `last_bind_rid` / `bind_done` / `bind_applied` |
| | `@@ -5133,16 +5182,144 @@` | `steer_command()` 改走 stage+swap；新增 `bind_command()`（只拒绝不应用）、`bind_checkpoint()`（唯一应用点）、`bind_release()`（INV-B1 回恒等） |
| | `@@ -5428,6 +5605,7 @@` | `request()` 增 `req_rid` |
| | `@@ -5446,6 +5624,10 @@` | GEN 白名单增 `request_id`（仅 GBIND 编译时） |
| | `@@ -5493,7 +5675,7 @@` | 请求起始判据改 `steer.cur().enabled` |
| | `@@ -5565,13 +5747,37 @@` | `INFO prefill_done`（t2）+ 取消路径 `bind_release()` + 检查点调用与 `aborted` 分支 |
| | `@@ -5580,6 +5786,9 @@` | `decode_started` 标记 |
| | `@@ -5641,6 +5850,13 @@` | `INFO decode_start`（t5，只写一次） |
| | `@@ -5671,6 +5887,9 @@` | DONE 前 `bind_release()` |
| | `@@ -5729,6 +5948,11 @@` | 主循环 `GBIND ` 行 → `bind_command()`（不进 `poll_control`） |
| | `@@ -5742,6 +5966,11 @@` | `serve()` 传入 `E.gbind` / `E.gbind_window_ms` |
| | `@@ -5755,7 +5984,11 @@` | `run()` 增 `--gbind` / `--gbind-window` 变量 |
| | `@@ -5804,6 +6040,11 @@` | 参数解析：`--gbind` / `--gbind-window`（夹 [1,5000]） |
| | `@@ -5982,6 +6232,14 @@` | 启动赋值 + 多槽（`--batch>1`）显式拒绝（G6） |
| | `@@ -6006,11 +6264,13 @@` | `--steer-json` 路径改 stage+swap，置 `ProvSticky` |

### 其他（非 T1 / 非 T9a）— 2 个 hunk

| 文件 | hunk 头 | 归属 | 说明 |
|---|---|---|---|
| `q36_engine.cu` | `@@ -5794,6 +6027,9 @@` | `--fixed-experts`（2026-12-05 限制解除轮） | 新增参数：固定专家槽位（=`STRATA_Q36_FIXED_SLOTS`），使残差 dump 逐 bit 可复现 |
| `q36_engine.cu` | `@@ -5832,13 +6073,22 @@` | 同上 | usage 串加 `[--fixed-experts]`；`_putenv_s` / `setenv` 置位并打印提示 |

> 这两个 hunk 混在同一未提交文件里，PR/回退时必须与 T1/T9a 分开讨论：它们既不属于本轮 256 槽，也不属于 GBIND。

## 三、T1 拆分补丁的唯一性与局限

- 产物：`engine_patch/t1_slot256_only.patch`（108 行 / 6941 B）。
- 筛选规则（脚本 `engine_patch/backup_vendor_20261213/_split_t1.ps1`，可重放）：
  1. 整文件纳入：`q4_engine.cu`、`steer_protocol_test.cpp`（全部改动都是 T1）；
  2. 其余文件按 hunk 纳入，条件 = 命中 T1 关键词（`kMaxDirs|kLegacyMaxDirs|max_dirs|dir_slot|旧产物|16 槽|legacy|slot256`）**且**不含 T9a 标识符（`gbind|GBIND|provenance|stage()|swap_bind|cur()|Bind|bind_|Prov*`）。
- 适用性证据（`engine_patch/backup_vendor_20261213/APPLY_CHECK.txt`）：对 `vendor/strata` HEAD 原始文件执行 `git apply --check` **通过（exit=0）**，仅行号偏移（`Hunk #1 succeeded at 1779 (offset -19)`、`#2 at 1882 (offset -23)`、`#3 at 1892 (offset -23)`）。
- **尽力拆分，非逐 hunk 保证**：
  - `q36_engine.cu` 的 `@@ -1883,11 +1915,12 @@` 既是 T1 诊断文案，又含 T9a 的 `s.` → `steer.` 改名，已无法再切；单独应用 T1 补丁后若再叠加 T9a 全量补丁，此 hunk 必然冲突，须人工取舍。
  - T1 的 `.h` 改动（`kMaxDirs=256`）与 T9a 的 `.h` 改动在同一文件相邻，但落在不同 hunk，可独立应用。
  - 本补丁**未 apply、未编译验证**；只做了基线适用性检查。要得到“仅 T1 的二进制”，需应用后重编 q36 与 q4-lite。

## 四、回退命令（三级，详细版见 `backup_vendor_20261213/MANIFEST.md` §还原命令）

```powershell
cd c:\CX-S

# 1) 二进制级（最快；三个档位按需选一）
Copy-Item build\engine\strata-q36.pre-gbind.bak   build\engine\strata-q36 -Force   # 无 GBIND（12/5 22:11）
Copy-Item build\engine\strata-q36.pre-slot256.bak build\engine\strata-q36 -Force   # 有 GBIND、无 q36 T1 回退/诊断（12/13 10:46）
# 当前档（有 GBIND + q36 T1）：build\engine\strata-q36，sha256 ED09F5D2…5824
# q4-lite 二进制自 12/5 起未变，无需切换：build\engine\strata-q4-lite

# 2) 源码级（本次备份 → vendor 工作树，逐字节精确；6 条 Copy-Item 见 MANIFEST.md）
# 3) git 级（丢弃 vendor 全部本地改动 = 同时丢 T1 + T9a + --fixed-experts，不可恢复）
git -C vendor\strata checkout -- engine/cmake/strata_gpu_engine.cmake engine/src/q4lite/q4_engine.cu engine/src/qwen35/q36_engine.cu engine/src/steer/steer_protocol.cpp engine/src/steer/steer_protocol.h engine/src/steer/steer_protocol_test.cpp
git -C vendor\strata status --short   # 期望：空
```

注意：源码回退后必须**重编**才能让二进制与源码一致；当前 `build/engine/build-q36/CMakeCache.txt` 为 `STRATA_GBIND:BOOL=ON`，若只想要“无 GBIND 的源码语义”，还需 `cmake -DSTRATA_GBIND=OFF` 后重编。
