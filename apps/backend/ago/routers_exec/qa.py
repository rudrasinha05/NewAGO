"""Execution router wiring isolated Docker QA sandbox, independent AI QA, and acceptance gates (QA-001..009, ACC-97)."""

from __future__ import annotations

import uuid
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.qa import (
    DockerSandboxRunner,
    IndependentAIQAReviewer,
    ProductAcceptanceEvaluator,
    QAIndependenceViolationError,
    SourceOnlyRepairCoordinator,
    StagedFileSpec,
    TestRewriteForbiddenError,
)

router = APIRouter(prefix="/qa", tags=["qa"])

_MODULE = "qa"
_DEFAULT_TENANT = "default-tenant"
_sandbox_runner = DockerSandboxRunner()
_ai_reviewer = IndependentAIQAReviewer()
_acceptance_evaluator = ProductAcceptanceEvaluator()
_repair_coordinator = SourceOnlyRepairCoordinator(_sandbox_runner)


class SandboxRunRequest(BaseModel):
    project_id: str
    files: list[StagedFileSpec]
    tenant_id: str = "default-tenant"
    stage_name: str = "implementation"
    module_id: Optional[str] = None
    attempt_number: int = 1
    test_argv: Optional[list[str]] = None
    sensitive_literals: list[str] = Field(default_factory=list)


class IndependentReviewRequest(BaseModel):
    tenant_id: str = "default-tenant"
    project_id: str
    stage_name: str
    module_id: Optional[str] = None
    attempt_number: int = 1
    author_employee_id: str
    pm_employee_id: str
    reviewer_employee_id: str
    artifact_summary: str
    requires_executed_tests: bool = True
    sandbox_run_id: Optional[str] = None


class FounderReleaseDecisionRequest(BaseModel):
    founder_id: str = "founder-01"
    approved: bool


@router.get("/sandbox/status")
def sandbox_status() -> dict[str, Any]:
    """Check whether Docker is available for isolated QA sandbox execution."""
    available, detail = _sandbox_runner.check_docker_available()
    return {"docker_available": available, "detail": detail}


@router.get("/sandbox/runs")
def list_sandbox_runs(project_id: Optional[str] = None) -> list[dict[str, Any]]:
    """List recorded isolated Docker sandbox execution receipts from PostgreSQL."""
    rows = pg_store.list_all_tenant_records(_MODULE, "sandbox_run")
    if project_id:
        return [r for r in rows if str(r.get("project_id") or "") == project_id]
    return rows


@router.post("/sandbox/run")
def run_sandbox_tests(req: SandboxRunRequest) -> dict[str, Any]:
    """Execute candidate files in the isolated non-root, network-disabled Docker sandbox."""
    try:
        receipt = _sandbox_runner.run_candidate_tests(
            project_id=req.project_id,
            files=req.files,
            tenant_id=req.tenant_id,
            stage_name=req.stage_name,
            module_id=req.module_id,
            attempt_number=req.attempt_number,
            test_argv=req.test_argv,
            sensitive_literals=req.sensitive_literals,
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    data = receipt.model_dump(mode="json")
    run_id = str(data.get("run_id") or f"run-{uuid.uuid4().hex[:12]}")
    pg_store.upsert_record(req.tenant_id, _MODULE, "sandbox_run", run_id, data)
    return data


@router.get("/reviews")
def list_qa_reviews(project_id: Optional[str] = None) -> list[dict[str, Any]]:
    """List independent AI QA stage review receipts from PostgreSQL."""
    rows = pg_store.list_all_tenant_records(_MODULE, "review")
    if project_id:
        return [r for r in rows if str(r.get("project_id") or "") == project_id]
    return rows


@router.post("/reviews")
def run_independent_qa_review(req: IndependentReviewRequest) -> dict[str, Any]:
    """Execute an independent AI QA review enforcing author != reviewer separation."""
    sandbox_receipt = _sandbox_runner.get_run(req.sandbox_run_id) if req.sandbox_run_id else None
    try:
        receipt = _ai_reviewer.review_stage(
            tenant_id=req.tenant_id,
            project_id=req.project_id,
            stage_name=req.stage_name,
            module_id=req.module_id,
            attempt_number=req.attempt_number,
            author_employee_id=req.author_employee_id,
            pm_employee_id=req.pm_employee_id,
            reviewer_employee_id=req.reviewer_employee_id,
            artifact_summary=req.artifact_summary,
            requires_executed_tests=req.requires_executed_tests,
            sandbox_receipt=sandbox_receipt,
        )
    except (QAIndependenceViolationError, TestRewriteForbiddenError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    data = receipt.model_dump(mode="json")
    review_id = str(data.get("review_id") or data.get("receipt_id") or f"rev-{uuid.uuid4().hex[:12]}")
    pg_store.upsert_record(req.tenant_id, _MODULE, "review", review_id, data)
    return data


@router.get("/acceptances")
def list_acceptances(project_id: Optional[str] = None) -> list[dict[str, Any]]:
    """List final product acceptance receipts from PostgreSQL."""
    rows = pg_store.list_all_tenant_records(_MODULE, "acceptance")
    if project_id:
        return [r for r in rows if str(r.get("project_id") or "") == project_id]
    return rows


@router.post("/acceptances/{acceptance_id}/decision")
def record_founder_release_decision(acceptance_id: str, req: FounderReleaseDecisionRequest) -> dict[str, Any]:
    """Record explicit Founder approval or rejection for a final product acceptance receipt."""
    try:
        receipt = _acceptance_evaluator.record_founder_release_decision(
            acceptance_id,
            founder_id=req.founder_id,
            approved=req.approved,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    data = receipt.model_dump(mode="json")
    tenant_id = str(data.get("tenant_id") or _DEFAULT_TENANT)
    pg_store.upsert_record(tenant_id, _MODULE, "acceptance", acceptance_id, data)
    return data


@router.get("/repairs")
def list_repairs(project_id: Optional[str] = None) -> list[dict[str, Any]]:
    """List source-only repair attempt receipts from PostgreSQL."""
    rows = pg_store.list_all_tenant_records(_MODULE, "repair")
    if project_id:
        return [r for r in rows if str(r.get("project_id") or "") == project_id]
    return rows


__all__ = ["router"]
