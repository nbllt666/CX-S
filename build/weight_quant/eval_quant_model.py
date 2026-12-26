#!/usr/bin/env python3
"""T7 反量化计算路径评测脚本（compressed-tensors checkpoint -> bf16/fp16 dense 计算）。

用法示例：
  CUDA_VISIBLE_DEVICES=0 /root/quant/venv/bin/python \
    /mnt/c/CX-S/build/weight_quant/eval_quant_model.py \
    --ct-dir /root/quant/checkpoints/qwen3_06b_gsq4 \
    --base-model /root/quant/models/Qwen3-0.6B \
    --prompts /mnt/c/CX-S/build/weight_quant/eval_prompts_v1.json \
    --out /mnt/c/CX-S/data/reports/weight_quant/gsq_small_dequant_eval.json

口径（见 build/weight_quant/README_pipeline.md §6）：
- logits 以 float32 比较；MSE = mean((logits_q - logits_ref)^2)（全部评测位置 × vocab）；
- cosine = 逐 token 位置余弦相似度的 mean/min/median；
- PPL = exp(mean NLL)；wikitext-2 test 取前 --ppl-tokens tokens、滑窗 --ppl-stride；
  c4 validation 取 T6 的 c4_val_8x512.json 8×512 chunks；
- 有限性：logits 中 NaN/Inf 计数必须为 0；
- 显存/耗时仅作诊断，不作效果结论；反量化路径不得宣称“无损”。
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import torch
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


def _read_weight_map(ct_dir: Path) -> tuple[dict[str, str], int]:
    idx = ct_dir / "model.safetensors.index.json"
    if idx.exists():
        obj = json.loads(idx.read_text(encoding="utf-8"))
        return obj["weight_map"], len(set(obj["weight_map"].values()))
    single = ct_dir / "model.safetensors"
    if not single.exists():
        raise FileNotFoundError(f"Neither index nor single safetensors found under {ct_dir}")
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


def _load_baseline_model(base_model: str, dtype: torch.dtype, device: str):
    from transformers import AutoModelForCausalLM

    kwargs = {
        "dtype": dtype,
        "attn_implementation": "sdpa",
        "local_files_only": True,
    }
    try:
        model = AutoModelForCausalLM.from_pretrained(base_model, **kwargs)
    except TypeError:
        kwargs.pop("dtype")
        kwargs["torch_dtype"] = dtype
        model = AutoModelForCausalLM.from_pretrained(base_model, **kwargs)
    return model.to(device).eval()


def _build_ct_dequant_model(ct_dir: Path, base_model: str, dtype: torch.dtype, device: str):
    """按 GSQ tests/eval_humming_model.py 同口径构建 CT checkpoint 的反量化 bf16/fp16 模型。"""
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

    # 1) 非量化张量（embedding / attention / norm / lm_head）直接从 CT checkpoint 读取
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

    # 2) 量化 Linear：compressed-tensors 解包 + 反量化到 dense dtype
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

    # 3) 校验没有残留 meta 参数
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


def _forward_logits(model, ids: torch.Tensor, device: str) -> torch.Tensor:
    with torch.no_grad():
        out = model(input_ids=ids.unsqueeze(0).to(device), use_cache=False)
    return out.logits[0].float()


def _finite_stats(logits: torch.Tensor) -> dict[str, int]:
    nan_nonfinite = (~torch.isfinite(logits)).sum().item()
    return {
        "nan_or_inf_count": int(nan_nonfinite),
        "numel": int(logits.numel()),
        "finite": bool(nan_nonfinite == 0),
    }


def _eval_ppl_sliding(model, ids: list[int], n_tokens: int, stride: int, device: str) -> dict[str, Any]:
    ids = ids[:n_tokens]
    nll_sum = 0.0
    tok_total = 0
    windows = 0
    for i in range(0, max(len(ids) - 1, 0), stride):
        chunk = ids[i : i + stride + 1]
        if len(chunk) < 2:
            break
        inp = torch.tensor(chunk[:-1], dtype=torch.long, device=device).unsqueeze(0)
        tgt = torch.tensor(chunk[1:], dtype=torch.long, device=device)
        with torch.no_grad():
            logits = model(input_ids=inp, use_cache=False).logits.float()
        loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)), tgt.reshape(-1), reduction="sum")
        nll_sum += float(loss.item())
        tok_total += int(tgt.numel())
        windows += 1
    mean_nll = nll_sum / max(tok_total, 1)
    return {
        "mean_nll": mean_nll,
        "ppl": math.exp(mean_nll) if mean_nll < 50 else None,
        "ppl_overflow_guard": bool(mean_nll >= 50),
        "tokens": tok_total,
        "windows": windows,
    }


def _eval_ppl_chunks(model, chunks: list[list[int]], device: str) -> dict[str, Any]:
    nll_sum = 0.0
    tok_total = 0
    for chunk in chunks:
        if len(chunk) < 2:
            continue
        inp = torch.tensor(chunk[:-1], dtype=torch.long, device=device).unsqueeze(0)
        tgt = torch.tensor(chunk[1:], dtype=torch.long, device=device)
        with torch.no_grad():
            logits = model(input_ids=inp, use_cache=False).logits.float()
        loss = F.cross_entropy(logits.reshape(-1, logits.size(-1)), tgt.reshape(-1), reduction="sum")
        nll_sum += float(loss.item())
        tok_total += int(tgt.numel())
    mean_nll = nll_sum / max(tok_total, 1)
    return {
        "mean_nll": mean_nll,
        "ppl": math.exp(mean_nll) if mean_nll < 50 else None,
        "ppl_overflow_guard": bool(mean_nll >= 50),
        "tokens": tok_total,
        "chunks": len(chunks),
    }


def _mem_mib() -> dict[str, float]:
    return {
        "max_memory_allocated_mib": round(torch.cuda.max_memory_allocated() / (1024 ** 2), 2),
        "max_memory_reserved_mib": round(torch.cuda.max_memory_reserved() / (1024 ** 2), 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="T7 CT dequant path evaluation vs BF16 baseline")
    parser.add_argument("--ct-dir", required=True, help="Assembled compressed-tensors checkpoint dir")
    parser.add_argument("--base-model", default="/root/quant/models/Qwen3-0.6B")
    parser.add_argument(
        "--prompts",
        default=str(Path(__file__).resolve().parent / "eval_prompts_v1.json"),
        help="固定 prompt 集 JSON",
    )
    parser.add_argument("--out", required=True, help="输出 JSON 路径")
    parser.add_argument("--dtype", default="bfloat16", choices=["bfloat16", "float16", "float32"])
    parser.add_argument("--device", default="cuda")
    parser.add_argument(
        "--ppl-ids",
        default="/root/quant/data/processed/wikitext2_test_ids_8192.json",
        help="wikitext-2 test token ids JSON（T6 切片）",
    )
    parser.add_argument("--ppl-tokens", type=int, default=8192)
    parser.add_argument("--ppl-stride", type=int, default=512)
    parser.add_argument(
        "--c4-val",
        default="/root/quant/data/processed/c4_val_8x512.json",
        help="T6 c4 validation 8x512 切片 JSON",
    )
    parser.add_argument("--skip-ppl", action="store_true")
    parser.add_argument("--skip-c4-ppl", action="store_true")
    args = parser.parse_args()

    t_script = time.time()
    ct_dir = Path(args.ct_dir).resolve()
    dtype = _dtype_from_name(args.dtype)
    device = args.device
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested but not available")

    import transformers

    try:
        import compressed_tensors

        ct_version = getattr(compressed_tensors, "__version__", "unknown")
    except Exception:
        ct_version = "unknown"

    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(args.base_model, trust_remote_code=True, local_files_only=True)
    prompts = _tokenize_prompts(tokenizer, _load_prompts(Path(args.prompts)))

    print(f"[eval] ct_dir={ct_dir} base={args.base_model} dtype={args.dtype} device={device}", flush=True)
    print(f"[eval] prompts={len(prompts)} total_positions={sum(len(p['ids']) for p in prompts)}", flush=True)

    # ---------------- baseline BF16 ----------------
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    t0 = time.time()
    baseline = _load_baseline_model(args.base_model, dtype, device)
    baseline_load_s = time.time() - t0
    t0 = time.time()
    ref_logits: list[torch.Tensor] = []
    ref_finite_counts = 0
    ref_finite_numel = 0
    for p in prompts:
        lg = _forward_logits(baseline, p["ids"], device)
        st = _finite_stats(lg)
        ref_finite_counts += st["nan_or_inf_count"]
        ref_finite_numel += st["numel"]
        ref_logits.append(lg.cpu())
    baseline_ppl = {}
    if not args.skip_ppl:
        wt_obj = json.loads(Path(args.ppl_ids).read_text(encoding="utf-8"))
        wt_ids = wt_obj["input_ids"] if isinstance(wt_obj, dict) else wt_obj
        baseline_ppl["wikitext2"] = _eval_ppl_sliding(
            baseline, wt_ids, args.ppl_tokens, args.ppl_stride, device
        )
    if not args.skip_c4_ppl:
        c4_obj = json.loads(Path(args.c4_val).read_text(encoding="utf-8"))
        c4_chunks = c4_obj["samples"] if isinstance(c4_obj, dict) else c4_obj
        baseline_ppl["c4_validation_8x512"] = _eval_ppl_chunks(baseline, c4_chunks, device)
    baseline_eval_s = time.time() - t0
    baseline_mem = _mem_mib()
    print(
        f"[eval] baseline load={baseline_load_s:.2f}s eval={baseline_eval_s:.2f}s "
        f"mem={baseline_mem} ppl={ {k: v['ppl'] for k, v in baseline_ppl.items()} }",
        flush=True,
    )
    del baseline
    torch.cuda.empty_cache()

    # ---------------- CT dequant path ----------------
    torch.cuda.reset_peak_memory_stats()
    t0 = time.time()
    qmodel, ct_info = _build_ct_dequant_model(ct_dir, args.base_model, dtype, device)
    quant_load_s = time.time() - t0
    t0 = time.time()
    sq_sum = 0.0
    abs_sum = 0.0
    elem_count = 0
    max_abs = 0.0
    top1_same = 0
    top1_total = 0
    cos_all: list[float] = []
    per_prompt = []
    q_finite_counts = 0
    q_finite_numel = 0
    for idx, p in enumerate(prompts):
        q_logits = _forward_logits(qmodel, p["ids"], device)
        st = _finite_stats(q_logits)
        q_finite_counts += st["nan_or_inf_count"]
        q_finite_numel += st["numel"]
        r_logits = ref_logits[idx].to(device)
        diff = q_logits - r_logits
        sq = float(diff.double().pow(2).sum().item())
        ab = float(diff.abs().double().sum().item())
        n = int(diff.numel())
        ma = float(diff.abs().max().item())
        sq_sum += sq
        abs_sum += ab
        elem_count += n
        max_abs = max(max_abs, ma)
        cos = F.cosine_similarity(q_logits, r_logits, dim=-1, eps=1e-12).cpu()
        cos_all.extend(cos.tolist())
        q_top1 = q_logits.argmax(dim=-1)
        r_top1 = r_logits.argmax(dim=-1)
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
        print(
            f"[eval] prompt {p['id']} tokens={pos} mse={sq / max(n, 1):.6f} "
            f"cos_mean={float(cos.mean().item()):.6f} max_abs={ma:.4f}",
            flush=True,
        )
    quant_ppl = {}
    if not args.skip_ppl:
        wt_obj = json.loads(Path(args.ppl_ids).read_text(encoding="utf-8"))
        wt_ids = wt_obj["input_ids"] if isinstance(wt_obj, dict) else wt_obj
        quant_ppl["wikitext2"] = _eval_ppl_sliding(
            qmodel, wt_ids, args.ppl_tokens, args.ppl_stride, device
        )
    if not args.skip_c4_ppl:
        c4_obj = json.loads(Path(args.c4_val).read_text(encoding="utf-8"))
        c4_chunks = c4_obj["samples"] if isinstance(c4_obj, dict) else c4_obj
        quant_ppl["c4_validation_8x512"] = _eval_ppl_chunks(qmodel, c4_chunks, device)
    quant_eval_s = time.time() - t0
    quant_mem = _mem_mib()
    print(
        f"[eval] dequant load={quant_load_s:.2f}s eval={quant_eval_s:.2f}s "
        f"mem={quant_mem} ppl={ {k: v['ppl'] for k, v in quant_ppl.items()} }",
        flush=True,
    )

    ppl_compare = {}
    for key in sorted(set(baseline_ppl) | set(quant_ppl)):
        b = baseline_ppl.get(key, {})
        q = quant_ppl.get(key, {})
        bp, qp = b.get("ppl"), q.get("ppl")
        ppl_compare[key] = {
            "baseline": b,
            "dequant": q,
            "abs_delta": (abs(qp - bp) if bp is not None and qp is not None else None),
            "rel_delta": (
                abs(qp - bp) / bp if bp is not None and qp is not None and bp != 0 else None
            ),
        }

    cos_sorted = sorted(cos_all)
    n_cos = len(cos_sorted)
    cos_stats = {
        "mean": sum(cos_sorted) / n_cos if n_cos else None,
        "min": cos_sorted[0] if n_cos else None,
        "median": statistics.median(cos_sorted) if n_cos else None,
        "max": cos_sorted[-1] if n_cos else None,
        "positions": n_cos,
    }

    result = {
        "schema_version": 1,
        "task": "T7 GSQ 4-bit small model dequantized compute path evaluation vs BF16 baseline",
        "generated_at_utc": _utc_now(),
        "args": vars(args),
        "environment": {
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "compressed_tensors": ct_version,
            "cuda_device_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
            "cuda_visible_devices": __import__("os").environ.get("CUDA_VISIBLE_DEVICES"),
        },
        "baseline": {
            "model_path": args.base_model,
            "compute_dtype": _dtype_name(dtype),
            "load_time_s": round(baseline_load_s, 3),
            "eval_time_s": round(baseline_eval_s, 3),
            "memory": baseline_mem,
            "logits_finite": {
                "finite": ref_finite_counts == 0,
                "nan_or_inf_count": ref_finite_counts,
                "numel": ref_finite_numel,
            },
            "ppl": baseline_ppl,
        },
        "dequant_path": {
            "ct_dir": str(ct_dir),
            "compute_dtype": _dtype_name(dtype),
            "checkpoint_info": ct_info,
            "load_time_s": round(quant_load_s, 3),
            "eval_time_s": round(quant_eval_s, 3),
            "memory": quant_mem,
            "logits_finite": {
                "finite": q_finite_counts == 0,
                "nan_or_inf_count": q_finite_counts,
                "numel": q_finite_numel,
            },
            "ppl": quant_ppl,
        },
        "comparison": {
            "prompts_file": str(Path(args.prompts).resolve()),
            "prompt_count": len(prompts),
            "total_positions": int(top1_total),
            "vocab_size": int(ref_logits[0].shape[-1]) if ref_logits else None,
            "logits_mse": sq_sum / max(elem_count, 1),
            "logits_rmse": math.sqrt(sq_sum / max(elem_count, 1)),
            "logits_mean_abs": abs_sum / max(elem_count, 1),
            "logits_max_abs": max_abs,
            "logits_cosine_per_position": cos_stats,
            "top1_agreement": top1_same / max(top1_total, 1),
            "top1_same_positions": top1_same,
            "ppl": ppl_compare,
            "per_prompt": per_prompt,
            "finite_all": bool(
                ref_finite_counts == 0 and q_finite_counts == 0
                and all(
                    v.get("ppl") is not None for v in list(baseline_ppl.values()) + list(quant_ppl.values())
                )
            ),
        },
        "total_script_time_s": round(time.time() - t_script, 3),
        "notes": [
            "反量化路径为 4-bit 权重解包为 dense dtype 后做常规 matmul，属有损量化路径，不是无损。",
            "logits MSE/cosine 基于固定 8 条 prompt；PPL 基于 T6 wikitext-2(8192 tokens, stride 512) 与 c4 validation(8x512) 切片；不代表基准复现。",
            "显存/耗时为单卡单次运行诊断值，不作效果结论。",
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
