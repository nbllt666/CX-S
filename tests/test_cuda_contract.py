"""CUDA / C++ 侧交付契约测试（Task 7 / SubTask 7.5）。

分两段：

1. **静态检查**（任何环境都跑，不依赖 GPU）：单一 header 的 `clamp_step()` / `compose_step()`、
   无 host/device 浮点分叉、无 libm / fmin·fmax / fma 收缩、kernel 的 `atomicMin` /
   `atomicAdd` / `__float_as_uint` / 8B 审计槽 / `compose_step()` 调用点、构建脚本的显式
   浮点选项与 fast-math 禁令、类型 header 的 `MAX_STREAMS` 模板化与 POD 断言。
2. **动态检查**（需 WSL + nvcc，缺少时 skip 并给出原因）：真编译 `tools/build_cuda.ps1`，
   跑 `build/cuda/steer_scalar_cuda_test` 断言 `SCALAR_PARITY_PASS`，再用
   `cx_steer.scalar.compose_step` 复算 `tests/fixtures/scalar_golden.json`（跨语言位级镜像）。

说明：禁令类检查一律在**去掉注释后的源码正文**上做 —— 头文件/脚本需要用注释记录
「禁止 fmin/fmax、禁止 --use_fast_math」这类约束，注释里出现被禁 token 不算违规，
实际代码里出现才是违规。
"""

from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TYPES_HPP = ROOT / "include" / "cx_steer" / "steer_types.hpp"
SCALAR_HPP = ROOT / "include" / "cx_steer" / "scalar_step.hpp"
APPLY_CU = ROOT / "cuda" / "steer_apply.cu"
SCALAR_TEST_CU = ROOT / "cuda" / "steer_scalar_cuda_test.cu"
BUILD_PS1 = ROOT / "tools" / "build_cuda.ps1"
GOLDEN_JSON = ROOT / "tests" / "fixtures" / "scalar_golden.json"
HARNESS_REL = "build/cuda/steer_scalar_cuda_test"

WSL_DISTRO = "Ubuntu-24.04"
WSL_NVCC = "/usr/local/cuda/bin/nvcc"
MIN_CASES = 24


# ---------------------------------------------------------------------------
# 源码/文本工具
# ---------------------------------------------------------------------------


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
    """/mnt/<drive>/<rest>（c:\\CX-S → /mnt/c/CX-S）。"""
    full = str(path.resolve())
    return f"/mnt/{full[0].lower()}{full[2:].replace(chr(92), '/')}"


def _decode(raw: bytes) -> str:
    """wsl.exe 自身消息是 UTF-16LE，被代理的程序输出是原始字节；两种都解。"""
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


# ---------------------------------------------------------------------------
# 静态检查 1：scalar_step.hpp 是单一真相源
# ---------------------------------------------------------------------------


def test_scalar_header_is_single_source_of_truth():
    src = _read(SCALAR_HPP)
    code = _strip_cpp_comments(src)

    # 两个函数都在（3 参 / 7 参语义由签名承载）
    assert re.search(r"void\s+clamp_step\s*\(", code), "未定义 clamp_step()"
    assert re.search(r"void\s+compose_step\s*\(", code), "未定义 compose_step()"
    assert re.search(r"void\s+clamp_step\s*\([^)]*float\s*\*\s*p_tgt[^)]*bool\s*\*\s*hit_lo", code, re.S)
    assert re.search(r"void\s+compose_step\s*\([^)]*float\s*\*\s*p_pre[^)]*float\s*\*\s*p_tgt", code, re.S)

    # host + device 同源（单一 header，两路编译产物）
    assert "__host__" in code and "__device__" in code
    assert "#if !defined(__CUDACC__)" in code, "host-only 编译的修饰符空宏回退缺失"

    # 无 host/device 浮点分叉：任何预处理指令都不得以 __CUDA_ARCH__ 为条件
    assert not re.search(r"#\s*(?:if|ifdef|ifndef|elif)\b[^\n]*__CUDA_ARCH__", code)

    # clamp 纯 IEEE 比较：禁 libm / fmin·fmax / fma 收缩
    for pattern in (
        r"\bfminf\b",
        r"\bfmaxf\b",
        r"\bstd::fmin\b",
        r"\bstd::fmax\b",
        r"\bstd::min\b",
        r"\bstd::max\b",
        r"__fmin",
        r"__fmax",
        r"\bfmaf\b",
        r"\bfma\s*\(",
    ):
        assert not re.search(pattern, code), f"scalar_step.hpp 出现被禁写法: {pattern}"

    # 独立除法 3/inv_sigma（Step 4）而不是乘 0.3333 / 倒数近似
    assert "3.0f / inv_sigma" in code, "Step 4 的 3.0f/inv_sigma 独立除法缺失"


# ---------------------------------------------------------------------------
# 静态检查 2：steer_apply.cu 的 Step 1–9 契约
# ---------------------------------------------------------------------------


