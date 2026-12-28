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

from ago.domain import BusinessRuleViolation, TenantIsolationViolation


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


class OutboxRepository:
    """Thread-safe tenant-scoped durable outbox/inbox with DLQ & safe replay."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._messages: dict[str, OutboxMessage] = {}
        self._idempotency_index: dict[tuple[str, str], str] = {}
        self._inbox_seen: set[tuple[str, str]] = set()
        self._audit: list[dict[str, Any]] = []

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _log(self, tenant_id: str, message_id: str, action: str, details: dict[str, Any]) -> None:
        self._audit.append(
            {
                "audit_id": _new_id("obx-aud"),
                "tenant_id": tenant_id,
                "message_id": message_id,
                "action": action,
                "details": details,
                "timestamp": _now_iso(),
            }
        )

    def enqueue(self, msg: OutboxMessage) -> tuple[OutboxMessage, bool]:
        """Enqueue durably with idempotency deduplication. Returns (message, created)."""
        with self._lock:
            if msg.idempotency_key:
                key = (msg.tenant_id, msg.idempotency_key)
                existing_id = self._idempotency_index.get(key)
                if existing_id is not None:
                    return self._messages[existing_id].model_copy(deep=True), False
                self._idempotency_index[key] = msg.message_id

            self._messages[msg.message_id] = msg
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
            key = (tenant_id, idempotency_key)
            if key in self._inbox_seen:
                return False
            self._inbox_seen.add(key)
            return True

    def mark_delivered(self, tenant_id: str, message_id: str) -> OutboxMessage:
        with self._lock:
            msg = self._messages.get(message_id)
            if msg is None:
                raise BusinessRuleViolation(f"Outbox message '{message_id}' not found")
            self._assert_tenant(msg.tenant_id, tenant_id, message_id)
            msg.status = "delivered"
            msg.attempts += 1
            msg.next_retry_at = None
            msg.updated_at = _now_iso()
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
            msg = self._messages.get(message_id)
            if msg is None:
                raise BusinessRuleViolation(f"Outbox message '{message_id}' not found")
            self._assert_tenant(msg.tenant_id, tenant_id, message_id)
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
            return msg.model_copy(deep=True)

    def replay_dlq(self, tenant_id: str, message_id: str, actor_id: str = "system") -> OutboxMessage:
        """Safely replay a dead-letter message back to pending state."""
        with self._lock:
            msg = self._messages.get(message_id)
            if msg is None:
                raise BusinessRuleViolation(f"Outbox message '{message_id}' not found")
            self._assert_tenant(msg.tenant_id, tenant_id, message_id)
            if msg.status != "dead_letter":
                raise BusinessRuleViolation(
                    f"Only dead_letter messages can be replayed (current status='{msg.status}')"
                )
            msg.status = "pending"
            msg.attempts = 0
            msg.next_retry_at = None
            msg.updated_at = _now_iso()
            self._log(tenant_id, message_id, "dlq_replayed", {"actor_id": actor_id})
            return msg.model_copy(deep=True)

    def list_by_status(self, tenant_id: str, status: str) -> list[OutboxMessage]:
        with self._lock:
            return [
                m.model_copy(deep=True)
                for m in self._messages.values()
                if m.tenant_id == tenant_id and m.status == status
            ]

    def backlog_metrics(self, tenant_id: str) -> dict[str, Any]:
        with self._lock:
            msgs = [m for m in self._messages.values() if m.tenant_id == tenant_id]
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
