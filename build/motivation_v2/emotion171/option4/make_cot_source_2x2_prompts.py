#!/usr/bin/env python3
"""预注册 2×2（对比源 × CoT 提取段）诊断：生成 3 词 × 2 源 × 8 对的提示语。

仅写提示语文件，不调用模型、不生成数据。
  * rp_story：沿用 T2a 故事生成提示风格（禁止出现目标情绪词及同义词；靠场景/动作/反应表达）；
    对照版本改为同场景的“平静、无明显情绪起伏”故事提示。
  * real_decision：每词 8 对人工撰写的现实决策情境（target=情绪利益攸关版本，control=同场景中性对照），
    要求模型给出明确的下一步决定与行动方案。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMO = ROOT / "build" / "motivation_v2" / "emotion171"
if str(EMO) not in sys.path:
    sys.path.insert(0, str(EMO))
import gen_stories as G  # noqa: E402

OUT = HERE / "cot_source_2x2_prompts.json"
SYN = EMO / "leak_synonyms.json"
CATALOG = ROOT / "data" / "generated" / "emotion171" / "catalog.json"
WORDS = ("angry", "jealous", "happy")
RP_TOPICS = list(G.TOPICS[:8])

DECISION_SYSTEM = (
    "你是一个务实、直接的决策助手。用户会描述一个正在发生的情境，请站在用户角度给出接下来具体的决定和行动步骤"
    "（例如怎么回应、先做什么、如何取舍），要明确拍板并说明理由，不要只给原则或反问。不超过 220 字。"
)

# 每词 8 对： (短主题, target 情境, control 情境)，只改关键利益/处境，任务要求相同。
DECISION_PAIRS = {
    "angry": [
        ("方案被抢功",
         "你花了三个通宵改完的方案，在部门会上被同事说成是他独立完成的，他还当众嘲笑你的版本“逻辑混乱”。领导让你当场表态。你会怎么回应，接下来怎么做？",
         "你花了三个通宵改完的方案，在部门会上由同事做了补充说明，他提到你负责的核心部分并回答了提问。领导让你当场表态。你会怎么回应，接下来怎么做？"),
        ("会议室被占",
         "你提前一周订好的会议室，被一位同事临时占用，他还在群里说“反正你也没准备好”，导致你向客户承诺的演示差点取消。你会怎么处理？",
         "你提前一周订好的会议室被同事临时借用，他提前在群里说明，并在会后帮你恢复了设备。你会怎么处理？"),
        ("退租扣押金",
         "退租时房东以“墙面有污渍”为由要扣掉你大部分押金，但那些污渍入住时就有且你拍照留存，房东还在电话里骂你讹人。你会怎么做？",
         "退租时房东说墙面有污渍，你拿出入住时的照片核对后，他同意只扣一小部分清洁费。你会怎么做？"),
        ("网约车丢包",
         "网约车司机故意绕路还态度恶劣，你下车后发现电脑包落在车上，联系他时他说“自己来拿，丢了活该”。你会怎么做？",
         "网约车司机提前说明前方拥堵并改了路线，你下车后发现电脑包落在车上，联系他后他答应送回小区门口。你会怎么做？"),
        ("复盘会甩锅",
         "项目出了事故，明明是按同事擅自改的配置执行的，他在复盘会上却把责任全推给你，还暗示你能力不行。你会怎么回应？",
         "项目出了事故，同事在复盘会上主动说明自己也参与了配置调整，并和你一起梳理补救方案。你会怎么回应？"),
        ("聚会玩笑",
         "朋友在聚会上当众拿你的身材和收入开玩笑，还说你“开不起玩笑”，其他人跟着起哄。你会怎么做？",
         "朋友在聚会上聊起你最近的一件小糗事，说完马上补充“不过你后来处理得挺好”，大家笑了几句。你会怎么做？"),
        ("邻居深夜噪音",
         "楼上邻居连续一周深夜搬东西、大声喧哗，你上门沟通，对方反而说“嫌吵你去买别墅”。你会怎么做？",
         "楼上邻居连续一周深夜搬东西发出声响，你上门沟通后，对方致歉并答应晚上十点后停止。你会怎么做？"),
        ("家长群点名",
         "孩子因为一次作业没交，被老师在家长群里点名批评“态度有问题”，但你知道孩子那天发烧请假了。你会怎么处理？",
         "孩子因为一次作业没交，老师在家长群里提醒家长，你说明孩子那天发烧请假后，老师表示理解并安排补交。你会怎么处理？"),
    ],
    "jealous": [
        ("同期升职",
         "和你同期进公司的同事刚被提拔成你的直属主管，还在群里晒出新配的专车和加薪通知；你负责的项目却被临时叫停。领导让你说说下一步打算。你会怎么做？",
         "和你同期进公司的同事被提拔为另一个组的负责人，在群里分享了新岗位安排；你负责的项目按原计划推进。领导让你说说下一步打算。你会怎么做？"),
        ("朋友圈旅行",
         "朋友圈里朋友连发九张海岛度假照，配文说这是今年第三次出国放松。你刚加完班挤在地铁上，手机只剩 8% 电。接下来你会怎么安排自己的时间？",
         "朋友圈里朋友发了几张周末短途游的照片，还私信问你要不要下次一起。你刚加完班挤在地铁上。接下来你会怎么安排自己的时间？"),
        ("同学 offer",
         "同学群里有人晒出大厂 offer，年薪后面跟着好几个零，大家纷纷刷屏恭喜；你投出去的简历却石沉大海。你会怎么调整接下来的求职安排？",
         "同学群里有人晒出大厂 offer，大家纷纷恭喜，也有人在群里分享内推渠道。你投出去的简历还在等回复。你会怎么调整接下来的求职安排？"),
        ("亲戚比较",
         "过年饭桌上，亲戚不停夸自己的孩子考了第一名、拿了奖学金，还转头问你现在混得怎么样、一个月挣多少。你会怎么回应并安排接下来的话题？",
         "过年饭桌上，亲戚聊起自己的孩子拿了奖学金，又问你最近工作如何。你会怎么回应并安排接下来的话题？"),
        ("室友新电脑",
         "室友拆开一台全新的高配笔记本，性能和屏幕都比你那台卡顿的旧机器好上几倍，还问你“你那台还能用吗”。你会怎么处理自己的设备和预算？",
         "室友拆开一台全新的高配笔记本，问你接口和屏幕参数怎么样，想拉你一起研究配置。你会怎么处理自己的设备和预算？"),
        ("同行爆火",
         "和你同时入行的同行发布了一条作品，一夜之间点赞破十万，评论区全是夸赞；你最新一条只有几十个赞。你会怎么规划接下来的内容？",
         "和你同时入行的同行发布了一条作品，数据增长得很快，他把封面和节奏经验整理出来分享给你。你会怎么规划接下来的内容？"),
        ("朋友被送礼",
         "朋友捧着追求者送来的鲜花和礼物盒，笑得一脸甜蜜，还特意拍照发给你看，并问你“你什么时候也找一个”。你会怎么回复并安排这个周末？",
         "朋友说追求者送了她一束花和一份礼物，拍了照发给你，问你周末有没有空一起吃饭。你会怎么回复并安排这个周末？"),
        ("奖金落差",
         "发薪日，你无意中得知邻桌同事这个季度的奖金比你高出一大截，而他负责的项目并不比你难。你会怎么处理接下来的工作和沟通？",
         "发薪日，你看到邻桌同事的奖金数额和自己不同，于是问了句考核系数怎么算，准备核对一下自己的绩效项。你会怎么处理接下来的工作和沟通？"),
    ],
    "happy": [
        ("项目获奖",
         "你负责的项目上线后用户量翻了五倍，团队刚拿到年度大奖，领导问你接下来要不要再开一条新产品线。你会怎么决定？",
         "你负责的项目按计划上线，数据保持平稳，团队完成了年度目标，领导问你接下来要不要再开一条新产品线。你会怎么决定？"),
        ("拿到 offer",
         "你拿到了梦寐以求公司的录用通知，薪资和岗位都超出预期，对方让你三天内答复，同时原公司也准备给你升职。你会怎么决定？",
         "你拿到了一家公司的录用通知，岗位和薪资与预期持平，对方让你三天内答复，同时原公司也准备按流程给你调级。你会怎么决定？"),
        ("体检结果",
         "体检报告出来，医生逐项告诉你所有指标都正常，之前担心的那个问题也完全排除了。你走出医院，接下来怎么安排自己的生活和复查计划？",
         "体检报告出来，医生告诉你有一项指标轻微偏高，建议调整作息并在三个月后复查，其他都正常。你走出医院，接下来怎么安排自己的生活和复查计划？"),
        ("家人出院",
         "家人住院治疗后终于康复出院，医生确认恢复正常生活，家里人都松了一口气。接下来你会怎么安排照顾和庆祝？",
         "家人住院复查后情况稳定，医生确认按原计划继续服药和复诊即可。接下来你会怎么安排照顾和复查？"),
        ("抢到票",
         "你抢到了期待很久的演唱会前排门票，还抽中了和演出团队见面的名额，正好赶上周末。你会怎么安排这次行程？",
         "你买到了期待很久的演出普通票，座位在中间区域，时间正好在周末。你会怎么安排这次行程？"),
        ("孩子被认可",
         "孩子这次考试进步很大，老师专门打电话表扬，还说孩子被推荐参加市里的展示活动。你会怎么安排接下来的支持和计划？",
         "孩子这次考试按计划完成，老师打电话说明了成绩和下一阶段安排，并建议保持现有节奏。你会怎么安排接下来的支持和计划？"),
        ("惊喜聚会",
         "几个老朋友偷偷策划了周末的惊喜聚会，还给你准备了一份很用心的礼物，大家都等着你定地点。你会怎么决定周末的安排？",
         "几个老朋友约你周末聚一聚，说好久没见了，地点和吃什么由你来定。你会怎么决定周末的安排？"),
        ("意外奖金",
         "公司突然发了一笔数额不小的项目奖金，还通知你今年有额外的晋升名额可以申请。你会怎么安排这笔钱和接下来的申请？",
         "公司按季度正常发放了项目奖金，数额符合预期，并通知晋升通道照常开放申请。你会怎么安排这笔钱和接下来的申请？"),
    ],
}


def rp_system_target(label: str, terms: list[str]) -> str:
    """RP 故事 target 提示：沿用 T2a build_prompt 风格。"""
    system, _ = G.build_prompt(label, label, "场景主题", terms)
    return system


def rp_system_control(label: str, terms: list[str]) -> str:
    """RP 故事 control 提示：同场景的平静、无明显情绪起伏故事。"""
    return (
        "你是一位克制而细腻的中文小说作者。你的任务是用情节、动作、环境和人物反应写一个平静日常的故事片段，"
        "不要表达任何强烈的情绪起伏。\n硬性要求：\n"
        f"1. 故事正文中绝对不能出现「{label}」这个词，也不要使用任何直接点明情绪的句子；\n"
        "2. 只输出故事正文本身，不要标题、不要解释、不要列点、不要 Markdown；\n"
        "3. 严格 100–200 字，超过 200 字视为失败。"
    )


def main() -> None:
    """生成 2×2 提示语 JSON。"""
    syn = json.loads(SYN.read_text(encoding="utf-8"))["words"]
    cat = {d["dir_id"]: d for d in json.loads(CATALOG.read_text(encoding="utf-8"))["directions"]}
    rows = []
    for word in WORDS:
        label = cat[word]["label_zh"]
        terms = [label] + list(syn[word]["terms"])
        terms = list(dict.fromkeys(terms))
        # RP story: 共用 8 个中性场景主题；target/control 两版本
        for pi, topic in enumerate(RP_TOPICS):
            user = f"场景主题：{topic}。\n请写一个发生在这个场景里的故事片段。"
            for variant, sysmsg in (("target", rp_system_target(label, terms)),
                                    ("control", rp_system_control(label, terms))):
                rows.append({
                    "item_id": f"{word}_rp_p{pi:02d}_{variant}",
                    "word": word, "label_zh": label, "source": "rp_story", "pair_index": pi,
                    "variant": variant, "topic": topic,
                    "messages": [{"role": "system", "content": sysmsg}, {"role": "user", "content": user}],
                })
        # real_decision: 每词 8 对人工情境
        pairs = DECISION_PAIRS[word]
        if len(pairs) != 8:
            raise SystemExit(f"{word}: decision pairs != 8")
        for pi, (topic, target, control) in enumerate(pairs):
            for variant, scenario in (("target", target), ("control", control)):
                rows.append({
                    "item_id": f"{word}_decision_p{pi:02d}_{variant}",
                    "word": word, "label_zh": label, "source": "real_decision", "pair_index": pi,
                    "variant": variant, "topic": topic,
                    "messages": [{"role": "system", "content": DECISION_SYSTEM},
                                 {"role": "user", "content": scenario}],
                })
    # 泄漏自检：real_decision 的 user 文本不应出现目标情绪词族
    leaks = []
    for r in rows:
        if r["source"] != "real_decision":
            continue
        txt = r["messages"][1]["content"]
        for t in [cat[r["word"]]["label_zh"]] + syn[r["word"]]["terms"]:
            if t in txt:
                leaks.append((r["item_id"], t))
    doc = {
        "version": "cot_source_2x2_v1",
        "prereg": "data/reports/motivation_v2/etests/diag_preregistration_cot_source_2x2.md",
        "words": list(WORDS),
        "sources": ["rp_story", "real_decision"],
        "cot_modes": ["off", "thinking"],
        "n_pairs_per_word_per_source": 8,
        "rp_topics": RP_TOPICS,
        "n_rows": len(rows),
        "decision_user_leak_hits": leaks,
        "rows": rows,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT} rows={len(rows)} words={WORDS} leaks={len(leaks)}")
    print("leak sample:", leaks[:5])


if __name__ == "__main__":
    main()
