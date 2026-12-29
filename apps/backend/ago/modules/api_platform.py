"""S34 API Platform & External Integration Module for AGO.

Provides versioned REST endpoint metadata, scoped API keys (SHA-256 hashed,
revocable), HMAC-SHA256 signed replay-protected webhooks with timestamp
tolerance and retry queues, and a thread-safe token-bucket rate limiter.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain import BusinessRuleViolation, TenantIsolationViolation

_MODULE = "api_platform"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def sign_webhook_payload(secret: str, timestamp: int, body: str) -> str:
    """Compute HMAC-SHA256 webhook signature over '<timestamp>.<body>'."""
    signed_content = f"{timestamp}.{body}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()


def verify_webhook_signature(
    secret: str,
    timestamp: int,
    body: str,
    provided_signature: str,
    tolerance_seconds: int = 300,
    now_epoch: int | None = None,
) -> bool:
    """Verify HMAC-SHA256 signature with constant-time compare & timestamp replay tolerance."""
    current = int(time.time()) if now_epoch is None else now_epoch
    if abs(current - timestamp) > tolerance_seconds:
        return False
    expected = sign_webhook_payload(secret, timestamp, body)
    return hmac.compare_digest(expected, provided_signature)


class APIEndpointRegistration(BaseModel):
    """Backward-compatible versioned REST endpoint metadata."""

    endpoint_id: str
    path: str
    method: str
    active: bool = True
    tenant_id: str = "default"
    version: str = "v1"
    required_scopes: list[str] = Field(default_factory=list)
    rate_limit_rpm: int = Field(default=60, ge=1)
    deprecated: bool = False
    registered_at: str = Field(default_factory=_now_iso)


class APIKeyRecord(BaseModel):
    key_id: str = Field(default_factory=lambda: _new_id("key"))
    tenant_id: str
    name: str
    key_prefix: str
    key_hash: str
    scopes: list[str] = Field(default_factory=list)
    revoked: bool = False
    created_by: str
    created_at: str = Field(default_factory=_now_iso)
    revoked_at: str | None = None


class WebhookSubscription(BaseModel):
    webhook_id: str = Field(default_factory=lambda: _new_id("wh"))
    tenant_id: str = "default"
    target_url: str
    event_types: list[str]
    signing_secret_hash: str
    active: bool = True
    created_at: str = Field(default_factory=_now_iso)


class WebhookDeliveryAttempt(BaseModel):
    delivery_id: str = Field(default_factory=lambda: _new_id("whd"))
    tenant_id: str
    webhook_id: str
    event_type: str
    timestamp: int
    signature: str
    body: str
    status: str = "queued"  # queued, delivered, retry_pending, failed
    attempts: int = 0
    created_at: str = Field(default_factory=_now_iso)


class TokenBucket:
    """Thread-safe in-memory token bucket rate limiter."""

    def __init__(self, capacity: int, refill_per_second: float) -> None:
        self.capacity = float(capacity)
        self.refill_per_second = float(refill_per_second)
        self.tokens = float(capacity)
        self.last_refill = time.monotonic()

    def consume(self, amount: float = 1.0) -> tuple[bool, float]:
        now = time.monotonic()
        elapsed = max(0.0, now - self.last_refill)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_per_second)
        self.last_refill = now
        if self.tokens >= amount:
            self.tokens -= amount
            return True, round(self.tokens, 2)
        return False, round(self.tokens, 2)


def _fetch_any_tenant(record_kind: str, record_id: str) -> dict[str, Any] | None:
    row = pg_store.fetch_one(
        "SELECT payload FROM module_records WHERE module_name = %s AND record_kind = %s AND record_id = %s LIMIT 1",
        (_MODULE, record_kind, str(record_id)),
    )
    return dict(row["payload"]) if row else None


class APIPlatformRepository:
    """Thread-safe tenant-scoped API platform repository (PostgreSQL-backed)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._buckets: dict[str, TokenBucket] = {}

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def register_endpoint(self, endpoint: APIEndpointRegistration) -> APIEndpointRegistration:
        with self._lock:
            pg_store.upsert_record(
                endpoint.tenant_id, _MODULE, "endpoint", endpoint.endpoint_id, endpoint.model_dump(mode="json")
            )
            return endpoint.model_copy(deep=True)

    def list_endpoints(self, tenant_id: str, version: str | None = None) -> list[APIEndpointRegistration]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "endpoint")
            return [
                e
                for e in (APIEndpointRegistration.model_validate(r) for r in rows)
                if e.tenant_id == tenant_id and (version is None or e.version == version)
            ]

    def issue_api_key(
        self, tenant_id: str, name: str, scopes: list[str], created_by: str
    ) -> dict[str, Any]:
        """Issue a scoped API key. Raw key is returned once; only SHA-256 hash is stored."""
        raw_key = f"ago_live_{secrets.token_urlsafe(24)}"
        record = APIKeyRecord(
            tenant_id=tenant_id,
            name=name,
            key_prefix=raw_key[:14],
            key_hash=_hash_key(raw_key),
            scopes=scopes,
            created_by=created_by,
        )
        with self._lock:
            pg_store.upsert_record(tenant_id, _MODULE, "api_key", record.key_id, record.model_dump(mode="json"))
        return {
            "key_id": record.key_id,
            "name": record.name,
            "key_prefix": record.key_prefix,
            "scopes": record.scopes,
            "raw_key": raw_key,  # shown once only
            "created_at": record.created_at,
        }

    def revoke_api_key(self, tenant_id: str, key_id: str) -> APIKeyRecord:
        with self._lock:
            data = pg_store.get_record(tenant_id, _MODULE, "api_key", key_id)
            if data is None:
                other = _fetch_any_tenant("api_key", key_id)
                if other is not None:
                    self._assert_tenant(other.get("tenant_id", ""), tenant_id, key_id)
                raise BusinessRuleViolation(f"API key '{key_id}' not found")
            rec = APIKeyRecord.model_validate(data)
            rec.revoked = True
            rec.revoked_at = _now_iso()
            pg_store.upsert_record(tenant_id, _MODULE, "api_key", rec.key_id, rec.model_dump(mode="json"))
            return rec.model_copy(deep=True)

    def verify_api_key(self, raw_key: str, required_scope: str | None = None) -> dict[str, Any]:
        digest = _hash_key(raw_key)
        with self._lock:
            rows = pg_store.list_all_tenant_records(_MODULE, "api_key")
            for row in rows:
                rec = APIKeyRecord.model_validate(row)
                if hmac.compare_digest(rec.key_hash, digest):
                    if rec.revoked:
                        return {"valid": False, "reason": "revoked"}
                    if required_scope and required_scope not in rec.scopes and "*" not in rec.scopes:
                        return {"valid": False, "reason": "insufficient_scope"}
                    return {
                        "valid": True,
                        "key_id": rec.key_id,
                        "tenant_id": rec.tenant_id,
                        "scopes": rec.scopes,
                    }
        return {"valid": False, "reason": "invalid_key"}

    def register_webhook(
        self, tenant_id: str, target_url: str, event_types: list[str], secret: str | None = None
    ) -> dict[str, Any]:
        raw_secret = secret or f"whsec_{secrets.token_urlsafe(24)}"
        sub = WebhookSubscription(
            tenant_id=tenant_id,
            target_url=target_url,
            event_types=event_types,
            signing_secret_hash=_hash_key(raw_secret),
        )
        with self._lock:
            pg_store.upsert_record(tenant_id, _MODULE, "webhook", sub.webhook_id, sub.model_dump(mode="json"))
            pg_store.upsert_record(
                tenant_id, _MODULE, "webhook_secret", sub.webhook_id, {"secret": raw_secret}
            )
        return {
            "webhook_id": sub.webhook_id,
            "target_url": sub.target_url,
            "event_types": sub.event_types,
            "signing_secret": raw_secret,
            "created_at": sub.created_at,
        }

    def enqueue_webhook_delivery(
        self, tenant_id: str, webhook_id: str, event_type: str, body: str
    ) -> WebhookDeliveryAttempt:
        with self._lock:
            sub_data = pg_store.get_record(tenant_id, _MODULE, "webhook", webhook_id)
            if sub_data is None:
                other = _fetch_any_tenant("webhook", webhook_id)
                if other is not None:
                    self._assert_tenant(other.get("tenant_id", ""), tenant_id, webhook_id)
                raise BusinessRuleViolation(f"Webhook '{webhook_id}' not found")
            sub = WebhookSubscription.model_validate(sub_data)
            self._assert_tenant(sub.tenant_id, tenant_id, webhook_id)
            sec_data = pg_store.get_record(tenant_id, _MODULE, "webhook_secret", webhook_id)
            if sec_data is None or "secret" not in sec_data:
                raise BusinessRuleViolation(f"Signing secret for webhook '{webhook_id}' not found")
            ts = int(time.time())
            sig = sign_webhook_payload(sec_data["secret"], ts, body)
            attempt = WebhookDeliveryAttempt(
                tenant_id=tenant_id,
                webhook_id=webhook_id,
                event_type=event_type,
                timestamp=ts,
                signature=sig,
                body=body,
            )
            pg_store.upsert_record(
                tenant_id, _MODULE, "webhook_delivery", attempt.delivery_id, attempt.model_dump(mode="json")
            )
            return attempt.model_copy(deep=True)

    def check_rate_limit(
        self, bucket_key: str, capacity: int = 60, refill_per_second: float = 1.0
    ) -> dict[str, Any]:
        with self._lock:
            bucket = self._buckets.get(bucket_key)
            if bucket is None:
                bucket = TokenBucket(capacity=capacity, refill_per_second=refill_per_second)
                self._buckets[bucket_key] = bucket
            allowed, remaining = bucket.consume(1.0)
            return {
                "bucket_key": bucket_key,
                "allowed": allowed,
                "remaining_tokens": remaining,
                "capacity": capacity,
            }

    # --- ACC-125: Tenant-Scoped Safe Tool Execution with Audit Trail ---

    def register_tool(
        self,
        *,
        tenant_id: str,
        tool_id: str,
        name: str,
        required_scope: str,
        approved: bool = True,
    ) -> dict[str, Any]:
        with self._lock:
            tool = {
                "tool_id": tool_id.strip(),
                "tenant_id": tenant_id,
                "name": name.strip(),
                "required_scope": required_scope.strip(),
                "approved": approved,
                "registered_at": _now_iso(),
            }
            pg_store.upsert_record(tenant_id, _MODULE, "tool", tool["tool_id"], tool)
            return tool

    def execute_tool(
        self,
        *,
        tenant_id: str,
        tool_id: str,
        employee_id: str,
        employee_scopes: list[str],
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            tool = pg_store.get_record(tenant_id, _MODULE, "tool", tool_id)
            if tool is None:
                other = _fetch_any_tenant("tool", tool_id)
                if other is not None:
                    self._assert_tenant(other.get("tenant_id", ""), tenant_id, tool_id)
                raise BusinessRuleViolation(f"Tool '{tool_id}' not found in tenant '{tenant_id}'.")
            if not tool.get("approved", False):
                raise BusinessRuleViolation(f"Tool '{tool_id}' is not approved for execution.")
            req_scope = str(tool["required_scope"])
            if req_scope not in employee_scopes and "*" not in employee_scopes:
                denied = {
                    "receipt_id": _new_id("tool-aud"),
                    "tenant_id": tenant_id,
                    "tool_id": tool_id,
                    "employee_id": employee_id,
                    "required_scope": req_scope,
                    "status": "denied",
                    "reason": "insufficient_employee_scope",
                    "executed_at": _now_iso(),
                }
                pg_store.upsert_record(tenant_id, _MODULE, "tool_audit", denied["receipt_id"], denied)
                raise BusinessRuleViolation(
                    f"Employee '{employee_id}' lacks required scope '{req_scope}' for tool '{tool_id}'."
                )
            receipt = {
                "receipt_id": _new_id("tool-aud"),
                "tenant_id": tenant_id,
                "tool_id": tool_id,
                "employee_id": employee_id,
                "required_scope": req_scope,
                "status": "executed",
                "payload_keys": sorted((payload or {}).keys()),
                "executed_at": _now_iso(),
            }
            pg_store.upsert_record(tenant_id, _MODULE, "tool_audit", receipt["receipt_id"], receipt)
            return receipt

    def list_tool_audit(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return pg_store.list_records(tenant_id, _MODULE, "tool_audit")


_default_repo = APIPlatformRepository()


def get_api_platform_repo() -> APIPlatformRepository:
    return _default_repo
