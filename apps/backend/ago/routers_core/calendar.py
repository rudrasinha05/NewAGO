"""S30 Calendar Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from ago.modules.calendar import (
    CalendarEvent,
    WorkingHoursPolicy,
    get_calendar_repo,
)

router = APIRouter(prefix="/calendar", tags=["calendar"])


@router.post("/policy")
def set_policy(policy: WorkingHoursPolicy) -> WorkingHoursPolicy:
    return get_calendar_repo().set_policy(policy)


@router.get("/policy")
def get_policy(tenant_id: str = Query(default="default")) -> WorkingHoursPolicy:
    return get_calendar_repo().get_policy(tenant_id)


@router.post("/events")
def create_event(
    event: CalendarEvent,
    fail_on_freeze: bool = Query(default=False),
) -> dict[str, Any]:
    created, conflicts = get_calendar_repo().create_event(event, fail_on_freeze=fail_on_freeze)
    return {**created.model_dump(), "conflicts": conflicts}


@router.get("/events")
def list_events(
    tenant_id: str = Query(default="default"),
    viewer_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
) -> list[CalendarEvent]:
    return get_calendar_repo().list_events(tenant_id, viewer_id=viewer_id, event_type=event_type)


@router.post("/conflicts/check")
def check_conflicts(event: CalendarEvent) -> dict[str, Any]:
    return get_calendar_repo().detect_conflicts(event)
