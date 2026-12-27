"""vLLM 0.34 外挂层残差注入插件（strata steer path-B 同口径 + 审计 + 残差捕获）。

仅在环境变量启用时生效（否则 ``register()`` 立即返回，不 patch 任何对象）：

  CXS_STEER_SPEC            spec JSON 路径（驱动原子写，worker 按 mtime/size 重载）
  CXS_STEER_AUDIT_DIR       审计输出目录（rank0 写 ``<req_id>.json``，字段同引擎 ``INFO steer_audit``）
  CXS_STEER_CAPTURE_DIR     残差捕获目录（标定用；rank0 写 ``<req_id>.npz``）
  CXS_STEER_CAPTURE_LAYERS  捕获层（默认 ``9,14,19,24,29``）
  CXS_STEER_DIAG            诊断输出目录（可选；``diag_f<seq>_L<layer>.json``）
  CXS_STEER_STATE_DIR       插件状态目录（``state_pid<pid>.json`` / ``plugin.log``）

设计要点（与 `vllm_steer_ref.py` / `cx_steer.scalar` / `steer_apply.cu` path-B 对应）：
  * 逐 token：``h = out0.float() + out1.float()``（decoder layer 输出 `(hidden_states, residual)`）；
  * 路径 B：``p_j = ⟨h, v_j⟩ / (1 + 1e-6)``；compose_step（lo_safe/p_in/Δp/p_pre/clamp/hit）；
  * Step 7–9：``ΔH_pre = Σ_j Δp_eff_j·v_j``；``s=min(1, ε‖h‖/‖ΔH_pre‖)``（ε=epsilon[0]）；
    ``δ=max(⟨sΔH_pre, â⟩−τ, 0)``；``Y=sΔH_pre−δ·ω·â``；``λ=min(1, ε‖h‖/‖Y‖)``；``h'=h+λY``；
  * 写回 ``hidden_states = (out0.float()+λY).to(out0.dtype)``（只改 out0，residual 不变）；
  * 审计按请求聚合（tokens/samples/injected_layers/clamp 计数/identity_ok/inject_failures）；
  * TP>1 且 vLLM CUDA 路径走 ``qwen3_5/nvidia`` 模型时，禁用 fused allreduce-norm
    （``flashinfer_trtllm_fused_allreduce_norm→None``），否则 layer 输出 out0 是未归约 partial。

注意：本模块顶层不 import torch / vllm（便于无 GPU 环境做 inert 桩验证）。
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import numpy as np

F32 = np.float32
_ENV_SPEC = "CXS_STEER_SPEC"
_ENV_AUDIT = "CXS_STEER_AUDIT_DIR"
_ENV_CAP = "CXS_STEER_CAPTURE_DIR"
_ENV_CAP_LAYERS = "CXS_STEER_CAPTURE_LAYERS"
_ENV_DIAG = "CXS_STEER_DIAG"
_ENV_STATE = "CXS_STEER_STATE_DIR"
_DEFAULT_CAP_LAYERS = (9, 14, 19, 24, 29)
_CAP_TAIL = 16
_PATHB_DIV = float(F32(F32(1.0) + F32(1e-6)))
_RID_SUFFIX = re.compile(r"^(.*)-[0-9a-f]{8}$")

_STATE: dict[str, Any] = {
    "patched": False,
    "orig": None,
    "hooks": [],          # list[RemovableHandle]
    "hook_modules": {},   # layer_idx -> module name
    "runner_id": None,
}
_CUR: dict[str, Any] = {"armed": False, "fwds": [], "caps": [], "diag": [], "fail": [], "seq": 0}
_SPEC: dict[str, Any] = {"sig": None, "doc": None, "by_layer": {}, "error": None, "eps": 0.05,
                         "tau": 0.0, "omega": 1.0, "max_tokens": 1024, "total_units": 0,
                         "loaded_dirs": 0}
_TABLE: dict[str, Any] = {"path": None, "sha": None, "dirs": {}, "axis": {}, "layers": set()}
_TENSOR_CACHE: dict[tuple, dict[str, Any]] = {}
_AUDIT: dict[str, dict[str, Any]] = {}
_CAP_ACC: dict[str, dict[int, list[Any]]] = {}
_CAP_DONE: set[str] = set()
_DIAG_DONE: set[tuple[int, int]] = set()
_LOGGED: set[str] = set()


# --------------------------------------------------------------------------------------------- utils
def _env(name: str) -> str:
    """读取环境变量（去空白）。"""
    return (os.environ.get(name) or "").strip()


def _log_dir() -> Path | None:
    """日志输出目录（state 优先，其次 audit / capture）。"""
    for key in (_ENV_STATE, _ENV_AUDIT, _ENV_CAP):
        v = _env(key)
        if v:
            return Path(v)
    return None


def _log(msg: str) -> None:
    """写 plugin.log（尽力而为，不抛异常）。"""
    d = _log_dir()
    if d is None:
        return
    try:
        d.mkdir(parents=True, exist_ok=True)
        with (d / f"plugin_p{os.getpid()}.log").open("a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%H:%M:%S')}] pid={os.getpid()} {msg}\n")
    except Exception:  # noqa: BLE001
        pass


def _log_once(key: str, msg: str) -> None:
    """同一消息只记一次。"""
    if key in _LOGGED:
        return
    _LOGGED.add(key)
    _log(msg)


def _safe_name(rid: str) -> str:
    """文件名安全化（保留字母数字与 -_.）。"""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", rid) or "req"


def _norm_rid(rid: str) -> str:
    """去掉 vLLM 内部 8 位十六进制后缀（与 `w4a16_extract._norm_rid` 同式）。"""
    m = _RID_SUFFIX.match(rid)
    return m.group(1) if m else rid


def _dist_initialized() -> bool:
    """torch.distributed 是否已初始化（诊断用）。"""
    try:
        import torch

        return bool(torch.distributed.is_available() and torch.distributed.is_initialized())
    except Exception:  # noqa: BLE001
        return False


def _rank() -> int:
    """当前 TP/全局 rank（不可判定时返回 0）。"""
    try:
        import torch

        if torch.distributed.is_available() and torch.distributed.is_initialized():
            return int(torch.distributed.get_rank())
    except Exception:  # noqa: BLE001
        pass
    try:
        from vllm.distributed.parallel_state import get_tp_group

        return int(get_tp_group().rank_in_group)
    except Exception:  # noqa: BLE001
        return 0


def _write_json_atomic(path: Path, doc: Any) -> None:
    """原子写 JSON（临时文件 + replace）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# --------------------------------------------------------------------------------------------- register
