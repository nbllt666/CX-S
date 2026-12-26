#!/usr/bin/env python3
"""T9: assemble data/reports/release/vllm_mods_manifest.json from the read-only /opt/vv snapshot."""
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
snap = json.loads((ROOT / "build/release/tmp/optvv_snapshot_part.json").read_text(encoding="utf-8"))
pk = snap["packages"]

VLLM_S_BRANCH = "cxs-vllm-0.34.0"
VLLM_S_COMMIT = "a796cef5d56f8c72559db6355a202bc897182962"
VLLM_BASE_TAG = "v0.34.0"
VLLM_BASE_COMMIT = "62d4bc3c7e33b1b6c906e233e6af2d3506c482ca"


def rec(name):
    r = pk[name]["record_check"]
    return {"hashed_entries": r.get("hashed"), "missing": r.get("missing"), "changed": r.get("changed"),
            "changed_files": r.get("changed_files", [])}


items = []

# 1. vLLM 0.34.0 (upstream wheel)
items.append({
    "id": "vllm",
    "path": "/opt/vv/lib/python3.12/site-packages/vllm",
    "dist_info": "/opt/vv/lib/python3.12/site-packages/" + pk["vllm"]["dist_info"],
    "version": "0.34.0",
    "sha256": {
        "dist_info/METADATA": pk["vllm"]["METADATA"]["sha256"],
        "dist_info/WHEEL": pk["vllm"]["WHEEL"]["sha256"],
    },
    "install": {"method": "pip wheel", "installer": pk["vllm"].get("INSTALLER", {}).get("content"),
                "direct_url": pk["vllm"].get("direct_url.json", {}).get("content", None),
                "source_checkout": False},
    "record_integrity": rec("vllm"),
    "owner": "third_party_upstream",
    "upstream": {"repo": "https://github.com/vllm-project/vllm", "tag": VLLM_BASE_TAG, "commit": VLLM_BASE_COMMIT,
                 "license": "Apache-2.0"},
    "is_project_modification": False,
    "in_place_modified": False,
    "needs_publish": False,
    "published_as": {
        "role": "base of vllm-s fork (upstream source at tag v0.34.0, not the wheel)",
        "repo": "git@github.com:nbllt666/vllm-s.git", "branch": VLLM_S_BRANCH, "commit": VLLM_S_COMMIT,
        "note": "vllm-s branch cxs-vllm-0.34.0 is upstream vLLM at tag v0.34.0 (62d4bc3c...) plus CX-S additions; no upstream file modified",
    },
})

# 2. humming-kernels 0.1.19
items.append({
    "id": "humming-kernels",
    "path": "/opt/vv/lib/python3.12/site-packages/humming",
    "dist_info": "/opt/vv/lib/python3.12/site-packages/" + pk["humming-kernels"]["dist_info"],
    "version": "0.1.19",
    "sha256": {
        "dist_info/METADATA": pk["humming-kernels"]["METADATA"]["sha256"],
        "dist_info/WHEEL": pk["humming-kernels"]["WHEEL"]["sha256"],
    },
    "install": {"method": "pip wheel", "installer": pk["humming-kernels"].get("INSTALLER", {}).get("content"),
                "direct_url": pk["humming-kernels"].get("direct_url.json", {}).get("content", None)},
    "record_integrity": rec("humming-kernels"),
    "owner": "third_party_upstream",
    "upstream": {"repo": "https://github.com/vllm-project/humming", "license": "Apache-2.0"},
    "is_project_modification": False,
    "in_place_modified": False,
    "needs_publish": False,
    "published_as": {
        "role": "third-party dependency used read-only by T8 Humming evaluation (same version 0.1.19 in isolated /root/quant/venv)",
        "documented_in": "vllm-s INSTALL.md section 1 & 3; tools/cxs_weight_quant/README_pipeline.md",
    },
})

