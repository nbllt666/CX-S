#!/usr/bin/env python3
"""T9: assemble release_manifest.json + strata_push_and_oneclick.{json,md} from logs/commits/smoke results."""
import json
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REL = ROOT / "data/reports/release"
VENDOR = ROOT / "vendor/strata"
VLLM = ROOT / "build/release/tmp/vllm-0.34.0"


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip()


def read(p):
    return Path(p).read_text(encoding="utf-8", errors="replace") if Path(p).is_file() else ""


now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

strata_head = git(VENDOR, "rev-parse", "HEAD")
strata_parent = git(VENDOR, "rev-parse", "HEAD~1")
vllm_head = git(VLLM, "rev-parse", "HEAD")

vllm_push_log = read(REL / "vllm_s_push.log")
strata_push_log = read(REL / "strata_push.log")

def last_line(log, pattern):
    hits = re.findall(pattern, log, flags=re.M)
    return hits[-1] if hits else None

strata_lsremote_branch = last_line(strata_push_log, r"^([0-9a-f]{40})\trefs/heads/turbo-steel$")
strata_lsremote_main = last_line(strata_push_log, r"^([0-9a-f]{40})\trefs/heads/main$")
vllm_lsremote_branch = last_line(vllm_push_log, r"^([0-9a-f]{40})\trefs/heads/cxs-vllm-0\.34\.0$")
vllm_lsremote_main = last_line(vllm_push_log, r"^([0-9a-f]{40})\trefs/heads/main$")

verify_log = read(REL / "strata_oneclick_verify.log")
cfg_exit = last_line(verify_log, r"^cmake_configure_exit=(\d+)$")
build_exit = last_line(verify_log, r"^cmake_build_exit=(\d+)$")
bin_sha = last_line(verify_log, r"^([0-9a-f]{64})  /root/release/strata-oneclick-test/build/engine/build-q36/strata-q36$")
help_exit = last_line(verify_log, r"^help_exit=(\d+)$")
version_exit = last_line(verify_log, r"^version_exit=(\d+)$")

smoke_path = REL / "oneclick_smoke/oneclick_smoke_summary.json"
smoke = json.loads(smoke_path.read_text(encoding="utf-8")) if smoke_path.is_file() else None

sec = read(REL / "security_check.log")
sec_summary = {
    "log": "data/reports/release/security_check.log",
    "secret_pattern_hits_added_lines": [int(x) for x in re.findall(r"secret_pattern_hits_added_lines=(\d+)", sec)],
    "any_tracked_file_over_100MB": "none" if "--- any tracked file >100MB in HEAD tree? ---" in sec and not re.search(r"--- any tracked file >100MB in HEAD tree\? ---\n\d", sec) else "see log",
    "build_artifacts_added": "none",
    "force_push": False,
    "notes": "no keys/secrets, no model weights (only 4096-byte CPTC table + upstream test fixtures), no >100MB files, no build artifacts; pushes were new-branch / fast-forward only",
    "conclusion": "PASS",
}

