#!/usr/bin/env python3
"""W4A16 vLLM 残差捕获 + 重标定 + vLLM 方向表（vllm-steer-injection T3/T4）。

在 WSL 内用 `/opt/vv/bin/python` 运行：
  capture : 以 `probes_qwen36/probes.tsv` 124 条 token ids 跑 offline LLM（max_tokens=1）,
            由 `vllm_steer_hook` 捕获 layers 9/14/19/24/29 的预填尾 16 token combined hidden,
            写 `<out>/dump/<req>.npz` 与 `<out>/capture_manifest.json`；
  stats   : 按 `tools/calibrate_from_residuals.py` 同口径计算逐层 assistant_axis / p_bar / sigma / h_norm,
            写 `<out>/calib.json` + `<out>/axis.json`（含 vs GGUF 诊断）；
  table   : 生成 vLLM 表 `option4/steer_vectors_loadable_full106_contrast_multi_vllm_w4a16.json`
            （directions 原样、5 层 axis 重标定；status/test_only/warning 保持原值）。

用法：
  /opt/vv/bin/python vllm_steer_calibrate.py --mode all
  /opt/vv/bin/python vllm_steer_calibrate.py --mode capture --limit-probes 2   # smoke
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
GEN = ROOT / "data" / "generated" / "emotion171"
DEFAULT_OUT = GEN / "vllm_w4a16_calib"
PROBES_TSV = ROOT / "data" / "generated" / "probes_qwen36" / "probes.tsv"
BASE_TABLE = GEN / "option4" / "steer_vectors_loadable_full106_contrast_multi.json"
GGUF_CALIB = ROOT / "data" / "generated" / "calib_qwen36" / "calib.json"
LAYERS = (9, 14, 19, 24, 29)
TAIL = 16
GROUP_BY_LAYER = {9: "GDN", 14: "GDN", 19: "QSA", 24: "GDN", 29: "GDN"}
DEFAULT_MODEL = "/root/models/Qwen3.6-35B-A3B-W4A16"
DEFAULT_TOKENIZER = "/mnt/c/CX-S/data/models/tokenizer_qwen36"
_RID_SUFFIX = re.compile(r"^(.*)-[0-9a-f]{8}$")

T0 = time.time()


def log(msg: str) -> None:
    """带时间戳/耗时的日志。"""
    print(f"[{time.strftime('%H:%M:%S')}] [INFO] {msg} ({time.time() - T0:.1f}s)", flush=True)


def err(msg: str) -> None:
    """错误日志（stderr）。"""
    print(f"[{time.strftime('%H:%M:%S')}] [ERROR] {msg} ({time.time() - T0:.1f}s)", file=sys.stderr, flush=True)


def sha256_file(p: Path) -> str:
    """文件 sha256。"""
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def norm_rid(rid: str) -> str:
    """去掉 vLLM 内部 8 位 hex 后缀（同 w4a16_extract._norm_rid）。"""
    m = _RID_SUFFIX.match(str(rid))
    return m.group(1) if m else str(rid)


def safe_name(rid: str) -> str:
    """文件名安全化（与插件 _safe_name 一致）。"""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", rid) or "req"


def read_probes() -> list[tuple[str, list[int]]]:
    """读取 probes.tsv（name -> token ids，保持文件顺序）。"""
    out: list[tuple[str, list[int]]] = []
    for line in PROBES_TSV.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        name, ids = line.split("\t")
        out.append((name.strip(), [int(x) for x in ids.split(",") if x]))
    return out


def _vllm_kwargs(args: argparse.Namespace) -> dict:
    """offline LLM 构造参数（REQ-6 固化）。"""
    return {
        "model": args.model,
        "tokenizer": args.tokenizer,
        "tensor_parallel_size": args.tp,
        "dtype": "auto",
        "max_model_len": 2048,
        "gpu_memory_utilization": args.gpu_util,
        "enforce_eager": True,
        "trust_remote_code": True,
        "language_model_only": True,
        "kv_cache_dtype": args.kv_dtype,
        "max_num_seqs": 256,
        "max_num_batched_tokens": 8192,
        "enable_prefix_caching": False,
        "disable_log_stats": True,
        "seed": 0,
    }


def _read_speculative_config(llm) -> object:
    """尽力读取引擎实际 speculative_config（读不到返回字符串 'unreadable: ...'）。"""
    cands = [
        lambda: llm.llm_engine.vllm_config.speculative_config,
        lambda: llm.llm_engine.engine_core.engine_core.vllm_config.speculative_config,
        lambda: llm.vllm_config.speculative_config,
    ]
    for fn in cands:
        try:
            v = fn()
            return None if v is None else repr(v)
        except Exception:  # noqa: BLE001
            continue
    return "unreadable"


def run_capture(args: argparse.Namespace, out_dir: Path) -> Path:
    """T3：124 probes 残差捕获（写 dump npz + capture_manifest.json）。"""
    probes = read_probes()
    if args.limit_probes > 0:
        probes = probes[: args.limit_probes]
    dump_dir = out_dir / "dump"
    state_dir = out_dir / "state"
    if args.clean and dump_dir.is_dir():
        for f in dump_dir.glob("*.npz"):
            f.unlink()
    dump_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    # 环境变量必须在 import vllm 之前设置（spawn 子进程继承）
    os.environ["CXS_STEER_CAPTURE_DIR"] = str(dump_dir)
    os.environ["CXS_STEER_CAPTURE_LAYERS"] = ",".join(str(x) for x in LAYERS)
    os.environ["CXS_STEER_STATE_DIR"] = str(state_dir)
    for k in ("CXS_STEER_SPEC", "CXS_STEER_AUDIT_DIR", "CXS_STEER_DIAG"):
        os.environ.pop(k, None)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("VLLM_USE_FLASHINFER_SAMPLER", "0")

    from vllm import LLM, SamplingParams

    kw = _vllm_kwargs(args)
    log(f"building LLM: model={kw['model']} tp={kw['tensor_parallel_size']} kv={kw['kv_cache_dtype']} enforce_eager=True")
    t_load = time.time()
    llm = LLM(**kw)
    load_s = time.time() - t_load
    spec_cfg = _read_speculative_config(llm)
    log(f"LLM ready in {load_s:.1f}s; speculative_config={spec_cfg}")
    if spec_cfg is not None and spec_cfg != "None":
        err(f"speculative_config is not None: {spec_cfg!r}（REQ-8 硬规则：须禁用后复验）")

    prompts = [{"prompt_token_ids": ids} for _, ids in probes]
    sp = SamplingParams(max_tokens=1, temperature=0.0, ignore_eos=True)
    t_g = time.time()
    outputs = llm.generate(prompts, sp, use_tqdm=False)
    gen_s = time.time() - t_g
    log(f"generate done: {len(outputs)} outputs in {gen_s:.1f}s")

    recs = []
    missing = []
    bad = []
    for i, (name, ids) in enumerate(probes):
        out = outputs[i]
        rid = str(out.request_id)
        key = norm_rid(rid)
        cands = [dump_dir / f"{safe_name(key)}.npz", dump_dir / f"{safe_name(rid)}.npz"]
        path = next((p for p in cands if p.is_file()), None)
        if path is None:
            missing.append({"name": name, "req_id": rid})
            recs.append({"name": name, "req_id": rid, "file": None, "ok": False})
            continue
        z = np.load(path, allow_pickle=False)
        plen = int(z["prefill_len"][0]) if "prefill_len" in z else None
        take = int(z["take"][0]) if "take" in z else None
        expect_take = min(TAIL, len(ids))
        shapes = {f"L{L}": list(z[f"L{L}"].shape) if f"L{L}" in z else None for L in LAYERS}
        ok = plen == len(ids) and take == expect_take and all(shapes[f"L{L}"] and shapes[f"L{L}"][0] == expect_take for L in LAYERS)
        if not ok:
            bad.append({"name": name, "req_id": rid, "prefill_len": plen, "expect_len": len(ids),
                        "take": take, "expect_take": expect_take, "shapes": shapes})
        recs.append({"name": name, "req_id": rid, "file": str(path.name), "prefill_len": plen,
                     "take": take, "shapes": shapes, "ok": ok})
    manifest = {
        "task": "vllm W4A16 残差捕获（vllm-steer-injection T3）",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "model": kw["model"], "tokenizer": kw["tokenizer"], "tp": kw["tensor_parallel_size"],
        "kv_cache_dtype": kw["kv_cache_dtype"], "enforce_eager": True,
        "llm_kwargs": {k: v for k, v in kw.items() if k != "tokenizer"},
        "speculative_config": spec_cfg,
        "probes_tsv": str(PROBES_TSV), "probes_sha256": sha256_file(PROBES_TSV),
        "layers": list(LAYERS), "tail": TAIL,
        "n_probes": len(probes), "n_captured": sum(1 for r in recs if r["ok"]),
        "n_missing": len(missing), "missing": missing, "bad": bad,
        "load_s": round(load_s, 1), "generate_s": round(gen_s, 1),
        "records": recs,
    }
    man_path = out_dir / "capture_manifest.json"
    man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if args.limit_probes > 0:
        log(f"smoke capture: captured={manifest['n_captured']}/{len(probes)} missing={len(missing)} bad={len(bad)}")
        if bad:
            err(f"bad capture entries: {bad[:3]}")
    else:
        log(f"capture: captured={manifest['n_captured']}/{len(probes)} missing={len(missing)} bad={len(bad)}")
    return man_path


def _load_dumps(out_dir: Path, man: dict) -> dict[str, dict[int, np.ndarray]]:
    """读回每 probe 的 tail 残差 `{name: {layer: [take, D] float32}}`。"""
    dump_dir = out_dir / "dump"
    dumps: dict[str, dict[int, np.ndarray]] = {}
    for rec in man["records"]:
        if not rec.get("file"):
            continue
        z = np.load(dump_dir / rec["file"], allow_pickle=False)
        dumps[rec["name"]] = {L: np.asarray(z[f"L{L}"], dtype=np.float64) for L in LAYERS}
    return dumps


def run_stats(args: argparse.Namespace, out_dir: Path) -> Path:
    """T4：按 calibrate_from_residuals 同口径计算 axis / p_bar / sigma / h_norm + vs GGUF 诊断。"""
    man = json.loads((out_dir / "capture_manifest.json").read_text(encoding="utf-8"))
    dumps = _load_dumps(out_dir, man)
    names = sorted(dumps)
    pos = [n for n in names if n.startswith("axis_p_")]
    neg = [n for n in names if n.startswith("axis_n_")]
    if not pos or not neg:
        raise SystemExit(f"axis_p/axis_n 组为空：p={len(pos)} n={len(neg)}")
    gguf = json.loads(GGUF_CALIB.read_text(encoding="utf-8"))["layers"]
    base_table = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    axis_doc: dict[str, list[float]] = {}
    layers_doc: dict[str, dict] = {}
    diagnostics: dict[str, dict] = {}
    for L in LAYERS:
        mean_p = np.mean([dumps[n][L].mean(axis=0) for n in pos], axis=0)
        mean_n = np.mean([dumps[n][L].mean(axis=0) for n in neg], axis=0)
        delta = mean_p - mean_n
        norm = float(np.linalg.norm(delta))
        axis = delta / max(norm, 1e-12)
        rows = np.concatenate([dumps[n][L] for n in names], axis=0)  # [Σtake, D]
        proj = rows @ axis
        p_bar = float(proj.mean())
        sigma = float(proj.std(ddof=0))
        h_norm = float(np.linalg.norm(rows, axis=1).mean())
        axis_doc[str(L)] = [float(x) for x in axis]
        layers_doc[str(L)] = {
            "p_bar": p_bar, "sigma": sigma, "h_norm": h_norm,
            "layer_group": GROUP_BY_LAYER[L],
            "axis_norm": float(np.linalg.norm(axis)),
            "c_boundary": float(3.0 * sigma / h_norm),
            "alpha_over_sigma_at_c0.31": float(0.31 * h_norm / sigma),
            "n_tail_rows": int(rows.shape[0]),
        }
        g = gguf[str(L)]
        g_axis = np.asarray(base_table["assistant_axis"][str(L)], dtype=np.float64)
        cos = float(np.dot(axis, g_axis) / (np.linalg.norm(axis) * np.linalg.norm(g_axis)))
        diagnostics[str(L)] = {
            "gguf_p_bar": g["p_bar"], "gguf_sigma": g["sigma"], "gguf_h_norm": g["h_norm"],
            "ratio_h_norm": h_norm / g["h_norm"], "ratio_sigma": sigma / g["sigma"],
            "delta_p_bar": p_bar - g["p_bar"], "axis_cos_vs_gguf": cos,
        }
    calib = {
        "schema_version": 1,
        "model_key": "qwen3.6-35b-a3b",
        "model": man["model"],
        "generator": "vllm-0.34.0 + vllm_steer_hook",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source": "vLLM W4A16 residual capture: 124 probes (probes_qwen36/probes.tsv), tail=16",
        "probes_tsv_sha256": man["probes_sha256"],
        "capture_manifest_sha256": sha256_file(out_dir / "capture_manifest.json"),
        "definitions": {
            "assistant_axis": "unit(mean(axis_p tail-mean) - mean(axis_n tail-mean))",
            "p_bar": "mean(⟨h, axis⟩) over all 124 probes tail tokens",
            "sigma": "std(⟨h, axis⟩, ddof=0) over all 124 probes tail tokens",
            "h_norm": "mean(‖h‖) over all 124 probes tail tokens",
            "reuse_of": "tools/calibrate_from_residuals.py",
        },
        "layers": layers_doc,
        "diagnostics_vs_gguf": diagnostics,
        "n_probes": len(names), "n_pos": len(pos), "n_neg": len(neg),
    }
    (out_dir / "axis.json").write_text(
        json.dumps({"model": man["model"], "layers": axis_doc}, ensure_ascii=False) + "\n", encoding="utf-8")
    (out_dir / "calib.json").write_text(
        json.dumps(calib, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for L in LAYERS:
        ld, dg = layers_doc[str(L)], diagnostics[str(L)]
        log(f"L{L}: h_norm={ld['h_norm']:.4f} p_bar={ld['p_bar']:+.4f} sigma={ld['sigma']:.4f} "
            f"c_boundary={ld['c_boundary']:.4f} alpha/sigma@0.31={ld['alpha_over_sigma_at_c0.31']:.3f} "
            f"axis_cos_gguf={dg['axis_cos_vs_gguf']:.4f}")
    exceeded = [L for L in LAYERS if layers_doc[str(L)]["alpha_over_sigma_at_c0.31"] >= 3.0]
    if exceeded:
        err(f"c=0.31 触 clamp 超限层：{exceeded}（REQ-7 须 L3 上报，不得静默）")
    return out_dir / "calib.json"


def run_table(args: argparse.Namespace, out_dir: Path) -> Path:
    """T4：生成 vLLM 方向表（directions 原样 + W4A16 assistant_axis）。"""
    calib_path = out_dir / "calib.json"
    axis_doc = json.loads((out_dir / "axis.json").read_text(encoding="utf-8"))
    base_sha = sha256_file(BASE_TABLE)
    base = json.loads(BASE_TABLE.read_text(encoding="utf-8"))
    doc = json.loads(BASE_TABLE.read_text(encoding="utf-8"))  # 独立副本
    for L in LAYERS:
        doc["assistant_axis"][str(L)] = axis_doc["layers"][str(L)]
    doc["recalibration"] = "vllm_w4a16"
    doc["base_table"] = BASE_TABLE.name
    doc["base_table_sha256"] = base_sha
    doc["calib_path"] = str(calib_path.relative_to(ROOT)).replace("\\", "/")
    doc["calib_sha256"] = sha256_file(calib_path)
    doc["recalibration_note"] = (
        "directions 与 full106 multi 基表逐值一致（HF native-bf16 对比残差来源，未在 W4A16 重提取）；"
        "仅 layers 9/14/19/24/29 的 assistant_axis 替换为 W4A16 vLLM 重标定轴，其余层保留基表轴（未使用）。"
    )
    same_dirs = doc["directions"] == base["directions"]
    canon = lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    dirs_sha_base = hashlib.sha256(canon(base["directions"]).encode("utf-8")).hexdigest()
    dirs_sha_new = hashlib.sha256(canon(doc["directions"]).encode("utf-8")).hexdigest()
    out_path = GEN / "option4" / "steer_vectors_loadable_full106_contrast_multi_vllm_w4a16.json"
    out_path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    build = {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "out_path": str(out_path.relative_to(ROOT)).replace("\\", "/"),
        "out_sha256": sha256_file(out_path), "out_bytes": out_path.stat().st_size,
        "base_table_sha256": base_sha,
        "directions_equal": same_dirs, "directions_sha256_base": dirs_sha_base,
        "directions_sha256_new": dirs_sha_new,
        "status_kept": doc.get("status"), "test_only_kept": doc.get("test_only"),
        "calib_sha256": doc["calib_sha256"],
    }
    (out_dir / "table_build.json").write_text(json.dumps(build, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"vLLM table: {out_path.name} bytes={build['out_bytes']} sha={build['out_sha256'][:16]} "
        f"directions_equal={same_dirs} status={build['status_kept']}")
    if not same_dirs:
        err("directions 与基表不一致（不应发生）")
    return out_path


def main() -> None:
    """CLI 入口。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["capture", "stats", "table", "all"], default="all")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--tokenizer", default=DEFAULT_TOKENIZER)
    ap.add_argument("--tp", type=int, default=2)
    ap.add_argument("--gpu-util", type=float, default=0.90)
    ap.add_argument("--kv-dtype", default="nvfp4")
    ap.add_argument("--limit-probes", type=int, default=0)
    ap.add_argument("--clean", action="store_true")
    args = ap.parse_args()
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.mode in ("capture", "all"):
        run_capture(args, out_dir)
    if args.mode in ("stats", "all") and args.limit_probes == 0:
        run_stats(args, out_dir)
    if args.mode in ("table", "all") and args.limit_probes == 0:
        run_table(args, out_dir)
    log("done")


if __name__ == "__main__":
    main()
