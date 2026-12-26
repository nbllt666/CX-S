#!/usr/bin/env python3
"""预注册 2×2 诊断：token 选择 / Q4 GGUF probe dump / 同精度方向构造 / BF16 交叉核对 / 方向表。

子命令：
  select   读 generated.json，按 prereg 掩码选择提取段内容 token，写 selection.json
  dump     WSL 调 strata-q36 --probe-file/--dump-residuals-dir（Q4 GGUF，--prefill 1024）导出逐层残差
  q4       从 dump 读取提取段 token 均值向量（40 层）→ cot_source_2x2_q4.npz
  bf16     同一批完整 token 序列送 native-bf16 HF，抓 hidden_states[10,15,20,25,30] → cot_source_2x2_bf16.npz
  analyze  计算 12 个 cell×词方向、Q4↔BF16 方向余弦前置、与 T5/其它方向诊断，写 prereq.{json,md}
  table    前置通过后生成 steer_vectors_loadable_cot_source_2x2.json（slots 230–241）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMO = ROOT / "build" / "motivation_v2" / "emotion171"
if str(EMO) not in sys.path:
    sys.path.insert(0, str(EMO))
import extract_token_level as ETL  # noqa: E402

GEN_DIR = ROOT / "data" / "generated" / "emotion171" / "option4" / "cot_source_2x2"
GEN_JSON = GEN_DIR / "generated.json"
PROBES_TSV = GEN_DIR / "probes.tsv"
SEL_JSON = GEN_DIR / "selection.json"
DUMP_DIR = ROOT / "data" / "generated" / "emotion171" / "option4" / "q4_dump_2x2"
Q4_NPZ = ROOT / "data" / "generated" / "emotion171" / "option4" / "cot_source_2x2_q4.npz"
BF16_NPZ = ROOT / "data" / "generated" / "emotion171" / "option4" / "cot_source_2x2_bf16.npz"
PREREQ_JSON = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "cot_source_2x2_prereq.json"
PREREQ_MD = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "cot_source_2x2_prereq.md"
DUMP_LOG = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "cot_source_2x2_q4_dump.log"
BF16_LOG = ROOT / "data" / "reports" / "motivation_v2" / "etests" / "cot_source_2x2_bf16_extract.log"
TABLE_OUT = ROOT / "data" / "generated" / "emotion171" / "option4" / "steer_vectors_loadable_cot_source_2x2.json"
BASE_TABLE = ROOT / "data" / "generated" / "emotion171" / "steer_vectors_loadable.json"
T5_DIRS = ROOT / "data" / "generated" / "emotion171" / "directions.npz"
TOKENIZER = ROOT / "data" / "models" / "tokenizer_qwen36"
SHARDS = ROOT / "data" / "models" / "motivation_v2" / "native-bf16"
WSL_DISTRO = "Ubuntu-24.04"
ENGINE_WSL = "/mnt/c/CX-S/build/engine/strata-q36"
MODEL_WSL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
PREFILL = 1024
MAX_CONTEXT = 2048
THINK_START = 248068
THINK_END = 248069
WORDS = ("angry", "jealous", "happy")
SOURCES = ("rp_story", "real_decision")
COT_MODES = ("off", "thinking")
HF_LAYERS = [10, 15, 20, 25, 30]
PRIMARY_ENGINE_LAYER = 19
PRIMARY_HF_LAYER = 20
GATE_MEAN = 0.95
GATE_MIN = 0.90
MIN_PAIRS = 6
MIN_TOKENS = 10
SLOT_BASE = {"angry": 230, "jealous": 234, "happy": 238}
CELL_ORDER = [("rp_story", "off"), ("rp_story", "thinking"), ("real_decision", "off"), ("real_decision", "thinking")]

EN_STOP = set("""
a an the and or of to in on at is are was were be been being it this that these those with for as by from but not no so if then than there their they them you your yours i we he she his her its our us me my mine do does did have has had will would can could should may might must about into over after before while what when where which who whom how all any some more most very just also only even still too up down out off again further once here own same such both each few other thru through during above below between under until against among within without across behind beyond
""".split())


def log(msg: str) -> None:
    """带时间戳日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg}", flush=True)


