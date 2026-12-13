#!/usr/bin/env bash
# Read-only environment probe for BF16 load test. No model/source modification.
set -u
echo "=== uname ==="
uname -a
echo "=== python ==="
/opt/vllm-venv/bin/python - <<'PY'
import importlib
mods = ["torch", "transformers", "accelerate", "safetensors", "PIL", "numpy", "psutil"]
for m in mods:
    try:
        mod = importlib.import_module(m)
        print(f"{m}=={getattr(mod, '__version__', 'n/a')}")
    except Exception as e:
        print(f"{m} MISSING ({type(e).__name__}: {e})")
try:
    import torch
    print("torch.cuda.is_available", torch.cuda.is_available())
    print("torch.version.cuda", torch.version.cuda)
    print("device_count", torch.cuda.device_count())
    print("bf16_supported", torch.cuda.is_bf16_supported())
    for i in range(torch.cuda.device_count()):
        p = torch.cuda.get_device_properties(i)
        print(f"gpu{i} {p.name} total={p.total_memory/2**30:.2f}GiB cc={p.major}.{p.minor}")
except Exception as e:
    print("torch cuda probe failed", type(e).__name__, e)
PY
echo "=== memory ==="
free -g
echo "=== cgroup mem limit ==="
cat /sys/fs/cgroup/memory.max 2>/dev/null || cat /sys/fs/cgroup/memory/memory.limit_in_bytes 2>/dev/null
echo "=== nvidia-smi ==="
nvidia-smi --query-gpu=index,name,memory.total,memory.used --format=csv
echo "=== model dir ==="
ls -la /mnt/c/CX-S/data/models/motivation_v2/native-bf16 | head -40
echo "=== shard count ==="
ls /mnt/c/CX-S/data/models/motivation_v2/native-bf16/*.safetensors 2>/dev/null | wc -l
echo "=== model root files ==="
ls /mnt/c/CX-S/data/models/motivation_v2
