#!/usr/bin/env bash
# build/seal4/run_sealkv_cuda.sh - standalone build/run helper for T3 SealKV K4V4 CUDA kernels (not in CMake).
# Usage (from WSL): bash build/seal4/run_sealkv_cuda.sh build | test | all
# Runs on GPU1 only via CUDA_VISIBLE_DEVICES=1; prints nvidia-smi before/after the test.
set -euo pipefail

ROOT="${CX_S_ROOT:-/mnt/c/CX-S}"
NVCC="${NVCC:-/usr/local/cuda/bin/nvcc}"
INC="$ROOT/vendor/strata/engine/include"
SRC="$ROOT/vendor/strata/engine/src/qwen35/q36_seal4_trellis.cu"
TEST_SRC="$ROOT/build/seal4/kv_seal4_trellis_test.cu"
BIN="$ROOT/build/seal4/kv_seal4_trellis_test"
VECTORS="$ROOT/build/seal4/cuda_vectors"
OUT="$VECTORS/out"
TABLE="$ROOT/build/seal4/cptc_L10_b4_table.bin"
BUILD_LOG="$ROOT/data/reports/seal4/sealkv_cuda_build.log"
TEST_LOG="$ROOT/data/reports/seal4/sealkv_cuda_test.log"

ts() { date '+%H:%M:%S'; }

do_build() {
    mkdir -p "$(dirname "$BUILD_LOG")"
    {
        echo "[$(ts)] [INFO] nvcc=$($NVCC --version | tail -n 2 | tr '\n' ' ')"
        echo "[$(ts)] [INFO] flags: -std=c++17 -O2 -arch=sm_86 --fmad=false -I $INC"
        echo "[$(ts)] [INFO] build: $TEST_SRC + $SRC -> $BIN"
        cd "$ROOT"
        echo "[$(ts)] [INFO] cmd: $NVCC -std=c++17 -O2 -arch=sm_86 --fmad=false -I $INC $TEST_SRC $SRC -o $BIN"
        "$NVCC" -std=c++17 -O2 -arch=sm_86 --fmad=false -I "$INC" "$TEST_SRC" "$SRC" -o "$BIN"
        echo "[$(ts)] [INFO] build OK bytes=$(stat -c%s "$BIN") sha256=$(sha256sum "$BIN" | awk '{print $1}')"
    } 2>&1 | tee "$BUILD_LOG"
}

do_test() {
    mkdir -p "$OUT" "$(dirname "$TEST_LOG")"
    local rc=0
    {
        echo "[$(ts)] [INFO] GPU status before test:"
        nvidia-smi --query-gpu=index,name,memory.used,memory.total,utilization.gpu --format=csv
        echo "[$(ts)] [INFO] compute apps before test:"
        nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv || true
        echo "[$(ts)] [INFO] run: CUDA_VISIBLE_DEVICES=1 $BIN --table $TABLE --cases $VECTORS/cases.txt --out-dir $OUT"
        set +e
        CUDA_VISIBLE_DEVICES=1 "$BIN" --table "$TABLE" --cases "$VECTORS/cases.txt" --out-dir "$OUT"
        rc=$?
        set -e
        echo "[$(ts)] [INFO] test exit=$rc"
        echo "[$(ts)] [INFO] GPU status after test:"
        nvidia-smi --query-gpu=index,name,memory.used,memory.total,utilization.gpu --format=csv
        echo "[$(ts)] [INFO] compute apps after test:"
        nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv || true
    } 2>&1 | tee "$TEST_LOG"
    return "$rc"
}

case "${1:-all}" in
    build) do_build ;;
    test) do_test ;;
    all)
        do_build
        do_test
        ;;
    *)
        echo "[$(ts)] [ERROR] unknown command: ${1:-}" >&2
        exit 2
        ;;
esac
