#!/usr/bin/env python3
"""Random-init head structure/resource probe only. No accuracy measurement."""
import json
import os
import time
from pathlib import Path

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "1")
import torch  # noqa: E402

OUT = Path(r"c:\CX-S\data\reports\motivation_v2")
if not OUT.exists():
    OUT = Path("/mnt/c/CX-S/data/reports/motivation_v2")

D = 2048
DP = 256


class Pointer(torch.nn.Module):
    def __init__(self, residual_dim=0):
        super().__init__()
        self.q = torch.nn.Linear(D, DP)
        self.k = torch.nn.Linear(D, DP)
        self.scale = 1 / (DP ** 0.5)
        self.residual = None
        if residual_dim:
            self.residual = torch.nn.Sequential(
                torch.nn.Linear(DP, residual_dim), torch.nn.GELU(),
                torch.nn.Linear(residual_dim, 1))

    def forward(self, h, opts):
        query = self.q(h)
        keys = self.k(opts)
        z = (keys @ query) * self.scale
        if self.residual is not None:
            z = z + self.residual(keys * query.unsqueeze(0)).squeeze(-1)
        return z


result = {
    "source": "random initialization; structure/resource only; no accuracy meaning",
    "d": D, "dp": DP,
    "torch": torch.__version__,
    "cuda_available": torch.cuda.is_available(),
    "device_count_visible": torch.cuda.device_count(),
    "devices": [],
    "cases": [],
    "analytic": {
        "pointer_qk_params": 2 * (D * DP + DP),
        "pointer_qk_fp32_bytes": 4 * 2 * (D * DP + DP),
        "pointer_qk_bf16_bytes": 2 * 2 * (D * DP + DP),
        "lm_head_params": 248320 * D,
        "lm_head_bf16_bytes_excluding_scales": 2 * 248320 * D,
        "full_vocab_logits_flops_per_row_approx": 2 * D * 248320,
        "selected_K_logits_flops_per_row_approx": 2 * D * 8,
    },
}
for i in range(torch.cuda.device_count()):
    p = torch.cuda.get_device_properties(i)
    result["devices"].append({"index": i, "name": p.name, "total_memory": p.total_memory})

for residual in (0, 256):
    for dtype in (torch.float32, torch.bfloat16):
        if not torch.cuda.is_available():
            continue
        device = torch.device("cuda:0")
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats(device)
        model = Pointer(residual).to(device=device, dtype=dtype).eval()
        nparams = sum(p.numel() for p in model.parameters())
        for k in (2, 4, 8):
            h = torch.randn(D, device=device, dtype=dtype)
            opts = torch.randn(k, D, device=device, dtype=dtype)
            with torch.no_grad():
                for _ in range(50):
                    model(h, opts)
                torch.cuda.synchronize()
                times = []
                for _ in range(300):
                    t0 = time.perf_counter()
                    z = model(h, opts)
                    torch.cuda.synchronize()
                    times.append((time.perf_counter() - t0) * 1000)
            times.sort()
            result["cases"].append({
                "residual_dim": residual, "dtype": str(dtype), "K": k,
                "params": nparams, "output_shape": list(z.shape),
                "cuda_peak_allocated_bytes": torch.cuda.max_memory_allocated(device),
                "latency_ms_p50": times[len(times) // 2],
                "latency_ms_p95": times[int(0.95 * (len(times) - 1))],
                "note": "head-only GPU launch/synchronize latency; excludes backbone and prefill",
            })
        del model
        torch.cuda.empty_cache()

(OUT / "head_random_resource.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
