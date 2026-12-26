#!/usr/bin/env python3
"""生成 ABCD 联合覆盖实验的条件清单（conditions JSON）。

A 变体：
  best         : 按 2×2 行为验收每个词 best |Δ| 最大的 cell（若最高 < --best-floor，则用 --fallback-cell）
  fusion_all   : 4 个 cell 逐层融合方向（表 diag_abcd.fusion_slots.fusion_all）
  fusion_dec   : decision_off + decision_thinking 逐层融合方向（fusion_dec）
C 配置（layer,c list）：
  L19_c0.3 / multi5_c0.2 / multi5_c0.3 / multi5_c0.5
D：方向表为 Q4 同精度逐层方向（engine layers 9/14/19/24/29）。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
OUT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "etests"
TABLE = ROOT / "data" / "generated" / "emotion171" / "option4" / "steer_vectors_loadable_abcd.json"
LAYERS = (9, 14, 19, 24, 29)
LAYERS_LATE = (24, 29, 34, 36, 39)
C_CONFIGS = {
    "L19_c0.3": [{"layer": 19, "c": 0.3}],
    "multi5_c0.2": [{"layer": l, "c": 0.2} for l in LAYERS],
    "multi5_c0.3": [{"layer": l, "c": 0.3} for l in LAYERS],
    "multi5_c0.5": [{"layer": l, "c": 0.5} for l in LAYERS],
    "multi5_late_c0.2": [{"layer": l, "c": 0.2} for l in LAYERS_LATE],
    "multi5_late_c0.3": [{"layer": l, "c": 0.3} for l in LAYERS_LATE],
}
CELL_ORDER = ["rp_off", "rp_thinking", "decision_off", "decision_thinking"]


def pick_best_cell(behavior: dict, word: str, fallback: str) -> tuple[str, float]:
    """按 2×2 行为结果选每词 best |Δ| 最大的 cell；低于 floor 或缺失时回退。"""
    best_cell, best_abs = None, -1.0
    for cell in CELL_ORDER:
        name = f"{word}_{cell}"
        r = behavior.get("condition_results", {}).get(name)
        if r is None:
            continue
        # summary 里 best 轴 abs
        s = behavior.get("summary", {}).get(name, {})
        vals = [abs(v.get("mean_delta") or 0.0) for v in s.values()]
        m = max(vals) if vals else 0.0
        if m > best_abs + 1e-12:
            best_abs, best_cell = m, cell
    if best_cell is None:
        return fallback, 0.0
    return best_cell, best_abs


def main() -> None:
    """写 conditions JSON。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--behavior-json", type=Path, default=OUT_DIR / "cot_source_2x2_behavior.json")
    ap.add_argument("--a-variants", default="best,fusion_all")
    ap.add_argument("--fallback-cell", default="decision_thinking")
    ap.add_argument("--best-floor", type=float, default=0.40)
    ap.add_argument("--c-configs", default="L19_c0.3,multi5_c0.2,multi5_c0.3,multi5_c0.5")
    ap.add_argument("--out", type=Path, default=OUT_DIR / "abcd_conditions_v1.json")
    args = ap.parse_args()
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    meta = table["diag_abcd"]
    slots = meta["slots"]; fusion_slots = meta["fusion_slots"]
    behavior = json.loads(args.behavior_json.read_text(encoding="utf-8")) if args.behavior_json.is_file() else {}
    a_variants = [x.strip() for x in args.a_variants.split(",") if x.strip()]
    c_names = [x.strip() for x in args.c_configs.split(",") if x.strip()]
    conds = []; chosen = {}
    for w in meta["words"]:
        best_cell, best_abs = pick_best_cell(behavior, w, args.fallback_cell)
        use_best = best_cell if (behavior and best_abs >= args.best_floor) else args.fallback_cell
        chosen[w] = {"best_cell_by_2x2": best_cell, "best_abs_mean_delta_2x2": round(best_abs, 4),
                     "a_best_used": use_best, "fallback": args.fallback_cell, "best_floor": args.best_floor}
        for av in a_variants:
            if av == "best":
                slot = slots[w][use_best]; a_label = f"best_{use_best}"
            elif av in ("fusion_all", "fusion_dec"):
                slot = fusion_slots[av][w]; a_label = av
            else:
                raise SystemExit(f"unknown A variant: {av}")
            for cname in c_names:
                units = C_CONFIGS[cname]
                conds.append({"name": f"{w}_{a_label}_{cname}", "word": w, "a_variant": av,
                              "slot": int(slot), "c_config": cname, "units": units})
    doc = {"version": "abcd_conditions_v1", "prereg": "data/reports/motivation_v2/etests/diag_preregistration_abcd_v1.md",
           "table": str(TABLE.relative_to(ROOT)).replace("\\", "/"), "layers": list(LAYERS),
           "a_variants": a_variants, "c_configs": c_names, "chosen_a": chosen, "n_conditions": len(conds),
           "conditions": conds}
    args.out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out} n={len(conds)}")
    for c in conds:
        print(" ", c["name"], "slot", c["slot"], [(u["layer"], u["c"]) for u in c["units"]])
    print("chosen_a:", json.dumps(chosen, ensure_ascii=False))


if __name__ == "__main__":
    main()
