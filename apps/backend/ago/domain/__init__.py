"""AGO Pure Domain Layer (S01, S02, S03, S14, S29).

Zero framework, HTTP, or database driver imports are permitted in `ago.domain`.
"""

from __future__ import annotations

from ago.domain.aggregates import (
    FailureCategory,
    GovernedTask,
    QualityGateVerdict,
    StrategicGoal,
    TenantOrganization,
    VirtualCreditLedger,
    WorkerState,
)
from ago.domain.constitution import (
    CONSTITUTIONAL_LAWS,
    IMMUTABLE_LAW_IDS,
    PROTECTED_CONSTITUTIONAL_POLICIES,
    ActorAuthority,
    ConstitutionalAmendmentProposal,
    ConstitutionalLaw,
    ConstitutionPolicyEngine,
    EmergencyProcedureDirective,
    PolicyTier,
)
from ago.domain.contexts import (
    BOUNDED_CONTEXTS,
    END_TO_END_GOVERNED_FLOW,
    BoundedContextSpec,
    is_context_dependency_allowed,
)
from ago.domain.contracts import (
    PLANNED_SERVICE_CONTRACTS,
    CreditLedgerRepository,
    GoalRepository,
    OutboxPublisherProtocol,
    ServiceExtractionContract,
    TaskRepository,
    TenantRepository,
)
from ago.domain.primitives import (
    AggregateRoot,
    BusinessRuleViolation,
    ConstitutionalViolation,
    DomainEvent,
    DomainException,
    DomainMessageEnvelope,
    Entity,
    EnvelopeKind,
    TenantId,
    TenantIsolationViolation,
    ValueObject,
    new_entity_id,
    utc_now,
)

__all__ = [
    "ActorAuthority",
    "AggregateRoot",
    "BOUNDED_CONTEXTS",
    "BoundedContextSpec",
    "BusinessRuleViolation",
    "CONSTITUTIONAL_LAWS",
    "ConstitutionPolicyEngine",
    "ConstitutionalAmendmentProposal",
    "ConstitutionalLaw",
    "ConstitutionalViolation",
    "CreditLedgerRepository",
    "DomainEvent",
    "DomainException",
    "DomainMessageEnvelope",
    "END_TO_END_GOVERNED_FLOW",
    "EmergencyProcedureDirective",
    "Entity",
    "EnvelopeKind",
    "FailureCategory",
    "GoalRepository",
    "GovernedTask",
    "IMMUTABLE_LAW_IDS",
    "OutboxPublisherProtocol",
    "PLANNED_SERVICE_CONTRACTS",
    "PROTECTED_CONSTITUTIONAL_POLICIES",
    "PolicyTier",
    "QualityGateVerdict",
    "ServiceExtractionContract",
    "StrategicGoal",
    "TaskRepository",
    "TenantId",
    "TenantIsolationViolation",
    "TenantOrganization",
    "TenantRepository",
    "ValueObject",
    "VirtualCreditLedger",
    "WorkerState",
    "is_context_dependency_allowed",
    "new_entity_id",
    "utc_now",
]
