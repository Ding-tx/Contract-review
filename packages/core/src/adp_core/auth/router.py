"""登录路由 ``POST /api/v1/auth/login``。"""

# 不使用 from __future__ import annotations：路由签名中的 Depends(user_store) 引用局部变量，
# 字符串化注解会让 FastAPI 无法解析依赖。

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Request
from pydantic import BaseModel, Field

from adp_core.auth.deps import AuthConfig, _auth_config
from adp_core.auth.security import Principal, hash_password, issue_token, verify_password
from adp_core.auth.store import UserStore
from adp_core.errors import UNAUTHENTICATED, AppError
from adp_core.fastapi.handlers import ok
from adp_core.fastapi.schemas import Envelope
from adp_core.logging import get_logger
from adp_core.settings import BaseServiceSettings

_log = get_logger(__name__)


_MAX_CREDENTIAL_LEN = 1024
_DUMMY_HASH = hash_password("adp-dummy-password-for-timing")
"""用户不存在时用它做一次校验，使响应时间与"密码错误"一致，避免枚举用户名。"""


class LoginRequest(BaseModel):
    """登录请求体（限制长度，防止超长口令拖慢 argon2）。"""

    username: str = Field(min_length=1, max_length=_MAX_CREDENTIAL_LEN)
    password: str = Field(min_length=1, max_length=_MAX_CREDENTIAL_LEN)


class LoginData(BaseModel):
    """登录成功返回的数据。"""

    access_token: str
    expires_in: int
    role: str


def make_auth_router(user_store: Callable[..., Any]) -> APIRouter:
    """创建登录路由；``user_store`` 是返回 ``UserStore`` 的 FastAPI 依赖。"""
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

    @router.post("/login", response_model=Envelope[LoginData], summary="登录，返回 JWT")
    async def login(
        body: LoginRequest,
        request: Request,
        store: Annotated[UserStore, Depends(user_store)],
    ) -> dict[str, Any]:
        config = _auth_config(request)
        user = await store.get_by_username(body.username)
        password_ok = verify_password(
            user.password_hash if user is not None else _DUMMY_HASH, body.password
        )
        if user is None or not user.is_active or not password_ok:
            _log.info("login_failed")
            raise AppError(UNAUTHENTICATED, "用户名或密码错误")
        token, expires_in = issue_token(
            Principal(sub=user.id, tenant_id=user.tenant_id, role=user.role),
            config.jwt_secret,
            config.jwt_expire_min,
        )
        _log.info("login_succeeded", user_id=user.id, role=user.role)
        return ok(LoginData(access_token=token, expires_in=expires_in, role=user.role).model_dump())

    return router


def install_auth(
    app: FastAPI, settings: BaseServiceSettings, user_store: Callable[..., Any]
) -> None:
    """把 JWT 配置写入 ``app.state`` 并挂载登录路由。"""
    app.state.adp_auth = AuthConfig(
        jwt_secret=settings.jwt_secret.get_secret_value(),
        jwt_expire_min=settings.jwt_expire_min,
        default_tenant_id=settings.default_tenant_id,
    )
    app.include_router(make_auth_router(user_store))
