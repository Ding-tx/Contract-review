"""FastAPI 相关公共组件。"""

from adp_core.fastapi.middleware import TRACE_HEADER, TraceMiddleware

__all__ = ["TRACE_HEADER", "TraceMiddleware"]
