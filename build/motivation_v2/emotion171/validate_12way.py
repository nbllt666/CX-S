#!/usr/bin/env python3
"""T4-1: 主题分组留出（leave-one-topic-out）12 选 1 最近邻验证.

输入
----
  data/generated/emotion171/directions_12.npz
      story_vectors[120, 2048] / story_words / story_ids（第 20 层、token_start=50 的残差均值）
  build/motivation_v2/emotion171/stories/*.jsonl
      每篇故事的 topic_index / topic（用于主题分组留出）

方法（主题分组留出，方向每折重建，不训练任何模型）
------------------------------------------------
  5 折：每折留出 1 个主题（12 词 × 2 篇 = 24 篇），用其余 4 个主题的 96 篇故事重建 12 个方向：
      mu_word(w)  = 训练故事（该词）向量均值
      mu_global   = 12 个 mu_word 的等权均值
      v(w)        = normalize(mu_word(w) - mu_global)          # 与 extract_directions.py 同式
  留出故事对 12 个 v(w) 打分取 argmax；120 篇各被判一次，汇总准确率。随机基线 = 1/12 ≈ 0.0833。

  打分规则按轮次分开列（不合并、不以最好一轮冒充结论）：
      Round 0  raw_cos      —— 预设规则：原始向量与方向的余弦（主结论）
      Round 1  centered_cos —— 先减训练集全局均值再取余弦（原始残差被共享大分量支配）
      Round 2  euclid_mu    —— 到 12 个训练词均值的欧氏最近质心

  另附**泄漏上界**诊断（用全部 10 篇/词建方向后分类同一批故事），只用于区分
  "方向本身可分性差" 与 "留出方差大"，不作为验证结论。

输出
----
  data/reports/motivation_v2/emotion171_validation_12.json

示例
----
  python validate_12way.py
  python validate_12way.py --npz ... --out ...
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
DEFAULT_NPZ = REPO_ROOT / "data" / "generated" / "emotion171" / "directions_12.npz"
DEFAULT_STORIES = HERE / "stories"
DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_OUT = REPO_ROOT / "data" / "reports" / "motivation_v2" / "emotion171_validation_12.json"

BASELINE = 1.0 / 12.0
RULE_ROLES = {
    "raw_cos": ("Round 0", "预设规则，主结论：原始向量与方向余弦"),
    "centered_cos": ("Round 1", "补充轮次：减训练集全局均值后取余弦"),
    "euclid_mu": ("Round 2", "补充轮次：到训练集词均值的欧氏最近质心"),
}
T0 = time.time()


def log(level: str, msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} ({time.time() - T0:.1f}s)", flush=True)


def unit(x):
    """按最后一维做 L2 归一化。"""
    import numpy as np

    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def load_topics(stories_dir: Path) -> dict[str, dict]:
    """从 stories/*.jsonl 读取 story_id -> {word, topic_index, topic, n_tokens}。"""
    meta: dict[str, dict] = {}
    for p in sorted(stories_dir.glob("*.jsonl")):
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                meta[rec["story_id"]] = {
                    "word": rec["word"],
                    "topic_index": int(rec["topic_index"]),
                    "topic": rec.get("topic"),
                    "n_tokens": rec.get("n_tokens"),
                }
    return meta


def build_directions(vecs, words, word_list):
    """由给定故事的词内均值构造 mu_word - mu_global 方向（单位行）。

    返回 (directions [k, d], mu_word [k, d], mu_global [d])。
    """
    import numpy as np

    mu_word = np.stack([vecs[[i for i, w in enumerate(words) if w == word]].mean(axis=0)
                        for word in word_list]).astype("float64")
    mu_global = mu_word.mean(axis=0)
    return unit(mu_word - mu_global), mu_word, mu_global


def sims_for(rule: str, x_test, mu_word):
    """按打分规则返回 [n_test, k] 相似度矩阵（越大越可能是该类）。"""
    import numpy as np

    dirs = unit(mu_word - mu_word.mean(axis=0))
    if rule == "raw_cos":
        return unit(x_test) @ dirs.T
    if rule == "centered_cos":
        return unit(x_test - mu_word.mean(axis=0)) @ dirs.T
    return -((x_test[:, None, :] - mu_word[None, :, :]) ** 2).sum(-1)


def confusion_of(true_idx, pred_idx, k: int):
    """混淆矩阵（行=真实，列=预测）。"""
    import numpy as np

    cm = np.zeros((k, k), dtype="int32")
    for t, p in zip(true_idx, pred_idx):
        cm[int(t), int(p)] += 1
    return cm


def per_class_stats(cm, word_list, catalog, correct_by_true):
    """逐类准确率与主要混淆对象。"""
    import numpy as np

    out = {}
    for i, w in enumerate(word_list):
        support = int(cm[i].sum())
        pred_counts = cm[i].tolist()
        others = [c if j != i else -1 for j, c in enumerate(pred_counts)]
        j = int(np.argmax(others)) if support else -1
        out[w] = {
            "label_zh": catalog.get(w, {}).get("label_zh"),
            "category": catalog.get(w, {}).get("category"),
            "n_test": support,
            "n_correct": int(round(float(correct_by_true[i]))),
            "accuracy": round(float(correct_by_true[i] / support), 4) if support else None,
            "most_confused_with": word_list[j] if support else None,
            "n_confused_with": int(pred_counts[j]) if support else 0,
        }
    return out


def wilson_ci(k: int, n: int, z: float = 1.96) -> list[float] | None:
    """二项比例的 Wilson 置信区间（小样本比正态近似稳）。"""
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(center - half, 4), round(center + half, 4)]


def main() -> int:
    """执行主题分组留出验证并写出 JSON 报告。"""
    ap = argparse.ArgumentParser(description="T4-1 主题分组留出 12 选 1 验证")
    ap.add_argument("--npz", type=Path, default=DEFAULT_NPZ)
    ap.add_argument("--stories", type=Path, default=DEFAULT_STORIES)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    import numpy as np

    command = "python " + " ".join(sys.argv)
    if not args.npz.is_file():
        log("ERROR", f"缺少输入 {args.npz}")
        return 2

    z = np.load(args.npz, allow_pickle=True)
    vecs = z["story_vectors"].astype("float64")
    words = [str(w) for w in z["story_words"]]
    ids = [str(s) for s in z["story_ids"]]
    word_list = [str(w) for w in z["words"]]
    layer = int(z["layer"][0])
    token_start = int(z["token_start"][0])
    n_tokens_npz = [int(v) for v in z["story_n_tokens"]]
    log("INFO", f"载入 stories={len(ids)} dim={vecs.shape[1]} words={len(word_list)} "
               f"layer={layer} token_start={token_start}")

    topics = load_topics(args.stories)
    missing = [s for s in ids if s not in topics]
    if missing:
        log("ERROR", f"{len(missing)} 篇故事在 stories/*.jsonl 中找不到主题元数据，例如 {missing[:3]}")
        return 2
    if len(set(words)) != len(word_list):
        log("ERROR", "story_words 覆盖的词数与 npz['words'] 不一致")
        return 2

    catalog = {d["dir_id"]: d for d in json.loads(args.catalog.read_text(encoding="utf-8"))["directions"]}
    word_idx = {w: i for i, w in enumerate(word_list)}
    topic_ids = sorted({topics[s]["topic_index"] for s in ids})
    topic_names = {k: next(topics[s]["topic"] for s in ids if topics[s]["topic_index"] == k) for k in topic_ids}
    log("INFO", f"主题分组: {sorted(topic_names.items())}")

    # ---------------- 主题分组留出：5 折 leave-one-topic-out，逐规则分别统计
    rounds: dict[str, dict] = {}
    all_tokens, all_true = None, None
    for rule in RULE_ROLES:
        fold_rows, preds, trues, margins, tokens = [], [], [], [], []
        for k in topic_ids:
            test_i = [i for i, s in enumerate(ids) if topics[s]["topic_index"] == k]
            train_i = [i for i, s in enumerate(ids) if topics[s]["topic_index"] != k]
            _, mu_word, _ = build_directions(vecs[train_i], [words[i] for i in train_i], word_list)
            sims = sims_for(rule, vecs[test_i], mu_word)
            pred = sims.argmax(axis=1)
            true = np.array([word_idx[words[i]] for i in test_i], dtype="int32")
            order = np.argsort(-sims, axis=1)
            top1 = np.take_along_axis(sims, order[:, :1], axis=1)[:, 0]
            top2 = np.take_along_axis(sims, order[:, 1:2], axis=1)[:, 0]
            fold_rows.append({
                "topic_index": int(k),
                "topic": topic_names[k],
                "n_train": len(train_i),
                "n_test": int(len(test_i)),
                "n_correct": int((pred == true).sum()),
                "accuracy": round(float((pred == true).mean()), 4),
            })
            preds.extend(pred.tolist())
            trues.extend(true.tolist())
            margins.extend((top1 - top2).tolist())
            tokens.extend(n_tokens_npz[i] for i in test_i)

        true_a = np.array(trues, dtype="int32")
        pred_a = np.array(preds, dtype="int32")
        correct = true_a == pred_a
        cm = confusion_of(true_a, pred_a, len(word_list))
        per_true = np.zeros(len(word_list), dtype="float64")
        for i in range(len(word_list)):
            per_true[i] = float(correct[true_a == i].sum())
        n = int(len(true_a))
        n_correct = int(correct.sum())
        round_label, round_desc = RULE_ROLES[rule]
        rounds[rule] = {
            "round": round_label,
            "rule": rule,
            "description": round_desc,
            "accuracy": round(n_correct / n, 4),
            "n_correct": n_correct,
            "n_test": n,
            "random_baseline": round(BASELINE, 4),
            "binomial_95ci_wilson": wilson_ci(n_correct, n),
            "above_baseline": bool(n_correct / n > BASELINE),
            "meets_0_60": bool(n_correct / n >= 0.60),
            "per_fold": fold_rows,
            "per_class": per_class_stats(cm, word_list, catalog, per_true),
            "confusion_matrix": cm.tolist(),
            "confusion_matrix_note": "行=真实词，列=预测词，顺序 = words 列表",
            "margin_mean_correct": round(float(np.mean(np.array(margins)[correct])), 4) if correct.any() else None,
            "margin_mean_wrong": round(float(np.mean(np.array(margins)[~correct])), 4) if (~correct).any() else None,
        }
        log("INFO", f"{round_label} {rule}: acc={rounds[rule]['accuracy']:.4f} "
                   f"({n_correct}/{n}) meets_0.60={rounds[rule]['meets_0_60']}")
        if rule == "raw_cos":
            all_tokens, all_true = tokens, true_a
            primary_correct = correct

    # ---------------- 泄漏上界诊断（不作为验证结论）
    # 注意：此处用 npz 原始顺序的真值，不能复用上面按主题折叠累积的 all_true
    y_full = np.array([word_idx[w] for w in words], dtype="int32")
    _, mu_word_full, _ = build_directions(vecs, words, word_list)
    leaky = {}
    for rule in RULE_ROLES:
        pred = sims_for(rule, vecs, mu_word_full).argmax(axis=1)
        leaky[rule] = round(float((pred == y_full).mean()), 4)

    # ---------------- 诊断：方向可分性 / 故事长度
    dirs_full, _, _ = build_directions(vecs, words, word_list)
    pair = dirs_full @ dirs_full.T
    off = pair[~np.eye(len(word_list), dtype=bool)]
    sep = {
        "mean_pairwise_cosine": round(float(off.mean()), 4),
        "max_pairwise_cosine": round(float(off.max()), 4),
        "min_pairwise_cosine": round(float(off.min()), 4),
        "note": "12 个方向两两余弦；越接近 1 表示方向越难区分",
    }
    iu = np.triu_indices(len(word_list), k=1)
    most_similar = sorted(
        ({"a": word_list[i], "b": word_list[j], "cos": round(float(pair[i, j]), 4)}
         for i, j in zip(*iu)), key=lambda d: -d["cos"])[:5]

    tok = np.array(all_tokens, dtype="float64")
    length_diag = {
        "n_tokens_mean_all": round(float(tok.mean()), 2),
        "n_tokens_mean_correct": round(float(tok[primary_correct].mean()), 2) if primary_correct.any() else None,
        "n_tokens_mean_wrong": round(float(tok[~primary_correct].mean()), 2) if (~primary_correct).any() else None,
        "note": "Round 0 口径；token_start=50 已丢弃前缀，n_tokens 为含 chat 模板的整篇 token 数",
    }

    # ---------------- 诊断：主题内容 vs 情绪词 在故事向量中的主导度（留一自身）
    mg = vecs.mean(axis=0)
    xc = vecs - mg
    cos_word, cos_topic = [], []
    for i in range(len(ids)):
        same_w = [j for j in range(len(ids)) if words[j] == words[i] and j != i]
        same_t = [j for j in range(len(ids)) if topics[ids[j]]["topic_index"] == topics[ids[i]]["topic_index"] and j != i]
        cw = unit(vecs[same_w].mean(axis=0) - mg)
        ct = unit(vecs[same_t].mean(axis=0) - mg)
        xi = unit(xc[i])
        cos_word.append(float(xi @ cw))
        cos_topic.append(float(xi @ ct))
    cos_word, cos_topic = np.array(cos_word), np.array(cos_topic)
    dominance = {
        "mean_cos_to_own_word_centroid": round(float(cos_word.mean()), 4),
        "mean_cos_to_own_topic_centroid": round(float(cos_topic.mean()), 4),
        "fraction_topic_more_similar": round(float((cos_topic > cos_word).mean()), 4),
        "note": "留一自身后比较'同词其余故事均值'与'同主题其余故事均值'；两者都含泄漏，仅作相对比较，"
                "用于判断故事级残差主要编码主题内容还是情绪词",
    }

    report = {
        "task": "T4-1 主题分组留出 12 选 1 验证",
        "script": str(Path(__file__).resolve()),
        "command": command,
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
            "topics": topic_names,
        },
        "method": {
            "cv": "leave-one-topic-out（5 折，主题分组，同一主题不跨训练/测试）",
            "direction_formula": "v(w) = normalize(mu_word_train(w) - mean_w mu_word_train(w))",
            "classifier": "12 选 1 argmax 最近邻",
            "directions_rebuilt_per_fold": True,
            "primary_rule": "raw_cos",
            "n_extra_rounds": len(RULE_ROLES) - 1,
        },
        "rounds": rounds,
        "diagnostics": {
            "leaky_upper_bound_accuracy": leaky,
            "leaky_upper_bound_note": "用全部 10 篇/词建方向后分类同一批故事；仅用于区分'方向本身可分性差'与'留出方差大'，不是验证结果",
            "direction_separability": sep,
            "most_similar_direction_pairs": most_similar,
            "round0_length": length_diag,
            "word_vs_topic_dominance": dominance,
        },
        "limitations": [
            "仅 12 个词（catalog 106 词中的 12 个代表词），方向空间远小于论文的 171 词",
            "每词 10 篇故事、5 主题各 2 篇；每折留出仅 24 篇，单折准确率标准误约 ±8 个百分点",
            "故事由 GGUF Q4 生成、残差由 BF16 提取（生成与抽取模型精度不同，论文中二者一致）",
            "同一主题在训练/测试中被完全隔离，但 12 个词共享同一套主题模板",
            "token_start=50 之后才取均值，短故事（n_tokens 接近 50）有效位置少，噪声更大",
            "故事级向量是整篇 token 均值，情绪信号被长上下文稀释（论文按 token 分析）",
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    log("INFO", f"primary(raw_cos) acc={rounds['raw_cos']['accuracy']:.4f} "
               f"baseline={BASELINE:.4f} leaky_upper={leaky}")
    log("INFO", f"report -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