# 3. vllm-gguf-plugin 0.0.5
items.append({
    "id": "vllm-gguf-plugin",
    "path": "/opt/vv/lib/python3.12/site-packages/vllm_gguf_plugin",
    "dist_info": "/opt/vv/lib/python3.12/site-packages/" + pk["vllm-gguf-plugin"]["dist_info"],
    "version": "0.0.5",
    "sha256": {
        "dist_info/METADATA": pk["vllm-gguf-plugin"]["METADATA"]["sha256"],
        "dist_info/WHEEL": pk["vllm-gguf-plugin"]["WHEEL"]["sha256"],
    },
    "install": {"method": "pip wheel", "installer": pk["vllm-gguf-plugin"].get("INSTALLER", {}).get("content"),
                "direct_url": pk["vllm-gguf-plugin"].get("direct_url.json", {}).get("content", None)},
    "record_integrity": rec("vllm-gguf-plugin"),
    "entry_point": pk["vllm-gguf-plugin"].get("entry_points.txt", {}).get("content"),
    "owner": "third_party_upstream",
    "upstream": {"repo": "https://github.com/vllm-project/vllm-gguf-plugin", "license": "Apache-2.0",
                 "pypi_name": "vllm-gguf-plugin", "summary": "Out-of-tree GGUF quantization plugin for vLLM"},
    "attribution_evidence": [
        "METADATA: Name vllm-gguf-plugin / Version 0.0.5 / License-Expression Apache-2.0 / README links github.com/vllm-project/vllm-gguf-plugin",
        "INSTALLER=pip; no direct_url.json (installed from package index, not a local editable checkout)",
        "RECORD entries 125/125 sha256 match (unmodified since install)",
    ],
    "is_project_modification": False,
    "in_place_modified": False,
    "needs_publish": False,
    "published_as": {
        "role": "third-party upstream out-of-tree GGUF plugin (NOT project code); not vendored into vllm-s",
        "documented_in": "vllm-s INSTALL.md section 1; NOTICE-DERIVATION.md third-party table",
    },
})

# 4. gguf 0.19.0
items.append({
    "id": "gguf",
    "path": "/opt/vv/lib/python3.12/site-packages/gguf",
    "dist_info": "/opt/vv/lib/python3.12/site-packages/" + pk["gguf"]["dist_info"],
    "version": "0.19.0",
    "sha256": {"dist_info/METADATA": pk["gguf"]["METADATA"]["sha256"]},
    "install": {"method": "pip wheel", "installer": pk["gguf"].get("INSTALLER", {}).get("content")},
    "record_integrity": rec("gguf"),
    "owner": "third_party_upstream",
    "is_project_modification": False,
    "in_place_modified": False,
    "needs_publish": False,
    "published_as": {"role": "dependency of vllm-gguf-plugin (installed 2026-12-19 08:55 together)"},
})

# 5. cxs-residual-hook 0.0.1 (project plugin)
plugin = snap["plugin_source"]
items.append({
    "id": "cxs-residual-hook",
    "path": "/mnt/c/CX-S/build/motivation_v2/emotion171/vllm_residual_hook.py (imported via cxs_repo_plugins.pth)",
    "dist_info": "/opt/vv/lib/python3.12/site-packages/" + pk["cxs-residual-hook"]["dist_info"],
    "version": "0.0.1",
    "sha256": {
        "source": plugin.get("sha256"),
        "dist_info/METADATA": pk["cxs-residual-hook"]["METADATA"]["sha256"],
        "dist_info/entry_points.txt": pk["cxs-residual-hook"]["entry_points.txt"]["sha256"],
    },
    "install": {
        "method": "hand-injected into /opt/vv site-packages on 2026-12-19 18:33: dist-info with METADATA+entry_points.txt only (no RECORD) + cxs_repo_plugins.pth on sys.path",
        "installer": None,
        "direct_url": None,
    },
    "record_integrity": {"hashed_entries": None, "missing": None, "changed": None,
                         "note": "no RECORD file (manual dist-info)"},
    "entry_point": pk["cxs-residual-hook"].get("entry_points.txt", {}).get("content"),
    "owner": "project_cxs",
    "license": "Apache-2.0",
    "is_project_modification": True,
    "in_place_modified": True,
    "in_place_scope": "plugin injection only (pth + dist-info); no file of vllm/humming/vllm_gguf_plugin was edited",
    "needs_publish": True,
    "published_as": {
        "repo": "git@github.com:nbllt666/vllm-s.git", "branch": VLLM_S_BRANCH, "commit": VLLM_S_COMMIT,
        "paths": ["cxs_plugins/vllm_residual_hook/vllm_residual_hook.py",
                  "cxs_plugins/vllm_residual_hook/pyproject.toml",
                  "cxs_plugins/vllm_residual_hook/install_wsl.sh",
                  "cxs_plugins/vllm_residual_hook/README.md"],
        "source_sha256": plugin.get("sha256"),
        "published_copy_sha256": plugin.get("published_copy_sha256"),
        "content_identical": plugin.get("sha256") == plugin.get("published_copy_sha256"),
    },
    "env_vars": {"CXS_SPOOL_DIR": "output dir; plugin inert when unset",
                 "CXS_LAYER_IDX": "decoder layer index (default 19)",
                 "CXS_TOKEN_START": "skip positions < value when averaging (default 50)"},
})

