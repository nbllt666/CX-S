#!/usr/bin/env python3
"""T9a AC-5 辅助探针：同一份输入（STEER + GENI，不带任何 GBIND）喂给两个二进制，逐行比对 stdout。

用法：`T9A_ENGINE=<bin> python3 build/motivation_v2/t9a_baseline_probe.py <out.txt> [--gbind]`

- 不加 `--gbind`：GBIND 的运行闸门关闭（`STRATA_GBIND=ON` 的产物也必须与基线逐字节一致）；
- 输出行里任何 `INFO prefill_done` / `BIND_*` / `INFO decode_start` 都说明闸门关不住。
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path("/mnt/c/CX-S")
OUT = REPO / "data/reports/motivation_v2"
ENGINE = Path(os.environ.get("T9A_ENGINE", str(REPO / "build/engine/strata-q36")))
MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
STEER_VEC = REPO / "data/generated/calib_qwen36/steer_vectors.json"
STEER_LINE = REPO / "data/generated/calib_qwen36/steer_line_layer31_valence_pos.txt"
SVE = OUT / "probe_shapes_a.sve"
PROMPT = OUT / "image_prompt.json"
GATE_LINES = ("INFO prefill_done", "INFO decode_start", "INFO bind_window", "BIND_OK", "BIND_ERR", "INFO gbind")


def main() -> int:
    out_path = Path(sys.argv[1])
    with_gbind = "--gbind" in sys.argv[2:]
    cmd = [str(ENGINE), "--native", MODEL, "--gpu", "1", "--chunk", "2048", "--max-context", "2048",
           "--kv", "int8", "--mtp", "0", "--expert-vram", "8", "--fixed-experts", "--vision", "--serve",
           "--steer-vectors", str(STEER_VEC)]
    if with_gbind:
        cmd += ["--gbind", "--gbind-window", "100"]
    env = dict(os.environ)
    env["CUDA_VISIBLE_DEVICES"] = "1"
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            text=True, bufsize=1, env=env, cwd=str(REPO))
    q: queue.Queue = queue.Queue()

    def reader() -> None:
        for line in iter(proc.stdout.readline, ""):
            q.put(line.rstrip("\r\n"))
        proc.stdout.close()

    threading.Thread(target=reader, daemon=True).start()

    def wait_for(pred, timeout: float) -> list[str]:
        deadline = time.monotonic() + timeout
        got: list[str] = []
        while time.monotonic() < deadline:
            try:
                line = q.get(timeout=0.5)
            except queue.Empty:
                if proc.poll() is not None:
                    break
                continue
            got.append(line)
            if pred(line):
                return got
        raise TimeoutError(f"timeout; last={got[-1] if got else None}")

    base = json.loads(STEER_LINE.read_text(encoding="utf-8").strip()[len("STEER "):])
    base["enabled"] = True
    payload = {**base, "request_id": 4001}
    ids = list(json.loads(PROMPT.read_text(encoding="utf-8"))["ids"])

    lines: list[str] = []

    def run_round(rid: int, with_request_id: bool) -> None:
        body = {**base, "request_id": rid}
        proc.stdin.write("STEER " + json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n")
        proc.stdin.flush()
        lines.extend(wait_for(lambda l: l.startswith(("STEER_OK", "STEER_ERR")), 120))
        rid_word = f"request_id={rid} " if with_request_id else ""
        proc.stdin.write(f"GENI 8 {rid_word}img_keys=a1b2c3d4e5f60718 {SVE} "
                         + ",".join(str(t) for t in ids) + "\n")
        proc.stdin.flush()
        lines.extend(wait_for(lambda l: l.startswith(("DONE", "ERR")), 300))

    try:
        lines.extend(wait_for(lambda l: l.startswith("READY"), 600))
        run_round(4001, with_request_id=True)    # 新 key：旧引擎静默忽略，新引擎关闸门时也不认
        run_round(4002, with_request_id=False)
        proc.stdin.write("QUIT\n")
        proc.stdin.flush()
    finally:
        try:
            proc.wait(timeout=30)
        except Exception:  # noqa: BLE001
            proc.kill()
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    leaks = [line for line in lines if line.startswith(GATE_LINES)]
    print(json.dumps({"engine": str(ENGINE), "with_gbind": with_gbind, "out": str(out_path),
                      "lines": len(lines), "gate_lines": leaks[:4], "gate_line_count": len(leaks)},
                     ensure_ascii=False))
    return 0 if not leaks or with_gbind else 1


if __name__ == "__main__":
    sys.exit(main())
