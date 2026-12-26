#!/usr/bin/env python3
"""预注册换杠杆 P1 诊断：H1 换层单层扫描 + H2 同层多方向组合（3 词）。"""
from __future__ import annotations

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
OUT_RAW = OUT_DIR / "lever_diag_p1_raw.json"
OUT_JSON = OUT_DIR / "lever_diag_p1.json"
OUT_MD = OUT_DIR / "lever_diag_p1.md"
GEN = ROOT / "data" / "generated" / "emotion171"
TABLE = GEN / "option4" / "steer_vectors_loadable_diag_p1.json"
PILOT3_RAW = ROOT / "data" / "reports" / "motivation_v2" / "behavior_ab_raw_pilot3.json"
WORDS = ("jealous", "afraid", "nostalgic")
TARGET_SLOTS = {"jealous": 71, "afraid": 85, "nostalgic": 45}
LAYERS = (9, 14, 19, 24, 29)
MIX = {
    "jealous": {"target": 220, "neighbors": [221, 222], "neighbor_words": ["envious", "aggrieved"]},
    "afraid": {"target": 223, "neighbors": [224, 225], "neighbor_words": ["fearful", "panicked"]},
    "nostalgic": {"target": 226, "neighbors": [227, 228], "neighbor_words": ["longing", "sentimental"]},
}
MIX_MODES = {"mix_sum0.3": 0.1, "mix_each0.3": 0.3}
T0 = time.time()


