"""contract-review 测试公共 fixture。"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from adp_core.auth import UserRecord, hash_password
from adp_core.fastapi import ReadinessCheck
from adp_core.logging import configure_logging
from adp_core.storage import InMemoryStorage
from contract_review.settings import Settings
from pydantic import SecretStr

TENANT = "00000000-0000-0000-0000-000000000001"


def _make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "jwt_secret": SecretStr("unit-test-secret-0123456789abcdef"),
        "database_url": "postgresql+asyncpg://u:p@127.0.0.1:1/none",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


class MemoryUserStore:
    def __init__(self, *users: UserRecord) -> None:
        self.users = {u.username: u for u in users}

    async def get_by_username(self, username: str) -> UserRecord | None:
        return self.users.get(username)


def _make_user(
    username: str = "alice", password: str = "pw-alice", role: str = "legal_staff"
) -> UserRecord:
    return UserRecord(
        id="00000000-0000-0000-0000-0000000000a1",
        tenant_id=TENANT,
        username=username,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )


@pytest.fixture(autouse=True)
def _fresh_logging() -> None:
    """每个测试开始时让日志写到当前的 sys.stdout。

    捕获日志的测试（如 UC10 用 capfd）把 structlog 绑定到了临时流，测试结束后该流被关闭；
    不重置的话，后续测试在 create_app 之前写的日志会报 "I/O operation on closed file"。
    """
    configure_logging("contract-review-test")


@pytest.fixture
def storage() -> InMemoryStorage:
    return InMemoryStorage()


@pytest.fixture
def ok_checks() -> list[ReadinessCheck]:
    async def ok() -> None:
        return None

    return [ReadinessCheck("postgres", ok), ReadinessCheck("redis", ok)]


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    """构造不读 .env 的 Settings：``make_settings(redis_url=...)``。"""
    return _make_settings


@pytest.fixture
def make_user() -> Callable[..., UserRecord]:
    """构造带 argon2 哈希的用户记录。"""
    return _make_user


@pytest.fixture
def memory_user_store() -> type[MemoryUserStore]:
    """内存用户查询实现。"""
    return MemoryUserStore


def _docx_bytes(pages: int | None = 3, with_document: bool = True) -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        if with_document:
            zf.writestr("word/document.xml", "<w:document/>")
        if pages is not None:
            zf.writestr(
                "docProps/app.xml",
                f"<Properties><Pages>{pages}</Pages></Properties>",
            )
    return buf.getvalue()


def _pdf_bytes(pages: int = 2, encrypted: bool = False) -> bytes:
    objs = b"".join(b"%d 0 obj << /Type /Page >> endobj\n" % (i + 3) for i in range(pages))
    enc = b"/Encrypt 9 0 R " if encrypted else b""
    head = b"%PDF-1.7\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    pages_obj = b"2 0 obj << /Type /Pages /Count " + str(pages).encode() + b" >> endobj\n"
    return head + pages_obj + objs + b"trailer << " + enc + b"/Root 1 0 R >>\n%%EOF\n"


@pytest.fixture
def docx_bytes() -> Callable[..., bytes]:
    """构造最小 docx（zip + word/document.xml + docProps/app.xml）。"""
    return _docx_bytes


@pytest.fixture
def pdf_bytes() -> Callable[..., bytes]:
    """构造最小 pdf。"""
    return _pdf_bytes


def _docx_document(
    paragraphs: list[str], header: str = "", footer: str = "", page_break_before: int = -1
) -> bytes:
    import io

    from docx import Document
    from docx.enum.text import WD_BREAK

    doc = Document()
    for i, text in enumerate(paragraphs):
        p = doc.add_paragraph()
        if i == page_break_before:
            p.add_run().add_break(WD_BREAK.PAGE)
        p.add_run(text)
    if header:
        doc.sections[0].header.paragraphs[0].text = header
    if footer:
        doc.sections[0].footer.paragraphs[0].text = footer
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture
def real_docx() -> Callable[..., bytes]:
    """用 python-docx 生成真实 docx：``real_docx(["第一条 ...", ...], header=..., footer=...)``。"""
    return _docx_document


async def _convert_to_pdf(docx: bytes) -> bytes:
    """soffice --headless --convert-to pdf；返回 PDF 内容。"""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    assert soffice, "需要 LibreOffice（CI 集成测试 job 会安装 libreoffice-writer）"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "annotated.docx"
        src.write_bytes(docx)
        proc = await asyncio.create_subprocess_exec(
            soffice,
            f"-env:UserInstallation=file://{tmp}/profile",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            tmp,
            str(src),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(proc.communicate(), timeout=180)
        out = Path(tmp) / "annotated.pdf"
        assert proc.returncode == 0 and out.is_file()
        return out.read_bytes()


@pytest.fixture
def docx_to_pdf() -> Callable[[bytes], Awaitable[bytes]]:
    """用 LibreOffice headless 把 docx 转成 PDF（集成测试；CI 的集成 job 会安装 LibreOffice）。"""
    return _convert_to_pdf
