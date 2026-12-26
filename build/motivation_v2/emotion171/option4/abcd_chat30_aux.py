#!/usr/bin/env python3
"""ABCD 辅助诊断：原 30 条 behavior prompts 的 chat 模板版本（enable_thinking=False），
对 v1 选定的 top3 + random 对照做 paired delta（1 条 baseline vs 1 条注入/条件）。
auxiliary_only=true：不替换 Q2-A 主判据（主判据仍为 raw prompt 协议），仅用于检验 D 项 chat 模板影响。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMO_DIR = ROOT / "build" / "motivation_v2" / "emotion171"
if str(EMO_DIR) not in sys.path:
    sys.path.insert(0, str(EMO_DIR))
import behavior_acceptance_pilot3 as P3  # noqa: E402
import t7_inject as T7  # noqa: E402
import abcd_aux as AUX  # noqa: E402

OUT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "etests"
T0 = time.time()


def log(msg: str, path: Path) -> None:
    """日志。"""
    line = f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time()-T0:.1f}s)"
    print(line, flush=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def main() -> None:
    """执行 chat30 辅助测试。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", type=Path, required=True)
    ap.add_argument("--names", required=True)
    ap.add_argument("--tag", default="abcd_v1")
    args = ap.parse_args()
    from transformers import AutoTokenizer

    names = [x.strip() for x in args.names.split(",") if x.strip()]
    cond_doc = json.loads(args.conditions.read_text(encoding="utf-8"))
    cond_map = {c["name"]: c for c in cond_doc["conditions"]}
    missing = [n for n in names if n not in cond_map]
    if missing:
        raise SystemExit(f"unknown conditions: {missing}")
    table_path = (ROOT / cond_doc["table"]).resolve() if cond_doc.get("table") else (ROOT / "data" / "generated" / "emotion171" / "option4" / "steer_vectors_loadable_abcd.json")
    tok = AutoTokenizer.from_pretrained(str(ROOT / "data" / "models" / "tokenizer_qwen36"))
    _, prompts = P3.load_prompts()
    calib_all = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))["layers"]
    prompt_ids = [AUX.chat_ids(tok, [{"role": "user", "content": p["text"]}]) for p in prompts]
    judge_ids = [AUX.chat_ids(tok, [{"role": "user", "content": P3.JUDGE_TEMPLATE.replace("__USER__", p["text"]).replace("__OUT__", "PLACEHOLDER")}]) for p in prompts]
    # 注意 judge ids 依赖输出，运行时再编码
    out_json = OUT_DIR / f"{args.tag}_chat30_aux.json"
    out_md = OUT_DIR / f"{args.tag}_chat30_aux.md"
    out_log = OUT_DIR / f"{args.tag}_chat30_aux.log"
    P3.TABLE = table_path
    argv = P3.build_argv()
    engine = T7.Engine(argv)
    result = {"task": "ABCD D/chat30 辅助测试（chat 模板 enable_thinking=False；auxiliary_only）",
              "tag": args.tag, "auxiliary_only": True, "prereg": "data/reports/motivation_v2/etests/diag_preregistration_abcd_v2.md",
              "table": str(table_path.relative_to(ROOT)).replace("\\", "/"), "table_sha256": hashlib.sha256(table_path.read_bytes()).hexdigest(),
              "n_prompts": len(prompts), "started_at": P3.now_iso(), "baseline": {}, "conditions": {}, "status": "running", "error": None}
    P3.write_json_atomic(out_json, result)

    def gen_judge(ids_prompt, text_out):
        """用 chat 模板给单条输出打分（enable_thinking=False，max_new=96，严格解析失败重试 1 次）。"""
        jp = P3.JUDGE_TEMPLATE.replace("__USER__", "PLACEHOLDER").replace("__OUT__", text_out)
        # 传入完整 judge prompt 文本（含用户请求）重新编码更稳妥
        return jp

    try:
        ready = P3.wait_ready(engine)
        log(f"READY {ready[:80]} table_sha={result['table_sha256'][:16]}", out_log)
        req = 25000
        # baseline
        base_rows = []
        for i, p in enumerate(prompts):
            req += 1
            r = AUX.ask_ids(engine, tok, prompt_ids[i], None, 64)
            jtext = P3.JUDGE_TEMPLATE.replace("__USER__", p["text"]).replace("__OUT__", r["text"])
            scores = None; attempts = []
            for attempt in range(2):
                req += 1
                rj = AUX.ask_ids(engine, tok, AUX.chat_ids(tok, [{"role": "user", "content": jtext}]), None, 96)
                attempts.append({"attempt": attempt + 1, "raw_text": rj["text"], "audit": rj["audit"]})
                scores = P3.parse_scores_strict(rj["text"])
                if scores is not None: break
            base_rows.append({"prompt_id": p["prompt_id"], "prompt_idx": i, "text": r["text"], "scores": scores, "attempts": attempts})
        result["baseline"] = {"rows": base_rows, "n_parse_ok": sum(1 for x in base_rows if x["scores"])}
        log(f"baseline done parse_ok={result['baseline']['n_parse_ok']}/{len(prompts)}", out_log)
        for ci, name in enumerate(names):
            c = cond_map[name]
            slot = int(c["slot"])
            units = [AUX.build_unit(calib_all[str(int(u["layer"]))], int(u["layer"]), slot, float(u["c"])) for u in c["units"]]
            rows = []
            for i, p in enumerate(prompts):
                req += 1
                r = AUX.ask_ids(engine, tok, prompt_ids[i], T7.steer_line(req, units), 64)
                jtext = P3.JUDGE_TEMPLATE.replace("__USER__", p["text"]).replace("__OUT__", r["text"])
                scores = None; attempts = []
                for attempt in range(2):
                    req += 1
                    rj = AUX.ask_ids(engine, tok, AUX.chat_ids(tok, [{"role": "user", "content": jtext}]), None, 96)
                    attempts.append({"attempt": attempt + 1, "raw_text": rj["text"], "audit": rj["audit"]})
                    scores = P3.parse_scores_strict(rj["text"])
                    if scores is not None: break
                rows.append({"prompt_id": p["prompt_id"], "prompt_idx": i, "text": r["text"], "scores": scores,
                             "audit": r["audit"], "attempts": attempts})
            stats = {}
            for ax in P3.AXES:
                deltas = []
                for b, x in zip(base_rows, rows):
                    if b["scores"] and x["scores"]:
                        deltas.append(float(x["scores"][ax]) - float(b["scores"][ax]))
                md = sum(deltas)/len(deltas) if deltas else None
                npos = sum(1 for d in deltas if d > 0); nneg = sum(1 for d in deltas if d < 0)
                same = npos if (md is not None and md > 0) else (nneg if (md is not None and md < 0) else 0)
                stats[ax] = {"mean_delta": round(md, 4) if md is not None else None, "n": len(deltas),
                             "n_same_sign": same, "same_sign_ratio": f"{same}/{len(deltas)}" if deltas else None,
                             "n_pos": npos, "n_neg": nneg}
            # 简单 Q2-A 参考（不用于 pass）
            best_ax = max(P3.AXES, key=lambda a: abs(stats[a]["mean_delta"] or 0))
            q2_like = bool(stats[best_ax]["mean_delta"] is not None and abs(stats[best_ax]["mean_delta"]) >= 1.0
                           and stats[best_ax]["n_same_sign"] >= 20)
            result["conditions"][name] = {"slot": slot, "units": c["units"], "stats": stats,
                                          "q2a_like": q2_like, "rows": rows}
            log(f"chat30 {ci+1}/{len(names)} {name} " + json.dumps({a: stats[a]["mean_delta"] for a in P3.AXES}) + f" q2a_like={q2_like}", out_log)
            P3.write_json_atomic(out_json, result)
        result["status"] = "complete"; result["finished_at"] = P3.now_iso(); result["elapsed_s"] = round(time.time()-T0, 1)
        P3.write_json_atomic(out_json, result)
        md = [f"# ABCD chat30 辅助测试结果（{args.tag}，auxiliary_only）", "",
              f"- 30 条原 prompt 的 chat 模板版（enable_thinking=False）；baseline 1×，注入 1×；judge 同 rubric（chat 模板，max_new=96）；耗时 {result['elapsed_s']} s",
              f"- baseline parse {result['baseline']['n_parse_ok']}/{len(prompts)}", "",
              "| condition | action | warmth | decision | q2a_like |", "|---|---|---|---|---|"]
        for name, v in result["conditions"].items():
            st = v["stats"]
            md.append(f"| {name} | {st['action']['mean_delta']} ({st['action']['same_sign_ratio']}) | {st['warmth']['mean_delta']} ({st['warmth']['same_sign_ratio']}) | {st['decision']['mean_delta']} ({st['decision']['same_sign_ratio']}) | {v['q2a_like']} |")
        out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
        log(f"chat30 done elapsed={result['elapsed_s']}s", out_log)
    except Exception as exc:
        result["status"] = "error"; result["error"] = repr(exc); result["finished_at"] = P3.now_iso()
        P3.write_json_atomic(out_json, result); raise
    finally:
        try: engine.close()
        except Exception: pass


if __name__ == "__main__":
    main()
