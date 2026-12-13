"""`cx_calib` 激活与回滚（Task 3）：`activate()` + `POST /v1/directions/{id}/activate`。

覆盖（全部 monkeypatch `cx_calib.http_client`，不连推理服务、不起引擎）：
- 成功：yaml 的 `--steer-vectors` 改写为方向目录、`active` 切过去、备份 `.active_prev.json` 留痕
- reload 失败：yaml 恢复原样、`active` 不变、`ActivateError.rolled_back=True`（并再 reload 一次旧目录）
- compat 不匹配：同样回滚（`error.code=compat_mismatch`）
- 产物不齐：直接拒绝，且**不写任何文件**（含备份）
- 路由层：成功 200 / 失败 502 `{error, rolled_back:true, detail}`
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from cx_calib import activate as activate_module
from cx_calib import http_client
from cx_calib.activate import ARTIFACT_FILES, PREV_BACKUP_NAME, ActivateError, activate
from cx_calib.app import create_app
from cx_calib.config import CalibConfig
from cx_calib.registry import Registry

COMPAT_SHA = "c" * 64

MODEL_YAML = """\
# 测试用模型档（含注释，验证行级改写不冲掉注释）
name: qwen36_wsl
tag: qwen3.6:35a3b
exe: C:\\Windows\\System32\\wsl.exe
args:
  - -d
  - Ubuntu-24.04
  - --steer-vectors
  - data/generated/calib_qwen36/steer_vectors.json
  - --serve
