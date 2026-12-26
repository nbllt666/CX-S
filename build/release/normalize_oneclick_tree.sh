#!/usr/bin/env bash
# T9: 把 Windows 侧克隆（CRLF 检出 + drvfs 777 权限）在 WSL 内按 Linux 克隆语义重建工作树
# （从已复制 .git 对象库 checkout，.gitattributes eol/mode 生效），然后重跑 git 状态核对。
set -u
DEST=/root/release/strata-oneclick-test
cd "$DEST" || exit 1
echo "[$(date -Is)] === normalize worktree to Linux clone semantics (checkout from copied .git) ==="
chown -R root:root "$DEST"
git config --global --add safe.directory "$DEST" >/dev/null 2>&1 || true
git config core.autocrlf false
git config core.filemode true
# delete the copied worktree files and re-checkout from the index/objects (same commit 8d26c80e9)
git ls-files -z | xargs -0 rm -f
git checkout-index -a -f
git status -sb | head -10
echo "status_lines=$(git status --porcelain | wc -l)"
echo "--- entry file modes after Linux checkout ---"
ls -l START-HERE.bat UPDATE.bat setup.sh terminal/setup.py docs/SOURCE_INSTALL.md
echo "--- git ls-files -s ---"
git ls-files -s START-HERE.bat UPDATE.bat setup.sh terminal/setup.py docs/SOURCE_INSTALL.md
echo "--- sha256 after Linux checkout (vs local vendor/strata) ---"
for f in START-HERE.bat UPDATE.bat setup.sh terminal/setup.py docs/SOURCE_INSTALL.md; do
  s=$(sha256sum "$f" | awk '{print $1}')
  l=$(sha256sum "/mnt/c/CX-S/vendor/strata/$f" | awk '{print $1}')
  eq=DIFF; [ "$s" = "$l" ] && eq=SAME
  printf '%-26s sha256=%s local=%s\n' "$f" "$s" "$eq"
done
