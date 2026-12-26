#!/usr/bin/env python3
"""预注册 2×2 诊断：用服务同款 Q4 GGUF 引擎生成 192 条对照语料（RP 故事 / 真实决策 × CoT off/thinking）。

* 模板用 tokenizer_qwen36.apply_chat_template(enable_thinking=True/False)；
* greedy（temperature=0, seed=0），CoT off max_new=256，thinking max_new=512；
* 逐条记录 prompt_ids / gen_ids / 切分点 / 文本 / 是否含 </think> / 是否触顶；
* 输出 data/generated/emotion171/option4/cot_source_2x2/generated.json + probes.tsv（完整序列 token id）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMO = ROOT / "build" / "motivation_v2" / "emotion171"
if str(EMO) not in sys.path:
    sys.path.insert(0, str(EMO))
import behavior_acceptance_pilot3 as P3  # noqa: E402
import t7_inject as T7  # noqa: E402

PROMPTS = HERE / "cot_source_2x2_prompts.json"
OUT_DIR = ROOT / "data" / "generated" / "emotion171" / "option4" / "cot_source_2x2"
OUT_JSON = OUT_DIR / "generated.json"
OUT_TSV = OUT_DIR / "probes.tsv"
OUT_LOG = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "cot_source_2x2_generate.log"
TOKENIZER = ROOT / "data" / "models" / "tokenizer_qwen36"
EXIST_TABLE = ROOT / "data" / "generated" / "emotion171" / "steer_vectors_loadable.json"
THINK_START = 248068
THINK_END = 248069
MAX_NEW = {"off": 256, "thinking": 512}
MAX_SEQ = 1800
COT_MODES = ("off", "thinking")
T0 = time.time()


def log(msg: str) -> None:
    """日志（控制台 + 文件）。"""
    line = f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time() - T0:.1f}s)"
    print(line, flush=True)
    OUT_LOG.parent.mkdir(parents=True, exist_ok=True)
    with OUT_LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def write_json(path: Path, obj: dict) -> None:
    """原子写 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def chat_ids(tok, messages: list[dict], think: bool) -> list[int]:
    """按模板编码 chat 消息；think=True/False 控制 CoT。"""
    out = tok.apply_chat_template(
        messages, add_generation_prompt=True, tokenize=True, enable_thinking=bool(think)
    )
    ids = out["input_ids"] if hasattr(out, "keys") else out
    return [int(x) for x in ids]


def ask_gen(engine, ids: list[int], max_new: int, timeout_s: float = 600.0) -> dict:
    """发送一条 GEN 并收齐 token；返回 tokens/done/other 行。"""
    engine.send(f"GEN {max_new} temperature=0 seed=0 " + ",".join(str(i) for i in ids))
    toks: list[int] = []
    done_line = None
    info_lines: list[str] = []
    while True:
        item = engine.next_line(timeout_s)
        if item is None:
            raise SystemExit(f"GEN 超时；stderr tail:\n{T7.tail(engine.err, 20)}")
        _, line = item
        if line.startswith("T "):
            toks.append(int(line[2:]))
        elif line.startswith("DONE"):
            done_line = line
            break
        elif line.startswith("ERR "):
            raise SystemExit(f"GEN 被拒：{line}")
        elif line.startswith("INFO "):
            if len(info_lines) < 5:
                info_lines.append(line[:300])
    return {"tokens": toks, "done_line": done_line, "info_lines": info_lines}


