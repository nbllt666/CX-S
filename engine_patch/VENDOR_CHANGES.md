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

---

# 2026-12-20 NFR-1：方向表按活跃层稀疏分配（与 20261213 记录并存，不覆盖）

> 授权：2026-12-20 AskUserQuestion（spec.md「人类授权与口径确认」第 3 项：授权修改 `vendor/strata` q36 引擎方向表按活跃层稀疏分配并重建/复测，目标显存增量 ≤8 MB；按更保守口径 ≤8 MiB）。
> 改前备份：`engine_patch/backup_vendor_20261220/`（含 `MANIFEST.md`、既有 6 文件 sha256、完整改前 diff `vendor_working_pre_nfr1_20261220.patch`、改前二进制 `build/engine/strata-q36.pre-nfr1.bak`）。
> 纯 NFR-1 补丁：`engine_patch/vendor_nfr1_20261220.patch`（相对改前备份，`git apply --reverse --check` 已通过；不包含、也不回退 20261213 的 6 文件改动）。

## 1. 改了什么（5 个文件）

| 文件（vendor/strata 下） | 改动要点 |
|---|---|
| `engine/src/steer/steer_tables.h` | 记录活跃层 `active_layers`；`dirs` 布局改为 `[max_dirs][n_active][hidden]`；新增 `active_layer_count()/layer_is_active()/layer_dirs_host(layer, stride)`；`device_dir_stride()` 改为 `n_active*hidden`；`device_layer_dirs()` 按 active_index 切片（非活跃返回 nullptr）；私有成员 `layer_active_index_/zero_row_/zero_dirs_` |
| `engine/src/steer/steer_tables.cpp` | `load()` 校验仍按文件全层（JSON 1..39 全层、GGUF 全槽全层，layer 0 零行检查/axis 单位化不变）通过后调用 `finalize_active_layers()` 压缩 `dirs` 为仅活跃层；`reset()` 清空活跃/零表状态；`direction()` 非活跃/空槽返回共享零行；`layer_dirs_host()` 活跃层返回紧凑表（stride=n_active*hidden），非活跃层返回惰性共享零表 `[max_dirs][hidden]`（stride=hidden）；`replicate_to_device()` 只分配 `dirs.size()*4`（活跃层）并允许 n_active=0 不分配 dirs；`device_layer_dirs()` 按 active_index 映射 |
| `engine/src/qwen35/q36_engine.cu` | `steer_inject()` 改为 `steer.tables.layer_dirs_host(layer, dir_stride)` 取 host 方向表/行距后调 `steer_apply_layer_launch_pathb`（NFR-1 追加修改；既有 T1/T9a/--fixed-experts 改动保留） |
| `engine/src/q4lite/q4_engine.cu` | `Q4Engine::steer_inject_layer()` 同样改用 `layer_dirs_host()`（NFR-1 追加修改；既有 T1 改动保留） |
| `engine/src/steer/steer_tables_test.cpp` | 更新期望为活跃层紧凑布局（active 层列表、stride=n_active*hidden、device_layer_dirs 映射、非活跃零表），独立编译运行 PASS（`STEER_TABLES_TEST_PASS n=59`） |

**活跃层定义**：layer ∈ [1, num_layers) 中任一方向槽存在非零方向行的层（layer 0 恒非活跃）。loadable 表 `data/generated/emotion171/steer_vectors_loadable.json` 只有 layer 19 活跃（1 层）；legacy 16 槽表 `data/generated/calib_qwen36/steer_vectors.json` 的 layer 1..39 均非零（39 层活跃）。

**非活跃层语义等价**：请求绑定到非活跃层时，`layer_dirs_host()` 返回共享零表（stride=hidden），path-B kernel 的点积/注入量恒为 0（残差不变），审计行/`injected_layers`/`inject_failures` 语义与改前零方向行逐条一致；`STEER_OK` 字段、`steer_bind` 校验/错误串（含 `(loaded max_dirs=N)`）、`has_slot`、layer 范围校验、`INFO steer_audit` 字段均未改动；旧表回退 `kLegacyMaxDirs=16` 路径不变。

**额外收益**：path-B 每次注入上传 `(max_slot+1)*dir_stride` 的临时 host→device 拷贝，行距由 `num_layers*hidden` 变为 `n_active*hidden`（loadable 表 1 层），单次注入临时上传由约 20+ MiB 降到约 0.6 MiB（不影响常驻显存口径）。

## 2. 为什么

