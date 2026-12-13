"""CX-S 公共接口契约：`cx_steer.profiles`。

版本 1.0.0；零实现。签名须与实现一致（由 tools/check_public_contracts.py 自动核对）。
"""

from __future__ import annotations

from cx_steer.types import ModelProfile

def get_profile(key_or_tag: str) -> ModelProfile: ...
def resolve_profile(model_id_or_tag: str) -> ModelProfile | None: ...
def list_profiles() -> list[ModelProfile]: ...
