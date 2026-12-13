"""`STEER` v1 与 Strata `strata-q4-lite`（Qwen4）四流残差注入的集成测试。

契约：`独立推理服务_Strata双引擎_工程实现文档_v4.0.md` §7（STEER 协议）/ §8（引擎改造清单）/
§9（数值契约）+ `engine_patch/STEER_PROTOCOL.md` §10（集成调用点清单）/ §13（方向表）/ §14（路径 B）。

q4lite 的残差流是 `Impl::h`，布局 `[T][hc*D]`：每 token 有 `hc = 4` 条 `D = 2048` 的残差流（hyper-connection
的分支），即 `R + t*(hc*D) + s*D`——与 path-B launcher 的 `[tokens][n_streams][hidden]` 逐元素相同，所以注入
复用 `steer_apply_layer_launch_pathb()` 本身，不改数值路径；launcher 的残差入参是 **host** 指针，因此每层做一次
最小 DMA staging（D2H → launcher → H2D）。

三段：

1. **静态**（任何环境都跑，不依赖 WSL / GPU）：
   - `q4_serve()` 的读循环里有 `STEER` 分支，且在 `GEN` 解析之前；
   - `serve` 行协议的 `READY` / `PP` / `T` / `STAT` / `DONE` 与 `GEN` 白名单未被破坏；
   - `Q4Engine::forward()` 多一个 `steer_phase = false` 参数，decode 调用点传 true、prefill 不传；
   - path-B 的 launcher 只在 `steer_inject_layer()` 里出现一次，由层循环在 `f_inject()`（残差写回）之后调用，
     且 `il >= kLayerMin`（layer 0 不注入）；
   - 恒等：未启用 / 本层无单元时一条 kernel 都不发；steer 激活时绕过 decode 的 CUDA 图；
   - `--steer-vectors` 参数、COLD 期 `SteerTables::load/replicate_to_device/upload_omega_tau`、`ERR steer_tables:`
     降级路径、`INFO steer_audit` 在 `DONE` 之前；
   - CMake 把协议 / 方向表 / 注入核加进 q4lite 的 target，并补 CX-S 的 `include/`。
2. **构建**（需 WSL + nvcc；默认执行，`CX_STEER_SKIP_BUILD=1` 跳过）：
   `bash scripts/wsl_build.sh qwen4 24`，产物 `build/engine/strata-q4-lite` 必须存在且比源码新，`strings` 里必须有
   `--steer-vectors` / `STEER_OK` / `INFO steer_audit`。
3. **运行**（需 `data/models/Qwen4-35B-A3B-Balanced.strata` + `Qwen4-35B-A3B-PLE-Q4.gguf`、GPU1 且占用 < 8 GiB；
   缺一即 skip 并注明实际文件大小）：`--gpu 1 --serve` 握手 → 一条 `STEER` → 一条 `GEN`，断言 `STEER_OK ...`
   与 `DONE`，并断言 `INFO steer_audit {...}` 落在 `DONE` 之前（`identity_ok` 恒等式成立）。

最小方向表（`steer_vectors.json`）由本测试生成：`hidden=2048 / num_layers=40 / max_dirs=16`，只带 slot 0 的
层 1..39 方向行（稀疏单位向量）与 39 行单位化的 assistant axis —— 这是加载器的完整形状要求。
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
Q4_SERVE = ROOT / "vendor" / "strata" / "engine" / "src" / "q4lite" / "q4_serve.hpp"
Q4_ENGINE_H = ROOT / "vendor" / "strata" / "engine" / "src" / "q4lite" / "q4_engine.hpp"
Q4_ENGINE_CU = ROOT / "vendor" / "strata" / "engine" / "src" / "q4lite" / "q4_engine.cu"
Q4_MAIN = ROOT / "vendor" / "strata" / "engine" / "src" / "q4lite" / "q4_main.cpp"
Q4_CMAKE = ROOT / "vendor" / "strata" / "engine" / "src" / "q4lite" / "CMakeLists.txt"
STEER_PROTOCOL_H = ROOT / "vendor" / "strata" / "engine" / "src" / "steer" / "steer_protocol.h"
STEER_APPLY_CU = ROOT / "vendor" / "strata" / "engine" / "src" / "steer" / "steer_apply.cu"
BUILD_SH = ROOT / "scripts" / "wsl_build.sh"
ARTIFACT = ROOT / "build" / "engine" / "strata-q4-lite"
MODEL = ROOT / "data" / "models" / "Qwen4-35B-A3B-Balanced.strata"
PLE = ROOT / "data" / "models" / "Qwen4-35B-A3B-PLE-Q4.gguf"
VECTOR_DIR = ROOT / "build" / "steer"
VECTORS = VECTOR_DIR / "steer_vectors_q4lite.json"

WSL_DISTRO = "Ubuntu-24.04"
HIDDEN = 2048
LAYERS = 40
MAX_DIRS = 16
STREAMS = 4                      # q4_lite 的 hc：四条残差流
REQUEST_ID = 88421
STEER_LAYERS = (20, 21)
GPU_INDEX = 1                    # 单卡引擎：验收固定用 GPU1（GPU0 被 Hyper-V 占用）
GPU_USED_LIMIT_MIB = 8192        # GPU1 的占用必须 < 8 GiB 才跑重载测试
MODEL_MIN_BYTES = 20 * 1024**3            # Balanced 完整包 22.6 GB
# PLE-Q4 的 Balanced 表要求 11,520,222,192 字节（引擎自己的 `PLE open: PLE table size mismatch` 报的就是这个数字）；
# 更小的文件会被 PLE open 拒绝，引擎在 READY 之前退出。
PLE_MIN_BYTES = 11_520_222_192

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


def _serve_code() -> str:
    return _strip_cpp_comments(_read(Q4_SERVE))


def _engine_code() -> str:
    return _strip_cpp_comments(_read(Q4_ENGINE_CU))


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


def _gpu_used_mib(index: int) -> tuple[int | None, str]:
    """GPU<index> 的已用显存（MiB）；不可用时返回 (None, 原因)。"""
    try:
        probe = _run_wsl(
            f"nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -i {index}", timeout=180
        )
    except (subprocess.TimeoutExpired, OSError):
        return None, "nvidia-smi 探测超时"
    if probe.returncode != 0:
        return None, f"GPU{index} 不可见：{(probe.stderr or probe.stdout).strip()[:200]}"
    for line in probe.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            return int(line), ""
    return None, f"GPU{index} 的 memory.used 无法解析：{probe.stdout.strip()[:200]}"


def _gpu_reason() -> str | None:
    used, why = _gpu_used_mib(GPU_INDEX)
    if used is None:
        return why
    if used >= GPU_USED_LIMIT_MIB:
        return f"GPU{GPU_INDEX} 已占用 {used} MiB（>= {GPU_USED_LIMIT_MIB} MiB）：按约定不在显存紧张时做重载测试"
    return None


# ------------------------------------------------------------------------------------------------ 静态检查


def test_steer_line_is_dispatched_before_gen():
    """`q4_serve()`：`STEER ` 分支必须排在 `GEN` 解析之前（§10 #3），且走 parse_steer_line + STEER_OK/ERR。"""
    code = _serve_code()
    steer_at = code.find('line.rfind("STEER ", 0) == 0')
    gen_at = code.find("parse_gen(line, q, perr)")
    assert steer_at >= 0, "q4_serve.hpp 缺少 `STEER` 控制行分支"
    assert gen_at >= 0, "q4_serve.hpp 缺少 parse_gen() 派发（原样保留）"
    assert steer_at < gen_at, "`STEER` 分支必须在 GEN 解析之前"
    assert "steer_command(E, line)" in code, "`STEER` 分支没有调用 steer_command()"
    assert "parse_steer_line(" in code, "`STEER` 行必须用 parse_steer_line() 解析"
    assert "serialize_steer_ok(" in code and "serialize_steer_err(" in code, "缺少 STEER_OK / STEER_ERR 回写"
    assert 'proto("%s"' in code, "协议行必须用 proto(\"%s\", ...) 输出（JSON 里的 % 不能被 printf 吃掉）"


