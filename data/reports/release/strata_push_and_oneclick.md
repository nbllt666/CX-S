# T9 Strata 推送与一键安装验证（Strata-turbo-steel）

> 生成时间（UTC）：2026-12-20T02:58:13Z
> 证据日志：`data/reports/release/strata_push.log`、`data/reports/release/strata_oneclick_verify.log`、`data/reports/release/oneclick_smoke/`、`data/reports/release/security_check.log`

## 1. 远端推送

| 项 | 值 |
|---|---|
| 远端 | `git@github.com:nbllt666/Strata-turbo-steel.git` |
| 保留的上游 origin | `https://github.com/Niko1221/Strata.git` |
| 基底 | 上游 v0.2.27（`f73230dbd`，本地浅克隆边界）+ 3 个既有本地 commit（STEER v1 / calibration probe dump / docs） |
| 推送分支 | `turbo-steel` |
| commit | `8d26c80e992ec5544a83d7e6e1bd4977571ce029`（fork 全部本地改动）→ `1b8cdc44ddf6648d5ee887e5b0c1fc8b646955d5`（内置 cx_steer 头文件，独立克隆可编译） |
| 远端 `turbo-steel` | `1b8cdc44ddf6648d5ee887e5b0c1fc8b646955d5` |
| 远端 `main`（未触碰） | `1503ce9f3b2b175c7b1feb74c1f2dd5cf58656e2`（上游镜像） |
| 推送方式 | 新建分支（非强制）；第二次 fast-forward；无 force-push |

说明：本地 `vendor/strata` 历史（浅克隆、基于 2026-12-04 的 v0.2.27）与远端 `main`（上游 2026-12-19 `1503ce9f`）分叉，无法 fast-forward 到 `main`；为避免覆盖上游历史，推到独立分支 `turbo-steel`。**克隆请加 `-b turbo-steel`**。

## 2. 新克隆一键安装验证

- 克隆：`git clone --depth 1 --branch turbo-steel --single-branch https://github.com/nbllt666/Strata-turbo-steel.git`（Windows 侧经代理 `127.0.0.1:7897`，WSL 直连 clone 卡住），拷入 WSL `/root/release/strata-oneclick-test`，按 Linux 克隆语义 checkout（`setup.sh` = `100755`，LF），`git status` 干净；HEAD `1b8cdc44ddf6648d5ee887e5b0c1fc8b646955d5`。
- 入口文件完整性：`START-HERE.bat`、`UPDATE.bat`、`setup.sh`（可执行）、`terminal/setup.py`（AST 解析 OK、`--help` exit 0）、`docs/SOURCE_INSTALL.md` 均存在，blob 与本地 `vendor/strata` 同一 commit（`START-HERE.bat`/`setup.sh`/`UPDATE.bat` 在 Linux checkout 下 sha256 逐字节相同；`terminal/setup.py`/`SOURCE_INSTALL.md` 只因 Windows 工作副本 CRLF 不同）。
- `--update` 机制：`START-HERE.bat` 无参数 → `terminal/setup.py`（无 git pull）；带 `--update` → `update_pull()` → `git pull -q --ff-only`（`terminal/setup.py:8627-8682`）。新克隆 `origin=Strata-turbo-steel`、`branch.turbo-steel` 跟踪 `origin/turbo-steel`，`git pull --ff-only` 实测 `Already up to date.`（exit 0）。**边界**：若把 `origin` 改回上游 `Niko1221/Strata` 再 `--update`，会试图并入上游 main 或 ff-only 失败——使用 fork 时保持 `origin=turbo-steel` 且不要用 `--update` 拉上游。`docs/SOURCE_INSTALL.md` 未改动。
- 构建（非交互等价步骤）：未跑完整交互式 `./setup.sh`（会建 `.venv` 联网装依赖 + 下载数十 GB 模型）；按 `SOURCE_INSTALL.md` 的 Linux 直接源码构建在**新克隆目录**内执行 `cmake -G Ninja -S engine -B build/engine/build-q36 -DCMAKE_BUILD_TYPE=Release -DSTRATA_ENABLE_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86 -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc` + `cmake --build ... --target strata-q36 -j`（CUDA 13.3 / sm86 / 默认 `STRATA_GBIND=OFF`；PATH 仅保留 Linux 路径以避免 9p 扫描卡顿）。结果：configure exit=0，build exit=0，产物 sha256 `eb7e1f30ed4b9af316dd81d48c240adbc0398de15b954b83724ee717a1f3a696`。
- 发现的独立克隆构建缺陷（已修）：fork 的 STEER 代码 `#include <cx_steer/...>` 原先只在 CX-S 父仓 `include/cx_steer/`；已在 `engine/include/cx_steer/` 内置两个自包含头文件（`scalar_step.hpp` sha `89507653…cd05`、`steer_types.hpp` sha `2b2d5409…cb6d`，与原件逐字节一致），target include 已覆盖，无需改 CMake。
- 冒烟（GPU1，本地模型 `/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`，不下载）：

| 模式 | READY | GEN tokens | exit | elapsed s | DONE |
|---|---|---|---|---|---|
| `--kv fp16` | True | 16 | 0 | 66.1 | DONE 16 7 157.3 468.0 length 0 0 0 0 0 0 0 0.0 7 0 |
| `--kv seal4_q4` | True | 16 | 0 | 41.61 | DONE 16 7 54.4 456.8 length 0 0 0 0 0 0 0 0.0 7 0 |
| `--kv seal4_lossless` | True | 16 | 0 | 40.37 | DONE 16 7 69.3 770.9 length 0 0 0 0 0 0 0 0.0 7 0 |

- 说明：`strata-q36` 无 `--help`/`--version` 选项（未知选项打印 usage 并 exit 2，与既有 `strata-q4-lite` 一致，usage 原文见日志）；最小冒烟以 `--serve` READY + 一条 greedy GEN(16) 为准。`seal4_q4` 的新克隆日志行确认码表从默认路径 `build/seal4/cptc_L10_b4_table.bin` 加载（1024 fp32 levels）；`fp16` 与 `seal4_q4` 16/16 token 一致（7-token prompt 未触发 sealed block），`seal4_lossless` 16 个中 15 个一致、末 1 个因 fp16→bf16→fp16 舍入分叉（既有精度边界）。

- 冒烟结论：**PASS（三模式 READY + 生成 + exit 0）**。`seal4_q4` 按默认查找路径加载随包码表（拷到新克隆 `build/seal4/cptc_L10_b4_table.bin`）；`CXS_SEAL4.md` 另给出 `STRATA_SEAL4_TABLE` 用法。

## 3. 安全与边界

- 安全检查 PASS：两仓均无密钥/私钥、无模型权重（仅 4096 B 码表与上游测试 fixture）、无 >100 MB 文件、无构建产物；未 force-push，远端 `main` 未触碰（详见 `security_check.log`）。
- 未运行项：完整 `./setup.sh`（venv/依赖/模型准备，网络与体积受限）；`strata-q4-lite` 未在新克隆重建（本 fork 新特性只涉及 q36）。
- 本地 CX-S 二进制未重建（T9 只新增头文件与文档，不改变父仓已有构建；T4 的 fp16 64/64 证据保持有效）。
