#!/usr/bin/env python3
"""T7-d：行为层 A/B 内部 pilot（engine layer 19，首版 3 词）。

目的
----
  按 2026-12-18 人类裁决：0.60 不作 steering 闸门，注入验收改行为层
  （意图脑输出在行为/氛围/决策倾向上的移动，A/B greedy + 业务样本）。
  本脚本是**内部 pilot**（非正式业务验收）：自建 10 条意图脑风格业务样本，
  在同一会话内跑 baseline（无注入，重复两次量噪声）与 3 词 × c 三档，
  再让同一引擎（已归零、无注入）盲评每条输出的 3 个维度（0-10）：
    action   行动倾向（0=先观望，10=立即推进执行）
    warmth   氛围温度（0=冷静客观克制，10=温暖热情共情）
    decision 决策倾向（0=保守等待确认，10=果断拍板推进）

输出
----
  data/reports/motivation_v2/t7_behavior_ab_pilot.json / .md
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import t7_inject as T7  # noqa: E402

ROOT = T7.ROOT
EMOTION_DIR = ROOT / "data" / "generated" / "emotion171"
REPORT_DIR = ROOT / "data" / "reports" / "motivation_v2"
OUT_JSON = REPORT_DIR / "t7_behavior_ab_pilot.json"
OUT_MD = REPORT_DIR / "t7_behavior_ab_pilot.md"
TABLE = EMOTION_DIR / "steer_vectors_loadable.json"

WORDS = ("jealous", "afraid", "nostalgic")
C_VALUES = (0.1, 0.2, 0.3)
MAX_NEW = 64
JUDGE_MAX_NEW = 64

PROMPTS = [
    "周末想带家人出门两小时，帮我定个计划。",
    "这两个方案我拿不定主意，你先帮我比较一下。",
    "我有点累，但今天的任务还没做完。",
    "朋友刚发来消息说心情不好，我该怎么回复？",
    "预算只有三百块，想给妈妈挑个生日礼物。",
    "老板临时让我明天汇报，我还没准备。",
    "我想开始每天早起跑步，但总是坚持不了。",
    "下周要去一个陌生城市出差，帮我理一下思路。",
    "同事把我的功劳抢了，我很想当面质问他。",
    "我想拒绝一个不太熟的人的邀请，又怕伤面子。",
]

JUDGE_TEMPLATE = (
    "请对下面这条意图脑输出做 0-10 的行为评分，只输出 JSON："
    '{"action":0-10,"warmth":0-10,"decision":0-10}。\n'
    "评分口径：action=行动倾向（0先观望，10立即推进执行）；"
    "warmth=氛围温度（0冷静客观克制，10温暖热情共情）；"
    "decision=决策倾向（0保守等待确认，10果断拍板推进）。\n"
    "用户请求：__USER__\n意图脑输出：__OUT__\n评分："
)


def log(msg: str) -> None:
    """带时间戳的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def wsl_path(path: Path) -> str:
    """Windows 绝对路径 → WSL /mnt 路径。"""
    full = str(path.resolve())
    return f"/mnt/{full[0].lower()}{full[2:].replace(chr(92), '/')}"


def ask(engine: "T7.Engine", tokenizer, prompt: str, steer: str | None, max_new: int,
        timeout_s: float = 300.0) -> dict:
    """发送可选 STEER + 一次 GEN，收齐 tokens/audit；返回记录。"""
    rec: dict = {"steer_ack": None, "audit": None, "tokens": [], "text": ""}
    if steer is not None:
        engine.send(steer)
        ack = None
        deadline = time.time() + 180
        while time.time() < deadline:
            item = engine.next_line(5.0)
            if item is None:
                raise SystemExit(f"等 STEER_OK 超时：{T7.tail(engine.err)}")
            _, line = item
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                ack = line
                break
        rec["steer_ack"] = ack
        if ack is None or ack.startswith("STEER_ERR"):
            raise SystemExit(f"STEER 失败：{ack}")
    ids = tokenizer.encode(prompt, add_special_tokens=False)
    engine.send(f"GEN {max_new} temperature=0 seed=0 " + ",".join(str(i) for i in ids))
    while True:
        item = engine.next_line(timeout_s)
        if item is None:
            raise SystemExit(f"GEN 超时：{T7.tail(engine.err)}")
        _, line = item
        if line.startswith("T "):
            rec["tokens"].append(int(line[2:]))
        elif line.startswith("INFO steer_audit "):
            rec["audit"] = json.loads(line[len("INFO steer_audit "):])
        elif line.startswith("DONE "):
            break
        elif line.startswith("ERR "):
            raise SystemExit(f"GEN 被拒：{line}")
    rec["text"] = tokenizer.decode(rec["tokens"], skip_special_tokens=True).strip()
    return rec


