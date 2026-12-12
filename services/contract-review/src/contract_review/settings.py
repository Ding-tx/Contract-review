"""contract-review 服务配置（前缀 ``CR_``，与 ``.env.example`` 对应）。"""

from __future__ import annotations

from typing import Literal

from adp_core.settings import BaseServiceSettings
from pydantic import Field, SecretStr
from pydantic_settings import SettingsConfigDict

SERVICE_NAME = "contract-review"


class Settings(BaseServiceSettings):
    """合同初审助手配置；公共字段见 ``BaseServiceSettings``。"""

    model_config = SettingsConfigDict(
        env_prefix="CR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        validate_by_name=True,
    )

    mineru_mode: Literal["real", "mock"] = Field(
        "mock", description="real=调用 MinerU 服务；mock=读取评测集的 parsed.json"
    )
    mineru_url: str = Field("http://mineru:8300", description="MinerU 服务地址")
    mineru_timeout_s: float = Field(300.0, description="MinerU 单次解析超时（秒）")
    mcp_law_url: str = Field("http://mcp-law-search:8201/mcp", description="法规检索 MCP 地址")
    mcp_law_token: SecretStr = Field(
        SecretStr("change-me"), description="调用法规检索 MCP 的 Bearer token"
    )
    max_file_mb: int = Field(30, description="上传文件大小上限（MB）")
    max_pages: int = Field(200, description="合同页数上限")
    review_timeout_s: int = Field(600, description="单个审查任务超时（秒）")
    max_concurrent_reviews: int = Field(5, description="同时执行的审查任务上限")
    agent_max_steps: int = Field(6, description="单点审查 Agent 最大步数")
    agent_max_items: int = Field(8, description="单个任务送 Agent 深审的清单项上限")
    retention_days: int = Field(180, description="合同与结果保留天数")
    prompt_versions: dict[str, str] = Field(
        default_factory=lambda: {"classify": "v1", "checklist_item": "v1", "agent_system": "v1"},
        description="Prompt 名 → 使用中的版本（JSON）；未列出的用 v1",
    )
    callback_secret: SecretStr = Field(
        SecretStr("change-me"), description="任务回调 HMAC-SHA256 签名密钥"
    )

    @property
    def service(self) -> str:
        """日志中的服务名。"""
        return self.service_name or SERVICE_NAME

    def prompt_version(self, name: str) -> str:
        """某个 Prompt 当前使用的版本。"""
        return self.prompt_versions.get(name, "v1")
