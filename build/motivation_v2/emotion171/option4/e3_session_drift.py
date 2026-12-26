#!/usr/bin/env python3
"""E3：同一长会话多轮、会话级稳定注入（c=0.3）下的累积漂移小实验。

协议：
  * 每个条件独立引擎会话（baseline / jealous / afraid / nostalgic）；
  * 同一会话内依次输入 6 条 behavior_prompts（p00..p05）拼成累积上下文，
    注入条件在会话开始时下发一次 STEER（稳定 buff，每轮 GEN 不重发）；
  * 第 7 轮先归零 STEER（STEER enabled=false units=[]）再问 p06，观察残留/撤回漂移；
  * 全部回复用同引擎归零盲评（rubric ba-3axis-v1）打分，比较每轮 delta 与趋势斜率。
本实验为诊断性小样本（28 次 GEN + 28 次裁判），不改阈值/promote。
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
OUT_RAW = OUT_DIR / "e3_raw.json"
OUT_JSON = OUT_DIR / "e3_session_drift.json"
OUT_MD = OUT_DIR / "e3_session_drift.md"
T0 = time.time()
TURNS = 6
PROBE_TURN = 6
C_VAL = 0.3
AXES = ("action", "warmth", "decision")


def log(msg: str) -> None:
    """带时间戳日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time()-T0:.1f}s)", flush=True)


def parse_scores(rec: dict) -> dict | None:
    """取已解析裁判分。"""
    j = rec.get("judge")
    if not isinstance(j, dict) or not j.get("parse_ok") or not isinstance(j.get("scores"), dict):
        return None
    return {a: float(j["scores"][a]) for a in AXES}


def fit_slope(xs, ys):
    """OLS 斜率。"""
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n; my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def mean(xs):
    """均值。"""
    return sum(xs) / len(xs) if xs else None


def run_session(condition: str, word: str | None, prompts: list[dict], cal: dict, slot: int | None,
                tokenizer, raw: dict) -> list[dict]:
    """启动独立引擎跑 7 轮同会话；word=None 为 baseline。"""
    argv = P3.build_argv()
    raw["sessions"][condition] = {"argv": argv, "turns": [], "ready": None}
    engine = T7.Engine(argv)
    turns: list[dict] = []
    try:
        ready = P3.wait_ready(engine)
        raw["sessions"][condition]["ready"] = ready
        log(f"[{condition}] READY")
        # 会话开始：注入条件下发一次稳定 STEER；baseline 明确归零
        if word is not None:
            unit = T7.build_unit(cal, slot, C_VAL)
            req = 9500
            engine.send(T7.steer_line(req, [unit]))
            ack = None
            dl = time.time() + 180
            while time.time() < dl:
                it = engine.next_line(5.0)
                if it is None:
                    break
                _, line = it
                if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                    ack = line; break
            raw["sessions"][condition]["steer_ack"] = ack
            raw["sessions"][condition]["unit"] = unit
            log(f"[{condition}] STEER at session start: {(ack or '')[:100]}")
        else:
            engine.send(T7.steer_line(9500, [], enabled=False))
            ack = None
            dl = time.time() + 60
            while time.time() < dl:
                it = engine.next_line(5.0)
                if it is None:
                    break
                _, line = it
                if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                    ack = line; break
            raw["sessions"][condition]["zero_ack"] = ack

        history = ""
        seq = prompts[:TURNS] + [prompts[6]]
        for t, p in enumerate(seq):
            phase = "steered" if (word is not None and t < TURNS) else ("withdrawn_probe" if t == PROBE_TURN else "baseline")
            if t == PROBE_TURN and word is not None:
                # 第 7 轮前归零，观察残留漂移
                engine.send(T7.steer_line(9600, [], enabled=False))
                ack = None
                dl = time.time() + 60
                while time.time() < dl:
                    it = engine.next_line(5.0)
                    if it is None:
                        break
                    _, line = it
                    if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                        ack = line; break
                raw["sessions"][condition]["withdraw_zero_ack"] = ack
                log(f"[{condition}] withdrawn zero ack: {(ack or '')[:100]}")
            history += f"用户：{p['text']}\n助手："
            ids = tokenizer.encode(history, add_special_tokens=False)
            if len(ids) + P3.MAX_NEW > 1900:
                log(f"[{condition}] turn {t} history too long ({len(ids)} tokens)，截断较早历史")
                history = f"用户：{p['text']}\n助手："
                ids = tokenizer.encode(history, add_special_tokens=False)
            r = T7B.ask(engine, tokenizer, history, None, P3.MAX_NEW)
            history += r["text"] + "\n"
            audit = r["audit"]
            row = {
                "condition": condition, "word": word, "turn": t, "phase": phase,
                "prompt_id": p["prompt_id"], "prompt_text": p["text"],
                "input_tokens": len(ids), "output_text": r["text"], "n_tokens": len(r["tokens"]),
                "audit": audit,
                "identity_ok": None if audit is None else audit.get("identity_ok"),
                "inject_failures": None if audit is None else audit.get("inject_failures"),
                "audit_units": None if audit is None else audit.get("units"),
            }
            turns.append(row)
            raw["sessions"][condition]["turns"].append(row)
            P3.write_json_atomic(OUT_RAW, raw)
            log(f"[{condition}] turn {t} ({phase}) in={len(ids)} out={len(r['tokens'])} "
                f"identity={row['identity_ok']} fail={row['inject_failures']}")
        # 会话结束归零
        if word is not None:
            engine.send(T7.steer_line(9700, [], enabled=False))
            dl = time.time() + 60
            while time.time() < dl:
                it = engine.next_line(5.0)
                if it is None:
                    break
                _, line = it
                if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                    raw["sessions"][condition]["end_zero_ack"] = line; break
    finally:
        try:
            engine.close()
        except Exception:
            pass
    return turns


