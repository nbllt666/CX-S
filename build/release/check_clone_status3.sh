#!/usr/bin/env bash
set -u
cd /root/release/strata-oneclick-test || exit 1
echo "--- porcelain v2 sample ---"
git status --porcelain=v2 | head -4
echo "--- file vs index for .gitattributes ---"
echo "index_blob=$(git rev-parse :.gitattributes)"
echo "index_size=$(git cat-file -s :.gitattributes)"
echo "wt_size=$(stat -c %s .gitattributes)"
echo "hash_object=$(git hash-object .gitattributes)"
echo "hash_object_worktree=$(git hash-object --path=.gitattributes .gitattributes)"
echo "--- config show-origin ---"
git config --show-origin --list | grep -viE "remote|branch|url" | head -30
echo "--- attributes ---"
cat .git/info/attributes 2>/dev/null | head -5
echo "--- check-attr ---"
git check-attr -a -- .gitattributes | head -5
echo "--- core.attributesfile? ---"
git config --get core.attributesfile
echo "--- .git/index mtime / size ---"
stat -c '%y %s' .git/index
