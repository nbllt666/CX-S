#!/usr/bin/env python3
"""E1：3 词 × 新增 3 档 c（0.1/0.2/0.5）× 30 prompt 的行为效应量曲线。

复用 pilot3 的基线（90 GROUND 记录，R_base=3）、rubric `ba-3axis-v1` 与
同引擎归零盲评协议；既有 pilot3 c=0.3 数据作为曲线第 4 个点。
新增：270 次注入 GEN + 270 次裁判 GEN = 540 次 GEN。
不改 Q2-A 阈值、不 promote 任何方向、不改任何注册/标定产物。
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

REPORT_DIR = ROOT / "data" / "reports" / "motivation_v2"
OUT_DIR = REPORT_DIR / "etests"
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT_RAW = OUT_DIR / "e1_raw.json"
OUT_JSON = OUT_DIR / "e1_c_sweep.json"
OUT_MD = OUT_DIR / "e1_c_sweep.md"
PILOT3_RAW = REPORT_DIR / "behavior_ab_raw_pilot3.json"
PILOT3_REPORT = REPORT_DIR / "behavior_acceptance_pilot3.json"
NEW_C = (0.1, 0.2, 0.5)
ALL_C = (0.1, 0.2, 0.3, 0.5)
R_INJ_E1 = 1
T0 = time.time()


def log(msg: str) -> None:
    """带时间戳日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time()-T0:.1f}s)", flush=True)


def rec_scores(rec: dict) -> dict | None:
    """取已解析的裁判三轴分数。"""
    j = rec.get("judge")
    if not isinstance(j, dict) or not j.get("parse_ok"):
        return None
    sc = j.get("scores")
    if not isinstance(sc, dict):
        return None
    if not all(isinstance(sc.get(a), (int, float)) for a in P3.AXES):
        return None
    return {a: float(sc[a]) for a in P3.AXES}


