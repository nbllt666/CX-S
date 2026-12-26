"""`STEER` 引擎补丁（vendor/strata/engine/src/steer/）的交付测试。

分两段：

1. **静态检查**（任何环境都跑）：新增文件齐全、协议解析器无第三方依赖（除标准库与可选 nlohmann 外）、
   kernel 走 `compose_step()` 而不是内联公式、编译命令无 fast-math、`write_weight` 长度由 `n_streams` 校验、
   serve 循环本体（`q4_serve.hpp`）未被本补丁触碰（`q36_engine.cu` 的接入见 `test_q36_steer_integration.py`）、
   `apply.ps1` 幂等且用 git 校验改动面；
   第二阶段另加：方向表加载器（`steer_tables.*`）的 API / 两种格式 / 校验项，以及路径 B kernel 与 launcher 的形状。
2. **动态检查**（需 WSL + nvcc；GPU 不可用时只 skip GPU 那项并说明原因）：用 nvcc 真编译
   `steer_protocol_test`、`steer_apply_test`（路径 A + 路径 B 两套用例）与 `steer_tables_test` 并运行，再用
   `cx_steer.scalar.compose_step` + float32 循环复算 `tests/fixtures/steer_apply_golden.json`（路径 B 的 `p_j`
   按 kernel 的 256 线程归约树复刻，否则审计槽对不上 bits）。

数值口径（与 `engine_patch/STEER_PROTOCOL.md` §7 一致）：
- 审计槽 `p_pre` / `hit_lo` / `hit_hi` → **逐 bit 相等**（全部来自 `compose_step()`；路径 B 的 `p_j` 由同一棵
  block 归约树复算，因此仍然是 bits_equal）；
- `ΔH`（`r_out`）、`s`、`λ`、`δ` → **abs ≤ 1e-5**（设备侧 block 树形归约 vs 顺序求和，舍入顺序不同）。
"""

from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
STEER_DIR = ROOT / "vendor" / "strata" / "engine" / "src" / "steer"
PROTOCOL_H = STEER_DIR / "steer_protocol.h"
PROTOCOL_CPP = STEER_DIR / "steer_protocol.cpp"
PROTOCOL_TEST = STEER_DIR / "steer_protocol_test.cpp"
APPLY_CU = STEER_DIR / "steer_apply.cu"
APPLY_TEST_CU = STEER_DIR / "steer_apply_test.cu"
TABLES_H = STEER_DIR / "steer_tables.h"
TABLES_CPP = STEER_DIR / "steer_tables.cpp"
TABLES_TEST = STEER_DIR / "steer_tables_test.cpp"
GGUF_READER = ROOT / "vendor" / "strata" / "engine" / "include" / "strata" / "artifact" / "gguf_reader.hpp"
PATCH_DOC = ROOT / "engine_patch" / "STEER_PROTOCOL.md"
APPLY_PS1 = ROOT / "engine_patch" / "apply.ps1"
GOLDEN_JSON = ROOT / "tests" / "fixtures" / "steer_apply_golden.json"
Q4_SERVE = ROOT / "vendor" / "strata" / "engine" / "src" / "q4lite" / "q4_serve.hpp"
Q36_ENGINE = ROOT / "vendor" / "strata" / "engine" / "src" / "qwen35" / "q36_engine.cu"

WSL_DISTRO = "Ubuntu-24.04"
WSL_NVCC = "/usr/local/cuda/bin/nvcc"
NVCC_FLAGS = (
    "-O3 -std=c++17 -fmad=false -prec-div=true -prec-sqrt=true -ftz=false -lineinfo "
    "-I/mnt/c/CX-S/include -I/mnt/c/CX-S/include/cx_steer"
)
# 方向表加载器复用 vendor 自带的只读 GGUF reader（header-only），因此多一个 include 目录。
ENGINE_INCLUDE_FLAG = "-I/mnt/c/CX-S/vendor/strata/engine/include"
BUILD_DIR_REL = "build/engine_patch"
TOL = 1e-5
# 必须等于 steer_apply.cu 的 kSteerBlock：路径 B 的 p_j 依赖这棵归约树。
REF_BLOCK = 256
PATHB_GUARD = np.float32(1.0) + np.float32(1e-6)

# 允许的依赖：C++ 标准库 + CUDA runtime + POSIX 头（golden 目录）+ 本仓库 cx_steer 头；nlohmann 属“允许但未使用”。
ALLOWED_ANGLE_INCLUDES = {
    "cassert",
    "cctype",
    "cmath",
    "cstddef",
    "cstdint",
    "cstdio",
    "cstdlib",
    "cstring",
    "limits",
    "memory",
    "string",
    "string_view",
    "utility",
    "vector",
    "cuda_runtime.h",
    "sys/stat.h",
    "sys/types.h",
}
ALLOWED_ANGLE_PREFIXES = ("cx_steer/", "nlohmann/")
ALLOWED_QUOTED_INCLUDES = {"steer_protocol.h", "steer_tables.h"}
# 方向表加载器额外允许：vendor 自带的只读 GGUF reader（header-only，作为“复用而非重写”的证据）。
ALLOWED_TABLES_QUOTED_INCLUDES = ALLOWED_QUOTED_INCLUDES | {"strata/artifact/gguf_reader.hpp"}


