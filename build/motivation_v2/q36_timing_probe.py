#!/usr/bin/env python3
"""T1 isolated q36 stdio timing probe; read-only with respect to model/source files."""
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

OUT = Path("/mnt/c/CX-S/data/reports/motivation_v2")
CMD = [
    "/mnt/c/Windows/System32/wsl.exe", "-d", "Ubuntu-24.04", "-u", "root", "--",
    "/mnt/c/CX-S/build/engine/strata-q36",
    "--native", "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf",
    "--gpu", "1", "--chunk", "512", "--max-context", "512", "--kv", "int8",
    "--mtp", "0", "--expert-vram", "8",
    "--steer-vectors", "/mnt/c/CX-S/data/generated/calib_qwen36/steer_vectors.json",
    "--serve",
]
# Running inside WSL: execute the Linux binary directly when this script itself is in WSL.
if sys.platform.startswith("linux"):
    CMD = CMD[6:]

events = []
q = queue.Queue()
start = time.monotonic()


def stamp(kind, line):
    rec = {"t_s": round(time.monotonic() - start, 6), "kind": kind, "line": line.rstrip("\r\n")}
    events.append(rec)
    print(json.dumps(rec, ensure_ascii=False), flush=True)


def reader(stream, kind):
    for line in iter(stream.readline, ""):
        stamp(kind, line)
        if kind == "stdout":
            q.put(line.rstrip("\r\n"))
    stream.close()


proc = subprocess.Popen(CMD, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True, bufsize=1)
threading.Thread(target=reader, args=(proc.stdout, "stdout"), daemon=True).start()
threading.Thread(target=reader, args=(proc.stderr, "stderr"), daemon=True).start()


def send(line):
    stamp("send", line[:400] + ("..." if len(line) > 400 else ""))
    proc.stdin.write(line + "\n")
    proc.stdin.flush()


def wait_prefix(prefix, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            line = q.get(timeout=min(1.0, deadline - time.monotonic()))
        except queue.Empty:
            if proc.poll() is not None:
                raise RuntimeError(f"engine exited {proc.returncode}")
            continue
        if line.startswith(prefix):
            return line
    raise TimeoutError(prefix)


result = {"cmd": CMD, "pid": proc.pid, "started_monotonic": start}
try:
    wait_prefix("READY", 300)
    result["ready_s"] = events[-1]["t_s"]
    steer = {"v": 1, "request_id": 9001, "enabled": False, "n_streams": 1,
             "hidden": 2048, "epsilon": [0.05, 0.07], "units": []}
    send("STEER " + json.dumps(steer, separators=(",", ":")))
    wait_prefix("STEER_OK", 30)
    ids = [248045, 846, 198, 14556, 248046, 198, 248045, 74455, 198]
    send("GEN 4 temperature=1.0 top_k=8 " + ",".join(map(str, ids)))
    # This is deliberately queued after GEN; it must not be presented as a t4 bind.
    time.sleep(0.05)
    late = dict(steer, request_id=9002)
    send("STEER " + json.dumps(late, separators=(",", ":")))
    wait_prefix("DONE", 180)
    time.sleep(0.5)
    tokens = [e for e in events if e["kind"] == "stdout" and e["line"].startswith("T ")]
    done = next(e for e in reversed(events) if e["kind"] == "stdout" and e["line"].startswith("DONE"))
    steer_ok = [e for e in events if e["kind"] == "stdout" and e["line"].startswith("STEER_OK")]
    result.update({
        "first_T_s": tokens[0]["t_s"] if tokens else None,
        "second_T_s": tokens[1]["t_s"] if len(tokens) > 1 else None,
        "first_to_second_T_ms": round((tokens[1]["t_s"] - tokens[0]["t_s"]) * 1000, 3) if len(tokens) > 1 else None,
        "done_s": done["t_s"],
        "steer_ok_times": [e["t_s"] for e in steer_ok],
        "post_gen_steer_ok_after_done": bool(steer_ok and steer_ok[-1]["t_s"] >= done["t_s"]),
        "tokens": [e["line"] for e in tokens],
        "classification": "command-measured line order; sample occurs before first T in source, second T requires one decode forward",
    })
finally:
    try:
        send("QUIT")
        proc.wait(timeout=10)
    except Exception:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    result["exit_code"] = proc.returncode
    result["events"] = events
    (OUT / "q36_timing_events.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RESULT " + json.dumps({k: v for k, v in result.items() if k != "events"}, ensure_ascii=False), flush=True)
