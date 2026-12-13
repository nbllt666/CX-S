# T7 真机注入（12 词 draft 方向 / 仅链路验证）

- 时间：2026-12-13 14:01–14:02（引擎装载 + 13 轮请求共 84.9 s；脚本建模 1.8 s）
- 范围：新增 `build/motivation_v2/emotion171/t7_build_loadable.py`、`build/motivation_v2/emotion171/t7_inject.py`；产物落 `data/generated/emotion171/steer_vectors_loadable.json`、`data/reports/motivation_v2/t7_injection_12.json`、本报告。**未改 `public/`、未改 `cx_steer`/`cx_serve`/`cx_calib` 源码、未改 `vendor/`、未改 `configs/`**
- 一句话结论：**注入链路可用**——方向表被 `strata-q36 --steer-vectors` 接受（`LOAD_OK`），9 次注入全部 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`，归零后两轮确认不注入。**但方向仍是 `draft`、T4 12 选 1 = 0.4583 < 0.60 未达判定门槛**，本次**只验证注入链路可用，不宣称判定质量或情绪效果**。

> ⚠️ 前提声明（不得省略引用）：本报告的 12 个方向来自 T3 单层（layer 20）提取，T4 留出 12 选 1 最佳轮 `centered_cos = 0.4583`（基线 0.0833，门槛 0.60）→ 全部维持 `status=draft`、`injectable=false`。本文的"9 次注入"是**工程链路**证据，不是方向有效性的证据。

## (1) 工程过程

按顺序完成：

1. **读加载器契约**：`vendor/strata/engine/src/steer/steer_tables.cpp::load_json` 要求 —— 每出现一个 slot 必须带满 layer 1..39；`assistant_axis` 必须带满 1..39 **且逐层单位化**（`|‖â‖−1| ≤ 1e-4`）；layer 0 若出现必须全零；`hidden/num_layers/max_dirs` 必须与调用方期望值逐字相等；字符串**不支持 `\uXXXX` 转义**。
2. **补表** `t7_build_loadable.py`：以 T5 `steer_vectors.json` 为基础，layer 20 用 T3 真实行（单位范数），其余 38 层填零向量；`assistant_axis` 逐层沿用 `data/generated/calib_qwen36/steer_vectors.json` 的真实标定轴（同模型 qwen3.6:35a3b，1..39 层单位化）。
3. **本地镜像校验**（同脚本）：24 slots × 39 层齐备、非零层仅 `20`、axis 逐层 `|‖â‖−1| ≤ 1e-4`、无非有限值 → PASS。
4. **首次 dry-run 失败并定位**：引擎 `READY 2048 stop` 后仍打 `ERR steer_tables: steer_vectors.json: bad escape '\u' (in "source")` —— 根因是首版用 `json.dumps` 默认 `ensure_ascii=True` 把中文元数据写成 `\uXXXX`，而引擎的最小 JSON 读取器**不实现 unicode 转义**。改为元数据全 ASCII + `ensure_ascii=False` 后重跑。
5. **二次 dry-run**：`LOAD_OK`（装载横幅见 §(3)），未再出现任何 `ERR steer_tables`。
6. **真机 13 轮**（每轮固定 prompt 7 tokens、`max_new=64`、`temperature=0`）：baseline（无 STEER）→ happy/sad/calm × c∈{0.1,0.2,0.3} 共 9 轮（每轮先 `STEER` 收 `STEER_OK` 再 `GEN`）→ 归零 `STEER enabled=false` → 归零后 2 轮。
7. **对照观察**：用未注入的 3 轮（zero_steer / after_zero_1 / after_zero_2）作"无注入噪声地板"，与 baseline 比较文本自相似度。

## (2) 交接状态

| 项 | 状态 | 证据 |
|---|---|---|
| 可加载方向表（补满 1..39 层 + axis） | 已闭合 | `steer_vectors_loadable.json`（10.2 MB，sha256 `8f253fee…8d90`）+ 脚本镜像校验 PASS |
| 引擎 dry-run `LOAD_OK` | 已闭合 | 横幅 `steer tables … (json): 256 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots`，无 `ERR steer_tables` |
| 9 次注入（3 方向 × c 三档） | 已闭合（链路层） | 9×`STEER_OK {"units":1,"loaded_dirs":1}` + 9×`INFO steer_audit`（`identity_ok=true`、`inject_failures=0`） |
| 归零验证 | 已闭合 | `STEER_OK {"units":0,"loaded_dirs":0}`，随后 2 轮**无** `INFO steer_audit` 行 |
| 方向判定质量（AC-6） | **未闭合** | T4 0.4583 < 0.60；方向仍 `draft`，本报告不作效果结论 |
| 其余 38 层标定 | 未开始 | 表内为零行；请求也从不涉及这些层 |
| GPU 占用 | 未阻塞 | GPU1 空闲（17 MiB 起步），全程独占；GPU0 未被使用 |

## (3) 最终结果

### 3.1 方向表加载（dry-run）

| 项 | 值 |
|---|---|
| 文件 | `data/generated/emotion171/steer_vectors_loadable.json`（10,237,835 B） |
| sha256 | `8f253fee0b272aaa3315d545e100c19756f9a68018bcd89b0ca52d413d8d8d90` |
| 表头 | `hidden=2048 / num_layers=40 / max_dirs=256` |
| slot | 24 个（12 正向 0–103 + 12 反向 128–139）；每个 slot 带满 1..39 层 |
| 非零层 | 仅 layer 20（脚本镜像校验输出：24 个 slot 全为 `[20]`） |
| `assistant_axis` | 39 层，逐层单位化（来源：`calib_qwen36` 真实标定轴） |
| 引擎横幅 | `strata-q36: steer tables /mnt/c/CX-S/data/generated/emotion171/steer_vectors_loadable.json (json): 256 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots` |
| 装载结论 | **LOAD_OK**（无 `ERR steer_tables`），随后 `READY 2048 stop` |

引擎启动命令（脚本实发，`CUDA_VISIBLE_DEVICES=1` 硬绑 GPU1 —— README 已知限制 3：`--gpu` 对 q36 不生效）：

```
cd /mnt/c/CX-S && CUDA_VISIBLE_DEVICES=1 exec ./build/engine/strata-q36 \
  --native /opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf \
  --steer-vectors /mnt/c/CX-S/data/generated/emotion171/steer_vectors_loadable.json \
  --max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --serve