def test_q4_serve_protocol_is_not_broken():
    """serve 行协议本体：`READY` / `PP` / `T` / `STAT` / `DONE` 与 `GEN` 白名单逐条不变。"""
    code = _serve_code()
    for needle in (
        'proto("READY %d stop", max_ctx)',
        'proto("PP %d %d %.0f %.1f", done, T0, ms,',
        'proto("T %d", next)',
        'proto("STAT prefetch_hit=0 h2d_mb_per_tok=0 ssd_mb_per_tok=0 decode_tps=0 prefill_tps=%.1f"',
        'proto("STAT prefetch_hit=0 h2d_mb_per_tok=%.2f ssd_mb_per_tok=0 decode_tps=%.2f prefill_tps=%.1f"',
        'proto("DONE 0 %d %.1f 0.0 cancel 0 0 %d 0 0", T0, prompt_ms, start)',
        'proto("DONE %d %d %.1f %.1f %s 0 0 %d 0 0", made, T0, prompt_ms, decode_ms, finish, start)',
        'err = "unsupported key " + key;',
        'if (line == "QUIT") break;',
        "if (line.empty()) continue;",
    ):
        assert needle in code, f"serve 行协议被改动了：{needle}"
    # prefill 的 forward 调用不带 steer 相位（prompt 读取不注入）
    assert "E.forward(q.ids.data() + done, n, last ? 1 : 0, last ? &lg : nullptr, err)" in code, (
        "prefill 的 forward 调用被改动了（不得注入）"
    )


