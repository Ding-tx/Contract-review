"""CR-04：上传用例（去重、存储路径、审计、并发去重、失败清理）与上传接口。"""

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from adp_core.auth import Principal, issue_token
from adp_core.errors import AppError
from adp_core.storage import InMemoryStorage
from contract_review.api.deps import get_contract_service
from contract_review.domain.contracts import ContractService
from contract_review.domain.models import Actor, AuditEvent, Contract
from contract_review.domain.ports import DuplicateContractError
from contract_review.main import create_app
from contract_review.settings import Settings
from fastapi.testclient import TestClient

TENANT = uuid.UUID("00000000-0000-0000-0000-000000000001")
USER = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
MB = 1 << 20


class MemoryContracts:
    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, Contract] = {}
        self.race_with: Contract | None = None  # 模拟并发：add 时另一请求已写入
        self.fail_add = False

    async def get(self, tenant_id: uuid.UUID, contract_id: uuid.UUID) -> Contract | None:
        c = self.rows.get(contract_id)
        return c if c and c.tenant_id == tenant_id else None

    async def find_by_sha256(self, tenant_id: uuid.UUID, sha256: str) -> Contract | None:
        for c in self.rows.values():
            if c.tenant_id == tenant_id and c.file_sha256 == sha256:
                return c
        return None

    async def add(self, contract: Contract) -> Contract:
        if self.fail_add:
            raise RuntimeError("db down")
        if self.race_with is not None:
            self.rows[self.race_with.id] = self.race_with
            raise DuplicateContractError
        saved = replace(contract, created_at=datetime.now(UTC))
        self.rows[contract.id] = saved
        return saved

    async def list(
        self, tenant_id: uuid.UUID, *, page: int, page_size: int, keyword: str | None = None
    ) -> tuple[list[Contract], int]:
        rows = [c for c in self.rows.values() if c.tenant_id == tenant_id]
        rows = [c for c in rows if not keyword or keyword.lower() in c.title.lower()]
        rows.sort(key=lambda c: c.created_at or datetime.min.replace(tzinfo=UTC), reverse=True)
        start = (page - 1) * page_size
        return rows[start : start + page_size], len(rows)


class MemoryAudit:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def record(self, event: AuditEvent) -> None:
        self.events.append(event)


class MemoryUow:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


@pytest.fixture
def parts() -> tuple[MemoryContracts, InMemoryStorage, MemoryAudit, MemoryUow]:
    return MemoryContracts(), InMemoryStorage(), MemoryAudit(), MemoryUow()


def _service(parts: Any, max_bytes: int = MB) -> ContractService:
    repo, files, audit, uow = parts
    return ContractService(repo, files, audit, uow, max_bytes=max_bytes, max_pages=200)


ACTOR = Actor(user_id=USER, tenant_id=TENANT, ip="10.0.0.8")


async def test_upload_stores_file_at_layout_key_and_audits(
    parts: Any, docx_bytes: Callable[..., bytes]
) -> None:
    _, files, audit, uow = parts
    data = docx_bytes(pages=5)
    c = await _service(parts).upload(ACTOR, "采购合同.docx", data, stance="party_a")
    assert c.file_key == f"{TENANT}/contracts/{c.id}/original.docx"
    assert files.objects[c.file_key][0] == data
    assert c.title == "采购合同"
    assert (c.page_count, c.stance, c.uploaded_by) == (5, "party_a", USER)
    assert c.id.version == 7
    assert [(e.action, e.target_id, e.user_id, e.ip) for e in audit.events] == [
        ("upload_contract", c.id, USER, "10.0.0.8")
    ]
    assert uow.commits == 1


async def test_same_file_twice_returns_same_contract(
    parts: Any, pdf_bytes: Callable[..., bytes]
) -> None:
    repo, files, audit, _ = parts
    data = pdf_bytes()
    first = await _service(parts).upload(ACTOR, "a.pdf", data)
    second = await _service(parts).upload(ACTOR, "改名了.pdf", data, title="另一个标题")
    assert second.id == first.id
    assert len(repo.rows) == 1
    assert len(files.objects) == 1
    assert [e.action for e in audit.events] == ["upload_contract", "upload_contract_reused"]


async def test_same_file_other_tenant_is_separate(
    parts: Any, pdf_bytes: Callable[..., bytes]
) -> None:
    data = pdf_bytes()
    a = await _service(parts).upload(ACTOR, "a.pdf", data)
    other = Actor(user_id=USER, tenant_id=uuid.uuid4())
    b = await _service(parts).upload(other, "a.pdf", data)
    assert a.id != b.id
    assert b.file_key.startswith(f"{other.tenant_id}/")


async def test_concurrent_duplicate_removes_orphan_object(
    parts: Any, pdf_bytes: Callable[..., bytes]
) -> None:
    repo, files, _, uow = parts
    data = pdf_bytes()
    import hashlib

    winner = Contract(
        id=uuid.uuid4(),
        tenant_id=TENANT,
        title="w",
        file_key="k/winner",
        file_type="pdf",
        file_sha256=hashlib.sha256(data).hexdigest(),
        uploaded_by=USER,
    )
    repo.race_with = winner
    got = await _service(parts).upload(ACTOR, "a.pdf", data)
    assert got.id == winner.id
    assert files.objects == {}  # 本次写入的对象已删除
    assert uow.rollbacks == 1