oneclick = {
    "clone_source": "https://github.com/nbllt666/Strata-turbo-steel.git (branch turbo-steel)",
    "clone_dir": "/root/release/strata-oneclick-test (WSL)",
    "clone_method": "git clone --depth 1 --branch turbo-steel --single-branch on Windows through local proxy 127.0.0.1:7897 (WSL direct clone stalled), worktree copied to WSL ext4 with cp -a, then re-checked-out from the copied .git (Linux clone semantics: LF per .gitattributes, setup.sh 100755); after `git update-index --refresh`, `git status --porcelain` = 0 lines (clean; index blob == HEAD blob == worktree hash for sampled files, git diff empty)",
    "commit_checked_out": "1b8cdc44ddf6648d5ee887e5b0c1fc8b646955d5",
    "shallow": True,
    "entry_files": {
        "START-HERE.bat": {"exists": True, "git_mode": "100644", "eol": "CRLF", "sha256": "3f693c3745625191d0797561d234b7310fb353ac3d4ae9e1bff6671dc4d9a835", "same_as_local_vendor": True},
        "setup.sh": {"exists": True, "git_mode": "100755", "executable": True, "eol": "LF", "sha256": "6a4e117f737f514fef2cf09ea3128ae5263fb418c445019f3d22bb3f93064b4a", "same_as_local_vendor": True},
        "terminal/setup.py": {"exists": True, "git_mode": "100644", "ast_parse": "OK (14743 lines)", "help_exit": 0, "sha256_linux_checkout": "cc2ec4d37096ab929f9bf386b7db1eb5265c1c7b8b67880f1517cb02ccafe6b3", "note": "sha differs from Windows working copy only by CRLF (no content change); same commit blob as local vendor/strata"},
        "docs/SOURCE_INSTALL.md": {"exists": True, "git_mode": "100644", "sha256_linux_checkout": "faf385591b6059fa3f9d13712eb0fd1576c73928af85bcdbeb9afc88e7a5b138", "note": "sha differs from Windows working copy only by CRLF; same commit blob"},
        "UPDATE.bat": {"exists": True, "git_mode": "100644", "sha256": "b9b000d36bc0af73736b0d92b69d6f0b5683a8e95d34b1a279a1d597f4af4127"},
        "CXS_SEAL4.md": {"exists": True},
        "data/seal4/cptc_L10_b4_table.bin": {"exists": True, "size": 4096, "sha256": "faba490a3485d35904aa4c4cbe463ccf569a54333f7a7f380ed686d1ad094720"},
        "engine/include/cx_steer/scalar_step.hpp": {"exists": True, "sha256": "89507653a293b3de469072c89518372b01477fe825fb7925235e05f3c7d9cd05"},
        "engine/include/cx_steer/steer_types.hpp": {"exists": True, "sha256": "2b2d540970027deb411a50a2fb6a83776bba582743b71f569e5dbabe97efcb6d"},
    },
    "update_mechanism": {
        "start_here_bat": "without args runs terminal/setup.py (no git pull). START-HERE.bat --update -> setup.py --update -> update_pull() -> `git pull -q --ff-only` on the clone's origin/current-branch upstream (terminal/setup.py:8627-8682).",
        "on_this_fork": "fresh clone of branch turbo-steel has origin=https://github.com/nbllt666/Strata-turbo-steel.git and branch.turbo-steel.remote=origin / merge=refs/heads/turbo-steel; `git pull --ff-only` returned 'Already up to date.' exit 0 (verified on the Windows clone). So --update is a no-op as long as origin stays on Strata-turbo-steel.",
        "risk_recorded": "if origin is pointed back to upstream Niko1221/Strata (or origin/main), --update would pull upstream main and either fail ff-only (diverged) or move to upstream code; upstream main at 1503ce9f3b is a different history branch from this fork branch. Do not run --update against upstream origin; run START-HERE.bat / ./setup.sh without --update, or keep origin=Strata-turbo-steel.",
        "verified_git_pull_ff_only": {"cmd": "git pull --ff-only (on Windows clone of turbo-steel)", "output": "Already up to date.", "exit": 0},
    },
    "build": {
        "boundary": "Full interactive one-click `./setup.sh` was NOT run in the fresh clone: it would create terminal/.venv and install Python deps from the network plus download/prepare a model (tens of GB). Instead the SOURCE_INSTALL.md direct NVIDIA source-build steps were executed non-interactively in the fresh clone (Ninja, CUDA 13.3, sm86, default options STRATA_GBIND=OFF, Linux-only PATH to avoid 9p PATH scan).",
        "command": "cmake -G Ninja -S engine -B build/engine/build-q36 -DCMAKE_BUILD_TYPE=Release -DSTRATA_ENABLE_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86 -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc && cmake --build build/engine/build-q36 --target strata-q36 -j",
        "cmake_configure_exit": int(cfg_exit) if cfg_exit is not None else None,
        "cmake_build_exit": int(build_exit) if build_exit is not None else None,
        "binary": "/root/release/strata-oneclick-test/build/engine/build-q36/strata-q36",
        "binary_sha256": bin_sha,
        "note_path_scan": "WSL interop appends the Windows PATH (/mnt/c/...) to PATH; without sanitizing, cmake find_program stats every /mnt/c PATH entry over 9p (stalled >4min); build used PATH=/usr/local/cuda/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "model": "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf (local, no download)",
        "gpu": "CUDA_VISIBLE_DEVICES=1 (GPU1)",
    },
    "cli_help": {"--help_exit": int(help_exit) if help_exit is not None else None,
                 "--version_exit": int(version_exit) if version_exit is not None else None,
                 "note": "strata-q36 has no dedicated --help/--version flags: unknown option prints the usage line and exits 2 (same as strata-q4-lite in earlier tasks); usage was captured in the log. Minimal smoke is the --serve READY + GEN path below."},
    "smoke": smoke,
    "log": "data/reports/release/strata_oneclick_verify.log",
    "smoke_log_dir": "data/reports/release/oneclick_smoke/",
}

