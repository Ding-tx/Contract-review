"""混合检索（技术设计 §5）：BM25（tsvector）+ 向量（pgvector cosine）→ RRF 融合 → rerank 重排。

- BM25：查询经 jieba 分词后以 OR 组成 tsquery，``ts_rank_cd`` 排序。
- 向量：查询经 embed 模型向量化，``embedding <=> query`` 排序；没有 embedder、模型不可用、
  或条文还没有向量时自动跳过，退化为纯 BM25。
- RRF：``score = Σ 1 / (k + rank)``，k = 60。
- rerank：对融合后的前 ``RERANK_CANDIDATES`` 条调用 rerank 模型；不可用时保留 RRF 顺序。
- 默认只返回现行有效条文（``include_invalid`` 为真时不过滤），可按法规层级过滤。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Protocol

from adp_core.errors import AppError
from adp_core.logging import get_logger
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mcp_law_search.index.tokens import tokenize

_log = get_logger(__name__)
RRF_K = 60
CANDIDATES = 50
RERANK_CANDIDATES = 20
VALID = "现行有效"


@dataclass(frozen=True)
class Hit:
    """一条检索结果（与 search_law 输出字段一致）。"""

    law_id: str
    law_name: str
    article_no: str
    article_label: str
    chapter_path: str | None
    content: str
    validity: str
    effective_date: date | None
    level: str
    score: float = 0.0

    @property
    def key(self) -> tuple[str, str]:
        """（law_id, article_no）。"""
        return (self.law_id, self.article_no)


class Embedder(Protocol):
    """查询向量化（adp_llm.Gateway 满足）。"""

    async def embed(self, texts: list[str], model: str = "embed") -> list[list[float]]:
        """返回向量。"""
        ...


class Reranker(Protocol):
    """重排（adp_llm.Gateway 满足）。"""

    async def rerank(
        self, query: str, docs: list[str], model: str = "rerank"
    ) -> list[tuple[int, float]]:
        """返回 (文档下标, 分数)，按分数降序。"""
        ...


# SQL 全部为字面量，用户输入只经绑定参数传入
_BM25 = text(
    """
    SELECT a.law_id, l.name, a.article_no, a.article_label, a.chapter_path, a.content,
           l.validity, l.effective_date, l.level, ts_rank_cd(a.tsv, q) AS score
    FROM law_kb.articles a JOIN law_kb.laws l USING (law_id),
         to_tsquery('simple', :tsquery) q
    WHERE a.tsv @@ q
      AND (:include_invalid OR l.validity = '现行有效')
      AND (:any_level OR l.level IN :levels)
    ORDER BY score DESC, a.law_id, a.article_no
    LIMIT :limit
    """
).bindparams(bindparam("levels", expanding=True))
_VECTOR = text(
    """
    SELECT a.law_id, l.name, a.article_no, a.article_label, a.chapter_path, a.content,
           l.validity, l.effective_date, l.level,
           1 - (a.embedding <=> CAST(:embedding AS vector)) AS score
    FROM law_kb.articles a JOIN law_kb.laws l USING (law_id)
    WHERE a.embedding IS NOT NULL
      AND (:include_invalid OR l.validity = '现行有效')
      AND (:any_level OR l.level IN :levels)
    ORDER BY a.embedding <=> CAST(:embedding AS vector)
    LIMIT :limit
    """
).bindparams(bindparam("levels", expanding=True))


def to_tsquery(query: str) -> str:
    """分词后 OR 连接（召回优先，排序交给 ts_rank_cd / RRF / rerank）；词内单引号转义。"""
    terms = dict.fromkeys(t.replace("'", "''").replace("\\", "") for t in tokenize(query))
    return " | ".join(f"'{t}'" for t in terms if t)


def rrf(rankings: Sequence[Sequence[Hit]], k: int = RRF_K) -> list[Hit]:
    """Reciprocal Rank Fusion；分数相同时按首次出现顺序。"""
    scores: dict[tuple[str, str], float] = {}
    first: dict[tuple[str, str], Hit] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            scores[hit.key] = scores.get(hit.key, 0.0) + 1.0 / (k + rank)
            first.setdefault(hit.key, hit)
    order = sorted(first, key=lambda key: scores[key], reverse=True)
    return [replace(first[key], score=scores[key]) for key in order]


def _hit(row: Any) -> Hit:
    return Hit(
        law_id=row[0],
        law_name=row[1],
        article_no=row[2],
        article_label=row[3],
        chapter_path=row[4],
        content=row[5],
        validity=row[6],
        effective_date=row[7],
        level=row[8],
        score=float(row[9]),
    )


class HybridSearcher:
    """检索入口；``embedder`` / ``reranker`` 为空时相应步骤跳过。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
        candidates: int = CANDIDATES,
    ) -> None:
        """``session_factory`` 每次检索开一个只读会话。"""
        self.session_factory = session_factory
        self.embedder = embedder
        self.reranker = reranker
        self.candidates = candidates

    async def search(
        self,
        query: str,
        *,
        top_k: int = 5,
        levels: Sequence[str] | None = None,
        include_invalid: bool = False,
    ) -> list[Hit]:
        """返回最多 ``top_k`` 条。"""
        params: dict[str, Any] = {
            "include_invalid": include_invalid,
            "any_level": not levels,
            "levels": list(levels) if levels else [""],
            "limit": self.candidates,
        }
        rankings: list[list[Hit]] = []
        async with self.session_factory() as session:
            tsquery = to_tsquery(query)
            if tsquery:
                rows = await session.execute(_BM25, {**params, "tsquery": tsquery})
                rankings.append([_hit(r) for r in rows])
            vector = await self._embed(query)
            if vector is not None:
                literal = "[" + ",".join(f"{x:.6f}" for x in vector) + "]"
                rows = await session.execute(_VECTOR, {**params, "embedding": literal})
                rankings.append([_hit(r) for r in rows])
        fused = rrf(rankings)
        reranked = await self._rerank(query, fused[:RERANK_CANDIDATES])
        return (reranked or fused)[:top_k]

    async def _embed(self, query: str) -> list[float] | None:
        if self.embedder is None:
            return None
        try:
            return (await self.embedder.embed([query]))[0]
        except AppError as exc:
            _log.warning("law_search_embed_unavailable", code=exc.code)
            return None

    async def _rerank(self, query: str, hits: list[Hit]) -> list[Hit] | None:
        if self.reranker is None or len(hits) < 2:
            return None
        docs = [f"{h.law_name}{h.article_label} {h.content}" for h in hits]
        try:
            order = await self.reranker.rerank(query, docs)
        except AppError as exc:
            _log.warning("law_search_rerank_unavailable", code=exc.code)
            return None
        return [replace(hits[i], score=float(s)) for i, s in order]
