"""服务配置基类与 .env 检查工具（docs/02-工程规范.md §4、docs/03-部署规范.md §6）。

公共字段统一用 ``ADP_`` 前缀（``ENV``、``LANGFUSE_*`` 例外，与 ``.env.example`` 一致）。
公共字段都显式声明了环境变量名（validation_alias），因此子类声明自己的 ``env_prefix``
（如 ``CR_``）只影响子类新增的字段，不会改变公共字段的变量名。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values
from pydantic import AliasChoices, BaseModel, Field, SecretStr
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_PLACEHOLDER = "change-me"
"""``.env.example`` 中的占位值；``ENV=prod`` 时不允许出现。"""


def _env(name: str, default: Any, description: str) -> Any:
    """声明一个使用固定环境变量名的字段（不受子类 env_prefix 影响）。"""
    return Field(default, validation_alias=name, description=description)


class LLMEndpoint(BaseModel):
    """逻辑模型名对应的 OpenAI 兼容端点（``ADP_LLM_ENDPOINTS`` 的值）。"""

    base_url: str = Field(description="OpenAI 兼容端点，如 http://vllm-chat:8000/v1")
    model: str = Field(description="端点上的实际模型名")
    api_key_env: str | None = Field(default=None, description="保存 API Key 的环境变量名")


class BaseServiceSettings(BaseSettings):
    """所有服务 Settings 的基类，包含公共字段。"""

    model_config = SettingsConfigDict(
        env_prefix="ADP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_by_name=True,
    )

    # ----- 全局 -----
    env: Literal["dev", "test", "prod"] = _env("ENV", "dev", "运行环境")
    log_level: str = _env("ADP_LOG_LEVEL", "INFO", "日志级别")
    service_name: str = _env("ADP_SERVICE_NAME", "", "服务名，留空则使用服务目录名")

    # ----- 基础设施 -----
    database_url: str = _env(
        "ADP_DATABASE_URL",
        "postgresql+asyncpg://adp:change-me@localhost:5432/adp",
        "业务库连接串（asyncpg）",
    )
    test_database_url: str = _env(
        "ADP_TEST_DATABASE_URL",
        "postgresql+asyncpg://adp:change-me@localhost:5432/adp_test",
        "集成测试库连接串",
    )
    redis_url: str = _env("ADP_REDIS_URL", "redis://localhost:6379/0", "Redis 连接串")
    s3_endpoint: str = _env("ADP_S3_ENDPOINT", "http://localhost:9000", "S3 / MinIO 端点")
    s3_access_key: str = _env("ADP_S3_ACCESS_KEY", "adp", "S3 Access Key")
    s3_secret_key: SecretStr = _env(
        "ADP_S3_SECRET_KEY", SecretStr(INSECURE_PLACEHOLDER), "S3 Secret Key"
    )
    s3_bucket: str = _env("ADP_S3_BUCKET", "adp-files", "默认桶")

    # ----- 认证 -----
    jwt_secret: SecretStr = _env(
        "ADP_JWT_SECRET", SecretStr(INSECURE_PLACEHOLDER), "JWT HS256 密钥"
    )
    jwt_expire_min: int = _env("ADP_JWT_EXPIRE_MIN", 720, "JWT 有效期（分钟）")
    bootstrap_admin_user: str = _env("ADP_BOOTSTRAP_ADMIN_USER", "admin", "初始管理员用户名")
    bootstrap_admin_password: SecretStr = _env(
        "ADP_BOOTSTRAP_ADMIN_PASSWORD", SecretStr(INSECURE_PLACEHOLDER), "初始管理员密码"
    )
    default_tenant_id: str = _env(
        "ADP_DEFAULT_TENANT_ID", "00000000-0000-0000-0000-000000000001", "默认租户 ID"
    )

    # ----- 模型网关 -----
    llm_endpoints: dict[str, LLMEndpoint] = _env(
        "ADP_LLM_ENDPOINTS", {}, "逻辑模型名 → 端点（JSON）"
    )
    llm_timeout_s: float = _env("ADP_LLM_TIMEOUT_S", 60.0, "单次模型调用超时（秒）")
    llm_max_concurrency: int = _env("ADP_LLM_MAX_CONCURRENCY", 8, "模型调用最大并发")
    embed_dim: int = _env("ADP_EMBED_DIM", 1024, "向量维度")

    # ----- 可观测 -----
    langfuse_enabled: bool = _env("LANGFUSE_ENABLED", False, "是否上报 Langfuse")
    langfuse_host: str = _env("LANGFUSE_HOST", "http://langfuse:3000", "Langfuse 地址")
    langfuse_public_key: SecretStr = _env(
        "LANGFUSE_PUBLIC_KEY", SecretStr(INSECURE_PLACEHOLDER), "Langfuse 公钥"
    )
    langfuse_secret_key: SecretStr = _env(
        "LANGFUSE_SECRET_KEY", SecretStr(INSECURE_PLACEHOLDER), "Langfuse 私钥"
    )


def env_value(name: str, default: str = "") -> str:
    """经 pydantic-settings 读取单个名称在运行时才确定的环境变量（同样读取 .env）。

    用于 ``ADP_LLM_ENDPOINTS`` 中的 ``api_key_env``、``require_service_token(env_name)`` 等
    场景，遵守"配置只经 Settings 读取、业务代码不直接用 os.getenv"。
    """

    class _One(BaseSettings):
        model_config = SettingsConfigDict(env_file=".env", extra="ignore")
        value: str = Field(default, validation_alias=name, description="动态读取的单个变量")

    return _One().value


def field_env_names(cls: type[BaseSettings], name: str, field: FieldInfo) -> list[str]:
    """返回某个字段会读取的环境变量名（大写）。"""
    alias = field.validation_alias
    if isinstance(alias, str):
        return [alias.upper()]
    if isinstance(alias, AliasChoices):
        return [c.upper() for c in alias.choices if isinstance(c, str)]
    prefix = str(cls.model_config.get("env_prefix", ""))
    return [f"{prefix}{name}".upper()]


def settings_env_names(cls: type[BaseSettings]) -> dict[str, list[str]]:
    """返回 Settings 类所有字段 → 可接受的环境变量名列表。"""
    return {name: field_env_names(cls, name, f) for name, f in cls.model_fields.items()}


def all_settings_classes(
    root: type[BaseSettings] = BaseServiceSettings,
) -> list[type[BaseSettings]]:
    """递归列出 root 及其全部已导入的子类。"""
    found: list[type[BaseSettings]] = [root]
    for sub in root.__subclasses__():
        found.extend(all_settings_classes(sub))
    return found


def read_env_file(path: Path) -> dict[str, str]:
    """解析 .env 风格文件（支持行尾 ``# 注释``），返回 键 → 值。"""
    return {k: (v or "") for k, v in dotenv_values(path).items()}


def missing_from_env_example(
    classes: Iterable[type[BaseSettings]], example_keys: Iterable[str]
) -> list[str]:
    """返回 Settings 中声明、但 ``.env.example`` 缺少的环境变量（形如 ``类名.字段: 变量名``）。"""
    keys = {k.upper() for k in example_keys}
    missing: list[str] = []
    for cls in classes:
        for name, env_names in settings_env_names(cls).items():
            if not keys.intersection(env_names):
                missing.append(f"{cls.__name__}.{name}: {' | '.join(env_names)}")
    return sorted(set(missing))


def insecure_prod_values(env: Mapping[str, str]) -> list[str]:
    """``ENV=prod`` 时返回值中仍含占位符 ``change-me`` 的变量名；非 prod 返回空列表。"""
    if env.get("ENV", "").strip().lower() != "prod":
        return []
    return sorted(k for k, v in env.items() if INSECURE_PLACEHOLDER in (v or ""))
