import asyncio
import json
import sys
import types
from typing import Any

import httpx
import httpx2
import pytest
from adp_core.errors import AppError
from adp_core.settings import BaseServiceSettings, LLMEndpoint
from adp_llm import BackendChatResponse, Gateway, OpenAIBackend
from adp_llm.fake import FakeLLM
from pydantic import BaseModel, SecretStr

ENDPOINTS = {
    "chat-main": LLMEndpoint(base_url="http://llm.test/v1", model="qwen3-32b", api_key_env="K"),
    "rerank": LLMEndpoint(base_url="http://llm.test/v1", model="bge-reranker"),
}


def _settings(**kw: Any) -> BaseServiceSettings:
    return BaseServiceSettings(_env_file=None, llm_endpoints=ENDPOINTS, **kw)


class Verdict(BaseModel):
    item_id: str
    verdict: str


class RecordingBackend(FakeLLM):
    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.endpoints: list[LLMEndpoint | None] = []
        self.in_flight = 0
        self.max_in_flight = 0

    async def chat(self, **kw: Any) -> BackendChatResponse:
        self.endpoints.append(kw["endpoint"])
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            return await super().chat(**kw)
        finally:
            self.in_flight -= 1


async def test_logical_name_mapped_to_endpoint() -> None:
    backend = RecordingBackend([{"match": {}, "response": {"content": "ok"}}])
    await Gateway(_settings(), backend).chat("chat-main", [{"role": "user", "content": "x"}])
    assert backend.endpoints == [ENDPOINTS["chat-main"]]


async def test_timeout_raises_20001() -> None:
    fake = FakeLLM([{"match": {}, "response": {"content": "ok"}}], delay_s=0.5)
    gw = Gateway(_settings(llm_timeout_s=0.05), fake)
    with pytest.raises(AppError) as info:
        await gw.chat("chat-main", [{"role": "user", "content": "x"}])
    assert info.value.code == 20001


async def test_structured_output_retries_once_with_error_feedback() -> None:
    fake = FakeLLM(
        [
            {
                "match": {"contains": ["不符合 JSON Schema"]},
                "response": {"content": {"item_id": "PUR-1", "verdict": "pass"}},
            },
            {"match": {}, "response": {"content": {"item_id": "PUR-1"}}},
        ]
    )
    gw = Gateway(_settings(), fake)
    r = await gw.chat("chat-main", [{"role": "user", "content": "审查"}], response_model=Verdict)
    assert r.parsed == Verdict(item_id="PUR-1", verdict="pass")
    assert r.attempts == 2
    assert len(fake.calls) == 2
    first_format = fake.calls[0].response_format
    assert first_format is not None
    assert first_format["type"] == "json_schema"
    assert first_format["json_schema"]["schema"]["required"] == ["item_id", "verdict"]
    retry_msgs = fake.calls[1].messages
    assert retry_msgs[-2]["role"] == "assistant"
    assert "verdict" in retry_msgs[-1]["content"]


async def test_structured_output_fails_twice_raises_20002() -> None:
    fake = FakeLLM([{"match": {}, "response": {"content": "不是 JSON"}}])
    gw = Gateway(_settings(), fake)
    with pytest.raises(AppError) as info:
        await gw.chat("chat-main", [{"role": "user", "content": "x"}], response_model=Verdict)
    assert info.value.code == 20002
    assert len(fake.calls) == 2


async def test_concurrency_limited() -> None:
    backend = RecordingBackend([{"match": {}, "response": {"content": "ok"}}], delay_s=0.02)
    gw = Gateway(_settings(llm_max_concurrency=2), backend)
    await asyncio.gather(
        *(gw.chat("chat-main", [{"role": "user", "content": str(i)}]) for i in range(8))
    )
    assert backend.max_in_flight == 2
    assert gw.usage.by_model["chat-main"].calls == 8


def test_langfuse_not_imported_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(sys.modules, "langfuse", raising=False)
    Gateway(_settings(langfuse_enabled=False), FakeLLM())
    assert "langfuse" not in sys.modules


