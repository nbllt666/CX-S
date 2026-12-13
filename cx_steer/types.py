"""共享数据契约：模型档案、注入单元、标定、预设、回放行。

所有架构常数必须来自 ModelProfile；本文件是并行实现的唯一真相源。
流数 n_streams：qwen3.6-35b-a3b = 1（无 hc），qwen4-35b-a3b = 4（hc_count=4）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, ClassVar, Iterable, Mapping


class LayerGroup(IntEnum):
    """层组。GDN = 线性注意力组；QSA = 全注意力组（full attention 别名，文档旧称）。"""

    GDN = 0
    QSA = 1


GROUP_NAME: dict[int, str] = {0: "GDN", 1: "QSA"}
GROUP_FROM_NAME: dict[str, int] = {
    "GDN": 0,
    "QSA": 1,
    "linear": 0,
    "linear_attention": 0,
    "full": 1,
    "full_attention": 1,
}


class UnitRole(IntEnum):
    PRIMARY = 0
    DERIVED_OPPOSITE = 1


class PairMode(IntEnum):
    BIPOLAR = 0
    INDEPENDENT = 1


class ClampSide(str):
    """clamp 极性派生量（审计用，不是 InjectUnit 字段、kernel 不读）。"""

    NEG_FINITE = "neg_finite"
    POS_FINITE = "pos_finite"
    BOTH = "both"


@dataclass(frozen=True)
class PleSpec:
    embed_dim: int
    layer_ids: tuple[int, ...]
    conv_kernel_size: int


@dataclass(frozen=True)
class NgramSpec:
    ngram_size: int
    vocab_size_base: int
    heads_per_ngram: int
    split_parts: int
    vocab_divisible_by: int


@dataclass(frozen=True)
class IndexerSpec:
    budget: int
    compress_ratio: int
    head_dim: int
    kv_heads: int
    n_heads: int


@dataclass(frozen=True)
class ModelProfile:
    """模型档案（唯一架构真相源）。字段来源：HF config.json（见 tools/fetch_model_meta.py）。"""

    key: str
    model_tag: str            # 运行期 tag，如 qwen3.6:35a3b
    model_id: str             # HF id，如 Qwen/Qwen3.6-35B-A3B
    architecture: str
    base_model_type: str

    num_layers: int
    hidden_size: int
    n_streams: int            # hc_count；无 hc 的模型为 1
    hc_lowrank: int | None

    layer_types: tuple[str, ...]          # 逐层 "linear" | "full"
    num_experts: int
    experts_per_tok: int
    moe_intermediate_size: int
    shared_expert_intermediate_size: int

    num_attention_heads: int
    num_key_value_heads: int
    head_dim: int

    linear_num_key_heads: int
    linear_num_value_heads: int
    linear_key_head_dim: int
    linear_value_head_dim: int
    linear_conv_kernel_dim: int

    vocab_size: int
    max_position_embeddings: int
    attn_output_gate: bool
    output_gate_type: str
    mtp_num_hidden_layers: int

    ple: PleSpec | None = None
    ngram: NgramSpec | None = None
    indexer: IndexerSpec | None = None

    weight_quant: str = "unspecified"
    revision: str = ""
    is_legacy_doc_baseline: bool = False
    gdn_scan_set: tuple[int, ...] = ()
    qsa_scan_set: tuple[int, ...] = ()
    default_steer_layer_range: tuple[int, int] = (4, 38)
    notes: str = ""

    # ---- 派生契约 -------------------------------------------------------
    @property
    def qsa_layer_indices(self) -> tuple[int, ...]:
        """兼容旧键：full attention 层索引（文档称 QSA）。"""
        return self.full_attention_indices

    @property
    def full_attention_indices(self) -> tuple[int, ...]:
        return tuple(i for i, t in enumerate(self.layer_types) if t == "full")

    @property
    def injectable_layers(self) -> range:
        """layer 0 无方向；可注入 1..num_layers-1。"""
        return range(1, self.num_layers)

    @property
    def hidden_dim(self) -> int:
        return self.hidden_size

    def group_of(self, layer: int) -> LayerGroup:
        if not 0 <= layer < self.num_layers:
            raise ValueError(f"layer {layer} 超出 [0,{self.num_layers})")
        return LayerGroup.QSA if self.layer_types[layer] == "full" else LayerGroup.GDN

    def layer_type_of(self, layer: int) -> str:
        return self.layer_types[layer]

    def validate(self) -> list[str]:
        errs: list[str] = []
        if self.num_layers != len(self.layer_types):
            errs.append(f"layer_types 长度 {len(self.layer_types)} != num_layers {self.num_layers}")
        if self.n_streams < 1:
            errs.append("n_streams 必须 >= 1")
        # 层型唯一真相源 = layer_types（full_attention_indices 由其派生），不在此硬编码取模规则
        if self.qsa_scan_set and set(self.qsa_scan_set) - set(self.full_attention_indices):
            errs.append("qsa_scan_set 含非 full attention 层")
        if self.gdn_scan_set and set(self.gdn_scan_set) & set(self.full_attention_indices):
            errs.append("gdn_scan_set 含 full attention 层")
        lo, hi = self.default_steer_layer_range
        if not (1 <= lo <= hi < self.num_layers):
            errs.append(f"default_steer_layer_range {self.default_steer_layer_range} 非法")
        return errs

    def compat_fields(self) -> dict[str, Any]:
        """compat.json 中由 profile 决定的架构字段（哈希前）。"""
        return {
            "model_id": self.model_id,
            "model_tag": self.model_tag,
            "revision": self.revision,
            "weight_quant": self.weight_quant,
            "activation_compute_dtype": "fp32",
            "hidden_size": self.hidden_size,
            "num_layers": self.num_layers,
            "hc_count": self.n_streams,
            "hc_lowrank": self.hc_lowrank,
            "layer_types": ["linear×%d" % self.layer_types.count("linear"),
                            "full×%d" % self.layer_types.count("full")],
            "qsa_layer_indices": list(self.full_attention_indices),
            "full_attention_layer_indices": list(self.full_attention_indices),
            "num_experts": self.num_experts,
            "experts_per_tok": self.experts_per_tok,
            "moe_intermediate_size": self.moe_intermediate_size,
            "shared_expert_intermediate_size": self.shared_expert_intermediate_size,
            "vocab_size": self.vocab_size,
            "max_position_embeddings": self.max_position_embeddings,
            "ple": (None if self.ple is None else {
                "embed_dim": self.ple.embed_dim,
                "layer_ids": list(self.ple.layer_ids),
                "conv_kernel_size": self.ple.conv_kernel_size,
            }),
            "ngram": (None if self.ngram is None else {
                "ngram_size": self.ngram.ngram_size,
                "vocab_size_base": self.ngram.vocab_size_base,
                "heads_per_ngram": self.ngram.heads_per_ngram,
                "split_parts": self.ngram.split_parts,
            }),
            "indexer": (None if self.indexer is None else {
                "budget": self.indexer.budget,
                "compress_ratio": self.indexer.compress_ratio,
                "head_dim": self.indexer.head_dim,
                "kv_heads": self.indexer.kv_heads,
                "n_heads": self.indexer.n_heads,
            }),
        }


@dataclass(frozen=True)
class CalibLayer:
    layer: int
    group: int          # 0=GDN 1=QSA
    p_bar: float
    h_norm: float
    sigma: float
    read_gate_stats: Mapping[str, float] | None = None
    write_gate_stats: Mapping[str, float] | None = None

    def __post_init__(self) -> None:
        if self.sigma <= 0 or not math.isfinite(self.sigma):
            raise ValueError(f"layer {self.layer}: sigma 必须为正有限值")


@dataclass
class CalibData:
    layers: dict[int, CalibLayer] = field(default_factory=dict)
    tau_gdn: float = 0.0
    tau_qsa: float = 0.0
    tau_calib_meta: dict[str, Any] = field(default_factory=dict)
    tau_calib_meta_sha256: str = ""

    def tau_for(self, group: int) -> float:
        return self.tau_gdn if int(group) == 0 else self.tau_qsa

    def layer(self, i: int) -> CalibLayer:
        return self.layers[i]


@dataclass(frozen=True)
class Preset:
    name: str
    version: int
    k_add: float = 1.0
    epsilon_gdn: float = 0.05
    epsilon_qsa: float = 0.05

    def epsilon(self, group: int) -> float:
        return self.epsilon_gdn if int(group) == 0 else self.epsilon_qsa


@dataclass(frozen=True)
class PairDecl:
    pair_id: str
    a: str
    b: str
    cos: float
    mode: PairMode
    layer_group: str = ""          # 仅离线扫描建议，不进哈希

    @property
    def bipolar(self) -> bool:
        return self.mode is PairMode.BIPOLAR


@dataclass(frozen=True)
class IdRegistry:
    """id → dir_slot 映射 + 配对声明（COLD 期定死）。"""

    slots: Mapping[str, int]
    pairs: Mapping[str, PairDecl]
    max_dirs: int = 256            # 协议上界（`cx_steer.ids.MAX_DIRS`）；旧产物声明 16 只收紧

    def slot(self, dir_id: str) -> int:
        if dir_id not in self.slots:
            raise KeyError(f"未知方向 id: {dir_id}")
        return self.slots[dir_id]

    def pair_of(self, dir_id: str) -> PairDecl | None:
        for p in self.pairs.values():
            if dir_id in (p.a, p.b):
                return p
        return None

    def sha256_payload(self) -> list[tuple[str, int]]:
        return sorted(self.slots.items())


@dataclass
class InjectUnit:
    """kernel 唯一输入（流数参数化：write_weight 长度 = profile.n_streams）。"""

    layer: int
    dir_slot: int
    layer_group: int              # 0=GDN 1=QSA（= group_resolved）
    alpha_abs: float
    g: float
    g_raw: float                  # derived 单元为 NaN（审计序列化为 null）
    p_bar: float
    inv_sigma: float
    clamp_lo: float
    clamp_hi: float
    write_weight: tuple[float, ...]
    unit_role: int = int(UnitRole.PRIMARY)
    flags: int = 0                # bit0=one_sided_clamp（仅审计）, bit1=path_b（kernel 读）
    pair_mode: int = int(PairMode.BIPOLAR)
    opp_unit_index: int = -1
    dir_id: str = ""

    @property
    def path_b(self) -> bool:
        return bool(self.flags & 0b10)

    @property
    def clamp_side(self) -> str:
        lo_fin = math.isfinite(self.clamp_lo)
        hi_fin = math.isfinite(self.clamp_hi)
        if lo_fin and not hi_fin:
            return ClampSide.NEG_FINITE
        if hi_fin and not lo_fin:
            return ClampSide.POS_FINITE
        if lo_fin and hi_fin:
            return ClampSide.BOTH
        raise ValueError(f"layer {self.layer}: 两侧 ±INF 的 clamp 边界非法（none）")

    def to_audit(self) -> dict[str, Any]:
        return {
            "layer": self.layer,
            "dir_slot": self.dir_slot,
            "dir_id": self.dir_id,
            "layer_group": GROUP_NAME[int(self.layer_group)],
            "unit_role": int(self.unit_role),
            "alpha_abs": _nan_to_none(self.alpha_abs),
            "g": _nan_to_none(self.g),
            "g_raw": _nan_to_none(self.g_raw),
            "p_bar": self.p_bar,
            "inv_sigma": self.inv_sigma,
            "clamp_lo": _nan_to_none(self.clamp_lo),
            "clamp_hi": _nan_to_none(self.clamp_hi),
            "write_weight": list(self.write_weight),
            "flags": self.flags,
            "pair_mode": int(self.pair_mode),
            "opp_unit_index": int(self.opp_unit_index),
            "clamp_side": self.clamp_side,
        }


def _nan_to_none(x: float) -> float | None:
    return None if (isinstance(x, float) and math.isnan(x)) else x


@dataclass
class SteeringSpec:
    request_id: int
    agent_id: int
    preset_version: int
    rules_version: int
    n_units: int
    enabled: bool
    epsilon: list[float]          # [GDN, QSA]
    kappa: float


@dataclass
class CompiledSteer:
    """一轮编译产物：units + Step 8 三表 + 审计。"""

    spec: SteeringSpec
    units: list[InjectUnit]
    omega_tilde_layer: list[list[float]]     # [num_layers][n_streams]
    tau_layer: list[float]                   # [num_layers]
    assistant_axis: list[list[float]] | None # [num_layers][hidden]，layer 0 全零
    audit: dict[str, Any] = field(default_factory=dict)

    def units_at(self, layer: int) -> list[InjectUnit]:
        return [u for u in self.units if u.layer == layer]


@dataclass(frozen=True)
class ReplayRow:
    """replay_p_pre.jsonl 的 17 字段（契约固定）。"""

    unit_key: str
    layer: int
    dir_slot: int
    unit_role: int
    token_idx: int
    g_tag: str
    g: float
    g_a: float
    alpha_abs: float
    p_dev: float
    p_bar: float
    clamp_lo: float
    clamp_hi: float
    p_pre: float
    p_tgt: float
    hit_lo: bool
    hit_hi: bool

    FIELDS: ClassVar[tuple[str, ...]] = (
        "unit_key", "layer", "dir_slot", "unit_role", "token_idx",
        "g_tag", "g", "g_a", "alpha_abs", "p_dev", "p_bar",
        "clamp_lo", "clamp_hi", "p_pre", "p_tgt", "hit_lo", "hit_hi",
    )

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.FIELDS}


def as_group(value: int | str | LayerGroup) -> int:
    if isinstance(value, LayerGroup):
        return int(value)
    if isinstance(value, str):
        if value not in GROUP_FROM_NAME:
            raise ValueError(f"未知层组: {value}")
        return GROUP_FROM_NAME[value]
    return int(value)


def iter_layers(layers: Iterable[int]) -> list[int]:
    return sorted(set(int(x) for x in layers))
