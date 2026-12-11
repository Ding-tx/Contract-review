"""需要 make up PROFILE=infra。

宿主机运行时 MinIO 端点用 ADP_TEST_S3_ENDPOINT 覆盖（默认 http://localhost:9000）。
"""

import os
import uuid

import pytest
from adp_core.db import create_session_factory, db_readiness_check, schema_metadata
from adp_core.storage import ObjectNotFoundError, storage_readiness_check
from adp_core.testing import make_test_engine, make_test_s3_storage
from sqlalchemy import String, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

pytestmark = pytest.mark.integration

SCHEMA = "adp_core_it"


class Base(DeclarativeBase):
    metadata = schema_metadata(SCHEMA)


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(100))


async def test_create_table_write_and_read_in_adp_test() -> None:
    engine = make_test_engine()
    assert engine.url.database == "adp_test"
    try:
        await db_readiness_check(engine).check()
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{SCHEMA}"'))
            await conn.run_sync(Base.metadata.create_all)

        factory = create_session_factory(engine)
        async with factory() as session:
            session.add_all([Note(title="甲"), Note(title="乙")])
            await session.commit()
        async with factory() as session:
            titles = (await session.scalars(select(Note.title).order_by(Note.id))).all()
        assert titles == ["甲", "乙"]
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        await engine.dispose()


async def test_s3_storage_roundtrip_on_minio() -> None:
    storage = make_test_s3_storage(os.environ.get("ADP_TEST_S3_ENDPOINT", "http://localhost:9000"))
    await storage_readiness_check(storage).check()
    key = f"it/{uuid.uuid4().hex}/original.docx"
    await storage.put(key, b"hello", "application/octet-stream")
    try:
        assert await storage.get(key) == b"hello"
        assert key in await storage.presign(key)
    finally:
        await storage.delete(key)
    with pytest.raises(ObjectNotFoundError):
        await storage.get(key)
