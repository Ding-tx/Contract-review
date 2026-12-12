"""CR-12：清单 YAML 校验、导入与激活。"""

import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from adp_core.auth import Principal, issue_token
from adp_core.errors import AppError
from adp_core.storage import InMemoryStorage
from contract_review.api import deps
from contract_review.domain.checklists import (
    Checklist,
    ChecklistService,
    parse_checklist,
)
from contract_review.domain.models import Actor, AuditEvent
from contract_review.main import create_app
from contract_review.settings import Settings
from fastapi.testclient import TestClient

SEED = Path(__file__).resolve().parents[4] / "deploy" / "seed" / "contract-review" / "checklists"
VALID = """
contract_type: purchase
version: "2026.01"
items:
  - id: PUR-007
    name: 违约责任对等性
    description: 双方违约责任是否对等
    locate_hints: [违约, 违约金]
    stance_sensitive: true
    critical: true
    needs_law: true
    risk_rules: 不对等 → 高
  - id: PUR-012
    name: 质量标准与验收
    description: 是否约定验收
    locate_hints: [验收]
"""


def _invalid(text: str) -> str:
    with pytest.raises(AppError) as exc:
        parse_checklist(text)
    assert exc.value.code == 30007
    assert exc.value.http_status == 422
    return exc.value.message


@pytest.mark.parametrize("path", sorted(SEED.glob("*.yaml")), ids=lambda p: p.stem)
def test_seed_checklists_valid(path: Path) -> None:
    spec = parse_checklist(path.read_bytes())
    assert spec.contract_type == path.stem
    assert 3 <= len(spec.items)


def test_all_contract_types_have_seed_checklist() -> None:
    from contract_review.domain.classify import CONTRACT_TYPES

    assert {p.stem for p in SEED.glob("*.yaml")} == set(CONTRACT_TYPES)


def test_parse_valid_defaults() -> None:
    spec = parse_checklist(VALID)
    second = spec.item("PUR-012")
    assert second is not None
    assert (second.critical, second.needs_law, second.risk_rules) == (False, False, None)


@pytest.mark.parametrize("field", ["id", "name", "description", "locate_hints"])
def test_missing_item_field(field: str) -> None:
    lines = [ln for ln in VALID.splitlines() if not ln.strip().startswith(f"{field}:")]
    if field == "id":
        lines = [
            ln.replace("  - id: PUR-007", "  - name: x") if "PUR-007" in ln else ln
            for ln in VALID.splitlines()
        ]
        lines = [ln for ln in lines if "name: 违约责任对等性" not in ln]
    message = _invalid("\n".join(lines))
    assert "缺少必填字段" in message
    assert field in message


@pytest.mark.parametrize("field", ["contract_type", "version", "items"])
def test_missing_top_field(field: str) -> None:
    text = "\n".join(ln for ln in VALID.splitlines() if not ln.startswith(f"{field}:"))
    if field == "items":
        text = 'contract_type: purchase\nversion: "1"\n'
    assert field in _invalid(text)


def test_reports_all_errors() -> None:
    text = 'contract_type: purchase\nversion: "1"\nitems:\n  - id: X\n  - id: PUR-001\n'
    message = _invalid(text)
    assert "items.0.id" in message
    assert "items.1.name" in message
    assert "共" in message  # 超过 5 处只列前 5 处


@pytest.mark.parametrize(
    ("text", "expect"),
    [
        ("contract_type: [", "YAML 语法错误"),
        ("- a\n- b\n", "顶层必须是映射"),
        (VALID.replace("purchase", "insurance"), "contract_type"),
        (VALID.replace("PUR-012", "PUR-007"), "重复"),
        (VALID.replace("PUR-012", "pur12"), "格式"),
        (VALID.replace("    locate_hints: [验收]", "    locate_hints: []"), "locate_hints"),
        (
            VALID.replace("    locate_hints: [验收]", "    locate_hints: [验收]\n    owner: x"),
            "owner",
        ),
    ],
)
def test_invalid_yaml(text: str, expect: str) -> None:
    assert expect in _invalid(text)


def test_aliases_rejected() -> None:
    bomb = "a: &a [x, x]\nb: &b [*a, *a]\nc: &c [*b, *b]\n" + VALID
    assert "别名" in _invalid(bomb)


def test_too_many_items() -> None:
    items = "".join(
        f"  - id: PUR-{i:03d}\n    name: n\n    description: d\n    locate_hints: [x]\n"
        for i in range(201)
    )
    assert "items" in _invalid(f'contract_type: purchase\nversion: "1"\nitems:\n{items}')


