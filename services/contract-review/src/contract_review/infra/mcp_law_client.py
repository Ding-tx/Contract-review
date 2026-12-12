"""``LawTools`` 的 MCP 实现：经 ``adp_mcp_kit.McpClient`` 调 mcp-law-search。"""

from __future__ import annotations

from typing import Any

from adp_core.logging import get_logger
from adp_mcp_kit import McpCallError, McpClient

from contract_review.domain.ports import LawToolError
from contract_review.settings import Settings

_log = get_logger(__name__)


class McpLawClient:
    """法规检索工具客户端；``McpCallError``（含超时）统一转为 ``LawToolError``。"""

    def __init__(self, client: McpClient) -> None:
        """``client`` 测试时可注入 ASGITransport 版本。"""
        self.client = client

    @classmethod
    def from_settings(cls, settings: Settings) -> McpLawClient:
        """按 ``CR_MCP_LAW_URL`` / ``CR_MCP_LAW_TOKEN`` 创建。"""
        return cls(McpClient(settings.mcp_law_url, settings.mcp_law_token.get_secret_value()))

    async def _call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            return await self.client.call(tool, args)
        except McpCallError as exc:
            _log.warning("law_tool_failed", tool=tool, exc_type=type(exc).__name__)
            raise LawToolError(f"{tool} 调用失败") from exc

    async def search_law(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """检索法规条文。"""
        out = await self._call("search_law", {"query": query, "top_k": top_k})
        return list(out.get("results", []))

    async def get_article(self, law_id: str, article_no: str) -> dict[str, Any]:
        """取法条全文与效力。"""
        return await self._call("get_article", {"law_id": law_id, "article_no": article_no})
