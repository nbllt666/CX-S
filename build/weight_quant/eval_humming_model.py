#!/usr/bin/env python3
"""T8 Humming kernel end-to-end evaluation (W4A16 / W4A8 / W4A4) vs BF16 & CT dequant.

This script extends GSQ `tests/eval_humming_model.py` with:
  - BF16 baseline as ground truth (GSQ script only compared CT-dequant vs Humming);
  - the same logits MSE / cosine / top-1 and PPL metrics as T7
    (`build/weight_quant/eval_quant_model.py`) so results are directly comparable;
  - W4A8 (int8 activation, dynamic per-token) and W4A4 (int4 activation, dynamic
    per-token) modes in addition to W4A16 (bf16/fp16 activation).

Loading note (humming-kernels 0.1.19 vs GSQ convert_to_humming.py):
  GSQ commit 03fc1648 writes per-layer overrides as `"-:<regex>"` in the
  `quantization_config.dynamic` map, while humming 0.1.19 `from_safetensors`
  treats `"-:"` as an exclusion and expects `"+:"` for overrides. Rather than
  editing the converted checkpoint, this script reads the per-layer tensors
  directly and constructs `HummingLayer` with explicit schemas (the same
  construction path used by GSQ's `--verify-one`).

Activation schema
  - bf16: a_dtype = compute dtype (bfloat16/float16), input_quant_mode = "none"
  - int8: a_dtype = int8, input_quant_mode = "dynamic_token"
  - int4: a_dtype = int4, input_quant_mode = "dynamic_token"
  int8/int4 activation modes require the `--symmetric` checkpoint (no FP
  zero-point; with FP zero-point + int8 activation humming 0.1.19 JIT fails in
  loader_bzp.cuh static_assert(ElementA::kBits == 16)).

Usage:
  CUDA_VISIBLE_DEVICES=0 /root/quant/venv/bin/python \
    /mnt/c/CX-S/build/weight_quant/eval_humming_model.py \
    --ct-dir /root/quant/checkpoints/qwen3_06b_gsq4 \
    --base-model /root/quant/models/Qwen3-0.6B \
    --act-modes bf16 int8 int4 \
    --out /mnt/c/CX-S/data/reports/weight_quant/humming_e2e_eval.json
"""
from __future__ import annotations

import argparse
import gc
import json
import math
import os
import re
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors import safe_open


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dtype_from_name(name: str) -> torch.dtype:
    mapping = {"bfloat16": torch.bfloat16, "float16": torch.float16, "float32": torch.float32}
    if name not in mapping:
        raise ValueError(f"Unsupported dtype: {name}")
    return mapping[name]


def _dtype_name(dtype: torch.dtype) -> str:
    return str(dtype).replace("torch.", "")


# --------------------------------------------------------------------------
# prompts / tokenizer / weight map helpers (same as T7 eval_quant_model.py)
# --------------------------------------------------------------------------
def _read_weight_map(ckpt_dir: Path) -> tuple[dict[str, str], int]:
    idx = ckpt_dir / "model.safetensors.index.json"
    if idx.exists():
        obj = json.loads(idx.read_text(encoding="utf-8"))
        return obj["weight_map"], len(set(obj["weight_map"].values()))
    single = ckpt_dir / "model.safetensors"
    if not single.exists():
        raise FileNotFoundError(f"Neither index nor single safetensors found under {ckpt_dir}")
    with safe_open(str(single), framework="pt", device="cpu") as fh:
        wmap = {k: single.name for k in fh.keys()}
    return wmap, 1


def _load_prompts(path: Path) -> list[dict[str, Any]]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    prompts = obj.get("prompts", obj) if isinstance(obj, dict) else obj
    out = []
    for i, item in enumerate(prompts):
        if isinstance(item, str):
            out.append({"id": f"p{i + 1:02d}", "text": item})
        elif isinstance(item, dict):
            out.append(item)
        else:
            raise TypeError(f"Unsupported prompt entry: {type(item)}")
    return out


