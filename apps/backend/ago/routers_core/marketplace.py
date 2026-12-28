"""S25 Marketplace Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ago.modules.marketplace import (
    ConsumptionEvent,
    MarketplaceItem,
    ReuseApprovalRequest,
    get_marketplace_repo,
)

router = APIRouter(prefix="/marketplace", tags=["marketplace"])


class DecisionPayload(BaseModel):
    tenant_id: str = "default"
    reviewer_id: str
    approve: bool
    note: str = ""


class ConsumePayload(BaseModel):
    tenant_id: str = "default"
    consumer_id: str
    consumer_department: str


class DeprecatePayload(BaseModel):
    tenant_id: str = "default"
    actor_id: str
    reason: str
    replacement_item_id: str | None = None


@router.post("/items")
def publish_item(item: MarketplaceItem) -> MarketplaceItem:
    return get_marketplace_repo().publish(item)


@router.get("/items")
def list_items(
    tenant_id: str = Query(default="default"),
    item_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> list[MarketplaceItem]:
    return get_marketplace_repo().list_items(tenant_id, item_type=item_type, status=status)


@router.get("/items/{item_id}")
def get_item(item_id: str, tenant_id: str = Query(default="default")) -> MarketplaceItem:
    return get_marketplace_repo().get_item(tenant_id, item_id)


@router.post("/reuse-requests")
def request_reuse(req: ReuseApprovalRequest) -> ReuseApprovalRequest:
    return get_marketplace_repo().request_reuse(req)


@router.post("/reuse-requests/{request_id}/decide")
def decide_reuse(request_id: str, payload: DecisionPayload) -> ReuseApprovalRequest:
    return get_marketplace_repo().decide_reuse(
        tenant_id=payload.tenant_id,
        request_id=request_id,
        reviewer_id=payload.reviewer_id,
        approve=payload.approve,
        note=payload.note,
    )


@router.post("/items/{item_id}/consume")
def consume_item(item_id: str, payload: ConsumePayload) -> ConsumptionEvent:
    return get_marketplace_repo().record_consumption(
        tenant_id=payload.tenant_id,
        item_id=item_id,
        consumer_id=payload.consumer_id,
        consumer_department=payload.consumer_department,
    )


@router.post("/items/{item_id}/deprecate")
def deprecate_item(item_id: str, payload: DeprecatePayload) -> MarketplaceItem:
    return get_marketplace_repo().deprecate(
        tenant_id=payload.tenant_id,
        item_id=item_id,
        actor_id=payload.actor_id,
        reason=payload.reason,
        replacement_item_id=payload.replacement_item_id,
    )


@router.get("/analytics")
def marketplace_analytics(tenant_id: str = Query(default="default")) -> dict[str, Any]:
    return get_marketplace_repo().analytics(tenant_id)
