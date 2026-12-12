"""MinerU ``mineru-api`` 客户端（技术设计 §9）。

``POST {CR_MINERU_URL}/file_parse``（multipart：files、lang_list=ch、return_content_list=true），
从响应 ``results.<文件名>.content_list`` 取 content_list（字符串或列表均可）。
不同 MinerU 版本字段可能不同，接入真实服务时以部署版本的 /docs 为准并更新 fixtures。
"""

from __future__ import annotations

import json
from pathlib import PurePath
from typing import Any

import httpx
from adp_core.errors import AppError
from adp_core.logging import get_logger

from contract_review.domain.ports import ContentList, Parser
from contract_review.errors import FILE_UNREADABLE

_log = get_logger(__name__)
CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def extract_content_list(body: Any) -> ContentList:
    """从 /file_parse 响应中取出第一个文件的 content_list。"""
    if isinstance(body, list):
        return body
    results = body.get("results") if isinstance(body, dict) else None
    if not isinstance(results, dict) or not results:
        raise ValueError("响应中没有 results")
    first = next(iter(results.values()))
    raw = first.get("content_list") if isinstance(first, dict) else None
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, list):
        raise ValueError("响应中没有 content_list")
    return raw


class MineruClient:
    """真实 MinerU 服务。"""

    def __init__(
        self,
        base_url: str,
        timeout_s: float,
        *,
        backend: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """``transport`` 供单测注入 MockTransport。"""
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.backend = backend
        self._transport = transport

    async def parse(self, data: bytes, file_type: str, filename: str) -> ContentList:
        """调用 /file_parse；超时、HTTP 错误、响应格式不符都转为 30002。"""
        name = f"{PurePath(filename).stem or 'contract'}.{file_type}"
        form: dict[str, str] = {
            "lang_list": "ch",
            "return_content_list": "true",
            "return_md": "false",
        }
        if self.backend:
            form["backend"] = self.backend
        files = {"files": (name, data, CONTENT_TYPES.get(file_type, "application/octet-stream"))}
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=self.timeout_s, transport=self._transport
            ) as client:
                resp = await client.post("/file_parse", data=form, files=files)
            resp.raise_for_status()
            return extract_content_list(resp.json())
        except httpx.TimeoutException as exc:
            _log.warning("mineru_timeout", timeout_s=self.timeout_s)
            raise AppError(FILE_UNREADABLE, "文档解析超时") from exc
        except httpx.HTTPStatusError as exc:
            _log.warning("mineru_http_error", status=exc.response.status_code)
            raise AppError(FILE_UNREADABLE, "文档解析失败") from exc
        except (httpx.HTTPError, ValueError) as exc:
            _log.warning("mineru_error", exc_type=type(exc).__name__)
            raise AppError(FILE_UNREADABLE, "文档解析失败") from exc


def make_parser(mode: str, base_url: str, timeout_s: float) -> Parser:
    """按 ``CR_MINERU_MODE`` 创建解析器。"""
    if mode == "real":
        return MineruClient(base_url, timeout_s)
    from contract_review.infra.fake_parser import FakeParser

    return FakeParser()
