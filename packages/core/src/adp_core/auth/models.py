"""用户表 ``auth.users``（docs/02-工程规范.md §7）与迁移辅助。"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, Connection, DateTime, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from adp_core.db import schema_metadata

AUTH_SCHEMA = "auth"
ROLES: frozenset[str] = frozenset({"admin", "legal_lead", "legal_staff"})
"""PRD §2 的用户角色（外部系统走服务 token，不建用户）。"""


class AuthBase(DeclarativeBase):
    """auth schema 的 DeclarativeBase。"""

    metadata = schema_metadata(AUTH_SCHEMA)


class User(AuthBase):
    """系统用户。"""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    username: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


def create_auth_tables(connection: Connection) -> None:
    """迁移辅助：在 Alembic 迁移中调用 ``create_auth_tables(op.get_bind())``（已存在则跳过）。"""
    AuthBase.metadata.create_all(connection, checkfirst=True)


def drop_auth_tables(connection: Connection) -> None:
    """迁移辅助：downgrade 时调用 ``drop_auth_tables(op.get_bind())``。"""
    AuthBase.metadata.drop_all(connection, checkfirst=True)
