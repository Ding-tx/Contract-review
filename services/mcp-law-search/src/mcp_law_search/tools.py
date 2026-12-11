"""MCP 工具注册（契约：contracts/mcp-law-search/mcp-law-search.tools.json）。

CR-01 阶段只注册与契约签名一致的占位工具，调用时返回 10010"功能未实现"
（与 REST 接口"契约已定义但未实现返回 10010"的约定一致，docs/02-工程规范.md §6）；
CR-13 至 CR-15 实现检索后替换为真实实现。
"""

from __future__ import annotations

from typing import Any

from adp_core.errors import AppError
from adp_mcp_kit.server import McpApp

NOT_IMPLEMENTED = 10010


def _not_implemented(tool: str) -> AppError:
    return AppError(NOT_IMPLEMENTED, f"{tool} 尚未实现（CR-15）")


def register_placeholder_tools(mcp: McpApp) -> None:
    """注册 4 个占位工具（参数与契约 inputSchema 一致）。"""

    @mcp.tool()
    async def search_law(
        query: str,
        top_k: int = 5,
        levels: list[str] | None = None,
        include_invalid: bool = False,
    ) -> dict[str, Any]:
        """在法规库中检索与问题相关的法律条文（占位）。"""
        raise _not_implemented("search_law")

    @mcp.tool()
    async def get_article(law_id: str, article_no: str) -> dict[str, Any]:
        """按法规 ID 和条号获取条文全文与效力信息（占位）。"""
        raise _not_implemented("get_article")

    @mcp.tool()
    async def check_validity(citations: list[dict[str, str]]) -> dict[str, Any]:
        """批量检查法规引用是否有效（占位）。"""
        raise _not_implemented("check_validity")

    @mcp.tool()
    async def list_sources(level: str | None = None) -> dict[str, Any]:
        """列出法规库收录的法规清单与版本批次（占位）。"""
        raise _not_implemented("list_sources")
