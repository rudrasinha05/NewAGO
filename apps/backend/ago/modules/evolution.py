"""S26/ACC-26 Evolution & Safe Improvement Module for AGO.

Handles observation intake (QA findings, failures, bottlenecks), bounded policy
improvement proposals (explicitly forbidding silent code writes), baseline vs
candidate experiment tracking, and mandatory human review/approval/rollback.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain import BusinessRuleViolation, ConstitutionalViolation, TenantIsolationViolation

_MODULE = "evolution"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class EvolutionRecord(BaseModel):
    """Backward-compatible evolution log record."""

    generation: int
    mutation_type: str
    description: str
    tenant_id: str = "default"
    timestamp: str = Field(default_factory=_now_iso)


class EvolutionObservation(BaseModel):
    observation_id: str = Field(default_factory=lambda: _new_id("evo-obs"))
    tenant_id: str = "default"
    category: Literal["qa_failure", "runtime_failure", "bottleneck", "policy_drift", "user_feedback"]
    source_id: str
    summary: str
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    metrics: dict[str, float] = Field(default_factory=dict)
    created_at: str = Field(default_factory=_now_iso)


class PolicyProposal(BaseModel):
    proposal_id: str = Field(default_factory=lambda: _new_id("evo-prop"))
    tenant_id: str = "default"
    title: str
    target_policy_key: str
    proposed_change: dict[str, Any]
    previous_value: dict[str, Any] = Field(default_factory=dict)
    observation_ids: list[str] = Field(default_factory=list)
    bounded_scope: str = "policy_parameter_only"
    allows_silent_code_write: Literal[False] = False
    status: str = "draft"
    proposer_id: str
    reviewer_id: str | None = None
    review_note: str | None = None
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


class ExperimentRun(BaseModel):
    experiment_id: str = Field(default_factory=lambda: _new_id("evo-exp"))
    tenant_id: str = "default"
    proposal_id: str
    metric_name: str
    baseline_value: float
    candidate_value: float
    delta: float = 0.0
    delta_percent: float = 0.0
    sample_size: int = Field(default=1, ge=1)
    verdict: str = "neutral"
    recorded_at: str = Field(default_factory=_now_iso)


class EvolutionAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: _new_id("evo-aud"))
    tenant_id: str
    entity_id: str
    action: str
    actor_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=_now_iso)


PROTECTED_POLICY_PREFIXES = ("constitution.", "security.auth.", "rbac.root.")


def _fetch_any_tenant(record_kind: str, record_id: str) -> dict[str, Any] | None:
    row = pg_store.fetch_one(
        "SELECT payload FROM module_records WHERE module_name = %s AND record_kind = %s AND record_id = %s LIMIT 1",
        (_MODULE, record_kind, str(record_id)),
    )
    return dict(row["payload"]) if row else None


class EvolutionRepository:
    """Thread-safe tenant-scoped safe evolution repository (PostgreSQL-backed)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _get_proposal_raw(self, tenant_id: str, proposal_id: str) -> PolicyProposal:
        data = pg_store.get_record(tenant_id, _MODULE, "proposal", proposal_id)
        if data is None:
            other = _fetch_any_tenant("proposal", proposal_id)
            if other is not None:
                self._assert_tenant(other.get("tenant_id", ""), tenant_id, proposal_id)
            raise BusinessRuleViolation(f"Proposal '{proposal_id}' not found")
        return PolicyProposal.model_validate(data)

    def _log(self, tenant_id: str, entity_id: str, action: str, actor_id: str, details: dict[str, Any]) -> None:
        entry = EvolutionAuditEntry(
            tenant_id=tenant_id,
            entity_id=entity_id,
            action=action,
            actor_id=actor_id,
            details=details,
        )
        pg_store.upsert_record(tenant_id, _MODULE, "audit", entry.audit_id, entry.model_dump(mode="json"))

    def record_observation(self, obs: EvolutionObservation) -> EvolutionObservation:
        with self._lock:
            pg_store.upsert_record(obs.tenant_id, _MODULE, "observation", obs.observation_id, obs.model_dump(mode="json"))
            self._log(
                obs.tenant_id,
                obs.observation_id,
                "observation_recorded",
                obs.source_id,
                {"category": obs.category, "severity": obs.severity},
            )
            return obs.model_copy(deep=True)

    def create_proposal(self, prop: PolicyProposal) -> PolicyProposal:
        with self._lock:
            if prop.target_policy_key.startswith(PROTECTED_POLICY_PREFIXES):
                raise ConstitutionalViolation(
                    f"Evolution cannot modify protected policy key '{prop.target_policy_key}'"
                )
            if "code_patch" in prop.proposed_change or "exec_script" in prop.proposed_change:
                raise ConstitutionalViolation(
                    "Silent code writes are forbidden in evolution proposals; policy parameters only"
                )
            pg_store.upsert_record(prop.tenant_id, _MODULE, "proposal", prop.proposal_id, prop.model_dump(mode="json"))
            self._log(
                prop.tenant_id,
                prop.proposal_id,
                "proposal_created",
                prop.proposer_id,
                {"target_policy_key": prop.target_policy_key},
            )
            return prop.model_copy(deep=True)

    def record_experiment(
        self,
        tenant_id: str,
        proposal_id: str,
        metric_name: str,
        baseline_value: float,
        candidate_value: float,
        sample_size: int,
        higher_is_better: bool = True,
    ) -> ExperimentRun:
        with self._lock:
            prop = self._get_proposal_raw(tenant_id, proposal_id)

            delta = round(candidate_value - baseline_value, 4)
            delta_pct = (
                round((delta / abs(baseline_value)) * 100.0, 2)
                if baseline_value != 0
                else 0.0
            )
            if abs(delta) < 1e-9:
                verdict = "neutral"
            elif (delta > 0 and higher_is_better) or (delta < 0 and not higher_is_better):
                verdict = "improved"
            else:
                verdict = "regressed"

            exp = ExperimentRun(
                tenant_id=tenant_id,
                proposal_id=proposal_id,
                metric_name=metric_name,
                baseline_value=baseline_value,
                candidate_value=candidate_value,
                delta=delta,
                delta_percent=delta_pct,
                sample_size=sample_size,
                verdict=verdict,
            )
            pg_store.upsert_record(tenant_id, _MODULE, "experiment", exp.experiment_id, exp.model_dump(mode="json"))
            if prop.status == "draft":
                prop.status = "experimenting"
                prop.updated_at = _now_iso()
                pg_store.upsert_record(tenant_id, _MODULE, "proposal", prop.proposal_id, prop.model_dump(mode="json"))
            self._log(
                tenant_id,
                proposal_id,
                "experiment_recorded",
                "system",
                exp.model_dump(mode="json"),
            )
            return exp.model_copy(deep=True)

    def review_proposal(
        self,
        tenant_id: str,
        proposal_id: str,
        reviewer_id: str,
        decision: Literal["approve", "reject", "rollback"],
        note: str = "",
    ) -> PolicyProposal:
        with self._lock:
            prop = self._get_proposal_raw(tenant_id, proposal_id)

            if decision == "approve":
                if prop.status not in ("draft", "experimenting"):
                    raise BusinessRuleViolation(f"Cannot approve proposal in status '{prop.status}'")
                prop.status = "approved"
            elif decision == "reject":
                prop.status = "rejected"
            elif decision == "rollback":
                if prop.status != "approved":
                    raise BusinessRuleViolation("Only approved proposals can be rolled back")
                prop.status = "rolled_back"

            prop.reviewer_id = reviewer_id
            prop.review_note = note
            prop.updated_at = _now_iso()
            pg_store.upsert_record(tenant_id, _MODULE, "proposal", prop.proposal_id, prop.model_dump(mode="json"))
            self._log(
                tenant_id,
                proposal_id,
                f"proposal_{prop.status}",
                reviewer_id,
                {"note": note},
            )
            return prop.model_copy(deep=True)

    def status_summary(self, tenant_id: str) -> dict[str, Any]:
        with self._lock:
            obs = pg_store.list_records(tenant_id, _MODULE, "observation")
            props = self.list_proposals(tenant_id)
            exps = pg_store.list_records(tenant_id, _MODULE, "experiment")
            return {
                "status": "active",
                "tenant_id": tenant_id,
                "allows_silent_code_write": False,
                "observations_count": len(obs),
                "proposals_count": len(props),
                "approved_count": sum(1 for p in props if p.status == "approved"),
                "rolled_back_count": sum(1 for p in props if p.status == "rolled_back"),
                "experiments_count": len(exps),
            }

    def list_proposals(self, tenant_id: str) -> list[PolicyProposal]:
        with self._lock:
            rows = pg_store.list_records(tenant_id, _MODULE, "proposal")
            return [
                p
                for p in (PolicyProposal.model_validate(r) for r in rows)
                if p.tenant_id == tenant_id
            ]


_default_repo = EvolutionRepository()


def get_evolution_repo() -> EvolutionRepository:
    return _default_repo