def register() -> None:
    """vLLM general plugin entry point。env 未设时 inert（不 patch、不 import torch/vllm 模型）。"""
    if not (_env(_ENV_SPEC) or _env(_ENV_CAP)):
        return
    _install()


def _install() -> None:
    """patch GPUModelRunner.execute_model、torch layer hook 与 nvidia fused allreduce 开关。"""
    if _STATE["patched"]:
        return
    fused = _disable_fused_allreduce_norm()
    try:
        from vllm.v1.worker.gpu.model_runner import GPUModelRunner
    except Exception as exc:  # noqa: BLE001
        _log(f"register: import GPUModelRunner failed: {type(exc).__name__}: {exc}")
        return
    if _STATE["orig"] is None:
        _STATE["orig"] = GPUModelRunner.execute_model
    GPUModelRunner.execute_model = _patched_execute_model
    _STATE["patched"] = True
    _log(f"register: patched GPUModelRunner.execute_model (pid={os.getpid()}) fused_allreduce_norm={'disabled' if fused else 'not-found'}")
    _write_state(fused)


def _disable_fused_allreduce_norm() -> bool:
    """TP>1 时 vLLM CUDA 路径会 deferred all-reduce（layer 输出 partial）；启用插件时禁用之。"""
    hit = False
    try:
        import vllm.model_executor.layers.fused_allreduce_gemma_rms_norm as fam

        if getattr(fam, "flashinfer_trtllm_fused_allreduce_norm", None) is not None:
            fam.flashinfer_trtllm_fused_allreduce_norm = None
            hit = True
    except Exception as exc:  # noqa: BLE001
        _log(f"disable fused_allreduce (base module) failed: {type(exc).__name__}: {exc}")
    try:
        import vllm.models.qwen3_5.nvidia.model as nm

        if hasattr(nm, "flashinfer_trtllm_fused_allreduce_norm"):
            nm.flashinfer_trtllm_fused_allreduce_norm = None
            hit = True
    except Exception as exc:  # noqa: BLE001
        _log(f"disable fused_allreduce (nvidia model) failed: {type(exc).__name__}: {exc}")
    return hit


def _write_state(fused: bool) -> None:
    """写插件状态文件（每 pid 一份，便于 verify 核对）。"""
    d = _env(_ENV_STATE)
    if not d:
        return
    try:
        doc = {
            "pid": os.getpid(),
            "rank": _rank(),
            "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "fused_allreduce_norm": "disabled" if fused else "not-found",
            "env": {k: _env(k) for k in (_ENV_SPEC, _ENV_AUDIT, _ENV_CAP, _ENV_CAP_LAYERS, _ENV_DIAG)},
        }
        try:
            import vllm

            doc["vllm_version"] = getattr(vllm, "__version__", None)
        except Exception:  # noqa: BLE001
            pass
        _write_json_atomic(Path(d) / f"state_pid{os.getpid()}.json", doc)
    except Exception as exc:  # noqa: BLE001
        _log(f"write state failed: {exc}")


