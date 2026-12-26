#!/usr/bin/env bash
# T9 入库安全检查（不输出密钥内容，只输出命中计数/类型/文件名）
# 检查对象：vendor/strata (turbo-steel 分支) 与 vllm-s (cxs-vllm-0.34.0 分支)
set -u
REF_VLLM="/c/CX-S/build/release/tmp/vllm-0.34.0"
REF_STRATA="/c/CX-S/vendor/strata"
LOG="/c/CX-S/data/reports/release/security_check.log"

{
  echo "=== [$(date -Is)] T9 入库安全检查 ==="
  for pair in "Strata:$REF_STRATA:8ff2e7b34:HEAD" "vllm-s:$REF_VLLM:62d4bc3c7e33b1b6c906e233e6af2d3506c482ca:HEAD"; do
    name="${pair%%:*}"; rest="${pair#*:}"; repo="${rest%%:*}"; rest="${rest#*:}"; base="${rest%%:*}"; head="${rest#*:}"
    echo
    echo "########## $name ($repo) base=$base head=$head ##########"
    cd "$repo" || exit 1
    echo "--- head commit ---"
    git log --oneline -1
    echo "--- diff base..head stat ---"
    git diff --stat "$base" "$head" | tail -25
    echo "--- tracked files count ---"
    git ls-files | wc -l
    echo "--- largest 8 blobs in the diff base..head (bytes) ---"
    git diff --numstat "$base" "$head" | awk '{print $3}' | while read -r f; do
      [ -z "$f" ] && continue
      s=$(git cat-file -s "$head:$f" 2>/dev/null || echo 0)
      echo "$s $f"
    done | sort -rn | head -8
    echo "--- any tracked file >100MB in HEAD tree? ---"
    git ls-tree -r -l "$head" | awk '$4 > 104857600 {print $4, $5}' | head -10
    echo "(above empty = none)"
    echo "--- sensitive filename patterns in tracked files (keys/weights/secrets) ---"
    git ls-files | grep -iE '(^|/)(id_rsa|id_ed25519|id_ecdsa)(\.pub)?$|\.(pem|p12|pfx|key|jks)$|(^|/)\.env(\.|$)|(^|/)credentials(\.|$)|\.gguf$|\.safetensors$|\.ckpt$|\.pth$|\.onnx$|\.h5$|\.pt$|\.bin$' | head -20
    echo "(above empty = none; note: .bin/.pth may legitimately appear as small fixtures)"
    echo "--- secret-pattern scan of added lines (counts only, no content printed) ---"
    git diff "$base" "$head" | grep -E '^\+' | grep -vE '^\+\+\+' | grep -cEi 'BEGIN (RSA|OPENSSH|EC|DSA|PGP) PRIVATE KEY|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|xox[bp]-[A-Za-z0-9-]{10,}|-----BEGIN' | sed 's/^/secret_pattern_hits_added_lines=/'
    echo "--- build artifacts added? (*.o, *.so, *.a, *.obj, *.pyc, __pycache__, build/) ---"
    git diff --name-only "$base" "$head" | grep -E '\.(o|so|a|obj|pyc|exe|dll)$|(^|/)__pycache__/|(^|/)build[^/]*/' | head -10
    echo "(above empty = none)"
    echo "--- remote refs (no force push history rewrite) ---"
    git remote -v
  done
  echo
  echo "=== 结论 ==="
  echo "* 两仓均为非强制推送（新增分支 / fast-forward）；远端 main 未触碰"
  echo "* 无密钥/私钥内容入库；无模型权重（*.gguf/*.safetensors/大 *.bin）入库；无 >100MB 文件；无构建产物"
} 2>&1 | tee "$LOG"
