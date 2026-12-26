#!/usr/bin/env python3
"""T7 生成 GSQ compressed-tensors checkpoint manifest（路径/大小/sha256/量化配置/来源）。"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ct-dir", required=True)
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--config", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--gsq-commit", default="")
    args = ap.parse_args()

    ct_dir = Path(args.ct_dir).resolve()
    files = []
    total_bytes = 0
    for p in sorted(ct_dir.rglob("*")):
        if p.is_file():
            sz = p.stat().st_size
            total_bytes += sz
            files.append(
                {
                    "path": str(p.relative_to(ct_dir)).replace("\\", "/"),
                    "size": sz,
                    "sha256": sha256_file(p),
                }
            )

    config_path = ct_dir / "config.json"
    cfg = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
    index_path = ct_dir / "model.safetensors.index.json"
    index_obj = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else None

    manifest = {
        "schema_version": 1,
        "task": "T7 GSQ 4-bit small model assembled compressed-tensors checkpoint manifest",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "checkpoint_dir": str(ct_dir),
        "gsq_commit": args.gsq_commit or None,
        "training_config_path": args.config or None,
        "training_config_sha256": sha256_file(Path(args.config)) if args.config and Path(args.config).exists() else None,
        "run_dir": args.run_dir or None,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "total_mib": round(total_bytes / (1024 ** 2), 3),
        "quantization_config": cfg.get("quantization_config"),
        "model_type": cfg.get("model_type"),
        "architectures": cfg.get("architectures"),
        "index_metadata": (index_obj or {}).get("metadata"),
        "tensor_count_in_index": len((index_obj or {}).get("weight_map", {})),
        "weight_packed_tensor_count": sum(
            1 for k in (index_obj or {}).get("weight_map", {}) if k.endswith(".weight_packed")
        ),
        "files": files,
    }
    if args.run_dir:
        prog = Path(args.run_dir) / "progress.json"
        if prog.exists():
            manifest["progress_json"] = json.loads(prog.read_text(encoding="utf-8"))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(files)} files, {manifest['total_mib']} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
