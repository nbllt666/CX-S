# T9 补证：AC-2 旧 16 产物逐字节对拍 + AC-3 同 seed 故事复现（2026-12-19）

> 执行者：T9 验收补证 subagent（仅补证/核查，不修改任何既有文件）。
> 范围声明：只读核查并新建本报告与同名 JSON；源码 / 测试 / configs / public / vendor / 数据产物均未改动；未写临时文件。
> 口径：`pass` / `partial` / `current_undeterminable`；`current_undeterminable` 不是完成，逐条给出缺失原因与 Unblock Condition。

## (1) 工程过程

按顺序执行：

1. 读取 `AGENTS.md`、`.trae/specs/expand-emotion-directions-171/{spec,checklist}.md`、`data/reports/motivation_v2/acceptance_emotion171_20261219.md`（B9 行）、`tests/test_steer_slots_256.py`、`t1_*.log`、`build/motivation_v2/emotion171/gen_stories_vllm.py` 与 `gen_stories.py`、`data/reports/motivation_v2/leak_check_full.json`、`gen_vllm_state.json`。
2. 只读 `git` 查询：`git rev-list --all --count` = **1**（仅 `7d64fa1 chore: initial snapshot`）、无其它分支/stash；`git ls-files` 887 个文件；`.gitignore` 显式忽略 `data/generated/` 与 `build/steer/` → 旧 16 产物无 git HEAD 版本，改用产物目录内既有 `manifest.json` 的 sha256 作为基线。
3. 扫描 `data/generated` / `build/steer` 全部 JSON 的 `"max_dirs"` 首部声明，定位旧 `max_dirs=16` 产物；逐个计算当前 SHA256 与 manifest 基线比对；核对 `calib_qwen36/manifest.json` 全部 8 个文件。
4. 只读运行 `tests/test_steer_slots_256.py` 中不写盘用例（静态 + `cx_steer` 层，含旧 16 回退用例）；写盘类 dry-run 用例与需模型/GPU 的引擎 E2E 用例按范围要求未在本轮重跑，改引既有 `t1_slot256_e2e_legacy16.log`。
5. 读 `gen_stories_vllm.py` / `gen_stories.py` / `_run_vllm.py`，提取采样与模板参数；只读扫描全部 106 个 `stories/*.jsonl`（127,200 条）统计元数据与参数分布；检查 vLLM 端点/进程/GPU 状态以评估低成本重跑可行性。
6. 新建本报告与同名 JSON（仅此两文件）。

## (2) 交接状态

- AC-2 旧 16 产物逐字节对拍：**未闭合（partial）**——3 个生产/候选方向产物有 manifest 基线且 sha256 一致（pass）；2 个 demo 产物无任何 sha 基线（`current_undeterminable`）；旧 16 回退用例只读子集 **10 passed / 1 skipped / 4 deselected**（跳过/未跑的 4 项为写盘 dry-run 与引擎 E2E，既有日志显示旧 16 路径 4 passed）。
- AC-3 元数据与泄漏口径：**已闭合（pass）**——127,200 篇 0 坏行、必需字段 0 缺失、采样参数已记录口径可查。
- AC-3 同 seed / 同 prompt 故事集合复现：**当前不可判定（current_undeterminable）**——未重跑；采样 `temperature=0.9`、`top_k=40`、高并发连续批处理（且 vLLM 当前未运行、模型加载超 5 分钟限制），无法保证逐字一致；另有 780 条 `length_retries>0` 记录存在「记录 seed ≠ 实际请求 seed」的口径缺口。
- GN-004 独立审查：**未闭合（本 subagent 上下文无法拉起，需主线程执行或人工替代审查）**。

## (3) 最终结果

### 一、AC-2 旧 16 产物逐字节对拍

#### 1.1 基线来源说明

