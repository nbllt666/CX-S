#!/usr/bin/env python3
"""T1 真实 KV 金标准采集：逐条 prompt 运行 q36 opt-in KV dump（STRATA_KV_DUMP_DIR）。

流程（每条 prompt）：
  1) 用 data/models/tokenizer_qwen36 分词（add_special_tokens=False）；
  2) WSL 运行 `STRATA_KV_DUMP_DIR=<run_dir> CUDA_VISIBLE_DEVICES=1 build/engine/strata-q36
     --native /opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf --tokens <ids> --n 1 --max-context 2048
     --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --fixed-experts`；
  3) 校验 engine_meta.json（tokens/chunks/layers/shape）与文件大小，重算文件 sha256；
  4) 写 <run>/manifest.json（模型路径/sha256、prompt、层、shape、dtype、文件 sha256、命令、引擎 sha256）。

输出：data/generated/seal4/kv_dump/<run>/manifest.json 与 data/generated/seal4/kv_dump/index.json，
原始日志 data/reports/seal4/kv_dump_<run>.log。
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "build" / "seal4" / "prompts_golden_v1.json"
DUMP_ROOT = ROOT / "data" / "generated" / "seal4" / "kv_dump"
GOLDEN_DIR = ROOT / "data" / "generated" / "seal4" / "golden"
REPORTS = ROOT / "data" / "reports" / "seal4"
MODEL_SHA_FILE = ROOT / "data" / "generated" / "seal4" / "model_sha256.txt"
MODEL_PATH = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
WSL_MODEL = MODEL_PATH
WSL_DISTRO = "Ubuntu-24.04"
GPU = "1"
ENGINE_REL = "build/engine/strata-q36"
EXPECTED_LAYERS = [3, 15, 27, 39]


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
    """wsl.exe 输出可能混有 UTF-16LE 文本。"""
    if raw.count(b"\x00") > max(4, len(raw) // 4):
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def wsl(cmd: str, timeout: float = 1800.0) -> tuple[int, str, str]:
    """在 WSL 中执行 bash 命令。"""
    p = subprocess.run(
        ["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", cmd],
        capture_output=True, timeout=timeout,
    )
    return p.returncode, decode_raw(p.stdout), decode_raw(p.stderr)


def wsl_path(p: Path) -> str:
    """Windows 路径 -> WSL /mnt 路径。"""
    s = str(p.resolve())
    return f"/mnt/{s[0].lower()}{s[2:].replace(chr(92), '/')}"


def smi_gpu1() -> int | None:
    """GPU1 已用显存 MiB。"""
    rc, out, _ = wsl(f"nvidia-smi -i {GPU} --query-gpu=memory.used --format=csv,noheader,nounits", timeout=30)
    if rc != 0:
        return None
    try:
        return int(out.strip().splitlines()[0])
    except Exception:  # noqa: BLE001
        return None


def residual_pgrep() -> str:
    """WSL 残留 strata-q36 进程（应为空）。"""
    _, out, _ = wsl("pgrep -a strata-q36 || true", timeout=30)
    return out.strip()


def model_sha() -> str | None:
    """读取 WSL 预计算的模型 sha256（data/generated/seal4/model_sha256.txt）。"""
    if not MODEL_SHA_FILE.is_file():
        return None
    line = MODEL_SHA_FILE.read_text(encoding="utf-8").strip().splitlines()[0]
    parts = line.split()
    return parts[0] if parts and len(parts[0]) == 64 else None


def main() -> None:
    """采集全部 prompt。"""
    REPORTS.mkdir(parents=True, exist_ok=True)
    DUMP_ROOT.mkdir(parents=True, exist_ok=True)
    from transformers import AutoTokenizer  # noqa: PLC0415

    tok = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    spec = json.loads(PROMPTS.read_text(encoding="utf-8"))
    engine_bin = ROOT / ENGINE_REL
    engine_sha = sha256_file(engine_bin)
    msha = model_sha()
    log(f"engine_sha={engine_sha} model_sha={msha}")
    smi_before = smi_gpu1()
    residual_before = residual_pgrep()
    log(f"smi_before(gpu1)={smi_before} MiB residual={residual_before!r}")

    entries = []
    failures = []
    for p in spec["prompts"]:
        run = p["run"]
        ids = tok.encode(p["text"], add_special_tokens=False)
        if len(ids) < int(p.get("min_tokens", 128)):
            failures.append({"run": run, "error": f"tokens {len(ids)} < min_tokens {p.get('min_tokens')}"})
            log(f"[ERROR] {run}: tokens {len(ids)} < min_tokens")
            continue
        run_dir = DUMP_ROOT / run
        run_dir.mkdir(parents=True, exist_ok=True)
        for old in run_dir.iterdir():
            if old.is_file():
                old.unlink()   # 本次 run 目录内旧产物（仅本任务新建的转储）
        idstr = ",".join(str(i) for i in ids)
        cmd = (
            f"cd /mnt/c/CX-S && STRATA_KV_DUMP_DIR={wsl_path(run_dir)} CUDA_VISIBLE_DEVICES={GPU} "
            f"exec ./{ENGINE_REL} --native {WSL_MODEL} --tokens {idstr} --n 1 --max-context 2048 "
            f"--prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --fixed-experts"
        )
        log(f"{run}: {len(ids)} tokens -> running engine ...")
        t0 = time.time()
        try:
            rc, out, err = wsl(cmd, timeout=1800.0)
        except subprocess.TimeoutExpired:
            failures.append({"run": run, "error": "timeout 1800s"})
            log(f"[ERROR] {run}: timeout")
            continue
        elapsed = time.time() - t0
        logp = REPORTS / f"kv_dump_{run}.log"
        logp.write_text(f"$ {cmd}\n\n=== stdout ===\n{out}\n=== stderr ===\n{err}\n", encoding="utf-8")
        if rc != 0:
            failures.append({"run": run, "exit": rc, "error": "engine exit != 0", "log": str(logp)})
            log(f"[ERROR] {run}: exit={rc} log={logp}")
            continue
        meta_p = run_dir / "engine_meta.json"
        if not meta_p.is_file():
            failures.append({"run": run, "error": "missing engine_meta.json", "log": str(logp)})
            log(f"[ERROR] {run}: missing engine_meta.json")
            continue
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        expect_chunks = (len(ids) + 255) // 256
        problems = []
        if meta.get("tokens") != len(ids):
            problems.append(f"meta.tokens {meta.get('tokens')} != {len(ids)}")
        if meta.get("chunks") != expect_chunks:
            problems.append(f"meta.chunks {meta.get('chunks')} != {expect_chunks}")
        if sorted(meta.get("layers", [])) != EXPECTED_LAYERS:
            problems.append(f"meta.layers {meta.get('layers')} != {EXPECTED_LAYERS}")
        g = meta.get("geometry", {})
        shapes = {
            "q": [len(ids), int(g.get("n_head", 0)), int(g.get("head_dim", 0))],
            "k": [len(ids), int(g.get("n_head_kv", 0)), int(g.get("head_dim", 0))],
            "v": [len(ids), int(g.get("n_head_kv", 0)), int(g.get("head_dim", 0))],
        }
        if meta.get("q_shape") != shapes["q"] or meta.get("kv_shape") != shapes["k"]:
            problems.append(f"meta shapes {meta.get('q_shape')}/{meta.get('kv_shape')} != {shapes}")
        files_rec = []
        for l in EXPECTED_LAYERS:
            frec = meta.get("files", {}).get(str(l), {})
            for part in ("q", "k", "v"):
                fn = f"{part}_layer{l}.bin"
                fp = run_dir / fn
                if not fp.is_file():
                    problems.append(f"missing {fn}")
                    continue
                sz = fp.stat().st_size
                want_key = f"{part}_bytes"
                if want_key in frec and frec[want_key] != sz:
                    problems.append(f"{fn} size {sz} != meta {frec[want_key]}")
                files_rec.append({
                    "name": fn,
                    "layer": l,
                    "part": part,
                    "bytes": sz,
                    "sha256": sha256_file(fp),
                    "shape": shapes[part],
                    "dtype": "float32" if part == "q" else meta.get("kv_dtype"),
                })
        if problems:
            failures.append({"run": run, "error": "; ".join(problems), "log": str(logp)})
            log(f"[ERROR] {run}: {problems}")
            continue
        manifest = {
            "schema": "seal4.kv_dump_manifest/1",
            "run": run,
            "prompt_id": p["id"],
            "lang": p["lang"],
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "prompt": {"text": p["text"], "token_count": len(ids), "tokens": ids,
                       "tokens_sha256": hashlib.sha256(idstr.encode()).hexdigest()},
            "tokenizer": "data/models/tokenizer_qwen36",
            "model": {"path": MODEL_PATH, "sha256": msha, "currency": "wsl"},
            "engine": {"binary": ENGINE_REL, "sha256": engine_sha, "kv": "fp16",
                       "flags": "--max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --fixed-experts"},
            "layers": EXPECTED_LAYERS,
            "geometry": g,
            "tokens": len(ids),
            "chunks": meta.get("chunks"),
            "shapes": shapes,
            "dtypes": {"q": "float32", "k": meta.get("kv_dtype"), "v": meta.get("kv_dtype")},
            "layouts": meta.get("layouts"),
            "kv_mode": meta.get("kv_mode"),
            "files": files_rec,
            "command": cmd,
            "exit": rc,
            "elapsed_s": round(elapsed, 2),
            "smi_gpu1_after_mib": smi_gpu1(),
            "wsl_residual": residual_pgrep(),
            "engine_log": str(logp),
            "notes": [
                "Q = k_attn_prep 输出的 fp32 query（RMS-norm + RoPE 后、转 fp16 之前）",
                "K/V = --kv fp16 连续池缓存原值（float16 原始位型，token-major [T][HKV][HD]）",
                "dump 只在 prompt chunk 的 forward 捕获（warming/verify/rows_mode/decode T=1 不录）",
            ],
        }
        (run_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        entries.append({
            "run": run, "prompt_id": p["id"], "lang": p["lang"], "token_count": len(ids),
            "chunks": meta.get("chunks"), "layers": EXPECTED_LAYERS,
            "shapes": shapes, "manifest": str(run_dir / "manifest.json"),
            "manifest_sha256": sha256_file(run_dir / "manifest.json"),
            "engine_meta_sha256": sha256_file(meta_p),
            "files": files_rec, "elapsed_s": round(elapsed, 2),
        })
        log(f"{run}: ok tokens={len(ids)} chunks={meta.get('chunks')} elapsed={elapsed:.1f}s files={len(files_rec)}")

    smi_after = smi_gpu1()
    residual_after = residual_pgrep()
    index = {
        "schema": "seal4.kv_dump_index/1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "prompt_set": "build/seal4/prompts_golden_v1.json",
        "prompt_set_sha256": sha256_file(PROMPTS),
        "engine": {"binary": ENGINE_REL, "sha256": engine_sha},
        "model": {"path": MODEL_PATH, "sha256": msha},
        "layers": EXPECTED_LAYERS,
        "layer_selection_rationale": "主 QSA 层 3,7,11,15,19,23,27,31,35,39 中取等间隔 4 层代表（最早/前中/后中/最后）",
        "runs": entries,
        "failures": failures,
        "smi_gpu1_before_mib": smi_before,
        "smi_gpu1_after_mib": smi_after,
        "wsl_residual_before": residual_before,
        "wsl_residual_after": residual_after,
        "all_pass": len(failures) == 0 and len(entries) == len(spec["prompts"]) and residual_after == "",
    }
    (DUMP_ROOT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"index: {len(entries)} runs, failures={len(failures)}, all_pass={index['all_pass']} -> {DUMP_ROOT / 'index.json'}")
    if not index["all_pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