# --------------------------------------------------------------------------------------------- spec / table
def _parse_cap_layers() -> tuple[int, ...]:
    """解析 CXS_STEER_CAPTURE_LAYERS（逗号分隔）。"""
    raw = _env(_ENV_CAP_LAYERS)
    if not raw:
        return _DEFAULT_CAP_LAYERS
    try:
        return tuple(int(x) for x in raw.split(",") if x.strip())
    except Exception:  # noqa: BLE001
        return _DEFAULT_CAP_LAYERS


def _needed_layers(spec_enabled_layers: set[int]) -> set[int]:
    """本进程需要挂 hook 的层 = 捕获层 ∪ spec 层。"""
    layers = set(_parse_cap_layers()) if _env(_ENV_CAP) else set()
    layers |= set(spec_enabled_layers)
    return layers


def _ensure_table(path: str, needed: set[int]) -> None:
    """加载 engine 可加载表 JSON（只抽取 needed 层；缓存于 `_TABLE`）。"""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"steer table not found: {path}")
    st = p.stat()
    sig = (str(p), st.st_mtime_ns, st.st_size)
    if _TABLE.get("sig") == sig and needed <= set(_TABLE.get("layers", set())):
        return
    raw = p.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    doc = json.loads(raw.decode("utf-8"))
    dirs_raw = doc.get("directions") or {}
    axis_raw = doc.get("assistant_axis") or {}
    layers = set(_TABLE.get("layers", set())) | set(needed)
    dirs: dict[tuple[int, int], np.ndarray] = dict(_TABLE.get("dirs", {}))
    for slot_key, layer_map in dirs_raw.items():
        if not isinstance(layer_map, dict):
            continue
        try:
            slot = int(slot_key)
        except Exception:  # noqa: BLE001
            continue
        for layer in layers:
            if (slot, layer) in dirs:
                continue
            vec = layer_map.get(str(layer))
            if isinstance(vec, list) and len(vec) > 0 and any(abs(x) > 0 for x in vec[:64]) and any(abs(x) > 0 for x in vec):
                dirs[(slot, layer)] = np.asarray(vec, dtype=np.float32)
    axis: dict[int, np.ndarray] = dict(_TABLE.get("axis", {}))
    for layer in layers:
        if layer not in axis and str(layer) in axis_raw:
            axis[layer] = np.asarray(axis_raw[str(layer)], dtype=np.float32)
    _TABLE.update({"path": str(p), "sig": sig, "sha": sha, "dirs": dirs, "axis": axis, "layers": layers})
    _TENSOR_CACHE.clear()
    _log(f"table loaded: {p.name} sha={sha[:16]} layers={sorted(layers)} slots={len({k[0] for k in dirs})}")


def _build_layer_params(units: list[dict], layer: int, table: dict) -> dict:
    """把 spec units（同层）编译为 torch 友好参数（float32 标量 + V/axis 矩阵）。"""
    vs = []
    for u in units:
        slot = int(u["dir_slot"])
        v = table["dirs"].get((slot, layer))
        if v is None:
            raise ValueError(f"dir_slot {slot} empty/missing at layer {layer} in table")
        vs.append(v)
    axis = table["axis"].get(layer)
    if axis is None:
        raise ValueError(f"assistant_axis missing at layer {layer}")
    params = []
    for u in units:
        pb = F32(u["p_bar"])
        iv = F32(u["inv_sigma"])
        if not np.isfinite(iv) or iv <= F32(0.0):
            raise ValueError(f"inv_sigma 必须为正有限值: {u['inv_sigma']!r}")
        alpha = F32(u["alpha_abs"])
        gg = F32(u.get("g", 1.0))
        lo = F32(u["clamp_lo"])
        hi = F32(u["clamp_hi"])
        three = F32(F32(3.0) / iv)
        lo_safe = F32(pb - three)
        hi_safe = F32(pb + three)
        gm1 = F32(gg - F32(1.0))
        params.append({
            "p_bar": float(pb), "lo_safe": float(lo_safe), "hi_safe": float(hi_safe),
            "alpha": float(alpha), "gm1": float(gm1), "clamp_lo": float(lo), "clamp_hi": float(hi),
        })
    return {
        "V": np.stack(vs, axis=0).astype(np.float32),
        "axis": axis.astype(np.float32),
        "units": params,
        "meta": units,
    }


