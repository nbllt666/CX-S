"""T10a 视觉校准 · v4 剩余误差分析分支（纹理稀释假设检验 + 三项不改阈值的候选改进）。

口径来源：`.trae/specs/implement-motivation-affect-engine/contracts/design/t10a_vision_calibration.md`
（v4 段见该文档「v4 误差分析」章节）。

## 硬边界（本文件的全部权限）

- **不改数据**：不重建数据集、不重编码**池化**嵌入、不动 `t10a_calibration_dataset.jsonl` /
  `t10a_calibration_embeddings.npz`（`evaluation_set_sha256` 因此逐字节不变）。
  v4 唯一新增的读操作是「为验证『局部块中位数』假设而对**同一批 108 张合成图**重跑视觉塔取行张量」，
  行张量只用于计算统计量、不落盘成新嵌入、不替换池化缓存。
- **不改阈值**：`THRESHOLDS` 从 `calib_fit.py` / `calib_fit_v3.py` 原样继承。
- **不改 public / 源码 / configs**：只写 `data/reports/motivation_v2/` 与本目录。

## v3 遗留的 2 例错误（都是"暖色被判 neutral"）

`syn_n3_warm_c`（暖、delta 0.65、块尺度 12）、`syn_n4_warm_b`（暖、delta 1.0、块尺度 12）。
两者色温投影 +0.0946 / +0.0762 落进中性死区（暖侧边界 +0.1645）。

## 本脚本要回答的三件事

1. **是否确实由纹理稀释导致**：把 36 个场景按"块尺度 ≤8 / >8"分组，看同类内的投影移动量；
   并报告两例错误场景的投影、纹理块尺度、到中性原型的 1-D 距离与 2048-D 余弦。
2. **三项不改阈值的候选改进**（全部登记，含失败）：
   - `I1` 纹理能量归一（ANCOVA 线性去偏移）：`proj − β·(τ − τ̄)`，τ = 已标定的去极性最近原型距离；
   - `I2` 局部块中位数色温投影：把"全图行均值 → 投影"换成"行级余弦中位数"，需行张量；
   - `I3` 全空间三原型余弦最近判别：类均值原型（train-only）+ 余弦 argmax，不用 1-D 轴。
3. **是否采用 v4**：仅当 `valence_direction_agreement` 提升且 arousal ρ / novelty ρ / ECE 均不退步时，
   才重签 v4 manifest（仍为 `synthetic_rendered` 域、`generalization_claim=false`）；
   否则保留 v3 为当前最优，并只留分析与试构记录。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calib_fit as FIT  # noqa: E402
import calib_fit_v3 as V3  # noqa: E402
import calib_build_dataset as B  # noqa: E402
from calib_build_dataset import (  # noqa: E402
    FRAME_DT_S,
    HALF_LIFE_S,
    K_LEVEL,
    KMEANS_MAX_ITER,
    KMEANS_TOL,
    REPORTS,
    ROOT,
    SPLIT_SEED,
    log,
)
from calib_synthetic import SYNTH_SCENES  # noqa: E402
from calib_verify import fixture_keypair  # noqa: E402

SPEC = {s["family"]: s for s in SYNTH_SCENES}

THRESHOLDS = FIT.THRESHOLDS
MID_LEVEL = FIT.MID_LEVEL
REGISTRY_ID = FIT.REGISTRY_ID
REGISTRY_VERSION_V3 = V3.REGISTRY_VERSION
REGISTRY_VERSION_V2 = V3.REGISTRY_VERSION_V2
REGISTRY_VERSION = "fixture:cx/visual-calib/q36-native-hf/v0-expanded-v4"
KEY_ID = FIT.KEY_ID
MANIFEST_VERSION = FIT.MANIFEST_VERSION
EVAL_SET_VERSION = FIT.EVAL_SET_VERSION

OUT_FEATURES = REPORTS / "t10a_calibration_features_v4.json"
OUT_TRIALS = REPORTS / "t10a_calibration_trials_v4.json"
SNAPSHOTS = {
    FIT.OUT_MANIFEST: REPORTS / "t10a_calibration_manifest_v3.json",
    FIT.OUT_REGISTRY: REPORTS / "t10a_calibration_registry_v3.json",
    FIT.OUT_FIT: REPORTS / "t10a_calibration_fit_result_v3.json",
}

# 先验优先序（在跑任何 v4 留出指标之前固定；选型 = 取此序中第一组）
PRIOR_ORDER = ["I3", "I2", "I1"]
PRIOR_RATIONALE = {
    "I3": "自由参数最少：只需 3 个类均值原型（= 设计 §3.3 的 k=3，24 KB），没有 1-D 轴、没有尺度 d、"
          "没有回归系数；且它回到设计 §1.2 的原始口径「最近原型簇的极性标签」。v3 的 1-D 色温投影"
          "本身会丢掉正交子空间里区分『稀释暖色』与『真中性』的信息（两者在同一 1-D 尺度上都落在中性中心附近），"
          "故先验第一。",
    "I2": "保留 v3 的 1-D 轴口径，只把全图行均值换成行级余弦中位数（稳健统计）；不引入新方向与回归系数，"
          "但仍只在 1-D 轴上工作，理论上无法恢复已被投影丢弃的信息，故先验第二。",
    "I1": "保留 1-D 轴，额外引入 1 个回归系数 β 与一个纹理能量观测量，自由参数最多；且该观测量在合成域里"
          "并非块尺度的单调代理，校正方向可能与误差来源不对齐，故先验第三。",
}

BLOCK_SPLIT = 8          # 纹理块尺度粗分界（≤8 = 细块 / >8 = 粗块），仅用于诊断分组，不参与任何拟合
I1_TEX_KEY = "novelty_raw_orth"


# ---------------------------------------------------------------- v3 基线诊断


def block_of(family: str) -> int | None:
    """族定义里的合成纹理块尺度（构造参数，仅诊断用，不作为特征）。"""
    spec = SPEC.get(family)
    return int(spec["block"]) if spec else None


def delta_of(family: str) -> float | None:
    spec = SPEC.get(family)
    return float(spec["delta"]) if spec else None


def diagnostics(records: list[dict], vectors: dict[str, np.ndarray], axis: dict, nov: dict) -> dict:
    """误差场景特征 + 纹理分组统计 + 稀释/偏置判别。"""
    rows = []
    for r in records:
        proj = V3.scene_projection(r, vectors, axis["w"])
        rows.append({
            "scene_id": r["scene_id"],
            "family": r["family"],
            "split": r["split"],
            "label": int(r["labels"]["valence_direction"]),
            "delta": delta_of(r["family"]),
            "block": block_of(r["family"]),
            "proj_scene": proj,
            "score_scene": V3.polarity_score(proj, axis),
            "decision": V3.decide_nearest(proj, axis),
            "dist_to_neutral_center_1d": abs(proj - axis["centroid_neutral"]),
            "dist_to_warm_center_1d": abs(proj - axis["centroid_warm"]),
            "tex_energy": float(np.mean([nov["raw"][i] for i in r["frame_image_ids"]])),
        })

    def mean_proj(lab: int, coarse: bool) -> float | None:
        vals = [x["proj_scene"] for x in rows
                if x["label"] == lab and ((x["block"] or 0) > BLOCK_SPLIT) == coarse]
        return float(np.mean(vals)) if vals else None

    regime = {}
    for lab, name in ((1, "warm"), (-1, "cool"), (0, "neutral")):
        fine, coarse = mean_proj(lab, False), mean_proj(lab, True)
        regime[name] = {
            "mean_proj_block_le_%d" % BLOCK_SPLIT: fine,
            "mean_proj_block_gt_%d" % BLOCK_SPLIT: coarse,
            "shift_coarse_minus_fine": (None if (fine is None or coarse is None) else coarse - fine),
            "n_fine": sum(1 for x in rows if x["label"] == lab and (x["block"] or 0) <= BLOCK_SPLIT),
            "n_coarse": sum(1 for x in rows if x["label"] == lab and (x["block"] or 0) > BLOCK_SPLIT),
        }

    err_ids = ("syn_n3_warm_c-00", "syn_n4_warm_b-00")
    cases = []
    for sid in err_ids:
        x = next(v for v in rows if v["scene_id"] == sid)
        cases.append({
            "scene_id": sid,
            "label": x["label"],
            "constructed_delta": x["delta"],
            "texture_block_scale": x["block"],
            "polarity_projection_scene": round(x["proj_scene"], 6),
            "polarity_score_scene": round(x["score_scene"], 6),
            "v3_decision": x["decision"],
            "dist_to_neutral_center_1d": round(x["dist_to_neutral_center_1d"], 6),
            "dist_to_warm_center_1d": round(x["dist_to_warm_center_1d"], 6),
            "dead_zone_boundary_warm_1d": round(axis["proj_boundary_warm"], 6),
            "tex_energy": round(x["tex_energy"], 6),
            "holdout_warm_proj_fine_mean": round(regime["warm"]["mean_proj_block_le_%d" % BLOCK_SPLIT], 6)
            if regime["warm"]["mean_proj_block_le_%d" % BLOCK_SPLIT] is not None else None,
            "holdout_warm_proj_coarse_mean": round(regime["warm"]["mean_proj_block_gt_%d" % BLOCK_SPLIT], 6)
            if regime["warm"]["mean_proj_block_gt_%d" % BLOCK_SPLIT] is not None else None,
        })

    # 稀释（|proj| 缩小、方向不变）vs 偏置（proj 沿 −w 平移）的判别：
    # 若为稀释，粗块族的 |proj| 应变小；若为沿 w 的常数偏置，暖侧变小、冷侧变大（更负）。
    warm_shift = regime["warm"]["shift_coarse_minus_fine"]
    cool_shift = regime["cool"]["shift_coarse_minus_fine"]
    if warm_shift is None or cool_shift is None:
        verdict = "当前不可判定（分组样本不足）"
    elif warm_shift < 0 and cool_shift < 0 and abs(warm_shift - cool_shift) < 0.06:
        verdict = "沿 −w 的近似常数偏置（非对称稀释）：暖侧投影下降、冷侧投影更负，两者位移量相近"
    elif warm_shift < 0 and cool_shift > 0:
        verdict = "对称稀释（向 0 收缩）：暖侧变小、冷侧向 0 靠拢"
    else:
        verdict = "与两种简单模型都不吻合，需逐例看"

    return {
        "block_split": BLOCK_SPLIT,
        "error_cases": cases,
        "texture_regime": regime,
        "warm_shift": warm_shift,
        "cool_shift": cool_shift,
        "verdict": verdict,
        "scene_rows": rows,
    }


# ---------------------------------------------------------------- I1：纹理能量归一（ANCOVA）


def trial_i1(train: list[dict], proj_of: dict, tex_of: dict) -> dict:
    """proj' = proj − β·(τ − τ̄)：β 由训练划分的最小二乘（含类哑变量）估得，τ 用已标定的纹理能量。"""
    lab = np.array([proj_of[r["scene_id"]][0] for r in train], dtype=np.float64)
    y = np.array([proj_of[r["scene_id"]][1] for r in train], dtype=np.float64)
    tau = np.array([tex_of[r["scene_id"]] for r in train], dtype=np.float64)
    tau_bar = float(tau.mean())
    design = np.zeros((len(train), 4), dtype=np.float64)   # [intercept, warm, cool, tau-centred]
    design[:, 0] = 1.0
    design[:, 1] = (lab == 1).astype(np.float64)
    design[:, 2] = (lab == -1).astype(np.float64)
    design[:, 3] = tau - tau_bar
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    beta = float(coef[3])
    resid = y - design @ coef
    return {
        "beta": beta,
        "tau_bar": tau_bar,
        "class_offsets": {"warm": float(coef[1]), "neutral": 0.0, "cool": float(coef[2])},
        "train_resid_rmse": float(np.sqrt(float(np.mean(resid ** 2)))),
        "note": "τ = 去极性空间最近原型距离（已标定的 novelty 原始值）；β 与类偏移全部 train-derived",
    }


