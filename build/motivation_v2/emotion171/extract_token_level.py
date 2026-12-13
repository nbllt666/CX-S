#!/usr/bin/env python3
"""T3b/T4: token 级残差提取（一次前向抓 10/15/20/25/30 层）.

动机（见 data/reports/motivation_v2/t4_improvement_plan.md）
----------------------------------------------------------
  故事级整篇 token 均值把"场景内容"平均进表示，主导方差的少数主方向上
  topic:word ≈ 2.6:1，导致 12 选 1 留出准确率被压在 0.4583。token 级口径
  （论文原始做法）保留逐 token 残差，再做内容 token / 末 1/3 / top-k 峰值聚合。

方法
----
  * 每篇故事一次前向，output_hidden_states=True，取 hidden_states[L]，
    L ∈ {10, 15, 20, 25, 30}（hidden_states[0]=embeddings，[L]=第 L 个 block 之后）；
  * token 过滤：排除标点 / 数字 / 空白 / 特殊 token / 高频虚词，保留内容 token；
  * 只保存过滤后的 token 向量（float16），按篇序拼接，用 offsets 记录每篇边界；
  * 分块写 npz（默认 60 篇/块），超时或 OOM 时已完成块仍可用。

输出（默认 data/generated/emotion171/token_level/）
  chunk_000.npz ...        每块：tok_L{10,15,20,25,30} [Σ内容token, 2048] f16
                                 offsets [n+1] i32 / story_ids / words / topic_index
                                 n_tokens / n_content / layers
  extract_manifest.json    参数、层、块清单、内容 token 比例、耗时、OOM/超时标记

只读取源码 / stories / 模型；不写 public、configs、vendor。

示例
----
  python extract_token_level.py --dry-run
  python extract_token_level.py --max-stories-per-word 2 --layers 10,20   # smoke
  python extract_token_level.py                                            # 480 篇全量
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_STORIES = HERE / "stories"
DEFAULT_TOKENIZER = REPO_ROOT / "data" / "models" / "tokenizer_qwen36"
DEFAULT_SHARDS = REPO_ROOT / "data" / "models" / "motivation_v2" / "native-bf16"
DEFAULT_OUT = REPO_ROOT / "data" / "generated" / "emotion171" / "token_level"
MODEL_REVISION = "Qwen3.6-35B-A3B-native-bf16"
DEFAULT_LAYERS = "10,15,20,25,30"

# 高频虚词 / 代词 / 助词 / 连词：整 token 命中即剔除（复合词如「推着」「成了」保留）
STOPWORDS = {
    "的", "了", "着", "过", "地", "得", "是", "在", "有", "没", "没有", "和", "与", "及",
    "或", "而", "但", "却", "就", "都", "也", "很", "还", "又", "再", "才", "只", "便",
    "已", "已经", "将", "并", "被", "把", "让", "给", "从", "向", "对", "按", "于", "之",
    "其", "此", "这", "那", "这个", "那个", "这些", "那些", "这样", "那样", "这里", "那里",
    "我", "你", "他", "她", "它", "我们", "你们", "他们", "她们", "它们", "自己", "什么",
    "怎么", "怎样", "为什么", "因为", "所以", "如果", "虽然", "然后", "还是", "只是", "就是",
    "可以", "一个", "一种", "一些", "不", "别", "太", "更", "最", "非常", "十分", "比较",
    "等", "等等", "起来", "出来", "下来", "上去", "一下", "一直", "仍然", "依然", "忽然",
    "突然", "渐渐", "慢慢", "终于", "于是", "而且", "并且", "或者", "不过", "只有", "只要",
    "还有", "以为", "觉得", "开始", "已经", "似乎", "仿佛", "好像", "一直", "一起",
}
NUMERAL_CHARS = set("零一二三四五六七八九十百千万亿两几半")
# 纯粒子 token（多字组合也剔除，如「了的」）
PARTICLE_CHARS = set("的了着过地得是在有和与及或而但却就又再才只便已将并被把让给从向对按于之其此很有没不")


def log(msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} "
          f"(elapsed {time.perf_counter() - T0_holder[0]:.1f}s)", flush=True)


def err(msg: str) -> None:
    """错误级终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} "
          f"(elapsed {time.perf_counter() - T0_holder[0]:.1f}s)", flush=True)


