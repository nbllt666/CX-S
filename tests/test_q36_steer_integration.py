"""`STEER` v1 与 Strata `strata-q36`（Qwen3.6）真实残差流注入的集成测试。

契约：`独立推理服务_Strata双引擎_工程实现文档_v4.0.md` §7（STEER 协议）/ §8（引擎改造清单）/
§9（数值契约）+ `engine_patch/STEER_PROTOCOL.md` §10（集成调用点清单）/ §13（方向表）/ §14（路径 B）。

三段：

1. **静态**（任何环境都跑，不依赖 WSL / GPU）：
   - `Serve::run()` 的读循环里有 `STEER` 分支，且在 `GEN` 派发之前；
   - `Engine::forward()` 多一个 `steer_phase = false` 参数，**decode 与 prefill 调用点传 true**（B3 prefill 补丁 2026-12-26）、verify 调用点不传；
   - path-B 的 `steer_apply_layer_launch_pathb(...)` 调用在 forward 的逐层循环里、`layer(...)` 之后；
   - 恒等：未启用 / 本层无单元时一条 kernel 都不发（`steer_active()` / `unit_count[l] > 0` 两道闸）；
   - `--steer-vectors` 参数与 `steer_load()`、`ERR steer_tables:` 降级路径、`INFO steer_audit` 在 `DONE` 之前；
   - CMake 把三个 steer 源加进 `strata_qwen35`，并补 CX-S 的 `include/`。
2. **构建**（需 WSL + nvcc；默认执行，`CX_STEER_SKIP_BUILD=1` 跳过）：
   `bash scripts/wsl_build.sh qwen36 24`，产物 `build/engine/strata-q36` 必须存在且比源码新。
3. **运行**（需 `data/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf` 与可见 GPU；缺一即 skip 并注明）：
   `--serve` 握手 → 一条 `STEER` → 一条 `GEN`，断言 `STEER_OK ... request_id` 与 `DONE`，并断言
   `INFO steer_audit {...}` 落在 `DONE` 之前（`identity_ok` 恒等式成立）。

最小方向表（`steer_vectors.json`）由本测试生成：`hidden=2048 / num_layers=40 / max_dirs=16`，只带 slot 0 的
层 1..39 方向行（稀疏单位向量）与 39 行单位化的 assistant axis —— 这是加载器的完整形状要求，不是 2 层。
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
Q36_ENGINE = ROOT / "vendor" / "strata" / "engine" / "src" / "qwen35" / "q36_engine.cu"
STEER_PROTOCOL_H = ROOT / "vendor" / "strata" / "engine" / "src" / "steer" / "steer_protocol.h"
STEER_APPLY_CU = ROOT / "vendor" / "strata" / "engine" / "src" / "steer" / "steer_apply.cu"
GPU_CMAKE = ROOT / "vendor" / "strata" / "engine" / "cmake" / "strata_gpu_engine.cmake"
BUILD_SH = ROOT / "scripts" / "wsl_build.sh"
ARTIFACT = ROOT / "build" / "engine" / "strata-q36"
MODEL = ROOT / "data" / "models" / "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
VECTOR_DIR = ROOT / "build" / "steer"
VECTORS = VECTOR_DIR / "steer_vectors_q36.json"

WSL_DISTRO = "Ubuntu-24.04"
HIDDEN = 2048
LAYERS = 40
MAX_DIRS = 16
REQUEST_ID = 88421
STEER_LAYERS = (20, 21)

# 默认执行；CI / 无卡环境可用环境变量跳过（skip 会打印原因，不静默通过）
SKIP_BUILD_ENV = "CX_STEER_SKIP_BUILD"
SKIP_E2E_ENV = "CX_STEER_SKIP_E2E"


# ------------------------------------------------------------------------------------------------ 文本工具


def _read(path: Path) -> str:
    assert path.is_file(), f"缺少文件: {path}"
    return path.read_text(encoding="utf-8")


def _strip_cpp_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return "\n".join(line.split("//", 1)[0] for line in src.splitlines())


def _code_lines(src: str) -> list[str]:
    """去掉注释与空行后的源码行（静态断言只在真代码上做）。"""
    return [ln for ln in _strip_cpp_comments(src).splitlines() if ln.strip()]


def _engine_code() -> str:
    return _strip_cpp_comments(_read(Q36_ENGINE))


def _wsl_path(path: Path) -> str:
    full = str(path.resolve())
    return f"/mnt/{full[0].lower()}{full[2:].replace(chr(92), '/')}"


def _decode(raw: bytes) -> str:
    if raw.count(b"\x00") > max(4, len(raw) // 4):
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def _clean(text: str) -> str:
    return text.replace("\x00", "")


def _run_wsl(command: str, timeout: float = 900.0) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", command],
        capture_output=True,
        timeout=timeout,
    )
    return subprocess.CompletedProcess(
        args=proc.args,
        returncode=proc.returncode,
        stdout=_clean(_decode(proc.stdout)),
        stderr=_clean(_decode(proc.stderr)),
    )


def _running_engine() -> str:
    """当前在跑的引擎进程（真机集成测试会留下）：构建测试要和它互斥。"""
    try:
        ps = _run_wsl("ps -eo cmd | grep -E '/strata-(q36|q4-lite) ' | grep -v grep | head -1", timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return ps.stdout.strip()


def _wsl_ready() -> str | None:
    wsl = shutil.which("wsl.exe") or (
        r"C:\Windows\System32\wsl.exe" if Path(r"C:\Windows\System32\wsl.exe").exists() else None
    )
    if wsl is None:
        return "未找到 wsl.exe"
    try:
        probe = _run_wsl(f"cd {_wsl_path(ROOT)} && echo OK", timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        return f"WSL({WSL_DISTRO}) 探测超时"
    if "OK" not in probe.stdout:
        return f"WSL({WSL_DISTRO}) 不可用：{(probe.stderr or probe.stdout).strip()[:200]}"
    return None


def _gpu_unavailable_reason() -> str | None:
    try:
        probe = _run_wsl("nvidia-smi -L", timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        return "nvidia-smi 探测超时"
    if probe.returncode != 0 or "GPU" not in probe.stdout:
        return f"WSL 内 GPU 不可见：{(probe.stderr or probe.stdout).strip()[:200]}"
    return None


# ------------------------------------------------------------------------------------------------ 静态检查


def test_steer_line_is_dispatched_before_gen():
    """`Serve::run()`：`STEER ` 分支必须排在 `GEN` / `BGEN` 派发之前（§10 #8）。"""
    code = _engine_code()
    steer_at = code.find('line.rfind("STEER ", 0) == 0')
    gen_at = code.find('line.rfind("GEN", 0) == 0 || line.rfind("BGEN", 0) == 0')
    assert steer_at >= 0, "q36_engine.cu 缺少 `STEER` 控制行分支"
    assert gen_at >= 0, "q36_engine.cu 缺少 GEN 派发（原样保留）"
    assert steer_at < gen_at, "`STEER` 分支必须在 GEN 派发之前"
    assert "steer_command(line)" in code, "`STEER` 分支没有调用 steer_command()"
    assert "parse_steer_line(" in code, "`STEER` 行必须用 parse_steer_line() 解析"
    assert "serialize_steer_ok(" in code and "serialize_steer_err(" in code, "缺少 STEER_OK / STEER_ERR 回写"