def test_apply_kernel_contract():
    code = _strip_cpp_comments(_read(APPLY_CU))

    # Step 8 归约：1 必做 atomicMin（位序）+ 条件 atomicAdd
    assert "atomicMin(" in code, "缺失 Step 8 的 atomicMin"
    assert "__float_as_uint(" in code, "atomicMin 必须走 __float_as_uint 位序"
    assert "atomicAdd(" in code, "缺失 Step 8 的条件 atomicAdd"

    # Step 6 审计槽 8B（每 token 每 unit 一槽）
    assert "AuditSlot" in code
    assert re.search(r"static_assert\s*\(\s*sizeof\s*\(\s*AuditSlot\s*\)\s*==\s*8", code), (
        "AuditSlot 的 8B static_assert 缺失"
    )
    assert re.search(r"struct\s+AuditSlot\s*\{[^}]*float\s+p_pre;[^}]*unsigned\s+char\s+hit_lo;"
                     r"[^}]*unsigned\s+char\s+hit_hi;", code, re.S)

    # Step 5/6：逐 unit 调 compose_step()（kernel 侧唯一落点）
    assert "compose_step(" in code, "kernel 未调用 compose_step()（A19 ② 空判）"
    assert "clamp_step(" in code, "Step 4 输入安全边界应复用 clamp_step()"

    # 无内联钳位/合成分叉公式（只允许经 clamp_step / compose_step）
    assert not re.search(r"(?<![A-Za-z0-9_])clamp\s*\(", code), "出现内联 clamp() 分叉公式"
    assert not re.search(r"\bg\s*-\s*1\.0f", code), "出现内联 (g−1) 阻尼项"
    assert not re.search(r"\balpha_abs\s*\+", code), "出现内联 Δp 合成式"

    # 堆叠口径：ΔH_pre 是 [S][D]，逐流累加而非先对 s 求和
    assert "s_pre" in code
    assert "write_weight[" in code, "Step 7 必须逐流取 write_weight[s]"


# ---------------------------------------------------------------------------
# 静态检查 3：构建脚本的显式浮点选项 + fast-math 禁令
# ---------------------------------------------------------------------------


def test_build_script_forbids_fast_math():
    raw = _read(BUILD_PS1)
    code = _strip_ps_comments(raw)

    assert WSL_NVCC in code, "必须显式写死 /usr/local/cuda/bin/nvcc"
    for flag in ("-fmad=false", "-prec-div=true", "-prec-sqrt=true", "-ftz=false", "-lineinfo"):
        assert flag in code, f"编译命令缺少 {flag}"

    # 实际编译命令不得出现 fast-math（fast-math 假设无 INF/NaN，破坏单侧钳位语义）
    assert "--use_fast_math" not in code, "编译命令出现 --use_fast_math"
    assert "-ffast-math" not in code, "编译命令出现 -ffast-math"

    # 但注释必须记录这条禁令（口径自证）
    assert "--use_fast_math" in raw
    assert "-ffast-math" in raw

    # 可重复执行 + 架构回退
    assert re.search(r"\[switch\]\s*\$Clean", code), "缺少 -Clean 开关"
    assert re.search(r"-arch=\$Arch", code), "编译命令缺少 -arch"
    assert re.search(r'\$Arch\s*=\s*"native"', code), "默认架构应为 native"
    assert "sm_75" in code, "缺少 -arch=sm_75 回退"


# ---------------------------------------------------------------------------
# 静态检查 4：类型 header 模板化 / POD
# ---------------------------------------------------------------------------


def test_types_header_is_stream_count_templated():
    src = _read(TYPES_HPP)
    code = _strip_cpp_comments(src)

    assert re.search(r"template\s*<\s*int\s+MAX_STREAMS\s*>", code), "MAX_STREAMS 模板参数缺失"
    assert re.search(r"struct\s+(?:alignas\s*\([^)]*\)\s+)?InjectUnitPOD\s*\{", code)
    assert re.search(r"float\s+write_weight\s*\[\s*MAX_STREAMS\s*\]", code), (
        "write_weight 必须按 MAX_STREAMS 参数化（禁止写死流数）"
    )
    assert re.search(r"static_assert\s*\(\s*std::is_trivially_copyable_v", code), (
        "InjectUnitPOD 的 trivially copyable 断言缺失"
    )
    assert re.search(r"static_assert\s*\(\s*sizeof\s*\([^)]*\)\s*%\s*8\s*==\s*0", code), (
        "sizeof % 8 == 0 断言缺失"
    )
    assert "SteeringSpecView" in code

    # 不引入 std::optional / 虚函数 / 字符串
    assert "std::optional" not in code
    assert "virtual" not in code
    assert "std::string" not in code

    # 旧模型常数禁止硬编码（spec D1/D2）：hidden 维不得写死
    for legacy in ("2560", "2048"):
        assert legacy not in code, f"steer_types.hpp 出现旧模型常数 {legacy}"


