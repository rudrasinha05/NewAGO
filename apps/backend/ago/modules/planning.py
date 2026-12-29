"""S23 Multi-Level Planning Module for AGO.

Supports hierarchical horizons (lifetime -> 5yr -> annual -> quarterly -> monthly ->
weekly -> daily -> hourly), dependency-aware task DAGs with cycle detection and
topological ordering, safe re-planning against budget/calendar constraints, and
upward QA feedback propagation.
"""

from __future__ import annotations

import threading
import uuid
from collections import deque
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain import BusinessRuleViolation, TenantIsolationViolation

_MODULE = "planning"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class PlanHorizon(str, Enum):
    LIFETIME = "lifetime"
    FIVE_YEAR = "5yr"
    ANNUAL = "annual"
    QUARTERLY = "quarterly"
    MONTHLY = "monthly"
    WEEKLY = "weekly"
    DAILY = "daily"
    HOURLY = "hourly"


HORIZON_ORDER: dict[PlanHorizon, int] = {
    PlanHorizon.LIFETIME: 0,
    PlanHorizon.FIVE_YEAR: 1,
    PlanHorizon.ANNUAL: 2,
    PlanHorizon.QUARTERLY: 3,
    PlanHorizon.MONTHLY: 4,
    PlanHorizon.WEEKLY: 5,
    PlanHorizon.DAILY: 6,
    PlanHorizon.HOURLY: 7,
}


class PlanAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: _new_id("pl-aud"))
    tenant_id: str
    entity_id: str
    action: str
    actor_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=_now_iso)


class PlanItem(BaseModel):
    """Backward-compatible hierarchical plan node."""

    plan_id: str
    goal: str
    status: str = "draft"
    tenant_id: str = "default"
    horizon: PlanHorizon = PlanHorizon.QUARTERLY
    parent_plan_id: str | None = None
    owner_id: str = "system"
    department_id: str | None = None
    budget_credits: float = 0.0
    allocated_credits: float = 0.0
    start_date: str | None = None
    end_date: str | None = None
    priority: int = Field(default=3, ge=1, le=5)
    qa_score: float | None = Field(default=None, ge=0.0, le=1.0)
    qa_risk_flag: bool = False
    revision: int = 1
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


class TaskNode(BaseModel):
    task_id: str
    tenant_id: str = "default"
    plan_id: str
    title: str
    owner_id: str = "unassigned"
    estimated_hours: float = Field(default=1.0, gt=0.0)
    estimated_credits: float = Field(default=0.0, ge=0.0)
    dependencies: list[str] = Field(default_factory=list)
    status: str = "pending"
    due_date: str | None = None
    qa_verdict: str | None = None
    created_at: str = Field(default_factory=_now_iso)


class ReplanRequest(BaseModel):
    tenant_id: str = "default"
    plan_id: str
    actor_id: str
    available_budget_credits: float = Field(ge=0.0)
    calendar_end_date: str | None = None
    blocked_dates: list[str] = Field(default_factory=list)
    reason: str


class ReplanResult(BaseModel):
    plan_id: str
    safe: bool
    new_revision: int
    total_estimated_credits: float
    available_budget_credits: float
    budget_overflow: float
    deferred_task_ids: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    execution_order: list[str] = Field(default_factory=list)


class QAFeedback(BaseModel):
    tenant_id: str = "default"
    plan_id: str
    reporter_id: str
    score: float = Field(ge=0.0, le=1.0)
    verdict: str
    summary: str
    escalate_upward: bool = True


def _fetch_any_tenant(record_kind: str, record_id: str) -> dict[str, Any] | None:
    row = pg_store.fetch_one(
        "SELECT payload FROM module_records WHERE module_name = %s AND record_kind = %s AND record_id = %s LIMIT 1",
        (_MODULE, record_kind, str(record_id)),
    )
    return dict(row["payload"]) if row else None