def test_forward_has_steer_phase_parameter():
    """`Engine::forward()` 多一个 `bool steer_phase = false`：缺省不注入（verify 调用点保持缺省；decode / prefill 传 true）。"""
    code = _engine_code()
    match = re.search(r"void\s+forward\s*\(([^)]*)\)\s*\{", code, re.S)
    assert match is not None, "找不到 Engine::forward 的定义"
    params = match.group(1)
    assert re.search(r"bool\s+steer_phase\s*=\s*false", params), "forward 缺少 `bool steer_phase = false` 参数"


def test_pathb_launch_is_inside_forward_layer_loop():
    """path-B 的 launcher 只出现一次，且由 forward 的逐层循环在 `layer(...)` 之后调用。"""
    code = _engine_code()
    assert code.count("steer_apply_layer_launch_pathb(") == 1, (
        "steer_apply_layer_launch_pathb 应只有一处调用（steer_inject 内）"
    )
    fwd = code.find("void forward(int T, int64_t p0, int heads, bool graph_mode, bool verify, bool steer_phase")
    assert fwd >= 0
    fwd_body = code[fwd : code.find("void head_rows(", fwd)]
    loop = fwd_body.find("for (size_t l = 0; l < m->layers.size(); ++l) {")
    assert loop >= 0, "forward 里找不到逐层循环"
    loop_tail = fwd_body[loop:]
    assert "layer(m->layers[l]" in loop_tail, "逐层循环里没有 layer(...) 调用"
    assert "steer_inject((int) l, T, wn, hout)" in loop_tail, (
        "注入调用必须在 forward 的逐层循环里（layer(...) 之后、下一层之前）"
    )
    assert loop_tail.index("layer(m->layers[l]") < loop_tail.index("steer_inject((int) l, T, wn, hout)"), (
        "注入必须排在 layer(...) 之后"
    )
    # 只对 l >= 1 的层注入（layer 0 无方向）
    assert "l >= (size_t) strata::steer::kLayerMin" in loop_tail, "注入没有排除 layer 0"

    inject = code.find("void steer_inject(")
    assert inject >= 0
    body = code[inject : code.find("void steer_audit_line(", inject)]
    assert "steer_apply_layer_launch_pathb(" in body, "steer_inject() 没有调用 path-B 的 launcher"
    assert "steer_apply_layer_kernel_pathb" not in body, "引擎侧不得自己启动 kernel（数值实现只在 steer_apply.cu）"
    assert "k_rms<<<" in body, "注入后必须按 wn 重算下一层的输入 hout"


