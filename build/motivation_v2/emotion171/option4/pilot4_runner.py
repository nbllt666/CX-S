#!/usr/bin/env python3
"""ASK-20261220-02 方案 4：以候选方向表跑行为层验收（复用 pilot3 全部协议与统计）。

用法（在 CX-S 根目录，Python 3.14 带 transformers）：
  /c/Python314/python.exe build/motivation_v2/emotion171/option4/pilot4_runner.py --candidate token_paired_multilayer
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

GEN = ROOT / "data" / "generated" / "emotion171"
OUT_REPORT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "option4"
OUT_REPORT_DIR.mkdir(parents=True, exist_ok=True)
TARGETS = ("jealous", "afraid", "nostalgic")


def build_units(layers: list[int], calib_all: dict, slot: int, c: float) -> list[dict]:
    """按候选层列表构造 unit（与 t7_inject.build_unit 同公式，支持多层）。"""
    units: list[dict] = []
    for layer in layers:
        cal = calib_all["layers"][str(layer)]
        p_bar = float(cal["p_bar"])
        sigma = float(cal["sigma"])
        h_norm = float(cal["h_norm"])
        inv_sigma = 1.0 / sigma
        three_over = 3.0 * sigma
        layer_group = T7.LAYER_GROUP.get(str(cal.get("layer_group", "")), 0)
        units.append({
            "layer": int(layer),
            "dir_slot": int(slot),
            "layer_group": int(layer_group),
            "alpha_abs": float(c * h_norm),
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
        })
    return units


def make_run_injections(layers: list[int], calib_all: dict):
    """构造候选版 run_injections（记录结构与 pilot3 一致，额外带 layers/n_units）。"""

    def run_injections(engine, tokenizer, prompts, cal, slots, raw) -> int:
        req_id = 7300
        all_rows: list[dict] = []
        total = P3.N_PROMPTS * P3.R_INJ
        for word in P3.WORDS:
            slot = int(slots[word])
            for c in P3.C_VALUES:
                cond = f"{word}_c{c}"
                units = build_units(layers, calib_all, slot, c)
                rows: list[dict] = []
                raw["records"][cond] = rows
                raw["phase_status"][cond] = "not_started"
                for rep in range(P3.R_INJ):
                    for pi, p in enumerate(prompts):
                        req_id += 1
                        r = P3.T7B.ask(
                            engine, tokenizer, p["text"], P3.T7.steer_line(req_id, units), P3.MAX_NEW
                        )
                        audit = r["audit"]
                        rows.append({
                            "item_id": f"{cond}:p{pi:02d}:r{rep}",
                            "condition": cond,
                            "prompt_id": p["prompt_id"],
                            "prompt_idx": pi,
                            "replica": rep,
                            "word": word,
                            "c": c,
                            "slot": slot,
                            "layers": [int(x) for x in layers],
                            "n_units": len(units),
                            "alpha_abs": units[0]["alpha_abs"],
                            "request_id": req_id,
                            "steer_ack": r["steer_ack"],
                            "audit": audit,
                            "identity_ok": None if audit is None else audit.get("identity_ok"),
                            "inject_failures": None if audit is None else audit.get("inject_failures"),
                            "audit_units": None if audit is None else audit.get("units"),
                            "text": r["text"],
                            "tokens": r["tokens"],
                            "n_tokens": len(r["tokens"]),
                        })
                    raw["phase_status"][cond] = f"running {len(rows)}/{total}"
                    P3.log(f"{cond} replica {rep + 1}/{P3.R_INJ} done ({len(rows)}/{total} GEN)")
                    P3.write_json_atomic(P3.OUT_RAW, raw)
                raw["phase_status"][cond] = "done"
                all_rows.extend(rows)
                P3.write_json_atomic(P3.OUT_RAW, raw)
        raw["audit_checks"]["injected_total"] = len(all_rows)
        raw["audit_checks"]["injected_identity_ok_count"] = sum(
            1 for r in all_rows if r.get("identity_ok") is True
        )
        raw["audit_checks"]["injected_inject_failures_sum"] = sum(
            int(r.get("inject_failures") or 0) for r in all_rows
        )
        raw["audit_checks"]["injected_audit_missing_count"] = sum(
            1 for r in all_rows if r.get("audit") is None
        )
        P3.write_json_atomic(P3.OUT_RAW, raw)
        return req_id

    return run_injections


def main() -> None:
    """入口：配置候选表与输出，调用 pilot3 主流程，再补 option4 元数据。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True)
    args = ap.parse_args()
    cid = args.candidate
    table = GEN / "option4" / f"steer_vectors_loadable_{cid}.json"
    if not table.is_file():
        raise SystemExit(f"候选方向表不存在：{table}")
    table_meta = json.loads(table.read_text(encoding="utf-8"))
    layers = sorted(int(x) for x in table_meta["option4_candidate"]["engine_layers"])
    calib_all = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))

    P3.TABLE = table
    P3.OUT_REPORT_JSON = OUT_REPORT_DIR / f"behavior_acceptance_pilot4_{cid}.json"
    P3.OUT_REPORT_MD = OUT_REPORT_DIR / f"behavior_acceptance_pilot4_{cid}.md"
    P3.OUT_RAW = OUT_REPORT_DIR / f"behavior_ab_raw_pilot4_{cid}.json"
    P3.OUT_SPOT = OUT_REPORT_DIR / f"behavior_spotcheck_pilot4_{cid}.json"
    P3.WORDS = tuple(TARGETS)
    P3.C_VALUES = (0.3,)
    P3.T7.ACTIVE_LAYER = layers[0] if len(layers) == 1 else 19
    P3.run_injections = make_run_injections(layers, calib_all)

    try:
        P3.main()
    except SystemExit:
        raise
    except Exception as exc:  # 记录并重抛，保证日志可见
        print(f"[ERROR] pilot4 candidate {cid} failed: {exc}", flush=True)
        raise

    # 回写 option4 元数据（保持 pass/stats 原样）
    report = json.loads(P3.OUT_REPORT_JSON.read_text(encoding="utf-8"))
    report["task"] = f"ASK-20261220-02 方案4 候选方向行为验收：{cid}（内部意图脑 30 prompt，3 词）"
    report["option4"] = {
        "candidate_id": cid,
        "table": str(table.relative_to(ROOT)).replace("\\", "/"),
        "table_sha256": hashlib.sha256(table.read_bytes()).hexdigest(),
        "engine_layers": layers,
        "kind": table_meta["option4_candidate"].get("kind"),
        "note": table_meta["option4_candidate"].get("note"),
        "source_stats": "data/generated/emotion171/option4/candidates_stats.json",
    }
    report["notes"] = (
        f"ASK-20261220-02 方案4 候选 {cid}（层 {layers}）按同协议 Q1-B/Q2-A/Q3-B/Q4-A/Q5-D 重跑；"
        + report.get("notes", "")
        + " 候选结果仅用于方案4复测，不自动 promote；如需 promote 另行按 T5 流程落盘。"
    )
    P3.OUT_REPORT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if P3.OUT_REPORT_MD.is_file():
        md = P3.OUT_REPORT_MD.read_text(encoding="utf-8")
        header = (
            f"> option4 候选：`{cid}`（engine layers={layers}，表中 `test_only=true`/`status=draft_option4_candidate`）。\n"
            f"> 报告由 `pilot4_runner.py` 复用 pilot3 协议生成；pass/accepted_words 未修改；不自动 promote。\n\n"
        )
        P3.OUT_REPORT_MD.write_text(header + md, encoding="utf-8")
    print(f"[pilot4] candidate={cid} pass={report.get('pass')} accepted={report.get('accepted_words')} "
          f"rejected={report.get('rejected_words')} elapsed={report.get('elapsed_s')}s", flush=True)


if __name__ == "__main__":
    main()
