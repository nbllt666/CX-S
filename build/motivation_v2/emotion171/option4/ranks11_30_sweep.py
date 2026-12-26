#!/usr/bin/env python3
"""全量 106 词初筛 ranks 11–30 的饱和档复测（c=0.5，R_inj=1）——诊断性，不 promote。

选择依据：全量初筛 stage_b_analysis 排名 11–30（按 best |mean_delta|）；selection bias 已声明。
"""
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

FULL = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "full106"
OUT_RAW = FULL / "ranks11_30_c05_raw.json"
OUT_JSON = FULL / "ranks11_30_c05.json"
OUT_MD = FULL / "ranks11_30_c05.md"
GEN = ROOT / "data" / "generated" / "emotion171"
TABLE = GEN / "option4" / "steer_vectors_loadable_full106_contrast_single.json"
PILOT3_RAW = ROOT / "data" / "reports" / "motivation_v2" / "behavior_ab_raw_pilot3.json"
TOP_WORDS = ("annoyed", "hopeless", "impatient", "confident", "determined", "panicked", "bewildered", "afraid", "guilty", "content", "relieved", "exhausted", "embarrassed", "pity", "envious", "bored", "safe_secure", "playful", "bitter", "trusting")
C_VAL = 0.5
R_INJ = 1
T0 = time.time()