- `data/generated/` 与 `build/steer/` 被 `.gitignore` 忽略（`.gitignore` 明文注释：`data/generated 整体为运行产物…不纳入快照`），且仓库只有一个初始快照提交 `7d64fa1`，无历史可回溯 → **git HEAD 无旧 16 产物基线**。
- 可用的可信基线：产物目录自带的 `manifest.json`（生成于 2026-12-05/06，早于 2026-12-13 T1 槽位 16→256 改动，`file_count` 与 `files[].sha256` 记录生成时逐文件哈希）。
- `build/steer/steer_vectors_{slot16,q36,q4lite}.json` 为测试运行期生成的夹具（mtime 2026-12-19），不是改槽位前的旧产物，不计入对拍。

#### 1.2 逐文件对拍结果

| # | 路径 | max_dirs | 当前 sha256 | 基线 sha256（来源） | 是否一致 | 结论 |
|---|---|---|---|---|---|---|
| 1 | `data/generated/calib_qwen36/steer_vectors.json` | 16 | `fe168247cdd999dbb36f51b703b8b0864a4870276b21b31efdb785251d1f8c41` | `fe168247cdd999dbb36f51b703b8b0864a4870276b21b31efdb785251d1f8c41`（`calib_qwen36/manifest.json::files[].sha256`，27,759,699 bytes） | **一致** | pass |
| 2 | `data/generated/directions/manifest_20261206105245/steer_vectors.json` | 16 | `2c6b0cfb5c508795ce291281fc5f1c90e8e85645793e72c514f18dcd840c0216` | `2c6b0cfb5c508795ce291281fc5f1c90e8e85645793e72c514f18dcd840c0216`（同目录 `manifest.json`，7,450,160 bytes） | **一致** | pass |
| 3 | `data/generated/directions/serene_20261205193635/steer_vectors.json` | 16 | `078ad3f80e6cf4df289fc324ae83e8984759e7920cad4f8d9eb24152c108f6b4` | `078ad3f80e6cf4df289fc324ae83e8984759e7920cad4f8d9eb24152c108f6b4`（同目录 `manifest.json`，7,439,566 bytes） | **一致** | pass |
| 4 | `data/generated/demo/steer_vectors.json` | 16 | `12a6644bc6c14369953f2e8070b00ad2a15ad008deba9bc92d75f8242c4fb78a` | 无（`demo/manifest.json` 的 `files[]` 共 10 项，**未列出 steer_vectors.json**；文件 mtime 2026-12-05，早于 T1） | 无基线可比 | **current_undeterminable** |
| 5 | `data/generated/demo_qwen36/steer_vectors.json` | 16 | `c0ab6c8193066e3e7684c65ba7992e641f5d2a9ff7bc584c56193032210df5e3` | 无（`demo_qwen36/manifest.json` 同样未列出 steer_vectors.json；文件 mtime 2026-12-05，早于 T1） | 无基线可比 | **current_undeterminable** |

补充核验：`calib_qwen36/manifest.json` 列出的全部 8 个文件（`axes.json`、`calib.json`、`pairs.json`、`mapping_GA.json`、`compat.json`、`presets.json`、`steer_vectors.json`、`report.json`）**8/8 当前 sha256 与基线一致**。

#### 1.3 旧 16 回退用例

- 本轮只读命令（不触发任何写盘/模型加载）：

  ```bash
  CX_STEER_SKIP_BUILD=1 python -m pytest -q tests/test_steer_slots_256.py -k "not dry_run and not engine_steer_with_slot_105 and not engine_still_loads_legacy_16_artifact"
  ```

  结果：**10 passed, 1 skipped, 4 deselected in 0.31s**（skipped 为 `test_build_engine_qwen36_slot256` 因 `CX_STEER_SKIP_BUILD` 置位；deselected 4 项 = `test_dry_run_loader_accepts_106_slots`、`test_dry_run_loader_falls_back_to_legacy_16`（二者会重写 `build/steer/steer_vectors_slot{16,256}.json` 与 probe 源文件）与 2 个引擎 E2E 用例（需模型/GPU，且会重写夹具））。
