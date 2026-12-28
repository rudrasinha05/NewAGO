"""S26/ACC-26 Evolution Router."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from ago.modules.evolution import (
    EvolutionObservation,
    ExperimentRun,
    PolicyProposal,
    get_evolution_repo,
)

router = APIRouter(prefix="/evolution", tags=["evolution"])


class ExperimentPayload(BaseModel):
    tenant_id: str = "default"
    metric_name: str
    baseline_value: float
    candidate_value: float
    sample_size: int = Field(default=1, ge=1)
    higher_is_better: bool = True


class ReviewPayload(BaseModel):
    tenant_id: str = "default"
    reviewer_id: str
    decision: Literal["approve", "reject", "rollback"]
    note: str = ""


@router.get("/status")
def evolution_status(tenant_id: str = Query(default="default")) -> dict[str, Any]:
    return get_evolution_repo().status_summary(tenant_id)


@router.post("/observations")
def record_observation(obs: EvolutionObservation) -> EvolutionObservation:
    return get_evolution_repo().record_observation(obs)


@router.post("/proposals")
def create_proposal(prop: PolicyProposal) -> PolicyProposal:
    return get_evolution_repo().create_proposal(prop)


@router.get("/proposals")
def list_proposals(tenant_id: str = Query(default="default")) -> list[PolicyProposal]:
    return get_evolution_repo().list_proposals(tenant_id)


@router.post("/proposals/{proposal_id}/experiments")
def record_experiment(proposal_id: str, payload: ExperimentPayload) -> ExperimentRun:
    return get_evolution_repo().record_experiment(
        tenant_id=payload.tenant_id,
        proposal_id=proposal_id,
        metric_name=payload.metric_name,
        baseline_value=payload.baseline_value,
        candidate_value=payload.candidate_value,
        sample_size=payload.sample_size,
        higher_is_better=payload.higher_is_better,
    )


@router.post("/proposals/{proposal_id}/review")
def review_proposal(proposal_id: str, payload: ReviewPayload) -> PolicyProposal:
    return get_evolution_repo().review_proposal(
        tenant_id=payload.tenant_id,
        proposal_id=proposal_id,
        reviewer_id=payload.reviewer_id,
        decision=payload.decision,
        note=payload.note,
    )
