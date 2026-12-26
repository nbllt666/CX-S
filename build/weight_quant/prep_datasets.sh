#!/usr/bin/env bash
# T6: prepare small calibration/eval datasets under /root/quant/data and manifest.
# Sources: hf-mirror.com (huggingface.co not reachable directly from WSL).
set -u
REPORTS=/mnt/c/CX-S/data/reports/weight_quant
DATA=/root/quant/data
mkdir -p "$DATA" "$REPORTS"

echo "=== dataset metadata ==="
curl -sS https://hf-mirror.com/api/datasets/allenai/c4 -o "$DATA/c4_info.json"
curl -sS https://hf-mirror.com/api/datasets/Salesforce/wikitext -o "$DATA/wikitext_info.json"
/usr/bin/python3 - <<'PY'
import json
for n in ("c4", "wikitext"):
    d = json.load(open(f"/root/quant/data/{n}_info.json"))
    print(n, "sha=", d.get("sha"), "private=", d.get("private"), "id=", d.get("id"))
PY

echo "=== list wikitext files ==="
curl -sS "https://hf-mirror.com/api/datasets/Salesforce/wikitext/tree/main/wikitext-2-raw-v1" | head -c 2000
echo
echo "=== list c4 en (first entries) ==="
curl -sS "https://hf-mirror.com/api/datasets/allenai/c4/tree/main/en?limit=5" | head -c 2000
echo
