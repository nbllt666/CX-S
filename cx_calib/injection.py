"""注入强度代理（标定服务 `/v1/injection` → 推理服务 `/v1/admin/steer/gain`）。

口径（Task 4）：
- 不做本地裁决：白名单、A10 复算、越界拒绝**全部在推理侧**完成，本模块只转发；
- `POST` 回 `{applied, a10_ratio, a10_skipped}`，`GET` 回推理侧当前 override 与生效值；
- 错误透传：推理侧 `422 {"error": {"code": ...}}` 原样带出（含 `a10_violation` /
  `field_not_allowed`），网络不可达则由路由层映射 `502 inference_unavailable`。
"""

from __future__ import annotations

from typing import Any, Mapping

from . import http_client
from .config import CalibConfig

#: 推理侧注入强度端点（GET 取当前值 / POST 调整）
GAIN_PATH = "/v1/admin/steer/gain"

#: 代理超时（秒）：推理侧要做一次 A10 离线复算，故比普通请求宽，但不超过 60s
PROXY_TIMEOUT_S = 60.0


async def get_injection(config: CalibConfig) -> dict[str, Any]:
    """读取推理服务当前生效的注入强度（`{override, applied}`）。"""
    return await http_client.aget_json(
        config.inference_base_url, GAIN_PATH, timeout_s=PROXY_TIMEOUT_S
    )


async def set_injection(config: CalibConfig, payload: Mapping[str, Any]) -> dict[str, Any]:
    """把调整请求透传给推理服务，返回 `{applied, a10_ratio, a10_skipped}` 三字段。

    Args:
        config: 标定服务配置（只用到 `inference_base_url`）。
        payload: 已由调用方读出的请求体（白名单校验在推理侧）。

    Returns:
        推理侧响应体；缺字段时补 `None`，保证三字段恒在。
    """
    body = await http_client.apost_json(
        config.inference_base_url, GAIN_PATH, payload, timeout_s=PROXY_TIMEOUT_S
    )
    return {
        "applied": body.get("applied"),
        "a10_ratio": body.get("a10_ratio"),
        "a10_skipped": body.get("a10_skipped"),
    }


__all__ = ["GAIN_PATH", "PROXY_TIMEOUT_S", "get_injection", "set_injection"]
