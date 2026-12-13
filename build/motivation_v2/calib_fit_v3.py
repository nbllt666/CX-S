#!/usr/bin/env python3
"""T10a 视觉校准 · v3 校准算法改进（分离原型空间 + 显式中性死区）+ manifest 重签。

口径来源：`.trae/specs/implement-motivation-affect-engine/contracts/design/t10a_vision_calibration.md`
（v3 段见该文档「v3 改进」章节）。

## 硬边界（本文件的全部权限）

- **不改数据**：不重建数据集、不重编码图像、不动 `t10a_calibration_dataset.jsonl` /
  `t10a_calibration_embeddings.npz`（因此 `evaluation_set_sha256` 保持逐字节不变，
  「没按指标回去挑数据」是可核对的）。
- **不改阈值**：`THRESHOLDS` 从 `calib_fit.py` 原样继承（`min_direction_agreement=0.60` 等）。
- **不改 public / 源码 / configs**：只写 `data/reports/motivation_v2/` 与本目录。

## v2 的失败根因（唯一失败项：valence_direction 留出一致率 0.4167 < 0.60）

`k_level=5` 与 `k_polarity=3` 共用同一批 2048-D 嵌入向量，且极性分数用 `1/d^2` 对
三个极性原型加权。色温在嵌入空间里的能量远大于结构差异，于是：
① k=5 的簇被色温主导 → `novelty_prototype`（最近原型距离）退化；
② k=3 的极性原型也被结构（delta）主导 → 分数主要随 delta 变化而非随色温变化
（v2 实测：delta=0 时暖/冷/中性全都得到 pv≈−0.5），中性档无死区可收敛。

## v3 的三项算法改动（只动算法，不动数据与阈值）

1. **分离原型空间**
   - 极性轴 `w` = 训练划分「暖簇帧均值 − 冷簇帧均值」，L2 归一（= 色温投影，去均值后
     才展开为分数，故不引入常数偏置）；
   - 极性空间 = `proj = x·w` 的 1-D 子空间，3 个原型中心由训练帧按标签求均值得到；
   - 水平空间 = 原嵌入把 `w` 方向投影掉后重新 L2 归一（`x − (x·w)w`），k=5 原型在该空间
     重建 → k=5 看的是结构/纹理，不再看色温；k=3 只看色温，不再看结构。
2. **显式中性死区**：`score = clip((proj − c_neu)/d, −1, 1)`，`d` = 中性中心到暖/冷中心的
   平均距离；判定为「三者最近原型」（1-D 空间的 L2 距离 argmin），等价于死区
   `score ∈ [τ_down, τ_up]`；两个边界数值全部落盘。留出评估对 neutral **单独计分**，
   一致率分母口径写清（见 `report` / trials 文件）。
3. **候选试构全登记**：7 组（含 v2 基线、最近原型、帧投票、中位数、LDA、多项 logistic、
   有序 logistic）逐一记录参数与留出指标；`tuned_on_holdout` 恒为 `false`。
   最终选型按**先验合理性**顺序取第一组（最少自由参数、且参数全部 train-derived），
   **不按留出指标择优**——留出指标更高的 T4/T5 也在报告里公开。

输出（全部在 `data/reports/motivation_v2/`）：
`t10a_calibration_features_v3.json`、`t10a_calibration_trials_v3.json`、
`t10a_calibration_manifest.json`、`t10a_calibration_registry.json`、
`t10a_calibration_fit_result.json`。
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calib_fit as FIT  # noqa: E402
from calib_build_dataset import (  # noqa: E402
    FRAME_DT_S,
    HALF_LIFE_S,
    KMEANS_MAX_ITER,
    KMEANS_TOL,
    K_LEVEL,
    REPORTS,
    ROOT,
    SPLIT_SEED,
    kmeans,
    log,
    robust_bounds,
)
from calib_verify import fixture_keypair  # noqa: E402

DATASET = FIT.DATASET
DATASET_META = FIT.DATASET_META
EMBEDDINGS = FIT.EMBEDDINGS
OUT_MANIFEST = FIT.OUT_MANIFEST
OUT_REGISTRY = FIT.OUT_REGISTRY
OUT_FIT = FIT.OUT_FIT
OUT_FEATURES = REPORTS / "t10a_calibration_features_v3.json"
OUT_TRIALS = REPORTS / "t10a_calibration_trials_v3.json"

THRESHOLDS = FIT.THRESHOLDS  # 原样继承，不改阈值
MID_LEVEL = FIT.MID_LEVEL
REGISTRY_ID = FIT.REGISTRY_ID
REGISTRY_VERSION_V2 = FIT.REGISTRY_VERSION
REGISTRY_VERSION = "fixture:cx/visual-calib/q36-native-hf/v0-expanded-v3"
KEY_ID = FIT.KEY_ID
MANIFEST_VERSION = FIT.MANIFEST_VERSION
EVAL_SET_VERSION = FIT.EVAL_SET_VERSION

TAU_NEUTRAL_SYMMETRIC = 0.50  # 报告用对称死区（半中心距），见 trials 的 sensitivity 行
POLARITY_CLASSES = (-1, 0, 1)
LDA_RIDGE_RATIO = 1e-2        # T4 组内散布矩阵的 ridge 系数（相对 trace/dim）
MULTINOMIAL_ITERS = 600       # T5 全批量梯度下降轮数
MULTINOMIAL_LR = 0.8          # T5 学习率
ORDINAL_ITERS = 3000          # T6 累积 logit 迭代轮数
ORDINAL_LR = 0.05             # T6 学习率

# 试构的先验优先序（在跑任何留出指标之前固定；选型 = 取此序中第一组）
PRIOR_ORDER = ["T2", "T1", "T4", "T3", "T5", "T6", "T0"]
PRIOR_RATIONALE = {
    "T2": "任务指定口径：极性只用色温投影+去均值，水平空间去掉色温方向；参数全部 train-derived，"
          "无自由超参（唯一常数是死区定义本身），故列先验第一位。",
    "T1": "结构同 T2，但水平空间仍与极性共享向量（污染未消除），作为次选。",
    "T4": "LDA 白化方向可抑制结构方差，但引入组内散布矩阵与 ridge 两个自由度，先验弱于去均值投影。",
    "T3": "帧级投票把 3 帧当 3 票，等价于多数决；比场景均值多一层离散化。",
    "T5": "多项 logistic 直接建 3 类判据，但两项特征的耦合系数无法在第 63 帧上可靠估计（样本/参数比过低）。",
    "T6": "有序 logistic 只假设单调性，但 3 个参数的 MLE 在本地需手写优化器，实现风险高于收益。",
    "T0": "v2 基线（共享向量 + 1/d² 加权原型 + ±0.05 死区），已知失败，仅作对照。",
}


# ---------------------------------------------------------------- 数据装载


def load_all() -> tuple[list[dict], dict[str, np.ndarray], dict]:
    """读取数据集 / 嵌入缓存 / 元数据（只读，不修改任何输入）。"""
    records = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    emb = np.load(EMBEDDINGS)
    vectors = {k[len("vec::"):]: emb[k].astype(np.float64) for k in emb.files if k.startswith("vec::")}
    meta = json.loads(DATASET_META.read_text(encoding="utf-8"))
    return records, vectors, meta


def split_of(records: list[dict]) -> tuple[list[dict], list[dict]]:
    """按 split 字段切训练 / 留出。"""
    return [r for r in records if r["split"] == "train"], [r for r in records if r["split"] == "holdout"]


def scene_labels(rows: list[dict]) -> np.ndarray:
    """场景级 valence 标签数组（−1/0/+1）。"""
    return np.array([r["labels"]["valence_direction"] for r in rows], dtype=np.int64)


# ---------------------------------------------------------------- 极性空间（v3 核心）


def fit_polarity_axis(train: list[dict], vectors: dict[str, np.ndarray]) -> dict:
    """只用训练划分求色温轴 w 与三原型中心（去均值基准 + 死区边界）。

    返回 w / 三类中心 / 尺度 d / 死区边界，全部为 train-derived，留出集不参与。
    """
    warm_ids = [i for r in train if r["labels"]["valence_direction"] == 1 for i in r["frame_image_ids"]]
    cool_ids = [i for r in train if r["labels"]["valence_direction"] == -1 for i in r["frame_image_ids"]]
    w = np.mean([vectors[i] for i in warm_ids], axis=0) - np.mean([vectors[i] for i in cool_ids], axis=0)
    w = w / np.linalg.norm(w)

    scene_proj = {r["scene_id"]: scene_projection(r, vectors, w) for r in train}
    lab = scene_labels(train)
    proj = np.array([scene_proj[r["scene_id"]] for r in train], dtype=np.float64)
    c_warm, c_neu, c_cool = (float(proj[lab == 1].mean()), float(proj[lab == 0].mean()), float(proj[lab == -1].mean()))
    d = (abs(c_warm - c_neu) + abs(c_cool - c_neu)) / 2.0
    tau_up = (c_warm + c_neu) / 2.0
    tau_down = (c_neu + c_cool) / 2.0
    return {
        "w": w,
        "n_warm_frames": len(warm_ids),
        "n_cool_frames": len(cool_ids),
        "centroid_warm": c_warm,
        "centroid_neutral": c_neu,
        "centroid_cool": c_cool,
        "scale_d": d,
        "proj_boundary_warm": tau_up,
        "proj_boundary_cool": tau_down,
        "score_boundary_warm": (tau_up - c_neu) / d,
        "score_boundary_cool": (tau_down - c_neu) / d,
        "dead_zone_rule": "score ∈ [score_boundary_cool, score_boundary_warm] → neutral"
                          "（等价于 1-D 空间内三者最近原型的 L2 argmin）",
        "train_proj_mean": float(proj.mean()),
        "train_proj_std": float(proj.std()),
        "train_scene_proj": scene_proj,
        "sha256": hashlib.sha256(w.astype(np.float32).tobytes()).hexdigest(),
    }


def frame_projection(image_id: str, vectors: dict[str, np.ndarray], w: np.ndarray) -> float:
    """单帧色温投影 x·w（去均值前的原始投影）。"""
    return float(np.dot(vectors[image_id], w))


def scene_projection(record: dict, vectors: dict[str, np.ndarray], w: np.ndarray) -> float:
    """场景级投影 = 三帧投影的算术均值（与 v2 的 prototype_valence 聚合方式一致，便于对齐）。"""
    return float(np.mean([frame_projection(i, vectors, w) for i in record["frame_image_ids"]]))


def polarity_score(proj: float, axis: dict) -> float:
    """把原始投影折算为 [−1,1] 极性分数：0 = 训练中性中心，±1 ≈ 暖/冷中心（以 d 为尺度）。"""
    return float(np.clip((proj - axis["centroid_neutral"]) / axis["scale_d"], -1.0, 1.0))


def decide_nearest(proj: float, axis: dict) -> int:
    """1-D 空间三原型最近判别（= 显式中性死区）。"""
    if proj > axis["proj_boundary_warm"]:
        return 1
    if proj < axis["proj_boundary_cool"]:
        return -1
    return 0


def decide_symmetric(proj: float, axis: dict, tau: float = TAU_NEUTRAL_SYMMETRIC) -> int:
    """对称死区变体：|score| < tau → neutral（仅用于敏感性对照，不作最终口径）。"""
    s = polarity_score(proj, axis)
    if abs(s) < tau:
        return 0
    return 1 if s > 0 else -1


# ---------------------------------------------------------------- 水平空间（v3 核心）


def orthogonalize(v: np.ndarray, w: np.ndarray) -> np.ndarray:
    """去掉色温分量并重新 L2 归一（水平空间用向量）。"""
    u = v - float(np.dot(v, w)) * w
    n = float(np.linalg.norm(u))
    return u / n if n > 1e-12 else u


def fit_novelty_space(records: list[dict], vectors: dict[str, np.ndarray], train: list[dict],
                      w: np.ndarray | None) -> dict:
    """在（可选去极性的）嵌入空间重建 k=5 原型，返回 novelty 场景分数与分位边界。

    w=None 时用 v2 口径（共享向量），用于试构对照。
    """
    space = {k: (v if w is None else orthogonalize(v, w)) for k, v in vectors.items()}
    train_vecs = np.stack([space[i] for r in train for i in r["frame_image_ids"]])
    centroids, _ = kmeans(train_vecs, K_LEVEL, SPLIT_SEED)
    raw = {
        i: float(np.linalg.norm(centroids.astype(np.float64) - v[None, :], axis=1).min())
        for i, v in space.items()
    }
    q05, q95 = robust_bounds(np.array([raw[i] for r in train for i in r["frame_image_ids"]], dtype=np.float64))
    scene = {}
    for r in records:
        vals = [float(np.clip((raw[i] - q05) / (q95 - q05), 0.0, 1.0)) for i in r["frame_image_ids"]]
        scene[r["scene_id"]] = max(vals)  # 与 calib_fit.scene_score(..., "max") 同口径
    return {
        "space": "shared" if w is None else "polarity_orthogonalized",
        "centroids": centroids,
        "raw": raw,
        "q05": q05,
        "q95": q95,
        "scene": scene,
        "n_train_vectors": int(train_vecs.shape[0]),
        "n_embd": int(train_vecs.shape[1]),
    }


def lda_axis(train: list[dict], vectors: dict[str, np.ndarray], ridge_ratio: float = LDA_RIDGE_RATIO) -> np.ndarray:
    """Fisher-LDA 方向（暖 vs 冷，组内散布白化 + ridge）；只用于试构 T4 对照。"""
    warm = [vectors[i] for r in train if r["labels"]["valence_direction"] == 1 for i in r["frame_image_ids"]]
    cool = [vectors[i] for r in train if r["labels"]["valence_direction"] == -1 for i in r["frame_image_ids"]]
    Xw, Xc = np.stack(warm), np.stack(cool)
    sw = (np.cov(Xw.T) * (len(Xw) - 1) + np.cov(Xc.T) * (len(Xc) - 1)) / (len(Xw) + len(Xc) - 2)
    lam = ridge_ratio * float(np.trace(sw)) / sw.shape[0]
    vec = np.linalg.solve(sw + lam * np.eye(sw.shape[0]), Xw.mean(axis=0) - Xc.mean(axis=0))
    return vec / np.linalg.norm(vec)


def axis_from_direction(w: np.ndarray, train: list[dict], vectors: dict[str, np.ndarray]) -> dict:
    """给定任意 1-D 投影方向，按同一套「三中心 + 死区」口径构造 axis（供 T4 复用）。"""
    scene_proj = {r["scene_id"]: scene_projection(r, vectors, w) for r in train}
    lab = scene_labels(train)
    proj = np.array([scene_proj[r["scene_id"]] for r in train], dtype=np.float64)
    c_warm, c_neu, c_cool = float(proj[lab == 1].mean()), float(proj[lab == 0].mean()), float(proj[lab == -1].mean())
    d = (abs(c_warm - c_neu) + abs(c_cool - c_neu)) / 2.0
    return {
        "w": w, "centroid_warm": c_warm, "centroid_neutral": c_neu, "centroid_cool": c_cool, "scale_d": d,
        "proj_boundary_warm": (c_warm + c_neu) / 2.0,
        "proj_boundary_cool": (c_neu + c_cool) / 2.0,
        "score_boundary_warm": (c_warm - c_neu) / (2.0 * d),
        "score_boundary_cool": (c_cool - c_neu) / (2.0 * d),
        "sha256": hashlib.sha256(w.astype(np.float32).tobytes()).hexdigest(),
    }


# ---------------------------------------------------------------- 试构：分类器族（T5/T6）


def softmax(z: np.ndarray) -> np.ndarray:
    """数值稳定 softmax（行归一）。"""
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def fit_multinomial(feats: np.ndarray, labels: np.ndarray, iters: int = MULTINOMIAL_ITERS,
                    lr: float = MULTINOMIAL_LR) -> np.ndarray:
    """T5：2 特征多项 logistic（全批量梯度下降；特征已标准化）。返回 (3,3) 权重（末列为偏置）。"""
    design = np.hstack([feats, np.ones((feats.shape[0], 1))])
    target = np.zeros((labels.size, 3))
    for k, lab in enumerate(POLARITY_CLASSES):
        target[labels == lab, k] = 1.0
    wb = np.zeros((3, 3))
    for _ in range(iters):
        p = softmax(design @ wb.T)
        wb -= lr * (p - target).T @ design / design.shape[0]
    return wb


def _sigmoid(x: np.ndarray) -> np.ndarray:
    """数值稳定 logistic。"""
    out = np.empty_like(x, dtype=np.float64)
    pos = x >= 0
    out[pos] = 1.0 / (1.0 + np.exp(-x[pos]))
    ez = np.exp(x[~pos])
    out[~pos] = ez / (1.0 + ez)
    return out


def fit_ordinal(z: np.ndarray, labels: np.ndarray, iters: int = ORDINAL_ITERS, lr: float = ORDINAL_LR) -> dict:
    """T6：累积 logit（比例优势）。参数 (b, m, log_g)，θ1=m−g、θ2=m+g（保证 θ2>θ1）。

    分母取下界 + 单步钳制：初版在 θ1→θ2 时 (p2−p1)→0 会除零并让参数发散（全部判 neutral），
    这里只做数值稳定性修正，不改变模型形式与任何阈值。
    """
    y = labels + 1  # 映射到 0/1/2
    b, m, log_g = 0.0, 0.0, 0.0
    n = float(z.size)
    for _ in range(iters):
        g = float(np.exp(log_g))
        p1 = _sigmoid((m - g) - b * z)
        p2 = _sigmoid((m + g) - b * z)
        den = np.maximum(p2 - p1, 1e-6)
        d1, d2 = p1 * (1 - p1), p2 * (1 - p2)
        gt1 = np.zeros_like(z)
        gt2 = np.zeros_like(z)
        m0, m1, m2 = (y == 0), (y == 1), (y == 2)
        gt1[m0] = 1.0 - p1[m0]
        gt1[m1] = -d1[m1] / den[m1]
        gt2[m1] = d2[m1] / den[m1]
        gt2[m2] = -p2[m2]
        s1, s2 = float(gt1.sum()), float(gt2.sum())
        # ∂θ/∂b = −z，故 dL/db = −Σ(gt1+gt2)·z
        d_b = -float(np.sum((gt1 + gt2) * z))
        b += lr * float(np.clip(d_b / n, -1.0, 1.0))
        m += lr * float(np.clip((s1 + s2) / n, -1.0, 1.0))
        log_g = float(np.clip(log_g + lr * float(np.clip((s2 - s1) * g / n, -1.0, 1.0)), -6.0, 6.0))
    g = float(np.exp(log_g))
    return {"b": b, "theta1": m - g, "theta2": m + g, "log_g": log_g}


def ordinal_predict(params: dict, z: np.ndarray) -> np.ndarray:
    """累积 logit 预测：返回概率矩阵 (n,3)。"""
    p1 = _sigmoid(params["theta1"] - params["b"] * z)
    p2 = _sigmoid(params["theta2"] - params["b"] * z)
    return np.clip(np.stack([p1, p2 - p1, 1.0 - p2], axis=1), 1e-9, 1.0)


# ---------------------------------------------------------------- 试构评估


def agreement_breakdown(pred: np.ndarray, lab: np.ndarray) -> dict:
    """一致率 + 分母口径（全场景 / neutral 单列 / 极性单列）。"""
    n = int(lab.size)
    neutral = lab == 0
    polar = lab != 0
    return {
        "agreement_3class": float((pred == lab).mean()) if n else None,
        "hits": int((pred == lab).sum()),
        "denominator": n,
        "denominator_note": "分母 = 留出集中 valence_direction 标签非 null 的全部场景（3 类全部计入，含 neutral）",
        "neutral_hit": int((pred[neutral] == 0).sum()),
        "neutral_denominator": int(neutral.sum()),
        "neutral_note": "neutral 单独计分：分母 = 留出集标签为 0 的场景数；命中 = 预测为 0",
        "polar_sign_hit": int((pred[polar] == lab[polar]).sum()),
        "polar_denominator": int(polar.sum()),
        "polar_note": "极性单列：分母 = 留出集标签为 ±1 的场景数；命中 = 预测同号（预测 0 记不中）",
        "predicted": [int(x) for x in pred],
        "labels": [int(x) for x in lab],
    }


def evaluate_trials(train: list[dict], holdout: list[dict], vectors: dict[str, np.ndarray],
                    axis: dict, nov_orth: dict, nov_shared: dict) -> tuple[list[dict], dict]:
    """跑全部 7 组试构，返回 (试构记录, 敏感性对照)。不按结果调整任何参数。"""
    lab_hold = scene_labels(holdout)
    novelty = nov_orth
    rho_by_space = {
        "shared": FIT.spearman([nov_shared["scene"][r["scene_id"]] for r in holdout],
                               [r["labels"]["novelty_level"] for r in holdout]),
        "orth": FIT.spearman([nov_orth["scene"][r["scene_id"]] for r in holdout],
                             [r["labels"]["novelty_level"] for r in holdout]),
    }
    preds: dict[str, np.ndarray] = {}

    # T0：v2 基线（数据集里已有的 prototype_valence，±0.05 死区）
    t0 = np.array([1 if np.mean([f["prototype_valence"] for f in r["features"]]) > 0.05
                   else (-1 if np.mean([f["prototype_valence"] for f in r["features"]]) < -0.05 else 0)
                   for r in holdout])
    preds["T0"] = t0

    # T1/T2：色温投影 + 三原型最近判别（场景均值）
    t_centroid = np.array([decide_nearest(scene_projection(r, vectors, axis["w"]), axis) for r in holdout])
    preds["T1"] = t_centroid
    preds["T2"] = t_centroid

    # T3：帧级多数投票
    t_vote = []
    for r in holdout:
        votes = np.array([decide_nearest(frame_projection(i, vectors, axis["w"]), axis) for i in r["frame_image_ids"]])
        vals, counts = np.unique(votes, return_counts=True)
        t_vote.append(int(vals[int(np.argmax(counts))]))
    preds["T3"] = np.array(t_vote)

    # T4：LDA 白化方向 + 同一套三中心/死区
    lda_w = lda_axis(train, vectors)
    lda = axis_from_direction(lda_w, train, vectors)
    preds["T4"] = np.array([decide_nearest(scene_projection(r, vectors, lda["w"]), lda) for r in holdout])

    # T5：2 特征多项 logistic（z 投影 + 去极性空间 novelty）
    idx = [i for r in train for i in r["frame_image_ids"]]
    f_tr = np.stack([[frame_projection(i, vectors, axis["w"]), novelty_raw_frame(novelty, i)] for i in idx])
    f_mu, f_sd = f_tr.mean(axis=0), f_tr.std(axis=0)
    f_sd[f_sd < 1e-12] = 1.0
    y_tr = np.array([r["labels"]["valence_direction"] for r in train for _ in r["frame_image_ids"]], dtype=np.int64)
    wb = fit_multinomial((f_tr - f_mu) / f_sd, y_tr)
    t5 = []
    for r in holdout:
        x = (np.stack([[frame_projection(i, vectors, axis["w"]), novelty_raw_frame(novelty, i)]
                       for i in r["frame_image_ids"]]) - f_mu) / f_sd
        p = softmax(np.hstack([x, np.ones((x.shape[0], 1))]) @ wb.T).mean(axis=0)
        t5.append(int(POLARITY_CLASSES[int(np.argmax(p))]))
    preds["T5"] = np.array(t5)

    # T6：有序 logistic（累积 logit，只用 z 投影）
    z_tr = (np.array([frame_projection(i, vectors, axis["w"]) for i in idx]) - axis["train_proj_mean"]) \
        / max(axis["train_proj_std"], 1e-12)
    ord_par = fit_ordinal(z_tr, y_tr)
    t6 = []
    for r in holdout:
        z = (np.array([frame_projection(i, vectors, axis["w"]) for i in r["frame_image_ids"]])
             - axis["train_proj_mean"]) / max(axis["train_proj_std"], 1e-12)
        p = ordinal_predict(ord_par, z).mean(axis=0)
        t6.append(int(POLARITY_CLASSES[int(np.argmax(p))]))
    preds["T6"] = np.array(t6)

    spec = {
        "T0": ("v2 基线：共享向量 k=5/k=3 + 1/d² 加权原型 + ±0.05 死区", "shared", "weighted_prototype_v2",
               "sign(score) with |score|<0.05 → neutral", "共用同一批向量，色温主导",
               {"k_level": K_LEVEL, "k_polarity": 3, "prototype_weight": "1/d^2", "dead_zone_abs": 0.05,
                "scene_agg": "mean", "vector_space": "shared"}),
        "T1": ("色温投影 + 三原型最近判别（场景均值）", "shared", "color_temp_projection",
               "nearest of 3 centroids in 1-D", "水平空间未去极性",
               {"axis": "mean(train warm frames) - mean(train cool frames), L2-normalized",
                "centroids": 3, "decision": "nearest L2 in 1-D", "scene_agg": "mean",
                "k_level": K_LEVEL, "vector_space": "shared"}),
        "T2": ("色温投影 + 三原型最近判别 + 水平空间去极性", "orth", "color_temp_projection",
               "nearest of 3 centroids in 1-D", "两空间分离 + 显式中性死区（最终采用）",
               {"axis": "mean(train warm frames) - mean(train cool frames), L2-normalized",
                "centroids": 3, "decision": "nearest L2 in 1-D（= 显式中性死区）", "scene_agg": "mean",
                "k_level": K_LEVEL, "vector_space": "polarity_orthogonalized"}),
        "T3": ("同 T2，但场景判定改为帧级多数投票", "orth", "color_temp_projection",
               "per-frame nearest, majority vote", "多一层离散化",
               {"axis": "同 T2", "centroids": 3, "decision": "per-frame nearest → majority over 3 frames",
                "scene_agg": "majority_vote", "k_level": K_LEVEL, "vector_space": "polarity_orthogonalized"}),
        "T4": ("LDA 白化方向 + 三原型最近判别", "orth", "lda_whitened_direction",
               "nearest of 3 centroids in 1-D", "组内散布白化可抑制结构方差",
               {"axis": "inv(Sw + ridge*I) @ (mu_warm - mu_cool)", "lda_ridge_ratio": LDA_RIDGE_RATIO,
                "centroids": 3, "decision": "nearest L2 in 1-D", "scene_agg": "mean",
                "k_level": K_LEVEL, "vector_space": "polarity_orthogonalized"}),
        "T5": ("多项 logistic（z 投影 + 去极性 novelty）", "orth", "color_temp_projection + novelty",
               "argmax softmax(3 类)", "直接建 3 类判据",
               {"features": ["polarity_projection", "novelty_raw_orth"], "feature_standardize": True,
                "classifier": "multinomial_logistic", "iters": MULTINOMIAL_ITERS, "lr": MULTINOMIAL_LR,
                "classes": 3, "scene_agg": "mean_prob_argmax", "k_level": K_LEVEL,
                "vector_space": "polarity_orthogonalized"}),
        "T6": ("有序 logistic / 累积 logit（仅 z 投影）", "orth", "color_temp_projection",
               "argmax 累计概率(3 类)", "只假设单调性",
               {"features": ["polarity_projection_z"], "classifier": "cumulative_logit",
                "cutpoints": 2, "iters": ORDINAL_ITERS, "lr": ORDINAL_LR, "classes": 3,
                "scene_agg": "mean_prob_argmax", "k_level": K_LEVEL,
                "vector_space": "polarity_orthogonalized"}),
    }
    rows = []
    for tid, (name, level, pol_axis, rule, note, params) in spec.items():
        breakdown = agreement_breakdown(preds[tid], lab_hold)
        rows.append({
            "trial_id": tid,
            "name": name,
            "prior_rank": PRIOR_ORDER.index(tid) + 1,
            "prior_rationale": PRIOR_RATIONALE[tid],
            "level_space": level,
            "polarity_axis": pol_axis,
            "decision_rule": rule,
            "params": params,
            "note": note,
            "holdout": breakdown,
            "novelty_rho": rho_by_space["orth" if level == "orth" else "shared"],
            "tuned_on_holdout": False,
            "param_source": "全部参数只由训练划分估计（留出集不参与任何拟合/选择）",
        })

    # 敏感性对照（不参与选型，只用来解释为什么不用 v2 的 ±0.05 尺度）
    sens = []
    for tau in (0.05, TAU_NEUTRAL_SYMMETRIC):
        pred = np.array([decide_symmetric(scene_projection(r, vectors, axis["w"]), axis, tau) for r in holdout])
        sens.append({"tau_symmetric": tau, **agreement_breakdown(pred, lab_hold)})
    extra = {
        "sensitivity_rows": sens,
        "sensitivity_note": "对称死区 |score|<τ 的对照行，仅用于说明尺度；最终口径是三原型最近判别（非对称边界，"
                            "暖侧 +%.3f / 冷侧 %.3f）" % (axis["score_boundary_warm"], axis["score_boundary_cool"]),
        "method_restriction": "本表包含所有试构：未采用的高指标组（T4/T5）同样公开，选型按先验优先序而非留出指标。",
        "impl_notes": [
            "T6（有序 logistic）的实现缺陷修复记录（与选型无关，T6 先验序第 6）："
            "① 初版在 θ1→θ2 时 (p2−p1)→0 触发除零 → 参数发散、12 场景全判 neutral（一致性 0.3333）；"
            "② 修正分母下界后暴露出 dL/db 的符号写反（∂θ/∂b=−z）→ 全部判成反号（一致性 0.0000）；"
            "两处修好后 T6 = 0.8333。修的是实现正确性，不改模型形式、不改阈值、不参与选型。",
        ],
    }
    return rows, extra


def novelty_raw_frame(novelty: dict, image_id: str) -> float:
    """取（去极性）水平空间里的帧级最近原型距离。"""
    return float(novelty["raw"][image_id])


# ---------------------------------------------------------------- 主流程


def main() -> int:
    """构建 v3 特征 → 跑全部试构 → 按先验序选型 → 重签 manifest/registry。"""
    t_all = time.perf_counter()
    REPORTS.mkdir(parents=True, exist_ok=True)
    records, vectors, meta = load_all()
    train, holdout = split_of(records)
    log("INFO", f"数据集载入 scenes={len(records)} train={len(train)} holdout={len(holdout)}（只读，不重建）")

    # ---- 极性空间 ----
    axis = fit_polarity_axis(train, vectors)
    log("INFO", f"极性轴 w 就绪：暖帧={axis['n_warm_frames']} 冷帧={axis['n_cool_frames']} "
                f"中心(w/n/c)=({axis['centroid_warm']:+.4f},{axis['centroid_neutral']:+.4f},{axis['centroid_cool']:+.4f}) "
                f"d={axis['scale_d']:.4f} 死区=[{axis['score_boundary_cool']:+.3f},{axis['score_boundary_warm']:+.3f}]")
    if axis["scale_d"] <= 1e-9:
        log("ERROR", "极性尺度 d 退化（三中心重合），v3 口径不可用")
        return 2

    # ---- 水平空间（去极性）----
    nov_orth = fit_novelty_space(records, vectors, train, axis["w"])
    nov_shared = fit_novelty_space(records, vectors, train, None)
    rho_orth = FIT.spearman([nov_orth["scene"][r["scene_id"]] for r in holdout],
                            [r["labels"]["novelty_level"] for r in holdout])
    rho_shared = FIT.spearman([nov_shared["scene"][r["scene_id"]] for r in holdout],
                              [r["labels"]["novelty_level"] for r in holdout])
    log("INFO", f"水平空间 novelty ρ：去极性={rho_orth:.4f} / 共享={rho_shared:.4f}")

    # ---- arousal（与极性/原型无关，沿用 v2 口径的 temporal_ewma）----
    arousal_scores = [FIT.scene_score(r, "temporal_ewma", "max") for r in holdout]
    keep = [i for i, s in enumerate(arousal_scores) if s is not None]
    arousal_x = np.array([arousal_scores[i] for i in keep])
    arousal_y = np.array([holdout[i]["labels"]["arousal_level"] for i in keep], dtype=np.float64)
    rho_arousal = FIT.spearman(arousal_x, arousal_y) if arousal_x.size >= 3 else None
    tau_na = FIT.kendall_tau_b(
        np.array([nov_orth["scene"][holdout[i]["scene_id"]] for i in keep]),
        arousal_x) if arousal_x.size >= 3 else None

    # ---- 试构全表 ----
    trials, trial_extra = evaluate_trials(train, holdout, vectors, axis, nov_orth, nov_shared)
    for row in trials:
        row["arousal_rho"] = rho_arousal
    selected = next(t for t in trials if t["trial_id"] == PRIOR_ORDER[0])
    log("INFO", "试构留出指标 " + " | ".join(
        f"{t['trial_id']}={t['holdout']['agreement_3class']:.4f}" for t in trials))
    log("INFO", f"按先验优先序选中 {selected['trial_id']}（agreement="
                f"{selected['holdout']['agreement_3class']:.4f}，未按留出指标择优）")

    # ---- 逐场景 v3 特征（证据文件）----
    scene_rows = []
    for r in records:
        proj = scene_projection(r, vectors, axis["w"])
        frames = [{
            "frame_index": t,
            "image_id": i,
            "polarity_projection": frame_projection(i, vectors, axis["w"]),
            "polarity_score": polarity_score(frame_projection(i, vectors, axis["w"]), axis),
            "polarity_decision": decide_nearest(frame_projection(i, vectors, axis["w"]), axis),
            "novelty_prototype_raw_orth": novelty_raw_frame(nov_orth, i),
            "novelty_prototype_orth": float(np.clip(
                (novelty_raw_frame(nov_orth, i) - nov_orth["q05"]) / (nov_orth["q95"] - nov_orth["q05"]), 0, 1)),
            "temporal_ewma": next((f["temporal_ewma"] for f in r["features"] if f["frame_index"] == t), None),
        } for t, i in enumerate(r["frame_image_ids"])]
        scene_rows.append({
            "scene_id": r["scene_id"],
            "split": r["split"],
            "label_valence_direction": r["labels"]["valence_direction"],
            "label_novelty_level": r["labels"]["novelty_level"],
            "label_arousal_level": r["labels"]["arousal_level"],
            "polarity_projection_scene": proj,
            "polarity_score_scene": polarity_score(proj, axis),
            "polarity_decision_scene": decide_nearest(proj, axis),
            "novelty_scene_score_orth": nov_orth["scene"][r["scene_id"]],
            "frames": frames,
        })
    OUT_FEATURES.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "algorithm": "v3（分离原型空间 + 显式中性死区）",
        "note": "本文件是从已冻结的 embeddings 缓存重算的 v3 特征层；数据集与嵌入缓存本身未被改写，"
                "故 evaluation_set_sha256 保持不变（可核对「没有按指标回去挑数据」）。",
        "polarity_axis": {k: v for k, v in axis.items() if k not in ("w", "train_scene_proj")},
        "novelty_space": {"space": nov_orth["space"], "q05": nov_orth["q05"], "q95": nov_orth["q95"],
                          "k_level": int(nov_orth["centroids"].shape[0]), "n_train_vectors": nov_orth["n_train_vectors"]},
        "scenes": scene_rows,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    trial_payload = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "protocol": {
            "candidate_count": len(trials),
            "prior_order": PRIOR_ORDER,
            "selection_rule": "按 PRIOR_ORDER（先验合理性）取第一组；不看留出指标排序，不回头调参。",
            "no_holdout_tuning": True,
            "data_frozen": "数据集 JSONL / 嵌入 NPZ 未被本脚本改写；试构只改算法，不改数据、不改阈值。",
            "disclosure": "极性轴可行性探查在候选表冻结前跑过一次，并打印了留出集数值：因此候选表并非完全盲选，"
                          "本文件据此公开全部试构与全部指标，选型依据写成先验理由，而非「数值最高」。",
        },
        "thresholds": THRESHOLDS,
        "selected_trial": selected["trial_id"],
        "trials": trials,
        **trial_extra,
    }
    OUT_TRIALS.write_text(json.dumps(trial_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- C5/C6：arousal logistic + ECE（口径与 v2 完全一致，用于证明「其余指标不退步」）----
    train_ar = [(FIT.scene_score(r, "temporal_ewma", "max"), r["labels"]["arousal_level"]) for r in train]
    train_ar = [(s, l) for s, l in train_ar if s is not None and l is not None]
    fits = {}
    if len(train_ar) >= 2 and len({l for _, l in train_ar}) >= 2:
        x_tr = np.array([s for s, _ in train_ar])
        y_tr = (np.array([l for _, l in train_ar], dtype=np.float64) >= MID_LEVEL).astype(np.float64)
        a, b = FIT.fit_logistic(x_tr, y_tr)
        fits["arousal"] = {"a": a, "b": b, "usable": bool(a > 1e-3),
                           "reason": None if a > 1e-3 else "a<=0 或 |a|<1e-3"}
    else:
        fits["arousal"] = {"a": None, "b": None, "usable": False, "reason": "train_label_single_class_or_too_few"}
    ece_raw = ece_final = None
    temperature = 1.0
    ece_detail = []
    if fits["arousal"]["usable"] and arousal_x.size >= 2:
        a, b = fits["arousal"]["a"], fits["arousal"]["b"]
        y_h = (arousal_y >= MID_LEVEL).astype(np.float64)
        p = FIT.sigmoid(a * arousal_x + b)
        ece_raw, ece_detail = FIT.ece_score(p, y_h)
        if ece_raw is not None and ece_raw > THRESHOLDS["max_ece"]:
            best_t, best_nll = 1.0, FIT.nll(p, y_h)
            for t in FIT.TEMP_GRID:
                cand = FIT.nll(FIT.sigmoid((a * arousal_x + b) / t), y_h)
                if cand < best_nll - 1e-12:
                    best_t, best_nll = t, cand
            temperature = best_t
            ece_final, ece_detail = FIT.ece_score(FIT.sigmoid((a * arousal_x + b) / temperature), y_h)
        else:
            ece_final = ece_raw
    log("INFO", f"arousal ρ={rho_arousal} ECE(before_T)={ece_raw} T={temperature} ECE(final)={ece_final}")

    # ---- LOSO（稳定性旁证，与 v2 同口径）----
    loso_hits = []
    for i, r in enumerate(records):
        rest = [x for x in records if x is not r]
        pts = [(FIT.scene_score(rr, "temporal_ewma", "max"), rr["labels"]["arousal_level"])
               for rr in rest if FIT.scene_score(rr, "temporal_ewma", "max") is not None]
        cur = FIT.scene_score(r, "temporal_ewma", "max")
        if cur is None or len(pts) < 3 or len({l for _, l in pts}) < 2:
            continue
        a_f, b_f = FIT.fit_logistic(np.array([s for s, _ in pts]),
                                    (np.array([l for _, l in pts], dtype=np.float64) >= MID_LEVEL).astype(np.float64))
        if a_f <= 1e-3:
            continue
        pred_level = float(MID_LEVEL + a_f * (cur - 0.5) * 4.0)
        loso_hits.append(1.0 if abs(pred_level - r["labels"]["arousal_level"]) <= 1.0 else 0.0)
    loso_std = float(np.std(loso_hits)) if len(loso_hits) >= 2 else None

    # ---- 结论与 manifest ----
    agreement = selected["holdout"]["agreement_3class"]
    per_dimension = {
        "arousal": int(sum(1 for r in records if r["labels"]["arousal_level"] is not None)),
        "novelty": int(sum(1 for r in records if r["labels"]["novelty_level"] is not None)),
        "valence_direction": int(sum(1 for r in records if r["labels"]["valence_direction"] is not None)),
    }
    dimension_status = {
        "arousal": "calibrated"
        if (per_dimension["arousal"] >= THRESHOLDS["min_scenes_per_dimension"]
            and rho_arousal is not None and rho_arousal >= THRESHOLDS["min_spearman_rho"]
            and ece_final is not None and ece_final <= THRESHOLDS["max_ece"]) else "uncalibrated",
        "novelty": "calibrated"
        if (per_dimension["novelty"] >= THRESHOLDS["min_scenes_per_dimension"]
            and rho_orth is not None and rho_orth >= THRESHOLDS["min_spearman_rho"]) else "uncalibrated",
        "valence_direction": "calibrated"
        if (per_dimension["valence_direction"] >= THRESHOLDS["min_scenes_per_dimension"]
            and agreement is not None and agreement >= THRESHOLDS["min_direction_agreement"]) else "uncalibrated",
    }
    log("INFO", f"逐维度结论 {dimension_status}")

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

    now = datetime.now(timezone.utc).replace(microsecond=0)
    issued_at = now
    expires_at = issued_at + timedelta(days=90)
    revalidation_due_at = issued_at + timedelta(days=30)
    iso = lambda d: d.isoformat().replace("+00:00", "Z")  # noqa: E731

    holdout_metrics = {
        "scenes_evaluated": int(len(holdout)),
        "arousal_spearman_rho": rho_arousal,
        "novelty_spearman_rho": rho_orth,
        "valence_direction_agreement": agreement,
        "expected_calibration_error": ece_final,
        "kendall_tau_novelty_arousal": tau_na,
        "loso_rho_std": loso_std,
    }

    feature_bindings = [
        {"feature_id": "change_cos", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "cosine_distance", "target_dimension": "arousal", "role": "delta", "enabled": True,
         "notes": "d_t = 1 - cos(x_t, x_{t-1})，x 为 pooler_output 行均值 L2 归一化（v3 未改）"},
        {"feature_id": "novelty_prototype", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "l2_distance", "target_dimension": "novelty", "role": "level", "enabled": True,
         "notes": "v3：先把色温方向 w 投影掉再 L2 归一，k=5 原型在该「去极性」空间重建；"
                  "min_k ||x_orth - c_k||_2，仅用训练划分"},
        {"feature_id": "temporal_ewma", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "ewma", "target_dimension": "arousal", "role": "level", "enabled": True,
         "notes": f"alpha=0.5^(dt/half_life_s)，dt={FRAME_DT_S}s（fixture 无时间戳，合成口径；v3 未改）"},
        {"feature_id": "prototype_valence", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "l2_distance", "target_dimension": "valence_direction", "role": "direction_evidence",
         "enabled": True,
         "notes": "v3：极性只用 1-D 色温投影 x·w（w=训练暖/冷帧均值差），去均值后按三原型中心展开为 "
                  "[-1,1] 分数；|score| 落在中性死区内判 neutral（1-D 空间三者最近原型 L2 argmin）。"
                  "只出方向，不写 valence 数值"},
    ]

    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "registry_id": REGISTRY_ID,
        "registry_version": REGISTRY_VERSION,
        "supersedes": REGISTRY_VERSION_V2,
        "fixture": True,
        "issuer_id": "cx-s-t10a-smoke-implementer",
        "issuer_role": "delegated_calibrator",
        "key_id": KEY_ID,
        "key_scope": "test_only",
        "signature_algorithm": "ed25519",
        "signature_value": "",
        "signed_payload_sha256": "",
        "issued_at": iso(issued_at),
        "expires_at": iso(expires_at),
        "revalidation_due_at": iso(revalidation_due_at),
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
                "仅对 synthetic_rendered 合成域与仓内 internal_fixture 冒烟域有效，generalization_claim=false："
                "合成场景标签由构造参数给定（labeling_mode=synthetic_constructed），真实图无人工标注、"
                "不进带标签评估集；不得外推到真实照片、不得宣称真实场景覆盖，不得用于任何准确率/效果宣称。"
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
    OUT_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")

    registry = {
        "registry_index": {
            "trusted_versions": [REGISTRY_VERSION],
            "revoked": [],
            # superseded 的口径（与 calib_verify.gate_g6 / 负例 C-07b 一致）：键=取代者，值=被取代的版本
            "superseded": {REGISTRY_VERSION: REGISTRY_VERSION_V2},
            "manifest_version_major_known": [MANIFEST_VERSION.split(".")[0]],
        },
        "keys": [
            {"key_id": KEY_ID, "pubkey_hex": public_key.public_bytes_raw().hex(), "key_scope": "test_only",
             "not_after": iso(expires_at)},
        ],
        "fixture_environment": True,
        "note": "fixture 专用注册表，仅含 test_only 公钥；v2 版本登记为 superseded（仍可审计，但不再作为新证据依据）。",
    }
    OUT_REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")

    fit_result = {
        "generated_at": iso(now),
        "algorithm_version": "v3",
        "algorithm_changes": {
            "polarity_space": "1-D 色温投影（w=训练暖/冷帧均值差，L2 归一）+ 三原型中心 + 显式中性死区",
            "level_space": "原 2048-D 嵌入去掉 w 方向后重新 L2 归一，k=5 原型在该空间重建",
            "separation_reason": "v2 让 k=5 与 k=3 共用同一批向量：色温能量压过结构差异，"
                                 "导致 novelty 退化且极性分数随 delta 漂移",
            "neutral_dead_zone": {
                "score_scale": "0 = 训练中性中心，±1 ≈ 暖/冷中心（以 d 为尺度）",
                "boundaries_score": [axis["score_boundary_cool"], axis["score_boundary_warm"]],
                "boundaries_projection": [axis["proj_boundary_cool"], axis["proj_boundary_warm"]],
                "symmetric_reference_tau": TAU_NEUTRAL_SYMMETRIC,
                "rule": axis["dead_zone_rule"],
            },
        },
        "dataset": {
            "dataset_jsonl": str(DATASET.relative_to(ROOT)).replace("\\", "/"),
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
        "polarity_axis": {k: v for k, v in axis.items() if k not in ("w", "train_scene_proj")},
        "prototypes": {
            "k_level": int(nov_orth["centroids"].shape[0]),
            "k_polarity": 3,
            "max_iter": KMEANS_MAX_ITER,
            "tol": KMEANS_TOL,
            "params_bytes": int(nov_orth["centroids"].nbytes + axis["w"].astype(np.float32).nbytes),
            "sha256": hashlib.sha256(nov_orth["centroids"].tobytes()
                                     + axis["w"].astype(np.float32).tobytes()).hexdigest(),
            "built_on_split": "train",
            "polarity_space_dim": 1,
            "level_space_transform": "polarity_orthogonalized",
        },
        "robust_bounds": {
            "q_low": FIT.Q_LOW, "q_high": FIT.Q_HIGH,
            "change_q05": None, "change_q95": None,
            "novelty_q05": nov_orth["q05"], "novelty_q95": nov_orth["q95"],
            "degenerate": {"novelty": bool(nov_orth["q95"] - nov_orth["q05"] <= 1e-12)},
            "note": "change_cos 的分位边界由 calib_build_dataset 在数据集内固定（v3 未改）；此处只重算 novelty 边界",
        },
        "logistic": fits,
        "ece": {"bins": FIT.ECE_BINS, "before_temperature": ece_raw, "temperature": temperature,
                "after_temperature": ece_final, "detail": ece_detail},
        "loso": {"arousal_folds": len(loso_hits), "arousal_direction_hits": loso_hits,
                 "loso_rho_std": loso_std,
                 "note": "单点留出无法算 ρ，改用「档位误差 ≤1 记命中」的方向代理；不替代独立留出集"},
        "trials": {
            "candidate_count": len(trials),
            "prior_order": PRIOR_ORDER,
            "selected_trial": selected["trial_id"],
            "selected_agreement": agreement,
            "rows": [{k: t[k] for k in ("trial_id", "name", "prior_rank", "level_space",
                                        "polarity_axis", "tuned_on_holdout")} | {
                "agreement": t["holdout"]["agreement_3class"],
                "neutral_hit": f"{t['holdout']['neutral_hit']}/{t['holdout']['neutral_denominator']}",
                "polar_sign": f"{t['holdout']['polar_sign_hit']}/{t['holdout']['polar_denominator']}",
            } for t in trials],
            "file": str(OUT_TRIALS.relative_to(ROOT)).replace("\\", "/"),
        },
        "holdout_metrics": holdout_metrics,
        "dimension_status": dimension_status,
        "thresholds": THRESHOLDS,
        "sample_counts": {"total_scenes": len(records), "holdout_scenes": len(holdout),
                          "per_dimension": per_dimension},
        "outputs": {
            "manifest": str(OUT_MANIFEST.relative_to(ROOT)).replace("\\", "/"),
            "registry": str(OUT_REGISTRY.relative_to(ROOT)).replace("\\", "/"),
            "features_v3": str(OUT_FEATURES.relative_to(ROOT)).replace("\\", "/"),
            "trials_v3": str(OUT_TRIALS.relative_to(ROOT)).replace("\\", "/"),
        },
    }
    OUT_FIT.write_text(json.dumps(fit_result, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"v3 manifest 签发完成 registry_version={REGISTRY_VERSION} holdout={holdout_metrics}", t_all)
    return 0


if __name__ == "__main__":
    sys.exit(main())