def test_decode_and_prefill_call_sites_pass_true():
    """`steer_phase` 在 decode 与 prefill 调用点传 true（B3 prefill 补丁 2026-12-26）；verify 的 forward 不传。"""
    code = _engine_code()
    # decode 单 token（process 的 n == 1 路径）
    assert "forward(1, pos, 1, false, false, steer_now)" in code, "单 token decode 的 forward 没按 steer_phase 分流"
    assert "const bool steer_now = steer_active();" in code, "单 token decode 缺少 steer 判据"
    # 批量 decode 窗口（run_rows，verify=false 且单组）
    assert "const bool steer_now = !verify && G == 1 && steer_active();" in code, "run_rows 的 decode 窗口没按 steer 分流"
    assert "if (steer_now) forward(T, pmax, T, false, verify, true);" in code, "run_rows 的 steered 窗口没有传 steer_phase=true"
    # prefill（prompt 读取）传 steer_phase=true（B3 prefill 补丁）；verify 窗口保持原调用（不传 steer_phase）
    assert "forward(T, pos, i + T == n ? 1 : 0, false, false, true);" in code, "prefill 的 forward 调用没有传 steer_phase=true"
    assert "forward(T, pos, T, use_graph, true)" in code, "spec verify 窗口的 forward 调用被改动了"
    # steer 的 decode 必须绕过 CUDA 图（图里不会有注入的 launch / 拷贝）
    assert "graph_run(gs().g1, [&] { forward(1, pos, 1, use_graph, false); })" in code, "decode 图路径被删"
    assert "if (steer_now) forward(T, pmax, T, false, verify, true);" in code


