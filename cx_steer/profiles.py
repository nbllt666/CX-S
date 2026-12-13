"""模型档案注册表（唯一架构真相源）。

数据来源：HuggingFace `config.json` 实拉（2026-12-05）：
- https://huggingface.co/Qwen/Qwen3.6-35B-A3B/raw/main/config.json
- https://huggingface.co/Qwen/Qwen4-35B-A3B/raw/main/config.json
以及上游文档 v3.18 的 legacy 基线（Qwen3.8-Flash-Next，仅作契约对照，不参与生产）。

修改任何数字前必须重新拉取 config.json 并跑 tools/fetch_model_meta.py 对账。
"""

from __future__ import annotations

from .types import (
    IndexerSpec,
    ModelProfile,
    NgramSpec,
    PleSpec,
)

# 40 层模型的 full attention 索引（layer % 4 == 3）：3,7,11,...,39
_LAYER_TYPES_40 = tuple("full" if i % 4 == 3 else "linear" for i in range(40))
# 48 层 legacy 模型：3,7,...,47
_LAYER_TYPES_48 = tuple("full" if i % 4 == 3 else "linear" for i in range(48))


QWEN36_35B_A3B = ModelProfile(
    key="qwen3.6-35b-a3b",
    model_tag="qwen3.6:35a3b",
    model_id="Qwen/Qwen3.6-35B-A3B",
    architecture="Qwen3_5MoeForConditionalGeneration",
    base_model_type="qwen3_5_moe",
    num_layers=40,
    hidden_size=2048,
    n_streams=1,                 # 无 hc：单残差流
    hc_lowrank=None,
    layer_types=_LAYER_TYPES_40,
    num_experts=256,
    experts_per_tok=8,
    moe_intermediate_size=512,
    shared_expert_intermediate_size=512,
    num_attention_heads=16,
    num_key_value_heads=2,
    head_dim=256,
    linear_num_key_heads=16,
    linear_num_value_heads=32,
    linear_key_head_dim=128,
    linear_value_head_dim=128,
    linear_conv_kernel_dim=4,
    vocab_size=248320,
    max_position_embeddings=262144,
    attn_output_gate=True,
    output_gate_type="unspecified",
    mtp_num_hidden_layers=1,
    ple=None,
    ngram=None,
    indexer=None,
    weight_quant="unspecified",
    gdn_scan_set=(24, 26, 28, 30, 32, 34, 36, 38),
    qsa_scan_set=(23, 27, 31, 35, 39),
    default_steer_layer_range=(4, 38),
    notes="无 hc（单流）；full attention 无 indexer；无 PLE / n-gram（config 无对应字段）",
)

QWEN4_35B_A3B = ModelProfile(
    key="qwen4-35b-a3b",
    model_tag="qwen4:35a3b",
    model_id="Qwen/Qwen4-35B-A3B",
    architecture="Qwen4MoeForConditionalGeneration",
    base_model_type="qwen4_moe",
    num_layers=40,
    hidden_size=2048,
    n_streams=4,                 # hc_count=4
    hc_lowrank=256,
    layer_types=_LAYER_TYPES_40,
    num_experts=256,
    experts_per_tok=8,
    moe_intermediate_size=512,
    shared_expert_intermediate_size=512,
    num_attention_heads=16,
    num_key_value_heads=2,
    head_dim=256,
    linear_num_key_heads=16,
    linear_num_value_heads=32,
    linear_key_head_dim=128,
    linear_value_head_dim=128,
    linear_conv_kernel_dim=4,
    vocab_size=248320,
    max_position_embeddings=1048576,
    attn_output_gate=False,
    output_gate_type="sigmoid",
    mtp_num_hidden_layers=1,
    ple=PleSpec(embed_dim=2048, layer_ids=(2,), conv_kernel_size=4),
    ngram=NgramSpec(
        ngram_size=3,
        vocab_size_base=10_000_000,
        heads_per_ngram=8,
        split_parts=128,
        vocab_divisible_by=512,
    ),
    indexer=IndexerSpec(budget=2048, compress_ratio=4, head_dim=128, kv_heads=1, n_heads=4),
    weight_quant="unspecified",
    gdn_scan_set=(24, 26, 28, 30, 32, 34, 36, 38),
    qsa_scan_set=(23, 27, 31, 35, 39),
    default_steer_layer_range=(4, 38),
    notes="hc_count=4 / hc_lowrank=256；PLE@layer2（embed 2048）；ngram_size=3 / base 10M；ctx 1M",
)

