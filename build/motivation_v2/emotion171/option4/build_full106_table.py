#!/usr/bin/env python3
"""构建 106 词全量行为验收用可加载方向表（仅正槽位 0..105，非生产表，test_only）。

默认从 T5 `steer_vectors.json` 的 layer19 行生成；可用 --override JSON 覆盖部分词方向。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GEN = ROOT / "data" / "generated" / "emotion171"
OUT = GEN / "option4"
BASE_TABLE = GEN / "steer_vectors_loadable.json"
T5_TABLE = GEN / "steer_vectors.json"
REG = GEN / "registration.json"
HIDDEN = 2048
NUM_LAYERS = 40


def main() -> None:
    """生成 full106 表。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--override", type=Path, default=None,
                    help="JSON：{'layers': {'19': {'jealous': [...]}, ...}, ...} 覆盖指定词多层")
    ap.add_argument("--out", type=Path, default=OUT / "steer_vectors_loadable_full106_draft.json")
    args = ap.parse_args()
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    t5 = json.loads(T5_TABLE.read_text(encoding="utf-8"))
    reg = json.loads(REG.read_text(encoding="utf-8"))
    pos = reg["slots"]["positive"]
    override_layers = {}
    if args.override and args.override.is_file():
        od = json.loads(args.override.read_text(encoding="utf-8"))
        override_layers = od.get("layers", {})
        print("override candidates:", od.get("candidate_id"), "layers", list(override_layers.keys()))
    dirs: dict[str, dict[str, list[float]]] = {}
    zero = [0.0] * HIDDEN
    active_layers = {19}
    for word, slot in sorted(pos.items(), key=lambda x: int(x[1])):
        slot_key = str(int(slot))
        row_map: dict[str, list[float]] = {str(l): zero for l in range(1, NUM_LAYERS)}
        # 默认 layer19 来自 T5 steer_vectors.json
        if slot_key not in t5["directions"] or "19" not in t5["directions"][slot_key]:
            raise SystemExit(f"T5 表缺 slot {slot_key} ({word}) layer19")
        v = np.asarray(t5["directions"][slot_key]["19"], dtype=np.float64)
        if abs(np.linalg.norm(v) - 1.0) > 1e-4:
            v = v / np.linalg.norm(v)
        row_map["19"] = v.astype(np.float32).tolist()
        for l, words_map in override_layers.items():
            if word in words_map:
                vv = np.asarray(words_map[word], dtype=np.float64)
                vv = vv / max(np.linalg.norm(vv), 1e-12)
                row_map[str(int(l))] = vv.astype(np.float32).tolist()
                active_layers.add(int(l))
                if int(l) != 19 and not (args.override and od.get("drop_default_layer19")):
                    pass  # 默认保留 19 行；如需只保留覆盖层，在 override 里传 drop_default_layer19=true
        if args.override and od.get("drop_default_layer19") and word in set().union(*[set(m.keys()) for m in override_layers.values()]):
            # 被覆盖的词只保留覆盖层，不保留旧 19 行
            words_with_override = {w for m in override_layers.values() for w in m}
            if word in words_with_override:
                row_map = {str(l): zero for l in range(1, NUM_LAYERS)}
                for l, words_map in override_layers.items():
                    if word in words_map:
                        vv = np.asarray(words_map[word], dtype=np.float64)
                        vv = vv / max(np.linalg.norm(vv), 1e-12)
                        row_map[str(int(l))] = vv.astype(np.float32).tolist()
        dirs[slot_key] = row_map
    table = copy.deepcopy(base)
    table["directions"] = dirs
    table["calibrated_layers"] = sorted(active_layers)
    table["zero_filled_layers"] = [l for l in range(1, NUM_LAYERS) if l not in active_layers]
    table["source"] = "full106 draft stage-B table: T5 steer_vectors.json layer19 (+ optional option4 overrides)"
    table["status"] = "draft_full106_stageB"
    table["test_only"] = True
    table["warning"] = "全量 106 词阶段 B 探索验收专用（draft），不得用于生产注入"
    table["layer"] = sorted(active_layers)[0] if len(active_layers) == 1 else sorted(active_layers)
    table["full106_stageB"] = {"n_slots": len(dirs), "override": str(args.override) if args.override else None}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("wrote", args.out, "bytes", args.out.stat().st_size, "slots", len(dirs), "active_layers", sorted(active_layers))


if __name__ == "__main__":
    main()
