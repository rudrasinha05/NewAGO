"""Authentication, Session Management, RBAC & Tenant Isolation module for AGO (A10.01..03, ACC-133..134).

Provides:
- Scrypt password hashing with per-user CSPRNG salt and constant-time comparison.
- HMAC-SHA256 signed session tokens with expiration and explicit revocation.
- Role/permission RBAC matrix for the AGO organizational hierarchy.
- Fail-closed cross-tenant isolation checks.
- Thread-safe in-memory repository behind a DB-ready protocol plus append-only audit trail.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List, Optional, Protocol, Set

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain.primitives import (
    BusinessRuleViolation,
    DomainException,
    TenantIsolationViolation,
)

# ---------------------------------------------------------------------------
# Ephemeral / configured HMAC signing secret
# ---------------------------------------------------------------------------

_DEFAULT_DEV_SECRET = secrets.token_bytes(32)


def _get_signing_key() -> bytes:
    raw = os.environ.get("AGO_SESSION_SECRET", "").strip()
    if raw:
        return hashlib.sha256(raw.encode("utf-8")).digest()
    return _DEFAULT_DEV_SECRET


# ---------------------------------------------------------------------------
# Password hashing (hashlib.scrypt)
# ---------------------------------------------------------------------------

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    """Hash a plaintext password using hashlib.scrypt and return `scrypt$n$r$p$salt$digest`."""
    if not password or len(password) < 6:
        raise BusinessRuleViolation("Password must be at least 6 characters long.", code="weak_password")
    use_salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=use_salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    salt_b64 = base64.urlsafe_b64encode(use_salt).decode("ascii")
    dig_b64 = base64.urlsafe_b64encode(digest).decode("ascii")
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${dig_b64}"


def verify_password(password: str, encoded_hash: str) -> bool:
    """Verify plaintext password against stored scrypt hash using constant-time comparison."""
    try:
        scheme, n_s, r_s, p_s, salt_b64, dig_b64 = encoded_hash.split("$", 5)
        if scheme != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dig_b64.encode("ascii"))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Roles & Permission Matrix
# ---------------------------------------------------------------------------

class Role(str):
    FOUNDER = "Founder"
    CEO = "CEO"
    CTO = "CTO"
    BOARD_SEAT = "BoardSeat"
    DEPT_HEAD = "DeptHead"
    MANAGER = "Manager"
    QA = "QA"
    EMPLOYEE = "Employee"
    FOUNDER_ASSISTANT = "FounderAssistant"


ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    Role.FOUNDER: {"*"},
    Role.CEO: {
        "org.read",
        "org.propose",
        "board.convene",
        "board.vote",
        "brain.read",
        "brain.observe",
        "brain.recommend",
        "dna.read",
        "skills.read",
        "skills.approve",
        "skills.deny",
        "skills.match",
        "workforce.read",
        "workforce.assign",
        "workforce.route_model",
        "reports.private.read",
        "reports.private.write",
        "audit.read",
    },
    Role.CTO: {
        "org.read",
        "org.propose",
        "board.vote",
        "brain.read",
        "brain.observe",
        "brain.recommend",
        "dna.read",
        "skills.read",
        "skills.draft",
        "skills.match",
        "skills.qa_record",
        "workforce.read",
        "workforce.assign",
        "workforce.route_model",
        "reports.private.read",
        "reports.private.write",
    },
    Role.BOARD_SEAT: {
        "org.read",
        "board.debate",
        "board.vote",
        "brain.read",
        "dna.read",
        "skills.read",
        "audit.read",
    },
    Role.DEPT_HEAD: {
        "org.read",
        "org.propose",
        "brain.read",
        "brain.observe",
        "dna.read",
        "dna.override_dept",
        "skills.read",
        "skills.match",
        "skills.gap_record",
        "workforce.read",
        "workforce.assign",
        "reports.private.read",
        "reports.private.write",
    },
    Role.MANAGER: {
        "org.read",
        "brain.read",
        "dna.read",
        "skills.read",
        "skills.match",
        "skills.gap_record",
        "workforce.read",
        "workforce.assign",
        "workforce.route_model",
        "reports.private.read",
        "reports.private.write",
    },
    Role.QA: {
        "org.read",
        "brain.read",
        "skills.read",
        "skills.qa_record",
        "workforce.read",
        "audit.read",
    },
    Role.EMPLOYEE: {
        "org.read",
        "dna.read",
        "skills.read",
        "skills.match",
        "skills.gap_record",
        "workforce.self_read",
    },
    Role.FOUNDER_ASSISTANT: {
        "founder_assistant.operate",
        "org.read",
        "brain.read",
        "dna.read",
    },
}


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class UserPrincipal(BaseModel):
    user_id: str
    username: str
    role: str
    tenant_id: str
    permissions: List[str] = Field(default_factory=list)


class UserRecord(BaseModel):
    user_id: str
    username: str
    role: str
    tenant_id: str
    password_hash: str
    extra_permissions: List[str] = Field(default_factory=list)
    active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def to_principal(self) -> UserPrincipal:
        role_perms = set(ROLE_PERMISSIONS.get(self.role, set()))
        merged = sorted(role_perms.union(self.extra_permissions))
        return UserPrincipal(
            user_id=self.user_id,
            username=self.username,
            role=self.role,
            tenant_id=self.tenant_id,
            permissions=merged,
        )


class SessionRecord(BaseModel):
    session_id: str
    user_id: str
    tenant_id: str
    role: str
    issued_at: datetime
    expires_at: datetime
    revoked: bool = False
    revoked_at: Optional[datetime] = None
    revoked_reason: Optional[str] = None


class IssuedToken(BaseModel):
    session_id: str
    token: str
    expires_at: datetime
    principal: UserPrincipal


class AuthAuditEntry(BaseModel):
    event_id: str = Field(default_factory=lambda: f"auth-evt-{uuid.uuid4().hex[:12]}")
    tenant_id: str
    actor_user_id: str
    action: str
    outcome: str  # allow, deny, info
    detail: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


# ---------------------------------------------------------------------------
# Permission & Cross-Tenant Enforcement (A10.01..03, ACC-133..134)
# ---------------------------------------------------------------------------

def verify_permission(principal: UserPrincipal, required_permission: str) -> bool:
    """Verify if user principal has required permission, wildcard, role grant, or is Founder."""
    if not required_permission:
        return False
    if principal.role == Role.FOUNDER:
        return True
    if "*" in principal.permissions or required_permission in principal.permissions:
        return True
    role_perms = ROLE_PERMISSIONS.get(principal.role, set())
    return "*" in role_perms or required_permission in role_perms


def assert_same_tenant(principal: UserPrincipal, resource_tenant_id: str, action: str = "access") -> None:
    """Fail-closed cross-tenant check (A10.01..03, ACC-133..134)."""
    if not principal.tenant_id or not principal.tenant_id.strip():
        raise TenantIsolationViolation(
            "Principal is missing tenant_id; access denied (fail-closed).",
            code="missing_principal_tenant",
        )
    if not resource_tenant_id or not resource_tenant_id.strip():
        raise TenantIsolationViolation(
            "Target resource is missing tenant_id; access denied (fail-closed).",
            code="missing_resource_tenant",
        )
    if principal.tenant_id != resource_tenant_id:
        raise TenantIsolationViolation(
            f"Cross-tenant {action} blocked: principal tenant '{principal.tenant_id}' "
            f"cannot access resource in tenant '{resource_tenant_id}'.",
            code="cross_tenant_denied",
        )


def authorize_action(
    principal: UserPrincipal,
    required_permission: str,
    resource_tenant_id: str,
    action: str = "access",
) -> None:
    """Enforce both strict tenant isolation and RBAC permission."""
    assert_same_tenant(principal, resource_tenant_id, action=action)
    if not verify_permission(principal, required_permission):
        raise DomainException(
            f"Permission '{required_permission}' denied for role '{principal.role}'.",
            code="permission_denied",
        )


# ---------------------------------------------------------------------------
# HMAC-Signed Token Codec
# ---------------------------------------------------------------------------

def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def sign_session_token(payload: Dict[str, Any], secret: Optional[bytes] = None) -> str:
    """Encode and HMAC-SHA256 sign a session token payload."""
    key = secret if secret is not None else _get_signing_key()
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    body_b64 = _b64url_encode(body)
    sig = hmac.new(key, body_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{body_b64}.{_b64url_encode(sig)}"


def verify_session_token(token: str, secret: Optional[bytes] = None) -> Dict[str, Any]:
    """Verify HMAC-SHA256 signature and expiration of a signed token."""
    if not token or "." not in token:
        raise DomainException("Malformed session token.", code="invalid_token")
    body_b64, sig_b64 = token.split(".", 1)
    key = secret if secret is not None else _get_signing_key()
    expected_sig = hmac.new(key, body_b64.encode("ascii"), hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise DomainException("Invalid session token encoding.", code="invalid_token") from exc
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise DomainException("Session token signature verification failed.", code="invalid_signature")
    try:
        payload = json.loads(_b64url_decode(body_b64).decode("utf-8"))
    except Exception as exc:
        raise DomainException("Invalid session token payload.", code="invalid_token") from exc
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or datetime.now(UTC).timestamp() >= exp:
        raise DomainException("Session token has expired.", code="token_expired")
    return payload


# ---------------------------------------------------------------------------
# DB-ready Repository Protocol & Thread-safe In-Memory Implementation
# ---------------------------------------------------------------------------

class AuthRepositoryProtocol(Protocol):
    def save_user(self, user: UserRecord) -> UserRecord: ...
    def get_user_by_id(self, user_id: str) -> Optional[UserRecord]: ...
    def get_user_by_username(self, tenant_id: str, username: str) -> Optional[UserRecord]: ...
    def list_users_for_tenant(self, tenant_id: str) -> List[UserRecord]: ...
    def save_session(self, session: SessionRecord) -> SessionRecord: ...
    def get_session(self, session_id: str) -> Optional[SessionRecord]: ...
    def append_audit(self, entry: AuthAuditEntry) -> AuthAuditEntry: ...
    def list_audit_for_tenant(self, tenant_id: str) -> List[AuthAuditEntry]: ...


class InMemoryAuthRepository:
    """Thread-safe in-memory Auth & RBAC repository implementing AuthRepositoryProtocol."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._users: Dict[str, UserRecord] = {}
        self._username_index: Dict[tuple[str, str], str] = {}
        self._sessions: Dict[str, SessionRecord] = {}
        self._audit: List[AuthAuditEntry] = []

    def save_user(self, user: UserRecord) -> UserRecord:
        with self._lock:
            key = (user.tenant_id, user.username.lower())
            existing_id = self._username_index.get(key)
            if existing_id is not None and existing_id != user.user_id:
                raise BusinessRuleViolation(
                    f"Username '{user.username}' already exists in tenant '{user.tenant_id}'.",
                    code="username_taken",
                )
            self._users[user.user_id] = user.model_copy(deep=True)
            self._username_index[key] = user.user_id
            return user.model_copy(deep=True)

    def get_user_by_id(self, user_id: str) -> Optional[UserRecord]:
        with self._lock:
            user = self._users.get(user_id)
            return user.model_copy(deep=True) if user else None

    def get_user_by_username(self, tenant_id: str, username: str) -> Optional[UserRecord]:
        with self._lock:
            uid = self._username_index.get((tenant_id, username.lower()))
            if uid is None:
                return None
            user = self._users.get(uid)
            return user.model_copy(deep=True) if user else None

    def list_users_for_tenant(self, tenant_id: str) -> List[UserRecord]:
        with self._lock:
            return [u.model_copy(deep=True) for u in self._users.values() if u.tenant_id == tenant_id]

    def save_session(self, session: SessionRecord) -> SessionRecord:
        with self._lock:
            self._sessions[session.session_id] = session.model_copy(deep=True)
            return session.model_copy(deep=True)

    def get_session(self, session_id: str) -> Optional[SessionRecord]:
        with self._lock:
            s = self._sessions.get(session_id)
            return s.model_copy(deep=True) if s else None

    def append_audit(self, entry: AuthAuditEntry) -> AuthAuditEntry:
        with self._lock:
            stored = entry.model_copy(deep=True)
            self._audit.append(stored)
            return stored.model_copy(deep=True)

    def list_audit_for_tenant(self, tenant_id: str) -> List[AuthAuditEntry]:
        with self._lock:
            return [e.model_copy(deep=True) for e in self._audit if e.tenant_id == tenant_id]


