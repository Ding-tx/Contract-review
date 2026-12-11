"""认证与权限（docs/02-工程规范.md §7）。"""

from adp_core.auth.deps import (
    SERVICE_ROLE,
    AuthConfig,
    get_current_principal,
    require_role,
    require_service_token,
)
from adp_core.auth.models import (
    AUTH_SCHEMA,
    ROLES,
    AuthBase,
    User,
    create_auth_tables,
    drop_auth_tables,
)
from adp_core.auth.router import LoginRequest, install_auth, make_auth_router
from adp_core.auth.security import (
    Principal,
    decode_token,
    hash_password,
    issue_token,
    verify_password,
)
from adp_core.auth.store import SqlUserStore, UserRecord, UserStore, ensure_bootstrap_admin

__all__ = [
    "AUTH_SCHEMA",
    "ROLES",
    "SERVICE_ROLE",
    "AuthBase",
    "AuthConfig",
    "LoginRequest",
    "Principal",
    "SqlUserStore",
    "User",
    "UserRecord",
    "UserStore",
    "create_auth_tables",
    "decode_token",
    "drop_auth_tables",
    "ensure_bootstrap_admin",
    "get_current_principal",
    "hash_password",
    "install_auth",
    "issue_token",
    "make_auth_router",
    "require_role",
    "require_service_token",
    "verify_password",
]
