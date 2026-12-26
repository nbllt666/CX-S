#!/usr/bin/env python3
"""按 option4 候选方向生成行为验收专用方向表（test_only，不改既有产物）。"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
OUT = GEN / "option4"
BASE_TABLE = GEN / "steer_vectors_loadable.json"
REG = GEN / "registration.json"


def main() -> None:
    """生成候选方向表。"""
    reg = json.loads(REG.read_text(encoding="utf-8"))
    pos_slots = {w: int(s) for w, s in reg["slots"]["positive"].items()}
    neg_slots = {w: int(s) for w, s in reg["slots"].get("negative", {}).items()}
    cands = json.loads((OUT / "candidates.json").read_text(encoding="utf-8"))
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    wanted = [
        "token_L20_paired_layer19",
        "token_paired_multilayer",
    ]
    for cid in wanted:
        c = cands["candidates"][cid]
        table = copy.deepcopy(base)
        layers = sorted(int(x) for x in c["layers"].keys())
        for layer in layers:
            vec_by_word = c["layers"][str(layer)]
            for word, vec in vec_by_word.items():
                slot = str(pos_slots[word])
                if slot not in table["directions"]:
                    raise SystemExit(f"方向表缺少正槽位 {slot} ({word})")
                table["directions"][slot][str(layer)] = [float(x) for x in vec]
                nslot = str(neg_slots.get(word, -1))
                if nslot in table["directions"]:
                    table["directions"][nslot][str(layer)] = [-float(x) for x in vec]
        table["layer"] = layers[0] if len(layers) == 1 else layers
        table["source"] = f"option4 candidate {cid}: {c.get('note','')}"
        table["layer_mapping_note"] = (
            "option4 候选：token_level 内容 token 均值方向（HF hidden_states[L] -> engine layer L-1）；"
            + "; ".join(f"HF L{int(l)+1}->engine {l}" for l in layers)
        )
        table["calibrated_layers"] = layers
        table["zero_filled_layers"] = [l for l in range(1, 40) if l not in layers]
        table["status"] = "draft_option4_candidate"
        table["test_only"] = True
        table["warning"] = "option4 候选方向表（行为验收专用），不得用于生产注入"
        table["option4_candidate"] = {
            "candidate_id": cid,
            "kind": c.get("kind"),
            "engine_layers": layers,
            "targets": list(c["layers"][str(layers[0])].keys()),
            "note": c.get("note", ""),
            "source_candidates": "data/generated/emotion171/option4/candidates.json",
        }
        out_path = OUT / f"steer_vectors_loadable_{cid}.json"
        out_path.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(cid, "layers", layers, "bytes", out_path.stat().st_size,
              "sha256", hashlib.sha256(out_path.read_bytes()).hexdigest()[:16])


if __name__ == "__main__":
    main()