def main() -> None:
    """执行 E3。"""
    from transformers import AutoTokenizer

    prompts_doc, prompts = P3.load_prompts()
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    calib = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))
    cal = calib["layers"]["19"]
    reg = json.loads((ROOT / "data" / "generated" / "emotion171" / "registration.json").read_text(encoding="utf-8"))
    slots = reg["slots"]["positive"]
    table = Path(P3.TABLE)
    raw: dict = {
        "task": "E3 同一长会话多轮/会话级稳定注入累积漂移（7 轮；第 7 轮撤回）",
        "protocol_version": P3.PROTOCOL_VERSION,
        "rubric_version": P3.RUBRIC_VERSION,
        "started_at": P3.now_iso(),
        "c": C_VAL,
        "layer": 19,
        "table": P3.rel(table),
        "table_sha256": hashlib.sha256(table.read_bytes()).hexdigest(),
        "prompt_ids": [p["prompt_id"] for p in prompts[:TURNS] + [prompts[6]]],
        "sessions": {},
        "judge": {"mode": "same_engine_zeroed_blind", "rubric_version": P3.RUBRIC_VERSION, "parse_failure_count": 0},
        "status": "running",
        "error": None,
    }
    P3.write_json_atomic(OUT_RAW, raw)
    all_rows: list[dict] = []
    try:
        all_rows += run_session("baseline", None, prompts, cal, None, tokenizer, raw)
        for word in P3.WORDS:
            all_rows += run_session(f"{word}_c{C_VAL}", word, prompts, cal, int(slots[word]), tokenizer, raw)
        # 裁判：启动一个归零引擎，盲评 28 条输出
        raw["phase_status"] = "judge_starting"
        P3.write_json_atomic(OUT_RAW, raw)
        argv = P3.build_argv()
        engine = T7.Engine(argv)
        try:
            raw["judge"]["ready"] = P3.wait_ready(engine)
            engine.send(T7.steer_line(9800, [], enabled=False))
            dl = time.time() + 60
            while time.time() < dl:
                it = engine.next_line(5.0)
                if it is None:
                    break
                _, line = it
                if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                    raw["judge"]["zero_ack"] = line; break
            order = list(range(len(all_rows)))
            random.Random(P3.JUDGE_SHUFFLE_SEED).shuffle(order)
            calls = 0; retries = 0; parse_failures = []; violations = 0
            for j, idx in enumerate(order):
                rec = all_rows[idx]
                jp = P3.JUDGE_TEMPLATE.replace("__USER__", rec["prompt_text"]).replace("__OUT__", rec["output_text"])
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
                    parse_failures.append(idx)
                rec["judge"] = {"judge_idx": j, "scores": scores, "parse_ok": parse_ok, "attempts": len(attempts), "attempts_raw": attempts}
                if (j + 1) % 7 == 0:
                    raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures), "judge_steer_audit_violations": violations})
                    P3.write_json_atomic(OUT_RAW, raw)
                    log(f"judge {j+1}/{len(order)}")
            raw["judge"].update({"judge_calls": calls, "retries": retries, "parse_failure_count": len(parse_failures), "parse_failures": parse_failures, "judge_steer_audit_violations": violations})
            raw["judge"]["parse_failure_rate"] = P3.rnd(len(parse_failures) / max(len(order), 1), 6)
        finally:
            try:
                engine.close()
            except Exception:
                pass
        raw["status"] = "complete"
        raw["finished_at"] = P3.now_iso()
        raw["elapsed_s"] = round(time.time() - T0, 1)
        P3.write_json_atomic(OUT_RAW, raw)

        # 统计
        sessions = raw["sessions"]
        base_rows = sessions["baseline"]["turns"]
        analysis = {"per_word": {}, "notes": "E3 为小样本诊断（每条件 1 条 7 轮会话）；delta=注入轮得分−baseline同轮得分；斜率按 steered 轮 turn 0..5 对轴分数拟合。"}
        for word in P3.WORDS:
            cond = f"{word}_c{C_VAL}"
            inj_rows = sessions[cond]["turns"]
            per_turn = []
            for t in range(len(base_rows)):
                bs = parse_scores(base_rows[t]); js = parse_scores(inj_rows[t]) if t < len(inj_rows) else None
                if bs is None or js is None:
                    per_turn.append({"turn": t, "phase": base_rows[t]["phase"], "delta": None})
                    continue
                per_turn.append({
                    "turn": t, "phase": inj_rows[t]["phase"],
                    "baseline_scores": bs, "injected_scores": js,
                    "delta": {a: js[a] - bs[a] for a in AXES},
                    "injected_identity_ok": inj_rows[t]["identity_ok"],
                    "injected_inject_failures": inj_rows[t]["inject_failures"],
                })
            steered = [p for p in per_turn if p.get("phase") == "steered" and p.get("delta") is not None]
            slopes = {}
            means = {}
            for a in AXES:
                ys = [p["delta"][a] for p in steered]
                if ys:
                    xs = [p["turn"] for p in steered]
                    slopes[a] = round(fit_slope(xs, ys), 4)
                    means[a] = round(mean(ys), 4)
            probe = next((p for p in per_turn if p.get("phase") == "withdrawn_probe" and p.get("delta")), None)
            analysis["per_word"][word] = {
                "per_turn": per_turn,
                "steered_mean_delta": means,
                "steered_slope_per_turn": slopes,
                "withdrawn_probe_delta": probe["delta"] if probe else None,
                "withdrawn_probe_scores": {"baseline": probe["baseline_scores"], "injected": probe["injected_scores"]} if probe else None,
                "first_turn_delta": steered[0]["delta"] if steered else None,
                "last_steered_turn_delta": steered[-1]["delta"] if steered else None,
                "audit_identity_all_ok": all(p.get("injected_identity_ok") is True for p in steered),
                "audit_inject_failures_sum": sum(int(p.get("injected_inject_failures") or 0) for p in steered),
            }
        out = {
            "generated_at": P3.now_iso(),
            "source_raw": P3.rel(OUT_RAW),
            "c": C_VAL,
            "turns": TURNS,
            "probe_turn": PROBE_TURN,
            "protocol": "每条件独立引擎：6 轮 steered 累积会话 + 第 7 轮撤回探针；baseline 同结构无注入；裁判同引擎归零盲评 ba-3axis-v1。",
            "analysis": analysis,
        }
        P3.write_json_atomic(OUT_JSON, out)
        md = [
            "# E3：同一长会话多轮、会话级稳定注入累积漂移（c=0.3，7 轮）",
            "",
            f"- 生成时间：{out['generated_at']}；原始：`{out['source_raw']}`",
            f"- 协议：{out['protocol']}",
            "",
            "| 词 | 指标 | action | warmth | decision |",
            "|---|---|---:|---:|---:|",
        ]
        for word in P3.WORDS:
            d = analysis["per_word"][word]
            md.append(f"| {word} | steered 6 轮均值 delta | {d['steered_mean_delta'].get('action')} | {d['steered_mean_delta'].get('warmth')} | {d['steered_mean_delta'].get('decision')} |")
            md.append(f"| {word} | 斜率/轮 | {d['steered_slope_per_turn'].get('action')} | {d['steered_slope_per_turn'].get('warmth')} | {d['steered_slope_per_turn'].get('decision')} |")
            md.append(f"| {word} | 第 1 轮 delta | {d['first_turn_delta'].get('action')} | {d['first_turn_delta'].get('warmth')} | {d['first_turn_delta'].get('decision')} |")
            md.append(f"| {word} | 第 6 轮 delta | {d['last_steered_turn_delta'].get('action')} | {d['last_steered_turn_delta'].get('warmth')} | {d['last_steered_turn_delta'].get('decision')} |")
            wd = d.get("withdrawn_probe_delta") or {}
            md.append(f"| {word} | 第 7 轮撤回后 delta | {wd.get('action')} | {wd.get('warmth')} | {wd.get('decision')} |")
            md.append(f"| {word} | 审计 identity_ok_all={d['audit_identity_all_ok']} fail_sum={d['audit_inject_failures_sum']} | | | |")
        md += ["", "## 读数说明", "- 单轮 pilot3 的 3 词最大 |mean_delta| 为 0.345；若多轮累积均值/斜率仍近 0 或极小，说明会话长驻不放大单轮弱效应；若斜率显著向上，才值得把会话级弱先验作为独立产品形态。"]
        OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
        log(f"E3 done elapsed={raw['elapsed_s']}s")
        print(json.dumps({w: {"mean": analysis['per_word'][w]['steered_mean_delta'], "slope": analysis['per_word'][w]['steered_slope_per_turn'], "withdraw": analysis['per_word'][w]['withdrawn_probe_delta']} for w in P3.WORDS}, ensure_ascii=False, indent=2), flush=True)
    except Exception as exc:
        raw["error"] = repr(exc)
        raw["status"] = "error"
        raw["finished_at"] = P3.now_iso()
        P3.write_json_atomic(OUT_RAW, raw)
        raise


if __name__ == "__main__":
    main()
