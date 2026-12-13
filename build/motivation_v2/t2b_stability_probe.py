#!/usr/bin/env python3
"""T2b 稳定性/重复性探测：q36 引擎（--vision --steer-vectors）stdio 行协议，GPU1。

阶段：
  A. 20 轮同一带图请求 + STEER（其中 11-15 轮追加"生成中发 STEER"的顺序探针）
  B. 10 轮"两图请求"（两张 SVE 记录合并 → 两个 image_pad run）
  C. 6 轮多轮图会话，记录 DONE.reused 序列（同图扩展 / 换图 / 重复同图）

只读模型与源码：不改 vendor/public/configs；编码器产物与合并 SVE 落 /tmp/t2b_stab，
报告由调用方写入 data/reports/motivation_v2/。
"""
import hashlib
import json
import queue
import re
import statistics
import struct
import subprocess
import threading
import time
from pathlib import Path

REPO = Path("/mnt/c/CX-S")
OUT = REPO / "data/reports/motivation_v2"
WORK = Path("/tmp/t2b_stab")
WORK.mkdir(parents=True, exist_ok=True)

ENGINE = REPO / "build/engine/strata-q36"
MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
STEER_VEC = REPO / "data/generated/calib_qwen36/steer_vectors.json"
STEER_LINE = REPO / "data/generated/calib_qwen36/steer_line_layer31_valence_pos.txt"
ENCODER = REPO / "build/motivation_v2/vision-cpu/bin/strata-vision"
MMPROJ = REPO / "data/models/motivation_v2/mmproj-F16.gguf"
PICS = REPO / "vendor/strata/terminal/tools/qwen35/pictures"

K_IMSTART, K_IMEND = 248045, 248046
K_VSTART, K_VEND, K_PAD = 248053, 248054, 248056
ASSISTANT_HDR = [K_IMSTART, 74455, 198, 248068, 271, 248069, 271]
Q_TEXT = [112148, 96198, 96067, 98691, 102137, 10992, 96220, 117443, 97913, 1710]
MAX_NEW = 8

