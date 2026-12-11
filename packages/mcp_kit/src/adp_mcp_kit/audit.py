"""MCP 工具调用审计（ADR-0003：调用方、工具、耗时、成败，不记参数原文）与 trace_id 透传。"""

from __future__ import annotations

import time
from typing import Any

from adp_core.logging import get_logger, new_trace_id, reset_trace_id, set_trace_id
from mcp.server.context import CallNext, HandlerResult, ServerRequestContext

from adp_mcp_kit.auth import CALLER_SCOPE_KEY, caller_id

_log = get_logger("adp_mcp_kit.audit")


def _caller(ctx: ServerRequestContext[Any, Any]) -> str:
    """调用方标识：优先取 BearerAuthMiddleware 写入的值，否则按 Authorization 头推导。"""
    request = ctx.request
    scope = getattr(request, "scope", None)
    if isinstance(scope, dict):
        caller = scope.get("state", {}).get(CALLER_SCOPE_KEY)
        if caller:
            return str(caller)
    headers = getattr(request, "headers", None) or {}
    auth = str(headers.get("authorization", ""))
    scheme, _, token = auth.partition(" ")
    return caller_id(token.strip()) if scheme.lower() == "bearer" and token.strip() else "local"


def _is_error(result: HandlerResult) -> bool:
    if isinstance(result, dict):
        return bool(result.get("isError"))
    return bool(getattr(result, "is_error", False))


class AuditMiddleware:
    """``ServerMiddleware``：对 ``tools/call`` 记审计日志。

    同时把请求 ``_meta.trace_id`` 设为当前 trace（缺失时生成新的）。
    """

    async def __call__(
        self, ctx: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        """包装一次请求。"""
        if ctx.method != "tools/call":
            return await call_next(ctx)
        params: dict[str, Any] = dict(ctx.params or {})
        meta = params.get("_meta") or {}
        trace_id = str(meta.get("trace_id") or "") or new_trace_id()
        token = set_trace_id(trace_id)
        started = time.perf_counter()
        tool = str(params.get("name", ""))
        ok = False
        error_type: str | None = None
        try:
            result = await call_next(ctx)
            ok = not _is_error(result)
            if not ok:
                error_type = "tool_error"
            return result
        except Exception as exc:
            error_type = type(exc).__name__
            raise
        finally:
            _log.info(
                "mcp_tool_call",
                caller=_caller(ctx),
                tool=tool,
                ok=ok,
                error_type=error_type,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
            reset_trace_id(token)
