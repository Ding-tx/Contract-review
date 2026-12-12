"""mock 解析器（``CR_MINERU_MODE=mock``，技术设计 §9）。

按文件 sha256 在 ``evals/contract-review/files/`` 中找到同内容的样例，返回其
``<case_id>.parsed.json``；找不到时 docx 现场用 python-docx 生成 content_list，pdf 报 30002。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from adp_core.errors import AppError
from adp_core.logging import get_logger

from contract_review.domain.ports import ContentList
from contract_review.errors import FILE_UNREADABLE
from contract_review.infra.docx_content import docx_to_content_list

_log = get_logger(__name__)
CASE_SUFFIXES = (".docx", ".pdf")


def default_fixture_dir() -> Path | None:
    """仓库内的 ``evals/contract-review/files``；镜像中没有该目录时返回 None。"""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "evals" / "contract-review" / "files"
        if candidate.is_dir():
            return candidate
    return None


class FakeParser:
    """读取评测集的 parsed.json。"""

    def __init__(self, fixture_dir: Path | None = None) -> None:
        """``fixture_dir`` 缺省为仓库内的评测文件目录。"""
        self.fixture_dir = fixture_dir if fixture_dir is not None else default_fixture_dir()
        self._index: dict[str, Path] | None = None

    def _build_index(self) -> dict[str, Path]:
        index: dict[str, Path] = {}
        if self.fixture_dir is None:
            return index
        for f in sorted(self.fixture_dir.iterdir()):
            parsed = f.with_name(f"{f.stem}.parsed.json")
            if f.suffix.lower() in CASE_SUFFIXES and parsed.is_file():
                index[hashlib.sha256(f.read_bytes()).hexdigest()] = parsed
        return index

    def load_case(self, case_id: str) -> ContentList:
        """按 case_id 读取 parsed.json（评测直接使用）。"""
        if self.fixture_dir is None:
            raise AppError(FILE_UNREADABLE, "mock 模式找不到评测文件目录")
        path = self.fixture_dir / f"{case_id}.parsed.json"
        if not path.is_file():
            raise AppError(FILE_UNREADABLE, "mock 模式没有该样例的解析结果")
        data: ContentList = json.loads(path.read_text(encoding="utf-8"))
        return data

    async def parse(self, data: bytes, file_type: str, filename: str) -> ContentList:
        """按内容哈希匹配样例；docx 无样例时现场生成。"""
        if self._index is None:
            self._index = self._build_index()
        parsed = self._index.get(hashlib.sha256(data).hexdigest())
        if parsed is not None:
            _log.info("fake_parse_fixture", case_id=parsed.name.removesuffix(".parsed.json"))
            result: ContentList = json.loads(parsed.read_text(encoding="utf-8"))
            return result
        if file_type == "docx":
            try:
                return docx_to_content_list(data)
            except Exception as exc:
                raise AppError(FILE_UNREADABLE) from exc
        raise AppError(FILE_UNREADABLE, "mock 模式没有该 PDF 的解析结果，请使用 real 模式")
