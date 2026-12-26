#!/usr/bin/env python3
"""ASK-20261220-02 方案 4：为失败词（jealous / afraid / nostalgic）重提取候选更强方向。

候选（均基于既有残差资产，无离线语料标签泄漏，确定性）：
  A. story_topic_loo_l20：故事级 127,199×2048，减同主题（排除本词）质心后求词均值差，
     映射 engine layer 19（HF hidden_states[20]）；
  B. token_L20_paired / token_L30_paired：token_level 480 篇（12 词×20 主题×2 篇/格）
     内容 token 均值（HF 层 10/15/20/25/30），同主题配对差分后词均值差；
     映射 engine layer = HF 层 - 1（19/9/14/24/29）；
  C. multi-layer：同一词 5 层 token 配对方向组合（层约定调整候选）。

输出：
  data/generated/emotion171/option4/candidates.json    （每候选三词单位向量 + 元数据）
  data/generated/emotion171/option4/candidates_stats.json（离线对照/可分性诊断）
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
OUT_DIR = GEN / "option4"
OUT_DIR.mkdir(parents=True, exist_ok=True)
TARGETS = ("jealous", "afraid", "nostalgic")
TOKEN_LAYERS = (10, 15, 20, 25, 30)
T0 = time.time()


def log(msg: str) -> None:
    """日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time()-T0:.1f}s)", flush=True)


def unit(x: np.ndarray) -> np.ndarray:
    """归一化（支持任意前导维）。"""
    n = np.linalg.norm(x, axis=-1, keepdims=True)
    return x / np.maximum(n, 1e-12)


def load_baseline() -> tuple[dict[str, np.ndarray], list[str]]:
    """读既有 directions.npz（106 词）。"""
    z = np.load(GEN / "directions.npz", allow_pickle=True)
    words = [str(w) for w in z["words"]]
    dirs = z["directions"].astype(np.float32)
    return {w: dirs[i].copy() for i, w in enumerate(words)}, words


def load_story_vectors() -> dict:
    """读 127,199×2048 故事向量（float32）与元数据。"""
    z = np.load(GEN / "w4a16_story_vectors_127200.npz", allow_pickle=True)
    V = z["vectors"].astype(np.float32)
    words = np.array([str(w) for w in z["words"]])
    topics = z["topic_index"].astype(np.int32)
    return {"V": V, "words": words, "topics": topics}


def story_topic_loo_directions(sv: dict, target: tuple[str, ...] = TARGETS) -> dict[str, np.ndarray]:
    """故事级主题配对（排除本词主题均值）方向：归一化(mu_w_centered − 全局均值)。"""
    V, words, topics = sv["V"], sv["words"], sv["topics"]
    # 主题总均值（全部词）
    t_vals = np.unique(topics)
    topic_sum = {}
    topic_cnt = {}
    for t in t_vals:
        m = topics == t
        topic_sum[int(t)] = V[m].astype(np.float64).sum(axis=0)
        topic_cnt[int(t)] = int(m.sum())
    # 每个词在各主题的 sum/count
    uniq_words = sorted(set(words.tolist()))
    mu_centered = {}
    for w in uniq_words:
        mw = words == w
        Vw = V[mw]
        tw = topics[mw]
        acc = np.zeros(V.shape[1], dtype=np.float64)
        n_total = 0
        for t in np.unique(tw):
            mm = tw == t
            sw = Vw[mm].astype(np.float64).sum(axis=0)
            nw = int(mm.sum())
            denom = max(topic_cnt[int(t)] - nw, 1)
            mu_excl = (topic_sum[int(t)] - sw) / denom
            acc += sw - nw * mu_excl
            n_total += nw
        mu_centered[w] = acc / max(n_total, 1)
    mu_g = np.mean(np.stack([mu_centered[w] for w in uniq_words]), axis=0)
    out = {}
    for w in target:
        out[w] = unit(mu_centered[w] - mu_g).astype(np.float32)
    return out


