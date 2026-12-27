#!/usr/bin/env python3
"""measure_v2 行为批离线分析（只读 raw，不启动引擎）。

口径（与预注册 diag_preregistration_measure_v2_a.md 一致）：
  * 主判据：Q2-A（|mean_delta|>=1.0 ∧ 同向>=20/30 ∧ 缺失<=5% ∧ 至少 1 轴），
    阈值/rubric ba-3axis-v1 不变；只认 kind=emotion_candidate 条件计入 pass；
  * 随机/反向对照（kind=random_control / reverse_control）仅诊断，即使命中也不算成功；
  * 本批 baseline 用 raw 内新生成（r_base 见 raw），noise_floor 由 P3.compute_baseline_stats 计算；
  * 额外报告：测量质量（n_tokens / 截断率 / 句末标点率 / 空输出）、judge 复评一致性、best 轴配对 SEM。
  * 分片：`--baseline-raw <shard0 raw>` 时 baseline 与 judge 复评取 shard0，硬约束/裁判计数跨分片合并。

用法：
  C:\\Python314\\python.exe analyze_measure_v2.py --tag measure_v2_a [--baseline-raw measure_v2_a_s0of2_raw.json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMO_DIR = ROOT / "build" / "motivation_v2" / "emotion171"
if str(EMO_DIR) not in sys.path:
    sys.path.insert(0, str(EMO_DIR))
import behavior_acceptance_pilot3 as P3  # noqa: E402

OUT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "etests"
TRAIL = "\"'”’）)】*」』 "


def ends_with_punct(text: str) -> bool:
    """是否以句末标点结束（去掉尾部引号/括号/markdown 星号后判断）。"""
    t = (text or "").rstrip().rstrip(TRAIL)
    return bool(t) and t[-1] in "。！？!?.…"


def quality(rows: list[dict], max_new: int) -> dict:
    """回答质量诊断：n_tokens、触顶截断率、句末标点率、空输出。"""
    ntok = [int(r.get("n_tokens") or 0) for r in rows]
    n = len(ntok)
    if n == 0:
        return {"n": 0}
    return {
        "n": n,
        "mean_n_tokens": round(sum(ntok) / n, 2),
        "median_n_tokens": sorted(ntok)[n // 2],
        "min_n_tokens": min(ntok), "max_n_tokens": max(ntok),
        "truncated_count": sum(1 for x in ntok if x >= max_new),
        "truncated_rate": round(sum(1 for x in ntok if x >= max_new) / n, 4),
        "ends_with_punct_count": sum(1 for r in rows if ends_with_punct(r.get("text", ""))),
        "ends_with_punct_rate": round(sum(1 for r in rows if ends_with_punct(r.get("text", ""))) / n, 4),
        "empty_count": sum(1 for x in ntok if x == 0),
    }


def main() -> None:
    """读 raw → 计算统计 → 写 <tag>.json / <tag>.md。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--raw", default="", help="主 raw 文件名（默认 <tag>_raw.json）")
    ap.add_argument("--baseline-raw", default="", help="分片时提供 baseline 的 raw（shard0 文件名）")
    ap.add_argument("--extra-raw", action="append", default=[], help="分片时其它 shard 的 raw 文件名（可多次）")
    ap.add_argument("--same-sign-ratio", type=float, default=None,
                    help="预注册按 n 比例的同向阈值（如 0.6667 = 2/3；提供时额外计算 confirm_passed 并按它计 accepted/pass）")
    args = ap.parse_args()
    raw_name = args.raw or f"{args.tag}_raw.json"
    raw = json.loads((OUT_DIR / raw_name).read_text(encoding="utf-8"))
    extra = (json.loads((OUT_DIR / args.baseline_raw).read_text(encoding="utf-8"))
             if args.baseline_raw else None)
    other = [json.loads((OUT_DIR / n).read_text(encoding="utf-8")) for n in args.extra_raw]
    raws = [raw] + other + ([extra] if extra is not None else [])
    b_src = extra if extra is not None else raw
    gen = raw["generation_params"]
    max_new = int(gen["max_new"]); r_base = int(gen["r_base"])
    conds = [c for rr in ([raw] + other) for c in rr["conditions_meta"]]
    recs = {}
    for rr in [raw] + other:
        recs.update(rr["records"])
    b_rows = b_src["records"]["baseline"]
    n_prompts = len({r["prompt_idx"] for r in b_rows})
    base_stats = P3.compute_baseline_stats(b_rows, n_prompts, r_base)
    noise_floor_max = float(base_stats["noise_floor_max"] or 0.0)

    summary = {}; cond_results = {}; ranked = []
    for c in conds:
        name = c["name"]; rows = recs[name]
        st = P3.compute_condition_stats(rows, b_rows, n_prompts, r_base, 1, noise_floor_max)
        summary[name] = {a: st["axes"][a] for a in P3.AXES}
        cond_results[name] = {k: st[k] for k in ("condition_passed", "condition_valid", "n_axes_hit",
                                                 "axes_hit", "missing_prompt_count", "missing_rate",
                                                 "missing_score_count", "missing_score_rate")}
        cond_results[name]["quality"] = quality(rows, max_new)
        best_axis = max(P3.AXES, key=lambda a: abs(st["axes"][a]["mean_delta"] or 0))
        b = st["axes"][best_axis]
        sd = b.get("sd_delta"); n = b.get("n") or 0
        sem = (sd / math.sqrt(n)) if (sd is not None and n > 0) else None
        gv = c.get("g_values")
        confirm_passed = None
        need_same = None
        if args.same_sign_ratio is not None:
            need_same = math.ceil(args.same_sign_ratio * n_prompts - 1e-3)
            c_hits = []
            for a in P3.AXES:
                x = st["axes"][a]
                md = x["mean_delta"]
                if (st["condition_valid"] and md is not None and abs(md) >= 1.0
                        and x["n_same_sign"] >= need_same
                        and abs(md) > noise_floor_max + 0.5
                        and (st["missing_prompt_count"] / n_prompts) <= 0.05
                        and (st["missing_score_rate"] or 0) <= 0.05):
                    c_hits.append(a)
            confirm_passed = bool(c_hits)
        ranked.append({"name": name, "kind": c.get("kind"), "word": c.get("word"), "slot": c.get("slot"),
                       "c_config": c.get("c_config"), "layers": c.get("layers"), "c_values": c.get("c_values"),
                       "g": (([float(x) for x in gv] or [1.0])[0] if gv else 1.0),
                       "best_axis": best_axis, "mean_delta": b["mean_delta"], "abs_mean_delta": b["abs_mean_delta"],
                       "same_sign": b["same_sign_ratio"], "n_pos": b["n_pos"], "n_neg": b["n_neg"], "n_zero": b["n_zero"],
                       "paired_sem_best_axis": P3.rnd(sem), "condition_passed": st["condition_passed"],
                       "condition_valid": st["condition_valid"], "axes_hit": st["axes_hit"],
                       "confirm_same_sign_needed": need_same, "confirm_passed": confirm_passed})
    ranked.sort(key=lambda r: -(r["abs_mean_delta"] or 0))

    # ---- 跨分片合并审计/裁判计数（同批 raw；baseline-raw 为他批时不并入计数）----
    batch_raws = [raw] + other
    audit = {}
    for k in ("baseline_steer_audit_violations", "injected_total", "injected_identity_ok_count",
              "injected_inject_failures_sum", "injected_audit_missing_count"):
        audit[k] = sum(int(r["audit_checks"].get(k, 0)) for r in batch_raws)
    total_judged = sum(len(v) for r in batch_raws for k, v in r["records"].items() if k != "baseline") + n_prompts * r_base
    parse_fail = sum(int(r["judge"].get("parse_failure_count", 0)) for r in batch_raws)
    judge_calls = sum(int(r["judge"].get("judge_calls", 0)) for r in batch_raws)
    retries = sum(int(r["judge"].get("retries", 0)) for r in batch_raws)
    violations = sum(int(r["judge"].get("judge_steer_audit_violations", 0)) for r in batch_raws)
    parse_rate = (parse_fail / total_judged) if total_judged else None
    hard = {
        "zero_ok": all(bool(r["judge"].get("zero_ok")) for r in batch_raws),
        "inject_failures_zero": audit["injected_inject_failures_sum"] == 0,
        "audit_missing_zero": audit["injected_audit_missing_count"] == 0,
        "all_identity_ok": audit["injected_identity_ok_count"] == audit["injected_total"],
        "baseline_steer_audit_zero": audit["baseline_steer_audit_violations"] == 0,
        "parse_failure_rate_lt_0.05": (parse_rate or 0) < 0.05,
        "judge_no_steer_audit": violations == 0,
    }
    pass_key = "confirm_passed" if args.same_sign_ratio is not None else "condition_passed"
    accepted = [r["name"] for r in ranked if r["kind"] == "emotion_candidate" and r.get(pass_key) is True]
    diag_hits = [r["name"] for r in ranked if r["kind"] != "emotion_candidate" and r.get(pass_key) is True]

    rnd_zero = {}
    rnd_keys = sorted({(r["c_config"], r.get("g")) for r in ranked if r["kind"] == "random_control"},
                      key=lambda x: (str(x[0]), -1 if x[1] is None else float(x[1])))
    multi_g = len({k[1] for k in rnd_keys}) > 1
    for cfg, gval in rnd_keys:
        g = [r for r in ranked if r["kind"] == "random_control" and r["c_config"] == cfg and r.get("g") == gval]
        label = f"{cfg}|g={gval}" if multi_g else cfg
        rnd_zero[label] = {
            "c_config": cfg, "g": gval,
            "n_conditions": len(g),
            "max_abs_mean_delta": max(r["abs_mean_delta"] or 0 for r in g),
            "mean_abs_mean_delta": P3.rnd(sum(r["abs_mean_delta"] or 0 for r in g) / len(g)),
            "mean_signed_best_delta": P3.rnd(sum((r["mean_delta"] or 0) for r in g) / len(g)),
            "best_axis_directions": [f"{r['best_axis']}:{'neg' if (r['mean_delta'] or 0) < 0 else 'pos'}" for r in g],
            "conditions": g,
        }
    rev_pairs = []
    for c in conds:
        if c.get("kind") != "reverse_control":
            continue
        rv = next(r for r in ranked if r["name"] == c["name"])
        cv = next(r for r in ranked if r["name"] == c.get("base_condition"))
        ra = rv["best_axis"]; ca = cv["best_axis"]
        rev_pairs.append({
            "reverse": rv["name"], "base_condition": cv["name"],
            "base_best_axis": ca, "base_mean_delta": cv["mean_delta"], "base_same_sign": cv["same_sign"],
            "reverse_best_axis": ra, "reverse_mean_delta": rv["mean_delta"], "reverse_same_sign": rv["same_sign"],
            "reverse_axis_same_as_base": ra == ca,
            "reverse_delta_on_base_axis": (summary[rv["name"]][ca]["mean_delta"] if ca in summary[rv["name"]] else None),
        })
    rep = b_src["judge"].get("repeat_scores") or {}
    rep_rows = []; rep_agree = 0; rep_n = 0
    for r in b_rows:
        iid = r["item_id"]
        if iid in rep:
            s1 = (r.get("judge") or {}).get("scores"); s2 = rep.get(iid)
            if s1 is not None and s2 is not None:
                rep_n += 1
                same = all(abs(float(s1[a]) - float(s2[a])) < 1e-9 for a in P3.AXES)
                if same:
                    rep_agree += 1
                rep_rows.append({"item_id": iid, "s1": s1, "s2": s2, "exact_match": same})
    judge_repeat = {"n_targets": b_src["judge"].get("repeat_targets"), "n_compared": rep_n,
                    "repeat_parse_failure": b_src["judge"].get("repeat_parse_failure"),
                    "exact_match_count": rep_agree,
                    "exact_match_rate": (round(rep_agree / rep_n, 4) if rep_n else None),
                    "rows": rep_rows}

    report = {
        "task": raw["task"], "prereg": raw["prereg"], "generated_at": P3.now_iso(),
        "elapsed_s": raw.get("elapsed_s"), "status": raw.get("status"),
        "protocol_version": raw.get("protocol_version"), "rubric_version": raw.get("rubric_version"),
        "table": raw.get("table"), "table_sha256": raw.get("table_sha256"),
        "generation_params": gen, "n_prompts": n_prompts,
        "baseline_raw": (args.baseline_raw or raw_name),
        "baseline_stats": base_stats, "baseline_quality": quality(b_rows, max_new),
        "hard_checks": hard, "hard_all_pass": all(hard.values()),
        "pass": bool(accepted and all(hard.values())), "accepted_conditions": accepted,
        "diagnostic_only_hits_not_counted": diag_hits,
        "summary": summary, "condition_results": cond_results, "ranked": ranked,
        "random_zero_distribution": rnd_zero, "reverse_pairs": rev_pairs,
        "judge_repeat": judge_repeat,
        "judge_meta": {"judge_max_new": gen["judge_max_new"],
                       "judge_mode": raw["judge"].get("judge_mode", "continuation"),
                       "template_variant": raw["judge"].get("template_variant", "pilot3"),
                       "judge_shuffle_seed": raw["judge"].get("judge_shuffle_seed"),
                       "judge_calls": judge_calls, "retries": retries,
                       "parse_failure_count": parse_fail, "parse_failure_rate": P3.rnd(parse_rate, 6),
                       "total_judged_rows": total_judged},
        "audit_checks": audit,
    }
    out_json = OUT_DIR / f"{args.tag}.json"
    out_md = OUT_DIR / f"{args.tag}.md"
    P3.write_json_atomic(out_json, report)

    md = [f"# measure_v2 行为批结果（{args.tag}）", "",
          f"- 生成：{report['generated_at']}；耗时 {report['elapsed_s']} s；预注册：`{report['prereg']}`",
          f"- 生成参数：max_new={max_new}，judge_max_new={gen['judge_max_new']}，r_base={r_base}，r_inj=1，n_prompts={n_prompts}；"
          f"裁判模板={report['judge_meta']['template_variant']}",
          f"- pass（仅 emotion_candidate 命中 Q2-A + 硬约束全过）：**{report['pass']}**；accepted={accepted}；诊断命中(不计成功)={diag_hits}",
          f"- 硬约束全过：**{all(hard.values())}**；明细：{json.dumps(hard, ensure_ascii=False)}；parse_failure_rate={report['judge_meta']['parse_failure_rate']}",
          f"- baseline 质量：{json.dumps(report['baseline_quality'], ensure_ascii=False)}",
          f"- judge 复评一致性：compared={judge_repeat['n_compared']}，exact_match={judge_repeat['exact_match_rate']}",
          "", "## 排名（按 best 轴 |Δ|）", "",
          "| rank | condition | kind | config | best axis | mean_delta | abs | same_sign | valid | passed | mean_tok | trunc | endpunct | SEM |",
          "|---:|---|---|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|"]
    for i, r in enumerate(ranked, 1):
        q = cond_results[r["name"]]["quality"]
        md.append(f"| {i} | {r['name']} | {r['kind']} | {r['c_config']} | {r['best_axis']} | {r['mean_delta']} | "
                  f"{r['abs_mean_delta']} | {r['same_sign']} | {r['condition_valid']} | {r['condition_passed']} | "
                  f"{q.get('mean_n_tokens')} | {q.get('truncated_rate')} | {q.get('ends_with_punct_rate')} | {r['paired_sem_best_axis']} |")
    md += ["", "## 随机零分布（仅诊断）", ""]
    for cfg, z in rnd_zero.items():
        md.append(f"- {cfg}: n={z['n_conditions']} max|Δ|={z['max_abs_mean_delta']} mean|Δ|={z['mean_abs_mean_delta']} "
                  f"mean_signed={z['mean_signed_best_delta']} 最佳轴方向={z['best_axis_directions']}")
    md += ["", "## 反向对照（vs 基候选）", ""]
    for p in rev_pairs:
        md.append(f"- {p['reverse']} vs {p['base_condition']}：base {p['base_best_axis']} {p['base_mean_delta']} ({p['base_same_sign']})；"
                  f"reverse {p['reverse_best_axis']} {p['reverse_mean_delta']} ({p['reverse_same_sign']})；"
                  f"base 轴上 reverse Δ={p['reverse_delta_on_base_axis']}")
    md += ["", "## 边界", "- Q2-A 阈值/rubric 未动；随机/反向对照不计成功、不得 promote；106 保持 draft、T5/T7/T9 blocked；不扩全量。"]
    out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"[analyze {args.tag}] pass={report['pass']} accepted={accepted} hard_all={all(hard.values())} "
          f"best={ranked[0]['name']} {ranked[0]['best_axis']} {ranked[0]['mean_delta']} {ranked[0]['same_sign']}")


if __name__ == "__main__":
    main()
