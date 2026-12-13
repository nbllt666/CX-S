import importlib, sys
print("exe:", sys.executable)
print("ver:", sys.version.replace("\n", " "))
print("prefix:", sys.prefix)
for m in ("torch", "transformers", "accelerate", "safetensors", "PIL", "numpy", "psutil"):
    try:
        mod = importlib.import_module(m)
        print(f"{m}=={getattr(mod, '__version__', 'n/a')}")
    except Exception as e:
        print(f"{m} MISSING ({type(e).__name__})")
try:
    import torch
    print("cuda_available:", torch.cuda.is_available())
    print("cuda_version:", torch.version.cuda)
    print("device_count:", torch.cuda.device_count())
    for i in range(torch.cuda.device_count()):
        p = torch.cuda.get_device_properties(i)
        print(f"gpu{i}: {p.name} total={p.total_memory/2**30:.2f}GiB cc={p.major}.{p.minor}")
except Exception as e:
    print("cuda probe failed:", type(e).__name__, e)
