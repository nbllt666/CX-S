#!/usr/bin/env python3
"""全量 106 词阶段 B 初筛档（c=0.3, R_inj=1, N=30）：注入生成 + 同引擎归零盲评 + 统计。

- 复用 pilot3 baseline（30 prompt × 3 replica = 90，既有盲评，noise_floor=0）；
- 106 词 × 30 prompt × 1 = 3,180 次注入生成 + 3,180 次裁判 = 6,360 次 GEN；
- 不修改阈值、不自动 promote；106 词保持 draft；每阶段独立落报告。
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

REPORT_DIR = ROOT / "data" / "reports" / "motivation_v2"
OUT_DIR = REPORT_DIR / "etests" / "full106"
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT_RAW = OUT_DIR / "behavior_ab_raw_106_initial.json"
OUT_JSON = OUT_DIR / "behavior_acceptance_106_initial.json"
OUT_MD = OUT_DIR / "behavior_acceptance_106_initial.md"
PILOT3_RAW = REPORT_DIR / "behavior_ab_raw_pilot3.json"
GEN = ROOT / "data" / "generated" / "emotion171"
DEFAULT_TABLE = GEN / "option4" / "steer_vectors_loadable_full106_draft.json"
T0 = time.time()
C_VAL = 0.3


def log(msg: str) -> None:
    """带时间戳日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time()-T0:.1f}s)", flush=True)


def build_units_for_slot(calib_all: dict, layers: list[int], slot: int, c: float) -> list[dict]:
    """构造若干层 units（与 T7.build_unit 同公式）。"""
    units = []
    for layer in layers:
        cal = calib_all["layers"][str(int(layer))]
        p_bar = float(cal["p_bar"]); sigma = float(cal["sigma"]); h_norm = float(cal["h_norm"])
        units.append({
            "layer": int(layer), "dir_slot": int(slot),
            "layer_group": int(T7.LAYER_GROUP.get(str(cal.get("layer_group", "")), 0)),
            "alpha_abs": float(c * h_norm), "g": 1.0, "g_raw": 1.0,
            "p_bar": p_bar, "inv_sigma": 1.0 / sigma,
            "clamp_lo": p_bar - 3.0 * sigma, "clamp_hi": p_bar + 3.0 * sigma,
            "write_weight": [1.0], "unit_role": 0, "flags": 2, "pair_mode": 0, "opp_unit_index": -1,
        })
    return units


def nonzero_layers(table: dict, slot: int) -> list[int]:
    """从方向表找出该 slot 非零层。"""
    row = table["directions"][str(slot)]
    out = []
    for l in range(1, table.get("num_layers", 40)):
        v = row.get(str(l))
        if isinstance(v, list) and any(abs(x) > 0 for x in v[:64]):
            # 检查全零（前 64 个非零即认定非零，否则再查全量避免漏）
            if any(abs(x) > 0 for x in v):
                out.append(l)
    return out


