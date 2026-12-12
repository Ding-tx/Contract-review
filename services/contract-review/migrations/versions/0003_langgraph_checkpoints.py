"""LangGraph 检查点表（langgraph-checkpoint-postgres 3.2.x，schema lg_checkpoint）

表结构照抄该库 ``MIGRATIONS``（共 10 步，v0 到 v9），并把版本号写入 checkpoint_migrations，
运行时不调用 ``setup()``，表结构只经 Alembic 变更。升级该库时对照其 MIGRATIONS 新增迁移。

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12 10:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lg_checkpoint"
LIBRARY_MIGRATIONS = 10  # langgraph-checkpoint-postgres 3.2.1 的 len(MIGRATIONS)


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
    op.execute(f"CREATE TABLE {SCHEMA}.checkpoint_migrations (v INTEGER PRIMARY KEY)")
    op.execute(
        f"""
        CREATE TABLE {SCHEMA}.checkpoints (
            thread_id TEXT NOT NULL,
            checkpoint_ns TEXT NOT NULL DEFAULT '',
            checkpoint_id TEXT NOT NULL,
            parent_checkpoint_id TEXT,
            type TEXT,
            checkpoint JSONB NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{{}}',
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE {SCHEMA}.checkpoint_blobs (
            thread_id TEXT NOT NULL,
            checkpoint_ns TEXT NOT NULL DEFAULT '',
            channel TEXT NOT NULL,
            version TEXT NOT NULL,
            type TEXT NOT NULL,
            blob BYTEA,
            PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE {SCHEMA}.checkpoint_writes (
            thread_id TEXT NOT NULL,
            checkpoint_ns TEXT NOT NULL DEFAULT '',
            checkpoint_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            idx INTEGER NOT NULL,
            channel TEXT NOT NULL,
            type TEXT,
            blob BYTEA NOT NULL,
            task_path TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
        )
        """
    )
    for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
        op.execute(f"CREATE INDEX {table}_thread_id_idx ON {SCHEMA}.{table}(thread_id)")
    op.execute(
        f"INSERT INTO {SCHEMA}.checkpoint_migrations (v) "
        f"SELECT generate_series(0, {LIBRARY_MIGRATIONS - 1})"
    )


def downgrade() -> None:
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
