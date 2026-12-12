"""法规入库：按 ``law_id`` / ``(law_id, article_no)`` upsert，生成 tsv 与 embedding（幂等）。

- 条文内容未变时保留原 embedding，变化或新增时置空后重新生成。
- 文件中已不存在的条文从库中删除（库与文件保持一致）。
- 没有配置 embed 模型或模型调用失败时只生成 tsv（先提交），embedding 留空并计数，
  检索退化为纯 BM25；下次导入会补生成留空的向量。
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from adp_core.errors import AppError
from adp_core.logging import get_logger
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from mcp_law_search.index.splitter import Article, Law
from mcp_law_search.index.tokens import to_search_text

_log = get_logger(__name__)
EMBED_BATCH = 32
EMBED_DIM = 1024


class Embedder(Protocol):
    """文本向量化（adp_llm.Gateway.embed 满足此接口）。"""

    async def embed(self, texts: list[str], model: str = "embed") -> list[list[float]]:
        """返回与 texts 等长的向量列表。"""
        ...


@dataclass
class ImportStats:
    """一次导入的统计。"""

    laws: int = 0
    articles: int = 0
    deleted: int = 0
    embedded: int = 0
    without_embedding: int = 0
    law_ids: list[str] = field(default_factory=list)


_UPSERT_LAW = text(
    """
    INSERT INTO law_kb.laws (law_id, name, level, issuer, promulgated_date, effective_date,
                             validity, source_url, replaced_by, version_tag)
    VALUES (:law_id, :name, :level, :issuer, :promulgated_date, :effective_date,
            :validity, :source_url, :replaced_by, :version_tag)
    ON CONFLICT (law_id) DO UPDATE SET
      name = EXCLUDED.name, level = EXCLUDED.level, issuer = EXCLUDED.issuer,
      promulgated_date = EXCLUDED.promulgated_date, effective_date = EXCLUDED.effective_date,
      validity = EXCLUDED.validity, source_url = EXCLUDED.source_url,
      replaced_by = EXCLUDED.replaced_by, version_tag = EXCLUDED.version_tag
    """
)
_UPSERT_ARTICLE = text(
    """
    INSERT INTO law_kb.articles (id, law_id, article_no, article_label, chapter_path, content, tsv)
    VALUES (:id, :law_id, :article_no, :article_label, :chapter_path, :content,
            to_tsvector('simple', :search_text))
    ON CONFLICT (law_id, article_no) DO UPDATE SET
      article_label = EXCLUDED.article_label,
      chapter_path = EXCLUDED.chapter_path,
      tsv = EXCLUDED.tsv,
      embedding = CASE WHEN law_kb.articles.content = EXCLUDED.content
                       THEN law_kb.articles.embedding END,
      content = EXCLUDED.content
    """
)
_DELETE_STALE = text(
    "DELETE FROM law_kb.articles WHERE law_id = :law_id AND NOT (article_no IN :keep)"
).bindparams(bindparam("keep", expanding=True))
_PENDING_EMBED = text(
    """
    SELECT a.id, l.name, a.article_label, a.content
    FROM law_kb.articles a JOIN law_kb.laws l USING (law_id)
    WHERE a.law_id IN :law_ids AND a.embedding IS NULL
    ORDER BY a.law_id, a.article_no
    """
).bindparams(bindparam("law_ids", expanding=True))
_SET_EMBED = text(
    "UPDATE law_kb.articles SET embedding = CAST(:embedding AS vector) WHERE id = :id"
)


async def _embed(
    session: AsyncSession, embedder: Embedder, pending: Sequence[Any], stats: ImportStats
) -> None:
    for start in range(0, len(pending), EMBED_BATCH):
        chunk = pending[start : start + EMBED_BATCH]
        try:
            vectors = await embedder.embed([embed_text(r[1], r[2], r[3]) for r in chunk])
        except AppError as exc:
            _log.warning("law_kb_embed_failed", code=exc.code, remaining=stats.without_embedding)
            return
        for row, vec in zip(chunk, vectors, strict=True):
            await session.execute(_SET_EMBED, {"id": row[0], "embedding": _vector_literal(vec)})
        await session.commit()
        stats.embedded += len(chunk)
        stats.without_embedding -= len(chunk)


def embed_text(law_name: str, label: str, content: str) -> str:
    """向量化输入：法规名 + 条号 + 正文。"""
    return f"{law_name} {label} {content}"


def _vector_literal(vec: Sequence[float]) -> str:
    if len(vec) != EMBED_DIM:
        raise ValueError(f"embedding 维度应为 {EMBED_DIM}，实际 {len(vec)}")
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


async def import_laws(
    session: AsyncSession,
    laws: Sequence[tuple[Law, list[Article]]],
    *,
    version_tag: str,
    embedder: Embedder | None = None,
) -> ImportStats:
    """导入并提交。"""
    stats = ImportStats()
    for law, articles in laws:
        await session.execute(_UPSERT_LAW, {**law.__dict__, "version_tag": version_tag})
        for a in articles:
            await session.execute(
                _UPSERT_ARTICLE,
                {
                    "id": uuid.uuid4(),
                    "law_id": a.law_id,
                    "article_no": a.article_no,
                    "article_label": a.article_label,
                    "chapter_path": a.chapter_path,
                    "content": a.content,
                    "search_text": to_search_text(a.content),
                },
            )
        result = await session.execute(
            _DELETE_STALE, {"law_id": law.law_id, "keep": [a.article_no for a in articles]}
        )
        stats.deleted += getattr(result, "rowcount", 0) or 0
        stats.laws += 1
        stats.articles += len(articles)
        stats.law_ids.append(law.law_id)
    await session.commit()
    if stats.law_ids:
        pending = (await session.execute(_PENDING_EMBED, {"law_ids": stats.law_ids})).all()
        stats.without_embedding = len(pending)
        if embedder is not None:
            await _embed(session, embedder, pending, stats)

    _log.info(
        "law_kb_imported",
        laws=stats.laws,
        articles=stats.articles,
        deleted=stats.deleted,
        embedded=stats.embedded,
        without_embedding=stats.without_embedding,
        version_tag=version_tag,
    )
    return stats
