"""MCP 工具注册（契约：contracts/mcp-law-search/mcp-law-search.tools.json）。

参数名、类型、默认值与契约 inputSchema 一致（启动时 strict 校验）；业务实现见 ``service.py``。
参数校验失败返回工具错误（10001），不记录参数原文。
"""

from __future__ import annotations

from typing import Any

from adp_mcp_kit.server import McpApp

from mcp_law_search.service import LawService


def register_tools(mcp: McpApp, service: LawService) -> None:
    """注册 4 个工具。"""

    @mcp.tool()
    async def search_law(
        query: str,
        top_k: int = 5,
        levels: list[str] | None = None,
        include_invalid: bool = False,
    ) -> dict[str, Any]:
        """在法规库中检索与问题相关的法律条文。返回按相关度排序的条文，每条包含法规名称、条号、内容和效力状态。只返回现行有效条文，除非 include_invalid=true。"""  # noqa: E501
        return await service.search_law(query, top_k, levels, include_invalid)

    @mcp.tool()
    async def get_article(law_id: str, article_no: str) -> dict[str, Any]:
        """按法规 ID 和条号获取条文全文与效力信息。article_no 使用阿拉伯数字。"""
        return await service.get_article(law_id, article_no)

    @mcp.tool()
    async def check_validity(citations: list[dict[str, str]]) -> dict[str, Any]:
        """批量检查法规引用是否有效。用于校验合同中引用的法规名称是否仍现行有效，例如合同引用了已废止的《合同法》。"""
        return await service.check_validity(citations)

    @mcp.tool()
    async def list_sources(level: str | None = None) -> dict[str, Any]:
        """列出法规库收录的法规清单与版本批次，便于调用方了解检索范围。"""
        return await service.list_sources(level)
