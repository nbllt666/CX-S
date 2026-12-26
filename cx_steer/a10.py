"""A10 服务级复算：`‖ΔH_final‖_F ≤ ε·‖H‖_F`（真实残差 + 真实编译单元，离线）。

模块位置：`cx_steer.a10`（中性共享层，`cx_serve` / `cx_calib` / `tools` 均可调用）。
原 `tools/check_norm_bound.py` 为 CLI 入口；2026-12-06 移入 `cx_steer` 以消除
`cx_serve -> tools` 的反向依赖，CLI 用法保持不变（`python -m cx_steer.a10 ...`）。

口径（与 `include/cx_steer/scalar_step.hpp` 的 `compose_step()` 逐步对应）：
- 读 `calib.json`（`p̄ / σ`）、`steer_vectors.json`（方向表）、编译产物 `steer-json` 里的 `units`；
- 对每条 probe 的第 `ℓ` 层残差行 `H`（`[token][hidden]`，来自引擎 dump）：
  `p_j = ⟨H, v̂_j⟩` → Step 4 `clamp(p̄ ∓ 3/inv_sigma)` → Step 5 `Δp_j = α_abs + (g−1)(p_dev − p̄)`
  → Step 6 `clamp(clamp_lo, clamp_hi)` → `Δp_eff`；
- `ΔH = Σ_j ω̃_j·Δp_eff_j·v̂_j`，`Y = H + ΔH`，`λ = min(1, ε‖H‖_F / ‖Y‖_F)`，`ΔH_final = λ·ΔH`；
  （kernel 里还有沿 assistant axis 的 `δ = max(q − τ, 0)` 收缩，只会让 ‖Y‖ 更小，这里按不含 δ 的保守口径算）
- 判据：`max_t ‖ΔH_final_t‖ / ‖H_t‖ ≤ ε_g`，g = 该层 group。

用法::

    python tools/check_norm_bound.py --dump-dir data/generated/calib_dump_qwen36 \
        --calib-dir data/generated/calib_qwen36 \
        --steer-json data/generated/calib_qwen36/steer_replay_layer31_valence_pos.json \
        --out data/reports/a10_norm_check.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cx_steer.opposition import (  # noqa: E402
    apply_opposition_table,
    normalize_opposition_config,
)
from cx_steer.profiles import get_profile  # noqa: E402

DEFAULT_DUMP = "data/generated/calib_dump_qwen36"
DEFAULT_CALIB = "data/generated/calib_qwen36"
DEFAULT_STEER = "data/generated/calib_qwen36/steer_replay_layer31_valence_pos.json"
DEFAULT_OUT = "data/reports/a10_norm_check.json"


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def clamp(value: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """与 `clamp_step()` 同语义（严格比较，±INF 边界天然不命中）。"""
    return np.where(value < lo, lo, np.where(value > hi, hi, value))


def delta_h(
    h: np.ndarray, units: Sequence[Mapping[str, Any]], directions: Mapping[str, Sequence[float]]
) -> tuple[np.ndarray, dict[str, Any]]:
    """按 Step 4/5/6 把单元合成成 `ΔH`（`h` 形状 `[token][hidden]`）。"""
    out = np.zeros_like(h)
    hits = {"lo": 0, "hi": 0}
    for unit in units:
        vec = np.asarray(directions[str(unit["dir_slot"])], dtype=np.float64)
        p = h @ vec
        inv_sigma = float(unit["inv_sigma"])
        p_bar = float(unit["p_bar"])
        lo_safe = p_bar - 3.0 / inv_sigma
        hi_safe = p_bar + 3.0 / inv_sigma
        p_dev = clamp(p, lo_safe, hi_safe)
        alpha_abs = float(unit["alpha_abs"])
        g = float(unit["g"])
        dp = alpha_abs + (g - 1.0) * (p_dev - p_bar)
        p_pre = p_bar + dp
        p_tgt = clamp(p_pre, float(unit["clamp_lo"]), float(unit["clamp_hi"]))
        hits["lo"] += int((p_pre < float(unit["clamp_lo"])).sum())
        hits["hi"] += int((p_pre > float(unit["clamp_hi"])).sum())
        dp_eff = p_tgt - p_bar
        weight = float((unit.get("write_weight") or [1.0])[0])
        out += (weight * dp_eff)[:, None] * vec[None, :]
    return out, hits


def check(
    dump_dir: str | Path,
    calib_dir: str | Path,
    steer_json: str | Path,
    *,
    model: str = "qwen3.6:35a3b",
    eps_gdn: float = 0.05,
    eps_qsa: float = 0.07,
    probe: str | None = None,
    out_path: str | Path = DEFAULT_OUT,
    opposition: Mapping[str, Any] | None = None,
    slot_by_dir: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    profile = get_profile(model)
    calib = _load(Path(calib_dir) / "calib.json")
    vectors = _load(Path(calib_dir) / "steer_vectors.json")
    steer = _load(Path(steer_json))
    units_all = list(steer.get("units") or [])
    if not units_all:
        raise ValueError("steer-json 里没有 units")

    opposition_report: dict[str, Any] | None = None
    if opposition is not None:
        cfg = normalize_opposition_config(opposition)
        if cfg["enabled"]:
            if not slot_by_dir:
                raise ValueError("启用 opposition 时必须提供 slot_by_dir（dir_id → dir_slot）")
            effective_table, audit_rows = apply_opposition_table(
                vectors.get("directions") or {}, slot_by_dir, cfg
            )
            vectors = dict(vectors, directions=effective_table)
            opposition_report = {
                "enabled": True,
                "version": cfg["version"],
                "source": cfg["source"],
                "directions": audit_rows,
            }
        else:
            opposition_report = {
                "enabled": False,
                "version": cfg["version"],
                "source": cfg["source"],
                "directions": [],
            }

    by_layer: dict[int, list[Mapping[str, Any]]] = {}
    for unit in units_all:
        by_layer.setdefault(int(unit["layer"]), []).append(unit)

    dumps = sorted(Path(dump_dir).glob("*.json"))
    rows: list[dict[str, Any]] = []
    for meta_path in dumps:
        name = meta_path.stem
        if meta_path.name == "probe_manifest.json" or (probe and name != probe):
            continue
        meta = _load(meta_path)
        if meta.get("magic") != "cx-residual-dump":
            continue
        hidden = int(meta["hidden"])
        layers = int(meta["num_layers"])
        tokens = int(meta["tokens"])
        data = np.memmap(meta_path.with_suffix(".bin"), dtype=np.float32, mode="r", shape=(layers, tokens, hidden))
        for layer, units in sorted(by_layer.items()):
            h = np.asarray(data[layer], dtype=np.float64)  # [token][hidden]
            dirs = {str(unit["dir_slot"]): vectors["directions"][str(unit["dir_slot"])][str(layer)] for unit in units}
            dh, hits = delta_h(h, units, dirs)
            y = h + dh
            norm_h = np.linalg.norm(h, axis=1)
            norm_y = np.linalg.norm(y, axis=1)
            eps = eps_gdn if int(profile.group_of(layer)) == 0 else eps_qsa
            lam = np.minimum(1.0, eps * norm_h / np.maximum(norm_y, 1e-30))
            final = lam[:, None] * dh
            ratio_pre = float((np.linalg.norm(dh, axis=1) / np.maximum(norm_h, 1e-30)).max())
            ratio_post = float((np.linalg.norm(final, axis=1) / np.maximum(norm_h, 1e-30)).max())
            rows.append(
                {
                    "probe": name,
                    "layer": layer,
                    "group": "GDN" if int(profile.group_of(layer)) == 0 else "QSA",
                    "tokens": tokens,
                    "epsilon": eps,
                    "units": len(units),
                    "ratio_pre_lambda": ratio_pre,
                    "ratio_final": ratio_post,
                    "lambda_min": float(lam.min()),
                    "clamp_hits": hits,
                    "pass": bool(ratio_post <= eps + 1e-12),
                }
            )
        del data

    if not rows:
        raise ValueError("没有可复算的 (probe, layer) 行")
    worst = max(rows, key=lambda r: r["ratio_final"])
    report = {
        "schema_version": 1,
        "model_key": profile.key,
        "steer_json": str(steer_json),
        "dump_dir": str(dump_dir),
        "eps": {"GDN": eps_gdn, "QSA": eps_qsa},
        "definition": "λ = min(1, ε‖H‖_F/‖Y‖_F)，ΔH_final = λΔH；不含 δ 项（保守）",
        "rows": rows,
        "summary": {
            "row_count": len(rows),
            "pass_count": sum(1 for r in rows if r["pass"]),
            "max_ratio_final": worst["ratio_final"],
            "max_ratio_layer": worst["layer"],
            "max_ratio_probe": worst["probe"],
            "margin": worst["epsilon"] - worst["ratio_final"],
            "verdict": "PASS" if all(r["pass"] for r in rows) else "FAIL",
        },
    }
    if opposition_report is not None:
        report["opposition"] = opposition_report
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report["summary"] | {"out": str(out)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="check_norm_bound", description="A10 范数上界服务级复算")
    parser.add_argument("--dump-dir", default=DEFAULT_DUMP)
    parser.add_argument("--calib-dir", default=DEFAULT_CALIB)
    parser.add_argument("--steer-json", default=DEFAULT_STEER)
    parser.add_argument("--model", default="qwen3.6:35a3b")
    parser.add_argument("--eps-gdn", type=float, default=0.05)
    parser.add_argument("--eps-qsa", type=float, default=0.07)
    parser.add_argument("--probe", default=None, help="只算指定 probe（默认全部）")
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument(
        "--opposition-pairs",
        default=None,
        help="可选：对立对配置 JSON（显式启用 AC-18 单卡线对立抑制）",
    )
    parser.add_argument(
        "--pairs-json",
        default=None,
        help="可选：pairs.json（提供 dir_id → dir_slot；启用对立抑制时需要）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        opposition = None
        slot_by_dir = None
        if args.opposition_pairs:
            from cx_steer.opposition import load_opposition_config

            opposition = load_opposition_config(args.opposition_pairs)
        if args.pairs_json:
            from cx_steer.ids import load_pairs

            doc = json.loads(Path(args.pairs_json).read_text(encoding="utf-8"))
            slot_by_dir = {str(k): int(v) for k, v in load_pairs(doc).slots.items()}
        summary = check(
            args.dump_dir,
            args.calib_dir,
            args.steer_json,
            model=args.model,
            eps_gdn=args.eps_gdn,
            eps_qsa=args.eps_qsa,
            probe=args.probe,
            out_path=args.out,
            opposition=opposition,
            slot_by_dir=slot_by_dir,
        )
    except Exception as exc:  # noqa: BLE001 - CLI 兜底
        print(f"check_norm_bound 失败: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
