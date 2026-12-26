#!/usr/bin/env bash
# T6: download Qwen/Qwen3-0.6B from hf-mirror (huggingface.co not reachable from WSL directly)
# to WSL ext4 /root/quant/models/Qwen3-0.6B and write manifest with sha256.
# Run inside WSL as root: wsl -u root bash /mnt/c/CX-S/build/weight_quant/fetch_qwen3_06b.sh
set -euo pipefail

MODEL_ID="Qwen/Qwen3-0.6B"
REVISION="c1899de289a04d12100db370d81485cdf75e47ca"
ENDPOINT="https://hf-mirror.com"
DEST="/root/quant/models/Qwen3-0.6B"
REPORTS="/mnt/c/CX-S/data/reports/weight_quant"
LOG="$REPORTS/model_download.log"

mkdir -p "$DEST" "$REPORTS" /root/quant/hf_cache
export HF_HOME=/root/quant/hf_cache
export HF_HUB_DISABLE_XET=1
export HF_HUB_DISABLE_TELEMETRY=1
export HF_ENDPOINT="$ENDPOINT"
: > "$LOG"
echo "start_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$LOG"
echo "model_id=$MODEL_ID revision=$REVISION endpoint=$ENDPOINT dest=$DEST" >> "$LOG"

/opt/vv/bin/python - "$MODEL_ID" "$REVISION" "$ENDPOINT" "$DEST" "$REPORTS" >> "$LOG" 2>&1 <<'PY'
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from huggingface_hub import snapshot_download

model_id, revision, endpoint, dest, reports = sys.argv[1:6]
os.environ["HF_ENDPOINT"] = endpoint

path = snapshot_download(
    repo_id=model_id,
    revision=revision,
    local_dir=dest,
    endpoint=endpoint,
    allow_patterns=[
        "*.json", "*.txt", "*.safetensors", "*.jinja", "*.model",
    ],
    max_workers=4,
)
print("snapshot_download ->", path)

root = Path(dest)
files = []
total = 0
for p in sorted(root.rglob("*")):
    if p.is_file():
        rel = p.relative_to(root).as_posix()
        size = p.stat().st_size
        total += size
        h = hashlib.sha256()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        files.append({"path": rel, "size": size, "sha256": h.hexdigest()})
        print(f"{rel}\t{size}\t{files[-1]['sha256']}")

manifest = {
    "schema_version": 1,
    "model_id": model_id,
    "revision": revision,
    "endpoint": endpoint,
    "local_path": dest,
    "downloaded_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "file_count": len(files),
    "total_bytes": total,
    "files": files,
}
out = Path(reports) / "small_model_manifest.json"
out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("wrote", out, "total_bytes=", total, "files=", len(files))
PY

echo "end_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$LOG"
echo "=== model download done ==="
tail -n 12 "$LOG"
