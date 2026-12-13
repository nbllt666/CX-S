#!/usr/bin/env python3
"""T2b batch daemon: run gen_stories.py batch by batch, resumably, with limits.

Splits the (word x topic) task grid into batches, runs each batch as its own
`gen_stories.py --resume` process so a crash or a bad batch never kills the run:

  * per-batch checkpoint  -> daemon_state.json (stories dir) + batch ledger
  * resume                -> `--resume` inside each batch, gaps backfilled later
  * failure retry         -> `--batch-retries`, failed batch is skipped, not fatal
  * progress log          -> <reports>/t2b_gen_daemon_<run_id>.log (daemon + child)
  * GPU gate              -> VRAM used / temperature checked before every batch
  * wall-clock limit      -> `--max-hours`, checked before + enforced during a batch

Single-word batches are the default unit: one word is a natural checkpoint and
keeps engine restarts (35-65 s each) amortised over >= 20 stories.

Examples
--------
  python gen_daemon.py --plan-only
  python gen_daemon.py --topics 20 --per-topic 2 --max-hours 2
  python gen_daemon.py --words all --topics 100 --per-topic 12 --max-hours 8 --batch-words 1
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
GEN = HERE / "gen_stories.py"
REPRESENTATIVE_WORDS = [
    "happy", "calm", "love", "proud", "hopeful", "nostalgic",
    "sad", "regret", "jealous", "angry", "afraid", "exhausted",
]
PRIOR_SECONDS_PER_STORY = 8.0     # fallback when no gen_seconds on disk yet
PRIOR_STARTUP_SECONDS = 55.0      # one engine cold/warm start per batch


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Logger:
    """Console (short) + log file (full, daemon and child lines interleaved)."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = path.open("a", encoding="utf-8")
        self.t0 = time.monotonic()

    def info(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        el = int(time.monotonic() - self.t0)
        line = f"[{stamp}] [INFO] {msg} (elapsed {el}s)"
        print(line, flush=True)
        self.fh.write(line + "\n")
        self.fh.flush()

    def error(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        el = int(time.monotonic() - self.t0)
        line = f"[{stamp}] [ERROR] {msg} (elapsed {el}s)"
        print(line, flush=True)
        self.fh.write(line + "\n")
        self.fh.flush()

    def raw(self, line: str) -> None:
        self.fh.write(line + "\n")
        self.fh.flush()

    def child(self, line: str) -> None:
        self.raw(line)
        if any(k in line for k in ("progress", "ERROR", "READY", "complete", "nothing to do")):
            print(f"    | {line}", flush=True)

    def close(self) -> None:
        self.fh.close()


# --------------------------------------------------------------------------- #
# GPU gate
# --------------------------------------------------------------------------- #
def gpu_status(gpu: int) -> dict | None:
    """VRAM used (MiB) + temperature (C) for one GPU, or None if unavailable."""
    try:
        out = subprocess.run(
            ["nvidia-smi", f"--id={gpu}",
             "--query-gpu=memory.used,temperature.gpu,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0 or not out.stdout.strip():
        return None
    parts = [p.strip() for p in out.stdout.strip().splitlines()[0].split(",")]
    try:
        return {"mem_used_mib": int(parts[0]), "temp_c": int(parts[1]), "util_pct": int(parts[2])}
    except (IndexError, ValueError):
        return None


def gpu_gate(args, log: Logger) -> bool:
    """True when the GPU is free/cool enough. Retries, then gives up (run blocked)."""
    for attempt in range(args.gpu_retries + 1):
        st = gpu_status(args.gpu)
        if st is None:
            log.error(f"nvidia-smi unavailable for GPU{args.gpu} (attempt {attempt + 1})")
        else:
            log.info(f"GPU{args.gpu}: used={st['mem_used_mib']}MiB "
                     f"temp={st['temp_c']}C util={st['util_pct']}%")
            if st["mem_used_mib"] <= args.max_gpu_used_mib and st["temp_c"] <= args.max_gpu_temp:
                return True
            log.error(f"GPU{args.gpu} busy/hot: used={st['mem_used_mib']}MiB "
                      f"(limit {args.max_gpu_used_mib}) temp={st['temp_c']}C (limit {args.max_gpu_temp})")
        if attempt < args.gpu_retries:
            log.info(f"waiting {args.gpu_wait}s for GPU{args.gpu} to free up")
            time.sleep(args.gpu_wait)
    return False


# --------------------------------------------------------------------------- #
# story corpus helpers
# --------------------------------------------------------------------------- #
def count_stories(stories_dir: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    if not stories_dir.is_dir():
        return counts
    for p in sorted(stories_dir.glob("*.jsonl")):
        n = 0
        with p.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    n += 1
        counts[p.stem] = n
    return counts


def seconds_per_story(stories_dir: Path) -> float:
    secs: list[float] = []
    if stories_dir.is_dir():
        for p in stories_dir.glob("*.jsonl"):
            with p.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        v = json.loads(line).get("gen_seconds")
                    except Exception:
                        continue
                    if isinstance(v, (int, float)) and v > 0:
                        secs.append(float(v))
    if len(secs) < 5:
        return PRIOR_SECONDS_PER_STORY
    return round(statistics.median(secs), 2)


def corpus_summary(stories_dir: Path, words: list[str]) -> dict:
    """Length/topic shape of the stories on disk, written into the run ledger."""
    lengths: list[float] = []
    outliers = 0
    topics: dict[str, set] = {}
    for w in words:
        p = stories_dir / f"{w}.jsonl"
        if not p.exists():
            continue
        buckets = topics.setdefault(w, set())
        with p.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                lengths.append(float(rec.get("length", 0)))
                if rec.get("length_outlier"):
                    outliers += 1
                buckets.add(rec.get("topic_index"))
    if not lengths:
        return {"stories": 0}
    ordered = sorted(lengths)
    return {
        "stories": len(ordered),
        "length_outliers": outliers,
        "length_min": int(ordered[0]),
        "length_p50": int(ordered[len(ordered) // 2]),
        "length_max": int(ordered[-1]),
        "topics_per_word": {w: len(t) for w, t in sorted(topics.items())},
    }


# --------------------------------------------------------------------------- #
# batch plan
# --------------------------------------------------------------------------- #
def build_batches(words: list[str], topics: int, per_topic: int,
                  batch_words: int, batch_topics: int) -> list[dict]:
    """Word groups x topic blocks. Each batch re-runs a topic prefix with --resume."""
    blocks: list[int] = []
    if batch_topics and batch_topics < topics:
        end = batch_topics
        while end < topics:
            blocks.append(end)
            end += batch_topics
    blocks.append(topics)  # final block always covers the full topic range

    batches: list[dict] = []
    step = max(1, batch_words)
    for i in range(0, len(words), step):
        group = words[i:i + step]
        for block_end in blocks:
            batches.append({
                "words": group,
                "topics": block_end,
                "per_topic": per_topic,
                "target": len(group) * block_end * per_topic,
            })
    return batches


def pending_for(batch: dict, counts: dict[str, int], topics: int, per_topic: int) -> int:
    """Stories this batch can still produce (upper bound: target minus on-disk)."""
    prev_topics = 0
    for w in batch["words"]:
        want = batch["topics"] * per_topic
        have = counts.get(w, 0)
        target_here = want - have
        if target_here > 0:
            prev_topics += target_here
    return max(0, prev_topics)


# --------------------------------------------------------------------------- #
# child process runner
# --------------------------------------------------------------------------- #
def run_batch(cmd: list[str], log: Logger, timeout: float | None) -> tuple[str, int, bool]:
    """Run one gen_stories.py process. Returns (status, returncode, timed_out)."""
    log.info("exec: " + " ".join(cmd[1:]))
    proc = subprocess.Popen(
        cmd, cwd=str(HERE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    killed = threading.Event()

    def _kill() -> None:
        killed.set()
        try:
            proc.terminate()
        except Exception:
            pass

    timer = threading.Timer(timeout, _kill) if timeout and timeout > 0 else None
    if timer:
        timer.start()
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            log.child(line.rstrip())
        rc = proc.wait()
    finally:
        if timer:
            timer.cancel()
    if killed.is_set():
        return "timeout", rc if rc is not None else -1, True
    return ("ok" if rc == 0 else "failed"), rc, False


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="Batch daemon for emotion-abstracted story generation")
    ap.add_argument("--words", default=",".join(REPRESENTATIVE_WORDS),
                    help="comma dir_ids, or 'all'")
    ap.add_argument("--topics", type=int, default=20, help="topics per word (prefix of the built-in list)")
    ap.add_argument("--per-topic", type=int, default=2, help="stories per topic")
    ap.add_argument("--batch-words", type=int, default=1, help="words per batch (1 = one word per batch)")
    ap.add_argument("--batch-topics", type=int, default=0,
                    help="topic block size; 0 = all topics in one batch per word group")
    ap.add_argument("--batch-retries", type=int, default=1, help="retries for a failed batch")
    ap.add_argument("--max-hours", type=float, default=0.0, help="wall-clock limit; 0 = no limit")
    ap.add_argument("--max-gpu-used-mib", type=int, default=4096, help="GPU gate: max VRAM already used")
    ap.add_argument("--max-gpu-temp", type=int, default=85, help="GPU gate: max temperature (C)")
    ap.add_argument("--gpu-retries", type=int, default=2, help="GPU gate re-checks before giving up")
    ap.add_argument("--gpu-wait", type=int, default=60, help="seconds between GPU gate re-checks")
    ap.add_argument("--gpu", type=int, default=1)
    ap.add_argument("--expert-vram", type=int, default=8)
    ap.add_argument("--max-new-tokens", type=int, default=400)
    ap.add_argument("--temperature", type=float, default=0.9)
    ap.add_argument("--top-k", type=int, default=40)
    ap.add_argument("--max-retries", type=int, default=2, help="per-story retries passed to gen_stories.py")
    ap.add_argument("--length-retries", type=int, default=1,
                    help="regenerations when a story exceeds --length-hard-max (passed to gen_stories.py)")
    ap.add_argument("--stories-dir", type=Path, default=HERE / "stories")
    ap.add_argument("--reports-dir", type=Path, default=REPO_ROOT / "data" / "reports" / "motivation_v2")
    ap.add_argument("--plan-only", action="store_true", help="print the batch plan and exit")
    ap.add_argument("--run-id", default=None)
    args = ap.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    run_id = args.run_id or datetime.now().strftime("%Y%m%d_%H%M%S")
    log = Logger(args.reports_dir / f"t2b_gen_daemon_{run_id}.log")
    state_path = args.stories_dir / "daemon_state.json"

    if args.words.strip() == "all":
        catalog = json.loads((REPO_ROOT / "data" / "generated" / "emotion171" / "catalog.json")
                             .read_text(encoding="utf-8"))
        words = [d["dir_id"] for d in catalog["directions"]]
    else:
        words = [w.strip() for w in args.words.split(",") if w.strip()]

    batches = build_batches(words, args.topics, args.per_topic,
                            args.batch_words, args.batch_topics)
    counts = count_stories(args.stories_dir)
    sps = seconds_per_story(args.stories_dir)
    total_target = len(words) * args.topics * args.per_topic
    have_total = sum(counts.get(w, 0) for w in words)

    log.info(f"run_id={run_id} words={len(words)} topics={args.topics} per_topic={args.per_topic} "
             f"target={total_target} on_disk={have_total} batches={len(batches)} "
             f"est={sps}s/story")
    log.info(f"stories_dir={args.stories_dir}")
    log.info(f"log={log.path}")

    plan_rows = []
    for i, b in enumerate(batches, 1):
        pend = pending_for(b, counts, args.topics, args.per_topic)
        est = pend * sps + PRIOR_STARTUP_SECONDS
        plan_rows.append((i, ",".join(b["words"]), b["topics"], pend, est))
        log.info(f"batch {i:>02d}/{len(batches)}: words={','.join(b['words'])} "
                 f"topics<={b['topics']} pending={pend} est={est / 60:.1f}min")

    total_pending = sum(r[3] for r in plan_rows)
    total_est = sum(r[4] for r in plan_rows)
    log.info(f"plan: pending={total_pending} est_wall={total_est / 3600:.2f}h "
             f"({total_est / 60:.0f}min) max_hours={args.max_hours or 'none'}")

    if args.plan_only:
        log.info("plan-only: nothing executed")
        log.close()
        return 0

    # ---------------------------------------------------------------- run
    state = {
        "run_id": run_id,
        "started_at": now_iso(),
        "target": {"words": words, "topics": args.topics, "per_topic": args.per_topic,
                   "total_target": total_target, "on_disk_at_start": have_total},
        "plan": {"batches": len(batches), "pending": total_pending, "est_wall_seconds": int(total_est),
                 "sec_per_story": sps, "max_hours": args.max_hours or None},
        "batches": [],
        "status": "running",
        "blocked": False,
        "unblock_condition": None,
    }

    def save_state() -> None:
        state["updated_at"] = now_iso()
        args.stories_dir.mkdir(parents=True, exist_ok=True)
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(state_path)

    start = time.monotonic()
    deadline = start + args.max_hours * 3600 if args.max_hours > 0 else None
    produced_total = 0
    failed_batches: list[int] = []
    stop_reason = "completed"

    try:
        if not gpu_gate(args, log):
            state.update({
                "status": "blocked",
                "blocked": True,
                "blocked_at": now_iso(),
                "blocked_reason": f"GPU{args.gpu} unavailable or busy/hot at run start",
                "unblock_condition": (
                    f"GPU{args.gpu} 显存占用 <= {args.max_gpu_used_mib} MiB 且温度 <= {args.max_gpu_temp} C "
                    "(关闭其它占卡进程后重跑同一条命令即可断点续跑)"
                ),
            })
            save_state()
            log.error("run blocked: " + state["blocked_reason"])
            log.error("unblock: " + state["unblock_condition"])
            return 3

        for i, b in enumerate(batches, 1):
            pend = pending_for(b, counts, args.topics, args.per_topic)
            if pend == 0:
                log.info(f"batch {i:>02d}/{len(batches)}: already complete, skipping")
                state["batches"].append({"index": i, "words": b["words"], "topics": b["topics"],
                                         "status": "skipped_complete", "produced": 0})
                save_state()
                continue

            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    stop_reason = "max_hours_reached"
                    log.info(f"max-hours reached before batch {i}; stopping")
                    break
                if remaining < max(60.0, 0.3 * (pend * sps + PRIOR_STARTUP_SECONDS)):
                    stop_reason = "max_hours_insufficient_for_next_batch"
                    log.info(f"only {remaining / 60:.1f}min left, less than batch {i} estimate "
                             f"({(pend * sps + PRIOR_STARTUP_SECONDS) / 60:.1f}min); stopping")
                    break

            if not gpu_gate(args, log):
                state.update({
                    "status": "blocked",
                    "blocked": True,
                    "blocked_at": now_iso(),
                    "blocked_reason": f"GPU{args.gpu} unavailable/busy before batch {i}",
                    "unblock_condition": (
                        f"释放 GPU{args.gpu} (used <= {args.max_gpu_used_mib} MiB, temp <= {args.max_gpu_temp} C) "
                        "后重跑同一条命令；已生成部分会被 --resume 跳过"
                    ),
                })
                save_state()
                stop_reason = "blocked"
                log.error(f"run blocked before batch {i}")
                break

            cmd = [sys.executable, str(GEN),
                   "--words", ",".join(b["words"]),
                   "--topics", str(b["topics"]),
                   "--per-topic", str(b["per_topic"]),
                   "--resume",
                   "--gpu", str(args.gpu),
                   "--expert-vram", str(args.expert_vram),
                   "--max-new-tokens", str(args.max_new_tokens),
                   "--temperature", str(args.temperature),
                   "--top-k", str(args.top_k),
                   "--max-retries", str(args.max_retries),
                   "--length-retries", str(args.length_retries),
                   "--out-dir", str(args.stories_dir)]

            before = sum(count_stories(args.stories_dir).get(w, 0) for w in b["words"])
            batch_record = {"index": i, "words": b["words"], "topics": b["topics"],
                            "started_at": now_iso(), "target_pending": pend}
            attempt = 0
            status, rc, timed_out = "failed", -1, False
            while attempt <= args.batch_retries:
                timeout = None
                if deadline is not None:
                    timeout = max(30.0, deadline - time.monotonic())
                status, rc, timed_out = run_batch(cmd, log, timeout)
                after = sum(count_stories(args.stories_dir).get(w, 0) for w in b["words"])
                gained = after - before
                log.info(f"batch {i:>02d} attempt {attempt + 1}: status={status} rc={rc} "
                         f"produced={gained} topics<={b['topics']}")
                if status == "ok":
                    break
                attempt += 1
                if timed_out:
                    break
                before = after  # retry counts only new stories
                if attempt <= args.batch_retries:
                    log.error(f"batch {i} failed (rc={rc}); retry {attempt}/{args.batch_retries}")
                    time.sleep(10)

            produced_total += max(0, gained)
            batch_record.update({"finished_at": now_iso(), "status": status,
                                 "attempts": attempt + 1, "produced": max(0, gained),
                                 "returncode": rc})
            state["batches"].append(batch_record)
            save_state()

            if status == "timeout":
                stop_reason = "max_hours_reached_mid_batch"
                log.info("stopping: wall-clock limit hit inside batch (partial batch is resumable)")
                break
            if status == "failed":
                failed_batches.append(i)
                log.error(f"batch {i} still failing after {attempt} retries; continuing with next batch")

            elapsed = time.monotonic() - start
            counts = count_stories(args.stories_dir)
            have = sum(counts.get(w, 0) for w in words)
            pct = have / total_target * 100 if total_target else 0.0
            log.info(f"PROGRESS stories={have}/{total_target} ({pct:.1f}%) "
                     f"produced_this_run={produced_total} failed_batches={len(failed_batches)} "
                     f"elapsed={elapsed / 60:.1f}min")
    except KeyboardInterrupt:
        stop_reason = "interrupted"
        log.error("interrupted by user; state saved, rerun with --resume semantics")
    finally:
        counts = count_stories(args.stories_dir)
        have = sum(counts.get(w, 0) for w in words)
        state.update({
            "finished_at": now_iso(),
            "status": "blocked" if state["blocked"] else ("completed" if stop_reason == "completed" else stop_reason),
            "stop_reason": stop_reason,
            "produced_this_run": produced_total,
            "on_disk_total": have,
            "progress_pct": round(have / total_target * 100, 2) if total_target else 0.0,
            "failed_batches": failed_batches,
            "wall_seconds": int(time.monotonic() - start),
            "corpus": corpus_summary(args.stories_dir, words),
        })
        save_state()
        summary = args.reports_dir / "gen_daemon_summary.json"
        summary.parent.mkdir(parents=True, exist_ok=True)
        summary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info(f"stop_reason={stop_reason} produced_this_run={produced_total} "
                 f"on_disk={have}/{total_target} ({state['progress_pct']}%) "
                 f"failed_batches={failed_batches} wall={(time.monotonic() - start) / 60:.1f}min")
        log.info(f"state -> {state_path}")
        log.info(f"summary -> {summary}")
        log.close()

    if state["blocked"]:
        return 3
    return 0 if not failed_batches else 4


if __name__ == "__main__":
    raise SystemExit(main())