class PostgresAuthRepository:
    """PostgreSQL-backed Auth & RBAC repository implementing AuthRepositoryProtocol."""

    MODULE = "auth_rbac"

    def save_user(self, user: UserRecord) -> UserRecord:
        existing_users = self.list_users_for_tenant(user.tenant_id)
        for existing in existing_users:
            if existing.username.lower() == user.username.lower() and existing.user_id != user.user_id:
                raise BusinessRuleViolation(
                    f"Username '{user.username}' already exists in tenant '{user.tenant_id}'.",
                    code="username_taken",
                )
        pg_store.upsert_record(
            user.tenant_id,
            self.MODULE,
            "user",
            user.user_id,
            user.model_dump(mode="json"),
        )
        return user.model_copy(deep=True)

    def get_user_by_id(self, user_id: str) -> Optional[UserRecord]:
        row = pg_store.fetch_one(
            """
            SELECT payload FROM module_records
            WHERE module_name = %s AND record_kind = 'user' AND record_id = %s
            LIMIT 1
            """,
            (self.MODULE, str(user_id)),
        )
        return UserRecord.model_validate(row["payload"]) if row else None

    def get_user_by_username(self, tenant_id: str, username: str) -> Optional[UserRecord]:
        target = username.lower()
        for user in self.list_users_for_tenant(tenant_id):
            if user.username.lower() == target:
                return user
        return None

    def list_users_for_tenant(self, tenant_id: str) -> List[UserRecord]:
        rows = pg_store.list_records(tenant_id, self.MODULE, "user")
        return [UserRecord.model_validate(r) for r in rows]

    def save_session(self, session: SessionRecord) -> SessionRecord:
        pg_store.upsert_record(
            session.tenant_id,
            self.MODULE,
            "session",
            session.session_id,
            session.model_dump(mode="json"),
        )
        return session.model_copy(deep=True)

    def get_session(self, session_id: str) -> Optional[SessionRecord]:
        row = pg_store.fetch_one(
            """
            SELECT payload FROM module_records
            WHERE module_name = %s AND record_kind = 'session' AND record_id = %s
            LIMIT 1
            """,
            (self.MODULE, str(session_id)),
        )
        return SessionRecord.model_validate(row["payload"]) if row else None

    def append_audit(self, entry: AuthAuditEntry) -> AuthAuditEntry:
        stored = entry.model_copy(deep=True)
        pg_store.upsert_record(
            stored.tenant_id,
            self.MODULE,
            "audit",
            stored.event_id,
            stored.model_dump(mode="json"),
        )
        return stored.model_copy(deep=True)

    def list_audit_for_tenant(self, tenant_id: str) -> List[AuthAuditEntry]:
        rows = pg_store.list_records(tenant_id, self.MODULE, "audit")
        return [AuthAuditEntry.model_validate(r) for r in rows]