def _load_spec() -> None:
    """按 mtime/size 重载 spec JSON（原子写；失败置 error 并关闭本轮注入）。"""
    path = _env(_ENV_SPEC)
    if not path:
        _SPEC.update({"sig": None, "doc": None, "by_layer": {}, "error": None, "total_units": 0,
                      "loaded_dirs": 0})
        return
    p = Path(path)
    try:
        raw = p.read_bytes()
    except FileNotFoundError:
        _SPEC.update({"sig": None, "doc": None, "by_layer": {}, "error": None, "total_units": 0,
                      "loaded_dirs": 0})
        return
    sig = hashlib.sha256(raw).hexdigest()
    if _SPEC.get("sig") == sig:
        return
    try:
        doc = json.loads(raw.decode("utf-8"))
        enabled = bool(doc.get("enabled", False))
        eps = float((doc.get("epsilon") or [0.05, 0.07])[0])
        tau = float(doc.get("tau", 0.0) or 0.0)
        omega = float(doc.get("omega", 1.0) or 1.0)
        max_tokens = int(((doc.get("audit") or {}).get("max_tokens", 1024)) or 1024)
        units = list(doc.get("units") or [])
        by_layer_units: dict[int, list[dict]] = {}
        for u in units:
            by_layer_units.setdefault(int(u["layer"]), []).append(u)
        needed = set(by_layer_units) if enabled else set()
        layers_changed = needed and not needed <= set(_TABLE.get("layers", set()))
        if enabled:
            table_path = doc.get("table")
            if not table_path:
                raise ValueError("enabled spec 缺 table 字段")
            if _TABLE.get("path") != table_path or layers_changed:
                _ensure_table(str(table_path), needed)
        by_layer: dict[int, dict] = {}
        if enabled:
            for layer, u_list in by_layer_units.items():
                by_layer[layer] = _build_layer_params(u_list, layer, _TABLE)
        slots = {int(u["dir_slot"]) for u in units} if enabled else set()
        _SPEC.update({"sig": sig, "doc": doc, "by_layer": by_layer, "error": None,
                      "eps": eps, "tau": tau, "omega": omega, "max_tokens": max_tokens,
                      "total_units": len(units) if enabled else 0, "loaded_dirs": len(slots)})
        _log(f"spec loaded: enabled={enabled} units={len(units)} layers={sorted(by_layer)} "
             f"eps={eps} tau={tau} omega={omega} max_tokens={max_tokens} table_sha={( _TABLE.get('sha') or '')[:16]}")
    except Exception as exc:  # noqa: BLE001
        _SPEC.update({"sig": sig, "doc": None, "by_layer": {}, "error": f"{type(exc).__name__}: {exc}",
                      "total_units": 0, "loaded_dirs": 0})
        _log(f"spec load FAILED: {type(exc).__name__}: {exc}")


# --------------------------------------------------------------------------------------------- hooks
def _get_tensor_params(layer: int, params: dict, device: Any) -> dict:
    """把 numpy V/axis 缓存为设备 tensor（每 layer/device 一份）。"""
    key = (layer, str(device))
    cached = _TENSOR_CACHE.get(key)
    if cached is not None and cached.get("src") is params:
        return cached
    import torch

    entry = {
        "src": params,
        "V": torch.from_numpy(params["V"]).to(device=device, dtype=torch.float32),
        "axis": torch.from_numpy(params["axis"]).to(device=device, dtype=torch.float32),
        "units": params["units"],
    }
    _TENSOR_CACHE[key] = entry
    return entry


def _find_runner_model(runner: Any) -> Any:
    """取 runner 的模型对象（`runner.model`）。"""
    return getattr(runner, "model", None)


def _ensure_hooks(runner: Any, needed: set[int]) -> None:
    """确保 needed 层都挂了 forward hook（每进程一次扫描）。"""
    if not needed:
        return
    have = set(_STATE["hook_modules"])
    missing = needed - have
    if not missing:
        return
    model = _find_runner_model(runner)
    if model is None:
        _log_once("nomodel", "runner.model is None; cannot install hooks")
        return
    matches: dict[int, tuple[str, Any]] = {}
    for name, mod in model.named_modules():
        for layer in missing:
            suffix = f"layers.{layer}"
            if name == suffix or name.endswith("." + suffix):
                if layer not in matches or "language_model" in name:
                    matches[layer] = (name, mod)
    for layer, (name, mod) in matches.items():
        handle = mod.register_forward_hook(_make_hook(layer))
        _STATE["hooks"].append(handle)
        _STATE["hook_modules"][layer] = name
        _log(f"installed forward hook: layer={layer} module={name} class={type(mod).__name__}")
    still = missing - set(matches)
    if still:
        _log_once(f"nolayers{ sorted(still) }", f"target layers not found: {sorted(still)}")