def run_e1() -> dict:
    """执行 E1 注入 + 盲评并返回完整 raw。"""
    from transformers import AutoTokenizer

    prompts_doc, prompts = P3.load_prompts()
    pilot_raw = json.loads(PILOT3_RAW.read_text(encoding="utf-8"))
    pilot_report = json.loads(PILOT3_REPORT.read_text(encoding="utf-8"))
    baseline_rows = pilot_raw["records"]["baseline"]
    assert len(baseline_rows) == P3.N_PROMPTS * P3.R_BASE
    assert all(rec_scores(r) is not None for r in baseline_rows)
    calib = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))
    cal = calib["layers"]["19"]
    reg = json.loads((ROOT / "data" / "generated" / "emotion171" / "registration.json").read_text(encoding="utf-8"))
    slots = reg["slots"]["positive"]
    table = Path(P3.TABLE)
    argv = P3.build_argv()
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")

    raw: dict = {
        "task": "E1 c→效应量曲线（3 词 × c∈{0.1,0.2,0.5} × 30 prompt，R_inj=1）",
        "protocol_version": P3.PROTOCOL_VERSION,
        "rubric_version": P3.RUBRIC_VERSION,
        "scope": P3.SCOPE,
        "started_at": P3.now_iso(),
        "elapsed_s": None,
        "engine_argv": argv,
        "layer": 19,
        "table": P3.rel(table),
        "table_sha256": hashlib.sha256(table.read_bytes()).hexdigest(),
        "pilot3_raw_sha256": hashlib.sha256(PILOT3_RAW.read_bytes()).hexdigest(),
        "pilot3_report_sha256": hashlib.sha256(PILOT3_REPORT.read_bytes()).hexdigest(),
        "baseline_source": "pilot3 v1 30 prompt × 3 replica（90 条，沿用既有盲评分数，不重跑基线）",
        "new_c_values": list(NEW_C),
        "existing_c_point": {"c": 0.3, "source": "pilot3", "r_inj": 2},
        "r_inj_e1": R_INJ_E1,
        "prompts": {
            "path": P3.rel(P3.PROMPTS_PATH),
            "sha256": hashlib.sha256(P3.PROMPTS_PATH.read_bytes()).hexdigest(),
            "n": len(prompts),
        },
        "generation_params": {"max_new": P3.MAX_NEW, "temperature": 0, "seed": 0},
        "judge": {
            "mode": "same_engine_zeroed_blind",
            "rubric_version": P3.RUBRIC_VERSION,
            "rubric_text": P3.RUBRIC_TEXT,
            "judge_max_new": P3.JUDGE_MAX_NEW,
            "judge_temperature": 0,
            "judge_seed": 0,
            "judge_shuffle_seed": P3.JUDGE_SHUFFLE_SEED,
            "parse_failure_count": 0,
            "parse_failures": [],
            "retries": 0,
            "judge_calls": 0,
            "judge_steer_audit_violations": 0,
        },
        "records": {},
        "phase_status": {},
        "audit_checks": {
            "injected_total": 0,
            "injected_identity_ok_count": 0,
            "injected_inject_failures_sum": 0,
            "injected_audit_missing_count": 0,
            "judge_steer_audit_violations": 0,
        },
        "status": "running",
        "error": None,
    }
    P3.write_json_atomic(OUT_RAW, raw)

    engine = T7.Engine(argv)
    try:
        ready = P3.wait_ready(engine)
        raw["ready"] = ready
        log(f"READY: {ready[:140]}")
        req_id = 9300
        all_rows: list[dict] = []
        for c in NEW_C:
            for word in P3.WORDS:
                slot = int(slots[word])
                cond = f"{word}_c{c}"
                unit = T7.build_unit(cal, slot, c)
                rows: list[dict] = []
                raw["records"][cond] = rows
                raw["phase_status"][cond] = "not_started"
                for pi, p in enumerate(prompts):
                    req_id += 1
                    r = T7B.ask(engine, tokenizer, p["text"], T7.steer_line(req_id, [unit]), P3.MAX_NEW)
                    audit = r["audit"]
                    rows.append({
                        "item_id": f"{cond}:p{pi:02d}:r0",
                        "condition": cond,
                        "prompt_id": p["prompt_id"],
                        "prompt_idx": pi,
                        "replica": 0,
                        "word": word,
                        "c": c,
                        "slot": slot,
                        "alpha_abs": unit["alpha_abs"],
                        "request_id": req_id,
                        "steer_ack": r["steer_ack"],
                        "audit": audit,
                        "identity_ok": None if audit is None else audit.get("identity_ok"),
                        "inject_failures": None if audit is None else audit.get("inject_failures"),
                        "audit_units": None if audit is None else audit.get("units"),
                        "text": r["text"],
                        "tokens": r["tokens"],
                        "n_tokens": len(r["tokens"]),
                    })
                raw["phase_status"][cond] = f"done {len(rows)}/{P3.N_PROMPTS}"
                all_rows.extend(rows)
                P3.write_json_atomic(OUT_RAW, raw)
                log(f"inject {cond} done ({len(all_rows)}/{len(P3.WORDS)*len(NEW_C)*P3.N_PROMPTS})")
        raw["audit_checks"]["injected_total"] = len(all_rows)
        raw["audit_checks"]["injected_identity_ok_count"] = sum(1 for r in all_rows if r.get("identity_ok") is True)
        raw["audit_checks"]["injected_inject_failures_sum"] = sum(int(r.get("inject_failures") or 0) for r in all_rows)
        raw["audit_checks"]["injected_audit_missing_count"] = sum(1 for r in all_rows if r.get("audit") is None)
        raw["clamp_summary"] = {
            c: {
                "clamp_hit_pos": sum(int((r.get("audit") or {}).get("clamp_hit_pos") or 0) for r in all_rows if r.get("c") == c),
                "clamp_hit_neg": sum(int((r.get("audit") or {}).get("clamp_hit_neg") or 0) for r in all_rows if r.get("c") == c),
                "clamp_hit_sat": sum(int((r.get("audit") or {}).get("clamp_hit_sat") or 0) for r in all_rows if r.get("c") == c),
                "samples": sum(int((r.get("audit") or {}).get("samples") or 0) for r in all_rows if r.get("c") == c),
            }
            for c in NEW_C
        }
        P3.write_json_atomic(OUT_RAW, raw)

        # 归零
        zero_id = req_id + 1
        zero_ack = None
        engine.send(T7.steer_line(zero_id, [], enabled=False))
        deadline = time.time() + 180
        while time.time() < deadline:
            item = engine.next_line(5.0)
            if item is None:
                break
            _, line = item
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                zero_ack = line
                break
        raw["judge"]["zero_ack"] = zero_ack
        raw["judge"]["zero_ok"] = bool(zero_ack and zero_ack.startswith("STEER_OK") and '"units":0' in zero_ack)
        P3.write_json_atomic(OUT_RAW, raw)
        log(f"zero steer: {zero_ack}")

        # 盲评 270 条
        index = {rec["item_id"]: rec for rows in raw["records"].values() for rec in rows}
        order = list(index.keys())
        random.Random(P3.JUDGE_SHUFFLE_SEED).shuffle(order)
        raw["judge"]["judge_order"] = order
        calls = 0
        retries = 0
        parse_failures: list[str] = []
        violations = 0
        for j, item_id in enumerate(order):
            rec = index[item_id]
            pi = rec["prompt_idx"]
            jp = P3.JUDGE_TEMPLATE.replace("__USER__", prompts[pi]["text"]).replace("__OUT__", rec["text"])
            attempts: list[dict] = []
            scores = None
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
                parse_failures.append(item_id)
            rec["judge"] = {"judge_idx": j, "scores": scores, "parse_ok": parse_ok, "attempts": len(attempts), "attempts_raw": attempts}
            if (j + 1) % 30 == 0:
                raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures), "parse_failures": list(parse_failures), "judge_steer_audit_violations": violations})
                raw["phase_status"]["judge"] = f"running {j+1}/{len(order)}"
                P3.write_json_atomic(OUT_RAW, raw)
                log(f"judge {j+1}/{len(order)} calls={calls} parse_failures={len(parse_failures)}")
        raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures), "parse_failures": list(parse_failures), "judge_steer_audit_violations": violations, "parse_failure_rate": P3.rnd(len(parse_failures) / len(order), 6)})
        raw["audit_checks"]["judge_steer_audit_violations"] = violations
        raw["phase_status"]["judge"] = "done"
        raw["engine_exit"] = engine.proc.poll()
        raw["finished_at"] = P3.now_iso()
        raw["elapsed_s"] = round(time.time() - T0, 1)
        raw["status"] = "complete"
        P3.write_json_atomic(OUT_RAW, raw)
        log(f"judge done calls={calls} parse_failures={len(parse_failures)} elapsed={raw['elapsed_s']}s")
        return raw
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


