"""Organization OS module for AGO (ORG-001..016).

Implements:
- Full Founder -> CEO -> DeptHeads -> Managers -> Employees hierarchy (plus isolated FounderAssistant).
- ORG-016 designation proposal / Founder-approval workflow (never auto-applies).
- 5-seat Board debate, vote, DENY_REASON, veto, Founder override with CEO+CTO gate.
- Deny -> revise -> resubmit lifecycle capped at MAX_RESUBMISSIONS = 2.
- Revocable time- and budget-bounded CEO operational charter (ORG-013).
- Private Manager reporting channel strictly separate from company chat (ORG-014..015).
- Thread-safe repository with DB-ready protocol and append-only audit trail.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List, Literal, Optional, Protocol

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain.primitives import (
    BusinessRuleViolation,
    ConstitutionalViolation,
    DomainException,
    TenantIsolationViolation,
)

MAX_BOARD_SEATS = 5
MAX_RESUBMISSIONS = 2


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class OrgNode(BaseModel):
    id: str
    name: str
    role: str
    reports_to: Optional[str] = None
    tenant_id: str = "default"
    department: Optional[str] = None
    designation: Optional[str] = None
    isolated_from_workforce: bool = False


class DesignationProposal(BaseModel):
    """ORG-016: Designation changes are proposed and NEVER auto-applied until Founder approves."""

    proposal_id: str = Field(default_factory=lambda: f"desig-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    target_node_id: str
    proposed_designation: str
    proposed_role: Optional[str] = None
    proposed_by: str
    justification: str
    status: Literal["pending_founder_approval", "approved", "denied"] = "pending_founder_approval"
    founder_decision_reason: Optional[str] = None
    decided_by: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    decided_at: Optional[datetime] = None


class BoardVote(BaseModel):
    seat_id: int
    seat_name: str
    vote: str  # approve, oppose, abstain
    reason: str
    is_veto: bool = False


class BoardDebateSession(BaseModel):
    proposal_id: str
    tenant_id: str = "default"
    title: str = ""
    summary: str = ""
    votes: List[BoardVote] = Field(default_factory=list)
    status: str = "pending"  # pending, passed, rejected, vetoed, overridden_by_founder, withdrawn
    veto_exercised: bool = False
    override_exercised: bool = False
    deny_reason: Optional[str] = None
    requires_ceo_cto_gate: bool = False
    ceo_approved: bool = False
    cto_approved: bool = False
    revision_number: int = 0
    max_resubmissions: int = MAX_RESUBMISSIONS
    founder_override_reason: Optional[str] = None
    history: List[Dict[str, Any]] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CEOCharter(BaseModel):
    """ORG-013: Revocable time- and budget-bounded CEO operational charter."""

    charter_id: str = Field(default_factory=lambda: f"charter-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    ceo_node_id: str
    issued_by: str = "Founder"
    valid_from: datetime = Field(default_factory=lambda: datetime.now(UTC))
    valid_until: datetime
    budget_cap_credits: float
    credits_spent: float = 0.0
    allowed_scopes: List[str] = Field(default_factory=list)
    revoked: bool = False
    revoked_reason: Optional[str] = None
    revoked_at: Optional[datetime] = None


class PrivateReportMessage(BaseModel):
    """ORG-014..015: Private Manager reporting channel strictly separate from company chat."""

    message_id: str = Field(default_factory=lambda: f"priv-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    sender_id: str
    sender_role: str
    recipient_id: str
    recipient_role: str
    subject: str
    body: str
    channel: Literal["private_manager_reporting"] = "private_manager_reporting"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class OrgAuditEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: f"org-evt-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    actor_id: str
    action: str
    detail: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


# ---------------------------------------------------------------------------
# Pure Board Consensus Evaluator (preserves exact test_core_modules contract)
# ---------------------------------------------------------------------------

def evaluate_board_consensus(session: BoardDebateSession) -> str:
    """Evaluate 5-seat Board debate, vote, veto, CEO+CTO gate, and Founder override."""
    approves = sum(1 for v in session.votes if v.vote == "approve")
    opposes = sum(1 for v in session.votes if v.vote == "oppose")
    veto_in_votes = any(v.is_veto for v in session.votes)

    if session.override_exercised:
        session.status = "overridden_by_founder"
        session.updated_at = datetime.now(UTC)
        return "overridden_by_founder"

    if session.veto_exercised or veto_in_votes:
        session.veto_exercised = True
        session.status = "vetoed"
        if not session.deny_reason:
            veto_reasons = [v.reason for v in session.votes if v.is_veto and v.reason]
            session.deny_reason = veto_reasons[0] if veto_reasons else "Board veto exercised."
        session.updated_at = datetime.now(UTC)
        return "vetoed"

    if session.requires_ceo_cto_gate and not (session.ceo_approved and session.cto_approved):
        session.status = "rejected"
        session.deny_reason = (
            session.deny_reason or "CEO+CTO dual gate not satisfied."
        )
        session.updated_at = datetime.now(UTC)
        return "rejected"

    if approves >= 3:
        session.status = "passed"
        session.updated_at = datetime.now(UTC)
        return "passed"

    session.status = "rejected"
    if not session.deny_reason:
        opp_reasons = [v.reason for v in session.votes if v.vote == "oppose" and v.reason]
        session.deny_reason = (
            "; ".join(opp_reasons) if opp_reasons else f"Insufficient approvals ({approves}/5 approve, {opposes}/5 oppose)."
        )
    session.updated_at = datetime.now(UTC)
    return "rejected"


# ---------------------------------------------------------------------------
# Repository Protocol & Thread-safe In-Memory Store
# ---------------------------------------------------------------------------

class OrgRepositoryProtocol(Protocol):
    def save_node(self, node: OrgNode) -> OrgNode: ...
    def get_node(self, tenant_id: str, node_id: str) -> Optional[OrgNode]: ...
    def list_nodes(self, tenant_id: str) -> List[OrgNode]: ...
    def save_designation_proposal(self, prop: DesignationProposal) -> DesignationProposal: ...
    def get_designation_proposal(self, tenant_id: str, proposal_id: str) -> Optional[DesignationProposal]: ...
    def list_designation_proposals(self, tenant_id: str) -> List[DesignationProposal]: ...
    def save_debate(self, session: BoardDebateSession) -> BoardDebateSession: ...
    def get_debate(self, tenant_id: str, proposal_id: str) -> Optional[BoardDebateSession]: ...
    def list_debates(self, tenant_id: str) -> List[BoardDebateSession]: ...
    def save_charter(self, charter: CEOCharter) -> CEOCharter: ...
    def get_charter(self, tenant_id: str, charter_id: str) -> Optional[CEOCharter]: ...
    def list_charters(self, tenant_id: str) -> List[CEOCharter]: ...
    def append_private_report(self, msg: PrivateReportMessage) -> PrivateReportMessage: ...
    def list_private_reports(self, tenant_id: str) -> List[PrivateReportMessage]: ...
    def append_audit(self, event: OrgAuditEvent) -> OrgAuditEvent: ...
    def list_audit(self, tenant_id: str) -> List[OrgAuditEvent]: ...


class InMemoryOrgRepository:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._nodes: Dict[tuple[str, str], OrgNode] = {}
        self._proposals: Dict[tuple[str, str], DesignationProposal] = {}
        self._debates: Dict[tuple[str, str], BoardDebateSession] = {}
        self._charters: Dict[tuple[str, str], CEOCharter] = {}
        self._private_reports: Dict[str, List[PrivateReportMessage]] = {}
        self._audit: Dict[str, List[OrgAuditEvent]] = {}

    def save_node(self, node: OrgNode) -> OrgNode:
        with self._lock:
            self._nodes[(node.tenant_id, node.id)] = node.model_copy(deep=True)
            return node.model_copy(deep=True)

    def get_node(self, tenant_id: str, node_id: str) -> Optional[OrgNode]:
        with self._lock:
            n = self._nodes.get((tenant_id, node_id))
            return n.model_copy(deep=True) if n else None

    def list_nodes(self, tenant_id: str) -> List[OrgNode]:
        with self._lock:
            return [n.model_copy(deep=True) for (t, _), n in self._nodes.items() if t == tenant_id]

    def save_designation_proposal(self, prop: DesignationProposal) -> DesignationProposal:
        with self._lock:
            self._proposals[(prop.tenant_id, prop.proposal_id)] = prop.model_copy(deep=True)
            return prop.model_copy(deep=True)

    def get_designation_proposal(self, tenant_id: str, proposal_id: str) -> Optional[DesignationProposal]:
        with self._lock:
            p = self._proposals.get((tenant_id, proposal_id))
            return p.model_copy(deep=True) if p else None

    def list_designation_proposals(self, tenant_id: str) -> List[DesignationProposal]:
        with self._lock:
            return [p.model_copy(deep=True) for (t, _), p in self._proposals.items() if t == tenant_id]

    def save_debate(self, session: BoardDebateSession) -> BoardDebateSession:
        with self._lock:
            self._debates[(session.tenant_id, session.proposal_id)] = session.model_copy(deep=True)
            return session.model_copy(deep=True)

    def get_debate(self, tenant_id: str, proposal_id: str) -> Optional[BoardDebateSession]:
        with self._lock:
            s = self._debates.get((tenant_id, proposal_id))
            return s.model_copy(deep=True) if s else None

    def list_debates(self, tenant_id: str) -> List[BoardDebateSession]:
        with self._lock:
            return [s.model_copy(deep=True) for (t, _), s in self._debates.items() if t == tenant_id]

    def save_charter(self, charter: CEOCharter) -> CEOCharter:
        with self._lock:
            self._charters[(charter.tenant_id, charter.charter_id)] = charter.model_copy(deep=True)
            return charter.model_copy(deep=True)

    def get_charter(self, tenant_id: str, charter_id: str) -> Optional[CEOCharter]:
        with self._lock:
            c = self._charters.get((tenant_id, charter_id))
            return c.model_copy(deep=True) if c else None

    def list_charters(self, tenant_id: str) -> List[CEOCharter]:
        with self._lock:
            return [c.model_copy(deep=True) for (t, _), c in self._charters.items() if t == tenant_id]

    def append_private_report(self, msg: PrivateReportMessage) -> PrivateReportMessage:
        with self._lock:
            self._private_reports.setdefault(msg.tenant_id, []).append(msg.model_copy(deep=True))
            return msg.model_copy(deep=True)

    def list_private_reports(self, tenant_id: str) -> List[PrivateReportMessage]:
        with self._lock:
            return [m.model_copy(deep=True) for m in self._private_reports.get(tenant_id, [])]

    def append_audit(self, event: OrgAuditEvent) -> OrgAuditEvent:
        with self._lock:
            self._audit.setdefault(event.tenant_id, []).append(event.model_copy(deep=True))
            return event.model_copy(deep=True)

    def list_audit(self, tenant_id: str) -> List[OrgAuditEvent]:
        with self._lock:
            return [e.model_copy(deep=True) for e in self._audit.get(tenant_id, [])]


class PostgresOrgRepository:
    """PostgreSQL-backed Organization OS repository implementing OrgRepositoryProtocol."""

    MODULE = "org_os"

    def save_node(self, node: OrgNode) -> OrgNode:
        pg_store.upsert_record(node.tenant_id, self.MODULE, "node", node.id, node.model_dump(mode="json"))
        return node.model_copy(deep=True)

    def get_node(self, tenant_id: str, node_id: str) -> Optional[OrgNode]:
        raw = pg_store.get_record(tenant_id, self.MODULE, "node", node_id)
        return OrgNode.model_validate(raw) if raw else None

    def list_nodes(self, tenant_id: str) -> List[OrgNode]:
        return [OrgNode.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "node")]

    def save_designation_proposal(self, prop: DesignationProposal) -> DesignationProposal:
        pg_store.upsert_record(prop.tenant_id, self.MODULE, "designation_proposal", prop.proposal_id, prop.model_dump(mode="json"))
        return prop.model_copy(deep=True)

    def get_designation_proposal(self, tenant_id: str, proposal_id: str) -> Optional[DesignationProposal]:
        raw = pg_store.get_record(tenant_id, self.MODULE, "designation_proposal", proposal_id)
        return DesignationProposal.model_validate(raw) if raw else None

    def list_designation_proposals(self, tenant_id: str) -> List[DesignationProposal]:
        return [DesignationProposal.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "designation_proposal")]

    def save_debate(self, session: BoardDebateSession) -> BoardDebateSession:
        pg_store.upsert_record(session.tenant_id, self.MODULE, "debate", session.proposal_id, session.model_dump(mode="json"))
        return session.model_copy(deep=True)

    def get_debate(self, tenant_id: str, proposal_id: str) -> Optional[BoardDebateSession]:
        raw = pg_store.get_record(tenant_id, self.MODULE, "debate", proposal_id)
        return BoardDebateSession.model_validate(raw) if raw else None

    def list_debates(self, tenant_id: str) -> List[BoardDebateSession]:
        return [BoardDebateSession.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "debate")]

    def save_charter(self, charter: CEOCharter) -> CEOCharter:
        pg_store.upsert_record(charter.tenant_id, self.MODULE, "charter", charter.charter_id, charter.model_dump(mode="json"))
        return charter.model_copy(deep=True)

    def get_charter(self, tenant_id: str, charter_id: str) -> Optional[CEOCharter]:
        raw = pg_store.get_record(tenant_id, self.MODULE, "charter", charter_id)
        return CEOCharter.model_validate(raw) if raw else None

    def list_charters(self, tenant_id: str) -> List[CEOCharter]:
        return [CEOCharter.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "charter")]

    def append_private_report(self, msg: PrivateReportMessage) -> PrivateReportMessage:
        pg_store.upsert_record(msg.tenant_id, self.MODULE, "private_report", msg.message_id, msg.model_dump(mode="json"))
        return msg.model_copy(deep=True)

    def list_private_reports(self, tenant_id: str) -> List[PrivateReportMessage]:
        return [PrivateReportMessage.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "private_report")]

    def append_audit(self, event: OrgAuditEvent) -> OrgAuditEvent:
        pg_store.upsert_record(event.tenant_id, self.MODULE, "audit", event.event_id, event.model_dump(mode="json"))
        return event.model_copy(deep=True)

    def list_audit(self, tenant_id: str) -> List[OrgAuditEvent]:
        return [OrgAuditEvent.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "audit")]


# ---------------------------------------------------------------------------
# Service Layer
# ---------------------------------------------------------------------------

class OrgOsService:
    """Service coordinating hierarchy, ORG-016 designations, Board debates, CEO charter, private reporting."""

    def __init__(self, repository: Optional[OrgRepositoryProtocol] = None) -> None:
        self.repo: OrgRepositoryProtocol = repository or PostgresOrgRepository()

    def _require_tenant(self, tenant_id: str) -> str:
        if not tenant_id or not tenant_id.strip():
            raise TenantIsolationViolation("tenant_id is required.", code="missing_resource_tenant")
        return tenant_id.strip()

    def bootstrap_default_hierarchy(self, tenant_id: str) -> List[OrgNode]:
        tid = self._require_tenant(tenant_id)
        existing = self.repo.list_nodes(tid)
        if existing:
            return existing
        defaults = [
            OrgNode(id="founder-01", name="Founder", role="Founder", tenant_id=tid, designation="Sole Human Founder"),
            OrgNode(id="fa-01", name="Founder Assistant", role="FounderAssistant", reports_to="founder-01", tenant_id=tid, designation="Isolated Executive Assistant", isolated_from_workforce=True),
            OrgNode(id="ceo-01", name="JARVIS", role="CEO", reports_to="founder-01", tenant_id=tid, designation="Chief Executive Officer"),
            OrgNode(id="dept-eng", name="STARK", role="DeptHead", reports_to="ceo-01", tenant_id=tid, department="Engineering", designation="CTO / Head of Engineering"),
            OrgNode(id="dept-ops", name="Operations Head", role="DeptHead", reports_to="ceo-01", tenant_id=tid, department="Operations", designation="Head of Operations"),
            OrgNode(id="mgr-eng-01", name="Engineering Manager", role="Manager", reports_to="dept-eng", tenant_id=tid, department="Engineering", designation="Engineering Manager"),
            OrgNode(id="emp-eng-01", name="Senior Developer", role="Employee", reports_to="mgr-eng-01", tenant_id=tid, department="Engineering", designation="Software Engineer"),
        ]
        for node in defaults:
            self.repo.save_node(node)
        self.repo.append_audit(
            OrgAuditEvent(tenant_id=tid, actor_id="system", action="bootstrap_hierarchy", detail=f"Initialized {len(defaults)} default org nodes.")
        )
        return defaults

    def upsert_node(self, node: OrgNode, actor_role: str = "Founder") -> OrgNode:
        tid = self._require_tenant(node.tenant_id)
        if node.reports_to is not None:
            parent = self.repo.get_node(tid, node.reports_to)
            if parent is None:
                raise BusinessRuleViolation(f"Parent node '{node.reports_to}' not found in tenant '{tid}'.", code="invalid_parent")
        if node.role == "FounderAssistant" and actor_role != "Founder":
            raise ConstitutionalViolation("Only Founder may modify FounderAssistant org placement.", code="founder_assistant_isolated")
        saved = self.repo.save_node(node)
        self.repo.append_audit(OrgAuditEvent(tenant_id=tid, actor_id=actor_role, action="upsert_node", detail=f"Saved node '{saved.id}' ({saved.role})."))
        return saved

    def get_hierarchy(self, tenant_id: str) -> List[OrgNode]:
        return self.repo.list_nodes(self._require_tenant(tenant_id))

    # --- ORG-016: Designation Proposal & Founder Approval ---

    def propose_designation(
        self,
        *,
        tenant_id: str,
        target_node_id: str,
        proposed_designation: str,
        proposed_role: Optional[str],
        proposed_by: str,
        justification: str,
    ) -> DesignationProposal:
        tid = self._require_tenant(tenant_id)
        node = self.repo.get_node(tid, target_node_id)
        if node is None:
            raise BusinessRuleViolation(f"Org node '{target_node_id}' not found.", code="node_not_found")
        prop = DesignationProposal(
            tenant_id=tid,
            target_node_id=target_node_id,
            proposed_designation=proposed_designation.strip(),
            proposed_role=proposed_role,
            proposed_by=proposed_by,
            justification=justification.strip(),
            status="pending_founder_approval",
        )
        # Never auto-apply!
        saved = self.repo.save_designation_proposal(prop)
        self.repo.append_audit(
            OrgAuditEvent(
                tenant_id=tid,
                actor_id=proposed_by,
                action="propose_designation",
                detail=f"Proposed designation '{proposed_designation}' for '{target_node_id}' (awaiting Founder approval).",
            )
        )
        return saved

    def decide_designation(
        self,
        *,
        tenant_id: str,
        proposal_id: str,
        actor_role: str,
        decision: Literal["approve", "deny"],
        reason: str,
    ) -> DesignationProposal:
        tid = self._require_tenant(tenant_id)
        if actor_role != "Founder":
            raise ConstitutionalViolation("ORG-016: Only the Founder may approve or deny designation proposals.", code="founder_only_designation")
        prop = self.repo.get_designation_proposal(tid, proposal_id)
        if prop is None:
            raise BusinessRuleViolation(f"Proposal '{proposal_id}' not found.", code="proposal_not_found")
        if prop.status != "pending_founder_approval":
            raise BusinessRuleViolation(f"Proposal '{proposal_id}' is already finalized ({prop.status}).", code="proposal_finalized")

        prop.founder_decision_reason = reason.strip()
        prop.decided_by = actor_role
        prop.decided_at = datetime.now(UTC)

        if decision == "approve":
            prop.status = "approved"
            node = self.repo.get_node(tid, prop.target_node_id)
            if node is not None:
                node.designation = prop.proposed_designation
                if prop.proposed_role:
                    node.role = prop.proposed_role
                self.repo.save_node(node)
        else:
            prop.status = "denied"

        saved = self.repo.save_designation_proposal(prop)
        self.repo.append_audit(
            OrgAuditEvent(
                tenant_id=tid,
                actor_id=actor_role,
                action=f"designation_{decision}",
                detail=f"Proposal '{proposal_id}' {prop.status}: {prop.founder_decision_reason}",
            )
        )
        return saved

    # --- 5-Seat Board Debate, Veto, Resubmit (max 2), Founder Override ---

    def submit_board_debate(self, session: BoardDebateSession) -> BoardDebateSession:
        tid = self._require_tenant(session.tenant_id)
        if len(session.votes) > MAX_BOARD_SEATS:
            raise BusinessRuleViolation(f"Board has at most {MAX_BOARD_SEATS} seats.", code="board_seat_limit")
        seat_ids = [v.seat_id for v in session.votes]
        if len(seat_ids) != len(set(seat_ids)):
            raise BusinessRuleViolation("Duplicate Board seat vote detected.", code="duplicate_board_vote")
        if session.override_exercised:
            raise ConstitutionalViolation("Override must be exercised via founder_override_debate with explicit reason.", code="override_requires_founder_action")

        outcome = evaluate_board_consensus(session)
        session.history.append({
            "revision": session.revision_number,
            "outcome": outcome,
            "deny_reason": session.deny_reason,
            "timestamp": datetime.now(UTC).isoformat(),
        })
        saved = self.repo.save_debate(session)
        self.repo.append_audit(
            OrgAuditEvent(
                tenant_id=tid,
                actor_id="board",
                action="board_debate",
                detail=f"Proposal '{session.proposal_id}' rev {session.revision_number} -> {outcome}.",
            )
        )
        return saved

    def resubmit_debate(
        self,
        *,
        tenant_id: str,
        proposal_id: str,
        revised_summary: str,
        votes: List[BoardVote],
        ceo_approved: bool = False,
        cto_approved: bool = False,
    ) -> BoardDebateSession:
        tid = self._require_tenant(tenant_id)
        existing = self.repo.get_debate(tid, proposal_id)
        if existing is None:
            raise BusinessRuleViolation(f"Board debate '{proposal_id}' not found.", code="debate_not_found")
        if existing.status not in {"rejected", "vetoed"}:
            raise BusinessRuleViolation(f"Only rejected/vetoed debates can be revised (current: {existing.status}).", code="invalid_resubmit_state")
        if existing.revision_number >= existing.max_resubmissions:
            raise BusinessRuleViolation(
                f"Maximum resubmissions ({existing.max_resubmissions}) reached for proposal '{proposal_id}'.",
                code="max_resubmissions_exceeded",
            )
        existing.revision_number += 1
        existing.summary = revised_summary.strip()
        existing.votes = votes
        existing.veto_exercised = False
        existing.deny_reason = None
        existing.ceo_approved = ceo_approved
        existing.cto_approved = cto_approved
        return self.submit_board_debate(existing)

    def founder_override_debate(
        self,
        *,
        tenant_id: str,
        proposal_id: str,
        actor_role: str,
        reason: str,
    ) -> BoardDebateSession:
        tid = self._require_tenant(tenant_id)
        if actor_role != "Founder":
            raise ConstitutionalViolation("Only the sole human Founder may override a Board decision.", code="founder_only_override")
        if not reason or not reason.strip():
            raise BusinessRuleViolation("Founder override requires a recorded reason.", code="missing_override_reason")
        existing = self.repo.get_debate(tid, proposal_id)
        if existing is None:
            raise BusinessRuleViolation(f"Board debate '{proposal_id}' not found.", code="debate_not_found")
        existing.override_exercised = True
        existing.founder_override_reason = reason.strip()
        outcome = evaluate_board_consensus(existing)
        existing.history.append({
            "revision": existing.revision_number,
            "outcome": outcome,
            "founder_override_reason": existing.founder_override_reason,
            "timestamp": datetime.now(UTC).isoformat(),
        })
        saved = self.repo.save_debate(existing)
        self.repo.append_audit(
            OrgAuditEvent(tenant_id=tid, actor_id="Founder", action="board_override", detail=f"Overrode '{proposal_id}': {reason.strip()}")
        )
        return saved

    # --- ORG-013: Revocable Time- and Budget-Bounded CEO Charter ---

    def issue_ceo_charter(
        self,
        *,
        tenant_id: str,
        actor_role: str,
        ceo_node_id: str,
        duration_hours: int,
        budget_cap_credits: float,
        allowed_scopes: List[str],
    ) -> CEOCharter:
        tid = self._require_tenant(tenant_id)
        if actor_role != "Founder":
            raise ConstitutionalViolation("ORG-013: Only Founder may issue a CEO operational charter.", code="founder_only_charter")
        if duration_hours <= 0 or budget_cap_credits <= 0:
            raise BusinessRuleViolation("Charter duration and budget cap must be positive.", code="invalid_charter_bounds")
        now = datetime.now(UTC)
        charter = CEOCharter(
            tenant_id=tid,
            ceo_node_id=ceo_node_id,
            valid_from=now,
            valid_until=now + timedelta(hours=duration_hours),
            budget_cap_credits=budget_cap_credits,
            allowed_scopes=list(allowed_scopes),
        )
        saved = self.repo.save_charter(charter)
        self.repo.append_audit(
            OrgAuditEvent(
                tenant_id=tid,
                actor_id="Founder",
                action="issue_charter",
                detail=f"Issued CEO charter '{saved.charter_id}' ({duration_hours}h, {budget_cap_credits} credits).",
            )
        )
        return saved

    def revoke_ceo_charter(self, *, tenant_id: str, charter_id: str, actor_role: str, reason: str) -> CEOCharter:
        tid = self._require_tenant(tenant_id)
        if actor_role != "Founder":
            raise ConstitutionalViolation("ORG-013: Only Founder may revoke a CEO operational charter.", code="founder_only_charter")
        charter = self.repo.get_charter(tid, charter_id)
        if charter is None:
            raise BusinessRuleViolation(f"Charter '{charter_id}' not found.", code="charter_not_found")
        charter.revoked = True
        charter.revoked_reason = reason.strip()
        charter.revoked_at = datetime.now(UTC)
        saved = self.repo.save_charter(charter)
        self.repo.append_audit(
            OrgAuditEvent(tenant_id=tid, actor_id="Founder", action="revoke_charter", detail=f"Revoked charter '{charter_id}': {reason.strip()}")
        )
        return saved

    def check_charter_bounds(self, *, tenant_id: str, charter_id: str, scope: str, credit_cost: float = 0.0) -> bool:
        tid = self._require_tenant(tenant_id)
        charter = self.repo.get_charter(tid, charter_id)
        if charter is None:
            return False
        if charter.revoked:
            return False
        if datetime.now(UTC) >= charter.valid_until:
            return False
        if charter.allowed_scopes and scope not in charter.allowed_scopes and "*" not in charter.allowed_scopes:
            return False
        if charter.credits_spent + credit_cost > charter.budget_cap_credits:
            return False
        return True

    # --- ORG-014..015: Private Manager Reporting Channel ---

    def send_private_report(
        self,
        *,
        tenant_id: str,
        sender_id: str,
        sender_role: str,
        recipient_id: str,
        recipient_role: str,
        subject: str,
        body: str,
        is_company_chat: bool = False,
    ) -> PrivateReportMessage:
        tid = self._require_tenant(tenant_id)
        if is_company_chat:
            raise BusinessRuleViolation(
                "ORG-014..015: Private manager reporting must NOT be sent over general company chat.",
                code="private_channel_isolation",
            )
        allowed_roles = {"Founder", "CEO", "CTO", "DeptHead", "Manager"}
        if sender_role not in allowed_roles or recipient_role not in allowed_roles:
            raise DomainException(
                "ORG-014..015: Private reporting channel is restricted to management/leadership roles.",
                code="private_channel_access_denied",
            )
        msg = PrivateReportMessage(
            tenant_id=tid,
            sender_id=sender_id,
            sender_role=sender_role,
            recipient_id=recipient_id,
            recipient_role=recipient_role,
            subject=subject.strip(),
            body=body.strip(),
        )
        saved = self.repo.append_private_report(msg)
        self.repo.append_audit(
            OrgAuditEvent(
                tenant_id=tid,
                actor_id=sender_id,
                action="private_report_sent",
                detail=f"Sent private report '{saved.message_id}' to '{recipient_id}'.",
            )
        )
        return saved

    def read_private_reports(self, *, tenant_id: str, reader_id: str, reader_role: str) -> List[PrivateReportMessage]:
        tid = self._require_tenant(tenant_id)
        if reader_role == "Employee":
            raise DomainException("ORG-014..015: General employees cannot access private manager reports.", code="private_channel_access_denied")
        reports = self.repo.list_private_reports(tid)
        if reader_role in {"Founder", "CEO"}:
            return reports
        return [m for m in reports if m.sender_id == reader_id or m.recipient_id == reader_id]

    # --- ACC-21: Approved Task Schedule, Dispatch, Lifecycle & Concurrency ---

    def schedule_task(
        self,
        *,
        tenant_id: str,
        task_id: str,
        title: str,
        worker_id: str,
        approved_by_role: str,
        max_concurrent_per_worker: int = 2,
    ) -> dict[str, Any]:
        tid = self._require_tenant(tenant_id)
        if approved_by_role not in {"Founder", "CEO", "DeptHead", "Manager"}:
            raise BusinessRuleViolation(
                f"Role '{approved_by_role}' cannot approve task schedules.",
                code="schedule_approval_denied",
            )
        if not task_id.strip() or not title.strip() or not worker_id.strip():
            raise BusinessRuleViolation("task_id, title, and worker_id are required.", code="invalid_task")
        if max_concurrent_per_worker < 1:
            raise BusinessRuleViolation("max_concurrent_per_worker must be >= 1.", code="invalid_concurrency")
        record: dict[str, Any] = {
            "task_id": task_id.strip(),
            "tenant_id": tid,
            "title": title.strip(),
            "worker_id": worker_id.strip(),
            "approved_by_role": approved_by_role,
            "max_concurrent_per_worker": max_concurrent_per_worker,
            "status": "approved",
            "created_at": datetime.now(UTC).isoformat(),
            "dispatched_at": None,
            "completed_at": None,
            "outcome": None,
        }
        pg_store.upsert_record(tid, "org_os", "scheduled_task", record["task_id"], record)
        self.repo.append_audit(
            OrgAuditEvent(
                tenant_id=tid,
                actor_id=approved_by_role,
                action="task_scheduled",
                detail=f"Scheduled task '{record['task_id']}' for worker '{record['worker_id']}'.",
            )
        )
        return record

    def dispatch_task(self, *, tenant_id: str, task_id: str) -> dict[str, Any]:
        tid = self._require_tenant(tenant_id)
        rec = pg_store.get_record(tid, "org_os", "scheduled_task", task_id)
        if rec is None:
            raise BusinessRuleViolation(f"Scheduled task '{task_id}' not found.", code="task_not_found")
        if rec.get("status") != "approved":
            raise BusinessRuleViolation(
                f"Cannot dispatch task '{task_id}' from status '{rec.get('status')}'.",
                code="invalid_task_transition",
            )
        worker_id = str(rec["worker_id"])
        active_count = sum(
            1
            for r in pg_store.list_records(tid, "org_os", "scheduled_task")
            if r.get("worker_id") == worker_id and r.get("status") == "dispatched"
        )
        if active_count >= int(rec.get("max_concurrent_per_worker", 1)):
            raise BusinessRuleViolation(
                f"Worker '{worker_id}' reached concurrency limit ({active_count}/{rec['max_concurrent_per_worker']}).",
                code="worker_concurrency_exceeded",
            )
        rec["status"] = "dispatched"
        rec["dispatched_at"] = datetime.now(UTC).isoformat()
        pg_store.upsert_record(tid, "org_os", "scheduled_task", task_id, rec)
        self.repo.append_audit(
            OrgAuditEvent(
                tenant_id=tid,
                actor_id=worker_id,
                action="task_dispatched",
                detail=f"Dispatched task '{task_id}' to worker '{worker_id}'.",
            )
        )
        return rec

    def complete_task(
        self,
        *,
        tenant_id: str,
        task_id: str,
        status: Literal["completed", "failed"] = "completed",
        outcome: str = "",
    ) -> dict[str, Any]:
        tid = self._require_tenant(tenant_id)
        rec = pg_store.get_record(tid, "org_os", "scheduled_task", task_id)
        if rec is None:
            raise BusinessRuleViolation(f"Scheduled task '{task_id}' not found.", code="task_not_found")
        if rec.get("status") != "dispatched":
            raise BusinessRuleViolation(
                f"Cannot complete task '{task_id}' from status '{rec.get('status')}'.",
                code="invalid_task_transition",
            )
        rec["status"] = status
        rec["completed_at"] = datetime.now(UTC).isoformat()
        rec["outcome"] = outcome.strip()
        pg_store.upsert_record(tid, "org_os", "scheduled_task", task_id, rec)
        self.repo.append_audit(
            OrgAuditEvent(
                tenant_id=tid,
                actor_id=str(rec["worker_id"]),
                action=f"task_{status}",
                detail=f"Task '{task_id}' finished with status '{status}'.",
            )
        )
        return rec

    def list_scheduled_tasks(self, tenant_id: str) -> List[dict[str, Any]]:
        tid = self._require_tenant(tenant_id)
        return pg_store.list_records(tid, "org_os", "scheduled_task")

