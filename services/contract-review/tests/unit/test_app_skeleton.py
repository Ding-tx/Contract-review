"""CR-01：服务骨架（配置、/healthz、/readyz、登录、Celery 配置、迁移路径）。"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from adp_core.auth import UserRecord, decode_token
from adp_core.fastapi import ReadinessCheck
from adp_core.storage import InMemoryStorage, S3Storage
from contract_review.api.deps import get_user_store
from contract_review.infra.queue_celery import make_celery
from contract_review.main import create_app, default_readiness_checks
from contract_review.migrate import SERVICE_DIR, alembic_config
from contract_review.settings import Settings
from httpx import ASGITransport, AsyncClient

MakeSettings = Callable[..., Settings]


def _client(app) -> AsyncClient:  # type: ignore[no-untyped-def]
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def test_settings_cr_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CR_MAX_FILE_MB", "12")
    monkeypatch.setenv("CR_MINERU_MODE", "real")
    monkeypatch.setenv("ADP_REDIS_URL", "redis://r:6379/3")
    s = Settings(_env_file=None)
    assert s.max_file_mb == 12
    assert s.mineru_mode == "real"
    assert s.redis_url == "redis://r:6379/3"
    assert s.service == "contract-review"


def test_default_readiness_checks_cover_pg_redis_minio(make_settings: MakeSettings) -> None:
    settings = make_settings()
    s3 = S3Storage("http://minio:9000", "a", "b", "bucket")
    app = create_app(settings, storage=s3)
    names = [c.name for c in default_readiness_checks(settings, app.state.container.engine, s3)]
    assert names == ["postgres", "redis", "minio"]


async def test_healthz_and_readyz_ok(
    ok_checks: list[ReadinessCheck], make_settings: MakeSettings
) -> None:
    app = create_app(make_settings(), storage=InMemoryStorage(), readiness_checks=ok_checks)
    async with _client(app) as c:
        assert (await c.get("/healthz")).status_code == 200
        r = await c.get("/readyz")
    assert r.status_code == 200
    assert r.json()["data"]["checks"] == {"postgres": "ok", "redis": "ok"}


async def test_readyz_503_names_redis_when_down(make_settings: MakeSettings) -> None:
    async def ok() -> None:
        return None

    async def down() -> None:
        raise ConnectionError("redis down")

    checks = [ReadinessCheck("postgres", ok), ReadinessCheck("redis", down)]
    app = create_app(make_settings(), storage=InMemoryStorage(), readiness_checks=checks)
    async with _client(app) as c:
        r = await c.get("/readyz")
    assert r.status_code == 503
    body = r.json()
    assert body["code"] == 10000
    assert body["data"]["failed"] == ["redis"]


async def test_login_issues_jwt(
    ok_checks: list[ReadinessCheck],
    make_settings: MakeSettings,
    make_user: Callable[..., UserRecord],
    memory_user_store: Any,
) -> None:
    settings = make_settings()
    app = create_app(settings, storage=InMemoryStorage(), readiness_checks=ok_checks)
    store = memory_user_store(make_user("admin", "pw-admin", role="admin"))
    app.dependency_overrides[get_user_store] = lambda: store
    async with _client(app) as c:
        ok = await c.post("/api/v1/auth/login", json={"username": "admin", "password": "pw-admin"})
        bad = await c.post("/api/v1/auth/login", json={"username": "admin", "password": "x"})
    assert ok.status_code == 200
    data = ok.json()["data"]
    principal = decode_token(data["access_token"], settings.jwt_secret.get_secret_value())
    assert principal.role == "admin"
    assert bad.status_code == 401
    assert bad.json()["code"] == 10002


def test_celery_app_uses_redis_broker_without_result_backend(make_settings: MakeSettings) -> None:
    celery = make_celery(make_settings(redis_url="redis://broker:6379/5"))
    assert celery.conf.broker_url == "redis://broker:6379/5"
    assert celery.conf.task_ignore_result is True
    assert celery.conf.task_acks_late is True
    assert celery.conf.worker_prefetch_multiplier == 1


def test_alembic_config_points_to_service_migrations() -> None:
    cfg = alembic_config("postgresql+asyncpg://x/y")
    assert Path(cfg.get_main_option("script_location") or "") == SERVICE_DIR / "migrations"
    assert (SERVICE_DIR / "alembic.ini").is_file()
    assert cfg.get_main_option("sqlalchemy.url") == "postgresql+asyncpg://x/y"