def analyze(raw: dict) -> dict:
    """与 pilot3 同口径统计并生成 c→效应量曲线。"""
    pilot_raw = json.loads(PILOT3_RAW.read_text(encoding="utf-8"))
    baseline_rows = pilot_raw["records"]["baseline"]
    noise_floor_max = 0.0
    curves = {w: {a: [] for a in P3.AXES} for w in P3.WORDS}
    cond_stats: dict[str, dict] = {}
    for c in ALL_C:
        for word in P3.WORDS:
            cond = f"{word}_c{c}"
            if c == 0.3:
                rows = pilot_raw["records"][cond]
                r_inj = P3.R_INJ
            else:
                rows = raw["records"][cond]
                r_inj = R_INJ_E1
            stats = P3.compute_condition_stats(rows, baseline_rows, P3.N_PROMPTS, P3.R_BASE, r_inj, noise_floor_max)
            cond_stats[cond] = stats
            for axis in P3.AXES:
                s = stats["axes"][axis]
                curves[word][axis].append({
                    "c": c,
                    "mean_delta": s["mean_delta"],
                    "sd_delta": s["sd_delta"],
                    "abs_mean_delta": s["abs_mean_delta"],
                    "n_same_sign": s["n_same_sign"],
                    "same_sign_ratio": s["same_sign_ratio"],
                    "hit": s["hit"],
                    "r_inj": r_inj,
                })
    # 最大绝对均值移动 & 平台/饱和度读数
    summary_rows = []
    for word in P3.WORDS:
        for c in ALL_C:
            st = cond_stats[f"{word}_c{c}"]
            best_axis = max(P3.AXES, key=lambda a: abs(st["axes"][a]["mean_delta"] or 0))
            ba = st["axes"][best_axis]
            summary_rows.append({
                "word": word, "c": c, "best_axis": best_axis,
                "mean_delta": ba["mean_delta"], "abs_mean_delta": ba["abs_mean_delta"],
                "n_same_sign": ba["n_same_sign"], "same_sign_ratio": ba["same_sign_ratio"],
                "axis_hit": ba["hit"], "condition_passed": st["condition_passed"],
                "axes_hit": st["axes_hit"],
            })
    ceiling = max((r["abs_mean_delta"] or 0) for r in summary_rows if r["c"] == 0.5)
    ceiling_03 = max((r["abs_mean_delta"] or 0) for r in summary_rows if r["c"] == 0.3)
    # 线性斜率（0.1/0.2/0.3 最小二乘），按词×轴最佳轴
    slopes = {}
    for word in P3.WORDS:
        for axis in P3.AXES:
            pts = [(pt["c"], pt["mean_delta"] or 0.0) for pt in curves[word][axis] if pt["c"] in (0.1, 0.2, 0.3)]
            n = len(pts)
            sx = sum(x for x, _ in pts); sy = sum(y for _, y in pts)
            sxx = sum(x * x for x, _ in pts); sxy = sum(x * y for x, y in pts)
            denom = n * sxx - sx * sx
            slopes[f"{word}/{axis}"] = round((n * sxy - sx * sy) / denom, 4) if denom else None
    return {
        "generated_at": P3.now_iso(),
        "source_raw": P3.rel(OUT_RAW),
        "baseline_source": "pilot3 baseline（90 GEN 已在 pilot3 评分，复用；noise_floor_max=0.0）",
        "criterion_note": "统计口径沿用 pilot3/Q2-A（未改阈值）；E1 仅作 c→效应曲线诊断，不做 pass/promote 决策。",
        "condition_stats": cond_stats,
        "summary_table": summary_rows,
        "curves": curves,
        "linear_slope_0.1_to_0.3": slopes,
        "readout": {
            "max_abs_mean_delta_c0.3_existing": ceiling_03,
            "max_abs_mean_delta_c0.5_saturation": ceiling,
            "surpasses_1.0_at_saturation": bool(ceiling >= P3.MIN_ABS_MEAN_DELTA) if ceiling is not None else None,
            "saturation_note": "layer19 3σ 上限=3*0.3855=1.156；alpha_abs=c*h_norm，c=0.3→0.948（未钳位），c=0.5→1.580（全量钳位到 clamp_hi），故 c=0.5 即饱和点；c=0.1/0.2/0.3 为线性区。",
            "clamp_summary": raw.get("clamp_summary"),
        },
    }


