"""``make seed S=law-kb`` 的实现：读取 ``deploy/seed/law-kb/laws/*.md`` 并导入。"""

from __future__ import annotations

from pathlib import Path

from adp_core.db import create_engine, create_session_factory
from adp_core.logging import get_logger
from adp_llm import Gateway

from mcp_law_search.index.importer import Embedder, ImportStats, import_laws
from mcp_law_search.index.splitter import parse_law
from mcp_law_search.settings import Settings

_log = get_logger(__name__)


def load_dir(directory: Path) -> list[Path]:
    """全部法规文件（含 ``_fixture_*`` 开发用摘录）。"""
    return sorted(directory.glob("*.md"))


def default_embedder(settings: Settings) -> Embedder | None:
    """配置了逻辑模型 ``embed`` 时用 Gateway，否则不生成向量。"""
    if "embed" not in settings.llm_endpoints:
        _log.warning("law_kb_no_embed_endpoint", hint="ADP_LLM_ENDPOINTS 未配置 embed，只生成 tsv")
        return None
    return Gateway(settings)


async def seed_laws(
    settings: Settings,
    directory: Path,
    *,
    embedder: Embedder | None = None,
    use_default_embedder: bool = True,
) -> ImportStats:
    """导入目录下全部法规（幂等）。"""
    laws = [parse_law(p.read_text(encoding="utf-8")) for p in load_dir(directory)]
    if embedder is None and use_default_embedder:
        embedder = default_embedder(settings)
    engine = create_engine(settings.database_url)
    try:
        async with create_session_factory(engine)() as session:
            return await import_laws(
                session, laws, version_tag=settings.law_version_tag, embedder=embedder
            )
    finally:
        await engine.dispose()
