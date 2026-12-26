#!/usr/bin/env python3
"""T0.3 NFR-1 固定 prompt 语义回归（改前 pre / 改后 post）。

复用 t7_inject 的 Engine / steer_line / build_unit（不改 t7_inject.py）。
两种配置：
  1) no_steer：不传 --steer-vectors、不发送 STEER，记录 greedy 64 token；
  2) steer_c03：传 loadable 表（test_only，仅链路用）+ STEER（layer 19、jealous 槽 71、c=0.3），
     记录 STEER_OK、INFO steer_audit 与 greedy 64 token。

输出：data/reports/motivation_v2/nfr1_regression_20261220.json（按 phase=pre/post 合并写入）。
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import t7_inject as T7  # noqa: E402

ROOT = T7.ROOT
OUT = ROOT / "data" / "reports" / "motivation_v2" / "nfr1_regression_20261220.json"
ENGINE = ROOT / "build" / "engine" / "strata-q36"
TABLE = T7.TABLE
CALIB = T7.CALIB
REG = T7.REG
GPU = T7.GPU
WSL_MODEL = T7.WSL_MODEL
PROMPT = T7.PROMPT
MAX_NEW = T7.MAX_NEW
ACTIVE_LAYER = T7.ACTIVE_LAYER


def log(msg: str) -> None:
    """带时间戳日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def sha256_file(p: Path) -> str:
    """文件 sha256。"""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def smi() -> int | None:
    """GPU1 已用显存 MiB。"""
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


def wsl_pgrep() -> str:
    """WSL 内残留 strata-q36 进程（应为空）。"""
    out = subprocess.run(
        ["wsl.exe", "-d", T7.WSL_DISTRO, "-u", "root", "--", "bash", "-lc", "pgrep -a strata-q36 || true"],
        capture_output=True, timeout=30,
    )
    raw = T7.decode_raw(out.stdout).replace("\x00", "").strip()
    return raw


def engine_argv(with_table: bool) -> str:
    """构造引擎启动命令（--fixed-experts 固定专家槽位）。"""
    return (
        f"cd {T7.wsl_path(ROOT)} && CUDA_VISIBLE_DEVICES={GPU} exec ./build/engine/strata-q36 "
        f"--native {WSL_MODEL}"
        + (f" --steer-vectors {T7.wsl_path(TABLE)}" if with_table else "")
        + " --max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --fixed-experts --serve"
    )


def wait_ready(engine: T7.Engine, timeout_s: float = 900.0) -> tuple[str | None, list[str]]:
    """等待 READY，返回 (READY 行, stderr 装载横幅)。"""
    ready = None
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        item = engine.next_line(5.0)
        if item is None:
            if engine.proc.poll() is not None and engine.lines.empty():
                break
            continue
        kind, line = item
        if kind == "out" and line.startswith("READY "):
            ready = line
            break
    if ready is not None:
        time.sleep(1.5)
        while engine.next_line(0.1) is not None:
            pass
    banners = [l for l in engine.err if "steer tables" in l or "--steer-vectors" in l or l.startswith("ERR ")]
    return ready, banners


def run_no_steer(tokenizer) -> dict:
    """配置 1：无 steer 表 + 无 STEER。"""
    before = smi()
    argv = engine_argv(False)
    engine = T7.Engine(argv)
    rec: dict = {"argv": argv, "smi_before_mib": before, "ready": None, "load_banners": [], "tokens": [],
                 "tokens_count": 0, "text": "", "stderr_tail": [], "exit": None}
    try:
        ready, banners = wait_ready(engine)
        rec["ready"] = ready
        rec["load_banners"] = banners
        if ready is None:
            rec["stderr_tail"] = engine.err[-30:]
            raise SystemExit(f"no_steer 未 READY: {engine.err[-10:]}")
        ids = tokenizer.encode(PROMPT, add_special_tokens=False)
        engine.send(f"GEN {MAX_NEW} temperature=0 seed=0 " + ",".join(str(i) for i in ids))
        while True:
            item = engine.next_line(300.0)
            if item is None:
                raise SystemExit("no_steer 等 DONE 超时/引擎退出")
            _, line = item
            if line.startswith("T "):
                rec["tokens"].append(int(line[2:]))
            elif line.startswith("DONE "):
                rec["done"] = line
                break
            elif line.startswith("ERR "):
                raise SystemExit(f"no_steer GEN 被拒: {line}")
        rec["tokens_count"] = len(rec["tokens"])
        rec["text"] = tokenizer.decode(rec["tokens"], skip_special_tokens=True)
    finally:
        engine.close()
        rec["exit"] = engine.proc.returncode
        rec["stderr_tail"] = engine.err[-20:]
        rec["smi_after_mib"] = smi()
        rec["wsl_residual"] = wsl_pgrep()
    return rec