def test_too_large() -> None:
    assert "1MB" in _invalid("#" * ((1 << 20) + 1))


class MemoryRepo:
    def __init__(self) -> None:
        self.rows: dict[tuple[uuid.UUID, str, str], Checklist] = {}

    async def upsert(self, checklist: Checklist, source_yaml: str) -> Checklist:
        key = (checklist.tenant_id, checklist.contract_type, checklist.version)
        old = self.rows.get(key)
        if old is not None:
            old.spec = checklist.spec
            return old
        self.rows[key] = checklist
        return checklist

    async def activate(
        self, tenant_id: uuid.UUID, contract_type: str, checklist_id: uuid.UUID
    ) -> None:
        for (t, ct, _), c in self.rows.items():
            if t == tenant_id and ct == contract_type:
                c.is_active = c.id == checklist_id

    async def list(self, tenant_id: uuid.UUID) -> list[Checklist]:
        return [c for (t, _, _), c in self.rows.items() if t == tenant_id]

    async def get_active(self, tenant_id: uuid.UUID, contract_type: str) -> Checklist | None:
        return next(
            (
                c
                for (t, ct, _), c in self.rows.items()
                if t == tenant_id and ct == contract_type and c.is_active
            ),
            None,
        )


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


async def test_service_import_activate_and_reimport() -> None:
    repo, rec = MemoryRepo(), Recorder()
    service = ChecklistService(repo, rec, rec)
    actor = Actor(user_id=uuid.uuid4(), tenant_id=uuid.uuid4())
    first = await service.import_yaml(actor, VALID.encode(), activate=True)
    assert first.is_active
    second = await service.import_yaml(
        actor, VALID.replace("2026.01", "2026.02").encode(), activate=True
    )
    assert second.is_active and not first.is_active
    assert (await service.active(actor.tenant_id, "purchase")) is second
    again = await service.import_yaml(
        actor, VALID.replace("2026.01", "2026.02").encode(), activate=False
    )
    assert again is second  # 同版本再次导入覆盖内容（幂等）
    assert len(await service.list(actor.tenant_id)) == 2
    assert [e.action for e in rec.events] == ["import_checklist"] * 3
    assert rec.commits == 3


async def test_service_rejects_invalid_without_writing() -> None:
    repo, rec = MemoryRepo(), Recorder()
    service = ChecklistService(repo, rec, rec)
    with pytest.raises(AppError):
        await service.import_yaml(Actor(uuid.uuid4(), uuid.uuid4()), b"items: []", activate=True)
    assert repo.rows == {} and rec.events == []


def _client(make_settings: Callable[..., Settings]) -> tuple[TestClient, Settings, MemoryRepo]:
    settings = make_settings()
    app = create_app(settings, storage=InMemoryStorage(), readiness_checks=[])
    repo, rec = MemoryRepo(), Recorder()
    app.dependency_overrides[deps.get_checklist_service] = lambda: ChecklistService(repo, rec, rec)
    return TestClient(app), settings, repo


def _auth(settings: Settings, role: str) -> dict[str, str]:
    principal = Principal(sub=str(uuid.uuid4()), tenant_id=settings.default_tenant_id, role=role)
    token = issue_token(principal, settings.jwt_secret.get_secret_value(), 5)[0]
    return {"Authorization": f"Bearer {token}"}


def test_api_import_and_list(make_settings: Callable[..., Settings]) -> None:
    client, settings, _ = _client(make_settings)
    lead = _auth(settings, "legal_lead")
    resp = client.post(
        "/api/v1/checklists",
        headers=lead,
        files={"file": ("p.yaml", VALID.encode())},
        data={"activate": "true"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert (data["contract_type"], data["version"], data["is_active"], data["item_count"]) == (
        "purchase", "2026.01", True, 2,
    )  # fmt: skip
    listed = client.get("/api/v1/checklists", headers=_auth(settings, "legal_staff"))
    assert [c["id"] for c in listed.json()["data"]["items"]] == [data["id"]]


def test_api_invalid_yaml_422(make_settings: Callable[..., Settings]) -> None:
    client, settings, repo = _client(make_settings)
    resp = client.post(
        "/api/v1/checklists",
        headers=_auth(settings, "admin"),
        files={"file": ("p.yaml", b"contract_type: purchase\n")},
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == 30007 and body["data"] is None
    assert "version" in body["message"]
    assert repo.rows == {}
