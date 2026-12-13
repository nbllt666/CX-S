"""「文档存在问题」处置（D1–D8）与契约不变量的固化测试（Task 9）。

全部检查用 `pathlib` 读源码 / 读产物，不 import 私有细节；唯一导入的是公开契约
（`profiles`、`ReplayRow`、`AUDIT_FIELDS`、`DEFAULT_TTFT_BREAKDOWN_MS`、`apply_step8` 等）。

对应关系：
- D1/D2 架构常数硬编码 → profile 化、流数参数化
- D3 层组 / 扫描集只在 48 层模型成立
- D4 §5.3 推导致命地以 `Δp_a` 为对象（重复计入失效因子）
- D5 `triggerable=false` 的 τ=0 语义
- D6 「三处调用点 / 两路编译产物」噪音 + fast-math
- D7 `mapping_GA` 映射缺失 → 可版本化确定性默认映射
- D8 旧 TTFT / PLE / n-gram 数字对新模型无效
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest

from cx_steer.api import DEFAULT_TTFT_BREAKDOWN_MS
from cx_steer.audit import AUDIT_FIELDS, check_ttft_breakdown
from cx_steer.calib import calibrate_tau
from cx_steer.presets import MappingGAConfig, default_mapping_ga, mapping_ga_sha256
from cx_steer.profiles import get_profile
from cx_steer.step8 import Step8Input, apply_step8
from cx_steer.types import InjectUnit, ReplayRow

ROOT = Path(__file__).resolve().parents[1]
CX = ROOT / "cx_steer"
SCALAR_HPP = ROOT / "include" / "cx_steer" / "scalar_step.hpp"
APPLY_CU = ROOT / "cuda" / "steer_apply.cu"
BUILD_PS1 = ROOT / "tools" / "build_cuda.ps1"
MAPPING_GA_JSON = ROOT / "mapping_GA.json"

#: 唯一允许承载架构常数（层数 / hidden / 流数）的文件
PROFILE_SOURCE = "profiles.py"


# ---------------------------------------------------------------------------
# 源码读取工具
# ---------------------------------------------------------------------------
def _read(path: Path) -> str:
    assert path.is_file(), f"缺少文件: {path}"
    return path.read_text(encoding="utf-8")


def _py_sources() -> dict[str, str]:
    sources = {p.name: p.read_text(encoding="utf-8") for p in sorted(CX.glob("*.py"))}
    assert PROFILE_SOURCE in sources, "未找到 cx_steer/profiles.py"
    return sources


def _strip_py_comments_and_docstrings(src: str) -> str:
    src = re.sub(r'"""[\s\S]*?"""', "", src)
    src = re.sub(r"'''[\s\S]*?'''", "", src)
    return "\n".join(line.split("#", 1)[0] for line in src.splitlines())


def _strip_cpp_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return "\n".join(line.split("//", 1)[0] for line in src.splitlines())


def _strip_ps_comments(src: str) -> str:
    src = re.sub(r"<#.*?#>", "", src, flags=re.S)
    return "\n".join(line.split("#", 1)[0] for line in src.splitlines())


# ---------------------------------------------------------------------------
# D1 / D2：架构常数禁止硬编码；流数必须由 n_streams 决定
# ---------------------------------------------------------------------------
MAGIC_PATTERNS = (re.compile(r"2560"), re.compile(r"\b48\b"))


def test_d1_d2_no_magic_architecture_constants_outside_profiles():
    offenders: list[str] = []
    for name, source in _py_sources().items():
        if name == PROFILE_SOURCE:
            continue
        for lineno, line in enumerate(source.splitlines(), 1):
            if any(pat.search(line) for pat in MAGIC_PATTERNS) or re.search(
                r"range\(\s*48\s*\)", line
            ):
                offenders.append(f"{name}:{lineno}: {line.strip()}")
    assert not offenders, "出现架构常数硬编码（D1/D2）:\n" + "\n".join(offenders)


def test_d2_write_weight_length_is_driven_by_n_streams():
    compiler_src = _read(CX / "compiler.py")
    assert "n_streams" in compiler_src, "compiler 必须以 n_streams 决定 write_weight / ω̃ 表"
    assert "profile.n_streams" in compiler_src

    step8_src = _read(CX / "step8.py")
    assert "n_streams" in step8_src, "Step 8 的 S 维必须来自 n_streams"
    assert "1.0 / 4" not in compiler_src and "1.0/4" not in compiler_src


# ---------------------------------------------------------------------------
# D3：层组 / 扫描集与 profile 的层数一致
# ---------------------------------------------------------------------------
FULL_ATTN_40 = tuple(range(3, 40, 4))
FULL_ATTN_48 = tuple(range(3, 48, 4))


def test_d3_production_full_attention_indices_follow_40_layers():
    for key in ("qwen3.6-35b-a3b", "qwen4-35b-a3b"):
        profile = get_profile(key)
        assert profile.num_layers == 40
        assert profile.full_attention_indices == FULL_ATTN_40
        assert profile.qsa_layer_indices == FULL_ATTN_40      # 旧键别名


def test_d3_legacy_baseline_keeps_48_layer_scan_set():
    legacy = get_profile("qwen3.8-flash-next")
    assert legacy.is_legacy_doc_baseline is True
    assert legacy.num_layers == 48
    assert legacy.full_attention_indices == FULL_ATTN_48


@pytest.mark.parametrize(
    "key", ["qwen3.6-35b-a3b", "qwen4-35b-a3b", "qwen3.8-flash-next"]
)
def test_d3_scan_sets_stay_inside_num_layers(key):
    profile = get_profile(key)
    gdn = set(profile.gdn_scan_set)
    qsa = set(profile.qsa_scan_set)
    assert gdn and qsa
    assert max(gdn | qsa) < profile.num_layers, "扫描集最大层必须 < num_layers"
    assert qsa <= set(profile.full_attention_indices)
    assert not (gdn & set(profile.full_attention_indices))
    assert all(1 <= layer < profile.num_layers for layer in gdn | qsa)
    lo, hi = profile.default_steer_layer_range
    assert 1 <= lo <= hi < profile.num_layers
    assert profile.validate() == []


# ---------------------------------------------------------------------------
# D4：禁止「重复计入失效因子」的 §5.3 推导式
# ---------------------------------------------------------------------------
FORBIDDEN_GAIN_FORMS = (
    "g_a+1/g_a-2",
    "ga+1/ga-2",
    "g_a+1.0/g_a-2.0",
    "1/g_a-2",
    "1/ga-2",
)


def test_d4_no_duplicated_gain_factor_formula():
    offenders: list[str] = []
    for name, source in _py_sources().items():
        squeezed = re.sub(r"\s+", "", _strip_py_comments_and_docstrings(source))
        for form in FORBIDDEN_GAIN_FORMS:
            if form in squeezed:
                offenders.append(f"{name}: {form}")
    assert not offenders, "出现重复计入失效因子的推导式（D4）: " + ", ".join(offenders)


def test_d4_compose_step_damps_deviation_from_p_bar():
    py_code = _strip_py_comments_and_docstrings(_read(CX / "scalar.py"))
    assert "p_dev_f - p_bar_f" in py_code, "阻尼项必须是 (p_dev − p̄)"
    assert "gm1" in py_code and "alpha_abs" in py_code

    cpp_code = _strip_cpp_comments(_read(SCALAR_HPP))
    assert "p_in - p_bar" in cpp_code
    assert "g - 1.0f" in cpp_code


# ---------------------------------------------------------------------------
# D5：τ=0 的行为语义
# ---------------------------------------------------------------------------
def test_d5_tau_zero_still_caps_positive_projection():
    dim = 8
    direction = np.zeros(dim, dtype=np.float64)
    direction[0] = 1.0
    unit = InjectUnit(
        layer=5,
        dir_slot=1,
        layer_group=0,
        alpha_abs=1.0,
        g=1.0,
        g_raw=1.0,
        p_bar=0.0,
        inv_sigma=1.0,
        clamp_lo=-1e6,
        clamp_hi=1e6,
        write_weight=(1.0,),
    )
    result = apply_step8(
        Step8Input(
            H=np.ones((1, 1, dim), dtype=np.float64),
            units=[unit],
            dir_vectors={1: direction},
            p_dev=np.zeros((1, 1), dtype=np.float64),
            assistant_axis=direction,
            omega_layer=np.asarray([1.0], dtype=np.float64),
            tau=0.0,                     # τ=0 合法
            epsilon=0.5,
        )
    )

    projection = float(np.sum(result.s[0] * result.dH_pre[0] @ direction))
    assert projection > 0.0
    assert result.delta[0] > 0.0, "τ=0 且 q>0 时 δ>0（capping 照常执行，D5）"
    assert result.lam[0] >= 0.0


def test_d5_non_positive_p99_marks_triggerable_false():
    profile = get_profile("qwen4-35b-a3b")
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        profile,
        {
            0: [-0.3 - 0.01 * i for i in range(30)],      # p99 ≤ 0
            1: [0.2 + 0.01 * i for i in range(30)],
        },
    )

    assert tau_gdn == 0.0, "p99≤0 → τ_g = max(0, p99) = 0"
    assert meta["groups"]["GDN"]["p99"] <= 0.0
    assert meta["groups"]["GDN"]["triggerable"] is False
    assert tau_qsa > 0.0
    assert meta["groups"]["QSA"]["triggerable"] is True
    assert len(meta_sha) == 64


def test_d5_calib_source_documents_triggerable_semantics():
    source = _read(CX / "calib.py")
    assert "triggerable" in source and "p99" in source
    # meta 语义必须显式写明「不是 capping 不触发」
    assert "不是" in source or "not " in source


# ---------------------------------------------------------------------------
# D6：单一 header / 无内联 clamp / 无 fast-math
# ---------------------------------------------------------------------------
def test_d6_single_header_holds_both_scalar_steps():
    code = _strip_cpp_comments(_read(SCALAR_HPP))
    assert re.search(r"void\s+clamp_step\s*\(", code), "clamp_step 缺失"
    assert re.search(r"void\s+compose_step\s*\(", code), "compose_step 缺失"
    assert code.count("__host__ __device__") >= 2, "两个标量核必须同为 host+device"

    definers = [
        path.name
        for path in sorted((ROOT / "include").rglob("*.hpp"))
        if re.search(
            r"void\s+compose_step\s*\(",
            _strip_cpp_comments(path.read_text(encoding="utf-8")),
        )
    ]
    assert definers == ["scalar_step.hpp"], f"compose_step 必须只有单一 header 定义: {definers}"


def test_d6_kernel_never_inlines_clamp():
    code = _strip_cpp_comments(_read(APPLY_CU))
    assert "compose_step(" in code, "kernel 必须调用 compose_step()"
    assert "clamp_step(" in code, "Step 4 必须复用 clamp_step()"
    assert not re.search(r"(?<![A-Za-z0-9_])clamp\s*\(", code), "kernel 出现内联 clamp() 公式"
    assert not re.search(r"\bg\s*-\s*1\.0f", code), "kernel 出现内联 (g−1) 阻尼项"


def test_d6_build_and_sources_forbid_fast_math():
    for path, strip in (
        (BUILD_PS1, _strip_ps_comments),
        (SCALAR_HPP, _strip_cpp_comments),
        (APPLY_CU, _strip_cpp_comments),
    ):
        code = strip(_read(path))
        assert "--use_fast_math" not in code, f"{path.name} 出现 --use_fast_math"
        assert "-ffast-math" not in code, f"{path.name} 出现 -ffast-math"


# ---------------------------------------------------------------------------
# D7：mapping_GA 可版本化 + 哈希稳定
# ---------------------------------------------------------------------------
MAPPING_COEFF_KEYS = (
    "alpha_scale",
    "mu_ref",
    "gain_scale",
    "p_ref_valence",
    "g_raw_floor",
)

#: `mapping_GA.json` 的落盘位置（仓库根 / 演示产物）；都没有时退回服务端默认映射
MAPPING_GA_CANDIDATES = (
    MAPPING_GA_JSON,
    ROOT / "data" / "generated" / "demo" / "mapping_GA.json",
)


def _mapping_ga_docs() -> list[tuple[Path | None, dict]]:
    """`mapping_GA.json` 落盘内容；文件尚未生成时取服务端确定性默认映射。"""
    docs: list[tuple[Path | None, dict]] = []
    for path in MAPPING_GA_CANDIDATES:
        if path.is_file():
            doc = json.loads(path.read_text(encoding="utf-8"))
            assert isinstance(doc, dict), f"{path} 顶层必须是对象"
            docs.append((path, doc))
    return docs or [(None, default_mapping_ga())]


def test_d7_mapping_ga_has_version_and_five_coefficients():
    for path, doc in _mapping_ga_docs():
        where = str(path) if path is not None else "<default_mapping_ga>"
        assert "version" in doc, f"{where} 缺 version"
        assert int(doc["version"]) >= 1, where
        for key in MAPPING_COEFF_KEYS:
            assert key in doc, f"{where} 缺系数键 {key}"
        assert set(doc) == {"version", *MAPPING_COEFF_KEYS}, f"{where} 键集合异常: {sorted(doc)}"


def test_d7_mapping_ga_sha256_is_stable_and_version_sensitive():
    for path, doc in _mapping_ga_docs():
        where = str(path) if path is not None else "<default_mapping_ga>"
        first = mapping_ga_sha256(doc)
        second = mapping_ga_sha256(dict(doc))
        assert len(first) == 64, where
        assert first == second, f"{where}: 同一 mapping_GA 两次哈希必须相同（禁止抖动）"

        changed = dict(doc)
        changed["alpha_scale"] = float(doc["alpha_scale"]) + 0.01
        assert mapping_ga_sha256(changed) != first, f"{where}: 改 alpha_scale 必须换哈希（触发重放）"

        # 结构校验 + 归一化后哈希不变（version 强制 int）
        assert mapping_ga_sha256(MappingGAConfig.from_dict(doc)) == first, where
        assert MappingGAConfig.from_dict(doc).to_dict() == {k: doc[k] for k in doc}, where


# ---------------------------------------------------------------------------
# D8：profile 数字与 HF config 实值一致；TTFT 不绑旧硬件
# ---------------------------------------------------------------------------
def test_d8_profile_numbers_match_hf_config():
    qwen36 = get_profile("qwen3.6-35b-a3b")
    assert qwen36.num_layers == 40
    assert qwen36.hidden_size == 2048
    assert qwen36.num_experts == 256
    assert qwen36.experts_per_tok == 8
    assert qwen36.max_position_embeddings == 262144
    assert qwen36.n_streams == 1
    assert qwen36.ple is None and qwen36.ngram is None

    qwen4 = get_profile("qwen4-35b-a3b")
    assert qwen4.num_layers == 40
    assert qwen4.hidden_size == 2048
    assert qwen4.num_experts == 256
    assert qwen4.experts_per_tok == 8
    assert qwen4.max_position_embeddings == 1048576
    assert qwen4.n_streams == 4
    # PLE@layer2（embed 2048）
    assert qwen4.ple is not None
    assert tuple(qwen4.ple.layer_ids) == (2,)
    assert qwen4.ple.embed_dim == 2048
    # n-gram 词表 10M
    assert qwen4.ngram is not None
    assert qwen4.ngram.vocab_size_base == 10_000_000
    assert qwen4.ngram.ngram_size == 3


def test_d8_default_ttft_breakdown_sums_by_critical_basis():
    breakdown = dict(DEFAULT_TTFT_BREAKDOWN_MS)
    total = round(sum(breakdown.values()), 3)
    check_ttft_breakdown(breakdown, total, "critical")
    assert sum(breakdown.values()) == pytest.approx(total, abs=1e-9)

    # 旧硬件数字不得作为验收常量（D8）
    api_src = _read(CX / "api.py")
    for legacy in ("111.33", "28.8", "2560"):
        assert legacy not in api_src, f"api.py 出现旧基线数字 {legacy}"


# ---------------------------------------------------------------------------
# 17 字段回放契约 / 审计字段清单
# ---------------------------------------------------------------------------
DOCUMENTED_REPLAY_FIELDS = (
    "unit_key",
    "layer",
    "dir_slot",
    "unit_role",
    "token_idx",
    "g_tag",
    "g",
    "g_a",
    "alpha_abs",
    "p_dev",
    "p_bar",
    "clamp_lo",
    "clamp_hi",
    "p_pre",
    "p_tgt",
    "hit_lo",
    "hit_hi",
)


def test_replay_row_contract_is_exactly_17_documented_fields():
    assert len(ReplayRow.FIELDS) == 17
    assert len(set(ReplayRow.FIELDS)) == 17
    assert set(ReplayRow.FIELDS) == set(DOCUMENTED_REPLAY_FIELDS)
    assert tuple(ReplayRow.FIELDS) == DOCUMENTED_REPLAY_FIELDS


def test_audit_field_list_carries_hash_chain():
    assert len(set(AUDIT_FIELDS)) == len(AUDIT_FIELDS)
    for key in (
        "compat_sha256",
        "chat_template_sha256",
        "dir_registry_sha256",
        "mapping_GA_sha256",
        "assistant_axis_sha256",
        "omega_tilde_layer_sha256",
        "tau_calib_meta_sha256",
    ):
        assert key in AUDIT_FIELDS, f"审计字段清单缺 {key}"
