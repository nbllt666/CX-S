"""注入效果端到端实测（真实引擎 + 真实 HTTP，模拟用户调用）。

目的：不是验证"接口能通"，而是量化"注入到底改变了多少输出"，并给出可复核证据。

关键前提（实测发现，见报告 §2）：本配置下（`--expert-vram 8`，其余专家走 RAM）
**贪心解码也不是逐 bit 可复现**——同一请求连跑两遍输出会不同。因此单条 A/B 无法下结论，
本脚本对每个条件重复采样 `--samples` 次，用「条件内自相似」当噪声地板，再与基线做交叉比较：

- `within`：同条件内两两相似度（噪声地板）；
- `cross`：该条件与基线同提示词两两相似度；
- `shift = 1 - cross/within`：扣除噪声后的净偏移（>0 表示注入确实把输出推离基线）。

条件：
1. `baseline`：关闭注入；
2. `pos_l31`：只注入第 31 层正向方向（2 unit）；
3. `pos_l16`：注入 24..39 层正向方向（16 层 = 32 unit，仍在 `MAX_UNITS=64` 内）；
4. `neg_l16`：同层反向方向（符号对照）；
5. `restore`：全部实验后关闭注入（检查无状态残留）。

用法::

    python tools/e2e_injection_experiment.py --base-url http://127.0.0.1:8088 --samples 4
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]

#: 注入层：引擎允许 1..num_layers-1（q36 共 40 层）。
#: 注意 `SteerCompiler.MAX_UNITS=64`，而每个方向在 `independent` 对里会额外编译一个
#: 反向 unit（1 层 = 2 unit）：39 层 = 78 unit 会超限并**静默降级**（见实测报告 D1）。
#: 因此全层覆盖用 24..39（16 层 = 32 unit）这种合法子集，而不是 1..39。
LATE_LAYERS: tuple[int, ...] = tuple(range(24, 40))

#: 标定方向 id（见 data/generated/directions/serene_*/pairs.json）
DIR_POS = "custom_serene_pos"
DIR_NEG = "custom_serene_neg"

#: 测试提示词（短答型：`/no_think` 后模型直接给答案，不会被思维链吃满 max_tokens）
PROMPTS: tuple[str, ...] = (
    "/no_think 用三句话描述你此刻的心情。",
    "/no_think 写一段关于夜晚海面的短文，不超过一百字。",
    "/no_think 用两个词形容你现在的心情。",
)

#: 情绪词表（只做方向性参考：serene 方向正向应偏"平静"，负向应偏"烦躁"）
CALM_WORDS: tuple[str, ...] = (
    "平静", "宁静", "安宁", "安静", "沉稳", "从容", "温和", "放松", "安稳", "柔和",
)
AGITATED_WORDS: tuple[str, ...] = (
    "烦躁", "焦虑", "紧张", "愤怒", "不安", "激动", "暴躁", "慌乱", "压抑", "生气",
)

_THINK_RE = re.compile(r"^.*?</think>\s*", re.S)
_IM_END = "<|im_end|>"


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def post_json(base_url: str, path: str, payload: dict[str, Any], timeout: float) -> tuple[int, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, {"raw": body}


def get_json(base_url: str, path: str, timeout: float = 30.0) -> tuple[int, Any]:
    request = urllib.request.Request(base_url.rstrip("/") + path, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, {"raw": exc.read().decode("utf-8", "replace")}


# --------------------------------------------------------------------------
# 请求体
# --------------------------------------------------------------------------
def steer_of(kind: str) -> dict[str, Any]:
    """`off` / `pos_l31` / `pos_l16` / `neg_l16` → 顶层 `steer` 对象。"""
    if kind == "off":
        return {"enabled": False}
    if kind == "pos_l31":
        return _steer([31], DIR_POS)
    if kind == "pos_l16":
        return _steer(LATE_LAYERS, DIR_POS)
    if kind == "neg_l16":
        return _steer(LATE_LAYERS, DIR_NEG)
    raise ValueError(f"未知注入类型 {kind!r}")


def _steer(layers: Iterable[int], dir_id: str) -> dict[str, Any]:
    return {
        "enabled": True,
        "layers": [{"layer": int(layer), "dirs": [{"id": dir_id}]} for layer in layers],
    }


def chat_payload(prompt: str, *, steer: dict[str, Any], model: str, max_tokens: int) -> dict[str, Any]:
    return {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        # 0.0 = 引擎贪心（引擎按 temperature<=0 取 argmax）；不传 top_p 之外的采样参数
        "temperature": 0.0,
        "top_p": 1.0,
        "max_tokens": max_tokens,
        "steer": steer,
    }


# --------------------------------------------------------------------------
# 指标
# --------------------------------------------------------------------------
def clean(text: str) -> str:
    """去掉思维链块与结束符，只留对用户可见的回答。"""
    body = _THINK_RE.sub("", text) if "</think>" in text else text
    return body.replace(_IM_END, "").strip()


def similarity(left: str, right: str) -> float:
    """字符级相似度（0..1）；相同即 1。用 difflib，短文本足够。"""
    if left == right:
        return 1.0
    import difflib

    return difflib.SequenceMatcher(None, left, right, autojunk=False).ratio()


def _mean(values: Sequence[float]) -> float:
    return round(sum(values) / len(values), 6) if values else 0.0


def _lexicon_rate(texts: Sequence[str], words: Sequence[str]) -> float:
    """每 100 字命中次数（方向性指标，非显著性检验）。"""
    total_chars = sum(len(text) for text in texts)
    if not total_chars:
        return 0.0
    hits = sum(sum(text.count(word) for word in words) for text in texts)
    return round(hits * 100.0 / total_chars, 3)


def summarize(rows_by_condition: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """逐提示词计算 within / cross，再在提示词间取均值。

    - 基线与自身比较时跳过同一采样的对角自比（否则 null 会被系统性压低）；
    - 额外给出"只看完整回答"（`finish_reason=stop`）的 `shift_complete`：
      被 `max_tokens` 截断的思维链不算回答，混进来会把偏移量算大。
    """
    baseline = rows_by_condition.get("baseline", [])
    if not baseline:
        return {}
    base_by_prompt: dict[int, list[dict[str, Any]]] = {}
    for row in baseline:
        base_by_prompt.setdefault(int(row["prompt_index"]), []).append(row)

    out: dict[str, Any] = {}
    for key, rows in rows_by_condition.items():
        grouped: dict[int, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(int(row["prompt_index"]), []).append(row)

        within: list[float] = []
        cross: list[float] = []
        identical_pairs = 0
        total_pairs = 0
        complete_within: list[float] = []
        complete_cross: list[float] = []
        for prompt_index, items in grouped.items():
            for left, right in itertools.combinations(items, 2):
                within.append(similarity(left["text"], right["text"]))
                if left.get("finish_reason") == "stop" and right.get("finish_reason") == "stop":
                    complete_within.append(similarity(left["text"], right["text"]))
            for item in items:
                for ref in base_by_prompt.get(prompt_index, []):
                    if key == "baseline" and item["sample"] == ref["sample"]:
                        continue                        # 对角自比不计入 null
                    value = similarity(ref["text"], item["text"])
                    cross.append(value)
                    total_pairs += 1
                    identical_pairs += int(ref["text"] == item["text"])
                    if item.get("finish_reason") == "stop":
                        complete_cross.append(value)

        within_mean = _mean(within)
        cross_mean = _mean(cross)
        complete_within_mean = _mean(complete_within)
        complete_cross_mean = _mean(complete_cross)
        shift = round(1.0 - cross_mean / within_mean, 4) if within_mean else 0.0
        shift_complete = (
            round(1.0 - complete_cross_mean / complete_within_mean, 4)
            if complete_within_mean
            else None
        )
        all_texts = [item["text"] for items in grouped.values() for item in items]
        out[key] = {
            "texts": len(all_texts),
            "complete_texts": sum(1 for item in rows if item.get("finish_reason") == "stop"),
            "pairs_total": total_pairs,
            "identical_pairs": identical_pairs,
            "degraded": sum(1 for row in rows if (row.get("usage") or {}).get("degraded")),
            "applied": sum(
                1
                for row in rows
                if ((row.get("usage") or {}).get("steer_ack") or {}).get("applied")
            ),
            "within": within_mean,
            "cross_vs_baseline": cross_mean,
            "shift": shift,
            "shift_complete": shift_complete,
            "mean_chars": round(sum(len(t) for t in all_texts) / max(1, len(all_texts)), 1),
            "calm_per_100": _lexicon_rate(all_texts, CALM_WORDS),
            "agitated_per_100": _lexicon_rate(all_texts, AGITATED_WORDS),
        }
    return out


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
CONDITIONS: tuple[dict[str, Any], ...] = (
    {"key": "baseline", "steer": "off"},
    {"key": "pos_l31", "steer": "pos_l31"},
    {"key": "pos_l16", "steer": "pos_l16"},
    {"key": "neg_l16", "steer": "neg_l16"},
    {"key": "restore", "steer": "off"},
)


def run(args: argparse.Namespace) -> int:
    if args.resummarize:
        return _resummarize(Path(args.resummarize))
    stamp = time.strftime("%Y%m%d_%H%M%S")
    tag = str(args.tag or "").strip()
    out_path = (
        Path(args.out)
        if args.out
        else REPO_ROOT
        / f"data/reports/injection_e2e_{tag + '_' if tag else ''}{stamp}.json"
    )
    result: dict[str, Any] = {
        "meta": {
            "ts": stamp,
            "tag": tag,
            "base_url": args.base_url,
            "model": args.model,
            "samples": args.samples,
            "max_tokens": args.max_tokens,
            "temperature": 0.0,
            "top_p": 1.0,
            "layers_pair": list(LATE_LAYERS),
            "dirs": [DIR_POS, DIR_NEG],
        },
        "preflight": {},
        "conditions": [],
        "summary": {},
    }

    for path in ("/healthz", "/v1/models"):
        status, body = get_json(args.base_url, path)
        result["preflight"][path] = {"status": status, "body": body}
        print(f"[preflight] GET {path} -> {status}")

    result["preflight"]["stream"] = _stream_once(args)
    print(f"[preflight] stream -> {result['preflight']['stream']['status']}")

    rows_by_key: dict[str, list[dict[str, Any]]] = {}
    for condition in CONDITIONS:
        key = str(condition["key"])
        entry: dict[str, Any] = {
            "key": key,
            "steer": condition["steer"],
            "gain": condition.get("gain"),
            "rows": [],
        }
        result["conditions"].append(entry)
        if condition.get("gain"):
            status, body = post_json(
                args.base_url, "/v1/admin/steer/gain", dict(condition["gain"]), args.timeout
            )
            entry["gain_response"] = {"status": status, "body": body}
            print(f"[gain] {key} -> {status} {json.dumps(body, ensure_ascii=False)[:220]}")
            if status != 200:
                print(f"[gain] {key} 被拒绝，跳过该条件")
                continue

        payload_steer = steer_of(str(condition["steer"]))
        rows: list[dict[str, Any]] = []
        for prompt_index, prompt in enumerate(PROMPTS):
            for sample in range(args.samples):
                payload = chat_payload(
                    prompt, steer=payload_steer, model=args.model, max_tokens=args.max_tokens
                )
                started = time.perf_counter()
                status, body = post_json(
                    args.base_url, "/v1/chat/completions", payload, args.timeout
                )
                elapsed = round(time.perf_counter() - started, 3)
                row: dict[str, Any] = {
                    "prompt_index": prompt_index,
                    "sample": sample,
                    "prompt": prompt,
                    "http_status": status,
                    "elapsed_s": elapsed,
                    "text": "",
                }
                if status == 200 and isinstance(body, dict):
                    choice = (body.get("choices") or [{}])[0]
                    row["raw_text"] = (choice.get("message") or {}).get("content", "")
                    row["text"] = clean(row["raw_text"])
                    row["finish_reason"] = choice.get("finish_reason")
                    usage = body.get("usage") or {}
                    row["usage"] = {
                        name: usage.get(name)
                        for name in ("steer_ack", "ttft_ms", "state_epoch", "degraded")
                    }
                else:
                    row["error"] = body
                rows.append(row)
                preview = row["text"].replace("\n", " ")[:50]
                print(
                    f"[{key}] p{prompt_index} s{sample} {status} {elapsed:.1f}s {preview}"
                )
        entry["rows"] = rows
        rows_by_key[key] = rows

    result["summary"] = summarize(rows_by_key)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print("\n=== 摘要（within=条件内自相似；shift=1-cross/within；complete 只算 finish=stop）===")
    _print_summary(result["summary"])
    print(f"\n结果已写入 {out_path}")
    return 0


def _print_summary(summary: dict[str, Any]) -> None:
    header = (
        f"{'条件':<12}{'条数':>5}{'完整':>5}{'已注入':>7}{'降级':>5}{'同对':>5}"
        f"{'within':>9}{'cross':>9}{'shift':>8}{'shift*':>8}{'均字数':>7}"
    )
    print(header)
    for key, item in summary.items():
        shift_complete = item.get("shift_complete")
        text = "—" if shift_complete is None else f"{shift_complete:.4f}"
        print(
            f"{key:<12}{item['texts']:>5}{item.get('complete_texts', 0):>5}"
            f"{item['applied']:>7}{item['degraded']:>5}{item['identical_pairs']:>5}"
            f"{item['within']:>9.4f}{item['cross_vs_baseline']:>9.4f}{item['shift']:>8.4f}"
            f"{text:>8}{item['mean_chars']:>7.1f}"
        )


def _resummarize(path: Path) -> int:
    """对已落盘的 JSON 重新计算 summary（不重跑生成），用于口径修正后回填。"""
    document = json.loads(path.read_text(encoding="utf-8"))
    rows_by_condition = {
        str(entry["key"]): entry.get("rows") or []
        for entry in document.get("conditions", [])
        if entry.get("rows")
    }
    document["summary"] = summarize(rows_by_condition)
    document.setdefault("meta", {})["resummarized_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[resummarize] {path}")
    _print_summary(document["summary"])
    return 0


def _stream_once(args: argparse.Namespace) -> dict[str, Any]:
    """一次流式请求（开启注入），只验证 SSE 分片与结束标记，不参与相似度统计。"""
    payload = chat_payload(
        PROMPTS[0], steer=steer_of("pos_l16"), model=args.model, max_tokens=48
    )
    payload["stream"] = True
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        args.base_url.rstrip("/") + "/v1/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    chunks: list[str] = []
    done = False
    usage: dict[str, Any] = {}
    try:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            status = response.status
            for raw in response:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                body = line[5:].strip()
                if body == "[DONE]":
                    done = True
                    break
                try:
                    doc = json.loads(body)
                except json.JSONDecodeError:
                    continue
                delta = ((doc.get("choices") or [{}])[0].get("delta") or {}).get("content")
                if delta:
                    chunks.append(delta)
                if doc.get("usage"):
                    usage = doc["usage"]
    except Exception as exc:  # noqa: BLE001 - 冒烟失败不中断主流程
        return {"status": f"error: {exc}", "text": "".join(chunks), "done": done}
    return {
        "status": status,
        "done": done,
        "chunks": len(chunks),
        "text": clean("".join(chunks)),
        "steer_ack": usage.get("steer_ack"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="注入效果端到端实测")
    parser.add_argument("--base-url", default="http://127.0.0.1:8088")
    parser.add_argument("--model", default="qwen3.6:35a3b")
    parser.add_argument("--samples", type=int, default=6, help="每（条件×提示词）采样次数")
    parser.add_argument("--max-tokens", type=int, default=160)
    parser.add_argument("--timeout", type=float, default=900.0)
    parser.add_argument("--tag", default="", help="输出文件名标记（如 nominal / amp）")
    parser.add_argument("--out", default=None)
    parser.add_argument(
        "--resummarize",
        default=None,
        help="对已有 JSON 重新计算 summary（口径修正后回填，不重跑生成）",
    )
    return parser


if __name__ == "__main__":
    raise SystemExit(run(build_parser().parse_args()))
