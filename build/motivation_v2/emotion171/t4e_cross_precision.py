#!/usr/bin/env python3
"""T4e: 跨精度方向余弦（Qwen3.6 BF16 提取 ↔ 同一模型 UD-Q4_K_XL GGUF 引擎残差）。

背景
----
  T4d 判定 12 选 1 的 0.60 不是 steering 闸门；2026-12-18 人类裁决把
  「跨模型/跨精度方向余弦」列为 Qwen4 §7.3 注入表硬前置。本地暂无 Qwen4
  W4A16 FP16 权重，先在同一模型两精度上隔离量化精度影响：
    * BF16 参考：data/generated/emotion171/directions_12.npz 的
      story_vectors / directions（HF hidden_states[20]，token_start=50）
    * Q4 GGUF：strata-q36 --probe-file/--dump-residuals-dir 导出同 120 篇
      逐层残差 [layer][token][dim] f32，按 token_start=50 求后段均值

  比较：逐篇向量余弦、12 词方向余弦（均值/最小/最大）、最佳层 12 选 1
  留出准确率（5 折主题分组，与 T4 Round1 同协议）。

用法
----
  python build/motivation_v2/emotion171/t4e_cross_precision.py all
  python build/motivation_v2/emotion171/t4e_cross_precision.py prepare
  python build/motivation_v2/emotion171/t4e_cross_precision.py run
  python build/motivation_v2/emotion171/t4e_cross_precision.py analyze
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
NPZ = REPO / "data" / "generated" / "emotion171" / "directions_12.npz"
STORIES_DIR = HERE / "stories"
TOKENIZER_DIR = REPO / "data" / "models" / "tokenizer_qwen36"
GEN_DIR = REPO / "data" / "generated" / "emotion171"
TSV_PATH = GEN_DIR / "q4_probes_120.tsv"
MANIFEST_PATH = GEN_DIR / "q4_probes_120_manifest.json"
DUMP_DIR = GEN_DIR / "q4_probe_dump_120"
VEC_OUT = GEN_DIR / "q4_probe_vectors.npz"
OUT_JSON = REPO / "data" / "reports" / "motivation_v2" / "t4e_cross_precision.json"
OUT_MD = REPO / "data" / "reports" / "motivation_v2" / "t4e_cross_precision.md"
OUT_LOG = REPO / "data" / "reports" / "motivation_v2" / "t4e_cross_precision.engine.log"
TOKEN_START = 50
WSL_DISTRO = "Ubuntu-24.04"
ENGINE_WSL = "/mnt/c/CX-S/build/engine/strata-q36"
MODEL_WSL = "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"

T0 = time.time()


def log(msg: str) -> None:
    """带时间戳与耗时的终端输出。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time() - T0:.1f}s)", flush=True)


def wsl_path(p: Path) -> str:
    """Windows 绝对路径 → WSL `/mnt/<drive>/...`。"""
    text = str(p.resolve())
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", text)
    if not m:
        return text
    return f"/mnt/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")


def unit(x):
    """按最后一维做 L2 归一化。"""
    import numpy as np

    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def load_reference() -> dict:
    """读 BF16 参考 npz 与 120 篇故事元数据。"""
    import numpy as np

    d = np.load(str(NPZ), allow_pickle=True)
    ids = [str(s) for s in d["story_ids"]]
    words = [str(s) for s in d["story_words"]]
    n_tok = [int(x) for x in d["story_n_tokens"]]
    meta = {}
    for f in sorted(STORIES_DIR.glob("*.jsonl")):
        with f.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                o = json.loads(line)
                meta[o["story_id"]] = o
    missing = [i for i in ids if i not in meta]
    if missing:
        raise SystemExit(f"元数据缺失 {len(missing)} 篇，例：{missing[:3]}")
    return {
        "ids": ids,
        "words": words,
        "n_tok": n_tok,
        "topics": np.array([int(meta[i]["topic_index"]) for i in ids]),
        "bf16_story_vectors": np.asarray(d["story_vectors"], dtype="float64"),
        "word_list": [str(s) for s in d["words"]],
        "bf16_directions": np.asarray(d["directions"], dtype="float64"),
        "layer": int(np.asarray(d["layer"]).ravel()[0]),
        "token_start": int(np.asarray(d["token_start"]).ravel()[0]),
        "meta": meta,
    }