# ------------------------------------------------------------------------------------------------ 文本工具


def _read(path: Path) -> str:
    assert path.is_file(), f"缺少文件: {path}"
    return path.read_text(encoding="utf-8")


def _strip_cpp_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return "\n".join(line.split("//", 1)[0] for line in src.splitlines())


def _strip_ps_comments(src: str) -> str:
    src = re.sub(r"<#.*?#>", "", src, flags=re.S)
    return "\n".join(line.split("#", 1)[0] for line in src.splitlines())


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


def _f32_from_bits(bits: str) -> np.float32:
    return np.float32(struct.unpack("<f", struct.pack("<I", int(bits, 16)))[0])


def _bits_of(value) -> int:
    return struct.unpack("<I", struct.pack("<f", float(value)))[0]


# ------------------------------------------------------------------------------------------------ 静态检查


def test_patch_files_exist():
    for path in (PROTOCOL_H, PROTOCOL_CPP, PROTOCOL_TEST, APPLY_CU, APPLY_TEST_CU, TABLES_H, TABLES_CPP, TABLES_TEST,
                 PATCH_DOC, APPLY_PS1):
        assert path.is_file(), f"缺少本任务交付的文件: {path}"
    assert Path(__file__).is_file()


def test_protocol_has_no_new_dependency():
    """除标准库 / CUDA runtime / cx_steer 头（可选 nlohmann）外，不引入任何第三方依赖。"""
    for path in (PROTOCOL_H, PROTOCOL_CPP, PROTOCOL_TEST, APPLY_CU, APPLY_TEST_CU):
        code = _strip_cpp_comments(_read(path))
        for include in re.findall(r"#\s*include\s*<([^>]+)>", code):
            assert include in ALLOWED_ANGLE_INCLUDES or include.startswith(ALLOWED_ANGLE_PREFIXES), (
                f"{path.name} 引入了新依赖 <{include}>；只允许标准库 / cuda_runtime / cx_steer（可选 nlohmann）"
            )
        for include in re.findall(r'#\s*include\s*"([^"]+)"', code):
            assert include in ALLOWED_QUOTED_INCLUDES, f"{path.name} 引入了本地头 {include}"

    # 仓库里没有 vendored nlohmann，因此也不允许出现它的使用（只允许“可选”这一事实本身）
    for path in (PROTOCOL_H, PROTOCOL_CPP):
        assert "nlohmann" not in _strip_cpp_comments(_read(path)), (
            f"{path.name} 使用了 nlohmann；vendor 内没有该库，必须用内置最小 JSON 解析器"
        )


def test_kernel_uses_compose_step_only():
    code = _strip_cpp_comments(_read(APPLY_CU))
    assert re.search(r"template\s*<\s*int\s+MAX_STREAMS\s*>", code), "kernel 必须按 MAX_STREAMS 模板化"
    assert re.search(r"__global__\s+void\s+steer_apply_layer_kernel\s*\(", code), "缺少 steer_apply_layer_kernel"
    assert "cx_steer::compose_step(" in code, "kernel 未调用 compose_step()（禁止内联 Δp / p_pre / clamp 公式）"

    # 单 header 的唯一落点：kernel 不得自己写合成/钳位公式
    assert "3.0f / inv_sigma" not in code, "kernel 出现内联 Step 4 安全边界公式"
    assert not re.search(r"\bg\s*-\s*1\.0f", code), "kernel 出现内联 (g−1) 阻尼项"
    assert not re.search(r"(?<![A-Za-z0-9_])clamp\s*\(", code), "kernel 出现内联 clamp() 分叉公式"
    assert not re.search(r"\bfminf\b|\bfmaxf\b|__fmin|__fmax", code), "kernel 使用了 fmin/fmax（clamp 必须纯 IEEE 比较）"

    # 一个 block 一个 token
    assert "blockIdx.x" in code, "kernel 必须按 token（blockIdx.x）切 block"
    assert "SteerAuditSlot" in code, "kernel 未写 8B 审计槽"


def test_pathb_kernel_and_launcher_exist():
    """路径 B：kernel 入口 + host 入口，且 Step 4-9 只有一份实现（路径 A 的 p_dev 入口保留）。"""
    code = _strip_cpp_comments(_read(APPLY_CU))
    assert re.search(r"__global__\s+void\s+steer_apply_layer_kernel_pathb\s*\(", code), (
        "缺少 steer_apply_layer_kernel_pathb"
    )
    assert re.search(r"int\s+steer_apply_layer_launch_pathb\s*\(", code), "缺少 steer_apply_layer_launch_pathb"
    # 原 p_dev 入口必须还在（不得删改）
    assert re.search(r"__global__\s+void\s+steer_apply_layer_kernel\s*\(", code), "原 steer_apply_layer_kernel 被删"
    assert re.search(r"int\s+steer_apply_layer_launch\s*\(", code), "原 steer_apply_layer_launch 被删"

    # 路径 B 的公式：p_j = Σ_s ω_s ⟨h_s, v̂_j⟩ / (1 + kPathBGuardDelta)，ω_s = write_weight[s]
    assert "kPathBGuardDelta" in code, "路径 B 缺少 /(1+1e-6) 的分母保护"
    assert re.search(r"1\.0f\s*\+\s*cx_steer::kPathBGuardDelta", code), "路径 B 的分母不是 1 + kPathBGuardDelta"
    assert re.search(r"u\.write_weight\[s\]", code), "路径 B 的 ω_s 必须取 units[j].write_weight[s]"

    # 单一实现：整个文件只出现一次 compose_step() 调用（两条入口共用 steer_steps()）
    assert code.count("cx_steer::compose_step(") == 1, "Step 4-6 必须只有一处 compose_step()（路径 A/B 共用）"
    assert "steer_steps<MAX_STREAMS>" in code, "缺少两条入口共用的 steer_steps()"
    # 路径 B 不得自己再写 clamp()/阈值合成公式
    assert not re.search(r"(?<![A-Za-z0-9_])clamp\s*\(", code), "路径 B 出现内联 clamp() 分叉公式"


