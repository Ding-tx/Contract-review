"""laws.replaced_by：已废止法规的替代法规名称（check_validity 返回）。

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-12
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """新增可空列。"""
    op.execute("ALTER TABLE law_kb.laws ADD COLUMN replaced_by text")


def downgrade() -> None:
    """删除列。"""
    op.execute("ALTER TABLE law_kb.laws DROP COLUMN replaced_by")
