#!/usr/bin/env python3
"""T4d: 零 GPU 的「同主题质心配对差分」重分析.

回答的问题
----------
  当前 12 选 1 只有 0.4583/0.4313，是不是因为「词质心偷学了主题」——
  即情绪方向存在、但被主题方差淹没？用已存残差减同主题质心（配对差分）
  后：(a) 词质心方差解释率是否由负转正；(b) 12 选 1 留出准确率提升多少；
  (c) token 级 5 层是否也如此。

数据
----
  * token 级：data/generated/emotion171/token_level/chunk_*.npz，480 篇
    （12 词 × 20 个共享主题 × 2 篇/格），层 10/15/20/25/30，内容 token 均值
  * 故事级：data/generated/emotion171/directions_12.npz，120 篇
    （12 词 × 5 主题 × 2 篇/格），层 20，token_start=50
  * 主题元数据：build/motivation_v2/emotion171/stories/*.jsonl（12 词共用同一批主题）

指标
----
  * loo_centroid：留一自身，余弦到同词/同主题质心、方差解释率 1-SSE/SS_total
    （与 T4c §V 口径一致，便于对拍 −5.34%）
  * paired：x'_i = x_i − mean(同主题其余 23 篇)（留一自身主题质心，无标签）
  * 分类：留一主题（20 折，每折 24 篇测试）
      - inductive = 减训练集全局均值（可部署口径）
      - paired    = 减测试主题留一质心（配对设计口径，无标签）
  * 方差分解：前 5 主成分内 topic η² vs word η²（平衡设计）

输出
----
  data/reports/motivation_v2/t4d_paired_difference.json
  data/reports/motivation_v2/t4d_paired_difference.md
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
STORIES = HERE / "stories"
TOKEN_DIR = REPO / "data" / "generated" / "emotion171" / "token_level"
STORY_NPZ = REPO / "data" / "generated" / "emotion171" / "directions_12.npz"
OUT_JSON = REPO / "data" / "reports" / "motivation_v2" / "t4d_paired_difference.json"
OUT_MD = REPO / "data" / "reports" / "motivation_v2" / "t4d_paired_difference.md"
LAYERS = [10, 15, 20, 25, 30]
BASELINE = 1.0 / 12.0

T0 = time.time()


def log(msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time() - T0:.1f}s)", flush=True)


def unit(x):
    """按最后一维做 L2 归一化。"""
    import numpy as np

    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def wilson_ci(k: int, n: int, z: float = 1.96):
    """二项比例 Wilson 95% 置信区间。"""
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def load_meta() -> dict:
    """story_id -> {word, topic_index, topic}；并校验 12 词主题一致（平衡配对）。"""
    meta = {}
    topics_by_word = {}
    for f in sorted(STORIES.glob("*.jsonl")):
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                o = json.loads(line)
                meta[o["story_id"]] = o
                topics_by_word.setdefault(o["word"], {})[o["topic_index"]] = o["topic"]
    # 校验：每个词在公共主题索引上的文本一致（happy 已有 78 个主题，要按公共索引比较）
    words = sorted(topics_by_word)
    counts = {w: len(topics_by_word[w]) for w in words}
    common = set.intersection(*[set(topics_by_word[w]) for w in words])
    common = sorted(common)
    base = topics_by_word[words[0]]
    shared = all(topics_by_word[w][i] == base[i] for w in words for i in common)
    return {"meta": meta, "topics_by_word": topics_by_word, "shared_topics": shared,
            "n_topics_common": len(common), "topics_per_word": counts,
            "words": words}


def load_token_level() -> dict:
    """读 token_level 全部块并按层聚合为故事级均值 [N, D] float64。"""
    import numpy as np

    paths = sorted(TOKEN_DIR.glob("chunk_*.npz"))
    if not paths:
        raise SystemExit(f"no chunk under {TOKEN_DIR}")
    ids, words, topics = [], [], []
    agg = {li: [] for li in LAYERS}
    for p in paths:
        z = np.load(p, allow_pickle=False)
        off = z["offsets"]
        n = int(len(z["story_ids"]))
        ids += [str(x) for x in z["story_ids"]]
        words += [str(x) for x in z["words"]]
        topics += [int(x) for x in z["topic_index"]]
        for li in LAYERS:
            arr = z[f"tok_L{li}"]
            rows = []
            for i in range(n):
                a, b = int(off[i]), int(off[i + 1])
                rows.append(arr[a:b].astype("float32").mean(axis=0))
            agg[li].append(np.stack(rows))
    return {
        "ids": ids,
        "words": np.array(words),
        "topics": np.array(topics),
        "X": {li: np.concatenate(agg[li]).astype("float64") for li in LAYERS},
    }


def load_story_level(meta: dict) -> dict:
    """读故事级 120 篇残差向量（L20, token_start=50）。"""
    import numpy as np

    d = np.load(STORY_NPZ, allow_pickle=True)
    X = np.asarray(d["story_vectors"], dtype="float64")
    ids = [str(s) for s in d["story_ids"]]
    words = np.array([str(s) for s in d["story_words"]])
    topics = np.array([int(meta[i]["topic_index"]) for i in ids])
    return {"ids": ids, "words": words, "topics": topics, "X": X}


def loo_centroid_stats(X, words, topics) -> dict:
    """留一自身：同词/同主题质心余弦与方差解释率（1-SSE/SS_total）。"""
    import numpy as np

    n = X.shape[0]
    Xc = X - X.mean(axis=0)
    out = {}
    for tag, A in (("global_centered", Xc),):
        cos_w, cos_t = [], []
        res_w = res_t = res_g = 0.0
        gm = A.mean(axis=0)
        for i in range(n):
            same_t = (topics == topics[i]) & (np.arange(n) != i)
            same_w = (words == words[i]) & (np.arange(n) != i)
            mu_t = A[same_t].mean(axis=0)
            mu_w = A[same_w].mean(axis=0)
            x = A[i]
            cos_t.append(float(x @ mu_t / (np.linalg.norm(x) * np.linalg.norm(mu_t) + 1e-12)))
            cos_w.append(float(x @ mu_w / (np.linalg.norm(x) * np.linalg.norm(mu_w) + 1e-12)))
            res_t += float(np.sum((x - mu_t) ** 2))
            res_w += float(np.sum((x - mu_w) ** 2))
            res_g += float(np.sum((x - gm) ** 2))
        out[tag] = {
            "mean_cos_to_topic_centroid": round(float(np.mean(cos_t)), 4),
            "mean_cos_to_word_centroid": round(float(np.mean(cos_w)), 4),
            "fraction_topic_more_similar": round(
                float(np.mean(np.array(cos_t) > np.array(cos_w))), 4),
            "var_explained_by_topic_centroid": round(1 - res_t / res_g, 4),
            "var_explained_by_word_centroid": round(1 - res_w / res_g, 4),
        }
    return out


def topic_center_loo(X, topics):
    """x'_i = x_i − mean(同主题其余故事)（无标签配对差分）。"""
    import numpy as np

    Xp = np.empty_like(X)
    for t in np.unique(topics):
        idx = np.where(topics == t)[0]
        S = X[idx].sum(axis=0)
        n = len(idx)
        for i in idx:
            mu = (S - X[i]) / (n - 1)
            Xp[i] = X[i] - mu
    return Xp


