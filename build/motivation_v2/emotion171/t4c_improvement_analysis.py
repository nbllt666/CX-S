#!/usr/bin/env python3
"""T4c: 纯 CPU 改进分析（不改模型、不重抽 GPU）。

目的：为"12 选 1 主题留出只有 0.4583"给出可量化的根因拆分与几条改进路线的离线预期。

分析项
------
  V  方差分解：故事向量的方差有多少归属"主题"，多少归属"情绪词"
     - 二维 ANOVA（topic / word / topic×word 交互），逐维 η² 与多变量白化 η²
     - 留一自身质心余弦（同主题 vs 同词）与方差解释率
  D  去主题均值（v = story − topic_mean）后的 12 选 1 留出准确率
     - 方向口径 × 测试向量变换 的完整网格；明确区分 inductive / transductive
  L  样本量曲线：每词故事数 10 → 40（480 篇 = 20 主题 × 2/格）的预期
     - 训练主题数 m × 每格故事数 n_cell 的双因素曲线（主题多样性效应）
     - 每词故事数 k 的 bootstrap 学习曲线 + 幂律外推
     - 测试集扩到 480 篇后置信区间收窄的量化
  T  token 级方案的可测规模（内容 token 占比、末 1/3 长度），用文本统计近似
  X  其他离线变体（Xi 白化/降维/收缩 LDA/秩相关）是否能直接 > 0.60

所有分类评估统一使用 leave-one-topic-out（5 折，holdout fold = topic_index），
方向每折重算；不使用测试折的词标签。transductive 变体只用到测试折的无标签向量，
且显式标注、不计入"可部署结论"。

输出
----
  data/reports/motivation_v2/t4c_improvement_analysis.json

示例
----
  python t4c_improvement_analysis.py
  python t4c_improvement_analysis.py --npz ... --out ... --no-tokenizer
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
DEFAULT_NPZ = REPO_ROOT / "data" / "generated" / "emotion171" / "directions_12.npz"
DEFAULT_STORIES = HERE / "stories"
DEFAULT_TOKENIZER = REPO_ROOT / "data" / "models" / "tokenizer_qwen36"
DEFAULT_OUT = REPO_ROOT / "data" / "reports" / "motivation_v2" / "t4c_improvement_analysis.json"

BASELINE = 1.0 / 12.0
N_FOLDS = 5
#: 中文高频虚词/功能字（用于估算"情绪相关 token"占比，字符级近似）
FUNC_CHARS = set("的了着在是他她它我你我们你们这那有和就不都也很还把被让对从向到过得地吗呢吧啊么一个上下里外后前时候些什怎因所为以而之其与于且或则但又再还很太更最"
                 "没有会要想说去吧来去看给做走站坐觉知能可该应该被使")
PUNCT_CHARS = set("，。！？；：、“”‘’（）《》〈〉—…·.,!?;:\"'()[]{}<>-~`|/\\@#$%^&*_+=《》【】「」『』")
T0 = time.time()


def log(level: str, msg: str) -> None:
    """带时间戳与耗时的终端输出（遵循项目终端输出约定）。"""
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} ({time.time() - T0:.1f}s)", flush=True)


def wilson_ci(k: int, n: int, z: float = 1.96):
    """二项比例的 Wilson 置信区间；n=0 返回 None。"""
    if n == 0:
        return None
    p = k / n
    d = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def unit(x):
    """按最后一维做 L2 归一化。"""
    import numpy as np

    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


# ---------------------------------------------------------------- 数据装载


def load_inputs(npz_path: Path, stories_dir: Path):
    """读 npz 故事向量 + 480 篇故事元数据，返回对齐后的结构化数据。"""
    import numpy as np

    d = np.load(str(npz_path), allow_pickle=True)
    X = np.asarray(d["story_vectors"], dtype="float64")
    ids = [str(s) for s in d["story_ids"]]
    words = [str(s) for s in d["story_words"]]

    meta: dict[str, dict] = {}
    for f in sorted(stories_dir.glob("*.jsonl")):
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                o = json.loads(line)
                meta[o["story_id"]] = o

    missing = [i for i in ids if i not in meta]
    if missing:
        raise SystemExit(f"{len(missing)} 个 story_id 在故事目录中缺失，例如 {missing[:3]}")

    topic_idx = np.array([int(meta[i]["topic_index"]) for i in ids])
    topic_name = [str(meta[i]["topic"]) for i in ids]
    n_tokens = np.array([int(meta[i]["n_tokens"]) for i in ids])

    return {
        "X": X, "ids": ids, "words": words,
        "topic_idx": topic_idx, "topic_name": topic_name, "n_tokens": n_tokens,
        "meta": meta,
        "npz_headers": {k: d[k].shape for k in d.files},
        "layer": int(np.asarray(d["layer"]).ravel()[0]),
        "token_start": int(np.asarray(d["token_start"]).ravel()[0]),
    }


# ------------------------------------------------- §V 方差分解


def anova_shares(Xz, topics, words_arr):
    """均衡设计二维 ANOVA：返回逐维 SS 份额（相对 SS_total）。"""
    import numpy as np

    n, D = Xz.shape
    grand = Xz.mean(axis=0)
    Xc = Xz - grand
    ss_total = np.sum(Xc ** 2, axis=0)

    def ss_factor(labels):
        ss = np.zeros(D)
        for lab in np.unique(labels):
            m = Xz[labels == lab].mean(axis=0)
            ss += int(np.sum(labels == lab)) * (m - grand) ** 2
        return ss

    ss_topic = ss_factor(topics)
    ss_word = ss_factor(words_arr)
    # cell = (topic, word) 组合；均衡设计下 2 篇/格
    cells = np.array([f"{t}|{w}" for t, w in zip(topics, words_arr)])
    ss_cell = ss_factor(cells)
    ss_err = ss_total - ss_cell
    ss_inter = ss_cell - ss_topic - ss_word

    safe = np.where(ss_total > 1e-12, ss_total, 1.0)
    return {
        "ss_total_mean": float(ss_total.mean()),
        "eta2_topic_mean": float(np.mean(ss_topic / safe)),
        "eta2_topic_median": float(np.median(ss_topic / safe)),
        "eta2_word_mean": float(np.mean(ss_word / safe)),
        "eta2_word_median": float(np.median(ss_word / safe)),
        "eta2_interaction_mean": float(np.mean(ss_inter / safe)),
        "eta2_error_mean": float(np.mean(ss_err / safe)),
        "eta2_topic_trace": float(ss_topic.sum() / ss_total.sum()),
        "eta2_word_trace": float(ss_word.sum() / ss_total.sum()),
        "eta2_interaction_trace": float(ss_inter.sum() / ss_total.sum()),
        "eta2_error_trace": float(ss_err.sum() / ss_total.sum()),
        "frac_dims_topic_gt_word": float(np.mean(ss_topic > ss_word)),
        "ratio_topic_over_word_mean": float(np.mean((ss_topic + 1e-12) / (ss_word + 1e-12))),
    }


def whiten_rows(X):
    """用 SVD 做全维白化（每维单位方差），返回白化坐标（秩 ≤ n-1）。"""
    import numpy as np

    Xc = X - X.mean(axis=0)
    U, S, Vt = np.linalg.svd(Xc, full_matrices=False)
    keep = S > 1e-9 * max(S[0], 1e-12)
    U, S, Vt = U[:, keep], S[keep], Vt[keep]
    return U * math.sqrt(X.shape[0] - 1)  # 每列方差 ≈ 1


def loo_centroid_stats(X, topics, words_arr):
    """留一自身：与同词/同主题其余故事质心的余弦，及方差解释率。

    同时给 raw（未中心化）与 global_centered（减全局均值）两套结果：
    raw 空间的余弦被共享大分量支配（≈0.96），必须再给中心化后的相对比较。
    """
    import numpy as np

    n = X.shape[0]
    grand = X.mean(axis=0)
    Xc = X - grand
    out = {}
    for tag, A in (("raw", X), ("global_centered", Xc)):
        cos_word, cos_topic = [], []
        res_topic, res_word, res_grand = 0.0, 0.0, 0.0
        gm = A.mean(axis=0)
        for i in range(n):
            same_t = (topics == topics[i]) & (np.arange(n) != i)
            same_w = (words_arr == words_arr[i]) & (np.arange(n) != i)
            mu_t = A[same_t].mean(axis=0)
            mu_w = A[same_w].mean(axis=0)
            x = A[i]
            cos_topic.append(float(x @ mu_t / (np.linalg.norm(x) * np.linalg.norm(mu_t) + 1e-12)))
            cos_word.append(float(x @ mu_w / (np.linalg.norm(x) * np.linalg.norm(mu_w) + 1e-12)))
            res_topic += float(np.sum((x - mu_t) ** 2))
            res_word += float(np.sum((x - mu_w) ** 2))
            res_grand += float(np.sum((x - gm) ** 2))
        out[tag] = {
            "mean_cos_to_own_topic_centroid": round(float(np.mean(cos_topic)), 4),
            "mean_cos_to_own_word_centroid": round(float(np.mean(cos_word)), 4),
            "fraction_topic_more_similar": round(
                float(np.mean(np.array(cos_topic) > np.array(cos_word))), 4),
            "var_explained_by_topic_centroid": round(1 - res_topic / res_grand, 4),
            "var_explained_by_word_centroid": round(1 - res_word / res_grand, 4),
        }
    out["note"] = ("留一自身后比较，两者都含泄漏，仅作相对比较；方差解释率=1-SSE/SS_total。"
                   "raw 空间被共享大分量支配，global_centered 才是可比口径（与 T4 报告 §4.3 一致）")
    return out


def pca_truncated_shares(X, topics, words_arr, ks=(5, 10, 20, 40, 80)):
    """在主成分子空间里做方差分解：k 越小越接近"余弦实际看重的方向"。"""
    import numpy as np

    Xc = X - X.mean(axis=0)
    U, S, Vt = np.linalg.svd(Xc, full_matrices=False)
    out = {}
    for k in ks:
        if k > Vt.shape[0]:
            continue
        Z = Xc @ Vt[:k].T
        Z = Z / np.maximum(Z.std(axis=0, ddof=1), 1e-12)
        out[f"pc{k}"] = anova_shares(Z, topics, words_arr)
    return out


# ------------------------------------------------- §D 去主题均值准确率


def fold_map(topics):
    """holdout fold = topic（leave-one-topic-out）。返回 [(topic, train_mask, test_mask)]。"""
    import numpy as np

    out = []
    for t in sorted(set(topics.tolist())):
        out.append((t, topics != t, topics == t))
    return out


def build_dirs(X_train, words_train, mode, topics_train=None):
    """构造 12 个方向：global 或 within_topic（消主题主效应后的跨主题平均）。"""
    import numpy as np

    uniq = sorted(set(words_train.tolist()))
    if mode == "global":
        mu_word = np.stack([X_train[words_train == w].mean(axis=0) for w in uniq])
        return unit(mu_word - mu_word.mean(axis=0, keepdims=True))
    if mode == "within_topic":
        per_topic = []
        for t in sorted(set(topics_train.tolist())):
            m = topics_train == t
            if m.sum() == 0:
                continue
            mu_word_t = np.stack([X_train[m & (words_train == w)].mean(axis=0) for w in uniq])
            per_topic.append(mu_word_t - mu_word_t.mean(axis=0, keepdims=True))
        delta = np.mean(per_topic, axis=0)
        return unit(delta)
    raise ValueError(mode)


def accuracy_of_dirs(Xq, yq, dirs, uniq):
    """12 选 1：留出故事对 12 个方向取余弦 argmax。返回 (acc, pred_idx, true_idx)。"""
    import numpy as np

    scores = unit(Xq) @ dirs.T
    pred = np.argmax(scores, axis=1)
    idx = {w: i for i, w in enumerate(uniq)}
    true = np.array([idx[w] for w in yq])
    return float(np.mean(pred == true)), pred, true


def run_decentering_grid(data):
    """§D：方向口径 × 测试向量变换 的 12 选 1 留出网格。"""
    import numpy as np

    X, words_arr, topics = data["X"], np.array(data["words"]), data["topic_idx"]
    uniq = sorted(set(words_arr.tolist()))
    folds = fold_map(topics)
    transforms = ("raw", "center_train_global", "topic_center_loo", "topic_center_all")
    dir_modes = ("global", "within_topic")

    results = {}
    for mode in dir_modes:
        for tf in transforms:
            correct, per_fold = 0, []
            for t, m_tr, m_te in folds:
                Xtr, ytr, ttr = X[m_tr], words_arr[m_tr], topics[m_tr]
                dirs = build_dirs(Xtr, ytr, mode, ttr)
                Xq = X[m_te].copy()
                mu_train_global = Xtr.mean(axis=0)
                if tf == "center_train_global":
                    Xq = Xq - mu_train_global
                elif tf == "topic_center_loo":
                    # transductive：用留出主题内其余故事（无标签）估主题均值，不含自身
                    Xt = X[m_te]
                    mu_t = (Xt.sum(axis=0, keepdims=True) - Xt) / (Xt.shape[0] - 1)
                    Xq = Xq - mu_t
                elif tf == "topic_center_all":
                    # transductive：用留出主题全部故事（含自身）估主题均值
                    Xq = Xq - X[m_te].mean(axis=0, keepdims=True)
                # tf == "raw" 不做任何测试向量变换（纯 inductive）
                acc, pred, true = accuracy_of_dirs(Xq, list(words_arr[m_te]), dirs, uniq)
                per_fold.append({"holdout_topic": int(t),
                                 "topic": data["topic_name"][np.where(m_te)[0][0]],
                                 "n": int(m_te.sum()), "accuracy": round(acc, 4)})
                correct += int(round(acc * m_te.sum()))
            n = sum(p["n"] for p in per_fold)
            results[f"{mode}|{tf}"] = {
                "direction_mode": mode,
                "test_transform": tf,
                "deployable": tf in ("raw", "center_train_global"),
                "accuracy": round(correct / n, 4),
                "correct": correct, "n": n,
                "wilson95": wilson_ci(correct, n),
                "per_fold": per_fold,
            }
    # 取"可部署口径"（不使用留出折向量）：raw / center_train_global
    inductive = {k: v for k, v in results.items() if v["deployable"]}
    transductive = {k: v for k, v in results.items() if not v["deployable"]}
    return {
        "grid": results,
        "best_inductive": max(inductive.items(), key=lambda kv: kv[1]["accuracy"])[0],
        "best_inductive_accuracy": max(v["accuracy"] for v in inductive.values()),
        "best_transductive": max(transductive.items(), key=lambda kv: kv[1]["accuracy"])[0],
        "best_transductive_accuracy": max(v["accuracy"] for v in transductive.values()),
        "note": ("inductive(raw/center_train_global)=不使用留出折任何向量，可部署；"
                 "transductive(topic_center_*)=用留出折无标签向量估主题均值，仅诊断，不可作为交付口径。"
                 "注意：剔除主题均值 v=story-topic_mean 在「未见过的新主题」上只能 transductive 实现。"),
    }


# ------------------------------------------------- §L 样本量曲线


def curve_topics_x_cells(data, reps=80, seed=13):
    """训练主题数 m × 每格故事数 n_cell 的双因素曲线（holdout 主题固定 1 个）。"""
    import numpy as np

    X, words_arr, topics = data["X"], np.array(data["words"]), data["topic_idx"]
    uniq = sorted(set(words_arr.tolist()))
    rng = random.Random(seed)
    rows = []
    for t_hold, m_tr, m_te in fold_map(topics):
        Xte, yte = X[m_te], list(words_arr[m_te])
        train_topics = sorted(set(topics[m_tr].tolist()))
        for m in range(1, len(train_topics) + 1):
            for n_cell in (1, 2):
                combos = list(itertools.combinations(train_topics, m))
                if n_cell == 1:
                    repeats = min(reps, max(8, 2 ** m))
                else:
                    repeats = 1
                accs = []
                for c in combos:
                    for _ in range(repeats):
                        idx = []
                        for topic in c:
                            for w in uniq:
                                cand = np.where(m_tr & (topics == topic) & (words_arr == w))[0]
                                if len(cand) == 0:
                                    continue
                                pick = rng.sample(list(cand), min(n_cell, len(cand)))
                                idx.extend(pick)
                        idx = np.array(sorted(idx))
                        if len(idx) < 24:
                            continue
                        dirs = build_dirs(X[idx], words_arr[idx], "global", topics[idx])
                        Xq = Xte - X[idx].mean(axis=0)
                        acc, _, _ = accuracy_of_dirs(Xq, yte, dirs, uniq)
                        accs.append(acc)
                if accs:
                    rows.append({
                        "holdout_topic": int(t_hold),
                        "n_train_topics": m,
                        "stories_per_cell": n_cell,
                        "stories_per_word": m * n_cell,
                        "reps": len(accs),
                        "accuracy_mean": round(float(np.mean(accs)), 4),
                        "accuracy_sd": round(float(np.std(accs, ddof=1)) if len(accs) > 1 else 0.0, 4),
                    })
    agg = defaultdict(list)
    for r in rows:
        agg[(r["n_train_topics"], r["stories_per_cell"])].append(r["accuracy_mean"])
    summary = [{
        "n_train_topics": m,
        "stories_per_cell": n_cell,
        "stories_per_word": m * n_cell,
        "accuracy_mean": round(float(np.mean(v)), 4),
        "accuracy_sd_across_folds": round(float(np.std(v, ddof=1)) if len(v) > 1 else 0.0, 4),
        "n_folds": len(v),
    } for (m, n_cell), v in sorted(agg.items())]
    return {"per_fold_rows": rows, "summary": summary}


def curve_stories_per_word(data, ks=(2, 3, 4, 5, 6, 8), reps=120, seed=17):
    """固定训练主题=4，bootstrap 每词故事数 k 的学习曲线。"""
    import numpy as np

    X, words_arr, topics = data["X"], np.array(data["words"]), data["topic_idx"]
    uniq = sorted(set(words_arr.tolist()))
    rng = random.Random(seed)
    folds = fold_map(topics)
    out = []
    for k in ks:
        accs = []
        for _ in range(reps):
            per_fold_acc, per_fold_n = [], []
            for t, m_tr, m_te in folds:
                idx = []
                for w in uniq:
                    cand = np.where(m_tr & (words_arr == w))[0]
                    take = min(k, len(cand))
                    if take < k:
                        continue
                    idx.extend(rng.sample(list(cand), take))
                idx = np.array(sorted(idx))
                dirs = build_dirs(X[idx], words_arr[idx], "global", topics[idx])
                Xq = X[m_te] - X[idx].mean(axis=0)
                acc, _, _ = accuracy_of_dirs(Xq, list(words_arr[m_te]), dirs, uniq)
                per_fold_acc.append(acc)
                per_fold_n.append(int(m_te.sum()))
            accs.append(float(np.average(per_fold_acc, weights=per_fold_n)))
        out.append({"stories_per_word": k, "reps": reps,
                    "accuracy_mean": round(float(np.mean(accs)), 4),
                    "accuracy_sd": round(float(np.std(accs, ddof=1)), 4),
                    "accuracy_p10": round(float(np.percentile(accs, 10)), 4),
                    "accuracy_p90": round(float(np.percentile(accs, 90)), 4)})
    return out


def _fit_power(ks, ys, target_k: int, label: str):
    """通用幂律拟合 acc(n)=a-b*n^-c 并外推到 target_k。"""
    import numpy as np

    ks = np.asarray(ks, dtype="float64")
    ys = np.asarray(ys, dtype="float64")
    best = None
    for c in np.arange(0.05, 3.0, 0.05):
        A = np.stack([np.ones_like(ks), -(ks ** (-c))], axis=1)
        coef, *_ = np.linalg.lstsq(A, ys, rcond=None)
        sse = float(np.sum((ys - A @ coef) ** 2))
        if best is None or sse < best["sse"]:
            best = {"c": round(float(c), 3), "a": round(float(coef[0]), 4),
                    "b": round(float(coef[1]), 4), "sse": round(sse, 6)}
    a, b, c = best["a"], best["b"], best["c"]
    return {
        "model": "acc(n) = a - b * n^-c",
        "fit": best,
        "fitted_values": [{"n": float(k), "acc": round(float(a - b * k ** (-c)), 4)} for k in ks],
        "extrapolated": {"n": target_k, "acc": round(float(a - b * target_k ** (-c)), 4)},
        "asymptote_a": a,
        "label": label,
    }


def fit_power_law(curve, target_k: int):
    """每词故事数曲线的幂律拟合；客观限制见 note。"""
    res = _fit_power([c["stories_per_word"] for c in curve],
                     [c["accuracy_mean"] for c in curve], target_k,
                     "stories_per_word")
    res["note"] = ("外推只用 5 主题内的曲线（k≤8），k=38 已远超拟合区间，仅作量级参考；"
                   "20 主题的多样性效应应由 topics_x_cells 的 m 曲线外推，不能用本曲线代替")
    return res


# ------------------------------------------------- §T token 级方案的可测规模


def token_profile(data, tokenizer_dir: Path | None, limit_tokens=50):
    """文本级统计 + （可选）tokenizer 统计，估算内容 token 占比与末 1/3 长度。"""
    import numpy as np

    stories = list(data["meta"].values())
    chars, punct, digit, func = [], [], [], []
    lens = []
    for o in stories:
        text = o["text"]
        n_ch = len(text)
        lens.append(n_ch)
        chars.append(n_ch)
        punct.append(sum(1 for ch in text if ch in PUNCT_CHARS))
        digit.append(sum(1 for ch in text if ch.isdigit()))
        func.append(sum(1 for ch in text if ch in FUNC_CHARS))

    chars_a = np.array(chars, dtype="float64")
    content_ratio = 1 - (np.array(punct) + np.array(digit) + np.array(func)) / chars_a
    n_tok = np.array([int(o["n_tokens"]) for o in stories], dtype="float64")
    prof = {
        "n_stories": len(stories),
        "chars_mean": round(float(chars_a.mean()), 1),
        "n_tokens_mean": round(float(n_tok.mean()), 1),
        "punct_char_ratio_mean": round(float(np.mean(np.array(punct) / chars_a)), 4),
        "digit_char_ratio_mean": round(float(np.mean(np.array(digit) / chars_a)), 4),
        "function_char_ratio_mean": round(float(np.mean(np.array(func) / chars_a)), 4),
        "content_char_ratio_mean": round(float(np.mean(content_ratio)), 4),
        "content_char_ratio_p10_p90": [round(float(np.percentile(content_ratio, 10)), 4),
                                       round(float(np.percentile(content_ratio, 90)), 4)],
        "est_content_tokens_if_char_ratio_transfers": round(
            float(np.mean(n_tok * content_ratio)), 1),
        "est_kept_after_token_start": None,
        "est_last_third_tokens": None,
        "note": ("字符级近似：content = 1 - (标点+数字+高频虚词字)。"
                 "真实 token 边界会合并字符，需 GPU 重抽时按 tokenizer 精确统计"),
    }
    pos_after_start = np.maximum(n_tok - limit_tokens, 0)
    prof["est_kept_after_token_start"] = round(float(pos_after_start.mean()), 1)
    prof["est_last_third_tokens"] = round(float((pos_after_start / 3).mean()), 1)

    if tokenizer_dir is None or not Path(tokenizer_dir).exists():
        prof["tokenizer_used"] = False
        return prof

    try:
        from transformers import AutoTokenizer

        tok = AutoTokenizer.from_pretrained(str(tokenizer_dir))
        kept, total, punct_tok, func_tok, digit_tok = [], [], [], [], []
        all_punct = PUNCT_CHARS | set(",.;:!?()[]{}\"'-—…·")
        for o in stories[:200]:
            enc = tok(o["text"], add_special_tokens=False, return_offsets_mapping=True)
            text = o["text"]
            spans = [text[a:b] for a, b in enc["offset_mapping"]][limit_tokens:]
            if not spans:
                continue
            pt = sum(1 for s in spans if s and all(ch in all_punct or ch.isspace() for ch in s))
            dt = sum(1 for s in spans if s and all(ch.isdigit() for ch in s))
            ft = sum(1 for s in spans if s and all(ch in FUNC_CHARS for ch in s))
            total.append(len(spans))
            punct_tok.append(pt)
            digit_tok.append(dt)
            func_tok.append(ft)
            kept.append(len(spans) - pt - dt - ft)
        prof["tokenizer_used"] = True
        prof["tokenizer_stats_n"] = len(total)
        prof["tokenizer_method"] = "return_offsets_mapping → 用原文 span 判定标点/数字/虚词（字节级BPE需按原文判定）"
        prof["tokenizer_positions_after_start_mean"] = round(float(np.mean(total)), 1)
        prof["tokenizer_punct_token_ratio_mean"] = round(float(np.mean(
            np.array(punct_tok) / np.array(total))), 4)
        prof["tokenizer_digit_token_ratio_mean"] = round(float(np.mean(
            np.array(digit_tok) / np.array(total))), 4)
        prof["tokenizer_function_token_ratio_mean"] = round(float(np.mean(
            np.array(func_tok) / np.array(total))), 4)
        prof["tokenizer_content_tokens_mean"] = round(float(np.mean(kept)), 1)
        prof["tokenizer_content_token_ratio_mean"] = round(float(np.mean(
            np.array(kept) / np.array(total))), 4)
    except Exception as exc:  # tokenizer 不可用不应阻断主分析
        prof["tokenizer_used"] = False
        prof["tokenizer_error"] = f"{type(exc).__name__}: {exc}"
    return prof


# ------------------------------------------------- §X 其他离线变体


def pca_basis(X, k):
    """返回 (mean, V[D,k], S[k]) 的训练集 PCA 基。"""
    import numpy as np

    mu = X.mean(axis=0)
    Xc = X - mu
    U, S, Vt = np.linalg.svd(Xc, full_matrices=False)
    k = min(k, Vt.shape[0])
    return mu, Vt[:k].T, S[:k]


def variant_pca_nearest(Xtr, ytr, Xte, yte, uniq, k, shrink, mode):
    """PCA(k) 空间上的最近质心 / 方向余弦，带对角收缩。"""
    import numpy as np

    mu, V, _ = pca_basis(Xtr, k)
    Ztr = (Xtr - mu) @ V
    Zte = (Xte - mu) @ V
    cls_mu = np.stack([Ztr[ytr == w].mean(axis=0) for w in uniq])
    var_within = np.mean([Ztr[ytr == w].var(axis=0, ddof=1) for w in uniq], axis=0)
    var_total = Ztr.var(axis=0, ddof=1)
    scale = np.sqrt(np.maximum((1 - shrink) * var_within + shrink * var_total, 1e-9))
    if mode == "centroid":
        d = np.linalg.norm((Zte[:, None, :] - cls_mu[None]) / scale, axis=2)
        pred = np.argmin(d, axis=1)
    elif mode == "dir_cos":
        dirs = cls_mu - cls_mu.mean(axis=0, keepdims=True)
        pred = np.argmax(unit(Zte / scale) @ unit(dirs).T, axis=1)
    else:
        raise ValueError(mode)
    true = np.array([uniq.index(w) for w in yte])
    return float(np.mean(pred == true))


def variant_global_whiten(Xtr, ytr, Xte, yte, uniq, eps):
    """训练集全局协方差白化后与方向取余弦（无监督降相关）。"""
    import numpy as np

    mu = Xtr.mean(axis=0)
    Xc = Xtr - mu
    U, S, Vt = np.linalg.svd(Xc, full_matrices=False)
    keep = S > eps * max(S[0], 1e-12)
    W = Vt[keep].T / S[keep]
    Ztr, Zte = Xc @ W, (Xte - mu) @ W
    dirs = unit(np.stack([Ztr[ytr == w].mean(axis=0) for w in uniq]))
    dirs = dirs - dirs.mean(axis=0, keepdims=True)
    pred = np.argmax(unit(Zte) @ unit(dirs).T, axis=1)
    true = np.array([uniq.index(w) for w in yte])
    return float(np.mean(pred == true))


def variant_rank_cos(Xtr, ytr, Xte, yte, uniq):
    """秩变换后的余弦（≈Spearman），对尺度/离群更稳健。"""
    import numpy as np

    def ranks(A):
        order = np.argsort(A, axis=1)
        r = np.empty_like(order, dtype="float64")
        rows = np.arange(A.shape[0])[:, None]
        r[rows, order] = np.arange(A.shape[1])[None, :]
        return r

    mu = Xtr.mean(axis=0)
    Rtr, Rte = ranks(Xtr), ranks(Xte - mu)
    dirs = np.stack([Rtr[ytr == w].mean(axis=0) for w in uniq])
    dirs = dirs - dirs.mean(axis=0, keepdims=True)
    pred = np.argmax(unit(Rte) @ unit(dirs).T, axis=1)
    true = np.array([uniq.index(w) for w in yte])
    return float(np.mean(pred == true))


def direction_mode_consistency(X, words_arr, topics):
    """global 与 within_topic 两种方向构造是否等价（逐词余弦）。"""
    import numpy as np

    uniq = sorted(set(words_arr.tolist()))
    d_glob = build_dirs(X, words_arr, "global")
    d_within = build_dirs(X, words_arr, "within_topic", topics)
    cos = [float(a @ b) for a, b in zip(d_glob, d_within)]
    return {
        "per_word_cosine": {w: round(c, 4) for w, c in zip(uniq, cos)},
        "mean_cosine": round(float(np.mean(cos)), 4),
        "min_cosine": round(float(np.min(cos)), 4),
        "interpretation": ("若两种构造几乎同向（cos≈1），说明主题效应主要是「可加偏移」"
                           "μ_tw = μ_t + μ_w：主题内中心化在代数上被消掉，"
                           "因此改方向构造是 no-op，真正的杠杆在测试侧去主题均值"),
    }


def gpu_cost_model(n_stories: int, n_layers: int, batch_size: int,
                   sec_per_batch_measured: float = 9.03,
                   load_seconds_measured: float = 123.0,
                   stories_measured: int = 120, batch_measured: int = 4,
                   dim: int = 2048, seq_len: int = 140):
    """按实测吞吐估算单次前向成本（不改模型，仅做成本测算）。

    实测来源：build/motivation_v2/emotion171/t3_extract_120.log
      30 个 batch(=4 篇) × 9.03s = 271s；模型加载 122.9s；1 层。
    关键点：output_hidden_states=True 本来就返回全部 40 层，多取 5 层不增加前向计算，
    只增加 device→host 传输与 pool 开销。
    """
    n_batches = math.ceil(n_stories / batch_size)
    scale = (batch_size / batch_measured) * 0.95  # 小 batch 有固定开销，近似线性打折
    per_batch = sec_per_batch_measured * max(scale, 0.5)
    forward = n_batches * per_batch
    per_batch_bytes = batch_size * seq_len * dim * n_layers * 4  # float32 拷贝
    total_bytes = per_batch_bytes * n_batches
    transfer = total_bytes / (3.0e9)  # 保守 3GB/s 页锁定前带宽
    pooling = n_batches * 0.05 * n_layers
    return {
        "n_stories": n_stories, "n_layers": n_layers, "batch_size": batch_size,
        "n_batches": n_batches,
        "forward_seconds": round(forward, 1),
        "forward_minutes": round(forward / 60, 1),
        "multilayer_transfer_seconds": round(transfer, 1),
        "multilayer_pooling_seconds": round(pooling, 1),
        "load_minutes": round(load_seconds_measured / 60, 1),
        "total_minutes": round((forward + transfer + pooling + load_seconds_measured) / 60, 1),
        "single_layer_baseline_minutes": round(
            (n_stories / batch_measured) * sec_per_batch_measured / 60 + load_seconds_measured / 60, 1),
        "measured_reference": {
            "stories": stories_measured, "batch_size": batch_measured,
            "sec_per_batch": sec_per_batch_measured, "load_seconds": load_seconds_measured,
            "source": "build/motivation_v2/emotion171/t3_extract_120.log",
        },
        "note": ("多取 5 层不增加前向计算（hidden_states 本就返回全部层）；"
                 "额外成本只有 5×D×L×B 的 host 拷贝与 pool，实测量级为秒级。"
                 "因此「分层扫描」应一次前向同时抓 5 层，而不是跑 5 次。"),
    }

def variant_topic_projection(Xtr, ytr, ttr, Xte, yte, uniq, rank, centered=True):
    """把训练主题质心张成的子空间（场景内容方向）从方向与测试向量中投影掉。

    只用训练折的主题质心（无标签泄漏、inductive），因此与 transductive 的
    topic_center_* 有本质区别：它学到的是「其他主题的场景方向」。
    """
    import numpy as np

    mu = Xtr.mean(axis=0)
    ts = sorted(set(ttr.tolist()))
    cent = np.stack([Xtr[ttr == t].mean(axis=0) for t in ts]) - mu
    _, S, Vt = np.linalg.svd(cent, full_matrices=False)
    rank = min(rank, Vt.shape[0], len(ts))
    B = Vt[:rank].T

    def proj(A):
        return A - (A @ B) @ B.T

    Xtr2 = Xtr - mu if centered else Xtr
    Xte2 = Xte - mu if centered else Xte
    dirs = build_dirs(proj(Xtr2), ytr, "global")
    return accuracy_of_dirs(proj(Xte2), yte, dirs, uniq)[0]


def run_variant_search(data):
    """§X：所有变体的 leave-one-topic-out 准确率（不使用测试折标签）。"""
    import numpy as np

    X, words_arr, topics = data["X"], np.array(data["words"]), data["topic_idx"]
    uniq = sorted(set(words_arr.tolist()))
    folds = fold_map(topics)
    out = {}

    def evaluate(fn):
        correct, n = 0, 0
        for t, m_tr, m_te in folds:
            acc = fn(X[m_tr], words_arr[m_tr], topics[m_tr],
                     X[m_te], list(words_arr[m_te]), uniq)
            correct += int(round(acc * int(m_te.sum())))
            n += int(m_te.sum())
        return round(correct / n, 4), correct, n

    # 基线：训练集中心化余弦（T4 最佳轮）
    def base(Xtr, ytr, ttr, Xte, yte, u):
        mu = Xtr.mean(axis=0)
        dirs = build_dirs(Xtr - mu, ytr, "global")
        return accuracy_of_dirs(Xte - mu, yte, dirs, u)[0]

    out["baseline_centered_cos"] = dict(zip(("accuracy", "correct", "n"), evaluate(base)))

    # A3 候选：投影掉训练主题子空间（inductive、可部署）
    for rank in (1, 2, 3, 4):
        for centered in (True, False):
            key = f"project_out_{rank}_train_topic_dirs_centered{int(centered)}"
            out[key] = dict(zip(("accuracy", "correct", "n"), evaluate(
                lambda a, b, c, d, e, u, r=rank, ce=centered: variant_topic_projection(
                    a, b, c, d, e, u, r, ce))))

    for k in (5, 8, 12, 20, 30, 40):
        for shrink in (0.1, 0.3, 0.5, 0.8, 0.95):
            key = f"pca{k}_centroid_shrink{shrink}"
            out[key] = dict(zip(("accuracy", "correct", "n"), evaluate(
                lambda a, b, c, d, e, u, k=k, s=shrink: variant_pca_nearest(
                    a, b, d, e, u, k, s, "centroid"))))
            key = f"pca{k}_dircos_shrink{shrink}"
            out[key] = dict(zip(("accuracy", "correct", "n"), evaluate(
                lambda a, b, c, d, e, u, k=k, s=shrink: variant_pca_nearest(
                    a, b, d, e, u, k, s, "dir_cos"))))

    for eps in (1e-6, 1e-3, 1e-2):
        out[f"global_whiten_eps{eps}"] = dict(zip(("accuracy", "correct", "n"), evaluate(
            lambda a, b, c, d, e, u, ee=eps: variant_global_whiten(a, b, d, e, u, ee))))

    out["rank_cos"] = dict(zip(("accuracy", "correct", "n"), evaluate(
        lambda a, b, c, d, e, u: variant_rank_cos(a, b, d, e, u))))

    ranked = sorted(out.items(), key=lambda kv: -kv[1]["accuracy"])
    best_name, best = ranked[0]
    return {
        "variants": out,
        "n_variants": len(out),
        "best_variant": best_name,
        "best_accuracy": best["accuracy"],
        "best_wilson95": wilson_ci(best["correct"], best["n"]),
        "top10": [{"variant": k, "accuracy": v["accuracy"]} for k, v in ranked[:10]],
        "multiple_comparison_warning": (
            f"共尝试 {len(out)} 个变体，最大值会被选择效应抬高；"
            "任何 >0.60 的结果只能作为探索性线索，需独立验证集复核"),
    }


def permutation_null(data, reps=300, seed=23):
    """标签置换零分布：打乱训练折的词标签后重跑基线口径。"""
    import numpy as np

    X, words_arr, topics = data["X"], np.array(data["words"]), data["topic_idx"]
    uniq = sorted(set(words_arr.tolist()))
    folds = fold_map(topics)
    rng = np.random.default_rng(seed)
    accs = []
    for _ in range(reps):
        correct, n = 0, 0
        for t, m_tr, m_te in folds:
            Xtr, ytr = X[m_tr], words_arr[m_tr].copy()
            rng.shuffle(ytr)
            mu = Xtr.mean(axis=0)
            dirs = build_dirs(Xtr - mu, ytr, "global")
            acc, _, _ = accuracy_of_dirs(X[m_te] - mu, list(words_arr[m_te]), dirs, uniq)
            correct += int(round(acc * int(m_te.sum())))
            n += int(m_te.sum())
        accs.append(correct / n)
    accs = np.array(accs)
    return {
        "reps": reps,
        "mean": round(float(accs.mean()), 4),
        "p95": round(float(np.percentile(accs, 95)), 4),
        "max": round(float(accs.max()), 4),
        "p_value_of_observed": None,
    }


# ---------------------------------------------------------------- main


def main() -> int:
    ap = argparse.ArgumentParser(description="T4c CPU 改进分析（方差分解 / 去主题 / 扩样 / 变体搜索）")
    ap.add_argument("--npz", type=Path, default=DEFAULT_NPZ)
    ap.add_argument("--stories-dir", type=Path, default=DEFAULT_STORIES)
    ap.add_argument("--tokenizer", type=Path, default=DEFAULT_TOKENIZER)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--no-tokenizer", action="store_true")
    ap.add_argument("--reps", type=int, default=80)
    ap.add_argument("--seed", type=int, default=13)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    import numpy as np

    data = load_inputs(args.npz, args.stories_dir)
    X = data["X"]
    words_arr = np.array(data["words"])
    topics = data["topic_idx"]
    log("INFO", f"载入 {X.shape[0]}×{X.shape[1]} 故事向量；npz headers={data['npz_headers']}")
    log("INFO", f"层={data['layer']} token_start={data['token_start']} "
                f"主题数(有向量)={len(set(topics.tolist()))} 每格故事数="
                f"{Counter((int(t), str(w)) for t, w in zip(topics, data['words'])).most_common(1)[0][1]}")

    Xz = (X - X.mean(axis=0)) / np.maximum(X.std(axis=0, ddof=1), 1e-12)

    log("INFO", "§V 方差分解（原始 / z-score / 白化 / 主成分子空间 四种口径）")
    v_raw = anova_shares(X, topics, words_arr)
    v_z = anova_shares(Xz, topics, words_arr)
    Xw = whiten_rows(X)
    v_white = anova_shares(Xw, topics, words_arr)
    v_pc = pca_truncated_shares(X, topics, words_arr)
    loo = loo_centroid_stats(X, topics, words_arr)
    variance = {"raw_space": v_raw, "zscored_space": v_z, "whitened_space": v_white,
                "principal_subspace": v_pc, "loo_centroid": loo}

    log("INFO", "§D 去主题均值后的 12 选 1 留出准确率（方向 × 变换网格）")
    decentering = run_decentering_grid(data)

    log("INFO", f"§L 样本量曲线（主题数×每格故事数，reps={args.reps}）")
    curve_tc = curve_topics_x_cells(data, reps=args.reps, seed=args.seed)
    log("INFO", "§L 每词故事数 bootstrap 学习曲线")
    curve_k = curve_stories_per_word(data, reps=max(60, args.reps), seed=args.seed + 1)
    n_new_topics = len({o["topic_index"] for o in data["meta"].values()})
    target_k = 2 * (n_new_topics - 1)  # 20 主题留出 1 个 → 19 主题 × 2 篇/格
    extrap = fit_power_law(curve_k, target_k)
    # m 曲线（n_cell=2）外推到 19 个训练主题：这才是"主题多样性"效应的外推
    m_rows = [r for r in curve_tc["summary"] if r["stories_per_cell"] == 2]
    extrap_m = _fit_power([r["n_train_topics"] for r in m_rows],
                          [r["accuracy_mean"] for r in m_rows],
                          n_new_topics - 1, "n_train_topics")
    extrap_m["note"] = ("m 曲线只在 1-4 个训练主题上拟合，外推到 19 个主题属于长程外推，"
                        "必须标注不确定性；它衡量的是'主题多样性增加'而非'每格样本变多'")

    log("INFO", "§T token 级方案的可测规模")
    token_prof = token_profile(data, None if args.no_tokenizer else args.tokenizer,
                              limit_tokens=data["token_start"])

    log("INFO", "§X 离线变体搜索（PCA/白化/秩相关/收缩质心/投影主题子空间）")
    variants = run_variant_search(data)
    perm = permutation_null(data)
    dir_consistency = direction_mode_consistency(X, words_arr, topics)
    cost = {
        "layer_scan_single_pass_480x5": gpu_cost_model(len(data["meta"]), 5, 4),
        "layer_scan_single_pass_480x5_bs2": gpu_cost_model(len(data["meta"]), 5, 2),
        "full_480_single_layer_single_pass": gpu_cost_model(len(data["meta"]), 1, 4),
        "five_separate_single_layer_runs": {
            "total_minutes": round(5 * gpu_cost_model(len(data["meta"]), 1, 4)["total_minutes"], 1),
            "note": "不推荐：同一前向重复 5 次",
        },
        "token_pooling_variants_extra_cost": {
            "extra_forward_minutes": 0.0,
            "extra_host_bytes_mb": round(480 * 4 * 2048 * 4 / 1e6, 1),
            "note": "多种 pool（全篇/末1/3/内容token/分段）共用同一前向，只多存几个 2048 维聚合向量",
        },
    }

    # 测试集扩大后的 CI 收窄
    ci_now = wilson_ci(int(round(0.4583 * 120)), 120)
    ci_future = wilson_ci(int(round(0.4583 * 480)), 480)

    payload = {
        "task": "T4c CPU 改进分析（方差分解 / 去主题均值 / 扩样模拟 / 离线变体搜索）",
        "script": str(Path(__file__).resolve()),
        "command": "python " + " ".join(sys.argv),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "inputs": {
            "npz": str(args.npz),
            "stories_dir": str(args.stories_dir),
            "n_story_vectors": int(X.shape[0]),
            "dim": int(X.shape[1]),
            "n_words": len(set(data["words"])),
            "n_topics_with_vectors": len(set(topics.tolist())),
            "stories_per_word": Counter(data["words"]).most_common(1)[0][1],
            "stories_per_cell": 2,
            "layer": data["layer"],
            "token_start": data["token_start"],
            "topics_present": sorted({o["topic"] for o in data["meta"].values()}),
            "n_topics_in_metadata": n_new_topics,
            "n_stories_in_metadata": len(data["meta"]),
        },
        "protocol": {
            "cv": "leave-one-topic-out，5 折（holdout = 单个主题，24 篇）",
            "classifier": "12 选 1 argmax 余弦（除变体注明者）",
            "baseline_random": BASELINE,
            "no_test_labels": True,
        },
        "V_variance_decomposition": variance,
        "D_decentering": decentering,
        "L_sample_size": {
            "topics_x_cells": curve_tc,
            "stories_per_word_curve": curve_k,
            "power_law_extrapolation": extrap,
            "topics_diversity_extrapolation": extrap_m,
            "target_stories_per_word": target_k,
            "test_ci_now": {"n": 120, "wilson95_at_0.4583": ci_now},
            "test_ci_if_480": {"n": 480, "wilson95_at_0.4583": ci_future},
        },
        "T_token_profile": token_prof,
        "X_variant_search": variants,
        "X_permutation_null": perm,
        "direction_mode_consistency": dir_consistency,
        "gpu_cost_model": cost,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"写出 {args.out}")

    # ---- 终端摘要
    print("\n===== 摘要 =====")
    print(f"方差占比  raw: topic={v_raw['eta2_topic_trace']:.3f} word={v_raw['eta2_word_trace']:.3f} "
          f"inter={v_raw['eta2_interaction_trace']:.3f} err={v_raw['eta2_error_trace']:.3f}")
    print(f"方差占比  z:   topic={v_z['eta2_topic_trace']:.3f} word={v_z['eta2_word_trace']:.3f} "
          f"inter={v_z['eta2_interaction_trace']:.3f} err={v_z['eta2_error_trace']:.3f}")
    print(f"方差占比  wht: topic={v_white['eta2_topic_trace']:.3f} word={v_white['eta2_word_trace']:.3f} "
          f"inter={v_white['eta2_interaction_trace']:.3f} err={v_white['eta2_error_trace']:.3f}")
    print(f"逐维 η² 均值(z): topic={v_z['eta2_topic_mean']:.3f} word={v_z['eta2_word_mean']:.3f} "
          f"主题>词的维度占比={v_z['frac_dims_topic_gt_word']:.3f}")
    for k, v in v_pc.items():
        print(f"  主成分子空间 {k}: topic={v['eta2_topic_trace']:.3f} word={v['eta2_word_trace']:.3f}")
    print(f"LOO 余弦(raw): 同主题={loo['raw']['mean_cos_to_own_topic_centroid']:.3f} "
          f"同词={loo['raw']['mean_cos_to_own_word_centroid']:.3f}")
    print(f"LOO 余弦(centered): 同主题={loo['global_centered']['mean_cos_to_own_topic_centroid']:.3f} "
          f"同词={loo['global_centered']['mean_cos_to_own_word_centroid']:.3f} "
          f"主题更近={loo['global_centered']['fraction_topic_more_similar']:.3f}")
    print(f"\n去主题网格最优: inductive={decentering['best_inductive']} "
          f"{decentering['best_inductive_accuracy']:.4f} | transductive={decentering['best_transductive']} "
          f"{decentering['best_transductive_accuracy']:.4f}")
    for k, v in decentering["grid"].items():
        print(f"  {k:42s} acc={v['accuracy']:.4f} CI={v['wilson95']}")
    print("\n主题数×每格故事数:")
    for r in curve_tc["summary"]:
        print(f"  m={r['n_train_topics']:2d} n_cell={r['stories_per_cell']} "
              f"stories/word={r['stories_per_word']:3d} acc={r['accuracy_mean']:.4f}")
    print("\n每词故事数曲线:")
    for r in curve_k:
        print(f"  k={r['stories_per_word']:2d} acc={r['accuracy_mean']:.4f}±{r['accuracy_sd']:.4f} "
              f"[{r['accuracy_p10']:.3f},{r['accuracy_p90']:.3f}]")
    print(f"  幂律外推 k={target_k}: {extrap['extrapolated']['acc']:.4f} 渐近上界 a={extrap['asymptote_a']:.4f}")
    print(f"  主题多样性外推 m={n_new_topics - 1}: {extrap_m['extrapolated']['acc']:.4f} "
          f"渐近上界 a={extrap_m['asymptote_a']:.4f}")
    print(f"\ntoken 画像: 内容字符占比={token_prof['content_char_ratio_mean']:.3f} "
          f"tokenizer内容token={token_prof.get('tokenizer_content_tokens_mean')} "
          f"末1/3≈{token_prof['est_last_third_tokens']} tokens")
    print(f"\n变体搜索: {variants['n_variants']} 个，最佳={variants['best_variant']} "
          f"{variants['best_accuracy']:.4f} CI={variants['best_wilson95']}")
    print(f"置换零分布: mean={perm['mean']:.4f} p95={perm['p95']:.4f} max={perm['max']:.4f}")
    print(f"方向构造一致性: global vs within_topic 平均余弦={dir_consistency['mean_cosine']:.4f} "
          f"(min={dir_consistency['min_cosine']:.4f})")
    print("GPU 成本模型:")
    for k, v in cost.items():
        if isinstance(v, dict) and "total_minutes" in v and "forward_minutes" in v:
            print(f"  {k}: {v['total_minutes']} min (forward {v['forward_minutes']} + load {v['load_minutes']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
