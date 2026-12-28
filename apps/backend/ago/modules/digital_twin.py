"""S27 Digital Twin & What-If Scenario Simulator Module for AGO.

Captures read-only evidence snapshots and executes bounded what-if simulations
(hiring, growth, cost, and risk shocks) returning predicted outcomes and explicit
uncertainty intervals WITHOUT mutating production state. Any promotion to action
requires a human authorization gate.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ago.domain import BusinessRuleViolation, TenantIsolationViolation


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class EvidenceSnapshot(BaseModel):
    snapshot_id: str = Field(default_factory=lambda: _new_id("dt-snap"))
    tenant_id: str = "default"
    label: str
    headcount: int = Field(default=10, ge=1)
    monthly_output_units: float = Field(default=100.0, ge=0.0)
    monthly_burn_credits: float = Field(default=5000.0, ge=0.0)
    qa_pass_rate: float = Field(default=0.9, ge=0.0, le=1.0)
    risk_index: float = Field(default=0.15, ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)
    captured_by: str = "system"
    captured_at: str = Field(default_factory=_now_iso)


class SimulationScenario(BaseModel):
    """Backward-compatible what-if simulation scenario."""

    scenario_id: str
    target_domain: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    tenant_id: str = "default"
    snapshot_id: str | None = None
    horizon_months: int = Field(default=3, ge=1, le=24)
    requested_by: str = "system"


class SimulationResult(BaseModel):
    result_id: str = Field(default_factory=lambda: _new_id("dt-res"))
    scenario_id: str
    tenant_id: str
    snapshot_id: str | None
    mutates_production_state: Literal[False] = False
    predicted_headcount: int
    predicted_output_units: float
    predicted_burn_credits: float
    predicted_qa_pass_rate: float
    predicted_risk_index: float
    uncertainty_band_pct: float
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    human_auth_status: Literal["pending_review", "approved_for_plan", "rejected"] = "pending_review"
    authorized_by: str | None = None
    authorized_at: str | None = None
    simulated_at: str = Field(default_factory=_now_iso)


class DigitalTwinAuditEntry(BaseModel):
    audit_id: str = Field(default_factory=lambda: _new_id("dt-aud"))
    tenant_id: str
    entity_id: str
    action: str
    actor_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=_now_iso)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


class DigitalTwinRepository:
    """Thread-safe tenant-scoped read-only simulation repository."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._snapshots: dict[str, EvidenceSnapshot] = {}
        self._results: dict[str, SimulationResult] = {}
        self._audit: list[DigitalTwinAuditEntry] = []

    def _assert_tenant(self, entity_tenant: str, tenant_id: str, label: str) -> None:
        if entity_tenant != tenant_id:
            raise TenantIsolationViolation(f"Cross-tenant access denied for {label}")

    def _log(self, tenant_id: str, entity_id: str, action: str, actor_id: str, details: dict[str, Any]) -> None:
        self._audit.append(
            DigitalTwinAuditEntry(
                tenant_id=tenant_id,
                entity_id=entity_id,
                action=action,
                actor_id=actor_id,
                details=details,
            )
        )

    def create_snapshot(self, snapshot: EvidenceSnapshot) -> EvidenceSnapshot:
        with self._lock:
            self._snapshots[snapshot.snapshot_id] = snapshot
            self._log(
                snapshot.tenant_id,
                snapshot.snapshot_id,
                "snapshot_captured",
                snapshot.captured_by,
                {"label": snapshot.label, "evidence_count": len(snapshot.evidence_refs)},
            )
            return snapshot.model_copy(deep=True)

    def list_snapshots(self, tenant_id: str) -> list[EvidenceSnapshot]:
        with self._lock:
            return [s.model_copy(deep=True) for s in self._snapshots.values() if s.tenant_id == tenant_id]

    def simulate(self, scenario: SimulationScenario) -> SimulationResult:
        with self._lock:
            snap: EvidenceSnapshot | None = None
            if scenario.snapshot_id is not None:
                snap = self._snapshots.get(scenario.snapshot_id)
                if snap is None:
                    raise BusinessRuleViolation(f"Snapshot '{scenario.snapshot_id}' not found")
                self._assert_tenant(snap.tenant_id, scenario.tenant_id, scenario.snapshot_id)

            base_hc = snap.headcount if snap else int(scenario.parameters.get("base_headcount", 10))
            base_out = snap.monthly_output_units if snap else float(scenario.parameters.get("base_output", 100.0))
            base_burn = snap.monthly_burn_credits if snap else float(scenario.parameters.get("base_burn", 5000.0))
            base_qa = snap.qa_pass_rate if snap else float(scenario.parameters.get("base_qa_pass_rate", 0.9))
            base_risk = snap.risk_index if snap else float(scenario.parameters.get("base_risk_index", 0.15))

            hiring_delta = int(scenario.parameters.get("hiring_delta", 0))
            growth_shock_pct = float(scenario.parameters.get("growth_shock_pct", 0.0))
            risk_shock = float(scenario.parameters.get("risk_shock", 0.0))

            hiring_delta = max(-base_hc + 1, min(hiring_delta, 500))
            growth_shock_pct = _clamp(growth_shock_pct, -80.0, 200.0)
            risk_shock = _clamp(risk_shock, -0.5, 0.85)

            pred_hc = max(1, base_hc + hiring_delta)
            ramp_factor = 0.7 if hiring_delta > 0 and scenario.horizon_months <= 2 else 0.95
            hc_ratio = 1.0 + ((pred_hc - base_hc) / max(1, base_hc)) * ramp_factor
            demand_factor = 1.0 + (growth_shock_pct / 100.0)
            pred_out = round(base_out * hc_ratio * demand_factor, 2)
            pred_burn = round(base_burn * (pred_hc / max(1, base_hc)) * (1.0 + max(0.0, growth_shock_pct) / 250.0), 2)
            pred_qa = round(_clamp(base_qa - max(0.0, hiring_delta / max(1, base_hc)) * 0.06 - max(0.0, risk_shock) * 0.18, 0.0, 1.0), 4)
            pred_risk = round(_clamp(base_risk + risk_shock + max(0.0, growth_shock_pct / 400.0), 0.0, 1.0), 4)

            uncertainty = round(
                _clamp(
                    5.0
                    + scenario.horizon_months * 1.8
                    + abs(growth_shock_pct) * 0.12
                    + abs(risk_shock) * 20.0
                    + (0.0 if snap else 8.0),
                    5.0,
                    65.0,
                ),
                2,
            )

            assumptions = [
                f"Horizon: {scenario.horizon_months} month(s)",
                f"Ramp efficiency factor: {ramp_factor}",
                "Production state is strictly immutable during simulation",
            ]
            warnings: list[str] = []
            if snap is None:
                warnings.append("No evidence snapshot attached; uncertainty increased (+8%).")
            if pred_qa < 0.75:
                warnings.append("Predicted QA pass rate drops below 0.75 threshold.")
            if pred_risk > 0.6:
                warnings.append("Predicted risk index exceeds 0.60 high-risk threshold.")

            result = SimulationResult(
                scenario_id=scenario.scenario_id,
                tenant_id=scenario.tenant_id,
                snapshot_id=scenario.snapshot_id,
                predicted_headcount=pred_hc,
                predicted_output_units=pred_out,
                predicted_burn_credits=pred_burn,
                predicted_qa_pass_rate=pred_qa,
                predicted_risk_index=pred_risk,
                uncertainty_band_pct=uncertainty,
                assumptions=assumptions,
                warnings=warnings,
            )
            self._results[result.result_id] = result
            self._log(
                scenario.tenant_id,
                result.result_id,
                "simulation_executed",
                scenario.requested_by,
                {"scenario_id": scenario.scenario_id, "target_domain": scenario.target_domain},
            )
            return result.model_copy(deep=True)

    def authorize_result(
        self,
        tenant_id: str,
        result_id: str,
        human_actor_id: str,
        approve: bool,
    ) -> SimulationResult:
        with self._lock:
            res = self._results.get(result_id)
            if res is None:
                raise BusinessRuleViolation(f"Simulation result '{result_id}' not found")
            self._assert_tenant(res.tenant_id, tenant_id, result_id)
            res.human_auth_status = "approved_for_plan" if approve else "rejected"
            res.authorized_by = human_actor_id
            res.authorized_at = _now_iso()
            self._log(
                tenant_id,
                result_id,
                f"human_gate_{res.human_auth_status}",
                human_actor_id,
                {"approve": approve},
            )
            return res.model_copy(deep=True)

    def list_results(self, tenant_id: str) -> list[SimulationResult]:
        with self._lock:
            return [r.model_copy(deep=True) for r in self._results.values() if r.tenant_id == tenant_id]


_default_repo = DigitalTwinRepository()


def get_digital_twin_repo() -> DigitalTwinRepository:
    return _default_repo
