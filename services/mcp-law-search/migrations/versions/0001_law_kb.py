"""law_kb：法规与条文（数据模型 §3）。

Revision ID: 0001
Revises:
Create Date: 2026-12-12
"""

from __future__ import annotations

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

EMBED_DIM = 1024  # bge-m3


def upgrade() -> None:
    """创建 laws、articles 与全文 / 向量索引。"""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        """
        CREATE TABLE law_kb.laws (
          law_id text PRIMARY KEY,
          name text NOT NULL,
          level text NOT NULL,
          issuer text,
          promulgated_date date,
          effective_date date,
          validity text NOT NULL CONSTRAINT ck_laws_validity
            CHECK (validity IN ('现行有效', '已修改', '已废止', '尚未生效')),
          source_url text,
          version_tag text NOT NULL
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE law_kb.articles (
          id uuid PRIMARY KEY,
          law_id text NOT NULL REFERENCES law_kb.laws(law_id) ON DELETE CASCADE,
          article_no text NOT NULL,
          article_label text NOT NULL,
          chapter_path text,
          content text NOT NULL,
          tsv tsvector,
          embedding vector({EMBED_DIM}),
          CONSTRAINT uq_articles_law_article UNIQUE (law_id, article_no)
        )
        """
    )
    op.execute("CREATE INDEX ix_articles_tsv ON law_kb.articles USING gin (tsv)")
    op.execute(
        "CREATE INDEX ix_articles_embedding ON law_kb.articles "
        "USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    """删除 law_kb 表（扩展 vector 由 contract-review 等共用，保留）。"""
    op.execute("DROP TABLE IF EXISTS law_kb.articles")
    op.execute("DROP TABLE IF EXISTS law_kb.laws")
