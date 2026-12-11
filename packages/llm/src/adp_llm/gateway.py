"""模型网关（ADR-0002，docs/02-工程规范.md §12）。

业务代码只用逻辑模型名调用 ``Gateway``；网关负责端点映射、超时、并发限制、
结构化输出校验与重试、token 统计、Langfuse 上报。具体协议由 ``LLMBackend`` 实现：
``OpenAIBackend``（OpenAI 兼容端点，如 vLLM）或测试用的 ``adp_llm.fake.FakeLLM``。
"""

from __future__ import annotations

import asyncio
import importlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar, overload

import httpx
from adp_core.errors import (
    LLM_CONTEXT_TOO_LONG,
    LLM_PARSE_FAILED,
    LLM_TIMEOUT,
    LLM_UNAVAILABLE,
    AppError,
)
from adp_core.logging import get_logger, get_trace_id
from adp_core.settings import BaseServiceSettings, LLMEndpoint, env_value
from pydantic import BaseModel, ValidationError

from adp_llm.tokens import UsageTracker

_log = get_logger(__name__)

Message = dict[str, Any]
_RETRY_HINT = "上一次输出不符合 JSON Schema，错误如下，请只输出修正后的 JSON：\n"
T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class ToolCall:
    """模型返回的一次工具调用。"""

    name: str
    arguments: dict[str, Any]
    id: str = ""


@dataclass(frozen=True)
class BackendChatResponse:
    """后端返回的原始结果。"""

    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass(frozen=True)
class ChatResult[R: BaseModel]:
    """``Gateway.chat`` 的返回值；传了 ``response_model`` 时 ``parsed`` 为校验后的对象。"""

    content: str | None
    tool_calls: list[ToolCall]
    parsed: R | None
    prompt_tokens: int
    completion_tokens: int
    attempts: int


class LLMBackend(Protocol):
    """模型协议实现。``model`` 为逻辑名，``endpoint`` 为其映射（未配置时为 None）。"""

    async def chat(
        self,
        *,
        model: str,
        endpoint: LLMEndpoint | None,
        messages: list[Message],
        tools: list[dict[str, Any]] | None,
        response_format: dict[str, Any] | None,
    ) -> BackendChatResponse:
        """Chat Completions。"""
        ...

    async def embed(
        self, *, model: str, endpoint: LLMEndpoint | None, texts: list[str]
    ) -> list[list[float]]:
        """Embeddings，按输入顺序返回向量。"""
        ...

    async def rerank(
        self, *, model: str, endpoint: LLMEndpoint | None, query: str, documents: list[str]
    ) -> list[float]:
        """重排，返回与 ``documents`` 一一对应的相关性分数。"""
        ...


# ----------------------------------------------------------------------------- 上报


class _Tracer(Protocol):
    def report(
        self,
        *,
        name: str,
        model: str,
        messages: list[Message],
        output: Any,
        usage: dict[str, int],
        duration_ms: int,
        error: str | None,
    ) -> None: ...


class _NoopTracer:
    def report(self, **_: Any) -> None:
        return None


class _LangfuseTracer:
    """Langfuse SDK 3.x 上报；只在 ``LANGFUSE_ENABLED=true`` 时才导入 langfuse。"""

    def __init__(self, settings: BaseServiceSettings) -> None:
        langfuse = importlib.import_module("langfuse")
        self._client = langfuse.Langfuse(
            public_key=settings.langfuse_public_key.get_secret_value(),
            secret_key=settings.langfuse_secret_key.get_secret_value(),
            host=settings.langfuse_host,
        )

    def report(
        self,
        *,
        name: str,
        model: str,
        messages: list[Message],
        output: Any,
        usage: dict[str, int],
        duration_ms: int,
        error: str | None,
    ) -> None:
        try:
            generation = self._client.start_generation(
                name=name,
                model=model,
                input=messages,
                metadata={"trace_id": get_trace_id(), "duration_ms": duration_ms},
            )
            generation.update(
                output=output,
                usage_details=usage,
                level="ERROR" if error else "DEFAULT",
                status_message=error,
            )
            generation.end()
        except Exception as exc:  # 上报失败不影响业务
            _log.warning("langfuse_report_failed", exc_type=type(exc).__name__)


