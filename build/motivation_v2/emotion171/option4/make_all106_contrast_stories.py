#!/usr/bin/env python3
"""为全量 106 词生成对比源文本目录（3 个失败词复用已手工撰写的 12 对；其余 103 词用模板 8 对）。

目标：若方案 4 在 3 词上有效，可把强对比源文本方法扩到全部 106 词做全规模重提取与阶段 B。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
HAND = HERE / "stories_contrast"
OUT = HERE / "stories_contrast_all"
OUT.mkdir(parents=True, exist_ok=True)

TOPICS = ("午后的办公室", "周末的家庭聚餐", "深夜的出租屋", "热闹的同学群", "雨天的便利店", "长途高铁上", "朋友分享好消息时", "独自整理旧物时")
TARGET_TPL = (
    "{topic}，一种强烈的「{label}」情绪突然攫住了主人公。那种感觉来得又急又重，心口发紧，呼吸也乱了节奏，"
    "脑海里反复回放着刚才的画面，连指尖都微微发颤，久久无法平静下来。"
)
CONTROL_TPL = (
    "{topic}，主人公照常处理着眼前的事情。手头的步骤并不复杂，做完一项就在清单上划掉一项，"
    "时间不快不慢地往前走，周围的一切都按原来的节奏继续着，很快便收拾妥当。"
)


def main() -> None:
    """生成全量 stories_contrast_all。"""
    cat = json.loads((GEN / "catalog.json").read_text(encoding="utf-8"))
    n_hand = 0; n_tpl = 0; total = 0
    for d in sorted(cat["directions"], key=lambda x: int(x["dir_slot"])):
        word = d["dir_id"]
        label = d.get("label_zh", word)
        src = HAND / f"{word}.jsonl"
        dst = OUT / f"{word}.jsonl"
        if src.is_file():
            shutil.copyfile(src, dst); n_hand += 1
            total += sum(1 for _ in dst.open(encoding="utf-8"))
            continue
        rows = []
        for ti, topic in enumerate(TOPICS):
            for variant, text in (("A", TARGET_TPL.format(topic=topic, label=label)),
                                  ("B", CONTROL_TPL.format(topic=topic, label=label))):
                rows.append({
                    "story_id": f"{word}_p{ti:02d}_{variant}",
                    "word": word, "label_zh": label, "category": d.get("category", ""),
                    "topic_index": ti, "topic": topic,
                    "story_index": 0 if variant == "A" else 1,
                    "variant": "target_emotion" if variant == "A" else "neutral_control",
                    "prompt_version": "option4_generic_contrast_v1", "text": text,
                })
        dst.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        n_tpl += 1; total += len(rows)
    print(f"words={n_hand+n_tpl} hand={n_hand} template={n_tpl} rows_total={total} -> {OUT}")


if __name__ == "__main__":
    main()
