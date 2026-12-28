"""Core Tenant-Scoped Domain Aggregates & Invariants (S01 A01.06, S03 A03.04, QA-003, BUS-001)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from ago.domain.constitution import ActorAuthority, ConstitutionPolicyEngine
from ago.domain.primitives import (
    AggregateRoot,
    BusinessRuleViolation,
    ConstitutionalViolation,
    TenantId,
)


class WorkerState(StrEnum):
    """Truthful persisted employee/task states (ACC-22, VIS-006)."""

    IDLE = "idle"
    PROPOSED = "proposed"
    WAITING = "waiting"
    RUNNING = "running"
    FAILED = "failed"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"
    COMPLETED = "completed"


class FailureCategory(StrEnum):
    """Distinct failure classifications required by PROJ-008."""

    NONE = "none"
    BOARD_DENIAL = "board_denial"
    ENGINEERING_CANDIDATE_INVALID = "engineering_candidate_invalid"
    QA_FAIL = "qa_fail"
    TIMEOUT = "timeout"
    CREDIT_EXHAUSTED = "credit_exhausted"
    UNSTAFFED = "unstaffed"
    UNKNOWN_OUTCOME = "unknown_outcome"


@dataclass
class TenantOrganization(AggregateRoot):
    """Tenant organization root aggregate (S03 A03.04)."""

    slug: str = ""
    display_name: str = ""
    founder_user_id: str = ""
    operating_mode: str = "normal"  # normal | maintenance | emergency_paused

    def __post_init__(self) -> None:
        if not self.slug.strip() or not self.display_name.strip():
            raise BusinessRuleViolation("TenantOrganization requires non-empty slug and display_name.")


@dataclass
class StrategicGoal(AggregateRoot):
    """Tenant-scoped company or project goal (S03 A03.04, S23 A23.01)."""

    title: str = ""
    brief: str = ""
    horizon: str = "project"  # lifetime | five_year | annual | quarterly | monthly | weekly | project
    created_by_id: str = ""
    approved_for_planning: bool = False

    def activate_for_planning(self, *, approver_id: str, authority: ActorAuthority) -> None:
        if authority not in {ActorAuthority.FOUNDER, ActorAuthority.CEO}:
            raise ConstitutionalViolation("Only Founder or chartered CEO may activate a StrategicGoal.")
        self.approved_for_planning = True
        self.version += 1
        self.record_event(
            event_type="planning.goal_activated",
            bounded_context="strategy_planning",
            payload={"goal_id": self.id, "approver_id": approver_id, "horizon": self.horizon},
        )


@dataclass(frozen=True, slots=True)
class QualityGateVerdict:
    """Immutable QA gate decision enforcing QA-002/QA-003/BDR-013."""

    qa_run_id: str
    reviewer_employee_id: str
    author_employee_id: str
    executed_test_count: int
    failed_test_count: int
    timed_out: bool
    network_disabled: bool
    non_root_uid: int
    passed: bool
    source_sha256: str

    def __post_init__(self) -> None:
        ConstitutionPolicyEngine.enforce_separation_of_powers(
            actor_id=self.reviewer_employee_id,
            actor_authority=ActorAuthority.INDEPENDENT_QA,
            action="qa_certify",
            authored_by_id=self.author_employee_id,
        )
        if self.passed:
            if self.executed_test_count <= 0:
                raise ConstitutionalViolation(
                    "Zero-test execution can never pass software QA acceptance (LAW-004, QA-003)."
                )
            if self.failed_test_count > 0 or self.timed_out:
                raise ConstitutionalViolation(
                    "Failed or timed-out test execution can never be marked QA PASS (LAW-004, QA-003)."
                )
            if not self.network_disabled or self.non_root_uid == 0:
                raise ConstitutionalViolation(
                    "QA PASS requires isolated non-root --network none sandbox execution (QA-002)."
                )


@dataclass
class GovernedTask(AggregateRoot):
    """Tenant-scoped governed task implementing goal -> plan -> approval -> execution -> QA -> audit."""

    project_id: str = ""
    stage_name: str = "discovery"
    module_code: str | None = None
    title: str = ""
    author_id: str = ""
    assignee_employee_id: str | None = None
    state: WorkerState = WorkerState.PROPOSED
    approved_by_id: str | None = None
    active_attempt_number: int = 0
    failure_category: FailureCategory = FailureCategory.NONE
    qa_passed: bool = False
    integrated_files: frozenset[str] = field(default_factory=frozenset)

    def authorize_start(
        self,
        *,
        approver_id: str,
        approver_authority: ActorAuthority,
        assignee_employee_id: str,
    ) -> None:
        """Authorize task execution via independent hierarchy approval (PROJ-004, BDR-013)."""
        if not assignee_employee_id.strip():
            raise BusinessRuleViolation("Cannot authorize an unstaffed task without a real employee.")
        ConstitutionPolicyEngine.enforce_separation_of_powers(
            actor_id=approver_id,
            actor_authority=approver_authority,
            action="approve_task",
            authored_by_id=assignee_employee_id,
        )
        self.approved_by_id = approver_id
        self.assignee_employee_id = assignee_employee_id
        self.state = WorkerState.WAITING
        self.failure_category = FailureCategory.NONE
        self.version += 1
        self.record_event(
            event_type="projects.task_authorized",
            bounded_context="execution_projects",
            payload={
                "task_id": self.id,
                "project_id": self.project_id,
                "approver_id": approver_id,
                "assignee_employee_id": assignee_employee_id,
            },
        )

    def begin_attempt(self, *, candidate_paths: set[str] | None = None) -> int:
        """Start a persisted execution attempt (VIS-002, VIS-007, PROJ-016 no-overwrite rule)."""
        if self.approved_by_id is None or self.assignee_employee_id is None:
            raise ConstitutionalViolation(
                "Suggested assignees never run without independent task authorization (PROJ-004)."
            )
        if self.state == WorkerState.UNKNOWN:
            raise BusinessRuleViolation(
                "Unknown external outcome cannot be replayed blindly; reconcile first (ACC-128)."
            )
        if candidate_paths:
            overwritten = candidate_paths & set(self.integrated_files)
            if overwritten:
                raise BusinessRuleViolation(
                    f"Module candidate cannot overwrite already-integrated files {sorted(overwritten)} (PROJ-016)."
                )
        self.active_attempt_number += 1
        self.state = WorkerState.RUNNING
        self.version += 1
        self.record_event(
            event_type="projects.task_attempt_started",
            bounded_context="execution_projects",
            payload={
                "task_id": self.id,
                "attempt": self.active_attempt_number,
                "assignee_employee_id": self.assignee_employee_id,
            },
        )
        return self.active_attempt_number

    def record_failure(self, category: FailureCategory, *, reason: str) -> None:
        if category == FailureCategory.NONE:
            raise BusinessRuleViolation("Failure record requires a concrete FailureCategory (PROJ-008).")
        self.failure_category = category
        self.state = (
            WorkerState.UNKNOWN
            if category == FailureCategory.UNKNOWN_OUTCOME
            else WorkerState.FAILED
        )
        self.qa_passed = False
        self.version += 1
        self.record_event(
            event_type="projects.task_attempt_failed",
            bounded_context="execution_projects",
            payload={"task_id": self.id, "category": str(category), "reason": reason},
        )

    def complete_with_qa(self, verdict: QualityGateVerdict) -> None:
        """Complete task only when backed by an independent passing QualityGateVerdict (PROJ-011)."""
        if self.state != WorkerState.RUNNING:
            raise BusinessRuleViolation("Only a RUNNING task attempt can be completed by QA.")
        if not verdict.passed:
            self.record_failure(FailureCategory.QA_FAIL, reason=f"QA run {verdict.qa_run_id} failed.")
            return
        self.qa_passed = True
        self.state = WorkerState.COMPLETED
        self.failure_category = FailureCategory.NONE
        self.version += 1
        self.record_event(
            event_type="projects.task_completed_verified",
            bounded_context="execution_projects",
            payload={
                "task_id": self.id,
                "qa_run_id": verdict.qa_run_id,
                "source_sha256": verdict.source_sha256,
            },
        )


@dataclass
class VirtualCreditLedger(AggregateRoot):
    """Tenant virtual AI credit ledger — explicitly NOT real currency (S24, BUS-001)."""

    budget_credits: int = 0
    consumed_credits: int = 0
    is_real_currency: bool = False

    def __post_init__(self) -> None:
        if self.is_real_currency:
            raise ConstitutionalViolation(
                "Virtual AI credits must never be marked as real currency or money (LAW-005, BUS-001)."
            )
        if self.budget_credits < 0 or self.consumed_credits < 0:
            raise BusinessRuleViolation("Virtual credit balances cannot be negative.")

    @property
    def remaining_credits(self) -> int:
        return max(0, self.budget_credits - self.consumed_credits)

    def spend(self, amount: int, *, model_decision_id: str) -> None:
        if amount < 0:
            raise BusinessRuleViolation("Credit spend amount must be non-negative.")
        if self.consumed_credits + amount > self.budget_credits:
            raise BusinessRuleViolation(
                f"Virtual credit budget exhausted ({self.consumed_credits + amount} > {self.budget_credits})."
            )
        self.consumed_credits += amount
        self.version += 1
        self.record_event(
            event_type="economics.credits_spent",
            bounded_context="economics_marketplace",
            payload={
                "amount": amount,
                "remaining_credits": self.remaining_credits,
                "model_decision_id": model_decision_id,
                "is_real_currency": False,
            },
        )
