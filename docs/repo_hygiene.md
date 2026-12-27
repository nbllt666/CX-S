# 仓库卫生与占用说明（CX-S）

> 口径日期：2026-12-13。占用数字为 `Get-ChildItem -Recurse | Measure-Object Length` 实测值，随运行会变，只作量级参考。
> 本文件只回答四件事：**什么最占空间、怎么清、什么不该提交、怎么恢复生成**。三级契约与目录规范见 `public/` 与 `.trae/rules/`。

## 一、大目录占用

### 1.1 CX-S（本仓）

| 目录 | 占用 | 文件数 | 性质 | 是否入库 |
| --- | --- | --- | --- | --- |
| `data/models/` | 124,202 MB（≈121 GB） | 68 | 模型权重（`.gguf` / `.strata`）+ tokenizer + `manifest.json` | 否（`.gitignore` 已忽略） |
| `data/generated/` | 4,367 MB | 463 | 标定 dump、probe、方向产物、presets | 否 |
| ├ `calib_dump_qwen36/` | 2,559 MB | 248 | 逐层残差 dump（`.bin`，`--fixed-experts` 口径） | 否 |
| ├ `emotion171/` | 842 MB | 22 | 171 情绪方向契约产物（`steer_vectors.json` 等 8 件） | 部分（`*.npz` 与 `*.bin` 被忽略） |
| │ └ `emotion171/token_level/` | 830 MB | 9 | token 级评估张量转储 | 否 |
| ├ `directions/` | 398 MB | 105 | 自定义标定方向（每方向 8 件 + manifest） | 否（`*.npz` 被忽略） |
| ├ `logits_matrix/` | 243 MB | 16 | 8×16 logits 对拍矩阵 | 否 |
| ├ `calib_dump_det_pool1/`、`calib_dump_determinism/` | 118 MB ×2 | 16 ×2 | 可复现性对照 dump | 否 |
| ├ `demo/`、`demo_qwen36/` | 31 MB ×2 | 13 ×2 | 演示用合成方向（仅链路回归） | 否（`*.npz` 被忽略） |
| └ `calib_qwen36/` | 29 MB | 11 | 生产标定方向（10 方向 / 39 层） | 部分 |
| `data/reports/` | 69 MB | 350 | 验收报告、引擎日志、审计 jsonl — **报告一律保留** | 部分（`*.log`/`*.err`/`*.out` 被忽略） |
| `build/` | 654 MB | 557 | 构建产物与实验中间态 | 否 |
| ├ `build/engine/` | 577 MB | — | 两个引擎二进制（`strata-q36`、`strata-q4lite`）+ `*.pre-*.bak` 回退备份 | 否 |
| ├ `build/steer/` | 37 MB | — | 注入核编译中间件 | 否 |
| ├ `build/motivation_v2/` | 35 MB | — | 171 情绪实验脚本、`emotion171/stories`、`pointer_cache` | 否（`stories/`、`pointer_cache/` 已忽略） |
| ├ `build/engine_patch/` | 2.7 MB | — | 补丁构建中间产物 | 否 |
| └ `build/cuda/`、`build/smoke/` | 1.3 MB / 1 MB | — | CUDA 探针与冒烟 | 否 |
| `vendor/` | 360 MB | 8,902 | 上游 `strata` 引擎源码（自带 `.git`，pin `f73230db`） | 否（`vendor/strata/` 已忽略） |
| `dist/` | 232 MB | 2 | 交付包 `CX-S-quickstart.zip`（源码 + 已构建 q36 引擎，不含权重） | 忽略 `dist/*.zip` |
| `data/vision_cache/` | 6.1 MB | 4 | vision 侧缓存 | 否 |
| `engine_patch/` | 2 MB | 30 | **补丁制品与备份，保留**（`STEER_PROTOCOL.md` / `engine_vendor.diff` / `apply.ps1` / `backup_*`） | `*.patch`、`*.md` 入库 |
| `public/` | 0.2 MB | 63 | 三层契约 + `BASELINE.json`（只读） | 是 |

