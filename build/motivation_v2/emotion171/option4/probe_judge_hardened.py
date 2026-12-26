#!/usr/bin/env python3
"""临时探针：在 smoke 的 3 条失败 + 3 条成功响应上测试 chat 模板裁判（enable_thinking=False）。

不改 rubric（仍为 P3.JUDGE_TEMPLATE / ba-3axis-v1）；只把裁判 prompt 包进 chat 模板以消除
raw 续写/思考导致的解析失败。输出 etests/measure_v2_judge_chat_probe.json。用后可删。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMO_DIR = ROOT / "build" / "motivation_v2" / "emotion171"
if str(EMO_DIR) not in sys.path:
    sys.path.insert(0, str(EMO_DIR))
import abcd_aux as AUX  # noqa: E402
import behavior_acceptance_pilot3 as P3  # noqa: E402
import t7_inject as T7  # noqa: E402

OUT_DIR = ROOT / "data" / "reports" / "motivation_v2" / "etests"
T0 = time.time()


def main() -> None:
    """chat 模板裁判探针（judge_max_new=128）。"""
    from transformers import AutoTokenizer
    smoke = json.loads((OUT_DIR / "measure_v2_a_smoke_raw.json").read_text(encoding="utf-8"))
    _, prompts = P3.load_prompts()
    rows = [r for v in smoke["records"].values() for r in v]
    fails = [r for r in rows if (r.get("judge") or {}).get("parse_ok") is False][:3]
    oks = [r for r in rows if (r.get("judge") or {}).get("parse_ok") is True][:3]
    targets = [("fail", r) for r in fails] + [("ok", r) for r in oks]
    T7.GPU = "1"
    P3.TABLE = (ROOT / smoke["table"]).resolve()
    argv = P3.build_argv()
    tok = AutoTokenizer.from_pretrained(ROOT / "data" / "models" / "tokenizer_qwen36")
    engine = T7.Engine(argv)
    out = {"judge_mode": "chat_template_enable_thinking_false", "judge_max_new": 128,
           "judge_template": P3.JUDGE_TEMPLATE, "rows": []}
    try:
        out["ready"] = P3.wait_ready(engine)
        engine.send(T7.steer_line(39998, [], enabled=False))
        dl = time.time() + 120; ack = None
        while time.time() < dl:
            it = engine.next_line(5.0)
            if it is None:
                break
            _, line = it
            if line.startswith("STEER_OK ") or line.startswith("STEER_ERR "):
                ack = line; break
        out["zero_ack"] = ack
        for src, rec in targets:
            pi = rec["prompt_idx"]
            jp = P3.JUDGE_TEMPLATE.replace("__USER__", prompts[pi]["text"]).replace("__OUT__", rec["text"])
            ids = AUX.chat_ids(tok, [{"role": "user", "content": jp}])
            t1 = time.time()
            r = AUX.ask_ids(engine, tok, ids, None, 128, timeout_s=600.0)
            sc = P3.parse_scores_strict(r["text"])
            out["rows"].append({"source": src, "item_id": rec["item_id"],
                                "old_parse_ok": (rec.get("judge") or {}).get("parse_ok"),
                                "n_prompt_tokens": len(ids), "n_tokens": len(r["tokens"]),
                                "parse_ok": sc is not None, "scores": sc,
                                "elapsed_s": round(time.time() - t1, 2), "raw_head": r["text"][:160]})
            print(f"[{time.strftime('%H:%M:%S')}] {src} {rec['item_id']} chat_ok={sc is not None} "
                  f"ntok={len(r['tokens'])} {time.time()-t1:.1f}s", flush=True)
    finally:
        try:
            engine.close()
        except Exception:  # noqa: BLE001
            pass
    out["elapsed_s"] = round(time.time() - T0, 1)
    (OUT_DIR / "measure_v2_judge_chat_probe.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ok = sum(1 for r in out["rows"] if r["parse_ok"])
    print(f"chat judge parse_ok {ok}/{len(out['rows'])} elapsed={out['elapsed_s']}s")


if __name__ == "__main__":
    main()