def load_generated() -> dict:
    """读生成的语料记录。"""
    if not GEN_JSON.is_file():
        raise SystemExit(f"缺少 {GEN_JSON}")
    doc = json.loads(GEN_JSON.read_text(encoding="utf-8"))
    recs = doc.get("records", [])
    expected = len(WORDS) * 2 * 8 * 2 * 2
    if len(recs) != expected:
        raise SystemExit(f"generated records={len(recs)} != expected {expected} (status={doc.get('status')})")
    return doc


def cell_name(source: str, cot_mode: str) -> str:
    """cell 短名：rp_off / rp_thinking / decision_off / decision_thinking。"""
    return ("rp" if source == "rp_story" else "decision") + "_" + cot_mode


def select_one(tok, rec: dict) -> dict:
    """按 prereg 规则对一条生成记录选择提取段内容 token（返回全局位置与统计）。"""
    gids = rec["gen_ids"]
    pids = rec["prompt_ids"]
    end_pos = rec.get("think_end_pos_in_gen")
    if rec["cot_mode"] == "off":
        a = (end_pos + 1) if end_pos is not None else 0
        b = len(gids)
    else:
        a = 0
        b = end_pos if end_pos is not None else len(gids)
        if b > 0 and gids[0] == THINK_START:
            a = 1
    seg = gids[a:b]
    pieces = [tok.decode([i]) for i in seg]
    mask = ETL.content_mask(pieces)
    specials = set(int(x) for x in tok.all_special_ids) | {THINK_START, THINK_END}
    sel_global = []
    sel_local_pieces = []
    for k, (tid, ok) in enumerate(zip(seg, mask)):
        if not ok or tid in specials:
            continue
        piece = tok.decode([tid]).strip().replace("▁", "").replace("Ġ", "").replace("Ċ", "")
        if not piece or piece.lower() in EN_STOP:
            continue
        sel_global.append(len(pids) + a + k)
        sel_local_pieces.append(piece)
    return {
        "key": rec["key"], "item_id": rec["item_id"], "word": rec["word"], "source": rec["source"],
        "cot_mode": rec["cot_mode"], "cell": cell_name(rec["source"], rec["cot_mode"]),
        "pair_index": rec["pair_index"], "variant": rec["variant"],
        "seg_start": a, "seg_end": b, "n_seg_tokens": b - a,
        "n_selected": len(sel_global),
        "selected_positions": sel_global,
        "selected_pieces_sample": sel_local_pieces[:20],
        "think_end_missing": bool(rec["cot_mode"] == "thinking" and end_pos is None),
        "hit_max_new": rec.get("hit_max_new"),
        "valid": bool(len(sel_global) >= MIN_TOKENS),
    }


def cmd_select() -> dict:
    """选择提取段 token 并落盘。"""
    from transformers import AutoTokenizer

    doc = load_generated()
    tok = AutoTokenizer.from_pretrained(str(TOKENIZER))
    recs = doc["records"]
    items = [select_one(tok, r) for r in recs]
    out = {
        "task": "预注册 2×2 诊断 token 选择",
        "generated_path": str(GEN_JSON.relative_to(ROOT)).replace("\\", "/"),
        "generated_sha256": hashlib.sha256(GEN_JSON.read_bytes()).hexdigest(),
        "rule": "content_mask + English stopwords; segment per prereg; min_tokens=10",
        "min_tokens": MIN_TOKENS, "n_items": len(items), "items": items,
        "summary": {},
    }
    summary = {}
    for w in WORDS:
        for s in SOURCES:
            for c in COT_MODES:
                cell = cell_name(s, c)
                sub = [x for x in items if x["word"] == w and x["cell"] == cell]
                vals = [x["n_selected"] for x in sub]
                summary[f"{w}:{cell}"] = {
                    "n_items": len(sub), "n_valid": sum(1 for x in sub if x["valid"]),
                    "selected_mean": round(float(np.mean(vals)), 2) if vals else 0,
                    "selected_min": int(min(vals)) if vals else 0,
                    "selected_max": int(max(vals)) if vals else 0,
                    "think_end_missing": sum(1 for x in sub if x["think_end_missing"]),
                    "hit_max_new": sum(1 for x in sub if x["hit_max_new"]),
                }
    out["summary"] = summary
    SEL_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"select: items={len(items)} valid={sum(1 for x in items if x['valid'])} -> {SEL_JSON}")
    for k, v in summary.items():
        log(f"  {k}: valid={v['n_valid']}/{v['n_items']} sel mean={v['selected_mean']} "
            f"think_missing={v['think_end_missing']} hit_max={v['hit_max_new']}")
    return out


