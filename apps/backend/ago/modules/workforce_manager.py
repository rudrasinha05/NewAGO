"""Workforce Manager module for AGO (MGR-001..004).

Provides:
- Employee assignment scoring (role fit, skill match, workload headroom, past QA rate)
  with recorded reason and optional Founder override.
- Budget-aware model routing (strong models for code/QA/architecture; light/local for short work).
- Full append-only employee history (tasks, projects, models, skills, QA, virtual credits, time).
- Strictly isolated fixed Founder Assistant (`fa-01`): only Founder may edit name or model;
  Manager CANNOT assign, change, or use it (MGR-004, LAW-003).
- Thread-safe repository state and audit trail.
"""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from ago.db import pg_store
from ago.domain.primitives import (
    BusinessRuleViolation,
    ConstitutionalViolation,
    TenantIsolationViolation,
)

# Model catalog tiers (local/light vs strong)
MODEL_CATALOG: Dict[str, Dict[str, Any]] = {
    "local-light": {"tier": "light", "cost_per_call_credits": 0.5, "suitable_for": ["short", "summary", "classification", "format"]},
    "cloud-balanced": {"tier": "balanced", "cost_per_call_credits": 3.0, "suitable_for": ["writing", "analysis", "planning", "research"]},
    "cloud-strong": {"tier": "strong", "cost_per_call_credits": 10.0, "suitable_for": ["code", "qa", "security", "architecture", "debugging"]},
}


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class EmployeeRecord(BaseModel):
    employee_id: str
    name: str
    role: str
    assigned_model: str
    workload_score: float = 0.0  # 0.0 (idle) -> 1.0 (fully saturated)
    is_founder_assistant: bool = False
    tenant_id: str = "default"
    skills: List[str] = Field(default_factory=list)
    qa_passes: int = 0
    qa_fails: int = 0
    monthly_credit_budget: float = 500.0
    monthly_credits_used: float = 0.0
    active_task_ids: List[str] = Field(default_factory=list)

    @property
    def past_qa_rate(self) -> float:
        total = self.qa_passes + self.qa_fails
        return round(self.qa_passes / total, 4) if total > 0 else 0.9


class CandidateScore(BaseModel):
    employee_id: str
    name: str
    role: str
    role_score: float
    skill_score: float
    workload_score: float
    qa_score: float
    total_score: float
    reason: str


