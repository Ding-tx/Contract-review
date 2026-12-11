"""adp_llm：模型网关、FakeLLM、Prompt 管理（ADR-0002）。"""

from adp_llm.gateway import (
    BackendChatResponse,
    ChatResult,
    Gateway,
    LLMBackend,
    Message,
    OpenAIBackend,
    ToolCall,
)
from adp_llm.prompts import PromptNotFoundError, PromptRegistry
from adp_llm.tokens import Usage, UsageTracker, estimate_tokens

__version__ = "0.1.0"

__all__ = [
    "BackendChatResponse",
    "ChatResult",
    "Gateway",
    "LLMBackend",
    "Message",
    "OpenAIBackend",
    "PromptNotFoundError",
    "PromptRegistry",
    "ToolCall",
    "Usage",
    "UsageTracker",
    "estimate_tokens",
]
