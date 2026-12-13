#!/usr/bin/env python3
"""T2a pilot: emotion-abstracted story generation with local Qwen3.6 (GGUF, GPU1).

The prompt never names the target emotion word; each story must convey it through
scene, action and detail only. One JSONL file per emotion word, append + resume.

Runs the models through the Strata `strata-q36` line-protocol engine inside WSL
(the same binary used by the repo's own probes), because no llama.cpp binding is
installed. Tokenisation happens on the Windows side with the repo tokenizer.

Examples
--------
  python gen_stories.py --dry-run
  python gen_stories.py --words happy --topics 1 --per-topic 1      # connectivity
  python gen_stories.py --words happy,calm --topics 2 --per-topic 1 # smoke
  python gen_stories.py --words all --topics 100 --per-topic 12 --resume
"""
from __future__ import annotations

import argparse
import hashlib
import json
import queue
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]  # emotion171 -> motivation_v2 -> build -> CX-S

DEFAULT_CATALOG = REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json"
DEFAULT_TOKENIZER = REPO_ROOT / "data" / "models" / "tokenizer_qwen36"
DEFAULT_SYNONYMS = HERE / "leak_synonyms.json"
DEFAULT_OUT = HERE / "stories"

DEFAULT_ENGINE = "/mnt/c/CX-S/build/engine/strata-q36"
DEFAULT_MODEL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
WSL_DISTRO = "Ubuntu-24.04"

PROMPT_VERSION = "t2a_abstract_v2"
MODEL_REVISION = "Qwen3.6-35B-A3B-UD-Q4_K_XL"

# Length gate: the prompt asks for 100-200 chars; anything above LENGTH_HARD_MAX is
# regenerated once (as long as attempts remain) and then flagged as `length_outlier`.
LENGTH_MIN = 100
LENGTH_SOFT_MAX = 200
LENGTH_HARD_MAX = 220

# 12 representative words: one per major emotion family in the 106-word catalog.
REPRESENTATIVE_WORDS = [
    "happy", "calm", "love", "proud", "hopeful", "nostalgic",
    "sad", "regret", "jealous", "angry", "afraid", "exhausted",
]

# 100 neutral story scenes; emotion is carried by the writing, not the topic.
TOPICS = [
    "深夜便利店", "末班地铁", "旧照片", "雨天公交站", "搬家那天", "凌晨的厨房",
    "医院走廊", "毕业典礼", "第一次上班", "台风过境", "菜市场清晨", "婚礼现场",
    "火车站台", "山顶日出", "海边黄昏", "停电的夜晚", "屋顶天台", "老式理发店",
    "图书馆闭馆前", "修好的旧钟", "窗外的大雪", "走廊尽头", "加班的办公室", "生日蛋糕",
    "小区的长椅", "雨中出租车", "夜市摊位", "父亲的工具箱", "母亲的针线盒", "空荡的教室",
    "回老家的路", "机场候机厅", "快递站门口", "公园的湖", "街角咖啡店", "末班公交",
    "医院的窗", "手机没电时", "突然的来电", "楼道里的灯", "修车铺", "新年钟声",
    "夏夜的蚊帐", "秋天的落叶", "冬天的被窝", "春天的第一朵花", "雨中撑伞", "夕阳下的球场",
    "教室最后一排", "值日生", "操场跑道", "早自习", "黑板上的字", "毕业照",
    "第一次独自旅行", "陌生的城市", "出租屋的窗", "楼下的流浪猫", "阳台的花", "晾衣绳",
    "晒被子", "做饭时", "洗碗时", "照镜子", "剪头发", "试衣服",
    "排队结账", "等一个结果", "挂号窗口", "找钥匙", "收拾行李", "写信",
    "删掉一条消息", "翻聊天记录", "听一首老歌", "看一部老电影", "重读一本书", "整理衣柜",
    "打扫房间", "给花浇水", "喂鱼", "遛狗", "哄孩子睡觉", "教孩子骑车",
    "和陌生人拼桌", "同学聚会", "同事下班后", "第一次见家长", "搬家前的最后一晚", "送别",
    "接站", "久别重逢", "擦肩而过", "道歉那天", "被误解时", "说再见",
    "一个人的生日", "雨停之后", "天亮之前", "打完一场球", "关掉最后一盏灯",
]


# --------------------------------------------------------------------------- #
# small deterministic helpers
# --------------------------------------------------------------------------- #
def make_seed(*parts) -> int:
    """Stable 31-bit seed from the task coordinates (reproducible + resumable)."""
    h = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(h[:8], 16) % (2**31 - 1)


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def err(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] [ERROR] {msg}", flush=True)


