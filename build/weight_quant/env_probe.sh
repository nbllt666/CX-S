#!/usr/bin/env bash
# T6 environment probe (read-only, no installs).
set -u
echo "=== date ==="
date -u +%Y-%m-%dT%H:%M:%SZ
echo "=== nvidia-smi (head) ==="
nvidia-smi | head -14
echo "=== nvidia-smi gpu query ==="
nvidia-smi --query-gpu=index,name,driver_version,memory.used,memory.total,utilization.gpu --format=csv,noheader
echo "=== CUDA toolkits ==="
ls -d /usr/local/cuda* 2>/dev/null
/usr/local/cuda/bin/nvcc --version 2>/dev/null | tail -2 || true
echo "=== python ==="
python3 --version
/opt/vv/bin/python --version
echo "=== endpoint checks (15s timeout each) ==="
for u in \
  https://pypi.org/simple/uv/ \
  https://download.pytorch.org/whl/cu130/ \
  https://download.pytorch.org/whl/cu128/ \
  https://astral.sh/uv/install.sh \
  https://github.com/astral-sh/uv/releases/latest \
  https://huggingface.co/api/models/Qwen/Qwen3-0.6B \
  https://hf-mirror.com/api/models/Qwen/Qwen3-0.6B \
  https://hf-mirror.com/api/datasets/allenai/c4 \
  https://hf-mirror.com/api/datasets/Salesforce/wikitext \
  https://raw.githubusercontent.com/IST-DASLab/GSQ/main/pyproject.toml ; do
  code=$(timeout 15 curl -sS -L -o /dev/null -w "%{http_code}" "$u" 2>/dev/null || echo TIMEOUT)
  echo "$code $u"
done
echo "=== uv ==="
command -v uv || echo "uv not installed"
echo "=== disk ==="
df -h /root /mnt/c | tail -n +1
echo "=== /opt/vv untouched marker ==="
/opt/vv/bin/python -c "import importlib.metadata as m; print('vllm', m.version('vllm'), 'humming-kernels', m.version('humming-kernels'))"
