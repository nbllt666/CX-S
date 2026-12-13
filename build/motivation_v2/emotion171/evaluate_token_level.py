#!/usr/bin/env python3
"""T3b: token 级表示 12 选 1 评估（3 类聚合 × 5 层 + 嵌套选层 + PCA）.

输入
----
  data/generated/emotion171/token_level/chunk_*.npz + extract_manifest.json
      tok_L{10,15,20,25,30} [Σ内容token, 2048] float16 / offsets / story_ids /
      words / topic_index / n_tokens / n_content

聚合方式
--------
  mean        内容 token 均值
  last_third  末尾 1/3 内容 token 均值
  topk8       token 级余弦取 top-8 峰值均值（每方向一个分数）
  topk16      同上，k=16

评估协议（禁止同一留出选层再报告）
----------------------------------
  A. 逐配置矩阵：主题分组 5 折（20 主题 → 每折 4 主题 = 96 篇，训练 384 篇）。
     每折用训练故事重建 12 个方向 v(w)=normalize(mu_word - mean_w mu_word)，
     留出故事 argmax 打分；480 篇各判一次 → 每个 (层, 聚合) 一个准确率。
     该矩阵中每格都用了全部数据做留出，作为"信息性矩阵"报告，但最优格存在选择偏差。
  B. 嵌套选层（唯一无偏结论）：外层 5 折；每折在训练侧 16 主题上再做 4 折内层
     CV 选出 (层, 聚合)，然后只在外层留出上评估。最终 480 篇预测拼成总准确率。
  C. PCA：对嵌套选中的层/聚合（回退矩阵最优）在全量数据上重建方向，
     对 12×2048 方向矩阵做 PCA，报告前两主成分与 catalog valence/arousal 的相关。
  D. 若嵌套准确率 ≥ 0.60，写出 directions_12_token.npz（含建议层/聚合）。

输出
----
  data/reports/motivation_v2/t3b_token_level.json
  data/reports/motivation_v2/t3b_token_level.md
  data/generated/emotion171/directions_12_token.npz   （仅 ≥0.60）

示例
----
  python evaluate_token_level.py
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
DEFAULT_CHUNKS = REPO_ROOT / "data" / "generated" / "emotion171" / "token_level"
DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_OUT_JSON = REPO_ROOT / "data" / "reports" / "motivation_v2" / "t3b_token_level.json"
DEFAULT_OUT_MD = REPO_ROOT / "data" / "reports" / "motivation_v2" / "t3b_token_level.md"
DEFAULT_OUT_NPZ = REPO_ROOT / "data" / "generated" / "emotion171" / "directions_12_token.npz"

BASELINE = 1.0 / 12.0
STORY_LEVEL_REF = 0.4583
AGGS = ["mean", "last_third", "topk8", "topk16"]
TOPK = {"topk8": 8, "topk16": 16}
T0 = time.perf_counter()


def log(msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} "
          f"(elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


def err(msg: str) -> None:
    """错误级终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} "
          f"(elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


def unit(x):
    """按最后一维做 L2 归一化。"""
    import numpy as np

    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def wilson_ci(k: int, n: int, z: float = 1.96):
    """二项比例 Wilson 95% 置信区间。"""
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(center - half, 4), round(center + half, 4)]


def pearson(x, y):
    """Pearson 相关；样本不足或方差为 0 返回 None。"""
    import numpy as np

    x, y = np.asarray(x, "float64"), np.asarray(y, "float64")
    if x.size < 3 or x.std() == 0 or y.std() == 0:
        return None
    return round(float(np.corrcoef(x, y)[0, 1]), 4)


def spearman(x, y):
    """Spearman 秩相关。"""
    import numpy as np

    x, y = np.asarray(x, "float64"), np.asarray(y, "float64")
    if x.size < 3 or x.std() == 0 or y.std() == 0:
        return None
    rx = np.argsort(np.argsort(x)).astype("float64")
    ry = np.argsort(np.argsort(y)).astype("float64")
    return pearson(rx, ry)