def load_token_level() -> dict:
    """读 token_level 480 篇内容 token 均值（故事级，5 层，float64）。"""
    chunks = sorted((GEN / "token_level").glob("chunk_*.npz"))
    ids: list[str] = []
    words: list[str] = []
    topics: list[int] = []
    agg = {li: [] for li in TOKEN_LAYERS}
    for p in chunks:
        z = np.load(p, allow_pickle=False)
        off = z["offsets"]
        n = int(len(z["story_ids"]))
        ids += [str(x) for x in z["story_ids"]]
        words += [str(x) for x in z["words"]]
        topics += [int(x) for x in z["topic_index"]]
        for li in TOKEN_LAYERS:
            arr = z[f"tok_L{li}"]
            rows = []
            for i in range(n):
                a, b = int(off[i]), int(off[i + 1])
                rows.append(arr[a:b].astype(np.float32).mean(axis=0))
            agg[li].append(np.stack(rows))
    return {"ids": ids, "words": np.array(words), "topics": np.array(topics, dtype=np.int32),
            "X": {li: np.concatenate(agg[li]).astype(np.float64) for li in TOKEN_LAYERS}}


def topic_center_loo(X: np.ndarray, topics: np.ndarray) -> np.ndarray:
    """同主题留一质心配对差分。"""
    Xp = np.empty_like(X)
    for t in np.unique(topics):
        idx = np.where(topics == t)[0]
        S = X[idx].sum(axis=0)
        n = len(idx)
        for i in idx:
            Xp[i] = X[i] - (S - X[i]) / max(n - 1, 1)
    return Xp


def token_level_directions(tok: dict, li: int, paired: bool = True) -> dict[str, np.ndarray]:
    """token 级（HF 层 li）词方向：unit(mu_w − mean_w mu_w)；paired 先做同主题配对差分。"""
    X = tok["X"][li]
    if paired:
        X = topic_center_loo(X, tok["topics"])
    uniq = sorted(set(tok["words"].tolist()))
    mu = {w: X[tok["words"] == w].mean(axis=0) for w in uniq}
    mg = np.mean(np.stack([mu[w] for w in uniq]), axis=0)
    out = {}
    for w in TARGETS:
        out[w] = unit(mu[w] - mg).astype(np.float32)
    return out


def eval_story_separation(sv: dict, dirs: dict[str, np.ndarray], test_topics: set[int]) -> dict:
    """在故事向量测试主题上评估 target-vs-rest 投影可分性（均值差/标准差、AUC）。"""
    V, words, topics = sv["V"], sv["words"], sv["topics"]
    mask = np.isin(topics, list(test_topics))
    Vt = V[mask].astype(np.float64)
    wt = words[mask]
    out = {}
    for w, d in dirs.items():
        sc = Vt @ d.astype(np.float64)
        y = wt == w
        if y.sum() == 0 or (~y).sum() == 0:
            out[w] = None
            continue
        a, b = sc[y], sc[~y]
        # AUC via rank (Mann-Whitney)
        order = np.argsort(np.concatenate([a, b]))
        ranks = np.empty(len(order), dtype=np.float64)
        ranks[order] = np.arange(1, len(order) + 1)
        ra = ranks[:len(a)].sum()
        auc = (ra - len(a) * (len(a) + 1) / 2) / (len(a) * len(b))
        out[w] = {
            "n_target": int(y.sum()), "n_rest": int((~y).sum()),
            "target_mean": round(float(a.mean()), 4), "rest_mean": round(float(b.mean()), 4),
            "cohen_d": round(float((a.mean() - b.mean()) / max(math.sqrt((a.var() + b.var()) / 2), 1e-12)), 4),
            "auc": round(float(auc), 4),
        }
    return out


def eval_token_separation(tok: dict, dirs: dict[str, np.ndarray], li: int) -> dict:
    """token 级 12 词数据上的 target-vs-rest（其余 11 词）投影诊断。"""
    X = tok["X"][li].astype(np.float64)
    words = tok["words"]
    out = {}
    for w, d in dirs.items():
        sc = X @ d.astype(np.float64)
        y = words == w
        a, b = sc[y], sc[~y]
        out[w] = {"n_target": int(y.sum()), "n_rest": int((~y).sum()),
                  "cohen_d": round(float((a.mean() - b.mean()) / max(math.sqrt((a.var() + b.var()) / 2), 1e-12)), 4),
                  "target_mean": round(float(a.mean()), 4), "rest_mean": round(float(b.mean()), 4)}
    return out