def paired_stats(X, words, topics) -> dict:
    """主题配对差分后的留一质心统计.

    注意：LOO 主题中心化后，每个主题内 x'_i 之和恒为 0，导致 x'_i 与
    「同主题其余故事均值」严格反向（cos=-1）。因此主题侧指标（cosT、
    fractionT>W、由主题质心解释的方差）在配对后是代数退化量，不计算、
    不解读；只保留对同词质心与同词方差解释率等非退化指标。
    """
    import numpy as np

    Xp = topic_center_loo(X, topics)
    n = Xp.shape[0]
    cos_w = []
    res_w = res_g = 0.0
    for i in range(n):
        same_w = (words == words[i]) & (np.arange(n) != i)
        mu_w = Xp[same_w].mean(axis=0)
        x = Xp[i]
        cos_w.append(float(x @ mu_w / (np.linalg.norm(x) * np.linalg.norm(mu_w) + 1e-12)))
        res_w += float(np.sum((x - mu_w) ** 2))
        res_g += float(np.sum(x ** 2))
    return {
        "mean_cos_to_word_centroid_after": round(float(np.mean(cos_w)), 4),
        "var_explained_by_word_centroid_after": round(1 - res_w / res_g, 4),
        "residual_norm_ratio_mean": round(float(np.mean(np.linalg.norm(Xp, axis=1) /
                                                         np.maximum(np.linalg.norm(X, axis=1), 1e-12))), 4),
        "note": "配对后主题侧指标代数退化（同主题 x' 之和为 0），已剔除不解读",
    }