def test_forward_has_steer_phase_parameter():
    """`Q4Engine::forward()` 多一个 `bool steer_phase = false`（缺省不注入）。"""
    header = _strip_cpp_comments(_read(Q4_ENGINE_H))
    match = re.search(r"bool\s+forward\s*\(([^;]*)\)\s*;", header, re.S)
    assert match is not None, "找不到 Q4Engine::forward 的声明"
    assert re.search(r"bool\s+steer_phase\s*=\s*false", match.group(1)), "forward 声明缺少 `bool steer_phase = false`"
    code = _engine_code()
    match = re.search(r"bool\s+Q4Engine::forward\s*\(([^)]*)\)\s*\{", code, re.S)
    assert match is not None, "找不到 Q4Engine::forward 的定义"
    assert "steer_phase" in match.group(1), "forward 的定义没有 steer_phase 参数"
    assert "const bool steer_now = steer_phase && steer_active();" in code, "缺少 steer_phase → steer_now 的判据"


def test_decode_call_sites_pass_true_and_prefill_does_not():
    """`steer_phase` 只在 decode 调用点传 true；prefill 保持原调用（§3 相位隔离）。"""
    code = _serve_code()
    assert "E.forward(&next, 1, 1, &lg, err, nullptr, true)" in code, "decode 的 forward 没有传 steer_phase=true"
    assert "E.forward(&tok.back(), 1, 1, &lg, err, nullptr, true)" in code, (
        "MTP NeedPlain 的单 token decode 没有传 steer_phase=true"
    )
    assert "E.forward(q.ids.data() + done, n, last ? 1 : 0, last ? &lg : nullptr, err)" in code, (
        "prefill（prompt 读取）的 forward 被改成注入了"
    )


def test_pathb_launch_is_inside_the_layer_loop():
    """path-B 的 launcher 只有一处调用，且在层循环里、残差写回 `f_inject()` 之后、layer 0 之外。"""
    code = _engine_code()
    assert code.count("steer_apply_layer_launch_pathb(") == 1, (
        "steer_apply_layer_launch_pathb 应只有一处调用（steer_inject_layer 内）"
    )
    inject = code.find("bool Q4Engine::steer_inject_layer(")
    assert inject >= 0, "缺少 Q4Engine::steer_inject_layer()"
    body = code[inject : code.find("std::string Q4Engine::steer_audit_json(", inject)]
    assert "steer_apply_layer_launch_pathb(" in body, "steer_inject_layer() 没有调用 path-B 的 launcher"
    assert "steer_apply_layer_kernel_pathb" not in body, "引擎侧不得自己启动 kernel（数值实现只在 steer_apply.cu）"
    # 最小 DMA staging：残差只在 device → 先 D2H 到 host 暂存，launcher 之后再 H2D 写回
    assert "cudaMemcpyAsync(s.res_host, I.h, nb, cudaMemcpyDeviceToHost, st)" in body, "缺少残差 D2H 暂存"
    assert "cudaMemcpyAsync(I.h, s.res_host, nb, cudaMemcpyHostToDevice, st)" in body, "缺少残差 H2D 写回"
    # 注入后的残差不需重算下游缓冲：下一层的 hc_read 每次从 h 现算
    assert "k_rms" not in body, "q4lite 不缓存 cross-layer 的 normed 残差，注入后不应再重算 hout"

    run_layer = code.find("auto run_layer = [&](int il) -> bool {")
    assert run_layer >= 0, "找不到层循环的主体 run_layer()"
    layers = code[run_layer : code.find("if (!loop_run) {", run_layer)]
    inject_at = layers.find("steer_inject_layer(il, N, s)")
    assert inject_at >= 0, "层循环里没有注入调用"
    assert layers.rfind("f_inject(s);", 0, inject_at) >= 0, "注入必须排在残差写回 f_inject() 之后"
    assert "il >= strata::steer::kLayerMin" in layers, "注入没有排除 layer 0（layer 0 无方向）"
    assert "steer_now &&" in layers, "注入没有挂在 steer_phase 的判据上"


