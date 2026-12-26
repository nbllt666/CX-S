#!/usr/bin/env bash
# T9 新克隆一键安装验证：git/入口文件核对 -> 源码等价步骤构建 strata-q36 -> 最小冒烟
# 运行前提：/root/release/strata-oneclick-test 已从 Strata-turbo-steel 的 turbo-steel 分支克隆并拷入 WSL ext4。
set -u
DEST=/root/release/strata-oneclick-test
LOG=/mnt/c/CX-S/data/reports/release/strata_oneclick_verify.log
MODEL=/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf
STAGE=${1:-all}

log() { echo "[$(date -Is)] $*"; }

fix_owner() {
  chown -R root:root "$DEST"
  git config --global --add safe.directory "$DEST" >/dev/null 2>&1 || true
}

git_checks() {
  cd "$DEST" || exit 1
  fix_owner
  log "=== git state in fresh clone ==="
  git rev-parse HEAD
  git log --oneline -2
  git remote -v
  git branch -vv
  git status -sb | head -5
  echo "shallow: $(git rev-parse --is-shallow-repository)"
  echo "--- index modes of one-click entry files (what a Linux clone gets) ---"
  git ls-files -s START-HERE.bat UPDATE.bat setup.sh terminal/setup.py docs/SOURCE_INSTALL.md
  echo "--- git ls-files count / added fork files ---"
  git ls-files | wc -l
  git ls-files | grep -E "^(CXS_SEAL4.md|data/seal4/|engine/include/strata/kernels/kv_seal4_|engine/src/qwen35/q36_seal4_)"
  echo "--- git pull --ff-only (what setup.py --update would run first) ---"
  echo "branch.turbo-steel.remote=$(git config --get branch.turbo-steel.remote) branch.turbo-steel.merge=$(git config --get branch.turbo-steel.merge)"
  timeout 120 git pull --ff-only 2>&1 | head -10
  echo "pull_exit=${PIPESTATUS[0]}"
}

build_engine() {
  cd "$DEST" || exit 1
  B="$DEST/build/engine/build-q36"
  log "=== configure + build strata-q36 (SOURCE_INSTALL.md direct NVIDIA build, Ninja, sm86) ==="
  # WSL interop appends the long Windows PATH (/mnt/c/...) to PATH; cmake's find_program
  # stats every PATH entry over 9p and stalls for many minutes. Use a Linux-only PATH.
  export PATH="/usr/local/cuda/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
  echo "PATH=$PATH"
  rm -rf "$B"
  mkdir -p "$B"
  cmake -G Ninja -S "$DEST/engine" -B "$B" \
    -DCMAKE_BUILD_TYPE=Release \
    -DSTRATA_ENABLE_CUDA=ON \
    -DCMAKE_CUDA_ARCHITECTURES=86 \
    -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc 2>&1 | tail -25
  echo "cmake_configure_exit=${PIPESTATUS[0]}"
  log "=== build target strata-q36 ==="
  cmake --build "$B" --target strata-q36 -j 2>&1 | tail -40
  echo "cmake_build_exit=${PIPESTATUS[0]}"
  ls -la "$B/strata-q36" 2>&1
  sha256sum "$B/strata-q36" 2>&1
}

smoke() {
  cd "$DEST" || exit 1
  ENGINE="$DEST/build/engine/build-q36/strata-q36"
  log "=== smoke: --help / --version (engine CLI options) ==="
  timeout 30 "$ENGINE" --help 2>&1 | head -12
  echo "help_exit=${PIPESTATUS[0]}"
  timeout 30 "$ENGINE" --version 2>&1 | head -5
  echo "version_exit=${PIPESTATUS[0]}"
  log "=== smoke: serve READY + one GEN on GPU1 (local model, no download) ==="
  echo "model: $MODEL"
  echo "cwd for default table lookup: $DEST"
  mkdir -p "$DEST/build/seal4"
  cp -f "$DEST/data/seal4/cptc_L10_b4_table.bin" "$DEST/build/seal4/cptc_L10_b4_table.bin"
  python3 /mnt/c/CX-S/build/release/smoke_serve_oneclick.py "$DEST" fp16 seal4_q4 seal4_lossless 2>&1 || true
}

case "$STAGE" in
  git) git_checks ;;
  build) build_engine ;;
  smoke) smoke ;;
  all) git_checks; build_engine; smoke ;;
  *) echo "unknown stage $STAGE" >&2; exit 2 ;;
esac
