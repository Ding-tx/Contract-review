"""审查清单导入与列表。"""

from typing import Annotated

from adp_core.errors import NOT_IMPLEMENTED, AppError
from adp_core.fastapi import Envelope
from fastapi import APIRouter, File, Form, UploadFile

from contract_review.api.roles import LeadDep, StaffDep

router = APIRouter(prefix="/api/v1/checklists", tags=["checklists"])


@router.post("", response_model=Envelope[dict[str, object]], summary="导入审查清单（YAML）")
async def import_checklist(
    principal: LeadDep,
    file: Annotated[UploadFile, File(description="清单 YAML")],
    activate: Annotated[bool, Form()] = False,
) -> Envelope[dict[str, object]]:
    """导入清单（CR-12 实现）。"""
    raise AppError(NOT_IMPLEMENTED)


@router.get("", response_model=Envelope[dict[str, object]], summary="清单列表")
async def list_checklists(principal: StaffDep) -> Envelope[dict[str, object]]:
    """清单列表（CR-12 实现）。"""
    raise AppError(NOT_IMPLEMENTED)