def main() -> None:
    """生成候选方向与离线统计。"""
    base, _ = load_baseline()
    log("baseline loaded")
    sv = load_story_vectors()
    log(f"story vectors loaded: {sv['V'].shape}, words={len(set(sv['words'].tolist()))}, topics={len(set(sv['topics'].tolist()))}")
    story_topic = story_topic_loo_directions(sv)
    log("story_topic_loo computed")
    # 测试主题：topic>=80（与 T4 106 选 1 留出主题口径一致）
    test_topics = set(int(t) for t in np.unique(sv["topics"]) if int(t) >= 80)
    sep_base = eval_story_separation(sv, {w: base[w] for w in TARGETS}, test_topics)
    sep_story_topic = eval_story_separation(sv, story_topic, test_topics)
    log(f"story sep base={sep_base}")
    log(f"story sep topic_loo={sep_story_topic}")
    tok = load_token_level()
    log(f"token_level loaded: {tok['words'].shape}")
    cands: dict[str, dict] = {
        "baseline_layer19": {"kind": "baseline", "layers": {"19": {w: base[w].tolist() for w in TARGETS}},
                             "note": "既有 directions.npz（story mean diff）"},
        "story_topic_loo_layer19": {"kind": "story_topic_loo", "layers": {"19": {w: story_topic[w].tolist() for w in TARGETS}},
                                    "note": "故事级 127k，减同主题(排除本词)质心后 mean diff"},
    }
    stats: dict = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "test_topics": [min(test_topics), max(test_topics)],
        "cosine_vs_baseline": {},
        "story_separation_test_topics80_99": {"baseline": sep_base, "story_topic_loo": sep_story_topic},
        "token_layer_separation": {},
    }
    cos_base = {w: float(np.dot(base[w], story_topic[w])) for w in TARGETS}
    stats["cosine_vs_baseline"]["story_topic_loo_layer19"] = cos_base
    for li in TOKEN_LAYERS:
        for paired in (True, False):
            td = token_level_directions(tok, li, paired=paired)
            tag = f"token_L{li}_{'paired' if paired else 'ind'}"
            cos_b = {w: float(np.dot(base[w], td[w])) for w in TARGETS}
            cos_t = {w: float(np.dot(story_topic[w], td[w])) for w in TARGETS}
            stats["cosine_vs_baseline"][tag] = {"vs_story_base": cos_b, "vs_story_topic": cos_t}
            stats["token_layer_separation"][tag] = eval_token_separation(tok, td, li)
            log(f"{tag} cos_base={ {w: round(v, 3) for w, v in cos_b.items()} }")
            if paired:
                eng_layer = str(li - 1)
                cands[f"{tag}_layer{eng_layer}"] = {"kind": "token_paired", "hf_layer": li, "engine_layer": eng_layer,
                                                    "layers": {eng_layer: {w: td[w].tolist() for w in TARGETS}},
                                                    "note": f"token_level L{li} 内容 token 均值，同主题配对差分"}
    # multi-layer candidate：5 层 token paired
    ml_layers = {}
    for li in TOKEN_LAYERS:
        td = token_level_directions(tok, li, paired=True)
        ml_layers[str(li - 1)] = {w: td[w].tolist() for w in TARGETS}
    cands["token_paired_multilayer"] = {"kind": "token_paired_multilayer", "hf_layers": list(TOKEN_LAYERS),
                                        "engine_layers": [li - 1 for li in TOKEN_LAYERS],
                                        "layers": ml_layers, "note": "5 层 token 配对方向同时注入"}
    (OUT_DIR / "candidates.json").write_text(json.dumps({"targets": list(TARGETS), "candidates": cands},
                                                        ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "candidates_stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    log("wrote candidates.json / candidates_stats.json")
    print(json.dumps({"story_sep": {"baseline": sep_base, "topic_loo": sep_story_topic},
                      "cosine_vs_baseline": stats["cosine_vs_baseline"]}, ensure_ascii=False, indent=2)[:4000])


if __name__ == "__main__":
    main()
