#!/usr/bin/env python3
"""T9: 只读盘点 /opt/vv（WSL），输出 vllm_mods_manifest 的 optvv 部分 JSON 到 stdout。
不修改任何已装包；不读取/输出密钥。"""
import base64
import csv
import hashlib
import json
import os
import re
import time

SP = "/opt/vv/lib/python3.12/site-packages"


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def record_check(dist):
    rec = os.path.join(SP, dist, "RECORD")
    if not os.path.isfile(rec):
        return {"record": None, "reason": "no RECORD file"}
    rows = list(csv.reader(open(rec, encoding="utf-8")))
    hashed = missing = changed = 0
    changed_list = []
    unhatched = 0
    for r in rows:
        if len(r) < 2:
            continue
        p, h = r[0], r[1]
        if not h:
            unhatched += 1
            continue
        hashed += 1
        fp = os.path.join(SP, p)
        if not os.path.exists(fp):
            missing += 1
            continue
        algo, dig = h.split("=", 1)
        if algo == "sha256":
            d = base64.urlsafe_b64encode(hashlib.sha256(open(fp, "rb").read()).digest()).rstrip(b"=").decode()
            if d != dig:
                changed += 1
                changed_list.append(p)
    return {"record": rec, "hashed": hashed, "missing": missing, "changed": changed,
            "changed_files": changed_list[:20], "unhashed_entries": unhatched}


def dist_meta(dist):
    d = os.path.join(SP, dist)
    out = {"dist_info": d}
    for f in ("METADATA", "WHEEL", "INSTALLER", "direct_url.json", "entry_points.txt"):
        fp = os.path.join(d, f)
        if os.path.isfile(fp):
            out[f] = {"sha256": sha256_file(fp), "size": os.path.getsize(fp)}
            if f in ("INSTALLER", "direct_url.json", "entry_points.txt"):
                out[f]["content"] = open(fp, encoding="utf-8", errors="replace").read().strip()
            if f == "METADATA":
                txt = open(fp, encoding="utf-8", errors="replace").read()
                keys = {}
                for k in ("Name", "Version", "Summary", "License-Expression", "License-File", "Project-URL"):
                    m = [ln.split(":", 1)[1].strip() for ln in txt.splitlines() if ln.startswith(k + ":")]
                    if m:
                        keys[k] = m[:2]
                out["metadata_fields"] = keys
    return out


result = {
    "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "host": {"path": "/opt/vv", "pyvenv_cfg": open("/opt/vv/pyvenv.cfg", encoding="utf-8").read().strip(),
             "python": "3.12.3 (WSL Ubuntu-24.04)"},
    "packages": {},
    "hand_injected_files": [],
    "recent_top_level_entries_after_2026_12_18": [],
}

dists = {
    "vllm": "vllm-0.34.0.dist-info",
    "humming-kernels": "humming_kernels-0.1.19.dist-info",
    "vllm-gguf-plugin": "vllm_gguf_plugin-0.0.5.dist-info",
    "gguf": "gguf-0.19.0.dist-info",
    "cxs-residual-hook": "cxs_residual_hook-0.0.1.dist-info",
}
for name, dist in dists.items():
    if not os.path.isdir(os.path.join(SP, dist)):
        result["packages"][name] = {"dist_info": dist, "present": False}
        continue
    entry = {"dist_info": dist, "present": True, **dist_meta(dist), "record_check": record_check(dist)}
    result["packages"][name] = entry

for rel in ("cxs_repo_plugins.pth",):
    fp = os.path.join(SP, rel)
    result["hand_injected_files"].append({
        "path": fp, "sha256": sha256_file(fp), "size": os.path.getsize(fp),
        "content": open(fp, encoding="utf-8").read().strip(),
    })

# plugin source referenced by the .pth
src = "/mnt/c/CX-S/build/motivation_v2/emotion171/vllm_residual_hook.py"
result["plugin_source"] = {
    "path": src, "present": os.path.isfile(src),
    "sha256": sha256_file(src) if os.path.isfile(src) else None,
    "size": os.path.getsize(src) if os.path.isfile(src) else None,
    "published_copy": "/c/CX-S/build/release/tmp/vllm-0.34.0/cxs_plugins/vllm_residual_hook/vllm_residual_hook.py"
    if os.path.isfile("/mnt/c/CX-S/build/release/tmp/vllm-0.34.0/cxs_plugins/vllm_residual_hook/vllm_residual_hook.py") else None,
}
pc = "/mnt/c/CX-S/build/release/tmp/vllm-0.34.0/cxs_plugins/vllm_residual_hook/vllm_residual_hook.py"
if os.path.isfile(pc):
    result["plugin_source"]["published_copy_sha256"] = sha256_file(pc)

cut = time.mktime(time.strptime("2026-12-18", "%Y-%m-%d"))
for e in sorted(os.listdir(SP)):
    fp = os.path.join(SP, e)
    try:
        if os.path.getmtime(fp) > cut:
            result["recent_top_level_entries_after_2026_12_18"].append(
                {"name": e, "type": "dir" if os.path.isdir(fp) else "file",
                 "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(fp)))})
    except OSError:
        pass

bin_recent = []
for e in sorted(os.listdir("/opt/vv/bin")):
    fp = os.path.join("/opt/vv/bin", e)
    try:
        if os.path.getmtime(fp) > cut:
            bin_recent.append({"name": e, "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(fp)))})
    except OSError:
        pass
result["bin_entries_after_2026_12_18"] = bin_recent

# secret-ish env / config files present in /opt/vv root?
result["optvv_root_listing"] = sorted(os.listdir("/opt/vv"))

print(json.dumps(result, indent=2, ensure_ascii=False))