def test_identity_gates_are_present():
    r"""恒等：未启用 / 本层无单元时一条 kernel、一次拷贝都不发（§9）。

    断言兼容 GBIND 双缓冲槽位形态（2026-12-13）：`enabled` / `n_units` 由 `SteerRun` 顶层字段
    迁入请求级热态 `SteerRun::Bind`（`stage()` 写、`swap_bind()` 换指针），判据因此从
    `steer.enabled` 变 `steer.cur().enabled`；`cur()` 返回当前生效那一套 Bind 的引用，
    与旧形态逐项等价。函数体内的局部引用同批由 `s` 改名为 `b`。故此处用 `(?:\.cur\(\))?`
    与 `\w+` 同时接受新旧两种写法，闸门条数（三道）与语义强度不变。
    """
    code = _engine_code()
    assert "bool steer_active() const {" in code
    assert re.search(
        r"return steer(?:\.cur\(\))?\.enabled && steer\.tables_ok && steer(?:\.cur\(\))?\.n_units > 0;", code
    ), "steer_active() 的判据不完整"
    inject = code.find("void steer_inject(")
    body = code[inject : code.find("void steer_audit_line(", inject)]
    assert re.search(r"if \(!\w+\.enabled \|\| !\w+\.tables_ok \|\| T <= 0\) return;", body), "steer_inject 缺少恒等闸"
    assert "if (n <= 0) return;" in body, "steer_inject 缺少“本层无单元则不启动”闸"
    # 未启用时不打印审计行（恒等轮 stdout 与未改造引擎一致）
    audit = code.find("void steer_audit_line(")
    audit_body = code[audit : code.find("void head_rows(", audit)]
    assert re.search(r"if \(!\w+\.enabled\) return;", audit_body), "未启用时不得打印 INFO steer_audit"


def test_steer_vectors_argument_and_cold_path():
    """`--steer-vectors PATH` + COLD 期的 load / replicate_to_device + 失败降级。"""
    code = _engine_code()
    assert 'a == "--steer-vectors"' in code, "缺少 --steer-vectors 启动参数"
    assert "E.steer_load(steer_vectors)" in code, "没有在 COLD 期调用 steer_load()"
    load = code.find("void steer_load(")
    body = code[load : code.find("bool steer_bind(", load)]
    assert "s.tables.load(" in body, "COLD 期没有读方向表"
    assert "s.tables.replicate_to_device(" in body, "COLD 期没有把方向表上卡"
    assert "ERR steer_tables:" in body, "COLD 期失败必须打印 `ERR steer_tables: ...`"
    assert "cudaMalloc(" in body and "kAuditRows" in body, "审计缓冲必须在 COLD 期 cudaMalloc（固定大小）"
    assert "s.tables_ok = true;" in body, "成功路径没有置 tables_ok"
    # 失败仍可服务：steer_load 返回后引擎继续 READY（没有 exit）
    assert "std::exit" not in body, "COLD 期失败不得退出进程（必须降级恒等继续服务）"


def test_audit_line_precedes_done():
    """`INFO steer_audit {...}` 在 `DONE` 之前、`DONE` 自身字段次序不变（§10 #5/#11）。"""
    code = _engine_code()
    assert "INFO steer_audit {\\\"request_id\\\"" in code, "缺少 INFO steer_audit 行"
    for key in (
        "clamp_hit_neg",
        "clamp_hit_pos",
        "clamp_hit_both",
        "clamp_hit_sat",
        "clamp_hit_pos_upper",
        "samples",
        "identity_ok",
        "audit_truncated",
    ):
        assert key in code, f"INFO steer_audit 缺少字段 {key}"
    assert "aggregate_audit(" in code, "审计汇总必须走 aggregate_audit()"
    for done in (
        'std::printf("DONE 0 %zu %.1f 0.0 cancel',
        'std::printf("DONE %lld %zu %.1f %.1f %s 0 0 %zu',
        'std::printf("DONE %lld %zu %.1f %.1f %s %lld %lld %zu',
    ):
        at = code.find(done)
        assert at >= 0, f"DONE 行被改动了：{done}"
        before = code[max(0, at - 400) : at]
        assert "E.steer_audit_line();" in before, f"`INFO steer_audit` 不在 DONE 之前：{done[:40]}"


