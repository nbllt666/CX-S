#!/usr/bin/env bash
# T9 新克隆验证 第 2 步：把 Windows 侧经代理克隆的 fork 目录复制到 WSL ext4，并核对文件完整性
set -u
SRC=/mnt/c/CX-S/build/release/tmp/strata-oneclick-win
DEST=/root/release/strata-oneclick-test
LOCAL=/mnt/c/CX-S/vendor/strata

echo "=== [$(date -Is)] prepare one-click clone in WSL ext4 ==="
mkdir -p /root/release
rm -rf "$DEST"
cp -a "$SRC" "$DEST" || exit 1
cd "$DEST" || exit 1

echo "=== clone provenance ==="
echo "clone source: https://github.com/nbllt666/Strata-turbo-steel.git (branch turbo-steel, --depth 1)"
echo "NOTE: clone was made on the Windows side through the local proxy (127.0.0.1:7897) because the"
echo "      WSL direct clone stalled; the worktree was then copied into WSL ext4 with cp -a."
git rev-parse HEAD
git log --oneline -2
git remote -v
git branch -vv
git status -sb | head -5
echo "shallow: $(git rev-parse --is-shallow-repository)"

echo "=== one-click entry files (presence / size / mode / sha256 vs local vendor/strata) ==="
for f in START-HERE.bat UPDATE.bat setup.sh terminal/setup.py docs/SOURCE_INSTALL.md; do
  if [ -e "$f" ]; then
    s=$(sha256sum "$f" | awk '{print $1}')
    l=$(sha256sum "$LOCAL/$f" | awk '{print $1}')
    eq=DIFF; [ "$s" = "$l" ] && eq=SAME
    printf '%-26s size=%-8s mode=%s sha256=%s local=%s\n' "$f" "$(stat -c %s "$f")" "$(stat -c %A "$f")" "$s" "$eq"
  else
    echo "MISSING $f"
  fi
done
echo "setup.sh executable bit: $([ -x setup.sh ] && echo YES || echo NO)"
echo "START-HERE.bat CRLF: $(file START-HERE.bat | grep -o 'CRLF' || echo 'LF-only')"

echo "=== newly added fork files ==="
ls -la CXS_SEAL4.md data/seal4/ engine/include/strata/kernels/kv_seal4_lossless.hpp engine/include/strata/kernels/kv_seal4_trellis.hpp engine/src/qwen35/q36_seal4_lossless.cu engine/src/qwen35/q36_seal4_trellis.cu 2>&1
sha256sum data/seal4/cptc_L10_b4_table.bin

echo "=== syntax checks (no side effects) ==="
sh -n setup.sh && echo "sh -n setup.sh: OK" || echo "sh -n setup.sh: FAIL"
python3 - <<'PY'
import ast
src = open("terminal/setup.py", encoding="utf-8").read()
ast.parse(src)
print("python3 ast.parse terminal/setup.py: OK (%d lines)" % len(src.splitlines()))
PY
python3 terminal/setup.py --help 2>&1 | head -25
echo "setup_py_help_exit=${PIPESTATUS[0]}"