- 其中旧 16 回退关键用例 `test_q36_falls_back_to_legacy_16_artifact`、`test_legacy_16_declaration_only_tightens`、`test_q4lite_keeps_legacy_fallback`、`test_q36_slot_check_uses_loaded_table_width` **均 passed**。
- 既有历史证据（本轮未重跑，引用）：`t1_slot256_e2e_legacy16.log` = **4 passed, 11 deselected in 357.78s**（含旧 16 回退 dry-run 与真实引擎加载/STEER）；`t1_slot256_e2e_105.log` = **2 passed, 13 deselected in 352.24s**。
- 判定：旧 16 回退用例当前通过（只读子集 + 历史 E2E 证据一致）。

#### 1.4 AC-2 结论

- **旧产物逐字节对拍：partial**——3/5（且是全部可加载的生产/候选方向产物 `calib_qwen36` + `directions/*`）与 manifest 基线逐字节一致；`demo` / `demo_qwen36` 2 个旧 16 产物 **current_undeterminable**。
- 缺失原因：`data/generated/` 未入 git（`.gitignore` 忽略且仓库仅 1 次初始快照），`demo*` 的 `manifest.json` 生成时未把 `steer_vectors.json` 纳入 `files[]`，无任何独立记录的 sha256。
- Unblock Condition（`demo` / `demo_qwen36`）：① 人类确认这两个 demo 产物不属 AC-2 必要范围（仅作示例资产），在 checklist/验收口径中豁免；或 ② 从备份/异地副本找回生成时的 sha256 记录并落盘对拍；或 ③ 由人类授权按原 `seed=7` 重新生成并登记为重建件（非逐字节对拍）。在此之前保持 `current_undeterminable`，不得写成 pass。
- 注：AC-2 另一通过条件「真机 106 方向注入一次成功」不在本补证范围（见 B2/B9）。

### 二、AC-3 同 seed / 同 prompt 故事集合复现

#### 2.1 生成器采样参数核查（`gen_stories_vllm.py`）

| 项 | 代码事实 | 可复现性影响 |
|---|---|---|
| `temperature` | 默认 **0.9**（`--temperature`） | >0 → 采样随机；即使固定 seed，跨运行/跨批次不保证逐字一致 |
| `top_k` | 默认 **40** | 同上 |
| `top_p` | 请求体 **未传**（未设置；走 vLLM 默认 1.0） | 采样口径依赖服务端默认值，未显式固化在请求 payload |
| `seed` | `G.make_seed(word, ti, k)` = sha256(`word|ti|k`) 前 8 hex % (2^31-1)，稳定可复算；**记录字段 `seed` = task seed** | 请求实际用 `seed = task["seed"] + attempt`；`attempt` 同时被 HTTP 重试与长度重试递增，记录里只写 `length_retries`、不写 HTTP 重试次数，也不写实际请求 seed → 重试过的样本「记录 seed ≠ 实际采样 seed」 |
| 采样实现 | vLLM OpenAI 兼容 `/completions`，`max_tokens=400`，`stop=["<|im_end|>","<|endoftext|>"]` | 停止串与上限固定 |
| chat template | `AutoTokenizer.apply_chat_template([system,user], add_generation_prompt=True, tokenize=False, enable_thinking=False)`；tokenizer `chat_template.jinja` sha256=`1b8361565cc35d47551d342214cff341c0f1a9685ce529c7ce31de0ed3616248` | 模板固定（哈希可核） |
| `kv_cache_dtype` | 默认 **`nvfp4`**（`--kv-dtype`，仅记录到样本元数据） | 量化数值路径可能影响采样结果，须同口径比对 |
| 模型/生成器 | `model_revision=Qwen3.6-35B-A3B-W4A16-88plug`、`generator=vllm-0.34.0` 常量 | 版本标识已记录 |
| 并发/服务端 | 脚本 `concurrency` 默认 64（全量运行 `gen_vllm_state.json` 记录 **concurrency=192**、`pending_total=114461`）；`_run_vllm.py`：`--tensor-parallel-size 2 --enforce-eager --max-num-seqs 256 --max-num-batched-tokens 8192 --kv-cache-dtype nvfp4`，`VLLM_USE_FLASHINFER_SAMPLER=0` | 连续批处理 + TP=2 下批组成随调度变化，固定 per-request seed 不能保证跨运行逐字一致；且全量由多次运行/多实例脚本（`_run_vllm.py` / `_run_vllm_dual.py` / `_run_vllm_dp2ep2.py`）接续完成 |

