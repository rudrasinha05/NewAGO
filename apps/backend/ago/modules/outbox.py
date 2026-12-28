"""Outbox module for AGO."""

from pydantic import BaseModel

class OutboxMessage(BaseModel):
    message_id: str
    event_type: str
    payload: dict
    status: str = "pending"