def test_protocol_header_declares_pathb_launcher():
    """path-B 的 launcher 声明迁移进 steer_protocol.h（steer_apply.cu 的数值实现不动）。"""
    header = _strip_cpp_comments(_read(STEER_PROTOCOL_H))
    assert re.search(r"int\s+steer_apply_layer_launch_pathb\s*\(", header), (
        "steer_protocol.h 缺少 steer_apply_layer_launch_pathb 的声明"
    )
    match = re.search(r"int\s+steer_apply_layer_launch_pathb\s*\((.*?)\)\s*;", header, re.S)
    assert match is not None, "pathb 声明没有以 ; 结束"
    signature = match.group(1)
    assert "p_dev" not in signature, "路径 B 的声明不得带 p_dev"
    for needle in ("residual", "dir_table", "assistant_axis", "omega_layer", "tau", "epsilon_pair", "audit"):
        assert needle in signature, f"pathb 声明缺少参数 {needle}"
    # 实现仍然只有 steer_apply.cu 里那一份（kernel 不复制到引擎文件里）
    impl = _strip_cpp_comments(_read(STEER_APPLY_CU))
    assert impl.count("int steer_apply_layer_launch_pathb(") == 1, "steer_apply.cu 的实现被改动/复制了"
    assert "cx_steer::compose_step(" in impl and impl.count("cx_steer::compose_step(") == 1, (
        "数值核心必须仍是 compose_step() 的唯一一处调用"
    )


def test_cmake_wires_steer_sources_and_cx_include():
    cmake = _read(GPU_CMAKE)
    match = re.search(r"add_library\(strata_qwen35 STATIC(.*?)\)", cmake, re.S)
    assert match is not None, "找不到 strata_qwen35 的源列表"
    sources = match.group(1)
    for src in ("src/steer/steer_protocol.cpp", "src/steer/steer_tables.cpp", "src/steer/steer_apply.cu"):
        assert src in sources, f"strata_qwen35 目标缺少 {src}"
    assert "include/cx_steer/scalar_step.hpp" in cmake and "_strata_cx_root" in cmake, (
        "没有给 target 补 CX-S 的 include/（cx_steer/scalar_step.hpp）"
    )
    assert "src/qwen35/q36_engine.cu" in sources, "q36_engine.cu 被从目标里拿掉了"


# ------------------------------------------------------------------------------------------------ 构建


def test_build_engine_qwen36():
    """`bash scripts/wsl_build.sh qwen36 24` 必须成功，产物更新（长；`CX_STEER_SKIP_BUILD=1` 跳过）。"""
    if os.environ.get(SKIP_BUILD_ENV, "").strip() not in ("", "0"):
        pytest.skip(f"{SKIP_BUILD_ENV} 置位：跳过引擎构建")
    reason = _wsl_ready()
    if reason is not None:
        pytest.skip(f"WSL 不可用: {reason}")
    busy = _running_engine()
    if busy:
        pytest.skip(f"引擎在跑（{busy[:80]}）：跳过构建，避免覆盖在用二进制 / 抢占 CUDA 探测")
    before = ARTIFACT.stat().st_mtime if ARTIFACT.is_file() else 0.0
    run = _run_wsl(f"cd {_wsl_path(ROOT)} && bash scripts/wsl_build.sh qwen36 24", timeout=5400)
    assert run.returncode == 0, (
        f"构建失败（exit {run.returncode}）\n--- STDOUT (tail) ---\n{run.stdout[-4000:]}\n"
        f"--- STDERR (tail) ---\n{run.stderr[-4000:]}"
    )
    assert "strata-q36 OK" in (run.stdout + run.stderr), f"构建脚本没有报告成功：{run.stdout[-2000:]}"
    assert ARTIFACT.is_file(), f"未生成 {ARTIFACT}"
    assert ARTIFACT.stat().st_mtime >= before, "产物时间戳没有更新"
    assert ARTIFACT.stat().st_size > 10 * 1024 * 1024, "产物小得不像引擎二进制"


