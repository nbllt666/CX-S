#!/usr/bin/env bash
# T6: create an isolated uv/venv environment for IST-DASLab/GSQ under /root/quant.
# Does NOT touch /opt/vv. Uses GSQ's own scripts/setup_env.sh with SKIP_FLASH_ATTN=1
# (flash-attn is not imported by GSQ training code; setup_env.sh treats it as optional).
set -uo pipefail

REPORTS=/mnt/c/CX-S/data/reports/weight_quant
LOG="$REPORTS/env_setup.log"
VENV=/root/quant/venv
GSQ=/root/quant/GSQ

mkdir -p "$REPORTS" /root/quant/uv_cache /root/quant/uv_python
: > "$LOG"
exec > >(tee -a "$LOG") 2>&1

echo "=== setup start $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="

echo "=== [0] install uv (if missing) ==="
export HOME=/root
export PATH="/root/.local/bin:/root/.cargo/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh -o /root/quant/uv_install.sh
  echo "uv_installer_sha256=$(sha256sum /root/quant/uv_install.sh | cut -d' ' -f1)"
  sh /root/quant/uv_install.sh
fi
export PATH="/root/.local/bin:/root/.cargo/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "ERROR: uv install failed"
  exit 2
fi
uv --version

echo "=== [1] GSQ setup_env.sh (SKIP_FLASH_ATTN=1, TORCH_CUDA=cu130) ==="
echo "GSQ commit: $(git -C "$GSQ" rev-parse HEAD)"
cd "$GSQ"
export UV_PROJECT_ENVIRONMENT="$VENV"
export UV_CACHE_DIR=/root/quant/uv_cache
export UV_PYTHON_INSTALL_DIR=/root/quant/uv_python
export VENV_PATH="$VENV"
export SKIP_FLASH_ATTN=1
export TORCH_CUDA=cu130
bash scripts/setup_env.sh
rc=$?
echo "=== setup_env rc=$rc ==="

if [ "$rc" -eq 0 ]; then
  echo "=== [2] installed versions ==="
  "$VENV/bin/python" -m pip --version 2>/dev/null || true
  uv pip list --python "$VENV/bin/python" | grep -iE "^(torch|torchvision|vllm|transformers|accelerate|datasets|safetensors|compressed-tensors|lion-pytorch|humming-kernels|lm-eval|lighteval|ray|wandb|numpy|tiktoken|flashinfer)" || true
  uv pip freeze --python "$VENV/bin/python" > "$REPORTS/env_venv_freeze.txt"
  echo "=== [3] torch/cuda check (read-only, no model) ==="
  "$VENV/bin/python" - <<'PY'
import torch
print("torch", torch.__version__, "cuda_available", torch.cuda.is_available(),
      "cuda_version", torch.version.cuda, "device_count", torch.cuda.device_count())
if torch.cuda.is_available():
    print("device0", torch.cuda.get_device_name(0),
          "capability", torch.cuda.get_device_capability(0))
PY
  echo "=== import sanity (GSQ core) ==="
  "$VENV/bin/python" - <<'PY'
mods = ["transformers", "accelerate", "datasets", "safetensors",
        "compressed_tensors", "lion_pytorch", "wandb", "tqdm", "yaml",
        "dotenv", "tiktoken", "vllm", "humming", "lm_eval", "flash_attn"]
import importlib
for m in mods:
    try:
        mod = importlib.import_module(m)
        print("OK  ", m, getattr(mod, "__version__", "?"))
    except Exception as e:  # noqa: BLE001
        print("FAIL", m, repr(e))
PY
  echo "=== [4] humming version in isolated env ==="
  "$VENV/bin/python" -c "import importlib.metadata as m; print('humming-kernels', m.version('humming-kernels'))" 2>&1
  echo "=== [5] sm86 note ==="
  "$VENV/bin/python" -c "import torch; print('cap', torch.cuda.get_device_capability(0) if torch.cuda.is_available() else None)"
fi

echo "=== setup end $(date -u +%Y-%m-%dT%H:%M:%SZ) rc=$rc ==="
exit "$rc"
