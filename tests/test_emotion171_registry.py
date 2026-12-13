"""T5 方向注册的可执行校验：12 词注册表 + 单请求裁剪 + 未标定不可注入。

被测实现：`build/motivation_v2/emotion171/register_directions.py`（不在包内，按路径装载）。

口径（写死，对齐 spec `expand-emotion-directions-171` Task 5 / AC-2 / AC-10）：
1. **slot 与目录一致**：12 个已提取词的 `dir_slot` 必须与 `catalog.json` 逐词相等；
   反向 slot 落在 `[128,256)`；`max_dirs` 三件套一律 256。
2. **旧 16 产物兼容**：旧 `pairs.json` 以 `max_dirs=16` 装载仍可解析、slot 不变；
   裁剪函数在 `max_dirs=16` 下压到 16。
3. **注册 ≠ 同时注入**：`select_for_request` 在 ≤16 方向 / ≤64 units 内裁剪。
4. **未标定不可注入**：`status=draft`（T4 未达 0.60）一律 `direction_uncalibrated`；
   未含已标定层的候选 `layer_uncalibrated`。

用法::

    $env:CX_STEER_SKIP_BUILD='1'; $env:CX_STEER_SKIP_E2E='1'; python -m pytest -q tests/test_emotion171_registry.py
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest

from cx_steer.ids import load_pairs, resolve_max_dirs

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = ROOT / "build" / "motivation_v2" / "emotion171" / "register_directions.py"
EMOTION_DIR = ROOT / "data" / "generated" / "emotion171"
CATALOG_PATH = EMOTION_DIR / "catalog.json"
LEGACY_DIR = ROOT / "data" / "generated" / "calib_qwen36"
PUBLIC_EXT_SCHEMA = ROOT / "public" / "schema" / "motivation_v2_ext.schema.json"

#: 协议上界（T1 扩槽后）
EXPECTED_MAX_DIRS = 256

#: 单请求上限（public 契约 `maxItems` + `cx_steer.compiler.MAX_UNITS`）
EXPECTED_MAX_DIRS_PER_REQUEST = 16
EXPECTED_MAX_UNITS = 64

#: T3 产出的 12 个代表词
TWELVE_WORDS = (
    "happy",
    "calm",
    "love",
    "proud",
    "hopeful",
    "nostalgic",
    "sad",
    "regret",
    "jealous",
    "angry",
    "afraid",
    "exhausted",
)


def _load_module():
    spec = importlib.util.spec_from_file_location("emotion171_register_directions", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def rd():
    """被测模块（按文件路径装载，避免把 build/ 变成包）。"""
    return _load_module()


@pytest.fixture(scope="module")
def catalog() -> dict[str, Any]:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def registration(rd, tmp_path_factory) -> dict[str, Any]:
    """在临时目录重跑一次注册（不碰仓库内产物、不写 catalog）。"""
    out = tmp_path_factory.mktemp("emotion171_registry")
    return rd.register(out_dir=out)


# --------------------------------------------------------------------------
# 1. slot 与目录一致 / max_dirs=256
# --------------------------------------------------------------------------
def test_registered_slots_match_catalog(registration, catalog):
    """12 词的注册 slot 必须与目录 `dir_slot` 逐词一致。"""
    by_id = {row["dir_id"]: int(row["dir_slot"]) for row in catalog["directions"]}
    positive = registration["slots"]["positive"]
    assert set(positive) == set(TWELVE_WORDS)
    for word in TWELVE_WORDS:
        assert positive[word] == by_id[word], f"{word}: 注册 {positive[word]} != 目录 {by_id[word]}"

    negative = registration["slots"]["negative"]
    assert set(negative) == set(TWELVE_WORDS)
    assert all(128 <= slot < EXPECTED_MAX_DIRS for slot in negative.values())
    assert not set(positive.values()) & set(negative.values())


def test_max_dirs_is_256_everywhere(registration, catalog):
    """pairs / steer_vectors / presets / catalog 的 max_dirs 必须都是 256。"""
    out = Path(registration["outputs"]["pairs"]).parent
    for name in ("pairs.json", "steer_vectors.json", "presets.json"):
        doc = json.loads((out / name).read_text(encoding="utf-8"))
        assert doc["max_dirs"] == EXPECTED_MAX_DIRS, name
    assert catalog["max_dirs"] == EXPECTED_MAX_DIRS

    registry = load_pairs(json.loads((out / "pairs.json").read_text(encoding="utf-8")))
    assert registry.max_dirs == EXPECTED_MAX_DIRS
    assert len(registry.pairs) == len(TWELVE_WORDS)
    assert len(registry.slots) == 2 * len(TWELVE_WORDS)

    # `dir_registry_sha256` 可复算：两次注册逐字相同
    assert registration["registry"]["dir_registry_sha256"]
    again = _load_module().register(out_dir=out)
    assert again["registry"]["dir_registry_sha256"] == registration["registry"]["dir_registry_sha256"]


def test_steer_vectors_only_carry_calibrated_layer(registration):
    """方向表只含 layer 20，正/负两侧互为取负；并显式标记不可直接喂引擎。"""
    out = Path(registration["outputs"]["steer_vectors"])
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["engine_loadable"] is False
    assert doc["layers_present"] == [20]
    assert doc["residual_norm_typical"] == pytest.approx(3.7017)
    positive = registration["slots"]["positive"]
    negative = registration["slots"]["negative"]
    for word in TWELVE_WORDS:
        pos = doc["directions"][str(positive[word])]
        neg = doc["directions"][str(negative[word])]
        assert list(pos) == ["20"] and list(neg) == ["20"]
        assert len(pos["20"]) == 2048
        assert pos["20"] == [-value for value in neg["20"]]


# --------------------------------------------------------------------------
# 2. 旧 16 产物兼容
# --------------------------------------------------------------------------
def _legacy_steer_max_dirs(path: Path) -> int:
    """只读文件头取 `max_dirs`（旧表 27 MB，避免为一次断言整文件解析）。"""
    head = path.read_text(encoding="utf-8", errors="ignore")[:4096]
    match = re.search(r'"max_dirs"\s*:\s*(\d+)', head)
    assert match is not None, f"{path} 头部没有 max_dirs"
    return int(match.group(1))


def test_legacy_16_artifacts_still_load():
    """旧标定产物（`max_dirs=16`）以 16 装载仍可解析、slot 不变；越界只会被拒。"""
    legacy_pairs = json.loads((LEGACY_DIR / "pairs.json").read_text(encoding="utf-8"))
    registry = load_pairs(legacy_pairs, max_dirs=16)
    assert registry.max_dirs == 16
    assert registry.slot("valence_pos") == 3
    assert registry.slot("calm_neg") == 11

    legacy_vectors = LEGACY_DIR / "steer_vectors.json"
    assert _legacy_steer_max_dirs(legacy_vectors) == 16
    assert resolve_max_dirs({"max_dirs": _legacy_steer_max_dirs(legacy_vectors)}) == 16


def test_selection_respects_declared_16_cap(rd):
    """请求侧声明 16 时，裁剪最多给 16 个方向（旧产物口径）。"""
    candidates = [
        {"dir_id": f"d{index:02d}", "weight": 1.0, "status": "calibrated", "layers": [20]}
        for index in range(20)
    ]
    result = rd.select_for_request(candidates, max_units=64, max_dirs=16)
    assert result["dir_count"] == 16
    assert result["units"] == 16
    assert {item["reason"] for item in result["rejected"]} == {"max_dirs"}


# --------------------------------------------------------------------------
# 3. 单请求裁剪不超 64 units
# --------------------------------------------------------------------------
def test_selection_never_exceeds_64_units(rd):
    """20 方向 × 39 层（单侧 1 unit/层）→ 必须被 64 units 截断。"""
    candidates = [
        {"dir_id": f"d{index:02d}", "weight": 1.0 - index * 0.01, "status": "calibrated",
         "layers": list(range(1, 20))}
        for index in range(20)
    ]
    result = rd.select_for_request(candidates, max_units=64, calibrated_layers=range(1, 20))
    assert result["units"] <= 64
    assert result["dir_count"] <= 16
    assert result["units"] == 64
    # 19 层/方向 → 前 3 个方向吃满 57，第 4 个只剩 7 层
    assert [len(item["layers"]) for item in result["selected"]] == [19, 19, 19, 7]
    assert result["truncated"] is True


def test_selection_counts_independent_pairs_double(rd):
    """`mode=independent` 每层编译 2 unit（A + derived B），预算按 2 计。"""
    candidates = [
        {"dir_id": f"i{index}", "weight": 1.0, "status": "calibrated", "mode": "independent",
         "layers": list(range(1, 40))}
        for index in range(3)
    ]
    result = rd.select_for_request(candidates, max_units=64, calibrated_layers=range(1, 40))
    assert result["units"] == 64
    assert len(result["selected"]) == 1
    assert len(result["selected"][0]["layers"]) == 32


def test_selection_order_is_deterministic(rd):
    """同权重按 dir_id 升序；高权重先取。"""
    candidates = [
        {"dir_id": "bravo", "weight": 0.5, "status": "calibrated", "layers": [20]},
        {"dir_id": "alpha", "weight": 0.5, "status": "calibrated", "layers": [20]},
        {"dir_id": "zulu", "weight": 0.9, "status": "calibrated", "layers": [20]},
    ]
    ordered = [item["dir_id"] for item in rd.select_for_request(candidates)["selected"]]
    assert ordered == ["zulu", "alpha", "bravo"]


# --------------------------------------------------------------------------
# 4. 未标定状态不可注入
# --------------------------------------------------------------------------
def test_uncalibrated_candidates_are_rejected(rd):
    """`status=draft` 一律 `direction_uncalibrated`；未含已标定层 → `layer_uncalibrated`。"""
    candidates = [
        {"dir_id": "happy", "weight": 1.0, "status": "draft", "layers": [20]},
        {"dir_id": "calm", "weight": 1.0, "status": "calibrated", "layers": [21]},
        {"dir_id": "love", "weight": 1.0, "status": "calibrated", "layers": [20]},
    ]
    result = rd.select_for_request(candidates)
    assert [item["dir_id"] for item in result["selected"]] == ["love"]
    reasons = {item["dir_id"]: item["reason"] for item in result["rejected"]}
    assert reasons == {"happy": "direction_uncalibrated", "calm": "layer_uncalibrated"}


def test_registration_stays_draft_until_t4_gate(registration):
    """T4 最佳轮 0.4583 < 0.60 → 12 词全部 draft、injectable=0、catalog 未被改写。"""
    gate = registration["calibration"]
    assert gate["verify_pass"] is True
    assert gate["t4_best_accuracy"] == pytest.approx(0.4583)
    assert gate["t4_pass"] is False
    assert gate["promotion_applied"] is False
    assert registration["status"] == "draft"
    assert registration["injectable_directions"] == 0
    assert sorted(registration["uncalibrated_directions"]) == sorted(TWELVE_WORDS)

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    assert {row["status"] for row in catalog["directions"]} == {"draft"}

    calibration_doc = json.loads(
        Path(registration["outputs"]["calibration"]).read_text(encoding="utf-8")
    )
    assert all(row["injectable"] is False for row in calibration_doc["directions"])
    assert {row["reason"] for row in calibration_doc["directions"]} == {"t4_accuracy_below_0.6"}


def test_promotion_is_refused_without_evidence(rd, tmp_path):
    """门槛未通过时 `--promote` 不得写 catalog（字节不变）。"""
    catalog_before = CATALOG_PATH.read_bytes()
    registration = rd.register(out_dir=tmp_path, promote=True)
    assert registration["calibration"]["promotion_applied"] is False
    assert CATALOG_PATH.read_bytes() == catalog_before


# --------------------------------------------------------------------------
# 5. 上限口径来自契约与编译器常量
# --------------------------------------------------------------------------
def test_request_budget_matches_contracts(rd):
    """16 来自 public `directionSelection.maxItems`；64 来自 `cx_steer.compiler.MAX_UNITS`。"""
    schema = json.loads(PUBLIC_EXT_SCHEMA.read_text(encoding="utf-8"))
    max_items = schema["definitions"]["directionSelection"]["properties"]["directions"]["maxItems"]
    assert max_items == EXPECTED_MAX_DIRS_PER_REQUEST == rd.MAX_DIRS_PER_REQUEST

    from cx_steer.compiler import MAX_UNITS

    assert MAX_UNITS == EXPECTED_MAX_UNITS == rd.MAX_UNITS
    assert rd.max_dirs_per_request_from_schema() == EXPECTED_MAX_DIRS_PER_REQUEST
