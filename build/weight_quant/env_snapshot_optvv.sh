#!/usr/bin/env bash
# T6: read-only snapshot of /opt/vv and clone provenance for IST-DASLab/GSQ + RCO.
# Must be run inside WSL as root: wsl -u root bash /mnt/c/CX-S/build/weight_quant/env_snapshot_optvv.sh
set -u

REPORTS=/mnt/c/CX-S/data/reports/weight_quant
SP=/opt/vv/lib/python3.12/site-packages
mkdir -p "$REPORTS"

# --- 1. clone provenance -----------------------------------------------------
{
  echo "=== GSQ clone record ==="
  echo "remote=$(git -C /root/quant/GSQ remote get-url origin)"
  echo "head=$(git -C /root/quant/GSQ rev-parse HEAD)"
  echo "branch=$(git -C /root/quant/GSQ rev-parse --abbrev-ref HEAD)"
  echo "commit_date=$(git -C /root/quant/GSQ log -1 --format=%cI)"
  echo "clone_time_utc=2026-12-20T00:02:21Z"
  echo "record_time_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "path=/root/quant/GSQ"
  echo "size=$(du -sh /root/quant/GSQ | cut -f1)"
  echo "file_count=$(git -C /root/quant/GSQ ls-files | wc -l)"
} > "$REPORTS/clone_gsq.log"

{
  echo "=== RCO clone record ==="
  echo "remote=$(git -C /root/quant/RCO remote get-url origin)"
  echo "head=$(git -C /root/quant/RCO rev-parse HEAD)"
  echo "branch=$(git -C /root/quant/RCO rev-parse --abbrev-ref HEAD)"
  echo "commit_date=$(git -C /root/quant/RCO log -1 --format=%cI)"
  echo "clone_time_utc=2026-12-20T00:02:37Z"
  echo "record_time_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "path=/root/quant/RCO"
  echo "size=$(du -sh /root/quant/RCO | cut -f1)"
  echo "file_count=$(git -C /root/quant/RCO ls-files | wc -l)"
} > "$REPORTS/clone_rco.log"

# --- 2. /opt/vv snapshot (read-only) ----------------------------------------
OUT="$REPORTS/opt_vv_snapshot.log"
{
  echo "snapshot_time_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "python=$(/opt/vv/bin/python --version 2>&1)"
  for d in vllm-0.34.0.dist-info humming_kernels-0.1.19.dist-info \
           vllm_gguf_plugin-0.0.5.dist-info cxs_residual_hook-0.0.1.dist-info; do
    echo "--- $d ---"
    ls -ld "$SP/$d" 2>&1
    grep -E "^(Name|Version|Summary):" "$SP/$d/METADATA" 2>&1
    sha256sum "$SP/$d/METADATA" "$SP/$d/RECORD" 2>&1
  done
  echo "--- pth ---"
  ls -l "$SP/cxs_repo_plugins.pth" 2>&1
  sha256sum "$SP/cxs_repo_plugins.pth" 2>&1
  cat "$SP/cxs_repo_plugins.pth" 2>&1
  echo "--- key dirs ---"
  ls -ld "$SP/vllm" "$SP/humming" "$SP/vllm_gguf_plugin" "$SP"/cxs_residual_hook* 2>&1
} > "$OUT"

/opt/vv/bin/python -m pip freeze > "$REPORTS/opt_vv_pip_freeze.log" 2>&1

# --- 3. key versions --------------------------------------------------------
/opt/vv/bin/python - > "$REPORTS/opt_vv_versions.json" 2>&1 <<'PY'
import json
from importlib.metadata import version, distribution

out = {}
for n in ["vllm", "humming-kernels", "vllm-gguf-plugin", "cxs-residual-hook",
          "torch", "transformers", "compressed-tensors", "flashinfer-python",
          "huggingface_hub", "hf-xet", "safetensors", "numpy"]:
    try:
        d = distribution(n)
        out[n] = {"version": d.version, "dist_info": str(d._path)}
    except Exception as e:  # noqa: BLE001
        out[n] = {"error": repr(e)}
print(json.dumps(out, ensure_ascii=False, indent=2))
PY

cat "$OUT"
echo "=== versions ==="
cat "$REPORTS/opt_vv_versions.json"
