"""`cx_calib` 标定作业：样本校验、状态机推进、8 件产物、slot 冲突、失败落盘。

覆盖：
- 提交期校验：`insufficient_samples` / `duplicate_samples` / `too_many_tokens` / `slot_conflict`；
- 状态机：`queued → probing → calibrating → validating → done`（`stages` 逐段留痕）；
- 产物：8 件契约文件 + `manifest.json`（`file_count` 与逐文件 sha256 自洽）；
- 注册：作业完成后 `registry.json` 出现该方向（含 `compat_sha256`）；
- 失败：probe 抛错 → `failed` + `error.code`，`job.json` 仍可读；
- 路由：`POST /v1/jobs` 202 / 400，`GET /v1/jobs/{id}` 200 / 404；
- `probe_runner`：TSV/清单、截断、子进程汇总行解析（用 `sys.executable` 假引擎，不启 GPU）。

引擎相关真实 probe 用例在 `CX_CALIB_SKIP_ENGINE=1` 时跳过（CI / 无卡环境）。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient

from cx_calib import probe_runner
from cx_calib.app import create_app
from cx_calib.config import CalibConfig
from cx_calib.jobs import ARTIFACT_FILES, JobManager, JobRejected
from cx_calib.registry import Registry
from cx_steer.types import ModelProfile

#: 测试用小模型档案（5 层 / hidden 8 / vocab 32）：dump 体积极小，且 40 层的产品档案不参与
NUM_LAYERS = 5
HIDDEN = 8
VOCAB = 32


def _profile() -> ModelProfile:
    """构造一个满足契约的最小 `ModelProfile`（层 3 为 full attention = QSA 组）。"""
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


def _fake_run_probe(dump_root: Path):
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

    assert dump_root  # 保留参数便于扩展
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
    """注入假 probe/logits 的作业管理器。"""
    monkeypatch.setattr(probe_runner, "run_probe", _fake_run_probe(tmp_path))
    monkeypatch.setattr(probe_runner, "run_logits", _fake_run_logits())
    config = _config(tmp_path)
    registry = Registry.in_directions_dir(config.directions_dir)
    return JobManager(config, registry, profile=_profile(), encoder=_encoder)


def _spec(name: str = "平静专注", **overrides: Any) -> dict[str, Any]:
    spec: dict[str, Any] = {"name": name, "pos": _samples(), "neg": _samples(prefix="负样本")}
    spec.update(overrides)
    return spec


# --------------------------------------------------------------------------
# 提交期校验
# --------------------------------------------------------------------------
def test_submit_rejects_insufficient_samples(manager: JobManager) -> None:
    with pytest.raises(JobRejected) as excinfo:
        manager.submit({"name": "太少", "pos": _samples(3), "neg": _samples(prefix="负")})
    assert excinfo.value.code == "insufficient_samples"
    assert excinfo.value.status == 400


def test_submit_rejects_duplicate_samples(manager: JobManager) -> None:
    duplicated = _samples(4)
    duplicated[3] = duplicated[0]
    with pytest.raises(JobRejected) as excinfo:
        manager.submit({"name": "重复", "pos": duplicated, "neg": _samples(prefix="负")})
    assert excinfo.value.code == "duplicate_samples"

    overlap = _samples(4)
    with pytest.raises(JobRejected) as excinfo:
        manager.submit({"name": "重叠", "pos": overlap, "neg": list(overlap)})
    assert excinfo.value.code == "duplicate_samples"


def test_submit_rejects_too_many_tokens(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path)
    registry = Registry.in_directions_dir(config.directions_dir)

    def _fat(pos: list[str], neg: list[str]) -> list[tuple[str, list[int]]]:
        return [
            (f"pos_{index:02d}", list(range(2000))) for index, _ in enumerate(pos)
        ] + [(f"neg_{index:02d}", list(range(2000))) for index, _ in enumerate(neg)]

    manager = JobManager(config, registry, profile=_profile(), encoder=_fat)
    with pytest.raises(JobRejected) as excinfo:
        manager.submit(_spec())
    assert excinfo.value.code == "too_many_tokens"
    assert excinfo.value.status == 400


def test_submit_rejects_slot_conflict(manager: JobManager) -> None:
    manager.registry.register(
        {
            "id": "old_v1",
            "name": "旧方向",
            "slot": 0,
            "layers": [1],
            "metrics": {},
            "dir": "data/generated/directions/old_v1",
            "compat_sha256": "c" * 64,
        }
    )
    with pytest.raises(JobRejected) as excinfo:
        manager.submit(_spec(slot=0))
    assert excinfo.value.code == "slot_conflict"
    assert excinfo.value.status == 409


def test_submit_avoids_registered_negative_slot(manager: JobManager) -> None:
    """回归：旧方向只登记正槽位时，新作业的 `slot_neg` 不得与其负槽位重叠。"""
    manager.registry.register(
        {
            "id": "old_v1",
            "name": "旧方向",
            "slot": 0,
            "slot_neg": 1,
            "layers": [1, 4],
            "metrics": {},
            "dir": "data/generated/directions/old_v1",
            "compat_sha256": "c" * 64,
        }
    )
    job = manager.submit(_spec())
    assert {job["slot"], job["slot_neg"]}.isdisjoint({0, 1})
    assert job["slot"] == 2 and job["slot_neg"] == 3

    with pytest.raises(JobRejected) as excinfo:
        manager.submit(_spec(slot=1))
    assert excinfo.value.code == "slot_conflict"


def test_submit_rejects_single_group_layers_before_probe(manager: JobManager) -> None:
    """回归：τ 要求 GDN/QSA 两组样本，只选 QSA 层应在入队前 400。"""
    with pytest.raises(JobRejected) as excinfo:
        manager.submit(_spec(layers=[4]))
    assert excinfo.value.code == "invalid_layers"
    assert excinfo.value.status == 400
    assert "GDN" in excinfo.value.message


def test_queued_jobs_reserve_slots(manager: JobManager, monkeypatch: pytest.MonkeyPatch) -> None:
    """W27：未注册的 queued/running 作业也必须占用槽位，不能分给后续作业。"""
    monkeypatch.setattr(manager, "_enqueue", lambda job_id: None)
    first = manager.submit(_spec())
    second = manager.submit(_spec())
    assert {first["slot"], first["slot_neg"]} == {0, 1}
    assert {second["slot"], second["slot_neg"]} == {2, 3}
    with pytest.raises(JobRejected) as excinfo:
        manager.submit(_spec(slot=first["slot_neg"]))
    assert excinfo.value.code == "slot_conflict"


def test_concurrent_submits_get_unique_ids_and_slots(
    manager: JobManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B5：多线程同时 submit 也不得复用 job id / 槽位 / 产物目录。"""
    import threading

    monkeypatch.setattr(manager, "_enqueue", lambda job_id: None)
    barrier = threading.Barrier(4)
    results: list[dict] = []
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            barrier.wait(timeout=10)
            results.append(manager.submit(_spec(name=f"并发{index}")))
        except BaseException as exc:  # noqa: BLE001 - 回传线程异常
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors
    assert len(results) == 4
    assert len({job["id"] for job in results}) == 4
    pairs = {tuple(sorted((job["slot"], job["slot_neg"]))) for job in results}
    assert len(pairs) == 4
    all_slots = [slot for pair in pairs for slot in pair]
    assert len(all_slots) == len(set(all_slots)) == 8


