"""Authentication and RBAC module for AGO."""

from typing import List, Optional
from pydantic import BaseModel

class Role(str):
    FOUNDER = "Founder"
    CEO = "CEO"
    DEPT_HEAD = "DeptHead"
    MANAGER = "Manager"
    EMPLOYEE = "Employee"
    FOUNDER_ASSISTANT = "FounderAssistant"

class UserPrincipal(BaseModel):
    user_id: str
    username: str
    role: str
    tenant_id: str
    permissions: List[str] = []

def verify_permission(principal: UserPrincipal, required_permission: str) -> bool:
    """Verify if user principal has required permission or is Founder."""
    if principal.role == Role.FOUNDER:
        return True
    return required_permission in principal.permissions
