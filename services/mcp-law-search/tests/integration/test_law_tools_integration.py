"""CR-15：真实 PG 上经 MCP 调用 4 个工具（需要 make up PROFILE=infra）。"""

import asyncio
from pathlib import Path

import httpx2
import pytest
from adp_core.db import create_session_factory
from adp_core.testing import make_test_engine, test_settings
from adp_llm import Gateway
from adp_mcp_kit import McpClient
from mcp_law_search import migrate
from mcp_law_search.index.hybrid import HybridSearcher
from mcp_law_search.index.importer import import_laws
from mcp_law_search.index.splitter import parse_law
from mcp_law_search.main import create_app, create_mcp
from mcp_law_search.service import LawService
from mcp_law_search.settings import Settings
from pydantic import SecretStr

pytestmark = pytest.mark.integration
LAWS = Path(__file__).resolve().parents[4] / "deploy" / "seed" / "law-kb" / "laws"


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        jwt_secret=SecretStr("unit-test-secret-0123456789abcdef"),
        database_url=test_settings().test_database_url,
        llm_endpoints={},
    )


async def _seed(embedder: Gateway | None) -> None:
    await asyncio.to_thread(migrate.upgrade, test_settings().test_database_url, "head")
    laws = [parse_law(p.read_text(encoding="utf-8")) for p in sorted(LAWS.glob("*.md"))]
    engine = make_test_engine()
    try:
        async with create_session_factory(engine)() as session:
            await import_laws(session, laws, version_tag="it", embedder=embedder)
    finally:
        await engine.dispose()


async def test_mcp_tools_end_to_end() -> None:
    await _seed(None)
    engine = make_test_engine()
    factory = create_session_factory(engine)
    service = LawService(factory, HybridSearcher(factory))
    app = create_app(
        _settings(), engine=engine, readiness_checks=[], mcp=create_mcp(service, tokens=["it"])
    )

    def client_factory(headers: dict[str, str], timeout: float) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), headers=headers, timeout=timeout
        )

    async with app.router.lifespan_context(app):
        client = McpClient("http://testserver/mcp", "it", http_client_factory=client_factory)
        found = await client.call("search_law", {"query": "租赁期限不得超过二十年", "top_k": 3})
        article = await client.call(
            "get_article", {"law_id": "civil-code-2020", "article_no": "585"}
        )
        missing = await client.call(
            "get_article", {"law_id": "civil-code-2020", "article_no": "9999"}
        )
        validity = await client.call(
            "check_validity",
            {
                "citations": [
                    {"law_name": "《中华人民共和国合同法》"},
                    {"law_name": "民法典"},
                    {"law_name": "担保法"},
                ]
            },
        )
        sources = await client.call("list_sources", {"level": "法律"})
    assert found["results"][0]["article_no"] == "705"
    assert found["kb_version"]
    assert article["found"] is True and article["article_label"] == "第五百八十五条"
    assert "违约金" in article["content"]
    assert missing == {"found": False}
    items = {i["law_name"]: i for i in validity["items"]}
    assert items["《中华人民共和国合同法》"]["validity"] == "已废止"
    assert items["《中华人民共和国合同法》"]["replaced_by"] == "中华人民共和国民法典"
    assert items["民法典"]["validity"] == "现行有效"
    assert items["担保法"]["matched"] is False
    assert {"civil-code-2020", "contract-law-1999"} <= {law["law_id"] for law in sources["laws"]}
