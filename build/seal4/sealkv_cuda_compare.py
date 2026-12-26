#!/usr/bin/env python3
"""SealKV K4V4 CUDA <-> Python 参考交叉校验（T3）。

流程：
  1) 生成固定 CUDA 测试向量到 build/seal4/cuda_vectors/（真实 KV 块 p05/p06、合成高斯 golden、随机合成、小 n_tokens=3 边界），
     写 cases.txt（WSL 路径）与 cases_meta.json；
  2) 通过 WSL 运行 build/seal4/run_sealkv_cuda.sh all（独立 nvcc 编译 + GPU1 单测，日志落
     data/reports/seal4/sealkv_cuda_build.log / sealkv_cuda_test.log）；
  3) 读取 CUDA 输出（codes/scale/mean/dec fp16）与 build/seal4/sealkv_ref.py 同输入参考结果逐项对比，
     记录 codes/scale/mean 逐字节一致率、decoded fp16 逐位一致率、float32 最大差 / 均值差、重建 MSE/cosine；
  4) 写 data/reports/seal4/sealkv_cuda_compare.json。
"""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import sealkv_ref as S  # noqa: E402
import metrics as M  # noqa: E402

VEC_DIR = HERE / "cuda_vectors"
OUT_DIR = VEC_DIR / "out"
REPORT_DIR = ROOT / "data" / "reports" / "seal4"
COMPARE_JSON = REPORT_DIR / "sealkv_cuda_compare.json"
BUILD_LOG = REPORT_DIR / "sealkv_cuda_build.log"
TEST_LOG = REPORT_DIR / "sealkv_cuda_test.log"

TOLERANCE = {
    "codes_exact_byte_rate_min": 0.999,
    "scale_exact_rate_min": 0.999,
    "mean_exact_rate_min": 0.999,
    "decoded_fp16_exact_rate_min": 0.999,
    "decoded_vs_ref_f32_max_abs_diff_max": 0.05,
    "decoded_vs_ref_fp16_max_abs_diff_max": 0.002,
    "recon_cosine_delta_max": 0.002,
    "recon_mse_rel_delta_max": 0.05,
}
NOTE_TOLERANCE = (
    "CUDA standalone test is compiled with --fmad=false and float32 operation order mirroring sealkv_ref.py; "
    "CUDA decode writes FP16 scratch while Python decode returns float32, so decoded_fp16 is compared against "
    "float16(python decoded). codes/scale/mean byte-exactness is reported separately; tolerances bound the "
    "residual float32 rounding / tie-breaking differences (and FP16 output rounding)."
)


def sha256_file(p: Path) -> str:
    """文件 sha256。"""
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def to_wsl(p: Path) -> str:
    """Windows 绝对路径 -> WSL /mnt/<drive>/... 路径。"""
    s = p.resolve().as_posix()
    if len(s) >= 2 and s[1] == ":":
        return f"/mnt/{s[0].lower()}{s[2:]}"
    return s


def write_vec(name: str, arr_f16: np.ndarray, cases: list) -> None:
    """写 fp16 小端向量文件并记录 case。"""
    arr_f16 = np.asarray(arr_f16, dtype="<f2")
    p = VEC_DIR / f"{name}.bin"
    p.write_bytes(arr_f16.tobytes())
    cases.append({"name": name, "file": p, "n_tokens": int(arr_f16.shape[0]), "n_kv_heads": int(arr_f16.shape[1])})


