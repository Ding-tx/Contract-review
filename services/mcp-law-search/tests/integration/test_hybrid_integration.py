"""CR-14：真实 PG 上的混合检索（需要 make up PROFILE=infra）。"""

import asyncio
from pathlib import Path

import pytest
from adp_core.db import create_session_factory
from adp_core.testing import make_test_engine, test_settings
from adp_llm import Gateway
from adp_llm.fake import FakeLLM
from mcp_law_search import migrate
from mcp_law_search.index.hybrid import HybridSearcher
from mcp_law_search.index.importer import import_laws
from mcp_law_search.index.splitter import parse_law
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


async def test_hybrid_search_bm25_vector_rerank() -> None:
    gateway = Gateway(_settings(), backend=FakeLLM(embed_dim=1024))
    await _seed(gateway)
    engine = make_test_engine()
    try:
        factory = create_session_factory(engine)
        bm25 = HybridSearcher(factory)
        full = HybridSearcher(factory, embedder=gateway, reranker=gateway)
        hits = await bm25.search("约定的违约金过分高于造成的损失 请求调整", top_k=5)
        assert ("civil-code-2020", "585") in [h.key for h in hits]
        assert all(h.validity == "现行有效" for h in hits)  # 合同法第 114 条被过滤
        with_invalid = await bm25.search("违约金过分高于造成的损失", top_k=20, include_invalid=True)
        assert ("contract-law-1999", "114") in [h.key for h in with_invalid]
        hybrid = await full.search("保证期间 没有约定", top_k=5)
        assert hybrid and len(hybrid) <= 5
        assert await bm25.search("违约金", top_k=5, levels=["司法解释"]) == []
    finally:
        await engine.dispose()
