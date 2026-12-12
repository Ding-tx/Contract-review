"""CR-05 / CR-18：真实 PG + MinIO 上创建任务 → 执行完整状态图 → 意见入库；UC7 断点续跑。

模型与法规检索用 FakeLLM / fake MCP 注入（需要 make up PROFILE=infra）。
"""

import asyncio
import hashlib
import hmac
import io
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from adp_core.auth import Principal, issue_token
from adp_core.db import create_session_factory
from adp_core.storage import S3Storage
from adp_core.testing import make_test_engine, make_test_s3_storage, test_settings
from adp_llm import Gateway
from adp_llm.fake import FakeLLM
from contract_review import migrate
from contract_review.api.routes_reviews import DOCX_MEDIA_TYPE
from contract_review.domain.review.nodes import ReviewDeps, ReviewNodes
from contract_review.domain.review.runner import ReviewRunner
from contract_review.domain.review.workflow import NODE_PROGRESS, build_review_graph
from contract_review.infra.callback import HttpCallbackNotifier
from contract_review.infra.checkpoint import postgres_checkpointer
from contract_review.infra.docx_content import read_paragraphs
from contract_review.infra.fake_parser import FakeParser, default_fixture_dir
from contract_review.infra.llm import GatewayLLM, prompt_registry
from contract_review.infra.repo_sqlalchemy import (
    SqlReviewStore,
    SqlTaskRepo,
    SqlTaskStateStore,
)
from contract_review.main import create_app
from contract_review.seed import seed_checklists
from contract_review.settings import Settings
from contract_review.workers.tasks import run_review_async
from docx import Document
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

pytestmark = pytest.mark.integration
SEED = Path(__file__).resolve().parents[4] / "deploy" / "seed" / "contract-review" / "checklists"

AGENT_FINISH = {
    "action": "finish",
    "conclusion": {
        "verdict": "risk",
        "risk_level": "high",
        "clause_ids": [],
        "quote": "每逾期一日按逾期金额的千分之五向乙方支付违约金",
        "reason": "违约金不对等",
        "suggestion": "改为双方同一标准",
        "law_refs": [{"law_id": "civil-code-2020", "article_no": "585"}],
    },
}


def _batch_response() -> dict[str, Any]:
    # 每批都返回全部结论：不在本批的清单项会被 runner 过滤
    ok: dict[str, Any] = {"verdict": "ok", "risk_level": None, "clause_ids": [], "quote": None,
          "reason": "已约定", "suggestion": None}  # fmt: skip
    results = [{"item_id": i, **ok} for i in ("PUR-003", "PUR-007", "PUR-012", "PUR-020")]
    results.append({"item_id": "PUR-005", "verdict": "risk", "risk_level": "high",
                    "clause_ids": [], "quote": "甲方于合同签订后五个工作日内支付合同总价的100%",
                    "reason": "全额预付", "suggestion": "改为分期"})  # fmt: skip
    # UC5：quote 不在原文中
    results.append({"item_id": "PUR-015", "verdict": "risk", "risk_level": "low",
                    "clause_ids": [], "quote": "提交上海国际仲裁中心仲裁", "reason": "管辖",
                    "suggestion": "x"})  # fmt: skip
    return {"results": results}


RULES: list[dict[str, Any]] = [
    {"match": {"model": "chat-fast"},
     "response": {"content": {"contract_type": "purchase", "confidence": 0.95}}},
    {"match": {"contains": ["请开始深审"]},
     "response": {"content": {"action": "search_law", "args": {"query": "违约金"}}}},
    {"match": {"contains": ["工具结果（"]}, "response": {"content": AGENT_FINISH}},
    {"match": {"contains": ["逐项审查下列清单项"]}, "response": {"content": _batch_response()}},
]  # fmt: skip


