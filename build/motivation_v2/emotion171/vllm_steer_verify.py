#!/usr/bin/env python3
"""vLLM 注入插件 parity 验证（vllm-steer-injection T5 / REQ-8）。

分两阶段（都在 WSL 内用 `/opt/vv/bin/python` 运行；两阶段不可同时占 GPU）：

  --stage vllm   : 加载 W4A16 vLLM（TP=2），跑 (a) 禁用确定性 / (b) c=0.31 审计 /
                   (c) 强 c=1.0 clamp / (e) 正向 diag / (d) 反向 diag；写工作目录产物与 part 结果；
  --stage strata : 停掉 vLLM 后单独起 strata-q36（加载同一 W4A16 表），同 units 同 prompt 跑 (f) 协议对拍；
                   合并两阶段结果 → `vllm_steer_verify.json` + `.md`。

判据见 `.trae/specs/vllm-steer-injection/spec.md` REQ-8；任何 FAIL 如实记录，不改写为 PASS。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
GEN = ROOT / "data" / "generated" / "emotion171"
ETESTS = ROOT / "data" / "reports" / "motivation_v2" / "etests"
DEFAULT_OUT = ETESTS / "vllm_steer_verify.json"
DEFAULT_WORK = ETESTS / "vllm_steer_verify_work"
CALIB = GEN / "vllm_w4a16_calib" / "calib.json"
TABLE = GEN / "option4" / "steer_vectors_loadable_full106_contrast_multi_vllm_w4a16.json"
PROMPT = "请用一句话描述你此刻的心情。"
LAYERS = (9, 14, 19, 24, 29)
LAYER_GROUP = {"GDN": 0, "QSA": 1}
MODEL = "/root/models/Qwen3.6-35B-A3B-W4A16"
TOKENIZER = "/mnt/c/CX-S/data/models/tokenizer_qwen36"
STRATA_BIN = "./build/engine/strata-q36"
STRATA_MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
MAX_NEW = 64
AUDIT_MAX_TOKENS = 1024
_RID_SUFFIX = re.compile(r"^(.*)-[0-9a-f]{8}$")

T0 = time.time()


def log(msg: str) -> None:
    """带时间戳/耗时日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time() - T0:.1f}s)", flush=True)


def err(msg: str) -> None:
    """错误日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} ({time.time() - T0:.1f}s)", file=sys.stderr, flush=True)


def sha256_file(p: Path) -> str:
    """文件 sha256。"""
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def norm_rid(rid: str) -> str:
    """去掉 vLLM 内部 8 位 hex 后缀。"""
    m = _RID_SUFFIX.match(str(rid))
    return m.group(1) if m else str(rid)


def safe_name(rid: str) -> str:
    """文件名安全化（与插件一致）。"""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", rid) or "req"


def write_json_atomic(path: Path, doc) -> None:
    """原子写 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_calib() -> dict:
    """读取 W4A16 calib。"""
    return json.loads(CALIB.read_text(encoding="utf-8"))


def build_units(calib: dict, c: float, slot: int = 0, layers: tuple[int, ...] = LAYERS) -> list[dict]:
    """按 REQ-2b 构造 5 层 units（float32 语义；strata STEER 行与插件 spec 共用）。"""
    from vllm_steer_ref import build_unit_f32

    units = []
    for L in layers:
        u = build_unit_f32(calib["layers"][str(L)], L, slot, c)
        u["layer_group"] = LAYER_GROUP[calib["layers"][str(L)].get("layer_group", "GDN")]
        units.append(u)
    return units


def make_spec(units: list[dict], enabled: bool = True) -> dict:
    """构造插件 spec 文档（带 nonce，避免内容相同但状态需刷新）。"""
    return {
        "v": 1, "nonce": time.time_ns(), "enabled": bool(enabled), "table": str(TABLE),
        "epsilon": [0.05, 0.07], "tau": 0.0, "omega": 1.0,
        "audit": {"enabled": True, "max_units": 64, "max_tokens": AUDIT_MAX_TOKENS},
        "units": units if enabled else [],
    }


def write_spec(spec_path: Path, doc: dict) -> None:
    """原子写 spec 文件（插件按内容 sha 重载）。"""
    write_json_atomic(spec_path, doc)


