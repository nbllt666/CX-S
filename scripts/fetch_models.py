"""下载并校验目标模型权重（Qwen4 Strata 包 + Qwen3.6 MTP GGUF）。

用法（Windows PowerShell）：
    python scripts/fetch_models.py                 # 下载全部缺失文件并校验
    python scripts/fetch_models.py --only qwen4    # 只下 Qwen4
    python scripts/fetch_models.py --check         # 只校验，不下载

约定：
- 使用系统 curl.exe（`-L -C -` 断点续传、`--retry` 重试）；
- Qwen4 用仓库 SHA256SUMS.txt 校验；Qwen3.6 无发布清单，自算 sha256 后冻结进 manifest；
- 校验失败非零退出，不静默。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = ROOT / "data" / "models"
MANIFEST = MODELS_DIR / "manifest.json"

QWEN4_BASE = "https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata/resolve/main"
QWEN36_BASE = "https://huggingface.co/unsloth/Qwen3.6-35B-A3B-MTP-GGUF/resolve/main"

FILES: dict[str, list[dict]] = {
    "qwen4": [
        {"name": "Qwen4-35B-A3B-Balanced.strata", "url": f"{QWEN4_BASE}/Qwen4-35B-A3B-Balanced.strata",
         "size": 22_636_199_936, "sha_from_sums": True},
        {"name": "Qwen4-35B-A3B-PLE-Q4.gguf", "url": f"{QWEN4_BASE}/Qwen4-35B-A3B-PLE-Q4.gguf",
         "size": 11_520_226_288, "sha_from_sums": True},
        {"name": "Qwen4-35B-A3B-MTP.strata", "url": f"{QWEN4_BASE}/Qwen4-35B-A3B-MTP.strata",
         "size": 375_226_368, "sha_from_sums": True},
        {"name": "SHA256SUMS.txt", "url": f"{QWEN4_BASE}/SHA256SUMS.txt", "size": None, "sha_from_sums": False},
    ],
    "qwen36": [
        {"name": "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf",
         "url": f"{QWEN36_BASE}/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf",
         "size": 22_853_663_008,
         # HF LFS oid（即官方 sha256）；用于无 SHA256SUMS 仓库的强校验
         "lfs_oid": "55983c5a75a1ab969824077b3bb3de4146e82a9234072b48ad4e8f92ad3fe9f1",
         "sha_from_sums": False},
    ],
}


def system_proxy() -> str | None:
    """读取 Windows 系统代理（curl 不读 WinINET；Python 侧显式注入）。"""
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        value = os.environ.get(key)
        if value:
            return value
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as key:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
        if enabled and server:
            if "=" in server:  # per-protocol form
                for part in server.split(";"):
                    if part.startswith("https="):
                        return "http://" + part.split("=", 1)[1]
            if not server.startswith("http"):
                server = "http://" + server
            return server
    except OSError:
        return None
    return None


def curl_download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["curl.exe", "-L", "-C", "-", "--retry", "5", "--retry-delay", "3",
           "--fail", "-o", str(dest), url]
    proxy = system_proxy()
    if proxy:
        cmd[1:1] = ["--proxy", proxy]
    print(f"[fetch] {dest.name} <- {url}" + (f"（proxy={proxy}）" if proxy else ""), flush=True)
    started = time.time()
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        raise SystemExit(f"curl 失败（exit={proc.returncode}）: {url}")
    dt = time.time() - started
    size = dest.stat().st_size
    print(f"[fetch] {dest.name} 完成 {size/2**30:.2f} GiB / {dt/60:.1f} min", flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 22), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_sums(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and len(parts[0]) == 64:
            out[parts[1].lstrip("*")] = parts[0].lower()
    return out


def load_manifest() -> dict:
    if MANIFEST.exists():
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {"schema_version": 1, "files": {}}


def save_manifest(doc: dict) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_group(group: str, only: str | None, check_only: bool) -> None:
    if only and group != only:
        return
    sums: dict[str, str] = {}
    sums_path = MODELS_DIR / "SHA256SUMS.txt"
    if group == "qwen4":
        if not sums_path.exists() and not check_only:
            curl_download(f"{QWEN4_BASE}/SHA256SUMS.txt", sums_path)
        if sums_path.exists():
            sums = parse_sums(sums_path)
    doc = load_manifest()
    for item in FILES[group]:
        dest = MODELS_DIR / item["name"]
        if item["name"] == "SHA256SUMS.txt":
            continue
        expected_size = item.get("size")
        if not dest.exists() and not check_only:
            curl_download(item["url"], dest)
        if dest.exists() and expected_size and dest.stat().st_size != expected_size:
            if check_only:
                raise SystemExit(
                    f"尺寸不匹配（--check 模式不下载）: {item['name']} "
                    f"实际 {dest.stat().st_size}，期望 {expected_size}"
                )
            print(
                f"[fetch] {item['name']} 尺寸 {dest.stat().st_size}/{expected_size}，续传…",
                flush=True,
            )
            curl_download(item["url"], dest)
        if not dest.exists():
            raise SystemExit(f"缺失文件: {dest}（--check 模式下不下载）")
        if expected_size and dest.stat().st_size != expected_size:
            raise SystemExit(
                f"尺寸仍不匹配: {item['name']} 实际 {dest.stat().st_size}，期望 {expected_size}"
            )
        expected = (
            sums.get(item["name"])
            or item.get("lfs_oid")
            or doc["files"].get(item["name"], {}).get("sha256")
        )
        actual = sha256_file(dest)
        if expected and expected.lower() != actual:
            raise SystemExit(
                f"SHA256 不匹配: {item['name']}\n  期望 {expected}\n  实际 {actual}"
            )
        doc["files"][item["name"]] = {
            "path": f"data/models/{item['name']}",
            "size": dest.stat().st_size,
            "sha256": actual,
            "source": item["url"],
            "group": group,
            "verified_via": (
                "SHA256SUMS.txt" if sums.get(item["name"])
                else "hf_lfs_oid" if item.get("lfs_oid")
                else "self-computed"
            ),
        }
        save_manifest(doc)
        print(f"[check] {item['name']} OK sha256={actual[:16]}…", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="下载并校验 Qwen4/Qwen3.6 权重")
    ap.add_argument("--only", choices=sorted(FILES), default=None)
    ap.add_argument("--check", action="store_true", help="仅校验，不下载")
    args = ap.parse_args(argv)
    if sys.platform != "win32" and args.check is False:
        # curl.exe 为 Windows 侧约定；Linux 直接用 curl
        pass
    for group in ("qwen4", "qwen36"):
        ensure_group(group, args.only, args.check)
    print(f"[done] manifest: {MANIFEST}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
