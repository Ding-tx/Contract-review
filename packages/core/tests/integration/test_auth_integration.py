"""需要 make up PROFILE=infra：在 adp_test 库验证 auth 表、bootstrap 幂等与真实登录。"""

import pytest
from adp_core.auth import (
    SqlUserStore,
    create_auth_tables,
    drop_auth_tables,
    ensure_bootstrap_admin,
    install_auth,
)
from adp_core.db import create_session_factory, make_session_dependency
from adp_core.fastapi import create_base_app
from adp_core.settings import BaseServiceSettings
from adp_core.testing import make_test_engine
from fastapi import Depends
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration


async def test_bootstrap_admin_idempotent_and_login() -> None:
    settings = BaseServiceSettings(
        _env_file=None,
        jwt_secret=SecretStr("integration-secret-0123456789abcdef"),
        bootstrap_admin_user="it_admin",
        bootstrap_admin_password=SecretStr("it-admin-pw"),
    )
    engine = make_test_engine()
    factory = create_session_factory(engine)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
            await conn.run_sync(drop_auth_tables)
            await conn.run_sync(create_auth_tables)
            await conn.run_sync(create_auth_tables)  # 已存在时跳过

        async with factory() as session:
            assert await ensure_bootstrap_admin(session, settings) is True
        async with factory() as session:
            assert await ensure_bootstrap_admin(session, settings) is False
            count = await session.scalar(text("SELECT count(*) FROM auth.users"))
            assert count == 1

        get_session = make_session_dependency(factory)

        def store(session: AsyncSession = Depends(get_session)) -> SqlUserStore:  # noqa: B008
            return SqlUserStore(session)

        app = create_base_app("auth-it")
        install_auth(app, settings, store)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            good = await c.post(
                "/api/v1/auth/login", json={"username": "it_admin", "password": "it-admin-pw"}
            )
            bad = await c.post(
                "/api/v1/auth/login", json={"username": "it_admin", "password": "wrong"}
            )
        assert good.status_code == 200
        assert good.json()["data"]["role"] == "admin"
        assert bad.status_code == 401
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(drop_auth_tables)
        await engine.dispose()
