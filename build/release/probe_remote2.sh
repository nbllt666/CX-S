#!/usr/bin/env bash
# T9 只读探测（第二轮）：root 与 Windows 侧 SSH 身份
set -u
echo "=== /root/.ssh listing ==="; ls -la /root/.ssh 2>&1
echo "=== /root/.gitconfig ==="; grep -viE 'token|password|secret' /root/.gitconfig 2>/dev/null || echo "(none)"
echo "=== /mnt/c/Users/*/.ssh listing ==="; ls -la /mnt/c/Users/*/.ssh 2>&1 | head -30
echo "=== root ssh -T github ==="; timeout 20 ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -T git@github.com 2>&1 | head -5
echo "=== root ls-remote vllm-s ==="; GIT_TERMINAL_PROMPT=0 timeout 40 git ls-remote git@github.com:nbllt666/vllm-s.git 2>&1 | head -10
echo "=== root ls-remote Strata-turbo-steel ==="; GIT_TERMINAL_PROMPT=0 timeout 40 git ls-remote git@github.com:nbllt666/Strata-turbo-steel.git 2>&1 | head -10
