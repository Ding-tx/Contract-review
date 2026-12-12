"""CR-01：mcp-law-search 最小骨架（/healthz、/readyz、/mcp 鉴权、空操作迁移）。"""

from adp_core.fastapi import ReadinessCheck
from httpx import ASGITransport, AsyncClient
from mcp_law_search import migrate
from mcp_law_search.main import create_app, create_mcp
from mcp_law_search.settings import Settings
from pydantic import SecretStr


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        jwt_secret=SecretStr("unit-test-secret-0123456789abcdef"),
        database_url="postgresql+asyncpg://u:p@127.0.0.1:1/none",
    )


async def _ok() -> None:
    return None


def test_create_mcp_is_non_strict_until_tools_exist() -> None:
    assert create_mcp().strict is False


async def test_healthz_readyz_and_mcp_requires_token() -> None:
    from adp_mcp_kit.server import create_mcp_app
    from mcp_law_search.main import _tools_schema_path

    mcp = create_mcp_app("mcp-law-search", _tools_schema_path(), strict=False, tokens=["t-1"])
    app = create_app(_settings(), readiness_checks=[ReadinessCheck("postgres", _ok)], mcp=mcp)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            assert (await c.get("/healthz")).status_code == 200
            ready = await c.get("/readyz")
            unauth = await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert ready.status_code == 200
    assert ready.json()["data"]["checks"] == {"postgres": "ok"}
    assert unauth.status_code == 401


def test_migrate_config_points_to_service_migrations() -> None:
    cfg = migrate.alembic_config("postgresql+asyncpg://u:p@h/db")
    assert cfg.get_main_option("script_location", "").endswith("mcp-law-search/migrations")
    assert cfg.get_main_option("sqlalchemy.url") == "postgresql+asyncpg://u:p@h/db"


async def test_placeholder_tools_match_contract_and_return_not_implemented() -> None:
    import httpx2
    import pytest
    from adp_mcp_kit import McpCallError, McpClient
    from adp_mcp_kit.server import create_mcp_app
    from mcp_law_search.main import _tools_schema_path
    from mcp_law_search.tools import register_placeholder_tools

    mcp = create_mcp_app("mcp-law-search", _tools_schema_path(), strict=True, tokens=["t-1"])
    register_placeholder_tools(mcp)
    app = create_app(_settings(), readiness_checks=[], mcp=mcp)

    def factory(headers: dict[str, str], timeout: float) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), headers=headers, timeout=timeout
        )

    async with app.router.lifespan_context(app):  # strict=True：签名与契约不一致会启动失败
        client = McpClient("http://testserver/mcp", "t-1", http_client_factory=factory)
        with pytest.raises(McpCallError, match="尚未实现"):
            await client.call("search_law", {"query": "违约金过高"})
