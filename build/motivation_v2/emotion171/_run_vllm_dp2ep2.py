import subprocess
import sys

LOG = "/mnt/c/CX-S/data/reports/motivation_v2/vllm_w4a16_8001.log"
MODEL = "/root/models/Qwen3.6-35B-A3B-W4A16"
inner = (
    f"rm -f {LOG}; "
    "cd /mnt/c/CX-S && exec env HF_HUB_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0 "
    "CUDA_VISIBLE_DEVICES=0,1 /opt/vv/bin/vllm serve /root/models/Qwen3.6-35B-A3B-W4A16 "
    "--served-model-name qwen36-w4a16 --host 127.0.0.1 --port 8001 "
    "--data-parallel-size 2 --tensor-parallel-size 1 --enable-expert-parallel "
    "--all2all-backend allgather_reducescatter --expert-placement-strategy linear "
    "--kv-cache-dtype nvfp4 --max-model-len 2048 --gpu-memory-utilization 0.90 "
    "--enforce-eager --trust-remote-code --language-model-only "
    "--max-num-seqs 128 --max-num-batched-tokens 8192 "
    f"> {LOG} 2>&1"
)
p = subprocess.Popen(["wsl.exe", "-d", "Ubuntu-24.04", "-u", "root", "--", "bash", "-lc", inner])
print("wsl_pid", p.pid, "mode DP2+EP2+nvfp4", flush=True)
rc = p.wait()
print("vllm_dp2ep2_wsl_exit", rc, flush=True)
sys.exit(rc)
