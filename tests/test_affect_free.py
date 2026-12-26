"""自由判定（free）映射层 `cx_serve.affect_free` 的单元测试。

覆盖 `.trae/specs/implement-motivation-affect-engine/contracts/core/motivation_v2.schema.json`
的 `definitions.jevResult`（契约版本 1.1.0-free）在 CX-S 侧的落地口径：

| 组 | 用例 |
|---|---|
| 解析保真 | 合法 free payload 逐字段解析成功 |
| 严格拒绝 | 词为空 / 超 24 字 → `invalid_word`；坐标越界 → `out_of_range`；来源非法 → `bad_confidence_source` |
| 理由截断 | `rationale` 超 200 字 → 截断并置 `degraded=True` + `rationale_truncated` |
| 目录精确命中 | 有 `vector_ref` → `injectable=True`；无 `vector_ref` → `injectable=False` |
| 目录未命中 | `matched_by="nearest"` + `injectable=False` + `reason="catalog_miss"` |
| 坐标融合 | `weight=0` 退化为 needs、`weight=1` 退化为判定、越界被夹 |
| 契约一致性 | free payload 通过 schema 的 `#/definitions/jevResult`；choice 仍强制 `probabilities` |
| 真实目录 | `data/generated/emotion171/catalog.json` 的「开心」精确命中与目录外词未命中 |

口径说明（实测得出，非假设）：`catalog.json` 中**已存在**「委屈」（`dir_id=aggrieved`，
`dir_slot=57`），故不能拿它当未命中样本；本文件改用确实不在目录里的「心酸」验证
`catalog_miss`。测试不依赖 GPU / 引擎 / 网络，可独立运行：

    C:\\Python314\\python.exe -m pytest tests/test_affect_free.py -q
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cx_serve.affect_free import (
    FREE_MATRIX_VERSION,
    FreeFormatError,
    FreeJudgement,
    blend_with_needs,
    parse_free_judgement,
    resolve_catalog,
)

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "data" / "generated" / "emotion171" / "catalog.json"
SPEC_SCHEMA_PATH = (
    ROOT
    / ".trae"
    / "specs"
    / "implement-motivation-affect-engine"
    / "contracts"
    / "core"
    / "motivation_v2.schema.json"
)

#: 目录精确命中的中文词（真实目录中 `dir_id=happy`，且带 `vector_ref`）
HIT_WORD_WITH_VECTOR = "开心"

#: 目录精确命中但不带 `vector_ref` 的词（`dir_id=joyful`）
HIT_WORD_WITHOUT_VECTOR = "快乐"

#: 目录外词（真实目录里没有「心酸」）
MISS_WORD = "心酸"

#: 内存目录（解析逻辑与真实目录解耦，避免测试被目录变更绑死）
MEMORY_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "dir_id": "calm",
        "label_zh": "平静",
        "category": "平静",
        "valence": 0.45,
        "arousal": 0.15,
        "vector_ref": "directions_12.npz#calm",
        "aliases": ["祥和"],
    },
    {
        "dir_id": "joyful",
        "label_zh": "快乐",
        "category": "高兴",
        "valence": 0.88,
        "arousal": 0.62,
        "vector_ref": None,
    },
    {
        "dir_id": "sad",
        "label_zh": "难过",
        "category": "难过",
        "valence": -0.60,
        "arousal": 0.35,
        "vector_ref": None,
    },
)


def _payload(**overrides: Any) -> dict[str, Any]:
    """构造一条合法的 free payload（信封字段与契约同形，便于顺带验证忽略行为）。"""
    payload: dict[str, Any] = {
        "question_id": "q-free-1",
        "type": "free",
        "model_revision": "rev-free-test",
        "prompt_version": "prompt-free-test",
        "elapsed_ms": 12.5,
        "emotion_word": "怅然",
        "valence": -0.2,
        "arousal": 0.3,
        "confidence": 0.6,
        "confidence_source": "self_report",
        "rationale": "主体情绪偏淡",
    }
    payload.update(overrides)
    return payload


def _judgement(**overrides: Any) -> FreeJudgement:
    """直接构造判定对象（跳过解析，用于目录/融合用例）。"""
    return parse_free_judgement(_payload(**overrides))


# --------------------------------------------------------------------------
# 解析：保真
# --------------------------------------------------------------------------
def test_parse_free_keeps_all_fields():
    """合法 free 结果解析成功且字段逐项保真。"""
    judgement = _judgement(emotion_word="  怅然  ", rationale="有点空落")

    assert judgement == FreeJudgement(
        emotion_word="怅然",
        valence=-0.2,
        arousal=0.3,
        confidence=0.6,
        confidence_source="self_report",
        catalog_id=None,
        rationale="有点空落",
    )
    assert judgement.degraded is False
    assert judgement.degraded_reason is None
    assert FREE_MATRIX_VERSION == "free-v1"


def test_parse_free_accepts_optional_fields():
    """`catalog_id` / `rationale` / `probabilities` 可选：给全也给过，且 probabilities 不要求归一。"""
    judgement = _judgement(
        catalog_id="happy",
        probabilities={"开心": 0.9, "平静": 0.7},  # 刻意不归一
    )

    assert judgement.catalog_id == "happy"
    assert judgement.degraded is False


def test_parse_free_truncates_long_rationale():
    """`rationale` 超 200 字截断并标记降级（唯一允许的自动降级）。"""
    judgement = _judgement(rationale="理" * 250)

    assert len(judgement.rationale) == 200
    assert judgement.degraded is True
    assert judgement.degraded_reason == "rationale_truncated"


# --------------------------------------------------------------------------
# 解析：严格拒绝
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("word", "reason"),
    [("", "空字符串"), ("   ", "全空白"), ("怅" * 25, "25 字超上限")],
)
def test_parse_rejects_invalid_word(word: str, reason: str):
    """词为空 / 全空白 / 超 24 字一律 `invalid_word`。"""
    with pytest.raises(FreeFormatError) as excinfo:
        _judgement(emotion_word=word)

    assert excinfo.value.kind == "invalid_word", reason


def test_parse_accepts_word_at_length_limit():
    """恰好 24 字仍合法（边界不误杀）。"""
    word = "怅" * 24

    assert _judgement(emotion_word=word).emotion_word == word


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("valence", 1.2),
        ("valence", -1.2),
        ("arousal", -0.1),
        ("arousal", 1.1),
        ("confidence", 1.5),
        ("valence", float("nan")),
    ],
)
def test_parse_rejects_out_of_range(field: str, value: float):
    """坐标 / 置信度越界或非有限值一律 `out_of_range`，不得夹值或补 0。"""
    with pytest.raises(FreeFormatError) as excinfo:
        _judgement(**{field: value})

    assert excinfo.value.kind == "out_of_range"


def test_parse_rejects_bad_confidence_source():
    """`confidence_source` 不在枚举内 → `bad_confidence_source`。"""
    with pytest.raises(FreeFormatError) as excinfo:
        _judgement(confidence_source="guess")

    assert excinfo.value.kind == "bad_confidence_source"


def test_parse_rejects_non_mapping_payload():
    """载体不是映射 → `schema_mismatch`。"""
    with pytest.raises(FreeFormatError) as excinfo:
        parse_free_judgement(["free"])  # type: ignore[arg-type]

    assert excinfo.value.kind == "schema_mismatch"


def test_parse_rejects_non_mapping_probabilities():
    """free 下 `probabilities` 可选，但给出来就必须是映射（不猜形状）。"""
    with pytest.raises(FreeFormatError) as excinfo:
        _judgement(probabilities=[0.5, 0.5])

    assert excinfo.value.kind == "schema_mismatch"


# --------------------------------------------------------------------------
# 目录解析
# --------------------------------------------------------------------------
def test_resolve_exact_hit_with_vector_is_injectable():
    """目录精确命中且有 `vector_ref` → `injectable=True`。"""
    result = resolve_catalog(MEMORY_CATALOG, _judgement(emotion_word="平静"))

    assert result["catalog_id"] == "calm"
    assert result["matched_by"] == "exact"
    assert result["injectable"] is True
    assert result["reason"] is None
    assert result["candidates"][0]["dir_id"] == "calm"
    assert result["candidates"][0]["distance"] == 0.0


def test_resolve_exact_hit_without_vector_is_not_injectable():
    """目录精确命中但无 `vector_ref` → `injectable=False`（命中 ≠ 可注入）。"""
    result = resolve_catalog(MEMORY_CATALOG, _judgement(emotion_word="快乐"))

    assert result["catalog_id"] == "joyful"
    assert result["matched_by"] == "exact"
    assert result["injectable"] is False


def test_resolve_matches_dir_id_and_alias_case_insensitively():
    """`dir_id` 与别名也参与精确匹配，忽略大小写与首尾空白。"""
    by_id = resolve_catalog(MEMORY_CATALOG, _judgement(emotion_word="  CALM "))
    by_alias = resolve_catalog(MEMORY_CATALOG, _judgement(emotion_word="祥和"))

    assert by_id["catalog_id"] == "calm"
    assert by_id["matched_by"] == "exact"
    assert by_alias["catalog_id"] == "calm"
    assert by_alias["matched_by"] == "exact"


def test_resolve_miss_falls_back_to_nearest_without_injection():
    """目录未命中 → 最近 3 个候选 + `injectable=False` + `reason="catalog_miss"`。"""
    result = resolve_catalog(MEMORY_CATALOG, _judgement(emotion_word="惆怅", valence=-0.5, arousal=0.3))

    assert result["catalog_id"] is None
    assert result["matched_by"] == "nearest"
    assert result["injectable"] is False
    assert result["reason"] == "catalog_miss"
    assert 1 <= len(result["candidates"]) <= 3
    assert result["candidates"][0]["dir_id"] == "sad"  # 距离 (-0.5, 0.3) 最近
    distances = [item["distance"] for item in result["candidates"]]
    assert distances == sorted(distances)


def test_resolve_miss_on_empty_catalog():
    """空目录不伪造命中：仍返回未命中结论 + 空候选。"""
    result = resolve_catalog((), _judgement(emotion_word="惆怅"))

    assert result["catalog_id"] is None
    assert result["matched_by"] == "nearest"
    assert result["injectable"] is False
    assert result["candidates"] == []
    assert result["reason"] == "catalog_miss"


# --------------------------------------------------------------------------
# 坐标融合
# --------------------------------------------------------------------------
def test_blend_boundaries():
    """`weight=0` 退化为 needs、`weight=1` 退化为判定、越界被夹、缺省 0.7 按加权算。"""
    judgement = _judgement(valence=0.8, arousal=0.9)

    needs_only = blend_with_needs(judgement, -0.5, 0.1, 0.0)
    free_only = blend_with_needs(judgement, -0.5, 0.1, 1.0)
    above = blend_with_needs(judgement, -0.5, 0.1, 2.0)
    below = blend_with_needs(judgement, -0.5, 0.1, -1.0)
    default = blend_with_needs(judgement, -0.5, 0.1)

    assert needs_only == pytest.approx((-0.5, 0.1))
    assert free_only == pytest.approx((0.8, 0.9))
    assert above == pytest.approx(free_only)
    assert below == pytest.approx(needs_only)
    assert default == pytest.approx((0.41, 0.66))


def test_blend_clamps_components_into_domains():
    """两个分量分别夹回 `[-1, 1]` 与 `[0, 1]`（needs 越界也不外溢）。"""
    judgement = _judgement(valence=0.9, arousal=0.95)

    valence, arousal = blend_with_needs(judgement, 2.0, -3.0, 0.0)

    assert valence == pytest.approx(1.0)
    assert arousal == pytest.approx(0.0)


# --------------------------------------------------------------------------
# 契约一致性（schema 与纯函数同口径）
# --------------------------------------------------------------------------
def test_schema_accepts_free_and_keeps_choice_restricted():
    """schema 侧：free 载荷通过 `#/definitions/jevResult`；choice 缺 `probabilities` 仍被拒。"""
    jsonschema = pytest.importorskip("jsonschema")

    schema = json.loads(SPEC_SCHEMA_PATH.read_text(encoding="utf-8"))
    definition = {**schema["definitions"]["jevResult"], "definitions": schema["definitions"]}

    jsonschema.validate(_payload(), definition)

    choice = {
        "question_id": "q-choice-1",
        "type": "choice",
        "choice": "a",
        "confidence": 0.5,
        "model_revision": "rev-1",
        "head_version": "head-1",
        "prompt_version": "prompt-1",
        "elapsed_ms": 8.0,
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(choice, definition)

    jsonschema.validate({**choice, "probabilities": {"a": 0.6, "b": 0.4}}, definition)


# --------------------------------------------------------------------------
# 真实目录（只读，不依赖引擎）
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def real_catalog() -> tuple[dict[str, Any], ...]:
    """装载真实情绪目录的 `directions`（测试内只读，不改写文件）。"""
    raw = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return tuple(raw["directions"])


def test_real_catalog_exact_hit_is_injectable(real_catalog):
    """真实目录：开心 → 精确命中 `happy`，且有 `vector_ref` 故可注入。"""
    result = resolve_catalog(real_catalog, _judgement(emotion_word=HIT_WORD_WITH_VECTOR))

    assert result["catalog_id"] == "happy"
    assert result["matched_by"] == "exact"
    assert result["injectable"] is True
    assert result["reason"] is None


def test_real_catalog_exact_hit_without_vector(real_catalog):
    """真实目录：快乐 → 精确命中 `joyful`，但无 `vector_ref`，不可注入。"""
    result = resolve_catalog(real_catalog, _judgement(emotion_word=HIT_WORD_WITHOUT_VECTOR))

    assert result["catalog_id"] == "joyful"
    assert result["matched_by"] == "exact"
    assert result["injectable"] is False


def test_real_catalog_miss_returns_catalog_miss(real_catalog):
    """真实目录：目录外词（心酸）→ 最近邻候选，但不许硬套方向。"""
    result = resolve_catalog(real_catalog, _judgement(emotion_word=MISS_WORD, valence=-0.45, arousal=0.4))

    assert result["catalog_id"] is None
    assert result["matched_by"] == "nearest"
    assert result["injectable"] is False
    assert result["reason"] == "catalog_miss"
    assert len(result["candidates"]) == 3
