"""从引擎残差 dump 离线标定：axes / calib / 方向表 / compat / 报告。

口径（与 `tools/make_demo_data.py` 的产物形状一致，但数值全部来自真实激活）：
- 输入是 `strata-q36 --probe-file F --dump-residuals-dir D` 产出的 `<name>.bin`（`[layer][token][dim]`
  f32）+ `<name>.json`（`magic=cx-residual-dump`）与 `probe_manifest.json`；
- 方向：每极各自 `v̂_pole = unit(mean(该极) − 语料质心)`，因此 `pos` 与 `neg` 不是彼此的相反数
  （pairs.json 声明 `independent`，两极可独立注入）；对照轴 `unit(mean(pos) − mean(neg))` 只用于
  可分性统计（`d'`、token 级 AUC）；
- `assistant_axis = unit(mean(助手 framing) − mean(角色卡 framing))`（同一 user turn 的对照，
  依据 Assistant Axis：persona 空间第一主成分 = 助手 vs 其他实体）；
- 每层 `p̄ = mean⟨h, â⟩`、`σ = std⟨h, â⟩`、`h_norm = mean‖h‖`；
- `τ_g = max(0, p99(|⟨h, â⟩ − p̄|))`（组内合并；q 与 τ 同为「沿轴的残差偏差」单位，
  与 kernel 的 `δ = max(q − τ, 0)` 同量纲）；
- 产物经 `cx_steer` 契约模块生成并自检（`validate_calib` / `validate_compat` / `load_pairs`）。

用法::

    python tools/calibrate_from_residuals.py --dump-dir data/generated/calib_dump_qwen36 \
        --out data/generated/calib_qwen36
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cx_steer.calib import (  # noqa: E402
    build_calib_json,
    calibrate_tau,
    save_calib,
    validate_calib,
)
from cx_steer.canonical import file_sha256  # noqa: E402
from cx_steer.compat import build_compat, save_compat, validate_compat  # noqa: E402
from cx_steer.ids import MAX_DIRS, dir_registry_payload, dir_registry_sha256, load_pairs  # noqa: E402
from cx_steer.presets import default_mapping_ga, mapping_ga_sha256  # noqa: E402
from cx_steer.profiles import get_profile  # noqa: E402
from cx_steer.types import CalibLayer, ModelProfile  # noqa: E402

RESIDUAL_MAGIC = "cx-residual-dump"
DEFAULT_DUMP = "data/generated/calib_dump_qwen36"
DEFAULT_OUT = "data/generated/calib_qwen36"
MODEL = "qwen3.6:35a3b"
TAIL_TOKENS = 16

#: 方向槽位上界直接取协议常量（`cx_steer.ids.MAX_DIRS` = 256）；旧产物声明 `max_dirs=16`
#: 时由加载侧（`load_pairs` / `resolve_max_dirs`）只收紧上界，本工具不自行写死。

#: 方向 id → slot（slot 0 = persona_character 正极，slot 2 = persona_narrative 正极；其余为对偶占位）
SLOTS: dict[str, int] = {
    "persona_character_pos": 0,
    "calm_pos": 1,
    "persona_narrative_pos": 2,
    "valence_pos": 3,
    "persona_character_neg": 4,
    "focus_pos": 5,
    "persona_narrative_neg": 6,
    "valence_neg": 7,
    "focus_neg": 9,
    "calm_neg": 11,
}

#: 方向 id → (正极 probe 前缀, 负极 probe 前缀)
DIR_SOURCES: dict[str, tuple[str, str]] = {
    "persona_character": ("axis_n", "neutral"),
    "persona_narrative": ("pnav_p", "pnav_n"),
    "valence": ("valence_p", "valence_n"),
    "calm": ("calm_p", "calm_n"),
    "focus": ("focus_p", "focus_n"),
}

#: 轴对照（不产出方向，只产出 assistant_axis）
AXIS_SOURCE = ("axis_p", "axis_n")

#: 预设（与 demo_qwen36 一致：v12 = 验收用档）
PRESETS_DOC: dict[str, Any] = {
    "presets": [
        {"name": "cat_daily", "version": 12, "k_add": 1.0, "epsilon": {"GDN": 0.05, "QSA": 0.07}},
        {"name": "cat_focus", "version": 13, "k_add": 1.5, "epsilon": {"GDN": 0.04, "QSA": 0.06}},
    ],
    "agents": [
        {"agent_id": 1, "preset": "cat_daily", "auto_authorize": False},
        {"agent_id": 2, "preset": "cat_focus", "auto_authorize": False},
    ],
}


# --------------------------------------------------------------------------
# dump 读取
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Dump:
    """一条 probe 的残差 dump：`data` 形状 `[layer][token][dim]`（memmap，只读）。"""

    name: str
    path: Path
    data: np.ndarray

    @property
    def num_layers(self) -> int:
        return int(self.data.shape[0])

    @property
    def tokens(self) -> int:
        return int(self.data.shape[1])

    @property
    def hidden(self) -> int:
        return int(self.data.shape[2])


def load_dumps(dump_dir: str | Path, names: Sequence[str] | None = None) -> dict[str, Dump]:
    """读取目录下全部 `<name>.bin`（形状由同名 `.json` 元数据校验）。"""
    root = Path(dump_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"残差目录不存在: {root}")
    dumps: dict[str, Dump] = {}
    for meta_path in sorted(root.glob("*.json")):
        if meta_path.name == "probe_manifest.json":
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("magic") != RESIDUAL_MAGIC:
            continue
        name = meta_path.stem
        if names is not None and name not in names:
            continue
        layers = int(meta["num_layers"])
        tokens = int(meta["tokens"])
        hidden = int(meta["hidden"])
        bin_path = meta_path.with_suffix(".bin")
        expect = layers * tokens * hidden * 4
        if bin_path.stat().st_size != expect:
            raise ValueError(
                f"{bin_path.name}: {bin_path.stat().st_size} B != [layer][token][dim] 期望 {expect} B"
            )
        data = np.memmap(bin_path, dtype=np.float32, mode="r", shape=(layers, tokens, hidden))
        dumps[name] = Dump(name=name, path=bin_path, data=data)
    if not dumps:
        raise ValueError(f"{root} 下没有 {RESIDUAL_MAGIC} 产物")
    return dumps


def _group_names(dumps: Mapping[str, Dump], prefix: str) -> list[str]:
    return [name for name in dumps if name.startswith(prefix + "_")]


def _tail_mean(dump: Dump, tail: int) -> np.ndarray:
    """取尾部 `tail` 个 token 的均值（尾部已看完整 prompt，框架信息最全）。"""
    t = dump.tokens
    take = min(max(1, tail), t)
    block = np.asarray(dump.data[:, t - take : t, :], dtype=np.float64)
    return block.mean(axis=1)  # [layer][dim]


def _unit(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    if not math.isfinite(norm) or norm <= 0.0:
        raise ValueError(f"向量范数非法: {norm!r}")
    return vec / norm


def mean_group(dumps: Mapping[str, Dump], names: Sequence[str], tail: int) -> np.ndarray:
    """一组 probe 的逐层平均残差 `[layer][dim]`。"""
    if not names:
        raise ValueError("probe 分组为空")
    acc: np.ndarray | None = None
    for name in names:
        row = _tail_mean(dumps[name], tail)
        acc = row if acc is None else acc + row
    assert acc is not None
    return acc / float(len(names))


def direction(dumps: Mapping[str, Dump], pos: Sequence[str], neg: Sequence[str], tail: int) -> np.ndarray:
    """`unit(mean(pos) − mean(neg))`，逐层单位化 `[layer][dim]`（轴与可分性度量用）。"""
    delta = mean_group(dumps, pos, tail) - mean_group(dumps, neg, tail)
    out = np.zeros_like(delta)
    for layer in range(delta.shape[0]):
        out[layer] = _unit(delta[layer])
    return out


def pole_direction(center: np.ndarray, target: np.ndarray) -> np.ndarray:
    """单极方向 `unit(mean(该极) − 语料质心)`：两极各自独立，不互为相反数。"""
    delta = target - center
    out = np.zeros_like(delta)
    for layer in range(delta.shape[0]):
        out[layer] = _unit(delta[layer])
    return out


def separation(
    dumps: Mapping[str, Dump],
    pos: Sequence[str],
    neg: Sequence[str],
    axis: np.ndarray,
    tail: int,
    layers: Sequence[int],
) -> dict[str, float]:
    """沿对照轴的可分性：`d' = (μ_pos − μ_neg)/pooled σ` 与 token 级 AUC（0.5 = 随机）。"""
    d_primes: list[float] = []
    aucs: list[float] = []
    for layer in layers:
        p_chunks: list[np.ndarray] = []
        n_chunks: list[np.ndarray] = []
        for name in pos:
            dump = dumps[name]
            take = min(max(1, tail), dump.tokens)
            p_chunks.append(np.asarray(dump.data[layer, dump.tokens - take :, :], dtype=np.float64) @ axis[layer])
        for name in neg:
            dump = dumps[name]
            take = min(max(1, tail), dump.tokens)
            n_chunks.append(np.asarray(dump.data[layer, dump.tokens - take :, :], dtype=np.float64) @ axis[layer])
        pp = np.concatenate(p_chunks)
        nn = np.concatenate(n_chunks)
        pooled = float(np.sqrt(0.5 * (pp.var() + nn.var())))
        d_primes.append((float(pp.mean()) - float(nn.mean())) / pooled if pooled > 0 else 0.0)
        aucs.append(float((pp[:, None] > nn[None, :]).mean()))
    return {"d_prime": float(np.mean(d_primes)), "auc": float(np.mean(aucs))}


# --------------------------------------------------------------------------
# 标定量
# --------------------------------------------------------------------------
@dataclass
class LayerStats:
    p_bar: float
    sigma: float
    h_norm: float


def layer_stats(
    dumps: Mapping[str, Dump], axis: np.ndarray, layers: Sequence[int], tail: int
) -> tuple[dict[int, LayerStats], dict[int, np.ndarray]]:
    """逐层 `p̄ / σ / ‖h‖`，同时返回每层所有 tail token 的投影 `p`（用于 τ）。"""
    stats: dict[int, LayerStats] = {}
    projections: dict[int, np.ndarray] = {}
    for layer in layers:
        p_chunks: list[np.ndarray] = []
        norm_sum = 0.0
        count = 0
        for dump in dumps.values():
            t = dump.tokens
            take = min(max(1, tail), t)
            block = np.asarray(dump.data[layer, t - take : t, :], dtype=np.float64)  # [take][dim]
            p_chunks.append(block @ axis[layer])
            norm_sum += float(np.linalg.norm(block, axis=1).sum())
            count += take
        p = np.concatenate(p_chunks)
        projections[layer] = p
        stats[layer] = LayerStats(
            p_bar=float(p.mean()),
            sigma=float(p.std(ddof=0)),
            h_norm=float(norm_sum / max(count, 1)),
        )
        if not stats[layer].sigma > 0.0:
            raise ValueError(f"layer {layer}: σ={stats[layer].sigma!r}，无法作为标定量")
    return stats, projections


# --------------------------------------------------------------------------
# 产物
# --------------------------------------------------------------------------
def _find_probe_manifest(dump_dir: Path) -> Path | None:
    """probe_manifest.json 可能在 dump 目录，也可能在同级 `probes_*/`（`make_probe_prompts.py` 的输出）。"""
    direct = dump_dir / "probe_manifest.json"
    if direct.is_file():
        return direct
    for candidate in sorted(dump_dir.parent.glob("probes_*/probe_manifest.json")):
        return candidate
    return None


def _write_json(path: Path, doc: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def build_axes_doc(profile: ModelProfile, axis: np.ndarray) -> tuple[dict[str, Any], list[list[float]]]:
    """axes.json（layer 1..num_layers−1；layer 0 零行不进哈希）。"""
    layers: dict[str, list[float]] = {}
    tensors: list[list[float]] = []
    for layer in range(1, profile.num_layers):
        row = np.asarray(axis[layer], dtype=np.float32)
        layers[str(layer)] = [float(x) for x in row]
        tensors.append([float(x) for x in row])
    doc = {
        "schema_version": 1,
        "model_key": profile.key,
        "num_layers": profile.num_layers,
        "hidden_size": profile.hidden_size,
        "source": "real residual dumps（tools/calibrate_from_residuals.py）",
        "definition": (
            "assistant_axis[ℓ] = unit(mean(h | 助手 framing) − mean(h | 角色卡 framing))，"
            "同一 user turn 对照；layer 0 无方向、零行不进哈希"
        ),
        "layer0": "zero_row（不参与哈希，仅 compat 表语义）",
        "layers": layers,
    }
    return doc, tensors


def build_steer_vectors(
    profile: ModelProfile, axis: np.ndarray, dirs: Mapping[str, np.ndarray], seed: int
) -> dict[str, Any]:
    """引擎方向表：`directions.<slot>.<layer>`；每个出现的 slot 必须带满 1..num_layers−1。"""
    directions: dict[str, dict[str, list[float]]] = {}
    for dir_id, vector in dirs.items():
        slot = SLOTS[dir_id]
        rows: dict[str, list[float]] = {"0": [0.0] * profile.hidden_size}
        for layer in range(1, profile.num_layers):
            rows[str(layer)] = [float(x) for x in np.asarray(vector[layer], dtype=np.float32)]
        directions[str(slot)] = rows
    axis_rows: dict[str, list[float]] = {"0": [0.0] * profile.hidden_size}
    for layer in range(1, profile.num_layers):
        axis_rows[str(layer)] = [float(x) for x in np.asarray(axis[layer], dtype=np.float32)]
    return {
        "hidden": profile.hidden_size,
        "num_layers": profile.num_layers,
        "max_dirs": MAX_DIRS,
        "model": profile.model_tag,
        "seed": int(seed),
        "source": "real residual dumps（tools/calibrate_from_residuals.py）",
        "directions": directions,
        "assistant_axis": axis_rows,
    }


def build_pairs_doc(cos_by_dir: Mapping[str, float]) -> dict[str, Any]:
    """pairs.json：10 个方向 5 对（真实 cos 只做审计，mode 一律 independent）。"""
    pairs: dict[str, Any] = {"version": 1, "slots": dict(SLOTS)}
    groups = {"persona_character": "QSA", "persona_narrative": "QSA", "valence": "QSA", "calm": "QSA", "focus": "GDN"}
    for key, group in groups.items():
        pairs[f"{key}_pair"] = {
            "a": f"{key}_pos",
            "b": f"{key}_neg",
            "cos": float(cos_by_dir[key]),
            "mode": "independent",
            "layer_group": group,
        }
    return pairs


def calibrate(
    dump_dir: str | Path,
    out_dir: str | Path,
    *,
    model: str = MODEL,
    tail: int = TAIL_TOKENS,
    seed: int = 20261205,
    layers_mode: str = "all",
) -> dict[str, Any]:
    profile = get_profile(model)
    dumps = load_dumps(dump_dir)
    if not dumps:
        raise ValueError("没有可用 dump")

    axis = direction(dumps, _group_names(dumps, AXIS_SOURCE[0]), _group_names(dumps, AXIS_SOURCE[1]), tail)

    center = mean_group(dumps, list(dumps), tail)
    dirs: dict[str, np.ndarray] = {}
    cos_by_dir: dict[str, float] = {}
    separability: dict[str, dict[str, float]] = {}
    for dir_id, (pos_prefix, neg_prefix) in DIR_SOURCES.items():
        pos_names = _group_names(dumps, pos_prefix)
        neg_names = _group_names(dumps, neg_prefix)
        pos_mean = mean_group(dumps, pos_names, tail)
        neg_mean = mean_group(dumps, neg_names, tail)
        # 两极各自相对语料质心：v_pos 与 v_neg 不互为相反数（independent 对模式的前提）
        dirs[f"{dir_id}_pos"] = pole_direction(center, pos_mean)
        dirs[f"{dir_id}_neg"] = pole_direction(center, neg_mean)
        contrast = direction(dumps, pos_names, neg_names, tail)
        separability[dir_id] = separation(
            dumps, pos_names, neg_names, contrast, tail, range(1, profile.num_layers)
        )
        cos_by_dir[dir_id] = float(
            np.mean(
                [
                    float(np.dot(_unit(pos_mean[l] - center[l]), _unit(neg_mean[l] - center[l])))
                    for l in range(1, profile.num_layers)
                ]
            )
        )

    if layers_mode == "scan":
        scan_layers = sorted(set(profile.gdn_scan_set) | set(profile.qsa_scan_set))
    elif layers_mode == "all":
        scan_layers = [layer for layer in range(1, profile.num_layers) if layer in profile.injectable_layers]
    else:
        raise ValueError(f"layers_mode 必须是 all / scan，实际 {layers_mode!r}")
    if not scan_layers:
        raise ValueError("标定层集合为空")
    stats, projections = layer_stats(dumps, axis, scan_layers, tail)
    calib_layers = {
        layer: CalibLayer(layer=layer, group=int(profile.group_of(layer)), p_bar=stats[layer].p_bar,
                          h_norm=stats[layer].h_norm, sigma=stats[layer].sigma)
        for layer in scan_layers
    }

    q_by_group: dict[int, list[float]] = {0: [], 1: []}
    for layer in scan_layers:
        group = int(profile.group_of(layer))
        q_by_group[group].extend(abs(projections[layer] - stats[layer].p_bar).tolist())
    tau_gdn, tau_qsa, tau_meta, tau_sha = calibrate_tau(profile, q_by_group, model_key=profile.key)

    calib = build_calib_json(profile, calib_layers, tau_gdn, tau_qsa, tau_meta, tau_sha)
    validate_calib(profile, calib)

    axes_doc, axis_tensors = build_axes_doc(profile, axis)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    _write_json(out / "axes.json", axes_doc)
    save_calib(out / "calib.json", calib)

    pairs_doc = build_pairs_doc(cos_by_dir)
    registry = load_pairs(pairs_doc)
    dir_sha = dir_registry_sha256(registry)
    _write_json(out / "pairs.json", pairs_doc)

    mapping = default_mapping_ga()
    _write_json(out / "mapping_GA.json", mapping)
    mapping_sha = mapping_ga_sha256(mapping)

    probe_manifest_path = _find_probe_manifest(Path(dump_dir))
    if probe_manifest_path is None:
        raise ValueError(
            f"找不到 probe_manifest.json（{dump_dir} 及其同级 probes_*/ 下都没有）："
            "compat.chat_template_sha256 不允许用占位零串"
        )
    probe_manifest = json.loads(probe_manifest_path.read_text(encoding="utf-8"))
    chat_template_sha = str(probe_manifest.get("chat_template_sha256") or "")
    if len(chat_template_sha) != 64:
        raise ValueError(f"probe_manifest.chat_template_sha256 非法: {chat_template_sha!r}")
    compat = build_compat(
        profile,
        projection_path="B_uniform",
        chat_template_sha256=chat_template_sha,
        dir_registry_sha256=dir_sha,
        mapping_GA_sha256=mapping_sha,
        axis_tensors=axis_tensors,
        tau_gdn=float(tau_gdn),
        tau_qsa=float(tau_qsa),
        tau_calib_meta_sha256=str(tau_sha),
    )
    validate_compat(
        compat,
        profile,
        dir_registry_sha256=dir_sha,
        mapping_GA_sha256=mapping_sha,
        axis_tensors=axis_tensors,
        tau_gdn=float(tau_gdn),
        tau_qsa=float(tau_qsa),
        tau_calib_meta_sha256=str(tau_sha),
    )
    save_compat(out / "compat.json", compat)

    _write_json(out / "presets.json", PRESETS_DOC)
    vectors = build_steer_vectors(profile, axis, dirs, seed)
    _write_json(out / "steer_vectors.json", vectors)

    report = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model_key": profile.key,
        "model_tag": profile.model_tag,
        "dump_dir": str(dump_dir),
        "probe_count": len(dumps),
        "tail_tokens": int(tail),
        "layers_mode": layers_mode,
        "calib_layer_count": len(scan_layers),
        "tau_definition": "tau_g = max(0, p99(|⟨h, â⟩ − p̄|))，组内合并；与 kernel δ=max(q−τ,0) 同量纲",
        "tau_gdn": float(tau_gdn),
        "tau_qsa": float(tau_qsa),
        "tau_calib_meta_sha256": str(tau_sha),
        "layers": {
            str(layer): {
                "group": int(profile.group_of(layer)),
                "p_bar": stats[layer].p_bar,
                "sigma": stats[layer].sigma,
                "h_norm": stats[layer].h_norm,
                "tau": float(tau_gdn if int(profile.group_of(layer)) == 0 else tau_qsa),
            }
            for layer in scan_layers
        },
        "directions": {
            dir_id: {
                "pos_prefix": DIR_SOURCES[dir_id][0],
                "neg_prefix": DIR_SOURCES[dir_id][1],
                "slot_pos": SLOTS[f"{dir_id}_pos"],
                "slot_neg": SLOTS[f"{dir_id}_neg"],
                "cos_pos_neg": cos_by_dir[dir_id],
                "d_prime": separability[dir_id]["d_prime"],
                "auc": separability[dir_id]["auc"],
                "definition": "v_pos/neg = unit(mean(该极) − 语料质心)；cos 与 d'/auc 沿对照轴 (pos−neg) 统计",
            }
            for dir_id in DIR_SOURCES
        },
        "assistant_axis": {
            "pos_prefix": AXIS_SOURCE[0],
            "neg_prefix": AXIS_SOURCE[1],
            "norm_by_layer": {str(l): float(np.linalg.norm(axis[l])) for l in range(1, profile.num_layers)},
        },
        "contract_hashes": {
            "dir_registry_sha256": dir_sha,
            "mapping_GA_sha256": mapping_sha,
            "assistant_axis_sha256": str(compat["assistant_axis_sha256"]),
            "compat_sha256": str(compat["sha256"]),
            "tau_calib_meta_sha256": str(tau_sha),
        },
    }
    _write_json(out / "report.json", report)

    files = ["axes.json", "calib.json", "pairs.json", "mapping_GA.json", "compat.json", "presets.json",
             "steer_vectors.json", "report.json"]
    manifest = {
        "schema_version": 1,
        "model_key": profile.key,
        "model_tag": profile.model_tag,
        "seed": int(seed),
        "generated_at": report["generated_at"],
        "source": "real residual dumps",
        "probe_manifest": {
            "path": str(probe_manifest_path),
            "sha256": file_sha256(str(probe_manifest_path)),
        },
        "file_count": len(files),
        "excludes": ["manifest.json"],
        "extras": [
            "steer_line_layer31_valence_pos.txt",
            "steer_replay_layer31_valence_pos.json",
        ],
        "extras_note": "A7/A10 的对拍输入（不在 file_count 内，由服务日志中的 STEER 行导出）",
        "contract_hashes": report["contract_hashes"],
        "files": [
            {"path": rel, "sha256": file_sha256(str(out / rel)), "bytes": (out / rel).stat().st_size} for rel in files
        ],
    }
    _write_json(out / "manifest.json", manifest)

    return {
        "out": str(out),
        "probe_count": len(dumps),
        "tau_gdn": float(tau_gdn),
        "tau_qsa": float(tau_qsa),
        "cos_pos_neg": {k: round(v, 4) for k, v in cos_by_dir.items()},
        "compat_sha256": str(compat["sha256"]),
        "dir_registry_sha256": dir_sha,
        "files": manifest["file_count"] + 1,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="calibrate_from_residuals", description="残差 dump → 标定产物")
    parser.add_argument("--dump-dir", default=DEFAULT_DUMP, help=f"残差目录（默认 {DEFAULT_DUMP}）")
    parser.add_argument("--out", default=DEFAULT_OUT, help=f"输出目录（默认 {DEFAULT_OUT}）")
    parser.add_argument("--model", default=MODEL, help=f"模型档案（默认 {MODEL}）")
    parser.add_argument("--tail", type=int, default=TAIL_TOKENS, help=f"每条 probe 取尾部 token（默认 {TAIL_TOKENS}）")
    parser.add_argument("--seed", type=int, default=20261205, help="产物 seed 字段（仅溯源用）")
    parser.add_argument("--layers", choices=("all", "scan"), default="all",
                        help="标定层集合：all=1..num_layers−1（默认，39 层）；scan=profile 的 13 层扫描集")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = calibrate(args.dump_dir, args.out, model=args.model, tail=int(args.tail), seed=int(args.seed),
                            layers_mode=args.layers)
    except Exception as exc:  # noqa: BLE001 - CLI 兜底
        print(f"calibrate_from_residuals 失败: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
