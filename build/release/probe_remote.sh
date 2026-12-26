#!/usr/bin/env bash
# T9 只读探测：SSH 配置与两个目标远端是否存在（不输出密钥内容）
set -u
echo "=== whoami/home ==="; id -un; echo "HOME=$HOME"
echo "=== ssh dir listing (names only) ==="; ls -la "$HOME/.ssh" 2>&1
echo "=== ssh config (non-secret options only) ==="; grep -iE '^(Host|HostName|User|IdentityFile|Port|ProxyCommand)' "$HOME/.ssh/config" 2>/dev/null || echo "(no ~/.ssh/config)"
echo "=== known_hosts hosts ==="; awk '{print $1}' "$HOME/.ssh/known_hosts" 2>/dev/null | sort -u | head -20
echo "=== git config ==="; git config --global --list 2>&1 | grep -viE 'token|password|secret' | head -20
echo "=== ssh -T github ==="; timeout 20 ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -T git@github.com 2>&1 | head -5
echo "=== ls-remote vllm-s ==="; GIT_TERMINAL_PROMPT=0 timeout 40 git ls-remote git@github.com:nbllt666/vllm-s.git 2>&1 | head -10; echo "rc=$?"
echo "=== ls-remote Strata-turbo-steel ==="; GIT_TERMINAL_PROMPT=0 timeout 40 git ls-remote git@github.com:nbllt666/Strata-turbo-steel.git 2>&1 | head -10; echo "rc=$?"