def wsl_path(p: Path) -> str:
    """Windows 路径 → WSL /mnt 路径。"""
    text = str(p.resolve())
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", text)
    if not m:
        return text
    return f"/mnt/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")


def cmd_dump() -> dict:
    """WSL 调引擎 probe dump（单次 forward 需覆盖完整序列，故 --prefill 1024）。"""
    doc = load_generated()
    recs = doc["records"]
    ids_by_key = {r["key"]: r["prompt_ids"] + r["gen_ids"] for r in recs}
    max_len = max(len(v) for v in ids_by_key.values())
    if max_len > PREFILL:
        raise SystemExit(f"max sequence len {max_len} > --prefill {PREFILL}; 提高 PREFILL 并核对引擎内存")
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    with PROBES_TSV.open("w", encoding="utf-8", newline="\n") as fh:
        for r in recs:
            ids = ids_by_key[r["key"]]
            fh.write(r["key"] + "\t" + ",".join(str(int(x)) for x in ids) + "\n")
    if DUMP_DIR.exists():
        shutil.rmtree(DUMP_DIR)
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    cmd = (
        f"cd {wsl_path(ROOT)} && CUDA_VISIBLE_DEVICES=1 {ENGINE_WSL} "
        f"--native {MODEL_WSL} --max-context {MAX_CONTEXT} --prefill {PREFILL} --mtp 0 "
        f"--kv fp16 --expert-vram 8 --fixed-experts "
        f"--probe-file {wsl_path(PROBES_TSV)} --dump-residuals-dir {wsl_path(DUMP_DIR)}"
    )
    log(f"dump: {len(recs)} probes max_len={max_len} prefill={PREFILL}; running...")
    t0 = time.time()
    proc = subprocess.run(["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", cmd],
                          capture_output=True, timeout=3600)
    out_raw = proc.stdout or b""
    err_raw = proc.stderr or b""
    out = out_raw.decode("utf-16-le", errors="replace") if b"\x00" in out_raw[:200] else out_raw.decode("utf-8", errors="replace")
    err = err_raw.decode("utf-16-le", errors="replace") if b"\x00" in err_raw[:200] else err_raw.decode("utf-8", errors="replace")
    el = time.time() - t0
    DUMP_LOG.parent.mkdir(parents=True, exist_ok=True)
    DUMP_LOG.write_text(f"# cmd: {cmd}\n# rc={proc.returncode} elapsed_s={el:.1f}\n--- stdout ---\n{out}\n--- stderr ---\n{err}\n",
                        encoding="utf-8")
    bins = sorted(DUMP_DIR.glob("*.bin"))
    logs = sorted(DUMP_DIR.glob("*.json"))
    log(f"dump done: rc={proc.returncode} elapsed={el:.1f}s bin={len(bins)} json={len(logs)}")
    log("stdout tail: " + out[-300:].replace("\n", " | "))
    if proc.returncode != 0 or len(bins) != len(recs):
        raise SystemExit(f"dump 失败或不完整: rc={proc.returncode} bins={len(bins)}/{len(recs)}; 见 {DUMP_LOG}")
    return {"rc": proc.returncode, "elapsed_s": round(el, 1), "n_bin": len(bins), "max_len": max_len}


