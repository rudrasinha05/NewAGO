"""Dynamic multi-factor PM selection, conflict-free authority, lossless backup handover, and promotions (PROJ-015, PROJ-017)."""

from __future__ import annotations

import json
from typing import Dict, List, Literal, Optional, Sequence, Tuple

from .models import (
    EmployeeProfile,
    PMHandoverContext,
    PMHandoverReceipt,
    ProjectRecord,
    PromotionProposal,
    sha256_str,
    utc_now_iso,
)


class PMConflictAuthorityError(PermissionError):
    """Raised when a non-active PM attempts a decision on a project owned by another active PM (PROJ-015)."""


class UnstaffedProjectError(RuntimeError):
    """Raised when no eligible active employee can be assigned without creating unauthorized duplicates."""


class PromotionApprovalRequiredError(PermissionError):
    """Raised when someone other than the Founder attempts to finalize an employee promotion (PROJ-017, ORG-016)."""


def default_company_roster() -> List[EmployeeProfile]:
    """Default governed hierarchy Founder -> CEO -> Dept Heads -> Managers/PMs -> Specialists (ORG-016)."""
    return [
        EmployeeProfile(
            employee_id="emp-ceo-jarvis",
            name="JARVIS",
            designation="Chief Executive Officer",
            role_category="CEO",
            reports_to_id="founder-01",
            domains=["strategy", "governance", "operations"],
            skills=["gov.executive.charter_alignment"],
            seniority_level=5,
            qa_pass_rate=0.95,
        ),
        EmployeeProfile(
            employee_id="emp-head-eng-stark",
            name="STARK",
            designation="VP of Engineering & CTO",
            role_category="DEPT_HEAD",
            reports_to_id="emp-ceo-jarvis",
            domains=["architecture", "backend", "web", "ai", "security"],
            skills=["arch.system.technical_feasibility"],
            seniority_level=5,
            qa_pass_rate=0.94,
        ),
        EmployeeProfile(
            employee_id="emp-head-qa-veritas",
            name="VERITAS",
            designation="Head of Quality & CQO",
            role_category="DEPT_HEAD",
            reports_to_id="emp-ceo-jarvis",
            domains=["qa", "testing", "security", "accessibility"],
            skills=["qa.governance.testability_gate"],
            seniority_level=5,
            qa_pass_rate=0.97,
        ),
        EmployeeProfile(
            employee_id="emp-pm-atlas",
            name="ATLAS",
            designation="Principal Technical Project Manager",
            role_category="PM",
            reports_to_id="emp-ceo-jarvis",
            domains=["edtech", "saas", "web", "workflow", "backend", "data"],
            skills=["pm.delivery.milestone_decomposition", "pm.agile.module_integration"],
            seniority_level=5,
            qa_pass_rate=0.93,
            completed_projects=6,
            has_engineering_write_flag=False,
        ),
        EmployeeProfile(
            employee_id="emp-pm-meridian",
            name="MERIDIAN",
            designation="Senior Product & Delivery Manager",
            role_category="PM",
            reports_to_id="emp-ceo-jarvis",
            domains=["mobile", "android", "commerce", "logistics", "saas", "web"],
            skills=["pm.delivery.milestone_decomposition", "pm.risk.dependency_tracking"],
            seniority_level=4,
            qa_pass_rate=0.89,
            completed_projects=4,
            has_engineering_write_flag=False,
        ),
        EmployeeProfile(
            employee_id="emp-pm-horizon",
            name="HORIZON",
            designation="Technical Program Manager",
            role_category="PM",
            reports_to_id="emp-head-eng-stark",
            domains=["systems", "ai", "automation", "windows", "backend"],
            skills=["pm.delivery.milestone_decomposition"],
            seniority_level=3,
            qa_pass_rate=0.86,
            completed_projects=2,
            has_engineering_write_flag=False,
        ),
        EmployeeProfile(
            employee_id="emp-eng-forge",
            name="FORGE",
            designation="Senior Software Engineer",
            role_category="ENGINEER",
            reports_to_id="emp-head-eng-stark",
            domains=["backend", "python", "web", "api", "edtech", "saas"],
            skills=["dev.python.clean_module", "dev.debugging.source_only_repair"],
            seniority_level=4,
            qa_pass_rate=0.91,
            has_engineering_write_flag=True,
        ),
        EmployeeProfile(
            employee_id="emp-eng-pulse",
            name="PULSE",
            designation="Full-Stack & Systems Engineer",
            role_category="ENGINEER",
            reports_to_id="emp-head-eng-stark",
            domains=["web", "mobile", "android", "systems", "python"],
            skills=["dev.python.clean_module", "qa.unittest.authoring"],
            seniority_level=3,
            qa_pass_rate=0.88,
            has_engineering_write_flag=True,
        ),
        EmployeeProfile(
            employee_id="emp-qa-sentinel",
            name="SENTINEL",
            designation="Independent Lead QA Engineer",
            role_category="QA",
            reports_to_id="emp-head-qa-veritas",
            domains=["qa", "testing", "security", "regression"],
            skills=["qa.review.independent_stage_gate"],
            seniority_level=4,
            qa_pass_rate=0.96,
            has_engineering_write_flag=False,
        ),
        EmployeeProfile(
            employee_id="fa-01",
            name="Founder Assistant",
            designation="Dedicated Founder Assistant",
            role_category="FOUNDER_ASSISTANT",
            reports_to_id="founder-01",
            domains=["executive_support"],
            skills=["founder.personal_assistant"],
            seniority_level=5,
            is_founder_assistant=True,
        ),
    ]


