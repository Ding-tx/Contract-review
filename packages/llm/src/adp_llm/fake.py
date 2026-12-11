"""FakeLLM：按 fixture 匹配返回的测试后端（docs/02-工程规范.md §9.1）。

fixture 是 YAML 列表，按顺序取第一条命中的规则::

    - match: {model: chat-main, contains: ["违约责任对等性"]}
      response: {content: {"item_id": "PUR-007", "verdict": "risk"}}
    - match: {contains: ["search_law"]}
      response: {tool_calls: [{name: search_law, arguments: {query: "违约金过高"}}]}
    - match: {}
      response: {content: "FAKE_DEFAULT"}

``contains`` 匹配最后一条 user 消息；未命中任何规则时抛 ``FakeLLMNoMatchError``。
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from adp_core.settings import LLMEndpoint

from adp_llm.gateway import BackendChatResponse, Message, ToolCall
from adp_llm.tokens import estimate_tokens


class FakeLLMNoMatchError(AssertionError):
    """没有任何 fixture 规则命中（让测试显式失败）。"""


@dataclass(frozen=True)
class FakeCall:
    """FakeLLM 收到的一次请求。"""

    kind: str
    model: str
    messages: list[Message]
    tools: list[dict[str, Any]] | None = None
    response_format: dict[str, Any] | None = None
    texts: list[str] | None = None
    query: str | None = None


def _last_user_text(messages: list[Message]) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "user":
            content = msg.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):  # OpenAI 多段内容
                return "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return ""


class FakeLLM:
    """实现 ``LLMBackend``；规则可来自 YAML 文件或直接传入的列表。"""

    def __init__(
        self,
        rules: Iterable[dict[str, Any]] | None = None,
        *,
        fixtures: Iterable[Path] | Path | None = None,
        embed_dim: int = 1024,
        delay_s: float = 0.0,
    ) -> None:
        """``fixtures`` 可以是单个文件、文件列表；``delay_s`` 用于并发 / 超时测试。"""
        loaded: list[dict[str, Any]] = list(rules or [])
        paths = [fixtures] if isinstance(fixtures, Path) else list(fixtures or [])
        for path in paths:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
            if not isinstance(data, list):
                raise ValueError(f"FakeLLM fixture 必须是列表：{path}")
            loaded.extend(data)
        for rule in loaded:
            response = rule.get("response", {})
            if ("content" in response) == ("tool_calls" in response):
                raise ValueError(f"response 必须且只能包含 content 或 tool_calls：{rule}")
        self.rules = loaded
        self.embed_dim = embed_dim
        self.delay_s = delay_s
        self.calls: list[FakeCall] = []

    def _match(self, model: str, messages: list[Message]) -> dict[str, Any]:
        text = _last_user_text(messages)
        for rule in self.rules:
            cond = rule.get("match") or {}
            if "model" in cond and cond["model"] != model:
                continue
            if not all(s in text for s in cond.get("contains", [])):
                continue
            return dict(rule["response"])
        raise FakeLLMNoMatchError(
            f"FakeLLM 没有命中规则：model={model}，最后一条 user 消息：{text[:80]!r}"
        )

    async def chat(
        self,
        *,
        model: str,
        endpoint: LLMEndpoint | None,
        messages: list[Message],
        tools: list[dict[str, Any]] | None,
        response_format: dict[str, Any] | None,
    ) -> BackendChatResponse:
        """按规则返回 content 或 tool_calls。"""
        self.calls.append(FakeCall("chat", model, copy.deepcopy(messages), tools, response_format))
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        response = self._match(model, messages)
        prompt_tokens = sum(estimate_tokens(str(m.get("content", ""))) for m in messages)
        if "tool_calls" in response:
            calls = [
                ToolCall(name=c["name"], arguments=dict(c.get("arguments", {})), id=f"call_{i}")
                for i, c in enumerate(response["tool_calls"])
            ]
            return BackendChatResponse(None, calls, prompt_tokens, 0)
        content = response["content"]
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        return BackendChatResponse(text, [], prompt_tokens, estimate_tokens(text))

    async def embed(
        self, *, model: str, endpoint: LLMEndpoint | None, texts: list[str]
    ) -> list[list[float]]:
        """确定性的伪向量（同一文本得到同一单位向量）。"""
        self.calls.append(FakeCall("embed", model, [], texts=list(texts)))
        return [self._vector(t) for t in texts]

    def _vector(self, text: str) -> list[float]:
        raw: list[float] = []
        counter = 0
        while len(raw) < self.embed_dim:
            digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
            raw.extend((b - 127.5) / 127.5 for b in digest)
            counter += 1
        vec = raw[: self.embed_dim]
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    async def rerank(
        self, *, model: str, endpoint: LLMEndpoint | None, query: str, documents: list[str]
    ) -> list[float]:
        """按 query 字符在文档中的覆盖率打分（0 到 1）。"""
        self.calls.append(FakeCall("rerank", model, [], texts=list(documents), query=query))
        chars = set(query)
        if not chars:
            return [0.0] * len(documents)
        return [len(chars & set(doc)) / len(chars) for doc in documents]