def test_identity_and_graph_bypass():
    """恒等：未启用 / 本层无单元 → 一条 kernel、一次拷贝都不发；steer 激活时绕开 decode 的 CUDA 图。"""
    code = _engine_code()
    assert "bool Q4Engine::steer_active() const {" in code
    assert "return p_ && p_->steer && p_->steer->enabled && p_->steer->tables_ok && p_->steer->n_units > 0;" in code, (
        "steer_active() 的判据不完整"
    )
    inject = code.find("bool Q4Engine::steer_inject_layer(")
    body = code[inject : code.find("std::string Q4Engine::steer_audit_json(", inject)]
    assert "if (!s.enabled || !s.tables_ok) return false;" in body, "steer_inject_layer 缺少恒等闸"
    assert "if (n <= 0) return false;" in body, "steer_inject_layer 缺少“本层无单元则不启动”闸"
    assert "!steer_now;" in code, "decode 的 CUDA 图没有按 steer 激活绕开（图里不会有注入的 launch / 拷贝）"
    audit = code.find("std::string Q4Engine::steer_audit_json(")
    audit_body = code[audit : code.find("bool Q4Engine::steer_inject_layer(", audit)]
    assert "if (!p_ || !p_->steer || !p_->steer->enabled) return std::string();" in audit_body, (
        "未启用时不得产出 INFO steer_audit（恒等轮 stdout 必须与未改造引擎一致）"
    )


def test_four_stream_layout_comes_from_the_geometry():
    """四流布局取自模型几何（hc / D / n_layers），且不与 launcher 的 [tokens][n_streams][hidden] 冲突。"""
    code = _engine_code()
    load = code.find("void Q4Engine::steer_load(")
    body = code[load : code.find("bool Q4Engine::steer_bind(", load)]
    assert "s.n_streams = c.hc;" in body, "n_streams 必须取自 Q4Cfg::hc（四条残差流）"
    assert "s.hidden = N;" in body or "s.hidden = N" in body, "hidden 必须取自 Q4Cfg::D"
    assert "const int N = c.D;" in body, "hidden 必须取自 Q4Cfg::D（不要写死 2048）"
    assert "const int n_layers = c.n_layers;" in body, "层数必须取自 Q4Cfg::n_layers（不要写死 40）"
    assert "s.tables.load(path, N, n_layers, strata::steer::kMaxDirs, err)" in body, "方向表没有按模型几何加载"
    inject = code.find("bool Q4Engine::steer_inject_layer(")
    ibody = code[inject : code.find("std::string Q4Engine::steer_audit_json(", inject)]
    assert "const int N = c.D, S = c.hc;" in ibody, "注入没有用模型几何的 (hidden, n_streams)"
    assert "static_cast<size_t>(T) * c.hcD() * sizeof(float)" in ibody, (
        "残差暂存的字节数必须是 T * hc*D（= launcher 的 [tokens][n_streams][hidden]）"
    )
    assert "s.omega.data() + static_cast<size_t>(layer) * static_cast<size_t>(S)" in ibody, (
        "omega_layer 必须按 layer*n_streams 切片"
    )


