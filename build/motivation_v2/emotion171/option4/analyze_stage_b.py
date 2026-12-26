#!/usr/bin/env python3
"""对全量 106 词阶段 B 初筛结果做扩展分析（分布/排名/阈值差距）。"""
from __future__ import annotations

import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
FULL = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "full106"
IN_JSON = FULL / "behavior_acceptance_106_initial.json"
OUT_MD = FULL / "stage_b_analysis.md"
OUT_JSON = FULL / "stage_b_analysis.json"


def main() -> None:
    """读取报告并输出扩展分析。"""
    rep = json.loads(IN_JSON.read_text(encoding="utf-8"))
    axes = ("action", "warmth", "decision")
    rows = []
    for cond, st in rep["summary"].items():
        word = cond.rsplit("_c", 1)[0]
        best_axis = max(axes, key=lambda a: abs(st[a]["mean_delta"] or 0))
        b = st[best_axis]
        # 各轴绝对值最大/同向最大
        best_sign = max(axes, key=lambda a: int(st[a]["n_same_sign"] or 0))
        rows.append({
            "word": word, "condition": cond, "best_axis": best_axis,
            "best_mean_delta": b["mean_delta"], "best_abs_mean_delta": b["abs_mean_delta"],
            "best_same_sign": b["n_same_sign"], "best_same_sign_ratio": b["same_sign_ratio"],
            "any_hit": bool(rep["condition_results"][cond]["condition_passed"]),
            "axes_hit": rep["condition_results"][cond].get("axes_hit", []),
            "best_same_axis": best_sign, "best_same_axis_count": int(st[best_sign]["n_same_sign"] or 0),
        })
    rows.sort(key=lambda r: -(r["best_abs_mean_delta"] or 0))
    vals = [r["best_abs_mean_delta"] or 0 for r in rows]
    same_vals = [r["best_same_sign"] or 0 for r in rows]
    summary = {
        "n_words": len(rows),
        "pass": rep.get("pass"),
        "accepted_words": rep.get("accepted_words"),
        "rejected_count": len(rep.get("rejected_words", [])),
        "hard_checks": rep.get("hard_checks"),
        "best_abs_mean_delta": {"max": max(vals) if vals else None, "median": round(statistics.median(vals), 4) if vals else None,
                                "mean": round(statistics.mean(vals), 4) if vals else None,
                                "min": min(vals) if vals else None,
                                "n_ge_1.0": sum(1 for v in vals if v >= 1.0),
                                "n_ge_0.5": sum(1 for v in vals if v >= 0.5)},
        "best_same_sign": {"max": max(same_vals) if same_vals else None, "median": statistics.median(same_vals) if same_vals else None,
                           "n_ge_20": sum(1 for v in same_vals if v >= 20), "n_ge_10": sum(1 for v in same_vals if v >= 10)},
        "top30": rows[:30],
        "by_best_axis": {a: sum(1 for r in rows if r["best_axis"] == a) for a in axes},
    }
    OUT_JSON.write_text(json.dumps({"summary": summary, "all_rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    md = [
        "# 全量 106 词阶段 B 初筛档：扩展分析",
        "",
        f"- pass：**{summary['pass']}**；accepted_words={len(summary['accepted_words'])}/{summary['n_words']}；hard_checks 全过={all((summary['hard_checks'] or {}).values())}",
        f"- best |mean_delta| 分布：max={summary['best_abs_mean_delta']['max']}、median={summary['best_abs_mean_delta']['median']}、mean={summary['best_abs_mean_delta']['mean']}；≥1.0 词数 **{summary['best_abs_mean_delta']['n_ge_1.0']}**、≥0.5 词数 {summary['best_abs_mean_delta']['n_ge_0.5']}",
        f"- best same-sign 分布：max={summary['best_same_sign']['max']}、median={summary['best_same_sign']['median']}；≥20/30 词数 **{summary['best_same_sign']['n_ge_20']}**、≥10/30 词数 {summary['best_same_sign']['n_ge_10']}",
        f"- 各轴为最佳轴的词数：action={summary['by_best_axis']['action']} / warmth={summary['by_best_axis']['warmth']} / decision={summary['by_best_axis']['decision']}",
        "",
        "## Top 30（按 best abs mean_delta）",
        "",
        "| rank | word | best axis | mean_delta | abs | same_sign | condition_passed | axes_hit |",
        "|---:|---|---|---:|---:|---:|---|---|",
    ]
    for i, r in enumerate(rows[:30], 1):
        md.append(f"| {i} | {r['word']} | {r['best_axis']} | {r['best_mean_delta']} | {r['best_abs_mean_delta']} | {r['best_same_sign_ratio']} | {r['any_hit']} | {','.join(r['axes_hit']) or '-'} |")
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:2500])


if __name__ == "__main__":
    main()
