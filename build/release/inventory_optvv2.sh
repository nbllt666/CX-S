#!/usr/bin/env bash
# T9 盘点 /opt/vv 已装 vLLM 环境（第二轮：插件实现位置、nvidia_cutlass_dsl 等）
set -u
SP=/opt/vv/lib/python3.12/site-packages
echo "=== [A] cxs_residual_hook entry_points ==="
cat "$SP/cxs_residual_hook-0.0.1.dist-info/entry_points.txt"
echo
echo "=== [B] .pth target dir ==="
ls -la /mnt/c/CX-S/build/motivation_v2/emotion171 | head -60
echo
echo "=== [C] files at pth root .py (plugin candidates) ==="
for f in /mnt/c/CX-S/build/motivation_v2/emotion171/*.py; do echo "--- $f"; wc -l "$f"; head -12 "$f"; done 2>/dev/null | head -200
echo
echo "=== [D] other pths ==="
for f in "$SP"/*.pth; do echo "--- $f"; cat "$f"; echo; done
echo "=== [E] site-packages top-level entries newer than 2026-12-18 ==="
find "$SP" -maxdepth 1 -newermt "2026-12-18" -printf "%TY-%Tm-%Td %TH:%TM %y %p\n" | sort | head -40
echo "=== [F] non-dist files in site-packages (top-level) ==="
ls -la "$SP" | grep -vE "dist-info|\.dist-info|^total|^d.* \.$|^d.* \.\.$" | head -80