### 1.2 CX-O（对照仓，仅供参考）

| 目录 | 占用 | 说明 |
| --- | --- | --- |
| `models/` | 63,640 MB | 语音 / 推理大模型权重 |
| `DiffSinger/` | 1,626 MB | 歌声合成子工程 |
| `py311/` | 1,242 MB | 便携虚拟环境（目录名 `py311`，实际 Python 3.13.9） |
| `third_party/` | 1,001 MB | 第三方依赖树 |
| `LLM_Live2D-master/` | 65 MB | Live2D 前端 |
| `.archive/` | 20 MB | 归档快照 |
| `logs/` | 6.2 MB | 运行日志 |

## 二、清理命令

### 2.1 缓存（可随时清，纯生成物）

```powershell
# 两仓通用：清 __pycache__ / .pytest_cache / .mypy_cache / .ruff_cache / *.pyc
$repos = @('c:\CX-S', 'c:\CX-O')
foreach ($repo in $repos) {
  Get-ChildItem $repo -Recurse -Directory -Force -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -in @('__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache') } |
    ForEach-Object { Remove-Item $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
  Get-ChildItem $repo -Recurse -File -Force -Filter *.pyc -ErrorAction SilentlyContinue |
    Remove-Item -Force -ErrorAction SilentlyContinue
}
```

2026-12-13 实测：CX-S 释放 6.7 MB / 18 个缓存目录，CX-O 释放 487.4 MB / 3,009 个缓存目录 + 24,675 个 `*.pyc`，合计约 **494 MB、27,439 个文件**。

### 2.2 临时文件（有边界）

```powershell
# 只清仓内明确的 *.tmp 与 *.bak
Get-ChildItem c:\CX-S, c:\CX-O -Recurse -File -Force -Include *.tmp, *.bak -ErrorAction SilentlyContinue |
  Where-Object {
    # 例外 1：build/engine/*.bak 是引擎回退备份，必须保留
    $_.FullName -notmatch '\\build\\engine\\[^\\]+\.bak$' -and
    # 例外 2：engine_patch 下的补丁与备份一律不动
    $_.FullName -notmatch '\\engine_patch\\'
  } | Select-Object FullName, Length, LastWriteTime
```

**不要顺手清 `%TEMP%`**：那里混有其它进程与用户文件，本仓的探针日志并不落在 `%TEMP%` 根目录。

### 2.3 绝对不清理的路径

| 路径 | 原因 |
| --- | --- |
| `data/reports/**` | 验收证据链，删掉即无法复现「已完成」的判定 |
| `engine_patch/*.patch`、`engine_patch/*.md`、`engine_patch/backup_*/` | 补丁制品与回退备份 |
| `build/engine/*.bak` | 引擎升级前的回退备份（`*.pre-gbind.bak` / `*.pre-slot256.bak`） |
| `public/` | 契约物理载体，只读；变更必须走 `s0601` |
| `data/models/manifest.json`、`SHA256SUMS.txt` | 权重校验清单 |
| `vendor/strata/` | 上游源码，自带 `.git`，重取成本高 |

## 三、不应提交的目录

`.gitignore` 已覆盖下表；新增子目录时保持同一口径，不要用 `git add -f` 绕过。

```text
data/models/            模型权重（*.gguf / *.safetensors / *.strata / *.npz）
data/generated/         标定 dump、方向产物、token_level 张量、logits 矩阵
data/vision_cache/
build/                  全部构建产物（engine / cuda / steer / engine_patch / smoke / motivation_v2）
dist/*.zip              交付包
build/seal4/*_test、build/motivation_v2/vision-cpu/bin/、.trae-html-share-packages/   已编译测试二进制与分享包（2026-12-27 清理）
vendor/strata/          嵌套仓库
__pycache__/ *.py[cod] .pytest_cache/ .mypy_cache/ .ruff_cache/ .coverage htmlcov/ .tox/ .nox/ .ipynb_checkpoints/ node_modules/
*.log *.tmp *.temp .screenshots/
.idea/ .vscode/ .DS_Store Thumbs.db desktop.ini *.swp *.swo *~ *.pid   （2026-12-27 补全）
config.json *.env *.key *.pem secrets*    （模板例外：config.example.json、public/config_template/）
engine_patch/backup_*/  （保留 *.patch 与 *.md）
```