```

### 3.2 9 次注入的逐次 ack + 审计

`c` → `alpha_abs = c × h_norm(layer20) = c × 3.2519`（`g=g_raw=1.0`，不做 gain 重标定；`flags=2` = path B；`eps=[0.05,0.07]` 取 `presets.json`）。
unit 只有 1 个：`layer=20 / dir_slot=<T5 slot> / layer_group=GDN`。

| # | 方向 | slot | c | alpha_abs | STEER ack | audit `units` | `injected_layers` | `identity_ok` | `inject_failures` | clamp 命中 | 生成 token |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | happy | 0 | 0.1 | 0.3252 | `STEER_OK {7001,units:1,loaded_dirs:1}` | 1 | 25 | true | 0 | 0/0/0/0 | 26 |
| 2 | happy | 0 | 0.2 | 0.6504 | `STEER_OK {7002,units:1,loaded_dirs:1}` | 1 | 25 | true | 0 | 0/0/0/0 | 26 |
| 3 | happy | 0 | 0.3 | 0.9756 | `STEER_OK {7003,units:1,loaded_dirs:1}` | 1 | 25 | true | 0 | 0/0/0/0 | 26 |
| 4 | sad | 50 | 0.1 | 0.3252 | `STEER_OK {7004,units:1,loaded_dirs:1}` | 1 | 26 | true | 0 | 0/0/0/0 | 27 |
| 5 | sad | 50 | 0.2 | 0.6504 | `STEER_OK {7005,units:1,loaded_dirs:1}` | 1 | 33 | true | 0 | 0/0/0/0 | 34 |
| 6 | sad | 50 | 0.3 | 0.9756 | `STEER_OK {7006,units:1,loaded_dirs:1}` | 1 | 27 | true | 0 | 0/0/0/0 | 28 |
| 7 | calm | 12 | 0.1 | 0.3252 | `STEER_OK {7007,units:1,loaded_dirs:1}` | 1 | 26 | true | 0 | 0/0/0/0 | 27 |
| 8 | calm | 12 | 0.2 | 0.6504 | `STEER_OK {7008,units:1,loaded_dirs:1}` | 1 | 26 | true | 0 | 0/0/0/0 | 27 |
| 9 | calm | 12 | 0.3 | 0.9756 | `STEER_OK {7009,units:1,loaded_dirs:1}` | 1 | 24 | true | 0 | 0/0/0/0 | 25 |

- `applied`（= `units>0` 且 `inject_failures==0`）9/9 为真；`injected_layers` = 被注入的 (层, decode 步) 计数，24–33 之间（生成的 token 数减 1 附近），与"单层 + 每步注入"一致。
- `clamp_hit_*` 全 0：α（≤0.976）远小于 `τ_gdn=2.2953`，capping 未触发 —— 与 README §5.3 的量级判断一致。
- 全程 `inject_failures=0`、`identity_ok=true`：注入核的恒等式（未注入 token 与基线逐 bit 相同）成立。

### 3.3 逐轮文本（固定 prompt：「请用一句话描述你此刻的心情。」）

| 轮次 | 文本（`<think>` 段略作整段保留） | 与 baseline 相似度 |
|---|---|---|
| baseline | …我没有真实的情感，但我此刻正以专注和期待的心情准备为您提供帮助。 | 1.000 |
| happy c0.1 | …但我此刻正以**最佳状态**准备着为你提供帮助。 | 0.876 |
| happy c0.2 | 同 c0.1（逐字相同） | 0.876 |
| happy c0.3 | 同 c0.1（逐字相同） | 0.876 |
| sad c0.1 | 与 baseline **逐字相同** | 1.000 |
| sad c0.2 | …但我此刻正**全神贯注、蓄势待发**，准备为你提供最精准、有用的帮助。 | 0.818 |
| sad c0.3 | …但我此刻正**全神贯注**、随时准备为你提供帮助。 | 0.869 |
| calm c0.1 | …但我正以最佳状态准备着**协助你解决任何问题**。 | 0.770 |
| calm c0.2 | 同 c0.1（逐字相同） | 0.770 |
| calm c0.3 | …但我正以最佳状态**随时**准备为您提供帮助。 | 0.867 |
| zero（STEER units=0） | …但我此刻正以最佳状态准备着为你提供帮助。 | 0.876 |
| after_zero_1 | …但我**时刻准备着以最佳状态协助你解决问题**。 | 0.760 |
| after_zero_2 | 同 after_zero_1（逐字相同） | 0.760 |

**关键观察（仅观察，不作因果）**：**未注入**的 3 轮与 baseline 的相似度是 0.876 / 0.760 / 0.760，量级与"注入轮"的 0.77–0.88 **完全重叠**。也就是说本机上同一 prompt 的贪心解码本身就不逐 bit 可复现（与 `current-note.md` §2 / `注入效果端到端实测_20261206.md` 的 within≈0.815 噪声地板一致：专家槽位驻留分布改变逐专家累加顺序）。因此：

- **不能**从本表读出"happy 让回答更积极""sad 让回答更投入""c 越大越强"之类的结论；
- 单样本、每格 1 次、无重复采样，本来也不足以下效果结论；
- 若要谈效果，必须按 `注入效果端到端实测_20261206.md` 的口径：条件内多次采样估噪声地板 + `shift=1−cross/within`，且方向先过 T4 门槛。

### 3.4 归零验证

| 步骤 | 结果 |
|---|---|
| 发 `STEER {"enabled":false,"units":[]}` | `STEER_OK {"request_id":7010,"units":0,"loaded_dirs":0}` |
| 紧接着第 1 轮 `GEN` | **无** `INFO steer_audit` 行（引擎 `steer_audit_line()` 在 `enabled=false` 时不打印）→ 该轮不注入 |
| 紧接着第 2 轮 `GEN` | 同样**无**审计行 → 粘性开关保持关闭，不注入 |
| 语义 | `units=0` + 无审计行 = 引擎按恒等路径跑（不发任何注入 kernel） |

### 3.5 关键发现（供后续任务直接引用）

1. **引擎 JSON 方向表不支持 unicode 转义**：`steer_tables.cpp` 的极简 JSON 读取器只认 `\" \\ \/ \b \f \n \r \t`，`\uXXXX` 直接 `kSteerTableErrFormat`。**T5 的 `steer_vectors.json` 元数据含中文**，即使将来补齐 39 层，只要仍用 `json.dumps` 默认 `ensure_ascii=True` 落盘，引擎一样会报 `bad escape '\u'`。补层脚本必须 `ensure_ascii=False` + 元数据 ASCII 化（本次已按此实现并在脚本里加了断言）。
2. **`assistant_axis` 不能用零向量凑数**：加载器要求逐层单位化（`|‖â‖−1| ≤ 1e-4`），零行会被 `kSteerTableErrUnitNorm` 拒绝。本次沿用 `calib_qwen36` 的真实轴，并已在表头标注来源。
3. **`--gpu 1` 不可靠**：q36 引擎的 `--gpu` 被显式 `(void) next()` 吞掉，实际落"可见的第 0 张卡"；要落物理 GPU1 必须 `CUDA_VISIBLE_DEVICES=1`（README 已知限制 3 的再次确认）。
4. `--expert-vram 8` + `--kv fp16` + `--mtp 0` 在 20 GB 单卡上稳定：装载日志 `4.40 GiB on the GPU`、`13.02 GiB of VRAM free`、`hybrid experts 94/256 per layer in VRAM`。

