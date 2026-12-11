"""MCP 客户端：Bearer token、``_meta.trace_id`` 透传、超时（ADR-0003）。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any, cast

import httpx2
from adp_core.logging import get_logger, get_trace_id
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import RequestParamsMeta, TextContent

_log = get_logger(__name__)


class McpCallError(RuntimeError):
    """MCP 调用失败（连接、协议或工具返回 isError）。"""


class McpTimeoutError(McpCallError, TimeoutError):
    """MCP 调用超时。"""


class McpClient:
    """``await McpClient(url, token).call("search_law", {"query": "..."})`` 返回结构化结果。"""

    def __init__(
        self,
        url: str,
        token: str,
        timeout_s: float = 30.0,
        http_client_factory: Callable[[dict[str, str], float], httpx2.AsyncClient] | None = None,
    ) -> None:
        """``http_client_factory(headers, timeout)`` 供测试注入 ASGITransport。"""
        self.url = url
        self._token = token
        self.timeout_s = timeout_s
        self._factory = http_client_factory or (
            lambda headers, timeout: httpx2.AsyncClient(headers=headers, timeout=timeout)
        )

    async def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        """调用工具；优先返回 structuredContent，否则把文本内容按 JSON 解析。"""
        try:
            return await asyncio.wait_for(self._call(tool, args), timeout=self.timeout_s)
        except TimeoutError:
            _log.warning("mcp_call_timeout", tool=tool, timeout_s=self.timeout_s)
            raise McpTimeoutError(f"MCP 调用超时：{tool}") from None

    async def _call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._token}"}
        async with self._factory(headers, self.timeout_s) as http:
            transport = streamable_http_client(self.url, http_client=http)
            try:
                async with Client(transport, read_timeout_seconds=self.timeout_s) as client:
                    # RequestParamsMeta 允许额外键（PEP 728），mypy 尚不支持，故 cast
                    meta = cast(RequestParamsMeta, {"trace_id": get_trace_id()})
                    result = await client.call_tool(tool, args, meta=meta)
            except McpCallError:
                raise
            except Exception as exc:
                raise McpCallError(f"MCP 调用失败：{tool}（{type(exc).__name__}）") from exc
        texts = [c.text for c in result.content if isinstance(c, TextContent)]
        if result.is_error:
            raise McpCallError(f"MCP 工具返回错误：{tool}：{' '.join(texts)[:200]}")
        if result.structured_content is not None:
            return dict(result.structured_content)
        joined = "".join(texts)
        try:
            parsed = json.loads(joined)
        except json.JSONDecodeError:
            return {"text": joined}
        return parsed if isinstance(parsed, dict) else {"result": parsed}