def test_pathb_launcher_has_no_p_dev():
    """路径 B 的签名里没有 p_dev：p_j 在 kernel 内现算，不能悄悄回落到冻结投影。"""
    code = _strip_cpp_comments(_read(APPLY_CU))
    match = re.search(r"int\s+steer_apply_layer_launch_pathb\s*\((.*?)\)\s*\{", code, re.S)
    assert match is not None, "找不到 steer_apply_layer_launch_pathb 的定义"
    signature = match.group(1)
    assert "p_dev" not in signature, "路径 B 的 launcher 不应接受 p_dev"
    for needle in ("residual", "dir_table", "assistant_axis", "omega_layer", "tau", "epsilon_pair", "audit"):
        assert needle in signature, f"路径 B 的 launcher 缺少参数 {needle}"
    # ω_s 只来自 units[j].write_weight[s]：不读逐元素 read gate
    assert "gates" not in code, "本补丁不引入逐元素 read gate（路径 B 只用标量 ω_s）"


def test_steer_tables_api_and_formats():
    """方向表加载器：两种格式（GGUF 复用 / JSON 兜底）、上卡、ω̃/τ 上传、校验项都在。"""
    header = _strip_cpp_comments(_read(TABLES_H))
    assert re.search(r"struct\s+SteerTables\s*\{", header), "缺少 SteerTables"
    for signature in (
        r"int\s+load\s*\(\s*const\s+std::string&\s+path\s*,\s*int\s+hidden\s*,\s*int\s+num_layers\s*,\s*int\s+max_dirs\s*,"
        r"\s*std::string&\s+err\s*\)",
        r"int\s+replicate_to_device\s*\(\s*int\s+devices\s*,\s*std::string&\s+err\s*\)",
        r"int\s+upload_omega_tau\s*\(\s*const\s+float\*\s+omega\s*,\s*int\s+n_streams\s*,\s*const\s+float\*\s+tau\s*,"
        r"\s*std::string&\s+err\s*\)",
        r"void\s+free\s*\(\s*\)",
    ):
        assert re.search(signature, header, re.S), f"SteerTables 缺少接口: {signature}"
    # 方向表布局（T0.3 NFR-1）：仅活跃层常驻，dirs=[max_dirs][n_active][hidden] + axis [num_layers][hidden]
    assert "kAxisNormTol" in header and re.search(r"kAxisNormTol\s*=\s*1e-4", header), "axis 单位化容差必须是 1e-4"
    assert re.search(r"int\s+device_dir_stride\s*\(\s*\)\s*const\s*\{[^}]*active_layer_count\s*\(\s*\)\s*\*\s*hidden",
                     header, re.S), "device_dir_stride() 必须是 active_layer_count()*hidden（活跃层紧凑表行距）"
    assert re.search(r"std::vector<int>\s+active_layers\s*;", header), "缺少活跃层列表 active_layers"
    assert re.search(r"const\s+float\*\s+layer_dirs_host\s*\(\s*int\s+layer\s*,\s*int&\s+dir_stride\s*\)\s*const",
                     header, re.S), "缺少 layer_dirs_host(layer, dir_stride)（非活跃层返回共享零表）"

    cpp = _strip_cpp_comments(_read(TABLES_CPP))
    assert '#include "strata/artifact/gguf_reader.hpp"' in cpp, (
        "GGUF 侧必须复用 vendor 自带只读 reader（strata/artifact/gguf_reader.hpp）"
    )
    assert GGUF_READER.is_file(), "vendor 的 GGUF reader 头不存在，复用前提被破坏"
    for key in ('"direction."', '"assistant_axis."', "steer_vectors.json"):
        assert key in cpp, f"缺少方向表键名 / 格式标记: {key}"
    for needle in ("cudaMalloc", "cudaMemcpy", "cudaSetDevice"):
        assert needle in cpp, f"上卡路径缺少 {needle}"
    for code_name in ("kSteerTableErrMissing", "kSteerTableErrUnitNorm", "kSteerTableErrValue",
                      "kSteerTableErrDims", "kSteerTableErrZeroLayer", "kSteerTableErrOmega", "kSteerTableErrTau"):
        assert code_name in cpp and code_name in header, f"缺少错误码 {code_name}"
    # 非有限分量必须显式拒绝（NaN / INF），不能静默透过
    assert re.search(r"std::isfinite\s*\(", cpp), "缺少 NaN / INF 的有限性校验"


