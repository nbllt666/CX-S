"""`cx_serve/affect_config.py` 与 `_compile` 错误码透传单测。

覆盖：
- `load_affect_config` 缺失 / 合法（schema default 补全、跳过无 default 键）/ 非法（JSON/schema/非对象）；
- 环境变量 `CX_AFFECT_CONFIG` 覆盖路径；
- `probability_sum_tolerance` 从配置或 public schema default 读取（不硬编码副本）；
- 显式键映射口径（空对象不放宽 knob 默认；`visual_latent_retention_h` 不开启隐私授权闸）；
- `_build_affect_services` 消费映射键；
- `PrecheckService._compile` 缺编译器时保持 409 `a10_unavailable`（不被改写为 422）。

运行：`python -m pytest -q tests/test_cx_serve_affect_config.py`
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from cx_serve import affect, affect_config
from cx_serve.app import _build_affect_services, _map_affect_file_config

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "public" / "config_template" / "motivation_v2_config.schema.json"


def _write(tmp_path: Path, payload: Any, name: str = "motivation_v2_config.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _schema_defaults() -> dict[str, Any]:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return {
        key: spec["default"]
        for key, spec in (schema.get("properties") or {}).items()
        if isinstance(spec, dict) and "default" in spec and spec["default"] is not None
    }


def test_missing_file_returns_empty(tmp_path: Path) -> None:
    """文件缺失：返回 {} 与空显式键集合（不阻断启动）。"""
    missing = tmp_path / "absent.json"
    assert affect_config.load_affect_config(missing) == {}
    config, explicit = affect_config.load_affect_config_explicit(missing)
    assert config == {} and explicit == frozenset()


def test_valid_file_is_validated_and_default_filled(tmp_path: Path) -> None:
    """合法文件：schema default 补全缺失字段；显式键集合只含文件里出现的键。"""
    path = _write(tmp_path, {"cx_agent_mapping": {"agent-1": 11}})
    config, explicit = affect_config.load_affect_config_explicit(path)
    assert explicit == frozenset({"cx_agent_mapping"})
    assert config["cx_agent_mapping"] == {"agent-1": 11}
    defaults = _schema_defaults()
    for key, value in defaults.items():
        if key in explicit:
            continue
        assert config.get(key) == value
    # 无 default 的键不补（避免臆造 null 值进入下游）
    for key in ("enabled_ref", "auto_start_ref"):
        if key not in defaults:
            assert key not in config


def test_invalid_configs_raise_affect_config_error(tmp_path: Path) -> None:
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not-json", encoding="utf-8")
    with pytest.raises(affect_config.AffectConfigError):
        affect_config.load_affect_config(bad_json)

    not_object = _write(tmp_path, ["not", "object"], "list.json")
    with pytest.raises(affect_config.AffectConfigError):
        affect_config.load_affect_config(not_object)

    bad_type = _write(tmp_path, {"intent_ttl_s": "fast"}, "type.json")
    with pytest.raises(affect_config.AffectConfigError):
        affect_config.load_affect_config(bad_type)


def test_env_var_overrides_default_path(tmp_path: Path, monkeypatch) -> None:
    path = _write(tmp_path, {"intent_ttl_s": 12.5}, "env.json")
    monkeypatch.setenv(affect_config.ENV_VAR, str(path))
    config = affect_config.load_affect_config()
    assert config["intent_ttl_s"] == 12.5


def test_probability_sum_tolerance_source(tmp_path: Path) -> None:
    """容差：配置值优先；缺省来自 public schema default（不是实现硬编码）。"""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    expected_default = schema["properties"]["probability_sum_tolerance"]["default"]
    assert affect_config.probability_sum_tolerance() == pytest.approx(float(expected_default))
    cfg_path = _write(tmp_path, {})
    filled = affect_config.load_affect_config(cfg_path)
    assert affect_config.probability_sum_tolerance(filled) == pytest.approx(float(expected_default))
    assert affect_config.probability_sum_tolerance({"probability_sum_tolerance": 2.5e-4}) == pytest.approx(2.5e-4)


def test_explicit_only_mapping_does_not_relax_knob_or_enable_privacy(tmp_path: Path) -> None:
    """空对象文件不映射任何键；仅凭留存时长不开启 visual_latent_enabled。"""
    empty = affect_config.load_affect_config(_write(tmp_path, {}, "empty.json"))
    assert _map_affect_file_config(empty, frozenset()) == {}

    filled = affect_config.load_affect_config(
        _write(tmp_path, {"visual_latent_retention_h": 12}, "ret.json")
    )
    mapped = _map_affect_file_config(filled, frozenset({"visual_latent_retention_h"}))
    assert mapped == {"retention": {"visual_latent_ttl_s": 12 * 3600.0}}
    assert "visual_latent_enabled" not in mapped["retention"]
    services = affect.build_services(config=mapped)
    policy = services.deletions.retention.policy
    assert policy.visual_latent_enabled is False
    assert policy.visual_latent_ttl_s == pytest.approx(12 * 3600.0)


def test_build_affect_services_consumes_explicit_file_keys(tmp_path: Path, monkeypatch, qwen36) -> None:
    """`_build_affect_services` 读取配置文件显式键并传给 build_services。"""
    path = _write(
        tmp_path,
        {
            "cx_agent_mapping": {"agent-x": 3},
            "intent_ttl_s": 20.0,
            "decision_join_budget_ms": 100,
            "intent_max_delta_per_min": 0.15,
            "request_cache_ttl_s": 60.0,
            "visual_latent_retention_h": 6,
        },
        "affect.json",
    )
    monkeypatch.setenv(affect_config.ENV_VAR, str(path))
    runtime = SimpleNamespace(backend=SimpleNamespace(name="strata_q36"))
    services = _build_affect_services(SimpleNamespace(), runtime, qwen36)
    assert services.agents.resolve("agent-x") == 3
    assert services.precheck.config["intent_ttl_s"] == 20.0
    assert services.precheck.config["knob"] == {"max_delta_per_min": 0.15}
    assert services.capabilities_config["join_budget_ms"] == 100
    policy = services.deletions.retention.policy
    assert policy.request_cache_ttl_s == 60.0
    assert policy.visual_latent_ttl_s == pytest.approx(6 * 3600.0)
    assert policy.visual_latent_enabled is False

    # 空对象文件：不映射显式键 → 不把 DEFAULT_KNOB_POLICY 的保守噪声上限改写
    empty = _write(tmp_path, {}, "empty2.json")
    monkeypatch.setenv(affect_config.ENV_VAR, str(empty))
    services2 = _build_affect_services(SimpleNamespace(), runtime, qwen36)
    assert services2.precheck.config["knob"] == {}


def test_compile_keeps_service_error_status_409() -> None:
    """缺编译器时 `_compile` 直接透传 409 `a10_unavailable`（不改写为 422）。"""
    services = affect.build_services(config={})
    with pytest.raises(affect.ServiceError) as excinfo:
        services.precheck._compile(object())
    assert excinfo.value.code == "a10_unavailable"
    assert excinfo.value.status == 409
