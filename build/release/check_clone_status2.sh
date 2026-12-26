#!/usr/bin/env bash
set -u
cd /root/release/strata-oneclick-test || exit 1
git update-index --refresh >/dev/null 2>&1 || true
echo "after_refresh_porcelain=$(git status --porcelain | wc -l)"
echo "diff_names=$(git diff --name-only | wc -l)"
git diff --name-only | head -3
echo "--- ls-files -v nonH ---"
git ls-files -v | grep -v '^H ' | head -3
echo "--- stat sample ---"
stat -c '%a %n' .gitattributes setup.sh terminal/setup.py | head -3
git ls-files -s .gitattributes setup.sh | head -2
echo "--- second status ---"
echo "second_porcelain=$(git status --porcelain | wc -l)"
