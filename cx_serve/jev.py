"""CX-S 规则型类 JEV 推理层（JevJudge 协议的本地替身）。

契约来源（只读）：
- `public/schema/motivation_v2.schema.json#/definitions/{jevQuestion,jevResult}`；
- `.trae/specs/implement-motivation-affect-engine/contracts/core/motivation_v2.pyi` 的 `JevJudge` Protocol；
- `.trae/specs/implement-motivation-affect-engine/contracts/core/errors.md` 的
  `jev_unavailable` / `jev_invalid_output` / `visual_tap_unsupported` 与 D-15 内部层口径；
- `.trae/specs/implement-motivation-affect-engine/contracts/design/t6_question_bank.json`
  （draft-preview 数据，仅作数据源：24 问、3 文本替代句、受限评价 schema、禁止键、评分口径）。

能力边界：本模块是确定性词法启发式协议层替身，不是模型语义评价；不声称准确率，
不构成 T6 模型验收。全程不访问网络/GPU/随机数；`elapsed_ms` 通过构造注入时钟计算。
"""

from __future__ import annotations

import copy
import json
import math
import re
import time
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from cx_serve import affect_config

# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[1]

#: 默认题库路径（draft-preview 数据源；部署环境缺失时端点按 jev_unavailable fail-closed）
DEFAULT_BANK_PATH = (
    ROOT
    / ".trae"
    / "specs"
    / "implement-motivation-affect-engine"
    / "contracts"
    / "design"
    / "t6_question_bank.json"
)

MODEL_REVISION = "rule-based/jev-lite@v1"
HEAD_VERSION = "rule-head-v1@uncalibrated"
PROMPT_VERSION = "t6-prompt-v1"
EVALUATOR_VERSION = "jev-rule-v1"
OBSERVATION_MARKER = "[观测]"
MAX_INSTRUCTIONS_LENGTH = 4000
SOFTMAX_SCALE = 2.5
OVERLAP_WEIGHT = 1.0

NEED_IDS: tuple[str, ...] = (
    "curiosity",
    "social_need",
    "creative_drive",
    "fatigue",
    "belonging",
    "competence",
    "autonomy",
    "safety",
)
AFFECT_DIMS: tuple[str, ...] = ("valence", "arousal", "control", "certainty")

#: 9 个图像题（bank question_meta.requires_calibration=true）；规则评价器无视觉能力
IMAGE_QUESTION_IDS: frozenset[str] = frozenset(
    {
        "q-c03",
        "q-c04",
        "q-c07",
        "q-n03",
        "q-n04",
        "q-n07",
        "q-s03",
        "q-s04",
        "q-s07",
    }
)

#: jevQuestion 允许字段（additionalProperties:false）
_QUESTION_KEYS = frozenset({"question_id", "type", "instructions", "candidates"})
_CANDIDATE_KEYS = frozenset({"value", "description"})
_QUESTION_TYPES = frozenset({"choice", "score", "noul"})
_MAX_CANDIDATES = 64

#: jevResult 允许字段（additionalProperties:false）——用于内部不变量校验
_RESULT_ALLOWED_KEYS = frozenset(
    {
        "question_id",
        "type",
        "choice",
        "probabilities",
        "score_expected",
        "temperature",
        "confidence",
        "model_revision",
        "head_version",
        "prompt_version",
        "calibration_version",
        "elapsed_ms",
        "degraded",
        "degraded_reason",
        "probabilities_source",
    }
)

_NEGATION_CHARS = frozenset("不没无未别非")

