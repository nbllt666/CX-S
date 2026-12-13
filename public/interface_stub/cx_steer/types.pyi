"""CX-S 公共接口契约：`cx_steer.types.ModelProfile`（只列公共字段/方法）。"""

from __future__ import annotations

from enum import IntEnum

class LayerGroup(IntEnum):
    GDN = 0
    QSA = 1

class ModelProfile:
    key: str
    model_tag: str
    model_id: str
    architecture: str
    base_model_type: str
    num_layers: int
    hidden_size: int
    n_streams: int
    layer_types: tuple[str, ...]
    num_experts: int
    experts_per_tok: int
    vocab_size: int
    max_position_embeddings: int
    attn_output_gate: bool
    output_gate_type: str
    mtp_num_hidden_layers: int
    @property
    def injectable_layers(self) -> range: ...
    @property
    def full_attention_indices(self) -> tuple[int, ...]: ...
    def group_of(self, layer: int) -> LayerGroup: ...
