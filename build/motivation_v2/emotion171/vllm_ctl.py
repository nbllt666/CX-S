#!/usr/bin/env python3
"""vLLM W4A16 服务启停助手（WSL /opt/vv，Qwen3.6-35B-A3B-W4A16）。

用法（主机 Python）：
  python vllm_ctl.py start --mode single     # TP2 单实例（推荐，端口 8001）
  python vllm_ctl.py start --mode dual       # 双卡各一个 TP1 实例（端口 8001/8002，+cpu-offload）
  python vllm_ctl.py status
  python vllm_ctl.py stop
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REPORT_DIR = ROOT / "data" / "reports" / "motivation_v2"
MODEL_WSL = "/mnt/c/CX-S/data/models/Qwen3.6-35B-A3B-W4A16"
VLLM = "/opt/vv/bin/vllm"


def wsl_cmd(cmd: str, timeout: int = 60) -> str:
    p = subprocess.run(
        ["wsl.exe", "-d", "Ubuntu-24.04", "-u", "root", "--", "bash", "-lc", cmd],
        capture_output=True, timeout=timeout,
    )
    raw = p.stdout or b""
    if b"\x00" in raw[:200]:
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def launch(tag: str, gpus: str, port: int, tp: int, offload: float, extra: str = "") -> None:
    log_path = wsl_path(REPORT_DIR / f"vllm_w4a16_{port}.log")
    pid_path = wsl_path(REPORT_DIR / f"vllm_w4a16_{port}.pid")
    cmd = (
        f"rm -f {log_path} {pid_path}; "
        f"cd /mnt/c/CX-S && nohup env VLLM_USE_FLASHINFER_SAMPLER=0 CUDA_VISIBLE_DEVICES={gpus} "
        f"{VLLM} serve {MODEL_WSL} --served-model-name {tag} --host 127.0.0.1 --port {port} "
        f"--tensor-parallel-size {tp} --max-model-len 2048 --gpu-memory-utilization 0.90 "
        f"--cpu-offload-gb {offload} --enforce-eager --trust-remote-code --language-model-only "
        f"--max-num-seqs 256 --max-num-batched-tokens 8192 {extra} "
        f"> {log_path} 2>&1 & echo $! > {pid_path}; sleep 1; cat {pid_path}"
    )
    print(tag, "launch:", wsl_cmd(cmd).strip())


def wsl_path(p: Path) -> str:
    s = str(p.resolve())
    return f"/mnt/{s[0].lower()}{s[2:].replace(chr(92), '/')}"


def status() -> None:
    print(wsl_cmd("ps -eo pid,etime,cmd | grep '[v]llm serve' | head -10").strip() or "no vllm process")
    for port in (8001, 8002):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=3) as r:
                print(port, r.status, r.read(300).decode("utf-8", "replace"))
        except Exception as exc:  # noqa: BLE001
            print(port, "not ready:", type(exc).__name__, str(exc)[:100])
    for port in (8001, 8002):
        lp = REPORT_DIR / f"vllm_w4a16_{port}.log"
        if lp.exists():
            lines = lp.read_text(encoding="utf-8", errors="replace").splitlines()
            print(f"--- log {port} tail ---")
            print("\n".join(lines[-12:]))


def stop() -> None:
    print(wsl_cmd("pkill -f 'vllm serve' || true; pkill -f 'VLLM' || true; sleep 2; ps -eo pid,cmd | grep '[v]llm' | head -5").strip() or "stopped")


def main() -> None:
    ap = argparse.ArgumentParser(description="vLLM W4A16 服务控制")
    ap.add_argument("action", choices=["start", "status", "stop"])
    ap.add_argument("--mode", choices=["single", "dual"], default="single")
    ap.add_argument("--offload", type=float, default=0.0)
    args = ap.parse_args()
    if args.action == "start":
        if args.mode == "single":
            launch("qwen36-w4a16", "0,1", 8001, 2, args.offload)
        else:
            launch("qwen36-w4a16-a", "0", 8001, 1, args.offload or 3.0)
            launch("qwen36-w4a16-b", "1", 8002, 1, args.offload or 3.0)
    elif args.action == "status":
        status()
    else:
        stop()


if __name__ == "__main__":
    main()