def run_steer(tokenizer, cal: dict, slot: int, c: float, request_id: int = 9001) -> dict:
    """配置 2：loadable 表 + STEER（layer 19、jealous 槽 71、c=0.3）。"""
    before = smi()
    argv = engine_argv(True)
    engine = T7.Engine(argv)
    unit = T7.build_unit(cal, slot, c)
    steer = T7.steer_line(request_id, [unit])
    rec: dict = {"argv": argv, "smi_before_mib": before, "ready": None, "load_banners": [], "steer_cmd": steer,
                 "steer_ack": None, "steer_ack_json": None, "audit": None, "tokens": [], "tokens_count": 0,
                 "text": "", "stderr_tail": [], "exit": None}
    try:
        ready, banners = wait_ready(engine)
        rec["ready"] = ready
        rec["load_banners"] = banners
        if ready is None:
            rec["stderr_tail"] = engine.err[-30:]
            raise SystemExit(f"steer_c03 未 READY: {engine.err[-10:]}")
        engine.send(steer)
        ack = None
        deadline = time.time() + 180
        while time.time() < deadline:
            item = engine.next_line(5.0)
            if item is None:
                raise SystemExit(f"等 STEER_OK 超时: {engine.err[-10:]}")
            _, line = item
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                ack = line
                break
        rec["steer_ack"] = ack
        if ack is None or ack.startswith("STEER_ERR"):
            raise SystemExit(f"STEER 失败: {ack}")
        rec["steer_ack_json"] = json.loads(ack[len("STEER_OK "):])
        ids = tokenizer.encode(PROMPT, add_special_tokens=False)
        engine.send(f"GEN {MAX_NEW} temperature=0 seed=0 " + ",".join(str(i) for i in ids))
        while True:
            item = engine.next_line(300.0)
            if item is None:
                raise SystemExit("steer_c03 等 DONE 超时/引擎退出")
            _, line = item
            if line.startswith("T "):
                rec["tokens"].append(int(line[2:]))
            elif line.startswith("INFO steer_audit "):
                rec["audit"] = json.loads(line[len("INFO steer_audit "):])
            elif line.startswith("DONE "):
                rec["done"] = line
                break
            elif line.startswith("ERR "):
                raise SystemExit(f"steer_c03 GEN 被拒: {line}")
        rec["tokens_count"] = len(rec["tokens"])
        rec["text"] = tokenizer.decode(rec["tokens"], skip_special_tokens=True)
    finally:
        engine.close()
        rec["exit"] = engine.proc.returncode
        rec["stderr_tail"] = engine.err[-20:]
        rec["smi_after_mib"] = smi()
        rec["wsl_residual"] = wsl_pgrep()
    return rec


