#!/usr/bin/env bash
# T6: CLI/import smoke checks (no model load, no quantization, no GPU kernels).
set -u
REPORTS=/mnt/c/CX-S/data/reports/weight_quant
VENV=/root/quant/venv
LOG="$REPORTS/cli_smoke.log"
: > "$LOG"
exec > >(tee -a "$LOG") 2>&1
export HOME=/root
export PATH="/root/.local/bin:$PATH"
export CUDA_VISIBLE_DEVICES=1
export TOKENIZERS_PARALLELISM=false

echo "=== uv version ==="
/root/.local/bin/uv --version

echo "=== GSQ main.py --help ==="
cd /root/quant/GSQ
"$VENV/bin/python" main.py --help | head -12
echo "rc=$?"

echo "=== GSQ save_model.py --help ==="
"$VENV/bin/python" save_model.py --help | head -12
echo "rc=$?"

echo "=== GSQ convert_to_humming.py --help ==="
"$VENV/bin/python" convert_to_humming.py --help | head -20
echo "rc=$?"

echo "=== GSQ tests/eval_humming_model.py --help ==="
"$VENV/bin/python" tests/eval_humming_model.py --help | head -20
echo "rc=$?"

echo "=== GSQ config load (verify_qwen3_06b_humming.yaml) ==="
"$VENV/bin/python" - <<'PY'
import sys
sys.path.insert(0, "/root/quant/GSQ")
from src.config import load_config
cfg = load_config("/root/quant/GSQ/configs/local/verify_qwen3_06b_humming.yaml")
print("model.name=", cfg.model.name, "gsq_bits=", cfg.quantization.gsq_bits,
      "groupsize=", cfg.quantization.groupsize, "dataset=", cfg.data.dataset_name,
      "num_samples=", cfg.data.num_samples, "max_length=", cfg.data.max_length)
PY
echo "rc=$?"

echo "=== GSQ 4-bit quantizer class selection (no GPU tensors) ==="
"$VENV/bin/python" - <<'PY'
import ast
p = "/root/quant/GSQ/src/trainer.py"
src = open(p).read()
print("trainer has gsq_bits in [3, 4] -> GumbelQuantizerInt:", "gsq_bits in [3, 4]" in src)
print("gumbel_quantizer_int bits=4 grid [-8,7]:", "self.min_grid = -(2 ** (bits - 1))" in open("/root/quant/GSQ/src/quantization/gumbel_quantizer_int.py").read())
PY

echo "=== RCO imports in GSQ venv (no GPU) ==="
"$VENV/bin/python" - <<'PY'
import sys
sys.path.insert(0, "/root/quant/RCO/src")
for m in ["common", "metrics", "grouping", "store", "models", "data", "manifold"]:
    try:
        __import__(m)
        print("OK  ", m)
    except Exception as e:  # noqa: BLE001
        print("FAIL", m, repr(e))
PY

echo "=== RCO CLI --help in GSQ venv ==="
cd /root/quant/RCO
"$VENV/bin/python" rco_search_quant.py --help | head -12
echo "rc=$?"
"$VENV/bin/python" run_build_checkpoint.py quant --help | head -18
echo "rc=$?"

echo "=== humming 0.1.19 isolated venv ==="
"$VENV/bin/python" -c "import importlib.metadata as m; import humming; from humming.layer import HummingLayer; print('humming-kernels', m.version('humming-kernels'), humming.__file__)"
echo "rc=$?"

echo "=== GSQ official tests that do not need GPU? collect only ==="
"$VENV/bin/python" -m pytest --collect-only -q tests/test_config_placeholders.py tests/test_humming_pack.py tests/test_humming_checkpoint.py 2>&1 | tail -12
