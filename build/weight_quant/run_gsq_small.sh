#!/usr/bin/env bash
# T7 Qwen3-0.6B GSQ 4-bit 自动量化 + compressed-tensors 组装 + 反量化路径评测（可复现）
#
# 用法（WSL root）：
#   wsl -u root -d Ubuntu-24.04 -e bash /mnt/c/CX-S/build/weight_quant/run_gsq_small.sh
#
# 说明：
#   - 仅使用 GPU0（CUDA_VISIBLE_DEVICES=0），运行前检查 GPU0 空闲显存；
#   - 训练通过 run_gsq_small.py 注入 T6 本地 c4 切片（不修改 GSQ 仓库源码）；
#   - 配置为仓库 verify/smoke 规模（num_epochs=1, 32 train / 8 val / 16 GPTQ, len 512），
#     属 smoke 规模偏差，报告中如实记录；
#   - RCO 未运行（GSQ 统一 4-bit 不需要 RCO 分配，且 RCO 与 GSQ 无自动集成）。

set -euo pipefail

ROOT=/mnt/c/CX-S
WQ_DIR="${ROOT}/build/weight_quant"
REPORT_DIR="${ROOT}/data/reports/weight_quant"
CFG="${WQ_DIR}/configs/qwen3_06b_gsq4.yaml"
GSQ_REPO="${GSQ_REPO:-/root/quant/GSQ}"
VENV_PY="${VENV_PY:-/root/quant/venv/bin/python}"
CKPT_DIR="${CKPT_DIR:-/root/quant/gsq_ckpt/qwen3-06b-gsq4}"
OUT_DIR="${OUT_DIR:-/root/quant/checkpoints/qwen3_06b_gsq4}"

mkdir -p "${REPORT_DIR}" /root/quant/checkpoints /root/quant/gsq_logs /root/quant/gsq_ckpt

echo "=== [1/4] preflight: GPU0 free memory ==="
nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv,noheader
# 可选人工确认：若 GPU0 空闲不足 12 GB，停止（避免抢其他卡/任务）
FREE_MB=$(nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits | awk -F', ' '$1==0 {print $2}')
echo "GPU0 free MiB = ${FREE_MB}"
if [ "${FREE_MB}" -lt 12288 ]; then
  echo "ERROR: GPU0 free < 12 GiB (${FREE_MB} MiB); stop to avoid contention." >&2
  exit 3
fi

echo "=== [2/4] GSQ 4-bit training on GPU0 ==="
TRAIN_LOG="${REPORT_DIR}/gsq_small_train.log"
{
  echo "=== T7 GSQ 4-bit small model training (run_gsq_small.sh) ==="
  echo "start_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "git_head=$(git -C "${GSQ_REPO}" rev-parse HEAD)"
  echo "git_status_dirty=$(git -C "${GSQ_REPO}" status --porcelain | wc -l)"
  echo "config=${CFG}"
  echo "CUDA_VISIBLE_DEVICES=0"
  nvidia-smi --query-gpu=index,name,memory.used,memory.total,utilization.gpu --format=csv
  echo "---"
} > "${TRAIN_LOG}" 2>&1
cd "${GSQ_REPO}"
set +e
CUDA_VISIBLE_DEVICES=0 HF_HUB_OFFLINE=1 "${VENV_PY}" "${WQ_DIR}/run_gsq_small.py" --config "${CFG}" >> "${TRAIN_LOG}" 2>&1
RC=$?
set -e
{
  echo "---"
  echo "end_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "exit_code=${RC}"
  nvidia-smi --query-gpu=index,name,memory.used,memory.total,utilization.gpu --format=csv
} >> "${TRAIN_LOG}" 2>&1
echo "training exit_code=${RC} (log: ${TRAIN_LOG})"
[ "${RC}" -eq 0 ] || exit "${RC}"

echo "=== [3/4] assemble compressed-tensors checkpoint ==="
SAVE_LOG="${REPORT_DIR}/gsq_small_save.log"
cd "${GSQ_REPO}"
"${VENV_PY}" "${GSQ_REPO}/save_model.py" --config "${CFG}" --out-dir "${OUT_DIR}" > "${SAVE_LOG}" 2>&1
echo "save_model ok (log: ${SAVE_LOG})"

RUN_DIR="$(ls -1dt "${CKPT_DIR}"/*/ | head -n 1)"
"${VENV_PY}" "${WQ_DIR}/summarize_gsq_checkpoint.py" \
  --ct-dir "${OUT_DIR}" \
  --run-dir "${RUN_DIR}" \
  --config "${CFG}" \
  --gsq-commit "$(git -C "${GSQ_REPO}" rev-parse HEAD)" \
  --out "${REPORT_DIR}/gsq_small_checkpoint_manifest.json"

echo "=== [4/4] dequantized path evaluation vs BF16 baseline ==="
EVAL_LOG="${REPORT_DIR}/gsq_small_eval.log"
CUDA_VISIBLE_DEVICES=0 "${VENV_PY}" "${WQ_DIR}/eval_quant_model.py" \
  --ct-dir "${OUT_DIR}" \
  --base-model /root/quant/models/Qwen3-0.6B \
  --prompts "${WQ_DIR}/eval_prompts_v1.json" \
  --out "${REPORT_DIR}/gsq_small_dequant_eval.json" \
  > "${EVAL_LOG}" 2>&1
echo "eval ok (log: ${EVAL_LOG})"
echo "ALL DONE"
