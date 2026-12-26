#!/usr/bin/env python3
"""T7-c：layer 19 首版 3 词的 A10 范数上界复算（离线、CPU）。

口径
----
  * 输入残差：`data/generated/calib_dump_qwen36`（124 条真实 probe dump，[layer][token][dim] f32）
  * 标定：`data/generated/calib_qwen36/calib.json` 的 engine layer 19 行
    （h_norm=3.159168 / p_bar=-0.003457 / sigma=0.385469，QSA 组）
  * 方向：T5 `data/generated/emotion171/steer_vectors.json` 的 layer 19 行
  * 单元：与 `t7_inject.py` 同形（g=1.0、α=c·h_norm、clamp=p_bar±3σ、write_weight=[1.0]）
  * 判据：`cx_steer.a10.check`（λ = min(1, ε‖H‖/‖Y‖)，不含 δ 项，保守口径）
            对 3 词 × c∈{0.1,0.2,0.3} 逐组复算，全部 PASS 才记为 PASS。

输出
----
  data/generated/emotion171/a10_layer19/{steer_vectors.json,calib.json,units_*.json}
  data/reports/motivation_v2/t7_a10_layer19.json
  data/reports/motivation_v2/t7_a10_layer19.md
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(ROOT))

from cx_steer.a10 import check  # noqa: E402

EMOTION_DIR = ROOT / "data" / "generated" / "emotion171"
T5_TABLE = EMOTION_DIR / "steer_vectors.json"
CALIB_DIR = ROOT / "data" / "generated" / "calib_qwen36"
DUMP_DIR = ROOT / "data" / "generated" / "calib_dump_qwen36"
OUT_DIR = EMOTION_DIR / "a10_layer19"
OUT_JSON = ROOT / "data" / "reports" / "motivation_v2" / "t7_a10_layer19.json"
OUT_MD = ROOT / "data" / "reports" / "motivation_v2" / "t7_a10_layer19.md"

LAYER = 19
LAYER_GROUP = 1  # QSA
WORDS = ("jealous", "afraid", "nostalgic")
C_VALUES = (0.1, 0.2, 0.3)
EPS_GDN = 0.05
EPS_QSA = 0.07
T0 = time.time()


def log(msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time() - T0:.1f}s)", flush=True)


def build_unit(cal: dict, slot: int, c: float) -> dict:
    """按 t7_inject.build_unit 同形构造 layer 19 单 unit。"""
    p_bar = float(cal["p_bar"])
    sigma = float(cal["sigma"])
    h_norm = float(cal["h_norm"])
    inv_sigma = 1.0 / sigma
    three_over = 3.0 / inv_sigma
    return {
        "layer": LAYER,
        "dir_slot": int(slot),
        "layer_group": LAYER_GROUP,
        "alpha_abs": float(c) * h_norm,
        "g": 1.0,
        "g_raw": 1.0,
        "p_bar": p_bar,
        "inv_sigma": inv_sigma,
        "clamp_lo": p_bar - three_over,
        "clamp_hi": p_bar + three_over,
        "write_weight": [1.0],
        "unit_role": 0,
        "flags": 2,
        "pair_mode": 0,
        "opp_unit_index": -1,
    }


def main() -> None:
    """逐词逐档跑 A10 并聚合。"""
    t5 = json.loads(T5_TABLE.read_text(encoding="utf-8"))
    calib_all = json.loads((CALIB_DIR / "calib.json").read_text(encoding="utf-8"))
    cal = calib_all["layers"][str(LAYER)]
    reg = json.loads((EMOTION_DIR / "registration.json").read_text(encoding="utf-8"))
    slots = reg["slots"]["positive"]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(T5_TABLE, OUT_DIR / "steer_vectors.json")
    shutil.copyfile(CALIB_DIR / "calib.json", OUT_DIR / "calib.json")

    if str(LAYER) not in next(iter(t5["directions"].values())):
        raise SystemExit(f"T5 steer_vectors.json 缺 layer {LAYER} 行")

    runs = []
    for word in WORDS:
        slot = int(slots[word])
        for c in C_VALUES:
            unit = build_unit(cal, slot, c)
            units_path = OUT_DIR / f"units_{word}_c{c}.json"
            units_path.write_text(
                json.dumps({"v": 1, "request_id": 9100 + len(runs), "enabled": True,
                            "n_streams": 1, "hidden": 2048, "epsilon": [EPS_GDN, EPS_QSA],
                            "units": [unit]}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            out_path = OUT_DIR / f"a10_{word}_c{c}.json"
            summary = check(
                DUMP_DIR,
                OUT_DIR,
                units_path,
                model="qwen3.6:35a3b",
                eps_gdn=EPS_GDN,
                eps_qsa=EPS_QSA,
                out_path=out_path,
            )
            log(f"{word} c={c} alpha={unit['alpha_abs']:.4f}: "
                f"{summary['verdict']} max_ratio_final={summary['max_ratio_final']:.5f} "
                f"(layer {summary['max_ratio_layer']})")
            runs.append({
                "word": word,
                "dir_slot": slot,
                "c": c,
                "alpha_abs": round(unit["alpha_abs"], 6),
                "out": str(out_path),
                "summary": summary,
            })

    all_pass = all(r["summary"]["verdict"] == "PASS" for r in runs)
    result = {
        "task": "T7-c A10 范数上界复算（engine layer 19 / 首版 3 词）",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "layer": LAYER,
        "layer_group": "QSA",
        "calibration": {k: cal[k] for k in ("p_bar", "sigma", "h_norm", "layer_group") if k in cal},
        "dump_dir": str(DUMP_DIR),
        "n_dumps": len(list(DUMP_DIR.glob("*.json"))),
        "eps": {"GDN": EPS_GDN, "QSA": EPS_QSA},
        "words": list(WORDS),
        "c_values": list(C_VALUES),
        "verdict": "PASS" if all_pass else "FAIL",
        "max_ratio_final_overall": max(r["summary"]["max_ratio_final"] for r in runs),
        "runs": runs,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_md(result)
    log(f"A10 verdict={result['verdict']} max_ratio_final={result['max_ratio_final_overall']:.5f} "
        f"runs={len(runs)} -> {OUT_JSON}")


def write_md(res: dict) -> None:
    """写可读 Markdown 报告。"""
    lines = [
        "# T7-c A10 范数上界复算（engine layer 19 / 首版 3 词）",
        "",
        f"- 生成时间：{res['generated_at']}",
        f"- 层：engine layer {res['layer']}（{res['layer_group']} 组）",
        f"- 标定：p_bar={res['calibration'].get('p_bar')}、sigma={res['calibration'].get('sigma')}、"
        f"h_norm={res['calibration'].get('h_norm')}",
        f"- 残差 dump：`{res['dump_dir']}`（{res['n_dumps']} 条 probe）",
        f"- 判据：`cx_steer.a10.check`，ε_GDN={res['eps']['GDN']}、ε_QSA={res['eps']['QSA']}",
        "",
        f"**总结论：{res['verdict']}**（9 组全部 PASS 才为 PASS；全局最大 ratio_final="
        f"{res['max_ratio_final_overall']:.5f}）",
        "",
        "| 词 | slot | c | alpha_abs | verdict | max_ratio_final | max_ratio_layer | row_count |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in res["runs"]:
        s = r["summary"]
        lines.append(f"| {r['word']} | {r['dir_slot']} | {r['c']} | {r['alpha_abs']} | "
                     f"{s['verdict']} | {s['max_ratio_final']:.5f} | {s['max_ratio_layer']} | "
                     f"{s['row_count']} |")
    lines += [
        "",
        "> 口径说明：`check` 按不含 δ 项的保守口径计算 `λ = min(1, ε‖H‖_F/‖Y‖_F)`；"
        "A10 只验证范数上界，不等价于行为层注入效果。",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