async def test_db_failure_removes_object_and_reraises(
    parts: Any, pdf_bytes: Callable[..., bytes]
) -> None:
    repo, files, audit, _ = parts
    repo.fail_add = True
    with pytest.raises(RuntimeError):
        await _service(parts).upload(ACTOR, "a.pdf", pdf_bytes())
    assert files.objects == {}
    assert audit.events == []


async def test_invalid_file_writes_nothing(parts: Any) -> None:
    repo, files, audit, _ = parts
    with pytest.raises(AppError) as exc:
        await _service(parts).upload(ACTOR, "报价.xlsx", b"PK\x03\x04")
    assert exc.value.code == 30001
    assert (repo.rows, files.objects, audit.events) == ({}, {}, [])


# ---------- 接口 ----------


def _client(make_settings: Callable[..., Settings], parts: Any) -> tuple[TestClient, str]:
    settings = make_settings(max_file_mb=1)
    app = create_app(settings, storage=parts[1], readiness_checks=[])
    app.dependency_overrides[get_contract_service] = lambda: _service(parts)
    principal = Principal(sub=str(USER), tenant_id=str(TENANT), role="legal_staff")
    token = issue_token(principal, settings.jwt_secret.get_secret_value(), 5)[0]
    return TestClient(app), token


def test_upload_endpoint_returns_contract_and_is_idempotent(
    make_settings: Callable[..., Settings], parts: Any, docx_bytes: Callable[..., bytes]
) -> None:
    client, token = _client(make_settings, parts)
    headers = {"Authorization": f"Bearer {token}"}
    files = {"file": ("采购合同.docx", docx_bytes(pages=3))}
    r1 = client.post("/api/v1/contracts", headers=headers, files=files, data={"stance": "party_b"})
    r2 = client.post("/api/v1/contracts", headers=headers, files=files)
    assert r1.status_code == 200, r1.text
    body = r1.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["file_type"] == "docx"
    assert data["stance"] == "party_b"
    assert data["page_count"] == 3
    assert data["latest_task_id"] is None
    assert r2.json()["data"]["id"] == data["id"]


@pytest.mark.parametrize(
    ("filename", "content_key", "status", "code"),
    [
        ("报价.xlsx", "docx", 400, 30001),
        ("big.pdf", "big", 413, 30005),
        ("加密.docx", "encrypted", 422, 30002),
    ],
)
def test_upload_endpoint_ac7_errors(
    make_settings: Callable[..., Settings],
    parts: Any,
    docx_bytes: Callable[..., bytes],
    pdf_bytes: Callable[..., bytes],
    filename: str,
    content_key: str,
    status: int,
    code: int,
) -> None:
    from contract_review.domain.files import OLE_MAGIC

    content = {
        "docx": docx_bytes(),
        "big": pdf_bytes() + b"0" * (MB + 1),
        "encrypted": OLE_MAGIC + b"\x00" * 64,
    }[content_key]
    client, token = _client(make_settings, parts)
    r = client.post(
        "/api/v1/contracts",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": (filename, content)},
    )
    assert r.status_code == status
    assert r.json()["code"] == code
    assert parts[1].objects == {}


def test_upload_rejects_unknown_contract_type(
    make_settings: Callable[..., Settings], parts: Any, docx_bytes: Callable[..., bytes]
) -> None:
    client, token = _client(make_settings, parts)
    r = client.post(
        "/api/v1/contracts",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("a.docx", docx_bytes())},
        data={"contract_type": "unknown"},
    )
    assert r.status_code == 400
    assert r.json()["code"] == 10001


# ---------- CR-25：列表与详情 ----------


async def test_list_filters_by_tenant_and_keyword_and_get_audits(
    parts: Any, docx_bytes: Callable[..., bytes]
) -> None:
    svc = _service(parts)
    a = await svc.upload(ACTOR, "采购合同A.docx", docx_bytes(pages=1))
    await svc.upload(ACTOR, "租赁合同B.docx", docx_bytes(pages=2))
    other = Actor(user_id=USER, tenant_id=uuid.uuid4())
    await svc.upload(other, "采购合同C.docx", docx_bytes(pages=3))
    items, total = await svc.list(ACTOR, page=1, page_size=20)
    assert total == 2 and {c.title for c in items} == {"采购合同A", "租赁合同B"}
    items, total = await svc.list(ACTOR, keyword=" 采购 ")
    assert (total, [c.id for c in items]) == (1, [a.id])
    page2, total = await svc.list(ACTOR, page=2, page_size=1)
    assert total == 2 and len(page2) == 1
    audit = parts[2]
    before = len(audit.events)
    assert (await svc.get(ACTOR, a.id)).id == a.id
    assert [(e.action, e.target_id) for e in audit.events[before:]] == [("view_contract", a.id)]
    with pytest.raises(AppError) as exc:
        await svc.get(other, a.id)
    assert exc.value.code == 10004
