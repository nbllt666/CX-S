#!/usr/bin/env bash
# 只读检查 WSL 新克隆目录的 git 状态（用于消除 shell 引号歧义）
set -u
cd /root/release/strata-oneclick-test || exit 1
echo "pwd=$(pwd)"
echo "head=$(git rev-parse HEAD)"
echo "porcelain_lines=$(git status --porcelain | wc -l)"
echo "diff_names=$(git diff --name-only | wc -l)"
git status --porcelain | head -3
echo "ls_files_v_nonH=$(git ls-files -v | grep -vc '^H ' || true)"
echo "eol_sample:"
git ls-files --eol .gitattributes setup.sh terminal/setup.py | head -3
echo "index_modes:"
git ls-files -s START-HERE.bat setup.sh terminal/setup.py docs/SOURCE_INSTALL.md
echo "status_sb:"
git status -sb | head -3