def _tokenize_prompts(tokenizer, prompts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for p in prompts:
        if "input_ids" in p:
            ids = torch.tensor(p["input_ids"], dtype=torch.long)
        else:
            ids = tokenizer(p["text"], return_tensors="pt", add_special_tokens=False).input_ids[0]
        out.append({"id": p.get("id", ""), "text": p.get("text", ""), "ids": ids})
    return out


def _finite_stats(logits: torch.Tensor) -> dict[str, int]:
    nonfinite = (~torch.isfinite(logits)).sum().item()
    return {
        "nan_or_inf_count": int(nonfinite),
        "numel": int(logits.numel()),
        "finite": bool(nonfinite == 0),
    }


def _mem_mib() -> dict[str, float]:
    return {
        "max_memory_allocated_mib": round(torch.cuda.max_memory_allocated() / (1024 ** 2), 2),
        "max_memory_reserved_mib": round(torch.cuda.max_memory_reserved() / (1024 ** 2), 2),
    }


# --------------------------------------------------------------------------
# model builders
# --------------------------------------------------------------------------
def _load_baseline_model(base_model: str, dtype: torch.dtype, device: str):
    from transformers import AutoModelForCausalLM

    kwargs = {"dtype": dtype, "attn_implementation": "sdpa", "local_files_only": True}
    try:
        model = AutoModelForCausalLM.from_pretrained(base_model, **kwargs)
    except TypeError:
        kwargs.pop("dtype")
        kwargs["torch_dtype"] = dtype
        model = AutoModelForCausalLM.from_pretrained(base_model, **kwargs)
    return model.to(device).eval()


def _build_ct_dequant_model(ct_dir: Path, base_model: str, dtype: torch.dtype, device: str):
    """Same as T7 eval_quant_model.py: packed CT -> dense bf16/fp16 weights."""
    from accelerate import init_empty_weights
    from accelerate.utils import set_module_tensor_to_device
    from compressed_tensors import PackedQuantizationCompressor
    from compressed_tensors.quantization import (
        QuantizationArgs,
        QuantizationScheme,
        QuantizationStrategy,
        QuantizationType,
    )
    from transformers import AutoConfig, AutoModelForCausalLM

    ct_cfg = json.loads((ct_dir / "config.json").read_text(encoding="utf-8"))
    qcfg = ct_cfg.get("quantization_config")
    if not qcfg:
        raise RuntimeError(f"config.json under {ct_dir} has no quantization_config")
    group = qcfg["config_groups"]["group_0"]
    wc = group["weights"]
    qargs = QuantizationArgs(
        num_bits=int(wc["num_bits"]),
        type=QuantizationType.INT,
        symmetric=bool(wc["symmetric"]),
        group_size=int(wc["group_size"]),
        strategy=QuantizationStrategy.GROUP,
    )
    scheme = QuantizationScheme(targets=["Linear"], weights=qargs)
    wmap, shard_count = _read_weight_map(ct_dir)

    cfg = AutoConfig.from_pretrained(base_model, trust_remote_code=True, local_files_only=True)
    with init_empty_weights():
        model = AutoModelForCausalLM.from_config(
            cfg, attn_implementation="sdpa", trust_remote_code=True
        ).eval()

    skip_suffixes = (".weight_packed", ".weight_scale", ".weight_shape")
    params = dict(model.named_parameters())
    buffers = dict(model.named_buffers())
    by_shard: dict[str, list[str]] = defaultdict(list)
    skipped_keys: list[str] = []
    for k, shard in wmap.items():
        if k.endswith(skip_suffixes):
            continue
        if k not in params and k not in buffers:
            skipped_keys.append(k)
            continue
        if k.endswith("inv_freq"):
            continue
        by_shard[shard].append(k)
    for shard, keys in sorted(by_shard.items()):
        with safe_open(str(ct_dir / shard), framework="pt", device="cpu") as fh:
            for k in keys:
                t = fh.get_tensor(k).to(dtype=dtype)
                set_module_tensor_to_device(model, k, device, value=t, dtype=dtype)

    quant_prefixes = sorted(
        {k[: -len(".weight_packed")] for k in wmap if k.endswith(".weight_packed")}
    )
    compressor = PackedQuantizationCompressor()
    raw: dict[str, torch.Tensor] = {}
    need_keys: dict[str, list[str]] = defaultdict(list)
    for prefix in quant_prefixes:
        for suf in ("weight_packed", "weight_scale", "weight_shape"):
            k = f"{prefix}.{suf}"
            if k not in wmap:
                raise KeyError(f"Missing quantized tensor {k} in checkpoint")
            need_keys[wmap[k]].append(k)
    for shard, keys in sorted(need_keys.items()):
        with safe_open(str(ct_dir / shard), framework="pt", device="cpu") as fh:
            for k in keys:
                raw[k] = fh.get_tensor(k)
    for prefix in quant_prefixes:
        comp = {
            "weight_packed": raw[f"{prefix}.weight_packed"],
            "weight_scale": raw[f"{prefix}.weight_scale"],
            "weight_shape": raw[f"{prefix}.weight_shape"],
        }
        deq = compressor.decompress(dict(comp), scheme)
        w = deq["weight"].to(dtype=dtype)
        set_module_tensor_to_device(model, f"{prefix}.weight", device, value=w, dtype=dtype)

    meta_params = [n for n, p in model.named_parameters() if p.device.type == "meta"]
    if meta_params:
        raise RuntimeError(f"{len(meta_params)} parameters left on meta: {meta_params[:8]}")
    model.eval()
    info = {
        "shard_count": shard_count,
        "quantized_linear_count": len(quant_prefixes),
        "quantized_linear_examples": quant_prefixes[:3],
        "quantization_config_group_0": group,
        "ignore": qcfg.get("ignore", []),
        "skipped_checkpoint_keys": skipped_keys[:10],
        "skipped_checkpoint_key_count": len(skipped_keys),
        "dequant_method": "compressed_tensors.PackedQuantizationCompressor.decompress (dense dequantize -> matmul)",
    }
    return model, info


class HummingLinearAdapter(nn.Module):
    """Drop-in adapter for nn.Linear using a HummingLayer on flattened input."""

    def __init__(self, hum_layer, in_features: int, out_features: int, bias=None):
        super().__init__()
        self.hum_layer = hum_layer
        self.in_features = in_features
        self.out_features = out_features
        if bias is not None:
            self.bias = nn.Parameter(bias, requires_grad=False)
        else:
            self.bias = None

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        orig_shape = x.shape
        x_flat = x.reshape(-1, self.in_features).contiguous()
        y = self.hum_layer(x_flat)
        y = y.reshape(*orig_shape[:-1], self.out_features)
        if self.bias is not None:
            y = y + self.bias
        return y


def _get_module_by_name(root: nn.Module, dotted: str) -> nn.Module:
    obj = root
    for part in dotted.split("."):
        obj = getattr(obj, part)
    return obj


def _test_module_by_name(root: nn.Module, dotted: str, replacement: nn.Module) -> None:
    parts = dotted.split(".")
    parent = root
    for p in parts[:-1]:
        parent = getattr(parent, p)
    setattr(parent, parts[-1], replacement)


def _load_non_quantized_weights(model: nn.Module, ct_dir: Path, dtype: torch.dtype, device: str):
    from accelerate.utils import set_module_tensor_to_device

    wmap, _ = _read_weight_map(ct_dir)
    quant_suffixes = (".weight_packed", ".weight_scale", ".weight_shape")
    by_shard: dict[str, list[str]] = defaultdict(list)
    for k, shard in wmap.items():
        if any(k.endswith(s) for s in quant_suffixes):
            continue
        by_shard[shard].append(k)
    params = dict(model.named_parameters())
    buffers = dict(model.named_buffers())
    for shard, keys in sorted(by_shard.items()):
        with safe_open(str(ct_dir / shard), framework="pt", device="cpu") as fh:
            for k in keys:
                if k.endswith("inv_freq"):
                    continue
                if k not in params and k not in buffers:
                    continue
                t = fh.get_tensor(k).to(dtype=dtype)
                set_module_tensor_to_device(model, k, device, value=t, dtype=dtype)


def _weight_schema_for_prefix(qc: dict, prefix: str):
    from humming import dtypes
    from humming.schema.humming import HummingWeightSchema

    base = qc["config_groups"]["group_0"]["weights"]
    w = dict(base)
    for key, cfg in (qc.get("dynamic") or {}).items():
        pat = key
        if pat.startswith("-:") or pat.startswith("+:"):
            pat = pat[2:]
        try:
            if re.fullmatch(pat, prefix):
                w.update(cfg)
                break
        except re.error:
            if pat.rstrip("$") in prefix:
                w.update(cfg)
                break
    return HummingWeightSchema(
        quant_method="humming",
        b_dtype=dtypes.DataType.from_str(str(w["dtype"])),
        weight_scale_group_size=int(w["group_size"]),
        has_zero_point=bool(w["has_zero_point"]),
        is_fp_zero_point=bool(w["is_fp_zero_point"]),
    )


def _input_schema_for_mode(act_mode: str, dtype: torch.dtype):
    from humming import dtypes
    from humming.schema.humming import HummingInputSchema

    if act_mode == "bf16":
        return HummingInputSchema(
            quant_method="humming",
            a_dtype=dtypes.DataType.from_torch_dtype(dtype),
            input_quant_mode="none",
        )
    if act_mode == "int8":
        return HummingInputSchema(
            quant_method="humming",
            a_dtype=dtypes.DataType.from_str("int8"),
            input_quant_mode="dynamic_token",
        )
    if act_mode == "int4":
        return HummingInputSchema(
            quant_method="humming",
            a_dtype=dtypes.DataType.from_str("int4"),
            input_quant_mode="dynamic_token",
        )
    raise ValueError(f"Unsupported act_mode: {act_mode}")


def _layer_config_summary(layer) -> dict[str, Any]:
    mc = layer.humming_config
    keys = [
        "sm_version", "a_dtype", "b_dtype", "c_dtype", "bs_dtype", "as_dtype",
        "input_quant_mode", "input_scale_group_size", "weight_scale_group_size",
        "weight_scale_type", "weight_scale_2_type", "use_int_weight_scale",
        "use_fused_e8m0_scale", "has_zero_point", "is_fp_zero_point",
        "use_packed_k_layout", "use_ldmatrix_dequant", "use_native_dequant",
        "use_raw_weight", "use_flat_weight", "use_block_scaled_mma",
    ]
    out = {}
    for k in keys:
        if hasattr(mc, k):
            out[k] = str(getattr(mc, k))
    return out


def _build_humming_model(
    hum_dir: Path,
    ct_dir: Path,
    base_model: str,
    act_mode: str,
    dtype: torch.dtype,
    device: str,
):
    """Build model with every quantized MLP Linear replaced by HummingLayer.

    Reads converted tensors directly from `hum_dir` (grouped per shard) and
    configures the activation schema according to `act_mode`.
    """
    from accelerate import init_empty_weights
    from humming.layer import HummingLayer
    from transformers import AutoConfig, AutoModelForCausalLM

    qc = json.loads((hum_dir / "config.json").read_text(encoding="utf-8"))["quantization_config"]
    wmap, shard_count = _read_weight_map(hum_dir)
    quant_prefixes = sorted({k[: -len(".weight")] for k in wmap if k.endswith(".weight")})
    # Only the quantized MLP linears (converted tensors have weight/weight_scale[/zero_point]);
    # non-quantized weights also end with ".weight" -- restrict to prefixes present in CT checkpoint.
    ct_wmap, _ = _read_weight_map(ct_dir)
    ct_quant_prefixes = sorted(
        {k[: -len(".weight_packed")] for k in ct_wmap if k.endswith(".weight_packed")}
    )
    quant_prefixes = [p for p in quant_prefixes if p in set(ct_quant_prefixes)]
    if len(quant_prefixes) != len(ct_quant_prefixes):
        raise RuntimeError(
            f"humming checkpoint has {len(quant_prefixes)} quantized prefixes, "
            f"CT checkpoint has {len(ct_quant_prefixes)}"
        )

    cfg = AutoConfig.from_pretrained(base_model, trust_remote_code=True, local_files_only=True)
    with init_empty_weights():
        model = AutoModelForCausalLM.from_config(
            cfg, attn_implementation="sdpa", trust_remote_code=True
        ).eval()
    _load_non_quantized_weights(model, ct_dir, dtype, device)

    # Group quantized prefixes by shard to open each shard once.
    prefixes_by_shard: dict[str, list[str]] = defaultdict(list)
    for prefix in quant_prefixes:
        prefixes_by_shard[wmap[f"{prefix}.weight"]].append(prefix)

    first_input_schema = _input_schema_for_mode(act_mode, dtype)
    first_cfg_summary = None
    replaced = 0
    for shard, prefixes in sorted(prefixes_by_shard.items()):
        needed = {}
        for prefix in sorted(prefixes):
            for suf in ("weight", "weight_scale", "zero_point"):
                k = f"{prefix}.{suf}"
                if k in wmap:
                    needed[k] = wmap[k]
        loaded: dict[str, torch.Tensor] = {}
        with safe_open(str(hum_dir / shard), framework="pt", device="cpu") as fh:
            for k in needed:
                loaded[k] = fh.get_tensor(k)
        for prefix in sorted(prefixes):
            orig = _get_module_by_name(model, prefix)
            if not isinstance(orig, nn.Linear):
                raise TypeError(f"{prefix} is {type(orig)}, expected nn.Linear")
            in_features, out_features = orig.in_features, orig.out_features
            bias = None
            if orig.bias is not None and orig.bias.device.type != "meta":
                bias = orig.bias.detach().to(dtype=dtype, device=device)
            weight_schema = _weight_schema_for_prefix(qc, prefix)
            layer = HummingLayer(
                shape_n=out_features,
                shape_k=in_features,
                weight_config=weight_schema,
                input_config=_input_schema_for_mode(act_mode, dtype),
                torch_dtype=dtype,
            ).to(device)
            tensors = {
                suf: loaded[f"{prefix}.{suf}"].to(device)
                for suf in ("weight", "weight_scale", "zero_point")
                if f"{prefix}.{suf}" in loaded
            }
            layer.load_from_tensors(tensors)
            layer.transform()
            if first_cfg_summary is None:
                first_cfg_summary = _layer_config_summary(layer)
            adapter = HummingLinearAdapter(layer, in_features, out_features, bias=bias).to(device)
            _test_module_by_name(model, prefix, adapter)
            replaced += 1
            del tensors, layer, adapter, orig
        del loaded
        gc.collect()
        torch.cuda.empty_cache()

    if replaced != len(ct_quant_prefixes):
        raise RuntimeError(f"replaced {replaced}/{len(ct_quant_prefixes)} quantized linears")
    meta_params = [n for n, p in model.named_parameters() if p.device.type == "meta"]
    if meta_params:
        raise RuntimeError(f"{len(meta_params)} parameters left on meta: {meta_params[:8]}")
    model.eval()
    info = {
        "humming_dir": str(hum_dir),
        "act_mode": act_mode,
        "quantized_linear_count": replaced,
        "shard_count": shard_count,
        "weight_config_group_0": qc["config_groups"]["group_0"],
        "dynamic_entry_count": len(qc.get("dynamic", {})),
        "layer_config_sample": first_cfg_summary,
        "activation_schema": {
            "act_mode": act_mode,
            "a_dtype": str(getattr(first_input_schema, "a_dtype", None)),
            "input_quant_mode": str(getattr(first_input_schema, "input_quant_mode", None)),
            "input_scale_group_size": getattr(first_input_schema, "input_scale_group_size", None),
        },
    }
    return model, info


# --------------------------------------------------------------------------
# inference / PPL
# --------------------------------------------------------------------------
def _forward_logits(model, ids: torch.Tensor, device: str) -> torch.Tensor:
    with torch.no_grad():
        out = model(input_ids=ids.unsqueeze(0).to(device), use_cache=False)
    return out.logits[0].float()


def _eval_ppl_sliding(model, ids: list[int], n_tokens: int, stride: int, device: str) -> dict[str, Any]:
    ids = ids[:n_tokens]
    nll_sum = 0.0
    tok_total = 0
    windows = 0
    nonfinite = 0
    for i in range(0, max(len(ids) - 1, 0), stride):
        chunk = ids[i : i + stride + 1]
        if len(chunk) < 2:
            break
        inp = torch.tensor(chunk[:-1], dtype=torch.long, device=device).unsqueeze(0)
        tgt = torch.tensor(chunk[1:], dtype=torch.long, device=device)
        with torch.no_grad():
            logits = model(input_ids=inp, use_cache=False).logits.float()
        nonfinite += int((~torch.isfinite(logits)).sum().item())
        loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)), tgt.reshape(-1), reduction="sum")
        nll_sum += float(loss.item())
        tok_total += int(tgt.numel())
        windows += 1
    mean_nll = nll_sum / max(tok_total, 1)
    return {
        "mean_nll": mean_nll,
        "ppl": math.exp(mean_nll) if (math.isfinite(mean_nll) and mean_nll < 50) else None,
        "ppl_overflow_guard": bool((not math.isfinite(mean_nll)) or mean_nll >= 50),
        "tokens": tok_total,
        "windows": windows,
        "nonfinite_logits": nonfinite,
    }


