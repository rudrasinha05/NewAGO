"""Execution router wiring multi-project orchestration, Prototype+Integration pipeline, and PM handover (PROJ-001..017)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ago.projects import ProjectOrchestrator

router = APIRouter(prefix="/projects", tags=["projects"])

_orchestrator = ProjectOrchestrator()


def get_project_orchestrator() -> ProjectOrchestrator:
    """Return the process-scoped ProjectOrchestrator singleton."""
    return _orchestrator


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


@router.get("")
def list_projects(tenant_id: Optional[str] = None) -> list[dict[str, Any]]:
    """List orchestrated projects."""
    return [p.model_dump(mode="json") for p in _orchestrator.list_projects(tenant_id=tenant_id)]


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
    return project.model_dump(mode="json")


@router.get("/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    """Retrieve a project record by ID."""
    try:
        return _orchestrator.get_project(project_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc


@router.post("/{project_id}/approve-plan")
def approve_module_plan(project_id: str, req: FounderActionRequest | None = None) -> dict[str, Any]:
    """Record explicit Founder approval of the project's architecture & module plan."""
    payload = req or FounderActionRequest()
    try:
        return _orchestrator.approve_module_plan(project_id, founder_id=payload.founder_id).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{project_id}/step")
def advance_next_safe_step(project_id: str) -> dict[str, Any]:
    """Execute one governed, idempotent step on the project."""
    try:
        result = _orchestrator.next_safe_step(project_id)
        data = asdict(result)
        data["project_status"] = result.project_status.value
        data["current_stage"] = result.current_stage.value
        data["current_phase"] = result.current_phase.value
        return data
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{project_id}/advance")
def advance_until_founder_needed(project_id: str, req: AdvanceRequest | None = None) -> list[dict[str, Any]]:
    """Advance a project within bounded step and <=24h wall-clock limits until Founder input is needed."""
    payload = req or AdvanceRequest()
    try:
        results = _orchestrator.advance_until_founder_needed(
            project_id,
            max_steps=payload.max_steps,
            max_hours=payload.max_hours,
        )
        out: list[dict[str, Any]] = []
        for result in results:
            data = asdict(result)
            data["project_status"] = result.project_status.value
            data["current_stage"] = result.current_stage.value
            data["current_phase"] = result.current_phase.value
            out.append(data)
        return out
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{project_id}/recover")
def recover_interrupted_work(project_id: str) -> dict[str, Any]:
    """Recover interrupted project work cleanly from persisted state."""
    try:
        return _orchestrator.recover_interrupted_work(project_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc


@router.post("/{project_id}/pm-handover")
def trigger_pm_handover(project_id: str, req: PMHandoverRequest | None = None) -> dict[str, Any]:
    """Trigger dynamic PM handover preserving project continuity."""
    payload = req or PMHandoverRequest()
    try:
        return _orchestrator.trigger_automatic_pm_handover(project_id, reason=payload.reason).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Project {project_id!r} not found.") from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{project_id}/board-override")
def override_board_veto(project_id: str, req: BoardOverrideRequest) -> dict[str, Any]:
    """Record explicit Founder override of a board veto with mandatory rationale."""
    try:
        return _orchestrator.override_board_veto_by_founder(
            project_id,
            req.review_id,
            founder_id=req.founder_id,
            reason=req.reason,
        ).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


__all__ = ["get_project_orchestrator", "router"]