class FakeLaw:
    async def search_law(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        return [{"law_id": "civil-code-2020", "law_name": "中华人民共和国民法典",
                 "article_no": "585", "article_label": "第五百八十五条",
                 "validity": "现行有效", "content": "违约金……"}]  # fmt: skip

    async def get_article(self, law_id: str, article_no: str) -> dict[str, Any]:
        return {"found": False}


class CountingParser(FakeParser):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def parse(self, data: bytes, file_type: str, filename: str) -> Any:
        self.calls += 1
        return await super().parse(data, file_type, filename)


def _unique_sample() -> bytes:
    """样例采购合同末尾加一段随机备注：每次运行内容不同，避免与历史数据去重。"""
    files = default_fixture_dir()
    assert files is not None
    doc = Document(io.BytesIO((files / "purchase-001.docx").read_bytes()))
    doc.add_paragraph(f"备注：测试编号 {uuid.uuid4().hex}")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


class Env:
    def __init__(self, make_settings: Callable[..., Settings]) -> None:
        self.url = test_settings().test_database_url
        self.settings = make_settings(database_url=self.url)
        self.storage: S3Storage = make_test_s3_storage("http://localhost:9000")
        self.gateway = Gateway(self.settings, backend=FakeLLM(RULES))

    async def prepare(self) -> None:
        await asyncio.to_thread(migrate.upgrade, self.url, "head")
        await seed_checklists(self.settings, SEED)

    async def create_task(
        self, sample: bytes | None = None, **body: Any
    ) -> tuple[str, str, AsyncClient, Any]:
        app = create_app(self.settings, storage=self.storage, readiness_checks=[], queue=Queue())
        principal = Principal(
            sub=str(uuid.uuid4()), tenant_id=self.settings.default_tenant_id, role="legal_staff"
        )
        token = issue_token(principal, self.settings.jwt_secret.get_secret_value(), 5)[0]
        headers = {"Authorization": f"Bearer {token}", "X-Trace-Id": "it-review-trace"}
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://t", headers=headers)
        up = await client.post(
            "/api/v1/contracts", files={"file": ("a.docx", sample or _unique_sample())}
        )
        contract_id = up.json()["data"]["id"]
        created = await client.post("/api/v1/reviews", json={"contract_id": contract_id, **body})
        task = created.json()["data"]
        assert (task["status"], task["progress"]) == ("pending", 0)
        return task["id"], contract_id, client, app


class Queue:
    def __init__(self) -> None:
        self.sent: list[tuple[uuid.UUID, str]] = []

    def enqueue(self, task_id: uuid.UUID, trace_id: str) -> None:
        self.sent.append((task_id, trace_id))


async def _rows(sql: str, **params: Any) -> list[Any]:
    engine = make_test_engine()
    try:
        async with engine.connect() as conn:
            return list(await conn.execute(text(sql), params))
    finally:
        await engine.dispose()


async def _cleanup(env: Env, contract_id: str) -> None:
    tenant = env.settings.default_tenant_id
    await env.storage.delete(f"{tenant}/contracts/{contract_id}/original.docx")


async def test_create_run_and_poll_review(
    make_settings: Callable[..., Settings], docx_to_pdf: Callable[[bytes], Awaitable[bytes]]
) -> None:
    env = Env(make_settings)
    await env.prepare()
    task_id, contract_id, client, app = await env.create_task()
    run = run_review_async(
        task_id, env.settings, storage=env.storage, gateway=env.gateway, law=FakeLaw()
    )
    assert await run == "succeeded"
    again = run_review_async(task_id, env.settings, storage=env.storage)
    assert await again == "succeeded"  # 重复投递幂等（已结束的任务直接跳过）
    polled = (await client.get(f"/api/v1/reviews/{task_id}")).json()["data"]
    download = await client.get(f"/api/v1/reviews/{task_id}/annotated.docx")
    # CR-21：意见列表、过滤、反馈（以最近一次为准）
    listed = (await client.get(f"/api/v1/reviews/{task_id}/findings")).json()["data"]
    highs = (await client.get(f"/api/v1/reviews/{task_id}/findings?risk_level=high")).json()
    fid = listed[0]["id"]
    fb_url = f"/api/v1/findings/{fid}/feedback"
    accepted = await client.post(fb_url, json={"action": "accept"})
    edited = await client.post(fb_url, json={"action": "edit", "edited_text": "改为分期付款"})
    bad_edit = await client.post(fb_url, json={"action": "edit"})
    missing = await client.post(
        f"/api/v1/findings/{uuid.uuid4()}/feedback", json={"action": "accept"}
    )
    relisted = (await client.get(f"/api/v1/reviews/{task_id}/findings")).json()["data"]
    await client.aclose()
    await app.state.container.engine.dispose()

    assert polled["status"] == "succeeded" and polled["progress"] == 100
    assert polled["finished_at"] is not None
    stats = polled["stats"]
    assert stats["duration_ms"] >= 0
    assert stats["citation_dropped"] == 1  # UC5：幻觉引用被丢弃
    rows = await _rows(
        "SELECT source, checklist_item_id, risk_level, citation_status, law_refs, sort_order "
        "FROM contract_review.findings WHERE task_id = :t ORDER BY sort_order",
        t=uuid.UUID(task_id),
    )
    assert len(rows) == stats["findings"] > 0
    assert [r.sort_order for r in rows] == list(range(len(rows)))
    by_item = {r.checklist_item_id: r for r in rows}
    assert by_item["PUR-005"].source == "agent"  # 高风险项经 Agent 深审
    assert by_item["PUR-005"].law_refs[0]["article_no"] == "585"
    assert "PUR-015" not in by_item
    assert any(r.source == "rule" for r in rows)
    parsed = await _rows(
        "SELECT parsed_ref, segment_quality FROM contract_review.review_tasks WHERE id = :t",
        t=uuid.UUID(task_id),
    )
    assert parsed[0].parsed_ref.endswith(f"/reviews/{task_id}/parsed.json")
    assert [f["id"] for f in listed] and len(listed) == len(rows)
    assert all(f["risk_level"] == "high" for f in highs["data"]) and highs["data"]
    assert listed[0]["locator"]["block_ids"]
    assert (accepted.status_code, edited.status_code) == (200, 200)
    assert (bad_edit.status_code, missing.status_code) == (400, 404)
    assert relisted[0]["feedback"] == "edit" and relisted[1]["feedback"] is None
    fb_rows = await _rows(
        "SELECT action, edited_text FROM contract_review.finding_feedback "
        "WHERE finding_id = :f ORDER BY created_at",
        f=uuid.UUID(fid),
    )
    assert [(r.action, r.edited_text) for r in fb_rows] == [
        ("accept", None),
        ("edit", "改为分期付款"),
    ]
    # CR-20：批注版可下载，批注数与意见数一致，LibreOffice 能打开
    assert download.status_code == 200
    assert download.headers["content-type"].startswith(DOCX_MEDIA_TYPE)
    doc = Document(io.BytesIO(download.content))
    assert len(doc.comments) == len(rows)
    assert (await docx_to_pdf(download.content)).startswith(b"%PDF")
    await _cleanup(env, contract_id)


class Killed(BaseException):
    """模拟 worker 被杀（不是 Exception，任务不会被标为失败）。"""


async def test_uc7_resume_after_worker_killed(make_settings: Callable[..., Settings]) -> None:
    env = Env(make_settings)
    await env.prepare()
    task_id, contract_id, client, app = await env.create_task()
    await client.aclose()
    await app.state.container.engine.dispose()

    first_parser = CountingParser()
    engine = make_test_engine()
    try:
        factory = create_session_factory(engine)
        deps = ReviewDeps(
            store=SqlReviewStore(factory),
            files=env.storage,
            parser=first_parser,
            read_paragraphs=read_paragraphs,
            llm=GatewayLLM(env.gateway),
            prompts=prompt_registry(),
            law=FakeLaw(),
        )

        async def killed(state: Any) -> dict[str, Any]:
            raise Killed

        nodes = {**ReviewNodes(deps).as_dict(), "checklist_review": killed}
        async with postgres_checkpointer(env.url) as saver:
            graph = build_review_graph(nodes, checkpointer=saver)
            with pytest.raises(Killed):
                await ReviewRunner(SqlTaskStateStore(factory), graph).run(uuid.UUID(task_id))
    finally:
        await engine.dispose()
    assert first_parser.calls == 1
    status = await _rows(
        "SELECT status, progress, started_at FROM contract_review.review_tasks WHERE id = :t",
        t=uuid.UUID(task_id),
    )
    assert (status[0].status, status[0].progress) == NODE_PROGRESS["rule_checks"]
    started_at = status[0].started_at

    # worker 重启：Celery 重新投递，走正常入口续跑
    second_parser = CountingParser()
    result = await run_review_async(
        task_id,
        env.settings,
        storage=env.storage,
        gateway=env.gateway,
        law=FakeLaw(),
        parser=second_parser,
    )
    assert result == "succeeded"
    assert second_parser.calls == 0  # parse 不重复执行
    final = await _rows(
        "SELECT status, progress, started_at, stats FROM contract_review.review_tasks "
        "WHERE id = :t",
        t=uuid.UUID(task_id),
    )
    assert (final[0].status, final[0].progress) == ("succeeded", 100)
    assert final[0].started_at == started_at
    assert final[0].stats["findings"] > 0
    checkpoints = await _rows(
        "SELECT count(*) AS n FROM lg_checkpoint.checkpoints WHERE thread_id = :t", t=task_id
    )
    assert checkpoints[0].n == 0  # 任务结束后检查点已删除（含条款原文）
    await _cleanup(env, contract_id)


# ---------- CR-22：UC8 回调、取消 ----------


class RecordingTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        self.requests.append(request)
        return httpx.Response(200)


async def test_uc8_callback_once_with_verifiable_signature(
    make_settings: Callable[..., Settings],
) -> None:
    env = Env(make_settings)
    await env.prepare()
    task_id, contract_id, client, app = await env.create_task(
        callback_url="https://callback.example.com/review"
    )
    await client.aclose()
    await app.state.container.engine.dispose()
    transport = RecordingTransport()
    secret = env.settings.callback_secret.get_secret_value()
    notifier = HttpCallbackNotifier(secret, transport=transport)
    kw: dict[str, Any] = {"storage": env.storage, "gateway": env.gateway, "law": FakeLaw()}
    assert await run_review_async(task_id, env.settings, notifier=notifier, **kw) == "succeeded"
    assert await run_review_async(task_id, env.settings, notifier=notifier, **kw) == "succeeded"
    (req,) = transport.requests  # 重复投递不再回调
    assert str(req.url) == "https://callback.example.com/review"
    expected = hmac.new(secret.encode(), req.content, hashlib.sha256).hexdigest()
    assert req.headers["X-Signature"] == expected
    payload = json.loads(req.content)
    assert (payload["task_id"], payload["status"]) == (task_id, "succeeded")
    assert payload["stats"]["findings"] > 0
    await _cleanup(env, contract_id)


async def test_cancel_stops_worker_at_next_node_boundary(
    make_settings: Callable[..., Settings],
) -> None:
    env = Env(make_settings)
    await env.prepare()
    task_id, contract_id, client, app = await env.create_task(
        callback_url="https://callback.example.com/review"
    )
    tid = uuid.UUID(task_id)
    tenant = uuid.UUID(env.settings.default_tenant_id)
    visited: list[str] = []
    transport = RecordingTransport()
    engine = make_test_engine()
    try:
        factory = create_session_factory(engine)
        deps = ReviewDeps(
            store=SqlReviewStore(factory),
            files=env.storage,
            parser=CountingParser(),
            read_paragraphs=read_paragraphs,
            llm=GatewayLLM(env.gateway),
            prompts=prompt_registry(),
            law=FakeLaw(),
        )
        real = ReviewNodes(deps).as_dict()

        async def classify_then_cancel(state: Any) -> dict[str, Any]:
            out: dict[str, Any] = await real["classify"](state)
            resp = await client.post(f"/api/v1/reviews/{task_id}/cancel")  # 用户点取消
            assert resp.json()["data"]["status"] == "cancelled"
            visited.append("classify")
            return out

        async def must_not_run(state: Any) -> dict[str, Any]:
            visited.append("rule_checks")
            return {}

        nodes = {**real, "classify": classify_then_cancel, "rule_checks": must_not_run}
        async with postgres_checkpointer(env.url) as saver:
            graph = build_review_graph(nodes, checkpointer=saver)
            notifier = HttpCallbackNotifier("s", transport=transport)
            runner = ReviewRunner(SqlTaskStateStore(factory), graph, notifier)
            assert await runner.run(tid) == "cancelled"
        again = await client.post(f"/api/v1/reviews/{task_id}/cancel")
        async with factory() as session:
            done = await SqlTaskRepo(session).cancel(tenant, tid)
    finally:
        await engine.dispose()
        await client.aclose()
        await app.state.container.engine.dispose()
    assert visited == ["classify"]
    rows = await _rows(
        "SELECT status, finished_at FROM contract_review.review_tasks WHERE id = :t", t=tid
    )
    assert rows[0].status == "cancelled" and rows[0].finished_at is not None
    assert (again.status_code, again.json()["data"]["status"]) == (200, "cancelled")
    assert done is False
    assert [json.loads(r.content)["status"] for r in transport.requests] == ["cancelled"]
    audit = await _rows(
        "SELECT count(*) AS n FROM contract_review.audit_logs "
        "WHERE action = 'cancel_review' AND target_id = :t",
        t=tid,
    )
    assert audit[0].n == 1
    checkpoints = await _rows(
        "SELECT count(*) AS n FROM lg_checkpoint.checkpoints WHERE thread_id = :t", t=task_id
    )
    assert checkpoints[0].n == 0
    await _cleanup(env, contract_id)


# ---------- CR-23：UC10 日志脱敏与审计 ----------


def _windows(sample: bytes, size: int = 20) -> set[str]:
    """合同正文（段落与表格单元格）中所有连续 ``size`` 字的片段。"""
    doc = Document(io.BytesIO(sample))
    texts = [p.text for p in doc.paragraphs]
    texts += [c.text for t in doc.tables for row in t.rows for c in row.cells]
    out: set[str] = set()
    for t in texts:
        t = t.strip()
        out.update(t[i : i + size] for i in range(len(t) - size + 1))
    return out


async def test_uc10_logs_contain_no_contract_text_and_views_are_audited(
    make_settings: Callable[..., Settings], capfd: pytest.CaptureFixture[str]
) -> None:
    root = logging.getLogger()
    captured = io.StringIO()
    handler = logging.StreamHandler(captured)
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)  # 第三方库（httpx、sqlalchemy、langgraph 等）的标准日志也扫描
    try:
        env = Env(make_settings)
        await env.prepare()
        sample = _unique_sample()
        task_id, contract_id, client, app = await env.create_task(sample=sample)
        kw: dict[str, Any] = {"storage": env.storage, "gateway": env.gateway, "law": FakeLaw()}
        assert await run_review_async(task_id, env.settings, **kw) == "succeeded"
        listed = (await client.get(f"/api/v1/reviews/{task_id}/findings")).json()["data"]
        await client.post(f"/api/v1/findings/{listed[0]['id']}/feedback", json={"action": "accept"})
        download = await client.get(f"/api/v1/reviews/{task_id}/annotated.docx")
        assert download.status_code == 200
        await client.aclose()
        await app.state.container.engine.dispose()
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
    out, err = capfd.readouterr()
    logs = out + err + captured.getvalue()
    assert task_id in logs  # 确实采集到了本次任务的日志
    windows = _windows(sample)
    assert len(windows) > 100
    leaked = sorted(w for w in windows if w in logs)
    assert leaked == [], f"日志中出现合同正文片段：{len(leaked)} 处"
    audit = await _rows(
        "SELECT action FROM contract_review.audit_logs WHERE target_id IN (:c, :t) "
        "OR (action LIKE 'feedback_%' AND target_id = :f)",
        c=uuid.UUID(contract_id),
        t=uuid.UUID(task_id),
        f=uuid.UUID(listed[0]["id"]),
    )
    actions = {r.action for r in audit}
    assert {
        "upload_contract",
        "create_review",
        "view_findings",
        "feedback_accept",
        "download_annotated",
    } <= actions
    await _cleanup(env, contract_id)


