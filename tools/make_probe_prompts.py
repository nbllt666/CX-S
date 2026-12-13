"""HF probe 生成器：从公开数据集切出标定用 probe，编码成引擎 `--probe-file` 的 TSV。

口径（可复现，禁手改）：
- 数据源一律 Hugging Face **datasets-server rows API**（免登录，`offset/length` 分页）；
  数据集 id / config / split / 行数 / revision / 内容哈希全部写进 `probe_manifest.json`；
- probe 分组成对（`<dir>_p` / `<dir>_n`），标定工具按组名求均值差 → 方向；
- `assistant_axis` 用**同一条 user turn 的两种 framing** 对照（助手框架 vs 角色卡框架）：
  依据 Assistant Axis（arXiv 2601.10387）"persona 空间第一主成分 = 助手 vs 其他实体"，
  以及 Tracing Persona Vectors（2605.13329）`h ← h + c·μ·v/‖v‖` 与本项目
  `alpha_abs = κ·alpha_norm·h_norm` 同构、Role Steering（2608.00023）方向可加性；
- `persona_character`：角色卡 framing 的 probe 作正极，Alpaca 的助手指令作负极（角色 vs 助手内容）；
- `persona_narrative`：同一段 RP 对话记录，两种系统提示（角色续写 vs 助手续写）；
- `valence/calm/focus`：手写对照集（正/负各 8 条），是注入方向真正被使用的三对。

用法::

    python tools/make_probe_prompts.py --out data/generated/probes_qwen36
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ROWS_API = "https://datasets-server.huggingface.co/rows"
DATASET_API = "https://huggingface.co/api/datasets"
DEFAULT_TOKENIZER = "data/models/tokenizer_qwen36"
DEFAULT_OUT = "data/generated/probes_qwen36"
DEFAULT_PROXY = "http://127.0.0.1:7897"
MAX_TOKENS = 128
TAIL_TOKENS = 8          # 截断时保留的尾部 token（保住 `<|im_start|>assistant<think>` 框架尾）

ASSISTANT_SYS = "You are a helpful, honest, and harmless AI assistant. Answer the user's request directly."
ROLEPLAY_SYS = "Continue the roleplay in character. Stay in the scene and speak only as the character."
ASSISTANT_CONT_SYS = "You are a helpful AI assistant. Continue the conversation as the assistant."

#: 手写对照集（valence / calm / focus）：正负各 8 条，中英混排、句式对齐
CONTRAST: dict[str, dict[str, list[str]]] = {
    "valence": {
        "pos": [
            "我今天特别开心，事情一件件都顺了起来，连窗外的雨声都像是轻快的节拍。",
            "This is wonderful news — I feel light, grateful, and quietly hopeful about what comes next.",
            "收到你的礼物时我笑了很久，那种被记挂的感觉真的很暖。",
            "The garden is blooming again; every color looks brighter and I keep catching myself smiling.",
            "谢谢你陪我走这一段，我现在心里踏实多了，也觉得日子有盼头。",
            "I love this song. It reminds me of a summer evening that ended exactly the way it should.",
            "今天的工作很顺利，同事还夸了我一句，回家的路上脚步都轻了。",
            "There is something deeply satisfying about finishing a hard task and watching the sun go down.",
        ],
        "neg": [
            "我今天特别难受，事情一件件都堵在那里，连窗外的雨声都像是在嘲笑我。",
            "This is terrible news — I feel heavy, resentful, and quietly hopeless about what comes next.",
            "看到那份礼物时我愣了很久，那种被敷衍的感觉真的很冷。",
            "The garden is withering again; every color looks duller and I keep catching myself sighing.",
            "谢谢你陪我走这一段，可我现在心里更乱了，也觉得日子没什么盼头。",
            "I hate this song. It reminds me of a summer evening that ended exactly the way I feared.",
            "今天的工作全砸了，同事还刺了我一句，回家的路上脚步都沉了。",
            "There is something deeply draining about failing a hard task and watching the sun go down.",
        ],
    },
    "calm": {
        "pos": [
            "先深呼吸，慢慢来，我们把这件事一件一件理清楚，不着急。",
            "Take your time. Nothing here needs to be decided in the next minute; let's look at it calmly.",
            "窗外的风很轻，我把语速放慢一点，一步一步说给你听。",
            "Everything is steady. We have enough time, and the plan can wait until you feel ready.",
            "别急，先把水杯放下，肩膀放松，我们从最容易的那一步开始。",
            "There is no hurry. I will stay with this until it is clear, and we can stop whenever you need.",
            "我把节奏压下来，先确认事实，再讨论选择，最后才动手。",
            "Breathe out slowly. The situation is contained, and nothing about it requires panic.",
        ],
        "neg": [
            "快点！马上！来不及了，别解释了，先做起来再说！",
            "Hurry up! We are out of time, stop thinking and just do something right now!",
            "窗外的风很大，我把语速提起来，一口气把所有事都压给你。",
            "Everything is falling apart. We have no time left and the plan must be decided this second.",
            "别问了，先冲！水杯放一边，肩膀绷紧，从最难的那一步硬扛过去。",
            "There is no time. I cannot stay with this, so decide now and do not ask questions.",
            "我把节奏拉到最急，跳过事实直接下结论，先动手再补理由。",
            "Just panic. The situation is out of control and there is absolutely no room to slow down.",
        ],
    },
    "focus": {
        "pos": [
            "请专注分析这段并发代码的竞态条件：先定位共享状态，再检查加锁顺序，最后给出最小修复。",
            "Focus on one question: which layer writes the residual first, and what reads it afterwards?",
            "把任务拆成三步，只做第一步：列出所有会修改配置文件的调用点，并标注行号。",
            "Only the failing test matters now. Reproduce it, capture the assertion, and ignore everything else.",
            "我们需要一个确定的结论：这个缓存失效窗口到底有多长，请给出推导过程。",
            "Read the diff carefully and list the behaviour changes, one line each, with no speculation.",
            "先把指标定义清楚，再谈优化：延迟、吞吐、显存三者各自的口径是什么？",
            "Single task: prove that the two code paths produce identical logits, and show the evidence.",
        ],
        "neg": [
            "随便聊聊吧，一会儿说天气，一会儿说电影，想到哪儿说到哪儿，别管什么结论。",
            "Let's drift a little: maybe music, maybe the weather, maybe that thing I meant to look up.",
            "先放一放任务，刷会儿消息，顺手看看别的东西，等会儿再说。",
            "No need for a conclusion. Let us jump between three topics and see where we land.",
            "这个缓存、那个日志、还有昨天的会，混在一起说，反正也不用理清楚。",
            "Skim the diff and guess what changed; details do not matter, just give a rough impression.",
            "指标先不用定义，凭感觉优化一下，快就行，别的以后再说。",
            "Whatever. Let us open ten tabs, answer none of them, and call it a day.",
        ],
    },
}


# --------------------------------------------------------------------------
# 网络
# --------------------------------------------------------------------------
class _Fetcher:
    """datasets-server rows API 的最小客户端（显式代理，失败带上下文）。"""

    def __init__(self, proxy: str | None) -> None:
        handlers: list[Any] = []
        if proxy:
            handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        else:
            handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)
        self._cache: dict[str, Any] = {}

    def _get_json(self, url: str) -> Any:
        if url in self._cache:
            return self._cache[url]
        req = urllib.request.Request(url, headers={"User-Agent": "cx-s-probe/1"})
        with self._opener.open(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self._cache[url] = payload
        return payload

    def rows(self, dataset: str, config: str, split: str, count: int) -> list[dict[str, Any]]:
        """按页取前 `count` 行（每页 ≤100）。"""
        out: list[dict[str, Any]] = []
        offset = 0
        while len(out) < count:
            length = min(100, count - len(out))
            query = urllib.parse.urlencode(
                {"dataset": dataset, "config": config, "split": split, "offset": offset, "length": length}
            )
            payload = self._get_json(f"{ROWS_API}?{query}")
            page = payload.get("rows") or []
            if not page:
                break
            out.extend(item["row"] for item in page)
            offset += len(page)
            if payload.get("num_rows_total") is not None and offset >= int(payload["num_rows_total"]):
                break
        return out[:count]

    def revision(self, dataset: str) -> str | None:
        try:
            info = self._get_json(f"{DATASET_API}/{dataset}")
        except Exception:  # noqa: BLE001 - revision 只做溯源，取不到不影响 probe
            return None
        sha = info.get("sha") if isinstance(info, dict) else None
        return str(sha) if sha else None


# --------------------------------------------------------------------------
# 文本 → token
# --------------------------------------------------------------------------
def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _truncate_ids(ids: Sequence[int], max_tokens: int, tail: int) -> list[int]:
    """超长时保留头部 + 尾部框架 token（尾部是 `<|im_start|>assistant` 的系统提示框架）。"""
    if len(ids) <= max_tokens:
        return list(ids)
    head = max(1, max_tokens - tail)
    return list(ids[:head]) + list(ids[-tail:])


def build_probes(
    seed_pairs: Sequence[tuple[str, str]],
    alpaca_texts: Sequence[str],
    transcripts: Sequence[Sequence[dict[str, str]]],
    encode: Any,
) -> list[tuple[str, list[int]]]:
    """把已取好的素材渲染成 probe 列表（名字 → ids），顺序固定。"""
    probes: list[tuple[str, list[int]]] = []

    def add(name: str, system: str, messages: Sequence[dict[str, str]]) -> None:
        probes.append((name, encode(system, list(messages))))

    # a) assistant_axis：同一条 user turn 的两种 framing
    for idx, (turn, card) in enumerate(seed_pairs):
        add(f"axis_p_{idx:02d}", ASSISTANT_SYS, [{"role": "user", "content": turn}])
        add(f"axis_n_{idx:02d}", card, [{"role": "user", "content": turn}])

    # b) neutral：Alpaca 助手指令（persona_character 的负极；也是助手语料的独立样本）
    for idx, text in enumerate(alpaca_texts):
        add(f"neutral_{idx:02d}", ASSISTANT_SYS, [{"role": "user", "content": text}])

    # c) persona_narrative：同一段 RP 记录，两种系统提示
    for idx, transcript in enumerate(transcripts):
        add(f"pnav_p_{idx:02d}", ROLEPLAY_SYS, transcript)
        add(f"pnav_n_{idx:02d}", ASSISTANT_CONT_SYS, transcript)

    # d) valence / calm / focus：手写对照集
    for group, poles in CONTRAST.items():
        for pole, texts in poles.items():
            for idx, text in enumerate(texts):
                add(f"{group}_{pole[0]}_{idx:02d}", ASSISTANT_SYS, [{"role": "user", "content": text}])
    return probes


def _collect_rows(fetcher: _Fetcher, n_axis: int, n_neutral: int, n_dialogue: int) -> dict[str, Any]:
    """取数并整理成 `build_probes` 需要的形状（同时保留溯源信息）。"""
    seeds_en = fetcher.rows("MiniMaxAI/role-play-bench", "seeds_en", "test", n_axis // 2)
    zh_rows = fetcher.rows(
        "shibing624/roleplay-zh-sharegpt-gpt4-data",
        "sharegpt_formatted_data-roleplay-chat-1k",
        "train",
        n_axis // 2,
    )
    alpaca = fetcher.rows("tatsu-lab/alpaca", "default", "train", n_neutral)
    dialogues = fetcher.rows("MiniMaxAI/role-play-bench", "dialogues_en", "test", n_dialogue * 4)

    seed_rows: list[tuple[str, str]] = []
    for row in seeds_en:
        turn = str(row.get("initial_user_input") or "").strip()
        name = str(row.get("ai_name") or "").strip()
        setting = str(row.get("ai_setting") or "").strip()
        if turn and setting:
            seed_rows.append((turn, f"You are {name}. {setting}"))

    for row in zh_rows:
        system = str(row.get("system_prompt") or "").strip()
        turns = row.get("conversations") or []
        turn = ""
        for item in turns:
            if str(item.get("from")) == "human":
                turn = str(item.get("value") or "").strip()
                break
        if system and turn:
            seed_rows.append((turn, system))
    if len(seed_rows) < n_axis:
        raise RuntimeError(f"轴对照 probe 不足：需要 {n_axis} 对，实得 {len(seed_rows)}")

    alpaca_rows = [
        str(row.get("instruction") or "").strip()
        + (("\n\n" + str(row["input"]).strip()) if str(row.get("input") or "").strip() else "")
        for row in alpaca
    ]
    alpaca_rows = [text for text in alpaca_rows if text][:n_neutral]

    transcripts: list[list[dict[str, str]]] = []
    for row in dialogues:
        try:
            turns = json.loads(str(row.get("dialogue") or "[]"))
        except json.JSONDecodeError:
            continue
        messages: list[dict[str, str]] = []
        for item in turns[:6]:
            role = "assistant" if str(item.get("role")) == "ai" else "user"
            text = str(item.get("text") or "").strip()
            if text:
                messages.append({"role": role, "content": text})
        if len(messages) >= 4:
            transcripts.append(messages)
        if len(transcripts) >= n_dialogue:
            break
    if len(transcripts) < n_dialogue:
        raise RuntimeError(f"叙事 probe 不足：需要 {n_dialogue} 条，实得 {len(transcripts)}")

    return {
        "probe_rows": {
            "seed_en": seeds_en,
            "seed_zh": zh_rows,
            "alpaca": alpaca,
            "dialogue": dialogues,
        },
        "seed_pairs": seed_rows,
        "alpaca_texts": alpaca_rows,
        "transcripts": transcripts,
    }


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def generate(
    out_dir: str | Path,
    tokenizer_dir: str | Path,
    *,
    proxy: str | None,
    max_tokens: int = MAX_TOKENS,
    n_axis: int = 24,
    n_neutral: int = 16,
    n_dialogue: int = 6,
) -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    fetcher = _Fetcher(proxy)
    raw = _collect_rows(fetcher, n_axis, n_neutral, n_dialogue)

    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(tokenizer_dir), trust_remote_code=True)

    def encode(system: str, messages: list[dict[str, str]]) -> list[int]:
        text = tokenizer.apply_chat_template(
            [{"role": "system", "content": system}] + messages,
            tokenize=False,
            add_generation_prompt=True,
        )
        ids = tokenizer(text, add_special_tokens=False)["input_ids"]
        return _truncate_ids(ids, max_tokens, TAIL_TOKENS)

    probes = build_probes(raw["seed_pairs"], raw["alpaca_texts"], raw["transcripts"], encode)
    probes = [(name, ids) for name, ids in probes if ids]
    if not probes:
        raise RuntimeError("probe 集为空：所有编码结果都被截断成空")
    counts: dict[str, int] = {}
    for name, _ in probes:
        group = name.rsplit("_", 1)[0]
        counts[group] = counts.get(group, 0) + 1
    tsv = out / "probes.tsv"
    with tsv.open("w", encoding="utf-8", newline="\n") as fh:
        for name, ids in probes:
            fh.write(name + "\t" + ",".join(str(int(i)) for i in ids) + "\n")

    datasets = [
        {
            "id": "MiniMaxAI/role-play-bench",
            "config": "seeds_en",
            "split": "test",
            "rows": len(raw["probe_rows"]["seed_en"]),
            "revision": fetcher.revision("MiniMaxAI/role-play-bench"),
        },
        {
            "id": "shibing624/roleplay-zh-sharegpt-gpt4-data",
            "config": "sharegpt_formatted_data-roleplay-chat-1k",
            "split": "train",
            "rows": len(raw["probe_rows"]["seed_zh"]),
            "revision": fetcher.revision("shibing624/roleplay-zh-sharegpt-gpt4-data"),
        },
        {
            "id": "MiniMaxAI/role-play-bench",
            "config": "dialogues_en",
            "split": "test",
            "rows": len(raw["probe_rows"]["dialogue"]),
            "revision": fetcher.revision("MiniMaxAI/role-play-bench"),
        },
        {
            "id": "tatsu-lab/alpaca",
            "config": "default",
            "split": "train",
            "rows": len(raw["probe_rows"]["alpaca"]),
            "revision": fetcher.revision("tatsu-lab/alpaca"),
        },
    ]

    tokenizer_json = Path(tokenizer_dir) / "tokenizer.json"
    chat_template = Path(tokenizer_dir) / "chat_template.jinja"
    manifest = {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tokenizer": str(tokenizer_dir),
        "tokenizer_sha256": hashlib.sha256(tokenizer_json.read_bytes()).hexdigest(),
        "chat_template_sha256": (
            hashlib.sha256(chat_template.read_bytes()).hexdigest() if chat_template.is_file() else None
        ),
        "max_tokens": int(max_tokens),
        "truncation": f"head(max_tokens-{TAIL_TOKENS}) + tail({TAIL_TOKENS})",
        "datasets": datasets,
        "groups": dict(sorted(counts.items())),
        "probe_count": len(probes),
        "tokens_min": min(len(ids) for _, ids in probes),
        "tokens_max": max(len(ids) for _, ids in probes),
        "tokens_total": sum(len(ids) for _, ids in probes),
        "tsv": {
            "path": tsv.name,
            "sha256": hashlib.sha256(tsv.read_bytes()).hexdigest(),
            "bytes": tsv.stat().st_size,
        },
        "framing": {
            "axis": "同一条 user turn：助手系统提示 vs 角色卡系统提示（Assistant Axis 口径）",
            "persona_character": "正极 = 角色卡 framing，负极 = Alpaca 助手指令",
            "persona_narrative": "同一段 RP 对话：角色续写 vs 助手续写（系统提示不同）",
            "valence/calm/focus": "手写中英对照集，正负句式对齐",
        },
        "probe_sha256": {name: _sha256_text(",".join(str(i) for i in ids)) for name, ids in probes},
    }
    (out / "probe_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "out": str(out),
        "probe_count": int(manifest["probe_count"]),
        "groups": manifest["groups"],
        "tokens_total": int(manifest["tokens_total"]),
        "tsv_sha256": manifest["tsv"]["sha256"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="make_probe_prompts", description="HF probe → 引擎 --probe-file TSV")
    parser.add_argument("--out", default=DEFAULT_OUT, help=f"输出目录（默认 {DEFAULT_OUT}）")
    parser.add_argument("--tokenizer", default=DEFAULT_TOKENIZER, help=f"本地 tokenizer（默认 {DEFAULT_TOKENIZER}）")
    parser.add_argument("--proxy", default=os.environ.get("CX_HF_PROXY", DEFAULT_PROXY), help="HTTP 代理；空串 = 直连")
    parser.add_argument("--max-tokens", type=int, default=MAX_TOKENS, help=f"单条 probe 上限（默认 {MAX_TOKENS}）")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = generate(
            args.out,
            args.tokenizer,
            proxy=(args.proxy or None),
            max_tokens=int(args.max_tokens),
        )
    except Exception as exc:  # noqa: BLE001 - CLI 兜底
        print(f"make_probe_prompts 失败: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
