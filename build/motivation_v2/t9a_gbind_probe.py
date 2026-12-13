#!/usr/bin/env python3
"""T9a GBIND 真机验证（GPU1）：20 轮 `GENI`（带图）+ `STEER` + `GBIND`，外加超时/迟到探针。

判据（`engine_patch/GBIND_DESIGN.md` §11）：
- AC-1 `t4 < t5`：`BIND_OK.t4_ms` < `INFO decode_start.t5_ms`（同一引擎 `steady_clock`）；
- AC-2 `BIND_OK` 早于该轮首条 `T`（按 stdout 序号）；
- AC-3 迟到不绑定：轮末补发 `GBIND` → `BIND_ERR{code:"late",phase:"decode"}`；
- AC-4 主状态代理量：`DONE` 的 `prompt_tokens/reused/fresh`、`ckpt` 与 `INFO steer_audit` 的
  `units/loaded_dirs/injected_layers`、token 列表的 sha256（引擎无 `state_digest`，U-F 未闭合）；
- AC-6 `GENI` + `GBIND` 同轮：`applied=true` + `INFO steer_audit` + `injected_layers > 0`；
- AC-9 超时 identity release：不发 `GBIND` → `INFO bind_window state=timeout`、无 `BIND_OK`、仍出 `T`/`DONE`。

结果写 `data/reports/motivation_v2/t9a_live_verify.json`。
"""

from __future__ import annotations

import hashlib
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
ENGINE = REPO / "build/engine/strata-q36"
MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
STEER_VEC = REPO / "data/generated/calib_qwen36/steer_vectors.json"
STEER_LINE = REPO / "data/generated/calib_qwen36/steer_line_layer31_valence_pos.txt"
SVE = OUT / "probe_shapes_a.sve"
PROMPT = OUT / "image_prompt.json"
REPORT = OUT / "t9a_live_verify.json"

MAX_NEW = 8
IMG_KEY = "a1b2c3d4e5f60718"
GBIND_WINDOW_MS = 100
ROUNDS = 20


# --------------------------------------------------------------------------- 引擎
class Engine:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.q: queue.Queue = queue.Queue()
        self.seq = 0
        self.cmd = [
            str(ENGINE), "--native", MODEL, "--gpu", "1", "--chunk", "2048",
            "--max-context", "2048", "--kv", "int8", "--mtp", "0", "--expert-vram", "8",
            "--fixed-experts", "--vision", "--serve",
            "--steer-vectors", str(STEER_VEC),
            "--gbind", "--gbind-window", str(GBIND_WINDOW_MS),
        ]
        env = dict(os.environ)
        env["CUDA_VISIBLE_DEVICES"] = "1"   # 独立二进制忽略 --gpu（源码注释），必须用环境变量锁 GPU1
        self.proc = subprocess.Popen(
            self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, env=env, cwd=str(REPO),
        )
        threading.Thread(target=self._reader, args=(self.proc.stdout, "stdout"), daemon=True).start()
        threading.Thread(target=self._reader, args=(self.proc.stderr, "stderr"), daemon=True).start()
        self.t0 = time.monotonic()

    def _reader(self, stream, kind: str) -> None:
        for line in iter(stream.readline, ""):
            rec = {"seq": self.seq, "t": round(time.monotonic() - self.t0, 6), "kind": kind,
                   "line": line.rstrip("\r\n")}
            if kind == "stdout":
                self.seq += 1
            self.events.append(rec)
            if kind == "stdout":
                self.q.put(rec)
        stream.close()

    def send(self, line: str) -> float:
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        return round(time.monotonic() - self.t0, 6)

    def pump(self, stop_pred, timeout: float, on_line=None) -> list[dict]:
        deadline = time.monotonic() + timeout
        got: list[dict] = []
        while True:
            remain = deadline - time.monotonic()
            if remain <= 0:
                raise TimeoutError(f"timeout; last={got[-1]['line'][:120] if got else None}")
            try:
                rec = self.q.get(timeout=min(0.5, remain))
            except queue.Empty:
                if self.proc.poll() is not None:
                    raise RuntimeError(f"engine exited {self.proc.returncode}")
                continue
            got.append(rec)
            if on_line is not None:
                on_line(rec)
            if stop_pred(rec["line"]):
                return got

    def close(self) -> int:
        try:
            self.send("QUIT")
            self.proc.wait(timeout=20)
        except Exception:  # noqa: BLE001
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                self.proc.kill()
        return int(self.proc.returncode or 0)


