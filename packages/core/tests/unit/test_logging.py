import io
import json
from collections.abc import Iterator

import pytest
from adp_core.logging import (
    configure_logging,
    get_logger,
    get_trace_id,
    reset_trace_id,
    set_trace_id,
)


@pytest.fixture
def stream() -> Iterator[io.StringIO]:
    buf = io.StringIO()
    configure_logging("demo-svc", level="INFO", stream=buf)
    yield buf


def _lines(buf: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in buf.getvalue().splitlines() if line]


def test_json_line_has_required_fields(stream: io.StringIO) -> None:
    token = set_trace_id("trace-abc")
    try:
        get_logger(__name__).info("review.started", task_id="t-1", duration_ms=12)
    finally:
        reset_trace_id(token)
    (record,) = _lines(stream)
    for key in ("ts", "level", "service", "trace_id", "event"):
        assert key in record
    assert record["level"] == "info"
    assert record["service"] == "demo-svc"
    assert record["trace_id"] == "trace-abc"
    assert record["event"] == "review.started"
    assert record["task_id"] == "t-1"
    assert get_trace_id() == ""


def test_redaction_masks_listed_keys(stream: io.StringIO) -> None:
    get_logger().info(
        "upload",
        phone="13800000000",
        id_card="110101199001011234",
        content="甲方应于……",
        Text="条款原文",
        password="pw",
        token="tk",
        sql_result=[1, 2],
        nested={"token": "tk2", "keep": "ok", "items": [{"content": "原文"}]},
        filename="a.docx",
    )
    (record,) = _lines(stream)
    for key in ("phone", "id_card", "content", "Text", "password", "token", "sql_result"):
        assert record[key] == "***", key
    assert record["nested"] == {"token": "***", "keep": "ok", "items": [{"content": "***"}]}
    assert record["filename"] == "a.docx"
    raw = stream.getvalue()
    assert "13800000000" not in raw
    assert "条款原文" not in raw


def test_level_filter(stream: io.StringIO) -> None:
    get_logger().debug("hidden")
    get_logger().warning("shown")
    assert [r["event"] for r in _lines(stream)] == ["shown"]


def test_chinese_not_escaped(stream: io.StringIO) -> None:
    get_logger().info("合同已上传")
    assert "合同已上传" in stream.getvalue()


def test_module_level_logger_created_before_configure_uses_new_config() -> None:
    """模块级 ``_log = get_logger(__name__)`` 在 configure_logging 之前创建，也必须按新配置输出。"""
    early = get_logger("early.module")
    buf = io.StringIO()
    configure_logging("late-svc", stream=buf)
    early.info("after_configure")
    (record,) = _lines(buf)
    assert record["service"] == "late-svc"
    assert record["logger"] == "early.module"


def _raise_chained() -> None:
    try:
        raise KeyError("甲方：某某科技有限公司 证件号 110101199001011234")
    except KeyError as inner:
        raise ValueError("INSERT … [parameters: ('合同正文第三条付款方式',)]") from inner


@pytest.mark.parametrize("how", ["exception", "exc_info_obj"])
def test_exception_logged_without_message(stream: io.StringIO, how: str) -> None:
    log = get_logger(__name__)
    try:
        _raise_chained()
    except ValueError as exc:
        if how == "exception":
            log.exception("boom", task_id="t-1")
        else:
            log.error("boom", exc_info=exc)
    (record,) = _lines(stream)
    text = json.dumps(record, ensure_ascii=False)
    assert "合同正文" not in text and "某某科技" not in text and "1101011990" not in text
    rendered = str(record["exception"])
    assert rendered.startswith("builtins.ValueError at ")
    assert "_raise_chained" in rendered
    assert "caused by builtins.KeyError" in rendered
    assert "exc_info" not in record