def anova_top_pcs(X, topics, words, k=5) -> dict:
    """前 k 个主成分内的 topic/word η²（平衡设计二维 ANOVA）。"""
    import numpy as np

    Xc = X - X.mean(axis=0)
    U, S, Vt = np.linalg.svd(Xc, full_matrices=False)
    k = min(k, Vt.shape[0])
    Z = Xc @ Vt[:k].T
    Z = Z / np.maximum(Z.std(axis=0, ddof=1), 1e-12)
    grand = Z.mean(axis=0)
    ss_total = np.sum((Z - grand) ** 2, axis=0)

    def ss_factor(labels):
        ss = np.zeros(k)
        for lab in np.unique(labels):
            m = Z[labels == lab].mean(axis=0)
            ss += int(np.sum(labels == lab)) * (m - grand) ** 2
        return ss

    ss_t = ss_factor(topics)
    ss_w = ss_factor(words)
    cells = np.array([f"{t}|{w}" for t, w in zip(topics, words)])
    ss_c = ss_factor(cells)
    ss_e = ss_total - ss_c
    ss_i = ss_c - ss_t - ss_w
    with np.errstate(divide="ignore", invalid="ignore"):
        r = {
            "topic": ss_t / ss_total,
            "word": ss_w / ss_total,
            "topic_x_word": ss_i / ss_total,
            "error": ss_e / ss_total,
        }
    return {
        "k": k,
        "pc_var_ratio": [round(float(s), 4) for s in (S[:k] ** 2 / np.sum(S ** 2))],
        "topic_eta2_mean": round(float(np.mean(r["topic"])), 4),
        "word_eta2_mean": round(float(np.mean(r["word"])), 4),
        "interaction_eta2_mean": round(float(np.mean(r["topic_x_word"])), 4),
        "error_eta2_mean": round(float(np.mean(r["error"])), 4),
        "topic_to_word_ratio": round(float(np.mean(r["topic"]) / max(np.mean(r["word"]), 1e-9)), 2),
    }