def prepare_tsv() -> dict:
    """用 tokenizer_qwen36 重新编码 120 篇故事并写 probe TSV。"""
    from transformers import AutoTokenizer

    ref = load_reference()
    tok = AutoTokenizer.from_pretrained(str(TOKENIZER_DIR))
    rows, lens, mismatches = [], [], []
    for sid, n_expected in zip(ref["ids"], ref["n_tok"]):
        text = str(ref["meta"][sid]["text"])
        ids = tok(text, add_special_tokens=False)["input_ids"]
        if len(ids) != n_expected:
            mismatches.append({"story_id": sid, "expected": n_expected, "actual": len(ids)})
        if len(ids) <= TOKEN_START:
            raise SystemExit(f"{sid} 只有 {len(ids)} token，<= token_start {TOKEN_START}")
        rows.append((sid, ids))
        lens.append(len(ids))
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    with TSV_PATH.open("w", encoding="utf-8", newline="\n") as fh:
        for sid, ids in rows:
            fh.write(sid + "\t" + ",".join(str(int(i)) for i in ids) + "\n")
    manifest = {
        "task": "T4e Q4 GGUF probe TSV",
        "n_probes": len(rows),
        "token_start": TOKEN_START,
        "tokens_min": min(lens),
        "tokens_max": max(lens),
        "tokens_mean": round(sum(lens) / len(lens), 3),
        "mismatch_vs_story_n_tokens": mismatches,
        "tokenizer": str(TOKENIZER_DIR),
        "tokenizer_encode": "raw text, add_special_tokens=False（与 extract_residuals.py 一致）",
        "tsv": str(TSV_PATH),
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"prepare_tsv: n={len(rows)} tokens={min(lens)}..{max(lens)} "
        f"mismatches={len(mismatches)} -> {TSV_PATH}")
    return manifest


def _decode(data: bytes) -> str:
    """WSL 输出可能是 UTF-16LE，也可能是 UTF-8。"""
    if b"\x00" in data[:200]:
        try:
            return data.decode("utf-16-le", errors="replace")
        except Exception:  # pragma: no cover
            pass
    return data.decode("utf-8", errors="replace")


def run_engine(timeout_s: int = 1800) -> dict:
    """WSL 调用 strata-q36 对 120 篇 probe 导出逐层残差。"""
    if not TSV_PATH.is_file():
        raise SystemExit(f"缺少 {TSV_PATH}，先运行 prepare")
    if DUMP_DIR.exists():
        shutil.rmtree(DUMP_DIR)
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    tsv_wsl = wsl_path(TSV_PATH)
    dump_wsl = wsl_path(DUMP_DIR)
    cmd = (
        f"cd {wsl_path(REPO)} && CUDA_VISIBLE_DEVICES=1 {ENGINE_WSL} "
        f"--native {MODEL_WSL} --max-context 2048 --prefill 256 --mtp 0 "
        f"--kv fp16 --expert-vram 8 --fixed-experts "
        f"--probe-file {tsv_wsl} --dump-residuals-dir {dump_wsl}"
    )
    argv = ["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", cmd]
    log("running strata-q36 probe dump (GPU1, 120 probes)...")
    started = time.time()
    proc = subprocess.run(argv, capture_output=True, timeout=timeout_s)
    elapsed = time.time() - started
    out = _decode(proc.stdout or b"")
    err = _decode(proc.stderr or b"")
    OUT_LOG.parent.mkdir(parents=True, exist_ok=True)
    OUT_LOG.write_text(
        f"# cmd: {cmd}\n# returncode={proc.returncode} elapsed_s={elapsed:.1f}\n"
        f"--- stdout ---\n{out}\n--- stderr ---\n{err}\n",
        encoding="utf-8",
    )
    bins = sorted(DUMP_DIR.glob("*.bin"))
    result = {
        "returncode": int(proc.returncode),
        "elapsed_s": round(elapsed, 1),
        "n_bin": len(bins),
        "stdout_tail": out[-500:],
        "stderr_tail": err[-500:],
        "command": cmd,
    }
    log(f"engine done: rc={proc.returncode} elapsed={elapsed:.1f}s bins={len(bins)}")
    if proc.returncode != 0 or len(bins) != 120:
        raise SystemExit(f"engine probe 失败或数量不符: rc={proc.returncode} bins={len(bins)}; "
                         f"详见 {OUT_LOG}")
    return result


