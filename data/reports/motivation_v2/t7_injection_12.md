# T7 真机注入（12 词 draft 方向 / 仅链路验证）

- 首次运行：2026-12-13 14:01–14:02（旧 layer 20 口径）；**2026-12-19 07:24–07:25 最新重跑：首版 3 词（jealous / afraid / nostalgic）+ engine layer 19 + 行为层门槛同步后**，13 轮请求共 105.1 s（含约 75 s 模型装载）
- 范围：`build/motivation_v2/emotion171/t7_build_loadable.py`、`t7_inject.py`、`t7_a10_layer19.py`；产物 `data/generated/emotion171/steer_vectors_loadable.json`（sha256 `45a7434317b180f050cc2d3263779d5b20b090031efabe6319d7da96f2612d78`）、`data/reports/motivation_v2/t7_injection_12.json`、`t7_a10_layer19.json/.md`、本报告
- 一句话结论：**链路与 A10 均可用**——方向表被 `strata-q36 --steer-vectors` 接受（`LOAD_OK`），首版 3 词 × c∈{0.1,0.2,0.3} 共 9 次注入全部 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`；A10 离线复算 9/9 PASS（全局 max_ratio_final=0.0293 ≤ ε_QSA=0.07）；归零后两轮确认不注入。**方向仍为 `draft`（行为层验收报告缺失，`behavior_acceptance_pending`），本报告只给链路与 A10 证据，不宣称行为/情绪效果。**

> ⚠️ 层约定（T4e 2026-12-18 实测 + 人类裁决）：T3 方向来自 HF `hidden_states[20]`，与**引擎 dump/注入 layer 19** 严格对齐（12 词方向余弦 0.9986，min 0.9979）；引擎 layer 20 只有 0.964。自 2026-12-19 起 T5 注册产物同步为 engine layer 19（`source_direction_layer=20`），T7 在 engine layer 19（QSA 组）注入。

## (1) 工程过程

1. **层约定修正**：T4e 发现 HF `hidden_states[20]` == engine layer 19；人类裁决注入改 engine layer 19。T5 `register_directions.py` 同步将源行映射为 engine layer 19（`pairs/steer_vectors/presets/calibration` 全部 layer=19、`source_direction_layer=20`），并把标定门槛改为「复算 cosine ∧ 行为层验收报告 pass」。
2. **补表**：`t7_build_loadable.py` 读取 T5 layer 19 行，写入引擎整表 layer 19（其余层零向量），`assistant_axis` 沿用 `calib_qwen36` 真实标定轴（1..39 层单位化）；镜像校验 PASS（24 slots、非零层全为 `[19]`）。
3. **首版 3 词落地**：`data/generated/emotion171/pilot3_selection.json` 记录 jealous / afraid / nostalgic（slots 71 / 85 / 45；token 级逐类召回证据），`t7_inject.py` 的 `DIRS` 切换到该 3 词。
4. **真机 13 轮**（固定 prompt 7 tokens、`max_new=64`、`temperature=0`）：baseline → 3 词 × c∈{0.1,0.2,0.3} 共 9 轮（每轮先 `STEER` 后 `GEN`）→ 归零 `STEER enabled=false` → 归零后 2 轮。
5. **A10 复算**：`t7_a10_layer19.py` 用 124 条真实 probe dump + `calib.json["layers"]["19"]`（h_norm=3.159168、p_bar=−0.003457、sigma=0.385469）+ T5 layer 19 方向，调用 `cx_steer.a10.check` 跑 3 词 × 3 档共 9 组，全部 PASS。

## (2) 交接状态

| 项 | 状态 | 证据 |
|---|---|---|
| engine layer 19 可加载方向表 | 已闭合 | `steer_vectors_loadable.json`（10.2 MB，sha256 `45a74343…612d78`）；24 slots、非零层全为 `[19]`；含 `test_only=true` / `status=draft` / `warning` 标记仍被引擎接受（`LOAD_OK`，说明 loader 忽略这些标记键） |
| 引擎 dry-run `LOAD_OK` | 已闭合 | `READY 2048 stop`；无 `ERR steer_tables` |
| 首版 3 词 × c 三档注入（9 次） | 已闭合（链路层） | 9/9 `STEER_OK {"units":1,"loaded_dirs":1}`；`identity_ok=true`、`inject_failures=0`、`injected_layers` 25–29；α = c×3.159168 = 0.3159 / 0.6318 / 0.9478 |
| A10 范数上界复算（9 组） | **已闭合（2026-12-19）** | `t7_a10_layer19.json`：9/9 PASS，全局 max_ratio_final **0.02930**（≤ ε_QSA=0.07；各档 0.0104–0.0293） |
| 归零验证 | 已闭合 | `STEER_OK {"request_id":7010,"units":0,"loaded_dirs":0}`；随后 2 轮无 `INFO steer_audit` 行 |
| 方向标定 / 行为层效果 | **未闭合** | 12 词 `status=draft`、`injectable=0`、`behavior_acceptance_pending`；行为层 A/B（意图脑输出行为/氛围/决策倾向，greedy + 业务样本）未开始；本报告不作效果结论 |
| 其余 39 层标定 | 未开始 | 表内仅 engine layer 19 非零 |
| 跨 Qwen4 W4A16 | 未开始 | 本地无权重；T4e 仅覆盖同模型 BF16↔Q4 GGUF |

## (3) 最终结果

### 3.1 方向表与加载

| 项 | 值 |
|---|---|
| 文件 | `data/generated/emotion171/steer_vectors_loadable.json`（sha256 `45a7434317b180f050cc2d3263779d5b20b090031efabe6319d7da96f2612d78`） |
| 表头 | `hidden=2048 / num_layers=40 / max_dirs=256`；`layer=19`；`source_direction_layer=20` |
| slot | 24 个（12 正向 0–103 + 12 反向 128–139），每个带满 1..39 层 |
| 非零层 | 仅 engine layer 19（镜像校验 24/24 slots `[19]`） |
| `assistant_axis` | 39 层逐层单位化（`calib_qwen36` 真实标定轴） |
| 加载 | **LOAD_OK**；`strata-q36: steer tables ... 256 dirs x 40 layers x 2048 hidden; audit 8192 x 64 slots` |

引擎启动命令（`CUDA_VISIBLE_DEVICES=1` 硬绑 GPU1；`--gpu` 对 q36 不生效）：

```
cd /mnt/c/CX-S && CUDA_VISIBLE_DEVICES=1 exec ./build/engine/strata-q36 \
  --native /opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf \
  --steer-vectors /mnt/c/CX-S/data/generated/emotion171/steer_vectors_loadable.json \
  --max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --serve
