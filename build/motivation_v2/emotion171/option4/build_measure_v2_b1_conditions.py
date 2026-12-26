#!/usr/bin/env python3
"""measure_v2 B1 批（增益调制 g≠1）：条件清单生成（复用 measure_v2 合并表，不改表）。

设计（预注册 diag_preregistration_measure_v2_b1.md）：
  * 候选：angry_fusion_all_multi5_c0.2（slot 230，layers 9/14/19/24/29，c=0.2）
  * g ∈ {0.0, 2.0}（g=1.0 即 A 批同候选条件，作同批参照）
  * 每 g：候选 1 + 反向 1（slot 240）+ 随机 3 种子（slots 150/151/152，seeds 2026122601..03）
  * 共 10 条件
输出：data/reports/motivation_v2/etests/measure_v2_b1_conditions.json
"""
from __future__ import annotations

import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
ETESTS = ROOT / "data" / "reports" / "motivation_v2" / "etests"
OUT = ETESTS / "measure_v2_b1_conditions.json"
LAYERS = (9, 14, 19, 24, 29)
SEEDS = {2026122601: 150, 2026122602: 151, 2026122603: 152}
GS = (0.0, 2.0)


def gtag(g: float) -> str:
    """g 的标签文本。"""
    return f"g{g}"


def main() -> None:
    """写 B1 条件清单。"""
    t0 = time.time()
    a_conds = json.loads((ETESTS / "measure_v2_a_conditions.json").read_text(encoding="utf-8"))
    def units(g: float) -> list[dict]:
        return [{"layer": l, "c": 0.2, "g": g} for l in LAYERS]
    conds = []
    conds_by_g = {}
    for g in GS:
        block = [{"name": f"angry_fusion_all_multi5_c0.2_{gtag(g)}", "word": "angry",
                  "kind": "emotion_candidate", "a_variant": "fusion_all", "g": g,
                  "slot": 230, "c_config": "multi5_c0.2", "units": units(g)},
                 {"name": f"reverse_angry_fusion_all_multi5_c0.2_{gtag(g)}", "word": "angry",
                  "kind": "reverse_control", "a_variant": "fusion_all_reversed", "g": g,
                  "slot": 240, "c_config": "multi5_c0.2", "units": units(g),
                  "base_condition": f"angry_fusion_all_multi5_c0.2_{gtag(g)}"}]
        for seed, slot in SEEDS.items():
            block.append({"name": f"random_s{seed}_multi5_c0.2_{gtag(g)}", "word": f"control_r{seed}",
                          "kind": "random_control", "a_variant": "random_control", "g": g,
                          "slot": slot, "c_config": "multi5_c0.2", "units": units(g)})
        conds_by_g[g] = block
        conds += block
    base_doc = {"version": "measure_v2_b1_conditions",
                "prereg": "data/reports/motivation_v2/etests/diag_preregistration_measure_v2_b1.md",
                "table": a_conds["table"], "layers": list(LAYERS),
                "baseline_reuse": "measure_v2_a_raw_s0of2.json (A 批新 baseline，同协议 max_new=256 chat 裁判)"}
    OUT.write_text(json.dumps({**base_doc, "n_conditions": len(conds), "conditions": conds},
                              ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for g, block in conds_by_g.items():
        sub = ETESTS / f"measure_v2_b1_g{g}_conditions.json"
        sub.write_text(json.dumps({**base_doc, "n_conditions": len(block), "g": g, "conditions": block},
                                  ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] B1 conditions={len(conds)} -> {OUT.name} + g-subsets ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
