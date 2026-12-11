"""MCP Server 工厂（ADR-0003）：Streamable HTTP、Bearer 鉴权、审计、启动时校验工具 Schema。

用法::

    mcp = create_mcp_app("mcp-law-search", "contracts/mcp-law-search/mcp-law-search.tools.json",
                         tokens_env="MCPLAW_TOKENS")

    @mcp.tool()
    async def search_law(query: str, top_k: int = 5) -> dict: ...

    app = create_base_app("mcp-law-search", lifespan=lambda _: mcp.lifespan())
    app.mount("/", mcp)          # 放在其他路由之后；MCP 端点为 /mcp
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from adp_core.logging import get_logger
from adp_core.settings import env_value
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from adp_mcp_kit.audit import AuditMiddleware
from adp_mcp_kit.auth import BearerAuthMiddleware
from adp_mcp_kit.testing import diff_tool_schemas, implemented_tools, load_tools_schema

_log = get_logger(__name__)
MCP_PATH = "/mcp"


class ToolSchemaMismatchError(RuntimeError):
    """已注册工具与契约 Schema 不一致（strict=True 时启动失败）。"""


class McpApp:
    """可挂载到 FastAPI 的 MCP 应用；``server`` 为底层 ``MCPServer``，用于注册工具。"""

    def __init__(
        self,
        name: str,
        tools_schema_path: Path | str,
        *,
        strict: bool = True,
        tokens_env: str | None = None,
        tokens: Iterable[str] | None = None,
    ) -> None:
        """``tokens_env`` 为逗号分隔 token 的环境变量名；测试可直接传 ``tokens``。"""
        self.name = name
        self.strict = strict
        self.schema = load_tools_schema(Path(tools_schema_path))
        version = str(self.schema.get("server", {}).get("version", ""))
        self.server: MCPServer = MCPServer(
            name=name, version=version, middleware=[AuditMiddleware()]
        )
        self._static_tokens = frozenset(tokens) if tokens is not None else None
        self._tokens_env = tokens_env
        self._asgi: ASGIApp | None = None
        if self._static_tokens is None and not tokens_env:
            raise ValueError("必须提供 tokens_env 或 tokens（MCP 调用必须鉴权）")

    def tool(self, *args: Any, **kwargs: Any) -> Callable[[Any], Any]:
        """注册工具（同 ``MCPServer.tool``）。"""
        return self.server.tool(*args, **kwargs)

    def tokens(self) -> frozenset[str]:
        """允许的 token 集合（环境变量在首次调用时读取，修改后需重启服务）。"""
        if self._static_tokens is None:  # 首次使用时读取一次并缓存，避免每个请求读 .env
            raw = env_value(self._tokens_env or "")
            self._static_tokens = frozenset(t.strip() for t in raw.split(",") if t.strip())
        return self._static_tokens

    async def validate(self) -> list[str]:
        """比对已注册工具与契约；strict 时不一致抛 ``ToolSchemaMismatchError``，否则只告警。"""
        problems = diff_tool_schemas(await implemented_tools(self.server), self.schema)
        if problems and self.strict:
            raise ToolSchemaMismatchError(
                f"{self.name} 工具与契约不一致：\n" + "\n".join(f"  - {p}" for p in problems)
            )
        for problem in problems:
            _log.warning("mcp_tool_schema_mismatch", server=self.name, problem=problem)
        return problems

    def _app(self) -> ASGIApp:
        if self._asgi is None:
            inner = self.server.streamable_http_app(
                streamable_http_path=MCP_PATH,
                stateless_http=True,  # 无会话状态，便于多副本与负载均衡
                json_response=True,
                # 服务在内网，靠 Bearer token 鉴权；容器内 Host 头为服务名，关闭 DNS rebinding 校验
                transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
            )
            self._asgi = BearerAuthMiddleware(inner, self.tokens)
        return self._asgi

    @asynccontextmanager
    async def lifespan(self) -> AsyncIterator[None]:
        """启动时校验工具 Schema 并运行 Streamable HTTP 会话管理器；放进宿主 app 的 lifespan。"""
        await self.validate()
        self._app()
        async with self.server.session_manager.run():
            yield

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """ASGI 入口（lifespan 由宿主 app 通过 ``lifespan()`` 负责）。"""
        await self._app()(scope, receive, send)


def create_mcp_app(
    name: str,
    tools_schema_path: Path | str,
    strict: bool = True,
    *,
    tokens_env: str | None = None,
    tokens: Iterable[str] | None = None,
) -> McpApp:
    """创建 MCP 应用。``strict=False`` 仅用于服务骨架阶段（工具未全部实现），之后必须改回 True。"""
    return McpApp(name, tools_schema_path, strict=strict, tokens_env=tokens_env, tokens=tokens)
