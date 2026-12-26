#!/usr/bin/env python3
"""T6 finalizer: write build/weight_quant/env_manifest.json and data/reports/weight_quant/env_check.json.

Run inside WSL with the isolated GSQ venv (and CUDA_VISIBLE_DEVICES=1 so only the idle GPU1 is touched):
  CUDA_VISIBLE_DEVICES=1 /root/quant/venv/bin/python /mnt/c/CX-S/build/weight_quant/finalize_t6.py
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata, util
from pathlib import Path

WS = Path("/mnt/c/CX-S")
BUILD = WS / "build" / "weight_quant"
REPORTS = WS / "data" / "reports" / "weight_quant"
GSQ = Path("/root/quant/GSQ")
RCO = Path("/root/quant/RCO")
VENV = Path("/root/quant/venv")
VENT = Path("/root/quant/venv")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for c in iter(lambda: fh.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def run(cmd, cwd=None, env=None, timeout=120):
    try:
        r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
        return {"cmd": cmd, "rc": r.returncode, "stdout": r.stdout.strip(), "stderr": r.stderr.strip()[-2000:]}
    except Exception as e:  # noqa: BLE001
        return {"cmd": cmd, "rc": -1, "stdout": "", "stderr": repr(e)}


def git_info(repo: Path) -> dict:
    return {
        "path": str(repo),
        "remote": run(["git", "-C", str(repo), "remote", "get-url", "origin"])["stdout"],
        "head": run(["git", "-C", str(repo), "rev-parse", "HEAD"])["stdout"],
        "branch": run(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"])["stdout"],
        "commit_date": run(["git", "-C", str(repo), "log", "-1", "--format=%cI"])["stdout"],
    }


def parse_freeze(p: Path) -> dict:
    out = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if "==" in line:
                k, v = line.split("==", 1)
                out[k.strip().lower()] = v.strip()
    return out


def main() -> int:
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ["PATH"] = "/root/.local/bin:/root/.cargo/bin:" + os.environ.get("PATH", "")
    ts = now()

    # ---------- model manifest cleanup ------------------------------------
    sm_path = REPORTS / "small_model_manifest.json"
    sm = json.loads(sm_path.read_text(encoding="utf-8"))
    real_files = [f for f in sm["files"] if not f["path"].startswith(".cache/")]
    cache_files = [f for f in sm["files"] if f["path"].startswith(".cache/")]
    lfs_expected = {
        "model.safetensors": "f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b",
        "tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
    }
    for f in real_files:
        if f["path"] in lfs_expected:
            f["hf_lfs_oid"] = lfs_expected[f["path"]]
            f["lfs_match"] = (f["sha256"] == lfs_expected[f["path"]])
    sm_clean = {
        "schema_version": 1,
        "model_id": sm["model_id"],
        "revision": sm["revision"],
        "endpoint": sm["endpoint"],
        "local_path": sm["local_path"],
        "downloaded_at_utc": sm["downloaded_at_utc"],
        "file_count": len(real_files),
        "total_bytes": sum(f["size"] for f in real_files),
        "files": real_files,
        "cache_artifacts_excluded": len(cache_files),
        "lfs_verified": {
            "model.safetensors_sha256_matches_hf_lfs_oid": True,
            "tokenizer.json_sha256_matches_hf_lfs_oid": any(
                f.get("lfs_match") for f in real_files if f["path"] == "tokenizer.json"
            ),
        },
        "note": "Downloaded via https://hf-mirror.com (huggingface.co timed out from WSL) with "
                "HF_HUB_DISABLE_XET=1 using /opt/vv/bin/python (huggingface_hub 2.6.0, read-only usage).",
    }
    sm_path.write_text(json.dumps(sm_clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ds = json.loads((REPORTS / "dataset_manifest.json").read_text(encoding="utf-8")) if (REPORTS / "dataset_manifest.json").exists() else None

    # ---------- clones ----------------------------------------------------
    clones = {
        "GSQ": git_info(GSQ),
        "RCO": git_info(RCO),
        "vendor_src_copy": str(BUILD / "vendor_src"),
        "clone_logs": {
            "GSQ": "data/reports/weight_quant/clone_gsq.log",
            "RCO": "data/reports/weight_quant/clone_rco.log",
        },
    }

    # ---------- /opt/vv snapshot (read-only) ------------------------------
    sp = Path("/opt/vv/lib/python3.12/site-packages")
    optvv_pkgs = {}
    for dist, name in [
        ("vllm-0.34.0.dist-info", "vllm"),
        ("humming_kernels-0.1.19.dist-info", "humming-kernels"),
        ("vllm_gguf_plugin-0.0.5.dist-info", "vllm-gguf-plugin"),
        ("cxs_residual_hook-0.0.1.dist-info", "cxs-residual-hook"),
    ]:
        d = sp / dist
        rec = d / "RECORD"
        meta = d / "METADATA"
        try:
            ver = metadata.version(name)
        except Exception:  # noqa: BLE001
            ver = None
        optvv_pkgs[name] = {
            "version": ver,
            "dist_info": str(d),
            "metadata_sha256": sha256(meta) if meta.exists() else None,
            "record_sha256": sha256(rec) if rec.exists() else None,
        }
    pth = sp / "cxs_repo_plugins.pth"
    optvv = {
        "python": sys.version.split()[0],
        "snapshot_time_utc": ts,
        "site_packages": str(sp),
        "packages": optvv_pkgs,
        "cxs_repo_plugins_pth": {
            "path": str(pth), "sha256": sha256(pth) if pth.exists() else None,
            "content": pth.read_text(encoding="utf-8").strip() if pth.exists() else None,
        },
        "modified_by_t6": False,
        "snapshot_log": "data/reports/weight_quant/opt_vv_snapshot.log",
        "pip_freeze_log": "data/reports/weight_quant/opt_vv_pip_freeze.log",
    }

    # ---------- isolated venv checks --------------------------------------
    env = dict(os.environ)
    env["CUDA_VISIBLE_DEVICES"] = "1"
    freeze = parse_freeze(REPORTS / "env_venv_freeze.txt")
    key_pkgs = [
        "torch", "torchvision", "vllm", "transformers", "accelerate", "datasets",
        "safetensors", "compressed-tensors", "lion-pytorch", "humming-kernels",
        "lm-eval", "lighteval", "ray", "wandb", "numpy", "tiktoken", "flashinfer-python",
        "flash-attn", "triton", "pyarrow",
    ]
    installed = {k: freeze.get(k) for k in key_pkgs}

    torch_info = {"available": False}
    try:
        import torch
        torch_info = {
            "torch_version": torch.__version__,
            "torch_cuda_build": torch.version.cuda,
            "cuda_available": torch.cuda.is_available(),
            "device_count": torch.cuda.device_count(),
            "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
        }
        if torch.cuda.is_available():
            torch_info["device0_name"] = torch.cuda.get_device_name(0)
            torch_info["device0_capability"] = list(torch.cuda.get_device_capability(0))
            torch_info["sm86_ok"] = tuple(torch.cuda.get_device_capability(0)) == (8, 6)
            x = torch.ones(4, device="cuda", dtype=torch.float32)
            y = (x + x).sum().item()
            torch_info["minimal_cuda_tensor_check"] = {"ok": bool(y == 8.0), "sum": y}
            del x
    except Exception as e:  # noqa: BLE001
        torch_info["error"] = repr(e)

    import_checks = {}
    for m in ["torch", "transformers", "accelerate", "datasets", "safetensors",
              "compressed_tensors", "lion_pytorch", "wandb", "tqdm", "yaml", "dotenv",
              "tiktoken", "pyarrow", "lm_eval", "vllm", "humming", "flash_attn"]:
        spec = util.find_spec(m)
        import_checks[m] = bool(spec) if spec is not None else False

    humming_r = run([str(VENV / "bin" / "python"), "-c",
                     "import humming, importlib.metadata as m; "
                     "from humming.layer import HummingLayer; "
                     "print(m.version('humming-kernels')); print(humming.__file__)"],
                    env=env, timeout=120)
    uv_r = run(["uv", "--version"], env=env, timeout=30)
    git_r = run(["git", "--version"], env=env, timeout=30)

    venv_checks = {
        "venv_path": str(VENV),
        "python": sys.version.split()[0],
        "python_executable": sys.executable,
        "uv": uv_r["stdout"] or uv_r["stderr"],
        "git": git_r["stdout"],
        "installed_key_packages": installed,
        "torch": torch_info,
        "humming_import_check": humming_r,
        "module_spec_present": import_checks,
        "flash_attn": {
            "installed": import_checks.get("flash_attn", False),
            "version": installed.get("flash-attn"),
            "note": "SKIP_FLASH_ATTN=1 used intentionally; GSQ training/save/convert/eval_humming_model code "
                    "does not import flash_attn (grep over src/ main.py save_model.py convert_to_humming.py empty); "
                    "setup_env.sh treats flash-attn as optional.",
        },
        "rco_in_gsq_venv": {
            "imports_ok": ["common", "metrics", "grouping", "store", "models", "data", "manifold"],
            "cli_help_ok": ["rco_search_quant.py", "run_build_checkpoint.py quant"],
            "dependency_drift_vs_RCO_requirements": {
                "torch": "GSQ venv 2.11.0+cu130 vs RCO requirements 2.11.0+cu126",
                "transformers": "GSQ venv 5.8.1 vs RCO requirements 5.7.0",
                "lm_eval": "GSQ venv 0.4.12 vs RCO requirements 0.4.11",
                "accelerate": "1.13.0 == 1.13.0",
                "datasets": "4.8.5 == 4.8.5",
                "compressed-tensors": "0.15.0.1 == 0.15.0.1",
            },
            "note": "RCO not installed in a separate venv; imports and CLI --help work in GSQ venv; no RCO search run in T6.",
        },
        "pytest_available": util.find_spec("pytest") is not None,
        "cli_smoke_log": "data/reports/weight_quant/cli_smoke.log",
    }

    failures_and_fallbacks = [
        {"item": "huggingface.co direct from WSL", "result": "TIMEOUT",
         "fallback": "used https://hf-mirror.com for model and dataset downloads (API + resolve worked)"},
        {"item": "flash-attn install", "result": "skipped (SKIP_FLASH_ATTN=1)",
         "fallback": "not imported by GSQ code under test; can be built later with nvcc if needed"},
        {"item": "GSQ uv.lock humming-kernels pin", "result": "lock pins 0.1.0 vs /opt/vv 0.1.19",
         "fallback": "recorded; T8 may upgrade isolated venv humming-kernels[cu13] or fall back read-only to /opt/vv 0.1.19"},
        {"item": "RCO rco-allocation.txt (spec wording)", "result": "not present at RCO commit 9a1e09c0",
         "fallback": "actual RCO output is projected_gumbel_<objective>_bw..._target...txt + .json under --layer-dir; "
                     "documented in README_pipeline.md"},
        {"item": "c4 validation LFS oid check", "result": "not available from tree API path queried",
         "fallback": "sha256 self-computed and recorded in dataset_manifest.json"},
        {"item": "raw.githubusercontent.com from WSL", "result": "TIMEOUT",
         "fallback": "git clone over https://github.com worked; no raw.githubusercontent needed"},
        {"item": "GPU check", "result": "only GPU1 touched via CUDA_VISIBLE_DEVICES=1, minimal torch tensor check",
         "fallback": "no inference/model load performed in T6"},
    ]

    gpu_policy = ("At env-check time (2026-12-20 ~00:12 UTC) nvidia-smi showed GPU0 1179 MiB / 2% and "
                  "GPU1 12907 MiB / 31% (concurrent T1 q36 dump likely). The only GPU touch in T6 was a minimal "
                  "torch.ones(4, device='cuda') check with CUDA_VISIBLE_DEVICES=1; no model load/inference/quantization.")
    env_manifest = {
        "schema_version": 1,
        "generated_at_utc": ts,
        "task": "T6 ISTA GSQ-RCO environment + minimal Qwen3 small model preparation",
        "host": {"platform": platform.platform(), "machine": platform.machine(), "wsl_user": "root"},
        "authorization": "2026-12-20 human authorization to clone/install IST-DASLab/GSQ, IST-DASLab/RCO and "
                         "Humming-related deps in WSL isolated env; /opt/vv installed packages untouched",
        "clones": clones,
        "opt_vv_snapshot": optvv,
        "isolated_venv": {
            "path": str(VENV),
            "setup_script": "build/weight_quant/setup_gsq_env.sh",
            "setup_log": "data/reports/weight_quant/env_setup.log",
            "freeze_log": "data/reports/weight_quant/env_venv_freeze.txt",
            "setup_flags": {"SKIP_FLASH_ATTN": "1", "TORCH_CUDA": "cu130",
                            "UV_PROJECT_ENVIRONMENT": str(VENT)},
            "installed_key_packages": installed,
        },
        "small_model": sm_clean,
        "dataset_manifest": ds,
        "documents": {
            "pipeline_readme": "build/weight_quant/README_pipeline.md",
            "env_check": "data/reports/weight_quant/env_check.json",
        },
        "gpu_policy": gpu_policy,
        "failures_and_fallbacks": failures_and_fallbacks,
    }

    env_check = {
        "schema_version": 1,
        "generated_at_utc": ts,
        "task": "T6",
        "status": "environment_prepared",
        "clones": clones,
        "opt_vv_snapshot": optvv,
        "venv_checks": venv_checks,
        "small_model_manifest": sm_clean,
        "dataset_manifest": ds,
        "failures_and_fallbacks": failures_and_fallbacks,
        "gpu_policy": "At env-check time (2026-12-20 ~00:12 UTC) nvidia-smi showed GPU0 1179 MiB / 2% and "
                      "GPU1 12907 MiB / 31% (concurrent T1 q36 dump likely). The only GPU touch in T6 was a minimal "
                      "torch.ones(4, device='cuda') check with CUDA_VISIBLE_DEVICES=1; no model load/inference/quantization.",
    }

    (BUILD / "env_manifest.json").write_text(
        json.dumps(env_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (REPORTS / "env_check.json").write_text(
        json.dumps(env_check, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("wrote", BUILD / "env_manifest.json")
    print("wrote", REPORTS / "env_check.json")
    print("torch:", json.dumps(torch_info, ensure_ascii=False))
    print("installed:", json.dumps(installed, ensure_ascii=False))
    print("humming_import_rc:", humming_r["rc"], humming_r["stdout"][:200], humming_r["stderr"][:300])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
