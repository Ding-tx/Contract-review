import time

import jwt
import pytest
from adp_core.auth import (
    Principal,
    UserRecord,
    decode_token,
    hash_password,
    install_auth,
    issue_token,
    require_role,
    require_service_token,
    verify_password,
)
from adp_core.auth import deps as auth_deps
from adp_core.errors import AppError
from adp_core.fastapi import create_base_app
from adp_core.settings import BaseServiceSettings
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

SECRET = "unit-test-secret-0123456789abcdef"
TENANT = "00000000-0000-0000-0000-000000000001"


class MemoryUserStore:
    def __init__(self, *users: UserRecord) -> None:
        self.users = {u.username: u for u in users}

    async def get_by_username(self, username: str) -> UserRecord | None:
        return self.users.get(username)


STORE = MemoryUserStore(
    UserRecord("u-1", TENANT, "alice", hash_password("right-pw"), "legal_staff", True),
    UserRecord("u-2", TENANT, "bob", hash_password("pw"), "legal_staff", False),
)


def _settings(expire_min: int = 30) -> BaseServiceSettings:
    return BaseServiceSettings(
        _env_file=None, jwt_secret=SecretStr(SECRET), jwt_expire_min=expire_min
    )


def _app(expire_min: int = 30) -> FastAPI:
    app = create_base_app("auth-demo")
    install_auth(app, _settings(expire_min), lambda: STORE)

    @app.get("/admin-only")
    async def admin_only(p: Principal = Depends(require_role("admin"))) -> dict[str, str]:  # noqa: B008
        return {"sub": p.sub}

    @app.get("/staff")
    async def staff(
        p: Principal = Depends(require_role("admin", "legal_staff")),  # noqa: B008
    ) -> dict[str, str]:
        return {"sub": p.sub, "role": p.role}

    @app.get("/internal")
    async def internal(
        p: Principal = Depends(require_service_token("DEMO_SERVICE_TOKENS")),  # noqa: B008
    ) -> dict[str, str]:
        return {"role": p.role, "tenant": p.tenant_id}

    return app


def _login(client: TestClient, username: str, password: str):  # type: ignore[no-untyped-def]
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_password_hash_roundtrip() -> None:
    h = hash_password("pw")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "pw")
    assert not verify_password(h, "nope")
    assert not verify_password("not-a-hash", "pw")


def test_login_success_returns_jwt_with_claims() -> None:
    client = TestClient(_app())
    resp = _login(client, "alice", "right-pw")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["role"] == "legal_staff"
    assert data["expires_in"] == 30 * 60
    claims = jwt.decode(data["access_token"], SECRET, algorithms=["HS256"])
    assert (claims["sub"], claims["tenant_id"], claims["role"]) == ("u-1", TENANT, "legal_staff")

    resp = client.get("/staff", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert resp.json() == {"sub": "u-1", "role": "legal_staff"}


@pytest.mark.parametrize(
    ("username", "password"), [("alice", "wrong"), ("nobody", "x"), ("bob", "pw")]
)
def test_login_wrong_password_unknown_or_inactive_user(username: str, password: str) -> None:
    resp = _login(TestClient(_app()), username, password)
    assert resp.status_code == 401
    assert resp.json()["code"] == 10002
    assert resp.json()["message"] == "用户名或密码错误"


def test_expired_token_rejected() -> None:
    token, _ = issue_token(Principal("u-1", TENANT, "admin"), SECRET, expire_min=-1)
    resp = TestClient(_app()).get("/admin-only", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401
    assert resp.json()["code"] == 10002
    assert resp.json()["message"] == "登录已过期"


def test_missing_or_tampered_token_rejected() -> None:
    client = TestClient(_app())
    assert client.get("/staff").json()["code"] == 10002
    forged = jwt.encode(
        {"sub": "x", "tenant_id": TENANT, "role": "admin", "exp": int(time.time()) + 60},
        "other-secret-0123456789abcdef0123",
        algorithm="HS256",
    )
    resp = client.get("/staff", headers={"Authorization": f"Bearer {forged}"})
    assert (resp.status_code, resp.json()["code"]) == (401, 10002)


def test_insufficient_role_is_403() -> None:
    client = TestClient(_app())
    token = _login(client, "alice", "right-pw").json()["data"]["access_token"]
    resp = client.get("/admin-only", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403
    assert resp.json()["code"] == 10003


def test_decode_token_requires_claims() -> None:
    token = jwt.encode({"sub": "x", "exp": int(time.time()) + 60}, SECRET, algorithm="HS256")
    with pytest.raises(AppError) as info:
        decode_token(token, SECRET)
    assert info.value.code == 10002


def test_service_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_SERVICE_TOKENS", "tok-a, tok-b")
    auth_deps._service_tokens.cache_clear()
    client = TestClient(_app())
    ok = client.get("/internal", headers={"Authorization": "Bearer tok-b"})
    assert ok.status_code == 200
    assert ok.json() == {"role": "service", "tenant": TENANT}
    bad = client.get("/internal", headers={"Authorization": "Bearer tok-c"})
    assert (bad.status_code, bad.json()["code"]) == (401, 10002)
    assert client.get("/internal").status_code == 401
    auth_deps._service_tokens.cache_clear()


def test_unknown_user_still_runs_password_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    """用户不存在时也要做一次哈希校验，避免通过响应时间枚举用户名。"""
    from adp_core.auth import router as auth_router

    calls: list[str] = []
    real = auth_router.verify_password  # type: ignore[attr-defined]

    def spy(password_hash: str, password: str) -> bool:
        calls.append(password_hash)
        return real(password_hash, password)

    monkeypatch.setattr(auth_router, "verify_password", spy)
    resp = _login(TestClient(_app()), "nobody", "x")
    assert resp.status_code == 401
    assert len(calls) == 1
    assert calls[0].startswith("$argon2id$")


def test_overlong_credentials_rejected_before_hashing() -> None:
    resp = _login(TestClient(_app()), "alice", "x" * 1025)
    assert resp.status_code == 400
    assert resp.json()["code"] == 10001
