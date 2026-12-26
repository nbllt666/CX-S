#!/usr/bin/env bash
# T4 fail-fast error path tests for --kv seal4_* / --kv-resident / bad seal4 parameters.
# Run from WSL: bash build/seal4/t4_smoke_errors.sh
set -uo pipefail
cd /mnt/c/CX-S || exit 1
LOG=data/reports/seal4/smoke_errors.log
: > "$LOG"
BIN=./build/engine/strata-q36
MODEL=/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf

run_case() {
  local name="$1"; shift
  local out rc
  out=$("$@" 2>&1); rc=$?
  {
    echo "=== CASE: $name ==="
    echo "cmd: $*"
    echo "exit: $rc"
    echo "$out" | grep -v -E "localhost|^wsl" | head -12
    echo
  } >> "$LOG"
}

run_case "unknown_kv" $BIN --native $MODEL --tokens 1 --n 4 --kv seal9_unknown
run_case "unknown_kv_serve" $BIN --native $MODEL --serve --kv bogus
run_case "kv_resident_with_seal4_rejected" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_q4 --kv-resident 8192
run_case "kv_resident_alone_rejected" $BIN --native $MODEL --tokens 1 --n 4 --kv fp16 --kv-resident 8192
run_case "seal4_block_100_not_multiple_32" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_q4 --seal4-block 100
run_case "seal4_sink_300_ge_window" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_q4 --seal4-sink 300
run_case "seal4_delta_le_block" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_q4 --seal4-block 128 --seal4-delta 100
run_case "seal4_block_gt_window" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_q4 --seal4-block 512
run_case "seal4_lossless_with_q4_param" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_lossless --seal4-block 128
run_case "seal4_param_with_fp16" $BIN --native $MODEL --tokens 1 --n 4 --kv fp16 --seal4-sink 8
run_case "seal4_q4_batch2" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_q4 --batch 2
run_case "seal4_q4_mtp1" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_q4 --mtp 1
run_case "seal4_q4_vision" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_q4 --vision
run_case "seal4_lossless_batch2" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_lossless --batch 2
run_case "seal4_bad_int_param" $BIN --native $MODEL --tokens 1 --n 4 --kv seal4_q4 --seal4-block abc
run_case "q4lite_rejects_seal4" ./build/engine/strata-q4-lite --kv seal4_q4 --model /opt/models/qwen4-balanced.gguf
cat "$LOG"