class AssignmentDecision(BaseModel):
    assignment_id: str = Field(default_factory=lambda: f"asgn-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    task_id: str
    project_id: Optional[str] = None
    selected_employee_id: str
    selected_employee_name: str
    score: float
    reason: str
    founder_override: bool = False
    override_reason: Optional[str] = None
    routed_model: str
    budget_note: str
    candidates: List[CandidateScore] = Field(default_factory=list)
    assigned_by: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ModelRoutingDecision(BaseModel):
    task_type: str
    selected_model: str
    tier: str
    estimated_credits: float
    remaining_budget: float
    downgraded_for_budget: bool
    reason: str


class EmployeeHistoryEvent(BaseModel):
    """Append-only record of employee execution history (MGR-003)."""

    event_id: str = Field(default_factory=lambda: f"hist-{uuid.uuid4().hex[:10]}")
    tenant_id: str
    employee_id: str
    event_type: Literal["assignment", "completion", "qa_result", "model_change", "founder_assistant_edit"]
    task_id: Optional[str] = None
    project_id: Optional[str] = None
    model_used: Optional[str] = None
    skills_used: List[str] = Field(default_factory=list)
    qa_passed: Optional[bool] = None
    credits_spent: float = 0.0
    duration_seconds: float = 0.0
    detail: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


# ---------------------------------------------------------------------------
# WorkforceManager (preserves exact test_core_modules contract)
# ---------------------------------------------------------------------------

class WorkforceManager:
    """Thread-safe PostgreSQL-backed Workforce Manager enforcing scoring, budget routing, history, and MGR-004 isolation."""

    MODULE = "workforce_manager"

    def __init__(self, tenant_id: str = "default") -> None:
        self._lock = threading.RLock()
        self.tenant_id = tenant_id
        self._seed_defaults()

    def _default_employees(self) -> List[EmployeeRecord]:
        return [
            EmployeeRecord(
                employee_id="fa-01",
                name="Founder Assistant",
                role="FounderAssistant",
                assigned_model="default",
                is_founder_assistant=True,
                tenant_id=self.tenant_id,
                skills=["executive", "summary", "briefing"],
                monthly_credit_budget=1000.0,
            ),
            EmployeeRecord(
                employee_id="emp-dev-01",
                name="Atlas Dev",
                role="Employee",
                assigned_model="cloud-strong",
                workload_score=0.2,
                tenant_id=self.tenant_id,
                skills=["python", "fastapi", "sql", "api", "code", "security"],
                qa_passes=18,
                qa_fails=2,
                monthly_credit_budget=400.0,
            ),
            EmployeeRecord(
                employee_id="emp-qa-01",
                name="Sentinel QA",
                role="QA",
                assigned_model="cloud-strong",
                workload_score=0.15,
                tenant_id=self.tenant_id,
                skills=["qa", "pytest", "integration", "security-test", "evidence"],
                qa_passes=25,
                qa_fails=1,
                monthly_credit_budget=300.0,
            ),
            EmployeeRecord(
                employee_id="emp-ops-01",
                name="Quill Writer",
                role="Employee",
                assigned_model="local-light",
                workload_score=0.1,
                tenant_id=self.tenant_id,
                skills=["writing", "docs", "summary", "short", "notes"],
                qa_passes=12,
                qa_fails=1,
                monthly_credit_budget=150.0,
            ),
        ]

    def _seed_defaults(self) -> None:
        existing_rows = pg_store.list_records(self.tenant_id, self.MODULE, "employee")
        existing_ids = {str(r.get("employee_id")) for r in existing_rows}
        for emp in self._default_employees():
            if emp.employee_id not in existing_ids:
                self._save_employee(emp)

    def _save_employee(self, emp: EmployeeRecord) -> None:
        pg_store.upsert_record(
            emp.tenant_id,
            self.MODULE,
            "employee",
            emp.employee_id,
            emp.model_dump(mode="json"),
        )

    def _append_history(self, event: EmployeeHistoryEvent) -> None:
        pg_store.upsert_record(
            event.tenant_id,
            self.MODULE,
            "history",
            event.event_id,
            event.model_dump(mode="json"),
        )

    def _save_assignment(self, decision: AssignmentDecision) -> None:
        pg_store.upsert_record(
            decision.tenant_id,
            self.MODULE,
            "assignment",
            decision.assignment_id,
            decision.model_dump(mode="json"),
        )

    @property
    def employees(self) -> List[EmployeeRecord]:
        rows = pg_store.list_records(self.tenant_id, self.MODULE, "employee")
        emps = [EmployeeRecord.model_validate(r) for r in rows]
        # Keep fa-01 at index 0 to preserve existing unit test contract.
        emps.sort(key=lambda e: (0 if e.employee_id == "fa-01" else 1, e.employee_id))
        return emps

    @property
    def history(self) -> List[EmployeeHistoryEvent]:
        rows = pg_store.list_records(self.tenant_id, self.MODULE, "history")
        return [EmployeeHistoryEvent.model_validate(r) for r in rows]

    @property
    def assignments(self) -> List[AssignmentDecision]:
        rows = pg_store.list_records(self.tenant_id, self.MODULE, "assignment")
        return [AssignmentDecision.model_validate(r) for r in rows]

    def _find(self, employee_id: str) -> Optional[EmployeeRecord]:
        raw = pg_store.get_record(self.tenant_id, self.MODULE, "employee", employee_id)
        return EmployeeRecord.model_validate(raw) if raw else None

    def _assert_founder_assistant_isolation(self, employee: EmployeeRecord, actor_role: Optional[str], action: str) -> None:
        if employee.is_founder_assistant and actor_role is not None and actor_role != "Founder":
            raise ConstitutionalViolation(
                f"MGR-004 / LAW-003: Role '{actor_role}' is forbidden to {action} the Founder Assistant.",
                code="founder_assistant_isolated",
            )

    def add_employee(self, employee: EmployeeRecord) -> EmployeeRecord:
        with self._lock:
            if employee.is_founder_assistant:
                raise ConstitutionalViolation(
                    "MGR-004: Only the single fixed Founder Assistant may exist.",
                    code="duplicate_founder_assistant",
                )
            existing = pg_store.get_record(employee.tenant_id, self.MODULE, "employee", employee.employee_id)
            if existing is not None:
                raise BusinessRuleViolation(f"Employee '{employee.employee_id}' already exists.", code="employee_exists")
            self._save_employee(employee)
            return employee

    # --- Fixed Founder Assistant (Founder-only edit) ---

    def update_founder_assistant(
        self,
        *,
        actor_role: str,
        name: Optional[str] = None,
        assigned_model: Optional[str] = None,
    ) -> EmployeeRecord:
        with self._lock:
            fa = next((e for e in self.employees if e.is_founder_assistant), None)
            if fa is None:
                raise BusinessRuleViolation("Founder Assistant not configured.", code="founder_assistant_missing")
            if actor_role != "Founder":
                raise ConstitutionalViolation(
                    f"MGR-004: Only the Founder may edit Founder Assistant name or model (attempted by '{actor_role}').",
                    code="founder_only_fa_edit",
                )
            changes: List[str] = []
            if name is not None and name.strip():
                fa.name = name.strip()
                changes.append(f"name='{fa.name}'")
            if assigned_model is not None and assigned_model.strip():
                fa.assigned_model = assigned_model.strip()
                changes.append(f"model='{fa.assigned_model}'")
            self._save_employee(fa)
            self._append_history(
                EmployeeHistoryEvent(
                    tenant_id=fa.tenant_id,
                    employee_id=fa.employee_id,
                    event_type="founder_assistant_edit",
                    model_used=fa.assigned_model,
                    detail=f"Founder updated Founder Assistant: {', '.join(changes) or 'no-op'}.",
                )
            )
            return fa.model_copy(deep=True)

    # --- Assignment (backwards-compatible direct call + strict MGR-004 when actor_role provided) ---

    def assign_task(self, employee_id: str, task_id: str, *, actor_role: Optional[str] = None) -> bool:
        """Assign task to employee. Enforces MGR-004 whenever actor_role is specified (e.g. 'Manager')."""
        with self._lock:
            emp = self._find(employee_id)
            if emp is None:
                return False
            self._assert_founder_assistant_isolation(emp, actor_role, action="assign tasks to")
            if task_id not in emp.active_task_ids:
                emp.active_task_ids.append(task_id)
            emp.workload_score = min(1.0, round(emp.workload_score + 0.1, 2))
            self._save_employee(emp)
            self._append_history(
                EmployeeHistoryEvent(
                    tenant_id=emp.tenant_id,
                    employee_id=emp.employee_id,
                    event_type="assignment",
                    task_id=task_id,
                    model_used=emp.assigned_model,
                    detail=f"Assigned task '{task_id}' (actor={actor_role or 'direct'}).",
                )
            )
            return True

    # --- Budget-aware Model Routing ---

    def route_model(
        self,
        *,
        task_type: str,
        monthly_budget_remaining: float,
        estimated_short: bool = False,
    ) -> ModelRoutingDecision:
        kind = task_type.lower().strip()
        strong_kinds = {"code", "qa", "security", "architecture", "debugging", "backend", "frontend"}
        light_kinds = {"short", "summary", "classification", "format", "notes", "triage"}

        if estimated_short or kind in light_kinds:
            desired = "local-light"
            base_reason = f"Short/light task '{task_type}' routed to local-light for cost efficiency."
        elif kind in strong_kinds:
            desired = "cloud-strong"
            base_reason = f"High-rigor task '{task_type}' prefers cloud-strong model."
        else:
            desired = "cloud-balanced"
            base_reason = f"Standard task '{task_type}' prefers cloud-balanced model."

        cost = MODEL_CATALOG[desired]["cost_per_call_credits"]
        downgraded = False
        selected = desired
        if monthly_budget_remaining < cost:
            downgraded = True
            if monthly_budget_remaining >= MODEL_CATALOG["cloud-balanced"]["cost_per_call_credits"]:
                selected = "cloud-balanced"
                cost = MODEL_CATALOG["cloud-balanced"]["cost_per_call_credits"]
            else:
                selected = "local-light"
                cost = MODEL_CATALOG["local-light"]["cost_per_call_credits"]
            base_reason += f" Downgraded to '{selected}' due to remaining budget ({monthly_budget_remaining} credits)."

        return ModelRoutingDecision(
            task_type=task_type,
            selected_model=selected,
            tier=MODEL_CATALOG[selected]["tier"],
            estimated_credits=cost,
            remaining_budget=monthly_budget_remaining,
            downgraded_for_budget=downgraded,
            reason=base_reason,
        )

    # --- Candidate Scoring & Auto-Assignment with Founder Override ---

    def score_candidates(
        self,
        *,
        required_role: Optional[str] = None,
        required_skills: Optional[List[str]] = None,
        tenant_id: Optional[str] = None,
    ) -> List[CandidateScore]:
        req_skills = {s.lower().strip() for s in (required_skills or []) if s.strip()}
        with self._lock:
            scored: List[CandidateScore] = []
            for emp in self.employees:
                # MGR-004: Founder Assistant is NEVER part of the workforce candidate pool.
                if emp.is_founder_assistant:
                    continue
                if tenant_id and emp.tenant_id != tenant_id:
                    continue

                role_s = 1.0 if (not required_role or emp.role.lower() == required_role.lower()) else 0.3
                emp_skills = {s.lower() for s in emp.skills}
                skill_s = (len(req_skills & emp_skills) / len(req_skills)) if req_skills else 0.6
                work_s = max(0.0, 1.0 - emp.workload_score)
                qa_s = emp.past_qa_rate

                total = round(0.25 * role_s + 0.35 * skill_s + 0.20 * work_s + 0.20 * qa_s, 4)
                reason = (
                    f"role={role_s:.2f}, skills={skill_s:.2f}, "
                    f"headroom={work_s:.2f}, past_qa={qa_s:.2f}"
                )
                scored.append(
                    CandidateScore(
                        employee_id=emp.employee_id,
                        name=emp.name,
                        role=emp.role,
                        role_score=round(role_s, 4),
                        skill_score=round(skill_s, 4),
                        workload_score=round(work_s, 4),
                        qa_score=round(qa_s, 4),
                        total_score=total,
                        reason=reason,
                    )
                )
            scored.sort(key=lambda c: c.total_score, reverse=True)
            return scored

    def auto_assign_task(
        self,
        *,
        tenant_id: str,
        task_id: str,
        task_type: str,
        required_role: Optional[str] = None,
        required_skills: Optional[List[str]] = None,
        project_id: Optional[str] = None,
        actor_role: str = "Manager",
        founder_override_employee_id: Optional[str] = None,
        override_reason: Optional[str] = None,
        estimated_short: bool = False,
    ) -> AssignmentDecision:
        if not tenant_id or not tenant_id.strip():
            raise TenantIsolationViolation("tenant_id is required.", code="missing_resource_tenant")
        with self._lock:
            candidates = self.score_candidates(
                required_role=required_role,
                required_skills=required_skills,
                tenant_id=tenant_id,
            )
            if not candidates and not founder_override_employee_id:
                raise BusinessRuleViolation("No eligible workforce employees available.", code="no_candidates")

            is_override = False
            if founder_override_employee_id:
                if actor_role != "Founder":
                    raise ConstitutionalViolation(
                        "Only Founder may override automated assignment scoring.",
                        code="founder_only_override",
                    )
                selected_emp = self._find(founder_override_employee_id)
                if selected_emp is None:
                    raise BusinessRuleViolation(f"Employee '{founder_override_employee_id}' not found.", code="employee_not_found")
                is_override = True
                selected_score = next((c.total_score for c in candidates if c.employee_id == selected_emp.employee_id), 0.0)
                reason = f"Founder override: {override_reason or 'explicit executive selection'}"
            else:
                top = candidates[0]
                selected_emp = self._find(top.employee_id)
                assert selected_emp is not None
                selected_score = top.total_score
                reason = f"Top scored candidate ({top.reason})"

            self._assert_founder_assistant_isolation(selected_emp, actor_role, action="assign tasks to")

            remaining_budget = round(selected_emp.monthly_credit_budget - selected_emp.monthly_credits_used, 2)
            routing = self.route_model(
                task_type=task_type,
                monthly_budget_remaining=remaining_budget,
                estimated_short=estimated_short,
            )
            if task_id not in selected_emp.active_task_ids:
                selected_emp.active_task_ids.append(task_id)
            selected_emp.workload_score = min(1.0, round(selected_emp.workload_score + 0.1, 2))
            selected_emp.monthly_credits_used = round(selected_emp.monthly_credits_used + routing.estimated_credits, 2)
            self._save_employee(selected_emp)

            decision = AssignmentDecision(
                tenant_id=tenant_id,
                task_id=task_id,
                project_id=project_id,
                selected_employee_id=selected_emp.employee_id,
                selected_employee_name=selected_emp.name,
                score=selected_score,
                reason=reason,
                founder_override=is_override,
                override_reason=override_reason if is_override else None,
                routed_model=routing.selected_model,
                budget_note=routing.reason,
                candidates=candidates,
                assigned_by=actor_role,
            )
            self._save_assignment(decision)
            self._append_history(
                EmployeeHistoryEvent(
                    tenant_id=tenant_id,
                    employee_id=selected_emp.employee_id,
                    event_type="assignment",
                    task_id=task_id,
                    project_id=project_id,
                    model_used=routing.selected_model,
                    skills_used=list(required_skills or []),
                    credits_spent=routing.estimated_credits,
                    detail=reason,
                )
            )
            return decision

    # --- Append-only History Recording ---

    def record_execution_outcome(
        self,
        *,
        employee_id: str,
        task_id: str,
        project_id: Optional[str] = None,
        model_used: Optional[str] = None,
        skills_used: Optional[List[str]] = None,
        qa_passed: bool,
        credits_spent: float = 0.0,
        duration_seconds: float = 0.0,
        detail: str = "",
    ) -> EmployeeHistoryEvent:
        with self._lock:
            emp = self._find(employee_id)
            if emp is None:
                raise BusinessRuleViolation(f"Employee '{employee_id}' not found.", code="employee_not_found")
            if qa_passed:
                emp.qa_passes += 1
            else:
                emp.qa_fails += 1
            if task_id in emp.active_task_ids:
                emp.active_task_ids.remove(task_id)
                emp.workload_score = max(0.0, round(emp.workload_score - 0.1, 2))
            emp.monthly_credits_used = round(emp.monthly_credits_used + max(0.0, credits_spent), 2)
            self._save_employee(emp)
            event = EmployeeHistoryEvent(
                tenant_id=emp.tenant_id,
                employee_id=emp.employee_id,
                event_type="qa_result",
                task_id=task_id,
                project_id=project_id,
                model_used=model_used or emp.assigned_model,
                skills_used=list(skills_used or []),
                qa_passed=qa_passed,
                credits_spent=credits_spent,
                duration_seconds=duration_seconds,
                detail=detail or f"Task '{task_id}' QA {'PASS' if qa_passed else 'FAIL'}.",
            )
            self._append_history(event)
            return event.model_copy(deep=True)

    def get_employee_history(self, employee_id: str) -> List[EmployeeHistoryEvent]:
        with self._lock:
            return [h.model_copy(deep=True) for h in self.history if h.employee_id == employee_id]

    # --- ACC-60: Controlled Automatic Staffing Proposals ---

    def propose_staffing(
        self,
        *,
        proposal_id: str,
        proposed_role: str,
        proposed_name: str,
        requested_scopes: List[str],
        charter_allowed_scopes: List[str],
        charter_active: bool,
        proposed_by: str = "ceo-01",
    ) -> dict[str, Any]:
        with self._lock:
            if not charter_active:
                raise ConstitutionalViolation(
                    "ACC-60: Automatic staffing proposal requires an active CEO charter.",
                    code="charter_inactive",
                )
            norm_role = proposed_role.strip()
            if norm_role in {"Founder", "FounderAssistant", "CEO"}:
                raise ConstitutionalViolation(
                    f"ACC-60: Privilege escalation forbidden; cannot auto-staff role '{norm_role}'.",
                    code="staffing_privilege_escalation",
                )
            for scope in requested_scopes:
                if scope not in charter_allowed_scopes and "*" not in charter_allowed_scopes:
                    raise ConstitutionalViolation(
                        f"ACC-60: Requested scope '{scope}' exceeds CEO charter bounds.",
                        code="staffing_scope_escalation",
                    )
            existing_roles = {e.role.lower() for e in self.employees}
            if norm_role.lower() in existing_roles:
                raise BusinessRuleViolation(
                    f"ACC-60: Duplicate role '{norm_role}' already exists in tenant workforce.",
                    code="duplicate_staffing_role",
                )
            proposal: dict[str, Any] = {
                "proposal_id": proposal_id.strip(),
                "tenant_id": self.tenant_id,
                "proposed_role": norm_role,
                "proposed_name": proposed_name.strip(),
                "requested_scopes": list(requested_scopes),
                "proposed_by": proposed_by,
                "status": "pending_approval",
                "created_at": datetime.now(UTC).isoformat(),
            }
            pg_store.upsert_record(self.tenant_id, self.MODULE, "staffing_proposal", proposal["proposal_id"], proposal)
            return proposal

    # --- ACC-126: Active Local Worker Monitoring & Durable Incident Notifications ---

    def record_worker_heartbeat(
        self,
        *,
        worker_id: str,
        status: Literal["healthy", "degraded", "stopped"] = "healthy",
        observed_at: Optional[datetime] = None,
        detail: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            emp = self._find(worker_id)
            if emp is None:
                raise BusinessRuleViolation(f"Worker '{worker_id}' not found.", code="employee_not_found")
            ts = (observed_at or datetime.now(UTC)).isoformat()
            hb: dict[str, Any] = {
                "worker_id": worker_id,
                "tenant_id": self.tenant_id,
                "status": status,
                "last_seen_at": ts,
                "detail": detail.strip(),
                "synthetic": False,
            }
            pg_store.upsert_record(self.tenant_id, self.MODULE, "heartbeat", worker_id, hb)
            return hb

    def check_worker_health(
        self,
        *,
        worker_id: str,
        max_stale_seconds: float = 60.0,
        now: Optional[datetime] = None,
    ) -> dict[str, Any]:
        with self._lock:
            current = now or datetime.now(UTC)
            hb = pg_store.get_record(self.tenant_id, self.MODULE, "heartbeat", worker_id)
            if hb is None:
                incident = {
                    "incident_id": f"inc-{uuid.uuid4().hex[:10]}",
                    "tenant_id": self.tenant_id,
                    "worker_id": worker_id,
                    "severity": "high",
                    "reason": "missing_heartbeat",
                    "detail": f"No live heartbeat recorded for worker '{worker_id}'.",
                    "created_at": current.isoformat(),
                }
                pg_store.upsert_record(self.tenant_id, self.MODULE, "incident", incident["incident_id"], incident)
                return {"worker_id": worker_id, "healthy": False, "reason": "missing_heartbeat", "incident": incident}
            last_seen = datetime.fromisoformat(str(hb["last_seen_at"]))
            age = (current - last_seen).total_seconds()
            if hb.get("status") != "healthy" or age > max_stale_seconds:
                reason = "stale_heartbeat" if age > max_stale_seconds else f"status_{hb.get('status')}"
                incident = {
                    "incident_id": f"inc-{uuid.uuid4().hex[:10]}",
                    "tenant_id": self.tenant_id,
                    "worker_id": worker_id,
                    "severity": "high",
                    "reason": reason,
                    "detail": f"Worker '{worker_id}' unhealthy ({reason}, age={round(age, 2)}s).",
                    "created_at": current.isoformat(),
                }
                pg_store.upsert_record(self.tenant_id, self.MODULE, "incident", incident["incident_id"], incident)
                return {"worker_id": worker_id, "healthy": False, "reason": reason, "incident": incident}
            return {"worker_id": worker_id, "healthy": True, "age_seconds": round(age, 2), "incident": None}

    def list_incidents(self) -> List[dict[str, Any]]:
        with self._lock:
            return pg_store.list_records(self.tenant_id, self.MODULE, "incident")

