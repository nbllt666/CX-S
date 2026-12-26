"""T9 NFR-1 显存增量探针（只读测量，不改任何既有产物）。

对同一 strata-q36 引擎、同一模型档，分别以三种方向表配置启动，等待 READY 后用
`nvidia-smi -i 1` 采样 GPU1 显存占用，比较：
  A) 不给 --steer-vectors（基线，无 steer 表）
  B) 给旧 16 槽表 data/generated/calib_qwen36/steer_vectors.json（legacy 兼容）
  C) 给 256 槽表 data/generated/emotion171/steer_vectors_loadable.json（本 NFR 对象）

只打印 JSON 到 stdout；不落盘额外文件。
"""

from __future__ import annotations

import json
import queue
import statistics
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WSL_DISTRO = "Ubuntu-24.04"
WSL_MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
GPU = "1"
TABLE_256 = ROOT / "data" / "generated" / "emotion171" / "steer_vectors_loadable.json"
TABLE_16 = ROOT / "data" / "generated" / "calib_qwen36" / "steer_vectors.json"


def wsl_path(p: Path) -> str:
    """Windows 路径 → WSL /mnt 路径。"""
    full = str(p.resolve())
    return f"/mnt/{full[0].lower()}{full[2:].replace(chr(92), '/')}"


def decode_raw(raw: bytes) -> str:
    """wsl.exe 管道可能是 UTF-16LE。"""
    if raw.count(b"\x00") > max(4, len(raw) // 4):
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def smi_used() -> int | None:
    """读取 GPU1 当前已用显存（MiB）。"""
    out = subprocess.run(
        ["nvidia-smi", "-i", GPU, "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=30,
    )
    if out.returncode != 0:
        return None
    try:
        return int(out.stdout.strip().splitlines()[0])
    except Exception:
        return None


def run_one(label: str, table: Path | None) -> dict:
    """启动一次引擎，READY 后采样，STOP 后回收。"""
    argv = (
        f"cd {wsl_path(ROOT)} && CUDA_VISIBLE_DEVICES={GPU} exec ./build/engine/strata-q36 "
        f"--native {WSL_MODEL}"
        + (f" --steer-vectors {wsl_path(table)}" if table is not None else "")
        + " --max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --serve"
    )
    before = smi_used()
    proc = subprocess.Popen(
        ["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", argv],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    lines: queue.Queue = queue.Queue()
    errs: list[str] = []
    outs: list[str] = []

    def pump(pipe, kind):
        for raw in pipe:
            line = decode_raw(raw).replace("\x00", "").rstrip("\r\n")
            (outs if kind == "out" else errs).append(line)
            lines.put((kind, line))

    threading.Thread(target=pump, args=(proc.stdout, "out"), daemon=True).start()
    threading.Thread(target=pump, args=(proc.stderr, "err"), daemon=True).start()
    ready = None
    t0 = time.time()
    try:
        while time.time() - t0 < 300:
            try:
                kind, line = lines.get(timeout=2.0)
            except queue.Empty:
                if proc.poll() is not None and lines.empty():
                    break
                continue
            if line.startswith("READY "):
                ready = line
                break
        time.sleep(2.0)
        samples = []
        if ready is not None:
            for _ in range(6):
                v = smi_used()
                if v is not None:
                    samples.append(v)
                time.sleep(0.5)
        if proc.stdin is not None:
            try:
                proc.stdin.write(b"STOP\n")
                proc.stdin.flush()
                proc.stdin.close()
            except OSError:
                pass
        try:
            proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            proc.kill()
        time.sleep(1.5)
        after = smi_used()
    finally:
        if proc.poll() is None:
            proc.kill()
    return {
        "label": label,
        "table": str(table) if table is not None else None,
        "argv": argv,
        "smi_before_mib": before,
        "ready": ready,
        "ready_elapsed_s": round(time.time() - t0, 1),
        "smi_ready_samples_mib": samples,
        "smi_ready_median_mib": (statistics.median(samples) if samples else None),
        "smi_after_mib": after,
        "steer_lines": [l for l in errs if "steer tables" in l or "steer-vectors" in l or l.startswith("ERR ")],
        "vram_free_lines": [l for l in errs if "VRAM free" in l or "tensors" in l or "experts" in l],
        "stderr_tail": errs[-12:],
        "exit": proc.returncode,
    }


def main() -> None:
    """顺序测量 A/B/C 三配置。"""
    results = []
    for label, table in (("A_no_steer", None), ("B_legacy16", TABLE_16), ("C_emotion256", TABLE_256)):
        r = run_one(label, table)
        results.append(r)
        print(json.dumps({"progress": label, "median_mib": r["smi_ready_median_mib"]}, ensure_ascii=False), flush=True)
    summary = {
        "gpu": GPU,
        "runs": results,
        "delta_no_steer_to_256_mib": (
            results[2]["smi_ready_median_mib"] - results[0]["smi_ready_median_mib"]
            if results[0]["smi_ready_median_mib"] is not None and results[2]["smi_ready_median_mib"] is not None else None
        ),
        "delta_legacy16_to_256_mib": (
            results[2]["smi_ready_median_mib"] - results[1]["smi_ready_median_mib"]
            if results[1]["smi_ready_median_mib"] is not None and results[2]["smi_ready_median_mib"] is not None else None
        ),
    }
    print("RESULT_JSON " + json.dumps(summary, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