# ---------------------------------------------------------------------------
# Service Layer
# ---------------------------------------------------------------------------

class AuthRbacService:
    """Application service coordinating user registration, scrypt login, HMAC sessions, and RBAC."""

    def __init__(
        self,
        repository: Optional[AuthRepositoryProtocol] = None,
        session_ttl_seconds: int = 3600,
    ) -> None:
        self.repo: AuthRepositoryProtocol = repository or PostgresAuthRepository()
        self.session_ttl_seconds = session_ttl_seconds

    def register_user(
        self,
        *,
        tenant_id: str,
        username: str,
        password: str,
        role: str,
        extra_permissions: Optional[List[str]] = None,
        actor: Optional[UserPrincipal] = None,
    ) -> UserPrincipal:
        if not tenant_id or not tenant_id.strip():
            raise TenantIsolationViolation("tenant_id is required.", code="missing_resource_tenant")
        if role not in ROLE_PERMISSIONS:
            raise BusinessRuleViolation(f"Unknown role '{role}'.", code="invalid_role")
        if actor is not None:
            assert_same_tenant(actor, tenant_id, action="register_user")
            if role == Role.FOUNDER and actor.role != Role.FOUNDER:
                raise DomainException("Only Founder may create another Founder account.", code="privilege_escalation")
        user = UserRecord(
            user_id=f"usr-{uuid.uuid4().hex[:12]}",
            username=username.strip(),
            role=role,
            tenant_id=tenant_id.strip(),
            password_hash=hash_password(password),
            extra_permissions=list(extra_permissions or []),
        )
        saved = self.repo.save_user(user)
        self.repo.append_audit(
            AuthAuditEntry(
                tenant_id=saved.tenant_id,
                actor_user_id=actor.user_id if actor else saved.user_id,
                action="register_user",
                outcome="allow",
                detail=f"Registered user '{saved.username}' with role '{saved.role}'.",
            )
        )
        return saved.to_principal()

    def login(self, *, tenant_id: str, username: str, password: str) -> IssuedToken:
        user = self.repo.get_user_by_username(tenant_id.strip(), username.strip())
        if user is None or not user.active or not verify_password(password, user.password_hash):
            self.repo.append_audit(
                AuthAuditEntry(
                    tenant_id=tenant_id.strip() or "unknown",
                    actor_user_id="anonymous",
                    action="login",
                    outcome="deny",
                    detail=f"Failed login attempt for '{username}'.",
                )
            )
            raise DomainException("Invalid credentials.", code="invalid_credentials")

        now = datetime.now(UTC)
        exp = now + timedelta(seconds=self.session_ttl_seconds)
        session_id = f"ses-{uuid.uuid4().hex[:16]}"
        session = SessionRecord(
            session_id=session_id,
            user_id=user.user_id,
            tenant_id=user.tenant_id,
            role=user.role,
            issued_at=now,
            expires_at=exp,
        )
        self.repo.save_session(session)
        payload = {
            "sid": session_id,
            "sub": user.user_id,
            "tid": user.tenant_id,
            "role": user.role,
            "iat": int(now.timestamp()),
            "exp": int(exp.timestamp()),
        }
        token = sign_session_token(payload)
        self.repo.append_audit(
            AuthAuditEntry(
                tenant_id=user.tenant_id,
                actor_user_id=user.user_id,
                action="login",
                outcome="allow",
                detail=f"Issued session '{session_id}'.",
            )
        )
        return IssuedToken(
            session_id=session_id,
            token=token,
            expires_at=exp,
            principal=user.to_principal(),
        )

    def authenticate_token(self, token: str) -> UserPrincipal:
        payload = verify_session_token(token)
        session_id = str(payload.get("sid", ""))
        session = self.repo.get_session(session_id)
        if session is None:
            raise DomainException("Session not found.", code="session_not_found")
        if session.revoked:
            raise DomainException("Session has been revoked.", code="session_revoked")
        if session.expires_at <= datetime.now(UTC):
            raise DomainException("Session has expired.", code="token_expired")
        if session.tenant_id != payload.get("tid"):
            raise TenantIsolationViolation("Token tenant mismatch.", code="cross_tenant_denied")
        user = self.repo.get_user_by_id(session.user_id)
        if user is None or not user.active:
            raise DomainException("User account inactive or missing.", code="user_inactive")
        if user.tenant_id != session.tenant_id:
            raise TenantIsolationViolation("User/session tenant mismatch.", code="cross_tenant_denied")
        return user.to_principal()

    def revoke_session(self, *, session_id: str, actor: UserPrincipal, reason: str = "manual_logout") -> SessionRecord:
        session = self.repo.get_session(session_id)
        if session is None:
            raise DomainException(f"Session '{session_id}' not found.", code="session_not_found")
        assert_same_tenant(actor, session.tenant_id, action="revoke_session")
        if actor.user_id != session.user_id and actor.role not in {Role.FOUNDER, Role.CEO}:
            raise DomainException("Only session owner, CEO, or Founder may revoke a session.", code="permission_denied")
        session.revoked = True
        session.revoked_at = datetime.now(UTC)
        session.revoked_reason = reason
        saved = self.repo.save_session(session)
        self.repo.append_audit(
            AuthAuditEntry(
                tenant_id=session.tenant_id,
                actor_user_id=actor.user_id,
                action="revoke_session",
                outcome="allow",
                detail=f"Revoked session '{session_id}' ({reason}).",
            )
        )
        return saved

    def list_users(self, *, actor: UserPrincipal, tenant_id: str) -> List[UserPrincipal]:
        authorize_action(actor, "org.read", tenant_id, action="list_users")
        return [u.to_principal() for u in self.repo.list_users_for_tenant(tenant_id)]

    def list_audit(self, *, actor: UserPrincipal, tenant_id: str) -> List[AuthAuditEntry]:
        authorize_action(actor, "audit.read", tenant_id, action="list_audit")
        return self.repo.list_audit_for_tenant(tenant_id)
