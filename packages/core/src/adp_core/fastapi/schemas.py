"""统一响应包络的 Pydantic 模型，供路由 ``response_model`` 使用，使 OpenAPI 与契约一致。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class Envelope[T](BaseModel):
    """``{code, message, data, trace_id}``（docs/02-工程规范.md §6）。"""

    code: int = Field(description="0 表示成功，其余见错误码表")
    message: str
    data: T | None = None
    trace_id: str


class ErrorEnvelope(BaseModel):
    """错误响应（data 一般为 null）。"""

    code: int
    message: str
    data: Any = None
    trace_id: str