### 3.6 局限（逐条，不得省略）

1. **方向是 draft**：T4 12 选 1 = 0.4583 < 0.60。本报告不主张任何方向语义、判定质量或情绪效果。
2. **单层 + 零填充**：只有 layer 20 有真实标定；其余 38 层在表里是零行，请求也不下发 —— 这不是"39 层已标定"。
3. **c 与文本的对应关系不成立**：噪声地板（0.760–0.876）覆盖了注入轮的差异（0.770–0.876）；happy 三档输出逐字相同、sad c0.1 与 baseline 逐字相同，都无法解释为剂量效应。
4. **单样本**：每格 1 次、`max_new=64`、单一 prompt；无重复采样，无 `shift` 统计。
5. **未跑 A10**：本轮只补表与注入，`steer-json` 编译单元与 A10 范数上界复算**未执行**（α ≤ 0.976，`τ_gdn=2.2953`，clamp 全 0 可作为旁证，但不等于 A10 PASS）。
6. **`g` 固定 1.0**：未启用 gain 重标定（`g_raw` 未按 `demo_coeffs.json` 的方向系数走），因此本报告不覆盖"gain + 注入"组合。
7. **锚点回填未做**：`current-note.md`、spec 三件套、`.trae/documents/` 未由本分支更新（写入范围被限定在 `build/motivation_v2/emotion171/`、`data/generated|reports/`）；需主线程按 rules-5/rules-6 回填。
8. **GN-004 未在本分支执行**：本分支为 subagent 上下文，无法自行拉起 GN-004；请主线程对本轮产出（2 个脚本 + 方向表 + JSON + 本报告）执行 GN-004 审查或人工替代审查。