def test_steer_tables_has_no_new_dependency():
    """方向表加载器只允许标准库 / CUDA runtime / cx_steer / 本目录头 / vendor 的 GGUF reader。"""
    for path in (TABLES_H, TABLES_CPP, TABLES_TEST):
        code = _strip_cpp_comments(_read(path))
        for include in re.findall(r"#\s*include\s*<([^>]+)>", code):
            assert include in ALLOWED_ANGLE_INCLUDES or include.startswith(ALLOWED_ANGLE_PREFIXES), (
                f"{path.name} 引入了新依赖 <{include}>"
            )
        for include in re.findall(r'#\s*include\s*"([^"]+)"', code):
            assert include in ALLOWED_TABLES_QUOTED_INCLUDES, f"{path.name} 引入了本地头 {include}"


def test_audit_slot_is_8_bytes():
    header = _strip_cpp_comments(_read(PROTOCOL_H))
    assert re.search(r"struct\s+SteerAuditSlot\s*\{[^}]*float\s+p_pre;[^}]*unsigned\s+char\s+hit_lo;"
                     r"[^}]*unsigned\s+char\s+hit_hi;", header, re.S), "SteerAuditSlot 必须是 p_pre + hit_lo + hit_hi"
    assert re.search(r"static_assert\s*\(\s*sizeof\s*\(\s*SteerAuditSlot\s*\)\s*==\s*8", header), (
        "SteerAuditSlot 的 8B 断言缺失"
    )
    assert re.search(r"using\s+SteerUnit\s*=\s*cx_steer::InjectUnitPOD<\s*kMaxStreams\s*>", header), (
        "SteerUnit 必须是 cx_steer::InjectUnitPOD<kMaxStreams>"
    )


def test_protocol_limits_are_v1():
    header = _strip_cpp_comments(_read(PROTOCOL_H))
    for pattern in (
        r"kProtocolVersion\s*=\s*1",
        r"kMaxStreams\s*=\s*4",
        r"kMaxUnits\s*=\s*64",
        r"kMaxDirs\s*=\s*256",
        r"kLegacyMaxDirs\s*=\s*16",
        r"kLayerMin\s*=\s*1",
        r"kLayerMax\s*=\s*39",
    ):
        assert re.search(pattern, header), f"协议常量缺失或改值: {pattern}"


def test_write_weight_length_is_driven_by_n_streams():
    code = _strip_cpp_comments(_read(PROTOCOL_CPP))
    assert re.search(r"items\.size\(\)\s*!=\s*static_cast<std::size_t>\(n_streams\)", code), (
        "write_weight 的长度必须按 n_streams 校验（禁止写死 4）"
    )
    assert re.search(r"kWriteWeightSumTol", code), "缺少 write_weight 的 Σ≈1 容差校验"
    assert re.search(r"w\s*<\s*0\.0f", code), "缺少 write_weight 的逐项 ≥ 0 校验"
    # tau / epsilon / units 上限
    assert re.search(r"t\s*<\s*0\.0f", code), "缺少 tau ≥ 0 校验"
    assert re.search(r"kMaxUnits", code), "缺少 units ≤ 64 校验"
    assert re.search(r"x\s*>\s*0\.0f", code), "缺少 epsilon > 0 校验"


def test_no_fast_math_in_this_patch():
    """本补丁的任何“实际编译命令”都不得出现 fast-math（注释里记录禁令不算违规）。"""
    for path in (APPLY_CU, APPLY_TEST_CU, PROTOCOL_CPP, PROTOCOL_TEST, TABLES_CPP, TABLES_TEST):
        code = _strip_cpp_comments(_read(path))
        assert "--use_fast_math" not in code, f"{path.name} 出现 --use_fast_math"
        assert "-ffast-math" not in code, f"{path.name} 出现 -ffast-math"

    script = _strip_ps_comments(_read(APPLY_PS1))
    assert "--use_fast_math" not in script, "apply.ps1 的实际命令出现 --use_fast_math"
    assert "-ffast-math" not in script, "apply.ps1 的实际命令出现 -ffast-math"

    test_src = _strip_cpp_comments(_read(Path(__file__)))
    assert "--use_fast_math" in test_src  # 只作为“被检查的字符串”出现在本文件里
    assert "NVCC_FLAGS" in test_src


def test_serve_loops_are_untouched():
    """本补丁（协议 / 注入核 / 方向表）不修改 serve 循环本体的协议语义。

    两个引擎的接入都是**后续阶段**的独立交付（`tests/test_q36_steer_integration.py`、
    `tests/test_q4lite_steer_integration.py`）：这里只要求两条 serve 行协议的 `READY` / `GEN` / `DONE` 与
    `GEN` 的 key=value 白名单保持原样，注入只在 `GEN` 派发之前多一个独立的 `STEER` 控制行分支。
    """
    q4 = _strip_cpp_comments(_read(Q4_SERVE))
    for needle in (
        'proto("READY %d stop", max_ctx)',
        'proto("DONE %d %d %.1f %.1f %s 0 0 %d 0 0", made, T0, prompt_ms, decode_ms, finish, start)',
        'proto("DONE 0 %d %.1f 0.0 cancel 0 0 %d 0 0", T0, prompt_ms, start)',
        'err = "unsupported key " + key;',
    ):
        assert needle in q4, f"{Q4_SERVE.name} 的 serve 行协议被改动了：{needle}"
    assert 'line.rfind("STEER ", 0) == 0' in q4, f"{Q4_SERVE.name} 缺少 `STEER` 控制行分支（见集成测试）"
    assert "STEER " in _read(Q36_ENGINE), "q36_engine.cu 缺少集成阶段的 `STEER` 控制行分支（见集成测试）"
    assert PATCH_DOC.is_file(), "缺少集成调用点清单"


