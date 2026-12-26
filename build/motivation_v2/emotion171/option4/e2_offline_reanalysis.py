#!/usr/bin/env python3
"""E2：离线重分析 pilot3 的 270 条盲评，减主题/基线偏置后重算同向率（0 GPU）。"""
from __future__ import annotations

import json
import math
import random
import statistics
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
REPORT_DIR = ROOT / "data" / "reports" / "motivation_v2"
OUT_DIR = REPORT_DIR / "etests"
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT_JSON = OUT_DIR / "e2_offline_reanalysis.json"
OUT_MD = OUT_DIR / "e2_offline_reanalysis.md"
PILOT_RAW = REPORT_DIR / "behavior_ab_raw_pilot3.json"
PROMPTS = REPORT_DIR / "behavior_prompts_v1.json"
WORDS = ("jealous", "afraid", "nostalgic")
AXES = ("action", "warmth", "decision")
C = "0.3"
CATEGORIES = ("life", "work", "social")


def scores(rec: dict) -> dict | None:
    """取裁判分数。"""
    j = rec.get("judge")
    if not isinstance(j, dict) or not j.get("parse_ok"):
        return None
    sc = j.get("scores")
    if not isinstance(sc, dict) or not all(isinstance(sc.get(a), (int, float)) for a in AXES):
        return None
    return {a: float(sc[a]) for a in AXES}


def mean(xs):
    """均值（空返 None）。"""
    return sum(xs) / len(xs) if xs else None


def sd(xs):
    """样本标准差。"""
    return statistics.stdev(xs) if len(xs) >= 2 else None


def sign_count(deltas, m):
    """同向计数。"""
    if m is None or m == 0:
        return 0, 0, 0
    pos = sum(1 for d in deltas if d > 0)
    neg = sum(1 for d in deltas if d < 0)
    zero = sum(1 for d in deltas if d == 0)
    return (pos if m > 0 else neg), pos, neg


def fit_line(xs, ys):
    """最小二乘 y = a + b x。"""
    n = len(xs)
    if n < 2:
        return None, None
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return my, 0.0
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    return my - b * mx, b


def t_stat_crude(deltas, null=0.0):
    """单样本 t 值（仅诊断）。"""
    n = len(deltas)
    if n < 2:
        return None
    m = mean(deltas); s = sd(deltas)
    if not s:
        return None
    return m / (s / math.sqrt(n))