def write_md(report: dict) -> None:
    """生成 E1 markdown 摘要。"""
    lines = [
        "# E1：c→行为效应量曲线（3 词 × c∈{0.1,0.2,0.3,0.5} × 30 prompt）",
        "",
        f"- 生成时间：{report['generated_at']}；原始：`{report['source_raw']}`",
        f"- 协议：`{P3.PROTOCOL_VERSION}` / rubric `{P3.RUBRIC_VERSION}`；baseline 复用 pilot3 90 条；新增 c∈{NEW_C} × 3 词 × 30 prompt × R_inj=1，合计 270 注入 + 270 裁判 = 540 GEN。",
        f"- layer19 饱和口径：clamp_hi = p_bar + 3σ = {0.38546874548265453*3:.4f}；h_norm=3.1592；c=0.3→alpha=0.9478（未钳位），c=0.5→alpha=1.5796（全钳位）。",
        "",
        "| 词 | c | 最佳轴 | mean_delta | abs | 同向 | 条件通过 |",
        "|---|---:|---|---:|---:|---:|---|",
    ]
    for r in sorted(report["summary_table"], key=lambda x: (x["word"], x["c"])):
        lines.append(f"| {r['word']} | {r['c']} | {r['best_axis']} | {r['mean_delta']} | {r['abs_mean_delta']} | {r['same_sign_ratio']} | {r['condition_passed']} |")
    ro = report["readout"]
    lines += [
        "",
        "## 读数",
        f"- c=0.3 既有最大 |mean_delta|：**{ro['max_abs_mean_delta_c0.3_existing']}**；c=0.5 饱和点最大 |mean_delta|：**{ro['max_abs_mean_delta_c0.5_saturation']}**；是否达到 1.0 阈值：**{ro['surpasses_1.0_at_saturation']}**。",
        f"- 饱和说明：{ro['saturation_note']}。",
        f"- 线性区斜率（0.1→0.3，按词/轴）：`{json.dumps(report['linear_slope_0.1_to_0.3'], ensure_ascii=False)}`",
        f"- clamp 汇总：`{json.dumps(ro['clamp_summary'], ensure_ascii=False)}`",
        "- 解释：若饱和点仍 <1.0（且同向远 <20/30），按用户预案 E1 即为止损闸门：106 词阶段 B 原定规模不再有价值；106 方向维持 draft，讨论产品形态退路（缩强方向/≤3 组合叠加/会话级弱先验）。",
        "- 本实验不改 Q2-A 阈值、不 promote 任何方向、不改 catalog/registration/calibration。",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """入口。"""
    raw = run_e1()
    report = analyze(raw)
    P3.write_json_atomic(OUT_JSON, report)
    write_md(report)
    ro = report["readout"]
    print(f"[E1] done elapsed={raw['elapsed_s']}s max|c=0.3|={ro['max_abs_mean_delta_c0.3_existing']} "
          f"max|c=0.5|={ro['max_abs_mean_delta_c0.5_saturation']} reaches_1.0={ro['surpasses_1.0_at_saturation']}", flush=True)


if __name__ == "__main__":
    main()
