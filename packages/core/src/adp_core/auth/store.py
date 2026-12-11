"""用户查询接口与 SQLAlchemy 实现；bootstrap 管理员。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from adp_core.auth.models import User
from adp_core.auth.security import hash_password
from adp_core.logging import get_logger
from adp_core.settings import BaseServiceSettings

_log = get_logger(__name__)


@dataclass(frozen=True)
class UserRecord:
    """登录所需的用户信息。"""

    id: str
    tenant_id: str
    username: str
    password_hash: str
    role: str
    is_active: bool


class UserStore(Protocol):
    """按用户名查询用户。"""

    async def get_by_username(self, username: str) -> UserRecord | None:
        """不存在返回 None。"""
        ...


class SqlUserStore:
    """基于 ``auth.users`` 的实现。"""

    def __init__(self, session: AsyncSession) -> None:
        """使用调用方提供的 session。"""
        self.session = session

    async def get_by_username(self, username: str) -> UserRecord | None:
        """按用户名查询。"""
        user = await self.session.scalar(select(User).where(User.username == username))
        if user is None:
            return None
        return UserRecord(
            id=str(user.id),
            tenant_id=str(user.tenant_id),
            username=user.username,
            password_hash=user.password_hash,
            role=user.role,
            is_active=user.is_active,
        )


async def ensure_bootstrap_admin(session: AsyncSession, settings: BaseServiceSettings) -> bool:
    """按 ``ADP_BOOTSTRAP_ADMIN_*`` 创建管理员；已存在则跳过。返回是否新建（幂等）。"""
    username = settings.bootstrap_admin_user
    exists = await session.scalar(select(User.id).where(User.username == username))
    if exists is not None:
        _log.info("bootstrap_admin_exists")
        return False
    session.add(
        User(
            tenant_id=uuid.UUID(settings.default_tenant_id),
            username=username,
            password_hash=hash_password(settings.bootstrap_admin_password.get_secret_value()),
            role="admin",
            display_name="系统管理员",
            is_active=True,
        )
    )
    try:
        await session.commit()
    except IntegrityError:  # 多个 migrate 进程并发：用户名唯一约束保证只建一个
        await session.rollback()
        _log.info("bootstrap_admin_exists")
        return False
    _log.info("bootstrap_admin_created")
    return True
