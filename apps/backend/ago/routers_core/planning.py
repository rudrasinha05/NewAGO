"""S23 Planning Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from ago.modules.planning import (
    PlanHorizon,
    PlanItem,
    QAFeedback,
    ReplanRequest,
    TaskNode,
    get_planning_repo,
)

router = APIRouter(prefix="/planning", tags=["planning"])


class CreateTaskRequest(TaskNode):
    actor_id: str = "system"


@router.post("/items")
def create_plan(item: PlanItem) -> PlanItem:
    return get_planning_repo().create_plan(item, actor_id=item.owner_id)


@router.get("/items")
def list_plans(
    tenant_id: str = Query(default="default"),
    horizon: PlanHorizon | None = Query(default=None),
    status: str | None = Query(default=None),
) -> list[PlanItem]:
    return get_planning_repo().list_plans(tenant_id, horizon=horizon, status=status)


@router.get("/items/{plan_id}")
def get_plan(plan_id: str, tenant_id: str = Query(default="default")) -> PlanItem:
    return get_planning_repo().get_plan(tenant_id, plan_id)


@router.post("/tasks")
def add_task(req: CreateTaskRequest) -> TaskNode:
    task = TaskNode(**req.model_dump(exclude={"actor_id"}))
    return get_planning_repo().add_task(task, actor_id=req.actor_id)


@router.get("/items/{plan_id}/dag")
def get_plan_dag(plan_id: str, tenant_id: str = Query(default="default")) -> dict[str, Any]:
    return get_planning_repo().get_dag_order(tenant_id, plan_id)


@router.post("/replan")
def safe_replan(req: ReplanRequest) -> dict[str, Any]:
    return get_planning_repo().safe_replan(req).model_dump()


@router.post("/qa-feedback")
def submit_qa_feedback(feedback: QAFeedback) -> dict[str, Any]:
    propagated = get_planning_repo().submit_qa_feedback(feedback)
    return {"updated_plan_ids": propagated, "count": len(propagated)}


@router.get("/audit")
def list_audit(
    tenant_id: str = Query(default="default"),
    entity_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return [e.model_dump() for e in get_planning_repo().list_audit(tenant_id, entity_id)]
