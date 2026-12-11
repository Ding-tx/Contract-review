"""FastAPI 依赖：JWT 当前用户、角色校验、服务间静态 token。"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import lru_cache

from fastapi import Request
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from adp_core.auth.security import Principal, decode_token
from adp_core.errors import PERMISSION_DENIED, UNAUTHENTICATED, AppError

SERVICE_ROLE = "service"


@dataclass(frozen=True)
class AuthConfig:
    """JWT 配置，由 ``install_auth`` 写入 ``app.state.adp_auth``。"""

    jwt_secret: str
    jwt_expire_min: int
    default_tenant_id: str


def _auth_config(request: Request) -> AuthConfig:
    config = getattr(request.app.state, "adp_auth", None)
    if not isinstance(config, AuthConfig):
        raise RuntimeError("未配置认证：先调用 adp_core.auth.install_auth(app, ...)")
    return config


def _bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AppError(UNAUTHENTICATED)
    return token.strip()


async def get_current_principal(request: Request) -> Principal:
    """解析 ``Authorization: Bearer <JWT>``，失败抛 10002。"""
    principal = decode_token(_bearer(request), _auth_config(request).jwt_secret)
    request.state.principal = principal
    return principal


def require_role(*roles: str) -> Callable[[Request], Awaitable[Principal]]:
    """路由依赖：``Depends(require_role("admin", "legal_staff"))``；角色不符抛 10003。"""
    allowed = frozenset(roles)

    async def dependency(request: Request) -> Principal:
        principal = await get_current_principal(request)
        if allowed and principal.role not in allowed:
            raise AppError(PERMISSION_DENIED)
        return principal

    return dependency


@lru_cache(maxsize=32)
def _service_tokens(env_name: str) -> frozenset[str]:
    """经 pydantic-settings 读取逗号分隔的 token 列表（遵守"只经 Settings 读取配置"）。"""

    class _Tokens(BaseSettings):
        model_config = SettingsConfigDict(env_file=".env", extra="ignore")
        value: str = Field("", validation_alias=env_name, description="逗号分隔的服务 token")

    raw = _Tokens().value
    return frozenset(t.strip() for t in raw.split(",") if t.strip())


def require_service_token(env_name: str) -> Callable[[Request], Awaitable[Principal]]:
    """服务间 / MCP 调用的静态 Bearer token 校验；``env_name`` 如 ``MCPLAW_TOKENS``。"""

    async def dependency(request: Request) -> Principal:
        token = _bearer(request)
        tokens = _service_tokens(env_name)
        if not any(hmac.compare_digest(token.encode(), t.encode()) for t in tokens):
            raise AppError(UNAUTHENTICATED, "无效的服务令牌")
        tenant = getattr(getattr(request.app.state, "adp_auth", None), "default_tenant_id", "")
        principal = Principal(sub=f"service:{env_name}", tenant_id=tenant, role=SERVICE_ROLE)
        request.state.principal = principal
        return principal

    return dependency
