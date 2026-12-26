#!/usr/bin/env python3
"""option4 候选方向表预检：引擎加载 + 单请求 STEER/GEN 审计 + 归零。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMO_DIR = ROOT / "build" / "motivation_v2" / "emotion171"
if str(EMO_DIR) not in sys.path:
    sys.path.insert(0, str(EMO_DIR))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import behavior_acceptance_pilot3 as P3  # noqa: E402
import t7_inject as T7  # noqa: E402
from pilot4_runner import build_units  # noqa: E402

GEN = ROOT / "data" / "generated" / "emotion171"
OUT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "option4"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def main() -> None:
    """执行预检。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True)
    args = ap.parse_args()
    cid = args.candidate
    table = GEN / "option4" / f"steer_vectors_loadable_{cid}.json"
    meta = json.loads(table.read_text(encoding="utf-8"))
    layers = sorted(int(x) for x in meta["option4_candidate"]["engine_layers"])
    calib_all = json.loads((ROOT / "data" / "generated" / "calib_qwen36" / "calib.json").read_text(encoding="utf-8"))
    prompts = json.loads((ROOT / "data" / "reports" / "motivation_v2" / "behavior_prompts_v1.json").read_text(encoding="utf-8"))["prompts"]
    reg = json.loads((GEN / "registration.json").read_text(encoding="utf-8"))
    slots = reg["slots"]["positive"]

    P3.TABLE = table
    argv = P3.build_argv()
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    out: dict = {"candidate": cid, "table": str(table), "layers": layers, "argv": argv,
                 "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    engine = T7.Engine(argv)
    try:
        ready = P3.wait_ready(engine)
        out["ready"] = ready
        print("READY:", ready, flush=True)
        word = "jealous"
        slot = int(slots[word])
        units = build_units(layers, calib_all, slot, 0.3)
        out["units"] = [{"layer": u["layer"], "slot": u["dir_slot"], "group": u["layer_group"],
                         "alpha_abs": u["alpha_abs"]} for u in units]
        r = P3.T7B.ask(engine, tokenizer, prompts[0]["text"], T7.steer_line(9001, units), 8)
        out["inject"] = {"steer_ack": r["steer_ack"], "audit": r["audit"], "text": r["text"], "n_tokens": len(r["tokens"])}
        # 归零检查
        zline = T7.steer_line(9002, [], enabled=False)
        engine.send(zline)
        ack = None
        deadline = time.time() + 30
        while time.time() < deadline:
            item = engine.next_line(5.0)
            if item is None:
                break
            _, line = item
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                ack = line
                break
        out["zero_steer_ack"] = ack
        ok = bool(
            r["steer_ack"] and r["steer_ack"].startswith("STEER_OK")
            and isinstance(r["audit"], dict)
            and r["audit"].get("identity_ok") is True
            and int(r["audit"].get("inject_failures") or 0) == 0
            and ack and ack.startswith("STEER_OK")
        )
        out["ok"] = ok
        print("INJECT steer_ack:", (r["steer_ack"] or "")[:160], flush=True)
        print("AUDIT:", json.dumps(r["audit"], ensure_ascii=False)[:600], flush=True)
        print("ZERO:", (ack or "")[:160], flush=True)
        print("TEXT:", (r["text"] or "")[:120].replace("\n", " "), flush=True)
    finally:
        try:
            engine.close()
        except Exception:
            pass
    out["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    (OUT_DIR / f"preflight_{cid}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("ok=", out.get("ok"), "saved", OUT_DIR / f"preflight_{cid}.json", flush=True)
    if not out.get("ok"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
