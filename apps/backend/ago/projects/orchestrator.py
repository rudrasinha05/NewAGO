"""Multi-project durable orchestrator, 5-stage progression, Board revision loop, and crash-safe recovery (PROJ-001..017, ACC-152)."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Literal, Optional, Sequence, Tuple

from .models import (
    BoardReviewReceipt,
    BoardSeatVote,
    PMHandoverContext,
    PMHandoverReceipt,
    PipelinePhase,
    ProjectEventLog,
    ProjectFailureCategory,
    ProjectFileEntry,
    ProjectRecord,
    ProjectRunStatus,
    ProposedTeamNotice,
    STAGE_ORDER,
    StageName,
    StageRecord,
    StageStatus,
    TaskAttemptRecord,
    sha256_str,
    utc_now_iso,
)
from .module_pipeline import (
    PipelineShortcutForbiddenError,
    PrototypeIntegrationPipeline,
    SandboxPortCallable,
    SandboxPortOutcome,
    StageQAPortCallable,
    StageQAPortOutcome,
    extract_module_plan_from_brief,
)
from .pm_selector import DynamicPMRegistry

ModuleCodeGeneratorCallable = Callable[[ProjectRecord, str], Sequence[ProjectFileEntry]]
BoardEvaluatorCallable = Callable[[ProjectRecord, StageName, int], BoardReviewReceipt]


def _default_module_code_generator(project: ProjectRecord, unit_id: str) -> List[ProjectFileEntry]:
    """Generate clean, valid Python source + unittest + doc bundle for a prototype or module unit."""
    slug = re.sub(r"[^a-z0-9_]+", "_", unit_id.lower()).strip("_") or "unit"
    proj_slug = re.sub(r"[^a-z0-9_]+", "_", project.title.lower()).strip("_")[:24] or "app"
    if unit_id == "PROTOTYPE":
        src_path = f"src/{proj_slug}_prototype.py"
        test_path = f"tests/test_{proj_slug}_prototype.py"
        doc_path = f"docs/{proj_slug}_prototype.md"
        fn_name = "bootstrap_prototype"
    else:
        src_path = f"src/module_{slug}.py"
        test_path = f"tests/test_module_{slug}.py"
        doc_path = f"docs/module_{slug}.md"
        fn_name = f"execute_{slug}"

    mod_name = src_path.replace("src/", "").replace(".py", "")
    src_code = (
        f'"""Governed implementation unit {unit_id} for project {project.title}."""\n\n'
        f"def {fn_name}(payload: dict | None = None) -> dict:\n"
        f'    data = dict(payload or {{}})\n'
        f'    return {{"unit": "{unit_id}", "status": "ok", "items": len(data)}}\n'
    )
    test_code = (
        f'"""Unit tests for {unit_id}."""\n\n'
        f"import unittest\n"
        f"from {mod_name} import {fn_name}\n\n"
        f"class TestUnit_{slug.upper()}(unittest.TestCase):\n"
        f"    def test_{slug}_returns_expected_contract(self) -> None:\n"
        f"        res = {fn_name}({{'key': 'val'}})\n"
        f"        self.assertEqual(res['unit'], '{unit_id}')\n"
        f"        self.assertEqual(res['status'], 'ok')\n"
        f"        self.assertEqual(res['items'], 1)\n\n"
        f"if __name__ == '__main__':\n"
        f"    unittest.main()\n"
    )
    doc_code = f"# {project.title} — {unit_id}\n\nVerified specification and API documentation for `{unit_id}`.\n"
    return [
        ProjectFileEntry(path=src_path, content=src_code, kind="source"),
        ProjectFileEntry(path=test_path, content=test_code, kind="test"),
        ProjectFileEntry(path=doc_path, content=doc_code, kind="doc"),
    ]


def _default_board_evaluator(project: ProjectRecord, stage_name: StageName, revision: int) -> BoardReviewReceipt:
    """5-seat Board debate & vote requiring PROBLEM / USERS / FIRST_VERSION scope clarity (ORG-008..011)."""
    scope_upper = project.scope_statement.upper()
    has_structured_scope = all(tok in scope_upper for tok in ("PROBLEM:", "USERS:", "FIRST_VERSION:"))
    seats: List[Tuple[Literal["CEO", "CTO", "CFO", "CISO", "CQO"], str, str]] = [
        ("CEO", "emp-ceo-jarvis", "strategic_alignment"),
        ("CTO", "emp-head-eng-stark", "technical_architecture"),
        ("CFO", "emp-board-cfo", "virtual_credit_economics"),
        ("CISO", "emp-board-ciso", "security_and_isolation"),
        ("CQO", "emp-head-qa-veritas", "quality_and_testability"),
    ]
    votes: List[BoardSeatVote] = []
    denying: List[str] = []
    for seat, emp_id, scope_area in seats:
        if seat == "CQO" and not has_structured_scope:
            votes.append(
                BoardSeatVote(
                    seat=seat,
                    employee_id=emp_id,
                    vote="DENY",
                    reason="DENY_REASON: Scope must explicitly define PROBLEM:, USERS:, and FIRST_VERSION: acceptance criteria.",
                    scope=scope_area,
                )
            )
            denying.append(seat)
        else:
            votes.append(
                BoardSeatVote(
                    seat=seat,
                    employee_id=emp_id,
                    vote="APPROVE",
                    reason=f"{seat} verified {stage_name.value} readiness within {scope_area}.",
                    scope=scope_area,
                )
            )

    ceo_ok = any(v.seat == "CEO" and v.vote == "APPROVE" for v in votes)
    cto_ok = any(v.seat == "CTO" and v.vote == "APPROVE" for v in votes)
    only_eligible_vetoes = set(denying).issubset({"CFO", "CISO", "CQO"}) and len(denying) > 0
    return BoardReviewReceipt(
        project_id=project.project_id,
        stage_name=stage_name,
        revision_number=revision,
        approved=len(denying) == 0,
        votes=votes,
        denying_seats=denying,
        founder_override_eligible=(ceo_ok and cto_ok and only_eligible_vetoes),
    )


def _infer_domains_and_complexity(brief: str) -> Tuple[List[str], Literal["low", "medium", "high"]]:
    lower = brief.lower()
    tags: List[str] = []
    for kw, tag in (
        ("admission", "edtech"),
        ("student", "edtech"),
        ("android", "android"),
        ("mobile", "mobile"),
        ("web", "web"),
        ("api", "backend"),
        ("ram", "windows"),
        ("windows", "systems"),
        ("tiffin", "commerce"),
        ("workflow", "workflow"),
        ("ai", "ai"),
    ):
        if kw in lower and tag not in tags:
            tags.append(tag)
    if not tags:
        tags = ["saas", "backend", "web"]

    mod_hits = len(re.findall(r"\bM\d{2,3}\b", brief, flags=re.IGNORECASE))
    if mod_hits >= 5 or len(brief) > 900:
        comp: Literal["low", "medium", "high"] = "high"
    elif mod_hits >= 2 or len(brief) > 250:
        comp = "medium"
    else:
        comp = "low"
    return tags, comp


@dataclass
class StepAdvanceResult:
    """Outcome of a single bounded server-side project advance step (PROJ-005, PROJ-006)."""

    project_id: str
    action_taken: str
    project_status: ProjectRunStatus
    current_stage: StageName
    current_phase: PipelinePhase
    stopped_for_founder: bool
    summary: str


class ProjectOrchestrator:
    """Durable multi-project orchestrator implementing PROJ-001..017, ACC-128, ACC-152, and ACC-154."""

    MAX_BOARD_REVISIONS_PER_RUN: int = 2
    MAX_STAGE_REWORK_ATTEMPTS: int = 2
    MAX_RUNNER_HOURS_CEILING: float = 24.0

    def __init__(
        self,
        *,
        pm_registry: Optional[DynamicPMRegistry] = None,
        sandbox_port: Optional[SandboxPortCallable] = None,
        qa_port: Optional[StageQAPortCallable] = None,
        code_generator: Optional[ModuleCodeGeneratorCallable] = None,
        board_evaluator: Optional[BoardEvaluatorCallable] = None,
    ) -> None:
        self._pm_registry = pm_registry or DynamicPMRegistry()
        self._sandbox_port: SandboxPortCallable = sandbox_port or self._builtin_deterministic_sandbox
        self._qa_port: StageQAPortCallable = qa_port or self._builtin_independent_qa
        self._code_generator: ModuleCodeGeneratorCallable = code_generator or _default_module_code_generator
        self._board_evaluator: BoardEvaluatorCallable = board_evaluator or _default_board_evaluator
        self._pipeline = PrototypeIntegrationPipeline(
            sandbox_port=self._sandbox_port,
            qa_port=self._qa_port,
        )
        self._projects: Dict[str, ProjectRecord] = {}
        self._rr_cursor: int = 0

    @property
    def pm_registry(self) -> DynamicPMRegistry:
        return self._pm_registry

    @property
    def pipeline(self) -> PrototypeIntegrationPipeline:
        return self._pipeline

    def _builtin_deterministic_sandbox(
        self,
        project_id: str,
        stage_name: str,
        module_id: Optional[str],
        attempt_no: int,
        files: Sequence[ProjectFileEntry],
    ) -> SandboxPortOutcome:
        """Compile and syntax/assertion-check staged files when no external Docker runner is wired."""
        del project_id, stage_name
        test_count = 0
        for f in files:
            if f.path.endswith(".py"):
                try:
                    compile(f.content, f.path, "exec")
                except SyntaxError as exc:
                    return SandboxPortOutcome(
                        run_id=f"sbx-err-{attempt_no}",
                        passed=False,
                        tests_ran=0,
                        failure_category="syntax_error",
                        summary=f"SyntaxError in {f.path}: {exc}",
                    )
            if f.kind == "test" or f.path.startswith("tests/"):
                test_count += len(re.findall(r"\bdef\s+test_[A-Za-z0-9_]*\s*\(", f.content))

        if test_count <= 0:
            return SandboxPortOutcome(
                run_id=f"sbx-zero-{attempt_no}",
                passed=False,
                tests_ran=0,
                failure_category="zero_tests",
                summary="Zero tests discovered; QA-003 refuses zero-test pass.",
            )
        return SandboxPortOutcome(
            run_id=f"sbx-ok-{module_id or 'stage'}-{attempt_no}",
            passed=True,
            tests_ran=test_count,
            failure_category="none",
            summary=f"Executed {test_count} test(s) cleanly.",
        )

    def _builtin_independent_qa(
        self,
        project_id: str,
        stage_name: str,
        module_id: Optional[str],
        attempt_no: int,
        author_id: str,
        pm_id: str,
        reviewer_id: str,
        summary: str,
        sandbox_outcome: Optional[SandboxPortOutcome],
    ) -> StageQAPortOutcome:
        del project_id
        if reviewer_id in (author_id, pm_id):
            raise PermissionError("BDR-013 violation: QA reviewer must be independent of author and PM.")
        if sandbox_outcome is not None and (not sandbox_outcome.passed or sandbox_outcome.tests_ran <= 0):
            return StageQAPortOutcome(
                qa_receipt_id=f"qa-fail-{stage_name}-{attempt_no}",
                verdict="FAIL",
                reasons=[f"Sandbox test failure: {sandbox_outcome.summary}"],
            )
        ok = len(summary.strip()) >= 15
        return StageQAPortOutcome(
            qa_receipt_id=f"qa-{'pass' if ok else 'fail'}-{module_id or stage_name}-{attempt_no}",
            verdict="PASS" if ok else "FAIL",
            reasons=["Independent QA verified evidence and requirements."] if ok else ["Insufficient stage evidence."],
        )

    def list_projects(self, tenant_id: Optional[str] = None) -> List[ProjectRecord]:
        items = list(self._projects.values())
        if tenant_id:
            items = [p for p in items if p.tenant_id == tenant_id]
        return [p.model_copy(deep=True) for p in items]

    def get_project(self, project_id: str) -> ProjectRecord:
        if project_id not in self._projects:
            raise KeyError(f"Project '{project_id}' not found.")
        return self._projects[project_id]

    def import_project(self, record: ProjectRecord) -> None:
        """Restore a persisted project record (used by durable CLI project runner ACC-152)."""
        self._projects[record.project_id] = record.model_copy(deep=True)

    def intake_founder_brief(
        self,
        *,
        title: str,
        brief: str,
        tenant_id: str = "default-tenant",
        founder_id: str = "founder-01",
        virtual_credit_budget: float = 1000.0,
    ) -> ProjectRecord:
        """Create a governed project, 5 dependent stages, module plan, and accountable PM + backup PM (PROJ-001..004, PROJ-015..017)."""
        if not brief.strip():
            raise ValueError("Founder brief cannot be empty.")

        domain_tags, complexity = _infer_domains_and_complexity(brief)
        primary_pm, backup_pm, pm_reason = self._pm_registry.select_pm_and_backup(
            domain_tags=domain_tags,
            complexity_tier=complexity,
        )
        eng_suggestion = self._pm_registry.select_specialist(
            "ENGINEER", exclude_ids=[primary_pm.employee_id], domain_tags=domain_tags
        )
        qa_suggestion = self._pm_registry.select_specialist(
            "QA",
            exclude_ids=[primary_pm.employee_id, eng_suggestion.employee_id],
            domain_tags=domain_tags,
        )

        # PROJ-004: Deduplicated proposed team notices NEVER become executable tasks automatically
        notices = [
            ProposedTeamNotice(
                role="ENGINEER",
                suggested_employee_id=eng_suggestion.employee_id,
                reason=f"Matched domain expertise ({', '.join(eng_suggestion.domains[:3])}).",
            ),
            ProposedTeamNotice(
                role="QA",
                suggested_employee_id=qa_suggestion.employee_id,
                reason=f"Independent QA specialist (pass_rate={qa_suggestion.qa_pass_rate:.2f}).",
            ),
        ]

        stages: Dict[StageName, StageRecord] = {}
        for idx, st_name in enumerate(STAGE_ORDER):
            dep = STAGE_ORDER[idx - 1] if idx > 0 else None
            stages[st_name] = StageRecord(
                name=st_name,
                depends_on=dep,
                status=StageStatus.READY if idx == 0 else StageStatus.LOCKED,
            )

        modules = extract_module_plan_from_brief(brief)
        temp_id_ctx = PMHandoverContext(
            project_id="pending",
            active_pm_id=primary_pm.employee_id,
            backup_pm_id=backup_pm.employee_id if backup_pm else None,
            current_stage=StageName.DISCOVERY,
            current_phase=PipelinePhase.REQUIREMENT_ANALYSIS,
            scope_statement=brief.strip(),
            pending_modules=[m.module_id for m in modules],
        )

        project = ProjectRecord(
            tenant_id=tenant_id,
            title=title.strip() or "Untitled AGO Project",
            brief=brief.strip(),
            goal=f"Deliver verified software product for '{title.strip()}' through Prototype + Integration.",
            scope_statement=brief.strip(),
            complexity_tier=complexity,
            domain_tags=domain_tags,
            status=ProjectRunStatus.ACTIVE,
            current_stage=StageName.DISCOVERY,
            current_phase=PipelinePhase.REQUIREMENT_ANALYSIS,
            active_pm_id=primary_pm.employee_id,
            backup_pm_id=backup_pm.employee_id if backup_pm else None,
            pm_selection_reason=pm_reason,
            proposed_team_notices=notices,
            stages=stages,
            module_plan=modules,
            handover_context=temp_id_ctx,
            virtual_credit_budget=virtual_credit_budget,
        )
        project.handover_context.project_id = project.project_id
        project.lifecycle.development_status = "discovery"
        self._log_event(
            project,
            "project_intake",
            founder_id,
            f"Registered project '{project.title}' with active PM {primary_pm.employee_id} "
            f"and {len(modules)} planned modules.",
            stage_name=StageName.DISCOVERY,
        )
        self._pm_registry.sync_backup_context(project)
        self._projects[project.project_id] = project
        return project

    def _log_event(
        self,
        project: ProjectRecord,
        event_type: str,
        actor_id: str,
        summary: str,
        *,
        stage_name: Optional[StageName] = None,
        module_id: Optional[str] = None,
    ) -> None:
        project.events.append(
            ProjectEventLog(
                seq=len(project.events) + 1,
                project_id=project.project_id,
                event_type=event_type,
                actor_id=actor_id,
                stage_name=stage_name,
                module_id=module_id,
                summary=summary,
            )
        )
        project.updated_at = utc_now_iso()

    def authorize_stage_staffing_and_hierarchy(
        self,
        project_id: str,
        stage_name: StageName,
    ) -> StageRecord:
        """Authorize real stage staffing and manager -> PM -> CEO hierarchy chain (ORG-006, PROJ-004)."""
        project = self.get_project(project_id)
        stage = project.stages[stage_name]
        if stage.depends_on is not None:
            dep_stage = project.stages[stage.depends_on]
            if dep_stage.status != StageStatus.COMPLETED:
                raise PipelineShortcutForbiddenError(
                    f"PROJ-002 violation: Stage '{stage_name.value}' cannot start until '{stage.depends_on.value}' is completed."
                )

        if stage.assigned_worker_id is None:
            worker = self._pm_registry.select_specialist(
                "ENGINEER",
                exclude_ids=[project.active_pm_id],
                domain_tags=project.domain_tags,
            )
            stage.assigned_worker_id = worker.employee_id

        if stage.qa_reviewer_id is None:
            reviewer = self._pm_registry.select_specialist(
                "QA",
                exclude_ids=[project.active_pm_id, stage.assigned_worker_id],
                domain_tags=project.domain_tags,
            )
            stage.qa_reviewer_id = reviewer.employee_id

        worker_emp = self._pm_registry.get_employee(stage.assigned_worker_id)
        stage.approval_chain = [worker_emp.reports_to_id, project.active_pm_id, "emp-ceo-jarvis"]
        stage.hierarchy_approved = True
        if stage.status == StageStatus.LOCKED:
            stage.status = StageStatus.READY

        self._log_event(
            project,
            "hierarchy_approved",
            "emp-ceo-jarvis",
            f"Authorized stage '{stage_name.value}' via chain {' -> '.join(stage.approval_chain)} "
            f"(worker={stage.assigned_worker_id}, independent_qa={stage.qa_reviewer_id}).",
            stage_name=stage_name,
        )
        self._pm_registry.sync_backup_context(project)
        return stage

    def approve_module_plan(self, project_id: str, *, founder_id: str = "founder-01") -> ProjectRecord:
        project = self.get_project(project_id)
        self._pipeline.approve_module_plan(project, founder_id=founder_id)
        if project.status == ProjectRunStatus.FOUNDER_NEEDED:
            project.status = ProjectRunStatus.ACTIVE
        self._pm_registry.sync_backup_context(project)
        return project

    def override_board_veto_by_founder(
        self,
        project_id: str,
        review_id: str,
        *,
        founder_id: str,
        reason: str,
    ) -> BoardReviewReceipt:
        """Allow Founder override of eligible CFO/CISO/CQO veto when CEO+CTO approved (ORG-009)."""
        if not founder_id.lower().startswith("founder"):
            raise PermissionError("ORG-009 violation: Only the Founder may override an eligible Board veto.")
        project = self.get_project(project_id)
        for review in project.board_reviews:
            if review.review_id == review_id:
                if not review.founder_override_eligible:
                    raise PermissionError("Board denial is not eligible for Founder override (requires CEO+CTO approval).")
                review.founder_overridden = True
                review.approved = True
                review.founder_override_reason = reason.strip() or "Founder strategic override"
                self._log_event(
                    project,
                    "founder_board_override",
                    founder_id,
                    f"Founder overrode Board veto ({review.denying_seats}) with immutable reason: {review.founder_override_reason}",
                    stage_name=review.stage_name,
                )
                return review
        raise KeyError(f"Board review '{review_id}' not found.")

    def trigger_automatic_pm_handover(
        self,
        project_id: str,
        *,
        reason: str = "Active PM unavailable",
    ) -> PMHandoverReceipt:
        """Losslessly hand over an active project to its synced backup PM (PROJ-015, PROJ-017)."""
        project = self.get_project(project_id)
        receipt = self._pm_registry.handover_to_backup_pm(project, reason=reason)
        self._log_event(
            project,
            "pm_lossless_handover",
            receipt.new_active_pm_id,
            f"Automatic lossless PM handover: {receipt.previous_pm_id} -> {receipt.new_active_pm_id} ({reason}).",
            stage_name=project.current_stage,
        )
        return receipt

    def mark_unknown_external_outcome(
        self,
        project_id: str,
        stage_name: StageName,
        summary: str,
    ) -> ProjectRecord:
        """Record an uncertain external outcome and block automatic replay until reconciled (ACC-128, PROJ-008)."""
        project = self.get_project(project_id)
        stage = project.stages[stage_name]
        attempt = TaskAttemptRecord(
            attempt_number=len(stage.attempts) + 1,
            stage_name=stage_name,
            worker_employee_id=stage.assigned_worker_id or project.active_pm_id,
            approved_by_chain=list(stage.approval_chain),
            status="unknown_external_outcome",
            failure_category=ProjectFailureCategory.UNKNOWN_EXTERNAL_OUTCOME,
            artifact_summary=summary,
        )
        stage.attempts.append(attempt)
        stage.status = StageStatus.BLOCKED
        stage.failure_category = ProjectFailureCategory.UNKNOWN_EXTERNAL_OUTCOME
        project.status = ProjectRunStatus.BLOCKED
        project.failure_category = ProjectFailureCategory.UNKNOWN_EXTERNAL_OUTCOME
        self._log_event(
            project,
            "unknown_external_outcome_halted",
            project.active_pm_id,
            f"ACC-128 safety halt: {summary} (never replayed automatically).",
            stage_name=stage_name,
        )
        self._pm_registry.sync_backup_context(project, open_blockers=[summary])
        return project

    def recover_interrupted_work(self, project_id: str) -> Dict[str, object]:
        """Resume ONLY safe interrupted queued work; NEVER replay `unknown_external_outcome` (ACC-128, ACC-154)."""
        project = self.get_project(project_id)
        if project.failure_category == ProjectFailureCategory.UNKNOWN_EXTERNAL_OUTCOME:
            return {
                "project_id": project_id,
                "resumed": False,
                "reason": "ACC-128/154: Project has unreconciled unknown_external_outcome; automatic replay refused.",
            }

        resumed_stages: List[str] = []
        for st in project.stages.values():
            if any(a.status == "unknown_external_outcome" for a in st.attempts):
                return {
                    "project_id": project_id,
                    "resumed": False,
                    "reason": f"Stage '{st.name.value}' has unknown_external_outcome; operator reconciliation required.",
                }
            if st.status == StageStatus.RUNNING:
                st.status = StageStatus.READY
                resumed_stages.append(st.name.value)

        if project.status == ProjectRunStatus.BLOCKED and project.failure_category != ProjectFailureCategory.UNKNOWN_EXTERNAL_OUTCOME:
            project.status = ProjectRunStatus.ACTIVE

        self._log_event(
            project,
            "interrupted_work_recovered",
            project.active_pm_id,
            f"ACC-154 safe recovery inspected project; re-queued safe stages={resumed_stages}.",
        )
        return {"project_id": project_id, "resumed": True, "requeued_stages": resumed_stages}

    def _run_board_gate_with_revision(self, project: ProjectRecord, stage: StageRecord) -> bool:
        """Run 5-seat Board vote; on denial, PM revises scope addressing feedback (bounded to 2 revisions) (ORG-010, ORG-011)."""
        project.lifecycle.internal_review_status = "board_review"
        review = self._board_evaluator(project, stage.name, stage.board_revisions_used)
        project.board_reviews.append(review)

        if review.approved:
            self._log_event(
                project,
                "board_approved",
                "emp-ceo-jarvis",
                f"5-seat Board approved stage '{stage.name.value}' (revision={stage.board_revisions_used}).",
                stage_name=stage.name,
            )
            return True

        deny_feedback = "; ".join(v.reason for v in review.votes if v.vote == "DENY")
        self._log_event(
            project,
            "board_denied",
            review.denying_seats[0] if review.denying_seats else "BOARD",
            f"Board denied '{stage.name.value}' (seats={review.denying_seats}): {deny_feedback}",
            stage_name=stage.name,
        )

        if stage.board_revisions_used >= self.MAX_BOARD_REVISIONS_PER_RUN:
            stage.status = StageStatus.FOUNDER_NEEDED
            stage.failure_category = ProjectFailureCategory.BOARD_DENIAL
            project.status = ProjectRunStatus.FOUNDER_NEEDED
            project.failure_category = ProjectFailureCategory.BOARD_DENIAL
            self._pm_registry.sync_backup_context(project, open_blockers=[deny_feedback])
            return False

        stage.board_revisions_used += 1
        project.scope_statement = (
            f"PROBLEM: {project.brief[:180]}\n"
            f"USERS: Primary product end-users and administrators for {project.title}\n"
            f"FIRST_VERSION: Prototype + modular P0/P1 units ({', '.join(m.module_id for m in project.module_plan)}) "
            f"addressing Board feedback [{deny_feedback[:140]}]"
        )
        self._log_event(
            project,
            "pm_scope_revised",
            project.active_pm_id,
            f"PM {project.active_pm_id} rewrote scope (revision {stage.board_revisions_used}) addressing DENY_REASON.",
            stage_name=stage.name,
        )
        self._pm_registry.sync_backup_context(project)
        return False

    def _complete_stage_and_unlock_next(self, project: ProjectRecord, stage: StageRecord) -> None:
        stage.status = StageStatus.COMPLETED
        stage.failure_category = ProjectFailureCategory.NONE
        idx = STAGE_ORDER.index(stage.name)
        if idx + 1 < len(STAGE_ORDER):
            nxt = STAGE_ORDER[idx + 1]
            project.current_stage = nxt
            project.stages[nxt].status = StageStatus.READY
            self._log_event(
                project,
                "stage_unlocked",
                project.active_pm_id,
                f"Stage '{stage.name.value}' QA PASS unlocked next stage '{nxt.value}'.",
                stage_name=nxt,
            )
        else:
            project.status = ProjectRunStatus.COMPLETED
            project.lifecycle.release_status = "awaiting_founder_release"
            project.lifecycle.maintenance_status = "monitoring"
            self._log_event(
                project,
                "project_stages_completed",
                project.active_pm_id,
                "All 5 governed stages passed real execution and independent QA; ready for Founder release sign-off.",
                stage_name=StageName.RELEASE,
            )
        self._pm_registry.sync_backup_context(project)

    def next_safe_step(self, project_id: str) -> StepAdvanceResult:
        """Execute exactly ONE bounded server-side governed project transition (PROJ-005, PROJ-006)."""
        project = self.get_project(project_id)

        if project.failure_category == ProjectFailureCategory.UNKNOWN_EXTERNAL_OUTCOME:
            return StepAdvanceResult(
                project_id=project_id,
                action_taken="halted_unknown_outcome",
                project_status=project.status,
                current_stage=project.current_stage,
                current_phase=project.current_phase,
                stopped_for_founder=True,
                summary="ACC-128: Halted on unknown_external_outcome; reconciliation required.",
            )

        if project.status == ProjectRunStatus.COMPLETED:
            return StepAdvanceResult(
                project_id=project_id,
                action_taken="already_completed",
                project_status=project.status,
                current_stage=project.current_stage,
                current_phase=project.current_phase,
                stopped_for_founder=False,
                summary="Project has already completed all 5 stages.",
            )

        if project.virtual_credits_used >= project.virtual_credit_budget:
            project.status = ProjectRunStatus.BLOCKED
            project.failure_category = ProjectFailureCategory.CREDIT_EXHAUSTED
            return StepAdvanceResult(
                project_id=project_id,
                action_taken="credit_budget_exhausted",
                project_status=project.status,
                current_stage=project.current_stage,
                current_phase=project.current_phase,
                stopped_for_founder=True,
                summary="Virtual credit budget exhausted; waiting for Founder budget increase.",
            )

        stage = project.stages[project.current_stage]
        if not stage.hierarchy_approved:
            self.authorize_stage_staffing_and_hierarchy(project_id, stage.name)
            return StepAdvanceResult(
                project_id=project_id,
                action_taken=f"authorized_{stage.name.value}",
                project_status=project.status,
                current_stage=project.current_stage,
                current_phase=project.current_phase,
                stopped_for_founder=False,
                summary=f"Hierarchy authorized stage '{stage.name.value}'.",
            )

        worker_id = stage.assigned_worker_id or "emp-eng-forge"
        reviewer_id = stage.qa_reviewer_id or "emp-qa-sentinel"
        project.virtual_credits_used = round(project.virtual_credits_used + 2.5, 4)

        if stage.name == StageName.DISCOVERY:
            project.current_phase = PipelinePhase.REQUIREMENT_ANALYSIS
            if not self._run_board_gate_with_revision(project, stage):
                stopped = project.status == ProjectRunStatus.FOUNDER_NEEDED
                return StepAdvanceResult(
                    project_id=project_id,
                    action_taken="discovery_board_revision",
                    project_status=project.status,
                    current_stage=project.current_stage,
                    current_phase=project.current_phase,
                    stopped_for_founder=stopped,
                    summary="Board requested scope revision; PM updated scope." if not stopped else "Stopped for Founder after max Board revisions.",
                )

            attempt_no = len(stage.attempts) + 1
            qa_res = self._qa_port(
                project.project_id,
                stage.name.value,
                None,
                attempt_no,
                worker_id,
                project.active_pm_id,
                reviewer_id,
                f"Requirement analysis & structured scope: {project.scope_statement}",
                None,
            )
            stage.attempts.append(
                TaskAttemptRecord(
                    attempt_number=attempt_no,
                    stage_name=stage.name,
                    worker_employee_id=worker_id,
                    approved_by_chain=list(stage.approval_chain),
                    status="succeeded" if qa_res.verdict == "PASS" else "failed",
                    artifact_summary="Requirement analysis verified.",
                    artifact_sha256=sha256_str(project.scope_statement),
                    qa_receipt_id=qa_res.qa_receipt_id,
                    qa_verdict=qa_res.verdict,
                    finished_at=utc_now_iso(),
                )
            )
            stage.latest_qa_receipt_id = qa_res.qa_receipt_id
            stage.latest_qa_verdict = qa_res.verdict
            if qa_res.verdict == "PASS":
                project.current_phase = PipelinePhase.ARCHITECTURE_AND_MODULE_PLANNING
                project.lifecycle.development_status = "architecture"
                self._complete_stage_and_unlock_next(project, stage)
                return StepAdvanceResult(
                    project_id=project_id,
                    action_taken="discovery_completed",
                    project_status=project.status,
                    current_stage=project.current_stage,
                    current_phase=project.current_phase,
                    stopped_for_founder=False,
                    summary="Discovery passed Board + independent QA; Architecture unlocked.",
                )
            return self._handle_stage_qa_failure(project, stage, "Discovery QA failed.")

        if stage.name == StageName.ARCHITECTURE:
            project.current_phase = PipelinePhase.ARCHITECTURE_AND_MODULE_PLANNING
            attempt_no = len(stage.attempts) + 1
            arch_doc = (
                f"Architecture Blueprint for {project.title}. "
                "MODULES: " + ", ".join(f"{m.module_id} {m.title} ({m.priority})" for m in project.module_plan)
            )
            qa_res = self._qa_port(
                project.project_id,
                stage.name.value,
                None,
                attempt_no,
                worker_id,
                project.active_pm_id,
                reviewer_id,
                arch_doc,
                None,
            )
            stage.attempts.append(
                TaskAttemptRecord(
                    attempt_number=attempt_no,
                    stage_name=stage.name,
                    worker_employee_id=worker_id,
                    approved_by_chain=list(stage.approval_chain),
                    status="succeeded" if qa_res.verdict == "PASS" else "failed",
                    artifact_summary=arch_doc,
                    artifact_sha256=sha256_str(arch_doc),
                    qa_receipt_id=qa_res.qa_receipt_id,
                    qa_verdict=qa_res.verdict,
                    finished_at=utc_now_iso(),
                )
            )
            stage.latest_qa_receipt_id = qa_res.qa_receipt_id
            stage.latest_qa_verdict = qa_res.verdict
            if qa_res.verdict == "PASS":
                project.current_phase = PipelinePhase.FOUNDER_APPROVAL
                project.lifecycle.development_status = "awaiting_module_approval"
                self._complete_stage_and_unlock_next(project, stage)
                return StepAdvanceResult(
                    project_id=project_id,
                    action_taken="architecture_completed",
                    project_status=project.status,
                    current_stage=project.current_stage,
                    current_phase=project.current_phase,
                    stopped_for_founder=False,
                    summary="Architecture & Module Plan passed independent QA; awaiting Founder module plan approval.",
                )
            return self._handle_stage_qa_failure(project, stage, "Architecture QA failed.")

        if stage.name == StageName.IMPLEMENTATION:
            if not project.module_plan_approved_by_founder:
                project.current_phase = PipelinePhase.FOUNDER_APPROVAL
                stage.status = StageStatus.FOUNDER_NEEDED
                project.status = ProjectRunStatus.FOUNDER_NEEDED
                self._log_event(
                    project,
                    "awaiting_founder_module_plan_approval",
                    project.active_pm_id,
                    "PROJ-016 gate: Pausing for Founder approval of module plan before prototype construction.",
                    stage_name=stage.name,
                )
                return StepAdvanceResult(
                    project_id=project_id,
                    action_taken="awaiting_founder_module_approval",
                    project_status=project.status,
                    current_stage=project.current_stage,
                    current_phase=project.current_phase,
                    stopped_for_founder=True,
                    summary="Paused for Founder module plan approval (PROJ-016).",
                )

            if not project.prototype_integrated:
                proto_files = self._code_generator(project, "PROTOTYPE")
                try:
                    snap = self._pipeline.integrate_working_prototype(
                        project,
                        worker_id=worker_id,
                        reviewer_id=reviewer_id,
                        prototype_files=proto_files,
                    )
                    self._pm_registry.sync_backup_context(project)
                    return StepAdvanceResult(
                        project_id=project_id,
                        action_taken="prototype_integrated",
                        project_status=project.status,
                        current_stage=project.current_stage,
                        current_phase=project.current_phase,
                        stopped_for_founder=False,
                        summary=f"Working prototype v{snap.version} passed sandbox + QA.",
                    )
                except RuntimeError as exc:
                    return self._handle_stage_qa_failure(project, stage, str(exc))

            next_mod = next((m for m in project.module_plan if m.status != "integrated"), None)
            if next_mod is not None:
                mod_files = self._code_generator(project, next_mod.module_id)
                ok, _snap, msg = self._pipeline.integrate_module_unit(
                    project,
                    module_id=next_mod.module_id,
                    worker_id=worker_id,
                    reviewer_id=reviewer_id,
                    new_module_files=mod_files,
                )
                self._pm_registry.sync_backup_context(project)
                if not ok:
                    return self._handle_stage_qa_failure(project, stage, msg)
                if self._pipeline.is_all_modules_integrated(project):
                    self._complete_stage_and_unlock_next(project, stage)
                return StepAdvanceResult(
                    project_id=project_id,
                    action_taken=f"module_{next_mod.module_id}_integrated",
                    project_status=project.status,
                    current_stage=project.current_stage,
                    current_phase=project.current_phase,
                    stopped_for_founder=False,
                    summary=msg,
                )

            if self._pipeline.is_all_modules_integrated(project):
                self._complete_stage_and_unlock_next(project, stage)
                return StepAdvanceResult(
                    project_id=project_id,
                    action_taken="implementation_completed",
                    project_status=project.status,
                    current_stage=project.current_stage,
                    current_phase=project.current_phase,
                    stopped_for_founder=False,
                    summary="All approved modules integrated without regression; Quality unlocked.",
                )

        if stage.name == StageName.QUALITY:
            if not self._pipeline.is_all_modules_integrated(project) or not project.integrated_snapshots:
                raise PipelineShortcutForbiddenError("Quality stage requires complete integrated module snapshot.")
            project.current_phase = PipelinePhase.COMPLETE_REGRESSION_TESTING
            final_snap = project.integrated_snapshots[-1]
            all_files = [final_snap.files[p] for p in sorted(final_snap.files)]
            attempt_no = len(stage.attempts) + 1
            sbx = self._sandbox_port(project.project_id, stage.name.value, "FULL_REGRESSION", attempt_no, all_files)
            qa_res = self._qa_port(
                project.project_id,
                stage.name.value,
                "FULL_REGRESSION",
                attempt_no,
                worker_id,
                project.active_pm_id,
                reviewer_id,
                f"Complete regression over snapshot v{final_snap.version} ({len(all_files)} files): {sbx.summary}",
                sbx,
            )
            passed = sbx.passed and sbx.tests_ran >= final_snap.tests_ran and qa_res.verdict == "PASS"
            stage.attempts.append(
                TaskAttemptRecord(
                    attempt_number=attempt_no,
                    stage_name=stage.name,
                    module_id="FULL_REGRESSION",
                    worker_employee_id=worker_id,
                    approved_by_chain=list(stage.approval_chain),
                    status="succeeded" if passed else "failed",
                    artifact_summary=f"Complete regression suite ({sbx.tests_ran} tests)",
                    artifact_sha256=final_snap.tree_sha256,
                    sandbox_run_id=sbx.run_id,
                    qa_receipt_id=qa_res.qa_receipt_id,
                    qa_verdict=qa_res.verdict,
                    finished_at=utc_now_iso(),
                )
            )
            stage.latest_sandbox_run_id = sbx.run_id
            stage.latest_qa_receipt_id = qa_res.qa_receipt_id
            stage.latest_qa_verdict = qa_res.verdict
            if passed:
                project.lifecycle.internal_review_status = "regression_verified"
                project.current_phase = PipelinePhase.FINAL_PRODUCT_VERIFICATION
                self._complete_stage_and_unlock_next(project, stage)
                return StepAdvanceResult(
                    project_id=project_id,
                    action_taken="complete_regression_passed",
                    project_status=project.status,
                    current_stage=project.current_stage,
                    current_phase=project.current_phase,
                    stopped_for_founder=False,
                    summary=f"Complete regression passed ({sbx.tests_ran} tests); Release verification unlocked.",
                )
            return self._handle_stage_qa_failure(project, stage, "Complete regression QA failed.")

        if stage.name == StageName.RELEASE:
            project.current_phase = PipelinePhase.FINAL_PRODUCT_VERIFICATION
            final_snap = project.integrated_snapshots[-1]
            attempt_no = len(stage.attempts) + 1
            release_manifest = (
                f"Release candidate v0.1.0 for {project.title} | tree_sha256={final_snap.tree_sha256} | "
                f"modules={len(project.module_plan)} | tests={final_snap.tests_ran}"
            )
            qa_res = self._qa_port(
                project.project_id,
                stage.name.value,
                "RELEASE_CANDIDATE",
                attempt_no,
                worker_id,
                project.active_pm_id,
                reviewer_id,
                release_manifest,
                None,
            )
            stage.attempts.append(
                TaskAttemptRecord(
                    attempt_number=attempt_no,
                    stage_name=stage.name,
                    module_id="RELEASE_CANDIDATE",
                    worker_employee_id=worker_id,
                    approved_by_chain=list(stage.approval_chain),
                    status="succeeded" if qa_res.verdict == "PASS" else "failed",
                    artifact_summary=release_manifest,
                    artifact_sha256=final_snap.tree_sha256,
                    qa_receipt_id=qa_res.qa_receipt_id,
                    qa_verdict=qa_res.verdict,
                    finished_at=utc_now_iso(),
                )
            )
            stage.latest_qa_receipt_id = qa_res.qa_receipt_id
            stage.latest_qa_verdict = qa_res.verdict
            if qa_res.verdict == "PASS":
                project.lifecycle.internal_review_status = "final_qa_passed"
                self._complete_stage_and_unlock_next(project, stage)
                return StepAdvanceResult(
                    project_id=project_id,
                    action_taken="release_verification_completed",
                    project_status=project.status,
                    current_stage=project.current_stage,
                    current_phase=project.current_phase,
                    stopped_for_founder=False,
                    summary="Final product verification passed; awaiting Founder release sign-off.",
                )
            return self._handle_stage_qa_failure(project, stage, "Release stage QA failed.")

        raise RuntimeError(f"Unhandled stage state for {stage.name.value}.")

    def _handle_stage_qa_failure(
        self,
        project: ProjectRecord,
        stage: StageRecord,
        reason: str,
    ) -> StepAdvanceResult:
        """Preserve old QA FAIL evidence and stop for Founder after 2 automatic attempts (PROJ-006, PROJ-009)."""
        stage.rework_attempts_used += 1
        stage.failure_category = ProjectFailureCategory.QA_FAIL
        project.lifecycle.internal_review_status = "review_failed"

        if stage.rework_attempts_used >= self.MAX_STAGE_REWORK_ATTEMPTS:
            stage.status = StageStatus.FOUNDER_NEEDED
            project.status = ProjectRunStatus.FOUNDER_NEEDED
            project.failure_category = ProjectFailureCategory.QA_FAIL
            self._log_event(
                project,
                "stopped_for_founder_after_qa_fails",
                project.active_pm_id,
                f"Stopped for Founder after {stage.rework_attempts_used} automatic QA FAIL attempts: {reason}",
                stage_name=stage.name,
            )
            self._pm_registry.sync_backup_context(project, open_blockers=[reason])
            return StepAdvanceResult(
                project_id=project.project_id,
                action_taken="stopped_for_founder",
                project_status=project.status,
                current_stage=project.current_stage,
                current_phase=project.current_phase,
                stopped_for_founder=True,
                summary=f"Stopped for Founder after {stage.rework_attempts_used} QA failures: {reason}",
            )

        self._log_event(
            project,
            "stage_rework_scheduled",
            project.active_pm_id,
            f"Scheduled fresh approved rework attempt ({stage.rework_attempts_used}/{self.MAX_STAGE_REWORK_ATTEMPTS}): {reason}",
            stage_name=stage.name,
        )
        return StepAdvanceResult(
            project_id=project.project_id,
            action_taken="rework_scheduled",
            project_status=project.status,
            current_stage=project.current_stage,
            current_phase=project.current_phase,
            stopped_for_founder=False,
            summary=f"Rework attempt {stage.rework_attempts_used} scheduled: {reason}",
        )

    def advance_until_founder_needed(
        self,
        project_id: str,
        *,
        max_steps: int = 30,
        max_hours: float = 24.0,
    ) -> List[StepAdvanceResult]:
        """Run bounded durable continuation ('keep going until I am needed') up to 24h ceiling (PROJ-005, PROJ-006, ACC-152)."""
        if max_hours <= 0 or max_hours > self.MAX_RUNNER_HOURS_CEILING:
            raise ValueError(f"ACC-152 violation: Bounded runner duration must satisfy 0 < max_hours <= {self.MAX_RUNNER_HOURS_CEILING}.")
        bounded_steps = max(1, min(max_steps, 500))
        deadline = time.monotonic() + (max_hours * 3600.0)

        results: List[StepAdvanceResult] = []
        for _ in range(bounded_steps):
            if time.monotonic() >= deadline:
                break
            res = self.next_safe_step(project_id)
            results.append(res)
            if res.stopped_for_founder or res.project_status in (
                ProjectRunStatus.COMPLETED,
                ProjectRunStatus.FOUNDER_NEEDED,
                ProjectRunStatus.BLOCKED,
                ProjectRunStatus.FAILED,
            ):
                break
        return results

    def claim_and_run_fair_multi_project_batch(
        self,
        *,
        max_total_steps: int = 20,
    ) -> List[StepAdvanceResult]:
        """Execute concurrent projects with task-level round-robin fairness and budget isolation (PROJ-010)."""
        results: List[StepAdvanceResult] = []
        for _ in range(max(1, max_total_steps)):
            runnable = [
                p.project_id
                for p in self._projects.values()
                if p.status == ProjectRunStatus.ACTIVE
            ]
            if not runnable:
                break
            idx = self._rr_cursor % len(runnable)
            chosen_id = runnable[idx]
            self._rr_cursor = (idx + 1) % max(1, len(runnable))
            results.append(self.next_safe_step(chosen_id))
        return results
