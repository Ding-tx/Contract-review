"""CR-05：状态图、执行器（状态流转与进度）、创建 / 查询任务；CR-22：取消与结束回调。"""

import hashlib
import hmac
import json
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from adp_core.auth import Principal, issue_token
from adp_core.errors import AppError
from adp_core.logging import reset_trace_id, set_trace_id
from adp_core.storage import InMemoryStorage
from contract_review.api.deps import get_review_service
from contract_review.domain.models import TERMINAL_STATUSES, Actor, AuditEvent, Contract, ReviewTask
from contract_review.domain.review.runner import ReviewRunner
from contract_review.domain.review.workflow import NODE_PROGRESS, ReviewState, build_review_graph
from contract_review.domain.reviews import ReviewService
from contract_review.infra.callback import HttpCallbackNotifier, callback_body, sign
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

    async def list(
        self, tenant_id: uuid.UUID, *, page: int, page_size: int, keyword: str | None = None
    ) -> tuple[list[Contract], int]:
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

    async def cancel(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> bool:
        t = self.rows.get(task_id)
        if t is None or t.tenant_id != tenant_id or t.status in TERMINAL_STATUSES:
            return False
        self.rows[task_id] = replace(t, status="cancelled", finished_at=datetime.now(UTC))
        return True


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


# ---------- CR-22 取消与回调 ----------

SECRET = "test-callback-secret"


def _cancel_svc() -> tuple[ReviewService, MemoryTasks, Recorder]:
    tasks, rec = MemoryTasks(), Recorder()
    return ReviewService(MemoryContracts(_contract()), tasks, MemoryQueue(), rec, rec), tasks, rec


# ---------- 取消：服务 ----------


@pytest.mark.parametrize("status", ["pending", "parsing", "reviewing", "exporting"])
async def test_cancel_unfinished_task(status: str) -> None:
    svc, tasks, rec = _cancel_svc()
    task = await tasks.add(_task(status=status))
    got = await svc.cancel(ACTOR, task.id)
    assert got.status == "cancelled"
    assert got.finished_at is not None
    assert [e.action for e in rec.events] == ["cancel_review"]
    assert rec.commits == 1


async def test_cancel_is_idempotent_for_cancelled_task() -> None:
    svc, tasks, rec = _cancel_svc()
    task = await tasks.add(_task(status="cancelled"))
    assert (await svc.cancel(ACTOR, task.id)).status == "cancelled"
    assert rec.events == []


@pytest.mark.parametrize("status", ["succeeded", "failed"])
async def test_cancel_finished_task_conflicts(status: str) -> None:
    svc, tasks, _ = _cancel_svc()
    task = await tasks.add(_task(status=status))
    with pytest.raises(AppError) as exc:
        await svc.cancel(ACTOR, task.id)
    assert exc.value.code == 10005


async def test_cancel_other_tenant_task_is_404() -> None:
    svc, tasks, _ = _cancel_svc()
    task = await tasks.add(replace(_task(), tenant_id=uuid.uuid4()))
    with pytest.raises(AppError) as exc:
        await svc.cancel(ACTOR, task.id)
    assert exc.value.code == 10004


def test_cancel_endpoint(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    svc, tasks, _ = _cancel_svc()
    app = create_app(settings, storage=InMemoryStorage(), readiness_checks=[], queue=MemoryQueue())
    app.dependency_overrides[get_review_service] = lambda: svc
    principal = Principal(sub=str(USER), tenant_id=str(TENANT), role="legal_staff")
    token = issue_token(principal, settings.jwt_secret.get_secret_value(), 5)[0]
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    running = _task(status="reviewing")
    done = _task(status="succeeded")
    tasks.rows.update({running.id: running, done.id: done})
    resp = client.post(f"/api/v1/reviews/{running.id}/cancel")
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["status"] == "cancelled"
    conflict = client.post(f"/api/v1/reviews/{done.id}/cancel")
    assert (conflict.status_code, conflict.json()["code"]) == (409, 10005)
    missing = client.post(f"/api/v1/reviews/{uuid.uuid4()}/cancel")
    assert missing.status_code == 404


# ---------- 取消：执行器在节点边界停止 ----------


class Notifier:
    def __init__(self) -> None:
        self.sent: list[ReviewTask] = []

    async def notify(self, task: ReviewTask) -> bool:
        self.sent.append(task)
        return True


async def test_runner_stops_at_next_node_boundary_after_cancel() -> None:
    store = MemoryStateStore(_task(callback_url="https://example.com/hook"))
    visited: list[str] = []

    async def classify(state: ReviewState) -> dict[str, Any]:
        visited.append("classify")
        assert store.task is not None
        store.task = replace(store.task, status="cancelled")  # 用户在此节点执行中取消
        return {}

    async def rule_check(state: ReviewState) -> dict[str, Any]:
        visited.append("rule_checks")
        return {}

    notifier = Notifier()
    graph = build_review_graph({"classify": classify, "rule_checks": rule_check})
    assert await ReviewRunner(store, graph, notifier).run(uuid.uuid4()) == "cancelled"
    assert visited == ["classify"]
    assert store.finished is None  # 不覆盖 cancelled
    assert [t.status for t in notifier.sent] == ["cancelled"]


async def test_runner_calls_back_once_after_finish() -> None:
    store = MemoryStateStore(_task(callback_url="https://example.com/hook"))

    class FinishingStore(MemoryStateStore):
        async def mark_finished(self, task_id: uuid.UUID, status: str, **kw: Any) -> None:
            await super().mark_finished(task_id, status, **kw)
            assert self.task is not None
            self.task = replace(self.task, status=status)  # type: ignore[arg-type]

    store = FinishingStore(store.task)
    notifier = Notifier()
    assert await ReviewRunner(store, build_review_graph(), notifier).run(uuid.uuid4()) == (
        "succeeded"
    )
    assert [t.status for t in notifier.sent] == ["succeeded"]
    # 重复投递：已结束任务直接跳过，不再回调
    assert await ReviewRunner(store, build_review_graph(), notifier).run(uuid.uuid4()) == (
        "succeeded"
    )
    assert len(notifier.sent) == 1


async def test_runner_without_callback_url_does_not_notify() -> None:
    notifier = Notifier()
    await ReviewRunner(MemoryStateStore(_task()), build_review_graph(), notifier).run(uuid.uuid4())
    assert notifier.sent == []


# ---------- 回调：HTTP ----------


def _done_task() -> ReviewTask:
    return _task(
        status="succeeded",
        progress=100,
        stats={"high": 1},
        callback_url="https://callback.example.com/review",
        finished_at=datetime(2026, 12, 12, tzinfo=UTC),
    )


async def test_callback_signs_exact_body() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    task = _done_task()
    notifier = HttpCallbackNotifier(SECRET, transport=httpx.MockTransport(handler))
    assert await notifier.notify(task) is True
    (req,) = seen
    body = req.content
    expected = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert req.headers["X-Signature"] == expected == sign(body, SECRET)
    assert req.headers["X-Event"] == "review.finished"
    payload = json.loads(body)
    assert payload["task_id"] == str(task.id)
    assert (payload["status"], payload["stats"]) == ("succeeded", {"high": 1})
    assert set(payload) == {
        "task_id",
        "contract_id",
        "status",
        "stats",
        "error_code",
        "error_message",
        "finished_at",
    }
    assert body == callback_body(task)


async def test_callback_retries_three_times_with_backoff() -> None:
    calls: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 2:
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(500)

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    notifier = HttpCallbackNotifier(
        SECRET, transport=httpx.MockTransport(handler), sleep=fake_sleep
    )
    assert await notifier.notify(_done_task()) is False
    assert len(calls) == 4
    assert sleeps == [1.0, 2.0, 4.0]


async def test_callback_succeeds_after_retry_and_ignores_redirect() -> None:
    codes = iter([302, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        code = next(codes)
        headers = {"Location": "http://169.254.169.254/"} if code == 302 else {}
        return httpx.Response(code, headers=headers)

    async def fake_sleep(s: float) -> None:
        pass

    notifier = HttpCallbackNotifier(
        SECRET, transport=httpx.MockTransport(handler), sleep=fake_sleep
    )
    assert await notifier.notify(_done_task()) is True


async def test_runner_notifies_task_cancelled_while_queued() -> None:
    notifier = Notifier()
    task = _task(status="cancelled", callback_url="https://example.com/hook")
    store = MemoryStateStore(task)
    assert await ReviewRunner(store, build_review_graph(), notifier).run(task.id) == "cancelled"
    assert store.history == []
    assert [t.status for t in notifier.sent] == ["cancelled"]
