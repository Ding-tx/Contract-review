"""contract-review 测试公共 fixture。"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from adp_core.auth import UserRecord, hash_password
from adp_core.fastapi import ReadinessCheck
from adp_core.storage import InMemoryStorage
from contract_review.settings import Settings
from pydantic import SecretStr

TENANT = "00000000-0000-0000-0000-000000000001"


def _make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "jwt_secret": SecretStr("unit-test-secret-0123456789abcdef"),
        "database_url": "postgresql+asyncpg://u:p@127.0.0.1:1/none",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


class MemoryUserStore:
    def __init__(self, *users: UserRecord) -> None:
        self.users = {u.username: u for u in users}

    async def get_by_username(self, username: str) -> UserRecord | None:
        return self.users.get(username)


def _make_user(
    username: str = "alice", password: str = "pw-alice", role: str = "legal_staff"
) -> UserRecord:
    return UserRecord(
        id="00000000-0000-0000-0000-0000000000a1",
        tenant_id=TENANT,
        username=username,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )


@pytest.fixture
def storage() -> InMemoryStorage:
    return InMemoryStorage()


@pytest.fixture
def ok_checks() -> list[ReadinessCheck]:
    async def ok() -> None:
        return None

    return [ReadinessCheck("postgres", ok), ReadinessCheck("redis", ok)]


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    """构造不读 .env 的 Settings：``make_settings(redis_url=...)``。"""
    return _make_settings


@pytest.fixture
def make_user() -> Callable[..., UserRecord]:
    """构造带 argon2 哈希的用户记录。"""
    return _make_user


@pytest.fixture
def memory_user_store() -> type[MemoryUserStore]:
    """内存用户查询实现。"""
    return MemoryUserStore
