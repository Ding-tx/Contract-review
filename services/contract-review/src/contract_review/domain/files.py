"""上传文件校验：格式、大小、加密 / 损坏、页数（PRD F1、AC7；错误码见技术设计 §10）。

只做轻量的结构检查，不解析正文；准确页数以解析阶段（MinerU）为准。
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePath

from adp_core.errors import AppError

from contract_review.domain.models import FileType
from contract_review.errors import (
    FILE_TOO_LARGE,
    FILE_UNREADABLE,
    TOO_MANY_PAGES,
    UNSUPPORTED_FILE,
)

OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
"""OLE 复合文档头：加密的 docx 会被包成这种格式（也可能是老式 .doc）。"""
ZIP_MAGIC = b"PK\x03\x04"
PDF_MAGIC = b"%PDF-"
_APP_XML_MAX = 1 << 20
_PAGES_RE = re.compile(rb"<(?:\w+:)?Pages>(\d+)</(?:\w+:)?Pages>")
_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")

CONTENT_TYPES: dict[str, str] = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


@dataclass(frozen=True)
class FileInfo:
    """校验通过的文件信息。"""

    file_type: FileType
    page_count: int | None


def _file_type(filename: str) -> FileType:
    suffix = PurePath(filename or "").suffix.lower()
    if suffix == ".docx":
        return "docx"
    if suffix == ".pdf":
        return "pdf"
    raise AppError(UNSUPPORTED_FILE)


def _inspect_docx(data: bytes) -> int | None:
    if data.startswith(OLE_MAGIC):
        raise AppError(FILE_UNREADABLE, "文件已加密或为旧版 Word 格式，请另存为未加密的 docx")
    if not data.startswith(ZIP_MAGIC):
        raise AppError(UNSUPPORTED_FILE, "文件内容不是 docx")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "word/document.xml" not in names:
                raise AppError(UNSUPPORTED_FILE, "文件内容不是 docx")
            if "docProps/app.xml" not in names:
                return None
            info = zf.getinfo("docProps/app.xml")
            if info.file_size > _APP_XML_MAX:
                return None
            match = _PAGES_RE.search(zf.read(info))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, OSError) as exc:
        raise AppError(FILE_UNREADABLE) from exc
    return int(match.group(1)) if match and int(match.group(1)) > 0 else None


def _inspect_pdf(data: bytes) -> int | None:
    if PDF_MAGIC not in data[:1024]:
        raise AppError(UNSUPPORTED_FILE, "文件内容不是 pdf")
    if b"%%EOF" not in data[-2048:]:
        raise AppError(FILE_UNREADABLE, "pdf 文件不完整或已损坏")
    if b"/Encrypt" in data:
        raise AppError(FILE_UNREADABLE, "pdf 已加密，请先解除密码保护")
    pages = len(_PDF_PAGE_RE.findall(data))
    return pages or None  # 页对象在压缩对象流中时数不到，留给解析阶段


def inspect_upload(filename: str, data: bytes, *, max_bytes: int, max_pages: int) -> FileInfo:
    """校验上传文件；不合法时抛 ``AppError``（30001 / 30002 / 30004 / 30005）。"""
    file_type = _file_type(filename)
    if len(data) > max_bytes:
        raise AppError(FILE_TOO_LARGE, f"文件超过大小上限（{max_bytes // (1 << 20)}MB）")
    if not data:
        raise AppError(FILE_UNREADABLE, "文件为空")
    pages = _inspect_docx(data) if file_type == "docx" else _inspect_pdf(data)
    if pages is not None and pages > max_pages:
        raise AppError(TOO_MANY_PAGES, f"页数超过上限（{max_pages} 页）")
    return FileInfo(file_type=file_type, page_count=pages)