def extract_vectors() -> dict:
    """读 120 份 dump，按 token_start=50 对后段求均值 → [N, L, D] story vectors。"""
    import numpy as np

    ref = load_reference()
    per_story = []
    tokens = []
    layers = None
    for sid in ref["ids"]:
        jp = DUMP_DIR / f"{sid}.json"
        bp = DUMP_DIR / f"{sid}.bin"
        if not jp.is_file() or not bp.is_file():
            raise SystemExit(f"缺少 dump: {sid}")
        meta = json.loads(jp.read_text(encoding="utf-8"))
        if meta.get("magic") != "cx-residual-dump":
            raise SystemExit(f"{sid}: magic 不符 {meta.get('magic')}")
        L = int(meta["num_layers"])
        T = int(meta["tokens"])
        D = int(meta["hidden"])
        if layers is None:
            layers = L
        elif L != layers:
            raise SystemExit(f"{sid}: num_layers={L} 与其他篇不一致（{layers}）")
        arr = np.memmap(str(bp), dtype="float32", mode="r", shape=(L, T, D))
        seg = np.asarray(arr[:, TOKEN_START:, :], dtype="float32").mean(axis=1)
        per_story.append(seg.astype("float32"))
        tokens.append(T)
        del arr, seg
    X = np.stack(per_story)  # [N, L, D]
    np.savez(
        VEC_OUT,
        story_ids=np.array(ref["ids"]),
        story_words=np.array(ref["words"]),
        layers=np.arange(layers),
        tokens=np.array(tokens),
        story_vectors=X,
        layer_index_note="index l = 第 l+1 个 decoder block 之后的残差（引擎 dump 布局）",
    )
    log(f"extract_vectors: shape={X.shape} -> {VEC_OUT}")
    return {"shape": list(X.shape), "tokens_min": int(min(tokens)), "tokens_max": int(max(tokens))}


def _directions_from_vectors(X, story_words, word_list):
    """与 T3/T4 同式：v_w = normalize(mu_word − mean_w mu_word)。"""
    import numpy as np

    mu_w = np.stack([X[story_words == w].mean(axis=0) for w in word_list])
    return unit(mu_w - mu_w.mean(axis=0, keepdims=True))


def _eval_12way(X, story_words, topics, word_list) -> dict:
    """5 折主题分组留出（与 T4 Round1 centered_cos 同协议）。"""
    import numpy as np

    n = X.shape[0]
    pred = np.empty(n, dtype=object)
    for t in np.unique(topics):
        train = topics != t
        test = topics == t
        Xtr, wtr = X[train], story_words[train]
        mu_w = np.stack([Xtr[wtr == w].mean(axis=0) for w in word_list])
        V = unit(mu_w - mu_w.mean(axis=0, keepdims=True))
        gm = Xtr.mean(axis=0)
        scores = unit(X[test] - gm) @ V.T
        for i, idx in enumerate(np.where(test)[0]):
            pred[idx] = word_list[int(np.argmax(scores[i]))]
    k = int(np.sum(pred == story_words))
    return {"accuracy": round(k / n, 4), "n_correct": k, "n": n}


