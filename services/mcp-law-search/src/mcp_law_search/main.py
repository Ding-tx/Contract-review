"""API 入口：``uvicorn mcp_law_search.main:create_app --factory``。

CR-01 阶段为最小骨架：/healthz、/readyz（PostgreSQL），/mcp 以 strict=False 启动，只注册
与契约签名一致的占位工具（调用返回 10010）；工具在 CR-15 实现后改回 strict=True。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

from adp_core.db import create_engine, db_readiness_check
from adp_core.fastapi import ReadinessCheck, create_base_app
from adp_core.logging import configure_logging
from adp_mcp_kit.server import McpApp, create_mcp_app
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from mcp_law_search.settings import SERVICE_NAME, TOKENS_ENV, Settings
from mcp_law_search.tools import register_placeholder_tools

VERSION = "0.1.0"


def _tools_schema_path() -> Path:
    """契约文件：仓库内为 ``contracts/mcp-law-search/``，容器内同样在 ``/app/contracts/``。"""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "contracts" / SERVICE_NAME / "mcp-law-search.tools.json"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("找不到 contracts/mcp-law-search/mcp-law-search.tools.json")


def create_mcp() -> McpApp:
    """创建 MCP 应用（目前为占位工具，CR-15 替换为真实实现）。"""
    mcp = create_mcp_app(SERVICE_NAME, _tools_schema_path(), strict=False, tokens_env=TOKENS_ENV)
    register_placeholder_tools(mcp)
    return mcp


def create_app(
    settings: Settings | None = None,
    *,
    engine: AsyncEngine | None = None,
    readiness_checks: Sequence[ReadinessCheck] | None = None,
    mcp: McpApp | None = None,
) -> FastAPI:
    """创建应用；参数供测试注入。"""
    settings = settings or Settings()
    configure_logging(settings.service, settings.log_level)
    engine = engine or create_engine(settings.database_url)
    mcp = mcp or create_mcp()
    checks = (
        list(readiness_checks) if readiness_checks is not None else [db_readiness_check(engine)]
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with mcp.lifespan():
            yield
        await engine.dispose()

    app = create_base_app(
        title="mcp-law-search", version=VERSION, readiness_checks=checks, lifespan=lifespan
    )
    app.mount("/", mcp)  # 放在其他路由之后，端点为 /mcp
    return app