def prepare_vectors() -> list:
    """生成固定测试向量（真实 KV 块 + golden + 合成 + 边界）。"""
    VEC_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cases = []

    # 真实 KV 块：p05 layer3 K tokens [16,144)；p06 layer15 V tokens [16,144)
    d5 = S.DUMP_ROOT / "p05_zh_river_long"
    k5 = np.fromfile(d5 / "k_layer3.bin", dtype="<f2").reshape(337, 2, 256)[16:144]
    write_vec("real_p05_l3_k", k5, cases)
    d6 = S.DUMP_ROOT / "p06_en_recipe_long"
    v6 = np.fromfile(d6 / "v_layer15.bin", dtype="<f2").reshape(355, 2, 256)[16:144]
    write_vec("real_p06_l15_v", v6, cases)

    # 合成标准正态 golden（f32 -> fp16 RNE）
    gk = np.load(S.GOLDEN_DIR / "gauss_k_f32.npy")[0].astype(np.float32)
    write_vec("gauss_L0_k_f16", gk.astype(np.float16), cases)
    gv = np.load(S.GOLDEN_DIR / "gauss_v_f32.npy")[1].astype(np.float32)
    write_vec("gauss_L1_v_f16", gv.astype(np.float16), cases)

    # 随机合成
    rng = np.random.default_rng(20261220)
    synth = (rng.standard_normal((128, 2, 256), dtype=np.float32) * 0.25).astype(np.float16)
    write_vec("synth_rand_f16", synth, cases)
    # 小 n_tokens 边界（kernel 通用性）
    rng2 = np.random.default_rng(20261221)
    small = (rng2.standard_normal((3, 2, 256), dtype=np.float32) * 0.5).astype(np.float16)
    write_vec("small_n3_f16", small, cases)

    lines = ["# name file n_tokens n_kv_heads"]
    for c in cases:
        lines.append(f"{c['name']} {to_wsl(c['file'])} {c['n_tokens']} {c['n_kv_heads']}")
    (VEC_DIR / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta = {
        "schema": "seal4.sealkv_cuda_vectors/1",
        "cases": [
            {"name": c["name"], "n_tokens": c["n_tokens"], "n_kv_heads": c["n_kv_heads"],
             "file": str(c["file"].relative_to(ROOT)).replace("\\", "/"),
             "sha256": sha256_file(c["file"]), "bytes": c["file"].stat().st_size}
            for c in cases
        ],
    }
    (VEC_DIR / "cases_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return cases


def run_wsl_build_test() -> dict:
    """在 WSL 中编译并运行 CUDA 单测（GPU1）。"""
    cmd = "cd /mnt/c/CX-S && bash build/seal4/run_sealkv_cuda.sh all"
    t0 = __import__("time").time()
    proc = subprocess.run(["wsl.exe", "-d", "Ubuntu-24.04", "--", "bash", "-lc", cmd],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    elapsed = __import__("time").time() - t0
    return {
        "command": f'wsl.exe -d Ubuntu-24.04 -- bash -lc "{cmd}"',
        "returncode": int(proc.returncode),
        "elapsed_s": round(elapsed, 2),
        "stdout_tail": "\n".join((proc.stdout or "").splitlines()[-12:]),
        "stderr_tail": "\n".join((proc.stderr or "").splitlines()[-6:]),
        "build_log": str(BUILD_LOG.relative_to(ROOT)).replace("\\", "/"),
        "build_log_sha256": sha256_file(BUILD_LOG) if BUILD_LOG.is_file() else None,
        "test_log": str(TEST_LOG.relative_to(ROOT)).replace("\\", "/"),
        "test_log_sha256": sha256_file(TEST_LOG) if TEST_LOG.is_file() else None,
    }


def compare_case(c: dict, table: np.ndarray) -> dict:
    """单 case：CUDA 输出 vs Python 参考。"""
    name = c["name"]
    n_tokens, n_kv_heads = c["n_tokens"], c["n_kv_heads"]
    x = np.fromfile(c["file"], dtype="<f2").reshape(n_tokens, n_kv_heads, 256).astype(np.float32)
    enc = S.encode_block(x, table)
    ref_dec = S.decode_block(enc["codes"], enc["scale_fp16"], enc["mean_fp16"], table)
    out = OUT_DIR
    codes = np.fromfile(out / f"{name}_codes.bin", dtype=np.uint8)
    scale_b = np.fromfile(out / f"{name}_scale.bin", dtype="<u2")
    mean_b = np.fromfile(out / f"{name}_mean.bin", dtype="<u2")
    dec_b = np.fromfile(out / f"{name}_dec.bin", dtype="<u2")
    exp_codes = enc["codes"].astype(np.uint8).ravel()
    exp_scale_b = enc["scale_fp16"].astype("<f2").view("<u2").ravel()
    exp_mean_b = enc["mean_fp16"].astype("<f2").view("<u2").ravel()
    if codes.size != exp_codes.size or scale_b.size != exp_scale_b.size or mean_b.size != exp_mean_b.size \
            or dec_b.size != n_tokens * n_kv_heads * 256:
        raise ValueError(f"output size mismatch in case {name}: codes {codes.size}/{exp_codes.size} "
                         f"scale {scale_b.size}/{exp_scale_b.size} mean {mean_b.size}/{exp_mean_b.size} "
                         f"dec {dec_b.size}/{n_tokens * n_kv_heads * 256}")
    codes_eq = codes == exp_codes
    scale_eq = scale_b == exp_scale_b
    mean_eq = mean_b == exp_mean_b
    cuda_dec = dec_b.view("<f2").astype(np.float32).reshape(n_tokens, n_kv_heads, 256)
    ref_dec_f16 = ref_dec.astype(np.float16)
    dec_bits_eq = dec_b.reshape(n_tokens, n_kv_heads, 256) == ref_dec_f16.view("<u2")
    diff_f32 = cuda_dec.astype(np.float64) - ref_dec.astype(np.float64)
    diff_vs_f16 = cuda_dec.astype(np.float64) - ref_dec_f16.astype(np.float32).astype(np.float64)
    mse_ref = float(np.mean((x.astype(np.float64) - ref_dec.astype(np.float64)) ** 2))
    mse_cuda = float(np.mean((x.astype(np.float64) - cuda_dec.astype(np.float64)) ** 2))
    cos_ref = M.reconstruction_metrics(x, ref_dec)["cosine"]
    cos_cuda = M.reconstruction_metrics(x, cuda_dec)["cosine"]
    # 逐字节一致率（codes 以字节计；如字节不等则 nibble 一致率也给出）
    exp_branches = np.empty((exp_codes.size * 2,), dtype=np.uint8)
    cuda_branches = np.empty((codes.size * 2,), dtype=np.uint8)
    exp_branches[0::2] = exp_codes & 15
    exp_branches[1::2] = exp_codes >> 4
    cuda_branches[0::2] = codes & 15
    cuda_branches[1::2] = codes >> 4
    res = {
        "name": name,
        "n_tokens": n_tokens,
        "n_kv_heads": n_kv_heads,
        "weights": {"n_values": int(x.size), "input_sha256": sha256_file(c["file"])},
        "codes": {
            "bytes": int(codes.size),
            "exact_byte_match_rate": float(np.mean(codes_eq)),
            "exact_branch_match_rate": float(np.mean(exp_branches == cuda_branches)),
            "mismatched_bytes": int(np.sum(~codes_eq)),
            "exact_all": bool(np.all(codes_eq)),
        },
        "scale_fp16": {
            "n": int(scale_b.size),
            "exact_bits_match_rate": float(np.mean(scale_eq)),
            "mismatched": int(np.sum(~scale_eq)),
        },
        "mean_fp16": {
            "n": int(mean_b.size),
            "exact_bits_match_rate": float(np.mean(mean_eq)),
            "mismatched": int(np.sum(~mean_eq)),
        },
        "decoded": {
            "fp16_bits_exact_match_rate": float(np.mean(dec_bits_eq)),
            "mismatched_fp16_values": int(np.sum(~dec_bits_eq)),
            "vs_ref_f32_max_abs_diff": float(np.max(np.abs(diff_f32))),
            "vs_ref_f32_mean_abs_diff": float(np.mean(np.abs(diff_f32))),
            "vs_ref_fp16_max_abs_diff": float(np.max(np.abs(diff_vs_f16))),
            "vs_ref_fp16_mean_abs_diff": float(np.mean(np.abs(diff_vs_f16))),
            "cuda_finite": bool(np.all(np.isfinite(cuda_dec))),
            "dec_fnv_print": None,
        },
        "recon": {
            "python_ref": {"mse": mse_ref, "cosine": cos_ref},
            "cuda": {"mse": mse_cuda, "cosine": cos_cuda},
            "mse_rel_delta": float(abs(mse_cuda - mse_ref) / max(mse_ref, 1e-30)),
            "cosine_delta": float(abs(cos_cuda - cos_ref)),
        },
    }
    # 容差判定
    ok = (
        res["codes"]["exact_byte_match_rate"] >= TOLERANCE["codes_exact_byte_rate_min"]
        and res["scale_fp16"]["exact_bits_match_rate"] >= TOLERANCE["scale_exact_rate_min"]
        and res["mean_fp16"]["exact_bits_match_rate"] >= TOLERANCE["mean_exact_rate_min"]
        and res["decoded"]["fp16_bits_exact_match_rate"] >= TOLERANCE["decoded_fp16_exact_rate_min"]
        and res["decoded"]["vs_ref_f32_max_abs_diff"] <= TOLERANCE["decoded_vs_ref_f32_max_abs_diff_max"]
        and res["decoded"]["vs_ref_fp16_max_abs_diff"] <= TOLERANCE["decoded_vs_ref_fp16_max_abs_diff_max"]
        and res["recon"]["cosine_delta"] <= TOLERANCE["recon_cosine_delta_max"]
        and res["recon"]["mse_rel_delta"] <= TOLERANCE["recon_mse_rel_delta_max"]
        and res["decoded"]["cuda_finite"]
    )
    res["pass"] = bool(ok)
    return res


def main() -> int:
    """入口：准备向量 -> WSL 编译/运行 -> 对比 -> 写 JSON。"""
    print("[INFO] preparing CUDA test vectors ...")
    cases = prepare_vectors()
    print(f"[INFO] {len(cases)} cases in {VEC_DIR}")
    print("[INFO] running WSL build + GPU1 test ...")
    run_info = run_wsl_build_test()
    print(f"[INFO] run returncode={run_info['returncode']} elapsed={run_info['elapsed_s']}s")
    print("\n".join(run_info["stdout_tail"].splitlines()[-6:]))
    table = S.load_table(verify=True)
    compare_cases = []
    compare_error = None
    if run_info["returncode"] == 0:
        try:
            for c in cases:
                compare_cases.append(compare_case(c, table))
        except Exception as e:  # noqa: BLE001
            compare_error = f"{type(e).__name__}: {e}"
    all_pass = bool(run_info["returncode"] == 0 and compare_error is None and compare_cases
                    and all(c["pass"] for c in compare_cases))
    doc = {
        "schema": "seal4.sealkv_cuda_compare/1",
        "task": "T3 SealKV K4V4 CUDA/C++ 独立实现 vs Python 参考交叉校验",
        "tolerance": TOLERANCE,
        "tolerance_note": NOTE_TOLERANCE,
        "environment": {
            "host_python": platform.python_version(),
            "host_numpy": np.__version__,
            "host_platform": platform.platform(),
            "script": "build/seal4/sealkv_cuda_compare.py",
            "script_sha256": sha256_file(Path(__file__)),
            "reference_script": "build/seal4/sealkv_ref.py",
            "reference_sha256": sha256_file(HERE / "sealkv_ref.py"),
            "codebook_file": "build/seal4/cptc_L10_b4_table.bin",
            "codebook_sha256": sha256_file(S.TABLE_BIN),
            "cuda_source": "vendor/strata/engine/src/qwen35/q36_seal4_trellis.cu",
            "cuda_header": "vendor/strata/engine/include/strata/kernels/kv_seal4_trellis.hpp",
        },
        "run": run_info,
        "cases": compare_cases,
        "summary": {
            "n_cases": len(cases),
            "n_compare_cases": len(compare_cases),
            "n_pass": sum(1 for c in compare_cases if c["pass"]),
            "all_pass": all_pass,
            "build_and_gpu_test_rc": run_info["returncode"],
            "compare_error": compare_error,
            "min_codes_exact_byte_rate": min((c["codes"]["exact_byte_match_rate"] for c in compare_cases),
                                             default=None),
            "min_decoded_fp16_exact_rate": min((c["decoded"]["fp16_bits_exact_match_rate"] for c in compare_cases),
                                               default=None),
            "max_decoded_vs_ref_f32_abs_diff": max((c["decoded"]["vs_ref_f32_max_abs_diff"] for c in compare_cases),
                                                   default=None),
        },
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    COMPARE_JSON.write_text(text, encoding="utf-8")
    print(f"[INFO] wrote {COMPARE_JSON} sha256={hashlib.sha256(text.encode('utf-8')).hexdigest()}")
    for c in compare_cases:
        print(f"[INFO] {c['name']}: codes_exact={c['codes']['exact_byte_match_rate']:.6f} "
              f"dec_fp16_exact={c['decoded']['fp16_bits_exact_match_rate']:.6f} "
              f"maxdiff_f32={c['decoded']['vs_ref_f32_max_abs_diff']:.6g} "
              f"maxdiff_fp16={c['decoded']['vs_ref_fp16_max_abs_diff']:.6g} pass={c['pass']}")
    print(f"[INFO] summary: {json.dumps(doc['summary'], ensure_ascii=False)}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
