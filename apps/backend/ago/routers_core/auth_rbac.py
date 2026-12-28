"""Auth RBAC Router (A10.01..03, ACC-133..134)."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from ago.modules.auth_rbac import (
    ROLE_PERMISSIONS,
    AuthRbacService,
    UserPrincipal,
    assert_same_tenant,
    verify_permission,
)

router = APIRouter(prefix="/auth", tags=["auth_rbac"])
service = AuthRbacService()


class RegisterRequest(BaseModel):
    tenant_id: str
    username: str
    password: str
    role: str = "Employee"
    extra_permissions: List[str] = Field(default_factory=list)


class LoginRequest(BaseModel):
    tenant_id: str
    username: str
    password: str


class RevokeRequest(BaseModel):
    reason: str = "manual_logout"


class PermissionCheckRequest(BaseModel):
    principal: UserPrincipal
    required_permission: str


class TenantCheckRequest(BaseModel):
    principal: UserPrincipal
    resource_tenant_id: str
    action: str = "access"


def _extract_bearer(authorization: Optional[str]) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token.")
    return authorization.split(" ", 1)[1].strip()


@router.get("/status")
def auth_status():
    return {
        "status": "active",
        "module": "auth_rbac",
        "hash_algorithm": "scrypt",
        "token_scheme": "HMAC-SHA256",
        "roles_count": len(ROLE_PERMISSIONS),
    }


@router.get("/matrix")
def permission_matrix():
    return {role: sorted(perms) for role, perms in ROLE_PERMISSIONS.items()}


@router.post("/register")
def register_user(req: RegisterRequest):
    principal = service.register_user(
        tenant_id=req.tenant_id,
        username=req.username,
        password=req.password,
        role=req.role,
        extra_permissions=req.extra_permissions,
    )
    return {"user": principal}


@router.post("/login")
def login(req: LoginRequest):
    return service.login(tenant_id=req.tenant_id, username=req.username, password=req.password)


@router.get("/sessions/me")
def session_me(authorization: Optional[str] = Header(default=None)):
    token = _extract_bearer(authorization)
    principal = service.authenticate_token(token)
    return {"principal": principal}


@router.post("/sessions/{session_id}/revoke")
def revoke_session(
    session_id: str,
    req: RevokeRequest,
    authorization: Optional[str] = Header(default=None),
):
    token = _extract_bearer(authorization)
    actor = service.authenticate_token(token)
    revoked = service.revoke_session(session_id=session_id, actor=actor, reason=req.reason)
    return {"revoked": revoked}


@router.post("/check-permission")
def check_permission(req: PermissionCheckRequest):
    return {"allowed": verify_permission(req.principal, req.required_permission)}


@router.post("/check-tenant")
def check_tenant(req: TenantCheckRequest):
    assert_same_tenant(req.principal, req.resource_tenant_id, action=req.action)
    return {"allowed": True, "tenant_id": req.principal.tenant_id}


@router.get("/users")
def list_users(tenant_id: str, authorization: Optional[str] = Header(default=None)):
    token = _extract_bearer(authorization)
    actor = service.authenticate_token(token)
    return {"users": service.list_users(actor=actor, tenant_id=tenant_id)}


@router.get("/audit")
def list_audit(tenant_id: str, authorization: Optional[str] = Header(default=None)):
    token = _extract_bearer(authorization)
    actor = service.authenticate_token(token)
    return {"audit": service.list_audit(actor=actor, tenant_id=tenant_id)}