def main() -> None:
    """执行 E2 分析并写报告。"""
    raw = json.loads(PILOT_RAW.read_text(encoding="utf-8"))
    prompts_doc = json.loads(PROMPTS.read_text(encoding="utf-8"))
    prompts = prompts_doc["prompts"]
    prompt_meta = {int(p["idx"]) if "idx" in p else i: p for i, p in enumerate(prompts)}
    # 兼容 prompt_idx 与列表索引
    pcat = {}
    for i, p in enumerate(prompts):
        pidx = int(p.get("prompt_idx", i))
        pcat[pidx] = p.get("category", "unknown")
    base_rows = raw["records"]["baseline"]
    base = {(r["prompt_idx"], r["replica"]): scores(r) for r in base_rows}
    n_prompts = len(prompts)
    # 每 prompt baseline 均值
    bmean = {}
    for pi in range(n_prompts):
        vals = [base[(pi, rr)] for rr in range(3) if base.get((pi, rr)) is not None]
        bmean[pi] = {a: mean([v[a] for v in vals]) for a in AXES} if vals else None

    # 构造 per word/prompt delta
    delta = {w: {pi: {a: None for a in AXES} for pi in range(n_prompts)} for w in WORDS}
    for w in WORDS:
        rows = raw["records"][f"{w}_c{C}"]
        by_pi = {}
        for r in rows:
            by_pi.setdefault(r["prompt_idx"], []).append(scores(r))
        for pi in range(n_prompts):
            inj = [s for s in by_pi.get(pi, []) if s is not None]
            if inj and bmean[pi] is not None:
                im = {a: mean([s[a] for s in inj]) for a in AXES}
                for a in AXES:
                    delta[w][pi][a] = im[a] - bmean[pi][a]

    results = {"master": {}, "per_word": {}}
    for a in AXES:
        # prompt 公共偏置（跨 3 词均值）
        prompt_bias = {}
        for pi in range(n_prompts):
            ds = [delta[w][pi][a] for w in WORDS if delta[w][pi][a] is not None]
            prompt_bias[pi] = mean(ds)
        # 基线分数（跨 prompt）与 delta 的回归
        base_scores = [bmean[pi][a] for pi in range(n_prompts) if bmean[pi] is not None]
        results["master"][a] = {
            "baseline_prompt_mean": {
                "overall_mean": round(mean(base_scores), 4),
                "overall_sd": round(sd(base_scores), 4),
                "min": round(min(base_scores), 4),
                "max": round(max(base_scores), 4),
                "by_category": {
                    cat: round(mean([bmean[pi][a] for pi in range(n_prompts) if pcat.get(pi) == cat]), 4)
                    for cat in CATEGORIES if any(pcat.get(pi) == cat for pi in range(n_prompts))
                },
            },
            "prompt_common_bias": {
                "mean": round(mean([prompt_bias[pi] for pi in range(n_prompts) if prompt_bias[pi] is not None]), 4),
                "sd": round(sd([prompt_bias[pi] for pi in range(n_prompts) if prompt_bias[pi] is not None]), 4),
            },
        }
        for w in WORDS:
            raw_d = [delta[w][pi][a] for pi in range(n_prompts) if delta[w][pi][a] is not None]
            # 1) prompt-centering: 减每个 prompt 跨 3 词的平均 delta
            centered = [delta[w][pi][a] - prompt_bias[pi] for pi in range(n_prompts)
                        if delta[w][pi][a] is not None and prompt_bias[pi] is not None]
            # 2) baseline-regression 去基线偏置：对每个词，用 baseline score 拟合 delta ~ b，取残差+原始均值（保留 centered mean? report both raw residual mean and centered around zero?）
            bs = [bmean[pi][a] for pi in range(n_prompts) if delta[w][pi][a] is not None]
            a0, b1 = fit_line(bs, raw_d)
            # 基线天花板/地板偏置：按剩余空间（10-b 或 b）归一化 delta；并按 baseline 分数分三层
            norm = []
            for d, b in zip(raw_d, bs):
                head = (10.0 - b) if d > 0 else b
                norm.append(d / max(head, 0.5))
            triples = sorted(zip(bs, raw_d), key=lambda x: x[0])
            terciles = {}
            for li, name in enumerate(("low_baseline", "mid_baseline", "high_baseline")):
                part = triples[li * len(triples) // 3:(li + 1) * len(triples) // 3]
                vals = [d for _, d in part]
                if vals:
                    m = mean(vals); same, pos, neg = sign_count(vals, m)
                    terciles[name] = {"n": len(vals), "baseline_range": [round(part[0][0], 2), round(part[-1][0], 2)],
                                      "mean_delta": round(m, 4) if m is not None else None,
                                      "same_sign_ratio": f"{same}/{len(vals)}"}
            # 3) 同向率重算
            def pack(vals, name):
                m = mean(vals)
                same, pos, neg = sign_count(vals, m)
                return {
                    "name": name, "n": len(vals), "mean_delta": round(m, 4) if m is not None else None,
                    "sd_delta": round(sd(vals), 4) if sd(vals) is not None else None,
                    "n_same_sign": same, "same_sign_ratio": f"{same}/{len(vals)}",
                    "n_pos": pos, "n_neg": neg, "t_stat": round(t_stat_crude(vals), 3) if t_stat_crude(vals) is not None else None,
                }
            by_cat = {}
            for cat in CATEGORIES:
                vals = [delta[w][pi][a] for pi in range(n_prompts) if pcat.get(pi) == cat and delta[w][pi][a] is not None]
                if vals:
                    by_cat[cat] = pack(vals, f"cat_{cat}")
            results["per_word"].setdefault(w, {})[a] = {
                "raw": pack(raw_d, "raw"),
                "prompt_centered": pack(centered, "prompt_centered"),
                "headroom_normalized": pack(norm, "headroom_normalized"),
                "baseline_terciles": terciles,
                "baseline_delta_regression": {"intercept": round(a0, 4) if a0 is not None else None, "slope": round(b1, 4) if b1 is not None else None},
                "by_category": by_cat,
            }

    # 汇总结论：各词最佳轴（按 raw |mean_delta|）的三种口径同向率
    summary = []
    for w in WORDS:
        best = max(AXES, key=lambda a: abs(results["per_word"][w][a]["raw"]["mean_delta"] or 0))
        d = results["per_word"][w][best]
        summary.append({
            "word": w, "best_axis": best,
            "raw": d["raw"], "prompt_centered": d["prompt_centered"],
            "headroom_normalized": d["headroom_normalized"],
            "baseline_terciles": d["baseline_terciles"],
            "baseline_delta_regression": d["baseline_delta_regression"],
            "by_category": {k: {"mean_delta": v["mean_delta"], "same_sign_ratio": v["same_sign_ratio"]} for k, v in d["by_category"].items()},
        })
    # 相关性：prompt类别与 baseline 分数差异、bias 幅度
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source": str(PILOT_RAW.relative_to(ROOT)).replace("\\", "/"),
        "method": {
            "raw": "pilot3 原口径：per-prompt injected(2 reps mean) − baseline(3 reps mean)，mean_delta 跨 30 prompt，同向数 = 与 mean_delta 同号的 prompt 数",
            "prompt_centered": "减每个 prompt 跨 3 词的平均 delta（去主题/共同偏置），再跨 prompt 均值与同向数",
            "headroom_normalized": "delta / 剩余空间（正 delta 除 10−baseline，负 delta 除 baseline）；同向数为相对归一化均值同号 prompt 数；同时报告 delta 对 baseline 的 OLS 斜率与 baseline 低/中/高三层的均值/同向率",
            "by_category": "按 prompt 类别（life/work/social）分组，每组内部重算均值与同向数（无跨组混杂）",
        },
        "notes": "E2 仅离线诊断，不改 Q2-A 阈值/不 promote；结论看同向率与均值在去偏置后是否接近 1.0/20-of-30。",
        "master": results["master"],
        "per_word": results["per_word"],
        "summary": summary,
    }
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    md = [
        "# E2：pilot3 270 条盲评离线重分析（减主题/基线偏置）",
        "",
        f"- 来源：`{out['source']}`；生成：{out['generated_at']}",
        "- 口径：raw = pilot3 原口径；prompt_centered = 减每个 prompt 跨 3 词平均 delta；raw = pilot3 原口径；prompt_centered = 减每个 prompt 跨 3 词平均 delta；headroom_normalized = delta 按剩余空间归一；另报告 baseline 对 delta 的 OLS 斜率与低/中/高基线三层；by_category = 按 prompt 类别分组。",
        "",
        "| 词 | 最佳轴 | 口径 | mean_delta | 同向 | t |",
        "|---|---|---|---:|---:|---:|",
    ]
    for s in summary:
        for key in ("raw", "prompt_centered", "headroom_normalized"):
            p = s[key]
            md.append(f"| {s['word']} | {s['best_axis']} | {key} | {p['mean_delta']} | {p['same_sign_ratio']} | {p['t_stat']} |")
    md += ["", "## 按 prompt 类别（raw delta）", "", "| 词/轴 | life | work | social |", "|---|---:|---:|---:|"]
    for s in summary:
        md.append(f"| {s['word']}/{s['best_axis']} | {s['by_category'].get('life', {}).get('mean_delta')} ({s['by_category'].get('life', {}).get('same_sign_ratio')}) | {s['by_category'].get('work', {}).get('mean_delta')} ({s['by_category'].get('work', {}).get('same_sign_ratio')}) | {s['by_category'].get('social', {}).get('mean_delta')} ({s['by_category'].get('social', {}).get('same_sign_ratio')}) |")
    md += ["", "## 结论", "- 见 JSON `summary`；若去偏置后同向率仍远低于 20/30、mean_delta 仍远低于 1.0，则证实效应量不足不是主题/基线偏置造成，方向重估（T4d 余弦 1.0）不在评分偏置层面被翻案。"]
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"summary": [{k: s[k] for k in ("word", "best_axis", "raw", "prompt_centered", "headroom_normalized", "baseline_terciles", "baseline_delta_regression")} for s in summary]}, ensure_ascii=False, indent=2), flush=True)
    print("wrote", OUT_JSON, OUT_MD)


if __name__ == "__main__":
    main()