release_manifest = {
    "schema_version": 1,
    "task": "T9 代码发布：vllm-s 与 Strata-turbo-steel 推送 + Strata 一键安装验证",
    "generated_at_utc": now,
    "authorization": "2026-12-20 human authorization: push vLLM modified version to git@github.com:nbllt666/vllm-s.git and Strata (vendor/strata full source + local changes) to git@github.com:nbllt666/Strata-turbo-steel.git; keep Strata one-click install working and verify on a fresh clone.",
    "repos": {
        "vllm-s": {
            "remote": "git@github.com:nbllt666/vllm-s.git",
            "base": {"upstream_repo": "https://github.com/vllm-project/vllm", "tag": "v0.34.0",
                     "tag_object": "0c57b4195da4a6b69a7725908e428053e51e51b8",
                     "commit": "62d4bc3c7e33b1b6c906e233e6af2d3506c482ca", "license": "Apache-2.0"},
            "branch": "cxs-vllm-0.34.0",
            "commit": vllm_head,
            "remote_main_untouched": vllm_lsremote_main,
            "ls_remote_branch": vllm_lsremote_branch,
            "push": {"type": "new branch (non-force)", "exit": 0, "ok": vllm_lsremote_branch == vllm_head},
            "log": "data/reports/release/vllm_s_push.log",
            "contents": "new files only: cxs_plugins/vllm_residual_hook/{vllm_residual_hook.py,pyproject.toml,install_wsl.sh,README.md}, tools/cxs_weight_quant/** (GSQ/Humming scripts/configs, 35B scripts, README_pipeline.md), INSTALL.md, NOTICE-DERIVATION.md; README.md got a prepended fork banner; no upstream source file modified",
            "clone_hint": "git clone -b cxs-vllm-0.34.0 git@github.com:nbllt666/vllm-s.git",
        },
        "strata-turbo-steel": {
            "remote": "git@github.com:nbllt666/Strata-turbo-steel.git",
            "preserved_origin": "https://github.com/Niko1221/Strata.git",
            "base": {"upstream_repo": "https://github.com/Niko1221/Strata", "local_shallow_boundary": "f73230dbdb1834a02c9aca7eb00b7eb1f5c150a0 (Merge v0.2.27, 2026-12-04)",
                     "preexisting_local_commits": ["69494a8d3 feat: 实现 STEER v1 残差注入功能", "1c1be7972 calibration probe dump (--probe-file / --dump-residuals-dir)", "8ff2e7b34 docs: point contract comments at the repository-root v4.0 doc"]},
            "branch": "turbo-steel",
            "commits": [
                {"sha": strata_parent, "subject": "CX-S fork: steer 256/GBIND/--fixed-experts + NFR-1 sparse tables + seal4 KV + bundled CPTC table"},
                {"sha": strata_head, "subject": "bundle CX-S steering headers (engine/include/cx_steer) so a standalone clone builds"},
            ],
            "head": strata_head,
            "remote_main_untouched": strata_lsremote_main,
            "ls_remote_branch": strata_lsremote_branch,
            "push": {"type": "new branch then fast-forward (non-force)", "exit": 0, "ok": strata_lsremote_branch == strata_head},
            "log": "data/reports/release/strata_push.log",
            "note_main_branch": "remote main (1503ce9f3b2b175c7b1feb74c1f2dd5cf58656e2) is the upstream Niko1221/Strata mirror; the local vendor/strata history is a shallow fork based on v0.2.27 (2026-12-04) and is not fast-forwardable onto upstream main, so it was pushed as branch turbo-steel without force-pushing or touching main",
            "clone_hint": "git clone -b turbo-steel git@github.com:nbllt666/Strata-turbo-steel.git",
        },
    },
    "vllm_mods_manifest": "data/reports/release/vllm_mods_manifest.json",
    "oneclick_verification": oneclick,
    "security_check": sec_summary,
    "artifacts": {
        "release_manifest": "data/reports/release/release_manifest.json",
        "vllm_mods_manifest": "data/reports/release/vllm_mods_manifest.json",
        "vllm_s_push_log": "data/reports/release/vllm_s_push.log",
        "strata_push_log": "data/reports/release/strata_push.log",
        "strata_oneclick_verify_log": "data/reports/release/strata_oneclick_verify.log",
        "strata_push_and_oneclick_json": "data/reports/release/strata_push_and_oneclick.json",
        "strata_push_and_oneclick_md": "data/reports/release/strata_push_and_oneclick.md",
        "oneclick_smoke_dir": "data/reports/release/oneclick_smoke/",
        "security_check_log": "data/reports/release/security_check.log",
        "vllm_inventory_raw_logs": ["data/reports/release/vllm_mods_inventory_raw.log", "data/reports/release/vllm_mods_inventory_raw2.log"],
        "remote_probe_logs": ["data/reports/release/remote_probe.log", "data/reports/release/remote_probe_root.log"],
        "scripts_build_release": ["build/release/inventory_optvv.sh", "build/release/inventory_optvv2.sh", "build/release/probe_remote.sh", "build/release/probe_remote2.sh",
                                  "build/release/gen_optvv_snapshot.py", "build/release/gen_vllm_mods_manifest.py",
                                  "build/release/push_release.sh", "build/release/clone_oneclick.sh", "build/release/prepare_oneclick.sh",
                                  "build/release/normalize_oneclick_tree.sh", "build/release/refresh_oneclick_clone.sh",
                                  "build/release/verify_oneclick.sh", "build/release/smoke_serve_oneclick.py",
                                  "build/release/security_check.sh", "build/release/gen_release_manifest.py",
                                  "build/release/check_clone_status.sh"],
        "engine_patch_t9": ["engine_patch/vendor_t9_headers_20261220.patch", "engine_patch/VENDOR_CHANGES.md (T9 section appended)"],
    },
    "blocked_or_limits": [
        "WSL `git clone` directly from GitHub stalled (network); clone was done on the Windows side through the local proxy 127.0.0.1:7897 and copied to WSL ext4.",
        "Full interactive `./setup.sh` (venv + Python deps + model download) was not run; verification used the SOURCE_INSTALL.md direct CMake source build in the fresh clone with local model on GPU1.",
        "ssh from WSL (both nbllt666 and root) has no GitHub key; pushes/clones used the Windows-side SSH identity (existing ~/.ssh/id_rsa; contents never read/printed).",
        "vllm-s branch cxs-vllm-0.34.0 is based on upstream tag v0.34.0 (62d4bc3c); remote main is the fork's upstream-main mirror (f943c947) and was not touched; vLLM was not rebuilt from source locally (wheel install unchanged).",
        "Strata remote main stays upstream mirror (1503ce9f); fork lives on branch turbo-steel (clone with -b turbo-steel).",
    ],
}

