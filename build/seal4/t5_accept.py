#!/usr/bin/env python3
"""T5 seal4 真机对照验收：同模型 / 同 prompt 集 / greedy，顺序运行 fp16 / seal4_lossless / seal4_q4 / fp4。

- 仅使用 GPU1（CUDA_VISIBLE_DEVICES=1，WSL Ubuntu-24.04）；单次只跑一个引擎实例。
- prompt 集 = build/seal4/prompts_golden_v1.json（6 条，含 337/355 长 prompt 以触发 seal4_q4 sealed block）。
- 每条 prompt 64 generated tokens（--tokens 路径，engine 为 greedy argmax；temperature/seed 语义不适用，见报告）。
- 原始输出写 data/reports/seal4/accept_<kv>.log（新文件，不触碰 T4 smoke_*.log / T1 dump/metrics）。
- 汇总写 data/reports/seal4/accept_summary.json（逐 prompt tokens / 耗时 / banner / 与 fp16 分叉对比）。
- 吞吐/耗时仅诊断，不作闸门。
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "data" / "reports" / "seal4"
PROMPTS = ROOT / "build" / "seal4" / "prompts_golden_v1.json"
TOKENIZER_DIR = ROOT / "data" / "models" / "tokenizer_qwen36"
MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
ENGINE_REL = "build/engine/strata-q36"
WSL_DISTRO = "Ubuntu-24.04"
MODES = ["fp16", "seal4_lossless", "seal4_q4", "fp4"]
N_GEN = 64


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def decode_raw(raw: bytes) -> str:
    if raw.count(b"\x00") > max(4, len(raw) // 4):
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def wsl(cmd: str, timeout: float = 900.0) -> tuple[int, str, str, float]:
    t0 = time.time()
    p = subprocess.run(
        ["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", cmd],
        capture_output=True, timeout=timeout,
    )
    return p.returncode, decode_raw(p.stdout), decode_raw(p.stderr), time.time() - t0


def gpu_state() -> dict:
    _, out, _, _ = wsl("nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader")
    _, pg, _, _ = wsl("pgrep -a strata-q36 || true")
    rows = {}
    for line in out.strip().splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) >= 3:
            rows[parts[0]] = {"used_mib": parts[1], "total_mib": parts[2]}
    return {"gpus": rows, "residual": pg.strip()}


def parse_run(out: str) -> dict:
    lines = out.splitlines()
    banner_kv = None
    for ln in lines:
        if "K / V cache --kv" in ln and "KiB per token" in ln:
            banner_kv = ln.strip()
    detail = [ln.strip() for ln in lines
              if ln.startswith("strata-q36: seal4_lossless:") or ln.startswith("strata-q36: seal4_q4:")
              or "--kv fp4" in ln or "q4_0" in ln and "strata-q36:" in ln]
    kib = None
    m = re.search(r"\(([\d.]+) KiB per token, per attention layer\)", banner_kv or "")
    if m:
        kib = float(m.group(1))
    cap = None
    m = re.search(r"context (\d+) cells", banner_kv or "")
    if m:
        cap = int(m.group(1))
    detail_cap = None
    for d in detail:
        m2 = re.search(r"capacity (\d+) tokens", d)
        if m2:
            detail_cap = int(m2.group(1))
    gen = []
    for ln in lines:
        if ln.startswith("gen:"):
            gen = [int(x) for x in ln.split()[1:] if re.fullmatch(r"-?\d+", x)]
    timing = None
    for ln in lines:
        m = re.search(
            r"strata-q36: prompt (\d+) tokens in ([\d.]+) ms \(([\d.]+) tok/s\), "
            r"(\d+) generated in ([\d.]+) ms \(([\d.]+) tok/s\)", ln)
        if m:
            timing = {
                "prompt_tokens": int(m.group(1)),
                "prompt_ms": float(m.group(2)),
                "prompt_tok_s": float(m.group(3)),
                "generated_tokens_timed": int(m.group(4)),
                "gen_ms": float(m.group(5)),
                "gen_tok_s": float(m.group(6)),
            }
    model_load = None
    for ln in lines:
        if "tensors (layout checked)" in ln:
            model_load = ln.strip()
    warmup = None
    for ln in lines:
        if "warmed up in" in ln:
            warmup = ln.strip()
    bad = []
    pat = re.compile(r"\b(nan|inf|error|failed|aborted|exception|cudaError|illegal)\b", re.IGNORECASE)
    for ln in lines:
        if pat.search(ln):
            bad.append(ln.strip()[:300])
    return {
        "banner_kv": banner_kv,
        "detail": detail,
        "kib_per_token_layer": kib,
        "capacity_tokens": cap if cap is not None else detail_cap,
        "detail_capacity_tokens": detail_cap,
        "model_load": model_load,
        "warmup": warmup,
        "timing": timing,
        "gen_tokens": gen,
        "gen_count": len(gen),
        "suspicious_lines": bad,
    }


def main() -> None:
    from transformers import AutoTokenizer  # noqa: PLC0415

    tok = AutoTokenizer.from_pretrained(str(TOKENIZER_DIR))
    spec = json.loads(PROMPTS.read_text(encoding="utf-8"))
    prompts = []
    for p in spec["prompts"]:
        ids = tok.encode(p["text"], add_special_tokens=False)
        prompts.append({"run": p["run"], "id": p["id"], "lang": p["lang"], "text": p["text"], "ids": ids})
    log("token counts: " + ", ".join(f"{p['run']}={len(p['ids'])}" for p in prompts))

    engine_p = ROOT / ENGINE_REL
    engine_sha = sha256_file(engine_p)
    g0 = gpu_state()
    log(f"engine_sha={engine_sha} gpu_before={g0}")
    if g0["residual"]:
        log(f"[WARN] residual strata-q36 before start: {g0['residual']!r}")

    summary = {
        "schema": "seal4.accept_summary/1",
        "task": "T5 真机对照验收（同模型/同 prompt 集/greedy/GPU1 顺序执行）",
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "engine": {"path": ENGINE_REL, "sha256": engine_sha},
        "model": {"path": MODEL},
        "prompt_set": {"path": "build/seal4/prompts_golden_v1.json",
                       "sha256": sha256_file(PROMPTS), "tokenizer": "data/models/tokenizer_qwen36"},
        "protocol": {
            "engine_mode": "--tokens <ids> --n 64 (greedy argmax, engine has no temperature/seed on --tokens path)",
            "max_context": 2048, "prefill": 256, "mtp": 0, "kv_modes": MODES,
            "gpu": "CUDA_VISIBLE_DEVICES=1 (WSL Ubuntu-24.04, sequential single instance)",
            "note": "耗时/tok/s 仅诊断，不作验收闸门；生成 token 为 greedy 确定性输出",
        },
        "prompts": [{"run": p["run"], "id": p["id"], "lang": p["lang"], "tokens": len(p["ids"]),
                     "ids": p["ids"]} for p in prompts],
        "modes": {},
    }

    for kv in MODES:
        log_path = REPORTS / f"accept_{kv}.log"
        mode_entry = {"kv": kv, "log": str(log_path.relative_to(ROOT)).replace("\\", "/"), "runs": []}
        with log_path.open("w", encoding="utf-8") as lf:
            lf.write(f"=== T5 acceptance log: kv={kv} (GPU1, sequential, greedy 64 tokens/prompt) ===\n")
            lf.write(f"engine={ENGINE_REL} sha256={engine_sha}\n")
            lf.write(f"model={MODEL} prompt_set={PROMPTS.name} sha256={sha256_file(PROMPTS)}\n\n")
            for p in prompts:
                idstr = ",".join(str(i) for i in p["ids"])
                cmd_wsl = (
                    f"cd /mnt/c/CX-S && CUDA_VISIBLE_DEVICES=1 ./{ENGINE_REL} --native {MODEL} "
                    f"--tokens {idstr} --n {N_GEN} --max-context 2048 --prefill 256 --mtp 0 "
                    f"--kv {kv} --expert-vram 8 --fixed-experts 2>&1"
                )
                log(f"{kv} / {p['run']} ({len(p['ids'])} tokens) ...")
                t0 = time.time()
                try:
                    rc, out, err, elapsed = wsl(cmd_wsl, timeout=900.0)
                except subprocess.TimeoutExpired:
                    rc, out, err, elapsed = -9, "", "WSL timeout 900s", time.time() - t0
                run_entry = {
                    "run": p["run"], "prompt_tokens": len(p["ids"]), "exit": rc,
                    "wsl_elapsed_s": round(elapsed, 2),
                    "cmd_wsl": cmd_wsl,
                }
                parsed = parse_run(out)
                run_entry.update(parsed)
                run_entry["no_nan_or_crash"] = bool(
                    rc == 0 and parsed["gen_count"] == N_GEN
                    and all(0 <= t < 300000 for t in parsed["gen_tokens"])
                    and not parsed["suspicious_lines"])
                mode_entry["runs"].append(run_entry)
                lf.write(f"=== RUN {p['run']} prompt_tokens={len(p['ids'])} n={N_GEN} ===\n")
                lf.write(f"cmd: {cmd_wsl}\n")
                lf.write(f"exit={rc} wsl_elapsed_s={elapsed:.2f}\n")
                if err.strip():
                    lf.write(f"--- wsl stderr (interop) ---\n{err.strip()[:2000]}\n")
                lf.write("--- engine combined stdout/stderr ---\n")
                lf.write(out)
                lf.write(f"\n=== END {p['run']} exit={rc} gen_count={parsed['gen_count']} ===\n\n")
                lf.flush()
                tm = parsed["timing"] or {}
                log(f"  exit={rc} gen={parsed['gen_count']} elapsed={elapsed:.1f}s "
                    f"gen_tok/s={tm.get('gen_tok_s')} no_nan={run_entry['no_nan_or_crash']}")
                time.sleep(1.0)
        summary["modes"][kv] = mode_entry

    # 与 fp16 对比
    base = {r["run"]: r["gen_tokens"] for r in summary["modes"]["fp16"]["runs"]}
    for kv in MODES:
        for r in summary["modes"][kv]["runs"]:
            b = base.get(r["run"], [])
            g = r["gen_tokens"]
            n = min(len(b), len(g))
            prefix = 0
            for i in range(n):
                if b[i] == g[i]:
                    prefix += 1
                else:
                    break
            equal = sum(1 for i in range(n) if b[i] == g[i])
            r["vs_fp16"] = {
                "baseline_tokens": len(b), "compared": n,
                "identical": bool(b == g and len(b) == len(g)),
                "equal_positions": equal,
                "equal_rate": round(equal / n, 6) if n else None,
                "common_prefix": prefix,
                "first_divergence_index_0based": (prefix if prefix < n else None),
                "diverge_count_in_compared": n - equal,
            }

    summary["ended"] = time.strftime("%Y-%m-%d %H:%M:%S")
    summary["gpu_after"] = gpu_state()
    summary["timing_only_diagnostic"] = True
    out_p = REPORTS / "accept_summary.json"
    out_p.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"wrote {out_p} sha256={sha256_file(out_p)}")
    for kv in MODES:
        log(f"accept_{kv}.log sha256={sha256_file(REPORTS / f'accept_{kv}.log')}")
    log(f"gpu_after={summary['gpu_after']}")


if __name__ == "__main__":
    main()
