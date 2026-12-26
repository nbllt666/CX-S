#!/usr/bin/env python3
"""T8 representative-linear layer probe for Humming activation formats.

For a set of MLP Linear layers (spanning early/mid/late layers, both MLP shapes
gate/up [3072x1024] and down [1024x3072]) this script runs:
  - W4A16  : converted checkpoint (FP zero-point) + bf16 activation
  - W4A8   : symmetric checkpoint + int8 activation (dynamic per-token)
  - W4A4   : symmetric checkpoint + int4 activation (dynamic per-token)
and additionally records the expected JIT failure of int8 activation on the
FP-zero-point checkpoint (loader_bzp.cuh static_assert(ElementA::kBits == 16)).

Reference:
  W_deq = CT dequantize reference (same formula as GSQ ct_dequantize_reference)
  y_ref = x @ W_deq^T                    (weight-only reference)
  y_aq  = sim_aq(x) @ W_deq^T            (weight + simulated dynamic per-token
                                          symmetric activation quantization)
Metrics per layer: rel_max / max_abs / MSE / cosine vs y_ref and vs y_aq,
plus finite flags and the resolved humming LayerConfig summary.

Also records `is_humming_schema_compatible` results on this sm86 device for the
supported and unsupported (FP8 / FP4) activation combos (blocked evidence).

Usage:
  CUDA_VISIBLE_DEVICES=0 /root/quant/venv/bin/python \
    /mnt/c/CX-S/build/weight_quant/eval_humming_layers.py \
    --out /mnt/c/CX-S/data/reports/weight_quant/humming_layer_metrics.json
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import torch
import torch.nn.functional as F
from safetensors import safe_open


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _unpack_ct_int32(packed: torch.Tensor, storage_bits: int) -> torch.Tensor:
    mask = (1 << storage_bits) - 1
    vals_per_el = 32 // storage_bits
    shifts = (torch.arange(vals_per_el, dtype=torch.int32) * storage_bits).to(packed.device)
    expanded = (packed.unsqueeze(-1).to(torch.int64) >> shifts.to(torch.int64)) & mask
    return expanded.reshape(*packed.shape[:-1], packed.shape[-1] * vals_per_el).to(torch.int32)


def ct_dequantize_reference(
    weight_packed: torch.Tensor,
    weight_scale: torch.Tensor,
    weight_shape: torch.Tensor,
    *,
    storage_bits: int = 4,
    group_size: int = 128,
    target_dtype: torch.dtype = torch.bfloat16,
) -> torch.Tensor:
    """Same reference formula as GSQ src/quantization/humming_pack.py."""
    n, k = int(weight_shape[0]), int(weight_shape[1])
    decoded = _unpack_ct_int32(weight_packed, storage_bits)[:, :k].contiguous()
    ct_offset = 1 << (storage_bits - 1)
    signed = (decoded - ct_offset).to(torch.float32)
    scale = weight_scale.to(torch.float32)
    groups = scale.shape[1]
    assert k == group_size * groups, f"shape mismatch K={k} gs={group_size} groups={groups}"
    scale_exp = scale.repeat_interleave(group_size, dim=1)[:, :k]
    return (signed * scale_exp).to(target_dtype).contiguous()


def _read_index(ckpt_dir: Path) -> dict[str, str]:
    idx = ckpt_dir / "model.safetensors.index.json"
    if idx.exists():
        return json.loads(idx.read_text(encoding="utf-8"))["weight_map"]
    single = ckpt_dir / "model.safetensors"
    with safe_open(str(single), framework="pt", device="cpu") as fh:
        return {k: single.name for k in fh.keys()}


def _load_ct_layer(ct_dir: Path, prefix: str) -> dict[str, torch.Tensor]:
    wmap = _read_index(ct_dir)
    out = {}
    by_shard: dict[str, list[str]] = {}
    for suf in ("weight_packed", "weight_scale", "weight_shape"):
        k = f"{prefix}.{suf}"
        by_shard.setdefault(wmap[k], []).append(k)
    for shard, keys in by_shard.items():
        with safe_open(str(ct_dir / shard), framework="pt", device="cpu") as fh:
            for k in keys:
                out[k.split(".")[-1]] = fh.get_tensor(k)
    return out


def _load_hum_layer(hum_dir: Path, prefix: str) -> dict[str, torch.Tensor]:
    wmap = _read_index(hum_dir)
    out = {}
    for suf in ("weight", "weight_scale", "zero_point"):
        k = f"{prefix}.{suf}"
        if k in wmap:
            with safe_open(str(hum_dir / wmap[k]), framework="pt", device="cpu") as fh:
                out[suf] = fh.get_tensor(k)
    return out


def _weight_schema_from_config(hum_dir: Path, prefix: str):
    import re

    from humming import dtypes
    from humming.schema.humming import HummingWeightSchema

    qc = json.loads((hum_dir / "config.json").read_text(encoding="utf-8"))["quantization_config"]
    w = dict(qc["config_groups"]["group_0"]["weights"])
    for key, cfg in (qc.get("dynamic") or {}).items():
        pat = key[2:] if key.startswith(("-:", "+:")) else key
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
    ), w


def _input_schema(act_mode: str, dtype: torch.dtype):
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
    raise ValueError(act_mode)


def _layer_config_summary(layer) -> dict[str, Any]:
    mc = layer.humming_config
    keys = [
        "sm_version", "a_dtype", "b_dtype", "c_dtype", "bs_dtype", "as_dtype",
        "input_quant_mode", "input_scale_group_size", "weight_scale_group_size",
        "weight_scale_type", "weight_scale_2_type", "use_int_weight_scale",
        "has_zero_point", "is_fp_zero_point", "use_ldmatrix_dequant",
        "use_native_dequant", "use_raw_weight", "use_flat_weight",
    ]
    return {k: str(getattr(mc, k)) for k in keys if hasattr(mc, k)}


def _sim_aq(x: torch.Tensor, bits: int) -> torch.Tensor:
    xf = x.float()
    qmax = (1 << (bits - 1)) - 1
    scale = torch.clamp(xf.abs().amax(dim=-1, keepdim=True) / qmax, min=1e-12)
    q = torch.round(xf / scale).clamp(-qmax, qmax)
    return (q * scale).to(x.dtype)


def _metrics(y: torch.Tensor, ref: torch.Tensor) -> dict[str, Any]:
    yf = y.float()
    rf = ref.float()
    diff = yf - rf
    max_abs = float(diff.abs().max().item())
    rel_max = max_abs / max(float(rf.abs().max().item()), 1e-6)
    mse = float(diff.double().pow(2).mean().item())
    cos_rows = F.cosine_similarity(yf, rf, dim=-1, eps=1e-12)
    return {
        "max_abs": max_abs,
        "mean_abs": float(diff.abs().mean().item()),
        "rel_max": rel_max,
        "mse": mse,
        "cosine_mean": float(cos_rows.mean().item()),
        "cosine_min": float(cos_rows.min().item()),
        "finite": bool(torch.isfinite(yf).all().item()),
    }


def _support_matrix_check(default_w_cfg: dict, sym_w_cfg: dict) -> dict[str, Any]:
    from humming import dtypes
    from humming.schema.humming import (
        HummingInputSchema,
        HummingWeightSchema,
        is_humming_schema_compatible,
    )

    def make_ws(cfg):
        return HummingWeightSchema(
            quant_method="humming",
            b_dtype=dtypes.DataType.from_str(str(cfg["dtype"])),
            weight_scale_group_size=int(cfg["group_size"]),
            has_zero_point=bool(cfg["has_zero_point"]),
            is_fp_zero_point=bool(cfg["is_fp_zero_point"]),
        )

    cases = [
        ("W4A16_bf16_fp_zeropoint", "bfloat16", "none", default_w_cfg),
        ("W4A16_bf16_symmetric", "bfloat16", "none", sym_w_cfg),
        ("W4A8_int8_symmetric", "int8", "dynamic_token", sym_w_cfg),
        ("W4A4_int4_symmetric", "int4", "dynamic_token", sym_w_cfg),
        ("W4A8_int8_fp_zeropoint", "int8", "dynamic_token", default_w_cfg),
        ("W4A8_fp8e4m3_symmetric", "float8e4m3", "dynamic_token", sym_w_cfg),
        ("W4A8_fp8e5m2_symmetric", "float8e5m2", "dynamic_token", sym_w_cfg),
        ("W4A4_fp4e2m1_symmetric", "float4e2m1", "dynamic_token", sym_w_cfg),
        ("W4A4_fp4e0m3_symmetric", "float4e0m3", "dynamic_token", sym_w_cfg),
    ]
    out = {}
    for name, a_str, mode, wcfg in cases:
        try:
            isc = HummingInputSchema(
                quant_method="humming",
                a_dtype=dtypes.DataType.from_str(a_str),
                input_quant_mode=mode,
            )
            ok = bool(is_humming_schema_compatible(isc, make_ws(wcfg), torch.bfloat16))
            out[name] = {
                "a_dtype": a_str,
                "input_quant_mode": mode,
                "weight_cfg": wcfg,
                "compatible_on_sm86": ok,
            }
        except Exception as exc:
            out[name] = {"a_dtype": a_str, "error": f"{type(exc).__name__}: {exc}"}
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="T8 Humming per-layer probe (W4A16/W4A8/W4A4)")
    parser.add_argument("--ct-dir", default="/root/quant/checkpoints/qwen3_06b_gsq4")
    parser.add_argument("--humming-dir-bf16", default="/root/quant/checkpoints/qwen3_06b_gsq4_humming")
    parser.add_argument("--humming-dir-sym", default="/root/quant/checkpoints/qwen3_06b_gsq4_humming_sym")
    parser.add_argument(
        "--layers",
        nargs="+",
        default=[
            "model.layers.0.mlp.gate_proj",
            "model.layers.0.mlp.up_proj",
            "model.layers.0.mlp.down_proj",
            "model.layers.7.mlp.gate_proj",
            "model.layers.14.mlp.up_proj",
            "model.layers.21.mlp.down_proj",
            "model.layers.27.mlp.gate_proj",
            "model.layers.27.mlp.down_proj",
        ],
    )
    parser.add_argument("--out", required=True)
    parser.add_argument("--skip-default-zp-failure", action="store_true")
    args = parser.parse_args()

    t0_all = time.time()
    device = "cuda"
    dtype = torch.bfloat16
    ct_dir = Path(args.ct_dir).resolve()
    hum_bf16 = Path(args.humming_dir_bf16).resolve()
    hum_sym = Path(args.humming_dir_sym).resolve()

    from humming.layer import HummingLayer

    combos = [
        {"name": "W4A16", "hum_dir": hum_bf16, "act_mode": "bf16", "bits": None},
        {"name": "W4A8_int8", "hum_dir": hum_sym, "act_mode": "int8", "bits": 8},
        {"name": "W4A4_int4", "hum_dir": hum_sym, "act_mode": "int4", "bits": 4},
        {"name": "W4A8_int8_fp_zeropoint", "hum_dir": hum_bf16, "act_mode": "int8", "bits": 8},
    ]

    results: list[dict[str, Any]] = []
    for combo in combos:
        for prefix in args.layers:
            # The FP-zero-point + int8 failure is deterministic; test once.
            if combo["name"] == "W4A8_int8_fp_zeropoint" and (
                args.skip_default_zp_failure or prefix != args.layers[0]
            ):
                continue
            entry: dict[str, Any] = {
                "combo": combo["name"],
                "layer": prefix,
                "humming_dir": str(combo["hum_dir"]),
                "act_mode": combo["act_mode"],
                "status": "pending",
            }
            try:
                ct = _load_ct_layer(ct_dir, prefix)
                w_ref = ct_dequantize_reference(
                    ct["weight_packed"], ct["weight_scale"], ct["weight_shape"]
                ).to(device).float()
                n, k = w_ref.shape
                torch.manual_seed(0)
                x = torch.randn(16, k, dtype=dtype, device=device) * 0.05

                w_tensors = _load_hum_layer(combo["hum_dir"], prefix)
                ws, wcfg = _weight_schema_from_config(combo["hum_dir"], prefix)
                isc = _input_schema(combo["act_mode"], dtype)

                ts = time.time()
                layer = HummingLayer(
                    shape_n=n,
                    shape_k=k,
                    weight_config=ws,
                    input_config=isc,
                    torch_dtype=dtype,
                ).to(device)
                layer.load_from_tensors({kk: vv.to(device) for kk, vv in w_tensors.items()})
                layer.transform()
                transform_s = time.time() - ts
                cfg_summary = _layer_config_summary(layer)

                ts = time.time()
                with torch.no_grad():
                    y = layer(x)
                torch.cuda.synchronize()
                forward_s = time.time() - ts

                y_ref = x.float() @ w_ref.t()
                m_ref = _metrics(y, y_ref)
                entry.update(
                    {
                        "status": "ok",
                        "shape": [int(n), int(k)],
                        "transform_s": round(transform_s, 3),
                        "forward_s": round(forward_s, 3),
                        "vs_weight_only_ref": m_ref,
                        "layer_config": cfg_summary,
                        "weight_cfg": wcfg,
                    }
                )
                if combo["bits"] is not None:
                    x_aq = _sim_aq(x, combo["bits"])
                    y_aq = x_aq.float() @ w_ref.t()
                    entry["vs_sim_aq_ref"] = _metrics(y, y_aq)
                    entry["activation_quant_only_rel_vs_ref"] = _metrics(y_aq, y_ref)["rel_max"]
                results.append(entry)
                print(
                    f"[layer] {combo['name']:24s} {prefix:34s} "
                    f"rel_max_ref={m_ref['rel_max']:.4e} cos_ref={m_ref['cosine_mean']:.6f} "
                    + (
                        f"rel_max_aq={entry['vs_sim_aq_ref']['rel_max']:.4e} "
                        f"aq_only_rel={entry['activation_quant_only_rel_vs_ref']:.4e}"
                        if combo["bits"] is not None
                        else ""
                    ),
                    flush=True,
                )
            except Exception as exc:
                import traceback

                tb = traceback.format_exc()
                entry.update(
                    {
                        "status": "blocked_error",
                        "error_type": type(exc).__name__,
                        "error": str(exc)[:2000],
                        "traceback_tail": tb[-3000:],
                    }
                )
                results.append(entry)
                print(
                    f"[layer] {combo['name']:24s} {prefix:34s} BLOCKED: "
                    f"{type(exc).__name__}: {str(exc)[:300]}",
                    flush=True,
                )
            torch.cuda.empty_cache()

    # Support matrix evidence on this device (no kernel launch).
    wcfg_default = json.loads((hum_bf16 / "config.json").read_text(encoding="utf-8"))["quantization_config"]["config_groups"]["group_0"]["weights"]
    wcfg_sym = json.loads((hum_sym / "config.json").read_text(encoding="utf-8"))["quantization_config"]["config_groups"]["group_0"]["weights"]
    support = _support_matrix_check(wcfg_default, wcfg_sym)

    out = {
        "schema_version": 1,
        "task": "T8 Humming representative-linear probe (W4A16/W4A8/W4A4) and sm86 support matrix",
        "generated_at_utc": _utc_now(),
        "args": vars(args),
        "environment": {
            "torch": torch.__version__,
            "cuda_device_name": torch.cuda.get_device_name(0),
            "cuda_capability": list(torch.cuda.get_device_capability(0)),
            "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
            "humming_file": __import__("humming").__file__,
        },
        "protocol": {
            "input": "x ~ N(0, 0.05^2), shape [16, K], bf16 (same as GSQ convert_to_humming --verify-one)",
            "weight_ref": "CT dequantize reference (signed code * group scale -> bf16)",
            "activation_quant_sim": "symmetric per-token absmax/qmax (qmax=127 int8, 7 int4), round-to-nearest, dequant to bf16",
            "metrics": "rel_max = max|y-y_ref| / max|y_ref|; cosine per output row; MSE over all elements",
        },
        "private_note": "layer probe uses deterministic random activations (not real hidden states); end-to-end metrics are in humming_e2e_eval.json",
        "support_matrix_sm86": support,
        "results": results,
        "total_script_time_s": round(time.time() - t0_all, 3),
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[layer] wrote {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
