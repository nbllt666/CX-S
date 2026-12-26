"""vLLM general plugin: 抓取指定 decoder 层输出残差流（默认 HF hidden_states[20] 对应 layers[19] 结束）。

仅当环境变量 CXS_SPOOL_DIR 存在时启用，离线 LLM.generate(enforce_eager=True) 使用。
每个 TP rank 都会写自己的 records_l{layer}_pid{pid}.bin，driver 端按 req_id 去重。

记录二进制格式（little-endian）:
  u16 req_id_len | req_id utf8 | i32 n_prompt_tokens | i32 n_positions_used | f32 token_norm_median | f32 vec[2048]

支持 chunked prefill：按 req 累积（跨 step），在 prompt 最后一块时落盘一行。
"""
from __future__ import annotations

import inspect
import os
import struct
import threading
import time

_LOCK = threading.Lock()
_S = {
    "patched": False,
    "orig": None,
    "hook_handle": None,
    "layer_name": None,
    "log_once": set(),
}
_CUR = {"armed": False, "combined": None}
_ACC: dict[str, dict] = {}


def _spool_dir() -> str:
    return os.environ.get("CXS_SPOOL_DIR") or ""


def _log(msg: str) -> None:
    d = _spool_dir()
    if not d:
        return
    try:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "plugin.log"), "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] pid={os.getpid()} {msg}\n")
    except Exception:
        pass


def _log_once(key: str, msg: str) -> None:
    if key in _S["log_once"]:
        return
    _S["log_once"].add(key)
    _log(msg)


def register():
    """entry point: vllm.plugins.load_general_plugins() 在每个进程调用一次。"""
    if _S["patched"] or not _spool_dir():
        return
    try:
        from vllm.v1.worker.gpu.model_runner import GPUModelRunner
    except Exception as exc:  # noqa: BLE001
        _log(f"register: import GPUModelRunner failed: {type(exc).__name__}: {exc}")
        return
    if _S["orig"] is None:
        _S["orig"] = GPUModelRunner.execute_model
    GPUModelRunner.execute_model = _patched_execute_model
    _S["patched"] = True
    _log(f"register: patched GPUModelRunner.execute_model (pid={os.getpid()})")


def _target_layer_idx() -> int:
    return int(os.environ.get("CXS_LAYER_IDX", "19"))


def _find_layer(model):
    suffix = f"layers.{_target_layer_idx()}"
    for name, mod in model.named_modules():
        if name == suffix or name.endswith("." + suffix):
            return name, mod
    return None, None


def _ensure_hook(runner) -> bool:
    if _S["hook_handle"] is not None:
        return True
    name, mod = _find_layer(runner.model)
    if mod is None:
        _log_once("nolayer", f"target layer layers.{_target_layer_idx()} not found")
        return False

    def _hook(_module, _inputs, output):
        if not _CUR["armed"]:
            return None
        try:
            if isinstance(output, tuple):
                if len(output) >= 2 and output[1] is not None:
                    combined = output[0] + output[1]
                else:
                    combined = output[0]
            else:
                combined = output
            _CUR["combined"] = combined
        except Exception as exc:  # noqa: BLE001
            _log_once("hookerr", f"hook error: {type(exc).__name__}: {exc}")
        return None

    _S["hook_handle"] = mod.register_forward_hook(_hook)
    _S["layer_name"] = name
    _log(f"installed forward hook on {name} (class={type(mod).__name__})")
    return True


