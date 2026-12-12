"""CR-21：意见列表与反馈（以最近一次为准、edit 必须带文本、租户隔离）。"""

import uuid

import pytest
from adp_core.errors import AppError
from adp_core.storage import InMemoryStorage
from contract_review.domain.findings import Finding
from contract_review.domain.models import Actor, AuditEvent, ReviewTask
from contract_review.domain.results import Feedback, ResultService, StoredFinding

TENANT = uuid.uuid4()
ACTOR = Actor(user_id=uuid.uuid4(), tenant_id=TENANT)
TASK = ReviewTask(id=uuid.uuid4(), tenant_id=TENANT, contract_id=uuid.uuid4(),
                  created_by=uuid.uuid4(), status="succeeded")  # fmt: skip


def _finding(level: str) -> Finding:
    return Finding(source="checklist", checklist_item_id="X", verdict="risk",
                   risk_level=level, title="t", reason="r")  # fmt: skip


class Tasks:
    async def add(self, task: ReviewTask) -> ReviewTask:
        raise NotImplementedError

    async def get(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> ReviewTask | None:
        return TASK if (tenant_id, task_id) == (TENANT, TASK.id) else None

    async def fail(self, task_id: uuid.UUID, error_code: int, error_message: str) -> None:
        raise NotImplementedError

    async def cancel(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> bool:
        raise NotImplementedError


class Results:
    def __init__(self) -> None:
        self.items = [StoredFinding(uuid.uuid4(), _finding(lv)) for lv in ("high", "low")]
        self.feedback: list[tuple[uuid.UUID, Feedback]] = []

    async def annotated_key(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> str | None:
        return None

    async def list_findings(
        self, tenant_id: uuid.UUID, task_id: uuid.UUID, risk_level: str | None = None
    ) -> list[StoredFinding]:
        latest = {fb.finding_id: fb.action for _, fb in self.feedback}
        return [
            StoredFinding(i.id, i.finding, latest.get(i.id))
            for i in self.items
            if risk_level is None or i.finding.risk_level == risk_level
        ]

    async def finding_exists(self, tenant_id: uuid.UUID, finding_id: uuid.UUID) -> bool:
        return tenant_id == TENANT and any(i.id == finding_id for i in self.items)

    async def add_feedback(self, tenant_id: uuid.UUID, feedback: Feedback) -> None:
        self.feedback.append((tenant_id, feedback))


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


def _svc() -> tuple[ResultService, Results, Recorder]:
    results, rec = Results(), Recorder()
    return ResultService(Tasks(), results, InMemoryStorage(), rec, rec), results, rec


async def test_list_and_filter() -> None:
    svc, _, rec = _svc()
    assert len(await svc.list_findings(ACTOR, TASK.id)) == 2
    (high,) = await svc.list_findings(ACTOR, TASK.id, "high")
    assert high.finding.risk_level == "high"
    assert [(e.action, e.target_id) for e in rec.events] == [("view_findings", TASK.id)] * 2
    other = Actor(user_id=ACTOR.user_id, tenant_id=uuid.uuid4())
    with pytest.raises(AppError) as exc:
        await svc.list_findings(other, TASK.id)
    assert exc.value.code == 10004


async def test_feedback_latest_wins_and_audited() -> None:
    svc, results, rec = _svc()
    fid = results.items[0].id
    await svc.feedback(ACTOR, fid, "accept", reason=" 同意 ")
    await svc.feedback(ACTOR, fid, "edit", edited_text="改为分期付款", reason="")
    listed = {i.id: i.feedback for i in await svc.list_findings(ACTOR, TASK.id)}
    assert listed[fid] == "edit"
    first, second = (fb for _, fb in results.feedback)
    assert (first.reason, first.edited_text) == ("同意", None)
    assert (second.edited_text, second.reason) == ("改为分期付款", None)
    assert [e.action for e in rec.events] == ["feedback_accept", "feedback_edit", "view_findings"]
    assert rec.commits == 3


@pytest.mark.parametrize("text", [None, "", "   "])
async def test_edit_requires_text(text: str | None) -> None:
    svc, results, _ = _svc()
    with pytest.raises(AppError) as exc:
        await svc.feedback(ACTOR, results.items[0].id, "edit", edited_text=text)
    assert exc.value.code == 10001
    assert results.feedback == []


async def test_feedback_unknown_or_other_tenant_is_404() -> None:
    svc, results, _ = _svc()
    with pytest.raises(AppError) as exc:
        await svc.feedback(ACTOR, uuid.uuid4(), "accept")
    assert exc.value.code == 10004
    other = Actor(user_id=ACTOR.user_id, tenant_id=uuid.uuid4())
    with pytest.raises(AppError):
        await svc.feedback(other, results.items[0].id, "reject")


# ---------- CR-25：审查用原文 ----------


async def test_document_requires_parsed_and_audits() -> None:
    import json
    from dataclasses import replace

    results, rec = Results(), Recorder()
    files = InMemoryStorage()
    parsed = {"blocks": [{"block_id": "b-0001", "type": "paragraph", "text": "x", "page": 1}],
              "clauses": []}  # fmt: skip
    await files.put("k/parsed.json", json.dumps(parsed).encode(), "application/json")

    class ParsedTasks(Tasks):
        def __init__(self, task: ReviewTask) -> None:
            self.task = task

        async def get(self, tenant_id: uuid.UUID, task_id: uuid.UUID) -> ReviewTask | None:
            ok = (tenant_id, task_id) == (TENANT, self.task.id)
            return self.task if ok else None

    pending = ResultService(ParsedTasks(replace(TASK, status="parsing")), results, files, rec, rec)
    with pytest.raises(AppError) as exc:
        await pending.document(ACTOR, TASK.id)
    assert exc.value.code == 30006
    done = replace(TASK, status="reviewing", parsed_ref="k/parsed.json")
    svc = ResultService(ParsedTasks(done), results, files, rec, rec)
    assert await svc.document(ACTOR, TASK.id) == parsed
    assert [e.action for e in rec.events] == ["view_document"]
    with pytest.raises(AppError) as exc:
        await svc.document(Actor(user_id=ACTOR.user_id, tenant_id=uuid.uuid4()), TASK.id)
    assert exc.value.code == 10004
