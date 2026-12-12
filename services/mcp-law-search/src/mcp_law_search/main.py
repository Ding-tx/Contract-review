"""API 入口：``uvicorn mcp_law_search.main:create_app --factory``。

/healthz、/readyz（PostgreSQL），/mcp 为 MCP Server（Streamable HTTP、Bearer 鉴权、审计，
启动时按契约严格校验 4 个工具的 Schema）。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

from adp_core.db import create_engine, create_session_factory, db_readiness_check
from adp_core.fastapi import ReadinessCheck, create_base_app
from adp_core.logging import configure_logging
from adp_llm import Gateway
from adp_mcp_kit.server import McpApp, create_mcp_app
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from mcp_law_search.index.hybrid import HybridSearcher
from mcp_law_search.service import LawService
from mcp_law_search.settings import SERVICE_NAME, TOKENS_ENV, Settings
from mcp_law_search.tools import register_tools

VERSION = "0.1.0"


def _tools_schema_path() -> Path:
    """契约文件：仓库内为 ``contracts/mcp-law-search/``，容器内同样在 ``/app/contracts/``。"""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "contracts" / SERVICE_NAME / "mcp-law-search.tools.json"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("找不到 contracts/mcp-law-search/mcp-law-search.tools.json")


def build_service(settings: Settings, engine: AsyncEngine) -> LawService:
    """检索服务：配置了 embed / rerank 逻辑模型时启用向量检索与重排。"""
    factory = create_session_factory(engine)
    gateway = Gateway(settings) if settings.llm_endpoints else None
    endpoints = settings.llm_endpoints
    searcher = HybridSearcher(
        factory,
        embedder=gateway if gateway is not None and "embed" in endpoints else None,
        reranker=(
            gateway
            if gateway is not None and settings.rerank_enabled and "rerank" in endpoints
            else None
        ),
    )
    return LawService(factory, searcher, top_k_max=settings.top_k_max)


def create_mcp(service: LawService | None = None, *, tokens: Sequence[str] | None = None) -> McpApp:
    """创建 MCP 应用（strict：工具与契约不一致时启动失败）。

    ``service`` 缺省时按 Settings 构建（引擎延迟连接，契约测试可直接调用）；``tokens`` 供测试传入。
    """
    if service is None:
        settings = Settings()
        service = build_service(settings, create_engine(settings.database_url))
    if tokens is not None:
        mcp = create_mcp_app(SERVICE_NAME, _tools_schema_path(), tokens=tokens)
    else:
        mcp = create_mcp_app(SERVICE_NAME, _tools_schema_path(), tokens_env=TOKENS_ENV)
    register_tools(mcp, service)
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
    mcp = mcp or create_mcp(build_service(settings, engine))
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
