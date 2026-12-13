"""标定链路槽位扩展（16 → 256）：旧 16 作业不变、106 方向作业可生成、越界拒绝、产物可被引擎加载。

背景：`cx_steer.ids.MAX_DIRS` 与引擎 `kMaxDirs` 已在 T1 抬到 256（回归见
`tests/test_steer_slots_256.py`），但生产链路 `cx_calib.jobs.MAX_DIRS` 与
`tools/calibrate_from_residuals.MAX_DIRS` 仍写死 16，导致第 17 个方向起无法标定。
本文件把四件事钉死：

1. **旧 16 作业不变**：默认分配仍是 0/1；声明 `max_dirs=16` 时槽位只收紧到 `[0,16)`，
   产物 `steer_vectors.json` / `pairs.json` 仍写 16；
2. **新作业可扩到 256**：已注册 106 个方向（slot 0..105）时，新作业仍能拿到 slot 106/107
   并跑完 8 件产物；
3. **越界拒绝**：`slot=256` / `max_dirs=4096` 一律 400/409，不静默截断；
4. **产物可被引擎加载**：`steer_vectors.json` 满足 `SteerTables::load` 的形状（hidden /
   num_layers / max_dirs / 每槽满层 / axis 单位范数 / layer 0 零行）；WSL + nvcc 可用时
   直接用同一份加载器做 host dry-run。

真实引擎 probe 不在本文件范围（由 `tests/test_cx_calib_jobs.py` 的 `CX_CALIB_RUN_ENGINE=1`
用例承担）。
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from cx_calib import probe_runner
from cx_calib.config import CalibConfig
from cx_calib.jobs import JobManager, JobRejected, resolve_slot_limit
from cx_calib.registry import Registry
from cx_steer.ids import MAX_DIRS, dir_registry_sha256, load_pairs
from cx_steer.types import ModelProfile

ROOT = Path(__file__).resolve().parents[1]

#: 测试用小模型档案（5 层 / hidden 8 / vocab 32）：dump 体积极小，且能覆盖加载器的满层校验
NUM_LAYERS = 5
HIDDEN = 8
VOCAB = 32

#: 171 情绪方向规模（105 情绪 + 奶茶）：占用 slot 0..105
DIR_COUNT = 106

#: 引擎加载器 dry-run 的产物路径（与 `tests/test_steer_slots_256.py` 同目录，互不覆盖）
PROBE_SRC = ROOT / "build" / "steer" / "calib_slots_probe.cpp"
PROBE_BIN_REL = "build/steer/calib_slots_probe"
WSL_DISTRO = "Ubuntu-24.04"


# --------------------------------------------------------------------------
# 夹具（与 `tests/test_cx_calib_jobs.py` 同口径，独立一份避免跨测试模块耦合）
# --------------------------------------------------------------------------
def _profile() -> ModelProfile:
    """最小 `ModelProfile`（层 3 为 full attention = QSA 组，τ 两组都有样本）。"""
    return ModelProfile(
        key="test-tiny",
        model_tag="test:tiny",
        model_id="test/tiny",
        architecture="TestForCausalLM",
        base_model_type="test",
        num_layers=NUM_LAYERS,
        hidden_size=HIDDEN,
        n_streams=1,
        hc_lowrank=None,
        layer_types=("linear", "linear", "linear", "full", "linear"),
        num_experts=2,
        experts_per_tok=1,
        moe_intermediate_size=4,
        shared_expert_intermediate_size=4,
        num_attention_heads=1,
        num_key_value_heads=1,
        head_dim=2,
        linear_num_key_heads=1,
        linear_num_value_heads=1,
        linear_key_head_dim=2,
        linear_value_head_dim=2,
        linear_conv_kernel_dim=2,
        vocab_size=VOCAB,
        max_position_embeddings=128,
        attn_output_gate=True,
        output_gate_type="sigmoid",
        mtp_num_hidden_layers=1,
    )


def _config(tmp_path: Path) -> CalibConfig:
    """临时目录配置：tokenizer 目录里放一个假聊天模板（只为算 sha256）。"""
    tokenizer = tmp_path / "tokenizer"
    tokenizer.mkdir(parents=True, exist_ok=True)
    (tokenizer / "chat_template.jinja").write_text("{{ fake_template }}", encoding="utf-8")
    return CalibConfig(
        root=tmp_path,
        directions_dir=tmp_path / "directions",
        reports_dir=tmp_path / "reports",
        model_config=tmp_path / "qwen36_wsl.yaml",
        tokenizer=tokenizer,
        engine_exe=tmp_path / "strata-q36",
        probe_timeout_s=10.0,
        max_jobs=1,
    )


def _samples(count: int = 4, prefix: str = "正样本") -> list[str]:
    return [f"{prefix}{index:02d}" for index in range(count)]


def _encoder(pos: list[str], neg: list[str]) -> list[tuple[str, list[int]]]:
    """假编码器：每侧 4 token（不加载 tokenizer）。"""
    rows: list[tuple[str, list[int]]] = []
    for index, _ in enumerate(pos):
        rows.append((f"pos_{index:02d}", [1, 2, 3, 4]))
    for index, _ in enumerate(neg):
        rows.append((f"neg_{index:02d}", [5, 6, 7, 8]))
    return rows


def _write_dump(dump_dir: Path, name: str, *, offset: float, seed: int) -> None:
    """写一条假残差 dump（`[layer][token][hidden]` f32 + 同名 meta）。"""
    rng = np.random.default_rng(seed)
    data = (rng.normal(size=(NUM_LAYERS, 4, HIDDEN)) + offset).astype(np.float32)
    (dump_dir / f"{name}.bin").write_bytes(data.tobytes())
    (dump_dir / f"{name}.json").write_text(
        json.dumps(
            {
                "magic": "cx-residual-dump",
                "name": name,
                "num_layers": NUM_LAYERS,
                "tokens": 4,
                "hidden": HIDDEN,
            }
        ),
        encoding="utf-8",
    )


def _fake_run_probe():
    """假 probe：按 TSV 名字写 dump（正极 +1.0、负极 −1.0，保证可分且 σ>0）。"""

    async def _runner(
        engine_exe: Any,
        engine_args: Any,
        tsv_path: Any,
        dump_dir: Any,
        timeout_s: Any,
        *,
        log_path: Any = None,
    ) -> dict[str, Any]:
        dump = Path(dump_dir)
        dump.mkdir(parents=True, exist_ok=True)
        names = [
            line.split("\t")[0]
            for line in Path(tsv_path).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        for index, name in enumerate(names):
            _write_dump(dump, name, offset=1.0 if name.startswith("pos") else -1.0, seed=index)
        if log_path is not None:
            probe_runner.log_line(log_path, "INFO", "fake probe done")
        return {
            "ok": len(names),
            "failed": 0,
            "dump_dir": str(dump),
            "elapsed_s": 0.0,
            "stdout_tail": "",
        }

    return _runner


def _fake_run_logits():
    """假 logits：8 步 × vocab，注入侧把某个 logit 抬高 0.5。"""

    async def _runner(
        engine_exe: Any,
        engine_args: Any,
        ids: Any,
        n: int,
        out_path: Any,
        steer_line: Any = None,
        *,
        timeout_s: float = 300.0,
        log_path: Any = None,
    ) -> bytes:
        steps = min(int(n), 8)
        data = np.zeros((steps, VOCAB), dtype=np.float32)
        data[:, 1] = 5.0
        data[:, 2] = 1.0
        if steer_line is not None:
            data[:, 2] += 0.5
        payload = data.tobytes()
        Path(out_path).write_bytes(payload)
        if log_path is not None:
            probe_runner.log_line(log_path, "INFO", "fake logits done")
        return payload

    return _runner


@pytest.fixture
def manager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> JobManager:
    """注入假 probe/logits 的作业管理器（不启 GPU）。"""
    monkeypatch.setattr(probe_runner, "run_probe", _fake_run_probe())
    monkeypatch.setattr(probe_runner, "run_logits", _fake_run_logits())
    config = _config(tmp_path)
    registry = Registry.in_directions_dir(config.directions_dir)
    return JobManager(config, registry, profile=_profile(), encoder=_encoder)


def _spec(name: str = "平静专注", **overrides: Any) -> dict[str, Any]:
    spec: dict[str, Any] = {"name": name, "pos": _samples(), "neg": _samples(prefix="负样本")}
    spec.update(overrides)
    return spec


def _register(manager: JobManager, slot: int, name: str | None = None) -> None:
    """注册一条只占正槽位的旧方向条目（`_allocate_slots` 必须同时避开两类槽位）。"""
    manager.registry.register(
        {
            "id": f"old_{slot:03d}",
            "name": name or f"旧方向{slot}",
            "slot": slot,
            "layers": [1, NUM_LAYERS - 1],
            "metrics": {},
            "dir": f"data/generated/directions/old_{slot:03d}",
            "compat_sha256": "c" * 64,
        }
    )


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# 1. 旧 16 作业行为不变
# --------------------------------------------------------------------------
def test_default_job_keeps_first_free_slots(manager: JobManager) -> None:
    """未声明 `max_dirs` 时仍从 slot 0/1 起分配（旧作业口径不变），产物声明 256。"""
    job = manager.submit(_spec())
    assert {job["slot"], job["slot_neg"]} == {0, 1}
    assert job["request"]["max_dirs"] == MAX_DIRS == 256
    assert manager.wait(job["id"], timeout=60)["state"] == "done"

    job_dir = manager.config.directions_dir / job["id"]
    assert _load(job_dir / "steer_vectors.json")["max_dirs"] == 256
    assert _load(job_dir / "pairs.json")["max_dirs"] == 256
    assert load_pairs(_load(job_dir / "pairs.json")).max_dirs == 256


def test_legacy_16_job_stays_within_16(manager: JobManager) -> None:
    """声明 `max_dirs=16`：槽位只收紧到 `[0,16)`，16 号槽仍被拒，产物仍写 16。"""
    job = manager.submit(_spec(max_dirs=16))
    assert job["request"]["max_dirs"] == 16
    assert max(job["slot"], job["slot_neg"]) < 16
    assert manager.wait(job["id"], timeout=60)["state"] == "done"

    job_dir = manager.config.directions_dir / job["id"]
    vectors = _load(job_dir / "steer_vectors.json")
    pairs = _load(job_dir / "pairs.json")
    assert vectors["max_dirs"] == 16 and pairs["max_dirs"] == 16
    # 旧 16 产物解析回 16（加载侧只收紧，不放大）
    assert load_pairs(pairs).max_dirs == 16
    assert set(vectors["directions"]) == {str(job["slot"]), str(job["slot_neg"])}

    with pytest.raises(JobRejected) as excinfo:
        manager.submit(_spec(slot=16, max_dirs=16))
    assert excinfo.value.code == "slot_conflict"
    assert excinfo.value.status == 409


def test_16_slot_job_exhausts_at_16(manager: JobManager) -> None:
    """16 个槽位全被占且声明 16 时，第 9 个作业必须 409（证明收紧真的生效，而非静默放大）。"""
    for slot in range(16):
        _register(manager, slot)
    with pytest.raises(JobRejected) as excinfo:
        manager.submit(_spec(max_dirs=16))
    assert excinfo.value.code == "slot_conflict"
    assert "上限 16" in excinfo.value.message


# --------------------------------------------------------------------------
# 2. 新作业可扩到 256
# --------------------------------------------------------------------------
def test_106_registered_directions_still_allocatable(manager: JobManager) -> None:
    """106 个方向（slot 0..105）已注册时，新作业仍能拿到 slot 106/107 并跑完 8 件产物。"""
    for slot in range(DIR_COUNT):
        _register(manager, slot)
    job = manager.submit(_spec())
    assert {job["slot"], job["slot_neg"]} == {DIR_COUNT, DIR_COUNT + 1}

    finished = manager.wait(job["id"], timeout=120)
    assert finished["state"] == "done", finished.get("error")
    job_dir = manager.config.directions_dir / job["id"]
    vectors = _load(job_dir / "steer_vectors.json")
    pairs = _load(job_dir / "pairs.json")
    assert vectors["max_dirs"] == 256
    assert set(vectors["directions"]) == {str(DIR_COUNT), str(DIR_COUNT + 1)}

    registry = load_pairs(pairs)
    assert registry.max_dirs == 256
    assert registry.slot(finished["direction_ids"]["pos"]) == DIR_COUNT
    # 注册表哈希可复算（与作业记录的契约哈希一致）
    assert dir_registry_sha256(registry) == finished["metrics"]["contract_hashes"]["dir_registry_sha256"]


def test_requested_slot_255_is_accepted(manager: JobManager, monkeypatch: pytest.MonkeyPatch) -> None:
    """`slot=255` 是合法请求（协议上界 256），不再被 16 卡住；只做分配不启动 worker。"""
    monkeypatch.setattr(manager, "_enqueue", lambda job_id: None)
    job = manager.submit(_spec(slot=255))
    assert job["slot"] == 255
    assert 0 <= job["slot_neg"] < 256


# --------------------------------------------------------------------------
# 3. 越界拒绝
# --------------------------------------------------------------------------
def test_slot_256_and_invalid_max_dirs_are_rejected(manager: JobManager) -> None:
    """`slot=256` → 409；`max_dirs` 越界/非整数 → 400（不静默截断、不放大）。"""
    with pytest.raises(JobRejected) as excinfo:
        manager.submit(_spec(slot=256))
    assert excinfo.value.code == "slot_conflict"
    assert excinfo.value.status == 409

    for bad in (4096, 257, 0, -1, True, "16", 16.5):
        with pytest.raises(JobRejected) as excinfo:
            manager.submit(_spec(max_dirs=bad))
        assert excinfo.value.code == "invalid_request", bad
        assert excinfo.value.status == 400


def test_resolve_slot_limit_only_tightens() -> None:
    """`resolve_slot_limit`：缺省 256，声明值只能收紧；越界一律 `JobRejected`。"""
    assert resolve_slot_limit() == MAX_DIRS == 256
    assert resolve_slot_limit(256) == 256
    assert resolve_slot_limit(16) == 16
    assert resolve_slot_limit(105) == 105
    for bad in (0, 257, -1, True, "16"):
        with pytest.raises(JobRejected) as excinfo:
            resolve_slot_limit(bad)
        assert excinfo.value.code == "invalid_request"


# --------------------------------------------------------------------------
# 4. 产物满足引擎加载器形状（含 WSL dry-run）
# --------------------------------------------------------------------------
def test_artifact_matches_engine_loader_contract(manager: JobManager) -> None:
    """`steer_vectors.json` 与 `SteerTables::load` 的口径一致：满层、layer 0 零行、axis 单位范数。"""
    job = manager.submit(_spec())
    assert manager.wait(job["id"], timeout=60)["state"] == "done"
    vectors = _load(manager.config.directions_dir / job["id"] / "steer_vectors.json")

    assert vectors["hidden"] == HIDDEN
    assert vectors["num_layers"] == NUM_LAYERS
    assert 1 <= int(vectors["max_dirs"]) <= 256

    for slot, rows in vectors["directions"].items():
        assert 0 <= int(slot) < 256
        assert set(rows) == {str(layer) for layer in range(NUM_LAYERS)}, f"slot {slot} 缺层"
        assert all(value == 0.0 for value in rows["0"]), f"slot {slot} 的 layer 0 必须是零行"
        for layer in range(1, NUM_LAYERS):
            assert math.isclose(float(np.linalg.norm(rows[str(layer)])), 1.0, rel_tol=1e-5)

    axis = vectors["assistant_axis"]
    assert set(axis) == {str(layer) for layer in range(NUM_LAYERS)}
    assert all(value == 0.0 for value in axis["0"])
    for layer in range(1, NUM_LAYERS):
        assert math.isclose(float(np.linalg.norm(axis[str(layer)])), 1.0, rel_tol=1e-5)


#: 与 `q36_engine.cu:steer_load()` 同源的 host dry-run：hidden / num_layers / max_dirs 由 argv 传入
PROBE_CODE = """\
#include <cstdio>
#include <cstdlib>
#include <string>