改前实测 NFR-1 显存增量 +84 MiB（`vram_delta_emotion171.md` / `.json`）：`SteerTables::reset/replicate_to_device` 按 `max_dirs × num_layers × hidden` 全层常驻（80 MiB）+ axis 0.31 MiB + `audit_dev` 4 MiB。加载表实际只有 layer 19 非零，按活跃层分配后设备端 ≈ `256×1×2048×4` (2 MiB) + axis 0.3125 + audit 4 ≈ 6.31 MiB ≤ 8 MiB。

## 3. 构建与回归证据（2026-12-20）

- `strata-q36` 重建：`build/engine/build-q36` target `strata-q36` 成功（日志 `data/reports/motivation_v2/strata_q36_build_nfr1_20261220.log`）；产物 `build/engine/strata-q36` sha256 `43c73da094b8d4ad66df3b42daf25b22fe1f71c86d67b02c10fb5b54f8f7ac07`（改前 `ed09f5d2…5824`）。
- 语义回归：`data/reports/motivation_v2/nfr1_regression_20261220.json`（脚本 `build/motivation_v2/emotion171/nfr1_regression_20261220.py`）——固定 prompt + `--kv fp16` + greedy：无 steer 31 tokens、STEER(layer 19 / jealous slot 71 / c=0.3) 26 tokens 均改前/改后逐 token 一致；`STEER_OK {"request_id":9001,"units":1,"loaded_dirs":1}` 一致；`INFO steer_audit` 16 个关键字段完全一致（`inject_failures=0`、`identity_ok=true`）。
- 显存复测：`python build/motivation_v2/emotion171/_vram_probe.py` → `data/reports/motivation_v2/vram_delta_20261220.json`（原始 stdout `vram_delta_20261220.raw.log`）：A 无 steer 14451 MiB、B legacy16 14461 MiB、C 256 槽 14457 MiB（各 6/6 采样一致）；**`delta_no_steer_to_256_mib` = 6 MiB ≤ 8 MiB → pass**；`delta_legacy16_to_256_mib` = −4 MiB；已追加至 `vram_delta_emotion171.md/.json`（原 84 MiB fail 保留为历史）。
- q4lite 回归：`cmake --build build/engine/build-q4lite --target strata-q4-lite` 成功（`data/reports/motivation_v2/strata_q4lite_build_nfr1_20261220.log`），产物 `build/engine/strata-q4-lite` 更新（sha256 `8e25d7e6ae2e52a85a09fcbce1ae54271ac9a4bda62da7a292e01ec2d0344a95`）；`--help` 不被该引擎支持（`unknown option --help`，如实记录），`--version` 输出 `strata-q4-lite 0.1.74.2`，strings 含 `--steer-vectors` / `STEER_OK` / `INFO steer_audit`；以 Qwen4 Balanced + PLE-Q4 模型执行 `--serve --steer-vectors build/steer/steer_vectors_q4lite.json` 得到装载横幅 `steer tables ... 16 dirs x 40 layers x 2048 hidden, 4 streams; audit 8192 x 64 slots` + `READY 2048 stop` + STOP 后 exit=0（`data/reports/motivation_v2/strata_q4lite_regression_nfr1_20261220.log`）。

## 4. 还原命令（仅撤销 NFR-1，保留既有 6 文件改动）

```bash
cd /c/CX-S
# 方式 A：精确源码备份还原（推荐）
cp engine_patch/backup_vendor_20261220/steer_tables.h       vendor/strata/engine/src/steer/steer_tables.h
cp engine_patch/backup_vendor_20261220/steer_tables.cpp     vendor/strata/engine/src/steer/steer_tables.cpp
cp engine_patch/backup_vendor_20261220/steer_tables_test.cpp vendor/strata/engine/src/steer/steer_tables_test.cpp
cp engine_patch/backup_vendor_20261220/q36_engine.cu        vendor/strata/engine/src/qwen35/q36_engine.cu
cp engine_patch/backup_vendor_20261220/q4_engine.cu         vendor/strata/engine/src/q4lite/q4_engine.cu
# 方式 B：反向应用纯 NFR-1 补丁
# cd vendor/strata && git apply --reverse ../../engine_patch/vendor_nfr1_20261220.patch
# 二进制级还原（最快，与改前源码一致）
cp -p build/engine/strata-q36.pre-nfr1.bak build/engine/strata-q36
# sha256 期望 ed09f5d26017c9662171fb39a53f1deb16e5bd426bace75536bf8d02a0b75824（记录见 backup MANIFEST.md）
```

还原后如需继续开发，在 WSL 重编：`cmake --build build/engine/build-q36 --target strata-q36 -j` 并复制产物到 `build/engine/strata-q36`（`strata-q4-lite` 同理）。20261213 的 6 文件改动、`vendor_working_20261213.patch`、`backup_vendor_20261213/` 均未改动。

