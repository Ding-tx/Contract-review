import io
import json

from adp_core.fastapi import TRACE_HEADER, TraceMiddleware
from adp_core.logging import configure_logging, get_logger, get_trace_id
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(TraceMiddleware)

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        get_logger("test").info("ping")
        return {"trace_id": get_trace_id()}

    return app


def test_generates_trace_id_when_missing() -> None:
    resp = TestClient(_app()).get("/ping")
    trace_id = resp.headers[TRACE_HEADER]
    assert len(trace_id) == 32
    assert resp.json()["trace_id"] == trace_id


def test_passes_through_incoming_trace_id() -> None:
    resp = TestClient(_app()).get("/ping", headers={TRACE_HEADER: "abc-123"})
    assert resp.headers[TRACE_HEADER] == "abc-123"
    assert resp.json()["trace_id"] == "abc-123"


def test_rejects_malformed_trace_id() -> None:
    resp = TestClient(_app()).get("/ping", headers={TRACE_HEADER: "bad id;" + "x" * 80})
    assert resp.headers[TRACE_HEADER] != "bad id;" + "x" * 80
    assert len(resp.headers[TRACE_HEADER]) == 32


def test_log_inside_request_carries_trace_id() -> None:
    buf = io.StringIO()
    configure_logging("demo-svc", stream=buf)
    TestClient(_app()).get("/ping", headers={TRACE_HEADER: "req-1"})
    records = [json.loads(x) for x in buf.getvalue().splitlines()]
    assert {"event": "ping", "trace_id": "req-1"}.items() <= records[-1].items()