def test_patch_doc_has_required_sections():
    doc = _read(PATCH_DOC)
    for needle in (
        "## 2. 顶层字段",
        "## 3. `units[]` 字段",
        "## 5. 错误码表",
        "## 6. 审计回传字段",
        "## 8. 固定 GPU 表",
        "## 9. 恒等与降级规则",
        "## 10. 集成调用点清单",
        "## 13. 方向表加载",
        "## 14. 路径 B",
        "steer_tables",
        "steer_apply_layer_kernel_pathb",
        "steer_apply_layer_launch_pathb",
        "strata/artifact/gguf_reader.hpp",
        "steer_vectors.json",
        "replicate_to_device",
        "upload_omega_tau",
        "q4_serve.hpp",
        "q36_engine.cu",
        "block_layer_post",
        "禁止",
        "<!-- STEER-PATCH-MANIFEST BEGIN -->",
    ):
        assert needle in doc, f"STEER_PROTOCOL.md 缺少内容: {needle}"
    # 错误码表必须覆盖 v1 的 19 个错误码
    for code in range(1, 20):
        assert re.search(rf"\|\s*{code}\s*\|", doc), f"错误码表缺少 code={code}"


def test_apply_script_is_idempotent_and_checks_git():
    script = _strip_ps_comments(_read(APPLY_PS1))
    assert "git" in script and "status" in script and "--porcelain" in script, "缺少 git status --porcelain 校验"
    assert "vendor\\strata" in script or "vendor/strata" in script, "缺少 vendor/strata 路径"
    assert "[regex]::Replace" in script, "清单块必须用“替换”而不是“追加”（幂等）"
    assert "STEER-PATCH-MANIFEST BEGIN" in script and "STEER-PATCH-MANIFEST END" in script
    assert "engine/src/steer/" in script, "git 校验的允许范围必须是 engine/src/steer/"
    assert "Set-Content" in script and "-CheckOnly" in script


# ------------------------------------------------------------------------------------------------ 动态检查


def _cuda_unavailable_reason() -> str | None:
    wsl = shutil.which("wsl.exe") or (
        r"C:\Windows\System32\wsl.exe" if Path(r"C:\Windows\System32\wsl.exe").exists() else None
    )
    if wsl is None:
        return "未找到 wsl.exe"
    try:
        probe = _run_wsl(f"test -x {WSL_NVCC} && {WSL_NVCC} --version | tail -n 1", timeout=180)
    except subprocess.TimeoutExpired:
        return f"WSL({WSL_DISTRO}) 探测超时"
    if probe.returncode != 0 or "cuda" not in probe.stdout.lower():
        return f"WSL({WSL_DISTRO}) 内 {WSL_NVCC} 不可用：{(probe.stderr or probe.stdout).strip()[:200]}"
    return None


def _gpu_unavailable_reason() -> str | None:
    try:
        probe = _run_wsl("nvidia-smi -L", timeout=180)
    except subprocess.TimeoutExpired:
        return "nvidia-smi 探测超时"
    if probe.returncode != 0 or "GPU" not in probe.stdout:
        return f"WSL 内 GPU 不可见：{(probe.stderr or probe.stdout).strip()[:200]}"
    return None


@pytest.fixture(scope="session")
def cuda_env() -> str:
    reason = _cuda_unavailable_reason()
    if reason is not None:
        pytest.skip(f"WSL CUDA 不可用: {reason}")
    return WSL_DISTRO


@pytest.fixture(scope="session")
def binaries(cuda_env: str) -> dict[str, Path]:
    """用 nvcc 真编译三个单测（命令与 STEER_PROTOCOL.md §11 / §13.6 一致）。"""
    root = _wsl_path(ROOT)
    steer = _wsl_path(STEER_DIR)
    mkdir = _run_wsl(f"mkdir -p {root}/{BUILD_DIR_REL}", timeout=120)
    assert mkdir.returncode == 0, f"无法创建 {BUILD_DIR_REL}: {mkdir.stderr}"

    jobs = {
        "steer_protocol_test": (f"{steer}/steer_protocol.cpp {steer}/steer_protocol_test.cpp", ""),
        "steer_apply_test": (f"{steer}/steer_apply.cu {steer}/steer_apply_test.cu", ""),
        # 方向表加载器复用 vendor 的只读 GGUF reader（header-only），所以多一个 include 目录
        "steer_tables_test": (f"{steer}/steer_tables.cpp {steer}/steer_tables_test.cpp", ENGINE_INCLUDE_FLAG),
    }
    out: dict[str, Path] = {}
    for name, (sources, extra) in jobs.items():
        cmd = f"cd {root} && {WSL_NVCC} {NVCC_FLAGS} {extra} -arch=native -o {BUILD_DIR_REL}/{name} {sources}"
        result = _run_wsl(cmd, timeout=900)
        assert result.returncode == 0, (
            f"nvcc 编译失败（{name}）\n命令: {cmd}\n--- STDOUT ---\n{result.stdout}\n--- STDERR ---\n{result.stderr}"
        )
        out[name] = ROOT / BUILD_DIR_REL / name
        assert out[name].is_file(), f"未生成 {out[name]}"
    return out