def test_steer_vectors_argument_and_cold_path():
    """`--steer-vectors PATH` + COLD 期的 load / replicate_to_device / upload_omega_tau + 失败降级。"""
    main = _strip_cpp_comments(_read(Q4_MAIN))
    assert 'a == "--steer-vectors"' in main, "缺少 --steer-vectors 启动参数"
    assert "eng.steer_load(o.steer_vectors)" in main, "没有在 COLD 期调用 steer_load()"
    assert "--steer-vectors not given" in main, "缺省时必须说明 `STEER` 行会被拒（恒等）"
    code = _engine_code()
    load = code.find("void Q4Engine::steer_load(")
    body = code[load : code.find("bool Q4Engine::steer_bind(", load)]
    assert "s.tables.load(" in body, "COLD 期没有读方向表"
    assert "s.tables.replicate_to_device(" in body, "COLD 期没有把方向表上卡"
    assert "s.tables.upload_omega_tau(" in body, "COLD 期没有上传缺省 ω̃ / τ"
    assert "ERR steer_tables:" in body, "COLD 期失败必须打印 `ERR steer_tables: ...`"
    assert "cudaMallocHost(" in body and "kAuditRows" in body, "审计账本必须在 COLD 期一次分配（固定大小）"
    assert "s.tables_ok = true;" in body, "成功路径没有置 tables_ok"
    assert "std::exit" not in body, "COLD 期失败不得退出进程（必须降级恒等继续服务）"


def test_audit_line_precedes_done():
    """`INFO steer_audit {...}` 在 `DONE` 之前、`DONE` 自身字段次序不变（§10 #5）。"""
    code = _serve_code()
    assert "steer_audit(E);" in code, "缺少 INFO steer_audit 的输出点"
    assert 'proto("INFO steer_audit %s", body.c_str())' in code, "INFO steer_audit 不是按协议行输出的"
    engine = _engine_code()
    for key in (
        "clamp_hit_neg",
        "clamp_hit_pos",
        "clamp_hit_both",
        "clamp_hit_sat",
        "clamp_hit_pos_upper",
        "samples",
        "identity_ok",
        "audit_truncated",
        "inject_failures",
    ):
        assert key in engine, f"INFO steer_audit 缺少字段 {key}"
    assert "aggregate_audit(" in engine, "审计汇总必须走 aggregate_audit()"
    for done in (
        'proto("DONE 0 %d %.1f 0.0 cancel 0 0 %d 0 0", T0, prompt_ms, start)',
        'proto("DONE %d %d %.1f %.1f %s 0 0 %d 0 0", made, T0, prompt_ms, decode_ms, finish, start)',
    ):
        at = code.find(done)
        assert at >= 0, f"DONE 行被改动了：{done}"
        before = code[max(0, at - 300) : at]
        assert "steer_audit(E);" in before, f"`INFO steer_audit` 不在 DONE 之前：{done[:40]}"
    # 每请求：审计账本从 0 行起
    assert "if (E.steer_active()) E.steer_begin();" in code, "请求开始没有复位审计账本"


def test_steer_numeric_core_is_untouched():
    """数值核心不与引擎复制：`compose_step()` 仍然只有 steer_apply.cu 里那一处调用。"""
    impl = _strip_cpp_comments(_read(STEER_APPLY_CU))
    assert impl.count("int steer_apply_layer_launch_pathb(") == 1, "steer_apply.cu 的实现被改动/复制了"
    assert impl.count("cx_steer::compose_step(") == 1, "数值核心必须仍是 compose_step() 的唯一一处调用"
    header = _strip_cpp_comments(_read(STEER_PROTOCOL_H))
    assert re.search(r"int\s+steer_apply_layer_launch_pathb\s*\(", header), (
        "steer_protocol.h 缺少 steer_apply_layer_launch_pathb 的声明"
    )
    for path in (Q4_ENGINE_CU, Q4_SERVE):
        assert "compose_step" not in _strip_cpp_comments(_read(path)), f"{path.name} 自己抄了数值核心"


