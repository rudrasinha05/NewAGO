"""DDD Bounded Context Catalog, Aggregates, Event Flows & Cross-Context Transaction Rules (S01-S03, S14)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BoundedContextSpec:
    """Formal specification of an AGO DDD bounded context (A03.01..A03.07, A14.01)."""

    context_id: str
    title: str
    aggregates: tuple[str, ...]
    entities: tuple[str, ...]
    value_objects: tuple[str, ...]
    published_events: tuple[str, ...]
    allowed_upstream_contexts: tuple[str, ...]
    consistency_boundary: str


BOUNDED_CONTEXTS: dict[str, BoundedContextSpec] = {
    "identity": BoundedContextSpec(
        context_id="identity",
        title="Identity, Tenancy, RBAC & Signed Sessions",
        aggregates=("TenantOrganization", "UserPrincipalAccount", "SignedSession"),
        entities=("RoleBinding",),
        value_objects=("TenantId", "PermissionScope", "SessionFingerprint"),
        published_events=("identity.tenant_registered", "identity.session_revoked"),
        allowed_upstream_contexts=(),
        consistency_boundary="Strong transactional consistency per tenant identity mutation.",
    ),
    "governance_constitution": BoundedContextSpec(
        context_id="governance_constitution",
        title="Corporate Constitution, Organizational DNA & 5-Seat Board",
        aggregates=("ConstitutionCharter", "OrganizationalDnaProfile", "BoardDeliberation", "CeoCharter"),
        entities=("BoardSeatVote", "ConstitutionalAmendment"),
        value_objects=("PolicyTier", "VetoOverrideReceipt", "CharterBudgetCap"),
        published_events=(
            "governance.board_voted",
            "governance.veto_overridden",
            "governance.ceo_charter_revoked",
        ),
        allowed_upstream_contexts=("identity",),
        consistency_boundary="Strong consistency on vote/veto ledger; eventual delivery via outbox.",
    ),
    "workforce_org": BoundedContextSpec(
        context_id="workforce_org",
        title="Organizational OS, Hierarchy, Workforce Manager & Agent State",
        aggregates=("Department", "AiEmployee", "WorkforceAssignment", "FounderAssistant"),
        entities=("EmployeeHistoryEntry", "HierarchyProposalRow", "PsychologySignal"),
        value_objects=("WorkerLifecycleState", "ReportingLine", "ModelRoutingChoice"),
        published_events=(
            "workforce.employee_assigned",
            "workforce.hierarchy_proposed",
            "workforce.manager_report_filed",
        ),
        allowed_upstream_contexts=("identity", "governance_constitution"),
        consistency_boundary="Strong consistency on Founder-approved reporting lines (ORG-016).",
    ),
    "brain_skills": BoundedContextSpec(
        context_id="brain_skills",
        title="Company Brain, Meta Brain & 21-Domain Sourced Skill Library",
        aggregates=("SkillGuide", "SkillGapRecord", "MetaBrainSnapshot"),
        entities=("SkillUsageReceipt", "EvolutionProposal"),
        value_objects=("SkillDomain", "LicenseAttribution"),
        published_events=("brain.skill_gap_detected", "brain.skill_ceo_approved", "brain.meta_recommendation"),
        allowed_upstream_contexts=("identity", "governance_constitution", "workforce_org"),
        consistency_boundary="Strong consistency per skill approval; eventual aggregation for QA pass rates.",
    ),
    "strategy_planning": BoundedContextSpec(
        context_id="strategy_planning",
        title="Multi-Level Strategic Planning & Organizational Calendar",
        aggregates=("StrategicGoal", "MultiHorizonPlan", "CalendarSchedule"),
        entities=("PlanStep", "FreezeWindow"),
        value_objects=("PlanningHorizon", "QuietHoursWindow"),
        published_events=("planning.goal_activated", "planning.replan_committed"),
        allowed_upstream_contexts=("identity", "governance_constitution", "workforce_org"),
        consistency_boundary="Strong consistency within plan graph; async feedback from QA outcomes (A23.05).",
    ),
    "execution_projects": BoundedContextSpec(
        context_id="execution_projects",
        title="Multi-Project Prototype+Integration Pipeline, Tasks & Approvals",
        aggregates=("Project", "ProjectModuleUnit", "ProjectStage", "GovernedTask", "ApprovalChain"),
        entities=("TaskAttempt", "PmHandoverRecord"),
        value_objects=("FailureClassification", "SourceTreeDigest", "LeaseToken"),
        published_events=(
            "projects.module_plan_approved",
            "projects.task_attempt_started",
            "projects.task_attempt_finished",
            "projects.module_integrated",
        ),
        allowed_upstream_contexts=(
            "identity",
            "governance_constitution",
            "workforce_org",
            "brain_skills",
            "strategy_planning",
        ),
        consistency_boundary=(
            "Append-only task_attempts and module integration versions; cross-context side effects "
            "dispatched asynchronously via events_outbox (A03.07)."
        ),
    ),
    "quality_sandbox": BoundedContextSpec(
        context_id="quality_sandbox",
        title="Multi-Provider AI Authoring & Isolated Docker QA Sandbox",
        aggregates=("ModelProviderBinding", "ModelRoutingDecision", "IsolatedQaRun"),
        entities=("CandidateFileCheck", "SourceRepairAttempt"),
        value_objects=("SandboxResourceCaps", "QaVerdict"),
        published_events=("quality.sandbox_executed", "quality.independent_qa_decided"),
        allowed_upstream_contexts=(
            "identity",
            "governance_constitution",
            "workforce_org",
            "brain_skills",
            "execution_projects",
        ),
        consistency_boundary="Immutable QA receipts per candidate SHA; never mutates trusted source directly.",
    ),
    "delivery_github": BoundedContextSpec(
        context_id="delivery_github",
        title="Governed GitHub Adapter, Versioning, Releases & Bug Lifecycle",
        aggregates=("GitHubRepoBinding", "ProductRelease", "BugReport"),
        entities=("ExactParentCommitReceipt", "DraftPullRequestReceipt"),
        value_objects=("VerificationStatus", "RollbackPlan"),
        published_events=("delivery.github_commit_verified", "delivery.release_published"),
        allowed_upstream_contexts=(
            "identity",
            "governance_constitution",
            "execution_projects",
            "quality_sandbox",
        ),
        consistency_boundary="No-blind-retry external writes reconciled via durable receipts (ACC-128, GIT-006).",
    ),
    "memory_knowledge": BoundedContextSpec(
        context_id="memory_knowledge",
        title="Scoped Vector Memory & Enterprise Knowledge Graph",
        aggregates=("ControlledMemoryRecord", "KnowledgeGraphNode"),
        entities=("KnowledgeGraphEdge",),
        value_objects=("MemoryScope", "EdgeRelationType", "ProvenanceRef"),
        published_events=("knowledge.node_verified", "memory.consolidated"),
        allowed_upstream_contexts=("identity", "governance_constitution", "workforce_org"),
        consistency_boundary="Eventually consistent projection from audited work receipts (A09.06, A31.08).",
    ),
    "economics_marketplace": BoundedContextSpec(
        context_id="economics_marketplace",
        title="Virtual Credit Economics & Internal Asset Marketplace",
        aggregates=("VirtualCreditLedger", "MarketplaceAsset"),
        entities=("CreditConsumptionEntry", "AssetReuseGrant"),
        value_objects=("VirtualCreditAmount",),
        published_events=("economics.credits_reserved", "economics.budget_exhausted", "marketplace.asset_published"),
        allowed_upstream_contexts=("identity", "governance_constitution", "workforce_org"),
        consistency_boundary="Strong ledger balance invariant per tenant/department; strictly non-monetary (BUS-001).",
    ),
    "observability_twin": BoundedContextSpec(
        context_id="observability_twin",
        title="Enterprise Analytics, Tamper-Aware Audit & Digital Twin",
        aggregates=("AuditHashChainEntry", "DigitalTwinSnapshot"),
        entities=("WhatIfScenarioRun",),
        value_objects=("HashChainDigest", "UncertaintyInterval"),
        published_events=("twin.simulation_completed", "audit.entry_sealed"),
        allowed_upstream_contexts=(
            "identity",
            "governance_constitution",
            "workforce_org",
            "execution_projects",
            "economics_marketplace",
        ),
        consistency_boundary="Read-only evidence snapshots; simulations never mutate production state (A27.02, A27.07).",
    ),
    "communication_bus": BoundedContextSpec(
        context_id="communication_bus",
        title="Durable Inbox/Outbox Message Bus, Employee Popups & API Platform",
        aggregates=("OutboxRecord", "EmployeeWorkNotification", "WebhookSubscription"),
        entities=("EmployeeNotificationCursor",),
        value_objects=("DomainMessageEnvelope",),
        published_events=("bus.dead_letter_parked",),
        allowed_upstream_contexts=("identity", "governance_constitution"),
        consistency_boundary="At-least-once durable outbox relay with consumer idempotency keys (A08.02, A08.03).",
    ),
}

END_TO_END_GOVERNED_FLOW: tuple[str, ...] = (
    "1. goal (strategy_planning: Founder brief persisted as tenant-scoped StrategicGoal)",
    "2. plan (execution_projects: Prototype + M01..Mn module plan & dependency graph)",
    "3. approval (governance_constitution & execution_projects: hierarchy + 5-seat Board + Founder module approval)",
    "4. execution (quality_sandbox & execution_projects: Workforce Manager model routing + staged code generation)",
    "5. qa (quality_sandbox: isolated non-root --network none Docker test run + independent AI QA verdict)",
    "6. audit (observability_twin & communication_bus: hash-chained audit_logs + durable employee_work_events)",
)


def is_context_dependency_allowed(downstream: str, upstream: str) -> bool:
    """Check S03/S14 bounded context dependency DAG."""
    if downstream == upstream:
        return True
    spec = BOUNDED_CONTEXTS.get(downstream)
    if spec is None:
        return False
    return upstream in spec.allowed_upstream_contexts