def cmd_q4() -> dict:
    """从 dump 读提取段 token 均值向量（40 层 f32）。"""
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    items = sel["items"]
    rec_doc = load_generated()
    rec_by_key = {r["key"]: r for r in rec_doc["records"]}
    keys, vecs = [], []
    ns = np.arange(40, dtype="int32")
    for i, it in enumerate(items):
        key = it["key"]
        rec = rec_by_key[key]
        jp = DUMP_DIR / f"{key}.json"
        bp = DUMP_DIR / f"{key}.bin"
        meta = json.loads(jp.read_text(encoding="utf-8"))
        full_ids = rec["prompt_ids"] + rec["gen_ids"]
        if int(meta["num_layers"]) != 40 or int(meta["hidden"]) != 2048:
            raise SystemExit(f"{key}: 意外 dump meta L={meta['num_layers']} D={meta['hidden']}")
        if int(meta["tokens"]) != len(full_ids):
            raise SystemExit(f"{key}: dump tokens={meta['tokens']} != seq {len(full_ids)}")
        if [int(x) for x in meta["ids"]] != [int(x) for x in full_ids]:
            raise SystemExit(f"{key}: dump ids 与序列不一致")
        L, T, D = 40, int(meta["tokens"]), 2048
        arr = np.memmap(str(bp), dtype="float32", mode="r", shape=(L, T, D))
        sel_pos = it["selected_positions"]
        if sel_pos:
            vec = np.asarray(arr[:, sel_pos, :], dtype=np.float32).mean(axis=1)
        else:
            vec = np.zeros((L, D), dtype="float32")
        vecs.append(vec.astype("float32"))
        keys.append(key)
        del arr, vec
        if (i + 1) % 16 == 0 or i + 1 == len(items):
            log(f"q4 vectors {i+1}/{len(items)} {key}")
    V = np.stack(vecs)  # [N, L=40, D]
    np.savez(Q4_NPZ, keys=np.array(keys, dtype="U96"), words=np.array([it["word"] for it in items], dtype="U32"),
             sources=np.array([it["source"] for it in items], dtype="U32"),
             cot_modes=np.array([it["cot_mode"] for it in items], dtype="U32"),
             cells=np.array([it["cell"] for it in items], dtype="U32"),
             pair_index=np.array([it["pair_index"] for it in items], dtype="int32"),
             variants=np.array([it["variant"] for it in items], dtype="U32"),
             n_selected=np.array([it["n_selected"] for it in items], dtype="int32"),
             layers=np.arange(40, dtype="int32"), vectors=V)
    log(f"q4 saved: {Q4_NPZ} shape={V.shape} bytes={Q4_NPZ.stat().st_size}")
    return {"shape": list(V.shape)}