class PlanningRepository:
    """Thread-safe tenant-scoped multi-level planning & task DAG repository (PostgreSQL-backed)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, entity_label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(
                f"Cross-tenant access denied for {entity_label} (expected tenant={tenant_id})"
            )

    def _get_plan_raw(self, tenant_id: str, plan_id: str) -> PlanItem:
        data = pg_store.get_record(tenant_id, _MODULE, "plan", plan_id)
        if data is None:
            other = _fetch_any_tenant("plan", plan_id)
            if other is not None:
                self._assert_tenant(other.get("tenant_id", ""), tenant_id, plan_id)
            raise BusinessRuleViolation(f"Plan '{plan_id}' not found")
        return PlanItem.model_validate(data)

    def _get_task_raw(self, tenant_id: str, task_id: str) -> TaskNode | None:
        data = pg_store.get_record(tenant_id, _MODULE, "task", task_id)
        if data is not None:
            return TaskNode.model_validate(data)
        other = _fetch_any_tenant("task", task_id)
        if other is not None:
            self._assert_tenant(other.get("tenant_id", ""), tenant_id, task_id)
        return None

    def _list_plan_tasks(self, tenant_id: str, plan_id: str) -> dict[str, TaskNode]:
        rows = pg_store.list_records(tenant_id, _MODULE, "task")
        out: dict[str, TaskNode] = {}
        for r in rows:
            t = TaskNode.model_validate(r)
            if t.tenant_id == tenant_id and t.plan_id == plan_id:
                out[t.task_id] = t
        return out

    def _log(
        self,
        tenant_id: str,
        entity_id: str,
        action: str,
        actor_id: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        entry = PlanAuditEntry(
            tenant_id=tenant_id,
            entity_id=entity_id,
            action=action,
            actor_id=actor_id,
            details=details or {},
        )
        pg_store.upsert_record(tenant_id, _MODULE, "audit", entry.audit_id, entry.model_dump(mode="json"))

    def create_plan(self, item: PlanItem, actor_id: str = "system") -> PlanItem:
        with self._lock:
            if item.parent_plan_id is not None:
                parent_data = pg_store.get_record(item.tenant_id, _MODULE, "plan", item.parent_plan_id)
                if parent_data is None:
                    other = _fetch_any_tenant("plan", item.parent_plan_id)
                    if other is not None:
                        self._assert_tenant(other.get("tenant_id", ""), item.tenant_id, item.parent_plan_id)
                    raise BusinessRuleViolation(f"Parent plan '{item.parent_plan_id}' not found")
                parent = PlanItem.model_validate(parent_data)
                self._assert_tenant(parent.tenant_id, item.tenant_id, item.parent_plan_id)
                if HORIZON_ORDER[item.horizon] < HORIZON_ORDER[parent.horizon]:
                    raise BusinessRuleViolation(
                        f"Child horizon '{item.horizon.value}' cannot be broader than "
                        f"parent horizon '{parent.horizon.value}'"
                    )
            pg_store.upsert_record(item.tenant_id, _MODULE, "plan", item.plan_id, item.model_dump(mode="json"))
            self._log(
                item.tenant_id,
                item.plan_id,
                "plan_created",
                actor_id,
                {"horizon": item.horizon.value, "parent_plan_id": item.parent_plan_id},
            )
            return item.model_copy(deep=True)

    def get_plan(self, tenant_id: str, plan_id: str) -> PlanItem:
        with self._lock:
            return self._get_plan_raw(tenant_id, plan_id).model_copy(deep=True)

    def list_plans(
        self,
        tenant_id: str,
        horizon: PlanHorizon | None = None,
        status: str | None = None,
    ) -> list[PlanItem]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "plan")
            results = [
                p
                for p in (PlanItem.model_validate(r) for r in rows)
                if p.tenant_id == tenant_id
                and (horizon is None or p.horizon == horizon)
                and (status is None or p.status == status)
            ]
            results.sort(key=lambda p: (HORIZON_ORDER[p.horizon], p.priority, p.plan_id))
            return results

    def add_task(self, task: TaskNode, actor_id: str = "system") -> TaskNode:
        with self._lock:
            self._get_plan_raw(task.tenant_id, task.plan_id)

            for dep_id in task.dependencies:
                if dep_id == task.task_id:
                    raise BusinessRuleViolation(f"Task '{task.task_id}' cannot depend on itself")
                dep = self._get_task_raw(task.tenant_id, dep_id)
                if dep is None:
                    raise BusinessRuleViolation(f"Dependency task '{dep_id}' not found")
                self._assert_tenant(dep.tenant_id, task.tenant_id, dep_id)

            plan_tasks = self._list_plan_tasks(task.tenant_id, task.plan_id)
            plan_tasks[task.task_id] = task
            self._topological_sort_tasks(task.plan_id, plan_tasks)

            pg_store.upsert_record(task.tenant_id, _MODULE, "task", task.task_id, task.model_dump(mode="json"))
            self._log(
                task.tenant_id,
                task.task_id,
                "task_added",
                actor_id,
                {"plan_id": task.plan_id, "dependencies": task.dependencies},
            )
            return task.model_copy(deep=True)

    def _topological_sort_tasks(self, plan_id: str, plan_tasks: dict[str, TaskNode]) -> list[str]:
        indegree: dict[str, int] = {tid: 0 for tid in plan_tasks}
        adj: dict[str, list[str]] = {tid: [] for tid in plan_tasks}

        for tid, task in plan_tasks.items():
            for dep in task.dependencies:
                if dep in plan_tasks:
                    adj[dep].append(tid)
                    indegree[tid] += 1

        queue = deque(sorted(tid for tid, deg in indegree.items() if deg == 0))
        order: list[str] = []
        while queue:
            cur = queue.popleft()
            order.append(cur)
            for nxt in sorted(adj[cur]):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)

        if len(order) != len(plan_tasks):
            raise BusinessRuleViolation(
                f"Cycle detected in task DAG for plan '{plan_id}'"
            )
        return order

    def _topological_sort(self, tenant_id: str, plan_id: str) -> list[str]:
        plan_tasks = self._list_plan_tasks(tenant_id, plan_id)
        return self._topological_sort_tasks(plan_id, plan_tasks)

    def get_dag_order(self, tenant_id: str, plan_id: str) -> dict[str, Any]:
        with self._lock:
            self._get_plan_raw(tenant_id, plan_id)
            plan_tasks = self._list_plan_tasks(tenant_id, plan_id)
            order = self._topological_sort_tasks(plan_id, plan_tasks)
            total_hours = sum(plan_tasks[tid].estimated_hours for tid in order)
            total_credits = sum(plan_tasks[tid].estimated_credits for tid in order)
            finish_hours: dict[str, float] = {}
            for tid in order:
                task = plan_tasks[tid]
                dep_max = max(
                    (finish_hours[d] for d in task.dependencies if d in finish_hours),
                    default=0.0,
                )
                finish_hours[tid] = dep_max + task.estimated_hours
            critical_path_hours = max(finish_hours.values(), default=0.0)
            return {
                "plan_id": plan_id,
                "execution_order": order,
                "task_count": len(order),
                "total_estimated_hours": round(total_hours, 2),
                "critical_path_hours": round(critical_path_hours, 2),
                "total_estimated_credits": round(total_credits, 2),
            }

    def safe_replan(self, req: ReplanRequest) -> ReplanResult:
        with self._lock:
            plan = self._get_plan_raw(req.tenant_id, req.plan_id)
            plan_tasks = self._list_plan_tasks(req.tenant_id, req.plan_id)
            order = self._topological_sort_tasks(req.plan_id, plan_tasks)
            total_credits = sum(plan_tasks[tid].estimated_credits for tid in order)
            conflicts: list[str] = []
            deferred: list[str] = []
            running_credits = 0.0
            blocked_set = set(req.blocked_dates)

            for tid in order:
                task = plan_tasks[tid]
                if task.due_date and task.due_date in blocked_set:
                    conflicts.append(
                        f"Task '{tid}' due date '{task.due_date}' falls on blocked calendar date"
                    )
                    deferred.append(tid)
                if req.calendar_end_date and task.due_date and task.due_date > req.calendar_end_date:
                    conflicts.append(
                        f"Task '{tid}' due date '{task.due_date}' exceeds window '{req.calendar_end_date}'"
                    )
                    if tid not in deferred:
                        deferred.append(tid)
                if running_credits + task.estimated_credits > req.available_budget_credits:
                    conflicts.append(
                        f"Task '{tid}' exceeds budget ceiling ({running_credits + task.estimated_credits:.2f} > {req.available_budget_credits:.2f})"
                    )
                    if tid not in deferred:
                        deferred.append(tid)
                else:
                    running_credits += task.estimated_credits

            overflow = max(0.0, total_credits - req.available_budget_credits)
            safe = len(conflicts) == 0
            plan.revision += 1
            plan.status = "replanned" if safe else "needs_review"
            plan.allocated_credits = round(running_credits, 2)
            plan.updated_at = _now_iso()
            pg_store.upsert_record(plan.tenant_id, _MODULE, "plan", plan.plan_id, plan.model_dump(mode="json"))

            self._log(
                req.tenant_id,
                req.plan_id,
                "safe_replan",
                req.actor_id,
                {
                    "safe": safe,
                    "reason": req.reason,
                    "budget_overflow": round(overflow, 2),
                    "deferred_task_ids": deferred,
                },
            )
            return ReplanResult(
                plan_id=req.plan_id,
                safe=safe,
                new_revision=plan.revision,
                total_estimated_credits=round(total_credits, 2),
                available_budget_credits=round(req.available_budget_credits, 2),
                budget_overflow=round(overflow, 2),
                deferred_task_ids=deferred,
                conflicts=conflicts,
                execution_order=order,
            )

    def submit_qa_feedback(self, feedback: QAFeedback) -> list[str]:
        with self._lock:
            plan = self._get_plan_raw(feedback.tenant_id, feedback.plan_id)

            updated_ids: list[str] = []
            current: PlanItem | None = plan
            is_risk = feedback.verdict == "fail" or feedback.score < 0.7

            while current is not None:
                if current.plan_id == feedback.plan_id:
                    current.qa_score = feedback.score
                else:
                    prior = current.qa_score if current.qa_score is not None else feedback.score
                    current.qa_score = round((prior * 0.7) + (feedback.score * 0.3), 4)
                if is_risk:
                    current.qa_risk_flag = True
                current.updated_at = _now_iso()
                pg_store.upsert_record(current.tenant_id, _MODULE, "plan", current.plan_id, current.model_dump(mode="json"))
                updated_ids.append(current.plan_id)
                self._log(
                    feedback.tenant_id,
                    current.plan_id,
                    "qa_feedback_received",
                    feedback.reporter_id,
                    {
                        "source_plan_id": feedback.plan_id,
                        "score": feedback.score,
                        "verdict": feedback.verdict,
                        "summary": feedback.summary,
                    },
                )
                if not feedback.escalate_upward or current.parent_plan_id is None:
                    break
                parent_data = pg_store.get_record(feedback.tenant_id, _MODULE, "plan", current.parent_plan_id)
                if parent_data is None:
                    break
                parent = PlanItem.model_validate(parent_data)
                if parent.tenant_id != feedback.tenant_id:
                    break
                current = parent

            return updated_ids

    def list_audit(self, tenant_id: str, entity_id: str | None = None) -> list[PlanAuditEntry]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "audit")
            return [
                a
                for a in (PlanAuditEntry.model_validate(r) for r in rows)
                if a.tenant_id == tenant_id and (entity_id is None or a.entity_id == entity_id)
            ]


_default_repo = PlanningRepository()


def get_planning_repo() -> PlanningRepository:
    return _default_repo
