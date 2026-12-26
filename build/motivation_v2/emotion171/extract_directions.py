#!/usr/bin/env python3
"""T3 残差提取：12 个代表词的 layer-20 残差方向（本地计算，非预生成）。

方法（与 `.trae/specs/expand-emotion-directions-171` 的单层残差提取口径一致）：
  * 每篇故事取 layer 20 的残差流（hidden_states[20]），对位置 >= token_start（默认 50）
    的 token 求均值 -> 该故事的残差向量；
  * 每词跨故事均值 -> mu_word；
  * 参与提取的词总均值（按词等权的跨情绪均值）-> mu_global；
  * v_word = normalize(mu_word - mu_global)。

--center 两种口径（T4b 对比）：
  global      （默认）v_word = normalize(mu_word - mu_global)
  within_topic（T4b）先主题内中心化再跨主题平均：
              mu_word(t) = 主题 t 内该词的故事均值
              v_word     = normalize(mean_t(mu_word(t) - mean_w mu_word(t)))
              用途：消除"同一套主题模板"带来的共享偏移，只保留主题内跨词差异。

HF 加载路径复用 build/motivation_v2/pointer_extract_hidden.py 已验证的那条：
  Qwen3_5MoeForConditionalGeneration.from_pretrained(native-bf16, bf16, device_map="auto",
  max_memory={0:17GiB, 1:17GiB, cpu:96GiB}), USE_HUB_KERNELS=NO。
（单卡 18GiB + CPU offload 的方案在 extract_residuals.py 里 OOM：MoE grouped_mm 需要
 瞬态显存，单卡把显存填满后没有余量。故这里回到双卡 17GiB 的已验证配比。）

输出（默认 data/generated/emotion171/）：
  directions_12.npz        directions[n_words, 2048] f32（单位行）+ mu_word + mu_global
                           + 每篇故事的残差向量/词/条数（供 verify_repeat.py 逐条比对）
  directions_12_stats.json n_stories / token_start / layer / residual_norm_typical /
                           每词 token 数 / 耗时 / blocked 状态

不伪造样本：长度不足 token_start 的故事被跳过并计数；超时则写 partial 并在 stats 里
标记 time_budget_exhausted；模型/GPU 不可用时写 blocked=true 且不写 directions。

示例
----
  python extract_directions.py --dry-run
  python extract_directions.py --max-stories-per-word 1          # 冒烟（12 篇）
  python extract_directions.py --batch-size 4                    # 全量（120 篇）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_STORIES = HERE / "stories"
DEFAULT_TOKENIZER = REPO_ROOT / "data" / "models" / "tokenizer_qwen36"
DEFAULT_SHARDS = REPO_ROOT / "data" / "models" / "motivation_v2" / "native-bf16"
DEFAULT_OUT_DIR = REPO_ROOT / "data" / "generated" / "emotion171"

WORDS_12 = [
    "happy", "calm", "love", "proud", "hopeful", "nostalgic",
    "sad", "regret", "jealous", "angry", "afraid", "exhausted",
]
MODEL_REVISION = "Qwen3.6-35B-A3B-native-bf16"
NPZ_NAME = "directions_12.npz"
STATS_NAME = "directions_12_stats.json"

T0 = time.perf_counter()


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} "
          f"(elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


def err(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} "
          f"(elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


# --------------------------------------------------------------------------- #
# catalog / stories
# --------------------------------------------------------------------------- #
def load_catalog(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {d["dir_id"]: d for d in data["directions"]}


def load_stories(stories_dir: Path, words: list[str], max_per_word: int,
                 sample_mode: str = "prefix") -> dict:
    """word -> list[record]（按 story_id 排序；残缺末行容忍跳过）。

    sample_mode="topic_balanced" 时按 topic_index 分层：topic 均分选取，每个 topic 取
    排序最前的一篇故事（跨词共用同一 topic 集合，消除主题偏置）。
    """
    out: dict[str, list[dict]] = {}
    for word in words:
        path = stories_dir / f"{word}.jsonl"
        if not path.is_file():
            err(f"missing story file for '{word}': {path}")
            continue
        recs = []
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue  # 断点续写留下的残行
                if rec.get("text"):
                    recs.append(rec)
        recs.sort(key=lambda r: r["story_id"])
        if max_per_word > 0:
            if sample_mode == "topic_balanced":
                groups: dict[int, list[dict]] = {}
                for r in recs:
                    groups.setdefault(int(r.get("topic_index", -1)), []).append(r)
                topics = sorted(groups)
                if max_per_word < len(topics):
                    pick = sorted({int(i * len(topics) / max_per_word) for i in range(max_per_word)})
                    topics = [topics[i] for i in pick]
                recs = sorted((groups[t][0] for t in topics), key=lambda r: r["story_id"])
            else:
                recs = recs[:max_per_word]
        out[word] = recs
    return out


# --------------------------------------------------------------------------- #
# model
# --------------------------------------------------------------------------- #
def build_model(args):
    import torch
    from transformers import AutoConfig, AutoTokenizer, Qwen3_5MoeForConditionalGeneration

    tok = AutoTokenizer.from_pretrained(str(args.tokenizer))
    # --gpus 支持 "0,1"（统一 --gpu-max-memory）或 "0:5GiB,1:16GiB"（逐卡上限）
    max_memory: dict = {}
    for ent in str(args.gpus).split(","):
        ent = ent.strip()
        if not ent:
            continue
        if ":" in ent:
            idx, size = ent.split(":", 1)
            max_memory[int(idx)] = size.strip()
        else:
            max_memory[int(ent)] = args.gpu_max_memory
    max_memory["cpu"] = args.cpu_max_memory
    meta: dict = {
        "visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
        "max_memory": {str(k): v for k, v in max_memory.items()},
        "use_hub_kernels": os.environ.get("USE_HUB_KERNELS"),
        "load_error": None,
    }
    cfgs = AutoConfig.from_pretrained(str(args.shards), trust_remote_code=False)
    tcfg = getattr(cfgs, "text_config", cfgs)
    meta["num_hidden_layers"] = getattr(tcfg, "num_hidden_layers", None)
    meta["hidden_size"] = getattr(tcfg, "hidden_size", None)
    t0 = time.perf_counter()
    try:
        model = Qwen3_5MoeForConditionalGeneration.from_pretrained(
            str(args.shards), dtype=torch.bfloat16, device_map="auto",
            max_memory=max_memory, low_cpu_mem_usage=True, trust_remote_code=False)
        model.eval()
    except Exception as exc:
        meta["load_error"] = f"{type(exc).__name__}: {exc}"
        err(traceback.format_exc()[-2000:])
        meta["load_seconds"] = round(time.perf_counter() - t0, 3)
        return None, tok, meta
    meta["load_seconds"] = round(time.perf_counter() - t0, 3)
    meta["num_parameters"] = int(sum(p.numel() for p in model.parameters()))
    meta["param_dtype"] = str(next(model.parameters()).dtype)
    if hasattr(model, "hf_device_map"):
        hm = model.hf_device_map
        meta["hf_device_map_devices"] = sorted({str(v) for v in hm.values()})
        meta["hf_device_map_layer20"] = hm.get("model.language_model.layers.20")
    return model, tok, meta


def forward_batch(model, tok, batch_ids: list[list[int]], layer: int, torch):
    """一次前向，返回 [B, L, D] 的 float32 CPU 张量（右侧 padding，注意力掩码屏蔽）。"""
    pad_id = tok.pad_token_id
    if pad_id is None:
        pad_id = tok.eos_token_id if tok.eos_token_id is not None else 0
    L = max(len(ids) for ids in batch_ids)
    input_ids = torch.full((len(batch_ids), L), pad_id, dtype=torch.long)
    attn = torch.zeros((len(batch_ids), L), dtype=torch.long)
    for i, ids in enumerate(batch_ids):
        input_ids[i, :len(ids)] = torch.tensor(ids, dtype=torch.long)
        attn[i, :len(ids)] = 1
    embed_dev = model.get_input_embeddings().weight.device
    input_ids = input_ids.to(embed_dev)
    attn = attn.to(embed_dev)
    with torch.no_grad():
        try:
            # 只要 hidden_states；logits_to_keep=1 可跳过 248k 词表的全位置 LM head
            out = model(input_ids=input_ids, attention_mask=attn, use_cache=False,
                        output_hidden_states=True, logits_to_keep=1)
        except TypeError:
            out = model(input_ids=input_ids, attention_mask=attn, use_cache=False,
                        output_hidden_states=True)
    h = out.hidden_states[layer].float().cpu()
    del out, input_ids, attn
    return h


def extract_all(model, tok, word_records: dict, layer: int, token_start: int,
                batch_size: int, torch, deadline: float | None):
    """按长度分桶做 batch 前向；返回 (per_word_rows, skipped, budget_hit, timings)。"""
    import numpy as np

    items = []  # (word, rec, ids)
    skipped: dict[str, list] = {w: [] for w in word_records}
    for word, recs in word_records.items():
        for rec in recs:
            ids = tok(rec["text"], add_special_tokens=False)["input_ids"]
            if len(ids) <= token_start:
                skipped[word].append({"story_id": rec["story_id"], "n_tokens": len(ids)})
                continue
            items.append((word, rec, ids))
    # 长度分桶：把长度接近的放同一 batch，减少 padding 浪费
    items.sort(key=lambda it: len(it[2]))
    batches = [items[i:i + batch_size] for i in range(0, len(items), batch_size)]

    rows: dict[str, list] = {w: [] for w in word_records}
    budget_hit = False
    batch_seconds: list[float] = []
    n_done = 0
    for bi, batch in enumerate(batches, 1):
        if deadline is not None and time.perf_counter() > deadline:
            budget_hit = True
            err(f"time budget exhausted before batch {bi}/{len(batches)}")
            break
        t0 = time.perf_counter()
        h = forward_batch(model, tok, [it[2] for it in batch], layer, torch)
        dt = time.perf_counter() - t0
        batch_seconds.append(dt)
        for k, (word, rec, ids) in enumerate(batch):
            seg = h[k, token_start:len(ids)]
            vec = seg.mean(dim=0).numpy().astype("float32")
            rows[word].append({
                "story_id": rec["story_id"], "vec": vec, "n_tokens": len(ids),
                "n_positions_used": int(len(ids) - token_start),
                "token_norm_median": float(seg.norm(dim=-1).median()),
                "topic": rec.get("topic"),
                "topic_index": rec.get("topic_index"),
            })
        n_done += len(batch)
        del h
        if bi % 5 == 0 or bi == len(batches):
            log(f"batch {bi}/{len(batches)} stories={n_done}/{len(items)} "
                f"last_batch={dt:.2f}s mean={sum(batch_seconds) / len(batch_seconds):.2f}s")
    return rows, skipped, budget_hit, {
        "n_batches": len(batch_seconds),
        "mean_batch_seconds": round(float(np.mean(batch_seconds)), 3) if batch_seconds else None,
        "max_batch_seconds": round(float(np.max(batch_seconds)), 3) if batch_seconds else None,
        "forward_seconds": round(float(np.sum(batch_seconds)), 2),
    }


def build_directions(rows: dict, words: list[str], center: str = "global"):
    """构造 12 个方向；center=global 为原口径，within_topic 先主题内中心化。

    返回 (used, mu_word, mu_global, directions, delta_norms, extra)：
      extra = {topic_ids, topic_means[t, w, D], directions_global, delta_norms_global}
    """
    import numpy as np

    used = [w for w in words if rows.get(w)]
    mu_word = np.stack([np.mean([r["vec"] for r in rows[w]], axis=0) for w in used]).astype("float32")
    mu_global = mu_word.mean(axis=0).astype("float32")

    def _normalize(delta):
        norms = np.linalg.norm(delta, axis=1)
        safe = np.where(norms > 0, norms, 1.0).astype("float32")
        return (delta / safe[:, None]).astype("float32"), norms

    global_dirs, global_norms = _normalize(mu_word - mu_global)

    topic_ids = sorted({int(r["topic_index"]) for w in used for r in rows[w]
                        if r.get("topic_index") is not None})
    topic_means = None
    if topic_ids:
        dim = mu_word.shape[1]
        topic_means = np.full((len(topic_ids), len(used), dim), np.nan, dtype="float32")
        for ti, t in enumerate(topic_ids):
            for wi, w in enumerate(used):
                vecs_t = [r["vec"] for r in rows[w] if r.get("topic_index") == t]
                if vecs_t:
                    topic_means[ti, wi] = np.mean(vecs_t, axis=0)

    if center == "within_topic":
        if topic_means is None:
            raise SystemExit("--center within_topic 需要故事记录里带 topic_index")
        # 每主题的跨词均值 mu_t（对缺失 (topic, word) 组合用 nanmean 跳过）
        mu_topic = np.nanmean(topic_means, axis=1)                     # [n_topics, D]
        delta_tw = topic_means - mu_topic[:, None, :]                  # [T, W, D]
        delta = np.nanmean(delta_tw, axis=0).astype("float32")         # [W, D]
        directions, delta_norms = _normalize(delta)
    else:
        delta, directions, delta_norms = mu_word - mu_global, global_dirs, global_norms

    extra = {
        "topic_ids": topic_ids,
        "topic_means": topic_means,
        "directions_global": global_dirs,
        "delta_norms_global": global_norms,
    }
    return used, mu_word, mu_global, directions, delta_norms, extra


def main() -> int:
    ap = argparse.ArgumentParser(description="T3 layer-20 residual direction extraction (12 words)")
    ap.add_argument("--words", default=",".join(WORDS_12), help="comma dir_ids")
    ap.add_argument("--stories-dir", type=Path, default=DEFAULT_STORIES)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--tokenizer", type=Path, default=DEFAULT_TOKENIZER)
    ap.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--layer", type=int, default=20,
                    help="hidden_states 索引（0=embedding，20=第20个 block 之后的残差流）")
    ap.add_argument("--token-start", type=int, default=50)
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--center", choices=("global", "within_topic"), default="global",
                    help="方向口径：global=跨全部故事中心化；within_topic=先主题内中心化再跨主题平均（T4b）")
    ap.add_argument("--npz-name", default=NPZ_NAME, help=f"默认 {NPZ_NAME}")
    ap.add_argument("--stats-name", default=STATS_NAME, help=f"默认 {STATS_NAME}")
    ap.add_argument("--max-stories-per-word", type=int, default=0, help="0=all")
    ap.add_argument("--sample-mode", choices=("prefix", "topic_balanced"), default="prefix",
                    help="prefix=按 story_id 取前 N；topic_balanced=按 topic 分层选取（每 topic 1 篇）")
    ap.add_argument("--gpus", default="0,1",
                    help='参与 device_map 的显卡：\"0,1\" 或逐卡上限 \"0:5GiB,1:16GiB\"')
    ap.add_argument("--gpu-max-memory", default="17GiB")
    ap.add_argument("--cpu-max-memory", default="96GiB")
    ap.add_argument("--time-budget-s", type=float, default=2100.0)
    ap.add_argument("--dry-run", action="store_true", help="只分词，不加载模型")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    os.environ.setdefault("USE_HUB_KERNELS", "NO")  # fla kernel 需要 triton，Windows 无轮子

    args.out_dir.mkdir(parents=True, exist_ok=True)
    npz_path = args.out_dir / args.npz_name
    stats_path = args.out_dir / args.stats_name
    catalog = load_catalog(args.catalog)
    words = [w.strip() for w in args.words.split(",") if w.strip()]
    unknown = [w for w in words if w not in catalog]
    if unknown:
        raise SystemExit(f"unknown dir_id(s): {unknown}")

    word_records = load_stories(args.stories_dir, words, args.max_stories_per_word,
                                args.sample_mode)
    if not word_records:
        raise SystemExit(f"no stories under {args.stories_dir}")
    n_total = sum(len(v) for v in word_records.values())
    log(f"words={len(word_records)} stories={n_total} "
        f"per_word={{{', '.join(f'{w}:{len(v)}' for w, v in word_records.items())}}}")

    stats = {
        "task": "T3 残差提取（12 词 pilot）",
        "script": str(Path(__file__).resolve()),
        "command": "python " + " ".join(sys.argv),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model_revision": MODEL_REVISION,
        "model_path": str(args.shards),
        "layer": args.layer,
        "hidden_states_index": args.layer,
        "index_meaning": "hidden_states[0]=embeddings；hidden_states[20]=第20个 decoder block 之后的残差流",
        "token_start": args.token_start,
        "token_start_meaning": f"丢弃位置 0..{args.token_start - 1}，只对位置 >= {args.token_start} 求均值",
        "batch_size": args.batch_size,
        "center": args.center,
        "center_formula": ("v(w) = normalize(mu_word(w) - mean_w mu_word(w))" if args.center == "global"
                           else "v(w) = normalize(mean_t(mu_word_t(w) - mean_w mu_word_t(w)))"),
        "n_words_requested": len(word_records),
        "n_stories_available": n_total,
        "n_stories_per_word_available": {w: len(v) for w, v in word_records.items()},
        "blocked": False,
        "blocked_reason": None,
        "unblock_condition": None,
    }

    if args.dry_run:
        from transformers import AutoTokenizer

        tok = AutoTokenizer.from_pretrained(str(args.tokenizer))
        preview = {}
        for word, recs in word_records.items():
            lens = [len(tok(r["text"], add_special_tokens=False)["input_ids"]) for r in recs]
            preview[word] = {"stories": len(recs), "token_lens": lens,
                             "usable": sum(1 for n in lens if n > args.token_start)}
        stats.update({"dry_run": True, "preview": preview,
                      "n_usable": sum(p["usable"] for p in preview.values())})
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"dry-run complete: usable={stats['n_usable']}/{n_total}")
        return 0

    try:
        import numpy as np
        import torch
    except Exception as exc:
        stats.update({"blocked": True, "blocked_reason": f"import failed: {exc}"})
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2

    if not torch.cuda.is_available():
        stats.update({
            "blocked": True,
            "blocked_reason": "torch.cuda.is_available() == False；35B BF16 前向不在 CPU 上尝试",
            "unblock_condition": "释放一块 20GB 显卡后重跑",
        })
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        err("no GPU -> blocked")
        return 2

    model, tok, load_meta = build_model(args)
    stats["model_load"] = load_meta
    if model is None:
        stats.update({"blocked": True, "blocked_reason": f"model load failed: {load_meta['load_error']}",
                      "unblock_condition": "释放显存/内存，或改用 --gpus 1 并降低 batch"})
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        err("model load failed -> blocked (no directions written)")
        return 2
    n_layers = load_meta.get("num_hidden_layers")
    if n_layers is not None and args.layer > n_layers:
        stats.update({"blocked": True,
                      "blocked_reason": f"layer {args.layer} > num_hidden_layers {n_layers}"})
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2
    log(f"model ready: layers={n_layers} hidden={load_meta.get('hidden_size')}")

    deadline = T0 + args.time_budget_s
    rows, skipped, budget_hit, timing = extract_all(
        model, tok, word_records, args.layer, args.token_start, args.batch_size, torch, deadline)

    used, mu_word, mu_global, directions, delta_norms, extra = build_directions(
        rows, words, args.center)
    if not used:
        stats.update({"blocked": True, "blocked_reason": "no usable story (all shorter than token_start)"})
        stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
        return 3

    token_norms = [r["token_norm_median"] for w in used for r in rows[w]]
    residual_norm_typical = float(np.median(token_norms))
    stats.update({
        "n_words_used": len(used),
        "words_used": used,
        "n_stories_used": sum(len(rows[w]) for w in used),
        "n_stories_skipped_short": sum(len(v) for v in skipped.values()),
        "skipped_short": {w: v for w, v in skipped.items() if v},
        "per_word": {
            w: {
                "n_stories": len(rows[w]),
                "n_tokens_total": int(sum(r["n_positions_used"] for r in rows[w])),
                "n_tokens_mean": round(float(np.mean([r["n_tokens"] for r in rows[w]])), 1),
                "n_positions_used_mean": round(
                    float(np.mean([r["n_positions_used"] for r in rows[w]])), 1),
                "mu_norm": round(float(np.linalg.norm(mu_word[used.index(w)])), 4),
                "delta_norm": round(float(delta_norms[used.index(w)]), 4),
            }
            for w in used
        },
        "residual_norm_typical": round(residual_norm_typical, 4),
        "residual_norm_typical_definition":
            "每篇故事取 token 级 L2 范数的中位数（位置 >= token_start），再对所有故事取中位数；用作注入尺度参考",
        "token_norm_p10_p90": [round(float(np.percentile(token_norms, 10)), 4),
                               round(float(np.percentile(token_norms, 90)), 4)],
        "directions": {
            "shape": list(directions.shape),
            "dtype": str(directions.dtype),
            "row_norm_min": round(float(np.linalg.norm(directions, axis=1).min()), 6),
            "row_norm_max": round(float(np.linalg.norm(directions, axis=1).max()), 6),
            "finite": bool(np.isfinite(directions).all()),
        },
        "mu_global_norm": round(float(np.linalg.norm(mu_global)), 4),
        "n_topics": len(extra["topic_ids"]),
        "topic_ids": extra["topic_ids"],
        "center_comparison": None if extra["topic_means"] is None else {
            "cosine_with_global_per_word": {
                w: round(float(np.dot(directions[i], extra["directions_global"][i])), 4)
                for i, w in enumerate(used)
            },
            "mean_cosine_with_global": round(float(np.mean(
                [np.dot(directions[i], extra["directions_global"][i]) for i in range(len(used))])), 4),
            "note": "本模式方向 vs 原 global 口径方向的逐词余弦；接近 1 表示主题内中心化几乎没改变方向",
        },
        "timing": timing,
        "time_budget_s": args.time_budget_s,
        "time_budget_exhausted": bool(budget_hit),
    })

    tmp = npz_path.with_suffix(".tmp.npz")  # np.savez 只会给非 .npz 结尾的名字补后缀
    np.savez(
        tmp,
        directions=directions,
        words=np.array(used, dtype="U32"),
        slots=np.array([catalog[w]["dir_slot"] for w in used], dtype="int32"),
        mu_word=mu_word,
        mu_global=mu_global,
        layer=np.array([args.layer], dtype="int32"),
        token_start=np.array([args.token_start], dtype="int32"),
        story_vectors=np.stack([r["vec"] for w in used for r in rows[w]]).astype("float32"),
        story_ids=np.array([r["story_id"] for w in used for r in rows[w]], dtype="U40"),
        story_words=np.array([w for w in used for _ in rows[w]], dtype="U32"),
        story_n_tokens=np.array([r["n_tokens"] for w in used for r in rows[w]], dtype="int32"),
        story_token_norm_median=np.array(
            [r["token_norm_median"] for w in used for r in rows[w]], dtype="float32"),
        story_topic_index=np.array(
            [-1 if r.get("topic_index") is None else int(r["topic_index"])
             for w in used for r in rows[w]], dtype="int32"),
        directions_global=extra["directions_global"],
        topic_ids=np.array(extra["topic_ids"], dtype="int32"),
        **({} if extra["topic_means"] is None else {"topic_means": extra["topic_means"]}),
    )
    os.replace(tmp, npz_path)

    stats["outputs"] = {"npz": str(npz_path), "stats": str(stats_path),
                        "npz_bytes": npz_path.stat().st_size}
    stats["timing"]["total_seconds"] = round(time.perf_counter() - T0, 1)
    stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"directions {directions.shape} -> {npz_path}")
    log(f"stats -> {stats_path}")
    if budget_hit:
        err("time budget exhausted: partial directions written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
