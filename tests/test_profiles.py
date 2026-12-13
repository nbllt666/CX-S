"""模型档案契约（唯一架构真相源）：两目标模型 + legacy 基线。"""

from __future__ import annotations

import pytest

from cx_steer.profiles import PRODUCTION_KEYS, get_profile, list_profiles
from cx_steer.types import LayerGroup

# 40 层模型：layer % 4 == 3 → full attention（= QSA 组别名）
FULL_ATTN_40 = tuple(range(3, 40, 4))
FULL_ATTN_48 = tuple(range(3, 48, 4))


def test_qwen36_profile(qwen36):
    p = qwen36
    assert p.key == "qwen3.6-35b-a3b"
    assert p.model_id == "Qwen/Qwen3.6-35B-A3B"
    assert p.num_layers == 40
    assert p.hidden_size == 2048
    assert p.n_streams == 1, "qwen3.6 无 hc：单残差流"
    assert p.hc_lowrank is None
    assert p.ple is None, "qwen3.6 config 无 PLE"
    assert p.ngram is None
    assert p.max_position_embeddings == 262144
    assert p.num_experts == 256
    assert p.experts_per_tok == 8
    assert p.full_attention_indices == FULL_ATTN_40
    assert p.qsa_layer_indices == FULL_ATTN_40, "旧键 qsa_layer_indices 保留为 full attention 别名"


def test_qwen4_profile(qwen4):
    p = qwen4
    assert p.key == "qwen4-35b-a3b"
    assert p.model_id == "Qwen/Qwen4-35B-A3B"
    assert p.num_layers == 40
    assert p.hidden_size == 2048
    assert p.n_streams == 4, "qwen4 hc_count=4"
    assert p.hc_lowrank == 256
    assert p.max_position_embeddings == 1048576
    assert p.num_experts == 256
    assert p.experts_per_tok == 8
    assert p.full_attention_indices == FULL_ATTN_40
    # PLE @ layer 2 / n-gram 词表 10M
    assert p.ple is not None
    assert p.ple.layer_ids == (2,)
    assert p.ple.embed_dim == 2048
    assert p.ngram is not None
    assert p.ngram.ngram_size == 3
    assert p.ngram.vocab_size_base == 10_000_000
    assert p.indexer is not None


def test_legacy_baseline(profiles):
    p = profiles["legacy"]
    assert p.is_legacy_doc_baseline is True
    assert p.num_layers == 48
    assert p.hidden_size == 2560
    assert p.n_streams == 4
    assert p.full_attention_indices == FULL_ATTN_48


@pytest.mark.parametrize("key", ["qwen36", "qwen4", "legacy"])
def test_profile_validate_empty(profiles, key):
    assert profiles[key].validate() == []


def test_full_attention_is_qsa_group(profiles):
    for key in ("qwen36", "qwen4"):
        p = profiles[key]
        for layer in range(p.num_layers):
            expected = LayerGroup.QSA if layer % 4 == 3 else LayerGroup.GDN
            assert p.group_of(layer) is expected
        assert p.group_of(0) is LayerGroup.GDN, "layer 0 属 GDN 组且无方向"


def test_aliases_and_registry():
    assert get_profile("qwen3.6:35a3b") is get_profile("qwen3.6-35b-a3b")
    assert get_profile("qwen4:35a3b") is get_profile("qwen4-35b-a3b")
    assert get_profile("qwen4-35b-a3b").n_streams == 4
    assert set(PRODUCTION_KEYS) == {"qwen3.6-35b-a3b", "qwen4-35b-a3b"}
    assert len(list_profiles()) >= 3
    with pytest.raises(KeyError):
        get_profile("no-such-model")


def test_injectable_layers_exclude_layer0(qwen36):
    assert list(qwen36.injectable_layers) == list(range(1, qwen36.num_layers))
    assert 0 not in qwen36.injectable_layers


def test_profile_compat_fields_follow_profile(qwen36, qwen4):
    f36 = qwen36.compat_fields()
    f4 = qwen4.compat_fields()
    assert f36["hidden_size"] == 2048 and f4["hidden_size"] == 2048
    assert f36["num_layers"] == 40 and f4["num_layers"] == 40
    assert f36["hc_count"] == 1 and f4["hc_count"] == 4
    assert f36["ple"] is None and f4["ple"]["layer_ids"] == [2]
    for fields in (f36, f4):
        assert fields["full_attention_layer_indices"] == list(FULL_ATTN_40)
        assert fields["qsa_layer_indices"] == list(FULL_ATTN_40)
