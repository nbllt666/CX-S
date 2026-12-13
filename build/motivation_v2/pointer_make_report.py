#!/usr/bin/env python3
"""Assemble data/reports/motivation_v2/pointer_training_report.json from the stage files.

No numbers are typed by hand: every figure is copied from pointer_dataset.json,
pointer_extract_report.json, pointer_train_result*.json and pointer_eval_result*.json.
"""
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
R = ROOT / "data/reports/motivation_v2"


def read(p, default=None):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else default


def main():
    ds = read(R / "pointer_dataset.json")
    ex = read(R / "pointer_extract_report.json")
    tr = read(R / "pointer_train_result.json")
    ev = read(R / "pointer_eval_result.json")
    tr_ab = read(R / "pointer_train_result_promptopts.json")
    ev_ab = read(R / "pointer_eval_result_promptopts.json")

    if ev is None or tr is None:
        status = "blocked"
        reason = "train/eval artifacts missing"
    elif ex and ex.get("verdict", {}).get("status") in ("partial",):
        status = "partial"
        reason = "extraction stopped by time budget or had failed forwards"
    else:
        status = "ok"
        reason = None

    rep = {
        "report": "pointer_training_report",
        "generated_at_local": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "task": "冻结 35B BF16 主干，离线提取隐藏态，只训练轻量 Pointer/Score 头（不训主干）",
        "status": status,
        "blocked_reason": reason,
        "scope": {
            "writable_roots": ["build/motivation_v2/", "data/reports/motivation_v2/"],
            "untouched": ["contracts/", "public/", "cx_steer/", "cx_serve/", "cx_calib/", "vendor/"],
        },
        "question_bank": {
            "path": ".trae/specs/implement-motivation-affect-engine/contracts/design/t6_question_bank.json",
            "bank_version": ds.get("bank_version") if ds else None,
            "bank_revision": ds.get("bank_revision") if ds else None,
            "questions": ds.get("question_count") if ds else None,
            "dual_track_note": "离线轨（BF16 + Pointer/Score 头）不进入 t9_bind_ack 的 GBIND/BIND_OK（§6.1 B1/B2）",
        },
        "dataset": {
            "path": "data/reports/motivation_v2/pointer_dataset.json",
            "samples_total": ds.get("sample_count"),
            "samples_usable": ds.get("usable_sample_count"),
            "samples_excluded_constant_label": ds.get("excluded_sample_count"),
            "positives": ds.get("positive_count"),
            "negatives": ds.get("negative_count"),
            "split_counts": ds.get("split_counts"),
            "split_rule": ds.get("split_rule"),
            "labeling_mode": ds.get("labeling_mode"),
            "provenance_mix": ds.get("provenance_mix"),
            "generalization_claim": ds.get("generalization_claim"),
            "counts_by_bucket": ds.get("counts_by_bucket"),
        } if ds else None,
        "extraction": {
            "script": "build/motivation_v2/pointer_extract_hidden.py",
            "report": "data/reports/motivation_v2/pointer_extract_report.json",
            "cache": (ex or {}).get("cache"),
            "load_seconds": ((ex or {}).get("stages", {}).get("load", {}) or {}).get("load_seconds"),
            "forward": (ex or {}).get("stages", {}).get("forward"),
            "verdict": (ex or {}).get("verdict"),
            "time_budget_s": (ex or {}).get("time_budget_s"),
        } if ex else None,
        "heads": {
            "weights": (tr or {}).get("weights"),
            "total_params": (tr or {}).get("total_params"),
            "per_type": {k: {kk: vv for kk, vv in (v or {}).items()
                             if kk in ("status", "K", "params", "train_rows", "holdout_rows",
                                       "train_accuracy", "holdout_accuracy", "holdout_nll",
                                       "holdout_expected_mae", "train_loss_final")}
                         for k, v in ((tr or {}).get("heads") or {}).items()},
            "param_reference": "T1 探针（bf16_load_report.json → pointer_head_probe）JevAny PointerHead d=2048,dp=256 = 1,049,088 参数，头自身 0.50–1.00 ms",
            "backbone_trained": False,
        } if tr else None,
        "holdout": {
            "per_type": (ev or {}).get("per_type"),
            "overall": (ev or {}).get("overall_holdout"),
            "ece": {k: (v or {}).get("ece_10bin_equal_frequency")
                    for k, v in ((ev or {}).get("per_type") or {}).items() if isinstance(v, dict)},
            "overall_ece": ((ev or {}).get("overall_holdout") or {}).get("ece_10bin_equal_frequency"),
        } if ev else None,
        "online_contrast": (ev or {}).get("online_choice_token_contrast"),
        "ablation_prompt_position_options": {
            "train": "data/reports/motivation_v2/pointer_train_result_promptopts.json",
            "eval": "data/reports/motivation_v2/pointer_eval_result_promptopts.json",
            "describe": "同一批隐藏态，改用候选短语末 token 的隐藏态作为选项表示（仅文本样本有该位置），"
                        "用于验证“候选位置隐藏态”这条提取路径可用，不作为主线结论",
            "per_type": {k: {kk: vv for kk, vv in (v or {}).items()
                             if kk in ("status", "K", "params", "train_rows", "holdout_rows",
                                       "train_accuracy", "holdout_accuracy", "holdout_nll")}
                         for k, v in ((tr_ab or {}).get("heads") or {}).items()} if tr_ab else None,
            "overall_ece": ((ev_ab or {}).get("overall_holdout") or {}).get("ece_10bin_equal_frequency"),
        } if tr_ab else {"status": "not_run"},
        "claims": {
            "generalization_claim": False,
            "accuracy_claimed": False,
            "statement": ("样本标签全部为构造标签（文本=cue 规则；图像=T10a synthetic_rendered 构造参数）。"
                          "本报告的任何 accuracy / ECE / 一致率只描述这份合成留出集，"
                          "不得当作真实提示词或真实照片上的泛化证据，也不得据此宣称两轨谁更准。"),
            "not_done": [
                "无人工标注（无 Cohen's κ），因此没有真实任务准确率",
                "未回填 t9_bind_ack 的 GBIND/BIND_OK（离线轨按规定不产 ack）",
                "未改 contracts/ 与 public/，未在 T6 设计文档追加（改写到 build/motivation_v2/POINTER_TRAINING.md）",
                "未接入 cx_serve / 引擎侧的在线加载路径（属 T9 头冻结后的工作）",
            ],
        },
        "evidence_paths": [
            "build/motivation_v2/pointer_build_dataset.py",
            "build/motivation_v2/pointer_extract_hidden.py",
            "build/motivation_v2/pointer_train.py",
            "build/motivation_v2/pointer_eval.py",
            "build/motivation_v2/POINTER_TRAINING.md",
            "data/reports/motivation_v2/pointer_dataset.json",
            "data/reports/motivation_v2/pointer_extract_report.json",
            "data/reports/motivation_v2/pointer_extract_console.log",
            "data/reports/motivation_v2/pointer_train_result.json",
            "data/reports/motivation_v2/pointer_eval_result.json",
            "data/reports/motivation_v2/pointer_training_report.json",
        ],
    }
    out = R / "pointer_training_report.json"
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] wrote {out} status={status}")


if __name__ == "__main__":
    main()