---

# 2026-12-20 seal4 引擎接线（T4：`--kv seal4_lossless` / `--kv seal4_q4`）

> 依据：spec `.trae/specs/execute-seal4-kv-compression/` Task 4 与设计文档 `.trae/documents/20261220_模块0_seal4_KV压缩设计.md`；T2（KVSeal 式无损页）/T3（SealKV 式 K4V4）新文件已就绪。
> 改前备份（新目录，不覆盖 `backup_vendor_20261220/` 与 `backup_seal4_pre_20261220/`）：`engine_patch/backup_seal4_pre_t4_20261220/`（`q36_engine.cu` sha256 `59f19c03…4e7c`、`strata_gpu_engine.cmake` sha256 `fc0051ff…68fe`、改前二进制 `strata-q36.pre-t4.bak` sha256 `533df88ac93bd51936f01783968e576f9b4cb85247bdb2b5cd1620e8d86a9acc`、`MANIFEST.md`）。
> 纯 T4 补丁：`engine_patch/vendor_seal4_20261220.patch`（基准 = T0.3 NFR-1 + T1 KV dump + T2/T3 独立文件；4 文件；`git apply --reverse --check` 通过；sha256 `563a5ac891a1250353728a3db610e038796b123dcf7bf13629b51f7709cdea2f`）。
> 未提交 vendor git；steer 相关文件与既有其它 vendor 文件未改（vendor `git status` 仍为 9 个 M + 4 个 `??` 新文件）。

## 1. 改了什么（4 个文件）

| 文件（vendor/strata 下） | 改动要点 |
|---|---|
| `engine/src/qwen35/q36_engine.cu` | `KvMode` 增加 `KV_SEAL4_LOSSLESS=4`、`KV_SEAL4_Q4=5`；`kv_name` 两个新名；`Seal4Cfg`（默认 block 128 / window 256 / sink 16 / delta 192）与 seal4 计费函数（`seal4_lossless_pool_bytes_part`=`ceil(ctx/16)*13344+16416`、`seal4_q4_pool_bytes_part`=raw ring `(P+B+Δ)` 槽 + `max_blocks`×块字节）；`kv_tok_bytes(..., ctx, s4)` / `kv_bytes_per_token_layer` 计入封页/封块元数据；`kv_row_bytes/kv_scale_bytes` 既有模式不变。新增 per-layer 池（`Sess::kseal/vseal/kraw/vraw`）、`Seal4State`（页 offset/len/cursor、q4 已编码块数）、共享设备 scratch、q4 码表（`build/seal4/cptc_L10_b4_table.bin`，`STRATA_SEAL4_TABLE` 可覆盖）与 T3 工作区；新增 seal4 设备辅助 kernels（lossless 装配/散播、q4 分段拷入 raw ring/gather raw/gather block/scatter）；`layer()` attention 分支新增 seal4 分支：`k_attn_prep_h` 写新行到 FP16 scratch `k16/v16`（`[kvh][ctx][pos][HD]`）→ `seal4_write_chunk`（编码页 / 封块）→ `seal4_build_f16`（解码/汇聚 `[0,npos)` 到 `k16/v16`）→ 原 prompt GEMM（K/V 指针按 ctx 步距）或原 `k_attn_part16` 读 `k16/v16`；`alloc_session` 为 seal4 分配池；banner 打印实际 KiB/token 与 capacity；`--kv` 解析新增 `seal4_lossless|seal4-lossless|seal4_q4|seal4-q4`；新增 `--seal4-block/--seal4-window/--seal4-sink/--seal4-delta`；fail-fast（退出码 2）；`--kv-resident` 显式拒绝；seal4 下 `use_graph=false`、`ckpt_n=0`、`copy_session` 跨会话拒绝 |
| `engine/cmake/strata_gpu_engine.cmake` | `strata_qwen35` 源列表登记 `src/qwen35/q36_seal4_lossless.cu` 与 `src/qwen35/q36_seal4_trellis.cu`（保留既有 `STRATA_GBIND` 等改动） |
| `engine/include/strata/kernels/kv_seal4_lossless.hpp` | T2 新文件：追加 2 个设备侧异步包装声明（`kv_seal4_encode_page_async_cuda` / `kv_seal4_decode_page_async_cuda`）；既有 API/格式/常量未变 |
| `engine/src/qwen35/q36_seal4_lossless.cu` | T2 新文件：追加对应 2 个设备侧异步包装实现（复用原 encode/decode kernel，无 host 拷贝；不改格式字节）；T3 两个文件未改 |

## 2. 接线要点与 fail-fast