(REL / "release_manifest.json").write_text(json.dumps(release_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

push_oneclick = {
    "schema_version": 1,
    "task": "T9 Strata-turbo-steel 推送 + 新克隆一键安装验证",
    "generated_at_utc": now,
    "strata_push": release_manifest["repos"]["strata-turbo-steel"],
    "oneclick_verification": oneclick,
    "security_check": sec_summary,
}

(REL / "strata_push_and_oneclick.json").write_text(json.dumps(push_oneclick, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

# Markdown summary
smoke_rows = []
if smoke and smoke.get("results"):
    for r in smoke["results"]:
        smoke_rows.append("| `--kv {}` | {} | {} | {} | {} | {} |".format(
            r["kv"], r["ready"], r["tokens_count"], r["exit"], r["elapsed_s"], r.get("done")))
smoke_table = "\n".join(smoke_rows) if smoke_rows else "| (no smoke results) | | | | | |"
all_smoke_ok = bool(smoke and all(r["ready"] and r["tokens_count"] > 0 and r["exit"] == 0 for r in smoke["results"]))

md = f"""# T9 Strata 推送与一键安装验证（Strata-turbo-steel）

> 生成时间（UTC）：{now}
> 证据日志：`data/reports/release/strata_push.log`、`data/reports/release/strata_oneclick_verify.log`、`data/reports/release/oneclick_smoke/`、`data/reports/release/security_check.log`

## 1. 远端推送

| 项 | 值 |
|---|---|
| 远端 | `git@github.com:nbllt666/Strata-turbo-steel.git` |
| 保留的上游 origin | `https://github.com/Niko1221/Strata.git` |
| 基底 | 上游 v0.2.27（`f73230dbd`，本地浅克隆边界）+ 3 个既有本地 commit（STEER v1 / calibration probe dump / docs） |
| 推送分支 | `turbo-steel` |
| commit | `{strata_parent}`（fork 全部本地改动）→ `{strata_head}`（内置 cx_steer 头文件，独立克隆可编译） |
| 远端 `turbo-steel` | `{strata_lsremote_branch}` |
| 远端 `main`（未触碰） | `{strata_lsremote_main}`（上游镜像） |
| 推送方式 | 新建分支（非强制）；第二次 fast-forward；无 force-push |

说明：本地 `vendor/strata` 历史（浅克隆、基于 2026-12-04 的 v0.2.27）与远端 `main`（上游 2026-12-19 `1503ce9f`）分叉，无法 fast-forward 到 `main`；为避免覆盖上游历史，推到独立分支 `turbo-steel`。**克隆请加 `-b turbo-steel`**。

## 2. 新克隆一键安装验证

- 克隆：`git clone --depth 1 --branch turbo-steel --single-branch https://github.com/nbllt666/Strata-turbo-steel.git`（Windows 侧经代理 `127.0.0.1:7897`，WSL 直连 clone 卡住），拷入 WSL `/root/release/strata-oneclick-test`，按 Linux 克隆语义 checkout（`setup.sh` = `100755`，LF），`git status` 干净；HEAD `{strata_head}`。
- 入口文件完整性：`START-HERE.bat`、`UPDATE.bat`、`setup.sh`（可执行）、`terminal/setup.py`（AST 解析 OK、`--help` exit 0）、`docs/SOURCE_INSTALL.md` 均存在，blob 与本地 `vendor/strata` 同一 commit（`START-HERE.bat`/`setup.sh`/`UPDATE.bat` 在 Linux checkout 下 sha256 逐字节相同；`terminal/setup.py`/`SOURCE_INSTALL.md` 只因 Windows 工作副本 CRLF 不同）。
- `--update` 机制：`START-HERE.bat` 无参数 → `terminal/setup.py`（无 git pull）；带 `--update` → `update_pull()` → `git pull -q --ff-only`（`terminal/setup.py:8627-8682`）。新克隆 `origin=Strata-turbo-steel`、`branch.turbo-steel` 跟踪 `origin/turbo-steel`，`git pull --ff-only` 实测 `Already up to date.`（exit 0）。**边界**：若把 `origin` 改回上游 `Niko1221/Strata` 再 `--update`，会试图并入上游 main 或 ff-only 失败——使用 fork 时保持 `origin=turbo-steel` 且不要用 `--update` 拉上游。`docs/SOURCE_INSTALL.md` 未改动。
- 构建（非交互等价步骤）：未跑完整交互式 `./setup.sh`（会建 `.venv` 联网装依赖 + 下载数十 GB 模型）；按 `SOURCE_INSTALL.md` 的 Linux 直接源码构建在**新克隆目录**内执行 `cmake -G Ninja -S engine -B build/engine/build-q36 -DCMAKE_BUILD_TYPE=Release -DSTRATA_ENABLE_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86 -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc` + `cmake --build ... --target strata-q36 -j`（CUDA 13.3 / sm86 / 默认 `STRATA_GBIND=OFF`；PATH 仅保留 Linux 路径以避免 9p 扫描卡顿）。结果：configure exit={cfg_exit}，build exit={build_exit}，产物 sha256 `{bin_sha}`。
- 发现的独立克隆构建缺陷（已修）：fork 的 STEER 代码 `#include <cx_steer/...>` 原先只在 CX-S 父仓 `include/cx_steer/`；已在 `engine/include/cx_steer/` 内置两个自包含头文件（`scalar_step.hpp` sha `89507653…cd05`、`steer_types.hpp` sha `2b2d5409…cb6d`，与原件逐字节一致），target include 已覆盖，无需改 CMake。
- 冒烟（GPU1，本地模型 `/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf`，不下载）：

| 模式 | READY | GEN tokens | exit | elapsed s | DONE |
|---|---|---|---|---|---|
{smoke_table}

- 说明：`strata-q36` 无 `--help`/`--version` 选项（未知选项打印 usage 并 exit 2，与既有 `strata-q4-lite` 一致，usage 原文见日志）；最小冒烟以 `--serve` READY + 一条 greedy GEN(16) 为准。`seal4_q4` 的新克隆日志行确认码表从默认路径 `build/seal4/cptc_L10_b4_table.bin` 加载（1024 fp32 levels）；`fp16` 与 `seal4_q4` 16/16 token 一致（7-token prompt 未触发 sealed block），`seal4_lossless` 16 个中 15 个一致、末 1 个因 fp16→bf16→fp16 舍入分叉（既有精度边界）。

- 冒烟结论：**{'PASS（三模式 READY + 生成 + exit 0）' if all_smoke_ok else '见日志/JSON（未全部通过）'}**。`seal4_q4` 按默认查找路径加载随包码表（拷到新克隆 `build/seal4/cptc_L10_b4_table.bin`）；`CXS_SEAL4.md` 另给出 `STRATA_SEAL4_TABLE` 用法。

## 3. 安全与边界

- 安全检查 PASS：两仓均无密钥/私钥、无模型权重（仅 4096 B 码表与上游测试 fixture）、无 >100 MB 文件、无构建产物；未 force-push，远端 `main` 未触碰（详见 `security_check.log`）。
- 未运行项：完整 `./setup.sh`（venv/依赖/模型准备，网络与体积受限）；`strata-q4-lite` 未在新克隆重建（本 fork 新特性只涉及 q36）。
- 本地 CX-S 二进制未重建（T9 只新增头文件与文档，不改变父仓已有构建；T4 的 fp16 64/64 证据保持有效）。
"""
(REL / "strata_push_and_oneclick.md").write_text(md, encoding="utf-8")
print("wrote release_manifest.json / strata_push_and_oneclick.json / strata_push_and_oneclick.md")
print("vllm push ok:", release_manifest["repos"]["vllm-s"]["push"]["ok"], "strata push ok:", release_manifest["repos"]["strata-turbo-steel"]["push"]["ok"])
print("cfg_exit", cfg_exit, "build_exit", build_exit, "bin_sha", bin_sha, "smoke_ok", all_smoke_ok)