T0_holder = [time.perf_counter()]


def load_catalog(path: Path) -> dict:
    """读取方向目录，返回 dir_id -> 条目。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {d["dir_id"]: d for d in data["directions"]}


def load_story_records(stories_dir: Path, words: list[str], max_per_word: int) -> dict:
    """word -> list[record]，按 story_id 排序，max_per_word=0 表示全部。"""
    out: dict[str, list] = {}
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
                    continue
                if rec.get("text"):
                    recs.append(rec)
        recs.sort(key=lambda r: r["story_id"])
        if max_per_word > 0:
            recs = recs[:max_per_word]
        out[word] = recs
    return out


def content_mask(token_pieces: list[str]) -> list[bool]:
    """逐 token 判定是否为内容 token（True=保留）。"""
    mask = []
    for raw in token_pieces:
        piece = raw.strip().replace("▁", "").replace("Ġ", "").replace("Ċ", "")
        if not piece:
            mask.append(False)
            continue
        cats = {unicodedata.category(ch)[0] for ch in piece}
        # 纯标点 / 空白 / 符号 / 数字（Unicode 类别 P/Z/S/N）
        if not (cats & {"L", "M"}):
            mask.append(False)
            continue
        if piece in STOPWORDS:
            mask.append(False)
            continue
        if all(ch in PARTICLE_CHARS for ch in piece):
            mask.append(False)
            continue
        if all(ch in NUMERAL_CHARS for ch in piece):
            mask.append(False)
            continue
        mask.append(True)
    return mask


def build_model(args):
    """按已验证的 BF16 加载路径实例化模型（device_map=auto）。"""
    import torch
    from transformers import AutoConfig, AutoTokenizer, Qwen3_5MoeForConditionalGeneration

    tok = AutoTokenizer.from_pretrained(str(args.tokenizer))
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
        meta["hf_device_map_devices"] = sorted({str(v) for v in model.hf_device_map.values()})
    return model, tok, meta


def resolve_layers_module(model):
    """定位 decoder 层列表（兼容 model.language_model / language_model / model.layers）。"""
    for path in ("model.language_model", "language_model", "model"):
        obj = model
        ok = True
        for part in path.split("."):
            obj = getattr(obj, part, None)
            if obj is None:
                ok = False
                break
        if ok and hasattr(obj, "layers"):
            return obj.layers
    return None


def register_capture_hooks(model, layers: list[int]):
    """在目标 decoder block 上挂 forward hook，只保留 5 个层的输出（避免 41 层 hidden_states 常驻）。"""
    layers_mod = resolve_layers_module(model)
    if layers_mod is None:
        return None, {}
    store: dict[int, object] = {}
    handles = []
    for li in layers:
        def make_hook(idx):
            def hook(_module, _inputs, output):
                store[idx] = output[0] if isinstance(output, (tuple, list)) else output
            return hook
        handles.append(layers_mod[li - 1].register_forward_hook(make_hook(li)))
    return handles, store


def forward_layers(model, tok, batch_ids: list[list[int]], layers: list[int], torch,
                   hooks=None, store=None):
    """一次前向，返回层 -> [B, L, D] float32 CPU 张量（有 hook 时不再返回全部 hidden_states）。"""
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
    captured = {}
    with torch.no_grad():
        if store is not None:
            store.clear()
            try:
                out = model(input_ids=input_ids, attention_mask=attn, use_cache=False,
                            logits_to_keep=1)
            except TypeError:
                out = model(input_ids=input_ids, attention_mask=attn, use_cache=False)
            for li in layers:
                captured[li] = store[li].float().cpu()
            store.clear()  # 及时释放 GPU 侧引用，降低下一批 OOM 风险
            del out
        else:  # 回退路径：hook 不可用时返回全部 hidden_states
            try:
                out = model(input_ids=input_ids, attention_mask=attn, use_cache=False,
                            output_hidden_states=True, logits_to_keep=1)
            except TypeError:
                out = model(input_ids=input_ids, attention_mask=attn, use_cache=False,
                            output_hidden_states=True)
            for li in layers:
                captured[li] = out.hidden_states[li].float().cpu()
            del out
    del input_ids, attn
    return captured


def flush_chunk(out_dir: Path, chunk_idx: int, layers: list[int], rows: list[dict],
                acc: dict[int, list], args, manif: dict) -> Path:
    """把累积的一批故事写成 npz 块（每层一份 [Σ内容token, D] float16 + offsets）。"""
    import numpy as np

    path = out_dir / f"chunk_{chunk_idx:03d}.npz"
    n_tok = np.array([r["n_content"] for r in rows], dtype="int32")
    offsets = np.concatenate([[0], np.cumsum(n_tok)]).astype("int64")
    payload = {
        "offsets": offsets,
        "story_ids": np.array([r["story_id"] for r in rows], dtype="U64"),
        "words": np.array([r["word"] for r in rows], dtype="U64"),
        "topic_index": np.array([r["topic_index"] for r in rows], dtype="int32"),
        "n_tokens": np.array([r["n_tokens"] for r in rows], dtype="int32"),
        "n_content": n_tok,
        "layers": np.array(layers, dtype="int32"),
        "token_start": np.array([args.token_start], dtype="int32"),
    }
    for li in layers:
        stacked = (np.concatenate(acc[li], axis=0) if acc[li]
                   else np.zeros((0, manif["hidden_size"] or 2048), dtype="float16"))
        payload[f"tok_L{li}"] = stacked.astype("float16")
    np.savez(path, **payload)
    for li in layers:
        acc[li].clear()
    return path


def main() -> int:
    """执行 token 级残差提取。"""
    ap = argparse.ArgumentParser(description="T3b token 级残差提取（5 层单遍）")
    ap.add_argument("--words", default="all", help="comma dir_ids，或 'all'（默认）")
    ap.add_argument("--stories-dir", type=Path, default=DEFAULT_STORIES)
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--tokenizer", type=Path, default=DEFAULT_TOKENIZER)
    ap.add_argument("--shards", type=Path, default=DEFAULT_SHARDS)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--layers", default=DEFAULT_LAYERS, help="逗号分隔的 hidden_states 索引")
    ap.add_argument("--token-start", type=int, default=0, help="丢弃位置 < token_start 的 token")
    ap.add_argument("--max-stories-per-word", type=int, default=0, help="0=全部")
    ap.add_argument("--batch-size", type=int, default=4, help="单批故事数（OOM 时自动减半）")
    ap.add_argument("--chunk-stories", type=int, default=60)
    ap.add_argument("--gpus", default="0,1")
    ap.add_argument("--gpu-max-memory", default="17GiB")
    ap.add_argument("--cpu-max-memory", default="96GiB")
    ap.add_argument("--time-budget-s", type=float, default=2100.0)
    ap.add_argument("--dry-run", action="store_true", help="只分词与过滤，不加载模型")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    os.environ.setdefault("USE_HUB_KERNELS", "NO")
    T0_holder[0] = time.perf_counter()

    layers = [int(x) for x in str(args.layers).split(",") if x.strip()]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    manif_path = args.out_dir / "extract_manifest.json"
    command = "python " + " ".join(sys.argv)
    catalog = load_catalog(args.catalog)
    if args.words.strip() == "all":
        # 默认取 stories 目录下实际存在的词，避免对 catalog 其余 94 词刷缺失日志
        words = sorted(p.stem for p in args.stories_dir.glob("*.jsonl"))
    else:
        words = [w.strip() for w in args.words.split(",") if w.strip()]
    unknown = [w for w in words if w not in catalog]
    if unknown:
        raise SystemExit(f"unknown dir_id(s): {unknown}")

    word_records = load_story_records(args.stories_dir, words, args.max_stories_per_word)
    if not word_records:
        raise SystemExit(f"no stories found under {args.stories_dir}")
    n_total = sum(len(v) for v in word_records.values())
    log(f"words={len(word_records)} stories={n_total} layers={layers} "
        f"bs={args.batch_size} chunk={args.chunk_stories} token_start={args.token_start}")

    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(str(args.tokenizer))

    items = []  # (word, rec, ids, keep_positions)
    skipped: list[dict] = []
    ratios: list[float] = []
    for word, recs in word_records.items():
        for rec in recs:
            ids = tok(rec["text"], add_special_tokens=False)["input_ids"]
            pieces = [tok.decode([i]) for i in ids]  # 字节级 BPE 需 decode 才是真实文本
            mask = content_mask(pieces)
            keep = [i for i in range(args.token_start, len(ids)) if mask[i]]
            if not keep:
                skipped.append({"story_id": rec["story_id"], "n_tokens": len(ids)})
                continue
            ratios.append(len(keep) / max(1, len(ids) - args.token_start))
            items.append((word, rec, ids, keep))

    log(f"tokenized: usable={len(items)} skipped={len(skipped)} "
        f"content_ratio mean={sum(ratios) / max(1, len(ratios)):.3f} "
        f"min={min(ratios) if ratios else 0:.3f}")

    manif = {
        "task": "T3b token 级残差提取（5 层单遍）",
        "script": str(Path(__file__).resolve()),
        "command": command,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model_revision": MODEL_REVISION,
        "model_path": str(args.shards),
        "layers": layers,
        "hidden_states_index_meaning": "hidden_states[0]=embeddings; hidden_states[L]=第 L 个 decoder block 之后的残差流",
        "token_start": args.token_start,
        "batch_size": args.batch_size,
        "chunk_stories": args.chunk_stories,
        "token_filter": {
            "rule": "剔除 Unicode 类别 P/Z/S/N（标点/空白/符号/数字）、整 token 命中的高频虚词表、纯粒子 token、纯数词 token；保留其余内容 token",
            "stopwords_n": len(STOPWORDS),
        },
        "n_stories_total": n_total,
        "n_stories_usable": len(items),
        "n_stories_skipped": len(skipped),
        "skipped": skipped,
        "content_ratio_mean": round(sum(ratios) / max(1, len(ratios)), 4) if ratios else None,
        "content_ratio_min": round(min(ratios), 4) if ratios else None,
        "content_ratio_max": round(max(ratios), 4) if ratios else None,
        "hidden_size": None,
        "chunks": [],
        "oom_fallback_bs1": 0,
        "time_budget_exhausted": False,
        "blocked": False,
        "blocked_reason": None,
    }

    if args.dry_run:
        manif["dry_run"] = True
        manif_path.write_text(json.dumps(manif, ensure_ascii=False, indent=2), encoding="utf-8")
        log("dry-run complete（未加载模型、未写 npz）")
        return 0

    import numpy as np
    import torch

    if not torch.cuda.is_available():
        manif.update({"blocked": True,
                      "blocked_reason": "torch.cuda.is_available()==False；未在 CPU 上尝试 70GB BF16 前向",
                      "unblock_condition": "释放一张 20GB GPU 后重跑"})
        manif_path.write_text(json.dumps(manif, ensure_ascii=False, indent=2), encoding="utf-8")
        err("GPU 不可用 -> blocked")
        return 2

    # 长度分桶，减少 padding 浪费
    items.sort(key=lambda it: len(it[2]))
    deadline = T0_holder[0] + args.time_budget_s
    try:
        model, tok, load_meta = build_model(args)
    except Exception as exc:
        manif.update({"blocked": True, "blocked_reason": f"model load raised: {exc}"})
        manif_path.write_text(json.dumps(manif, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2
    manif["model_load"] = load_meta
    if model is None:
        manif.update({"blocked": True, "blocked_reason": f"model load failed: {load_meta['load_error']}"})
        manif_path.write_text(json.dumps(manif, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2
    manif["hidden_size"] = load_meta.get("hidden_size")
    n_layers_avail = load_meta.get("num_hidden_layers") or 0
    bad_layers = [L for L in layers if L > n_layers_avail]
    if bad_layers:
        manif.update({"blocked": True,
                      "blocked_reason": f"layers {bad_layers} > num_hidden_layers {n_layers_avail}"})
        manif_path.write_text(json.dumps(manif, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2
    log(f"model ready: layers={n_layers_avail} hidden={manif['hidden_size']}")

    handles, store = register_capture_hooks(model, layers)
    capture_mode = "forward_hooks" if handles is not None else "output_hidden_states"
    manif["capture_mode"] = capture_mode
    log(f"capture mode = {capture_mode}")

    rows: list[dict] = []
    acc: dict[int, list] = {li: [] for li in layers}
    chunk_idx = 0
    n_done = 0
    batch_seconds: list[float] = []
    cur_bs = args.batch_size
    t_sweep = time.perf_counter()
    i = 0
    while i < len(items):
        if time.perf_counter() > deadline:
            manif["time_budget_exhausted"] = True
            err(f"time budget exhausted at story {n_done}/{len(items)}；写出已完成块")
            break
        batch = items[i:i + cur_bs]
        t0 = time.perf_counter()
        while True:
            try:
                captured = forward_layers(model, tok, [it[2] for it in batch], layers,
                                          torch, handles, store)
                break
            except torch.cuda.OutOfMemoryError:
                torch.cuda.empty_cache()
                manif["oom_fallback_bs1"] += 1
                if cur_bs <= 1:
                    raise
                cur_bs = max(1, cur_bs // 2)
                err(f"OOM at story {n_done}；batch 降级为 {cur_bs} 后重试")
                batch = items[i:i + cur_bs]
        bs_used = len(batch)
        batch_seconds.append(time.perf_counter() - t0)

        for k, (word, rec, ids, keep) in enumerate(batch):
            keep_idx = torch.tensor(keep, dtype=torch.long)
            for li in layers:
                seg = captured[li][k][keep_idx]  # [n_content, D]
                acc[li].append(seg.numpy().astype("float16"))
            rows.append({
                "story_id": rec["story_id"], "word": word,
                "topic_index": int(rec.get("topic_index", -1)),
                "n_tokens": len(ids), "n_content": len(keep),
            })
        del captured
        n_done += bs_used
        i += bs_used

        if len(rows) >= args.chunk_stories or i >= len(items):
            path = flush_chunk(args.out_dir, chunk_idx, layers, rows, acc, args, manif)
            manif["chunks"].append({"file": path.name, "n_stories": len(rows),
                                    "n_content_tokens": int(sum(r["n_content"] for r in rows))})
            log(f"chunk {chunk_idx:03d} -> {path.name} "
                f"({len(rows)} stories, done {n_done}/{len(items)}, "
                f"mean_batch={sum(batch_seconds) / max(1, len(batch_seconds)):.2f}s)")
            rows = []
            chunk_idx += 1

    if rows:  # 超时中断时把残余故事落盘
        path = flush_chunk(args.out_dir, chunk_idx, layers, rows, acc, args, manif)
        manif["chunks"].append({"file": path.name, "n_stories": len(rows),
                                "n_content_tokens": int(sum(r["n_content"] for r in rows))})
        log(f"final chunk {chunk_idx:03d} -> {path.name} ({len(rows)} stories)")

    manif["timings"] = {
        "sweep_seconds": round(time.perf_counter() - t_sweep, 1),
        "total_seconds": round(time.perf_counter() - T0_holder[0], 1),
        "mean_batch_seconds": round(sum(batch_seconds) / max(1, len(batch_seconds)), 3),
        "n_batches": len(batch_seconds),
    }
    manif["n_stories_extracted"] = n_done
    manif["output_dir"] = str(args.out_dir)
    manif_path.write_text(json.dumps(manif, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"manifest -> {manif_path}；extracted={n_done} chunks={len(manif['chunks'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
