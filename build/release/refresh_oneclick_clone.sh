#!/usr/bin/env bash
# T9: 在补充提交（1b8cdc44d 内置 cx_steer 头文件）后刷新新克隆验证目录：
# 重新从已 fast-forward 的 Windows 克隆复制到 WSL ext4，并按 Linux 克隆语义 checkout + 清 stat-dirty。
set -u
SRC=/mnt/c/CX-S/build/release/tmp/strata-oneclick-win
DEST=/root/release/strata-oneclick-test
echo
echo "=================================================================="
echo "[$(date -Is)] REFRESH fresh-clone dir after follow-up commit (headers bundled)"
echo "remote branch: turbo-steel @ 1b8cdc44ddf6648d5ee887e5b0c1fc8b646955d5 (updated by git pull --ff-only on the Windows clone)"
echo "=================================================================="
rm -rf "$DEST"
cp -a "$SRC" "$DEST" || exit 1
cd "$DEST" || exit 1
chown -R root:root "$DEST"
git config --global --add safe.directory "$DEST" >/dev/null 2>&1 || true
git config core.autocrlf false
git config core.filemode true
git ls-files -z | xargs -0 rm -f
git checkout-index -a -f
git update-index --refresh >/dev/null 2>&1 || true
echo "HEAD: $(git rev-parse HEAD)"
echo "shallow: $(git rev-parse --is-shallow-repository)"
echo "status_lines: $(git status --porcelain | wc -l)"
echo "--- entry file modes ---"
ls -l START-HERE.bat UPDATE.bat setup.sh terminal/setup.py docs/SOURCE_INSTALL.md
echo "--- bundled headers ---"
ls -l engine/include/cx_steer/
sha256sum engine/include/cx_steer/scalar_step.hpp engine/include/cx_steer/steer_types.hpp data/seal4/cptc_L10_b4_table.bin
echo "--- git ls-files (fork files) ---"
git ls-files | grep -E "^(CXS_SEAL4.md|data/seal4/|engine/include/cx_steer/|engine/include/strata/kernels/kv_seal4_|engine/src/qwen35/q36_seal4_)"
echo "--- syntax checks ---"
sh -n setup.sh && echo "sh -n setup.sh: OK"
python3 - <<'PY'
import ast
src = open("terminal/setup.py", encoding="utf-8").read()
ast.parse(src)
print("ast.parse terminal/setup.py: OK (%d lines)" % len(src.splitlines()))
PY
python3 terminal/setup.py --help >/dev/null 2>&1; echo "terminal/setup.py --help exit=$?"
