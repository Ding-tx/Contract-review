"""Redis 辅助：就绪检查（docs/03-部署规范.md §4）。"""

from __future__ import annotations

from redis.asyncio import Redis

from adp_core.fastapi.app import ReadinessCheck


def redis_readiness_check(url: str, name: str = "redis") -> ReadinessCheck:
    """供 ``create_base_app`` 使用的 Redis 就绪检查（``PING``，每次新建短连接）。"""

    async def check() -> None:
        client = Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
        try:
            await client.ping()
        finally:
            await client.aclose()

    return ReadinessCheck(name=name, check=check)
