"""`cx_calib` 注册表与服务骨架：原子写、损坏检测、`set_active` 语义、并发读。

覆盖：
- `Registry.load()` 缺失 → 空文档；损坏 JSON / 形状不符 / 版本不符 → `RegistryCorrupt`（带恢复提示）
- `Registry.save()` 原子性：`os.replace` 失败（模拟写一半崩溃）时旧文件仍可读、无临时文件残留
- `register` / `get` / `list` / `set_active` / `active` 语义（`set_active` 未知 id → `KeyError`）
- 并发读写：4 个读线程 + 30 次写，读侧永远拿到完整文档
- 配置文件装载（`configs/calibration_service.yaml`）与 `..` / 未知字段拒绝
- 服务骨架：`/healthz`、`/v1/directions`、404、以及 Task 2/3/4/5 的 501 占位端点
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cx_calib import registry as registry_module
from cx_steer import _atomic
from cx_calib.app import create_app
from cx_calib.config import CalibConfig, load_config
from cx_calib.registry import (
    REGISTRY_FILENAME,
    Registry,
    RegistryCorrupt,
    empty_document,
)


def _entry(dir_id: str = "calm_v1", **overrides: object) -> dict[str, object]:
    """构造一个满足注册表契约的完整方向条目。"""
    row: dict[str, object] = {
        "id": dir_id,
        "name": "平静",
        "created_at": "2026-12-05T10:30:08+00:00",
        "pos_count": 8,
        "neg_count": 8,
        "slot": "mid",
        "layers": [1, 3, 7],
        "metrics": {"d_prime": 3.4, "auc": 0.97, "tau_gdn": 2.29, "tau_qsa": 4.67},
        "dir": f"data/generated/directions/{dir_id}",
        "compat_sha256": "c" * 64,
    }
    row.update(overrides)
    return row


def _doc(*entries: dict[str, object], active: str | None = None) -> dict[str, object]:
    return {"version": 1, "active": active, "directions": list(entries)}


def _registry(tmp_path: Path) -> Registry:
    return Registry(tmp_path / REGISTRY_FILENAME)


# --------------------------------------------------------------------------
# load / 损坏检测
# --------------------------------------------------------------------------
def test_load_missing_file_returns_empty_document(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    assert registry.load() == empty_document()
    assert registry.active() is None
    assert registry.list() == []


def test_load_ignores_leftover_temp_file_from_crashed_writer(tmp_path: Path) -> None:
    """上个进程写一半崩掉留下的临时文件不影响正常读取。"""
    registry = _registry(tmp_path)
    registry.save(_doc(_entry()))
    (tmp_path / f".{REGISTRY_FILENAME}.dead.tmp").write_text("{半截", encoding="utf-8")
    assert [row["id"] for row in registry.list()] == ["calm_v1"]


def test_replace_with_retry_survives_permission_error(tmp_path: Path, monkeypatch) -> None:
    """Windows 共享冲突（PermissionError）时有限重试后成功替换。"""
    src = tmp_path / "a.tmp"
    dst = tmp_path / "b.json"
    src.write_text("x", encoding="utf-8")
    real = os.replace
    calls = {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError("busy")
        real(a, b)

    monkeypatch.setattr(_atomic.os, "replace", flaky)
    _atomic.replace_with_retry(src, dst)

    assert calls["n"] == 3
    assert dst.read_text(encoding="utf-8") == "x"


def test_load_corrupt_json_raises_with_recovery_hint(tmp_path: Path) -> None:
    path = tmp_path / REGISTRY_FILENAME
    path.write_text('{"version": 1, "active": "x", "directions": [', encoding="utf-8")
    with pytest.raises(RegistryCorrupt) as excinfo:
        _registry(tmp_path).load()
    message = str(excinfo.value)
    assert "恢复" in message
    assert str(path) in message


@pytest.mark.parametrize(
    "payload",
    [
        {"version": 1, "active": None, "directions": {"calm_v1": {}}},   # directions 非数组
        {"version": 1, "active": 3, "directions": []},                    # active 非字符串
        {"version": 1, "directions": [{"name": "缺 id"}]},                # 条目缺必填字段
        {"version": 2, "active": None, "directions": []},                 # 版本不符
    ],
)
def test_load_bad_shape_raises_registry_corrupt(
    tmp_path: Path, payload: dict[str, object]
) -> None:
    (tmp_path / REGISTRY_FILENAME).write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    with pytest.raises(RegistryCorrupt):
        _registry(tmp_path).load()


def test_save_rejects_bad_document_without_touching_file(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    registry.save(_doc(_entry()))
    before = (tmp_path / REGISTRY_FILENAME).read_bytes()
    with pytest.raises(ValueError):
        registry.save({"version": 1, "active": None, "directions": [{"name": "缺 id"}]})
    assert (tmp_path / REGISTRY_FILENAME).read_bytes() == before


# --------------------------------------------------------------------------
# 原子写
# --------------------------------------------------------------------------
def test_save_creates_directory_and_roundtrips(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "directions" / REGISTRY_FILENAME)
    registry.save(_doc(_entry(), active="calm_v1"))
    assert (tmp_path / "directions" / REGISTRY_FILENAME).is_file()
    document = registry.load()
    assert document["active"] == "calm_v1"
    assert document["directions"][0]["metrics"]["d_prime"] == 3.4  # type: ignore[index]


def test_save_replace_failure_keeps_previous_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模拟写一半崩溃：`os.replace` 抛错 → 旧文件可读、无 `.tmp` 残留。"""
    registry = _registry(tmp_path)
    registry.save(_doc(_entry("old_v1"), active="old_v1"))

    def _boom(src: object, dst: object) -> None:
        raise OSError("模拟崩溃：临时文件写完但 rename 失败")

    monkeypatch.setattr(registry_module.os, "replace", _boom)
    with pytest.raises(OSError):
        registry.save(_doc(_entry("new_v1"), active="new_v1"))
    monkeypatch.undo()

    document = registry.load()
    assert document["active"] == "old_v1"
    assert [row["id"] for row in document["directions"]] == ["old_v1"]
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_save_is_idempotent_and_keeps_utf8(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    registry.save(_doc(_entry(name="平静/专注")))
    registry.save(_doc(_entry(name="平静/专注")))
    raw = (tmp_path / REGISTRY_FILENAME).read_text(encoding="utf-8")
    assert "平静/专注" in raw            # ensure_ascii=False，中文不转义


# --------------------------------------------------------------------------
# 语义：register / get / list / set_active
# --------------------------------------------------------------------------
def test_register_get_list_and_overwrite_keeps_order(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    registry.register(_entry("a_v1", name="甲"))
    registry.register(_entry("b_v1", name="乙"))
    registry.register(_entry("a_v1", name="甲（重标定）"))

    assert [row["id"] for row in registry.list()] == ["a_v1", "b_v1"]
    assert registry.get("a_v1")["name"] == "甲（重标定）"          # type: ignore[index]
    assert registry.get("missing") is None


def test_register_requires_id_and_name(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    for bad in ({"name": "无 id"}, {"id": "x_v1"}, {"id": " ", "name": "空白 id"}):
        with pytest.raises(ValueError):
            registry.register(bad)


def test_set_active_unknown_id_raises_keyerror(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    registry.register(_entry("a_v1"))
    with pytest.raises(KeyError):
        registry.set_active("nope_v1")
    assert registry.active() is None


def test_set_active_switches_pointer_and_persists(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    registry.register(_entry("a_v1"))
    registry.register(_entry("b_v1"))

    registry.set_active("a_v1")
    assert registry.active() == "a_v1"
    registry.set_active("b_v1")
    assert _registry(tmp_path).active() == "b_v1"                    # 落盘可被新实例读到


# --------------------------------------------------------------------------
# 并发读
# --------------------------------------------------------------------------
def test_concurrent_reads_never_see_partial_document(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    registry.save(_doc(_entry("d0"), active="d0"))

    errors: list[BaseException] = []
    stop = threading.Event()

    def _reader() -> None:
        while not stop.is_set():
            try:
                document = registry.load()
                assert document["version"] == 1
                assert isinstance(document["directions"], list)
                for row in document["directions"]:
                    assert isinstance(row["id"], str) and row["id"]
            except BaseException as exc:                              # noqa: BLE001 - 线程内收集
                errors.append(exc)
                return

    threads = [threading.Thread(target=_reader, name=f"reader-{i}") for i in range(4)]
    for thread in threads:
        thread.start()
    try:
        for i in range(30):
            registry.save(
                _doc(*(_entry(f"d{j}") for j in range(i % 4)), active=f"d{i}")
            )
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=10)

    assert errors == []
    assert not any(thread.is_alive() for thread in threads)
    assert registry.load()["active"] == "d29"


# --------------------------------------------------------------------------
# 配置装载
# --------------------------------------------------------------------------
def test_shipped_config_loads_and_matches_engine_args() -> None:
    config = load_config("configs/calibration_service.yaml")
    assert config.port == 8090
    assert config.host == "127.0.0.1"
    assert config.inference_base_url == "http://127.0.0.1:8088"
    assert config.directions_dir.is_absolute()
    assert config.directions_dir.name == "directions"
    assert config.reports_dir.is_absolute()
    assert config.max_jobs == 1
    # 本机经 wsl.exe 拉起 Linux 引擎（ELF 不能直接 CreateProcess）；参数里带引擎二进制与 --native
    assert config.engine_exe.name.lower() == "wsl.exe"
    assert "/mnt/c/CX-S/build/engine/strata-q36" in config.engine_args
    assert "--native" in config.engine_args
    native = config.engine_args[config.engine_args.index("--native") + 1]
    assert native == "/opt/models/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf"
    assert "--serve" not in config.engine_args
    assert config.engine_args[-2:] == ["--expert-vram", "8"]


def test_config_rejects_parent_segment(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("directions_dir: ../escape\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.\."):
        load_config(bad, root=tmp_path)


def test_config_rejects_unknown_field(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("prot: 8090\n", encoding="utf-8")
    with pytest.raises(ValueError, match="未知字段"):
        load_config(bad, root=tmp_path)


def test_config_rejects_out_of_range_port(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("port: 70000\n", encoding="utf-8")
    with pytest.raises(ValueError, match="port"):
        load_config(bad, root=tmp_path)


# --------------------------------------------------------------------------
# 服务骨架（health / directions / 骨架 501）
# --------------------------------------------------------------------------
def _config(tmp_path: Path) -> CalibConfig:
    """临时目录下的最小配置（不读仓库里的真实数据）。"""
    return CalibConfig(
        root=tmp_path,
        directions_dir=tmp_path / "directions",
        reports_dir=tmp_path / "reports",
        model_config=tmp_path / "qwen36_wsl.yaml",
        tokenizer=tmp_path / "tokenizer",
        engine_exe=tmp_path / "strata-q36",
    )


def test_healthz_and_directions_endpoints(tmp_path: Path) -> None:
    config = _config(tmp_path)
    app = create_app(config)
    registry = app.state.cx_calib.registry

    with TestClient(app) as client:
        health = client.get("/healthz").json()
        assert health == {
            "status": "ok",
            "active_direction": None,
            "directions_count": 0,
            "inference_url": "http://127.0.0.1:8088",
        }
        assert client.get("/v1/directions").json() == {
            "count": 0,
            "active": None,
            "directions": [],
        }
        assert client.get("/v1/directions/calm_v1").status_code == 404

        registry.register(_entry("calm_v1"))
        registry.set_active("calm_v1")
        health = client.get("/healthz").json()
        assert health["active_direction"] == "calm_v1"
        assert health["directions_count"] == 1

        listing = client.get("/v1/directions").json()
        assert listing["count"] == 1
        detail = client.get("/v1/directions/calm_v1").json()
        assert detail["metrics"]["tau_qsa"] == 4.67
        missing = client.get("/v1/directions/nope").json()
        assert missing["error"]["code"] == "direction_not_found"


def test_create_app_refuses_corrupt_registry(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.directions_dir.mkdir(parents=True, exist_ok=True)
    (config.directions_dir / REGISTRY_FILENAME).write_text("not json", encoding="utf-8")
    with pytest.raises(RegistryCorrupt):
        create_app(config)


def test_all_routes_wired(tmp_path: Path) -> None:
    """Task 2/3/4/5 接管后：端点不再是 501，错误按各自语义返回。"""
    app = create_app(_config(tmp_path))
    with TestClient(app) as client:
        assert client.post("/v1/jobs", json={}).status_code == 400
        assert client.get("/v1/jobs/job-1").status_code == 404
        assert client.get("/v1/directions/calm_v1/report").status_code == 404
        assert client.post("/v1/directions/calm_v1/activate").status_code in (404, 502)
        # 推理服务未启动：注入代理应回 502 inference_unavailable（不是 501）
        response = client.get("/v1/injection")
        assert response.status_code in (200, 502), response.text
        assert response.status_code != 501


def test_state_exposes_job_manager(tmp_path: Path) -> None:
    """Task 2 的注入点：`app.state.cx_calib.jobs` 已是 `JobManager`。"""
    from cx_calib.jobs import JobManager

    app = create_app(_config(tmp_path))
    state = app.state.cx_calib
    assert isinstance(state.jobs, JobManager)
    assert isinstance(state.registry, Registry)
    assert state.config.port == 8090