def _eval_ppl_chunks(model, chunks: list[list[int]], device: str) -> dict[str, Any]:
    nll_sum = 0.0
    tok_total = 0
    nonfinite = 0
    for chunk in chunks:
        if len(chunk) < 2:
            continue
        inp = torch.tensor(chunk[:-1], dtype=torch.long, device=device).unsqueeze(0)
        tgt = torch.tensor(chunk[1:], dtype=torch.long, device=device)
        with torch.no_grad():
            logits = model(input_ids=inp, use_cache=False).logits.float()
        nonfinite += int((~torch.isfinite(logits)).sum().item())
        loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)), tgt.reshape(-1), reduction="sum")
        nll_sum += float(loss.item())
        tok_total += int(tgt.numel())
    mean_nll = nll_sum / max(tok_total, 1)
    return {
        "mean_nll": mean_nll,
        "ppl": math.exp(mean_nll) if (math.isfinite(mean_nll) and mean_nll < 50) else None,
        "ppl_overflow_guard": bool((not math.isfinite(mean_nll)) or mean_nll >= 50),
        "tokens": tok_total,
        "chunks": len(chunks),
        "nonfinite_logits": nonfinite,
    }


def _evaluate_model(
    model,
    prompts: list[dict[str, Any]],
    args,
    device: str,
    wt_ids,
    c4_chunks,
):
    """Return logits list (CPU float32), finite stats, ppl dict, eval seconds."""
    t0 = time.time()
    logits: list[torch.Tensor] = []
    nonfinite = 0
    numel = 0
    for p in prompts:
        lg = _forward_logits(model, p["ids"], device)
        st = _finite_stats(lg)
        nonfinite += st["nan_or_inf_count"]
        numel += st["numel"]
        logits.append(lg.cpu())
    ppl = {}
    if not args.skip_ppl:
        ppl["wikitext2"] = _eval_ppl_sliding(model, wt_ids, args.ppl_tokens, args.ppl_stride, device)
    if not args.skip_c4_ppl:
        ppl["c4_validation_8x512"] = _eval_ppl_chunks(model, c4_chunks, device)
    eval_s = time.time() - t0
    return logits, {"finite": nonfinite == 0, "nan_or_inf_count": nonfinite, "numel": numel}, ppl, eval_s


