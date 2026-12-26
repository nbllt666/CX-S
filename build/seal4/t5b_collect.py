#!/usr/bin/env python3
"""T5b 注入轨迹块级自洽性实验：采集实际 STEER 轨迹的 KV dump。

做法：用实验构建（1b8cdc44 + STRATA_KV_DUMP_DECODE 钩子，本地不发布）运行
prompt p05（337 tokens）+ 300 个 forced decode tokens；分别跑 base（无 STEER）与
steer（--steer-vectors loadable 表 + --steer-json：layer 19 / jealous slot 71 / c=0.3）。
- prompt 走多 token prefill（引擎设计上不注入 → W1 状态）；
- decode 单步（process n=1）在绑定了单元时注入（steer_phase=true → W2 状态）；
- dump 覆盖层 3/15（注入层之前，对照）与 27/39（注入层之后），token-major。
默认帧 P=16/B=128/Δ=192 下，T_total=637 时 sealed blocks = [16,144), [144,272), [272,400)，
其中 block2 跨 prompt→decode 边界（272..336 未注入 + 337..399 已注入）= 天然 W1→W2 混合块。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "generated" / "seal4" / "t5b"
REPORTS = ROOT / "data" / "reports" / "seal4" / "t5b"
PROMPTS = ROOT / "build" / "seal4" / "prompts_golden_v1.json"
TABLE = ROOT / "data" / "generated" / "emotion171" / "steer_vectors_loadable.json"
CALIB = ROOT / "data" / "generated" / "calib_qwen36" / "calib.json"
WSL_DISTRO = "Ubuntu-24.04"
ENGINE = "build/engine/build-q36/strata-q36"
MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
GPU = "1"
FORCED_N = 300


def log(m: str) -> None:
    """时间戳日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {m}", flush=True)


