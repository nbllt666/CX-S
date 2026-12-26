#!/usr/bin/env python3
"""发布回归：验证 T5b 提交 d91aaae62 构建的 strata-q36（sha bec8b9ed…）。

检查：1) AC-2 fp16 64 tokens 与 T4 基线（post_tokens）逐 token 一致；
2) seal4_q4 / seal4_lossless 8-token 冒烟正常；3) STRATA_KV_DUMP_DECODE=1 冒烟 tokens=3。
输出：data/reports/seal4/t5b_publish_regression.json
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "build" / "engine" / "strata-q36"
MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
WSL = "Ubuntu-24.04"


def sha(p: Path) -> str:
    """sha256。"""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def dec(raw: bytes) -> str:
    """wsl 输出解码。"""
    return raw.decode("utf-16-le", "replace") if raw.count(b"\x00") > max(4, len(raw) // 4) else raw.decode("utf-8", "replace")


def wsl(cmd: str, timeout: int = 900) -> subprocess.CompletedProcess:
    """WSL 执行。"""
    return subprocess.run(["wsl.exe", "-d", WSL, "-u", "root", "--", "bash", "-lc", cmd],
                          capture_output=True, timeout=timeout)


def parse_gen(out: str) -> list[int]:
    """从 stdout 解析 gen: 行。"""
    for line in out.splitlines():
        if line.startswith("gen:"):
            return [int(x) for x in line[4:].strip().split() if x.strip()]
    return []


def run(tag: str, extra: str) -> tuple[int, str, str]:
    """运行 engine 并把 stdout/stderr 入 reports。"""
    cmd = f"cd /mnt/c/CX-S && CUDA_VISIBLE_DEVICES=1 timeout 600 ./build/engine/strata-q36 --native {MODEL} {extra}"
    p = wsl(cmd)
    out, err = dec(p.stdout), dec(p.stderr)
    (ROOT / "data" / "reports" / "seal4" / f"t5b_pub_{tag}.log").write_text(
        f"$ {cmd}\n--- rc={p.returncode} ---\n{out}\n--- stderr ---\n{err}\n", encoding="utf-8")
    return p.returncode, out, err


def main() -> None:
    """执行回归并落盘。"""
    cmp0 = json.loads((ROOT / "data" / "reports" / "seal4" / "smoke_fp16_compare.json").read_text(encoding="utf-8"))
    ptoks = cmp0["prompt_tokens"]
    ref_tokens = cmp0["post_tokens"]
    res: dict = {"schema": "cx-t5b-publish-regression-v1", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                 "engine_sha256": sha(ENGINE),
                 "vendor_head": subprocess.check_output(["git", "-C", str(ROOT / "vendor" / "strata"), "rev-parse", "HEAD"],
                                                        text=True).strip(),
                 "t4_baseline_sha": cmp0["post_binary"], "checks": {}}
    assert res["engine_sha256"] != "de5aafe81e6af00ab83e815c7a5272b8f0bf892c5c9529264277235876df31fe"
    # 1) fp16 64 tokens
    rc, out, _ = run("fp16", f"--tokens {','.join(map(str, ptoks))} --n 64 --max-context 2048 --prefill 256 --mtp 0 "
                             "--kv fp16 --expert-vram 8 --fixed-experts")
    toks = parse_gen(out)
    res["checks"]["fp16_64"] = {"rc": rc, "n_tokens": len(toks), "tokens_equal_T4": toks == ref_tokens,
                                 "tokens": toks, "ref_tokens": ref_tokens,
                                 "banner": [l for l in out.splitlines() if "K / V cache" in l or "context " in l][:3]}
    # 2) seal4 smokes 8 tokens
    for kv in ("seal4_q4", "seal4_lossless"):
        rc, out, _ = run(kv, f"--tokens {','.join(map(str, ptoks))} --n 8 --max-context 2048 --prefill 256 --mtp 0 "
                             f"--kv {kv} --expert-vram 8 --fixed-experts")
        toks = parse_gen(out)
        res["checks"][f"{kv}_8"] = {"rc": rc, "n_tokens": len(toks), "tokens": toks,
                                     "banner": [l for l in out.splitlines() if "seal4" in l or "K / V cache" in l][:4]}
    # 3) decode dump smoke（prompt 2 tokens + forced 1 token → tokens=3）
    dd = ROOT / "data" / "generated" / "seal4" / "t5b" / "publish_smoke"
    if dd.exists():
        shutil.rmtree(dd)
    dd.mkdir(parents=True)
    rc, out, err = run("dump", f"--tokens {ptoks[0]},{ptoks[1]} --n 2 --force {ptoks[2]} --max-context 2048 "
                                "--prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --fixed-experts")
    # env 需在命令内；重新执行带 env 的一次（上面一次未带 env，仅保证无回归；这里带 env 正式测）
    wsl_dd = "/mnt/c/CX-S/data/generated/seal4/t5b/publish_smoke"
    env = f"STRATA_KV_DUMP_DIR={wsl_dd} STRATA_KV_DUMP_LAYERS=3,15,27,39 STRATA_KV_DUMP_DECODE=1"
    cmd = (f"cd /mnt/c/CX-S && {env} CUDA_VISIBLE_DEVICES=1 timeout 600 ./build/engine/strata-q36 --native {MODEL} "
           f"--tokens {ptoks[0]},{ptoks[1]} --n 2 --force {ptoks[2]} --max-context 2048 --prefill 256 --mtp 0 "
           "--kv fp16 --expert-vram 8 --fixed-experts")
    p = wsl(cmd)
    (ROOT / "data" / "reports" / "seal4" / "t5b_pub_dump.log").write_text(
        f"$ {cmd}\n--- rc={p.returncode} ---\n{dec(p.stdout)}\n--- stderr ---\n{dec(p.stderr)}\n", encoding="utf-8")
    meta = json.loads((dd / "engine_meta.json").read_text(encoding="utf-8")) if (dd / "engine_meta.json").exists() else None
    files = sorted(x.name for x in dd.glob("*.bin"))
    res["checks"]["decode_dump_smoke"] = {"rc": p.returncode, "meta": meta, "files": files,
                                         "expected_tokens": 3,
                                         "ok": bool(meta and meta.get("tokens") == 3 and len(files) == 12)}
    (ROOT / "data" / "reports" / "seal4" / "t5b_publish_regression.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: (v if k != "tokens" else f"{len(v)} toks") for k, v in res["checks"]["fp16_64"].items()},
                     ensure_ascii=False))
    print("seal4_q4:", res["checks"]["seal4_q4_8"]["rc"], res["checks"]["seal4_q4_8"]["n_tokens"])
    print("seal4_lossless:", res["checks"]["seal4_lossless_8"]["rc"], res["checks"]["seal4_lossless_8"]["n_tokens"])
    print("dump:", res["checks"]["decode_dump_smoke"]["ok"], res["checks"]["decode_dump_smoke"]["meta"])


if __name__ == "__main__":
    main()
