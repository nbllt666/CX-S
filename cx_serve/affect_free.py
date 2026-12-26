"""自由判定（free）的情绪结果映射层：`jevResult.type="free"` → 可校验对象 → 可注入坐标。

口径来源（只读）：
- `.trae/specs/implement-motivation-affect-engine/contracts/core/motivation_v2.schema.json`
  的 `definitions.jevResult`（契约版本 1.1.0-free）：`type` 新增 `free`，自由判定要求
  `emotion_word` / `valence` / `arousal` / `confidence` / `confidence_source`，
  `probabilities` 在 free 下**仅作参考分布、不要求归一**；
- `data/generated/emotion171/catalog.json`：106 词情绪目录（`dir_id` / `label_zh` /
  `valence` / `arousal` / `vector_ref`），**只读输入**，本模块不改写；
- `cx_serve/affect_decision.py`：受限判定（固定候选最近邻）的现行实现。本模块**不替换**
  它，只承接自由判定这一条新路径。

做什么：
1. :func:`parse_free_judgement` —— 把模型原始 payload 严格解析为冻结的
   :class:`FreeJudgement`；非法即抛 :class:`FreeFormatError`。
2. :func:`resolve_catalog` —— 先按词面精确命中目录，未命中才按自评坐标取最近 3 个候选，
   并给出「是否可注入」的判定。
3. :func:`blend_with_needs` —— 自由判定坐标与 needs 派生坐标的加权融合。

不做什么：
- 不读文件、不发网络、不读 wall clock；目录由调用方注入（纯函数，同输入逐字段相同）。
- 不拼装 `intent`、不调用 `decide()`、不碰 A10 / binding / 端点装配；本模块只产出
  自由判定对象与目录解析结论。
- 不做模型调用与提示词管理，也不改 `catalog.json`。

降级口径（写死，禁止静默补全）：
- 词为空 / 超 24 字符 → `invalid_word`；坐标或置信度越界 / 非有限值 → `out_of_range`；
  `confidence_source` 不在枚举内 → `bad_confidence_source`；载体不是映射或字段类型不符 →
  `schema_mismatch`。**任何不合法一律抛出**，不得补 0、不得补均匀分布。
- 唯一的自动降级是 `rationale` 超 200 字符：截断并置 `degraded=True` +
  `degraded_reason="rationale_truncated"`（截断不改变判定语义）。
- 目录外词（含近义但目录里没有的词）`injectable` 恒为 `False` 且 `reason="catalog_miss"`：
  最近邻只作为候选供人审阅，**不许硬套方向**去注入。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------
#: 自由判定矩阵版本（写入审计/回放锚点，与目录版本正交）
FREE_MATRIX_VERSION = "free-v1"

#: 情绪词长度上限（与契约 `emotion_word.maxLength` 同口径）
MAX_WORD_LENGTH = 24

#: 理由长度上限（与契约 `rationale.maxLength` 同口径）
MAX_RATIONALE_LENGTH = 200

#: 未命中时返回的候选个数
NEAREST_CANDIDATES = 3

#: 置信度来源枚举（与契约 `confidence_source.enum` 同口径）
CONFIDENCE_SOURCES: tuple[str, ...] = ("self_report", "heuristic")

#: 词面匹配时可选的别名字段名（目录若提供则一并参与精确匹配）
ALIAS_KEYS: tuple[str, ...] = ("aliases", "alias")

#: `FreeFormatError.kind` 的合法取值
ERROR_KINDS: tuple[str, ...] = (
    "invalid_word",
    "out_of_range",
    "bad_confidence_source",
    "schema_mismatch",
)


class FreeFormatError(ValueError):
    """自由判定 payload 不合法（纯逻辑层错误，不映射为服务错误码）。

    Attributes:
        kind: 错误分类，取值见 :data:`ERROR_KINDS`（`invalid_word` / `out_of_range` /
            `bad_confidence_source` / `schema_mismatch`）。
        details: 审计用明细（不含原文正文，只记字段名与越界值）。
    """

    def __init__(self, kind: str, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        if kind not in ERROR_KINDS:
            raise ValueError(f"未知的 FreeFormatError.kind: {kind!r}，可选 {list(ERROR_KINDS)}")
        self.kind = str(kind)
        self.details: dict[str, Any] = dict(details or {})


@dataclass(frozen=True)
class FreeJudgement:
    """一条已校验的自由判定（`jevResult.type="free"` 的语义内核）。

    Attributes:
        emotion_word: 模型自由产出的情绪词（已去首尾空白，1–24 字符）。
        valence: 自评效价，取值域 [-1, 1]。
        arousal: 自评唤醒度，取值域 [0, 1]。
        confidence: 置信度，取值域 [0, 1]。
        confidence_source: `self_report`（模型自评）或 `heuristic`（外部规则推算）。
        catalog_id: 落回目录时的 `dir_id`；`None` 表示未命中目录。
        rationale: 判级理由（≤200 字符；超长已截断）。
        degraded: 是否发生过降级（当前唯一来源是理由截断）。
        degraded_reason: 降级原因（`rationale_truncated` 或 `None`）。
    """

    emotion_word: str
    valence: float
    arousal: float
    confidence: float
    confidence_source: str
    catalog_id: str | None
    rationale: str = ""
    degraded: bool = False
    degraded_reason: str | None = None


# --------------------------------------------------------------------------
# 解析
# --------------------------------------------------------------------------
def parse_free_judgement(payload: Mapping[str, Any]) -> FreeJudgement:
    """把模型原始 payload 严格解析为 :class:`FreeJudgement`（不做任何静默补全）。

    Args:
        payload: `jevResult.type="free"` 的对象。允许携带 `question_id` / `type` /
            `model_revision` / `prompt_version` / `elapsed_ms` 等信封字段（原样忽略），
            也允许携带 `probabilities`（仅校验形态，不作归一要求、不入返回值）。

    Returns:
        `FreeJudgement`：字段逐项保真，`rationale` 超 200 字符时截断并置降级标记。

    Raises:
        FreeFormatError: `invalid_word`（词为空 / 超长 / 非字符串）、`out_of_range`
            （valence / arousal / confidence 越界或非有限）、`bad_confidence_source`
            （来源不在枚举内）、`schema_mismatch`（载体或 `catalog_id` / `rationale` /
            `probabilities` 类型不符）。
    """
    if not isinstance(payload, Mapping):
        raise FreeFormatError(
            "schema_mismatch",
            f"自由判定载体必须是映射，实际 {type(payload).__name__}",
        )

    word = payload.get("emotion_word")
    if not isinstance(word, str):
        raise FreeFormatError(
            "invalid_word",
            f"emotion_word 必须是字符串，实际 {type(word).__name__}",
            details={"field": "emotion_word"},
        )
    word = word.strip()
    if not word:
        raise FreeFormatError(
            "invalid_word", "emotion_word 不得为空（含全空白）", details={"field": "emotion_word"}
        )
    if len(word) > MAX_WORD_LENGTH:
        raise FreeFormatError(
            "invalid_word",
            f"emotion_word 长度 {len(word)} 超过上限 {MAX_WORD_LENGTH}",
            details={"field": "emotion_word", "length": len(word), "max": MAX_WORD_LENGTH},
        )

    valence = _bounded_number(payload.get("valence"), "valence", -1.0, 1.0)
    arousal = _bounded_number(payload.get("arousal"), "arousal", 0.0, 1.0)
    confidence = _bounded_number(payload.get("confidence"), "confidence", 0.0, 1.0)

    source = payload.get("confidence_source")
    if not isinstance(source, str) or source not in CONFIDENCE_SOURCES:
        raise FreeFormatError(
            "bad_confidence_source",
            f"confidence_source 必须是 {list(CONFIDENCE_SOURCES)} 之一，实际 {source!r}",
            details={"field": "confidence_source", "value": source},
        )

    catalog_id = payload.get("catalog_id")
    if catalog_id is not None and not isinstance(catalog_id, str):
        raise FreeFormatError(
            "schema_mismatch",
            f"catalog_id 必须是字符串或 null，实际 {type(catalog_id).__name__}",
            details={"field": "catalog_id"},
        )

    rationale_raw = payload.get("rationale", "")
    if rationale_raw is None:
        rationale_raw = ""
    if not isinstance(rationale_raw, str):
        raise FreeFormatError(
            "schema_mismatch",
            f"rationale 必须是字符串，实际 {type(rationale_raw).__name__}",
            details={"field": "rationale"},
        )

    # free 下的 probabilities 仅作参考分布：只校验形态，不要求归一、不参与判定
    if "probabilities" in payload:
        reference = payload["probabilities"]
        if not isinstance(reference, Mapping):
            raise FreeFormatError(
                "schema_mismatch",
                f"probabilities 必须是映射，实际 {type(reference).__name__}",
                details={"field": "probabilities"},
            )
        for key, value in reference.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise FreeFormatError(
                    "schema_mismatch",
                    f"probabilities[{key!r}] 必须是数值",
                    details={"field": "probabilities", "key": str(key)},
                )

    degraded = False
    degraded_reason: str | None = None
    rationale = rationale_raw
    if len(rationale) > MAX_RATIONALE_LENGTH:
        rationale = rationale[:MAX_RATIONALE_LENGTH]
        degraded = True
        degraded_reason = "rationale_truncated"

    return FreeJudgement(
        emotion_word=word,
        valence=valence,
        arousal=arousal,
        confidence=confidence,
        confidence_source=source,
        catalog_id=catalog_id,
        rationale=rationale,
        degraded=degraded,
        degraded_reason=degraded_reason,
    )


def _bounded_number(value: Any, label: str, lo: float, hi: float) -> float:
    """取有限实数并校验值域（`bool` / 非数值 / NaN / Inf / 越界一律 `out_of_range`）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FreeFormatError(
            "out_of_range",
            f"{label} 必须是数值，实际 {value!r}",
            details={"field": label, "value": repr(value)},
        )
    number = float(value)
    if not math.isfinite(number):
        raise FreeFormatError(
            "out_of_range",
            f"{label} 必须是有限值，实际 {value!r}",
            details={"field": label, "value": repr(value)},
        )
    if not lo <= number <= hi:
        raise FreeFormatError(
            "out_of_range",
            f"{label}={number} 越界 [{lo}, {hi}]",
            details={"field": label, "value": number, "min": lo, "max": hi},
        )
    return number


