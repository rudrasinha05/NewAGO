"""Repository Protocols & Extracted Service Boundary Contracts (S03 A03.03, S05 A05.03/05.06, S14 A14.05)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from ago.domain.aggregates import GovernedTask, StrategicGoal, TenantOrganization, VirtualCreditLedger
from ago.domain.primitives import DomainMessageEnvelope, TenantId


@runtime_checkable
class TenantRepository(Protocol):
    async def get_by_id(self, tenant_id: TenantId) -> TenantOrganization | None: ...
    async def save(self, tenant: TenantOrganization) -> None: ...


@runtime_checkable
class GoalRepository(Protocol):
    async def get_by_id(self, tenant_id: TenantId, goal_id: str) -> StrategicGoal | None: ...
    async def save(self, goal: StrategicGoal) -> None: ...


@runtime_checkable
class TaskRepository(Protocol):
    async def get_by_id(self, tenant_id: TenantId, task_id: str) -> GovernedTask | None: ...
    async def list_by_project(self, tenant_id: TenantId, project_id: str) -> list[GovernedTask]: ...
    async def save(self, task: GovernedTask) -> None: ...


@runtime_checkable
class CreditLedgerRepository(Protocol):
    async def get_for_tenant(self, tenant_id: TenantId) -> VirtualCreditLedger | None: ...
    async def save(self, ledger: VirtualCreditLedger) -> None: ...


@runtime_checkable
class OutboxPublisherProtocol(Protocol):
    async def enqueue(self, envelope: DomainMessageEnvelope) -> None: ...


@dataclass(frozen=True, slots=True)
class ServiceExtractionContract:
    """Contract governing future extraction of a modular-monolith package into /services/<name> (A05.06, A14.05)."""

    service_slug: str
    owning_bounded_context: str
    sync_rest_prefix: str
    inbound_command_topics: tuple[str, ...]
    outbound_event_topics: tuple[str, ...]
    owns_tables: tuple[str, ...]


PLANNED_SERVICE_CONTRACTS: tuple[ServiceExtractionContract, ...] = (
    ServiceExtractionContract(
        service_slug="brain-gateway",
        owning_bounded_context="governance_constitution",
        sync_rest_prefix="/api/v1/brain",
        inbound_command_topics=("governance.evaluate_proposal", "brain.resolve_skill_gap"),
        outbound_event_topics=("governance.board_voted", "brain.skill_ceo_approved"),
        owns_tables=("constitution_dna", "board_seats", "skills", "skill_gaps"),
    ),
    ServiceExtractionContract(
        service_slug="workforce-orchestrator",
        owning_bounded_context="workforce_org",
        sync_rest_prefix="/api/v1/workforce",
        inbound_command_topics=("workforce.assign_stage", "projects.dispatch_task"),
        outbound_event_topics=("workforce.employee_assigned", "projects.task_attempt_started"),
        owns_tables=("departments", "employees", "projects", "project_modules", "stages", "tasks", "task_attempts", "approvals"),
    ),
    ServiceExtractionContract(
        service_slug="sandbox-runner",
        owning_bounded_context="quality_sandbox",
        sync_rest_prefix="/api/v1/sandbox",
        inbound_command_topics=("quality.run_isolated_tests", "quality.review_stage"),
        outbound_event_topics=("quality.sandbox_executed", "quality.independent_qa_decided"),
        owns_tables=("model_providers", "model_decisions", "qa_runs"),
    ),
    ServiceExtractionContract(
        service_slug="knowledge-memory",
        owning_bounded_context="memory_knowledge",
        sync_rest_prefix="/api/v1/knowledge",
        inbound_command_topics=("memory.store_record", "knowledge.propose_node"),
        outbound_event_topics=("memory.consolidated", "knowledge.node_verified"),
        owns_tables=("memory_records", "knowledge_nodes", "knowledge_edges"),
    ),
    ServiceExtractionContract(
        service_slug="delivery-github",
        owning_bounded_context="delivery_github",
        sync_rest_prefix="/api/v1/delivery",
        inbound_command_topics=("delivery.commit_verified_sha", "delivery.open_draft_pr"),
        outbound_event_topics=("delivery.github_commit_verified", "delivery.release_published"),
        owns_tables=("github_bindings", "releases", "bugs"),
    ),
    ServiceExtractionContract(
        service_slug="digital-twin",
        owning_bounded_context="observability_twin",
        sync_rest_prefix="/api/v1/digital-twin",
        inbound_command_topics=("twin.capture_snapshot", "twin.simulate_what_if"),
        outbound_event_topics=("twin.simulation_completed",),
        owns_tables=("digital_twin_snapshots", "calendar_events", "audit_logs"),
    ),
)
