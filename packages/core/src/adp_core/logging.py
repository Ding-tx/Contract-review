"""结构化日志与 trace_id（docs/02-工程规范.md §5）。

- JSON 单行输出到 stdout，必带字段：``ts``、``level``、``service``、``trace_id``、``event``。
- 脱敏 processor 对 ``REDACT_KEYS`` 中的键做掩码（含嵌套 dict / list）。
- 异常只输出类型链与调用栈位置，不输出异常消息（消息里可能带 SQL 参数、模型输出或业务正文）。
- trace_id 保存在 contextvar 中，由 ``adp_core.fastapi.TraceMiddleware`` 在请求入口设置。
"""

from __future__ import annotations

import logging
import sys
import traceback
import uuid
from collections.abc import MutableMapping
from contextvars import ContextVar, Token
from typing import Any, TextIO, cast

import structlog
from structlog.typing import EventDict, WrappedLogger

REDACT_KEYS: frozenset[str] = frozenset(
    {"phone", "id_card", "content", "text", "password", "token", "sql_result"}
)
"""需要掩码的日志键（大小写不敏感）。"""

MASK = "***"

_trace_id: ContextVar[str] = ContextVar("adp_trace_id", default="")
_service_name: str = ""


def new_trace_id() -> str:
    """生成新的 trace_id（32 位十六进制）。"""
    return uuid.uuid4().hex


def get_trace_id() -> str:
    """返回当前上下文的 trace_id，未设置时为空串。"""
    return _trace_id.get()


def set_trace_id(trace_id: str) -> Token[str]:
    """设置当前上下文的 trace_id，返回可用于 ``reset_trace_id`` 的 token。"""
    return _trace_id.set(trace_id)


def reset_trace_id(token: Token[str]) -> None:
    """恢复 ``set_trace_id`` 之前的 trace_id。"""
    _trace_id.reset(token)


def _redact_value(value: Any) -> Any:
    if isinstance(value, MutableMapping):
        return {k: (MASK if _is_sensitive(k) else _redact_value(v)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_redact_value(v) for v in value]
    return value


def _is_sensitive(key: object) -> bool:
    return isinstance(key, str) and key.lower() in REDACT_KEYS


def redact_processor(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """把敏感键的值替换为 ``***``（``event`` 本身不做处理）。"""
    for key in list(event_dict):
        if key == "event":
            continue
        if _is_sensitive(key):
            event_dict[key] = MASK
        else:
            event_dict[key] = _redact_value(event_dict[key])
    return event_dict


def _exception_of(value: Any) -> BaseException | None:
    if isinstance(value, BaseException):
        return value
    if isinstance(value, tuple) and len(value) == 3 and isinstance(value[1], BaseException):
        return value[1]
    if value is True:
        return sys.exc_info()[1]
    return None


def format_exception_safe(exc: BaseException) -> str:
    """异常类型链 + 栈帧位置（文件:行 函数），不含异常消息与局部变量。"""
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        frames = traceback.extract_tb(current.__traceback__)
        where = " < ".join(f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno} {f.name}" for f in frames)
        cls = type(current)
        parts.append(f"{cls.__module__}.{cls.__qualname__}" + (f" at {where}" if where else ""))
        current = current.__cause__ or current.__context__
    return " <- caused by ".join(parts)


def safe_exc_info_processor(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    """替代 structlog 的 ``format_exc_info``：输出 ``exception`` 字段但不含异常消息。"""
    value = event_dict.pop("exc_info", None)
    exc = _exception_of(value)
    if exc is not None:
        event_dict["exception"] = format_exception_safe(exc)
    return event_dict


def _add_context(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    if "logger_name" in event_dict:
        event_dict.setdefault("logger", event_dict.pop("logger_name"))
    event_dict.setdefault("service", _service_name)
    event_dict.setdefault("trace_id", get_trace_id())
    return event_dict


def configure_logging(service: str, level: str = "INFO", stream: TextIO | None = None) -> None:
    """进程启动时调用一次：配置 structlog 输出 JSON 单行日志。"""
    global _service_name
    _service_name = service
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
            _add_context,
            safe_exc_info_processor,
            redact_processor,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(file=stream or sys.stdout),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """获取 logger；``name`` 通常传 ``__name__``，输出为 ``logger`` 字段。"""
    # 必须把 name 作为 initial_values 传给 get_logger（保持惰性代理）；若在这里 .bind()，
    # 模块导入时就会按当时的默认配置生成 logger，之后的 configure_logging 对它不生效。
    # 键名不能直接用 logger（与 structlog.wrap_logger 的参数冲突），由 _add_context 改名输出。
    logger = structlog.get_logger(logger_name=name) if name else structlog.get_logger()
    return cast(structlog.stdlib.BoundLogger, logger)
