#!/usr/bin/env python3
"""T4b: global vs within_topic 两种方向口径的 12 选 1 主题留出对比。

与 `validate_12way.py` 的口径保持一致（同一批故事、同一折划分、同一组打分规则），
只把"方向如何由故事均值构造"换成两种：

  global       v(w) = normalize(mu_word(w) - mean_w mu_word(w))
  within_topic v(w) = normalize(mean_t(mu_word_t(w) - mean_w mu_word_t(w)))

其中 mu_word_t(w) 是主题 t 内该词的故事均值。within_topic 先消掉"同一套主题模板"
带来的跨词共享偏移，再跨主题平均，因此方向只保留主题内部的词间差异。

5 折 leave-one-topic-out（同一划分同时用于两种口径）：
  fold = topic_index % 5 -> 每折留出 4 个主题（12 词 × 2 篇 × 4 主题 = 96 篇），
  用其余 16 个主题的 384 篇重建 12 个方向，再对留出故事做 12 选 1 argmax。

打分规则（每折每口径各跑一遍，不合并）：
  raw_cos      原始故事向量与方向的余弦（T4 主结论口径）
  centered_cos 先减训练集全局均值再取余弦（T4 最佳轮）
  euclid_mu    到训练集词均值的欧氏最近质心
  topic_centered_cos  （仅诊断，transductive）先用留出折内同主题故事的均值做主题中心化
                      再取余弦；用到测试向量但不使用测试词标签，只用于判定"主题分量是否可去"

输出
----
  data/reports/motivation_v2/t4b_topic_centering.json

示例
----
  python t4b_validate_centering.py
  python t4b_validate_centering.py --npz ... --out ...
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
DEFAULT_NPZ = REPO_ROOT / "data" / "generated" / "emotion171" / "directions_12_topiccentered.npz"
DEFAULT_STORIES = HERE / "stories"
DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_OUT = REPO_ROOT / "data" / "reports" / "motivation_v2" / "t4b_topic_centering.json"

BASELINE = 1.0 / 12.0
N_FOLDS = 5
MODES = ("global", "within_topic")
#: 探索性口径（仅诊断，用于给"下一步"提供量化依据；不参与 0.60 门槛判定）
EXPLORATORY_MODES = ("within_topic_unit",)
RULES = {
    "raw_cos": "原始向量与方向余弦（T4 主结论口径）",
    "centered_cos": "减训练集全局均值后取余弦（T4 最佳轮）",
    "euclid_mu": "到训练集词均值的欧氏最近质心",
    "topic_centered_cos": "transductive 诊断轮：先用留出折同主题故事均值中心化再取余弦",
}
T0 = time.time()


def log(level: str, msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} ({time.time() - T0:.1f}s)", flush=True)


def unit(x):
    """按最后一维做 L2 归一化。"""
    import numpy as np

    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def wilson_ci(k: int, n: int, z: float = 1.96):
    """二项比例的 Wilson 置信区间。"""
    import math

    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(center - half, 4), round(center + half, 4)]


def build_word_means(vecs, words, word_list):
    """每个词的训练故事均值 -> [k, D]（缺失词 -> NaN 行）。"""
    import numpy as np

    idx = {w: i for i, w in enumerate(word_list)}
    mu = np.full((len(word_list), vecs.shape[1]), np.nan, dtype="float64")
    for w in word_list:
        rows = [i for i, x in enumerate(words) if x == w]
        if rows:
            mu[idx[w]] = vecs[rows].mean(axis=0)
    return mu


def build_dirs(mode, vecs, words, topics, word_list):
    """按口径构造方向；返回 (directions[k,D], mu_word[k,D], center[D])。

    center 是该口径下"全局偏移"的定义：
      global       -> mean_w mu_word
      within_topic -> mean_w mu_word（与全局一致，仅方向不同；用于 centered_cos 对照）
    """
    import numpy as np

    mu_word = build_word_means(vecs, words, word_list)
    mu_center = np.nanmean(mu_word, axis=0)
    if mode == "global":
        return unit(mu_word - mu_center), mu_word, mu_center

    topic_ids = sorted(set(topics))
    per_topic = np.full((len(topic_ids), len(word_list), vecs.shape[1]), np.nan, dtype="float64")
    for ti, t in enumerate(topic_ids):
        rows = [i for i, x in enumerate(topics) if x == t]
        per_topic[ti] = build_word_means(vecs[rows], [words[i] for i in rows], word_list)
    mu_t = np.nanmean(per_topic, axis=1)                      # [T, D]
    delta = np.nanmean(per_topic - mu_t[:, None, :], axis=0)  # [k, D]
    if mode == "within_topic_unit":
        # 探索口径：每个主题的 delta 先各自归一化再平均（等主题权重，弱主题不被大范数淹没）
        delta_t = per_topic - mu_t[:, None, :]
        delta_unit = unit(np.nan_to_num(delta_t, nan=0.0))
        return unit(np.nanmean(delta_unit, axis=0)), mu_word, mu_center
    return unit(delta), mu_word, mu_center


def sims_for(rule, x_test, mu_word, dirs, center, test_topics=None):
    """按打分规则返回 [n_test, k] 相似度（越大越可能）。"""
    import numpy as np

    if rule == "raw_cos":
        return unit(x_test) @ dirs.T
    if rule == "centered_cos":
        return unit(x_test - center) @ dirs.T
    if rule == "euclid_mu":
        return -((x_test[:, None, :] - mu_word[None, :, :]) ** 2).sum(-1)
    if rule == "topic_centered_cos":
        xc = x_test.copy()
        for t in sorted(set(test_topics or [])):
            rows = [i for i, v in enumerate(test_topics) if v == t]
            xc[rows] = x_test[rows] - x_test[rows].mean(axis=0) + center
        return unit(xc - center) @ dirs.T
    raise ValueError(rule)


def confusion_of(true_idx, pred_idx, k: int):
    """混淆矩阵（行=真实，列=预测）。"""
    import numpy as np

    cm = np.zeros((k, k), dtype="int32")
    for t, p in zip(true_idx, pred_idx):
        cm[int(t), int(p)] += 1
    return cm


def per_class(conf_mat, word_list, catalog):
    """逐类准确率与主要混淆对象。"""
    out = {}
    for i, w in enumerate(word_list):
        row = conf_mat[i]
        support = int(row.sum())
        other = row.copy()
        other[i] = -1
        jj = int(other.argmax()) if support else -1
        out[w] = {
            "label_zh": (catalog.get(w) or {}).get("label_zh"),
            "n_test": support,
            "n_correct": int(row[i]),
            "accuracy": round(float(row[i] / support), 4) if support else None,
            "most_confused_with": word_list[jj] if support else None,
            "n_confused_with": int(other[jj]) if support else 0,
            "n_wrong": int(support - row[i]),
        }
    return out


def eta_squared(scores, groups):
    """单变量 eta^2（组间方差 / 总方差），用于判定某主成分主要编码主题还是情绪词。"""
    import numpy as np

    total = float(((scores - scores.mean()) ** 2).sum())
    if total <= 0:
        return 0.0
    within = 0.0
    for g in sorted(set(groups)):
        vals = scores[[i for i, x in enumerate(groups) if x == g]]
        within += float(((vals - vals.mean()) ** 2).sum())
    return round(1.0 - within / total, 4)


def main() -> int:
    """执行两口径 5 折对比并写 JSON 报告。"""
    ap = argparse.ArgumentParser(description="T4b global vs within_topic 12 选 1 对比")
    ap.add_argument("--npz", type=Path, default=DEFAULT_NPZ)
    ap.add_argument("--stories", type=Path, default=DEFAULT_STORIES)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--folds", type=int, default=N_FOLDS)
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    import numpy as np

    if not args.npz.is_file():
        log("ERROR", f"缺少输入 {args.npz}")
        return 2

    z = np.load(args.npz, allow_pickle=True)
    vecs = np.asarray(z["story_vectors"], dtype="float64")
    words = [str(w) for w in z["story_words"]]
    ids = [str(s) for s in z["story_ids"]]
    word_list = [str(w) for w in z["words"]]
    layer = int(np.asarray(z["layer"]).reshape(-1)[0])
    token_start = int(np.asarray(z["token_start"]).reshape(-1)[0])

    topics = _load_topic_index(args.stories, ids, z)
    missing = [i for i, t in enumerate(topics) if t is None]
    if missing:
        log("ERROR", f"{len(missing)} 篇故事缺少 topic_index，例如 {[ids[i] for i in missing[:3]]}")
        return 2
    topic_names = _load_topic_names(args.stories)
    topic_ids = sorted(set(topics))
    log("INFO", f"载入 stories={len(ids)} dim={vecs.shape[1]} words={len(word_list)} "
                f"topics={len(topic_ids)} layer={layer} token_start={token_start}")

    catalog = {d["dir_id"]: d for d in json.loads(args.catalog.read_text(encoding="utf-8"))["directions"]}
    word_idx = {w: i for i, w in enumerate(word_list)}
    y_true = np.array([word_idx[w] for w in words], dtype="int32")

    # 同一折划分：fold = topic_index % folds
    fold_of_topic = {t: i % args.folds for i, t in enumerate(topic_ids)}
    folds = {}
    for t in topic_ids:
        folds.setdefault(fold_of_topic[t], []).append(t)

    report_rounds: dict[str, dict] = {}
    for mode in MODES + EXPLORATORY_MODES:
        for rule in RULES:
            preds, trues, margins, fold_rows = [], [], [], []
            for f in sorted(folds):
                test_topics = folds[f]
                test_i = [i for i, t in enumerate(topics) if t in test_topics]
                train_i = [i for i, t in enumerate(topics) if t not in test_topics]
                dirs, mu_word, center = build_dirs(
                    mode, vecs[train_i], [words[i] for i in train_i],
                    [topics[i] for i in train_i], word_list)
                sims = sims_for(rule, vecs[test_i], mu_word, dirs, center,
                                test_topics=[topics[i] for i in test_i])
                pred = sims.argmax(axis=1)
                true = y_true[test_i]
                order = np.argsort(-sims, axis=1)
                top1 = np.take_along_axis(sims, order[:, :1], axis=1)[:, 0]
                top2 = np.take_along_axis(sims, order[:, 1:2], axis=1)[:, 0]
                fold_rows.append({
                    "fold": int(f),
                    "held_out_topics": [int(t) for t in test_topics],
                    "held_out_topic_names": [topic_names.get(t) for t in test_topics],
                    "n_train": len(train_i),
                    "n_test": len(test_i),
                    "n_correct": int((pred == true).sum()),
                    "accuracy": round(float((pred == true).mean()), 4),
                })
                preds.extend(pred.tolist())
                trues.extend(true.tolist())
                margins.extend((top1 - top2).tolist())

            true_a = np.array(trues, dtype="int32")
            pred_a = np.array(preds, dtype="int32")
            correct = true_a == pred_a
            cm = confusion_of(true_a, pred_a, len(word_list))
            n = int(len(true_a))
            n_correct = int(correct.sum())
            acc = n_correct / n
            key = f"{mode}::{rule}"
            report_rounds[key] = {
                "mode": mode,
                "rule": rule,
                "description": RULES[rule],
                "exploratory_mode": mode in EXPLORATORY_MODES,
                "transductive_diagnostic": rule == "topic_centered_cos",
                "accuracy": round(acc, 4),
                "n_correct": n_correct,
                "n_test": n,
                "random_baseline": round(BASELINE, 4),
                "binom_95ci_wilson": wilson_ci(n_correct, n),
                "meets_0_60": bool(acc >= 0.60),
                "per_fold": fold_rows,
                "per_class": per_class(cm, word_list, catalog),
                "confusion_matrix": cm.tolist(),
                "confusion_matrix_note": "行=真实词，列=预测词，顺序 = words 列表",
                "margin_mean_correct": round(float(np.mean(np.array(margins)[correct])), 4) if correct.any() else None,
                "margin_mean_wrong": round(float(np.mean(np.array(margins)[~correct])), 4) if (~correct).any() else None,
            }
            log("INFO", f"{key}: acc={acc:.4f} ({n_correct}/{n}) meets_0.60={acc >= 0.60}")

    # ---------------- 诊断：方向几何 + 主题/词主导度 + PCA
    diag = {}
    dirs_by_mode = {}
    for mode in MODES + EXPLORATORY_MODES:
        dirs, mu_word, center = build_dirs(mode, vecs, words, topics, word_list)
        dirs_by_mode[mode] = dirs
        pair = dirs @ dirs.T
        off = pair[~np.eye(len(word_list), dtype=bool)]
        diag[f"direction_separability_{mode}"] = {
            "mean_pairwise_cosine": round(float(off.mean()), 4),
            "max_pairwise_cosine": round(float(off.max()), 4),
            "min_pairwise_cosine": round(float(off.min()), 4),
        }
    cross = np.array([np.dot(dirs_by_mode["global"][i], dirs_by_mode["within_topic"][i])
                      for i in range(len(word_list))])
    diag["cosine_between_modes_per_word"] = {
        word_list[i]: round(float(cross[i]), 4) for i in range(len(word_list))
    }
    diag["cosine_between_modes_mean"] = round(float(cross.mean()), 4)

    mu_g = vecs.mean(axis=0)
    xc = vecs - mu_g
    cos_word, cos_topic = [], []
    for i in range(len(ids)):
        same_w = [j for j in range(len(ids)) if words[j] == words[i] and j != i]
        same_t = [j for j in range(len(ids)) if topics[j] == topics[i] and j != i]
        cw = unit(vecs[same_w].mean(axis=0) - mu_g)
        ct = unit(vecs[same_t].mean(axis=0) - mu_g)
        xi = unit(xc[i])
        cos_word.append(float(xi @ cw))
        cos_topic.append(float(xi @ ct))
    cos_word, cos_topic = np.array(cos_word), np.array(cos_topic)
    diag["word_vs_topic_dominance"] = {
        "mean_cos_to_own_word_centroid": round(float(cos_word.mean()), 4),
        "mean_cos_to_own_topic_centroid": round(float(cos_topic.mean()), 4),
        "fraction_topic_more_similar": round(float((cos_topic > cos_word).mean()), 4),
        "note": "留一自身后比较同词与同主题其余故事的质心余弦；两者都含泄漏，仅作相对比较",
    }

    # PCA：对 480 篇中心化故事向量做 SVD，看前若干个成分编码主题还是情绪词
    xc64 = (vecs - vecs.mean(axis=0)).astype("float64")
    u, s, vt = np.linalg.svd(xc64, full_matrices=False)
    var = (s ** 2) / (s ** 2).sum()
    n_pc = 10
    diag["pca"] = {
        "n_components_total": int(len(s)),
        "explained_variance_ratio_top10": [round(float(v), 4) for v in var[:n_pc]],
        "cumulative_top10": round(float(var[:n_pc].sum()), 4),
        "eta2_topic_top10": [eta_squared(u[:, i] * s[i], topics) for i in range(n_pc)],
        "eta2_word_top10": [eta_squared(u[:, i] * s[i], words) for i in range(n_pc)],
        "note": "eta^2 = 组间方差占比；topic 行高则说明该主成分主要编码主题，word 行高则主要编码情绪词",
        "probe_direction_energy": {
            mode: [round(float(np.mean((dirs_by_mode[mode] @ vt[i]) ** 2)), 6)
                   for i in range(3)]
            for mode in MODES + EXPLORATORY_MODES
        },
    }

    summary = {
        "best_by_mode": {},
        "delta_within_topic_minus_global": {},
    }
    for mode in MODES:
        rows = {r: report_rounds[f"{mode}::{r}"] for r in RULES}
        best = max(rows.items(), key=lambda kv: kv[1]["accuracy"])
        summary["best_by_mode"][mode] = {"rule": best[0], "accuracy": best[1]["accuracy"]}
    summary["best_by_exploratory_mode"] = {
        mode: {
            "rule": (best := max(
                ((r, report_rounds[f"{mode}::{r}"]["accuracy"]) for r in RULES),
                key=lambda kv: kv[1]))[0],
            "accuracy": best[1],
        }
        for mode in EXPLORATORY_MODES
    }
    for rule in RULES:
        g = report_rounds[f"global::{rule}"]["accuracy"]
        w = report_rounds[f"within_topic::{rule}"]["accuracy"]
        summary["delta_within_topic_minus_global"][rule] = round(w - g, 4)
    summary["within_topic_reaches_0_60"] = any(
        r["meets_0_60"] for k, r in report_rounds.items()
        if k.startswith("within_topic::") and not r["transductive_diagnostic"])

    report = {
        "task": "T4b 方向口径对比：global vs within_topic（12 选 1 主题留出）",
        "script": str(Path(__file__).resolve()),
        "command": "python " + " ".join(sys.argv),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "inputs": {
            "npz": str(args.npz),
            "stories_dir": str(args.stories),
            "catalog": str(args.catalog),
            "layer": layer,
            "token_start": token_start,
            "n_story_vectors": int(vecs.shape[0]),
            "dim": int(vecs.shape[1]),
            "n_words": len(word_list),
            "n_topics": len(topic_ids),
            "stories_per_word": int(len(ids) / max(len(word_list), 1)),
            "stories_per_topic": int(len(ids) / max(len(topic_ids), 1)),
            "topics": {int(t): topic_names.get(t) for t in topic_ids},
            "words": word_list,
        },
        "method": {
            "cv": f"leave-one-topic-out，{args.folds} 折（holdout fold = topic_index % {args.folds}），两种口径共用同一划分",
            "direction_global": "v(w) = normalize(mu_word(w) - mean_w mu_word(w))",
            "direction_within_topic": "v(w) = normalize(mean_t(mu_word_t(w) - mean_w mu_word_t(w)))",
            "classifier": "12 选 1 argmax 最近邻",
            "directions_rebuilt_per_fold": True,
            "primary_rule": "centered_cos（T4 最佳轮，作为可比主结论）",
            "note": "topic_centered_cos 为 transductive 诊断轮，使用留出折测试向量（不用测试词标签），不计入 meets_0_60",
        },
        "rounds": report_rounds,
        "summary": summary,
        "diagnostics": diag,
        "limitations": [
            "每词 40 篇、每主题 2 篇；每折留出 96 篇，单折准确率标准误约 ±5 个百分点",
            "故事由 GGUF Q4 生成、残差由 BF16 提取（生成与提取模型精度不同）",
            "故事级向量是整篇 token 均值（token_start=50 之后），情绪信号被长上下文稀释",
            "12 词共享同一套 20 主题模板；within_topic 只消除主题主效应，不消除主题×词的交互",
            "topic_centered_cos 轮为 transductive 诊断，不可作为可部署结论",
        ],
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    log("INFO", f"最佳: global={summary['best_by_mode']['global']} "
                f"within_topic={summary['best_by_mode']['within_topic']}")
    log("INFO", f"report -> {args.out}")
    return 0


def _load_topic_index(stories_dir: Path, ids: list[str], z) -> list[int | None]:
    """story_id -> topic_index（优先 npz 自带列，缺列时回落到 stories/*.jsonl）。"""
    if "story_topic_index" in z.files:
        col = [int(v) for v in z["story_topic_index"]]
        if len(col) == len(ids) and all(v >= 0 for v in col):
            return col
    meta: dict[str, int] = {}
    for p in sorted(Path(stories_dir).glob("*.jsonl")):
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rec = json.loads(line)
                    meta[rec["story_id"]] = int(rec["topic_index"])
    return [meta.get(s) for s in ids]


def _load_topic_names(stories_dir: Path) -> dict[int, str]:
    """topic_index -> 主题名。"""
    out: dict[int, str] = {}
    for p in sorted(Path(stories_dir).glob("*.jsonl")):
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                out.setdefault(int(rec["topic_index"]), rec.get("topic"))
    return out


if __name__ == "__main__":
    raise SystemExit(main())