#### 2.2 全量故事元数据只读扫描（`build/motivation_v2/emotion171/stories/*.jsonl`）

- 文件 106 个，记录 **127,200** 条，坏行 0。
- 必需字段（`word/story_id/topic/model_revision/prompt_version/length/seed`）缺失计数 **0**。
- 分布：
  - `temperature`：`0.9` × 127,200；`top_k`：`40` × 127,200；
  - `generator`：`vllm-0.34.0` × 125,832，`None` × 1,368；
  - `model_revision`：`Qwen3.6-35B-A3B-W4A16-88plug` × 125,832，`Qwen3.6-35B-A3B-UD-Q4_K_XL` × 1,368；
  - `prompt_version`：`t2a_abstract_v2` × 126,720，`t2a_abstract_v1` × 480（与 `leak_check_full.json::prompt_versions` 一致）；
  - `kv_cache_dtype`：`nvfp4` × 117,621，`None` × 9,579；
  - `length_retries>0`：**780** 条（这些记录的实际成功采样 seed 为 `seed+length_retries` 或更高，与记录的 `seed` 不一致）。
- 结论：元数据齐全、参数口径可查（**pass**）；但生成来源非单一（vLLM W4A16 主量 + 1,368 条 GGUF Q4 路径），复现对比时必须按 `model_revision/generator/prompt_version/kv_cache_dtype` 分层，不可混算。

#### 2.3 低成本重跑可行性评估

- vLLM 端点 `http://127.0.0.1:8001/v1/models` 无响应（服务未运行；pid 文件仅 1 字节空占位）；GPU 状态：GPU0 已用 1337 MiB / 20480 MiB，GPU1 0 MiB / 20480 MiB。
- 启动等价服务需加载 35B W4A16（TP=2，`--max-model-len 2048`，`--gpu-memory-utilization 0.90`），预计加载耗时超本任务「不超过 5 分钟模型加载/大规模生成」红线，且**不允许改 vLLM 服务**；故本轮**未重跑**。
- 即便重跑，按现值 `temperature=0.9` + `top_k=40` + 192 并发/连续批处理（+ TP=2/nvfp4），同 seed 同 prompt 也不能保证故事文本逐字一致；「故事集合一致」需明确口径（逐篇文本 sha 一致 / 语义集合一致 / 仅 prompt+seed 派生一致），当前无该口径定义与对比产物。

#### 2.4 AC-3 结论

| 子项 | 判定 | 证据 / 说明 |
|---|---|---|
| 数量/泄漏/元数据齐全 | **pass** | 127,200 篇、0 坏行、必需字段 0 缺失、参数与模板哈希可核；`leak_check_full.json`（泄漏 255=0.20%、format_issues=0、length_outliers=9） |
| 同 seed / 同 prompt 故事集合复现 | **current_undeterminable** | 未重跑；无重跑对比产物；采样 `temperature=0.9/top_k=40`、vLLM 连续批处理、780 条 retry 使记录 seed≠实际 seed、1,368 条为另一模型精度来源 → 无法判定可复现 |

