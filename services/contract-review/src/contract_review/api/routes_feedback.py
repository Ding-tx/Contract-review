"""意见反馈。"""

from typing import Annotated, Any
from uuid import UUID

from adp_core.fastapi import Envelope, ErrorEnvelope, ok
from fastapi import APIRouter, Path, Request

from contract_review.api.deps import ResultServiceDep, actor_of
from contract_review.api.roles import StaffDep
from contract_review.api.schemas import FeedbackRequest

router = APIRouter(prefix="/api/v1/findings", tags=["findings"])


@router.post(
    "/{finding_id}/feedback",
    response_model=Envelope[dict[str, object] | None],
    summary="对意见反馈",
    responses={400: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
)
async def post_feedback(
    principal: StaffDep,
    request: Request,
    service: ResultServiceDep,
    finding_id: Annotated[UUID, Path()],
    body: FeedbackRequest,
) -> dict[str, Any]:
    """采纳 / 驳回 / 修改；同一意见可多次反馈，以最近一次为准。"""
    await service.feedback(
        actor_of(principal, request),
        finding_id,
        body.action,
        edited_text=body.edited_text,
        reason=body.reason,
    )
    return ok(None)
