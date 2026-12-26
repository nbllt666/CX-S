#!/usr/bin/env bash
# T4 long-prompt smoke (p05_zh_river_long, 337 tokens: default seal4_q4 frame seals block 0 at T>=336).
# Runs fp16 baseline, seal4_q4 and seal4_lossless with the same prompt / greedy 64 tokens on GPU1.
set -uo pipefail
cd /mnt/c/CX-S || exit 1
IDS=$(cat build/seal4/t4_p05_ids.txt)
MODEL=/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf
BIN=./build/engine/strata-q36
for kv in fp16 seal4_q4 seal4_lossless; do
  LOG="data/reports/seal4/smoke_long_${kv}.log"
  echo "[$(date '+%H:%M:%S')] [INFO] long smoke kv=$kv ids=337 n=64 gpu1"
  CUDA_VISIBLE_DEVICES=1 "$BIN" --native "$MODEL" --tokens "$IDS" --n 64 --max-context 2048 --prefill 256 \
    --mtp 0 --kv "$kv" --expert-vram 8 --fixed-experts > "$LOG" 2>&1
  rc=$?
  echo "[$(date '+%H:%M:%S')] [INFO] kv=$kv exit=$rc"
  grep -a -E "seal4_|context .*cells|^gen:|strata-q36: prompt|failed|error" "$LOG" | tail -8
done
nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader
pgrep -af strata-q36 || true
