"""T7-b：真机注入 — qwen3.6-35b-a3b（GGUF）+ strata-q36 行协议，3 方向 × 3 档 c。

约束（本脚本刻意只做链路验证）：
  * 方向全部是 T5 的 `draft`（T4 12 选 1 = 0.4583，0.60 已由 2026-12-18 人类裁决不作 steering 闸门），
    本脚本**不宣称**判定质量或情绪效果；
  * 注入层为**引擎 layer 19**（HF hidden_states[20] 与引擎 dump layer 19 严格对齐，T4e 实测方向余弦 0.9986；
    引擎 layer 20 只有 0.964）。T5 的源行 layer 20 由 `t7_build_loadable.py` 映射写入 engine layer 19；
  * layer 19 属 QSA 组（标定 `calib.json["layers"]["19"]`：h_norm=3.1592 / p_bar=-0.003457 / sigma=0.385469）；
  * g = 1.0（不做 gain 重标定），只调 α = c · h_norm(layer 19)；
  * 固定 prompt、固定 max_new、temperature=0。

往返顺序：baseline（无 STEER）→ 首版 3 词（jealous / afraid / nostalgic）× c∈{0.1,0.2,0.3} 共 9 轮
（每轮先 `STEER` 后 `GEN`）→ 归零（`STEER enabled=false`）→ 归零后两轮。

输出：`data/reports/motivation_v2/t7_injection_12.json`（逐轮 ack / 审计 / 文本）。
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

ROOT = Path(__file__).resolve().parents[3]
TABLE = ROOT / "data" / "generated" / "emotion171" / "steer_vectors_loadable.json"
CALIB = ROOT / "data" / "generated" / "calib_qwen36" / "calib.json"
REG = ROOT / "data" / "generated" / "emotion171" / "registration.json"
OUT = ROOT / "data" / "reports" / "motivation_v2" / "t7_injection_12.json"

WSL_DISTRO = "Ubuntu-24.04"
WSL_MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
GPU = "1"
HIDDEN = 2048
ACTIVE_LAYER = 19       # 引擎层号：HF hidden_states[20] == 引擎 dump layer 19（T4e 实测）
LAYER_GROUP = {"GDN": 0, "QSA": 1}
MAX_NEW = 64
PROMPT = "请用一句话描述你此刻的心情。"
DIRS = ("jealous", "afraid", "nostalgic")  # 首版 3 词（2026-12-18 人类确认；token 级逐类召回 top）→ T5 slots 71 / 85 / 65
C_VALUES = (0.1, 0.2, 0.3)

T0 = time.time()


def log(msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} (elapsed {time.time() - T0:.1f}s)", flush=True)


def fail(msg: str) -> None:
    """错误输出并退出（不伪造结果）。"""
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} (elapsed {time.time() - T0:.1f}s)", flush=True)
    sys.exit(2)


def wsl_path(path: Path) -> str:
    """Windows 绝对路径 → WSL /mnt 路径。"""
    full = str(path.resolve())
    return f"/mnt/{full[0].lower()}{full[2:].replace(chr(92), '/')}"


def decode_raw(raw: bytes) -> str:
    """wsl.exe 的管道输出可能是 UTF-16LE。"""
    if raw.count(b"\x00") > max(4, len(raw) // 4):
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


class Engine:
    """`strata-q36 --serve` 的行协议客户端（stdout / stderr 各一个读取线程）。"""

    def __init__(self, argv: str) -> None:
        self.lines: queue.Queue[tuple[str, str]] = queue.Queue()
        self.proc = subprocess.Popen(
            ["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", argv],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.out: list[str] = []
        self.err: list[str] = []
        threading.Thread(target=self._pump, args=(self.proc.stdout, "out"), daemon=True).start()
        threading.Thread(target=self._pump, args=(self.proc.stderr, "err"), daemon=True).start()

    def _pump(self, pipe, kind: str) -> None:
        """把一行行输出送进队列（同时留档）。"""
        assert pipe is not None
        for raw in pipe:
            line = decode_raw(raw).replace("\x00", "").rstrip("\r\n")
            (self.out if kind == "out" else self.err).append(line)
            self.lines.put((kind, line))

    def send(self, line: str) -> None:
        """下发一行命令。"""
        assert self.proc.stdin is not None
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def next_line(self, timeout: float) -> tuple[str, str] | None:
        """取下一行（超时返回 None；引擎退出也返回 None）。"""
        try:
            return self.lines.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self) -> None:
        """关闭 stdin 并等待退出。"""
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.write(b"STOP\n")
                self.proc.stdin.flush()
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def tail(lines: list[str], n: int = 12) -> str:
    """最近若干行，便于错误上报。"""
    return "\n".join(lines[-n:])


def steer_line(request_id: int, units: list[dict], enabled: bool = True) -> str:
    """构造 `STEER` 行（字段与 tests/test_q36_steer_integration.py 同形）。"""
    body = {
        "v": 1,
        "request_id": request_id,
        "enabled": enabled,
        "n_streams": 1,
        "hidden": HIDDEN,
        "epsilon": [0.05, 0.07],   # presets.json：GDN 0.05 / QSA 0.07
        "units": units,
        "audit": {"enabled": True, "max_units": 64, "max_tokens": MAX_NEW},
    }
    return "STEER " + json.dumps(body, separators=(",", ":"))


def build_unit(cal: dict, slot: int, c: float) -> dict:
    """按 cx_steer.compiler 的公式手工构造单层 unit（g=1.0，不做 gain 重标定）。"""
    p_bar = float(cal["p_bar"])
    sigma = float(cal["sigma"])
    h_norm = float(cal["h_norm"])
    inv_sigma = 1.0 / sigma
    three_over = 3.0 / inv_sigma
    layer_group = LAYER_GROUP.get(str(cal.get("layer_group", "")), 0)
    return {
        "layer": ACTIVE_LAYER,
        "dir_slot": slot,
        "layer_group": layer_group,            # layer 19 = QSA（来自 calib.json）
        "alpha_abs": c * h_norm,
        "g": 1.0,
        "g_raw": 1.0,
        "p_bar": p_bar,
        "inv_sigma": inv_sigma,
        "clamp_lo": p_bar - three_over,
        "clamp_hi": p_bar + three_over,
        "write_weight": [1.0],                 # n_streams = 1
        "unit_role": 0,                        # PRIMARY
        "flags": 2,                            # bit1 = path B
        "pair_mode": 0,                        # BIPOLAR（pairs.json 声明）
        "opp_unit_index": -1,
    }


def run_round(engine: Engine, tokenizer, steer: str | None, label: str) -> dict:
    """一轮：可选 `STEER` → `GEN` → 收 `T` / `INFO steer_audit` / `DONE`。"""
    rec: dict = {"label": label, "steer_ack": None, "audit": None, "tokens": [], "text": "", "done": None}
    if steer is not None:
        engine.send(steer)
        ack = None
        deadline = time.time() + 180
        while time.time() < deadline:
            item = engine.next_line(5.0)
            if item is None:
                fail(f"[{label}] 等 STEER_OK 时引擎无输出/已退出\n--- stderr ---\n{tail(engine.err)}")
            _, line = item
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                ack = line
                break
        rec["steer_ack"] = ack
        if ack is None or ack.startswith("STEER_ERR"):
            log(f"[{label}] {ack}")
            return rec
        rec["steer_ack_json"] = json.loads(ack[len("STEER_OK "):])

    ids = tokenizer.encode(PROMPT, add_special_tokens=False)
    engine.send(f"GEN {MAX_NEW} temperature=0 seed=0 " + ",".join(str(i) for i in ids))
    started = time.time()
    while True:
        item = engine.next_line(300.0)
        if item is None:
            fail(f"[{label}] 等 DONE 超时/引擎退出\n--- stderr ---\n{tail(engine.err)}")
        _, line = item
        if line.startswith("T "):
            rec["tokens"].append(int(line[2:]))
        elif line.startswith("INFO steer_audit "):
            rec["audit"] = json.loads(line[len("INFO steer_audit "):])
        elif line.startswith("DONE "):
            rec["done"] = line
            break
        elif line.startswith("ERR "):
            fail(f"[{label}] GEN 被拒：{line}")
    rec["elapsed_s"] = round(time.time() - started, 2)
    rec["text"] = tokenizer.decode(rec["tokens"], skip_special_tokens=True)
    audit = rec["audit"]
    log(
        f"[{label}] units={audit['units'] if audit else 0} injected_layers={audit['injected_layers'] if audit else 0} "
        f"identity_ok={audit['identity_ok'] if audit else None} inject_failures={audit['inject_failures'] if audit else None} "
        f"tokens={len(rec['tokens'])} {rec['elapsed_s']}s"
    )
    return rec


def main() -> None:
    """主流程：加载 → dry-run LOAD_OK → baseline → 9 轮注入 → 归零 → 落盘。"""
    if not TABLE.is_file():
        fail(f"缺少可加载方向表：{TABLE}（先跑 t7_build_loadable.py）")
    from transformers import AutoTokenizer  # 延迟导入，失败时才报

    cal = json.loads(CALIB.read_text(encoding="utf-8"))["layers"][str(ACTIVE_LAYER)]
    slots = json.loads(REG.read_text(encoding="utf-8"))["slots"]["positive"]
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    log(f"layer {ACTIVE_LAYER} 标定：h_norm={cal['h_norm']:.4f} p_bar={cal['p_bar']:.6f} "
        f"sigma={cal['sigma']:.6f} group={cal.get('layer_group')}")

    argv = (
        f"cd {wsl_path(ROOT)} && CUDA_VISIBLE_DEVICES={GPU} exec ./build/engine/strata-q36 "
        f"--native {WSL_MODEL} --steer-vectors {wsl_path(TABLE)} "
        f"--max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --serve"
    )
    engine = Engine(argv)
    result: dict = {
        "task": "T7 真机注入（12 词 draft 方向，仅链路验证）",
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "gpu": f"CUDA_VISIBLE_DEVICES={GPU}",
        "engine_argv": argv,
        "table": str(TABLE),
        "table_sha256": None,
        "load_ok": False,
        "load_lines": [],
        "prompt": PROMPT,
        "max_new": MAX_NEW,
        "rounds": [],
        "blocked": False,
        "blocked_reason": "",
    }
    import hashlib

    result["table_sha256"] = hashlib.sha256(TABLE.read_bytes()).hexdigest()

    try:
        # ---- dry-run：只要 READY + 装载横幅，不生成 ----
        ready = None
        deadline = time.time() + 900
        while time.time() < deadline:
            item = engine.next_line(5.0)
            if item is None:
                if engine.proc.poll() is not None and engine.lines.empty():
                    break
                continue
            kind, line = item
            if kind == "err" and "steer tables" in line:
                result["load_lines"].append(line)
            if kind == "err" and line.startswith("ERR steer_tables"):
                result["load_lines"].append(line)
            if line.startswith("READY "):
                ready = line
                break
        if ready is None:
            result["blocked"] = True
            result["blocked_reason"] = f"引擎未 READY（exit={engine.proc.poll()}）"
            result["stderr_tail"] = tail(engine.err, 30)
            fail(f"{result['blocked_reason']}\n--- stderr ---\n{tail(engine.err, 30)}")
        result["ready"] = ready
        # stdout 的 READY 可能先于 stderr 的装载横幅到达（两条管道两个线程）：给 stderr 一个冲刷窗口再判定
        time.sleep(1.5)
        while True:
            item = engine.next_line(0.2)
            if item is None:
                break
        banner = [l for l in engine.err if "steer tables" in l]
        result["load_lines"] = banner
        bad = [l for l in engine.err if l.startswith("ERR steer_tables")]
        result["stderr_tail"] = tail(engine.err, 20)
        result["load_ok"] = bool(banner) and not bad
        log(f"dry-run READY={ready}；装载横幅={banner[:1]}")
        if not result["load_ok"]:
            result["blocked"] = True
            result["blocked_reason"] = "方向表未被引擎接受（无装载横幅或出现 ERR steer_tables）"
            fail(result["blocked_reason"])

        # ---- baseline（无 STEER：粘性开关初始为关） ----
        result["rounds"].append(run_round(engine, tokenizer, None, "baseline"))

        # ---- 9 轮注入 ----
        rid = 7000
        for name in DIRS:
            for c in C_VALUES:
                rid += 1
                unit = build_unit(cal, slots[name], c)
                rec = run_round(engine, tokenizer, steer_line(rid, [unit]), f"{name}_c{c}")
                rec.update({"dir": name, "slot": slots[name], "c": c, "alpha_abs": unit["alpha_abs"], "request_id": rid})
                result["rounds"].append(rec)

        # ---- 归零：enabled=false 的 STEER，然后两轮 GEN ----
        rid += 1
        zero = run_round(engine, tokenizer, steer_line(rid, [], enabled=False), "zero_steer")
        zero.update({"dir": None, "slot": None, "c": 0.0, "request_id": rid})
        result["rounds"].append(zero)
        result["rounds"].append(run_round(engine, tokenizer, None, "after_zero_1"))
        result["rounds"].append(run_round(engine, tokenizer, None, "after_zero_2"))
    finally:
        engine.close()
        result["engine_exit"] = engine.proc.returncode
        result["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        result["elapsed_s"] = round(time.time() - T0, 1)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"写入 {OUT}")

    # ---- 归零判据 ----
    zero_audit = [r["audit"] for r in result["rounds"] if r["label"].startswith("after_zero")]
    restored = all(a is None for a in zero_audit)
    log(f"归零验证：after_zero 轮审计行={'无' if restored else '有'}（units 应为 0 / 不注入）")
    print(json.dumps({"restore_ok": restored, "rounds": len(result["rounds"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
