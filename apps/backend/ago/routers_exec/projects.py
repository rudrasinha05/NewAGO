"""Execution router wiring multi-project orchestration, Prototype+Integration pipeline, and PM handover (PROJ-001..017)."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.projects import ProjectOrchestrator

router = APIRouter(prefix="/projects", tags=["projects"])

_MODULE = "projects"
_orchestrator = ProjectOrchestrator()


def get_project_orchestrator() -> ProjectOrchestrator:
    """Return the process-scoped ProjectOrchestrator singleton."""
    return _orchestrator


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _persist_project(data: dict[str, Any]) -> dict[str, Any]:
    tenant_id = str(data.get("tenant_id") or "default-tenant")
    project_id = str(data.get("project_id") or data.get("id") or "")
    if project_id:
        pg_store.upsert_record(tenant_id, _MODULE, "project", project_id, data)
    return data


def _persist_step(project_data: dict[str, Any], step_data: dict[str, Any]) -> None:
    tenant_id = str(project_data.get("tenant_id") or "default-tenant")
    project_id = str(project_data.get("project_id") or project_data.get("id") or "")
    step_id = f"{project_id}:{step_data.get('step_number', uuid.uuid4().hex[:8])}:{uuid.uuid4().hex[:6]}"
    payload = {**step_data, "project_id": project_id, "tenant_id": tenant_id, "recorded_at": _now_iso()}
    pg_store.upsert_record(tenant_id, _MODULE, "step", step_id, payload)


def _find_project_in_pg(project_id: str) -> dict[str, Any] | None:
    for row in pg_store.list_all_tenant_records(_MODULE, "project"):
        if str(row.get("project_id") or row.get("id") or "") == project_id:
            return row
    return None


def _ensure_project_loaded(project_id: str) -> None:
    try:
        _orchestrator.get_project(project_id)
        return
    except KeyError:
        pass
    data = _find_project_in_pg(project_id)
    if data is not None:
        from ago.projects.models import ProjectRecord

        try:
            _orchestrator.import_project(ProjectRecord.model_validate(data))
        except Exception:
            pass


def _find_task_in_pg(task_id: str, tenant_id: Optional[str] = None) -> dict[str, Any] | None:
    if tenant_id:
        rec = pg_store.get_record(tenant_id, _MODULE, "task", task_id)
        if rec is not None:
            return rec
    for row in pg_store.list_all_tenant_records(_MODULE, "task"):
        if str(row.get("task_id") or row.get("id") or "") == task_id:
            return row
    return None


class IntakeBriefRequest(BaseModel):
    title: str
    brief: str
    tenant_id: str = "default-tenant"
    founder_id: str = "founder-01"
    virtual_credit_budget: float = 1000.0


class FounderActionRequest(BaseModel):
    founder_id: str = "founder-01"


class AdvanceRequest(BaseModel):
    max_steps: int = Field(default=30, ge=1, le=500)
    max_hours: float = Field(default=24.0, gt=0.0, le=24.0)


class PMHandoverRequest(BaseModel):
    reason: str = "Active PM unavailable"


class BoardOverrideRequest(BaseModel):
    review_id: str
    founder_id: str = "founder-01"
    reason: str


class CreateTaskRequest(BaseModel):
    tenant_id: str = "default-tenant"
    project_id: str
    project_title: str = ""
    employee_id: str = ""
    title: str
    status: str = "queued"


@router.get("/tasks")
def list_tasks(tenant_id: Optional[str] = None) -> list[dict[str, Any]]:
    """List persisted project tasks from PostgreSQL."""
    if tenant_id:
        return pg_store.list_records(tenant_id, _MODULE, "task")
    return pg_store.list_all_tenant_records(_MODULE, "task")


@router.post("/tasks")
def create_task(req: CreateTaskRequest) -> dict[str, Any]:
    """Create a real project task persisted in PostgreSQL with status='queued'."""
    now = _now_iso()
    task_id = f"task-{uuid.uuid4().hex[:12]}"
    task: dict[str, Any] = {
        "task_id": task_id,
        "id": task_id,
        "tenant_id": req.tenant_id,
        "project_id": req.project_id,
        "project_title": req.project_title,
        "employee_id": req.employee_id,
        "title": req.title,
        "status": "queued",
        "created_at": now,
        "updated_at": now,
        "started_at": None,
        "completed_at": None,
    }
    pg_store.upsert_record(req.tenant_id, _MODULE, "task", task_id, task)
    return task


@router.post("/tasks/{task_id}/start")
def start_task(task_id: str, tenant_id: Optional[str] = None) -> dict[str, Any]:
    """Transition a persisted task to status='running' in PostgreSQL."""
    task = _find_task_in_pg(task_id, tenant_id=tenant_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id!r} not found.")
    now = _now_iso()
    task["status"] = "running"
    task["started_at"] = now
    task["updated_at"] = now
    pg_store.upsert_record(str(task.get("tenant_id") or "default-tenant"), _MODULE, "task", task_id, task)
    return task


@router.post("/tasks/{task_id}/complete")
def complete_task(task_id: str, tenant_id: Optional[str] = None) -> dict[str, Any]:
    """Transition a persisted task to status='completed' in PostgreSQL."""
    task = _find_task_in_pg(task_id, tenant_id=tenant_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id!r} not found.")
    now = _now_iso()
    task["status"] = "completed"
    task["completed_at"] = now
    task["updated_at"] = now
    pg_store.upsert_record(str(task.get("tenant_id") or "default-tenant"), _MODULE, "task", task_id, task)
    return task


@router.get("")
def list_projects(tenant_id: Optional[str] = None) -> list[dict[str, Any]]:
    """List orchestrated projects from PostgreSQL."""
    if tenant_id:
        return pg_store.list_records(tenant_id, _MODULE, "project")
    return pg_store.list_all_tenant_records(_MODULE, "project")


@router.post("/intake")
def intake_founder_brief(req: IntakeBriefRequest) -> dict[str, Any]:
    """Create a new governed project from a Founder brief."""
    try:
        project = _orchestrator.intake_founder_brief(
            title=req.title,
            brief=req.brief,
            tenant_id=req.tenant_id,
            founder_id=req.founder_id,
            virtual_credit_budget=req.virtual_credit_budget,
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _persist_project(project.model_dump(mode="json"))


@router.get("/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    """Retrieve a project record by ID from PostgreSQL."""
    data = _find_project_in_pg(project_id)
    if data is not None:
        return data
    try:
        return _persist_project(_orchestrator.get_project(project_id).model_dump(mode="json"))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc


@router.post("/{project_id}/approve-plan")
def approve_module_plan(project_id: str, req: FounderActionRequest | None = None) -> dict[str, Any]:
    """Record explicit Founder approval of the project's architecture & module plan."""
    payload = req or FounderActionRequest()
    _ensure_project_loaded(project_id)
    try:
        project = _orchestrator.approve_module_plan(project_id, founder_id=payload.founder_id)
        return _persist_project(project.model_dump(mode="json"))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{project_id}/step")
