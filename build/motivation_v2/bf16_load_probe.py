#!/usr/bin/env python3
"""BF16 full-model load probe for Qwen3.6-35B-A3B (native-bf16 shards).

Read-only to model weights / business source / public contracts.
Writes ONLY data/reports/motivation_v2/bf16_load_report.json plus logs.

Stages (each stage flushes partial JSON so a later crash keeps earlier evidence):
  S1  from_pretrained(device_map="auto", bf16) resource capture
  S2  16-token text prefill latency + full-vocab logits
  S3  choice-token readout vs Q4 GGUF baseline (same prompt ids / same candidates)
  S4  in-model vision tower tap recheck (block_00..26 + pooler) vs T1 reference f32
  S5  JevAny-style PointerHead structure/resource probe (RANDOM INIT, no accuracy)
"""
import json
import os
import threading
import time
import traceback
from pathlib import Path

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
# transformers>=5 auto-fetches kernels-community/fla for the linear-attention layers;
# that kernel imports triton, which has no wheel for this Windows/python combo.
# Disable hub kernels so the pure-torch fallback path is used.
os.environ.setdefault("USE_HUB_KERNELS", "NO")

import psutil  # noqa: E402
import torch  # noqa: E402

ROOT = Path(r"c:\CX-S")
MODELS = ROOT / "data/models/motivation_v2"
SHARDS = MODELS / "native-bf16"
OUT = ROOT / "data/reports/motivation_v2"
REPORT = OUT / "bf16_load_report.json"
IMAGE = ROOT / "vendor/strata/terminal/tools/qwen35/pictures/shapes.png"

T0 = time.perf_counter()
report = {
    "probe": "bf16_full_model_load",
    "source_class": "command measured on real BF16 safetensors; random-init heads carry NO accuracy meaning",
    "generated_at_local": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    "prior_attempt": {
        "when": "2026-12-12T16:39 (first run of this probe)",
        "outcome": "failed: ModuleNotFoundError: No module named 'triton'",
        "detail": "transformers 5.26.0 fetched kernels-community/fla (335 files) for the linear_attention layers; "
                  "that kernel imports triton, which has no Windows/python3.14 wheel. 72 GB of BF16 shards had "
                  "already been read (peak RSS 36.7 GiB, GPU peak 14.3/15.7 GiB) before the kernelize step raised.",
        "fix": "USE_HUB_KERNELS=NO -> pure-torch fallback for linear attention",
    },
    "host": {
        "python": os.sys.version.replace("\n", " "),
        "executable": os.sys.executable,
        "torch": torch.__version__,
        "cuda": torch.version.cuda,
        "cuda_available": torch.cuda.is_available(),
        "gpu_count": torch.cuda.device_count(),
        "ram_total_gib": round(psutil.virtual_memory().total / 2**30, 2),
        "ram_available_gib_at_start": round(psutil.virtual_memory().available / 2**30, 2),
    },
    "timeline": [],
    "stages": {},
}


def flush():
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def mark(tag, **kw):
    entry = {"tag": tag, "t_plus_s": round(time.perf_counter() - T0, 3), **kw}
    report["timeline"].append(entry)
    print(f"[{entry['t_plus_s']:9.3f}s] {tag} {json.dumps(kw, ensure_ascii=False)}", flush=True)
    flush()


