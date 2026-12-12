"""LangGraph 检查点（PostgresSaver，表在 lg_checkpoint schema，由 Alembic 迁移 0003 创建）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

CHECKPOINT_SCHEMA = "lg_checkpoint"


def libpq_dsn(database_url: str) -> str:
    """SQLAlchemy URL（postgresql+asyncpg://…）→ psycopg 可用的 DSN。"""
    url = make_url(database_url).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


@asynccontextmanager
async def postgres_checkpointer(database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    """一个任务执行期间使用的检查点（独立连接，search_path 指向检查点 schema）。

    不调用 ``setup()``：表结构只经 Alembic 变更。
    """
    conn = await AsyncConnection.connect(
        libpq_dsn(database_url),
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        options=f"-c search_path={CHECKPOINT_SCHEMA}",
    )
    async with conn:
        yield AsyncPostgresSaver(conn)