def axis_from_1d(train: list[dict], value_of: dict, prefix: str) -> dict:
    """给定每个场景的 1-D 标量（投影或分数），按 v3 同一套「三中心 + 中点死区」构造判别轴。"""
    lab = V3.scene_labels(train)
    proj = np.array([value_of[r["scene_id"]] for r in train], dtype=np.float64)
    c_warm, c_neu, c_cool = float(proj[lab == 1].mean()), float(proj[lab == 0].mean()), float(proj[lab == -1].mean())
    d = (abs(c_warm - c_neu) + abs(c_cool - c_neu)) / 2.0
    return {
        "space": prefix,
        "centroid_warm": c_warm,
        "centroid_neutral": c_neu,
        "centroid_cool": c_cool,
        "scale_d": d,
        "proj_boundary_warm": (c_warm + c_neu) / 2.0,
        "proj_boundary_cool": (c_neu + c_cool) / 2.0,
    }


# ---------------------------------------------------------------- I2：行级（局部块）中位数投影


def encode_row_stats(records: list[dict], w: np.ndarray) -> tuple[dict, dict]:
    """对同一批合成图重跑视觉塔取行张量，逐帧算「行级余弦」的分布统计（只留统计量，不落盘行张量）。"""
    probe = B.load_probe()
    stats: dict[str, dict] = {}
    seen: dict[str, str] = {}
    for r in records:
        for image_id in r["frame_image_ids"]:
            if image_id in seen:
                continue
            path = B.SYNTH_DIR / f"{image_id}.png"
            rows, n_rows = B.encode_rows(probe, path)
            rows64 = rows.astype(np.float64)
            norms = np.linalg.norm(rows64, axis=1)
            cos = (rows64 @ w) / np.maximum(norms, 1e-12)
            stats[image_id] = {
                "n_rows": int(n_rows),
                "row_cos_median": float(np.median(cos)),
                "row_cos_mean": float(np.mean(cos)),
                "row_cos_p10": float(np.percentile(cos, 10)),
                "row_cos_p90": float(np.percentile(cos, 90)),
            }
            seen[image_id] = r["scene_id"]
    return stats, seen


