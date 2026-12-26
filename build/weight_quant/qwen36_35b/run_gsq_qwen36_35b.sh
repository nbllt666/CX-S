#!/usr/bin/env bash
# T7 35B 脚本就绪 — Qwen3.6-35B-A3B GSQ 4-bit 自动量化（本地不执行：not_run_local_hw_limit）
#
# 前置条件（目标机，需 4×H200 级或等价显存；本机 2×RTX 3080 20GB 不满足）：
#   1) /root/quant/GSQ 已按 GSQ README 安装隔离环境（venv 路径可覆盖 VENV_PATH）
#   2) GSQ_MODEL_NAME 指向可加载的 Qwen3.6-35B-A3B（HF id 或本地权重目录）
#   3) HF_ENDPOINT（如需镜像）与 HF_HOME/HF_DATASETS_CACHE 配置正确
#   4) 目标机磁盘与 GPU 显存满足 resource_requirements.md
#
# 用法（目标机示例）：
#   GSQ_MODEL_NAME=/path/or/Qwen/Qwen3.6-35B-A3B NPROC=4 \
#   GSQ_RUNTIME=/scratch/gsq_qwen36 bash run_gsq_qwen36_35b.sh
#
# 注意：本地 2×3080 仅生成脚本，未执行训练。脚本默认 NPROC=4（4×H200 级）。

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GSQ_REPO="${GSQ_REPO:-/root/quant/GSQ}"
VENV_PATH="${VENV_PATH:-/root/quant/venv}"
export GSQ_RUNTIME="${GSQ_RUNTIME:-/scratch/gsq_qwen36}"
export GSQ_MODEL_NAME="${GSQ_MODEL_NAME:-Qwen/Qwen3.6-35B-A3B}"
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
export HF_HOME="${HF_HOME:-${GSQ_RUNTIME}/hf_home}"
export HF_DATASETS_CACHE="${HF_DATASETS_CACHE:-${HF_HOME}/datasets}"
CONFIG_FILE="${CONFIG_FILE:-${SCRIPT_DIR}/qwen36_35b_gsq4.yaml}"
NPROC="${NPROC:-4}"

echo "=== T7 35B GSQ 4-bit (not_run_local_hw_limit) ==="
echo "config=${CONFIG_FILE}"
echo "model=${GSQ_MODEL_NAME}"
echo "GSQ_RUNTIME=${GSQ_RUNTIME}"
echo "NPROC=${NPROC}"
echo "HF_ENDPOINT=${HF_ENDPOINT}"
nvidia-smi -L || true

if [ ! -d "${GSQ_REPO}" ]; then
  echo "ERROR: GSQ repo not found: ${GSQ_REPO}" >&2
  exit 2
fi
if [ ! -f "${CONFIG_FILE}" ]; then
  echo "ERROR: config not found: ${CONFIG_FILE}" >&2
  exit 2
fi
if [ -d "${VENV_PATH}" ]; then
  # shellcheck disable=SC1091
  source "${VENV_PATH}/bin/activate"
else
  echo "ERROR: isolated venv not found: ${VENV_PATH}" >&2
  exit 2
fi

mkdir -p "${GSQ_RUNTIME}/checkpoints" "${GSQ_RUNTIME}/logs" "${GSQ_RUNTIME}/cache"
cd "${GSQ_REPO}"

# 等价于 scripts/run.sh（CONFIG_FILE 指向本目录 4-bit 配置，NPROC=4）
CONFIG_FILE="${CONFIG_FILE}" NPROC="${NPROC}" VENV_PATH="${VENV_PATH}" bash scripts/run.sh

# 量化完成后组装 compressed-tensors checkpoint：
#   python save_model.py --config "${CONFIG_FILE}" \
#     --out-dir "${GSQ_RUNTIME}/checkpoints/qwen36-35b-gsq4-assembled"
echo "GSQ training finished. Next: save_model.py assembly (see README.md), then validation_checklist.md."
