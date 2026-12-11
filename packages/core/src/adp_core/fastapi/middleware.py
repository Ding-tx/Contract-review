"""请求级中间件：读取或生成 ``X-Trace-Id``（docs/02-工程规范.md §5）。"""

from __future__ import annotations

import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from adp_core.logging import new_trace_id, reset_trace_id, set_trace_id

TRACE_HEADER = "X-Trace-Id"
_VALID_TRACE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class TraceMiddleware:
    """纯 ASGI 中间件：透传合法的 ``X-Trace-Id``，否则生成新的；并写回响应头。"""

    def __init__(self, app: ASGIApp) -> None:
        """包装下游 ASGI 应用。"""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """处理一次 ASGI 调用。"""
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        incoming = ""
        for key, value in scope.get("headers", []):
            if key.decode("latin-1").lower() == TRACE_HEADER.lower():
                incoming = value.decode("latin-1").strip()
                break
        trace_id = incoming if _VALID_TRACE_ID.match(incoming) else new_trace_id()
        scope.setdefault("state", {})["trace_id"] = trace_id

        async def send_with_trace(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((TRACE_HEADER.lower().encode(), trace_id.encode()))
                message["headers"] = headers
            await send(message)

        token = set_trace_id(trace_id)
        try:
            await self.app(scope, receive, send_with_trace)
        finally:
            reset_trace_id(token)
