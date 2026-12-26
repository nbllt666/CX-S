#!/usr/bin/env bash
# T6: fetch small public calibration/eval data into /root/quant/data.
# - wikitext-2-raw-v1 test parquet (732 KB)
# - allenai/c4 en train shard 0 (319 MB) + validation shard 0
# Verify SHA256 against HF LFS oids, then extract deterministic small slices.
set -u
DATA=/root/quant/data
RAW="$DATA/raw"
REPORTS=/mnt/c/CX-S/data/reports/weight_quant
mkdir -p "$RAW" "$REPORTS"
LOG="$REPORTS/dataset_download.log"
: > "$LOG"

echo "=== fetch_datasets start $(date -u +%Y-%m-%dT%H:%M:%SZ) ===" | tee -a "$LOG"

fetch() {
  url="$1"; dest="$2"; expect="$3"
  if [ ! -f "$dest" ]; then
    echo ">>> downloading $dest" | tee -a "$LOG"
    curl -sSL --retry 5 --retry-delay 3 -C - -o "$dest" "$url" >> "$LOG" 2>&1
  fi
  if [ -f "$dest" ]; then
    size=$(stat -c%s "$dest")
    sha=$(sha256sum "$dest" | cut -d' ' -f1)
    echo "file=$(basename "$dest") size=$size sha256=$sha expected=$expect match=$([ "$sha" = "$expect" ] && echo YES || echo NO)" | tee -a "$LOG"
  else
    echo "MISSING $dest" | tee -a "$LOG"
  fi
}

fetch "https://hf-mirror.com/datasets/Salesforce/wikitext/resolve/main/wikitext-2-raw-v1/test-00000-of-00001.parquet" \
      "$RAW/wikitext-2-raw-v1_test.parquet" \
      "5f1bea067869d04849c0f975a2b29c4ff47d867f484f5010ea5e861eab246d91"

fetch "https://hf-mirror.com/datasets/allenai/c4/resolve/main/en/c4-train.00000-of-01024.json.gz" \
      "$RAW/c4-train.00000-of-01024.json.gz" \
      "8ef8d75b0e045dec4aa5123a671b4564466b0707086a7ed1ba8721626dfffbc9"

fetch "https://hf-mirror.com/datasets/allenai/c4/resolve/main/en/c4-validation.00000-of-00008.json.gz" \
      "$RAW/c4-validation.00000-of-00008.json.gz" \
      "unknown"

echo "=== download end $(date -u +%Y-%m-%dT%H:%M:%SZ) ===" | tee -a "$LOG"
ls -la "$RAW"
