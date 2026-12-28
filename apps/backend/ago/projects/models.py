"""Domain models for Prototype+Integration pipeline, 5-stage orchestration, and dynamic PM handover (PROJ-001..017)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_str(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class StageName(str, Enum):
    """Five dependent delivery stages (PROJ-002)."""

    DISCOVERY = "discovery"
    ARCHITECTURE = "architecture"
    IMPLEMENTATION = "implementation"
    QUALITY = "quality"
    RELEASE = "release"


STAGE_ORDER: tuple[StageName, ...] = (
    StageName.DISCOVERY,
    StageName.ARCHITECTURE,
    StageName.IMPLEMENTATION,
    StageName.QUALITY,
    StageName.RELEASE,
)


class PipelinePhase(str, Enum):
    """Fixed 9-phase project execution order enforced by PROJ-016."""

    REQUIREMENT_ANALYSIS = "requirement_analysis"
    ARCHITECTURE_AND_MODULE_PLANNING = "architecture_and_module_planning"
    FOUNDER_APPROVAL = "founder_approval"
    WORKING_PROTOTYPE = "working_prototype"
    INDIVIDUAL_MODULE_DEVELOPMENT = "individual_module_development"
    MODULE_TESTING_AND_QA = "module_testing_and_qa"
    MODULE_INTEGRATION = "module_integration"
    COMPLETE_REGRESSION_TESTING = "complete_regression_testing"
    FINAL_PRODUCT_VERIFICATION = "final_product_verification"


PIPELINE_PHASE_ORDER: tuple[PipelinePhase, ...] = (
    PipelinePhase.REQUIREMENT_ANALYSIS,
    PipelinePhase.ARCHITECTURE_AND_MODULE_PLANNING,
    PipelinePhase.FOUNDER_APPROVAL,
    PipelinePhase.WORKING_PROTOTYPE,
    PipelinePhase.INDIVIDUAL_MODULE_DEVELOPMENT,
    PipelinePhase.MODULE_TESTING_AND_QA,
    PipelinePhase.MODULE_INTEGRATION,
    PipelinePhase.COMPLETE_REGRESSION_TESTING,
    PipelinePhase.FINAL_PRODUCT_VERIFICATION,
)


class ProjectFailureCategory(str, Enum):
    """Explicit failure classifications required by PROJ-008 and ACC-128."""

    NONE = "none"
    BOARD_DENIAL = "board_denial"
    ENGINEERING_CANDIDATE_INVALID = "engineering_candidate_invalid"
    QA_FAIL = "qa_fail"
    TIMEOUT = "timeout"
    CREDIT_EXHAUSTED = "credit_exhausted"
    UNSTAFFED = "unstaffed"
    UNKNOWN_EXTERNAL_OUTCOME = "unknown_external_outcome"


class StageStatus(str, Enum):
    LOCKED = "locked"
    READY = "ready"
    RUNNING = "running"
    FOUNDER_NEEDED = "founder_needed"
    BLOCKED = "blocked"
    FAILED = "failed"
    COMPLETED = "completed"


class ProjectRunStatus(str, Enum):
    QUEUED = "queued"
    ACTIVE = "active"
    FOUNDER_NEEDED = "founder_needed"
    BLOCKED = "blocked"
    FAILED = "failed"
    COMPLETED = "completed"


class ProjectLifecycleTracks(BaseModel):
    """Five separate lifecycle tracks required by PROJ-013 (no synthetic revenue BDR-007)."""

    development_status: Literal[
        "queued", "discovery", "architecture", "awaiting_module_approval", "prototyping", "integrating_modules", "code_complete"
    ] = "queued"
    internal_review_status: Literal[
        "not_started", "board_review", "stage_qa_in_progress", "regression_verified", "final_qa_passed", "review_failed"
    ] = "not_started"
    release_status: Literal[
        "not_verified", "awaiting_founder_release", "released", "rolled_back"
    ] = "not_verified"
    maintenance_status: Literal[
        "not_active", "monitoring", "bug_repair_in_progress", "healthy"
    ] = "not_active"
    commercial_status: Literal[
        "no_verified_income", "pilot_hypothesis", "verified_revenue_recorded"
    ] = "no_verified_income"
    verified_income_amount: float = 0.0


class ProjectFileEntry(BaseModel):
    """Source, test, or doc file belonging to a prototype or module candidate."""

    path: str
    content: str
    kind: Literal["source", "test", "doc"] = "source"
    sha256: str = ""

    def model_post_init(self, __context: object) -> None:
        if not self.sha256:
            self.sha256 = sha256_str(self.content)


class ModuleSpec(BaseModel):
    """Single module unit (e.g. M01..M13) inside a Prototype+Integration plan (PROJ-014, PROJ-016)."""

    module_id: str
    title: str
    priority: Literal["P0", "P1", "P2"] = "P0"
    description: str
    order_index: int = 0
    status: Literal["planned", "approved", "in_progress", "qa_failed", "integrated"] = "planned"
    attempts_count: int = 0
    integrated_snapshot_version: Optional[int] = None
    sandbox_run_id: Optional[str] = None
    qa_receipt_id: Optional[str] = None
    added_files: List[str] = Field(default_factory=list)


class IntegratedSourceSnapshot(BaseModel):
    """Append-only immutable integrated source+test version after prototype or module integration (PROJ-014, PROJ-016)."""

    version: int = Field(ge=0)
    unit_id: str
    files: Dict[str, ProjectFileEntry] = Field(default_factory=dict)
    tree_sha256: str
    sandbox_run_id: str
    qa_receipt_id: str
    tests_ran: int = Field(ge=1)
    integrated_by_pm_id: str
    created_at: str = Field(default_factory=utc_now_iso)


class TaskAttemptRecord(BaseModel):
    """Immutable execution attempt record preserving historical failures across recoveries (PROJ-009)."""

    attempt_id: str = Field(default_factory=lambda: str(uuid4()))
    attempt_number: int = Field(ge=1)
    stage_name: StageName
    module_id: Optional[str] = None
    worker_employee_id: str
    approved_by_chain: List[str] = Field(default_factory=list)
    status: Literal["running", "succeeded", "failed", "unknown_external_outcome"]
    failure_category: ProjectFailureCategory = ProjectFailureCategory.NONE
    artifact_summary: str = ""
    artifact_sha256: Optional[str] = None
    sandbox_run_id: Optional[str] = None
    qa_receipt_id: Optional[str] = None
    qa_verdict: Optional[Literal["PASS", "FAIL"]] = None
    lease_expires_at: Optional[str] = None
    started_at: str = Field(default_factory=utc_now_iso)
    finished_at: Optional[str] = None


class BoardSeatVote(BaseModel):
    """Individual vote from one of the 5 Founder-appointed Board seats (ORG-003, ORG-008)."""

    seat: Literal["CEO", "CTO", "CFO", "CISO", "CQO"]
    employee_id: str
    vote: Literal["APPROVE", "DENY"]
    reason: str
    scope: str


class BoardReviewReceipt(BaseModel):
    """Full 5-seat Board debate & vote record with veto/override eligibility (ORG-008..011)."""

    review_id: str = Field(default_factory=lambda: str(uuid4()))
    project_id: str
    stage_name: StageName
    revision_number: int = Field(default=0, ge=0)
    approved: bool
    votes: List[BoardSeatVote] = Field(default_factory=list)
    denying_seats: List[str] = Field(default_factory=list)
    founder_override_eligible: bool = False
    founder_overridden: bool = False
    founder_override_reason: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)


class StageRecord(BaseModel):
    """Durable state for one of the 5 dependent project stages (PROJ-002, PROJ-011)."""

    name: StageName
    depends_on: Optional[StageName] = None
    status: StageStatus = StageStatus.LOCKED
    assigned_worker_id: Optional[str] = None
    qa_reviewer_id: Optional[str] = None
    hierarchy_approved: bool = False
    approval_chain: List[str] = Field(default_factory=list)
    board_revisions_used: int = 0
    rework_attempts_used: int = 0
    latest_sandbox_run_id: Optional[str] = None
    latest_qa_receipt_id: Optional[str] = None
    latest_qa_verdict: Optional[Literal["PASS", "FAIL"]] = None
    failure_category: ProjectFailureCategory = ProjectFailureCategory.NONE
    attempts: List[TaskAttemptRecord] = Field(default_factory=list)


class ProposedTeamNotice(BaseModel):
    """Informational team shortlist notice that NEVER self-activates into an executable task (PROJ-003, PROJ-004)."""

    role: str
    suggested_employee_id: str
    reason: str
    is_executable_task: Literal[False] = False


class PMHandoverContext(BaseModel):
    """Continuously updated project state synced to the backup PM for lossless handover (PROJ-015, PROJ-017)."""

    project_id: str
    active_pm_id: str
    backup_pm_id: Optional[str] = None
    current_stage: StageName
    current_phase: PipelinePhase
    scope_statement: str
    module_plan_approved: bool = False
    integrated_modules: List[str] = Field(default_factory=list)
    pending_modules: List[str] = Field(default_factory=list)
    latest_snapshot_version: Optional[int] = None
    open_blockers: List[str] = Field(default_factory=list)
    handover_count: int = 0
    last_synced_at: str = Field(default_factory=utc_now_iso)


class PMHandoverReceipt(BaseModel):
    """Immutable audit record of an automatic lossless PM handover (PROJ-015, PROJ-017)."""

    handover_id: str = Field(default_factory=lambda: str(uuid4()))
    project_id: str
    previous_pm_id: str
    new_active_pm_id: str
    new_backup_pm_id: Optional[str] = None
    reason: str
    preserved_approvals_count: int
    preserved_snapshots_count: int
    preserved_events_count: int
    context_sha256: str
    handed_over_at: str = Field(default_factory=utc_now_iso)


class ProjectEventLog(BaseModel):
    """Timestamped durable event keeping the Founder informed of work, blockers, retries, and QA (PROJ-007)."""

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    seq: int
    project_id: str
    event_type: str
    actor_id: str
    stage_name: Optional[StageName] = None
    module_id: Optional[str] = None
    summary: str
    created_at: str = Field(default_factory=utc_now_iso)


class ProjectRecord(BaseModel):
    """Complete durable aggregate for an AGO software project (PROJ-001..017)."""

    project_id: str = Field(default_factory=lambda: f"proj-{uuid4().hex[:10]}")
    tenant_id: str = "default-tenant"
    title: str
    brief: str
    goal: str
    scope_statement: str
    complexity_tier: Literal["low", "medium", "high"] = "medium"
    domain_tags: List[str] = Field(default_factory=list)
    status: ProjectRunStatus = ProjectRunStatus.QUEUED
    current_stage: StageName = StageName.DISCOVERY
    current_phase: PipelinePhase = PipelinePhase.REQUIREMENT_ANALYSIS
    active_pm_id: str
    backup_pm_id: Optional[str] = None
    pm_selection_reason: str = ""
    proposed_team_notices: List[ProposedTeamNotice] = Field(default_factory=list)
    stages: Dict[StageName, StageRecord] = Field(default_factory=dict)
    module_plan: List[ModuleSpec] = Field(default_factory=list)
    module_plan_approved_by_founder: bool = False
    module_plan_approved_at: Optional[str] = None
    prototype_integrated: bool = False
    integrated_snapshots: List[IntegratedSourceSnapshot] = Field(default_factory=list)
    board_reviews: List[BoardReviewReceipt] = Field(default_factory=list)
    handover_context: PMHandoverContext
    handover_history: List[PMHandoverReceipt] = Field(default_factory=list)
    lifecycle: ProjectLifecycleTracks = Field(default_factory=ProjectLifecycleTracks)
    virtual_credit_budget: float = 1000.0
    virtual_credits_used: float = 0.0
    failure_category: ProjectFailureCategory = ProjectFailureCategory.NONE
    events: List[ProjectEventLog] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class EmployeeProfile(BaseModel):
    """Stored AI employee profile used for dynamic PM & specialist staffing (PROJ-003, PROJ-015, PROJ-017, ORG-016)."""

    employee_id: str
    name: str
    designation: str
    role_category: Literal["CEO", "DEPT_HEAD", "PM", "ENGINEER", "QA", "BOARD", "FOUNDER_ASSISTANT"]
    reports_to_id: str
    domains: List[str] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    seniority_level: int = Field(default=3, ge=1, le=5)
    qa_pass_rate: float = Field(default=0.85, ge=0.0, le=1.0)
    completed_projects: int = Field(default=0, ge=0)
    active_projects_count: int = Field(default=0, ge=0)
    max_concurrent_projects: int = Field(default=3, ge=1)
    available: bool = True
    has_engineering_write_flag: bool = False
    is_founder_assistant: bool = False


class PromotionProposal(BaseModel):
    """Pending employee designation/promotion change requiring explicit Founder approval (PROJ-017, ORG-016)."""

    proposal_id: str = Field(default_factory=lambda: f"promo-{uuid4().hex[:8]}")
    employee_id: str
    previous_designation: str
    proposed_designation: str
    previous_role_category: str
    proposed_role_category: Literal["DEPT_HEAD", "PM", "ENGINEER", "QA"]
    proposed_reports_to_id: str
    proposed_by_id: str
    justification: str
    status: Literal["pending_founder_approval", "approved", "rejected"] = "pending_founder_approval"
    decided_by_founder_id: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
    decided_at: Optional[str] = None
