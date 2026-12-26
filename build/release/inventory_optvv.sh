#!/usr/bin/env bash
# T9 盘点 /opt/vv 已装 vLLM 环境（只读，不修改任何已装包）
set -u
SP=/opt/vv/lib/python3.12/site-packages
echo "=== [1] pth ==="
cat "$SP/cxs_repo_plugins.pth"; echo
echo "=== [2] cxs_residual_hook-0.0.1.dist-info ==="
ls -la "$SP/cxs_residual_hook-0.0.1.dist-info"
echo "--- METADATA"; cat "$SP/cxs_residual_hook-0.0.1.dist-info/METADATA" 2>/dev/null
echo "--- RECORD"; cat "$SP/cxs_residual_hook-0.0.1.dist-info/RECORD" 2>/dev/null
echo "=== [3] vllm_gguf_plugin-0.0.5.dist-info ==="
ls -la "$SP/vllm_gguf_plugin-0.0.5.dist-info"
echo "--- METADATA"; head -80 "$SP/vllm_gguf_plugin-0.0.5.dist-info/METADATA"
echo "--- INSTALLER"; cat "$SP/vllm_gguf_plugin-0.0.5.dist-info/INSTALLER" 2>/dev/null; echo
echo "--- direct_url"; cat "$SP/vllm_gguf_plugin-0.0.5.dist-info/direct_url.json" 2>/dev/null; echo
echo "--- entry_points"; cat "$SP/vllm_gguf_plugin-0.0.5.dist-info/entry_points.txt" 2>/dev/null; echo
echo "=== [4] vllm-0.34.0.dist-info ==="
ls -la "$SP/vllm-0.34.0.dist-info" | head -20
echo "--- INSTALLER"; cat "$SP/vllm-0.34.0.dist-info/INSTALLER" 2>/dev/null; echo
echo "--- direct_url"; cat "$SP/vllm-0.34.0.dist-info/direct_url.json" 2>/dev/null; echo
echo "--- METADATA head"; head -25 "$SP/vllm-0.34.0.dist-info/METADATA"
echo "=== [5] humming_kernels-0.1.19.dist-info ==="
ls -la "$SP/humming_kernels-0.1.19.dist-info"
echo "--- METADATA head"; head -30 "$SP/humming_kernels-0.1.19.dist-info/METADATA"
echo "--- INSTALLER"; cat "$SP/humming_kernels-0.1.19.dist-info/INSTALLER" 2>/dev/null; echo
echo "--- direct_url"; cat "$SP/humming_kernels-0.1.19.dist-info/direct_url.json" 2>/dev/null; echo
echo "=== [6] top-level dirs ==="
ls "$SP/vllm_gguf_plugin" 2>/dev/null
ls "$SP/vllm" | head -40
echo "=== [7] pyvenv.cfg ==="
cat /opt/vv/pyvenv.cfg
echo "=== [8] bin ==="
ls /opt/vv/bin | head -40
echo "=== [9] external ==="
ls -la /opt/vv/external 2>/dev/null
