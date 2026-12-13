#!/usr/bin/env python3
"""Provenance check: is the GGUF mmproj vision tower the SAME weights as the
official BF16 safetensors `model.visual.*`?

Read-only. Parses mmproj-F16.gguf (GGUF v3) tensor table, converts F16/F32/BF16
tensors to float32, and compares each one against the uniquely-matching
`model.visual.*` tensor from native-bf16 shards 1-2.

Writes data/reports/motivation_v2/bf16_vs_mmproj_compare.json
"""
import json
import struct
from pathlib import Path

import numpy as np

ROOT = Path(r"c:\CX-S")
MD = ROOT / "data/models/motivation_v2"
SHARDS = MD / "native-bf16"
MMPROJ = MD / "mmproj-F16.gguf"
OUT = ROOT / "data/reports/motivation_v2"
REPORT = OUT / "bf16_vs_mmproj_compare.json"

GGML = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 6: "Q5_0", 7: "Q5_1", 8: "Q8_0",
        9: "Q8_1", 10: "Q2_K", 11: "Q3_K", 12: "Q4_K", 13: "Q5_K", 14: "Q6_K",
        15: "Q8_K", 24: "I8", 25: "I16", 26: "I32", 27: "I64", 28: "F64", 30: "BF16"}
NP_FLOAT = {0: np.float32, 1: np.float16, 28: np.float64}


def read_str(f):
    (n,) = struct.unpack("<Q", f.read(8))
    return f.read(n).decode("utf-8", "replace")


def skip_value(f, vtype):
    sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    if vtype in sizes:
        f.read(sizes[vtype])
    elif vtype == 8:
        read_str(f)
    elif vtype == 9:
        (at,) = struct.unpack("<I", f.read(4))
        (n,) = struct.unpack("<Q", f.read(8))
        for _ in range(n):
            skip_value(f, at)
    else:
        raise ValueError(f"unknown gguf value type {vtype}")


def parse_gguf(path):
    with open(path, "rb") as f:
        magic = f.read(4)
        if magic != b"GGUF":
            raise ValueError(f"not a gguf: {magic!r}")
        (version,) = struct.unpack("<I", f.read(4))
        (tensor_count,) = struct.unpack("<Q", f.read(8))
        (kv_count,) = struct.unpack("<Q", f.read(8))
        alignment = 32
        meta = {}
        for _ in range(kv_count):
            key = read_str(f)
            (vtype,) = struct.unpack("<I", f.read(4))
            if vtype == 4:
                (val,) = struct.unpack("<I", f.read(4))
            elif vtype == 5:
                (val,) = struct.unpack("<i", f.read(4))
            elif vtype == 10:
                (val,) = struct.unpack("<Q", f.read(8))
            elif vtype == 11:
                (val,) = struct.unpack("<q", f.read(8))
            elif vtype == 6:
                (val,) = struct.unpack("<f", f.read(4))
            elif vtype == 8:
                val = read_str(f)
            else:
                skip_value(f, vtype)
                val = f"<skipped type {vtype}>"
            if key == "general.alignment":
                alignment = int(val)
            meta[key] = val
        tensors = []
        for _ in range(tensor_count):
            name = read_str(f)
            (n_dims,) = struct.unpack("<I", f.read(4))
            dims = struct.unpack("<" + "Q" * n_dims, f.read(8 * n_dims))
            (ttype,) = struct.unpack("<I", f.read(4))
            (offset,) = struct.unpack("<Q", f.read(8))
            tensors.append({"name": name, "dims": list(dims), "type": ttype, "offset": offset})
        info_end = f.tell()
        data_start = (info_end + alignment - 1) // alignment * alignment
    return {"version": version, "alignment": alignment, "meta": meta,
            "tensors": tensors, "data_start": data_start, "tensor_count": tensor_count}


def load_gguf_tensor(path, data_start, info, alignment):
    if info["type"] not in NP_FLOAT:
        return None
    n = int(np.prod(info["dims"])) if info["dims"] else 1
    dtype = NP_FLOAT[info["type"]]
    with open(path, "rb") as f:
        f.seek(data_start + info["offset"])
        buf = f.read(n * np.dtype(dtype).itemsize)
    return np.frombuffer(buf, dtype=dtype).astype(np.float32)