env: {}
context_length: 2048
"""

OLD_STEER = "data/generated/calib_qwen36/steer_vectors.json"


# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------
def make_env(tmp_path: Path, *, artifacts: bool = True) -> SimpleNamespace:
    """最小标定环境：临时配置 + 注册表（`old_v1` 已激活）+ `new_v1` 产物目录。"""
    directions = tmp_path / "directions"
    directions.mkdir(parents=True, exist_ok=True)
    model_config = tmp_path / "qwen36_wsl.yaml"
    model_config.write_text(MODEL_YAML, encoding="utf-8")

    new_dir = directions / "new_v1"
    new_dir.mkdir()
    if artifacts:
        for name in ARTIFACT_FILES:
            payload = {"sha256": COMPAT_SHA} if name == "compat.json" else {}
            (new_dir / name).write_text(json.dumps(payload), encoding="utf-8")

    old_dir = directions / "old_v1"
    old_dir.mkdir()
    for name in ARTIFACT_FILES:
        (old_dir / name).write_text("{}", encoding="utf-8")

    config = CalibConfig(
        root=tmp_path,
        directions_dir=directions,
        reports_dir=tmp_path / "reports",
        model_config=model_config,
        tokenizer=tmp_path / "tokenizer",
        engine_exe=tmp_path / "strata-q36",
        inference_base_url="http://127.0.0.1:8088",
    )
    registry = Registry.in_directions_dir(directions)
    registry.register({"id": "old_v1", "name": "旧方向", "compat_sha256": COMPAT_SHA})
    registry.register({"id": "new_v1", "name": "新方向"})
    registry.set_active("old_v1")
    return SimpleNamespace(
        config=config,
        registry=registry,
        model_config=model_config,
        directions=directions,
        original_text=MODEL_YAML,
    )


def patch_http(monkeypatch, *, post=None, get=None) -> list[dict]:
    """替换 http_client 的同步入口，返回记录到的调用（路径 + 体）。"""
    calls: list[dict] = []

    def fake_post(base_url, path, payload, *, timeout_s=60.0):
        calls.append({"method": "POST", "path": path, "payload": dict(payload)})
        if post is not None:
            return post(base_url, path, payload, timeout_s=timeout_s)
        return {"ok": True, "reloaded": True}

    def fake_get(base_url, path, *, timeout_s=60.0):
        calls.append({"method": "GET", "path": path, "payload": None})
        if get is not None:
            return get(base_url, path, timeout_s=timeout_s)
        return {"status": "ok", "compat_sha256": COMPAT_SHA}

    monkeypatch.setattr(http_client, "post_json", fake_post)
    monkeypatch.setattr(http_client, "get_json", fake_get)
    return calls


# ---------------------------------------------------------------------------
# activate()
# ---------------------------------------------------------------------------
def test_activate_success_rewrites_yaml_and_switches_active(tmp_path, monkeypatch):
    env = make_env(tmp_path)
    calls = patch_http(monkeypatch)

    result = activate(env.config, env.registry, "new_v1")

    assert result == {
        "activated": "new_v1",
        "compat_sha256": COMPAT_SHA,
        "rolled_back": False,
    }
    text = env.model_config.read_text(encoding="utf-8")
    assert "directions/new_v1/steer_vectors.json" in text
    assert OLD_STEER not in text
    assert "# 测试用模型档" in text                     # 注释未被 yaml 重整冲掉
    assert text.endswith("context_length: 2048\n")
    assert env.registry.active() == "new_v1"

    backup = json.loads((env.directions / PREV_BACKUP_NAME).read_text(encoding="utf-8"))
    assert backup["previous_active"] == "old_v1"
    assert backup["previous_steer_vectors"] == OLD_STEER
    assert backup["target"] == "new_v1"

    reload_calls = [c for c in calls if c["path"] == "/v1/admin/steer/reload"]
    assert len(reload_calls) == 1
    assert reload_calls[0]["payload"]["restart"] is True
    assert reload_calls[0]["payload"]["steer_dir"].endswith("new_v1")
    assert [c["path"] for c in calls if c["method"] == "GET"] == ["/healthz"]


def test_activate_reload_failure_rolls_back(tmp_path, monkeypatch):
    env = make_env(tmp_path)

    def boom(base_url, path, payload, *, timeout_s=60.0):
        raise http_client.HttpError("推理服务 502", status=502, payload={"error": {"code": "x"}})

    calls = patch_http(monkeypatch, post=boom)

    with pytest.raises(ActivateError) as excinfo:
        activate(env.config, env.registry, "new_v1")

    error = excinfo.value
    assert error.rolled_back is True
    assert env.model_config.read_text(encoding="utf-8") == env.original_text   # yaml 已恢复
    assert env.registry.active() == "old_v1"                                    # active 未变

    reload_calls = [c for c in calls if c["path"] == "/v1/admin/steer/reload"]
    assert len(reload_calls) == 2                                               # 先新目录，再回滚 reload
    assert reload_calls[0]["payload"]["steer_dir"].endswith("new_v1")
    assert reload_calls[1]["payload"]["steer_dir"].endswith("old_v1")


def test_activate_compat_mismatch_rolls_back(tmp_path, monkeypatch):
    env = make_env(tmp_path)
    patch_http(
        monkeypatch,
        get=lambda base_url, path, *, timeout_s=60.0: {"compat_sha256": "deadbeef"},
    )

    with pytest.raises(ActivateError) as excinfo:
        activate(env.config, env.registry, "new_v1")

    error = excinfo.value
    assert error.code == "compat_mismatch"
    assert error.rolled_back is True
    assert env.model_config.read_text(encoding="utf-8") == env.original_text
    assert env.registry.active() == "old_v1"
    assert "deadbeef" in str(error)


def test_activate_missing_artifacts_touches_nothing(tmp_path, monkeypatch):
    env = make_env(tmp_path, artifacts=False)
    calls = patch_http(monkeypatch)

    with pytest.raises(ActivateError) as excinfo:
        activate(env.config, env.registry, "new_v1")

    error = excinfo.value
    assert error.code == "artifacts_missing"
    assert error.rolled_back is False                 # 尚未改动任何文件，无需回滚
    assert error.detail["missing"]
    assert env.model_config.read_text(encoding="utf-8") == env.original_text
    assert not (env.directions / PREV_BACKUP_NAME).exists()
    assert calls == []


def test_activate_unknown_direction_is_rejected(tmp_path, monkeypatch):
    env = make_env(tmp_path)
    patch_http(monkeypatch)
    # 目录存在但未注册：从注册表里抹掉 new_v1
    document = env.registry.load()
    document["directions"] = [row for row in document["directions"] if row["id"] != "new_v1"]
    env.registry.save(document)

    with pytest.raises(ActivateError) as excinfo:
        activate(env.config, env.registry, "new_v1")

    assert excinfo.value.code == "direction_not_found"
    assert env.model_config.read_text(encoding="utf-8") == env.original_text


# ---------------------------------------------------------------------------
# 路由层
# ---------------------------------------------------------------------------
def test_router_activate_returns_200(tmp_path, monkeypatch):
    env = make_env(tmp_path)
    patch_http(monkeypatch)
    app = create_app(env.config)

    with TestClient(app) as client:
        response = client.post("/v1/directions/new_v1/activate")

    assert response.status_code == 200
    assert response.json() == {
        "activated": "new_v1",
        "compat_sha256": COMPAT_SHA,
        "rolled_back": False,
    }
    assert env.registry.active() == "new_v1"


def test_router_activate_failure_returns_502(tmp_path, monkeypatch):
    env = make_env(tmp_path)

    def boom(base_url, path, payload, *, timeout_s=60.0):
        raise http_client.HttpError("推理服务不可达")

    patch_http(monkeypatch, post=boom)
    app = create_app(env.config)

    with TestClient(app) as client:
        response = client.post("/v1/directions/new_v1/activate")

    assert response.status_code == 502
    body = response.json()
    assert body["error"]["code"] == "activate_failed"
    assert body["rolled_back"] is True
    assert body["detail"]["target"] == "new_v1"
    assert env.registry.active() == "old_v1"


def test_router_activate_missing_artifacts_returns_502(tmp_path, monkeypatch):
    env = make_env(tmp_path, artifacts=False)
    patch_http(monkeypatch)
    app = create_app(env.config)

    with TestClient(app) as client:
        response = client.post("/v1/directions/new_v1/activate")

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "artifacts_missing"
    assert response.json()["rolled_back"] is False


def test_artifact_list_matches_spec():
    """产物清单与 spec 的 8 件一致（pairs/calib/axes/compat/steer_vectors/presets/report/manifest）。"""
    assert ARTIFACT_FILES == (
        "pairs.json",
        "calib.json",
        "axes.json",
        "compat.json",
        "steer_vectors.json",
        "presets.json",
        "report.json",
        "manifest.json",
    )
    assert activate_module.PREV_BACKUP_NAME == ".active_prev.json"


# ---------------------------------------------------------------------------
# 注入强度代理（Task 4 标定侧）
# ---------------------------------------------------------------------------
def test_injection_proxy_forwards_and_returns_three_fields(tmp_path, monkeypatch):
    env = make_env(tmp_path)
    captured: dict = {}

    async def fake_post(base_url, path, payload, *, timeout_s=60.0):
        captured.update({"path": path, "payload": dict(payload), "timeout": timeout_s})
        return {
            "applied": {"kappa": 1.0},
            "a10_ratio": 0.02,
            "a10_skipped": False,
            "ignored": "多余字段",
        }

    async def fake_get(base_url, path, *, timeout_s=60.0):
        return {"override": {"kappa": 1.0}, "applied": {"kappa": 1.0}}

    monkeypatch.setattr(http_client, "apost_json", fake_post)
    monkeypatch.setattr(http_client, "aget_json", fake_get)
    app = create_app(env.config)

    with TestClient(app) as client:
        posted = client.post("/v1/injection", json={"kappa": 1.0})
        fetched = client.get("/v1/injection")

    assert posted.status_code == 200
    assert posted.json() == {
        "applied": {"kappa": 1.0},
        "a10_ratio": 0.02,
        "a10_skipped": False,
    }
    assert captured["path"] == "/v1/admin/steer/gain"
    assert captured["payload"] == {"kappa": 1.0}
    assert captured["timeout"] == pytest.approx(60.0)
    assert fetched.status_code == 200
    assert fetched.json()["override"] == {"kappa": 1.0}


def test_injection_proxy_passes_422_through(tmp_path, monkeypatch):
    env = make_env(tmp_path)

    async def fake_post(base_url, path, payload, *, timeout_s=60.0):
        raise http_client.HttpError(
            "A10 越界",
            status=422,
            payload={"error": {"code": "a10_violation", "message": "ratio 0.9 > ε"}},
        )

    monkeypatch.setattr(http_client, "apost_json", fake_post)
    app = create_app(env.config)

    with TestClient(app) as client:
        response = client.post("/v1/injection", json={"alpha_norm": 0.5})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "a10_violation"


def test_injection_proxy_unreachable_is_502(tmp_path, monkeypatch):
    env = make_env(tmp_path)

    async def fake_get(base_url, path, *, timeout_s=60.0):
        raise http_client.HttpError("连不上")

    monkeypatch.setattr(http_client, "aget_json", fake_get)
    app = create_app(env.config)

    with TestClient(app) as client:
        response = client.get("/v1/injection")

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "inference_unavailable"