- **写入**：lossless 每 16 token 一页（K/V 各自成页，页头 32 B + 12-bit 主码 + 有界逃逸表 + CRC32 + RAW 回退，格式见 T2 头文件）：部分页以 RAW 存放、满页由 T2 kernel 压缩或 RAW；旧单元 BF16 位型从旧 RAW 页 payload 读取，新单元由 FP16（`k_attn_prep_h` 结果）经 RNE 转 BF16；页按 token 顺序打包进每层每部分 arena（容量 `ceil(ctx/16)*13344 + 16416`，含 RAW/尾页余量）。q4：新 token 的 FP16 行先按 seal 阈值分段拷入每层每部分 raw ring（`P+B+Δ` 槽：sink `[0,P)` 固定槽 + 环形窗口槽），到 `T ≥ P+(j+1)B+Δ` 时从 ring gather 成 `[B][HKV][HD]` → T3 encode（RHT → BMS → per-token scale → CPTC L=10 4-bit Viterbi）→ 写入块池（header 16 B + mean 1024 B + scale 512 B + codes 32768 B = 34320 B/块，默认 B=128/HKV=2/HD=256）。
- **读取**：每层 attention 前重建 `k16/v16`（`[kvh][ctx][pos][HD]` FP16 暂存，首版正确性优先、未融合）：lossless 逐页 T2 decode（校验 header/CRC/status）→BF16→FP16 scatter；q4 先 gather raw（sink+未 seal 尾部），再逐 sealed block T3 decode→scatter 覆盖 sealed 区。随后 prompt chunk（`T > 8`）使用原 cuBLAS FP16 GEMM（K/V 基址按 `kvh*ctx*HD` 步距），小 T/decode 使用原 `k_attn_part16` 读取 `k16/v16`。
- **fail-fast（READY/模型加载前，退出码 2，消息明确）**：未知 `--kv` 值；`--kv-resident`（任何模式均拒绝，q36 无 KV streaming/resident）；seal4 参数非整数；`B%32!=0` / `B∉[32,256]` / `P∉[0,64]` / `W∉[B,1024]` / 违反 `B<Δ≤W` 或 `P<W`（复用 T3 `kv_seal4_tr_validate_frame`）；`seal4_lossless` 传 `--seal4-*`；非 seal4 模式传 `--seal4-*`；seal4 下 `--batch >1` / `--batch-mtp` / `--mtp >0` / `--vision`；`head_dim!=256`（lossless 还需 `n_head_kv==2`，在 `init()` 分配池前检查）；`STRATA_KV_DUMP_DIR` 仍仅允许 `--kv fp16/fp32`（T1 既有检查）；q4lite `strata-q4-lite` 的 `--kv` 解析拒绝 `seal4_*`（退出码 2）。缺省 `--kv` 仍为 `fp32`。
- **banner**：ctx 2048 下 `--kv seal4_lossless (1.64 KiB per token, per attention layer)`（arena 1724448 B/层/K 或 V，capacity 2048 tokens）、`--kv seal4_q4 (0.79 KiB per token, per attention layer)`（raw ring 344064 B/K 或 V + 14×34320 B 块，K+V 池 1649088 B/层，capacity 2048 tokens）；detail 行打印页/帧参数。既有 fp16/fp32/int8/q4 banner 不变。
- **限制（v1）**：单会话（拒绝 `--batch>1`）、无 `--vision`、`--mtp>0` 拒绝；`--mtp 0` 时 GGUF 的 MTP block 仍加载但从不运行 attention（其层槽位已分配未使用）；seal4 关闭 decode CUDA graph 与 GDN checkpoint resume（`ckpt_n=0`）；`copy_session` 跨会话被拒绝。

## 3. 构建与回归证据（2026-12-20）