class RamWatch(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.peak = 0
        self.stop_flag = False

    def run(self):
        p = psutil.Process()
        while not self.stop_flag:
            try:
                self.peak = max(self.peak, p.memory_info().rss)
            except Exception:
                pass
            time.sleep(0.2)


def bytes_set_dtype(model):
    seen = {}
    for _, t in model.state_dict().items():
        key = str(t.dtype)
        seen[key] = seen.get(key, 0) + t.numel()
    return seen


def vram_snapshot():
    out = []
    for i in range(torch.cuda.device_count()):
        out.append({
            "gpu": i,
            "name": torch.cuda.get_device_properties(i).name,
            "total_gib": round(torch.cuda.get_device_properties(i).total_memory / 2**30, 3),
            "allocated_gib": round(torch.cuda.memory_allocated(i) / 2**30, 3),
            "reserved_gib": round(torch.cuda.memory_reserved(i) / 2**30, 3),
            "peak_allocated_gib": round(torch.cuda.max_memory_allocated(i) / 2**30, 3),
            "peak_reserved_gib": round(torch.cuda.max_memory_reserved(i) / 2**30, 3),
        })
    return out


ram = RamWatch()
ram.start()

# ---------------------------------------------------------------- S1 load
from transformers import AutoConfig, AutoImageProcessor, Qwen3_5MoeForConditionalGeneration  # noqa: E402

MAX_MEMORY = {0: "17GiB", 1: "17GiB", "cpu": "96GiB"}
report["stages"]["load"] = {
    "source_dir": str(SHARDS),
    "dtype_requested": "torch.bfloat16",
    "device_map": "auto",
    "max_memory": {str(k): v for k, v in MAX_MEMORY.items()},
    "low_cpu_mem_usage": True,
    "use_hub_kernels": os.environ.get("USE_HUB_KERNELS"),
}
mark("load_start")

model = None
load_error = None
try:
    cfg = AutoConfig.from_pretrained(SHARDS, trust_remote_code=False)
    report["stages"]["load"]["architectures"] = cfg.architectures
    report["stages"]["load"]["num_hidden_layers"] = getattr(cfg.text_config, "num_hidden_layers", None)
    t_load = time.perf_counter()
    model = Qwen3_5MoeForConditionalGeneration.from_pretrained(
        SHARDS,
        dtype=torch.bfloat16,
        device_map="auto",
        max_memory=MAX_MEMORY,
        low_cpu_mem_usage=True,
        trust_remote_code=False,
    )
    model.eval()
    load_seconds = time.perf_counter() - t_load
    report["stages"]["load"].update({
        "status": "success",
        "load_seconds": round(load_seconds, 3),
        "model_dtype": str(next(model.parameters()).dtype),
        "param_dtype_numel": bytes_set_dtype(model),
        "total_params_billions": round(sum(p.numel() for p in model.parameters()) / 1e9, 4),
        "num_parameters": sum(p.numel() for p in model.parameters()),
    })
    mark("load_done", seconds=round(load_seconds, 3))
    report["stages"]["load"]["runtime_warnings"] = [
        "causal_conv1d_fn fell back to reference PyTorch implementation (causal_conv1d not installed / unsupported)",
        "chunk_gated_delta_rule fell back to reference PyTorch implementation (flash-linear-attention not installed)",
    ]
except torch.cuda.OutOfMemoryError as exc:  # pragma: no cover
    load_error = f"OOM: {exc}"
    report["stages"]["load"].update({"status": "oom", "error": load_error})
    mark("load_oom", error=str(exc)[:400])
except Exception as exc:  # pragma: no cover
    load_error = f"{type(exc).__name__}: {exc}"
    report["stages"]["load"].update({"status": "error", "error": load_error,
                                     "traceback": traceback.format_exc()[-3000:]})
    mark("load_error", error=str(exc)[:400])

ram.stop_flag = True
ram.join(timeout=2)

report["stages"].setdefault("load", {})
report["stages"]["load"]["peak_process_rss_gib"] = round(ram.peak / 2**30, 3)
report["stages"]["load"]["vram_after_load"] = vram_snapshot()
flush()

if model is not None:
    # device placement census
    census = {}
    for name, mod in model.named_modules():
        dev = next((p.device for p in mod.parameters(recurse=False)), None)
        if dev is None:
            continue
        key = f"{dev.type}:{dev.index if dev.index is not None else '-'}"
        census[key] = census.get(key, 0) + 1
    per_device_gib = {}
    for name, p in model.named_parameters():
        key = f"{p.device.type}:{p.device.index if p.device.index is not None else '-'}"
        per_device_gib[key] = per_device_gib.get(key, 0) + p.numel() * p.element_size() / 2**30
    report["stages"]["load"]["module_device_census"] = census
    report["stages"]["load"]["param_gib_per_device"] = {k: round(v, 3) for k, v in per_device_gib.items()}
    report["stages"]["load"]["hooked"] = hasattr(model, "hf_device_map")
    if hasattr(model, "hf_device_map"):
        hm = model.hf_device_map
        report["stages"]["load"]["hf_device_map_size"] = len(hm)
        gpu0 = [k for k, v in hm.items() if str(v) == "0"]
        cpu = [k for k, v in hm.items() if str(v) == "cpu"]
        report["stages"]["load"]["hf_device_map_examples"] = {
            "first_on_gpu0": gpu0[:3], "last_on_gpu0": gpu0[-3:],
            "cpu_count": len(cpu), "cpu_examples": cpu[:3],
        }
    flush()

# ---------------------------------------------------------------- S2 prefill
    stage2 = {}
    try:
        enc = json.loads((OUT / "choice_prompt.json").read_text(encoding="utf-8"))
        ids_full = enc["ids"]
        input_ids = torch.tensor([ids_full[:16]], dtype=torch.long)
        embed_dev = model.get_input_embeddings().weight.device
        input_ids = input_ids.to(embed_dev)
        timings = []
        logits_last = None
        with torch.no_grad():
            for run in range(3):
                if torch.cuda.is_available():
                    torch.cuda.synchronize()
                t0 = time.perf_counter()
                out = model(input_ids=input_ids, use_cache=False, output_hidden_states=True)
                if torch.cuda.is_available():
                    torch.cuda.synchronize()
                dt = (time.perf_counter() - t0) * 1000
                timings.append(round(dt, 3))
                logits_last = out.logits[0, -1].detach()
                last_hidden = out.hidden_states[-1][0, -1].detach()
        stage2 = {
            "status": "success",
            "prompt_tokens": int(input_ids.shape[1]),
            "prompt_source": "data/reports/motivation_v2/choice_prompt.json ids[:16]",
            "input_device": str(embed_dev),
            "prefill_ms_runs": timings,
            "prefill_ms_warm_p50_of_last2": timings[-1],
            "logits_device": str(logits_last.device),
            "logits_shape": list(logits_last.shape),
            "hidden_states_layers": len(out.hidden_states),
            "last_hidden_shape": list(last_hidden.shape),
            "vram_after_prefill": vram_snapshot(),
        }
        mark("prefill_done", ms=timings)
    except Exception as exc:
        stage2 = {"status": "error", "error": f"{type(exc).__name__}: {exc}",
                  "traceback": traceback.format_exc()[-2500:]}
        mark("prefill_error", error=str(exc)[:300])
        logits_last = None
        last_hidden = None
    report["stages"]["prefill"] = stage2
    flush()

# ------------------------------------------------- S3 choice-token vs Q4 GGUF
    stage3 = {"method": "full-vocab logits at last prompt token, softmax over candidate token ids"}
    try:
        q4 = json.loads((OUT / "q4_choice_probs.json").read_text(encoding="utf-8"))
        if logits_last is None:
            raise RuntimeError("no logits from prefill stage")
        lg = logits_last.float().cpu()
        sets = {}
        for name, spec in q4["sets"].items():
            tids = spec["token_ids"]
            sub = lg[torch.tensor(tids)]
            probs = torch.softmax(sub.double(), dim=-1).tolist()
            q4p = spec["probabilities_float64"]
            sets[name] = {
                "token_ids": tids,
                "bf16_logits": [float(v) for v in sub.tolist()],
                "bf16_probs": probs,
                "q4_logits": spec["logits"],
                "q4_probs": q4p,
                "bf16_top_id": tids[int(torch.tensor(probs).argmax())],
                "q4_top_id": spec["top"],
                "top1_same": tids[int(torch.tensor(probs).argmax())] == spec["top"],
                "max_abs_prob_diff": max(abs(a - b) for a, b in zip(probs, q4p)),
                "logit_l2_dist": float(torch.dist(torch.tensor([float(v) for v in sub.tolist()]),
                                                 torch.tensor(spec["logits"], dtype=torch.float32))),
            }
        stage3.update({"status": "success", "q4_source": q4.get("source"), "sets": sets,
                       "note": "single trivial prompt; no accuracy significance, cross-precision readout comparison only"})
        mark("choice_compare_done", sets={k: v["top1_same"] for k, v in sets.items()})
    except Exception as exc:
        stage3.update({"status": "error", "error": f"{type(exc).__name__}: {exc}",
                       "traceback": traceback.format_exc()[-2000:]})
        mark("choice_compare_error", error=str(exc)[:300])
    report["stages"]["choice_token_vs_q4"] = stage3
    flush()

# --------------------------------------------------- S4 in-model vision recheck
    stage4 = {}
    try:
        import numpy as np
        from PIL import Image

        visual = model.model.visual
        vis_dev = next(visual.parameters()).device
        vis_dtype = next(visual.parameters()).dtype
        processor = AutoImageProcessor.from_pretrained(MODELS / "visual-processor", trust_remote_code=False)
        image = Image.open(IMAGE).convert("RGB")
        inputs = processor(images=[image], return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(device=vis_dev, dtype=vis_dtype)
        grid_thw = inputs["image_grid_thw"].to(vis_dev)

        captured, handles = {}, []
        for i, block in enumerate(visual.blocks):
            def hook(_m, _a, output, i=i):
                captured[i] = output.detach().float().cpu()
            handles.append(block.register_forward_hook(hook))

        def encode_once():
            captured.clear()
            if vis_dev.type == "cuda":
                torch.cuda.synchronize()
            t0 = time.perf_counter()
            with torch.no_grad():
                o = visual(pixel_values, grid_thw=grid_thw, output_hidden_states=True)
            if vis_dev.type == "cuda":
                torch.cuda.synchronize()
            return ({i: t.clone() for i, t in captured.items()}, o,
                    (time.perf_counter() - t0) * 1000)

        a, out_a, ms_a = encode_once()
        b, out_b, ms_b = encode_once()
        for h in handles:
            h.remove()

        def cmp(x, y):
            x = x.reshape(-1).to(torch.float64).numpy()
            y = y.reshape(-1).to(torch.float64).numpy()
            nx, ny = np.linalg.norm(x), np.linalg.norm(y)
            if nx == 0 or ny == 0:
                return {"zero_vector": True, "cos": None, "nrmse": None}
            return {"zero_vector": False, "cos": float(np.dot(x, y) / (nx * ny)),
                    "nrmse": float(np.linalg.norm(x - y) / max(nx, 1e-12)),
                    "elements": int(x.size)}

        layers = {}
        for i in sorted(a):
            layers[f"block_{i:02d}_output"] = {"shape": list(a[i].shape), **cmp(a[i], b[i])}
        fa = out_a.last_hidden_state.detach().float().cpu()
        fb = out_b.last_hidden_state.detach().float().cpu()
        pa = out_a.pooler_output.detach().float().cpu()
        pb = out_b.pooler_output.detach().float().cpu()
        layers["last_hidden_state_pre_merger"] = {"shape": list(fa.shape), **cmp(fa, fb)}
        layers["pooler_output_projected"] = {"shape": list(pa.shape), **cmp(pa, pb)}

        # consistency vs T1 reference f32 taps (same image, same shards, earlier process)
        refs = {}
        for i in (12, 26):
            ref_path = OUT / f"vision_tap_block{i:02d}_runA.f32"
            if not ref_path.is_file():
                refs[f"block_{i:02d}"] = {"status": "reference_missing"}
                continue
            ref = np.frombuffer(ref_path.read_bytes(), dtype=np.float32).reshape(a[i].shape)
            refs[f"block_{i:02d}"] = {"status": "compared", "vs": ref_path.name,
                                      **cmp(a[i], torch.from_numpy(ref.copy()))}

        stage4 = {
            "status": "success",
            "visual_device": str(vis_dev),
            "visual_dtype": str(vis_dtype),
            "blocks": len(visual.blocks),
            "image": str(IMAGE),
            "pixel_values_shape": list(pixel_values.shape),
            "grid_thw": grid_thw.cpu().tolist(),
            "encode_ms_run_a": round(ms_a, 3),
            "encode_ms_run_b": round(ms_b, 3),
            "output_hidden_states_count": len(out_a.hidden_states) if out_a.hidden_states else None,
            "layers": layers,
            "vs_t1_reference": refs,
            "note": "taps are ViT block residual outputs BEFORE post norm/merger; pooler is post-norm+merger",
        }
        mark("vision_recheck_done", ms=[round(ms_a, 1), round(ms_b, 1)],
             block26_cos=layers["block_26_output"]["cos"])
    except Exception as exc:
        stage4 = {"status": "error", "error": f"{type(exc).__name__}: {exc}",
                  "traceback": traceback.format_exc()[-2500:]}
        mark("vision_recheck_error", error=str(exc)[:300])
    report["stages"]["vision_in_model_recheck"] = stage4
    flush()

# ------------------------------------------------------ S5 pointer head probe
    stage5 = {}
    try:
        D = int(model.config.text_config.hidden_size)
        embed = model.get_input_embeddings()
        head_dev = torch.device("cuda:0") if torch.cuda.is_available() else torch.device("cpu")

        class PointerHead(torch.nn.Module):
            """JevAny PointerHead(d, dp, residual_dim) — structure copy, random init."""

            def __init__(self, d, dp=256, residual_dim=0):
                super().__init__()
                self.q, self.k = torch.nn.Linear(d, dp), torch.nn.Linear(d, dp)
                self.scale = 1.0 / (dp ** 0.5)
                self.residual = None
                if residual_dim:
                    self.residual = torch.nn.Sequential(
                        torch.nn.Linear(dp, residual_dim), torch.nn.GELU(),
                        torch.nn.Linear(residual_dim, 1))
                    torch.nn.init.zeros_(self.residual[-1].weight)
                    torch.nn.init.zeros_(self.residual[-1].bias)

            def forward(self, h_decide, h_opts):
                q, o = self.q(h_decide), self.k(h_opts)
                z = (o @ q) * self.scale
                if self.residual is not None:
                    z = z + self.residual(o * q.unsqueeze(0)).squeeze(-1)
                return z

        # JevAny PointerHead.forward takes 1-D h_decide [d] and h_opts [K,d].
        h = last_hidden
        if h is None:
            raise RuntimeError("no hidden state from prefill stage")
        h = h.reshape(D).to(head_dev)
        cands = json.loads((OUT / "choice_prompt.json").read_text(encoding="utf-8"))["candidate_encodings"]
        opt_ids = torch.tensor([cands[" A"][0], cands[" B"][0], cands[" C"][0], cands[" D"][0]],
                               dtype=torch.long, device=head_dev)
        with torch.no_grad():
            base_emb = embed(opt_ids.to(embed.weight.device)).to(head_dev)

        cases = []
        for residual_dim in (0, 256):
            for dt in (torch.float32, torch.bfloat16):
                torch.cuda.empty_cache()
                if torch.cuda.is_available():
                    torch.cuda.reset_peak_memory_stats(head_dev)
                before = torch.cuda.memory_allocated(head_dev) if torch.cuda.is_available() else 0
                head = PointerHead(D, dp=256, residual_dim=residual_dim).to(device=head_dev, dtype=dt).eval()
                after = torch.cuda.memory_allocated(head_dev) if torch.cuda.is_available() else 0
                nparams = sum(p.numel() for p in head.parameters())
                hh = h.to(dt)
                oo = base_emb.to(dt)
                with torch.no_grad():
                    for _ in range(50):
                        head(hh, oo)
                    if torch.cuda.is_available():
                        torch.cuda.synchronize()
                    times = []
                    for _ in range(300):
                        t0 = time.perf_counter()
                        z = head(hh, oo)
                        if torch.cuda.is_available():
                            torch.cuda.synchronize()
                        times.append((time.perf_counter() - t0) * 1000)
                times.sort()
                cases.append({
                    "residual_dim": residual_dim, "dtype": str(dt), "K_options": int(oo.shape[0]),
                    "params": nparams,
                    "param_bytes": nparams * (2 if dt is torch.bfloat16 else 4),
                    "output_shape": list(z.shape),
                    "vram_delta_gib": round((after - before) / 2**30, 6),
                    "cuda_peak_allocated_gib_after_head": round(torch.cuda.max_memory_allocated(head_dev) / 2**30, 3) if torch.cuda.is_available() else None,
                    "latency_ms_p50": round(times[len(times) // 2], 4),
                    "latency_ms_p95": round(times[int(0.95 * (len(times) - 1))], 4),
                    "note": "head-only latency incl. CUDA launch/sync; excludes backbone prefill",
                })
                del head
                torch.cuda.empty_cache()

        # lm_head cost for the choice-token route (for the side-by-side table)
        lm_head = model.get_output_embeddings() or model.lm_head
        lm_head_params = sum(p.numel() for p in lm_head.parameters()) if lm_head is not None else None
        stage5 = {
            "status": "success",
            "head_class": "JevAny PointerHead(d, dp=256, residual_dim∈{0,256}) — structure replica, RANDOM INIT",
            "accuracy_meaning": "NONE — random weights; this is a structure/resource probe only",
            "hidden_size": D, "dp": 256, "K_options": int(opt_ids.numel()),
            "head_device": str(head_dev),
            "hidden_source": "last prefill token of 16-token prompt, final decoder layer",
            "option_embedding_source": "model input embeddings (embed_tokens) over ' A',' B',' C',' D'",
            "cases": cases,
            "choice_token_route": {
                "lm_head_params": lm_head_params,
                "vocab_size": int(model.config.text_config.vocab_size),
                "dtype": str(lm_head.weight.dtype) if lm_head is not None else None,
            },
        }
        mark("head_probe_done", cases=len(cases))
    except Exception as exc:
        stage5 = {"status": "error", "error": f"{type(exc).__name__}: {exc}",
                  "traceback": traceback.format_exc()[-2500:]}
        mark("head_probe_error", error=str(exc)[:300])
    report["stages"]["pointer_head_probe"] = stage5
    flush()

mark("probe_complete")
report["elapsed_seconds"] = round(time.perf_counter() - T0, 3)
report["stages"]["load"]["final_vram"] = vram_snapshot()
report["verdict"] = {
    "load_ok": report["stages"]["load"].get("status") == "success",
    "prefill_ok": report["stages"].get("prefill", {}).get("status") == "success",
    "vision_ok": report["stages"].get("vision_in_model_recheck", {}).get("status") == "success",
    "head_ok": report["stages"].get("pointer_head_probe", {}).get("status") == "success",
}
flush()
print("REPORT:", REPORT)