# --------------------------------------------------------------------------
# 目录解析
# --------------------------------------------------------------------------
def resolve_catalog(
    catalog: Sequence[Mapping[str, Any]],
    judgement: FreeJudgement,
) -> dict[str, Any]:
    """把自由判定落回情绪目录（纯函数，目录由调用方注入）。

    匹配策略写死两级，不混用：
    1. **精确**：按 `label_zh` / `dir_id` / 别名（`aliases` / `alias`，若目录提供）
       逐项比对，忽略大小写与首尾空白；命中即 `matched_by="exact"`。
    2. **最近邻**：未命中时按 `(valence, arousal)` 欧氏距离取最近
       :data:`NEAREST_CANDIDATES` 个候选，`matched_by="nearest"`。

    Args:
        catalog: 目录行序列（`catalog.json` 的 `directions`），只读。
        judgement: 已校验的自由判定。

    Returns:
        `{catalog_id, matched_by, injectable, candidates, reason}`：

        - 精确命中：`catalog_id` 为该行 `dir_id`，`injectable = bool(vector_ref)`，
          `reason = None`；
        - 未命中：`catalog_id = None`，`matched_by = "nearest"`，`injectable = False`
          （**目录外词不许硬套方向**），`reason = "catalog_miss"`；
        - `candidates` 每项含 `dir_id` / `label_zh` / `category` / `valence` /
          `arousal` / `distance` / `vector_ref`。
    """
    rows = [row for row in catalog if isinstance(row, Mapping)]
    index = _exact_index(rows)
    hit = index.get(_normalize(judgement.emotion_word))

    if hit is not None:
        dir_id = str(hit.get("dir_id") or "")
        return {
            "catalog_id": dir_id or None,
            "matched_by": "exact",
            "injectable": bool(hit.get("vector_ref")),
            "candidates": [_candidate(hit, 0.0)],
            "reason": None,
        }

    ranked = sorted(
        (
            (_distance(judgement, row), position, row)
            for position, row in enumerate(rows)
            if _has_coordinates(row)
        ),
        key=lambda item: (item[0], item[1]),
    )
    candidates = [_candidate(row, distance) for distance, _, row in ranked[:NEAREST_CANDIDATES]]
    return {
        "catalog_id": None,
        "matched_by": "nearest",
        "injectable": False,
        "candidates": candidates,
        "reason": "catalog_miss",
    }


