#!/usr/bin/env bash
# T9 发布/推送脚本（Git Bash on Windows；使用 Windows 侧 ~/.ssh 的既有 SSH 身份）
#
# 作用：把两个已提交的发布分支以「非强制」方式推送到各自远端，并记录 ls-remote / push 日志。
#   * Strata:  /c/CX-S/vendor/strata  main -> turbo-steel 的 refs/heads/turbo-steel
#   * vllm-s:  /c/CX-S/build/release/tmp/vllm-0.34.0  cxs-vllm-0.34.0 -> vllm-s 的 refs/heads/cxs-vllm-0.34.0
#
# 安全约束：
#   * 不使用 --force / --force-with-lease；远端 main 是上游镜像，不触碰；
#   * 本地 vendor/strata 是基于上游 v0.2.27 的浅历史 fork（3 个本地 commit + 1 个 T9 commit），
#     与 turbo-steel 远端 main（上游 Dec-19 历史）分叉，故推到独立分支 turbo-steel（不覆盖 upstream 历史）；
#   * vllm-s 本地克隆是 upstream tag v0.34.0（浅克隆）+ 1 个派生 commit，推到独立分支 cxs-vllm-0.34.0。
#
# 用法：bash build/release/push_release.sh [strata|vllm|all]
set -uo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="$REPO/data/reports/release"
STRATA="$REPO/vendor/strata"
VLLM="$(cd "$REPO/build/release/tmp" 2>/dev/null && pwd)/vllm-0.34.0"
WHAT="${1:-all}"

push_strata() {
  local log="$OUT/strata_push.log"
  cd "$STRATA" || exit 1
  {
    echo "=== [$(date -Is)] Strata push to turbo-steel (re-run via push_release.sh) ==="
    echo "local HEAD: $(git rev-parse HEAD)"
    echo "branch: $(git symbolic-ref --short HEAD)"
    echo "origin: $(git remote get-url origin)"
    echo "turbo-steel: $(git remote get-url turbo-steel)"
    echo "--- git ls-remote turbo-steel (before) ---"
    GIT_TERMINAL_PROMPT=0 git ls-remote turbo-steel 2>&1 | head -20
    echo "--- git push turbo-steel main:refs/heads/turbo-steel (non-force) ---"
    GIT_TERMINAL_PROMPT=0 git push turbo-steel main:refs/heads/turbo-steel 2>&1
    echo "push_exit=$?"
    echo "--- git ls-remote turbo-steel (after) ---"
    GIT_TERMINAL_PROMPT=0 git ls-remote turbo-steel 2>&1 | head -20
  } 2>&1 | tee -a "$log"
}

push_vllm() {
  local log="$OUT/vllm_s_push.log"
  [ -d "$VLLM/.git" ] || { echo "vllm-s working clone not found at $VLLM" >&2; return 1; }
  cd "$VLLM" || exit 1
  {
    echo "=== [$(date -Is)] vllm-s push (re-run via push_release.sh) ==="
    echo "local HEAD: $(git rev-parse HEAD)"
    echo "branch: $(git symbolic-ref --short HEAD)"
    echo "upstream origin: $(git remote get-url origin)"
    echo "vllm-s remote: $(git remote get-url vllm-s)"
    echo "--- git ls-remote vllm-s (before) ---"
    GIT_TERMINAL_PROMPT=0 git ls-remote vllm-s 2>&1 | head -20
    echo "--- git push vllm-s cxs-vllm-0.34.0:refs/heads/cxs-vllm-0.34.0 (non-force) ---"
    GIT_TERMINAL_PROMPT=0 git push vllm-s cxs-vllm-0.34.0:refs/heads/cxs-vllm-0.34.0 2>&1
    echo "push_exit=$?"
    echo "--- git ls-remote vllm-s (after) ---"
    GIT_TERMINAL_PROMPT=0 git ls-remote vllm-s 2>&1 | head -20
  } 2>&1 | tee -a "$log"
}

case "$WHAT" in
  strata) push_strata ;;
  vllm) push_vllm ;;
  all) push_strata; push_vllm ;;
  *) echo "unknown target: $WHAT (strata|vllm|all)" >&2; exit 2 ;;
esac
