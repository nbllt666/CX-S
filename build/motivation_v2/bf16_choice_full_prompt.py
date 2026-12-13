#!/usr/bin/env python3
"""Supplementary readout comparison: same FULL prompt (43 tokens) as the Q4 GGUF
baseline, so the BF16-vs-Q4 choice-token probabilities are apples-to-apples.

Appends key `choice_token_vs_q4_full_prompt` to bf16_load_report.json.
Read-only to weights/source. No accuracy claim.
"""
import json
import os
import time
from pathlib import Path

os.environ.setdefault("USE_HUB_KERNELS", "NO")  # fla kernel needs triton (unavailable on Windows/py3.14)

import torch  # noqa: E402
from transformers import AutoConfig, Qwen3_5MoeForConditionalGeneration  # noqa: E402

ROOT = Path(r"c:\CX-S")
SHARDS = ROOT / "data/models/motivation_v2/native-bf16"
OUT = ROOT / "data/reports/motivation_v2"
REPORT = OUT / "bf16_load_report.json"
MAX_MEMORY = {0: "17GiB", 1: "17GiB", "cpu": "96GiB"}

t_load = time.perf_counter()
model = Qwen3_5MoeForConditionalGeneration.from_pretrained(
    SHARDS, dtype=torch.bfloat16, device_map="auto", max_memory=MAX_MEMORY,
    low_cpu_mem_usage=True, trust_remote_code=False)
model.eval()
load_s = time.perf_counter() - t_load

enc = json.loads((OUT / "choice_prompt.json").read_text(encoding="utf-8"))
q4 = json.loads((OUT / "q4_choice_probs.json").read_text(encoding="utf-8"))
ids = enc["ids"]
input_ids = torch.tensor([ids], dtype=torch.long).to(model.get_input_embeddings().weight.device)

timings = []
with torch.no_grad():
    for _ in range(2):
        if torch.cuda.is_available():
            torch.cuda.synchronize()
        t0 = time.perf_counter()
        out = model(input_ids=input_ids, use_cache=False)
        if torch.cuda.is_available():
            torch.cuda.synchronize()
        timings.append(round((time.perf_counter() - t0) * 1000, 3))
        logits = out.logits[0, -1].detach().float().cpu()

sets = {}
for name, spec in q4["sets"].items():
    tids = spec["token_ids"]
    sub = logits[torch.tensor(tids)]
    probs = torch.softmax(sub.double(), dim=-1).tolist()
    sets[name] = {
        "token_ids": tids,
        "bf16_logits": [float(v) for v in sub.tolist()],
        "bf16_probs": probs,
        "q4_logits": spec["logits"],
        "q4_probs": spec["probabilities_float64"],
        "bf16_top_id": tids[int(torch.tensor(probs).argmax())],
        "q4_top_id": spec["top"],
        "top1_same": tids[int(torch.tensor(probs).argmax())] == spec["top"],
        "max_abs_prob_diff": max(abs(a - b) for a, b in zip(probs, spec["probabilities_float64"])),
        "logit_l2_dist": float(torch.dist(torch.tensor([float(v) for v in sub.tolist()]),
                                         torch.tensor(spec["logits"], dtype=torch.float32))),
    }

top5 = torch.topk(logits, 5)
result = {
    "status": "success",
    "prompt_tokens": len(ids),
    "prompt_source": "data/reports/motivation_v2/choice_prompt.json ids (FULL prompt, matches the Q4 baseline)",
    "load_seconds": round(load_s, 3),
    "prefill_ms_runs": timings,
    "logits_top5_ids": [int(i) for i in top5.indices.tolist()],
    "logits_top5_values": [float(v) for v in top5.values.tolist()],
    "sets": sets,
    "note": "same 43-token prompt and same candidate token ids as q4_choice_probs.json; "
            "one trivial prompt, no accuracy significance",
}
rep = json.loads(REPORT.read_text(encoding="utf-8"))
rep["stages"]["choice_token_vs_q4_full_prompt"] = result
REPORT.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