def main() -> None:
    """参数 pre 或 post。"""
    if len(sys.argv) != 2 or sys.argv[1] not in ("pre", "post"):
        raise SystemExit("用法: nfr1_regression_20261220.py pre|post")
    phase = sys.argv[1]
    from transformers import AutoTokenizer  # 延迟导入

    cal = json.loads(CALIB.read_text(encoding="utf-8"))["layers"][str(ACTIVE_LAYER)]
    slots = json.loads(REG.read_text(encoding="utf-8"))["slots"]["positive"]
    slot = int(slots["jealous"])
    if slot != 71:
        raise SystemExit(f"jealous slot 期望 71，实得 {slot}")
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")

    log(f"phase={phase}; engine sha={sha256_file(ENGINE)}; table={TABLE}")
    no_steer = run_no_steer(tokenizer)
    log(f"no_steer: ready={no_steer['ready']} tokens={no_steer['tokens_count']} exit={no_steer['exit']} residual={no_steer['wsl_residual']!r}")
    steer_c03 = run_steer(tokenizer, cal, slot, 0.3)
    log(f"steer_c03: ready={steer_c03['ready']} ack={steer_c03['steer_ack']} tokens={steer_c03['tokens_count']} "
        f"audit={json.dumps(steer_c03['audit'], ensure_ascii=False)} exit={steer_c03['exit']} residual={steer_c03['wsl_residual']!r}")

    record = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "engine_binary": str(ENGINE),
        "engine_sha256": sha256_file(ENGINE),
        "table": str(TABLE),
        "table_sha256": sha256_file(TABLE),
        "prompt": PROMPT,
        "max_new": MAX_NEW,
        "temperature": 0,
        "seed": 0,
        "steer": {"layer": ACTIVE_LAYER, "dir": "jealous", "slot": slot, "c": 0.3,
                  "alpha_abs": T7.build_unit(cal, slot, 0.3)["alpha_abs"]},
        "no_steer": no_steer,
        "steer_c03": steer_c03,
    }
    doc = {}
    if OUT.is_file():
        doc = json.loads(OUT.read_text(encoding="utf-8"))
    doc.setdefault("schema", "motivation_v2.nfr1_regression/1")
    doc.setdefault("task", "T0.3 NFR-1 固定 prompt 语义回归（--kv fp16，greedy）")
    doc[phase] = record

    if phase == "post":
        if "pre" not in doc:
            raise SystemExit("post 阶段需要已有 pre 记录")
        pre = doc["pre"]
        keys = ["request_id", "enabled", "units", "loaded_dirs", "injected_layers", "tokens", "samples",
                "clamp_hit_neg", "clamp_hit_pos", "clamp_hit_both", "clamp_hit_sat", "clamp_hit_pos_upper",
                "audit_truncated", "audit_overflow_tokens", "identity_ok", "inject_failures"]
        pre_audit = pre["steer_c03"]["audit"] or {}
        post_audit = record["steer_c03"]["audit"] or {}
        audit_diff = {k: [pre_audit.get(k), post_audit.get(k)] for k in keys if pre_audit.get(k) != post_audit.get(k)}
        comparison = {
            "no_steer_tokens_equal": pre["no_steer"]["tokens"] == record["no_steer"]["tokens"],
            "no_steer_tokens_pre_len": len(pre["no_steer"]["tokens"]),
            "no_steer_tokens_post_len": len(record["no_steer"]["tokens"]),
            "steer_c03_tokens_equal": pre["steer_c03"]["tokens"] == record["steer_c03"]["tokens"],
            "steer_c03_tokens_pre_len": len(pre["steer_c03"]["tokens"]),
            "steer_c03_tokens_post_len": len(record["steer_c03"]["tokens"]),
            "steer_ok_equal": pre["steer_c03"]["steer_ack"] == record["steer_c03"]["steer_ack"],
            "steer_ok_pre": pre["steer_c03"]["steer_ack"],
            "steer_ok_post": record["steer_c03"]["steer_ack"],
            "steer_audit_key_fields": keys,
            "steer_audit_diff": audit_diff,
            "steer_audit_key_fields_equal": len(audit_diff) == 0,
            "no_steer_pre_tokens": pre["no_steer"]["tokens"],
            "no_steer_post_tokens": record["no_steer"]["tokens"],
            "steer_pre_tokens": pre["steer_c03"]["tokens"],
            "steer_post_tokens": record["steer_c03"]["tokens"],
            "all_pass": (pre["no_steer"]["tokens"] == record["no_steer"]["tokens"]
                         and pre["steer_c03"]["tokens"] == record["steer_c03"]["tokens"]
                         and pre["steer_c03"]["steer_ack"] == record["steer_c03"]["steer_ack"]
                         and len(audit_diff) == 0),
        }
        doc["comparison"] = comparison
        log(f"comparison: {json.dumps({k: v for k, v in comparison.items() if not k.endswith('_tokens')}, ensure_ascii=False)}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"写入 {OUT}")


if __name__ == "__main__":
    main()
