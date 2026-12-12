"""审查清单导入与列表（CR-12）。"""

from typing import Annotated, Any, cast
from uuid import UUID

from adp_core.fastapi import Envelope, ErrorEnvelope, ok
from fastapi import APIRouter, File, Form, Request, UploadFile

from contract_review.api.deps import ChecklistServiceDep, actor_of
from contract_review.api.roles import LeadDep, StaffDep
from contract_review.api.schemas import ChecklistList, ChecklistOut, ContractType
from contract_review.domain.checklists import MAX_YAML_BYTES, Checklist

router = APIRouter(prefix="/api/v1/checklists", tags=["checklists"])


def checklist_out(checklist: Checklist) -> ChecklistOut:
    """领域对象 → 响应。"""
    return ChecklistOut(
        id=str(checklist.id),
        contract_type=cast(ContractType, checklist.contract_type),
        version=checklist.version,
        is_active=checklist.is_active,
        item_count=len(checklist.spec.items),
        created_at=checklist.created_at,
    )


@router.post(
    "",
    response_model=Envelope[ChecklistOut],
    summary="导入审查清单（YAML）",
    responses={422: {"model": ErrorEnvelope}},
)
async def import_checklist(
    principal: LeadDep,
    request: Request,
    service: ChecklistServiceDep,
    file: Annotated[UploadFile, File(description="清单 YAML")],
    activate: Annotated[bool, Form()] = False,
) -> dict[str, Any]:
    """导入清单；``activate=true`` 时设为该合同类型唯一的激活版本。"""
    data = await file.read(MAX_YAML_BYTES + 1)
    checklist = await service.import_yaml(actor_of(principal, request), data, activate=activate)
    return ok(checklist_out(checklist).model_dump(mode="json"))


@router.get("", response_model=Envelope[ChecklistList], summary="清单列表")
async def list_checklists(principal: StaffDep, service: ChecklistServiceDep) -> dict[str, Any]:
    """本租户的全部清单。"""
    items = await service.list(UUID(principal.tenant_id))
    return ok(ChecklistList(items=[checklist_out(c) for c in items]).model_dump(mode="json"))
