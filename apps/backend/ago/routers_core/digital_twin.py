"""S27 Digital Twin Router."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ago.modules.digital_twin import (
    EvidenceSnapshot,
    SimulationResult,
    SimulationScenario,
    get_digital_twin_repo,
)

router = APIRouter(prefix="/digital-twin", tags=["digital_twin"])


class AuthorizePayload(BaseModel):
    tenant_id: str = "default"
    human_actor_id: str
    approve: bool


@router.post("/snapshots")
def create_snapshot(snapshot: EvidenceSnapshot) -> EvidenceSnapshot:
    return get_digital_twin_repo().create_snapshot(snapshot)


@router.get("/snapshots")
def list_snapshots(tenant_id: str = Query(default="default")) -> list[EvidenceSnapshot]:
    return get_digital_twin_repo().list_snapshots(tenant_id)


@router.post("/simulate")
def simulate(scenario: SimulationScenario) -> dict[str, Any]:
    result = get_digital_twin_repo().simulate(scenario)
    return {"result": "success", "scenario": scenario.model_dump(), "simulation": result.model_dump()}


@router.get("/results")
def list_results(tenant_id: str = Query(default="default")) -> list[SimulationResult]:
    return get_digital_twin_repo().list_results(tenant_id)


@router.post("/results/{result_id}/authorize")
def authorize_result(result_id: str, payload: AuthorizePayload) -> SimulationResult:
    return get_digital_twin_repo().authorize_result(
        tenant_id=payload.tenant_id,
        result_id=result_id,
        human_actor_id=payload.human_actor_id,
        approve=payload.approve,
    )
