"""S34 API Platform Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ago.modules.api_platform import (
    APIEndpointRegistration,
    WebhookDeliveryAttempt,
    get_api_platform_repo,
    verify_webhook_signature,
)

router = APIRouter(prefix="/api-platform", tags=["api_platform"])


class IssueKeyPayload(BaseModel):
    tenant_id: str = "default"
    name: str
    scopes: list[str]
    created_by: str = "system"


class RevokeKeyPayload(BaseModel):
    tenant_id: str = "default"


class RegisterWebhookPayload(BaseModel):
    tenant_id: str = "default"
    target_url: str
    event_types: list[str]


class DispatchWebhookPayload(BaseModel):
    tenant_id: str = "default"
    event_type: str
    body: str


class VerifyWebhookPayload(BaseModel):
    secret: str
    timestamp: int
    body: str
    signature: str
    tolerance_seconds: int = 300


@router.post("/endpoints")
def register_endpoint(endpoint: APIEndpointRegistration) -> APIEndpointRegistration:
    return get_api_platform_repo().register_endpoint(endpoint)


@router.get("/endpoints")
def list_endpoints(
    tenant_id: str = Query(default="default"),
    version: str | None = Query(default=None),
) -> list[APIEndpointRegistration]:
    return get_api_platform_repo().list_endpoints(tenant_id, version=version)


@router.post("/keys")
def issue_key(payload: IssueKeyPayload) -> dict[str, Any]:
    return get_api_platform_repo().issue_api_key(
        tenant_id=payload.tenant_id,
        name=payload.name,
        scopes=payload.scopes,
        created_by=payload.created_by,
    )


@router.post("/keys/{key_id}/revoke")
def revoke_key(key_id: str, payload: RevokeKeyPayload) -> dict[str, Any]:
    return get_api_platform_repo().revoke_api_key(payload.tenant_id, key_id).model_dump()


@router.post("/webhooks")
def register_webhook(payload: RegisterWebhookPayload) -> dict[str, Any]:
    return get_api_platform_repo().register_webhook(
        tenant_id=payload.tenant_id,
        target_url=payload.target_url,
        event_types=payload.event_types,
    )


@router.post("/webhooks/{webhook_id}/dispatch")
def dispatch_webhook(
    webhook_id: str, payload: DispatchWebhookPayload
) -> WebhookDeliveryAttempt:
    return get_api_platform_repo().enqueue_webhook_delivery(
        tenant_id=payload.tenant_id,
        webhook_id=webhook_id,
        event_type=payload.event_type,
        body=payload.body,
    )


@router.post("/webhooks/verify")
def verify_webhook(payload: VerifyWebhookPayload) -> dict[str, Any]:
    valid = verify_webhook_signature(
        secret=payload.secret,
        timestamp=payload.timestamp,
        body=payload.body,
        provided_signature=payload.signature,
        tolerance_seconds=payload.tolerance_seconds,
    )
    return {"valid": valid}


@router.get("/rate-limit/check")
def check_rate_limit(
    bucket_key: str = Query(...),
    capacity: int = Query(default=60, ge=1),
    refill_per_second: float = Query(default=1.0, gt=0.0),
) -> dict[str, Any]:
    return get_api_platform_repo().check_rate_limit(
        bucket_key=bucket_key, capacity=capacity, refill_per_second=refill_per_second
    )