def _compare_logits(
    q_name: str,
    r_name: str,
    q_logits: list[torch.Tensor],
    r_logits: list[torch.Tensor],
    prompts: list[dict[str, Any]],
    device: str,
) -> dict[str, Any]:
    sq_sum = 0.0
    abs_sum = 0.0
    elem_count = 0
    max_abs = 0.0
    top1_same = 0
    top1_total = 0
    cos_all: list[float] = []
    per_prompt = []
    for idx, p in enumerate(prompts):
        q = q_logits[idx].to(device)
        r = r_logits[idx].to(device)
        diff = q - r
        sq = float(diff.double().pow(2).sum().item())
        ab = float(diff.abs().double().sum().item())
        n = int(diff.numel())
        ma = float(diff.abs().max().item())
        sq_sum += sq
        abs_sum += ab
        elem_count += n
        max_abs = max(max_abs, ma)
        cos = F.cosine_similarity(q, r, dim=-1, eps=1e-12).cpu()
        cos_all.extend(cos.tolist())
        q_top1 = q.argmax(dim=-1)
        r_top1 = r.argmax(dim=-1)
        same = int((q_top1 == r_top1).sum().item())
        pos = int(q_top1.numel())
        top1_same += same
        top1_total += pos
        per_prompt.append(
            {
                "id": p["id"],
                "tokens": pos,
                "mse": sq / max(n, 1),
                "cosine_mean": float(cos.mean().item()),
                "cosine_min": float(cos.min().item()),
                "max_abs": ma,
                "top1_agreement": same / max(pos, 1),
            }
        )
    cos_sorted = sorted(cos_all)
    n_cos = len(cos_sorted)
    cos_stats = {
        "mean": sum(cos_sorted) / n_cos if n_cos else None,
        "min": cos_sorted[0] if n_cos else None,
        "median": statistics.median(cos_sorted) if n_cos else None,
        "max": cos_sorted[-1] if n_cos else None,
        "positions": n_cos,
    }
    mse = sq_sum / max(elem_count, 1)
    return {
        "query": q_name,
        "reference": r_name,
        "prompt_count": len(prompts),
        "total_positions": int(top1_total),
        "vocab_size": int(r_logits[0].shape[-1]) if r_logits else None,
        "logits_mse": mse,
        "logits_rmse": math.sqrt(mse),
        "logits_mean_abs": abs_sum / max(elem_count, 1),
        "logits_max_abs": max_abs,
        "logits_cosine_per_position": cos_stats,
        "top1_agreement": top1_same / max(top1_total, 1),
        "top1_same_positions": top1_same,
        "per_prompt": per_prompt,
    }