def analyze() -> dict:
    """逐层方向余弦 + 最佳层 12 选 1 准确率。"""
    import numpy as np

    ref = load_reference()
    q = np.load(VEC_OUT, allow_pickle=False)
    q_ids = [str(x) for x in q["story_ids"]]
    if q_ids != ref["ids"]:
        raise SystemExit("Q4 向量 story_ids 顺序与 BF16 参考不一致")
    Xq = np.asarray(q["story_vectors"], dtype="float64")  # [N, L, D]
    story_words = np.array(ref["words"])
    topics = ref["topics"]
    word_list = ref["word_list"]
    Xb = ref["bf16_story_vectors"]  # [N, D]
    Vb = ref["bf16_directions"]  # [W, D]
    n_layers = Xq.shape[1]
    # BF16 参考重算 12 选 1（应与 0.4583 一致）
    bf16_acc = _eval_12way(Xb, story_words, topics, word_list)
    log(f"BF16 reference 12way centered acc={bf16_acc['accuracy']}")

    layers_stats = []
    per_word_by_layer = {}
    for l in range(n_layers):
        Xl = Xq[:, l, :]
        raw_cos = float(np.mean(np.sum(unit(Xl) * unit(Xb), axis=1)))
        Vq = _directions_from_vectors(Xl, story_words, word_list)
        cos_w = np.sum(unit(Vq) * unit(Vb), axis=1)
        per_word_by_layer[l] = {w: round(float(c), 4) for w, c in zip(word_list, cos_w)}
        layers_stats.append({
            "layer": l,
            "raw_story_cos_mean": round(raw_cos, 4),
            "direction_cos_mean": round(float(cos_w.mean()), 4),
            "direction_cos_min": round(float(cos_w.min()), 4),
            "direction_cos_max": round(float(cos_w.max()), 4),
        })
    best = max(layers_stats, key=lambda r: r["direction_cos_mean"])
    l_best = int(best["layer"])
    X_best = Xq[:, l_best, :]
    q_acc = _eval_12way(X_best, story_words, topics, word_list)

    # 逐层版 12 选 1 只对最佳层与引擎 layer 20 两个候选算，控制成本
    by_layer = {r["layer"]: r for r in layers_stats}
    layer20 = by_layer.get(20)
    result = {
        "task": "T4e 跨精度方向余弦（Qwen3.6 BF16 ↔ Q4 GGUF）",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "data": {
            "n_stories": len(ref["ids"]),
            "n_words": len(word_list),
            "n_topics": int(len(np.unique(topics))),
            "token_start": TOKEN_START,
            "bf16_source": str(NPZ),
            "bf16_hidden_states_index": ref["layer"],
            "q4_source": str(VEC_OUT),
            "dump_dir": str(DUMP_DIR),
            "engine_command": _read_engine_cmd(),
        },
        "layers": layers_stats,
        "best_layer": {
            "layer": l_best,
            **{k: best[k] for k in ("raw_story_cos_mean", "direction_cos_mean",
                                    "direction_cos_min", "direction_cos_max")},
            "per_word_direction_cos": per_word_by_layer[l_best],
            "accuracy_12way_centered": q_acc,
            "bf16_accuracy_12way_centered": bf16_acc,
        },
        "engine_layer20": {
            **layer20,
            "per_word_direction_cos": per_word_by_layer[20],
            "accuracy_12way_centered": _eval_12way(Xq[:, 20, :], story_words, topics, word_list),
            "bf16_direction_cos_mean_at_bf16_self": 1.0,
        },
        "layer_alignment_warning": (
            "实测最佳对齐层不是引擎 layer 20：HF hidden_states[20] 与引擎 dump layer 19 严格对齐"
            "（方向余弦 0.9986），而 T7 注入表用的引擎 layer 20 与 T3 方向的方向余弦只有 0.964。"
            "若后续要在引擎层 L 注入，需统一层约定：把注入改到引擎 layer 19，或按引擎 layer 20 "
            "重新提取 HF hidden_states[21] 方向并重做标定。"
        ),
        "index_mapping_note": (
            "引擎 dump 的 layer l 写的是第 l+1 个 block 之后的残差（l=0..39）；"
            "HF hidden_states[20] 对应第 20 个 block 之后，理论映射为引擎 l=19。"
            "若实测最匹配层不是 19，以数据为准并在报告中标注。"
        ),
        "per_word_direction_cos_by_layer": {
            str(l): per_word_by_layer[l] for l in range(n_layers)
        },
    }
    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_md(result)
    log(f"analyze done: best_layer={l_best} dir_cos={best['direction_cos_mean']} "
        f"raw_cos={best['raw_story_cos_mean']} q4_acc={q_acc['accuracy']} "
        f"bf16_acc={bf16_acc['accuracy']}")
    return result


def _read_engine_cmd() -> str:
    """从引擎日志读取启动命令（不存在则空串）。"""
    if not OUT_LOG.is_file():
        return ""
    for line in OUT_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("# cmd:"):
            return line[len("# cmd:"):].strip()
    return ""


