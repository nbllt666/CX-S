#!/usr/bin/env bash
# T6: align isolated venv humming-kernels with /opt/vv 0.1.19 per GSQ README
# ("pip install humming-kernels[cu13]"). Does NOT modify /opt/vv.
set -uo pipefail
REPORTS=/mnt/c/CX-S/data/reports/weight_quant
LOG="$REPORTS/env_humming_upgrade.log"
: > "$LOG"
exec > >(tee -a "$LOG") 2>&1
export HOME=/root
export PATH="/root/.local/bin:/root/.cargo/bin:$PATH"
export UV_CACHE_DIR=/root/quant/uv_cache

echo "=== start $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
echo "before:"
/root/quant/venv/bin/python -c "import importlib.metadata as m; print('humming-kernels', m.version('humming-kernels'))" 2>&1 || true

uv pip install --python /root/quant/venv/bin/python "humming-kernels[cu13]==0.1.19"
rc=$?
echo "uv pip install rc=$rc"
echo "after:"
/root/quant/venv/bin/python -c "import importlib.metadata as m; print('humming-kernels', m.version('humming-kernels'))" 2>&1 || true
/root/quant/venv/bin/python -c "import humming; from humming.layer import HummingLayer; print('import ok', humming.__file__)" 2>&1 || true
if [ "$rc" -eq 0 ]; then
  uv pip freeze --python /root/quant/venv/bin/python > "$REPORTS/env_venv_freeze.txt"
fi
echo "=== end $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
exit "$rc"
