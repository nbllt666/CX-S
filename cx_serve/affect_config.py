"""CX-S 独占配置装载（`public/config_template/motivation_v2_config.schema.json`）。

口径：
- 默认读取 `configs/motivation_v2_config.json`；可用参数或环境变量 `CX_AFFECT_CONFIG` 覆盖；
- 文件缺失：返回 `{}`（不阻断启动，保持既有空配置行为）；
- 文件存在：按 public 契约校验，并按 schema `default` 补全缺失字段（rules-3 §3.2 auto_fill；
  无 `default` 或 `default=None` 的键跳过）；
- 非法 JSON / schema 不符：抛 `AffectConfigError`（启动失败，fail-closed）；
- `probability_sum_tolerance(config)`：配置值优先，否则从 schema `default`/`const` 读取，
  实现与测试不得硬编码独立副本（public config 契约要求）。
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = ROOT / "configs" / "motivation_v2_config.json"
SCHEMA_PATH = ROOT / "public" / "config_template" / "motivation_v2_config.schema.json"
ENV_VAR = "CX_AFFECT_CONFIG"


class AffectConfigError(ValueError):
    """affect 配置文件缺失以外的装载错误（非法 JSON / schema 不符）。"""


def _schema() -> dict[str, Any]:
    try:
        return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover - 契约文件缺失属部署损坏
        raise AffectConfigError(f"无法读取配置契约 {SCHEMA_PATH}: {exc}") from exc


def resolve_config_path(path: str | os.PathLike[str] | None = None) -> Path:
    if path is not None:
        return Path(path)
    env = os.environ.get(ENV_VAR)
    if env:
        return Path(env)
    return DEFAULT_CONFIG_PATH


def load_affect_config_explicit(
    path: str | os.PathLike[str] | None = None,
) -> tuple[dict[str, Any], frozenset[str]]:
    """返回 (按 schema default 补全后的配置, 文件里显式出现的键集合)。

    文件缺失返回 `({}, frozenset())`；非法抛 `AffectConfigError`。
    """
    target = resolve_config_path(path)
    if not target.exists():
        return {}, frozenset()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except Exception as exc:
        raise AffectConfigError(f"affect 配置不是合法 JSON（{target}）: {exc}") from exc
    if not isinstance(raw, dict):
        raise AffectConfigError(f"affect 配置必须是 JSON object（{target}）")
    schema = _schema()
    try:
        import jsonschema

        jsonschema.Draft7Validator(schema).validate(raw)
    except ImportError as exc:  # pragma: no cover - 运行环境已带 jsonschema
        raise AffectConfigError(f"缺少 jsonschema 依赖，无法校验 affect 配置: {exc}") from exc
    except Exception as exc:
        raise AffectConfigError(f"affect 配置不符合 public 契约（{target}）: {exc}") from exc
    filled = copy.deepcopy(raw)
    for key, spec in (schema.get("properties") or {}).items():
        if key in filled or not isinstance(spec, Mapping):
            continue
        if "default" in spec and spec.get("default") is not None:
            filled[key] = copy.deepcopy(spec["default"])
    return filled, frozenset(raw.keys())


def load_affect_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """返回补全后的配置；文件缺失返回 `{}`。"""
    config, _ = load_affect_config_explicit(path)
    return config


def probability_sum_tolerance(config: Mapping[str, Any] | None = None) -> float:
    """概率归一化容差：配置值优先，否则读 public 契约 schema 的 default/const。"""
    if isinstance(config, Mapping):
        value = config.get("probability_sum_tolerance")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    schema = _schema()
    spec = (schema.get("properties") or {}).get("probability_sum_tolerance") or {}
    if isinstance(spec, Mapping):
        for key in ("const", "default"):
            value = spec.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
    raise AffectConfigError("public 契约缺少 probability_sum_tolerance 的 const/default")
