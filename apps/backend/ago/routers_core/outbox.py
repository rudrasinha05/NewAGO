"""Outbox Router."""

from fastapi import APIRouter
from ago.modules.outbox import OutboxMessage

router = APIRouter(prefix="/outbox", tags=["outbox"])

@router.get("/pending")
def list_pending():
    return []
