"""审查任务：创建、状态、取消、意见列表、批注版下载。"""

from typing import Annotated
from uuid import UUID

from adp_core.errors import NOT_IMPLEMENTED, AppError
from adp_core.fastapi import Envelope
from fastapi import APIRouter, Path, Query
from fastapi.responses import Response

from contract_review.api.roles import StaffDep
from contract_review.api.schemas import CreateReviewRequest, FindingOut, ReviewTaskOut, RiskLevel

router = APIRouter(prefix="/api/v1/reviews", tags=["reviews"])
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
BINARY_SCHEMA = {"type": "string", "format": "binary"}


@router.post("", response_model=Envelope[ReviewTaskOut], summary="创建审查任务（异步）")
async def create_review(principal: StaffDep, body: CreateReviewRequest) -> Envelope[ReviewTaskOut]:
    """创建审查任务（CR-05 实现）。"""
    raise AppError(NOT_IMPLEMENTED)


@router.get("/{task_id}", response_model=Envelope[ReviewTaskOut], summary="查询任务状态与结果")
async def get_review(
    principal: StaffDep, task_id: Annotated[UUID, Path()]
) -> Envelope[ReviewTaskOut]:
    """任务状态（CR-05 实现）。"""
    raise AppError(NOT_IMPLEMENTED)


@router.post("/{task_id}/cancel", response_model=Envelope[ReviewTaskOut], summary="取消任务")
async def cancel_review(
    principal: StaffDep, task_id: Annotated[UUID, Path()]
) -> Envelope[ReviewTaskOut]:
    """取消任务（CR-22 实现）。"""
    raise AppError(NOT_IMPLEMENTED)


@router.get(
    "/{task_id}/findings", response_model=Envelope[list[FindingOut]], summary="审查意见列表"
)
async def list_findings(
    principal: StaffDep,
    task_id: Annotated[UUID, Path()],
    risk_level: Annotated[RiskLevel | None, Query()] = None,
) -> Envelope[list[FindingOut]]:
    """意见列表（CR-21 实现）。"""
    raise AppError(NOT_IMPLEMENTED)


@router.get(
    "/{task_id}/annotated.docx",
    summary="下载批注版 Word",
    response_class=Response,
    responses={
        200: {"content": {DOCX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}}}
    },
)
async def download_annotated(principal: StaffDep, task_id: Annotated[UUID, Path()]) -> Response:
    """批注版下载（CR-20 实现）。"""
    raise AppError(NOT_IMPLEMENTED)