def test_protocol_test_runs(binaries: dict[str, Path]):
    run = _run_wsl(f"cd {_wsl_path(ROOT)} && ./{BUILD_DIR_REL}/steer_protocol_test", timeout=300)
    assert run.returncode == 0, f"协议单测退出码 {run.returncode}\n{run.stdout}\n{run.stderr}"
    assert "STEER_PROTOCOL_TEST_FAIL" not in run.stdout, run.stdout
    match = re.search(r"STEER_PROTOCOL_TEST_PASS\s+n=(\d+)", run.stdout)
    assert match is not None, f"缺失通过标记：\n{run.stdout}"
    assert int(match.group(1)) >= 60, f"检查项 {match.group(1)} < 60"


def test_apply_test_runs_on_gpu(binaries: dict[str, Path]):
    reason = _gpu_unavailable_reason()
    if reason is not None:
        pytest.skip(f"GPU 不可用（编译已通过，运行跳过）: {reason}")
    run = _run_wsl(f"cd {_wsl_path(ROOT)} && ./{BUILD_DIR_REL}/steer_apply_test", timeout=300)
    assert run.returncode == 0, f"GPU 单测退出码 {run.returncode}\n{run.stdout}\n{run.stderr}"
    assert "STEER_APPLY_TEST_FAIL" not in run.stdout, run.stdout
    match = re.search(r"STEER_APPLY_TEST_PASS\s+n_cases=(\d+)", run.stdout)
    assert match is not None, f"缺失通过标记：\n{run.stdout}"
    assert int(match.group(1)) >= 6, f"用例数 {match.group(1)} < 6（路径 A + 路径 B 都要覆盖）"
    assert GOLDEN_JSON.is_file(), "GPU 单测未写出 tests/fixtures/steer_apply_golden.json"


def test_tables_test_runs(binaries: dict[str, Path]):
    """方向表加载器单测（纯 host；有 GPU 时顺带跑上卡 / ω̃ / τ 检查）。"""
    run = _run_wsl(f"cd {_wsl_path(ROOT)} && ./{BUILD_DIR_REL}/steer_tables_test", timeout=300)
    assert run.returncode == 0, f"方向表单测退出码 {run.returncode}\n{run.stdout}\n{run.stderr}"
    assert "STEER_TABLES_TEST_FAIL" not in run.stdout, run.stdout
    match = re.search(r"STEER_TABLES_TEST_PASS\s+n=(\d+)", run.stdout)
    assert match is not None, f"缺失通过标记：\n{run.stdout}"
    assert int(match.group(1)) >= 30, f"检查项 {match.group(1)} < 30"


def _tree_dot(h_row, v_row) -> np.float32:
    """`steer_apply.cu` 的 `block_sum<256>` 的位级镜像（D ≤ 256 → 每线程至多一个 d，其余线程贡献 +0）。

    kernel 的归约是“256 个槽 + stride 128→1 折半相加”，与顺序点积的舍入顺序不同；路径 B 的 `p_j` 直接进
    `compose_step()`，所以审计槽要对上 bits 就必须复刻这棵树，而不是写 `sum(h*v)`。
    """
    f32 = np.float32
    scratch = [f32(0.0)] * REF_BLOCK
    for d, (a, b) in enumerate(zip(h_row, v_row)):
        assert d < REF_BLOCK, "hidden > kSteerBlock 时 kernel 每线程处理多个 d，本镜像不适用"
        scratch[d] = f32(a * b)
    stride = REF_BLOCK // 2
    while stride > 0:
        for i in range(stride):
            scratch[i] = f32(scratch[i] + scratch[i + stride])
        stride //= 2
    return scratch[0]


def _pathb_projection(token_streams, dirs, weights, units, j) -> np.float32:
    """路径 B：`p_j = Σ_s ω_s·⟨h_s, v̂_j⟩ / (1+1e-6)`，`ω_s` = `units[j].write_weight[s]`（乘、加分开）。"""
    f32 = np.float32
    slot = int(units[j]["dir_slot"])
    acc = f32(0.0)
    for s, h_row in enumerate(token_streams):
        ds = _tree_dot(h_row, dirs[slot])
        acc = f32(acc + f32(weights[j][s] * ds))
    return f32(acc / PATHB_GUARD)


