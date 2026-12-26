# T9 验收：NFR-1 显存增量核查（emotion171）

- 生成日期：2026-12-19
- 核查对象：`.trae/specs/expand-emotion-directions-171/spec.md` NFR-1
- 结论：**fail（已实测）**

## 1. requirement

> **NFR-1 显存**：256 × 2048 × 4B ≈ 2 MB 方向表，常驻；显存增量 ≤8 MB。

对应 `checklist.md` 第 19 行 B 段未勾选项：「显存增量 ≤8 MB。缺口：本次未测，无独立读数（只有 `256 dirs x 40 layers x 2048 hidden` 的装载横幅，不足以推到显存增量）」。

## 2. interpretation（口径解析）

1. **「256 × 2048 × 4B ≈ 2 MB」是单层单位方向表**：256 × 2048 × 4 = 2,097,152 B = **2.000 MiB**（2.097 MB）。
2. **引擎实际 steer table 是「全槽 × 全层」常驻分配**，不是单层：
   - 布局 `dirs[slot][layer][hidden]` → device `[max_dirs][num_layers][hidden]`；
   - 加载时按 `max_dirs`（加载器取 `kMaxDirs = 256`）一次性分配所有 layer 1..39 的行；
   - 另有 `axis[layer][hidden]`、`omega[layer][n_streams]`、`tau[layer]`，以及 steer 特性专属的 device 审计缓冲 `audit_dev[8192][64]`。
3. 因此 NFR-1 的「显存增量」只能对应以下两种口径之一，二者均须对照实际分配：
   - **口径 A（推荐，引擎实际增量）**：启用 `--steer-vectors`（256 槽表）相对不启用 steer 的 GPU 显存增量；
   - **口径 B（相对旧 16 槽表）**：256 槽表相对 legacy `max_dirs=16` 表的增量；
   - 若仅按「单层 2 MB」字面口径，则只统计一层方向表，但这与引擎实际全层常驻实现不一致，不能代表真实显存增量。

## 3. 源码依据（只读）

| 位置 | 内容 |
| --- | --- |
| `vendor/strata/engine/src/steer/steer_tables.h:17-24` | 每卡一份完整全表：`dirs[slot][layer][d]`、`axis[layer][d]`、`omega[layer][s]`、`tau[layer]` |
| `vendor/strata/engine/src/steer/steer_tables.cpp:467-477` | `reset()` 分配 host `dirs = max_dirs*num_layers*hidden`、`axis = num_layers*hidden` |
| `vendor/strata/engine/src/steer/steer_tables.cpp:885-914` | `replicate_to_device()`：`cudaMalloc(dirs, dirs.size()*4)` + `cudaMalloc(axis, axis.size()*4)`，每卡整表复制 |
| `vendor/strata/engine/src/steer/steer_tables.cpp:981-1010` | `omega_bytes = num_layers*n_streams*4`、`tau_bytes = num_layers*4`，`cudaMalloc` + `cudaMemcpy` |
| `vendor/strata/engine/src/qwen35/q36_engine.cu:1693-1701` | `SteerRun`：`kAuditRows=8192`；`audit_dev` 为 `[kAuditRows][kMaxUnits]`、COLD 期 `cudaMalloc`；`audit_host` 为 pinned 镜像；`res_host` 为 host 暂存 |
| `vendor/strata/engine/src/qwen35/q36_engine.cu:1800-1860` | `steer_load()`：按 `kMaxDirs=256` load（旧表回退 `kLegacyMaxDirs=16`）→ `replicate_to_device(1)` → `upload_omega_tau()` → `cudaMalloc(audit_dev, 8192*64*8)` → `cudaMallocHost(audit_host, 同大小)` → `cudaMallocHost(res_host, kVerify*hidden*4)`；并打印装载横幅 |
| `vendor/strata/engine/src/qwen35/q36_engine.cu:1799` | qwen3.6 `n_streams = 1` |
| `vendor/strata/engine/src/steer/steer_protocol.h:27-31` | `kMaxUnits=64`、`kMaxDirs=256`、`kLegacyMaxDirs=16`、`kLayerMax=39` |
| `vendor/strata/engine/src/steer/steer_protocol.h:46-55` | `sizeof(SteerAuditSlot) == 8`（每 token 每 unit 8B） |
| `vendor/strata/engine/src/qwen35/q36_engine.cu:1643,1845` | `kVerify=8`；`res_host` 为 8×2048×4 B = 64 KiB **pinned host**（非显存） |
| 实测装载横幅（`data/reports/motivation_v2/t7_injection_12.json:10`） | `256 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots` |
| `build/motivation_v2/emotion171/t7_build_loadable.py:44-46,127-160` | 实际加载表 `hidden=2048, num_layers=40, max_dirs=256`（仅 24 个槽带非零方向，其余零行） |