def _flush(runner, spool: str) -> None:
    import numpy as np
    import torch

    combined = _CUR.get("combined")
    _CUR["combined"] = None
    if combined is None:
        _log_once("nocap", "armed step finished but no hidden captured")
        return
    state = getattr(runner, "execute_model_state", None)
    ib = getattr(state, "input_batch", None)
    if ib is None:
        _log_once("noib", "no execute_model_state.input_batch")
        return
    try:
        h = combined[: ib.num_tokens].to(torch.float32)
        req_ids = list(ib.req_ids)
        n_sched = np.asarray(ib.num_scheduled_tokens, dtype=np.int64)
        qstart = np.asarray(ib.query_start_loc_np, dtype=np.int64)
        pl = getattr(ib, "prefill_len_np", None)
        prefill_len = np.asarray(pl, dtype=np.int64) if pl is not None else None
        cp = getattr(ib, "num_computed_prefill_tokens_np", None)
        if cp is None:
            cp = getattr(ib, "num_computed_tokens_np", None)
        computed = np.asarray(cp, dtype=np.int64) if cp is not None else None
        ip = getattr(ib, "is_prefilling_np", None)
        is_pref = np.asarray(ip, dtype=bool) if ip is not None else None
    except Exception as exc:  # noqa: BLE001
        _log_once("ibfail", f"input_batch access failed: {type(exc).__name__}: {exc}")
        return

    token_start = int(os.environ.get("CXS_TOKEN_START", "50"))
    layer_idx = _target_layer_idx()
    finished = []
    skipped = 0
    for i, rid in enumerate(req_ids):
        if str(rid).startswith("_"):
            continue  # vLLM 启动期 warmup 假请求（_v2_mixed_warmup_prefill_*）
        n = int(n_sched[i])
        and_prefill = True if is_pref is None else bool(is_pref[i])
        if not and_prefill or n <= 0:
            continue
        start = int(qstart[i])
        pos0 = int(computed[i]) if computed is not None else 0
        last_pos = pos0 + n - 1  # 本 step 覆盖的绝对位置范围 [pos0, pos0+n-1]
        if last_pos < token_start:
            skipped += 1
            continue
        local_a = max(0, token_start - pos0)
        seg = h[start + local_a : start + n]
        acc = _ACC.get(rid)
        if acc is None:
            acc = {"sum": torch.zeros(seg.shape[1], dtype=torch.float32, device=seg.device), "count": 0, "norms": []}
            _ACC[rid] = acc
        acc["sum"] += seg.sum(dim=0)
        acc["count"] += int(seg.shape[0])
        acc["norms"].append(seg.norm(dim=-1).to("cpu", dtype=torch.float32))
        done = prefill_len is None or (pos0 + n) >= int(prefill_len[i])
        if done:
            vec = (acc["sum"] / max(acc["count"], 1)).to("cpu").numpy().astype("<f4")
            norms = torch.cat(acc["norms"]).numpy() if acc["norms"] else np.zeros(0, dtype="float32")
            tnorm = float(np.median(norms)) if norms.size else float("nan")
            prompt_n = int(prefill_len[i]) if prefill_len is not None else pos0 + n
            finished.append((rid, prompt_n, int(acc["count"]), tnorm, vec))
            del _ACC[rid]
    if skipped:
        _log_once("skipped", f"skipped {skipped} short prefill slices (<= token_start)")
    if not finished:
        return
    out_path = os.path.join(spool, f"records_l{layer_idx}_pid{os.getpid()}.bin")
    with _LOCK:
        with open(out_path, "ab") as f:
            for rid, n_prompt, npos, tnorm, vec in finished:
                rb = rid.encode("utf-8")
                f.write(struct.pack("<H", len(rb)))
                f.write(rb)
                f.write(struct.pack("<iif", int(n_prompt), int(npos), float(tnorm)))
                f.write(vec.tobytes())
    _log(f"flushed {len(finished)} reqs (acc_pending={len(_ACC)}) -> {os.path.basename(out_path)}")


def _patched_execute_model(self, scheduler_output, *args, **kwargs):
    orig = _S["orig"]
    try:
        sig = inspect.signature(orig)
        bound = sig.bind_partial(self, scheduler_output, *args, **kwargs)
        a = bound.arguments
        dummy = bool(a.get("dummy_run", False))
        is_profile = bool(a.get("is_profile", False))
    except Exception:  # noqa: BLE001
        dummy = bool(kwargs.get("dummy_run", False))
        is_profile = bool(kwargs.get("is_profile", False))
    armed = (not dummy) and (not is_profile) and bool(_spool_dir())
    if armed:
        if _ensure_hook(self):
            _CUR["combined"] = None
            _CUR["armed"] = True
        else:
            armed = False
    out = None
    try:
        out = orig(self, scheduler_output, *args, **kwargs)
    finally:
        _CUR["armed"] = False
    if armed:
        try:
            _flush(self, _spool_dir())
        except Exception as exc:  # noqa: BLE001
            _log(f"flush failed: {type(exc).__name__}: {exc}")
    return out