def sha256_file(p: Path) -> str:
    """文件 sha256。"""
    h = hashlib.sha256()
    with p.open("rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def wsl_path(p: Path) -> str:
    """Windows 路径 → WSL /mnt 路径。"""
    s = str(p.resolve())
    return f"/mnt/{s[0].lower()}{s[2:].replace(chr(92), '/')}"


def decode_raw(raw: bytes) -> str:
    """wsl.exe 输出可能是 UTF-16LE。"""
    if raw.count(b"\x00") > max(4, len(raw) // 4):
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def wsl(cmd: str, timeout: int = 120) -> tuple[int, str, str]:
    """在 WSL 执行命令。"""
    p = subprocess.run(["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", cmd],
                       capture_output=True, timeout=timeout)
    return p.returncode, decode_raw(p.stdout), decode_raw(p.stderr)


def gpu_free_mib() -> int | None:
    """GPU1 空闲显存 MiB。"""
    rc, out, _ = wsl(f"nvidia-smi -i {GPU} --query-gpu=memory.used --format=csv,noheader,nounits", 30)
    if rc != 0:
        return None
    try:
        return 20480 - int(out.strip().splitlines()[0])
    except Exception:  # noqa: BLE001
        return None


def main() -> None:
    """准备输入并跑 base/steer 两次 dump。"""
    OUT.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    spec = json.loads(PROMPTS.read_text(encoding="utf-8"))
    by_run = {p["run"]: p for p in spec["prompts"]}
    p05 = by_run["p05_zh_river_long"]
    p06 = by_run["p06_en_recipe_long"]
    prompt_ids = tok.encode(p05["text"], add_special_tokens=False)
    forced_all = tok.encode(p06["text"], add_special_tokens=False)
    forced_ids = forced_all[:FORCED_N]
    assert len(forced_ids) == FORCED_N, len(forced_ids)
    log(f"prompt tokens={len(prompt_ids)} forced={len(forced_ids)} total={len(prompt_ids)+len(forced_ids)}")

    # STEER 请求（与 t7 真机注入同构：layer 19 / jealous slot 71 / c=0.3；g=1）
    sys.path.insert(0, str(ROOT / "build" / "motivation_v2" / "emotion171"))
    import t7_inject as T7  # noqa: PLC0415

    calib_all = json.loads(CALIB.read_text(encoding="utf-8"))
    cal19 = calib_all["layers"]["19"]
    unit = T7.build_unit(cal19, 71, 0.3)
    line = T7.steer_line(9101, [unit])
    req_path = OUT / "steer_req_jealous_c03.txt"
    req_path.write_text(line + "\n", encoding="utf-8")
    log(f"steer req: layer={unit['layer']} slot={unit['dir_slot']} alpha_abs={unit['alpha_abs']:.6f} "
        f"g={unit['g']} p_bar={unit['p_bar']:.6f} req_sha={sha256_file(req_path)[:16]}")

    engine_sha = sha256_file(ROOT / ENGINE)
    if gpu_free_mib() is not None and (gpu_free_mib() or 0) < 14000:
        raise SystemExit(f"GPU{GPU} 空闲不足：{gpu_free_mib()} MiB")

    def run(tag: str, steer: bool) -> dict:
        """跑一次引擎，dump 写到 data/generated/seal4/t5b/<tag>/。"""
        ddir = OUT / tag
        if ddir.exists():
            shutil.rmtree(ddir)
        ddir.mkdir(parents=True)
        env = (f"STRATA_KV_DUMP_DIR={wsl_path(ddir)} STRATA_KV_DUMP_LAYERS=3,15,27,39 "
               f"STRATA_KV_DUMP_DECODE=1 CUDA_VISIBLE_DEVICES={GPU}")
        cmd = (f"cd {wsl_path(ROOT)} && {env} exec ./{ENGINE} --native {MODEL} "
               f"--tokens {','.join(map(str, prompt_ids))} --n {FORCED_N + 1} "
               f"--force {','.join(map(str, forced_ids))} --max-context 2048 --prefill 256 --mtp 0 "
               f"--kv fp16 --expert-vram 8 --fixed-experts")
        if steer:
            cmd += (f" --steer-vectors {wsl_path(TABLE)} --steer-json {wsl_path(req_path)}")
        t0 = time.time()
        p = subprocess.run(["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", cmd],
                           capture_output=True, timeout=1800)
        stdout = decode_raw(p.stdout)
        stderr = decode_raw(p.stderr)
        (REPORTS / f"run_{tag}.log").write_text(
            f"$ {cmd}\n--- rc={p.returncode} elapsed={time.time()-t0:.1f}s ---\n--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}\n",
            encoding="utf-8")
        meta = json.loads((ddir / "engine_meta.json").read_text(encoding="utf-8"))
        log(f"{tag}: rc={p.returncode} elapsed={time.time()-t0:.1f}s meta tokens={meta['tokens']} chunks={meta['chunks']}")
        return {"tag": tag, "steer": steer, "rc": p.returncode, "elapsed_s": round(time.time() - t0, 1),
                "meta": meta, "dump_dir": str(ddir), "command": cmd,
                "stdout_tail": stdout[-500:], "stderr_tail": stderr[-1500:]}

    # 先跑 base（无 STEER），再跑 steer
    r_base = run("base", False)
    r_steer = run("steer", True)
    manifest = {
        "schema": "cx-t5b-injection-kv-dump-v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "engine_rel": ENGINE,
        "engine_sha256": engine_sha,
        "experiment_patch": "data/reports/seal4/t5b/exp_decode_dump.patch",
        "model": MODEL,
        "model_sha256": (ROOT / "data" / "generated" / "seal4" / "model_sha256.txt").read_text(
            encoding="utf-8").strip().split()[0] if (ROOT / "data" / "generated" / "seal4" / "model_sha256.txt").exists() else None,
        "prompt_run": "p05_zh_river_long",
        "prompt_tokens": len(prompt_ids),
        "forced_source": "p06_en_recipe_long[:300]",
        "forced_tokens": len(forced_ids),
        "total_tokens_expected": len(prompt_ids) + len(forced_ids),
        "steer": {"layer": 19, "dir_slot": 71, "alpha_abs": unit["alpha_abs"], "c": 0.3,
                  "req_file": str(req_path.relative_to(ROOT)), "req_sha256": sha256_file(req_path)},
        "frame": {"P": 16, "W": 256, "B": 128, "delta": 192},
        "runs": {"base": r_base, "steer": r_steer},
        "gpu_free_mib_before": gpu_free_mib(),
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"manifest -> {OUT/'manifest.json'}")
    # 残留检查
    _, out, _ = wsl("pgrep -a strata-q36 || true", 30)
    if out.strip():
        log(f"[WARN] 残留进程：{out.strip()}")
    else:
        log("no residual strata-q36; GPU1 used=" + str(20480 - (gpu_free_mib() or 0)) + " MiB")


if __name__ == "__main__":
    main()
