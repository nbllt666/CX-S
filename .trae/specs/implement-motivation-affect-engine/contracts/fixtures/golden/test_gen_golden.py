"""golden vectors 规范化脚本自检（对齐 core/canonicalization.md §3/§4）。

覆盖：null 白名单正反、缺字段拒绝、NaN/Infinity 拒绝、-0.0 归一、pointer 精确排除、数组顺序敏感，
以及**字面 hash / 字面 canonical 字节串硬锁定**（F-08）。
运行（工作目录 `.trae/specs/implement-motivation-affect-engine`）：

    python -m pytest -q contracts/fixtures/golden/test_gen_golden.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import struct
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gen_golden  # noqa: E402

# ---------------------------------------------------------------- 字面锁定（F-08）
#
# 为什么要把 hash 与 canonical 字节串**写死**在测试里：
# 若测试只断言"文件 hash == 同目录 .sha256 文件"，那么改动规范化算法后只要顺手重跑
# `gen_golden.py --write`，`.sha256` 会被同步改写，测试依旧全绿——算法漂移被静默吸收。
# 因此这里用两份**独立于脚本**的字面常量做三角校验：
#   (1) .sha256 文件内容 == 字面 hash
#   (2) canonical 字节串 == 字面字节串（逐字节，含键序、分隔符、浮点最短往返表示）
#   (3) SHA256(字面字节串) == 字面 hash
# 三者必须同时成立；任何一项失败都说明"算法或夹具被动过"，且无法通过重写 .sha256 消除。
# 变更夹具或算法时必须同时更新本区块（这是刻意的摩擦，不允许用脚本自动生成）。

PINNED_SHA256: dict[str, str] = {
    "candidate_execution.q36_minimal": "40b7d0f4b32b043b657a19ea1b049dc4807b2638d805f614436610206de6b919",
    "candidate_execution.q4_bipolar": "08fefd1f4d9599438ae0a7142be787af5f6c799d382e5d484e0892d3032885d7",
}

PINNED_CANONICAL: dict[str, str] = {
    "candidate_execution.q36_minimal": (
        '{"agent_id":1,"directions":[{"dir_id":"valence_pos","dir_slot":3,"vector_table_sha256":'
        '"9999999999999999999999999999999999999999999999999999999999999999"}],"kappa":1.0,"model":'
        '{"compat_sha256":"3333333333333333333333333333333333333333333333333333333333333333",'
        '"engine":"strata_q36","engine_patch_sha256":'
        '"1111111111111111111111111111111111111111111111111111111111111111","main_weights_sha256":'
        '"2222222222222222222222222222222222222222222222222222222222222222","tag":"qwen3.6:35a3b",'
        '"vision_weights_sha256":null},"preset_version":"preset-q36-v1","rules_version":"rules-v1",'
        '"schema_version":1,"sources":{"a10_probe_set_sha256":'
        '"8888888888888888888888888888888888888888888888888888888888888888","calib_sha256":'
        '"5555555555555555555555555555555555555555555555555555555555555555","dir_registry_sha256":'
        '"4444444444444444444444444444444444444444444444444444444444444444","mapping_ga_sha256":'
        '"7777777777777777777777777777777777777777777777777777777777777777","preset_sha256":'
        '"6666666666666666666666666666666666666666666666666666666666666666"},"steer":{"enabled":true,'
        '"epsilon":[0.0,0.0],"hidden":2048,"n_streams":1,"omega_tilde_layer":[0.5],"tau_layer":[0.25],'
        '"units":[{"alpha_abs":0.25,"clamp_hi":null,"clamp_lo":null,"dir_slot":3,"flags":0,"g":0.5,'
        '"g_raw":null,"inv_sigma":2.0,"layer":31,"layer_group":0,"opp_unit_index":-1,"p_bar":0.75,'
        '"pair_mode":0,"unit_role":0,"write_weight":[1.0]}],"v":1}}'
    ),
    "candidate_execution.q4_bipolar": (
        '{"agent_id":2,"directions":[{"dir_id":"valence_pos","dir_slot":5,"vector_table_sha256":'
        '"3333333333333333333333333333333333333333333333333333333333333333"},{"dir_id":"valence_neg",'
        '"dir_slot":6,"vector_table_sha256":'
        '"4444444444444444444444444444444444444444444444444444444444444444"}],"kappa":0.5,"model":'
        '{"compat_sha256":"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",'
        '"engine":"strata_q4","engine_patch_sha256":'
        '"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","main_weights_sha256":'
        '"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","tag":"qwen3.5:4b-lite",'
        '"vision_weights_sha256":'
        '"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"},"preset_version":'
        '"preset-q4lite-v1","rules_version":"rules-v1","schema_version":1,"sources":'
        '{"a10_probe_set_sha256":"2222222222222222222222222222222222222222222222222222222222222222",'
        '"calib_sha256":"ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",'
        '"dir_registry_sha256":'
        '"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","mapping_ga_sha256":'
        '"1111111111111111111111111111111111111111111111111111111111111111","preset_sha256":'
        '"0000000000000000000000000000000000000000000000000000000000000000"},"steer":{"enabled":true,'
        '"epsilon":[0.0,0.125,0.0,0.125],"hidden":2560,"n_streams":4,"omega_tilde_layer":[0.5,0.25],'
        '"tau_layer":[0.25,0.75],"units":[{"alpha_abs":0.375,"clamp_hi":1.25,"clamp_lo":null,'
        '"dir_slot":5,"flags":1,"g":0.375,"g_raw":0.375,"inv_sigma":1.5,"layer":12,"layer_group":0,'
        '"opp_unit_index":1,"p_bar":0.5,"pair_mode":1,"unit_role":0,"write_weight":[1.0,0.5,0.25,0.0]},'
        '{"alpha_abs":0.25,"clamp_hi":null,"clamp_lo":-1.25,"dir_slot":6,"flags":1,"g":-0.25,'
        '"g_raw":null,"inv_sigma":1.5,"layer":12,"layer_group":0,"opp_unit_index":0,"p_bar":0.5,'
        '"pair_mode":1,"unit_role":1,"write_weight":[0.5,0.5,0.5,0.5]}],"v":1}}'
    ),
}


def _q36() -> dict:
    return gen_golden.q36_minimal()


def _q4() -> dict:
    return gen_golden.q4_bipolar()


def _hash(artifact: dict) -> str:
    return gen_golden.execution_hash(artifact)


def _set(artifact: dict, path: tuple, value) -> None:
    target = artifact
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value


def _drop(artifact: dict, path: tuple) -> None:
    target = artifact
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]


# ---------------------------------------------------------------- 夹具与 .sha256


@pytest.mark.parametrize("stem", gen_golden.FIXTURES)
def test_fixture_matches_stored_sha256(stem: str) -> None:
    artifact = json.loads((HERE / f"{stem}.json").read_text(encoding="utf-8"))
    stored = (HERE / f"{stem}.sha256").read_text(encoding="utf-8").strip()
    assert _hash(artifact) == stored
    assert len(stored) == 64 and stored == stored.lower()


def test_both_fixtures_pass_structure_validation() -> None:
    gen_golden.validate_artifact(_q36())
    gen_golden.validate_artifact(_q4())


# ---------------------------------------------------------------- 字面锁定（F-08）


def test_pinned_literals_cover_all_fixtures() -> None:
    """字面常量必须与 FIXTURES 一一对应，新增夹具时不允许悄悄漏锁。"""
    assert set(PINNED_SHA256) == set(gen_golden.FIXTURES)
    assert set(PINNED_CANONICAL) == set(gen_golden.FIXTURES)


@pytest.mark.parametrize("stem", gen_golden.FIXTURES)
def test_stored_sha256_equals_pinned_literal(stem: str) -> None:
    """`.sha256` 文件内容必须等于测试内写死的字面 hash（重写 .sha256 无法让本条通过）。"""
    stored = (HERE / f"{stem}.sha256").read_text(encoding="utf-8").strip()
    assert stored == PINNED_SHA256[stem] == PINNED_SHA256[stem].lower()
    assert len(PINNED_SHA256[stem]) == 64


@pytest.mark.parametrize("stem", gen_golden.FIXTURES)
def test_fixture_canonical_bytes_equal_pinned_literal(stem: str) -> None:
    """落盘 json 的 canonical 字节串必须逐字节等于字面量：键序、分隔符、浮点表示全部锁死。"""
    artifact = json.loads((HERE / f"{stem}.json").read_text(encoding="utf-8"))
    canonical = gen_golden.canonical_text(artifact)
    assert canonical == PINNED_CANONICAL[stem]
    assert "\n" not in canonical  # 无末尾换行、无缩进（§4.2）


@pytest.mark.parametrize("stem", gen_golden.FIXTURES)
def test_pinned_canonical_bytes_hash_to_pinned_sha256(stem: str) -> None:
    """独立于 gen_golden 的三角校验：SHA256(字面字节串) 必须等于字面 hash。"""
    digest = hashlib.sha256(PINNED_CANONICAL[stem].encode("utf-8")).hexdigest()
    assert digest == PINNED_SHA256[stem]


@pytest.mark.parametrize("stem", gen_golden.FIXTURES)
def test_builder_output_matches_pinned_hash(stem: str) -> None:
    """生成器当前输出必须与字面 hash 一致：算法漂移会让本条失败，而不是被 --write 抹平。"""
    assert _hash(gen_golden.BUILDERS[stem]()) == PINNED_SHA256[stem]


# ---------------------------------------------------------------- §3 pointer 精确排除


def test_excluded_pointers_are_the_documented_six() -> None:
    assert gen_golden.EXCLUDED_POINTERS == frozenset(
        {
            ("steer", "request_id"),
            ("prepared_at",),
            ("sent_at",),
            ("audit_created_at",),
            ("non_semantic_reason",),
            ("evidence_display",),
        }
    )


@pytest.mark.parametrize(
    "path",
    [
        ("steer", "request_id"),
        ("prepared_at",),
        ("sent_at",),
        ("audit_created_at",),
        ("non_semantic_reason",),
        ("evidence_display",),
    ],
)
def test_excluded_pointer_change_keeps_hash(path: tuple) -> None:
    base = _q36()
    baseline = _hash(base)
    changed = copy.deepcopy(base)
    _set(changed, path, "2026-12-13T00:00:00Z" if path[-1].endswith("_at") else 4096)
    assert _hash(changed) == baseline


def test_steer_nested_created_at_changes_hash() -> None:
    """反证：排除集合不是名字黑名单——steer 内新增 created_at 必须改变 hash。"""
    base = _q36()
    changed = copy.deepcopy(base)
    changed["steer"]["created_at"] = "2026-12-12T12:00:00Z"
    assert _hash(changed) != _hash(base)


@pytest.mark.parametrize("name", ["prepared_at", "non_semantic_reason", "evidence_display"])
def test_same_name_outside_root_pointer_changes_hash(name: str) -> None:
    """同名但不在根级/精确 pointer 上的字段仍参与 hash。"""
    base = _q36()
    changed = copy.deepcopy(base)
    changed["directions"][0][name] = "2026-12-12T12:00:00Z"
    assert _hash(changed) != _hash(base)


# ---------------------------------------------------------------- §4.4 null 白名单（正）


def test_null_whitelist_accepts_derived_unit_nulls() -> None:
    artifact = _q36()
    unit = artifact["steer"]["units"][0]
    assert unit["g_raw"] is None and unit["clamp_lo"] is None and unit["clamp_hi"] is None
    gen_golden.validate_artifact(artifact)


def test_null_whitelist_accepts_model_vision_weights_null() -> None:
    artifact = _q36()
    assert artifact["model"]["vision_weights_sha256"] is None
    gen_golden.validate_artifact(artifact)


def test_derived_null_to_number_changes_hash() -> None:
    base = _q36()
    for field, value in (("g_raw", 0.0), ("clamp_lo", -1.0), ("clamp_hi", 1.0)):
        changed = copy.deepcopy(base)
        changed["steer"]["units"][0][field] = value
        assert _hash(changed) != _hash(base), field


# ---------------------------------------------------------------- §4.4 null 白名单（反）


@pytest.mark.parametrize(
    "path",
    [
        ("steer", "units", 0, "g"),
        ("steer", "units", 0, "p_bar"),
        ("steer", "units", 0, "alpha_abs"),
        ("steer", "units", 0, "inv_sigma"),
        ("steer", "units", 0, "write_weight", 0),
        ("steer", "epsilon", 0),
        ("steer", "omega_tilde_layer", 0),
        ("model", "tag"),
        ("sources", "calib_sha256"),
        ("directions", 0, "dir_id"),
    ],
)
def test_non_whitelisted_null_rejected(path: tuple) -> None:
    artifact = copy.deepcopy(_q36())
    _set(artifact, path, None)
    with pytest.raises((TypeError, ValueError)):
        _hash(artifact)


# ---------------------------------------------------------------- §4.6 缺字段拒绝


@pytest.mark.parametrize(
    "path",
    [
        ("steer", "units", 0, "p_bar"),
        ("steer", "units", 0, "g_raw"),
        ("steer", "units", 0, "clamp_hi"),
        ("model", "compat_sha256"),
        ("sources",),
        ("directions",),
        ("steer",),
    ],
)
def test_missing_required_field_rejected(path: tuple) -> None:
    artifact = copy.deepcopy(_q4() if path[:2] == ("steer", "units") else _q36())
    _drop(artifact, path)
    with pytest.raises((TypeError, ValueError)):
        _hash(artifact)


# ---------------------------------------------------------------- §4.3/§4.4 浮点


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_rejected(value: float) -> None:
    artifact = _q36()
    artifact["steer"]["epsilon"][0] = value
    with pytest.raises(ValueError):
        _hash(artifact)


def test_negative_zero_normalized_to_zero() -> None:
    base = _q36()
    negative = copy.deepcopy(base)
    negative["steer"]["epsilon"][0] = -0.0
    positive = copy.deepcopy(base)
    positive["steer"]["epsilon"][0] = 0.0
    assert _hash(negative) == _hash(positive)
    assert "-0.0" not in gen_golden.canonical_text(negative)
    assert '"epsilon":[0.0,0.0]' in gen_golden.canonical_text(negative)


def test_float32_applied_before_serialization() -> None:
    """先转 binary32 再提升 float64：两个 float64 只要落在同一 binary32 上即同 hash。"""
    base = _q36()
    near = copy.deepcopy(base)
    near["kappa"] = 0.1
    far = copy.deepcopy(base)
    far["kappa"] = 0.1 + 1e-12
    assert _hash(near) == _hash(far)
    assert '"kappa":0.10000000149011612' in gen_golden.canonical_text(near)

    coarse = copy.deepcopy(base)
    coarse["kappa"] = 0.1 + 1e-6
    assert _hash(coarse) != _hash(near)


@pytest.mark.parametrize("value", [0.1, 0.3, 0.375, 1.5, 2048.0, -1.25])
def test_binary32_roundtrip_restores_same_float32(value: float) -> None:
    narrowed = gen_golden._f32(value)
    assert struct.pack("!f", float(repr(narrowed))) == struct.pack("!f", value)


# ---------------------------------------------------------------- 数组顺序敏感


def test_units_order_is_sensitive() -> None:
    base = _q4()
    swapped = copy.deepcopy(base)
    swapped["steer"]["units"].reverse()
    assert _hash(swapped) != _hash(base)


def test_write_weight_order_is_sensitive() -> None:
    base = _q4()
    swapped = copy.deepcopy(base)
    weights = swapped["steer"]["units"][0]["write_weight"]
    weights[0], weights[1] = weights[1], weights[0]
    assert _hash(swapped) != _hash(base)


def test_key_order_is_irrelevant() -> None:
    base = _q36()
    reordered = copy.deepcopy(base)
    reordered["agent_id"] = reordered.pop("agent_id")
    reordered["steer"]["hidden"] = reordered["steer"].pop("hidden")
    assert _hash(reordered) == _hash(base)
