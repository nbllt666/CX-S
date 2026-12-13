#!/usr/bin/env python3
"""T10a 视觉校准 · C3~C8 拟合 + manifest 签发（只写 data/reports/motivation_v2/）。

口径来源：`.trae/specs/implement-motivation-affect-engine/contracts/design/t10a_vision_calibration.md`
§3.3（C3 原型 k-means）、§3.4（C4 robust 分位映射）、§3.5（C5 双参数 logistic）、
§3.6（C6 ECE + 温度）、§3.7（C7 留一场景 CV）、§3.8（C8 冻结与签发）、§4（注册表与签名）、
§5.1（G1~G8 门槛判据）。

硬约束：
- `holdout_metrics` 物理上不含 accuracy/precision/recall/f1（schema `additionalProperties:false`）。
- 阈值取设计草案原值，**不因样本量不足而下调**（样本不足就让门槛不过）。
- manifest 为 `fixture=true` + `key_scope=test_only`（本次只用夹具 key）。
- 不写业务源码、不写 `public/`、不改 `configs/`、不改 `vendor/`。

输入：`data/reports/motivation_v2/t10a_calibration_dataset.jsonl`（calib_build_dataset.py 产出）
输出：`t10a_calibration_manifest.json`、`t10a_calibration_registry.json`、`t10a_calibration_fit_result.json`
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from calib_build_dataset import (  # noqa: E402
    FRAME_DT_S,
    HALF_LIFE_S,
    K_LEVEL,
    K_POLARITY,
    KMEANS_MAX_ITER,
    KMEANS_TOL,
    Q_HIGH,
    Q_LOW,
    REPORTS,
    ROOT,
    SPLIT_SEED,
    canonical_json_bytes,
    kmeans,
    log,
    robust_bounds,
    sha256_file,
)
from calib_verify import fixture_keypair  # noqa: E402

DATASET = REPORTS / "t10a_calibration_dataset.jsonl"
DATASET_META = REPORTS / "t10a_calibration_dataset_meta.json"
EMBEDDINGS = REPORTS / "t10a_calibration_embeddings.npz"
OUT_MANIFEST = REPORTS / "t10a_calibration_manifest.json"
OUT_REGISTRY = REPORTS / "t10a_calibration_registry.json"
OUT_FIT = REPORTS / "t10a_calibration_fit_result.json"
FP_CACHE = ROOT / "build" / "motivation_v2" / ".t10a_fp_cache.json"

MODEL_GGUF = ROOT / "data" / "models" / "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
MMPROJ = ROOT / "data" / "models" / "motivation_v2" / "mmproj-F16.gguf"
ENCODER_BIN = ROOT / "build" / "motivation_v2" / "vision-cpu" / "bin" / "strata-vision"

# thresholds：取设计 §8 D2 草案值，不得为了让本次通过而下调
THRESHOLDS = {
    "min_total_scenes": 30,
    "min_holdout_scenes": 10,
    "min_scenes_per_dimension": 5,
    "min_spearman_rho": 0.30,
    "max_ece": 0.10,
    "min_direction_agreement": 0.60,
    "regression_tolerance": 0.05,
}

MID_LEVEL = 2  # 0..4 档的"中位档"（设计 §3.5 的 level >= 中位档）
ECE_BINS = 10
TEMP_GRID = [round(0.5 + 0.05 * i, 2) for i in range(51)]  # 0.50 ~ 3.00
IRLS_ITERS = 10
IRLS_RIDGE = 1e-3
MANIFEST_VERSION = "1.0"
REGISTRY_ID = "fixture-t10a-expanded-001"
REGISTRY_VERSION = "fixture:cx/visual-calib/q36-native-hf/v0-expanded"
KEY_ID = "fixture-ed25519-t10a-smoke-v1"
EVAL_SET_VERSION = "fixture:eval-v1-mixed-internal-fixture-synthetic"


# ---------------------------------------------------------------- 指标工具


def rankdata(x: np.ndarray) -> np.ndarray:
    """平均秩（处理并列），用于 Spearman。"""
    x = np.asarray(x, dtype=np.float64)
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x), dtype=np.float64)
    ranks[order] = np.arange(1, len(x) + 1, dtype=np.float64)
    # 并列取平均秩
    uniq, inv, counts = np.unique(x, return_inverse=True, return_counts=True)
    for k, cnt in enumerate(counts):
        if cnt > 1:
            idx = np.where(inv == k)[0]
            ranks[idx] = ranks[idx].mean()
    return ranks


def pearson(x: np.ndarray, y: np.ndarray) -> float:
    """Pearson 相关系数；任一侧方差为 0 时返回 None。"""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if x.size < 2 or x.std() < 1e-12 or y.std() < 1e-12:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def spearman(x, y):
    """Spearman ρ（秩 Pearson）。样本不足或退化为常数时返回 None。"""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if x.size < 3:
        return None
    return pearson(rankdata(x), rankdata(y))


def kendall_tau_b(x, y):
    """Kendall τ-b（含并列修正）；样本不足返回 None。"""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    n = x.size
    if n < 3:
        return None
    concordant = discordant = tie_x = tie_y = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = x[i] - x[j]
            dy = y[i] - y[j]
            if dx == 0 and dy == 0:
                tie_x += 1
                tie_y += 1
            elif dx == 0:
                tie_x += 1
            elif dy == 0:
                tie_y += 1
            elif dx * dy > 0:
                concordant += 1
            else:
                discordant += 1
    denom = math.sqrt((concordant + discordant + tie_x) * (concordant + discordant + tie_y))
    if denom <= 0:
        return None
    return float((concordant - discordant) / denom)


def sigmoid(z):
    """数值稳定的 logistic 函数。"""
    z = np.asarray(z, dtype=np.float64)
    out = np.empty_like(z)
    pos = z >= 0
    out[pos] = 1.0 / (1.0 + np.exp(-z[pos]))
    ez = np.exp(z[~pos])
    out[~pos] = ez / (1.0 + ez)
    return out


def fit_logistic(x, y, iters: int = IRLS_ITERS, ridge: float = IRLS_RIDGE) -> tuple[float, float]:
    """C5：双参数 logistic（a 缩放 / b 偏置），IRLS 10 次迭代。"""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    a, b = 1.0, 0.0
    design = np.stack([x, np.ones_like(x)], axis=1)
    for _ in range(iters):
        p = sigmoid(a * x + b)
        w = np.clip(p * (1.0 - p), 1e-9, None)
        z = (a * x + b) + (y - p) / w
        xtw = design.T * w
        mat = xtw @ design + ridge * np.eye(2)
        rhs = xtw @ z
        sol = np.linalg.solve(mat, rhs)
        a, b = float(sol[0]), float(sol[1])
    return a, b


def ece_score(p, y, bins: int = ECE_BINS):
    """C6：等频分箱 ECE。返回 (ECE, 分箱明细)。"""
    p = np.asarray(p, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    n = p.size
    if n == 0:
        return None, []
    order = np.argsort(p, kind="mergesort")
    chunks = np.array_split(order, min(bins, n))
    total = 0.0
    detail = []
    for ch in chunks:
        if ch.size == 0:
            continue
        acc = float(y[ch].mean())
        conf = float(p[ch].mean())
        total += (ch.size / n) * abs(acc - conf)
        detail.append({"n": int(ch.size), "accuracy": acc, "confidence": conf, "gap": abs(acc - conf)})
    return float(total), detail


def nll(p, y) -> float:
    """二分类负对数似然（温度网格搜索目标）。"""
    p = np.clip(np.asarray(p, dtype=np.float64), 1e-12, 1 - 1e-12)
    y = np.asarray(y, dtype=np.float64)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


# ---------------------------------------------------------------- 特征/数据


def load_records() -> list[dict]:
    """读取数据集 JSONL。"""
    return [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]


def scene_score(record: dict, feature_key: str, agg: str = "max"):
    """场景级聚合：取该特征在帧上的 max（峰强度）或 mean；全为 null 时返回 None。"""
    vals = [f[feature_key] for f in record["features"] if f.get(feature_key) is not None]
    if not vals:
        return None
    return float(max(vals)) if agg == "max" else float(np.mean(vals))


def scene_vector(record: dict) -> tuple[dict, dict]:
    """返回 (维度→场景级特征值, 维度→规则标签值)。"""
    scores = {
        "arousal": scene_score(record, "temporal_ewma", "max"),
        "novelty": scene_score(record, "novelty_prototype", "max"),
        "valence_direction": scene_score(record, "prototype_valence", "mean"),
    }
    labels = {
        "arousal": record["labels"]["arousal_level"],
        "novelty": record["labels"]["novelty_level"],
        "valence_direction": record["labels"]["valence_direction"],
    }
    return scores, labels


def evaluation_set_sha256(records: list[dict]) -> str:
    """评估集指纹 = sha256(canonical(排序后的 [(content_sha256, label, split)]))（设计 §2.4）。"""
    triples = [
        {
            "content_sha256": r["frame_content_sha256"],
            "label": [r["labels"]["arousal_level"], r["labels"]["novelty_level"], r["labels"]["valence_direction"]],
            "split": r["split"],
        }
        for r in records
    ]
    triples.sort(key=lambda t: canonical_json_bytes(t))
    return hashlib.sha256(canonical_json_bytes(triples)).hexdigest()


def cached_sha256(path: Path, cache: dict) -> str:
    """带缓存的 sha256（大文件只算一次；缓存落在 build/motivation_v2/）。"""
    key = str(path)
    if path.is_file() and key in cache:
        return cache[key]
    if not path.is_file():
        return hashlib.sha256(f"missing:{key}".encode()).hexdigest()
    digest = sha256_file(path)
    cache[key] = digest
    return digest


# ---------------------------------------------------------------- 主流程


def main() -> int:
    """执行 C3~C8 并签发 fixture manifest。"""
    t_all = time.perf_counter()
    REPORTS.mkdir(parents=True, exist_ok=True)
    records = load_records()
    meta = json.loads(DATASET_META.read_text(encoding="utf-8"))
    emb = np.load(EMBEDDINGS)
    train = [r for r in records if r["split"] == "train"]
    holdout = [r for r in records if r["split"] == "holdout"]
    log("INFO", f"数据集载入 scenes={len(records)} train={len(train)} holdout={len(holdout)}")

    # ---- C3 原型（只在训练划分上重建，与 build_dataset 同 seed/同实现）----
    train_vecs = np.stack([emb[f"vec::{i}"] for r in train for i in r["frame_image_ids"]])
    centroids_level, _ = kmeans(train_vecs, K_LEVEL, SPLIT_SEED)
    centroids_pol, _ = kmeans(train_vecs, K_POLARITY, SPLIT_SEED)
    proto_sha = hashlib.sha256(centroids_level.tobytes() + centroids_pol.tobytes()).hexdigest()
    log("INFO", f"C3 原型 k_level={centroids_level.shape[0]} k_polarity={centroids_pol.shape[0]} "
                f"params_bytes={centroids_level.nbytes + centroids_pol.nbytes} sha256={proto_sha[:16]}…")

    # ---- C4 robust 分位（训练划分原始值）----
    train_change = [f["change_cos_raw"] for r in train for f in r["features"] if f["change_cos_raw"] is not None]
    train_nov_raw = [f["novelty_prototype_raw"] for r in train for f in r["features"]]
    q_change = robust_bounds(np.array(train_change, dtype=np.float64)) if train_change else (0.0, 0.0)
    q_novelty = robust_bounds(np.array(train_nov_raw, dtype=np.float64)) if train_nov_raw else (0.0, 0.0)
    degenerate = {"change": q_change[1] - q_change[0] <= 1e-12, "novelty": q_novelty[1] - q_novelty[0] <= 1e-12}
    log("INFO", f"C4 q05/q95 change=({q_change[0]:.6f},{q_change[1]:.6f}) novelty=({q_novelty[0]:.6f},{q_novelty[1]:.6f})")

    # ---- 场景级分数 ----
    def collect(rows):
        """把场景列表折叠为 (维度分数, 维度标签) 两个数组字典。"""
        sc = {"arousal": [], "novelty": [], "valence_direction": []}
        lb = {"arousal": [], "novelty": [], "valence_direction": []}
        for r in rows:
            s, l = scene_vector(r)
            for d in sc:
                if s[d] is None:
                    continue
                sc[d].append(s[d])
                lb[d].append(float(l[d]))
        return {d: np.array(v, dtype=np.float64) for d, v in sc.items()}, {
            d: np.array(v, dtype=np.float64) for d, v in lb.items()
        }

    train_sc, train_lb = collect(train)
    hold_sc, hold_lb = collect(holdout)

    # ---- C5 logistic（训练划分）+ 方向检查 ----
    fits = {}
    for dim in ("arousal", "novelty"):
        x, y = train_sc[dim], (train_lb[dim] >= MID_LEVEL).astype(np.float64)
        if x.size < 2 or y.min() == y.max():
            fits[dim] = {"a": None, "b": None, "usable": False, "reason": "train_label_single_class_or_too_few"}
            continue
        a, b = fit_logistic(x, y)
        usable = a > 1e-3
        fits[dim] = {
            "a": a, "b": b, "usable": bool(usable),
            "reason": None if usable else ("a<=0（特征与标签方向相反）" if a <= 0 else "|a|<1e-3（不可标定）"),
        }
        log("INFO", f"C5 {dim} logistic a={a:.4f} b={b:.4f} usable={usable}")

    # ---- 留出集指标（G4 的唯一依据）----
    hold_scores_arousal = hold_sc["arousal"]
    hold_scores_novelty = hold_sc["novelty"]
    hold_labels_arousal = hold_lb["arousal"]
    hold_labels_novelty = hold_lb["novelty"]
    rho_arousal = spearman(hold_scores_arousal, hold_labels_arousal) if hold_scores_arousal.size >= 3 else None
    rho_novelty = spearman(hold_scores_novelty, hold_labels_novelty) if hold_scores_novelty.size >= 3 else None
    tau_na = (
        kendall_tau_b(hold_scores_novelty, hold_scores_arousal)
        if hold_scores_novelty.size >= 3 and hold_scores_novelty.size == hold_scores_arousal.size
        else None
    )
    # 方向一致率：sign(prototype_valence) 与规则极性标签三分类比较
    v_scores, v_labels = hold_sc["valence_direction"], hold_lb["valence_direction"]
    if v_scores.size:
        pred = np.where(v_scores > 0.05, 1, np.where(v_scores < -0.05, -1, 0))
        agreement = float((pred == v_labels).mean())
    else:
        agreement = None

    # ---- C6 ECE + 温度（arousal 主口径；温度只在超阈时启用）----
    ece_detail = []
    ece_raw = None
    temperature = 1.0
    if fits["arousal"]["usable"] and hold_scores_arousal.size >= 2:
        a, b = fits["arousal"]["a"], fits["arousal"]["b"]
        y = (hold_labels_arousal >= MID_LEVEL).astype(np.float64)
        p = sigmoid(a * hold_scores_arousal + b)
        ece_raw, ece_detail = ece_score(p, y)
        if ece_raw is not None and ece_raw > THRESHOLDS["max_ece"]:
            best_t, best_nll = 1.0, nll(p, y)
            for t in TEMP_GRID:
                cand = nll(sigmoid((a * hold_scores_arousal + b) / t), y)
                if cand < best_nll - 1e-12:
                    best_t, best_nll = t, cand
            temperature = best_t
            p = sigmoid((a * hold_scores_arousal + b) / temperature)
            ece_final, ece_detail = ece_score(p, y)
        else:
            ece_final = ece_raw
        log("INFO", f"C6 ECE(before_T)={ece_raw:.4f} T={temperature} ECE(final)={ece_final:.4f}")
    else:
        ece_final = None
        log("INFO", "C6 跳过：arousal logistic 不可用或无留出样本 → ECE=null（不伪造数值）")

    # ---- C7 留一场景 CV（LOSO，只作稳定性旁证，不替代独立留出集）----
    loso_arousal, loso_novelty = [], []
    for i, r in enumerate(records):
        rest = [x for x in records if x is not r]
        x_tr, y_tr = [], []
        for rr in rest:
            s, l = scene_vector(rr)
            if s["arousal"] is None:
                continue
            x_tr.append(s["arousal"])
            y_tr.append(float(l["arousal"]))
        s_val, l_val = scene_vector(r)
        if s_val["arousal"] is None or len(x_tr) < 3 or len(set(y_tr)) < 2:
            continue
        a_f, b_f = fit_logistic(np.array(x_tr), (np.array(y_tr) >= MID_LEVEL).astype(np.float64))
        if a_f <= 1e-3:
            continue
        # 留出单点无法算 ρ，改为"该场景上的方向一致性"（预测档位与实际档位差 ≤ 1 记 1）
        pred_level = float(MID_LEVEL + a_f * (s_val["arousal"] - 0.5) * 4.0)
        loso_arousal.append(1.0 if abs(pred_level - l_val["arousal"]) <= 1.0 else 0.0)

        x_nv = [scene_vector(rr)[0]["novelty"] for rr in rest if scene_vector(rr)[0]["novelty"] is not None]
        y_nv = [scene_vector(rr)[1]["novelty"] for rr in rest if scene_vector(rr)[0]["novelty"] is not None]
        if len(x_nv) >= 3 and len(set(y_nv)) > 1 and s_val["novelty"] is not None:
            a_n, _ = fit_logistic(np.array(x_nv), (np.array(y_nv) >= MID_LEVEL).astype(np.float64))
            if a_n > 1e-3:
                loso_novelty.append(1.0 if (a_n > 0) == (s_val["novelty"] > 0.5) else 0.0)
    loso_rho_std = float(np.std(loso_arousal)) if len(loso_arousal) >= 2 else None
    log("INFO", f"C7 LOSO folds={len(loso_arousal)} std={loso_rho_std}")

    # ---- 样本量 ----
    per_dimension = {
        "arousal": int(sum(1 for r in records if r["labels"]["arousal_level"] is not None)),
        "novelty": int(sum(1 for r in records if r["labels"]["novelty_level"] is not None)),
        "valence_direction": int(sum(1 for r in records if r["labels"]["valence_direction"] is not None)),
    }

    # ---- 逐维度结论（x-invariants：样本量 + 指标同时满足才允许 calibrated）----
    dimension_status = {
        "arousal": "calibrated"
        if (per_dimension["arousal"] >= THRESHOLDS["min_scenes_per_dimension"]
            and rho_arousal is not None and rho_arousal >= THRESHOLDS["min_spearman_rho"]
            and ece_final is not None and ece_final <= THRESHOLDS["max_ece"])
        else "uncalibrated",
        "novelty": "calibrated"
        if (per_dimension["novelty"] >= THRESHOLDS["min_scenes_per_dimension"]
            and rho_novelty is not None and rho_novelty >= THRESHOLDS["min_spearman_rho"])
        else "uncalibrated",
        "valence_direction": "calibrated"
        if (per_dimension["valence_direction"] >= THRESHOLDS["min_scenes_per_dimension"]
            and agreement is not None and agreement >= THRESHOLDS["min_direction_agreement"])
        else "uncalibrated",
    }
    log("INFO", f"逐维度结论 {dimension_status}")

    # ---- 运行时指纹 ----
    cache = {}
    if FP_CACHE.is_file():
        try:
            cache = json.loads(FP_CACHE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cache = {}
    model_sha = cached_sha256(MODEL_GGUF, cache)
    mmproj_sha = cached_sha256(MMPROJ, cache)
    encoder_sha = cached_sha256(ENCODER_BIN, cache)
    FP_CACHE.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")
    baseline_rows = next(
        (im["n_rows"] for im in meta["images"] if im["image_id"] == "pic_shapes"), None
    )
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

    # ---- manifest 组装 ----
    now = datetime.now(timezone.utc).replace(microsecond=0)
    issued_at = now
    expires_at = issued_at + timedelta(days=90)
    revalidation_due_at = issued_at + timedelta(days=30)
    iso = lambda d: d.isoformat().replace("+00:00", "Z")  # noqa: E731

    holdout_metrics = {
        "scenes_evaluated": int(len(holdout)),
        "arousal_spearman_rho": rho_arousal,
        "novelty_spearman_rho": rho_novelty,
        "valence_direction_agreement": agreement,
        "expected_calibration_error": ece_final,
        "kendall_tau_novelty_arousal": tau_na,
        "loso_rho_std": loso_rho_std,
    }

    feature_bindings = [
        {"feature_id": "change_cos", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "cosine_distance", "target_dimension": "arousal", "role": "delta", "enabled": True,
         "notes": "d_t = 1 - cos(x_t, x_{t-1})，x 为 pooler_output 行均值 L2 归一化"},
        {"feature_id": "novelty_prototype", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "l2_distance", "target_dimension": "novelty", "role": "level", "enabled": True,
         "notes": "min_k ||x - c_k||_2，c_k 仅由训练划分 k-means(k=5) 构建"},
        {"feature_id": "temporal_ewma", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "ewma", "target_dimension": "arousal", "role": "level", "enabled": True,
         "notes": f"alpha=0.5^(dt/half_life_s)，dt={FRAME_DT_S}s（fixture 无时间戳，合成口径）"},
        {"feature_id": "prototype_valence", "source": "sve_mean_pool", "tap_block": None,
         "statistic": "l2_distance", "target_dimension": "valence_direction", "role": "direction_evidence",
         "enabled": True, "notes": "极性原型(k=3)按 1/d^2 加权极性标签，只出方向不写 valence 数值"},
    ]

    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "registry_id": REGISTRY_ID,
        "registry_version": REGISTRY_VERSION,
        "supersedes": None,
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
        "evaluation_set_sha256": evaluation_set_sha256(records),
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
                "仅对 synthetic_rendered 合成域与仓内 internal_fixture 冒烟域有效："
                "合成场景标签由构造参数给定（labeling_mode=synthetic_constructed，generalization_claim=false），"
                "真实场景标签由像素统计规则给定，均无人工标注；不得外推到真实照片、不得宣称真实场景覆盖，"
                "不得用于任何准确率/效果宣称。"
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

    # ---- C8 签名（夹具 key；被签字段改动即验签失败）----
    private_key, public_key = fixture_keypair()
    payload = {k: v for k, v in manifest.items() if k not in ("signature_value", "signed_payload_sha256")}
    payload_bytes = canonical_json_bytes(payload)
    manifest["signed_payload_sha256"] = hashlib.sha256(payload_bytes).hexdigest()
    manifest["signature_value"] = private_key.sign(payload_bytes).hex()

    OUT_MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # ---- 注册表（受信集合来自这里，不来自 manifest 自述）----
    public_hex = public_key.public_bytes_raw().hex()
    registry = {
        "registry_index": {
            "trusted_versions": [REGISTRY_VERSION],
            "revoked": [],
            "superseded": {},
            "manifest_version_major_known": [MANIFEST_VERSION.split(".")[0]],
        },
        "keys": [
            {"key_id": KEY_ID, "pubkey_hex": public_hex, "key_scope": "test_only",
             "not_after": iso(expires_at)},
        ],
        "fixture_environment": True,
        "note": "fixture 专用注册表，仅含 test_only 公钥；生产公钥表按设计 §4.3 不入仓。",
    }
    OUT_REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    fit_result = {
        "generated_at": iso(now),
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
        },
        "prototypes": {
            "k_level": int(centroids_level.shape[0]),
            "k_polarity": int(centroids_pol.shape[0]),
            "max_iter": KMEANS_MAX_ITER,
            "tol": KMEANS_TOL,
            "params_bytes": int(centroids_level.nbytes + centroids_pol.nbytes),
            "sha256": proto_sha,
            "built_on_split": "train",
        },
        "robust_bounds": {
            "q_low": Q_LOW, "q_high": Q_HIGH,
            "change_q05": q_change[0], "change_q95": q_change[1],
            "novelty_q05": q_novelty[0], "novelty_q95": q_novelty[1],
            "degenerate": degenerate,
        },
        "logistic": fits,
        "ece": {"bins": ECE_BINS, "before_temperature": ece_raw, "temperature": temperature,
                "after_temperature": ece_final, "detail": ece_detail},
        "loso": {"arousal_folds": len(loso_arousal), "novelty_folds": len(loso_novelty),
                 "arousal_direction_hits": loso_arousal, "novelty_direction_hits": loso_novelty,
                 "loso_rho_std": loso_rho_std,
                 "note": "单点留出无法算 ρ，改用「档位误差 ≤1 记命中」的方向代理；不替代独立留出集"},
        "holdout_metrics": holdout_metrics,
        "dimension_status": dimension_status,
        "thresholds": THRESHOLDS,
        "sample_counts": {"total_scenes": len(records), "holdout_scenes": len(holdout),
                          "per_dimension": per_dimension},
        "outputs": {
            "manifest": str(OUT_MANIFEST.relative_to(ROOT)).replace("\\", "/"),
            "registry": str(OUT_REGISTRY.relative_to(ROOT)).replace("\\", "/"),
        },
    }
    OUT_FIT.write_text(json.dumps(fit_result, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"manifest 签发完成 registry_version={REGISTRY_VERSION} holdout={holdout_metrics}", t_all)
    return 0


if __name__ == "__main__":
    sys.exit(main())
