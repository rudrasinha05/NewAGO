"""Pure DDD Primitives, Value Objects, Domain Events & Business Exceptions (S01, S03, S05, S08)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_entity_id(prefix: str = "") -> str:
    raw = str(uuid4())
    return f"{prefix}_{raw}" if prefix else raw


class DomainException(Exception):
    """Base domain exception mapped uniformly at the presentation boundary (A05.04)."""

    code: str = "domain_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class BusinessRuleViolation(DomainException):
    """Raised when a domain invariant or state machine transition is invalid."""

    code = "business_rule_violation"


class ConstitutionalViolation(DomainException):
    """Raised when an operation attempts to bypass or override Corporate Constitution (S29)."""

    code = "constitutional_violation"


class TenantIsolationViolation(DomainException):
    """Raised when cross-tenant entity interaction is attempted (S03 A03.04, S05 A05.07)."""

    code = "tenant_isolation_violation"


@dataclass(frozen=True, slots=True)
class TenantId:
    """Value object guaranteeing non-empty tenant scoping on every aggregate."""

    value: str

    def __post_init__(self) -> None:
        cleaned = self.value.strip()
        if not cleaned:
            raise BusinessRuleViolation("TenantId cannot be empty.")
        object.__setattr__(self, "value", cleaned)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class ValueObject:
    """Immutable equality-by-value base class."""


@dataclass(frozen=True, slots=True)
class DomainEvent:
    """Immutable domain event emitted by an AggregateRoot (S03 A03.05, S08 A08.01)."""

    event_id: str
    event_type: str
    bounded_context: str
    tenant_id: TenantId
    aggregate_id: str
    occurred_at: datetime = field(default_factory=utc_now)
    payload: dict[str, object] = field(default_factory=dict)
    idempotency_key: str = ""


class EnvelopeKind(StrEnum):
    """Canonical S08 message bus envelope discriminators (A08.01)."""

    COMMAND = "command"
    EVENT = "event"
    QUERY = "query"
    NOTIFICATION = "notification"
    APPROVAL = "approval"


@dataclass(frozen=True, slots=True)
class DomainMessageEnvelope:
    """Tenant-validated message envelope across bounded contexts (S08 A08.01, A08.03)."""

    envelope_id: str
    kind: EnvelopeKind
    tenant_id: TenantId
    source_context: str
    target_context: str
    topic: str
    idempotency_key: str
    actor_id: str
    correlation_id: str
    payload: dict[str, object] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.idempotency_key.strip():
            raise BusinessRuleViolation("DomainMessageEnvelope requires a non-empty idempotency_key.")
        if not self.topic.strip():
            raise BusinessRuleViolation("DomainMessageEnvelope requires a non-empty topic.")


@dataclass
class Entity:
    """Identity-compared tenant-scoped domain entity."""

    id: str
    tenant_id: TenantId

    def assert_same_tenant(self, other_tenant_id: TenantId) -> None:
        if self.tenant_id != other_tenant_id:
            raise TenantIsolationViolation(
                f"Cross-tenant access denied between {self.tenant_id} and {other_tenant_id}."
            )


@dataclass
class AggregateRoot(Entity):
    """Consistency boundary recording uncommitted domain events for transactional outbox."""

    version: int = 1
    _pending_events: list[DomainEvent] = field(default_factory=list, init=False, repr=False)

    def record_event(
        self,
        *,
        event_type: str,
        bounded_context: str,
        payload: dict[str, object],
        idempotency_key: str = "",
    ) -> DomainEvent:
        evt = DomainEvent(
            event_id=new_entity_id("evt"),
            event_type=event_type,
            bounded_context=bounded_context,
            tenant_id=self.tenant_id,
            aggregate_id=self.id,
            payload=payload,
            idempotency_key=idempotency_key or f"{self.id}:{self.version}:{event_type}",
        )
        self._pending_events.append(evt)
        return evt

    def pull_events(self) -> list[DomainEvent]:
        events = list(self._pending_events)
        self._pending_events.clear()
        return events
