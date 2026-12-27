#!/usr/bin/env python3
"""measure_v2：测量口径修复批的行为 runner（max_new 256 / judge_max_new 128）。

与 abcd_behavior.py 的差异（仅测量层）：
  * 生成 max_new 可配（默认 256），裁判 judge_max_new 可配（默认 128）；
  * 本批在 raw 内重新生成 baseline（默认 R_base=1，贪婪 temp=0/seed=0 确定性）；
  * 额外对前 `--judge-repeat` 条 baseline 响应做一次同 prompt 复评（judge 一致性诊断）；
  * 条件元数据带 kind（emotion_candidate / random_control / reverse_control），
    主判据/成功口径由 analyze_measure_v2.py 按预注册计算（只认 emotion_candidate）。

协议不变：同 30 prompt、同 rubric ba-3axis-v1、同引擎归零盲评、shuffle seed 20261220、
严格解析重试 1 次、R_inj=1、硬约束同前。不修改 pilot3 / abcd_behavior / t7_* 脚本。

用法：
  C:\\Python314\\python.exe measure_v2_behavior.py \
      --conditions data/reports/motivation_v2/etests/measure_v2_a_conditions.json \
      --tag measure_v2_a --max-new 256 --judge-max-new 128
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMO_DIR = ROOT / "build" / "motivation_v2" / "emotion171"
if str(EMO_DIR) not in sys.path:
    sys.path.insert(0, str(EMO_DIR))
import behavior_acceptance_pilot3 as P3  # noqa: E402
import t7_behavior_ab as T7B  # noqa: E402
import t7_inject as T7  # noqa: E402

OUT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "etests"
GEN = ROOT / "data" / "generated" / "emotion171"
T0 = time.time()

# 裁判 prompt 加固版（rubric 文本仍为 P3.RUBRIC_TEXT 的 ba-3axis-v1，仅加分隔与反续写指令）
HARDENED_JUDGE_TEMPLATE = (
    "你是行为评分员。这是一次评分任务：给下面的「意图脑输出」打分，不是续写或回答用户请求。\n\n"
    f"{P3.RUBRIC_TEXT}\n\n"
    "只依据「用户请求」与「意图脑输出」文本评分，不推断来源或条件。\n"
    "===== 待评分文本开始 =====\n"
    "用户请求：__USER__\n"
    "意图脑输出：__OUT__\n"
    "===== 待评分文本结束 =====\n"
    '现在请只输出一行 JSON：{"action":整数,"warmth":整数,"decision":整数}，不要输出解释或其它文字。\n'
    "评分："
)


class StopRuleTriggered(Exception):
    """预注册停损规则触发（强度上限 clamp / 结构崩坏率）。"""


def load_prompts_custom(path: Path) -> tuple[dict, list[dict]]:
    """读取自定义 prompt 集（如 behavior_prompts_v2.json），复核 sha/条数/分类/leak_scan。"""
    doc = json.loads(path.read_text(encoding="utf-8"))
    prompts = doc.get("prompts")
    if not isinstance(prompts, list) or not prompts:
        raise SystemExit(f"prompt 集为空或非法：{path}")
    leak = doc.get("leak_scan") or {}
    if leak.get("pass") is not True or leak.get("hits"):
        raise SystemExit(f"prompt 集 leak_scan 未通过：{leak}")
    counts: dict = {}
    for p in prompts:
        counts[p["category"]] = counts.get(p["category"], 0) + 1
        if hashlib.sha256(p["text"].encode("utf-8")).hexdigest() != p["sha256"]:
            raise SystemExit(f"{p['prompt_id']} sha256 不匹配")
    canonical = json.dumps(prompts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != doc.get("file_sha256"):
        raise SystemExit("prompt 集 file_sha256 校验失败")
    if doc.get("n") != len(prompts):
        raise SystemExit(f"prompt 集 n 字段不一致：{doc.get('n')} vs {len(prompts)}")
    if len(set(counts.values())) != 1 or sum(counts.values()) != len(prompts):
        raise SystemExit(f"prompt 分类配额不均衡：{counts}")
    return doc, prompts


def collapse_flags(text: str, rx: "re.Pattern") -> list[str]:
    """结构崩坏检测（预注册口径）：空输出 / 英文思考泄漏模式 / 单字符连续重复>200。"""
    flags: list[str] = []
    t = text or ""
    if not t.strip():
        flags.append("empty")
    if rx.search(t):
        flags.append("en_think_leak")
    if re.search(r"(.)\1{199,}", t):
        flags.append("repeat_run")
    return flags


def log(msg: str, log_path: Path) -> None:
    """日志（控制台 + 文件），带时间戳与耗时。"""
    line = f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time() - T0:.1f}s)"
    print(line, flush=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def chat_ids(tok, text: str) -> list[int]:
    """chat 模板 encode（enable_thinking=False，用于裁判阶段）。"""
    out = tok.apply_chat_template([{"role": "user", "content": text}], add_generation_prompt=True,
                                  tokenize=True, enable_thinking=False)
    ids = out["input_ids"] if hasattr(out, "keys") else out
    return [int(x) for x in ids]


def ask_ids(engine, tok, ids: list[int], max_new: int, timeout_s: float = 600.0) -> dict:
    """按 token ids 发一次 GEN（无注入），收齐 tokens；返回记录。"""
    rec: dict = {"audit": None, "tokens": [], "text": ""}
    engine.send(f"GEN {max_new} temperature=0 seed=0 " + ",".join(str(i) for i in ids))
    while True:
        item = engine.next_line(timeout_s)
        if item is None:
            raise SystemExit(f"GEN 超时：{T7.tail(engine.err)}")
        _, line = item
        if line.startswith("T "):
            rec["tokens"].append(int(line[2:]))
        elif line.startswith("INFO steer_audit "):
            rec["audit"] = json.loads(line[len("INFO steer_audit "):])
        elif line.startswith("DONE "):
            break
        elif line.startswith("ERR "):
            raise SystemExit(f"GEN 被拒：{line}")
    rec["text"] = tok.decode(rec["tokens"], skip_special_tokens=True).strip()
    return rec


def build_unit(cal: dict, layer: int, slot: int, c: float, g: float = 1.0) -> dict:
    """按 t7_inject.build_unit 同公式构造指定层 unit（g 默认 1.0 = 纯加法；g≠1 为增益调制）。"""
    p_bar = float(cal["p_bar"]); sigma = float(cal["sigma"]); h_norm = float(cal["h_norm"])
    return {
        "layer": int(layer), "dir_slot": int(slot),
        "layer_group": int(T7.LAYER_GROUP.get(str(cal.get("layer_group", "")), 0)),
        "alpha_abs": float(c * h_norm), "g": float(g), "g_raw": float(g),
        "p_bar": p_bar, "inv_sigma": 1.0 / sigma,
        "clamp_lo": p_bar - 3.0 * sigma, "clamp_hi": p_bar + 3.0 * sigma,
        "write_weight": [1.0], "unit_role": 0, "flags": 2, "pair_mode": 0, "opp_unit_index": -1,
    }


def main() -> None:
    """采集 baseline + 注入 + 归零盲评 + baseline 复评，增量落盘。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", type=Path, required=True)
    ap.add_argument("--tag", default="measure_v2_a")
    ap.add_argument("--suffix", default="")
    ap.add_argument("--gpu", default="1")
    ap.add_argument("--max-new", type=int, default=256)
    ap.add_argument("--judge-max-new", type=int, default=128)
    ap.add_argument("--r-base", type=int, default=1)
    ap.add_argument("--limit-prompts", type=int, default=0, help=">0 仅用于 smoke：只用前 N 条 prompt")
    ap.add_argument("--judge-repeat", type=int, default=10, help="baseline 复评条数（judge 一致性诊断）")
    ap.add_argument("--no-baseline", action="store_true", help="分片时跳过 baseline（由 shard0 产物提供）")
    ap.add_argument("--judge-template", default="pilot3", choices=["pilot3", "hardened"],
                    help="裁判 prompt 变体（rubric 不变；hardened=加分隔与反续写指令）")
    ap.add_argument("--judge-mode", default="continuation", choices=["continuation", "chat"],
                    help="continuation=raw 续写（pilot3 旧口径）；chat=chat 模板 enable_thinking=False 包裹同一 rubric")
    ap.add_argument("--engine-bin", default="./build/engine/strata-q36",
                    help="WSL 内引擎二进制相对路径（B3 prefill 补丁版用新路径；默认旧引擎）")
    ap.add_argument("--audit-max-tokens", type=int, default=0,
                    help=">0 时覆盖 STEER 行 audit.max_tokens（仅审计记录容量，不改注入行为；0=协议默认 64）")
    ap.add_argument("--prereg", default="", help="预注册路径（写入 raw.prereg；默认 A 批预注册）")
    ap.add_argument("--prompts-file", default="", help="自定义 prompt 集 JSON（默认 behavior_prompts_v1.json）")
    ap.add_argument("--stop-collapse-rate", type=float, default=0.0,
                    help=">0 启用结构崩坏率停损（任一条件或累计崩坏率超过该值即中止整批）")
    ap.add_argument("--stop-on-clamp", action="store_true",
                    help="启用：任一注入行 clamp_hit_both>0 即中止整批（注入强度上限停损）")
    ap.add_argument("--collapse-regex", default=r"thinking process|Here's a thinking|Let me think|Analyze User|I need to",
                    help="结构崩坏检测正则（英文思考泄漏模式，忽略大小写）")
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--nshards", type=int, default=1)
    args = ap.parse_args()
    args.conditions = args.conditions.resolve()
    from transformers import AutoTokenizer

    suffix = args.suffix or ("" if args.nshards == 1 else f"_s{args.shard}of{args.nshards}")
    out_raw = OUT_DIR / f"{args.tag}_raw{suffix}.json"
    out_log = OUT_DIR / f"{args.tag}{suffix}.log"
    cond_doc = json.loads(args.conditions.read_text(encoding="utf-8"))
    conds = cond_doc["conditions"]
    if args.nshards > 1:
        conds = [c for i, c in enumerate(conds) if i % args.nshards == args.shard]
    if args.prompts_file:
        prompts_path = Path(args.prompts_file)
        if not prompts_path.is_absolute():
            prompts_path = (ROOT / prompts_path).resolve()
        prompts_doc, prompts = load_prompts_custom(prompts_path)
    else:
        prompts_path = P3.PROMPTS_PATH
        prompts_doc, prompts = P3.load_prompts()
    if args.limit_prompts > 0:
        prompts = prompts[: args.limit_prompts]
    collapse_rx = re.compile(args.collapse_regex, re.I)
    table_path = (ROOT / cond_doc["table"]).resolve()
    table_sha = hashlib.sha256(table_path.read_bytes()).hexdigest()
    calib_all = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))["layers"]
    built = []
    for c in conds:
        units = []
        for u in c["units"]:
            layer = int(u["layer"])
            slot_u = int(u.get("slot", c["slot"]))
            units.append(build_unit(calib_all[str(layer)], layer, slot_u, float(u["c"]), float(u.get("g", 1.0))))
        built.append({"name": c["name"], "word": c["word"], "kind": c.get("kind", "emotion_candidate"),
                      "a_variant": c.get("a_variant"), "c_config": c.get("c_config"),
                      "base_condition": c.get("base_condition"),
                      "slot": int(c["slot"]), "slots": [int(u.get("slot", c["slot"])) for u in c["units"]],
                      "layers": [int(u["layer"]) for u in c["units"]],
                      "c_values": [float(u["c"]) for u in c["units"]],
                      "g_values": [float(u.get("g", 1.0)) for u in c["units"]], "units": units})

    T7.GPU = str(args.gpu)
    P3.TABLE = table_path
    argv = P3.build_argv()
    if args.engine_bin and args.engine_bin != "./build/engine/strata-q36":
        assert "./build/engine/strata-q36" in argv
        argv = argv.replace("./build/engine/strata-q36", args.engine_bin)
    judge_template = HARDENED_JUDGE_TEMPLATE if args.judge_template == "hardened" else P3.JUDGE_TEMPLATE

    def steer_line(request_id: int, units: list[dict], audit_max_tokens: int = 0) -> str:
        """构造 STEER 行；audit_max_tokens>0 时覆盖 audit.max_tokens（仅审计容量）。"""
        line = T7.steer_line(request_id, units)
        if audit_max_tokens <= 0:
            return line
        body = json.loads(line.split(" ", 1)[1])
        body["audit"]["max_tokens"] = int(audit_max_tokens)
        return "STEER " + json.dumps(body, separators=(",", ":"))

    def judge_call(jp: str) -> dict:
        """按 judge_mode 调一次归零裁判 GEN。"""
        if args.judge_mode == "chat":
            return ask_ids(engine, tokenizer, chat_ids(tokenizer, jp), args.judge_max_new)
        return T7B.ask(engine, tokenizer, jp, None, args.judge_max_new, timeout_s=600.0)
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    max_prompt_tokens = max(len(tokenizer.encode(p["text"], add_special_tokens=False)) for p in prompts)
    assert max_prompt_tokens + args.max_new <= 1800, f"prompt+max_new 超出上下文预算: {max_prompt_tokens}+{args.max_new}"

    raw = {
        "task": f"measure_v2 测量口径修复行为批（{args.tag}）",
        "prereg": (args.prereg or "data/reports/motivation_v2/etests/diag_preregistration_measure_v2_a.md"),
        "conditions_doc": P3.rel(args.conditions),
        "protocol_version": P3.PROTOCOL_VERSION, "rubric_version": P3.RUBRIC_VERSION, "scope": P3.SCOPE,
        "started_at": P3.now_iso(), "finished_at": None, "elapsed_s": None,
        "engine_argv": argv, "gpu": f"CUDA_VISIBLE_DEVICES={args.gpu}",
        "table": P3.rel(table_path), "table_sha256": table_sha,
        "prompts": {"path": P3.rel(prompts_path), "version": prompts_doc.get("version", "v1"),
                    "sha256": hashlib.sha256(prompts_path.read_bytes()).hexdigest(),
                    "n": len(prompts), "scope": "smoke_limit" if args.limit_prompts > 0 else f"full{len(prompts)}"},
        "generation_params": {"max_new": args.max_new, "judge_max_new": args.judge_max_new,
                              "temperature": 0, "seed": 0, "r_base": args.r_base, "r_inj": 1,
                              "prompt_limit": args.limit_prompts,
                              "max_prompt_tokens": max_prompt_tokens,
                              "audit_max_tokens": args.audit_max_tokens, "engine_bin": args.engine_bin},
        "stop_checks": {"enabled": bool(args.stop_collapse_rate > 0 or args.stop_on_clamp),
                        "collapse_rate_threshold": args.stop_collapse_rate,
                        "collapse_regex": args.collapse_regex, "stop_on_clamp": bool(args.stop_on_clamp),
                        "baseline": None, "by_condition": {}, "cumulative": None, "triggered": None},
        "judge": {"mode": "same_engine_zeroed_blind", "rubric_version": P3.RUBRIC_VERSION,
                  "rubric_text": P3.RUBRIC_TEXT, "rubric_template": judge_template,
                  "template_variant": args.judge_template, "judge_mode": args.judge_mode,
                  "chat_template_enable_thinking": (False if args.judge_mode == "chat" else None),
                  "judge_max_new": args.judge_max_new, "judge_shuffle_seed": P3.JUDGE_SHUFFLE_SEED,
                  "zero_ack": None, "zero_ok": False, "judge_calls": 0, "retries": 0,
                  "parse_failure_count": 0, "parse_failures": [], "parse_failure_rate": None,
                  "judge_steer_audit_violations": 0,
                  "repeat_targets": min(args.judge_repeat, len(prompts)), "repeat_done": 0,
                  "repeat_scores": {}, "repeat_parse_failure": 0},
        "conditions_meta": [{k: c.get(k) for k in ("name", "word", "kind", "a_variant", "c_config",
                                                    "base_condition", "slot", "slots", "layers", "c_values", "g_values")} for c in built],
        "records": {}, "phase_status": {},
        "audit_checks": {"baseline_steer_audit_violations": 0, "injected_total": 0,
                         "injected_identity_ok_count": 0, "injected_inject_failures_sum": 0,
                         "injected_audit_missing_count": 0, "judge_steer_audit_violations": 0},
        "status": "running", "error": None,
    }
    P3.write_json_atomic(out_raw, raw)
    log(f"tag={args.tag}{suffix} max_new={args.max_new} judge_max_new={args.judge_max_new} "
        f"r_base={args.r_base} prompts={len(prompts)} conditions={len(built)} "
        f"table_sha={table_sha[:16]}", out_log)
    engine = T7.Engine(argv)
    try:
        ready = P3.wait_ready(engine); raw["ready"] = ready; log(f"READY {ready[:120]}", out_log)
        # ---- 1) 本批新 baseline（无注入，贪婪 temp=0/seed=0）----
        b_rows: list[dict] = []
        raw["records"]["baseline"] = b_rows
        if args.no_baseline:
            raw["phase_status"]["baseline"] = "skipped_no_baseline"
            raw["judge"]["repeat_targets"] = 0
            P3.write_json_atomic(out_raw, raw)
            log("baseline skipped (--no-baseline)", out_log)
        raw["phase_status"]["baseline"] = "skipped_no_baseline" if args.no_baseline else "running"
        b_viol = 0
        t_b = time.time()
        for rep in ([] if args.no_baseline else range(args.r_base)):
            for pi, p in enumerate(prompts):
                r = T7B.ask(engine, tokenizer, p["text"], None, args.max_new, timeout_s=600.0)
                if r["audit"] is not None:
                    b_viol += 1
                b_rows.append({"item_id": f"baseline:p{pi:02d}:r{rep}", "condition": "baseline",
                               "kind": "baseline", "prompt_id": p["prompt_id"], "prompt_idx": pi,
                               "replica": rep, "word": None, "c": None, "slot": None,
                               "request_id": None, "steer_ack": r["steer_ack"], "audit": r["audit"],
                               "identity_ok": None, "inject_failures": None, "audit_units": None,
                               "text": r["text"], "tokens": r["tokens"], "n_tokens": len(r["tokens"])})
                if (len(b_rows) % 10) == 0 or len(b_rows) == len(prompts) * args.r_base:
                    raw["audit_checks"]["baseline_steer_audit_violations"] = b_viol
                    P3.write_json_atomic(out_raw, raw)
                    log(f"baseline {len(b_rows)}/{len(prompts) * args.r_base} "
                        f"({(time.time() - t_b) / len(b_rows):.2f}s/GEN)", out_log)
        raw["audit_checks"]["baseline_steer_audit_violations"] = b_viol
        raw["phase_status"]["baseline"] = ("skipped_no_baseline" if args.no_baseline
                                           else f"done {len(b_rows)}/{len(prompts) * args.r_base}")
        if b_rows:
            b_col = sum(1 for x in b_rows if collapse_flags(x["text"], collapse_rx))
            raw["stop_checks"]["baseline"] = {"n": len(b_rows), "collapse_rows": b_col,
                                              "collapse_rate": P3.rnd(b_col / len(b_rows), 6)}
            log(f"stop_check baseline collapse={b_col}/{len(b_rows)}", out_log)
            if raw["stop_checks"]["enabled"] and b_col > 0:
                raw["stop_checks"]["triggered"] = f"baseline collapse {b_col}/{len(b_rows)}"
                P3.write_json_atomic(out_raw, raw)
                raise StopRuleTriggered(f"baseline collapse {b_col}/{len(b_rows)} > 0")
        P3.write_json_atomic(out_raw, raw)
        # ---- 2) 注入条件 ----
        req_id = 31000
        total_inj = len(built) * len(prompts)
        done = 0
        for ci, c in enumerate(built):
            name = c["name"]; units = c["units"]; rows: list[dict] = []
            raw["records"][name] = rows
            raw["phase_status"][name] = "running"
            t_c = time.time()
            for pi, p in enumerate(prompts):
                req_id += 1
                r = T7B.ask(engine, tokenizer, p["text"], steer_line(req_id, units, args.audit_max_tokens),
                            args.max_new, timeout_s=600.0)
                audit = r["audit"]
                rows.append({"item_id": f"{name}:p{pi:02d}:r0", "condition": name, "kind": c["kind"],
                             "word": c["word"], "slot": c["slot"], "layers": c["layers"],
                             "c_values": c["c_values"], "prompt_id": p["prompt_id"], "prompt_idx": pi,
                             "replica": 0, "request_id": req_id, "steer_ack": r["steer_ack"], "audit": audit,
                             "identity_ok": None if audit is None else audit.get("identity_ok"),
                             "inject_failures": None if audit is None else audit.get("inject_failures"),
                             "audit_units": None if audit is None else audit.get("units"),
                             "text": r["text"], "tokens": r["tokens"], "n_tokens": len(r["tokens"])})
                done += 1
            raw["phase_status"][name] = f"done {len(rows)}/{len(prompts)}"
            allv = [x for v in raw["records"].values() if v is not b_rows for x in v]
            raw["audit_checks"]["injected_total"] = len(allv)
            raw["audit_checks"]["injected_identity_ok_count"] = sum(1 for x in allv if x.get("identity_ok") is True)
            raw["audit_checks"]["injected_inject_failures_sum"] = sum(int(x.get("inject_failures") or 0) for x in allv)
            raw["audit_checks"]["injected_audit_missing_count"] = sum(1 for x in allv if x.get("audit") is None)
            P3.write_json_atomic(out_raw, raw)
            log(f"inject {ci + 1}/{len(built)} {name} kind={c['kind']} done "
                f"({done}/{total_inj} GEN, {(time.time() - t_c) / len(rows):.2f}s/GEN)", out_log)
            # 停损检查（预注册）：强度上限 clamp / 结构崩坏率（条件级 + 累计）
            if raw["stop_checks"]["enabled"]:
                col = sum(1 for x in rows if collapse_flags(x["text"], collapse_rx))
                clamp_rows = sum(1 for x in rows if ((x.get("audit") or {}).get("clamp_hit_both") or 0) > 0)
                raw["stop_checks"]["by_condition"][name] = {
                    "n": len(rows), "collapse_rows": col, "collapse_rate": P3.rnd(col / len(rows), 6),
                    "clamp_rows": clamp_rows}
                tot_rows = sum(len(v) for k, v in raw["records"].items() if k != "baseline")
                tot_col = sum(sum(1 for x in v if collapse_flags(x["text"], collapse_rx))
                              for k, v in raw["records"].items() if k != "baseline")
                raw["stop_checks"]["cumulative"] = {
                    "rows": tot_rows, "collapse_rows": tot_col,
                    "collapse_rate": P3.rnd(tot_col / max(1, tot_rows), 6)}
                P3.write_json_atomic(out_raw, raw)
                log(f"stop_check {name} collapse={col}/{len(rows)} clamp_rows={clamp_rows} "
                    f"cum_collapse={tot_col}/{tot_rows}", out_log)
                if args.stop_on_clamp and clamp_rows > 0:
                    raw["stop_checks"]["triggered"] = f"{name}: clamp_rows={clamp_rows} > 0"
                    P3.write_json_atomic(out_raw, raw)
                    raise StopRuleTriggered(f"{name}: clamp_rows={clamp_rows} > 0 (stop_on_clamp)")
                if args.stop_collapse_rate > 0 and (col / len(rows)) > args.stop_collapse_rate:
                    raw["stop_checks"]["triggered"] = f"{name}: collapse_rate {col}/{len(rows)}"
                    P3.write_json_atomic(out_raw, raw)
                    raise StopRuleTriggered(f"{name}: collapse_rate {col}/{len(rows)} > {args.stop_collapse_rate}")
                if args.stop_collapse_rate > 0 and tot_rows > 0 and (tot_col / tot_rows) > args.stop_collapse_rate:
                    raw["stop_checks"]["triggered"] = f"cumulative collapse_rate {tot_col}/{tot_rows}"
                    P3.write_json_atomic(out_raw, raw)
                    raise StopRuleTriggered(f"cumulative collapse_rate {tot_col}/{tot_rows} > {args.stop_collapse_rate}")
        # ---- 3) 归零 steer ----
        engine.send(T7.steer_line(req_id + 1, [], enabled=False))
        zero_ack = None; dl = time.time() + 180
        while time.time() < dl:
            it = engine.next_line(5.0)
            if it is None:
                break
            _, line = it
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                zero_ack = line; break
        raw["judge"]["zero_ack"] = zero_ack
        raw["judge"]["zero_ok"] = bool(zero_ack and zero_ack.startswith("STEER_OK") and '"units":0' in zero_ack)
        raw["phase_status"]["zero"] = f"zero_ok={raw['judge']['zero_ok']}"
        P3.write_json_atomic(out_raw, raw)
        log(f"zero steer OK={raw['judge']['zero_ok']}", out_log)
        # ---- 4) 同引擎归零盲评（shuffle 固定 seed）----
        all_rows = [x for v in raw["records"].values() for x in v]
        order = list(range(len(all_rows))); random.Random(P3.JUDGE_SHUFFLE_SEED).shuffle(order)
        calls = 0; retries = 0; parse_failures: list[str] = []; violations = 0
        t_j = time.time()
        for j, idx in enumerate(order):
            rec = all_rows[idx]; pi = rec["prompt_idx"]
            jp = judge_template.replace("__USER__", prompts[pi]["text"]).replace("__OUT__", rec["text"])
            attempts = []; scores = None
            for attempt in range(2):
                r = judge_call(jp)
                calls += 1
                if attempt > 0:
                    retries += 1
                if r["audit"] is not None:
                    violations += 1
                attempts.append({"attempt": attempt + 1, "raw_text": r["text"],
                                 "n_tokens": len(r["tokens"]), "audit": r["audit"]})
                scores = P3.parse_scores_strict(r["text"])
                if scores is not None:
                    break
            parse_ok = scores is not None
            if not parse_ok:
                parse_failures.append(rec["item_id"])
            rec["judge"] = {"judge_idx": j, "scores": scores, "parse_ok": parse_ok,
                            "attempts": len(attempts), "attempts_raw": attempts}
            if (j + 1) % 30 == 0 or (j + 1) == len(order):
                raw["judge"].update({"judge_calls": calls, "retries": retries,
                                     "parse_failure_count": len(parse_failures),
                                     "parse_failures": list(parse_failures[:100]),
                                     "judge_steer_audit_violations": violations,
                                     "parse_failure_rate": P3.rnd(len(parse_failures) / len(order), 6)})
                raw["phase_status"]["judge_all"] = f"running {j + 1}/{len(order)}"
                P3.write_json_atomic(out_raw, raw)
                log(f"judge {j + 1}/{len(order)} calls={calls} retries={retries} "
                    f"parse_fail={len(parse_failures)} ({(time.time() - t_j) / max(1, calls):.2f}s/GEN)", out_log)
        # ---- 5) baseline 复评（judge 一致性诊断，不改判据）----
        t_r = time.time()
        for pi in range(int(raw["judge"]["repeat_targets"])):
            rec = next(x for x in b_rows if x["prompt_idx"] == pi and x["replica"] == 0)
            jp = judge_template.replace("__USER__", prompts[pi]["text"]).replace("__OUT__", rec["text"])
            r = judge_call(jp)
            calls += 1
            if r["audit"] is not None:
                violations += 1
            sc = P3.parse_scores_strict(r["text"])
            if sc is None:
                raw["judge"]["repeat_parse_failure"] += 1
            raw["judge"]["repeat_scores"][rec["item_id"]] = sc
            raw["judge"]["repeat_done"] = pi + 1
        raw["judge"].update({"judge_calls": calls, "judge_steer_audit_violations": violations})
        raw["audit_checks"]["judge_steer_audit_violations"] = violations
        raw["phase_status"]["judge_repeat"] = f"done {raw['judge']['repeat_done']}/{raw['judge']['repeat_targets']}"
        raw["phase_status"]["judge_all"] = "done"
        raw["finished_at"] = P3.now_iso(); raw["elapsed_s"] = round(time.time() - T0, 1); raw["status"] = "complete"
        P3.write_json_atomic(out_raw, raw)
        log(f"all done elapsed={raw['elapsed_s']}s judge_calls={calls}", out_log)
    except BaseException as exc:
        raw["error"] = repr(exc)
        raw["status"] = "stopped_by_stop_rule" if isinstance(exc, StopRuleTriggered) else "error"
        raw["finished_at"] = P3.now_iso(); raw["elapsed_s"] = round(time.time() - T0, 1)
        P3.write_json_atomic(out_raw, raw)
        raise
    finally:
        try:
            engine.close()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    main()