#include "steer/steer_tables.h"

int main(int argc, char** argv) {
  if (argc < 5) {
    std::printf("USAGE <steer_vectors.json> <hidden> <num_layers> <max_dirs>\\n");
    return 2;
  }
  strata::steer::SteerTables tables;
  std::string err;
  const int rc = tables.load(argv[1], std::atoi(argv[2]), std::atoi(argv[3]), std::atoi(argv[4]), err);
  if (rc != strata::steer::kSteerTableOk) {
    std::printf("LOAD_FAIL rc=%d err=%s\\n", rc, err.c_str());
    return 1;
  }
  std::printf("LOAD_OK hidden=%d num_layers=%d max_dirs=%d\\n", tables.hidden, tables.num_layers,
              tables.max_dirs);
  return 0;
}
"""


def _wsl_path(path: Path) -> str:
    full = str(path.resolve())
    return f"/mnt/{full[0].lower()}{full[2:].replace(chr(92), '/')}"


def _decode(raw: bytes) -> str:
    if raw.count(b"\x00") > max(4, len(raw) // 4):
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace").replace("\x00", "")


def _run_wsl(command: str, timeout: float = 900.0) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "bash", "-lc", command],
        capture_output=True,
        timeout=timeout,
    )
    return subprocess.CompletedProcess(
        args=proc.args,
        returncode=proc.returncode,
        stdout=_decode(proc.stdout),
        stderr=_decode(proc.stderr),
    )


@pytest.fixture(scope="module")
def tables_probe() -> Path:
    """用 nvcc 把方向表加载器编成 host dry-run（不需要 GPU / 模型）。"""
    wsl = shutil.which("wsl.exe") or (
        r"C:\Windows\System32\wsl.exe" if Path(r"C:\Windows\System32\wsl.exe").exists() else None
    )
    if wsl is None:
        pytest.skip("未找到 wsl.exe：跳过引擎加载器 dry-run")
    try:
        probe = _run_wsl(f"cd {_wsl_path(ROOT)} && echo OK", timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        pytest.skip(f"WSL({WSL_DISTRO}) 探测超时：跳过引擎加载器 dry-run")
    if "OK" not in probe.stdout:
        pytest.skip(f"WSL({WSL_DISTRO}) 不可用：跳过引擎加载器 dry-run")
    if "OK" not in _run_wsl("test -x /usr/local/cuda/bin/nvcc && echo OK", timeout=180).stdout:
        pytest.skip("WSL 内 nvcc 不可用：跳过引擎加载器 dry-run")

    PROBE_SRC.parent.mkdir(parents=True, exist_ok=True)
    PROBE_SRC.write_text(PROBE_CODE, encoding="utf-8")
    steer = _wsl_path(ROOT / "vendor" / "strata" / "engine" / "src" / "steer")
    build = _run_wsl(
        f"cd {_wsl_path(ROOT)} && /usr/local/cuda/bin/nvcc -O2 -std=c++17 -arch=native "
        f"-I{_wsl_path(ROOT / 'include')} -I{_wsl_path(ROOT / 'vendor' / 'strata' / 'engine' / 'src')} "
        f"-I{_wsl_path(ROOT / 'vendor' / 'strata' / 'engine' / 'include')} "
        f"-o {PROBE_BIN_REL} {_wsl_path(PROBE_SRC)} {steer}/steer_tables.cpp {steer}/steer_protocol.cpp",
        timeout=900,
    )
    assert build.returncode == 0, f"dry-run 编译失败\n{build.stdout[-3000:]}\n{build.stderr[-3000:]}"
    return ROOT / PROBE_BIN_REL


def test_dry_run_engine_loader_accepts_calibrated_artifacts(
    manager: JobManager, tables_probe: Path
) -> None:
    """标定产物直接喂给引擎加载器（`max_dirs=256`，不走 16 回退）必须 `LOAD_OK`。"""
    if os.environ.get("CX_STEER_SKIP_E2E", "").strip() not in ("", "0"):
        pytest.skip("CX_STEER_SKIP_E2E 置位：跳过引擎加载器 dry-run")
    job = manager.submit(_spec())
    assert manager.wait(job["id"], timeout=60)["state"] == "done"
    vectors = manager.config.directions_dir / job["id"] / "steer_vectors.json"

    run = _run_wsl(
        f"cd {_wsl_path(ROOT)} && ./{PROBE_BIN_REL} {_wsl_path(vectors)} "
        f"{HIDDEN} {NUM_LAYERS} {MAX_DIRS}",
        timeout=600,
    )
    assert run.returncode == 0, f"加载器拒绝标定产物\n{run.stdout}\n{run.stderr}"
    assert run.stdout.strip().startswith("LOAD_OK "), run.stdout
    assert f"max_dirs={MAX_DIRS}" in run.stdout, run.stdout
    assert f"hidden={HIDDEN}" in run.stdout and f"num_layers={NUM_LAYERS}" in run.stdout, run.stdout