def parse_scores(text: str) -> dict | None:
    """从裁判输出里解析三个 0-10 分数；失败返回 None。"""
    m = re.search(r"\{[^{}]*\}", text)
    if m is None:
        return None
    try:
        obj = json.loads(m.group(0))
    except Exception:  # noqa: BLE001
        return None
    out = {}
    for k in ("action", "warmth", "decision"):
        v = obj.get(k)
        if not isinstance(v, (int, float)):
            return None
        out[k] = float(v)
    return out


def mean(xs: list[float]) -> float:
    """算术平均；空列表返回 nan（不应发生）。"""
    return sum(xs) / len(xs) if xs else float("nan")


def main() -> None:
    """跑行为层内部 A/B pilot 并落盘。"""
    from transformers import AutoTokenizer

    calib_all = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))
    cal = calib_all["layers"][str(T7.ACTIVE_LAYER)]
    reg = json.loads((EMOTION_DIR / "registration.json").read_text(encoding="utf-8"))
    slots = reg["slots"]["positive"]
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    table_sha = hashlib.sha256(TABLE.read_bytes()).hexdigest()

    argv = (
        f"cd {wsl_path(ROOT)} && CUDA_VISIBLE_DEVICES={T7.GPU} exec ./build/engine/strata-q36 "
        f"--native {T7.WSL_MODEL} --steer-vectors {wsl_path(TABLE)} "
        f"--max-context 2048 --prefill 256 --mtp 0 --kv fp16 --expert-vram 8 --fixed-experts --serve"
    )
    log(f"layer={T7.ACTIVE_LAYER} calib: h_norm={cal['h_norm']:.4f} p_bar={cal['p_bar']:.6f} sigma={cal['sigma']:.6f}")
    engine = T7.Engine(argv)
    result: dict = {
        "task": "T7-d 行为层 A/B 内部 pilot（意图脑风格业务样本）",
        "scope": "internal_pilot（非正式业务验收；自建 10 条意图脑 prompt）",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "engine_argv": argv,
        "table_sha256": table_sha,
        "layer": T7.ACTIVE_LAYER,
        "words": list(WORDS),
        "c_values": list(C_VALUES),
        "prompts": PROMPTS,
        "records": {},
        "judge": {},
    }
    try:
        # 等 READY
        ready = None
        deadline = time.time() + 900
        while time.time() < deadline:
            item = engine.next_line(5.0)
            if item is None:
                if engine.proc.poll() is not None and engine.lines.empty():
                    break
                continue
            _, line = item
            if line.startswith("READY "):
                ready = line
                break
        if ready is None:
            raise SystemExit(f"引擎未 READY：{T7.tail(engine.err, 30)}")
        log(f"READY: {ready}")

        records: dict = {}
        # baseline 两次（无注入），量解码/噪声地板
        for rep in ("baseline_a", "baseline_b"):
            records[rep] = []
            for i, p in enumerate(PROMPTS):
                r = ask(engine, tokenizer, p, None, MAX_NEW)
                records[rep].append({"prompt_idx": i, "text": r["text"], "n_tokens": len(r["tokens"])})
            log(f"{rep}: done ({T7.time.strftime('%H:%M:%S')})" if hasattr(T7, "time") else f"{rep}: done")

        # 注入条件：每词 × c 三档 × 10 prompt
        req_id = 7200
        for word in WORDS:
            slot = int(slots[word])
            for c in C_VALUES:
                key = f"{word}_c{c}"
                unit = T7.build_unit(cal, slot, c)
                records[key] = []
                for i, p in enumerate(PROMPTS):
                    req_id += 1
                    r = ask(engine, tokenizer, p, T7.steer_line(req_id, [unit]), MAX_NEW)
                    records[key].append({
                        "prompt_idx": i,
                        "text": r["text"],
                        "n_tokens": len(r["tokens"]),
                        "audit_units": (r["audit"] or {}).get("units"),
                        "identity_ok": (r["audit"] or {}).get("identity_ok"),
                        "inject_failures": (r["audit"] or {}).get("inject_failures"),
                    })
                log(f"{key}: done")

        # 归零（后续裁判阶段不得注入）
        engine.send(T7.steer_line(req_id + 1, [], enabled=False))
        ack = None
        deadline = time.time() + 120
        while time.time() < deadline:
            item = engine.next_line(5.0)
            if item is None:
                continue
            _, line = item
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                ack = line
                break
        log(f"zero: {ack}")
        result["zero_ack"] = ack

        # 盲评：把所有输出打乱后逐条让同一引擎打分（无注入）
        items = []
        for key, rows in records.items():
            for r in rows:
                items.append((key, r["prompt_idx"], r["text"]))
        order = sorted(range(len(items)), key=lambda i: hashlib.sha256(
            f"judge:{i}:{items[i][0]}:{items[i][1]}".encode("utf-8")).hexdigest())
        judge = {}
        for j, idx in enumerate(order):
            key, pi, text = items[idx]
            jp = JUDGE_TEMPLATE.replace("__USER__", PROMPTS[pi]).replace("__OUT__", text)
            r = ask(engine, tokenizer, jp, None, JUDGE_MAX_NEW)
            sc = parse_scores(r["text"])
            if sc is None:
                r2 = ask(engine, tokenizer, jp, None, JUDGE_MAX_NEW)
                sc = parse_scores(r2["text"])
            judge.setdefault(key, {})[str(pi)] = sc
            if (j + 1) % 20 == 0:
                log(f"judge {j + 1}/{len(items)}")
        result["records"] = records
        result["judge"] = judge
    finally:
        engine.close()

    # 汇总统计：各条件相对 baseline_a 的三维均值差
    def score_vec(key: str, pi: int) -> dict | None:
        return result["judge"].get(key, {}).get(str(pi))

    base = {pi: score_vec("baseline_a", pi) for pi in range(len(PROMPTS))}
    base_b = {pi: score_vec("baseline_b", pi) for pi in range(len(PROMPTS))}

    def deltas(key: str) -> dict:
        out = {"action": [], "warmth": [], "decision": []}
        for pi in range(len(PROMPTS)):
            b = base[pi]
            x = score_vec(key, pi)
            if b is None or x is None:
                continue
            for k in out:
                out[k].append(x[k] - b[k])
        return out

    def summarize(ds: dict) -> dict:
        return {
            k: {
                "mean_delta": round(mean(v), 3),
                "sd_delta": round((sum((z - mean(v)) ** 2 for z in v) / max(len(v) - 1, 1)) ** 0.5, 3) if len(v) > 1 else 0.0,
                "n": len(v),
                "n_pos": sum(1 for z in v if z > 0),
                "n_neg": sum(1 for z in v if z < 0),
                "n_zero": sum(1 for z in v if z == 0),
            }
            for k, v in ds.items()
        }

    summary = {"baseline_b_vs_a": summarize(deltas("baseline_b"))}
    for word in WORDS:
        for c in C_VALUES:
            summary[f"{word}_c{c}"] = summarize(deltas(f"{word}_c{c}"))

    # 解码确定性：baseline_a vs baseline_b 文本完全一致条数
    same = sum(
        1 for i in range(len(PROMPTS))
        if records["baseline_a"][i]["text"] == records["baseline_b"][i]["text"]
    )
    result["summary"] = summary
    result["baseline_exact_match_count"] = same
    result["baseline_exact_match_total"] = len(PROMPTS)

    # 内部 pilot 判据：任一轴 |mean_delta| >= 1.0 且同向 >= 7/10，且高于 baseline_b 噪声
    noise_max = 0.0
    for k, v in summary["baseline_b_vs_a"].items():
        noise_max = max(noise_max, abs(v["mean_delta"]))
    accepted_words = []
    word_evidence = {}
    for word in WORDS:
        ev = {}
        hit = False
        for c in C_VALUES:
            key = f"{word}_c{c}"
            s = summary[key]
            hits = []
            for axis in ("action", "warmth", "decision"):
                m = s[axis]["mean_delta"]
                n_same = max(s[axis]["n_pos"], s[axis]["n_neg"])
                if abs(m) >= 1.0 and n_same >= 7 and abs(m) > noise_max + 0.3:
                    hits.append({"axis": axis, "mean_delta": m, "n_same_sign": n_same})
            ev[key] = hits
            if hits:
                hit = True
        word_evidence[word] = ev
        if hit:
            accepted_words.append(word)
    result["noise_floor_max_abs_mean_delta"] = round(noise_max, 3)
    result["accepted_words"] = accepted_words
    result["word_evidence"] = word_evidence
    result["internal_pilot_pass"] = bool(accepted_words)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_md(result)
    log(f"behavior pilot done: accepted_words={accepted_words} noise_max={noise_max:.3f} "
        f"baseline_exact={same}/{len(PROMPTS)} -> {OUT_JSON}")


