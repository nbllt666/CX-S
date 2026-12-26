# -*- coding: utf-8 -*-
"""响应级只读复核脚本（2026-12-26 GN-004 W-7）。

仅读取既有 raw 文件，复算 2026-12-26 ABCD 报告 §7.2 的响应级核查数字：
- baseline（pilot3 raw）与 v1-v4 全部条件的 n_tokens/截断、句末标点、正文长度；
- baseline 三轴均值/总体 SD；逐 prompt 配对与非配对的条件 Δ；
- 对照（random/reverse）与情绪条件的 decision Δ 汇总对比；
- condition_valid 失效根因（judge 解析缺失计数）。

输出：data/reports/motivation_v2/etests/abcd_response_level_audit_20261226.json
不修改任何 raw、不启动引擎、不改判据。
"""
import json
import os
import statistics as st

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
ETESTS = os.path.join(ROOT, "data", "reports", "motivation_v2", "etests")
PILOT3 = os.path.join(ROOT, "data", "reports", "motivation_v2", "behavior_ab_raw_pilot3.json")
OUT = os.path.join(ETESTS, "abcd_response_level_audit_20261226.json")
TAGS = ["abcd_v1", "abcd_v2", "abcd_v3", "abcd_v4"]
AXES = ["decision", "action", "warmth"]


def body(text: str) -> str:
    if "</think>" in text:
        return text.split("</think>", 1)[1].strip()
    return text.strip()


def ends_punct(text: str) -> bool:
    return body(text)[-1:] in "。！？!?….\"”"


