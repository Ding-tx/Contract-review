"""CR-06：mock 解析器、docx → content_list、MinerU 客户端（MockTransport）。"""

import importlib.util
import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from adp_core.errors import AppError
from contract_review.infra.docx_content import docx_to_content_list, read_paragraphs
from contract_review.infra.fake_parser import FakeParser
from contract_review.infra.mineru_client import MineruClient, extract_content_list, make_parser

ROOT = Path(__file__).resolve().parents[4]


def test_docx_to_content_list_has_text_pages_and_furniture(
    real_docx: Callable[..., bytes],
) -> None:
    data = real_docx(
        ["采购合同", "第一条 标的", "", "第二条 价款"],
        header="机密文件",
        footer="ABC 公司",
        page_break_before=3,
    )
    items = docx_to_content_list(data)
    texts = [(i["type"], i.get("text"), i["page_idx"]) for i in items]
    assert ("text", "第一条 标的", 0) in texts
    assert ("text", "第二条 价款", 1) in texts
    assert ("header", "机密文件", 0) in texts and ("header", "机密文件", 1) in texts
    assert ("footer", "ABC 公司", 1) in texts
    assert ("page_number", "第 2 页 共 2 页", 1) in texts
    assert all(i.get("text") for i in items if i["type"] == "text")  # 空段落不进 content_list


def test_read_paragraphs_keeps_python_docx_indices(real_docx: Callable[..., bytes]) -> None:
    paras = read_paragraphs(real_docx(["甲", "", "乙"]))
    assert [(p.index, p.text) for p in paras] == [(0, "甲"), (1, ""), (2, "乙")]


async def test_fake_parser_returns_fixture_by_content_hash(
    tmp_path: Path, real_docx: Callable[..., bytes]
) -> None:
    data = real_docx(["第一条 测试"])
    (tmp_path / "case-1.docx").write_bytes(data)
    fixture = [{"type": "text", "text": "来自 fixture", "page_idx": 0}]
    (tmp_path / "case-1.parsed.json").write_text(json.dumps(fixture), encoding="utf-8")
    parser = FakeParser(tmp_path)
    assert await parser.parse(data, "docx", "随便.docx") == fixture
    assert parser.load_case("case-1") == fixture


async def test_fake_parser_generates_for_unknown_docx(
    tmp_path: Path, real_docx: Callable[..., bytes]
) -> None:
    items = await FakeParser(tmp_path).parse(real_docx(["第一条 新合同"]), "docx", "x.docx")
    assert any(i.get("text") == "第一条 新合同" for i in items)


async def test_fake_parser_unknown_pdf_is_30002(tmp_path: Path) -> None:
    with pytest.raises(AppError) as exc:
        await FakeParser(tmp_path).parse(b"%PDF-1.7 ...", "pdf", "x.pdf")
    assert exc.value.code == 30002
    with pytest.raises(AppError):
        FakeParser(tmp_path).load_case("missing")


def test_make_fake_parsed_script(tmp_path: Path, real_docx: Callable[..., bytes]) -> None:
    spec = importlib.util.spec_from_file_location("mfp", ROOT / "scripts" / "make_fake_parsed.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    src = tmp_path / "nda-001.docx"
    src.write_bytes(real_docx(["保密协议", "第一条 定义"]))
    assert mod.main([str(src)]) == 0
    items = json.loads((tmp_path / "nda-001.parsed.json").read_text(encoding="utf-8"))
    assert [i["text"] for i in items if i["type"] == "text"] == ["保密协议", "第一条 定义"]


# ---------- MinerU 客户端 ----------

CONTENT = [{"type": "text", "text": "第一条", "page_idx": 0, "bbox": [1, 2, 3, 4]}]


async def test_mineru_client_posts_multipart_and_parses_string_content_list() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content
        body = {"backend": "pipeline", "results": {"合同": {"content_list": json.dumps(CONTENT)}}}
        return httpx.Response(200, json=body)

    client = MineruClient("http://mineru:8300/", 5, transport=httpx.MockTransport(handler))
    assert await client.parse(b"%PDF-", "pdf", "合同.pdf") == CONTENT
    assert seen["url"] == "http://mineru:8300/file_parse"
    body = seen["body"]
    assert isinstance(body, bytes)
    assert b'name="files"; filename="' in body
    assert b'name="lang_list"' in body and b"return_content_list" in body


def test_extract_content_list_variants() -> None:
    assert extract_content_list(CONTENT) == CONTENT
    assert extract_content_list({"results": {"a": {"content_list": CONTENT}}}) == CONTENT
    with pytest.raises(ValueError):
        extract_content_list({"results": {}})
    with pytest.raises(ValueError):
        extract_content_list({"results": {"a": {"md_content": "x"}}})


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow", request=r)),
        lambda r: httpx.Response(500, json={"detail": "boom"}),
        lambda r: httpx.Response(200, json={"unexpected": True}),
        lambda r: httpx.Response(200, content=b"not json"),
        lambda r: (_ for _ in ()).throw(httpx.ConnectError("down", request=r)),
    ],
    ids=["timeout", "http500", "bad-shape", "not-json", "connect-error"],
)
async def test_mineru_errors_map_to_30002(
    handler: Callable[[httpx.Request], httpx.Response],
) -> None:
    client = MineruClient("http://mineru:8300", 5, transport=httpx.MockTransport(handler))
    with pytest.raises(AppError) as exc:
        await client.parse(b"%PDF-", "pdf", "a.pdf")
    assert exc.value.code == 30002
    assert exc.value.http_status == 422


def test_make_parser_by_mode() -> None:
    assert isinstance(make_parser("real", "http://m", 1), MineruClient)
    assert isinstance(make_parser("mock", "http://m", 1), FakeParser)
