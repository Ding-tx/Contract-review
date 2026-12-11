"""CR-04：真实 PG + MinIO 上传（需要 make up PROFILE=infra）。"""

import asyncio
import uuid
from collections.abc import Callable

import pytest
from adp_core.auth import Principal, issue_token
from adp_core.testing import make_test_engine, make_test_s3_storage, test_settings
from contract_review import migrate
from contract_review.main import create_app
from contract_review.settings import Settings
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

pytestmark = pytest.mark.integration


async def test_upload_writes_minio_db_and_audit(
    make_settings: Callable[..., Settings], docx_bytes: Callable[..., bytes]
) -> None:
    url = test_settings().test_database_url
    await asyncio.to_thread(migrate.upgrade, url, "head")
    settings = make_settings(database_url=url)
    storage = make_test_s3_storage("http://localhost:9000")
    app = create_app(settings, storage=storage, readiness_checks=[])
    user = uuid.uuid4()
    principal = Principal(sub=str(user), tenant_id=settings.default_tenant_id, role="legal_staff")
    token = issue_token(principal, settings.jwt_secret.get_secret_value(), 5)[0]
    data = docx_bytes(pages=7) + uuid.uuid4().bytes  # 每次运行内容不同，避免与历史数据去重

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        headers = {"Authorization": f"Bearer {token}"}
        r1 = await c.post("/api/v1/contracts", headers=headers, files={"file": ("a.docx", data)})
        r2 = await c.post("/api/v1/contracts", headers=headers, files={"file": ("b.docx", data)})
    await app.state.container.engine.dispose()
    assert r1.status_code == 200, r1.text
    cid = r1.json()["data"]["id"]
    assert r2.json()["data"]["id"] == cid

    key = f"{settings.default_tenant_id}/contracts/{cid}/original.docx"
    assert await storage.get(key) == data

    engine = make_test_engine()
    try:
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT file_key, page_count, uploaded_by FROM contract_review.contracts "
                        "WHERE id = :id"
                    ),
                    {"id": cid},
                )
            ).one()
            actions = (
                (
                    await conn.execute(
                        text(
                            "SELECT action FROM contract_review.audit_logs "
                            "WHERE target_id = :id ORDER BY id"
                        ),
                        {"id": cid},
                    )
                )
                .scalars()
                .all()
            )
    finally:
        await engine.dispose()
    assert row == (key, 7, user)
    assert actions == ["upload_contract", "upload_contract_reused"]
    await storage.delete(key)
