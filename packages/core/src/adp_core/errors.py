"""错误码与业务异常（docs/02-工程规范.md §6）。

通用码（1xxxx）与模型 / 网关码（2xxxx）在此定义；服务的业务码（3xxxx-5xxxx）
在服务启动时用 ``register_error_codes`` 注册，之后 ``AppError(30001)`` 即可得到默认
HTTP 状态与提示语。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

OK = 0
INTERNAL_ERROR = 10000
"""未知异常 / 依赖不可用。工程规范 §6 未定义，见 PROGRESS SK-06 待人工确认项。"""
INVALID_ARGUMENT = 10001
UNAUTHENTICATED = 10002
PERMISSION_DENIED = 10003
NOT_FOUND = 10004
STATE_CONFLICT = 10005
RATE_LIMITED = 10009
NOT_IMPLEMENTED = 10010
LLM_TIMEOUT = 20001
LLM_PARSE_FAILED = 20002
LLM_CONTEXT_TOO_LONG = 20003
LLM_UNAVAILABLE = 20004


class ErrorSpec(NamedTuple):
    """错误码的默认 HTTP 状态与提示语。"""

    http_status: int
    message: str


_REGISTRY: dict[int, ErrorSpec] = {
    INTERNAL_ERROR: ErrorSpec(500, "服务内部错误"),
    INVALID_ARGUMENT: ErrorSpec(400, "参数错误"),
    UNAUTHENTICATED: ErrorSpec(401, "未认证"),
    PERMISSION_DENIED: ErrorSpec(403, "无权限"),
    NOT_FOUND: ErrorSpec(404, "资源不存在"),
    STATE_CONFLICT: ErrorSpec(409, "状态冲突"),
    RATE_LIMITED: ErrorSpec(429, "请求过于频繁"),
    NOT_IMPLEMENTED: ErrorSpec(501, "功能未实现"),
    LLM_TIMEOUT: ErrorSpec(504, "模型超时"),
    LLM_PARSE_FAILED: ErrorSpec(502, "模型输出解析失败"),
    LLM_CONTEXT_TOO_LONG: ErrorSpec(400, "上下文超长"),
    LLM_UNAVAILABLE: ErrorSpec(503, "模型服务不可用"),
}


def register_error_codes(codes: Mapping[int, tuple[int, str]]) -> None:
    """注册业务错误码：``{30001: (400, "文件格式不支持"), ...}``；与已有定义冲突时报错。"""
    for code, (status, message) in codes.items():
        spec = ErrorSpec(status, message)
        existing = _REGISTRY.get(code)
        if existing is not None and existing != spec:
            raise ValueError(f"错误码 {code} 已定义为 {existing}，不能改为 {spec}")
        _REGISTRY[code] = spec


def error_spec(code: int) -> ErrorSpec:
    """查询错误码定义；未注册的码按 500 处理。"""
    return _REGISTRY.get(code, ErrorSpec(500, "未定义的错误"))


class AppError(Exception):
    """业务异常基类：全局处理器把它转换为统一响应包络。"""

    def __init__(
        self,
        code: int,
        message: str | None = None,
        http_status: int | None = None,
        data: Any = None,
    ) -> None:
        """``message`` / ``http_status`` 缺省时取错误码的注册值。"""
        spec = error_spec(code)
        self.code = code
        self.message = message or spec.message
        self.http_status = http_status or spec.http_status
        self.data = data
        super().__init__(f"[{code}] {self.message}")
