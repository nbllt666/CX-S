#!/usr/bin/env python3
"""T3 残差提取（vLLM W4A16 路线）。

用 vLLM 0.34 离线 LLM（W4A16 权重、TP=2、nvfp4 KV、enforce_eager）跑 prompt 预填，
通过 vllm.general_plugins 插件 `vllm_residual_hook` 抓取 layers[19] 输出的残差流
= HF hidden_states[20]（第 20 个 decoder block 之后、final norm 之前），按
token 位置 >= token_start 取均值 → 逐篇残差向量（f32）。

用法（WSL，/opt/vv/bin/python）:
  .../w4a16_extract.py --mode dry --out /tmp/x.npz          # 只构造选择与分词清单
  .../w4a16_extract.py --mode smoke120 --out /mnt/c/CX-S/data/generated/emotion171/w4a16_smoke120.npz
  .../w4a16_extract.py --mode full --out /mnt/c/CX-S/data/generated/emotion171/w4a16_story_vectors.npz
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import struct
import sys
import time

_RID_SUFFIX = re.compile(r"^(.*)-[0-9a-f]{8}$")


def _norm_rid(rid: str) -> str:
    """去掉 vLLM 内部分配的 8 位十六进制随机后缀（external_req_id-xxxxxxxx）。"""
    m = _RID_SUFFIX.match(rid)
    return m.group(1) if m else rid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SEL_LOG_EVERY = 500


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def err(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg}", flush=True)


def load_catalog(path: str):
    data = json.load(open(path, encoding="utf-8"))
    return [d["dir_id"] for d in data["directions"]]


def read_jsonl(path: str):
    recs = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("text"):
                recs.append(r)
    return recs


def select_full(stories_dir: str, words: list[str], per_topic: int = 1):
    """每词按主题分层取每主题前 per_topic 篇（1 → 100 篇/词；12 → 全量 1,200 篇/词）。"""
    out = []
    for w in words:
        path = os.path.join(stories_dir, f"{w}.jsonl")
        if not os.path.isfile(path):
            raise SystemExit(f"missing stories: {path}")
        recs = read_jsonl(path)
        groups: dict[int, list] = {}
        for r in recs:
            groups.setdefault(int(r.get("topic_index", -1)), []).append(r)
        picked = []
        for t in sorted(groups):
            g = sorted(groups[t], key=lambda r: r["story_id"])
            picked.extend(g[:per_topic])
        picked.sort(key=lambda r: r["story_id"])
        out.extend(picked)
    return out


def select_ids(stories_dir: str, ids_path: str):
    """按 directions_12.npz 的 story_ids 顺序选片（用于与 BF16 逐篇对齐验证）。"""
    import numpy as np

    z = np.load(ids_path, allow_pickle=True)
    ids = [str(x) for x in z["story_ids"]]
    words = [str(x) for x in z["story_words"]]
    by_word: dict[str, dict[str, dict]] = {}
    out = []
    missing = []
    for i, (sid, w) in enumerate(zip(ids, words)):
        if w not in by_word:
            by_word[w] = {r["story_id"]: r for r in read_jsonl(os.path.join(stories_dir, f"{w}.jsonl"))}
        r = by_word[w].get(sid)
        if r is None:
            missing.append(sid)
            continue
        out.append(r)
    if missing:
        raise SystemExit(f"missing {len(missing)} story ids, e.g. {missing[:5]}")
    return out


def parse_spool(spool: str, layer_idx: int, dim: int = 2048):
    """读插件写出的二进制记录；过滤 warmup，去内部随机后缀；同 req 多 rank 时做一致性核对并去重。"""
    import numpy as np

    files = sorted(glob.glob(os.path.join(spool, f"records_l{layer_idx}_pid*.bin")))
    per_pid = {}
    n_warmup = 0
    for fp in files:
        recs = {}
        with open(fp, "rb") as f:
            while True:
                head = f.read(2)
                if len(head) < 2:
                    break
                (rl,) = struct.unpack("<H", head)
                rid = f.read(rl).decode("utf-8")
                body = f.read(12)
                if len(body) < 12:
                    break
                n, npos, tnorm = struct.unpack("<iif", body)
                vec = np.frombuffer(f.read(dim * 4), dtype="<f4").copy()
                if rid.startswith("_"):
                    n_warmup += 1
                    continue
                recs[_norm_rid(rid)] = (n, npos, tnorm, vec)
        per_pid[fp] = recs
    merged = {}
    dup_cos = []
    dup_n = 0
    for fp, recs in per_pid.items():
        for rid, val in recs.items():
            if rid in merged:
                dup_n += 1
                a = merged[rid][3].astype("float64")
                b = val[3].astype("float64")
                na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
                if na > 0 and nb > 0:
                    dup_cos.append(float(a @ b / (na * nb)))
            else:
                merged[rid] = val
    return merged, {
        "record_files": [os.path.basename(f) for f in files],
        "n_warmup_records_skipped": n_warmup,
        "n_unique_req": len(merged),
        "n_duplicate_records": dup_n,
        "dup_cos_min": min(dup_cos) if dup_cos else None,
        "dup_cos_mean": (sum(dup_cos) / len(dup_cos)) if dup_cos else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["dry", "smoke120", "full"], default="dry")
    ap.add_argument("--out", default=os.path.join(REPO, "data", "generated", "emotion171", "w4a16_story_vectors.npz"))
    ap.add_argument("--spool", default=os.path.join(REPO, "data", "generated", "emotion171", "w4a16_spool"))
    ap.add_argument("--stories-dir", default=os.path.join(HERE, "stories"))
    ap.add_argument("--catalog", default=os.path.join(REPO, "data", "generated", "emotion171", "catalog.json"))
    ap.add_argument("--ids-npz", default=os.path.join(REPO, "data", "generated", "emotion171", "directions_12.npz"))
    ap.add_argument("--tokenizer", default="/mnt/c/CX-S/data/models/tokenizer_qwen36")
    ap.add_argument("--model", default="/root/models/Qwen3.6-35B-A3B-W4A16")
    ap.add_argument("--tp", type=int, default=2)
    ap.add_argument("--gpu-util", type=float, default=0.85)
    ap.add_argument("--max-model-len", type=int, default=512)
    ap.add_argument("--max-num-seqs", type=int, default=256)
    ap.add_argument("--max-num-batched-tokens", type=int, default=8192)
    ap.add_argument("--layer-idx", type=int, default=19)
    ap.add_argument("--token-start", type=int, default=50)
    ap.add_argument("--per-topic", type=int, default=1, help="full 模式每词每主题取几篇（1=100 篇/词；12=全量 1,200 篇/词）")
    ap.add_argument("--clean-spool", action="store_true", default=True)
    ap.add_argument("--keep-spool", dest="clean_spool", action="store_false")
    args = ap.parse_args()

    t0 = time.time()
    words = load_catalog(args.catalog)
    if args.mode == "smoke120":
        records = select_ids(args.stories_dir, args.ids_npz)
    elif args.mode == "full":
        records = select_full(args.stories_dir, words, args.per_topic)
    else:
        records = select_full(args.stories_dir, words, args.per_topic)[:20]

    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(args.tokenizer)
    tokenized = []
    for r in records:
        ids = tok(r["text"], add_special_tokens=False)["input_ids"]
        tokenized.append(ids)
    lens = [len(x) for x in tokenized]
    log(f"mode={args.mode} selected={len(records)} token_len min={min(lens)} mean={sum(lens)/len(lens):.1f} max={max(lens)}")

    manifest = [
        {
            "idx": i,
            "story_id": r["story_id"],
            "word": r.get("word"),
            "topic_index": r.get("topic_index"),
            "n_tokens": len(ids),
        }
        for i, (r, ids) in enumerate(zip(records, tokenized))
    ]
    man_path = args.out + ".selection.json"
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump(manifest, open(man_path, "w", encoding="utf-8"), ensure_ascii=False)
    log(f"selection manifest -> {man_path}")

    if args.mode == "dry":
        log("dry mode: no model loaded")
        return 0

    os.environ["CXS_SPOOL_DIR"] = args.spool
    os.environ["CXS_TOKEN_START"] = str(args.token_start)
    os.environ["CXS_LAYER_IDX"] = str(args.layer_idx)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("VLLM_USE_FLASHINFER_SAMPLER", "0")
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0,1")
    if args.clean_spool and os.path.isdir(args.spool):
        for f in glob.glob(os.path.join(args.spool, "records_l*_pid*.bin")):
            os.remove(f)
    os.makedirs(args.spool, exist_ok=True)
    if os.path.exists(os.path.join(args.spool, "plugin.log")):
        os.remove(os.path.join(args.spool, "plugin.log"))

    import numpy as np

    from vllm import LLM, SamplingParams

    log("building LLM (this loads W4A16 weights, can take a couple of minutes)...")
    llm = LLM(
        model=args.model,
        tokenizer=args.tokenizer,
        tensor_parallel_size=args.tp,
        dtype="auto",
        max_model_len=args.max_model_len,
        gpu_memory_utilization=args.gpu_util,
        enforce_eager=True,
        trust_remote_code=True,
        language_model_only=True,
        kv_cache_dtype="nvfp4",
        max_num_seqs=args.max_num_seqs,
        max_num_batched_tokens=args.max_num_batched_tokens,
        enable_prefix_caching=False,
        disable_log_stats=True,
        seed=0,
    )
    log(f"LLM ready (elapsed {time.time() - t0:.1f}s)")

    prompts = [{"prompt_token_ids": ids} for ids in tokenized]
    sp = SamplingParams(max_tokens=1, temperature=0.0, ignore_eos=True)
    t1 = time.time()
    outputs = llm.generate(prompts, sp, use_tqdm=True)
    gen_s = time.time() - t1
    req_ids = [o.request_id for o in outputs]
    log(f"generate done: {len(outputs)} outputs in {gen_s:.1f}s ({sum(lens) / max(gen_s, 1e-9):.0f} prompt-tok/s)")

    merged, spool_meta = parse_spool(args.spool, args.layer_idx)
    log(f"spool: {json.dumps(spool_meta)}")
    out_keys = [_norm_rid(str(x)) for x in req_ids]
    log(f"output request_id sample: {req_ids[:3]} -> normalized {out_keys[:3]}; spool keys sample: {sorted(merged)[:3]}")

    vectors, n_toks, n_pos, tnorms, sids, swords, stopics = [], [], [], [], [], [], []
    missing = 0
    missing_examples = []
    for m, k_raw, k_norm in zip(manifest, req_ids, out_keys):
        rec = merged.get(k_norm) or merged.get(str(k_raw)) or merged.get(str(m["idx"]))
        if rec is None:
            missing += 1
            if len(missing_examples) < 5:
                missing_examples.append((m["idx"], m["story_id"], str(k_raw)))
            continue
        n, npos, tnorm, vec = rec
        vectors.append(vec)
        n_toks.append(n)
        n_pos.append(npos)
        tnorms.append(tnorm)
        sids.append(m["story_id"])
        swords.append(m["word"])
        stopics.append(m["topic_index"])

    if missing:
        log(f"missing {missing} reqs (examples: {missing_examples})")
    if not vectors:
        err("no vectors captured; check plugin.log in spool")
        return 2
    V = np.stack(vectors).astype("float32")
    meta = {
        "task": "T3 残差提取（vLLM W4A16 路线）",
        "mode": args.mode,
        "model": args.model,
        "model_revision": "Qwen3.6-35B-A3B-W4A16-88plug",
        "generator": "vllm-0.34.0",
        "tp": args.tp,
        "kv_cache_dtype": "nvfp4",
        "layer_idx": args.layer_idx,
        "hidden_states_index": args.layer_idx + 1,
        "index_meaning": "layers[19] 输出 hidden+residual 合并 = HF hidden_states[20]（第20个 decoder block 之后，final norm 之前）",
        "token_start": args.token_start,
        "n_selected": len(records),
        "n_captured": len(V),
        "n_missing": missing,
        "missing_examples": missing_examples,
        "vector_dim": V.shape[1],
        "vec_norm_mean": float(np.linalg.norm(V, axis=1).mean()),
        "token_norm_median_mean": float(np.mean(tnorms)),
        "prompt_tokens_total": int(sum(n_toks)),
        "gen_seconds": round(gen_s, 2),
        "prompt_tok_per_s": round(sum(n_toks) / max(gen_s, 1e-9), 1),
        "spool": spool_meta,
        "elapsed_s": round(time.time() - t0, 1),
    }
    np.savez(
        args.out,
        vectors=V,
        story_ids=np.array(sids, dtype="U64"),
        words=np.array(swords, dtype="U64"),
        topic_index=np.array(stopics, dtype="int32"),
        n_prompt_tokens=np.array(n_toks, dtype="int32"),
        n_positions=np.array(n_pos, dtype="int32"),
        token_norm_median=np.array(tnorms, dtype="float32"),
        layer_idx=np.array([args.layer_idx], dtype="int32"),
        token_start=np.array([args.token_start], dtype="int32"),
    )
    stats_path = os.path.splitext(args.out)[0] + "_stats.json"
    json.dump(meta, open(stats_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    log(f"saved {V.shape} -> {args.out} (missing={missing})")
    log(f"stats -> {stats_path}")
    return 0 if missing == 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
