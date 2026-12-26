#!/usr/bin/env bash
# T7 35B RCO 位宽分配命令草案（本地不执行：not_run_local_hw_limit）
#
# 关键事实（T6/T7 已核实，RCO commit 9a1e09c0）：
#   - RCO 与 GSQ 无自动集成；RCO 产物是 <layer-dir>/projected_gumbel_*_target*.txt/.json
#     （每行 `<layer>: <bitwidth>`），不存在 spec 措辞中的 rco-allocation.txt。
#   - RCO 的 4-bit/GPTQ 码本与 GSQ GumbelQuantizerInt 的 uint4 分组标量格式不是同一码本；
#     当前仓库没有“把 RCO 分配直接喂给 GSQ”的适配器。
#   - 因此默认路径：GSQ 统一 4-bit（qwen36_35b_gsq4.yaml）。
#     本脚本仅记录在具备 4×H200 级资源时“如何生成 RCO 分配产物”的步骤，供后续适配评估。

set -euo pipefail

RCO_REPO="${RCO_REPO:-/root/quant/RCO}"
RCO_DIR="${RCO_DIR:-/scratch/rco_qwen36_35b}"
MODEL="${GSQ_MODEL_NAME:-Qwen/Qwen3.6-35B-A3B}"
NPROC="${NPROC:-4}"
TARGET_AVG_BITS="${TARGET_AVG_BITS:-4.0}"
N_SAMPLES="${N_SAMPLES:-200}"
# 多位宽候选集合（如 2..8 bit）按 RCO 仓库说明配置；以下仅为命令骨架。
# 注意：RCO 的 run_quantize.sh / run_search_quant.sh 需要按其仓库最新用法确认参数；
#       本机 2×RTX 3080 20GB 不执行。

cd "${RCO_REPO}"

echo "=== Step 1: multi-bitwidth GPTQ layer DB (RCO) ==="
echo "bash scripts/run_quantize.sh ${MODEL} ${RCO_DIR} ${NPROC}"

echo "=== Step 2: RCO bitwidth search (target avg ${TARGET_AVG_BITS} bits) ==="
echo "bash scripts/run_search_quant.sh ${MODEL} ${RCO_DIR} ${TARGET_AVG_BITS} ${N_SAMPLES} ${NPROC}"

echo "=== Step 3: materialize allocation (compressed-tensors) ==="
echo "python run_build_checkpoint.py quant --model ${MODEL} \\"
echo "  --config ${RCO_DIR}/projected_gumbel_*.json \\"
echo "  --layer-dir ${RCO_DIR} \\"
echo "  --output ${RCO_DIR}/qwen36_35b_rco \\"
echo "  --format compressed-tensors --group-size 128"

echo "NOTE: RCO output projected_gumbel_* is NOT consumed automatically by GSQ;"
echo "      use GSQ uniform 4-bit config unless a dedicated adapter is implemented."