def kv_of(line: str) -> dict:
    out: dict = {}
    for word in line.split()[2:]:
        key, eq, value = word.partition("=")
        if not eq:
            continue
        try:
            out[key] = int(value)
        except ValueError:
            try:
                out[key] = float(value)
            except ValueError:
                out[key] = value
    return out


def hash64(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- 一轮
def do_round(eng: Engine, base: dict, rid: int, ids: list[int], *, label: str,
             send_gbind: bool = True) -> dict:
    payload = dict(base)
    payload["request_id"] = rid
    steer_line = "STEER " + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    r: dict = {"label": label, "request_id": rid, "n_prompt": len(ids), "gbind_sent": send_gbind,
               "candidate_hash": hash64(f"{rid}:{label}")}
    eng.send(steer_line)
    ack = eng.pump(lambda l: l.startswith("STEER_OK") or l.startswith("STEER_ERR"), 60)[-1]
    r["steer_ack"] = ack["line"]
    r["steer_ok"] = ack["line"].startswith("STEER_OK")

    geni_line = (f"GENI {MAX_NEW} request_id={rid} img_keys={IMG_KEY} {SVE} "
                 + ",".join(str(t) for t in ids))
    r["geni_sent_t"] = eng.send(geni_line)

    state: dict = {"t2_ms": None, "t4_ms": None, "t5_ms": None, "applied": None, "units": None,
                   "bind_ok_seq": None, "first_T_seq": None, "bind_err": None, "bind_window": None,
                   "audit": None, "done": None, "done_t": None, "tokens": [], "extra_errors": []}

    def on_line(rec: dict) -> None:
        ln = rec["line"]
        if ln.startswith("INFO prefill_done"):
            kv = kv_of(ln)
            state["t2_ms"] = kv.get("t2_ms")
            state["prefill_done_seq"] = rec["seq"]
            if send_gbind and state.get("gbind_sent_t") is None:
                body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                state["gbind_sent_t"] = eng.send(
                    f"GBIND {rid} {r['candidate_hash']} {GBIND_WINDOW_MS} {body}"
                )
        elif ln.startswith("BIND_OK"):
            obj = json.loads(ln[len("BIND_OK "):])
            state["bind_ok_seq"] = rec["seq"]
            state["t4_ms"] = obj.get("t4_ms")
            state["t2_ms"] = obj.get("t2_ms", state["t2_ms"])
            state["applied"] = bool(obj.get("applied"))
            state["units"] = obj.get("units")
            state["loaded_dirs"] = obj.get("loaded_dirs")
            state["wait_ms"] = obj.get("wait_ms")
            state["bind_state"] = obj.get("state")
        elif ln.startswith("BIND_ERR"):
            state["bind_err"] = json.loads(ln[len("BIND_ERR "):])
            state["bind_err_seq"] = rec["seq"]
        elif ln.startswith("INFO decode_start"):
            state["t5_ms"] = kv_of(ln).get("t5_ms")
            state["decode_start_seq"] = rec["seq"]
        elif ln.startswith("INFO bind_window"):
            state["bind_window"] = kv_of(ln)
        elif ln.startswith("INFO steer_audit "):
            state["audit"] = json.loads(ln[len("INFO steer_audit "):])
        elif ln.startswith("T "):
            if state["first_T_seq"] is None:
                state["first_T_seq"] = rec["seq"]
            state["tokens"].append(int(ln.split()[1]))
        elif ln.startswith("DONE"):
            state["done"] = ln
            state["done_t"] = rec["t"]
        elif ln.startswith("ERR"):
            state["extra_errors"].append(ln)

    eng.pump(lambda l: l.startswith("DONE") or l.startswith("ERR"), 300, on_line)

    done = state["done"]
    if done:
        f = done.split()
        state["made"] = int(f[1])
        state["prompt_tokens"] = int(f[2])
        state["prompt_ms"] = float(f[3])
        state["decode_ms"] = float(f[4])
        state["finish"] = f[5]
        state["reused"] = int(f[8])
        state["fresh"] = int(f[14]) if len(f) > 14 else None
    audit = state["audit"] or {}
    r.update(state)
    r["steer_audit_units"] = audit.get("units")
    r["injected_layers"] = audit.get("injected_layers")
    r["identity_ok"] = audit.get("identity_ok")
    r["t4_lt_t5"] = (isinstance(r["t4_ms"], (int, float)) and isinstance(r["t5_ms"], (int, float))
                     and float(r["t4_ms"]) < float(r["t5_ms"]))
    r["t2_lt_t4"] = (isinstance(r["t4_ms"], (int, float)) and isinstance(r["t2_ms"], (int, float))
                     and float(r["t2_ms"]) <= float(r["t4_ms"]))
    r["bind_ok_before_first_T"] = (r["bind_ok_seq"] is not None and r["first_T_seq"] is not None
                                   and r["bind_ok_seq"] < r["first_T_seq"])
    proxy = {
        "prompt_tokens": r.get("prompt_tokens"),
        "reused": r.get("reused"),
        "fresh": r.get("fresh"),
        "made": r.get("made"),
        "finish": r.get("finish"),
        "steer_units": r.get("steer_audit_units"),
        "loaded_dirs": audit.get("loaded_dirs"),
        "injected_layers": r.get("injected_layers"),
        "tokens": r["tokens"],
    }
    r["main_state_proxy"] = proxy
    r["main_state_proxy_sha256"] = hash64(json.dumps(proxy, sort_keys=True, ensure_ascii=False))
    return r


def main() -> int:
    base = json.loads(STEER_LINE.read_text(encoding="utf-8").strip()[len("STEER "):])
    base["enabled"] = True
    ids = list(json.loads(PROMPT.read_text(encoding="utf-8"))["ids"])

    eng = Engine()
    report: dict = {
        "schema": "t9a_gbind_live/v1",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "task": "T9a：GBIND 请求级 bind + ack 真机验证（GPU1，GENI+STEER+GBIND）",
        "engine": {
            "bin": str(ENGINE),
            "sha256": hashlib.sha256(ENGINE.read_bytes()).hexdigest(),
            "cmd": eng.cmd,
            "cuda_visible_devices": "1",
            "gbind_window_ms": GBIND_WINDOW_MS,
            "mtp": 0,
        },
        "assets": {
            "sve": str(SVE),
            "sve_sha256": hashlib.sha256(SVE.read_bytes()).hexdigest(),
            "prompt_tokens": len(ids),
            "steer_vectors": str(STEER_VEC),
            "steer_line": str(STEER_LINE),
            "img_key": IMG_KEY,
        },
        "rounds": [],
        "probes": {},
    }
    try:
        ready = eng.pump(lambda l: l.startswith("READY"), 600)
        report["engine"]["startup_s"] = round(time.monotonic() - eng.t0, 3)
        report["engine"]["startup_lines"] = [rec["line"] for rec in ready
                                             if rec["line"].startswith(("INFO gbind", "INFO batch", "READY"))]
        applied_rounds = []
        for i in range(ROUNDS):
            r = do_round(eng, base, 9100 + i, ids, label=f"R{i + 1:02d}")
            report["rounds"].append(r)
            applied_rounds.append(r)

        # AC-9：超时 identity release（不发 GBIND）
        report["probes"]["timeout"] = do_round(eng, base, 9401, ids, label="P-timeout", send_gbind=False)

        # AC-3：轮末补发 GBIND → late（不改任何状态）
        late = do_round(eng, base, 9402, ids, label="P-late")
        body = json.dumps({**base, "request_id": 9402}, ensure_ascii=False, separators=(",", ":"))
        late["late_gbind_sent_t"] = eng.send(f"GBIND 9402 {hash64('late')} {GBIND_WINDOW_MS} {body}")
        ack = eng.pump(lambda l: l.startswith("BIND_ERR") or l.startswith("BIND_OK"), 30)[-1]
        late["late_ack"] = ack["line"]
        late["late_ack_is_err"] = ack["line"].startswith("BIND_ERR")
        if late["late_ack_is_err"]:
            late["late_code"] = json.loads(ack["line"][len("BIND_ERR "):]).get("code")
            late["late_phase"] = json.loads(ack["line"][len("BIND_ERR "):]).get("phase")
        report["probes"]["late"] = late
    finally:
        report["engine"]["exit_code"] = eng.close()

    rounds = report["rounds"]
    n = len(rounds)
    t4s = [float(r["t4_ms"]) for r in rounds if isinstance(r["t4_ms"], (int, float))]
    t5s = [float(r["t5_ms"]) for r in rounds if isinstance(r["t5_ms"], (int, float))]
    waits = [float(r["wait_ms"]) for r in rounds if isinstance(r.get("wait_ms"), (int, float))]
    hashes = [r["main_state_proxy_sha256"] for r in rounds]
    summary = {
        "rounds": n,
        "applied_true": sum(1 for r in rounds if r.get("applied") is True),
        "t4_present": len(t4s),
        "t5_present": len(t5s),
        "t4_lt_t5": sum(1 for r in rounds if r.get("t4_lt_t5")),
        "t2_le_t4": sum(1 for r in rounds if r.get("t2_lt_t4")),
        "bind_ok_before_first_T": sum(1 for r in rounds if r.get("bind_ok_before_first_T")),
        "geni_with_audit": sum(1 for r in rounds if r.get("audit") and r.get("applied") is True),
        "injected_layers_gt0": sum(1 for r in rounds if (r.get("injected_layers") or 0) > 0),
        "t4_ms": {"min": min(t4s) if t4s else None, "max": max(t4s) if t4s else None},
        "t5_ms": {"min": min(t5s) if t5s else None, "max": max(t5s) if t5s else None},
        "wait_ms": {"min": min(waits) if waits else None, "max": max(waits) if waits else None,
                    "median": sorted(waits)[len(waits) // 2] if waits else None},
        "main_state_proxy_unique_hashes": len(set(hashes)),
        "main_state_proxy_all_equal": len(set(hashes)) == 1,
        "main_state_proxy_sha256": hashes[0] if len(set(hashes)) == 1 else None,
        "timeout_probe": {
            "bind_window": report["probes"]["timeout"].get("bind_window"),
            "bind_ok_seen": report["probes"]["timeout"].get("bind_ok_seq") is not None,
            "tokens": len(report["probes"]["timeout"].get("tokens") or []),
            "finish": report["probes"]["timeout"].get("finish"),
        },
        "late_probe": {
            "ack": report["probes"]["late"].get("late_ack"),
            "code": report["probes"]["late"].get("late_code"),
            "phase": report["probes"]["late"].get("late_phase"),
        },
    }
    summary["ac14_engine_evidence"] = bool(
        summary["t4_lt_t5"] == n and summary["bind_ok_before_first_T"] == n and n > 0
    )
    summary["ac9_identity_release"] = bool(
        summary["timeout_probe"]["bind_window"] and
        summary["timeout_probe"]["bind_window"].get("state") == "timeout" and
        not summary["timeout_probe"]["bind_ok_seen"] and
        summary["timeout_probe"]["tokens"] > 0
    )
    summary["ac3_late_not_bound"] = bool(
        summary["late_probe"]["code"] == "late" and summary["late_probe"]["phase"] == "decode"
    )
    report["summary"] = summary
    report["verdict"] = {
        "t4_lt_t5": summary["t4_lt_t5"] == n,
        "bind_ok_before_first_token": summary["bind_ok_before_first_T"] == n,
        "geni_plus_gbind": summary["applied_true"] == n and summary["injected_layers_gt0"] == n,
        "identity_release_on_timeout": summary["ac9_identity_release"],
        "late_not_bound": summary["ac3_late_not_bound"],
        "ac14_judgeable": summary["ac14_engine_evidence"],
        "note": "AC-4 只有代理量（引擎无 state_digest，U-F 未闭合）；本报告不把代理量当 bit 级状态摘要",
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"report": str(REPORT), "summary": summary, "verdict": report["verdict"]},
                     ensure_ascii=False, indent=2))
    ok = all(report["verdict"][k] for k in ("t4_lt_t5", "bind_ok_before_first_token", "geni_plus_gbind"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
