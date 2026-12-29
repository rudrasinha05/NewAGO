"""S08 Durable Outbox / Inbox Messaging Module for AGO.

Implements durable command/event/query/notification/approval envelopes with
idempotency keys, exponential retry backoff, dead-letter queue (DLQ), safe
replay, and backlog observability.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain import BusinessRuleViolation, TenantIsolationViolation

_MODULE = "outbox"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


EnvelopeType = Literal["command", "event", "query", "notification", "approval"]


class OutboxMessage(BaseModel):
    """Backward-compatible durable outbox/inbox envelope."""

    message_id: str
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    status: str = "pending"  # pending, delivered, retrying, dead_letter, replayed
    tenant_id: str = "default"
    envelope_kind: EnvelopeType = "event"
    idempotency_key: str | None = None
    correlation_id: str | None = None
    attempts: int = 0
    max_attempts: int = Field(default=5, ge=1, le=20)
    next_retry_at: str | None = None
    last_error: str | None = None
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


def _fetch_any_tenant(record_kind: str, record_id: str) -> dict[str, Any] | None:
    row = pg_store.fetch_one(
        "SELECT payload FROM module_records WHERE module_name = %s AND record_kind = %s AND record_id = %s LIMIT 1",
        (_MODULE, record_kind, str(record_id)),
    )
    return dict(row["payload"]) if row else None


class OutboxRepository:
    """Thread-safe tenant-scoped durable outbox/inbox with DLQ & safe replay (PostgreSQL-backed)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _get_message_raw(self, tenant_id: str, message_id: str) -> OutboxMessage:
        data = pg_store.get_record(tenant_id, _MODULE, "message", message_id)
        if data is None:
            other = _fetch_any_tenant("message", message_id)
            if other is not None:
                self._assert_tenant(other.get("tenant_id", ""), tenant_id, message_id)
            raise BusinessRuleViolation(f"Outbox message '{message_id}' not found")
        return OutboxMessage.model_validate(data)

    def _log(self, tenant_id: str, message_id: str, action: str, details: dict[str, Any]) -> None:
        audit_id = _new_id("obx-aud")
        pg_store.upsert_record(
            tenant_id,
            _MODULE,
            "audit",
            audit_id,
            {
                "audit_id": audit_id,
                "tenant_id": tenant_id,
                "message_id": message_id,
                "action": action,
                "details": details,
                "timestamp": _now_iso(),
            },
        )

    def enqueue(self, msg: OutboxMessage) -> tuple[OutboxMessage, bool]:
        """Enqueue durably with idempotency deduplication. Returns (message, created)."""
        with self._lock:
            if msg.idempotency_key:
                idx = pg_store.get_record(msg.tenant_id, _MODULE, "idempotency_key", msg.idempotency_key)
                if idx is not None:
                    existing_id = idx["message_id"]
                    existing_data = pg_store.get_record(msg.tenant_id, _MODULE, "message", existing_id)
                    if existing_data is not None:
                        return OutboxMessage.model_validate(existing_data), False
                pg_store.upsert_record(
                    msg.tenant_id,
                    _MODULE,
                    "idempotency_key",
                    msg.idempotency_key,
                    {"message_id": msg.message_id},
                )

            pg_store.upsert_record(msg.tenant_id, _MODULE, "message", msg.message_id, msg.model_dump(mode="json"))
            self._log(
                msg.tenant_id,
                msg.message_id,
                "enqueued",
                {"envelope_kind": msg.envelope_kind, "event_type": msg.event_type},
            )
            return msg.model_copy(deep=True), True

    def record_inbox_receipt(self, tenant_id: str, idempotency_key: str) -> bool:
        """Idempotent inbox claim. Returns True if first time seen, False if duplicate."""
        with self._lock:
            existing = pg_store.get_record(tenant_id, _MODULE, "inbox_seen", idempotency_key)
            if existing is not None:
                return False
            pg_store.upsert_record(
                tenant_id,
                _MODULE,
                "inbox_seen",
                idempotency_key,
                {"seen": True, "tenant_id": tenant_id, "received_at": _now_iso()},
            )
            return True

    def mark_delivered(self, tenant_id: str, message_id: str) -> OutboxMessage:
        with self._lock:
            msg = self._get_message_raw(tenant_id, message_id)
            msg.status = "delivered"
            msg.attempts += 1
            msg.next_retry_at = None
            msg.updated_at = _now_iso()
            pg_store.upsert_record(tenant_id, _MODULE, "message", msg.message_id, msg.model_dump(mode="json"))
            self._log(tenant_id, message_id, "delivered", {"attempts": msg.attempts})
            return msg.model_copy(deep=True)

    def record_failure(
        self,
        tenant_id: str,
        message_id: str,
        error: str,
        base_backoff_seconds: int = 5,
    ) -> OutboxMessage:
        """Apply exponential retry backoff, moving to DLQ once max_attempts is reached."""
        with self._lock:
            msg = self._get_message_raw(tenant_id, message_id)
            msg.attempts += 1
            msg.last_error = error
            msg.updated_at = _now_iso()
            if msg.attempts >= msg.max_attempts:
                msg.status = "dead_letter"
                msg.next_retry_at = None
                self._log(tenant_id, message_id, "moved_to_dlq", {"attempts": msg.attempts, "error": error})
            else:
                delay_secs = min(3600, base_backoff_seconds * (2 ** (msg.attempts - 1)))
                msg.status = "retrying"
                msg.next_retry_at = (datetime.now(UTC) + timedelta(seconds=delay_secs)).isoformat()
                self._log(
                    tenant_id,
                    message_id,
                    "scheduled_retry",
                    {"attempts": msg.attempts, "delay_seconds": delay_secs, "error": error},
                )
            pg_store.upsert_record(tenant_id, _MODULE, "message", msg.message_id, msg.model_dump(mode="json"))
            return msg.model_copy(deep=True)

    def replay_dlq(self, tenant_id: str, message_id: str, actor_id: str = "system") -> OutboxMessage:
        """Safely replay a dead-letter message back to pending state."""
        with self._lock:
            msg = self._get_message_raw(tenant_id, message_id)
            if msg.status != "dead_letter":
                raise BusinessRuleViolation(
                    f"Only dead_letter messages can be replayed (current status='{msg.status}')"
                )
            msg.status = "pending"
            msg.attempts = 0
            msg.next_retry_at = None
            msg.updated_at = _now_iso()
            pg_store.upsert_record(tenant_id, _MODULE, "message", msg.message_id, msg.model_dump(mode="json"))
            self._log(tenant_id, message_id, "dlq_replayed", {"actor_id": actor_id})
            return msg.model_copy(deep=True)

    def list_by_status(self, tenant_id: str, status: str) -> list[OutboxMessage]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "message")
            return [
                m
                for m in (OutboxMessage.model_validate(r) for r in rows)
                if m.tenant_id == tenant_id and m.status == status
            ]

    def backlog_metrics(self, tenant_id: str) -> dict[str, Any]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "message")
            msgs = [
                m
                for m in (OutboxMessage.model_validate(r) for r in rows)
                if m.tenant_id == tenant_id
            ]
            counts: dict[str, int] = {
                "pending": 0,
                "retrying": 0,
                "delivered": 0,
                "dead_letter": 0,
            }
            for m in msgs:
                counts[m.status] = counts.get(m.status, 0) + 1
            return {
                "tenant_id": tenant_id,
                "total": len(msgs),
                "counts": counts,
                "healthy": counts.get("dead_letter", 0) == 0,
                "timestamp": _now_iso(),
            }


_default_repo = OutboxRepository()


def get_outbox_repo() -> OutboxRepository:
    return _default_repo