def cmd_bf16(batch_size: int = 2) -> dict:
    """同一批完整 token 序列送 native-bf16 HF，抓 hidden_states 10/15/20/25/30 的均值向量。"""
    os.environ.setdefault("USE_HUB_KERNELS", "NO")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import torch

    doc = load_generated()
    recs = doc["records"]
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    sel_by_key = {it["key"]: it for it in sel["items"]}
    log(f"bf16: sequences={len(recs)} layers={HF_LAYERS} bs={batch_size}")
    t0 = time.time()
    args = argparse.Namespace(tokenizer=TOKENIZER, shards=SHARDS, gpus="0,1",
                              gpu_max_memory="17GiB", cpu_max_memory="96GiB")
    model, tok, meta = ETL.build_model(args)
    if model is None:
        raise SystemExit(f"BF16 模型加载失败: {meta.get('load_error')}")
    log(f"bf16 model ready ({time.time()-t0:.1f}s): {meta.get('num_hidden_layers')} layers hidden={meta.get('hidden_size')}")
    handles, store = ETL.register_capture_hooks(model, HF_LAYERS)
    if handles is None:
        raise SystemExit("无法注册捕获 hook")
    # 按长度分桶
    order = sorted(range(len(recs)), key=lambda i: len(recs[i]["prompt_ids"]) + len(recs[i]["gen_ids"]))
    out_vecs: dict[int, np.ndarray] = {}
    bs = batch_size
    i = 0
    t_sweep = time.time()
    while i < len(order):
        batch_idx = order[i:i + bs]
        batch_ids = [recs[j]["prompt_ids"] + recs[j]["gen_ids"] for j in batch_idx]
        while True:
            try:
                captured = ETL.forward_layers(model, tok, batch_ids, HF_LAYERS, torch, handles, store)
                break
            except torch.cuda.OutOfMemoryError:
                torch.cuda.empty_cache()
                if bs <= 1:
                    raise
                bs = max(1, bs // 2)
                log(f"OOM -> bs={bs}")
        for k, j in enumerate(batch_idx):
            rec = recs[j]
            key = rec["key"]
            it = sel_by_key[key]
            pos = it["selected_positions"]
            vecs = []
            for li in HF_LAYERS:
                if pos:
                    x = captured[li][k][torch.tensor(pos, dtype=torch.long)].float().mean(dim=0).numpy()
                else:
                    x = np.zeros(2048, dtype=np.float32)
                vecs.append(x.astype("float32"))
            out_vecs[key] = np.stack(vecs)
        del captured
        i += len(batch_idx)
        if i % 8 == 0 or i == len(order):
            log(f"bf16 {i}/{len(order)} elapsed={time.time()-t_sweep:.1f}s ({(time.time()-t_sweep)/max(1,i):.2f}s/seq)")
    keys = [r["key"] for r in recs]
    V = np.stack([out_vecs[k] for k in keys])
    np.savez(BF16_NPZ, keys=np.array(keys, dtype="U96"), words=np.array([r["word"] for r in recs], dtype="U32"),
             sources=np.array([r["source"] for r in recs], dtype="U32"),
             cot_modes=np.array([r["cot_mode"] for r in recs], dtype="U32"),
             cells=np.array([cell_name(r["source"], r["cot_mode"]) for r in recs], dtype="U32"),
             pair_index=np.array([r["pair_index"] for r in recs], dtype="int32"),
             variants=np.array([r["variant"] for r in recs], dtype="U32"),
             layers=np.array(HF_LAYERS, dtype="int32"), vectors=V)
    el = time.time() - t0
    BF16_LOG.write_text(f"bf16 extraction: n={len(keys)} shape={V.shape} elapsed_s={el:.1f} meta={json.dumps(meta, ensure_ascii=False)}\n",
                        encoding="utf-8")
    log(f"bf16 saved: {BF16_NPZ} shape={V.shape} elapsed={el:.1f}s")
    return {"shape": list(V.shape), "elapsed_s": round(el, 1)}


def unit(x, axis=-1):
    """L2 归一化。"""
    return x / np.maximum(np.linalg.norm(x, axis=axis, keepdims=True), 1e-12)


def build_directions(vectors: np.ndarray, words, cells, pair_index, variants, primary_slice) -> dict:
    """按 (word, cell) 计算对比方向（target − control 配对差均值，单位化）。"""
    out = {}
    for w in WORDS:
        for s, c in CELL_ORDER:
            cell = cell_name(s, c)
            masks = (words == w) & (cells == cell)
            p_idx = pair_index[masks]
            var = variants[masks]
            vec = vectors[masks][:, primary_slice, :]  # [n, D]
            pair_diffs = []
            for p in range(8):
                mt = var == "target"
                mc = var == "control"
                it = np.where(masks)[0]
                # 在子集内按 pair_index/variant 查找
                idx_t = [k for k in range(len(p_idx)) if int(p_idx[k]) == p and var[k] == "target"]
                idx_c = [k for k in range(len(p_idx)) if int(p_idx[k]) == p and var[k] == "control"]
                if not idx_t or not idx_c:
                    continue
                vt = vec[idx_t[0]]
                vc = vec[idx_c[0]]
                pair_diffs.append((p, vt - vc, vt, vc))
            valid_pairs = len(pair_diffs)
            if valid_pairs < MIN_PAIRS:
                out[f"{w}:{cell}"] = {"word": w, "cell": cell, "valid_pairs": valid_pairs, "direction": None,
                                      "insufficient": True}
                continue
            D = np.stack([x[1] for x in pair_diffs])
            mean_d = D.mean(axis=0)
            dnorm = float(np.linalg.norm(mean_d))
            direction = unit(mean_d)
            cos_each = [float(np.dot(unit(x[1]), direction)) for x in pair_diffs]
            out[f"{w}:{cell}"] = {
                "word": w, "cell": cell, "valid_pairs": valid_pairs,
                "pair_cos_mean": round(float(np.mean(cos_each)), 4),
                "pair_cos_min": round(float(np.min(cos_each)), 4),
                "diff_norm_mean": round(float(dnorm), 4),
                "direction": direction.astype(np.float32),
                "insufficient": False,
            }
    return out


def cmd_analyze() -> dict:
    """计算 12 个方向 + Q4↔BF16 余弦前置 + 诊断，落盘 prereq.{json,md}。"""
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    sel_by_key = {it["key"]: it for it in sel["items"]}
    q4 = np.load(Q4_NPZ, allow_pickle=False)
    bf = np.load(BF16_NPZ, allow_pickle=False)
    qkeys = [str(x) for x in q4["keys"]]
    bkeys = [str(x) for x in bf["keys"]]
    if qkeys != bkeys:
        raise SystemExit("Q4 与 BF16 keys 顺序不一致")
    words = np.array([str(x) for x in q4["words"]])
    cells = np.array([str(x) for x in q4["cells"]])
    pair_index = np.asarray(q4["pair_index"], dtype="int32")
    variants = np.array([str(x) for x in q4["variants"]])
    # 应用有效性：selected positions >= MIN_TOKENS；无效序列在方向计算中跳过
    valid_mask = np.array([sel_by_key[k]["valid"] for k in qkeys])
    q4v = np.asarray(q4["vectors"], dtype=np.float64)  # [N,40,2048]
    bfv = np.asarray(bf["vectors"], dtype=np.float64)  # [N,5,2048]
    q4_dirs = build_directions(q4v[valid_mask], words[valid_mask], cells[valid_mask], pair_index[valid_mask],
                               variants[valid_mask], PRIMARY_ENGINE_LAYER)
    bf_dirs = build_directions(bfv[valid_mask], words[valid_mask], cells[valid_mask], pair_index[valid_mask],
                               variants[valid_mask], HF_LAYERS.index(PRIMARY_HF_LAYER))
    # pair valid 计数要同步从 sel 统计（被 MIN_TOKENS 过滤的序列从 build_directions 中缺失）
    # 计算 Q4↔BF16 方向余弦、pair 级 cosine 与诊断
    key_cos = {}
    cos_list = []
    directions_q4 = {}
    directions_bf = {}
    insufficient = []
    for w in WORDS:
        for s, c in CELL_ORDER:
            cell = cell_name(s, c)
            k = f"{w}:{cell}"
            dq = q4_dirs[k]
            db = bf_dirs[k]
            if dq["direction"] is None or db["direction"] is None:
                insufficient.append({"word": w, "cell": cell, "q4_pairs": dq["valid_pairs"], "bf_pairs": db["valid_pairs"]})
                continue
            cval = float(np.dot(unit(dq["direction"]), unit(db["direction"])))
            cos_list.append(cval)
            key_cos[k] = {
                "cos_q4_bf16": round(cval, 5),
                "q4_valid_pairs": dq["valid_pairs"], "bf_valid_pairs": db["valid_pairs"],
                "q4_pair_cos_mean": dq["pair_cos_mean"], "q4_pair_cos_min": dq["pair_cos_min"],
                "q4_diff_norm_mean": dq["diff_norm_mean"],
                "bf_pair_cos_mean": db["pair_cos_mean"], "bf_pair_cos_min": db["pair_cos_min"],
                "bf_diff_norm_mean": db["diff_norm_mean"],
            }
            directions_q4[k] = unit(dq["direction"]).astype(np.float32)
            directions_bf[k] = unit(db["direction"]).astype(np.float32)
    gate = {
        "n_directions": len(cos_list),
        "mean_direction_cos": round(float(np.mean(cos_list)), 5) if cos_list else None,
        "min_direction_cos": round(float(np.min(cos_list)), 5) if cos_list else None,
        "gate_mean_ge_0.95": bool(cos_list and float(np.mean(cos_list)) >= GATE_MEAN),
        "gate_min_ge_0.90": bool(cos_list and float(np.min(cos_list)) >= GATE_MIN),
        "passed": bool(cos_list and len(cos_list) == 12 and float(np.mean(cos_list)) >= GATE_MEAN
                       and float(np.min(cos_list)) >= GATE_MIN and not insufficient),
    }
    # 诊断：12 方向两两余弦（Q4）
    names = [f"{w}:{cell_name(s, c)}" for w in WORDS for s, c in CELL_ORDER if f"{w}:{cell_name(s, c)}" in directions_q4]
    pair_cos = {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            pair_cos[f"{a}|{b}"] = round(float(np.dot(directions_q4[a], directions_q4[b])), 4)
    # 与 T5 方向余弦（HF L20，106 词目录）
    t5_cos = {}
    if T5_DIRS.is_file():
        t5 = np.load(T5_DIRS, allow_pickle=True)
        t5_words = [str(x) for x in t5["words"]]
        t5D = np.asarray(t5["directions"], dtype=np.float64)
        for w in WORDS:
            if w not in t5_words:
                continue
            v = t5D[t5_words.index(w)]
            for s, c in CELL_ORDER:
                k = f"{w}:{cell_name(s, c)}"
                if k in directions_q4:
                    t5_cos[k] = round(float(np.dot(unit(directions_q4[k]), unit(v))), 4)
    # 段长度/选择统计重算（含未过滤）
    seg_stats = {}
    for w in WORDS:
        for s, c in CELL_ORDER:
            cell = cell_name(s, c)
            sub = [it for it in sel["items"] if it["word"] == w and it["cell"] == cell]
            seg_stats[f"{w}:{cell}"] = {
                "n_seq": len(sub),
                "n_valid_seq": sum(1 for x in sub if x["valid"]),
                "n_selected_mean": round(float(np.mean([x["n_selected"] for x in sub])), 1) if sub else 0,
                "seg_tokens_mean": round(float(np.mean([x["n_seg_tokens"] for x in sub])), 1) if sub else 0,
                "think_end_missing": sum(1 for x in sub if x["think_end_missing"]),
            }
    result = {
        "task": "预注册 2×2 构向口径诊断：同模型同精度前置（Q4 GGUF ↔ BF16 方向余弦）",
        "prereg": "data/reports/motivation_v2/etests/diag_preregistration_cot_source_2x2.md",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "words": list(WORDS), "cells": [cell_name(s, c) for s, c in CELL_ORDER],
        "primary_engine_layer": PRIMARY_ENGINE_LAYER, "primary_hf_layer": PRIMARY_HF_LAYER,
        "hf_layers": HF_LAYERS,
        "thresholds": {"gate_mean": GATE_MEAN, "gate_min": GATE_MIN, "min_pairs": MIN_PAIRS, "min_tokens": MIN_TOKENS},
        "gate": gate, "direction_cosine_q4_vs_bf16": key_cos,
        "insufficient": insufficient, "pairwise_cos_q4_directions": pair_cos,
        "cos_vs_t5_bf16": t5_cos, "segment_stats": seg_stats,
        "q4_npz": str(Q4_NPZ.relative_to(ROOT)).replace("\\", "/"),
        "bf16_npz": str(BF16_NPZ.relative_to(ROOT)).replace("\\", "/"),
    }
    PREREQ_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # 方向落盘（供 table）
    np.savez(ROOT / "data" / "generated" / "emotion171" / "option4" / "cot_source_2x2_directions.npz",
             keys=np.array(names, dtype="U64"),
             q4=np.stack([directions_q4[k] for k in names]),
             bf16=np.stack([directions_bf[k] for k in names]),
             engine_layer=np.array([PRIMARY_ENGINE_LAYER], dtype="int32"),
             hf_layer=np.array([PRIMARY_HF_LAYER], dtype="int32"))
    md = ["# 预注册 2×2 诊断：同模型同精度前置结果", "",
          f"- 时间：{result['generated_at']}；预注册：`{result['prereg']}`",
          f"- 12 个方向 Q4↔BF16 余弦：均值 **{gate['mean_direction_cos']}**（≥{GATE_MEAN}），"
          f"最小 **{gate['min_direction_cos']}**（≥{GATE_MIN}）；insufficient={len(insufficient)}；"
          f"**gate_passed={gate['passed']}**", "",
          "| word | cell | cos(Q4,BF16) | Q4 valid pairs | Q4 pair cos mean/min | BF16 valid pairs |",
          "|---|---|---:|---:|---|---:|"]
    for k, v in key_cos.items():
        w, cell = k.split(":")
        md.append(f"| {w} | {cell} | {v['cos_q4_bf16']} | {v['q4_valid_pairs']} | "
                  f"{v['q4_pair_cos_mean']}/{v['q4_pair_cos_min']} | {v['bf_valid_pairs']} |")
    md += ["", "## 方向与本轮 T5 BF16 方向余弦（诊断）", ""]
    for k, v in t5_cos.items():
        md.append(f"- {k}: {v}")
    md += ["", "## 段统计", ""]
    for k, v in seg_stats.items():
        md.append(f"- {k}: {v}")
    PREREQ_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    log(f"analyze done: gate={gate}")
    return result


def cmd_table() -> dict:
    """前置通过后生成诊断方向表（slots 230–241，layer 19 非零）。"""
    prereq = json.loads(PREREQ_JSON.read_text(encoding="utf-8"))
    if not prereq["gate"]["passed"]:
        raise SystemExit(f"前置未通过 gate={prereq['gate']}，不生成方向表/不进入行为阶段")
    sel = json.loads(SEL_JSON.read_text(encoding="utf-8"))
    q4 = np.load(Q4_NPZ, allow_pickle=False)
    bf = np.load(BF16_NPZ, allow_pickle=False)
    keys = [str(x) for x in q4["keys"]]
    sel_by_key = {it["key"]: it for it in sel["items"]}
    valid_mask = np.array([sel_by_key[k]["valid"] for k in keys])
    words = np.array([str(x) for x in q4["words"]])
    cells = np.array([str(x) for x in q4["cells"]])
    pair_index = np.asarray(q4["pair_index"], dtype="int32")
    variants = np.array([str(x) for x in q4["variants"]])
    q4v = np.asarray(q4["vectors"], dtype=np.float64)[valid_mask]
    wv, cv, pv, vv = words[valid_mask], cells[valid_mask], pair_index[valid_mask], variants[valid_mask]
    dirs = build_directions(q4v, wv, cv, pv, vv, PRIMARY_ENGINE_LAYER)
    table = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    zero = [0.0] * 2048
    slot_map = {}
    for w in WORDS:
        base = SLOT_BASE[w]
        slot_map[w] = {}
        for idx, (s, c) in enumerate(CELL_ORDER):
            cell = cell_name(s, c)
            d = unit(dirs[f"{w}:{cell}"]["direction"])
            slot = base + idx
            table["directions"][str(slot)] = {
                str(l): (d.astype(np.float32).tolist() if l == PRIMARY_ENGINE_LAYER else zero) for l in range(1, 40)
            }
            slot_map[w][cell] = slot
    table["source"] = "pre-registered 2x2 diagnostic (rp_story/real_decision x cot off/thinking), Q4 same-precision directions"
    table["status"] = "draft_diag_p2"
    table["test_only"] = True
    table["warning"] = "预注册 2x2 诊断专用方向表（slots 230-241），不得用于生产注入"
    table["diag_p2"] = {
        "prereg": prereq["prereg"], "slots": slot_map,
        "cell_order": [cell_name(s, c) for s, c in CELL_ORDER],
        "word_slots_base": SLOT_BASE, "engine_layer": PRIMARY_ENGINE_LAYER,
        "prereq_gate": prereq["gate"],
    }
    TABLE_OUT.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sha = hashlib.sha256(TABLE_OUT.read_bytes()).hexdigest()
    log(f"table wrote {TABLE_OUT} bytes={TABLE_OUT.stat().st_size} sha256={sha[:16]}")
    log("slot_map=" + json.dumps(slot_map, ensure_ascii=False))
    return {"sha256": sha, "slots": slot_map}


def main() -> None:
    """命令行入口。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["select", "dump", "q4", "bf16", "analyze", "table", "all"])
    ap.add_argument("--batch-size", type=int, default=2)
    args = ap.parse_args()
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    if args.cmd == "select":
        cmd_select()
    elif args.cmd == "dump":
        cmd_dump()
    elif args.cmd == "q4":
        cmd_q4()
    elif args.cmd == "bf16":
        cmd_bf16(args.batch_size)
    elif args.cmd == "analyze":
        cmd_analyze()
    elif args.cmd == "table":
        cmd_table()
    else:
        cmd_select()
        cmd_dump()
        cmd_q4()
        cmd_bf16(args.batch_size)
        cmd_analyze()
        cmd_table()


if __name__ == "__main__":
    main()