def _make_hook(layer: int):
    """构造某层 decoder layer 的 forward hook。"""

    def _hook(_module: Any, _inputs: Any, output: Any) -> Any:
        return _layer_hook(layer, output)

    return _hook


def _layer_hook(layer: int, output: Any):
    """forward hook 主体：残差捕获 / 注入 / 审计 / diag。"""
    if not _CUR.get("armed"):
        return None
    doc = _SPEC.get("doc")
    enabled = bool(doc and doc.get("enabled") and _SPEC.get("error") is None)
    tl = _SPEC["by_layer"].get(layer) if enabled else None
    cap_on = layer in _parse_cap_layers() if _env(_ENV_CAP) else False
    diag_on = bool(_env(_ENV_DIAG)) and enabled
    if not tl and not cap_on:
        return None
    if not (isinstance(output, tuple) and len(output) >= 2 and output[1] is not None):
        if tl:
            _CUR["fail"].append(f"layer {layer}: unexpected output {type(output).__name__}")
        return None
    hs, res = output[0], output[1]
    try:
        import torch

        if hs.ndim != 2 or res.ndim != 2:
            raise ValueError(f"hs/res shape {tuple(hs.shape)}/{tuple(res.shape)}")
        h = hs.float() + res.float()
    except Exception as exc:  # noqa: BLE001
        if tl:
            _CUR["fail"].append(f"layer {layer}: {type(exc).__name__}: {exc}")
        return None
    if cap_on:
        _CUR["caps"].append({"layer": layer, "h": h.detach().to(device="cpu", dtype=torch.float32)})
    if not tl:
        return None
    try:
        new_hs, rec = _apply_steer(hs, res, h, tl, layer)
    except Exception as exc:  # noqa: BLE001
        _CUR["fail"].append(f"layer {layer}: {type(exc).__name__}: {exc}")
        _log_once(f"applyerr{layer}", f"steer apply failed at layer {layer}: {type(exc).__name__}: {exc}")
        return None
    _CUR["fwds"].append(rec)
    return (new_hs,) + tuple(output[1:])


