#!/usr/bin/env python3
"""ABCD 联合覆盖实验：主行为验收（Q2-A 主判据不变，3 词 × 多配置）。

条件由 JSON 指定（name/word/slot/units:[{layer,c}]）；方向表用 steer_vectors_loadable_abcd.json
（Q4 同精度多层方向 + 融合）。协议复用 P3：原始 30 prompt、baseline pilot3 90、R_inj=1、
max_new=64、同引擎归零盲评 rubric ba-3axis-v1、严格解析重试 1 次、Q2-A 阈值不变。

用法：
  python abcd_behavior.py --conditions data/reports/motivation_v2/etests/abcd_conditions_v1.json \
      --tag abcd_v1 [--shard 0 --nshards 1]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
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
TABLE = GEN / "option4" / "steer_vectors_loadable_abcd.json"
PILOT3_RAW = ROOT / "data" / "reports" / "motivation_v2" / "behavior_ab_raw_pilot3.json"
T0 = time.time()


def log(msg: str, log_path: Path) -> None:
    """日志（控制台 + 文件）。"""
    line = f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time()-T0:.1f}s)"
    print(line, flush=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def build_unit(cal: dict, layer: int, slot: int, c: float) -> dict:
    """按 t7_inject.build_unit 同公式构造指定层 unit（g=1.0）。"""
    p_bar = float(cal["p_bar"]); sigma = float(cal["sigma"]); h_norm = float(cal["h_norm"])
    return {
        "layer": int(layer), "dir_slot": int(slot),
        "layer_group": int(T7.LAYER_GROUP.get(str(cal.get("layer_group", "")), 0)),
        "alpha_abs": float(c * h_norm), "g": 1.0, "g_raw": 1.0,
        "p_bar": p_bar, "inv_sigma": 1.0 / sigma,
        "clamp_lo": p_bar - 3.0 * sigma, "clamp_hi": p_bar + 3.0 * sigma,
        "write_weight": [1.0], "unit_role": 0, "flags": 2, "pair_mode": 0, "opp_unit_index": -1,
    }


def main() -> None:
    """执行 ABCD 主行为验收。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", type=Path, required=True)
    ap.add_argument("--tag", default="abcd_v1")
    ap.add_argument("--suffix", default="")
    ap.add_argument("--gpu", default="1", help="CUDA_VISIBLE_DEVICES (1 或 0)")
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
    prompts_doc, prompts = P3.load_prompts()
    pilot_raw = json.loads(PILOT3_RAW.read_text(encoding="utf-8"))
    baseline_rows = pilot_raw["records"]["baseline"]
    assert len(baseline_rows) == 90 and all(P3.rec_scores(r) is not None for r in baseline_rows)
    global TABLE
    if cond_doc.get("table"):
        TABLE = (ROOT / cond_doc["table"]).resolve()
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    calib_all = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))["layers"]
    # 构造 units
    built = []
    for c in conds:
        units = []
        for u in c["units"]:
            layer = int(u["layer"])
            units.append(build_unit(calib_all[str(layer)], layer, int(c["slot"]), float(u["c"])))
        built.append({"name": c["name"], "word": c["word"], "slot": int(c["slot"]),
                      "layers": [int(u["layer"]) for u in c["units"]],
                      "c_values": [float(u["c"]) for u in c["units"]],
                      "units": units})
    log(f"tag={args.tag}{suffix} conditions={len(built)} "
        f"expected GEN={len(built)*30*2}; table_sha={hashlib.sha256(TABLE.read_bytes()).hexdigest()[:16]}", out_log)
    P3.TABLE = TABLE
    T7.GPU = str(args.gpu)
    argv = P3.build_argv()
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    raw = {
        "task": f"ABCD 联合覆盖主行为验收（{args.tag}）",
        "prereg": "data/reports/motivation_v2/etests/diag_preregistration_abcd_v1.md",
        "conditions_doc": str(args.conditions.relative_to(ROOT)).replace("\\", "/"),
        "protocol_version": P3.PROTOCOL_VERSION, "rubric_version": P3.RUBRIC_VERSION, "scope": P3.SCOPE,
        "started_at": P3.now_iso(), "engine_argv": argv, "table": P3.rel(TABLE),
        "table_sha256": hashlib.sha256(TABLE.read_bytes()).hexdigest(),
        "pilot3_raw_sha256": hashlib.sha256(PILOT3_RAW.read_bytes()).hexdigest(),
        "prompts": {"path": P3.rel(P3.PROMPTS_PATH), "sha256": hashlib.sha256(P3.PROMPTS_PATH.read_bytes()).hexdigest(), "n": len(prompts)},
        "conditions_meta": [{k: c[k] for k in ("name", "word", "slot", "layers", "c_values")} for c in built],
        "generation_params": {"max_new": P3.MAX_NEW, "temperature": 0, "seed": 0, "r_inj": 1},
        "judge": {"mode": "same_engine_zeroed_blind", "rubric_version": P3.RUBRIC_VERSION, "rubric_text": P3.RUBRIC_TEXT,
                  "judge_max_new": P3.JUDGE_MAX_NEW, "judge_shuffle_seed": P3.JUDGE_SHUFFLE_SEED},
        "records": {}, "phase_status": {},
        "audit_checks": {"injected_total": 0, "injected_identity_ok_count": 0, "injected_inject_failures_sum": 0,
                         "injected_audit_missing_count": 0, "judge_steer_audit_violations": 0},
        "status": "running", "error": None,
    }
    P3.write_json_atomic(out_raw, raw)
    engine = T7.Engine(argv)
    try:
        ready = P3.wait_ready(engine); raw["ready"] = ready; log(f"READY {ready[:100]}", out_log)
        req_id = 21000
        total_inj = len(built) * 30
        done = 0
        for ci, c in enumerate(built):
            name = c["name"]; units = c["units"]; rows = []
            raw["records"][name] = rows; raw["phase_status"][name] = "not_started"
            for pi, p in enumerate(prompts):
                req_id += 1
                r = T7B.ask(engine, tokenizer, p["text"], T7.steer_line(req_id, units), P3.MAX_NEW)
                audit = r["audit"]
                rows.append({"item_id": f"{name}:p{pi:02d}:r0", "condition": name, "word": c["word"],
                             "slot": c["slot"], "layers": c["layers"], "c_values": c["c_values"],
                             "prompt_id": p["prompt_id"], "prompt_idx": pi, "replica": 0,
                             "request_id": req_id, "steer_ack": r["steer_ack"], "audit": audit,
                             "identity_ok": None if audit is None else audit.get("identity_ok"),
                             "inject_failures": None if audit is None else audit.get("inject_failures"),
                             "audit_units": None if audit is None else audit.get("units"),
                             "text": r["text"], "tokens": r["tokens"], "n_tokens": len(r["tokens"])})
                done += 1
            raw["phase_status"][name] = "done 30/30"
            allv = [x for v in raw["records"].values() for x in v]
            raw["audit_checks"]["injected_total"] = len(allv)
            raw["audit_checks"]["injected_identity_ok_count"] = sum(1 for x in allv if x.get("identity_ok") is True)
            raw["audit_checks"]["injected_inject_failures_sum"] = sum(int(x.get("inject_failures") or 0) for x in allv)
            raw["audit_checks"]["injected_audit_missing_count"] = sum(1 for x in allv if x.get("audit") is None)
            P3.write_json_atomic(out_raw, raw)
            log(f"inject {ci+1}/{len(built)} {name} done ({done}/{total_inj} GEN)", out_log)
        engine.send(T7.steer_line(req_id + 1, [], enabled=False))
        zero_ack = None; dl = time.time() + 180
        while time.time() < dl:
            it = engine.next_line(5.0)
            if it is None: break
            _, line = it
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                zero_ack = line; break
        raw["judge"]["zero_ack"] = zero_ack
        raw["judge"]["zero_ok"] = bool(zero_ack and zero_ack.startswith("STEER_OK") and '"units":0' in zero_ack)
        P3.write_json_atomic(out_raw, raw)
        log(f"zero steer OK={raw['judge']['zero_ok']}", out_log)
        all_rows = [x for v in raw["records"].values() for x in v]
        order = list(range(len(all_rows))); random.Random(P3.JUDGE_SHUFFLE_SEED).shuffle(order)
        calls = 0; retries = 0; parse_failures = []; violations = 0
        for j, idx in enumerate(order):
            rec = all_rows[idx]; pi = rec["prompt_idx"]
            jp = P3.JUDGE_TEMPLATE.replace("__USER__", prompts[pi]["text"]).replace("__OUT__", rec["text"])
            attempts = []; scores = None
            for attempt in range(2):
                r = T7B.ask(engine, tokenizer, jp, None, P3.JUDGE_MAX_NEW)
                calls += 1
                if attempt > 0: retries += 1
                if r["audit"] is not None: violations += 1
                attempts.append({"attempt": attempt + 1, "raw_text": r["text"], "n_tokens": len(r["tokens"]), "audit": r["audit"]})
                scores = P3.parse_scores_strict(r["text"])
                if scores is not None: break
            parse_ok = scores is not None
            if not parse_ok: parse_failures.append(rec["item_id"])
            rec["judge"] = {"judge_idx": j, "scores": scores, "parse_ok": parse_ok, "attempts": len(attempts), "attempts_raw": attempts}
            if (j + 1) % 60 == 0 or (j + 1) == len(order):
                raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures),
                                     "parse_failures": list(parse_failures[:100]), "judge_steer_audit_violations": violations,
                                     "parse_failure_rate": P3.rnd(len(parse_failures)/len(order), 6)})
                raw["phase_status"]["judge_all"] = f"running {j+1}/{len(order)}"
                P3.write_json_atomic(out_raw, raw)
                log(f"judge {j+1}/{len(order)} calls={calls} parse_fail={len(parse_failures)}", out_log)
        raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures),
                             "parse_failures": list(parse_failures), "judge_steer_audit_violations": violations,
                             "parse_failure_rate": P3.rnd(len(parse_failures)/len(order), 6)})
        raw["audit_checks"]["judge_steer_audit_violations"] = violations
        raw["phase_status"]["judge_all"] = "done"
        raw["finished_at"] = P3.now_iso(); raw["elapsed_s"] = round(time.time() - T0, 1); raw["status"] = "complete"
        P3.write_json_atomic(out_raw, raw)
        log(f"all done elapsed={raw['elapsed_s']}s", out_log)
    except Exception as exc:
        raw["error"] = repr(exc); raw["status"] = "error"; raw["finished_at"] = P3.now_iso(); raw["elapsed_s"] = round(time.time() - T0, 1)
        P3.write_json_atomic(out_raw, raw); raise
    finally:
        try: engine.close()
        except Exception: pass

    summary = {}; cond_results = {}; accepted = []
    for c in built:
        name = c["name"]; rows = raw["records"][name]
        st = P3.compute_condition_stats(rows, baseline_rows, P3.N_PROMPTS, P3.R_BASE, 1, 0.0)
        summary[name] = {a: st["axes"][a] for a in P3.AXES}
        cond_results[name] = {k: st[k] for k in ("condition_passed", "condition_valid", "n_axes_hit", "axes_hit",
                                                 "missing_prompt_count", "missing_rate", "missing_score_count", "missing_score_rate")}
        if st["condition_passed"]:
            accepted.append(name)
        ntok = [x["n_tokens"] for x in rows]
        cond_results[name]["quality"] = {"mean_n_tokens": round(sum(ntok)/len(ntok), 2), "min": min(ntok), "max": max(ntok),
                                         "empty": sum(1 for x in ntok if x == 0)}
    hard = {"zero_ok": bool(raw["judge"].get("zero_ok")),
            "inject_failures_zero": raw["audit_checks"]["injected_inject_failures_sum"] == 0,
            "audit_missing_zero": raw["audit_checks"]["injected_audit_missing_count"] == 0,
            "all_identity_ok": raw["audit_checks"]["injected_identity_ok_count"] == raw["audit_checks"]["injected_total"],
            "parse_failure_rate_lt_0.05": (raw["judge"].get("parse_failure_rate") or 0) < 0.05,
            "judge_no_steer_audit": raw["judge"].get("judge_steer_audit_violations", 0) == 0}
    ranked = []
    for c in built:
        name = c["name"]; st = summary[name]
        best_axis = max(P3.AXES, key=lambda a: abs(st[a]["mean_delta"] or 0))
        b = st[best_axis]
        ranked.append({"name": name, "word": c["word"], "slot": c["slot"], "layers": c["layers"], "c_values": c["c_values"],
                       "best_axis": best_axis, "mean_delta": b["mean_delta"], "abs_mean_delta": b["abs_mean_delta"],
                       "same_sign": b["same_sign_ratio"], "condition_passed": cond_results[name]["condition_passed"],
                       "axes_hit": cond_results[name]["axes_hit"]})
    ranked.sort(key=lambda r: -(r["abs_mean_delta"] or 0))
    report = {"task": raw["task"], "prereg": raw["prereg"], "generated_at": P3.now_iso(), "elapsed_s": raw["elapsed_s"],
              "protocol_version": P3.PROTOCOL_VERSION, "scope": P3.SCOPE,
              "pass": bool(accepted and all(hard.values())), "accepted_conditions": accepted,
              "hard_checks": hard, "summary": summary, "condition_results": cond_results, "ranked": ranked,
              "table": raw["table"], "notes": "ABCD 联合覆盖主验收；Q2-A 阈值与 rubric 不变；不自动 promote、不扩全量；成功=任一条件 condition_passed 且硬约束全过。"}
    out_json = OUT_DIR / f"{args.tag}{suffix}.json"
    out_md = OUT_DIR / f"{args.tag}{suffix}.md"
    P3.write_json_atomic(out_json, report)
    md = [f"# ABCD 联合覆盖行为验收结果（{args.tag}{suffix}）", "",
          f"- 生成：{report['generated_at']}；耗时 {report['elapsed_s']} s；预注册：`{report['prereg']}`",
          f"- pass（任一条件命中 Q2-A + 硬约束全过）：**{report['pass']}**；accepted_conditions：{accepted}",
          f"- 硬约束全过：{all(hard.values())}；parse_failure_rate={raw['judge'].get('parse_failure_rate')}", "",
          "| rank | condition | word | layers | c | best axis | mean_delta | abs | same_sign | passed | axes_hit |",
          "|---:|---|---|---|---|---|---:|---:|---:|---|---|"]
    for i, r in enumerate(ranked, 1):
        md.append(f"| {i} | {r['name']} | {r['word']} | {r['layers']} | {r['c_values']} | {r['best_axis']} | {r['mean_delta']} | {r['abs_mean_delta']} | {r['same_sign']} | {r['condition_passed']} | {','.join(r['axes_hit']) or '-'} |")
    md += ["", "## 结论", "- 见上表；Q2-A 阈值未动；成功条件=任一条件 Q2-A 命中且硬约束全过；不 promote、不扩全量。"]
    out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[{args.tag}] pass={report['pass']} accepted={accepted} best={ranked[0]['name']} {ranked[0]['best_axis']} {ranked[0]['mean_delta']} {ranked[0]['same_sign']} elapsed={raw['elapsed_s']}s", flush=True)


if __name__ == "__main__":
    main()
