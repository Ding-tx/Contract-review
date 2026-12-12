"""CR-03：契约中的业务路由都已注册；未实现的返回 501 + 10010，未登录 401，角色不足 403。"""

import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from adp_core.auth import Principal, issue_token
from adp_core.storage import InMemoryStorage
from contract_review.main import create_app
from contract_review.settings import Settings
from fastapi.testclient import TestClient

CONTRACT = Path(__file__).resolve().parents[4] / "contracts" / "contract-review" / "openapi.yaml"
IMPLEMENTED: set[tuple[str, str]] = {
    ("POST", "/api/v1/auth/login"),
    ("GET", "/healthz"),
    ("GET", "/readyz"),
    ("POST", "/api/v1/contracts"),  # CR-04
    ("POST", "/api/v1/reviews"),  # CR-05
    ("GET", "/api/v1/reviews/{task_id}"),  # CR-05
    ("POST", "/api/v1/checklists"),  # CR-12
    ("GET", "/api/v1/checklists"),  # CR-12
    ("GET", "/api/v1/reviews/{task_id}/annotated.docx"),  # CR-20
    ("GET", "/api/v1/reviews/{task_id}/findings"),  # CR-21
    ("POST", "/api/v1/findings/{finding_id}/feedback"),  # CR-21
    ("POST", "/api/v1/reviews/{task_id}/cancel"),  # CR-22
    ("GET", "/api/v1/contracts"),  # CR-25
    ("GET", "/api/v1/contracts/{contract_id}"),  # CR-25
    ("GET", "/api/v1/reviews/{task_id}/document"),  # CR-25
}
"""已实现的接口（后续任务实现一个就加一个）。"""


def _operations() -> list[tuple[str, str]]:
    doc = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    ops = []
    for path, item in doc["paths"].items():
        for method in ("get", "post", "put", "patch", "delete"):
            if method in item:
                ops.append((method.upper(), path))
    return ops


def _url(path: str) -> str:
    return (
        path.replace("{contract_id}", str(uuid.uuid4()))
        .replace("{task_id}", str(uuid.uuid4()))
        .replace("{finding_id}", str(uuid.uuid4()))
    )


def _token(settings: Settings, role: str) -> str:
    principal = Principal(sub=str(uuid.uuid4()), tenant_id=settings.default_tenant_id, role=role)
    return issue_token(principal, settings.jwt_secret.get_secret_value(), 5)[0]


def _request(client: TestClient, method: str, path: str, token: str | None) -> Any:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    kwargs: dict[str, Any] = {"headers": headers}
    if method == "POST" and path == "/api/v1/contracts":
        kwargs["files"] = {"file": ("a.docx", b"x")}
    elif method == "POST" and path == "/api/v1/checklists":
        kwargs["files"] = {"file": ("c.yaml", b"x: 1")}
    elif path == "/api/v1/reviews":
        kwargs["json"] = {"contract_id": str(uuid.uuid4())}
    elif path.endswith("/feedback"):
        kwargs["json"] = {"action": "accept"}
    return client.request(method, _url(path), **kwargs)


PENDING = [op for op in _operations() if op not in IMPLEMENTED]


@pytest.fixture
def app_client(make_settings: Callable[..., Settings]) -> tuple[TestClient, Settings]:
    settings = make_settings()
    app = create_app(settings, storage=InMemoryStorage(), readiness_checks=[])
    return TestClient(app), settings


@pytest.mark.parametrize(("method", "path"), PENDING)
def test_pending_routes_return_501(
    app_client: tuple[TestClient, Settings], method: str, path: str
) -> None:
    client, settings = app_client
    resp = _request(client, method, path, _token(settings, "admin"))
    assert resp.status_code == 501, resp.text
    assert resp.json()["code"] == 10010


@pytest.mark.parametrize(("method", "path"), PENDING)
def test_business_routes_require_login(
    app_client: tuple[TestClient, Settings], method: str, path: str
) -> None:
    client, _ = app_client
    resp = _request(client, method, path, None)
    assert resp.status_code == 401
    assert resp.json()["code"] == 10002


def test_checklist_import_requires_lead_role(app_client: tuple[TestClient, Settings]) -> None:
    client, settings = app_client
    resp = _request(client, "POST", "/api/v1/checklists", _token(settings, "legal_staff"))
    assert resp.status_code == 403
    assert resp.json()["code"] == 10003


def test_invalid_uuid_path_is_400(app_client: tuple[TestClient, Settings]) -> None:
    client, settings = app_client
    resp = client.get(
        "/api/v1/reviews/not-a-uuid",
        headers={"Authorization": f"Bearer {_token(settings, 'admin')}"},
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == 10001


def test_upload_requires_login(app_client: tuple[TestClient, Settings]) -> None:
    client, _ = app_client
    resp = _request(client, "POST", "/api/v1/contracts", None)
    assert resp.status_code == 401