def is_control(name: str) -> bool:
    return ("control" in name) or ("random" in name) or ("reverse" in name)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    pilot = load(PILOT3)
    base_rows = pilot["records"]["baseline"]
    base_by_prompt = {}
    for r in base_rows:
        if r.get("replica", 0) == 0:
            base_by_prompt[r["prompt_idx"]] = r
    base_axis = {a: [] for a in AXES}
    for r in base_rows:
        s = (r.get("judge") or {}).get("scores") or {}
        for a in AXES:
            if s.get(a) is not None:
                base_axis[a].append(float(s[a]))
    base_mean = {a: st.mean(v) for a, v in base_axis.items() if v}

    result = {
        "task": "abcd_response_level_audit_20261226",
        "note": "只读复算既有 raw（pilot3 baseline + abcd_v1..v4），无新实验、无判据变更",
        "baseline": {
            "n_rows": len(base_rows),
            "n_prompts": len(base_by_prompt),
            "cap64_rate": round(sum(1 for r in base_rows if r.get("n_tokens", len(r.get("tokens", []))) >= 64) / len(base_rows), 4),
            "ends_with_sentence_punct_rate": round(sum(1 for r in base_rows if ends_punct(r["text"])) / len(base_rows), 4),
            "mean_body_chars": round(st.mean(len(body(r["text"])) for r in base_rows), 2),
            "axis_mean": {a: round(base_mean[a], 4) for a in AXES if a in base_mean},
        },
        "conditions": {},
        "summary": {},
        "overall_scores": {},
    }

    all_scores = {a: list(v) for a, v in base_axis.items()}
    rows_by_cond = []  # (tag, name, dict)
    for tag in TAGS:
        raw = load(os.path.join(ETESTS, tag + "_raw.json"))
        for name, rows in raw["records"].items():
            n = len(rows)
            ntok_cap = sum(1 for r in rows if r.get("n_tokens", len(r.get("tokens", []))) >= 64)
            ends = sum(1 for r in rows if ends_punct(r["text"]))
            chars = [len(body(r["text"])) for r in rows]
            judge_missing = 0
            # unpaired: condition mean - baseline mean (all scored rows)
            axis_s = {a: [] for a in AXES}
            # paired: replica0 rows matched against baseline replica0 same prompt_idx
            paired = {a: [] for a in AXES}
            for r in rows:
                s = (r.get("judge") or {}).get("scores") or {}
                for a in AXES:
                    if s.get(a) is not None:
                        axis_s[a].append(float(s[a]))
                        all_scores[a].append(float(s[a]))
                if r.get("replica", 0) == 0:
                    b = base_by_prompt.get(r["prompt_idx"])
                    bs = (b.get("judge") or {}).get("scores") if b else None
                    if not s:
                        judge_missing += 1
                        continue
                    if not bs:
                        continue
                    for a in AXES:
                        if s.get(a) is not None and bs.get(a) is not None:
                            paired[a].append(float(s[a]) - float(bs[a]))
            unpaired = {a: (st.mean(axis_s[a]) - base_mean[a]) for a in AXES if axis_s[a]}
            paired_mean = {a: st.mean(v) for a, v in paired.items() if v}
            paired_sd = {a: (st.pstdev(v) if len(v) > 1 else 0.0) for a, v in paired.items() if v}
            rec = {
                "tag": tag,
                "n": n,
                "cap64_rate": round(ntok_cap / n, 4),
                "ends_with_sentence_punct": ends,
                "mean_body_chars": round(st.mean(chars), 2),
                "judge_missing": judge_missing,
                "unpaired_delta": {a: round(unpaired[a], 4) for a in unpaired},
                "paired_delta_mean": {a: round(paired_mean[a], 4) for a in paired_mean},
                "paired_delta_sd_decision": round(paired_sd.get("decision", 0.0), 4),
                "paired_n_decision": len(paired.get("decision", [])),
                "control": is_control(name),
            }
            result["conditions"][name] = rec
            rows_by_cond.append(rec)

    # ends_punct distribution over the 69 v1-v4 conditions
    from collections import Counter
    dist = Counter(r["ends_with_sentence_punct"] for r in rows_by_cond)
    result["summary"]["ends_punct_distribution_v1_v4"] = {str(k): v for k, v in sorted(dist.items())}
    result["summary"]["n_conditions"] = len(rows_by_cond)
    result["summary"]["conditions_with_judge_missing_ge2"] = sorted(
        [r["tag"] + ":" + n for n, r in result["conditions"].items() if r["judge_missing"] >= 2]
    )

    def agg(recs, key):
        vals = [abs(r["unpaired_delta"]["decision"]) if key == "unpaired" else abs(r["paired_delta_mean"]["decision"]) for r in recs]
        signed = [r["unpaired_delta"]["decision"] if key == "unpaired" else r["paired_delta_mean"]["decision"] for r in recs]
        return {
            "n": len(recs),
            "signed_mean": round(st.mean(signed), 4),
            "mean_abs": round(st.mean(vals), 4),
            "max_abs": round(max(vals), 4),
        }

    ctrl = [r for r in rows_by_cond if r["control"]]
    emo = [r for r in rows_by_cond if not r["control"]]
    for key in ["unpaired", "paired"]:
        result["summary"]["control_vs_emotion_" + key] = {
            "control": agg(ctrl, key),
            "emotion": agg(emo, key),
        }
    result["summary"]["paired_sem_decision_range"] = [
        round(min(r["paired_delta_sd_decision"] / (r["paired_n_decision"] ** 0.5) for r in rows_by_cond if r["paired_n_decision"]), 4),
        round(max(r["paired_delta_sd_decision"] / (r["paired_n_decision"] ** 0.5) for r in rows_by_cond if r["paired_n_decision"]), 4),
    ]
    for a in AXES:
        v = all_scores[a]
        result["overall_scores"][a] = {
            "n": len(v),
            "mean": round(st.mean(v), 4),
            "sd": round(st.pstdev(v), 4),
            "min": min(v),
            "max": max(v),
        }
    result["overall_scores"]["scope"] = "baseline(90) + v1-v4 全部已评分行（不含 2×2）"

    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("WROTE", OUT)
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2)[:4000])
    print("baseline", result["baseline"])
    print("overall", result["overall_scores"])


if __name__ == "__main__":
    main()
