#!/usr/bin/env python3
"""T2 vLLM 全量故事生成：106 词 × 100 主题 × 12 篇 = 127,200 篇。

与 `gen_stories.py` 同一 prompt/记录口径（prompt_version=t2a_abstract_v2、
story_id=`<word>_t{ti:03d}_s{k:02d}`、seed=make_seed(word,ti,k)、长度门 100-200、
>220 重生成一次），改走 vLLM OpenAI 兼容端点，支持高并发、断点续跑、
逐词 JSONL 追加与状态落盘。

环境：/c/Python314/python.exe（含 transformers/requests）。
示例：
  python gen_stories_vllm.py --base-url http://127.0.0.1:8001/v1 --model qwen36-w4a16 --concurrency 64
  python gen_stories_vllm.py --words happy --topics 1 --per-topic 1 --concurrency 1   # smoke
"""
from __future__ import annotations

import argparse
import concurrent.futures
import itertools
import json
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import gen_stories as G  # noqa: E402

REPORT_DIR = HERE.parents[2] / "data" / "reports" / "motivation_v2"
STATE_PATH = REPORT_DIR / "gen_vllm_state.json"
FAIL_PATH = REPORT_DIR / "gen_vllm_failures.jsonl"
MODEL_REVISION = "Qwen3.6-35B-A3B-W4A16-88plug"
GENERATOR = "vllm-0.34.0"


