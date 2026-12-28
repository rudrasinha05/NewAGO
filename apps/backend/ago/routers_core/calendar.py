"""Calendar Router."""

from fastapi import APIRouter
from ago.modules.calendar import CalendarEvent

router = APIRouter(prefix="/calendar", tags=["calendar"])

@router.post("/events")
def create_event(event: CalendarEvent):
    return event