def main() -> None:
    """主流程。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true", help="只生成 1 对×2 版本×2 模式 = 4 条")
    args = ap.parse_args()
    from transformers import AutoTokenizer

    doc = json.loads(PROMPTS.read_text(encoding="utf-8"))
    rows = doc["rows"]
    if args.smoke:
        rows = [r for r in rows if r["word"] == "angry" and r["source"] == "rp_story" and r["pair_index"] == 0]
        log(f"SMOKE rows={len(rows)} (expect 2)")
    tok = AutoTokenizer.from_pretrained(str(TOKENIZER))
    special = set(int(x) for x in tok.all_special_ids)
    log(f"prompts rows={len(rows)} special_ids={sorted(special)} think_ids=({THINK_START},{THINK_END})")
    P3.TABLE = EXIST_TABLE
    argv = P3.build_argv()
    log(f"argv={argv}")

    out: dict = {
        "task": "预注册 2×2 诊断语料生成（RP 故事 / 真实决策 × CoT off/thinking）",
        "prereg": doc["prereg"],
        "prompts_path": str(PROMPTS.relative_to(ROOT)).replace("\\", "/"),
        "prompts_sha256": hashlib.sha256(PROMPTS.read_bytes()).hexdigest(),
        "model": "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf (strata-q36 --serve, GPU1)",
        "tokenizer": str(TOKENIZER.relative_to(ROOT)).replace("\\", "/"),
        "prompts_sha": doc.get("prompts_sha"),
        "max_new": MAX_NEW,
        "think_token_ids": {"start": THINK_START, "end": THINK_END},
        "engine_argv": argv,
        "started_at": P3.now_iso(),
        "status": "running",
        "records": [],
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    engine = T7.Engine(argv)
    try:
        ready = P3.wait_ready(engine)
        log(f"READY {ready[:100]}")
        n_total = len(rows) * len(COT_MODES)
        done = 0
        for row in rows:
            for mode in COT_MODES:
                think = mode == "thinking"
                pids = chat_ids(tok, row["messages"], think)
                r = ask_gen(engine, pids, MAX_NEW[mode])
                gids = r["tokens"]
                # 切分：</think> 在生成 token 中的位置
                end_pos = None
                for i, t in enumerate(gids):
                    if t == THINK_END:
                        end_pos = i
                        break
                if mode == "thinking":
                    # thinking 段为生成 token 中 </think> 之前（去掉边界 think 起始 token）
                    if end_pos is None:
                        seg_start, seg_end = 0, len(gids)  # 无 </think>：整段视为 thinking 前缀（标 end_missing）
                        think_slice = list(range(len(pids) + seg_start, len(pids) + seg_end))
                    else:
                        think_tokens = gids[:end_pos]
                        start_off = 1 if think_tokens and think_tokens[0] == THINK_START else 0
                        seg_start, seg_end = start_off, end_pos
                        think_slice = list(range(len(pids) + seg_start, len(pids) + seg_end))
                    ans_start = (end_pos + 1) if end_pos is not None else len(gids)
                    answer_slice = list(range(len(pids) + ans_start, len(pids) + len(gids)))
                    extract_slice = think_slice
                else:
                    # off：生成段全部作为 answer；若模型仍生成 </think> 则取其后的部分
                    if end_pos is not None:
                        seg_start, seg_end = end_pos + 1, len(gids)
                    else:
                        seg_start, seg_end = 0, len(gids)
                    answer_slice = list(range(len(pids) + seg_start, len(pids) + len(gids)))
                    think_slice = []
                    extract_slice = answer_slice
                full_ids = pids + gids
                if len(full_ids) > MAX_SEQ:
                    raise SystemExit(f"{row['item_id']}_{mode}: full seq {len(full_ids)} > {MAX_SEQ}")
                text = tok.decode(gids, skip_special_tokens=False)
                think_text = tok.decode(gids[:max(0, end_pos if end_pos is not None else len(gids))], skip_special_tokens=True) if mode == "thinking" else ""
                ans_text = tok.decode(gids[((end_pos + 1) if end_pos is not None else (0 if mode == "off" else len(gids))):], skip_special_tokens=True)
                rec = {
                    "item_id": row["item_id"], "word": row["word"], "label_zh": row["label_zh"],
                    "source": row["source"], "pair_index": row["pair_index"], "variant": row["variant"],
                    "topic": row["topic"], "cot_mode": mode,
                    "key": f"{row['item_id']}_{mode}",
                    "prompt_ids": pids, "gen_ids": gids, "full_ids_len": len(full_ids),
                    "n_prompt_tokens": len(pids), "n_gen_tokens": len(gids),
                    "think_end_pos_in_gen": end_pos,
                    "has_think_end": bool(end_pos is not None),
                    "hit_max_new": bool(len(gids) >= MAX_NEW[mode]),
                    "extract_token_positions": extract_slice,
                    "n_extract_tokens": len(extract_slice),
                    "prompt_phase_has_think_end": bool(THINK_END in pids),
                    "done_line": r["done_line"],
                    "info_lines": r["info_lines"],
                    "text": text, "think_text": think_text, "answer_text": ans_text,
                }
                out["records"].append(rec)
                done += 1
                if done % 4 == 0 or done == n_total:
                    write_json(OUT_JSON, out)
                    log(f"gen {done}/{n_total} {rec['key']} gen={len(gids)} extract={len(extract_slice)} hit_max={rec['hit_max_new']} think_end={end_pos}")
                    # 同时刷新 probe TSV（用当前已完成记录）
                    with OUT_TSV.open("w", encoding="utf-8", newline="\n") as fh:
                        for rr in out["records"]:
                            fh.write(rr["key"] + "\t" + ",".join(str(x) for x in (rr["prompt_ids"] + rr["gen_ids"])) + "\n")
        out["status"] = "complete"
        out["finished_at"] = P3.now_iso()
        out["elapsed_s"] = round(time.time() - T0, 1)
        write_json(OUT_JSON, out)
        with OUT_TSV.open("w", encoding="utf-8", newline="\n") as fh:
            for rr in out["records"]:
                fh.write(rr["key"] + "\t" + ",".join(str(x) for x in (rr["prompt_ids"] + rr["gen_ids"])) + "\n")
        log(f"ALL DONE records={len(out['records'])} elapsed={out['elapsed_s']}s")
    except Exception as exc:
        out["status"] = "error"
        out["error"] = repr(exc)
        out["finished_at"] = P3.now_iso()
        write_json(OUT_JSON, out)
        raise
    finally:
        try:
            engine.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