# 6. cxs_repo_plugins.pth
pth = snap["hand_injected_files"][0]
items.append({
    "id": "cxs_repo_plugins.pth",
    "path": pth["path"],
    "sha256": pth["sha256"],
    "size": pth["size"],
    "content": pth["content"],
    "owner": "project_cxs",
    "is_project_modification": True,
    "in_place_modified": True,
    "needs_publish": True,
    "published_as": {
        "role": "recreated by cxs_plugins/vllm_residual_hook/install_wsl.sh (writes <site-packages>/cxs_repo_plugins.pth -> plugin dir)",
        "repo": "git@github.com:nbllt666/vllm-s.git", "branch": VLLM_S_BRANCH, "commit": VLLM_S_COMMIT,
    },
})

manifest = {
    "schema_version": 1,
    "task": "T9 vLLM 魔改盘点 (/opt/vv 快照)",
    "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "host": snap["host"],
    "read_only": True,
    "optvv_modified_by_t9": False,
    "summary": {
        "project_modifications_in_optvv": ["cxs-residual-hook 0.0.1 (plugin source + manual dist-info)", "cxs_repo_plugins.pth"],
        "vllm_body_modified": False,
        "humming_modified": False,
        "vllm_gguf_plugin_attribution": "third-party upstream (vllm-project/vllm-gguf-plugin 0.0.5, pip wheel, Apache-2.0); NOT a CX-S modification",
        "in_place_edits_to_installed_packages": "none detected (RECORD sha256 verification: vllm 6192/6192, humming-kernels 161/161, vllm-gguf-plugin 125/125, gguf 28/28 all match; 0 missing, 0 changed)",
        "recent_entries_after_2026_12_18": snap["recent_top_level_entries_after_2026_12_18"],
        "bin_entries_after_2026_12_18": snap["bin_entries_after_2026_12_18"],
        "verdict": "the only CX-S modification in /opt/vv is the cxs_residual_hook general plugin injection; everything else is unmodified upstream wheels",
    },
    "items": items,
    "non_project_adaptations_this_round": {
        "gsq_humming": "GSQ 4-bit quantization ran in isolated venv /root/quant/venv (GSQ commit 03fc16484c369e3127225615d5e03e8d3a6043e3, RCO 9a1e09c07d468109cbe60a1b87d5036034a79d10); no vLLM source or /opt/vv package was changed for GSQ/Humming. Tools published under vllm-s tools/cxs_weight_quant/.",
        "seal4": "seal4 KV compression is a Strata engine change (repo Strata-turbo-steel, branch turbo-steel), not vLLM.",
    },
    "artifacts": {
        "raw_inventory_log": "data/reports/release/vllm_mods_inventory_raw.log",
        "raw_inventory_log_2": "data/reports/release/vllm_mods_inventory_raw2.log",
        "snapshot_script": "build/release/gen_optvv_snapshot.py",
        "snapshot_raw_json": "build/release/tmp/optvv_snapshot_part.json",
        "inventory_scripts": ["build/release/inventory_optvv.sh", "build/release/inventory_optvv2.sh"],
    },
    "secrets": "no secret/private key content read or included",
}

out = ROOT / "data/reports/release/vllm_mods_manifest.json"
out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("wrote", out, len(manifest["items"]), "items")
