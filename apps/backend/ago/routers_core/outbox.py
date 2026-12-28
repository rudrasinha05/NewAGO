"""S08 Outbox Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ago.modules.outbox import OutboxMessage, get_outbox_repo

router = APIRouter(prefix="/outbox", tags=["outbox"])


class FailurePayload(BaseModel):
    tenant_id: str = "default"
    error: str
    base_backoff_seconds: int = 5


class ReplayPayload(BaseModel):
    tenant_id: str = "default"
    actor_id: str = "system"


class TenantPayload(BaseModel):
    tenant_id: str = "default"


@router.post("/messages")
def enqueue_message(msg: OutboxMessage) -> dict[str, Any]:
    stored, created = get_outbox_repo().enqueue(msg)
    return {"message": stored.model_dump(), "created": created, "idempotent_replay": not created}


@router.get("/pending")
def list_pending(tenant_id: str = Query(default="default")) -> list[OutboxMessage]:
    return get_outbox_repo().list_by_status(tenant_id, "pending")


@router.get("/dlq")
def list_dlq(tenant_id: str = Query(default="default")) -> list[OutboxMessage]:
    return get_outbox_repo().list_by_status(tenant_id, "dead_letter")


@router.post("/messages/{message_id}/delivered")
def mark_delivered(message_id: str, payload: TenantPayload) -> OutboxMessage:
    return get_outbox_repo().mark_delivered(payload.tenant_id, message_id)


@router.post("/messages/{message_id}/fail")
def mark_failed(message_id: str, payload: FailurePayload) -> OutboxMessage:
    return get_outbox_repo().record_failure(
        tenant_id=payload.tenant_id,
        message_id=message_id,
        error=payload.error,
        base_backoff_seconds=payload.base_backoff_seconds,
    )


@router.post("/messages/{message_id}/replay")
def replay_dlq(message_id: str, payload: ReplayPayload) -> OutboxMessage:
    return get_outbox_repo().replay_dlq(
        tenant_id=payload.tenant_id, message_id=message_id, actor_id=payload.actor_id
    )


@router.get("/backlog")
def backlog_metrics(tenant_id: str = Query(default="default")) -> dict[str, Any]:
    return get_outbox_repo().backlog_metrics(tenant_id)
