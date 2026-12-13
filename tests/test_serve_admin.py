"""`cx_serve` 管理面（Task 3/4）：`/v1/admin/steer/{reload,gain}`。

覆盖（全部不起 GPU / 不连引擎）：
- `admin_enabled=false` → 三个管理端点一律 404（安全默认）
- reload：成功（编排器工厂与 backend.restart/health 用替身）→ 200 + compat_sha256 + READY
- reload：目录缺产物 → 400 `steer_artifacts_missing`
- reload：READY 等待期 health 抛错 → 502 且编排器回滚为旧值、额外重启一次
- gain：非白名单字段 → 422 `field_not_allowed` 且 override 文件未变
- gain：A10 复算越界（monkeypatch `check_norm_bound.check`）→ 422 `a10_violation` 且文件未变
- gain：合法 → 200 + `gain_audit.jsonl` 追加一行（字段齐全）+ 编排器重建后生效值可读
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from cx_serve import app as serve_app
from cx_serve.app import GAIN_FIELDS, create_app
from cx_serve.steering import SteeringOrchestrator
from cx_serve.types import EngineStatus, GenResult, Timings, TokenChunk
from cx_steer.adapter import SteerAdapter
from cx_steer.compiler import SteerCompiler
from cx_steer.ids import load_pairs
from cx_steer.presets import load_presets
from cx_steer.types import CalibData, CalibLayer

PAIRS = {
    "valence_pair": {
        "a": "valence_pos",
        "b": "valence_neg",
        "cos": -0.42,
        "mode": "independent",
        "layer_group": "QSA",
    }
}

PRESET_DOC = {
    "presets": [
        {"name": "cat_daily", "version": 12, "k_add": 1.0, "epsilon": {"GDN": 0.05, "QSA": 0.07}}
    ],
    "agents": [{"agent_id": 1, "preset": "cat_daily", "auto_authorize": False}],
}

COEFFS = {
    "kappa": 0.8,
    "dirs": {
        "valence_pos": {"alpha_norm": 0.012, "g_raw": 2.0},
        "calm": {"alpha_norm": 0.01, "g_raw": 0.5},
    },
}

COMPAT = {"model_id": "Qwen/Qwen4-35B-A3B", "sha256": "c" * 64, "projection_path": "A"}

RELOAD_FILES = ("pairs.json", "calib.json", "presets.json", "compat.json")


# ---------------------------------------------------------------------------
# 替身
# ---------------------------------------------------------------------------
class AdminBackend:
    """`EngineBackend` 替身：可编排 restart / health 的失败与就绪状态。"""

    name = "fake"

    def __init__(
        self,
        *,
        health_ok: bool = True,
        health_error: Exception | None = None,
        pid: int = 4321,
    ) -> None:
        self.health_ok = health_ok
        self.health_error = health_error
        self.pid = pid
        self.restarts = 0
        self.stops = 0
        self.steer_calls: list[tuple[int, int]] = []
        # 引擎参数（reload 会改写其中的 --steer-vectors）
        self.model = SimpleNamespace(
            name="fake", args=["--steer-vectors", "data/generated/old/steer_vectors.json"]
        )

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        self.stops += 1

    async def restart(self) -> None:
        self.restarts += 1

    async def health(self) -> EngineStatus:
        if self.health_error is not None:
            raise self.health_error
        return EngineStatus(
            ok=self.health_ok,
            state="READY" if self.health_ok else "STARTING",
            model="qwen3.6:35a3b",
            pid=self.pid,
        )

    async def chat(self, req):  # noqa: ANN001, ARG002 - 管理面用例不跑对话
        return GenResult(
            text="",
            prompt_tokens=0,
            completion_tokens=0,
            timings=Timings(engine_first_token_ms=1.0),
        )

    async def chat_stream(self, req):  # noqa: ANN001, ARG002
        for index, piece in enumerate(("a",)):
            yield TokenChunk(index=index, text=piece, finish_reason="stop")

    async def steer(self, plan, request_id):  # noqa: ANN001, ARG002
        self.steer_calls.append((request_id, len(plan.units)))
        return {"request_id": request_id, "units": len(plan.units)}

    async def metrics(self) -> dict:
        return {"backend": self.name}


# ---------------------------------------------------------------------------
# 装配
# ---------------------------------------------------------------------------
def make_calib(profile) -> CalibData:
    """铺满全部层的标定量（`n_streams` 个 write_gate 权重）。"""

    def stats(streams: int) -> dict[str, float]:
        if streams == 1:
            return {"w0": 1.0}
        return {f"w{i}": float(streams - i) for i in range(streams)}

    layers = {
        layer: CalibLayer(
            layer=layer,
            group=int(profile.group_of(layer)),
            p_bar=0.1,
            h_norm=2.0,
            sigma=0.5,
            write_gate_stats=stats(profile.n_streams),
        )
        for layer in range(profile.num_layers)
    }
    return CalibData(layers=layers, tau_gdn=0.7, tau_qsa=1.3)


def make_orchestrator(profile, tmp_path) -> SteeringOrchestrator:
    registry = load_pairs(PAIRS)
    calib = make_calib(profile)
    presets = load_presets(PRESET_DOC)
    compiler = SteerCompiler(
        profile, registry, calib, presets["cat_daily"], SimpleNamespace(projection_path="A")
    )
    adapter = SteerAdapter(
        profile, registry, calib, presets, {int(presets["cat_daily"].version): compiler}
    )
    return SteeringOrchestrator(
        profile,
        registry,
        calib,
        presets,
        COMPAT,
        adapter,
        audit_path=tmp_path / "audit_logs.jsonl",
        coeffs=COEFFS,
    )


def make_client(
    tmp_path, profile, *, admin_enabled: bool = True, backend=None, gain_require_a10: bool = True
):
    """构造带管理面的服务（路径全部落在 `tmp_path`，不碰仓库真实文件）。"""
    orchestrator = make_orchestrator(profile, tmp_path)
    service_config = {
        "debug_mode": False,
        "admin_enabled": admin_enabled,
        "audit_path": str(tmp_path / "audit_logs.jsonl"),
        "reports_dir": str(tmp_path / "reports"),
        "gain_override_path": str(tmp_path / "gain_override.json"),
        "gain_audit_path": str(tmp_path / "reports" / "gain_audit.jsonl"),
        # 回归 W4：A10 复算产物必须落在 tmp，否则测试会覆写仓库 data/reports/ 的证据
        "gain_a10_out": str(tmp_path / "reports" / "gain_a10_check.json"),
        "calib_dump_dir": str(tmp_path / "dump"),
        "gain_require_a10": gain_require_a10,
    }
    model_config = {"profile": profile, "model_tag": profile.model_tag}
    backend = backend if backend is not None else AdminBackend()
    app = create_app(service_config, model_config, backend, orchestrator)
    return TestClient(app), backend, app


def seed_dump(path, name: str = "probe") -> "object":
    """造一个最小的 dump 目录（`*.bin` + 同名 json），满足 `_a10_check` 的可用性判定。"""
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{name}.bin").write_bytes(b"\0" * 16)
    (path / f"{name}.json").write_text(
        json.dumps({"magic": "cx-residual-dump"}), encoding="utf-8"
    )
    return path


def make_steer_dir(tmp_path, name: str = "act_v1") -> "object":
    """最小 steer 产物目录：四件必需文件 + 一条可重标的 steer 单元（A10 门控需要）。"""
    path = tmp_path / name
    path.mkdir(parents=True, exist_ok=True)
    for filename in RELOAD_FILES:
        (path / filename).write_text("{}", encoding="utf-8")
    (path / "pairs.json").write_text(
        json.dumps({"version": 1, "slots": {"valence_pos": 3}}), encoding="utf-8"
    )
    (path / "presets.json").write_text(json.dumps(PRESET_DOC), encoding="utf-8")
    (path / "calib.json").write_text(
        json.dumps(
            {"layers": {"31": {"p_bar": 0.0, "sigma": 1.0, "h_norm": 2.0, "layer_group": "QSA"}}}
        ),
        encoding="utf-8",
    )
    (path / "steer_replay_layer31_valence_pos.json").write_text(
        json.dumps(
            {
                "v": 1,
                "units": [
                    {"layer": 31, "dir_slot": 3, "alpha_abs": 0.1, "g": 1.48, "g_raw": 1.6,
                     "p_bar": 0.0, "inv_sigma": 1.0, "clamp_lo": -3.0, "clamp_hi": 3.0,
                     "write_weight": [1.0]}
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def patch_norm_check(monkeypatch, **summary) -> None:
    """把 `cx_steer.a10.check` 换成固定返回（不读 dump、不读 numpy 大数组）。

    同时写一份带 `rows` 的复算报告，避免 `_a10_check` 把"无 rows"判成不可用（W5 回归）。
    """

    module = importlib.import_module("cx_steer.a10")

    def fake(*args, **kwargs):
        out = kwargs.get("out_path")
        result = dict(summary)
        if out:
            Path(out).write_text(
                json.dumps(
                    {
                        "rows": [
                            {"lambda_min": 0.067, "epsilon": 0.07, "ratio_pre_lambda": 0.01}
                        ]
                    }
                ),
                encoding="utf-8",
            )
            result.setdefault("out", str(out))
        return result

    monkeypatch.setattr(module, "check", fake)


def read_audit(path) -> list[dict]:
    if not path.is_file():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


# ---------------------------------------------------------------------------
# 门控：admin_enabled=false → 404
# ---------------------------------------------------------------------------
def test_admin_routes_absent_when_disabled(qwen36, tmp_path):
    client, _, _ = make_client(tmp_path, qwen36, admin_enabled=False)

    assert client.post(
        "/v1/admin/steer/reload", json={"steer_dir": str(make_steer_dir(tmp_path))}
    ).status_code == 404
    assert client.post("/v1/admin/steer/gain", json={"kappa": 0.5}).status_code == 404
    assert client.get("/v1/admin/steer/gain").status_code == 404


# ---------------------------------------------------------------------------
# reload
# ---------------------------------------------------------------------------
def test_reload_success_rebuilds_orchestrator_and_restarts(qwen36, tmp_path, monkeypatch):
    client, backend, app = make_client(tmp_path, qwen36)
    steer_dir = make_steer_dir(tmp_path)
    sentinel = SimpleNamespace(
        compat={"sha256": "a" * 64}, coeffs=COEFFS, state_epoch=7, presets={}
    )
    captured: dict = {}

    def fake_from_paths(profile_arg, **kwargs):
        captured["profile"] = profile_arg
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(
        SteeringOrchestrator, "from_paths", staticmethod(fake_from_paths)
    )

    response = client.post(
        "/v1/admin/steer/reload", json={"steer_dir": str(steer_dir), "restart": True}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["reloaded"] is True
    assert body["compat_sha256"] == "a" * 64
    assert body["engine"] == {"state": "READY", "pid": 4321}
    assert backend.restarts == 1
    # 工厂确实按新目录重建，且沿用了旧编排器的 coeffs
    assert captured["pairs_path"] == steer_dir / "pairs.json"
    assert captured["calib_path"] == steer_dir / "calib.json"
    assert captured["presets_doc"] == steer_dir / "presets.json"
    assert captured["compat_path"] == steer_dir / "compat.json"
    assert captured["coeffs"] == COEFFS
    assert app.state.cx_service.orchestrator is sentinel
    assert app.state.cx_service.steer_dir == str(steer_dir)
    # healthz 必须反映“当前”编排器（回归：曾误用 create_app 时的闭包变量，换表后仍报旧 compat）
    health = client.get("/healthz").json()
    assert health["compat_sha256"] == "a" * 64
    # 引擎参数里的 --steer-vectors 同步换成新目录（否则重启后引擎仍加载旧方向表）
    arg = backend.model.args[backend.model.args.index("--steer-vectors") + 1]
    assert Path(arg).as_posix() == (steer_dir / "steer_vectors.json").as_posix()


def test_reload_missing_artifacts_is_400(qwen36, tmp_path):
    client, backend, app = make_client(tmp_path, qwen36)
    before = app.state.cx_service.orchestrator
    partial = tmp_path / "partial"
    partial.mkdir()
    (partial / "pairs.json").write_text("{}", encoding="utf-8")

    response = client.post("/v1/admin/steer/reload", json={"steer_dir": str(partial)})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "steer_artifacts_missing"
    assert backend.restarts == 0
    assert app.state.cx_service.orchestrator is before


def test_reload_failure_rolls_back_orchestrator(qwen36, tmp_path, monkeypatch):
    backend = AdminBackend(health_error=RuntimeError("引擎没起来"))
    client, _, app = make_client(tmp_path, qwen36, backend=backend)
    steer_dir = make_steer_dir(tmp_path)
    before = app.state.cx_service.orchestrator
    sentinel = SimpleNamespace(compat={"sha256": "b" * 64}, coeffs=None, state_epoch=0)
    monkeypatch.setattr(
        SteeringOrchestrator, "from_paths", staticmethod(lambda *a, **k: sentinel)
    )

    response = client.post("/v1/admin/steer/reload", json={"steer_dir": str(steer_dir)})

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "steer_reload_failed"
    assert app.state.cx_service.orchestrator is before        # 回滚为旧编排器
    assert app.state.cx_service.steer_dir == ""
    assert backend.restarts == 2                              # 首次重启 + 回滚重启一次


def test_reload_ready_timeout_returns_502_and_rolls_back(qwen36, tmp_path, monkeypatch):
    """READY 轮询超时分支（此前只测了健康探测抛错）：同样 502 + 回滚。"""
    backend = AdminBackend(health_ok=False)
    client, _, app = make_client(tmp_path, qwen36, backend=backend)
    steer_dir = make_steer_dir(tmp_path)
    before = app.state.cx_service.orchestrator
    monkeypatch.setattr(serve_app, "RELOAD_READY_TIMEOUT_S", 0.05)
    monkeypatch.setattr(serve_app, "RELOAD_POLL_INTERVAL_S", 0.01)

    response = client.post("/v1/admin/steer/reload", json={"steer_dir": str(steer_dir)})

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "steer_reload_failed"
    assert "READY" in response.json()["error"]["message"]
    assert app.state.cx_service.orchestrator is before
    assert app.state.cx_service.steer_dir == ""
    assert backend.restarts == 2


# ---------------------------------------------------------------------------
# gain
# ---------------------------------------------------------------------------
def test_gain_rejects_field_outside_whitelist(qwen36, tmp_path):
    client, _, _ = make_client(tmp_path, qwen36)
    override_path = tmp_path / "gain_override.json"
    override_path.write_text(json.dumps({"kappa": 1.0}), encoding="utf-8")
    before = override_path.read_bytes()

    response = client.post("/v1/admin/steer/gain", json={"mu": 0.3})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "field_not_allowed"
    assert override_path.read_bytes() == before
    rows = read_audit(tmp_path / "reports" / "gain_audit.jsonl")
    assert len(rows) == 1 and rows[0]["rejected"] is True
    assert rows[0]["error_code"] == "field_not_allowed"


def test_gain_a10_violation_is_422_and_changes_nothing(qwen36, tmp_path, monkeypatch):
    client, _, app = make_client(tmp_path, qwen36)
    steer_dir = make_steer_dir(tmp_path)
    seed_dump(tmp_path / "dump")
    app.state.cx_service.steer_dir = str(steer_dir)
    override_path = tmp_path / "gain_override.json"
    patch_norm_check(monkeypatch, max_ratio_final=0.9, verdict="FAIL")

    response = client.post("/v1/admin/steer/gain", json={"alpha_norm": 0.08})

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "a10_violation"
    assert body["a10_ratio"] == pytest.approx(0.9)
    assert body["a10_skipped"] is False
    assert not override_path.exists()                          # 越界不落盘
    rows = read_audit(tmp_path / "reports" / "gain_audit.jsonl")
    assert len(rows) == 1                                      # 拒绝也写审计
    assert rows[0]["rejected"] is True
    assert rows[0]["error_code"] == "a10_violation"
    assert rows[0]["applied"] is None


def test_gain_legal_writes_override_and_audit_line(qwen36, tmp_path, monkeypatch):
    client, _, app = make_client(tmp_path, qwen36)
    steer_dir = make_steer_dir(tmp_path)
    seed_dump(tmp_path / "dump")
    app.state.cx_service.steer_dir = str(steer_dir)
    patch_norm_check(monkeypatch, max_ratio_final=0.021, verdict="PASS")

    response = client.post(
        "/v1/admin/steer/gain", json={"alpha_norm": 0.08, "epsilon": {"GDN": 0.02}}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["a10_ratio"] == pytest.approx(0.021)
    assert body["a10_skipped"] is False
    assert body["applied"]["kappa"] == pytest.approx(0.8)
    assert body["applied"]["alpha_norm"]["valence_pos"] == pytest.approx(0.08)
    assert body["applied"]["g_raw"]["valence_pos"] == pytest.approx(2.0)
    assert body["applied"]["epsilon"]["cat_daily"] == {"GDN": 0.02, "QSA": 0.07}

    override = json.loads((tmp_path / "gain_override.json").read_text(encoding="utf-8"))
    assert override == {"alpha_norm": 0.08, "epsilon": {"GDN": 0.02}}

    rows = read_audit(tmp_path / "reports" / "gain_audit.jsonl")
    assert len(rows) == 1
    row = rows[0]
    assert set(row) == {
        "ts",
        "source",
        "rejected",
        "error_code",
        "message",
        "fields",
        "old",
        "new",
        "a10_ratio",
        "a10_ratio_pre",
        "a10_lambda_min",
        "a10_lambda_ratio",
        "a10_skipped",
        "a10_reason",
        "a10_dump",
        "applied",
    }
    assert row["source"] == "admin"
    assert row["rejected"] is False
    assert row["error_code"] is None
    assert row["fields"] == ["alpha_norm", "epsilon"]
    assert row["old"] == {}
    assert row["new"] == override
    assert row["a10_ratio"] == pytest.approx(0.021)
    assert row["applied"]["alpha_norm"]["valence_pos"] == pytest.approx(0.08)

    # 编排器已按新系数重建：下一次请求的 steer_ack.kappa 走新值
    assert app.state.cx_service.orchestrator.coeffs["dirs"]["valence_pos"]["alpha_norm"] == (
        pytest.approx(0.08)
    )


def test_gain_get_returns_override_and_effective_values(qwen36, tmp_path, monkeypatch):
    client, _, app = make_client(tmp_path, qwen36)
    steer_dir = make_steer_dir(tmp_path)
    seed_dump(tmp_path / "dump")
    app.state.cx_service.steer_dir = str(steer_dir)
    patch_norm_check(monkeypatch, max_ratio_final=0.01, verdict="PASS")
    assert client.post("/v1/admin/steer/gain", json={"kappa": 0.6}).status_code == 200

    body = client.get("/v1/admin/steer/gain").json()

    assert body["override"] == {"kappa": 0.6}
    assert body["applied"]["kappa"] == pytest.approx(0.6)
    assert body["applied"]["epsilon"]["cat_daily"] == {"GDN": 0.05, "QSA": 0.07}


def test_gain_per_direction_override_only_touches_named_dir(qwen36, tmp_path, monkeypatch):
    """方向级覆盖：`{dir: value}` 只改点名方向，其余方向保留原系数。"""
    client, _, app = make_client(tmp_path, qwen36)
    steer_dir = make_steer_dir(tmp_path)
    seed_dump(tmp_path / "dump")
    app.state.cx_service.steer_dir = str(steer_dir)
    patch_norm_check(monkeypatch, max_ratio_final=0.01, verdict="PASS")

    response = client.post(
        "/v1/admin/steer/gain", json={"alpha_norm": {"valence_pos": 0.09}}
    )

    assert response.status_code == 200
    applied = response.json()["applied"]["alpha_norm"]
    assert applied["valence_pos"] == pytest.approx(0.09)
    assert applied["calm"] == pytest.approx(0.01)     # 未点名方向不变


def test_gain_keeps_subsequent_steer_applied(qwen36, tmp_path, monkeypatch):
    """D2 回归：gain 合并后的 coeffs 必须仍是 decider 语义，后续注入不能静默失效。"""
    client, backend, app = make_client(tmp_path, qwen36)
    steer_dir = make_steer_dir(tmp_path)
    seed_dump(tmp_path / "dump")
    app.state.cx_service.steer_dir = str(steer_dir)
    patch_norm_check(monkeypatch, max_ratio_final=0.02, verdict="PASS")

    gain = client.post("/v1/admin/steer/gain", json={"alpha_norm": 0.08})
    assert gain.status_code == 200
    assert app.state.cx_service.orchestrator.coeffs["source"] == "decider"

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": qwen36.model_tag,
            "messages": [{"role": "user", "content": "hi"}],
            "steer": {
                "enabled": True,
                "layers": [{"layer": 31, "dirs": [{"id": "valence_pos"}]}],
            },
        },
    )

    assert response.status_code == 200
    usage = response.json()["usage"]
    assert usage["degraded"] is False
    assert usage["degraded_reason"] == ""
    assert usage["steer_ack"]["applied"] is True
    assert usage["steer_ack"]["units"] == 2
    assert backend.steer_calls[-1][1] == 2
    audit = read_audit(tmp_path / "audit_logs.jsonl")[-1]
    assert audit["degraded"] is False
    assert audit["degraded_reason"] == ""


def test_gain_override_applied_at_startup(qwen36, tmp_path):
    """override 持久化：重启（新建 app）后自动应用，不再回到 `--coeffs` 基线。"""
    (tmp_path / "gain_override.json").write_text(
        json.dumps({"alpha_norm": 0.07}), encoding="utf-8"
    )

    client, _, app = make_client(tmp_path, qwen36)

    assert app.state.cx_service.orchestrator.coeffs["dirs"]["valence_pos"]["alpha_norm"] == (
        pytest.approx(0.07)
    )
    body = client.get("/v1/admin/steer/gain").json()
    assert body["override"] == {"alpha_norm": 0.07}
    assert body["applied"]["alpha_norm"]["valence_pos"] == pytest.approx(0.07)


def test_a10_prefers_direction_dump(tmp_path, monkeypatch):
    """A10 复算优先用方向目录自己的 `.dump`（与作业同源），不是固定 124 条语料。"""
    steer_dir = make_steer_dir(tmp_path)
    seed_dump(tmp_path / "dump", "global")
    direction_dump = seed_dump(steer_dir / ".dump", "direction")
    out = tmp_path / "a10.json"
    captured: dict = {}
    module = importlib.import_module("cx_steer.a10")

    def fake_check(dump_arg, *args, **kwargs):
        captured["dump"] = Path(dump_arg)
        Path(kwargs["out_path"]).write_text(
            json.dumps({"rows": [{"lambda_min": 0.067, "epsilon": 0.07,
                                  "ratio_pre_lambda": 0.2}]}),
            encoding="utf-8",
        )
        return {"max_ratio_final": 0.01, "verdict": "PASS", "out": str(kwargs["out_path"])}

    monkeypatch.setattr(module, "check", fake_check)

    summary = serve_app._a10_check(
        {},
        dump_dir=tmp_path / "dump",
        steer_dir=str(steer_dir),
        out_path=out,
        merged_coeffs=COEFFS,
        direction_dump_dir=str(steer_dir / ".dump"),
    )

    assert captured["dump"] == direction_dump
    assert summary["dump"] == str(direction_dump)


def test_align_steer_vectors_points_engine_to_steer_dir(tmp_path):
    """双真相源：`--steer-dir` 决定引擎的 `--steer-vectors`（指向别处则改写）。"""
    from cx_serve.__main__ import _align_steer_vectors

    steer_dir = tmp_path / "active"
    steer_dir.mkdir()
    config = SimpleNamespace(args=["--steer-vectors", "data/generated/old/steer_vectors.json", "--mtp", "0"])

    _align_steer_vectors(config, steer_dir)

    assert Path(config.args[1]) == steer_dir / "steer_vectors.json"
    assert config.args[2:] == ["--mtp", "0"]


def test_align_steer_vectors_appends_when_missing(tmp_path):
    from cx_serve.__main__ import _align_steer_vectors

    steer_dir = tmp_path / "active"
    steer_dir.mkdir()
    config = SimpleNamespace(args=["--mtp", "0"])

    _align_steer_vectors(config, steer_dir)

    index = config.args.index("--steer-vectors")
    assert Path(config.args[index + 1]) == steer_dir / "steer_vectors.json"


def test_align_steer_vectors_does_nothing_without_explicit_dir(tmp_path):
    from cx_serve.__main__ import _align_steer_vectors

    config = SimpleNamespace(args=["--steer-vectors", "data/generated/serene/steer_vectors.json"])

    _align_steer_vectors(config, None)

    assert config.args == ["--steer-vectors", "data/generated/serene/steer_vectors.json"]


def test_gain_rejects_unknown_direction_mapping(qwen36, tmp_path, monkeypatch):
    """W6：方向级覆盖里的未知 dir_id 不能静默 no-op。"""
    client, _, app = make_client(tmp_path, qwen36)
    steer_dir = make_steer_dir(tmp_path)
    seed_dump(tmp_path / "dump")
    app.state.cx_service.steer_dir = str(steer_dir)
    patch_norm_check(monkeypatch, max_ratio_final=0.01, verdict="PASS")

    response = client.post(
        "/v1/admin/steer/gain", json={"alpha_norm": {"typo_dir": 0.09}}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_direction"
    assert not (tmp_path / "gain_override.json").exists()


def test_gain_without_rows_is_treated_as_unavailable(qwen36, tmp_path, monkeypatch):
    """W5：复算报告没有 rows 时不能默认 0.0/1.0 放行，应按不可用处理（strict → 409）。"""
    client, _, app = make_client(tmp_path, qwen36)
    steer_dir = make_steer_dir(tmp_path)
    seed_dump(tmp_path / "dump")
    app.state.cx_service.steer_dir = str(steer_dir)
    module = importlib.import_module("cx_steer.a10")

    def fake(*args, **kwargs):
        # 不写 out 文件 → rows 为空
        return {"max_ratio_final": 0.01, "verdict": "PASS"}

    monkeypatch.setattr(module, "check", fake)

    response = client.post("/v1/admin/steer/gain", json={"alpha_norm": 0.08})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "a10_unavailable"


def test_gain_without_active_steer_dir_is_rejected_by_default(qwen36, tmp_path):
    """默认 fail-closed：A10 无法复算 → 409 a10_unavailable，且写一条拒绝审计。"""
    client, _, _ = make_client(tmp_path, qwen36)

    response = client.post("/v1/admin/steer/gain", json={"g_raw": 1.5})

    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "a10_unavailable"
    assert body["a10_skipped"] is True
    assert "calib.json" in body["a10_skip_reason"]
    rows = read_audit(tmp_path / "reports" / "gain_audit.jsonl")
    assert len(rows) == 1 and rows[0]["rejected"] is True
    assert rows[0]["error_code"] == "a10_unavailable"


def test_gain_without_active_steer_dir_can_opt_out(qwen36, tmp_path):
    """显式 `gain_require_a10=false` 时保留旧行为：200 + `a10_skipped=true`。"""
    client, _, _ = make_client(tmp_path, qwen36, gain_require_a10=False)

    response = client.post("/v1/admin/steer/gain", json={"g_raw": 1.5})

    assert response.status_code == 200
    body = response.json()
    assert body["a10_skipped"] is True
    assert body["a10_ratio"] is None
    assert "calib.json" in body["a10_skip_reason"]
    assert GAIN_FIELDS == ("kappa", "alpha_norm", "g_raw", "epsilon")


def test_create_app_inherits_steer_dir_from_orchestrator(qwen36, tmp_path):
    """回归：`from_paths` 装配的编排器要把产物目录带进运行时。

    曾只由 reload 记录 `steer_dir`，导致 `--steer-dir` 启动时 gain 的 A10 复算
    永远 skipped（真实 E2E 里 alpha_norm=5.0 也能通过）。
    """
    orchestrator = make_orchestrator(qwen36, tmp_path)
    active = tmp_path / "active"
    active.mkdir()
    orchestrator.steer_dir = str(active)
    service_config = {
        "debug_mode": False,
        "admin_enabled": True,
        "audit_path": str(tmp_path / "audit_logs.jsonl"),
        "reports_dir": str(tmp_path / "reports"),
        "gain_override_path": str(tmp_path / "gain_override.json"),
        "gain_audit_path": str(tmp_path / "reports" / "gain_audit.jsonl"),
        "gain_a10_out": str(tmp_path / "reports" / "gain_a10_check.json"),
        "calib_dump_dir": str(tmp_path / "dump"),
    }

    app = create_app(
        service_config,
        {"profile": qwen36, "model_tag": qwen36.model_tag},
        AdminBackend(),
        orchestrator,
    )

    assert app.state.cx_service.steer_dir == str(active)

# ---------------------------------------------------------------------------
# A10 门控本身（纯函数，不 monkeypatch）
# ---------------------------------------------------------------------------
def test_gate_a10_rejects_small_lambda_and_large_pre_ratio():
    """λ/ε（按行自身 ε 归一）与 λ 前比值是两个真正可失败的判据（ratio_final 因 λ 收缩恒 ≤ ε）。"""
    assert serve_app._gate_a10(0.01, 0.9) == (False, "")
    violated, reason = serve_app._gate_a10(0.01, 0.4)          # λ/ε=0.4 < 0.5
    assert violated and "λ/ε" in reason
    violated, reason = serve_app._gate_a10(0.6, 0.9)           # ΔH 范数 > 0.5‖H‖
    assert violated and "λ 前比值" in reason
    assert serve_app.A10_LAMBDA_FLOOR == 0.5
    assert serve_app.A10_RATIO_PRE_MAX == 0.5


def test_a10_check_uses_per_row_epsilon_for_lambda_floor(tmp_path, monkeypatch):
    """回归 W1：λ 判据必须按行自身 ε 归一，不能被别的组的大 ε 抬高下限而误拒。"""
    steer_dir = make_steer_dir(tmp_path)
    dump = seed_dump(tmp_path / "dump")
    out = tmp_path / "a10.json"
    module = importlib.import_module("cx_steer.a10")

    def fake_check(*args, **kwargs):
        Path(kwargs["out_path"]).write_text(
            json.dumps(
                {
                    "rows": [
                        # GDN 行：λ/ε=0.6 → 通过
                        {"lambda_min": 0.03, "epsilon": 0.05, "ratio_pre_lambda": 0.1},
                        # QSA 行：λ/ε≈0.957 → 通过
                        {"lambda_min": 0.067, "epsilon": 0.07, "ratio_pre_lambda": 0.2},
                    ]
                }
            ),
            encoding="utf-8",
        )
        return {"max_ratio_final": 0.02, "verdict": "PASS", "out": str(kwargs["out_path"])}

    monkeypatch.setattr(module, "check", fake_check)

    summary = serve_app._a10_check(
        {"epsilon": {"GDN": 0.05, "QSA": 0.07}},
        dump_dir=dump,
        steer_dir=str(steer_dir),
        out_path=out,
        merged_coeffs=COEFFS,
    )

    assert summary["skipped"] is False
    assert summary["lambda_ratio"] == pytest.approx(0.03 / 0.05)
    assert summary["violation"] is False


def test_scaled_steer_json_recomputes_alpha_and_g(tmp_path):
    """按 override 后的 κ/α_norm/g_raw 重标：alpha_abs = κ·α·h_norm，g = 1+κ(g_raw−1)。"""
    steer_dir = make_steer_dir(tmp_path)
    src = steer_dir / "steer_replay_layer31_valence_pos.json"
    out = tmp_path / "gain_a10_steer.json"
    coeffs = {"kappa": 0.8, "dirs": {"valence_pos": {"alpha_norm": 0.05, "g_raw": 2.5}}}

    scaled = serve_app._scaled_steer_json(src, steer_dir, coeffs, out)

    assert scaled == out and out.is_file()
    unit = json.loads(out.read_text(encoding="utf-8"))["units"][0]
    assert unit["alpha_abs"] == pytest.approx(0.8 * 0.05 * 2.0)
    assert unit["g"] == pytest.approx(1.0 + 0.8 * (2.5 - 1.0))
    assert unit["g_raw"] == pytest.approx(2.5)