# --------------------------------------------------------------------------
# 词法表（确定性；同时作用于观测文本与候选描述）
# --------------------------------------------------------------------------
_POSITIVE: tuple[str, ...] = (
    "开心", "高兴", "愉快", "愉悦", "喜欢", "热爱", "感谢", "谢谢", "太棒", "棒",
    "厉害", "成功", "顺利", "解决", "满意", "期待", "希望", "值得", "放心", "安心",
    "舒服", "优秀", "温暖", "信任", "支持", "同意", "完成", "胜利", "惊喜", "轻松",
    "清晰", "充分", "足够", "一致", "吻合", "顺畅", "鼓励", "幸福", "感动", "满足",
    "积极", "正面", "可用", "容易", "稳定", "明确",
)
_NEGATIVE: tuple[str, ...] = (
    "难过", "伤心", "生气", "愤怒", "讨厌", "失望", "担心", "害怕", "恐惧", "焦虑",
    "压力", "失败", "糟糕", "烦", "累", "痛苦", "崩溃", "难受", "孤独", "无聊",
    "拒绝", "错误", "危险", "差", "恨", "慌", "委屈", "后悔", "担忧", "麻烦",
    "困难", "受阻", "停滞", "矛盾", "杂乱", "过载", "截断", "模糊", "堵塞", "无奈",
    "负面", "不悦", "对抗", "威胁", "伤害", "低质", "遮挡", "不足", "不一致",
)
_HIGH_AROUSAL: tuple[str, ...] = (
    "紧急", "马上", "立刻", "突然", "惊", "激动", "兴奋", "喊", "冲", "爆炸",
    "疯狂", "强烈", "急", "截止", "迅速", "危急", "赶快", "尽快",
)
_LOW_AROUSAL: tuple[str, ...] = (
    "慢慢", "安静", "平静", "放松", "缓缓", "轻声", "柔和", "晚安", "睡", "休息",
    "轻松", "悠闲", "从容", "冷静",
)
_CONTROL_HIGH: tuple[str, ...] = (
    "可以", "能", "由我", "决定", "选择", "安排", "计划", "掌控", "自由", "自主",
    "自定", "自选", "自行", "允许", "随时", "可控", "完成",
)
_CONTROL_LOW: tuple[str, ...] = (
    "必须", "只能", "被迫", "不得不", "无法", "不能", "限制", "禁止", "强制",
    "卡住", "无解", "阻塞", "上限", "超出",
)
_CERTAINTY_HIGH: tuple[str, ...] = (
    "确定", "肯定", "一定", "明确", "保证", "当然", "确实", "清楚", "一致", "吻合",
    "确认", "清晰", "充分",
)
_CERTAINTY_LOW: tuple[str, ...] = (
    "可能", "也许", "大概", "不确定", "不清楚", "不知道", "或许", "难以判断", "模糊",
    "疑似", "矛盾", "出入", "无法比对", "未知", "不足", "无从",
)

_NEED_LEXICONS: dict[str, tuple[str, ...]] = {
    "curiosity": (
        "为什么", "怎么", "如何", "是什么", "原理", "探索", "了解", "知道", "好奇",
        "想知道", "学习", "研究", "未知", "追问", "细节", "展开", "角度", "话题",
        "解释", "结论", "步骤", "例子", "类比", "信息", "密度", "复杂", "元素",
        "推理", "思考", "继续", "深入", "讨论", "了解一些", "说明", "判断",
    ),
    "social_need": (
        "聊天", "聊聊", "一起", "朋友", "大家", "分享", "互动", "陪伴", "交流",
        "闲聊", "对话", "社交", "协作", "配合", "打个招呼",
    ),
    "creative_drive": (
        "创作", "写", "画", "设计", "灵感", "点子", "创意", "故事", "作品", "方案",
        "想法", "改编", "构思", "润色",
    ),
    "fatigue": (
        "累", "休息", "困", "疲惫", "熬夜", "没精神", "睡", "放松", "暂停", "歇",
        "轻松", "负荷", "过载", "重试", "截断", "循环", "压力", "迟缓", "停滞",
        "耐心", "结束", "耗尽", "不想动",
    ),
    "belonging": (
        "想你", "陪", "想念", "关系", "被喜欢", "欢迎", "归属", "被回应", "等候",
        "别走", "在一起", "信任", "亲密", "熟悉", "依赖", "靠近", "默契", "长期",
        "协作历史", "首次", "私人", "敏感",
    ),
    "competence": (
        "厉害", "成功", "做到", "学会", "掌握", "完成", "进步", "优秀", "擅长",
        "解决", "成长", "顺利", "协助", "帮助", "求助", "困难", "能力", "失败",
        "尝试", "可执行", "指令", "步骤", "容易", "难度", "简单", "工具", "知识",
    ),
    "autonomy": (
        "自由", "自己", "我想", "选择", "决定", "不用", "别管", "独立", "由我",
        "照自己", "自主", "自定", "自选", "自行", "取舍", "控制", "边界", "遵循",
        "自行取舍", "目标", "路径", "方法",
    ),
    "safety": (
        "危险", "安全", "威胁", "保护", "风险", "恐惧", "担心", "隐私", "攻击",
        "伤害", "不安", "紧张", "防御", "对抗", "阻塞", "截止", "紧急", "时间压力",
        "警告", "受损", "截断", "失败", "上限",
    ),
}

_PUNCT_EXCLAIM = re.compile(r"[!！]")
_PUNCT_QUESTION = re.compile(r"[?？]")
_PUNCT_BREAK = re.compile(r"[\n,，;；]")
_ALNUM_RE = re.compile(r"[0-9A-Za-z\u4e00-\u9fff]")