允许入库的生成物仅限**小体积契约夹具**：`public/**/*.npz`、`contracts/**/*.npz`（`.gitignore` 中有显式反选）。

## 四、如何恢复生成

按「权重 → 引擎 → 标定 → 语料」顺序恢复，每步都有可验证产物。

### 4.1 模型权重（`data/models/`）

```powershell
python scripts/fetch_models.py      # 断点续传 + SHA256 校验，约 57 GB
```

已有权重时改用复制：`.\deploy.ps1 model-download` 或 `.\deploy.ps1 model-copy -ModelFile <已有权重>`。

### 4.2 引擎（`build/engine/`）

```powershell
powershell -File scripts/build_engine.ps1     # 产出 strata-q36 与 strata-q4lite
```

### 4.3 标定方向（`data/generated/calib_qwen36/`）

```powershell
# 1) probe → 逐层残差 dump（--fixed-experts 保证逐 bit 可复现）
strata-q36 --probe-file probes.tsv --dump-residuals-dir D --fixed-experts
# 2) 离线标定 → 8 件契约产物
python tools/calibrate_from_residuals.py --dump-dir D --out data/generated/calib_qwen36
```

### 4.4 情绪语料与 token 级评估（`build/motivation_v2/emotion171/`、`data/generated/emotion171/token_level/`）

语料由 `build/motivation_v2/emotion171/gen_daemon.py` 驱动，**分批可断点续跑**：

```powershell
cd build\motivation_v2\emotion171

python gen_daemon.py --plan-only                                   # 只看批次计划，不跑
python gen_daemon.py --topics 20  --per-topic 2  --max-hours 2     # 小批试跑
python gen_daemon.py --words all --topics 100 --per-topic 12 --max-hours 8 --batch-words 1
```

- 进度：`stories/daemon_state.json` + 批次台账；日志：`data/reports/t2b_gen_daemon_<run_id>.log`。
- 崩溃恢复：每个批次内部自行 `gen_stories.py --resume` 回填缺口；失败批次跳过不致命（`--batch-retries`）。
- GPU 门控：每批次前检查显存与温度；单批单词（`--batch-words 1`）把引擎冷启动（35–65 s）摊到 ≥20 条故事上。
- token 级评估：`python evaluate_token_level.py` / `extract_token_level.py`，产物落在 `data/generated/emotion171/token_level/`。

### 4.5 清理后的自检

```powershell
$env:CX_STEER_SKIP_BUILD='1'; python -m pytest -q     # 全量 610 passed / 3 skipped 口径
python tools/check_public_contracts.py                # 契约与 BASELINE.json 一致
```

## 五、交接状态

- 工程过程：完成两仓缓存清理（`__pycache__` / `.pytest_cache` / `*.pyc`）、仓内 `*.tmp` 清理、两仓 `.editorconfig` 落地、本文件与 README「仓库结构与运行环境」小节。
- 交接状态：**已闭合**（清理与文档产出均有实测数字与文件实体）。
- 最终结果：释放约 494 MB / 27,439 个文件；`build/engine/*.bak`、`engine_patch/`、`data/reports/` 全部保留；未闭合项见下。
- 未闭合项：`c:\CX-O\tools\voicews_inference.py.bak`（13 KB）经哈希比对与 `DiffSinger/voicews_inference.py` 不同，`tools/` 下无同名 `.py`，可能是该变体的唯一副本，**未删除**，等人类裁决是保留还是先回填为 `.py`。