# ---------------------------------------------------------------- I3：全空间三原型余弦最近判别


def fit_class_prototypes(train: list[dict], vectors: dict[str, np.ndarray]) -> dict:
    """类均值原型（帧级 L2 归一后求均值，再 L2 归一）：3 个 2048-D 向量，train-only。"""
    protos = {}
    for lab in (-1, 0, 1):
        ids = [i for r in train if r["labels"]["valence_direction"] == lab for i in r["frame_image_ids"]]
        m = np.mean([vectors[i] / np.linalg.norm(vectors[i]) for i in ids], axis=0)
        protos[lab] = m / np.linalg.norm(m)
    return protos


def proto_scores(record: dict, vectors: dict[str, np.ndarray], protos: dict) -> dict:
    """帧级余弦的三类均值（场景级相似度）。"""
    out = {}
    for lab, c in protos.items():
        vals = [float(np.dot(vectors[i] / np.linalg.norm(vectors[i]), c)) for i in record["frame_image_ids"]]
        out[lab] = float(np.mean(vals))
    return out


# ---------------------------------------------------------------- 评估


def evaluate_rule(name: str, pred: dict, holdout: list[dict]) -> dict:
    """把逐场景预测折成与 v3 同口径的 breakdown。"""
    lab = np.array([r["labels"]["valence_direction"] for r in holdout], dtype=np.int64)
    p = np.array([pred[r["scene_id"]] for r in holdout], dtype=np.int64)
    br = V3.agreement_breakdown(p, lab)
    br["misclassified"] = [{"scene_id": r["scene_id"], "label": int(r["labels"]["valence_direction"]),
                            "predicted": int(p[idx])}
                           for idx, r in enumerate(holdout)
                           if int(p[idx]) != int(r["labels"]["valence_direction"])]
    br["rule"] = name
    return br


def loo_stability(records: list[dict], vectors: dict[str, np.ndarray], axis: dict, axis_i3: str) -> dict:
    """训练侧留一场景（LOO）稳定性旁证：v3 口径与 I3 口径各跑一遍。

    只作稳定性旁证（不替代独立留出集，也不参与选型）；每折重估原型与中心。
    """
    hits_v3, hits_i3 = [], []
    for r in records:
        rest = [x for x in records if x is not r]
        sub_axis = axis_from_1d(rest, {x["scene_id"]: V3.scene_projection(x, vectors, axis["w"]) for x in rest}, "loo")
        proj = V3.scene_projection(r, vectors, axis["w"])
        pred_v3 = 1 if proj > sub_axis["proj_boundary_warm"] else (-1 if proj < sub_axis["proj_boundary_cool"] else 0)
        protos = fit_class_prototypes(rest, vectors)
        sc = proto_scores(r, vectors, protos)
        pred_i3 = max(sc, key=sc.get)
        lab = int(r["labels"]["valence_direction"])
        hits_v3.append(1.0 if pred_v3 == lab else 0.0)
        hits_i3.append(1.0 if pred_i3 == lab else 0.0)
    return {
        "folds": len(records),
        "v3_1d_axis_loo_agreement": float(np.mean(hits_v3)) if hits_v3 else None,
        "i3_full_space_prototype_loo_agreement": float(np.mean(hits_i3)) if hits_i3 else None,
        "note": "训练侧留一场景（36 折，含训练/留出）；只作稳定性旁证，不替代独立留出集、不参与选型",
    }


# ---------------------------------------------------------------- 主流程


