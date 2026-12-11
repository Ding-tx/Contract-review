"""统一响应包络与全局异常处理（docs/02-工程规范.md §6）。"""

from __future__ import annotations

from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from adp_core.errors import (
    INTERNAL_ERROR,
    INVALID_ARGUMENT,
    NOT_FOUND,
    NOT_IMPLEMENTED,
    OK,
    PERMISSION_DENIED,
    RATE_LIMITED,
    UNAUTHENTICATED,
    AppError,
    error_spec,
)
from adp_core.logging import get_logger, get_trace_id

_log = get_logger(__name__)

_HTTP_TO_CODE = {
    401: UNAUTHENTICATED,
    403: PERMISSION_DENIED,
    404: NOT_FOUND,
    429: RATE_LIMITED,
    501: NOT_IMPLEMENTED,
}


def envelope(code: int = OK, message: str = "ok", data: Any = None) -> dict[str, Any]:
    """构造统一响应包络 ``{code, message, data, trace_id}``。"""
    return {"code": code, "message": message, "data": data, "trace_id": get_trace_id()}


def ok(data: Any = None) -> dict[str, Any]:
    """成功响应包络。"""
    return envelope(OK, "ok", data)


def error_response(code: int, message: str, http_status: int, data: Any = None) -> JSONResponse:
    """错误响应。"""
    return JSONResponse(status_code=http_status, content=envelope(code, message, data))


async def _app_error(_: Request, exc: Exception) -> JSONResponse:
    err = cast(AppError, exc)  # 由注册的异常类型保证
    return error_response(err.code, err.message, err.http_status, err.data)


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    errors = cast(RequestValidationError, exc).errors()
    fields = [".".join(str(p) for p in e.get("loc", ())) for e in errors]
    message = f"{error_spec(INVALID_ARGUMENT).message}：{', '.join(fields)}"
    return error_response(INVALID_ARGUMENT, message, 400)


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    http_exc = cast(StarletteHTTPException, exc)
    status = http_exc.status_code
    code = _HTTP_TO_CODE.get(status)
    if code is None:
        code = INVALID_ARGUMENT if status < 500 else INTERNAL_ERROR
    message = http_exc.detail if isinstance(http_exc.detail, str) else error_spec(code).message
    return error_response(code, message, status)


def unhandled_error_response(exc: BaseException) -> JSONResponse:
    """记录未知异常（带 trace_id 与堆栈，仅写日志）并返回不含堆栈的 500 包络。"""
    _log.error("unhandled_exception", exc_type=type(exc).__name__, exc_info=exc)
    return error_response(INTERNAL_ERROR, error_spec(INTERNAL_ERROR).message, 500)


async def _unhandled_error(_: Request, exc: Exception) -> JSONResponse:
    return unhandled_error_response(exc)


def install_exception_handlers(app: FastAPI) -> None:
    """注册全局异常处理器：业务异常、参数校验、HTTP 异常、未知异常。

    未知异常的处理器由 Starlette 放在最外层（TraceMiddleware 之外），只作兜底；
    ``create_base_app`` 另加 ``UnhandledErrorMiddleware`` 在 trace 上下文内处理。
    """
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _unhandled_error)