def test_scalar_test_harness_has_frozen_case_table():
    code = _strip_cpp_comments(_read(SCALAR_TEST_CU))
    assert "SCALAR_PARITY_PASS" in code
    assert "SCALAR_PARITY_FAIL" in code
    assert "scalar_golden.json" in code
    assert re.search(r"static_assert|const ScalarCase kCases\[\]", code)
    # 确定性：样本表是硬编码常量表，不得出现随机源
    assert "rand" not in code
    # host 与 device 都跑同一份 compose_step
    assert "__global__ void scalar_case_kernel" in code
    assert "cx_steer::compose_step(" in code
    assert "memcmp" in code


# ---------------------------------------------------------------------------
# 动态检查：WSL + nvcc 真编译真运行
# ---------------------------------------------------------------------------


def _cuda_unavailable_reason() -> str | None:
    wsl = shutil.which("wsl.exe") or (
        r"C:\Windows\System32\wsl.exe"
        if Path(r"C:\Windows\System32\wsl.exe").exists()
        else None
    )
    if wsl is None:
        return "未找到 wsl.exe"
    try:
        probe = _run_wsl(f"test -x {WSL_NVCC} && echo NVCC_OK", timeout=180)
    except subprocess.TimeoutExpired:
        return f"WSL({WSL_DISTRO}) 探测超时"
    if probe.returncode != 0 or "NVCC_OK" not in probe.stdout:
        return f"WSL({WSL_DISTRO}) 内 {WSL_NVCC} 不可用：{probe.stderr.strip()[:200]}"
    try:
        gpu = _run_wsl("nvidia-smi -L", timeout=180)
    except subprocess.TimeoutExpired:
        return "nvidia-smi 探测超时"
    if gpu.returncode != 0:
        return f"WSL 内 GPU 不可见（nvidia-smi 失败）：{gpu.stderr.strip()[:200]}"
    return None


@pytest.fixture(scope="session")
def cuda_env() -> str:
    reason = _cuda_unavailable_reason()
    if reason is not None:
        pytest.skip(f"WSL CUDA 不可用: {reason}")
    return WSL_DISTRO


@pytest.fixture(scope="session")
def harness_output(cuda_env: str) -> str:
    """调 tools/build_cuda.ps1 真编译（-Clean，验证可重复执行），再跑 harness。"""
    pwsh = shutil.which("pwsh") or shutil.which("powershell")
    if pwsh is None:
        pytest.skip("未找到 pwsh / powershell，无法驱动 tools/build_cuda.ps1")

    build = subprocess.run(
        [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(BUILD_PS1), "-Clean"],
        cwd=str(ROOT),
        capture_output=True,
        timeout=1800,
    )
    out = _clean(_decode(build.stdout))
    err = _clean(_decode(build.stderr))
    assert build.returncode == 0, (
        f"tools/build_cuda.ps1 失败（exit={build.returncode}）\n--- STDOUT ---\n{out}\n"
        f"--- STDERR ---\n{err}"
    )
    assert (ROOT / HARNESS_REL).is_file(), f"未生成 {HARNESS_REL}\n{out}"

    run = _run_wsl(f"cd {_wsl_path(ROOT)} && ./{HARNESS_REL}", timeout=900)
    assert run.returncode == 0, (
        f"harness 退出码 {run.returncode}\n--- STDOUT ---\n{run.stdout}\n"
        f"--- STDERR ---\n{run.stderr}"
    )
    return run.stdout


def test_host_device_scalar_parity(harness_output: str):
    assert "SCALAR_PARITY_FAIL" not in harness_output, harness_output
    assert "SCALAR_PARITY_PASS" in harness_output, f"缺失通过标记：\n{harness_output}"
    match = re.search(r"SCALAR_PARITY_PASS\s+n=(\d+)", harness_output)
    assert match is not None
    assert int(match.group(1)) >= MIN_CASES, f"冻结样本数 {match.group(1)} < {MIN_CASES}"


def test_golden_matches_python_mirror(harness_output: str):
    if not GOLDEN_JSON.is_file():
        pytest.skip("tests/fixtures/scalar_golden.json 未生成")

    from cx_steer.scalar import compose_step

    data = json.loads(GOLDEN_JSON.read_text(encoding="utf-8"))
    cases = data["cases"]
    assert len(cases) >= MIN_CASES
    assert data["n_cases"] == len(cases)

    for case in cases:
        args = {name: _bits_to_f32(bits) for name, bits in case["inputs"].items()}
        result = compose_step(**args)
        for name, value in (
            ("p_pre", result.p_pre),
            ("p_tgt", result.p_tgt),
            ("dp_eff", result.dp_eff),
        ):
            expected = int(case[f"{name}_bits"], 16)
            assert _f32_bits(value) == expected, (
                f"case={case['case']} field={name} python={_f32_bits(value):#010x} "
                f"golden={expected:#010x} tag={case['tag']}"
            )
        assert int(result.hit_lo) == int(case["hit_lo"]), f"case={case['case']} hit_lo 不一致"
        assert int(result.hit_hi) == int(case["hit_hi"]), f"case={case['case']} hit_hi 不一致"


def _bits_to_f32(bits: str) -> float:
    return struct.unpack("<f", struct.pack("<I", int(bits, 16)))[0]


def _f32_bits(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", float(value)))[0]
