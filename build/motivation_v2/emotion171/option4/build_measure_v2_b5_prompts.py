#!/usr/bin/env python3
"""measure_v2 B5（happy 线索确认 + 短回答测量设计 v3）：behavior_prompts_v3.json。

- n=90 条**全新** prompt（life/work/social 各 30），与 v1/v2 不重复；中性、单一意图、不要求风格。
- 短回答格式（测量设计修复）：每条 text = base_text + SUFFIX（统一追加，发送给模型与判官一致）：
  "\\n请简短回答：先给结论，不超过 80 字，最多 3 条要点，不要展开细节。"
  —— 目的：消除 100% 截断（自然回答 700–>1024 token）与 action 9.40 天花板。
- leak_scan：5 词族（jealous/afraid/nostalgic/angry/happy 及同义/英文），对 base_text 与完整 text 均扫描，命中即非零退出。
- 记录 base_text 与 format_suffix 字段；prompts 数组 canonical sha 同 v1/v2 口径。

输出：data/reports/motivation_v2/behavior_prompts_v3.json
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
V1 = ROOT / "data" / "reports" / "motivation_v2" / "behavior_prompts_v1.json"
V2 = ROOT / "data" / "reports" / "motivation_v2" / "behavior_prompts_v2.json"
OUT = ROOT / "data" / "reports" / "motivation_v2" / "behavior_prompts_v3.json"
SUFFIX = "\n请简短回答：先给结论，不超过 80 字，最多 3 条要点，不要展开细节。"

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

LIFE = [
    "阳台地漏有点返味，帮我排查可能的原因和处理步骤。",
    "冬天暖气片一半热一半凉，帮我理一下排气和检修顺序。",
    "想给厨房水槽换个抽拉龙头，帮我列一下选购和安装要点。",
    "旧行李箱拉杆有点卡，帮我判断是修还是换。",
    "想把书桌台灯换成护眼款，帮我梳理挑选参数。",
    "电饭煲内胆涂层花了，帮我看看该不该换新。",
    "想给衣柜做一次换季收纳，帮我排个流程。",
    "卫生间镜子总是起雾，帮我列几个解决办法。",
    "想学做一道简单的一人食晚饭，帮我选一道并给步骤。",
    "被套总在被子里团成一团，帮我找几个固定小技巧。",
    "家里路由器想换个摆放位置，帮我分析信号覆盖。",
    "想给阳台加一层简易置物架，帮我做预算和尺寸规划。",
    "冰箱冷藏室结冰有点厚，帮我写个清理顺序。",
    "电动牙刷充电变慢，帮我判断电池问题还是充电器问题。",
    "想买一台空气净化器，帮我按房间大小梳理指标。",
    "想给老照片做个电子备份，帮我安排扫描和命名规则。",
    "家里门锁是机械的，想换智能锁，帮我列要确认的门体参数。",
    "想制定一份每周家务轮值表，帮我按天分配。",
    "洗衣机脱水时震动很大，帮我排查可能原因。",
    "想整理一下手机里的待办事项，帮我设计一个简短的分类法。",
    "想给窗台做点绿植布置，帮我选三种好养的并说明位置。",
    "家里水压时大时小，帮我列出检查步骤。",
    "想把客厅的杂物柜清空重排，帮我定一个取舍标准。",
    "想给家人做一张生日贺卡，帮我写几句简短的话。",
    "想对比两款电动滑板车的通勤适用性，帮我列比较维度。",
    "窗帘轨道拉起来很涩，帮我看看怎么润滑和保养。",
    "想给家里设置一份应急物资清单，帮我按优先级列出来。",
    "夏天蚊虫多，帮我整理一套物理防蚊方案。",
    "想给厨房换一块防滑地垫，帮我挑材质和尺寸。",
    "想在客厅加一个阅读角，帮我做布置清单和预算。",
]
WORK = [
    "需要给新项目拉一份里程碑表，帮我按阶段拆出来。",
    "手上有两份日报模板，帮我设计一个更省时间的合并版。",
    "要在周会上讲五分钟复盘，帮我搭一个结论先行的框架。",
    "客户临时加了一个需求，帮我写一段确认范围和排期的回复。",
    "需要整理一份常见问题名单给客服，帮我列分类和示例。",
    "想把零散的资料整理成知识库目录，帮我定分类层级。",
    "要写一份岗位职责说明，帮我列结构并补上要点。",
    "想给团队做一个需求评审清单，帮我按是否可验收来设计。",
    "需要把一堆表格数据汇总成月报，帮我规划步骤和核验点。",
    "同事交接给我的文档很乱，帮我定一套整理和校对顺序。",
    "要在部门分享一次踩坑经验，帮我拟标题和三条要点。",
    "需要评审一份外包报价，帮我列出要核对的价格与交付条款。",
    "想建立一个需求变更记录模板，帮我设计字段。",
    "要给上级写一份简短的项目风险提示，帮我组织语言。",
    "手头任务经常被打断，帮我设计一套五分钟能恢复进度的笔记法。",
    "需要组织一次小型头脑风暴，帮我定流程和规则。",
    "想给新人写一份第一周任务清单，帮我按天安排。",
    "要给团队引入一个新工具，帮我写评估表和试用计划。",
    "需要准备一次转正述职，帮我梳理结构。",
    "想优化每周例会的议程，帮我设时间盒。",
    "要整理一份年度培训计划，帮我按季度拆分主题。",
    "客服转来的反馈很零散，帮我设计一个归类表。",
    "需要给上级领导汇报预算使用情况，帮我列关键数字和说明。",
    "想把工作邮箱做一次彻底整理，帮我定文件夹和归档规则。",
    "要写一份活动总结复盘，帮我列数据、问题、改进三块内容。",
    "想制定一份可执行的周计划，帮我平衡重要和紧急。",
    "需要给设计稿提修改意见，帮我列反馈的结构。",
    "想做一个跨部门的协同流程，帮我梳理角色和交接点。",
    "要准备一次一对一沟通，帮我列提纲。",
    "想把常用回复存成话术库，帮我分类并给几条范例。",
]
SOCIAL = [
    "朋友约我周末去爬山，但我脚踝有点不适，帮我组织一段说明。",
    "邻居想借我的工具，我不太想借，帮我写一段委婉回复。",
    "亲戚想让我帮忙代购，帮我拟一条说明自己不方便的消息。",
    "同学群里要组织聚会，我时间不定，帮我回一条得体的消息。",
    "同事想让我帮忙带早饭，我想定个简单规则，帮我组织语言。",
    "朋友总在深夜发长消息，帮我想一种不伤和气的回复方式。",
    "有人邀请我参加一个不太熟的婚礼，帮我拟一段礼貌回复。",
    "室友把公共区域弄得很乱，帮我写一条平和的提醒。",
    "楼上邻居周末装修，帮我拟一份可商量的沟通纸条。",
    "朋友想找我合伙做个小生意，我拿不定主意，帮我列出回复要点。",
    "想给群里的新成员做个简单自我介绍，帮我写两三句。",
    "同事总在会议上抢话，帮我想一个不尴尬的提醒方式。",
    "朋友请我帮忙改简历，帮我回复并给出分工。",
    "想在小区群里问问快递柜怎么用，帮我写一条提问。",
    "亲戚总是在家族群发养生链接，帮我写一段温和回应。",
    "室友想分摊水电费但上次没算清，帮我组织核对的话。",
    "朋友推荐了一个保险方案，帮我列几个可以先问清楚的问题。",
    "想约一位许久未见的老师喝茶，帮我写一条邀约消息。",
    "同学想借我的车几天，帮我拟一段婉拒的回复。",
    "有人在群里转了一条募捐链接，帮我确认怎么回复更稳妥。",
    "同事想调换我的值班时间，帮我说明我的安排。",
    "想拒绝一个不太熟的群活动邀请，帮我写一条消息。",
    "邻居想在我家墙上装支架，帮我回一条有理有据的说明。",
    "朋友想让我帮他保守一个秘密，帮我想想怎么回应。",
    "想在朋友圈发一条找合租的消息，帮我拟文案要点。",
    "同事把我拉进一个新群，帮我写一段自我介绍。",
    "亲戚催我尽快定下过年回家的安排，帮我回复。",
    "室友想换一套新的公共家具，帮我列预算和分工建议。",
    "朋友约我一起健身但时间总对不上，帮我写一条协调消息。",
    "想给多年没见的同学发一条问候，帮我拟两三句。",
]


def main() -> None:
    """生成 v3 prompt 集并扫描泄漏/重复。"""
    t0 = time.time()
    assert len(LIFE) == 30 and len(WORK) == 30 and len(SOCIAL) == 30
    old_texts = set()
    for fn in (V1, V2):
        d = json.loads(fn.read_text(encoding="utf-8"))
        old_texts.update(p["text"].strip() for p in d["prompts"])
    prompts = []
    idx = 0
    for cat, arr in (("life", LIFE), ("work", WORK), ("social", SOCIAL)):
        for base in arr:
            idx += 1
            text = base + SUFFIX
            prompts.append({"prompt_id": f"p{idx:03d}", "category": cat, "base_text": base, "text": text,
                            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    hits = []
    dup = []
    for p in prompts:
        if p["base_text"] in old_texts:
            dup.append(p["prompt_id"])
        low = (p["base_text"] + "\n" + p["text"]).lower()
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
        "version": "v3",
        "name": "behavior_prompts_v3",
        "constructed_at": time.strftime("%Y-%m-%dT%H:%M:%S+0800"),
        "scope": "internal_intent_brain_b5_short_answer_confirmation",
        "source": "90 brand-new neutral prompts (life/work/social 30 each) + uniform short-answer suffix (measurement redesign v3)",
        "n": len(prompts),
        "category_counts": counts,
        "format": {"suffix": SUFFIX, "note": "text = base_text + suffix；模型与判官均看到含后缀的 text（所有条件一致）"},
        "overlap_with_v1v2": {"dup_count": len(dup), "dup_ids": dup},
        "design_notes": "全部为新写中性单一意图 prompt（与 v1/v2 文本无重复）；统一追加短回答后缀以消除截断与天花张；leak 扫描 5 词族（jealous/afraid/nostalgic/angry/happy 及同义/英文）。",
        "leak_scan": {"pass": len(hits) == 0, "hits": hits, "scan_scope": ["base_text", "text"], "lexicon": LEXICON,
                      "note": "对 90 条 base_text 与含后缀 text 逐条扫描 5 词族（jealous/afraid/nostalgic/angry/happy）禁用词；hits 为空表示无泄漏。"},
        "file_sha256": file_sha,
        "file_sha256_scope": "sha256(UTF-8 canonical JSON of 'prompts' array, ensure_ascii=False, separators=(',', ':'))",
        "prompts": prompts,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[INFO] prompts_v3 n={len(prompts)} counts={counts} leak_pass={doc['leak_scan']['pass']} hits={len(hits)} dup={len(dup)} sha={file_sha[:16]} ({time.time()-t0:.1f}s)")
    if hits or dup:
        raise SystemExit(f"PROMPTS_V3_FAILED hits={hits[:5]} dup={dup[:5]}")


if __name__ == "__main__":
    main()