def _replay_case(case: dict) -> dict:
    """按 device/host 同口径复算：compose_step() 逐 unit，Step 7/8/9 用 binary32 循环。"""
    from cx_steer.scalar import compose_step

    f32 = np.float32
    tokens = int(case["tokens"])
    streams = int(case["n_streams"])
    hidden = int(case["hidden"])
    n_units = int(case["n_units"])
    path = case["path"]
    assert path in ("A", "B"), f"未知 path: {path}"
    tau = _f32_from_bits(case["tau"])
    eps = _f32_from_bits(case["epsilon"])
    units = case["units"]
    dirs = [[_f32_from_bits(v) for v in row] for row in case["dir_table"]]
    axis = [_f32_from_bits(v) for v in case["assistant_axis"]]
    omega = [_f32_from_bits(v) for v in case["omega_layer"]]
    p_dev = [[_f32_from_bits(v) for v in row] for row in case["p_dev"]] if path == "A" else None
    p_golden = [[_f32_from_bits(v) for v in row] for row in case["p_pathb"]] if path == "B" else None
    r = [[[_f32_from_bits(v) for v in row] for row in tok] for tok in case["r_in"]]
    weights = [[_f32_from_bits(w) for w in u["write_weight"]] for u in units]

    audit = []
    p_out: list[list[np.float32]] = []
    p_tgt_out: list[list[np.float32]] = []
    dp_out: list[list[np.float32]] = []
    s_out: list[np.float32] = []
    lam_out: list[np.float32] = []
    delta_out: list[np.float32] = []

    for t in range(tokens):
        if path == "B":
            p_row = [_pathb_projection(r[t], dirs, weights, units, j) for j in range(n_units)]
            for j in range(n_units):
                assert _bits_of(p_row[j]) == _bits_of(p_golden[t][j]), (
                    f"case={case['name']} token={t} unit={j} p_pathb python={_bits_of(p_row[j]):#010x} "
                    f"golden={_bits_of(p_golden[t][j]):#010x}（归约树复刻错位）"
                )
        else:
            p_row = p_dev[t]

        dp: list[np.float32] = []
        row_audit = []
        row_p: list[np.float32] = []
        row_tgt: list[np.float32] = []
        for j in range(n_units):
            u = units[j]
            res = compose_step(
                float(p_row[j]),
                float(_f32_from_bits(u["p_bar"])),
                float(_f32_from_bits(u["inv_sigma"])),
                float(_f32_from_bits(u["alpha_abs"])),
                float(_f32_from_bits(u["g"])),
                float(_f32_from_bits(u["clamp_lo"])),
                float(_f32_from_bits(u["clamp_hi"])),
            )
            dp.append(f32(res.dp_eff))
            row_p.append(f32(p_row[j]))
            row_tgt.append(f32(res.p_tgt))
            row_audit.append((res.p_pre, bool(res.hit_lo), bool(res.hit_hi)))
        audit.append(row_audit)
        p_out.append(row_p)
        p_tgt_out.append(row_tgt)
        dp_out.append(dp)

        def dh(s: int, d: int) -> np.float32:
            acc = f32(0.0)
            for j in range(n_units):
                dpe = dp[j]
                if dpe == 0.0:
                    continue
                slot = int(units[j]["dir_slot"])
                acc = f32(acc + f32(f32(weights[j][s] * dpe) * dirs[slot][d]))
            return acc

        h2 = f32(0.0)
        pre2 = f32(0.0)
        for s in range(streams):
            for d in range(hidden):
                h = r[t][s][d]
                p = dh(s, d)
                h2 = f32(h2 + f32(h * h))
                pre2 = f32(pre2 + f32(p * p))
        norm_h = f32(np.sqrt(h2))
        norm_pre = f32(np.sqrt(pre2))
        s_scale = f32(1.0)
        if norm_pre > 0.0 and norm_h > 0.0:
            ratio = f32(f32(eps * norm_h) / norm_pre)
            s_scale = ratio if ratio < 1.0 else f32(1.0)

        xa = f32(0.0)
        for s in range(streams):
            for d in range(hidden):
                xa = f32(xa + f32(f32(s_scale * dh(s, d)) * axis[d]))
        q = f32(xa - tau)
        delta = q if q > 0.0 else f32(0.0)

        y2 = f32(0.0)
        for s in range(streams):
            w_s = omega[s]
            for d in range(hidden):
                y = f32(f32(s_scale * dh(s, d)) - f32(f32(delta * w_s) * axis[d]))
                y2 = f32(y2 + f32(y * y))
        norm_y = f32(np.sqrt(y2))
        lam = f32(1.0)
        if norm_y > 0.0 and norm_h > 0.0:
            ratio = f32(f32(eps * norm_h) / norm_y)
            lam = ratio if ratio < 1.0 else f32(1.0)

        for s in range(streams):
            w_s = omega[s]
            for d in range(hidden):
                y = f32(f32(s_scale * dh(s, d)) - f32(f32(delta * w_s) * axis[d]))
                r[t][s][d] = f32(r[t][s][d] + f32(lam * y))

        s_out.append(s_scale)
        lam_out.append(lam)
        delta_out.append(delta)

    return {
        "r_out": r,
        "audit": audit,
        "p": p_out,
        "p_tgt": p_tgt_out,
        "dp_eff": dp_out,
        "s": s_out,
        "lambda": lam_out,
        "delta": delta_out,
    }


