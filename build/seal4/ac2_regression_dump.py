#!/usr/bin/env python3
"""T1 AC-2 回归：seal4 dump hook 改前/改后默认路径一致性（--kv fp16，greedy）。

比较：
  1) 改前二进制 build/engine/strata-q36.pre-seal4dump 与改后 build/engine/strata-q36，
     同一固定 prompt（tokens 由 data/models/tokenizer_qwen36 分词）、temperature=0 seed=0（--tokens 路径本身贪心），
     `--kv fp16`，比较生成 token 序列逐 token 一致；
  2) 启动 banner 既有 KV 数值（`K / V cache --kv fp16 (2.00 KiB per token, per attention layer)` 与 `context N cells`）
     逐字一致（忽略空闲显存数字）；
  3) 默认路径（未设置 STRATA_KV_DUMP_DIR）不产生任何 dump 文件；
  4) 设置 STRATA_KV_DUMP_DIR 的探针 run 确实产出文件（形状/几何校验，仅 7 token，作 hook 可用性证据）。

输出：data/reports/seal4/dump_regression_20261220.json（+ 同名原始日志 ac2_*.log）。
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "data" / "reports" / "seal4"
OUT = REPORTS / "dump_regression_20261220.json"
PRE_BIN = ROOT / "build" / "engine" / "strata-q36.pre-seal4dump"
POST_BIN = ROOT / "build" / "engine" / "strata-q36"
WSL_DISTRO = "Ubuntu-24.04"
WSL_MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
GPU = "1"
PROMPT = "请用一句话描述你此刻的心情。"
N_GEN = 64
KV_DUMP_ROOT = ROOT / "data" / "generated" / "seal4" / "kv_dump"
PROBE_DIR = ROOT / "data" / "generated" / "seal4" / "_dump_probe_ac2"


def log(msg: str) -> None:
    """带时间戳日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def sha256_file(p: Path) -> str:
    """文件 sha256。"""
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def decode_raw(raw: bytes) -> str:
    """wsl.exe 输出可能混有 UTF-16LE 警告。"""
    if raw.count(b"\x00") > max(4, len(raw) // 4):
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def wsl(cmd: str, timeout: float = 900.0) -> tuple[int, str, str]:
    """在 WSL 里执行 bash 命令，返回 (exit, stdout, stderr)。"""
    p = subprocess.run(
        ["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", cmd],
        capture_output=True, timeout=timeout,
    )
    return p.returncode, decode_raw(p.stdout), decode_raw(p.stderr)


def wsl_path(p: Path) -> str:
    """Windows 路径 -> WSL /mnt 路径。"""
    s = str(p.resolve())
    return f"/mnt/{s[0].lower()}{s[2:].replace(chr(92), '/')}"


def smi() -> dict:
    """GPU 显存占用（nvidia-smi）。"""
    rc, out, _ = wsl("nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader,nounits")
    d = {"raw": out.strip().splitlines()}
    if rc == 0:
        for line in d["raw"]:
            parts = [x.strip() for x in line.split(",")]
            if len(parts) >= 2 and parts[0].isdigit():
                d[f"gpu{parts[0]}"] = int(parts[1])
    return d


def residual_pgrep() -> str:
    """WSL 内残留 strata-q36 进程（应为空）。"""
    rc, out, _ = wsl("pgrep -a strata-q36 || true", timeout=30)
    return out.strip()


def engine_cmd(binary: Path, ids: list[int], dump_dir: Path | None) -> str:
    """构造引擎 --tokens 命令（贪心生成 N_GEN）。"""
    env = f"STRATA_KV_DUMP_DIR={wsl_path(dump_dir)} " if dump_dir is not None else ""
    idstr = ",".join(str(i) for i in ids)
    return (
        f"cd /mnt/c/CX-S && {env}CUDA_VISIBLE_DEVICES={GPU} exec ./{binary.relative_to(ROOT).as_posix()} "
        f"--native {WSL_MODEL} --tokens {idstr} --n {N_GEN} --max-context 2048 --prefill 256 --mtp 0 "
        f"--kv fp16 --expert-vram 8 --fixed-experts"
    )


def parse_gen(out: str) -> list[int]:
    """解析 stdout 的 `gen: ...` 行。"""
    for line in out.splitlines():
        if line.startswith("gen:"):
            return [int(x) for x in line[4:].split()]
    raise RuntimeError(f"没有 gen: 行；stdout 尾部={out[-500:]!r}")


def banner_lines(err: str) -> dict:
    """抽取启动 banner 的 KV/容量行。"""
    ctx_line = next((l for l in err.splitlines() if "K / V cache --kv" in l), None)
    kv_norm = None
    if ctx_line is not None:
        m = re.search(r"(context \d+ cells, prompt chunk \d+.*?K / V cache --kv [^()]+\([0-9.]+ KiB per token, per "
                      r"attention layer\))", ctx_line)
        kv_norm = m.group(1) if m else ctx_line
    return {"context_and_kv_line": ctx_line, "kv_normalized": kv_norm}


def run_one(name: str, binary: Path, ids: list[int], dump_dir: Path | None) -> dict:
    """跑一次引擎，返回记录并写原始日志。"""
    cmd = engine_cmd(binary, ids, dump_dir)
    log(f"{name}: binary={binary.name} sha={sha256_file(binary)[:12]}… dump={'on' if dump_dir else 'off'}")
    t0 = time.time()
    rc, out, err = wsl(cmd, timeout=1200.0)
    elapsed = time.time() - t0
    log_path = REPORTS / f"ac2_{name}.log"
    log_path.write_text(f"$ {cmd}\n\n=== stdout ===\n{out}\n=== stderr ===\n{err}\n", encoding="utf-8")
    tokens = []
    gen_err = None
    if rc == 0:
        try:
            tokens = parse_gen(out)
        except Exception as e:  # noqa: BLE001
            gen_err = repr(e)
    rec = {
        "binary": str(binary),
        "binary_sha256": sha256_file(binary),
        "dump_env": "STRATA_KV_DUMP_DIR" if dump_dir is not None else None,
        "dump_dir": wsl_path(dump_dir) if dump_dir is not None else None,
        "cmd": cmd,
        "exit": rc,
        "elapsed_s": round(elapsed, 2),
        "tokens": tokens,
        "tokens_count": len(tokens),
        "banner": banner_lines(err),
        "stdout_tail": out.splitlines()[-5:],
        "stderr_tail": err.splitlines()[-15:],
        "gen_error": gen_err,
        "log": str(log_path),
    }
    return rec


def main() -> None:
    """主流程：分词 → 改前/改后默认路径 + 探针 dump → 比较写 JSON。"""
    REPORTS.mkdir(parents=True, exist_ok=True)
    from transformers import AutoTokenizer  # noqa: PLC0415

    tok = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    ids = tok.encode(PROMPT, add_special_tokens=False)
    log(f"prompt={PROMPT!r} -> {len(ids)} tokens: {ids[:12]}...")
    smi_before = smi()
    residual_before = residual_pgrep()
    log(f"smi_before={smi_before} residual={residual_before!r}")

    kv_before = sorted(p.relative_to(KV_DUMP_ROOT).as_posix() for p in KV_DUMP_ROOT.rglob("*")) if KV_DUMP_ROOT.exists() else []
    pre = run_one("pre", PRE_BIN, ids, None)
    post = run_one("post", POST_BIN, ids, None)
    kv_after_default = sorted(p.relative_to(KV_DUMP_ROOT).as_posix() for p in KV_DUMP_ROOT.rglob("*")) if KV_DUMP_ROOT.exists() else []

    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    post_dump = run_one("post_probe_dump", POST_BIN, ids, PROBE_DIR)
    probe_files = sorted(p.name for p in PROBE_DIR.iterdir() if p.is_file())
    probe_meta = None
    if (PROBE_DIR / "engine_meta.json").is_file():
        probe_meta = json.loads((PROBE_DIR / "engine_meta.json").read_text(encoding="utf-8"))
    probe_sizes = {p.name: p.stat().st_size for p in PROBE_DIR.iterdir() if p.is_file()}
    smi_after = smi()
    residual_after = residual_pgrep()
    log(f"smi_after={smi_after} residual={residual_after!r}")

    tokens_equal = pre["tokens"] == post["tokens"] and len(pre["tokens"]) > 0
    banner_equal = pre["banner"]["kv_normalized"] is not None and pre["banner"] == post["banner"]
    default_no_dump = kv_before == kv_after_default and post["dump_env"] is None
    probe_ok = (
        post_dump["exit"] == 0
        and probe_meta is not None
        and probe_meta.get("tokens") == len(ids)
        and sorted(probe_meta.get("layers", [])) == [3, 15, 27, 39]
        and all(f in probe_files for f in ("engine_meta.json",))
        and all(f"q_layer{l}.bin" in probe_files and f"k_layer{l}.bin" in probe_files and f"v_layer{l}.bin" in probe_files
                for l in (3, 15, 27, 39))
    )
    comparison = {
        "tokens_equal": tokens_equal,
        "tokens_pre_len": len(pre["tokens"]),
        "tokens_post_len": len(post["tokens"]),
        "banner_kv_equal": banner_equal,
        "banner_pre": pre["banner"],
        "banner_post": post["banner"],
        "default_path_no_dump_files": default_no_dump,
        "default_dump_dir_entries_before": kv_before,
        "default_dump_dir_entries_after": kv_after_default,
        "probe_dump_files_created": probe_ok,
        "probe_dump_meta": probe_meta,
        "probe_files": probe_files,
        "probe_file_sizes": probe_sizes,
        "smi_before": smi_before,
        "smi_after": smi_after,
        "wsl_residual_before": residual_before,
        "wsl_residual_after": residual_after,
        "all_pass": bool(tokens_equal and banner_equal and default_no_dump and probe_ok and residual_after == ""),
    }
    doc = {
        "schema": "seal4.ac2_dump_regression/1",
        "task": "T1 opt-in KV dump（STRATA_KV_DUMP_DIR）AC-2 默认路径回归",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "prompt": PROMPT,
        "prompt_tokens": ids,
        "n_gen": N_GEN,
        "temperature": 0,
        "seed": 0,
        "kv": "fp16",
        "pre": pre,
        "post": post,
        "post_probe_dump": post_dump,
        "comparison": comparison,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"comparison: {json.dumps({k: v for k, v in comparison.items() if not isinstance(v, (dict, list))}, ensure_ascii=False)}")
    log(f"写入 {OUT}")
    if not comparison["all_pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