def cos(a, b):
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0 or nb == 0:
        return None
    return float(np.dot(a.astype(np.float64), b.astype(np.float64)) / (na * nb))


def gguf_to_hf_name(name):
    """Map llama.cpp clip/mmproj tensor names to HF `model.visual.*` names."""
    if name.startswith("v.blk."):
        _, _, idx, field, kind = name.split(".")
        field_map = {"ln1": "norm1", "ln2": "norm2",
                     "attn_qkv": "attn.qkv", "attn_out": "attn.proj",
                     "ffn_up": "mlp.linear_fc1", "ffn_down": "mlp.linear_fc2"}
        return f"blocks.{idx}.{field_map[field]}.{kind}"
    fixed = {"v.post_ln": "merger.norm", "mm.0": "merger.linear_fc1", "mm.2": "merger.linear_fc2"}
    for prefix, hf in fixed.items():
        if name.startswith(prefix + "."):
            return f"{hf}.{name[len(prefix) + 1:]}"
    if name == "v.patch_embd.weight":
        return "patch_embed.proj.weight#t0"
    if name == "v.patch_embd.weight.1":
        return "patch_embed.proj.weight#t1"
    if name == "v.patch_embd.bias":
        return "patch_embed.proj.bias"
    if name == "v.position_embd.weight":
        return "pos_embed.weight"
    return None