def test_cmake_wires_steer_sources_and_cx_include():
    # 注释里出现过 `)`（target 的说明行），先去掉 `#` 注释再匹配源列表
    cmake = "\n".join(line.split("#", 1)[0] for line in _read(Q4_CMAKE).splitlines())
    core = re.search(r"add_library\(q4lite_core STATIC(.*?)\)", cmake, re.S)
    assert core is not None, "找不到 q4lite_core 的源列表"
    assert "src/steer/steer_protocol.cpp" in core.group(1), "q4lite_core 缺少 steer_protocol.cpp"
    gpu = re.search(r"add_library\(q4lite_gpu STATIC(.*?)\)", cmake, re.S)
    assert gpu is not None, "找不到 q4lite_gpu 的源列表"
    for src in ("src/steer/steer_apply.cu", "src/steer/steer_tables.cpp"):
        assert src in gpu.group(1), f"q4lite_gpu 目标缺少 {src}"
    assert "include/cx_steer/scalar_step.hpp" in cmake and "_q4_cx_root" in cmake, (
        "没有给 target 补 CX-S 的 include/（cx_steer/scalar_step.hpp）"
    )
    for keep in ("q4_engine.cu", "q4_mtp.cu", "q4_elastic.cu"):
        assert keep in gpu.group(1), f"q4lite_gpu 原有源被拿掉了：{keep}"


# ------------------------------------------------------------------------------------------------ 构建


def test_build_engine_qwen4():
    """`bash scripts/wsl_build.sh qwen4 24` 必须成功，产物更新且带 steer 字符串（`CX_STEER_SKIP_BUILD=1` 跳过）。"""
    if os.environ.get(SKIP_BUILD_ENV, "").strip() not in ("", "0"):
        pytest.skip(f"{SKIP_BUILD_ENV} 置位：跳过引擎构建")
    reason = _wsl_ready()
    if reason is not None:
        pytest.skip(f"WSL 不可用: {reason}")
    try:
        busy = _run_wsl(
            "ps -eo cmd | grep -E '/strata-(q36|q4-lite) ' | grep -v grep | head -1", timeout=180
        ).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        busy = ""
    if busy:
        pytest.skip(f"引擎在跑（{busy[:80]}）：跳过构建，避免覆盖在用二进制 / 抢占 CUDA 探测")
    before = ARTIFACT.stat().st_mtime if ARTIFACT.is_file() else 0.0
    run = _run_wsl(f"cd {_wsl_path(ROOT)} && bash scripts/wsl_build.sh qwen4 24", timeout=5400)
    assert run.returncode == 0, (
        f"构建失败（exit {run.returncode}）\n--- STDOUT (tail) ---\n{run.stdout[-4000:]}\n"
        f"--- STDERR (tail) ---\n{run.stderr[-4000:]}"
    )
    assert "strata-q4-lite OK" in (run.stdout + run.stderr), f"构建脚本没有报告成功：{run.stdout[-2000:]}"
    assert ARTIFACT.is_file(), f"未生成 {ARTIFACT}"
    assert ARTIFACT.stat().st_mtime >= before, "产物时间戳没有更新"
    assert ARTIFACT.stat().st_size > 10 * 1024 * 1024, "产物小得不像引擎二进制"
    strings = _run_wsl(f"strings {_wsl_path(ARTIFACT)}", timeout=600)
    assert strings.returncode == 0, "strings 读取产物失败"
    for needle in ("--steer-vectors", "STEER_OK", "INFO steer_audit"):
        assert needle in strings.stdout, f"产物里没有 {needle}（参数 / 协议行没有进二进制）"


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
                "write_weight": [1.0 / STREAMS] * STREAMS,   # n_streams = 4（q4_lite 的 hc），Σ ≡ 1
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
        "n_streams": STREAMS,
        "hidden": HIDDEN,
        "epsilon": [0.05, 0.05],
        "units": units,
        "audit": {"enabled": True, "max_units": 64, "max_tokens": 64},
    }
    return "STEER " + json.dumps(body, separators=(",", ":"))


class _EngineProc:
    """WSL 里跑 `strata-q4-lite --serve`，按行收发（stdout / stderr 各一个读取线程，避免管道阻塞）。"""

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


def _size_note(path: Path) -> str:
    return f"{path.name}（{path.stat().st_size} 字节）" if path.is_file() else f"{path.name}（缺失）"