def main() -> None:
    """入口。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", type=Path, default=DEFAULT_TABLE)
    args = ap.parse_args()
    from transformers import AutoTokenizer

    table_path = args.table.resolve()
    if not table_path.is_file():
        raise SystemExit(f"方向表不存在：{table_path}")
    table = json.loads(table_path.read_text(encoding="utf-8"))
    prompts_doc, prompts = P3.load_prompts()
    pilot_raw = json.loads(PILOT3_RAW.read_text(encoding="utf-8"))
    baseline_rows = pilot_raw["records"]["baseline"]
    assert len(baseline_rows) == P3.N_PROMPTS * P3.R_BASE and all(P3.rec_scores(r) is not None for r in baseline_rows)
    calib_all = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))
    reg = json.loads((GEN / "registration.json").read_text(encoding="utf-8"))
    pos_slots = {w: int(s) for w, s in reg["slots"]["positive"].items()}
    words_sorted = sorted(pos_slots.keys(), key=lambda w: pos_slots[w])
    missing = [str(pos_slots[w]) for w in words_sorted if str(pos_slots[w]) not in table["directions"]]
    if missing:
        raise SystemExit(f"方向表缺正槽位 {missing[:10]}（共 {len(missing)}）")
    layer_map = {w: nonzero_layers(table, pos_slots[w]) for w in words_sorted}
    for w in ("jealous", "afraid", "nostalgic"):
        log(f"word {w} slot={pos_slots[w]} nonzero_layers={layer_map[w]}")
    P3.TABLE = table_path
    argv = P3.build_argv()
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    table_sha = hashlib.sha256(table_path.read_bytes()).hexdigest()
    raw: dict = {
        "task": "全量 106 词阶段 B 初筛档（c=0.3, R_inj=1, N=30；baseline 复用 pilot3 90 条）",
        "protocol_version": P3.PROTOCOL_VERSION,
        "rubric_version": P3.RUBRIC_VERSION,
        "scope": P3.SCOPE,
        "started_at": P3.now_iso(),
        "elapsed_s": None,
        "engine_argv": argv,
        "table": P3.rel(table_path),
        "table_sha256": table_sha,
        "table_status": table.get("status"),
        "table_test_only": table.get("test_only"),
        "pilot3_raw_sha256": hashlib.sha256(PILOT3_RAW.read_bytes()).hexdigest(),
        "prompts": {"path": P3.rel(P3.PROMPTS_PATH), "sha256": hashlib.sha256(P3.PROMPTS_PATH.read_bytes()).hexdigest(), "n": len(prompts)},
        "words": words_sorted,
        "n_words": len(words_sorted),
        "c": C_VAL,
        "r_inj": 1,
        "generation_params": {"max_new": P3.MAX_NEW, "temperature": 0, "seed": 0},
        "judge": {"mode": "same_engine_zeroed_blind", "rubric_version": P3.RUBRIC_VERSION, "rubric_text": P3.RUBRIC_TEXT,
                  "judge_max_new": P3.JUDGE_MAX_NEW, "judge_temperature": 0, "judge_seed": 0,
                  "judge_shuffle_seed": P3.JUDGE_SHUFFLE_SEED, "parse_failure_count": 0, "parse_failures": [],
                  "judge_calls": 0, "retries": 0, "judge_steer_audit_violations": 0},
        "records": {},
        "phase_status": {},
        "audit_checks": {"injected_total": 0, "injected_identity_ok_count": 0,
                         "injected_inject_failures_sum": 0, "injected_audit_missing_count": 0,
                         "judge_steer_audit_violations": 0},
        "status": "running", "error": None,
    }
    P3.write_json_atomic(OUT_RAW, raw)
    engine = T7.Engine(argv)
    try:
        ready = P3.wait_ready(engine)
        raw["ready"] = ready
        log(f"READY: {ready[:140]}")
        req_id = 12000
        total_gen = len(words_sorted) * P3.N_PROMPTS
        done_gen = 0
        for wi, word in enumerate(words_sorted):
            slot = pos_slots[word]
            cond = f"{word}_c{C_VAL}"
            layers = layer_map[word] or [19]
            rows: list[dict] = []
            raw["records"][cond] = rows
            raw["phase_status"][cond] = "not_started"
            # 为每个词预构造 units（c 固定）
            units = build_units_for_slot(calib_all, layers, slot, C_VAL)
            for pi, p in enumerate(prompts):
                req_id += 1
                r = T7B.ask(engine, tokenizer, p["text"], T7.steer_line(req_id, units), P3.MAX_NEW)
                audit = r["audit"]
                rows.append({
                    "item_id": f"{cond}:p{pi:02d}:r0", "condition": cond, "prompt_id": p["prompt_id"],
                    "prompt_idx": pi, "replica": 0, "word": word, "c": C_VAL, "slot": slot,
                    "layers": layers, "alpha_abs": units[0]["alpha_abs"], "request_id": req_id,
                    "steer_ack": r["steer_ack"], "audit": audit,
                    "identity_ok": None if audit is None else audit.get("identity_ok"),
                    "inject_failures": None if audit is None else audit.get("inject_failures"),
                    "audit_units": None if audit is None else audit.get("units"),
                    "text": r["text"], "tokens": r["tokens"], "n_tokens": len(r["tokens"]),
                })
                done_gen += 1
            raw["phase_status"][cond] = f"done {len(rows)}/{P3.N_PROMPTS}"
            raw["audit_checks"]["injected_total"] = done_gen
            raw["audit_checks"]["injected_identity_ok_count"] = sum(
                1 for rr in raw["records"].values() for x in rr if x.get("identity_ok") is True)
            raw["audit_checks"]["injected_inject_failures_sum"] = sum(
                int(x.get("inject_failures") or 0) for rr in raw["records"].values() for x in rr)
            raw["audit_checks"]["injected_audit_missing_count"] = sum(
                1 for rr in raw["records"].values() for x in rr if x.get("audit") is None)
            P3.write_json_atomic(OUT_RAW, raw)
            if (wi + 1) % 5 == 0 or wi == len(words_sorted) - 1:
                log(f"inject {wi+1}/{len(words_sorted)} words ({done_gen}/{total_gen} GEN) last={cond}")
        # 归零
        engine.send(T7.steer_line(req_id + 1, [], enabled=False))
        zero_ack = None
        dl = time.time() + 180
        while time.time() < dl:
            it = engine.next_line(5.0)
            if it is None:
                break
            _, line = it
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                zero_ack = line; break
        raw["judge"]["zero_ack"] = zero_ack
        raw["judge"]["zero_ok"] = bool(zero_ack and zero_ack.startswith("STEER_OK") and '"units":0' in zero_ack)
        P3.write_json_atomic(OUT_RAW, raw)
        log(f"zero steer: {(zero_ack or '')[:120]}")
        # 盲评 3180 条
        all_rows = [rec for rr in raw["records"].values() for rec in rr]
        order = list(range(len(all_rows)))
        random.Random(P3.JUDGE_SHUFFLE_SEED).shuffle(order)
        raw["judge"]["judge_order_size"] = len(order)
        calls = 0; retries = 0; parse_failures = []; violations = 0
        for j, idx in enumerate(order):
            rec = all_rows[idx]
            pi = rec["prompt_idx"]
            jp = P3.JUDGE_TEMPLATE.replace("__USER__", prompts[pi]["text"]).replace("__OUT__", rec["text"])
            attempts = []; scores = None
            for attempt in range(2):
                r = T7B.ask(engine, tokenizer, jp, None, P3.JUDGE_MAX_NEW)
                calls += 1
                if attempt > 0:
                    retries += 1
                if r["audit"] is not None:
                    violations += 1
                attempts.append({"attempt": attempt + 1, "raw_text": r["text"], "n_tokens": len(r["tokens"]), "audit": r["audit"]})
                scores = P3.parse_scores_strict(r["text"])
                if scores is not None:
                    break
            parse_ok = scores is not None
            if not parse_ok:
                parse_failures.append(rec["item_id"])
            rec["judge"] = {"judge_idx": j, "scores": scores, "parse_ok": parse_ok, "attempts": len(attempts), "attempts_raw": attempts}
            if (j + 1) % 100 == 0:
                raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures),
                                     "parse_failures": list(parse_failures[:50]), "judge_steer_audit_violations": violations,
                                     "parse_failure_rate": P3.rnd(len(parse_failures) / len(order), 6)})
                raw["phase_status"]["judge_all"] = f"running {j+1}/{len(order)}"
                P3.write_json_atomic(OUT_RAW, raw)
                log(f"judge {j+1}/{len(order)} calls={calls} parse_failures={len(parse_failures)}")
        raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures),
                             "parse_failures": list(parse_failures), "judge_steer_audit_violations": violations,
                             "parse_failure_rate": P3.rnd(len(parse_failures) / len(order), 6)})
        raw["audit_checks"]["judge_steer_audit_violations"] = violations
        raw["phase_status"]["judge_all"] = "done"
        raw["engine_exit"] = engine.proc.poll()
        raw["finished_at"] = P3.now_iso()
        raw["elapsed_s"] = round(time.time() - T0, 1)
        raw["status"] = "complete"
        P3.write_json_atomic(OUT_RAW, raw)
        log(f"all done calls={calls} elapsed={raw['elapsed_s']}s")
    except Exception as exc:
        raw["error"] = repr(exc)
        raw["status"] = "error"
        raw["finished_at"] = P3.now_iso()
        raw["elapsed_s"] = round(time.time() - T0, 1)
        P3.write_json_atomic(OUT_RAW, raw)
        raise
    finally:
        try:
            engine.close()
        except Exception:
            pass

    # 统计
    noise_floor_max = 0.0
    summary = {}; condition_results = {}; word_evidence = {}; accepted_words = []; rejected_words = []
    for word in words_sorted:
        cond = f"{word}_c{C_VAL}"
        rows = raw["records"][cond]
        stats = P3.compute_condition_stats(rows, baseline_rows, P3.N_PROMPTS, P3.R_BASE, 1, noise_floor_max)
        summary[cond] = {axis: stats["axes"][axis] for axis in P3.AXES}
        condition_results[cond] = {k: stats[k] for k in ("condition_passed", "condition_valid", "n_axes_hit", "axes_hit", "missing_prompt_count", "missing_rate", "missing_score_count", "missing_score_rate")}
        word_evidence[word] = {cond: [{"axis": a, "mean_delta": stats["axes"][a]["mean_delta"], "abs_mean_delta": stats["axes"][a]["abs_mean_delta"], "n_same_sign": stats["axes"][a]["n_same_sign"], "same_sign_ratio": stats["axes"][a]["same_sign_ratio"], "hit": stats["axes"][a]["hit"]} for a in P3.AXES]}
        if stats["condition_passed"]:
            accepted_words.append(word)
        else:
            rejected_words.append(word)
    hard = {
        "zero_ok": bool(raw["judge"].get("zero_ok")),
        "inject_failures_zero": int(raw["audit_checks"]["injected_inject_failures_sum"] or 0) == 0,
        "audit_missing_zero": int(raw["audit_checks"]["injected_audit_missing_count"] or 0) == 0,
        "all_identity_ok": raw["audit_checks"]["injected_identity_ok_count"] == raw["audit_checks"]["injected_total"],
        "parse_failure_rate_lt_0.05": (raw["judge"].get("parse_failure_rate") or 0) < 0.05,
        "judge_no_steer_audit": int(raw["judge"].get("judge_steer_audit_violations") or 0) == 0,
    }
    pass_value = bool(len(accepted_words) > 0 and all(hard.values()))
    report = {
        "task": "全量 106 词阶段 B 初筛档（c=0.3, R_inj=1, N=30；baseline 复用 pilot3）",
        "protocol_version": P3.PROTOCOL_VERSION, "scope": P3.SCOPE, "generated_at": P3.now_iso(),
        "elapsed_s": raw["elapsed_s"], "pass": pass_value, "accepted_words": accepted_words,
        "rejected_words": rejected_words, "n_words": len(words_sorted),
        "criteria_params": {"min_abs_mean_delta": P3.MIN_ABS_MEAN_DELTA, "min_same_sign_count": P3.MIN_SAME_SIGN_COUNT,
                            "noise_margin": P3.NOISE_MARGIN, "max_noise_floor": P3.MAX_NOISE_FLOOR,
                            "n_prompts": P3.N_PROMPTS, "r_base": P3.R_BASE, "r_inj": 1, "c_values": [C_VAL]},
        "table": raw["table"], "table_sha256": table_sha,
        "summary": summary, "condition_results": condition_results, "word_evidence": word_evidence,
        "hard_checks": hard, "notes": "阶段 B 初筛档全量 106 词探索验收；不改判据、不自动 promote；106 词保持 draft；横向比较仅代表该协议样本下的弱效应/无效应。",
        "raw_outputs": P3.rel(OUT_RAW),
    }
    P3.write_json_atomic(OUT_JSON, report)
    md = [f"# 全量 106 词阶段 B 初筛档报告", "",
          f"- 生成：{report['generated_at']}；耗时：{report['elapsed_s']} s；c={C_VAL}；R_inj=1；N=30；表：`{raw['table']}`",
          f"- pass：**{pass_value}**；accepted_words（{len(accepted_words)}）：`{accepted_words[:30]}{'...' if len(accepted_words)>30 else ''}`",
          f"- rejected_words：{len(rejected_words)}；hard_checks：`{json.dumps(hard, ensure_ascii=False)}`",
          "",
          "| word | best axis | mean_delta | abs | same_sign | condition_passed |",
          "|---|---|---:|---:|---:|---|"]
    rows_md = []
    for w in words_sorted:
        cond = f"{w}_c{C_VAL}"
        axes = summary[cond]
        best = max(P3.AXES, key=lambda a: abs(axes[a]["mean_delta"] or 0))
        b = axes[best]
        rows_md.append((w, best, b["mean_delta"], b["abs_mean_delta"], b["same_sign_ratio"], condition_results[cond]["condition_passed"]))
    for r in sorted(rows_md, key=lambda x: -(x[3] or 0))[:30]:
        md.append(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} |")
    md += ["", "（仅按 abs mean_delta 列前 30 词；完整逐词表见 JSON `summary`）", "", "## 结论",
           f"- accepted_words 数：{len(accepted_words)}/{len(words_sorted)}；pass={pass_value}；不自动 promote。" ]
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[stage_b] pass={pass_value} accepted={len(accepted_words)}/{len(words_sorted)} elapsed={raw['elapsed_s']}s", flush=True)


if __name__ == "__main__":
    main()
