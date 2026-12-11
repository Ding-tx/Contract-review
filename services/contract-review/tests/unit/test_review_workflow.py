"""CR-05：状态图、执行器（状态流转与进度）、创建 / 查询任务。"""

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from adp_core.auth import Principal, issue_token
from adp_core.errors import AppError
from adp_core.logging import reset_trace_id, set_trace_id
from adp_core.storage import InMemoryStorage
from contract_review.api.deps import get_review_service
from contract_review.domain.models import Actor, AuditEvent, Contract, ReviewTask
from contract_review.domain.review.runner import ReviewRunner
from contract_review.domain.review.workflow import NODE_PROGRESS, ReviewState, build_review_graph
from contract_review.domain.reviews import ReviewService
from contract_review.main import create_app
from contract_review.settings import Settings
from fastapi.testclient import TestClient

TENANT = uuid.UUID("00000000-0000-0000-0000-000000000001")
USER = uuid.uuid4()
ACTOR = Actor(user_id=USER, tenant_id=TENANT)


# ---------- 状态图 ----------


async def _visited(graph: Any, state: ReviewState) -> list[str]:
    seen: list[str] = []
    async for update in graph.astream(state, stream_mode="updates"):
        seen.extend(update)
    return seen


async def test_graph_runs_all_empty_nodes_and_skips_agent_without_queue() -> None:
    seen = await _visited(build_review_graph(), {"task_id": "t"})
    assert seen == [n for n in NODE_PROGRESS if n != "agent_review"]


async def test_graph_routes_to_agent_when_queue_not_empty() -> None:
    async def select(state: ReviewState) -> dict[str, Any]:
        return {"agent_queue": ["PUR-007"]}

    seen = await _visited(build_review_graph({"select_for_agent": select}), {"task_id": "t"})
    assert seen.index("agent_review") == seen.index("select_for_agent") + 1


# ---------- 执行器 ----------


class MemoryStateStore:
    def __init__(self, task: ReviewTask | None) -> None:
        self.task = task
        self.history: list[tuple[str, int]] = []
        self.finished: dict[str, Any] | None = None

    async def load(self, task_id: uuid.UUID) -> ReviewTask | None:
        return self.task

    async def mark_started(self, task_id: uuid.UUID, status: str, progress: int) -> None:
        self.history.append((status, progress))

    async def set_progress(self, task_id: uuid.UUID, status: str, progress: int) -> None:
        self.history.append((status, progress))

    async def mark_finished(self, task_id: uuid.UUID, status: str, **kw: Any) -> None:
        self.finished = {"status": status, **kw}


def _task(**kw: Any) -> ReviewTask:
    return ReviewTask(
        id=uuid.uuid4(), tenant_id=TENANT, contract_id=uuid.uuid4(), created_by=USER, **kw
    )


async def test_runner_moves_pending_to_succeeded_with_progress() -> None:
    store = MemoryStateStore(_task())
    result = await ReviewRunner(store, build_review_graph()).run(uuid.uuid4())
    assert result == "succeeded"
    statuses = [s for s, _ in store.history]
    assert statuses[0] == "parsing"
    assert "reviewing" in statuses
    assert statuses[-1] == "exporting"
    progresses = [p for _, p in store.history]
    assert progresses == sorted(progresses)
    assert store.finished is not None
    assert store.finished["status"] == "succeeded"
    assert store.finished["progress"] == 100
    assert "duration_ms" in store.finished["stats"]


async def test_runner_marks_failed_with_app_error_code() -> None:
    async def boom(state: ReviewState) -> dict[str, Any]:
        raise AppError(30002, "解析失败")

    store = MemoryStateStore(_task())
    result = await ReviewRunner(store, build_review_graph({"parse": boom})).run(uuid.uuid4())
    assert result == "failed"
    assert store.finished is not None
    assert (store.finished["error_code"], store.finished["error_message"]) == (30002, "解析失败")


async def test_runner_hides_unknown_exception_details() -> None:
    async def boom(state: ReviewState) -> dict[str, Any]:
        raise RuntimeError("合同正文片段不应出现在错误信息里")

    store = MemoryStateStore(_task())
    await ReviewRunner(store, build_review_graph({"classify": boom})).run(uuid.uuid4())
    assert store.finished is not None
    assert store.finished["error_code"] == 10000
    assert "合同正文" not in store.finished["error_message"]


@pytest.mark.parametrize("status", ["succeeded", "failed", "cancelled"])
async def test_runner_skips_finished_task(status: str) -> None:
    store = MemoryStateStore(_task(status=status))
    assert await ReviewRunner(store, build_review_graph()).run(uuid.uuid4()) == status
    assert store.history == []
    assert store.finished is None


async def test_runner_skips_missing_task() -> None:
    store = MemoryStateStore(None)
    assert await ReviewRunner(store, build_review_graph()).run(uuid.uuid4()) == "missing"


