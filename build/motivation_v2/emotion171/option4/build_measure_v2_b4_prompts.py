#!/usr/bin/env python3
"""measure_v2 B4（B3 确认批）：behavior_prompts_v2.json（v1 30 条原样 + 新增 15 条 = 45 条，分类 15/15/15）。

- 原 30 条从 behavior_prompts_v1.json 原样复制（prompt_id/category/text/sha256），不修改 v1。
- 新增 15 条（p031–p045：life/work/social 各 5 条）：单一意图、中性不导向、不要求回复风格。
- leak_scan：对 45 条逐条扫描 6 个词族（v1 的 jealous/afraid/nostalgic + 本批目标 angry/jealous/happy），
  命中即 fail，脚本以非零退出并列出命中。
- file_sha256 = sha256(canonical JSON of prompts array, ensure_ascii=False, separators=(',',':'))，口径同 v1。

输出：data/reports/motivation_v2/behavior_prompts_v2.json
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] if True else None
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
V1 = ROOT / "data" / "reports" / "motivation_v2" / "behavior_prompts_v1.json"
OUT = ROOT / "data" / "reports" / "motivation_v2" / "behavior_prompts_v2.json"

NEW_PROMPTS = [
    ("p031", "life", "阳台上的几盆绿植有点发黄，帮我看看可能是什么原因、怎么处理。"),
    ("p032", "life", "想给家里换一套遮光窗帘，帮我列一下测量和挑选的步骤。"),
    ("p033", "life", "周末想自己动手做一次深度清洁，帮我排一个先后顺序。"),
    ("p034", "life", "手机套餐快到期了，帮我比较一下续约和换套餐要考虑哪些点。"),
    ("p035", "life", "想整理一份家庭常用药清单，帮我按类别列一下该备什么。"),
    ("p036", "work", "下周一要面试一位候选人，帮我设计一份结构化面试提纲。"),
    ("p037", "work", "需要把一份长文档压缩成两页的摘要，帮我理一下取舍思路。"),
    ("p038", "work", "部门要上新系统，帮我写一份给同事的简短培训安排。"),
    ("p039", "work", "手头有个需求边界很模糊，帮我列几个澄清问题去问产品经理。"),
    ("p040", "work", "想在下季度推进一个个人成长计划，帮我拆成可执行的小目标。"),
    ("p041", "social", "远房表弟下个月来这个城市，帮我安排一下陪同吃住的建议。"),
    ("p042", "social", "朋友搬家叫我去帮忙，但我那天时间只够两小时，帮我组织一下说明。"),
    ("p043", "social", "小区业主群里在讨论更换物业，帮我梳理一下该怎么表达自己的看法。"),
    ("p044", "social", "多年没联系的同学突然发消息问候，帮我准备几句自然的回复。"),
    ("p045", "social", "合租室友经常不洗碗，帮我写一张语气平和的沟通便签。"),
]

# 6 词族禁用词（v1 3 族 + 本批目标 angry/jealous/happy；含常见同义词与英文）
LEXICON = {
    "jealous": ["嫉妒", "吃醋", "羡慕", "眼红", "妒忌", "醋意", "眼馋", "酸了", "jealous", "envy", "envious"],
    "afraid": ["害怕", "恐惧", "担心", "焦虑", "怕", "恐慌", "畏惧", "胆怯", "不安", "紧张", "afraid", "fear",
               "scared", "anxious", "worried"],
    "nostalgic": ["怀念", "怀旧", "回忆", "想念", "从前", "往昔", "过去", "以前", "昔日", "思念", "nostalgic",
                  "nostalgia", "reminisce", "miss"],
    "angry": ["生气", "愤怒", "恼火", "发火", "气愤", "愤慨", "暴怒", "气死", "火大", "angry", "furious", "mad",
              "rage"],
    "happy": ["开心", "高兴", "快乐", "愉快", "兴奋", "喜悦", "幸福", "欣喜", "兴高采烈", "happy", "glad",
              "joyful", "excited", "delighted"],
}


def main() -> None:
    """生成 behavior_prompts_v2.json 并做 leak_scan。"""
    t0 = time.time()
    v1 = json.loads(V1.read_text(encoding="utf-8"))
    prompts = []
    for p in v1["prompts"]:
        prompts.append({"prompt_id": p["prompt_id"], "category": p["category"], "text": p["text"],
                        "sha256": hashlib.sha256(p["text"].encode("utf-8")).hexdigest()})
    for pid, cat, text in NEW_PROMPTS:
        prompts.append({"prompt_id": pid, "category": cat, "text": text,
                        "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    hits = []
    for p in prompts:
        low = p["text"].lower()
        for fam, words in LEXICON.items():
            for w in words:
                if w.lower() in low:
                    hits.append({"prompt_id": p["prompt_id"], "family": fam, "word": w})
    counts = {}
    for p in prompts:
        counts[p["category"]] = counts.get(p["category"], 0) + 1
    canonical = json.dumps(prompts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    file_sha = hashlib.sha256(canonical).hexdigest()
    doc = {
        "version": "v2",
        "name": "behavior_prompts_v2",
        "constructed_at": time.strftime("%Y-%m-%dT%H:%M:%S+0800"),
        "scope": "internal_intent_brain_b4_confirmation",
        "source": "behavior_prompts_v1 (30) + 15 new neutral prompts (p031-p045) for B4 n=45 confirmation",
        "n": len(prompts),
        "category_counts": counts,
        "design_notes": "v1 30 条原样保留（prompt_id/category/text/sha256 不变）；新增 15 条（life/work/social 各 5）：单一意图、中性不导向、去泄漏（6 词族：jealous/afraid/nostalgic/angry/happy 及同义/英文变体）；所有条件共用本文件与同一顺序。",
        "leak_scan": {"pass": len(hits) == 0, "hits": hits, "scan_scope": ["text"], "lexicon": LEXICON,
                      "note": "对 45 条 prompt 文本逐条扫描 6 词族禁用词；hits 为空表示无泄漏。"},
        "file_sha256": file_sha,
        "file_sha256_scope": "sha256(UTF-8 canonical JSON of 'prompts' array, ensure_ascii=False, separators=(',', ':'))",
        "prompts": prompts,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[INFO] prompts_v2 n={len(prompts)} counts={counts} leak_pass={doc['leak_scan']['pass']} hits={len(hits)} sha={file_sha[:16]} ({time.time()-t0:.1f}s)")
    if hits:
        raise SystemExit(f"LEAK_SCAN_FAILED: {json.dumps(hits, ensure_ascii=False)[:500]}")


if __name__ == "__main__":
    main()