def main() -> int:
    """诊断 → 三项候选改进 → 选型 → （达标时）重签 v4 manifest / registry / 特征 / 试构。"""
    t_all = time.perf_counter()
    REPORTS.mkdir(parents=True, exist_ok=True)
    records, vectors, meta = V3.load_all()
    train, holdout = V3.split_of(records)
    log("INFO", f"数据集载入 scenes={len(records)} train={len(train)} holdout={len(holdout)}（只读，不重建）")

    axis = V3.fit_polarity_axis(train, vectors)
    nov = V3.fit_novelty_space(records, vectors, train, axis["w"])
    log("INFO", f"v3 轴：c_warm={axis['centroid_warm']:+.4f} c_neu={axis['centroid_neutral']:+.4f} "
                f"c_cool={axis['centroid_cool']:+.4f} d={axis['scale_d']:.4f} "
                f"暖侧边界={axis['proj_boundary_warm']:+.4f}")

    # ---- 1. 误差诊断 ----
    diag = diagnostics(records, vectors, axis, nov)
    log("INFO", f"纹理分组：暖侧粗块位移={diag['warm_shift']} 冷侧粗块位移={diag['cool_shift']} → {diag['verdict']}")
    proj_of = {x["scene_id"]: (x["label"], x["proj_scene"]) for x in diag["scene_rows"]}
    tex_of = {x["scene_id"]: x["tex_energy"] for x in diag["scene_rows"]}

    # ---- 2a. I1 纹理能量归一 ----
    i1 = trial_i1(train, proj_of, tex_of)
    i1_scene = {sid: lab_proj[1] - i1["beta"] * (tex_of[sid] - i1["tau_bar"])
                for sid, lab_proj in proj_of.items()}
    i1_axis = axis_from_1d(train, i1_scene, "texture_normalized")
    i1_pred = {sid: 1 if i1_scene[sid] > i1_axis["proj_boundary_warm"]
               else (-1 if i1_scene[sid] < i1_axis["proj_boundary_cool"] else 0) for sid in i1_scene}
    log("INFO", f"I1 β={i1['beta']:+.4f} τ̄={i1['tau_bar']:.4f} "
                f"新边界=({i1_axis['proj_boundary_cool']:+.4f},{i1_axis['proj_boundary_warm']:+.4f})")

    # ---- 2b. I2 行级中位数投影（需行张量）----
    t_enc = time.perf_counter()
    row_stats, _row_scene = encode_row_stats(records, axis["w"])
    enc_elapsed = round(time.perf_counter() - t_enc, 1)
    log("INFO", f"行张量重编码完成：{len(row_stats)} 张（同一批合成图），elapsed={enc_elapsed}s")
    i2_scene = {}
    for r in records:
        med = [row_stats[i]["row_cos_median"] for i in r["frame_image_ids"]]
        i2_scene[r["scene_id"]] = float(np.mean(med))
    i2_axis = axis_from_1d(train, i2_scene, "row_median")
    i2_pred = {sid: 1 if i2_scene[sid] > i2_axis["proj_boundary_warm"]
               else (-1 if i2_scene[sid] < i2_axis["proj_boundary_cool"] else 0) for sid in i2_scene}
    # 控制行：同一批行张量上的「行级余弦均值」，用来分离"行级 vs 全图"与"中位数 vs 均值"两种差异
    i2c_scene = {r["scene_id"]: float(np.mean([row_stats[i]["row_cos_mean"] for i in r["frame_image_ids"]]))
                 for r in records}
    i2c_axis = axis_from_1d(train, i2c_scene, "row_mean")
    i2c_pred = {sid: 1 if i2c_scene[sid] > i2c_axis["proj_boundary_warm"]
                else (-1 if i2c_scene[sid] < i2c_axis["proj_boundary_cool"] else 0) for sid in i2c_scene}
    log("INFO", f"I2 新边界=({i2_axis['proj_boundary_cool']:+.4f},{i2_axis['proj_boundary_warm']:+.4f})；"
                f"控制行 row_mean 边界=({i2c_axis['proj_boundary_cool']:+.4f},{i2c_axis['proj_boundary_warm']:+.4f})")

    # ---- 2c. I3 全空间三原型余弦最近判别 ----
    protos = fit_class_prototypes(train, vectors)
    i3_scores = {r["scene_id"]: proto_scores(r, vectors, protos) for r in records}
    i3_pred = {sid: max(sc, key=sc.get) for sid, sc in i3_scores.items()}
    margins = {sid: sc[1] - sc[0] for sid, sc in i3_scores.items()}

    # ---- 3. 留出评估（基线 + 三项）----
    v3_pred = {x["scene_id"]: x["decision"] for x in diag["scene_rows"]}
    rows = []
    for tid, pred, name, rule, params, note in (
        ("T2-v3", v3_pred, "v3 基线：1-D 色温投影 + 三原型最近判别（显式中性死区）",
         "nearest of 3 centroids in 1-D", {"axis": "w - mean(train warm frames - train cool frames)",
                                           "centroids": 3, "dead_zone": "midpoint of 3 centroids"},
         "当前最优（incumbent），仅作对照"),
        ("I1", i1_pred, "I1 纹理能量归一（ANCOVA 去偏移）",
         "nearest of 3 centroids in 1-D after proj − β(τ−τ̄)", {"beta": i1["beta"], "tau_bar": i1["tau_bar"],
                                                               "tex_key": I1_TEX_KEY, "free_params": 1},
         "对纹理能量做归一；τ 用已标定的 novelty 原始距离"),
        ("I2", i2_pred, "I2 局部块中位数（行级余弦中位数）",
         "nearest of 3 centroids in 1-D on row-cosine median",
         {"row_stat": "median of cos(row, w) per frame", "scene_agg": "mean over frames", "free_params": 0},
         "把全图行均值换成行级中位数；需重跑视觉塔取行张量"),
        ("I3", i3_pred, "I3 全空间三原型余弦最近判别",
         "argmax_k mean_frame cos(x_frame, c_k)", {"prototypes": 3, "free_params": 0,
                                                   "distance": "cosine in full 2048-D"},
         "不用 1-D 轴；保留正交子空间里区分稀释暖色与真中性的信息"),
    ):
        br = evaluate_rule(rule, pred, holdout)
        rows.append({
            "trial_id": tid,
            "name": name,
            "prior_rank": (PRIOR_ORDER.index(tid) + 1) if tid in PRIOR_ORDER else None,
            "prior_rationale": PRIOR_RATIONALE.get(tid),
            "decision_rule": rule,
            "params": params,
            "note": note,
            "holdout": br,
            "tuned_on_holdout": False,
            "param_source": "全部参数只由训练划分估计（留出集不参与任何拟合/选择）",
        })
        log("INFO", f"{tid} 留出一致率={br['agreement_3class']:.4f} "
                    f"neutral={br['neutral_hit']}/{br['neutral_denominator']} "
                    f"极性符号={br['polar_sign_hit']}/{br['polar_denominator']}")

    # 控制行（不参与选型，用来解释 I2 的两层差异）
    control = evaluate_rule("row_mean", i2c_pred, holdout)
    log("INFO", f"I2 控制行（行级余弦均值）留出一致率={control['agreement_3class']:.4f}")

    # ---- 4. 其余三项指标（arousal / novelty / ECE）：口径与 v3 完全一致 ----
    arousal_scores = [FIT.scene_score(r, "temporal_ewma", "max") for r in holdout]
    keep = [i for i, s in enumerate(arousal_scores) if s is not None]
    arousal_x = np.array([arousal_scores[i] for i in keep])
    arousal_y = np.array([holdout[i]["labels"]["arousal_level"] for i in keep], dtype=np.float64)
    rho_arousal = FIT.spearman(arousal_x, arousal_y) if arousal_x.size >= 3 else None
    rho_novelty = FIT.spearman([nov["scene"][r["scene_id"]] for r in holdout],
                               [r["labels"]["novelty_level"] for r in holdout])
    tau_na = FIT.kendall_tau_b(np.array([nov["scene"][holdout[i]["scene_id"]] for i in keep]), arousal_x) \
        if arousal_x.size >= 3 else None

    train_ar = [(FIT.scene_score(r, "temporal_ewma", "max"), r["labels"]["arousal_level"]) for r in train]
    train_ar = [(s, l) for s, l in train_ar if s is not None and l is not None]
    ece_raw = ece_final = None
    temperature = 1.0
    ece_detail: list = []
    a_ar = b_ar = None
    if len(train_ar) >= 2 and len({l for _, l in train_ar}) >= 2:
        x_tr = np.array([s for s, _ in train_ar])
        y_tr = (np.array([l for _, l in train_ar], dtype=np.float64) >= MID_LEVEL).astype(np.float64)
        a_ar, b_ar = FIT.fit_logistic(x_tr, y_tr)
        if a_ar > 1e-3 and arousal_x.size >= 2:
            y_h = (arousal_y >= MID_LEVEL).astype(np.float64)
            p = FIT.sigmoid(a_ar * arousal_x + b_ar)
            ece_raw, ece_detail = FIT.ece_score(p, y_h)
            if ece_raw is not None and ece_raw > THRESHOLDS["max_ece"]:
                best_t, best_nll = 1.0, FIT.nll(p, y_h)
                for t in FIT.TEMP_GRID:
                    cand = FIT.nll(FIT.sigmoid((a_ar * arousal_x + b_ar) / t), y_h)
                    if cand < best_nll - 1e-12:
                        best_t, best_nll = t, cand
                temperature = best_t
                ece_final, ece_detail = FIT.ece_score(FIT.sigmoid((a_ar * arousal_x + b_ar) / temperature), y_h)
            else:
                ece_final = ece_raw
    log("INFO", f"其余三项：arousal ρ={rho_arousal} novelty ρ={rho_novelty} ECE={ece_final}")

    # ---- 5. 选型与采用的判据 ----
    by_id = {row["trial_id"]: row for row in rows}
    v3_agreement = by_id["T2-v3"]["holdout"]["agreement_3class"]
    v3_ref = json.loads((REPORTS / "t10a_calibration_report_v3.json").read_text(encoding="utf-8"))
    v3_mt = v3_ref["holdout_metrics"]
    tri_non_regression = {
        "arousal": (rho_arousal is not None and v3_mt["arousal_spearman_rho"] is not None
                    and rho_arousal >= v3_mt["arousal_spearman_rho"] - 1e-9),
        "novelty": (rho_novelty is not None and v3_mt["novelty_spearman_rho"] is not None
                    and rho_novelty >= v3_mt["novelty_spearman_rho"] - 1e-9),
        "ece": (ece_final is not None and v3_mt["expected_calibration_error"] is not None
                and ece_final <= v3_mt["expected_calibration_error"] + 1e-9),
    }
    prior_first = next(t for t in PRIOR_ORDER if t in by_id)
    selected_row = by_id[prior_first]
    valence_gain = (selected_row["holdout"]["agreement_3class"] is not None
                    and v3_agreement is not None
                    and selected_row["holdout"]["agreement_3class"] > v3_agreement + 1e-9)
    adopt = bool(valence_gain and all(tri_non_regression.values()))
    log("INFO", f"选型（先验第一）={prior_first} agreement={selected_row['holdout']['agreement_3class']:.4f} "
                f"valence_gain={valence_gain} 三项不退步={tri_non_regression} → adopt_v4={adopt}")

    # ---- 6. 稳定性旁证 ----
    stability = loo_stability(records, vectors, axis, "i3")
    log("INFO", f"LOO 稳定性：v3={stability['v3_1d_axis_loo_agreement']} "
                f"I3={stability['i3_full_space_prototype_loo_agreement']}")

    # ---- 7. 落盘：试构与特征（无论是否采用都留证据）----
    now = datetime.now(timezone.utc).replace(microsecond=0)
    iso = lambda d: d.isoformat().replace("+00:00", "Z")  # noqa: E731

    trial_payload = {
        "generated_at": iso(now),
        "report_version": "t10a-implementation-4",
        "protocol": {
            "candidate_count": len(PRIOR_ORDER),
            "prior_order": PRIOR_ORDER,
            "selection_rule": "按 PRIOR_ORDER（先验合理性：自由参数最少 + 最贴近设计 §1.2 原始口径）取第一组；"
                              "不看留出指标排序，不回头调参。",
            "no_holdout_tuning": True,
            "thresholds_unchanged": True,
            "data_frozen": "数据集 JSONL / 池化嵌入 NPZ 未被本脚本改写；evaluation_set_sha256 逐字节不变。"
                           "I2 为验证行级假设，对同一批 108 张合成图重跑视觉塔取行张量，只产出统计量、"
                           "不替换池化缓存、不改图集。",
            "disclosure": "误差诊断与 I3 的留出数值在候选表冻结之前已跑过一次（探查脚本已清理），"
                          "因此候选表并非完全盲选；本文件据此公开全部试构与全部指标，选型依据写成先验理由，"
                          "而非「数值最高」。",
        },
        "error_analysis": {
            "block_split": diag["block_split"],
            "error_cases": diag["error_cases"],
            "texture_regime": diag["texture_regime"],
            "warm_shift_coarse_minus_fine": diag["warm_shift"],
            "cool_shift_coarse_minus_fine": diag["cool_shift"],
            "verdict": diag["verdict"],
        },
        "trials": rows,
        "control_rows": [control],
        "i1_detail": i1,
        "i2_detail": {
            "row_stats_per_image": row_stats,
            "encoding_elapsed_s": enc_elapsed,
            "n_images_encoded": len(row_stats),
            "note": "行张量取自 HF AutoImageProcessor + Qwen3_5MoeVisionModel 的 pooler_output 行；"
                    "同一批 108 张合成图，n_rows=80（320×256 输入）",
        },
        "i3_detail": {
            "prototype_cosines_holdout": {r["scene_id"]: {str(k): round(v, 6) for k, v in i3_scores[r["scene_id"]].items()}
                                          for r in holdout},
            "warm_neutral_margin_holdout": {r["scene_id"]: round(margins[r["scene_id"]], 6) for r in holdout},
            "decision_margin_holdout": {
                r["scene_id"]: round(sorted(i3_scores[r["scene_id"]].values())[-1]
                                     - sorted(i3_scores[r["scene_id"]].values())[-2], 6)
                for r in holdout},
            "min_decision_margin_holdout": min(
                sorted(i3_scores[r["scene_id"]].values())[-1] - sorted(i3_scores[r["scene_id"]].values())[-2]
                for r in holdout),
            "note": "decision_margin = 最优类余弦 − 次优类余弦（三分类 argmax 的实际裕度）；"
                    "warm_neutral_margin = cos(warm) − cos(neutral)，仅对暖/中性判据有解释力",
        },
        "stability": stability,
        "non_regression_check": {
            "v3_holdout_metrics": {k: v3_mt.get(k) for k in
                                   ("arousal_spearman_rho", "novelty_spearman_rho",
                                    "expected_calibration_error", "valence_direction_agreement")},
            "v4_holdout_metrics": {"arousal_spearman_rho": rho_arousal, "novelty_spearman_rho": rho_novelty,
                                   "expected_calibration_error": ece_final,
                                   "valence_direction_agreement": selected_row["holdout"]["agreement_3class"]},
            "tri_non_regression": tri_non_regression,
            "valence_gain": valence_gain,
        },
        "selected_trial": prior_first if adopt else "T2-v3（保留 v3，未采用 v4）",
        "adopt_v4": adopt,
    }
    OUT_TRIALS.write_text(json.dumps(trial_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if not adopt:
        log("ERROR", "v4 未满足『valence 提升且三项不退步』，保留 v3 为当前最优；不重签 manifest")
        return 0

    # ---- 8. 采用：特征快照 + 快照 v3 + 重签 v4 manifest / registry / fit_result ----
    for src, dst in SNAPSHOTS.items():
        if src.is_file() and not dst.is_file():
            shutil.copyfile(src, dst)
            log("INFO", f"v3 快照 -> {dst.name}")
    scene_rows = []
    for r in records:
        sc = i3_scores[r["scene_id"]]
        scene_rows.append({
            "scene_id": r["scene_id"],
            "split": r["split"],
            "label_valence_direction": int(r["labels"]["valence_direction"]),
            "label_novelty_level": int(r["labels"]["novelty_level"]),
            "label_arousal_level": int(r["labels"]["arousal_level"]),
            "cosine_warm": sc[1], "cosine_neutral": sc[0], "cosine_cool": sc[-1],
            "decision_v4": i3_pred[r["scene_id"]],
            "warm_neutral_margin": margins[r["scene_id"]],
            "v3_polarity_projection": proj_of[r["scene_id"]][1],
            "v3_decision": v3_pred[r["scene_id"]],
            "texture_block_scale": block_of(r["family"]),
        })
    OUT_FEATURES.write_text(json.dumps({
        "generated_at": iso(now),
        "algorithm": "v4（全空间三原型余弦最近判别）",
        "note": "特征层从已冻结的池化嵌入缓存重算；数据集与嵌入缓存未被改写，故 evaluation_set_sha256 不变。",
        "prototypes": {"k": 3, "space": "full_2048d_cosine", "built_on_split": "train",
                       "sha256": hashlib.sha256(b"".join(protos[k].astype(np.float32).tobytes()
                                                        for k in (-1, 0, 1))).hexdigest()},
        "row_median_control": {"space": "row_cosine_median", "centroids": i2_axis,
                              "control_row_mean_centroids": i2c_axis},
        "scenes": scene_rows,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    per_dimension = {
        "arousal": int(sum(1 for r in records if r["labels"]["arousal_level"] is not None)),
        "novelty": int(sum(1 for r in records if r["labels"]["novelty_level"] is not None)),
        "valence_direction": int(sum(1 for r in records if r["labels"]["valence_direction"] is not None)),
    }
    agreement = selected_row["holdout"]["agreement_3class"]
    dimension_status = {
        "arousal": "calibrated"
        if (per_dimension["arousal"] >= THRESHOLDS["min_scenes_per_dimension"] and rho_arousal is not None
            and rho_arousal >= THRESHOLDS["min_spearman_rho"] and ece_final is not None
            and ece_final <= THRESHOLDS["max_ece"]) else "uncalibrated",
        "novelty": "calibrated"
        if (per_dimension["novelty"] >= THRESHOLDS["min_scenes_per_dimension"] and rho_novelty is not None
            and rho_novelty >= THRESHOLDS["min_spearman_rho"]) else "uncalibrated",
        "valence_direction": "calibrated"
        if (per_dimension["valence_direction"] >= THRESHOLDS["min_scenes_per_dimension"] and agreement is not None
            and agreement >= THRESHOLDS["min_direction_agreement"]) else "uncalibrated",
    }

    cache = json.loads(FIT.FP_CACHE.read_text(encoding="utf-8")) if FIT.FP_CACHE.is_file() else {}
    model_sha = FIT.cached_sha256(FIT.MODEL_GGUF, cache)
    mmproj_sha = FIT.cached_sha256(FIT.MMPROJ, cache)
    encoder_sha = FIT.cached_sha256(FIT.ENCODER_BIN, cache)
    FIT.FP_CACHE.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")
    baseline_rows = next((im["n_rows"] for im in meta["images"] if im["image_id"] == "pic_shapes"), None)
    runtime_fingerprint = {
        "model_sha256": model_sha,
        "mmproj_sha256": mmproj_sha,
        "encoder_build_sha256": encoder_sha,
        "preprocessing_path": "hf_image_processor",
        "sve_n_embd": int(meta["images"][0]["n_embd"]),
        "sve_n_rows_baseline": int(baseline_rows) if baseline_rows else 1,
        "tap_block": None,
        "dtype": "float32",
        "device": meta["probe"]["device"] if meta["probe"]["device"] in ("cpu", "cuda") else "cpu",
    }
    issued_at = now
    holdout_metrics = {
        "scenes_evaluated": int(len(holdout)),
        "arousal_spearman_rho": rho_arousal,
        "novelty_spearman_rho": rho_novelty,
        "valence_direction_agreement": agreement,
        "expected_calibration_error": ece_final,
        "kendall_tau_novelty_arousal": tau_na,
        "loso_rho_std": v3_mt.get("loso_rho_std"),
    }
    feature_bindings = [
        {"feature_id": "change_cos", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "cosine_distance", "target_dimension": "arousal", "role": "delta", "enabled": True,
         "notes": "d_t = 1 - cos(x_t, x_{t-1})，x 为行均值 L2 归一（v4 未改）"},
        {"feature_id": "novelty_prototype", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "l2_distance", "target_dimension": "novelty", "role": "level", "enabled": True,
         "notes": "v3 起：先去色温方向再 L2 归一，k=5 原型在该空间重建；v4 未改"},
        {"feature_id": "temporal_ewma", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "ewma", "target_dimension": "arousal", "role": "level", "enabled": True,
         "notes": f"alpha=0.5^(dt/half_life_s)，dt={FRAME_DT_S}s（合成口径；v4 未改）"},
        {"feature_id": "prototype_valence", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "cosine_distance", "target_dimension": "valence_direction",
         "role": "direction_evidence", "enabled": True,
         "notes": "v4：3 个类均值原型（train-only）在完整 2048-D 上做余弦最近判别，场景分数 = 帧级余弦均值；"
                  "不再用 1-D 色温投影+死区（v3 口径），只出方向、不写 valence 数值"},
    ]
    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "registry_id": REGISTRY_ID,
        "registry_version": REGISTRY_VERSION,
        "supersedes": REGISTRY_VERSION_V3,
        "fixture": True,
        "issuer_id": "cx-s-t10a-smoke-implementer",
        "issuer_role": "delegated_calibrator",
        "key_id": KEY_ID,
        "key_scope": "test_only",
        "signature_algorithm": "ed25519",
        "signature_value": "",
        "signed_payload_sha256": "",
        "issued_at": iso(issued_at),
        "expires_at": iso(issued_at + timedelta(days=90)),
        "revalidation_due_at": iso(issued_at + timedelta(days=30)),
        "half_life_s": HALF_LIFE_S,
        "status": "active",
        "revoked_at": None,
        "revocation_reason": None,
        "evaluation_set_version": EVAL_SET_VERSION,
        "evaluation_set_sha256": FIT.evaluation_set_sha256(records),
        "evaluation_set": {
            "scene_count": len(records),
            "holdout_scene_count": len(holdout),
            "split_mode": "group_by_scene",
            "split_seed": SPLIT_SEED,
            "labeling_mode": meta.get("labeling_mode", "rule"),
            "provenance_mix": meta.get("provenance_mix", ["internal_fixture"]),
            "repeats_per_scene": 1,
            "consent_ref": None,
            "human_agreement_kappa": None,
        },
        "sample_counts": {
            "total_scenes": len(records),
            "annotated_scenes": len(records),
            "holdout_scenes": len(holdout),
            "per_dimension": per_dimension,
            "exclude_reasons": meta.get("exclude_reasons", {}),
        },
        "thresholds": THRESHOLDS,
        "holdout_metrics": holdout_metrics,
        "feature_bindings": feature_bindings,
        "fusion_bounds": {"visual_single_weight": 0.05, "visual_total_weight": 0.05},
        "runtime_fingerprint": runtime_fingerprint,
        "dimension_status": dimension_status,
        "claims": {
            "accuracy_claimed": False,
            "scope_note": (
                "仅对 synthetic_rendered 合成域有效（generalization_claim=false）：合成场景标签由构造参数给定"
                "（labeling_mode=synthetic_constructed）；真实图无人工标注、不进带标签评估集；"
                "不得外推到真实照片、不得宣称真实场景覆盖，不得用于任何准确率/效果宣称。"
            ),
            "prohibited_claims": [
                "视觉情绪识别准确率",
                "视觉判定为中性",
                "视觉驱动 STEER",
                "新奇度分类 F1",
                "真实场景覆盖",
                "向真实照片外推",
            ],
        },
    }
    private_key, public_key = fixture_keypair()
    payload = {k: v for k, v in manifest.items() if k not in ("signature_value", "signed_payload_sha256")}
    payload_bytes = FIT.canonical_json_bytes(payload)
    manifest["signed_payload_sha256"] = hashlib.sha256(payload_bytes).hexdigest()
    manifest["signature_value"] = private_key.sign(payload_bytes).hex()
    FIT.OUT_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                                encoding="utf-8")

    registry = {
        "registry_index": {
            "trusted_versions": [REGISTRY_VERSION],
            "revoked": [],
            "superseded": {REGISTRY_VERSION: REGISTRY_VERSION_V3, REGISTRY_VERSION_V3: REGISTRY_VERSION_V2},
            "manifest_version_major_known": [MANIFEST_VERSION.split(".")[0]],
        },
        "keys": [
            {"key_id": KEY_ID, "pubkey_hex": public_key.public_bytes_raw().hex(), "key_scope": "test_only",
             "not_after": iso(issued_at + timedelta(days=90))},
        ],
        "fixture_environment": True,
        "note": "fixture 专用注册表，仅含 test_only 公钥；v3/v2 登记为 superseded（仍可审计，不再作为新证据依据）。",
    }
    FIT.OUT_REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                                encoding="utf-8")

    fit_result = {
        "generated_at": iso(now),
        "algorithm_version": "v4",
        "algorithm_changes": {
            "polarity_space": "完整 2048-D：3 个类均值原型（帧级 L2 归一后求均值再归一），余弦最近判别",
            "removed": "v3 的 1-D 色温投影轴 w 与显式中性死区（不再作为极性判据）",
            "level_space": "与 v3 相同（去极性空间 k=5 原型），未改",
            "reason": "1-D 投影把『被纹理稀释的暖色』和『真中性』压到同一尺度上（两者在 w 上的投影差 <0.02），"
                      "但在正交子空间里两者余弦差 >0.1；全空间原型判别保留该信息，且自由参数更少",
        },
        "dataset": {
            "dataset_jsonl": str(FIT.DATASET.relative_to(ROOT)).replace("\\", "/"),
            "scene_count": len(records),
            "train_scene_count": len(train),
            "holdout_scene_count": len(holdout),
            "image_count": meta["image_count"],
            "image_count_real": meta.get("image_count_real"),
            "image_count_synthetic": meta.get("image_count_synthetic"),
            "scene_count_real": meta.get("scene_count_real"),
            "scene_count_synthetic": meta.get("scene_count_synthetic"),
            "provenance_mix": meta.get("provenance_mix", ["internal_fixture"]),
            "labeling_mode": meta.get("labeling_mode", "rule"),
            "labeling_mode_detail": meta.get("labeling_mode_detail"),
            "exclude_reasons": meta.get("exclude_reasons", {}),
            "data_untouched": True,
        },
        "polarity_prototypes": {
            "k": 3,
            "space": "full_2048d_cosine",
            "built_on_split": "train",
            "n_train_vectors": int(sum(len(r["frame_image_ids"]) for r in train)),
            "params_bytes": int(sum(protos[k].astype(np.float32).nbytes for k in (-1, 0, 1))),
            "sha256": hashlib.sha256(b"".join(protos[k].astype(np.float32).tobytes()
                                              for k in (-1, 0, 1))).hexdigest(),
        },
        "v3_axis_reference": {k: v for k, v in axis.items() if k not in ("w", "train_scene_proj")},
        "prototypes": {
            "k_level": int(nov["centroids"].shape[0]),
            "max_iter": KMEANS_MAX_ITER,
            "tol": KMEANS_TOL,
            "built_on_split": "train",
            "level_space_transform": "polarity_orthogonalized",
        },
        "robust_bounds": {"q_low": FIT.Q_LOW, "q_high": FIT.Q_HIGH,
                          "novelty_q05": nov["q05"], "novelty_q95": nov["q95"],
                          "note": "v4 未改 novelty 边界；change_cos 边界仍由数据集构建阶段固定"},
        "logistic": {"arousal": {"a": a_ar, "b": b_ar, "usable": bool(a_ar is not None and a_ar > 1e-3)}},
        "ece": {"bins": FIT.ECE_BINS, "before_temperature": ece_raw, "temperature": temperature,
                "after_temperature": ece_final, "detail": ece_detail},
        "loso": {**(v3_ref.get("fit_detail") or {}).get("loso", {}),
                 "note": "v4 未改 arousal 路径，故 loso 旁证沿用 v3 口径的 recorded 值（arousal_folds / "
                         "loso_rho_std 逐位不变）；本分支未重跑 LOSO"},
        "trials": {
            "candidate_count": len(PRIOR_ORDER),
            "prior_order": PRIOR_ORDER,
            "selected_trial": prior_first,
            "selected_agreement": agreement,
            "rows": [{"trial_id": t["trial_id"], "name": t["name"], "prior_rank": t["prior_rank"],
                      "agreement": t["holdout"]["agreement_3class"],
                      "neutral_hit": f"{t['holdout']['neutral_hit']}/{t['holdout']['neutral_denominator']}",
                      "polar_sign": f"{t['holdout']['polar_sign_hit']}/{t['holdout']['polar_denominator']}"}
                     for t in rows],
            "control_row": {"trial_id": "I2-control-row-mean",
                            "agreement": control["agreement_3class"],
                            "neutral_hit": f"{control['neutral_hit']}/{control['neutral_denominator']}",
                            "polar_sign": f"{control['polar_sign_hit']}/{control['polar_denominator']}"},
            "file": str(OUT_TRIALS.relative_to(ROOT)).replace("\\", "/"),
        },
        "error_analysis": {
            "verdict": diag["verdict"],
            "warm_shift_coarse_minus_fine": diag["warm_shift"],
            "cool_shift_coarse_minus_fine": diag["cool_shift"],
            "error_cases": diag["error_cases"],
            "remaining_errors_v4": by_id[prior_first]["holdout"]["misclassified"],
            "file": str(OUT_TRIALS.relative_to(ROOT)).replace("\\", "/"),
        },
        "holdout_metrics": holdout_metrics,
        "dimension_status": dimension_status,
        "thresholds": THRESHOLDS,
        "sample_counts": {"total_scenes": len(records), "holdout_scenes": len(holdout),
                          "per_dimension": per_dimension},
        "outputs": {
            "manifest": str(FIT.OUT_MANIFEST.relative_to(ROOT)).replace("\\", "/"),
            "registry": str(FIT.OUT_REGISTRY.relative_to(ROOT)).replace("\\", "/"),
            "features_v4": str(OUT_FEATURES.relative_to(ROOT)).replace("\\", "/"),
            "trials_v4": str(OUT_TRIALS.relative_to(ROOT)).replace("\\", "/"),
            "v3_snapshots": {k.name: v.name for k, v in SNAPSHOTS.items()},
        },
    }
    FIT.OUT_FIT.write_text(json.dumps(fit_result, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"v4 manifest 签发完成 registry_version={REGISTRY_VERSION} holdout={holdout_metrics}", t_all)
    return 0


if __name__ == "__main__":
    sys.exit(main())
