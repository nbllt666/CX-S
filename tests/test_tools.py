"""工具脚本测试（Task 8）：HF 元数据对账（fetch_model_meta）+ 演示数据（make_demo_data）。"""

from __future__ import annotations

import importlib.util
import json
import logging
import math
import sys
from pathlib import Path

import numpy as np
import pytest

from cx_steer.calib import load_calib, validate_calib
from cx_steer.canonical import file_sha256
from cx_steer.compat import (
    compute_assistant_axis_sha256,
    load_compat,
    validate_compat,
)
from cx_steer.ids import dir_registry_sha256, load_pairs
from cx_steer.presets import default_mapping_ga, mapping_ga_sha256
from cx_steer.profiles import get_profile
from cx_steer.scalar import f32_bits
from cx_steer.types import ReplayRow

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"


def _load_tool(name: str):
    """按路径加载 tools/<name>.py（tools 不是包，避免污染共享命名空间）。"""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    path = TOOLS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"cx_tools_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FETCH = _load_tool("fetch_model_meta")
DEMO = _load_tool("make_demo_data")

SEED = 7


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def demo(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("demo_qwen4")
    assert DEMO.main(["--model", "qwen4:35a3b", "--out", str(out), "--seed", str(SEED)]) == 0
    return out


@pytest.fixture(scope="module")
def profile_qwen4():
    return get_profile("qwen4:35a3b")


@pytest.fixture(scope="module")
def profile_qwen36():
    return get_profile("qwen3.6:35a3b")


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _axis_tensors(axes_doc, profile):
    return [axes_doc["layers"][str(layer)] for layer in range(1, profile.num_layers)]


def _config_snapshot(profile) -> dict:
    """按 profiles 数据构造与 HF config.json 等价的快照（嵌套 text_config）。"""
    cfg = {
        "architectures": [profile.architecture],
        "model_type": profile.base_model_type,
        "num_hidden_layers": profile.num_layers,
        "hidden_size": profile.hidden_size,
        "layer_types": list(profile.layer_types),
        "full_attention_interval": FETCH.profile_full_attention_interval(profile),
        "num_experts": profile.num_experts,
        "num_experts_per_tok": profile.experts_per_tok,
        "moe_intermediate_size": profile.moe_intermediate_size,
        "shared_expert_intermediate_size": profile.shared_expert_intermediate_size,
        "num_attention_heads": profile.num_attention_heads,
        "num_key_value_heads": profile.num_key_value_heads,
        "head_dim": profile.head_dim,
        "linear_num_key_heads": profile.linear_num_key_heads,
        "linear_num_value_heads": profile.linear_num_value_heads,
        "linear_key_head_dim": profile.linear_key_head_dim,
        "linear_value_head_dim": profile.linear_value_head_dim,
        "linear_conv_kernel_dim": profile.linear_conv_kernel_dim,
        "vocab_size": profile.vocab_size,
        "max_position_embeddings": profile.max_position_embeddings,
        "mtp_num_hidden_layers": profile.mtp_num_hidden_layers,
    }
    if profile.n_streams > 1:
        cfg["hc_count"] = profile.n_streams
        cfg["hc_lowrank"] = profile.hc_lowrank
    if profile.ple is not None:
        cfg["ple_embed_dim"] = profile.ple.embed_dim
        cfg["ple_layer_ids"] = list(profile.ple.layer_ids)
        cfg["ple_conv_kernel_size"] = profile.ple.conv_kernel_size
    if profile.ngram is not None:
        cfg["ngram_size"] = profile.ngram.ngram_size
        cfg["ngram_vocab_size_base"] = profile.ngram.vocab_size_base
        cfg["ngram_heads_per_ngram"] = profile.ngram.heads_per_ngram
        cfg["ngram_split_parts"] = profile.ngram.split_parts
        cfg["ngram_vocab_divisible_by"] = profile.ngram.vocab_divisible_by
    if profile.indexer is not None:
        cfg["indexer_budget"] = profile.indexer.budget
        cfg["indexer_compress_ratio"] = profile.indexer.compress_ratio
        cfg["indexer_head_dim"] = profile.indexer.head_dim
        cfg["indexer_kv_heads"] = profile.indexer.kv_heads
        cfg["indexer_n_heads"] = profile.indexer.n_heads
    return {"text_config": cfg}


# --------------------------------------------------------------------------
# a. pairs.json
# --------------------------------------------------------------------------
def test_pairs_schema_and_k_add_ignored(demo: Path, caplog):
    doc = _read_json(demo / "pairs.json")
    assert "k_add" in doc, "演示数据必须故意保留 k_add 键（验证被忽略 + 告警）"

    with caplog.at_level(logging.WARNING):
        registry = load_pairs(doc)
    assert any("k_add" in record.getMessage() for record in caplog.records)

    assert len(registry.pairs) == 3
    assert registry.pairs["calm_pair"].mode.value == 0  # bipolar
    assert registry.pairs["calm_pair"].cos == pytest.approx(-0.97)
    assert registry.pairs["valence_pair"].mode.value == 1
    assert registry.pairs["focus_pair"].mode.value == 1
    assert all(0 <= slot < 16 for slot in registry.slots.values())
    assert len(set(registry.slots.values())) == len(registry.slots)

    # k_add 不进 dir_registry_sha256
    stripped = {k: v for k, v in doc.items() if k != "k_add"}
    assert dir_registry_sha256(load_pairs(stripped)) == dir_registry_sha256(registry)

    manifest = _read_json(demo / "manifest.json")
    assert manifest["contract_hashes"]["dir_registry_sha256"] == dir_registry_sha256(registry)
    assert manifest["pairs_summary"]["k_add_ignored"] is True


# --------------------------------------------------------------------------
# b. calib.json
# --------------------------------------------------------------------------
def test_calib_validates(demo: Path, profile_qwen4):
    calib = load_calib(demo / "calib.json")
    validate_calib(profile_qwen4, calib)

    want_layers = sorted(set(profile_qwen4.gdn_scan_set) | set(profile_qwen4.qsa_scan_set))
    assert sorted(int(layer) for layer in calib["layers"]) == want_layers
    assert calib["num_layers"] == profile_qwen4.num_layers
    assert calib["hidden_size"] == profile_qwen4.hidden_size

    for key, item in calib["layers"].items():
        assert 0.5 <= item["sigma"] <= 2.0
        assert item["layer_group"] == ("QSA" if int(key) % 4 == 3 else "GDN")
        assert math.isfinite(item["p_bar"]) and math.isfinite(item["h_norm"])

    meta = calib["tau_calib_meta"]
    assert meta["groups"]["GDN"]["sample_size"] == DEMO.Q_SAMPLES
    assert meta["groups"]["QSA"]["sample_size"] == DEMO.Q_SAMPLES
    assert calib["tau_gdn"] > 0.0 and calib["tau_qsa"] > 0.0
    assert len(calib["tau_calib_meta_sha256"]) == 64


# --------------------------------------------------------------------------
# c/d/e. mapping_GA / axes / compat
# --------------------------------------------------------------------------
def test_axes_are_unit_vectors(demo: Path, profile_qwen4):
    axes = _read_json(demo / "axes.json")
    assert axes["num_layers"] == profile_qwen4.num_layers
    assert axes["hidden_size"] == profile_qwen4.hidden_size
    assert len(axes["layers"]) == profile_qwen4.num_layers - 1
    assert "layer 0" in axes["definition"]
    for layer in range(1, profile_qwen4.num_layers):
        vec = axes["layers"][str(layer)]
        assert len(vec) == profile_qwen4.hidden_size
        norm = float(np.linalg.norm(np.asarray(vec, dtype=np.float32)))
        assert norm == pytest.approx(1.0, abs=1e-5)


def test_compat_validates(demo: Path, profile_qwen4):
    compat = load_compat(demo / "compat.json")
    calib = load_calib(demo / "calib.json")
    axes = _read_json(demo / "axes.json")
    mapping = _read_json(demo / "mapping_GA.json")
    assert mapping == default_mapping_ga()

    validate_compat(
        compat,
        profile_qwen4,
        dir_registry_sha256=dir_registry_sha256(load_pairs(_read_json(demo / "pairs.json"))),
        mapping_GA_sha256=mapping_ga_sha256(mapping),
        axis_tensors=_axis_tensors(axes, profile_qwen4),
        tau_gdn=calib["tau_gdn"],
        tau_qsa=calib["tau_qsa"],
        tau_calib_meta_sha256=calib["tau_calib_meta_sha256"],
    )
    assert compat["projection_path"] == "B_uniform"
    assert compat["chat_template_sha256"] == "0" * 64
    assert compat["hc_count"] == 4 and compat["num_layers"] == 40
    assert compat["mapping_GA_sha256"] == mapping_ga_sha256(mapping)
    assert compat["assistant_axis_sha256"] == compute_assistant_axis_sha256(
        profile_qwen4,
        _axis_tensors(axes, profile_qwen4),
        calib["tau_gdn"],
        calib["tau_qsa"],
        calib["tau_calib_meta_sha256"],
    )
    assert _read_json(demo / "manifest.json")["contract_hashes"]["compat_sha256"] == compat["sha256"]


# --------------------------------------------------------------------------
# f. probe / replay
# --------------------------------------------------------------------------
def test_probe_set_and_activations(demo: Path, profile_qwen4):
    probe = _read_json(demo / "probe_set.json")
    layer = int(profile_qwen4.qsa_scan_set[0])
    assert probe["unit_key"] == f"L{layer}-S0-R0"
    assert probe["layer"] == layer
    assert probe["dir_slot"] == 0 and probe["unit_role"] == 0
    assert probe["alpha_abs"] == pytest.approx(0.4)
    assert probe["kappa"] == pytest.approx(0.9)
    assert probe["rounds"] == {"control": {"g_raw": 1.0}, "damped": {"g_raw": 0.45}}

    rows = _read_jsonl(demo / "probe_activations.jsonl")
    assert len(rows) == DEMO.PROBE_TOKENS
    assert [r["token_idx"] for r in rows] == list(range(DEMO.PROBE_TOKENS))
    assert all(r["unit_key"] == probe["unit_key"] for r in rows)
    assert all(r["p_bar"] == probe["p_bar"] for r in rows)
    assert all(r["inv_sigma"] == probe["inv_sigma"] for r in rows)
    sigma = 1.0 / probe["inv_sigma"]
    p_dev = np.asarray([r["p_dev"] for r in rows], dtype=np.float64)
    assert p_dev.mean() == pytest.approx(probe["p_bar"] + 0.2 * sigma, abs=1e-5)
    assert p_dev.std() == pytest.approx(sigma, rel=0.25)


def test_replay_rows_contract(demo: Path):
    rows = _read_jsonl(demo / "replay_p_pre.jsonl")
    assert len(rows) == 2 * DEMO.PROBE_TOKENS
    for row in rows:
        assert list(row) == list(ReplayRow.FIELDS)
        assert len(row) == 17
        assert f32_bits(row["g"]) == f32_bits(row["g_a"])
        assert row["unit_role"] == 0
    assert [r["g_tag"] for r in rows[: DEMO.PROBE_TOKENS]] == ["control"] * DEMO.PROBE_TOKENS
    assert [r["g_tag"] for r in rows[DEMO.PROBE_TOKENS :]] == ["damped"] * DEMO.PROBE_TOKENS
    assert {r["g"] for r in rows[: DEMO.PROBE_TOKENS]} == {1.0}

    ref = _read_json(demo / "replay_p_pre.jsonl.ref.json")
    assert ref["sha256"] == file_sha256(str(demo / "replay_p_pre.jsonl"))
    assert ref["probe_set_sha256"] == file_sha256(str(demo / "probe_set.json"))
    assert ref["activations_sha256"] == file_sha256(str(demo / "probe_activations.jsonl"))


# --------------------------------------------------------------------------
# 编译样例（write_weight 流数参数化）
# --------------------------------------------------------------------------
def test_compile_sample_write_weight_length(demo: Path, profile_qwen4):
    sample = _read_json(demo / "compile_sample.json")
    assert sample["n_streams"] == profile_qwen4.n_streams == 4
    assert sample["projection_path"] == "B_uniform"
    assert sample["write_weight_lengths"] == [4, 4, 4]
    for unit in sample["units"]:
        assert len(unit["write_weight"]) == 4
        assert sum(unit["write_weight"]) == pytest.approx(1.0, abs=1e-6)
    assert len(sample["omega_tilde_layer"]) == profile_qwen4.num_layers
    assert all(len(row) == 4 for row in sample["omega_tilde_layer"])
    assert len(sample["tau_layer"]) == profile_qwen4.num_layers


# --------------------------------------------------------------------------
# g. manifest
# --------------------------------------------------------------------------
def test_manifest_hashes_match_files(demo: Path, profile_qwen4):
    manifest = _read_json(demo / "manifest.json")
    assert manifest["model_tag"] == profile_qwen4.model_tag
    assert isinstance(manifest["generated_at"], str) and manifest["generated_at"]
    assert manifest["file_count"] == len(manifest["files"]) == len(DEMO.DEMO_FILES)
    assert {entry["path"] for entry in manifest["files"]} == set(DEMO.DEMO_FILES)
    for entry in manifest["files"]:
        path = demo / entry["path"]
        assert path.exists()
        assert entry["sha256"] == file_sha256(str(path))
        assert entry["bytes"] == path.stat().st_size


def test_demo_is_deterministic(tmp_path):
    out = tmp_path / "demo"
    argv = ["--model", "qwen4:35a3b", "--out", str(out), "--seed", str(SEED)]
    assert DEMO.main(argv) == 0
    first = {
        path.name: file_sha256(str(path))
        for path in sorted(out.iterdir())
        if path.name != "manifest.json"
    }
    assert DEMO.main(argv) == 0
    second = {
        path.name: file_sha256(str(path))
        for path in sorted(out.iterdir())
        if path.name != "manifest.json"
    }
    assert first == second

    manifest_a = _read_json(out / "manifest.json")
    assert DEMO.main(argv) == 0
    manifest_b = _read_json(out / "manifest.json")
    manifest_a.pop("generated_at")
    manifest_b.pop("generated_at")
    assert manifest_a == manifest_b


# --------------------------------------------------------------------------
# 单流模型（qwen3.6）：write_weight 长度 1
# --------------------------------------------------------------------------
def test_qwen36_single_stream_demo(tmp_path, profile_qwen36):
    out = tmp_path / "demo36"
    assert DEMO.main(["--model", "qwen3.6:35a3b", "--out", str(out), "--seed", str(SEED)]) == 0
    assert {path.name for path in out.iterdir()} == set(DEMO.DEMO_FILES) | {"manifest.json"}

    compat = load_compat(out / "compat.json")
    calib = load_calib(out / "calib.json")
    validate_compat(
        compat,
        profile_qwen36,
        tau_gdn=calib["tau_gdn"],
        tau_qsa=calib["tau_qsa"],
        tau_calib_meta_sha256=calib["tau_calib_meta_sha256"],
    )
    assert compat["hc_count"] == 1 and compat["hc_lowrank"] is None

    sample = _read_json(out / "compile_sample.json")
    assert sample["n_streams"] == 1
    assert sample["write_weight_lengths"] == [1, 1, 1]
    for unit in sample["units"]:
        assert len(unit["write_weight"]) == 1
        assert unit["write_weight"] == [1.0]
    assert all(len(row) == 1 for row in sample["omega_tilde_layer"])


# --------------------------------------------------------------------------
# fetch_model_meta：对账
# --------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["qwen3.6-35b-a3b", "qwen4-35b-a3b"])
def test_compare_profile_with_config_matches_snapshot(key):
    profile = get_profile(key)
    snapshot = _config_snapshot(profile)
    assert FETCH.compare_profile_with_config(profile, snapshot) == []

    # 只给 full_attention_interval（无 layer_types 列表）也应一致
    interval_only = dict(snapshot["text_config"])
    interval_only.pop("layer_types")
    assert FETCH.compare_profile_with_config(profile, {"text_config": interval_only}) == []


def test_compare_profile_with_config_detects_hidden_size_drift(profile_qwen4):
    snapshot = _config_snapshot(profile_qwen4)
    snapshot["text_config"]["hidden_size"] = 4096
    diffs = FETCH.compare_profile_with_config(profile_qwen4, snapshot)
    assert diffs
    assert any("hidden_size" in diff for diff in diffs)


def test_compare_profile_with_config_detects_missing_hc(profile_qwen4):
    snapshot = _config_snapshot(profile_qwen4)
    snapshot["text_config"].pop("hc_count")
    diffs = FETCH.compare_profile_with_config(profile_qwen4, snapshot)
    assert any("hc_count" in diff for diff in diffs)


def test_fetch_offline_writes_embedded_snapshots(tmp_path, profile_qwen4):
    out = tmp_path / "meta"
    assert FETCH.main(["--offline", "--out", str(out)]) == 0

    for key in ("qwen3.6-35b-a3b", "qwen4-35b-a3b"):
        path = out / f"{key}.json"
        assert path.exists()
        snapshot = _read_json(path)
        assert snapshot["_source"] == "embedded"
        assert snapshot["_source_url"].startswith("https://huggingface.co/")
        assert len(snapshot["_sha256"]) == 64
        assert snapshot["_fetched_at"]
        assert snapshot["text_config"]
        assert snapshot["raw_config"]["text_config"]
        profile = get_profile(key)
        assert FETCH.compare_profile_with_config(profile, snapshot["text_config"]) == []

    # 二次运行读既有快照，不重写
    before = file_sha256(str(out / "qwen4-35b-a3b.json"))
    assert FETCH.main(["--offline", "--out", str(out)]) == 0
    assert file_sha256(str(out / "qwen4-35b-a3b.json")) == before

    assert (out / "qwen4-35b-a3b.json").exists()
    assert profile_qwen4.key == "qwen4-35b-a3b"


def test_fetch_online_drift_exits_1(tmp_path, profile_qwen4, monkeypatch):
    drifted = _config_snapshot(profile_qwen4)["text_config"]
    drifted["hidden_size"] = 4096
    payload = json.dumps({"text_config": drifted})

    def fake_fetch(model_id: str):
        return payload, f"https://huggingface.co/{model_id}/raw/main/config.json"

    monkeypatch.setattr(FETCH, "fetch_raw_config", fake_fetch)
    assert FETCH.main(["--out", str(tmp_path)]) == 1

    snapshot = _read_json(tmp_path / "qwen4-35b-a3b.json")
    assert snapshot["_source"] == "hf"
    assert snapshot["_source_url"].endswith("/raw/main/config.json")
    assert len(snapshot["_sha256"]) == 64
    assert snapshot["raw_config"]["text_config"]["hidden_size"] == 4096
    assert FETCH.compare_profile_with_config(profile_qwen4, snapshot["text_config"])
