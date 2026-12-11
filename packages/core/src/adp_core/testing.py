"""测试辅助：集成测试库连接、内存存储（docs/02-工程规范.md §9）。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine

from adp_core.db import create_engine
from adp_core.settings import BaseServiceSettings
from adp_core.storage import InMemoryStorage, S3Storage

__all__ = ["InMemoryStorage", "make_test_engine", "make_test_s3_storage", "test_settings"]


def test_settings() -> BaseServiceSettings:
    """读取环境变量与 .env 的公共配置（集成测试用）。"""
    return BaseServiceSettings()


test_settings.__test__ = False  # type: ignore[attr-defined]  # 防止 pytest 当作测试收集


def make_test_engine() -> AsyncEngine:
    """连接 ``ADP_TEST_DATABASE_URL``（init 脚本创建的 ``adp_test`` 库）。"""
    return create_engine(test_settings().test_database_url)


def make_test_s3_storage(endpoint: str | None = None) -> S3Storage:
    """按公共配置连接 MinIO；``endpoint`` 可覆盖（宿主机上通常是 http://localhost:9000）。"""
    s = test_settings()
    return S3Storage(
        endpoint=endpoint or s.s3_endpoint,
        access_key=s.s3_access_key,
        secret_key=s.s3_secret_key.get_secret_value(),
        bucket=s.s3_bucket,
    )
