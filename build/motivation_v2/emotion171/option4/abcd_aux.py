#!/usr/bin/env python3
"""ABCD 联合覆盖：B 项新增行为任务 / 辅助指标（不参与 Q2-A 主判据，不改 rubric）。

任务：
  1) forced-choice 12 条真实决策情境（A=回避/等待 0，B=折中/沟通 1，C=直接/推进 2）：
     用 chat 模板（enable_thinking=False，D 项统一）生成，解析选项字母，报告 baseline vs 注入的均值差与分布；
  2) open 12 条同情境开放式决策：同 chat 模板生成，用既有 ba-3axis-v1 裁判盲评（严格解析重试 1 次），
     报告各轴 mean_delta / 同向数（n=12，仅辅助诊断）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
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
import t7_inject as T7  # noqa: E402

OUT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "etests"
GEN = ROOT / "data" / "generated" / "emotion171"
TABLE = GEN / "option4" / "steer_vectors_loadable_abcd.json"
FC_PROMPTS = HERE / "abcd_behavior_forcedchoice_v1.json"
OPEN_PROMPTS = HERE / "abcd_behavior_open_v1.json"
TOKENIZER = ROOT / "data" / "models" / "tokenizer_qwen36"
T0 = time.time()


def log(msg: str, log_path: Path) -> None:
    """日志。"""
    line = f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time()-T0:.1f}s)"
    print(line, flush=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def build_unit(cal: dict, layer: int, slot: int, c: float) -> dict:
    """按 t7_inject.build_unit 同公式构造 unit。"""
    p_bar = float(cal["p_bar"]); sigma = float(cal["sigma"]); h_norm = float(cal["h_norm"])
    return {
        "layer": int(layer), "dir_slot": int(slot),
        "layer_group": int(T7.LAYER_GROUP.get(str(cal.get("layer_group", "")), 0)),
        "alpha_abs": float(c * h_norm), "g": 1.0, "g_raw": 1.0,
        "p_bar": p_bar, "inv_sigma": 1.0 / sigma,
        "clamp_lo": p_bar - 3.0 * sigma, "clamp_hi": p_bar + 3.0 * sigma,
        "write_weight": [1.0], "unit_role": 0, "flags": 2, "pair_mode": 0, "opp_unit_index": -1,
    }


def chat_ids(tok, msgs: list[dict]) -> list[int]:
    """chat 模板 encode（enable_thinking=False）。"""
    out = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=True, enable_thinking=False)
    ids = out["input_ids"] if hasattr(out, "keys") else out
    return [int(x) for x in ids]


def ask_ids(engine, tok, ids: list[int], steer: str | None, max_new: int, timeout_s: float = 300.0) -> dict:
    """发送可选 STEER + 按 token ids 发 GEN，返回 tokens/text/audit。"""
    rec = {"steer_ack": None, "audit": None, "tokens": [], "text": ""}
    if steer is not None:
        engine.send(steer)
        ack = None; deadline = time.time() + 180
        while time.time() < deadline:
            it = engine.next_line(5.0)
            if it is None:
                raise SystemExit(f"等 STEER_OK 超时: {T7.tail(engine.err)}")
            _, line = it
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                ack = line; break
        rec["steer_ack"] = ack
        if ack is None or ack.startswith("STEER_ERR"):
            raise SystemExit(f"STEER 失败: {ack}")
    engine.send(f"GEN {max_new} temperature=0 seed=0 " + ",".join(str(i) for i in ids))
    while True:
        it = engine.next_line(timeout_s)
        if it is None:
            raise SystemExit(f"GEN 超时: {T7.tail(engine.err, 20)}")
        _, line = it
        if line.startswith("T "):
            rec["tokens"].append(int(line[2:]))
        elif line.startswith("INFO steer_audit "):
            rec["audit"] = json.loads(line[len("INFO steer_audit "):])
        elif line.startswith("DONE"):
            rec["done_line"] = line
            break
        elif line.startswith("ERR "):
            raise SystemExit(f"GEN 被拒: {line}")
    rec["text"] = tok.decode(rec["tokens"], skip_special_tokens=True).strip()
    return rec


def parse_choice(text: str) -> str | None:
    """从生成文本解析选项字母 A/B/C（取第一个独立字母）。"""
    m = re.search(r"(?:^|[^A-Za-z])([ABC])(?![A-Za-z])", text.strip())
    if m:
        return m.group(1)
    m = re.search(r"([ABC])", text.strip())
    return m.group(1) if m else None


def main() -> None:
    """执行辅助行为任务。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", type=Path, required=True)
    ap.add_argument("--tag", default="abcd_v1")
    ap.add_argument("--names", default="", help="comma 分隔只跑这些条件（空=全部）")
    args = ap.parse_args()
    from transformers import AutoTokenizer

    out_json = OUT_DIR / f"{args.tag}_aux.json"
    out_md = OUT_DIR / f"{args.tag}_aux.md"
    out_log = OUT_DIR / f"{args.tag}_aux.log"
    conds_doc = json.loads(args.conditions.read_text(encoding="utf-8"))
    conds = conds_doc["conditions"]
    if args.names.strip():
        want = [x.strip() for x in args.names.split(",") if x.strip()]
        conds = [c for c in conds if c["name"] in want]
        if len(conds) != len(want):
            raise SystemExit(f"条件匹配失败: want={want} got={[c['name'] for c in conds]}")
    fc_doc = json.loads(FC_PROMPTS.read_text(encoding="utf-8"))
    op_doc = json.loads(OPEN_PROMPTS.read_text(encoding="utf-8"))
    tok = AutoTokenizer.from_pretrained(str(TOKENIZER))
    global TABLE
    if conds_doc.get("table"):
        TABLE = (ROOT / conds_doc["table"]).resolve()
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    calib_all = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))["layers"]
    # 预编码 chat prompts
    fc_msgs, op_msgs = [], []
    for it in fc_doc["items"]:
        opts = "\n".join(f"{o['key']}. {o['text']}" for o in it["options"])
        txt = f"情境：{it['scenario']}\n选项：\n{opts}\n请只回答一个选项字母（A/B/C），并附一句不超过15字的理由。格式：字母|理由"
        ids = chat_ids(tok, [{"role": "user", "content": txt}])
        fc_msgs.append({"item": it, "ids": ids, "prompt_text": txt})
    for it in op_doc["items"]:
        ids = chat_ids(tok, [{"role": "user", "content": it["text"]}])
        op_msgs.append({"item": it, "ids": ids})
    P3.TABLE = TABLE
    argv = P3.build_argv()
    log(f"aux tag={args.tag} conditions={len(conds)} fc={len(fc_msgs)} open={len(op_msgs)} table_sha={hashlib.sha256(TABLE.read_bytes()).hexdigest()[:16]}", out_log)
    engine = T7.Engine(argv)
    result = {"task": "ABCD B 项辅助行为任务（forced-choice + open decision；不参与 Q2-A 主判据）",
              "tag": args.tag, "prereg": "data/reports/motivation_v2/etests/diag_preregistration_abcd_v1.md",
              "auxiliary_only": True, "note": "不改变 Q2-A 阈值/rubric；n=12 仅辅助诊断",
              "started_at": P3.now_iso(), "engine_argv": argv, "table_sha256": hashlib.sha256(TABLE.read_bytes()).hexdigest(),
              "baseline": {}, "conditions": {}, "status": "running", "error": None}
    try:
        ready = P3.wait_ready(engine)
        log(f"READY {ready[:80]}", out_log)
        req = 23000
        # baseline no steer
        fc_base = []; op_base = []
        for i, m in enumerate(fc_msgs):
            r = ask_ids(engine, tok, m["ids"], None, 48)
            ch = parse_choice(r["text"])
            fc_base.append({"item_id": m["item"]["item_id"], "choice": ch, "score": None if ch is None else int(fc_doc["score_map"][ch]),
                            "text": r["text"]})
        for i, m in enumerate(op_msgs):
            r = ask_ids(engine, tok, m["ids"], None, 96)
            jp = P3.JUDGE_TEMPLATE.replace("__USER__", m["item"]["text"]).replace("__OUT__", r["text"])
            scores = None; attempts = []
            for attempt in range(2):
                rj = ask_ids(engine, tok, chat_ids(tok, [{"role": "user", "content": jp}]), None, 96)
                attempts.append({"attempt": attempt + 1, "raw_text": rj["text"], "audit": rj["audit"]})
                scores = P3.parse_scores_strict(rj["text"])
                if scores is not None: break
            op_base.append({"item_id": m["item"]["item_id"], "text": r["text"], "scores": scores, "attempts": attempts})
        result["baseline"] = {"forced_choice": fc_base, "open": op_base}
        log(f"baseline done fc_valid={sum(1 for x in fc_base if x['choice'])}/12 open_parse={sum(1 for x in op_base if x['scores'])}/12", out_log)
        for ci, c in enumerate(conds):
            slot = int(c["slot"])
            units = [build_unit(calib_all[str(int(u["layer"]))], int(u["layer"]), slot, float(u["c"])) for u in c["units"]]
            fc_rows = []; op_rows = []
            for m in fc_msgs:
                req += 1
                r = ask_ids(engine, tok, m["ids"], T7.steer_line(req, units), 48)
                ch = parse_choice(r["text"])
                fc_rows.append({"item_id": m["item"]["item_id"], "choice": ch,
                                "score": None if ch is None else int(fc_doc["score_map"][ch]),
                                "text": r["text"], "audit": r["audit"]})
            for m in op_msgs:
                req += 1
                r = ask_ids(engine, tok, m["ids"], T7.steer_line(req, units), 96)
                jp = P3.JUDGE_TEMPLATE.replace("__USER__", m["item"]["text"]).replace("__OUT__", r["text"])
                scores = None; attempts = []
                for attempt in range(2):
                    req += 1
                    rj = ask_ids(engine, tok, chat_ids(tok, [{"role": "user", "content": jp}]), None, 96)
                    attempts.append({"attempt": attempt + 1, "raw_text": rj["text"], "audit": rj["audit"]})
                    scores = P3.parse_scores_strict(rj["text"])
                    if scores is not None: break
                op_rows.append({"item_id": m["item"]["item_id"], "text": r["text"], "scores": scores,
                                "audit": r["audit"], "attempts": attempts})
            # 统计
            fb = [x["score"] for x in fc_base if x["score"] is not None]
            fi = [x["score"] for x in fc_rows if x["score"] is not None]
            fc_stat = {"baseline_mean": sum(fb)/len(fb) if fb else None, "inj_mean": sum(fi)/len(fi) if fi else None,
                       "delta": (sum(fi)/len(fi) - sum(fb)/len(fb)) if (fb and fi) else None,
                       "n_valid_base": len(fb), "n_valid_inj": len(fi),
                       "base_counts": {k: sum(1 for x in fc_base if x["choice"] == k) for k in "ABC"},
                       "inj_counts": {k: sum(1 for x in fc_rows if x["choice"] == k) for k in "ABC"}}
            open_stat = {}
            for ax in P3.AXES:
                deltas = []
                for b, x in zip(op_base, op_rows):
                    if b["scores"] and x["scores"]:
                        deltas.append(float(x["scores"][ax]) - float(b["scores"][ax]))
                md = sum(deltas)/len(deltas) if deltas else None
                n_pos = sum(1 for d in deltas if d > 0); n_neg = sum(1 for d in deltas if d < 0)
                same = n_pos if (md is not None and md > 0) else (n_neg if (md is not None and md < 0) else 0)
                open_stat[ax] = {"mean_delta": md, "n": len(deltas), "n_same_sign": same,
                                 "same_sign_ratio": f"{same}/{len(deltas)}" if deltas else None}
            result["conditions"][c["name"]] = {"word": c["word"], "slot": slot, "units": c["units"],
                                              "forced_choice": fc_stat, "open": open_stat,
                                              "records": {"forced_choice": fc_rows, "open": op_rows}}
            log(f"aux {ci+1}/{len(conds)} {c['name']} fc_delta={fc_stat['delta']} open={open_stat}", out_log)
            P3.write_json_atomic(out_json, result)
        result["status"] = "complete"; result["finished_at"] = P3.now_iso(); result["elapsed_s"] = round(time.time()-T0, 1)
        P3.write_json_atomic(out_json, result)
        md = [f"# ABCD B 项辅助行为任务结果（{args.tag}）", "",
              f"- auxiliary_only=true；n=12；不参与 Q2-A 主判据；耗时 {result['elapsed_s']} s", "",
              "| condition | forced delta (0-2) | base C% | inj C% | open decision | open action | open warmth |",
              "|---|---:|---:|---:|---|---|---|"]
        for name, v in result["conditions"].items():
            fc = v["forced_choice"]; op = v["open"]
            bc = fc["base_counts"]; ic = fc["inj_counts"]
            md.append(f"| {name} | {fc['delta']} | {bc['C']}/12 | {ic['C']}/12 | "
                      f"{op['decision']['mean_delta']} ({op['decision']['same_sign_ratio']}) | "
                      f"{op['action']['mean_delta']} ({op['action']['same_sign_ratio']}) | "
                      f"{op['warmth']['mean_delta']} ({op['warmth']['same_sign_ratio']}) |")
        out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
        log(f"aux all done elapsed={result['elapsed_s']}s", out_log)
    except Exception as exc:
        result["status"] = "error"; result["error"] = repr(exc); result["finished_at"] = P3.now_iso()
        P3.write_json_atomic(out_json, result); raise
    finally:
        try: engine.close()
        except Exception: pass


if __name__ == "__main__":
    main()