async def test_langfuse_reports_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    reported: list[dict[str, Any]] = []

    class FakeGeneration:
        def __init__(self, **kw: Any) -> None:
            self.data = dict(kw)

        def update(self, **kw: Any) -> None:
            self.data.update(kw)

        def end(self) -> None:
            reported.append(self.data)

    class FakeLangfuse:
        def __init__(self, **kw: Any) -> None:
            self.init = kw

        def start_generation(self, **kw: Any) -> FakeGeneration:
            return FakeGeneration(**kw)

    module = types.ModuleType("langfuse")
    module.Langfuse = FakeLangfuse  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "langfuse", module)

    fake = FakeLLM([{"match": {}, "response": {"content": "答复"}}])
    gw = Gateway(_settings(langfuse_enabled=True, langfuse_public_key=SecretStr("pk")), fake)
    await gw.chat("chat-main", [{"role": "user", "content": "问题"}], name="classify")
    (gen,) = reported
    assert (gen["name"], gen["model"], gen["output"]) == ("classify", "chat-main", "答复")
    assert set(gen["usage_details"]) == {"input", "output"}


# ------------------------------------------------------------------ OpenAIBackend（MockTransport）


def _mock_client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _mock_openai_client(handler: Any) -> Any:
    """openai SDK 3.x 基于 httpx2，需要 httpx2 的 MockTransport。"""
    return httpx2.AsyncClient(transport=httpx2.MockTransport(handler))


async def test_openai_backend_chat_parses_tool_calls_and_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("K", "secret-key")
    seen: dict[str, Any] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "qwen3-32b",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "type": "function",
                                    "function": {
                                        "name": "search_law",
                                        "arguments": '{"query": "违约金"}',
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
            },
        )

    gw = Gateway(_settings(), OpenAIBackend(5, openai_http_client=_mock_openai_client(handler)))
    r = await gw.chat("chat-main", [{"role": "user", "content": "x"}], tools=[{"type": "function"}])
    assert seen["url"] == "http://llm.test/v1/chat/completions"
    assert seen["auth"] == "Bearer secret-key"
    assert seen["body"]["model"] == "qwen3-32b"
    assert r.tool_calls[0].arguments == {"query": "违约金"}
    assert (r.prompt_tokens, r.completion_tokens) == (11, 7)


async def test_openai_backend_maps_server_error_to_20004() -> None:
    gw = Gateway(
        _settings(),
        OpenAIBackend(
            5, openai_http_client=_mock_openai_client(lambda r: httpx2.Response(503, json={}))
        ),
    )
    with pytest.raises(AppError) as info:
        await gw.chat("chat-main", [{"role": "user", "content": "x"}])
    assert info.value.code == 20004


async def test_unconfigured_logical_name_is_20004() -> None:
    gw = Gateway(_settings(), OpenAIBackend(5))
    with pytest.raises(AppError) as info:
        await gw.chat("chat-fast", [{"role": "user", "content": "x"}])
    assert info.value.code == 20004


async def test_openai_backend_rerank() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://llm.test/v1/rerank"
        assert json.loads(request.content)["documents"] == ["a", "b", "c"]
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 2, "relevance_score": 0.9},
                    {"index": 0, "relevance_score": 0.1},
                    {"index": 1, "relevance_score": 0.5},
                ]
            },
        )

    gw = Gateway(_settings(), OpenAIBackend(5, http_client=_mock_client(handler)))
    assert await gw.rerank("q", ["a", "b", "c"]) == [(2, 0.9), (1, 0.5), (0, 0.1)]


async def test_openai_backend_bad_tool_arguments_is_20002() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "m",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "c1",
                                    "type": "function",
                                    "function": {"name": "search_law", "arguments": "{not json"},
                                }
                            ],
                        },
                    }
                ],
            },
        )

    gw = Gateway(_settings(), OpenAIBackend(5, openai_http_client=_mock_openai_client(handler)))
    with pytest.raises(AppError) as info:
        await gw.chat("chat-main", [{"role": "user", "content": "x"}])
    assert info.value.code == 20002


async def test_api_key_resolved_once_per_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    from adp_llm import gateway as gw_mod

    reads: list[str] = []

    def fake_env_value(name: str, default: str = "") -> str:
        reads.append(name)
        return "k"

    monkeypatch.setattr(gw_mod, "env_value", fake_env_value)

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "m",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "ok"},
                    }
                ],
            },
        )

    gw = Gateway(_settings(), OpenAIBackend(5, openai_http_client=_mock_openai_client(handler)))
    for _ in range(3):
        await gw.chat("chat-main", [{"role": "user", "content": "x"}])
    assert reads == ["K"]