# ----------------------------------------------------------------------------- 网关


def json_schema_response_format(response_model: type[BaseModel]) -> dict[str, Any]:
    """构造 ``response_format``（vLLM guided decoding / OpenAI structured outputs）。"""
    return {
        "type": "json_schema",
        "json_schema": {
            "name": response_model.__name__,
            "schema": response_model.model_json_schema(),
        },
    }


class Gateway:
    """模型网关：业务代码唯一的模型调用入口。"""

    def __init__(
        self,
        settings: BaseServiceSettings,
        backend: LLMBackend | None = None,
    ) -> None:
        """``backend`` 缺省为 ``OpenAIBackend``；单元测试传 ``FakeLLM``。"""
        self.settings = settings
        self.backend: LLMBackend = backend or OpenAIBackend(settings.llm_timeout_s)
        self.usage = UsageTracker()
        self._semaphore = asyncio.Semaphore(settings.llm_max_concurrency)
        self._tracer: _Tracer = (
            _LangfuseTracer(settings) if settings.langfuse_enabled else _NoopTracer()
        )

    def _endpoint(self, model: str) -> LLMEndpoint | None:
        return self.settings.llm_endpoints.get(model)

    async def _guarded(self, model: str, call: Any) -> Any:
        """并发限制 + 超时（超时抛 20001）。"""
        async with self._semaphore:
            try:
                return await asyncio.wait_for(call, timeout=self.settings.llm_timeout_s)
            except TimeoutError:
                raise AppError(LLM_TIMEOUT, f"模型调用超时（{model}）") from None

    @overload
    async def chat(
        self,
        model: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        response_model: None = None,
        *,
        name: str = "chat",
    ) -> ChatResult[BaseModel]: ...

    @overload
    async def chat(
        self,
        model: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        *,
        response_model: type[T],
        name: str = "chat",
    ) -> ChatResult[T]: ...

    async def chat(
        self,
        model: str,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        response_model: type[BaseModel] | None = None,
        *,
        name: str = "chat",
    ) -> ChatResult[Any]:
        """对话补全。

        ``response_model`` 给定时校验 JSON 输出，失败回喂错误重试 1 次，仍失败抛 20002。
        """
        response_format = (
            json_schema_response_format(response_model) if response_model is not None else None
        )
        convo = list(messages)
        prompt_tokens = completion_tokens = 0
        max_attempts = 2 if response_model is not None else 1
        for attempt in range(1, max_attempts + 1):
            started = time.perf_counter()
            error: str | None = None
            resp: BackendChatResponse | None = None
            try:
                resp = await self._guarded(
                    model,
                    self.backend.chat(
                        model=model,
                        endpoint=self._endpoint(model),
                        messages=convo,
                        tools=tools,
                        response_format=response_format,
                    ),
                )
            except AppError as exc:
                error = f"{exc.code}"
                raise
            finally:
                self._after_call(name, model, convo, resp, started, attempt, error)
            if resp is None:  # 不会发生：后端异常已在上面抛出
                raise AppError(LLM_UNAVAILABLE)
            prompt_tokens += resp.prompt_tokens
            completion_tokens += resp.completion_tokens
            if response_model is None:
                return ChatResult(
                    resp.content, resp.tool_calls, None, prompt_tokens, completion_tokens, attempt
                )
            try:
                parsed = response_model.model_validate_json(resp.content or "")
            except ValidationError as exc:
                _log.warning(
                    "llm_structured_output_invalid",
                    model=model,
                    attempt=attempt,
                    errors=exc.error_count(),
                )
                convo = [
                    *convo,
                    {"role": "assistant", "content": resp.content or ""},
                    {
                        "role": "user",
                        "content": _RETRY_HINT + exc.json(include_url=False, include_input=False),
                    },
                ]
                continue
            return ChatResult(
                resp.content, resp.tool_calls, parsed, prompt_tokens, completion_tokens, attempt
            )
        raise AppError(LLM_PARSE_FAILED, f"模型输出解析失败（{model}）")

    def _after_call(
        self,
        name: str,
        model: str,
        messages: list[Message],
        resp: BackendChatResponse | None,
        started: float,
        attempt: int,
        error: str | None,
    ) -> None:
        duration_ms = int((time.perf_counter() - started) * 1000)
        p = resp.prompt_tokens if resp else 0
        c = resp.completion_tokens if resp else 0
        if resp is not None:
            self.usage.record(model, p, c)
        _log.info(
            "llm_call",
            name=name,
            model=model,
            attempt=attempt,
            duration_ms=duration_ms,
            prompt_tokens=p,
            completion_tokens=c,
            error=error,
        )
        output: Any = None
        if resp is not None:
            output = resp.content or [tc.__dict__ for tc in resp.tool_calls]
        self._tracer.report(
            name=name,
            model=model,
            messages=messages,
            output=output,
            usage={"input": p, "output": c},
            duration_ms=duration_ms,
            error=error,
        )

    async def embed(self, texts: list[str], model: str = "embed") -> list[list[float]]:
        """向量化，按输入顺序返回。"""
        if not texts:
            return []
        vectors: list[list[float]] = await self._guarded(
            model, self.backend.embed(model=model, endpoint=self._endpoint(model), texts=texts)
        )
        if len(vectors) != len(texts):
            raise AppError(LLM_UNAVAILABLE, "向量数量与输入不一致")
        return vectors

    async def rerank(
        self, query: str, docs: list[str], model: str = "rerank"
    ) -> list[tuple[int, float]]:
        """重排，返回 ``(文档下标, 分数)``，按分数降序。"""
        if not docs:
            return []
        scores: list[float] = await self._guarded(
            model,
            self.backend.rerank(
                model=model, endpoint=self._endpoint(model), query=query, documents=docs
            ),
        )
        return sorted(enumerate(scores), key=lambda x: x[1], reverse=True)