## 4. 计算上下界（MB / MiB）

按 `hidden=2048`、`num_layers=40`、`max_dirs=256`、`n_streams=1`、`sizeof(SteerAuditSlot)=8`：

| 项 | 公式 | 字节 | MiB | MB（10^6） |
| --- | --- | ---: | ---: | ---: |
| 单层方向表（NFR 字面 2 MB） | 256×2048×4 | 2,097,152 | 2.000 | 2.097 |
| 全层方向表 `dirs` device | 256×40×2048×4 | 83,886,080 | 80.000 | 83.886 |
| Assistant Axis `axis` device | 40×2048×4 | 327,680 | 0.3125 | 0.328 |
| `omega` device | 40×1×4 | 160 | 0.00015 | 0.00016 |
| `tau` device | 40×4 | 160 | 0.00015 | 0.00016 |
| `audit_dev` device | 8192×64×8 | 4,194,304 | 4.000 | 4.194 |
| **设备端合计（256 槽）** | — | **88,408,384** | **84.3125** | **88.408** |
| 设备端合计（不含 audit_dev 的下界） | dirs+axis+omega+tau | 84,214,080 | 80.3126 | 84.214 |
| 旧 16 槽设备端合计（对照） | 16×40×2048×4 + axis + 4 MiB | 9,765,120 | 9.3125 | 9.765 |
| 16→256 增量（源码推算） | — | 78,643,264 | 75.000 | 78.643 |
| pinned host（不计入显存） | audit_host 4 MiB + res_host 64 KiB | 4,259,840 | 4.0625 | 4.260 |

- **不启用 steer → 启用 256 槽表：源码推算 84.31 MiB；下界（不含审计缓冲）80.31 MiB。**
- **旧 16 槽 → 256 槽：源码推算 75.00 MiB。**
- 单层字面值 2.00 MiB 仅在「只常驻一层」假设下成立，与引擎全层 `dirs[max_dirs][num_layers][hidden]` 实现矛盾。

## 5. 实测结果（measured=true）

**方法**：`build/motivation_v2/emotion171/_vram_probe.py` 在同一台机器、同一模型档（`/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`，`--max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --serve`，`CUDA_VISIBLE_DEVICES=1`）顺序启动三次引擎，等待 `READY 2048 stop` 后以 `nvidia-smi -i 1 --query-gpu=memory.used` 采样 6 次（每次间隔 0.5s，读数稳定无波动），随后发送 `STOP` 回收；三次启动前/退出后 GPU1 均为 17 MiB。

| 配置 | 表 | READY 后 GPU1 显存（MiB） | 相对 A 增量 | 相对 B 增量 |
| --- | --- | ---: | ---: | ---: |
| A 无 `--steer-vectors` | 无 | 14451（6/6 采样一致） | — | — |
| B `--steer-vectors` legacy 16 槽 | `data/generated/calib_qwen36/steer_vectors.json` | 14461（6/6 一致） | +10 MiB | — |
| C `--steer-vectors` 256 槽（本 NFR 对象） | `data/generated/emotion171/steer_vectors_loadable.json` | 14535（6/6 一致） | **+84 MiB** | **+74 MiB** |

- **实测 A→C 显存增量 = 84 MiB（≈88.1 MB）**，与源码推算 84.3125 MiB 吻合（nvidia-smi MiB 取整）。
- **实测 B→C 显存增量 = 74 MiB**，与源码推算 75.0 MiB 吻合（MiB 取整/分配器差异）。
- 三次启动均正常 `READY` 并 `STOP` 退出（exit=0），未修改任何源码、模型、公共契约或既有证据；`audit_host`/`res_host` 为 pinned host，不计入 nvidia-smi 显存读数。

