"""S25 Internal Marketplace Module for AGO.

Catalog of reusable internal artifacts (services, libraries, datasets, workflows,
agents, templates) with publisher/version/license/ACL tracking, cross-department
reuse approval workflow, deprecation lifecycle, and consumption analytics.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.domain import BusinessRuleViolation, TenantIsolationViolation


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


ItemType = Literal["service", "library", "dataset", "workflow", "agent", "template", "plugin", "skill"]


class MarketplaceItem(BaseModel):
    """Backward-compatible catalog item."""

    item_id: str
    name: str
    item_type: str
    author: str
    tenant_id: str = "default"
    department_id: str = "general"
    version: str = "1.0.0"
    license: str = "internal-proprietary"
    description: str = ""
    allowed_departments: list[str] = Field(default_factory=list)
    status: str = "active"
    deprecation_reason: str | None = None
    replacement_item_id: str | None = None
    consumption_count: int = 0
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


class ReuseApprovalRequest(BaseModel):
    request_id: str = Field(default_factory=lambda: _new_id("mkt-req"))
    tenant_id: str = "default"
    item_id: str
    requesting_department: str
    requester_id: str
    justification: str
    status: str = "pending"
    reviewer_id: str | None = None
    review_note: str | None = None
    created_at: str = Field(default_factory=_now_iso)
    reviewed_at: str | None = None


class ConsumptionEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: _new_id("mkt-use"))
    tenant_id: str
    item_id: str
    consumer_id: str
    consumer_department: str
    version: str
    timestamp: str = Field(default_factory=_now_iso)


class MarketplaceAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: _new_id("mkt-aud"))
    tenant_id: str
    item_id: str
    action: str
    actor_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=_now_iso)


class MarketplaceRepository:
    """Thread-safe tenant-scoped internal publishing catalog."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, MarketplaceItem] = {}
        self._requests: dict[str, ReuseApprovalRequest] = {}
        self._events: list[ConsumptionEvent] = []
        self._audit: list[MarketplaceAuditEntry] = []

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _log(self, tenant_id: str, item_id: str, action: str, actor_id: str, details: dict[str, Any]) -> None:
        self._audit.append(
            MarketplaceAuditEntry(
                tenant_id=tenant_id,
                item_id=item_id,
                action=action,
                actor_id=actor_id,
                details=details,
            )
        )

    def publish(self, item: MarketplaceItem, actor_id: str | None = None) -> MarketplaceItem:
        with self._lock:
            self._items[item.item_id] = item
            self._log(
                item.tenant_id,
                item.item_id,
                "item_published",
                actor_id or item.author,
                {"version": item.version, "type": item.item_type, "license": item.license},
            )
            return item.model_copy(deep=True)

    def get_item(self, tenant_id: str, item_id: str) -> MarketplaceItem:
        with self._lock:
            item = self._items.get(item_id)
            if item is None:
                raise BusinessRuleViolation(f"Marketplace item '{item_id}' not found")
            self._assert_tenant(item.tenant_id, tenant_id, item_id)
            return item.model_copy(deep=True)

    def list_items(
        self,
        tenant_id: str,
        item_type: str | None = None,
        status: str | None = None,
    ) -> list[MarketplaceItem]:
        with self._lock:
            return [
                i.model_copy(deep=True)
                for i in self._items.values()
                if i.tenant_id == tenant_id
                and (item_type is None or i.item_type == item_type)
                and (status is None or i.status == status)
            ]

    def request_reuse(self, req: ReuseApprovalRequest) -> ReuseApprovalRequest:
        with self._lock:
            item = self.get_item(req.tenant_id, req.item_id)
            if item.status == "retired":
                raise BusinessRuleViolation(f"Cannot request reuse of retired item '{req.item_id}'")
            self._requests[req.request_id] = req
            self._log(
                req.tenant_id,
                req.item_id,
                "reuse_requested",
                req.requester_id,
                {"request_id": req.request_id, "department": req.requesting_department},
            )
            return req.model_copy(deep=True)

    def decide_reuse(
        self,
        tenant_id: str,
        request_id: str,
        reviewer_id: str,
        approve: bool,
        note: str = "",
    ) -> ReuseApprovalRequest:
        with self._lock:
            req = self._requests.get(request_id)
            if req is None:
                raise BusinessRuleViolation(f"Reuse request '{request_id}' not found")
            self._assert_tenant(req.tenant_id, tenant_id, request_id)
            if req.status != "pending":
                raise BusinessRuleViolation(f"Reuse request '{request_id}' is already {req.status}")
            req.status = "approved" if approve else "denied"
            req.reviewer_id = reviewer_id
            req.review_note = note
            req.reviewed_at = _now_iso()
            if approve:
                item = self._items[req.item_id]
                if req.requesting_department not in item.allowed_departments:
                    item.allowed_departments.append(req.requesting_department)
                    item.updated_at = _now_iso()
            self._log(
                tenant_id,
                req.item_id,
                f"reuse_{req.status}",
                reviewer_id,
                {"request_id": request_id, "department": req.requesting_department, "note": note},
            )
            return req.model_copy(deep=True)

    def record_consumption(
        self,
        tenant_id: str,
        item_id: str,
        consumer_id: str,
        consumer_department: str,
    ) -> ConsumptionEvent:
        with self._lock:
            item = self._items.get(item_id)
            if item is None:
                raise BusinessRuleViolation(f"Marketplace item '{item_id}' not found")
            self._assert_tenant(item.tenant_id, tenant_id, item_id)
            if item.status == "retired":
                raise BusinessRuleViolation(f"Retired item '{item_id}' cannot be consumed")
            if (
                consumer_department != item.department_id
                and item.allowed_departments
                and consumer_department not in item.allowed_departments
            ):
                raise BusinessRuleViolation(
                    f"Department '{consumer_department}' lacks ACL approval to consume '{item_id}'"
                )
            item.consumption_count += 1
            item.updated_at = _now_iso()
            ev = ConsumptionEvent(
                tenant_id=tenant_id,
                item_id=item_id,
                consumer_id=consumer_id,
                consumer_department=consumer_department,
                version=item.version,
            )
            self._events.append(ev)
            return ev.model_copy(deep=True)

    def deprecate(
        self,
        tenant_id: str,
        item_id: str,
        actor_id: str,
        reason: str,
        replacement_item_id: str | None = None,
    ) -> MarketplaceItem:
        with self._lock:
            item = self._items.get(item_id)
            if item is None:
                raise BusinessRuleViolation(f"Marketplace item '{item_id}' not found")
            self._assert_tenant(item.tenant_id, tenant_id, item_id)
            item.status = "deprecated"
            item.deprecation_reason = reason
            item.replacement_item_id = replacement_item_id
            item.updated_at = _now_iso()
            self._log(
                tenant_id,
                item_id,
                "item_deprecated",
                actor_id,
                {"reason": reason, "replacement_item_id": replacement_item_id},
            )
            return item.model_copy(deep=True)

    def analytics(self, tenant_id: str) -> dict[str, Any]:
        with self._lock:
            items = [i for i in self._items.values() if i.tenant_id == tenant_id]
            events = [e for e in self._events if e.tenant_id == tenant_id]
            by_type: dict[str, int] = {}
            by_dept: dict[str, int] = {}
            for i in items:
                by_type[i.item_type] = by_type.get(i.item_type, 0) + 1
            for e in events:
                by_dept[e.consumer_department] = by_dept.get(e.consumer_department, 0) + 1
            top = sorted(items, key=lambda x: x.consumption_count, reverse=True)[:5]
            return {
                "tenant_id": tenant_id,
                "total_items": len(items),
                "active_items": sum(1 for i in items if i.status == "active"),
                "deprecated_items": sum(1 for i in items if i.status == "deprecated"),
                "total_consumptions": len(events),
                "by_type": by_type,
                "consumptions_by_department": by_dept,
                "top_items": [
                    {"item_id": i.item_id, "name": i.name, "consumptions": i.consumption_count}
                    for i in top
                ],
            }


_default_repo = MarketplaceRepository()


def get_marketplace_repo() -> MarketplaceRepository:
    return _default_repo