# ---------- CR-25：审查页所需接口 ----------


async def test_contract_list_detail_and_document(make_settings: Callable[..., Settings]) -> None:
    env = Env(make_settings)
    await env.prepare()
    task_id, contract_id, client, app = await env.create_task()
    early = await client.get(f"/api/v1/reviews/{task_id}/document")
    kw: dict[str, Any] = {"storage": env.storage, "gateway": env.gateway, "law": FakeLaw()}
    assert await run_review_async(task_id, env.settings, **kw) == "succeeded"
    page = (await client.get("/api/v1/contracts?page_size=100")).json()["data"]
    none = (await client.get("/api/v1/contracts?keyword=%25_%25")).json()["data"]
    detail = await client.get(f"/api/v1/contracts/{contract_id}")
    missing = await client.get(f"/api/v1/contracts/{uuid.uuid4()}")
    doc = (await client.get(f"/api/v1/reviews/{task_id}/document")).json()["data"]
    findings = (await client.get(f"/api/v1/reviews/{task_id}/findings")).json()["data"]
    await client.aclose()
    await app.state.container.engine.dispose()

    assert (early.status_code, early.json()["code"]) == (409, 30006)
    mine = [c for c in page["items"] if c["id"] == contract_id]
    assert mine and mine[0]["latest_task_id"] == task_id and page["total"] >= 1
    assert none == {"items": [], "total": 0}  # % 和 _ 按字面匹配
    assert detail.status_code == 200 and detail.json()["data"]["latest_task_id"] == task_id
    assert missing.status_code == 404
    block_ids = {b["block_id"] for b in doc["blocks"]}
    assert doc["clauses"] and all("text" not in c for c in doc["clauses"])
    located = [f for f in findings if f["locator"] and f["locator"]["block_ids"]]
    assert located and all(set(f["locator"]["block_ids"]) <= block_ids for f in located)
    audit = await _rows(
        "SELECT action FROM contract_review.audit_logs WHERE target_id IN (:c, :t)",
        c=uuid.UUID(contract_id),
        t=uuid.UUID(task_id),
    )
    assert {"view_contract", "view_document"} <= {r.action for r in audit}
    await _cleanup(env, contract_id)