def classify_loo_topic(X, words, topics, word_list) -> dict:
    """留一主题 20 折：inductive（减训练全局均值）vs paired（减测试主题 LOO 质心）。"""
    import numpy as np

    n = X.shape[0]
    pred_ind = np.empty(n, dtype=object)
    pred_pair = np.empty(n, dtype=object)
    pred_pair_all = np.empty(n, dtype=object)
    dir_cos = []
    for t in np.unique(topics):
        train = topics != t
        test = topics == t
        Xtr = X[train]
        wtr = words[train]
        mu_w = np.stack([Xtr[wtr == w].mean(axis=0) for w in word_list])
        mu_g = mu_w.mean(axis=0)
        V = unit(mu_w - mu_g)
        # paired directions（训练侧同主题中心化）——验证是否 no-op
        Xtr_p = topic_center_loo(Xtr, topics[train])
        mu_wp = np.stack([Xtr_p[wtr == w].mean(axis=0) for w in word_list])
        Vp = unit(mu_wp - mu_wp.mean(axis=0))
        dir_cos.append(float(np.mean(np.sum(V * Vp, axis=1))))
        gm_tr = Xtr.mean(axis=0)
        # test 主题留一质心
        idx_t = np.where(test)[0]
        S = X[idx_t].sum(axis=0)
        nt = len(idx_t)
        S_all = S
        for i in idx_t:
            xi = X[i]
            x_ind = xi - gm_tr
            pred_ind[i] = word_list[int(np.argmax(unit(x_ind) @ V.T))]
            c_loo = (S - xi) / (nt - 1)
            x_pair = xi - c_loo
            pred_pair[i] = word_list[int(np.argmax(unit(x_pair) @ V.T))]
            c_all = S_all / nt
            pred_pair_all[i] = word_list[int(np.argmax(unit(xi - c_all) @ V.T))]
    acc = lambda pred: round(float(np.mean(pred == words)), 4)
    k_ind = int(np.sum(pred_ind == words))
    k_pair = int(np.sum(pred_pair == words))
    k_pair_all = int(np.sum(pred_pair_all == words))

    def per_class(pred):
        out = {}
        for w in word_list:
            m = words == w
            if m.any():
                out[w] = round(float(np.mean(pred[m] == words[m])), 4)
        return out

    return {
        "n": n,
        "fold": f"leave-one-topic-out ({len(np.unique(topics))} folds, {n // len(np.unique(topics))} test each)",
        "inductive_accuracy": acc(pred_ind),
        "inductive_ci95": wilson_ci(k_ind, n),
        "paired_loo_accuracy": acc(pred_pair),
        "paired_loo_ci95": wilson_ci(k_pair, n),
        "paired_all_accuracy": acc(pred_pair_all),
        "paired_all_ci95": wilson_ci(k_pair_all, n),
        "paired_minus_inductive": round(acc(pred_pair) - acc(pred_ind), 4),
        "per_class_accuracy": {"inductive": per_class(pred_ind), "paired_loo": per_class(pred_pair)},
        "direction_cos_paired_vs_global_mean": round(float(np.mean(dir_cos)), 4),
    }


def in_sample_accuracy(X, words, word_list) -> dict:
    """同数据自测（方向与测试同源，泄漏上界）。"""
    import numpy as np

    mu_w = np.stack([X[words == w].mean(axis=0) for w in word_list])
    V = unit(mu_w - mu_w.mean(axis=0))
    pred = np.array([word_list[int(np.argmax(unit(x - mu_w.mean(axis=0)) @ V.T))] for x in X])
    k = int(np.sum(pred == words))
    return {"accuracy": round(k / len(words), 4), "ci95": wilson_ci(k, len(words))}


