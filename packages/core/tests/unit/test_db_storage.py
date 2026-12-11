import asyncio
from urllib.parse import parse_qs, urlparse

import pytest
from adp_core.db import (
    create_engine,
    create_session_factory,
    db_readiness_check,
    make_session_dependency,
    schema_metadata,
)
from adp_core.storage import InMemoryStorage, ObjectNotFoundError, S3Storage, Storage
from sqlalchemy import String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class BaseA(DeclarativeBase):
    metadata = schema_metadata("schema_a")


class BaseB(DeclarativeBase):
    metadata = schema_metadata("schema_b")


class Thing(BaseA):
    __tablename__ = "things"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)


def test_schema_metadata_per_schema() -> None:
    assert BaseA.metadata is not BaseB.metadata
    assert BaseA.metadata.schema == "schema_a"
    assert "schema_a.things" in BaseA.metadata.tables
    assert not BaseB.metadata.tables
    table = BaseA.metadata.tables["schema_a.things"]
    assert table.primary_key.name == "pk_things"
    uq_names = {str(c.name) for c in table.constraints if str(c.name).startswith("uq_")}
    assert uq_names == {"uq_things_name"}


async def test_db_readiness_check_fails_on_unreachable_db() -> None:
    engine = create_engine("postgresql+asyncpg://u:p@127.0.0.1:1/x")
    check = db_readiness_check(engine)
    assert check.name == "postgres"
    with pytest.raises(OSError):
        await asyncio.wait_for(check.check(), timeout=5)
    await engine.dispose()


async def test_session_dependency_yields_session_and_rolls_back() -> None:
    engine = create_engine("postgresql+asyncpg://u:p@127.0.0.1:1/x")
    dep = make_session_dependency(create_session_factory(engine))
    gen = dep()
    session = await gen.__anext__()
    assert session.bind is engine
    with pytest.raises(RuntimeError):
        await gen.athrow(RuntimeError("boom"))
    await engine.dispose()


async def test_in_memory_storage_roundtrip() -> None:
    storage = InMemoryStorage()
    assert isinstance(storage, Storage)
    key = "t1/contracts/c1/original.docx"
    await storage.put(key, b"data", "application/octet-stream")
    assert await storage.get(key) == b"data"
    url = await storage.presign(key, expires_s=60)
    assert url.startswith("memory://t1/contracts/c1/original.docx?expires=")
    await storage.delete(key)
    await storage.delete(key)  # 幂等
    with pytest.raises(ObjectNotFoundError) as info:
        await storage.get(key)
    assert info.value.code == 10004
    with pytest.raises(ObjectNotFoundError):
        await storage.presign(key)


async def test_s3_presign_is_local_and_path_style() -> None:
    storage = S3Storage("http://minio:9000", "ak", "sk", "adp-files")
    assert isinstance(storage, Storage)
    url = urlparse(await storage.presign("t1/a b.pdf", expires_s=120))
    assert (url.scheme, url.netloc) == ("http", "minio:9000")
    assert url.path == "/adp-files/t1/a%20b.pdf"
    assert parse_qs(url.query)["X-Amz-Expires"] == ["120"]
