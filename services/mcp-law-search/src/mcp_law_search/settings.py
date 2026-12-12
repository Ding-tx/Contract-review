"""mcp-law-search 服务配置（前缀 ``MCPLAW_``，与 ``.env.example`` 对应）。"""

from __future__ import annotations

from adp_core.settings import BaseServiceSettings
from pydantic import Field, SecretStr
from pydantic_settings import SettingsConfigDict

SERVICE_NAME = "mcp-law-search"
TOKENS_ENV = "MCPLAW_TOKENS"


class Settings(BaseServiceSettings):
    """法规检索配置；公共字段见 ``BaseServiceSettings``。"""

    model_config = SettingsConfigDict(
        env_prefix="MCPLAW_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_by_name=True,
    )

    tokens: SecretStr = Field(
        SecretStr(""), description="允许调用 /mcp 的 Bearer token，逗号分隔（每个调用方一个）"
    )
    top_k_max: int = Field(20, description="search_law 的 top_k 上限")
    rerank_enabled: bool = Field(True, description="检索结果是否经 rerank 模型重排")
    law_version_tag: str = Field(
        "dev", description="法规库批次标记（写入 laws.version_tag），如 2025Q2"
    )

    @property
    def service(self) -> str:
        """日志中的服务名。"""
        return self.service_name or SERVICE_NAME
