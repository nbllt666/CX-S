#!/usr/bin/env bash
# T8: convert GSQ compressed-tensors checkpoint -> Humming native layout.
#
# Usage (inside WSL, as root):
#   bash /mnt/c/CX-S/build/weight_quant/convert_humming_checkpoint.sh default
#   bash /mnt/c/CX-S/build/weight_quant/convert_humming_checkpoint.sh symmetric
#   bash /mnt/c/CX-S/build/weight_quant/convert_humming_checkpoint.sh verify-only
#
# Notes:
# - Uses the isolated GSQ venv (/root/quant/venv, humming-kernels 0.1.19).
# - Sets LD_LIBRARY_PATH so NVRTC finds libnvrtc-builtins.so.13.0 shipped in
#   the nvidia cu13 wheel (without it the first JIT compile fails with
#   "failed to open libnvrtc-builtins.so.13.0").
# - Does NOT modify /opt/vv or the GSQ repo.
set -uo pipefail

GSQ_DIR=${GSQ_DIR:-/root/quant/GSQ}
PY=${PY:-/root/quant/venv/bin/python}
IN_DIR=${IN_DIR:-/root/quant/checkpoints/qwen3_06b_gsq4}
OUT_DIR=${OUT_DIR:-/root/quant/checkpoints/qwen3_06b_gsq4_humming}
OUT_SYM_DIR=${OUT_SYM_DIR:-/root/quant/checkpoints/qwen3_06b_gsq4_humming_sym}
LOG_DIR=${LOG_DIR:-/mnt/c/CX-S/data/reports/weight_quant}
VERIFY_RE=${VERIFY_RE:-'.*\.layers\.0\.mlp\.gate_proj'}
MODE=${1:-default}

export CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-0}
export CUDA_HOME=${CUDA_HOME:-/usr/local/cuda-13}
export PATH=$CUDA_HOME/bin:$PATH
export LD_LIBRARY_PATH=/root/quant/venv/lib/python3.12/site-packages/nvidia/cu13/lib:${LD_LIBRARY_PATH:-}
export HF_HUB_OFFLINE=1

mkdir -p "$LOG_DIR"
cd "$GSQ_DIR" || exit 1

echo "[T8] python=$PY"
"$PY" -c 'import torch, humming, importlib.metadata as m; print("torch", torch.__version__, "humming-kernels", m.version("humming-kernels"), "humming_file", humming.__file__)'

case "$MODE" in
  verify-only)
    LOG="$LOG_DIR/humming_verify_only.log"
    "$PY" convert_to_humming.py --in-dir "$IN_DIR" --verify-only --verify-one "$VERIFY_RE" 2>&1 | tee "$LOG"
    rc=${PIPESTATUS[0]}
    echo "[T8] verify-only exit=$rc log=$LOG"
    exit $rc
    ;;
  default)
    LOG="$LOG_DIR/humming_convert_default.log"
    "$PY" convert_to_humming.py --in-dir "$IN_DIR" --out-dir "$OUT_DIR" --verify-one "$VERIFY_RE" 2>&1 | tee "$LOG"
    rc=${PIPESTATUS[0]}
    echo "[T8] convert default exit=$rc out=$OUT_DIR log=$LOG"
    exit $rc
    ;;
  symmetric)
    LOG="$LOG_DIR/humming_convert_symmetric.log"
    "$PY" convert_to_humming.py --in-dir "$IN_DIR" --out-dir "$OUT_SYM_DIR" --verify-one "$VERIFY_RE" --symmetric 2>&1 | tee "$LOG"
    rc=${PIPESTATUS[0]}
    echo "[T8] convert symmetric exit=$rc out=$OUT_SYM_DIR log=$LOG"
    exit $rc
    ;;
  *)
    echo "unknown mode: $MODE (expected default|symmetric|verify-only)" >&2
    exit 2
    ;;
esac
