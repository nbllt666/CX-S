"""`tools/calibrate_from_residuals.py` 的单测：合成残差恢复已知方向、σ 单调、哈希可复现。

口径：残差 dump 的数值语义（`[layer][token][dim]` f32）在这里用内存数组直接构造，
不依赖 GPU / 引擎；真实 dump 的形状校验由 `load_dumps()` 的字节数断言覆盖。
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cx_steer.ids import dir_registry_sha256, load_pairs  # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import calibrate_from_residuals as cal  # noqa: E402

LAYERS = 3
TOKENS = 6
HIDDEN = 8


def _dump(name: str, data: np.ndarray) -> cal.Dump:
    return cal.Dump(name=name, path=Path(name + ".bin"), data=np.asarray(data, dtype=np.float32))


def _synth(unit: np.ndarray, scale: float, *, sign: float, rng: np.random.Generator) -> np.ndarray:
    base = sign * unit[None, None, :] * (2.0 if sign > 0 else 1.0)
    noise = rng.normal(0.0, scale, size=(LAYERS, TOKENS, HIDDEN))
    return base + noise


def test_direction_recovers_known_unit_vector() -> None:
    rng = np.random.default_rng(7)
    unit = rng.normal(size=HIDDEN)
    unit /= np.linalg.norm(unit)
    dumps = {}
    for idx in range(12):
        dumps[f"axis_p_{idx:02d}"] = _dump(f"axis_p_{idx:02d}", _synth(unit, 0.02, sign=1.0, rng=rng))
        dumps[f"axis_n_{idx:02d}"] = _dump(f"axis_n_{idx:02d}", _synth(unit, 0.02, sign=-1.0, rng=rng))

    recovered = cal.direction(
        dumps, sorted(n for n in dumps if n.startswith("axis_p_")), sorted(n for n in dumps if n.startswith("axis_n_")),
        tail=TOKENS,
    )
    for layer in range(LAYERS):
        cos = float(np.dot(recovered[layer], unit))
        assert cos >= 0.999, f"layer {layer}: cos={cos}"
        assert math.isclose(float(np.linalg.norm(recovered[layer])), 1.0, rel_tol=1e-6)


def test_layer_stats_sigma_grows_with_noise() -> None:
    rng = np.random.default_rng(11)
    axis = np.zeros((LAYERS, HIDDEN))
    axis[:, 0] = 1.0
    quiet = {f"p_{i:02d}": _dump(f"p_{i:02d}", _synth(axis[0], 0.01, sign=1.0, rng=rng)) for i in range(8)}
    loud = {f"p_{i:02d}": _dump(f"p_{i:02d}", _synth(axis[0], 0.5, sign=1.0, rng=rng)) for i in range(8)}

    quiet_stats, quiet_p = cal.layer_stats(quiet, axis, [0], tail=TOKENS)
    loud_stats, loud_p = cal.layer_stats(loud, axis, [0], tail=TOKENS)

    assert quiet_stats[0].sigma < loud_stats[0].sigma
    assert quiet_p[0].size == TOKENS * len(quiet)
    assert quiet_stats[0].p_bar == pytest.approx(float(quiet_p[0].mean()))


def test_load_dumps_checks_shape_and_magic(tmp_path: Path) -> None:
    data = np.zeros((LAYERS, TOKENS, HIDDEN), dtype=np.float32)
    (tmp_path / "probe_a.bin").write_bytes(data.tobytes())
    (tmp_path / "probe_a.json").write_text(
        json.dumps(
            {
                "magic": cal.RESIDUAL_MAGIC,
                "v": 1,
                "hidden": HIDDEN,
                "num_layers": LAYERS,
                "tokens": TOKENS,
                "layout": "[layer][token][dim]",
                "dtype": "f32",
                "ids": [1, 2, 3],
            }
        ),
        encoding="utf-8",
    )
    dumps = cal.load_dumps(tmp_path)
    assert list(dumps) == ["probe_a"]
    assert dumps["probe_a"].data.shape == (LAYERS, TOKENS, HIDDEN)

    del dumps  # Windows：memmap 仍持有句柄，先释放再截断
    with (tmp_path / "probe_a.bin").open("r+b") as fh:
        fh.truncate(8)  # 截断 → 形状不符
    with pytest.raises(ValueError, match=r"\[layer\]\[token\]\[dim\]"):
        cal.load_dumps(tmp_path)


def test_direction_is_deterministic() -> None:
    rng = np.random.default_rng(23)
    unit = np.zeros(HIDDEN)
    unit[3] = 1.0
    dumps = {}
    for idx in range(4):
        dumps[f"p_{idx:02d}"] = _dump(f"p_{idx:02d}", _synth(unit, 0.05, sign=1.0, rng=rng))
        dumps[f"n_{idx:02d}"] = _dump(f"n_{idx:02d}", _synth(unit, 0.05, sign=-1.0, rng=rng))
    first = cal.direction(dumps, sorted(n for n in dumps if n.startswith("p_")), sorted(n for n in dumps if n.startswith("n_")), tail=TOKENS)
    second = cal.direction(dumps, sorted(n for n in dumps if n.startswith("p_")), sorted(n for n in dumps if n.startswith("n_")), tail=TOKENS)
    assert np.array_equal(first, second)


def test_tau_grows_with_spread() -> None:
    """τ = max(0, p99(|q|))：样本越散，τ 越大（同一分位口径）。"""
    from cx_steer.calib import calibrate_tau
    from cx_steer.profiles import get_profile

    profile = get_profile("qwen3.6:35a3b")
    rng = np.random.default_rng(5)
    narrow = {0: np.abs(rng.normal(0.0, 0.1, 400)).tolist(), 1: np.abs(rng.normal(0.0, 0.1, 400)).tolist()}
    wide = {0: np.abs(rng.normal(0.0, 1.0, 400)).tolist(), 1: np.abs(rng.normal(0.0, 1.0, 400)).tolist()}
    tau_narrow = calibrate_tau(profile, narrow, model_key=profile.key)[:2]
    tau_wide = calibrate_tau(profile, wide, model_key=profile.key)[:2]
    assert tau_wide[0] > tau_narrow[0]
    assert tau_wide[1] > tau_narrow[1]


def test_max_dirs_is_protocol_256() -> None:
    """槽位上界必须取协议常量 256（旧 `max_dirs=16` 由加载侧只收紧，本工具不得再写死 16）。"""
    from cx_steer.ids import MAX_DIRS as PROTOCOL_MAX_DIRS

    assert cal.MAX_DIRS == PROTOCOL_MAX_DIRS == 256


def test_steer_vectors_declare_protocol_max_dirs() -> None:
    """`steer_vectors.json` 声明 `max_dirs=256`，且 `pairs.json` 解析出的 registry 同口径。"""
    from cx_steer.ids import MAX_DIRS as PROTOCOL_MAX_DIRS
    from cx_steer.profiles import get_profile

    profile = get_profile("qwen3.6:35a3b")
    axis = np.zeros((profile.num_layers, profile.hidden_size))
    axis[1, 0] = 1.0
    vector = np.zeros((profile.num_layers, profile.hidden_size))
    vector[1, 1] = 1.0
    doc = cal.build_steer_vectors(
        profile, axis, {"valence_pos": vector, "valence_neg": -vector}, seed=7
    )
    assert doc["max_dirs"] == PROTOCOL_MAX_DIRS == 256
    assert set(doc["directions"]) == {
        str(cal.SLOTS["valence_pos"]),
        str(cal.SLOTS["valence_neg"]),
    }
    pairs = cal.build_pairs_doc({key: 0.0 for key in cal.DIR_SOURCES})
    assert load_pairs(pairs).max_dirs == PROTOCOL_MAX_DIRS



def test_pairs_and_registry_hash_are_reproducible() -> None:
    cos = {key: -0.2 for key in cal.DIR_SOURCES}
    doc_a = cal.build_pairs_doc(cos)
    doc_b = cal.build_pairs_doc(dict(cos))
    assert doc_a == doc_b
    sha_a = dir_registry_sha256(load_pairs(doc_a))
    sha_b = dir_registry_sha256(load_pairs(json.loads(json.dumps(doc_b))))
    assert sha_a == sha_b
    assert len(load_pairs(doc_a).pairs) == len(cal.DIR_SOURCES)
    assert load_pairs(doc_a).slots["persona_character_pos"] == 0
    assert load_pairs(doc_a).slots["persona_narrative_pos"] == 2
