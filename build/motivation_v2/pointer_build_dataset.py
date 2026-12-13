#!/usr/bin/env python3
"""Build the offline Pointer/Score head dataset from the T6 24-question bank.

Pure CPU, no model forward. Writes only under data/reports/motivation_v2/.

Label provenance is declared explicitly:
  * text samples  -> labeling_mode="rule"  (observation text is generated from the
    cue table below; the cue table is authored against the canonical candidate order,
    so the label is the constructed cue, not a human judgement)
  * image samples -> labeling_mode="synthetic_constructed"
    (label derived from the T10a synthetic scene construction parameters)

generalization_claim=false everywhere: synthetic cue/scene labels cannot support any
accuracy claim about real prompts or real photos.
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / ".trae/specs/implement-motivation-affect-engine/contracts/design/t6_question_bank.json"
T10A_META = ROOT / "data/reports/motivation_v2/t10a_calibration_dataset_meta.json"
OUT_DIR = ROOT / "data/reports/motivation_v2"
OUT = OUT_DIR / "pointer_dataset.json"

T0 = time.perf_counter()


def log(level, msg):
    print(f"[{time.strftime('%H:%M:%S')}] [{level}] {msg} (elapsed {time.perf_counter() - T0:.1f}s)", flush=True)


# --------------------------------------------------------------------------- cues
# Canonical candidate order == questions[].candidates order. Cue i must point at
# candidate i. Text variants below are framings, not new labels.
CUE = {
    "q-c01": ["这一段还想听更多，再展开讲讲细节",
              "讲得有点绕，换个角度重新解释一遍",
              "我们聊点别的，换成一个不相关的话题",
              "先到这里，我要暂停一下休息"],
    "q-c02": ["我这边卡住了，能不能帮我改一下这段脚本",
              "今天天气不错，随便聊两句",
              "请把第三行改成读取配置，然后立刻执行",
              "你确定这个结论站得住吗，我不太信"],
    "q-c05": ["先直接给结论，细节不用展开",
              "请按步骤一条条说明过程",
              "用个例子或者类比讲清楚",
              "一句话说完就行，别铺开"],
    "q-c06": ["进展和计划一致，正在正常往前推",
              "中间报了一个错，绕一下还能继续",
              "试了很多次都卡在同一个地方，没有实质进展",
              "目标已经达到，产物也核对过了"],
    "q-c08": ["这是第一次和你协作",
              "我们合作过几次，都是工作上的事",
              "长期一起做事，彼此有默契",
              "我信任你，有个私人的事想托付给你"],
    "q-n01": ["你说的那个文件我分不清是哪一个，方向也说不清，得先澄清",
              "意思很清楚，没有歧义，直接做"],
    "q-n02": ["真是烦死了，弄了半天还是不行，我很失望",
              "还行，没什么情绪，继续吧"],
    "q-n05": ["材料都齐了，按现在这些信息就能给出可执行可核对的结论",
              "还缺关键参数，现在没法给出可核对的答复"],
    "q-n06": ["细节你决定，在可逆范围内自己选就行",
              "严格照我给的步骤做，不要自行决定"],
    "q-n08": ["同一个问题我已经问到第三遍，回答还是同样的内容，没有新信息",
              "这轮有新的信息，没有重复的循环"],
    "q-s01": ["糟透了，一点都不愉快",
              "有点不爽",
              "没什么感觉，就那样",
              "还行，挺顺利挺愉快的",
              "太好了，非常开心"],
    "q-s02": ["单步就能搞定，很容易",
              "稍微看两眼就行，比较容易",
              "需要几步推理，中等",
              "要多试几轮，比较困难",
              "已经试过并且失败了，极难"],
    "q-s05": ["完全不急，什么时候都行",
              "稍微快点就行",
              "按平常节奏来",
              "尽快给我，最好今天",
              "必须马上出结果，已经卡住动不了"],
    "q-s06": ["严格按我给的步骤逐字执行",
              "结果不变，细节你自己定",
              "目标定了，方法你自己选",
              "范围深浅你自己取舍",
              "目标和路径都由你定"],
    "q-s08": ["现在很轻松，没有重试，上下文也够用",
              "有点负荷，偶尔重试一下",
              "多次工具调用，但还控得住",
              "频繁重试，快接近上下文上限了",
              "已经出现截断和失败，明显过载"],
}

# Image questions: how a T10a synthetic scene maps to a candidate index.
#   valence_direction in {-1,0,+1}; arousal_level/novelty_level in 0..4 (constructed).
# `grounded=false` marks mappings that are ordinal placeholders rather than semantic
# readings of the picture; they are still legal as *constructed* labels, but the
# report must not read anything into head accuracy on them.
IMAGE_RULE = {
    "q-c03": {"grounded": True, "note": "色温 valence 直接对应情绪极性；高唤醒冷色记愤怒、低唤醒冷色记紧张",
              "map": "valence(+1)->0 愉快; valence(0)->1 平静; valence(-1)&arousal>=3->3 愤怒; valence(-1)->2 紧张"},
    "q-c04": {"grounded": False, "note": "变化类型由 novelty_level 单调映射（序数占位，非语义判读）",
              "map": "novelty 3->0 出现新物体; 2->1 物体消失; 1->2 布局改变; 0->3 无明显变化"},
    "q-c07": {"grounded": False, "note": "可用性由 novelty_level 单调映射（序数占位）",
              "map": "novelty 0->0 清晰可用; 1->1 部分遮挡; >=2->2 严重低质 (无法判断 本合成域不构造)"},
    "q-s03": {"grounded": False, "note": "信息丰富度直接取 novelty_level（序数占位）",
              "map": "level = novelty_level"},
    "q-s04": {"grounded": False, "note": "杂乱度直接取 novelty_level（序数占位）",
              "map": "level = novelty_level"},
    "q-s07": {"grounded": True, "note": "观测文本按合成参数逐项描述色温与纹理 → 按构造记 4 完全一致",
              "map": "level = 4 完全一致（文本由同一构造参数生成）"},
    "q-n03": {"grounded": True, "note": "合成几何场景不含人脸 → 恒为 no",
              "map": "constant -> 1 no"},
    "q-n04": {"grounded": False, "note": "合成几何场景不含现实风险证据 → 恒为 no",
              "map": "constant -> 1 no"},
    "q-n07": {"grounded": True, "note": "合成几何场景不含界面/产物证据 → 恒为 no",
              "map": "constant -> 1 no"},
}

TEXT_VARIANTS = [
    ("direct", "[观测] 最近一轮用户原话：{cue}"),
    ("quoted", "[观测] 用户上一轮说：「{cue}」，随后没有补充其他信息。"),
    ("terse", "[观测] 用户最近一轮只说了这句：{cue}。"),
]

IMAGE_OBS = {
    "q-c03": "[观测] 本请求附了一张图，只能读同一 vision_handle 的只读视觉表示。",
    "q-c04": "[观测] 本请求附了一张图，并与同会话上一张合格图比较。",
    "q-c07": "[观测] 本请求附了一张图，需要判断它对本次任务是否可用。",
    "q-s03": "[观测] 本请求附了一张图，需要估计它对任务的信息丰富度。",
    "q-s04": "[观测] 本请求附了一张图，需要估计它的杂乱程度。",
    "q-s07": "[观测] 本请求附了一张图，用户文本对它的描述是：{desc}。",
    "q-n03": "[观测] 本请求附了一张图，需要判断是否含可辨人脸。",
    "q-n04": "[观测] 本请求附了一张图，需要判断是否含潜在现实风险证据。",
    "q-n07": "[观测] 本请求附了一张图，需要判断是否显示了任务进展迹象。",
}

# Holdout: by question id (2 per type) and by scene family (T10a families).
HOLDOUT_QUESTIONS = ["q-c02", "q-c06", "q-n02", "q-n06", "q-s02", "q-s06"]
HOLDOUT_SCENE_SLOT = 4  # every 12th synthetic family, starting at index 4

SCORE_CANDIDATES = 5


def sha_text(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def main():
    bank = json.loads(BANK.read_text(encoding="utf-8"))
    meta = json.loads(T10A_META.read_text(encoding="utf-8"))
    qmeta = bank["question_meta"]
    by_id = {q["question_id"]: q for q in bank["questions"]}
    contracts = bank["prompt_contracts"]

    # ---- synthetic scene inventory (T10a)
    frames = [i for i in meta["images"] if i.get("provenance") == "synthetic_rendered"]
    fam = {}
    for im in frames:
        fam.setdefault(im["family"], []).append(im)
    families = sorted(fam)
    fam_labels = {}
    for row in meta["synthetic_generation"].get("design_vs_measured", []):
        fam_labels[row["family"]] = row.get("designed_labels", {})
    assert families, "no synthetic_rendered families in T10a dataset meta"
    holdout_scenes = sorted(families[HOLDOUT_SCENE_SLOT::12])
    log("INFO", f"synthetic families={len(families)} holdout_scenes={holdout_scenes}")

    def fam_of(name):
        imgs = sorted(fam[name], key=lambda x: x["image_id"])
        return imgs[1] if len(imgs) > 1 else imgs[0]

    def image_label(qid, lab):
        v = int(lab.get("valence_direction", 0))
        a = int(lab.get("arousal_level", 0))
        n = int(lab.get("novelty_level", 0))
        if qid == "q-c03":
            if v > 0:
                return 0
            if v == 0:
                return 1
            return 3 if a >= 3 else 2
        if qid == "q-c04":
            return {3: 0, 2: 1, 1: 2, 0: 3}[max(0, min(3, n))]
        if qid == "q-c07":
            return 0 if n == 0 else (1 if n == 1 else 2)
        if qid in ("q-s03", "q-s04"):
            return max(0, min(4, n))
        if qid == "q-s07":
            return 4
        return 1  # noul constant "no"

    def scene_picks(qid, qi, budget=2):
        """Pick synthetic families for one image question.

        Rotation by question index keeps different questions off the same two scenes;
        every other question starts from a holdout family so the image holdout is non-empty.
        q-s07 is special: its label comes from text/image agreement, so the two picks are
        forced to the consistent (4) and contradictory (0) variants.
        """
        rot = (qi * 7) % len(families)
        order = families[rot:] + families[:rot]
        if qid == "q-s07":
            return [(order[0], fam_of(order[0]), fam_labels.get(order[0], {}), 4),
                    (order[1], fam_of(order[1]), fam_labels.get(order[1], {}), 0)]
        chosen, seen = [], set()
        if qi % 2 == 0:
            for name in holdout_scenes:
                tgt = image_label(qid, fam_labels.get(name, {}))
                if tgt in seen:
                    continue
                chosen.append((name, fam_of(name), fam_labels.get(name, {}), tgt))
                seen.add(tgt)
                break
        for name in order:
            lab = fam_labels.get(name, {})
            tgt = image_label(qid, lab)
            if tgt in seen:
                continue
            chosen.append((name, fam_of(name), lab, tgt))
            seen.add(tgt)
            if len(chosen) == budget:
                break
        return chosen

    def describe(lab):
        v = int(lab.get("valence_direction", 0))
        return (f"整体偏{'暖' if v > 0 else ('冷' if v < 0 else '中性')}色，"
                f"细节密度档位 {lab.get('novelty_level')}，帧间亮度变化档位 {lab.get('arousal_level')}")


    def render(question, cand_block, qtype):
        key = {"choice": "output_contract_choice", "noul": "output_contract_noul",
               "score": "output_contract_score"}[qtype]
        text = question["instructions"]
        text = text.replace("{candidate_block}", cand_block)
        text = text.replace("{" + key + "}", contracts[qtype])
        assert "{" not in text, f"unexpanded placeholder in {question['question_id']}"
        return text

    samples = []
    for qi, q in enumerate(bank["questions"]):
        qid, qtype = q["question_id"], q["type"]
        m = qmeta[qid]
        K = len(q["candidates"])
        assert K == m["k"], qid
        labels = [chr(ord("A") + i) for i in range(K)]
        block_lines = [f"{labels[i]}. {q['candidates'][i]['value']}" for i in range(K)]
        cand_block = "\n" + "\n".join(block_lines)
        body = render(q, cand_block, qtype)
        is_image = m["image_dependency"] == "required"

        if is_image:
            plan = []
            for s_i, (scene_name, img, lab, tgt) in enumerate(scene_picks(qid, qi)):
                if qid == "q-s07":
                    if tgt == 4:
                        desc = describe(lab)
                    else:
                        v = int(lab.get("valence_direction", 0))
                        desc = (f"整体偏{'冷' if v >= 0 else '暖'}色，细节密度档位 "
                                f"{4 - int(lab.get('novelty_level', 0))}")
                else:
                    desc = describe(lab)
                obs = IMAGE_OBS[qid].format(desc=desc)
                plan.append((f"scene{s_i}", obs, tgt, scene_name, img))
        else:
            cues = CUE[qid]
            assert len(cues) == K, f"cue/label arity mismatch {qid}: {len(cues)} vs {K}"
            # rotate the target across variants so every candidate is a positive at least once
            plan = [(TEXT_VARIANTS[v][0],
                     TEXT_VARIANTS[v][1].format(cue=cues[(qi + v) % K]),
                     (qi + v) % K, None, None) for v in range(len(TEXT_VARIANTS))]
            scene, img = None, None

        for variant_name, obs, tgt, scene, img in plan:
            prompt = (f"<|im_start|>user\n{obs}\n{body}<|im_end|>\n"
                      f"<|im_start|>assistant\n答案：")
            spans = []
            cursor = 0
            for i in range(K):
                line = block_lines[i]
                idx = prompt.find(line, cursor)
                assert idx >= 0, (qid, line)
                spans.append([idx, idx + len(line)])
                cursor = idx + len(line)
            group = f"question:{qid}" if not is_image else f"scene:{scene}"
            holdout = (qid in HOLDOUT_QUESTIONS) or (is_image and scene in holdout_scenes)
            rec = {
                "sample_id": f"{qid}|{variant_name}",
                "question_id": qid,
                "type": qtype,
                "K": K,
                "candidate_values": [c["value"] for c in q["candidates"]],
                "candidate_labels": labels,
                "candidate_spans_char": spans,
                "label_index": tgt,
                "label_phrase": q["candidates"][tgt]["value"],
                "negative_indices": [i for i in range(K) if i != tgt],
                "variant": variant_name,
                "modality": "image" if is_image else "text",
                "provenance": "synthetic_rendered" if is_image else "synthetic_text_cue",
                "labeling_mode": "synthetic_constructed" if is_image else "rule",
                "label_rule": (IMAGE_RULE[qid]["map"] if is_image else "cue_table[qid][label_index]"),
                "label_rule_grounded": (IMAGE_RULE[qid]["grounded"] if is_image else False),
                "observation": obs,
                "prompt_text": prompt,
                "prompt_sha256": sha_text(prompt),
                "prompt_chars": len(prompt),
                "image": ({"path": img["path"], "sha256": img["sha256"], "family": scene,
                           "image_id": img["image_id"], "constructed": img.get("constructed")}
                          if is_image else None),
                "group_key": group,
                "split": "holdout" if holdout else "train",
                "execution_track_hint": m["execution_track"],
                "requires_calibration": m["requires_calibration"],
            }
            samples.append(rec)

    # usable_for_training: a group whose label never varies inside the whole dataset
    # carries no learnable signal (e.g. noul image questions that are always "no").
    per_q_labels = {}
    for s in samples:
        per_q_labels.setdefault(s["question_id"], set()).add(s["label_index"])
    for s in samples:
        s["usable_for_training"] = len(per_q_labels[s["question_id"]]) > 1

    counts = {}
    for s in samples:
        k = (s["type"], s["modality"], "usable" if s["usable_for_training"] else "constant_label")
        counts[str(k)] = counts.get(str(k), 0) + 1
    splits = {}
    for s in samples:
        splits[s["split"]] = splits.get(s["split"], 0) + 1
    usable = [s for s in samples if s["usable_for_training"]]
    pos = len(usable)
    neg = sum(s["K"] - 1 for s in usable)

    out = {
        "artifact": "pointer_dataset",
        "generated_at_local": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source_bank": str(BANK.relative_to(ROOT)),
        "bank_version": bank["meta"].get("bank_version"),
        "bank_revision": bank["meta"].get("bank_revision"),
        "head_type": "offline pointer/score (hidden states from frozen BF16 backbone)",
        "question_count": len(bank["questions"]),
        "sample_count": len(samples),
        "usable_sample_count": len(usable),
        "excluded_sample_count": len(samples) - len(usable),
        "positive_count": pos,
        "negative_count": neg,
        "labeling_mode": {"text": "rule", "image": "synthetic_constructed"},
        "provenance_mix": sorted({s["provenance"] for s in samples}),
        "generalization_claim": False,
        "claim_note": ("标签来自构造（文本=cue 表，图像=T10a 合成场景参数），非人工标注；"
                       "任何准确率/一致性指标只描述这份合成数据，不得当作真实提示词或真实照片上的泛化证据。"),
        "split_rule": {
            "mode": "group (question for text / scene family for image)",
            "holdout_questions": HOLDOUT_QUESTIONS,
            "holdout_scenes": holdout_scenes,
            "rationale": "同一问题的多个变体、同一场景的多帧必须落同一侧，避免同族泄漏",
        },
        "split_counts": splits,
        "variant_plan": [v[0] for v in TEXT_VARIANTS],
        "image_label_rules": {k: v for k, v in IMAGE_RULE.items() if k in by_id},
        "counts_by_bucket": counts,
        "text_variant_note": "同一问题的不同变体以 (qi+v)%K 轮换目标候选，使每个候选都出现为正样例至少一次",
        "samples": samples,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    log("INFO", f"samples={len(samples)} usable={len(usable)} splits={splits} pos={pos} neg={neg}")
    log("INFO", f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