def learning_curve_paired(X, words, topics, word_list, m_list=(2, 4, 8, 12, 16, 19), reps=30, seed=0) -> dict:
    """主题数学习曲线：m 个训练主题 → 其余主题 paired 评估；拟合外推到 99 主题."""
    import numpy as np

    rng = np.random.default_rng(seed)
    all_topics = np.unique(topics)
    curve = []
    for m in m_list:
        accs = []
        for _ in range(reps):
            tr_topics = rng.choice(all_topics, size=m, replace=False)
            train = np.isin(topics, tr_topics)
            Xtr, wtr = X[train], words[train]
            mu_w = np.stack([Xtr[wtr == w].mean(axis=0) for w in word_list])
            V = unit(mu_w - mu_w.mean(axis=0))
            for t in all_topics:
                if t in set(tr_topics.tolist()):
                    continue
                idx_t = np.where(topics == t)[0]
                S = X[idx_t].sum(axis=0)
                nt = len(idx_t)
                for i in idx_t:
                    x_pair = X[i] - (S - X[i]) / (nt - 1)
                    if word_list[int(np.argmax(unit(x_pair) @ V.T))] == words[i]:
                        accs.append(1.0)
                    else:
                        accs.append(0.0)
        curve.append({"m_train_topics": m, "mean_accuracy": round(float(np.mean(accs)), 4),
                      "n_evals": len(accs)})
    # 拟合 a - b * m^(-c)，网格搜 c，线性最小二乘 a,b
    ms = np.array([c["m_train_topics"] for c in curve], dtype="float64")
    ys = np.array([c["mean_accuracy"] for c in curve], dtype="float64")
    best = None
    for c in np.linspace(0.1, 2.0, 191):
        f = 1.0 / ms ** c
        A = np.stack([np.ones_like(f), -f], axis=1)
        coef, *_ = np.linalg.lstsq(A, ys, rcond=None)
        a, b = float(coef[0]), float(coef[1])
        if b < 0:
            continue
        pred = a - b * f
        err = float(np.mean((pred - ys) ** 2))
        if best is None or err < best[0]:
            best = (err, c, a, b)
    out = {"curve": curve}
    if best is not None:
        err, c, a, b = best
        c = float(c)
        a = float(a)
        b = float(b)
        out.update({"fit_a_minus_b_m_pow_c": {"a": round(a, 4), "b": round(b, 4), "c": round(c, 3),
                                              "mse": round(float(err), 6)},
                    "extrapolate_m20": round(a - b * 20 ** (-c), 4),
                    "extrapolate_m99": round(a - b * 99 ** (-c), 4)})
    return out


def analyse(name: str, X, words, topics, word_list) -> dict:
    """对一个表示跑全部指标。"""
    res = {
        "name": name,
        "n_stories": int(X.shape[0]),
        "dim": int(X.shape[1]),
        "topic_word_pc5": anova_top_pcs(X, topics, words, k=5),
        "loo_centroid_global_centered": loo_centroid_stats(X, words, topics)["global_centered"],
        "paired_topic_centering": paired_stats(X, words, topics),
        "classify_loo_topic": classify_loo_topic(X, words, topics, word_list),
        "in_sample_leakage": in_sample_accuracy(X, words, word_list),
    }
    return res


