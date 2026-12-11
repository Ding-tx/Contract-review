"""基础 FastAPI 应用工厂：中间件、异常处理、/healthz、/readyz（docs/03-部署规范.md §4）。"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from adp_core.errors import INTERNAL_ERROR
from adp_core.fastapi.handlers import envelope, install_exception_handlers, ok
from adp_core.fastapi.middleware import TraceMiddleware, UnhandledErrorMiddleware
from adp_core.logging import get_logger

_log = get_logger(__name__)


@dataclass(frozen=True)
class ReadinessCheck:
    """一个就绪检查：``check`` 抛异常或超时即视为失败。"""

    name: str
    check: Callable[[], Awaitable[object]]
    timeout_s: float = 3.0


async def _run_check(item: ReadinessCheck) -> str | None:
    """返回 None 表示通过，否则返回失败原因（只含异常类型，不含连接串等细节）。"""
    try:
        await asyncio.wait_for(item.check(), timeout=item.timeout_s)
    except TimeoutError:
        return "timeout"
    except Exception as exc:
        _log.warning("readiness_check_failed", check=item.name, exc_type=type(exc).__name__)
        return type(exc).__name__
    return None


def create_base_app(
    title: str,
    version: str = "0.1.0",
    readiness_checks: Sequence[ReadinessCheck] = (),
    **fastapi_kwargs: object,
) -> FastAPI:
    """创建带 TraceMiddleware、统一异常处理、/healthz、/readyz 的 FastAPI 应用。"""
    app = FastAPI(title=title, version=version, **fastapi_kwargs)  # type: ignore[arg-type]
    # add_middleware 后加的在外层：TraceMiddleware → UnhandledErrorMiddleware → 路由
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(TraceMiddleware)
    install_exception_handlers(app)
    checks = tuple(readiness_checks)

    @app.get("/healthz", summary="存活检查")
    async def healthz() -> dict[str, object]:
        return ok({"status": "ok"})

    @app.get("/readyz", summary="就绪检查", responses={503: {"description": "依赖不可用"}})
    async def readyz() -> JSONResponse:
        results = await asyncio.gather(*(_run_check(c) for c in checks))
        detail = {c.name: (r or "ok") for c, r in zip(checks, results, strict=True)}
        failed = [c.name for c, r in zip(checks, results, strict=True) if r is not None]
        if failed:
            body = envelope(
                INTERNAL_ERROR,
                "依赖不可用",
                {"status": "not_ready", "failed": failed, "checks": detail},
            )
            return JSONResponse(status_code=503, content=body)
        return JSONResponse(content=ok({"status": "ready", "failed": [], "checks": detail}))

    return app