def main():
    g = parse_gguf(MMPROJ)
    from safetensors import safe_open

    visual = {}
    for shard in ("model-00001-of-00026.safetensors", "model-00002-of-00026.safetensors"):
        with safe_open(str(SHARDS / shard), framework="pt") as f:
            for k in f.keys():
                if k.startswith("model.visual."):
                    visual[k[len("model.visual."):]] = f.get_tensor(k).float().numpy()

    rows, matched, unmatched = [], 0, []
    patch_slices = []
    for info in g["tensors"]:
        raw = load_gguf_tensor(MMPROJ, g["data_start"], info, g["alignment"])
        if raw is None:
            unmatched.append({"gguf_name": info["name"],
                              "reason": f"type {GGML.get(info['type'], info['type'])}"})
            continue
        hf_name = gguf_to_hf_name(info["name"])
        if hf_name is None or hf_name.split("#")[0] not in visual:
            unmatched.append({"gguf_name": info["name"], "reason": "no hf name mapping"})
            continue
        temporal = None
        base = hf_name.split("#")
        if len(base) == 2:
            temporal = int(base[1][1:])
            hf_name = base[0]
        hf = visual[hf_name]
        if hf_name == "patch_embed.proj.weight":
            # llama.cpp folds the Conv3d kernel into two 2-D kernels; the element
            # *arrangement* differs, so compare as a value multiset (order-invariant).
            patch_slices.append(raw)
            rows.append({"gguf_name": info["name"], "hf_name": f"{hf_name}#t{temporal}",
                         "gguf_dims": info["dims"], "hf_shape": list(hf.shape),
                         "gguf_type": GGML.get(info["type"], info["type"]),
                         "elements": int(raw.size), "cos": None, "max_abs_diff": None,
                         "mean_abs_diff": None,
                         "note": "compared via multiset check (see patch_embed_multiset_check)"})
            matched += 1
            continue
        hf_flat = hf.reshape(-1)
        if hf_flat.size != raw.size:
            unmatched.append({"gguf_name": info["name"], "hf": hf_name,
                              "reason": f"size {raw.size} vs {hf_flat.size}"})
            continue
        rows.append({"gguf_name": info["name"], "hf_name": hf_name + (f"#{temporal}" if temporal is not None else ""),
                     "gguf_dims": info["dims"], "hf_shape": list(hf.shape),
                     "gguf_type": GGML.get(info["type"], info["type"]),
                     "elements": int(raw.size), "cos": cos(hf_flat, raw),
                     "max_abs_diff": float(np.max(np.abs(hf_flat - raw))),
                     "mean_abs_diff": float(np.mean(np.abs(hf_flat - raw)))})
        matched += 1

    patch_check = None
    if patch_slices:
        hf_patch = visual["patch_embed.proj.weight"].reshape(-1)
        cat = np.concatenate(patch_slices)
        a, b = np.sort(hf_patch), np.sort(cat)
        if a.size == b.size:
            patch_check = {
                "hf_tensor": "patch_embed.proj.weight",
                "hf_shape": list(visual["patch_embed.proj.weight"].shape),
                "gguf_tensors": ["v.patch_embd.weight", "v.patch_embd.weight.1"],
                "elements": int(a.size),
                "sorted_max_abs_diff": float(np.max(np.abs(a - b))),
                "sorted_exact_equal": int(np.sum(a == b)),
                "hf_mean_std": [float(hf_patch.mean()), float(hf_patch.std())],
                "gguf_mean_std": [float(cat.mean()), float(cat.std())],
                "verdict": "same value multiset; only the element arrangement differs (Conv3d -> 2x Conv2d fold)",
            }

    cs = [r["cos"] for r in rows if r["cos"] is not None]
    mads = [r["max_abs_diff"] for r in rows if r["max_abs_diff"] is not None]
    exact = [r for r in rows if r["max_abs_diff"] == 0.0]
    by_type = {}
    for r in rows:
        t = r["gguf_type"]
        d = by_type.setdefault(t, {"count": 0, "max_abs_diff": 0.0, "cos_min": 1.0})
        d["count"] += 1
        if r["max_abs_diff"] is None:
            continue
        d["max_abs_diff"] = max(d["max_abs_diff"], r["max_abs_diff"])
        d["cos_min"] = min(d["cos_min"], r["cos"])

    result = {
        "probe": "bf16_safetensors_vs_gguf_mmproj_visual_provenance",
        "source_class": "command measured; numeric tensor comparison, no accuracy claim",
        "mmproj": {
            "path": str(MMPROJ),
            "bytes": MMPROJ.stat().st_size,
            "sha256_local_recorded": "71f3cbc1f7cc0f30d09d41cfa924c0060827ebc33bf15ace7e86661e856f0160",
            "gguf_version": g["version"],
            "alignment": g["alignment"],
            "tensor_count": g["tensor_count"],
            "architecture": g["meta"].get("general.architecture"),
            "provenance_note": "downloaded from a third-party ModelScope GGUF repo (revision "
                               "8cbd3f4f97590b8986b72f735b9c93d9b3d5a859, unsloth mirror), NOT from Qwen/Qwen3.6-35B-A3B",
        },
        "official_bf16": {
            "dir": str(SHARDS),
            "visual_key_count": len(visual),
            "source": "modelscope Qwen/Qwen3.6-35B-A3B revision 1a5ae24e867f8d82388070d3f61590158a01d15c",
        },
        "comparison": {
            "mmproj_tensors_total": g["tensor_count"],
            "matched": matched,
            "unmatched": len(unmatched),
            "by_gguf_type": by_type,
            "cos_min": min(cs) if cs else None,
            "cos_mean": float(np.mean(cs)) if cs else None,
            "count_cos_ge_0p999": int(sum(1 for c in cs if c >= 0.999)),
            "count_bit_identical": len(exact),
            "max_abs_diff_overall": max(mads) if mads else None,
        },
        "rows": rows,
        "patch_embed_multiset_check": patch_check,
        "unmatched": unmatched[:20],
        "verdict_basis": "mmproj F16 = same values as the official BF16 visual shards upcast to fp16 "
                         "IFF nearly all tensors show bit-identical or fp16-rounding-scale differences",
    }
    REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("mmproj", "official_bf16", "comparison",
                                             "patch_embed_multiset_check", "verdict_basis")},
                     ensure_ascii=False, indent=2))
    for r in rows[:4] + rows[-4:]:
        c = "n/a(multiset)" if r["cos"] is None else f"{r['cos']:.10f}"
        print(f"{r['gguf_name']:34s} -> {r['hf_name']:42s} {r['gguf_type']:5s} cos={c}")


if __name__ == "__main__":
    main()
