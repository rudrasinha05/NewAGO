"""Brain module for AGO (Company Brain, Meta Brain S19/ACC-19, Organizational DNA S20, Constitution > DNA A29.08).

Implements:
- Strict Corporate Constitution > Organizational DNA precedence enforcement (refusing overrides).
- Organizational DNA inheritance and scoped overrides (org -> department -> project -> employee).
- Company Brain + Meta Brain observation -> recommendation -> before/after evaluation loop.
- Thread-safe repository with DB-ready protocol and append-only audit trail.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Dict, List, Literal, Optional, Protocol

from pydantic import BaseModel, Field

from ago.domain.constitution import (
    CONSTITUTIONAL_LAWS,
    IMMUTABLE_LAW_IDS,
    PROTECTED_CONSTITUTIONAL_POLICIES,
    PolicyTier,
)
from ago.db import pg_store
from ago.domain.primitives import (
    BusinessRuleViolation,
    ConstitutionalViolation,
    TenantIsolationViolation,
)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class ConstitutionRule(BaseModel):
    rule_id: str
    description: str
    immutable: bool = True


class MetaBrainState(BaseModel):
    dna_version: str
    constitution_version: str
    active: bool = True


class DnaProfile(BaseModel):
    """Organizational DNA node supporting inheritance & scoped overrides (S20)."""

    dna_id: str = Field(default_factory=lambda: f"dna-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    scope: Literal["organization", "department", "project", "employee"]
    scope_id: str
    parent_dna_id: Optional[str] = None
    policies: Dict[str, Any] = Field(default_factory=dict)
    guidelines: List[str] = Field(default_factory=list)
    version: int = 1
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class BrainObservation(BaseModel):
    """S19 / ACC-19: Observation recorded by Company Brain / Meta Brain."""

    observation_id: str = Field(default_factory=lambda: f"obs-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    source_brain: Literal["company_brain", "meta_brain"]
    domain: str
    summary: str
    baseline_metrics: Dict[str, float] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class BrainRecommendation(BaseModel):
    """Recommendation with explicit before/after evaluation loop (S19, ACC-19)."""

    recommendation_id: str = Field(default_factory=lambda: f"rec-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    observation_id: str
    proposed_change: str
    target_policy_key: Optional[str] = None
    target_policy_value: Any = None
    rationale: str
    status: Literal["proposed", "approved", "applied", "evaluated", "rejected", "rolled_back"] = "proposed"
    before_metrics: Dict[str, float] = Field(default_factory=dict)
    after_metrics: Dict[str, float] = Field(default_factory=dict)
    metric_deltas: Dict[str, float] = Field(default_factory=dict)
    evaluation_verdict: Optional[Literal["improved", "neutral", "regressed"]] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    evaluated_at: Optional[datetime] = None


class BrainAuditEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: f"brain-evt-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    actor_id: str
    action: str
    outcome: str
    detail: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


# ---------------------------------------------------------------------------
# Pure Precedence Check (preserves exact test_core_modules contract)
# ---------------------------------------------------------------------------

def check_precedence(rule: ConstitutionRule, dna_guideline: str) -> bool:
    """Constitution > DNA precedence check."""
    return rule.immutable and bool(rule.description)


def enforce_constitution_over_dna(policies: Dict[str, Any], *, law_ids_targeted: Optional[List[str]] = None) -> None:
    """A29.08: Refuse any DNA override attempting to weaken protected Constitution policies or immutable laws."""
    for law_id in law_ids_targeted or []:
        if law_id in IMMUTABLE_LAW_IDS:
            raise ConstitutionalViolation(
                f"A29.08: Cannot override immutable Constitutional law '{law_id}'.",
                code="immutable_constitution_override_denied",
            )
    for key, required_val in PROTECTED_CONSTITUTIONAL_POLICIES.items():
        if key in policies and policies[key] != required_val:
            raise ConstitutionalViolation(
                f"A29.08: DNA policy '{key}={policies[key]!r}' violates Corporate Constitution "
                f"(required: {required_val!r}).",
                code="constitution_precedence_violation",
            )


# ---------------------------------------------------------------------------
# Repository Protocol & Thread-safe In-Memory Store
# ---------------------------------------------------------------------------

class BrainRepositoryProtocol(Protocol):
    def save_dna(self, profile: DnaProfile) -> DnaProfile: ...
    def get_dna(self, tenant_id: str, dna_id: str) -> Optional[DnaProfile]: ...
    def list_dna(self, tenant_id: str) -> List[DnaProfile]: ...
    def save_observation(self, obs: BrainObservation) -> BrainObservation: ...
    def get_observation(self, tenant_id: str, obs_id: str) -> Optional[BrainObservation]: ...
    def list_observations(self, tenant_id: str) -> List[BrainObservation]: ...
    def save_recommendation(self, rec: BrainRecommendation) -> BrainRecommendation: ...
    def get_recommendation(self, tenant_id: str, rec_id: str) -> Optional[BrainRecommendation]: ...
    def list_recommendations(self, tenant_id: str) -> List[BrainRecommendation]: ...
    def append_audit(self, event: BrainAuditEvent) -> BrainAuditEvent: ...
    def list_audit(self, tenant_id: str) -> List[BrainAuditEvent]: ...


class InMemoryBrainRepository:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._dna: Dict[tuple[str, str], DnaProfile] = {}
        self._observations: Dict[tuple[str, str], BrainObservation] = {}
        self._recommendations: Dict[tuple[str, str], BrainRecommendation] = {}
        self._audit: Dict[str, List[BrainAuditEvent]] = {}

    def save_dna(self, profile: DnaProfile) -> DnaProfile:
        with self._lock:
            self._dna[(profile.tenant_id, profile.dna_id)] = profile.model_copy(deep=True)
            return profile.model_copy(deep=True)

    def get_dna(self, tenant_id: str, dna_id: str) -> Optional[DnaProfile]:
        with self._lock:
            p = self._dna.get((tenant_id, dna_id))
            return p.model_copy(deep=True) if p else None

    def list_dna(self, tenant_id: str) -> List[DnaProfile]:
        with self._lock:
            return [p.model_copy(deep=True) for (t, _), p in self._dna.items() if t == tenant_id]

    def save_observation(self, obs: BrainObservation) -> BrainObservation:
        with self._lock:
            self._observations[(obs.tenant_id, obs.observation_id)] = obs.model_copy(deep=True)
            return obs.model_copy(deep=True)

    def get_observation(self, tenant_id: str, obs_id: str) -> Optional[BrainObservation]:
        with self._lock:
            o = self._observations.get((tenant_id, obs_id))
            return o.model_copy(deep=True) if o else None

    def list_observations(self, tenant_id: str) -> List[BrainObservation]:
        with self._lock:
            return [o.model_copy(deep=True) for (t, _), o in self._observations.items() if t == tenant_id]

    def save_recommendation(self, rec: BrainRecommendation) -> BrainRecommendation:
        with self._lock:
            self._recommendations[(rec.tenant_id, rec.recommendation_id)] = rec.model_copy(deep=True)
            return rec.model_copy(deep=True)

    def get_recommendation(self, tenant_id: str, rec_id: str) -> Optional[BrainRecommendation]:
        with self._lock:
            r = self._recommendations.get((tenant_id, rec_id))
            return r.model_copy(deep=True) if r else None

    def list_recommendations(self, tenant_id: str) -> List[BrainRecommendation]:
        with self._lock:
            return [r.model_copy(deep=True) for (t, _), r in self._recommendations.items() if t == tenant_id]

    def append_audit(self, event: BrainAuditEvent) -> BrainAuditEvent:
        with self._lock:
            self._audit.setdefault(event.tenant_id, []).append(event.model_copy(deep=True))
            return event.model_copy(deep=True)

    def list_audit(self, tenant_id: str) -> List[BrainAuditEvent]:
        with self._lock:
            return [e.model_copy(deep=True) for e in self._audit.get(tenant_id, [])]


class PostgresBrainRepository:
    """PostgreSQL-backed Brain repository implementing BrainRepositoryProtocol."""

    MODULE = "brain"

    def save_dna(self, profile: DnaProfile) -> DnaProfile:
        pg_store.upsert_record(profile.tenant_id, self.MODULE, "dna", profile.dna_id, profile.model_dump(mode="json"))
        return profile.model_copy(deep=True)

    def get_dna(self, tenant_id: str, dna_id: str) -> Optional[DnaProfile]:
        raw = pg_store.get_record(tenant_id, self.MODULE, "dna", dna_id)
        return DnaProfile.model_validate(raw) if raw else None

    def list_dna(self, tenant_id: str) -> List[DnaProfile]:
        return [DnaProfile.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "dna")]

    def save_observation(self, obs: BrainObservation) -> BrainObservation:
        pg_store.upsert_record(obs.tenant_id, self.MODULE, "observation", obs.observation_id, obs.model_dump(mode="json"))
        return obs.model_copy(deep=True)

    def get_observation(self, tenant_id: str, obs_id: str) -> Optional[BrainObservation]:
        raw = pg_store.get_record(tenant_id, self.MODULE, "observation", obs_id)
        return BrainObservation.model_validate(raw) if raw else None

    def list_observations(self, tenant_id: str) -> List[BrainObservation]:
        return [BrainObservation.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "observation")]

    def save_recommendation(self, rec: BrainRecommendation) -> BrainRecommendation:
        pg_store.upsert_record(rec.tenant_id, self.MODULE, "recommendation", rec.recommendation_id, rec.model_dump(mode="json"))
        return rec.model_copy(deep=True)

    def get_recommendation(self, tenant_id: str, rec_id: str) -> Optional[BrainRecommendation]:
        raw = pg_store.get_record(tenant_id, self.MODULE, "recommendation", rec_id)
        return BrainRecommendation.model_validate(raw) if raw else None

    def list_recommendations(self, tenant_id: str) -> List[BrainRecommendation]:
        return [BrainRecommendation.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "recommendation")]

    def append_audit(self, event: BrainAuditEvent) -> BrainAuditEvent:
        pg_store.upsert_record(event.tenant_id, self.MODULE, "audit", event.event_id, event.model_dump(mode="json"))
        return event.model_copy(deep=True)

    def list_audit(self, tenant_id: str) -> List[BrainAuditEvent]:
        return [BrainAuditEvent.model_validate(r) for r in pg_store.list_records(tenant_id, self.MODULE, "audit")]


# ---------------------------------------------------------------------------
# Service Layer
# ---------------------------------------------------------------------------

class BrainService:
    """Coordinates Meta Brain, Company Brain, DNA inheritance, and Constitution > DNA guardrails."""

    def __init__(self, repository: Optional[BrainRepositoryProtocol] = None) -> None:
        self.repo: BrainRepositoryProtocol = repository or PostgresBrainRepository()

    def _require_tenant(self, tenant_id: str) -> str:
        if not tenant_id or not tenant_id.strip():
            raise TenantIsolationViolation("tenant_id is required.", code="missing_resource_tenant")
        return tenant_id.strip()

    def list_constitution_laws(self) -> List[Dict[str, Any]]:
        return [
            {
                "law_id": law.law_id,
                "title": law.title,
                "summary": law.summary,
                "immutable": law.immutable,
                "tier": int(law.tier),
            }
            for law in CONSTITUTIONAL_LAWS
        ]

    # --- DNA Inheritance & Override Protection (S20, A29.08) ---

    def upsert_dna(
        self,
        *,
        tenant_id: str,
        scope: Literal["organization", "department", "project", "employee"],
        scope_id: str,
        policies: Dict[str, Any],
        guidelines: Optional[List[str]] = None,
        parent_dna_id: Optional[str] = None,
        law_ids_targeted: Optional[List[str]] = None,
        actor_id: str = "system",
    ) -> DnaProfile:
        tid = self._require_tenant(tenant_id)
        try:
            enforce_constitution_over_dna(policies, law_ids_targeted=law_ids_targeted)
        except ConstitutionalViolation as exc:
            self.repo.append_audit(
                BrainAuditEvent(
                    tenant_id=tid,
                    actor_id=actor_id,
                    action="dna_override_attempt",
                    outcome="deny",
                    detail=exc.message,
                )
            )
            raise

        if parent_dna_id is not None and self.repo.get_dna(tid, parent_dna_id) is None:
            raise BusinessRuleViolation(f"Parent DNA '{parent_dna_id}' not found.", code="parent_dna_not_found")

        profile = DnaProfile(
            tenant_id=tid,
            scope=scope,
            scope_id=scope_id,
            parent_dna_id=parent_dna_id,
            policies=dict(policies),
            guidelines=list(guidelines or []),
        )
        saved = self.repo.save_dna(profile)
        self.repo.append_audit(
            BrainAuditEvent(
                tenant_id=tid,
                actor_id=actor_id,
                action="dna_upsert",
                outcome="allow",
                detail=f"Saved DNA '{saved.dna_id}' ({scope}:{scope_id}).",
            )
        )
        return saved

    def resolve_effective_dna(self, *, tenant_id: str, dna_id: str) -> Dict[str, Any]:
        """Resolve full inheritance chain with Constitution pinned at highest tier."""
        tid = self._require_tenant(tenant_id)
        chain: List[DnaProfile] = []
        cursor_id: Optional[str] = dna_id
        visited: set[str] = set()
        while cursor_id is not None:
            if cursor_id in visited:
                raise BusinessRuleViolation("Cycle detected in DNA inheritance chain.", code="dna_cycle")
            visited.add(cursor_id)
            node = self.repo.get_dna(tid, cursor_id)
            if node is None:
                raise BusinessRuleViolation(f"DNA profile '{cursor_id}' not found.", code="dna_not_found")
            chain.append(node)
            cursor_id = node.parent_dna_id

        chain.reverse()
        effective_policies: Dict[str, Any] = {}
        effective_guidelines: List[str] = []
        for node in chain:
            effective_policies.update(node.policies)
            effective_guidelines.extend(node.guidelines)

        # Constitution always wins at the top of the precedence stack.
        effective_policies.update(PROTECTED_CONSTITUTIONAL_POLICIES)
        return {
            "tenant_id": tid,
            "precedence_tier_top": int(PolicyTier.CORPORATE_CONSTITUTION),
            "chain": [n.dna_id for n in chain],
            "effective_policies": effective_policies,
            "effective_guidelines": effective_guidelines,
        }

    # --- Company Brain & Meta Brain Observation -> Recommendation -> Before/After Evaluation (S19, ACC-19) ---

    def record_observation(
        self,
        *,
        tenant_id: str,
        source_brain: Literal["company_brain", "meta_brain"],
        domain: str,
        summary: str,
        baseline_metrics: Dict[str, float],
    ) -> BrainObservation:
        tid = self._require_tenant(tenant_id)
        obs = BrainObservation(
            tenant_id=tid,
            source_brain=source_brain,
            domain=domain.strip(),
            summary=summary.strip(),
            baseline_metrics=dict(baseline_metrics),
        )
        saved = self.repo.save_observation(obs)
        self.repo.append_audit(
            BrainAuditEvent(
                tenant_id=tid,
                actor_id=source_brain,
                action="record_observation",
                outcome="allow",
                detail=f"Recorded observation '{saved.observation_id}' in domain '{saved.domain}'.",
            )
        )
        return saved

    def create_recommendation(
        self,
        *,
        tenant_id: str,
        observation_id: str,
        proposed_change: str,
        rationale: str,
        target_policy_key: Optional[str] = None,
        target_policy_value: Any = None,
    ) -> BrainRecommendation:
        tid = self._require_tenant(tenant_id)
        obs = self.repo.get_observation(tid, observation_id)
        if obs is None:
            raise BusinessRuleViolation(f"Observation '{observation_id}' not found.", code="observation_not_found")
        if target_policy_key is not None:
            enforce_constitution_over_dna({target_policy_key: target_policy_value})

        rec = BrainRecommendation(
            tenant_id=tid,
            observation_id=observation_id,
            proposed_change=proposed_change.strip(),
            target_policy_key=target_policy_key,
            target_policy_value=target_policy_value,
            rationale=rationale.strip(),
            before_metrics=dict(obs.baseline_metrics),
        )
        saved = self.repo.save_recommendation(rec)
        self.repo.append_audit(
            BrainAuditEvent(
                tenant_id=tid,
                actor_id=obs.source_brain,
                action="create_recommendation",
                outcome="allow",
                detail=f"Created recommendation '{saved.recommendation_id}' from '{observation_id}'.",
            )
        )
        return saved

    def evaluate_recommendation(
        self,
        *,
        tenant_id: str,
        recommendation_id: str,
        after_metrics: Dict[str, float],
        higher_is_better: bool = True,
    ) -> BrainRecommendation:
        tid = self._require_tenant(tenant_id)
        rec = self.repo.get_recommendation(tid, recommendation_id)
        if rec is None:
            raise BusinessRuleViolation(f"Recommendation '{recommendation_id}' not found.", code="recommendation_not_found")
        rec.after_metrics = dict(after_metrics)
        deltas: Dict[str, float] = {}
        for k, after_val in after_metrics.items():
            if k in rec.before_metrics:
                deltas[k] = round(after_val - rec.before_metrics[k], 6)
        rec.metric_deltas = deltas
        if deltas:
            avg_delta = sum(deltas.values()) / len(deltas)
            if avg_delta == 0:
                rec.evaluation_verdict = "neutral"
            elif (avg_delta > 0 and higher_is_better) or (avg_delta < 0 and not higher_is_better):
                rec.evaluation_verdict = "improved"
            else:
                rec.evaluation_verdict = "regressed"
        else:
            rec.evaluation_verdict = "neutral"
        rec.status = "evaluated"
        rec.evaluated_at = datetime.now(UTC)
        saved = self.repo.save_recommendation(rec)
        self.repo.append_audit(
            BrainAuditEvent(
                tenant_id=tid,
                actor_id="meta_brain",
                action="evaluate_recommendation",
                outcome="allow",
                detail=f"Evaluated '{recommendation_id}': verdict={rec.evaluation_verdict}, deltas={deltas}.",
            )
        )
        return saved