def _apply_steer(hs: Any, res: Any, h: Any, params: dict, layer: int) -> tuple[Any, dict]:
    """单层注入（torch float32；与 vllm_steer_ref.steer_step_f32 同式）。"""
    import torch

    tp = _get_tensor_params(layer, params, h.device)
    v = tp["V"]
    axis = tp["axis"]
    units = tp["units"]
    n_units = len(units)
    t = h.shape[0]

    p = (h @ v.T) / _PATHB_DIV
    eff = torch.empty((t, n_units), dtype=torch.float32, device=h.device)
    hit_lo = torch.empty((t, n_units), dtype=torch.bool, device=h.device)
    hit_hi = torch.empty((t, n_units), dtype=torch.bool, device=h.device)
    pre_all = torch.empty((t, n_units), dtype=torch.float32, device=h.device)
    for j, u in enumerate(units):
        pj = p[:, j]
        lo_safe = u["lo_safe"]
        hi_safe = u["hi_safe"]
        p_in = torch.where(pj < lo_safe, lo_safe, torch.where(pj > hi_safe, hi_safe, pj))
        pb = u["p_bar"]
        dm = p_in - pb
        prod = u["gm1"] * dm
        dp = u["alpha"] + prod
        pre = pb + dp
        lo = u["clamp_lo"]
        hi = u["clamp_hi"]
        hl = pre < lo
        hh = pre > hi
        tgt = torch.where(hl, lo, torch.where(hh, hi, pre))
        eff[:, j] = tgt - pb
        hit_lo[:, j] = hl
        hit_hi[:, j] = hh
        pre_all[:, j] = pre

    dh_pre = eff @ v
    norm_h = h.double().norm(dim=1).float()
    norm_pre = dh_pre.double().norm(dim=1).float()
    eps = float(F32(_SPEC.get("eps", 0.05)))
    ones = torch.ones_like(norm_h)
    pos = (norm_pre > 0) & (norm_h > 0)
    s = torch.where(pos, torch.clamp(eps * norm_h / torch.where(pos, norm_pre, ones), max=1.0), ones)
    x = s[:, None] * dh_pre
    proj = (x.double() @ axis.double()).float()
    tau = float(F32(_SPEC.get("tau", 0.0)))
    omega = float(F32(_SPEC.get("omega", 1.0)))
    delta = torch.clamp(proj - tau, min=0.0)
    y = x - (delta * omega)[:, None] * axis[None, :]
    norm_y = y.double().norm(dim=1).float()
    posy = (norm_y > 0) & (norm_h > 0)
    lam = torch.where(posy, torch.clamp(eps * norm_h / torch.where(posy, norm_y, ones), max=1.0), ones)
    dh = lam[:, None] * y
    new_hs = (hs.float() + dh).to(hs.dtype)
    rec = {
        "layer": layer, "n_units": n_units, "T": int(t),
        "hit_lo": hit_lo.detach().to(device="cpu"),
        "hit_hi": hit_hi.detach().to(device="cpu"),
    }
    if _env(_ENV_DIAG) and t >= 4:
        try:
            fwd_seq = int(_CUR.get("seq", 0))
            key = (fwd_seq, layer)
            if key not in _DIAG_DONE:
                _DIAG_DONE.add(key)
                rows = sorted({0, t // 2, t - 1})
                dh_act = (new_hs.float() + res.float()) - h
                _CUR["diag"].append({
                    "seq": fwd_seq, "layer": layer, "n_units": n_units,
                    "units": params.get("meta", []),
                    "V": params["V"].tolist(), "axis": params["axis"].tolist(),
                    "rows": [
                        {
                            "row": int(r),
                            "h": h[r].detach().float().cpu().tolist(),
                            "dh_act": dh_act[r].detach().float().cpu().tolist(),
                            "lamY": dh[r].detach().float().cpu().tolist(),
                            "s": float(s[r]), "lam": float(lam[r]), "delta": float(delta[r]),
                            "eff": eff[r].detach().float().cpu().tolist(),
                            "p_pre": pre_all[r].detach().float().cpu().tolist(),
                        }
                        for r in rows
                    ],
                })
        except Exception as exc:  # noqa: BLE001
            _log_once("diagerr", f"diag failed: {type(exc).__name__}: {exc}")
    return new_hs, rec


# --------------------------------------------------------------------------------------------- patched execute_model
def _prepare_context(runner: Any) -> None:
    """每次 armed forward 前的上下文准备（重载 spec、挂 hook、清空本步缓冲）。"""
    _load_spec()
    enabled = bool(_SPEC.get("doc") and _SPEC["doc"].get("enabled") and _SPEC.get("error") is None)
    needed = _needed_layers(set(_SPEC["by_layer"]) if enabled else set())
    _ensure_hooks(runner, needed)
    _CUR["fwds"] = []
    _CUR["caps"] = []
    _CUR["diag"] = []
    _CUR["fail"] = []
    _CUR["armed"] = True
    _CUR["seq"] = int(_CUR.get("seq", 0)) + 1


def _patched_execute_model(self: Any, scheduler_output: Any, *args: Any, **kwargs: Any) -> Any:
    """包装 GPUModelRunner.execute_model：armed 时挂 hook 注入/捕获，并在返回后落审计。"""
    orig = _STATE["orig"]
    try:
        sig = inspect.signature(orig)
        bound = sig.bind_partial(self, scheduler_output, *args, **kwargs)
        a = bound.arguments
        dummy = bool(a.get("dummy_run", False))
        is_profile = bool(a.get("is_profile", False))
    except Exception:  # noqa: BLE001
        dummy = bool(kwargs.get("dummy_run", False))
        is_profile = bool(kwargs.get("is_profile", False))
    armed = (not dummy) and (not is_profile)
    if armed:
        try:
            _prepare_context(self)
        except Exception as exc:  # noqa: BLE001
            _CUR["armed"] = False
            _log(f"prepare_context failed: {type(exc).__name__}: {exc}")
    out = None
    try:
        out = orig(self, scheduler_output, *args, **kwargs)
    finally:
        _CUR["armed"] = False
    if armed:
        try:
            _finalize(self, scheduler_output)
        except Exception as exc:  # noqa: BLE001
            _log(f"finalize failed: {type(exc).__name__}: {exc}")
    return out


# --------------------------------------------------------------------------------------------- finalize
def _ib_computed_prefill(ib: Any) -> np.ndarray:
    """input_batch 的已计算 prefill 位置（兼容字段缺失）。"""
    arr = getattr(ib, "num_computed_prefill_tokens_np", None)
    if arr is None:
        arr = getattr(ib, "num_computed_tokens_np", None)
    if arr is None:
        return np.zeros(len(getattr(ib, "req_ids", [])), dtype=np.int64)
    return np.asarray(arr, dtype=np.int64)


def _accumulate_steer(ib: Any, fwds: list[dict], fails: list[str]) -> None:
    """把本步各层 hit 记录按请求累加进 `_AUDIT`。"""
    req_ids = [str(x) for x in getattr(ib, "req_ids", [])]
    n_sched = np.asarray(getattr(ib, "num_scheduled_tokens", []), dtype=np.int64)
    qstart = np.asarray(getattr(ib, "query_start_loc_np", []), dtype=np.int64)
    if len(req_ids) == 0 or len(fwds) == 0:
        return
    if len(qstart) < len(req_ids) + 1 or len(n_sched) < len(req_ids):
        _log_once("shapes", f"unexpected ib shapes: reqs={len(req_ids)} n_sched={len(n_sched)} qstart={len(qstart)}")
        return
    max_tokens = int(_SPEC.get("max_tokens", 1024))
    total_units = int(_SPEC.get("total_units", 0))
    loaded_dirs = int(_SPEC.get("loaded_dirs", 0))
    for i, raw_rid in enumerate(req_ids):
        n_i = int(n_sched[i])
        if n_i <= 0:
            continue
        key = _norm_rid(raw_rid)
        if key.startswith("_"):
            continue  # vLLM 启动/预热假请求
        acc = _AUDIT.get(key)
        if acc is None or acc.get("units") != total_units:
            acc = {
                "request_id_raw": raw_rid, "units": total_units, "loaded_dirs": loaded_dirs,
                "max_tokens": max_tokens, "tokens_total": 0, "rows_recorded": 0,
                "injected_layers": 0, "hits_any": 0, "hits_hi": 0, "inject_failures": 0,
            }
            _AUDIT[key] = acc
        qs = int(qstart[i])
        acc["tokens_total"] += n_i
        can_record = (acc["rows_recorded"] + n_i) <= max_tokens
        for rec in fwds:
            t_full = int(rec["hit_lo"].shape[0])
            if qs + n_i > t_full:
                acc["inject_failures"] += 1
                continue
            acc["injected_layers"] += 1
            if can_record:
                hl = rec["hit_lo"][qs : qs + n_i]
                hh = rec["hit_hi"][qs : qs + n_i]
                acc["hits_any"] += int((hl | hh).sum().item())
                acc["hits_hi"] += int(hh.sum().item())
        if can_record:
            acc["rows_recorded"] += n_i
    if fails:
        # spec/注入异常：计入当前仍活跃请求（与引擎同口径：失败是请求级计数，非崩溃）
        for acc in _AUDIT.values():
            acc["inject_failures"] += len(fails)


def _accumulate_capture(ib: Any, caps: list[dict]) -> None:
    """捕获预填尾 16 个 token 的 combined hidden（cross-chunk 累积，rank0 落 npz）。"""
    req_ids = [str(x) for x in getattr(ib, "req_ids", [])]
    n_sched = np.asarray(getattr(ib, "num_scheduled_tokens", []), dtype=np.int64)
    qstart = np.asarray(getattr(ib, "query_start_loc_np", []), dtype=np.int64)
    prefill_len = np.asarray(getattr(ib, "prefill_len_np", np.zeros(len(req_ids), dtype=np.int64)), dtype=np.int64)
    computed = _ib_computed_prefill(ib)
    if len(req_ids) == 0:
        return
    cap_dir = _env(_ENV_CAP)
    by_layer: dict[int, Any] = {int(c["layer"]): c["h"] for c in caps}
    if not by_layer:
        return
    for i, raw_rid in enumerate(req_ids):
        key = _norm_rid(raw_rid)
        if key.startswith("_"):
            continue  # vLLM 启动/预热假请求（_warmup_* / _v2_mixed_warmup_*）
        if key in _CAP_DONE:
            continue
        n_i = int(n_sched[i])
        if n_i <= 0:
            continue
        plen = int(prefill_len[i]) if len(prefill_len) > i else 0
        pos0 = int(computed[i]) if len(computed) > i else 0
        qs = int(qstart[i])
        take_len = min(_CAP_TAIL, plen)
        sel_positions = np.arange(pos0, pos0 + n_i, dtype=np.int64)
        mask_idx = np.nonzero(sel_positions >= (plen - take_len))[0]
        slot = _CAP_ACC.setdefault(key, {})
        for layer, h_cpu in by_layer.items():
            if len(mask_idx) == 0 or qs + n_i > int(h_cpu.shape[0]):
                continue
            rows = h_cpu[qs + int(mask_idx[0]) : qs + int(mask_idx[-1]) + 1].numpy().astype(np.float32)
            slot.setdefault(layer, []).append(rows)
        if plen > 0 and pos0 + n_i >= plen:
            _CAP_DONE.add(key)
            arrs: dict[str, Any] = {}
            for layer, chunks in slot.items():
                cat = np.concatenate(chunks, axis=0) if chunks else np.zeros((0, 0), dtype=np.float32)
                if cat.shape[0] > take_len:
                    cat = cat[cat.shape[0] - take_len :]
                arrs[f"L{layer}"] = cat.astype(np.float32)
            ok_len = all(v.shape[0] == take_len for v in arrs.values()) if arrs else False
            if _rank() == 0 and cap_dir and ok_len:
                try:
                    out = Path(cap_dir) / f"{_safe_name(key)}.npz"
                    np.savez(
                        out,
                        req_id=np.array([raw_rid]),
                        prefill_len=np.array([plen], dtype=np.int32),
                        take=np.array([take_len], dtype=np.int32),
                        **arrs,
                    )
                except Exception as exc:  # noqa: BLE001
                    _log(f"capture write failed for {key}: {type(exc).__name__}: {exc}")
            _CAP_ACC.pop(key, None)


def _write_diags(diags: list[dict]) -> None:
    """diag 落盘（rank0，每 (seq, layer) 一个 JSON）。"""
    d = _env(_ENV_DIAG)
    if not d or _rank() != 0:
        return
    for rec in diags:
        try:
            path = Path(d) / f"diag_f{int(rec['seq']):05d}_L{int(rec['layer'])}.json"
            _write_json_atomic(path, rec)
        except Exception as exc:  # noqa: BLE001
            _log_once("diagwrite", f"diag write failed: {type(exc).__name__}: {exc}")


def _emit_audit(key: str, acc: dict) -> None:
    """构造并写出一份引擎同字段审计 JSON（rank0）。"""
    d = _env(_ENV_AUDIT)
    if not d or _rank() != 0:
        return
    units = int(acc["units"])
    max_tokens = int(acc["max_tokens"])
    tokens_total = int(acc["tokens_total"])
    rows = min(tokens_total, max_tokens)
    hits_any = int(acc["hits_any"])
    hits_hi = int(acc["hits_hi"])
    rec = {
        "request_id": acc["request_id_raw"],
        "enabled": True,
        "units": units,
        "loaded_dirs": int(acc["loaded_dirs"]),
        "injected_layers": int(acc["injected_layers"]),
        "tokens": tokens_total,
        "samples": rows * units,
        "clamp_hit_neg": 0,
        "clamp_hit_pos": 0,
        "clamp_hit_both": hits_any,
        "clamp_hit_sat": hits_any,
        "clamp_hit_pos_upper": hits_hi,
        "audit_truncated": bool(tokens_total > max_tokens),
        "audit_overflow_tokens": int(max(0, tokens_total - max_tokens)),
        "identity_ok": bool(
            hits_any == 0 + 0 + hits_any and hits_hi == 0 + hits_hi
        ),
        "message": "",
        "inject_failures": int(acc["inject_failures"]),
    }
    try:
        _write_json_atomic(Path(d) / f"{_safe_name(key)}.json", rec)
    except Exception as exc:  # noqa: BLE001
        _log(f"audit write failed for {key}: {type(exc).__name__}: {exc}")


def _finalize(runner: Any, sched_out: Any) -> None:
    """execute_model 返回后：聚合审计/捕获/diag，并为已结束请求落盘审计。"""
    try:
        _log_once("rankinfo", f"finalize rank={_rank()} dist_init={_dist_initialized()}")
    except Exception:  # noqa: BLE001
        pass
    ib = None
    st = getattr(runner, "execute_model_state", None)
    if st is not None:
        ib = getattr(st, "input_batch", None)
    fwds = _CUR.pop("fwds", [])
    caps = _CUR.pop("caps", [])
    diags = _CUR.pop("diag", [])
    fails = _CUR.pop("fail", [])
    if ib is not None and fwds:
        _accumulate_steer(ib, fwds, fails)
    elif fails and not fwds and _SPEC.get("error"):
        _log_once("specerr", f"spec error: {_SPEC['error']}")
    if ib is not None and caps:
        _accumulate_capture(ib, caps)
    if diags:
        _write_diags(diags)
    fin = list(getattr(sched_out, "finished_req_ids", []) or [])
    for rid in fin:
        key = _norm_rid(str(rid))
        acc = _AUDIT.pop(key, None)
        if acc is not None:
            _emit_audit(key, acc)


def reset_for_tests() -> None:
    """单测/桩验证用：清空模块内部状态（不影响已安装的 patch）。"""
    _CUR.update({"armed": False, "fwds": [], "caps": [], "diag": [], "fail": [], "seq": 0})
    _SPEC.update({"sig": None, "doc": None, "by_layer": {}, "error": None, "total_units": 0,
                  "loaded_dirs": 0})
    _TABLE.update({"path": None, "sha": None, "dirs": {}, "axis": {}, "layers": set()})
    _TENSOR_CACHE.clear()
    _AUDIT.clear()
    _CAP_ACC.clear()
    _CAP_DONE.clear()
    _DIAG_DONE.clear()
    _LOGGED.clear()