- **构建**：`build/engine/build-q36` target `strata-q36` 成功；日志 `data/reports/motivation_v2/strata_q36_build_seal4_20261220.log`（`[1/5] q36_seal4_lossless.cu`、`[2/5] q36_seal4_trellis.cu`、`[3/5] q36_engine.cu`、`[5/5] Linking strata-q36`）；产物 sha256 `de5aafe81e6af00ab83e815c7a5272b8f0bf892c5c9529264277235876df31fe`（`build/engine/build-q36/strata-q36` 与 `build/engine/strata-q36` 一致）。
- 备注：同源重复 link 的 CUDA 产物 sha256 可能不同（工具链链接非确定性）；本表回归与冒烟使用的二进制为 `de5aafe8…f31fe`，已置于 `build/engine/build-q36/strata-q36` 与 `build/engine/strata-q36`。
- **`--kv fp16` 回归**（固定 prompt `请用一句话描述你此刻的心情。`=7 token，greedy 64）：改前 `533df88a…a9acc` vs 改后 `de5aafe8…f31fe` token **64/64 逐 token 一致**，banner 既有数值逐字一致（`context 2048 cells, prompt chunk 256, MTP block loaded, K / V cache --kv fp16 (2.00 KiB per token, per attention layer)`）；日志 `data/reports/seal4/{smoke_fp16_pre.log,smoke_fp16_post.log,smoke_fp16.log}`、`smoke_fp16_compare.json`。默认 `--kv` 缺省（fp32）8 token smoke exit 0（`smoke_default_fp32.log`，banner `fp32 (4.00 KiB per token, per attention layer)`）。
- **`--kv seal4_lossless` 真机**（7-token prompt，64 tokens，exit 0）：banner `seal4_lossless: 16-token pages (...) page arena 1724448 B per layer per K/V, 1.64 KiB per token per attention layer, capacity 2048 tokens`；`gen:` 64 tokens（前 17 token 与 fp16 一致，其后因 fp16→bf16 舍入在近并列处翻转而分叉；无 NaN/乱码/崩溃）；日志 `smoke_seal4_lossless.log`。
- **`--kv seal4_q4` 真机**（7-token prompt，64 tokens，exit 0）：banner `seal4_q4: sink P=16, window W=256, block B=128, delta=192 (first seal at T>=336), raw fp16 ring 344064 B per K/V, sealed blocks max 14 x 34320 B, K+V pool 1649088 B per layer, 0.79 KiB per token per attention layer, capacity 2048 tokens`；`gen:` 64 tokens（短上下文 <336 无 sealed block，与 fp16 逐 token 一致）；日志 `smoke_seal4_q4.log`。
- **长 prompt 冒烟**（`p05_zh_river_long` 337 tokens，触发 q4 默认帧 block 0 在 T≥336 seal；64 tokens greedy；三种模式 exit 0）：`smoke_long_{fp16,seal4_q4,seal4_lossless}.log`；q4 首 token 与 fp16 一致后分叉（4-bit 有损），lossless 前 17 token 一致后分叉（bf16 舍入）。
- **serve 模式**（`--serve`，READY + `GEN 64 temperature=0 seed=0` 请求）：`seal4_q4` / `seal4_lossless` 均 `READY 2048 stop`，banner 同上；请求在 EOS token 248044 处自然 `DONE ... stop`（分别 31 / 26 tokens，无 NaN/乱码），exit 0；日志 `smoke_serve_{seal4_q4,seal4_lossless}.log`、`smoke_serve_summary.json`。
- **错误路径 16 例**（`data/reports/seal4/smoke_errors.log`，脚本 `build/seal4/t4_smoke_errors.sh`）：未知 `--kv`（`--tokens` 与 `--serve`）、`--kv-resident`（单独/配 seal4）、`--seal4-block 100`（B%32）、`--seal4-sink 300`（P 越界）、`--seal4-delta 100 ≤ B`、`--seal4-block 512`、`seal4_lossless` 传 `--seal4-block`、`fp16` 传 `--seal4-sink`、`seal4_q4 --batch 2` / `--mtp 1` / `--vision`、`seal4_lossless --batch 2`、`--seal4-block abc`、q4lite `--kv seal4_q4` → 全部 exit 2 且报错明确。
- **T2/T3 单测重跑**（T2 接口追加后，GPU1）：`kv_seal4_lossless_test` `cases=18/18` PASS（CPU/CUDA 页字节一致）；`kv_seal4_trellis_test` `checks=97 fails=0 cases_ok=6/6 all_pass=1`；日志 `t2_t3_retest_t4_20261220.log`（同时刷新 `kvseal_cuda_{build,test}.log`、`kvseal_cuda_result.json`、`sealkv_cuda_{build,test}.log`）。

## 4. 精度边界（如实声明）

- `seal4_lossless` 的「无损」指 **codec 对 BF16 位型重建 bit-exact**（T2 单测 100%）；真实引擎 KV 为 FP16：写入前 `fp16→bf16`（RNE）、读回 `bf16→fp16`，这两步有舍入（fp16 非正规数更明显）且 **不计入无损承诺**；因此真机 `seal4_lossless` 输出与 `fp16` 并非逐 token 一致（见 p05 前 17 token 一致后分叉）。
- `seal4_q4` 以 FP16→FP32 进入 RHT/BMS/量化，损失读数见 T3 `data/reports/seal4/sealkv_codec.json`；sink/window/未 seal 区保持 FP16；默认参数仅 `T ≥ P+B+Δ = 336` 后出现 sealed block。
- **性能仅诊断、未作闸门**：首版每层 attention 前重建 FP16 scratch（lossless 页 CRC 由单线程 kernel 计算），7-token prompt 64 tokens：lossless 约 15 tok/s（`--tokens`）、q4 约 31–35 tok/s；长 prompt 337 tokens 的 lossless 解码约 3.5 tok/s。sm86 上未优化。
- **部署提示**：`seal4_q4` 启动时需 `build/seal4/cptc_L10_b4_table.bin`（或 `STRATA_SEAL4_TABLE` 指定路径；模型无关固定码表，sha256 `faba490a…094720`），本轮未内嵌进二进制；`seal4_lossless` 无外部文件依赖。

