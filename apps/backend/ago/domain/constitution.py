"""Corporate Constitution Domain Guardrails & Policy Precedence Engine (S20, S29, BDR-013)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import IntEnum, StrEnum

from ago.domain.primitives import (
    BusinessRuleViolation,
    ConstitutionalViolation,
    TenantId,
    utc_now,
)


class PolicyTier(IntEnum):
    """Strict policy precedence hierarchy (S29 A29.01, S20 A20.07). Higher value wins."""

    EMPLOYEE_PREFERENCE = 10
    DEPARTMENT_DNA_OVERRIDE = 20
    ORGANIZATIONAL_DNA = 30
    CEO_OPERATIONAL_CHARTER = 40
    FOUNDER_DIRECTIVE = 50
    CORPORATE_CONSTITUTION = 100


class ActorAuthority(StrEnum):
    """Separation of powers across human Founder, deliberative Board, and AI hierarchy (A29.03)."""

    FOUNDER = "founder"
    BOARD_SEAT = "board_seat"
    CEO = "ceo"
    DEPARTMENT_HEAD = "department_head"
    PROJECT_MANAGER = "project_manager"
    MANAGER = "manager"
    INDEPENDENT_QA = "independent_qa"
    EMPLOYEE = "employee"
    FOUNDER_ASSISTANT = "founder_assistant"


@dataclass(frozen=True, slots=True)
class ConstitutionalLaw:
    """Immutable non-negotiable organizational law (S29 A29.02)."""

    law_id: str
    title: str
    summary: str
    immutable: bool = True
    tier: PolicyTier = PolicyTier.CORPORATE_CONSTITUTION


CONSTITUTIONAL_LAWS: tuple[ConstitutionalLaw, ...] = (
    ConstitutionalLaw(
        law_id="LAW-001",
        title="Constitutional Supremacy Above DNA",
        summary=(
            "Corporate Constitution holds absolute precedence over Organizational DNA, "
            "CEO operational charters, department overrides, and module configuration (A29.01, A20.07)."
        ),
    ),
    ConstitutionalLaw(
        law_id="LAW-002",
        title="Separation of Powers & Non-Executing Board",
        summary=(
            "The sole human Founder holds sovereign authority. The five-seat Board deliberates "
            "and votes without runtime execution privileges (ORG-003). The CEO acts strictly within "
            "a revocable, time- and budget-bounded charter (ORG-013)."
        ),
    ),
    ConstitutionalLaw(
        law_id="LAW-003",
        title="Independent Approval & Zero Self-Certification",
        summary=(
            "No human or AI actor may approve, review, or QA-certify work they authored or "
            "requested (A29.05, BDR-013). Founder Assistant is isolated from Workforce Manager (MGR-004)."
        ),
    ),
    ConstitutionalLaw(
        law_id="LAW-004",
        title="Truthful Evidence & Real Test Requirement",
        summary=(
            "No stage, task, or release is complete without persisted execution receipts. "
            "Zero-test runs, timeouts, or synthetic passes never count as QA pass (BDR-007, QA-003)."
        ),
    ),
    ConstitutionalLaw(
        law_id="LAW-005",
        title="Virtual Credits Are Never Real Money",
        summary=(
            "Internal virtual AI credits measure bounded compute budgets and must never be "
            "reported or reconciled as invoices, customer revenue, or currency (S24, BUS-001)."
        ),
    ),
    ConstitutionalLaw(
        law_id="LAW-006",
        title="No Uncontrolled Self-Modification or Privilege Escalation",
        summary=(
            "AI models and evolution proposals cannot silently rewrite architecture, alter "
            "integrated module tests, or expand their own permissions (A26.06, AI-012, QA-005)."
        ),
    ),
    ConstitutionalLaw(
        law_id="LAW-007",
        title="Localhost & Data Sovereignty",
        summary=(
            "No unapproved paid cloud API calls, no seed/fixture injection into the Founder DB, "
            "and no silent record deletion without provenance review and Founder authorization (LOC-001..010)."
        ),
    ),
)

IMMUTABLE_LAW_IDS: frozenset[str] = frozenset(law.law_id for law in CONSTITUTIONAL_LAWS if law.immutable)

# Keys protected directly by Corporate Constitution that DNA can NEVER weaken or override.
PROTECTED_CONSTITUTIONAL_POLICIES: dict[str, object] = {
    "require_independent_approval": True,
    "require_independent_qa": True,
    "allow_self_approval": False,
    "allow_zero_test_qa_pass": False,
    "virtual_credits_are_real_money": False,
    "allow_uncontrolled_self_modification": False,
    "board_grants_runtime_privilege": False,
    "founder_assistant_assignable_by_manager": False,
    "allow_auto_migrate_on_startup": False,
}


@dataclass(frozen=True, slots=True)
class ConstitutionalAmendmentProposal:
    """Governed amendment proposal requiring supermajority vote, Founder sign-off & effective date (A29.06)."""

    proposal_id: str
    tenant_id: TenantId
    target_article_key: str
    proposed_value: object
    version: int
    board_yes_votes: int
    board_total_seats: int
    founder_ratified: bool
    effective_at: datetime
    rationale: str


@dataclass(frozen=True, slots=True)
class EmergencyProcedureDirective:
    """Narrowly constrained, time-bounded constitutional emergency action (A29.07)."""

    directive_id: str
    tenant_id: TenantId
    authorized_by: ActorAuthority
    mode: str  # "pause_all_queues" | "revoke_ceo_charter" | "maintenance_freeze"
    reason: str
    issued_at: datetime = field(default_factory=utc_now)
    expires_at: datetime = field(default_factory=lambda: utc_now() + timedelta(hours=4))


class ConstitutionPolicyEngine:
    """Cross-subsystem constitutional policy enforcement (A29.04, A29.08)."""

    ALLOWED_EMERGENCY_MODES: frozenset[str] = frozenset(
        {"pause_all_queues", "revoke_ceo_charter", "maintenance_freeze"}
    )
    MAX_EMERGENCY_DURATION: timedelta = timedelta(hours=24)

    @staticmethod
    def verify_dna_cannot_override_constitution(
        dna_overrides: dict[str, object],
    ) -> dict[str, object]:
        """Reject any DNA or module policy attempting to override protected constitutional rules (A20.07, A29.08)."""
        for key, value in dna_overrides.items():
            if key in PROTECTED_CONSTITUTIONAL_POLICIES:
                expected = PROTECTED_CONSTITUTIONAL_POLICIES[key]
                if value != expected:
                    raise ConstitutionalViolation(
                        f"DNA/module policy {key}={value!r} cannot override Corporate Constitution "
                        f"requirement {key}={expected!r} (LAW-001)."
                    )
        merged = dict(dna_overrides)
        merged.update(PROTECTED_CONSTITUTIONAL_POLICIES)
        return merged

    @staticmethod
    def enforce_separation_of_powers(
        *,
        actor_id: str,
        actor_authority: ActorAuthority,
        action: str,
        authored_by_id: str | None = None,
        target_is_founder_assistant: bool = False,
    ) -> None:
        """Enforce LAW-002 and LAW-003 across approvals, QA, Board seats, and Founder Assistant."""
        if actor_authority == ActorAuthority.BOARD_SEAT and action in {
            "execute_task",
            "write_github_commit",
            "mutate_production_db",
        }:
            raise ConstitutionalViolation(
                "Board seats are deliberative/voting identities without runtime execution privileges (LAW-002, ORG-003)."
            )

        if target_is_founder_assistant and actor_authority != ActorAuthority.FOUNDER:
            raise ConstitutionalViolation(
                "Founder Assistant belongs solely to the Founder; Workforce Manager and other actors "
                "cannot assign, modify, or invoke it (LAW-003, MGR-004)."
            )

        if action in {"approve_task", "approve_stage", "qa_certify", "approve_release"}:
            if authored_by_id and actor_id == authored_by_id:
                raise ConstitutionalViolation(
                    f"Actor {actor_id!r} cannot self-approve or self-QA work they authored (LAW-003, BDR-013)."
                )

        if action in {"override_board_veto", "amend_constitution", "promote_employee", "retire_skill"}:
            if actor_authority != ActorAuthority.FOUNDER:
                raise ConstitutionalViolation(
                    f"Action {action!r} requires explicit human Founder authority (LAW-002, ORG-007/009/016)."
                )

    @staticmethod
    def validate_board_veto_override(
        *,
        ceo_approved: bool,
        cto_approved: bool,
        vetoing_seats: set[str],
        founder_authorized: bool,
        immutable_reason: str,
    ) -> None:
        """Validate ORG-009: under CEO+CTO approval, eligible Finance/Risk/Quality veto may be Founder-overridden."""
        eligible_veto_seats = {"CFO", "CISO", "CQO", "finance", "risk", "quality"}
        if not founder_authorized:
            raise ConstitutionalViolation("Only the Founder may override a Board veto (ORG-009).")
        if not (ceo_approved and cto_approved):
            raise ConstitutionalViolation(
                "Founder Board veto override requires both CEO and CTO approval (ORG-009)."
            )
        ineligible = vetoing_seats - eligible_veto_seats
        if ineligible:
            raise ConstitutionalViolation(
                f"Veto from seat(s) {sorted(ineligible)} is not eligible for Finance/Risk/Quality override (ORG-009)."
            )
        if len(immutable_reason.strip()) < 12:
            raise BusinessRuleViolation(
                "Board veto override requires a substantive immutable evidence reason (>=12 chars)."
            )

    @staticmethod
    def validate_amendment(proposal: ConstitutionalAmendmentProposal) -> None:
        """Validate constitutional amendment voting, Founder ratification, and effective date (A29.06)."""
        if proposal.target_article_key in IMMUTABLE_LAW_IDS:
            raise ConstitutionalViolation(
                f"Constitutional law {proposal.target_article_key} is immutable and non-negotiable (A29.02)."
            )
        if proposal.target_article_key in PROTECTED_CONSTITUTIONAL_POLICIES:
            raise ConstitutionalViolation(
                f"Protected constitutional invariant {proposal.target_article_key!r} cannot be repealed (A29.02)."
            )
        if not proposal.founder_ratified:
            raise ConstitutionalViolation(
                "Constitutional amendments require explicit Founder ratification (A29.06)."
            )
        if proposal.board_total_seats < 5 or proposal.board_yes_votes < 4:
            raise ConstitutionalViolation(
                "Constitutional amendments require >=4/5 five-seat Board supermajority approval (A29.06)."
            )
        if proposal.version < 2:
            raise BusinessRuleViolation("Amended constitution version must increment (>= 2).")

    @classmethod
    def validate_emergency_procedure(cls, directive: EmergencyProcedureDirective) -> None:
        """Validate narrowly constrained emergency constitutional procedures (A29.07)."""
        if directive.authorized_by not in {ActorAuthority.FOUNDER, ActorAuthority.CEO}:
            raise ConstitutionalViolation(
                "Emergency procedures can only be triggered by Founder or chartered CEO (A29.07)."
            )
        if directive.mode == "revoke_ceo_charter" and directive.authorized_by != ActorAuthority.FOUNDER:
            raise ConstitutionalViolation("Only the Founder can revoke the CEO charter (ORG-013).")
        if directive.mode not in cls.ALLOWED_EMERGENCY_MODES:
            raise ConstitutionalViolation(
                f"Unsupported emergency mode {directive.mode!r}; emergency procedures cannot grant new privileges (A29.07)."
            )
        duration = directive.expires_at - directive.issued_at
        if duration <= timedelta(0) or duration > cls.MAX_EMERGENCY_DURATION:
            raise ConstitutionalViolation(
                "Emergency constitutional procedures must be strictly time-bounded (<= 24 hours) (A29.07)."
            )