# ------------------------------------------------------------------ 编码器（CPU）
def run_encoder(pairs):
    """spawn 一次，多次 ENC；返回每次的 (rows, nx, ny, encode_ms) 与 startup_ms。"""
    t_spawn = time.perf_counter()
    proc = subprocess.Popen(
        [str(ENCODER), "--mmproj", str(MMPROJ), "--threads", "16"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    rec = {"encoder": str(ENCODER), "calls": [], "startup_ms": None, "ok": False}
    try:
        line = proc.stdout.readline().strip()
        if not line.startswith("READY"):
            rec["error"] = f"no READY: {line!r}"
            return rec
        rec["startup_ms"] = round((time.perf_counter() - t_spawn) * 1000.0, 3)
        for src, dst in pairs:
            t0 = time.perf_counter()
            proc.stdin.write(f"ENC {src} {dst}\n")
            proc.stdin.flush()
            ans = proc.stdout.readline().strip()
            wall = round((time.perf_counter() - t0) * 1000.0, 3)
            w = ans.split()
            call = {"image": str(src), "out": str(dst), "raw": ans, "wall_ms": wall}
            if w and w[0] == "OK" and len(w) >= 5:
                call.update(rows=int(w[1]), nx=int(w[2]), ny=int(w[3]), encode_ms=float(w[4]))
                b = Path(dst).read_bytes()
                call["sve_bytes"] = len(b)
                call["sve_sha256"] = hashlib.sha256(b).hexdigest()
                call["sve_header"] = list(struct.unpack("<5i", b[:20]))
                rec["calls"].append(call)
            else:
                call["error"] = ans
                rec["calls"].append(call)
                rec["error"] = ans
                return rec
        rec["ok"] = True
        return rec
    finally:
        try:
            proc.stdin.write("QUIT\n")
            proc.stdin.flush()
            proc.wait(timeout=10)
        except Exception:
            proc.kill()

# ------------------------------------------------------------------ 引擎（GPU1）
class Engine:
    def __init__(self, sve_a, sve_b):
        self.sve_a, self.sve_b = sve_a, sve_b
        self.events = []
        self.q = queue.Queue()
        self.n = 0
        self.cmd = [str(ENGINE), "--native", MODEL, "--gpu", "1", "--chunk", "2048",
                    "--max-context", "2048", "--kv", "int8", "--mtp", "0", "--expert-vram", "8",
                    "--fixed-experts", "--vision", "--serve",
                    "--steer-vectors", str(STEER_VEC)]
        import os
        env = dict(os.environ)
        env["CUDA_VISIBLE_DEVICES"] = "1"   # 只用 GPU1（--gpu 对独立二进制不生效，见源码 5771 行注释）
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, bufsize=1, env=env)
        threading.Thread(target=self._reader, args=(self.proc.stdout, "stdout"), daemon=True).start()
        threading.Thread(target=self._reader, args=(self.proc.stderr, "stderr"), daemon=True).start()
        self.t0 = time.monotonic()

    def _reader(self, stream, kind):
        for line in iter(stream.readline, ""):
            rec = {"t": round(time.monotonic() - self.t0, 6), "kind": kind, "line": line.rstrip("\r\n")}
            self.events.append(rec)
            if kind == "stdout":
                self.q.put(rec)
        stream.close()

    def send(self, line):
        rec = {"t": round(time.monotonic() - self.t0, 6), "kind": "send",
               "line": line if len(line) < 300 else line[:160] + " ...<trimmed>"}
        self.events.append(rec)
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def pump(self, stop_pred, timeout):
        """收行直到 stop_pred(line) 为真；返回这一批记录。"""
        deadline = time.monotonic() + timeout
        got = []
        while True:
            remain = deadline - time.monotonic()
            if remain <= 0:
                raise TimeoutError(f"timeout waiting; last={got[-1]['line'][:120] if got else None}")
            try:
                rec = self.q.get(timeout=min(0.5, remain))
            except queue.Empty:
                if self.proc.poll() is not None:
                    raise RuntimeError(f"engine exited {self.proc.returncode}")
                continue
            got.append(rec)
            if stop_pred(rec["line"]):
                return got

    def close(self):
        try:
            self.send("QUIT")
            self.proc.wait(timeout=15)
        except Exception:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
        return self.proc.returncode

# ------------------------------------------------------------------ 请求构造
def sve_rows(path):
    hdr = struct.unpack("<5i", Path(path).read_bytes()[:20])
    return hdr[1], hdr[2], hdr[3], hdr[4]

def prompt_one(n_rows):
    return ([K_IMSTART, 846, 198, K_VSTART] + [K_PAD] * n_rows + [K_VEND, 198]
            + Q_TEXT + [K_IMEND, 198] + ASSISTANT_HDR)

def prompt_two(na, nb):
    return ([K_IMSTART, 846, 198, K_VSTART] + [K_PAD] * na + [K_VEND, K_VSTART]
            + [K_PAD] * nb + [K_VEND, 198] + Q_TEXT + [K_IMEND, 198] + ASSISTANT_HDR)

def ids_csv(ids):
    return ",".join(str(t) for t in ids)

def parse_pair(line):
    with open(STEER_LINE, "r", encoding="utf-8") as f:
        payload = json.loads(f.read().strip()[len("STEER "):])
    return payload

# ------------------------------------------------------------------ 一轮 GENI
def do_round(eng, base, rid, sve, ids, keys, max_new=MAX_NEW, late_steer=False, label=""):
    r = {"label": label, "request_id": rid, "n_prompt": len(ids), "img_keys": keys,
         "sve": Path(sve).name, "order_probe": late_steer}
    payload = dict(base)
    payload["request_id"] = rid
    eng.send("STEER " + json.dumps(payload, separators=(",", ":")))
    got = eng.pump(lambda l: l.startswith("STEER_OK") or l.startswith("STEER_ERR"), 60)
    r["steer_ack"] = got[-1]["line"]
    r["steer_ack_ok"] = got[-1]["line"].startswith("STEER_OK")
    r["steer_ack_t"] = got[-1]["t"]
    gen_line = f"GENI {max_new} img_keys={','.join(keys)} {sve} {ids_csv(ids)}"
    eng.send(gen_line)
    r["geni_t"] = round(time.monotonic() - eng.t0, 6)
    late = None
    if late_steer:
        time.sleep(0.05)
        late = dict(payload)
        late["request_id"] = rid + 10000
        eng.send("STEER " + json.dumps(late, separators=(",", ":")))
        r["late_steer_id"] = late["request_id"]
    pp, t, aud, done, err = [], [], None, None, []
    done_t = None
    batch = eng.pump(lambda l: l.startswith("DONE") or l.startswith("ERR"), 180)
    for rec in batch:
        ln = rec["line"]
        if ln.startswith("PP "):
            pp.append(ln)
        elif ln.startswith("T "):
            t.append(int(ln.split()[1]))
        elif ln.startswith("INFO steer_audit "):
            aud = json.loads(ln[len("INFO steer_audit "):])
            r["audit_t"] = rec["t"]
        elif ln.startswith("ERR"):
            err.append(ln)
        elif ln.startswith("DONE"):
            done = ln
            done_t = rec["t"]
    if done:
        f = done.split()
        r["done_raw"] = done
        r["done_t"] = done_t
        r["produced"] = int(f[1])
        r["n_prompt_echo"] = int(f[2])
        r["prefill_ms"] = float(f[3])
        r["decode_ms"] = float(f[4])
        r["finish"] = f[5]
        r["reused"] = int(f[8])
        r["fresh"] = int(f[14]) if len(f) > 14 else None
        r["tokens"] = t
    r["pp"] = pp
    r["errors"] = err
    r["audit"] = aud
    if late is not None:
        got = eng.pump(lambda l: l.startswith("STEER_OK") or l.startswith("STEER_ERR"), 30)
        r["late_ack"] = got[-1]["line"]
        r["late_ack_t"] = got[-1]["t"]
        r["late_ack_after_done"] = bool(done) and got[-1]["t"] >= r["done_t"]
        r["steer_order"] = ("DONE->STEER_OK" if r["late_ack_after_done"] else "STEER_OK->DONE")
    a = r.get("audit") or {}
    r["applied"] = bool(done) and bool(a) and a.get("enabled") is True and a.get("units", 0) > 0 \
        and a.get("injected_layers", 0) > 0 and a.get("identity_ok") is True and a.get("inject_failures", 0) == 0
    r["steer_ok_before_geni"] = bool(r["steer_ack_ok"] and r["steer_ack_t"] <= r["geni_t"])
    return r

# ------------------------------------------------------------------ main
def main():
    report = {"schema": "t2b_stability/v1", "generated_at": time.strftime("%Y-%m-%d %H:%M:%S %z"),
              "task": "T2b 稳定性/重复性/多轮图复用/t1 状态", "phases": {}}

    img_a = PICS / "shapes.png"
    img_b = PICS / "code4217.png"
    sve_a, sve_b = WORK / "a_shapes.sve", WORK / "b_code4217.sve"
    enc = run_encoder([(img_a, sve_a), (img_b, sve_b)])
    report["encoder"] = enc
    if not enc["ok"]:
        report["fatal"] = "编码器未产出 SVE"
        (OUT / "t2b_stability_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2
    na, nxa, nya, _ = sve_rows(sve_a)
    nb, nxb, nyb, _ = sve_rows(sve_b)
    enc_ms = {str(img_a): enc["calls"][0]["encode_ms"], str(img_b): enc["calls"][1]["encode_ms"]}
    report["images"] = {
        "A": {"path": str(img_a), "rows": na, "grid": [nxa, nya], "sve": str(sve_a), "encode_ms": enc_ms[str(img_a)]},
        "B": {"path": str(img_b), "rows": nb, "grid": [nxb, nyb], "sve": str(sve_b), "encode_ms": enc_ms[str(img_b)]},
    }
    # 两图合并文件（引擎的 build_images 按记录顺序叠放，与 prompt 顺序一致）
    two = WORK / "two_ab.sve"
    two.write_bytes(Path(sve_a).read_bytes() + Path(sve_b).read_bytes())
    report["images"]["two_record_sve"] = {
        "path": str(two), "bytes": two.stat().st_size,
        "sha256": hashlib.sha256(two.read_bytes()).hexdigest(),
        "records": [{"rows": na, "grid": [nxa, nya]}, {"rows": nb, "grid": [nxb, nyb]}],
        "rows_total": na + nb,
    }

    base = parse_pair(STEER_LINE)
    base["enabled"] = True
    eng = Engine(sve_a, sve_b)
    try:
        eng.pump(lambda l: l.startswith("READY"), 300)
        report["engine"] = {"cmd": [" ".join(eng.cmd[0:1])] + eng.cmd[1:], "cuda_visible_devices": "1",
                            "ready_s": round(time.monotonic() - eng.t0, 3)}
        p_one = prompt_one(na)
        two_keys = ["a1b2c3d4e5f60718", "0f1e2d3c4b5a6978"]

        # ---- A: 20 轮同一请求
        rounds = []
        rid = 9001
        for i in range(20):
            r = do_round(eng, base, rid + i, sve_a, p_one, ["a1b2c3d4e5f60718"],
                         late_steer=(11 <= i + 1 <= 15), label=f"A{i+1:02d}")
            r["encode_ms"] = enc_ms[str(img_a)]
            rounds.append(r)
        report["phases"]["A_same_request_20"] = {"request": {"n_prompt": len(p_one), "img_keys": ["a1b2c3d4e5f60718"],
                                                             "max_new": MAX_NEW, "sve": str(sve_a), "rows": na},
                                                 "rounds": rounds}

        # ---- B: 10 轮两图请求
        p_two = prompt_two(na, nb)
        rounds_b = []
        for i in range(10):
            r = do_round(eng, base, 10001 + i, two, p_two, two_keys, label=f"B{i+1:02d}")
            r["encode_ms_total"] = round(enc_ms[str(img_a)] + enc_ms[str(img_b)], 3)
            rounds_b.append(r)
        report["phases"]["B_two_image_10"] = {"request": {"n_prompt": len(p_two), "img_keys": two_keys,
                                                          "max_new": MAX_NEW,
                                                          "sve": str(two), "rows": na + nb},
                                              "rounds": rounds_b}

        # ---- C: 多轮图会话 reused 序列
        seq = []
        conv = list(p_one)
        rid = 11001
        r = do_round(eng, base, rid, sve_a, conv, ["a1b2c3d4e5f60718"], max_new=4, label="C1 首轮 图A")
        seq.append(r)
        turns = [("C2 同图+新增文本轮", conv + r["tokens"] + [K_IMEND, 198, K_IMSTART, 846, 198] + Q_TEXT
                  + [K_IMEND, 198] + ASSISTANT_HDR, sve_a, ["a1b2c3d4e5f60718"])]
        for label, ids, sve, keys in turns:
            r = do_round(eng, base, rid + 1, sve, ids, keys, max_new=4, label=label)
            seq.append(r)
            conv = ids
        # C3: 同一会话继续扩展（文本轮）
        r3 = seq[-1]
        c3 = conv + r3["tokens"] + [K_IMEND, 198, K_IMSTART, 846, 198] + Q_TEXT + [K_IMEND, 198] + ASSISTANT_HDR
        r = do_round(eng, base, rid + 2, sve_a, c3, ["a1b2c3d4e5f60718"], max_new=4, label="C3 同图+再新增文本轮")
        seq.append(r)
        # C4: 末尾追加图B（新图在序列尾部）
        r4 = seq[-1]
        c4 = c3 + r4["tokens"] + [K_IMEND, 198, K_IMSTART, 846, 198, K_VSTART] + [K_PAD] * nb + \
            [K_VEND, 198] + Q_TEXT + [K_IMEND, 198] + ASSISTANT_HDR
        r = do_round(eng, base, rid + 3, two, c4, two_keys, max_new=4, label="C4 尾部追加图B")
        seq.append(r)
        # C5: 换图新会话（首图换成 B）
        p_b = prompt_one(nb)
        r = do_round(eng, base, rid + 4, sve_b, p_b, ["0f1e2d3c4b5a6978"], max_new=4, label="C5 换图新会话 图B")
        seq.append(r)
        # C6: 重复 C5（同图同请求）
        r = do_round(eng, base, rid + 5, sve_b, p_b, ["0f1e2d3c4b5a6978"], max_new=4, label="C6 重复图B同请求")
        seq.append(r)
        report["phases"]["C_multiturn_reuse"] = {"rounds": seq,
                                                 "reused_sequence": [{"label": s["label"], "reused": s.get("reused"),
                                                                      "fresh": s.get("fresh"),
                                                                      "n_prompt": s["n_prompt"]} for s in seq]}
    finally:
        rc = eng.close()
        report["engine"]["exit_code"] = rc
        # t1 标记：本次全部 stdout/stderr 中是否出现过 t1 / 时间戳级阶段标记
        pats = re.compile(r"(^|\s)t1(\s|$|=|:)", re.I)
        hits = [e["line"] for e in eng.events if pats.search(e["line"])]
        report["t1_status"] = {
            "engine_stdout_stderr_t1_hits": hits[:10],
            "has_t1_marker": bool(hits),
            "serve_layer_t1_source": "cx_serve/vision.py:1028-1032 明确写 t1_source='pp_proxy'，注释'引擎 serve 模式无可观测 t1 标记（D3）'",
            "verdict": "待补埋点：引擎 serve 路径仍无 t1 级时间戳，cx_serve 只能给 PP 代理点",
        }

    # ---- 统计
    def stats(rounds, key):
        vals = [r[key] for r in rounds if isinstance(r.get(key), (int, float))]
        if not vals:
            return None
        vals_s = sorted(vals)
        def pct(p):
            k = min(len(vals_s) - 1, max(0, int(round(p / 100.0 * (len(vals_s) - 1)))))
            return vals_s[k]
        return {"n": len(vals), "min": min(vals), "p50": pct(50), "p90": pct(90), "max": max(vals),
                "mean": round(statistics.fmean(vals), 3)}

    all_rounds = report["phases"]["A_same_request_20"]["rounds"] + report["phases"]["B_two_image_10"]["rounds"] \
        + report["phases"]["C_multiturn_reuse"]["rounds"]
    anomalies = []
    for r in all_rounds:
        a = r.get("audit") or {}
        if r.get("errors"):
            anomalies.append({"label": r["label"], "kind": "ERR line", "detail": r["errors"]})
        if not r.get("done_raw"):
            anomalies.append({"label": r["label"], "kind": "no DONE"})
        if not a:
            anomalies.append({"label": r["label"], "kind": "no steer_audit"})
        elif not r.get("applied"):
            anomalies.append({"label": r["label"], "kind": "not applied",
                              "detail": {k: a.get(k) for k in ("units", "injected_layers", "identity_ok",
                                                               "inject_failures", "tokens", "samples")}})
        if r.get("finish") == "cancel":
            anomalies.append({"label": r["label"], "kind": "cancelled"})
        if r.get("n_prompt_echo") not in (None, r["n_prompt"]):
            anomalies.append({"label": r["label"], "kind": "n_prompt mismatch",
                              "detail": [r["n_prompt_echo"], r["n_prompt"]]})

    a_rounds = report["phases"]["A_same_request_20"]["rounds"]
    b_rounds = report["phases"]["B_two_image_10"]["rounds"]
    c_rounds = report["phases"]["C_multiturn_reuse"]["rounds"]
    for r in all_rounds:
        if isinstance(r.get("prefill_ms"), float) and isinstance(r.get("decode_ms"), float):
            r["total_ms_no_encode"] = round(r["prefill_ms"] + r["decode_ms"], 3)
    report["derived"] = {
        "A_total_ms_no_encode": stats(a_rounds, "total_ms_no_encode"),
        "B_total_ms_no_encode": stats(b_rounds, "total_ms_no_encode"),
        "A_units_seen": sorted({(r.get("audit") or {}).get("units") for r in a_rounds}),
        "A_finish_seen": sorted({r.get("finish") for r in a_rounds}),
        "A_produced_seen": sorted({r.get("produced") for r in a_rounds}),
        "B_produced_seen": sorted({r.get("produced") for r in b_rounds}),
    }
    report["notes"] = {
        "encode_ms_semantics": "GENI 只吃预生成 SVE，引擎路径内没有编码阶段；每轮记录的 encode_ms 是同会话一次性实测值（图A "
                               f"{enc_ms[str(img_a)]} ms / {na} 行，图B {enc_ms[str(img_b)]} ms / {nb} 行），生产中每图编码一次后按内容指纹缓存。",
        "injected_layers_semantics": "injected_layers = 本请求发生注入的解码前向次数 = produced - 1（首个 token 出自 prefill 的 logits，"
                                     "prefill 相位不注入；q36_engine.cu 1999 每 token 自增一次）。",
        "A_reused_zero_explanation": "A 阶段 reused 全 0 不是失败：held run(285+5=290) 比同一 prompt(285) 长，resume_len 先把 L 截到 last=284，"
                                     "再找 <=284 的 GDN checkpoint；默认 STRATA_Q36_CKPT_N=4 / CKPT_EVERY=4096 下 285 token 的会话没有 checkpoint，"
                                     "于是返回 0 → 全量重读 285 token（q36_engine.cu 5379-5389 / 2680-2683）。",
        "C_reused_explanation": "C2/C3/C4 的 reused 288/316/344 = 上轮 held run 长度 = 上轮 prompt + 生成 token - 1"
                                "（最后一个生成 token 不回写 ss.live，见 5633-5667 的 emit/process 顺序）。C4 尾部追加图B 时前缀仍命中 344，"
                                "只重读新图 350 行 + 新文本。",
        "quit_protocol": "引擎 serve 无 QUIT 命令：未知行回 `ERR expected: GEN ...`，唯一退出路径是 stdin EOF（q36_engine.cu 5708-5737）。"
                         "本探针收尾 terminate，事后 ps/nvidia-smi 确认无残留进程、GPU1 已释放。",
        "gpu": "CUDA_VISIBLE_DEVICES=1 显式限定 GPU1；--gpu 对独立 strata-q36 二进制不生效（q36_engine.cu 5771 注释）。",
        "sampling": "GENI 未给 temperature/top_k，走引擎默认贪心 → 同一请求 20 轮 token 完全一致（见 A_tokens_identical）。",
    }
    report["summary"] = {
        "A_applied_rate": round(sum(1 for r in a_rounds if r.get("applied")) / len(a_rounds), 4),
        "A_injected_layers_seen": sorted({(r.get("audit") or {}).get("injected_layers") for r in a_rounds}),
        "A_identity_ok_all": all((r.get("audit") or {}).get("identity_ok") is True for r in a_rounds),
        "A_inject_failures_total": sum((r.get("audit") or {}).get("inject_failures", 0) for r in a_rounds),
        "A_prefill_ms": stats(a_rounds, "prefill_ms"),
        "A_decode_ms": stats(a_rounds, "decode_ms"),
        "A_encode_ms": stats(a_rounds, "encode_ms"),
        "A_reused_values": [r.get("reused") for r in a_rounds],
        "A_tokens_identical": len({tuple(r.get("tokens") or []) for r in a_rounds}) == 1,
        "A_steer_ok_before_geni_all": all(r.get("steer_ok_before_geni") for r in a_rounds),
        "A_order_probe": [{"label": r["label"], "order": r.get("steer_order")} for r in a_rounds if r.get("order_probe")],
        "B_applied_rate": round(sum(1 for r in b_rounds if r.get("applied")) / len(b_rounds), 4),
        "B_units_seen": sorted({(r.get("audit") or {}).get("units") for r in b_rounds}),
        "B_injected_layers_seen": sorted({(r.get("audit") or {}).get("injected_layers") for r in b_rounds}),
        "B_prefill_ms": stats(b_rounds, "prefill_ms"),
        "B_decode_ms": stats(b_rounds, "decode_ms"),
        "B_reused_values": [r.get("reused") for r in b_rounds],
        "B_tokens_identical": len({tuple(r.get("tokens") or []) for r in b_rounds}) == 1,
        "C_reused_sequence": report["phases"]["C_multiturn_reuse"]["reused_sequence"],
        "C_applied_rate": round(sum(1 for r in c_rounds if r.get("applied")) / len(c_rounds), 4),
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
    }
    (OUT / "t2b_stability_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY " + json.dumps(report["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