## 5. 还原命令（仅撤销 T4，保留 T0.3/T1/T2/T3 改动）

```bash
cd /c/CX-S
cp -p engine_patch/backup_seal4_pre_t4_20261220/q36_engine.cu vendor/strata/engine/src/qwen35/q36_engine.cu
cp -p engine_patch/backup_seal4_pre_t4_20261220/strata_gpu_engine.cmake vendor/strata/engine/cmake/strata_gpu_engine.cmake
cd vendor/strata && git apply --reverse --check ../../engine_patch/vendor_seal4_20261220.patch && \
  git apply --reverse ../../engine_patch/vendor_seal4_20261220.patch   # 同时移除 T2 两文件中的 T4 设备侧包装
cd /c/CX-S && cp -p engine_patch/backup_seal4_pre_t4_20261220/strata-q36.pre-t4.bak build/engine/strata-q36
sha256sum build/engine/strata-q36   # 回到 533df88ac93bd51936f01783968e576f9b4cb85247bdb2b5cd1620e8d86a9acc
```

回退源码后如需续编：`wsl -d Ubuntu-24.04 -u root -- bash -lc 'cd /mnt/c/CX-S && cmake --build build/engine/build-q36 --target strata-q36 -j'`。既有 `backup_vendor_20261220/`、`backup_seal4_pre_20261220/`、`vendor_nfr1_20261220.patch`、`vendor_seal4dump_t1_20261220.patch` 均未改动。

---

# 2026-12-20 T9 代码发布：vendor git 提交 + 码表随包 + 独立克隆自洽（cx_steer 头文件内置）

> 背景：T9 把 `vendor/strata` 本地改动整理为 git commit 并推送到 `git@github.com:nbllt666/Strata-turbo-steel.git` 分支 `turbo-steel`（保留 `origin=https://github.com/Niko1221/Strata.git` 与上游历史；不 force-push）。
> 提交（vendor 本地 `main`）：`8d26c80e992ec5544a83d7e6e1bd4977571ce029`（T1/T9a/--fixed-experts/NFR-1/T1 dump/T2/T3/T4 seal4 + 码表 + 文档）→ `1b8cdc44ddf6648d5ee887e5b0c1fc8b646955d5`（内置 cx_steer 头文件）。
> 远端：`Strata-turbo-steel` 的 `refs/heads/turbo-steel` = `1b8cdc44d…`；远端 `main`（`1503ce9f3b2b175c7b1feb74c1f2dd5cf58656e2`，上游镜像）未触碰。日志 `data/reports/release/strata_push.log`。

## 1. 改了/新增了什么（T9 增量，均未改 seal4/steer 运行语义与默认路径）

| 文件（vendor/strata 下） | 改动 | 说明 |
|---|---|---|
| `data/seal4/cptc_L10_b4_table.bin` | 新增（4096 B） | `seal4_q4` 固定 CPTC 码表随仓库交付副本，sha256 `faba490a3485d35904aa4c4cbe463ccf569a54333f7a7f380ed686d1ad094720`（与 `build/seal4/cptc_L10_b4_table.bin` 逐字节一致）。**引擎默认查找路径未改**（仍为相对启动 CWD 的 `build/seal4/cptc_L10_b4_table.bin`，可用 `STRATA_SEAL4_TABLE` 覆盖） |
| `CXS_SEAL4.md` | 新增 | fork 说明：seal4 两个 `--kv` 模式与参数、码表两种用法（拷到默认路径 / `STRATA_SEAL4_TABLE`）、精度边界、`--update`（`git pull --ff-only`）边界、一键安装未改 |
| `engine/include/cx_steer/scalar_step.hpp`、`engine/include/cx_steer/steer_types.hpp` | 新增 | 2026-12-05 STEER 本地提交引入的 `#include <cx_steer/...>` 原先只在父仓 `CX-S/include/cx_steer/`（cmake 用 `../../../include` 相对定位），**独立克隆 Strata 时该路径不存在会编译失败**。两文件自包含（仅 std 头），内置到 `engine/include/cx_steer/` 后：`strata_qwen35` 已有 `PUBLIC include`（`engine/include`）、`q4lite_core` 已有 `PUBLIC ${engine_root}/include`，**无需改 CMake**。sha256 与父仓原件逐字节一致（`89507653…cd05`、`2b2d5409…cb6d`） |