def log(msg: str) -> None:
    """日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time()-T0:.1f}s)", flush=True)


def main() -> None:
    """执行边界词 c=0.5 R_inj=2 复测。"""
    from transformers import AutoTokenizer
    prompts_doc, prompts = P3.load_prompts()
    pilot_raw = json.loads(PILOT3_RAW.read_text(encoding="utf-8"))
    baseline_rows = pilot_raw["records"]["baseline"]
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    reg = json.loads((GEN / "registration.json").read_text(encoding="utf-8"))
    pos = {w: int(s) for w, s in reg["slots"]["positive"].items()}
    calib = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))["layers"]["19"]
    for w in TOP_WORDS:
        if str(pos[w]) not in table["directions"]:
            raise SystemExit(f"table missing slot {w}")
    P3.TABLE = TABLE
    argv = P3.build_argv()
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    raw = {
        "task": f"全量初筛 ranks 11–30 饱和档复测（c={C_VAL}, R_inj={R_INJ}, N=30）",
        "selection": {"source": "data/reports/motivation_v2/etests/full106/stage_b_analysis.md",
                      "criterion": "ranks 11-30 by best_abs_mean_delta (top10 already tested c=0.5 R_inj=2)", "selection_bias": True, "words": list(TOP_WORDS)},
        "protocol_version": P3.PROTOCOL_VERSION, "rubric_version": P3.RUBRIC_VERSION, "scope": P3.SCOPE,
        "started_at": P3.now_iso(), "engine_argv": argv, "table": P3.rel(TABLE),
        "table_sha256": hashlib.sha256(TABLE.read_bytes()).hexdigest(), "c": C_VAL, "r_inj": R_INJ,
        "prompts": {"path": P3.rel(P3.PROMPTS_PATH), "sha256": hashlib.sha256(P3.PROMPTS_PATH.read_bytes()).hexdigest(), "n": len(prompts)},
        "generation_params": {"max_new": P3.MAX_NEW, "temperature": 0, "seed": 0},
        "judge": {"mode": "same_engine_zeroed_blind", "rubric_version": P3.RUBRIC_VERSION, "rubric_text": P3.RUBRIC_TEXT,
                  "judge_max_new": P3.JUDGE_MAX_NEW, "judge_shuffle_seed": P3.JUDGE_SHUFFLE_SEED},
        "records": {}, "phase_status": {}, "audit_checks": {"injected_total": 0, "injected_identity_ok_count": 0,
                                                              "injected_inject_failures_sum": 0, "injected_audit_missing_count": 0,
                                                              "judge_steer_audit_violations": 0},
        "status": "running", "error": None,
    }
    P3.write_json_atomic(OUT_RAW, raw)
    engine = T7.Engine(argv)
    try:
        ready = P3.wait_ready(engine); raw["ready"] = ready; log(f"READY {ready[:100]}")
        req_id = 16000
        for w in TOP_WORDS:
            slot = pos[w]; cond = f"{w}_c{C_VAL}"
            unit = T7.build_unit(calib, slot, C_VAL)
            rows = []; raw["records"][cond] = rows; raw["phase_status"][cond] = "not_started"
            for rep in range(R_INJ):
                for pi, p in enumerate(prompts):
                    req_id += 1
                    r = T7B.ask(engine, tokenizer, p["text"], T7.steer_line(req_id, [unit]), P3.MAX_NEW)
                    audit = r["audit"]
                    rows.append({"item_id": f"{cond}:p{pi:02d}:r{rep}", "condition": cond, "prompt_id": p["prompt_id"],
                                 "prompt_idx": pi, "replica": rep, "word": w, "c": C_VAL, "slot": slot,
                                 "alpha_abs": unit["alpha_abs"], "request_id": req_id, "steer_ack": r["steer_ack"],
                                 "audit": audit, "identity_ok": None if audit is None else audit.get("identity_ok"),
                                 "inject_failures": None if audit is None else audit.get("inject_failures"),
                                 "audit_units": None if audit is None else audit.get("units"),
                                 "text": r["text"], "tokens": r["tokens"], "n_tokens": len(r["tokens"])})
                raw["phase_status"][cond] = f"running {len(rows)}/30"
                P3.write_json_atomic(OUT_RAW, raw)
            raw["phase_status"][cond] = "done 30/30"
            raw["audit_checks"]["injected_total"] = sum(len(v) for v in raw["records"].values())
            raw["audit_checks"]["injected_identity_ok_count"] = sum(1 for v in raw["records"].values() for x in v if x.get("identity_ok") is True)
            raw["audit_checks"]["injected_inject_failures_sum"] = sum(int(x.get("inject_failures") or 0) for v in raw["records"].values() for x in v)
            raw["audit_checks"]["injected_audit_missing_count"] = sum(1 for v in raw["records"].values() for x in v if x.get("audit") is None)
            P3.write_json_atomic(OUT_RAW, raw)
            log(f"inject {w} done ({raw['audit_checks']['injected_total']}/600)")
        engine.send(T7.steer_line(req_id + 1, [], enabled=False))
        zero_ack = None; dl = time.time() + 180
        while time.time() < dl:
            it = engine.next_line(5.0)
            if it is None: break
            _, line = it
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                zero_ack = line; break
        raw["judge"]["zero_ack"] = zero_ack; raw["judge"]["zero_ok"] = bool(zero_ack and zero_ack.startswith("STEER_OK") and '"units":0' in zero_ack)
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
                raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures), "parse_failures": list(parse_failures), "judge_steer_audit_violations": violations})
                P3.write_json_atomic(OUT_RAW, raw)
                log(f"judge {j+1}/{len(order)} parse_fail={len(parse_failures)}")
        raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures), "parse_failures": list(parse_failures), "judge_steer_audit_violations": violations, "parse_failure_rate": P3.rnd(len(parse_failures)/len(order), 6)})
        raw["audit_checks"]["judge_steer_audit_violations"] = violations
        raw["finished_at"] = P3.now_iso(); raw["elapsed_s"] = round(time.time() - T0, 1); raw["status"] = "complete"
        P3.write_json_atomic(OUT_RAW, raw)
    except Exception as exc:
        raw["error"] = repr(exc); raw["status"] = "error"; raw["finished_at"] = P3.now_iso(); raw["elapsed_s"] = round(time.time() - T0, 1)
        P3.write_json_atomic(OUT_RAW, raw); raise
    finally:
        try: engine.close()
        except Exception: pass

    summary = {}; conds = {}; accepted = []; rejected = []
    for w in TOP_WORDS:
        cond = f"{w}_c{C_VAL}"
        st = P3.compute_condition_stats(raw["records"][cond], baseline_rows, P3.N_PROMPTS, P3.R_BASE, R_INJ, 0.0)
        summary[cond] = {a: st["axes"][a] for a in P3.AXES}
        conds[cond] = {k: st[k] for k in ("condition_passed", "condition_valid", "n_axes_hit", "axes_hit", "missing_prompt_count", "missing_rate", "missing_score_count", "missing_score_rate")}
        (accepted if st["condition_passed"] else rejected).append(w)
    hard = {"zero_ok": bool(raw["judge"].get("zero_ok")), "inject_failures_zero": raw["audit_checks"]["injected_inject_failures_sum"] == 0,
            "audit_missing_zero": raw["audit_checks"]["injected_audit_missing_count"] == 0,
            "all_identity_ok": raw["audit_checks"]["injected_identity_ok_count"] == raw["audit_checks"]["injected_total"],
            "parse_failure_rate_lt_0.05": (raw["judge"].get("parse_failure_rate") or 0) < 0.05,
            "judge_no_steer_audit": raw["judge"].get("judge_steer_audit_violations", 0) == 0}
    report = {"task": raw["task"], "generated_at": P3.now_iso(), "elapsed_s": raw["elapsed_s"],
              "selection": raw["selection"], "c": C_VAL, "r_inj": R_INJ, "pass": bool(accepted and all(hard.values())),
              "accepted_words": accepted, "rejected_words": rejected, "summary": summary, "condition_results": conds,
              "hard_checks": hard, "table": raw["table"], "notes": "基于全量初筛 ranks 11–30 的选择偏差诊断；c=0.5 为饱和档（clamp 全量命中）；不改阈值、不 promote；106 方向保持 draft。"}
    P3.write_json_atomic(OUT_JSON, report)
    md = ["# 全量初筛 top10 边界词复测（c=0.5 饱和档，R_inj=2）", "",
          f"- 生成：{report['generated_at']}；耗时 {report['elapsed_s']} s；selection bias=True（ranks 11–30 by best|Δ| from 初筛；top10 已另行 c=0.5 R_inj=2 复测）",
          f"- pass：**{report['pass']}**；accepted：{accepted}；硬约束全过：{all(hard.values())}；解析失败率：{raw['judge'].get('parse_failure_rate')}", "",
          "| word | best axis | mean_delta | abs | same_sign | passed |", "|---|---|---:|---:|---:|---|"]
    for w in TOP_WORDS:
        cond = f"{w}_c{C_VAL}"; st = summary[cond]
        best = max(P3.AXES, key=lambda a: abs(st[a]["mean_delta"] or 0)); b = st[best]
        md.append(f"| {w} | {best} | {b['mean_delta']} | {b['abs_mean_delta']} | {b['same_sign_ratio']} | {conds[cond]['condition_passed']} |")
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[boundary] pass={report['pass']} accepted={accepted} elapsed={raw['elapsed_s']}s", flush=True)


if __name__ == "__main__":
    main()