# --------------------------------------------------------------------------- #
# tokenizer + prompt
# --------------------------------------------------------------------------- #
class Tokenizer:
    def __init__(self, path: Path):
        from transformers import AutoTokenizer  # local import: only needed when not dry-run

        self.tok = AutoTokenizer.from_pretrained(str(path))

    def encode_chat(self, system: str, user: str) -> list[int]:
        msgs = [{"role": "system", "content": system},
                {"role": "user", "content": user}]
        out = self.tok.apply_chat_template(
            msgs, add_generation_prompt=True, tokenize=True, enable_thinking=False,
        )
        ids = out["input_ids"] if hasattr(out, "keys") else out
        return list(ids)

    def decode(self, ids: list[int]) -> str:
        return self.tok.decode(ids, skip_special_tokens=True)


def build_prompt(label_zh: str, category: str, topic: str, forbidden: list[str]) -> tuple[str, str]:
    terms = [t for t in forbidden if t and t != label_zh]
    terms_txt = "、".join(dict.fromkeys(terms[:8])) or "（无额外词）"
    system = (
        "你是一位克制而细腻的中文小说作者。你的任务是用情节、动作、环境和人物反应"
        "让读者自然体会到某种情绪，而不是把它说出来。\n"
        "硬性要求：\n"
        f"1. 故事正文中绝对不能出现「{label_zh}」这个词；\n"
        f"2. 也不能使用它的同义词或近义词：{terms_txt}；\n"
        "3. 不要写“他感到很……”“她心里非常……”这类直接点明情绪的句子；\n"
        "4. 只输出故事正文本身，不要标题、不要解释、不要列点、不要 Markdown；\n"
        "5. 严格 100–200 字，超过 200 字视为失败。"
    )
    user = f"场景主题：{topic}。\n请写一个发生在这个场景里的故事片段。"
    return system, user


# --------------------------------------------------------------------------- #
# Strata engine client (line protocol over stdio, inside WSL)
# --------------------------------------------------------------------------- #
class Engine:
    def __init__(self, engine: str, model: str, gpu: int, max_context: int,
                 kv: str, expert_vram: int, startup_timeout: int = 420):
        self.cmd = [
            "wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--",
            engine,
            "--native", model,
            "--gpu", str(gpu),
            "--chunk", "512",
            "--max-context", str(max_context),
            "--kv", kv,
            "--mtp", "0",
            "--expert-vram", str(expert_vram),
            "--serve",
        ]
        self.startup_timeout = startup_timeout
        self.proc: subprocess.Popen | None = None
        self.q: queue.Queue = queue.Queue()
        self._start()

    def _start(self) -> None:
        log(f"starting engine: {' '.join(self.cmd[5:])}")
        t0 = time.monotonic()
        self.errlog = (HERE / "engine_stderr.log").open("w", encoding="utf-8", errors="replace")
        self.proc = subprocess.Popen(
            self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.errlog, text=True, bufsize=1,
        )
        threading.Thread(target=self._pump, args=(self.proc.stdout,), daemon=True).start()
        try:
            self._wait_prefix("READY", self.startup_timeout)
        except Exception:
            self.errlog.flush()
            tail = (HERE / "engine_stderr.log").read_text(encoding="utf-8", errors="replace")[-1500:]
            err(f"engine failed to become READY; stderr tail:\n{tail}")
            raise
        log(f"engine READY in {time.monotonic() - t0:.1f}s")

    def _pump(self, stream) -> None:
        for line in stream:
            self.q.put(line.rstrip("\r\n"))
        self.q.put(None)

    def _send(self, line: str) -> None:
        assert self.proc and self.proc.stdin
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def _next(self, timeout: float) -> str | None:
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("engine line timeout")

    def _wait_prefix(self, prefix: str, timeout: float) -> str:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = self._next(min(2.0, deadline - time.monotonic()))
            except TimeoutError:
                if self.proc is not None and self.proc.poll() is not None:
                    raise RuntimeError(f"engine exited (rc={self.proc.returncode}) before {prefix}")
                continue
            if line is None:
                raise RuntimeError(f"engine exited before {prefix}")
            if line.startswith(prefix):
                return line
        raise TimeoutError(prefix)

    def gen(self, ids: list[int], max_new: int, temperature: float, top_k: int,
            seed: int, timeout: float = 600.0) -> tuple[list[int], str]:
        keys = f"temperature={temperature} top_k={top_k} seed={seed}"
        self._send(f"GEN {max_new} {keys} {','.join(map(str, ids))}")
        toks: list[int] = []
        reason = "unknown"
        deadline = time.monotonic() + timeout
        while True:
            line = self._next(max(1.0, deadline - time.monotonic()))
            if line is None:
                raise RuntimeError("engine exited mid-request")
            if not line:
                continue
            tag = line.split(" ", 1)[0]
            if tag == "T":
                toks.append(int(line.split()[1]))
            elif tag == "DONE":
                parts = line.split()
                # DONE <produced> <n_ids> <prompt_ms> <tok_per_s> <reason> ...
                if len(parts) > 5:
                    reason = parts[5]
                elif len(parts) > 4:
                    reason = parts[4]
                else:
                    reason = parts[1] if len(parts) > 1 else "done"
                return toks, reason
            elif tag == "ERR":
                raise RuntimeError(f"engine error: {line}")
            # PP / STAT / RESUME / INFO lines are ignored

    def close(self) -> None:
        try:
            if getattr(self, "errlog", None):
                self.errlog.close()
        except Exception:
            pass
        try:
            if self.proc and self.proc.poll() is None:
                self._send("QUIT")
                self.proc.wait(timeout=15)
        except Exception:
            pass
        finally:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except Exception:
                    self.proc.kill()


