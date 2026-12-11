"""CR-04 / AC7：上传文件校验。"""

from collections.abc import Callable

import pytest
from adp_core.errors import AppError
from contract_review.domain.files import OLE_MAGIC, inspect_upload

MB = 1 << 20


def _code(fn: Callable[[], object]) -> int:
    with pytest.raises(AppError) as exc:
        fn()
    return exc.value.code


def test_valid_docx_reads_page_count(docx_bytes: Callable[..., bytes]) -> None:
    info = inspect_upload("采购合同.DOCX", docx_bytes(pages=12), max_bytes=MB, max_pages=200)
    assert (info.file_type, info.page_count) == ("docx", 12)


def test_valid_pdf_counts_pages(pdf_bytes: Callable[..., bytes]) -> None:
    info = inspect_upload("a.pdf", pdf_bytes(pages=3), max_bytes=MB, max_pages=200)
    assert (info.file_type, info.page_count) == ("pdf", 3)


@pytest.mark.parametrize("name", ["报价.xlsx", "合同.doc", "合同", "x.txt", ""])
def test_unsupported_extension_30001(name: str, docx_bytes: Callable[..., bytes]) -> None:
    assert _code(lambda: inspect_upload(name, docx_bytes(), max_bytes=MB, max_pages=9)) == 30001


def test_xlsx_renamed_to_docx_30001(docx_bytes: Callable[..., bytes]) -> None:
    fake = docx_bytes(with_document=False)  # 合法 zip 但没有 word/document.xml
    assert _code(lambda: inspect_upload("a.docx", fake, max_bytes=MB, max_pages=9)) == 30001


def test_text_renamed_to_pdf_30001() -> None:
    assert _code(lambda: inspect_upload("a.pdf", b"hello", max_bytes=MB, max_pages=9)) == 30001


def test_oversize_30005_http_413(pdf_bytes: Callable[..., bytes]) -> None:
    data = pdf_bytes() + b"0" * MB
    with pytest.raises(AppError) as exc:
        inspect_upload("big.pdf", data, max_bytes=MB, max_pages=9)
    assert exc.value.code == 30005
    assert exc.value.http_status == 413


def test_encrypted_docx_30002() -> None:
    data = OLE_MAGIC + b"\x00" * 512
    with pytest.raises(AppError) as exc:
        inspect_upload("加密.docx", data, max_bytes=MB, max_pages=9)
    assert exc.value.code == 30002
    assert exc.value.http_status == 422


def test_encrypted_pdf_30002(pdf_bytes: Callable[..., bytes]) -> None:
    data = pdf_bytes(encrypted=True)
    assert _code(lambda: inspect_upload("a.pdf", data, max_bytes=MB, max_pages=9)) == 30002


def test_corrupt_docx_30002(docx_bytes: Callable[..., bytes]) -> None:
    data = docx_bytes()[:40]  # 截断的 zip
    assert _code(lambda: inspect_upload("a.docx", data, max_bytes=MB, max_pages=9)) == 30002


def test_truncated_pdf_30002(pdf_bytes: Callable[..., bytes]) -> None:
    data = pdf_bytes()[:-10]
    assert _code(lambda: inspect_upload("a.pdf", data, max_bytes=MB, max_pages=9)) == 30002


def test_empty_file_30002() -> None:
    assert _code(lambda: inspect_upload("a.pdf", b"", max_bytes=MB, max_pages=9)) == 30002


def test_too_many_pages_30004(docx_bytes: Callable[..., bytes]) -> None:
    data = docx_bytes(pages=201)
    assert _code(lambda: inspect_upload("a.docx", data, max_bytes=MB, max_pages=200)) == 30004


def test_unknown_page_count_is_allowed(docx_bytes: Callable[..., bytes]) -> None:
    info = inspect_upload("a.docx", docx_bytes(pages=None), max_bytes=MB, max_pages=1)
    assert info.page_count is None
