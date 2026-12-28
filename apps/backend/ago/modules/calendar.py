"""Calendar module for AGO."""

from pydantic import BaseModel

class CalendarEvent(BaseModel):
    event_id: str
    title: str
    start_time: str
    end_time: str
