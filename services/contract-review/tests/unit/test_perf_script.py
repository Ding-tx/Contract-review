"""CR-24：scripts/perf_contract.py（样例生成、百分位、并发流程用 MockTransport 驱动）。"""

import importlib.util
import io
import json
import sys
import uuid
from pathlib import Path
from types import ModuleType

import httpx
import pytest
from docx import Document

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "script_perf_contract", REPO_ROOT / "scripts" / "perf_contract.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


perf = _load()


def test_percentile_nearest_rank() -> None:
    values = [float(v) for v in range(1, 21)]
    assert perf.percentile(values, 50) == 10
    assert perf.percentile(values, 95) == 19
    assert perf.percentile([3.0, 1.0, 2.0, 5.0, 4.0], 95) == 5


def test_make_sample_inserts_numbered_clauses_before_other() -> None:
    doc = Document(io.BytesIO(perf.make_sample(20, marker="m-1")))
    heads = [p.text for p in doc.paragraphs if p.text.startswith("第") and "条 " in p.text]
    assert len(heads) == 7 + 18 + 1
    assert heads[7].startswith("第八条 ")
    assert heads[-1] == "第二十六条 其他"
    xml = doc.element.xml
    assert xml.count('w:type="page"') == 18
    assert doc.paragraphs[-1].text.endswith("m-1")


def test_chinese_numerals() -> None:
    assert [perf._cn(n) for n in (1, 10, 11, 20, 35)] == ["一", "十", "十一", "二十", "三十五"]


async def test_run_reports_p50_p95_with_mock_api() -> None:
    polls: dict[str, int] = {}
    uploads: list[bytes] = []
    now = [0.0]

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/auth/login":
            assert json.loads(request.content)["password"] == "pw"
            return httpx.Response(200, json={"data": {"access_token": "tok"}})
        assert request.headers["Authorization"] == "Bearer tok"
        if path == "/api/v1/contracts":
            uploads.append(request.content)
            return httpx.Response(200, json={"data": {"id": str(uuid.uuid4())}})
        if path == "/api/v1/reviews":
            tid = str(uuid.uuid4())
            polls[tid] = 0
            return httpx.Response(200, json={"data": {"id": tid, "status": "pending"}})
        tid = path.rsplit("/", 1)[-1]
        polls[tid] += 1
        done = polls[tid] >= 3
        status = "succeeded" if done else "reviewing"
        return httpx.Response(200, json={"data": {"id": tid, "status": status}})

    async def fake_sleep(s: float) -> None:
        now[0] += s

    report = await perf.run(
        "http://api",
        "admin",
        "pw",
        tasks=5,
        pages=4,
        poll_s=2.0,
        transport=httpx.MockTransport(handler),
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert report["succeeded"] == 5
    assert len(uploads) == 5 and len(set(uploads)) == 5  # 每个样例唯一，避免上传去重
    assert report["p95_s"] >= report["p50_s"] > 0
    assert {r["status"] for r in report["results"]} == {"succeeded"}


async def test_run_marks_timeout() -> None:
    now = [0.0]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(200, json={"data": {"access_token": "t"}})
        data = {"id": "x", "status": "reviewing"}
        return httpx.Response(200, json={"data": data})

    async def fake_sleep(s: float) -> None:
        now[0] += s

    report = await perf.run(
        "http://api",
        "a",
        "p",
        tasks=1,
        pages=3,
        timeout_s=10,
        transport=httpx.MockTransport(handler),
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert report["results"][0]["status"] == "timeout"
    assert report["succeeded"] == 0


def test_cli_save_sample(tmp_path: Path) -> None:
    out = tmp_path / "s.docx"
    assert perf.main(["--password", "x", "--pages", "5", "--save-sample", str(out)]) == 0
    assert Document(str(out)).paragraphs


@pytest.mark.parametrize("pages", [2, 20])
def test_sample_sizes(pages: int) -> None:
    assert perf.make_sample(pages)
