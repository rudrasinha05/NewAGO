"""Org OS Router (ORG-001..016)."""

from __future__ import annotations

from typing import List, Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ago.modules.org_os import (
    BoardDebateSession,
    BoardVote,
    OrgNode,
    OrgOsService,
    evaluate_board_consensus,
)

router = APIRouter(prefix="/org-os", tags=["org_os"])
service = OrgOsService()


class DesignationProposalRequest(BaseModel):
    tenant_id: str = "default"
    target_node_id: str
    proposed_designation: str
    proposed_role: Optional[str] = None
    proposed_by: str
    justification: str


class DesignationDecisionRequest(BaseModel):
    tenant_id: str = "default"
    actor_role: str
    decision: Literal["approve", "deny"]
    reason: str


class ResubmitDebateRequest(BaseModel):
    tenant_id: str = "default"
    revised_summary: str
    votes: List[BoardVote] = Field(default_factory=list)
    ceo_approved: bool = False
    cto_approved: bool = False


class OverrideDebateRequest(BaseModel):
    tenant_id: str = "default"
    actor_role: str
    reason: str


class IssueCharterRequest(BaseModel):
    tenant_id: str = "default"
    actor_role: str
    ceo_node_id: str
    duration_hours: int
    budget_cap_credits: float
    allowed_scopes: List[str] = Field(default_factory=list)


class RevokeCharterRequest(BaseModel):
    tenant_id: str = "default"
    actor_role: str
    reason: str


class PrivateReportRequest(BaseModel):
    tenant_id: str = "default"
    sender_id: str
    sender_role: str
    recipient_id: str
    recipient_role: str
    subject: str
    body: str
    is_company_chat: bool = False


@router.post("/bootstrap")
def bootstrap_hierarchy(tenant_id: str = "default"):
    return {"nodes": service.bootstrap_default_hierarchy(tenant_id)}


@router.get("/hierarchy")
def get_hierarchy(tenant_id: str = "default"):
    return {"nodes": service.get_hierarchy(tenant_id)}


@router.post("/nodes")
def upsert_node(node: OrgNode, actor_role: str = "Founder"):
    return {"node": service.upsert_node(node, actor_role=actor_role)}


@router.post("/designations/propose")
def propose_designation(req: DesignationProposalRequest):
    return {"proposal": service.propose_designation(**req.model_dump())}


@router.post("/designations/{proposal_id}/decide")
def decide_designation(proposal_id: str, req: DesignationDecisionRequest):
    return {"proposal": service.decide_designation(proposal_id=proposal_id, **req.model_dump())}


@router.get("/designations")
def list_designations(tenant_id: str = "default"):
    return {"proposals": service.repo.list_designation_proposals(tenant_id)}


@router.post("/board-debate")
def evaluate_debate(session: BoardDebateSession):
    # Preserve original response shape {"consensus": result, "session": session}
    if session.override_exercised or session.veto_exercised:
        result = evaluate_board_consensus(session)
        return {"consensus": result, "session": session}
    saved = service.submit_board_debate(session)
    return {"consensus": saved.status, "session": saved}


@router.post("/board-debate/{proposal_id}/resubmit")
def resubmit_debate(proposal_id: str, req: ResubmitDebateRequest):
    return {"session": service.resubmit_debate(proposal_id=proposal_id, **req.model_dump())}


@router.post("/board-debate/{proposal_id}/override")
def override_debate(proposal_id: str, req: OverrideDebateRequest):
    return {"session": service.founder_override_debate(proposal_id=proposal_id, **req.model_dump())}


@router.get("/board-debate")
def list_debates(tenant_id: str = "default"):
    return {"debates": service.repo.list_debates(tenant_id)}


@router.post("/charters")
def issue_charter(req: IssueCharterRequest):
    return {"charter": service.issue_ceo_charter(**req.model_dump())}


@router.post("/charters/{charter_id}/revoke")
def revoke_charter(charter_id: str, req: RevokeCharterRequest):
    return {"charter": service.revoke_ceo_charter(charter_id=charter_id, **req.model_dump())}


@router.get("/charters")
def list_charters(tenant_id: str = "default"):
    return {"charters": service.repo.list_charters(tenant_id)}


@router.get("/charters/{charter_id}/check")
def check_charter(charter_id: str, scope: str, credit_cost: float = 0.0, tenant_id: str = "default"):
    allowed = service.check_charter_bounds(
        tenant_id=tenant_id,
        charter_id=charter_id,
        scope=scope,
        credit_cost=credit_cost,
    )
    return {"allowed": allowed}


@router.post("/private-reports")
def send_private_report(req: PrivateReportRequest):
    return {"message": service.send_private_report(**req.model_dump())}


@router.get("/private-reports")
def read_private_reports(reader_id: str, reader_role: str, tenant_id: str = "default"):
    return {"messages": service.read_private_reports(tenant_id=tenant_id, reader_id=reader_id, reader_role=reader_role)}


@router.get("/audit")
def list_org_audit(tenant_id: str = "default"):
    return {"audit": service.repo.list_audit(tenant_id)}