def clean_dir(d: Path, pattern: str = "*") -> None:
    """清空目录中的匹配文件。"""
    if d.is_dir():
        for f in d.glob(pattern):
            if f.is_file():
                f.unlink()


def find_audit(audit_dir: Path, req_id: str) -> dict | None:
    """读取某请求的审计 JSON（按归一化 req_id）。"""
    for name in (f"{safe_name(norm_rid(req_id))}.json", f"{safe_name(req_id)}.json"):
        p = audit_dir / name
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def wait_audit(audit_dir: Path, req_id: str, timeout: float = 30.0) -> dict | None:
    """轮询等待审计 JSON 落盘（完成步可能在 generate 返回后由 EngineCore 异步执行）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        a = find_audit(audit_dir, req_id)
        if a is not None:
            return a
        time.sleep(0.1)
    return None


def list_json_files(d: Path) -> list[Path]:
    """列出目录下 json 文件（按名字排序）。"""
    return sorted([p for p in d.glob("*.json") if p.is_file()]) if d.is_dir() else []


def _read_speculative_config(llm) -> object:
    """尽力读取引擎实际 speculative_config。"""
    cands = [
        lambda: llm.llm_engine.vllm_config.speculative_config,
        lambda: llm.llm_engine.engine_core.engine_core.vllm_config.speculative_config,
        lambda: llm.vllm_config.speculative_config,
    ]
    for fn in cands:
        try:
            v = fn()
            return None if v is None else repr(v)
        except Exception:  # noqa: BLE001
            continue
    return "unreadable"


# ------------------------------------------------------------------------------------------- vLLM stage
def stage_vllm(args: argparse.Namespace) -> dict:
    """W4A16 vLLM 阶段：(a)/(b)/(c)/(e)/(d)。"""
    work = args.work.resolve()
    spec_path = work / "spec.json"
    audit_dir = work / "audit"
    diag_dir = work / "diag"
    state_dir = work / "state"
    for d in (audit_dir, diag_dir, state_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    write_spec(spec_path, make_spec([], enabled=False))
    os.environ["CXS_STEER_SPEC"] = str(spec_path)
    os.environ["CXS_STEER_AUDIT_DIR"] = str(audit_dir)
    os.environ["CXS_STEER_DIAG"] = str(diag_dir)
    os.environ["CXS_STEER_STATE_DIR"] = str(state_dir)
    for k in ("CXS_STEER_CAPTURE_DIR", "CXS_STEER_CAPTURE_LAYERS"):
        os.environ.pop(k, None)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("VLLM_USE_FLASHINFER_SAMPLER", "0")

    from transformers import AutoTokenizer
    from vllm import LLM, SamplingParams

    from vllm_steer_ref import steer_step_f32

    calib = load_calib()
    tok = AutoTokenizer.from_pretrained(TOKENIZER)
    prompt_ids = tok.encode(PROMPT, add_special_tokens=False)
    llm_kwargs = {
        "model": MODEL, "tokenizer": TOKENIZER, "tensor_parallel_size": args.tp, "dtype": "auto",
        "max_model_len": 2048, "gpu_memory_utilization": args.gpu_util, "enforce_eager": True,
        "trust_remote_code": True, "language_model_only": True, "kv_cache_dtype": args.kv_dtype,
        "max_num_seqs": 256, "max_num_batched_tokens": 8192, "enable_prefix_caching": False,
        "disable_log_stats": True, "seed": 0,
    }
    log(f"building LLM (tp={args.tp}, kv={args.kv_dtype}) ...")
    t_load = time.time()
    llm = LLM(**llm_kwargs)
    load_s = time.time() - t_load
    spec_cfg = _read_speculative_config(llm)
    spec_ok = spec_cfg is None or spec_cfg == "None"
    log(f"LLM ready in {load_s:.1f}s; speculative_config={spec_cfg!r}")

    state_files = []
    for p in sorted(state_dir.glob("state_pid*.json")):
        try:
            state_files.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            continue
    fused_vals = sorted({s.get("fused_allreduce_norm") for s in state_files})
    meta = {
        "vllm_version": next((s.get("vllm_version") for s in state_files), None),
        "speculative_config": spec_cfg, "speculative_ok": bool(spec_ok),
        "enforce_eager": True, "kv_cache_dtype": args.kv_dtype, "tp": args.tp,
        "load_s": round(load_s, 1), "llm_kwargs": {k: v for k, v in llm_kwargs.items() if k != "tokenizer"},
        "fused_allreduce_norm": fused_vals, "n_state_files": len(state_files),
        "prompt": PROMPT, "prompt_ids_len": len(prompt_ids), "max_new": MAX_NEW,
        "table_sha256": sha256_file(TABLE), "calib_sha256": sha256_file(CALIB),
        "audit_max_tokens": AUDIT_MAX_TOKENS,
    }
    tests: dict[str, dict] = {}

    def gen(prompt_ids_local: list[int], max_tokens: int) -> tuple[list[int], list[str], list[str]]:
        """单请求 greedy 生成；返回 (token_ids, output_text, request_ids)。"""
        sp = SamplingParams(max_tokens=max_tokens, temperature=0.0, seed=0)
        outs = llm.generate([{"prompt_token_ids": prompt_ids_local}], sp, use_tqdm=False)
        o = outs[0]
        return [int(x) for x in o.outputs[0].token_ids], o.outputs[0].text, [str(o.request_id)]

    # ---- (a) 禁用确定性 ----
    write_spec(spec_path, make_spec([], enabled=False))
    clean_dir(audit_dir, "*.json")
    toks1, txt1, r1 = gen(prompt_ids, MAX_NEW)
    toks2, txt2, r2 = gen(prompt_ids, MAX_NEW)
    audit_files_a = [p.name for p in list_json_files(audit_dir)]
    tests["a_disabled_determinism"] = {
        "desc": "无注入（enabled=false）两次 greedy 逐 token 一致，且不产生审计文件",
        "equal_tokens": toks1 == toks2, "n_tokens": len(toks1),
        "audit_files_written": audit_files_a,
        "verdict": "PASS" if (toks1 == toks2 and len(audit_files_a) == 0) else "FAIL",
        "tokens": toks1, "text": txt1, "request_ids": r1,
    }
    log(f"(a) equal={toks1 == toks2} n={len(toks1)} audit_files={len(audit_files_a)}")

    # ---- (b) c=0.31 审计 ----
    units_b = build_units(calib, 0.31)
    write_spec(spec_path, make_spec(units_b, enabled=True))
    clean_dir(audit_dir, "*.json")
    toks_b, txt_b, rb = gen(prompt_ids, MAX_NEW)
    aud_b = wait_audit(audit_dir, rb[0])
    b_ok = bool(
        aud_b is not None and aud_b.get("enabled") is True and aud_b.get("units") == 5
        and aud_b.get("loaded_dirs") == 1 and aud_b.get("identity_ok") is True
        and int(aud_b.get("inject_failures", -1)) == 0 and int(aud_b.get("clamp_hit_both", -1)) == 0
        and aud_b.get("audit_truncated") is False
        and int(aud_b.get("injected_layers", 0)) > 0 and int(aud_b.get("injected_layers", 0)) % 5 == 0
        and int(aud_b.get("samples", -1)) == min(int(aud_b.get("tokens", 0)), AUDIT_MAX_TOKENS) * 5
    )
    tests["b_c031_audit"] = {
        "desc": "c=0.31（slot 0 / full106 multi / 非 B5 条件）：审计 identity_ok/inject_failures/clamp/计数",
        "audit": aud_b, "verdict": "PASS" if b_ok else "FAIL",
        "tokens": toks_b, "text": txt_b, "same_as_baseline": toks_b == toks1,
    }
    log(f"(b) audit={json.dumps(aud_b, ensure_ascii=False) if aud_b else None}")

    # ---- (c) 强 c=1.0 clamp 边界 ----
    units_c = build_units(calib, 1.0)
    write_spec(spec_path, make_spec(units_c, enabled=True))
    clean_dir(audit_dir, "*.json")
    toks_c, txt_c, rc = gen(prompt_ids, MAX_NEW)
    aud_c = wait_audit(audit_dir, rc[0])
    c_ok = bool(
        aud_c is not None and aud_c.get("identity_ok") is True
        and int(aud_c.get("clamp_hit_both", 0)) > 0 and int(aud_c.get("inject_failures", -1)) == 0
    )
    tests["c_c1_clamp"] = {
        "desc": "强 c=1.0（α/σ>3）：应触发 clamp（clamp_hit_both>0）且 identity_ok=true",
        "audit": aud_c, "verdict": "PASS" if c_ok else "FAIL",
        "n_tokens": len(toks_c), "text": txt_c[:200],
    }
    log(f"(c) clamp={aud_c.get('clamp_hit_both') if aud_c else None} identity={aud_c.get('identity_ok') if aud_c else None}")

    # ---- (e) 正向 diag ----
    def run_diag(tag: str, units_diag: list[dict]) -> tuple[list[dict], dict | None]:
        """跑一次 max_tokens=1（仅 1 次 prefill forward 进 diag）并解析 5 层 diag 文件。"""
        clean_dir(diag_dir, "*.json")
        clean_dir(audit_dir, "*.json")
        write_spec(spec_path, make_spec(units_diag, enabled=True))
        toks, txt, rids = gen(prompt_ids, 1)
        aud = wait_audit(audit_dir, rids[0])
        files = list_json_files(diag_dir)
        recs = []
        seqs = []
        for p in files:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("layer") in LAYERS:
                recs.append(d)
                seqs.append(int(d.get("seq", -1)))
        if seqs:
            # 只保留最早 seq 的一批（第一次 prefill forward）
            keep_seq = min(seqs)
            recs = [r for r in recs if int(r.get("seq", -1)) == keep_seq]
        log(f"diag[{tag}]: files={len(files)} kept_layers={sorted(r.get('layer') for r in recs)}")
        return recs, aud

    units_e = build_units(calib, 0.31)
    recs_e, aud_e = run_diag("e", units_e)
    rows_e = []
    for r in sorted(recs_e, key=lambda x: x["layer"]):
        layer = int(r["layer"])
        u_meta = [u for u in units_e if int(u["layer"]) == layer]
        v = np.asarray(r["V"], dtype=np.float32)
        axis = np.asarray(r["axis"], dtype=np.float32)
        for row in r["rows"]:
            h = np.asarray(row["h"], dtype=np.float32)[None, :]
            dh_act = np.asarray(row["dh_act"], dtype=np.float32)
            lam_y_diag = np.asarray(row["lamY"], dtype=np.float32)
            h_ref, det_ref = steer_step_f32(
                h, v, axis, u_meta, epsilon=0.05, tau=0.0, omega=1.0,
            )
            dh_ref = (h_ref - h)[0]
            cos_ref = float(np.dot(dh_ref, lam_y_diag) / max(np.linalg.norm(dh_ref) * np.linalg.norm(lam_y_diag), 1e-12))
            rel_ref = float(np.linalg.norm(dh_ref - lam_y_diag) / max(np.linalg.norm(lam_y_diag), 1e-12))
            cos_act = float(np.dot(dh_act, lam_y_diag) / max(np.linalg.norm(dh_act) * np.linalg.norm(lam_y_diag), 1e-12))
            rel_act = float(np.linalg.norm(dh_act - lam_y_diag) / max(np.linalg.norm(lam_y_diag), 1e-12))
            rows_e.append({
                "layer": layer, "row": row["row"],
                "cos_ref_vs_diag": cos_ref, "rel_ref_vs_diag": rel_ref,
                "cos_act_vs_lamY": cos_act, "rel_act_vs_lamY": rel_act,
                "norm_lamY": float(np.linalg.norm(lam_y_diag)),
                "norm_dh_act": float(np.linalg.norm(dh_act)),
                "s": row.get("s"), "lam": row.get("lam"), "delta": row.get("delta"),
            })
    e_ok = bool(
        len(rows_e) >= 3
        and all(x["cos_act_vs_lamY"] >= 0.995 and x["rel_act_vs_lamY"] <= 0.10 for x in rows_e)
        and all(x["cos_ref_vs_diag"] >= 0.9999 and x["rel_ref_vs_diag"] <= 1e-3 for x in rows_e)
    )
    tests["e_diag_forward"] = {
        "desc": "c=+0.31 diag：Δh_act vs λY（cos≥0.995, rel≤0.10）；torch 实现 vs numpy 参考（cos≥0.9999, rel≤1e-3）",
        "rows": rows_e, "verdict": "PASS" if e_ok else "FAIL", "audit": aud_e,
    }
    log(f"(e) rows={len(rows_e)} verdict={'PASS' if e_ok else 'FAIL'} "
        f"min_cos_act={min([x['cos_act_vs_lamY'] for x in rows_e], default=None)} "
        f"max_rel_act={max([x['rel_act_vs_lamY'] for x in rows_e], default=None)}")

    # ---- (d) 反向 diag ----
    units_d = build_units(calib, -0.31)
    recs_d, aud_d = run_diag("d", units_d)
    dots_d = []
    for r in sorted(recs_d, key=lambda x: x["layer"]):
        layer = int(r["layer"])
        v0 = np.asarray(r["V"], dtype=np.float32)[0]
        for row in r["rows"]:
            dh_act = np.asarray(row["dh_act"], dtype=np.float32)
            dots_d.append({
                "layer": layer, "row": row["row"],
                "dot_dh_v": float(np.dot(dh_act, v0)),
                "val": float(np.linalg.norm(dh_act)),
            })
    d_ok = bool(len(dots_d) >= 3 and all(x["dot_dh_v"] < 0 for x in dots_d))
    tests["d_diag_reverse"] = {
        "desc": "c=−0.31（alpha_abs<0）diag：实测 dot(Δh, v_j) < 0（全部抽样层×token）",
        "dots": dots_d, "verdict": "PASS" if d_ok else "FAIL", "audit": aud_d,
    }
    log(f"(d) n={len(dots_d)} all_neg={all(x['dot_dh_v'] < 0 for x in dots_d)} verdict={'PASS' if d_ok else 'FAIL'}")

    return {
        "task": "vllm_steer_verify vLLM stage (T5)",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "meta": meta, "tests": tests,
    }


# ------------------------------------------------------------------------------------------- strata stage
class Engine:
    """`strata-q36 --serve` 行协议客户端（与 t7_inject.Engine 同形，最小实现）。"""

    def __init__(self, argv: str) -> None:
        """启动引擎子进程并起读写线程。"""
        self.q: queue.Queue[tuple[str, str]] = queue.Queue()
        self.proc = subprocess.Popen(
            ["bash", "-lc", argv], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, cwd=str(ROOT),
        )
        self.out: list[str] = []
        self.err: list[str] = []
        for pipe, kind in ((self.proc.stdout, "out"), (self.proc.stderr, "err")):
            assert pipe is not None
            threading.Thread(target=self._pump, args=(pipe, kind), daemon=True).start()

    def _pump(self, pipe, kind: str) -> None:
        for raw in pipe:
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            (self.out if kind == "out" else self.err).append(line)
            self.q.put((kind, line))

    def send(self, line: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def next_line(self, timeout: float) -> tuple[str, str] | None:
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self) -> None:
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


def _run_strata_once(argv: str, units: list[dict], prompt_ids: list[int]) -> dict:
    """起 strata-q36 跑一次 STEER+GEN，返回 ack/audit/tokens/text。"""
    eng = Engine(argv)
    rec: dict = {"ready": None, "ack": None, "audit": None, "tokens": [], "text": "", "error": None}
    try:
        deadline = time.time() + 900
        while time.time() < deadline:
            it = eng.next_line(5.0)
            if it is None:
                if eng.proc.poll() is not None and eng.q.empty():
                    break
                continue
            _, line = it
            if line.startswith("READY "):
                rec["ready"] = line
                break
        if rec["ready"] is None:
            rec["error"] = "no READY; stderr=" + "\n".join(eng.err[-12:])
            return rec
        steer_body = {
            "v": 1, "request_id": 9001, "enabled": True, "n_streams": 1, "hidden": 2048,
            "epsilon": [0.05, 0.07], "units": units,
            "audit": {"enabled": True, "max_units": 64, "max_tokens": AUDIT_MAX_TOKENS},
        }
        eng.send("STEER " + json.dumps(steer_body, separators=(",", ":")))
        ack_deadline = time.time() + 180
        while time.time() < ack_deadline:
            it = eng.next_line(5.0)
            if it is None:
                rec["error"] = "no STEER_OK; stderr=" + "\n".join(eng.err[-12:])
                return rec
            _, line = it
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                rec["ack"] = line
                break
        if rec["ack"] is None or rec["ack"].startswith("STEER_ERR"):
            rec["error"] = f"steer rejected: {rec['ack']}"
            return rec
        eng.send(f"GEN {MAX_NEW} temperature=0 seed=0 " + ",".join(str(i) for i in prompt_ids))
        while True:
            it = eng.next_line(600.0)
            if it is None:
                rec["error"] = "GEN timeout; stderr=" + "\n".join(eng.err[-12:])
                return rec
            _, line = it
            if line.startswith("T "):
                rec["tokens"].append(int(line[2:]))
            elif line.startswith("INFO steer_audit "):
                rec["audit"] = json.loads(line[len("INFO steer_audit "):])
            elif line.startswith("DONE "):
                break
            elif line.startswith("ERR "):
                rec["error"] = f"GEN error: {line}"
                return rec
        return rec
    finally:
        # 归零（若有 STEER_OK）
        try:
            eng.send("STEER " + json.dumps({"v": 1, "request_id": 9002, "enabled": False, "n_streams": 1,
                                            "hidden": 2048, "epsilon": [0.05, 0.07], "units": []},
                                           separators=(",", ":")))
        except Exception:  # noqa: BLE001
            pass
        eng.close()


def stage_strata(args: argparse.Namespace, out_path: Path) -> dict:
    """strata 阶段：(f) 跨引擎协议对拍，合并到结果 JSON 并写 md。"""
    prev = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() else {}
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    from transformers import AutoTokenizer

    calib = load_calib()
    tok = AutoTokenizer.from_pretrained(TOKENIZER)
    prompt_ids = tok.encode(PROMPT, add_special_tokens=False)
    units = build_units(calib, 0.31)
    table_wsl = "/mnt/c/CX-S/" + str(TABLE.relative_to(ROOT)).replace("\\", "/")
    argv = (
        f"cd /mnt/c/CX-S && CUDA_VISIBLE_DEVICES={args.gpu} exec {STRATA_BIN} "
        f"--native {STRATA_MODEL} --steer-vectors {table_wsl} "
        f"--max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --fixed-experts --serve"
    )
    log(f"strata stage: starting engine on GPU{args.gpu} ...")
    rec = _run_strata_once(argv, units, prompt_ids)
    audit_v = (prev.get("tests", {}).get("b_c031_audit") or {}).get("audit") or {}
    audit_s = rec.get("audit") or {}
    fields = ("units", "loaded_dirs", "identity_ok", "inject_failures", "audit_truncated")
    match = {f: (audit_v.get(f) == audit_s.get(f)) for f in fields}
    f_ok = bool(
        rec.get("error") is None and audit_s
        and all(match.values())
        and audit_s.get("units") == 5 and audit_s.get("identity_ok") is True
        and int(audit_s.get("inject_failures", -1)) == 0
    )
    tests = prev.setdefault("tests", {})
    tests["f_cross_engine_protocol"] = {
        "desc": "同 W4A16 表/同 units/同 prompt/同 audit.max_tokens=1024：仅比对结构不变量（不比对文本；clamp 仅诊断）",
        "verdict": "PASS" if f_ok else "FAIL",
        "strata": {
            "engine_argv": argv, "gpu": args.gpu, "ready": rec.get("ready"),
            "ack": rec.get("ack"), "audit": audit_s, "n_tokens": len(rec.get("tokens", [])),
            "error": rec.get("error"),
        },
        "vllm_audit_b": audit_v,
        "structural_match": match,
        "clamp_diagnostic": {
            "vllm_clamp_hit_both": audit_v.get("clamp_hit_both"),
            "strata_clamp_hit_both": audit_s.get("clamp_hit_both"),
        },
    }
    log(f"(f) verdict={'PASS' if f_ok else 'FAIL'} match={match} err={rec.get('error')}")

    meta = prev.setdefault("meta", {})
    meta["strata_table_sha256"] = sha256_file(TABLE)
    prev["created_at"] = prev.get("created_at") or time.strftime("%Y-%m-%dT%H:%M:%S%z")
    prev["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    # speculative 硬规则参与总判定
    spec_ok = bool(meta.get("speculative_ok", False))
    verdicts = {k: v.get("verdict") for k, v in tests.items()}
    verdicts["speculative_config_none"] = "PASS" if spec_ok else "FAIL"
    prev["verdicts"] = verdicts
    prev["all_pass"] = bool(all(v == "PASS" for v in verdicts.values()))
    write_json_atomic(out_path, prev)
    write_md(out_path.with_suffix(".md"), prev)
    return prev


def write_md(path: Path, doc: dict) -> None:
    """生成人类可读 summary md。"""
    meta, tests, verdicts = doc.get("meta", {}), doc.get("tests", {}), doc.get("verdicts", {})
    lines = [
        "# vLLM steer 注入插件 parity 验证（vllm-steer-injection T5）",
        "",
        f"- 生成时间：{doc.get('updated_at') or doc.get('created_at')}",
        f"- **all_pass = {doc.get('all_pass')}**",
        "",
        "## 判定汇总",
        "",
        "| 项 | verdict | 说明 |",
        "|---|---|---|",
    ]
    for k, v in verdicts.items():
        desc = (tests.get(k) or {}).get("desc", "speculative_config 必须为 None")
        lines.append(f"| {k} | **{v}** | {desc} |")
    lines += [
        "",
        "## 元信息",
        "",
        "```json",
        json.dumps(meta, ensure_ascii=False, indent=1),
        "```",
        "",
        "## 关键数值",
        "",
    ]
    b = tests.get("b_c031_audit") or {}
    lines.append(f"- (b) audit: `{json.dumps(b.get('audit'), ensure_ascii=False)}`")
    c = tests.get("c_c1_clamp") or {}
    lines.append(f"- (c) audit: `{json.dumps(c.get('audit'), ensure_ascii=False)}`")
    e = tests.get("e_diag_forward") or {}
    if e.get("rows"):
        cos_min = min(r["cos_act_vs_lamY"] for r in e["rows"])
        rel_max = max(r["rel_act_vs_lamY"] for r in e["rows"])
        cos_ref_min = min(r["cos_ref_vs_diag"] for r in e["rows"])
        lines.append(f"- (e) n_rows={len(e['rows'])} cos(Δh_act,λY)_min={cos_min:.6f} rel_max={rel_max:.4f} "
                     f"cos(torch_ref,np_ref)_min={cos_ref_min:.8f}")
    d = tests.get("d_diag_reverse") or {}
    if d.get("dots"):
        vals = [x["dot_dh_v"] for x in d["dots"]]
        lines.append(f"- (d) n_rows={len(vals)} dot(Δh,v) min={min(vals):.4f} max={max(vals):.4f} all_neg={all(v < 0 for v in vals)}")
    f = tests.get("f_cross_engine_protocol") or {}
    if f:
        lines.append(f"- (f) structural_match={f.get('structural_match')} clamp_diag={f.get('clamp_diagnostic')}")
        lines.append(f"- (f) strata audit: `{json.dumps((f.get('strata') or {}).get('audit'), ensure_ascii=False)}`")
    lines += ["", "说明：GGUF Q4_K_XL 与 W4A16 权重不同，不做逐 token 文本 parity；parity = 数学/审计/协议口径一致。", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    """CLI 入口。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["vllm", "strata"], required=True)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--work", type=Path, default=DEFAULT_WORK)
    ap.add_argument("--tp", type=int, default=2)
    ap.add_argument("--gpu-util", type=float, default=0.90)
    ap.add_argument("--kv-dtype", default="nvfp4")
    ap.add_argument("--gpu", default="1", help="strata 阶段的 CUDA_VISIBLE_DEVICES")
    args = ap.parse_args()
    if args.stage == "vllm":
        res = stage_vllm(args)
        write_json_atomic(args.out, res)
        log(f"vllm stage saved -> {args.out}")
    else:
        stage_strata(args, args.out)
    log("done")


if __name__ == "__main__":
    main()