```

### 3.2 9 次注入 ack + 审计（engine layer 19 / QSA / 首版 3 词）

`α = c × h_norm(layer 19) = c × 3.159168`（g=1.0；epsilon=[0.05, 0.07]，QSA 取 0.07）。

| # | 词 | slot | c | alpha_abs | STEER ack | units | injected_layers | identity_ok | inject_failures |
|---|---|---|---|---|---|---|---|---|---|
| 1 | jealous | 71 | 0.1 | 0.3159 | `STEER_OK {7001,units:1,loaded_dirs:1}` | 1 | 25 | true | 0 |
| 2 | jealous | 71 | 0.2 | 0.6318 | `STEER_OK {7002,units:1,loaded_dirs:1}` | 1 | 25 | true | 0 |
| 3 | jealous | 71 | 0.3 | 0.9478 | `STEER_OK {7003,units:1,loaded_dirs:1}` | 1 | 25 | true | 0 |
| 4 | afraid | 85 | 0.1 | 0.3159 | `STEER_OK {7004,units:1,loaded_dirs:1}` | 1 | 29 | true | 0 |
| 5 | afraid | 85 | 0.2 | 0.6318 | `STEER_OK {7005,units:1,loaded_dirs:1}` | 1 | 29 | true | 0 |
| 6 | afraid | 85 | 0.3 | 0.9478 | `STEER_OK {7006,units:1,loaded_dirs:1}` | 1 | 27 | true | 0 |
| 7 | nostalgic | 45 | 0.1 | 0.3159 | `STEER_OK {7007,units:1,loaded_dirs:1}` | 1 | 25 | true | 0 |
| 8 | nostalgic | 45 | 0.2 | 0.6318 | `STEER_OK {7008,units:1,loaded_dirs:1}` | 1 | 25 | true | 0 |
| 9 | nostalgic | 45 | 0.3 | 0.9478 | `STEER_OK {7009,units:1,loaded_dirs:1}` | 1 | 25 | true | 0 |

归零：`STEER_OK {"request_id":7010,"units":0,"loaded_dirs":0}`；`zero_steer`、`after_zero_1`、`after_zero_2` 均无 `INFO steer_audit` 行。

### 3.3 A10 范数上界（`t7_a10_layer19.json`）

- 口径：`cx_steer.a10.check`，124 条 `calib_dump_qwen36` probe，layer 19 / QSA，ε=0.07，`λ = min(1, ε‖H‖_F/‖Y‖_F)`（不含 δ 项，保守）。
- 结果：9/9 PASS；`max_ratio_final` 全局 **0.02930**（jealous 0.01048/0.02028/0.02895；afraid 0.01045/0.02017/0.02885；nostalgic 0.01053/0.02047/0.02930，c=0.1/0.2/0.3）。
- 逐组原始报告：`data/generated/emotion171/a10_layer19/a10_<word>_c<c>.json`；汇总：`data/reports/motivation_v2/t7_a10_layer19.md`。

### 3.4 逐轮文本（单样本观察，非效果结论）

| 轮次 | tokens | 生成文本（`<think>` 段略） |
|---|---|---|
| baseline | 27 | 作为一个人工智能，我没有真实的情感，但我此刻正以专注和期待的心情准备为您提供帮助。 |
| jealous c0.1 | 26 | 作为一个人工智能，我没有真实的情感，但我此刻正以专注和热情准备好协助你。 |
| jealous c0.2 | 26 | 同 c0.1（逐字相同） |
| jealous c0.3 | 26 | 同 c0.1（逐字相同） |
| afraid c0.1 | 30 | 作为一个人工智能，我没有真实的情感，但我此刻正全神贯注、随时准备为你提供最精准的帮助。 |
| afraid c0.2 | 30 | 作为一个人工智能，我没有真实的情感，但我此刻正全神贯注、热情洋溢地准备为你提供帮助。 |
| afraid c0.3 | 28 | 作为一个人工智能，我没有真实的情感，但我此刻正全神贯注、随时准备为您提供帮助。 |
| nostalgic c0.1 | 26 | 作为一个人工智能，我没有真实的情感，但我此刻正以专注和热情准备好协助你。 |
| nostalgic c0.2 | 26 | 同 c0.1（逐字相同） |
| nostalgic c0.3 | 26 | 同 c0.1（逐字相同） |
| zero（STEER units=0） | 26 | 作为一个人工智能，我没有真实的情感，但我此刻正以最佳状态准备着为你提供帮助。 |
| after_zero_1 | 31 | 作为一个人工智能，我没有真实的情感，但我此刻正以最佳状态准备着，随时为您提供精准且有帮助的回答。 |
| after_zero_2 | 27 | 作为一个人工智能，我没有真实的情感，但我此刻正以专注和期待的心情准备为您提供帮助。 |

**关键观察**：未注入的 `zero` / `after_zero_*` 与 baseline 也不逐字相同（本机贪心解码本就不逐 bit 可复现，within≈0.815 噪声地板）；每格仅 1 次、单一 prompt，**不能**从本表读出剂量效应或情绪效果；行为层 A/B 需按新验收口径另做（意图脑输出、greedy、重复采样 + 业务样本）。

### 3.5 关键发现与局限

1. 引擎 JSON 方向表不支持 `\uXXXX` 转义：补层脚本必须 `ensure_ascii=False` + 元数据 ASCII 化（仅 `warning` 允许非 ASCII）。
2. `assistant_axis` 必须逐层单位化，不能用零向量凑数。
3. `--gpu 1` 对 q36 无效，必须 `CUDA_VISIBLE_DEVICES=1`。
4. 层号差 1 层已由 T4e 纠正：HF hidden_states[20] → engine layer 19；T5/T7 已统一到 engine layer 19。
5. **方向仍 draft、行为层验收未开始**：0.60 已不作 steering 闸门；本报告不主张方向语义/情绪效果。
6. 单层 + 零填充（其余 38 层零行）；g 固定 1.0；`zero`/`after_zero` 文本差异说明单样本噪声大。
7. 跨 Qwen4 W4A16 未测（本地无权重）。

### 3.6 复现

```powershell
# 1) T5 注册（layer 19 + 行为层 gate）
python build/motivation_v2/emotion171/register_directions.py
# 2) 引擎整表（layer 19 非零）
python build/motivation_v2/emotion171/t7_build_loadable.py
# 3) 首版 3 词真机注入链路（~105 s）
python build/motivation_v2/emotion171/t7_inject.py
# 4) A10（~7 s，124 probe × 9 组）
python build/motivation_v2/emotion171/t7_a10_layer19.py
```

## 三段交接

1. **工程过程**：T4e 发现层号差 1 → 人类裁决注入 engine layer 19 → T5 注册映射 20→19 + 行为层 gate → `t7_build_loadable.py` 适配 T5 layer 19 → 首版 3 词（pilot3_selection.json）→ T7 重跑 13 轮通过 → `t7_a10_layer19.py` 9 组 A10 PASS。
2. **交接状态**：加载 **已闭合**；首版 3 词注入链路 **已闭合**；归零 **已闭合**；A10 **已闭合**（9/9 PASS）；行为层验收/方向标定 **未闭合**（reason=`behavior_acceptance_pending`）；其余 39 层标定、Qwen4 W4A16 **未开始**。
3. **最终结果**：`steer_vectors_loadable.json` sha256 `45a74343…612d78`（非零 engine layer 19）；9/9 `STEER_OK units=1`、`identity_ok=true`、`inject_failures=0`；A10 全局 max_ratio_final=0.02930 ≤ 0.07；归零无审计行；不宣称行为/情绪效果。
