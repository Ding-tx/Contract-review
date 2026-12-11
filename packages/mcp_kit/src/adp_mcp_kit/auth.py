"""MCP Server 的静态 Bearer Token 鉴权（ADR-0003：每个调用方一个 token）。"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Callable, Iterable

from starlette.types import ASGIApp, Receive, Scope, Send

CALLER_SCOPE_KEY = "adp_mcp_caller"


def caller_id(token: str) -> str:
    """由 token 推导出不可逆的调用方标识（审计日志用，不记录 token 本身）。"""
    return "caller-" + hashlib.sha256(token.encode()).hexdigest()[:8]


def bearer_token(headers: Iterable[tuple[bytes, bytes]]) -> str:
    """从 ASGI headers 取 Bearer token，没有返回空串。"""
    for key, value in headers:
        if key.lower() == b"authorization":
            scheme, _, token = value.decode("latin-1").partition(" ")
            return token.strip() if scheme.lower() == "bearer" else ""
    return ""


def token_allowed(token: str, tokens: Iterable[str]) -> bool:
    """常量时间比较。"""
    return bool(token) and any(hmac.compare_digest(token.encode(), t.encode()) for t in tokens)


class BearerAuthMiddleware:
    """纯 ASGI 中间件：HTTP 请求必须带有效 Bearer token，否则 401。"""

    def __init__(self, app: ASGIApp, tokens: Callable[[], frozenset[str]]) -> None:
        """``tokens`` 每次请求调用，便于测试与热更新。"""
        self.app = app
        self.tokens = tokens

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """校验后转发。"""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token = bearer_token(scope.get("headers", []))
        if not token_allowed(token, self.tokens()):
            body = json.dumps({"error": "unauthorized"}).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"www-authenticate", b"Bearer"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        scope.setdefault("state", {})[CALLER_SCOPE_KEY] = caller_id(token)
        await self.app(scope, receive, send)