def _ppl_table(baseline_ppl: dict, other_ppls: dict[str, dict]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for ds in sorted(set(baseline_ppl) | {d for p in other_ppls.values() for d in p}):
        row = {"baseline": baseline_ppl.get(ds)}
        bp = (baseline_ppl.get(ds) or {}).get("ppl")
        for name, ppl in other_ppls.items():
            item = ppl.get(ds)
            row[name] = item
            op = (item or {}).get("ppl")
            row[f"{name}_abs_delta_vs_baseline"] = (
                abs(op - bp) if bp is not None and op is not None else None
            )
            row[f"{name}_rel_delta_vs_baseline"] = (
                abs(op - bp) / bp if bp is not None and op is not None and bp != 0 else None
            )
        out[ds] = row
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="T8 Humming end-to-end eval (W4A16/W4A8/W4A4)")
    parser.add_argument("--ct-dir", required=True, help="GSQ compressed-tensors checkpoint dir")
    parser.add_argument("--base-model", default="/root/quant/models/Qwen3-0.6B")
    parser.add_argument(
        "--humming-dir-bf16",
        default="/root/quant/checkpoints/qwen3_06b_gsq4_humming",
        help="Converted Humming checkpoint (FP zero-point) used for bf16 activation",
    )
    parser.add_argument(
        "--humming-dir-sym",
        default="/root/quant/checkpoints/qwen3_06b_gsq4_humming_sym",
        help="Converted Humming checkpoint (--symmetric) used for int8/int4 activation",
    )
    parser.add_argument(
        "--act-modes",
        nargs="+",
        default=["bf16"],
        choices=["bf16", "int8", "int4"],
        help="Activation modes to evaluate with Humming kernels",
    )
    parser.add_argument(
        "--prompts",
        default=str(Path(__file__).resolve().parent / "eval_prompts_v1.json"),
    )
    parser.add_argument("--out", required=True)
    parser.add_argument("--dtype", default="bfloat16", choices=["bfloat16", "float16"])
    parser.add_argument("--device", default="cuda")
    parser.add_argument(
        "--ppl-ids",
        default="/root/quant/data/processed/wikitext2_test_ids_8192.json",
    )
    parser.add_argument("--ppl-tokens", type=int, default=8192)
    parser.add_argument("--ppl-stride", type=int, default=512)
    parser.add_argument(
        "--c4-val",
        default="/root/quant/data/processed/c4_val_8x512.json",
    )
    parser.add_argument("--skip-ppl", action="store_true")
    parser.add_argument("--skip-c4-ppl", action="store_true")
    parser.add_argument("--skip-dequant", action="store_true")
    args = parser.parse_args()

    t_script = time.time()
    ct_dir = Path(args.ct_dir).resolve()
    dtype = _dtype_from_name(args.dtype)
    device = args.device
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested but not available")

    import transformers
    from transformers import AutoTokenizer

    try:
        import compressed_tensors

        ct_version = getattr(compressed_tensors, "__version__", "unknown")
    except Exception:
        ct_version = "unknown"

    import importlib.metadata as importlib_metadata
    import humming

    try:
        humming_version = importlib_metadata.version("humming-kernels")
    except Exception:
        humming_version = "unknown"

    tokenizer = AutoTokenizer.from_pretrained(args.base_model, trust_remote_code=True, local_files_only=True)
    prompts = _tokenize_prompts(tokenizer, _load_prompts(Path(args.prompts)))

    wt_ids = []
    c4_chunks = []
    if not args.skip_ppl:
        wt_obj = json.loads(Path(args.ppl_ids).read_text(encoding="utf-8"))
        wt_ids = wt_obj["input_ids"] if isinstance(wt_obj, dict) else wt_obj
    if not args.skip_c4_ppl:
        c4_obj = json.loads(Path(args.c4_val).read_text(encoding="utf-8"))
        c4_chunks = c4_obj["samples"] if isinstance(c4_obj, dict) else c4_obj

    print(
        f"[eval] ct_dir={ct_dir} base={args.base_model} dtype={args.dtype} device={device} "
        f"act_modes={args.act_modes}",
        flush=True,
    )
    print(
        f"[eval] prompts={len(prompts)} total_positions={sum(len(p['ids']) for p in prompts)} "
        f"humming={humming_version}",
        flush=True,
    )

    # ---------------- baseline ----------------
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    t0 = time.time()
    baseline = _load_baseline_model(args.base_model, dtype, device)
    baseline_load_s = time.time() - t0
    base_logits, base_finite, baseline_ppl, baseline_eval_s = _evaluate_model(
        baseline, prompts, args, device, wt_ids, c4_chunks
    )
    baseline_mem = _mem_mib()
    print(
        f"[eval] baseline load={baseline_load_s:.2f}s eval={baseline_eval_s:.2f}s "
        f"mem={baseline_mem} ppl={ {k: v['ppl'] for k, v in baseline_ppl.items()} }",
        flush=True,
    )
    del baseline
    gc.collect()
    torch.cuda.empty_cache()

    # ---------------- CT dequant path ----------------
    dequant_info = None
    dequant_logits = None
    dequant_finite = None
    dequant_ppl = {}
    dequant_load_s = None
    dequant_eval_s = None
    dequant_mem = None
    if not args.skip_dequant:
        torch.cuda.reset_peak_memory_stats()
        t0 = time.time()
        dequant_model, dequant_info = _build_ct_dequant_model(ct_dir, args.base_model, dtype, device)
        dequant_load_s = time.time() - t0
        dequant_logits, dequant_finite, dequant_ppl, dequant_eval_s = _evaluate_model(
            dequant_model, prompts, args, device, wt_ids, c4_chunks
        )
        dequant_mem = _mem_mib()
        print(
            f"[eval] dequant load={dequant_load_s:.2f}s eval={dequant_eval_s:.2f}s "
            f"mem={dequant_mem} ppl={ {k: v['ppl'] for k, v in dequant_ppl.items()} }",
            flush=True,
        )
        del dequant_model
        gc.collect()
        torch.cuda.empty_cache()

    # ---------------- Humming paths (per activation mode) ----------------
    humming_results: dict[str, Any] = {}
    humming_logits: dict[str, list[torch.Tensor]] = {}
    humming_finite: dict[str, dict] = {}
    humming_ppl: dict[str, dict] = {}
    for act_mode in args.act_modes:
        hum_dir = Path(
            args.humming_dir_bf16 if act_mode == "bf16" else args.humming_dir_sym
        ).resolve()
        entry: dict[str, Any] = {
            "act_mode": act_mode,
            "humming_dir": str(hum_dir),
            "status": "pending",
        }
        torch.cuda.reset_peak_memory_stats()
        t0 = time.time()
        try:
            hum_model, hum_info = _build_humming_model(
                hum_dir, ct_dir, args.base_model, act_mode, dtype, device
            )
            load_s = time.time() - t0
            logits, finite, ppl, eval_s = _evaluate_model(
                hum_model, prompts, args, device, wt_ids, c4_chunks
            )
            mem = _mem_mib()
            entry.update(
                {
                    "status": "completed",
                    "info": hum_info,
                    "load_time_s": round(load_s, 3),
                    "eval_time_s": round(eval_s, 3),
                    "memory": mem,
                    "logits_finite": finite,
                    "ppl": ppl,
                }
            )
            humming_results[act_mode] = entry
            humming_logits[act_mode] = logits
            humming_finite[act_mode] = finite
            humming_ppl[act_mode] = ppl
            print(
                f"[eval] humming act={act_mode} dir={hum_dir} load={load_s:.2f}s eval={eval_s:.2f}s "
                f"mem={mem} ppl={ {k: v['ppl'] for k, v in ppl.items()} }",
                flush=True,
            )
            del hum_model
        except Exception as exc:  # keep evidence instead of aborting whole run
            import traceback

            tb = traceback.format_exc()
            entry.update(
                {
                    "status": "failed",
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                    "traceback_tail": tb[-4000:],
                    "load_time_s": round(time.time() - t0, 3),
                }
            )
            humming_results[act_mode] = entry
            print(f"[eval] humming act={act_mode} FAILED: {type(exc).__name__}: {exc}", flush=True)
        gc.collect()
        torch.cuda.empty_cache()

    # ---------------- comparisons ----------------
    comparisons: dict[str, Any] = {}
    if dequant_logits is not None:
        comparisons["dequant_vs_baseline"] = _compare_logits(
            "dequant", "baseline", dequant_logits, base_logits, prompts, device
        )
    for act_mode, logits in humming_logits.items():
        label = f"humming_{act_mode}"
        comparisons[f"{label}_vs_baseline"] = _compare_logits(
            label, "baseline", logits, base_logits, prompts, device
        )
        if dequant_logits is not None:
            comparisons[f"{label}_vs_dequant"] = _compare_logits(
                label, "dequant", logits, dequant_logits, prompts, device
            )

    other_ppls = {}
    if not args.skip_dequant:
        other_ppls["dequant"] = dequant_ppl
    for act_mode, ppl in humming_ppl.items():
        other_ppls[f"humming_{act_mode}"] = ppl
    ppl_comparison = _ppl_table(baseline_ppl, other_ppls)

    result = {
        "schema_version": 1,
        "task": "T8 Humming kernel end-to-end evaluation (W4A16/W4A8/W4A4) vs BF16 baseline & CT dequant",
        "generated_at_utc": _utc_now(),
        "args": vars(args),
        "environment": {
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "compressed_tensors": ct_version,
            "humming_kernels": humming_version,
            "humming_file": humming.__file__,
            "cuda_device_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
            "cuda_capability": list(torch.cuda.get_device_capability(0)) if torch.cuda.is_available() else None,
            "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
        },
        "baseline": {
            "model_path": args.base_model,
            "compute_dtype": _dtype_name(dtype),
            "load_time_s": round(baseline_load_s, 3),
            "eval_time_s": round(baseline_eval_s, 3),
            "memory": baseline_mem,
            "logits_finite": base_finite,
            "ppl": baseline_ppl,
        },
        "dequant_path": {
            "ct_dir": str(ct_dir),
            "compute_dtype": _dtype_name(dtype),
            "checkpoint_info": dequant_info,
            "load_time_s": round(dequant_load_s, 3) if dequant_load_s is not None else None,
            "eval_time_s": round(dequant_eval_s, 3) if dequant_eval_s is not None else None,
            "memory": dequant_mem,
            "logits_finite": dequant_finite,
            "ppl": dequant_ppl,
        },
        "humming_paths": humming_results,
        "comparisons": comparisons,
        "ppl_comparison": ppl_comparison,
        "prompt_set": {
            "prompts_file": str(Path(args.prompts).resolve()),
            "prompt_count": len(prompts),
            "total_positions": int(sum(len(p["ids"]) for p in prompts)),
            "vocab_size": int(base_logits[0].shape[-1]) if base_logits else None,
        },
        "finite_all": bool(
            base_finite["finite"]
            and (dequant_finite is None or dequant_finite["finite"])
            and all(f["finite"] for f in humming_finite.values())
        ),
        "total_script_time_s": round(time.time() - t_script, 3),
        "notes": [
            "logits MSE/cosine 基于固定 8 条 prompt（130 positions，vocab 151,936）；PPL 基于 T6 wikitext-2(8192 tokens, stride 512) 与 c4 validation(8x512) 切片；不代表基准复现。",
            "W4A16 = 4-bit GSQ 权重 + bf16 激活；W4A8 = 4-bit 权重 + int8 激活（dynamic per-token）；W4A4 = 4-bit 权重 + int4 激活（dynamic per-token）。int8/int4 激活使用 --symmetric 转换检查点（无 FP zero-point）。",
            "HummingLayer 按 --verify-one 同口径手动构建（humming 0.1.19 的 from_safetensors 对 -:+: dynamic 语义与 GSQ 转换器不一致，未使用）。",
            "显存/耗时仅单次诊断，不作效果结论；反量化路径与 Humming 路径均属有损量化路径，不宣称无损。",
            "GSQ 配置 self_attn=false：仅 MLP(gate/up/down) 被量化，attention/embedding/norm/lm_head 保持 BF16。",
        ],
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[eval] wrote {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
