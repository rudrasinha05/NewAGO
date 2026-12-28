"""Auth RBAC Router."""

from fastapi import APIRouter
from ago.modules.auth_rbac import UserPrincipal, verify_permission

router = APIRouter(prefix="/auth", tags=["auth_rbac"])

@router.get("/status")
def auth_status():
    return {"status": "active", "module": "auth_rbac"}