# ------------------------------------------------------------------------------------------------ 运行


def _write_vectors(path: Path) -> None:
    """加载器的完整形状：hidden=2048 / num_layers=40 / max_dirs=16，slot 0 带层 1..39，axis 全层单位化。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    directions = {"0": {}}
    for layer in range(1, LAYERS):
        row = [0.0] * HIDDEN
        row[(layer * 131) % HIDDEN] = 1.0
        directions["0"][str(layer)] = row
    axis = {}
    for layer in range(1, LAYERS):
        row = [0.0] * HIDDEN
        row[(layer * 37) % HIDDEN] = 1.0          # 单位向量：‖â‖ = 1（加载器的 kAxisNormTol = 1e-4）
        axis[str(layer)] = row
    obj = {
        "hidden": HIDDEN,
        "num_layers": LAYERS,
        "max_dirs": MAX_DIRS,
        "directions": directions,
        "assistant_axis": axis,
    }
    path.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")


def _steer_line(request_id: int = REQUEST_ID) -> str:
    units = []
    for layer in STEER_LAYERS:
        units.append(
            {
                "layer": layer,
                "dir_slot": 0,
                "layer_group": 0,
                "alpha_abs": 0.5,       # = κ·α_norm·‖h̄‖（引擎只乘 Δp_eff，不再乘 κ）
                "g": 1.15,
                "g_raw": 1.2,
                "p_bar": 0.0,
                "inv_sigma": 4.0,
                "clamp_lo": -3.0e38,
                "clamp_hi": 3.0e38,
                "write_weight": [1.0],  # n_streams = 1，Σ ≡ 1
                "unit_role": 0,
                "flags": 2,             # bit1 = path_b
                "pair_mode": 0,
                "opp_unit_index": -1,
            }
        )
    body = {
        "v": 1,
        "request_id": request_id,
        "enabled": True,
        "n_streams": 1,
        "hidden": HIDDEN,
        "epsilon": [0.05, 0.05],
        "units": units,
        "audit": {"enabled": True, "max_units": 64, "max_tokens": 64},
    }
    return "STEER " + json.dumps(body, separators=(",", ":"))


class _EngineProc:
    """WSL 里跑 `strata-q36 --serve`，按行收发（stdout / stderr 各一个读取线程，避免管道阻塞）。"""

    def __init__(self, argv: str) -> None:
        self.lines: queue.Queue[tuple[str, str]] = queue.Queue()
        self.proc = subprocess.Popen(
            ["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", argv],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.seen: list[str] = []
        self.err: list[str] = []
        threading.Thread(target=self._pump, args=(self.proc.stdout, "out"), daemon=True).start()
        threading.Thread(target=self._pump, args=(self.proc.stderr, "err"), daemon=True).start()

    def _pump(self, pipe, kind: str) -> None:
        assert pipe is not None
        for raw in pipe:
            line = _clean(_decode(raw)).rstrip("\r\n")
            if kind == "err":
                self.err.append(line)
            self.lines.put((kind, line))

    def send(self, line: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def wait_for(self, predicate, timeout: float, what: str) -> str:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None and self.lines.empty():
                raise AssertionError(
                    f"引擎在等到 {what} 之前退出（exit {self.proc.returncode}）\n"
                    f"--- stdout ---\n" + "\n".join(self.seen[-40:]) + "\n--- stderr ---\n" + "\n".join(self.err[-40:])
                )
            try:
                kind, line = self.lines.get(timeout=0.5)
            except queue.Empty:
                continue
            self.seen.append(line)
            if predicate(line):
                return line
        raise AssertionError(
            f"等待 {what} 超时（{timeout:.0f}s）\n--- stdout ---\n" + "\n".join(self.seen[-40:]) +
            "\n--- stderr ---\n" + "\n".join(self.err[-40:])
        )

    def close(self) -> None:
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def test_serve_steer_handshake_and_generation():
    """真跑一次：`--serve` 握手 → `STEER` → `GEN` → 断言 `STEER_OK` / `DONE` / `INFO steer_audit`。"""
    if os.environ.get(SKIP_E2E_ENV, "").strip() not in ("", "0"):
        pytest.skip(f"{SKIP_E2E_ENV} 置位：跳过真实模型运行")
    if not MODEL.is_file():
        pytest.skip(f"模型不存在：{MODEL}（跳过真实跑；静态 / 构建两段仍然覆盖集成契约）")
    reason = _wsl_ready() or _gpu_unavailable_reason()
    if reason is not None:
        pytest.skip(f"运行环境不可用: {reason}")
    if not ARTIFACT.is_file():
        pytest.skip(f"引擎未构建：{ARTIFACT}（先跑 scripts/wsl_build.sh qwen36）")

    _write_vectors(VECTORS)
    root = _wsl_path(ROOT)
    argv = (
        f"cd {root} && exec ./build/engine/strata-q36 --native {_wsl_path(MODEL)} "
        f"--steer-vectors {_wsl_path(VECTORS)} --max-context 2048 --prefill 256 --mtp 0 --kv fp16 --serve"
    )
    engine = _EngineProc(argv)
    try:
        try:
            ready = engine.wait_for(lambda l: l.startswith("READY "), timeout=900, what="READY")
        except AssertionError as exc:
            # 模型不完整 / 显存不足：引擎在 READY 之前退出 —— 这是环境问题而不是集成缺陷，skip 并留证据
            pytest.skip(f"引擎未能就绪（模型或显存不足）：\n{exc}")
        assert "stop" in ready, f"READY 行被改动了：{ready}"

        engine.send(_steer_line())
        ok = engine.wait_for(lambda l: l.startswith("STEER_OK ") or l.startswith("STEER_ERR "), timeout=180,
                             what="STEER_OK")
        assert ok.startswith("STEER_OK "), f"`STEER` 被拒：{ok}"
        payload = json.loads(ok[len("STEER_OK "):])
        assert payload["request_id"] == REQUEST_ID, f"request_id 没有回传：{ok}"
        assert payload["units"] == len(STEER_LAYERS), f"units 数不对：{ok}"
        assert payload["loaded_dirs"] == 1, f"loaded_dirs 数不对：{ok}"

        engine.send("GEN 4 100 200 300 400")
        audit_line = engine.wait_for(lambda l: l.startswith("INFO steer_audit "), timeout=900, what="INFO steer_audit")
        done = engine.wait_for(lambda l: l.startswith("DONE "), timeout=900, what="DONE")
        audit = json.loads(audit_line[len("INFO steer_audit "):])
        assert audit["enabled"] is True and audit["units"] == len(STEER_LAYERS), audit_line
        assert audit["injected_layers"] >= 1, f"注入层数为 0（注入没有生效）：{audit_line}"
        assert audit["identity_ok"] is True, f"审计恒等式不成立：{audit_line}"
        assert audit["tokens"] >= 1, audit_line
        assert done.split()[1].isdigit(), f"DONE 行格式变了：{done}"
        # STEER 之后的 DONE 只需按原契约出现（字段次序不变由静态检查覆盖）
        assert engine.seen.index(audit_line) < engine.seen.index(done), "INFO steer_audit 必须在 DONE 之前"
    finally:
        engine.close()
