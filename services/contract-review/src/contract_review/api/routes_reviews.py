"""审查任务：创建、状态、取消、意见列表、批注版下载。"""

from typing import Annotated, Any
from urllib.parse import quote
from uuid import UUID

from adp_core.fastapi import Envelope, ErrorEnvelope, ok
from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import Response

from contract_review.api.deps import ResultServiceDep, ReviewServiceDep, actor_of
from contract_review.api.roles import StaffDep
from contract_review.api.schemas import (
    CreateReviewRequest,
    DocumentOut,
    FindingOut,
    LawRefOut,
    ReviewTaskOut,
    RiskLevel,
    TaskStats,
)
from contract_review.domain.models import ReviewTask
from contract_review.domain.results import StoredFinding

router = APIRouter(prefix="/api/v1/reviews", tags=["reviews"])
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
BINARY_SCHEMA = {"type": "string", "format": "binary"}


def task_out(task: ReviewTask) -> ReviewTaskOut:
    """领域实体 → 响应。"""
    stats = {k: v for k, v in task.stats.items() if k in TaskStats.model_fields}
    return ReviewTaskOut(
        id=str(task.id),
        contract_id=str(task.contract_id),
        status=task.status,
        progress=task.progress,
        stats=TaskStats(**stats),
        error_code=task.error_code,
        error_message=task.error_message,
        created_at=task.created_at,
        finished_at=task.finished_at,
    )


def finding_out(item: StoredFinding) -> FindingOut:
    """领域意见 → 响应（契约 Finding）。"""
    f = item.finding
    return FindingOut(
        id=str(item.id),
        source=f.source,
        checklist_item_id=f.checklist_item_id,
        verdict=f.verdict,
        risk_level=f.risk_level,
        title=f.title,
        clause_ids=f.clause_ids,
        quote=f.quote,
        locator=f.locator,
        reason=f.reason,
        suggestion=f.suggestion,
        law_refs=[LawRefOut(**r.model_dump()) for r in f.law_refs],
        citation_status=f.citation_status,
        feedback=item.feedback,
    )


@router.post(
    "",
    response_model=Envelope[ReviewTaskOut],
    summary="创建审查任务（异步）",
    responses={404: {"model": ErrorEnvelope}},
)
async def create_review(
    principal: StaffDep, request: Request, service: ReviewServiceDep, body: CreateReviewRequest
) -> dict[str, Any]:
    """创建 pending 任务并交给 worker 执行。"""
    task = await service.create(
        actor_of(principal, request),
        body.contract_id,
        checklist_version=body.checklist_version,
        callback_url=str(body.callback_url) if body.callback_url else None,
    )
    return ok(task_out(task).model_dump(mode="json"))


@router.get("/{task_id}", response_model=Envelope[ReviewTaskOut], summary="查询任务状态与结果")
async def get_review(
    principal: StaffDep,
    request: Request,
    service: ReviewServiceDep,
    task_id: Annotated[UUID, Path()],
) -> dict[str, Any]:
    """任务状态与进度。"""
    task = await service.get(actor_of(principal, request), task_id)
    return ok(task_out(task).model_dump(mode="json"))


@router.post(
    "/{task_id}/cancel",
    response_model=Envelope[ReviewTaskOut],
    summary="取消任务",
    responses={404: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def cancel_review(
    principal: StaffDep,
    request: Request,
    service: ReviewServiceDep,
    task_id: Annotated[UUID, Path()],
) -> dict[str, Any]:
    """取消未结束的任务；worker 在下一个节点边界停止。"""
    task = await service.cancel(actor_of(principal, request), task_id)
    return ok(task_out(task).model_dump(mode="json"))


@router.get(
    "/{task_id}/findings",
    response_model=Envelope[list[FindingOut]],
    summary="审查意见列表",
    responses={404: {"model": ErrorEnvelope}},
)
async def list_findings(
    principal: StaffDep,
    request: Request,
    service: ResultServiceDep,
    task_id: Annotated[UUID, Path()],
    risk_level: Annotated[RiskLevel | None, Query()] = None,
) -> dict[str, Any]:
    """意见列表（按 sort_order，可按风险等级过滤）。"""
    items = await service.list_findings(actor_of(principal, request), task_id, risk_level)
    return ok([finding_out(i).model_dump(mode="json") for i in items])


@router.get(
    "/{task_id}/annotated.docx",
    summary="下载批注版 Word",
    response_class=Response,
    responses={
        200: {"content": {DOCX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}}},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
    },
)
async def download_annotated(
    principal: StaffDep,
    request: Request,
    service: ResultServiceDep,
    task_id: Annotated[UUID, Path()],
) -> Response:
    """任务成功结束后下载批注版；未完成 409（30006）。"""
    file = await service.download_annotated(actor_of(principal, request), task_id)
    disposition = f"attachment; filename=annotated.docx; filename*=UTF-8''{quote(file.filename)}"
    return Response(
        file.data, media_type=DOCX_MEDIA_TYPE, headers={"Content-Disposition": disposition}
    )


@router.get(
    "/{task_id}/document",
    response_model=Envelope[DocumentOut],
    summary="审查用原文",
    responses={404: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def get_document(
    principal: StaffDep,
    request: Request,
    service: ResultServiceDep,
    task_id: Annotated[UUID, Path()],
) -> dict[str, Any]:
    """解析后的文本块与条款树（不含 bbox 等解析细节）；解析前 409（30006）。"""
    data = await service.document(actor_of(principal, request), task_id)
    doc = DocumentOut.model_validate(data)
    return ok(doc.model_dump(mode="json"))