# ---------- 创建 / 查询 ----------


class MemoryContracts:
    def __init__(self, *contracts: Contract) -> None:
        self.rows = {c.id: c for c in contracts}

    async def get(self, tenant_id: uuid.UUID, contract_id: uuid.UUID) -> Contract | None:
        c = self.rows.get(contract_id)
        return c if c and c.tenant_id == tenant_id else None

    async def find_by_sha256(self, tenant_id: uuid.UUID, sha256: str) -> Contract | None:
        return None

    async def add(self, contract: Contract) -> Contract:
        raise NotImplementedError


class MemoryTasks:
    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, ReviewTask] = {}

    async def add(self, task: ReviewTask) -> ReviewTask:
        saved = replace(task, created_at=datetime.now(UTC))
        self.rows[task.id] = saved
        return saved

    async def get(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> ReviewTask | None:
        t = self.rows.get(task_id)
        return t if t and t.tenant_id == tenant_id else None

    async def fail(self, task_id: uuid.UUID, error_code: int, error_message: str) -> None:
        self.rows[task_id] = replace(
            self.rows[task_id], status="failed", error_code=error_code, error_message=error_message
        )


class MemoryQueue:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[uuid.UUID, str]] = []
        self.fail = fail

    def enqueue(self, task_id: uuid.UUID, trace_id: str) -> None:
        if self.fail:
            raise ConnectionError("broker down")
        self.sent.append((task_id, trace_id))


class Recorder:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []
        self.commits = 0

    async def record(self, event: AuditEvent) -> None:
        self.events.append(event)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        pass


def _contract(tenant: uuid.UUID = TENANT) -> Contract:
    return Contract(
        id=uuid.uuid4(),
        tenant_id=tenant,
        title="t",
        file_key="k",
        file_type="docx",
        file_sha256="0" * 64,
        uploaded_by=USER,
    )


def _svc(contract: Contract, queue: MemoryQueue) -> tuple[ReviewService, MemoryTasks, Recorder]:
    tasks, rec = MemoryTasks(), Recorder()
    return ReviewService(MemoryContracts(contract), tasks, queue, rec, rec), tasks, rec


async def test_create_review_is_pending_enqueued_with_trace_and_audited() -> None:
    contract, queue = _contract(), MemoryQueue()
    svc, _, rec = _svc(contract, queue)
    token = set_trace_id("trace-create-1")
    try:
        task = await svc.create(ACTOR, contract.id, checklist_version="2025.06")
    finally:
        reset_trace_id(token)
    assert (task.status, task.progress, task.checklist_version) == ("pending", 0, "2025.06")
    assert queue.sent == [(task.id, "trace-create-1")]
    assert [e.action for e in rec.events] == ["create_review"]
    assert rec.commits == 1


async def test_create_review_for_other_tenants_contract_is_404() -> None:
    contract = _contract(tenant=uuid.uuid4())
    svc, tasks, _ = _svc(contract, MemoryQueue())
    with pytest.raises(AppError) as exc:
        await svc.create(ACTOR, contract.id)
    assert exc.value.code == 10004
    assert tasks.rows == {}


async def test_enqueue_failure_marks_task_failed() -> None:
    contract = _contract()
    svc, tasks, rec = _svc(contract, MemoryQueue(fail=True))
    with pytest.raises(AppError) as exc:
        await svc.create(ACTOR, contract.id)
    assert exc.value.code == 10000
    (task,) = tasks.rows.values()
    assert task.status == "failed"
    assert rec.commits == 2


def test_review_endpoints(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    contract, queue = _contract(), MemoryQueue()
    svc, _, _ = _svc(contract, queue)
    app = create_app(settings, storage=InMemoryStorage(), readiness_checks=[], queue=queue)
    app.dependency_overrides[get_review_service] = lambda: svc
    principal = Principal(sub=str(USER), tenant_id=str(TENANT), role="legal_staff")
    token = issue_token(principal, settings.jwt_secret.get_secret_value(), 5)[0]
    headers = {"Authorization": f"Bearer {token}"}
    client = TestClient(app)
    created = client.post(
        "/api/v1/reviews", headers=headers, json={"contract_id": str(contract.id)}
    )
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    assert (data["status"], data["progress"]) == ("pending", 0)
    got = client.get(f"/api/v1/reviews/{data['id']}", headers=headers)
    assert got.json()["data"]["id"] == data["id"]
    missing = client.get(f"/api/v1/reviews/{uuid.uuid4()}", headers=headers)
    assert (missing.status_code, missing.json()["code"]) == (404, 10004)
    bad = client.post("/api/v1/reviews", headers=headers, json={"contract_id": str(uuid.uuid4())})
    assert bad.status_code == 404