def log(msg: str) -> None:
    """带时间戳的终端日志。"""
    print(f"[{datetime.now().strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def make_tasks(args, catalog, synonyms, tok, done_by_word):
    """构造待生成任务列表；每个 (word, topic) 复用同一渲染好的 prompt 字符串。"""
    words = G.resolve_words(args.words, catalog)
    n_topics = min(args.topics, len(G.TOPICS))
    tasks = []
    n_existing = 0
    for word in words:
        meta = catalog[word]
        forbidden = [meta["label_zh"]] + synonyms.get(word, {}).get("terms", [])
        done = done_by_word.get(word, set())
        for ti in range(n_topics):
            topic = G.TOPICS[ti]
            rendered = None
            for k in range(args.per_topic):
                sid = f"{word}_t{ti:03d}_s{k:02d}"
                if sid in done:
                    n_existing += 1
                    continue
                if rendered is None:
                    system, user = G.build_prompt(meta["label_zh"], meta["category"], topic, forbidden)
                    rendered = tok.tok.apply_chat_template(
                        [{"role": "system", "content": system}, {"role": "user", "content": user}],
                        add_generation_prompt=True, tokenize=False, enable_thinking=False,
                    )
                tasks.append({
                    "word": word,
                    "story_id": sid,
                    "label_zh": meta["label_zh"],
                    "category": meta["category"],
                    "topic_index": ti,
                    "topic": topic,
                    "story_index": k,
                    "seed": G.make_seed(word, ti, k),
                    "prompt": rendered,
                })
    return tasks, n_existing


_tls = threading.local()
_url_rr = itertools.count()
_url_lock = threading.Lock()


def _session() -> requests.Session:
    """线程局部 HTTP 会话（keep-alive）。"""
    s = getattr(_tls, "session", None)
    if s is None:
        s = requests.Session()
        _tls.session = s
    return s


def generate_one(task: dict, args) -> dict:
    """生成一条故事（含长度/空文本重试）；失败返回 error 记录。"""
    urls = args.urls
    if len(urls) == 1:
        url = urls[0] + "/completions"
    else:
        with _url_lock:
            idx = next(_url_rr)
        url = urls[idx % len(urls)] + "/completions"
    max_attempts = args.max_retries + args.length_retries + 1
    length_retries = 0
    last_err = ""
    for attempt in range(max_attempts):
        seed = task["seed"] + attempt
        t0 = time.monotonic()
        try:
            payload = {
                "model": args.model,
                "prompt": task["prompt"],
                "max_tokens": args.max_new_tokens,
                "temperature": args.temperature,
                "top_k": args.top_k,
                "seed": seed,
                "stop": ["<|im_end|>", "<|endoftext|>"],
            }
            r = _session().post(url, json=payload, timeout=(10, args.request_timeout))
            secs = time.monotonic() - t0
            if r.status_code != 200:
                last_err = f"HTTP {r.status_code}: {r.text[:200]}"
                time.sleep(min(2.0, 0.2 * (attempt + 1)))
                continue
            obj = r.json()
            ch = (obj.get("choices") or [{}])[0]
            text = str(ch.get("text") or "")
            for s in ("<|im_end|>", "<|endoftext|>"):
                text = text.replace(s, "")
            text = text.strip()
            reason = ch.get("finish_reason") or "stop"
            ntok = int((obj.get("usage") or {}).get("completion_tokens") or 0)
            if not text:
                last_err = "empty text"
                continue
            if len(text) > args.length_hard_max and length_retries < args.length_retries:
                length_retries += 1
                continue
            return {
                "story_id": task["story_id"],
                "word": task["word"],
                "label_zh": task["label_zh"],
                "category": task["category"],
                "topic_index": task["topic_index"],
                "topic": task["topic"],
                "story_index": task["story_index"],
                "seed": task["seed"],
                "temperature": args.temperature,
                "top_k": args.top_k,
                "model_revision": MODEL_REVISION,
                "generator": GENERATOR,
                "kv_cache_dtype": args.kv_dtype,
                "prompt_version": G.PROMPT_VERSION,
                "length": len(text),
                "length_outlier": bool(len(text) > args.length_hard_max),
                "length_retries": length_retries,
                "n_tokens": ntok,
                "gen_seconds": round(secs, 3),
                "finish_reason": str(reason),
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "text": text,
            }
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {exc}"
            time.sleep(min(2.0, 0.2 * (attempt + 1)))
    return {"story_id": task["story_id"], "error": last_err, "task": task}


def write_state(state: dict) -> None:
    """原子写状态 JSON（tmp + replace）。"""
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(STATE_PATH)


def main() -> int:
    ap = argparse.ArgumentParser(description="vLLM 全量故事生成（Qwen3.6 W4A16）")
    ap.add_argument("--base-url", default="http://127.0.0.1:8001/v1",
                    help="OpenAI 兼容端点；多实例时用逗号分隔（按任务轮询分配）")
    ap.add_argument("--model", default="qwen36-w4a16")
    ap.add_argument("--words", default="all")
    ap.add_argument("--topics", type=int, default=100)
    ap.add_argument("--per-topic", type=int, default=12)
    ap.add_argument("--concurrency", type=int, default=64)
    ap.add_argument("--max-inflight", type=int, default=0, help="0 => 2*concurrency")
    ap.add_argument("--out-dir", type=Path, default=G.DEFAULT_OUT)
    ap.add_argument("--catalog", type=Path, default=G.DEFAULT_CATALOG)
    ap.add_argument("--tokenizer", type=Path, default=G.DEFAULT_TOKENIZER)
    ap.add_argument("--synonyms", type=Path, default=G.DEFAULT_SYNONYMS)
    ap.add_argument("--max-new-tokens", type=int, default=400)
    ap.add_argument("--temperature", type=float, default=0.9)
    ap.add_argument("--top-k", type=int, default=40)
    ap.add_argument("--timeout", type=float, default=0.0, help="总运行秒数上限，0=不限")
    ap.add_argument("--request-timeout", type=float, default=300.0)
    ap.add_argument("--max-retries", type=int, default=2)
    ap.add_argument("--length-retries", type=int, default=1)
    ap.add_argument("--length-hard-max", type=int, default=G.LENGTH_HARD_MAX)
    ap.add_argument("--kv-dtype", default="nvfp4", help="服务端 KV cache 量化类型（仅记录到样本元数据）")
    ap.add_argument("--log-every", type=int, default=200)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    args.urls = [u.strip().rstrip("/") for u in args.base_url.split(",") if u.strip()]
    sys.stdout.reconfigure(encoding="utf-8")

    catalog = G.load_catalog(args.catalog)
    synonyms = G.load_synonyms(args.synonyms)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    tok = G.Tokenizer(args.tokenizer)
    words = G.resolve_words(args.words, catalog)
    done_by_word = {w: G.load_done_ids(args.out_dir / f"{w}.jsonl") for w in words}
    tasks, n_existing = make_tasks(args, catalog, synonyms, tok, done_by_word)
    log(f"words={len(words)} topics={min(args.topics, len(G.TOPICS))} per_topic={args.per_topic} "
        f"existing={n_existing} pending={len(tasks)} concurrency={args.concurrency} urls={args.urls}")
    if args.dry_run:
        for t in tasks[:2]:
            log(f"dry-run {t['story_id']} seed={t['seed']} prompt_chars={len(t['prompt'])}")
        return 0
    if not tasks:
        log("nothing to do")
        return 0

    FAIL_PATH.parent.mkdir(parents=True, exist_ok=True)
    handles = {}
    lock = threading.Lock()
    start = time.time()
    state = {
        "task": "T2 vLLM 全量故事生成（W4A16）",
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_revision": MODEL_REVISION,
        "generator": GENERATOR,
        "kv_cache_dtype": args.kv_dtype,
        "base_url": ",".join(args.urls),
        "base_urls": args.urls,
        "model": args.model,
        "concurrency": args.concurrency,
        "pending_total": len(tasks),
        "produced": 0,
        "failed": 0,
        "status": "running",
    }
    produced = failed = 0
    outliers = 0
    last_state = 0.0
    max_inflight = args.max_inflight or max(args.concurrency * 2, args.concurrency + 8)
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency)
    inflight: dict[concurrent.futures.Future, dict] = {}
    it = iter(tasks)
    stop_at = start + args.timeout if args.timeout > 0 else None
    try:
        def fill() -> None:
            while len(inflight) < max_inflight:
                if stop_at is not None and time.time() >= stop_at:
                    return
                try:
                    t = next(it)
                except StopIteration:
                    return
                inflight[executor.submit(generate_one, t, args)] = t

        fill()
        while inflight:
            done, _ = concurrent.futures.wait(inflight, return_when=concurrent.futures.FIRST_COMPLETED)
            for fut in done:
                inflight.pop(fut)
                rec = fut.result()
                if "error" in rec:
                    failed += 1
                    with FAIL_PATH.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    continue
                w = rec["word"]
                fh = handles.get(w)
                if fh is None:
                    fh = (args.out_dir / f"{w}.jsonl").open("a", encoding="utf-8")
                    handles[w] = fh
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                produced += 1
                if rec.get("length_outlier"):
                    outliers += 1
                if produced % 20 == 0:
                    fh.flush()
            fill()
            now = time.time()
            if now - last_state >= 5.0 or produced + failed == len(tasks):
                last_state = now
                el = max(now - start, 1e-6)
                rate = produced / el
                rem = len(tasks) - produced - failed
                state.update({
                    "produced": produced, "failed": failed, "outliers": outliers,
                    "elapsed_s": round(el, 1), "rate_story_per_s": round(rate, 3),
                    "eta_hours": round(rem / rate / 3600, 2) if rate > 0 else None,
                    "progress_pct": round(100 * (produced + failed) / max(len(tasks), 1), 3),
                })
                write_state(state)
                log(f"progress produced={produced}/{len(tasks)} failed={failed} outliers={outliers} "
                    f"rate={rate:.2f}/s eta={state['eta_hours']}h")
            if stop_at is not None and time.time() >= stop_at:
                break
    except KeyboardInterrupt:
        log("KeyboardInterrupt -> stopping")
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
        for fh in handles.values():
            fh.close()
        el = max(time.time() - start, 1e-6)
        state.update({
            "produced": produced, "failed": failed, "outliers": outliers,
            "elapsed_s": round(el, 1), "status": "done" if produced + failed >= len(tasks) else "paused",
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        write_state(state)
        log(f"stop: produced={produced} failed={failed} outliers={outliers} elapsed={el:.0f}s status={state['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