# ----------------------------------------------------------------------------- OpenAI 兼容后端


def _require(endpoint: LLMEndpoint | None, model: str) -> LLMEndpoint:
    if endpoint is None:
        raise AppError(LLM_UNAVAILABLE, f"逻辑模型名未在 ADP_LLM_ENDPOINTS 中配置：{model}")
    return endpoint


def _api_key(endpoint: LLMEndpoint) -> str:
    """读取 ``api_key_env`` 指向的变量；未配置或为空时用占位值（vLLM 默认不校验 key）。"""
    key = env_value(endpoint.api_key_env) if endpoint.api_key_env else ""
    return key or "EMPTY"


class OpenAIBackend:
    """OpenAI 兼容端点（vLLM 等）；rerank 使用 vLLM / Jina 风格的 ``POST {base_url}/rerank``。"""

    def __init__(
        self,
        timeout_s: float,
        http_client: httpx.AsyncClient | None = None,
        openai_http_client: Any = None,
    ) -> None:
        """``timeout_s`` 同时作为 HTTP 超时。

        测试注入：``http_client`` 用于 rerank（httpx）；``openai_http_client`` 传给
        ``AsyncOpenAI``（openai SDK 3.x 基于 httpx2，类型不同）。
        """
        self.timeout_s = timeout_s
        self._http = http_client
        self._openai_http = openai_http_client
        self._clients: dict[tuple[str, str], Any] = {}
        self._keys: dict[str, str] = {}

    def _key(self, endpoint: LLMEndpoint) -> str:
        """每个 ``api_key_env`` 只读取一次并缓存（避免每次调用都读 .env）。"""
        env_name = endpoint.api_key_env or ""
        if env_name not in self._keys:
            self._keys[env_name] = _api_key(endpoint)
        return self._keys[env_name]

    def _client(self, endpoint: LLMEndpoint) -> Any:
        from openai import AsyncOpenAI

        key = (endpoint.base_url, self._key(endpoint))
        if key not in self._clients:
            self._clients[key] = AsyncOpenAI(
                base_url=endpoint.base_url,
                api_key=key[1],
                timeout=self.timeout_s,
                max_retries=0,
                http_client=self._openai_http,
            )
        return self._clients[key]

    @staticmethod
    def _map_error(exc: Exception, model: str) -> AppError:
        import openai

        if isinstance(exc, openai.APITimeoutError):
            return AppError(LLM_TIMEOUT, f"模型调用超时（{model}）")
        if isinstance(exc, openai.BadRequestError) and "context" in str(exc).lower():
            return AppError(LLM_CONTEXT_TOO_LONG)
        return AppError(LLM_UNAVAILABLE, f"模型服务不可用（{model}）")

    async def chat(
        self,
        *,
        model: str,
        endpoint: LLMEndpoint | None,
        messages: list[Message],
        tools: list[dict[str, Any]] | None,
        response_format: dict[str, Any] | None,
    ) -> BackendChatResponse:
        """调用 ``/chat/completions``。"""
        import openai

        ep = _require(endpoint, model)
        kwargs: dict[str, Any] = {"model": ep.model, "messages": messages}
        if tools:
            kwargs["tools"] = tools
        if response_format:
            kwargs["response_format"] = response_format
        try:
            resp = await self._client(ep).chat.completions.create(**kwargs)
        except openai.OpenAIError as exc:
            raise self._map_error(exc, model) from None
        msg = resp.choices[0].message
        try:
            calls = [
                ToolCall(
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments or "{}"),
                    id=tc.id or "",
                )
                for tc in (msg.tool_calls or [])
            ]
        except json.JSONDecodeError:
            raise AppError(LLM_PARSE_FAILED, f"工具调用参数不是合法 JSON（{model}）") from None
        usage = resp.usage
        return BackendChatResponse(
            content=msg.content,
            tool_calls=calls,
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
        )

    async def embed(
        self, *, model: str, endpoint: LLMEndpoint | None, texts: list[str]
    ) -> list[list[float]]:
        """调用 ``/embeddings``。"""
        import openai

        ep = _require(endpoint, model)
        try:
            resp = await self._client(ep).embeddings.create(model=ep.model, input=texts)
        except openai.OpenAIError as exc:
            raise self._map_error(exc, model) from None
        return [list(d.embedding) for d in sorted(resp.data, key=lambda d: d.index)]

    async def rerank(
        self, *, model: str, endpoint: LLMEndpoint | None, query: str, documents: list[str]
    ) -> list[float]:
        """调用 ``POST {base_url}/rerank``。

        响应格式 ``{"results": [{"index": int, "relevance_score": float}]}``。
        """
        ep = _require(endpoint, model)
        url = ep.base_url.rstrip("/") + "/rerank"
        headers = {"Authorization": f"Bearer {self._key(ep)}"}
        body = {"model": ep.model, "query": query, "documents": documents}
        try:
            if self._http is not None:
                resp = await self._http.post(url, json=body, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                    resp = await client.post(url, json=body, headers=headers)
            resp.raise_for_status()
        except httpx.TimeoutException:
            raise AppError(LLM_TIMEOUT, f"模型调用超时（{model}）") from None
        except httpx.HTTPError:
            raise AppError(LLM_UNAVAILABLE, f"模型服务不可用（{model}）") from None
        scores = [0.0] * len(documents)
        for item in resp.json().get("results", []):
            scores[int(item["index"])] = float(item["relevance_score"])
        return scores
