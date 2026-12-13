"""演示数据生成器：一套自洽的 pairs / calib / mapping_GA / axes / compat / probe / replay。

口径：
- 全部产物经 `cx_steer` 现有模块生成（`load_pairs` / `calibrate_tau` / `build_calib_json` /
  `default_mapping_ga` / `build_compat` / `run_replay` / `SteerCompiler`），**不绕过任何契约**；
- 同 seed 同字节（时间戳除外）：随机量一律 `np.random.default_rng(seed [+ 偏移])`；
- 生成后逐项自检（`validate_calib` / `validate_compat`），自检不过直接失败；
- `manifest.json` 记录全部产物的相对路径 + sha256 + model_tag + 生成时间 + 文件数，
  便于整体搬回 CX-O 后离线校验。

用法::

    python tools/make_demo_data.py --model qwen4:35a3b --out data/generated/demo --seed 7
    python tools/make_demo_data.py --model qwen3.6:35a3b --out data/generated/demo36
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # `python tools/make_demo_data.py` 时保证可 import cx_steer
    sys.path.insert(0, str(ROOT))

from cx_steer.calib import (  # noqa: E402
    build_calib_json,
    calibrate_tau,
    save_calib,
    validate_calib,
)
from cx_steer.canonical import file_sha256  # noqa: E402
from cx_steer.compiler import (  # noqa: E402
    CompileRequest,
    DirCoeff,
    LayerDirs,
    SteerCompiler,
)
from cx_steer.compat import build_compat, save_compat, validate_compat  # noqa: E402
from cx_steer.ids import dir_registry_payload, dir_registry_sha256, load_pairs  # noqa: E402
from cx_steer.presets import (  # noqa: E402
    default_mapping_ga,
    load_presets,
    mapping_ga_sha256,
)
from cx_steer.probe import load_activations, load_probe_set  # noqa: E402
from cx_steer.profiles import get_profile  # noqa: E402
from cx_steer.replay import run_replay  # noqa: E402
from cx_steer.types import CalibData, CalibLayer, ModelProfile, UnitRole  # noqa: E402

MANIFEST_SCHEMA_VERSION = 1
CHOICES: tuple[str, ...] = ("qwen4:35a3b", "qwen3.6:35a3b")
DEFAULT_OUT = "data/generated/demo"
DEFAULT_SEED = 7

#: 演示 pairs：3 对（independent / bipolar / independent），slot 全部 < MAX_DIRS(16)。
#: `k_add` 故意保留：契约要求运行时忽略（只取 preset.k_add）并告警。
PAIRS_DOC: dict[str, Any] = {
    "version": 1,
    "k_add": 2.5,
    "slots": {
        "valence_pos": 3,
        "valence_neg": 7,
        "calm_pos": 1,
        "calm_neg": 11,
        "focus_pos": 5,
        "focus_neg": 9,
    },
    "valence_pair": {
        "a": "valence_pos",
        "b": "valence_neg",
        "cos": -0.42,
        "mode": "independent",
        "layer_group": "QSA",
    },
    "calm_pair": {
        "a": "calm_pos",
        "b": "calm_neg",
        "cos": -0.97,
        "mode": "bipolar",
        "layer_group": "QSA",
    },
    "focus_pair": {
        "a": "focus_pos",
        "b": "focus_neg",
        "cos": -0.31,
        "mode": "independent",
        "layer_group": "GDN",
    },
}

DEMO_PRESET_DOC: dict[str, Any] = {
    "presets": [
        {
            "name": "demo-default",
            "version": 1,
            "k_add": 1.0,
            "epsilon": {"GDN": 0.05, "QSA": 0.05},
        }
    ],
    "agents": [{"agent_id": 1, "preset": "demo-default", "auto_authorize": False}],
}

PROBE_ALPHA_ABS = 0.4
PROBE_KAPPA = 0.9
PROBE_G_RAW = {"control": 1.0, "damped": 0.45}
PROBE_TOKENS = 128
PROBE_DIR_SLOT = 0
Q_SAMPLES = 200
Q_MEAN_GDN = 0.3
Q_MEAN_QSA = -0.2
Q_SIGMA = 0.1
CHAT_TEMPLATE_SHA = "0" * 64

F32 = np.float32


# --------------------------------------------------------------------------
# 小工具
# --------------------------------------------------------------------------
def _f32(x: float) -> float:
    return float(F32(x))


def _write_json(path: Path, doc: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(
                json.dumps(dict(row), ensure_ascii=False, separators=(",", ":")) + "\n"
            )
    return path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# a. pairs
# --------------------------------------------------------------------------
def make_pairs(out: Path) -> tuple[dict[str, Any], Any, str]:
    """落 pairs.json 并解析成 IdRegistry（`k_add` 按契约忽略 + 告警）。"""
    pairs_path = _write_json(out / "pairs.json", PAIRS_DOC)
    registry = load_pairs(PAIRS_DOC)  # k_add 触发 logging.warning（契约要求）
    payload = dir_registry_payload(registry)
    assert all("k_add" not in json.dumps(item) for item in payload), "k_add 不得进哈希"
    assert len(registry.slots) == 6 and len(registry.pairs) == 3
    return {"path": pairs_path}, registry, dir_registry_sha256(registry)


# --------------------------------------------------------------------------
# b. calib
# --------------------------------------------------------------------------
def make_calib(
    out: Path, profile: ModelProfile, seed: int
) -> tuple[dict[str, Any], CalibData]:
    """按扫描集抽样层生成 p̄/h_norm/σ，并用两桶 q 样本标定 τ。"""
    layers = sorted(set(profile.gdn_scan_set) | set(profile.qsa_scan_set))
    if not layers:
        raise ValueError(f"{profile.key} 未定义 gdn_scan_set / qsa_scan_set")

    rng = np.random.default_rng(seed)
    calib_layers: dict[int, CalibLayer] = {}
    for layer in layers:
        if layer not in profile.injectable_layers:
            raise ValueError(f"{profile.key}: 扫描层 {layer} 不可注入")
        calib_layers[layer] = CalibLayer(
            layer=int(layer),
            group=int(profile.group_of(layer)),
            p_bar=_f32(rng.uniform(-0.5, 0.5)),
            h_norm=_f32(rng.uniform(0.8, 1.2)),
            sigma=_f32(rng.uniform(0.5, 2.0)),
        )

    q_gdn = rng.normal(Q_MEAN_GDN, Q_SIGMA, Q_SAMPLES)
    q_qsa = rng.normal(Q_MEAN_QSA, Q_SIGMA, Q_SAMPLES)
    tau_gdn, tau_qsa, meta, meta_sha = calibrate_tau(
        profile,
        {0: [float(x) for x in q_gdn], 1: [float(x) for x in q_qsa]},
        model_key=profile.key,
    )

    calib = build_calib_json(profile, calib_layers, tau_gdn, tau_qsa, meta, meta_sha)
    validate_calib(profile, calib)
    save_calib(out / "calib.json", calib)
    calib_data = CalibData(
        layers=calib_layers,
        tau_gdn=float(tau_gdn),
        tau_qsa=float(tau_qsa),
        tau_calib_meta=dict(meta),
        tau_calib_meta_sha256=str(meta_sha),
    )
    return calib, calib_data


# --------------------------------------------------------------------------
# c. mapping_GA
# --------------------------------------------------------------------------
def make_mapping_ga(out: Path) -> tuple[dict[str, Any], str]:
    mapping = default_mapping_ga()
    _write_json(out / "mapping_GA.json", mapping)
    return mapping, mapping_ga_sha256(mapping)


# --------------------------------------------------------------------------
# d. axes
# --------------------------------------------------------------------------
def make_axes(out: Path, profile: ModelProfile, seed: int) -> tuple[dict[str, Any], list[list[float]]]:
    """每层（1..num_layers−1）一条确定性单位向量 â（float32 单位化）。"""
    axes: dict[str, list[float]] = {}
    for layer in range(1, profile.num_layers):
        rng = np.random.default_rng(seed * 1000 + layer)
        vec = rng.normal(size=profile.hidden_size)
        norm = float(np.linalg.norm(vec))
        if not math.isfinite(norm) or norm <= 0.0:
            raise ValueError(f"axes layer {layer}: 随机向量范数非法 {norm!r}")
        unit = (vec / norm).astype(F32)
        axes[str(layer)] = [float(x) for x in unit]

    axis_tensors = [axes[str(layer)] for layer in range(1, profile.num_layers)]
    doc = {
        "schema_version": 1,
        "model_key": profile.key,
        "num_layers": profile.num_layers,
        "hidden_size": profile.hidden_size,
        "definition": (
            "assistant_axis[ℓ]（ℓ=1..num_layers−1）为 float32 单位向量 â_ℓ ∈ ℝ^hidden；"
            "layer 0 无方向、零行不进哈希。"
            "compat.assistant_axis_sha256 = "
            "sha256(â_1‖…‖â_{num_layers−1} ‖ f32(τ_gdn) ‖ f32(τ_qsa) ‖ ascii(τ 标定 meta 哈希))"
        ),
        "layer0": "zero_row（不参与哈希，仅 compat 表语义）",
        "layers": axes,
    }
    _write_json(out / "axes.json", doc)
    return doc, axis_tensors


# --------------------------------------------------------------------------
# e. compat
# --------------------------------------------------------------------------
def make_compat(
    out: Path,
    profile: ModelProfile,
    *,
    dir_sha: str,
    mapping_sha: str,
    axis_tensors: list[list[float]],
    tau_gdn: float,
    tau_qsa: float,
    tau_meta_sha: str,
) -> dict[str, Any]:
    compat = build_compat(
        profile,
        projection_path="B_uniform",
        chat_template_sha256=CHAT_TEMPLATE_SHA,
        dir_registry_sha256=dir_sha,
        mapping_GA_sha256=mapping_sha,
        axis_tensors=axis_tensors,
        tau_gdn=tau_gdn,
        tau_qsa=tau_qsa,
        tau_calib_meta_sha256=tau_meta_sha,
    )
    save_compat(out / "compat.json", compat)
    validate_compat(
        compat,
        profile,
        dir_registry_sha256=dir_sha,
        mapping_GA_sha256=mapping_sha,
        axis_tensors=axis_tensors,
        tau_gdn=tau_gdn,
        tau_qsa=tau_qsa,
        tau_calib_meta_sha256=tau_meta_sha,
    )
    return compat


# --------------------------------------------------------------------------
# f. probe_set + probe_activations + replay
# --------------------------------------------------------------------------
def make_probe(
    out: Path, profile: ModelProfile, calib: Mapping[str, Any], seed: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    """单 unit（qsa_scan_set 首层）probe 集 + 128 token 冻结快照 + 两轮回放。"""
    if not profile.qsa_scan_set:
        raise ValueError(f"{profile.key} 未定义 qsa_scan_set")
    layer = int(profile.qsa_scan_set[0])
    layer_calib = calib["layers"][str(layer)]
    p_bar = float(layer_calib["p_bar"])
    sigma = float(layer_calib["sigma"])
    inv_sigma = _f32(1.0 / sigma)

    unit_key = f"L{layer}-S{PROBE_DIR_SLOT}-R{int(UnitRole.PRIMARY)}"
    probe_doc = {
        "unit_key": unit_key,
        "layer": layer,
        "dir_slot": PROBE_DIR_SLOT,
        "unit_role": int(UnitRole.PRIMARY),
        "alpha_abs": PROBE_ALPHA_ABS,
        "kappa": PROBE_KAPPA,
        "p_bar": p_bar,
        "inv_sigma": inv_sigma,
        "rounds": {
            "control": {"g_raw": PROBE_G_RAW["control"]},
            "damped": {"g_raw": PROBE_G_RAW["damped"]},
        },
        "negative_gain": False,
    }
    probe_path = _write_json(out / "probe_set.json", probe_doc)

    rng = np.random.default_rng(seed + 1000)
    # 均值精确落在 p̄+0.2σ（去样本均值后平移），标准差仍为 σ
    p_devs = rng.normal(0.0, sigma, PROBE_TOKENS)
    p_devs = p_devs - float(p_devs.mean()) + (p_bar + 0.2 * sigma)
    rows = [
        {
            "unit_key": unit_key,
            "token_idx": idx,
            "p_dev": _f32(float(value)),
            "p_bar": p_bar,
            "inv_sigma": inv_sigma,
        }
        for idx, value in enumerate(p_devs)
    ]
    act_path = _write_jsonl(out / "probe_activations.jsonl", rows)

    units = load_probe_set(probe_path)
    activations = load_activations(act_path)
    result = run_replay(
        units, activations, out / "replay_p_pre.jsonl", profile=profile
    )
    if result["n_rows"] != 2 * PROBE_TOKENS:
        raise AssertionError(f"replay 行数 {result['n_rows']} != 2×{PROBE_TOKENS}")
    return probe_doc, {"replay": result, "p_dev_count": len(rows)}


# --------------------------------------------------------------------------
# 编译样例（write_weight 流数参数化的落地证据）
# --------------------------------------------------------------------------
def make_compile_sample(
    out: Path,
    profile: ModelProfile,
    registry: Any,
    calib_data: CalibData,
    compat: Mapping[str, Any],
) -> dict[str, Any]:
    """用一条最小请求跑 SteerCompiler（B_uniform → write_weight={1/S}）。"""
    presets = load_presets(DEMO_PRESET_DOC)
    preset = presets["demo-default"]
    qsa_layer = int(profile.qsa_scan_set[0])
    gdn_layer = int(profile.gdn_scan_set[0])
    kappa = 0.8
    coeffs = {
        "valence_pos": DirCoeff(alpha_norm=0.8, g_raw=1.6),
        "calm_pos": DirCoeff(alpha_norm=-0.6, g_raw=0.7),
    }
    req = CompileRequest(
        layers=[
            LayerDirs(layer=gdn_layer, dirs=("valence_pos",)),
            LayerDirs(layer=qsa_layer, dirs=("calm_pos",)),
        ],
        coeffs=coeffs,
        kappa=kappa,
        source="decider",
    )
    compiled = SteerCompiler(profile, registry, calib_data, preset, compat).compile(
        req, request_id=1, agent_id=1, rules_version=1
    )
    sample = {
        "schema_version": 1,
        "model_key": profile.key,
        "model_tag": profile.model_tag,
        "projection_path": str(compat.get("projection_path")),
        "n_streams": int(profile.n_streams),
        "kappa": kappa,
        "request": {
            "layers": [
                {"layer": entry.layer, "dirs": list(entry.dirs)} for entry in req.layers
            ],
            "coeffs": {
                name: {"alpha_norm": c.alpha_norm, "g_raw": c.g_raw}
                for name, c in req.coeffs.items()
            },
            "source": req.source,
        },
        "spec": {
            "request_id": compiled.spec.request_id,
            "agent_id": compiled.spec.agent_id,
            "preset_version": compiled.spec.preset_version,
            "rules_version": compiled.spec.rules_version,
            "n_units": compiled.spec.n_units,
            "enabled": compiled.spec.enabled,
            "epsilon": list(compiled.spec.epsilon),
            "kappa": compiled.spec.kappa,
        },
        "units": compiled.audit["units"],
        "omega_tilde_layer": compiled.omega_tilde_layer,
        "tau_layer": compiled.tau_layer,
        "write_weight_lengths": [len(u.write_weight) for u in compiled.units],
    }
    _write_json(out / "compile_sample.json", sample)
    return sample


# --------------------------------------------------------------------------
# g. manifest
# --------------------------------------------------------------------------
DEMO_FILES: tuple[str, ...] = (
    "pairs.json",
    "calib.json",
    "mapping_GA.json",
    "axes.json",
    "compat.json",
    "probe_set.json",
    "probe_activations.jsonl",
    "replay_p_pre.jsonl",
    "replay_p_pre.jsonl.ref.json",
    "compile_sample.json",
)


def make_manifest(
    out: Path,
    profile: ModelProfile,
    seed: int,
    *,
    contract_hashes: Mapping[str, Any],
    pairs_summary: Mapping[str, Any],
) -> dict[str, Any]:
    files = []
    for rel in DEMO_FILES:
        path = out / rel
        if not path.exists():
            raise FileNotFoundError(f"演示产物缺失: {path}")
        files.append(
            {
                "path": rel,
                "sha256": file_sha256(str(path)),
                "bytes": path.stat().st_size,
            }
        )
    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "model_key": profile.key,
        "model_tag": profile.model_tag,
        "seed": int(seed),
        "generated_at": _now_iso(),
        "file_count": len(files),
        "excludes": ["manifest.json"],
        "contract_hashes": dict(contract_hashes),
        "pairs_summary": dict(pairs_summary),
        "files": files,
    }
    _write_json(out / "manifest.json", manifest)
    return manifest


# --------------------------------------------------------------------------
# 生成主流程
# --------------------------------------------------------------------------
def generate(out_dir: str | Path, profile: ModelProfile, seed: int = DEFAULT_SEED) -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    _pairs_info, registry, dir_sha = make_pairs(out)
    calib, calib_data = make_calib(out, profile, seed)
    _mapping, mapping_sha = make_mapping_ga(out)
    _axes, axis_tensors = make_axes(out, profile, seed)
    compat = make_compat(
        out,
        profile,
        dir_sha=dir_sha,
        mapping_sha=mapping_sha,
        axis_tensors=axis_tensors,
        tau_gdn=float(calib["tau_gdn"]),
        tau_qsa=float(calib["tau_qsa"]),
        tau_meta_sha=str(calib["tau_calib_meta_sha256"]),
    )
    _probe, replay_info = make_probe(out, profile, calib, seed)
    sample = make_compile_sample(out, profile, registry, calib_data, compat)

    manifest = make_manifest(
        out,
        profile,
        seed,
        contract_hashes={
            "dir_registry_sha256": dir_sha,
            "mapping_GA_sha256": mapping_sha,
            "tau_calib_meta_sha256": str(calib["tau_calib_meta_sha256"]),
            "assistant_axis_sha256": str(compat["assistant_axis_sha256"]),
            "compat_sha256": str(compat["sha256"]),
            "replay_p_pre_sha256": str(replay_info["replay"]["replay_ref"]["sha256"]),
        },
        pairs_summary={
            "pair_count": len(registry.pairs),
            "dir_count": len(registry.slots),
            "k_add_ignored": True,
        },
    )
    return {
        "out": str(out),
        "model_key": profile.key,
        "model_tag": profile.model_tag,
        "n_streams": int(profile.n_streams),
        "file_count": manifest["file_count"],
        "tau_gdn": float(calib["tau_gdn"]),
        "tau_qsa": float(calib["tau_qsa"]),
        "compat_sha256": str(compat["sha256"]),
        "replay_rows": int(replay_info["replay"]["n_rows"]),
        "write_weight_lengths": sample["write_weight_lengths"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="make_demo_data",
        description="生成一套自洽的 CX-S 演示产物（pairs/calib/mapping/axes/compat/probe/replay）",
    )
    parser.add_argument("--model", choices=CHOICES, default=CHOICES[0], help="模型档案")
    parser.add_argument(
        "--out", default=DEFAULT_OUT, help=f"输出目录（默认 {DEFAULT_OUT}）"
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="随机种子（确定性）")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    profile = get_profile(args.model)
    try:
        summary = generate(args.out, profile, args.seed)
    except Exception as exc:  # noqa: BLE001 - CLI 兜底：打印原因并返回非零
        print(f"make_demo_data 失败: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
