#!/usr/bin/env bash
# build/seal4/run_kvseal_cuda.sh - standalone build/run helper for T2 CUDA codec (not wired into CMake).
# Usage (from WSL): bash build/seal4/run_kvseal_cuda.sh build | test | all
# Runs on GPU1 only via CUDA_VISIBLE_DEVICES=1 and prints nvidia-smi before/after the test.
set -euo pipefail

ROOT="${CX_S_ROOT:-/mnt/c/CX-S}"
NVCC="${NVCC:-/usr/local/cuda/bin/nvcc}"
INC="$ROOT/vendor/strata/engine/include"
SRC="$ROOT/vendor/strata/engine/src/qwen35/q36_seal4_lossless.cu"
TEST_SRC="$ROOT/build/seal4/kv_seal4_lossless_test.cpp"
BIN="$ROOT/build/seal4/kv_seal4_lossless_test"
VECTORS="$ROOT/build/seal4/kvseal_vectors"
CPP_OUT="$ROOT/build/seal4/kvseal_vectors/cpp_out"
RESULT_JSON="$ROOT/data/reports/seal4/kvseal_cuda_result.json"

ts() { date '+%H:%M:%S'; }

do_build() {
    echo "[$(ts)] [INFO] nvcc=$($NVCC --version | tail -n 2 | tr '\n' ' ')"
    echo "[$(ts)] [INFO] build: $TEST_SRC + $SRC -> $BIN"
    cd "$ROOT"
    "$NVCC" -std=c++17 -O2 -arch=sm_86 -I "$INC" "$TEST_SRC" "$SRC" -o "$BIN"
    echo "[$(ts)] [INFO] build OK: $(ls -l "$BIN" | awk '{print $5}') bytes sha256=$(sha256sum "$BIN" | awk '{print $1}')"
}

do_test() {
    cd "$ROOT"
    mkdir -p "$CPP_OUT" "$(dirname "$RESULT_JSON")"
    echo "[$(ts)] [INFO] GPU status before test:"
    nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv || nvidia-smi
    echo "[$(ts)] [INFO] compute apps before test:"
    nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv || true
    echo "[$(ts)] [INFO] run: CUDA_VISIBLE_DEVICES=1 $BIN --vectors $VECTORS --out $CPP_OUT --json $RESULT_JSON"
    set +e
    CUDA_VISIBLE_DEVICES=1 "$BIN" --vectors "$VECTORS" --out "$CPP_OUT" --json "$RESULT_JSON"
    rc=$?
    set -e
    echo "[$(ts)] [INFO] test exit=$rc GPU status after test:"
    nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv || nvidia-smi
    echo "[$(ts)] [INFO] compute apps after test:"
    nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv || true
    exit "$rc"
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