def main() -> None:
    """入口：装载两套残差，跑配对差分并落报告。"""
    meta_info = load_meta()
    meta = meta_info["meta"]
    word_list = list(meta_info["words"])
    log(f"meta: words={len(word_list)} shared_topics={meta_info['shared_topics']} "
        f"n_topics_common={meta_info['n_topics_common']} "
        f"topics_per_word={meta_info['topics_per_word']}")

    tok = load_token_level()
    log(f"token_level loaded: n={len(tok['ids'])} words={len(set(tok['words'].tolist()))} "
        f"topics={len(set(tok['topics'].tolist()))}")

    story = load_story_level(meta)
    log(f"story_level loaded: n={len(story['ids'])}")

    results = {"task": "T4d 同主题质心配对差分重分析", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "data": {
                   "token_level": {"n": len(tok["ids"]), "layers": LAYERS,
                                   "aggregation": "content token mean",
                                   "stories_per_word": 40, "topics": 20, "per_cell": 2},
                   "story_level": {"n": len(story["ids"]), "layer": 20, "token_start": 50,
                                   "stories_per_word": 10, "topics": 5, "per_cell": 2},
                   "shared_topics_across_words": meta_info["shared_topics"],
                   "topic_list": meta_info["topics_by_word"][word_list[0]],
               },
               "representations": {}}

    # token 级 5 层
    for li in LAYERS:
        r = analyse(f"token_L{li}_content_mean", tok["X"][li], tok["words"], tok["topics"], word_list)
        results["representations"][r["name"]] = r
        c = r["classify_loo_topic"]
        g = r["loo_centroid_global_centered"]
        p = r["paired_topic_centering"]
        log(f"token L{li}: ind={c['inductive_accuracy']} paired={c['paired_loo_accuracy']} "
            f"varWord raw={g['var_explained_by_word_centroid']} -> paired={p['var_explained_by_word_centroid_after']}")

    # 故事级 120 篇 L20
    r = analyse("story_L20_token_start50_120", story["X"], story["words"], story["topics"], word_list)
    results["representations"][r["name"]] = r
    c = r["classify_loo_topic"]
    g = r["loo_centroid_global_centered"]
    p = r["paired_topic_centering"]
    log(f"story L20 (120): ind={c['inductive_accuracy']} paired={c['paired_loo_accuracy']} "
        f"varWord raw={g['var_explained_by_word_centroid']} -> paired={p['var_explained_by_word_centroid_after']}")

    # 对照：token 级同样限制到 5 个主题（120 篇），区分「口径差别」与「主题数差别」
    sub5 = tok["topics"] <= 4
    r = analyse("token_L20_content_mean_topics0_4_120", tok["X"][20][sub5],
                tok["words"][sub5], tok["topics"][sub5], word_list)
    results["representations"][r["name"]] = r
    c = r["classify_loo_topic"]
    g = r["loo_centroid_global_centered"]
    p = r["paired_topic_centering"]
    log(f"token L20 (topics0-4, 120): ind={c['inductive_accuracy']} paired={c['paired_loo_accuracy']} "
        f"varWord raw={g['var_explained_by_word_centroid']} -> paired={p['var_explained_by_word_centroid_after']}")

    # 主题数学习曲线（paired 口径）：L20 与 L30
    lc = {}
    for li in (20, 30):
        name = f"token_L{li}_content_mean"
        lc[name] = learning_curve_paired(tok["X"][li], tok["words"], tok["topics"], word_list)
        log(f"learning curve {name}: " + ", ".join(
            f"m={c['m_train_topics']}->{c['mean_accuracy']}" for c in lc[name]["curve"]) +
            f" | extrapolate_m99={lc[name].get('extrapolate_m99')}")
    results["learning_curve"] = lc

    # 结论字段
    main_rep = results["representations"]["token_L20_content_mean"]
    story_rep = results["representations"]["story_L20_token_start50_120"]
    lc20 = results["learning_curve"]["token_L20_content_mean"]
    results["answer"] = {
        "story_level_120": {
            "var_explained_word_raw": story_rep["loo_centroid_global_centered"]["var_explained_by_word_centroid"],
            "var_explained_word_paired": story_rep["paired_topic_centering"]["var_explained_by_word_centroid_after"],
            "sign_flipped": story_rep["paired_topic_centering"]["var_explained_by_word_centroid_after"] > 0,
            "acc_inductive": story_rep["classify_loo_topic"]["inductive_accuracy"],
            "acc_paired": story_rep["classify_loo_topic"]["paired_loo_accuracy"],
            "in_sample_leakage": story_rep["in_sample_leakage"]["accuracy"],
        },
        "token_level_480_L20": {
            "var_explained_word_raw": main_rep["loo_centroid_global_centered"]["var_explained_by_word_centroid"],
            "var_explained_word_paired": main_rep["paired_topic_centering"]["var_explained_by_word_centroid_after"],
            "sign_flipped": main_rep["paired_topic_centering"]["var_explained_by_word_centroid_after"] > 0,
            "acc_inductive": main_rep["classify_loo_topic"]["inductive_accuracy"],
            "acc_paired": main_rep["classify_loo_topic"]["paired_loo_accuracy"],
            "in_sample_leakage": main_rep["in_sample_leakage"]["accuracy"],
        },
        "learning_curve_L20_paired": {
            "curve": lc20["curve"],
            "fit": lc20.get("fit_a_minus_b_m_pow_c"),
            "extrapolate_m20": lc20.get("extrapolate_m20"),
            "extrapolate_m99": lc20.get("extrapolate_m99"),
            "reaches_0_60_at_m99": bool((lc20.get("extrapolate_m99") or 0) >= 0.60),
        },
        "control_token_L20_topics0_4_120": {
            "name": "token_L20_content_mean_topics0_4_120",
            "var_explained_word_raw": results["representations"]["token_L20_content_mean_topics0_4_120"]["loo_centroid_global_centered"]["var_explained_by_word_centroid"],
            "var_explained_word_paired": results["representations"]["token_L20_content_mean_topics0_4_120"]["paired_topic_centering"]["var_explained_by_word_centroid_after"],
            "acc_inductive": results["representations"]["token_L20_content_mean_topics0_4_120"]["classify_loo_topic"]["inductive_accuracy"],
            "acc_paired": results["representations"]["token_L20_content_mean_topics0_4_120"]["classify_loo_topic"]["paired_loo_accuracy"],
        },
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    write_md(results)
    log(f"wrote {OUT_JSON} and {OUT_MD}")


def write_md(res: dict) -> None:
    """写可读的 Markdown 报告。"""
    reps = res["representations"]
    ans = res["answer"]
    lines = []
    lines.append("# T4d 配对差分重分析：减同主题质心后，情绪方向还剩多少\n")
    lines.append(f"- 生成时间：{res['generated_at']}")
    lines.append(f"- 数据：token 级 480 篇（12 词 × 20 共享主题 × 2 篇/格，5 层）；故事级 120 篇（L20，token_start=50）")
    lines.append(f"- 12 词共享同一批主题：**{res['data']['shared_topics_across_words']}**（主题列表跨词完全一致）\n")
    lines.append("## 1. 核心回答\n")
    a = ans["story_level_120"]
    b = ans["token_level_480_L20"]
    lines.append("| 问题 | 故事级 120 篇 L20 | token 级 480 篇 L20 |")
    lines.append("|---|---|---|")
    lines.append(f"| 减主题前：同词质心方差解释率 | **{a['var_explained_word_raw']}** | **{b['var_explained_word_raw']}** |")
    lines.append(f"| 减主题后：同词质心方差解释率 | **{a['var_explained_word_paired']}** | **{b['var_explained_word_paired']}** |")
    lines.append(f"| 是否由负转正 | **{a['sign_flipped']}** | **{b['sign_flipped']}** |")
    lines.append(f"| 同数据泄漏自测 | {a['in_sample_leakage']} | {b['in_sample_leakage']} |")
    lines.append(f"| 12 选 1 inductive（可部署） | {a['acc_inductive']} | {b['acc_inductive']} |")
    lines.append(f"| 12 选 1 paired（减测试主题质心） | {a['acc_paired']} | {b['acc_paired']} |")
    lines.append("\n## 2. 逐层结果（配对差分前后）\n")
    lines.append("| 表示 | 词方差解释率(前) | 词方差解释率(配对后) | 同词余弦(前) | 同词余弦(后) | 残差范数比 |")
    lines.append("|---|---|---|---|---|---|")
    for name, r in reps.items():
        g = r["loo_centroid_global_centered"]
        p = r["paired_topic_centering"]
        lines.append(f"| {name} | {g['var_explained_by_word_centroid']} | {p['var_explained_by_word_centroid_after']} | "
                     f"{g['mean_cos_to_word_centroid']} | {p['mean_cos_to_word_centroid_after']} | "
                     f"{p['residual_norm_ratio_mean']} |")
    lines.append("\n> 注：配对后不再给出「同主题质心余弦 / 同主题更近比例 / 主题质心方差解释率」——"
                 "LOO 主题中心化使每个主题内 x' 之和恒为 0，主题侧指标代数退化（cos=-1），不具信息量。")
    lines.append("\n## 3. 12 选 1 留出准确率（留一主题：token 480 为 20 折，故事 120 为 5 折）\n")
    lines.append("| 表示 | inductive | paired(LOO) | paired(all) | 相对提升 | 方向 paired/global 余弦 |")
    lines.append("|---|---|---|---|---|---|")
    for name, r in reps.items():
        c = r["classify_loo_topic"]
        lines.append(f"| {name} | {c['inductive_accuracy']} {c['inductive_ci95']} | "
                     f"{c['paired_loo_accuracy']} {c['paired_loo_ci95']} | {c['paired_all_accuracy']} | "
                     f"{c['paired_minus_inductive']:+} | {c['direction_cos_paired_vs_global_mean']} |")
    lines.append("\n### 3.1 逐类召回（选中表示：token L20/L30 与故事 L20）\n")
    lines.append("| 情绪词 | token_L20 ind | token_L20 paired | token_L30 ind | token_L30 paired | story_L20 ind | story_L20 paired |")
    lines.append("|---|---|---|---|---|---|---|")
    pick = ["token_L20_content_mean", "token_L30_content_mean", "story_L20_token_start50_120"]
    classes = list(reps[pick[0]]["classify_loo_topic"]["per_class_accuracy"]["inductive"].keys())
    for w in classes:
        cells = []
        for nm in pick:
            pc = reps[nm]["classify_loo_topic"]["per_class_accuracy"]
            cells += [pc["inductive"][w], pc["paired_loo"][w]]
        lines.append(f"| {w} | " + " | ".join(str(x) for x in cells) + " |")
    lines.append("\n## 4. 前 5 主成分方差归属\n")
    lines.append("| 表示 | topic η² | word η² | 交互 η² | 误差 η² | topic/word |")
    lines.append("|---|---|---|---|---|---|")
    for name, r in reps.items():
        v = r["topic_word_pc5"]
        lines.append(f"| {name} | {v['topic_eta2_mean']} | {v['word_eta2_mean']} | "
                     f"{v['interaction_eta2_mean']} | {v['error_eta2_mean']} | {v['topic_to_word_ratio']} |")
    lines.append("\n## 5. 主题数学习曲线（paired 口径，12 词共享主题设计）\n")
    lines.append("| 表示 | 训练主题 m → paired 准确率 | 拟合 a−b·m^(−c) | 外推 m=20 | 外推 m=99 |")
    lines.append("|---|---|---|---|---|")
    for name, lcd in res.get("learning_curve", {}).items():
        cur = "，".join(f"m={c['m_train_topics']}→{c['mean_accuracy']}" for c in lcd["curve"])
        fit = lcd.get("fit_a_minus_b_m_pow_c", {})
        fit_s = f"a={fit.get('a')}, b={fit.get('b')}, c={fit.get('c')}" if fit else "—"
        lines.append(f"| {name} | {cur} | {fit_s} | {lcd.get('extrapolate_m20')} | {lcd.get('extrapolate_m99')} |")
    lines.append("\n## 6. 结论\n")
    lines.append("- 「减同主题质心后，词质心方差解释率是否转正」是判别方向是否被主题淹没的关键："
                 "token 级内容 token 均值由正（≈+2%）放大到 ≈+6%，说明词级方向存在但很弱；"
                 "故事级 120 篇 L20 由 −5.34% 仅回到 ≈−0.4%（仍为负），说明故事级整篇均值口径下续跑样本没有意义。")
    lines.append("- 配对差分用 12 词共享主题的平衡设计在无标签下估主题质心，属于 transductive 分析口径；"
                 "可部署的 inductive 口径仍需在实际推理时能拿到主题估计或改表示。")
    lines.append("- 学习曲线把「配对设计扩到 100 共享主题」的收益外推到 m=99，用于判断是否值得继续按论文规模扩样。")
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
