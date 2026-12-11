"""口令哈希（argon2）与 JWT（HS256）。"""

from __future__ import annotations

import time
from dataclasses import dataclass

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from adp_core.errors import UNAUTHENTICATED, AppError

ALGORITHM = "HS256"
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """argon2id 哈希。"""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """校验口令；哈希格式错误也视为不匹配。"""
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


@dataclass(frozen=True)
class Principal:
    """当前调用方。用户来自 JWT；服务 token 调用方 ``role="service"``。"""

    sub: str
    tenant_id: str
    role: str


def issue_token(principal: Principal, secret: str, expire_min: int) -> tuple[str, int]:
    """签发 JWT，返回 (token, 有效秒数)。载荷含 sub、tenant_id、role、iat、exp。"""
    now = int(time.time())
    expires_in = expire_min * 60
    payload = {
        "sub": principal.sub,
        "tenant_id": principal.tenant_id,
        "role": principal.role,
        "iat": now,
        "exp": now + expires_in,
    }
    return jwt.encode(payload, secret, algorithm=ALGORITHM), expires_in


def decode_token(token: str, secret: str) -> Principal:
    """校验并解析 JWT；过期或无效抛 ``AppError(10002)``。"""
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub", "tenant_id", "role"]},
        )
    except jwt.ExpiredSignatureError:
        raise AppError(UNAUTHENTICATED, "登录已过期") from None
    except jwt.PyJWTError:
        raise AppError(UNAUTHENTICATED, "无效的令牌") from None
    return Principal(
        sub=str(payload["sub"]), tenant_id=str(payload["tenant_id"]), role=str(payload["role"])
    )
