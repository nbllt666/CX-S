"""pairs.json → IdRegistry / dir_registry_sha256 契约。"""

from __future__ import annotations

import logging

import pytest

from cx_steer.errors import ContractError
from cx_steer.ids import dir_registry_payload, dir_registry_sha256, load_pairs
from cx_steer.types import PairMode

BASE_PAIRS = {
    "slots": {"valence_pos": 3, "valence_neg": 7},
    "valence_pair": {
        "a": "valence_pos",
        "b": "valence_neg",
        "cos": -0.42,
        "mode": "independent",
        "layer_group": "QSA",
    },
}


def test_load_pairs_explicit_and_auto_slots():
    pairs = dict(
        BASE_PAIRS,
        calm_pair={"a": "calm", "b": "tense", "cos": -0.97, "mode": "bipolar"},
    )
    registry = load_pairs(pairs)

    assert registry.slots["valence_pos"] == 3
    assert registry.slots["valence_neg"] == 7
    # 未在 slots 中列出 → 按出现顺序（a 先 b 后）取最小空闲 slot
    assert registry.slots["calm"] == 0
    assert registry.slots["tense"] == 1
    assert registry.max_dirs == 256
    assert registry.slot("valence_pos") == 3
    assert registry.pair_of("valence_pos").pair_id == "valence_pair"
    assert registry.pair_of("tense").mode is PairMode.BIPOLAR
    decl = registry.pairs["valence_pair"]
    assert decl.a == "valence_pos" and decl.b == "valence_neg"
    assert decl.cos == -0.42
    assert decl.layer_group == "QSA"


def test_auto_slot_skips_occupied_indices():
    pairs = {
        "slots": {"calm": 0},
        "valence_pair": {"a": "valence_pos", "b": "valence_neg", "cos": -0.42, "mode": "independent"},
        "calm_pair": {"a": "calm", "b": "tense", "cos": -0.97, "mode": "bipolar"},
    }
    registry = load_pairs(pairs)
    assert registry.slots["calm"] == 0
    assert registry.slots["valence_pos"] == 1
    assert registry.slots["valence_neg"] == 2
    assert registry.slots["tense"] == 3


def test_k_add_key_is_ignored_with_warning(caplog):
    pairs = {"k_add": 0.5, **BASE_PAIRS}
    with caplog.at_level(logging.WARNING):
        registry = load_pairs(pairs)
    assert any("k_add" in record.getMessage() for record in caplog.records)
    # 忽略 k_add：不影响 registry，也不进哈希输入
    assert set(registry.slots) == {"valence_pos", "valence_neg"}
    assert "k_add" not in repr(dir_registry_payload(registry))
    plain = load_pairs(BASE_PAIRS)
    assert dir_registry_sha256(registry) == dir_registry_sha256(plain)


def test_bipolar_requires_strong_negative_cos():
    ok = {"p": {"a": "x", "b": "y", "cos": -0.95, "mode": "bipolar"}}
    assert load_pairs(ok).pairs["p"].mode is PairMode.BIPOLAR

    bad = {"p": {"a": "x", "b": "y", "cos": -0.949, "mode": "bipolar"}}
    with pytest.raises(ContractError):
        load_pairs(bad)

    # independent 无 cos 门槛
    loose = {"p": {"a": "x", "b": "y", "cos": 0.8, "mode": "independent"}}
    assert load_pairs(loose).pairs["p"].mode is PairMode.INDEPENDENT


@pytest.mark.parametrize(
    "pairs",
    [
        pytest.param(
            {
                "p1": {"a": "x", "b": "y", "cos": -0.4, "mode": "independent"},
                "p2": {"a": "x", "b": "z", "cos": -0.4, "mode": "independent"},
            },
            id="duplicate-id-across-pairs",
        ),
        pytest.param(
            {"p": {"a": "x", "b": "x", "cos": -0.4, "mode": "independent"}},
            id="a-equals-b",
        ),
        pytest.param(
            {"p": {"a": "x", "b": "y", "cos": -0.4, "mode": "bipolar-ish"}},
            id="unknown-mode",
        ),
        pytest.param(
            {"p": {"a": "x", "b": "y", "mode": "independent"}},
            id="missing-cos",
        ),
        pytest.param(
            {"p": {"a": "x", "cos": -0.4, "mode": "independent"}},
            id="missing-b",
        ),
        pytest.param(
            {"slots": {"x": 256}, "p": {"a": "x", "b": "y", "cos": -0.4, "mode": "independent"}},
            id="slot-out-of-range",
        ),
        pytest.param(
            {"slots": {"x": -1}, "p": {"a": "x", "b": "y", "cos": -0.4, "mode": "independent"}},
            id="slot-negative",
        ),
        pytest.param(
            {
                "slots": {"x": 2, "y": 2},
                "p": {"a": "x", "b": "y", "cos": -0.4, "mode": "independent"},
            },
            id="duplicate-slot",
        ),
        pytest.param(
            {"slots": {"x": 1.5}, "p": {"a": "x", "b": "y", "cos": -0.4, "mode": "independent"}},
            id="slot-not-int",
        ),
    ],
)
def test_contract_errors(pairs):
    with pytest.raises(ContractError):
        load_pairs(pairs)


def test_payload_excludes_layer_group_and_k_add():
    qsa = {"p": {"a": "x", "b": "y", "cos": -0.4, "mode": "independent", "layer_group": "QSA"}}
    gdn = {"p": {"a": "x", "b": "y", "cos": -0.4, "mode": "independent", "layer_group": "GDN"}}
    payload_qsa = dir_registry_payload(load_pairs(qsa))
    payload_gdn = dir_registry_payload(load_pairs(gdn))

    assert payload_qsa == payload_gdn
    assert dir_registry_sha256(load_pairs(qsa)) == dir_registry_sha256(load_pairs(gdn))
    assert "layer_group" not in repr(payload_qsa)
    assert "QSA" not in repr(payload_qsa)
    assert "k_add" not in repr(payload_qsa)

    # 每对 mode 进哈希：改 mode 必然换哈希
    bipolar = {"p": {"a": "x", "b": "y", "cos": -0.99, "mode": "bipolar"}}
    assert dir_registry_sha256(load_pairs(bipolar)) != dir_registry_sha256(load_pairs(qsa))


def test_sha256_is_stable_and_slot_sensitive():
    registry = load_pairs(BASE_PAIRS)
    digest = dir_registry_sha256(registry)
    assert digest == dir_registry_sha256(load_pairs(BASE_PAIRS))
    assert len(digest) == 64 and digest == digest.lower()

    moved = dict(BASE_PAIRS, slots={"valence_pos": 4, "valence_neg": 7})
    assert dir_registry_sha256(load_pairs(moved)) != digest


def test_layer_group_normalized_for_audit():
    pairs = {"p": {"a": "x", "b": "y", "cos": -0.4, "mode": "independent", "layer_group": "full"}}
    assert load_pairs(pairs).pairs["p"].layer_group == "QSA"
    pairs = {"p": {"a": "x", "b": "y", "cos": -0.4, "mode": "independent"}}
    assert load_pairs(pairs).pairs["p"].layer_group == ""