def log(msg: str) -> None:
    """日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time()-T0:.1f}s)", flush=True)


def build_unit(cal: dict, layer: int, slot: int, c: float) -> dict:
    """按 t7_inject.build_unit 同公式构造指定层 unit。"""
    p_bar = float(cal["p_bar"]); sigma = float(cal["sigma"]); h_norm = float(cal["h_norm"])
    return {
        "layer": int(layer), "dir_slot": int(slot),
        "layer_group": int(T7.LAYER_GROUP.get(str(cal.get("layer_group", "")), 0)),
        "alpha_abs": float(c * h_norm), "g": 1.0, "g_raw": 1.0,
        "p_bar": p_bar, "inv_sigma": 1.0 / sigma,
        "clamp_lo": p_bar - 3.0 * sigma, "clamp_hi": p_bar + 3.0 * sigma,
        "write_weight": [1.0], "unit_role": 0, "flags": 2, "pair_mode": 0, "opp_unit_index": -1,
    }


def build_conditions(calib: dict) -> list[dict]:
    """生成预注册条件（顺序固定）。"""
    conds = []
    for layer in LAYERS:
        for w in WORDS:
            slot = TARGET_SLOTS[w]
            units = [build_unit(calib[str(layer)], layer, slot, 0.3)]
            conds.append({"name": f"{w}_L{layer}", "kind": "H1_layer", "word": w, "layer": layer,
                          "c_each": 0.3, "units": units, "slots": [slot]})
    for mode, c_each in MIX_MODES.items():
        for w in WORDS:
            info = MIX[w]
            units = [build_unit(calib["19"], 19, s, c_each) for s in [info["target"]] + info["neighbors"]]
            conds.append({"name": f"{w}_{mode}", "kind": "H2_mix", "word": w, "layer": 19,
                          "mode": mode, "c_each": c_each, "units": units, "slots": [info["target"]] + info["neighbors"]})
    return conds


def main() -> None:
    """执行 P1。"""
    from transformers import AutoTokenizer
    prompts_doc, prompts = P3.load_prompts()
    pilot_raw = json.loads(PILOT3_RAW.read_text(encoding="utf-8"))
    baseline_rows = pilot_raw["records"]["baseline"]
    assert len(baseline_rows) == 90 and all(P3.rec_scores(r) is not None for r in baseline_rows)
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    calib = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))["layers"]
    conds = build_conditions(calib)
    log(f"conditions={len(conds)} (H1={sum(1 for c in conds if c['kind']=='H1_layer')}, H2={sum(1 for c in conds if c['kind']=='H2_mix')}); "
        f"expected GEN={len(conds)*30*2}")
    P3.TABLE = TABLE
    argv = P3.build_argv()
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    raw = {
        "task": "预注册换杠杆 P1 诊断（H1 单层扫描 + H2 多方向组合，3 词）",
        "prereg": "data/reports/motivation_v2/etests/diag_preregistration_levers.md",
        "protocol_version": P3.PROTOCOL_VERSION, "rubric_version": P3.RUBRIC_VERSION, "scope": P3.SCOPE,
        "started_at": P3.now_iso(), "engine_argv": argv, "table": P3.rel(TABLE),
        "table_sha256": hashlib.sha256(TABLE.read_bytes()).hexdigest(),
        "pilot3_raw_sha256": hashlib.sha256(PILOT3_RAW.read_bytes()).hexdigest(),
        "prompts": {"path": P3.rel(P3.PROMPTS_PATH), "sha256": hashlib.sha256(P3.PROMPTS_PATH.read_bytes()).hexdigest(), "n": len(prompts)},
        "conditions_meta": [{k: c[k] for k in ("name", "kind", "word", "layer", "slots") if k in c} |
                            ({"mode": c.get("mode"), "c_each": c["c_each"]} if c["kind"] == "H2_mix" else {}) for c in conds],
        "generation_params": {"max_new": P3.MAX_NEW, "temperature": 0, "seed": 0, "r_inj": 1},
        "judge": {"mode": "same_engine_zeroed_blind", "rubric_version": P3.RUBRIC_VERSION, "rubric_text": P3.RUBRIC_TEXT,
                  "judge_max_new": P3.JUDGE_MAX_NEW, "judge_shuffle_seed": P3.JUDGE_SHUFFLE_SEED},
        "records": {}, "phase_status": {},
        "audit_checks": {"injected_total": 0, "injected_identity_ok_count": 0, "injected_inject_failures_sum": 0,
                         "injected_audit_missing_count": 0, "judge_steer_audit_violations": 0},
        "status": "running", "error": None,
    }
    P3.write_json_atomic(OUT_RAW, raw)
    engine = T7.Engine(argv)
    try:
        ready = P3.wait_ready(engine); raw["ready"] = ready; log(f"READY {ready[:100]}")
        req_id = 17000
        total_inj = len(conds) * 30
        done = 0
        for ci, c in enumerate(conds):
            name = c["name"]; units = c["units"]; rows = []
            raw["records"][name] = rows; raw["phase_status"][name] = "not_started"
            for pi, p in enumerate(prompts):
                req_id += 1
                r = T7B.ask(engine, tokenizer, p["text"], T7.steer_line(req_id, units), P3.MAX_NEW)
                audit = r["audit"]
                rows.append({"item_id": f"{name}:p{pi:02d}:r0", "condition": name, "kind": c["kind"], "word": c["word"],
                             "prompt_id": p["prompt_id"], "prompt_idx": pi, "replica": 0, "layer": c["layer"],
                             "slots": c["slots"], "n_units": len(units), "alpha_abs_0": units[0]["alpha_abs"],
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
            P3.write_json_atomic(OUT_RAW, raw)
            if (ci + 1) % 3 == 0 or ci == len(conds) - 1:
                log(f"inject {ci+1}/{len(conds)} {name} done ({done}/{total_inj} GEN)")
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
        P3.write_json_atomic(OUT_RAW, raw)
        log(f"zero steer OK={raw['judge']['zero_ok']}")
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
            if (j + 1) % 60 == 0:
                raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures),
                                     "parse_failures": list(parse_failures[:100]), "judge_steer_audit_violations": violations,
                                     "parse_failure_rate": P3.rnd(len(parse_failures)/len(order), 6)})
                raw["phase_status"]["judge_all"] = f"running {j+1}/{len(order)}"
                P3.write_json_atomic(OUT_RAW, raw)
                log(f"judge {j+1}/{len(order)} calls={calls} parse_fail={len(parse_failures)}")
        raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures),
                             "parse_failures": list(parse_failures), "judge_steer_audit_violations": violations,
                             "parse_failure_rate": P3.rnd(len(parse_failures)/len(order), 6)})
        raw["audit_checks"]["judge_steer_audit_violations"] = violations
        raw["phase_status"]["judge_all"] = "done"
        raw["finished_at"] = P3.now_iso(); raw["elapsed_s"] = round(time.time() - T0, 1); raw["status"] = "complete"
        P3.write_json_atomic(OUT_RAW, raw)
        log(f"all done elapsed={raw['elapsed_s']}s")
    except Exception as exc:
        raw["error"] = repr(exc); raw["status"] = "error"; raw["finished_at"] = P3.now_iso(); raw["elapsed_s"] = round(time.time() - T0, 1)
        P3.write_json_atomic(OUT_RAW, raw); raise
    finally:
        try: engine.close()
        except Exception: pass

    # 统计
    summary = {}; cond_results = {}; accepted = []
    for c in conds:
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
    for c in conds:
        name = c["name"]; st = summary[name]
        best_axis = max(P3.AXES, key=lambda a: abs(st[a]["mean_delta"] or 0))
        b = st[best_axis]
        ranked.append({"name": name, "kind": c["kind"], "word": c["word"], "best_axis": best_axis,
                       "mean_delta": b["mean_delta"], "abs_mean_delta": b["abs_mean_delta"],
                       "same_sign": b["same_sign_ratio"], "condition_passed": cond_results[name]["condition_passed"],
                       "axes_hit": cond_results[name]["axes_hit"]})
    ranked.sort(key=lambda r: -(r["abs_mean_delta"] or 0))
    report = {"task": raw["task"], "prereg": raw["prereg"], "generated_at": P3.now_iso(), "elapsed_s": raw["elapsed_s"],
              "protocol_version": P3.PROTOCOL_VERSION, "scope": P3.SCOPE,
              "pass": bool(accepted and all(hard.values())), "accepted_conditions": accepted,
              "hard_checks": hard, "summary": summary, "condition_results": cond_results, "ranked": ranked,
              "table": raw["table"], "notes": "预注册 P1 换杠杆诊断（H1 换层/H2 多方向组合）；不改阈值、不 promote、不上全量；成功判据=任一条件 Q2-A condition_passed 且硬约束全过。"}
    P3.write_json_atomic(OUT_JSON, report)
    md = ["# 预注册换杠杆 P1 诊断结果（H1 换层 + H2 多方向组合，3 词）", "",
          f"- 生成：{report['generated_at']}；耗时 {report['elapsed_s']} s；预注册：`{report['prereg']}`",
          f"- pass（任一条件命中 Q2-A + 硬约束全过）：**{report['pass']}**；accepted_conditions：{accepted}",
          f"- 硬约束全过：{all(hard.values())}；parse_failure_rate={raw['judge'].get('parse_failure_rate')}", "",
          "| rank | condition | kind | best axis | mean_delta | abs | same_sign | passed | axes_hit |",
          "|---:|---|---|---|---:|---:|---:|---|---|"]
    for i, r in enumerate(ranked, 1):
        md.append(f"| {i} | {r['name']} | {r['kind']} | {r['best_axis']} | {r['mean_delta']} | {r['abs_mean_delta']} | {r['same_sign']} | {r['condition_passed']} | {','.join(r['axes_hit']) or '-'} |")
    md += ["", "## 结论", "- 见上表；任一条件达到 1.0 & 20/30 且硬约束全过才算成功；否则如实报告换层/组合在本 3 词上不足，不扩全量、不改阈值、不 promote。"]
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[P1] pass={report['pass']} accepted={accepted} best={ranked[0]['name']} {ranked[0]['best_axis']} {ranked[0]['mean_delta']} {ranked[0]['same_sign']} elapsed={raw['elapsed_s']}s", flush=True)


if __name__ == "__main__":
    main()
