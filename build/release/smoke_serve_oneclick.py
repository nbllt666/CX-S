#!/usr/bin/env python3
"""T9 fresh-clone smoke: start strata-q36 --serve from the fresh clone, wait for READY,
send one greedy GEN (16 tokens), collect T lines + DONE, send STOP.

Run in WSL: python3 build/release/smoke_serve_oneclick.py <clone-dir> [modes...]
Modes: fp16 (default), seal4_q4 (bundled codebook via default lookup path), seal4_lossless.
GPU1 only (CUDA_VISIBLE_DEVICES=1). Local model, no download.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

CLONE = Path(sys.argv[1] if len(sys.argv) > 1 else "/root/release/strata-oneclick-test")
MODES = sys.argv[2:] or ["fp16", "seal4_q4", "seal4_lossless"]
BIN = CLONE / "build/engine/build-q36/strata-q36"
MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
IDS = "139054,110827,99172,95933,104202,110159,1710"
OUT = Path("/mnt/c/CX-S/data/reports/release/oneclick_smoke")


def run_mode(kv: str) -> dict:
    log_path = OUT / f"oneclick_smoke_{kv}.log"
    cmd = [
        str(BIN), "--native", MODEL, "--serve", "--max-context", "2048", "--prefill", "256", "--mtp", "0",
        "--kv", kv, "--expert-vram", "8", "--fixed-experts",
    ]
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="1")
    t0 = time.time()
    p = subprocess.Popen(cmd, cwd=str(CLONE), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, bufsize=1, env=env)
    lines, tokens, banner = [], [], []
    ready, done, rc = False, None, None
    try:
        while time.time() - t0 < 420:
            line = p.stdout.readline()
            if not line:
                break
            line = line.rstrip("\n")
            lines.append(line)
            if "K / V cache --kv" in line or line.startswith("seal4_") or line.startswith("strata-q36: seal4"):
                banner.append(line)
            if line.startswith("READY"):
                ready = True
                break
        if ready:
            p.stdin.write(f"GEN 16 temperature=0 seed=0 {IDS}\n")
            p.stdin.flush()
            while time.time() - t0 < 420:
                line = p.stdout.readline()
                if not line:
                    break
                line = line.rstrip("\n")
                lines.append(line)
                if line.startswith("T "):
                    tokens.append(int(line.split()[1]))
                if line.startswith("DONE"):
                    done = line
                    break
            p.stdin.write("STOP\n")
            p.stdin.flush()
        try:
            p.stdin.close()
        except Exception:
            pass
        try:
            rc = p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            rc = -9
    finally:
        if p.poll() is None:
            p.kill()
    stderr = p.stderr.read() if p.stderr else ""
    elapsed = time.time() - t0
    log_path.write_text(
        f"$ cd {CLONE} && CUDA_VISIBLE_DEVICES=1 {' '.join(cmd)}\n\n=== stdout ===\n" + "\n".join(lines) +
        f"\n\n=== stderr ===\n{stderr}\n", encoding="utf-8")
    return {
        "kv": kv, "cmd": cmd, "exit": rc, "elapsed_s": round(elapsed, 2), "ready": ready,
        "banner": banner, "tokens": tokens, "tokens_count": len(tokens), "done": done,
        "tokens_in_range": all(0 <= t < 250000 for t in tokens) and len(tokens) > 0,
        "log": str(log_path), "stderr_tail": stderr[-500:],
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    out = []
    for kv in MODES:
        print(f"[{time.strftime('%H:%M:%S')}] [INFO] fresh-clone serve smoke {kv}", flush=True)
        r = run_mode(kv)
        print(f"[{time.strftime('%H:%M:%S')}] [INFO] {kv}: ready={r['ready']} tokens={r['tokens_count']} "
              f"exit={r['exit']} elapsed={r['elapsed_s']}s", flush=True)
        print("  banner:", r["banner"], flush=True)
        out.append(r)
    (OUT / "oneclick_smoke_summary.json").write_text(
        json.dumps({"clone": str(CLONE), "bin": str(BIN), "results": out}, indent=2, ensure_ascii=False),
        encoding="utf-8")


if __name__ == "__main__":
    main()