QWEN38_FLASH_NEXT_LEGACY = ModelProfile(
    key="qwen3.8-flash-next",
    model_tag="qwen3.8-flash-next",
    model_id="Qwen/Qwen3.8-Flash-Next",
    architecture="StrataControlVectorBaseline",
    base_model_type="qwen3_8_flash_next",
    num_layers=48,
    hidden_size=2560,
    n_streams=4,
    hc_lowrank=320,
    layer_types=_LAYER_TYPES_48,
    num_experts=512,
    experts_per_tok=10,
    moe_intermediate_size=640,
    shared_expert_intermediate_size=640,
    num_attention_heads=24,
    num_key_value_heads=2,
    head_dim=256,
    linear_num_key_heads=16,
    linear_num_value_heads=48,
    linear_key_head_dim=128,
    linear_value_head_dim=128,
    linear_conv_kernel_dim=4,
    vocab_size=0,                 # 文档未给，legacy 仅作契约对照
    max_position_embeddings=262144,
    attn_output_gate=True,
    output_gate_type="sigmoid",
    mtp_num_hidden_layers=1,
    ple=None,
    ngram=None,
    indexer=IndexerSpec(budget=2048, compress_ratio=4, head_dim=128, kv_heads=1, n_heads=4),
    weight_quant="UD-Q4_K_XL",
    is_legacy_doc_baseline=True,
    gdn_scan_set=(28, 30, 32, 34, 36, 38, 42),
    qsa_scan_set=(27, 31, 35, 39, 43, 47),
    default_steer_layer_range=(4, 44),
    notes="v3.18 文档基线（48 层 / 2560 / PLE 28.8GB / 512 专家），仅契约对照，不参与生产",
)

_PROFILES: dict[str, ModelProfile] = {
    p.key: p for p in (QWEN36_35B_A3B, QWEN4_35B_A3B, QWEN38_FLASH_NEXT_LEGACY)
}
_ALIASES: dict[str, str] = {
    p.model_tag: p.key for p in _PROFILES.values()
} | {
    "qwen3.6:35a3b": "qwen3.6-35b-a3b",
    "qwen3.6-35b-a3b": "qwen3.6-35b-a3b",
    "qwen4:35a3b": "qwen4-35b-a3b",
    "qwen4-35b-a3b": "qwen4-35b-a3b",
    "qwen3.8-flash-next": "qwen3.8-flash-next",
    "qwen38-flash-next": "qwen3.8-flash-next",
}

PRODUCTION_KEYS: tuple[str, ...] = ("qwen3.6-35b-a3b", "qwen4-35b-a3b")


def list_profiles() -> list[ModelProfile]:
    return list(_PROFILES.values())


def get_profile(key_or_tag: str) -> ModelProfile:
    key = _ALIASES.get(key_or_tag, key_or_tag)
    if key not in _PROFILES:
        raise KeyError(f"未知模型档案: {key_or_tag!r}；可选: {sorted(_PROFILES)}")
    return _PROFILES[key]


def resolve_profile(model_id_or_tag: str) -> ModelProfile | None:
    if model_id_or_tag in _ALIASES:
        return get_profile(model_id_or_tag)
    for p in _PROFILES.values():
        if p.model_id == model_id_or_tag or p.model_tag == model_id_or_tag:
            return p
    return None
