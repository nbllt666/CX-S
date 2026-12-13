"""生成引擎侧方向表 `steer_vectors.json`（demo / 联调用）。

格式（与 vendor/strata/engine/src/steer/steer_tables.cpp 对齐）：
{
  "hidden": 2048, "num_layers": 40, "max_dirs": 16,
  "directions": {"0": {"1": [...], ..., "39": [...]}, ...},
  "assistant_axis": {"0": [全零], "1": [...], ..., "39": [...]}
}
- 方向向量逐元素服从 N(0,1) 后单位化；
- assistant_axis 逐层单位化，layer 0 全零（kernel 永不读）；
- 同一 seed 字节级可复现。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cx_steer.profiles import get_profile  # noqa: E402


def unit_vector(rng: np.random.Generator, dim: int) -> list[float]:
    v = rng.standard_normal(dim).astype(np.float32)
    norm = float(np.linalg.norm(v))
    if not np.isfinite(norm) or norm <= 0.0:
        raise ValueError("随机向量退化")
    return [float(x) for x in (v / np.float32(norm))]


def build(profile_key: str, slots: int, seed: int) -> dict:
    profile = get_profile(profile_key)
    rng = np.random.default_rng(seed)
    dim = profile.hidden_size
    layers = list(range(1, profile.num_layers))
    directions = {
        str(slot): {str(layer): unit_vector(rng, dim) for layer in layers}
        for slot in range(slots)
    }
    axis = {"0": [0.0] * dim}
    for layer in layers:
        axis[str(layer)] = unit_vector(rng, dim)
    return {
        "hidden": dim,
        "num_layers": profile.num_layers,
        "max_dirs": 16,
        "model": profile.model_tag,
        "seed": seed,
        "directions": directions,
        "assistant_axis": axis,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成 steer_vectors.json（demo 方向表）")
    ap.add_argument("--model", default="qwen3.6:35a3b")
    ap.add_argument("--slots", type=int, default=6)
    ap.add_argument("--seed", type=int, default=20261205)
    ap.add_argument("--out", default="data/generated/demo/steer_vectors.json")
    args = ap.parse_args(argv)
    doc = build(args.model, args.slots, args.seed)
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    size_mb = out.stat().st_size / 2**20
    print(f"[ok] {out}  dim={doc['hidden']} layers={doc['num_layers']} slots={args.slots} "
          f"{size_mb:.1f} MiB", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
