"""``LLMClient`` 的 adp_llm.Gateway 实现。"""

from __future__ import annotations

from typing import TypeVar

from adp_core.errors import LLM_PARSE_FAILED, AppError
from adp_llm import Gateway, PromptRegistry
from pydantic import BaseModel

from contract_review.domain.ports import Message

T = TypeVar("T", bound=BaseModel)


class GatewayLLM:
    """把 ``Gateway.chat(response_model=...)`` 适配为 domain 的 ``LLMClient``。"""

    def __init__(self, gateway: Gateway) -> None:
        """``gateway`` 单元测试时用 FakeLLM 作 backend。"""
        self.gateway = gateway

    async def structured(
        self, model: str, messages: list[Message], response_model: type[T], *, name: str
    ) -> T:
        """调用模型并返回校验后的对象（失败重试与 20002 由 Gateway 负责）。"""
        result = await self.gateway.chat(model, messages, response_model=response_model, name=name)
        if result.parsed is None:  # Gateway 在传了 response_model 时总会给出 parsed
            raise AppError(LLM_PARSE_FAILED, f"模型输出解析失败（{model}）")
        return result.parsed


def prompt_registry() -> PromptRegistry:
    """本服务的 Prompt 模板（``contract_review/prompts/``）。"""
    return PromptRegistry("contract_review")