# --------------------------------------------------------------------------
# 状态机 + 产物
# --------------------------------------------------------------------------
def test_job_reaches_done_with_eight_artifacts(manager: JobManager) -> None:
    job = manager.submit(_spec())
    finished = manager.wait(job["id"], timeout=60)
    assert finished["state"] == "done", finished.get("error")
    assert [row["stage"] for row in finished["stages"]] == [
        "probing",
        "calibrating",
        "validating",
    ]
    assert all(row["finished_at"] for row in finished["stages"])

    job_dir = manager.config.directions_dir / job["id"]
    for name in ARTIFACT_FILES:
        assert (job_dir / name).is_file(), name

    manifest = json.loads((job_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["file_count"] == len(ARTIFACT_FILES) == 8
    assert manifest["excludes"] == ["manifest.json"]
    import hashlib

    for row in manifest["files"]:
        payload = (job_dir / row["path"]).read_bytes()
        assert row["sha256"] == hashlib.sha256(payload).hexdigest()
        assert row["bytes"] == len(payload)

    compat = json.loads((job_dir / "compat.json").read_text(encoding="utf-8"))
    assert len(compat["sha256"]) == 64
    probe_manifest = json.loads((job_dir / "probe_manifest.json").read_text(encoding="utf-8"))
    assert probe_manifest["deterministic_experts"] is True
    assert (
        probe_manifest["deterministic_experts_flag"]
        == probe_runner.DETERMINISTIC_EXPERTS_FLAG
    )
    vectors = json.loads((job_dir / "steer_vectors.json").read_text(encoding="utf-8"))
    assert set(vectors["directions"]) == {str(finished["slot"]), str(finished["slot_neg"])}
    assert len(vectors["assistant_axis"]) == NUM_LAYERS

    calib = json.loads((job_dir / "calib.json").read_text(encoding="utf-8"))
    assert set(calib["layers"]) == {"1", "2", "3", "4"}
    assert calib["tau_gdn"] >= 0 and calib["tau_qsa"] >= 0

    entry = manager.registry.get(job["id"])
    assert entry is not None
    assert entry["compat_sha256"] == compat["sha256"]
    assert entry["direction_ids"]["pos"] == finished["direction_ids"]["pos"]
    assert entry["metrics"]["d_prime"] > 0

    assert finished["metrics"]["kl"]["status"] == "ok"
    assert finished["metrics"]["kl"]["summary"]["top1_flips"] == 0
    assert (manager.config.reports_dir / f"custom_direction_{job['id']}.md").is_file()
    assert (manager.config.reports_dir / f"custom_direction_{job['id']}.json").is_file()
    assert (manager.config.reports_dir / "calibration_experiments.md").is_file()
    assert not (job_dir / ".dump").exists()          # 收尾删除 dump


def test_job_marks_failed_and_job_json_is_readable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _boom(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise probe_runner.ProbeError("引擎未就绪", "stderr 尾部")

    monkeypatch.setattr(probe_runner, "run_probe", _boom)
    config = _config(tmp_path)
    registry = Registry.in_directions_dir(config.directions_dir)
    manager = JobManager(config, registry, profile=_profile(), encoder=_encoder)

    job = manager.submit(_spec())
    finished = manager.wait(job["id"], timeout=60)
    assert finished["state"] == "failed"
    assert finished["error"]["code"] == "probe_failed"
    assert "引擎未就绪" in finished["error"]["message"]
    assert finished["finished_at"]

    on_disk = json.loads(
        (config.directions_dir / job["id"] / "job.json").read_text(encoding="utf-8")
    )
    assert on_disk["state"] == "failed"
    assert on_disk["error"]["code"] == "probe_failed"
    assert "_samples" not in on_disk                     # 内存专用字段不落盘


# --------------------------------------------------------------------------
# 路由
# --------------------------------------------------------------------------
def test_job_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(probe_runner, "run_probe", _fake_run_probe(tmp_path))
    monkeypatch.setattr(probe_runner, "run_logits", _fake_run_logits())
    config = _config(tmp_path)
    app = create_app(config)
    app.state.cx_calib.jobs = JobManager(
        config, app.state.cx_calib.registry, profile=_profile(), encoder=_encoder
    )

    with TestClient(app) as client:
        rejected = client.post(
            "/v1/jobs", json={"name": "太少", "pos": _samples(2), "neg": _samples(prefix="负")}
        )
        assert rejected.status_code == 400
        assert rejected.json()["error"]["code"] == "insufficient_samples"

        created = client.post("/v1/jobs", json=_spec())
        assert created.status_code == 202
        body = created.json()
        assert body["state"] == "queued"

        detail = client.get(f"/v1/jobs/{body['job_id']}")
        assert detail.status_code == 200
        assert detail.json()["id"] == body["job_id"]

        assert client.get("/v1/jobs/not-exist").status_code == 404
        assert client.get("/v1/jobs/not-exist").json()["error"]["code"] == "job_not_found"

        manager = app.state.cx_calib.jobs
        assert manager.wait(body["job_id"], timeout=60)["state"] == "done"
        done = client.get(f"/v1/jobs/{body['job_id']}").json()
        assert done["state"] == "done"
        assert done["artifacts"]["files"]


# --------------------------------------------------------------------------
# probe_runner（不启 GPU）
# --------------------------------------------------------------------------
def test_write_probe_tsv_and_manifest(tmp_path: Path) -> None:
    samples = [("pos_00", [1, 2]), ("neg_00", [3, 4])]
    tsv = probe_runner.write_probe_tsv(tmp_path / "probes.tsv", samples)
    assert tsv.read_text(encoding="utf-8").splitlines() == ["pos_00\t1,2", "neg_00\t3,4"]

    manifest = probe_runner.build_probe_manifest(
        samples, tokenizer_dir=_config(tmp_path).tokenizer, model_key="test-tiny"
    )
    assert manifest["probe_count"] == 2
    assert manifest["groups"] == {"neg": 1, "pos": 1}
    assert manifest["tokens_total"] == 4
    assert len(manifest["chat_template_sha256"]) == 64


def test_truncate_keeps_head_and_tail() -> None:
    ids = list(range(400))
    truncated = probe_runner.truncate_ids(ids, max_tokens=256, tail=16)
    assert len(truncated) == 256
    assert truncated[:240] == ids[:240]
    assert truncated[-16:] == ids[-16:]
    assert probe_runner.truncate_ids([1, 2, 3]) == [1, 2, 3]


def test_run_probe_parses_summary_and_rejects_mismatch(tmp_path: Path) -> None:
    """用 `sys.executable` 跑假引擎脚本：验证子进程 + 汇总行解析 + 数量校验。"""
    script = tmp_path / "fake_engine.py"
    script.write_text(
        "import pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "pathlib.Path(__file__).with_name('argv.txt').write_text('\\n'.join(args), encoding='utf-8')\n"
        "dump = pathlib.Path(args[args.index('--dump-residuals-dir') + 1])\n"
        "dump.mkdir(parents=True, exist_ok=True)\n"
        "tsv = pathlib.Path(args[args.index('--probe-file') + 1])\n"
        "names = [line.split('\\t')[0] for line in tsv.read_text().splitlines() if line.strip()]\n"
        "print('residual_dumps %d ok, %d failed -> %s' % (len(names), 0, dump), flush=True)\n",
        encoding="utf-8",
    )
    tsv = probe_runner.write_probe_tsv(
        tmp_path / "probes.tsv", [("pos_00", [1]), ("neg_00", [2])]
    )
    result = asyncio.run(
        probe_runner.run_probe(
            sys.executable, [str(script)], tsv, tmp_path / "dump", 60.0
        )
    )
    assert result["ok"] == 2 and result["failed"] == 0
    # 标定 probe 必须带确定性开关（MoE 固定专家槽位）
    assert probe_runner.DETERMINISTIC_EXPERTS_FLAG in (tmp_path / "argv.txt").read_text(
        encoding="utf-8"
    ).splitlines()

    broken = tmp_path / "broken_engine.py"
    broken.write_text(
        "print('residual_dumps 1 ok, 1 failed -> x', flush=True)\n"
        "raise SystemExit(1)\n",
        encoding="utf-8",
    )
    with pytest.raises(probe_runner.ProbeError):
        asyncio.run(
            probe_runner.run_probe(
                sys.executable, [str(broken)], tsv, tmp_path / "dump2", 60.0
            )
        )


def test_real_engine_probe_smoke(tmp_path: Path) -> None:
    """真实引擎 probe（默认不跑：单卡 GPU 独占，由主线程错峰执行）。"""
    if os.environ.get("CX_CALIB_SKIP_ENGINE") == "1":
        pytest.skip("CX_CALIB_SKIP_ENGINE=1：跳过真实引擎 probe")
    if os.environ.get("CX_CALIB_RUN_ENGINE") != "1":
        pytest.skip("未设置 CX_CALIB_RUN_ENGINE=1：真实引擎 probe 由主线程错峰执行")

    engine = Path("build/engine/strata-q36")
    if not engine.is_file():
        pytest.skip("引擎未构建（build/engine/strata-q36 缺失）：跳过真实 probe")

    engine_args: list[str] = ["--native"]
    if os.name == "nt" and engine.read_bytes()[:4] == b"ELF":
        # 本机联调档：引擎是 WSL ELF，Windows 侧必须经 wsl.exe 启动并带上模型路径；
        # 复用 `configs/models/qwen36_wsl.yaml` 的 exe/args，去掉在线服务专用参数。
        model_cfg = yaml.safe_load(Path("configs/models/qwen36_wsl.yaml").read_text(encoding="utf-8"))
        engine = Path(model_cfg["exe"])
        engine_args = []
        skip_next = False
        for arg in model_cfg["args"]:
            if skip_next:
                skip_next = False
                continue
            if arg == "--steer-vectors":
                skip_next = True
                continue
            if arg in ("--serve", "--vision"):
                continue
            engine_args.append(str(arg))

    tokenizer = Path("data/models/tokenizer_qwen36")
    if not tokenizer.is_dir():
        pytest.skip("缺少 tokenizer_qwen36：跳过真实 probe")
    samples = probe_runner.encode_samples(["你好"], ["再见"], tokenizer)
    tsv = probe_runner.write_probe_tsv(tmp_path / "probes.tsv", samples[:2])
    result = asyncio.run(
        probe_runner.run_probe(
            engine, engine_args, tsv, tmp_path / "dump", 600.0
        )
    )
    assert result["ok"] == 2
