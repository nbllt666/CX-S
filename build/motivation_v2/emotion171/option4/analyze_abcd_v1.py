#!/usr/bin/env python3
"""ABCD v1 结果分析：按 A 变体 / C 配置 / 词聚合，输出 abcd_v1_analysis.{json,md}。"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
OUT = ROOT / "data" / "reports" / "motivation_v2" / "etests"
REPORT = OUT / "abcd_v1.json"
CONDS = OUT / "abcd_conditions_v1.json"
AN_JSON = OUT / "abcd_v1_analysis.json"
AN_MD = OUT / "abcd_v1_analysis.md"


def agg(vals):
    """均值/最小/最大。"""
    return {"n": len(vals), "mean": round(statistics.mean(vals), 4) if vals else None,
            "min": round(min(vals), 4) if vals else None, "max": round(max(vals), 4) if vals else None}


def main() -> None:
    """聚合分析。"""
    rep = json.loads(REPORT.read_text(encoding="utf-8"))
    cond_doc = json.loads(CONDS.read_text(encoding="utf-8"))
    meta = {c["name"]: c for c in cond_doc["conditions"]}
    ranked = rep["ranked"]
    rows = []
    for r in ranked:
        m = meta.get(r["name"], {})
        rows.append({**r, "a_variant": m.get("a_variant"), "c_config": m.get("c_config")})
    by_a = defaultdict(list); by_c = defaultdict(list); by_w = defaultdict(list)
    for r in rows:
        by_a[r["a_variant"]].append(r["abs_mean_delta"] or 0)
        by_c[r["c_config"]].append(r["abs_mean_delta"] or 0)
        by_w[r["word"]].append(r["abs_mean_delta"] or 0)
    best_by_a = {k: max((r for r in rows if r["a_variant"] == k), key=lambda x: x["abs_mean_delta"] or 0, default=None) for k in by_a}
    best_by_c = {k: max((r for r in rows if r["c_config"] == k), key=lambda x: x["abs_mean_delta"] or 0, default=None) for k in by_c}
    best_by_w = {k: max((r for r in rows if r["word"] == k), key=lambda x: x["abs_mean_delta"] or 0, default=None) for k in by_w}
    neg_decision = [r for r in rows if r["best_axis"] == "decision" and (r["mean_delta"] or 0) < 0]
    top4 = [r["name"] for r in ranked[:4]]
    out = {"task": "ABCD v1 结果聚合分析", "pass": rep["pass"], "accepted_conditions": rep["accepted_conditions"],
           "hard_checks": rep["hard_checks"], "n_conditions": len(ranked),
           "elapsed_s": rep.get("elapsed_s"), "best": ranked[0] if ranked else None,
           "by_a": {k: agg(v) for k, v in by_a.items()}, "by_c": {k: agg(v) for k, v in by_c.items()},
           "by_word": {k: agg(v) for k, v in by_w.items()},
           "best_by_a": {k: ({kk: v[kk] for kk in ("name", "word", "best_axis", "mean_delta", "abs_mean_delta", "same_sign", "condition_passed")} if v else None) for k, v in best_by_a.items()},
           "best_by_c": {k: ({kk: v[kk] for kk in ("name", "word", "best_axis", "mean_delta", "abs_mean_delta", "same_sign", "condition_passed")} if v else None) for k, v in best_by_c.items()},
           "best_by_word": {k: ({kk: v[kk] for kk in ("name", "best_axis", "mean_delta", "abs_mean_delta", "same_sign", "condition_passed")} if v else None) for k, v in best_by_w.items()},
           "negative_decision_count": len(neg_decision), "top4_for_aux": top4,
           "max_abs_mean_delta": max((r["abs_mean_delta"] or 0) for r in rows) if rows else None,
           "median_abs_mean_delta": round(statistics.median([r["abs_mean_delta"] or 0 for r in rows]), 4) if rows else None,
           "reaches_1_0": any((r["abs_mean_delta"] or 0) >= 1.0 for r in rows),
           "same_sign_max": max((r["same_sign"] or "") for r in rows) if rows else None}
    AN_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = ["# ABCD v1 主验收聚合分析", "",
          f"- pass={rep['pass']} accepted={rep['accepted_conditions']} n={len(ranked)} elapsed={rep.get('elapsed_s')}s",
          f"- max |Δ|={out['max_abs_mean_delta']} median={out['median_abs_mean_delta']} reaches_1.0={out['reaches_1_0']}",
          f"- 负 decision 条件数：{len(neg_decision)}/{len(rows)}；top4_for_aux={top4}", "",
          "## 按 A 变体", "", "| A | n | mean abs | max abs | best |", "|---|---:|---:|---:|---|"]
    for k, v in out["by_a"].items():
        b = out["best_by_a"][k]
        md.append(f"| {k} | {v['n']} | {v['mean']} | {v['max']} | {b['name'] if b else '-'} ({b['mean_delta'] if b else ''}, {b['same_sign'] if b else ''}) |")
    md += ["", "## 按 C 配置", "", "| C | n | mean abs | max abs | best |", "|---|---:|---:|---:|---|"]
    for k, v in out["by_c"].items():
        b = out["best_by_c"][k]
        md.append(f"| {k} | {v['n']} | {v['mean']} | {v['max']} | {b['name'] if b else '-'} ({b['mean_delta'] if b else ''}, {b['same_sign'] if b else ''}) |")
    md += ["", "## 按词", "", "| word | n | mean abs | max abs | best |", "|---|---:|---:|---:|---|"]
    for k, v in out["by_word"].items():
        b = out["best_by_word"][k]
        md.append(f"| {k} | {v['n']} | {v['mean']} | {v['max']} | {b['name'] if b else '-'} ({b['mean_delta'] if b else ''}, {b['same_sign'] if b else ''}) |")
    md += ["", "## Top 10", "", "| rank | condition | word | A | C | best axis | mean_delta | abs | same_sign | passed |", "|---:|---|---|---|---|---|---:|---:|---:|---|"]
    for i, r in enumerate(rows[:10], 1):
        md.append(f"| {i} | {r['name']} | {r['word']} | {r['a_variant']} | {r['c_config']} | {r['best_axis']} | {r['mean_delta']} | {r['abs_mean_delta']} | {r['same_sign']} | {r['condition_passed']} |")
    AN_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("wrote", AN_MD, "top4", top4, "max", out["max_abs_mean_delta"])


if __name__ == "__main__":
    main()
