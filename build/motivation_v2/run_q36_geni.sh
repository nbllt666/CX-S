#!/usr/bin/env bash
set -u
OUT=/mnt/c/CX-S/data/reports/motivation_v2
IDS=$(python3 -c 'import json; print(",".join(map(str,json.load(open("/mnt/c/CX-S/data/reports/motivation_v2/image_prompt.json"))["ids"])))')
/usr/bin/time -v /mnt/c/CX-S/build/engine/strata-q36 \
  --native /opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf \
  --gpu 1 --chunk 512 --max-context 512 --kv int8 --mtp 0 \
  --expert-vram 8 --fixed-experts --vision \
  --emb "$OUT/probe_shapes_a.sve" --tokens "$IDS" --n 8 \
  > "$OUT/q36_geni_stdout.log" 2> "$OUT/q36_geni_stderr.log"
rc=$?
echo "rc=$rc"
cat "$OUT/q36_geni_stdout.log"
tail -30 "$OUT/q36_geni_stderr.log"
exit "$rc"
