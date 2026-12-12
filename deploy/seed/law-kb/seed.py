"""``make seed S=law-kb``：导入 ``laws/*.md``（按条切分，生成 tsv 与 embedding，幂等）。"""

from __future__ import annotations

from pathlib import Path

from mcp_law_search.seed import seed_laws
from mcp_law_search.settings import Settings

LAWS = Path(__file__).resolve().parent / "laws"


async def main() -> int:
    """入口（scripts/seed.py 调用）。"""
    stats = await seed_laws(Settings(), LAWS)
    print(
        f"法规 {stats.laws} 部、条文 {stats.articles} 条，删除过期条文 {stats.deleted} 条，"
        f"生成向量 {stats.embedded} 条，未生成向量 {stats.without_embedding} 条"
    )
    return 0
