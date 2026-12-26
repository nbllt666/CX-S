#!/usr/bin/env python3
"""构建预注册换杠杆 P1 诊断用的组合方向表（H1 换层 + H2 多方向组合）。"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
OUT = GEN / "option4"
H1_TABLE = OUT / "steer_vectors_loadable_token_paired_multilayer.json"
T5_TABLE = GEN / "steer_vectors.json"
OUT_TABLE = OUT / "steer_vectors_loadable_diag_p1.json"
HIDDEN = 2048
NUM_LAYERS = 40

MIX = {
    "jealous": {"target_slot": 220, "target_word": "jealous", "neighbor_slots": [221, 222], "neighbor_words": ["envious", "aggrieved"]},
    "afraid": {"target_slot": 223, "target_word": "afraid", "neighbor_slots": [224, 225], "neighbor_words": ["fearful", "panicked"]},
    "nostalgic": {"target_slot": 226, "target_word": "nostalgic", "neighbor_slots": [227, 228], "neighbor_words": ["longing", "sentimental"]},
}


def main() -> None:
    """合并 H1/H2 方向表。"""
    table = json.loads(H1_TABLE.read_text(encoding="utf-8"))
    t5 = json.loads(T5_TABLE.read_text(encoding="utf-8"))
    reg = json.loads((GEN / "registration.json").read_text(encoding="utf-8"))
    pos = {w: int(s) for w, s in reg["slots"]["positive"].items()}
    zero = [0.0] * HIDDEN
    mix_slots = {}
    for word, info in MIX.items():
        pairs = [(info["target_slot"], info["target_word"])] + list(zip(info["neighbor_slots"], info["neighbor_words"]))
        mix_slots[word] = {}
        for new_slot, w in pairs:
            src_slot = str(pos[w])
            if "19" not in t5["directions"].get(src_slot, {}):
                raise SystemExit(f"T5 缺 slot {src_slot} ({w}) layer19")
            v = np.asarray(t5["directions"][src_slot]["19"], dtype=np.float64)
            v = v / max(np.linalg.norm(v), 1e-12)
            table["directions"][str(new_slot)] = {str(l): (v.astype(np.float32).tolist() if l == 19 else zero) for l in range(1, NUM_LAYERS)}
            mix_slots[word][w] = new_slot
    table["source"] = "pre-registered P1 diagnostic: H1 token_paired_multilayer + H2 mix slots 220..228 (T5 layer19)"
    table["status"] = "draft_diag_p1"
    table["test_only"] = True
    table["warning"] = "预注册换杠杆 P1 诊断专用方向表，不得用于生产注入"
    table["diag_p1"] = {"mix_slots": mix_slots}
    OUT_TABLE.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("wrote", OUT_TABLE, "bytes", OUT_TABLE.stat().st_size, "sha", hashlib.sha256(OUT_TABLE.read_bytes()).hexdigest()[:16])
    print(json.dumps(mix_slots, ensure_ascii=False))


if __name__ == "__main__":
    main()
