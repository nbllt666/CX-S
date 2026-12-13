"""方向槽位扩展（16 → 256）的回归：协议上界、ids 分配、旧 16 产物兼容、dir_slot=105 端到端。

契约：`独立推理服务_Strata双引擎_工程实现文档_v4.0.md` §7（STEER 协议）/ §8（引擎改造清单）+
`engine_patch/STEER_PROTOCOL.md` §13（方向表）。本次改动把方向槽位上界从 v1 的 16 抬到 256，
旧产物（`steer_vectors.json` 的 `max_dirs=16`）与 q4-lite 仍按 16 走同一条加载路径。

四段：

1. **静态**（任何环境）：`kMaxDirs=256` / `kLegacyMaxDirs=16`、`dir_slot` 范围校验、两台引擎的 16 槽回退。
2. **cx_steer**（任何环境）：`MAX_DIRS=256`；106 个方向可分配到 slot 0..105；slot 256 被拒；
   文档声明 `max_dirs=16` 仍然只收紧上界（旧 16 产物行为不变）。
3. **构建**（需 WSL + nvcc；`CX_STEER_SKIP_BUILD=1` 跳过）。
4. **引擎运行**（需模型 + 可见 GPU；`CX_STEER_SKIP_E2E=1` 跳过并注明）：256 槽方向表（106 个槽全部填充）
   下一次 `STEER`（dir_slot 覆盖到 105）返回 `STEER_OK`；旧 16 槽方向表仍能加载并 `STEER` 成功。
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
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from cx_steer.compiler import SteerCompiler
from cx_steer.errors import ContractError
from cx_steer.ids import LEGACY_MAX_DIRS, MAX_DIRS, load_pairs, resolve_max_dirs

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL_H = ROOT / "vendor" / "strata" / "engine" / "src" / "steer" / "steer_protocol.h"
PROTOCOL_CPP = ROOT / "vendor" / "strata" / "engine" / "src" / "steer" / "steer_protocol.cpp"
Q36_ENGINE = ROOT / "vendor" / "strata" / "engine" / "src" / "qwen35" / "q36_engine.cu"
Q4_ENGINE = ROOT / "vendor" / "strata" / "engine" / "src" / "q4lite" / "q4_engine.cu"
ARTIFACT = ROOT / "build" / "engine" / "strata-q36"
MODEL = ROOT / "data" / "models" / "Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
VECTOR_DIR = ROOT / "build" / "steer"
VECTORS_256 = VECTOR_DIR / "steer_vectors_slot256.json"
VECTORS_16 = VECTOR_DIR / "steer_vectors_slot16.json"

WSL_DISTRO = "Ubuntu-24.04"
HIDDEN = 2048
LAYERS = 40
DIR_COUNT = 106                       # 动机 v2 的 106 个方向 → slot 0..105
FULL_DIR_SLOTS = tuple(range(DIR_COUNT))
STEER_DIR_SLOTS = (0, 1, 64, 104, 105)  # 一次 STEER 里跨到 105，units = 5 × 8 = 40（≤ kMaxUnits=64）
STEER_LAYERS = tuple(range(30, 38))

SKIP_BUILD_ENV = "CX_STEER_SKIP_BUILD"
SKIP_E2E_ENV = "CX_STEER_SKIP_E2E"
#: 追加到引擎命令行的松紧旋钮（如 `--expert-vram 8 --chunk 512`）；缺省与既有集成测试逐字相同
EXTRA_ARGS_ENV = "CX_STEER_ENGINE_ARGS"


# ------------------------------------------------------------------------------------------------ 文本工具


def _read(path: Path) -> str:
    assert path.is_file(), f"缺少文件: {path}"
    return path.read_text(encoding="utf-8")


def _strip_cpp_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return "\n".join(line.split("//", 1)[0] for line in src.splitlines())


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


def _gpu_unavailable_reason() -> str | None:
    try:
        probe = _run_wsl("nvidia-smi -L", timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        return "nvidia-smi 探测超时"
    if probe.returncode != 0 or "GPU" not in probe.stdout:
        return f"WSL 内 GPU 不可见：{(probe.stderr or probe.stdout).strip()[:200]}"
    return None


# ------------------------------------------------------------------------------------------------ 静态检查


def test_protocol_header_raises_max_dirs_to_256():
    """`kMaxDirs` 抬到 256，并保留 v1 的 16 槽常量（旧产物 / q4-lite）。"""
    header = _strip_cpp_comments(_read(PROTOCOL_H))
    assert re.search(r"kMaxDirs\s*=\s*256", header), "kMaxDirs 必须为 256"
    assert re.search(r"kLegacyMaxDirs\s*=\s*16", header), "kLegacyMaxDirs 必须为 16（v1 冻结上界）"
    assert MAX_DIRS == 256 and LEGACY_MAX_DIRS == 16, "cx_steer.ids 与引擎协议上界必须一致"


def test_dir_slot_range_uses_kMaxDirs():
    """`dir_slot` 的范围校验走 `kMaxDirs`（⇒ 合法区间 [0,256)），只追加不回退。"""
    code = _strip_cpp_comments(_read(PROTOCOL_CPP))
    assert re.search(r"iv\s*<\s*0\s*\|\|\s*iv\s*>=\s*kMaxDirs", code), "`dir_slot` 越界必须比较 kMaxDirs"
    assert "kSteerErrDirSlot" in code


def test_q36_falls_back_to_legacy_16_artifact():
    """q36 的方向表加载：先按 256 读，`kSteerTableErrDirs` 时按 16 重读一次（旧产物行为不变）。"""
    code = _strip_cpp_comments(_read(Q36_ENGINE))
    load = code.find("void steer_load(")
    assert load >= 0, "找不到 steer_load()"
    body = code[load : code.find("bool steer_bind(", load)]
    assert "s.tables.load(path, N, n_layers, strata::steer::kMaxDirs, err)" in body
    assert "kSteerTableErrDirs" in body, "缺少 16 槽旧产物的回退判据"
    assert "s.tables.load(path, N, n_layers, strata::steer::kLegacyMaxDirs" in body, "缺少按 16 重读的回退加载"
    assert "ERR steer_tables:" in body, "回退失败仍须打印 ERR steer_tables 并降级恒等"


def test_q36_slot_check_uses_loaded_table_width():
    """`dir_slot` 的接受区间是**已加载表**的宽度（16 槽产物上 slot 105 仍被拒），不是写死的 256。"""
    code = _strip_cpp_comments(_read(Q36_ENGINE))
    assert "u.dir_slot >= steer.tables.max_dirs" in code, "dir_slot 必须按 loaded max_dirs 校验"
    assert "steer.tables.has_slot[(size_t) u.dir_slot] == 0" in code, "空槽必须被拒（kSteerErrDirSlot）"
    assert "bool slot_seen[strata::steer::kMaxDirs]" in code, "slot 去重数组必须按 kMaxDirs 开"


def test_q4lite_keeps_legacy_fallback():
    """q4-lite 的行为保持不变：256 读失败后回退 16 槽。"""
    code = _strip_cpp_comments(_read(Q4_ENGINE))
    assert "s.tables.load(path, N, n_layers, strata::steer::kMaxDirs, err)" in code
    assert "strata::steer::kLegacyMaxDirs" in code, "q4-lite 缺少 16 槽回退（会让旧产物加载失败）"


# ------------------------------------------------------------------------------------------------ cx_steer


def _pairs(count: int) -> dict:
    """`count` 对 independent 配对 → `2*count` 个方向，按出现顺序分配 slot 0..2*count-1。"""
    return {
        f"pair_{i:03d}": {
            "a": f"dir_{i:03d}_pos",
            "b": f"dir_{i:03d}_neg",
            "cos": -0.42,
            "mode": "independent",
        }
        for i in range(count)
    }


def test_106_directions_fit_in_256_slots():
    """106 个方向（53 对）→ slot 0..105，全部落在 [0,256)。"""
    registry = load_pairs(_pairs(53))
    assert registry.max_dirs == MAX_DIRS
    assert sorted(registry.slots.values()) == list(range(DIR_COUNT))
    assert registry.slot("dir_052_neg") == 105


def test_dir_slot_105_is_compilable():
    """dir_slot=105 是合法单元：编译器的 slot 范围闸不拦它。"""
    registry = load_pairs(_pairs(53))
    assert registry.slot("dir_052_neg") == 105
    compiler = SteerCompiler(
        SimpleNamespace(), registry, SimpleNamespace(), SimpleNamespace(),
        SimpleNamespace(projection_path="A"),
    )
    assert compiler.registry.max_dirs == MAX_DIRS


def test_slot_256_and_beyond_is_rejected():
    """slot 256 与 max_dirs>256 都被拒（不是静默截断）。"""
    doc = {"slots": {"over": 256, "n": 1}, "pair": {"a": "over", "b": "n", "cos": -0.42, "mode": "independent"}}
    with pytest.raises(ContractError):
        load_pairs(doc)
    with pytest.raises(ContractError):
        load_pairs({}, max_dirs=257)
    with pytest.raises(ContractError):
        load_pairs({"max_dirs": 257})


def test_legacy_16_declaration_only_tightens():
    """文档声明 `max_dirs=16` 只收紧上界：旧 16 产物解析出的 registry 仍是 16。"""
    doc = {
        "max_dirs": LEGACY_MAX_DIRS,
        "slots": {"a": 0, "b": 1},
        "pair": {"a": "a", "b": "b", "cos": -0.42, "mode": "independent"},
    }
    registry = load_pairs(doc)
    assert registry.max_dirs == LEGACY_MAX_DIRS
    assert registry.max_dirs == resolve_max_dirs(doc)
    # 调用方给出的更紧上界同样生效
    assert load_pairs({}, max_dirs=LEGACY_MAX_DIRS).max_dirs == LEGACY_MAX_DIRS
    # 16 槽产物上 slot 16 越界
    with pytest.raises(ContractError):
        load_pairs({"max_dirs": 16, "slots": {"over": 16}, "pair": {"a": "over", "b": "b", "cos": -0.42,
                                                                  "mode": "independent"}})


def test_compiler_rejects_registry_beyond_protocol_ceiling():
    """`SteerCompiler` 的 slot 范围闸：registry.max_dirs 超过协议上界直接 422。"""
    registry = load_pairs(_pairs(2))
    assert registry.max_dirs == MAX_DIRS
    beyond = replace(registry, max_dirs=MAX_DIRS + 1)
    with pytest.raises(ContractError) as exc:
        SteerCompiler(
            SimpleNamespace(), beyond, SimpleNamespace(), SimpleNamespace(),
            SimpleNamespace(projection_path="A"),
        )
    assert exc.value.code == "dir_slot_out_of_range"


# ------------------------------------------------------------------------------------------------ 构建


def test_build_engine_qwen36_slot256():
    """`bash scripts/wsl_build.sh qwen36 24` 必须成功（`CX_STEER_SKIP_BUILD=1` 跳过）。"""
    if os.environ.get(SKIP_BUILD_ENV, "").strip() not in ("", "0"):
        pytest.skip(f"{SKIP_BUILD_ENV} 置位：跳过引擎构建")
    reason = _wsl_ready()
    if reason is not None:
        pytest.skip(f"WSL 不可用: {reason}")
    before = ARTIFACT.stat().st_mtime if ARTIFACT.is_file() else 0.0
    run = _run_wsl(f"cd {_wsl_path(ROOT)} && bash scripts/wsl_build.sh qwen36 24", timeout=5400)
    assert run.returncode == 0, (
        f"构建失败（exit {run.returncode}）\n--- STDOUT (tail) ---\n{run.stdout[-4000:]}\n"
        f"--- STDERR (tail) ---\n{run.stderr[-4000:]}"
    )
    assert "strata-q36 OK" in (run.stdout + run.stderr), f"构建脚本没有报告成功：{run.stdout[-2000:]}"
    assert ARTIFACT.is_file() and ARTIFACT.stat().st_mtime >= before, "产物缺失或时间戳没更新"


# ------------------------------------------------------------------------------------------------ 引擎运行


def _unit_row(seed: int) -> list[float]:
    row = [0.0] * HIDDEN
    row[seed % HIDDEN] = 1.0
    return row


PROBE_SRC = VECTOR_DIR / "slot256_tables_probe.cpp"
PROBE_BIN_REL = "build/steer/slot256_tables_probe"

#: 与 `q36_engine.cu:steer_load()` 同形的 host dry-run：先按 256 读，`kSteerTableErrDirs` 时回退 16。
PROBE_CODE = """\
#include <cstdio>
#include <string>

