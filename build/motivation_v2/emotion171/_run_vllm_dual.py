import subprocess
import sys

LOG1 = "/mnt/c/CX-S/data/reports/motivation_v2/vllm_w4a16_8001.log"
LOG2 = "/mnt/c/CX-S/data/reports/motivation_v2/vllm_w4a16_8002.log"
MODEL = "/root/models/Qwen3.6-35B-A3B-W4A16"
COMMON = (
    "--served-model-name qwen36-w4a16 --host 127.0.0.1 "
    "--tensor-parallel-size 1 --max-model-len 2048 --gpu-memory-utilization 0.92 "
    "--offload-group-size 10 --offload-num-in-group 3 --offload-prefetch-step 1 "
    "--enforce-eager --trust-remote-code --language-model-only "
    "--max-num-seqs 64 --max-num-batched-tokens 4096"
)
inner = (
    f"rm -f {LOG1} {LOG2}; cd /mnt/c/CX-S && "
    f"env HF_HUB_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0 CUDA_VISIBLE_DEVICES=0 "
    f"/opt/vv/bin/vllm serve {MODEL} {COMMON} --port 8001 > {LOG1} 2>&1 & P1=$!; "
    f"env HF_HUB_OFFLINE=1 VLLM_USE_FLASHINFER_SAMPLER=0 CUDA_VISIBLE_DEVICES=1 "
    f"/opt/vv/bin/vllm serve {MODEL} {COMMON} --port 8002 > {LOG2} 2>&1 & P2=$!; "
    "echo dual_pids $P1 $P2; "
    "trap 'kill $P1 $P2 2>/dev/null' TERM INT EXIT; "
    "wait"
)
p = subprocess.Popen(["wsl.exe", "-d", "Ubuntu-24.04", "-u", "root", "--", "bash", "-lc", inner])
print("wsl_pid", p.pid, flush=True)
rc = p.wait()
print("vllm_dual_wsl_exit", rc, flush=True)
sys.exit(rc)
