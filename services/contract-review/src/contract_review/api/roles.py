"""路由权限（角色见 docs/product/PRD.md §2）。"""

from typing import Annotated

from adp_core.auth import Principal, require_role
from fastapi import Depends

STAFF_ROLES = ("legal_staff", "legal_lead", "admin")
"""上传、审查、查看结果、反馈。"""
LEAD_ROLES = ("legal_lead", "admin")
"""维护审查清单。"""

StaffDep = Annotated[Principal, Depends(require_role(*STAFF_ROLES))]
LeadDep = Annotated[Principal, Depends(require_role(*LEAD_ROLES))]