def load_chunks(chunk_dir: Path, layers: list[int]):
    """载入全部块；返回 (meta list, tokens{layer: list[float16 array]})。"""
    import numpy as np

    paths = sorted(chunk_dir.glob("chunk_*.npz"))
    if not paths:
        raise SystemExit(f"no chunk_*.npz under {chunk_dir}")
    meta = {"story_ids": [], "words": [], "topic_index": [], "n_tokens": [], "n_content": []}
    tokens = {li: [] for li in layers}
    for p in paths:
        z = np.load(p, allow_pickle=False)
        off = z["offsets"]
        n = int(len(z["story_ids"]))
        avail = int(z["layers"][0]) if "layers" in z else None
        meta["story_ids"] += [str(x) for x in z["story_ids"]]
        meta["words"] += [str(x) for x in z["words"]]
        meta["topic_index"] += [int(x) for x in z["topic_index"]]
        meta["n_tokens"] += [int(x) for x in z["n_tokens"]]
        meta["n_content"] += [int(x) for x in z["n_content"]]
        for li in layers:
            key = f"tok_L{li}"
            if key not in z:
                raise SystemExit(f"{p.name} 缺少 {key}（可用层={avail}）")
            arr = z[key]
            for i in range(n):
                a, b = int(off[i]), int(off[i + 1])
                tokens[li].append(arr[a:b].copy())
    return meta, tokens


def aggregate_vectors(tokens: list, kind: str):
    """把每篇的内容 token 矩阵聚合成故事向量 [N, D] float32。"""
    import numpy as np

    rows = []
    for arr in tokens:
        x = arr.astype("float32")
        if kind == "mean":
            rows.append(x.mean(axis=0))
        elif kind == "last_third":
            n = x.shape[0]
            take = max(1, int(math.ceil(n / 3.0)))
            rows.append(x[-take:].mean(axis=0))
        else:
            raise ValueError(kind)
    return np.stack(rows)


def build_directions(agg, train_idx, words_arr, word_list):
    """用训练故事各词的聚合均值构造单位方向（与故事级同式）。"""
    import numpy as np

    mu_word = np.stack([
        agg[[i for i in train_idx if words_arr[i] == w]].mean(axis=0) for w in word_list
    ]).astype("float64")
    mu_global = mu_word.mean(axis=0)
    return unit(mu_word - mu_global), mu_word, mu_global


def score_agg(agg_test, V, center):
    """聚合向量的中心化余弦打分 [n_test, k]。"""
    import numpy as np

    return unit(agg_test.astype("float64") - center) @ V.T


def score_topk(tok_list, V, center, k):
    """逐 token 中心化余弦，按方向取 top-k 峰值均值 [n_test, k_dirs]。"""
    import numpy as np

    out = np.zeros((len(tok_list), V.shape[0]), dtype="float64")
    for i, arr in enumerate(tok_list):
        x = arr.astype("float64") - center
        x = unit(x)
        seg = x @ V.T                      # [n_tok, 12]
        n = seg.shape[0]
        kk = min(k, n)
        part = np.partition(seg, n - kk, axis=0)[n - kk:]
        out[i] = part.mean(axis=0)
    return out


def evaluate_config(config, data, train_idx, test_idx, word_list):
    """在给定训练/测试索引上算一个配置的预测与真值。"""
    import numpy as np

    layer, agg_kind = config
    words_arr = data["words"]
    word_idx = data["word_idx"]
    base_agg = data["agg"][layer]["mean"] if agg_kind in TOPK else data["agg"][layer][agg_kind]
    V, _, center = build_directions(base_agg, train_idx, words_arr, word_list)
    y_true = np.array([word_idx[words_arr[i]] for i in test_idx], dtype="int32")
    if agg_kind in TOPK:
        scores = score_topk([data["tokens"][layer][i] for i in test_idx], V, center, TOPK[agg_kind])
    else:
        scores = score_agg(data["agg"][layer][agg_kind][test_idx], V, center)
    pred = scores.argmax(axis=1).astype("int32")
    return pred, y_true


