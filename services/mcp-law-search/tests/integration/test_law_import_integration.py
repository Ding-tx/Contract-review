"""CR-13：law_kb 迁移、导入幂等、embedding 生成（需要 make up PROFILE=infra）。"""

import asyncio
import uuid

import pytest
from adp_core.db import create_session_factory
from adp_core.testing import make_test_engine, test_settings
from adp_llm import Gateway
from adp_llm.fake import FakeLLM
from mcp_law_search import migrate
from mcp_law_search.index.importer import import_laws
from mcp_law_search.index.splitter import parse_law
from mcp_law_search.settings import Settings
from pydantic import SecretStr
from sqlalchemy import text

pytestmark = pytest.mark.integration


def make_settings() -> Settings:
    """不读 .env、不配置模型端点的 Settings（mypy 不允许第二个 conftest 模块，故不放 conftest）。"""
    return Settings(
        _env_file=None,
        jwt_secret=SecretStr("unit-test-secret-0123456789abcdef"),
        llm_endpoints={},
    )


def _law(law_id: str, extra: str = "") -> str:
    return f"""---
law_id: {law_id}
level: 法律
validity: 现行有效
---
# 测试法
## 第一章 违约
第一条 约定的违约金过分高于造成的损失的，可以请求适当减少。
第二条 当事人可以约定定金。{extra}
"""


async def _rows(law_id: str) -> list[tuple[str, bool, str]]:
    engine = make_test_engine()
    try:
        async with engine.connect() as conn:
            result = await conn.execute(
                text(
                    "SELECT article_no, embedding IS NOT NULL, tsv::text FROM law_kb.articles "
                    "WHERE law_id = :l ORDER BY article_no"
                ),
                {"l": law_id},
            )
            return [(r[0], r[1], r[2]) for r in result]
    finally:
        await engine.dispose()


async def test_import_idempotent_with_embeddings() -> None:
    url = test_settings().test_database_url
    await asyncio.to_thread(migrate.upgrade, url, "head")
    law_id = f"test-{uuid.uuid4().hex[:8]}"
    fake = FakeLLM(embed_dim=1024)
    embedder = Gateway(make_settings(), backend=fake)
    engine = make_test_engine()
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            stats = await import_laws(
                session, [parse_law(_law(law_id))], version_tag="t", embedder=embedder
            )
        assert (stats.articles, stats.embedded, stats.without_embedding) == (2, 2, 0)
        rows = await _rows(law_id)
        assert [(no, emb) for no, emb, _ in rows] == [("1", True), ("2", True)]
        assert "'违约金'" in rows[0][2]

        embed_calls = len(fake.calls)
        async with factory() as session:  # 内容不变：不重新生成向量
            stats = await import_laws(
                session, [parse_law(_law(law_id))], version_tag="t", embedder=embedder
            )
        assert stats.embedded == 0 and len(fake.calls) == embed_calls

        changed = _law(law_id, "定金不得超过主合同标的额的百分之二十。").replace(
            "第一条 约定的违约金过分高于造成的损失的，可以请求适当减少。\n", ""
        )
        async with factory() as session:  # 第二条内容变化、第一条删除
            stats = await import_laws(session, [parse_law(changed)], version_tag="t", embedder=None)
        assert (stats.deleted, stats.without_embedding) == (1, 1)
        assert [(no, emb) for no, emb, _ in await _rows(law_id)] == [("2", False)]

        async with factory() as session:  # 补生成留空的向量
            stats = await import_laws(
                session, [parse_law(changed)], version_tag="t", embedder=embedder
            )
        assert stats.embedded == 1
    finally:
        await engine.dispose()


async def test_embed_failure_keeps_tsv() -> None:
    url = test_settings().test_database_url
    await asyncio.to_thread(migrate.upgrade, url, "head")
    law_id = f"test-{uuid.uuid4().hex[:8]}"
    embedder = Gateway(make_settings())  # 没有配置 embed 端点 → 20004
    engine = make_test_engine()
    try:
        async with create_session_factory(engine)() as session:
            stats = await import_laws(
                session, [parse_law(_law(law_id))], version_tag="t", embedder=embedder
            )
    finally:
        await engine.dispose()
    assert (stats.embedded, stats.without_embedding) == (0, 2)
    assert [emb for _, emb, _ in await _rows(law_id)] == [False, False]


async def test_downgrade_and_upgrade() -> None:
    url = test_settings().test_database_url
    await asyncio.to_thread(migrate.upgrade, url, "head")
    await asyncio.to_thread(migrate.downgrade, url, "base")
    engine = make_test_engine()
    try:
        async with engine.connect() as conn:
            exists = (
                await conn.execute(text("SELECT to_regclass('law_kb.articles') IS NOT NULL"))
            ).scalar_one()
    finally:
        await engine.dispose()
    assert exists is False
    await asyncio.to_thread(migrate.upgrade, url, "head")
