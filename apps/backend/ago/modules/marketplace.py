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

from ago.db import pg_store
from ago.domain import BusinessRuleViolation, TenantIsolationViolation

_MODULE = "marketplace"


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


def _fetch_any_tenant(record_kind: str, record_id: str) -> dict[str, Any] | None:
    row = pg_store.fetch_one(
        "SELECT payload FROM module_records WHERE module_name = %s AND record_kind = %s AND record_id = %s LIMIT 1",
        (_MODULE, record_kind, str(record_id)),
    )
    return dict(row["payload"]) if row else None


class MarketplaceRepository:
    """Thread-safe tenant-scoped internal publishing catalog (PostgreSQL-backed)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _get_item_raw(self, tenant_id: str, item_id: str) -> MarketplaceItem:
        data = pg_store.get_record(tenant_id, _MODULE, "item", item_id)
        if data is None:
            other = _fetch_any_tenant("item", item_id)
            if other is not None:
                self._assert_tenant(other.get("tenant_id", ""), tenant_id, item_id)
            raise BusinessRuleViolation(f"Marketplace item '{item_id}' not found")
        return MarketplaceItem.model_validate(data)

    def _get_request_raw(self, tenant_id: str, request_id: str) -> ReuseApprovalRequest:
        data = pg_store.get_record(tenant_id, _MODULE, "reuse_request", request_id)
        if data is None:
            other = _fetch_any_tenant("reuse_request", request_id)
            if other is not None:
                self._assert_tenant(other.get("tenant_id", ""), tenant_id, request_id)
            raise BusinessRuleViolation(f"Reuse request '{request_id}' not found")
        return ReuseApprovalRequest.model_validate(data)

    def _log(self, tenant_id: str, item_id: str, action: str, actor_id: str, details: dict[str, Any]) -> None:
        entry = MarketplaceAuditEntry(
            tenant_id=tenant_id,
            item_id=item_id,
            action=action,
            actor_id=actor_id,
            details=details,
        )
        pg_store.upsert_record(tenant_id, _MODULE, "audit", entry.audit_id, entry.model_dump(mode="json"))

    def publish(self, item: MarketplaceItem, actor_id: str | None = None) -> MarketplaceItem:
        with self._lock:
            pg_store.upsert_record(item.tenant_id, _MODULE, "item", item.item_id, item.model_dump(mode="json"))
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
            return self._get_item_raw(tenant_id, item_id).model_copy(deep=True)

    def list_items(
        self,
        tenant_id: str,
        item_type: str | None = None,
        status: str | None = None,
    ) -> list[MarketplaceItem]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "item")
            return [
                i
                for i in (MarketplaceItem.model_validate(r) for r in rows)
                if i.tenant_id == tenant_id
                and (item_type is None or i.item_type == item_type)
                and (status is None or i.status == status)
            ]

    def request_reuse(self, req: ReuseApprovalRequest) -> ReuseApprovalRequest:
        with self._lock:
            item = self._get_item_raw(req.tenant_id, req.item_id)
            if item.status == "retired":
                raise BusinessRuleViolation(f"Cannot request reuse of retired item '{req.item_id}'")
            pg_store.upsert_record(
                req.tenant_id, _MODULE, "reuse_request", req.request_id, req.model_dump(mode="json")
            )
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
            req = self._get_request_raw(tenant_id, request_id)
            if req.status != "pending":
                raise BusinessRuleViolation(f"Reuse request '{request_id}' is already {req.status}")
            req.status = "approved" if approve else "denied"
            req.reviewer_id = reviewer_id
            req.review_note = note
            req.reviewed_at = _now_iso()
            pg_store.upsert_record(tenant_id, _MODULE, "reuse_request", req.request_id, req.model_dump(mode="json"))
            if approve:
                item = self._get_item_raw(tenant_id, req.item_id)
                if req.requesting_department not in item.allowed_departments:
                    item.allowed_departments.append(req.requesting_department)
                    item.updated_at = _now_iso()
                    pg_store.upsert_record(tenant_id, _MODULE, "item", item.item_id, item.model_dump(mode="json"))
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
            item = self._get_item_raw(tenant_id, item_id)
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
            pg_store.upsert_record(tenant_id, _MODULE, "item", item.item_id, item.model_dump(mode="json"))
            ev = ConsumptionEvent(
                tenant_id=tenant_id,
                item_id=item_id,
                consumer_id=consumer_id,
                consumer_department=consumer_department,
                version=item.version,
            )
            pg_store.upsert_record(tenant_id, _MODULE, "consumption_event", ev.event_id, ev.model_dump(mode="json"))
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
            item = self._get_item_raw(tenant_id, item_id)
            item.status = "deprecated"
            item.deprecation_reason = reason
            item.replacement_item_id = replacement_item_id
            item.updated_at = _now_iso()
            pg_store.upsert_record(tenant_id, _MODULE, "item", item.item_id, item.model_dump(mode="json"))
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
            items = self.list_items(tenant_id)
            events = [
                e
                for e in (
                    ConsumptionEvent.model_validate(r)
                    for r in pg_store.list_records(tenant_id, _MODULE, "consumption_event")
                )
                if e.tenant_id == tenant_id
            ]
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
