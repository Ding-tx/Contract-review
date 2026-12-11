"""CR-05：真实 PG 上创建任务 → 执行空节点图 → succeeded（需要 make up PROFILE=infra）。"""

import asyncio
import uuid
from collections.abc import Callable

import pytest
from adp_core.auth import Principal, issue_token
from adp_core.testing import make_test_s3_storage, test_settings
from contract_review import migrate
from contract_review.main import create_app
from contract_review.settings import Settings
from contract_review.workers.tasks import run_review_async
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.integration


class RecordingQueue:
    def __init__(self) -> None:
        self.sent: list[tuple[uuid.UUID, str]] = []

    def enqueue(self, task_id: uuid.UUID, trace_id: str) -> None:
        self.sent.append((task_id, trace_id))


async def test_create_run_and_poll_review(
    make_settings: Callable[..., Settings], pdf_bytes: Callable[..., bytes]
) -> None:
    url = test_settings().test_database_url
    await asyncio.to_thread(migrate.upgrade, url, "head")
    settings = make_settings(database_url=url)
    queue = RecordingQueue()
    storage = make_test_s3_storage("http://localhost:9000")
    app = create_app(settings, storage=storage, readiness_checks=[], queue=queue)
    principal = Principal(
        sub=str(uuid.uuid4()), tenant_id=settings.default_tenant_id, role="legal_staff"
    )
    token = issue_token(principal, settings.jwt_secret.get_secret_value(), 5)[0]
    headers = {"Authorization": f"Bearer {token}", "X-Trace-Id": "it-review-trace"}
    data = pdf_bytes() + uuid.uuid4().hex.encode() + b"\n%%EOF\n"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        up = await c.post("/api/v1/contracts", headers=headers, files={"file": ("a.pdf", data)})
        contract_id = up.json()["data"]["id"]
        created = await c.post(
            "/api/v1/reviews", headers=headers, json={"contract_id": contract_id}
        )
        task = created.json()["data"]
        assert (task["status"], task["progress"]) == ("pending", 0)
        assert queue.sent == [(uuid.UUID(task["id"]), "it-review-trace")]

        assert await run_review_async(task["id"], settings) == "succeeded"
        assert await run_review_async(task["id"], settings) == "succeeded"  # 重复投递幂等

        polled = (await c.get(f"/api/v1/reviews/{task['id']}", headers=headers)).json()["data"]
        detail = await c.get(f"/api/v1/contracts/{contract_id}", headers=headers)
    await app.state.container.engine.dispose()
    assert polled["status"] == "succeeded"
    assert polled["progress"] == 100
    assert polled["finished_at"] is not None
    assert polled["stats"]["duration_ms"] >= 0
    assert detail.status_code == 501  # 合同详情不在 M1 范围
    await storage.delete(f"{settings.default_tenant_id}/contracts/{contract_id}/original.pdf")
