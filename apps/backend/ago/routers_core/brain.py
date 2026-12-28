"""Brain Router (S19/ACC-19 Meta Brain, S20 DNA Inheritance, A29.08 Constitution > DNA)."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ago.modules.brain import (
    BrainService,
    ConstitutionRule,
    check_precedence,
    enforce_constitution_over_dna,
)

router = APIRouter(prefix="/brain", tags=["brain"])
service = BrainService()


class UpsertDnaRequest(BaseModel):
    tenant_id: str = "default"
    scope: Literal["organization", "department", "project", "employee"]
    scope_id: str
    policies: Dict[str, Any] = Field(default_factory=dict)
    guidelines: List[str] = Field(default_factory=list)
    parent_dna_id: Optional[str] = None
    law_ids_targeted: List[str] = Field(default_factory=list)
    actor_id: str = "Founder"


class ObservationRequest(BaseModel):
    tenant_id: str = "default"
    source_brain: Literal["company_brain", "meta_brain"]
    domain: str
    summary: str
    baseline_metrics: Dict[str, float] = Field(default_factory=dict)


class RecommendationRequest(BaseModel):
    tenant_id: str = "default"
    observation_id: str
    proposed_change: str
    rationale: str
    target_policy_key: Optional[str] = None
    target_policy_value: Any = None


class EvaluateRecommendationRequest(BaseModel):
    tenant_id: str = "default"
    after_metrics: Dict[str, float] = Field(default_factory=dict)
    higher_is_better: bool = True


class PolicyCheckRequest(BaseModel):
    policies: Dict[str, Any] = Field(default_factory=dict)
    law_ids_targeted: List[str] = Field(default_factory=list)


@router.post("/precedence")
def test_precedence(rule: ConstitutionRule):
    valid = check_precedence(rule, "dna_guideline")
    return {"constitution_precedence": valid}


@router.post("/precedence/enforce")
def enforce_precedence(req: PolicyCheckRequest):
    enforce_constitution_over_dna(req.policies, law_ids_targeted=req.law_ids_targeted)
    return {"valid": True, "precedence": "constitution_above_dna"}


@router.get("/constitution/laws")
def list_laws():
    return {"laws": service.list_constitution_laws()}


@router.post("/dna")
def upsert_dna(req: UpsertDnaRequest):
    return {"dna": service.upsert_dna(**req.model_dump())}


@router.get("/dna")
def list_dna(tenant_id: str = "default"):
    return {"profiles": service.repo.list_dna(tenant_id)}


@router.get("/dna/{dna_id}/effective")
def resolve_effective_dna(dna_id: str, tenant_id: str = "default"):
    return service.resolve_effective_dna(tenant_id=tenant_id, dna_id=dna_id)


@router.post("/observations")
def record_observation(req: ObservationRequest):
    return {"observation": service.record_observation(**req.model_dump())}


@router.get("/observations")
def list_observations(tenant_id: str = "default"):
    return {"observations": service.repo.list_observations(tenant_id)}


@router.post("/recommendations")
def create_recommendation(req: RecommendationRequest):
    return {"recommendation": service.create_recommendation(**req.model_dump())}


@router.post("/recommendations/{recommendation_id}/evaluate")
def evaluate_recommendation(recommendation_id: str, req: EvaluateRecommendationRequest):
    return {
        "recommendation": service.evaluate_recommendation(
            recommendation_id=recommendation_id,
            **req.model_dump(),
        )
    }


@router.get("/recommendations")
def list_recommendations(tenant_id: str = "default"):
    return {"recommendations": service.repo.list_recommendations(tenant_id)}


@router.get("/audit")
def list_brain_audit(tenant_id: str = "default"):
    return {"audit": service.repo.list_audit(tenant_id)}