原始装载横幅（stderr）：
- B：`strata-q36: steer tables /mnt/c/CX-S/data/generated/calib_qwen36/steer_vectors.json (json): 16 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots`
- C：`strata-q36: steer tables /mnt/c/CX-S/data/generated/emotion171/steer_vectors_loadable.json (json): 256 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots`
- A：`strata-q36: --steer-vectors not given: \`STEER\` lines are refused and the engine runs identically`

## 6. verdict

**fail**

- 以「引擎实际显存增量」口径：A→C = **84 MiB > 8 MB**，远超 NFR-1 上限（超 10.5 倍）；
- 即使按「256 槽相对旧 16 槽」口径：B→C = **74 MiB > 8 MB**，仍 fail；
- 即使只计方向表本体（不含 4 MiB 审计缓冲）：80.31 MiB > 8 MB，仍 fail；
- 只有按「单层 2 MB」字面口径才是 2.00 MiB ≤ 8 MB，但引擎实现是全层常驻（`[256][40][2048]`），该口径不成立。根因：`SteerTables::reset/replicate_to_device` 按 `max_dirs × num_layers × hidden` 整表分配，其中只有 2 MB 是单层大小，40 层放大了 40 倍；且 steer 特性另分配 4 MiB device 审计缓冲。

## 7. 复现命令

```bash
# 受控实测（约 3 分钟，GPU1 空闲时执行；顺序测 A/B/C 三配置）
python build/motivation_v2/emotion171/_vram_probe.py

# 源码推算复核（字节）
python -c "h,L,D=2048,40,256; s=lambda *x:__import__('functools').reduce(lambda a,b:a*b,x); \
d=s(D,L,h,4); a=s(L,h,4); au=s(8192,64,8); print('dirs_MiB',d/2**20,'axis_MiB',a/2**20,'audit_MiB',au/2**20,'total_MiB',(d+a+au)/2**20)"
```

## 8. Unblock Condition

1. 若 NFR 阈值 8 MB 为硬约束：需改引擎分配策略（例如仅按标定/启用的层分配、或按已用 `slot` 稀疏分配/按需加载，把常驻 device 方向表压到 ≤8 MB 并复测）。改 `vendor/strata` 属受控资产变更，需人工授权与回归；当前仅做核算，未改动。
2. 若接受「全层 256 槽约 84 MiB」为实际成本：需人类裁决修订 NFR-1 口径（明确是按单层 2 MB 记账还是按引擎整表 84 MiB 记账，并把上限调整到与之匹配），再由主线程回填 spec/checklist 并登记为已裁决偏差。
3. 复核新口径时重跑同一探针（A/B/C 三配置），以 `delta_no_steer_to_256_mib` 为准。

## 9. 证据与边界

- 本报告与 `data/reports/motivation_v2/vram_delta_emotion171.json` 为本次唯一新增报告；临时探针脚本 `build/motivation_v2/emotion171/_vram_probe.py` 已保留路径记录。
- 未改 `public/`、`vendor/`、`cx_*`、`configs/`、`tests/` 或任何既有证据文件。
- 实测边界：单卡 RTX 3080 20480 MiB、单次启动/配置、nvidia-smi 以 MiB 取整；使用 T7 现有 draft/test_only 方向表（`max_dirs=256`，仅 24 槽非零），分配量只取决于 header 的 `max_dirs/num_layers/hidden`。
- 当前 subagent 上下文无法拉起 GN-004：请主线程对本产出执行 GN-004 审查或人工替代审查。

---

# 2026-12-20 NFR-1 修复后复测（方向表按活跃层稀疏分配）

> 历史记录保留：以上 2026-12-19 的 `+84 MiB → fail` 结论为改前实测，不删除、不改写。
> 本节为 T0.3 改 vendor/strata 后（`SteerTables` 仅常驻活跃层：loadable 表仅 layer 19 活跃=1 层）的复测读数。

## 1. 改动摘要（改前 → 改后）

