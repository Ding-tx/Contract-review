"""CR-15：参数校验、法规名归一化与 4 个 MCP 工具的注册和调用。"""

from datetime import date
from typing import Any, cast

import httpx2
import pytest
from adp_core.errors import AppError
from adp_mcp_kit import McpCallError, McpClient
from mcp_law_search.index.hybrid import Hit, HybridSearcher
from mcp_law_search.main import create_app, create_mcp
from mcp_law_search.service import LawService, hit_out, normalize_law_name
from mcp_law_search.settings import Settings
from pydantic import SecretStr


def _hit(no: str, law: str = "civil-code-2020") -> Hit:
    return Hit(
        law,
        "中华人民共和国民法典",
        no,
        f"第{no}条",
        None,
        "内容",
        "现行有效",
        date(2021, 1, 1),
        "法律",
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("《中华人民共和国合同法》", "合同法"),
        ("合同法", "合同法"),
        ("《民法典》", "民法典"),
        (" 中华人民共和国 民法典 ", "民法典"),
    ],
)
def test_normalize_law_name(raw: str, expected: str) -> None:
    assert normalize_law_name(raw) == expected


def test_hit_out_fields() -> None:
    out = hit_out(_hit("585"))
    assert set(out) >= {
        "law_id",
        "law_name",
        "article_no",
        "article_label",
        "content",
        "validity",
        "score",
    }
    assert out["effective_date"] == "2021-01-01"


def _service() -> LawService:
    # 参数校验在查库之前完成，这里不需要数据库
    return LawService(cast(Any, None), cast(HybridSearcher, None), top_k_max=20)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"query": "a"}, "query"),
        ({"query": "违约金", "top_k": 21}, "top_k"),
        ({"query": "违约金", "top_k": 0}, "top_k"),
        ({"query": "违约金", "levels": ["规范性文件"]}, "层级"),
    ],
)
async def test_search_law_validation(kwargs: dict[str, Any], message: str) -> None:
    with pytest.raises(AppError, match=message) as exc:
        await _service().search_law(**kwargs)
    assert exc.value.code == 10001


async def test_get_article_validation() -> None:
    with pytest.raises(AppError, match="article_no"):
        await _service().get_article("civil-code-2020", "第五百八十五条")


async def test_check_validity_limit() -> None:
    with pytest.raises(AppError, match="50"):
        await _service().check_validity([{"law_name": "x"}] * 51)


class FakeService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def search_law(self, *args: Any) -> dict[str, Any]:
        self.calls.append(("search_law", args))
        return {"results": [hit_out(_hit("585"))], "kb_version": "t"}

    async def get_article(self, *args: Any) -> dict[str, Any]:
        self.calls.append(("get_article", args))
        return {"found": False}

    async def check_validity(self, *args: Any) -> dict[str, Any]:
        self.calls.append(("check_validity", args))
        raise AppError(10001, "citations 最多 50 条")

    async def list_sources(self, *args: Any) -> dict[str, Any]:
        self.calls.append(("list_sources", args))
        return {"kb_version": "t", "laws": []}


async def test_tools_registered_strict_and_callable() -> None:
    settings = Settings(_env_file=None, jwt_secret=SecretStr("unit-test-secret-0123456789abcdef"))
    fake = FakeService()
    mcp = create_mcp(cast(LawService, fake), tokens=["t-1"])
    app = create_app(settings, readiness_checks=[], mcp=mcp)

    def factory(headers: dict[str, str], timeout: float) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), headers=headers, timeout=timeout
        )

    async with app.router.lifespan_context(app):  # strict=True：签名与契约不一致会启动失败
        client = McpClient("http://testserver/mcp", "t-1", http_client_factory=factory)
        found = await client.call("search_law", {"query": "违约金过高", "top_k": 3})
        article = await client.call("get_article", {"law_id": "x", "article_no": "1"})
        sources = await client.call("list_sources", {})
        with pytest.raises(McpCallError, match="最多 50 条"):
            await client.call("check_validity", {"citations": [{"law_name": "合同法"}]})
        bad = McpClient("http://testserver/mcp", "wrong", http_client_factory=factory)
        with pytest.raises(McpCallError):
            await bad.call("list_sources", {})
    assert found["results"][0]["article_no"] == "585"
    assert article == {"found": False}
    assert sources["laws"] == []
    assert fake.calls[0] == ("search_law", ("违约金过高", 3, None, False))