- 缺失原因：① 无「同 seed/同 prompt 重跑」实体对比产物；② `temperature=0.9` 与高并发连续批处理下固定 seed 不保证跨运行逐字一致；③ 记录 seed 与实际请求 seed 在重试样本上不一致；④ 全量来自多次/多实例运行且混有 Q4 路径；⑤ vLLM 服务未运行且 35B W4A16 模型加载超出 ≤5 分钟约束。
- Unblock Condition（可执行，二选一）：
  1. **严格逐字复现口径**：固定同一模型/KV dtype/模板哈希，`temperature=0`（或记录并固定 `top_p`）、`seed` 固定、**单条顺序**（concurrency=1、关闭连续批处理影响）重跑 1–3 篇（如 `happy_t000_s02`，记录其实际请求 seed=`task seed+attempt`；优先选 `length_retries=0` 样本），与原始文本做逐篇 sha256 对比并落盘一致率；只对 vLLM 子集执行（Q4 子集需另行用 GGUF 引擎复现）。需先获得模型加载时段授权（可 >5 分钟）。
  2. **口径接受**：人类明确接受「元数据齐全（含 word/story_id/topic/model_revision/prompt_version/length/seed/temperature/top_k/模板哈希）+ seed 派生函数可复算 + 采样配置与版本落盘」作为 AC-3 的「可复现口径」，并在 spec/checklist 登记该定义与重试 seed 偏差说明；同时在后续生成脚本中补记 `request_seed`/`attempts`（属代码改动，不在本次只读范围）。
- 在此之前 AC-3 复现项保持 `current_undeterminable`，不得写成 pass。

### 三、产出物与声明

- 产出物（本次仅新建这两个文件）：
  - `C:\CX-S\data\reports\motivation_v2\t9_acc2_acc3_recheck.md`
  - `C:\CX-S\data\reports\motivation_v2\t9_acc2_acc3_recheck.json`
- 未修改任何既有文件（源码/测试/configs/public/数据产物均未动；未写临时文件）。
- **请主线程对本产出执行 GN-004 审查或人工替代审查**（本 subagent 上下文无法拉起 GN-004）。

## 三段交接（本报告自身）

### 工程过程

读 AGENTS/spec/checklist/acceptance B9/测试/日志/gen_stories_vllm.py/gen_stories.py/leak_check_full.json → 只读 git 查询（1 次提交、data/generated 被忽略）→ 扫描旧 `max_dirs=16` 产物并用自带 manifest.json 做 sha256 基线对拍（calib_qwen36 8/8、directions 2 个一致；demo 2 个无基线）→ 只读运行 pytest 不写盘子集（10 passed/1 skipped/4 deselected）→ 核查采样/模板/服务端参数与 vLLM 进程/GPU 状态 → 扫描全部 127,200 条故事元数据与参数分布 → 评估重跑不可行并给出 Unblock Condition → 新建本报告与同名 JSON。

### 交接状态

- AC-2 逐字节对拍：**未闭合（partial）**——`calib_qwen36` + `directions/manifest_*` + `directions/serene_*` 3 项一致（pass）；`demo` / `demo_qwen36` 2 项 **当前不可判定**（无 sha 基线）。
- AC-2 旧 16 回退用例：**已闭合（pass）**——只读子集 10 passed（含回退关键用例）+ 历史 E2E legacy16 4 passed。
- AC-3 元数据/数量/泄漏：**已闭合（pass）**——127,200 篇、必需字段 0 缺失。
- AC-3 同 seed/同 prompt 复现：**当前不可判定**——未重跑，无对比产物，且采样/并发/重试/混合来源存在不可逐字复现因素。
- GN-004 审查：**未闭合**（需主线程拉起或人工替代）。

### 最终结果

- 结论：AC-2 = partial（3 项 sha 一致 + 2 项 current_undeterminable + 旧 16 回退用例通过）；AC-3 = 元数据项 pass / 复现项 current_undeterminable。
- 产出：`t9_acc2_acc3_recheck.md`、`t9_acc2_acc3_recheck.json`（仅新建这两个文件）。
- 未闭合项：`demo` / `demo_qwen36` 旧 16 产物无基线；AC-3 复现缺重跑对比或人类接受可复现口径；GN-004 待主线程。
