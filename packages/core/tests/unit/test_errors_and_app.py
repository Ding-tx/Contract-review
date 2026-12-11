import asyncio

import pytest
from adp_core.errors import AppError, error_spec, register_error_codes
from adp_core.fastapi import TRACE_HEADER, ReadinessCheck, create_base_app, ok
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel


class Item(BaseModel):
    name: str


async def _ok_check() -> None:
    return None


async def _bad_check() -> None:
    raise ConnectionError("postgresql://adp:secret@pg:5432/adp")


async def _slow_check() -> None:
    await asyncio.sleep(1)


def _app(checks: list[ReadinessCheck] | None = None) -> FastAPI:
    app = create_base_app("demo", readiness_checks=checks or [])

    @app.get("/items/{item_id}")
    async def get_item(item_id: str) -> dict[str, object]:
        if item_id == "missing":
            raise AppError(10004)
        if item_id == "boom":
            raise RuntimeError("secret stack detail")
        return ok({"id": item_id})

    @app.post("/items")
    async def create_item(item: Item) -> dict[str, object]:
        return ok(item.model_dump())

    return app


def _client(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def test_success_envelope() -> None:
    resp = _client(_app()).get("/items/a", headers={TRACE_HEADER: "t-1"})
    assert resp.status_code == 200
    assert resp.json() == {"code": 0, "message": "ok", "data": {"id": "a"}, "trace_id": "t-1"}


def test_app_error_10004_maps_to_404_envelope() -> None:
    resp = _client(_app()).get("/items/missing", headers={TRACE_HEADER: "t-2"})
    assert resp.status_code == 404
    assert resp.json() == {
        "code": 10004,
        "message": "资源不存在",
        "data": None,
        "trace_id": "t-2",
    }


def test_unknown_exception_returns_500_without_stack() -> None:
    resp = _client(_app()).get("/items/boom")
    assert resp.status_code == 500
    body = resp.json()
    assert body["code"] == 10000
    assert body["data"] is None
    assert body["trace_id"] == resp.headers[TRACE_HEADER]
    assert "secret stack detail" not in resp.text
    assert "Traceback" not in resp.text


def test_validation_error_is_10001() -> None:
    resp = _client(_app()).post("/items", json={})
    assert resp.status_code == 400
    assert resp.json()["code"] == 10001
    assert "body.name" in resp.json()["message"]


def test_unknown_route_is_10004() -> None:
    resp = _client(_app()).get("/nope")
    assert resp.status_code == 404
    assert resp.json()["code"] == 10004


def test_healthz() -> None:
    resp = _client(_app([ReadinessCheck("pg", _bad_check)])).get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["data"] == {"status": "ok"}


def test_readyz_all_pass() -> None:
    resp = _client(_app([ReadinessCheck("pg", _ok_check)])).get("/readyz")
    assert resp.status_code == 200
    assert resp.json()["data"] == {"status": "ready", "failed": [], "checks": {"pg": "ok"}}


def test_readyz_lists_failed_checks_with_503() -> None:
    checks = [
        ReadinessCheck("postgres", _ok_check),
        ReadinessCheck("redis", _bad_check),
        ReadinessCheck("minio", _slow_check, timeout_s=0.05),
    ]
    resp = _client(_app(checks)).get("/readyz")
    assert resp.status_code == 503
    data = resp.json()["data"]
    assert data["status"] == "not_ready"
    assert data["failed"] == ["redis", "minio"]
    assert data["checks"] == {"postgres": "ok", "redis": "ConnectionError", "minio": "timeout"}
    assert "secret" not in resp.text


def test_register_business_code() -> None:
    register_error_codes({39001: (413, "示例：文件过大")})
    err = AppError(39001)
    assert (err.http_status, err.message) == (413, "示例：文件过大")
    register_error_codes({39001: (413, "示例：文件过大")})  # 幂等
    with pytest.raises(ValueError, match="39001"):
        register_error_codes({39001: (400, "冲突")})


def test_unregistered_code_defaults_to_500() -> None:
    assert error_spec(49999).http_status == 500
    assert AppError(10001, "自定义").message == "自定义"


def test_openapi_lists_health_endpoints_and_login_envelope() -> None:
    from adp_core.auth import install_auth
    from adp_core.settings import BaseServiceSettings

    app = _app([])
    install_auth(app, BaseServiceSettings(_env_file=None), lambda: None)
    doc = app.openapi()
    assert "/healthz" in doc["paths"]
    assert "503" in doc["paths"]["/readyz"]["get"]["responses"]
    ref = doc["paths"]["/api/v1/auth/login"]["post"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["$ref"]
    envelope = doc["components"]["schemas"][ref.rsplit("/", 1)[1]]
    assert set(envelope["required"]) == {"code", "message", "trace_id"}