# --------------------------------------------------------------------------- #
# catalog / IO
# --------------------------------------------------------------------------- #
def load_catalog(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    catalog = {}
    for d in data["directions"]:
        catalog[d["dir_id"]] = d
    return catalog


def load_synonyms(path: Path) -> dict:
    if not path.exists():
        err(f"synonym table not found: {path} (using labels only)")
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("words", {})


def resolve_words(arg: str, catalog: dict) -> list[str]:
    if arg.strip() == "all":
        return list(catalog.keys())
    out = [w.strip() for w in arg.split(",") if w.strip()]
    missing = [w for w in out if w not in catalog]
    if missing:
        raise SystemExit(f"unknown dir_id(s): {missing}")
    return out


def load_done_ids(path: Path) -> set[str]:
    done: set[str] = set()
    if not path.exists():
        return done
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                done.add(json.loads(line)["story_id"])
            except Exception:
                continue  # skip a torn final line from an interrupted run
    return done


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="Emotion-abstracted story generation (Qwen3.6 pilot)")
    ap.add_argument("--words", default=",".join(REPRESENTATIVE_WORDS),
                    help="comma dir_ids, or 'all'")
    ap.add_argument("--topics", type=int, default=100, help="number of topics (max %d)" % len(TOPICS))
    ap.add_argument("--per-topic", type=int, default=12, help="stories per topic")
    ap.add_argument("--resume", action="store_true", help="skip story_ids already on disk")
    ap.add_argument("--dry-run", action="store_true", help="build prompts only, no model")
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    ap.add_argument("--tokenizer", type=Path, default=DEFAULT_TOKENIZER)
    ap.add_argument("--synonyms", type=Path, default=DEFAULT_SYNONYMS)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--engine", default=DEFAULT_ENGINE)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--gpu", type=int, default=1)
    ap.add_argument("--max-context", type=int, default=1024)
    ap.add_argument("--kv", default="int8")
    ap.add_argument("--expert-vram", type=int, default=8)
    ap.add_argument("--max-new-tokens", type=int, default=400)
    ap.add_argument("--temperature", type=float, default=0.9)
    ap.add_argument("--top-k", type=int, default=40)
    ap.add_argument("--max-retries", type=int, default=2)
    ap.add_argument("--length-retries", type=int, default=1,
                    help="extra regenerations when len(text) > --length-hard-max")
    ap.add_argument("--length-hard-max", type=int, default=LENGTH_HARD_MAX,
                    help="length above which a story is an outlier (regenerated once, else flagged)")
    ap.add_argument("--dry-run-preview", type=int, default=3, help="prompts to print in dry-run")
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    catalog = load_catalog(args.catalog)
    synonyms = load_synonyms(args.synonyms)
    words = resolve_words(args.words, catalog)
    n_topics = min(args.topics, len(TOPICS))

    # Expand the task grid.
    tasks: list[dict] = []
    for word in words:
        meta = catalog[word]
        forbidden = [meta["label_zh"]] + synonyms.get(word, {}).get("terms", [])
        for ti in range(n_topics):
            topic = TOPICS[ti]
            for k in range(args.per_topic):
                sid = f"{word}_t{ti:03d}_s{k:02d}"
                tasks.append({
                    "word": word,
                    "label_zh": meta["label_zh"],
                    "category": meta["category"],
                    "topic_index": ti,
                    "topic": topic,
                    "story_index": k,
                    "story_id": sid,
                    "seed": make_seed(word, ti, k),
                    "forbidden": forbidden,
                })

    args.out_dir.mkdir(parents=True, exist_ok=True)
    done_by_word = {}
    pending = []
    for t in tasks:
        if args.resume:
            if t["word"] not in done_by_word:
                done_by_word[t["word"]] = load_done_ids(args.out_dir / f"{t['word']}.jsonl")
            if t["story_id"] in done_by_word[t["word"]]:
                continue
        pending.append(t)

    log(f"words={len(words)} topics={n_topics} per_topic={args.per_topic} "
        f"total_tasks={len(tasks)} pending={len(pending)} resume={args.resume}")

    tok = Tokenizer(args.tokenizer)

    if args.dry_run:
        for t in pending[: args.dry_run_preview]:
            system, user = build_prompt(t["label_zh"], t["category"], t["topic"], t["forbidden"])
            ids = tok.encode_chat(system, user)
            log(f"[dry-run] {t['story_id']} seed={t['seed']} prompt_tokens={len(ids)}")
            print("-" * 70)
            print("[system]", system)
            print("[user]", user)
        log("dry-run complete (no model calls)")
        return 0

    if not pending:
        log("nothing to do (all tasks already present)")
        return 0

    engine = Engine(args.engine, args.model, args.gpu, args.max_context, args.kv, args.expert_vram)
    produced = 0
    outliers = 0
    t_run0 = time.monotonic()
    latencies: list[float] = []
    handles: dict[str, object] = {}
    try:
        for i, t in enumerate(pending, 1):
            system, user = build_prompt(t["label_zh"], t["category"], t["topic"], t["forbidden"])
            ids = tok.encode_chat(system, user)
            text, reason, ntok, secs = "", "retry", 0, 0.0
            length_retries = 0
            max_attempts = args.max_retries + args.length_retries + 1
            for attempt in range(max_attempts):
                seed = t["seed"] + attempt
                t0 = time.monotonic()
                toks, reason = engine.gen(ids, args.max_new_tokens, args.temperature, args.top_k, seed)
                secs = time.monotonic() - t0
                text = tok.decode(toks).strip()
                ntok = len(toks)
                if not text:
                    log(f"empty decode for {t['story_id']} (reason={reason}); retry {attempt + 1}")
                    continue
                if len(text) > args.length_hard_max and length_retries < args.length_retries:
                    length_retries += 1
                    log(f"length {len(text)} > {args.length_hard_max} for {t['story_id']} "
                        f"(attempt {attempt + 1}); regenerating {length_retries}/{args.length_retries}")
                    continue
                break
            if not text:
                err(f"giving up on {t['story_id']} after {max_attempts} attempts")
                continue

            is_outlier = len(text) > args.length_hard_max
            if is_outlier:
                outliers += 1
                err(f"length_outlier {t['story_id']}: {len(text)} chars "
                    f"(>{args.length_hard_max}) recorded as-is after {length_retries} regeneration(s)")

            rec = {
                "story_id": t["story_id"],
                "word": t["word"],
                "label_zh": t["label_zh"],
                "category": t["category"],
                "topic_index": t["topic_index"],
                "topic": t["topic"],
                "story_index": t["story_index"],
                "seed": t["seed"],
                "temperature": args.temperature,
                "top_k": args.top_k,
                "model_revision": MODEL_REVISION,
                "prompt_version": PROMPT_VERSION,
                "length": len(text),
                "length_outlier": is_outlier,
                "length_retries": length_retries,
                "n_tokens": ntok,
                "gen_seconds": round(secs, 3),
                "finish_reason": reason,
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "text": text,
            }
            fh = handles.get(t["word"])
            if fh is None:
                fh = (args.out_dir / f"{t['word']}.jsonl").open("a", encoding="utf-8")
                handles[t["word"]] = fh
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            produced += 1
            latencies.append(secs)
            if i % 10 == 0 or i == len(pending):
                avg = sum(latencies) / len(latencies) if latencies else 0
                el = time.monotonic() - t_run0
                log(f"progress {i}/{len(pending)} produced={produced} outliers={outliers} "
                    f"avg={avg:.2f}s/story elapsed={el:.0f}s")
    finally:
        for fh in handles.values():
            fh.close()
        engine.close()

    log(f"run complete: produced={produced} length_outliers={outliers} "
        f"in {time.monotonic() - t_run0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
