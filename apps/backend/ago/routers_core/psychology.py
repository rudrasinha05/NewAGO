"""S32 Psychology Router."""

from __future__ import annotations

from fastapi import APIRouter, Query
from pydantic import BaseModel

from ago.modules.psychology import (
    AgentState,
    BehavioralSignal,
    ChangeAction,
    DriftLogEntry,
    HumanReviewGate,
    get_psychology_repo,
)

router = APIRouter(prefix="/psychology", tags=["psychology"])


class GateRequestPayload(BaseModel):
    tenant_id: str = "default"
    agent_id: str
    action_type: ChangeAction
    proposed_detail: str


class GateDecisionPayload(BaseModel):
    tenant_id: str = "default"
    reviewer_id: str
    approve: bool
    is_human: bool = True
    note: str = ""


class AppealPayload(BaseModel):
    tenant_id: str = "default"
    appeal_reason: str


@router.get("/agent/{agent_id}")
def get_agent_state(
    agent_id: str, tenant_id: str = Query(default="default")
) -> AgentState:
    return get_psychology_repo().get_or_create_state(tenant_id, agent_id)


@router.post("/signals")
def record_signal(signal: BehavioralSignal) -> dict:
    sig, state = get_psychology_repo().record_signal(signal)
    return {"signal": sig.model_dump(), "state": state.model_dump()}


@router.get("/drift")
def list_drift(
    tenant_id: str = Query(default="default"),
    agent_id: str | None = Query(default=None),
) -> list[DriftLogEntry]:
    return get_psychology_repo().list_drift(tenant_id, agent_id=agent_id)


@router.post("/gates")
def request_gate(payload: GateRequestPayload) -> HumanReviewGate:
    return get_psychology_repo().request_human_gate(
        tenant_id=payload.tenant_id,
        agent_id=payload.agent_id,
        action_type=payload.action_type,
        proposed_detail=payload.proposed_detail,
    )


@router.get("/gates")
def list_gates(
    tenant_id: str = Query(default="default"),
    status: str | None = Query(default=None),
) -> list[HumanReviewGate]:
    return get_psychology_repo().list_gates(tenant_id, status=status)


@router.post("/gates/{gate_id}/decide")
def decide_gate(gate_id: str, payload: GateDecisionPayload) -> HumanReviewGate:
    return get_psychology_repo().decide_gate(
        tenant_id=payload.tenant_id,
        gate_id=gate_id,
        reviewer_id=payload.reviewer_id,
        approve=payload.approve,
        is_human=payload.is_human,
        note=payload.note,
    )


@router.post("/gates/{gate_id}/appeal")
def appeal_gate(gate_id: str, payload: AppealPayload) -> HumanReviewGate:
    return get_psychology_repo().file_appeal(
        tenant_id=payload.tenant_id,
        gate_id=gate_id,
        appeal_reason=payload.appeal_reason,
    )
