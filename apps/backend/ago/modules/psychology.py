"""S32 Psychology & Behavioral Governance Module for AGO.

Tracks trust, reliability, leadership, collaboration, bias, and adaptability
signals with drift/expiry logging. Enforces a mandatory human review and appeal
gate before any assignment, promotion, or autonomy-level change.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.domain import BusinessRuleViolation, ConstitutionalViolation, TenantIsolationViolation


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


SignalDimension = Literal[
    "trust", "reliability", "leadership", "collaboration", "bias", "adaptability"
]
ChangeAction = Literal["assignment_change", "promotion", "autonomy_change"]


class AgentState(BaseModel):
    """Backward-compatible agent psychological/behavioral state."""

    agent_id: str
    tenant_id: str = "default"
    morale: float = Field(default=1.0, ge=0.0, le=1.0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    trust: float = Field(default=0.75, ge=0.0, le=1.0)
    reliability: float = Field(default=0.80, ge=0.0, le=1.0)
    leadership: float = Field(default=0.50, ge=0.0, le=1.0)
    collaboration: float = Field(default=0.75, ge=0.0, le=1.0)
    bias_risk: float = Field(default=0.10, ge=0.0, le=1.0)
    adaptability: float = Field(default=0.70, ge=0.0, le=1.0)
    updated_at: str = Field(default_factory=_now_iso)


class BehavioralSignal(BaseModel):
    signal_id: str = Field(default_factory=lambda: _new_id("psy-sig"))
    tenant_id: str = "default"
    agent_id: str
    dimension: SignalDimension
    value: float = Field(ge=0.0, le=1.0)
    evidence_ref: str
    source_id: str
    ttl_days: int = Field(default=90, ge=1, le=365)
    expires_at: str = ""
    recorded_at: str = Field(default_factory=_now_iso)


class DriftLogEntry(BaseModel):
    drift_id: str = Field(default_factory=lambda: _new_id("psy-drf"))
    tenant_id: str
    agent_id: str
    dimension: SignalDimension
    previous_value: float
    new_value: float
    delta: float
    reason: str
    timestamp: str = Field(default_factory=_now_iso)


class HumanReviewGate(BaseModel):
    gate_id: str = Field(default_factory=lambda: _new_id("psy-gate"))
    tenant_id: str = "default"
    agent_id: str
    action_type: ChangeAction
    proposed_detail: str
    signal_snapshot: dict[str, float] = Field(default_factory=dict)
    requires_human_review: Literal[True] = True
    status: Literal["pending_human_review", "approved", "denied", "appealed"] = "pending_human_review"
    reviewer_id: str | None = None
    review_note: str | None = None
    appeal_reason: str | None = None
    created_at: str = Field(default_factory=_now_iso)
    updated_at: str = Field(default_factory=_now_iso)


class PsychologyRepository:
    """Thread-safe tenant-scoped behavioral signal & human review gate store."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._states: dict[str, AgentState] = {}
        self._signals: list[BehavioralSignal] = []
        self._drift_log: list[DriftLogEntry] = []
        self._gates: dict[str, HumanReviewGate] = {}

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def get_or_create_state(self, tenant_id: str, agent_id: str) -> AgentState:
        with self._lock:
            state = self._states.get(agent_id)
            if state is not None:
                self._assert_tenant(state.tenant_id, tenant_id, agent_id)
                return state.model_copy(deep=True)
            created = AgentState(agent_id=agent_id, tenant_id=tenant_id)
            self._states[agent_id] = created
            return created.model_copy(deep=True)

    def record_signal(self, signal: BehavioralSignal) -> tuple[BehavioralSignal, AgentState]:
        if not signal.evidence_ref.strip():
            raise BusinessRuleViolation("Behavioral signal requires a non-empty evidence_ref")
        with self._lock:
            state = self._states.get(signal.agent_id)
            if state is None:
                state = AgentState(agent_id=signal.agent_id, tenant_id=signal.tenant_id)
                self._states[signal.agent_id] = state
            else:
                self._assert_tenant(state.tenant_id, signal.tenant_id, signal.agent_id)

            if not signal.expires_at:
                signal.expires_at = (datetime.now(UTC) + timedelta(days=signal.ttl_days)).isoformat()

            field_name = "bias_risk" if signal.dimension == "bias" else signal.dimension
            prev = getattr(state, field_name)
            # Exponential smoothing to avoid sudden single-event spikes
            updated = round((prev * 0.65) + (signal.value * 0.35), 4)
            setattr(state, field_name, updated)
            state.updated_at = _now_iso()

            self._signals.append(signal)
            self._drift_log.append(
                DriftLogEntry(
                    tenant_id=signal.tenant_id,
                    agent_id=signal.agent_id,
                    dimension=signal.dimension,
                    previous_value=prev,
                    new_value=updated,
                    delta=round(updated - prev, 4),
                    reason=f"signal:{signal.signal_id}:{signal.evidence_ref}",
                )
            )
            return signal.model_copy(deep=True), state.model_copy(deep=True)

    def request_human_gate(
        self,
        tenant_id: str,
        agent_id: str,
        action_type: ChangeAction,
        proposed_detail: str,
    ) -> HumanReviewGate:
        with self._lock:
            state = self.get_or_create_state(tenant_id, agent_id)
            gate = HumanReviewGate(
                tenant_id=tenant_id,
                agent_id=agent_id,
                action_type=action_type,
                proposed_detail=proposed_detail,
                signal_snapshot={
                    "trust": state.trust,
                    "reliability": state.reliability,
                    "leadership": state.leadership,
                    "collaboration": state.collaboration,
                    "bias_risk": state.bias_risk,
                    "adaptability": state.adaptability,
                },
            )
            self._gates[gate.gate_id] = gate
            return gate.model_copy(deep=True)

    def decide_gate(
        self,
        tenant_id: str,
        gate_id: str,
        reviewer_id: str,
        approve: bool,
        is_human: bool,
        note: str = "",
    ) -> HumanReviewGate:
        if not is_human:
            raise ConstitutionalViolation(
                "Autonomous approval of assignment/promotion/autonomy changes is forbidden; "
                "human reviewer required"
            )
        with self._lock:
            gate = self._gates.get(gate_id)
            if gate is None:
                raise BusinessRuleViolation(f"Human review gate '{gate_id}' not found")
            self._assert_tenant(gate.tenant_id, tenant_id, gate_id)
            gate.status = "approved" if approve else "denied"
            gate.reviewer_id = reviewer_id
            gate.review_note = note
            gate.updated_at = _now_iso()
            return gate.model_copy(deep=True)

    def file_appeal(
        self,
        tenant_id: str,
        gate_id: str,
        appeal_reason: str,
    ) -> HumanReviewGate:
        with self._lock:
            gate = self._gates.get(gate_id)
            if gate is None:
                raise BusinessRuleViolation(f"Human review gate '{gate_id}' not found")
            self._assert_tenant(gate.tenant_id, tenant_id, gate_id)
            gate.status = "appealed"
            gate.appeal_reason = appeal_reason
            gate.updated_at = _now_iso()
            return gate.model_copy(deep=True)

    def list_drift(self, tenant_id: str, agent_id: str | None = None) -> list[DriftLogEntry]:
        with self._lock:
            return [
                d.model_copy(deep=True)
                for d in self._drift_log
                if d.tenant_id == tenant_id and (agent_id is None or d.agent_id == agent_id)
            ]

    def list_gates(self, tenant_id: str, status: str | None = None) -> list[HumanReviewGate]:
        with self._lock:
            return [
                g.model_copy(deep=True)
                for g in self._gates.values()
                if g.tenant_id == tenant_id and (status is None or g.status == status)
            ]


_default_repo = PsychologyRepository()


def get_psychology_repo() -> PsychologyRepository:
    return _default_repo
