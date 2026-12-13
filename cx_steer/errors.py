"""契约层异常。"""

from __future__ import annotations


class ContractError(Exception):
    """请求 / 数据契约违约。status 用于 HTTP 映射（400/422/404）。"""

    def __init__(self, message: str, status: int = 400, code: str = "contract_error"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


class CompatMismatch(ContractError):
    """compat.json 不匹配：拒绝加载 steer 并降级恒等（禁止静默兼容）。"""

    def __init__(self, message: str):
        super().__init__(message, status=409, code="compat_mismatch")


class FailFast(ContractError):
    """离线标定 / 回放入口校验失败，直接终止，不得静默构造。"""

    def __init__(self, message: str):
        super().__init__(message, status=422, code="fail_fast")
