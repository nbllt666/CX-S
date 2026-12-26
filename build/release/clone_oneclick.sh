#!/usr/bin/env bash
# T9 新克隆验证 第 1 步：从 Strata-turbo-steel 远端克隆 fork 分支到 WSL 临时目录
set -u
DEST=/root/release/strata-oneclick-test
mkdir -p /root/release
rm -rf "$DEST"
echo "=== [$(date -Is)] clone from remote (branch turbo-steel, depth 1) ==="
echo "NOTE: HTTPS read-only clone is used because this WSL root user has no GitHub SSH key;"
echo "      the repo is public and commit sha is verified against data/reports/release/strata_push.log."
git clone --depth 1 --branch turbo-steel --single-branch \
  https://github.com/nbllt666/Strata-turbo-steel.git "$DEST" 2>&1
echo "clone_exit=$?"
cd "$DEST" || exit 1
echo "=== git state ==="
git rev-parse HEAD
git log --oneline -3
git status -sb | head -5
git remote -v
echo "=== files ==="
ls -la
