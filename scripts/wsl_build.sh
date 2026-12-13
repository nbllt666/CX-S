#!/usr/bin/env bash
# 在 WSL/Linux 内构建 Strata 两套引擎（strata-q4-lite / strata-q36）。
# 用法：bash scripts/wsl_build.sh [all|qwen4|qwen36] [jobs]
set -euo pipefail

TARGET="${1:-all}"
JOBS="${2:-24}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENDOR="$ROOT/vendor/strata"
BUILD="$ROOT/build/engine"
NVCC="/usr/local/cuda/bin/nvcc"
export CUDACXX="$NVCC"
export PATH="/usr/local/cuda/bin:$PATH"

mkdir -p "$BUILD"

if ! "$NVCC" --version >/dev/null 2>&1; then
  echo "[build] nvcc 不可用" >&2
  exit 1
fi
if ! command -v cmake >/dev/null || ! command -v ninja >/dev/null; then
  echo "[build] 缺少 cmake / ninja" >&2
  exit 1
fi

build_qwen4() {
  echo "[build] strata-q4-lite ..."
  cmake -S "$VENDOR/engine/src/q4lite" -B "$BUILD/build-q4lite" -G Ninja \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_CUDA_FLAGS="-fmad=false -ftz=false" \
        -DQ4LITE_CUDA_ARCH=86
  cmake --build "$BUILD/build-q4lite" --target strata-q4-lite -j "$JOBS"
  cp "$BUILD/build-q4lite/strata-q4-lite" "$BUILD/strata-q4-lite"
  echo "[build] strata-q4-lite OK"
}

build_qwen36() {
  echo "[build] strata-q36 ..."
  cmake -S "$VENDOR/engine" -B "$BUILD/build-q36" -G Ninja \
        -DCMAKE_BUILD_TYPE=Release \
        -DSTRATA_ENABLE_CUDA=ON \
        -DCMAKE_CUDA_ARCHITECTURES=86 \
        -DCMAKE_CUDA_FLAGS="-fmad=false -ftz=false" \
        -DSTRATA_BUILD_TESTS=OFF \
        -DSTRATA_BUILD_INKLING=OFF \
        -DSTRATA_BUILD_INKLING2=OFF \
        -DSTRATA_BUILD_HY4=OFF \
        -DSTRATA_BUILD_LING32=OFF \
        -DSTRATA_BUILD_SPLIT=OFF \
        -DGGML_CCACHE=OFF
  cmake --build "$BUILD/build-q36" --target strata-q36 -j "$JOBS"
  cp "$BUILD/build-q36/strata-q36" "$BUILD/strata-q36"
  echo "[build] strata-q36 OK"
}

case "$TARGET" in
  all) build_qwen4; build_qwen36 ;;
  qwen4) build_qwen4 ;;
  qwen36) build_qwen36 ;;
  *) echo "用法: $0 [all|qwen4|qwen36] [jobs]" >&2; exit 2 ;;
esac

ls -lh "$BUILD"/strata-* 2>/dev/null || true