def _normalize(value: Any) -> str:
    """词面归一：转字符串、去首尾空白、忽略大小写。"""
    return str(value).strip().lower()


def _exact_index(rows: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """构造 `{归一化词面: 目录行}`（`label_zh` 优先，其次 `dir_id`，再次别名，先到先得）。"""
    index: dict[str, Mapping[str, Any]] = {}
    for key_name in ("label_zh", "dir_id"):
        for row in rows:
            key = row.get(key_name)
            if key is None:
                continue
            normalized = _normalize(key)
            if normalized and normalized not in index:
                index[normalized] = row
    for row in rows:
        for alias_key in ALIAS_KEYS:
            aliases = row.get(alias_key)
            if isinstance(aliases, str):
                aliases = [aliases]
            if not isinstance(aliases, (list, tuple)):
                continue
            for alias in aliases:
                normalized = _normalize(alias)
                if normalized and normalized not in index:
                    index[normalized] = row
    return index


def _has_coordinates(row: Mapping[str, Any]) -> bool:
    """目录行是否带可用于距离计算的 `(valence, arousal)`。"""
    return _finite(row.get("valence")) is not None and _finite(row.get("arousal")) is not None


def _finite(value: Any) -> float | None:
    """取有限实数（非数值 / 布尔 / NaN / Inf 返回 None）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _distance(judgement: FreeJudgement, row: Mapping[str, Any]) -> float:
    """自评坐标与目录行的欧氏距离（`(valence, arousal)` 二维）。"""
    return math.hypot(
        judgement.valence - float(row["valence"]),
        judgement.arousal - float(row["arousal"]),
    )


def _candidate(row: Mapping[str, Any], distance: float) -> dict[str, Any]:
    """目录行 → 候选条目（只含判级需要的字段，`distance` 定量保留）。"""
    return {
        "dir_id": str(row.get("dir_id") or ""),
        "label_zh": str(row.get("label_zh") or ""),
        "category": str(row.get("category") or ""),
        "valence": float(row["valence"]),
        "arousal": float(row["arousal"]),
        "distance": round(distance, 6),
        "vector_ref": row.get("vector_ref"),
    }


# --------------------------------------------------------------------------
# 坐标融合
# --------------------------------------------------------------------------
def blend_with_needs(
    judgement: FreeJudgement,
    needs_valence: float,
    needs_arousal: float,
    weight: float = 0.7,
) -> tuple[float, float]:
    """自由判定坐标与 needs 派生坐标的加权融合（纯函数）。

    语义：`weight` 是**自由判定的权重**，`0` 退化为纯 needs，`1` 退化为纯判定；
    越界值夹到 `[0, 1]`（不抛错：融合是表达层，不是契约校验点）。结果两个分量
    分别夹回 `[-1, 1]` 与 `[0, 1]`。

    Args:
        judgement: 已校验的自由判定。
        needs_valence: needs 通道推出的效价。
        needs_arousal: needs 通道推出的唤醒度。
        weight: 自由判定权重，缺省 0.7。

    Returns:
        `(valence, arousal)` 加权后的坐标。
    """
    share = _clamp(weight, 0.0, 1.0)
    needs_v = float(needs_valence)
    needs_a = float(needs_arousal)
    valence = _clamp(share * judgement.valence + (1.0 - share) * needs_v, -1.0, 1.0)
    arousal = _clamp(share * judgement.arousal + (1.0 - share) * needs_a, 0.0, 1.0)
    return valence, arousal


def _clamp(value: float, lo: float, hi: float) -> float:
    """收拢到 `[lo, hi]`（非有限值取 `lo`，避免 NaN 静默穿透）。"""
    number = _finite(value)
    if number is None:
        return float(lo)
    return max(float(lo), min(float(hi), number))


__all__ = [
    "CONFIDENCE_SOURCES",
    "ERROR_KINDS",
    "FREE_MATRIX_VERSION",
    "FreeFormatError",
    "FreeJudgement",
    "MAX_RATIONALE_LENGTH",
    "MAX_WORD_LENGTH",
    "NEAREST_CANDIDATES",
    "blend_with_needs",
    "parse_free_judgement",
    "resolve_catalog",
]
