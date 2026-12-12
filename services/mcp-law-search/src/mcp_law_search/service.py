"""四个 MCP 工具的实现（契约：contracts/mcp-law-search/mcp-law-search.tools.json）。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from adp_core.errors import INVALID_ARGUMENT, AppError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mcp_law_search.index.hybrid import Hit, HybridSearcher

LEVELS = ("法律", "行政法规", "司法解释", "部门规章", "地方性法规")
QUERY_MIN, QUERY_MAX = 2, 500
MAX_CITATIONS = 50
_ARTICLE_NO = re.compile(r"^[0-9]+(-[0-9]+)?$")
_PREFIX = "中华人民共和国"


def normalize_law_name(name: str) -> str:
    """去掉书名号、空白与"中华人民共和国"前缀，用于名称比对。"""
    s = re.sub(r"[《》〈〉\s]", "", name)
    return s.removeprefix(_PREFIX)


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def hit_out(hit: Hit) -> dict[str, Any]:
    """search_law 的单条输出。"""
    return {
        "law_id": hit.law_id,
        "law_name": hit.law_name,
        "article_no": hit.article_no,
        "article_label": hit.article_label,
        "chapter_path": hit.chapter_path,
        "content": hit.content,
        "validity": hit.validity,
        "effective_date": _iso(hit.effective_date),
        "score": round(hit.score, 6),
    }


class LawService:
    """法规检索服务。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        searcher: HybridSearcher,
        *,
        top_k_max: int = 20,
    ) -> None:
        """``searcher`` 负责 search_law，其余工具直接查库。"""
        self.session_factory = session_factory
        self.searcher = searcher
        self.top_k_max = top_k_max

    async def kb_version(self, session: AsyncSession) -> str:
        """当前法规库批次（多个批次时用逗号连接）。"""
        rows = await session.execute(
            text("SELECT DISTINCT version_tag FROM law_kb.laws ORDER BY 1")
        )
        return ",".join(r[0] for r in rows)

    async def search_law(
        self,
        query: str,
        top_k: int = 5,
        levels: Sequence[str] | None = None,
        include_invalid: bool = False,
    ) -> dict[str, Any]:
        """检索条文。"""
        query = query.strip()
        if not QUERY_MIN <= len(query) <= QUERY_MAX:
            raise AppError(INVALID_ARGUMENT, f"query 长度须在 {QUERY_MIN} 至 {QUERY_MAX} 之间")
        if not 1 <= top_k <= self.top_k_max:
            raise AppError(INVALID_ARGUMENT, f"top_k 须在 1 至 {self.top_k_max} 之间")
        bad = [lv for lv in levels or [] if lv not in LEVELS]
        if bad:
            raise AppError(INVALID_ARGUMENT, f"未知的法规层级：{', '.join(bad)}")
        hits = await self.searcher.search(
            query, top_k=top_k, levels=levels, include_invalid=include_invalid
        )
        async with self.session_factory() as session:
            version = await self.kb_version(session)
        return {"results": [hit_out(h) for h in hits], "kb_version": version}

    async def get_article(self, law_id: str, article_no: str) -> dict[str, Any]:
        """按法规 ID + 条号取条文。"""
        if not _ARTICLE_NO.match(article_no):
            raise AppError(INVALID_ARGUMENT, "article_no 须为阿拉伯数字，如 585 或 133-1")
        async with self.session_factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT l.name, a.article_label, a.content, l.validity, l.effective_date "
                        "FROM law_kb.articles a JOIN law_kb.laws l USING (law_id) "
                        "WHERE a.law_id = :law_id AND a.article_no = :article_no"
                    ),
                    {"law_id": law_id, "article_no": article_no},
                )
            ).first()
        if row is None:
            return {"found": False}
        return {
            "found": True,
            "law_name": row[0],
            "article_label": row[1],
            "content": row[2],
            "validity": row[3],
            "effective_date": _iso(row[4]),
            "related_interpretations": [],  # 关联司法解释待法规库补充关联数据
        }

    async def check_validity(self, citations: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """按名称（去书名号与"中华人民共和国"前缀）匹配法规效力。"""
        if len(citations) > MAX_CITATIONS:
            raise AppError(INVALID_ARGUMENT, f"citations 最多 {MAX_CITATIONS} 条")
        async with self.session_factory() as session:
            rows = await session.execute(
                text("SELECT law_id, name, validity, replaced_by FROM law_kb.laws")
            )
            laws = {normalize_law_name(r[1]): r for r in rows}
        items = []
        for c in citations:
            name = str(c.get("law_name", ""))
            row = laws.get(normalize_law_name(name))
            items.append(
                {
                    "law_name": name,
                    "matched": row is not None,
                    "law_id": row[0] if row else None,
                    "validity": row[2] if row else "未收录",
                    "replaced_by": row[3] if row else None,
                }
            )
        return {"items": items}

    async def list_sources(self, level: str | None = None) -> dict[str, Any]:
        """收录的法规清单。"""
        async with self.session_factory() as session:
            rows = await session.execute(
                text(
                    "SELECT law_id, name, level, validity FROM law_kb.laws "
                    "WHERE CAST(:level AS text) IS NULL OR level = :level ORDER BY law_id"
                ),
                {"level": level},
            )
            laws = [{"law_id": r[0], "name": r[1], "level": r[2], "validity": r[3]} for r in rows]
            version = await self.kb_version(session)
        return {"kb_version": version, "laws": laws}
