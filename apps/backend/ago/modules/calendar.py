"""S30 Calendar & Scheduling Module for AGO.

Manages tenant/private events, working hours/timezone/holidays, sprints & review
cycles, freeze/maintenance windows, and deterministic conflict/quiet-hours detection.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain import BusinessRuleViolation, TenantIsolationViolation

_MODULE = "calendar"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _parse_iso(ts: str) -> datetime:
    normalized = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


class CalendarEvent(BaseModel):
    """Backward-compatible calendar event."""

    event_id: str
    title: str
    start_time: str
    end_time: str
    tenant_id: str = "default"
    owner_id: str = "system"
    visibility: Literal["tenant", "department", "private"] = "tenant"
    event_type: Literal["meeting", "sprint", "review_cycle", "freeze", "maintenance", "holiday", "deadline"] = "meeting"
    participants: list[str] = Field(default_factory=list)
    timezone: str = "UTC"
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=_now_iso)


class WorkingHoursPolicy(BaseModel):
    tenant_id: str = "default"
    timezone: str = "UTC"
    work_start_hour: int = Field(default=9, ge=0, le=23)
    work_end_hour: int = Field(default=18, ge=1, le=24)
    quiet_start_hour: int = Field(default=22, ge=0, le=23)
    quiet_end_hour: int = Field(default=7, ge=0, le=23)
    working_days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    holidays: list[str] = Field(default_factory=list)


class CalendarAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: _new_id("cal-aud"))
    tenant_id: str
    event_id: str
    action: str
    actor_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=_now_iso)


class CalendarRepository:
    """Thread-safe tenant-scoped calendar repository with conflict & quiet-hours detection (PostgreSQL-backed)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _log(self, tenant_id: str, event_id: str, action: str, actor_id: str, details: dict[str, Any]) -> None:
        entry = CalendarAuditEntry(
            tenant_id=tenant_id,
            event_id=event_id,
            action=action,
            actor_id=actor_id,
            details=details,
        )
        pg_store.upsert_record(tenant_id, _MODULE, "audit", entry.audit_id, entry.model_dump(mode="json"))

    def set_policy(self, policy: WorkingHoursPolicy, actor_id: str = "system") -> WorkingHoursPolicy:
        with self._lock:
            pg_store.upsert_record(policy.tenant_id, _MODULE, "policy", policy.tenant_id, policy.model_dump(mode="json"))
            self._log(policy.tenant_id, "policy", "working_hours_updated", actor_id, policy.model_dump(mode="json"))
            return policy.model_copy(deep=True)

    def get_policy(self, tenant_id: str) -> WorkingHoursPolicy:
        with self._lock:
            data = pg_store.get_record(tenant_id, _MODULE, "policy", tenant_id)
            if data is not None:
                return WorkingHoursPolicy.model_validate(data)
            return WorkingHoursPolicy(tenant_id=tenant_id)

    def detect_conflicts(self, event: CalendarEvent) -> dict[str, Any]:
        start_dt = _parse_iso(event.start_time)
        end_dt = _parse_iso(event.end_time)
        if end_dt <= start_dt:
            raise BusinessRuleViolation("Event end_time must be after start_time")

        with self._lock:
            policy = self.get_policy(event.tenant_id)
            overlaps: list[str] = []
            freeze_hits: list[str] = []
            rows = pg_store.list_records(event.tenant_id, _MODULE, "event")
            for existing in (CalendarEvent.model_validate(r) for r in rows):
                if existing.tenant_id != event.tenant_id or existing.event_id == event.event_id:
                    continue
                ex_start = _parse_iso(existing.start_time)
                ex_end = _parse_iso(existing.end_time)
                if start_dt < ex_end and ex_start < end_dt:
                    overlaps.append(existing.event_id)
                    if existing.event_type in ("freeze", "maintenance"):
                        freeze_hits.append(existing.event_id)

            holiday_hit = start_dt.date().isoformat() in set(policy.holidays)
            start_hour = start_dt.hour
            if policy.quiet_start_hour > policy.quiet_end_hour:
                in_quiet_hours = start_hour >= policy.quiet_start_hour or start_hour < policy.quiet_end_hour
            else:
                in_quiet_hours = policy.quiet_start_hour <= start_hour < policy.quiet_end_hour

            outside_working_hours = (
                start_dt.weekday() not in policy.working_days
                or start_hour < policy.work_start_hour
                or end_dt.hour > policy.work_end_hour
            )
            return {
                "event_id": event.event_id,
                "has_conflicts": bool(overlaps or freeze_hits or holiday_hit or in_quiet_hours),
                "overlapping_event_ids": overlaps,
                "freeze_window_conflicts": freeze_hits,
                "holiday_conflict": holiday_hit,
                "quiet_hours_violation": in_quiet_hours,
                "outside_working_hours": outside_working_hours,
            }

    def create_event(self, event: CalendarEvent, fail_on_freeze: bool = False) -> tuple[CalendarEvent, dict[str, Any]]:
        conflicts = self.detect_conflicts(event)
        if fail_on_freeze and conflicts["freeze_window_conflicts"]:
            raise BusinessRuleViolation(
                f"Event blocked by freeze/maintenance window(s): {conflicts['freeze_window_conflicts']}"
            )
        with self._lock:
            pg_store.upsert_record(event.tenant_id, _MODULE, "event", event.event_id, event.model_dump(mode="json"))
            self._log(
                event.tenant_id,
                event.event_id,
                "event_created",
                event.owner_id,
                {"event_type": event.event_type, "visibility": event.visibility, "conflicts": conflicts},
            )
            return event.model_copy(deep=True), conflicts

    def list_events(
        self,
        tenant_id: str,
        viewer_id: str | None = None,
        event_type: str | None = None,
    ) -> list[CalendarEvent]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "event")
            out: list[CalendarEvent] = []
            for ev in (CalendarEvent.model_validate(r) for r in rows):
                if ev.tenant_id != tenant_id:
                    continue
                if ev.visibility == "private" and viewer_id is not None and ev.owner_id != viewer_id and viewer_id not in ev.participants:
                    continue
                if event_type is not None and ev.event_type != event_type:
                    continue
                out.append(ev)
            out.sort(key=lambda e: e.start_time)
            return out


_default_repo = CalendarRepository()


def get_calendar_repo() -> CalendarRepository:
    return _default_repo
