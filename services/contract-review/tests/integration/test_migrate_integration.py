"""需要 make up PROFILE=infra：迁移 upgrade / downgrade 与 bootstrap 管理员登录（adp_test 库）。"""

import asyncio
from collections.abc import Callable

import pytest
from adp_core.testing import make_test_engine, test_settings
from contract_review import migrate
from contract_review.main import create_app
from contract_review.settings import Settings
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text

pytestmark = pytest.mark.integration


async def _tables(schema: str) -> set[str]:
    engine = make_test_engine()
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
                {"s": schema},
            )
            return {r[0] for r in rows}
    finally:
        await engine.dispose()


async def test_upgrade_bootstrap_login_downgrade(make_settings: Callable[..., Settings]) -> None:
    url = test_settings().test_database_url
    await asyncio.to_thread(migrate.downgrade, url, "base")
    await asyncio.to_thread(migrate.upgrade, url, "head")
    assert "users" in await _tables("auth")
    assert "alembic_version" in await _tables("contract_review")

    settings = make_settings(
        database_url=url,
        bootstrap_admin_user="cr_it_admin",
        bootstrap_admin_password=SecretStr("cr-it-admin-pw"),
    )
    assert await migrate.bootstrap(settings) is True
    assert await migrate.bootstrap(settings) is False  # 幂等

    app = create_app(settings, readiness_checks=[])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(
            "/api/v1/auth/login", json={"username": "cr_it_admin", "password": "cr-it-admin-pw"}
        )
    await app.state.container.engine.dispose()
    assert r.status_code == 200
    assert r.json()["data"]["role"] == "admin"

    await asyncio.to_thread(migrate.downgrade, url, "base")
    assert "users" not in await _tables("auth")