- 改前：`dirs[256][40][2048]` fp32 host 80 MiB + device 80 MiB；axis 0.3125 MiB；audit_dev 4 MiB → 设备端 ≈84.31 MiB（实测 +84 MiB）。
- 改后：`dirs[256][1][2048]` fp32（仅活跃层 layer 19）host 2 MiB + device 2 MiB；axis 全层 0.3125 MiB；audit_dev 4 MiB → 设备端 ≈6.31 MiB（预期）。
  - 活跃层定义：layer ∈ [1, num_layers) 中存在任一槽非零方向行的层（layer 0 恒非活跃）；加载校验仍按 JSON 全层（1..39）完整通过后再压缩常驻。
  - 非活跃层注入走共享零表（host 惰性 `[max_dirs][hidden]`，stride=hidden），与改前零方向行行为/审计等价。
  - path-B 逐层 host 方向表行距由 `num_layers*hidden` 改为 `n_active*hidden`，同时消除每层约 20+ MiB 的临时 H2D 上传。

## 2. 复测方法与命令

- 引擎：`build/engine/strata-q36`（改后 sha256 `43c73da094b8d4ad66df3b42daf25b22fe1f71c86d67b02c10fb5b54f8f7ac07`）
- 探针：`python build/motivation_v2/emotion171/_vram_probe.py`（与改前同一脚本、同一模型、同一参数；三配置各 6 次采样）
- 原始 stdout：`data/reports/motivation_v2/vram_delta_20261220.raw.log`；解析后 JSON：`data/reports/motivation_v2/vram_delta_20261220.json`
- GPU1 启动前/退出后：17 MiB → 17 MiB；三次配置均 `READY 2048 stop`、`STOP` 后 exit=0。

## 3. 复测结果（2026-12-20，measured=true）

| 配置 | 表 | READY 后 GPU1 显存（MiB） | 相对 A 增量 | 相对 B 增量 |
| --- | --- | ---: | ---: | ---: |
| A 无 `--steer-vectors` | 无 | 14451（6/6 采样一致） | — | — |
| B `--steer-vectors` legacy 16 槽 | `data/generated/calib_qwen36/steer_vectors.json` | 14461（6/6 一致） | +10 MiB | — |
| C `--steer-vectors` 256 槽（本 NFR 对象） | `data/generated/emotion171/steer_vectors_loadable.json` | 14457（6/6 一致） | **+6 MiB** | **−4 MiB** |

- **`delta_no_steer_to_256_mib` = 6 MiB（≈6.29 MB）**，与改后源码推算 6.3125 MiB（dirs 2.0 + axis 0.3125 + omega/tau 0.0003 + audit_dev 4.0）吻合（nvidia-smi MiB 取整）。
- 相对旧 16 槽表 B→C = −4 MiB（B：16 槽 × 39 活跃层 = 4.875 MiB dirs + 0.3125 axis + 4 audit ≈ 9.19 MiB）。
- 装载横幅（stderr）与改前一致（仅展示 header，不代表常驻分配量）：
  - B：`strata-q36: steer tables .../steer_vectors.json (json): 16 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots`
  - C：`strata-q36: steer tables .../steer_vectors_loadable.json (json): 256 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots`

## 4. verdict

**pass**（2026-12-20 NFR-1 修复后复测）

- 判定口径：`delta_no_steer_to_256_mib` ≤ 8 MiB（原始 NFR ≤8 MB 的更保守 MiB 口径）。
- 实测 **6 MiB ≤ 8 MiB** → pass；改前 84 MiB fail 作为历史保留。
- 语义回归（同固定 prompt，`--kv fp16`，greedy）：无 steer token 31 个、STEER(layer 19 / jealous slot 71 / c=0.3) token 26 个，改前/改后逐 token 完全一致；`STEER_OK {"request_id":9001,"units":1,"loaded_dirs":1}` 与 `INFO steer_audit` 全部关键字段一致（`inject_failures=0`、`identity_ok=true`）；详见 `data/reports/motivation_v2/nfr1_regression_20261220.json`。
- 注：本报告为复测读数的单一新增记录；原始 2026-12-19 报告字段与 fail 结论保留在 `vram_delta_emotion171.json` 原字段中，新读数追加在 `nfr1_fix_20261220` 键。