def test_golden_matches_python_mirror(binaries: dict[str, Path]):
    if _gpu_unavailable_reason() is not None:
        pytest.skip("GPU 不可用：golden 由 GPU 单测生成，无法在此环境复算")
    if not GOLDEN_JSON.is_file():
        pytest.skip("tests/fixtures/steer_apply_golden.json 未生成")

    data = json.loads(GOLDEN_JSON.read_text(encoding="utf-8"))
    cases = data["cases"]
    assert data["n_cases"] == len(cases) >= 6
    assert data["tolerance"]["audit_p_pre_and_hits"] == "bits_equal"
    assert data["tolerance"]["r_out_s_lambda_delta"] == "abs 1e-5"
    assert "paths" in data and "B" in data["paths"], "golden 必须说明路径 A / B 的差别"
    assert sorted({c["n_streams"] for c in cases}) == [1, 4], "golden 必须覆盖 n_streams ∈ {1,4}"
    assert any(_f32_from_bits(c["tau"]) == 0.0 for c in cases), "golden 必须覆盖 τ=0"
    assert any(_f32_from_bits(c["tau"]) > 0.0 for c in cases), "golden 必须覆盖 τ>0"
    assert sorted({c["path"] for c in cases}) == ["A", "B"], "golden 必须同时覆盖路径 A 与路径 B"
    assert any(c["path"] == "B" and c["n_streams"] == 1 for c in cases), "路径 B 缺单流用例"
    assert any(c["path"] == "B" and c["n_streams"] == 4 for c in cases), "路径 B 缺四流用例"
    for case in cases:
        if case["path"] == "B":
            assert "p_pathb" in case and "p_dev" not in case, "路径 B 必须用 p_pathb（kernel 内现算），不导出 p_dev"
        else:
            assert "p_dev" in case, "路径 A 必须导出 p_dev"

    for case in cases:
        out = _replay_case(case)

        # 审计槽：逐 bit 相等（compose_step 是位级镜像）
        for t, expected_row in enumerate(case["audit"]):
            for j, expected in enumerate(expected_row):
                p_pre, hit_lo, hit_hi = out["audit"][t][j]
                assert _bits_of(p_pre) == int(expected["p_pre_bits"], 16), (
                    f"case={case['name']} token={t} unit={j} p_pre python={_bits_of(p_pre):#010x} "
                    f"golden={int(expected['p_pre_bits'], 16):#010x}"
                )
                assert int(hit_lo) == int(expected["hit_lo"]), f"case={case['name']} token={t} unit={j} hit_lo"
                assert int(hit_hi) == int(expected["hit_hi"]), f"case={case['name']} token={t} unit={j} hit_hi"

        if case["path"] == "B":
            # 路径 B 的输入投影 p 是现算的：把 compose_step 的四个输出逐 unit 复核一遍（p_pre 已与 device 对 bits，
            # 这里再校验 p_tgt / dp_eff / hit_* 的契约恒等式，用独立实现的 clamp_step 而不是 compose_step 自身）。
            from cx_steer.scalar import clamp_step

            for t in range(len(out["audit"])):
                for j in range(int(case["n_units"])):
                    u = case["units"][j]
                    p_bar = _f32_from_bits(u["p_bar"])
                    p_pre = np.float32(out["audit"][t][j][0])
                    p_tgt, hit_lo, hit_hi = clamp_step(float(p_pre), float(_f32_from_bits(u["clamp_lo"])),
                                                       float(_f32_from_bits(u["clamp_hi"])))
                    assert _bits_of(p_tgt) == _bits_of(out["p_tgt"][t][j]), (
                        f"case={case['name']} token={t} unit={j} p_tgt python={_bits_of(out['p_tgt'][t][j]):#010x} "
                        f"clamp_step={_bits_of(p_tgt):#010x}"
                    )
                    assert _bits_of(np.float32(p_tgt - p_bar)) == _bits_of(out["dp_eff"][t][j]), (
                        f"case={case['name']} token={t} unit={j} dp_eff 必须等于 p_tgt − p_bar"
                    )
                    assert bool(hit_lo) == out["audit"][t][j][1] and bool(hit_hi) == out["audit"][t][j][2], (
                        f"case={case['name']} token={t} unit={j} hit_* 与 clamp_step 不一致"
                    )

        # ΔH / s / λ：abs ≤ 1e-5
        worst = 0.0
        for t, tok in enumerate(case["r_out"]):
            for s, row in enumerate(tok):
                for d, golden in enumerate(row):
                    expected = _f32_from_bits(golden)
                    got = out["r_out"][t][s][d]
                    diff = abs(float(got) - float(expected))
                    worst = max(worst, diff)
                    assert diff <= TOL, (
                        f"case={case['name']} r_out token={t} stream={s} dim={d} python={got} golden={expected}"
                    )
        for t, golden in enumerate(case["s"]):
            assert abs(float(out["s"][t]) - float(_f32_from_bits(golden))) <= TOL, f"case={case['name']} s token={t}"
        for t, golden in enumerate(case["lambda"]):
            assert abs(float(out["lambda"][t]) - float(_f32_from_bits(golden))) <= TOL, (
                f"case={case['name']} lambda token={t}"
            )
        for t, golden in enumerate(case["delta"]):
            assert abs(float(out["delta"][t]) - float(_f32_from_bits(golden))) <= TOL, (
                f"case={case['name']} delta token={t} python={out['delta'][t]} golden={_f32_from_bits(golden)}"
            )
        assert out["s"][0] > 0.0 and out["lambda"][0] > 0.0
        assert worst <= TOL
