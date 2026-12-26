#!/usr/bin/env python3
"""T4-106: 全量 106 情绪方向几何诊断 + 106 选 1 留出分类诊断.

仅使用 numpy + 标准库，确定性计算（无随机、无训练）。

输入
----
  data/generated/emotion171/directions.npz
      directions[106, 2048] / words / slots / mu_word / mu_global（T3 run1 W4A16 全量方向）
  data/generated/emotion171/catalog.json
      dir_id / label_zh / category / valence / arousal / dir_slot
  data/generated/emotion171/w4a16_story_vectors_127200.npz
      vectors[127199, 2048] / story_ids / words / topic_index（run1 逐篇向量）
  data/generated/emotion171/directions_100perword.npz（可选对照：100 篇/词旧方向）

方法
----
  几何诊断（不涉及分类标签泄漏）：
    1. 106×106 方向两两余弦：mean/median/min/max + 最相近 10 对 / 最反向 10 对
    2. 方向矩阵 SVD 奇异谱：前 10 奇异值、累计能量、90% 能量所需维数（有效秩）
    3. PCA（中心化 + SVD）：PC1–PC5 解释方差、与 catalog valence/arousal 的 Pearson/Spearman
    4. 按 category 分组：类内平均 cos vs 类间平均 cos + 类别质心关系
  106 选 1 留出分类：
    防泄漏切分（按 topic_index）：
        train = topic 0..79（每词约 960 篇）
        test  = topic 80..99（每词约 240 篇；guilty 缺 1 篇 test -> 239）
    在 train 上重算：
        mu_word_train(w) = train 中该词向量均值
        mu_global_train  = 106 个 mu_word_train 的等权均值
        dirs_train(w)    = normalize(mu_word_train(w) - mu_global_train)
    对 test 故事按旧 validate_12way.py 同口径打三分：
        raw_cos      = cos(x, dirs_train)
        centered_cos = cos(x - mu_global_train, dirs_train)
        euclid_mu    = -||x - mu_word_train||^2（最近质心欧氏）
    基线 = 1/106 ≈ 0.009434；输出 micro / macro 准确率、逐词准确率、混淆摘要。

输出
----
  data/reports/motivation_v2/emotion171_pca_106.json

示例
----
  python t4_full_geometry.py
  python t4_full_geometry.py --directions ... --out-json ...
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
DEFAULT_DIRECTIONS = REPO_ROOT / "data" / "generated" / "emotion171" / "directions.npz"
DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_STORY_VECTORS = REPO_ROOT / "data" / "generated" / "emotion171" / "w4a16_story_vectors_127200.npz"
DEFAULT_LEGACY_DIR = REPO_ROOT / "data" / "generated" / "emotion171" / "directions_100perword.npz"
DEFAULT_OUT_JSON = REPO_ROOT / "data" / "reports" / "motivation_v2" / "emotion171_pca_106.json"

N_WORDS = 106
BASELINE = 1.0 / N_WORDS
TRAIN_TOPICS = (0, 79)  # 闭区间
TEST_TOPICS = (80, 99)  # 闭区间
CHUNK = 4096
T0 = time.time()


def log(level: str, msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} ({time.time() - T0:.1f}s)", flush=True)


def unit(x):
    """按最后一维做 L2 归一化。"""
    import numpy as np

    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def pearson(x, y):
    """Pearson 相关；样本不足或方差为 0 时返回 None。"""
    import numpy as np

    x, y = np.asarray(x, "float64"), np.asarray(y, "float64")
    if x.size < 3 or x.std() == 0 or y.std() == 0:
        return None
    return round(float(np.corrcoef(x, y)[0, 1]), 4)


def spearman(x, y):
    """Spearman 秩相关（对秩做 Pearson）。"""
    import numpy as np

    x, y = np.asarray(x, "float64"), np.asarray(y, "float64")
    if x.size < 3 or x.std() == 0 or y.std() == 0:
        return None
    rx = np.argsort(np.argsort(x, kind="stable"), kind="stable").astype("float64")
    ry = np.argsort(np.argsort(y, kind="stable"), kind="stable").astype("float64")
    return pearson(rx, ry)


def wilson_ci(k: int, n: int, z: float = 1.96):
    """二项比例的 Wilson 95% 置信区间。"""
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(center - half, 4), round(center + half, 4)]


def geometry_diagnostics(dirs, word_list, slots, catalog):
    """方向几何：两两余弦、奇异谱、PCA、类别分组。"""
    import numpy as np

    k = len(word_list)
    # ---- 两两余弦
    sim = dirs @ dirs.T
    iu = np.triu_indices(k, k=1)
    off = sim[iu]
    pairs = []
    for i, j in zip(*iu):
        pairs.append({
            "a": word_list[i], "a_slot": int(slots[i]),
            "b": word_list[j], "b_slot": int(slots[j]),
            "cos": round(float(sim[i, j]), 6),
        })
    most_similar = sorted(pairs, key=lambda d: (-d["cos"], d["a"], d["b"]))[:10]
    most_opposite = sorted(pairs, key=lambda d: (d["cos"], d["a"], d["b"]))[:10]
    pairwise = {
        "n_pairs": int(off.size),
        "mean": round(float(off.mean()), 6),
        "median": round(float(np.median(off)), 6),
        "std": round(float(off.std()), 6),
        "min": round(float(off.min()), 6),
        "max": round(float(off.max()), 6),
        "n_pairs_abs_gt_0_5": int((np.abs(off) > 0.5).sum()),
        "n_pairs_gt_0_5": int((off > 0.5).sum()),
        "n_pairs_abs_gt_0_3": int((np.abs(off) > 0.3).sum()),
        "top10_similar": most_similar,
        "top10_opposite": most_opposite,
        "diag_note": "对角线固定为 1，统计量仅取上三角 i<j（n=5565）",
    }
    log("INFO", f"两两余弦: mean={pairwise['mean']:.4f} median={pairwise['median']:.4f} "
               f"min={pairwise['min']:.4f} max={pairwise['max']:.4f}")

    # ---- 奇异谱（未中心化方向矩阵）
    s_raw = np.linalg.svd(dirs, compute_uv=False)
    e_raw = (s_raw ** 2) / float((s_raw ** 2).sum())
    cum_raw = np.cumsum(e_raw)
    dim90 = int(np.searchsorted(cum_raw, 0.90 - 1e-12) + 1)
    dim50 = int(np.searchsorted(cum_raw, 0.50 - 1e-12) + 1)
    spectrum = {
        "matrix": "directions[106, 2048]（行单位范数，未中心化）",
        "singular_values_top10": [round(float(v), 4) for v in s_raw[:10]],
        "energy_ratio_top10": [round(float(v), 6) for v in e_raw[:10]],
        "cumulative_energy_top10": [round(float(v), 6) for v in cum_raw[:10]],
        "dims_for_90pct_energy": dim90,
        "dims_for_50pct_energy": dim50,
        "n_singular_values": int(s_raw.size),
        "energy_90pct_note": "最小 k 使前 k 个奇异值能量占比累计 >= 0.90（有效秩口径）",
    }
    log("INFO", f"奇异谱: s1={s_raw[0]:.3f} dims_50%={dim50} dims_90%={dim90}")

    # ---- PCA（中心化后 SVD，与旧 pca_geometry.py 同口径）
    centered = dirs - dirs.mean(axis=0, keepdims=True)
    u, s, _vt = np.linalg.svd(centered, full_matrices=False)
    scores = u * s
    ev = (s ** 2) / float((s ** 2).sum())
    val = np.array([catalog.get(w, {}).get("valence", np.nan) for w in word_list], dtype="float64")
    aro = np.array([catalog.get(w, {}).get("arousal", np.nan) for w in word_list], dtype="float64")
    has = np.isfinite(val) & np.isfinite(aro)
    correlations = {}
    for j in range(5):
        name = f"pc{j + 1}"
        correlations[name] = {
            "pearson_vs_valence": pearson(scores[has, j], val[has]),
            "spearman_vs_valence": spearman(scores[has, j], val[has]),
            "pearson_vs_arousal": pearson(scores[has, j], aro[has]),
            "spearman_vs_arousal": spearman(scores[has, j], aro[has]),
            "abs_r_valence": round(abs(pearson(scores[has, j], val[has]) or 0.0), 4),
            "abs_r_arousal": round(abs(pearson(scores[has, j], aro[has]) or 0.0), 4),
        }
    pca = {
        "method": "中心化后 SVD；scores = U * S；explained = S^2 / sum(S^2)（与旧 pca_geometry.py 同口径）",
        "explained_variance_ratio_top5": [round(float(v), 6) for v in ev[:5]],
        "cumulative_top5": round(float(ev[:5].sum()), 6),
        "cumulative_top2": round(float(ev[:2].sum()), 6),
        "n_pc_nonzero": int((s > 1e-9).sum()),
        "correlations": correlations,
        "sign_note": "主成分符号任意，只有 |corr| 可解释",
        "paper_expectation": "PC1≈valence、PC2≈arousal；与旧 pca_geometry.py 同判据：|r(PC1,valence)|>=0.6 且 |r(PC2,arousal)|>=0.6",
        "meets_paper_geometry": bool(
            correlations["pc1"]["abs_r_valence"] >= 0.6
            and correlations["pc2"]["abs_r_arousal"] >= 0.6
        ),
        "coordinate_confound": {
            "n_with_coords": int(has.sum()),
            "pearson_valence_arousal": pearson(val[has], aro[has]),
            "spearman_valence_arousal": spearman(val[has], aro[has]),
            "note": "catalog valence/arousal 为 draft 人工先验；相关系数衡量与先验的一致性",
        },
        "legacy_12_reference": {
            "note": "旧 12 词 BF16 结果（directions_12.npz），仅对照不重算",
            "pc1_explained": 0.189,
            "pc2_explained": 0.1737,
            "cumulative_top2": 0.3627,
            "pc1_pearson_valence": -0.4988,
            "pc1_pearson_arousal": -0.3788,
            "pc2_pearson_valence": -0.719,
            "pc2_pearson_arousal": 0.7301,
        },
        "points": [
            {
                "word": w,
                "slot": int(slots[i]),
                "category": catalog.get(w, {}).get("category"),
                "valence": None if not np.isfinite(val[i]) else float(val[i]),
                "arousal": None if not np.isfinite(aro[i]) else float(aro[i]),
                "pc1": round(float(scores[i, 0]), 5),
                "pc2": round(float(scores[i, 1]), 5),
                "pc3": round(float(scores[i, 2]), 5),
                "pc4": round(float(scores[i, 3]), 5),
                "pc5": round(float(scores[i, 4]), 5),
            }
            for i, w in enumerate(word_list)
        ],
    }
    log("INFO", f"PCA: PC1={ev[0]:.4f} PC2={ev[1]:.4f} PC3={ev[2]:.4f} PC4={ev[3]:.4f} "
               f"PC5={ev[4]:.4f} cum5={ev[:5].sum():.4f}")
    log("INFO", f"PCA corr PC1: {correlations['pc1']}")
    log("INFO", f"PCA corr PC2: {correlations['pc2']}")

    # ---- 按 category 分组
    cats = [catalog.get(w, {}).get("category") for w in word_list]
    cat_names = []
    for c in cats:
        if c not in cat_names:
            cat_names.append(c)
    within_vals, between_vals = [], []
    for i, j in zip(*iu):
        if cats[i] == cats[j]:
            within_vals.append(float(sim[i, j]))
        else:
            between_vals.append(float(sim[i, j]))
    within_arr = np.array(within_vals, dtype="float64")
    between_arr = np.array(between_vals, dtype="float64")

    centroids = {}
    cat_index = {c: i for i, c in enumerate(cat_names)}
    for c in cat_names:
        idx = [i for i, x in enumerate(cats) if x == c]
        cdir = dirs[idx].mean(axis=0)
        centroids[c] = {
            "n_members": len(idx),
            "members": [word_list[i] for i in idx],
            "centroid_vec": cdir,
        }
    cent_names = cat_names
    cent_mat = np.zeros((len(cent_names), len(cent_names)), dtype="float64")
    for a in range(len(cent_names)):
        for b in range(len(cent_names)):
            va = centroids[cent_names[a]]["centroid_vec"]
            vb = centroids[cent_names[b]]["centroid_vec"]
            cent_mat[a, b] = float(unit(va) @ unit(vb))
    cent_pairs = []
    for a in range(len(cent_names)):
        for b in range(a + 1, len(cent_names)):
            cent_pairs.append({
                "a": cent_names[a], "b": cent_names[b],
                "cos": round(float(cent_mat[a, b]), 6),
            })
    cent_off = np.array([p["cos"] for p in cent_pairs], dtype="float64")
    per_category = []
    for c in cat_names:
        idx_c = [i for i, x in enumerate(cats) if x == c]
        idx_o = [i for i, x in enumerate(cats) if x != c]
        if len(idx_c) >= 2:
            sub = sim[np.ix_(idx_c, idx_c)]
            sub_off = sub[np.triu_indices(len(idx_c), k=1)]
            wmean = round(float(sub_off.mean()), 6)
        else:
            wmean = None
        if idx_o:
            sub_b = sim[np.ix_(idx_c, idx_o)]
            bmean = round(float(sub_b.mean()), 6)
        else:
            bmean = None
        per_category.append({
            "category": c,
            "n_members": len(idx_c),
            "within_mean_cos": wmean,
            "between_mean_cos": bmean,
        })
    category = {
        "categories": cat_names,
        "n_within_pairs": int(within_arr.size),
        "n_between_pairs": int(between_arr.size),
        "within_mean_cos": round(float(within_arr.mean()), 6) if within_arr.size else None,
        "within_median_cos": round(float(np.median(within_arr)), 6) if within_arr.size else None,
        "between_mean_cos": round(float(between_arr.mean()), 6) if between_arr.size else None,
        "between_median_cos": round(float(np.median(between_arr)), 6) if between_arr.size else None,
        "within_minus_between": round(float(within_arr.mean() - between_arr.mean()), 6)
        if within_arr.size and between_arr.size else None,
        "per_category": per_category,
        "centroid_pairwise_cos_mean": round(float(cent_off.mean()), 6) if cent_off.size else None,
        "centroid_pairwise_cos_min": round(float(cent_off.min()), 6) if cent_off.size else None,
        "centroid_pairwise_cos_max": round(float(cent_off.max()), 6) if cent_off.size else None,
        "centroid_cos_matrix": {
            "order": cent_names,
            "matrix": [[round(float(v), 4) for v in row] for row in cent_mat],
        },
        "centroid_top10_similar_pairs": sorted(cent_pairs, key=lambda d: -d["cos"])[:10],
        "centroid_top10_opposite_pairs": sorted(cent_pairs, key=lambda d: d["cos"])[:10],
    }
    log("INFO", f"category: within_mean={category['within_mean_cos']} "
               f"between_mean={category['between_mean_cos']} "
               f"centroid_cos_mean={category['centroid_pairwise_cos_mean']}")
    return pairwise, spectrum, pca, category


def classification_diagnostics(dirs_full, word_list, catalog, story_npz, legacy_npz):
    """106 选 1 留出分类（按 topic_index 切分，train 重算方向）。"""
    import numpy as np

    z = np.load(story_npz, allow_pickle=True)
    vectors = z["vectors"]            # float32 [N, 2048]
    words = np.array([str(w) for w in z["words"]])
    topics = z["topic_index"].astype("int32")
    story_ids = z["story_ids"]
    log("INFO", f"载入逐篇向量 shape={vectors.shape} dtype={vectors.dtype} "
               f"topics=[{int(topics.min())},{int(topics.max())}]")

    word_idx = {w: i for i, w in enumerate(word_list)}
    unknown = sorted(set(words.tolist()) - set(word_list))
    if unknown:
        raise SystemExit(f"story words 不在 directions.npz words 中: {unknown[:5]}")
    missing = sorted(set(word_list) - set(words.tolist()))
    if missing:
        raise SystemExit(f"directions.npz 中的词没有故事向量: {missing[:5]}")

    train_mask = (topics >= TRAIN_TOPICS[0]) & (topics <= TRAIN_TOPICS[1])
    test_mask = (topics >= TEST_TOPICS[0]) & (topics <= TEST_TOPICS[1])
    n_train, n_test = int(train_mask.sum()), int(test_mask.sum())
    log("INFO", f"切分口径: 按 topic_index，train={TRAIN_TOPICS[0]}..{TRAIN_TOPICS[1]} "
               f"n={n_train}，test={TEST_TOPICS[0]}..{TEST_TOPICS[1]} n={n_test}")

    # ---- 在 train 上重算 mu_word / mu_global / dirs
    mu_word = np.zeros((N_WORDS, vectors.shape[1]), dtype="float64")
    per_word_counts = {}
    for i, w in enumerate(word_list):
        rows = train_mask & (words == w)
        n_w = int(rows.sum())
        per_word_counts[w] = {"n_train": n_w}
        if n_w == 0:
            raise SystemExit(f"词 {w} 在 train 中无样本")
        mu_word[i] = vectors[rows].mean(axis=0, dtype="float64")
    mu_global = mu_word.mean(axis=0)  # 106 词等权
    dirs_train = unit(mu_word - mu_global)

    # 校验：train 重算方向 vs 保存的 directions.npz（后者含 test 主题）
    cos_train_full = dirs_train @ dirs_full.T
    diag_cos = np.diag(cos_train_full)
    dir_train_vs_full = {
        "mean": round(float(diag_cos.mean()), 6),
        "min": round(float(diag_cos.min()), 6),
        "max": round(float(diag_cos.max()), 6),
        "worst_word": word_list[int(np.argmin(diag_cos))],
        "note": "train(topic 0..79) 重算方向 vs directions.npz 全量方向（含 test 主题）的逐词余弦",
    }

    # 切分计数（逐词）
    test_words = words[test_mask]
    true_idx = np.array([word_idx[w] for w in test_words], dtype="int32")
    test_topic_counts = Counter(topics[test_mask].tolist())
    test_ids = [str(s) for s in story_ids[test_mask]]
    test_n_topics = len(test_topic_counts)
    for w in word_list:
        per_word_counts[w]["n_test"] = int((test_words == w).sum())

    # ---- 对 test 打分（chunked float64 矩阵乘，避免大内存）
    X = vectors[test_mask]  # float32 [n_test, 2048]
    dirs_t = dirs_train.astype("float64")
    mu_w = mu_word
    mu_g = mu_global
    mu_norm2 = (mu_w ** 2).sum(axis=1)
    n_test_actual = X.shape[0]
    S_raw = np.empty((n_test_actual, N_WORDS), dtype="float64")
    S_cen = np.empty((n_test_actual, N_WORDS), dtype="float64")
    S_euc = np.empty((n_test_actual, N_WORDS), dtype="float64")
    for st in range(0, n_test_actual, CHUNK):
        en = min(st + CHUNK, n_test_actual)
        xb = X[st:en].astype("float64")
        S_raw[st:en] = unit(xb) @ dirs_t.T
        S_cen[st:en] = unit(xb - mu_g) @ dirs_t.T
        # -||x - mu||^2；argmax 等价于 argmax(2 x·mu - ||mu||^2)
        S_euc[st:en] = (xb @ mu_w.T) * 2.0 - mu_norm2[None, :]
    log("INFO", f"test 打分完成: n={n_test_actual} dims={X.shape[1]} 三口径")

    scores_by_rule = {"raw_cos": S_raw, "centered_cos": S_cen, "euclid_mu": S_euc}
    rule_roles = {
        "raw_cos": ("Round 0", "原始向量与 train 方向余弦（与旧脚本同口径）"),
        "centered_cos": ("Round 1", "减 train 全局均值后与 train 方向余弦（与旧脚本同口径）"),
        "euclid_mu": ("Round 2", "到 train 词均值的欧氏最近质心（与旧脚本同口径）"),
    }
    labels_zh = {w: catalog.get(w, {}).get("label_zh") for w in word_list}
    categories = {w: catalog.get(w, {}).get("category") for w in word_list}

    def eval_scores(scores, true_idx_local, word_list_local, tag):
        """计算 micro/macro、逐词准确率、混淆摘要。"""
        pred = scores.argmax(axis=1)
        correct = pred == true_idx_local
        n = int(true_idx_local.size)
        n_correct = int(correct.sum())
        micro = n_correct / n if n else None
        per_word = {}
        per_word_acc = []
        for wi, w in enumerate(word_list_local):
            mask = true_idx_local == wi
            support = int(mask.sum())
            nc = int(correct[mask].sum())
            acc = round(nc / support, 4) if support else None
            per_word[w] = {
                "label_zh": labels_zh.get(w),
                "category": categories.get(w),
                "n_test": support,
                "n_correct": nc,
                "accuracy": acc,
            }
            if support:
                per_word_acc.append((w, acc, support))
        macro = round(float(np.mean([a for _, a, _ in per_word_acc])), 6) if per_word_acc else None
        # 混淆对（真实 != 预测）
        conf = Counter()
        for t, p in zip(true_idx_local.tolist(), pred.tolist()):
            if t != p:
                conf[(t, p)] += 1
        top_conf = [
            {
                "true": word_list_local[t], "pred": word_list_local[p],
                "label_true_zh": labels_zh.get(word_list_local[t]),
                "label_pred_zh": labels_zh.get(word_list_local[p]),
                "count": int(c),
            }
            for (t, p), c in sorted(conf.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        ]
        col_counts = Counter(pred.tolist())
        top_pred_labels = [
            {"word": word_list_local[p], "label_zh": labels_zh.get(word_list_local[p]),
             "n_predicted": int(c)}
            for p, c in sorted(col_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        ]
        by_acc = sorted(per_word_acc, key=lambda t: (-t[1], t[0]))
        best10 = [{"word": w, "label_zh": labels_zh.get(w), "accuracy": a, "n_test": s}
                  for w, a, s in by_acc[:10]]
        worst10 = [{"word": w, "label_zh": labels_zh.get(w), "accuracy": a, "n_test": s}
                   for w, a, s in sorted(per_word_acc, key=lambda t: (t[1], t[0]))[:10]]
        return {
            "tag": tag,
            "micro_accuracy": round(float(micro), 6),
            "macro_accuracy": macro,
            "n_correct": n_correct,
            "n_test": n,
            "random_baseline": round(BASELINE, 6),
            "micro_wilson_95ci": wilson_ci(n_correct, n),
            "above_baseline": bool(micro > BASELINE),
            "per_word_top10_highest": best10,
            "per_word_top10_lowest": worst10,
            "confusion_top10_pairs": top_conf,
            "most_predicted_labels_top10": top_pred_labels,
            "most_predicted_label_share": round(float(max(col_counts.values()) / n), 4) if col_counts else None,
            "n_distinct_predicted_labels": len(col_counts),
        }, per_word

    rules_out = {}
    for rule, S in scores_by_rule.items():
        label, desc = rule_roles[rule]
        stats, _pw = eval_scores(S, true_idx, word_list, rule)
        stats["round"] = label
        stats["description"] = desc
        rules_out[rule] = stats
        log("INFO", f"{label} {rule}: micro={stats['micro_accuracy']:.4f} "
                   f"macro={stats['macro_accuracy']:.4f} ({stats['n_correct']}/{stats['n_test']}) "
                   f"baseline={BASELINE:.4f}")

    # 逐词三口径表
    per_word_table = {}
    preds = {r: scores_by_rule[r].argmax(axis=1) for r in scores_by_rule}
    for wi, w in enumerate(word_list):
        mask = true_idx == wi
        support = int(mask.sum())
        row = {
            "label_zh": labels_zh.get(w),
            "category": categories.get(w),
            "n_test": support,
        }
        for r in scores_by_rule:
            nc = int((preds[r][mask] == wi).sum())
            row[r] = {
                "n_correct": nc,
                "accuracy": round(nc / support, 4) if support else None,
            }
        per_word_table[w] = row

    # ---- 可选对照：100 篇/词旧方向（directions_100perword.npz）
    legacy_out = {
        "included": False,
        "reason": "unavailable",
    }
    legacy_path = Path(legacy_npz)
    if legacy_path.is_file():
        lz = np.load(legacy_path, allow_pickle=True)
        lwords = [str(w) for w in lz["words"]]
        ldirs = lz["directions"].astype("float64")
        lmu = lz["mu_word"].astype("float64")
        lmg = lz["mu_global"].astype("float64")
        lmap = {w: i for i, w in enumerate(lwords)}
        idx_align = np.array([lmap[w] for w in word_list], dtype="int32")
        ldirs = ldirs[idx_align]
        lmu = lmu[idx_align]
        lmg_norm = lmg
        lcos = np.diag(dirs_full @ ldirs.T)
        # 用旧方向对同一 test 集打 raw_cos / centered_cos / euclid_mu
        lmu_n2 = (lmu ** 2).sum(axis=1)
        LS_raw = np.empty((n_test_actual, N_WORDS), dtype="float64")
        LS_cen = np.empty((n_test_actual, N_WORDS), dtype="float64")
        LS_euc = np.empty((n_test_actual, N_WORDS), dtype="float64")
        for st in range(0, n_test_actual, CHUNK):
            en = min(st + CHUNK, n_test_actual)
            xb = X[st:en].astype("float64")
            LS_raw[st:en] = unit(xb) @ ldirs.T
            LS_cen[st:en] = unit(xb - lmg_norm) @ ldirs.T
            LS_euc[st:en] = (xb @ lmu.T) * 2.0 - lmu_n2[None, :]
        legacy_rules = {}
        for r, S in (("raw_cos", LS_raw), ("centered_cos", LS_cen), ("euclid_mu", LS_euc)):
            st_r, _ = eval_scores(S, true_idx, word_list, f"legacy100_{r}")
            legacy_rules[r] = {
                "micro_accuracy": st_r["micro_accuracy"],
                "macro_accuracy": st_r["macro_accuracy"],
                "n_correct": st_r["n_correct"],
                "n_test": st_r["n_test"],
            }
        legacy_out = {
            "included": True,
            "npz": str(legacy_path),
            "provenance": "directions_100perword.npz：106 词 × 100 主题各取 1 篇（每词每 topic 取排序首篇）构建",
            "direction_cos_full_vs_100perword": {
                "mean": round(float(lcos.mean()), 6),
                "min": round(float(lcos.min()), 6),
                "max": round(float(lcos.max()), 6),
                "worst_word": word_list[int(np.argmin(lcos))],
            },
            "test_classification_with_100perword_dirs": legacy_rules,
            "leakage_caveat": "100 篇/词方向每词每 topic 取 1 篇，覆盖 topic 80..99（即 test 主题每词有 1/12 篇进入旧方向），"
                              "对本次 test 存在轻度主题重叠，结果仅作稳定性/量级对照，不是无泄漏成绩",
        }
        log("INFO", f"100perword 对照: dir_cos mean={legacy_out['direction_cos_full_vs_100perword']['mean']:.4f} "
                   f"min={legacy_out['direction_cos_full_vs_100perword']['min']:.4f} "
                   f"centered_cos micro={legacy_rules['centered_cos']['micro_accuracy']:.4f}")

    protocol = {
        "split_key": "topic_index（故事主题编号，0..99）",
        "train_topics_inclusive": list(TRAIN_TOPICS),
        "test_topics_inclusive": list(TEST_TOPICS),
        "n_train_stories": n_train,
        "n_test_stories": n_test,
        "n_test_topics": int(test_n_topics),
        "per_word_train_min": min(v["n_train"] for v in per_word_counts.values()),
        "per_word_train_max": max(v["n_train"] for v in per_word_counts.values()),
        "per_word_test_min": min(v["n_test"] for v in per_word_counts.values()),
        "per_word_test_max": max(v["n_test"] for v in per_word_counts.values()),
        "missing_test_story": "guilty_t080_s01（缺失于 T3 提取，47 tokens < token_start=50）→ guilty test n=239（其余 105 词各 240）",
        "mu_word_formula": "mu_word_train(w) = mean over train(topic 0..79) stories of word w",
        "mu_global_formula": "mu_global_train = unweighted mean of 106 mu_word_train",
        "direction_formula": "dirs_train(w) = normalize(mu_word_train(w) - mu_global_train)",
        "rules_formula": {
            "raw_cos": "cos(x_test, dirs_train(w))",
            "centered_cos": "cos(x_test - mu_global_train, dirs_train(w))",
            "euclid_mu": "-||x_test - mu_word_train(w)||^2",
        },
        "baseline": round(BASELINE, 6),
        "per_word_counts": per_word_counts,
        "dir_train_vs_full_cos": dir_train_vs_full,
        "legacy_100perword_comparison": legacy_out,
    }
    return protocol, rules_out, per_word_table


def main() -> int:
    """执行 106 词全量几何与分类诊断并写出 JSON 报告。"""
    ap = argparse.ArgumentParser(description="T4-106 全量几何与 106 选 1 分类诊断")
    ap.add_argument("--directions", type=Path, default=DEFAULT_DIRECTIONS)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--story-vectors", type=Path, default=DEFAULT_STORY_VECTORS)
    ap.add_argument("--legacy-dir-npz", type=Path, default=DEFAULT_LEGACY_DIR)
    ap.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    ap.add_argument("--geometry-only", action="store_true", help="只做几何诊断，跳过分类（节省时间）")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    import numpy as np

    command = "python " + " ".join(sys.argv)
    for p in (args.directions, args.catalog):
        if not p.is_file():
            log("ERROR", f"缺少输入 {p}")
            return 2
    if not args.geometry_only and not args.story_vectors.is_file():
        log("ERROR", f"缺少输入 {args.story_vectors}")
        return 2

    z = np.load(args.directions, allow_pickle=True)
    dirs = z["directions"].astype("float64")
    word_list = [str(w) for w in z["words"]]
    slots = z["slots"].astype("int32")
    layer = int(z["layer"][0])
    token_start = int(z["token_start"][0])
    norms = np.linalg.norm(dirs, axis=1)
    nan_count = int(np.isnan(dirs).sum())
    inf_count = int(np.isinf(dirs).sum())
    log("INFO", f"载入 directions shape={dirs.shape} layer={layer} token_start={token_start} "
               f"norm=[{norms.min():.6f},{norms.max():.6f}] nan={nan_count} inf={inf_count}")
    if dirs.shape[0] != N_WORDS:
        log("ERROR", f"directions 行数 {dirs.shape[0]} != {N_WORDS}")
        return 2
    if nan_count or inf_count:
        log("ERROR", "directions 含 NaN/Inf")
        return 2

    catalog_full = json.loads(args.catalog.read_text(encoding="utf-8"))
    catalog = {d["dir_id"]: d for d in catalog_full["directions"]}
    not_in_catalog = [w for w in word_list if w not in catalog]
    if not_in_catalog:
        log("ERROR", f"catalog 缺少词: {not_in_catalog[:5]}")
        return 2
    if any(not np.isfinite(catalog[w].get("valence", np.nan)) or
           not np.isfinite(catalog[w].get("arousal", np.nan)) for w in word_list):
        log("ERROR", "存在缺少 valence/arousal 的词")
        return 2
    slot_mismatch = [w for i, w in enumerate(word_list) if int(catalog[w]["dir_slot"]) != int(slots[i])]
    if slot_mismatch:
        log("ERROR", f"slot 与 catalog 不一致: {slot_mismatch[:5]}")
        return 2

    direction_stats = {
        "shape": list(dirs.shape),
        "dtype_source": "float32",
        "row_norms_min": round(float(norms.min()), 6),
        "row_norms_max": round(float(norms.max()), 6),
        "nan_count": nan_count,
        "inf_count": inf_count,
    }

    pairwise, spectrum, pca, category = geometry_diagnostics(dirs, word_list, slots, catalog)

    protocol, rules_out, per_word_table = None, None, None
    if not args.geometry_only:
        protocol, rules_out, per_word_table = classification_diagnostics(
            dirs, word_list, catalog, args.story_vectors, args.legacy_dir_npz)

    report = {
        "task": "T4-106 全量方向几何诊断 + 106 选 1 留出分类诊断",
        "script": str(Path(__file__).resolve()),
        "command": command,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "inputs": {
            "directions_npz": str(args.directions),
            "catalog": str(args.catalog),
            "story_vectors_npz": None if args.geometry_only else str(args.story_vectors),
            "legacy_100perword_npz": None if args.geometry_only else str(args.legacy_dir_npz),
            "layer": layer,
            "token_start": token_start,
            "n_words": len(word_list),
            "dim": int(dirs.shape[1]),
            "words": word_list,
            "slots": [int(s) for s in slots],
            "source_route": "W4A16 vLLM run1（Qwen3.6-35B-A3B-W4A16，layers[19] hidden+residual = HF hidden_states[20]，token>=50 均值）",
        },
        "direction_stats": direction_stats,
        "geometry": {
            "pairwise_cosine": pairwise,
            "spectrum": spectrum,
            "pca": pca,
            "category": category,
        },
        "classification": None if args.geometry_only else {
            "protocol": protocol,
            "rules": rules_out,
            "per_word": per_word_table,
        },
        "reference_legacy_12": {
            "note": "旧 12 词 BF16 结论（emotion171_validation_12.md / emotion171_pca_geometry.json），仅只读对照，不重算、不覆盖",
            "n_words": 12,
            "top1_best_raw_cos": 0.1417,
            "top1_best_centered_cos": 0.4583,
            "top1_euclid_mu": 0.4417,
            "baseline": 0.0833,
            "pca_pc1_explained": 0.189,
            "pca_pc2_explained": 0.1737,
            "pc1_pearson_valence": -0.4988,
            "pc1_pearson_arousal": -0.3788,
            "pc2_pearson_valence": -0.719,
            "pc2_pearson_arousal": 0.7301,
        },
        "limitations": [
            "W4A16 路线（Qwen3.6-35B-A3B-W4A16 + nvfp4 KV，vLLM 0.34 TP2），与旧 12 词 BF16 方向不同源，数值不可直接逐项比较",
            "layer=20 为源 HF hidden_states[20]（vLLM layers[19] 输出，第 20 个 decoder block 之后、final norm 之前）；token_start=50 之后的 token 均值",
            "TR-3.2 已登记偏差：run1 vs run2 逐词方向 cosine min 0.998989（yearning）< 0.999，mean 0.999834，1/106 词未达阈值（2026-12-19 人类裁决 A 接受）",
            "guilty_t080_s01 因 47 tokens < token_start=50 缺失，guilty test 样本 239（其余 105 词 240）",
            "分类是故事级均值向量的 106 选 1 最近邻诊断，不是 token 级分类，也不代表注入后行为效果",
            "catalog valence/arousal 为 draft 人工先验；PCA 相关性衡量与先验一致性，非人类评分对照",
            "100 篇/词旧方向对照中旧方向覆盖 topic 80..99（每词每主题 1 篇），对 test 有轻度主题重叠，仅作量级/稳定性参考",
            "分类未做泄漏上界计算（旧 12 词曾报告 0.9167），本报告以留出切分为唯一结论口径",
        ],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"json -> {args.out_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
