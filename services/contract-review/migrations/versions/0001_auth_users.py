"""auth.users（结构由 adp_core.auth 定义，docs/02-工程规范.md §7）

Revision ID: 0001
Revises:
Create Date: 2026-12-11
"""

from collections.abc import Sequence

from adp_core.auth import create_auth_tables, drop_auth_tables
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    create_auth_tables(op.get_bind())


def downgrade() -> None:
    drop_auth_tables(op.get_bind())
