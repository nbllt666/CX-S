#!/usr/bin/env bash
# T6 read-only inspection of /opt/vv installed humming-kernels 0.1.19 (no modification).
set -u
M=/opt/vv/lib/python3.12/site-packages/humming_kernels-0.1.19.dist-info/METADATA
H=/opt/vv/lib/python3.12/site-packages/humming

echo "=== METADATA header ==="
head -30 "$M"

echo "=== METADATA activation/format keywords ==="
grep -nEi "A8|A4|W4A|int8|int4|fp8|fp4|e4m3|e2m1|activation|WNA16|W8A8|W4A|W16|mxfp|nvfp|gptq|awq" "$M" | head -100

echo "=== dtypes.py ==="
sed -n '1,180p' "$H/dtypes.py"

echo "=== schema/humming.py ==="
sed -n '1,260p' "$H/schema/humming.py"

echo "=== config/enum.py ==="
sed -n '1,200p' "$H/config/enum.py"

echo "=== device.py ==="
sed -n '1,160p' "$H/device.py"

echo "=== ops/input.py ==="
sed -n '1,200p' "$H/ops/input.py"

echo "=== kernel/process_input.py head ==="
sed -n '1,140p' "$H/kernel/process_input.py"

echo "=== grep activation dtypes across humming ==="
grep -rnE "fp8|e4m3|e2m1|fp4|int8|uint8|int4|uint4|A8|A4" "$H" --include="*.py" | head -120