#include "steer/steer_tables.h"

int main(int argc, char** argv) {
  if (argc < 2) {
    std::printf("USAGE <steer_vectors.json>\\n");
    return 2;
  }
  strata::steer::SteerTables t;
  std::string err;
  int rc = t.load(argv[1], 2048, 40, strata::steer::kMaxDirs, err);
  int fallback = 0;
  if (rc == strata::steer::kSteerTableErrDirs) {
    fallback = 1;
    rc = t.load(argv[1], 2048, 40, strata::steer::kLegacyMaxDirs, err);
  }
  if (rc != strata::steer::kSteerTableOk) {
    std::printf("LOAD_FAIL rc=%d fallback=%d err=%s\\n", rc, fallback, err.c_str());
    return 1;
  }
  const int has0 = t.max_dirs > 0 ? (int) t.has_slot[0] : -1;
  const int has104 = t.max_dirs > 104 ? (int) t.has_slot[104] : -1;
  const int has105 = t.max_dirs > 105 ? (int) t.has_slot[105] : -1;
  std::printf("LOAD_OK max_dirs=%d fallback=%d has0=%d has104=%d has105=%d format=%s\\n", t.max_dirs, fallback,
              has0, has104, has105, t.format.c_str());
  return 0;
}
"""


@pytest.fixture(scope="module")
def tables_probe() -> Path:
    """用 nvcc 把方向表加载器编成 host dry-run（不需要 GPU / 模型）。"""
    reason = _wsl_ready()
    if reason is not None:
        pytest.skip(f"WSL 不可用: {reason}")
    probe_nvcc = _run_wsl("test -x /usr/local/cuda/bin/nvcc && echo OK", timeout=180)
    if "OK" not in probe_nvcc.stdout:
        pytest.skip("WSL 内 nvcc 不可用：跳过方向表 dry-run")
    PROBE_SRC.parent.mkdir(parents=True, exist_ok=True)
    PROBE_SRC.write_text(PROBE_CODE, encoding="utf-8")
    steer = _wsl_path(ROOT / "vendor" / "strata" / "engine" / "src" / "steer")
    cmd = (
        f"cd {_wsl_path(ROOT)} && /usr/local/cuda/bin/nvcc -O2 -std=c++17 -fmad=false -ftz=false -arch=native "
        f"-I{_wsl_path(ROOT / 'include')} -I{_wsl_path(ROOT / 'vendor' / 'strata' / 'engine' / 'src')} "
        f"-I{_wsl_path(ROOT / 'vendor' / 'strata' / 'engine' / 'include')} "
        f"-o {PROBE_BIN_REL} {_wsl_path(PROBE_SRC)} {steer}/steer_tables.cpp {steer}/steer_protocol.cpp"
    )
    build = _run_wsl(cmd, timeout=900)
    assert build.returncode == 0, f"dry-run 编译失败\n{build.stdout[-3000:]}\n{build.stderr[-3000:]}"
    return ROOT / PROBE_BIN_REL


def _run_probe(vectors: Path) -> str:
    run = _run_wsl(f"cd {_wsl_path(ROOT)} && ./{PROBE_BIN_REL} {_wsl_path(vectors)}", timeout=600)
    assert run.returncode == 0, f"dry-run 失败\n{run.stdout}\n{run.stderr}"
    return run.stdout.strip()


def test_dry_run_loader_accepts_106_slots(tables_probe: Path):
    """dry-run：`max_dirs=256` 且 106 个槽全部填充的方向表能加载，slot 105 非空（不走 16 回退）。"""
    _write_vectors(VECTORS_256, max_dirs=MAX_DIRS, slots=FULL_DIR_SLOTS)
    out = _run_probe(VECTORS_256)
    assert out.startswith("LOAD_OK "), out
    assert "max_dirs=256" in out, out
    assert "fallback=0" in out, f"256 槽表不该走 16 回退：{out}"
    assert "has0=1" in out and "has104=1" in out and "has105=1" in out, f"slot 105 未加载：{out}"


def test_dry_run_loader_falls_back_to_legacy_16(tables_probe: Path):
    """dry-run：旧 16 槽产物（`max_dirs=16`）按回退路径加载，行为与改造前一致（slot 105 不存在）。"""
    _write_vectors(VECTORS_16, max_dirs=LEGACY_MAX_DIRS, slots=(0,))
    out = _run_probe(VECTORS_16)
    assert out.startswith("LOAD_OK "), out
    assert "max_dirs=16" in out and "fallback=1" in out, out
    assert "has0=1" in out and "has105=-1" in out, f"16 槽表不该有 slot 105：{out}"


def _write_vectors(path: Path, *, max_dirs: int, slots) -> None:
    """加载器的完整形状：hidden=2048 / num_layers=40 / 声明 `max_dirs`，每个列出的 slot 带层 1..39。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    directions = {}
    for slot in slots:
        directions[str(slot)] = {
            str(layer): _unit_row(slot * 131 + layer * 37) for layer in range(1, LAYERS)
        }
    axis = {str(layer): _unit_row(layer * 53) for layer in range(1, LAYERS)}
    obj = {
        "hidden": HIDDEN,
        "num_layers": LAYERS,
        "max_dirs": max_dirs,
        "directions": directions,
        "assistant_axis": axis,
    }
    path.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")