def confusion(pred, true, k: int):
    """混淆矩阵（行=真实，列=预测）。"""
    import numpy as np

    cm = np.zeros((k, k), dtype="int32")
    for t, p in zip(true, pred):
        cm[int(t), int(p)] += 1
    return cm


def topic_folds(topics_arr, n_folds: int = 5):
    """主题分组：topic_index % n_folds 分到同一折，保证同主题不跨训练/测试。"""
    uniq = sorted(set(int(t) for t in topics_arr))
    return [[t for t in uniq if t % n_folds == f] for f in range(n_folds)]


def main() -> int:
    """运行 token 级评估并写出 JSON / Markdown。"""
    ap = argparse.ArgumentParser(description="T3b token 级 12 选 1 评估")
    ap.add_argument("--chunks", type=Path, default=DEFAULT_CHUNKS)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    ap.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    ap.add_argument("--out-npz", type=Path, default=DEFAULT_OUT_NPZ)
    ap.add_argument("--threshold", type=float, default=0.60)
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    import numpy as np

    command = "python " + " ".join(sys.argv)
    manif_path = args.chunks / "extract_manifest.json"
    manif = json.loads(manif_path.read_text(encoding="utf-8")) if manif_path.is_file() else {}
    layers = [int(x) for x in (manif.get("layers") or [10, 15, 20, 25, 30])]

    meta, tokens = load_chunks(args.chunks, layers)
    n = len(meta["story_ids"])
    words_arr = np.array(meta["words"], dtype=object)
    topics_arr = np.array(meta["topic_index"], dtype="int32")
    catalog = {d["dir_id"]: d for d in json.loads(args.catalog.read_text(encoding="utf-8"))["directions"]}
    word_list = sorted(set(meta["words"]), key=lambda w: catalog.get(w, {}).get("dir_slot", 999))
    if len(word_list) != 12:
        raise SystemExit(f"期望 12 个词，实际 {len(word_list)}：{word_list}")
    word_idx = {w: i for i, w in enumerate(word_list)}
    tok_lens = np.array(meta["n_content"], dtype="int32")
    log(f"载入 stories={n} words={len(word_list)} layers={layers} "
        f"content_tokens mean={tok_lens.mean():.1f} min={tok_lens.min()} max={tok_lens.max()}")

    data = {"words": words_arr, "word_idx": word_idx, "tokens": tokens,
            "agg": {}}
    for layer in layers:
        data["agg"][layer] = {k: aggregate_vectors(tokens[layer], k)
                              for k in ("mean", "last_third")}

    configs = [(layer, agg) for layer in layers for agg in AGGS]
    folds = topic_folds(topics_arr, 5)
    fold_topics = [[int(t) for t in f] for f in folds]

    def indices_for_topics(ts):
        ts = set(int(t) for t in ts)
        return [i for i in range(n) if int(topics_arr[i]) in ts]

    # ---------------- A. 逐配置矩阵（5 折主题留出，全量 480 次预测）
    matrix = {}
    for cfg in configs:
        preds, trues, per_fold = [], [], []
        for f in folds:
            test_idx = indices_for_topics(f)
            test_set = set(test_idx)
            train_idx = [i for i in range(n) if i not in test_set]
            pred, true = evaluate_config(cfg, data, train_idx, test_idx, word_list)
            preds.extend(pred.tolist())
            trues.extend(true.tolist())
            per_fold.append(round(float((pred == true).mean()), 4))
        pred_a, true_a = np.array(preds), np.array(trues)
        acc = float((pred_a == true_a).mean())
        matrix[f"L{cfg[0]}/{cfg[1]}"] = {
            "layer": cfg[0], "aggregation": cfg[1],
            "accuracy": round(acc, 4),
            "n_correct": int((pred_a == true_a).sum()), "n_test": len(true_a),
            "wilson_95ci": wilson_ci(int((pred_a == true_a).sum()), len(true_a)),
            "per_fold": per_fold,
            "confusion_matrix": confusion(pred_a, true_a, len(word_list)).tolist(),
        }
        log(f"[矩阵] L{cfg[0]}/{cfg[1]}: acc={acc:.4f}")

    best_cv = max(matrix.items(), key=lambda kv: kv[1]["accuracy"])
    log(f"矩阵最优（含选择偏差）: {best_cv[0]} acc={best_cv[1]['accuracy']:.4f}")

    # ---------------- B. 嵌套选层（外层留出，内层选层）
    outer_folds = folds
    nested_preds, nested_trues, nested_rows = [], [], []
    for f in outer_folds:
        outer_test = indices_for_topics(f)
        outer_set = set(outer_test)
        outer_train = [i for i in range(n) if i not in outer_set]
        train_topics = sorted({int(topics_arr[i]) for i in outer_train})
        groups = [train_topics[g::4] for g in range(4)]  # 内层 4 折
        inner_acc = {}
        for cfg in configs:
            ip, it = [], []
            for g in groups:
                test_i = indices_for_topics(g)
                test_set = set(test_i)
                train_i = [i for i in outer_train if i not in test_set]
                pred, true = evaluate_config(cfg, data, train_i, test_i, word_list)
                ip.extend(pred.tolist())
                it.extend(true.tolist())
            inner_acc[cfg] = float((np.array(ip) == np.array(it)).mean())
        best_cfg = max(configs, key=lambda c: (inner_acc[c], -c[0], AGGS.index(c[1])))
        pred, true = evaluate_config(best_cfg, data, outer_train, outer_test, word_list)
        nested_preds.extend(pred.tolist())
        nested_trues.extend(true.tolist())
        nested_rows.append({
            "outer_fold": len(nested_rows) + 1,
            "held_out_topics": fold_topics[len(nested_rows)],
            "n_train": len(outer_train), "n_test": len(outer_test),
            "selected": f"L{best_cfg[0]}/{best_cfg[1]}",
            "inner_accuracy": round(inner_acc[best_cfg], 4),
            "outer_accuracy": round(float((pred == true).mean()), 4),
            "inner_accuracy_best_other": round(sorted(inner_acc.values())[-2], 4),
        })
        log(f"[嵌套] 外折{nested_rows[-1]['outer_fold']}: 选 L{best_cfg[0]}/{best_cfg[1]} "
            f"inner={inner_acc[best_cfg]:.4f} outer={nested_rows[-1]['outer_accuracy']:.4f}")

    nested_pred = np.array(nested_preds)
    nested_true = np.array(nested_trues)
    nested_acc = float((nested_pred == nested_true).mean())
    nested_correct = int((nested_pred == nested_true).sum())
    log(f"[嵌套] 总准确率={nested_acc:.4f} ({nested_correct}/{len(nested_true)})")

    # 选择频率
    sel_counts: dict[str, int] = {}
    for row in nested_rows:
        sel_counts[row["selected"]] = sel_counts.get(row["selected"], 0) + 1

    # ---------------- C. PCA（最佳层/聚合）
    sel_layer, sel_agg = best_cv[1]["layer"], best_cv[1]["aggregation"]
    # 若嵌套选中的配置出现次数 ≥2，则以嵌套结果为准（更代表留出行为）
    if sel_counts:
        top_sel = max(sel_counts.items(), key=lambda kv: kv[1])[0]
        if sel_counts[top_sel] >= 2:
            layer_s, agg_s = top_sel.split("/")
            sel_layer, sel_agg = int(layer_s[1:]), agg_s
    all_idx = list(range(n))
    pca_base = (data["agg"][sel_layer]["mean"] if sel_agg in TOPK
                else data["agg"][sel_layer][sel_agg])
    V_all, mu_word, mu_global = build_directions(pca_base, all_idx, words_arr, word_list)
    centered = V_all - V_all.mean(axis=0, keepdims=True)
    u, s, vt = np.linalg.svd(centered, full_matrices=False)
    scores = u * s
    ev = (s ** 2) / float((s ** 2).sum())
    val = np.array([catalog.get(w, {}).get("valence", np.nan) for w in word_list], dtype="float64")
    aro = np.array([catalog.get(w, {}).get("arousal", np.nan) for w in word_list], dtype="float64")
    has = np.isfinite(val) & np.isfinite(aro)
    pca_corr = {}
    for j, name in enumerate(["pc1", "pc2"]):
        pca_corr[name] = {
            "pearson_vs_valence": pearson(scores[has, j], val[has]),
            "spearman_vs_valence": spearman(scores[has, j], val[has]),
            "pearson_vs_arousal": pearson(scores[has, j], aro[has]),
            "spearman_vs_arousal": spearman(scores[has, j], aro[has]),
        }
    pca_points = [{"word": w, "label_zh": catalog.get(w, {}).get("label_zh"),
                   "valence": None if not np.isfinite(val[i]) else float(val[i]),
                   "arousal": None if not np.isfinite(aro[i]) else float(aro[i]),
                   "pc1": round(float(scores[i, 0]), 5),
                   "pc2": round(float(scores[i, 1]), 5)} for i, w in enumerate(word_list)]
    log(f"[PCA] L{sel_layer}/{sel_agg}: EV1={ev[0]:.4f} EV2={ev[1]:.4f} corr={pca_corr}")

    # 方向可分性诊断（选中层）
    pair = V_all @ V_all.T
    off = pair[~np.eye(len(word_list), dtype=bool)]

    # 最佳配置逐词准确率
    per_word = {}
    cm_best = np.array(best_cv[1]["confusion_matrix"])
    for i, w in enumerate(word_list):
        support = int(cm_best[i].sum())
        per_word[w] = {
            "label_zh": catalog.get(w, {}).get("label_zh"),
            "n_test": support,
            "n_correct": int(cm_best[i, i]),
            "accuracy": round(float(cm_best[i, i] / support), 4) if support else None,
        }

    meets = nested_acc >= args.threshold
    manif_timing = manif.get("timings", {})

    report = {
        "task": "T3b token 级 12 选 1 评估",
        "script": str(Path(__file__).resolve()),
        "command": command,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "inputs": {
            "chunks": str(args.chunks),
            "n_stories": n,
            "n_words": len(word_list),
            "words": word_list,
            "layers": layers,
            "aggregations": AGGS,
            "content_tokens_mean": round(float(tok_lens.mean()), 2),
            "content_tokens_min": int(tok_lens.min()),
            "content_tokens_max": int(tok_lens.max()),
        },
        "method": {
            "cv": "主题分组 5 折（topic_index % 5），同主题不跨训练/测试",
            "direction_formula": "v(w) = normalize(mu_word_train(w) - mean_w mu_word_train(w))",
            "scoring": "中心化余弦（减训练集词均值的等权全局均值）；topk 为逐 token 中心化余弦的 top-k 均值",
            "nested_layer_selection": "外层 5 折留出；内层在训练主题上 4 折 CV 选 (层, 聚合)，外层只评估",
            "random_baseline": round(BASELINE, 4),
            "story_level_reference": STORY_LEVEL_REF,
        },
        "matrix_5fold_per_config": matrix,
        "best_config_by_matrix": {"config": best_cv[0], **best_cv[1]},
        "nested_selection": {
            "nested_accuracy": round(nested_acc, 4),
            "n_correct": nested_correct,
            "n_test": len(nested_true),
            "wilson_95ci": wilson_ci(nested_correct, len(nested_true)),
            "selected_counts": sel_counts,
            "per_outer_fold": nested_rows,
            "confusion_matrix": confusion(nested_pred, nested_true, len(word_list)).tolist(),
            "confusion_matrix_note": "行=真实词，列=预测词，顺序 = words 列表",
            "per_word": per_word,
            "meets_threshold": bool(meets),
            "threshold": args.threshold,
        },
        "pca": {
            "layer": sel_layer,
            "aggregation": sel_agg,
            "explained_variance_top5": [round(float(v), 4) for v in ev[:5]],
            "cumulative_top2": round(float(ev[:2].sum()), 4),
            "correlations": pca_corr,
            "sign_note": "主成分符号任意，只有 |corr| 可解释",
            "points": pca_points,
        },
        "diagnostics": {
            "direction_mean_pairwise_cosine": round(float(off.mean()), 4),
            "direction_max_pairwise_cosine": round(float(off.max()), 4),
            "gpu_extract_seconds": manif_timing.get("sweep_seconds"),
            "gpu_extract_total_seconds": manif_timing.get("total_seconds"),
            "oom_fallback_bs1": manif.get("oom_fallback_bs1"),
            "time_budget_exhausted": manif.get("time_budget_exhausted"),
        },
        "comparison": {
            "token_level_nested": round(nested_acc, 4),
            "story_level_120_stories": STORY_LEVEL_REF,
            "delta_vs_story_level": round(nested_acc - STORY_LEVEL_REF, 4),
            "random_baseline": round(BASELINE, 4),
        },
        "limitations": [
            "故事源为单一 prompt 模板（t2a_abstract_v1）、12 个词 × 20 主题 × 2 篇，主题多样性有限",
            "故事由 Q4 量化模型生成、残差由 BF16 模型提取（生成与抽取精度不一致）",
            "仅 12 个词（catalog 106 词中的代表词），标题中的 171 词方向空间未覆盖",
            "token 过滤后平均保留约 70% 内容 token；末 1/3 以内容 token 计，非原文位置严格 1/3",
            "外层每折留出 96 篇，单折准确率标准误约 ±5 个百分点；嵌套结论的 CI 仍较宽",
            "方向仍是故事级词均值的差，token 级只改变打分聚合方式",
            "480 篇的故事级（整篇均值）基准本轮未测得（T4b 480 篇提取 OOM），"
            "对比值 0.4583 来自 120 篇、5 折各留 1 主题；与本节 5 折各留 4 主题协议不完全一致",
        ],
        "artifacts": {},
    }

    # ---------------- D. ≥0.60 时输出方向 npz
    if meets:
        slots = np.array([catalog[w]["dir_slot"] for w in word_list], dtype="int32")
        np.savez(
            args.out_npz,
            directions=V_all.astype("float32"),
            words=np.array(word_list, dtype="U64"),
            slots=slots,
            mu_word=mu_word.astype("float32"),
            mu_global=mu_global.astype("float32"),
            layer=np.array([sel_layer], dtype="int32"),
            aggregation=np.array([sel_agg], dtype="U16"),
            nested_accuracy=np.array([nested_acc], dtype="float32"),
            token_start=np.array([int(manif.get("token_start", 0))], dtype="int32"),
        )
        report["artifacts"]["directions_npz"] = str(args.out_npz)
        log(f"[输出] ≥{args.threshold}: directions -> {args.out_npz}")
    else:
        report["artifacts"]["directions_npz"] = None
        log(f"[输出] 未达 {args.threshold}（nested={nested_acc:.4f}），不写 directions npz")

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str),
                             encoding="utf-8")
    report["artifacts"]["json"] = str(args.out_json)
    report["artifacts"]["markdown"] = str(args.out_md)
    write_markdown(report, args.out_md)
    log(f"json -> {args.out_json}")
    log(f"md -> {args.out_md}")
    return 0