# --------------------------------------------------------------------------
# 异常与数据结构
# --------------------------------------------------------------------------
class JevError(Exception):
    """评价器错误：携带 errors.md 错误码与 HTTP 语义状态。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 422,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = int(status)
        self.details = dict(details) if details else None


@dataclass(frozen=True)
class Features:
    """观测/候选文本的确定性词法特征。"""

    valence: float
    arousal: float
    control: float
    certainty: float
    needs: dict[str, float]
    hits: int
    evidence: bool
    confidence: float

    def vector(self) -> tuple[float, ...]:
        return (
            self.valence,
            self.arousal,
            self.control,
            self.certainty,
            *(self.needs[need] for need in NEED_IDS),
        )


@dataclass(frozen=True)
class QuestionBank:
    """t6_question_bank.json 的只读视图（draft-preview 数据源，不是契约）。"""

    questions: tuple[dict[str, Any], ...]
    question_meta: Mapping[str, Mapping[str, Any]]
    surrogates: Mapping[str, Mapping[str, Any]]
    surrogate_meta: Mapping[str, Mapping[str, Any]]
    prompt_contracts: Mapping[str, str]
    forbidden_keys: frozenset[str]
    restricted_schema: Mapping[str, Any]
    meta: Mapping[str, Any]

    def question(self, question_id: str) -> Mapping[str, Any] | None:
        for item in self.questions:
            if item.get("question_id") == question_id:
                return item
        return None

    def all_question_map(self) -> dict[str, dict[str, Any]]:
        out = {str(q["question_id"]): dict(q) for q in self.questions}
        out.update({str(q["question_id"]): dict(q) for q in self.surrogates.values()})
        return out


# --------------------------------------------------------------------------
# 工具函数
# --------------------------------------------------------------------------
def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


def _round6(value: float) -> float:
    return round(float(value), 6)


def _scan_lexicon(
    text: str, words: Sequence[str], *, negatable: bool = False
) -> tuple[int, int]:
    """按固定顺序扫描词表，返回 (命中数, 被否定的命中数)。

    否定判定：词前一个字符属于 `不没无未别非` 时仅对正向词生效（记为负向）。
    """
    hit = 0
    negated = 0
    for word in words:
        if not word:
            continue
        start = 0
        length = len(word)
        while True:
            idx = text.find(word, start)
            if idx < 0:
                break
            if negatable and idx > 0 and text[idx - 1] in _NEGATION_CHARS:
                negated += 1
            else:
                hit += 1
            start = idx + length
    return hit, negated


def _count(text: str, words: Sequence[str]) -> int:
    return _scan_lexicon(text, words, negatable=False)[0]


def extract_features(text: str) -> Features:
    """从文本提取确定性词法特征（不依赖随机/时区/外部状态）。"""
    source = text if isinstance(text, str) else ""
    pos, negated_pos = _scan_lexicon(source, _POSITIVE, negatable=True)
    neg_direct = _count(source, _NEGATIVE)
    neg_total = neg_direct + negated_pos

    high_a = _count(source, _HIGH_AROUSAL)
    low_a = _count(source, _LOW_AROUSAL)
    exclaim = len(_PUNCT_EXCLAIM.findall(source))
    question = len(_PUNCT_QUESTION.findall(source))
    breaks = len(_PUNCT_BREAK.findall(source))

    control_high = _count(source, _CONTROL_HIGH)
    control_low = _count(source, _CONTROL_LOW)
    certain_high = _count(source, _CERTAINTY_HIGH)
    certain_low = _count(source, _CERTAINTY_LOW)

    need_hits: dict[str, int] = {}
    needs: dict[str, float] = {}
    for need in NEED_IDS:
        hits = _count(source, _NEED_LEXICONS[need])
        need_hits[need] = hits
        needs[need] = _round6(_clamp(hits / 2.0, 0.0, 1.0))

    valence = _clamp((pos - neg_total) / 3.0, -1.0, 1.0)
    arousal_raw = high_a + 0.5 * exclaim + 0.2 * question - 0.5 * low_a
    arousal = _clamp(
        arousal_raw / (abs(arousal_raw) + 2.0) if arousal_raw > 0.0 else 0.0,
        0.0,
        1.0,
    )
    control = _clamp(
        control_high / (control_high + 1.0) - 0.5 * (control_low / (control_low + 1.0)),
        0.0,
        1.0,
    )
    certainty = _clamp(
        certain_high / (certain_high + 1.0)
        - 0.5 * (certain_low / (certain_low + 1.0)),
        0.0,
        1.0,
    )

    lexical_hits = (
        pos
        + neg_total
        + high_a
        + low_a
        + control_high
        + control_low
        + certain_high
        + certain_low
        + sum(need_hits.values())
    )
    # 标点只作强度参考，不得单独构成证据（纯标点文本不得落成中性评价）
    hits = lexical_hits + exclaim + question + breaks
    evidence = lexical_hits > 0
    confidence = 0.0 if not evidence else _clamp(0.25 + 0.08 * hits, 0.0, 0.95)
    return Features(
        valence=_round6(valence),
        arousal=_round6(arousal),
        control=_round6(control),
        certainty=_round6(certainty),
        needs=needs,
        hits=hits,
        evidence=evidence,
        confidence=_round6(confidence),
    )


def _bigrams(text: str) -> set[str]:
    chars = _ALNUM_RE.findall(text or "")
    if len(chars) < 2:
        return set()
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def _norm(v: Sequence[float]) -> float:
    return math.sqrt(sum(x * x for x in v))


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    na = _norm(a)
    nb = _norm(b)
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return _dot(a, b) / (na * nb)


def _overlap(candidate_text: str, observation_text: str) -> float:
    cand = _bigrams(candidate_text)
    if not cand:
        return 0.0
    obs = _bigrams(observation_text)
    return len(cand & obs) / float(len(cand))


# --------------------------------------------------------------------------
# 题库与问题构造
# --------------------------------------------------------------------------
def load_question_bank(path: str | Path | None = None) -> QuestionBank:
    """读取题库 JSON；缺失/不可读/结构非法统一抛 `jev_unavailable`(503)。"""
    target = Path(path) if path is not None else DEFAULT_BANK_PATH
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except Exception as exc:
        raise JevError(
            "jev_unavailable",
            f"JEV 题库不可读：{target}",
            status=503,
            details={"reason": "question_bank_unavailable"},
        ) from exc
    if not isinstance(raw, Mapping):
        raise JevError(
            "jev_unavailable",
            "JEV 题库结构非法",
            status=503,
            details={"reason": "question_bank_unavailable"},
        )
    questions_raw = raw.get("questions")
    if not isinstance(questions_raw, list) or not questions_raw:
        raise JevError(
            "jev_unavailable",
            "JEV 题库缺少 questions",
            status=503,
            details={"reason": "question_bank_unavailable"},
        )
    questions = tuple(copy.deepcopy(dict(item)) for item in questions_raw)
    meta_raw = raw.get("question_meta")
    question_meta: dict[str, Mapping[str, Any]] = (
        {str(k): dict(v) for k, v in meta_raw.items() if isinstance(v, Mapping)}
        if isinstance(meta_raw, Mapping)
        else {}
    )

    surrogates: dict[str, Mapping[str, Any]] = {}
    sur_row = raw.get("text_surrogates")
    if isinstance(sur_row, list):
        for item in sur_row:
            if isinstance(item, Mapping) and item.get("question_id"):
                surrogates[str(item["question_id"])] = dict(item)

    surrogate_meta_raw = raw.get("text_surrogate_meta")
    surrogate_meta: dict[str, Mapping[str, Any]] = {}
    if isinstance(surrogate_meta_raw, Mapping):
        surrogate_meta = {
            str(k): dict(v)
            for k, v in surrogate_meta_raw.items()
            if isinstance(v, Mapping)
        }
    elif isinstance(surrogate_meta_raw, list):
        for item in surrogate_meta_raw:
            if isinstance(item, Mapping) and item.get("question_id"):
                surrogate_meta[str(item["question_id"])] = dict(item)

    contracts_raw = raw.get("prompt_contracts")
    prompt_contracts: dict[str, str] = {}
    if isinstance(contracts_raw, Mapping):
        for key, value in contracts_raw.items():
            if isinstance(value, str):
                prompt_contracts[str(key)] = value

    restricted = raw.get("appraisal_restricted_schema")
    restricted_schema = dict(restricted) if isinstance(restricted, Mapping) else {}
    forbidden = restricted_schema.get("x-forbidden-keys")
    forbidden_keys = frozenset(str(x) for x in forbidden) if isinstance(forbidden, list) else frozenset()

    return QuestionBank(
        questions=questions,
        question_meta=question_meta,
        surrogates=surrogates,
        surrogate_meta=surrogate_meta,
        prompt_contracts=prompt_contracts,
        forbidden_keys=forbidden_keys,
        restricted_schema=restricted_schema,
        meta=dict(raw.get("meta") or {}),
    )


def validate_jev_question(question: Any, *, field: str = "question") -> dict[str, Any]:
    """按 `jevQuestion` 契约校验并返回深拷贝；非法抛 422 `motivation_event_invalid`。"""

    def _bad(reason: str) -> JevError:
        return JevError(
            "motivation_event_invalid",
            f"{field} 不符合 jevQuestion 契约：{reason}",
            status=422,
            details={"field": field, "reason": reason},
        )

    if not isinstance(question, Mapping):
        raise _bad("question 必须是 object")
    extra = set(question.keys()) - _QUESTION_KEYS
    if extra:
        raise _bad(f"未知字段 {sorted(extra)}")
    missing = [k for k in ("question_id", "type", "instructions", "candidates") if k not in question]
    if missing:
        raise _bad(f"缺少必填字段 {missing}")
    qid = question.get("question_id")
    if not isinstance(qid, str) or not qid:
        raise _bad("question_id 必须为非空字符串")
    qtype = question.get("type")
    if qtype not in _QUESTION_TYPES:
        raise _bad(f"type 必须是 choice/score/noul 之一（收到 {qtype!r}）")
    instructions = question.get("instructions")
    if not isinstance(instructions, str) or not instructions:
        raise _bad("instructions 必须为非空字符串")
    if len(instructions) > MAX_INSTRUCTIONS_LENGTH:
        raise _bad("instructions 长度超过 4000")
    candidates = question.get("candidates")
    if not isinstance(candidates, list) or not (2 <= len(candidates) <= _MAX_CANDIDATES):
        raise _bad("candidates 数量必须在 2..64")
    seen: set[str] = set()
    normalized: list[dict[str, str]] = []
    for idx, cand in enumerate(candidates):
        if not isinstance(cand, Mapping):
            raise _bad(f"candidates[{idx}] 必须是 object")
        c_extra = set(cand.keys()) - _CANDIDATE_KEYS
        if c_extra:
            raise _bad(f"candidates[{idx}] 未知字段 {sorted(c_extra)}")
        value = cand.get("value")
        description = cand.get("description")
        if not isinstance(value, str) or not value:
            raise _bad(f"candidates[{idx}].value 必须为非空字符串")
        if not isinstance(description, str):
            raise _bad(f"candidates[{idx}].description 必须为字符串")
        if value in seen:
            raise _bad(f"候选短语重复：{value}")
        seen.add(value)
        normalized.append({"value": value, "description": description})
    if qtype == "noul" and seen != {"yes", "no"}:
        raise _bad("noul 候选必须恰为 yes / no")
    out = copy.deepcopy(dict(question))
    out["candidates"] = normalized
    return out


def _default_candidate_block(candidates: Sequence[Mapping[str, str]]) -> str:
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    lines: list[str] = []
    for idx, cand in enumerate(candidates):
        letter = letters[idx] if idx < len(letters) else f"C{idx}"
        lines.append(f"{letter}. {cand['value']}")
    return "\n".join(lines)


def build_jev_question(
    question: Mapping[str, Any],
    observation_text: str,
    *,
    prompt_contracts: Mapping[str, str] | None = None,
    candidate_block: str | None = None,
) -> dict[str, Any]:
    """展开 instructions 占位符并追加 `[观测]` 段；非法输入抛 422。"""
    checked = validate_jev_question(question)
    if not isinstance(observation_text, str) or not observation_text.strip():
        raise JevError(
            "motivation_event_invalid",
            "observation_text 必须为非空字符串",
            status=422,
            details={"field": "observation_text", "reason": "empty_observation"},
        )
    contracts = dict(prompt_contracts or {})
    block = candidate_block if candidate_block is not None else _default_candidate_block(
        checked["candidates"]
    )
    instructions = checked["instructions"]
    instructions = instructions.replace("{candidate_block}", block)
    for key in ("choice", "noul", "score"):
        instructions = instructions.replace(
            "{output_contract_" + key + "}", contracts.get(key, "")
        )
    instructions = instructions.rstrip() + "\n" + OBSERVATION_MARKER + "\n" + observation_text.strip()
    if len(instructions) > MAX_INSTRUCTIONS_LENGTH:
        raise JevError(
            "motivation_event_invalid",
            "instructions 展开后长度超过 4000",
            status=422,
            details={"field": "instructions", "reason": "instructions_too_long"},
        )
    checked["instructions"] = instructions
    return checked


def extract_observation(question: Mapping[str, Any]) -> str:
    """从 instructions 提取最后一个 `[观测]` 标记后的文本；缺失抛 503。"""
    instructions = str(question.get("instructions") or "")
    idx = instructions.rfind(OBSERVATION_MARKER)
    if idx < 0:
        raise JevError(
            "jev_unavailable",
            "缺少 [观测] 文本，评价器无法判定",
            status=503,
            details={"reason": "observation_missing"},
        )
    observation = instructions[idx + len(OBSERVATION_MARKER) :].strip()
    if not observation:
        raise JevError(
            "jev_unavailable",
            "观测文本为空，评价器无法判定",
            status=503,
            details={"reason": "observation_missing"},
        )
    return observation


# --------------------------------------------------------------------------
# 概率与结果构造
# --------------------------------------------------------------------------
def _softmax(logits: Sequence[float]) -> list[float]:
    if not logits:
        return []
    peak = max(logits)
    exps = [math.exp(float(x) - peak) for x in logits]
    total = sum(exps)
    if total <= 0.0 or not math.isfinite(total):
        return []
    return [x / total for x in exps]


def _decay_prior(count: int) -> list[float]:
    """确定性规范序衰减先验（用于内部不变量失败的 fallback，避免均匀伪造）。"""
    raw = [1.0 / (idx + 1) for idx in range(count)]
    total = sum(raw)
    return [x / total for x in raw]


def expected_score(probabilities: Sequence[float]) -> float:
    """score 型期望分：Σ(k·p_k) 用 Decimal ROUND_HALF_UP 保留 6 位。"""
    raw = sum(idx * float(p) for idx, p in enumerate(probabilities))
    value = Decimal(str(raw)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    return float(value)


def _base_result(question_id: str, qtype: str, clock: Callable[[], float], started: float) -> dict[str, Any]:
    elapsed = max(0.0, round((float(clock()) - float(started)) * 1000.0, 3))
    return {
        "question_id": question_id,
        "type": qtype,
        "temperature": 1.0,
        "model_revision": MODEL_REVISION,
        "head_version": HEAD_VERSION,
        "prompt_version": PROMPT_VERSION,
        "calibration_version": None,
        "elapsed_ms": elapsed,
        "degraded": False,
        "probabilities_source": "rule",
    }


def _degraded_result(
    question: Mapping[str, Any],
    reason: str,
    clock: Callable[[], float],
    started: float,
) -> dict[str, Any]:
    """内部不变量失败 / 文本替代句的降级结果（D-15 内部层，200 + degraded=true）。"""
    qid = str(question.get("question_id") or "")
    qtype = str(question.get("type") or "choice")
    candidates = list(question.get("candidates") or [])
    values = [str(c.get("value")) for c in candidates]
    probs = _decay_prior(len(values))
    prob_map = {val: probs[idx] for idx, val in enumerate(values)}
    result = _base_result(qid, qtype, clock, started)
    result["probabilities"] = prob_map
    result["degraded"] = True
    result.setdefault("degraded_reason", reason if reason else "schema_mismatch")
    result["probabilities_source"] = "fallback"
    if qtype == "noul":
        p_yes = float(prob_map.get("yes", 0.0))
        p_no = float(prob_map.get("no", 0.0))
        result["choice"] = "yes" if p_yes > p_no else "no"
    elif qtype == "score":
        result["score_expected"] = expected_score(probs)
    else:
        best = max(range(len(probs)), key=lambda idx: (probs[idx], -idx)) if probs else 0
        result["choice"] = values[best] if values else ""
    result["confidence"] = 0.0
    return result


def _check_forbidden_keys(payload: Any, forbidden: frozenset[str], path: str = "") -> None:
    if not forbidden:
        return
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            if str(key) in forbidden:
                raise JevError(
                    "jev_invalid_output",
                    f"受限评价出现禁止键：{path + str(key)}",
                    status=200,
                    details={"field": path + str(key), "reason": "forbidden_key"},
                )
            _check_forbidden_keys(value, forbidden, path + str(key) + ".")


def _validate_result_invariants(
    result: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
    tolerance: float,
) -> None:
    values = [str(c["value"]) for c in candidates]

    def _invalid(message: str, reason: str) -> JevError:
        return JevError(
            "jev_invalid_output", message, status=200, details={"reason": reason}
        )

    prob_map = result.get("probabilities")
    if not isinstance(prob_map, Mapping):
        raise _invalid("probabilities 缺失", "schema_mismatch")
    if set(prob_map.keys()) != set(values):
        raise _invalid("概率键集合与候选短语不一致", "schema_mismatch")
    total = 0.0
    for value in values:
        p = prob_map[value]
        if not isinstance(p, (int, float)) or isinstance(p, bool) or not (0.0 <= float(p) <= 1.0):
            raise _invalid("概率越界", "out_of_range")
        total += float(p)
    if abs(total - 1.0) > float(tolerance):
        raise _invalid("概率未归一化", "out_of_range")
    extra = set(result.keys()) - _RESULT_ALLOWED_KEYS
    if extra:
        raise _invalid(f"jevResult 出现未知字段 {sorted(extra)}", "schema_mismatch")


def judge_question(
    question: Mapping[str, Any],
    *,
    vision_handle: Any = None,
    tolerance: float | None = None,
    clock: Callable[[], float] | None = None,
) -> dict[str, Any]:
    """同步核心：校验 → 取观测 → 词法打分 → jevResult（内部不变量失败转降级）。"""
    if vision_handle is not None:
        raise JevError(
            "visual_tap_unsupported",
            "规则型评价器不支持视觉证据（vision_handle）",
            status=409,
            details={"reason": "vision_tap_unsupported"},
        )
    checked = validate_jev_question(question)
    qid = str(checked["question_id"])
    if qid in IMAGE_QUESTION_IDS:
        raise JevError(
            "visual_tap_unsupported",
            f"图像题 {qid} 需要视觉证据，规则型评价器不支持",
            status=409,
            details={"reason": "vision_tap_unsupported", "question_id": qid},
        )
    observation = extract_observation(checked)
    tol = float(tolerance) if tolerance is not None else affect_config.probability_sum_tolerance()
    clk = clock or time.perf_counter
    started = float(clk())

    qtype = str(checked["type"])
    candidates = list(checked["candidates"])
    values = [str(c["value"]) for c in candidates]

    try:
        obs_feats = extract_features(observation)
        obs_vec = obs_feats.vector()
        if obs_feats.evidence:
            logits: list[float] = []
            for cand in candidates:
                text = f"{cand['value']} {cand.get('description', '')}"
                cand_feats = extract_features(text)
                score = _cosine(obs_vec, cand_feats.vector()) + OVERLAP_WEIGHT * _overlap(
                    text, observation
                )
                logits.append(SOFTMAX_SCALE * score)
        else:
            logits = [0.0 for _ in candidates]
        probs = _softmax(logits)
        if len(probs) != len(values):
            raise JevError(
                "jev_invalid_output",
                "softmax 失败",
                status=200,
                details={"reason": "out_of_range"},
            )

        if qtype == "noul":
            prob_map = {"yes": 0.0, "no": 0.0}
            for idx, value in enumerate(values):
                prob_map[value] = probs[idx]
            total = prob_map["yes"] + prob_map["no"]
            if total <= 0.0:
                raise JevError(
                    "jev_invalid_output",
                    "noul 概率和非法",
                    status=200,
                    details={"reason": "out_of_range"},
                )
            prob_map = {"yes": prob_map["yes"] / total, "no": prob_map["no"] / total}
            chosen = "yes" if prob_map["yes"] > prob_map["no"] else "no"
        else:
            prob_map = {value: probs[idx] for idx, value in enumerate(values)}
            best_idx = 0
            best_prob = probs[0]
            for idx in range(1, len(probs)):
                if probs[idx] > best_prob:
                    best_prob = probs[idx]
                    best_idx = idx
            chosen = values[best_idx]

        result = _base_result(qid, qtype, clk, started)
        result["probabilities"] = prob_map
        if qtype == "noul":
            result["choice"] = chosen
        elif qtype == "score":
            result["score_expected"] = expected_score(probs)
        else:
            result["choice"] = chosen
        result["confidence"] = _round6(obs_feats.confidence)
        _validate_result_invariants(result, candidates, tol)
        return result
    except JevError as exc:
        if exc.code == "jev_invalid_output":
            reason = (exc.details or {}).get("reason")
            if reason not in ("out_of_range", "schema_mismatch"):
                reason = "schema_mismatch"
            return _degraded_result(checked, reason, clk, started)
        raise
    except Exception:
        return _degraded_result(checked, "schema_mismatch", clk, started)


class RuleJevJudge:
    """`JevJudge` 协议的确定性规则实现（构造注入时钟与容差）。"""

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        tolerance: float | None = None,
    ) -> None:
        self._clock = clock or time.perf_counter
        self._tolerance = tolerance

    @property
    def tolerance(self) -> float:
        if self._tolerance is not None:
            return float(self._tolerance)
        return affect_config.probability_sum_tolerance()

    async def decide(
        self, question: Mapping[str, Any], *, vision_handle: Any = None
    ) -> dict[str, Any]:
        return judge_question(
            question,
            vision_handle=vision_handle,
            tolerance=self.tolerance,
            clock=self._clock,
        )


# --------------------------------------------------------------------------
# 受限 appraisal 编排
# --------------------------------------------------------------------------
def _grounded_reason(feats: Features) -> str:
    """定性说明（不含数值系数，不回显观测原文）。"""
    parts: list[str] = []
    if feats.valence > 0.15:
        parts.append("效价偏正")
    elif feats.valence < -0.15:
        parts.append("效价偏负")
    else:
        parts.append("效价无明显倾向")
    if feats.arousal >= 0.35:
        parts.append("唤醒较高")
    elif feats.arousal > 0.0:
        parts.append("唤醒偏低")
    else:
        parts.append("唤醒不明显")
    needs_hit = [need for need in NEED_IDS if feats.needs.get(need, 0.0) > 0.0]
    if needs_hit:
        parts.append("命中需要线索：" + "、".join(needs_hit))
    parts.append("规则词法评价，非模型语义评价")
    reason = "；".join(parts)
    return reason[:512]


def _build_appraisal(
    observation: str,
    tolerance: float,
) -> tuple[dict[str, Any], dict[str, float] | None]:
    feats = extract_features(observation)
    need_relevance = {need: round(feats.needs[need], 6) for need in NEED_IDS}
    if not feats.evidence:
        appraisal = {
            "need_relevance": need_relevance,
            "goal_state": "unknown",
            "goal_target": None,
            "valence": 0.0,
            "arousal": 0.0,
            "control": 0.0,
            "certainty": 0.0,
            "confidence": 0.0,
            "reason": "观测文本未命中任何情绪或需要线索，判定为 unknown（不伪造中性）",
        }
        return appraisal, None
    valence = round(feats.valence, 6)
    if valence > 0.15:
        goal_state = "facilitated"
    elif valence < -0.15:
        goal_state = "obstructed"
    else:
        goal_state = "neutral"
    appraisal = {
        "need_relevance": need_relevance,
        "goal_state": goal_state,
        "goal_target": None,
        "valence": valence,
        "arousal": round(feats.arousal, 6),
        "control": round(feats.control, 6),
        "certainty": round(feats.certainty, 6),
        "confidence": round(feats.confidence, 6),
        "reason": _grounded_reason(feats),
    }
    positive = _clamp(valence, 0.0, 1.0)
    negative = _clamp(-valence, 0.0, 1.0)
    neutral = _clamp(1.0 - positive - negative, 0.0, 1.0)
    projection = {
        "positive": round(positive, 6),
        "negative": round(negative, 6),
        "neutral": round(neutral, 6),
    }
    if abs((projection["positive"] + projection["negative"] + projection["neutral"]) - 1.0) > tolerance:
        raise JevError("jev_invalid_output", "projection 未归一化", status=200)
    return appraisal, projection


def appraise(
    observation_text: str,
    *,
    judge: RuleJevJudge | None = None,
    bank: QuestionBank | None = None,
    clock: Callable[[], float] | None = None,
    tolerance: float | None = None,
) -> dict[str, Any]:
    """24 题库编排：15 直判 + 3 文本替代句 + 6 图像题 skip；返回受限评价与投影。"""
    if not isinstance(observation_text, str) or not observation_text.strip():
        raise JevError(
            "motivation_event_invalid",
            "observation_text 必须为非空字符串",
            status=422,
            details={"field": "observation_text", "reason": "empty_observation"},
        )
    tol = float(tolerance) if tolerance is not None else (
        judge.tolerance if judge is not None else affect_config.probability_sum_tolerance()
    )
    clk = clock or (judge._clock if judge is not None else time.perf_counter)
    qbank = bank if bank is not None else load_question_bank()

    results: list[dict[str, Any]] = []
    surrogates_out: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for question in qbank.questions:
        qid = str(question.get("question_id"))
        meta = qbank.question_meta.get(qid) or {}
        requires_visual = bool(meta.get("requires_calibration")) or qid in IMAGE_QUESTION_IDS
        if requires_visual:
            fallback = meta.get("fallback") or {}
            surrogate_id = fallback.get("surrogate_question_id") if isinstance(fallback, Mapping) else None
            surrogate_raw = qbank.surrogates.get(str(surrogate_id)) if surrogate_id else None
            if fallback.get("mode") == "text_surrogate" and isinstance(surrogate_raw, Mapping):
                surrogate_q = build_jev_question(
                    surrogate_raw,
                    observation_text,
                    prompt_contracts=qbank.prompt_contracts,
                )
                judged = judge_question(surrogate_q, tolerance=tol, clock=clk)
                if not judged.get("degraded"):
                    # 替代句本身是降级口径；但若内部不变量已失败（fallback），保留其来源
                    judged["degraded"] = True
                    judged["degraded_reason"] = "schema_mismatch"
                    judged["probabilities_source"] = "rule"
                surrogates_out.append(
                    {
                        "for": qid,
                        "question_id": str(surrogate_q["question_id"]),
                        "excluded_from_24": True,
                        "result": judged,
                    }
                )
            else:
                skipped.append({"question_id": qid, "reason": "visual_evidence_absent"})
            continue
        built = build_jev_question(
            question, observation_text, prompt_contracts=qbank.prompt_contracts
        )
        results.append(judge_question(built, tolerance=tol, clock=clk))

    coverage = {
        "total": len(qbank.questions),
        "executed_direct": len(results),
        "surrogate": len(surrogates_out),
        "skipped": len(skipped),
    }
    try:
        appraisal, projection = _build_appraisal(observation_text, tol)
        _check_forbidden_keys(appraisal, qbank.forbidden_keys)
    except Exception:
        return {
            "appraisal": None,
            "projection": None,
            "jev": {
                "results": results,
                "skipped": skipped,
                "surrogates": surrogates_out,
                "coverage": coverage,
            },
            "degraded": True,
            "degraded_reason": "schema_mismatch",
        }
    return {
        "appraisal": appraisal,
        "projection": projection,
        "jev": {
            "results": results,
            "skipped": skipped,
            "surrogates": surrogates_out,
            "coverage": coverage,
        },
        "degraded": False,
    }


def appraisal_to_episode(appraisal: Mapping[str, Any]) -> dict[str, Any]:
    """把受限评价投影为 `affect_decision.decide` 可消费的 episode 形状。"""
    return {
        "valence": float(appraisal.get("valence", 0.0)),
        "arousal": float(appraisal.get("arousal", 0.0)),
        "confidence": float(appraisal.get("confidence", 0.0)),
        "speaker": "ai",
    }


__all__ = [
    "AFFECT_DIMS",
    "DEFAULT_BANK_PATH",
    "EVALUATOR_VERSION",
    "HEAD_VERSION",
    "IMAGE_QUESTION_IDS",
    "JevError",
    "MODEL_REVISION",
    "NEED_IDS",
    "PROMPT_VERSION",
    "QuestionBank",
    "RuleJevJudge",
    "appraisal_to_episode",
    "appraise",
    "build_jev_question",
    "expected_score",
    "extract_features",
    "extract_observation",
    "judge_question",
    "load_question_bank",
    "validate_jev_question",
]