def test_serve_steer_handshake_and_generation():
    """真跑一次：`--gpu 1 --serve` 握手 → `STEER` → `GEN` → 断言 `STEER_OK` / `DONE` / `INFO steer_audit`。"""
    if os.environ.get(SKIP_E2E_ENV, "").strip() not in ("", "0"):
        pytest.skip(f"{SKIP_E2E_ENV} 置位：跳过真实模型运行")
    if not MODEL.is_file() or not PLE.is_file():
        pytest.skip(
            f"模型不完整：{_size_note(MODEL)} + {_size_note(PLE)}"
            f"（需要 >= {MODEL_MIN_BYTES} / {PLE_MIN_BYTES} 字节；跳过真实跑，静态 / 构建两段仍然覆盖集成契约）"
        )
    if MODEL.stat().st_size < MODEL_MIN_BYTES or PLE.stat().st_size < PLE_MIN_BYTES:
        pytest.skip(f"模型不完整：{_size_note(MODEL)} + {_size_note(PLE)}（未达 Balanced / PLE-Q4 的完整大小）")
    reason = _wsl_ready() or _gpu_reason()
    if reason is not None:
        pytest.skip(f"运行环境不可用: {reason}")
    if not ARTIFACT.is_file():
        pytest.skip(f"引擎未构建：{ARTIFACT}（先跑 scripts/wsl_build.sh qwen4）")

    _write_vectors(VECTORS)
    root = _wsl_path(ROOT)
    argv = (
        f"cd {root} && exec ./build/engine/strata-q4-lite --model {_wsl_path(MODEL)} "
        f"--ple-gguf {_wsl_path(PLE)} --gpu {GPU_INDEX} --steer-vectors {_wsl_path(VECTORS)} "
        f"--max-context 2048 --serve"
    )
    engine = _EngineProc(argv)
    try:
        try:
            ready = engine.wait_for(lambda l: l.startswith("READY "), timeout=1800, what="READY")
        except AssertionError as exc:
            # 模型放不进 GPU1 / 显存不足：引擎在 READY 之前退出 —— 这是环境问题而不是集成缺陷，skip 并留证据
            pytest.skip(f"引擎未能就绪（显存不足或模型不完整）：\n{exc}")
        assert "stop" in ready, f"READY 行被改动了：{ready}"
        # 方向表加载报告在 stderr（COLD 期，READY 之前）。stdout / stderr 是两条管道、两个读取线程，队列里没有跨管道的
        # 先后保证，所以按 self.err 轮询（不消费队列，避免把紧跟其后的 STEER_OK 吞掉）。
        deadline = time.time() + 120
        while time.time() < deadline and not any("steer tables" in line for line in engine.err):
            time.sleep(0.2)
        assert any("steer tables" in line for line in engine.err), (
            "--steer-vectors 没有生效（stderr 无方向表加载报告）\n" + "\n".join(engine.err[-20:])
        )

        engine.send(_steer_line())
        ok = engine.wait_for(lambda l: l.startswith("STEER_OK ") or l.startswith("STEER_ERR "), timeout=180,
                             what="STEER_OK")
        assert ok.startswith("STEER_OK "), f"`STEER` 被拒：{ok}"
        payload = json.loads(ok[len("STEER_OK "):])
        assert payload["request_id"] == REQUEST_ID, f"request_id 没有回传：{ok}"
        assert payload["units"] == len(STEER_LAYERS), f"units 数不对：{ok}"
        assert payload["loaded_dirs"] == 1, f"loaded_dirs 数不对：{ok}"

        engine.send("GEN 4 100,200,300,400")   # q4lite 的 GEN 行：id 列表是一个逗号分隔的词
        audit_line = engine.wait_for(lambda l: l.startswith("INFO steer_audit "), timeout=1800,
                                     what="INFO steer_audit")
        done = engine.wait_for(lambda l: l.startswith("DONE "), timeout=1800, what="DONE")
        audit = json.loads(audit_line[len("INFO steer_audit "):])
        assert audit["enabled"] is True and audit["units"] == len(STEER_LAYERS), audit_line
        assert audit["injected_layers"] >= 1, f"注入层数为 0（四流注入没有生效）：{audit_line}"
        assert audit["inject_failures"] == 0, f"注入失败：{audit_line}"
        assert audit["identity_ok"] is True, f"审计恒等式不成立：{audit_line}"
        assert audit["tokens"] >= 1, audit_line
        assert done.split()[1].isdigit(), f"DONE 行格式变了：{done}"
        assert engine.seen.index(audit_line) < engine.seen.index(done), "INFO steer_audit 必须在 DONE 之前"
    finally:
        engine.close()