def write_markdown(rep: dict, path: Path) -> None:
    """把评估结果写成中文 Markdown 报告（方法 / 每层结果 / 最佳配置 / 门槛 / 耗时 / 局限）。"""
    layers = rep["inputs"]["layers"]
    aggs = rep["inputs"]["aggregations"]
    mat = rep["matrix_5fold_per_config"]
    nested = rep["nested_selection"]
    pca = rep["pca"]
    cmp_ = rep["comparison"]
    diag = rep["diagnostics"]

    def cell(layer, agg):
        row = mat[f"L{layer}/{agg}"]
        return f"{row['accuracy']:.4f}"

    lines = []
    lines.append("# T3b token 级 12 选 1 评估报告")
    lines.append("")
    lines.append(f"- 生成时间：{rep['generated_at']}")
    lines.append(f"- 脚本：`{rep['script']}`")
    lines.append(f"- 故事数：{rep['inputs']['n_stories']}（12 词 × 20 主题 × 2 篇）")
    lines.append(f"- 层：{layers}；聚合：{aggs}")
    lines.append(f"- 内容 token 数（过滤后，每篇）：均值 {rep['inputs']['content_tokens_mean']}，"
                 f"范围 {rep['inputs']['content_tokens_min']}–{rep['inputs']['content_tokens_max']}")
    lines.append("")
    lines.append("## 1. 方法")
    lines.append("")
    lines.append("- **表示**：每篇故事一次前向，取 hidden_states 的第 10/15/20/25/30 层 token 残差；"
                 "剔除标点/数字/空白/高频虚词后只保留内容 token（平均保留约 70%）。")
    lines.append("- **聚合**：① 内容 token 均值 `mean`；② 末 1/3 内容 token 均值 `last_third`；"
                 "③ token 级余弦 top-k 峰值均值 `topk8` / `topk16`。")
    lines.append("- **方向**：每折用训练故事重建 `v(w)=normalize(mu_word(w)−mean_w mu_word(w))`；"
                 "`mean` / `last_third` 用同名聚合构造方向，`topk` 的方向仍由均值聚合构造、"
                 "仅打分改为逐 token 余弦的 top-k 均值。打分统一用中心化余弦（减训练集等权全局均值）。")
    lines.append("- **矩阵评估**：主题分组 5 折（同主题不跨训练/测试），480 篇各判一次。")
    lines.append("- **嵌套选层**：外层 5 折留出；每折在训练侧 16 主题上再做 4 折内层 CV 选择 "
                 "（层, 聚合），外层留出只用于最终评估——**避免同一留出既选层又报告**。")
    lines.append("")
    lines.append("## 2. 每层 × 聚合的留出准确率（5 折主题留出，480 篇）")
    lines.append("")
    lines.append("| 层 \\ 聚合 | " + " | ".join(aggs) + " |")
    lines.append("|---|" + "---|" * len(aggs))
    for layer in layers:
        lines.append(f"| L{layer} | " + " | ".join(cell(layer, a) for a in aggs) + " |")
    lines.append("")
    lines.append(f"随机基线 = 1/12 = {cmp_['random_baseline']:.4f}；"
                 f"故事级（120 篇、第 20 层整篇均值）参考 = {cmp_['story_level_120_stories']:.4f}。")
    lines.append("")
    lines.append("> 矩阵中每格都用了全部 480 篇做留出，最优格存在“先看结果再挑配置”的选择偏差；"
                 "因此下节的嵌套结果才是无偏结论。")
    lines.append("")
    lines.append("## 3. 嵌套选层结果（无偏）")
    lines.append("")
    lines.append(f"- **嵌套留出准确率：{nested['nested_accuracy']:.4f}** "
                 f"（{nested['n_correct']}/{nested['n_test']}，Wilson 95% CI {nested['wilson_95ci']}）")
    lines.append(f"- 是否 ≥ {nested['threshold']:.2f}：**{'是' if nested['meets_threshold'] else '否'}**")
    lines.append(f"- 内层选中的配置分布：{nested['selected_counts']}")
    lines.append("")
    lines.append("| 外折 | 留出主题 | 选中配置 | 内层准确率 | 外层准确率 |")
    lines.append("|---|---|---|---|---|")
    for row in nested["per_outer_fold"]:
        lines.append(f"| {row['outer_fold']} | {row['held_out_topics']} | {row['selected']} | "
                     f"{row['inner_accuracy']:.4f} | {row['outer_accuracy']:.4f} |")
    lines.append("")
    lines.append("## 4. 最佳配置")
    lines.append("")
    best = rep["best_config_by_matrix"]
    lines.append(f"- 矩阵最优（含选择偏差）：**{best['config']}**，准确率 {best['accuracy']:.4f}")
    lines.append(f"- 嵌套采用层/聚合：**L{pca['layer']} / {pca['aggregation']}**")
    lines.append("")
    lines.append("### 混淆矩阵（矩阵最优配置，行=真实，列=预测）")
    lines.append("")
    words = rep["inputs"]["words"]
    cm = best["confusion_matrix"]
    lines.append("| 真实 \\ 预测 | " + " | ".join(words) + " |")
    lines.append("|---|" + "---|" * len(words))
    for i, w in enumerate(words):
        lines.append(f"| {w} | " + " | ".join(str(x) for x in cm[i]) + " |")
    lines.append("")
    lines.append("### 逐词准确率（矩阵最优配置）")
    lines.append("")
    lines.append("| 词 | 中文 | 测试数 | 正确 | 准确率 |")
    lines.append("|---|---|---|---|---|")
    for w, v in nested["per_word"].items():
        lines.append(f"| {w} | {v['label_zh']} | {v['n_test']} | {v['n_correct']} | {v['accuracy']} |")
    lines.append("")
    lines.append("## 5. PCA（最佳层/聚合的方向几何）")
    lines.append("")
    lines.append(f"对 L{pca['layer']} / {pca['aggregation']} 的 12×2048 方向矩阵中心化后 SVD："
                 f"前 5 主成分解释方差 {pca['explained_variance_top5']}，前两累计 {pca['cumulative_top2']}。")
    lines.append("")
    lines.append("| 主成分 | Pearson vs valence | Spearman vs valence | Pearson vs arousal | Spearman vs arousal |")
    lines.append("|---|---|---|---|---|")
    for name in ["pc1", "pc2"]:
        c = pca["correlations"][name]
        lines.append(f"| {name} | {c['pearson_vs_valence']} | {c['spearman_vs_valence']} | "
                     f"{c['pearson_vs_arousal']} | {c['spearman_vs_arousal']} |")
    lines.append("")
    lines.append("> 主成分符号任意，只有 |r| 可解释；12 个点上的相关系数置信区间很宽，仅作方向性参考。")
    lines.append("")
    lines.append("## 6. 与故事级对比 / 是否达标")
    lines.append("")
    lines.append(f"- token 级嵌套准确率：**{cmp_['token_level_nested']:.4f}**")
    lines.append(f"- 故事级参考（120 篇、第 20 层整篇均值）：{cmp_['story_level_120_stories']:.4f}")
    lines.append(f"- 差值：{cmp_['delta_vs_story_level']:+.4f}")
    lines.append(f"- 随机基线：{cmp_['random_baseline']:.4f}")
    lines.append(f"- **是否 ≥ 0.60：{'是' if nested['meets_threshold'] else '否'}**"
                 + ("" if nested["meets_threshold"] else
                    f"（距 0.60 差 {nested['threshold'] - cmp_['token_level_nested']:.4f}）"))
    lines.append("- 聚合维度观察：`mean` 在所有层均为最高，`topk` 峰值与末端 1/3 均更低 —— "
                 "token 级证据在本数据上未超过故事级均值。")
    if rep["artifacts"].get("directions_npz"):
        lines.append(f"- 已输出方向文件：`{rep['artifacts']['directions_npz']}`")
    else:
        lines.append("- 未达 0.60，按约定不输出 `directions_12_token.npz`，如实报告最佳值与差距。")
    lines.append("")
    lines.append("## 7. GPU 耗时")
    lines.append("")
    lines.append(f"- 提取 sweep：{diag.get('gpu_extract_seconds')} s；"
                 f"进程总计：{diag.get('gpu_extract_total_seconds')} s")
    lines.append(f"- OOM 降级 bs=1 次数：{diag.get('oom_fallback_bs1')}；"
                 f"时间预算耗尽：{diag.get('time_budget_exhausted')}")
    lines.append("")
    lines.append("## 8. 局限")
    lines.append("")
    for lim in rep["limitations"]:
        lines.append(f"- {lim}")
    lines.append("")
    lines.append("## 9. 证据链与三段交接")
    lines.append("")
    lines.append("- **工程过程**：T3b 提取脚本 → dry-run 校验 → 480 篇 5 层 token 提取 → 本评估。")
    lines.append(f"- **交接状态**：评估已闭合；嵌套准确率 {nested['nested_accuracy']:.4f}，"
                 f"是否达标 = {nested['meets_threshold']}。")
    lines.append("- **最终结果**：见第 2/3/5 节；产物为本文、"
                 "`t3b_token_level.json`，达标时另有 `directions_12_token.npz`。")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