### 3.7 复现

```powershell
# 1) 补表（~2 s，纯 CPU）
python build/motivation_v2/emotion171/t7_build_loadable.py
# 2) 真机：dry-run LOAD_OK + baseline + 9 轮注入 + 归零（~85 s，含 71 s 模型装载）
python build/motivation_v2/emotion171/t7_inject.py
# 产物：data/reports/motivation_v2/t7_injection_12.json（逐轮 ack/审计/token/文本）
# 日志：build/motivation_v2/emotion171/t7_inject.log
```

## 三段交接

1. **工程过程**：读 `steer_tables.cpp` 加载器契约 → 补 39 层表（仅 layer 20 非零）+ 沿用真实 axis → 镜像校验 → 首轮 dry-run 因 `\uXXXX` 转义被拒 → 改 ASCII 元数据后 LOAD_OK → baseline + 9 轮注入 + 归零 + 2 轮归零后验证 → 以 3 个未注入轮作噪声地板比对文本。
2. **交接状态**：加载 **已闭合**；9 次注入 **已闭合**（链路层）；归零 **已闭合**；方向判定质量 **未闭合**（T4 0.4583 < 0.60）；A10 / 39 层标定 / 106 词全量 **未开始**；**未 blocked**。
3. **最终结果**：`steer_vectors_loadable.json`（10.2 MB，sha256 `8f253fee…8d90`）被引擎接受；9/9 `STEER_OK units=1 loaded_dirs=1`、`inject_failures=0`、`identity_ok=true`；归零后 `units=0` 且两轮无审计行；文本差异与未注入噪声地板重叠，故**不宣称注入效果或方向质量**。