def _complexity_target_seniority(complexity_tier: Literal["low", "medium", "high"]) -> int:
    if complexity_tier == "high":
        return 5
    if complexity_tier == "medium":
        return 4
    return 3


class DynamicPMRegistry:
    """Manage PM selection, synced backup context, lossless handover, and Founder-approved promotions."""

    def __init__(self, roster: Optional[Sequence[EmployeeProfile]] = None) -> None:
        initial = list(roster) if roster is not None else default_company_roster()
        self._employees: Dict[str, EmployeeProfile] = {e.employee_id: e.model_copy(deep=True) for e in initial}
        self._promotions: Dict[str, PromotionProposal] = {}

    def list_employees(self) -> List[EmployeeProfile]:
        return [e.model_copy(deep=True) for e in self._employees.values()]

    def get_employee(self, employee_id: str) -> EmployeeProfile:
        if employee_id not in self._employees:
            raise KeyError(f"Employee '{employee_id}' not found.")
        return self._employees[employee_id].model_copy(deep=True)

    def set_employee_availability(self, employee_id: str, available: bool) -> EmployeeProfile:
        if employee_id not in self._employees:
            raise KeyError(f"Employee '{employee_id}' not found.")
        emp = self._employees[employee_id]
        if emp.is_founder_assistant:
            raise PermissionError("MGR-004 violation: Workforce/PM Manager cannot alter the Founder Assistant.")
        emp.available = available
        return emp.model_copy(deep=True)

    def score_pm_candidate(
        self,
        emp: EmployeeProfile,
        *,
        domain_tags: Sequence[str],
        complexity_tier: Literal["low", "medium", "high"],
    ) -> Tuple[float, str]:
        """Score an existing PM candidate by expertise, availability, past performance, complexity fit, and workload (PROJ-017)."""
        req_domains = {d.strip().lower() for d in domain_tags if d.strip()}
        emp_domains = {d.strip().lower() for d in emp.domains}
        if req_domains:
            overlap = len(req_domains & emp_domains)
            expertise_score = min(1.0, (overlap / len(req_domains)) * 0.8 + (0.2 if overlap > 0 else 0.05))
        else:
            expertise_score = 0.6

        capacity_ratio = max(
            0.0,
            (emp.max_concurrent_projects - emp.active_projects_count) / max(1, emp.max_concurrent_projects),
        )
        availability_score = capacity_ratio if emp.available else 0.0
        performance_score = emp.qa_pass_rate

        target_sen = _complexity_target_seniority(complexity_tier)
        diff = emp.seniority_level - target_sen
        if diff >= 0:
            complexity_fit = 1.0 - min(0.15, diff * 0.05)
        else:
            complexity_fit = max(0.2, 1.0 + diff * 0.35)

        total = round(
            0.30 * expertise_score
            + 0.25 * performance_score
            + 0.25 * complexity_fit
            + 0.20 * availability_score,
            4,
        )
        detail = (
            f"{emp.name} ({emp.employee_id}): score={total:.3f} "
            f"[expertise={expertise_score:.2f}, perf={performance_score:.2f}, "
            f"complexity_fit={complexity_fit:.2f}, availability={availability_score:.2f}, "
            f"active_projects={emp.active_projects_count}/{emp.max_concurrent_projects}]"
        )
        return total, detail

    def select_pm_and_backup(
        self,
        *,
        domain_tags: Sequence[str],
        complexity_tier: Literal["low", "medium", "high"],
    ) -> Tuple[EmployeeProfile, Optional[EmployeeProfile], str]:
        """Select primary active PM and independent backup PM from existing qualified employees first (PROJ-003, PROJ-015, PROJ-017)."""
        eligible: List[Tuple[float, str, EmployeeProfile]] = []
        for emp in self._employees.values():
            if emp.is_founder_assistant:
                continue
            if emp.role_category != "PM" or emp.has_engineering_write_flag:
                continue
            if not emp.available or emp.active_projects_count >= emp.max_concurrent_projects:
                continue
            score, explanation = self.score_pm_candidate(
                emp, domain_tags=domain_tags, complexity_tier=complexity_tier
            )
            eligible.append((score, explanation, emp))

        if not eligible:
            raise UnstaffedProjectError(
                "PROJ-015/017: No available qualified PM without engineering write flags has capacity; "
                "refusing to auto-create duplicate employees without Founder approval."
            )

        eligible.sort(
            key=lambda item: (
                item[0],
                item[2].reports_to_id == "emp-ceo-jarvis",
                -item[2].active_projects_count,
            ),
            reverse=True,
        )
        primary_score, primary_reason, primary = eligible[0]
        del primary_score
        backup = eligible[1][2] if len(eligible) > 1 else None

        primary.active_projects_count += 1
        backup_clause = f"; backup={backup.employee_id} ({backup.name})" if backup else "; backup=none_available"
        return (
            primary.model_copy(deep=True),
            backup.model_copy(deep=True) if backup else None,
            f"Selected by multi-factor PM evaluation: {primary_reason}{backup_clause}",
        )

    def select_specialist(
        self,
        role_category: Literal["ENGINEER", "QA"],
        *,
        exclude_ids: Sequence[str] = (),
        domain_tags: Sequence[str] = (),
    ) -> EmployeeProfile:
        """Select an eligible existing Engineer or independent QA specialist without touching Founder Assistant (MGR-001, MGR-004)."""
        excluded = set(exclude_ids)
        req_domains = {d.lower() for d in domain_tags}
        candidates: List[Tuple[float, EmployeeProfile]] = []
        for emp in self._employees.values():
            if emp.is_founder_assistant or emp.employee_id in excluded:
                continue
            if emp.role_category != role_category or not emp.available:
                continue
            overlap = len(req_domains & {d.lower() for d in emp.domains})
            score = emp.qa_pass_rate * 0.6 + min(0.4, overlap * 0.15) - emp.active_projects_count * 0.1
            candidates.append((score, emp))

        if not candidates:
            raise UnstaffedProjectError(f"No available eligible specialist for role_category='{role_category}'.")

        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1].model_copy(deep=True)

    def assert_active_pm_authority(self, project: ProjectRecord, acting_pm_id: str) -> None:
        """Enforce PROJ-015: two PMs never make conflicting decisions on one project."""
        if acting_pm_id != project.active_pm_id:
            raise PMConflictAuthorityError(
                f"PROJ-015 violation: PM '{acting_pm_id}' cannot make decisions on project '{project.project_id}' "
                f"while '{project.active_pm_id}' holds active PM authority."
            )

    def sync_backup_context(
        self,
        project: ProjectRecord,
        *,
        open_blockers: Optional[Sequence[str]] = None,
    ) -> PMHandoverContext:
        """Keep backup PM's handover snapshot continuously updated after every project transition (PROJ-017)."""
        integrated = [m.module_id for m in project.module_plan if m.status == "integrated"]
        pending = [m.module_id for m in project.module_plan if m.status != "integrated"]
        latest_ver = project.integrated_snapshots[-1].version if project.integrated_snapshots else None

        ctx = project.handover_context
        ctx.active_pm_id = project.active_pm_id
        ctx.backup_pm_id = project.backup_pm_id
        ctx.current_stage = project.current_stage
        ctx.current_phase = project.current_phase
        ctx.scope_statement = project.scope_statement
        ctx.module_plan_approved = project.module_plan_approved_by_founder
        ctx.integrated_modules = integrated
        ctx.pending_modules = pending
        ctx.latest_snapshot_version = latest_ver
        if open_blockers is not None:
            ctx.open_blockers = list(open_blockers)
        ctx.last_synced_at = utc_now_iso()
        return ctx.model_copy(deep=True)

    def handover_to_backup_pm(
        self,
        project: ProjectRecord,
        *,
        reason: str = "Primary PM unavailable",
        mark_previous_unavailable: bool = True,
    ) -> PMHandoverReceipt:
        """Execute lossless automatic handover from active PM to synced backup PM (PROJ-012, PROJ-015, PROJ-017)."""
        prev_pm_id = project.active_pm_id
        backup_id = project.backup_pm_id
        if not backup_id:
            raise UnstaffedProjectError(
                f"Project '{project.project_id}' has no available backup PM configured for handover."
            )

        backup_emp = self._employees.get(backup_id)
        if backup_emp is None or not backup_emp.available:
            raise UnstaffedProjectError(
                f"Designated backup PM '{backup_id}' is unavailable for handover."
            )

        if prev_pm_id in self._employees:
            prev_emp = self._employees[prev_pm_id]
            prev_emp.active_projects_count = max(0, prev_emp.active_projects_count - 1)
            if mark_previous_unavailable:
                prev_emp.available = False

        backup_emp.active_projects_count += 1

        next_backups = [
            e
            for e in self._employees.values()
            if e.role_category == "PM"
            and not e.has_engineering_write_flag
            and not e.is_founder_assistant
            and e.available
            and e.employee_id not in (prev_pm_id, backup_id)
            and e.active_projects_count < e.max_concurrent_projects
        ]
        next_backup_id = next_backups[0].employee_id if next_backups else None

        self.sync_backup_context(project)
        ctx_digest = sha256_str(json.dumps(project.handover_context.model_dump(), sort_keys=True))

        approvals_count = sum(1 for st in project.stages.values() if st.hierarchy_approved) + (
            1 if project.module_plan_approved_by_founder else 0
        )
        project.active_pm_id = backup_id
        project.backup_pm_id = next_backup_id
        project.handover_context.handover_count += 1
        self.sync_backup_context(project)

        receipt = PMHandoverReceipt(
            project_id=project.project_id,
            previous_pm_id=prev_pm_id,
            new_active_pm_id=backup_id,
            new_backup_pm_id=next_backup_id,
            reason=reason,
            preserved_approvals_count=approvals_count,
            preserved_snapshots_count=len(project.integrated_snapshots),
            preserved_events_count=len(project.events),
            context_sha256=ctx_digest,
        )
        project.handover_history.append(receipt)
        return receipt

    def propose_promotion(
        self,
        *,
        employee_id: str,
        proposed_designation: str,
        proposed_role_category: Literal["DEPT_HEAD", "PM", "ENGINEER", "QA"],
        proposed_reports_to_id: str,
        proposed_by_id: str,
        justification: str,
    ) -> PromotionProposal:
        """Create a pending promotion proposal without mutating employee designation until Founder approves (PROJ-017, ORG-016)."""
        if employee_id not in self._employees:
            raise KeyError(f"Employee '{employee_id}' not found.")
        emp = self._employees[employee_id]
        if emp.is_founder_assistant:
            raise PermissionError("MGR-004 violation: Founder Assistant cannot be reassigned or promoted.")

        proposal = PromotionProposal(
            employee_id=employee_id,
            previous_designation=emp.designation,
            proposed_designation=proposed_designation,
            previous_role_category=emp.role_category,
            proposed_role_category=proposed_role_category,
            proposed_reports_to_id=proposed_reports_to_id,
            proposed_by_id=proposed_by_id,
            justification=justification,
        )
        self._promotions[proposal.proposal_id] = proposal
        return proposal.model_copy(deep=True)

    def decide_promotion(
        self,
        proposal_id: str,
        *,
        actor_id: str,
        approve: bool,
    ) -> PromotionProposal:
        """Apply or reject a promotion ONLY when authorized by the human Founder (PROJ-017, ORG-016)."""
        if not actor_id.lower().startswith("founder"):
            raise PromotionApprovalRequiredError(
                "PROJ-017 / ORG-016 violation: Promoting or changing an employee's designation always needs the Founder's approval."
            )
        if proposal_id not in self._promotions:
            raise KeyError(f"Promotion proposal '{proposal_id}' not found.")

        proposal = self._promotions[proposal_id]
        if proposal.status != "pending_founder_approval":
            return proposal.model_copy(deep=True)

        proposal.decided_by_founder_id = actor_id
        proposal.decided_at = utc_now_iso()
        if approve:
            proposal.status = "approved"
            emp = self._employees[proposal.employee_id]
            emp.designation = proposal.proposed_designation
            emp.role_category = proposal.proposed_role_category
            emp.reports_to_id = proposal.proposed_reports_to_id
            emp.seniority_level = min(5, emp.seniority_level + 1)
            if proposal.proposed_role_category == "PM":
                emp.has_engineering_write_flag = False
        else:
            proposal.status = "rejected"
        return proposal.model_copy(deep=True)

    def list_promotions(self) -> List[PromotionProposal]:
        return [p.model_copy(deep=True) for p in self._promotions.values()]