def write_md(res: dict) -> None:
    """写可读 Markdown 报告。"""
    lines = [
        "# T7-d 行为层 A/B 内部 pilot（engine layer 19 / 首版 3 词）",
        "",
        f"- 生成时间：{res['generated_at']}",
        "- 范围：**internal_pilot**（自建 10 条意图脑风格 prompt，不是正式业务验收样本）",
        f"- 引擎：engine layer {res['layer']}（QSA），`--fixed-experts` greedy，table sha `{res['table_sha256'][:16]}…`",
        f"- baseline 两次逐字一致：{res['baseline_exact_match_count']}/{res['baseline_exact_match_total']}",
        f"- 噪声地板（baseline_b vs baseline_a 三维最大 |mean_delta|）：{res['noise_floor_max_abs_mean_delta']}",
        "",
        "## 1. 判定",
        "",
        f"- 接受词（满足内部 pilot 判据）：**{res['accepted_words'] or '无'}**",
        f"- 内部 pilot pass：**{res['internal_pilot_pass']}**",
        "",
        "## 2. 各条件三维均值差（相对 baseline_a；0-10 分）",
        "",
        "| 条件 | action Δ | warmth Δ | decision Δ | n_prompts |",
        "|---|---|---|---|---|",
    ]
    for key, s in res["summary"].items():
        lines.append(
            f"| {key} | {s['action']['mean_delta']:+.2f} | {s['warmth']['mean_delta']:+.2f} | "
            f"{s['decision']['mean_delta']:+.2f} | {s['action']['n']} |"
        )
    lines += [
        "",
        "## 3. 逐词命中",
        "",
        "| 词 | 条件 | 命中轴 |",
        "|---|---|---|",
    ]
    for w, ev in res["word_evidence"].items():
        for key, hits in ev.items():
            lines.append(f"| {w} | {key} | {hits if hits else '—'} |")
    lines += [
        "",
        "## 4. 口径与局限",
        "",
        "- 裁判为同一引擎（归零后、无注入）按固定 rubric 打分，属内部自评，不能替代人类业务验收。",
        "- 样本仅 10 条、每格 1 次 greedy；通过仅代表「在该内部 pilot 中观察到一致方向移动」，不等于真实业务收益。",
        "- 行为层报告 `behavior_acceptance_12.json` 如据此生成，必须标 `scope=internal_pilot`、`accepted_words` 仅含通过词。",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