- 纯补丁：`engine_patch/vendor_t9_headers_20261220.patch`（`git diff 8d26c80e9 1b8cdc44d`，280 行，sha256 `4e806276…2339`）。码表为二进制，不放进文本 patch，以 sha256 记录。
- 未改：`START-HERE.bat`、`UPDATE.bat`、`setup.sh`、`terminal/setup.py`、`docs/SOURCE_INSTALL.md`（与上游/父仓逐字节一致；`git ls-files -s` 中 `setup.sh` 为 `100755`）。既有 `q36_engine.cu`/`strata_gpu_engine.cmake` 等 9 个改动文件与 4 个 seal4 新文件内容不变。
- 独立克隆的副作用：`strata_gpu_engine.cmake`/`src/q4lite/CMakeLists.txt` 在找不到 `${...}/include/cx_steer/scalar_step.hpp` 时会打印一条 configure WARNING（文案「... will not compile」）；内置头文件位于 `engine/include/` 已被 target include 覆盖，警告为文案层面，不影响编译。未改 CMake 以保持与既有 patch（`vendor_seal4_20261220.patch` 等）一致。

## 2. 构建/冒烟证据（新克隆）

见 `data/reports/release/strata_oneclick_verify.log`、`data/reports/release/oneclick_smoke/oneclick_smoke_summary.json` 与 `data/reports/release/strata_push_and_oneclick.{json,md}`：
新克隆（`Strata-turbo-steel` `turbo-steel` @ `1b8cdc44d…`）在 WSL 按 `docs/SOURCE_INSTALL.md` 的直接 CMake 构建步骤（Ninja / CUDA 13.3 / sm86，默认 `STRATA_GBIND=OFF`）构建 `strata-q36` 并通过 `--kv fp16` / `--kv seal4_q4`（码表走拷贝到默认路径 `build/seal4/`）/ `--kv seal4_lossless` 的 `--serve` READY + GEN 冒烟。

## 3. 本地 CX-S 回归口径

- 未重建父仓 `build/engine/strata-q36`（T9 仅新增头文件与文档，未改任何被 `strata_qwen35` 编译的源文件；新头文件与父仓 `include/cx_steer/` 原件逐字节一致，include 顺序变化不改变内容）。T4 的 fp16 64/64 逐 token 一致证据（`data/reports/seal4/smoke_fp16_compare.json`）保持有效。
- 新克隆独立构建的 `strata-q36`（默认 flags，无 `-fmad=false -ftz=false`、`STRATA_GBIND=OFF`）仅用于发布验证冒烟，**不复用为父仓二进制**；父仓二进制仍为 `de5aafe8…f31fe`（见上文 T4 节）。

## 2026-12-20 T5b：`STRATA_KV_DUMP_DECODE=1`（STEER 注入轨迹 decode KV dump，默认关闭）

- **提交**：`d91aaae62b60bf9f0780e06c96a61da7da01cf68`（父 `1b8cdc44d`；分支 `turbo-steel`，已推送 `git@github.com:nbllt666/Strata-turbo-steel.git`；非 force，远端 main 未动）。
- **文件**：`engine/src/qwen35/q36_engine.cu`（+15/−3：`kv_dump_decode_mode` 解析 `STRATA_KV_DUMP_DECODE`；`process()` n==1 decode 路径在开启时临时置 `kv_dump_prompt=true` 并走 eager forward；CLI 末尾调用 `E.kv_dump_flush()` 合并落盘 prompt+decode）、`CXS_SEAL4.md`（新增第 5 节用法与边界）。
- **行为**：环境变量未设置/为 `0|false|off` 时与之前逐字节一致；开启后仅在 `--kv fp16/fp32` 的 `--tokens` 路径捕获 decode 单步 Q/K/V（层由 `STRATA_KV_DUMP_LAYERS` 控制，默认 `3,15,27,39`），`engine_meta.json` 的 `tokens` 为 prompt+decode 总数；与 `--steer-json` 配合复现注入轨迹（prompt prefill 不注入=W1、decode 单步注入=W2）。
- **证据**：T5b 测量 `data/reports/seal4/t5b_injection_consistency.{json,md}`（测量时用同源本地实验构建 `f45149cf…2cca`；此提交为其正式入库）；发布回归 `data/reports/seal4/t5b_publish_regression.json`（新二进制 sha `bec8b9ed7ec6660e5326c24af6d6d9efb56a112efabdae11caa68ee1a64f0119`：fp16 64 tokens 与 T4 `de5aafe8` 基线逐 token 一致、seal4_q4/seal4_lossless 8-token 冒烟 rc=0、decode dump 冒烟 `tokens=3`/12 文件）；补丁 `engine_patch/vendor_t5b_decode_dump_20261220.patch`（sha `76cacfcd…73ac`）；推送日志 `data/reports/release/strata_push_t5b.log`（`1b8cdc44d..d91aaae62 main -> turbo-steel`，ls-remote 确认 `refs/heads/turbo-steel`=`d91aaae62…`，远端 `main`=`1503ce9f…` 未动）。
- **回退**：`git revert d91aaae62` 或删除环境变量使用；默认路径不受影响。`build/engine/strata-q36` 已按本提交重建。