def write_md(res: dict) -> None:
    """写可读 Markdown 报告。"""
    best = res["best_layer"]
    e20 = res["engine_layer20"]
    lines = [
        "# T4e 跨精度方向余弦：Qwen3.6 BF16 ↔ UD-Q4_K_XL GGUF",
        "",
        f"- 生成时间：{res['generated_at']}",
        f"- 数据：{res['data']['n_stories']} 篇故事级残差（12 词 × 5 主题 × 2 篇），token_start=50",
        f"- BF16 参考：`{res['data']['bf16_source']}`（HF hidden_states[{res['data']['bf16_hidden_states_index']}]）",
        f"- Q4 取证：`{res['data']['dump_dir']}`（`strata-q36 --probe-file/--dump-residuals-dir --fixed-experts`）",
        "",
        "## 1. 核心回答",
        "",
        f"- **最佳对齐层（按 12 词方向余弦均值）**：引擎 dump layer **{best['layer']}**，"
        f"方向余弦均值 **{best['direction_cos_mean']}**（min {best['direction_cos_min']} / max {best['direction_cos_max']}），"
        f"逐篇 raw 余弦均值 {best['raw_story_cos_mean']}。",
        f"- 该层 12 选 1 留出准确率：Q4 = {best['accuracy_12way_centered']['accuracy']} vs BF16 = "
        f"{best['bf16_accuracy_12way_centered']['accuracy']}。",
        f"- 引擎 layer 20（T7 注入表所用编号）：方向余弦均值 {e20['direction_cos_mean']}、raw 余弦均值 {e20['raw_story_cos_mean']}、"
        f"12 选 1 准确率 {e20['accuracy_12way_centered']['accuracy']}。",
        f"- **层索引警告**：{res['layer_alignment_warning']}",
        "",
        "## 2. 逐层方向余弦（layer 17–22 与最佳层）",
        "",
        "| layer | 逐篇 raw 余弦 | 方向余弦均值 | 方向余弦 min | 方向余弦 max |",
        "|---|---|---|---|---|",
    ]
    sel = sorted({15, 16, 17, 18, 19, 20, 21, 22, best["layer"], 25, 30, 35})
    for r in res["layers"]:
        if r["layer"] in sel:
            lines.append(f"| {r['layer']} | {r['raw_story_cos_mean']} | {r['direction_cos_mean']} | "
                         f"{r['direction_cos_min']} | {r['direction_cos_max']} |")
    lines += [
        "",
        "## 3. 最佳层逐词方向余弦",
        "",
        "| 词 | 方向余弦 |",
        "|---|---|",
    ]
    for w, c in best["per_word_direction_cos"].items():
        lines.append(f"| {w} | {c} |")
    lines += [
        "",
        "## 4. 索引与边界说明",
        "",
        "- " + res["index_mapping_note"],
        "- 本结果只覆盖「同模型（Qwen3.6）跨量化精度」；「Qwen3.6 → Qwen4 W4A16 FP16」的跨模型迁移需等 Qwen4 权重/残差导出能力就绪后另测。",
        "- 本轮为 120 篇、12 词、5 主题小样本；方向余弦是硬前置的量化证据，不等价于注入效果。",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")


def update_change_doc(res: dict) -> None:
    """把 T4e 结果回填到变更文档（状态/结果/交接）。"""
    path = REPO / ".trae" / "documents" / "20261218_模块0_动机v2_T4e跨精度方向余弦.md"
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    best = res["best_layer"]
    text = text.replace('status: "分析中"', 'status: "已完成"')
    text = text.replace(
        "### 交接状态\n\n`分析中`；GPU1 待用；尚未运行引擎 probe。",
        "### 交接状态\n\n" + (
            f"已完成：120 篇 Q4 probe dump 成功；最佳对齐层 {best['layer']}，"
            f"12 词方向余弦均值 {best['direction_cos_mean']}（min {best['direction_cos_min']}），"
            f"12 选 1 Q4 {best['accuracy_12way_centered']['accuracy']} vs BF16 "
            f"{best['bf16_accuracy_12way_centered']['accuracy']}。"
        ),
    )
    text = text.replace(
        "### 最终结果\n\n待填（目标：120 篇 probe dump 成功 + 逐层余弦表 + 最佳层准确率）。",
        "### 最终结果\n\n"
        f"见 `data/reports/motivation_v2/t4e_cross_precision.md`：最佳层 {best['layer']}，"
        f"方向余弦均值 {best['direction_cos_mean']}（min {best['direction_cos_min']} / max {best['direction_cos_max']}），"
        f"引擎 layer 20 方向余弦均值 {res['engine_layer20']['direction_cos_mean']}；"
        f"Q4 12 选 1 {best['accuracy_12way_centered']['accuracy']} vs BF16 "
        f"{best['bf16_accuracy_12way_centered']['accuracy']}。",
    )
    path.write_text(text, encoding="utf-8")


def main() -> None:
    """入口：prepare / run / analyze / all。"""
    ap = argparse.ArgumentParser(description="T4e 跨精度方向余弦（BF16 ↔ Q4 GGUF）")
    ap.add_argument("--mode", choices=["prepare", "run", "analyze", "all"], default="all")
    ap.add_argument("--timeout-s", type=int, default=1800)
    args = ap.parse_args()
    if args.mode in ("prepare", "all"):
        prepare_tsv()
    if args.mode in ("run", "all"):
        run_engine(args.timeout_s)
        extract_vectors()
    if args.mode in ("analyze", "all"):
        res = analyze()
        update_change_doc(res)


if __name__ == "__main__":
    main()
