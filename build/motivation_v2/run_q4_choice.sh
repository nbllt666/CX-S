#!/usr/bin/env bash
set -u
OUT=/mnt/c/CX-S/data/reports/motivation_v2
IDS=$(python3 -c 'import json; print(",".join(map(str,json.load(open("/mnt/c/CX-S/data/reports/motivation_v2/choice_prompt.json"))["ids"])))')
echo "ids_len=${#IDS}"
/usr/bin/time -v /mnt/c/CX-S/build/engine/strata-q36 \
  --native /opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf \
  --gpu 1 --chunk 512 --max-context 512 --kv int8 --mtp 0 \
  --expert-vram 8 --fixed-experts --tokens "$IDS" --n 1 \
  --dump-full-logits "$OUT/q4_choice_logits.f32" \
  > "$OUT/q4_choice_stdout.log" 2> "$OUT/q4_choice_stderr.log"
rc=$?
echo "rc=$rc"
cat "$OUT/q4_choice_stdout.log"
tail -25 "$OUT/q4_choice_stderr.log"
ls -l "$OUT/q4_choice_logits.f32" 2>&1
exit "$rc"