## 2026-12-26 B3 实验：prefill 相位注入（`steer_phase=true`，实验性、未提交）

- **授权**：人类 2026-12-26「AB」+「B2 B3 并行」——B3 prefill 注入路径实验（诊断用；不 promote、不改 `public/`、106 保持 draft）。
- **文件**：`engine/src/qwen35/q36_engine.cu`（+16/−14，未提交工作树改动；`q4_serve.hpp` 未改——q4lite 试改已回退，留档 `engine_patch/vendor_prefill_q4lite_NOT_USED_20261226.patch`）：
  1) `process()` prefill 块 L5008 `forward(...)` 第 6 参数 `steer_phase=true`；
  2) `steer_load()` L2256 `res_host` 按 `tmax * N * 4` 分配（原 `kVerify * N * 4`）；
  3) `steer_inject()` L2408 宽度闸 `T > kVerify` → `T > tmax`；
  4) `steer_inject()` L2445–2450 审计回写 H2D 改 `cudaMemcpy2DAsync` 覆盖 `T` 行（T=1 逐字节等价；修 T>1 审计被抹零）；
  5) 注释同步；静态测试 `tests/test_q36_steer_integration.py` 断言更新（decode+prefill 传 true、verify 不传；q36 静态 9 passed/2 deselected；q4lite 静态 11 passed/2 deselected）。
- **备份/补丁/sha**：`engine_patch/backup_vendor_prefill_q36_20261226/q36_engine.cu`（改前 sha `5ef96ff5cf2178a8a08742b2a5d760abbbde8a15612a1eb9e7c8de32790c724e`）；改后 `a206dd179b7bd46bf844a2cc11d7a738126b57301d566c883a87960dfcd96db2`；补丁 `engine_patch/vendor_prefill_q36_20261226.patch`（sha `1b592827400c2633bb1ce41d6ecdb9efd44c473d448da72b74a3d4ce0c7d8cbe`，7567 B，可前向 apply / reverse check 通过）；构建日志 `data/reports/motivation_v2/strata_q36_build_prefill_20261226.log`（exit 0；日志含既有 warning（行 2038/3701/3939/317/351/2515 及头文件，位于未改动行）；缺改前同 flags 日志，未独立证明"无新增 warning"——GN-004 W-7 登记）。
- **二进制**：旧 `bec8b9ed7ec6660e5326c24af6d6d9efb56a112efabdae11caa68ee1a64f0119` → 新 `a3fa038b024ed16ffb7e5a7ebc5d37c8c0a4f574119a3449b6d24ffd57d6531f`；备份 `build/engine/strata-q36.noprefill_20261226.bak` / `strata-q36.pre-prefill-20261226.bak`（同一旧 sha，未动）。
- **行为/影响面**：`--serve` 路径：无 steer 请求逐 token 不变（B3 回归 p00/p01 与 A baseline 一致）；启用 steer 后 prefill 与 decode 均注入、audit 计入 prefill 行（`injected_layers = 5×(prefill chunk 数 + decode forward 数)`）；`--steer-json` 一次性路径 warmup 期现在也会注入（会改变标定/对拍脚本数值口径，**未加门控，需后续裁决**）；`--mtp>0` verify 窗口不注入；`--batch N` 多槽 decode 不注入；`RESUME` 复用前缀不重读不注入。
- **回退**：`cp engine_patch/backup_vendor_prefill_q36_20261226/q36_engine.cu vendor/strata/engine/src/qwen35/q36_engine.cu` 并从 `build/engine/strata-q36.noprefill_20261226.bak` 恢复二进制（或 `git -C vendor/strata checkout -- engine/src/qwen35/q36_engine.cu` 仅回退到未提交前，注意会同时丢失既有未提交改动，不推荐）；本轮**未提交 git**。
