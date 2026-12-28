"""Workforce Manager Router (MGR-001..004)."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ago.modules.workforce_manager import (
    MODEL_CATALOG,
    EmployeeRecord,
    WorkforceManager,
)

router = APIRouter(prefix="/workforce", tags=["workforce_manager"])
manager = WorkforceManager()


class ScoreRequest(BaseModel):
    required_role: Optional[str] = None
    required_skills: List[str] = Field(default_factory=list)
    tenant_id: Optional[str] = None


class AutoAssignRequest(BaseModel):
    tenant_id: str = "default"
    task_id: str
    task_type: str
    required_role: Optional[str] = None
    required_skills: List[str] = Field(default_factory=list)
    project_id: Optional[str] = None
    actor_role: str = "Manager"
    founder_override_employee_id: Optional[str] = None
    override_reason: Optional[str] = None
    estimated_short: bool = False


class DirectAssignRequest(BaseModel):
    employee_id: str
    task_id: str
    actor_role: str = "Manager"


class RouteModelRequest(BaseModel):
    task_type: str
    monthly_budget_remaining: float
    estimated_short: bool = False


class ExecutionOutcomeRequest(BaseModel):
    employee_id: str
    task_id: str
    project_id: Optional[str] = None
    model_used: Optional[str] = None
    skills_used: List[str] = Field(default_factory=list)
    qa_passed: bool
    credits_spent: float = 0.0
    duration_seconds: float = 0.0
    detail: str = ""


class UpdateFounderAssistantRequest(BaseModel):
    actor_role: str
    name: Optional[str] = None
    assigned_model: Optional[str] = None


@router.get("/employees")
def list_employees():
    return manager.employees


@router.post("/employees")
def add_employee(employee: EmployeeRecord):
    return manager.add_employee(employee)


@router.get("/models")
def list_models():
    return {"models": MODEL_CATALOG}


@router.post("/route-model")
def route_model(req: RouteModelRequest):
    return manager.route_model(**req.model_dump())


@router.post("/score")
def score_candidates(req: ScoreRequest):
    return {"candidates": manager.score_candidates(**req.model_dump())}


@router.post("/assign")
def assign_task(req: DirectAssignRequest):
    ok = manager.assign_task(req.employee_id, req.task_id, actor_role=req.actor_role)
    return {"assigned": ok, "employee_id": req.employee_id, "task_id": req.task_id}


@router.post("/assign/auto")
def auto_assign(req: AutoAssignRequest):
    return manager.auto_assign_task(**req.model_dump())


@router.post("/outcomes")
def record_outcome(req: ExecutionOutcomeRequest):
    return manager.record_execution_outcome(**req.model_dump())


@router.get("/employees/{employee_id}/history")
def get_history(employee_id: str):
    return {"employee_id": employee_id, "history": manager.get_employee_history(employee_id)}


@router.patch("/founder-assistant")
def update_founder_assistant(req: UpdateFounderAssistantRequest):
    return manager.update_founder_assistant(**req.model_dump())