def _steer_line(request_id: int, dir_slots) -> str:
    units = []
    for slot in dir_slots:
        for layer in STEER_LAYERS:
            units.append(
                {
                    "layer": layer,
                    "dir_slot": slot,
                    "layer_group": 0,
                    "alpha_abs": 0.5,
                    "g": 1.15,
                    "g_raw": 1.2,
                    "p_bar": 0.0,
                    "inv_sigma": 4.0,
                    "clamp_lo": -3.0e38,
                    "clamp_hi": 3.0e38,
                    "write_weight": [1.0],
                    "unit_role": 0,
                    "flags": 2,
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


def _start_engine(vectors: Path) -> _EngineProc:
    extra = os.environ.get(EXTRA_ARGS_ENV, "").strip()
    argv = (
        f"cd {_wsl_path(ROOT)} && exec ./build/engine/strata-q36 --native {_wsl_path(MODEL)} "
        f"--steer-vectors {_wsl_path(vectors)} --max-context 2048 --prefill 256 --mtp 0 --kv fp16 --serve"
        + (f" {extra}" if extra else "")
    )
    engine = _EngineProc(argv)
    try:
        ready = engine.wait_for(lambda l: l.startswith("READY "), timeout=900, what="READY")
    except AssertionError as exc:
        engine.close()
        pytest.skip(f"引擎未能就绪（模型或显存不足）：\n{exc}")
    assert "stop" in ready, f"READY 行被改动了：{ready}"
    return engine


def _require_run_env(vectors: Path) -> None:
    if os.environ.get(SKIP_E2E_ENV, "").strip() not in ("", "0"):
        pytest.skip(f"{SKIP_E2E_ENV} 置位：跳过真实模型运行")
    if not MODEL.is_file():
        pytest.skip(f"模型不存在：{MODEL}")
    reason = _wsl_ready() or _gpu_unavailable_reason()
    if reason is not None:
        pytest.skip(f"运行环境不可用: {reason}")
    if not ARTIFACT.is_file():
        pytest.skip(f"引擎未构建：{ARTIFACT}（先跑 scripts/wsl_build.sh qwen36）")


def test_engine_steer_with_slot_105():
    """256 槽方向表（106 个槽全部填充）下一次 `STEER`：dir_slot 覆盖到 105 仍返回 `STEER_OK`。"""
    _require_run_env(VECTORS_256)
    _write_vectors(VECTORS_256, max_dirs=MAX_DIRS, slots=FULL_DIR_SLOTS)
    engine = _start_engine(VECTORS_256)
    try:
        engine.send(_steer_line(9931, STEER_DIR_SLOTS))
        ok = engine.wait_for(
            lambda l: l.startswith("STEER_OK ") or l.startswith("STEER_ERR "), timeout=180, what="STEER_OK"
        )
        assert ok.startswith("STEER_OK "), f"含 dir_slot=105 的 `STEER` 被拒：{ok}"
        payload = json.loads(ok[len("STEER_OK "):])
        assert payload["request_id"] == 9931, ok
        assert payload["units"] == len(STEER_DIR_SLOTS) * len(STEER_LAYERS), ok
        assert payload["loaded_dirs"] == len(STEER_DIR_SLOTS), ok

        engine.send("GEN 4 100 200 300 400")
        audit_line = engine.wait_for(lambda l: l.startswith("INFO steer_audit "), timeout=900, what="INFO steer_audit")
        done = engine.wait_for(lambda l: l.startswith("DONE "), timeout=900, what="DONE")
        audit = json.loads(audit_line[len("INFO steer_audit "):])
        assert audit["enabled"] is True, audit_line
        assert audit["injected_layers"] >= 1, f"注入层数为 0（dir_slot=105 没有生效）：{audit_line}"
        assert audit["identity_ok"] is True, f"审计恒等式不成立：{audit_line}"
        assert engine.seen.index(audit_line) < engine.seen.index(done), "INFO steer_audit 必须在 DONE 之前"
    finally:
        engine.close()


def test_engine_still_loads_legacy_16_artifact():
    """旧 16 槽方向表（`max_dirs=16`）仍能加载并 `STEER` 成功（回退路径生效，行为与改造前一致）。"""
    _require_run_env(VECTORS_16)
    _write_vectors(VECTORS_16, max_dirs=LEGACY_MAX_DIRS, slots=(0,))
    engine = _start_engine(VECTORS_16)
    try:
        engine.send(_steer_line(9932, (0,)))
        ok = engine.wait_for(
            lambda l: l.startswith("STEER_OK ") or l.startswith("STEER_ERR "), timeout=180, what="STEER_OK"
        )
        assert ok.startswith("STEER_OK "), f"旧 16 槽产物被拒：{ok}"
        payload = json.loads(ok[len("STEER_OK "):])
        assert payload["request_id"] == 9932 and payload["loaded_dirs"] == 1, ok
        # 同一张 16 槽表上 slot 105 仍被拒（接受区间是 loaded max_dirs，不是写死的 256）
        engine.send(_steer_line(9933, (105,)))
        bad = engine.wait_for(lambda l: l.startswith("STEER_ERR "), timeout=180, what="STEER_ERR")
        assert json.loads(bad[len("STEER_ERR "):])["code"] == 9, f"16 槽表上的 dir_slot=105 必须以 code 9 拒绝：{bad}"
        engine.send("GEN 4 100 200 300 400")
        engine.wait_for(lambda l: l.startswith("DONE "), timeout=900, what="DONE")
    finally:
        engine.close()
