"""任务结束回调（技术设计 §6）：POST JSON 到 callback_url，HMAC-SHA256 签名，失败重试 3 次。"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

import httpx
from adp_core.logging import get_logger

from contract_review.domain.models import ReviewTask

_log = get_logger(__name__)
RETRIES = 3
BACKOFF_S = 1.0
EVENT = "review.finished"


def callback_body(task: ReviewTask) -> bytes:
    """回调请求体（契约 ReviewCallback）：紧凑 JSON，键排序，签名针对这串字节。"""
    payload: dict[str, Any] = {
        "task_id": str(task.id),
        "contract_id": str(task.contract_id),
        "status": task.status,
        "stats": task.stats,
        "error_code": task.error_code,
        "error_message": task.error_message,
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def sign(body: bytes, secret: str) -> str:
    """hex(HMAC-SHA256(body, secret))。"""
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class HttpCallbackNotifier:
    """``CallbackNotifier`` 的 httpx 实现。不跟随重定向；日志只记主机名、状态码与次数。"""

    def __init__(
        self,
        secret: str,
        *,
        timeout_s: float = 10.0,
        retries: int = RETRIES,
        backoff_s: float = BACKOFF_S,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """``transport`` / ``sleep`` 供测试注入。"""
        self.secret = secret
        self.timeout_s = timeout_s
        self.retries = retries
        self.backoff_s = backoff_s
        self.transport = transport
        self.sleep = sleep

    async def notify(self, task: ReviewTask) -> bool:
        """最多 1 + retries 次，间隔 backoff_s * 2^n。"""
        if not task.callback_url:
            return False
        body = callback_body(task)
        headers = {
            "Content-Type": "application/json",
            "X-Signature": sign(body, self.secret),
            "X-Event": EVENT,
        }
        host = urlsplit(task.callback_url).hostname or ""
        async with httpx.AsyncClient(
            timeout=self.timeout_s, transport=self.transport, follow_redirects=False
        ) as client:
            for attempt in range(1, self.retries + 2):
                try:
                    resp = await client.post(task.callback_url, content=body, headers=headers)
                    if 200 <= resp.status_code < 300:
                        _log.info("callback_sent", task_id=str(task.id), host=host, attempt=attempt)
                        return True
                    reason = f"http_{resp.status_code}"
                except httpx.HTTPError as exc:
                    reason = type(exc).__name__
                _log.warning(
                    "callback_failed",
                    task_id=str(task.id),
                    host=host,
                    attempt=attempt,
                    reason=reason,
                )
                if attempt <= self.retries:
                    await self.sleep(self.backoff_s * 2 ** (attempt - 1))
        return False
