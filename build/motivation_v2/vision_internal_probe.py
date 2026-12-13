#!/usr/bin/env python3
"""AC-5-style internal ViT block probe using only native shards 1-2.

Read-only to model/source weights. Writes JSON summaries and optional small refs
under data/reports/motivation_v2. No accuracy claim.
"""
import hashlib
import json
import os
import time
from pathlib import Path

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "1")
import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, Qwen3_5MoeConfig, Qwen3_5MoeVisionModel

ROOT = Path(r"c:\CX-S")
if not ROOT.exists():
    ROOT = Path("/mnt/c/CX-S")
MODELS = ROOT / "data/models/motivation_v2"
SHARDS = MODELS / "native-bf16"
OUT = ROOT / "data/reports/motivation_v2"
IMAGE = ROOT / "vendor/strata/terminal/tools/qwen35/pictures/shapes.png"

cfg = Qwen3_5MoeConfig.from_pretrained(MODELS / "native-config.json")
with open(OUT / "qwen36_native_index.json", encoding="utf-8") as f:
    index = json.load(f)
visual_keys = [k for k in index["weight_map"] if k.startswith("model.visual.")]
needed = sorted({index["weight_map"][k] for k in visual_keys})
if needed != ["model-00001-of-00026.safetensors", "model-00002-of-00026.safetensors"]:
    raise RuntimeError(f"unexpected visual shards: {needed}")

from safetensors.torch import load_file  # noqa: E402

state = {}
for name in needed:
    path = SHARDS / name
    if not path.is_file():
        raise FileNotFoundError(path)
    state.update(load_file(str(path)))
state = {k[len("model.visual."):]: v for k, v in state.items() if k.startswith("model.visual.")}

device = "cuda" if torch.cuda.is_available() else "cpu"
dtype = torch.bfloat16 if device == "cuda" else torch.float32
model = Qwen3_5MoeVisionModel(cfg.vision_config)
missing, unexpected = model.load_state_dict(state, strict=False)
if missing or unexpected:
    raise RuntimeError(f"state mismatch missing={missing[:10]} unexpected={unexpected[:10]}")
model = model.to(device=device, dtype=dtype).eval()
processor = AutoImageProcessor.from_pretrained(MODELS / "visual-processor", trust_remote_code=False)
image = Image.open(IMAGE).convert("RGB")
inputs = processor(images=[image], return_tensors="pt")
pixel_values = inputs["pixel_values"].to(device=device, dtype=dtype)
grid_thw = inputs["image_grid_thw"].to(device)

captured = {}
handles = []
for i, block in enumerate(model.blocks):
    def hook(_module, _args, output, i=i):
        # Pre-merger residual-stream output of block i, [N,1152].
        captured[i] = output.detach().float().cpu()
    handles.append(block.register_forward_hook(hook))


def encode_once():
    captured.clear()
    if device == "cuda":
        torch.cuda.synchronize()
    t0 = time.perf_counter()
    with torch.no_grad():
        out = model(pixel_values, grid_thw=grid_thw, output_hidden_states=True)
    if device == "cuda":
        torch.cuda.synchronize()
    elapsed_ms = (time.perf_counter() - t0) * 1000
    return {i: t.clone() for i, t in captured.items()}, out, elapsed_ms


a, out_a, ms_a = encode_once()
b, out_b, ms_b = encode_once()
for h in handles:
    h.remove()


def compare(x, y):
    x = x.reshape(-1).to(torch.float64).numpy()
    y = y.reshape(-1).to(torch.float64).numpy()
    nx = np.linalg.norm(x)
    ny = np.linalg.norm(y)
    if nx == 0 or ny == 0:
        return {"zero_vector": True, "cos": None, "nrmse": None}
    return {"zero_vector": False, "cos": float(np.dot(x, y) / (nx * ny)),
            "nrmse": float(np.linalg.norm(x - y) / max(nx, 1e-12)), "elements": int(x.size)}


layers = {}
for i in sorted(a):
    layers[f"block_{i:02d}_output"] = {
        "shape": list(a[i].shape), **compare(a[i], b[i]),
        "interpretation": "ViT block residual output BEFORE post norm/merger; not SVE/projected, not LLM hidden",
    }
# Record final pre-merger and projected output comparisons too.
final_a = out_a.last_hidden_state.detach().float().cpu()
final_b = out_b.last_hidden_state.detach().float().cpu()
proj_a = out_a.pooler_output.detach().float().cpu()
proj_b = out_b.pooler_output.detach().float().cpu()
layers["last_hidden_state_pre_merger"] = {"shape": list(final_a.shape), **compare(final_a, final_b)}
layers["pooler_output_projected"] = {"shape": list(proj_a.shape), **compare(proj_a, proj_b),
                                     "interpretation": "post-norm + merger; equivalent role to SVE rows, NOT internal tap"}
# Small authorized research refs: block 12 and 26 only, float32 CPU.
refs = {}
for i in (12, 26):
    rel = f"vision_tap_block{i:02d}_runA.f32"
    (OUT / rel).write_bytes(a[i].numpy().astype(np.float32).tobytes())
    refs[f"block_{i:02d}"] = {"path": rel, "dtype": "float32", "shape": list(a[i].shape),
                              "sha256": hashlib.sha256((OUT / rel).read_bytes()).hexdigest()}

result = {
    "source_class": "command measured, official native Qwen3.6-35B-A3B vision tower; NOT full 35B text model load",
    "model_revision_hf": "345d467b117d1fd5eda9b879a5988de9ae5f47a7",
    "visual_shards": needed,
    "visual_key_count": len(visual_keys),
    "load_state_missing": missing,
    "load_state_unexpected": unexpected,
    "device": device,
    "dtype": str(dtype),
    "image": str(IMAGE),
    "pixel_values_shape": list(pixel_values.shape),
    "grid_thw": grid_thw.cpu().tolist(),
    "encode_ms_run_a": ms_a,
    "encode_ms_run_b": ms_b,
    "output_hidden_states_count": len(out_a.hidden_states) if out_a.hidden_states else None,
    "layers": layers,
    "refs": refs,
    "note": "Two runs in one process; deterministic settings not separately forced; AC-5 full pass still needs fixed full model fingerprint, resolution and engine/runtime decision. Random/expert determinism irrelevant to vision but CUDA deterministic flags not set.",
}
(OUT / "vision_internal_tap_repeat.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({k: v for k, v in result.items() if k != "layers"}, ensure_ascii=False, indent=2))
for name in ("block_00_output", "block_12_output", "block_26_output", "last_hidden_state_pre_merger", "pooler_output_projected"):
    print(name, json.dumps(layers[name], ensure_ascii=False))