def advance_next_safe_step(project_id: str) -> dict[str, Any]:
    """Execute one governed, idempotent step on the project."""
    _ensure_project_loaded(project_id)
    try:
        result = _orchestrator.next_safe_step(project_id)
        data = asdict(result)
        data["project_status"] = result.project_status.value
        data["current_stage"] = result.current_stage.value
        data["current_phase"] = result.current_phase.value
        proj_data = _persist_project(_orchestrator.get_project(project_id).model_dump(mode="json"))
        _persist_step(proj_data, data)
        return data
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{project_id}/advance")
def advance_until_founder_needed(project_id: str, req: AdvanceRequest | None = None) -> list[dict[str, Any]]:
    """Advance a project within bounded step and <=24h wall-clock limits until Founder input is needed."""
    payload = req or AdvanceRequest()
    _ensure_project_loaded(project_id)
    try:
        results = _orchestrator.advance_until_founder_needed(
            project_id,
            max_steps=payload.max_steps,
            max_hours=payload.max_hours,
        )
        proj_data = _persist_project(_orchestrator.get_project(project_id).model_dump(mode="json"))
        out: list[dict[str, Any]] = []
        for result in results:
            data = asdict(result)
            data["project_status"] = result.project_status.value
            data["current_stage"] = result.current_stage.value
            data["current_phase"] = result.current_phase.value
            _persist_step(proj_data, data)
            out.append(data)
        return out
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{project_id}/recover")
def recover_interrupted_work(project_id: str) -> dict[str, Any]:
    """Recover interrupted project work cleanly from persisted state."""
    _ensure_project_loaded(project_id)
    try:
        recovery = _orchestrator.recover_interrupted_work(project_id)
        _persist_project(_orchestrator.get_project(project_id).model_dump(mode="json"))
        return recovery
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc


@router.post("/{project_id}/pm-handover")
def trigger_pm_handover(project_id: str, req: PMHandoverRequest | None = None) -> dict[str, Any]:
    """Trigger dynamic PM handover preserving project continuity."""
    payload = req or PMHandoverRequest()
    _ensure_project_loaded(project_id)
    try:
        project = _orchestrator.trigger_automatic_pm_handover(project_id, reason=payload.reason)
        return _persist_project(project.model_dump(mode="json"))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{project_id}/board-override")
def override_board_veto(project_id: str, req: BoardOverrideRequest) -> dict[str, Any]:
    """Record explicit Founder override of a board veto with mandatory rationale."""
    _ensure_project_loaded(project_id)
    try:
        project = _orchestrator.override_board_veto_by_founder(
            project_id,
            req.review_id,
            founder_id=req.founder_id,
            reason=req.reason,
        )
        return _persist_project(project.model_dump(mode="json"))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


__all__ = ["get_project_orchestrator", "router"]
